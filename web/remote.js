// The phone: pairing by the QR ticket, the live screen (View only by default, Take control on request), the screen as
// a touchpad, keys, text, media and quick actions. In View only nothing is sent to the PC but the frame and stats asks.
import { classifyTap, createSender } from './pad.js';

const $ = id => document.getElementById(id);
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const buzz = () => navigator.vibrate?.(10);
const UNPAIRED = 'Scan the QR code on the PC to pair this phone.';
let state = null, monitor = 0, control = false, live = false, toastTimer, poller;

function toast(text) {
  const t = $('toast');
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3000);
}

async function post(path, body = {}) {
  let r;
  try {
    r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error('No contact with the PC'), { status: 0 });
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || `Error ${r.status}`), { status: r.status });
  return data;
}

// Everything that acts on the PC goes through here, and only in Take control.
async function send(path, body) {
  if (!control) return null;
  try {
    return await post(path, body);
  } catch (e) {
    if (e.status === 403) showPair(UNPAIRED);
    else toast(e.message);
    return null;
  }
}
const key = k => { buzz(); send('/api/key', { key: k }); };

// --- pairing ---
function showPair(msg) {
  live = false;
  clearInterval(poller);
  $('app').hidden = true;
  $('pair').hidden = false;
  $('pair-msg').textContent = msg;
}

async function start() {
  const ticket = new URLSearchParams(location.hash.slice(1)).get('t');
  let err = '';
  if (ticket) { // the QR code carries a single-use ticket: out of the address bar and history first
    history.replaceState(null, '', location.pathname);
    try { await post('/api/pair', { ticket }); } catch (e) { err = e.message; }
  }
  if (!await refresh()) return showPair(err || UNPAIRED);
  $('pair').hidden = true;
  $('app').hidden = false;
  live = true;
  frames();
  poller = setInterval(refresh, 3000);
}

// --- state: stats, monitors, quick actions ---
function setStatus(up) {
  $('status').className = `status ${up ? 'ok' : 'bad'}`;
  $('status').textContent = up ? 'Live' : 'Reconnecting …';
}

async function refresh() {
  let r;
  try {
    r = await fetch('/api/state', { cache: 'no-store' });
  } catch {
    setStatus(false);
    return true; // the tunnel blinked: keep trying
  }
  if (r.status === 403) {
    if (live) showPair(UNPAIRED);
    return false;
  }
  if (!r.ok) { setStatus(false); return true; }
  state = await r.json();
  setStatus(true);
  render();
  return true;
}

function render() {
  $('cpu').textContent = `CPU ${state.stats.cpu}%`;
  $('ram').textContent = `RAM ${state.stats.ram}%`;
  if (monitor >= state.monitors.length) monitor = 0;
  const mons = state.monitors.length > 1 ? state.monitors.map((m, i) => `<button data-mon="${i}" class="${i === monitor ? 'on' : ''}">`
    + `${i + 1}${m.primary ? ' ★' : ''} · ${m.w}×${m.h}</button>`).join('') : '';
  $('monitors').hidden = !mons;
  if ($('monitors').dataset.html !== mons) { $('monitors').innerHTML = mons; $('monitors').dataset.html = mons; }
  const acts = state.actions.length
    ? state.actions.map(a => `<button class="pill" data-action="${esc(a.id)}">${a.kind === 'open' ? '↗ ' : '● '}${esc(a.label)}</button>`).join('')
    : '<p class="empty">No quick actions yet: add them to actions.json on the PC.</p>';
  if ($('actions').dataset.html !== acts) { $('actions').innerHTML = acts; $('actions').dataset.html = acts; }
}

// --- the live screen: one frame at a time, so a slow connection never piles up requests ---
let shown = null;
async function frames() {
  const img = $('screen'), box = $('screen-box');
  while (live) {
    if (document.hidden) { await sleep(500); continue; } // no frames while the phone is in a pocket
    const w = Math.min(1920, Math.max(320, Math.round(((img.clientWidth || 360) * devicePixelRatio) / 64) * 64));
    try {
      const r = await fetch(`/api/frame?m=${monitor}&w=${w}`, { cache: 'no-store' });
      if (r.status === 403) return showPair(UNPAIRED);
      if (!r.ok) throw new Error(r.status);
      const url = URL.createObjectURL(await r.blob());
      await new Promise(done => { img.onload = img.onerror = done; img.src = url; });
      if (shown) URL.revokeObjectURL(shown);
      shown = url;
      box.classList.remove('stale');
    } catch {
      box.classList.add('stale');
      await sleep(1000);
    }
    await sleep(60);
  }
}

// --- view only / take control ---
function setControl(on) {
  control = on;
  document.body.classList.toggle('control', on);
  $('controls').disabled = !on;
  $('full-mode').textContent = on ? '✋ Control' : '👁 View only';
  document.querySelectorAll('[data-mode]').forEach(b => {
    const mine = (b.dataset.mode === 'control') === on;
    b.classList.toggle('on', mine);
    b.setAttribute('aria-checked', String(mine));
  });
}

document.addEventListener('click', e => {
  const mode = e.target.closest('[data-mode]')?.dataset.mode;
  if (mode) { buzz(); return setControl(mode === 'control'); }
  const mon = e.target.closest('[data-mon]')?.dataset.mon;
  if (mon !== undefined) { monitor = Number(mon); return render(); }
  const k = e.target.closest('[data-key]')?.dataset.key;
  if (k) return key(k);
  const act = e.target.closest('[data-action]')?.dataset.action;
  if (act) {
    buzz();
    send('/api/action', { id: act }).then(r => { if (r) toast(r.message); });
  }
});

