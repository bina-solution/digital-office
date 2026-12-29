// The office on this computer: whether it answers, whether it is installed, and starting it through the platform's
// own `dgo` (packaging/dgo), which hands `run` to its bash dispatcher — dgo.cmd into the project's WSL engine on Windows, the Lima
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
// Where the app sends a person it cannot install for yet (Linux, until its round of DGO-2510): its button says it is
// the guide, never «Install».
const INSTALL_URL = 'https://digital-office.co.il/docs/';
// The office's public code, by version: the tree the app installs is the tag of its own version — cloned, so the
// folder is a git checkout like the one a person clones (REPO_URL), or, where no git can, that tag's archive.
const PUBLIC_REPO = 'bina-solution/digital-office';
const REPO_URL = `https://github.com/${PUBLIC_REPO}`;
const treeUrl = (version) => `${REPO_URL}/archive/refs/tags/v${version}.tar.gz`;

// A NEWER VERSION (DGO-2843): the app asks where the public release's «latest» leads (a redirect to its tag — a few
// bytes, no account, no API quota), and offers the download page when that version is newer than its own. It offers,
// never installs: an update that installs itself wants a signed build (the owner's certificate).
const LATEST_URL = `https://github.com/${PUBLIC_REPO}/releases/latest`;
const DOWNLOAD_PAGE = 'https://www.digital-office.co.il/download.html';
/** The version a «latest» redirect names (…/releases/tag/v0.3.9 → '0.3.9'), or ''. */
const latestFrom = (location) => { const m = String(location || '').match(/\/releases\/tag\/v(\d+\.\d+\.\d+)$/); return m ? m[1] : ''; };
/** Whether version `a` is newer than `b`, in semver's order: a release is newer than the pre-releases of its own number. */
function versionNewer(a, b) {
  const parse = (v) => {
    const m = String(v || '').match(/^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$/);
    return m ? { n: [+m[1], +m[2], +m[3]], pre: m[4] || '' } : null;
  };
  const x = parse(a), y = parse(b);
  if (!x || !y) return false;
  for (let i = 0; i < 3; i += 1) if (x.n[i] !== y.n[i]) return x.n[i] > y.n[i];
  return !x.pre && !!y.pre;
}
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
 * The `dgo` this computer has: $DGO_BIN, then $DGO_ROOT's, then the PATH — and the folders a shell adds but an app
 * started from the Dock or Finder never gets (its PATH is /usr/bin:/bin:/usr/sbin:/sbin). On Windows it is the
 * office's dgo.cmd: no dgo.exe is built for Windows, so asking for one found nothing on every computer (the owner's
 * report, msg 5220, item 7); $DGO_ROOT is the checkout itself there, whose root holds dgo.cmd. A name with a quote or
 * a percent sign is more than a name to cmd.exe, which runs it (startOffice): never taken.
 */
