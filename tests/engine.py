"""Exercise the production Mac observer + long poll against two separate private boards."""
import time
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from hub.server import make_server, digest

os.umask(0o077)
scratch = root/'tests/.scratch'
scratch.mkdir(mode=0o700,exist_ok=True)
base = Path(tempfile.mkdtemp(dir=scratch))
(base/'settings.json').write_text(json.dumps(dict(url='https://demo.invalid:47362')))
# Only hashes go to disk. Random test credentials exist in child process memory.
keys = [secrets.token_urlsafe(32) for i in range(2)]
(base/'devices.json').write_text(json.dumps({digest(k):dict(role='mac',name='test') for k in keys}))
server = make_server(base)
threading.Thread(target=server.serve_forever,daemon=True).start()
subprocess.run(['swiftc','-swift-version','5','-D','UNIPASTE_TEST','-parse-as-library',
                *[str(root/'mac'/name) for name in ('Pasteboard.swift','Link.swift','Sync.swift')],
                str(root/'tests/MonitorTest.swift'),'-o',str(base/'monitor')],check=True)
env = os.environ.copy()
env.update(TEST_A=keys[0],TEST_B=keys[1])
proc = subprocess.Popen([str(base/'monitor'),str(base),'http://127.0.0.1:'+str(server.server_port),
                         str(root/'client/apple-touch-icon.png')],env=env)
deadline = time.monotonic() + 65
while not (base/'disconnect').exists() and proc.poll() is None and time.monotonic() < deadline:
    time.sleep(.03)
if (base/'disconnect').exists():
    port = server.server_port
    server.shutdown()
    server.server_close()
    # Wake active long polls with an empty authorization set. New requests
    # encounter a closed port until the relay comes back on the same port.
    with server.cv:
        server.devices = {}
        server.cv.notify_all()
    time.sleep(1.5)
    server = make_server(base,port)
    threading.Thread(target=server.serve_forever,daemon=True).start()
status = proc.wait(timeout=20)
server.shutdown()
server.server_close()
sys.exit(status)
