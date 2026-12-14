"""Console downloader with a progress bar, used by build.ps1.
usage: fetch.py URL DEST [connections]
Uses many parallel connections ("pieces", like IDM) when the server allows it, otherwise one stream.
Resumes an interrupted download automatically."""
import os
import re
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import FetchError, ParallelFetcher  # noqa: E402

HEADERS = {"User-Agent": "Mozilla/5.0 VideoDownloader"}


def fmt_eta(sec):
    if sec is None:
        return "--:--"
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}"


def show(done, total, speed, eta, note=""):
    width = 28
    frac = min(done / total, 1.0) if total else 0.0
    filled = int(width * frac)
    line = (f"      [{'#' * filled}{'-' * (width - filled)}] {frac * 100:5.1f}%  "
            f"{done / 1048576:6.1f}/{total / 1048576:.1f} MB  {speed / 1048576:5.1f} MB/s  ETA {fmt_eta(eta)}  {note}")
    sys.stdout.write("\r" + line + "   ")
    sys.stdout.flush()


def single_stream(url, dest):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done, t0, last = 0, time.time(), 0.0
        while True:
            buf = r.read(131072)
            if not buf:
                break
            f.write(buf)
            done += len(buf)
            now = time.time()
            if now - last > 0.25:
                last = now
                speed = done / max(now - t0, 0.001)
                show(done, total or done, speed, (total - done) / speed if total and speed else None, "1 connection")
        show(done, total or done, done / max(time.time() - t0, 0.001), 0, "1 connection")
    sys.stdout.write("\n")


def main():
    url, dest = sys.argv[1], sys.argv[2]
    conns = int(sys.argv[3]) if len(sys.argv) > 3 else 16

    # resolve redirects first (GitHub releases redirect to a signed storage URL)
    req = urllib.request.Request(url, headers={**HEADERS, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        final, status = r.geturl(), r.status
        m = re.search(r"/(\d+)$", r.headers.get("Content-Range", ""))
    if status != 206 or not m:
        print("      (server does not allow split downloads - using one connection)")
        single_stream(final, dest)
        return

    total = int(m.group(1))
    fetcher = ParallelFetcher(final, HEADERS, dest, conns=conns)
    key_file = dest + ".key"
    key = f"{final.split('?')[0]}|{total}"
    try:
        if os.path.exists(key_file) and open(key_file).read() != key:
            fetcher.cleanup()  # leftovers of a different version - start fresh
    except OSError:
        pass
    with open(key_file, "w") as f:
        f.write(key)

    resumed = os.path.exists(dest + ".json")
    print(f"      {total / 1048576:.1f} MB, {conns} connections{' (resuming)' if resumed else ''}")
    t0 = time.time()

    def cb(done, tot, speed, eta):
        show(done, tot, speed, eta, f"x{conns}")

    try:
        fetcher.run(total, cb)
    except FetchError as e:
        sys.stdout.write("\n")
        print(f"      split download failed ({e}) - retrying with one connection")
        fetcher.cleanup()
        single_stream(final, dest)
        os.remove(key_file)
        return
    sys.stdout.write("\n")
    print(f"      done in {time.time() - t0:.0f} s")
    try:
        os.remove(key_file)
    except OSError:
        pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n      cancelled (run command.bat again to resume)")
        sys.exit(2)
    except Exception as exc:
        print(f"\n      download error: {exc}")
        sys.exit(1)
