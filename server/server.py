#!/usr/bin/env python3
"""DiskDiary: a tiny local server for watching macOS disk usage.

Endpoints:
  GET /api/current        current disk numbers + today's delta
  GET /api/history        daily rows from db/disk_history.csv
  GET /api/scan?path=...  one-level listing with sizes (du, cached 10 min)
  GET /api/largest       biggest files on disk (background scan, cached 6 h)
  GET /*                  static files from ./ui

Run:  python3 server.py [--port 8765]
"""
import argparse
import json
import mimetypes
import os
import subprocess
import threading
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from snapshot import DATA, read_disk, read_history, take_snapshot

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = os.path.join(BASE, "ui")
CACHE_FILE = os.path.join(DATA, "scan_cache.json")
CACHE_TTL = 600          # seconds before a folder listing is rescanned
SCAN_TIMEOUT = 120       # seconds before giving up on a huge folder
HOME = os.path.expanduser("~")

LARGEST_CACHE = os.path.join(DATA, "largest_cache.json")
LARGEST_VERSION = 2
LARGEST_ROOT = HOME
# VM disk images are sparse containers, not user files - skip Docker's.
LARGEST_EXCLUDES = [os.path.join(HOME, "Library", "Containers", "com.docker.docker")]
LARGEST_TTL = 6 * 3600           # rescan the big-file list every 6 hours
LARGEST_MIN_SIZE = 20 * 1024 * 1024
LARGEST_KEEP = 50

_scan_lock = threading.Lock()   # only one heavy du at a time


# ---------------------------------------------------------------- scan cache

