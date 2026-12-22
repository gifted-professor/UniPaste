"""Run with python3 -m unittest discover -s tests -p test_hub.py (Python 3.9+)."""

import hashlib
import http.client
import json
from pathlib import Path
import secrets
import struct
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from hub.server import make_server


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def tiny_png():
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"\x00\x23\x74\xbc"))
            + chunk(b"IEND", b""))


class HubTests(unittest.TestCase):
    def setUp(self):
        scratch = HERE / ".scratch"
        scratch.mkdir(mode=0o700, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="hub-", dir=str(scratch)))
        self.admin = secrets.token_urlsafe(32)
        self.mac = secrets.token_urlsafe(32)
        devices = {
            digest(self.admin): {"name": "Mini", "role": "admin"},
            digest(self.mac): {"name": "Laptop", "role": "mac"},
        }
        (self.root / "devices.json").write_text(json.dumps(devices), encoding="utf-8")
        (self.root / "settings.json").write_text(
            json.dumps({"url": "https://example.test:47362"}), encoding="utf-8")
        self.ttl = 120
        self.port = None

    def start_hub(self):
        server = make_server(self.root, port=0, ttl=self.ttl)
        self.addCleanup(server.server_close)
        host, self.port = server.server_address[:2]
        self.assertEqual(host, "127.0.0.1")
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)

    def request(self, method, path, auth=None, body=None, mime=None, headers=None):
        if self.port is None:
            self.start_hub()
        fields = dict(headers or {})
        if auth:
            fields["Authorization"] = "Bearer " + auth
        if mime:
            fields["Content-Type"] = mime
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            conn.request(method, path, body=body, headers=fields)
            response = conn.getresponse()
            return (response.status, response.getheader("X-Revision"), response.read(),
                    response.getheader("Content-Type", "").split(";")[0])
        finally:
            conn.close()

    def publish(self, auth, data, mime="text/plain"):
        status, revision, _, _ = self.request("POST", "/v1/clip", auth, data, mime)
        self.assertEqual(status, 204)
        self.assertTrue(revision)
        return revision

    def test_auth_required(self):
        for path in ("/v1/head", "/v1/clip", "/v1/events?since=0"):
            for auth in (None, secrets.token_urlsafe(32)):
                self.assertEqual(self.request("GET", path, auth)[0], 401)
        status = self.request("POST", "/v1/clip", None, b"sample", "text/plain")[0]
        self.assertEqual(status, 401)
        self.assertEqual(self.request("GET", "/v1/clip", self.admin)[0], 204)

    def test_cross_origin_and_funnel_rejected(self):
        for fields in ({"Origin": "https://elsewhere.invalid"},
                       {"Tailscale-Funnel-Request": "true"}):
            status = self.request("POST", "/v1/clip", self.mac,
                                  b"sample", "text/plain", fields)[0]
            self.assertTrue(400 <= status < 500)
        self.assertEqual(self.request("GET", "/v1/clip", self.admin)[0], 204)

    def test_pair_once_and_revoke(self):
        self.assertEqual(self.request("POST", "/v1/invite", self.mac)[0], 403)
        status, _, raw, _ = self.request("POST", "/v1/invite", self.admin)
        self.assertEqual(status, 200)
        code = json.loads(raw)["code"]
        self.assertTrue(isinstance(code, str) and len(code) == 8 and code.isdigit())
        form = json.dumps({"name": "Tablet", "code": code}).encode()
        status, _, raw, _ = self.request("POST", "/v1/pair", None, form, "application/json")
        self.assertEqual(status, 200)
        web = json.loads(raw)["token"]
        self.assertTrue(isinstance(web, str) and len(web) >= 32)
        replay = self.request("POST", "/v1/pair", None, form, "application/json")[0]
        self.assertTrue(400 <= replay < 500)
        self.assertTrue(web not in (self.root / "devices.json").read_text(encoding="utf-8"))
        self.assertEqual(self.request("POST", "/v1/invite", web)[0], 403)
        self.publish(web, b"tablet sample")
        self.assertEqual(self.request("GET", "/v1/clip", self.mac)[2], b"tablet sample")
        self.assertEqual(self.request("DELETE", "/v1/device", web)[0], 204)
        self.assertEqual(self.request("GET", "/v1/clip", web)[0], 401)
        self.assertEqual(self.request("GET", "/v1/head", self.mac)[0], 204)

    def test_both_directions_and_no_echo(self):
        status, previous, _, _ = self.request("GET", "/v1/head", self.mac)
        self.assertEqual(status, 204)
        self.assertTrue(previous)
        for sender, receiver, data, mime in (
            (self.mac, self.admin, "剪贴板样本 📋\n第二行".encode(), "text/plain"),
            (self.admin, self.mac, tiny_png(), "image/png"),
        ):
            current = self.publish(sender, data, mime)
            self.assertNotEqual(previous, current)
            events = "/v1/events?" + urlencode({"since": previous})
            self.assertEqual(self.request("GET", events, receiver), (200, current, data, mime))
            self.assertEqual(self.request("GET", events, sender)[:3], (204, current, b""))
            self.assertEqual(self.request("GET", "/v1/head", receiver)[:2], (204, current))
            previous = current

    def test_expiration(self):
        self.ttl = 0.25
        self.publish(self.admin, b"short-lived")
        self.assertEqual(self.request("GET", "/v1/clip", self.mac)[0], 200)
        time.sleep(self.ttl + 0.1)
        status, _, data, _ = self.request("GET", "/v1/clip", self.mac)
        self.assertEqual((status, data), (204, b""))

    def test_rejected_upload_does_not_replace_last_clip(self):
        self.publish(self.mac, b"previous")
        otp = str(secrets.randbelow(900000) + 100000).encode()
        self.assertEqual(self.request("POST", "/v1/clip", self.admin, otp, "text/plain")[0], 422)
        for body, mime in ((b"bad", "application/octet-stream"), (b"no PNG", "image/png"),
                           (b"\xff\xfe", "text/plain")):
            status = self.request("POST", "/v1/clip", self.admin, body, mime)[0]
            self.assertTrue(400 <= status < 500)
        self.assertEqual(self.request("GET", "/v1/clip", self.admin)[2], b"previous")

    def test_size_checked_before_reading_body(self):
        for mime, size in (("text/plain", 1 << 20), ("image/png", 8 << 20)):
            fields = {"Content-Length": str(size + 1)}
            status = self.request("POST", "/v1/clip", self.mac, None, mime, fields)[0]
            self.assertEqual(status, 413)


if __name__ == "__main__":
    unittest.main()