// --- full screen: the PC's screen fills the phone; the mode toggle and ✕ float on top ---
function setFull(on) {
  document.body.classList.toggle('full', on);
  $('full').textContent = on ? '✕' : '⛶';
  $('full').setAttribute('aria-label', on ? 'Leave full screen' : 'Full screen');
  const page = document.documentElement;
  if (on && page.requestFullscreen) { // hides the browser's bars and turns sideways where the phone allows it (not iPhone)
    page.requestFullscreen().then(() => screen.orientation?.lock?.('landscape')).catch(() => {});
  } else if (!on && document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
}
$('full').addEventListener('click', () => { buzz(); setFull(!document.body.classList.contains('full')); });
$('full-mode').addEventListener('click', () => { buzz(); setControl(!control); });
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) setFull(false); }); // back gesture

// --- the screen as a touchpad (Take control only) ---
const speed = () => { // drag across the picture ≈ across the monitor
  const m = state?.monitors[monitor], w = $('screen').clientWidth;
  return m && w ? Math.min(4, Math.max(1, m.w / w)) : 2;
};
const sender = createSender((dx, dy) => send('/api/mouse', { dx, dy }));
const pad = $('screen-box');
const pts = new Map();
let gesture = null;

pad.addEventListener('pointerdown', e => {
  if (!control || e.target.closest('.screen-tools')) return; // the buttons on the screen are not the touchpad
  pad.setPointerCapture(e.pointerId);
  pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (!gesture) gesture = { t: performance.now(), moved: 0, max: 0, scroll: 0 };
  gesture.max = Math.max(gesture.max, pts.size);
});
pad.addEventListener('pointermove', e => {
  const p = pts.get(e.pointerId);
  if (!control || !p || !gesture) return;
  const dx = e.clientX - p.x, dy = e.clientY - p.y;
  pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  gesture.moved += Math.hypot(dx, dy);
  if (pts.size === 1) return sender.move(dx * speed(), dy * speed());
  gesture.scroll += dy / pts.size; // two fingers: every 30 px is one wheel notch
  if (Math.abs(gesture.scroll) >= 30) {
    send('/api/mouse', { scroll: gesture.scroll > 0 ? 1 : -1 });
    gesture.scroll = 0;
  }
});
const lift = e => {
  pts.delete(e.pointerId);
  if (pts.size || !gesture) return;
  const tap = classifyTap({ ms: performance.now() - gesture.t, moved: gesture.moved, pointers: gesture.max });
  gesture = null;
  if (tap && control) { buzz(); send('/api/mouse', { click: tap === 'right' ? 'right' : 'left' }); }
};
pad.addEventListener('pointerup', lift);
pad.addEventListener('pointercancel', e => { pts.delete(e.pointerId); if (!pts.size) gesture = null; });

// --- keyboard: words go to the PC as text; the field empties after each send ---
const kbd = $('kbd');
const flush = () => {
  const text = kbd.value;
  kbd.value = '';
  if (text) send('/api/text', { text });
};
kbd.addEventListener('input', e => { if (!e.isComposing) flush(); }); // Android keyboards finish a word first
kbd.addEventListener('compositionend', flush);
kbd.addEventListener('beforeinput', e => {
  if (e.inputType === 'deleteContentBackward' && !kbd.value) { e.preventDefault(); key('backspace'); }
});
kbd.addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); flush(); key('enter'); }
});

// --- the PC's sound on this phone (🔊): one long answer of small 16-bit pieces, played through Web Audio about
// 150 ms behind the PC. Works in View only too: listening sends nothing to the PC.
let sound = null; // { stop: AbortController, ctx: AudioContext, at: when the next piece plays }
function stopSound() {
  if (!sound) return;
  const s = sound;
  sound = null;
  s.stop.abort();
  s.ctx.close().catch(() => {});
  $('sound-btn').setAttribute('aria-pressed', 'false');
}
function playPiece(s, rate, pcm) {
  const now = s.ctx.currentTime;
  if (s.at > now + 0.6) return; // too far behind the PC: skip ahead by dropping this piece
  if (s.at < now + 0.03) s.at = now + 0.15; // (re)start a little ahead, so the next piece arrives in time
  const buf = s.ctx.createBuffer(1, pcm.length, rate), ch = buf.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
  const src = s.ctx.createBufferSource();
  src.buffer = buf;
  src.connect(s.ctx.destination);
  src.start(s.at);
  s.at += buf.duration;
}
$('sound-btn').addEventListener('click', async () => {
  buzz();
  if (sound) return stopSound();
  const s = sound = { stop: new AbortController(), ctx: new AudioContext(), at: 0 }; // made in the tap: phones need one
  $('sound-btn').setAttribute('aria-pressed', 'true');
  try {
    const r = await fetch('/api/audio', { cache: 'no-store', signal: s.stop.signal });
    if (r.status === 403) { stopSound(); return showPair(UNPAIRED); }
    if (!r.ok || !r.body) throw new Error(r.status);
    const reader = r.body.getReader();
    let buf = new Uint8Array(0);
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      const joined = new Uint8Array(buf.length + value.length);
      joined.set(buf);
      joined.set(value, buf.length);
      buf = joined;
      while (buf.length >= 8) {
        const v = new DataView(buf.buffer, buf.byteOffset), n = v.getUint32(0, true), rate = v.getUint32(4, true);
        if (buf.length < 8 + n) break;
        if (n && sound === s) playPiece(s, rate, new Int16Array(buf.slice(8, 8 + n).buffer));
        buf = buf.slice(8 + n);
      }
    }
  } catch { /* stopped here, or the connection dropped */ }
  if (sound === s) { stopSound(); toast('PC sound stopped'); }
});
window.addEventListener('pagehide', stopSound);

setControl(false);
start();
