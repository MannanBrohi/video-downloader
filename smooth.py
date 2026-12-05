"""Small things that make the window feel smoother: eased mouse-wheel scrolling for every scrollable list,
and a helper that only re-configures a widget when something really changed (each CustomTkinter
configure() redraws the whole widget, which is what made rows flicker)."""
import sys

import customtkinter as ctk

_MISSING = object()


def install_smooth_scroll():
    cls = ctk.CTkScrollableFrame
    if getattr(cls, "_vd_smooth", False):
        return
    original = cls._mouse_wheel_all

    def wheel(self, event):
        try:
            if self._shift_pressed or not self._check_if_valid_scroll(event.widget):
                return original(self, event)
            c = self._parent_canvas
            top, bottom = c.yview()
            if (top, bottom) == (0.0, 1.0):
                return
            if sys.platform.startswith("win"):
                notches = -event.delta / 120
            elif sys.platform == "darwin":
                notches = -event.delta / 3
            else:
                notches = -1 if event.num == 4 else 1
            box = c.bbox("all")
            total = max((box[3] - box[1]) if box else 1, 1)
            st = self.__dict__.setdefault("_vd_scroll", {"target": top, "job": None})
            base = st["target"] if st["job"] else top
            st["target"] = min(max(base + notches * 120 / total, 0.0), max(0.0, 1.0 - (bottom - top)))

            def step():
                cur = c.yview()[0]
                d = st["target"] - cur
                if abs(d) * total < 1.0:
                    c.yview_moveto(st["target"])
                    st["job"] = None
                    return
                c.yview_moveto(cur + d * 0.3)
                st["job"] = c.after(12, step)

            if not st["job"]:
                step()
        except Exception:
            return original(self, event)

    cls._mouse_wheel_all = wheel
    cls._vd_smooth = True


class ConfigCache:
    """setw(widget, text=..., text_color=...) only touches the widget when a value changed."""

    def __init__(self):
        self._seen = {}

    def setw(self, w, **kw):
        key = str(w)
        cache = self._seen.setdefault(key, {})
        diff = {k: v for k, v in kw.items() if cache.get(k, _MISSING) != v}
        if diff:
            cache.update(diff)
            w.configure(**diff)

    def forget(self, w):
        self._seen.pop(str(w), None)
