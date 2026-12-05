"""Apple-style Settings window for Video Downloader."""
import os
import secrets
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

import features as FT
import glass as GL

from theme import *  # noqa: F401,F403


class SettingsWindow(ctk.CTkToplevel):
    TABS = ["General", "Downloads", "Video & Audio", "Premiere", "Workflow", "Schedule", "Browser", "Network", "Advanced"]

    def __init__(self, app):
        super().__init__(app, fg_color=BG)
        self.withdraw()  # built out of sight, shown once complete
        self.app = app
        self.pages = {}
        self.title("Settings")
        self.geometry("920x700")
        self.minsize(780, 540)
        self.tab_buttons = {}
        self._vars = []

        side = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, width=210)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ctk.CTkLabel(side, text="Settings", font=(FONT_B, 22, FONT_BW), text_color=TEXT).pack(anchor="w", padx=22, pady=(24, 14))
        for name in self.TABS:
            b = ctk.CTkButton(side, text=name, anchor="w", height=38, corner_radius=R_SMALL, fg_color="transparent",
                              hover_color=FIELD, text_color=TEXT, font=(FONT, 14),
                              command=lambda n=name: self.show(n))
            b.pack(fill="x", padx=12, pady=2)
            self.tab_buttons[name] = b

        self.scroll = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0,
                                             scrollbar_button_color=SEP, scrollbar_button_hover_color=MUTED)
        self.scroll.pack(side="left", fill="both", expand=True)
        self.content = self.scroll
        self.show("General")
        self.update_idletasks()
        self.deiconify()
        self.after(250, self._set_icon)
        self.after(300, self._prebuild)

    def _prebuild(self, i=0):
        """Builds the other tabs quietly, one at a time, so switching tabs is instant."""
        names = [n for n in self.TABS if n not in self.pages and n not in self.LIVE]
        if names and self.winfo_exists():
            self._build_page(names[0])
            self.pages[names[0]].pack_forget()
            if self.current in self.pages:
                self.pages[self.current].pack(fill="x")
            self.after(60, self._prebuild)

    def _set_icon(self):
        try:
            self.iconbitmap(str(ASSETS / "app.ico"))
        except Exception:
            pass
        dark = ctk.get_appearance_mode() == "Dark"
        GL.style_titlebar(self, dark, caption=BG[1 if dark else 0], text=TEXT[1 if dark else 0])

    # ------------------------------------------------------------------ building blocks
    LIVE = {"Browser", "Advanced"}  # show live status, so they are rebuilt each time they are opened

    def show(self, name):
        if getattr(self, "current", None) == name and name in self.pages:
            return
        for n, b in self.tab_buttons.items():
            b.configure(fg_color=ACCENT if n == name else "transparent",
                        text_color=ON_ACCENT if n == name else TEXT,
                        hover_color=ACCENT_H if n == name else FIELD)
        for page in self.pages.values():
            page.pack_forget()
        if name in self.LIVE and name in self.pages:
            self.pages.pop(name).destroy()
        self.current = name
        if name not in self.pages:
            self._build_page(name)
        else:
            self.pages[name].pack(fill="x")
        try:
            self.scroll._parent_canvas.yview_moveto(0)
        except Exception:
            pass

    def _build_page(self, name):
        page = ctk.CTkFrame(self.scroll, fg_color="transparent", corner_radius=0)
        page.pack(fill="x")
        self.pages[name] = page
        self.content = page
        ctk.CTkLabel(page, text=name, font=(FONT_B, 26, FONT_BW), text_color=TEXT).pack(anchor="w", padx=28, pady=(24, 14))
        getattr(self, "_tab_" + {"Video & Audio": "media"}.get(name, name.lower()))()

    def _section(self, title):
        ctk.CTkLabel(self.content, text=title.upper(), font=(FONT_B, 11, FONT_BW), text_color=MUTED).pack(
            anchor="w", padx=32, pady=(6, 6))

    def _card(self, footer=None):
        card = ctk.CTkFrame(self.content, **card_kw())
        card.pack(fill="x", padx=26, pady=(0, 6 if footer else 18), ipady=4)
        card.grid_columnconfigure(0, weight=1)
        card._ri = 0
        if footer:
            ctk.CTkLabel(self.content, text=footer, font=(FONT, 12), text_color=MUTED, anchor="w",
                         justify="left", wraplength=560).pack(anchor="w", padx=32, pady=(0, 18))
        return card

    def _row(self, card, label, desc=None):
        r = card._ri
        card._ri += 1
        fr = ctk.CTkFrame(card, fg_color="transparent")
        fr.grid(row=r, column=0, sticky="ew")
        fr.grid_columnconfigure(0, weight=1)
        if r > 0:
            ctk.CTkFrame(fr, height=1, fg_color=SEP, corner_radius=0).grid(row=0, column=0, columnspan=2,
                                                                          sticky="ew", padx=18)
        left = ctk.CTkFrame(fr, fg_color="transparent")
        left.grid(row=1, column=0, sticky="w", padx=(18, 10), pady=10)
        ctk.CTkLabel(left, text=label, font=(FONT, 14), text_color=TEXT, anchor="w").pack(anchor="w")
        if desc:
            ctk.CTkLabel(left, text=desc, font=(FONT, 12), text_color=MUTED, anchor="w", justify="left",
                         wraplength=330).pack(anchor="w")
        right = ctk.CTkFrame(fr, fg_color="transparent")
        right.grid(row=1, column=1, sticky="e", padx=18)
        return right

    def _set(self, key, value):
        self.app.set_cfg(key, value)

    def seg(self, parent, key, values, on_change=None):
        s = ctk.CTkSegmentedButton(
            parent, values=values, command=on_change or (lambda v: self._set(key, v)), height=30, corner_radius=R_SEG, border_width=3,
            fg_color=FIELD, selected_color=SEG_SEL, selected_hover_color=SEG_SEL, unselected_color=FIELD,
            unselected_hover_color=SEG_HOVER, text_color=TEXT, font=(FONT_B, 12, FONT_BW))
        s.set(self.app.cfg[key])
        s.pack()
        return s

    def switch(self, parent, key, after=None):
        var = tk.BooleanVar(value=bool(self.app.cfg[key]))
        self._vars.append(var)

        def changed():
            self._set(key, bool(var.get()))
            if after:
                after()

        sw = ctk.CTkSwitch(parent, text="", variable=var, width=44, switch_width=44, switch_height=24,
                           progress_color=GOOD, fg_color=SWITCH_OFF, button_color=KNOB,
                           button_hover_color=KNOB, command=changed)
        sw.pack()

    def menu(self, parent, key, values, width=170, on_change=None):
        var = tk.StringVar(value=self.app.cfg[key])
        self._vars.append(var)
        m = ctk.CTkOptionMenu(parent, values=values, variable=var, width=width, height=30, corner_radius=R_SMALL,
                              fg_color=FIELD, button_color=FIELD, button_hover_color=SEG_HOVER, text_color=TEXT,
                              dropdown_fg_color=CARD, dropdown_text_color=TEXT, dropdown_hover_color=FIELD,
                              font=(FONT, 13), dropdown_font=(FONT, 13), dynamic_resizing=False,
                              command=on_change or (lambda v: self._set(key, v)))
        m.pack()

    def entry(self, parent, key, width=250, placeholder=""):
        e = ctk.CTkEntry(parent, width=width, height=32, corner_radius=R_SMALL, **field_kw(), placeholder_text=placeholder, font=(FONT, 13))
        e.insert(0, str(self.app.cfg[key]))
        e.pack(side="left")
        save = lambda ev=None: self._set(key, e.get().strip())
        e.bind("<FocusOut>", save)
        e.bind("<Return>", save)
        return e

    def time_entry(self, parent, key, width=80):
        """HH:MM field that only saves valid times."""
        e = ctk.CTkEntry(parent, width=width, height=32, corner_radius=R_SMALL, **field_kw(), placeholder_text="HH:MM", font=(FONT, 13), justify="center")
        e.insert(0, str(self.app.cfg[key]))
        e.pack(side="left", padx=(0, 6))

        def save(ev=None):
            m = FT.parse_hhmm(e.get())
            if m is None:
                e.configure(text_color=BAD)
                return
            text = f"{m // 60:02d}:{m % 60:02d}"
            e.delete(0, "end")
            e.insert(0, text)
            e.configure(text_color=TEXT)
            self._set(key, text)

        e.bind("<FocusOut>", save)
        e.bind("<Return>", save)
        return e

    def folder_button(self, parent, key, width=34):
        def pick():
            d = filedialog.askdirectory(initialdir=self.app.cfg.get(key) or None, parent=self.dialog_parent())
            if d:
                self._set(key, str(Path(d)))
                btn.configure(text=short_path(d, width) + "   >")
        cur = self.app.cfg.get(key) or ""
        btn = ctk.CTkButton(parent, text=(short_path(cur, width) + "   >") if cur else "Choose...", height=30,
                            corner_radius=R_SMALL, fg_color=FIELD, hover_color=SEG_HOVER, text_color=ACCENT,
                            font=(FONT, 13), command=pick)
        btn.pack(side="left")
        return btn

    def label(self, parent, text, size=13, justify="left"):
        lab = ctk.CTkLabel(parent, text=text, font=(FONT, size), text_color=MUTED, justify=justify)
        lab.pack(side="left", padx=(0, 8))
        return lab

    def ask(self, text, then):
        """Yes / no question; runs then() on yes. (The new window asks in its own page.)"""
        if messagebox.askyesno("Video Downloader", text, parent=self):
            then()

    def dialog_parent(self):
        return self

    def button(self, parent, text, command, color=ACCENT, width=110):
        b = ctk.CTkButton(parent, text=text, width=width, height=30, corner_radius=R_SMALL, fg_color=FIELD,
                          hover_color=SEG_HOVER, text_color=color, font=(FONT_B, 13, FONT_BW), command=command)
        b.pack(side="left", padx=(6, 0))
        return b

    # ------------------------------------------------------------------ tabs
    def _tab_general(self):
        self._section("Look")
        c = self._card()
        self.menu(self._row(c, "Theme", "Liquid Glass, the original Classic look, Windows 11, Retro or Cyber."),
                  "theme", THEME_NAMES, 170, on_change=lambda v: self._needs_restart("theme", v))
        self.seg(self._row(c, "Appearance"), "appearance", APPEARANCE)
        self.seg(self._row(c, "Window", "New (fast) is drawn by Microsoft Edge WebView2 and moves smoothly. "
                           "Classic is the older window."), "ui_mode", ["New (fast)", "Classic"],
                 on_change=lambda v: self._needs_restart("ui_mode", v))
        self.seg(self._row(c, "Window blur", "Windows 11: the desktop shows softly blurred behind the new window. "
                           "Drawn by Windows itself, so it costs no speed."), "backdrop", BACKDROPS)
        self._section("Files")
        c = self._card()
        self.folder_button(self._row(c, "Download folder", "Where finished files are saved."), "folder")
        self.menu(self._row(c, "File name", "How downloaded files are named."), "template", list(TEMPLATES), 190)
        self.menu(self._row(c, "Sort into folders", "Optionally group downloads automatically."), "organize",
                  list(ORGANIZE), 190)
        self._section("Convenience")
        c = self._card("Clipboard watching only reacts to links from well-known video sites.")
        self.menu(self._row(c, "Watch the clipboard", "Notice copied video links."), "clip_watch", CLIP_WATCH, 190)
        self.menu(self._row(c, "When the queue finishes"), "after", AFTER, 190)

    def _needs_restart(self, key, value):
        if self.app.cfg.get(key) == value:
            return
        self._set(key, value)
        if key == "theme" and getattr(self.app, "web", None) is not None:
            return  # the new window changes its look right away
        self.ask("The new look is used after a restart. Restart now?\n\n"
                 "Running downloads pause and stay in the queue.", self.app.restart)

    def _tab_downloads(self):
        self._section("Speed")
        c = self._card("If a site rejects Turbo speed, the app falls back to the normal downloader by itself.")
        self.switch(self._row(c, "Turbo speed", "Splits every file into pieces and downloads them over many connections at once, like IDM."), "turbo")
        self.seg(self._row(c, "Connections per download"), "conns", CONNS)
        self.menu(self._row(c, "Speed limit", "Applies to each download separately."), "speed_limit", list(SPEED_LIMITS), 130)
        self._section("Queue")
        c = self._card()
        self.seg(self._row(c, "Downloads at the same time"), "parallel", PARALLEL)
        self._section("Reliability")
        c = self._card()
        self.menu(self._row(c, "Retries", "How often a failed piece is tried again."), "retries", RETRIES, 90)
        self.menu(self._row(c, "Connection timeout", "Seconds to wait before giving up on a slow server."), "timeout", TIMEOUTS, 90)

    def _tab_media(self):
        self._section("Video")
        c = self._card()
        self.switch(self._row(c, "Download subtitles", "Saved as .srt next to the video."), "subs")
        r = self._row(c, "Subtitle languages", "Comma separated, for example  en,es  - or  all.")
        self.entry(r, "sub_langs", 150, "en")
        self.switch(self._row(c, "Embed subtitles into the video", "MP4 and MKV only."), "sub_embed")
        self.switch(self._row(c, "Embed thumbnail and metadata", "Cover image, title and chapters inside the file."), "embed")
        self.switch(self._row(c, "Also save the thumbnail as an image", "A .jpg next to the video - handy for titles and thumbnails."), "save_thumb")
        self.switch(self._row(c, "Skip sponsor segments (experimental)", "Cuts sponsor parts out of YouTube videos using the SponsorBlock database."), "sponsorblock")
        self._section("Audio")
        c = self._card()
        self.menu(self._row(c, "MP3 quality"), "mp3q", list(MP3_QUALITY), 130)
        self.seg(self._row(c, "Sample rate for WAV / FLAC", "48 kHz matches video projects."), "audio_ar", AUDIO_AR)

    def _tab_premiere(self):
        self._section("Conversion")
        gpu = ", ".join(sorted(self.app.encoders)) or "none found - the CPU will be used"
        c = self._card("Detected hardware encoders: " + gpu)
        self.seg(self._row(c, "Quality", "High = bigger files, Small = smaller files."), "pquality", PQUALITY)
        self.switch(self._row(c, "Constant frame rate", "Recommended. Prevents audio drift and sync problems in Premiere."), "pcfr")
        self.seg(self._row(c, "Audio bitrate (AAC)"), "paudio", PAUDIO)
        self.switch(self._row(c, "Use the graphics card", "NVIDIA, Intel or AMD encoders make conversion much faster."), "gpu")
        self._section("Match your project")
        c = self._card("Changing resolution or frame rate always re-encodes the video. Smaller sources are letterboxed, never stretched.")
        self.switch(self._row(c, "Convert HDR to SDR", "Fixes the flat, washed-out look of HDR videos in an SDR sequence."), "tonemap")
        self.menu(self._row(c, "Frame rate", "Conform every clip to your sequence."), "conf_fps", CONF_FPS, 120)
        self.menu(self._row(c, "Resolution"), "conf_res", CONF_RES, 120)
        self.switch(self._row(c, "Normalize loudness", "Evens out volume between clips (EBU R128)."), "loudnorm")
        self.seg(self._row(c, "Target loudness (LUFS)", "-14 online, -16 general, -23 broadcast."), "lufs", LUFS)
        self._section("Proxies")
        c = self._card("Proxies go into a Proxies folder as <name>_Proxy.mp4 with the same frame rate - ready for Premiere's Attach Proxies.")
        self.switch(self._row(c, "Create a proxy file", "A small, fast-to-edit copy of every converted video."), "make_proxy")
        self.seg(self._row(c, "Proxy size"), "proxy_res", PROXY_RES)
        self._section("Files")
        c = self._card()
        self.switch(self._row(c, "Keep the original download", "Keeps the AV1 / VP9 file as well."), "keep")
        self.switch(self._row(c, "Add [Premiere] to the file name"), "psuffix")

    def _tab_workflow(self):
        self._section("Project folder")
        c = self._card("Copy keeps the file in the download folder too. Move leaves only the project copy. A proxy goes along into a Proxies folder.")
        self.folder_button(self._row(c, "Send finished files to", "Your Premiere project's media folder."), "send_dir")
        self.seg(self._row(c, "When a download finishes"), "send_mode", SEND_MODES)
        self._section("Records")
        c = self._card()
        self.switch(self._row(c, "Skip videos already downloaded", "Checks History, also inside playlists."), "skip_dupes")
        self.switch(self._row(c, "Write source credits", "Adds title, channel, link and date to Sources.txt next to the files."), "credits")
        self._section("Notifications")
        c = self._card("The tray icon needs the 'pystray' package (installed by command.bat).")
        self.switch(self._row(c, "Show a tray icon"), "tray_icon")
        self.switch(self._row(c, "Windows notifications", "When a queue finishes or new videos arrive."), "notify")
        self.menu(self._row(c, "Close button"), "close_action", CLOSE_ACTIONS, 170)
        self._section("Presets")
        presets = self.app.cfg.get("presets") or {}
        c = self._card("Create presets in the main window: set things up, then press Save next to Preset.")
        if not presets:
            r = self._row(c, "No saved presets yet")
        for name in list(presets):
            r = self._row(c, name)
            self.button(r, "Delete", lambda n=name: self._del_preset(n), BAD, 80)

    def _del_preset(self, name):
        presets = dict(self.app.cfg.get("presets") or {})
        presets.pop(name, None)
        self.app.cfg["presets"] = presets
        if self.app.cfg.get("preset") == name:
            self.app.cfg["preset"] = ""
        self.app.set_cfg("presets", presets)
        self.app._refresh_presets()
        self.show("Workflow")

    def _tab_schedule(self):
        self._section("Night mode")
        c = self._card("Downloads only run inside this time window and pause themselves outside it. Pressing Resume on an item overrides the schedule.")
        self.switch(self._row(c, "Only download between", "Windows may pass midnight, for example 22:00 to 07:00."), "sched_on")
        r = self._row(c, "From / to")
        self.time_entry(r, "sched_start")
        self.time_entry(r, "sched_end")
        self._section("Speed schedule")
        c = self._card("Keeps your internet usable during the day. Applies to running downloads too.")
        self.switch(self._row(c, "Limit speed during the day"), "limit_sched")
        r = self._row(c, "From / to")
        self.time_entry(r, "limit_from")
        self.time_entry(r, "limit_to")
        self.menu(self._row(c, "Speed limit in that time"), "limit_day", [k for k in SPEED_LIMITS if k != "Unlimited"], 120)

    def _tab_browser(self):
        app = self.app
        running = app.ext is not None
        self._section("Download picker")
        c = self._card("Used by the built-in browser and by the browser extension: hover a video, press the download "
                       "button and pick quality, type, format and extras. 'Start a selection' (on playlists, or the "
                       "Select videos button) collects many videos into one list with one set of options.")
        self.menu(self._row(c, "Picker style", "Ring, Bottom sheet, Fan arc, Dock bar or Popover card."),
                  "picker_style", PICKER_STYLES, 170)
        self.switch(self._row(c, "Download button on hover", "The small button on videos and video links."), "browser_hover")
        self._section("Built-in browser")
        c = self._card("The Browser tab next to Queue and History. Uses Microsoft Edge WebView2, installed by command.bat.")
        r = self._row(c, "Home page", "'start' = the home page with search and site tiles, or any web address.")
        self.entry(r, "browser_home", 250, "start")
        self.seg(self._row(c, "Show the browser", "Own window is a fallback if docking does not work on your PC."),
                 "browser_mode", BROWSER_MODES)
        r = self._row(c, "Apply changes", "Restarts the browser with the settings above.")
        self.button(r, "Restart browser", app.restart_browser, width=130)
        r = self._row(c, "Browsing data", "Cookies, sign-ins and history of the built-in browser.")
        self.button(r, "Clear", self._clear_browser, BAD, 80)
        self._section("Browser extension")
        c = self._card("Chrome, Edge and Brave: open the extensions page, turn on Developer mode, press Load unpacked and choose the folder below "
                       "(after an update, press the reload arrow on the extension). It shows the same download button and picker on every "
                       "site and works even when this app is closed: adding a video opens the app in the tray. The first time, the browser "
                       "asks to open Video Downloader (tick Always allow) and this app asks you to allow the extension.")
        r = self._row(c, "Link to the extension", ("Running on port %s." % app.ext.port) if running else "Not running (it needs a restart after switching on).")
        self.switch(r, "ext_on")
        r = self._row(c, "Extension folder", str(APP_DIR / "extension"))
        self.button(r, "Open folder", lambda: os.startfile(str(APP_DIR / "extension")) if (APP_DIR / "extension").is_dir() else None, width=100)
        self._section("Allowed extensions")
        allowed = app.cfg.get("ext_allowed") or []
        c = self._card("Only extensions you approved can send downloads. Revoke one and the app asks again next time.")
        if not allowed:
            self._row(c, "None approved yet")
        for origin in list(allowed):
            r = self._row(c, "Browser extension", origin)
            self.button(r, "Revoke", lambda o=origin: self._revoke(o), BAD, 80)
        self._section("Advanced")
        c = self._card("The token is optional - it is only for tools you write yourself. Change the port only if another program uses it, then restart.")
        r = self._row(c, "Token")
        self.button(r, "Copy", self._copy_token, width=70)
        self.button(r, "New token", self._new_token, BAD, 96)
        r = self._row(c, "Port")
        self.entry(r, "ext_port", 80, "38551")

    def _clear_browser(self):
        self.ask("Remove the built-in browser's cookies, sign-ins and history?", self.app.clear_browser_data)

    def _revoke(self, origin):
        left = [o for o in (self.app.cfg.get("ext_allowed") or []) if o != origin]
        self.app.set_cfg("ext_allowed", left)
        self.show("Browser")

    def _copy_token(self):
        self.clipboard_clear()
        self.clipboard_append(self.app.cfg.get("ext_token", ""))
        self.app.set_status("Token copied.", GOOD)

    def _new_token(self):
        self.ask("Create a new token?\nReload the extension in your browser afterwards.", self._make_token)

    def _make_token(self):
        tok = secrets.token_urlsafe(24)
        self.app.set_cfg("ext_token", tok)
        if self.app.ext is not None:
            self.app.ext.token = tok
            self.app._write_ext_config(self.app.ext.port)

    def _tab_network(self):
        self._section("Login")
        c = self._card("Cookies fix \"Sign in to confirm you're not a bot\" and give access to age-restricted videos. Firefox is the most reliable.")
        self.menu(self._row(c, "Cookies from browser"), "cookies", list(COOKIES), 130)
        r = self._row(c, "Cookies file", "A cookies.txt file. Used instead of the browser.")
        self.cookie_entry = self.entry(r, "cookie_file", 190, "optional")
        self.button(r, "Browse", self._pick_cookie, width=70)
        self._section("Connection")
        c = self._card("Turbo speed is switched off while a proxy is set.")
        r = self._row(c, "Proxy", "For example  http://127.0.0.1:8080  or  socks5://127.0.0.1:1080")
        self.entry(r, "proxy", 250, "none")
        self.switch(self._row(c, "Force IPv4", "Helps on networks with a broken IPv6 connection."), "ipv4")

    def _pick_cookie(self):
        f = filedialog.askopenfilename(parent=self.dialog_parent(), filetypes=[("Cookies", "*.txt"), ("All files", "*.*")])
        if f:
            self._set("cookie_file", f)
            self.cookie_entry.delete(0, "end")
            self.cookie_entry.insert(0, f)

    def _tab_advanced(self):
        self._section("Updates")
        c = self._card()
        self.switch(self._row(c, "Update yt-dlp automatically", "Checks every few hours and restarts the app when a newer version arrives."), "auto_update")
        r = self._row(c, "Update yt-dlp now")
        self.upd_label = self.label(r, "", 12)
        self.button(r, "Check now", self._check, width=96)
        self._section("The app itself")
        c = self._card("Publish output\\VideoDownloader-Setup.exe as a GitHub release (tag like v2026.12.1.0900) and enter the repository here. "
                       "Installing replaces the old version automatically.")
        r = self._row(c, "Installed version")
        self.label(r, self.app.app_version)
        r = self._row(c, "GitHub repository", "owner/name")
        self.entry(r, "app_repo", 200, "owner/name")
        self.switch(self._row(c, "Check for app updates automatically"), "app_auto_check")
        r = self._row(c, "Update the app")
        self.button(r, "Check now", lambda: self.app.check_app_update(False), width=90)
        self.button(r, "Install from file...", self._install_file, width=140)
        self._section("Folders and data")
        c = self._card()
        r = self._row(c, "Download folder")
        self.button(r, "Open", self.app.open_folder, width=70)
        r = self._row(c, "App data folder", "Settings, queue and history.")
        self.button(r, "Open", self.app.open_data_folder, width=70)
        r = self._row(c, "History")
        self.button(r, "Clear history", self._clear_history, BAD, 110)
        r = self._row(c, "Reset all settings", "Restores the defaults. Downloads and the queue are kept.")
        self.button(r, "Reset", self._reset, BAD, 80)
        self._section("About")
        c = self._card()
        r = self._row(c, "Installed components")
        self.label(r, self.app.diagnostics(), 12, "right")

    def _check(self):
        self.upd_label.configure(text="Checking...")
        self.app.check_updates(silent=False)
        self.after(4000, lambda: self.upd_label.configure(text="See the message in the main window"))

    def _install_file(self):
        f = filedialog.askopenfilename(parent=self.dialog_parent(), filetypes=[("Installer", "*.exe")])
        if f:
            self.ask("Install this version now? The app restarts.", lambda: self.app.install_app_update(f))

    def _clear_history(self):
        self.ask("Clear the download history?", self.app.clear_history)

    def _reset(self):
        self.ask("Reset all settings to the defaults?", lambda: (self.app.reset_settings(), self.show("Advanced")))
