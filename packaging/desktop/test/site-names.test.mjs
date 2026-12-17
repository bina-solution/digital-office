// node --test packaging/desktop/test/site-names.test.mjs (or `npm test` there) — the download pages ask GitHub's
// «latest» for exactly the installers this build makes. DGO-2520 made one DMG per processor (2026-11-25) and the pages
// kept asking for dgo-desktop-mac-universal.dmg: from v0.3.12 their Mac button answered 404 and, their refresh being
// all or nothing, every digest on them stayed v0.3.7's while the buttons served v0.3.12 (found 2026-12-05).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const conf = readFileSync(new URL('../electron-builder.yml', import.meta.url), 'utf8');
const PAGES = ['download.html', 'en/download.html'];
const page = (p) => readFileSync(new URL(`../../../digital-office/website/site/${p}`, import.meta.url), 'utf8');

// electron-builder's ${arch} as each target spells it: a .deb says amd64, an .rpm and an AppImage x86_64.
const SPELL = { deb: { x64: 'amd64' }, rpm: { x64: 'x86_64' }, AppImage: { x64: 'x86_64' } };
const EXT = { nsis: 'exe', dmg: 'dmg', deb: 'deb', rpm: 'rpm', AppImage: 'AppImage' };
const list = (s) => s.split(',').map((x) => x.trim()).filter(Boolean);
const block = (key) => (new RegExp(`^${key}:\\n((?:[ #].*\\n|\\n)*)`, 'm').exec(conf) || [null, ''])[1];

function made() {
  assert.match(conf, /^artifactName: dgo-desktop-\$\{os\}-\$\{arch\}\.\$\{ext\}$/m, 'the names below assume this artifactName');
  const names = new Set();
  for (const os of ['mac', 'win']) {
    for (const [, target, archs] of block(os).matchAll(/- target: (\w+)\n\s+arch: \[([^\]]*)\]/g)) {
      for (const arch of list(archs)) names.add(`dgo-desktop-${os}-${arch}.${EXT[target]}`);
    }
  }
  // Linux's targets name no arch: they are built for the runner's own, x64 (desktop-app.yml, ubuntu-24.04)
  const linux = /^\s+target: \[([^\]]*)\]/m.exec(block('linux'));
  for (const target of list(linux ? linux[1] : '')) names.add(`dgo-desktop-linux-${SPELL[target]?.x64 ?? 'x64'}.${EXT[target]}`);
  return names;
}

// every installer name a page holds, wherever: its links to «latest», its size and digest slots, the script's list,
// the install and verify steps
function asked(html) {
  return new Set([...html.matchAll(/dgo-desktop-(?:win|mac|linux)-\w+\.(?:exe|dmg|deb|rpm|AppImage)\b/g)].map((m) => m[0]));
}

test('the build makes one installer per system and processor it says (six today)', () => {
  assert.deepEqual([...made()].sort(), [
    'dgo-desktop-linux-amd64.deb', 'dgo-desktop-linux-x86_64.AppImage', 'dgo-desktop-linux-x86_64.rpm',
    'dgo-desktop-mac-arm64.dmg', 'dgo-desktop-mac-x64.dmg', 'dgo-desktop-win-x64.exe',
  ]);
});

for (const p of PAGES) {
  test(`${p} asks for exactly the installers the build makes`, () => {
    const want = [...made()].sort();
    const got = [...asked(page(p))].sort();
    assert.deepEqual(got.filter((n) => !want.includes(n)), [], `${p} names an installer no build makes: its button answers 404`);
    assert.deepEqual(want.filter((n) => !got.includes(n)), [], `${p} offers no button for an installer the build makes`);
  });
}
