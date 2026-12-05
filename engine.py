"""
Download engine for Video Downloader (no GUI code here).

* ParallelFetcher / FastHttpFD : IDM-style multi-connection downloading for yt-dlp
* PremierePP                   : converts finished downloads into Premiere Pro friendly files
"""
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

NOWIN = 0x08000000 if sys.platform == "win32" else 0

try:
    from yt_dlp.downloader import PROTOCOL_MAP
    from yt_dlp.downloader.http import HttpFD
    from yt_dlp.postprocessor import PostProcessor
    from yt_dlp.utils import DownloadCancelled
except Exception:  # lets the pure helpers be imported and tested without yt-dlp
    PROTOCOL_MAP = {}
    HttpFD = object

    class PostProcessor:  # minimal stand-in so the module can be tested without yt-dlp
        def __init__(self, downloader=None):
            self._downloader = downloader

    class DownloadCancelled(Exception):
        pass


# =============================================================================
#  1. IDM-style parallel downloader
# =============================================================================
class FetchError(Exception):
    pass


class ParallelFetcher:
    """Downloads one URL with many simultaneous HTTP range connections (resumable)."""

    CHUNK = 4 * 1024 * 1024

    def __init__(self, url, headers, dest, conns=16, chunk=None, timeout=30, limit=0):
        self.url = url
        self.headers = dict(headers or {})
        self.headers["Accept-Encoding"] = "identity"
        self.dest = dest
        self.meta = dest + ".json"
        self.conns = max(1, int(conns))
        self.chunk = int(chunk or self.CHUNK)
        self.timeout = timeout
        self.limit = limit if callable(limit) else int(limit or 0)  # bytes/s (0 = unlimited) or a function

    # -- helpers ------------------------------------------------------------
    def probe(self):
        req = urllib.request.Request(self.url, headers={**self.headers, "Range": "bytes=0-0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status != 206:
                raise FetchError("server has no range support")
            m = re.search(r"/(\d+)$", r.headers.get("Content-Range", ""))
            if not m:
                raise FetchError("unknown file size")
            r.read(1)
            return int(m.group(1))

    def _chunk_size(self, i, total):
        return min(self.chunk, total - i * self.chunk)

    def _save_meta(self, total, done):
        try:
            with open(self.meta, "w") as f:
                json.dump({"total": total, "chunk": self.chunk, "done": sorted(done)}, f)
        except Exception:
            pass

    def cleanup(self):
        for p in (self.dest, self.meta):
            try:
                os.remove(p)
            except OSError:
                pass

    # -- main ---------------------------------------------------------------
    def run(self, total, on_progress):
        """Blocks until finished. on_progress(done, total, speed, eta) may raise to abort."""
        n_chunks = math.ceil(total / self.chunk)
        done = set()
        if os.path.exists(self.dest) and os.path.exists(self.meta) and os.path.getsize(self.dest) == total:
            try:
                with open(self.meta) as f:
                    m = json.load(f)
                if m.get("total") == total and m.get("chunk") == self.chunk:
                    done = {int(i) for i in m.get("done", []) if 0 <= int(i) < n_chunks}
            except Exception:
                done = set()
        if not done:
            with open(self.dest, "wb") as f:
                f.truncate(total)

        lock = threading.Lock()
        state = {"bytes": sum(self._chunk_size(i, total) for i in done), "err": None}
        pending = queue.Queue()
        for i in range(n_chunks):
            if i not in done:
                pending.put(i)
        stop = threading.Event()
        base_bytes = state["bytes"]
        t_begin = time.time()

        def worker():
            try:
                f = open(self.dest, "r+b")
            except Exception as e:
                state["err"] = e
                stop.set()
                return
            with f:
                while not stop.is_set():
                    try:
                        i = pending.get_nowait()
                    except queue.Empty:
                        return
                    start = i * self.chunk
                    end = start + self._chunk_size(i, total) - 1
                    ok, last = False, None
                    for attempt in range(8):
                        if stop.is_set():
                            return
                        got = 0
                        try:
                            req = urllib.request.Request(
                                self.url, headers={**self.headers, "Range": f"bytes={start}-{end}"})
                            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                                if r.status != 206:
                                    raise OSError(f"HTTP {r.status} (range ignored)")
                                pos = start
                                while pos <= end:
                                    if stop.is_set():
                                        return
                                    buf = r.read(min(131072, end - pos + 1))
                                    if not buf:
                                        raise OSError("connection closed early")
                                    f.seek(pos)
                                    f.write(buf)
                                    pos += len(buf)
                                    got += len(buf)
                                    with lock:
                                        state["bytes"] += len(buf)
                                        sent = state["bytes"] - base_bytes
                                    lim = self.limit() if callable(self.limit) else self.limit
                                    if lim:
                                        ahead = sent / lim - (time.time() - t_begin)
                                        if ahead > 0.02:
                                            time.sleep(min(ahead, 0.5))
                            ok = True
                            break
                        except urllib.error.HTTPError as e:
                            last = e
                            with lock:
                                state["bytes"] -= got
                            if e.code in (403, 404, 410):
                                break  # expired or blocked link - retrying will not help
                            time.sleep(min(2 * (attempt + 1), 8))
                        except Exception as e:
                            last = e
                            with lock:
                                state["bytes"] -= got
                            time.sleep(min(2 * (attempt + 1), 8))
                    if ok:
                        with lock:
                            done.add(i)
                    else:
                        state["err"] = last or OSError("chunk failed")
                        stop.set()
                        return

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(self.conns, pending.qsize()))]
        for t in threads:
            t.start()

        t0 = last_t = last_save = time.time()
        last_b = state["bytes"]
        speed = 0.0
        try:
            while any(t.is_alive() for t in threads):
                time.sleep(0.25)
                now = time.time()
                b = state["bytes"]
                if now - last_t >= 0.5:
                    inst = (b - last_b) / (now - last_t)
                    speed = inst if speed == 0 else speed * 0.6 + inst * 0.4
                    last_t, last_b = now, b
                eta = (total - b) / speed if speed > 1 else None
                on_progress(b, total, speed, eta)
                if now - last_save > 2:
                    with lock:
                        snap = set(done)
                    self._save_meta(total, snap)
                    last_save = now
        except BaseException:
            stop.set()
            for t in threads:
                t.join(timeout=3)
            self._save_meta(total, set(done))
            raise
        for t in threads:
            t.join()
        if state["err"] is not None:
            raise FetchError(str(state["err"]))
        if len(done) != n_chunks:
            raise FetchError("download incomplete")
        on_progress(total, total, speed, 0)
        try:
            os.remove(self.meta)
        except OSError:
            pass


