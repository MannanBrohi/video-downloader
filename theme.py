"""Shared theme, defaults and helpers for Kilopo (no window code here)."""
import json
import os
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

APP_DIR = Path(__file__).resolve().parent
BIN_DIR = APP_DIR / "bin"
ASSETS = APP_DIR / "assets"
DATA_DIR = Path(os.environ.get("APPDATA", str(APP_DIR))) / "VideoDownloader"
CONFIG_FILE = DATA_DIR / "settings.json"
QUEUE_FILE = DATA_DIR / "queue.json"
HISTORY_FILE = DATA_DIR / "history.json"
BROWSER_DIR = DATA_DIR / "browser"
APP_ID = "VideoDownloader.App"

# ----------------------------------------------------------------------------- themes
# Every colour is a (light, dark) pair. The theme is chosen in Settings > General and applied on restart,
# because every window reads these values when it is built.
def _fonts_dir():
    return Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def _has_font(*files):
    try:
        return any((_fonts_dir() / f).exists() for f in files)
    except Exception:
        return False


_VAR = _has_font("SegUIVar.ttf")            # Windows 11 "Segoe UI Variable"
_BAHN = _has_font("bahnschrift.ttf")        # Windows 10+ "Bahnschrift"

THEMES = {
    # Apple Liquid Glass: frosted panels, rim highlights, capsule controls, live blurred desktop behind.
    "Liquid Glass": dict(
        BG=("#E8EDF4", "#0A0D13"), CARD=("#F9FBFE", "#161A23"), FIELD=("#EDF1F7", "#212734"),
        SEP=("#E0E6EF", "#2A313E"), TEXT=("#0B0D12", "#F5F7FB"), MUTED=("#5A6474", "#9BA5B6"),
        ACCENT=("#007AFF", "#0A84FF"), ACCENT_H=("#0066D6", "#3395FF"), ON_ACCENT=("#FFFFFF", "#FFFFFF"),
        GOOD=("#28B04C", "#30D158"), WARN=("#F08A00", "#FF9F0A"), BAD=("#F0352B", "#FF453A"),
        SEG_SEL=("#FFFFFF", "#3A4253"), SEG_HOVER=("#E2E8F1", "#2A3140"),
        SWITCH_OFF=("#D9DFE8", "#363D4B"), KNOB=("#FFFFFF", "#FFFFFF"),
        BORDER_C=("#FFFFFF", "#2F3746"), BORDER_W=1, FIELD_BORDER_C=("#E3E8F0", "#2A3140"), FIELD_BORDER_W=0,
        BTN_BORDER_C=("#5AA7FF", "#4D9DFF"), BTN_BORDER_W=1,
        R_CARD=24, R_FIELD=14, R_SMALL=10, R_BIG=27, R_SEG=12,
        FONT="Segoe UI Variable Text" if _VAR else "Segoe UI", FONT_B="Segoe UI Semibold", FONT_BW="normal",
        MONO="Cascadia Mono" if _has_font("CascadiaMono.ttf") else "Consolas",
        GRAPH=(("#FFFFFF", "#007AFF", "#D9E9FF", "#5A6474"), ("#161A23", "#0A84FF", "#10294A", "#9BA5B6")),
        GLASS_DEFAULT=True, TINT=("#E8EDF4", "#0A0D13"), TINT_ALPHA=0x66, WEB="glass"),
    # The original look of the app (before themes).
    "Classic": dict(
        BG=("#F2F2F7", "#000000"), CARD=("#FFFFFF", "#1C1C1E"), FIELD=("#F2F2F7", "#2C2C2E"),
        SEP=("#E5E5EA", "#38383A"), TEXT=("#1D1D1F", "#F5F5F7"), MUTED=("#6E6E73", "#98989D"),
        ACCENT=("#007AFF", "#0A84FF"), ACCENT_H=("#0066D6", "#3395FF"), ON_ACCENT=("#FFFFFF", "#FFFFFF"),
        GOOD=("#34C759", "#30D158"), WARN=("#FF9500", "#FF9F0A"), BAD=("#FF3B30", "#FF453A"),
        SEG_SEL=("#FFFFFF", "#636366"), SEG_HOVER=("#E5E5EA", "#3A3A3C"),
        SWITCH_OFF=("#E5E5EA", "#39393D"), KNOB=("#FFFFFF", "#FFFFFF"),
        BORDER_C=("#FFFFFF", "#1C1C1E"), BORDER_W=0, FIELD_BORDER_C=("#F2F2F7", "#2C2C2E"), FIELD_BORDER_W=0,
        BTN_BORDER_C=("#007AFF", "#0A84FF"), BTN_BORDER_W=0,
        R_CARD=18, R_FIELD=12, R_SMALL=8, R_BIG=27, R_SEG=9,
        FONT="Segoe UI", FONT_B="Segoe UI Semibold", FONT_BW="normal", MONO="Consolas",
        GRAPH=(("#FFFFFF", "#007AFF", "#D6E8FF", "#6E6E73"), ("#1C1C1E", "#0A84FF", "#0F2F55", "#98989D")),
        GLASS_DEFAULT=False, TINT=("#F2F2F7", "#000000"), TINT_ALPHA=0xCC, WEB="classic"),
    # Windows 11 Fluent: Mica-like surfaces, 1 px strokes, small corner radius, Segoe UI Variable.
    "Windows 11": dict(
        BG=("#F3F3F3", "#202020"), CARD=("#FBFBFB", "#2B2B2B"), FIELD=("#FFFFFF", "#323232"),
        SEP=("#EAEAEA", "#3A3A3A"), TEXT=("#1B1B1B", "#FFFFFF"), MUTED=("#5F5F5F", "#C5C5C5"),
        ACCENT=("#005FB8", "#60CDFF"), ACCENT_H=("#1A6FC0", "#4CC2FF"), ON_ACCENT=("#FFFFFF", "#000000"),
        GOOD=("#0F7B0F", "#6CCB5F"), WARN=("#9D5D00", "#FCE100"), BAD=("#C42B1C", "#FF99A4"),
        SEG_SEL=("#FFFFFF", "#454545"), SEG_HOVER=("#EDEDED", "#383838"),
        SWITCH_OFF=("#8A8A8A", "#9A9A9A"), KNOB=("#FFFFFF", "#FFFFFF"),
        BORDER_C=("#E5E5E5", "#1D1D1D"), BORDER_W=1, FIELD_BORDER_C=("#D6D6D6", "#3F3F3F"), FIELD_BORDER_W=1,
        BTN_BORDER_C=("#1A6FC0", "#7AD5FF"), BTN_BORDER_W=0,
        R_CARD=8, R_FIELD=4, R_SMALL=4, R_BIG=6, R_SEG=4,
        FONT="Segoe UI Variable Text" if _VAR else "Segoe UI", FONT_B="Segoe UI Semibold", FONT_BW="normal",
        MONO="Cascadia Mono" if _has_font("CascadiaMono.ttf") else "Consolas",
        GRAPH=(("#FBFBFB", "#005FB8", "#DCEAF7", "#5F5F5F"), ("#2B2B2B", "#60CDFF", "#1D3A47", "#C5C5C5")),
        GLASS_DEFAULT=True, TINT=("#F3F3F3", "#202020"), TINT_ALPHA=0xD8, WEB="win11"),
    # Retro: warm paper, chunky outlines, typewriter type, amber terminal in the dark.
    "Retro": dict(
        BG=("#EDE3CC", "#17130E"), CARD=("#FBF5E6", "#231D16"), FIELD=("#F2E8D2", "#2E261D"),
        SEP=("#D6C7A6", "#3E3428"), TEXT=("#2B2118", "#F6E7C8"), MUTED=("#76664F", "#B8A584"),
        ACCENT=("#D9541E", "#FFB000"), ACCENT_H=("#B8461A", "#FFC433"), ON_ACCENT=("#FFF8EC", "#17130E"),
        GOOD=("#3E8E41", "#9BD45A"), WARN=("#C98A12", "#FFCF4A"), BAD=("#B83227", "#FF6B4A"),
        SEG_SEL=("#FFFDF6", "#3E3428"), SEG_HOVER=("#E6D9BD", "#2E261D"),
        SWITCH_OFF=("#CDBD9C", "#4A3F31"), KNOB=("#FFFDF6", "#F6E7C8"),
        BORDER_C=("#2B2118", "#6B5A44"), BORDER_W=2, FIELD_BORDER_C=("#2B2118", "#6B5A44"), FIELD_BORDER_W=1,
        BTN_BORDER_C=("#2B2118", "#F6E7C8"), BTN_BORDER_W=2,
        R_CARD=4, R_FIELD=2, R_SMALL=2, R_BIG=4, R_SEG=2,
        FONT="Consolas", FONT_B="Courier New", FONT_BW="bold", MONO="Consolas",
        GRAPH=(("#FBF5E6", "#D9541E", "#F3D9C4", "#76664F"), ("#231D16", "#FFB000", "#3A2E12", "#B8A584")),
        GLASS_DEFAULT=False, TINT=("#EDE3CC", "#17130E"), TINT_ALPHA=0xCC, WEB="retro"),
    # Cyber: neon on near-black, sharp corners, glowing strokes. Same palette in light and dark.
    "Cyber": dict(
        BG=("#06070D", "#06070D"), CARD=("#0D1020", "#0D1020"), FIELD=("#141936", "#141936"),
        SEP=("#222A52", "#222A52"), TEXT=("#E6F8FF", "#E6F8FF"), MUTED=("#8090B8", "#8090B8"),
        ACCENT=("#00E5FF", "#00E5FF"), ACCENT_H=("#66F0FF", "#66F0FF"), ON_ACCENT=("#04050B", "#04050B"),
        GOOD=("#39FF88", "#39FF88"), WARN=("#FFD300", "#FFD300"), BAD=("#FF2A6D", "#FF2A6D"),
        SEG_SEL=("#2B1E5C", "#2B1E5C"), SEG_HOVER=("#1A2047", "#1A2047"),
        SWITCH_OFF=("#262E5C", "#262E5C"), KNOB=("#E6F8FF", "#E6F8FF"),
        BORDER_C=("#1BC8E0", "#1BC8E0"), BORDER_W=1, FIELD_BORDER_C=("#FF2A6D", "#FF2A6D"), FIELD_BORDER_W=1,
        BTN_BORDER_C=("#FF2A6D", "#FF2A6D"), BTN_BORDER_W=2,
        R_CARD=3, R_FIELD=2, R_SMALL=2, R_BIG=4, R_SEG=2,
        FONT="Bahnschrift" if _BAHN else "Segoe UI", FONT_B="Bahnschrift SemiBold" if _BAHN else "Segoe UI Semibold",
        FONT_BW="normal", MONO="Consolas",
        GRAPH=(("#0D1020", "#00E5FF", "#0A2A3A", "#8090B8"), ("#0D1020", "#00E5FF", "#0A2A3A", "#8090B8")),
        GLASS_DEFAULT=False, TINT=("#06070D", "#06070D"), TINT_ALPHA=0xB0, WEB="cyber"),
}
THEME_NAMES = list(THEMES)
GLASS_MODES = ["Auto", "On", "Off"]


