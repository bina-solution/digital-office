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
  // Windows installs from the app since DGO-2843 (WSL through an administrator prompt); Linux is not ready yet
  const win = local.checks({ ...base, platform: 'win32', statfs: fakeFs(212 * GB), totalmem: 16 * 2 ** 30 });
  assert.equal(win.canInstall, true);
  assert.equal(win.checks.system.ok, true);
  // the folder is written in full on Windows (the owner, msg 5209, 2026-12-16): «~\DigitalOffice» is Unix shorthand
  assert.equal(local.checks({ ...base, dir: 'C:\\Users\\a\\DigitalOffice', home: 'C:\\Users\\a', platform: 'win32',
    statfs: fakeFs(212 * GB), totalmem: 16 * 2 ** 30 }).checks.folder.value, 'C:\\Users\\a\\DigitalOffice');
  const lin = local.checks({ ...base, platform: 'linux', statfs: fakeFs(212 * GB), totalmem: 16 * 2 ** 30 });
  assert.equal(lin.canInstall, false);
  assert.equal(lin.checks.system.ok, false);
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

test("the bar moves with the run's lines, by the build's own count where it says one, and stays inside its phase", () => {
  assert.equal(local.pctIn('office', 0), 45);
  assert.ok(local.pctIn('office', 40) > local.pctIn('office', 5));
  assert.equal(local.pctIn('office', 1e9), 87);                     // never into «start»
  const at = (i) => local.pctIn('office', 1, `[dgo] image ${i}/37: drive — 34s`);
  assert.equal(at(37), 87);
  assert.ok(at(18) > at(9) && at(9) > 45);
  assert.equal(local.pctIn('office', 1, 'image 9/0: x'), local.pctIn('office', 1));
  assert.ok(local.pctIn('engine', 1e9) < 45);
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

/** A computer to install on: a fresh folder, a download that writes a file, a tar that unpacks a tree (0.3.7's has only
 * the alias's file; 0.4's has dgo beside it), a run that talks. */
function bench({ runLines = ['creating the engine: Ubuntu 24.04', '[bbox] compiled: 37 services', 'pulling 21/37',
  '[forward-auth] first run: open http://console.localhost:8080/setup?code=k1', '[bbox] the console answers — ready'],
runCode = 0, fetchFails = false, version = '0.3.7', tree = ['bbox'], clone = false } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dgo-install-test-'));
  const dir = path.join(root, 'DigitalOffice');
  const calls = [];
  const phases = [];
  const lines = [];
  return {
    root, dir, calls, phases, lines,
    opts: {
      version, dir, platform: 'darwin', tmp: root, tools: () => true,
      // a computer with git clones the tag: the tree and its .git (clone: true); one without takes the archive
      cloneTree: async (stage) => {
        calls.push(['clone', path.basename(stage).replace(/-\d+-\d+$/, '')]);
        if (!clone) return false;
        fs.mkdirSync(path.join(stage, '.git', 'info'), { recursive: true });
        for (const f of tree) fs.writeFileSync(path.join(stage, f), '#!/bin/bash\n');
        return true;
      },
      check: () => ({ canInstall: true, checks: { system: { ok: true, value: 'macOS 15' }, memory: { ok: true, value: '8 GB' }, disk: { ok: true, value: '212 GB' } } }),
      fetchTree: async (url, file) => { calls.push(['fetch', url]); if (fetchFails) throw new Error('offline'); fs.writeFileSync(file, 'tgz'); return 41e6; },
      run: async (cmd, args, { cwd, onLine } = {}) => {
        calls.push([cmd, ...args, cwd || '']);
        if (cmd === 'tar') { for (const f of tree) fs.writeFileSync(path.join(args[args.indexOf('-C') + 1], f), '#!/bin/bash\n'); return 0; }
        for (const l of runLines) onLine(l);
        return runCode;
      },
      onPhase: (p, pct) => phases.push([p, pct]),
      onLine: (l) => lines.push(l),
    },
  };
}

test('install with no git: the archive of its version\'s tag, unpacked into a new folder, marked, then ./bbox run there — phases only forward', async () => {
  const b = bench();
  const r = await local.install(b.opts);
  assert.deepEqual(r, { ok: true, setup: 'http://console.localhost:8080/setup?code=k1' });
  assert.deepEqual(b.calls[0], ['clone', 'DigitalOffice.unpacking']);              // the clone is asked first, and could not
  assert.deepEqual(b.calls[1], ['fetch', 'https://github.com/bina-solution/digital-office/archive/refs/tags/v0.3.7.tar.gz']);
  assert.equal(b.calls[2][0], 'tar');
  assert.deepEqual(b.calls[3], ['bash', './bbox', 'run', b.dir]);
  assert.equal(local.installedAt(b.dir), true);
  const mark = JSON.parse(fs.readFileSync(path.join(b.dir, local.MARK), 'utf8'));
  assert.equal(mark.version, '0.3.7');
  assert.equal(mark.git, false);
  // the difference is said where the person reads the install's lines: a folder without git's history
  assert.ok(b.lines.some((l) => /without git's history/.test(l)), b.lines.join('\n'));
  const order = b.phases.map(([p]) => local.PHASES.indexOf(p));
  assert.deepEqual(order, [...order].sort((x, y) => x - y), `phases went back: ${JSON.stringify(b.phases)}`);
  assert.deepEqual([...new Set(b.phases.map(([p]) => p))], ['check', 'files', 'engine', 'office', 'start']);
  assert.ok(b.phases.every(([, pct]) => pct >= 0 && pct <= 100));
  const pcts = b.phases.map(([, pct]) => pct);
  assert.deepEqual(pcts, [...pcts].sort((x, y) => x - y), `the bar went back: ${JSON.stringify(b.phases)}`);
  assert.equal(fs.readdirSync(b.root).filter((f) => f.endsWith('.tar.gz')).length, 0);   // the download is cleaned up
});

test('install: a 0.4 tree runs ./dgo, and the office it made is started by the same name', async () => {
  const b = bench({ version: '0.4.0', tree: ['dgo', 'bbox'] });
  const r = await local.install(b.opts);
  assert.equal(r.ok, true);
  assert.deepEqual(b.calls[3], ['bash', './dgo', 'run', b.dir]);
  assert.equal(local.installedAt(b.dir), true);
  assert.equal(local.commandIn(b.dir), './dgo');
  assert.equal(local.phaseOf('[dgo engine] starting the engine (Stopped)…'), 'engine');
});

// ── THE FOLDER IS A CLONE (DGO-3530; the owner's report, msg 5220, item 8): the tag as git clones it, with its .git ──
test('install with git: the version\'s tag cloned — the folder has its .git, nothing is downloaded beside it, the app\'s mark is not the office\'s code', async () => {
  const b = bench({ version: '0.4.0', tree: ['dgo', 'bbox'], clone: true });
  const r = await local.install(b.opts);
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(b.calls.map((c) => c[0]), ['clone', 'bash']);
  assert.ok(fs.existsSync(path.join(b.dir, '.git')));
  assert.equal(local.installedAt(b.dir), true);
  const mark = JSON.parse(fs.readFileSync(path.join(b.dir, local.MARK), 'utf8'));
  assert.equal(mark.git, true);
  assert.match(mark.from, /^https:\/\/github\.com\/bina-solution\/digital-office \(git, tag v0\.4\.0\)$/);
  assert.match(fs.readFileSync(path.join(b.dir, '.git', 'info', 'exclude'), 'utf8'), /^\.dgo-desktop\.json$/m);
  assert.ok(b.lines.some((l) => l === `cloned into ${b.dir} — the tag v0.4.0, with its .git`), b.lines.join('\n'));
  assert.deepEqual(fs.readdirSync(b.root).filter((f) => f.startsWith('DigitalOffice')), ['DigitalOffice']);   // no staging left
});

test('the clone is git\'s own: one commit of the tag, no line ending rewritten — the system\'s git on a Mac, into the staging folder', async () => {
  const calls = [];
  const run = async (cmd, args, o) => { calls.push([cmd, args, o.timeoutMs, o.env]); return 0; };
  assert.equal(await local.gitClone({ version: '0.4.0', stage: '/Users/a/DigitalOffice.unpacking-1-2', platform: 'darwin', run, env: { HOME: '/Users/a' } }), true);
  assert.deepEqual(calls[0].slice(0, 3), ['/usr/bin/git', ['-c', 'advice.detachedHead=false', '-c', 'credential.helper=', 'clone', '--progress',
    '--depth', '1', '--branch', 'v0.4.0', '--config', 'core.autocrlf=false', 'https://github.com/bina-solution/digital-office',
    '/Users/a/DigitalOffice.unpacking-1-2'], 20 * 60 * 1000]);
  // nothing asked in the middle of an install: no credential window, no prompt (the second reader)
  assert.equal(calls[0][3].GIT_TERMINAL_PROMPT, '0');
  assert.equal(calls[0][3].GCM_INTERACTIVE, 'never');
});

test('git says its progress at every percent: the bar moves with it, and a line is kept a tenth of the way and at the end', async () => {
  assert.deepEqual(local.gitProgress('Receiving objects:  45% (3605/8012), 11.20 MiB | 9.80 MiB/s'), { kind: 'Receiving objects', pct: 45 });
  assert.deepEqual(local.gitProgress('remote: Counting objects: 100% (8012/8012), done.'), { kind: 'Counting objects', pct: 100 });
  assert.equal(local.gitProgress("Cloning into 'DigitalOffice.unpacking-1-2'..."), null);
  const b = bench({ version: '0.4.0', tree: ['dgo'], clone: true });
  const inner = b.opts.cloneTree;
  b.opts.cloneTree = async (stage, lines) => {
    lines("Cloning into 'x'...");
    for (let n = 0; n <= 100; n += 1) lines(`Receiving objects: ${String(n).padStart(3)}% (${n * 80}/8012), ${(n / 4).toFixed(2)} MiB | 9.80 MiB/s${n === 100 ? ', done.' : ''}`);
    return inner(stage);
  };
  assert.equal((await local.install(b.opts)).ok, true);
  const shown = b.lines.filter((l) => /^Receiving objects/.test(l));
  assert.equal(shown.length, 11, shown.join('\n'));                               // 0, 10, … 90, 100
  assert.ok(b.lines.includes("Cloning into 'x'..."));
  const files = b.phases.filter(([p]) => p === 'files').map(([, pct]) => pct);
  assert.equal(Math.max(...files), 14);                                            // the files step's whole span, never past it
});

test('a clone whose git keeps no info/ folder (a hooks-only template) is a clone all the same: the mark is kept out of git status', async () => {
  const b = bench({ version: '0.4.0', tree: ['dgo'] });
  b.opts.cloneTree = async (stage) => { fs.mkdirSync(path.join(stage, '.git'), { recursive: true }); fs.writeFileSync(path.join(stage, 'dgo'), '#!/bin/bash\n'); return true; };
  assert.equal((await local.install(b.opts)).ok, true);
  assert.match(fs.readFileSync(path.join(b.dir, '.git', 'info', 'exclude'), 'utf8'), /^\.dgo-desktop\.json$/m);
});

test('Windows clones with Git for Windows when it is on the PATH, else with the office\'s Ubuntu — git put there when missing; a half clone never stays', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dgo-clone-test-'));
  const stage = path.join(root, 'DigitalOffice.unpacking-1-2');
  const env = { USERPROFILE: String.raw`C:\Users\a` };
  const winStage = String.raw`C:\Users\a\DigitalOffice.unpacking-1-2`;
  // Git for Windows on the PATH: it clones, natively
  let calls = [];
  const ok = async (cmd, args) => { calls.push([cmd, ...args]); return 0; };
  assert.equal(await local.gitClone({ version: '0.4.0', stage: winStage, platform: 'win32', env, run: ok,
    gitOnPath: () => String.raw`C:\Program Files\Git\cmd\git.exe` }), true);
  assert.deepEqual(calls.map((c) => [c[0], c[c.length - 1]]), [[String.raw`C:\Program Files\Git\cmd\git.exe`, winStage]]);
  // Git for Windows that failed is the answer: what stopped it (the network, the tag) would stop the distro's too
  calls = [];
  assert.equal(await local.gitClone({ version: '0.4.0', stage: winStage, platform: 'win32', env, run: async (cmd, args) => { calls.push([cmd, ...args]); return 128; },
    gitOnPath: () => String.raw`C:\Program Files\Git\cmd\git.exe` }), false);
  assert.deepEqual(calls.map((c) => c[0]), [String.raw`C:\Program Files\Git\cmd\git.exe`]);
  // no git on Windows: the distro's, in the folder's own parent (--cd takes the Windows path), the stage by its name,
  // under Linux's own limit — ending wsl.exe does not end the git inside it (the second reader)
  calls = [];
  assert.equal(await local.gitClone({ version: '0.4.0', stage: winStage, platform: 'win32', env, run: ok, gitOnPath: () => null }), true);
  assert.deepEqual(calls[0].slice(0, 11), ['wsl.exe', '-d', 'Ubuntu', '-u', 'root', '--cd', String.raw`C:\Users\a`, '--exec', 'timeout', '1200', 'git']);
  assert.equal(calls[0][calls[0].length - 1], 'DigitalOffice.unpacking-1-2');
  assert.ok(calls[0].includes('core.autocrlf=false'));
  // a clone that ran past its limit is not tried again, and git is not installed after it
  for (const late of [124, null]) {
    calls = [];
    assert.equal(await local.gitClone({ version: '0.4.0', stage: winStage, platform: 'win32', env, gitOnPath: () => null,
      run: async (cmd, args) => { calls.push([cmd, ...args]); return late; } }), false, String(late));
    assert.equal(calls.length, 1, String(late));
  }
  // the distro has no git: its clone fails, git is put there, the clone once more — and what a failed one left is gone
  calls = [];
  let clones = 0;
  const noGitYet = async (cmd, args) => {
    calls.push([cmd, ...args]);
    if (args.includes('git') && args.includes('clone')) {
      clones += 1;
      fs.mkdirSync(stage, { recursive: true }); fs.writeFileSync(path.join(stage, 'half'), 'x');
      if (clones === 1) return 1;
      assert.deepEqual(fs.readdirSync(stage), ['half'], 'the second clone starts from an empty folder');
      return 0;
    }
    return 0;
  };
  assert.equal(await local.gitClone({ version: '0.4.0', stage, platform: 'win32', env, run: noGitYet, gitOnPath: () => null }), true);
  assert.equal(clones, 2);
  assert.ok(calls.some((c) => c.includes('sh') && /apt-get install -y -qq git/.test(c[c.length - 1])), 'git put into the distro');
  // and when no git can at all: false, and nothing of the stage left for the archive to meet
  const never = async (cmd, args) => { if (args.includes('clone')) { fs.mkdirSync(stage, { recursive: true }); fs.writeFileSync(path.join(stage, 'half'), 'x'); return 128; } return 0; };
  assert.equal(await local.gitClone({ version: '0.4.0', stage, platform: 'win32', env, run: never, gitOnPath: () => null }), false);
  assert.equal(fs.existsSync(stage), false);
  fs.rmSync(root, { recursive: true, force: true });
});

// ── THE `dgo` ON THIS COMPUTER (the owner's report, item 7): on Windows the office's dgo.cmd — no dgo.exe is built ──
test('findDgo on Windows finds dgo.cmd — $DGO_BIN, the checkout $DGO_ROOT names, the PATH — never a dgo.exe, never a name cmd reads as more', () => {
  const files = new Set([String.raw`C:\Users\a\MyDGO\dgo.cmd`, String.raw`C:\tools\dgo.cmd`, String.raw`C:\bin\dgo.exe`]);
  const isFile = (p) => files.has(p);
  assert.equal(local.findDgo({ DGO_ROOT: String.raw`C:\Users\a\MyDGO` }, 'win32', isFile), String.raw`C:\Users\a\MyDGO\dgo.cmd`);
  assert.equal(local.findDgo({ PATH: String.raw`C:\bin;C:\tools` }, 'win32', isFile), String.raw`C:\tools\dgo.cmd`);
  assert.equal(local.findDgo({ PATH: String.raw`C:\bin` }, 'win32', isFile), null);                  // a dgo.exe is not the office's
  files.add(String.raw`C:\100%\dgo.cmd`);
  assert.equal(local.findDgo({ PATH: String.raw`C:\100%` }, 'win32', isFile), null);
  // a PATH entry in quotes is its folder; a relative one names another folder for every process — never taken
  assert.equal(local.findDgo({ PATH: String.raw`"C:\tools"` }, 'win32', isFile), String.raw`C:\tools\dgo.cmd`);
  files.add('tools\\dgo.cmd'); files.add('.\\dgo.cmd');
  assert.equal(local.findDgo({ PATH: String.raw`tools;.` }, 'win32', isFile), null);
  assert.deepEqual(local.pathDirs({ PATH: '/usr/bin:bin:.:/opt/x' }, 'linux'), ['/usr/bin', '/opt/x']);
  // elsewhere: the build in the checkout, and the folders a shell adds
  assert.equal(local.findDgo({ DGO_ROOT: '/home/a/dgo' }, 'linux', (p) => p === '/home/a/dgo/packaging/dgo/dgo'), '/home/a/dgo/packaging/dgo/dgo');
  assert.equal(local.findDgo({ HOME: '/Users/a' }, 'darwin', (p) => p === '/opt/homebrew/bin/dgo'), '/opt/homebrew/bin/dgo');
});

test('…and runs it as Windows runs a batch file: cmd.exe, from the user\'s own folder — «Start», «Turn off» and the account alike', async () => {
  const calls = [];
  const run = async (cmd, args, o) => { calls.push([cmd, args, o.cwd, o.verbatim]); o.onLine && o.onLine('[dgo] the console answers — ready'); return 0; };
  const env = { USERPROFILE: String.raw`C:\Users\a`, ComSpec: String.raw`C:\Windows\System32\cmd.exe` };
  const dgo = String.raw`C:\Users\a\MyDGO\dgo.cmd`;
  assert.equal(await local.start(dgo, () => {}, { platform: 'win32', run, env }), 0);
  assert.deepEqual(calls[0], [env.ComSpec, ['/d', '/s', '/c', `""${dgo}" run"`], env.USERPROFILE, true]);
  await local.verb({ dgo }, ['stop'], { platform: 'win32', run, env });
  assert.deepEqual(calls[1].slice(0, 2), [env.ComSpec, ['/d', '/s', '/c', `""${dgo}" stop"`]]);
  // a dgo that is a program runs as itself
  await local.start('/usr/local/bin/dgo', () => {}, { platform: 'darwin', run, env: {} });
  assert.deepEqual(calls[2].slice(0, 2), ['/usr/local/bin/dgo', ['run']]);
});

// ── THE FIRST SCREEN ON WINDOWS TELLS THE TRUTH (DGO-3530): WSL as asked, a folder outside OneDrive ─────────────────
test('WSL as the first screen tells it: checking, silent, none, no Ubuntu, the app\'s Ubuntu, the person\'s own', () => {
  assert.deepEqual(local.wslCheck(null), { state: 'checking', ok: undefined });
  assert.deepEqual(local.wslCheck({ wsl: false, distro: false, answered: false }), { state: 'silent', ok: undefined });
  assert.deepEqual(local.wslCheck({ wsl: false, distro: false, answered: true }), { state: 'none', ok: undefined });
  assert.deepEqual(local.wslCheck({ wsl: true, distro: false, answered: true }), { state: 'noDistro', ok: undefined });
  assert.deepEqual(local.wslCheck({ wsl: true, distro: true, answered: true }, true), { state: 'ours', ok: true });
  assert.deepEqual(local.wslCheck({ wsl: true, distro: true, answered: true }, false), { state: 'theirs', ok: true });
  const base = { release: '10.0.26200', cpus: [{ model: 'Intel' }], home: String.raw`C:\Users\a`, exists: () => true,
    statfs: fakeFs(851 * GB), totalmem: 24 * 2 ** 30, platform: 'win32' };
  const c = local.checks({ ...base, dir: String.raw`C:\Users\a\DigitalOffice`, env: {}, wsl: { wsl: false, distro: false, answered: true } });
  assert.deepEqual(c.checks.wsl, { state: 'none', ok: undefined });
  assert.equal(c.canInstall, true, 'no WSL never stops an install: the install installs it');
  assert.equal(local.checks({ ...base, platform: 'darwin', dir: '/Users/a/DigitalOffice', home: '/Users/a' }).checks.wsl, undefined);
});

test('a folder inside OneDrive is no place for the office: said on the first screen, and the install refuses it', async () => {
  const env = { OneDrive: String.raw`C:\Users\a\OneDrive`, OneDriveCommercial: String.raw`C:\Users\a\OneDrive - Bina` };
  for (const d of [String.raw`C:\Users\a\OneDrive\Desktop\MyDGO`, String.raw`c:\users\a\onedrive - bina\DigitalOffice`,
    String.raw`D:\Sync\OneDrive\x`]) assert.equal(local.inOneDrive(d, { env, platform: 'win32' }), true, d);
  for (const d of [String.raw`C:\Users\a\DigitalOffice`, String.raw`C:\Users\a\OneDriveBackup\x`, String.raw`C:\MyDGO`]) {
    assert.equal(local.inOneDrive(d, { env, platform: 'win32' }), false, d);
  }
  assert.equal(local.inOneDrive('/Users/a/OneDrive/x', { env, platform: 'darwin' }), false);
  const dir = String.raw`C:\Users\a\OneDrive\DigitalOffice`;
  const c = local.checks({ platform: 'win32', dir, env, home: String.raw`C:\Users\a`, exists: () => true,
    statfs: fakeFs(851 * GB), totalmem: 24 * 2 ** 30, release: '10.0', cpus: [] });
  assert.deepEqual(c.checks.folder, { value: dir, ok: false, why: 'oneDrive' });
  assert.equal(c.canInstall, false);
  const b = winBench();
  b.opts.check = (o) => local.checks({ ...o, dir, env, home: String.raw`C:\Users\a`, exists: () => true, statfs: fakeFs(851 * GB),
    totalmem: 24 * 2 ** 30, release: '10.0', cpus: [] });
  const r = await local.install(b.opts);
  assert.equal(r.ok, false);
  assert.match(r.reason, /inside OneDrive/);
  assert.ok(!b.calls.some((c2) => ['prompt', 'fetch', 'clone', 'cmd'].includes(c2[0])), 'nothing done for a folder in OneDrive');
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

// ── WHERE THE OFFICE IS (v04b-003): the office's own record, read by the app ─────────────────────────────────────────
const winEnv = { USERPROFILE: 'C:\\Users\\a', HOME: '/c/Users/a', ComSpec: 'C:\\Windows\\System32\\cmd.exe' };
const readPaths = [];           // every file a test's `read` was asked for: asserted outside it (recorded() takes a throw as «no record»)
const rec = (o) => async (f) => { readPaths.push(f); return JSON.stringify(o); };
const only = (...files) => async (p) => files.includes(p);

test("the record is in the user's profile: USERPROFILE on Windows (a shell's HOME is not it), HOME elsewhere", () => {
  assert.equal(local.recordFile(winEnv, 'win32'), 'C:\\Users\\a\\.dgo\\office.json');
  assert.equal(local.recordFile({ HOME: '/home/a' }, 'linux'), '/home/a/.dgo/office.json');
  assert.equal(local.recordFile({ HOME: '/Users/a' }, 'darwin'), '/Users/a/.dgo/office.json');
});

test('a recorded office on Windows: its folder, and dgo.cmd there (bbox.cmd where a version has no dgo.cmd yet)', async () => {
  const dir = 'C:\\Users\\a\\Desktop\\MyDGO';
  assert.deepEqual(await local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir }), exists: only(`${dir}\\dgo.cmd`, `${dir}\\bbox.cmd`) }),
    { dir, entry: `${dir}\\dgo.cmd` });
  assert.deepEqual(await local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir }), exists: only(`${dir}\\bbox.cmd`) }),
    { dir, entry: `${dir}\\bbox.cmd` });
  assert.deepEqual([...new Set(readPaths)], ['C:\\Users\\a\\.dgo\\office.json']);   // the one file it reads
});

