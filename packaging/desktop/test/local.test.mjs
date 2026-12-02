// node --test packaging/desktop/test/*.test.mjs (or `npm test` there) — «the office on this computer» is said only of
// an office: src/local.js running() reads the probe's answer as every typed address is read (offices.js readProbe).
// Any answer under 500 used to count, and a clean Windows machine with something else on port 80 was told its office
// was running (the first installers' proof picture, v0.3.5, 2026-11-24, DGO-2188).
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const local = require('../src/local.js');
const { PROBE_PATH } = require('../src/offices.js');

const answering = (answer) => async (url) => {
  assert.equal(url, `${local.ORIGIN}${PROBE_PATH}`);   // the one question: this computer's console, its office's record
  return answer;
};

test('an office behind its sign-in is running: the edge sends the probe to a /login that comes back here', async () => {
  const location = `http://auth.localhost/login?rd=${encodeURIComponent(`${local.ORIGIN}${PROBE_PATH}`)}`;
  assert.equal(await local.running(answering({ status: 302, location })), true);
});

test("an office with no sign-in in front is running: the console answers its office's record", async () => {
  assert.equal(await local.running(answering({ status: 200, json: { office: { name: 'הלשכה' }, installed: true } })), true);
});

test('another web server on port 80 is no office: a 404, a page, a redirect elsewhere, a JSON that is not the record', async () => {
  for (const answer of [
    { status: 404 },
    { status: 200, json: null },
    { status: 200, json: { hello: 1 } },
    { status: 301, location: 'https://example.com/' },
    { status: 302, location: 'http://auth.localhost/login?rd=https%3A%2F%2Fother.example%2F' },
    { status: 401 },
  ]) assert.equal(await local.running(answering(answer)), false, JSON.stringify(answer));
});

test('nothing answers, or the engine is starting: not running', async () => {
  assert.equal(await local.running(answering({ status: 0, error: 'unreachable' })), false);
  assert.equal(await local.running(answering({ status: 502 })), false);
  assert.equal(await local.running(answering(undefined)), false);
});

test('a sign-in named by a path alone is this office\'s; a redirect to the same page over https is not a sign-in', async () => {
  const rd = encodeURIComponent(`${local.ORIGIN}${PROBE_PATH}`);
  assert.equal(await local.running(answering({ status: 302, location: `/login?rd=${rd}` })), true);
  assert.equal(await local.running(answering({ status: 301, location: `https://console.localhost${PROBE_PATH}` })), false);
});

test('after `dgo run`: asked again until the office answers as one — its edge answers 404 before its console does', async () => {
  const location = `http://auth.localhost/login?rd=${encodeURIComponent(`${local.ORIGIN}${PROBE_PATH}`)}`;
  const answers = [{ status: 0, error: 'unreachable' }, { status: 404 }, { status: 404 }, { status: 302, location }];
  let asked = 0; const slept = [];
  const up = await local.comesUp(async () => answers[Math.min(asked++, answers.length - 1)],
    { tries: 30, gapMs: 2000, sleep: async (ms) => { slept.push(ms); } });
  assert.equal(up, true);
  assert.equal(asked, 4);
  assert.deepEqual(slept, [2000, 2000, 2000]);
});

test('…and given up after its tries, with no sleep after the last one', async () => {
  let asked = 0; const slept = [];
  const up = await local.comesUp(async () => { asked++; return { status: 404 }; },
    { tries: 5, gapMs: 10, sleep: async (ms) => { slept.push(ms); } });
  assert.equal(up, false);
  assert.equal(asked, 5);
  assert.equal(slept.length, 4);
});

// ── THE INSTALL (DGO-2510): the app installs the office itself, and finds it where it put it ────────────────────────
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { labelOf } = require('../src/offices.js');

test("a Mac's office is on :8080 — the app asked :80 and never saw the office it installed (v04b-003)", () => {
  assert.equal(local.originFor('darwin'), 'http://console.localhost:8080');
  assert.equal(local.originFor('linux'), 'http://console.localhost');
  assert.equal(local.originFor('win32'), 'http://console.localhost');
  assert.equal(labelOf(local.originFor('darwin')).local, true);    // still «this computer» in the rail and the tray
});

