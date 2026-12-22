"""UniPaste private relay. Only the current clip is held, in process memory."""
import collections
import hashlib
import hmac
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import struct
import threading
import time
import urllib.parse
import zlib

STATIC = Path(__file__).resolve().parents[1] / "client"
MIB = 1024 * 1024
LIMITS = {"text/plain": MIB, "image/png": 8 * MIB}
SENSITIVE = re.compile(
    r"(?i)(?:^\s*\d{4,8}\s*$|(?:验证码|动态码|校验码|one.time (?:password|code)|verification code|\botp\b)"
    r".{0,48}\d{4}|-----BEGIN [\w ]*PRIVATE KEY-----|\bBearer\s+\S{8,}|\b(?:sk-|AIza|gh[pousr]_|xox[baprs]-|AKIA|ASIA|AQ\.)[a-zA-Z0-9_.-]{10,}"
    r"|(?:pass(?:word|wd)?|secret|token|api[_ -]?key|密码|密钥)[\"'\s]*[:=：]\s*\S+"
    r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+|^\s*[a-zA-Z0-9+_\-=/]{32,}\s*$)"
)

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def atomic_json(path, obj):
    temp = path.with_name("." + path.name + "." + secrets.token_hex(8))
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)

def valid_png(data):
    # Check structure and dimensions without decompressing untrusted input.
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset, found = 8, False
    for _ in range(16384):
        if offset + 12 > len(data):
            return False
        length, tag = struct.unpack_from(">I4s", data, offset)
        end = offset + length + 12
        if end > len(data) or zlib.crc32(data[offset+4:end-4]) != struct.unpack_from(">I", data, end-4)[0]:
            return False
        if offset == 8:
            if tag != b"IHDR" or length != 13:
                return False
            w, h = struct.unpack_from(">II", data, 16)
            if not (0 < w <= 8192 and 0 < h <= 8192 and w*h <= 16777216):
                return False
        elif tag in (b"IHDR", b"acTL", b"fdAT"):
            return False
        if tag == b"IDAT":
            found = True
        if tag == b"IEND":
            return found and end == len(data) and length == 0
        offset = end
    return False

def valid_clip(mime, data):
    if not data or len(data) > LIMITS.get(mime, 0):
        return False
    if mime == "image/png":
        return valid_png(data)
    try:
        text = data.decode("utf-8")
        return (bool(text.strip()) and "\x00" not in text and not SENSITIVE.search(text)
                and not re.search(r"(?i)file://|otpauth(?:-migration)?://|验证码|助记词|恢复密钥|一次性密码|动态口令|security code|seed phrase|recovery phrase", text)
                and not re.fullmatch(r"\s*\d(?:[\s-]?\d){3,7}\s*", text))
    except UnicodeError:
        return False

class Channel:
    def __init__(self, ttl):
        self.ttl = ttl
        self.clear()

    def clear(self):
        self.sender = self.content = self.mime = self.deadline = self.wall_deadline = None
        self.revision = secrets.token_hex(16)

    def put(self, sender, mime, content):
        self.revision = secrets.token_hex(16)
        self.sender, self.content, self.mime = sender, content, mime
        self.deadline = time.monotonic() + self.ttl
        self.wall_deadline = time.time() + self.ttl

    def expire(self):
        # On macOS the monotonic clock may stop during sleep.
        if self.deadline and (time.monotonic() >= self.deadline or time.time() >= self.wall_deadline):
            self.clear()
            return True
        return False

