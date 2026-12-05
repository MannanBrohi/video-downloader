"""
Video Downloader - the main window, drawn by Microsoft Edge WebView2 (GPU, smooth).

The download engine (queue, history, settings, extension link, tray, built-in browser) keeps running in
app.py; this process only shows the window. They talk through stdin / stdout, one JSON object per line:

  app -> ui   {"t": "init" | "state" | "url" | "toast" | "show" | "hide" | "quit" | "log", ...}
  ui -> app   {"t": "ready", "hwnd": ...}  {"t": "cmd", "name": ..., "args": {...}}  {"t": "close"}
"""
import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PAGE = APP_DIR / "ui" / "index.html"
_out_lock = threading.Lock()


def emit(**obj):
    line = json.dumps(obj) + "\n"
    with _out_lock:
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except Exception:
            pass


class Api:
    """Called from the page: window.pywebview.api.send({...})."""

    def __init__(self, ui):
        self._ui = ui

    def send(self, msg):
        if isinstance(msg, dict):
            if sys.platform == "win32" and msg.get("t") == "cmd":
                try:  # let the engine bring its dialogs (Settings, folder picker) to the front
                    ctypes.windll.user32.AllowSetForegroundWindow(-1)
                except Exception:
                    pass
            if msg.get("t") == "booted":
                self._ui.page_ready()
            else:
                emit(**msg)
        return True