class _Fallback(Exception):
    pass


class FastHttpFD(HttpFD):
    """yt-dlp HTTP downloader that uses many parallel connections (like IDM). Falls back to
    the stock downloader whenever anything is unusual, so a download never fails because of it."""

    MIN_SIZE = 8 * 1024 * 1024

    def real_download(self, filename, info_dict):
        turbo = self.params.get("vd_turbo") or {}
        if (not turbo.get("enabled") or info_dict.get("is_live") or info_dict.get("fragments")
                or turbo.get("proxy")):
            return super().real_download(filename, info_dict)
        try:
            return self._turbo(filename, info_dict, int(turbo.get("connections", 16)),
                               turbo.get("limit", 0) or 0, int(turbo.get("timeout", 30) or 30))
        except DownloadCancelled:
            raise
        except Exception as e:
            try:
                self.to_screen(f"[turbo] using the standard downloader instead ({e})")
            except Exception:
                pass
        return super().real_download(filename, info_dict)

    def _turbo(self, filename, info_dict, conns, limit=0, timeout=30):
        url = info_dict["url"]
        headers = dict(info_dict.get("http_headers") or {})
        try:
            cookie = self.ydl.cookiejar.get_cookie_header(url)
            if cookie and "Cookie" not in headers:
                headers["Cookie"] = cookie
        except Exception:
            pass
        fetcher = ParallelFetcher(url, headers, filename + ".fast", conns=conns, limit=limit, timeout=timeout)
        total = fetcher.probe()
        if total < self.MIN_SIZE:
            raise _Fallback("small file")
        try:
            self.report_destination(filename)
        except Exception:
            pass
        t0 = time.time()

        def hook(done, tot, speed, eta):
            self._hook_progress(
                {"status": "downloading", "downloaded_bytes": done, "total_bytes": tot,
                 "speed": speed or None, "eta": eta, "filename": filename,
                 "tmpfilename": fetcher.dest, "elapsed": time.time() - t0},
                info_dict)

        try:
            fetcher.run(total, hook)
        except DownloadCancelled:
            raise
        except FetchError as e:
            fetcher.cleanup()
            raise _Fallback(str(e))
        self.try_rename(fetcher.dest, filename)
        self._hook_progress(
            {"status": "finished", "downloaded_bytes": total, "total_bytes": total,
             "filename": filename, "elapsed": time.time() - t0}, info_dict)
        return True