def _saved_theme():
    try:
        name = json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("theme", "Liquid Glass")
    except Exception:
        name = "Liquid Glass"
    return name if name in THEMES else "Liquid Glass"


THEME_NAME = _saved_theme()
T = THEMES[THEME_NAME]
BG, CARD, FIELD, SEP, TEXT, MUTED = T["BG"], T["CARD"], T["FIELD"], T["SEP"], T["TEXT"], T["MUTED"]
ACCENT, ACCENT_H, ON_ACCENT = T["ACCENT"], T["ACCENT_H"], T["ON_ACCENT"]
GOOD, WARN, BAD = T["GOOD"], T["WARN"], T["BAD"]
SEG_SEL, SEG_HOVER, SWITCH_OFF, KNOB = T["SEG_SEL"], T["SEG_HOVER"], T["SWITCH_OFF"], T["KNOB"]
BORDER_C, BORDER_W = T["BORDER_C"], T["BORDER_W"]
FIELD_BORDER_C, FIELD_BORDER_W = T["FIELD_BORDER_C"], T["FIELD_BORDER_W"]
BTN_BORDER_C, BTN_BORDER_W = T["BTN_BORDER_C"], T["BTN_BORDER_W"]
R_CARD, R_FIELD, R_SMALL, R_BIG, R_SEG = T["R_CARD"], T["R_FIELD"], T["R_SMALL"], T["R_BIG"], T["R_SEG"]
FONT, FONT_B, FONT_BW, MONO = T["FONT"], T["FONT_B"], T["FONT_BW"], T["MONO"]