def load_cache():
    try:
        with open(CACHE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cache(cache):
    os.makedirs(DATA, exist_ok=True)
    # keep the 80 most recent entries so the file stays tiny
    items = sorted(cache.items(), key=lambda kv: kv[1].get("ts", 0))[-80:]
    with open(CACHE_FILE, "w") as f:
        json.dump(dict(items), f)


def scan_path(path):
    """List `path` with sizes. Directories get a one-level `du` (cached)."""
    if not os.path.isabs(path) or not os.path.exists(path):
        return {"error": f"not found: {path}"}, 404

    if os.path.isfile(path):
        return {
            "type": "file",
            "path": path,
            "name": os.path.basename(path),
            "size": os.path.getsize(path),
        }, 200

    with _scan_lock:
        cache = load_cache()
        hit = cache.get(path)
        if hit and time.time() - hit["ts"] < CACHE_TTL:
            return {"type": "dir", "path": path, "cached": True,
                    "total": hit["total"], "entries": hit["entries"]}, 200

        try:
            out = subprocess.run(
                ["du", "-k", "-d", "1", path],
                capture_output=True, text=True, timeout=SCAN_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return {"error": f"scan timed out after {SCAN_TIMEOUT}s: {path}"}, 504
        except OSError as e:
            return {"error": str(e)}, 500

        total = 0
        sizes = {}
        norm = os.path.normpath(path)
        for line in out.stdout.splitlines():
            size_k, _, p = line.partition("\t")
            try:
                size = int(size_k) * 1024
            except ValueError:
                continue
            p = os.path.normpath(p)
            if p == norm:
                total = size
            else:
                rel = os.path.relpath(p, norm)
                if rel and os.sep not in rel:
                    sizes[rel] = size

        # BSD du only prints directories, so add the files at this level.
        try:
            with os.scandir(path) as it:
                for entry in it:
                    if entry.name in sizes:
                        continue
                    try:
                        if entry.is_file(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            sizes[entry.name] = st.st_blocks * 512
                    except OSError:
                        continue
        except OSError:
            pass

        entries = []
        for name, size in sizes.items():
            full = os.path.join(path, name)
            entries.append({
                "name": name,
                "path": full,
                "size": size,
                "is_dir": os.path.isdir(full),
            })
        entries.sort(key=lambda e: e["size"], reverse=True)

        cache[path] = {"ts": time.time(), "total": total, "entries": entries}
        save_cache(cache)
        return {"type": "dir", "path": path, "cached": False,
                "total": total, "entries": entries}, 200


# ---------------------------------------------------------------- largest files

_largest_lock = threading.Lock()
_largest_scanning = False


def load_largest_cache():
    try:
        with open(LARGEST_CACHE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_largest_cache(obj):
    os.makedirs(DATA, exist_ok=True)
    tmp = LARGEST_CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, LARGEST_CACHE)


def find_largest(root=LARGEST_ROOT):
    """Walk `root` once (stat only) and keep the files using the most space."""
    min_mb = LARGEST_MIN_SIZE // (1024 * 1024)
    cmd = ["find", root, "-xdev"]
    for path in LARGEST_EXCLUDES:
        cmd += ["(", "-path", path, "-prune", ")", "-o"]
    cmd += ["-type", "f", "-size", f"+{min_mb}M", "-print0"]
    out = subprocess.run(cmd, capture_output=True, timeout=900)

    files, seen = [], set()
    for raw in out.stdout.split(b"\0"):
        if not raw:
            continue
        path = os.fsdecode(raw)
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = (st.st_dev, st.st_ino)   # same file via firmlinks / hard links
        if key in seen:
            continue
        seen.add(key)
        # allocated blocks, not the logical size: sparse files don't lie
        files.append({"path": path, "size": st.st_blocks * 512})
    files.sort(key=lambda e: e["size"], reverse=True)
    return files[:LARGEST_KEEP]


def start_largest_scan(root=LARGEST_ROOT):
    """Kick off one background scan; never runs two at the same time."""
    global _largest_scanning
    with _largest_lock:
        if _largest_scanning:
            return
        _largest_scanning = True

    def work():
        global _largest_scanning
        try:
            files = find_largest(root)
            save_largest_cache({
                "version": LARGEST_VERSION,
                "ts": time.time(),
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "root": root,
                "files": files,
            })
        except Exception:
            pass
        finally:
            with _largest_lock:
                _largest_scanning = False

    threading.Thread(target=work, daemon=True).start()


def largest_payload(limit, force=False):
    limit = max(1, min(50, limit))
    cache = load_largest_cache()
    cached = cache.get("files", [])
    # Drop entries deleted since the scan; that also invalidates the cache.
    existing = [f for f in cached if os.path.exists(f["path"])]
    vanished = len(existing) != len(cached)
    fresh = (
        existing
        and not vanished
        and cache.get("version") == LARGEST_VERSION
        and cache.get("root") == LARGEST_ROOT
        and time.time() - cache.get("ts", 0) < LARGEST_TTL
    )
    if force or not fresh:
        start_largest_scan(LARGEST_ROOT)
        status = "scanning"
    else:
        status = "ready"
    return {
        "status": status,
        "root": cache.get("root", LARGEST_ROOT),
        "generated_at": cache.get("generated_at"),
        "files": existing[:limit],
    }


# ---------------------------------------------------------------- api payloads

def current_payload():
    rows = read_history()
    total, used, free = read_disk()
    today = date.today().isoformat()
    delta = None
    if rows:
        prev = rows[-1]
        if prev["date"] == today and len(rows) >= 2:
            prev = rows[-2]
        if prev["date"] != today:
            delta = used - prev["used_bytes"]
    return {
        "total": total,
        "used": used,
        "free": free,
        "pct": round(used / total * 100, 1) if total else 0,
        "today": today,
        "delta": delta,
        "home": HOME,
    }


def history_payload():
    return {"rows": read_history()}


# ---------------------------------------------------------------- http handler

class Handler(BaseHTTPRequestHandler):
    server_version = "DiskDiary/1.0"

    def log_message(self, fmt, *args):
        pass  # keep the console quiet

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/current":
            return self.send_json(current_payload())
        if u.path == "/api/history":
            return self.send_json(history_payload())
        if u.path == "/api/scan":
            qs = parse_qs(u.query)
            path = qs.get("path", [HOME])[0]
            payload, status = scan_path(path)
            return self.send_json(payload, status)
        if u.path == "/api/largest":
            qs = parse_qs(u.query)
            try:
                limit = int(qs.get("limit", ["10"])[0])
            except ValueError:
                limit = 10
            force = qs.get("refresh", ["0"])[0] in ("1", "true")
            return self.send_json(largest_payload(limit, force))
        return self.serve_static(u.path)

    def serve_static(self, path):
        if path == "/":
            path = "/index.html"
        root = os.path.realpath(PUBLIC)
        full = os.path.realpath(os.path.join(root, path.lstrip("/")))
        if full != root and not full.startswith(root + os.sep):
            return self.send_error(403)
        if not os.path.isfile(full):
            return self.send_error(404)
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


# ---------------------------------------------------------------- snapshot loop

def snapshot_loop():
    """Snapshot now, then check hourly. Only writes when the numbers change."""
    while True:
        try:
            take_snapshot()
        except Exception:
            pass
        time.sleep(3600)


def main():
    ap = argparse.ArgumentParser(description="local disk usage dashboard")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    threading.Thread(target=snapshot_loop, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"DiskDiary running at http://127.0.0.1:{args.port}")
    print("press Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
