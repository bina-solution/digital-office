/* test_brings_words.mjs — every capability that can bring an app in has the screen's words for it (DGO-3057).
 *
 *   node platform-base/app-management/test_brings_words.mjs
 *
 * Before «התקן» the store says what else comes along and why: «מסמכים נכנסים — קליטת מסמכים, בשביל צ׳אט». The why
 * is the capability the compiler pulled the app in for (reconcile.resolve), and only a HARD use pulls one in — the
 * strengths reconcile.py's HARD names. No manifest gives a capability words, so the screen keeps them (`capWords` in
 * static/app.js, one map per language). This reads every manifest's hard uses and fails when one has no words in
 * either map, or when a map keeps words for a capability nothing requires any more.
 */
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const repo = join(here, '..', '..');
const screen = readFileSync(join(here, 'static', 'app.js'), 'utf8');
const compiler = readFileSync(join(repo, 'platform', 'manager', 'reconcile.py'), 'utf8');

let passed = 0;
function ok(cond, what) {
  if (!cond) { console.error('FAIL  ' + what); process.exit(1); }
  passed += 1;
}

// the strengths that pull a provider in, as the compiler names them: HARD = {"requires", …}
const hard = [...((compiler.match(/^HARD\s*=\s*\{([^}]*)\}/m) || ['', ''])[1].matchAll(/"([a-z_]+)"/g))].map((m) => m[1]);
ok(hard.includes('requires') && hard.length >= 2, `the compiler's hard strengths were read (${hard.join(', ') || 'none — HARD was not found in reconcile.py'})`);

const required = new Set();
let manifests = 0;
for (const root of ['apps', 'platform-base', 'instances']) {
  const dir = join(repo, root);
  if (!existsSync(dir)) continue;
  for (const name of readdirSync(dir)) {
    const file = join(dir, name, 'app.json');
    if (!existsSync(file)) continue;
    manifests += 1;
    const m = JSON.parse(readFileSync(file, 'utf8'));
    for (const u of m.use || []) if (u && hard.includes(u.strength || 'requires')) required.add(u.capability);
  }
}
// an app with a compose file requires the container runtime even when it does not say so (reconcile.uses_of)
required.add((compiler.match(/^CONTAINER_RUNTIME\s*=\s*"([^"]+)"/m) || ['', 'container-runtime'])[1]);
ok(manifests >= 50, `the manifests were read (${manifests})`);
ok(required.size >= 10, `the capabilities that can bring an app in were read (${[...required].sort().join(', ')})`);

const body = (screen.match(/const capWords = \(cap\) => \(L\(\{[\s\S]*?\n\}\)\)\[cap\][^\n]*/) || [''])[0];
const maps = body.split(/\n\},\s*\{\n/);
ok(maps.length === 2, `capWords holds two maps, Hebrew and English (${maps.length} found)`);
const keysOf = (s) => [...s.matchAll(/^\s+"?([a-z0-9-]+)"?:\s*"/gm)].map((m) => m[1]);
for (const [i, m] of maps.entries()) {
  const lang = i ? 'English' : 'Hebrew', keys = keysOf(m);
  for (const cap of required) ok(keys.includes(cap), `«${cap}» — a capability an app requires — has words in the ${lang} map`);
  for (const cap of keys) ok(required.has(cap), `«${cap}» in the ${lang} map is still a capability some app requires (words for nothing are dead copy)`);
}
ok(/\)\)\[cap\] \|\| `<code>\$\{esc\(cap\)\}<\/code>`/.test(body), 'a capability nobody named yet is shown as the token it is, never dropped');
ok(/title="\$\{esc\(`\$\{x\.id\} · \$\{x\.capability \|\| "\?"\} → \$\{x\.for\}`\)\}"/.test(screen), 'the token itself stays in the row\'s title');

console.log(`brings words: ${passed} checks passed (${required.size} capabilities, ${manifests} manifests)`);
