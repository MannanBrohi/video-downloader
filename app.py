"""
Video Downloader - Apple-style yt-dlp GUI for Windows.
Left: download controls.  Right: queue and history.  Settings window for everything else.
"""
import importlib
import importlib.metadata
import io
import itertools
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
BIN_DIR = APP_DIR / "bin"
if BIN_DIR.is_dir():
    os.environ["PATH"] = str(BIN_DIR) + os.pathsep + os.environ.get("PATH", "")
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from theme import *  # noqa: E402,F401,F403

if sys.platform == "win32":
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox  # noqa: E402

import customtkinter as ctk  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

import yt_dlp  # noqa: E402
from yt_dlp.utils import DownloadCancelled  # noqa: E402

import engine  # noqa: E402
from settings_ui import SettingsWindow  # noqa: E402
import features as FT  # noqa: E402
import glass as GL  # noqa: E402
import smooth  # noqa: E402

smooth.install_smooth_scroll()
from browser_host import BrowserHost, available as browser_available  # noqa: E402
from tray import Tray  # noqa: E402
import webbridge  # noqa: E402

engine.install_turbo()
ctk.set_default_color_theme("blue")


class QLogger:
    def __init__(self, q, tag=""):
        self.q, self.tag = q, tag

    def debug(self, msg):
        if not msg.startswith("[debug]"):
            self.q.put(("log", self.tag + msg))

    info = debug

    def warning(self, msg):
        self.q.put(("log", self.tag + "! " + msg))

    def error(self, msg):
        self.q.put(("log", self.tag + "x " + msg))


class Item:
    _ids = itertools.count(1)

    def __init__(self, url, title, cfg):
        self.id = next(Item._ids)
        self.url, self.title, self.cfg = url, title or url, cfg
        self.state = "queued"  # queued | running | paused | error | done
        self.frac, self.speed, self.path = 0.0, 0.0, None
        self.text = "Waiting in queue"
        self.cancel = threading.Event()
        self.thread = None
        self.removed = False
        self.sched_paused = False  # paused by the night-mode schedule (resumes by itself)
        self.force = False  # user pressed Resume: ignore the schedule
        self.w = {}


# ----------------------------------------------------------------------------- yt-dlp options
def net_proxy(cfg):
    p = cfg.get("proxy")
    return p.strip() if isinstance(p, str) else ""


HOLD_TEXT = "Waiting - press Start queue"
HISTORY_SHOWN = 120
LEFT_DEFAULT, LEFT_MIN = 560, 520  # width of the left side (drag the divider; double-click resets)
RIGHT_MIN = 600  # the queue side never gets narrower than this (its top row needs the room)


def probe_url(url, cfg):
    """Quick look at a video before it is added: best quality, length, title and thumbnail."""
    data = {"url": url, "ok": False}
    try:
        if is_playlist_url(url):
            data["playlist"] = True
            return data
        o = base_opts(cfg, QLogger(queue.Queue()))
        o.update({"skip_download": True, "noplaylist": True})
        with yt_dlp.YoutubeDL(o) as ydl:
            info = ydl.extract_info(url, download=False)
        best = 0
        for f in info.get("formats") or []:
            hh, ww = f.get("height"), f.get("width")
            if hh and f.get("vcodec") not in (None, "none"):
                best = max(best, min(hh, ww) if ww else hh)
        data.update(ok=True, title=info.get("title") or "", thumb=info.get("thumbnail") or "", max=best,
                    maxLabel=res_label(best) if best else "", live=bool(info.get("is_live")),
                    duration=human_time(info["duration"]) if info.get("duration") else "")
    except Exception:
        pass
    return data


def base_opts(cfg, logger):
    o = {
        "quiet": True, "no_warnings": False, "noprogress": True, "logger": logger,
        "socket_timeout": int(cfg.get("timeout", 30)),
        "remote_components": ["ejs:github"],
    }
    cookie_file = (cfg.get("cookie_file") or "").strip()
    browser = COOKIES.get(cfg.get("cookies"))
    if cookie_file and os.path.isfile(cookie_file):
        o["cookiefile"] = cookie_file
    elif browser:
        o["cookiesfrombrowser"] = (browser,)
    if net_proxy(cfg):
        o["proxy"] = net_proxy(cfg)
    if cfg.get("ipv4"):
        o["source_address"] = "0.0.0.0"
    if not shutil.which("deno") and shutil.which("node"):
        o["js_runtimes"] = {"node": {}}
    return o


def flat_entries(info):
    """Entries of a flat playlist/channel extraction as dicts with index, id, title, url, duration."""
    out = []
    for idx, e in enumerate(info.get("entries") or [], 1):
        if not e:
            continue
        title = e.get("title") or ""
        if title in ("[Private video]", "[Deleted video]"):
            continue
        link = e.get("url") or e.get("webpage_url")
        if link and not str(link).startswith("http"):
            link = None
        if not link and e.get("id"):
            link = f"https://www.youtube.com/watch?v={e['id']}"
        if link:
            out.append({"index": idx, "id": e.get("id") or FT.video_key(link), "title": title or link,
                        "url": link, "duration": e.get("duration")})
    return out


def download_opts(cfg, logger, progress_hook, pp_hook, limit_fn=None):
    o = base_opts(cfg, logger)
    audio = cfg["kind"] == "Audio"
    fmt = cfg["format"]
    q = AUDIO_Q[cfg["aq"]] if audio else VIDEO_Q[cfg["vq"]]
    home = Path(cfg["folder"])
    if cfg.get("subdir"):
        home = home / cfg["subdir"]
    organize = "" if cfg.get("subdir") else ORGANIZE[cfg["organize"]]
    prefix = (cfg.get("prefix") or "").replace("%", "%%")
    limit = FT.effective_limit(cfg)
    retries = int(cfg["retries"])

    trim_suffix = ""
    if cfg.get("trim_on"):
        s, e = parse_time(cfg.get("trim_start")), parse_time(cfg.get("trim_end"))
        if s is not None or e is not None:
            try:
                from yt_dlp.utils import download_range_func

                o["download_ranges"] = download_range_func(None, [(s or 0, e if e is not None else float("inf"))])
                o["force_keyframes_at_cuts"] = True
                trim_suffix = " clip " + human_time(s or 0).replace(":", "-") + "_" + (
                    human_time(e).replace(":", "-") if e is not None else "end")
            except Exception:
                pass

    o.update(
        {
            "paths": {"home": str(home)},
            "outtmpl": organize + prefix + TEMPLATES[cfg["template"]] + trim_suffix + ".%(ext)s",
            "noplaylist": True,
            "windowsfilenames": True,
            "concurrent_fragment_downloads": 16,
            "retries": retries,
            "fragment_retries": max(retries, 10),
            "extractor_retries": 3,
            "file_access_retries": 5,
            "continuedl": True,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [pp_hook],
            "vd_turbo": {"enabled": bool(cfg["turbo"]), "connections": int(cfg["conns"]), "limit": limit_fn or limit,
                         "proxy": net_proxy(cfg), "timeout": int(cfg["timeout"])},
        }
    )
    if limit:
        o["ratelimit"] = limit

    pps = []
    if cfg["sponsorblock"] and not audio:
        pps.append({"key": "SponsorBlock", "categories": {"sponsor"}, "api": "https://sponsor.ajay.app",
                    "when": "after_filter"})
        pps.append({"key": "ModifyChapters", "remove_chapters_patterns": [], "remove_sponsor_segments": {"sponsor"},
                    "remove_ranges": [], "sponsorblock_chapter_title": "[SponsorBlock]: %(category_names)l",
                    "force_keyframes": False})
    if audio:
        o["format"] = "ba/b"
        if q == "m4a":
            o["format_sort"] = ["acodec:aac"]
        pp = {"key": "FFmpegExtractAudio", "preferredcodec": q}
        if q == "mp3":
            pp["preferredquality"] = MP3_QUALITY[cfg["mp3q"]]
        pps.append(pp)
        if q in ("wav", "flac") and cfg.get("audio_ar") == "48 kHz":
            o["postprocessor_args"] = {"extractaudio": ["-ar", "48000"]}
    else:
        res = f"res:{q}" if q else "res"
        if fmt == "MKV":
            o["format_sort"] = [res, "fps", "vcodec:vp9", "acodec:opus"]
            o["merge_output_format"] = "mkv"
        else:
            o["format_sort"] = [res, "fps", "vcodec:h264", "acodec:aac"]
            o["merge_output_format"] = "mkv" if fmt == "Premiere" else "mp4"
        o["format"] = "bv*+ba/b"

    if cfg["subs"]:
        langs = [x.strip() for x in cfg["sub_langs"].split(",") if x.strip()] or ["en"]
        if "all" in langs:
            langs = ["all"]
        o.update(writesubtitles=True, writeautomaticsub=True, subtitleslangs=langs, subtitlesformat="srt/best")
        pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"})
        if cfg["sub_embed"] and not audio and fmt in ("MP4", "MKV"):
            pps.append({"key": "FFmpegEmbedSubtitle"})

    want_embed = bool(cfg["embed"]) and fmt != "Premiere"
    can_embed = (audio and q in ("mp3", "m4a", "flac")) or (not audio and fmt in ("MP4", "MKV"))
    if want_embed:
        pps.append({"key": "FFmpegMetadata", "add_chapters": True, "add_metadata": True})
    if (want_embed and can_embed) or cfg.get("save_thumb"):
        o["writethumbnail"] = True
        pps.insert(0, {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
    if want_embed and can_embed:
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": bool(cfg.get("save_thumb"))})

    o["postprocessors"] = pps
    return o


def bring_front(win):
    """Puts a dialog in front of the new main window (it lives in another process)."""
    def go():
        try:
            win.deiconify()
            win.lift()
            win.attributes("-topmost", True)
            win.focus_force()
            win.after(400, lambda: win.attributes("-topmost", False))
        except Exception:
            pass

    try:
        win.after(60, go)
    except Exception:
        pass


def style_toplevel(win):
    """Title bar that matches the theme (dark / light, and the background colour on Windows 11)."""
    dark = ctk.get_appearance_mode() == "Dark"
    i = 1 if dark else 0
    GL.style_titlebar(win, dark, caption=BG[i], text=TEXT[i])


# ----------------------------------------------------------------------------- playlist picker
class PlaylistPicker(ctk.CTkToplevel):
    def __init__(self, master, title, entries, on_add, done_keys=None):
        super().__init__(master, fg_color=BG)
        self.title("Choose videos")
        self.geometry("700x740")
        self.minsize(560, 520)
        self.entries, self.on_add = entries, on_add
        done_keys = done_keys or set()
        self.done = [FT.video_key(e["url"]) in done_keys for e in entries]
        self.checked = [not d for d in self.done]
        self.rows, self._built = [], 0

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(head, text=clip(title, 60), font=(FONT_B, 20, FONT_BW), text_color=TEXT, anchor="w").pack(anchor="w")
        self.sub = ctk.CTkLabel(head, text="", font=(FONT, 13), text_color=MUTED, anchor="w")
        self.sub.pack(anchor="w")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=24, pady=(4, 8))
        bar.grid_columnconfigure(0, weight=1)
        self.search = ctk.CTkEntry(bar, placeholder_text="Search in playlist", height=38, corner_radius=R_FIELD,
                                   fg_color=CARD, border_width=FIELD_BORDER_W, border_color=FIELD_BORDER_C, text_color=TEXT, font=(FONT, 13))
        self.search.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.search.bind("<KeyRelease>", lambda e: self._filter())
        for i, (txt, val) in enumerate((("Select all", True), ("None", False))):
            ctk.CTkButton(bar, text=txt, width=80, height=38, corner_radius=R_FIELD, fg_color=CARD, hover_color=SEG_HOVER,
                          text_color=ACCENT, font=(FONT_B, 12, FONT_BW),
                          command=lambda v=val: self._set_all(v)).grid(row=0, column=1 + i, padx=(0, 6) if i == 0 else 0)

        self.listf = ctk.CTkScrollableFrame(self, **card_kw(),
                                            scrollbar_button_color=SEP, scrollbar_button_hover_color=MUTED)
        self.listf.pack(fill="both", expand=True, padx=24, pady=(0, 10))
        self.listf.grid_columnconfigure(0, weight=1)

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=24, pady=(0, 18))
        ctk.CTkButton(foot, text="Cancel", width=90, height=46, corner_radius=big_radius(46), fg_color=CARD,
                      hover_color=SEG_HOVER, text_color=TEXT, font=(FONT_B, 14, FONT_BW), command=self.destroy).pack(side="left")
        self.btn_add = ctk.CTkButton(foot, text="Add to queue", height=46, corner_radius=big_radius(46), fg_color=ACCENT,
                                     hover_color=ACCENT_H, text_color=ON_ACCENT, font=(FONT_B, 15, FONT_BW),
                                     border_width=BTN_BORDER_W, border_color=BTN_BORDER_C, command=self._add)
        self.btn_add.pack(side="left", fill="x", expand=True, padx=(10, 0))

        self._update_count()
        self.after(10, self._build_chunk)
        self.after(250, self._set_icon)
        if getattr(master, "web", None) is None:  # a hidden owner would hide the picker too
            self.transient(master)
        else:
            bring_front(self)
        self.after(200, self._grab)

    def _set_icon(self):
        try:
            self.iconbitmap(str(ASSETS / "app.ico"))
        except Exception:
            pass
        style_toplevel(self)

    def _grab(self):
        try:
            self.grab_set()
            self.focus_force()
        except Exception:
            pass

    def _row_text(self, i):
        e = self.entries[i]
        dur = f"   {human_time(e['duration'])}" if e.get("duration") else ""
        return f"{'☑' if self.checked[i] else '☐'}   {e['index']:>3}.   {clip(e['title'], 64)}{dur}{'   (already downloaded)' if self.done[i] else ''}"

    def _build_chunk(self):
        stop = min(self._built + 40, len(self.entries))
        for i in range(self._built, stop):
            lab = ctk.CTkLabel(self.listf, text=self._row_text(i), font=(FONT, 13), text_color=TEXT, anchor="w",
                               justify="left", cursor="hand2", fg_color="transparent", corner_radius=R_SMALL)
            lab.grid(row=i, column=0, sticky="ew", padx=4, pady=1)
            lab.bind("<Button-1>", lambda ev, idx=i: self._toggle(idx))
            self.rows.append(lab)
        self._built = stop
        if self._built < len(self.entries):
            self.after(8, self._build_chunk)
        else:
            self._filter()

    def _toggle(self, i):
        self.checked[i] = not self.checked[i]
        self.rows[i].configure(text=self._row_text(i))
        self._update_count()

    def _set_all(self, value):
        q = self.search.get().strip().lower()
        for i, e in enumerate(self.entries):
            if not q or q in e["title"].lower():
                self.checked[i] = value
                if i < len(self.rows):
                    self.rows[i].configure(text=self._row_text(i))
        self._update_count()

    def _filter(self):
        q = self.search.get().strip().lower()
        for i, lab in enumerate(self.rows):
            if not q or q in self.entries[i]["title"].lower():
                lab.grid()
            else:
                lab.grid_remove()

    def _update_count(self):
        n = sum(self.checked)
        self.sub.configure(text=f"{len(self.entries)} videos   -   {n} selected")
        self.btn_add.configure(text=f"Add {n} to queue" if n else "Select videos", state="normal" if n else "disabled")

    def _add(self):
        chosen = [e for e, c in zip(self.entries, self.checked) if c]
        self.destroy()
        if chosen:
            self.on_add(chosen)