test('the tree the app installs is the public tag of its own version', () => {
  assert.equal(local.treeUrl('0.3.7'), 'https://github.com/bina-solution/digital-office/archive/refs/tags/v0.3.7.tar.gz');
});

test('the system as a person names it: Darwin 24 is macOS 15, Darwin 25 is macOS 26', () => {
  assert.equal(local.systemName('darwin', '24.1.0', 'Apple M2'), 'macOS 15 · Apple M2');
  assert.equal(local.systemName('darwin', '25.0.0', ' Apple  M4 '), 'macOS 26 · Apple M4');
  assert.equal(local.systemName('darwin', '20.6.0', ''), 'macOS 11');
  assert.equal(local.systemName('win32', '10.0.26200', 'Intel(R) Core(TM) i7'), 'Windows · Intel(R) Core(TM) i7');
});

const GB = 1e9;
const fakeFs = (freeBytes) => () => ({ bavail: freeBytes / 4096, bsize: 4096 });
test('the checks: a Mac with room installs; too little disk or memory waits; another system is not ready yet', () => {
  const base = { dir: '/Users/a/DigitalOffice', home: '/Users/a', release: '24.1.0', cpus: [{ model: 'Apple M2' }] };
  const ok = local.checks({ ...base, platform: 'darwin', statfs: fakeFs(212 * GB), totalmem: 8 * 2 ** 30 });
  assert.equal(ok.canInstall, true);
  assert.deepEqual(ok.checks.folder, { value: '~/DigitalOffice' });
  assert.deepEqual(ok.checks.disk, { ok: true, value: '212 GB' });
  assert.deepEqual(ok.checks.memory, { ok: true, value: '8 GB' });
  const full = local.checks({ ...base, platform: 'darwin', statfs: fakeFs(12 * GB), totalmem: 8 * 2 ** 30 });
  assert.equal(full.canInstall, false);
  assert.equal(full.checks.disk.ok, false);
  const small = local.checks({ ...base, platform: 'darwin', statfs: fakeFs(212 * GB), totalmem: 4 * 2 ** 30 });
  assert.equal(small.canInstall, false);                            // the guest alone takes 5 GiB: 8 GB is the floor
  const noTools = local.checks({ ...base, platform: 'darwin', statfs: fakeFs(212 * GB), totalmem: 8 * 2 ** 30, macTools: false });
  assert.equal(noTools.macTools, false);
  assert.equal(noTools.canInstall, true);                           // no stop: the install asks macOS for them
  assert.equal(local.checks({ ...base, home: '/Users/a', dir: '/Users/ab/DigitalOffice', platform: 'darwin',
    statfs: fakeFs(212 * GB), totalmem: 8 * 2 ** 30 }).checks.folder.value, '/Users/ab/DigitalOffice');   // not «~b/…»
  const win = local.checks({ ...base, platform: 'win32', statfs: fakeFs(212 * GB), totalmem: 16 * 2 ** 30 });
  assert.equal(win.canInstall, false);
  assert.equal(win.checks.system.ok, false);
  const blind = local.checks({ ...base, platform: 'darwin', statfs: () => { throw new Error('no'); }, totalmem: 8 * 2 ** 30 });
  assert.equal(blind.checks.disk.ok, undefined);                    // unmeasurable is not a stop
  assert.equal(blind.canInstall, true);
});

test("a run's lines name its phase — engine.sh's own words first; ordinary lines name none", () => {
  assert.equal(local.phaseOf('creating the engine: Ubuntu 24.04 + Docker 28.5.2, 4 cpus / 5 GiB / 60 GiB disk'), 'engine');
  // engine.sh's lines that also say «images» and «starting»: still the engine (the second reader's finding)
  assert.equal(local.phaseOf('Rosetta present — amd64 images will run too'), 'engine');
  assert.equal(local.phaseOf('Rosetta not installed — only arm64 images will run (optional: softwareupdate --install-rosetta)'), 'engine');
  assert.equal(local.phaseOf('[bbox engine] starting the engine (Stopped)…'), 'engine');
  assert.equal(local.phaseOf("lima did not report the engine ready, but it runs — asking dockerd directly"), 'engine');
  assert.equal(local.phaseOf('[bbox] compiled: 37 services from apps/*/app.json'), 'office');
  assert.equal(local.phaseOf('pulling 21/37'), 'office');
  assert.equal(local.phaseOf('[bbox] waiting for the console…'), 'start');
  // printed by forward-auth's prepare BEFORE the main `dc up`: no sign of the end
  assert.equal(local.phaseOf('[forward-auth] first run: open http://console.localhost:8080/setup?code=abc'), '');
  assert.equal(local.phaseOf('ok'), '');
});

