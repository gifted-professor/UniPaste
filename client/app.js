'use strict';

const $ = (id) => document.getElementById(id);
const key = 'unipaste.device.v1';
const MiB = 1024 * 1024;
const textMime = 'text/plain';
const pngMime = 'image/png';
const controls = document.querySelectorAll('button, input, #draft');
const draft = $('draft');
let token = '';
let outgoing = null;
let incoming = null;
let timer, expiry, operation;
let epoch = 0;
let checked = false;
let validation = 0;
async function validateSession() {
  const sequence = ++validation;
  const saved = token;
  if (!saved || !navigator.onLine || operation) return;
  const controller = new AbortController();
  const limit = setTimeout(() => controller.abort(), 6500);
  try {
    // Check authorization only. Never fetch clipboard content on page load.
    const res = await fetch('/v1/head', {
      headers: { Authorization: 'Bearer ' + saved }, signal: controller.signal,
      mode: 'same-origin', credentials: 'omit', redirect: 'error', cache: 'no-store'
    });
    if (token !== saved || sequence !== validation || operation) return;
    if (res.status === 401) {
      forget();
      notice('配对已失效，请重新配对。', 'error');
      return;
    }
    checked = res.status === 204;
  } catch {
    if (sequence === validation && token === saved) checked = false;
  } finally {
    clearTimeout(limit);
    if (sequence === validation) networkState();
  }
}
class Notice extends Error {}

function notice(text = '', type = '') {
  clearTimeout(timer);
  $('message').textContent = text;
  $('message').hidden = !text;
  $('message').dataset.type = type;
  if (type === 'done') timer = setTimeout(() => notice(), 4500);
}
function setControls() {
  for (const el of controls) el.disabled = Boolean(operation);
  const empty = !outgoing && !draft.value.trim();
  $('send').disabled = empty || Boolean(operation);
  $('clear').hidden = empty;
  $('draft').hidden = Boolean(outgoing);
  $('preview').hidden = !outgoing;
}
function setImage(id, blob) {
  const img = $(id);
  const previous = img.getAttribute('src');
  img.removeAttribute('src');
  if (previous) URL.revokeObjectURL(previous);
  if (blob) img.src = URL.createObjectURL(blob);
}
function clearDraft() {
  outgoing = null;
  draft.value = '';
  $('picker').value = '';
  setImage('outgoingImage', null);
  setControls();
}
function clearReceived() {
  clearTimeout(expiry);
  incoming = null;
  $('incomingText').value = '';
  setImage('incomingImage', null);
  $('fallback').hidden = true;
}
function networkState() {
  const offline = !navigator.onLine;
  document.body.classList.toggle('offline', offline);
  $('state').textContent = offline ? '离线' : '未配对';
  $('status').textContent = offline ? '离线' : (checked ? '已配对' : '待验证');
}
function manage(open) {
  $('manage').hidden = !open;
  $('settings').setAttribute('aria-expanded', String(open));
  $('workspace').hidden = !token || open;
}
function render() {
  $('onboarding').hidden = Boolean(token);
  $('state').hidden = Boolean(token);
  $('settings').hidden = !token;
  manage(false);
  networkState();
  setControls();
}
function reset() {
  epoch++;
  validation++;
  checked = false;
  operation?.abort();
  operation = null;
  $('pair').reset();
  clearDraft();
  clearReceived();
  notice();
}
function forget() {
  try { localStorage.removeItem(key); } catch {}
  token = '';
  reset();
  render();
}
function restore() {
  try { token = localStorage.getItem(key) || ''; } catch {}
  render();
  validateSession();
}
async function run(label, task) {
  if (operation) return;
  const stamp = epoch;
  const controller = new AbortController();
  operation = controller;
  setControls();
  notice(label);
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    await task(() => {
      if (stamp !== epoch || controller.signal.aborted) throw new Notice('操作已取消');
    });
  } catch (err) {
    if (stamp === epoch) notice(controller.signal.aborted ? '连接超时，请重试' :
      err instanceof Notice ? err.message : '连接失败，请检查 Tailscale 和 中转 Mac 是否在线。', 'error');
  } finally {
    clearTimeout(timeout);
    if (operation === controller) {
      operation = null;
      setControls();
    }
  }
}
async function api(path, method = 'GET', body, type) {
  const pairing = path === 'pair';
  const headers = {};
  if (!pairing) headers.Authorization = 'Bearer ' + token;
  if (type) headers['Content-Type'] = type;
  const res = await fetch('/v1/' + path, {
    method, headers, body, signal: operation.signal, mode: 'same-origin',
    cache: 'no-store', credentials: 'omit', redirect: 'error', referrerPolicy: 'same-origin'
  });
  if (res.ok) { checked = true; networkState(); return res; }
  if (res.status === 401 && !pairing) {
    forget();
    notice('配对已失效，请重新配对。', 'error');
    throw new Notice('配对已失效');
  }
  if (res.status === 429) throw new Notice('尝试次数过多，请稍后再试。');
  if (res.status === 413) throw new Notice('内容过大，文字限 1 MB，图片限 8 MB。');
  if (pairing && res.status === 409) throw new Notice('配对数量已达上限，请先取消旧设备的配对。');
  if (pairing && res.status < 500) throw new Notice('配对码有误或已失效，请在 Mac 上重新获取。');
  if (res.status === 422) throw new Notice('内容可能含敏感信息，已拒绝发送。');
  if (res.status === 415) throw new Notice('仅支持纯文字和图片。');
  throw new Notice('服务暂时不可用，请稍后重试。');
}

