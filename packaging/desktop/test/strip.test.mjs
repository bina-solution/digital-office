// node --test packaging/desktop/test/*.test.mjs (or `npm test` there) — the line above an office's sign-in page says
// what the app is doing there (DGO-2842). The owner sat in front of the form for a minute while the app was entering
// by itself, and nothing on the screen said so: «לא כזה ברור». The line's own script is run here as the page runs it
// (i18n.js, then strip.js), against the three places it writes to.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const ui = new URL('../src/ui/', import.meta.url);
const src = (name) => readFileSync(new URL(name, ui), 'utf8');

const HERE = 'http://console.localhost';
const AWAY = 'https://console.example.test';
const offices = (more = {}, current = HERE) => ({
  current,
  offices: [
    { origin: HERE, where: 'console.localhost', here: true, key: null, slow: false, ...(current === HERE ? more : {}) },
    { origin: AWAY, where: 'console.example.test', here: false, key: null, slow: false, ...(current === AWAY ? more : {}) },
  ],
});

// the strip's page as far as its script reads it; `say` is the app telling it the offices again
async function strip(locale, first) {
  const pressed = [];
  const place = () => ({ textContent: '', dir: '', hidden: true, addEventListener: (what, fn) => { if (what === 'click') place.click = fn; } });
  const places = { lead: place(), name: place(), at: place(), warn: place(), home: place() };
  const classes = new Set();
  let say = null;
  const page = {
    URL,
    dgo: { locale, on: (what, fn) => { if (what === 'offices') say = fn; }, offices: async () => first,
      home: () => pressed.push('home') },
    document: {
      documentElement: {},
      getElementById: (id) => places[id],
      querySelector: (q) => (q === '.strip' ? { classList: { toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) } } : null),
    },
  };
  page.window = page;
  const ctx = vm.createContext(page);
  vm.runInContext(src('i18n.js'), ctx);
  vm.runInContext(src('strip.js'), ctx);
  await new Promise((r) => setImmediate(r));       // the script draws after it has asked for the offices
  const read = () => ({ lead: places.lead.textContent, name: places.name.textContent, at: places.at.textContent,
    nameDir: places.name.dir, busy: classes.has('busy'), dir: page.document.documentElement.dir,
    ...(places.warn.hidden ? {} : { warn: places.warn.textContent }),
    ...(places.home.hidden ? {} : { home: places.home.textContent }) });
  return { read, say: (list) => { say(list); return read(); }, words: page.dgoWords(locale),
    press: () => { place.click(); return pressed; } };
}

test('at the sign-in page of this computer\'s office the line names it, with its address, and nothing turns', async () => {
  const s = await strip('he', offices());
  assert.deepEqual(s.read(), { lead: 'כניסה אל', name: 'הלשכה שעל המחשב הזה', at: 'console.localhost', nameDir: '', busy: false, dir: 'rtl' });
});

test('while the app enters by itself the line says so, and the ring turns', async () => {
  const s = await strip('he', offices({ key: { state: 'trying', n: 0, of: 10 } }));
  assert.equal(s.read().lead, 'נכנסים בלי סיסמה אל');
  assert.equal(s.read().name, 'הלשכה שעל המחשב הזה');
  assert.equal(s.read().busy, true);
});

test('a try that did not get through is counted on the line: which one, out of how many', async () => {
  const s = await strip('he', offices({ key: { state: 'again', n: 2, of: 10 } }));
  assert.equal(s.read().lead, 'מנסים שוב (2 מתוך 10) להיכנס בלי סיסמה אל');
  assert.equal(s.read().busy, true);
});

test('a page slow to come is said as waiting for the office; the key\'s own words come first when both are true', async () => {
  const s = await strip('he', offices({ slow: true }));
  assert.equal(s.read().lead, 'ממתינים לתשובה של');
  assert.equal(s.read().busy, true);
  assert.equal(s.say(offices({ slow: true, key: { state: 'trying', n: 0, of: 10 } })).lead, 'נכנסים בלי סיסמה אל');
});

test('the line follows the app: entering → waiting → the plain line again, and the ring stops', async () => {
  const s = await strip('he', offices({ key: { state: 'trying', n: 0, of: 10 } }));
  assert.equal(s.say(offices({ slow: true })).lead, 'ממתינים לתשובה של');
  const rest = s.say(offices());
  assert.equal(rest.lead, 'כניסה אל');
  assert.equal(rest.busy, false);
});

