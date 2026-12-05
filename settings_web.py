"""Settings for the new (WebView2) main window.

The tabs are NOT written twice: the same page code in settings_ui.py runs here against a recorder. Instead of
creating widgets, every row and control is written down as data, which the window draws in its own page.
Clicks come back as (control id, value) and run exactly what the classic Settings window would run.
"""
from tkinter import filedialog  # noqa: F401  (used by the shared page code through dialog_parent)

import features as FT
from settings_ui import SettingsWindow
from theme import BAD, short_path


class _Card:
    def __init__(self, footer):
        self.footer, self.rows, self._ri = footer, [], 0


class _Row:
    def __init__(self, label, desc):
        self.label, self.desc, self.controls = label, desc, []


class _Ctl(dict):
    """A recorded control. Entries and labels can be changed later by the page code (insert, configure)."""

    def __init__(self, rec, **kw):
        super().__init__(**kw)
        self._rec = rec

    def configure(self, **kw):
        if "text" in kw:
            self["value"] = kw["text"]
            self._rec.changed()

    def delete(self, *a):
        self["value"] = ""

    def insert(self, _i, text):
        self["value"] = str(text)
        self._rec.changed()


class SettingsRecorder(SettingsWindow):
    def __init__(self, app, bridge):  # no window: nothing here may touch Tk
        self.app, self.bridge = app, bridge
        self.current = "General"
        self.handlers = {}
        self.blocks = []
        self._n = 0
        self._pending = False

    # ------------------------------------------------------------------ what the shared page code calls
    def _id(self, fn):
        self._n += 1
        cid = f"c{self._n}"
        self.handlers[cid] = fn
        return cid

    def _section(self, title):
        self.blocks.append({"t": "section", "title": title})

    def _card(self, footer=None):
        c = _Card(footer)
        self.blocks.append(c)
        return c

    def _row(self, card, label, desc=None):
        r = _Row(label, desc)
        card.rows.append(r)
        return r

    def seg(self, parent, key, values, on_change=None):
        fn = on_change or (lambda v, k=key: self._set(k, v))
        parent.controls.append(_Ctl(self, k="seg", id=self._id(fn), values=list(values), value=self.app.cfg.get(key)))

    def menu(self, parent, key, values, width=170, on_change=None):
        fn = on_change or (lambda v, k=key: self._set(k, v))
        parent.controls.append(_Ctl(self, k="menu", id=self._id(fn), values=list(values), value=self.app.cfg.get(key),
                                    width=width))

    def switch(self, parent, key, after=None):
        def fn(v, k=key):
            self._set(k, bool(v))
            if after:
                after()

        parent.controls.append(_Ctl(self, k="switch", id=self._id(fn), value=bool(self.app.cfg.get(key))))

    def entry(self, parent, key, width=250, placeholder=""):
        c = _Ctl(self, k="entry", value=str(self.app.cfg.get(key, "")), ph=placeholder, width=width)
        c["id"] = self._id(lambda v, k=key: self._set(k, str(v).strip()))
        parent.controls.append(c)
        return c

    def time_entry(self, parent, key, width=80):
        def fn(v, k=key):
            m = FT.parse_hhmm(str(v))
            if m is None:
                self.bridge.send(t="toast", text="Use a time like 22:00")
                self.changed()
                return
            self._set(k, f"{m // 60:02d}:{m % 60:02d}")
            self.changed()

        c = _Ctl(self, k="entry", value=str(self.app.cfg.get(key, "")), ph="HH:MM", width=width, time=True)
        c["id"] = self._id(fn)
        parent.controls.append(c)
        return c

    def folder_button(self, parent, key, width=34):
        def pick(_v=None, k=key):
            d = filedialog.askdirectory(initialdir=self.app.cfg.get(k) or None, parent=self.dialog_parent())
            if d:
                from pathlib import Path

                self._set(k, str(Path(d)))
            self.changed()

        cur = self.app.cfg.get(key) or ""
        c = _Ctl(self, k="folder", id=self._id(pick), value=short_path(cur, width) if cur else "Choose...")
        parent.controls.append(c)
        return c

    def button(self, parent, text, command, color=None, width=110):
        def run(_v=None):
            command()
            self.changed()  # buttons often change what the page shows (revoke, delete preset, ...)

        c = _Ctl(self, k="button", id=self._id(run), text=text, bad=(color == BAD))
        parent.controls.append(c)
        return c

    def label(self, parent, text, size=13, justify="left"):
        c = _Ctl(self, k="label", value=text, small=size < 13)
        parent.controls.append(c)
        return c

    def ask(self, text, then):
        self.bridge.ask(text, then)

    def dialog_parent(self):
        return self.app

    def show(self, name):
        self.current = name
        self.changed()

    def after(self, ms, fn):
        return self.app.after(ms, fn)

    def clipboard_clear(self):
        self.app.clipboard_clear()

    def clipboard_append(self, text):
        self.app.clipboard_append(text)

    def winfo_exists(self):
        return True

    # ------------------------------------------------------------------ page data
    def changed(self):
        """Something on the page changed: send it again (once, a moment later)."""
        if not self._pending:
            self._pending = True
            self.app.after(30, self._resend)

    def _resend(self):
        self._pending = False
        self.bridge.send(t="settings", page=self.render(self.current))

    def render(self, name):
        if name not in self.TABS:
            name = "General"
        self.current = name
        self.blocks, self.handlers, self._n = [], {}, 0
        getattr(self, "_tab_" + {"Video & Audio": "media"}.get(name, name.lower()))()
        out = []
        for b in self.blocks:
            if isinstance(b, _Card):
                out.append({"t": "card", "footer": b.footer,
                            "rows": [{"label": r.label, "desc": r.desc, "controls": [dict(c) for c in r.controls]}
                                     for r in b.rows]})
            else:
                out.append(b)
        return {"name": name, "tabs": list(self.TABS), "blocks": out}

    def run(self, cid, value):
        fn = self.handlers.get(cid)
        if fn is None:
            self.changed()
            return
        fn(value)