def install_turbo():
    try:
        PROTOCOL_MAP["http"] = FastHttpFD
        PROTOCOL_MAP["https"] = FastHttpFD
        return True
    except Exception:
        return False


# =============================================================================
#  2. Premiere Pro conversion
# =============================================================================
QUALITY_LEVELS = {"High": 0, "Balanced": 1, "Small": 2}
QTAB = {
    "libx264": (15, 18, 22), "libx265": (18, 21, 25),
    "h264_nvenc": (16, 19, 23), "hevc_nvenc": (19, 22, 26),
    "h264_qsv": (16, 19, 23), "hevc_qsv": (19, 22, 26),
    "h264_amf": (16, 18, 22), "hevc_amf": (18, 20, 24),
}
ENC_TEMPLATES = {
    "libx264": ["-c:v", "libx264", "-preset", "medium", "-crf", "{q}", "-profile:v", "high"],
    "libx265": ["-c:v", "libx265", "-preset", "medium", "-crf", "{q}", "-tag:v", "hvc1"],
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "{q}", "-b:v", "0", "-profile:v", "high"],
    "hevc_nvenc": ["-c:v", "hevc_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "{q}", "-b:v", "0", "-tag:v", "hvc1"],
    "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "{q}", "-preset", "slow", "-profile:v", "high"],
    "hevc_qsv": ["-c:v", "hevc_qsv", "-global_quality", "{q}", "-preset", "slow", "-tag:v", "hvc1"],
    "h264_amf": ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "{q}", "-qp_p", "{q2}", "-qp_b", "{q4}"],
    "hevc_amf": ["-c:v", "hevc_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "{q}", "-qp_p", "{q2}", "-qp_b", "{q4}",
                 "-tag:v", "hvc1"],
}


def enc_args(enc, level="Balanced"):
    q = QTAB[enc][QUALITY_LEVELS.get(level, 1)]
    return [a.format(q=q, q2=q + 2, q4=q + 4) for a in ENC_TEMPLATES[enc]]


def tool(name):
    return shutil.which(name) or name


def detect_encoders():
    """Returns the set of hardware encoders that really work on this PC."""
    ok = set()
    for name in ("h264_nvenc", "hevc_nvenc", "h264_qsv", "hevc_qsv", "h264_amf", "hevc_amf"):
        try:
            r = subprocess.run(
                [tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                 "color=black:s=256x256:d=0.2", "-frames:v", "1", "-pix_fmt", "yuv420p", "-c:v", name,
                 "-f", "null", "-"],
                capture_output=True, timeout=20, creationflags=NOWIN, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                ok.add(name)
        except Exception:
            pass
    return ok


def pick_encoder(target, use_gpu, available):
    if use_gpu:
        for suffix in ("nvenc", "qsv", "amf"):
            name = f"{target}_{suffix}"
            if name in available:
                return name
    return "libx264" if target == "h264" else "libx265"


def ffprobe_info(path):
    r = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        creationflags=NOWIN, stdin=subprocess.DEVNULL)
    data = json.loads(r.stdout or "{}")
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        dur = float((data.get("format") or {}).get("duration") or 0)
    except ValueError:
        dur = 0.0
    return {"v": v, "a": a, "duration": dur}


_FILTERS = None


