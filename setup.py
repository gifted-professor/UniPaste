#!/usr/bin/python3
"""User-level UniPaste setup. No remote shells or copied credentials required."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parent
HOME = Path.home()
BASE = HOME / "Library/Application Support/UniPaste"
AGENTS = HOME / "Library/LaunchAgents"
APP = HOME / "Applications/UniPaste.app"
CLIENT = "local.unipaste.client"
HUB = "local.unipaste.hub"
GUI = f"gui/{os.getuid()}"
LOCAL = "http://127.0.0.1:47361"
PORT = "47362"


def run(*args, data=None, check=True, timeout=45):
    return subprocess.run([str(s) for s in args], input=data, stdout=subprocess.PIPE,
                          check=check, timeout=timeout)


def private_url(raw):
    """Validate the literal host before sending a user-entered pairing code."""
    value = raw.strip().removesuffix("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+\.ts\.net:47362", value):
        raise ValueError("Use the complete https://…ts.net:47362 address shown by the host.")
    return value.lower()


def ts(*args):
    binary = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    return run(binary, *args).stdout


def routes():
    return json.loads(ts("serve", "status", "--json")) or {}


def is_private_route(config, url):
    host = urlsplit(url).netloc
    web = (config.get("Web") or {}).get(host, {}).get("Handlers", {})
    return ((config.get("TCP") or {}).get(PORT, {}).get("HTTPS") is True
            and web == {"/": {"Proxy": LOCAL}}
            and not any(k.endswith(":" + PORT) and v for k, v in (config.get("AllowFunnel") or {}).items()))


def port_used(config):
    return (PORT in (config.get("TCP") or {}) or any(
        k.endswith(":" + PORT) for key in ("Web", "AllowFunnel") for k in (config.get(key) or {})))


def host_url():
    state = json.loads(ts("status", "--json"))
    if state.get("BackendState") != "Running":
        raise RuntimeError("Sign in to Tailscale and connect first.")
    dns = state["Self"]["DNSName"].rstrip(".")
    return private_url(f"https://{dns}:{PORT}")


def configure_route(url):
    if url != host_url():
        raise RuntimeError("The current Tailscale identity differs from the configured host.")
    existing = routes()
    if is_private_route(existing, url):
        return
    if port_used(existing):
        raise RuntimeError("Port 47362 already has a different Serve or Funnel rule. Left it unchanged.")
    ts("serve", "--bg", "--yes", "--https=" + PORT, LOCAL)
    if not is_private_route(routes(), url):
        raise RuntimeError("Private HTTPS route verification failed. Check tailscale serve status.")


def pair(url, code):
    # Keep the one-time code and returned device key out of command arguments.
    url = private_url(url)
    if not re.fullmatch(r"[0-9]{8}", code):
        raise ValueError("Expected eight digits.")
    payload = json.dumps({"code": code, "client": "mac", "name": "Mac"}).encode()
    res = run("/usr/bin/curl", "-q", "--fail", "--silent", "--show-error",
              "--max-time", "25", "--max-filesize", "2048", "--proto", "=https",
              "--header", "Content-Type: application/json", "--data-binary", "@-",
              url + "/v1/pair", data=payload)
    key = json.loads(res.stdout).get("token", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", key):
        raise ValueError("Invalid pairing response.")
    return key


def plist(label):
    return AGENTS / (label + ".plist")


def write_agent(label, args):
    spec = {"Label": label, "ProgramArguments": list(map(str, args)),
            "RunAtLoad": True, "ThrottleInterval": 10, "LimitLoadToSessionType": "Aqua",
            "KeepAlive": True if label == HUB else {"SuccessfulExit": False},
            "ProcessType": "Background" if label == HUB else "Interactive",
            "Umask": 0o077}
    with plist(label).open("xb") as f:
        plistlib.dump(spec, f)


def preflight(host):
    for path in (APP, BASE, plist(HUB), plist(CLIENT)):
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"{path} already exists. Installation will not overwrite it.")
    if host:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 47361))
        if port_used(routes()):
            raise RuntimeError("Port 47362 is already configured. No changes made.")


def install_files(app, url, key, host):
    url = private_url(url)
    APP.parent.mkdir(exist_ok=True)
    AGENTS.mkdir(exist_ok=True)
    BASE.mkdir(mode=0o700)
    (BASE / "installed-by").write_text("unipaste-public-v1")
    shutil.copytree(app, APP)
    run("/usr/bin/codesign", "--verify", "--strict", APP)
    with (BASE / "device.key").open("x") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(key)
    settings = dict(name="中转 Mac" if host else "Mac", endpoint=LOCAL if host else url, url=url)
    (BASE / "settings.json").write_text(json.dumps(settings))
    if host:
        (BASE / "hub").mkdir()
        (BASE / "client").mkdir()
        shutil.copyfile(SOURCE / "hub/server.py", BASE / "hub/server.py")
        for name in ("app.js", "index.html", "apple-touch-icon.png", "style.css"):
            shutil.copyfile(SOURCE / "client" / name, BASE / "client" / name)
        fingerprint = hashlib.sha256(key.encode()).hexdigest()
        (BASE / "devices.json").write_text(json.dumps({fingerprint: dict(name="Host", role="admin")}))
        write_agent(HUB, ["/usr/bin/python3", "-IB", BASE / "hub/server.py"])
    write_agent(CLIENT, [APP / "Contents/MacOS/UniPaste"])


def service(label):
    return run("/bin/launchctl", "print", GUI + "/" + label, check=False)


def start_agent(label):
    result = service(label)
    if result.returncode != 0:
        run("/bin/launchctl", "bootstrap", GUI, plist(label))
    elif b"state = running" not in result.stdout:
        run("/bin/launchctl", "kickstart", GUI + "/" + label)


def launch():
    settings = json.loads((BASE / "settings.json").read_text())
    url = private_url(settings["url"])
    app = APP / "Contents/MacOS/UniPaste"
    if settings["endpoint"] == LOCAL:
        start_agent(HUB)
        for _ in range(24):
            if run(app, "--verify", "head", check=False).returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Relay did not answer. Check the host service and port 47361.")
        configure_route(url)
        print("Private address for pairing:", url)
    else:
        run(app, "--verify", "head")
    start_agent(CLIENT)
    print("UniPaste started. Use the clipboard icon in the menu bar.")


def install(host):
    preflight(host)
    url = host_url() if host else private_url(input("Host HTTPS address: "))
    print("This installs a login item and enables automatic text and image sync.")
    if host:
        print("This Mac will also run a relay via private Tailscale Serve on port 47362.")
    if input("Continue? [y/N] ").strip().lower() not in ("y", "yes"):
        return
    run("/bin/bash", SOURCE / "build.sh", timeout=360)
    app = SOURCE / "build/UniPaste.app"
    run("/usr/bin/codesign", "--verify", "--strict", app)
    if host:
        key = secrets.token_urlsafe(32)
    else:
        print("Choose 配对新设备 on the host Mac now. Codes expire after two minutes.")
        if not sys.stdin.isatty():
            raise RuntimeError("Pair from an interactive terminal.")
        key = pair(url, getpass.getpass("One-time code (hidden): ").strip())
    install_files(app, url, key, host)
    launch()


def status():
    for label in (HUB, CLIENT):
        if plist(label).exists():
            result = service(label)
            print(label, "running" if b"state = running" in result.stdout else "inactive")
    if (BASE / "status.json").is_file():
        print("Last client report:", (BASE / "status.json").read_text())
    if not APP.exists():
        raise RuntimeError("UniPaste is not installed.")
    run(APP / "Contents/MacOS/UniPaste", "--verify", "head")
    print("Relay authentication passed. No clipboard content was read.")


def archive():
    """Stop this installation only and preserve its files in a private directory."""
    if (BASE / "installed-by").read_text() != "unipaste-public-v1":
        raise RuntimeError("This installation was not created by this installer.")
    for path in (BASE, APP, plist(CLIENT), plist(HUB)):
        if path.is_symlink():
            raise RuntimeError(f"Refusing to archive a symbolic link: {path}")
    local = (BASE / "devices.json").is_file()
    url = private_url(json.loads((BASE / "settings.json").read_text())["url"]) if local else None
    if input("Stop UniPaste and archive local data including the device key? [y/N] ").lower() != "y":
        return
    if local:
        current = routes()
        if is_private_route(current, url):
            ts("serve", "--https=" + PORT, "off")
            if port_used(routes()):
                raise RuntimeError("The route is still active. Check tailscale serve status.")
        elif port_used(current):
            raise RuntimeError("The Tailscale rule has changed. Left it untouched.")
    for label in (CLIENT, HUB):
        if plist(label).is_file() and service(label).returncode == 0:
            run("/bin/launchctl", "bootout", GUI + "/" + label)
    dest = BASE.parent / ("UniPaste-archive-" + secrets.token_hex(6))
    dest.mkdir(mode=0o700)
    for path in (plist(CLIENT), plist(HUB), APP, BASE):
        if path.exists():
            path.rename(dest / path.name)
    print("Private archive (do not share):", dest)
    if not local:
        print("The host still has a registration. Revoke it on the host if needed.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["host", "join", "start", "status", "archive"])
    cmd = parser.parse_args().command
    if sys.platform != "darwin" or os.getuid() == 0:
        parser.error("Run as the signed-in user on macOS, without sudo.")
    if cmd == "archive":
        archive()
    elif cmd == "status":
        status()
    elif cmd == "start":
        launch()
    else:
        install(cmd == "host")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError, EOFError) as exc:
        print("UniPaste:", exc, file=sys.stderr)
        sys.exit(1)
