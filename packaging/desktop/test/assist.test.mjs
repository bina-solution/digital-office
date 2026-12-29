// Azaria at a press on a computer (src/assist.js, DGO-4438): the window's life, with a stand-in for Electron's window.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { EventEmitter } from 'node:events';
const need = createRequire(import.meta.url), { createAssist, placeOn, keyFor } = need('../src/assist.js'), { isBar, mayGrant, scopeOf } = need('../src/offices.js');

const O = 'https://console.example.com';
function rig(origin = O) {
  const made = [], full = [], r = { made, full, origin, answers: true };
  class Win extends EventEmitter {
    constructor(at) { super(); this.at = at; this.v = false; this.f = false; this.dead = false; this.ran = [];
      const wc = this.webContents = new EventEmitter(); wc.loadURL = async (u) => { this.url = u; }; wc.executeJavaScript = async (js) => { this.ran.push(js); return r.answers; }; }
    isDestroyed() { return this.dead; } destroy() { this.dead = true; this.emit('closed'); } isVisible() { return this.v; } isFocused() { return this.f; }
    show() { this.v = true; } focus() { this.f = true; } hide() { this.v = false; this.f = false; } setBounds(b) { this.at = b; }
  }
  r.a = createAssist({ make: (at) => { const w = new Win(at); made.push(w); return w; }, office: () => r.origin, area: () => ({ x: 0, y: 0, width: 1366, height: 728 }), full: (p) => full.push(p) });
  return r;
}

test('the bar stands at the foot of the screen, and inside a small one', () => {
  assert.deepEqual(placeOn({ x: 1366, y: 0, width: 1920, height: 1040 }), { x: 2006, y: 408, width: 640, height: 620 });
  const s = placeOn({ x: 0, y: 24, width: 500, height: 400 }); assert.deepEqual([s.width, s.height, s.x], [500, 400, 0]);
});
test('a key of its own on each system', () => { assert.equal(keyFor('darwin'), 'Alt+Space'); assert.equal(keyFor('win32'), 'Control+Shift+Space'); });
test('only the bar\'s page is the bar', () => {
  assert.equal(isBar(`${O}/?assist=1`, O), true);
  for (const u of [`${O}/`, `${O}/login?assist=1`, 'https://evil.example/?assist=1', 'x']) assert.equal(isBar(u, O), false, u);
});
test('the microphone is the bar\'s, and still nobody else\'s in the console', () => {
  const s = scopeOf(O), may = (from, top) => mayGrant('media', from, s, top);
  assert.equal(may(`${O}/`, `${O}/?assist=1`), true);
  assert.equal(may(`${O}/`, `${O}/#/m/bina`), false);
  assert.equal(may('https://drive.example.com/', `${O}/?assist=1`), false);
  assert.equal(may(`${O}/`, ''), false);
});
test('pressed: it is made unseen, and shown when its page is ready', () => {
  const r = rig(); r.a.press(); const [w] = r.made;
  assert.deepEqual([w.url, w.v], [`${O}/?assist=1`, false]);
  r.a.said({}, 'ready'); assert.equal(w.v, false, 'another page says nothing here');
  r.a.said(w.webContents, 'ready'); assert.equal(w.v, true);
});
test('pressed again: the same window listens again; pressed while open: put away', async () => {
  const r = rig(); r.a.press(); const [w] = r.made; r.a.said(w.webContents, 'ready');
  r.a.press(); assert.equal(w.v, false); assert.match(w.ran.at(-1), /BinaBubble\.close/);
  r.a.said(w.webContents, 'close'); await r.a.press();
  assert.deepEqual([r.made.length, w.v], [1, true]); assert.match(w.ran.at(-1), /BinaAssist\.press/);
});
test('he turned to another window: it goes, once', () => {
  const r = rig(); r.a.press(); const [w] = r.made; r.a.said(w.webContents, 'ready'); w.emit('blur'); w.emit('blur');
  assert.equal(w.v, false); assert.equal(w.ran.length, 1);
});
test('signed out, or no answer: his window in full, and no empty bar', () => {
  for (const [ev, args] of [['did-navigate', [{}, `${O}/login`, 200]], ['did-navigate', [{}, `${O}/?assist=1`, 502]], ['did-fail-load', [{}, -105, '', '', true]]]) {
    const r = rig(); r.a.press(); r.made[0].webContents.emit(ev, ...args); assert.deepEqual([r.made[0].dead, r.full], [true, ['']], ev);
  }
  const r = rig(null); r.a.press(); assert.deepEqual([r.made.length, r.full], [0, ['']]);
});
test('a page that no longer knows the press is let go', async () => {
  const r = rig(); r.a.press(); const [w] = r.made; r.a.said(w.webContents, 'ready'); r.a.said(w.webContents, 'close'); r.answers = false;
  await r.a.press(); assert.deepEqual([w.dead, r.full], [true, ['']]);
});
test('«in full» opens his conversation in the app, and no address but a screen of the office', () => {
  const r = rig(); r.a.press(); const [w] = r.made; r.a.said(w.webContents, 'ready');
  r.a.said(w.webContents, 'full', '#/m/bina?s=session-1'); r.a.said(w.webContents, 'full', 'https://evil.example/');
  assert.deepEqual(r.full, ['#/m/bina?s=session-1', '']);
});
test('another office on screen: its own bar', () => {
  const r = rig(); r.a.press(); r.origin = 'https://console.other.example'; r.a.press();
  assert.deepEqual([r.made.length, r.made[0].dead, r.a.of()], [2, true, 'https://console.other.example']);
});