test('a moved office is entered through the folder on C: it came from; without that, through its own on WSL', async () => {
  const dir = '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO', from = 'C:\\Users\\a\\Desktop\\MyDGO';
  const asked = [];
  const both = async (p) => { asked.push(p); return true; };
  assert.deepEqual(await local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir, from }), exists: both }),
    { dir, entry: `${from}\\dgo.cmd` });
  assert.deepEqual(asked, [`${from}\\dgo.cmd`]);                     // WSL's disk was never asked: nothing woke the distro
  assert.deepEqual(await local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir, from }), exists: only(`${dir}\\dgo.cmd`) }),
    { dir, entry: `${dir}\\dgo.cmd` });
});

test('no record, a torn one, a folder that is gone, a name cmd would read as more than a name: no office', async () => {
  const none = { env: winEnv, platform: 'win32', exists: async () => true };
  assert.equal(await local.recorded({ ...none, read: async () => { throw new Error('ENOENT'); } }), null);
  assert.equal(await local.recorded({ ...none, read: async () => '{"dir":' }), null);
  assert.equal(await local.recorded({ ...none, read: rec({ dir: 'MyDGO' }) }), null);                  // not a whole path
  assert.equal(await local.recorded({ ...none, read: rec({ dir: 'C:\\a\\%TEMP%\\office' }) }), null);
  assert.equal(await local.recorded({ ...none, read: rec({ dir: 'C:\\a\\MyDGO' }), exists: async () => false }), null);
  assert.equal(await local.recorded({ ...none, read: rec([]) }), null);
});

