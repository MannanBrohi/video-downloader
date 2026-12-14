"""App side of the built-in browser: starts browser.py, docks its window into a frame, and passes messages."""
import ctypes
import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path

from theme import APP_DIR, BROWSER_DIR, DATA_DIR

if sys.platform == "win32":
    from ctypes import wintypes

    _u32 = ctypes.windll.user32
    _gdi = ctypes.windll.gdi32
    _u32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
    _u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.IsWindow.argtypes = [wintypes.HWND]
    _u32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
    _gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
else:
    _u32 = _gdi = None

SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
CREATE_NO_WINDOW = 0x08000000


def available():
    """True if pywebview is installed (the browser needs it)."""
    try:
        return importlib.util.find_spec("webview") is not None
    except Exception:
        return False


class BrowserHost:
    def __init__(self, on_event):
        self.on_event = on_event  # called from a reader thread with each event dict
        self.proc = None
        self.hwnd = 0
        self.embedded = False
        self._lock = threading.Lock()
        self._size = (0, 0, 0)

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, parent_hwnd, home, web_theme, dark, hover, bg, style="Ring"):
        self.stop()
        self.hwnd = 0
        self.embedded = bool(parent_hwnd)
        args = [sys.executable, str(APP_DIR / "browser.py"), "--parent", str(int(parent_hwnd or 0)), "--home", home,
                "--data", str(BROWSER_DIR), "--theme", web_theme, "--dark", "1" if dark else "0",
                "--hover", "1" if hover else "0", "--bg", bg, "--style", style]
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            log = open(DATA_DIR / "browser.log", "w", encoding="utf-8")
        except Exception:
            log = subprocess.DEVNULL
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=str(APP_DIR),
                                     creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        for raw in proc.stdout:
            try:
                obj = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue  # stray output from a library
            if isinstance(obj, dict) and obj.get("ev"):
                if obj["ev"] == "ready":
                    self.hwnd = int(obj.get("hwnd") or 0)
                self.on_event(obj)
        code = proc.wait()
        if proc is self.proc:
            self.hwnd = 0
            self.on_event({"ev": "exit", "code": code})

    def send(self, **obj):
        if not self.running():
            return False
        with self._lock:
            try:
                self.proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
                self.proc.stdin.flush()
                return True
            except Exception:
                return False

    # ------------------------------------------------------------------ docking (window of the other process)
    def _ok(self):
        return self.embedded and self.hwnd and _u32 is not None and _u32.IsWindow(self.hwnd)

    def place(self, w, h, radius=0, x=0, y=0):
        if not self._ok() or w < 10 or h < 10:
            return
        _u32.MoveWindow(self.hwnd, int(x), int(y), int(w), int(h), True)
        try:
            _u32.SetWindowPos(self.hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_TOP, keep size/pos, no activate
        except Exception:
            pass
        if (w, h, radius) != self._size:
            self._size = (w, h, radius)
            if radius > 0:  # rounded corners so the page sits inside the card
                rgn = _gdi.CreateRoundRectRgn(0, 0, int(w) + 1, int(h) + 1, radius * 2, radius * 2)
                _u32.SetWindowRgn(self.hwnd, rgn, True)  # the system owns the region afterwards
            else:
                _u32.SetWindowRgn(self.hwnd, None, True)

    def set_visible(self, on):
        if self._ok():
            _u32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if on else SW_HIDE)
        elif self.running() and not self.embedded and on:
            self.send(cmd="show")

    def stop(self):
        proc = self.proc
        if proc is None:
            return
        self.send(cmd="quit")
        self.proc = None
        self.hwnd = 0

        def reap():
            try:
                proc.wait(4)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        threading.Thread(target=reap, daemon=True).start()