def filter_support():
    """Names of the video/audio filters this ffmpeg build has (cached)."""
    global _FILTERS
    if _FILTERS is None:
        names = set()
        try:
            r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-filters"], capture_output=True, text=True,
                               timeout=30, creationflags=NOWIN, stdin=subprocess.DEVNULL)
            for line in r.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    names.add(parts[1])
        except Exception:
            pass
        _FILTERS = names
    return _FILTERS


def is_hdr(v):
    return (v or {}).get("color_transfer") in ("smpte2084", "arib-std-b67")


def tonemap_chain():
    f = filter_support()
    if "zscale" in f:
        return ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    if "tonemapx" in f:
        return "tonemapx=tonemap=hable:desat=0:p=bt709:t=bt709:m=bt709:r=tv:format=yuv420p"
    return None


FPS_MAP = {"23.976": "24000/1001", "29.97": "30000/1001", "59.94": "60000/1001"}


def conform_filters(v, opts):
    """Video and audio filters for HDR->SDR, resolution, frame rate and loudness. Returns (vf, af, notes, sdr_tag)."""
    opts = opts or {}
    vf, af, notes, sdr = [], [], [], False
    if opts.get("tonemap", True) and is_hdr(v):
        chain = tonemap_chain()
        if chain:
            vf.append(chain)
            sdr = True
            notes.append("HDR converted to SDR")
        else:
            notes.append("HDR video, but this ffmpeg has no tone-mapping filter - colors may look flat")
    res = opts.get("conf_res", "Original")
    if res and res != "Original" and "x" in res:
        w, h = res.split("x")
        vf.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos")
        vf.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black")
        notes.append(f"fitted into {res}")
    fps = opts.get("conf_fps", "Original")
    if fps and fps != "Original":
        vf.append("fps=" + FPS_MAP.get(fps, fps))
        notes.append(f"{fps} fps")
    if opts.get("loudnorm"):
        af.append(f"loudnorm=I={opts.get('lufs', -16)}:TP=-1.5:LRA=11")
        notes.append(f"loudness {opts.get('lufs', -16)} LUFS")
    return vf, af, notes, sdr


def make_plan(info, choice, available, use_gpu, opts=None):
    """choice: 'H.264' | 'HEVC' | 'ProRes'. Decides remux / audio fix / full transcode."""
    v, a = info["v"], info["a"]
    if v is None:
        raise RuntimeError("the file has no video stream")
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    vc, pix = v.get("codec_name"), v.get("pix_fmt") or ""
    ac = a.get("codec_name") if a else None
    vf, af, notes, sdr = conform_filters(v, opts)
    if choice == "ProRes":
        return {"mode": "prores", "ext": ".mov", "target": "prores", "enc": "prores_ks", "note": "; ".join(notes),
                "vf": vf, "af": af, "sdr": sdr}
    forced = choice == "H.264" and (w > 4096 or h > 2304)
    target = "hevc" if (choice == "HEVC" or forced) else "h264"
    v_ok = vc == target and pix in ("yuv420p", "yuvj420p") and not vf
    a_ok = ac in (None, "aac") and not af
    if v_ok and a_ok:
        mode = "remux"
    elif v_ok:
        mode = "audio"
    else:
        mode = "transcode"
    if forced:
        notes.insert(0, "resolution is above 4K, so HEVC is used (H.264 cannot do 8K)")
    return {
        "mode": mode, "ext": ".mp4", "target": target,
        "enc": pick_encoder(target, use_gpu, available) if mode == "transcode" else None,
        "note": "; ".join(notes), "vf": vf, "af": af, "sdr": sdr,
    }


