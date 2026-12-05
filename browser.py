"""
Built-in browser for Video Downloader.

Runs as its own process (Microsoft Edge WebView2 through pywebview), so a heavy web page can never freeze
the downloads. The app normally docks this window inside its Browser tab; it can also run as its own window.
The app and this process talk through stdin / stdout, one JSON object per line:

  app -> browser   {"cmd": "nav", "url": ...}  back  forward  reload  stop  quit  show  hide
                   {"cmd": "post", "data": {...}}       forwarded to the page overlay (probe results, toasts)
                   {"cmd": "defaults", "data": {...}}   download settings the radial menu starts with
                   {"cmd": "look", "dark": true}        light / dark changed in the app
  browser -> app   ready  nav  videos  add  probe  fullscreen  fatal
"""
import argparse
import ctypes
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
OVERLAY = APP_DIR / "extension" / "overlay.js"  # the same file the browser extension uses
URL_RE = re.compile(r"^https?://\S+$", re.I)
START_PAGE = APP_DIR / "assets" / "start.html"


def start_url(theme, dark):
    """The built-in home page: search, YouTube and other sites."""
    return START_PAGE.as_uri() + f"?t={theme}&d={'1' if dark else '0'}"


def resolve_home(home, theme, dark):
    home = (home or "").strip()
    if not home or home.lower() in ("start", "home", "about:home") or not URL_RE.match(home):
        return start_url(theme, dark)
    return home

_out_lock = threading.Lock()


def emit(**obj):
    line = json.dumps(obj) + "\n"
    with _out_lock:
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except Exception:
            pass


# ----------------------------------------------------------------------------- win32 helpers (embedding)
if sys.platform == "win32":
    from ctypes import wintypes

    u32 = ctypes.windll.user32
    u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    u32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_uint]
    u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u32.IsWindow.argtypes = [wintypes.HWND]
else:  # lets the file be imported (and tested) on other systems
    u32 = None

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP, WS_CAPTION, WS_THICKFRAME = 0x40000000, 0x80000000, 0x00C00000, 0x00040000
WS_SYSMENU, WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_CLIPSIBLINGS = 0x00080000, 0x00020000, 0x00010000, 0x04000000
WS_EX_APPWINDOW = 0x00040000
SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0004, 0x0010, 0x0020


def build_overlay(token, theme, dark, hover, style="Ring"):
    js = OVERLAY.read_text(encoding="utf-8")
    return (js.replace('"__VD_TOKEN__"', json.dumps(token))
              .replace('"__VD_STYLE__"', json.dumps(style))
              .replace('"__VD_THEME__"', json.dumps(theme))
              .replace('"__VD_DARK__"', "true" if dark else "false")
              .replace('"__VD_HOVER__"', "true" if hover else "false"))


