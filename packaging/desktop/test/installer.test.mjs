// node --test packaging/desktop/test/*.test.mjs (or `npm test` there) — the Windows installer's pages (DGO-3530, the
// owner's msg 5207: it asks first, and «בסגנון של אפליקציות רשמיות»). What NSIS will build is read here from what
// electron-builder is given: electron-builder.yml's `nsis:`, build/installer.nsh and the two pictures. The pages
// themselves are drawn only on Windows; packaging/desktop/sim shows them, and the build is proved on the Dell.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const words = createRequire(import.meta.url)('../src/ui/i18n.js');
const conf = readFileSync(new URL('../electron-builder.yml', import.meta.url), 'utf8');
const nsis = conf.match(/^nsis:\n((?: .*\n|\n)*)/m)?.[1] ?? '';
const nsh = readFileSync(new URL('../build/installer.nsh', import.meta.url), 'utf8');
const tokens = readFileSync(new URL('../../../platform-base/bina-ui/theme-tokens.css', import.meta.url), 'utf8');
const code = nsh.replace(/^\s*;.*$/gm, '');      // what makensis reads: the lines, not the comments

// LangString <name> <LANGID> "<text>" → { name: { 1033: text, 1037: text } }
const strings = {};
for (const [, name, lang, text] of code.matchAll(/^LangString (\w+) (\d+) "(.*)"$/gm)) (strings[name] ??= {})[lang] = text;

test('the installer asks first: assisted, this user only, the pages of build/installer.nsh', () => {
  assert.match(nsis, /^ {2}oneClick: false$/m);
  assert.match(nsis, /^ {2}perMachine: false$/m);
  assert.match(nsis, /^ {2}include: build\/installer\.nsh$/m);
  // the folder is on the asking page: the template's own folder page would ask it again, before the asking page —
  // and include StrContains.nsh a second time
  assert.doesNotMatch(nsis, /allowToChangeInstallationDirectory/);
});

test("its languages are the app's: English first (any other Windows), Hebrew on a Windows that speaks it", () => {
  assert.match(nsis, /^ {2}installerLanguages: \[en_US, he_IL\]$/m);
  assert.equal(words('en-US').dir, 'ltr');
  assert.equal(words('fr-FR').dir, 'ltr', 'a Windows in a third language gets English from the app too');
  assert.equal(words('he-IL').dir, 'rtl');
});

test('every word the pages use is there in both languages, and every word there is used (makensis -WX)', () => {
  const used = new Set([...code.matchAll(/\$\((dgo\w+)\)/g)].map((m) => m[1]));
  assert.ok(used.size >= 10, `${used.size} words used`);
  for (const name of used) {
    assert.ok(strings[name]?.['1033'], `${name} in English`);
    assert.ok(strings[name]?.['1037'], `${name} in Hebrew`);
  }
  for (const name of Object.keys(strings)) assert.ok(used.has(name), `${name} is set and never used`);
});

test("where the app has the same word, the installer's is the app's", () => {
  for (const [lang, id] of [['en', '1033'], ['he', '1037']]) {
    const t = words(lang);
    assert.equal(strings.dgoAskTitle[id], t.installTitle, `${lang}: the asking page's title`);
    assert.equal(strings.dgoCaption[id], t.installTitle, `${lang}: the window's title`);
    assert.equal(strings.dgoInstallBtn[id], t.installBtn, `${lang}: its button`);
  }
});

test('the asking page says the folder in full, and comes after the install mode is set', () => {
  assert.match(strings.dgoAskText['1033'], /\$INSTDIR/);
  assert.match(strings.dgoAskText['1037'], /\$INSTDIR/);
  // setInstallModePerUser (multiUser.nsh) resets $INSTDIR: a page before the install mode's would lose the folder
  // chosen on it — so the hook is the one after it, never customWelcomePage
  const after = code.match(/^!macro customPageAfterChangeDir\n([\s\S]*?)^!macroend$/m)?.[1] ?? '';
  assert.match(after, /!insertmacro MUI_PAGE_WELCOME/);
  assert.match(after, /nsDialogs::SelectFolderDialog/);
  assert.match(after, /StrCpy \$INSTDIR \$0/);
  assert.doesNotMatch(code, /!macro customWelcomePage/);
});

test('only the installer chooses for the person: the uninstaller keeps the template\'s own choice', () => {
  const mode = code.match(/^!macro customInstallMode\n([\s\S]*?)^!macroend$/m)?.[1] ?? '';
  assert.match(mode, /^\s*!ifndef BUILD_UNINSTALLER\n[\s\S]*^\s*!endif\s*$/m);
  assert.match(mode, /StrCpy \$isForceCurrentInstall "1"/);
});

test('an install for all users alone (v0.4.0 offered it) is updated where it is, and the page says so', () => {
  // forcing this user there would install a second copy beside it: two shortcuts, the old one still starting
  const mode = code.match(/^!macro customInstallMode\n([\s\S]*?)^!macroend$/m)?.[1] ?? '';
  assert.match(mode, /\$\{If\} \$hasPerMachineInstallation == "1"\s+\$\{AndIf\} \$hasPerUserInstallation != "1"\s+StrCpy \$isForceMachineInstall "1"\s+\$\{Else\}\s+StrCpy \$isForceCurrentInstall "1"/);
  assert.match(code, /\$\{If\} \$installMode == "all"\s+\$\{NSD_SetText\} \$mui\.WelcomePage\.Text "\$\(dgoAskTextAll\)"/);
  for (const id of ['1033', '1037']) {
    assert.match(strings.dgoAskTextAll[id], /\$INSTDIR/);
    assert.doesNotMatch(strings.dgoAskTextAll[id], /administrator|מנהל/, 'an update for all users asks Windows for one');
  }
});