def build_cmd(src, dst, plan, enc=None, legacy_vsync=False, opts=None):
    opts = opts or {}
    ab = opts.get("abitrate", "320k")
    cmd = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", src,
           "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "0", "-map_chapters", "0",
           "-progress", "pipe:1", "-nostats"]
    mode, target = plan["mode"], plan["target"]
    vf, af = plan.get("vf") or [], plan.get("af") or []
    if mode == "remux":
        cmd += ["-c", "copy"]
        if target == "hevc":
            cmd += ["-tag:v", "hvc1"]
    elif mode == "audio":
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", ab, "-ar", "48000"]
        if af:
            cmd += ["-af", ",".join(af)]
        if target == "hevc":
            cmd += ["-tag:v", "hvc1"]
    elif mode == "transcode":
        if vf:
            cmd += ["-vf", ",".join(vf)]
        cmd += enc_args(enc or plan["enc"], opts.get("quality", "Balanced"))
        cmd += ["-pix_fmt", "yuv420p"]
        if opts.get("cfr", True):
            cmd += ["-vsync", "cfr"] if legacy_vsync else ["-fps_mode", "cfr"]
        cmd += ["-c:a", "aac", "-b:a", ab, "-ar", "48000"]
        if af:
            cmd += ["-af", ",".join(af)]
    else:  # prores
        if vf:
            cmd += ["-vf", ",".join(vf)]
        cmd += ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0", "-pix_fmt", "yuv422p10le",
                "-c:a", "pcm_s16le", "-ar", "48000"]
        if af:
            cmd += ["-af", ",".join(af)]
    if plan.get("sdr") and mode in ("transcode", "prores"):
        cmd += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    if plan["ext"] == ".mp4":
        cmd += ["-movflags", "+faststart"]
    cmd.append(dst)
    return cmd


def build_proxy_cmd(src, dst, height, enc):
    cmd = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", src,
           "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "0",
           "-progress", "pipe:1", "-nostats", "-vf", f"scale=-2:{height}"]
    cmd += enc_args(enc, "Small")
    cmd += ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", dst]
    return cmd


def run_ffmpeg(cmd, duration, on_progress, cancel):
    """Runs ffmpeg, reports (fraction, speed_text). Raises DownloadCancelled / RuntimeError."""
    errf = tempfile.TemporaryFile()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, stdin=subprocess.DEVNULL,
                         text=True, creationflags=NOWIN)
    speed = ""
    try:
        for line in p.stdout:
            if cancel.is_set():
                p.kill()
                raise DownloadCancelled("cancelled")
            line = line.strip()
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    secs = int(line.split("=")[1]) / 1_000_000
                    if duration > 0:
                        on_progress(min(secs / duration, 1.0), speed)
                except ValueError:
                    pass
            elif line.startswith("speed="):
                speed = line.split("=")[1].strip()
    except BaseException:
        try:
            p.kill()
        except Exception:
            pass
        raise
    rc = p.wait()
    if rc != 0:
        errf.seek(0)
        tail = errf.read().decode("utf-8", "replace").strip()[-600:]
        raise RuntimeError(tail or f"ffmpeg exited with code {rc}")