class Relay(http.server.ThreadingHTTPServer):
    request_queue_size = 32
    daemon_threads = True

    def __init__(self, root, port, ttl):
        self.root = Path(root)
        self.url = json.loads((self.root / "settings.json").read_text())["url"].rstrip("/")
        self.devices = json.loads((self.root / "devices.json").read_text())
        self.invite = None
        self.attempts = collections.deque()
        self.cv = threading.Condition()
        self.channels = {False: Channel(ttl), True: Channel(min(ttl, 30))}
        self.slots = threading.BoundedSemaphore(32)
        super().__init__(("127.0.0.1", port), Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # Never include request data or headers in diagnostics.
        pass

    def service_actions(self):
        with self.cv:
            for channel in self.channels.values():
                if channel.expire():
                    self.cv.notify_all()
            if self.invite and (self.invite[1] <= time.monotonic() or self.invite[2] <= time.time()):
                self.invite = None

    def save(self, updated):
        atomic_json(self.root / "devices.json", updated)
        self.devices = updated
        self.cv.notify_all()

    def pair(self, obj):
        with self.cv:
            now = time.monotonic()
            while self.attempts and self.attempts[0] < now - 120:
                self.attempts.popleft()
            if len(self.attempts) >= 10:
                return 429, {}
            self.attempts.append(now)
            code = str(obj.get("code", ""))
            if not (self.invite and now < self.invite[1] and time.time() < self.invite[2]
                    and re.fullmatch("[0-9]{8}", code)
                    and hmac.compare_digest(self.invite[0], digest(code))):
                return 403, {}
            if len(self.devices) >= 12:
                return 409, {}
            self.invite = None
            token = secrets.token_urlsafe(32)
            name = re.sub(r"[^\w .-]", "", str(obj.get("name", "")))[:32].strip() or "iOS"
            # Both client types are unprivileged. Only the host may invite or revoke peers.
            role = "mac" if obj.get("client") == "mac" else "web"
            self.save({**self.devices, digest(token): {"name": name, "role": role}})
            return 200, {"token": token}

class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 15
    server_version = "UniPaste"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self.reply(code)

    def reply(self, status, body=b"", mime="text/plain", revision=None):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store, private")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Connection", "close")
        if revision:
            self.send_header("X-Revision", revision)
        if status != 204:
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def result(self, status, obj):
        self.reply(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def read_body(self, limit):
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"\d{1,10}", lengths[0]):
            self.reply(400)
            return None
        count = int(lengths[0])
        if count > limit:
            self.reply(413)
            return None
        body = self.rfile.read(count)
        if len(body) != count:
            self.reply(400)
            return None
        return body

    def read_obj(self):
        body = self.read_body(1024)
        if body is None:
            return None
        try:
            value = json.loads(body)
            if isinstance(value, dict):
                return value
        except (ValueError, RecursionError):
            pass
        self.reply(400)
        return None

    def dispatch(self):
        s, headers, method = self.server, self.headers, self.command
        origins = headers.get_all("Origin", [])
        if ("Tailscale-Funnel-Request" in headers or "Transfer-Encoding" in headers or
            (origins and origins != [s.url]) or headers.get("Sec-Fetch-Site") == "cross-site" and self.path.startswith("/v1/")):
            return self.reply(403)
        if len(headers.get_all("Host", [])) != 1 or headers.get("Host") not in (urllib.parse.urlsplit(s.url).netloc, f"127.0.0.1:{s.server_port}", f"localhost:{s.server_port}"):
            return self.reply(403)
        path, _, query = self.path.partition("?")
        static = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
                  "/app.js": ("app.js", "application/javascript; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8")}
        if method == "GET" and path in static:
            file, mime = static[path]
            return self.reply(200, (STATIC / file).read_bytes(), mime)
        if method == "POST" and path == "/v1/pair":
            if headers.get_content_type() != "application/json":
                return self.reply(415)
            obj = self.read_obj()
            if obj is not None:
                self.result(*s.pair(obj))
            return
        auth = headers.get("Authorization", "")
        if len(headers.get_all("Authorization", [])) != 1 or not auth.startswith("Bearer ") or len(auth) > 180:
            return self.reply(401)
        who = digest(auth[7:])
        device = s.devices.get(who)
        if not device:
            return self.reply(401)
        can_pair = device["role"] == "admin"
        test = headers.get("X-UniPaste-Test") == "isolated"
        if test and device["role"] not in ("mac", "admin"):
            return self.reply(403)
        c = s.channels[test]
        if method == "POST" and path == "/v1/invite":
            if not can_pair:
                return self.reply(403)
            code = "%08d" % secrets.randbelow(10**8)
            with s.cv:
                s.invite = (digest(code), time.monotonic() + 120, time.time() + 120)
                s.attempts.clear()
            return self.result(200, {"code": code})
        if method == "DELETE" and path in ("/v1/device", "/v1/mobile", "/v1/peers"):
            if path != "/v1/device" and not can_pair:
                return self.reply(403)
            if path == "/v1/device" and device["role"] == "admin":
                return self.reply(403)
            with s.cv:
                def keep(key, peer):
                    if path == "/v1/device":
                        return key != who
                    if path == "/v1/mobile":
                        return peer["role"] != "web"
                    return peer["role"] == "admin"
                s.save({k:v for k,v in s.devices.items() if keep(k, v)})
                if path != "/v1/device":
                    s.invite = None
                for channel in s.channels.values():
                    if path != "/v1/device" or channel.sender == who:
                        channel.clear()
                s.cv.notify_all()
            return self.reply(204)
        if path == "/v1/clip" and method == "POST":
            mime = headers.get_content_type()
            if mime not in LIMITS or "Content-Type" not in headers:
                return self.reply(415)
            body = self.read_body(LIMITS[mime])
            if body is None:
                return
            if not valid_clip(mime, body):
                return self.reply(422)
            with s.cv:
                if who not in s.devices:
                    return self.reply(401)
                c.expire()
                # Mac clients reject superseded uploads. Web sends are explicit.
                expected = headers.get("If-Match")
                if expected and expected != c.revision and c.content and c.sender != who:
                    return self.reply(409, revision=c.revision)
                c.put(who, mime, body)
                rev = c.revision
                s.cv.notify_all()
            return self.reply(204, revision=rev)
        if method == "GET" and path in ("/v1/head", "/v1/clip", "/v1/events"):
            try:
                since = urllib.parse.parse_qs(query, max_num_fields=4).get("since", [""])[0]
            except ValueError:
                return self.reply(400)
            events = path == "/v1/events"
            with s.cv:
                c.expire()
                if events and c.revision == since:
                    s.cv.wait_for(lambda: c.revision != since or who not in s.devices, timeout=18)
                if who not in s.devices:
                    return self.reply(401)
                c.expire()
                send = (path != "/v1/head" and c.content and
                        (not events or (c.revision != since and c.sender != who)))
                data, mime, rev = c.content if send else None, c.mime, c.revision
            return self.reply(200, data, mime, rev) if data else self.reply(204, revision=rev)
        self.reply(404)

    do_POST = do_GET = do_DELETE = dispatch

def make_server(root, port=0, ttl=120):
    return Relay(root, port, ttl)

if __name__ == "__main__":
    os.umask(0o077)
    make_server(Path(__file__).resolve().parents[1], port=47361).serve_forever()