class Browser:
    def __init__(self, args):
        self.args = args
        self.parent = int(args.parent or 0)
        self.token = secrets.token_hex(16)
        self.overlay = build_overlay(self.token, args.theme, args.dark == "1", args.hover == "1", args.style)
        self.defaults = {}
        self.dark = args.dark == "1"
        self.form = None
        self.core = None
        self._adds = []
        self.window = None
        self.home = ""

    # ------------------------------------------------------------------ UI-thread plumbing
    def ui(self, fn, wait=True):
        """Run fn on the WinForms UI thread (WebView2 may only be touched there)."""
        from System import Action

        box = {}

        def run():
            try:
                box["v"] = fn()
            except Exception as e:  # never let an exception cross into .NET
                box["e"] = e

        try:
            if wait:
                self.form.Invoke(Action(run))
            else:
                self.form.BeginInvoke(Action(run))
        except Exception as e:
            box["e"] = e
        if "e" in box and wait:
            raise box["e"]
        return box.get("v")

    # ------------------------------------------------------------------ start-up (runs in pywebview's worker thread)
    def started(self):
        try:
            for _ in range(400):
                form = getattr(self.window, "native", None)
                if form is not None and form.IsHandleCreated:
                    self.form = form
                    break
                time.sleep(0.05)
            if self.form is None:
                return emit(ev="fatal", msg="The browser window could not be created.")
            if self.parent:
                self.ui(self._embed)
            for _ in range(600):  # WebView2 needs a moment to start its own processes
                if self.ui(lambda: self.form.browser is not None and self.form.browser.webview.CoreWebView2 is not None):
                    break
                time.sleep(0.05)
            else:
                return emit(ev="fatal", msg="Microsoft Edge WebView2 did not start. Install the WebView2 Runtime "
                                            "from microsoft.com (or run command.bat again) and reopen the Browser tab.")
            self.ui(self._setup_core)
            emit(ev="ready", hwnd=int(self.ui(lambda: self.form.Handle.ToInt64())), embedded=bool(self.parent))
            if self.parent:
                self.ui(self.form.Show)
            threading.Thread(target=self._stdin_loop, daemon=True).start()
        except Exception as e:
            emit(ev="fatal", msg=f"The browser could not start: {e}")

    def _embed(self):
        hwnd = self.form.Handle.ToInt64()
        style = u32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        style &= ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        u32.SetWindowLongPtrW(hwnd, GWL_STYLE, (style | WS_CHILD | WS_CLIPSIBLINGS) & 0xFFFFFFFF)
        ex = u32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        u32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_APPWINDOW)
        u32.SetParent(hwnd, self.parent)
        r = wintypes.RECT()
        u32.GetClientRect(self.parent, ctypes.byref(r))
        u32.SetWindowPos(hwnd, None, 0, 0, max(r.right, 100), max(r.bottom, 100),
                         SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)

    def _setup_core(self):
        core = self.form.browser.webview.CoreWebView2
        self.core = core
        st = core.Settings
        st.AreDefaultContextMenusEnabled = True     # right-click: copy link, back, ...
        st.AreBrowserAcceleratorKeysEnabled = True  # Ctrl+F, F5, Alt+Left ...
        st.IsStatusBarEnabled = True                # shows the link under the mouse
        st.AreDevToolsEnabled = False
        st.IsZoomControlEnabled = True
        try:  # pywebview watches every single request; a browser does not need that and pages load faster without it
            from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext

            core.RemoveWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
        except Exception:
            pass
        core.AddScriptToExecuteOnDocumentCreatedAsync(self.overlay)
        core.WebMessageReceived += self._on_message
        core.HistoryChanged += lambda s, e: self._nav()
        core.DocumentTitleChanged += lambda s, e: self._nav()
        core.SourceChanged += lambda s, e: self._nav()
        core.ContainsFullScreenElementChanged += lambda s, e: emit(ev="fullscreen", on=bool(core.ContainsFullScreenElement))
        home = getattr(self, "home", "") or start_url(self.args.theme, self.dark)
        core.Navigate(home)

    # ------------------------------------------------------------------ page -> app
    def _nav(self):
        c = self.core
        try:
            emit(ev="nav", url=str(c.Source), title=str(c.DocumentTitle or ""), back=bool(c.CanGoBack),
                 fwd=bool(c.CanGoForward))
        except Exception:
            pass

    def _post(self, data):
        msg = "VD1:" + json.dumps(data)
        try:
            self.ui(lambda: self.core.PostWebMessageAsString(msg), wait=False)
        except Exception:
            pass

    def _on_message(self, sender, args):  # UI thread
        try:
            text = str(args.TryGetWebMessageAsString())
        except Exception:
            return  # pywebview's own messages are JSON arrays, not strings
        if not text.startswith("VD1:"):
            return
        try:
            data = json.loads(text[4:])
        except ValueError:
            return
        if not isinstance(data, dict) or data.get("k") != self.token:
            return  # only our own overlay knows the token; the web page cannot fake these
        t = data.get("t")
        if t == "hello":
            self._post({"t": "defaults", "data": self.defaults, "dark": self.dark})
        elif t == "add":
            url = str(data.get("url", ""))
            now = time.time()
            self._adds = [x for x in self._adds if now - x < 10][-20:]
            if URL_RE.match(url) and len(self._adds) < 12:
                self._adds.append(now)
                opts = data.get("opts") if isinstance(data.get("opts"), dict) else {}
                emit(ev="add", url=url, title=str(data.get("title", ""))[:300], opts=opts)
        elif t == "addmany":
            items = data.get("items") if isinstance(data.get("items"), list) else []
            clean = [{"url": str(i.get("url", "")), "title": str(i.get("title", ""))[:300]}
                     for i in items[:500] if isinstance(i, dict) and URL_RE.match(str(i.get("url", "")))]
            opts = data.get("opts") if isinstance(data.get("opts"), dict) else {}
            if clean:
                emit(ev="addmany", items=clean, opts=opts)
        elif t == "probe":
            url = str(data.get("url", ""))
            if URL_RE.match(url):
                emit(ev="probe", url=url)
        elif t == "videos":
            items = data.get("items") if isinstance(data.get("items"), list) else []
            clean = [{"url": str(i.get("url", "")), "title": str(i.get("title", ""))[:160]}
                     for i in items[:60] if isinstance(i, dict) and URL_RE.match(str(i.get("url", "")))]
            emit(ev="videos", count=int(data.get("count") or len(clean)), items=clean,
                 page=bool(data.get("page")))
        elif t == "nav":
            self._nav()

    # ------------------------------------------------------------------ app -> browser
    def _stdin_loop(self):
        for raw in sys.stdin:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            try:
                self._command(msg)
            except Exception:
                pass
        self._close()  # the app went away

    def _command(self, msg):
        cmd = msg.get("cmd")
        c = self.core
        if cmd == "nav":
            url = str(msg.get("url", ""))
            if url == "start":
                url = start_url(self.args.theme, self.dark)
            if URL_RE.match(url) or url.startswith(START_PAGE.as_uri()):
                self.ui(lambda: c.Navigate(url), wait=False)
        elif cmd == "back":
            self.ui(lambda: c.GoBack() if c.CanGoBack else None, wait=False)
        elif cmd == "forward":
            self.ui(lambda: c.GoForward() if c.CanGoForward else None, wait=False)
        elif cmd == "reload":
            self.ui(c.Reload, wait=False)
        elif cmd == "stop":
            self.ui(c.Stop, wait=False)
        elif cmd == "post":
            self._post(msg.get("data") or {})
        elif cmd == "defaults":
            self.defaults = msg.get("data") or {}
            self._post({"t": "defaults", "data": self.defaults, "dark": self.dark})
        elif cmd == "look":
            self.dark = bool(msg.get("dark"))
            self._post({"t": "look", "dark": self.dark})
        elif cmd == "show":
            self.ui(lambda: (self.form.Show(), self.form.Activate()), wait=False)
        elif cmd == "hide":
            self.ui(self.form.Hide, wait=False)
        elif cmd == "quit":
            self._close()

    def _close(self):
        try:
            self.window.destroy()
        except Exception:
            pass
        threading.Timer(3.0, lambda: os._exit(0)).start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parent", default="0")
    ap.add_argument("--home", default="start")
    ap.add_argument("--data", default=str(Path.home() / ".video-downloader-browser"))
    ap.add_argument("--theme", default="glass")
    ap.add_argument("--dark", default="0")
    ap.add_argument("--hover", default="1")
    ap.add_argument("--bg", default="#FFFFFF")
    ap.add_argument("--style", default="Ring")
    args = ap.parse_args()

    if sys.platform == "win32":
        try:  # same DPI mode as the app, so the docked window lines up exactly
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
    try:
        import webview
    except Exception as e:
        emit(ev="fatal", msg="missing", detail=str(e))
        return 2

    logging.getLogger("pywebview").setLevel(logging.CRITICAL)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False  # pop-ups open in this browser
    webview.settings["ALLOW_DOWNLOADS"] = False

    b = Browser(args)
    embedded = bool(b.parent)
    home = resolve_home(args.home, args.theme, args.dark == "1")
    b.home = home
    # starts on an empty page in the app's own colour (no white flash); the home page is opened once WebView2
    # is ready, with its own Navigate - pywebview mangles file addresses that carry ?theme=... settings
    blank = f"<html><body style='margin:0;background:{args.bg if re.match(r'^#[0-9A-Fa-f]{6}$', args.bg) else '#FFFFFF'}'></body></html>"
    b.window = webview.create_window(
        "Video Downloader - Browser", html=blank, width=1180, height=800, min_size=(360, 240),
        hidden=embedded, frameless=embedded, easy_drag=False, shadow=False, background_color=args.bg, focus=True)

    def _closed(*_a):
        os._exit(0)

    b.window.events.closed += _closed
    os.makedirs(args.data, exist_ok=True)
    try:
        webview.start(b.started, gui="edgechromium", private_mode=False, storage_path=args.data, debug=False)
    except Exception as e:
        emit(ev="fatal", msg=f"Microsoft Edge WebView2 is not available ({e}). Run command.bat again to install it.")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