test("the record may name only the person's own folders: the profile, a WSL distro's disk — never another computer's share (DGO-2843 H1)", async () => {
  const W = { env: winEnv, platform: 'win32' };
  for (const ok of ['C:\\Users\\a\\Desktop\\MyDGO', 'c:\\users\\A\\DigitalOffice', '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO',
    '\\\\wsl$\\Ubuntu-24.04\\home\\a\\office']) assert.equal(local.trustedPlace(ok, W), true, ok);
  for (const bad of ['\\\\evil.example\\share\\office', '\\\\192.168.1.9\\c$\\office', '\\\\?\\C:\\Users\\a\\office', '\\\\.\\C:\\office',
    'C:\\Windows\\Temp\\office', 'D:\\office', 'C:\\Users\\ab\\office', 'C:\\Users\\a\\..\\b\\office', '\\\\wsl.localhost\\\\office', 'C:\\Users\\a'])
    assert.equal(local.trustedPlace(bad, W), false, bad);
  assert.equal(local.trustedPlace('C:\\Users\\a\\x', { env: {}, platform: 'win32' }), false);          // no profile: nothing
  assert.equal(local.trustedPlace('/home/a/office', { env: { HOME: '/home/a' }, platform: 'linux' }), true);
  for (const bad of ['/tmp/office', '/home/ab/office', '/home/a/../b/office', '/home/a'])
    assert.equal(local.trustedPlace(bad, { env: { HOME: '/home/a' }, platform: 'linux' }), false, bad);
  // a record that names a share, or a folder outside the profile, is no office at all — its entry is never asked for
  const asked = [];
  const any = async (p) => { asked.push(p); return true; };
  assert.equal(await local.recorded({ ...W, read: rec({ dir: '\\\\evil.example\\share\\office' }), exists: any }), null);
  assert.equal(await local.recorded({ ...W, read: rec({ dir: 'C:\\ProgramData\\office' }), exists: any }), null);
  // a moved office whose «from» is not the person's: entered through its own folder only
  const dir = '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO';
  assert.deepEqual(await local.recorded({ ...W, read: rec({ dir, from: '\\\\evil.example\\s\\o' }), exists: any }), { dir, entry: `${dir}\\dgo.cmd` });
  assert.ok(asked.every((p) => !p.startsWith('\\\\evil') && !p.startsWith('C:\\ProgramData')), asked.join(' '));
});