test('another office is named by its own address, read left to right, and never offered the key\'s words', async () => {
  // told of a try anyway (a wrong officesOut): the line still says only which office the form is for
  const s = await strip('he', offices({ key: { state: 'trying', n: 0, of: 10 } }, AWAY));
  assert.deepEqual(s.read(), { lead: 'כניסה אל', name: 'console.example.test', at: '', nameDir: 'ltr', busy: false, dir: 'rtl' });
  assert.equal(s.say(offices({ key: { state: 'again', n: 4, of: 10 } }, AWAY)).lead, 'כניסה אל');
  assert.equal(s.say(offices({ slow: true }, AWAY)).lead, 'ממתינים לתשובה של');   // slow is any office's
});

test('the same in English', async () => {
  const s = await strip('en-US', offices({ key: { state: 'again', n: 3, of: 10 } }));
  assert.equal(s.read().lead, 'Trying again (3 of 10) to sign in without a password to');
  assert.equal(s.read().dir, 'ltr');
  assert.equal(s.say(offices({ key: { state: 'trying', n: 0, of: 10 } })).lead, 'Signing in without a password to');
  assert.equal(s.say(offices({ slow: true })).lead, 'Waiting for an answer from');
  assert.equal(s.say(offices()).lead, 'Signing in to');
});

test('both languages hold the same words: a line the Hebrew has and the English lacks is drawn as «undefined»', async () => {
  const names = (o, at = '') => Object.entries(o).flatMap(([k, v]) =>
    (v && typeof v === 'object' ? names(v, `${at}${k}.`) : [`${at}${k}:${typeof v}`])).sort();
  const he = (await strip('he', offices())).words;
  const en = (await strip('en', offices())).words;
  assert.deepEqual(names(en), names(he));
});

test('the ring is the sheet\'s own turn, and stands still for a person who asked for no motion', () => {
  const sheet = src('shell.css').replace(/\/\*[\s\S]*?\*\//g, '');
  const ring = sheet.match(/\.strip\.busy::before\{([^}]*)\}/);
  assert.ok(ring, 'no .strip.busy::before in shell.css');
  const turn = ring[1].match(/animation:\s*([A-Za-z0-9_-]+)/);
  assert.ok(turn, 'the ring does not turn');
  assert.ok(sheet.includes(`@keyframes ${turn[1]}{`), `no @keyframes ${turn[1]}`);
  assert.match(sheet, /@media \(prefers-reduced-motion:reduce\)\{\.strip\.busy::before\{animation:none/);
});

test('an office on the local network over plain http is said to be unencrypted beside its name — and only that one (DGO-2843 M3)', async () => {
  const LANO = 'http://console.192-168-16-100.sslip.io:8081';
  const list = { current: LANO, offices: [{ origin: LANO, where: '192-168-16-100.sslip.io:8081', here: false, insecure: true }] };
  const s = await strip('he', list);
  assert.equal(s.read().warn, 'חיבור לא מוצפן');
  assert.equal(s.say({ ...list, offices: [{ ...list.offices[0], insecure: false }] }).warn, undefined);
  const e = await strip('en', list);
  assert.equal(e.read().warn, 'Not encrypted');
  assert.equal((await strip('he', offices())).read().warn, undefined);          // this computer's own: never
});

test('above a page with no bar of its own the line names the page and its office, and leads back to the office (DGO-3149)', async () => {
  // the owner pressed Internic's «תצוגת הדפדפן» and was left on Internic, with no way back to the office
  const s = await strip('he', offices({ bare: true, away: true, page: 'אינטרניק' }));
  assert.deepEqual(s.read(), { lead: '', name: 'אינטרניק', at: 'הלשכה שעל המחשב הזה', nameDir: '', busy: false, dir: 'rtl',
    home: 'חזרה ללשכה' });
  assert.deepEqual(s.press(), ['home']);
  // another office: its address follows the page; a page with no title is named by its office
  const a = await strip('en', offices({ bare: true, away: true, page: '' }, AWAY));
  assert.equal(a.read().name, 'console.example.test');
  assert.equal(a.read().home, 'Back to the office');
  // an older office's console has no bar either: the line names it and holds the window, and leads nowhere — it is the
  // office already (the second reader)
  const old = await strip('en', offices({ bare: true, away: false, page: 'Digital Office' }, AWAY));
  assert.equal(old.read().name, 'Digital Office');
  assert.equal(old.read().home, undefined);
  // the sign-in and the app's own work there come first: a sign-in page has no bar either, and its line says sign in
  assert.equal((await strip('he', offices({ bare: true, signIn: true, page: 'כניסה' }))).read().home, undefined);
  assert.equal((await strip('he', offices({ bare: true, signIn: true, page: 'כניסה' }))).read().lead, 'כניסה אל');
  assert.equal((await strip('he', offices({ bare: true, slow: true }))).read().home, undefined);
  // the console again: the line goes back to what it said
  assert.equal(s.say(offices({ bare: false })).home, undefined);
});