class PremierePP(PostProcessor):
    """Runs after the file is in its final place. Makes it Premiere Pro friendly.
    opts: choice, gpu, keep, quality, cfr, abitrate, suffix, tonemap, conf_fps, conf_res, loudnorm, lufs,
          proxy, proxy_res"""

    def __init__(self, downloader, opts, available, cancel, on_progress, on_path, log):
        super().__init__(downloader)
        self.o = dict(opts)
        self.available, self.cancel = available, cancel
        self.on_progress, self.on_path, self.log = on_progress, on_path, log

    def run(self, info):
        src = info.get("filepath")
        if not src or not os.path.isfile(src):
            return [], info
        o = self.o
        probe = ffprobe_info(src)
        plan = make_plan(probe, o.get("choice", "H.264"), self.available, bool(o.get("gpu", True)), o)
        stem = os.path.splitext(src)[0]
        dst = stem + " [Premiere]" + plan["ext"]
        if plan["note"]:
            self.log("Premiere: " + plan["note"])
        label = {"remux": "Making it Premiere-ready (fast copy)", "audio": "Converting audio to AAC",
                 "transcode": "Converting for Premiere Pro", "prores": "Converting to ProRes"}[plan["mode"]]
        encoders = [plan["enc"]] if plan["mode"] == "transcode" else [None]
        if plan["mode"] == "transcode" and plan["enc"] not in ("libx264", "libx265"):
            encoders.append("libx264" if plan["target"] == "h264" else "libx265")

        def prog(frac, speed):
            self.on_progress(frac, f"{label}  -  {int(frac * 100)}%", f"speed {speed}" if speed else "")

        self.on_progress(0.0, label + "...", "")
        err = None
        for enc in encoders:
            try:
                try:
                    run_ffmpeg(build_cmd(src, dst, plan, enc, opts=o), probe["duration"], prog, self.cancel)
                except RuntimeError as e:
                    if "fps_mode" in str(e):
                        run_ffmpeg(build_cmd(src, dst, plan, enc, legacy_vsync=True, opts=o),
                                   probe["duration"], prog, self.cancel)
                    else:
                        raise
                err = None
                break
            except DownloadCancelled:
                self._rm(dst)
                raise
            except RuntimeError as e:
                err = e
                self._rm(dst)
                self.log(f"Premiere: {enc or plan['mode']} failed, trying next option ({str(e)[:160]})")
        if err is not None:
            raise RuntimeError("Premiere conversion failed: " + str(err)[:300])
        final = dst
        if not o.get("keep", False) and os.path.abspath(src) != os.path.abspath(dst):
            self._rm(src)
            if not o.get("suffix", True):
                clean = stem + plan["ext"]
                try:
                    os.replace(dst, clean)
                    final = clean
                except OSError:
                    pass
        if o.get("proxy") and plan["ext"] == ".mp4":
            self._proxy(final)
        info["filepath"] = final
        self.on_path(final)
        return [], info

    def _proxy(self, final):
        """Makes <folder>/Proxies/<name>_Proxy.mp4 (same frame rate and length) for Premiere's Attach Proxies."""
        try:
            height = int(str(self.o.get("proxy_res", "720p")).rstrip("p"))
            pinfo = ffprobe_info(final)
            vh = int((pinfo["v"] or {}).get("height") or 0)
            if vh and vh <= height * 1.1:
                self.log("Proxy skipped: the video is already small")
                return
            folder = os.path.join(os.path.dirname(final), "Proxies")
            os.makedirs(folder, exist_ok=True)
            dst = os.path.join(folder, os.path.splitext(os.path.basename(final))[0] + "_Proxy.mp4")
            enc = pick_encoder("h264", bool(self.o.get("gpu", True)), self.available)

            def prog(frac, speed):
                self.on_progress(frac, f"Creating proxy  -  {int(frac * 100)}%", f"speed {speed}" if speed else "")

            for e in dict.fromkeys([enc, "libx264"]):
                try:
                    run_ffmpeg(build_proxy_cmd(final, dst, height, e), pinfo["duration"], prog, self.cancel)
                    self.log(f"Proxy created: {dst}")
                    return
                except DownloadCancelled:
                    self._rm(dst)
                    raise
                except RuntimeError as ex:
                    self._rm(dst)
                    self.log(f"Proxy: {e} failed ({str(ex)[:120]})")
        except DownloadCancelled:
            raise
        except Exception as ex:
            self.log(f"Proxy skipped: {ex}")

    @staticmethod
    def _rm(path):
        try:
            os.remove(path)
        except OSError:
            pass


# =============================================================================
#  3. Generic file download (used by the app's self-update)
# =============================================================================
def download_file(url, dest, conns=16, progress=None, headers=None):
    """Downloads url to dest using many connections when the server allows it. progress(done, total)."""
    hdrs = {"User-Agent": "Mozilla/5.0 VideoDownloader", **(headers or {})}
    req = urllib.request.Request(url, headers={**hdrs, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        final, status = r.geturl(), r.status
        m = re.search(r"/(\d+)$", r.headers.get("Content-Range", ""))
    if status == 206 and m:
        total = int(m.group(1))
        part = dest + ".part"
        fetcher = ParallelFetcher(final, hdrs, part, conns=conns)
        try:
            fetcher.run(total, lambda d, t, s, e: progress(d, t) if progress else None)
            os.replace(part, dest)
            return dest
        except FetchError:
            fetcher.cleanup()
    req = urllib.request.Request(final, headers=hdrs)
    with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as out:
        total, done = int(r.headers.get("Content-Length") or 0), 0
        while True:
            buf = r.read(131072)
            if not buf:
                break
            out.write(buf)
            done += len(buf)
            if progress:
                progress(done, total)
    return dest
