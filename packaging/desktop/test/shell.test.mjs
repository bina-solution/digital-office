// node --test packaging/desktop/test/*.test.mjs (or `npm test` there) — the app's own screens are served as
// app://shell/<file> by the main process, never from file:// (DGO-3532). As file:// pages they were blank in every
// packaged build from 2026-11-25 to 0.3.12: with the grantFileProtocolExtraPrivileges fuse off, Chromium's own file
// loader cannot read inside app.asar (the owner's Windows report, msg 5220). main.js's own shellFile is run here.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const main = readFileSync(new URL('../src/main.js', import.meta.url), 'utf8');
const UI = '/app.asar/src/ui';
const { shellFile, SHELL } = (() => {
  const types = main.match(/^const SHELL_TYPES = .*;$/m);
  const shell = main.match(/^const SHELL = .*;$/m);
  const fn = main.match(/^function shellFile\(url\) \{[\s\S]*?^\}$/m);
  assert.ok(types && shell && fn, 'main.js keeps SHELL, SHELL_TYPES and shellFile');
  return vm.runInNewContext(`${shell[0]}\n${types[0]}\n${fn[0]}\n({ shellFile, SHELL })`, { URL, path, UI });
})();

test('every file of the screens is served by its bare name, from src/ui', () => {
  const files = readdirSync(new URL('../src/ui/', import.meta.url));
  assert.ok(files.includes('welcome.html'));
  for (const f of files) assert.equal(shellFile(SHELL + f), path.join(UI, f), f);
});

test('…and every file a screen asks for is one of them', () => {
  for (const page of readdirSync(new URL('../src/ui/', import.meta.url)).filter((f) => f.endsWith('.html'))) {
    const html = readFileSync(new URL(`../src/ui/${page}`, import.meta.url), 'utf8');
    for (const [, ref] of html.matchAll(/(?:src|href)="([^"]+)"/g)) {
      assert.ok(shellFile(new URL(ref, SHELL + page).href), `${page} asks for ${ref}`);
    }
  }
});

test('nothing else: no folder, no way out, no other host or scheme, no other type', () => {
  // dot segments are the URL's own: «app://shell/../main.js» IS app://shell/main.js — inside src/ui, where none is
  assert.equal(shellFile('app://shell/../main.js'), path.join(UI, 'main.js'));
  for (const url of ['app://shell/%2E%2E%2Fmain.js', 'app://shell/..%2Fmain.js', 'app://shell/a/b.js',
    'app://shell/.env', 'app://shell/', 'app://shell/welcome.html.bak', 'app://shell/main', 'app://shell/%E0%A4%A.js',
    'app://other/welcome.html', 'file:///app.asar/src/ui/welcome.html', 'https://shell/welcome.html', 'not a url']) {
    assert.equal(shellFile(url), null, url);
  }
});

// ── NEVER A BLANK WINDOW (DGO-3690) ───────────────────────────────────────────────────────────────────────────────────
test('the screens are read once, as the app starts, and served from memory: no disk and no file thread per request', () => {
  const held = main.match(/^const shellFiles = new Map\(\);$/m);
  const fn = main.match(/^function readShell\(\) \{[\s\S]*?^\}$/m);
  const types = main.match(/^const SHELL_TYPES = .*;$/m);
  assert.ok(held && fn && types, 'main.js keeps shellFiles and readShell');
  // a path, not a URL's pathname: «/D:/a/…» read as D:\D:\a\… on Windows, and «Portable%20DGO» on the Dell — the
  // Windows installer of v0.4.3 was never built over it (DGO-3896)
  const dir = fileURLToPath(new URL('../src/ui/', import.meta.url));
  const fs = { readdirSync, readFileSync };
  const files = vm.runInNewContext(`${types[0]}\n${held[0]}\n${fn[0]}\nreadShell(); shellFiles`, { fs, path, UI: dir });
  for (const f of readdirSync(dir)) assert.ok(files.get(path.join(dir, f)).length > 0, f);
  const handler = main.match(/shellSes\.protocol\.handle\('app', [\s\S]*?\n {2}\}\);/);
  assert.ok(handler, 'the handler is there');
  assert.match(handler[0], /shellFiles\.get\(file\)/);
  assert.doesNotMatch(handler[0], /readFile|await /);
  assert.match(main, /^ {2}try \{ readShell\(\); \}/m);                // …read before any screen is made
});

test("an office's view is on screen only once a page of it has come: until then the app's own screen says «opening»", () => {
  const fn = main.match(/^function welcomeMode\(\) \{[\s\S]*?^\}$/m);
  assert.ok(fn, 'main.js keeps welcomeMode');
  const HERE = 'http://console.localhost', AWAY = 'https://console.example.org';
  const mode = (over = {}) => {
    const ctx = { state: { offices: [{ origin: HERE }, { origin: AWAY }], current: HERE, adding: false },
      live: { asked: false, running: false }, down: new Set(), came: new Set(), isHere: (o) => o === HERE };
    for (const k of ['state', 'live']) Object.assign(ctx[k], over[k] || {});
    for (const o of over.downs || []) ctx.down.add(o);
    for (const o of over.cames || []) ctx.came.add(o);
    return vm.runInNewContext(`${fn[0]}\nwelcomeMode()`, ctx);
  };
  assert.equal(mode(), 'opening');                                               // nobody has answered yet: never a white view
  assert.equal(mode({ cames: [HERE] }), '');                                      // its page came: the office itself
  assert.equal(mode({ live: { asked: true, running: false } }), 'local');         // asked, and off: «installed and off»
  assert.equal(mode({ live: { asked: true, running: false }, cames: [HERE] }), 'local');
  assert.equal(mode({ live: { asked: true, running: true } }), 'opening');        // it runs; its page is on its way
  assert.equal(mode({ live: { asked: true, running: true }, downs: [HERE] }), 'down');
  assert.equal(mode({ state: { current: AWAY } }), 'opening');                    // any office, not only this computer's
  assert.equal(mode({ state: { current: AWAY }, downs: [AWAY] }), 'down');
  assert.equal(mode({ state: { current: AWAY }, cames: [AWAY] }), '');
  assert.equal(mode({ state: { adding: true } }), 'add');
  assert.equal(mode({ state: { offices: [] } }), 'first');
});

