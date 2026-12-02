// The office on this computer: whether it answers, whether it is installed, and starting it through the platform's
// own `dgo` (packaging/dgo), which hands `run` to bbox — bbox.cmd into the project's WSL engine on Windows, the Lima
// engine on a Mac, the service on Linux. The engine is its own service: closing the app never stops the office.
'use strict';
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const https = require('node:https');
const { candidates, PROBE_PATH, readProbe } = require('./offices');

// this computer's office: where the address «localhost» leads, by the one rule every typed address follows. On a Mac
// the office's edge is on :8080 — an unprivileged process cannot bind :80 there (packaging/macos.md) — so the app
// asked :80 and never saw the office it had installed (v04b-003, DGO-2510).
const originFor = (platform) => candidates(platform === 'darwin' ? 'localhost:8080' : 'localhost')[0];
const ORIGIN = originFor(process.platform);
// Where the app sends a person it cannot install for yet (Windows and Linux, until their rounds of DGO-2510).
const INSTALL_URL = 'https://digital-office.co.il/docs/';
// The office's public code, by version: the tree the app installs is the tag of its own version.
const PUBLIC_REPO = 'bina-solution/digital-office';
const treeUrl = (version) => `https://github.com/${PUBLIC_REPO}/archive/refs/tags/v${version}.tar.gz`;
// What the app writes into a folder it installed, and finds again: which version, when, from where.
const MARK = '.dgo-desktop.json';
// The least a computer needs to install: the guest takes 5 GiB of memory on a Mac of 8 GiB or less (engine.sh vm_mem),
// so 8 GiB is the floor (README: «An 8 GB Apple Silicon Mac runs a local office»), and its disk grows to ~25 GB.
const NEED = { diskBytes: 20e9, memBytes: 8 * 2 ** 30 - 2 ** 29 };

/**
 * Whether the office here answers: its console's own record, or the sign-in's redirect in front of it — read as every
 * typed address is (offices.js readProbe). `ask` is main.js's. Any answer under 500 used to count, so a computer with
 * another web server on port 80 was told «the office is running on this computer» and offered «Open»: the first
 * installers' proof on a clean Windows machine showed exactly that (v0.3.5, 2026-11-24, DGO-2188).
 */
async function running(ask) {
  const r = await ask(`${ORIGIN}${PROBE_PATH}`);
  return readProbe(ORIGIN, r || {}).kind !== 'not-office';
}

/**
 * After `dgo run` ended well: whether the office answers AS an office, asked every `gapMs` and `tries` times at most.
 * Its edge is up seconds before its console and its sign-in are, and what it answers until then (a 404) is no office
 * to running() — so «starting» has to last until it is one, or the button comes back over an office that is coming up
 * and a second press runs `dgo run` again (the second reader of running()'s reading, 2026-11-24).
 */