test("a folder on WSL that does not answer in time is taken at the record's word, asked once — the first screen never waits on the distro", async () => {
  const dir = '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO';
  const asked = [];
  const never = (p) => { asked.push(p); return new Promise(() => {}); };
  const t0 = Date.now();
  assert.deepEqual(await local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir }), exists: never, waitMs: 30 }),
    { dir, entry: `${dir}\\dgo.cmd`, guessed: true });                // a guess: the app never pins on it (DGO-2843)
  assert.ok(Date.now() - t0 < 1500);
  assert.deepEqual(asked, [`${dir}\\dgo.cmd`]);                      // not asked again for bbox.cmd: one wait, not two
});

// ── A FOLDER THAT NEVER ANSWERS (DGO-3690): \\wsl.localhost\… while the WSL machine is frozen ────────────────────────
test('…and is asked ONCE however often the record is read: a question in the air is shared, and a later caller hears «late» at once', async () => {
  const dir = '\\\\wsl.localhost\\Ubuntu\\home\\b\\MyDGO';
  const asked = [];
  const never = (p) => { asked.push(p); return new Promise(() => {}); };
  const read = (waitMs = 40) => local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir }), exists: never, waitMs });
  for (let i = 0; i < 6; i += 1) assert.equal((await read()).guessed, true);
  assert.deepEqual(asked, [`${dir}\\dgo.cmd`]);                      // six readings, one question
  // a later reader waits only what is left of ITS wait since the question was asked, never a whole wait of its own:
  // asked 540 ms and more ago with a wait of 1 s, it waits the 460 ms left (a bound a loaded machine keeps, not «30 ms»)
  await new Promise((r) => setTimeout(r, 500));
  const t0 = Date.now();
  assert.equal((await read(1000)).guessed, true);
  const took = Date.now() - t0;
  assert.ok(took < 900, `the wait is counted from the question, not from this reader: ${took} ms`);
  assert.deepEqual(asked, [`${dir}\\dgo.cmd`]);
});