test('«opening» always has a limit behind it: a first page that has not come in OPEN_MS is an office that does not answer', () => {
  const src = ['openBegan', 'pageCame'].map((name) => {
    const fn = main.match(new RegExp(`^function ${name}\\(origin\\) \\{[\\s\\S]*?^\\}$`, 'm'));
    assert.ok(fn, name);
    return fn[0];
  }).join('\n');
  const HERE = 'http://console.localhost';
  const timers = new Map();                                      // a clock the test turns by hand
  let n = 0;
  const ctx = { came: new Set(), down: new Set(), openTimers: new Map(), OPEN_MS: 20000, stale: false, drawn: 0,
    local: { ORIGIN: HERE }, layout() { ctx.drawn += 1; }, broadcast() {},
    setTimeout: (fn, ms) => { n += 1; timers.set(n, { fn, ms }); return n; }, clearTimeout: (id) => timers.delete(id) };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  const due = () => { const all = [...timers]; timers.clear(); for (const [, tm] of all) tm.fn(); };
  // the first load: one timer of OPEN_MS, and it says «does not answer» when no page came
  vm.runInContext(`openBegan('${HERE}'); openBegan('${HERE}')`, ctx);
  assert.deepEqual([...timers.values()].map((tm) => tm.ms), [20000]);
  due();
  assert.equal(ctx.down.has(HERE), true);
  assert.equal(vm.runInContext('stale', ctx), true);             // this computer's office is loaded again when it answers
  // …and loaded again (askLocal, when the office answers) it is awaited again: never «opening» with no timer behind it
  ctx.down.delete(HERE);
  vm.runInContext(`openBegan('${HERE}')`, ctx);
  assert.equal(timers.size, 1, 'the second load is limited too');
  due();
  assert.equal(ctx.down.has(HERE), true);
  // a page that came ends the wait: no timer left, and a later load of that office is not awaited
  ctx.down.delete(HERE);
  vm.runInContext(`openBegan('${HERE}'); pageCame('${HERE}')`, ctx);
  assert.equal(timers.size, 0);
  assert.equal(ctx.came.has(HERE), true);
  vm.runInContext(`openBegan('${HERE}')`, ctx);
  assert.equal(timers.size, 0);
  // every load of an office's view is followed by openBegan — the view's first, and this computer's again in askLocal
  assert.equal((main.match(/openBegan\(origin\);/g) || []).length, 1);
  assert.match(main, /again\.webContents\.loadURL\(`\$\{local\.ORIGIN\}\/`\); openBegan\(local\.ORIGIN\);/);
  // an HTTP error with no page (-379) is an answer too: it counts as a page that came, as did-navigate counts the others
  assert.match(main, /if \(code === -379\) \{ if \(!\(here && !live\.running\)\) pageCame\(origin\); return; \}/);
  assert.equal((main.match(/pageCame\(origin\)/g) || []).length, 3);       // its definition, did-navigate, did-fail-load
});

test('the folder the office\'s record names is never asked on the main thread: no installedAt() of it as a menu is built', () => {
  for (const name of ['refreshTray', 'buildMenu']) {
    const fn = main.match(new RegExp(`^function ${name}\\(\\) \\{[\\s\\S]*?^\\}$`, 'm'));
    assert.ok(fn, name);
    assert.doesNotMatch(fn[0], /installedAt\(officeFolder\(\)\)|existsSync|statSync/, name);
  }
  assert.doesNotMatch(main, /installedAt\(officeFolder\(\)\)/);
  assert.doesNotMatch(main, /installedAt\(dir\)/);                    // openOfficeFolder asked it so
  assert.match(main, /local\.installedAtSoon\(dir, \{ onLate \}\)/);    // …and a folder that answers late is still heard
  // «Install» asks the record's folder off the thread too, and only «not there» makes it no office (a late one is one)
  const install = main.match(/^async function installLocal\(\) \{[\s\S]*?^\}$/m);
  assert.ok(install, 'installLocal');
  assert.doesNotMatch(install[0], /existsSync|statSync|accessSync/);
  assert.match(install[0], /\(await local\.thereSoon\(d\)\) !== false/);
});

test('the screens are loaded from app://shell/ — and the fuse stays off (the fix is the protocol, not more for file://)', () => {
  assert.doesNotMatch(main, /\.loadFile\(/);
  assert.match(main, /protocol\.registerSchemesAsPrivileged\(\[\{ scheme: 'app'/);
  assert.match(main, /shellSes\.protocol\.handle\('app'/);
  const conf = readFileSync(new URL('../electron-builder.yml', import.meta.url), 'utf8');
  assert.match(conf, /^ {2}grantFileProtocolExtraPrivileges: false$/m);
});
