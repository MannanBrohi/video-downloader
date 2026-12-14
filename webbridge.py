"""Connects the engine (app.py, running out of sight) to the fast main window (ui.py, WebView2).

The engine keeps all logic. This bridge:
  * starts ui.py and reads its commands (they run on the engine's own thread, through app.q),
  * every 120 ms sends the window whatever changed (queue rows, status, info card, history, browser state).
"""
import json
import os
import subprocess
import sys
import threading
import time

import customtkinter as ctk

import features as FT
from theme import (ACCENT, APP_DIR, AUDIO_Q, BAD, BG, CHOICES, CONFIG_FILE, DATA_DIR, FORMATS, GOOD, PARALLEL,
                   PCODECS, PICKER_STYLES, T, THEME_NAMES, THEMES, VIDEO_Q, WARN, clip, human_bytes, save_json, short_path)

CREATE_NO_WINDOW = 0x08000000
PREM_NOTES = {
    "H.264": "Plays in every Premiere version. Already-compatible files are only re-wrapped. Above 4K it switches to HEVC.",
    "HEVC": "Smaller files, great for 4K and 8K. Needs a reasonably modern Premiere / GPU.",
    "ProRes": "Smoothest editing, but files get very big. Saved as .mov.",
}


COLOR_KEYS = ("BG", "CARD", "FIELD", "SEP", "TEXT", "MUTED", "ACCENT", "ACCENT_H", "ON_ACCENT", "GOOD", "WARN", "BAD",
              "SEG_SEL", "SEG_HOVER", "SWITCH_OFF", "KNOB", "BORDER_C", "FIELD_BORDER_C", "BTN_BORDER_C")


def palettes():
    """Every theme's colours, corners and fonts as CSS variables, so the window matches theme.py exactly."""
    out = {}
    for th in THEMES.values():
        modes = {}
        for mode, i in (("light", 0), ("dark", 1)):
            v = {"--" + k.lower().replace("_", "-"): th[k][i] for k in COLOR_KEYS}
            v["--graph-bg"], v["--graph-line"], v["--graph-fill"], v["--graph-text"] = th["GRAPH"][i]
            modes[mode] = v
        modes["common"] = {
            "--r-card": f"{th['R_CARD']}px", "--r-field": f"{th['R_FIELD']}px", "--r-small": f"{th['R_SMALL']}px",
            "--r-big": f"{th['R_BIG']}px", "--r-seg": f"{th['R_SEG']}px", "--border-w": f"{th['BORDER_W']}px",
            "--field-border-w": f"{th['FIELD_BORDER_W']}px", "--btn-border-w": f"{th['BTN_BORDER_W']}px",
            "--font": f"'{th['FONT']}', 'Segoe UI', system-ui, sans-serif",
            "--font-b": f"'{th['FONT_B']}', 'Segoe UI Semibold', 'Segoe UI', system-ui, sans-serif",
            "--font-bw": "700" if th["FONT_BW"] == "bold" else "600", "--mono": f"'{th['MONO']}', Consolas, monospace"}
        out[th["WEB"]] = modes
    return out


def available():
    try:
        import importlib.util

        return importlib.util.find_spec("webview") is not None
    except Exception:
        return False