$('code').addEventListener('input', () => {
  $('code').value = $('code').value.replace(/[^0-9]/g, '').slice(0, 8);
});
$('pair').addEventListener('submit', (event) => {
  event.preventDefault();
  const code = $('code').value;
  const name = $('name').value.trim() || '浏览器';
  if (!/^\d{8}$/.test(code)) return notice('请输入 8 位配对码。', 'error');
  run('正在配对…', async (check) => {
    $('code').value = '';
    const res = await api('pair', 'POST', JSON.stringify({ code, name }), 'application/json');
    const data = await res.json();
    check();
    if (!data || typeof data.token !== 'string' || !data.token) throw new Notice('配对响应无效。');
    token = data.token;
    $('pair').reset();
    render();
    try {
      localStorage.setItem(key, token);
      notice('配对成功', 'done');
    } catch {
      notice('配对成功。此浏览器不允许保存配对，刷新后需要重新连接。');
    }
  });
});
$('settings').onclick = () => { manage($('manage').hidden); notice(); };
$('back').onclick = () => manage(false);
$('unpair').onclick = () => run('正在取消配对…', async (check) => {
  await api('device', 'DELETE');
  check();
  forget();
  notice('已取消配对', 'done');
});

// Decode and re-encode photos so EXIF metadata is not sent. Fit large camera images to PNG.
async function prepareImage(file) {
  if (!/^image\/(png|jpe?g|webp|gif|heic|heif|avif|bmp)$/i.test(file.type)) {
    throw new Notice('不支持这种图片，请尝试照片或截图。');
  }
  if (file.size > 32 * MiB) throw new Notice('原图超过 32 MB，请选择较小的图片。');
  const img = new Image();
  const url = URL.createObjectURL(file);
  const canvas = document.createElement('canvas');
  try {
    img.src = url;
    await img.decode();
    const w = img.naturalWidth, h = img.naturalHeight;
    if (!w || !h || w * h > 52e6) throw new Notice('图片尺寸过大，请先裁剪。');
    let scale = Math.min(1, 4096 / Math.max(w, h), Math.sqrt(12e6 / (w * h)));
    for (let attempt = 0; attempt < 5; attempt++) {
      canvas.width = Math.max(1, Math.round(w * scale));
      canvas.height = Math.max(1, Math.round(h * scale));
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, pngMime));
      if (blob && blob.size <= 8 * MiB) {
        return { blob, label: (scale < 1 ? '已缩小 · ' : '') + canvas.width + ' × ' +
            canvas.height + ' · ' + Math.ceil(blob.size / 1024) + ' KB' };
      }
      scale *= 0.75;
    }
    throw new Notice('转换后仍超过 8 MB，请选择较小的图片。');
  } catch (err) {
    throw err instanceof Notice ? err : new Notice('无法读取图片，请换一张或使用截图。');
  } finally {
    URL.revokeObjectURL(url);
    canvas.width = canvas.height = 0;
  }
}
async function showImage(file, check) {
  const { blob, label } = await prepareImage(file);
  check();
  draft.value = '';
  outgoing = blob;
  setImage('outgoingImage', blob);
  $('size').textContent = label;
  notice();
}
$('choose').onclick = () => $('picker').click();
$('picker').onchange = (event) => {
  const file = event.target.files[0];
  event.target.value = '';
  if (file) run('正在准备图片…', check => showImage(file, check));
};
draft.addEventListener('paste', event => {
  const file = Array.from(event.clipboardData?.files || []).find(f => f.type.startsWith('image/'));
  if (!file) return;
  event.preventDefault();
  run('正在准备图片…', check => showImage(file, check));
});
draft.oninput = () => { notice(); setControls(); };
$('clear').onclick = () => { clearDraft(); notice(); };
$('paste').onclick = () => run('正在粘贴…', async (check) => {
  let value;
  try {
    if (navigator.clipboard?.read) {
      const items = await navigator.clipboard.read();
      const item = items.find(i => i.types.includes(pngMime) || i.types.includes(textMime));
      if (item?.types.includes(pngMime)) value = await item.getType(pngMime);
      else if (item) value = await (await item.getType(textMime)).text();
    } else {
      value = await navigator.clipboard.readText();
    }
  } catch {
    throw new Notice('请长按输入框选择「粘贴」，或点击「选图」。');
  }
  check();
  if (!value) throw new Notice('没有可粘贴的文字或图片。');
  if (typeof value !== 'string') return showImage(value, check);
  clearDraft();
  draft.value = value;
  notice();
});
$('send').onclick = () => run('正在发送…', async (check) => {
  const body = outgoing || new Blob([draft.value], { type: textMime });
  if (!body.size) throw new Notice('请先输入文字或选择图片。');
  if (!outgoing && body.size > MiB) throw new Notice('文字超过 1 MB，请分段发送。');
  await api('clip', 'POST', body, body.type);
  check();
  clearDraft();
  notice('已发送，2 分钟内可在其他设备接收。', 'done');
});
draft.onkeydown = event => {
  if (!event.isComposing && (event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault();
    $('send').click();
  }
};

async function readLatest() {
  const res = await api('clip');
  if (res.status === 204) throw new Notice('最近 2 分钟内没有可接收的内容。');
  const type = (res.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase();
  if (type !== pngMime && type !== textMime) throw new Notice('暂不支持接收此类型。');
  const blob = await res.blob();
  if (!blob.size || blob.size > (type === pngMime ? 8 : 1) * MiB) throw new Notice('收到的内容大小异常。');
  return blob.slice(0, blob.size, type);
}
function writeBlob(blob) {
  return navigator.clipboard.write([new ClipboardItem({ [blob.type]: blob })]);
}
function fallback(blob, text) {
  incoming = { blob, text };
  const image = blob.type === pngMime;
  $('incomingText').hidden = image;
  $('incomingImage').hidden = !image;
  $('copyHint').textContent = image ? '点「复制」或长按图片拷贝。' : '点「复制」或长按文字全选后拷贝。';
  if (image) setImage('incomingImage', blob);
  else $('incomingText').value = text;
  $('fallback').hidden = false;
  expiry = setTimeout(clearReceived, 120000);
  notice();
}
function copied() {
  clearReceived();
  notice('已复制到本机，可以粘贴了。', 'done');
}
$('receive').onclick = () => run('正在接收…', async (check) => {
  clearReceived();
  const latest = readLatest();
  // Safari requires write() during the tap. Supply a promise, never a placeholder.
  // The type must be declared up front. PNG gets its own explicit tap if needed.
  let write;
  if (navigator.clipboard?.write && window.ClipboardItem) {
    const text = latest.then(blob => {
      check();
      if (blob.type !== textMime) throw new Notice('图片');
      return blob;
    });
    text.catch(() => {});
    try {
      write = navigator.clipboard.write([new ClipboardItem({ [textMime]: text })])
        .then(() => true, () => false);
    } catch {}
  }
  const blob = await latest;
  const ok = await write;
  check();
  if (ok) return copied();
  const text = blob.type === textMime ? await blob.text() : '';
  check();
  try {
    if (blob.type === textMime) await navigator.clipboard.writeText(text);
    else await writeBlob(blob);
  } catch {
    check();
    return fallback(blob, text);
  }
  check();
  copied();
});
$('dismiss').onclick = () => { clearReceived(); notice(); };
$('copy').onclick = () => run('正在复制…', async (check) => {
  const { blob, text } = incoming;
  try {
    if (blob.type === textMime) await navigator.clipboard.writeText(text);
    else await writeBlob(blob);
  } catch {
    check();
    if (blob.type === textMime) $('incomingText').select();
    return notice(blob.type === textMime ? '请长按选中的文字拷贝。' : '请长按图片拷贝。', 'error');
  }
  check();
  copied();
});

window.addEventListener('online', () => { networkState(); validateSession(); });
window.addEventListener('offline', networkState);
window.addEventListener('storage', event => {
  if (event.key === key || event.key === null) { reset(); token = ''; restore(); }
});
window.addEventListener('pagehide', reset);
window.addEventListener('pageshow', restore);
document.addEventListener('visibilitychange', () => { if (!document.hidden) validateSession(); });
