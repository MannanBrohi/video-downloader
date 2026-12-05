"""Workflow logic for Video Downloader (no window code): duplicates, schedule, presets,
credits, send-to-folder, update checks and the local server used by the browser extension."""
import hmac
import json
import os
import re
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from theme import SPEED_LIMITS

# ----------------------------------------------------------------------------- duplicates
_TRACK = re.compile(r"([?&])(utm_[a-z]+|si|feature|pp|fbclid|gclid)=[^&#]*", re.I)


def video_key(url):
    """Stable id for a video link, so the same video is recognised however the link looks."""
    url = (url or "").strip()
    m = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/live/)([\w-]{11})", url)
    if m:
        return "yt:" + m.group(1)
    u = url.split("#")[0]
    u = _TRACK.sub(lambda mm: mm.group(1) if mm.group(1) == "?" else "", u)
    u = u.replace("?&", "?").rstrip("?&/")
    return "url:" + u.lower()


# ----------------------------------------------------------------------------- schedule
def parse_hhmm(text):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", text or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if h < 24 and mi < 60 else None


def now_minutes(ts=None):
    t = time.localtime(ts if ts is not None else time.time())
    return t.tm_hour * 60 + t.tm_min


def in_window(now_min, start, end):
    """True if now is inside [start, end). Windows may wrap past midnight. start == end means always."""
    if start is None or end is None or start == end:
        return True
    if start < end:
        return start <= now_min < end
    return now_min >= start or now_min < end


def queue_may_run(cfg, now_min=None):
    """Night mode: only download inside the chosen time window."""
    if not cfg.get("sched_on"):
        return True
    now_min = now_minutes() if now_min is None else now_min
    return in_window(now_min, parse_hhmm(cfg.get("sched_start")), parse_hhmm(cfg.get("sched_end")))


def effective_limit(cfg, now_min=None):
    """Bytes per second for new data right now (0 = unlimited). Honors the daytime speed limit."""
    base = SPEED_LIMITS.get(cfg.get("speed_limit"), 0)
    if cfg.get("limit_sched"):
        now_min = now_minutes() if now_min is None else now_min
        s, e = parse_hhmm(cfg.get("limit_from")), parse_hhmm(cfg.get("limit_to"))
        if s is not None and e is not None and s != e and in_window(now_min, s, e):
            lim = SPEED_LIMITS.get(cfg.get("limit_day"), 0)
            return lim or base
    return base


# ----------------------------------------------------------------------------- updates
def version_tuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", text or ""))


def is_newer(remote, local):
    r, l = version_tuple(remote), version_tuple(local)
    return bool(r) and r > l


# ----------------------------------------------------------------------------- presets
PRESET_KEYS = [
    "folder", "kind", "vq", "aq", "format", "pcodec", "mp3q", "subs", "sub_langs", "sub_embed", "embed",
    "save_thumb", "sponsorblock", "pquality", "pcfr", "paudio", "gpu", "keep", "psuffix", "tonemap", "conf_fps",
    "conf_res", "loudnorm", "lufs", "make_proxy", "proxy_res", "send_dir", "send_mode",
]

BUILTIN_PRESETS = {
    "Premiere 4K": {"kind": "Video", "vq": "4K", "format": "Premiere", "pcodec": "H.264", "tonemap": True,
                    "pquality": "Balanced"},
    "Premiere 1080p + proxy": {"kind": "Video", "vq": "1080p", "format": "Premiere", "pcodec": "H.264",
                               "make_proxy": True, "proxy_res": "540p"},
    "Quick 1080p": {"kind": "Video", "vq": "1080p", "format": "MP4"},
    "Archive best (MKV)": {"kind": "Video", "vq": "Best", "format": "MKV"},
    "Audio WAV 48k": {"kind": "Audio", "aq": "WAV"},
    "Audio MP3 320": {"kind": "Audio", "aq": "MP3", "mp3q": "320 kbps"},
}


def preset_from_cfg(cfg):
    return {k: cfg[k] for k in PRESET_KEYS if k in cfg}


def apply_preset(cfg, preset):
    out = dict(cfg)
    out.update({k: v for k, v in preset.items() if k in PRESET_KEYS})
    return out


# ----------------------------------------------------------------------------- credits + send to folder
_credit_lock = threading.Lock()


def credit_text(info, path, url):
    info = info or {}
    date = info.get("upload_date") or ""
    if re.fullmatch(r"\d{8}", date):
        date = f"{date[:4]}-{date[4:6]}-{date[6:]}"
    lines = [
        f"Title:     {info.get('title', '')}",
        f"Channel:   {info.get('uploader') or info.get('channel') or ''}",
        f"Source:    {info.get('webpage_url') or url}",
        f"Published: {date}",
        f"Saved:     {time.strftime('%Y-%m-%d %H:%M')}",
        f"File:      {os.path.basename(path or '')}",
    ]
    return "\n".join(lines) + "\n" + "-" * 60 + "\n"


def write_credits(folder, text):
    with _credit_lock:
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "Sources.txt"), "a", encoding="utf-8") as f:
            f.write(text)


