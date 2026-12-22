"""Installation fixtures never modify login items, Tailscale or real user data."""
from pathlib import Path
import importlib.util
import json
import os
import plistlib
import secrets
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installer", SOURCE / "setup.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
URL = "https://host.example.ts.net:47362"
ROUTE = {"TCP": {"47362": {"HTTPS": True}}, "Web": {
    "host.example.ts.net:47362": {"Handlers": {"/": {"Proxy": installer.LOCAL}}}}}


class Installer(unittest.TestCase):
    def setUp(self):
        parent = SOURCE / "tests/.scratch"
        parent.mkdir(mode=0o700, exist_ok=True)
        self.sandbox = Path(tempfile.mkdtemp(dir=str(parent)))
        local = self.sandbox / "support"
        local.mkdir()
        self.root = local / "UniPaste"
        self.app = self.sandbox / "apps/UniPaste.app"
        self.fake = self.sandbox / "build/UniPaste.app"
        self.fake.mkdir(parents=True)
        assets = self.sandbox / "source"
        (assets / "hub").mkdir(parents=True)
        (assets / "hub/server.py").write_bytes((SOURCE / "hub/server.py").read_bytes())
        (assets / "client").mkdir()
        for name in ("apple-touch-icon.png", "style.css", "index.html", "app.js"):
            (assets / "client" / name).write_text("fixture")
        context = patch.multiple(installer, SOURCE=assets, BASE=self.root, APP=self.app,
                                 AGENTS=self.sandbox / "agents")
        context.start()
        self.addCleanup(context.stop)
        commands = patch.object(installer, "run", return_value=subprocess.CompletedProcess([], 1, b""))
        self.commands = commands.start()
        self.addCleanup(commands.stop)

    def provision(self, host):
        key = secrets.token_urlsafe(32)
        installer.install_files(self.fake, URL, key, host)
        file = self.root / "device.key"
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
        self.assertTrue(installer.plist(installer.CLIENT).is_file())
        self.assertEqual(installer.plist(installer.HUB).is_file(), host)
        self.assertEqual((self.root / "devices.json").is_file(), host)
        self.assertEqual((self.root / "hub/server.py").is_file(), host)
        for p in [*self.root.rglob("*"), *installer.AGENTS.glob("*.plist")]:
            if p.is_file() and p != file:
                self.assertTrue(key.encode() not in p.read_bytes())
        spec = plistlib.loads(installer.plist(installer.CLIENT).read_bytes())
        self.assertTrue(spec["RunAtLoad"])
        self.assertEqual(spec["ProgramArguments"], [str(self.app / "Contents/MacOS/UniPaste")])
        with self.assertRaises(FileExistsError):
            installer.preflight(host)
        self.assertTrue(file.read_text() == key)

    def test_host_relay_and_no_overwrite(self):
        self.provision(True)

    def test_client_and_archive(self):
        self.provision(False)
        with patch("builtins.input", return_value="y"), patch("builtins.print"):
            installer.archive()
        self.assertFalse(self.root.exists())
        self.assertEqual(len(list(self.root.parent.glob("UniPaste-archive-*/UniPaste/device.key"))), 1)

    def test_only_full_tailnet_urls(self):
        self.assertEqual(installer.private_url(URL + "/"), URL)
        for invalid in ["http://host.example.ts.net:47362", URL + "?x", URL + "/extra",
                        URL + "@example.org", URL + ".example.org", "https://other.invalid:47362"]:
            with self.assertRaises(ValueError):
                installer.private_url(invalid)

    def test_pair_does_not_put_codes_in_argv(self):
        code = "%08d" % secrets.randbelow(100000000)
        key = secrets.token_urlsafe(32)
        self.commands.return_value = subprocess.CompletedProcess([], 0, json.dumps({"token":key}).encode())
        self.assertTrue(installer.pair(URL, code) == key)
        args = self.commands.call_args
        self.assertTrue(code not in str(args.args) and key not in str(args.args))
        self.assertEqual(json.loads(args.kwargs["data"])["client"], "mac")

    def test_private_route_and_funnel_refusal(self):
        self.assertTrue(installer.is_private_route(ROUTE, URL))
        public = dict(ROUTE, AllowFunnel={"host.example.ts.net:47362": True})
        self.assertFalse(installer.is_private_route(public, URL))
        with patch.object(installer, "host_url", return_value=URL), patch.object(
                installer, "routes", return_value=public), self.assertRaises(RuntimeError):
            installer.configure_route(URL)
        self.commands.assert_not_called()

    def test_partial_setup_reuses_correct_route(self):
        with patch.object(installer, "host_url", return_value=URL), patch.object(
                installer, "routes", return_value=ROUTE):
            installer.configure_route(URL)
        self.commands.assert_not_called()
