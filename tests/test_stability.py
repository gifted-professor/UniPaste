"""Content-free status, restart boundaries and concurrent clients."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import stat
import threading
import time
import unittest
from unittest.mock import patch
import test_hub
from hub.server import Channel, valid_clip


class Stability(unittest.TestCase):
    setUp = test_hub.HubTests.setUp
    start_hub = test_hub.HubTests.start_hub
    publish = test_hub.HubTests.publish
    request = test_hub.HubTests.request

    def invite(self):
        status, _, body, _ = self.request("POST", "/v1/invite", self.admin)
        self.assertEqual(status, 200)
        return json.loads(body)["code"]

    def pair(self, code, mac=False):
        body = json.dumps({"code": code, "client": "mac" if mac else "web",
                           "role": "admin", "invite": True}).encode()
        return self.request("POST", "/v1/pair", None, body, "application/json")

    def test_expiry_across_sleep_and_wall_clock_rollback(self):
        channel = Channel(120)
        channel.put("mock", "text/plain", b"test")
        with patch("hub.server.time.time", return_value=time.time()+150):
            self.assertTrue(channel.expire())
        channel.put("mock", "text/plain", b"test")
        with patch("hub.server.time.time", return_value=0), patch(
                "hub.server.time.monotonic", return_value=channel.deadline + 1):
            self.assertTrue(channel.expire())
        code = self.invite()
        with patch("hub.server.time.time", return_value=time.time()+150):
            self.assertEqual(self.pair(code)[0], 403)

    def test_concurrent_pairing_one_winner_and_no_escalation(self):
        code = self.invite()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.pair(code, mac=True), range(8)))
        self.assertEqual(sorted(r[0] for r in results), [200]+[403]*7)
        device = json.loads(next(r[2] for r in results if r[0] == 200))["token"]
        self.assertEqual(self.request("POST", "/v1/invite", device)[0], 403)
        self.assertEqual(self.request("DELETE", "/v1/peers", device)[0], 403)
        self.assertEqual(stat.S_IMODE((self.root / "devices.json").stat().st_mode), 0o600)
        self.assertEqual(self.request("DELETE", "/v1/peers", self.admin)[0], 204)
        self.assertEqual(self.request("GET", "/v1/head", device)[0], 401)
        self.assertEqual(self.request("GET", "/v1/head", self.admin)[0], 204)

    def test_rate_limit_and_new_code(self):
        code = self.invite()
        for _ in range(10):
            self.assertEqual(self.pair("invalid")[0], 403)
        self.assertEqual(self.pair(code)[0], 429)
        self.assertEqual(self.pair(self.invite())[0], 200)

    def test_simultaneous_conflict_keeps_one_value(self):
        old = self.request("GET", "/v1/head", self.mac)[1]
        def post(params):
            sender, body = params
            return self.request("POST", "/v1/clip", sender, body, "text/plain", {"If-Match": old})
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(post, [(self.mac, b"first"), (self.admin, b"second")]))
        self.assertEqual(sorted(r[0] for r in results), [204, 409])
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(self.request("GET", "/v1/clip", self.mac)[2],
                         b"first" if results[0][0] == 204 else b"second")

    def test_revoke_during_long_poll(self):
        old = self.request("GET", "/v1/head", self.mac)[1]
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.request, "GET", "/v1/events?since="+old, self.mac)
            time.sleep(.08)
            self.assertEqual(self.request("DELETE", "/v1/peers", self.admin)[0], 204)
            self.assertEqual(future.result(timeout=2)[0], 401)

    def test_isolation_and_web_no_test_access(self):
        hdr = {"X-UniPaste-Test": "isolated"}
        self.publish(self.mac, b"ordinary")
        self.assertEqual(self.request("POST", "/v1/clip", self.admin, b"demo", "text/plain", hdr)[0], 204)
        self.assertEqual(self.request("GET", "/v1/clip", self.mac, headers=hdr)[2], b"demo")
        self.assertEqual(self.request("GET", "/v1/clip", self.mac)[2], b"ordinary")
        key = json.loads(self.pair(self.invite())[2])["token"]
        self.assertEqual(self.request("GET", "/v1/clip", key, headers=hdr)[0], 403)

    def test_incomplete_or_invalid_requests_keep_state(self):
        self.publish(self.admin, b"unchanged")
        self.assertEqual(self.request("GET", "/v1/events?a=1&b=2&c=3&d=4&e=5", self.mac)[0], 400)
        for item in ["验证码", "0 0 0 0 0 0", "file:///example", "otpauth://example"]:
            self.assertFalse(valid_clip("text/plain", item.encode()))
        self.assertEqual(self.request("GET", "/v1/clip", self.mac)[2], b"unchanged")
        self.assertEqual(self.request("GET", "/v1/head", self.mac)[2], b"")

    def test_payload_boundary_and_no_history_files(self):
        data = b"sample. " * (1024 * 128)
        self.publish(self.admin, data)
        self.assertEqual(self.request("GET", "/v1/clip", self.mac)[2], data)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"devices.json", "settings.json"})