def big_radius(height):
    """Corner radius for a big button of this height (a capsule in the round themes)."""
    return min(R_BIG, height // 2)


def card_kw():
    """Frame options for a card in the current theme."""
    return dict(fg_color=CARD, corner_radius=R_CARD, border_width=BORDER_W, border_color=BORDER_C)


def field_kw():
    """Entry options for a text field in the current theme."""
    return dict(fg_color=FIELD, border_width=FIELD_BORDER_W, border_color=FIELD_BORDER_C, text_color=TEXT)


def glass_wanted(cfg):
    mode = cfg.get("glass", "Auto")
    return T["GLASS_DEFAULT"] if mode == "Auto" else mode == "On"


# ----------------------------------------------------------------------------- choices
VIDEO_Q = {"Best": 0, "8K": 4320, "4K": 2160, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480}
AUDIO_Q = {"MP3": "mp3", "M4A": "m4a", "WAV": "wav", "FLAC": "flac"}
FORMATS = ["MP4", "MKV", "Premiere"]
PCODECS = ["H.264", "HEVC", "ProRes"]
CONNS = ["4", "8", "16"]
PARALLEL = ["1", "2", "3", "4", "5"]
COOKIES = {"None": None, "Firefox": "firefox", "Chrome": "chrome", "Edge": "edge", "Brave": "brave"}
AFTER = ["Do nothing", "Play a sound", "Shut down the PC"]
APPEARANCE = ["System", "Light", "Dark"]
TEMPLATES = {
    "Title [id]": "%(title).120s [%(id)s]",
    "Title": "%(title).150s",
    "Uploader - Title": "%(uploader|Unknown).60s - %(title).110s",
    "Date - Title": "%(upload_date>%Y-%m-%d|unknown)s - %(title).120s",
}
ORGANIZE = {"Off": "", "By uploader": "%(uploader|Unknown).60s/", "By website": "%(extractor_key)s/"}
CLIP_WATCH = ["Off", "Fill the link box", "Add to queue"]
SPEED_LIMITS = {"Unlimited": 0, "1 MB/s": 1 << 20, "2 MB/s": 2 << 20, "5 MB/s": 5 << 20,
                "10 MB/s": 10 << 20, "20 MB/s": 20 << 20, "50 MB/s": 50 << 20}
MP3_QUALITY = {"Best (V0)": "0", "320 kbps": "320", "256 kbps": "256", "192 kbps": "192", "128 kbps": "128"}
RETRIES = ["5", "15", "30", "60"]
TIMEOUTS = ["15", "30", "60", "120"]
PQUALITY = ["High", "Balanced", "Small"]
PAUDIO = ["320k", "256k", "192k"]
AUDIO_AR = ["Original", "48 kHz"]
CONF_FPS = ["Original", "23.976", "24", "25", "29.97", "30", "50", "59.94", "60"]
CONF_RES = ["Original", "3840x2160", "2560x1440", "1920x1080", "1280x720"]
LUFS = ["-14", "-16", "-23"]
PROXY_RES = ["540p", "720p", "1080p"]
SEND_MODES = ["Off", "Copy", "Move"]
CLOSE_ACTIONS = ["Quit", "Minimize to tray"]
BROWSER_MODES = ["Inside the app", "Own window"]
BACKDROPS = ["Off", "Acrylic", "Mica"]
PICKER_STYLES = ["Ring", "Bottom sheet", "Fan arc", "Dock bar", "Popover card"]

DEFAULTS = {
    "folder": str(Path.home() / "Downloads" / next((n for n in ("Video Downloader", "Klip") if (Path.home() / "Downloads" / n).is_dir()), "Kilopo")),
    "kind": "Video", "vq": "Best", "aq": "MP3", "format": "MP4", "pcodec": "H.264",
    # general
    "appearance": "System", "template": "Title [id]", "organize": "Off",
    "clip_watch": "Fill the link box", "after": "Do nothing",
    # downloads
    "turbo": True, "conns": "16", "parallel": "2", "speed_limit": "Unlimited",
    "retries": "30", "timeout": "30",
    # video & audio
    "mp3q": "Best (V0)", "subs": False, "sub_langs": "en", "sub_embed": False,
    "embed": False, "sponsorblock": False,
    # premiere
    "gpu": True, "keep": False, "pquality": "Balanced", "pcfr": True, "paudio": "320k", "psuffix": True,
    # network
    "proxy": "", "ipv4": False, "cookies": "None", "cookie_file": "",
    # maintenance
    "auto_update": True, "last_update_check": 0,
    # extra audio / thumbnails
    "audio_ar": "48 kHz", "save_thumb": False,
    # premiere pipeline
    "tonemap": True, "conf_fps": "Original", "conf_res": "Original", "loudnorm": False, "lufs": "-16",
    "make_proxy": False, "proxy_res": "720p",
    # workflow
    "send_dir": "", "send_mode": "Off", "skip_dupes": False, "credits": False,
    "notify": True, "tray_icon": True, "close_action": "Quit",
    # schedule
    "sched_on": False, "sched_start": "01:00", "sched_end": "08:00",
    "limit_sched": False, "limit_from": "08:00", "limit_to": "23:00", "limit_day": "2 MB/s",
    # look
    "theme": "Liquid Glass", "glass": "Auto",
    # built-in browser
    "browser_home": "start", "browser_mode": "Inside the app", "browser_hover": True,
    "browser_wide": False, "picker_style": "Ring", "left_width": 560, "ui_mode": "New (fast)", "backdrop": "Acrylic",
    # queue
    "queue_auto": True, "smooth_paint": True,
    # browser extension
    "ext_on": True, "ext_port": 38551, "ext_token": "", "ext_allowed": [],
    # app updates
    "app_repo": "", "app_auto_check": False, "last_app_check": 0,
    # presets
    "presets": {}, "preset": "",
}

CHOICES = {  # used to validate saved values
    "kind": ["Video", "Audio"], "vq": list(VIDEO_Q), "aq": list(AUDIO_Q), "format": FORMATS, "pcodec": PCODECS,
    "appearance": APPEARANCE, "template": list(TEMPLATES), "organize": list(ORGANIZE), "clip_watch": CLIP_WATCH,
    "after": AFTER, "conns": CONNS, "parallel": PARALLEL, "speed_limit": list(SPEED_LIMITS),
    "retries": RETRIES, "timeout": TIMEOUTS, "mp3q": list(MP3_QUALITY), "pquality": PQUALITY,
    "paudio": PAUDIO, "cookies": list(COOKIES), "audio_ar": AUDIO_AR, "conf_fps": CONF_FPS, "conf_res": CONF_RES,
    "lufs": LUFS, "proxy_res": PROXY_RES, "send_mode": SEND_MODES, "close_action": CLOSE_ACTIONS,
    "limit_day": [k for k in SPEED_LIMITS if k != "Unlimited"],
    "theme": THEME_NAMES, "ui_mode": ["New (fast)", "Classic"], "backdrop": BACKDROPS, "glass": GLASS_MODES, "browser_mode": BROWSER_MODES, "picker_style": PICKER_STYLES,
}


def load_config():
    cfg = dict(DEFAULTS)
    cfg["presets"] = {}
    cfg["ext_allowed"] = []
    try:
        saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if "format" not in saved and saved.get("container") in FORMATS:
            saved["format"] = saved["container"]
        if isinstance(saved.get("proxy"), bool):  # older versions stored the Premiere proxy switch here
            saved["make_proxy"] = saved.pop("proxy")
        if isinstance(saved.get("presets"), dict):
            for pr in saved["presets"].values():
                if isinstance(pr, dict) and isinstance(pr.get("proxy"), bool):
                    pr["make_proxy"] = pr.pop("proxy")
        cfg.update({k: v for k, v in saved.items() if k in DEFAULTS})
        if cfg.get("browser_home") == "https://www.youtube.com":  # the old default: use the new home page
            cfg["browser_home"] = "start"
        if not isinstance(cfg.get("proxy"), str):
            cfg["proxy"] = ""
    except Exception:
        pass
    for key, allowed in CHOICES.items():
        if cfg.get(key) not in allowed:
            cfg[key] = DEFAULTS[key]
    return cfg


def save_json(path, data):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


# ----------------------------------------------------------------------------- formatting helpers
def human_bytes(n):
    if not n:
        return "-"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def human_time(sec):
    if sec is None:
        return "--:--"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def res_label(px):
    if px >= 4320:
        return "8K (4320p)"
    if px >= 2160:
        return "4K (2160p)"
    if px >= 1440:
        return "2K (1440p)"
    return f"{px}p"


def short_path(p, n=38):
    p = str(p)
    home = str(Path.home())
    if p.lower().startswith(home.lower()):
        p = "~" + p[len(home):]
    return p if len(p) <= n else p[:12] + "..." + p[-(n - 15):]


def clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "..."


def safe_name(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s or "").strip(" .")
    return s[:80] or "Playlist"


def parse_time(text):
    """'1:23', '01:02:03', '83' -> seconds (float) or None."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        parts = [float(p) for p in text.split(":")]
    except ValueError:
        return None
    if len(parts) > 3:
        return None
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


# ----------------------------------------------------------------------------- url helpers
def extract_urls(text):
    return re.findall(r"https?://[^\s]+", text or "")


VIDEO_HOSTS = re.compile(
    r"https?://([\w-]+\.)?(youtube\.com|youtu\.be|vimeo\.com|tiktok\.com|instagram\.com|twitter\.com|x\.com|"
    r"facebook\.com|fb\.watch|twitch\.tv|dailymotion\.com|reddit\.com|soundcloud\.com|bilibili\.com)/", re.I)

PLAYLIST_RE = re.compile(
    r"youtube\.com/(playlist\?|@[^/?]+/?(videos|streams|shorts)?/?$|channel/[^/?]+/?(videos)?/?$|"
    r"c/[^/?]+/?(videos)?/?$|user/[^/?]+/?(videos)?/?$)")


def is_playlist_url(url):
    return bool(PLAYLIST_RE.search(url)) and "watch?v=" not in url


def playlist_target(url):
    m = re.search(r"[?&]list=([\w-]+)", url)
    if m and "youtube" in url and "/playlist" not in url:
        return f"https://www.youtube.com/playlist?list={m.group(1)}"
    if re.search(r"youtube\.com/(@[^/?]+|channel/[^/?]+|c/[^/?]+|user/[^/?]+)/?$", url):
        return url.rstrip("/") + "/videos"
    return url


def friendly_error(msg):
    m = msg.lower()
    if "sign in to confirm" in m or "not a bot" in m:
        return "YouTube asked for a login check. Open Settings > Network, pick your browser under 'Cookies from' (Firefox works best) and try again."
    if "javascript runtime" in m or "n challenge" in m or "deno" in m:
        return "The JavaScript runtime (deno) is missing. Run command.bat again to repair the installation."
    if "ffmpeg" in m and ("not found" in m or "not installed" in m or "ffprobe" in m):
        return "ffmpeg is missing. Run command.bat again to repair the installation."
    if "premiere conversion failed" in m:
        return msg[:300]
    if "requested format is not available" in m:
        return "That quality or format is not available for this video. Try 'Best' or MKV."
    if "http error 403" in m or ("403" in m and "forbidden" in m):
        return "The site refused the download (403). Use Settings > Advanced > Update yt-dlp and try again."
    if "private video" in m:
        return "This video is private."
    if "video unavailable" in m or "is not available" in m:
        return "This video is unavailable (removed, private or region-locked)."
    if "unable to download" in m or "getaddrinfo" in m or "timed out" in m or "urlopen error" in m:
        return "Network problem. Check your internet connection and try again."
    if "unsupported url" in m:
        return "This link is not supported."
    return msg.replace("ERROR: ", "")[:300]


def rounded(img, radius):
    img = img.convert("RGBA")
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.size[0] - 1, img.size[1] - 1), radius=radius, fill=255)
    img.putalpha(mask)
    return img