def unique_path(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def send_file(path, dest_dir, mode):
    """mode: 'Copy' or 'Move'. Returns the new path. Keeps the file's Proxies neighbours together."""
    os.makedirs(dest_dir, exist_ok=True)
    target = unique_path(os.path.join(dest_dir, os.path.basename(path)))
    if mode == "Move":
        shutil.move(path, target)
    else:
        shutil.copy2(path, target)
    return target


def send_with_proxy(path, dest_dir, mode):
    """Sends the file and, if a matching proxy exists, the proxy too (into a Proxies folder)."""
    stem = os.path.splitext(os.path.basename(path))[0]
    proxy = os.path.join(os.path.dirname(path), "Proxies", stem + "_Proxy.mp4")
    new = send_file(path, dest_dir, mode)
    if os.path.isfile(proxy):
        send_file(proxy, os.path.join(dest_dir, "Proxies"), mode)
    return new


# ----------------------------------------------------------------------------- browser extension server
class ExtServer:
    """Tiny localhost-only HTTP server. The browser extension POSTs links to it.
    Protected by a secret token; only extension origins get CORS access."""

    def __init__(self, port, token, on_add, version="1", is_allowed=None, on_pair=None, handlers=None):
        self.port, self.token, self.on_add, self.version = int(port), token, on_add, version
        # optional: defaults() -> dict, addmany(items, opts) -> dict, probe(url) -> dict, show() -> None
        self.handlers = handlers or {}
        self.is_allowed = is_allowed or (lambda origin: False)  # origin already approved by the user?
        self.on_pair = on_pair or (lambda origin: False)  # asks the user to approve an extension origin
        self.httpd = None
        self.thread = None

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _origin_ok(self):
                o = self.headers.get("Origin", "")
                return o if re.match(r"^(chrome|moz|edge|safari-web)-extension://", o) else ""

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                o = self._origin_ok()
                if o:
                    self.send_header("Access-Control-Allow-Origin", o)
                    self.send_header("Vary", "Origin")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):
                o = self._origin_ok()
                self.send_response(204 if o else 403)
                if o:
                    self.send_header("Access-Control-Allow-Origin", o)
                    self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type, X-VD-Token")
                    self.send_header("Access-Control-Max-Age", "600")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _authorized(self):
                origin = self._origin_ok()
                if origin and outer.is_allowed(origin):
                    return True  # an extension the user approved
                tok = self.headers.get("X-VD-Token", "")
                return bool(tok) and hmac.compare_digest(tok.encode(), outer.token.encode())

            def do_GET(self):
                if self.path == "/ping":
                    origin = self._origin_ok()
                    self._send(200, {"app": "VideoDownloader", "version": outer.version,
                                     "paired": bool(origin and outer.is_allowed(origin))})
                elif self.path == "/defaults" and "defaults" in outer.handlers:
                    if not self._authorized():
                        return self._send(401, {"error": "not paired", "pair": bool(self._origin_ok())})
                    self._send(200, outer.handlers["defaults"]())
                else:
                    self._send(404, {"error": "not found"})

            def _body(self):
                """Always consume the request body so a kept-alive connection stays in sync."""
                try:
                    n = int(self.headers.get("Content-Length", "0") or 0)
                except ValueError:
                    n = -1
                if n < 0 or n > 1_000_000:
                    self.close_connection = True
                    return None
                return self.rfile.read(n) if n else b""

            def do_POST(self):
                raw = self._body()
                if raw is None:
                    return self._send(413, {"error": "bad or too large body"})
                if self.path == "/pair":
                    origin = self._origin_ok()
                    if not origin:
                        return self._send(403, {"error": "only browser extensions can pair"})
                    return self._send(200, {"paired": bool(outer.is_allowed(origin) or outer.on_pair(origin))})
                route = self.path
                if route not in ("/add", "/addmany", "/probe", "/show") or (
                        route != "/add" and route[1:] not in outer.handlers):
                    return self._send(404, {"error": "not found"})
                if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                    return self._send(415, {"error": "json only"})
                if not self._authorized():
                    return self._send(401, {"error": "not paired", "pair": bool(self._origin_ok())})
                try:
                    data = json.loads(raw or b"{}")
                    if not isinstance(data, dict):
                        raise ValueError
                    opts = data.get("opts") if isinstance(data.get("opts"), dict) else {}
                    if route == "/addmany":
                        items = [{"url": str(i.get("url", "")).strip(), "title": str(i.get("title", ""))[:300]}
                                 for i in (data.get("items") or [])[:500] if isinstance(i, dict)]
                        items = [i for i in items if re.match(r"^https?://\S+$", i["url"])]
                        if not items:
                            raise ValueError
                        return self._send(200, outer.handlers["addmany"](items, opts))
                    if route == "/show":
                        outer.handlers["show"]()
                        return self._send(200, {"ok": True})
                    url = str(data.get("url", "")).strip()
                    if not re.match(r"^https?://\S+$", url):
                        raise ValueError
                    if route == "/probe":
                        return self._send(200, outer.handlers["probe"](url))
                    mode = data.get("mode", "video")
                    if mode not in ("video", "audio"):
                        raise ValueError
                    title = str(data.get("title", ""))[:300]
                except Exception:
                    return self._send(400, {"error": "bad request"})
                res = outer.on_add(url, mode, opts, title)
                if not isinstance(res, dict):
                    res = {"ok": bool(res)}
                self._send(200, res)

        last = None
        for p in range(self.port, self.port + 6):
            try:
                self.httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
                self.port = p
                break
            except OSError as e:
                last = e
        if self.httpd is None:
            raise last
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.port

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
