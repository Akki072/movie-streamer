"""Movie Streamer: watch videos from this PC on a tablet or phone over home Wi-Fi.

Run:  python movie_streamer.py "D:\\Movies"
Needs only Python. Read-only, password protected, and refuses devices outside your network.
"""
import argparse
import base64
import getpass
import hashlib
import html
import ipaddress
import os
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
         ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}
RISKY = {".mkv", ".avi", ".mov"}
FAILS, FAIL_LOCK = {}, threading.Lock()
CSS = """:root{color-scheme:dark}body{font:17px/1.5 system-ui;background:#14171c;color:#eceff3;max-width:900px;margin:0 auto;padding:24px 18px}
a{color:inherit}h1{font-size:26px;overflow-wrap:anywhere}input{width:100%;box-sizing:border-box;font:inherit;padding:12px;border-radius:10px;border:1px solid #6b7585;background:#1e232b;color:inherit}
ul{list-style:none;padding:0}li a{display:block;padding:14px 4px;border-bottom:1px solid #323a46;text-decoration:none;overflow-wrap:anywhere}small{color:#aeb8c6;display:block}
video{width:100%;max-height:75vh;background:#000;border-radius:10px}"""


def library(root):
    """Map short ids to videos. Requests name an id, never a path, so nothing else can be read."""
    items = {}
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            p = Path(folder, name)
            if p.suffix.lower() in TYPES and p.resolve().is_relative_to(root):
                rel = p.relative_to(root).as_posix()
                items[hashlib.sha256(rel.encode()).hexdigest()[:16]] = p
    return items


def srt_to_vtt(raw):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    return "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d:\d\d),(\d{3})", r"\1.\2", text.replace("\r\n", "\n"))


def home_device(ip):
    a = ipaddress.ip_address(ip.split("%")[0])
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_loopback or a.is_private or a.is_link_local


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    root = items = login = None

    def log_message(self, *a):
        pass

    def send(self, code, body=b"", kind="text/html; charset=utf-8", extra=()):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *extra):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def allowed(self):
        ip = self.client_address[0]
        if not home_device(ip):
            self.send(403, "Only devices on the home network can connect.")
            return False
        with FAIL_LOCK:
            count, last = FAILS.get(ip, (0, 0))
        if count >= 8 and time.time() - last < 300:
            self.send(429, "Too many wrong passwords. Try again in 5 minutes.")
            return False
        given = self.headers.get("Authorization", "")
        if secrets.compare_digest(given.encode(), self.login):
            with FAIL_LOCK:
                FAILS.pop(ip, None)
            return True
        if given:  # a first visit has no password yet, so it isn't a failure
            with FAIL_LOCK:
                FAILS[ip] = (1 if time.time() - last >= 300 else count + 1, time.time())
        self.send(401, "Sign in to watch.", extra=[("WWW-Authenticate", 'Basic realm="Movies", charset="UTF-8"')])
        return False

    def page(self, title, body):
        self.send(200, f'<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">'
                       f"<title>{html.escape(title)}</title><style>{CSS}</style>{body}</html>")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.allowed():
            return
        parts = urlsplit(self.path).path.strip("/").split("/")
        if parts == [""]:
            type(self).items = library(self.root)
            return self.home()
        video = self.items.get(parts[1]) if len(parts) == 2 else None
        if not video or not video.is_file():
            return self.send(404, "Not found.")
        if parts[0] == "watch":
            self.watch(parts[1], video)
        elif parts[0] == "video":
            self.stream(video)
        elif parts[0] == "subs" and video.with_suffix(".srt").is_file() \
                and video.with_suffix(".srt").resolve().is_relative_to(self.root):
            self.send(200, srt_to_vtt(video.with_suffix(".srt").read_bytes()), "text/vtt; charset=utf-8")
        else:
            self.send(404, "Not found.")

    def home(self):
        rows = []
        for key, p in sorted(self.items.items(), key=lambda kv: str(kv[1]).lower()):
            folder = p.parent.relative_to(self.root).as_posix()
            note = f"{p.stat().st_size / 1e9:.2f} GB" + ("" if folder == "." else f" in {folder}")
            if p.suffix.lower() in RISKY:
                note += f". {p.suffix[1:].upper()} may not play in every browser"
            rows.append(f'<li><a href="/watch/{key}">{html.escape(p.stem)}<small>{html.escape(note)}</small></a></li>')
        self.page("Movies", '<h1>Movies</h1><input id=q type=search placeholder="Search" aria-label="Search movies"><ul>'
                  + ("".join(rows) or "<li>No videos in this folder yet.</li>") + "</ul><script>q.oninput=()=>document"
                  '.querySelectorAll("li").forEach(l=>l.hidden=!l.textContent.toLowerCase().includes(q.value.toLowerCase()))</script>')

    def watch(self, key, p):
        subs = f'<track kind=subtitles label=Subtitles src="/subs/{key}" default>' if p.with_suffix(".srt").is_file() else ""
        self.page(p.stem, f'<p><a href="/">All movies</a></p><h1>{html.escape(p.stem)}</h1>'
                  f'<video id=v controls playsinline preload=metadata src="/video/{key}">{subs}</video><p id=m role=status></p>'
                  '<script>v.onerror=()=>m.textContent="This browser can\'t play the file. Convert it to MP4 (H.264) and try again.";'
                  f'const k="pos-{key}";try{{v.onloadedmetadata=()=>{{const t=+localStorage.getItem(k);if(t>10&&t<v.duration-30)v.currentTime=t}};'
                  "v.ontimeupdate=()=>localStorage.setItem(k,v.currentTime)}catch(e){}</script>")

    def stream(self, p):
        size = p.stat().st_size
        start, end, code = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
        if m and any(m.groups()):  # tablets seek by asking for byte ranges
            a, b = m.groups()
            start, end = (int(a), min(int(b), size - 1) if b else size - 1) if a else (max(size - int(b), 0), size - 1)
            if start > end or start >= size:
                return self.send(416, extra=[("Content-Range", f"bytes */{size}")])
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", TYPES[p.suffix.lower()])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        left = end - start + 1
        try:
            with open(p, "rb") as f:
                f.seek(start)
                while left and (chunk := f.read(min(left, 1 << 18))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, TimeoutError):
            pass  # normal when the viewer skips ahead or closes the tab
        if left:
            self.close_connection = True


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # sends nothing; just asks which address would be used
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Stream a folder of videos over home Wi-Fi.")
    ap.add_argument("folder")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--user", default="movies")
    ap.add_argument("--ask-password", action="store_true", help="choose your own password instead of a new random one")
    args = ap.parse_args()
    root = Path(args.folder).expanduser().resolve()
    if not root.is_dir():
        ap.error("that folder doesn't exist")
    if args.ask_password:
        password = getpass.getpass("Password (8 or more characters): ")
        if len(password) < 8:
            ap.error("use at least 8 characters")
    else:
        password = secrets.token_hex(5)
    Handler.root, Handler.items = root, library(root)
    Handler.login = b"Basic " + base64.b64encode(f"{args.user}:{password}".encode())
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"Serving {len(Handler.items)} videos from {root}")
    print(f"On the tablet, open:  http://{lan_ip()}:{args.port}")
    print(f"User: {args.user}" + ("" if args.ask_password else f"   Password: {password}"), flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