test('a folder chosen is the app\'s own by its LAST name — never one that only contains it', () => {
  // the template looks for the name anywhere in the path: «D:\Digital Office Backups» would be installed into as it
  // is, and the uninstaller removes $INSTDIR whole
  assert.match(code, /\$\{GetFileName\} \$0 \$1\s+\$\{If\} \$1 != "\$\{APP_FILENAME\}"\s+StrCpy \$0 "\$0\\\$\{APP_FILENAME\}"/);
  assert.doesNotMatch(code, /StrContains/);
});

test('the done page opens the app the way the template does, and says «Open the Digital Office»', () => {
  const done = code.match(/^!macro customFinishPage\n([\s\S]*?)^!macroend$/m)?.[1] ?? '';
  assert.match(done, /StdUtils\.ExecShellAsUser\} \$0 "\$launchLink" "open" "\$1"/);
  assert.match(done, /!define MUI_FINISHPAGE_RUN_FUNCTION dgoStartApp/);
  assert.equal(strings.dgoDoneRun['1037'], 'פתיחת הלשכה הדיגיטלית');
});

test('no colour is named in the pages: they are Windows\' own, the office\'s are in the pictures (G82)', () => {
  assert.doesNotMatch(code, /\b[0-9a-f]{6}\b/i);
  assert.doesNotMatch(code, /SetCtlColors/);
});

// a token's value in the light palette, e.g. --mark-tile → [27, 94, 74]
function token(name) {
  const hex = tokens.match(new RegExp(`${name}:#([0-9a-f]{3,6});`, 'i'))?.[1];
  assert.ok(hex, `${name} in theme-tokens.css`);
  const full = hex.length === 3 ? [...hex].map((c) => c + c).join('') : hex;
  return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16));
}

// a 24-bit uncompressed BMP: its size, and the colour at (x, y) from the top
function bmp(name) {
  const b = readFileSync(new URL(`../build/${name}`, import.meta.url));
  assert.equal(b.subarray(0, 2).toString('latin1'), 'BM', `${name} is a BMP`);
  const w = b.readInt32LE(18), h = b.readInt32LE(22);
  assert.equal(b.readUInt16LE(28), 24, `${name}: 24 bits a pixel`);
  assert.equal(b.readUInt32LE(30), 0, `${name}: not compressed`);
  const at = (x, y) => {
    const o = b.readUInt32LE(10) + (h - 1 - y) * Math.ceil((w * 3) / 4) * 4 + x * 3;
    return [b[o + 2], b[o + 1], b[o]];
  };
  return { w, h, at };
}

test('the sidebar beside the asking and done pages: 164×314, the mark on its tile\'s colour', () => {
  assert.match(nsis, /^ {2}installerSidebar: build\/installerSidebar\.bmp$/m);
  const s = bmp('installerSidebar.bmp');
  assert.deepEqual([s.w, s.h], [164, 314]);
  for (const [x, y] of [[0, 0], [163, 313], [82, 20]]) assert.deepEqual(s.at(x, y), token('--mark-tile'), `(${x},${y})`);
  assert.deepEqual(s.at(82, 132), token('--mark-glyph'), 'the mark\'s glyph');
});

test('the header above the progress page: 150×57, the mark on the page\'s white', () => {
  assert.match(nsis, /^ {2}installerHeader: build\/installerHeader\.bmp$/m);
  const h = bmp('installerHeader.bmp');
  assert.deepEqual([h.w, h.h], [150, 57]);
  for (const [x, y] of [[0, 0], [149, 56], [10, 28]]) assert.deepEqual(h.at(x, y), token('--surface'), `(${x},${y})`);
  assert.deepEqual(h.at(75, 10), token('--mark-tile'), 'the mark\'s tile');
});

test('removing the app leaves nothing of it, and an update removes nothing (msg 5220, point 11)', () => {
  assert.match(nsis, /^ {2}deleteAppDataOnUninstall: true$/m);
  const un = code.match(/^!macro customUnInstall\n([\s\S]*?)^!macroend$/m)?.[1] ?? '';
  assert.match(un, /RMDir \/r "\$LOCALAPPDATA\\dgo-desktop-updater"/);
  assert.match(un, /Delete "\$SMPROGRAMS\\Digital Office\.lnk"/);
  // an update runs this same uninstaller: every removal sits inside the one ${ifNot} ${isUpdated} block, which opens
  // the macro and closes it
  const lines = un.split('\n').map((l) => l.trim()).filter(Boolean);
  assert.equal(lines[0], '${ifNot} ${isUpdated}');
  assert.equal(lines.at(-1), '${endIf}');
  // the cache dir is `<package name>-updater`: the name it is built from
  const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
  assert.equal(`${pkg.name}-updater`, 'dgo-desktop-updater');
  // the office's own folder is never the app's to remove
  assert.doesNotMatch(un, /DigitalOffice/);
});