class WebBridge:
    def __init__(self, app):
        self.app = app
        self.proc = None
        self.hwnd = 0
        self.ready = False
        self._lock = threading.Lock()
        self._sent = {}
        self._logs = []
        self.rect = None  # where the page wants the built-in browser (x, y, w, h in window pixels)
        self._asks, self._ask_n = {}, 0
        self._settings = None
        self._pl = None  # the playlist being picked: (title, entries)

    # ------------------------------------------------------------------ questions, Settings, playlists in the page
    def ask(self, text, then):
        self._ask_n += 1
        self._asks[self._ask_n] = then
        self.send(t="ask", id=self._ask_n, text=text)

    def settings(self):
        if self._settings is None:
            from settings_web import SettingsRecorder

            self._settings = SettingsRecorder(self.app, self)
        return self._settings

    def open_settings(self, page=None):
        s = self.settings()
        self.send(t="settings", page=s.render(page or s.current), open=True)
        self.send(t="show")

    def open_playlist(self, title, entries, done_keys):
        self._pl = (title, entries)
        rows = [{"i": i, "n": e.get("index"), "title": e.get("title") or e.get("url"), "dur": e.get("duration"),
                 "done": FT.video_key(e["url"]) in done_keys} for i, e in enumerate(entries)]
        self.send(t="playlist", title=title, rows=rows)

    # ------------------------------------------------------------------ process
    def start(self, hidden=False):
        a = self.app
        dark = ctk.get_appearance_mode() == "Dark"
        args = [sys.executable, str(APP_DIR / "ui.py"), "--dark", "1" if dark else "0", "--bg", BG[1 if dark else 0],
                "--backdrop", str(a.cfg.get("backdrop") or "Off"),
                "--width", str(int(a.cfg.get("ui_width") or 1240)), "--height", str(int(a.cfg.get("ui_height") or 800))]
        if hidden:
            args.append("--hidden")
        try:
            log = open(DATA_DIR / "ui.log", "w", encoding="utf-8")
        except Exception:
            log = subprocess.DEVNULL
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=str(APP_DIR),
                                     creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        for raw in proc.stdout:
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(msg, dict):
                self.app.q.put(("ui", msg))
        code = proc.wait()
        if proc is self.proc:
            self.app.q.put(("ui", {"t": "exited", "code": code}))

    def send(self, **obj):
        p = self.proc
        if p is None or p.poll() is not None:
            return
        with self._lock:
            try:
                p.stdin.write((json.dumps(obj, default=str) + "\n").encode("utf-8"))
                p.stdin.flush()
            except Exception:
                pass

    def stop(self):
        self.send(t="quit")
        p, self.proc = self.proc, None
        if p is not None:
            threading.Thread(target=lambda: (p.wait(4) if p.poll() is None else None), daemon=True).start()

    def log(self, text):
        self._logs.append(str(text).rstrip())

    # ------------------------------------------------------------------ messages from the window
    def handle(self, msg):
        a = self.app
        t = msg.get("t")
        if t == "ready":
            self.hwnd = int(msg.get("hwnd") or 0)
            self.ready = True
            self._sent = {}
            self.send(t="init", data=self._init_data())
            self.push(force=True)
        elif t == "close":
            a.on_close()
        elif t == "fatal" or t == "exited":
            a.web_failed(msg.get("msg") or msg.get("detail") or "")
        elif t == "cmd":
            try:
                self._cmd(msg.get("name"), msg.get("args") or {})
            except Exception as e:
                a.log_line(f"window command {msg.get('name')}: {e}")
            self.push()

    def _init_data(self):
        a = self.app
        return {"video_q": list(VIDEO_Q), "audio_q": list(AUDIO_Q), "formats": list(FORMATS), "pcodecs": list(PCODECS),
                "parallel": list(PARALLEL), "notes": PREM_NOTES, "version": a.app_version, "theme": T["WEB"],
                "themes": THEME_NAMES, "styles": PICKER_STYLES, "palettes": palettes(), "left": int(a.cfg.get("left_width") or 560)}

    def _cmd(self, name, args):
        a = self.app
        v = args.get("value")
        if name == "url":
            a.url_entry.delete(0, "end")
            a.url_entry.insert(0, str(v or ""))
        elif name == "paste":
            a.paste_url()
            self.send(t="url", value=a.url_entry.get())
        elif name == "fetch":
            a.fetch_info()
        elif name == "download":
            a.on_download()
        elif name == "playlist":
            a.open_playlist_clicked()
        elif name == "opt":
            key = args.get("key")
            if key == "kind" and v in ("Video", "Audio"):
                a.seg_kind.set(v)
                a._on_kind(v)
            elif key == "quality":
                a.seg_q.set(v)
                a._on_quality(v)
            elif key == "format" and v in FORMATS:
                a.seg_fmt.set(v)
                a._on_format(v)
            elif key == "pcodec" and v in PCODECS:
                a.seg_pc.set(v)
                a._on_pcodec(v)
            elif key == "parallel" and v in PARALLEL:
                a.seg_par.set(v)
                a.set_cfg("parallel", v)
        elif name == "trim":
            a.trim_var.set(bool(args.get("on")))
            for entry, val in ((a.trim_from, args.get("from", "")), (a.trim_to, args.get("to", ""))):
                entry.delete(0, "end")
                entry.insert(0, str(val or ""))
        elif name == "browse":
            a.browse()
        elif name == "open_folder":
            a.open_folder()
        elif name == "preset":
            a.preset_var.set(v)
            a._on_preset(v)
        elif name == "preset_save":
            title = str(v or "").strip()
            if title:
                presets = dict(a.cfg.get("presets") or {})
                presets[title] = FT.preset_from_cfg(a.snapshot_cfg())
                a.cfg["presets"], a.cfg["preset"] = presets, title
                save_json(CONFIG_FILE, a.cfg)
                a._refresh_presets()
                a.set_status(f"Preset '{title}' saved.", GOOD)
        elif name == "preset_delete":
            a.delete_preset()
        elif name == "settings":
            self.open_settings()
        elif name == "settings_page":
            self.send(t="settings", page=self.settings().render(v))
        elif name == "settings_ctl":
            self.settings().run(args.get("id"), v)
            self.app._sync_main_widgets()
        elif name == "answer":
            then = self._asks.pop(int(args.get("id", 0)), None)
            if then and args.get("yes"):
                then()
                if self._settings is not None:
                    self._settings.changed()
        elif name == "playlist_add":
            if self._pl:
                title, entries = self._pl
                picked = [entries[i] for i in args.get("rows") or [] if 0 <= i < len(entries)]
                self._pl = None
                if picked:
                    a.add_entries(picked, title)
        elif name == "playlist_close":
            self._pl = None
        elif name == "item":
            it = a._find(int(args.get("id", -1)))
            if it is not None:
                (a._item_remove if args.get("action") == "remove" else a._item_action)(it)
        elif name == "pause_all":
            a.pause_all()
        elif name == "start_all":
            a.start_all()
        elif name == "clear_done":
            a.clear_done()
        elif name == "queue_auto":
            (a.sw_auto.select if v else a.sw_auto.deselect)()
            a._on_queue_auto()
        elif name == "queue_go":
            a.toggle_queue_go()
        elif name == "play":
            a._play(v)
        elif name == "show_file":
            a.open_folder(select=v)
        elif name == "clear_history":
            a.clear_history()
        elif name == "view":
            if v in ("Queue", "History", "Browser"):
                a.seg_view.set(v)
                a._on_view(v)
        elif name == "browser_rect":
            self.rect = (int(args.get("x", 0)), int(args.get("y", 0)), int(args.get("w", 0)), int(args.get("h", 0)))
            a._place_browser()
        elif name == "browser":
            act = args.get("action")
            if act == "go":
                a.br_addr.delete(0, "end")
                a.br_addr.insert(0, str(v or ""))
                a.browser_go()
            elif act == "home":
                a.browser_home()
            elif act in ("back", "forward", "reload"):
                a._br_cmd(act)
            elif act == "note":
                if callable(getattr(a, "_br_note_cmd", None)):
                    a._br_note_cmd()
            elif act == "peek":  # a menu opens over the page: hide the native browser for a moment
                if a.browser is not None and a.browser.embedded:
                    a.browser.set_visible(not args.get("on") and a.view == "Browser")
            elif act == "pick":
                a._br_cmd("post", data={"t": "open", "url": a._br_url, "title": a._br_title})
            elif act == "select":
                a._br_cmd("post", data={"t": "select"})
            elif act == "add":
                a._browser_add(args.get("url", ""), args.get("title", ""), {})
            elif act == "add_all":
                for x in args.get("items") or []:
                    a._browser_add(x.get("url", ""), x.get("title", ""), {}, quiet=True)
        elif name == "left_width":
            a.cfg["left_width"] = int(v or 560)
            save_json(CONFIG_FILE, a.cfg)
        elif name == "wide":
            a.cfg["browser_wide"] = bool(v)
            save_json(CONFIG_FILE, a.cfg)
        elif name == "size":
            a.cfg["ui_width"], a.cfg["ui_height"] = int(args.get("w", 1240)), int(args.get("h", 800))

    # ------------------------------------------------------------------ state for the window
    def _status_kind(self, color):
        for kind, c in (("good", GOOD), ("bad", BAD), ("warn", WARN), ("accent", ACCENT)):
            if color == c:
                return kind
        return ""

    def snapshot(self):
        a = self.app
        cfg = a.cfg
        dark = ctk.get_appearance_mode() == "Dark"
        items = [{"id": i.id, "title": clip(i.title, 90), "state": i.state, "frac": round(i.frac, 4), "text": i.text,
                  "url": i.url} for i in a.items]
        names = ["Custom"] + list(a._all_presets())
        hist = []
        for e in a.history[:150]:
            path = e.get("path") or ""
            folder = path.replace("\\", "/").rstrip("/").rsplit("/", 2)[-2] if "/" in path.replace("\\", "/") else ""
            hist.append({"title": e.get("title", ""), "path": path,
                         "sub": "   -   ".join(x for x in (e.get("date", ""), human_bytes(e.get("size")), folder) if x),
                         "gone": bool(path) and not os.path.exists(path)})
        b = a.browser
        note = getattr(a, "_br_note_state", None)
        return {
            "look": {"theme": THEMES.get(cfg.get("theme"), T)["WEB"], "dark": dark, "backdrop": cfg.get("backdrop", "Off")},
            "opts": {"kind": cfg["kind"], "vq": cfg["vq"], "aq": cfg["aq"], "format": cfg["format"],
                     "pcodec": cfg["pcodec"], "parallel": cfg["parallel"], "queue_auto": bool(cfg.get("queue_auto", True)),
                     "folder": short_path(a.folder), "preset": a.preset_var.get(), "presets": names,
                     "trim": bool(a.trim_var.get())},
            "info": {"title": a.info_title.cget("text"), "meta": a.info_meta.cget("text"),
                     "badge": a.info_badge.cget("text"), "thumb": getattr(a, "_info_thumb", None),
                     "busy": a.btn_fetch.cget("state") == "disabled"},
            "status": {"text": a.msg.cget("text"), "kind": self._status_kind(a.msg.cget("text_color"))},
            "footer": a.footer.cget("text"),
            "pl_busy": a.btn_pl.cget("state") == "disabled",
            "url": a.url_entry.get(),
            "header": a.qstat.cget("text"),
            "speed": list(getattr(a, "_speed_hist", []))[-60:],
            "items": items,
            "queue_go": bool(a._queue_go),
            "history": hist,
            "view": a.view,
            "browser": {"ready": bool(a._br_ready), "url": a._br_url, "title": a._br_title,
                        "back": a.br_back.cget("state") == "normal", "fwd": a.br_fwd.cget("state") == "normal",
                        "videos": a._br_items[:40], "page": bool(a._br_page_video), "wide": bool(cfg.get("browser_wide")),
                        "full": bool(a._wide), "note": list(note) if note else None,
                        "embedded": bool(b is not None and b.embedded), "count": len(a._br_items)},
        }

    def push(self, force=False):
        if not self.ready:
            return
        snap = self.snapshot()
        changed = {}
        for k, v in snap.items():
            s = json.dumps(v, default=str, sort_keys=True)
            if force or self._sent.get(k) != s:
                self._sent[k] = s
                changed[k] = v
        if self._logs:
            changed["log"], self._logs = self._logs, []
        if "look" in changed:  # the title bar is drawn by Windows: tell ui.py too
            dark = changed["look"]["dark"]
            self.send(t="look", dark=dark, bg=BG[1 if dark else 0], theme=changed["look"]["theme"],
                      backdrop=changed["look"]["backdrop"])
        if changed:
            self.send(t="state", data=changed)
