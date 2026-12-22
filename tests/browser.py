"""A private browser profile with mocked clipboard APIs and an isolated local hub."""
import http.client
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub.server import make_server, digest
from playwright.sync_api import sync_playwright
(ROOT/'build').mkdir(exist_ok=True)
scratch = ROOT/'tests'/'.scratch'
scratch.mkdir(exist_ok=True, mode=0o700)
path = Path(tempfile.mkdtemp(dir=scratch))
admin = secrets.token_urlsafe(32)
(path/'settings.json').write_text(json.dumps({"url":"https://test.invalid:47362"}))
(path/'devices.json').write_text(json.dumps({digest(admin):{"name":"Test","role":"admin"}}))
server = make_server(path)
url = 'http://127.0.0.1:' + str(server.server_port)
server.url = url
threading.Thread(target=server.serve_forever, daemon=True).start()
def request(method, route):
    conn = http.client.HTTPConnection('127.0.0.1', server.server_port)
    conn.request(method, '/v1/'+route, headers={'Authorization':'Bearer '+admin})
    res = conn.getresponse()
    data = res.read()
    conn.close()
    return data
with sync_playwright() as p:
    engine = os.environ.get('UNIPASTE_BROWSER', 'chromium')
    chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    installed = chrome if engine == 'chromium' and Path(chrome).exists() else None
    browser = getattr(p,engine).launch(executable_path=installed,headless=True)
    page = browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    errors=[]
    page.on('pageerror', lambda error: errors.append(type(error).__name__))
    page.add_init_script("""Object.defineProperty(navigator,'clipboard',{value:{
      readText:async()=>'Isolated test',write:async(items)=>{window.__testCopied=await (await items[0].getType('text/plain')).text()},
      writeText:async(t)=>{window.__testCopied=t}}})""")
    page.set_default_timeout(5000)
    page.goto(url)
    page.locator('#code').wait_for()
    page.screenshot(path=str(ROOT/'build'/'pairing.png'))
    code = json.loads(request('POST', 'invite'))['code']
    page.fill('#code', code)
    page.click('#connect')
    page.locator('#draft').wait_for()
    page.reload()
    page.locator('#draft').wait_for()
    page.get_by_text('已配对',exact=True).wait_for()
    page.screenshot(path=str(ROOT/'build'/'phone.png'))
    page.click('#paste')
    page.click('#send')
    page.get_by_text('已发送', exact=False).wait_for()
    assert request('GET','clip') == b'Isolated test'
    page.click('#receive')
    page.get_by_text("已复制到本机", exact=False).wait_for()
    assert page.evaluate("window.__testCopied === 'Isolated test'")
    page.set_input_files('#picker',str(ROOT/'client'/'apple-touch-icon.png'))
    page.locator('#preview').wait_for()
    page.click('#send')
    page.get_by_text('已发送', exact=False).wait_for()
    assert request('GET','clip').startswith(b'\x89PNG')
    page.click('#receive')
    page.locator('#incomingImage').wait_for()
    page.click('#settings')
    page.click('#unpair')
    page.locator('#code').wait_for()
    assert len(server.devices) == 1 and not errors
    # Pair again. After the host revokes access the next reload must not claim to be paired.
    code = json.loads(request('POST','invite'))['code']
    page.fill('#code',code)
    page.click('#connect')
    page.locator('#draft').wait_for()
    request('DELETE', 'peers')
    page.reload()
    page.locator('#code').wait_for()
    page.get_by_text('配对已失效',exact=False).wait_for()
    assert len(server.devices) == 1 and not errors
    print('PASS 390px mobile web, reload, text, PNG, fallback, unpair, revocation on reload')
    browser.close()
server.shutdown()