# ----------------------------------------------------------------------------- main window
class App(ctk.CTk):
    def __init__(self, start_hidden=False):
        self.cfg = load_config()
        ctk.set_appearance_mode(self.cfg["appearance"].lower())
        super().__init__(fg_color=BG)
        self._start_hidden = start_hidden
        self._wc = smooth.ConfigCache()
        self.withdraw()  # built out of sight, then shown in one piece (no half-drawn window)
        self.title("Video Downloader")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1240, sw - 60), min(800, sh - 110)
        self.geometry(f"{w}x{h}+{max((sw - w) // 2, 0)}+{max((sh - h) // 2 - 20, 0)}")
        self.minsize(min(1000, w), min(560, h))

        self.q = queue.Queue()
        self.logger = QLogger(self.q)
        self.items, self.encoders = [], set()
        self.history = load_json(HISTORY_FILE, [])
        self.updating = False
        self.settings_win = None
        self._thumb_ref = self._logo_ref = None
        self._log_visible = False
        self._was_active = False
        self._session_done = 0
        self._last_clip = ""
        self._empty_shown = False
        self.view = "Queue"
        self.folder = self.cfg["folder"]
        self.tray = self.ext = None
        self._speed_hist = [0.0] * 60
        self._app_updating = False
        self._skip_note = ""
        self._pair_busy = False
        self.app_version = self._read_version()
        self._default_update_repo()
        # look + built-in browser
        self._glass_want = False  # the live desktop-glass window was removed: it made every redraw slow and flickery
        self.glass_on = False
        self._mode_seen = None
        self._wide = False
        self.browser = None
        self._br_ready = False
        self._br_sig = None
        self._br_url, self._br_title = "", ""
        self._br_items, self._br_page_video = [], False
        self._probe_cache, self._probing = {}, set()
        self._shield = None
        self._bars_running = False
        self._hist_sig = None
        self._queue_go = False  # manual queue mode: True after "Start queue" until the queue is empty
        self._info_thumb = None
        self._br_note_state, self._br_note_cmd = None, None
        self.web = None  # the fast WebView2 main window (ui.py); None = the classic window

        self.grid_columnconfigure(0, weight=0)   # left: fixed width (drag the divider to change it)
        self.grid_columnconfigure(1, weight=0)   # the divider
        self.grid_columnconfigure(2, weight=1, minsize=420)
        self.grid_rowconfigure(0, weight=1)
        self._build_left()
        self._build_right()
        self._restore_queue()
        self._refresh_presets()
        self._start_services()
        if self._want_web():
            self.web = webbridge.WebBridge(self)
            try:
                self.web.start(hidden=start_hidden)
            except Exception as e:
                self.web = None
                self.log_line(f"New window could not start: {e}")
            else:  # no answer at all (WebView2 stuck): use the classic window instead of showing nothing
                self.after(30000, lambda: self.web is not None and not self.web.ready and self.web_failed("no answer"))
        if start_hidden:
            self.after(700, self._hidden_start_done)
        elif self.web is None:
            self.after(10, self._reveal)
        self.after(120, self._web_tick)
        self.after(250, self._set_icon)
        self.after(120, self._apply_window_style)
        self.after(2500, self._prebuild_history)
        self.after(1500, self._style_tick)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<Control-comma>", lambda e: self.open_settings())
        self.after(80, self._poll)
        self.after(300, self._prefill_clipboard)
        self.after(1500, self._clip_tick)
        self.after(1000, self._graph_tick)
        self.after(250, self._draw_graph_safe)
        if self.cfg.get("app_auto_check") and self.cfg.get("app_repo") and \
                time.time() - float(self.cfg.get("last_app_check", 0) or 0) > 12 * 3600:
            self.after(9000, lambda: self.check_app_update(silent=True))
        threading.Thread(target=self._syscheck, daemon=True).start()
        if self.cfg["auto_update"] and time.time() - float(self.cfg.get("last_update_check", 0) or 0) > 6 * 3600:
            self.after(2500, lambda: self.check_updates(silent=True))

    def _set_icon(self):
        ico = ASSETS / "app.ico"
        if ico.exists():
            try:
                self.iconbitmap(str(ico))
            except Exception:
                pass

    # ------------------------------------------------------------------ building blocks
    def _ghost(self, parent, text, command, width=70, color=ACCENT):
        return ctk.CTkButton(parent, text=text, width=width, height=26, corner_radius=R_SMALL, fg_color="transparent",
                             hover_color=FIELD, text_color=color, font=(FONT_B, 12, FONT_BW), command=command)

    def _seg(self, parent, values, command, font=12, height=32):
        return ctk.CTkSegmentedButton(
            parent, values=values, command=command, height=height, corner_radius=R_SEG, border_width=3,
            fg_color=FIELD, selected_color=SEG_SEL, selected_hover_color=SEG_SEL, unselected_color=FIELD,
            unselected_hover_color=SEG_HOVER, text_color=TEXT, font=(FONT_B, font, FONT_BW))

    def _lcard(self, parent, pady=(0, 14)):
        f = ctk.CTkFrame(parent, **card_kw())
        f.pack(fill="x", padx=(26, 12), pady=pady)
        return f

    def _row(self, parent, idx, label, first=False):
        fr = ctk.CTkFrame(parent, fg_color="transparent")
        fr.grid(row=idx, column=0, sticky="ew")
        fr.grid_columnconfigure(1, weight=1)
        if not first:
            ctk.CTkFrame(fr, height=1, fg_color=SEP, corner_radius=0).grid(
                row=0, column=0, columnspan=2, sticky="ew", padx=18)
        ctk.CTkLabel(fr, text=label, font=(FONT, 14), text_color=TEXT, anchor="w").grid(
            row=1, column=0, sticky="w", padx=(18, 10), pady=11)
        return fr

    # ------------------------------------------------------------------ left: download controls
    # ------------------------------------------------------------------ divider between the two sides
    def _build_splitter(self):
        self.splitter = ctk.CTkFrame(self, width=14, fg_color="transparent", corner_radius=0, cursor="sb_h_double_arrow")
        self.splitter.grid(row=0, column=1, sticky="ns", pady=60)
        self.splitter_grip = ctk.CTkFrame(self.splitter, width=4, height=48, corner_radius=2, fg_color="transparent")
        self.splitter_grip.place(relx=0.5, rely=0.5, anchor="center")
        for w in (self.splitter, self.splitter_grip):
            w.bind("<Enter>", lambda e: self.splitter_grip.configure(fg_color=SEP))
            w.bind("<Leave>", lambda e: self.splitter_grip.configure(fg_color="transparent"))
            w.bind("<ButtonPress-1>", self._split_press)
            w.bind("<B1-Motion>", self._split_drag)
            w.bind("<ButtonRelease-1>", self._split_release)
            w.bind("<Double-Button-1>", lambda e: self._set_left_width(LEFT_DEFAULT, save=True))
        self.bind("<Configure>", self._fit_left, add="+")

    def _scale(self):
        try:
            return ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            return 1.0

    def _over_splitter(self, x_root, y_root):
        """Used by the glass input shield: is the mouse in the gap between the two sides?"""
        if self._wide or not self.splitter.winfo_ismapped():
            return None
        x0 = self.left_wrap.winfo_rootx() + self.left_wrap.winfo_width() - 8
        x1 = self.right.winfo_rootx() + 4
        return "sb_h_double_arrow" if x0 <= x_root <= x1 else None

    # While dragging, only a thin line follows the mouse; the two sides are re-laid out once, on release.
    # (Re-laying out every panel on each mouse move is what made the drag stutter and tear.)
    def _split_press(self, e):
        self._split_on = self._over_splitter(e.x_root, e.y_root) is not None or e.widget in (self.splitter, self.splitter_grip) \
            or str(e.widget).startswith(str(self.splitter))
        if self._split_on:
            dark = ctk.get_appearance_mode() == "Dark"
            if getattr(self, "_split_line", None) is None:
                # its own tiny window, so moving it never leaves trails on the panels underneath
                line = tk.Toplevel(self)
                line.withdraw()
                line.overrideredirect(True)
                line.attributes("-topmost", True)
                self._split_line = line
            self._split_line.configure(bg=ACCENT[1 if dark else 0])
            self._split_x = None
            self._split_drag(e)
        return "break"

    def _split_target(self, x_root):
        total = self.winfo_width() / self._scale()
        w = (x_root - self.left_wrap.winfo_rootx()) / self._scale()
        return int(max(LEFT_MIN, min(w, total - RIGHT_MIN)))

    def _split_drag(self, e):
        if not getattr(self, "_split_on", False):
            return
        w = self._split_target(e.x_root)
        x = int(self.left_wrap.winfo_rootx() + w * self._scale())
        if x != self._split_x:
            self._split_x = x
            h = max(60, self.winfo_height() - 80)
            self._split_line.geometry(f"3x{h}+{x}+{self.winfo_rooty() + 40}")
            if not self._split_line.winfo_viewable():
                self._split_line.deiconify()

    def _split_release(self, e):
        if getattr(self, "_split_on", False):
            self._split_on = False
            w = self._split_target(e.x_root)
            if getattr(self, "_split_line", None) is not None:
                self._split_line.withdraw()
            self._set_left_width(w, save=True)

    def _set_left_width(self, w, save=False):
        total = self.winfo_width() / self._scale()
        w = int(max(LEFT_MIN, min(w, total - RIGHT_MIN)))
        if w != int(self.left_wrap.cget("width")):
            self.left_wrap.configure(width=w)
            self.msg.configure(wraplength=max(240, w - 60))
        if save:
            self.cfg["left_width"] = w
            save_json(CONFIG_FILE, self.cfg)

    def _fit_left(self, e=None):
        """Only shrinks the left side when the window gets too narrow for the saved width."""
        if e is not None and e.widget is not self:
            return
        want = int(self.cfg.get("left_width") or LEFT_DEFAULT)
        self._set_left_width(want)

    def _build_left(self):
        wrap = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0,
                            width=int(self.cfg.get("left_width") or LEFT_DEFAULT))
        wrap.grid(row=0, column=0, sticky="nsew")
        wrap.pack_propagate(False)  # the column keeps its width whatever the content does
        self.left_wrap = wrap
        self._build_splitter()
        g = self._glass_want  # with live glass, text never sits directly on the see-through background
        pad_l, pad_r = (14, 14) if g else (26, 12)
        if g:
            dock = ctk.CTkFrame(wrap, **card_kw())  # stays visible: Download + status
            dock.pack(side="bottom", fill="x", padx=(26, 12), pady=(4, 22))
        else:
            dock = ctk.CTkFrame(wrap, fg_color="transparent", corner_radius=0)  # stays visible: Download + status
            dock.pack(side="bottom", fill="x")
        left = ctk.CTkScrollableFrame(wrap, fg_color="transparent", corner_radius=0,
                                      scrollbar_button_color=SEP, scrollbar_button_hover_color=MUTED)
        left.pack(side="top", fill="both", expand=True)

        if g:
            hcard = ctk.CTkFrame(left, **card_kw())
            hcard.pack(fill="x", padx=(26, 12), pady=(22, 14))
            head = ctk.CTkFrame(hcard, fg_color="transparent")
            head.pack(fill="x", padx=16, pady=14)
        else:
            head = ctk.CTkFrame(left, fg_color="transparent")
            head.pack(fill="x", padx=(30, 16), pady=(22, 16))
        logo_img = None
        if (ASSETS / "logo.png").exists():
            try:
                logo_img = Image.open(ASSETS / "logo.png")
                self._logo_ref = ctk.CTkImage(light_image=logo_img, dark_image=logo_img, size=(48, 48))
                ctk.CTkLabel(head, text="", image=self._logo_ref).pack(side="left", padx=(0, 12))
            except Exception:
                pass
        tbox = ctk.CTkFrame(head, fg_color="transparent")
        tbox.pack(side="left")
        ctk.CTkLabel(tbox, text="Video Downloader", font=(FONT_B, 24, FONT_BW), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(tbox, text="Up to 8K  -  turbo speed  -  Premiere ready", font=(FONT, 12),
                     text_color=MUTED).pack(anchor="w")
        ctk.CTkButton(head, text="Settings", width=84, height=34, corner_radius=R_SMALL, fg_color=FIELD if g else CARD,
                      hover_color=SEG_HOVER, text_color=ACCENT, font=(FONT_B, 13, FONT_BW),
                      command=self.open_settings).pack(side="right")

        # link
        c = self._lcard(left)
        c.grid_columnconfigure(0, weight=1)
        self.url_entry = ctk.CTkEntry(c, placeholder_text="Paste a video or playlist link", height=44, corner_radius=R_FIELD,
                                      **field_kw(), font=(FONT, 14))
        self.url_entry.grid(row=0, column=0, columnspan=4, padx=14, pady=(14, 8), sticky="ew")
        self.url_entry.bind("<Return>", lambda e: self.on_download())
        bar = ctk.CTkFrame(c, fg_color="transparent")
        bar.grid(row=1, column=0, columnspan=4, sticky="ew", padx=10, pady=(0, 10))
        self._ghost(bar, "Paste", self.paste_url, 60).pack(side="left")
        self.btn_pl = self._ghost(bar, "Playlist...", self.open_playlist_clicked, 84)
        self.btn_pl.pack(side="left")
        self.btn_fetch = self._ghost(bar, "Fetch Video", self.fetch_info, 92)
        self.btn_fetch.pack(side="right")

        # preview
        c = self._lcard(left)
        c.grid_columnconfigure(1, weight=1)
        self.thumb = ctk.CTkLabel(c, text="", width=160, height=90, fg_color="transparent")
        self.thumb.grid(row=0, column=0, padx=14, pady=14)
        if logo_img is not None:
            self.thumb.configure(image=ctk.CTkImage(light_image=logo_img, dark_image=logo_img, size=(76, 76)))
        box = ctk.CTkFrame(c, fg_color="transparent")
        box.grid(row=0, column=1, sticky="nsew", padx=(0, 14), pady=14)
        self.info_title = ctk.CTkLabel(box, text="Nothing loaded yet", font=(FONT_B, 15, FONT_BW), text_color=TEXT,
                                       anchor="w", justify="left", wraplength=250)
        self.info_title.pack(anchor="w")
        self.info_meta = ctk.CTkLabel(box, text="Paste a link and press Download.", font=(FONT, 12),
                                      text_color=MUTED, anchor="w", justify="left", wraplength=250)
        self.info_meta.pack(anchor="w", pady=(3, 0))
        self.info_badge = ctk.CTkLabel(box, text="", font=(FONT_B, 12, FONT_BW), text_color=ACCENT, anchor="w",
                                       justify="left", wraplength=250)
        self.info_badge.pack(anchor="w", pady=(5, 0))

        # options
        c = ctk.CTkFrame(left, **card_kw())
        c.pack(fill="x", padx=(26, 12), pady=(0, 14), ipady=6)
        c.grid_columnconfigure(0, weight=1)
        r = self._row(c, 0, "Preset", first=True)
        pbox = ctk.CTkFrame(r, fg_color="transparent")
        pbox.grid(row=1, column=1, sticky="e", padx=(0, 10))
        self.preset_var = tk.StringVar(value="Custom")
        self.preset_menu = ctk.CTkOptionMenu(
            pbox, values=["Custom"], variable=self.preset_var, width=170, height=30, corner_radius=R_SMALL,
            fg_color=FIELD, button_color=FIELD, button_hover_color=SEG_HOVER, text_color=TEXT,
            dropdown_fg_color=CARD, dropdown_text_color=TEXT, dropdown_hover_color=FIELD, font=(FONT, 13),
            dropdown_font=(FONT, 13), dynamic_resizing=False, command=self._on_preset)
        self.preset_menu.pack(side="left")
        self._ghost(pbox, "Save", self.save_preset, 48).pack(side="left", padx=(4, 0))
        self._ghost(pbox, "Delete", self.delete_preset, 54, MUTED).pack(side="left")
        r = self._row(c, 1, "Type")
        self.seg_kind = self._seg(r, ["Video", "Audio"], self._on_kind)
        self.seg_kind.grid(row=1, column=1, sticky="e", padx=18)
        r = self._row(c, 2, "Quality")
        self.seg_q = self._seg(r, list(VIDEO_Q), self._on_quality, 11)
        self.seg_q.grid(row=1, column=1, sticky="e", padx=18)
        self.fmt_row = self._row(c, 3, "Format")
        self.seg_fmt = self._seg(self.fmt_row, FORMATS, self._on_format)
        self.seg_fmt.grid(row=1, column=1, sticky="e", padx=18)
        self.prem_row = self._row(c, 4, "Premiere codec")
        self.seg_pc = self._seg(self.prem_row, PCODECS, self._on_pcodec)
        self.seg_pc.grid(row=1, column=1, sticky="e", padx=18)
        self.prem_note_row = ctk.CTkFrame(c, fg_color="transparent")
        self.prem_note_row.grid(row=5, column=0, sticky="ew")
        self.prem_note = ctk.CTkLabel(self.prem_note_row, text="", font=(FONT, 12), text_color=MUTED, anchor="w",
                                      justify="left", wraplength=430)
        self.prem_note.pack(anchor="w", padx=18, pady=(0, 10))

        r = self._row(c, 6, "Download a clip only")
        self.trim_var = tk.BooleanVar(value=False)
        ctk.CTkSwitch(r, text="", variable=self.trim_var, width=44, switch_width=44, switch_height=24,
                      progress_color=GOOD, fg_color=SWITCH_OFF, button_color=KNOB,
                      button_hover_color=KNOB, command=self._toggle_trim).grid(row=1, column=1, sticky="e", padx=18)
        self.trim_row = ctk.CTkFrame(c, fg_color="transparent")
        self.trim_row.grid(row=7, column=0, sticky="ew")
        ctk.CTkLabel(self.trim_row, text="From", font=(FONT, 13), text_color=MUTED).pack(side="left", padx=(18, 6), pady=(0, 10))
        self.trim_from = ctk.CTkEntry(self.trim_row, width=90, height=30, corner_radius=R_SMALL, **field_kw(), placeholder_text="0:00", font=(FONT, 13))
        self.trim_from.pack(side="left", pady=(0, 10))
        ctk.CTkLabel(self.trim_row, text="To", font=(FONT, 13), text_color=MUTED).pack(side="left", padx=(14, 6), pady=(0, 10))
        self.trim_to = ctk.CTkEntry(self.trim_row, width=90, height=30, corner_radius=R_SMALL, **field_kw(), placeholder_text="end", font=(FONT, 13))
        self.trim_to.pack(side="left", pady=(0, 10))
        self.trim_row.grid_remove()

        r = self._row(c, 8, "Save to")
        self.btn_folder = ctk.CTkButton(r, text=short_path(self.folder) + "   >", height=30, corner_radius=R_SMALL,
                                        fg_color="transparent", hover_color=FIELD, text_color=MUTED,
                                        font=(FONT, 13), anchor="e", command=self.browse)
        self.btn_folder.grid(row=1, column=1, sticky="e", padx=(0, 10))

        self.seg_kind.set(self.cfg["kind"])
        self.seg_fmt.set(self.cfg["format"])
        self.seg_pc.set(self.cfg["pcodec"])
        self._apply_kind(self.cfg["kind"])

        self.btn_main = ctk.CTkButton(dock, text="Download", height=54, corner_radius=big_radius(54), fg_color=ACCENT,
                                      hover_color=ACCENT_H, text_color=ON_ACCENT, font=(FONT_B, 17, FONT_BW),
                                      border_width=BTN_BORDER_W, border_color=BTN_BORDER_C, command=self.on_download)
        self.btn_main.pack(fill="x", padx=(pad_l, pad_r), pady=(14 if g else 10, 6))
        self.msg = ctk.CTkLabel(dock, text=" ", font=(FONT, 12), text_color=MUTED, anchor="w", justify="left",
                                wraplength=440)
        self.msg.pack(fill="x", padx=(pad_l + 6, pad_r + 2), pady=(0, 6))

        foot = ctk.CTkFrame(dock, fg_color="transparent")
        foot.pack(fill="x", padx=(pad_l + 4, pad_r), pady=(2, 14))
        self.footer = ctk.CTkLabel(foot, text="Checking setup...", font=(FONT, 11), text_color=MUTED,
                                   justify="left", anchor="w", wraplength=430)
        self.footer.pack(anchor="w")

    # ------------------------------------------------------------------ right: queue + history
    def _build_right(self):
        right = ctk.CTkFrame(self, **card_kw())
        right.grid(row=0, column=2, sticky="nsew", padx=(0, 22), pady=22)
        self.right = right
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(right, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 4))
        self.seg_view = self._seg(top, ["Queue", "History", "Browser"], self._on_view, 12, 30)
        self.seg_view.set("Queue")
        self.seg_view.pack(side="left")
        self.qstat = ctk.CTkLabel(top, text="", font=(FONT, 12), text_color=MUTED)
        self.qstat.pack(side="left", padx=12)
        self.q_actions = ctk.CTkFrame(top, fg_color="transparent")
        self.q_actions.pack(side="right", before=self.qstat)
        self._ghost(self.q_actions, "Clear done", self.clear_done, 80, MUTED).pack(side="right")
        self._ghost(self.q_actions, "Start all", self.start_all, 66).pack(side="right")
        self._ghost(self.q_actions, "Pause all", self.pause_all, 66).pack(side="right")
        self.h_actions = ctk.CTkFrame(top, fg_color="transparent")
        self._ghost(self.h_actions, "Clear history", self.clear_history, 100, MUTED).pack(side="right")
        self.b_actions = ctk.CTkFrame(top, fg_color="transparent")
        self.btn_wide = self._ghost(self.b_actions, "Wide view", self.toggle_wide, 86)
        self.btn_wide.pack(side="right")

        self.q_sub = ctk.CTkFrame(right, fg_color="transparent")
        self.q_sub.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 6))
        self.graph = tk.Canvas(self.q_sub, height=64, highlightthickness=0, bd=0,
                               bg=T["GRAPH"][1 if ctk.get_appearance_mode() == "Dark" else 0][0])
        self.graph.pack(fill="x", pady=(0, 8))
        prow = ctk.CTkFrame(self.q_sub, fg_color="transparent")
        prow.pack(fill="x")
        self.sw_auto = ctk.CTkSwitch(prow, text="Auto-start", font=(FONT, 12), text_color=MUTED,
                                     progress_color=ACCENT, fg_color=SWITCH_OFF, button_color=KNOB, button_hover_color=KNOB,
                                     switch_width=36, switch_height=20, command=self._on_queue_auto)
        if self.cfg.get("queue_auto", True):
            self.sw_auto.select()
        self.sw_auto.pack(side="left")
        # only in manual mode: nothing downloads until this is pressed
        self.btn_startq = ctk.CTkButton(prow, text="Start queue", width=104, height=28, corner_radius=big_radius(28),
                                        fg_color=ACCENT, hover_color=ACCENT_H, text_color=ON_ACCENT,
                                        border_width=BTN_BORDER_W, border_color=BTN_BORDER_C,
                                        font=(FONT_B, 12, FONT_BW), command=self.toggle_queue_go)
        self.seg_par = self._seg(prow, PARALLEL, lambda v: self.set_cfg("parallel", v), 11, 26)
        self.seg_par.set(self.cfg["parallel"])
        self.seg_par.pack(side="right")
        ctk.CTkLabel(prow, text="At the same time", font=(FONT, 12), text_color=MUTED).pack(side="right", padx=(0, 8))
        self.after(50, self._update_queue_mode)

        body = ctk.CTkFrame(right, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 4))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        sb = dict(scrollbar_button_color=SEP, scrollbar_button_hover_color=MUTED)
        self.qlist = ctk.CTkScrollableFrame(body, fg_color="transparent", corner_radius=0, **sb)
        self.qlist.grid(row=0, column=0, sticky="nsew")
        self.hlist = ctk.CTkScrollableFrame(body, fg_color="transparent", corner_radius=0, **sb)
        self.hlist.grid(row=0, column=0, sticky="nsew")
        self.hlist.grid_remove()
        self._build_browser_view(body)
        self.qempty = ctk.CTkFrame(self.qlist, fg_color="transparent")
        ctk.CTkLabel(self.qempty, text="Your queue is empty", font=(FONT_B, 18, FONT_BW), text_color=TEXT).pack()
        ctk.CTkLabel(self.qempty, text="Paste a link on the left and press Download.\nPlaylists let you pick videos one by one.",
                     font=(FONT, 13), text_color=MUTED, justify="center").pack(pady=(6, 0))

        bottom = ctk.CTkFrame(right, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 10))
        self.btn_log = self._ghost(bottom, "Show details", self.toggle_log, 100, MUTED)
        self.btn_log.pack(anchor="e")
        self.log = ctk.CTkTextbox(bottom, height=120, corner_radius=R_SMALL, fg_color=FIELD, text_color=MUTED,
                                  font=(MONO, 11), state="disabled", wrap="word")

    # ------------------------------------------------------------------ view switching / history
    def _on_view(self, value):
        self.view = value
        for lst in (self.qlist, self.hlist, self.bview):
            lst.grid_remove()
        for fr in (self.q_actions, self.h_actions, self.b_actions):
            fr.pack_forget()
        self.q_sub.grid_remove()
        if value == "Queue":
            self.qlist.grid()
            self.q_actions.pack(side="right", before=self.qstat)
            self.q_sub.grid()
        elif value == "History":
            self.hlist.grid()
            self.h_actions.pack(side="right", before=self.qstat)
            self._render_history()
        else:
            self.bview.grid()
            self.b_actions.pack(side="right", before=self.qstat)
            self._set_wide(bool(self.cfg.get("browser_wide")))
            self.after(40, self._ensure_browser)
        if value != "Browser":
            if self.browser is not None:
                self.browser.set_visible(False)
            if self._wide:
                self._set_wide(False)
        self._apply_window_style()
        self._refresh_header()

    def _render_history(self):
        if self.web is not None:
            return  # the new window draws the history itself
        sig = (len(self.history), json.dumps(self.history[:1], sort_keys=True, default=str))
        if sig == self._hist_sig:
            return  # nothing new: keep the rows that are already drawn
        self._hist_sig = sig
        self._hist_job = getattr(self, "_hist_job", None)
        if self._hist_job:
            self.after_cancel(self._hist_job)
            self._hist_job = None
        for w in self.hlist.winfo_children():
            w.destroy()
        if not self.history:
            ctk.CTkLabel(self.hlist, text="No downloads yet", font=(FONT_B, 18, FONT_BW), text_color=TEXT).pack(pady=(70, 4))
            ctk.CTkLabel(self.hlist, text="Finished downloads appear here.", font=(FONT, 13), text_color=MUTED).pack()
            return
        self._history_chunk(list(self.history[:HISTORY_SHOWN]), 0)

    def _prebuild_history(self):
        """Draws the History rows quietly while the Queue is showing, so opening History is instant."""
        if self.view != "History":
            self._render_history()

    def _history_chunk(self, entries, start):
        """Draws history 20 rows at a time, so switching to History never freezes the window."""
        for e in entries[start:start + 20]:
            self._history_row(e)
        if start + 20 < len(entries):
            self._hist_job = self.after(15, lambda: self._history_chunk(entries, start + 20))
        else:
            self._hist_job = None

    def _link(self, parent, text, command, color=None):
        """A light text button (much quicker to draw than a full button - history can have many rows)."""
        lab = ctk.CTkLabel(parent, text=text, font=(FONT_B, 12, FONT_BW), text_color=color or ACCENT, cursor="hand2")
        lab.bind("<Button-1>", lambda e: command())
        return lab

    def _history_row(self, e):
        fr = ctk.CTkFrame(self.hlist, fg_color="transparent", height=1)
        fr.pack(fill="x")
        fr.grid_columnconfigure(0, weight=1)
        tk.Frame(fr, height=1, bg=SEP[1 if ctk.get_appearance_mode() == "Dark" else 0]).grid(
            row=0, column=0, columnspan=3, sticky="ew", padx=16)
        ctk.CTkLabel(fr, text=clip(e.get("title", ""), 60), font=(FONT_B, 13, FONT_BW), text_color=TEXT,
                     anchor="w").grid(row=1, column=0, sticky="w", padx=(16, 8), pady=(10, 0))
        self._link(fr, "Play", lambda p=e.get("path"): self._play(p)).grid(row=1, column=1, padx=8, pady=(10, 0))
        self._link(fr, "Show", lambda p=e.get("path"): self.open_folder(select=p), MUTED).grid(
            row=1, column=2, padx=(4, 18), pady=(10, 0))
        exists = bool(e.get("path")) and os.path.exists(e["path"])
        sub = f"{e.get('date', '')}   -   {human_bytes(e.get('size'))}   -   " + (
            Path(e["path"]).parent.name if e.get("path") else "")
        ctk.CTkLabel(fr, text=sub if exists else sub + "   -   file moved or deleted", font=(FONT, 12),
                     text_color=MUTED if exists else WARN, anchor="w").grid(
            row=2, column=0, columnspan=3, sticky="w", padx=16, pady=(0, 12))

    def _play(self, path):
        try:
            if path and os.path.exists(path):
                os.startfile(path)
            else:
                self.set_status("That file no longer exists.", WARN)
        except Exception as ex:
            self.set_status(f"Could not open the file: {ex}", BAD)

    def add_history(self, it):
        size = 0
        try:
            size = os.path.getsize(it.path) if it.path else 0
        except OSError:
            pass
        self.history.insert(0, {"title": it.title, "path": it.path, "size": size, "url": it.url,
                                "key": FT.video_key(it.url), "date": time.strftime("%Y-%m-%d %H:%M")})
        self.history = self.history[:300]
        save_json(HISTORY_FILE, self.history)
        if self.view == "History":
            self._render_history()

    def clear_history(self):
        self.history = []
        save_json(HISTORY_FILE, self.history)
        if self.view == "History":
            self._render_history()

    # ------------------------------------------------------------------ settings plumbing
    def open_settings(self):
        if self.web is not None:
            self.web.open_settings()
            return
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            if self.web is not None:
                bring_front(self.settings_win)
            return
        self.settings_win = SettingsWindow(self)
        self.settings_win.lift()
        if self.web is not None:
            bring_front(self.settings_win)

    def set_cfg(self, key, value):
        self.cfg[key] = value
        save_json(CONFIG_FILE, self.cfg)
        if key == "appearance":
            ctk.set_appearance_mode(value.lower())
            self.after(60, self._style_tick)
        elif key == "parallel":
            self.seg_par.set(value)
        elif key == "folder":
            self.folder = value
            self.btn_folder.configure(text=short_path(value) + "   >")
            self._mark_custom()
        elif key == "tray_icon":
            self._apply_tray()

    def reset_settings(self):
        keep = {k: self.cfg.get(k) for k in ("last_update_check", "ext_token", "ext_port", "ext_allowed", "presets", "app_repo")}
        self.cfg = dict(DEFAULTS)
        self.cfg.update(keep)
        self.cfg["preset"] = ""
        save_json(CONFIG_FILE, self.cfg)
        ctk.set_appearance_mode("system")
        self._sync_main_widgets()
        self._refresh_presets()

    def diagnostics(self):
        ver = getattr(getattr(yt_dlp, "version", None), "__version__", "?")
        return (f"App version {self.app_version}\nyt-dlp {ver}\nffmpeg {'found' if shutil.which('ffmpeg') else 'MISSING'}\n"
                f"deno {'found' if shutil.which('deno') else 'MISSING'}\n"
                f"GPU encoders: {', '.join(sorted(self.encoders)) or 'none'}")

    def open_data_folder(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(DATA_DIR))
        except Exception:
            pass

    # ------------------------------------------------------------------ small UI helpers
    def _apply_kind(self, kind):
        if kind == "Video":
            self.seg_q.configure(values=list(VIDEO_Q))
            self.seg_q.set(self.cfg["vq"])
            self.fmt_row.grid()
        else:
            self.seg_q.configure(values=list(AUDIO_Q))
            self.seg_q.set(self.cfg["aq"])
            self.fmt_row.grid_remove()
        self._update_prem()

    def _update_prem(self):
        if self.cfg["kind"] == "Video" and self.cfg["format"] == "Premiere":
            self.prem_row.grid()
            self.prem_note_row.grid()
            notes = {
                "H.264": "Plays in every Premiere version. Already-compatible files are only re-wrapped. Above 4K it switches to HEVC.",
                "HEVC": "Smaller files, great for 4K and 8K. Needs a reasonably modern Premiere / GPU.",
                "ProRes": "Smoothest editing, but files get very big. Saved as .mov.",
            }
            self.prem_note.configure(text=notes[self.cfg["pcodec"]])
        else:
            self.prem_row.grid_remove()
            self.prem_note_row.grid_remove()

    def _on_kind(self, value):
        self.cfg["kind"] = value
        self._mark_custom()
        self._apply_kind(value)

    def _on_quality(self, value):
        self._mark_custom()
        self.cfg["vq" if self.cfg["kind"] == "Video" else "aq"] = value

    def _on_format(self, value):
        self.cfg["format"] = value
        self._mark_custom()
        self._update_prem()

    def _on_pcodec(self, value):
        self.cfg["pcodec"] = value
        self._mark_custom()
        self._update_prem()

    def _toggle_trim(self):
        if self.trim_var.get():
            self.trim_row.grid()
        else:
            self.trim_row.grid_remove()

    def toggle_log(self):
        self._log_visible = not self._log_visible
        if self._log_visible:
            self.log.pack(fill="x", pady=(4, 0))
            self.btn_log.configure(text="Hide details")
        else:
            self.log.pack_forget()
            self.btn_log.configure(text="Show details")

    def set_status(self, text, color=MUTED):
        self.msg.configure(text=text, text_color=color)

    def log_line(self, text):
        if getattr(self, "web", None) is not None:
            self.web.log(text)
        self.log.configure(state="normal")
        self.log.insert("end", str(text).rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def paste_url(self):
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, text)
        if extract_urls(text):  # a link was pasted: show its details right away
            self.fetch_info()

    def _prefill_clipboard(self):
        if self.cfg["clip_watch"] == "Off":
            return
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        if re.match(r"https?://\S+$", text) and not self.url_entry.get():
            self.url_entry.insert(0, text)
            self._last_clip = text

    def _clip_tick(self):
        mode = self.cfg["clip_watch"]
        if mode != "Off":
            try:
                text = self.clipboard_get().strip()
            except tk.TclError:
                text = ""
            if text and text != self._last_clip and re.match(r"https?://\S+$", text) and VIDEO_HOSTS.match(text):
                self._last_clip = text
                if mode == "Fill the link box":
                    self.url_entry.delete(0, "end")
                    self.url_entry.insert(0, text)
                elif is_playlist_url(text):
                    self.open_playlist(text)
                elif shutil.which("ffmpeg") and self.add_item(text, None, self.snapshot_cfg()):
                    self.set_status("Added the copied link to the queue.", GOOD)
        self.after(1500, self._clip_tick)

    def browse(self):
        d = filedialog.askdirectory(initialdir=self.folder or str(Path.home()))
        if d:
            self.set_cfg("folder", str(Path(d)))

    def open_folder(self, select=None):
        try:
            Path(self.folder).mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                if select and Path(select).exists():
                    subprocess.Popen(f'explorer /select,"{select}"')
                else:
                    os.startfile(self.folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", self.folder])
            else:
                subprocess.Popen(["xdg-open", self.folder])
        except Exception as e:
            messagebox.showerror("Video Downloader", f"Could not open folder:\n{e}")

    def snapshot_cfg(self):
        c = dict(self.cfg)
        c.pop("presets", None)
        c.pop("ext_allowed", None)
        c["folder"] = self.folder or DEFAULTS["folder"]
        if self.trim_var.get():
            c.update(trim_on=True, trim_start=self.trim_from.get(), trim_end=self.trim_to.get())
        return c

    def any_running(self):
        return any(i.state == "running" for i in self.items)

    def save_queue(self):
        save_json(QUEUE_FILE, [{"url": i.url, "title": i.title, "cfg": i.cfg} for i in self.items if i.state != "done"])

    def _restore_queue(self):
        for d in load_json(QUEUE_FILE, []):
            try:
                cfg = dict(DEFAULTS)
                cfg.update(d["cfg"])
                if isinstance(cfg.get("proxy"), bool):
                    cfg["make_proxy"], cfg["proxy"] = cfg["proxy"], ""
                it = Item(d["url"], d.get("title"), cfg)
                it.state, it.text = "paused", "Restored from last session - press Start all"
                self.items.append(it)
                self._make_row(it)
            except Exception:
                continue
        self._refresh_header()

    def _shutdown_items(self):
        for i in self.items:
            if i.state in ("running", "queued"):
                i.state = "paused"
            i.cancel.set()
        self.save_queue()

    def on_close(self):
        if self.cfg.get("close_action") == "Minimize to tray" and self.tray is not None:
            if self.web is not None:
                self.web.send(t="hide")
            self.withdraw()
            self.notify("Video Downloader keeps running in the tray.")
            return
        self._quit()

    def _quit(self):
        save_json(CONFIG_FILE, self.cfg)
        self._shutdown_items()
        for obj in (self.ext, self.tray, self.browser, self.web):
            try:
                obj.stop()
            except Exception:
                pass
        self.destroy()

    def restart(self):
        save_json(CONFIG_FILE, self.cfg)
        self._shutdown_items()
        for obj in (self.ext, self.tray, self.browser):  # free the port, tray and browser before the new copy starts
            try:
                obj.stop()
            except Exception:
                pass
        release_instance_lock()
        try:
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--restarted"], cwd=str(APP_DIR))
        except Exception:
            pass
        self.destroy()

    # ------------------------------------------------------------------ system check + updates
    def _syscheck(self):
        ff = bool(shutil.which("ffmpeg"))
        js = bool(shutil.which("deno") or shutil.which("node"))
        ver = getattr(getattr(yt_dlp, "version", None), "__version__", "?")
        gpu = "none"
        if ff:
            try:
                self.encoders = engine.detect_encoders()
                names = [n for n, k in (("NVIDIA", "nvenc"), ("Intel", "qsv"), ("AMD", "amf"))
                         if any(e.endswith(k) for e in self.encoders)]
                gpu = "/".join(names) or "none (CPU)"
            except Exception:
                pass
        text = (f"v{self.app_version}  -  yt-dlp {ver}  -  ffmpeg {'ready' if ff else 'MISSING'}  -  deno {'ready' if js else 'MISSING'}"
                f"  -  GPU: {gpu}")
        if not (ff and js):
            text += "   (run command.bat to repair)"
        self.q.put(("footer", text, MUTED if (ff and js) else WARN))

    def check_updates(self, silent):
        if self.updating or self.any_running():
            if not silent:
                self.set_status("Finish or pause the running downloads first, then check for updates.", WARN)
            return
        self.updating = True
        if not silent:
            self.set_status("Checking for yt-dlp updates...", MUTED)
        threading.Thread(target=self._update_worker, args=(silent,), daemon=True).start()

    def _update_worker(self, silent):
        running = getattr(getattr(yt_dlp, "version", None), "__version__", "?")
        exe = Path(sys.executable)
        py = exe.with_name("python.exe")
        py = py if py.exists() else exe
        ok, now = False, running
        try:
            r = subprocess.run(
                [str(py), "-m", "pip", "install", "-U", "--quiet", "--disable-pip-version-check",
                 "--retries", "1", "--timeout", "8", "yt-dlp[default]"],
                capture_output=True, text=True, timeout=150, stdin=subprocess.DEVNULL, creationflags=engine.NOWIN)
            ok = r.returncode == 0
            tail = (r.stdout + r.stderr).strip()
            if tail:
                self.q.put(("log", tail[-600:]))
            importlib.invalidate_caches()
            try:
                now = importlib.metadata.version("yt-dlp")
            except Exception:
                now = running
        except Exception as e:
            self.q.put(("log", f"update error: {e}"))
        self.q.put(("upd_end", ok, silent, running, now))

    # ------------------------------------------------------------------ single-video info
    def fetch_info(self):
        if self.updating:
            self.set_status("Updating yt-dlp, one moment...", WARN)
            return
        urls = extract_urls(self.url_entry.get())
        if not urls:
            self.set_status("Paste a valid link first (it must start with http).", BAD)
            return
        if is_playlist_url(urls[0]):
            self.open_playlist(urls[0])
            return
        cfg = self.snapshot_cfg()
        self.btn_fetch.configure(state="disabled", text="Fetching...")
        self.info_title.configure(text="Loading info...")
        self.info_meta.configure(text=urls[0][:80])
        self.info_badge.configure(text="")
        threading.Thread(target=self._fetch_worker, args=(urls[0], cfg), daemon=True).start()

    def _fetch_worker(self, url, cfg):
        try:
            o = base_opts(cfg, self.logger)
            o.update({"skip_download": True, "noplaylist": True, "extract_flat": "in_playlist"})
            with yt_dlp.YoutubeDL(o) as ydl:
                info = ydl.extract_info(url, download=False)
            data = {"title": info.get("title") or "Untitled", "thumb": None, "meta": "", "badge": ""}
            bits = []
            if info.get("uploader"):
                bits.append(info["uploader"])
            if info.get("is_live"):
                bits.append("LIVE")
            elif info.get("duration"):
                bits.append(human_time(info["duration"]))
            data["meta"] = "  -  ".join(bits)
            best = 0
            for f in info.get("formats") or []:
                h, w = f.get("height"), f.get("width")
                if h and f.get("vcodec") not in (None, "none"):
                    best = max(best, min(h, w) if w else h)
            if best:
                data["badge"] = f"Up to {res_label(best)} available"
            if re.search(r"[?&]list=", url):
                data["badge"] = (data["badge"] + "  -  " if data["badge"] else "") + "Part of a playlist: press Playlist..."
            data["thumb"] = info.get("thumbnail")
            img = None
            if data["thumb"]:
                try:
                    req = urllib.request.Request(data["thumb"], headers={"User-Agent": "Mozilla/5.0"})
                    raw = urllib.request.urlopen(req, timeout=10).read()
                    img = rounded(ImageOps.fit(Image.open(io.BytesIO(raw)).convert("RGB"), (320, 180)), 26)
                except Exception:
                    img = None
            self.q.put(("info", data, img))
        except Exception as e:
            self.q.put(("info_error", friendly_error(str(e)), str(e)))

    # ------------------------------------------------------------------ playlists
    def open_playlist_clicked(self):
        urls = extract_urls(self.url_entry.get())
        if not urls:
            self.set_status("Paste a playlist or channel link first.", BAD)
            return
        self.open_playlist(urls[0])

    def open_playlist(self, url):
        if self.updating:
            self.set_status("Updating yt-dlp, one moment...", WARN)
            return
        cfg = self.snapshot_cfg()
        self.btn_pl.configure(state="disabled", text="Loading...")
        self.set_status("Loading playlist...", MUTED)
        threading.Thread(target=self._playlist_worker, args=(playlist_target(url), cfg), daemon=True).start()

    def _playlist_worker(self, url, cfg):
        try:
            o = base_opts(cfg, self.logger)
            o.update({"skip_download": True, "noplaylist": False, "extract_flat": "in_playlist"})
            with yt_dlp.YoutubeDL(o) as ydl:
                info = ydl.extract_info(url, download=False)
            if info.get("_type") != "playlist":
                self.q.put(("playlist_error", "That link is a single video - just press Download."))
                return
            entries = flat_entries(info)
            if not entries:
                self.q.put(("playlist_error", "No downloadable videos were found in that playlist."))
                return
            self.q.put(("playlist", info.get("title") or "Playlist", entries))
        except Exception as e:
            self.q.put(("playlist_error", friendly_error(str(e))))

    def add_entries(self, entries, playlist_title):
        cfg = self.snapshot_cfg()
        sub = safe_name(playlist_title)
        added = sum(1 for e in entries
                    if self.add_item(e["url"], e["title"], dict(cfg, subdir=sub, prefix=f"{e['index']:03d} - ")))
        self.set_status(f"Added {added} video{'s' if added != 1 else ''} from the playlist to the queue.", GOOD)

    # ------------------------------------------------------------------ queue
    def on_download(self):
        urls = extract_urls(self.url_entry.get())
        if not urls:
            self.set_status("Paste a valid link first (it must start with http).", BAD)
            return
        if not shutil.which("ffmpeg"):
            messagebox.showwarning("ffmpeg missing", "ffmpeg was not found, and it is needed to merge video and audio.\n\n"
                                   "Run command.bat again - it repairs the installation.")
            return
        cfg = self.snapshot_cfg()
        save_json(CONFIG_FILE, self.cfg)
        try:
            Path(cfg["folder"]).mkdir(parents=True, exist_ok=True)
        except Exception as e:
            self.set_status(f"Cannot create the save folder: {e}", BAD)
            return
        added = 0
        self._skip_note = ""
        for u in urls:
            if is_playlist_url(u):
                self.open_playlist(u)
            elif self.add_item(u, None, dict(cfg)):
                added += 1
        if not added and self._skip_note:
            self.set_status(self._skip_note, WARN)
        if added:
            self.url_entry.delete(0, "end")
            self.set_status(f"Added {added} to the queue.", GOOD)
            if self.view != "Queue":
                self.seg_view.set("Queue")
                self._on_view("Queue")

    def _done_keys(self):
        return {h.get("key") or FT.video_key(h.get("url", "")) for h in self.history if h.get("key") or h.get("url")}

    def is_downloaded(self, url):
        return FT.video_key(url) in self._done_keys()

    def add_item(self, url, title, cfg):
        if any(i.url == url and i.state in ("queued", "running") for i in self.items):
            self._skip_note = "That link is already in the queue."
            return False
        if cfg.get("skip_dupes") and self.is_downloaded(url):
            self._skip_note = "Already downloaded (it is in History). Turn off 'Skip videos already downloaded' to get it again."
            return False
        it = Item(url, title, cfg)
        self.items.append(it)
        self._make_row(it)
        self._refresh_header()
        return True

    def _make_row(self, it):
        fr = ctk.CTkFrame(self.qlist, fg_color="transparent")
        fr.pack(fill="x")
        fr.grid_columnconfigure(0, weight=1)
        ctk.CTkFrame(fr, height=1, fg_color=SEP, corner_radius=0).grid(row=0, column=0, columnspan=3, sticky="ew", padx=16)
        title = ctk.CTkLabel(fr, text=clip(it.title, 70), font=(FONT_B, 13, FONT_BW), text_color=TEXT, anchor="w")
        title.grid(row=1, column=0, sticky="w", padx=(16, 8), pady=(10, 0))
        btn_a = self._ghost(fr, "Pause", lambda: self._item_action(it), 62)
        btn_a.grid(row=1, column=1, pady=(8, 0))
        btn_x = self._ghost(fr, "Remove", lambda: self._item_remove(it), 66, MUTED)
        btn_x.grid(row=1, column=2, padx=(0, 10), pady=(8, 0))
        status = ctk.CTkLabel(fr, text=it.text, font=(FONT, 12), text_color=MUTED, anchor="w", justify="left",
                              wraplength=560)
        status.grid(row=2, column=0, columnspan=3, sticky="w", padx=16)
        bar = ctk.CTkProgressBar(fr, height=5, corner_radius=3, progress_color=ACCENT, fg_color=FIELD)
        bar.set(it.frac)
        bar.grid(row=3, column=0, columnspan=3, sticky="ew", padx=16, pady=(5, 12))
        it.w = {"frame": fr, "title": title, "a": btn_a, "x": btn_x, "status": status, "bar": bar}
        self._refresh_row(it)

    def _refresh_row(self, it):
        w = it.w
        if not w:
            return
        setw = self._wc.setw  # every configure() redraws a widget, so only touch what changed
        setw(w["title"], text=clip(it.title, 70))
        setw(w["status"], text=it.text, text_color={"error": BAD, "done": GOOD, "paused": WARN}.get(it.state, MUTED))
        setw(w["bar"], progress_color={"done": GOOD, "error": BAD, "paused": WARN}.get(it.state, ACCENT))
        setw(w["a"], text={"running": "Pause", "queued": "Pause", "paused": "Resume", "error": "Retry",
                           "done": "Show"}[it.state])
        self._kick_bars()

    def _kick_bars(self):
        if not self._bars_running:
            self._bars_running = True
            self.after(16, self._bars_tick)

    def _bars_tick(self):
        """Progress bars glide to their new value instead of jumping."""
        moving = False
        for it in self.items:
            w = it.w
            if not w:
                continue
            shown, target = w.get("_shown", 0.0), max(0.0, min(1.0, it.frac))
            if abs(target - shown) < 0.002:
                if shown != target:
                    w["_shown"] = target
                    w["bar"].set(target)
                continue
            shown = shown + (target - shown) * 0.22 if target > shown else target  # going back (retry) is instant
            w["_shown"] = shown
            w["bar"].set(shown)
            moving = True
        if moving:
            self.after(16, self._bars_tick)
        else:
            self._bars_running = False

    def _item_action(self, it):
        if it.state == "running":
            it.state, it.text = "paused", "Paused - press Resume (progress is kept)"
            it.cancel.set()
        elif it.state == "queued":
            it.state, it.text = "paused", "Paused - press Resume"
        elif it.state in ("paused", "error"):
            it.state, it.text = "queued", "Waiting in queue"
            it.force, it.sched_paused = True, False
        elif it.state == "done":
            self.open_folder(select=it.path)
        self._refresh_row(it)
        self._refresh_header()

    def _item_remove(self, it):
        it.removed = True
        it.cancel.set()
        if it in self.items:
            self.items.remove(it)
        try:
            it.w["frame"].destroy()
        except Exception:
            pass
        self._refresh_header()

    def _on_queue_auto(self):
        self.set_cfg("queue_auto", bool(self.sw_auto.get()))
        self._queue_go = False
        self._update_queue_mode()
        self._schedule()

    def toggle_queue_go(self):
        self._queue_go = not self._queue_go
        self._update_queue_mode()
        self._schedule()

    def _update_queue_mode(self):
        manual = not self.cfg.get("queue_auto", True)
        if manual:
            self.btn_startq.configure(text="Hold queue" if self._queue_go else "Start queue",
                                      fg_color=FIELD if self._queue_go else ACCENT,
                                      text_color=TEXT if self._queue_go else ON_ACCENT)
            if not self.btn_startq.winfo_ismapped():
                self.btn_startq.pack(side="left", padx=(10, 0), after=self.sw_auto)
        else:
            self.btn_startq.pack_forget()
        for it in self.items:
            if it.state == "queued" and it.text in ("Waiting in queue", HOLD_TEXT):
                it.text = HOLD_TEXT if manual and not self._queue_go and not it.force else "Waiting in queue"
                self._refresh_row(it)

    def pause_all(self):
        for it in list(self.items):
            if it.state in ("running", "queued"):
                self._item_action(it)

    def start_all(self):
        for it in list(self.items):
            if it.state in ("paused", "error"):
                self._item_action(it)

    def clear_done(self):
        for it in [i for i in self.items if i.state == "done"]:
            self._item_remove(it)

    def _refresh_header(self):
        if self.view == "Queue":
            run = sum(1 for i in self.items if i.state == "running")
            wait = sum(1 for i in self.items if i.state == "queued")
            done = sum(1 for i in self.items if i.state == "done")
            bad = sum(1 for i in self.items if i.state in ("error", "paused"))
            speed = sum(i.speed for i in self.items if i.state == "running")
            bits = []
            if run:
                bits.append(f"{run} downloading" + (f" - {human_bytes(speed)}/s" if speed else ""))
            if wait:
                bits.append(f"{wait} waiting")
            if bad:
                bits.append(f"{bad} paused")
            if done:
                bits.append(f"{done} done")
            self._wc.setw(self.qstat, text="   ".join(bits))
        elif self.view == "History":
            self._wc.setw(self.qstat, text=f"{len(self.history)} downloads")
        else:
            self._wc.setw(self.qstat, text=self._browser_stat())
        want_empty = not self.items
        if want_empty != self._empty_shown:
            self._empty_shown = want_empty
            if want_empty:
                self.qempty.pack(pady=(90, 0))
            else:
                self.qempty.pack_forget()

    def _schedule(self):
        limit = int(self.cfg.get("parallel", "2"))
        allowed = FT.queue_may_run(self.cfg)
        if not allowed:
            for it in self.items:
                if it.state == "running" and not it.force:
                    it.state, it.sched_paused = "paused", True
                    it.text = f"Paused by the schedule - continues at {self.cfg.get('sched_start')}"
                    it.cancel.set()
                    self._refresh_row(it)
                elif it.state == "queued" and not it.force and not it.text.startswith("Waiting for the schedule"):
                    it.text = f"Waiting for the schedule - starts at {self.cfg.get('sched_start')}"
                    self._refresh_row(it)
        else:
            for it in self.items:
                if it.state == "paused" and it.sched_paused:
                    it.state, it.sched_paused, it.text = "queued", False, "Waiting in queue"
                    self._refresh_row(it)
        running = sum(1 for i in self.items if i.state == "running")
        hold = not self.cfg.get("queue_auto", True) and not self._queue_go  # manual mode: wait for Start queue
        for it in self.items:
            if running >= limit:
                break
            if hold and not it.force:
                if it.state == "queued" and it.text == "Waiting in queue":
                    it.text = HOLD_TEXT
                    self._refresh_row(it)
                continue
            if it.state == "queued" and (allowed or it.force) and (it.thread is None or not it.thread.is_alive()):
                it.state, it.frac, it.text = "running", 0.0, "Starting..."
                it.cancel.clear()
                it.thread = threading.Thread(target=self._item_worker, args=(it,), daemon=True)
                it.thread.start()
                self._refresh_row(it)
                running += 1
        active = any(i.state in ("running", "queued") for i in self.items)
        if self._was_active and not active:
            self._queue_finished()
        if self._queue_go and not active:  # manual mode: the batch is done, new links wait for the next Start
            self._queue_go = False
            self._update_queue_mode()
        self._was_active = active

    def _queue_finished(self):
        if self._session_done <= 0:
            return
        done_n, self._session_done = self._session_done, 0
        self.set_status("All downloads finished.", GOOD)
        self.notify(f"All done - {done_n} download{'s' if done_n != 1 else ''} finished.")
        action = self.cfg["after"]
        if action == "Play a sound":
            try:
                import winsound

                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                self.bell()
        elif action == "Shut down the PC" and sys.platform == "win32":
            subprocess.Popen(["shutdown", "/s", "/t", "60"], creationflags=engine.NOWIN)
            if messagebox.askyesno("Video Downloader", "All downloads finished.\nThe PC shuts down in 60 seconds.\n\nCancel the shutdown?"):
                subprocess.Popen(["shutdown", "/a"], creationflags=engine.NOWIN)

    # ------------------------------------------------------------------ one download (worker thread)
    def _item_worker(self, it):
        q, cfg = self.q, it.cfg
        tag = f"[{it.id}] "
        state = {"path": None}

        def on_path(p):
            state["path"] = p
            q.put(("item_path", it.id, p))

        def progress_hook(d):
            if it.cancel.is_set():
                raise DownloadCancelled("Cancelled")
            st = d.get("status")
            info = d.get("info_dict") or {}
            if st == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                frac = min(done / total, 1.0) if total else 0
                is_audio = info.get("vcodec") in (None, "none") and info.get("acodec") not in (None, "none")
                speed = d.get("speed") or 0
                detail = f"{human_bytes(done)} of {human_bytes(total)}  -  {human_bytes(speed)}/s  -  ETA {human_time(d.get('eta'))}"
                q.put(("item_prog", it.id, frac, f"Downloading {'audio' if is_audio else 'video'}  {int(frac * 100)}%",
                       detail, speed, info.get("title")))
            elif st == "finished":
                q.put(("item_prog", it.id, 1.0, "Download finished - processing...", "", 0.0, info.get("title")))

        def pp_hook(d):
            if d.get("status") == "started":
                nice = {"Merger": "Merging video and audio", "ExtractAudio": "Converting audio",
                        "MoveFiles": "Saving file"}.get(d.get("postprocessor", ""), f"Processing ({d.get('postprocessor', '')})")
                q.put(("item_prog", it.id, 1.0, nice + "...", "", 0.0, None))
            elif d.get("status") == "finished" and d.get("postprocessor") == "MoveFiles":
                fp = (d.get("info_dict") or {}).get("filepath")
                if fp:
                    on_path(fp)

        try:
            opts = download_opts(cfg, QLogger(q, tag), progress_hook, pp_hook,
                                 limit_fn=lambda: FT.effective_limit(self.cfg))
            info = None
            with yt_dlp.YoutubeDL(opts) as ydl:
                if cfg["kind"] == "Video" and cfg["format"] == "Premiere":
                    popts = {"choice": cfg["pcodec"], "gpu": bool(cfg["gpu"]), "keep": bool(cfg["keep"]),
                             "quality": cfg["pquality"], "cfr": bool(cfg["pcfr"]), "abitrate": cfg["paudio"],
                             "suffix": bool(cfg["psuffix"]), "tonemap": bool(cfg["tonemap"]),
                             "conf_fps": cfg["conf_fps"], "conf_res": cfg["conf_res"],
                             "loudnorm": bool(cfg["loudnorm"]), "lufs": int(cfg["lufs"]),
                             "proxy": bool(cfg.get("make_proxy")), "proxy_res": cfg["proxy_res"]}
                    ydl.add_post_processor(
                        engine.PremierePP(
                            ydl, popts, set(self.encoders), it.cancel,
                            lambda f, t, dd: q.put(("item_prog", it.id, f, t, dd, 0.0, None)),
                            on_path, lambda m: q.put(("log", tag + m))),
                        when="after_move")
                info = ydl.extract_info(it.url, download=True)
            self._finish_item(it, info, state, q, tag)
            q.put(("item_end", it.id, "done", ""))
        except DownloadCancelled:
            q.put(("item_end", it.id, "paused", ""))
        except Exception as e:
            if it.cancel.is_set():
                q.put(("item_end", it.id, "paused", ""))
            else:
                q.put(("log", tag + "x " + str(e)))
                q.put(("item_end", it.id, "error", friendly_error(str(e))))

    # ------------------------------------------------------------------ presets
    def _all_presets(self):
        d = dict(FT.BUILTIN_PRESETS)
        d.update(self.cfg.get("presets") or {})
        return d

    def _refresh_presets(self):
        names = ["Custom"] + list(self._all_presets())
        self.preset_menu.configure(values=names)
        cur = self.cfg.get("preset") or "Custom"
        self.preset_var.set(cur if cur in names else "Custom")

    def _mark_custom(self):
        if self.cfg.get("preset"):
            self.cfg["preset"] = ""
            try:
                self.preset_var.set("Custom")
            except Exception:
                pass

    def _sync_main_widgets(self):
        self.folder = self.cfg["folder"]
        self.btn_folder.configure(text=short_path(self.folder) + "   >")
        self.seg_kind.set(self.cfg["kind"])
        self.seg_fmt.set(self.cfg["format"])
        self.seg_pc.set(self.cfg["pcodec"])
        self.seg_par.set(self.cfg["parallel"])
        self._apply_kind(self.cfg["kind"])

    def _on_preset(self, name):
        if name == "Custom":
            self.cfg["preset"] = ""
            return
        preset = self._all_presets().get(name)
        if not preset:
            return
        self.cfg.update(FT.apply_preset(self.cfg, preset))
        self.cfg["preset"] = name
        self._sync_main_widgets()
        save_json(CONFIG_FILE, self.cfg)
        self.set_status(f"Preset '{name}' applied.", GOOD)

    def save_preset(self):
        dlg = ctk.CTkInputDialog(text="Name for this preset (it also remembers the save folder):", title="Save preset")
        name = (dlg.get_input() or "").strip()
        if not name:
            return
        presets = dict(self.cfg.get("presets") or {})
        presets[name] = FT.preset_from_cfg(self.snapshot_cfg())
        self.cfg["presets"], self.cfg["preset"] = presets, name
        save_json(CONFIG_FILE, self.cfg)
        self._refresh_presets()
        self.set_status(f"Preset '{name}' saved.", GOOD)

    def delete_preset(self):
        name = self.preset_var.get()
        presets = dict(self.cfg.get("presets") or {})
        if name in presets:
            del presets[name]
            self.cfg["presets"], self.cfg["preset"] = presets, ""
            save_json(CONFIG_FILE, self.cfg)
            self._refresh_presets()
            self.set_status(f"Preset '{name}' deleted.", MUTED)
        elif name in FT.BUILTIN_PRESETS:
            self.set_status("Built-in presets cannot be deleted.", WARN)

    # ------------------------------------------------------------------ finishing touches per download
    def _finish_item(self, it, info, state, q, tag):
        cfg, path = it.cfg, state.get("path")
        if not path or not os.path.isfile(path):
            return
        try:
            mode, dest = cfg.get("send_mode"), (cfg.get("send_dir") or "").strip()
            if mode in ("Copy", "Move") and dest:
                q.put(("item_prog", it.id, 1.0, ("Copying" if mode == "Copy" else "Moving") + " to the project folder...",
                       "", 0.0, None))
                path = FT.send_with_proxy(path, dest, mode)
                state["path"] = path
                q.put(("item_path", it.id, path))
                q.put(("log", tag + f"{mode} -> {path}"))
            if cfg.get("credits"):
                FT.write_credits(os.path.dirname(path), FT.credit_text(info, path, it.url))
        except Exception as e:
            q.put(("log", tag + f"! could not finish (send / credits): {e}"))

    # ------------------------------------------------------------------ services: tray, browser extension
    def _default_update_repo(self):
        """Copies published from GitHub know their own repository, so they can update themselves."""
        if (self.cfg.get("app_repo") or "").strip():
            return
        try:
            repo = (ASSETS / "update_repo.txt").read_text(encoding="utf-8").strip()
        except Exception:
            return
        if re.match(r"^[\w.-]+/[\w.-]+$", repo):
            self.cfg["app_repo"] = repo
            self.cfg["app_auto_check"] = True
            save_json(CONFIG_FILE, self.cfg)

    def _read_version(self):
        try:
            return (APP_DIR / "version.txt").read_text(encoding="utf-8").strip() or "dev"
        except Exception:
            return "dev"

    def _start_services(self):
        if not self.cfg.get("ext_token"):
            self.cfg["ext_token"] = secrets.token_urlsafe(24)
            save_json(CONFIG_FILE, self.cfg)
        if self.cfg.get("ext_on", True):
            try:
                self.ext = FT.ExtServer(int(self.cfg.get("ext_port") or 38551), self.cfg["ext_token"],
                                        self._ext_add, self.app_version, self._ext_is_allowed, self._ext_pair,
                                        handlers={"defaults": self.web_defaults, "addmany": self._ext_addmany,
                                                  "probe": self._probe_for_ext, "show": lambda: self.q.put(("tray", "show"))})
                self._write_ext_config(self.ext.start())
            except Exception as e:
                self.ext = None
                self.q.put(("log", f"Browser extension link could not start: {e}"))
        self._apply_tray()

    def _ext_is_allowed(self, origin):  # server thread
        return origin in (self.cfg.get("ext_allowed") or [])

    def _ext_pair(self, origin):  # server thread: wait for the answer given in the main window
        ev, box = threading.Event(), {"ok": False}
        self.q.put(("ext_pair", origin, ev, box))
        ev.wait(120)
        return box["ok"]

    def _ext_add(self, url, mode, opts=None, title=""):  # runs in the server thread
        ev, box = threading.Event(), {"ok": True, "message": "Sent to Video Downloader."}
        self.q.put(("ext_add", url, mode, opts or {}, title, ev, box))
        ev.wait(10)
        return box

    def _ext_addmany(self, items, opts):  # server thread
        ev, box = threading.Event(), {"ok": True, "message": "Sent to Video Downloader."}
        self.q.put(("ext_addmany", items, opts, ev, box))
        ev.wait(20)
        return box

    def _write_ext_config(self, port):
        d = APP_DIR / "extension"
        if d.is_dir():
            try:
                (d / "config.json").write_text(json.dumps({"port": port, "token": self.cfg["ext_token"]}),
                                                encoding="utf-8")
            except Exception:
                pass

    def _handle_ext_add(self, url, mode, opts, title, ev, box):
        try:
            opts = dict(opts or {})
            if mode == "audio" and not opts.get("kind"):
                opts["kind"] = "Audio"
            ok, msg = self._add_from_web(url, title, opts, "your browser")
            box.update(ok=ok, message=msg)
            if ok:
                self.notify("Added to the queue from your browser.")
            else:
                self.set_status(msg, WARN)
        finally:
            ev.set()

    def _apply_tray(self):
        want = bool(self.cfg.get("tray_icon", True))
        if want and self.tray is None:
            t = Tray(str(ASSETS / "logo.png"), lambda action: self.q.put(("tray", action)))
            if t.start():
                self.tray = t
        elif not want and self.tray is not None:
            self.tray.stop()
            self.tray = None

    # ------------------------------------------------------------------ the WebView2 main window
    def _want_web(self):
        if os.environ.get("VD_UI") == "classic" or self.cfg.get("ui_mode") == "Classic":
            return False
        if os.environ.get("VD_UI") == "web":
            return True
        return sys.platform == "win32" and webbridge.available()

    def _web_tick(self):
        if self.web is not None:
            try:
                self.web.push()
            except Exception as e:
                self.log_line(f"window update: {e}")
        self.after(120, self._web_tick)

    def web_failed(self, why=""):
        """The new window could not run (no WebView2, crash): fall back to the classic window."""
        if self.web is None:
            return
        web, self.web = self.web, None
        web.ready = False
        try:
            web.stop()
        except Exception:
            pass
        if self.browser is not None and self.browser.embedded:
            self.browser.stop()  # it lived inside the window that is gone
            self._br_ready = False
        why = "pywebview is not installed" if why == "missing" else why
        self.log_line("The new window stopped" + (f" ({why})" if why else "") + " - using the classic window.")
        self._hist_sig = None
        if self.view == "History":
            self._render_history()
        self._reveal()

    def notify(self, text):
        if self.cfg.get("notify", True) and self.tray is not None:
            self.tray.notify(text)

    def _reveal(self):
        """Shows the window once it is completely built (a see-through fade would slow every redraw on Windows)."""
        self.update_idletasks()
        self.deiconify()

    def _hidden_start_done(self):
        if self.tray is not None:
            self.notify("Video Downloader opened for your browser. It keeps running in the tray.")
        elif self.web is not None:
            self.web.send(t="show")
        else:
            self.iconify()  # no tray icon: keep it on the taskbar instead

    def _show_window(self):
        if self.web is not None:
            self.web.send(t="show")
            return
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    # ------------------------------------------------------------------ speed graph
    def _graph_tick(self):
        total = sum(i.speed for i in self.items if i.state == "running")
        self._speed_hist = (self._speed_hist + [total])[-60:]
        if self.view == "Queue":
            self._draw_graph_safe()
        self.after(1000, self._graph_tick)

    def _draw_graph_safe(self):
        try:
            self._draw_graph()
        except Exception as e:  # a drawing problem must never stop the timer
            self.log_line(f"graph: {e}")

    def _draw_graph(self):
        if self.web is not None:
            return
        c = self.graph
        w, h = max(c.winfo_width(), 200), 64
        dark = ctk.get_appearance_mode() == "Dark"
        bg, line, fill, txt = T["GRAPH"][1 if dark else 0]
        c.configure(bg=bg)
        c.delete("all")
        data = self._speed_hist
        peak = max(max(data), 1 << 20)
        pts = [(i * (w - 2) / (len(data) - 1), h - 4 - (v / peak) * (h - 22)) for i, v in enumerate(data)]
        c.create_polygon([(0, h)] + pts + [(w, h)], fill=fill, outline="")
        c.create_line(pts, fill=line, width=2, smooth=True)
        c.create_text(8, 8, anchor="nw", fill=txt, font=(FONT, 10),
                      text=f"{human_bytes(data[-1])}/s now     peak {human_bytes(max(data))}/s   (last minute)")

    # ------------------------------------------------------------------ window look (theme + live glass)
    def _apply_window_style(self):
        try:
            dark = ctk.get_appearance_mode() == "Dark"
            i = 1 if dark else 0
            self._mode_seen = dark
            GL.style_titlebar(self, dark, caption=BG[i], text=TEXT[i])
            docked = (self.view == "Browser" and self.browser is not None and self.browser.embedded
                      and self.browser.running())
            if self._glass_want and not docked:  # a docked web page cannot draw inside a see-through window
                self.glass_on = GL.enable_glass(self, BG[i], T["TINT"][i], T["TINT_ALPHA"])
            elif self.glass_on:
                GL.disable_glass(self)
                self.glass_on = False
            GL.set_composited(self, False)  # clears the old off-screen drawing mode (it left ghost images)
            if self.glass_on:  # keep the mouse from reaching the window behind the see-through gaps
                if self._shield is None:
                    self._shield = GL.InputShield(self, self._split_press, self._split_drag, self._split_release,
                                                  self._over_splitter)
                self._shield.start()
            elif self._shield is not None:
                self._shield.stop()
            self.br_host.configure(bg=CARD[i])
        except Exception as e:
            self.log_line(f"window style: {e}")

    def _style_tick(self):
        dark = ctk.get_appearance_mode() == "Dark"
        if dark != self._mode_seen:  # light / dark changed (also when it follows Windows)
            self._apply_window_style()
            if self.browser is not None:
                self.browser.send(cmd="look", dark=dark)
        self.after(1500, self._style_tick)

    # ------------------------------------------------------------------ built-in browser
    def _build_browser_view(self, body):
        self.bview = ctk.CTkFrame(body, fg_color="transparent")
        self.bview.grid(row=0, column=0, sticky="nsew")
        self.bview.grid_remove()
        tb = ctk.CTkFrame(self.bview, fg_color=FIELD, corner_radius=R_FIELD, border_width=FIELD_BORDER_W,
                          border_color=FIELD_BORDER_C)
        tb.pack(fill="x", padx=12, pady=(2, 8))

        def nav_btn(text, cmd, tip_w=34, size=17):
            return ctk.CTkButton(tb, text=text, width=tip_w, height=32, corner_radius=R_SMALL, fg_color="transparent",
                                 hover_color=SEG_HOVER, text_color=TEXT, text_color_disabled=SEP,
                                 font=(FONT_B, size, FONT_BW), command=cmd)

        self.br_back = nav_btn("‹", lambda: self._br_cmd("back"), size=20)
        self.br_back.pack(side="left", padx=(4, 0), pady=4)
        self.br_fwd = nav_btn("›", lambda: self._br_cmd("forward"), size=20)
        self.br_fwd.pack(side="left", pady=4)
        nav_btn("↻", lambda: self._br_cmd("reload"), size=15).pack(side="left", pady=4)
        nav_btn("⌂", self.browser_home, size=15).pack(side="left", pady=4)
        self.br_vids = ctk.CTkButton(tb, text="Videos", width=96, height=32, corner_radius=R_SMALL, fg_color="transparent",
                                     hover_color=SEG_HOVER, text_color=ACCENT, font=(FONT_B, 12, FONT_BW),
                                     command=self._videos_menu)
        self.br_vids.pack(side="right", padx=(0, 4), pady=4)
        self.br_addr = ctk.CTkEntry(tb, height=32, corner_radius=R_SMALL, fg_color=CARD, border_width=0, text_color=TEXT,
                                    placeholder_text="Search YouTube or type a web address", font=(FONT, 13))
        self.br_addr.pack(side="left", fill="x", expand=True, padx=6, pady=4)
        self.br_addr.bind("<Return>", lambda e: self.browser_go())
        self.br_back.configure(state="disabled")
        self.br_fwd.configure(state="disabled")

        dark = ctk.get_appearance_mode() == "Dark"
        self.br_host = tk.Frame(self.bview, bg=CARD[1 if dark else 0], highlightthickness=0, bd=0)
        self.br_host.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.br_host.bind("<Configure>", lambda e: self._place_browser())
        self.br_note = ctk.CTkFrame(self.br_host, fg_color="transparent")
        self.br_note_title = ctk.CTkLabel(self.br_note, text="", font=(FONT_B, 17, FONT_BW), text_color=TEXT)
        self.br_note_title.pack()
        self.br_note_text = ctk.CTkLabel(self.br_note, text="", font=(FONT, 13), text_color=MUTED, justify="center",
                                         wraplength=380)
        self.br_note_text.pack(pady=(6, 10))
        self.br_note_btn = ctk.CTkButton(self.br_note, text="", height=36, corner_radius=big_radius(36), fg_color=ACCENT,
                                         hover_color=ACCENT_H, text_color=ON_ACCENT, font=(FONT_B, 13, FONT_BW))
        self._br_note("Browser", "Opens when you choose the Browser tab.")

    def _br_note(self, title, text=None, button=None, command=None):
        self._br_note_state = None if title is None else (title, text or "", button or "")
        self._br_note_cmd = command
        if title is None:
            self.br_note.place_forget()
            return
        self.br_note_title.configure(text=title)
        self.br_note_text.configure(text=text or "")
        if button:
            self.br_note_btn.configure(text=button, command=command)
            self.br_note_btn.pack()
        else:
            self.br_note_btn.pack_forget()
        self.br_note.place(relx=0.5, rely=0.45, anchor="center")

    def _browser_stat(self):
        if not self._br_ready:
            return ""
        if self._br_url.startswith("file:"):
            return "Home"
        host = urllib.parse.urlparse(self._br_url).netloc.replace("www.", "")
        n = len(self._br_items)
        return f"{host}   -   {n} video{'s' if n != 1 else ''} found" if host else ""

    def _ensure_browser(self):
        if self.view != "Browser":
            return
        if not browser_available():
            self._br_note("One more part is needed",
                          "The built-in browser uses Microsoft Edge WebView2 through the 'pywebview' package.\n"
                          "Run command.bat again - it installs both.")
            return
        if self.browser is None:
            self.browser = BrowserHost(lambda ev: self.q.put(("br", ev)))
        if self.browser.running():
            self.browser.set_visible(True)
            self._place_browser()
            return
        self._br_ready = False
        embedded = self.cfg.get("browser_mode") == "Inside the app"
        dark = ctk.get_appearance_mode() == "Dark"
        self.br_host.update_idletasks()
        self._br_note("Starting the browser...", "Your sign-ins are kept between sessions.")
        try:
            parent = (self.web.hwnd if self.web is not None else self.br_host.winfo_id()) if embedded else 0
            self.browser.start(parent, self.cfg.get("browser_home") or "start",
                               T["WEB"], dark, bool(self.cfg.get("browser_hover", True)), CARD[1 if dark else 0],
                               self.cfg.get("picker_style", "Ring"))
        except Exception as e:
            self._br_note("The browser could not start", str(e), "Try again", self._ensure_browser)
        self._br_sig = None

    def _place_browser(self):
        b = self.browser
        if b is None or not b.embedded:
            return
        if self.web is not None:
            r = self.web.rect
            if r and r[2] > 10 and r[3] > 10:
                b.place(r[2], r[3], 0, r[0], r[1])
            return
        try:
            scale = ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            scale = 1.0
        b.place(self.br_host.winfo_width(), self.br_host.winfo_height(), int(R_FIELD * scale) if R_FIELD > 4 else 0)

    def _br_cmd(self, cmd, **kw):
        if self.browser is not None:
            self.browser.send(cmd=cmd, **kw)

    def browser_go(self):
        text = self.br_addr.get().strip()
        if not text:
            return
        if re.match(r"^https?://", text, re.I):
            url = text
        elif re.match(r"^[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?$", text):
            url = "https://" + text
        else:
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(text)
        self._br_cmd("nav", url=url)
        self.focus_set()

    def browser_home(self):
        home = (self.cfg.get("browser_home") or "start").strip()
        self._br_cmd("nav", url=home if re.match(r"^https?://", home, re.I) else "start")

    def toggle_wide(self):
        on = not self._wide
        self.cfg["browser_wide"] = on
        save_json(CONFIG_FILE, self.cfg)
        self._set_wide(on)

    def _set_wide(self, on):
        if self.web is not None:
            self._wide = on
            return
        if on == self._wide:
            return
        self._wide = on
        if on:
            self.left_wrap.grid_remove()
            self.splitter.grid_remove()
            self.right.grid_configure(column=0, columnspan=3, padx=22)
        else:
            self.left_wrap.grid()
            self.splitter.grid()
            self.right.grid_configure(column=2, columnspan=1, padx=(0, 22))
        self.btn_wide.configure(text="Normal view" if on else "Wide view")
        self.after(60, self._place_browser)

    def _videos_menu(self):
        dark = ctk.get_appearance_mode() == "Dark"
        i = 1 if dark else 0
        m = tk.Menu(self, tearoff=0, bg=CARD[i], fg=TEXT[i], activebackground=ACCENT[i], activeforeground=ON_ACCENT[i],
                    bd=0, font=(FONT, 10))
        if self._br_page_video:
            m.add_command(label="This video - choose quality and options...", command=lambda: self._br_cmd(
                "post", data={"t": "open", "url": self._br_url, "title": self._br_title}))
            m.add_command(label="This video - add with the current settings",
                          command=lambda: self._browser_add(self._br_url, self._br_title, {}))
            m.add_separator()
        m.add_command(label="Select videos on this page (one list, one set of options)...",
                      command=lambda: self._br_cmd("post", data={"t": "select"}))
        m.add_separator()
        items = [x for x in self._br_items if FT.video_key(x["url"]) != FT.video_key(self._br_url)][:30]
        if items:
            m.add_command(label=f"Add all {len(items)} below to the queue",
                          command=lambda: [self._browser_add(x["url"], x["title"], {}, quiet=True) for x in items])
            for x in items:
                m.add_command(label=clip(x["title"] or x["url"], 70), command=lambda x=x: self._browser_add(x["url"], x["title"], {}))
        if not items and not self._br_page_video:
            m.add_command(label="No videos found on this page yet", state="disabled")
        try:
            m.tk_popup(self.br_vids.winfo_rootx(), self.br_vids.winfo_rooty() + self.br_vids.winfo_height())
        finally:
            m.grab_release()

    def web_defaults(self):
        """What the download picker on web pages starts with (any thread)."""
        keys = ("kind", "vq", "aq", "format", "pcodec", "subs", "embed", "save_thumb", "sponsorblock")
        return {"opts": {k: self.cfg.get(k) for k in keys},
                "ui": {"style": self.cfg.get("picker_style", "Ring"), "hover": bool(self.cfg.get("browser_hover", True)),
                       "theme": T["WEB"], "dark": bool(self._mode_seen)}}

    def _sync_browser_defaults(self):
        if not self._br_ready or self.browser is None:
            return
        data = self.web_defaults()
        sig = json.dumps(data, sort_keys=True)
        if sig != self._br_sig:
            self._br_sig = sig
            self.browser.send(cmd="defaults", data=data)

    def _browser_toast(self, text, kind="good"):
        self._br_cmd("post", data={"t": "toast", "text": text, "kind": kind})

    def _web_cfg(self, opts):
        """Download settings for a pick made in a web page (built-in browser or extension)."""
        cfg = self.snapshot_cfg()
        cfg["trim_on"] = False  # a clip range typed in the main window is not meant for web picks
        for k in ("kind", "vq", "aq", "format", "pcodec"):
            if opts.get(k) in CHOICES[k]:
                cfg[k] = opts[k]
        for k in ("subs", "embed", "save_thumb", "sponsorblock"):
            if k in opts:
                cfg[k] = bool(opts[k])
        return cfg

    def _add_from_web(self, url, title, opts, source="the browser"):
        """Adds one video picked on a web page. Returns (ok, message for the page)."""
        cfg = self._web_cfg(opts)
        if is_playlist_url(url):
            self._show_window()
            self.open_playlist(url)
            return True, "Playlist opened in Video Downloader - pick the videos there."
        if not shutil.which("ffmpeg"):
            self.set_status("ffmpeg is missing. Run command.bat.", BAD)
            return False, "ffmpeg is missing - run command.bat again"
        self._skip_note = ""
        title = (title or "").strip()
        if self.add_item(url, title if title and not title.startswith("http") else None, cfg):
            waiting = sum(1 for i in self.items if i.state in ("queued", "running"))
            what = cfg["aq"] if cfg["kind"] == "Audio" else f"{cfg['vq']} {cfg['format']}"
            self.set_status(f"Added from {source}: {clip(title or url, 60)}", GOOD)
            hold = "" if self.cfg.get("queue_auto", True) else "  ·  press Start queue in the app"
            return True, f"Added to the queue  ·  {what}  ·  {waiting} in queue{hold}"
        return False, self._skip_note or "Not added."

    def _add_many_from_web(self, items, opts, source="the browser"):
        added, skipped = 0, 0
        for it in items:
            if is_playlist_url(it["url"]):
                skipped += 1
                continue
            ok, _ = self._add_from_web(it["url"], it.get("title", ""), opts, source)
            added += ok
            skipped += not ok
        if added:
            self.set_status(f"Added {added} video{'s' if added != 1 else ''} from {source}.", GOOD)
            self.notify(f"Added {added} videos to the queue.")
        msg = f"Added {added} video{'s' if added != 1 else ''} to the queue"
        if skipped:
            msg += f"  ·  {skipped} skipped (already queued or downloaded)"
        return added > 0, msg

    def _browser_add(self, url, title, opts, quiet=False):
        ok, msg = self._add_from_web(url, title, opts)
        if not quiet:
            self._browser_toast(msg, "good" if ok else ("bad" if "ffmpeg" in msg else "warn"))

    def _probe(self, url):
        key = FT.video_key(url)
        hit = self._probe_cache.get(key)
        if hit and time.time() - hit[0] < 900:
            return self._br_cmd("post", data={"t": "probe", "data": dict(hit[1], url=url)})
        if key in self._probing or len(self._probing) > 3:
            return
        self._probing.add(key)
        threading.Thread(target=self._probe_worker, args=(url, self.snapshot_cfg()), daemon=True).start()

    def _probe_worker(self, url, cfg):
        self.q.put(("probe_done", url, probe_url(url, cfg)))

    def _probe_for_ext(self, url):  # extension server thread: answers directly (with the same cache)
        key = FT.video_key(url)
        hit = self._probe_cache.get(key)
        if hit and time.time() - hit[0] < 900:
            return dict(hit[1], url=url)
        data = probe_url(url, dict(self.cfg))
        if data.get("ok"):
            self._probe_cache[key] = (time.time(), data)
        return data

    def _probe_done(self, url, data):
        key = FT.video_key(url)
        self._probing.discard(key)
        if data.get("ok"):
            self._probe_cache[key] = (time.time(), data)
        self._br_cmd("post", data={"t": "probe", "data": data})

    def _on_browser_event(self, ev):
        kind = ev.get("ev")
        if self.browser is None:
            return  # a late message from a browser that was already stopped
        if kind == "ready":
            self._br_ready = True
            self._br_sig = None
            self._sync_browser_defaults()
            self._br_cmd("look", dark=ctk.get_appearance_mode() == "Dark")
            if ev.get("embedded"):
                self._br_note(None)
                self._place_browser()
                self.browser.set_visible(self.view == "Browser")
            else:
                self._br_note("The browser is open in its own window", "Use the bar above to move around, or switch to "
                              "'Inside the app' in Settings > Browser.", "Show it", lambda: self._br_cmd("show"))
            self._apply_window_style()
        elif kind == "nav":
            self._br_url, self._br_title = ev.get("url", ""), ev.get("title", "")
            if self.focus_get() is not self.br_addr._entry:
                self.br_addr.delete(0, "end")
                if not self._br_url.startswith("file:"):  # on the home page the bar stays empty for typing
                    self.br_addr.insert(0, self._br_url)
            self.br_back.configure(state="normal" if ev.get("back") else "disabled")
            self.br_fwd.configure(state="normal" if ev.get("fwd") else "disabled")
        elif kind == "videos":
            self._br_items = ev.get("items") or []
            self._br_page_video = bool(ev.get("page"))
            n = int(ev.get("count") or 0)
            self.br_vids.configure(text=f"{n} video{'s' if n != 1 else ''}  ▾" if n else "Videos  ▾")
        elif kind == "add":
            self._browser_add(ev.get("url", ""), ev.get("title", ""), ev.get("opts") or {})
        elif kind == "addmany":
            ok, msg = self._add_many_from_web(ev.get("items") or [], ev.get("opts") or {})
            self._browser_toast(msg, "good" if ok else "warn")
        elif kind == "probe":
            self._probe(ev.get("url", ""))
        elif kind == "fullscreen":
            if ev.get("on"):
                self._set_wide(True)
            elif not self.cfg.get("browser_wide"):
                self._set_wide(False)
        elif kind == "fatal":
            if ev.get("msg") == "missing":
                self._br_note("One more part is needed", "The built-in browser needs the 'pywebview' package. "
                              "Run command.bat again - it installs it.")
            else:
                self._br_note("The browser could not start", ev.get("msg", ""), "Try again", self._ensure_browser)
            self.log_line("Browser: " + str(ev.get("detail") or ev.get("msg")))
        elif kind == "exit":
            self._br_ready = False
            self._br_items, self._br_page_video = [], False
            self.br_vids.configure(text="Videos  ▾")
            self._br_note("The browser was closed", "Your sign-ins and history are kept.", "Open again",
                          self._ensure_browser)
            self._apply_window_style()

    def restart_browser(self):
        if self.browser is not None:
            self.browser.stop()
            self._br_ready = False
        if self.view == "Browser":
            self.after(400, self._ensure_browser)

    def clear_browser_data(self):
        if self.browser is not None:
            self.browser.stop()
            self._br_ready = False

        def wipe():
            time.sleep(2.5)  # let WebView2 release its files
            shutil.rmtree(BROWSER_DIR, ignore_errors=True)
            self.q.put(("log", "Browser data cleared."))

        threading.Thread(target=wipe, daemon=True).start()
        self._br_note("Browsing data cleared", "Cookies, sign-ins and history were removed.", "Open the browser",
                      self._ensure_browser)

    def check_app_update(self, silent=False):
        repo = (self.cfg.get("app_repo") or "").strip()
        if "/" not in repo:
            if not silent:
                self.set_status("Enter your GitHub repository (owner/name) in Settings > Advanced first.", WARN)
            return
        if self._app_updating:
            return
        self._app_updating = True
        self.cfg["last_app_check"] = time.time()
        if not silent:
            self.set_status("Checking for a new version of the app...", MUTED)
        threading.Thread(target=self._app_update_check, args=(repo, silent), daemon=True).start()

    def _app_update_check(self, repo, silent):
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                         headers={"User-Agent": "VideoDownloader", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                j = json.loads(r.read())
            tag = j.get("tag_name", "")
            asset = next((a for a in j.get("assets", []) if a.get("name", "").lower().endswith("setup.exe")), None)
            if not FT.is_newer(tag, self.app_version):
                self.q.put(("app_update", "none", tag, "", silent))
            elif not asset:
                self.q.put(("app_update", "noasset", tag, "", silent))
            else:
                self.q.put(("app_update", "found", tag, asset["browser_download_url"], silent))
        except Exception as e:
            self.q.put(("app_update", "error", str(e)[:120], "", silent))

    def install_app_update(self, source):
        """source: a URL or the path of a VideoDownloader-Setup.exe on this PC."""
        if self.any_running():
            self.set_status("Pause or finish the running downloads first, then install the update.", WARN)
            return
        self._app_updating = True
        threading.Thread(target=self._app_install_worker, args=(source,), daemon=True).start()

    def _app_install_worker(self, source):
        try:
            path = source
            if str(source).startswith("http"):
                path = os.path.join(tempfile.gettempdir(), "VideoDownloader-Setup-update.exe")
                last = [0.0]

                def prog(done, total):
                    if time.time() - last[0] > 0.5:
                        last[0] = time.time()
                        self.q.put(("app_update", "progress", f"{done / 1048576:.0f} / {total / 1048576:.0f} MB", "", False))

                engine.download_file(source, path, 16, prog)
            self.q.put(("app_update", "run", path, "", False))
        except Exception as e:
            self.q.put(("app_update", "error", str(e)[:120], "", False))

    def _handle_app_update(self, msg):
        _, what, a, b, silent = msg
        if what == "progress":
            self.set_status(f"Downloading the update...  {a}", MUTED)
            return
        if what == "run":
            self.set_status("Installing the update - the app restarts in a moment...", GOOD)
            self.after(800, lambda: self._run_installer(a))
            return
        self._app_updating = False
        if what == "none":
            if not silent:
                self.set_status(f"You have the latest version ({self.app_version}).", GOOD)
        elif what == "noasset":
            if not silent:
                self.set_status(f"Release {a} has no ...Setup.exe file attached.", WARN)
        elif what == "error":
            if not silent:
                self.set_status(f"Could not check for app updates: {a}", BAD)
        elif what == "found":
            if silent:
                self.set_status(f"App update {a} is available - Settings > Advanced > Check for app update.", GOOD)
                self.notify(f"App update {a} is available.")
            elif messagebox.askyesno("Video Downloader", f"Version {a} is available (you have {self.app_version}).\n\n"
                                     "Install it now? The app restarts."):
                self.install_app_update(b)

    def _run_installer(self, path):
        py, app = sys.executable, str(Path(__file__).resolve())
        cmd = f'cmd /c ""{path}" /SILENT /SUPPRESSMSGBOXES /NORESTART /SP- && start "" "{py}" "{app}""'
        try:
            subprocess.Popen(cmd, shell=True, creationflags=0x00000008 | 0x00000200)
        except Exception as e:
            self._app_updating = False
            self.set_status(f"Could not start the installer: {e}", BAD)
            return
        self._quit()

    def _find(self, item_id):
        return next((i for i in self.items if i.id == item_id), None)

    # ------------------------------------------------------------------ message pump
    def _poll(self):
        try:
            for _ in range(200):
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "ui":
                    if self.web is not None:
                        self.web.handle(msg[1])
                    continue
                if kind == "item_prog":
                    _, iid, frac, text, detail, speed, title = msg
                    it = self._find(iid)
                    if it and it.state == "running":
                        it.frac, it.speed = frac, speed
                        it.text = f"{text}   -   {detail}" if detail else text
                        if title and it.title != title and (it.title == it.url or it.title.startswith("http")):
                            it.title = title
                        self._refresh_row(it)
                elif kind == "item_path":
                    it = self._find(msg[1])
                    if it:
                        it.path = msg[2]
                elif kind == "item_end":
                    _, iid, result, text = msg
                    it = self._find(iid)
                    if it:
                        it.speed = 0.0
                        if result == "done":
                            it.state, it.frac = "done", 1.0
                            it.text = "Done  -  " + short_path(it.path or self.folder, 70)
                            self._session_done += 1
                            self.add_history(it)
                        elif it.state == "running":
                            if result == "error":
                                it.state, it.text = "error", text
                            else:
                                it.state, it.text = "paused", "Paused - press Resume (progress is kept)"
                        self._refresh_row(it)
                        self._refresh_header()
                        self.save_queue()
                elif kind == "tray":
                    act = msg[1]
                    if act == "show":
                        self._show_window()
                    elif act == "pause":
                        self.pause_all()
                    elif act == "start":
                        self.start_all()
                    elif act == "quit":
                        self._quit()
                        return
                elif kind == "ext_pair":
                    _, origin, ev, box = msg
                    if self._pair_busy:
                        ev.set()
                        continue
                    self._pair_busy = True
                    self._show_window()
                    ok = messagebox.askyesno(
                        "Video Downloader",
                        "A browser extension wants to send downloads to this app.\n\nExtension: " + origin +
                        "\n\nAllow it?\n(Choose Yes only if you just used the Video Downloader button or menu in your browser.)")
                    self._pair_busy = False
                    if ok:
                        allowed = list(self.cfg.get("ext_allowed") or [])
                        if origin not in allowed:
                            allowed.append(origin)
                        self.cfg["ext_allowed"] = allowed
                        save_json(CONFIG_FILE, self.cfg)
                    box["ok"] = bool(ok)
                    ev.set()
                elif kind == "ext_add":
                    self._handle_ext_add(*msg[1:])
                elif kind == "ext_addmany":
                    _, items, opts, ev, box = msg
                    try:
                        ok, text = self._add_many_from_web(items, opts, "your browser")
                        box.update(ok=ok, message=text)
                    finally:
                        ev.set()
                elif kind == "br":
                    self._on_browser_event(msg[1])
                elif kind == "probe_done":
                    self._probe_done(msg[1], msg[2])
                elif kind == "app_update":
                    self._handle_app_update(msg)
                elif kind == "log":
                    self.log_line(msg[1])
                elif kind == "footer":
                    self.footer.configure(text=msg[1], text_color=msg[2])
                elif kind == "upd_end":
                    _, ok, silent, running, now = msg
                    self.updating = False
                    if ok:
                        self.cfg["last_update_check"] = time.time()
                        save_json(CONFIG_FILE, self.cfg)
                    if ok and now != running:
                        self.set_status(f"Updated yt-dlp to {now} - restarting...", GOOD)
                        if not self.any_running():
                            self.after(1500, self.restart)
                    elif ok and not silent:
                        self.set_status(f"yt-dlp is up to date ({running}).", GOOD)
                    elif not ok and not silent:
                        self.set_status("Update failed - check your internet connection (see details).", BAD)
                elif kind == "info":
                    _, data, img = msg
                    self.btn_fetch.configure(state="normal", text="Fetch Video")
                    self.info_title.configure(text=data["title"])
                    self.info_meta.configure(text=data["meta"] or " ")
                    self.info_badge.configure(text=data["badge"])
                    self._info_thumb = data.get("thumb")
                    if img is not None:
                        self._thumb_ref = ctk.CTkImage(light_image=img, dark_image=img, size=(160, 90))
                        self.thumb.configure(image=self._thumb_ref)
                elif kind == "info_error":
                    self.btn_fetch.configure(state="normal", text="Fetch Video")
                    self.info_title.configure(text="Could not load info")
                    self.info_meta.configure(text=msg[1])
                    self.log_line(msg[2])
                elif kind == "playlist":
                    self.btn_pl.configure(state="normal", text="Playlist...")
                    self.set_status(" ", MUTED)
                    done = self._done_keys() if self.cfg.get("skip_dupes") else set()
                    if self.web is not None:
                        self.web.open_playlist(msg[1], msg[2], done)
                    else:
                        PlaylistPicker(self, msg[1], msg[2], lambda sel, t=msg[1]: self.add_entries(sel, t),
                                       done_keys=done)
                elif kind == "playlist_error":
                    self.btn_pl.configure(state="normal", text="Playlist...")
                    self.set_status(msg[1], BAD)
        except queue.Empty:
            pass
        self._schedule()
        self._refresh_header()
        self._sync_browser_defaults()
        self.after(100, self._poll)


# ----------------------------------------------------------------------------- one copy at a time + videodownloader://
_INSTANCE = None


def take_instance_lock(wait=0.0):
    """True if this is the only running copy. With wait, keeps trying (used right after a restart)."""
    global _INSTANCE
    if sys.platform != "win32":
        return True
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    end = time.time() + wait
    while True:
        h = k32.CreateMutexW(None, False, "Local\\VideoDownloaderApp-6B1F4C2E")
        if h and ctypes.get_last_error() != 183:  # 183 = already exists
            _INSTANCE = h
            return True
        if h:
            k32.CloseHandle(ctypes.c_void_p(h))
        if time.time() >= end:
            return False
        time.sleep(0.25)


def release_instance_lock():
    global _INSTANCE
    if _INSTANCE and sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_INSTANCE))
    _INSTANCE = None


