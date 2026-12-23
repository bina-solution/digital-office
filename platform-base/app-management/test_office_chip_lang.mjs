/* test_office_chip_lang.mjs — a linked office is named in the screen's language on its chip and cards (DGO-3868).
 *
 *   node platform-base/app-management/test_office_chip_lang.mjs
 *
 * EXW's office is in English. Its «installed» tab drew the HP's chip as «המחשב הלבן»: dgo-extend's /api/link gives
 * `label` (the name the record carries, one string — a pairing takes one word) and `label_en` beside it (`_peer_names`,
 * DGO-3679), and `remoteOffices` read only `label`. This runs the screen's own `said`, `remoteOf` and `remoteOffices`
 * (cut out of static/app.js, nothing copied) with the page's `L` in each language, and fails when an English screen
 * shows the Hebrew name of an office whose English name it was given, or when a Hebrew screen, or an office with no
 * English name, stops showing the name it showed before.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const screen = readFileSync(join(here, 'static', 'app.js'), 'utf8');

let passed = 0;
function ok(cond, what) {
  if (!cond) { console.error('FAIL  ' + what); process.exit(1); }
  passed += 1;
}

// one top-level declaration of static/app.js, from its first line to the brace that closes it
function cut(head) {
  const at = screen.indexOf('\n' + head);
  ok(at >= 0, `static/app.js still declares «${head}»`);
  let i = screen.indexOf('{', at), depth = 0;
  for (; i < screen.length; i += 1) {
    if (screen[i] === '{') depth += 1;
    else if (screen[i] === '}' && (depth -= 1) === 0) break;
  }
  return screen.slice(at + 1, i + 1);
}
const saidLine = (screen.match(/^const said = .*;$/m) || [''])[0];
ok(saidLine, 'static/app.js still declares `said` on one line');
const code = [saidLine, cut('function remoteOf(m)'), cut('function remoteOffices()'),
  'return remoteOffices;'].join('\n');

// bina-lang.js's `pick`: an empty English is the Hebrew
const pickIn = (lang) => (he, en) => (lang === 'en' ? (en == null || en === '' ? he : en) : he);
function offices(lang, REMOTE) {
  return new Function('L', 'REMOTE', code)(pickIn(lang), REMOTE)();
}

const link = { items: [
  { office: 'hp-laptop', label: 'המחשב הלבן', label_en: 'HP', declared: true, state: 'up', apps: [] },
  { office: 'examplen', label: 'הלשכה של דוגמה', label_en: '', declared: true, state: 'up', apps: [] },
] };
const byId = (list) => Object.fromEntries(list.map((o) => [o.office, o.label]));

const en = byId(offices('en', { apps: [], link }));
ok(en['hp-laptop'] === 'HP', `an English screen names the HP by its English name (got «${en['hp-laptop']}»)`);
ok(en.examplen === 'הלשכה של דוגמה', `an office with no English name keeps the one it has (got «${en.examplen}»)`);

const he = byId(offices('he', { apps: [], link }));
ok(he['hp-laptop'] === 'המחשב הלבן', `a Hebrew screen keeps the Hebrew name (got «${he['hp-laptop']}»)`);

// the registry's {he, en} pair still reads in the screen's language when dgo-extend says nothing of the office
const reg = { apps: [{ id: 'drive.hp', name: 'Drive', remote: { office: 'hp-laptop', label: { he: 'המחשב הלבן', en: 'HP' } } }],
  link: { items: [] } };
ok(byId(offices('en', reg))['hp-laptop'] === 'HP', "the registry's pair is read in English");

console.log(`test_office_chip_lang: ${passed} checks passed`);