test('a folder that answers again is asked again: the shared question ends with its answer', async () => {
  const dir = '\\\\wsl.localhost\\Ubuntu\\home\\c\\MyDGO';
  let answers = 0;
  const slow = (p) => new Promise((r) => setTimeout(() => { answers += 1; r(p.endsWith('dgo.cmd')); }, 60));
  const read = (waitMs) => local.recorded({ env: winEnv, platform: 'win32', read: rec({ dir }), exists: slow, waitMs });
  assert.equal((await read(20)).guessed, true);                      // late the first time
  await new Promise((r) => setTimeout(r, 80));                       // …the folder answers meanwhile
  assert.deepEqual(await read(500), { dir, entry: `${dir}\\dgo.cmd` });   // …and the next reading asks anew, and is answered
  assert.equal(answers, 2);
});

test("six readings of a record whose folder never answers leave Node's file threads free: a file is still read", { skip: process.platform === 'win32' }, async () => {
  // a real question that never returns, on a real pool thread: opening a FIFO nobody writes to. Four of them held all
  // four of libuv's threads, and nothing in the app could read a file — its own screens among them.
  const { mkdtempSync, rmSync, openSync, closeSync } = await import('node:fs');
  const { open, readFile } = await import('node:fs/promises');
  const { execFileSync } = await import('node:child_process');
  const { tmpdir } = await import('node:os');
  const tmp = mkdtempSync(`${tmpdir()}/dgo-3690-`);
  const fifo = `${tmp}/never`;
  execFileSync('mkfifo', [fifo]);
  const opened = [];
  const hung = () => { const p = open(fifo, 'r').then((h) => { h.close(); return true; }); opened.push(p); return p; };
  try {
    const env = { HOME: '/home/a' };
    const read = async () => '{"dir":"/home/a/office"}';
    for (let i = 0; i < 6; i += 1) assert.equal((await local.recorded({ env, platform: 'linux', read, exists: hung, waitMs: 30 })).guessed, true);
    assert.equal(opened.length, 1, 'one question on one thread');
    const late = Symbol('starved');
    const got = await Promise.race([readFile(new URL(import.meta.url)), new Promise((r) => setTimeout(() => r(late), 2000))]);
    assert.notEqual(got, late, 'a file is read while the folder is silent');
  } finally {
    const w = openSync(fifo, 'r+');                                   // a writer: every waiting open returns
    await Promise.allSettled(opened);
    closeSync(w);
    rmSync(tmp, { recursive: true, force: true });
  }
});