def wake_running_copy():
    """Asks the copy that is already running to show its window."""
    cfg = load_config()
    port = int(cfg.get("ext_port") or 38551)
    for p in range(port, port + 6):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{p}/show", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json", "X-VD-Token": cfg.get("ext_token", "")})
            with urllib.request.urlopen(req, timeout=1.5) as r:
                if r.status == 200:
                    return True
        except Exception:
            continue
    return False


def register_protocol():
    """Lets the browser extension open the app with a videodownloader:// link (this Windows user only)."""
    if sys.platform != "win32":
        return
    import winreg

    exe = Path(sys.executable)
    if exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")
    cmd = f'"{exe}" "{APP_DIR / "app.py"}" --tray "%1"'
    base = r"Software\Classes\videodownloader"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as k:
            try:
                if winreg.QueryValueEx(k, "")[0] == cmd:
                    return
            except OSError:
                pass
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Video Downloader")
            winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\DefaultIcon") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(ASSETS / "app.ico"))
    except OSError:
        pass


if __name__ == "__main__":
    _args = sys.argv[1:]
    _quiet = any(a == "--tray" or a.lower().startswith("videodownloader:") for a in _args)
    if not take_instance_lock(wait=15 if "--restarted" in _args else 0):
        if not _quiet:
            wake_running_copy()  # opened again from the Start menu: bring the running window forward
        sys.exit(0)
    register_protocol()
    App(start_hidden=_quiet).mainloop()