test("the first administrator's link: forward-auth's own line, an address of this computer, nothing else", () => {
  assert.equal(local.setupLink('[forward-auth] first run: open http://console.localhost:8080/setup?code=Zx9-q.'),
    'http://console.localhost:8080/setup?code=Zx9-q');
  assert.equal(local.setupLink('open http://console.localhost:8080/'), '');
  assert.equal(local.setupLink('[forward-auth] first run: open http://evil.example/login'), '');
  assert.equal(local.setupLink('[forward-auth] first run: open http://evil.example/setup?code=x'), '');     // not this computer
  assert.equal(local.setupLink('note: [forward-auth] first run: open http://console.localhost/setup?code=x'), '');   // not its line
  assert.equal(local.setupLink('[forward-auth] first run: open https://console.localhost/setup?code=x'), '');  // the office is http here
});

/** A computer to install on: a fresh folder, a download that writes a file, a tar that unpacks a bbox, a run that talks. */
function bench({ runLines = ['creating the engine: Ubuntu 24.04', '[bbox] compiled: 37 services', 'pulling 21/37',
  '[forward-auth] first run: open http://console.localhost:8080/setup?code=k1', '[bbox] the console answers — ready'],
runCode = 0, fetchFails = false } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dgo-install-test-'));
  const dir = path.join(root, 'DigitalOffice');
  const calls = [];
  const phases = [];
  const lines = [];
  return {
    root, dir, calls, phases, lines,
    opts: {
      version: '0.3.7', dir, platform: 'darwin', tmp: root, tools: () => true,
      check: () => ({ canInstall: true, checks: { system: { ok: true, value: 'macOS 15' }, memory: { ok: true, value: '8 GB' }, disk: { ok: true, value: '212 GB' } } }),
      fetchTree: async (url, file) => { calls.push(['fetch', url]); if (fetchFails) throw new Error('offline'); fs.writeFileSync(file, 'tgz'); return 41e6; },
      run: async (cmd, args, { cwd, onLine } = {}) => {
        calls.push([cmd, ...args, cwd || '']);
        if (cmd === 'tar') { fs.writeFileSync(path.join(args[args.indexOf('-C') + 1], 'bbox'), '#!/bin/bash\n'); return 0; }
        for (const l of runLines) onLine(l);
        return runCode;
      },
      onPhase: (p, pct) => phases.push([p, pct]),
      onLine: (l) => lines.push(l),
    },
  };
}

test('install: the tag of its version, unpacked into a new folder, marked, then ./bbox run there — phases only forward', async () => {
  const b = bench();
  const r = await local.install(b.opts);
  assert.deepEqual(r, { ok: true, setup: 'http://console.localhost:8080/setup?code=k1' });
  assert.deepEqual(b.calls[0], ['fetch', 'https://github.com/bina-solution/digital-office/archive/refs/tags/v0.3.7.tar.gz']);
  assert.equal(b.calls[1][0], 'tar');
  assert.deepEqual(b.calls[2], ['bash', './bbox', 'run', b.dir]);
  assert.equal(local.installedAt(b.dir), true);
  assert.equal(JSON.parse(fs.readFileSync(path.join(b.dir, local.MARK), 'utf8')).version, '0.3.7');
  const order = b.phases.map(([p]) => local.PHASES.indexOf(p));
  assert.deepEqual(order, [...order].sort((x, y) => x - y), `phases went back: ${JSON.stringify(b.phases)}`);
  assert.deepEqual([...new Set(b.phases.map(([p]) => p))], ['check', 'files', 'engine', 'office', 'start']);
  assert.ok(b.phases.every(([, pct]) => pct >= 0 && pct <= 100));
  const pcts = b.phases.map(([, pct]) => pct);
  assert.deepEqual(pcts, [...pcts].sort((x, y) => x - y), `the bar went back: ${JSON.stringify(b.phases)}`);
  assert.equal(fs.readdirSync(b.root).filter((f) => f.endsWith('.tar.gz')).length, 0);   // the download is cleaned up
});

