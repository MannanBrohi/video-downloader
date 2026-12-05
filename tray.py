"""System tray icon and notifications (optional - needs the pystray package)."""
from PIL import Image

try:
    import pystray

    AVAILABLE = True
except Exception:  # pystray missing: the app simply runs without a tray icon
    pystray = None
    AVAILABLE = False


class Tray:
    def __init__(self, icon_path, on_action):
        self.icon_path = icon_path
        self.on_action = on_action  # called from the tray thread with "show" | "pause" | "start" | "quit"
        self.icon = None

    def start(self):
        if not AVAILABLE:
            return False
        try:
            img = Image.open(self.icon_path).convert("RGBA").resize((64, 64))
            menu = pystray.Menu(
                pystray.MenuItem("Show Video Downloader", lambda: self.on_action("show"), default=True),
                pystray.MenuItem("Pause all", lambda: self.on_action("pause")),
                pystray.MenuItem("Start all", lambda: self.on_action("start")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", lambda: self.on_action("quit")),
            )
            self.icon = pystray.Icon("VideoDownloader", img, "Video Downloader", menu)
            self.icon.run_detached()
            return True
        except Exception:
            self.icon = None
            return False

    def notify(self, message, title="Video Downloader"):
        if self.icon is not None:
            try:
                self.icon.notify(message, title)
                return True
            except Exception:
                pass
        return False

    def stop(self):
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None