class Ui:
    def __init__(self, args):
        self.args = args
        self.window = None
        self.form = None
        self.quitting = False
        self.booted = threading.Event()
        self.pending = []
        self.lock = threading.Lock()
        self.backdrop_mode = "Off"
        self.dark, self.bg = args.dark == "1", args.bg

    # ------------------------------------------------------------------ page plumbing
    def js(self, code):
        try:
            run = getattr(self.window, "run_js", None)  # no round trip: the page never answers these
            (run or self.window.evaluate_js)(code)
        except Exception:
            pass

    def to_page(self, msg):
        if not self.booted.is_set():
            with self.lock:
                self.pending.append(msg)
            return
        self.js("window.vd && vd.recv(" + json.dumps(msg) + ")")

    def page_ready(self):
        self.booted.set()
        with self.lock:
            msgs, self.pending = self.pending, []
        for m in msgs:
            self.to_page(m)

    def ui(self, fn):
        from System import Action

        box = {}

        def run():
            try:
                box["v"] = fn()
            except Exception as e:
                box["e"] = e

        self.form.Invoke(Action(run))
        return box.get("v")

    # ------------------------------------------------------------------ start
    def started(self):
        for _ in range(400):
            form = getattr(self.window, "native", None)
            if form is not None and form.IsHandleCreated:
                self.form = form
                break
            time.sleep(0.05)
        if self.form is None:
            return emit(t="fatal", msg="The window could not be created.")
        try:
            self.ui(self._polish)
        except Exception:
            pass
        self.to_page({"t": "backdrop", "on": self.backdrop_mode != "Off", "mode": self.backdrop_mode})
        hwnd = int(self.ui(lambda: self.form.Handle.ToInt64()))
        emit(t="ready", hwnd=hwnd)
        threading.Thread(target=self._stdin_loop, daemon=True).start()

    def _polish(self):
        """Window icon, and a title bar that matches the app (dark / light, Windows 11 colours)."""
        try:
            from System.Drawing import Icon

            ico = APP_DIR / "assets" / "app.ico"
            if ico.exists():
                self.form.Icon = Icon(str(ico))
        except Exception:
            pass
        self.dark, self.bg = self.args.dark == "1", self.args.bg
        self.backdrop_mode = "Off"
        self._clip_children()
        self.set_backdrop(self.args.backdrop)
        self.titlebar(self.dark, self.bg)

    def _clip_children(self):
        """The built-in browser is docked as a sibling of the page: keep the page from painting over it."""
        if sys.platform != "win32":
            return
        try:
            u32 = ctypes.windll.user32
            get = getattr(u32, "GetWindowLongPtrW", u32.GetWindowLongW)
            put = getattr(u32, "SetWindowLongPtrW", u32.SetWindowLongW)
            get.restype = put.restype = ctypes.c_ssize_t
            get.argtypes = [ctypes.c_void_p, ctypes.c_int]
            put.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            for c in self.form.Controls:
                h = ctypes.c_void_p(c.Handle.ToInt64())
                put(h, -16, get(h, -16) | 0x04000000)  # GWL_STYLE |= WS_CLIPSIBLINGS
            h = ctypes.c_void_p(self.form.Handle.ToInt64())
            put(h, -16, get(h, -16) | 0x02000000)  # the window itself: WS_CLIPCHILDREN
        except Exception:
            pass

    # ------------------------------------------------------------------ Windows 11 blur behind the window
    @staticmethod
    def backdrop_supported():
        try:
            return sys.platform == "win32" and sys.getwindowsversion().build >= 22621
        except Exception:
            return False

    def set_backdrop(self, mode):
        """Acrylic / Mica drawn by Windows (DWM) behind a see-through page. Costs the app nothing per frame."""
        want = {"Acrylic": 3, "Mica": 2}.get(mode, 0)
        if want and not self.backdrop_supported():
            want = 0
        on = bool(want)
        try:
            from System.Drawing import Color, ColorTranslator

            hwnd = ctypes.c_void_p(self.form.Handle.ToInt64())
            dwm = ctypes.windll.dwmapi

            class MARGINS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

            m = MARGINS(-1, -1, -1, -1) if on else MARGINS(0, 0, 0, 0)
            dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
            v = ctypes.c_int(want if on else 1)  # 1 = no backdrop
            dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(v), ctypes.sizeof(v))
            web = getattr(self.form, "webview", None)
            if on:
                self.form.BackColor = Color.Black  # black client area = "show the backdrop here"
                if web is not None:
                    web.DefaultBackgroundColor = Color.Transparent
            else:
                c = ColorTranslator.FromHtml(self.bg or "#000000")
                self.form.BackColor = c
                if web is not None:
                    web.DefaultBackgroundColor = c
        except Exception:
            on = False
        self.backdrop_mode = mode if on else "Off"
        return on  # the caller tells the page (never from the window thread: that would wait on itself)

    def titlebar(self, dark, bg=None):
        if sys.platform != "win32" or self.form is None:
            return
        try:
            hwnd = self.form.Handle.ToInt64()
            dwm = ctypes.windll.dwmapi

            def setattr_(attr, value):
                v = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))

            setattr_(20, 1 if dark else 0)
            if getattr(self, "backdrop_mode", "Off") != "Off":
                setattr_(35, -2)  # DWMWA_COLOR_NONE: let the blur run under the title bar too
            elif bg and len(bg) == 7:
                r, g, b = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
                setattr_(35, (b << 16) | (g << 8) | r)
        except Exception:
            pass

    # ------------------------------------------------------------------ app -> ui
    def _stdin_loop(self):
        for raw in sys.stdin:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            t = msg.get("t")
            try:
                if t == "show":
                    self.window.show()
                    self.ui(lambda: (self._restore(), self.form.Activate()))
                elif t == "hide":
                    self.window.hide()
                elif t == "quit":
                    self.quitting = True
                    self.window.destroy()
                    break
                elif t == "look":
                    self.dark, self.bg = bool(msg.get("dark")), msg.get("bg") or self.bg
                    mode = msg.get("backdrop") or "Off"
                    if mode != self.backdrop_mode:
                        on = self.ui(lambda m=mode: self.set_backdrop(m))
                        self.to_page({"t": "backdrop", "on": bool(on), "mode": self.backdrop_mode})
                    self.ui(lambda: self.titlebar(self.dark, self.bg))
                    self.to_page(msg)
                else:
                    self.to_page(msg)
            except Exception:
                pass
        if not self.quitting:  # the app went away
            os._exit(0)

    def _restore(self):
        from System.Windows.Forms import FormWindowState

        if self.form.WindowState == FormWindowState.Minimized:
            self.form.WindowState = FormWindowState.Normal

    def on_closing(self):
        if self.quitting:
            return True
        emit(t="close")  # the app decides: hide to tray or quit
        return False


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--dark", default="1")
    ap.add_argument("--bg", default="#000000")
    ap.add_argument("--width", type=int, default=1240)
    ap.add_argument("--height", type=int, default=800)
    ap.add_argument("--hidden", action="store_true")
    ap.add_argument("--backdrop", default="Off")
    ap.add_argument("--data", default="")
    args = ap.parse_args()

    if sys.platform == "win32":
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VideoDownloader.App")
        except Exception:
            pass
    try:
        import webview
    except Exception as e:
        emit(t="fatal", msg="missing", detail=str(e))
        return 2

    import logging

    logging.getLogger("pywebview").setLevel(logging.CRITICAL)
    ui = Ui(args)
    ui.window = webview.create_window(
        "Video Downloader", PAGE.as_uri(), js_api=Api(ui), width=args.width, height=args.height,
        min_size=(960, 620), background_color=args.bg, hidden=args.hidden, text_select=True)
    ui.window.events.closing += ui.on_closing

    def _closed(*_a):
        os._exit(0)

    ui.window.events.closed += _closed
    try:
        storage = args.data or str(Path(os.environ.get("APPDATA", str(Path.home()))) / "VideoDownloader" / "ui-cache")
        os.makedirs(storage, exist_ok=True)
        webview.start(ui.started, gui="edgechromium", private_mode=False, storage_path=storage, debug=False)
    except Exception as e:
        emit(t="fatal", msg=f"WebView2 is not available ({e})")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