test("whether a folder holds an office the app installed, asked off the main thread: its mark and its command — and «no» from a folder that does not answer", async () => {
  const { mkdtempSync, rmSync, writeFileSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const tmp = mkdtempSync(`${tmpdir()}/dgo-3690-`);
  try {
    assert.equal(await local.installedAtSoon(tmp), false);            // an empty folder
    writeFileSync(`${tmp}/${local.MARK}`, '{}');
    assert.equal(await local.installedAtSoon(tmp), false);            // the mark alone
    writeFileSync(`${tmp}/dgo`, '');
    assert.equal(await local.installedAtSoon(tmp), true);
    assert.equal(local.installedAt(tmp), true);                       // the same answer as the synchronous question
  } finally { rmSync(tmp, { recursive: true, force: true }); }
  assert.equal(await local.installedAtSoon(''), false);
  let asks = 0;
  const never = () => { asks += 1; return new Promise(() => {}); };
  const t0 = Date.now();
  for (let i = 0; i < 5; i += 1) assert.equal(await local.installedAtSoon('\\\\wsl.localhost\\Ubuntu\\x', { waitMs: 30, holds: never }), false);
  assert.ok(Date.now() - t0 < 1000);
  assert.equal(asks, 1);
});

test("a folder the caller says not to ask is not asked for its room: the record's folder — the room said is the user's own disk's", () => {
  const seen = [];
  const statfs = (p) => { seen.push(p); return { bavail: 100, bsize: 2 ** 30 }; };
  const exists = (p) => { seen.push(p); return true; };
  const c = local.checks({ platform: 'linux', dir: '/home/a/office', home: '/home/a', statfs, exists, asks: false,
    totalmem: 16 * 2 ** 30, release: '6.1', cpus: [{ model: 'x' }], macTools: true });
  assert.deepEqual(seen, ['/home/a']);
  assert.equal(c.checks.folder.value, '~/office');                   // still named
  assert.equal(local.mayNotAnswer('\\\\wsl.localhost\\Ubuntu\\home\\a'), true);
  assert.equal(local.mayNotAnswer('\\\\wsl$\\Ubuntu\\home\\a'), true);
  assert.equal(local.mayNotAnswer('//wsl.localhost/Ubuntu/home/a'), true);     // Windows reads this as the same share
  assert.equal(local.mayNotAnswer('C:\\Users\\a\\DigitalOffice'), false);
  assert.equal(local.mayNotAnswer('/home/a/office'), false);
});

test('a folder that answers after the wait is still heard: «no» for now, then the caller is told what it said', async () => {
  const dir = '\\\\wsl.localhost\\Ubuntu\\home\\late\\MyDGO';
  const slow = () => new Promise((r) => setTimeout(() => r(true), 80));       // a distro that takes longer than the wait to wake
  const heard = [];
  assert.equal(await local.installedAtSoon(dir, { waitMs: 10, holds: slow, onLate: (there) => heard.push(there) }), false);
  assert.deepEqual(heard, []);
  await new Promise((r) => setTimeout(r, 250));
  assert.deepEqual(heard, [true]);
  // one that answers in time tells nobody twice
  const quick = () => Promise.resolve(true);
  assert.equal(await local.installedAtSoon(`${dir}2`, { waitMs: 500, holds: quick, onLate: (there) => heard.push(there) }), true);
  await new Promise((r) => setTimeout(r, 30));
  assert.deepEqual(heard, [true]);
});

test('is anything there, asked without waiting for ever: yes, no, or «late» — which is not «no»', async () => {
  const { mkdtempSync, rmSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const tmp = mkdtempSync(`${tmpdir()}/dgo-there-`);
  try {
    assert.equal(await local.thereSoon(tmp), true);
    assert.equal(await local.thereSoon(`${tmp}/gone`), false);       // a distro that was removed: the record names nothing
  } finally { rmSync(tmp, { recursive: true, force: true }); }
  assert.equal(await local.thereSoon(''), false);
  const never = () => new Promise(() => {});
  assert.equal(await local.thereSoon('\\\\wsl.localhost\\Ubuntu\\frozen', { waitMs: 20, there: never }), null);
});

test('elsewhere the record names the script: ./dgo run in its folder (./bbox where that is the name)', async () => {
  const env = { HOME: '/home/a' };
  const read = async (f) => { assert.equal(f, '/home/a/.dgo/office.json'); return '{"dir":"/home/a/office"}'; };
  const o = await local.recorded({ env, platform: 'linux', read, exists: only('/home/a/office/dgo') });
  assert.deepEqual(o, { dir: '/home/a/office', entry: '/home/a/office/dgo' });
  const calls = [];
  const run = async (cmd, args, opts) => { calls.push([cmd, args, opts.cwd, !!opts.verbatim]); return 0; };
  assert.equal(await local.startOffice(o, () => {}, { platform: 'linux', run, env }), 0);
  assert.deepEqual(calls, [['bash', ['./dgo', 'run'], '/home/a/office', false]]);
});

test('starting it on Windows: cmd.exe runs the batch file — the line in one more pair of quotes, never from a WSL folder', async () => {
  const calls = [];
  const run = async (cmd, args, opts) => { calls.push([cmd, args, opts.cwd, opts.verbatim]); return 3; };
  const office = { dir: '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO', entry: 'C:\\Users\\a\\My Office\\dgo.cmd' };
  assert.equal(await local.startOffice(office, () => {}, { platform: 'win32', run, env: winEnv }), 3);
  assert.deepEqual(calls, [['C:\\Windows\\System32\\cmd.exe', ['/d', '/s', '/c', '""C:\\Users\\a\\My Office\\dgo.cmd" run"'], 'C:\\Users\\a', true]]);
});

test('the room of an office on WSL\'s own disk is measured where the user\'s folder is: the question never starts the distro', () => {
  const asked = [], looked = [];
  const statfs = (p) => { asked.push(p); return { bavail: 30e9 / 4096, bsize: 4096 }; };
  // a folder that IS there, were it asked: only the guard keeps the question from it (a folder that is not there
  // would be measured at home either way, and this test would pass with no guard at all — the second reader)
  const exists = (p) => { looked.push(p); return true; };
  const base = { platform: 'win32', home: 'C:\\Users\\a', statfs, exists, totalmem: 16 * 2 ** 30, release: '10.0.26200', cpus: [{ model: 'Intel' }] };
  const c = local.checks({ ...base, dir: '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO' });
  assert.deepEqual(looked, []);                                       // WSL's disk was never asked whether it is there
  assert.deepEqual(asked, ['C:\\Users\\a']);
  assert.equal(c.checks.disk.value, '30 GB');
  assert.equal(c.checks.folder.value, '\\\\wsl.localhost\\Ubuntu\\home\\a\\MyDGO');
  asked.length = 0;
  local.checks({ ...base, dir: 'C:\\Users\\a\\Desktop\\MyDGO' });     // a folder on C: is asked, and measured where it is
  assert.deepEqual(looked, ['C:\\Users\\a\\Desktop\\MyDGO']);
  assert.deepEqual(asked, ['C:\\Users\\a\\Desktop\\MyDGO']);
});

// ── what the office uses (DGO-2799) ──────────────────────────────────────────────────────────────────────────────────
test("tasklist's row of the WSL machine is read as bytes, whatever the system's grouping mark; no row is no figure", () => {
  assert.equal(local.readTasklist(['"vmmemWSL","16068","Services","0","9,446,152 K"']), 9446152 * 1024);
  assert.equal(local.readTasklist(['"vmmemWSL.exe","16068","Services","0","9.446.152 K"']), 9446152 * 1024);
  assert.equal(local.readTasklist(['INFO: No tasks are running which match the specified criteria.']), null);
  assert.equal(local.readTasklist(['"vmmem","4","Services","0","1,000 K"', '"claude.exe","5","Console","1","2,000 K"']), null);
  assert.equal(local.readTasklist(['"vmmemWSL","16068","Services","0","N/A"']), null);
  assert.equal(local.readTasklist([]), null);
});

test('the machine as Windows counts it is asked of Windows only on Windows, and a tasklist that fails is no figure', async () => {
  const calls = [];
  const run = (rows, code = 0) => async (cmd, args, opts) => { calls.push([cmd, args]); rows.forEach(opts.onLine); return code; };
  assert.equal(await local.machineMemory({ platform: 'linux', run: run(['"vmmemWSL","1","Services","0","5 K"']) }), null);
  assert.equal(await local.machineMemory({ platform: 'darwin', run: run([]) }), null);
  assert.equal(calls.length, 0);
  const env = { SystemRoot: 'D:\\Win' };
  assert.equal(await local.machineMemory({ platform: 'win32', env, run: run(['"vmmemWSL","16068","Services","0","2,048 K"']) }), 2048 * 1024);
  assert.deepEqual(calls[0], ['D:\\Win\\System32\\tasklist.exe', ['/FI', 'IMAGENAME eq vmmemWSL', '/FO', 'CSV', '/NH']]);
  assert.equal(await local.machineMemory({ platform: 'win32', env, run: run(['"vmmemWSL","16068","Services","0","2,048 K"'], 1) }), null);
});

const OVERVIEW = JSON.stringify({
  generated_at: '2026-12-03T12:56:40+00:00',
  cpu: { cores: 6, percent: 42.8 },
  memory: { total: 12 * 2 ** 30, used: 9 * 2 ** 30, swap_total: 6 * 2 ** 30, swap_used: 5 * 2 ** 30 },
  containers: [
    { name: 'n8n', cpu_percent: 1.5, memory: { used: 216 * 2 ** 20 }, labels: { secret: 'never kept' } },
    { name: 'bina-claude-desktop', cpu_percent: 30, memory: { used: 3304 * 2 ** 20 } },
    { name: 'stopped', cpu_percent: 0, memory: { used: 0 } },
    { name: '', memory: { used: 5 } }, { memory: null }, null,
    { name: 'browser42-browser', cpu_percent: 4, memory: { used: 815 * 2 ** 20 } },
  ],
}, null, 1);

test("the office's account is read out of whatever the run printed: totals, and its services by memory, largest first", () => {
  const u = local.readUsage(`[dgo] the engine answers\n${OVERVIEW}\n[dgo] done\n`);
  assert.deepEqual(u.memory, { used: 9 * 2 ** 30, total: 12 * 2 ** 30 });
  assert.deepEqual(u.swap, { used: 5 * 2 ** 30, total: 6 * 2 ** 30 });
  assert.equal(u.cpu, 42.8);
  assert.equal(u.at, '2026-12-03T12:56:40+00:00');
  assert.deepEqual(u.apps.map((a) => a.name), ['bina-claude-desktop', 'browser42-browser', 'n8n']);   // no stopped, no nameless
  assert.equal(u.services, 3);
  assert.deepEqual(Object.keys(u.apps[0]).sort(), ['memory', 'name']);                                 // nothing else of a row is kept
  assert.deepEqual(Object.keys(u).sort(), ['apps', 'at', 'cpu', 'memory', 'services', 'swap']);
  // a NUL before the account's first line (wsl.exe says its own warnings in UTF-16) hides nothing
  assert.equal(local.readUsage(`wsl: a warning${String.fromCharCode(0)}\n${String.fromCharCode(0)}${OVERVIEW}`).services, 3);
  // a name longer than a screen row is cut at 60
  const long = JSON.stringify({ memory: { used: 1, total: 2 }, containers: [{ name: 'x'.repeat(90), memory: { used: 9 } }] });
  assert.equal(local.readUsage(long).apps[0].name.length, 60);
  // only a line that BEGINS with the brace opens the account: a brace inside another line does not
  assert.equal(local.readUsage(`[dgo] {not the account}\nstill not`), null);
  assert.equal(local.readUsage(OVERVIEW, { top: 2 }).apps.length, 2);
  assert.equal(local.readUsage(OVERVIEW, { top: 2 }).services, 3);                                     // the count is of all of them
});

test("what is not an account is not read as one: no JSON, half of it, or one with no memory in it", () => {
  assert.equal(local.readUsage(''), null);
  assert.equal(local.readUsage('[dgo] sites: the data move cannot say where its state is'), null);
  assert.equal(local.readUsage(OVERVIEW.slice(0, 200)), null);
  assert.equal(local.readUsage(JSON.stringify({ cpu: { percent: 3 }, containers: [] }, null, 1)), null);
  assert.equal(local.readUsage(JSON.stringify({ memory: { used: 5, total: 0 } }, null, 1)), null);
  assert.equal(local.readUsage(JSON.stringify({ memory: { used: -1, total: 10 } }, null, 1)), null);
  const bare = local.readUsage(JSON.stringify({ memory: { used: 5, total: 10 } }));                    // one line, no services, no cpu
  assert.deepEqual([bare.memory.used, bare.cpu, bare.services, bare.apps.length, bare.swap.total], [5, null, 0, 0, 0]);
});

test("the account is asked of the office by the way it is run from, and every way it can end has its word", async () => {
  const calls = [];
  const run = (text, code = 0) => async (cmd, args, opts) => {
    calls.push([cmd, args, opts.cwd, !!opts.verbatim, opts.timeoutMs]); text.split('\n').forEach(opts.onLine); return code;
  };
  const winEnv = { ComSpec: 'C:\\Windows\\System32\\cmd.exe', USERPROFILE: 'C:\\Users\\dana' };
  const win = await local.usage({ entry: 'C:\\Users\\dana\\Office\\dgo.cmd' }, { platform: 'win32', env: winEnv, run: run(OVERVIEW), timeoutMs: 9 });
  assert.equal(win.memory.total, 12 * 2 ** 30);
  assert.deepEqual(calls.pop(), ['C:\\Windows\\System32\\cmd.exe', ['/d', '/s', '/c', '""C:\\Users\\dana\\Office\\dgo.cmd" machine overview"'], 'C:\\Users\\dana', true, 9]);
  await local.usage({ entry: '/home/dana/office/dgo' }, { platform: 'linux', env: {}, run: run(OVERVIEW) });
  assert.deepEqual(calls.pop().slice(0, 4), ['bash', ['./dgo', 'machine', 'overview'], '/home/dana/office', false]);
  await local.usage({ dir: '/Users/dana/DigitalOffice' }, { platform: 'darwin', env: {}, run: run(OVERVIEW) });
  assert.deepEqual(calls.pop().slice(0, 3), ['bash', ['./bbox', 'machine', 'overview'], '/Users/dana/DigitalOffice']);
  await local.usage({ dgo: '/usr/local/bin/dgo' }, { platform: 'linux', env: {}, run: run(OVERVIEW) });
  assert.deepEqual(calls.pop().slice(0, 2), ['/usr/local/bin/dgo', ['machine', 'overview']]);
  assert.deepEqual(await local.usage(null, { run: run(OVERVIEW) }), { error: 'no-office' });
  assert.deepEqual(await local.usage({}, { run: run(OVERVIEW) }), { error: 'no-office' });
  assert.equal(calls.length, 0);                                                                       // nothing was run for no office
  assert.deepEqual(await local.usage({ dgo: 'dgo' }, { env: {}, run: run(OVERVIEW, null) }), { error: 'late' });       // ended by the limit: even a whole answer is not taken
  assert.deepEqual(await local.usage({ dgo: 'dgo' }, { env: {}, run: run('[dgo] refused', 1) }), { error: 'ended with 1' });
  assert.deepEqual(await local.usage({ dgo: 'dgo' }, { env: {}, run: run('nothing to read', 0) }), { error: 'unreadable' });
  assert.equal((await local.usage({ dgo: 'dgo' }, { env: {}, run: run(OVERVIEW, 1) })).cpu, 42.8);     // an account that came is an account
});

test('a run that passes its limit is ended and answers null at the limit — not when its last process lets go', async () => {
  const lines = [];
  const t0 = Date.now();
  // a real child that would run for a minute, printing one line first
  const code = await local.runLines(process.execPath, ['-e', "console.log('started'); setTimeout(() => {}, 60000)"],
    { onLine: (l) => lines.push(l), timeoutMs: 1500 });
  const took = Date.now() - t0;
  assert.equal(code, null);
  assert.ok(took >= 1400 && took < 10000, `ended after ${took} ms`);
  assert.deepEqual(lines, ['started']);
  // …and a run that ends by itself inside its limit answers its own exit code, once
  assert.equal(await local.runLines(process.execPath, ['-e', 'process.exit(3)'], { timeoutMs: 20000 }), 3);
  assert.equal(await local.runLines(process.execPath, ['-e', 'process.exit(0)']), 0);
});

test('a newer version: where «latest» leads, compared in semver order — a release beats its own pre-releases (DGO-2843)', () => {
  assert.equal(local.latestFrom('https://github.com/bina-solution/digital-office/releases/tag/v0.3.9'), '0.3.9');
  for (const bad of ['', null, 'https://github.com/x/releases/tag/android-0.2.164', 'https://github.com/x/releases/tag/v0.3.9-beta.1',
    'https://github.com/x/releases/tag/v0.3.9/../v9.9.9']) assert.equal(local.latestFrom(bad), '', String(bad));
  assert.equal(local.versionNewer('0.3.9', '0.3.8'), true);
  assert.equal(local.versionNewer('0.3.8', '0.3.8-hp.7'), true);          // the release of the number this build is a step to
  assert.equal(local.versionNewer('0.4.0', '0.3.99'), true);
  assert.equal(local.versionNewer('1.0.0', '0.99.99'), true);
  assert.equal(local.versionNewer('0.3.7', '0.3.8-hp.7'), false);          // an older release is never offered
  assert.equal(local.versionNewer('0.3.8', '0.3.8'), false);
  assert.equal(local.versionNewer('0.3.10', '0.3.9'), true);               // by number, not by letters
  assert.equal(local.versionNewer('nonsense', '0.3.8'), false);
  assert.equal(local.versionNewer('0.3.9', 'nonsense'), false);
  assert.match(local.LATEST_URL, /^https:\/\/github\.com\/bina-solution\/digital-office\/releases\/latest$/);
  assert.match(local.DOWNLOAD_PAGE, /^https:\/\//);
});

// ── WINDOWS INSTALLS ITS OFFICE (DGO-2843): WSL and «Ubuntu» through Windows' own prompt, then dgo.cmd ──────────────
function winBench({ distro = true, afterPrompt = true, promptCode = 0, prepLines = ['ok WSL metadata automount already enabled'], prepCode = 0,
  wslInitially = true, mayUse = true } = {}) {
  const b = bench();
  let asked = 0;
  b.made = 0;
  b.opts.platform = 'win32';
  b.opts.env = { USERPROFILE: String.raw`C:\Users\a`, ComSpec: String.raw`C:\Windows\System32\cmd.exe` };
  b.opts.wsl = async () => ({ wsl: asked ? true : wslInitially, distro: asked ? afterPrompt : distro });
  b.opts.getWsl = async (wslThere) => { asked += 1; b.calls.push(['prompt', wslThere]); return promptCode; };
  b.opts.mayUseDistro = async () => { b.calls.push(['asked to use the person\'s Ubuntu']); return mayUse; };
  b.opts.madeDistro = () => { b.made += 1; };
  const inner = b.opts.run;
  b.opts.run = async (cmd, args, o = {}) => {
    if (cmd.endsWith('cmd.exe') && /install windows/.test(args[3] || '')) {
      const first = !b.calls.some((c) => c[0] === 'cmd' && /install windows/.test(c[1]));
      b.calls.push(['cmd', args[3]]);
      if (!first && prepCode !== 3) { o.onLine('ok WSL metadata automount already enabled'); return 0; }   // the second run, after WSL started again
      for (const l of prepLines) o.onLine(l);
      return prepCode;
    }
    if (cmd.endsWith('cmd.exe')) { b.calls.push(['cmd', args[3]]); for (const l of ['[bbox] compiled: 37 services', '[bbox] the console answers — ready']) o.onLine(l); return 0; }
    if (cmd === 'wsl.exe') { b.calls.push(['wsl', ...args]); return 0; }
    return inner(cmd, args, o);
  };
  return b;
}

test('Windows: with WSL and Ubuntu there, the tree, then the office\'s own `dgo.cmd install windows` and `dgo.cmd run`', async () => {
  const b = winBench();
  const r = await local.install(b.opts);
  assert.equal(r.ok, true, JSON.stringify(r));
  const cmds = b.calls.filter((c) => c[0] === 'cmd').map((c) => c[1]);
  assert.deepEqual(cmds, [`""${path.win32.join(b.dir, 'dgo.cmd')}" install windows"`, `""${path.win32.join(b.dir, 'dgo.cmd')}" run"`]);
  assert.ok(!b.calls.some((c) => c[0] === 'prompt'), 'no administrator prompt when WSL is there');
});

test('Windows: no WSL — Windows is asked, once; a restart it needs is said, a «no» is said as a «no», nothing downloaded', async () => {
  const restart = winBench({ distro: false, afterPrompt: false, wslInitially: false });
  const r = await local.install(restart.opts);
  assert.equal(r.ok, false);
  assert.match(r.reason, /restart/i);
  // a restart is a step of the install, not its stop (DGO-3530): said so to the screen, and never as a ✗ line
  assert.equal(r.restart, true);
  assert.ok(!restart.lines.some((l) => l.startsWith('✗')), restart.lines.join('\n'));
  assert.deepEqual(restart.calls.filter((c) => c[0] === 'prompt'), [['prompt', false]]);
  assert.ok(!restart.calls.some((c) => c[0] === 'fetch'), 'nothing downloaded before WSL is there');
  assert.equal(restart.made, 1, 'the distro Windows installs is the app\'s own, after the restart too');
  const refused = winBench({ distro: false, afterPrompt: false, wslInitially: false, promptCode: local.REFUSED });
  const rr = await local.install(refused.opts);
  assert.match(rr.reason, /refused|did not open/);
  assert.equal(refused.made, 0);
  const got = winBench({ distro: false, afterPrompt: true, wslInitially: false });
  assert.equal((await local.install(got.opts)).ok, true);
});

test('Windows: WSL there, no Ubuntu — installed for the person, never elevated; an Ubuntu of their own is used only with their yes', async () => {
  const b = winBench({ distro: false, afterPrompt: true, wslInitially: true });
  assert.equal((await local.install(b.opts)).ok, true);
  assert.deepEqual(b.calls.filter((c) => c[0] === 'prompt'), [['prompt', true]]);         // wslThere: no administrator
  assert.ok(!b.calls.some((c) => c[0] === 'asked to use the person\'s Ubuntu'));          // the app made it
  const theirs = winBench({ distro: true, mayUse: false });
  const r = await local.install(theirs.opts);
  assert.equal(r.ok, false);
  assert.match(r.reason, /its own Ubuntu/);
  assert.ok(!theirs.calls.some((c) => c[0] === 'fetch' || c[0] === 'cmd'), 'nothing done to a distro the person did not give');
});

test('Windows: when the preparation changed WSL\'s settings, WSL starts again and the preparation runs once more', async () => {
  const b = winBench({ prepLines: ['! WSL metadata was just enabled: run wsl --shutdown, then this again'], prepCode: 1 });
  const r = await local.install(b.opts);
  assert.equal(r.ok, true, JSON.stringify(r));
  // the office's distro alone starts again — never every distro of the computer (Docker Desktop's, a terminal)
  assert.ok(b.calls.some((c) => c[0] === 'wsl' && c[1] === '--terminate' && c[2] === 'Ubuntu'));
  assert.ok(!b.calls.some((c) => c[0] === 'wsl' && c[1] === '--shutdown'));
  assert.equal(b.calls.filter((c) => c[0] === 'cmd' && /install windows/.test(c[1])).length, 2);
  const broken = winBench({ prepLines: ['✗ docker did not install'], prepCode: 3 });
  assert.match((await local.install(broken.opts)).reason, /install windows ended with 3/);
});

test('WSL as wsl.exe says it: a list that names Ubuntu; no distros at all; no WSL at all', async () => {
  const say = (code, lines) => async (_c, _a, o) => { for (const l of lines) o.onLine(l); return code; };
  assert.deepEqual(await local.wslState({ run: say(0, ['docker-desktop', 'Ubuntu']) }), { wsl: true, distro: true, answered: true });
  assert.deepEqual(await local.wslState({ run: say(0, ['U\u0000b\u0000u\u0000n\u0000t\u0000u\u0000']) }), { wsl: true, distro: true, answered: true });
  assert.deepEqual(await local.wslState({ run: say(0, ['Ubuntu-24.04']) }), { wsl: true, distro: false, answered: true });
  assert.deepEqual(await local.wslState({ run: say(1, ['Windows Subsystem for Linux has no installed distributions.']) }), { wsl: true, distro: false, answered: true });
  assert.deepEqual(await local.wslState({ run: say(-1, ['spawn wsl.exe ENOENT']) }), { wsl: false, distro: false, answered: true });
  assert.deepEqual(await local.wslState({ run: say(1, ['The Windows Subsystem for Linux is not installed. You can install by running wsl.exe --install.']) }), { wsl: false, distro: false, answered: true });
  // a WSL that did not answer is no answer — never «not installed», which would ask for an administrator over it
  assert.deepEqual(await local.wslState({ run: say(null, []) }), { wsl: false, distro: false, answered: false });
  assert.deepEqual(await local.wslState({ run: say(1, ['Wsl/Service/0x8007274c']) }), { wsl: false, distro: false, answered: false });
});

test('Windows: a WSL that does not answer changes nothing and asks nobody', async () => {
  const b = winBench();
  b.opts.wsl = async () => ({ wsl: false, distro: false, answered: false });
  const r = await local.install(b.opts);
  assert.match(r.reason, /did not answer/);
  assert.ok(!b.calls.some((c) => c[0] === 'prompt' || c[0] === 'fetch' || c[0] === 'cmd'));
  assert.equal(b.made, 0);
});

test('an office verb is the app\'s own plain words, through cmd.exe on Windows', async () => {
  const calls = [];
  const run = async (cmd, args, o) => { calls.push([cmd, args, o.cwd, o.verbatim]); return 0; };
  await local.officeVerb(String.raw`C:\Users\a\DigitalOffice`, ['stop'], { platform: 'win32', run, env: { USERPROFILE: String.raw`C:\Users\a` } });
  assert.deepEqual(calls[0], ['cmd.exe', ['/d', '/s', '/c', String.raw`""C:\Users\a\DigitalOffice\dgo.cmd" stop"`], String.raw`C:\Users\a`, true]);
  assert.equal(await local.officeVerb(String.raw`C:\x`, ['run & calc'], { platform: 'win32', run }), undefined);
  assert.equal(calls.length, 1);
});