test('install again over its own folder: nothing is downloaded, the run goes on', async () => {
  const b = bench();
  await local.install(b.opts);
  b.calls.length = 0;
  const r = await local.install(b.opts);
  assert.equal(r.ok, true);
  assert.deepEqual(b.calls.map((c) => c[0]), ['bash']);
});

test('install never writes into a folder that is not empty and not its own', async () => {
  const b = bench();
  fs.mkdirSync(b.dir, { recursive: true });
  fs.writeFileSync(path.join(b.dir, 'thesis.docx'), 'a person\'s file');
  const r = await local.install(b.opts);
  assert.equal(r.ok, false);
  assert.equal(r.phase, 'files');
  assert.equal(b.calls.length, 0);
  assert.deepEqual(fs.readdirSync(b.dir), ['thesis.docx']);
});

test('an unpack cut in the middle leaves nothing behind, so the next try goes through', async () => {
  const b = bench();
  const realRun = b.opts.run;
  b.opts.run = async (cmd, args, o) => {
    if (cmd === 'tar') { fs.writeFileSync(path.join(args[args.indexOf('-C') + 1], 'half.txt'), 'x'); return 2; }
    return realRun(cmd, args, o);
  };
  const r = await local.install(b.opts);
  assert.deepEqual(r, { ok: false, phase: 'files', reason: 'unpacking the office failed (tar → 2)' });
  assert.equal(fs.existsSync(b.dir), false);
  assert.deepEqual(fs.readdirSync(b.root).filter((f) => f.startsWith('DigitalOffice')), []);   // no staging left either
  b.opts.run = realRun;
  assert.equal((await local.install(b.opts)).ok, true);
});

test("a Mac without Apple's command line tools: macOS is asked for them, and the install stops before downloading", async () => {
  const b = bench();
  b.opts.tools = () => false;
  const r = await local.install(b.opts);
  assert.equal(r.ok, false);
  assert.equal(r.phase, 'check');
  assert.match(r.reason, /command line tools/);
  assert.deepEqual(b.calls, [['/usr/bin/xcode-select', '--install', '']]);
});

test('the first setup link a run prints is the one kept', async () => {
  const b = bench({ runLines: ['[forward-auth] first run: open http://console.localhost:8080/setup?code=first',
    '[forward-auth] first run: open http://console.localhost:8080/setup?code=second', '[bbox] waiting for the console…'] });
  assert.equal((await local.install(b.opts)).setup, 'http://console.localhost:8080/setup?code=first');
});

test('a redirect that leaves https is refused', async () => {
  const get = (url, _o, cb) => {
    const res = { statusCode: 302, headers: { location: 'http://codeload.github.com/x.tar.gz' }, resume() {} };
    setImmediate(() => cb(res));
    return { on() {}, setTimeout() {} };
  };
  await assert.rejects(local.download('https://github.com/x', path.join(os.tmpdir(), 'never.tgz'), { get }), /left https/);
});

test('a stop is reported in the phase it happened, with its reason', async () => {
  const offline = bench({ fetchFails: true });
  assert.deepEqual(await local.install(offline.opts),
    { ok: false, phase: 'files', reason: 'the download did not finish: offline' });
  const broken = bench({ runLines: ['creating the engine: Ubuntu 24.04', 'error: the guest did not boot'], runCode: 3 });
  assert.deepEqual(await local.install(broken.opts), { ok: false, phase: 'engine', reason: 'bbox run ended with 3' });
  const win = bench();
  win.opts.check = () => ({ canInstall: false, checks: { system: { ok: false, value: 'Windows' }, memory: { ok: true }, disk: { ok: true } } });
  const r = await local.install(win.opts);
  assert.equal(r.ok, false);
  assert.equal(r.phase, 'check');
  assert.equal(win.calls.length, 0);
});
