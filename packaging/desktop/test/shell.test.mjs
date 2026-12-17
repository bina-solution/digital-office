// node --test packaging/desktop/test/*.test.mjs (or `npm test` there) — the app's own screens are served as
// app://shell/<file> by the main process, never from file:// (DGO-3532). As file:// pages they were blank in every
// packaged build from 2026-11-25 to 0.3.12: with the grantFileProtocolExtraPrivileges fuse off, Chromium's own file
// loader cannot read inside app.asar (the owner's Windows report, msg 5220). main.js's own shellFile is run here.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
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

test('the screens are loaded from app://shell/ — and the fuse stays off (the fix is the protocol, not more for file://)', () => {
  assert.doesNotMatch(main, /\.loadFile\(/);
  assert.match(main, /protocol\.registerSchemesAsPrivileged\(\[\{ scheme: 'app'/);
  assert.match(main, /shellSes\.protocol\.handle\('app'/);
  const conf = readFileSync(new URL('../electron-builder.yml', import.meta.url), 'utf8');
  assert.match(conf, /^ {2}grantFileProtocolExtraPrivileges: false$/m);
});
