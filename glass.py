"""Windows window effects: the live, blurred desktop behind the main window ("glass"), a dark or coloured
title bar and rounded corners. Everything here quietly does nothing where Windows does not support it."""
import ctypes
import sys

IS_WIN = sys.platform == "win32"

if IS_WIN:
    from ctypes import wintypes

    class _ACCENT(ctypes.Structure):
        _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                    ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]

    class _WCAD(ctypes.Structure):
        _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


def build():
    try:
        return sys.getwindowsversion().build
    except Exception:
        return 0


def supported():
    return IS_WIN and build() >= 10240


def hwnd_of(win):
    win.update_idletasks()
    return ctypes.windll.user32.GetParent(win.winfo_id())


def _colorref(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def _dwm(hwnd, attr, value):
    v = ctypes.c_int(value)
    try:
        return ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        return -1


def _accent(hwnd, state, color=0):
    acc = _ACCENT(state, 2 if state == 4 else 0, color, 0)
    data = _WCAD(19, ctypes.cast(ctypes.pointer(acc), ctypes.c_void_p), ctypes.sizeof(acc))
    try:
        ctypes.windll.user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(data))
    except Exception:
        pass


def style_titlebar(win, dark, caption=None, text=None, round_corners=True):
    """Dark / light title bar to match the app; on Windows 11 also the title bar colour and round corners."""
    if not supported():
        return
    try:
        hwnd = hwnd_of(win)
        if _dwm(hwnd, 20, 1 if dark else 0) != 0:
            _dwm(hwnd, 19, 1 if dark else 0)  # older Windows 10 builds
        if build() >= 22000:
            _dwm(hwnd, 33, 2 if round_corners else 1)
            if caption:
                _dwm(hwnd, 35, _colorref(caption))
            if text:
                _dwm(hwnd, 36, _colorref(text))
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)  # redraw the frame
    except Exception:
        pass


def set_composited(win, on):
    """WS_EX_COMPOSITED: Windows paints the window and everything in it off-screen, then shows the finished
    picture. Removes the brief flashes when widgets are redrawn or the window is resized."""
    if not supported():
        return
    try:
        u32 = ctypes.windll.user32
        u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        hwnd = hwnd_of(win)
        ex = u32.GetWindowLongPtrW(hwnd, -20)
        new = (ex | 0x02000000) if on else (ex & ~0x02000000)
        if new != ex:
            u32.SetWindowLongPtrW(hwnd, -20, new)
            u32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception:
        pass


def enable_glass(win, key_color, tint, alpha):
    """Every pixel painted exactly in key_color becomes a window onto the blurred desktop behind.
    Cards stay solid, so text stays as readable as without glass."""
    if not supported():
        return False
    try:
        win.wm_attributes("-transparentcolor", key_color)
        hwnd = hwnd_of(win)
        state = 4 if build() >= 22000 else 3  # acrylic on Windows 11; plain blur on 10 (acrylic lags there)
        _accent(hwnd, state, (int(alpha) << 24) | _colorref(tint))
        return True
    except Exception:
        return False


def disable_glass(win):
    if not supported():
        return
    try:
        _accent(hwnd_of(win), 0)
        win.wm_attributes("-transparentcolor", "")
    except Exception:
        pass


class InputShield:
    """With live glass, the see-through gaps of the main window would let the mouse reach whatever is behind it
    (a YouTube page started playing on hover). This almost invisible window sits right behind the main window
    and takes those clicks and hovers instead. It never takes focus and has no taskbar button."""

    def __init__(self, root, on_press=None, on_drag=None, on_release=None, cursor_at=None):
        import tkinter as tk

        self.root = root
        self.on = False
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.configure(bg="#000000")
        self.win.attributes("-alpha", 0.01)  # invisible, but still receives the mouse (unlike a colour key)
        self.cursor_at = cursor_at
        for seq, fn in (("<ButtonPress-1>", on_press), ("<B1-Motion>", on_drag), ("<ButtonRelease-1>", on_release)):
            if fn:
                self.win.bind(seq, fn)
        if cursor_at:
            self.win.bind("<Motion>", lambda e: self.win.configure(cursor=cursor_at(e.x_root, e.y_root) or ""))
        self.hwnd = 0
        self.main = 0
        root.bind("<Configure>", lambda e: self.sync(), add="+")
        root.bind("<FocusIn>", lambda e: self.sync(), add="+")

    def _setup(self):
        if self.hwnd or not supported():
            return
        u32 = ctypes.windll.user32
        self.win.deiconify()
        self.hwnd = hwnd_of(self.win)
        self.main = hwnd_of(self.root)
        u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        ex = u32.GetWindowLongPtrW(self.hwnd, -20)
        u32.SetWindowLongPtrW(self.hwnd, -20, ex | 0x08000000 | 0x00000080)  # no-activate + tool window
        u32.SetWindowLongPtrW(self.hwnd, -8, 0)  # no owner, so it can sit *behind* the main window

    def start(self):
        if not supported():
            return
        self.on = True
        self._setup()
        self.sync()
        self._tick()

    def stop(self):
        self.on = False
        if self.hwnd:
            ctypes.windll.user32.ShowWindow(wintypes.HWND(self.hwnd), 0)

    def _tick(self):
        if self.on:
            self.sync()
            self.root.after(300, self._tick)

    def sync(self):
        if not self.on or not self.hwnd:
            return
        u32 = ctypes.windll.user32
        main, me = wintypes.HWND(self.main), wintypes.HWND(self.hwnd)
        if u32.IsIconic(main) or not u32.IsWindowVisible(main):
            u32.ShowWindow(me, 0)
            return
        r = wintypes.RECT()
        u32.GetWindowRect(main, ctypes.byref(r))
        # placed directly below the main window in the stacking order; never activated
        u32.SetWindowPos(me, main, r.left, r.top, r.right - r.left, r.bottom - r.top, 0x0010 | 0x0040)