function findDgo(env = process.env, platform = process.platform, isFile = (p) => fs.existsSync(p) && fs.statSync(p).isFile()) {
  const win = platform === 'win32';
  const P = win ? path.win32 : path.posix;
  const exe = win ? 'dgo.cmd' : 'dgo';
  const home = env.HOME || env.USERPROFILE || '';
  const shellDirs = win ? [] : ['/usr/local/bin', '/opt/homebrew/bin', home && P.join(home, '.local', 'bin')];
  const tries = [env.DGO_BIN, env.DGO_ROOT && (win ? P.join(env.DGO_ROOT, exe) : P.join(env.DGO_ROOT, 'packaging', 'dgo', exe)),
    ...[...pathDirs(env, platform), ...shellDirs].filter(Boolean).map((d) => P.join(d, exe))];
  return tries.find((p) => p && !(win && /["%\r\n]/.test(p)) && isFile(p)) || null;
}
/** Whether a program is a batch file, which Windows runs only through cmd.exe (Node starts none by itself). */
const isBatch = (file, platform = process.platform) => platform === 'win32' && /\.(cmd|bat)$/i.test(String(file || ''));

// ── WHERE THE OFFICE IS (v04b-003) ───────────────────────────────────────────────────────────────────────────────────
// An office a person installed from its own folder — a clone on C:, WSL's own disk after `dgo home move` — is nowhere
// the app looks: not ~/DigitalOffice (the app's own install), and no `dgo` on the PATH. So a stopped office read «no
// office on this computer», and on Windows the app could not start one at all. The office says where it is: its `run`
// writes ~/.dgo/office.json (on Windows scripts/windows/office-record.ps1, from dgo.cmd) — the home the installer keeps
// its core in, in the user's profile and not AppData, which a packaged program sees a private copy of.
//   { "dir": "<the folder the office runs from>", "from": "<the folder on C: that hands over to it, after a move>" }
const RECORD = ['.dgo', 'office.json'];
/** The record's own path: the user's profile on Windows (HOME there may be a shell's own), HOME elsewhere. */
function recordFile(env = process.env, platform = process.platform) {
  const P = platform === 'win32' ? path.win32 : path.posix;
  const home = (platform === 'win32' ? env.USERPROFILE || env.HOME : env.HOME || env.USERPROFILE) || os.homedir();
  return P.join(home, ...RECORD);
}
// what runs an office from its folder: the Windows entry (bbox.cmd is its name before 0.4), the script elsewhere
const entryNames = (platform) => (platform === 'win32' ? ['dgo.cmd', 'bbox.cmd'] : ['dgo', 'bbox']);
const isFile = async (p) => { try { return (await fs.promises.stat(p)).isFile(); } catch { return false; } };
const LATE = Symbol('late');
const within = (promise, ms) => Promise.race([promise, new Promise((r) => setTimeout(() => r(LATE), ms))]);

// ONE QUESTION AT A TIME TO A FOLDER THAT MAY NOT ANSWER (DGO-3690). `within` ends the WAIT for a question, never the
// question: a stat on \\wsl.localhost\… while the WSL machine is frozen stays on one of the four threads Node reads
// files with (libuv's pool) for as long as the folder is silent. Four such questions — the first screen asks at every
// load, «Try again» at every press — and nothing in the app could read a file any more. So a path whose answer is
// still in the air is not asked again: every caller shares that one question, and hears LATE as soon as ITS wait is
// spent — at once, when the question is already older than the wait.
const inAir = new WeakMap();                       // the asking function → Map(path → { answer, since })
function askOnce(ask, p) {
  let paths = inAir.get(ask);
  if (!paths) { paths = new Map(); inAir.set(ask, paths); }
  let q = paths.get(p);
  if (!q) {
    q = { since: Date.now() };
    q.answer = Promise.resolve().then(() => ask(p)).finally(() => { if (paths.get(p) === q) paths.delete(p); });
    paths.set(p, q);
  }
  return q;
}
const askedWithin = (ask, p, waitMs) => { const q = askOnce(ask, p); return within(q.answer, Math.max(0, waitMs - (Date.now() - q.since))); };
/**
 * Whether a folder is on a place that answers when IT likes — a WSL distro's own disk, a share (\\…): asking wakes
 * the distro and waits for it, and for ever while its machine is frozen. Such a folder is never asked on the main
 * thread (a synchronous question there stops the whole app: its window, its tray, every screen — DGO-3690).
 */
const mayNotAnswer = (dir) => /^[\\/]{2}/.test(String(dir || ''));      // \\server\… and //server/…: Windows reads both as one

/**
 * Whether a folder the record names is one the app may run an office's entry from (DGO-2843, the review's H1): on
 * Windows inside the user's own profile, or on a WSL distro's own disk (\\wsl.localhost\<distro>\, \\wsl$\<distro>\);
 * elsewhere inside HOME. Never another computer's share (\\host\share — running it would also hand that host the
 * user's sign-in), never a device path (\\?\, \\.\), never a folder outside the person's own.
 */
function trustedPlace(dir, { env = process.env, platform = process.platform } = {}) {
  if (typeof dir !== 'string' || !dir) return false;
  if (platform === 'win32') {
    const d = path.win32.normalize(dir);
    if (d.startsWith('\\\\')) return /^\\\\(wsl\.localhost|wsl\$)\\[A-Za-z0-9._-]+\\./i.test(d);
    const home = env.USERPROFILE ? path.win32.normalize(env.USERPROFILE).replace(/\\+$/, '') : '';
    return !!home && /^[A-Za-z]:\\/.test(home) && d.toLowerCase().startsWith(`${home.toLowerCase()}\\`);
  }
  const home = (env.HOME || '').replace(/\/+$/, '');
  return !!home && path.posix.normalize(dir).startsWith(`${home}/`);
}

/**
 * The office this computer's record names: {dir, entry} — the folder it runs from and the file that runs it — or null.
 * A moved office is entered through the folder it came from, while that still stands: it is on C:, so asking never
 * wakes WSL, and its dgo.cmd says so when the new folder cannot be reached. A folder on WSL's own disk is asked with a
 * limit (`waitMs`): the question itself starts the distro, and a first screen never waits on that. A folder that has
 * not answered by then is taken at the record's word — the office wrote it, and a distro that is slow to wake is
 * exactly when «Start» is wanted; its entry is then the first name, and a file that is not there is said by the start.
 */
async function recorded({ env = process.env, platform = process.platform, read = (f) => fs.promises.readFile(f, 'utf8'),
  exists = isFile, waitMs = 2500, onRefuse = () => {} } = {}) {
  const P = platform === 'win32' ? path.win32 : path.posix;
  let rec;
  try { rec = JSON.parse(await read(recordFile(env, platform))); } catch { return null; }
  if (!rec || typeof rec.dir !== 'string' || !P.isAbsolute(rec.dir)) return null;
  if (!trustedPlace(rec.dir, { env, platform })) { onRefuse(rec.dir); return null; }    // said in the app's log
  // a name with a quote or a percent sign is more than a name to cmd.exe, which runs the entry: never run
  const dirs = [rec.from, rec.dir].filter((d) => typeof d === 'string' && P.isAbsolute(d) && !/["%\r\n]/.test(d)
    && trustedPlace(d, { env, platform }));
  for (const d of dirs) {
    for (const name of entryNames(platform)) {
      const entry = P.join(d, name);
      const there = await askedWithin(exists, entry, waitMs);
      // `guessed`: the folder did not answer in time and its entry is the first name's guess — never pinned on
      if (there === LATE) return { dir: rec.dir, entry: P.join(d, entryNames(platform)[0]), guessed: true };
      if (there) return { dir: rec.dir, entry };
    }
  }
  return null;
}

/**
 * Start the recorded office: its entry's `run`, lines as they come; resolves with the exit code. On Windows the entry
 * is a batch file, which Node refuses to start by itself (EINVAL since 18.20.2): cmd.exe runs it, the whole line in one
 * more pair of quotes as `/s` wants, from the user's own folder (cmd cannot stand in a \\wsl.localhost folder).
 */
function startOffice(office, onLine, { platform = process.platform, run = runLines, env = process.env } = {}) {
  if (platform === 'win32') {
    return run(env.ComSpec || 'cmd.exe', ['/d', '/s', '/c', `""${office.entry}" run"`],
      { cwd: env.USERPROFILE || os.homedir(), env, onLine, verbatim: true });
  }
  return run('bash', [`./${path.posix.basename(office.entry)}`, 'run'], { cwd: path.posix.dirname(office.entry), env, onLine });
}

/**
 * `dgo run` of the `dgo` findDgo found, its lines handed to onLine as they come (colour codes taken off); resolves
 * with its exit code. On Windows that is dgo.cmd, a batch file: cmd.exe runs it, as it runs a recorded office.
 */
function start(dgo, onLine, { platform = process.platform, run = runLines, env = process.env } = {}) {
  if (isBatch(dgo, platform)) return startOffice({ entry: dgo }, onLine, { platform, run, env });
  return run(dgo, ['run'], { env, onLine });
}

// ── THE INSTALL (DGO-2510) ───────────────────────────────────────────────────────────────────────────────────────────
// The app installs the office itself: the public tree of its own version, cloned (gitClone) into one folder — or its
// archive unpacked there where no git can, said — and `./dgo run`
// there. On a Mac that run fetches its pinned Lima engine and hands every verb into the guest (no Docker Desktop, no
// Homebrew; bash, curl and tar are the system's own); with no .env it makes a local office on :8080. One thing the
// host does need: engine.sh calls /usr/bin/python3, which on a Mac without Apple's command line tools is only a stub
// that asks to install them (the second reader, 2026-11-25) — so the check asks macOS for them first, once.
// Windows (DGO-2843): the office runs in WSL, in a distro named exactly «Ubuntu» (dgo.cmd). The app checks WSL and
// that distro; with either missing it asks Windows to install them — ONE administrator prompt (UAC), the person's
// yes — and when Windows wants a restart for it, it says so and the person presses «Install» again after it. Then the
// version's public tree into %USERPROFILE%\DigitalOffice, the office's own `dgo.cmd install windows` (WSL's file
// permissions and the engine), and `dgo.cmd run` — through cmd.exe, as «Start» runs a recorded office.
// Linux (Docker, a system prompt) is a later round.
const SUPPORTED = new Set(['darwin', 'win32']);
const WSL_DISTRO = 'Ubuntu';

/**
 * WSL on this computer: {wsl, distro} — whether wsl.exe answers, and whether the office's distro is registered.
 * wsl.exe writes UTF-16 unless WSL_UTF8 is set; a list that names the distro is the answer either way.
 */
async function wslState({ run = runLines, env = process.env } = {}) {
  const lines = [];
  const code = await run('wsl.exe', ['--list', '--quiet'], { env: { ...env, WSL_UTF8: '1' }, onLine: (l) => lines.push(l), timeoutMs: 60000 });
  const said = (re) => lines.some((l) => re.test(l.replace(/\u0000/g, '')));
  // `answered`: WSL said something the app can act on. A WSL that did not answer (a full computer, the service busy:
  // 0x8007274c) is NO answer — never «not installed», which would ask for an administrator over a working WSL
  if (code === -1) return { wsl: false, distro: false, answered: true };                       // no wsl.exe at all
  if (code === 0) {
    const names = lines.map((l) => l.replace(/\u0000/g, '').trim()).filter(Boolean);
    return { wsl: true, distro: names.some((n) => n.toLowerCase() === WSL_DISTRO.toLowerCase()), answered: true };
  }
  if (said(/no installed distributions|has no installed/i)) return { wsl: true, distro: false, answered: true };
  if (said(/not installed|is not enabled|has not been enabled|wsl(\.exe)? --install|optional component/i)) return { wsl: false, distro: false, answered: true };
  return { wsl: false, distro: false, answered: false };
}

/**
 * Install the office's distro, and WSL itself when it is missing. With WSL there, no administrator is asked: wsl.exe
 * installs a distro for the person who runs it (an elevated run would register it in the ADMINISTRATOR's account,
 * where the person's own list never shows it — the second reader); it is brought up to date first (a distro that is
 * a tar of WSL 2.4+ registers at once; on an older WSL the Store's launcher registers it, as root: `ubuntu.exe install
 * --root`). With no WSL at all: Windows' administrator prompt, once, the person's yes. --no-launch: no first-run user
 * is asked for — the office runs as root inside it. Resolves 0, an exit code, or REFUSED (the prompt was refused).
 */
const REFUSED = 1223;      // ERROR_CANCELLED: the administrator prompt answered «no»
async function installWsl({ wslThere = true, run = runLines, onLine = () => {}, env = process.env } = {}) {
  const wslEnv = { ...env, WSL_UTF8: '1' };
  if (wslThere) {
    const install = () => run('wsl.exe', ['--install', '-d', WSL_DISTRO, '--no-launch'], { env: wslEnv, onLine, timeoutMs: 45 * 60 * 1000 });
    let code = await install();
    // only when that did not register it: WSL brought up to date (it starts WSL's service again — every running
    // distro with it, so never first), and then the Store's launcher, as root
    if (!(await wslState({ run, env })).distro) {
      onLine('WSL is brought up to date first — it starts again for it');
      await run('wsl.exe', ['--update'], { env: wslEnv, onLine, timeoutMs: 15 * 60 * 1000 });
      code = await install();
      const launcher = path.win32.join(env.LOCALAPPDATA || '', 'Microsoft', 'WindowsApps', 'ubuntu.exe');
      if (env.LOCALAPPDATA && fs.existsSync(launcher) && !(await wslState({ run, env })).distro) {
        code = await run(launcher, ['install', '--root'], { env: wslEnv, onLine, timeoutMs: 15 * 60 * 1000 });
      }
    }
    return code;
  }
  // WSL itself needs Windows' features: the administrator's yes. A «no» throws in Start-Process — said as REFUSED;
  // otherwise wsl.exe's own exit code comes back (-PassThru)
  const ps = `try { $p = Start-Process -FilePath wsl.exe -ArgumentList @('--install','-d','${WSL_DISTRO}','--no-launch') -Verb RunAs -PassThru -Wait -WindowStyle Normal; exit $p.ExitCode } catch { exit ${REFUSED} }`;
  return run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', ps], { onLine, timeoutMs: 45 * 60 * 1000 });
}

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

/** The office's command in `dir`: ./dgo since 0.4, or the alias in a tree of an older version (until cli-108). */
function commandIn(dir) {
  return fs.existsSync(path.join(dir, 'dgo')) ? './dgo' : './bbox';
}

/** Whether `dir` holds an office this app installed (its mark and its command). */
function installedAt(dir) {
  return fs.existsSync(path.join(dir, MARK)) && fs.existsSync(path.join(dir, commandIn(dir)));
}

/**
 * installedAt() for a folder that may not answer — the one the office's record names, on WSL's own disk: asked off the
 * main thread, one question at a time (askOnce), and «no» when it has not answered within `waitMs`. Asked with
 * installedAt() as the tray's menu was built, a frozen WSL stopped the whole app (DGO-3690, measured on 0.4.2).
 */
const holdsOffice = async (dir) => {
  const there = (p) => fs.promises.access(p).then(() => true, () => false);
  if (!(await there(path.join(dir, MARK)))) return false;
  for (const name of entryNames('')) if (await there(path.join(dir, name))) return true;    // the script, as installedAt() finds it
  return false;
};
async function installedAtSoon(dir, { waitMs = 2500, holds = holdsOffice, onLate } = {}) {
  if (typeof dir !== 'string' || !dir) return false;
  const q = askOnce(holds, dir);
  const heard = await within(q.answer, Math.max(0, waitMs - (Date.now() - q.since)));
  // «no» for now is not the answer: a distro that takes longer than the wait to wake does answer, and the caller is
  // told when it does (the second reader: the menu's entry stayed away for the rest of the run)
  if (heard === LATE && onLate) q.answer.then((there) => onLate(there === true), () => onLate(false));
  return heard === true;
}

/**
 * Is there anything at this path — asked like installedAtSoon(): off the main thread, one question at a time. True,
 * false, or null when it has not answered within `waitMs`: the caller decides what a late folder means.
 */
const pathThere = (p) => fs.promises.access(p).then(() => true, () => false);
async function thereSoon(p, { waitMs = 2500, there = pathThere } = {}) {
  if (typeof p !== 'string' || !p) return false;
  const heard = await askedWithin(there, p, waitMs);
  return heard === LATE ? null : heard === true;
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
 * Whether a Windows folder is inside OneDrive, which syncs it to the cloud: thousands of the office's files and its
 * .env uploaded, files left «online only», and WSL's file layer slowed (the owner's report, msg 5220, item 13 — his
 * Desktop was in OneDrive). OneDrive's own folders by its variables, and any folder named as OneDrive names its own.
 */
function inOneDrive(dir, { env = process.env, platform = process.platform } = {}) {
  if (platform !== 'win32' || typeof dir !== 'string' || !dir) return false;
  const d = path.win32.normalize(dir).toLowerCase();
  const roots = [env.OneDrive, env.OneDriveConsumer, env.OneDriveCommercial].filter(Boolean)
    .map((r) => path.win32.normalize(r).replace(/\\+$/, '').toLowerCase());
  return roots.some((r) => d === r || d.startsWith(`${r}\\`)) || /\\onedrive( - [^\\]+)?(\\|$)/.test(d);
}

/**
 * WSL as the first screen tells it (DGO-3530): 'checking' (not asked yet), 'silent' (it did not answer), 'none' (no
 * WSL: Windows' administrator, then a restart), 'noDistro' (WSL, no «Ubuntu»: installed for the person), 'ours' (the
 * «Ubuntu» this app made) or 'theirs' (one the person had: asked before it is used). `w` is wslState()'s answer.
 */
function wslCheck(w, madeDistro = false) {
  const state = !w ? 'checking' : w.answered === false ? 'silent' : !w.wsl ? 'none' : !w.distro ? 'noDistro'
    : madeDistro ? 'ours' : 'theirs';
  return { state, ok: state === 'ours' || state === 'theirs' ? true : undefined };
}

/**
 * What the first screen shows before installing: the folder, the free disk where it will be, the memory, the system —
 * each with ok true/false (undefined: not measurable here) — and whether installing is possible at all. On Windows
 * also WSL (`wsl`: wslState()'s answer, null while it is asked), which never stops an install: the install installs it.
 */
function checks({ platform = process.platform, dir = officeDir(), statfs = fs.statfsSync, totalmem = os.totalmem(),
  release = os.release(), cpus = os.cpus(), home = os.homedir(), macTools = hasMacTools({ platform }),
  exists = fs.existsSync, env = process.env, wsl = null, madeDistro = false, asks = true } = {}) {
  let free = null;
  // a folder on WSL's own disk (\\wsl.localhost\…) is not asked here: the question starts the distro, and waits for it
  // on the main thread — its room is the room of the disk WSL's own disk is a file on, the user's. Nor is any folder
  // the caller says not to ask (`asks: false` — the one the office's record names, another program's word about a
  // place: DGO-3690): the room said is the user's own disk's.
  const at = !asks || mayNotAnswer(dir) || !exists(dir) ? home : dir;
  try { const s = statfs(at); free = Number(s.bavail) * Number(s.bsize); } catch { /* unmeasurable */ }
  const out = {
    // written in full on Windows: «~\DigitalOffice» is Unix shorthand that a person looking at C:\Users\… in
    // Explorer does not recognise (the owner, msg 5209, 2026-12-16)
    folder: { value: platform !== 'win32' && home && (dir === home || dir.startsWith(home + path.sep) || dir.startsWith(`${home}/`)) ? `~${dir.slice(home.length)}` : dir },
    disk: { ok: free == null ? undefined : free >= NEED.diskBytes, value: free == null ? '' : `${Math.round(free / 1e9)} GB` },
    memory: { ok: totalmem >= NEED.memBytes, value: `${Math.round(totalmem / 2 ** 30)} GB` },
    system: { ok: SUPPORTED.has(platform), value: systemName(platform, release, cpus && cpus[0] && cpus[0].model) },
  };
  if (inOneDrive(dir, { env, platform })) Object.assign(out.folder, { ok: false, why: 'oneDrive' });
  if (platform === 'win32') out.wsl = wslCheck(wsl, madeDistro);
  // no command line tools is no stop: the install asks macOS for them (its own window), and the first screen says so
  return { checks: out, canInstall: out.system.ok && out.folder.ok !== false && out.memory.ok && out.disk.ok !== false, macTools };
}

/**
 * The PATH's folders as a program reads them: the quotes Windows allows around one taken off, and only whole paths —
 * a relative one («.», «tools») names another folder for every process that asks, and the office's entry runs from
 * the user's own folder (the second reader, DGO-3530).
 */
function pathDirs(env = process.env, platform = process.platform) {
  const P = platform === 'win32' ? path.win32 : path.posix;
  return String(env.PATH || env.Path || '').split(P.delimiter).map((d) => d.trim().replace(/^"(.*)"$/, '$1'))
    .filter((d) => d && P.isAbsolute(d));
}

/** The first `name` in the PATH's folders, or null. */
function findOnPath(name, env = process.env, platform = process.platform, isFile = (p) => fs.existsSync(p) && fs.statSync(p).isFile()) {
  const P = platform === 'win32' ? path.win32 : path.posix;
  return pathDirs(env, platform).map((d) => P.join(d, name)).find(isFile) || null;
}

/** git's own progress line → {kind, pct} («Receiving objects:  45% (3605/8012), 11.20 MiB | …»), or null. */
function gitProgress(line) {
  const m = /^\s*(?:remote:\s*)?(Enumerating objects|Counting objects|Compressing objects|Receiving objects|Resolving deltas|Updating files):\s+(\d+)%/.exec(String(line));
  return m ? { kind: m[1], pct: Number(m[2]) } : null;
}

const CLONE_LIMIT_S = 20 * 60;
/**
 * The version's tag, cloned into `stage` (DGO-3530; the owner's report, msg 5220, item 8): the office's folder is a
 * git checkout like the one a person clones — `git status` and `git log` work in it, and the next version is one
 * `git fetch --depth 1 origin tag v<next>` away — where the archive gave a folder with no .git. One commit deep (about
 * the archive's size), the tag checked out (a detached HEAD, which dgo says and never refuses), no line ending
 * rewritten (.gitattributes holds LF, and Git for Windows' core.autocrlf would turn the scripts WSL runs into CRLF),
 * and nothing asked in the middle of an install: no credential helper's window, no prompt (the second reader).
 * Which git: the system's on a Mac (Apple's command line tools are there by this step — the install asked for them
 * first); on Windows Git for Windows when it is on the PATH, else the git of the office's own Ubuntu, writing into C:
 * through WSL (--cd takes the Windows folder as it is), under Linux's own `timeout` — ending wsl.exe does not end the
 * git inside it — and put into the distro first when it has none, as `dgo install windows` does a minute later
 * anyway. One answer per git: what stops one (the network, the tag) stops the next, and a clone that ran past its
 * limit is not tried again. Resolves true when the clone is whole; false when no git could, and the caller takes the
 * archive. Never leaves a half clone.
 */
async function gitClone({ version, stage, platform = process.platform, run = runLines, env = process.env, onLine = () => {},
  gitOnPath = (e) => findOnPath('git.exe', e, 'win32') } = {}) {
  const args = ['-c', 'advice.detachedHead=false', '-c', 'credential.helper=', 'clone', '--progress', '--depth', '1',
    '--branch', `v${version}`, '--config', 'core.autocrlf=false', REPO_URL];
  const gitEnv = { ...env, GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'never' };
  const drop = () => { try { fs.rmSync(stage, { recursive: true, force: true }); } catch { /* best effort */ } };
  const done = (code) => { if (code !== 0) drop(); return code === 0; };
  const limit = { onLine, timeoutMs: CLONE_LIMIT_S * 1000 };
  if (platform !== 'win32') return done(await run(platform === 'darwin' ? '/usr/bin/git' : 'git', [...args, stage], { env: gitEnv, ...limit }));
  const git = gitOnPath(env);
  if (git) return done(await run(git, [...args, stage], { env: gitEnv, ...limit }));
  // Windows' variables reach Linux only as WSLENV names them; Linux's `timeout` ends the git first (124), a minute
  // before the app would end wsl.exe
  const wslEnv = { ...gitEnv, WSL_UTF8: '1', WSLENV: [env.WSLENV, 'GIT_TERMINAL_PROMPT'].filter(Boolean).join(':') };
  const inDistro = (cmd) => run('wsl.exe', ['-d', WSL_DISTRO, '-u', 'root', '--cd', path.win32.dirname(stage), '--exec',
    'timeout', String(CLONE_LIMIT_S), ...cmd], { env: wslEnv, onLine, timeoutMs: (CLONE_LIMIT_S + 60) * 1000 });
  const first = await inDistro(['git', ...args, path.win32.basename(stage)]);
  if (done(first)) return true;
  if (first === null || first === 124) return false;
  onLine(`git in ${WSL_DISTRO}: put there if it is missing (apt-get install git), and the clone once more`);
  const got = await inDistro(['sh', '-c', 'command -v git >/dev/null 2>&1 || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git; }']);
  return got === 0 && done(await inDistro(['git', ...args, path.win32.basename(stage)]));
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

/**
 * A command's lines, as they come (colour codes off); resolves with its exit code — null when it was ended because it
 * ran past `timeoutMs` (0: never ended).
 */
function runLines(cmd, args, { cwd, env = process.env, onLine = () => {}, verbatim = false, timeoutMs = 0 } = {}) {
  return new Promise((resolve) => {
    const child = spawn(cmd, args, { cwd, env, windowsHide: true, windowsVerbatimArguments: verbatim, stdio: ['ignore', 'pipe', 'pipe'] });
    let rest = '';
    let timer = null, done = false;
    const end = (code) => { if (done) return; done = true; clearTimeout(timer); resolve(code); };
    const take = (chunk) => {
      const parts = (rest + chunk.toString('utf8')).split(LINE_END);
      rest = parts.pop();
      for (const line of parts) if (line.trim()) onLine(line.replace(/\x1b\[[0-9;]*[A-Za-z]/g, ''));
    };
    child.stdout.on('data', take);
    child.stderr.on('data', take);
    child.on('error', (e) => { onLine(String(e.message)); end(-1); });
    child.on('close', (code) => { if (rest.trim()) onLine(rest); end(code); });
    // The limit ends the wait itself, not only the first process: on Windows the child is cmd.exe and what holds its
    // pipes open is the wsl.exe under it — ending cmd.exe alone left «close» waiting for as long as that one ran (the
    // second reader). The whole tree is ended, the pipes are let go, and the caller hears null at the limit.
    if (timeoutMs > 0) {
      timer = setTimeout(() => {
        if (process.platform === 'win32' && child.pid) {
          spawn('taskkill', ['/T', '/F', '/PID', String(child.pid)], { windowsHide: true, stdio: 'ignore' }).on('error', () => {});
        } else {
          child.kill('SIGKILL');
        }
        child.stdout.destroy(); child.stderr.destroy();
        end(null);
      }, timeoutMs);
    }
  });
}
// (a progress bar's carriage returns end a line too, so curl's and Lima's bars do not become one endless line)
const LINE_END = /\r\n|\n|\r/;

// Which phase a line of `dgo run` belongs to — read off engine.sh's and dgo's own words, the engine's first (its
// lines name «images» and «starting» too: Rosetta's «amd64 images will run», «starting the engine (Stopped)…»).
// Phases only move forward: a later line that looks like an earlier phase keeps the phase where it is. The first-admin
// line is no sign of the end: forward-auth's prepare prints it BEFORE the main `dc up` (dgo), so it names no phase.
const PHASES = ['check', 'files', 'engine', 'office', 'start'];
const PHASE_AT = { check: 0, files: 3, engine: 15, office: 45, start: 88 };
function phaseOf(line) {
  if (/\[(?:dgo|bbox) engine\]|\bengine\b|\blima\b|\bguest\b|rosetta|virtuali/i.test(line)) return 'engine';
  if (/waiting for the console|console answers|office is up|is up at/i.test(line)) return 'start';
  if (/compil|\bpull(ing|ed)?\b|\bservices?\b|\bcontainers?\b|\bdc up\b/i.test(line)) return 'office';
  return '';
}
/**
 * Where the bar stands within a phase, after `n` lines of the run: each line nudges it, never past the next phase. A
 * build that counts itself («image 12/37: drive — 34s», lib.sh build_in_turn) is the real measure, and is taken as one.
 */
function pctIn(phase, n, line = '') {
  const from = PHASE_AT[phase], room = (PHASE_AT[PHASES[PHASES.indexOf(phase) + 1]] || 99) - 1 - from;
  const m = phase === 'office' && /\bimage (\d+)\/(\d+):/.exec(line);
  const part = m && Number(m[2]) > 0 ? room * Math.min(1, Number(m[1]) / Number(m[2])) : Math.log2(n + 1) * 3;
  return from + Math.round(Math.min(room, part));
}
/** The first administrator's link: forward-auth's own line, an address of this computer only; the first one counts. */
function setupLink(line) {
  const m = /^\s*\[forward-auth\] first run: open (http:\/\/(?:[a-z0-9-]+\.)*localhost(?::\d+)?\/setup\?code=[^\s"'<>]+)/i.exec(line);
  return m ? m[1].replace(/[.,;)]+$/, '') : '';
}

/**
 * Install the office: check → the version's public tree → unpacked in `dir` → `./dgo run`. Reports through
 * `onPhase(phase, pct)` and `onLine(line)`; resolves {ok:true, setup} or {ok:false, phase, reason}. A folder that already
 * holds this app's install is not downloaded again (a second press resumes at the run).
 */
async function install({ version, dir = officeDir(), platform = process.platform, onPhase = () => {}, onLine = () => {},
  fetchTree = download, run = runLines, check = checks, tools = () => hasMacTools({ platform }), tmp = os.tmpdir(),
  env = process.env, wsl = () => wslState({ run, env }), getWsl = (wslThere) => installWsl({ wslThere, run, onLine, env }),
  mayUseDistro = async () => false, madeDistro = () => {},
  cloneTree = (stage, lines = onLine) => gitClone({ version, stage, platform, run, env, onLine: lines }) } = {}) {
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
  const c = check({ platform, dir, env });
  onLine(`the computer: ${c.checks.system.value} · ${c.checks.memory.value} memory · ${c.checks.disk.value || '?'} free`);
  if (!c.canInstall) return fail(!c.checks.system.ok ? `installing from the app is not ready on ${c.checks.system.value} yet`
    : c.checks.folder && c.checks.folder.ok === false ? `${dir} is inside OneDrive, which syncs it to the cloud: the office installs only outside OneDrive`
      : !c.checks.memory.ok ? 'not enough memory (8 GB at least)' : 'not enough free disk (20 GB at least)');
  if (!tools()) {                                      // macOS shows its own «install the command line tools?» dialog
    onLine("asking macOS for Apple's command line tools (the engine's python3)");
    await run('/usr/bin/xcode-select', ['--install'], { onLine });
    return fail("macOS needs its command line tools first: confirm its window, wait for it to finish, then «Try again»");
  }
  if (platform === 'win32') {                          // WSL and its «Ubuntu»: installed for the person, asked when needed
    let w = await wsl();
    if (w.answered === false) return fail('WSL did not answer (the computer may be busy): nothing was changed — try again in a minute');
    onLine(`WSL: ${w.wsl ? 'installed' : 'not installed'} · the distro ${WSL_DISTRO}: ${w.distro ? 'registered' : 'not there'}`);
    if (w.distro) {
      // an «Ubuntu» the app did not make is the person's own: the office would install its engine into it and change
      // its settings — only with their yes (the second reader)
      if (!(await mayUseDistro())) return fail(`this computer has its own ${WSL_DISTRO} in WSL already: the office was not installed into it`);
    } else {
      onLine(w.wsl ? `installing ${WSL_DISTRO} in WSL — it can take several minutes`
        : `asking Windows to install WSL and ${WSL_DISTRO} — an administrator prompt; it can take several minutes`);
      const code = await getWsl(w.wsl);
      const before = w.wsl;
      w = await wsl();
      onLine(`the install ended (${code}) · WSL: ${w.wsl ? 'installed' : 'not installed'} · ${WSL_DISTRO}: ${w.distro ? 'registered' : 'not there'}`);
      // the app's own from here on (even after a restart) — only when WSL said there was none and its install
      // succeeded (0, or 3010: done, a restart wanted); never on a failure, which may have met the person's own
      if (code === 0 || code === 3010) madeDistro();
      if (!w.distro) {
        if (code === REFUSED || code === null || code === -1) return fail('Windows did not install WSL: the administrator prompt was refused or did not open');
        if (before) return fail(`WSL did not install ${WSL_DISTRO} (${code}): its own lines are above`);
        // Windows installed WSL and wants the computer restarted: a step of the install, not its stop (DGO-3530) —
        // the screen says it as one, and the same «Install» goes on from here after the restart
        const reason = 'Windows installed WSL and needs a restart: restart the computer, then open the app — the installation continues from here';
        onLine(`… ${reason}`);
        return { ok: false, phase, reason, restart: true };
      }
    }
  }
  to('files');
  if (installedAt(dir)) onLine(`the office's files are in ${dir} already`);
  else {
    if (fs.existsSync(dir) && fs.readdirSync(dir).length) return fail(`${dir} exists and is not empty: the app installs only into a new folder`);
    // made beside the folder first, under a name that is this run's alone, and moved into place only whole: a clone or
    // a tar cut in the middle leaves no half-filled ~/DigitalOffice for the next try to refuse (it is removed, being ours)
    const stage = `${dir}.unpacking-${process.pid}-${Date.now()}`;
    const drop = () => { try { fs.rmSync(stage, { recursive: true, force: true }); } catch { /* best effort */ } };
    // the version's tag as git clones it — a folder with its .git, like a clone the person makes (DGO-3530)
    onLine(`cloning the office ${version}: git clone --depth 1 --branch v${version} ${REPO_URL}`);
    // git says its progress at every percent: the bar moves with what it receives, and a line is kept a tenth of the
    // way and at the end — not hundreds of them
    const shownAt = {};
    const cloneLine = (line) => {
      const p = gitProgress(line);
      if (!p) { onLine(line); return; }
      if (p.kind === 'Receiving objects') say('files', Math.min(14, PHASE_AT.files + Math.round(p.pct / 9)));
      const last = p.kind in shownAt ? shownAt[p.kind] : -10;
      if (p.pct === 100 ? last !== 100 : p.pct >= last + 10) { shownAt[p.kind] = p.pct; onLine(line); }
    };
    const cloned = await cloneTree(stage, cloneLine);
    let from = `${REPO_URL} (git, tag v${version})`;
    if (!cloned) {
      // no git could clone here: the same tag's archive — the same files, and the difference said where it shows
      drop();
      const url = treeUrl(version);
      from = url;
      onLine(`git could not clone here: the version's archive instead — the same files, without git's history (no git status or git log in that folder; a newer version comes with the app)`);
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
      try {
        fs.mkdirSync(stage, { recursive: true });
        // Windows' own tar by its path: a GNU tar earlier on the PATH reads «C:\…» as a remote host (the second reader)
        const tar = platform === 'win32' && env.SystemRoot ? path.win32.join(env.SystemRoot, 'System32', 'tar.exe') : 'tar';
        const code = await run(tar, ['-xzf', tgz, '-C', stage, '--strip-components=1'], { onLine });
        unlinkTgz();
        if (code !== 0) { drop(); return fail(`unpacking the office failed (tar → ${code})`); }
      } catch (e) { unlinkTgz(); drop(); return fail(`unpacking the office failed: ${e.message}`); }
    }
    try {
      if (!fs.existsSync(path.join(stage, commandIn(stage)))) { drop(); return fail('the downloaded tree has no dgo: not an office'); }
      // GitHub publishes no digest of a tag's archive; what is trusted is the https download from github.com itself.
      // The app's mark is the app's, not the office's code: a clone's `git status` does not list it
      fs.writeFileSync(path.join(stage, MARK), JSON.stringify({ version, at: new Date().toISOString(), from, git: cloned }, null, 2));
      // (best effort: a git template without info/ — git-secrets' hooks-only one — never fails a whole clone)
      if (cloned) {
        try { fs.mkdirSync(path.join(stage, '.git', 'info'), { recursive: true }); fs.appendFileSync(path.join(stage, '.git', 'info', 'exclude'), `\n${MARK}\n`); }
        catch { /* the mark is then one untracked file in git status */ }
      }
      if (fs.existsSync(dir)) {                        // only an empty folder may be replaced (checked before the download;
        if (fs.readdirSync(dir).length) { drop(); return fail(`${dir} filled up during the download: nothing was moved into it`); }
        fs.rmdirSync(dir);                             // asked again now: a Finder .DS_Store may have come meanwhile)
      }
      // on Windows the antivirus may still hold the files it is reading: the move is tried again for half a minute
      for (let i = 0; ; i += 1) {
        try { fs.renameSync(stage, dir); break; } catch (e) {
          if (i >= 15 || !['EPERM', 'EBUSY', 'EACCES'].includes(e.code)) throw e;
          await new Promise((r) => setTimeout(r, 2000));
        }
      }
    } catch (e) { drop(); return fail(`unpacking the office failed: ${e.message}`); }
    onLine(cloned ? `cloned into ${dir} — the tag v${version}, with its .git` : `unpacked into ${dir}`);
  }
  to('engine');
  let n = 0;
  const reading = (line) => {
    onLine(line);
    const link = setupLink(line); if (link && !setup) setup = link;
    const p = phaseOf(line);
    n += 1;
    if (p) to(p);
    if (phase !== 'check' && phase !== 'files') {    // each line nudges the bar of the phase in hand, never past the next
      say(phase, pctIn(phase, n, line));
    }
  };
  if (platform === 'win32') {
    // the office's own preparation of WSL (file permissions on C:, the engine) — once; when it changed WSL's settings
    // it asks for WSL to start again, which on a computer with no other office is the app's to do, and then again
    const prep = [];
    const prepCode = await officeVerb(dir, ['install', 'windows'], { platform, run, env, onLine: (l) => { prep.push(l); reading(l); } });
    if (prepCode !== 0 && !prep.some((l) => /wsl(\.exe)? --shutdown/i.test(l))) return fail(`dgo install windows ended with ${prepCode}`);
    if (prep.some((l) => /wsl(\.exe)? --shutdown/i.test(l))) {
      // its settings (/etc/wsl.conf) are the distro's own, read when it starts: that distro alone starts again —
      // never every distro of the computer (the second reader: Docker Desktop's, a terminal the person has open)
      onLine(`${WSL_DISTRO} starts again so its new settings apply (wsl --terminate ${WSL_DISTRO})`);
      await run('wsl.exe', ['--terminate', WSL_DISTRO], { onLine, timeoutMs: 120000 });
      const again = await officeVerb(dir, ['install', 'windows'], { platform, run, env, onLine: reading });
      if (again !== 0) return fail(`dgo install windows ended with ${again}`);
    }
  }
  const code = await officeVerb(dir, ['run'], { platform, run, env, onLine: reading });
  if (code !== 0) return fail(`${platform === 'win32' ? 'dgo' : commandIn(dir).slice(2)} run ended with ${code}`);
  to('start');
  return { ok: true, setup };
}

/**
 * A verb of the office this app installed, in its folder: on Windows its dgo.cmd through cmd.exe (Node starts no batch
 * file by itself) from the user's own folder, the line in one more pair of quotes as `/s` wants; elsewhere its own
 * command (commandIn: ./dgo, or the alias in a tree of an older version).
 * The words are the app's own plain words (PLAIN_WORD); resolves with the exit code.
 */
function officeVerb(dir, words, { platform = process.platform, run = runLines, env = process.env, onLine = () => {}, timeoutMs = 0 } = {}) {
  if (!words.every((w) => PLAIN_WORD.test(w))) return Promise.resolve(undefined);
  if (platform === 'win32') {
    return run(env.ComSpec || 'cmd.exe', ['/d', '/s', '/c', `""${path.win32.join(dir, 'dgo.cmd')}" ${words.join(' ')}"`],
      { cwd: env.USERPROFILE || os.homedir(), env, onLine, verbatim: true, timeoutMs });
  }
  return run('bash', [commandIn(dir), ...words], { cwd: dir, env, onLine, timeoutMs });
}

/** Start an office this app installed: its `run` in its folder, lines as they come; resolves with the exit code. */
function startIn(dir, onLine, opts = {}) {
  return officeVerb(dir, ['run'], { ...opts, onLine });
}

// ── WHAT THE OFFICE USES (DGO-2799) ──────────────────────────────────────────────────────────────────────────────────
// On Windows everything the office uses is charged to a row of Windows' own («VmmemWSL», the WSL machine), and the
// app's row shows the app alone (the owner, 2026-12-03, at Task Manager: «כל השימוש במשאבים יוצג תחת היישום … ולא
// כמו עכשו שזה תחת VmmemWSL»). Windows moves that row for nobody (DGO-2798), so the app says it itself: the machine's
// memory as Windows counts it — asked of Windows, at once — and, when a person asks, the office's own account by app
// (`machine overview`, which can take a minute on a loaded computer).

/** tasklist's CSV rows → the bytes of the WSL machine's row ("vmmemWSL","16068","Services","0","9,446,152 K"), or null. */
function readTasklist(lines) {
  for (const line of lines) {
    const cells = String(line).match(/"[^"]*"/g);
    if (!cells || cells.length < 5 || !/^"vmmemWSL(\.exe)?"$/i.test(cells[0])) continue;
    const kb = Number(cells[4].replace(/\D/g, ''));       // the digits alone: the grouping mark is the system's own
    if (kb > 0) return kb * 1024;
  }
  return null;
}

/** The WSL machine's memory as Windows counts it — the number Task Manager shows — in bytes, or null. Windows only. */
async function machineMemory({ platform = process.platform, run = runLines, env = process.env } = {}) {
  if (platform !== 'win32') return null;
  const lines = [];
  const code = await run(path.win32.join(env.SystemRoot || 'C:\\Windows', 'System32', 'tasklist.exe'),
    ['/FI', 'IMAGENAME eq vmmemWSL', '/FO', 'CSV', '/NH'], { env, onLine: (l) => lines.push(l), timeoutMs: 15000 });
  return code === 0 ? readTasklist(lines) : null;
}

/**
 * The office's own account (`machine overview`: JSON, among whatever else the run printed) → what the app shows: the
 * machine's memory and processor, and its services by memory, the `top` largest by name. Null when there is no
 * account in the text. Nothing but numbers and names is kept.
 */
function readUsage(text, { top = 8 } = {}) {
  // (no NUL: wsl.exe says its own warnings in UTF-16, and the last byte of one can stand before the account's first line)
  const lines = String(text).split(String.fromCharCode(0)).join('').split(LINE_END);
  const from = lines.findIndex((l) => l.startsWith('{'));
  let to = lines.length - 1;
  while (to >= 0 && !lines[to].trimEnd().endsWith('}')) to -= 1;
  if (from < 0 || to < from) return null;
  let d;
  try { d = JSON.parse(lines.slice(from, to + 1).join('\n')); } catch { return null; }
  const num = (v) => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null);
  const mem = d && d.memory;
  if (!mem || num(mem.used) === null || !num(mem.total)) return null;
  const all = (Array.isArray(d.containers) ? d.containers : [])
    .map((c) => ({ name: String((c && c.name) || '').slice(0, 60), memory: num(c && c.memory && c.memory.used) || 0 }))
    .filter((a) => a.name && a.memory > 0)
    .sort((a, b) => b.memory - a.memory);
  return {
    at: typeof d.generated_at === 'string' ? d.generated_at : '',      // when the office itself measured
    memory: { used: mem.used, total: mem.total },
    swap: { used: num(mem.swap_used) || 0, total: num(mem.swap_total) || 0 },
    cpu: d.cpu ? num(d.cpu.percent) : null,
    services: all.length,
    apps: all.slice(0, top),
  };
}

/**
 * The office's account, asked of the office here by whichever way it is run from — `where` is {dir} (the app's own
 * install), {entry} (the office its record names) or {dgo} (a `dgo` on the PATH). Resolves with readUsage's answer or
 * {error: 'no-office' | 'late' | 'unreadable' | 'ended with N'}; never rejects. Ended after `timeoutMs`.
 */
async function usage(where, { platform = process.platform, run = runLines, env = process.env, timeoutMs = 150000 } = {}) {
  const { code, lines } = await verb(where, ['machine', 'overview'], { platform, run, env, timeoutMs });
  if (code === undefined) return { error: 'no-office' };
  if (code === null) return { error: 'late' };
  return readUsage(lines.join('\n')) || { error: code === 0 ? 'unreadable' : `ended with ${code}` };
}

// a word of a command as cmd.exe carries it unquoted: on Windows the office's entry is a batch file, and the words
// after it are one line cmd reads again — a space, a quote, `&`, `%` or `=` there is more than a letter
const PLAIN_WORD = /^[A-Za-z0-9._@-]+$/;

/**
 * One command of the office here, by whichever way it is run from — `where` is {dir} (the app's own install), {entry}
 * (the office its record names) or {dgo} (a `dgo` on the PATH). Resolves {code, lines}: the exit code — null when it
 * ran past `timeoutMs`, undefined when there is no office to ask or a word is not a plain one — and what it printed.
 * Never rejects.
 */
async function verb(where, words, { platform = process.platform, run = runLines, env = process.env, timeoutMs = 150000 } = {}) {
  const lines = [];
  if (!Array.isArray(words) || !words.length || !words.every((w) => PLAIN_WORD.test(w))) return { code: undefined, lines };
  // WSL_UTF8: wsl.exe then says its own lines in UTF-8 too, like everything the office prints through it
  const opts = { env: { ...env, WSL_UTF8: '1' }, onLine: (l) => lines.push(l), timeoutMs };
  let code;
  if (where && where.dir) {
    // the office this app installed: its own dgo.cmd on Windows (DGO-2843), its own command elsewhere (commandIn)
    code = await officeVerb(where.dir, words, { platform, run, env: opts.env, onLine: opts.onLine, timeoutMs });
  } else if (where && (where.entry || isBatch(where.dgo, platform)) && platform === 'win32') {
    // a recorded office's entry, or the dgo.cmd findDgo found: a batch file, which cmd.exe runs
    code = await run(env.ComSpec || 'cmd.exe', ['/d', '/s', '/c', `""${where.entry || where.dgo}" ${words.join(' ')}"`],
      { ...opts, cwd: env.USERPROFILE || os.homedir(), verbatim: true });
  } else if (where && where.entry) {
    code = await run('bash', [`./${path.posix.basename(where.entry)}`, ...words], { ...opts, cwd: path.posix.dirname(where.entry) });
  } else if (where && where.dgo) {
    code = await run(where.dgo, words, opts);
  }
  return { code, lines };
}

module.exports = { ORIGIN, INSTALL_URL, SUPPORTED, running, comesUp, findDgo, start, originFor, treeUrl, officeDir, installedAt,
  commandIn, checks, systemName, download, runLines, phaseOf, pctIn, setupLink, install, startIn, hasMacTools, PHASES, MARK,
  recordFile, recorded, trustedPlace, startOffice, readTasklist, machineMemory, readUsage, usage, verb,
  LATEST_URL, DOWNLOAD_PAGE, latestFrom, versionNewer, wslState, installWsl, officeVerb, WSL_DISTRO, REFUSED,
  REPO_URL, gitClone, findOnPath, inOneDrive, wslCheck, gitProgress, pathDirs, mayNotAnswer, installedAtSoon, thereSoon };