async function comesUp(ask, { tries = 30, gapMs = 2000, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
  for (let i = 0; i < tries; i++) {
    if (await running(ask)) return true;
    if (i < tries - 1) await sleep(gapMs);
  }
  return false;
}

/**
 * The `dgo` this computer has: $DGO_BIN, then $DGO_ROOT's build, then the PATH — and the folders a shell adds but an
 * app started from the Dock or Finder never gets (its PATH is /usr/bin:/bin:/usr/sbin:/sbin).
 */
function findDgo(env = process.env, platform = process.platform) {
  const exe = platform === 'win32' ? 'dgo.exe' : 'dgo';
  const home = env.HOME || env.USERPROFILE || '';
  const shellDirs = platform === 'win32' ? [] : ['/usr/local/bin', '/opt/homebrew/bin', home && path.join(home, '.local', 'bin')];
  const tries = [env.DGO_BIN, env.DGO_ROOT && path.join(env.DGO_ROOT, 'packaging', 'dgo', exe),
    ...[...String(env.PATH || '').split(path.delimiter), ...shellDirs].filter(Boolean).map((d) => path.join(d, exe))];
  return tries.find((p) => p && fs.existsSync(p) && fs.statSync(p).isFile()) || null;
}

/** `dgo run`, its lines handed to onLine as they come (colour codes taken off); resolves with its exit code. */
function start(dgo, onLine) {
  return new Promise((resolve) => {
    const child = spawn(dgo, ['run'], { windowsHide: true, env: process.env });
    let rest = '';
    const take = (chunk) => {
      const text = rest + chunk.toString('utf8');
      const parts = text.split(/\r?\n/);
      rest = parts.pop();
      for (const line of parts) if (line.trim()) onLine(line.replace(/\x1b\[[0-9;]*[A-Za-z]/g, ''));
    };
    child.stdout.on('data', take);
    child.stderr.on('data', take);
    child.on('error', (e) => { onLine(String(e.message)); resolve(-1); });
    child.on('close', (code) => { if (rest.trim()) onLine(rest); resolve(code); });
  });
}

// ── THE INSTALL (DGO-2510) ───────────────────────────────────────────────────────────────────────────────────────────
// The app installs the office itself: the public tree of its own version, unpacked into one folder, and `./bbox run`
// there. On a Mac that run fetches its pinned Lima engine and hands every verb into the guest (no Docker Desktop, no
// Homebrew; bash, curl and tar are the system's own); with no .env it makes a local office on :8080. One thing the
// host does need: engine.sh calls /usr/bin/python3, which on a Mac without Apple's command line tools is only a stub
// that asks to install them (the second reader, 2026-11-25) — so the check asks macOS for them first, once.
// Windows (WSL, an admin prompt and a restart) and Linux (Docker, a system prompt) are later rounds.
const SUPPORTED = new Set(['darwin']);

/** Whether this Mac has Apple's command line tools (the real /usr/bin/python3); true on any other system. */
function hasMacTools({ platform = process.platform, probe = () => require('node:child_process')
  .spawnSync('/usr/bin/xcode-select', ['-p'], { stdio: 'ignore', timeout: 5000 }).status === 0 } = {}) {
  if (platform !== 'darwin') return true;
  try { return probe(); } catch { return false; }
}

/** The folder the office lives in: ~/DigitalOffice, or $DGO_OFFICE_DIR. */
function officeDir(env = process.env) {
  return env.DGO_OFFICE_DIR || path.join(env.HOME || env.USERPROFILE || os.homedir(), 'DigitalOffice');
}

/** Whether `dir` holds an office this app installed (its mark and its bbox). */
function installedAt(dir) {
  return fs.existsSync(path.join(dir, MARK)) && fs.existsSync(path.join(dir, 'bbox'));
}

/** «macOS 15 · Apple M2», from what Node knows (Darwin 20 is macOS 11 … Darwin 24 is 15, Darwin 25 is 26). */
function systemName(platform, release, cpuModel) {
  const major = Number(String(release).split('.')[0]) || 0;
  const name = platform === 'darwin' ? `macOS ${major >= 25 ? major + 1 : major - 9}`
    : platform === 'win32' ? 'Windows' : platform === 'linux' ? 'Linux' : platform;
  const chip = String(cpuModel || '').replace(/\s+/g, ' ').trim();
  return chip ? `${name} · ${chip}` : name;
}

/**
 * What the first screen shows before installing: the folder, the free disk where it will be, the memory, the system —
 * each with ok true/false (undefined: not measurable here) — and whether installing is possible at all.
 */
function checks({ platform = process.platform, dir = officeDir(), statfs = fs.statfsSync, totalmem = os.totalmem(),
  release = os.release(), cpus = os.cpus(), home = os.homedir(), macTools = hasMacTools({ platform }) } = {}) {
  let free = null;
  try { const s = statfs(fs.existsSync(dir) ? dir : home); free = Number(s.bavail) * Number(s.bsize); } catch { /* unmeasurable */ }
  const out = {
    folder: { value: home && (dir === home || dir.startsWith(home + path.sep) || dir.startsWith(`${home}/`)) ? `~${dir.slice(home.length)}` : dir },
    disk: { ok: free == null ? undefined : free >= NEED.diskBytes, value: free == null ? '' : `${Math.round(free / 1e9)} GB` },
    memory: { ok: totalmem >= NEED.memBytes, value: `${Math.round(totalmem / 2 ** 30)} GB` },
    system: { ok: SUPPORTED.has(platform), value: systemName(platform, release, cpus && cpus[0] && cpus[0].model) },
  };
  // no command line tools is no stop: the install asks macOS for them (its own window), and the first screen says so
  return { checks: out, canInstall: out.system.ok && out.memory.ok && out.disk.ok !== false, macTools };
}

/** GET `url` into `file`, following redirects (GitHub's archive answers 302 to codeload); resolves with the bytes. */
function download(url, file, { get = https.get, onBytes = () => {}, hops = 5 } = {}) {
  return new Promise((resolve, reject) => {
    const req = get(url, { headers: { 'User-Agent': 'dgo-desktop' } }, (res) => {
      if ([301, 302, 303, 307, 308].includes(res.statusCode) && res.headers.location && hops > 0) {
        res.resume();
        const next = new URL(res.headers.location, url);
        if (next.protocol !== 'https:') { reject(new Error(`a redirect left https: ${next.origin}`)); return; }
        resolve(download(next.toString(), file, { get, onBytes, hops: hops - 1 }));
        return;
      }
      if (res.statusCode !== 200) { res.resume(); reject(new Error(`HTTP ${res.statusCode} for ${url}`)); return; }
      const out = fs.createWriteStream(file);
      let n = 0;
      res.on('data', (c) => { n += c.length; onBytes(n); });
      res.pipe(out);
      out.on('finish', () => out.close(() => resolve(n)));
      out.on('error', reject);
      res.on('error', (e) => { out.destroy(); reject(e); });   // the file is closed, not left open behind a failure
    });
    req.on('error', reject);
    req.setTimeout(120000, () => req.destroy(new Error(`no answer from ${url} in 2 minutes`)));
  });
}

/** A command's lines, as they come (colour codes off); resolves with its exit code. */
function runLines(cmd, args, { cwd, env = process.env, onLine = () => {} } = {}) {
  return new Promise((resolve) => {
    const child = spawn(cmd, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
    let rest = '';
    const take = (chunk) => {
      const parts = (rest + chunk.toString('utf8')).split(LINE_END);
      rest = parts.pop();
      for (const line of parts) if (line.trim()) onLine(line.replace(/\x1b\[[0-9;]*[A-Za-z]/g, ''));
    };
    child.stdout.on('data', take);
    child.stderr.on('data', take);
    child.on('error', (e) => { onLine(String(e.message)); resolve(-1); });
    child.on('close', (code) => { if (rest.trim()) onLine(rest); resolve(code); });
  });
}
// (a progress bar's carriage returns end a line too, so curl's and Lima's bars do not become one endless line)
const LINE_END = /\r\n|\n|\r/;

// Which phase a line of `bbox run` belongs to — read off engine.sh's and bbox's own words, the engine's first (its
// lines name «images» and «starting» too: Rosetta's «amd64 images will run», «starting the engine (Stopped)…»).
// Phases only move forward: a later line that looks like an earlier phase keeps the phase where it is. The first-admin
// line is no sign of the end: forward-auth's prepare prints it BEFORE the main `dc up` (bbox), so it names no phase.
const PHASES = ['check', 'files', 'engine', 'office', 'start'];
const PHASE_AT = { check: 0, files: 3, engine: 15, office: 45, start: 88 };
function phaseOf(line) {
  if (/\[bbox engine\]|\bengine\b|\blima\b|\bguest\b|rosetta|virtuali/i.test(line)) return 'engine';
  if (/waiting for the console|console answers|office is up|is up at/i.test(line)) return 'start';
  if (/compil|\bpull(ing|ed)?\b|\bservices?\b|\bcontainers?\b|\bdc up\b/i.test(line)) return 'office';
  return '';
}
/** The first administrator's link: forward-auth's own line, an address of this computer only; the first one counts. */
function setupLink(line) {
  const m = /^\s*\[forward-auth\] first run: open (http:\/\/(?:[a-z0-9-]+\.)*localhost(?::\d+)?\/setup\?code=[^\s"'<>]+)/i.exec(line);
  return m ? m[1].replace(/[.,;)]+$/, '') : '';
}

/**
 * Install the office: check → the version's public tree → unpacked in `dir` → `./bbox run`. Reports through
 * `onPhase(phase, pct)` and `onLine(line)`; resolves {ok:true, setup} or {ok:false, phase, reason}. A folder that already
 * holds this app's install is not downloaded again (a second press resumes at the run).
 */
async function install({ version, dir = officeDir(), platform = process.platform, onPhase = () => {}, onLine = () => {},
  fetchTree = download, run = runLines, check = checks, tools = () => hasMacTools({ platform }), tmp = os.tmpdir() } = {}) {
  let phase = 'check';
  let pct = 0;
  let setup = '';
  const say = (p, at) => { pct = Math.max(pct, at); onPhase(p, pct); };   // the bar only ever moves forward
  const to = (p) => {
    if (PHASES.indexOf(p) <= PHASES.indexOf(phase) && p !== 'check') return;
    phase = p; say(p, PHASE_AT[p]);
  };
  const fail = (reason) => { onLine(`✗ ${reason}`); return { ok: false, phase, reason }; };
  to('check');
  const c = check({ platform, dir });
  onLine(`the computer: ${c.checks.system.value} · ${c.checks.memory.value} memory · ${c.checks.disk.value || '?'} free`);
  if (!c.canInstall) return fail(!c.checks.system.ok ? `installing from the app is not ready on ${c.checks.system.value} yet`
    : !c.checks.memory.ok ? 'not enough memory (8 GB at least)' : 'not enough free disk (20 GB at least)');
  if (!tools()) {                                      // macOS shows its own «install the command line tools?» dialog
    onLine("asking macOS for Apple's command line tools (the engine's python3)");
    await run('/usr/bin/xcode-select', ['--install'], { onLine });
    return fail("macOS needs its command line tools first: confirm its window, wait for it to finish, then «Try again»");
  }
  to('files');
  if (installedAt(dir)) onLine(`the office's files are in ${dir} already`);
  else {
    if (fs.existsSync(dir) && fs.readdirSync(dir).length) return fail(`${dir} exists and is not empty: the app installs only into a new folder`);
    const url = treeUrl(version);
    const tgz = path.join(tmp, `dgo-office-${version}-${process.pid}.tar.gz`);
    const unlinkTgz = () => { try { fs.unlinkSync(tgz); } catch { /* a temp file */ } };
    onLine(`downloading the office ${version}: ${url}`);
    let told = 0;
    try {
      const bytes = await fetchTree(url, tgz, { onBytes: (n) => {
        if (n - told >= 5e6) { told = n; say('files', Math.min(14, PHASE_AT.files + Math.round(n / 5e6))); onLine(`… ${Math.round(n / 1e6)} MB`); }
      } });
      onLine(`downloaded ${Math.round(bytes / 1e6)} MB`);
    } catch (e) { unlinkTgz(); return fail(`the download did not finish: ${e.message}`); }
    // unpacked beside the folder first, under a name that is this run's alone, and moved into place only whole: a tar
    // cut in the middle leaves no half-filled ~/DigitalOffice for the next try to refuse (it is removed, being ours)
    const stage = `${dir}.unpacking-${process.pid}-${Date.now()}`;
    const drop = () => { try { fs.rmSync(stage, { recursive: true, force: true }); } catch { /* best effort */ } };
    try {
      fs.mkdirSync(stage, { recursive: true });
      const code = await run('tar', ['-xzf', tgz, '-C', stage, '--strip-components=1'], { onLine });
      unlinkTgz();
      if (code !== 0) { drop(); return fail(`unpacking the office failed (tar → ${code})`); }
      if (!fs.existsSync(path.join(stage, 'bbox'))) { drop(); return fail('the downloaded tree has no bbox: not an office'); }
      // GitHub publishes no digest of a tag's archive; what is trusted is the https download from github.com itself
      fs.writeFileSync(path.join(stage, MARK), JSON.stringify({ version, at: new Date().toISOString(), from: url }, null, 2));
      if (fs.existsSync(dir)) {                        // only an empty folder may be replaced (checked before the download;
        if (fs.readdirSync(dir).length) { drop(); return fail(`${dir} filled up during the download: nothing was moved into it`); }
        fs.rmdirSync(dir);                             // asked again now: a Finder .DS_Store may have come meanwhile)
      }
      fs.renameSync(stage, dir);
    } catch (e) { unlinkTgz(); drop(); return fail(`unpacking the office failed: ${e.message}`); }
    onLine(`unpacked into ${dir}`);
  }
  to('engine');
  let n = 0;
  const code = await run('bash', ['./bbox', 'run'], { cwd: dir, onLine: (line) => {
    onLine(line);
    const link = setupLink(line); if (link && !setup) setup = link;
    const p = phaseOf(line);
    n += 1;
    if (p) to(p);
    if (phase !== 'check' && phase !== 'files') {    // each line nudges the bar of the phase in hand, never past the next
      const i = PHASES.indexOf(phase), next = PHASE_AT[PHASES[i + 1]] || 99;
      say(phase, Math.min(next - 1, PHASE_AT[phase] + Math.round(Math.log2(n + 1) * 3)));
    }
  } });
  if (code !== 0) return fail(`bbox run ended with ${code}`);
  to('start');
  return { ok: true, setup };
}

/** Start an office this app installed: `./bbox run` in its folder, lines as they come; resolves with the exit code. */
function startIn(dir, onLine) {
  return runLines('bash', ['./bbox', 'run'], { cwd: dir, onLine });
}

module.exports = { ORIGIN, INSTALL_URL, SUPPORTED, running, comesUp, findDgo, start, originFor, treeUrl, officeDir, installedAt,
  checks, systemName, download, runLines, phaseOf, setupLink, install, startIn, hasMacTools, PHASES, MARK };
