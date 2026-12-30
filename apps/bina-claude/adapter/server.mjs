// apps/bina-claude/adapter/server.mjs — agent.v1 (context/dgo/agent-contract.md) over the official Claude
// desktop app (DGO-1298).
//
// The office's agents speak ONE contract. azaria serves it over the DeepSeek Harness; this serves the
// same routes over THE Claude of the office — the official desktop app in bina-claude-desktop, signed in
// to the owner's account — so `dgo agent --app bina-claude …`, Azaria, n8n and any other caller start,
// list, message and follow the very sessions the owner sees on its screen (owner, 2026-11-03: «כל מה
// שאני יכול לעשות מתצוגה אני … יכול לעשות מהשורת פקודה»).
//
// A session IS the app's: its id is the app's own (`local_…`, the id of its sidebar and session tools).
//   read   — the app's files, on the shared volume (/data/desktop is the app's HOME):
//            .config/Claude/claude-code-sessions/*/*/local_*.json   the app's record of each session
//            .claude/projects/*/<cliSessionId>.jsonl                its Claude Code transcript
//            .claude/sessions/<pid>.json                            live: busy|idle, per running session
//   write  — `desktop/drive` inside the app's container (docker exec): the app's own entry points
//            (claude://code/new, claude://code/continue) and the Return key — the owner's own gestures.
// Nothing here holds or reads a credential, and nothing here runs Claude itself.
//
// No dependencies: node's own http, child_process and fs.
import http from "node:http";
import { spawn } from "node:child_process";
import fs from "node:fs";
import crypto from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { StringDecoder } from "node:string_decoder";
import { createSpanStore, liveSessions } from "./spans.mjs";
import { createFlowTell } from "./flowtell.mjs";
import { TILE_EN, accountName, createWatch, desktopSignIn, desktopSignInLog, desktopToken, logMark, startRefused } from "./signin-watch.mjs";
import { APP_ID, TILE, desktopContainer } from "./identity.mjs";
import { createDialogs, errorOf } from "./dialog.mjs";
import { accountEmail, createHomeFolder, currentAccount, recordsOf } from "./home-folder.mjs";
import { capOf, createTurnQueue, maxAgeOf, LEFT_TRIES } from "./turn-queue.mjs";
import { createWrites, changedOf, everyRecord, orphansOf, DEFAULT_DAYS as DEFAULT_WRITE_DAYS } from "./writes.mjs";
import { bounded, contextStep, shrink, textOf, windowOf } from "./records.mjs";
import { BRIEF, createPool, isBrief, setOf, targetOf, wordsOf } from "./pool.mjs";
import { pacer } from "./pace.mjs";
import { keepLevel } from "./settings-effort.mjs";
import { PLANS_SOURCE,PRICES_SOURCE, WINDOW_MS, createTally, planPrice, rateFrom } from "./usage-cost.mjs";

const PORT = Number(process.env.BINA_CLAUDE_ADAPTER_PORT || 3091);
const STATE = process.env.BINA_CLAUDE_STATE || "/data/bina-claude";
const TOKEN_FILE = process.env.AGENT_TOKEN_FILE || `${STATE}/api-token`;
const OFFICE = process.env.BBOX_REPO_HOST || "/workspace/office";
// The app's HOME as this container sees it (docker-compose.yml: the volume's `desktop` folder).
const DESK = process.env.BINA_CLAUDE_DESKTOP_HOME || "/data/desktop";
// This copy's own desktop (identity.mjs): bina-claude-desktop-<office>, or an instance's bina-claude-2-desktop-<office>.
const DESKTOP = desktopContainer();
// The checkout is mounted at the same path in both containers, so the driver runs from it.
const DRIVE = path.join(OFFICE, "apps", "bina-claude", "desktop", "drive");
// The driver's source goes in as text (DGO-1684, at the driving call), and Linux takes at most 128 KiB in ONE argument
// (MAX_ARG_STRLEN) while the whole command line takes ~2 MB. At 114.5 KiB the driver had no room for the close of the
// app's toasts that kept the group deaf (DGO-3344), so it travels in parts of at most DRIVE_PART bytes, cut at line
// ends, and is joined inside: `python3 -I -c <join> <part>… <verb>…`. The driver sees its own argv as before.
const DRIVE_PART = 100 * 1024;
export function driverArgs(source) {
  const parts = [];
  let part = "", bytes = 0;
  for (const line of source.split(/(?<=\n)/)) {
    const n = Buffer.byteLength(line);
    if (part && bytes + n > DRIVE_PART) { parts.push(part); part = ""; bytes = 0; }
    part += line; bytes += n;
  }
  if (part || !parts.length) parts.push(part);
  return ["-I", "-c", `import sys; exec(compile("".join(sys.argv.pop(1) for _ in range(${parts.length})), "drive", "exec"))`,
          ...parts];
}
const VERSION = "0.5.0";
const startedAt = Date.now();

// Read by the entry point (main() below), never at import: test_signout.mjs imports this file for its one
// pure function, and a test has no office token to read.
let TOKEN = "";

class Fail extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}
const now = () => new Date().toISOString();
const iso = (ms) => (ms ? new Date(ms).toISOString() : null);

// ── the app's sessions, read from its files ───────────────────────────────────────────────────────
// the signed-in account's sessions (another's the app cannot open), each parsed again only when its file changed
const parsedRecords = new Map();
const records = () => recordsOf(DESK, parsedRecords);

// Live state, by the app's id: Claude Code keeps one file per running session and drops it on exit.
// Its status is busy (a turn runs), waiting (a question or an approval is open on the owner's screen —
// still inside the turn) or idle. A process killed with the app leaves its file behind, and this
// container cannot see the app's processes: a file older than the running app's own SingletonLock (made
// when it started) is from a life of the app that is over. Of two files for one session, the newer.
const MID_TURN = new Set(["busy", "waiting"]);
function live() {
  let since = 0;
  try { since = fs.lstatSync(path.join(DESK, ".config/Claude/SingletonLock")).mtimeMs - 5000; } catch { /* not running */ }
  const out = new Map();
  for (const f of fs.globSync(path.join(DESK, ".claude/sessions/*.json"))) {
    try {
      const j = JSON.parse(fs.readFileSync(f, "utf8"));
      if (!j.hostSessionId || (since && (j.startedAt || 0) < since)) continue;
      j._file = path.basename(f);                     // which file: the cap's dead-file verdict is by file (deadFile)
      const had = out.get(j.hostSessionId);
      if (!had || (j.startedAt || 0) > (had.startedAt || 0)) out.set(j.hostSessionId, j);
    } catch { /* mid-write */ }
  }
  return out;
}

// ── the office timeline's lane: every Claude session here, as spans (spans.mjs; DGO-1684) ────────────
// The desktop app's own Claude Code sessions — the only Claude of this app. Their processes are in the app's
// container, so a live file is current when it is newer than the running app (its SingletonLock).
const spans = createSpanStore({ roots: [
  { where: "desktop", home: DESK,
    live: () => {
      let since = 0;
      try { since = fs.lstatSync(path.join(DESK, ".config/Claude/SingletonLock")).mtimeMs - 5000; } catch { return new Map(); }
      return liveSessions(DESK, (j) => (j.startedAt || 0) >= since);
    },
    names: () => new Map([...records().values()].filter((r) => r.cliSessionId)
      .map((r) => [r.cliSessionId, { id: r.sessionId, title: r.title || "" }])) },
] });
// …and every turn that opens or closes, told on the office's event stream (flowtell.mjs, DGO-1885) — on its own
// clock, never on the timeline's reads (the screen asks for up to 7 days at once), so an instance no lane reads
// (bina-claude-2 has none) tells too. The same 60 s delta read the timeline makes every 5 s (a directory listing and
// a stat per transcript); no flowpub mounted is no read at all.
const flow = createFlowTell();
if (fs.existsSync(process.env.FLOWPUB || "/opt/dgo/flowpub.py")) {
  setInterval(() => {
    try { flow.observe(spans.read({ since: Date.now() - 60000, limit: 2000 }).spans); } catch { /* the next tick */ }
  }, 15000).unref();
}

// A sign-in that is lost is never silent (signin-watch.mjs; DGO-1684): once a minute, the desktop app's ONE
// sign-in; a notice that rings the owner's phone, with the step, when it was signed in and is signed out.
// …and a sign-in claude.ai refuses as too old (`stale`, DGO-3526), at its first reading — on Exampleu it stood an hour
// before the app signed itself out — and the account it is on, recorded, its move to another one a notice of its own.
// A signed-out app reads the stale face as unknown: its own notice says it then.
const watch = process.env.BINA_CLAUDE_SIGNIN_WATCH === "off" ? null : createWatch({
  read: () => { const lg = login(); return { desktop: lg.logged_in, stale: lg.logged_in === false ? null : !lg.stale }; },
  account: () => { const uuid = currentAccount(DESK); return uuid ? { uuid, email: accountEmail(DESK, uuid) } : null; },
  detail: () => ({ blocked: !!(staleNow() || {}).blocked }),
  stateFile: path.join(STATE, "signin-watch.json"),
  notifications: (process.env.NOTIFICATIONS_URL || "http://notifications:8977").replace(/\/+$/, ""),
  office: process.env.DEPLOYMENT_NAME || "",
});
if (watch) watch.start(Number(process.env.BINA_CLAUDE_SIGNIN_WATCH_MS) > 0 ? Number(process.env.BINA_CLAUDE_SIGNIN_WATCH_MS) : 60000);

// The office's folder is where a new session opens, from the first sign-in on (home-folder.mjs; DGO-1920).
if (process.env.BINA_CLAUDE_HOME_FOLDER !== "off") {
  createHomeFolder({
    desk: DESK,
    folders: [...new Set([OFFICE, "/workspace/office"])],
    stateFile: path.join(STATE, "home-folder.json"),
    signedIn: () => login().logged_in,
    drive: (args) => drive(args, ""),
  }).start();
}

// A dialog that stands over the app is said (dialog.mjs; DGO-4341): by health, and by one notice on the board.
const dialogs = createDialogs({ noteFile: path.join(DESK, ".bina-claude-drive.dialog"), stateFile: path.join(STATE, "dialog.json"),
                                post: noticeOf, office: process.env.DEPLOYMENT_NAME || "" });

function transcriptOf(rec) {
  if (!rec.cliSessionId) return null;
  return fs.globSync(path.join(DESK, ".claude/projects/*", `${rec.cliSessionId}.jsonl`))[0] || null;
}

function summary(rec, state) {
  const sid = rec.sessionId, line = turns.qids(sid), from = promiseOf(sid) || turns.promiseOf(sid);
  const stopped = stoppedOf(rec, state);
  return {
    // a session taken from the warm pool is named by its request, never by the pool's brief (DGO-3349)
    id: sid, title: (pool && pool.titleOf(sid)) || rec.title || "", running: !!state && MID_TURN.has(state.status), blank: false,
    waiting_for: (state && state.status === "waiting" && (state.waitingFor || "the owner")) || null,
    // since when, and — a question (DGO-3597) — what it asks and its options, once read off its page (watchWaits)
    waiting_since: (state && state.status === "waiting" && iso(Number(state.statusUpdatedAt) || 0)) || null,
    // opened in another permission mode than its start asked: {asked, got} (modeOff, DGO-3863)
    ...(modeOffOf.has(sid) ? { mode_mismatch: modeOffOf.get(sid) } : {}),
    ...(effortOffOf.has(sid) ? { effort_mismatch: effortOffOf.get(sid) } : {}),
    ...(waitOf(sid, state) && waitOf(sid, state).question ? { question: waitOf(sid, state).question } : {}),
    created_at: iso(rec.createdAt), updated_at: iso(rec.lastActivityAt || rec.createdAt), preset: "claude-desktop",
    permissions: rec.permissionMode || null, model: rec.model ? { provider: "anthropic", model: rec.model } : null,
    effort: rec.effort || null, context: contextOf(rec),
    goal: null, todos: [], turns: rec.completedTurns || 0, tokens: {}, cwd: rec.cwd || null,
    // `live`: its process is up, in a turn or resting between his messages — «all the running sessions» to him (DGO-3976)
    claude_session: rec.cliSessionId || null, archived: !!rec.isArchived, live: !!state && !deadFile(state),
    // the line (turn-queue.mjs, DGO-2126): what waits for this session (`line`, the ids its senders were given, in
    // order; `line_places`, each one's place in the whole line; `line_place`, the first's) and what the line gave up
    // on (`line_failed`, a day); the promise it was started from (a day too)
    queue: line.length, line, line_places: line.map((q) => turns.placeOf(q)), line_place: turns.place(sid),
    line_failed: turns.failedFor(sid), ...(from ? { from } : {}),
    // a turn with no step for HUNG_MS (DGO-3169): since its last step, and its last tool call
    ...(hung.has(sid) ? { hung: { since: iso(hung.get(sid).since), last_tool: hung.get(sid).tool,
                                  idle_min: Math.round((Date.now() - hung.get(sid).since) / 60000) } } : {}),
    // it stopped mid-work — the account's limit, or killed mid-turn — and nothing of it moved since (stops.py, DGO-3646)
    ...(stopped ? { stopped } : {}),
    // its «busy» file is a killed process's (deadFile: the desktop's /proc has no such process): `running` stays as the
    // file says for every other reader, and stops.py reads this as no turn (DGO-3646 — measured 2026-12-18: a session's
    // `claude` killed while the app ran on said «running» for minutes after the app recorded «exited with code 137»)
    ...(state && MID_TURN.has(state.status) && deadFile(state) ? { process_gone: true } : {}),
  };
}

// How much of its model's context window a session uses (DGO-2575: the ring beside the run mode, COMPOSER-MAP.md):
// {used, window} in tokens, or null when either side is not known — never a guess. `used` is what the session's
// transcript parser last settled (records.mjs contextStep: the app's own rule), so a summary never reads a transcript
// for it: the parser keeps one number, from the bytes it reads anyway. Only a conversation someone reads (/messages)
// or follows (/events, refreshed every second) has a parser that is current; the others say null — a list of 88
// sessions costs 88 Map lookups, and a parser nobody refreshed for CURRENT may be behind its transcript, so it says
// nothing either. `window` is the model's in the app's live catalog, for the model the record names (the one its next
// turn runs on): read only for a session whose parser is current — the open conversations, a handful.
const CURRENT = 10000;
function contextOf(rec) {
  const p = parsers.get(rec.sessionId);
  if (!p || typeof p.context !== "number" || Date.now() - p.used > CURRENT) return null;
  const window = windowOf(rec.model, catalogListed());   // a model marked disabled since is still its session's
  return window ? { used: p.context, window } : null;
}

// A session a caller created before its first message (`dgo agent new` posts the session, then the
// text): the app has no blank session, so it is a promise of one until the text starts it.
const pending = new Map();   // pending id → {at, start: the in-flight start, id once started, began: when it began}
const delivered = new Map(); // app id → {at, seq}: when this adapter delivered, and the events it had then

setInterval(() => {            // a promise nobody kept: forgotten after a day
  for (const [k, v] of pending) if (Date.now() - v.at > 86400000 && !turns.place(k)) pending.delete(k);
}, 3600000).unref();
// the promise an app session was started from (a pending id), while this adapter knows it
const promiseOf = (sid) => { for (const [k, v] of pending) if (v.id === sid) return k; return null; };

// How many turns run at once (turn-queue.mjs, DGO-2126): the app's sessions in a turn (busy, or waiting on the owner —
// its process stays), started here or on the app's screen, plus a turn this adapter delivered that the app does not
// show yet (until it shows it, 20 s at most). A worker's turn asked for at the cap waits in the line, and the sender
// is told. The cap counts only the WORKERS' (DGO-3169): never a turn the owner asked for (turns.owned: his console's
// chat, his group), nor one that stopped moving (hung, below) — it holds nothing a worker could use.
// What the driver answers when it pressed nothing (a retry may go again); every other failure — not
// confirmed, no answer — may have been delivered. Here, above the line: it reads this when it loads.
// a mode the app asked its person to confirm, on a cold start (startSession): {mode, at, why} — see there
const MODE_HOLD_MS = Math.max(60000, Number(process.env.BINA_CLAUDE_MODE_HOLD_MS ?? 1800000) || 1800000);
let modeHeld = null;
// a cold start the app opened in ANOTHER mode than asked (modeOff, DGO-3863): the last one {id, asked, got, at}, how
// many since this door started, and each such session's {asked, got} for its summary
let modeOffLast = null, modeOffCount = 0;
const modeOffOf = new Map();
// (`account-refused`: the app made no session of it — Anthropic refused its account a token, startSession; `signin-stale`:
// none was started on a sign-in claude.ai refuses as too old, staleFail — DGO-3526)
const UNSENT = new Set(["no-text", "not-sent", "dropped", "stale", "locked", "busy", "waiting", "no-window", "no-app", "no-app-session", "not-focused", "no-session", "no-exec", "view-crashed", "mode-unconfirmed", "account-refused", "signin-stale"]);
// what the line tries again (pressed nothing) — and logs itself, its first try and every tenth (turn-queue.mjs): never
// a session that is gone, nor one the app holds for its person's yes, nor one its account was refused for (each try
// types it into the app again, to the same refusal); also what saidRefused leaves to the line. Nor a start whose
// model the app marks disabled (`modelOff`): nothing a minute changes — said at once, with its words, never tried for
// half an hour and dropped as «stale» (the reader). Nor a sign-in too old: a person's sign-in ends it, not a minute
const lineRetries = (e) => UNSENT.has(e.code) && !e.modelOff && !["no-session", "mode-unconfirmed", "account-refused", "signin-stale"].includes(e.code);
// What the line TYPES AGAIN (DGO-3982): a start whose text was typed on the New page and never sent — «left-in-composer»,
// the drive's `left`: one of the steps after the text (the folder, the model, the focus, the read of the box) was not
// done in the drive's time. It was the end of its message: on the HP, 2026-12-22 16:41Z – 12-23 11:11Z, 36 of 42 refused
// starts, under twelve different reasons. The next try carries the very same text into the same box, which then holds
// ONE copy whichever way it is filled — the app's link writes only into an empty box, and a paste replaces what an
// earlier call noted it left there (drive fill: resting_text, ours_here); the group's relay has tried such a start once
// more on that ground since DGO-3538 (route.py once_more, composer_again). Never a text left in a warm-pool session's
// box (`touched`: the app's sidebar shows it there, and a person may send it), never a message to a session (its box is
// where its person types), never a start the app already shows more than once («shown-twice», leftBecame: a code of its
// own, so no sender takes it for a text that may be typed again — the group's relay opens «left-in-composer» once more).
// THE SAME BOX means the New page's: such a try never takes a warm-pool session (startSession `cold`) — delivered
// there, its text would rest unsent on the New page with nobody watching it (the second reader).
// BINA_CLAUDE_LEFT_TRIES=1 turns all of it off: the refusal goes to its sender as it always did.
const leftOnNewPage = (e) => !!e && e.code === "left-in-composer" && !e.touched && LEFT_TRIES > 1;
const leftNote = (place) => `#${place} in line: the app took its text on the New page and did not send it — the same ` +
  "words go there again by themselves, and it becomes its session then";
// The same start asked again while the line still holds its text (a caller whose answer never came back, asking after
// the call it gave up on ended): its promise, never a second start beside the one the line types (the second reader).
// By what its caller itself said (`said`, as startsSaid), kept on the line's item — on disk, so after a restart too —
// and for as long as the item is in the line: waiting, or being typed this very moment (the second reader: answered
// «locked» while the line typed it, its caller asked once more after it was sent, and made a second conversation).
const leftWaiting = (said) => turns.leftOf(said);
const MAX_TURNS = capOf(process.env.BINA_CLAUDE_MAX_TURNS, (m) => console.error(m));
const midTurn = (st, id) => { const s = st.get(id); return !!s && MID_TURN.has(s.status); };
function turnsNow() {
  const st = live(), now = Date.now(), out = { running: 0, owner: 0, workers: 0 };
  const add = (id) => { out.running++; if (turns.owned(id)) out.owner++; else if (!hung.has(id)) out.workers++; };
  for (const [id, s] of st) if (MID_TURN.has(s.status) && !deadFile(s)) add(id);
  const counted = new Set();
  for (const [id, s] of st) if (MID_TURN.has(s.status) && !deadFile(s)) counted.add(id);
  for (const [id, d] of delivered) {
    if (midTurn(st, id)) d.shown = true;                 // the app shows it: counted above from now on
    else if (!d.shown && now - d.at < 20000) { add(id); counted.add(id); }
  }
  // …and a message of this door being typed or confirmed (DGO-3303): its turn begins with its Return, before the app
  // shows it — while the hand passed from call to call, the cap read none of them and N went at once (the reader)
  for (const d of inFlight) {
    if (d.phase !== "running") continue;
    if (d.verb === "send" && d.target && !counted.has(d.target)) { add(d.target); counted.add(d.target); }
    // a new conversation the app is still making: its turn runs from Return, its session not yet known (the reader)
    if (d.verb === "new") { out.running++; if (d.owner) out.owner++; else out.workers++; }
  }
  return out;
}
const activeTurns = () => turnsNow().workers;
// the session a line item will reach: a "send" names it; a "new" once its promise was kept has one too
const sessionOf = (it) => (it.kind === "new" ? (pending.get(it.target) || {}).id : it.target) || null;
// Live files a killed process left behind (an app that lost a `claude` to the memory killer keeps its «busy» file):
// never a turn that runs, or the cap would hold a slot for it until the app restarts. The desktop's own /proc says
// which (`drive live`; this container cannot see those processes) — asked every minute, and while turns wait at the
// cap, at most once a minute, pressing nothing and taking no lock.
let deadLive = new Set(), deadAskedAt = 0;
// The one road that gives the app work, drive's hand-off, goes only in the app's own session, its bus and keyring
// (DGO-1684). `drive live` says whether that session is found, and health grades the door by it: the Dell's door
// answered ok:true for days while every new and send was refused «no-app-session» (2026-12-10,
// issues/the-dells-claude-door-says-ok-in-health-while-it-cannot-take-a-single-message.yaml). null until the first answer.
let handoff = { session: null, checked_ms: 0 };
// The verdict counts for the cap, the line's readiness and a session's stopped mark (process_gone, DGO-3646) only —
// everywhere else the files are read as they are — and
// never against a file written in the last two minutes: a process that runs writes its own (DGO-2126).
const deadFile = (s) => !!s && deadLive.has(`${s._file}:${s.startedAt ?? null}`) &&
  Date.now() - (Number(s.updatedAt) || Number(s.statusUpdatedAt) || 0) > 120000;
// The cap of LIVE sessions (`drive reap`, DGO-2620): every 5 minutes the idle sessions beyond BINA_CLAUDE_MAX_SESSIONS
// lose their process (the app resumes one on its next message). The app's own eviction never runs here while Remote
// Control is on, and the HP carried 42 idle processes (2.9 GB) into a full machine. 0 = no cap.
const MAX_SESSIONS = Math.max(0, Number(process.env.BINA_CLAUDE_MAX_SESSIONS ?? 8) || 0);
// …and FEWER when the machine is short of memory (msg 2299, DGO-2145): eight live sessions are ~2 GB of the HP's 12, and
// with every other app of the office in the rest the swap filled and C: answered with read errors — updates and builds
// failed all night. So each round reads the machine's memory (a container's /proc/meminfo is the VM's): with less than
// BINA_CLAUDE_TIGHT_AVAIL_MB available, or the swap more than 85% used, at most BINA_CLAUDE_MAX_SESSIONS_TIGHT keep a
// process. A busy or waiting session is never ended (the driver ends idle ones only); an ended one resumes on its next
// message.
const TIGHT_SESSIONS = Math.max(1, Number(process.env.BINA_CLAUDE_MAX_SESSIONS_TIGHT ?? 4) || 4);
const TIGHT_AVAIL_MB = Math.max(0, Number(process.env.BINA_CLAUDE_TIGHT_AVAIL_MB ?? 2560) || 2560);
// …and fewer still when it is CRITICAL — under a quarter of that, or short with the swap more than 97% used (DGO-3322): on 12-14
// the HP had 283 MB available, swap full, load 14, and four idle sessions met the tight cap of four, so nothing was
// ended; the same reaper at a cap of two freed 210 MB.
const CRITICAL_SESSIONS = Math.max(1, Number(process.env.BINA_CLAUDE_MAX_SESSIONS_CRITICAL ?? 2) || 2);
export function liveCapOf(mem, most = MAX_SESSIONS) {
  if (mem.critical) return Math.min(most, TIGHT_SESSIONS, CRITICAL_SESSIONS);
  return mem.tight ? Math.min(most, TIGHT_SESSIONS) : most;
}
const MEMINFO = process.env.BINA_CLAUDE_MEMINFO || "/proc/meminfo";   // tests: a file of their own
export function memoryNow(text) {
  try {
    const kb = {};
    for (const line of (text ?? fs.readFileSync(MEMINFO, "utf8")).split("\n")) {
      const m = /^(\w+):\s+(\d+)/.exec(line);
      if (m) kb[m[1]] = Number(m[2]);
    }
    const avail = Math.round((kb.MemAvailable || 0) / 1024), swapTotal = Math.round((kb.SwapTotal || 0) / 1024);
    const swapUsed = swapTotal - Math.round((kb.SwapFree || 0) / 1024);
    if (!kb.MemTotal) return { tight: false };
    const swap = swapTotal > 0 ? swapUsed / swapTotal : 0;
    // (a full swap beside plenty available is old pages nobody asked back, not a machine out of memory: the Dell on
    // 12-30 had 8,469 MB available, swap 98.6% and no swapping, and was held at two sessions — DGO-3360)
    return { tight: avail < TIGHT_AVAIL_MB || swap > 0.85,
             critical: avail < TIGHT_AVAIL_MB / 4 || (swap > 0.97 && avail < TIGHT_AVAIL_MB),
             avail, swapUsed, swapTotal };
  } catch { return { tight: false }; }
}
// …and by the APP'S CONTAINER too, which holds every session and has a limit of its own (DGO-3349): /proc/meminfo is the
// VM's, and on the Dell it said 7.5 GB available while bina-claude-desktop sat at 4,056 of its 4,096 MB, swapping, at the
// cap's full eight. Room under BOX_TIGHT_MB is tight, under half of it critical — the same caps as the machine's. And
// its SWAP: the room counts reclaimable cache (memOf), but a container that pushed its processes' memory to swap rather
// than drop that cache is short all the same (the Dell, 10:0xZ: 928 MB swapped with 962 MB of inactive cache) — swap
// over a quarter of its limit is tight, over half critical (the second reader).
const BOX_TIGHT_MB = Math.max(0, Number(process.env.BINA_CLAUDE_BOX_TIGHT_MB ?? 1024) || 0);
export function boxOf(m, tightMb = BOX_TIGHT_MB) {
  if (!m || !(m.max > 0) || !(m.current >= 0) || !tightMb) return { tight: false, critical: false };
  const room = m.max - m.current, swap = m.swap || 0;
  return { tight: room < tightMb || swap > m.max / 4, critical: room < tightMb / 2 || swap > m.max / 2, room, swap };
}
async function reapIdle() {
  if (!MAX_SESSIONS) return;
  let source;
  try { source = fs.readFileSync(DRIVE, "utf8"); } catch { return; }
  const vm = memoryNow();
  const box = boxOf(poolMem = (await desktopMemory()) || poolMem);
  const mem = { ...vm, tight: vm.tight || box.tight, critical: vm.critical || box.critical };
  const cap = liveCapOf(mem);
  const why = box.tight ? ` — the app's container is short of memory: ${box.room} MB of room${box.swap ? `, ${box.swap} MB in swap` : ""}` :
    vm.tight ? ` — the machine is short of memory: ${vm.avail} MB available, swap ${vm.swapUsed} of ${vm.swapTotal} MB` : "";
  const p = spawn("docker", ["exec", "-u", "abc", "-e", "HOME=/config", DESKTOP, "python3", ...driverArgs(source), "reap",
                             String(cap)], { stdio: ["ignore", "pipe", "ignore"] });
  let out = "";
  const kill = setTimeout(() => p.kill("SIGKILL"), 30000);
  p.stdout.on("data", (d) => { out += d; });
  p.on("error", () => clearTimeout(kill));
  p.on("close", () => {
    clearTimeout(kill);
    try {
      const j = JSON.parse(out.trim().split("\n").pop());
      if (j && j.ok && j.ended && j.ended.length)
        console.error(`[bina-claude] at most ${cap} live sessions${why}: ended ${j.ended.map((e) => `${e.session} (idle ${Math.round(e.idle_s / 60)} min)`).join(", ")}`);
      // REFUSED (DGO-3349): the app's AppArmor refuses every signal to its sessions; it is said and counted — the door's
      // health carries it — and the process is left running: nothing goes around that boundary (the conductor's D32)
      reaped.refused = j && j.ok && Array.isArray(j.refused) ? j.refused.length : 0;   // this round's, never the last one's
      reaped.at = Date.now(); reaped.cap = cap; reaped.room = box.room ?? null;
      if (reaped.refused) {
        reaped.total += reaped.refused;
        console.error(`[bina-claude] OVER THE CAP of ${cap} live sessions${why}: the app refused to end ${reaped.refused} idle ` +
          `session(s) (${j.refused.map((e) => `${e.session}: ${e.error}`).join(", ")}) — left running; issues/the-live-session-cap-cannot-end-…`);
      }
    } catch { /* no answer: the next round asks again */ }
  });
}
// the last round's refusals (idle sessions over the cap the app would not let end), all since this door started, the
// round's cap and the app's container's room. SAID, never acted on another way: ending a session's process the app's
// way is its Archive, which also hides it — the owner's decision (the issue), not this door's
const reaped = { refused: 0, total: 0, at: 0, cap: null, room: null };
let asking = false;   // one `drive live` at a time: a slow one (a swapping machine) is never joined by the next
function askDead() {
  if (asking) return;
  deadAskedAt = Date.now();
  let source;
  try { source = fs.readFileSync(DRIVE, "utf8"); } catch { return; }
  asking = true;
  const p = spawn("docker", ["exec", "-u", "abc", "-e", "HOME=/config", DESKTOP, "python3", ...driverArgs(source), "live"],
                  { stdio: ["ignore", "pipe", "ignore"] });
  let out = "";
  // 100 s: asked every minute, an answer that slow is still inside the three health allows. At 20 s every ask was killed on
  // the HP at a load of 100 — the exec and python's own start took 17 — and a well desktop read «no-answer» (DGO-3360)
  const kill = setTimeout(() => p.kill("SIGKILL"), 100000);
  p.stdout.on("data", (d) => { out += d; });
  p.on("error", () => { clearTimeout(kill); asking = false; });
  p.on("close", () => {
    clearTimeout(kill);
    asking = false;
    try {
      const j = JSON.parse(out.trim().split("\n").pop());
      if (j && j.ok && Array.isArray(j.dead)) deadLive = new Set(j.dead.map((d) => `${d.file}:${d.startedAt}`));
      if (j && j.ok && typeof j.session === "boolean") handoff = { session: j.session, checked_ms: Date.now() };
    } catch { /* no answer: what was known stays */ }
  });
}
// A session the account's usage limit cut goes on by itself once the window has reset (wake-cut.py, DGO-2887): on
// 2026-12-04 four sessions stayed dead 4½ hours after «You've hit your session limit · resets 7:10pm», each looking
// idle. Every 5 minutes the waker runs from the checkout (a fix to it needs no restart of this adapter) and sends each
// due cut one message through this very adapter, so the line's cap holds. Its own log keeps a cut from going twice.
const WAKE_CUT = path.join(OFFICE, "apps", "bina-claude", "wake-cut.py");
let waking = false;
function wakeCut() {
  if (waking || !fs.existsSync(WAKE_CUT)) return;
  waking = true;
  const p = spawn("python3", ["-I", WAKE_CUT, "--apply", "--quiet"], { stdio: ["ignore", "pipe", "pipe"] });
  const kill = setTimeout(() => p.kill("SIGKILL"), 10 * 60 * 1000);
  const say = (d) => { for (const l of String(d).split("\n")) if (l.trim()) console.error(`[bina-claude] wake-cut: ${l}`); };
  p.stdout.on("data", say);
  p.stderr.on("data", say);
  p.on("error", () => { clearTimeout(kill); waking = false; });
  p.on("close", () => { clearTimeout(kill); waking = false; });
}

// A session that stopped mid-work — cut by the account's limit, or killed mid-turn by a restart (stops.py, DGO-3646):
// on 2026-12-17 ten died in two app restarts and four more at the weekly limit; none wrote a line on its item, none was
// resumed, and after the account switch nothing could resume them. Every 5 minutes stops.py runs from the checkout and
// writes one line on each new stop's item; `GET /v1/stopped` lists them («נעצרו», every account's), `POST
// /v1/stopped/<id>/resume` opens a new session from the transcript through this very door, and a session of the
// signed-in account that stopped says `stopped` in its summary, so the desk ends a promise its maker can no longer keep.
const STOPS = path.join(OFFICE, "apps", "bina-claude", "stops.py");
const STOPPED = path.join(STATE, "stopped.json");
function runStops(args, limitS = 600) {
  return new Promise((resolve) => {
    if (!fs.existsSync(STOPS)) return resolve({ code: 127, out: "", err: "stops.py is not in the checkout" });
    const p = spawn("python3", ["-I", STOPS, ...args], { stdio: ["ignore", "pipe", "pipe"] });
    const out = [], err = [];
    const kill = setTimeout(() => p.kill("SIGKILL"), limitS * 1000);
    p.stdout.on("data", (d) => out.push(d));
    p.stderr.on("data", (d) => err.push(d));
    const end = (code) => { clearTimeout(kill); resolve({ code: code ?? 1, out: Buffer.concat(out).toString("utf8"),
                                                          err: Buffer.concat(err).toString("utf8") }); };
    p.on("error", () => end(127));
    p.on("close", end);
  });
}
let stopsRunning = false;
async function stopsRound() {
  if (stopsRunning) return;
  stopsRunning = true;
  try {
    const { out, err } = await runStops(["round", "--apply", "--quiet"]);
    for (const l of `${out}\n${err}`.split("\n")) if (l.trim()) console.error(`[bina-claude] stops: ${l}`);
  } finally { stopsRunning = false; }
}
// stops.py's last snapshot, read again when it changes: {session id: {kind, at, why, cli, item}}. One older than
// STOPPED_FRESH_MS says nothing — a round that fails every time, or the round turned off, never leaves a session
// «stopped» for good (the second reader)
let stoppedCache = { mtime: 0, at: 0, by: {} };
const STOPPED_FRESH_MS = 15 * 60000;
function stoppedOf(rec, state) {
  if (!rec || process.env.BINA_CLAUDE_STOPS === "off") return null;
  if (state && MID_TURN.has(state.status) && !deadFile(state)) return null;   // in a turn — unless its process is gone
  try {
    const m = fs.statSync(STOPPED).mtimeMs;
    if (m !== stoppedCache.mtime) {
      const j = JSON.parse(fs.readFileSync(STOPPED, "utf8"));
      stoppedCache = { mtime: m, at: Date.parse(j.at) || 0, by: j.stopped || {} };
    }
  } catch { return null; }
  if (Date.now() - stoppedCache.at > STOPPED_FRESH_MS) return null;
  const s = stoppedCache.by[rec.sessionId];
  // seen stopped by the round, and nothing of it moved since: a session woken after the round is not stopped
  return s && Number(rec.lastActivityAt || 0) <= stoppedCache.at ? s : null;
}

// ── a turn that stopped moving (DGO-3169; issues/a-claude-turn-hung-on-one-tool-call-holds-one-of-the-four-turn-…) ──
// Measured 2026-12-10: local_ccaa8b8b's turn called mcp__Claude_Browser__preview_start at 2026-12-09 20:28Z and the call
// never returned. For 9 h it held one of the four slots and asked nothing, and nothing in the office noticed. A busy
// turn's step is its transcript's last timestamped entry — not a message queued into it nor the app's own lines (a
// title), which the app keeps writing into a hung turn — or a write of one of its subagents. With no step for
// BINA_CLAUDE_HUNG_MIN minutes (20) it is HUNG: named with its last tool call (health, its summary → `dgo agent list`)
// and not counted toward the cap. Past BINA_CLAUDE_HUNG_CANCEL_MIN (60; 0 = never) its turn is cancelled — Esc, as the
// owner stops one — once; the session stays. A turn waiting on a person is never hung: `waiting_for` says what it is.
const minutesOf = (name, dflt) => { const v = String(process.env[name] ?? "").trim(); return (/^\d{1,5}$/.test(v) ? Number(v) : dflt) * 60000; };
const HUNG_MS = Math.max(60000, minutesOf("BINA_CLAUDE_HUNG_MIN", 20));
const HUNG_CANCEL_MS = minutesOf("BINA_CLAUDE_HUNG_CANCEL_MIN", 60);
let hung = new Map();                // app session → { since: its last step (ms), tool: its last tool call }
const steps = new Map();             // transcript → { size, mtimeMs, at, tool }: read again only when it changed
// session → { since, at, again }: its hung turn's cancel was tried — once; `again` (ms) when what refused it pressed
// nothing and passes by itself (another drive, its page not up): tried again then. Esc pressed in vain is not repeated
// (each try may hold the app's one hand 150 s)
const tried = new Map();
const transcripts = new Map();       // the CLI's session id → its transcript
const TAIL = 1 << 20;
const toolLabel = (u) => {
  const a = u.input && typeof u.input === "object" ? Object.values(u.input).find((v) => typeof v === "string") : null;
  return `${u.name}${a ? `(${a.replace(/\s+/g, " ").slice(0, 60)})` : ""}`;
};
// → { at: its last step (ms, 0 = none read), tool: its last tool call or null }, from the transcript's last MB
function stepOf(file) {
  let st;
  try { st = fs.statSync(file); } catch { return null; }
  const had = steps.get(file);
  if (had && had.size === st.size && had.mtimeMs === st.mtimeMs) return had;
  const n = Math.min(st.size, TAIL), buf = Buffer.alloc(n);
  try { const fd = fs.openSync(file, "r"); try { fs.readSync(fd, buf, 0, n, st.size - n); } finally { fs.closeSync(fd); } }
  catch { return null; }
  const lines = buf.toString("utf8").split("\n");
  if (st.size > n) lines.shift();                       // cut mid-line
  let at = 0, tool = null;
  for (let i = lines.length - 1, seen = 0; i >= 0 && !(at && (tool || seen > 400)); i--) {
    let e;
    try { e = JSON.parse(lines[i]); } catch { continue; }
    seen++;
    if (!at && e.timestamp && e.type !== "queue-operation") at = Date.parse(e.timestamp) || 0;
    const c = e.type === "assistant" && e.message && e.message.content;
    const u = !tool && Array.isArray(c) ? c.findLast((x) => x && x.type === "tool_use") : null;
    if (u) tool = toolLabel(u);
  }
  const out = { size: st.size, mtimeMs: st.mtimeMs, at, tool };
  steps.set(file, out);
  return out;
}
function transcriptByCli(cli) {
  let f = transcripts.get(cli);
  if (f && fs.existsSync(f)) return f;
  f = fs.globSync(path.join(DESK, ".claude/projects/*", `${cli}.jsonl`))[0] || null;
  if (f) transcripts.set(cli, f);
  return f;
}
// the newest write of the turn's subagents (they write their own transcripts while the turn waits on them)
function subagentsAt(file) {
  let at = 0;
  for (const f of fs.globSync(path.join(file.replace(/\.jsonl$/, ""), "subagents", "*"))) {
    try { at = Math.max(at, fs.statSync(f).mtimeMs); } catch { /* gone */ }
  }
  return at;
}
function watchHung() {
  const t = Date.now(), next = new Map(), read = new Set();
  for (const [id, s] of live()) {
    if (s.status !== "busy" || deadFile(s) || !s.sessionId) continue;
    const file = transcriptByCli(s.sessionId), step = file && stepOf(file);
    if (file) read.add(file);
    if (!step || !step.at) continue;                    // no step read: never called hung on no evidence
    // the turn's own start is a step too (its status, a delivery of this adapter): a turn just begun is not hung
    let since = Math.max(step.at, Number(s.statusUpdatedAt) || 0, (delivered.get(id) || {}).at || 0);
    if (t - since >= HUNG_MS) since = Math.max(since, subagentsAt(file));
    if (t - since >= HUNG_MS) next.set(id, { since, tool: step.tool });
  }
  for (const [id, h] of next) {
    if (!hung.has(id) || hung.get(id).since !== h.since) {
      console.error(`[bina-claude] ${id}'s turn has had no step for ${Math.round((t - h.since) / 60000)} min ` +
                    `(its last tool call: ${h.tool || "none read"}): hung — not counted toward the cap`);
    }
  }
  hung = next;
  for (const k of steps.keys()) if (!read.has(k)) steps.delete(k);   // only the turns that run are read again
  for (const [k, v] of tried) if (t - v.at > 86400000) tried.delete(k);
  if (!HUNG_CANCEL_MS || driving) return;
  // one cancel a round: the hand is one, and the senders' turns go before this
  const due = ([i, x]) => { const d = tried.get(i); return t - x.since >= HUNG_CANCEL_MS && (!d || d.since !== x.since || (d.again && t >= d.again)); };
  const [id, h] = [...hung].find(due) || [];
  if (!id) return;
  tried.set(id, { since: h.since, at: t });
  const min = Math.round((t - h.since) / 60000);
  pressStop("hung", [id]).then((j) => {
    console.error(`[bina-claude] ${id} had no step for ${min} min (last: ${h.tool || "none read"}): ` +
                  (j.cancelled ? "its turn was cancelled — the session stays" : `nothing to cancel (${j.note || "no turn"})`));
  }, (e) => {
    // pressed nothing, and it passes by itself (another drive, another page up): tried again in 5 min
    if (UNSENT.has(e.code)) tried.set(id, { since: h.since, at: t, again: Date.now() + 300000 });
    console.error(`[bina-claude] ${id} had no step for ${min} min: its turn could not be cancelled (${e.code || e.message})`);
  });
}

// ── a turn that waits on a person (DGO-3597; issues/a-claude-session-asked-a-question-only-the-official-app-answers-…) ──
// Measured 2026-12-17: local_f857c51f's turn waited 5 h on a question — the CLI's own «Model switch» after a flagged
// message, asked through AskUserQuestion — on the app's screen, which the owner never opens; nothing in the office
// could answer it, stop it, or tell anyone. A wait is a live file's «waiting», and its `waitingFor` says on what: a
// QUESTION («input needed», the CLI's word for AskUserQuestion and an MCP form) guards nothing and is the office's to
// answer; anything else is an approval, the app's own check of a person, never pressed by a script (the driver refuses).
// So each question is read off its page once (the drive's `question`), for the console to show and answer (`/answer`);
// at BINA_CLAUDE_WAIT_MIN (10) it is answered with its first option — the recommended one, already checked on its card —
// or cancelled when it has none; and every wait that long is a notice on the office's board (warning: kept, never rung),
// read once the wait is over. One drive a round, never while the hand is busy: the senders' messages go first.
const QUESTION = "input needed";
const WAIT_MS = Math.max(60000, minutesOf("BINA_CLAUDE_WAIT_MIN", 10));
const NOTICES = (process.env.NOTIFICATIONS_URL || "http://notifications:8977").replace(/\/+$/, "");
// session → { since: its wait's start (ms), for: waitingFor, question, read, reads, tries, tried, next, outcome, notice }
// — one wait is one start AND one thing waited on: a question that turned into an approval is another wait
let waits = new Map();
const sameWait = (w, state) => !!w && w.since === (Number(state.statusUpdatedAt) || 0) && w.for === (state.waitingFor || null);
const waitOf = (sid, state) => {
  const w = waits.get(sid);
  return state && state.status === "waiting" && sameWait(w, state) ? w : null;
};
const ANSWER_TRIES = 3;
async function noticeOf(path, body) {
  const r = await fetch(`${NOTICES}${path}`, { method: "POST", headers: { "content-type": "application/json" },
                                               body: JSON.stringify(body || {}), signal: AbortSignal.timeout(10000) });
  if (!r.ok) throw Object.assign(new Error(`notifications answered ${r.status}`), { status: r.status });
  return r.json().catch(() => ({}));
}
// the wait, told on the board — what it waits on, and what the office did about it (Hebrew: the DGO's language)
async function tellWait(id, w) {
  const title = ((records().get(id) || {}).title || id).slice(0, 80), min = Math.round((Date.now() - w.since) / 60000);
  const asked = String((w.question && w.question.question) || "?").slice(0, 300);
  const body = w.for === QUESTION
    ? `שאלה: «${asked}». ${w.outcome || "עוד לא נענתה."}`
    : `ממתין לאישור (${w.for || "?"}). אישור הוא הבדיקה של היישום עצמו לאדם, ואף סקריפט לא לוחץ עליו: התור מוחזק עד שאדם יענה או יעצור את הסשן.`;
  // …and its English twin (the board's own contract, DGO-3313)
  const bodyEn = w.for === QUESTION
    ? `Question: «${asked}». ${w.outcomeEn || "Not answered yet."}`
    : `Waiting for an approval (${w.for || "?"}). An approval is the app's own check of a person, and no script presses it: the turn is held until a person answers or stops the session.`;
  try {
    const j = await noticeOf("/api/notifications", { source: APP_ID, source_id: `waiting-${id}-${w.since}`, level: "warning",
                                                     title: `סשן Claude ממתין ${min} דקות: ${title}`, body,
                                                     title_en: `A Claude session has waited ${min} min: ${title}`, body_en: bodyEn,
                                                     link: `/a/bina/?s=${encodeURIComponent(id)}`, meta: { session: id, waiting_for: w.for } });
    w.notice = typeof j.id === "number" ? j.id : true;
    if (w.done && typeof j.id === "number") await noticeOf(`/api/notifications/${j.id}/read`);   // handled: on the board, read
    console.error(`[bina-claude] ${id} waited ${min} min on ${w.for}: notice ${j.id ?? "?"} — ${w.outcome || "still waiting"}`);
  } catch (e) {
    console.error(`[bina-claude] ${id} waited ${min} min on ${w.for}: the notice failed (${e.message}); the next round tries again`);
  }
}
// the drive's answers that pressed nothing: tried again later, never counted as done — and of them, those that say the
// card is not what was read (gone, changed, its option not taken): the card is read again before the next try
const PRESSED_NOTHING = new Set([...UNSENT, "no-card", "no-option", "not-waiting", "not-chosen"]);
const CARD_CHANGED = new Set(["no-card", "no-option", "not-chosen"]);
function watchWaits() {
  const t = Date.now(), next = new Map();
  for (const [id, s] of live()) {
    if (s.status !== "waiting" || deadFile(s)) continue;
    const had = waits.get(id);
    next.set(id, sameWait(had, s) ? had : { since: Number(s.statusUpdatedAt) || 0, for: s.waitingFor || null, question: null,
                                            read: false, reads: 0, tries: 0, tried: false, next: 0, outcome: null, notice: null, done: false });
  }
  for (const [id, w] of waits) {                     // a wait that ended (or turned into another): its notice is read
    if (next.get(id) !== w && typeof w.notice === "number") noticeOf(`/api/notifications/${w.notice}/read`).catch(() => {});
  }
  waits = next;
  // every wait past the limit is told: an approval at once; a question once the office did something about it — or,
  // never read or never answered, 5 minutes later all the same: never silence
  for (const [id, w] of next) {
    if (!w.notice && t - w.since >= WAIT_MS && (w.for !== QUESTION || w.outcome || t - w.since >= WAIT_MS + 300000)) tellWait(id, w);
  }
  if (driving) return;
  // a question is answered only once read (its options); one whose page showed no card three times has none
  const due = [...next].find(([, w]) => w.for === QUESTION && w.read && !w.tried && t - w.since >= WAIT_MS && t >= w.next);
  const unread = [...next].find(([, w]) => w.for === QUESTION && !w.read && t >= w.next);
  const [id, w] = due || unread || [];
  if (!id) return;
  if (!due) {
    w.next = t + 60000;                              // one read; a failed one again next round
    drive(["question", id], "").then((j) => { w.question = j.question || null; w.read = true; }, (e) => {
      if (e.code === "no-card" && ++w.reads >= 3) w.read = true;   // only the page's own «no card» says it has none
      console.error(`[bina-claude] ${id} waits on a question its page did not show (${e.code || e.message})`);
    });
    return;
  }
  w.tried = true;
  w.tries++;
  const first = w.question && (w.question.options || [])[0];
  const min = Math.round((t - w.since) / 60000);
  // none: declined — `cancel <id> question`, which presses Esc only while it STILL waits on a question
  (first ? drive(["answer", id], JSON.stringify({ option: first.label })) : pressStop("question", [id, "question"])).then((j) => {
    w.done = true;
    if (!first && !j.cancelled) {
      w.outcome = `נסגרה מעצמה לפני שהלשכה ביטלה אותה.`;
      w.outcomeEn = "It closed by itself before the DGO declined it.";
    } else {
      w.outcome = first ? `נענתה אוטומטית אחרי ${min} דקות באפשרות הראשונה, «${j.option || first.label}».`
                        : `בוטלה אחרי ${min} דקות: לא היו לה אפשרויות.`;
      w.outcomeEn = first ? `Answered automatically after ${min} min with its first option, «${j.option || first.label}».`
                          : `Declined after ${min} min: it had no options.`;
    }
    console.error(`[bina-claude] ${id} waited ${min} min on a question: ${first ? `answered «${j.option || first.label}»`
                                                                                 : j.cancelled ? "cancelled" : "it had closed by itself"}`);
  }, (e) => {
    // pressed nothing (the hand, its page not up): tried again in 5 min, the card read again first when it is not what
    // was read; anything else, only after another WAIT_MS. At most ANSWER_TRIES: then the notice says so, and it waits
    // for a person (the console, or the app) — never pressed again and again on a card that does not answer
    w.tried = w.tries >= ANSWER_TRIES;
    w.next = Date.now() + (PRESSED_NOTHING.has(e.code) ? 300000 : WAIT_MS);
    if (CARD_CHANGED.has(e.code)) Object.assign(w, { read: false, reads: 0 });
    w.outcome = `ניסיון ${w.tries} לענות נכשל (${e.code || e.message})${w.tried ? ": הלשכה הפסיקה לנסות, והשאלה מחכה לתשובה במסוף." : "."}`;
    w.outcomeEn = `Try ${w.tries} to answer failed (${e.code || e.message})${w.tried ? ": the DGO stopped trying, and the question waits for an answer in the console." : "."}`;
    console.error(`[bina-claude] ${id} waited ${min} min on a question: it could not be ${first ? "answered" : "declined"} (${e.code || e.message})`);
  }).finally(() => tellWait(id, w));               // the same notice (its source_id), now with what was done
}

// ── the memory floor (DGO-3169): what the cap was for, kept without holding the owner ─────────────────────
// The cap exists because the HP starved (DGO-2126). The owner's turns no longer wait for it, so the memory is guarded
// where it runs out: below BINA_CLAUDE_MIN_MB available (500 — the floor the relay's lanes already keep, lanes.MIN_MB)
// a worker's turn waits in the line (`room`), and once a turn of the owner's has started, one worker's turn YIELDS:
// cancelled — a hung one first, else the one that began last (the least work lost) — its session kept, and a line to
// go on waiting for it in the line, as a wake (`keep`), so it resumes once there is room again. Only after his message
// was delivered (one the app refused cancels nobody), never his own session, never waited on by his request (the
// hand is one, and a cancel may take its whole 150 s), and one at most each YIELD_MS: memory frees as the cancelled
// turn's tools end, not at once (the second reader).
const MIN_MB = Math.max(0, Number(process.env.BINA_CLAUDE_MIN_MB ?? 500) || 0);
const room = () => { const m = memoryNow(); return !MIN_MB || !(m.avail >= 0) || m.avail >= MIN_MB; };
const RESUME = "⏸ The office paused your turn to free memory for the owner's own turn (DGO-3169). Continue where you stopped.";
const YIELD_MS = 120000;
let yieldedAt = 0, yielding = false;
// a hung turn whose cancel was tried — this hang, and not to be tried again yet (watchHung's own rule)
const triedNow = (id) => {
  const d = tried.get(id), h = hung.get(id);
  return !!d && !!h && d.since === h.since && !(d.again && Date.now() >= d.again);
};
function yieldForOwner(target) {
  if (yielding || room() || Date.now() - yieldedAt < YIELD_MS) return;
  yielding = true;
  (async () => {
    for (let i = 0; driving && i < 120; i++) await new Promise((r) => setTimeout(r, 500));   // his own drive's end
    const workers = [...live()].filter(([id, s]) => id !== target && s.status === "busy" && !deadFile(s) &&
                                                   !turns.owned(id) && !triedNow(id));
    if (!workers.length) return;
    workers.sort(([a, x], [b, y]) => (hung.has(b) - hung.has(a)) || ((Number(y.statusUpdatedAt) || 0) - (Number(x.statusUpdatedAt) || 0)));
    const [id] = workers[0], wasHung = hung.has(id), since = wasHung && hung.get(id).since, m = memoryNow();
    yieldedAt = Date.now();
    if (wasHung) tried.set(id, { since, at: yieldedAt });   // one Esc for a hung turn, whoever presses it
    try {
      const j = await pressStop("yield", [id]);
      console.error(`[bina-claude] ${m.avail} MB available, under the floor of ${MIN_MB}: the owner's turn went first — ` +
                    `${id}'s turn ${j.cancelled ? "yielded (cancelled, the session stays)" : `had nothing to cancel (${j.note || "no turn"})`}`);
      if (j.cancelled && !wasHung) turns.enqueue("send", id, RESUME, false, true);
    } catch (e) {
      // pressed nothing, and it passes by itself: a hung turn is tried again in 5 min, by the watch or the next yield
      if (wasHung && UNSENT.has(e.code)) tried.set(id, { since, at: yieldedAt, again: Date.now() + 300000 });
      console.error(`[bina-claude] under the memory floor, ${id}'s turn could not yield (${e.code || e.message})`);
    }
  })().catch((e) => console.error(`[bina-claude] the yield failed: ${e.message}`)).finally(() => { yielding = false; });
}

// ── a start waits for the app's pulse while memory is critical (DGO-3982) ───────────────────────────────────────────
// On the HP 2026-12-24 23:00–03:03Z (7,946 MB in all, 1.5–1.7 GB available, swap 98–99 %, load 34–50) not one start
// began from the line in four hours: every typing ended «left» at the model step on the tree's own pulse («the app
// answered one call only after 0.9 s — nothing else was asked of it»), 5–6 typings a start ~4–5 min apart, each a
// whole call of the app's screen. The line typed into an app the tree was bound to refuse. So while the machine or the
// app's container is CRITICAL — the reaper's own measure (memoryNow, boxOf) — a start is typed only once the tree's
// `pulse` (ONE cheap call to the app: desktop/tree Tree._pulse, the tree's own verdict) says the app answers; until then
// it waits in the line, its wait never counted against the line's limit (turn-queue `critical`), and a direct start
// goes into the line too (`allows(…, "new")`). The pulse is asked only while a start could go, one at a time, at most
// every PULSE_EVERY_MS; an answer that the app answered is good for PULSE_FRESH_MS. No tree, no app found, no answer
// from docker: the old way — the drive says its own word, as before.
const PULSE_EVERY_MS = Number(process.env.BINA_CLAUDE_PULSE_EVERY_MS) || 15000;
const PULSE_FRESH_MS = Math.min(PULSE_EVERY_MS, 10000);
const PULSE_PY = [
  "import importlib.machinery, importlib.util, json, os",
  "os.environ.setdefault('DISPLAY', ':1')",
  "p = os.path.join(os.environ.get('BBOX_REPO_HOST') or '/workspace/office', 'apps', 'bina-claude', 'desktop', 'tree')",
  "try:",
  "    ld = importlib.machinery.SourceFileLoader('tree', p)",
  "    t = importlib.util.module_from_spec(importlib.util.spec_from_loader('tree', ld)); ld.exec_module(t)",
  "    a = t.ask('pulse')",
  "except Exception as e:",
  "    a = {'no_tree': repr(e)[:160]}",
  "print(json.dumps({'pulse': a}))",
].join("\n");
const pulse = { at: 0, asked: 0, go: false, why: "", asking: false };
// the pulse's answer → whether a start may be typed: the app answered (`ok`, or no app found to ask: `asked` false), or
// nothing of the tree is here (no answer, no module, «bus»/«app»: the drive goes without it) — else why not
export function pulseSays(a) {
  if (!a || typeof a !== "object" || a.no_tree || a.ok || ["bus", "app"].includes(a.why)) return null;
  return String(a.why || "no answer");
}
function askPulse() {
  pulse.asking = true;
  pulse.asked = Date.now();
  let out = "", done = false;
  const end = (a) => {
    if (done) return;
    done = true;
    const why = pulseSays(a), was = pulse.go;
    Object.assign(pulse, { at: Date.now(), go: !why, why: why || (a && a.took !== undefined ? `answered in ${a.took} s` : "answered"), asking: false });
    if (was !== pulse.go) console.error(`[bina-claude] the app's pulse: ${pulse.go ? `${pulse.why} — the line's starts go` : `«${why}» — no start is typed while memory is critical`}`);
    pulseWaiters.splice(0).forEach((w) => w());
  };
  let p;
  try {
    p = spawn("docker", ["exec", "-u", "abc", "-e", "HOME=/config", DESKTOP, "python3", "-I", "-c", PULSE_PY],
              { stdio: ["ignore", "pipe", "ignore"] });
  } catch { end(null); return; }
  // the call cut after 30 s is the app not answering — the commonest form of it under full swap — never «no tree»
  // (the second reader: read as `null`, it let the start be typed into the frozen app)
  let cut = false;
  const kill = setTimeout(() => { cut = true; p.kill("SIGKILL"); }, 30000);
  p.stdout.on("data", (d) => { out += d; });
  p.on("error", () => { clearTimeout(kill); end(null); });
  p.on("close", () => {
    clearTimeout(kill);
    if (cut) return end({ ok: false, why: "the pulse had no answer in 30 s" });
    let a = null;
    try { a = (JSON.parse(out.trim().split("\n").pop()) || {}).pulse; } catch { /* no answer: the old way */ }
    end(a);
  });
}
// the machine or the app's container critical (the reaper's measure) → its words, else null
function memCritical() {
  const vm = memoryNow(), box = boxOf(poolMem);
  if (!vm.critical && !box.critical) return null;
  return box.critical ? `the app's container has ${box.room} MB of room${box.swap ? `, ${box.swap} MB in swap` : ""}`
                      : `the machine has ${vm.avail} MB available, swap ${vm.swapUsed} of ${vm.swapTotal} MB`;
}
// why no start may be typed now, or null (turn-queue appWait)
function appWait() {
  const crit = memCritical();
  if (!crit) return null;
  const t = Date.now();
  if (pulse.go && t - pulse.at < PULSE_FRESH_MS) return null;
  if (!pulse.asking && (pulse.go || t - pulse.asked >= PULSE_EVERY_MS)) askPulse();
  return `memory is critical (${crit}), and the app's pulse ${pulse.at && !pulse.go ? `said «${pulse.why}»` : "is being asked"}`;
}
// A start its request would type now (no drive, a free slot) waits first, while memory is critical, for the pulse's
// answer — at most PULSE_HOLD_MS: an app that answers takes it at once, as before (201); one that does not, or not in
// that time, puts it in the line (`allows(…, "new")` → 202), which types it once the app answers. A pulse that said
// no within PULSE_EVERY_MS stands: nothing is asked again for it.
const PULSE_HOLD_MS = 20000;
const pulseWaiters = [];
function pulseAnswer() {
  if (!memCritical()) return Promise.resolve();
  const t = Date.now();
  if (pulse.go && t - pulse.at < PULSE_FRESH_MS) return Promise.resolve();
  if (!pulse.asking && !pulse.go && pulse.asked && t - pulse.asked < PULSE_EVERY_MS) return Promise.resolve();
  if (!pulse.asking) askPulse();
  return new Promise((r) => {
    const w = () => { clearTimeout(cut); r(); };
    const cut = setTimeout(() => { const k = pulseWaiters.indexOf(w); if (k >= 0) pulseWaiters.splice(k, 1); r(); }, PULSE_HOLD_MS);
    pulseWaiters.push(w);
  });
}

const LINE_MAX_AGE = maxAgeOf(process.env.BINA_CLAUDE_LINE_MAX_AGE_MIN, (m) => console.error(m));
const turns = createTurnQueue({
  file: path.join(STATE, "turn-queue.json"), cap: MAX_TURNS, active: activeTurns,
  every: Number(process.env.BINA_CLAUDE_LINE_EVERY_MS) || 3000,     // how often the line looks (tests: short)
  maxAge: LINE_MAX_AGE,                               // nothing waits for hours (DGO-3159); a start's wait for room is not counted (DGO-3670)
  ready: (it) => {                                    // its session is not in a turn (a dead process's file is not one)
    const sid = sessionOf(it), s = sid && live().get(sid);
    // …nor about to be: a message of ours to it still in flight — its keys done, its line not yet seen (DGO-3303)
    if (sid && inFlightTo(sid)) return false;
    // …nor a start typed again (`left`) while what became of its text cannot be told yet (leftHeld) — the others pass
    // meanwhile. A look that fails holds this item and no other: never typed blind, and the line never stops for it
    // (the readers)
    if (!sid && it.kind === "new" && it.left) {
      try { if (leftHeld(it)) return false; }
      catch (e) {
        if (Date.now() - leftLookSaid > 60000) {      // said once a minute at most: `ready` is asked at every tick
          leftLookSaid = Date.now();
          console.error(`[bina-claude] ${it.target}: what became of its text could not be looked at (${e.message}) — not typed until it can`);
        }
        return false;
      }
    }
    return !s || !MID_TURN.has(s.status) || deadFile(s);
  },
  // pressed nothing — but a session that is gone does not come back: that one leaves the line at once
  // …nor one the app holds for its person's yes (`mode-unconfirmed`): said at once as not sent, never retried for half
  // an hour behind a «starting» its sender reads (the reader)
  retryable: lineRetries,
  // typed on the New page and never sent: the same start goes there again (leftOnNewPage) — only one that still STARTS
  // its session: a later message of a promise already kept, or of one whose refused start made a session, is a message
  // to that session
  resumes: (e, it) => { const pd = pending.get(it.target); return leftOnNewPage(e) && it.kind === "new" && !(pd && (pd.id || pd.session)); },
  held: (e) => !!e.held,                              // another drive of this adapter: it goes the moment that ends
  // refused for the owner's own work in the app — another page up, or a draft in that box (the driver's own words) —
  // given up soon (OWNER_TRIES); a machine that struggles (a key that did not land, the driver's own failure) is not
  owners: (e) => e.code === "not-focused" || (e.code === "not-sent" && /composer is not empty/.test(String(e.message || ""))),
  blocked: () => { if (Date.now() - deadAskedAt > 60000) askDead(); },
  room,                                               // the memory floor: a worker's turn waits below it (DGO-3169)
  critical: () => !!memCritical(),                    // every start's time is the app's while it holds (DGO-3982)
  appWait,                                            // …and none is typed until the app answers its pulse
  // a promise's item still starts a session — not a later word for the session its refused start made (refusedTo): only
  // a start's wait for room is not counted against the line's limit (DGO-3670, the second reader)
  starts: (it) => { const pd = pending.get(it.target); return !(pd && pd.failed && pd.session); },
  start: async (it) => {
    if (it.kind === "new") {
      const pd = revived(it.target) || { at: Date.now(), start: null, id: null };   // after a restart: as find() reads it
      pending.set(it.target, pd);
      if (it.owner) pd.owner = true;                    // a late session adopted for it is his too (adoptLate)
      // what the line keeps on disk decides, after a restart too: a promise it started goes on in that session; one
      // whose start may have been delivered is never started again — this later message of it was not sent (whether
      // that session exists is not known: its sender looks at the app)
      if (!pd.id && turns.keptOf(it.target)) pd.id = turns.keptOf(it.target);
      // a start the account's limit refused made its session (`session`, DGO-3091): a LATER message of it goes there; the
      // one that started it is never typed again (the promise keeps its failed start: never `id`, which would send a
      // retry of it into the session — the third reader)
      const refusedTo = pd.failed && pd.session && !sameSaid(pd.text, it.text) ? pd.session : null;
      if (!refusedTo && (pd.failed || (!pd.id && turns.failedFor(it.target).some((x) => x.maybe)))) {
        throw new Fail(409, "no-session", `${it.target}'s start may have been delivered, so this later message was not sent`);
      }
      if (!pd.id && !refusedTo) {                       // its first message starts it
        pd.text = it.text;                              // …and only a retry of it gets its start's answer (DGO-2613)
        // typed again after its text was left on the New page (`left`, the line's resume): a session that shows those
        // very words since then IS this start — sent from the app's own screen meanwhile — never a second one
        const became = it.left ? leftBecame(it) : null;   // (throws «shown-twice» only: a look that fails finds none)
        if (became) {
          console.error(`[bina-claude] ${it.target}: its text was left on the New page, and the app shows its session with its words — ${became}`);
          if (it.owner) turns.own(became, true);        // the owner's start, found late: his turn (DGO-3169)
        }
        try { pd.id = became || await startSession(it.text, !!it.owner, { fromLine: true, cold: !!it.left }); }
        catch (e) {                                   // started, then refused for the limit: its session is real (DGO-3091)
          // never its `id` (find() would type a retry of THIS message into it), never turns.keep (it retargets every item
          // waiting for the promise, a retry of these words in another envelope too, and this item mid-start). The line
          // hands lineFailed its own Error, code and words only: what the promise needs is kept on it here
          if (e.session) { pd.session = e.session; if (e.resets_ms) pd.resets_ms = e.resets_ms; }
          throw e;
        }
        turns.keep(it.target, pd.id);                  // kept a day; what else waits for it goes to its session (on disk)
        return pd.id;
      }
      it = { ...it, kind: "send", target: refusedTo || pd.id };   // a later message to a promise already kept (its qid kept: the reader)
    }
    // a record caught mid-write reads as none: read again before the session is called gone
    let rec = records().get(it.target);
    if (!rec) { await new Promise((r) => setTimeout(r, 500)); rec = records().get(it.target); }
    if (!rec) throw new Fail(404, "no-session", `the app has no session ${it.target}`);
    // DGO-3303: the line goes on the moment this message's KEYS are done — its next message takes the hand while this
    // one waits for its line in the transcript. Its outcome after that point is followed here and recorded as the
    // line records a failure, under its qid (lineFailed). A failure before it reaches the line as before.
    let keysDone;
    const handFree = new Promise((r) => { keysDone = r; });
    const done = sendTo(rec, it.text, !!it.owner, null, () => { confirming.add(it); keysDone(); });
    const first = await Promise.race([handFree.then(() => "keys"), done.then(() => "done")]);
    if (first === "keys") {
      done.then(() => confirming.drop(it), (e) => {
        confirming.drop(it);
        try { lineFailed(it, e); } catch (x) { console.error(`[bina-claude] ${it.target}: its late failure could not be recorded (${x.message})`); }
      });
    }
    return it.target;
  },
  // only what may have been delivered, whose text was left in a session's composer (or on the New page LEFT_TRIES
  // times: `resumes`), or whose session is gone leaves the line: it is kept a day beside the line, where its sender
  // finds it by its qid
  failed: (it, e) => lineFailed(it, e),
});
// A line's message that failed AFTER its keys were done (DGO-3303: the line had gone on) is recorded as the line's own
// failures are (lineFailed), under ITS qid: pressed nothing after all (the drive's not_landed) → «not sent», its sender
// sends it again; anything else → «may have been delivered», never sent again. Not put back in the line: a new qid, the
// session's order and the line's retry count would all be wrong (the second reader) — the line's own retry for this
// rare case needs turn-queue.mjs to hold an item through its confirmation.
// CONFIRMING: those messages, on disk until their outcome is known — a door restarted meanwhile says «may have been
// delivered» for each (the reader: before, the line's `sent` mark stood until the call ended).
const confirming = (() => {
  const file = path.join(STATE, "confirming.json");
  const read = () => { try { const j = JSON.parse(fs.readFileSync(file, "utf8")); return Array.isArray(j) ? j : []; } catch { return []; } };
  const write = (rows) => { try { fs.writeFileSync(file, JSON.stringify(rows)); } catch { /* only the restart's report is lost */ } };
  const key = (it) => `${it.qid || ""}|${it.target}`;
  return {
    add(it) { write([...read().filter((r) => key(r) !== key(it)), { qid: it.qid, target: it.target, kind: it.kind, at: Date.now() }]); },
    drop(it) { write(read().filter((r) => key(r) !== key(it))); },
    // at start: what a restart cut while it waited for its line
    recover() {
      for (const r of read()) {
        try { turns.noteFailed(r.target, r.qid, "unknown", true); } catch { /* the line keeps what it can */ }
        console.error(`[bina-claude] ${r.target}: a message from the line was being confirmed when the door stopped — may have been delivered`);
      }
      write([]);
    },
  };
})();
// A start the line types again (leftOnNewPage) looks first for what became of the text it left: the sessions the app
// made since its first try began, claimed by nothing else (leftFree), whose first message is those very words (as
// adoptLate compares them). One → it is this start. More than one → which is not known, and it is never typed again:
// it leaves the line «shown-twice» — a code of its own, which no sender reads as «typed, may go again».
// (After an adapter restart `delivered` is empty: a session another caller's direct start made in those minutes with
// the same words reads as free — adoptLate's own blind spot; the start then becomes that session and is not typed.)
function leftFree(it) {
  const claimed = new Set([...pending.values()].flatMap((p) => [p.id, p.session]).filter(Boolean));
  // since its first typing began (`leftSince`, the line's own mark; 2 s for a clock read apart) — a session made
  // before that with the same words is another message's, never this start. An item from before that mark was kept:
  // a drive lasts 200 s at most, so its first try began after this
  const since = Number(it.leftSince) ? Number(it.leftSince) - 2000 : (Number(it.leftAt) || Number(it.at) || 0) - 210000;
  return [...records().values()].filter((r) => (Number(r.createdAt) || 0) >= since && !claimed.has(r.sessionId) &&
    !delivered.has(r.sessionId) && !refusedMade.has(r.sessionId) && !turns.promiseOf(r.sessionId));
}
// A session a start MADE and then refused — the app recorded another model, or a wider mode — is that refusal's own:
// never «the text a left start typed, sent from the app's screen» (the fourth reader). In memory, as `delivered`.
const refusedMade = new Set();
// A transcript that cannot be read is neither «not written yet» nor anybody's words: such a session holds nothing and
// is never taken for this start.
const leftWords = (r) => { try { return firstWords(r); } catch { return undefined; } };
let leftLookSaid = 0;
// …and it is not typed while what became of its text cannot be told (`ready` passes the item by, and looks again):
// - one of those sessions is too new to read: the app wrote a message 100 s after its Send (msg 7307), so a session
//   made in the last LEFT_UNREAD_MS with no first message yet may be this very text;
// - another start is typing these very words right now (startsTyped): the session the app is making is THAT start's,
//   claimed only when its call returns — taken here, two requests would share one conversation (the second reader);
// - a start that ended «not-confirmed»/«unknown» with these words may still adopt its session (adoptLate: one made up
//   to two minutes after its end, read LEFT_UNREAD_MS later at most): never guessed apart from this one meanwhile.
const LEFT_UNREAD_MS = ((n) => (n > 0 ? n : 180000))(Number(process.env.BINA_CLAUDE_LEFT_UNREAD_MS));   // tests: short
const startsTyped = new Map();                     // the words each start under way types → how many such starts
// → why it is held («typing», «late», «unread»), or null
function leftHeld(it) {
  const said = flatWords(typedOf(it.text));
  if (startsTyped.get(said)) return "typing";
  for (const [pid, pd] of pending) {
    if (pid === it.target || pd.id || !LATE.has(pd.failed) || !pd.text || flatWords(typedOf(pd.text)) !== said) continue;
    const end = (turns.failedFor(pid).find((x) => x.maybe) || {}).at;   // its end, as adoptLate reads it (the reader)
    if (end && Date.now() - end < 120000 + LEFT_UNREAD_MS) return "late";
  }
  return leftFree(it).some((r) => Date.now() - Number(r.createdAt) < LEFT_UNREAD_MS && leftWords(r) === null) ? "unread" : null;
}
function leftBecame(it) {
  const said = flatWords(typedOf(it.text));
  if (!said) return null;
  let hits = [];
  try { hits = leftFree(it).filter((r) => leftWords(r) === said); }
  catch (e) { console.error(`[bina-claude] ${it.target}: what became of its text could not be looked at (${e.message})`); }
  if (hits.length > 1) {
    const twice = new Fail(409, "shown-twice", `its text was left on the New page, and the app now shows ${hits.length} ` +
      `sessions with its words (${hits.map((r) => r.sessionId).join(", ")}) — not typed again: look at the app`);
    console.error(`[bina-claude] ${it.target}: ${twice.message}`);   // the line says its code only
    throw twice;
  }
  return hits.length ? hits[0].sessionId : null;
}
// A START WHOSE TEXT WAS TYPED AND LEFT LEAVES THE LINE WITH ONE LAST LOOK (the readers). Its last look was before its
// last typing began — minutes ago by now — and its sender may open it once more on reading «left-in-composer» (the
// group's relay does, looking at nothing). So when it leaves on a failure that ITSELF sent nothing — its typings used
// up, its age, a refusal that pressed nothing — the app is asked once more what became of its text:
// - one free session with its words → the promise IS that session, not a failure;
// - more than one → «shown-twice»;
// - a session too new to read (or a look that failed) → not known: «left-in-composer» becomes «unknown», which no
//   sender types again, and which becomes that session once its words are written (adoptLate);
// - another start typing these words now, or one that may still adopt its late session → that session is THEIRS:
//   nothing is taken, the failure stands.
// Never for a failure whose own try may have made a session (another model, a wider mode, the limit, not confirmed):
// that session is the failure's, as its code says — never «the text, sent from the app's screen» (the third reader).
// → { became: the session, or null; e: the failure as it now stands }
function leftLastLook(it, e) {
  if (it.kind !== "new" || !it.left || !(e.code === "left-in-composer" || UNSENT.has(e.code))) return { became: null, e };
  let held;
  try { held = leftHeld(it); } catch { held = "unread"; }
  if (held === "typing" || held === "late") return { became: null, e };
  if (held === "unread") {                           // (a verdict of its own — the account's, the mode's — stands)
    return { became: null, e: e.code !== "left-in-composer" ? e : new Fail(504, "unknown", "its text was typed on the New page " +
      "and never sent, and the app shows a session too new to read — it may be that text, sent from the app's own " +
      `screen: look at the app (it left the line: ${e.message})`) };
  }
  try { return { became: leftBecame(it), e }; }
  catch (twice) { return { became: null, e: twice.code === "shown-twice" ? twice : e }; }
}
function lineFailed(it, e) {
  const sid = sessionOf(it);
  const last = sid ? { became: null, e } : leftLastLook(it, e);
  e = last.e;
  const code = e.code || "unknown", maybe = !UNSENT.has(code);
  if (last.became) {                                  // typed, left — and sent from the app's own screen since
    const pd = revived(it.target) || { at: Date.now(), start: null, id: null };
    pending.set(it.target, pd);
    pd.id = last.became;
    delete pd.failed; delete pd.unsent;
    pd.start = Promise.resolve(last.became);
    turns.keep(it.target, last.became);               // on disk: a restart reads the promise as this session
    if (it.owner) turns.own(last.became, true);
    if (!pd.text) pd.text = it.text;
    console.error(`[bina-claude] ${it.target}: it left the line «${code}» with its text typed and never sent — and the app shows its session with its words: ${last.became}`);
    return;
  }
  if (sid) {                                          // a message to a session (or to a promise already kept)
    turns.noteFailed(sid, it.qid, code, maybe);
    console.error(`[bina-claude] a queued message to ${sid} ended «${code}»: ${e.message}`);
    return;
  }
  // read back first, from the line's records as they stand (after a restart: as find() reads it) — before this failure
  // is one of them, so a later message's «not sent» never stands for the promise's own end (the sixth reader)
  const pd = revived(it.target) || { at: Date.now(), start: null, id: null };
  turns.noteFailed(it.target, it.qid, code, maybe, it.text);     // its words: a late session is matched by them
  pending.set(it.target, pd);
  if (!pd.text) pd.text = it.text;
  // the line's Error carries a code and words only (turn-queue report): the session and reset of a start the account's
  // limit refused were kept on the promise by its start (DGO-3091)
  const session = e.session || pd.session, resets = e.resets_ms || pd.resets_ms;
  // …and the code Anthropic refused the account with (DGO-3572), read from those words: its promise's read says it
  if (code === "account-refused") pd.refused = e.refused || (/a token \(([a-z_]+)\)/.exec(e.message || "") || [])[1] || null;
  // (a start typed and left that ends on a refusal that sent nothing: its earlier text may still rest on the New page)
  const why = it.left && !maybe ? `${e.message} (its text was typed ${it.left}× before that, and may rest on the app's New page)` : e.message;
  endPromise(pd, code, maybe, why, { ...(resets ? { resets_ms: resets } : {}), ...(session ? { session } : {}) });
  // never turns.keep here (DGO-3091, the fifth reader): what waits for the promise stays under it, and the line sends
  // each to the session only when its words are not the start's (refusedTo) — a retry in another envelope never typed
}
const queuedNote = (place, inTurn = false, start = false) => (driving
  ? `#${place} in line: another message is being typed into the app — this one goes by itself right after it`
  : inTurn ? `#${place} in line: this session is in a turn — the message goes by itself when that turn ends`
  : `#${place} in line: it goes by itself when a turn ends — at most ${MAX_TURNS} workers' turns run at ` +
    `once on this office's Claude (BINA_CLAUDE_MAX_TURNS), and none below ${MIN_MB} MB of free memory` +
    // a new session's start is never dropped for that wait (DGO-3670): only for time it could have gone and did not
    (start && LINE_MAX_AGE ? `. A new session waits for a free slot however long; dropped only after ` +
      `${LINE_MAX_AGE / 60000} min it could have started and did not (BINA_CLAUDE_LINE_MAX_AGE_MIN) — ` +
      "`dgo azaria show <its id>` says where it stands" : ""));
// A message to an app session (its route, and a promise's message whose session the line started while the message
// was read). It waits in the line when a message to this session already waits there (it goes after it), when the
// session is in its own turn (it goes when that turn ends — the owner's «שבת שלום» to «שישי» came back to his
// composer «busy», msg 3210, DGO-2873), or at the cap. A session «waiting» on a person is refused by the driver, as
// before: that turn ends only by a hand on its screen, and its sender is told so rather than left behind it. While a
// drive runs it waits in the line too — unless that drive is these very words to this session (a retry: the line
// would send it twice), which the driver refuses «locked».
// A sender that cannot follow a line asks not to be queued (`queue: false` — the Telegram relay takes any 202 as
// delivered): it is never held by the line at all. It goes to the driver at once, exactly as before the cap, and is
// counted like the owner's own typing (one sender, one message at a time: a turn over the cap at most). A busy or
// waiting session refuses it as it always did, so its sender learns what it always learned; it may pass another
// sender's queued message to the same session, never one of its own.
// The owner asked for this turn (DGO-3169): his console's Claude chat (agent.v1 `lane: "owner"`, azaria ui.mjs) or his
// group (`lane: "group"`: its relay's answerer and «/sonnet»-style routes, DGO-3141). It never waits for the cap or the
// memory floor — only for the hand or its own session — goes before the workers' turns, is not counted, and under the
// floor a worker's turn yields to it (turn-queue.mjs mayStart, yieldForOwner).
const ownerOf = (b) => !!b && (b.lane === "owner" || b.lane === "group");
const STEER_WAIT_MS = Number(process.env.BINA_CLAUDE_STEER_WAIT_MS || 30000);   // a steer waits this long for the hand
// A stop is the most urgent thing the owner sends: it waits for the hand at most CANCEL_WAIT_MS — a message's keys hold
// it ~2–6 s — ahead of every other waiter, and past that says so; never «locked» at once, never queued behind a long
// drive (a cold start's). Measured 2026-12-15 04:1xZ: a stop met «locked» twice and went in on a retry 13 s later.
// 0, below 0, over 2 min or junk: the default — never «0 s», never a timer Node fires at once (the reader, round 2)
const CANCEL_WAIT_MS = ((w) => (w > 0 && w <= 120000 ? w : 10000))(Number(process.env.BINA_CLAUDE_CANCEL_WAIT_MS));
// session → the stop under way for it: a second stop (a double tap, the relay's time-up beside the owner's) is that
// one, never a second Esc on a page that just stopped (the reader)
const stopping = new Map();
// `keep: true` — a message whose sender says it waits as long as it takes (the office's waker: a wake never goes stale,
// and one dropped would leave its session cut): the line's age limit passes it by (DGO-3159, the second reader)
const keepOf = (b) => !!b && b.keep === true;
async function takeMessage(rec, b) {
  const id = rec.sessionId;
  const files = receiptsOf(b.files, [id, promiseOf(id), turns.promiseOf(id)]);
  const text = String(b.text || "").trim() || (files.length ? FILES_ONLY : "");
  if (!text) throw new Fail(400, "no-text", "a message needs text");
  tooLong(text);                                  // never typed into his composer to be refused at Send (94ba0a314)
  // a session whose process is gone, on a sign-in the app refused a conversation on (DGO-3526): said now, never queued —
  // the app would start it again at this message (sendTo refuses it there too)
  const stale = staleFail();
  if (stale) { const st = live().get(id); if (!st || deadFile(st)) throw stale; }
  if (b.steer === true) {
    // DGO-3301: a steer goes into the running turn now — typed into the session's composer while it works, as the owner
    // does — never held in the line, which waits for the turn's end. A turn it joins is no new turn, so the cap does
    // not count it; it waits only for the hand (one at a time) at most STEER_WAIT_MS, then the hand's own «locked».
    // An idle session takes it as any message; one that waits on the owner refuses it (the driver's «waiting»). A retry
    // of the very steer being typed gets the hand's «locked» at once, never a second copy after it (second reader).
    const payload = wrap(text, { steer: true, ...(files.length ? { files } : {}) });
    // a retry of the steer still in flight — its keys may be done and the hand free (DGO-3303): that call, not a copy
    if (isTheDrive("send", id, payload)) throw lockedFail();
    // it waits for the hand among the other waiters (STEER_WAIT_MS at most), never starved by them (the reader)
    // Each steer said in the log, with its times (the conductor, DGO-3303): received, the hand taken, its keys done —
    // the moment Send was pressed — and its answer. The 06:25Z steer left nothing here; the app's own log had to say it
    // was pressed 55 s after it came, after the turn's last step.
    const t0 = Date.now(), since = (t) => (t == null ? "—" : `+${((t - t0) / 1000).toFixed(1)} s`);
    let took = driving ? null : t0, keysAt = null;
    const wait = driving ? { ms: STEER_WAIT_MS, owner: ownerOf(b), onRun: () => { took = Date.now(); } } : null;
    const said = (end) => console.error(`[bina-claude] steer ${id}: received ${new Date(t0).toISOString().slice(11, 19)}Z · ` +
      `hand taken ${since(took)} · keys done, Send pressed ${since(keysAt)} · ${end} ${since(Date.now())}`);
    try {
      await sendTo(rec, payload, ownerOf(b), wait, () => { keysAt = Date.now(); });
    } catch (e) {
      // «refused» only where nothing went in; any other end may have (the reader)
      said(UNSENT.has(e.code) ? `refused (${e.code})` : `not confirmed — may have gone in (${e.code || "error"})`);
      throw e;
    }
    said("answered");
    return [202, { accepted: true, queue: 0, steered: true }];
  }
  // its files ride with the text to the driver, which attaches them with the app's own «add files» (DGO-2575)
  const payload = wrap(text, files.length ? { files } : {});
  const behind = driving && !isTheDrive("send", id, payload);   // another message is being typed: this one waits
  const own = live().get(id);
  const inTurn = !!own && own.status === "busy" && !deadFile(own);   // a turn that ends by itself (a dead file: none)
  // A message behind the hand gets its place in the line at once, as before (msg 2243); the line now starts it the
  // moment the hand's keys are done, not when the call ahead sees its line (DGO-3303, the line's `start` below).
  // A retry of a call still in flight is that call: while the whole call held the hand it met «locked» at the driver;
  // now its keys may be done and the hand free while its line is awaited — so it is refused here (the test caught it).
  if (isTheDrive("send", id, payload)) throw lockedFail();
  // another message to this session not yet answered: its turn is about to run — the line holds this one for it
  const sameSession = inFlightTo(id);
  // a sender that may not be queued (queue:false) never goes straight in after another message of its session: its
  // Return would join that turn instead of being refused «busy» (the second reader)
  if (b.queue === false && sameSession) throw lockedFail();
  if (b.queue !== false && (!driving || behind || sameSession) &&
      (turns.count(id) || inTurn || behind || sameSession || !turns.allows(ownerOf(b)))) {
    const { place, qid } = turns.enqueue("send", id, payload, ownerOf(b), keepOf(b));
    return [202, { accepted: true, queued: true, queue: place, qid, note: queuedNote(place, inTurn || sameSession) }];
  }
  const t0 = performance.now();
  try { await sendTo(rec, payload, ownerOf(b)); }
  catch (e) {
    try {                                             // a line for the log: never another answer than the refusal's own
      const line = directEndLine(id, e, performance.now() - t0);
      if (line) console.error(line);
    } catch { /* an error that cannot be put in words is answered as it is */ }
    throw e;
  }
  return [202, { accepted: true, queue: 0 }];
}

// ── the composer's menus and «add files» (DGO-2575, COMPOSER-MAP.md) ─────────────────────────────────────
// The app has no API for them, so they are the owner's gestures too (desktop/drive: `model`, `mode`, and the files and
// settings a message carries). A message that carries more than its words goes to the driver — and through the line —
// as ONE string: an invisible mark, the JSON of what it carries, a newline, the words (drive's `unwrap`).
const ENVELOPE = "⁣bina-envelope⁣";
// A text that itself begins with the mark is wrapped too (with nothing): words can never pass for what a message carries
// (second reader, DGO-2575 — a forged mark would have bypassed receiptsOf and settingsOf).
const wrap = (text, meta) => (Object.keys(meta).length || text.startsWith(ENVELOPE) ? `${ENVELOPE}${JSON.stringify(meta)}\n${text}` : text);
const FILES_ONLY = "(קבצים מצורפים)";
const APP_UID = Number(process.env.BINA_CLAUDE_DESKTOP_PUID || 1000), APP_GID = Number(process.env.BINA_CLAUDE_DESKTOP_PGID || 1000);
const UPLOADS = ".claude/uploads/bina-door";          // under the app's HOME, where its file chooser is pointed
const RECEIPT = /^\.claude\/uploads\/bina-door\/[A-Za-z0-9_-]{1,80}\/[0-9a-f]{8}-[^/\0]{1,180}$/;
const MODES = [{ id: "auto", name: "Auto" }, { id: "default", name: "Manual" }, { id: "acceptEdits", name: "Accept edits" },
               { id: "plan", name: "Plan" }, { id: "bypassPermissions", name: "Bypass permissions" }];
const EFFORT_ORDER = ["max", "xhigh", "high", "medium", "low"];
const EFFORTS = new Set(EFFORT_ORDER);
// The model picker's list, as the app itself holds it: its live catalog (Claude Code's cache, surface `ccd`), newest first
// — less the models the app says it cannot run here (disabledModels).
function catalog() {
  const off = disabledModels(), listed = catalogListed();
  return off.size ? listed.filter((m) => !off.has(nameKey(m))) : listed;
}
// A model the app marks disabled is not one its picker sets (DGO-3982, DGO-3967). Claude Code's cache lists a model before
// this app's build can run it, and the app says so in its own ~/.claude.json — measured on the HP 2026-12-22 20:52Z:
// additionalModelOptionsCache [{label: "Opus 5.6 (disabled)", description: "Update to 2.1.354+ to use Opus 5.6",
// disabled: true}, {… "Sonnet 5.6 (disabled)" …}]. Listed all the same, «opus» and «sonnet» resolved to them: each start
// cost ~18 s at the model menu («the button reads 'Model: Opus 5.5 Extra', not 'Model: Opus 5.6'», the tree's log,
// 23:14Z) and the owner's message, and only the group's count of refusals knew (route.py NOT_OFFERED: two strikes, six
// hours, then two more messages). Here such a model leaves the catalog — a family is the newest the app runs — and a
// caller that names it is told so at once, never started on another (disabledWhy).
// → Map(the model's name, lower case → the app's own words for it). The name is the label less a trailing «(disabled)»
// and nothing else: a label that ends in another parenthetical («Opus 5.6 (1M context)») names that, never the plain
// model (the reader) — one missed fails at the menu as before, one wrongly marked would lower a family in silence.
// Read once per stamp of the file: one that does not parse (mid-write) keeps what was last read and is not parsed
// again at every question (14 ms each on its 300 KB, the reader's measure) — a read the system refused is asked
// again at the next; no such file: nothing is marked.
function disabledModels() {
  // what was last read is kept on the function itself — no binding of the module a first call could come before
  const read = disabledModels.read || (disabledModels.read = { stamp: "", marked: new Map() });
  let stamp = "";
  try {
    const f = path.join(DESK, ".claude.json"), st = fs.statSync(f);
    stamp = `${st.mtimeMs}:${st.size}`;
    if (stamp !== read.stamp) {
      const opts = JSON.parse(fs.readFileSync(f, "utf8")).additionalModelOptionsCache, marked = new Map();
      for (const o of Array.isArray(opts) ? opts : []) {
        if (!o || o.disabled !== true || typeof o.label !== "string") continue;
        const name = o.label.replace(/\s*\(disabled\)\s*$/i, "").trim().toLowerCase();   // «Opus 5.6 (disabled)» → opus 5.6
        if (name) marked.set(name, typeof o.description === "string" ? o.description.replace(/\s+/g, " ").trim().slice(0, 120) : "");
      }
      disabledModels.read = { stamp, marked };
    }
  } catch (e) {
    if (e && e.code === "ENOENT") disabledModels.read = { stamp: "", marked: new Map() };
    else if (stamp && !e.code) disabledModels.read = { stamp, marked: read.marked };   // its words, not a read the system refused
  }
  return disabledModels.read.marked;
}
function nameKey(m) { return String((m && m.name) || "").trim().toLowerCase(); }
// a model the cache lists and the app marks disabled, by its id (`[1m]` or not): {name, said} — null for any other
function disabledWhy(id) {
  const off = disabledModels();
  if (!off.size || typeof id !== "string") return null;
  const m = catalogListed().find((x) => x.id === id.replace(/\[1m\]$/i, ""));
  return m && off.has(nameKey(m)) ? { name: m.name, said: off.get(nameKey(m)) } : null;
}
// …refused in the drive's own words for a model the picker has not (route.py NOT_OFFERED reads them), before any hand.
// `modelOff`: no passing refusal — the line gives such an item up at once, with these words (lineRetries)
function modelOff(words) { return Object.assign(new Fail(409, "not-sent", words), { modelOff: true }); }
function refuseDisabled(b) {
  const d = b ? disabledWhy(b.model) : null;
  if (d) throw modelOff(`the model ${b.model} is not in the app's catalog here: the Claude app marks ${d.name} disabled${d.said ? ` («${d.said}»)` : ""} — nothing was sent on another`);
}
// every model Claude Code's cache lists for this app, the disabled ones too
function catalogListed() {
  const files = fs.globSync(path.join(DESK, ".claude/cache/model-catalog/*-ccd.json"))
    .map((f) => { try { return [f, fs.statSync(f).mtimeMs]; } catch { return [f, 0]; } }).sort((a, b) => b[1] - a[1]);
  for (const [f] of files) {
    try {
      const models = JSON.parse(fs.readFileSync(f, "utf8")).catalog.config.models;
      return models.filter((m) => (m.offered_on || ["first_party"]).includes("first_party")).map((m) => {
        const opts = (m.thinking && m.thinking.effort_options) || [];
        // `window`: the most context the model can take, as the catalog says it (DGO-2575); the ring measures against
        // records.mjs windowOf, which holds the opt-in models (Opus/Sonnet 4.6) at Claude Code's 200K unless `[1m]`
        return { id: m.id, name: m.name, section: m.section === "main" ? "main" : "overflow",
                 efforts: opts.map((o) => ({ id: o.id, name: o.name })), recommended: (opts.find((o) => o.badge) || {}).id || null,
                 window: Number(m.runtime && m.runtime.max_input_tokens) || null };
      });
    } catch { /* a catalog mid-write, or of another shape */ }
  }
  return [];
}
// what the app's composer starts a new session with: the last session's own (the app carries the choice over)
function composerNow() {
  let last = null;
  for (const r of records().values()) if (!last || (r.createdAt || 0) > (last.createdAt || 0)) last = r;
  return last ? { model: last.model || null, effort: last.effort || null, mode: last.permissionMode || null } : null;
}
function settingsOf(b, keys) {
  const o = {};
  if (keys.includes("model") && typeof b.model === "string" && catalog().some((m) => m.id === b.model)) o.model = b.model;
  if (keys.includes("effort") && EFFORTS.has(b.effort)) o.effort = b.effort;
  if (keys.includes("mode") && MODES.some((m) => m.id === b.mode)) o.mode = b.mode;
  return o;
}
// THE OFFICE'S MODEL (DGO-3700, msg 6014: «למה עברת להשתמש בפאבל בלי שהגדרתי לך»): a session this door opens with no
// model named opens on the office's chosen one, and the New page is put back on it — never on what the app showed before,
// its own default. Measured 2026-12-18 13:35–13:50Z: the group's model was opus, and five workers opened with `dgo agent
// new` (no model) ran on claude-fable-5-2, each put-back returning the page to «Fable 5.2». The choice is the group's
// `azaria.model` (DGO-3338, the one setting), read through the group app's own API (GET /api/settings, as its screen and
// CLI read it) — a runtime setting («/model fable» at any message), so never an env fixed at the compile — and resolved
// on this app's catalog as the group resolves it (route.py resolve, its Claude part): «claude/<id>» or an id as it is; a
// family the newest of it («claude» is Sonnet's); nothing chosen the newest Opus (route.py DEFAULT_MODEL). Read at most
// once a minute; none — the group not here, a model of another door, «off» — leaves both as before.
const OFFICE_MODEL_URL = process.env.BINA_CLAUDE_OFFICE_MODEL_URL ?? "http://azaria-group:8080/api/settings";
const OFFICE_MODEL_EVERY_MS = Number(process.env.BINA_CLAUDE_OFFICE_MODEL_EVERY_MS) || 60000;   // tests: short
const FAMILIES = ["fable", "opus", "sonnet", "haiku"];
export function modelNamed(word, models) {
  let w = String(word || "").trim().toLowerCase();
  w = w.startsWith("claude/") ? w.slice(7) : w === "claude" ? "sonnet" : w;
  const exact = models.find((m) => String(m.id).toLowerCase() === w);
  if (exact || !FAMILIES.includes(w)) return exact || null;
  // the version its id's numbers make: claude-opus-5-5 over claude-opus-5 and claude-opus-4-8 (a date only breaks a tie)
  const ver = (id) => { const n = id.split("-").filter((x) => /^\d+$/.test(x)); return [...n.filter((x) => x.length < 8), "|", ...n.filter((x) => x.length >= 8)]; };
  const newer = (a, b) => { const x = ver(a.id), y = ver(b.id);
    for (let i = 0; i < Math.max(x.length, y.length); i++) {
      if (x[i] === y[i]) continue;
      if (x[i] === "|" || x[i] === undefined) return false;
      if (y[i] === "|" || y[i] === undefined) return true;
      return Number(x[i]) > Number(y[i]);
    }
    return false; };
  return models.filter((m) => String(m.id).toLowerCase().split("-").includes(w)).reduce((a, m) => (!a || newer(m, a) ? m : a), null);
}
// THE OFFICE'S EFFORT (DGO-3976, msg 7139: «חייב שברמת המוצר ברירת מחדל מתחיל אקסטרה ואפשר לנהל הכל מעזריה»): a session
// opened with no effort named opens on the group's `azaria.effort`, beside its model; empty, or the group not here:
// xhigh («Extra»), the product's own. Measured 2026-12-22: the app keeps the level per ACCOUNT, and a new account's is the
// model's recommended one — from the sign-in of 02:47 every session opened on medium, and nothing said so. A level the
// model has not is the nearest below it; a model with none is asked none.
const DEFAULT_EFFORT = "xhigh";
export function effortFor(word, model) {
  const have = new Set(((model && model.efforts) || []).map((e) => e.id));
  return EFFORT_ORDER.slice(EFFORT_ORDER.indexOf(EFFORTS.has(word) ? word : DEFAULT_EFFORT)).find((e) => have.has(e))
      || EFFORT_ORDER.findLast((e) => have.has(e)) || null;      // none that low: its lowest
}
// …on the model `id` of the app's catalog. One that does not hold it (mid-write), or lists no level for any model (another
// shape): the level itself — the drive finds it in the app's own menu, or says so; never the account's own, unsaid
function effortOn(word, id, models = catalogListed()) {   // a model's levels are its own, marked disabled or not
  const m = models.some((x) => x.efforts.length) ? models.find((x) => x.id === String(id || "").replace(/\[1m\]$/i, "")) : null;
  return m ? effortFor(word, m) : EFFORTS.has(word) ? word : DEFAULT_EFFORT;
}
let officeRead = { at: 0, word: null, effort: null, said: undefined };   // the group's word as last read (a read that failed keeps it)
// …kept on disk too: a door just restarted on a loaded machine, whose first read ran out of time, opened conversations on
// the app's own last model and level instead of the DGO's, and said so only in the log (DGO-3360)
const OFFICE_WORD_FILE = path.join(STATE, "office-model.json");
if (OFFICE_MODEL_URL && OFFICE_MODEL_URL !== "off") {
  try {
    const k = JSON.parse(fs.readFileSync(OFFICE_WORD_FILE, "utf8"));
    if (typeof k.word === "string" && k.word) { officeRead.word = k.word; officeRead.effort = typeof k.effort === "string" ? k.effort : null; }
  } catch { /* never read yet */ }
}
function keepOfficeWord() {
  try {
    fs.writeFileSync(`${OFFICE_WORD_FILE}.tmp`, JSON.stringify({ word: officeRead.word, effort: officeRead.effort }));
    fs.renameSync(`${OFFICE_WORD_FILE}.tmp`, OFFICE_WORD_FILE);
  } catch (e) { console.error(`[bina-claude] the DGO's model was not kept on disk: ${e.message}`); }
}
const officeNow = () => (officeRead.word ? modelNamed(officeRead.word, catalog()) : null);
// The group's word when it names nothing the app runs and a model the app marks disabled — its exact id, or a family
// whose every model is marked: {id, name, said}. A start that names no model is then refused, in the same words as one
// that names it — never opened on the app's own instead, a model nobody chose (the reader: with the group on
// «claude/claude-opus-5-6» such a start answered 201 on whatever the page showed).
function officeDisabled() {
  if (!officeRead.word || officeNow()) return null;
  const m = modelNamed(officeRead.word, catalogListed()), d = m ? disabledWhy(m.id) : null;
  return d ? { id: m.id, ...d } : null;
}
// What a start names, checked where it is started or put in the line: a model named before the app marked it (a
// promise's, a line's item kept from before), or none and the DGO's own a marked one
function refuseModelOff(set) {
  refuseDisabled(set);
  if (!(set && set.model)) refuseOfficeDisabled();
}
function refuseOfficeDisabled() {
  const d = officeDisabled();
  if (d) throw modelOff(`the DGO's model «${officeRead.word}» is ${d.id}, and the model ${d.id} is not in the app's catalog here: the Claude app marks ${d.name} disabled${d.said ? ` («${d.said}»)` : ""} — nothing was sent on another`);
}
// a start's settings with what it left out as the office has it — its model (DGO-3700), its effort (DGO-3976); as last
// read, never waited for here
function officeSet(set = {}) {
  const om = officeNow(), models = catalogListed(), model = set.model || (om && om.id) || null;
  // no model named and none of the office's: the app's own, as its last session was recorded
  const effort = effortOn(set.effort || officeRead.effort, model || (composerNow() || {}).model, models);
  const { effort: _e, ...rest } = set;
  return { ...rest, ...(model ? { model } : {}), ...(effort ? { effort } : {}) };
}
// a message's payload with `set` in its envelope, its files as they were
function withSet(payload, set) {
  const s = String(payload);
  if (!s.startsWith(ENVELOPE)) return wrap(s, { set });
  const nl = s.indexOf("\n"), meta = JSON.parse(s.slice(ENVELOPE.length, nl));
  return `${ENVELOPE}${JSON.stringify({ ...meta, set })}\n${s.slice(nl + 1)}`;
}
// One read at a time, its callers meanwhile waiting for it. Measured on the HP 2026-12-18 18:17Z at a load of 35: the
// group answered in 0.7–2.1 s, and a 2 s limit lost the read after a restart — so 5 s, and a read that failed is asked
// again in 10 s, not a minute later (its last word kept meanwhile)
const OFFICE_MODEL_AGAIN_MS = Math.min(10000, OFFICE_MODEL_EVERY_MS);
// …and a start asks for one of these last seconds (DGO-3976): a level or a model he has just set is the next session's,
// not the one's after a minute — unless the last read failed, then as above
const OFFICE_START_MS = Math.min(5000, OFFICE_MODEL_EVERY_MS);
async function officeModel(within = OFFICE_MODEL_EVERY_MS) {
  if (OFFICE_MODEL_URL && OFFICE_MODEL_URL !== "off" && !officeRead.reading
      && Date.now() - officeRead.at > (officeRead.failed ? OFFICE_MODEL_EVERY_MS : within)) {
    officeRead.at = Date.now();
    officeRead.reading = (async () => {
      try {
        const r = await fetch(OFFICE_MODEL_URL, { signal: AbortSignal.timeout(5000) });
        const a = r.ok ? ((await r.json()) || {}).azaria : null;
        if (!a || typeof a !== "object") throw new Error(`no settings (HTTP ${r.status})`);
        const was = `${officeRead.word}\n${officeRead.effort}`;
        officeRead.word = String(a.model || "").trim() || "opus";
        officeRead.effort = String(a.effort || "").trim() || null;
        officeRead.failed = false;
        if (`${officeRead.word}\n${officeRead.effort}` !== was) keepOfficeWord();
      } catch { officeRead.failed = true; officeRead.at = Date.now() - OFFICE_MODEL_EVERY_MS + OFFICE_MODEL_AGAIN_MS; }   // the last word kept
      // …and for a session this door does not open: one opened by hand in the app, or by its scheduled task
      await keepLevel({ file: path.join(DESK, ".claude", "settings.json"), word: officeRead.effort, known: officeRead.word !== null, models: catalogListed().map((m) => String(m.id)),
                        uid: APP_UID, gid: APP_GID, log: (t) => console.error(`[bina-claude] ${t}`) });
    })().finally(() => { officeRead.reading = null; });
  }
  if (officeRead.reading) await officeRead.reading;
  const m = officeNow(), off = m ? null : officeDisabled(), effort = officeSet({}).effort;
  const said = `${m ? m.id : off ? `${off.id} disabled` : null} ${effort}`;
  if (said !== officeRead.said) {
    officeRead.said = said;
    console.error(`[bina-claude] a new session that names no effort starts on ${effort || "none: its model has none"}` +
                  (!effort ? "" : officeRead.effort ? ` (the office's «${officeRead.effort}»)` : " (the default)"));
    console.error(m ? `[bina-claude] the office's model is «${officeRead.word}» → ${m.id} (${m.name}): a new session that names none starts on it, and the New page is put back on it`
                  : off ? `[bina-claude] the DGO's model is «${officeRead.word}» → ${off.id}, which the Claude app marks disabled${off.said ? ` («${off.said}»)` : ""}: a new session that names none is refused until the app runs it or the DGO's model changes`
                    : `[bina-claude] the office's model is ${officeRead.word ? `«${officeRead.word}», not a model of this app` : "not read"}: a new session that names none starts on the app's own`);
  }
  return m;
}
// a message's files: receipts this door gave for THIS session, or for the promise it started from
function receiptsOf(files, owners) {
  if (!Array.isArray(files) || !files.length) return [];
  const dirs = new Set(owners.filter(Boolean).map((o) => o.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 80)));
  const ok = files.filter((f) => typeof f === "string" && RECEIPT.test(f) && dirs.has(f.split("/")[3]) && fs.existsSync(path.join(DESK, f))).slice(0, 10);
  if (ok.length !== files.length) throw new Fail(400, "bad-file", "a file of this message is not one this door took for this conversation (upload it first)");
  return ok;
}
// files kept for a week, then gone: what a message attached is in the app's own record of it by then
function pruneUploads() {
  const root = path.join(DESK, UPLOADS), old = Date.now() - 7 * 86400000;
  let dirs = [];
  try { dirs = fs.readdirSync(root); } catch { return; }
  for (const d of dirs) {
    try { if (fs.statSync(path.join(root, d)).mtimeMs < old) fs.rmSync(path.join(root, d), { recursive: true, force: true }); } catch { /* gone meanwhile */ }
  }
}
// A file for a session (or a promise of one), kept beside the app as its user until its message attaches it.
async function takeFile(req, url, owner) {
  const name = String(url.searchParams.get("name") || "file").replace(/[\\/\0]/g, "_").slice(0, 180) || "file";
  const body = await readBody(req, 25 << 20);
  if (!body.length) throw new Fail(400, "empty", "the file is empty");
  pruneUploads();
  const dir = path.join(DESK, UPLOADS, owner.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 80));
  fs.mkdirSync(dir, { recursive: true });
  const file = `${crypto.randomBytes(4).toString("hex")}-${name}`;
  fs.writeFileSync(path.join(dir, file), body, { mode: 0o600 });
  for (const p of [path.join(DESK, ".claude/uploads"), path.join(DESK, UPLOADS), dir, path.join(dir, file)]) {
    try { fs.chownSync(p, APP_UID, APP_GID); } catch { /* not root here: the app's own user already */ }
  }
  const receipt = `${UPLOADS}/${path.basename(dir)}/${file}`;
  return [201, { receipt, attachment: receipt, name }];
}
// A going session's model + effort (`model`), or its run mode (`mode`) while it is idle, set in its composer's menus; the
// answer is what the app's record says after. It waits for the app's one hand this long, not refused «locked» at once —
// with the drive's own 150 s inside the 210 s Azaria's door waits for this one.
const SET_WAIT_MS = 45000;
async function setComposer(rec, verb, b) {
  if (verb !== "mode") refuseDisabled(b);          // a model the app marks disabled: said at once, the session as it was
  const want = settingsOf(b, verb === "mode" ? ["mode"] : ["model", "effort"]);
  if (want.effort) {                                // a level its model has not: the nearest below it (DGO-3976)
    want.effort = effortOn(want.effort, want.model || rec.model);
    if (!want.effort) delete want.effort;
    // …and a model with none has nothing to set: said as it is, no refusal (the third reader)
    if (!Object.keys(want).length) return { id: rec.sessionId, provider: "anthropic", model: rec.model || null, effort: rec.effort || null, mode: rec.permissionMode || null };
  }
  if (!Object.keys(want).length) throw new Fail(400, "bad-setting", `nothing the app's ${verb} menu offers was asked for`);
  // its model and effort are chosen by name, nothing typed: in a turn too, and they hold from its next one (DGO-3976)
  if (verb === "mode" && midTurn(live(), rec.sessionId)) throw new Fail(409, "busy", "the session is in a turn: its menus are changed once it ends");
  const j = await drive([verb, rec.sessionId], JSON.stringify(want), { ms: SET_WAIT_MS });
  if (want.effort) effortOffOf.delete(rec.sessionId);
  return { id: rec.sessionId, provider: "anthropic", model: j.model || null, effort: j.effort || null, mode: j.mode || null };
}

// How a promise's start that the line gave up on ends it. One that may have been delivered keeps that answer for good
// (`failed`, and a rejected start: a retry of the message gets it, never a second start), and a later message's «not
// sent» never hides it. One that sent nothing is only said (`unsent`): the next message starts the promise as usual.
// `at`: when the line gave it up — its read says it with its words (DGO-3670: a drop read «idle (blank)», no time)
function endPromise(pd, code, maybe, why, extra = {}, at = Date.now()) {
  if (pd.failed) return;
  pd.endedAt = at;
  if (!maybe) { pd.unsent = code; pd.unsentWhy = why; return; }
  pd.failed = code;
  pd.why = why;                                       // said with it in its read: one line, why (DGO-3491)
  // a refusal keeps the status the direct start answers: the app opened it on another model is 409 (DGO-3491), in a
  // wider permission mode 409 too (DGO-3863), the account's limit 402 with its reset and its session (DGO-3091: never
  // a status its sender repeats)
  pd.start = Promise.reject(Object.assign(new Fail(["model-mismatch", "mode-mismatch"].includes(code) ? 409 : code === "usage-limit" ? 402 : 502, code, why), extra));
  pd.start.catch(() => {});
}

// A start that ended «not-confirmed» (typed and sent, its session not seen in the driver's time) or «unknown» (no answer)
// may have made its session after all: the app shows it a moment later. Msg 2177: Azaria's screen said «לא ידוע אם
// נשלח» for hours over «היי», which had become local_02a7caba and been answered. Such a promise adopts the session that
// appeared with its very words — made within the start's own minutes, its first message those words, claimed by
// nothing else — and only when exactly one session matches and no other such promise has the same words: two «היי»s
// at once are never guessed apart. Then it reads as that session, and its sender (Azaria's screen) moves to it.
const LATE = new Set(["not-confirmed", "unknown"]);
// The words as the app's editor gives them back: Unicode's compatibility form, without the bidi marks — the drive's own
// words(), which is how the drive itself confirms a start. This compared them with only their spaces made one, and the
// app gives a pasted text back rewritten: «@» comes back «＠» and «…» comes back «...». Msg 7307, 2026-12-22 23:06Z: Send
// was pressed, the app wrote the message 100 s later — 3 s before the drive's call ended «not-confirmed» — and
// local_c5cd4218 answered it; its first words were the promise's own, one «＠» and twelve «...» apart, so no promise
// ever adopted it and the owner read «השיחה החדשה להודעה הזאת לא נפתחה» over a conversation that had answered
// (DGO-3982). For every comparison with what a TRANSCRIPT shows; two messages of a sender are compared as they were
// sent (sameSaid). Normalised, then the marks taken out — the drive's order, kept the same on purpose.
const BIDI_MARKS = /[\u061C\u200E\u200F\u202A-\u202E\u2066-\u2069]/g;
const flatWords = (s) => String(s || "").normalize("NFKC").replace(BIDI_MARKS, "").replace(/\s+/g, " ").trim();
const sentWords = (s) => String(s || "").replace(/\s+/g, " ").trim();
const typedOf = (payload) => (String(payload).startsWith(ENVELOPE) ? String(payload).slice(String(payload).indexOf("\n") + 1) : String(payload));
// the same words, whatever envelope carries them (files sent again have new receipts): a retry, never a later message —
// after a start the account's limit refused, the one test between its retry and a second copy in its session (DGO-3091)
const sameSaid = (a, b) => sentWords(typedOf(a)) === sentWords(typedOf(b));
const firstSaid = new Map();   // app id → the words of its first message (read once, from the head of its transcript)
// the words of each message typed into a session, from the head of its transcript ([] while it has none)
function typedIn(rec) {
  const file = transcriptOf(rec);
  if (!file) return [];
  let head = "";
  try {
    const fd = fs.openSync(file, "r");
    try { const b = Buffer.alloc(262144); head = b.subarray(0, fs.readSync(fd, b, 0, b.length, 0)).toString("utf8"); }
    finally { fs.closeSync(fd); }
  } catch { return []; }
  const said = [];
  for (const line of head.split("\n")) {
    let r; try { r = JSON.parse(line); } catch { continue; }
    if (r.type !== "user" || !r.message || r.isMeta) continue;
    // the app writes its own context into the first message (a `<system-reminder>` block, measured 03:20Z) and wraps
    // what the driver pasted in `<pasted_content id=…>` tags: what was typed is the rest — what userText() shows
    const w = flatWords(userText(r.message.content));
    if (w) said.push(w);
  }
  return said;
}
function firstWords(rec) {
  if (firstSaid.has(rec.sessionId)) return firstSaid.get(rec.sessionId);
  const w = typedIn(rec)[0];
  if (!w) return null;                                  // not written yet: read again next time
  firstSaid.set(rec.sessionId, w);
  return w;
}
// A warm start (the pool's session, DGO-3349) that ended «not-confirmed» or «unknown»: its session is known, but it was
// made long before and its first words are the brief — so it is adopted when its transcript shows the request's words
// AFTER the brief (the second reader). Its id → {said, at}; forgotten after LATE_WARM_MS.
const lateWarm = new Map();
const LATE_WARM_MS = 600000;
function adoptLate() {
  for (const [id, w] of lateWarm) if (Date.now() - w.at > LATE_WARM_MS) lateWarm.delete(id);
  const late = [];
  for (const [pid, pd] of pending) {
    if (pd.id || !LATE.has(pd.failed) || !pd.text) continue;
    const end = (turns.failedFor(pid).find((x) => x.maybe) || {}).at;
    if (end) late.push({ pid, pd, end, said: flatWords(typedOf(pd.text)) });
  }
  if (!late.length) return;
  // …a session a refused start made (`session`, DGO-3091) too: never adopted by another promise (the sixth reader)
  const claimed = new Set([...pending.values()].flatMap((p) => [p.id, p.session]).filter(Boolean));
  const free = [...records().values()].filter((r) => !claimed.has(r.sessionId) && !delivered.has(r.sessionId) && !turns.promiseOf(r.sessionId));
  for (const l of late) {
    if (!l.said || late.some((o) => o !== l && o.said === l.said)) continue;
    // made between the start's beginning (a drive lasts 200 s at most) and two minutes after its end
    const near = free.filter((r) => { const c = Number(r.createdAt) || 0; return c >= l.end - 210000 && c <= l.end + 120000; });
    const warm = free.filter((r) => { const w = lateWarm.get(r.sessionId); return w && w.said === l.said && typedIn(r).slice(1).includes(l.said); });
    const hits = [...near.filter((r) => firstWords(r) === l.said), ...warm];
    if (hits.length !== 1) continue;
    const id = hits[0].sessionId, was = l.pd.failed;
    lateWarm.delete(id);
    l.pd.id = id;
    delete l.pd.failed; delete l.pd.unsent;
    l.pd.start = Promise.resolve(id);
    turns.keep(l.pid, id);                              // on disk: a restart reads the promise as this session
    if (l.pd.owner) turns.own(id, true);                // the owner's start, late: his turn (DGO-3169)
    claimed.add(id);
    console.error(`[bina-claude] ${l.pid}: its start ended «${was}», and the app shows its session with its words — ${id}`);
  }
}
// …and the level that start asked is held against the session the app made of it (DGO-3976): nothing had read its record, so
// a level that could not be set went unsaid — local_fa707bf0, 2026-12-22 17:09Z, on Medium where the default is Extra. For
// a promise and for a direct start alike; exactly one session with its words, as above, or none is touched.
const effortLate = [], EFFORT_LATE_MS = 150000;           // {said, asked, why, at: the start's end}
function settleLateEffort() {
  for (let i = effortLate.length - 1; i >= 0; i--) if (Date.now() - effortLate[i].at > EFFORT_LATE_MS) effortLate.splice(i, 1);
  if (!effortLate.length) return;
  const free = [...records().values()].filter((r) => !delivered.has(r.sessionId));
  for (const l of [...effortLate]) {
    if (!l.said || effortLate.some((o) => o !== l && o.said === l.said)) continue;
    const hits = free.filter((r) => { const c = Number(r.createdAt) || 0; return c >= l.at - 210000 && c <= l.at + 120000 && firstWords(r) === l.said; });
    if (hits.length !== 1 || !hits[0].effort) continue;   // not shown yet, or not told apart: looked at again
    effortLate.splice(effortLate.indexOf(l), 1);
    if (hits[0].effort !== l.asked) effortOff({ id: hits[0].sessionId, effort_mismatch: { asked: l.asked, got: hits[0].effort, ...(l.why ? { why: l.why } : {}) } });
  }
}
setInterval(() => { try { adoptLate(); } catch (e) { console.error(`[bina-claude] adopting a late session failed: ${e.message}`); }
                    try { settleLateEffort(); } catch (e) { console.error(`[bina-claude] a late session's effort was not read: ${e.message}`); } },
            Number(process.env.BINA_CLAUDE_ADOPT_EVERY_MS) || 5000).unref();   // tests: short

// A promise of the line outlives an adapter restart (`pending` is in memory; the line and its outcomes are on disk):
// still waiting, started as a session, or given up — then why, and its answer is kept. Read back the same wherever it is
// first met after a restart: a request (find), the line's start of a message of it, or the line's record of a failure
// of one — never made bare there (DGO-3091, the sixth reader: the line's first tick after a restart met a later message
// of a promise whose start had ended, made it bare with «no-session» as its only mark, and a message posted next started
// a SECOND session; the race behind turn-queue-http's «after a deploy…», which failed under load)
function revived(given) {
  if (!pending.has(given) && String(given).startsWith("pending-")) {
    // its own end is the first thing the line gave up on for it (a later message's «not sent» comes after) — known
    // even while a later message of it still waits: that one will never start it
    const id = turns.keptOf(given), ends = !id ? turns.failedFor(given) : [];
    if (id || ends.length || turns.place(given)) {
      const pd = { at: Date.now(), start: null, id: id || null };
      // a start that may have been delivered is its answer for good; else the last «not sent» is only said (a start
      // the account's limit refused: its session was in its 402, never kept — after a restart a later message of it is
      // «no-session», nothing typed: DGO-3091)
      const lost = ends.find((x) => x.maybe) || ends[ends.length - 1];
      if (lost) endPromise(pd, lost.code, !!lost.maybe, `${given}'s start ended «${lost.code}»`, {}, lost.at);
      if (!id && turns.typedFor(given)) pd.text = turns.typedFor(given);   // so a late session can still be adopted
      pending.set(given, pd);
    }
  }
  return pending.get(given) || null;
}

// A promise named by its first hex (`pending-53002f31`, as the desk wrote it, DGO-3670) → its whole id, when exactly
// one promise of this door — in memory, or the line's on disk for a day — starts with it; the words as given otherwise
// (a whole id, or an id nobody gave: find() says «no session» as before). Two that match are said, never guessed.
function promiseNamed(given) {
  if (!/^pending-[0-9a-f]{8}[0-9a-f-]*$/i.test(given) || pending.has(given)) return given;
  const all = new Set([...pending.keys(), ...turns.promises()]);
  if (all.has(given)) return given;
  const hits = [...all].filter((id) => id.startsWith(given.toLowerCase()));
  if (hits.length > 1) throw new Fail(409, "ambiguous", `${hits.length} promises start with ${given}`);
  return hits[0] || given;
}

function find(given) {
  revived(given);
  if (pending.has(given)) {
    const real = pending.get(given).id;
    if (!real) return { pendingId: given };
    given = real;
  }
  const recs = records();
  if (recs.has(given)) return { rec: recs.get(given) };
  const hits = [...recs.keys()].filter((id) => id.startsWith(given) || id.startsWith(`local_${given}`));
  if (hits.length === 1) return { rec: recs.get(hits[0]) };
  if (hits.length > 1) throw new Fail(409, "ambiguous", `${hits.length} sessions start with ${given}`);
  throw new Fail(404, "no-session", `the app has no session ${given}`);
}

// ── the transcript as the contract's events ───────────────────────────────────────────────────────
// One parser per session, fed only the bytes appended since its last read, so seq is stable across
// reads (since= replay works) and following a long session costs only its new lines. The transcripts
// run to tens of MB, so a parser keeps only its last KEEP events (seq goes on counting), reads its file
// in CHUNK pieces, and is forgotten once nobody has followed or read it for FORGET.
const parsers = new Map();   // app id → {file, offset, decoder, rest, events, seq, open, turn, idle, used, subs, context}
const KEEP = 3000;
const CHUNK = 4 << 20;
const FORGET = 600000;

function flat(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) return content.map((c) => (typeof c === "string" ? c : c.text || (c.type ? `[${c.type}]` : ""))).join("\n");
  return content == null ? "" : JSON.stringify(content);
}

// What the owner (or a caller) said: the text parts, without the app's own <system-reminder> blocks — and without the
// <pasted_content id=…> tags the app wraps around what the driver pasted (Azaria's screen showed them around his words,
// msg 2177's proof shot, 03:27Z).
function userText(content) {
  const parts = typeof content === "string" ? [content]
    : (content || []).filter((c) => c && c.type === "text").map((c) => c.text || "");
  return parts.join("\n").replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, "")
    .replace(/<\/?pasted_content\b[^>]*>/g, "").trim();
}

function event(p, type, data = {}, at = now()) {
  const e = { type, seq: ++p.seq, at, turn: p.turn, ...data };
  // the warm pool's own first turn — its brief and «ready» (DGO-3349) — is nobody's conversation: never kept, never sent
  if (p.brief && p.turn === p.brief) return { ...e, pooled: true };
  p.events.push(e);
  if (p.events.length > KEEP + KEEP / 10) p.events.splice(0, p.events.length - KEEP);
  return e;
}

function parse(p, r) {
  // the context the session uses (DGO-2575, records.mjs contextStep), settled by every record that says it — a meta line
  // and a subagent's too go through here first. The parser already reads each line once, so the ring costs one number.
  const c = contextStep(r);
  if (c !== undefined) p.context = c;
  const ev = (type, data) => event(p, type, data, r.timestamp || now());
  const out = [];
  // The office's Stop hook sending Claude back after its answer is a meta line of the person's role. It is no
  // message of the person's, but what Claude writes next is the same turn going on — said as its own `hook`
  // event, so a reader does not take the second answer for a reply to something new (DGO-2037).
  if (r.isMeta && !r.isSidechain && r.type === "user" && r.message && /^Stop hook feedback/.test(userText(r.message.content) || ""))
    return [ev("hook", { text: userText(r.message.content).slice(0, 400) })];
  if (r.isMeta || r.isSidechain) return out;
  // A message the person typed WHILE the turn ran (a steer, DGO-3301): the app keeps it as a `queued_command` attachment
  // whose origin is «human» (measured on the Dell 2026-12-15: «DGO-3301 steer-drive…», commandMode «prompt»), never as a
  // user record — so it was dropped here, and a steer's words lived only in the screen's own bubble, lost on a reload
  // (074fa938d). Said as the person's, INSIDE the running turn (source «steer»): no new turn. The app's other queued
  // items are nobody's words here and are never said: a task's notification (origin «task-notification», 338 of 384
  // on this office), another session's message and a delivery notice (meta, origin «peer» or none).
  if (r.type === "attachment" && r.attachment && r.attachment.type === "queued_command") {
    const a = r.attachment;
    if (a.isMeta || !a.origin || a.origin.kind !== "human" || (a.commandMode && a.commandMode !== "prompt")) return out;
    // a string, or a list of blocks (a steer with files, unmeasured): userText reads both (the reader)
    const text = userText(typeof a.prompt === "string" || Array.isArray(a.prompt) ? a.prompt : "");
    if (text) out.push(ev("user", { text: textOf(text), source: "steer" }));
    return out;
  }
  if (r.type === "user" && r.message) {
    const c = r.message.content;
    if (Array.isArray(c) && c.some((x) => x && x.type === "tool_result")) {
      // a result past 8,000 characters goes cut, and says so: the screen shows it as a beginning, not as the whole (DGO-4001)
      for (const x of c) if (x.type === "tool_result") { const t = flat(x.content); out.push(ev("tool.result", { id: x.tool_use_id, ok: !x.is_error, text: t.slice(0, 8000), ...(t.length > 8000 ? { cut: true } : {}) })); }
      return out;
    }
    const text = userText(c);
    // Esc on the screen: the app writes a marker, not a message — it ends the turn, it starts none.
    if (/^\[Request interrupted/.test(text)) {
      if (p.open) { p.open = false; out.push(ev("turn.end", { reason: "cancelled" })); }
      return out;
    }
    // A slash command typed on the screen and its local output are not a turn of Claude's.
    if (!text || /^<(command-name|command-message|local-command-std(out|err))>/.test(text)) return out;
    // A compaction's summary is the app's, not the person's: the turn goes on with it. It is still said (the screen
    // shows it as a note), but it opened a turn of its own — and a compaction in the middle of a turn ended that turn
    // «interrupted» for every follower: Azaria said «נעצר» while Claude went on working (DGO-2575).
    if (r.isCompactSummary) { out.push(ev("user", { text: textOf(text), source: "user" })); return out; }
    if (p.open) out.push(ev("turn.end", { reason: "interrupted" }));
    p.turn++;
    p.open = true;
    if (p.turn === 1 && isBrief(text)) p.brief = 1;   // a session the warm pool opened: its first turn is the pool's
    out.push(ev("turn.start"), ev("user", { text: textOf(text), source: "user" }));
    return out;
  }
  if (r.type === "assistant" && r.message) {
    out.push(ev("step.start"));
    // What an event KEEPS is bounded (records.mjs): a tool's arguments were kept whole — a file it wrote, megabytes —
    // in each of the last 3,000 events, and the adapter died of its heap once a minute on the HP (DGO-2188).
    for (const c of r.message.content || []) {
      if (c.type === "text" && c.text) out.push(ev("assistant", { text: textOf(c.text) }));
      // The model's line to the person between commands is a PROGRESS UPDATE, returned inside a thinking block: shown with
      // display «updates», a block that has text is one, and the reasoning comes empty (platform.claude.com, thinking/
      // progress-updates). Given as `reasoning`, the screen folded the words into its grey list of steps (DGO-4537).
      else if (c.type === "thinking" && r.thinkingDisplay === "updates" && String(c.thinking || "").trim()) out.push(ev("assistant", { text: textOf(c.thinking).trim(), update: true }));
      else if (c.type === "thinking" && c.thinking) out.push(ev("reasoning", { text: textOf(c.thinking) }));
      else if (c.type === "tool_use") out.push(ev("tool.call", { id: c.id, name: c.name, args: bounded(c.input) }));
    }
    out.push(ev("step.end"));
    return out;
  }
  // The app's Claude Code closes every turn with its Stop hooks' summary.
  if (r.type === "system" && r.subtype === "stop_hook_summary" && p.open) {
    p.open = false;
    out.push(ev("turn.end", { reason: "completed" }));
  }
  return out;
}

function refresh(rec) {
  let p = parsers.get(rec.sessionId);
  const file = transcriptOf(rec);
  if (!p || p.file !== file) {
    p = { file, offset: 0, decoder: new StringDecoder("utf8"), rest: "", events: [], seq: 0, open: false, turn: 0,
          idle: 0, used: 0, subs: p ? p.subs : new Set() };
    parsers.set(rec.sessionId, p);
  }
  p.used = Date.now();
  if (!file) return p;
  readOn(p);
  p.used = Date.now();         // current from the read's end: a read longer than CURRENT was stale as it was given (DGO-3360)
  return p;
}

// What the transcript holds past what was read, each new line as its events to the followers — a stat when nothing
// changed. Read from the parser's own file: the fast round below (DGO-3349) never rescans the records.
function readOn(p) {
  const file = p.file;
  // A transcript can go between the stat and the read (the app deletes a session): what was read stands.
  let fd;
  try {
    const size = fs.statSync(file).size;
    if (size <= p.offset) return p;
    fd = fs.openSync(file, "r");
    while (p.offset < size) {
      const buf = Buffer.alloc(Math.min(CHUNK, size - p.offset));
      const n = fs.readSync(fd, buf, 0, buf.length, p.offset);
      if (!n) break;
      p.offset += n;
      // The decoder keeps a character the read cut in half for the next read (Hebrew is two bytes a letter).
      const more = p.decoder.write(n < buf.length ? buf.subarray(0, n) : buf);
      // a line of many reads is joined once, when its end comes: copied at every read, one of 30 MB held the door for
      // 11 s on a busy machine, and holds it 0.7 s so (DGO-3360)
      if (!more.includes("\n")) { p.rest += more; continue; }
      const lines = (p.rest + more).split("\n");
      p.rest = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        let r;
        // shrink: a record of megabytes (the HP's longest line was 26.6 MB) is parsed with its long strings cut
        try { r = JSON.parse(shrink(line)); } catch { continue; }
        for (const e of parse(p, r)) if (!e.pooled) for (const send of p.subs) send(e.type, e, e.seq);
      }
    }
  } catch { /* gone, or unreadable now: the next read tries again from where this one stopped */ }
  finally { if (fd !== undefined) try { fs.closeSync(fd); } catch {} }
  return p;
}

// LIVE WORDS (DGO-3349). The app writes an answer's words into its window only when their block is complete — while it
// generates, the window says «Thinking», «N tokens», «Working» — and its transcript gets them within 60 ms of the window
// (measured on the Dell 2026-12-14). So the first words are read the moment they land: every FOLLOW_MS for a followed
// session whose turn runs or that was just handed a message, instead of the round below (once a second).
const FOLLOW_MS = Math.max(50, Number(process.env.BINA_CLAUDE_FOLLOW_MS ?? 150) || 150);
setInterval(() => {
  const t = Date.now();
  for (const [id, p] of parsers) {
    if (!p.subs.size || !p.file) continue;
    const d = delivered.get(id);
    if (p.open || (d && t - d.at < 120000)) { try { readOn(p); } catch { /* the round a second reads it again */ } }
  }
}, FOLLOW_MS).unref();

// Followers are fed by one poll a second: the volume's files give no reliable change events.
// A turn the app's Stop hooks never closed — an API error, a usage limit, a process that died — is
// closed here once the session has been idle (or gone) for three polls in a row: a follower waiting for
// its turn.end must not wait forever. Waiting on the owner is not idle: the turn goes on once he answers.
setInterval(() => {
  try {
    for (const [id, p] of parsers) if (!p.subs.size && Date.now() - p.used > FORGET) parsers.delete(id);
    if (![...parsers.values()].some((p) => p.subs.size)) return;
    const recs = records();
    const st = live();
    for (const [id, p] of parsers) {
      if (!p.subs.size || !recs.has(id)) continue;
      refresh(recs.get(id));
      const s = st.get(id);
      p.idle = p.open && (!s || s.status === "idle") ? p.idle + 1 : 0;
      if (p.idle >= 3) {
        p.open = false;
        p.idle = 0;
        const e = event(p, "turn.end", { reason: "idle" });
        if (!e.pooled) for (const send of p.subs) send(e.type, e, e.seq);
      }
    }
  } catch (e) { console.error(`[bina-claude] poll: ${e.message}`); }   // the next poll tries again
}, 1000).unref();

// ── the hand: desktop/drive inside the app's container ────────────────────────────────────────────
// One at a time: two hands on one keyboard interleave. A second call is refused, not queued: one that
// waited its turn behind a long drive would outlive its caller, who retries — and the message goes twice.
let driving = false;
// …but only a retry can be the drive under way, and a retry carries the same words to the same place. So the drive
// says what it carries, and a message that differs waits in the line instead (msg 2243: the owner's «היי» to an idle
// session was refused «locked» — returned to his composer — because a lane's message to another session was being
// typed; with several lanes at work the hand is busy most of the time).
// DGO-3303: the hand is the KEYBOARD's one turn now, not the whole call. A drive says when its keys are done — the
// driver prints {"hand":"free"} once Return is pressed — and the hand goes on to the next while that message waits for
// its line in the transcript, a reading only (measured: one send 3.0 s, of it ~1.3 s that wait; 4 sends at once landed
// at 1.5 / 5.9 / 12.0 / 19.6 s, each whole call behind the last). IN FLIGHT is every call asked for and not yet
// answered — waiting for the hand, typing, or confirming: a retry of any of them is that call, never a second copy.
// Each call in flight is {verb, target, text, phase}: «waiting» for the hand, or «running» (typing, then confirming).
const inFlight = new Set();
const isTheDrive = (verb, target, text) =>
  [...inFlight].some((d) => d.verb === verb && d.target === (target || null) && d.text === text);
const startsSaid = new Set();                      // …the new conversations asked for right now, as their callers said them
const inFlightTo = (target, phase = null) => [...inFlight].some((d) => d.target === target && (!phase || d.phase === phase));
// who waits for the hand — a stop (CANCEL_WAIT_MS) before all, then a steer (STEER_WAIT_MS): the owner's first, then in
// the order they came. Each gets it the moment it frees, before anything else can take it (handFreed starts its drive
// at once, so `driving` is never false between); the line's messages are not waiters — the line starts them itself
const handWaiters = [];
function nextWaiter() {
  // a message to the stop's OWN session that waited before it (a steer): that one goes now and the stop right after,
  // so the session ends stopped — the owner's last act (the reader). A window call is no such message (round 2)
  const blocker = (s) => handWaiters.findIndex((w, k) => k < s && w.verb === "send" && w.target === handWaiters[s].target);
  const stops = handWaiters.map((w, k) => (w.first ? k : -1)).filter((k) => k >= 0);
  if (stops.length) {
    // the first stop free of such a message goes first — never held behind another session's message (round 2)
    const free = stops.find((s) => blocker(s) < 0);
    return free !== undefined ? free : blocker(stops[0]);
  }
  const o = handWaiters.findIndex((w) => w.owner);
  return o >= 0 ? o : 0;
}
function handFreed() {
  driving = false;
  if (handWaiters.length) {
    const [w] = handWaiters.splice(nextWaiter(), 1);
    clearTimeout(w.timer);
    w.go();
    return;
  }
  // the hand is free: the line looks now, so what waited behind this drive goes next — not at its next look, after a
  // sender who reaches the driver directly took the hand again (after this turn's own code has settled: setImmediate)
  setImmediate(() => { turns.tick().catch((e) => console.error(`[bina-claude] the line's look after a drive failed: ${e.message}`)); });
}
const lockedFail = () => Object.assign(new Fail(409, "locked", "another call is driving the app right now; nothing was sent — send again when it ends"), { held: true });
// (UNSENT — what the driver answers when it pressed nothing — is declared above the turn line, which reads it when
// it loads.)

// `wait` {ms, owner, first}: when the hand is busy, wait up to `ms` for it, served in turn (`first`, a stop: before any
// other waiter) — else «locked» at once, as always.
// `held`: this adapter's own hand, which frees by itself — the line waits for it without backing off (turn-queue.mjs)
// `onKeys`: called once when this call's keys are done (its hand line), before its answer — the line's start (DGO-3303)
// `owner`: whose turn a `new` starts — the cap counts a worker's new conversation from its Return (turnsNow)
function drive(args, text, wait = null, onKeys = null, owner = false) {
  const what = { verb: args[0], target: args[1] || null, text, phase: "waiting", onKeys, owner: !!owner };
  if (!driving) return run(what, args, text);
  if (!wait || !(wait.ms > 0)) return Promise.reject(lockedFail());
  inFlight.add(what);
  return new Promise((resolve, reject) => {
    const w = { owner: !!wait.owner, first: !!wait.first, target: what.target, verb: what.verb,
                // (`onRun`: told the moment this waiter gets the hand — a steer's log says when, DGO-3303)
                go: () => {
                  try { if (wait.onRun) wait.onRun(); } catch { /* a note's failure never strands the waiter (the reader) */ }
                  run(what, args, text).then(resolve, reject);
                } };
    w.timer = setTimeout(() => {
      const k = handWaiters.indexOf(w);
      if (k >= 0) handWaiters.splice(k, 1);
      inFlight.delete(what);
      reject(lockedFail());
    }, wait.ms);
    handWaiters.push(w);
  });
}

// Every stop this door presses, one line in cancels.jsonl (DGO-3796): when it was pressed and answered, whose session, and
// `by` — the app's transcript says «[Request interrupted by user]» whoever stopped it, and four stops of 2026-12-27 could
// not be told from the owner's. stops.py reads it: a stop the office made by itself is a stop mid-work, a person's never.
// by: hung · question · yield (the office's own), refused (a start opened on the wrong model or mode), door (asked for)
const CANCELS = path.join(STATE, "cancels.jsonl");
const CANCELS_MOST = 1 << 20;
function pressStop(by, args, wait = null) {
  let began = null;                       // null: it never got the hand, so nothing was pressed
  const note = (o) => {
    try {
      if (fs.existsSync(CANCELS) && fs.statSync(CANCELS).size > CANCELS_MOST) fs.renameSync(CANCELS, CANCELS + ".1");
      fs.appendFileSync(CANCELS, JSON.stringify({ at: new Date().toISOString(), began, session: args[0], by, ...o }) + "\n");
    } catch (e) { console.error(`[bina-claude] a stop of ${args[0]} (${by}) could not be written down: ${e.message}`); }
  };
  const start = () => { began = new Date().toISOString(); };
  if (!driving) start();
  return drive(["cancel", ...args], "", wait && { ...wait, onRun: start }).then(
    (j) => { note({ cancelled: !!j.cancelled, ...(j.note ? { note: j.note } : {}) }); return j; },
    (e) => { note({ cancelled: UNSENT.has(e.code) ? false : null, error: e.code || "error" }); throw e; });
}

function run(what, args, text) {
  driving = true;
  what.phase = "running";
  inFlight.add(what);
  let holding = true;
  const from = Date.now();                // when this call began: what a start proves of a dialog (dialog.mjs)
  const letGo = () => { if (holding) { holding = false; handFreed(); } };
  const keys = () => { const f = what.onKeys; what.onKeys = null; if (f) f(); letGo(); };
  return new Promise((resolve, reject) => {
    // The driver's SOURCE goes in, not its path: the app's user cannot always reach the checkout. On Exampleu
    // it is mounted under /root, which is 0700 in the desktop's image, so `python3 <path>` was refused
    // (Errno 13) and no message could ever be sent there (DGO-1684). This container reads it as root.
    let source;
    try { source = fs.readFileSync(DRIVE, "utf8"); }
    catch (e) { throw new Fail(502, "no-exec", `the driver could not be read (${e.code || e.message}); nothing was sent`); }
    // the codes this door maps (DGO-3091): the driver answers `usage-limit` only to a door that says it knows it — read
    // on every call, a new driver behind an older door would have its code answered 502, which a relay sends again
    const p = spawn("docker", ["exec", "-i", "-u", "abc", "-e", "HOME=/config", "-e", "DISPLAY=:1", "-e", "BINA_CLAUDE_DOOR_KNOWS=usage-limit", DESKTOP,
                               "python3", ...driverArgs(source), ...args], { stdio: ["pipe", "pipe", "pipe"] });
    let out = "", err = "", late = false;
    // The driver ends itself at 150 s with an answer; this is only for a driver that never answers. Killing
    // the docker client does not stop the driver inside, so the outcome is UNKNOWN, never "failed": a
    // caller that retried a failure could send the message twice.
    const kill = setTimeout(() => { late = true; p.kill("SIGKILL"); }, 200000);
    // its keys done (DGO-3303): the hand goes on while this call waits for its line — its answer is still the LAST line
    p.stdout.on("data", (d) => { out += d; if (holding && /\{"hand": ?"free"\}/.test(out)) keys(); });
    p.stderr.on("data", (d) => { err = (err + d).slice(-2000); });
    p.stdin.on("error", () => { /* the driver ended before reading: its answer (or 'close') says why */ });
    p.on("error", (e) => { clearTimeout(kill); reject(new Fail(502, "no-exec", `docker exec failed: ${e.message}`)); });
    p.on("close", (code) => {
      clearTimeout(kill);
      let j = null;
      try { j = JSON.parse(out.trim().split("\n").pop()); } catch { /* not the driver's answer */ }
      dialogs.met(what.verb, j, from);          // a dialog over the app, met or gone (dialog.mjs, DGO-4341)
      // a start that changed the New page's model says so on every answer, failed ones too (DGO-3491): kept on its Fail
      // …and a send the account's limit refused, when its window resets (DGO-3091)
      // (and its session's id: the app took the message there — never «session: null» for it, the second reader)
      const was = (f) => Object.assign(f, j && j.was ? { was: j.was } : {}, j && j.was_effort ? { was_effort: j.was_effort } : {}, j && j.resets_ms ? { resets_ms: j.resets_ms } : {},
                                       j && j.code === "usage-limit" && j.id ? { session: j.id } : {}, j && j.effort_not_set ? { effort_not_set: j.effort_not_set } : {});
      if (j && j.ok) resolve(j);
      else if (late) reject(new Fail(504, "unknown", "the driver did not answer in 200 s: the message may or may not have been delivered — look at the app before sending it again"));
      // docker exec's own failures: the driver never ran. 126/127 is the command; the engine and the
      // container answer 1 (measured, client 29.9) or 125 with their own words, the driver's never.
      else if (!j && !out.trim() && ([125, 126, 127].includes(code) ||
               /^(Error response from daemon|Cannot connect to the Docker daemon|Error: No such container)/m.test(err))) reject(new Fail(502, "no-exec", `the driver did not run (docker exec ${code}): ${err.trim() || "no reason given"} — nothing was sent`));
      // a refusal after the text went into the app's composer (pasted, or a link filled it) leaves it there, unsent:
      // the owner may still send it from the app, so it is «not known», never tried again blind (DGO-2126) — a start's,
      // on the New page, is typed again by the line after a look at what became of it (leftOnNewPage, DGO-3982)
      // (the drive's own code kept, `drove`: a warm start tells a session that became somebody's from one that did not)
      // (`late`: the drive's late end — no verdict about the page, what it reached left as it was (its `resumes`): under
      // critical memory the line does not count that typing, DGO-3982)
      else if (j && j.left) reject(was(Object.assign(new Fail(409, "left-in-composer", `${j.error || j.code} — the text may wait in the app's composer, unsent: look at the app before sending it again`), { drove: j.code || null, ...(j.resumes ? { late: true } : {}) })));
      // the account's limit is 402, never 429: the app TOOK that message (its line is in the session), and the group's
      // relay sends a 429 (or a 409) again — three copies of it (the third reader); עזריה reads 402 as a plan's refusal
      // (`restored`: the app keeps that session in a window it restored, nothing pressed — a state, not a driver failure)
      // (a question's answer that pressed nothing — no card, no such option, no wait any more: DGO-3597 — is 409 too)
      else reject(was(new Fail(j && j.code === "usage-limit" ? 402 : j && ["busy", "waiting", "locked", "not-focused", "mode-unconfirmed", "restored", "no-card", "no-option", "not-waiting", "not-chosen"].includes(j.code) ? 409 : 502, (j && j.code) || "unknown",
                               (j && j.error) || err.trim() || `the driver said nothing (is ${DESKTOP} running?) — the message may or may not have been delivered`)));
    });
    p.stdin.end(text);
  }).finally(() => {
    inFlight.delete(what);
    letGo();                                    // a call that never said its hand was free gives it back at its end
    // …and the line looks again whenever a call ends with the hand free: an item it held for this session, or one
    // behind the line's own call (whose hand-free look found it busy), goes now, not at the next tick (the reader)
    if (!driving && !handWaiters.length)
      setImmediate(() => { turns.tick().catch((e) => console.error(`[bina-claude] the line's look after a drive failed: ${e.message}`)); });
  });
}

// `owner`: the owner asked for this turn (ownerOf) — said to the line, which counts a session's turn by whoever asked
// for it (DGO-3169). A message's session is said BEFORE the drive, which may take minutes or never confirm («may have
// been delivered»: his all the same), and taken back only when nothing was sent. Once his turn has started, a worker's
// yields if the machine is under its memory floor (yieldForOwner).
// ── the warm pool (DGO-3349, pool.mjs) ─────────────────────────────────────────────────────────────────────
// A new conversation goes into a session opened in advance whose process is up: 1–3 s instead of the app's 40–72 s.
// BINA_CLAUDE_POOL: at most this many primed (0 = off); the size is the app's container's room over the door's floor.
const POOL_MOST = Math.max(0, Number(process.env.BINA_CLAUDE_POOL ?? 1) || 0);
const pool = POOL_MOST ? createPool({ statePath: path.join(STATE, "pool.json"), keepPath: path.join(DESK, ".claude", "bina-keep") }) : null;
// `priming`: a session asked for and not yet shown by the app — {said, at}; `primeBack`: no priming before then (a failed
// one backs off); `warmText`: the request being sent into a warm session, so its retry is refused «locked», never queued
let rounding = false, priming = null, primeBack = 0, warmText = null, poolMem = null;
// the words of a priming typed and left on the New page (DGO-3982): typed again by the next priming, until a start
// there is pressed (cold or primed: the box is empty then) or the session it made shows — kept on disk beside the
// pool's state, so a restart of this driver (every deploy) does not bring a new mark beside them
const PRIME_LEFT = path.join(STATE, "prime-left.txt");
let primeLeft = (() => { try { return fs.readFileSync(PRIME_LEFT, "utf8") || null; } catch { return null; } })();
function leavePrime(words) {
  if ((words || null) === primeLeft) return;      // a cold start pressed with nothing kept: no write
  primeLeft = words || null;
  try { if (primeLeft) fs.writeFileSync(PRIME_LEFT, primeLeft); else fs.rmSync(PRIME_LEFT, { force: true }); }
  catch (e) { console.error(`[bina-claude] pool: the left priming's words not kept on disk (${e.message})`); }
}
let primeOff = 0;                                 // primings in a row the app recorded on another model or effort than asked
let poolHome = null;                              // the office's model the pool's last round saw (DGO-3700)
const PRIME_SHOW_MS = Number(process.env.BINA_CLAUDE_PRIME_SHOW_MS) || 180000, PRIME_BACK_MS = Number(process.env.BINA_CLAUDE_PRIME_BACK_MS) || 600000;
// the app's container's memory (its cgroup) — the real limit, never the VM's /proc/meminfo
// …counted as the machine counts what is available: memory.current charges the container its file cache too, which the
// kernel takes back the moment a process needs it. Measured on the Dell 2026-12-14 10:0xZ, the first round of this
// door: memory.current 3,893 of 4,096 MB — «2 MB of room», no pool, the cap at its critical 2 — of which anon 2,111,
// file 1,541 (inactive 962), slab reclaimable 161; no OOM kill. So `current` here is what is NOT reclaimable: charged
// less inactive_file and slab_reclaimable (/proc/meminfo's MemAvailable, for one cgroup); `charged` is the raw number.
// Not active_file: what the app reads again and again is its working set (conservative, the second reader). `swap` is
// memory.swap.current, said by its own label (a container without swap accounting says none) — boxOf reads it.
export function memOf(text) {
  const lines = String(text || "").trim().split("\n");
  const cur = Number(lines[0]) / 1048576, max = Number(lines[1]) / 1048576;
  // no limit of its own is not measured: version 2 says «max» (no number), version 1 the counter's top (2^63 less a
  // page, 2^43 MB) — never 8 billion MB of room
  if (!(cur >= 0 && max > 0) || max >= NO_LIMIT_MB) return null;
  const stat = {};
  for (const l of lines.slice(2)) { const [k, v] = l.trim().split(/\s+/); if (k && /^\d+$/.test(v || "")) stat[k] = Number(v) / 1048576; }
  const back = Math.min(cur, (stat.inactive_file || 0) + (stat.slab_reclaimable || 0));
  return { current: Math.round(cur - back), max: Math.round(max), charged: Math.round(cur), reclaimable: Math.round(back),
           swap: Math.round(stat.swap_current || 0) };
}
const NO_LIMIT_MB = 2 ** 33;                       // 8 PiB: over any machine's memory, under version 1's «no limit»
// The read itself, on either version of the engine's cgroups. It asked for version 2's files alone, and on the HP
// (`docker info`: «Cgroup Version: 1») there is no memory.current under /sys/fs/cgroup: the read gave nothing, «not
// measured: no pool» (targetOf) kept the pool at 0, and no line said so — every new conversation there a cold one (82 s
// to its id, 2026-12-23, DGO-3982). Version 1 keeps the same numbers under memory/, by other names and in the same
// order: what is charged, the limit, memory.stat (its inactive_file; no slab line — none taken off), and the swap in
// the stat's own `swap` (measured there: 1,348 of 5,120 MB charged, inactive_file 62, swap 705).
// `v1: false` is the read as it was, version 2's files alone: the sessions' own windows keep it (windowRound).
export const memRead = (root = "/sys/fs/cgroup", { v1 = true } = {}) => {
  const v2 = "cat memory.current memory.max memory.stat " +
             "&& echo \"swap_current $(cat memory.swap.current 2>/dev/null || echo 0)\"";
  return v1 ? `cd '${root}' && if [ -r memory.current ]; then ${v2}; ` +
              "else cd memory && cat memory.usage_in_bytes memory.limit_in_bytes memory.stat " +
              "&& echo \"swap_current $(sed -n 's/^swap //p' memory.stat)\"; fi"
            : `cd '${root}' && ${v2}`;
};
function desktopMemory(v1 = true) {
  return new Promise((resolve) => {
    const p = spawn("docker", ["exec", DESKTOP, "sh", "-c", memRead(undefined, { v1 })], { stdio: ["ignore", "pipe", "ignore"] });
    let out = "";
    const kill = setTimeout(() => p.kill("SIGKILL"), 10000);
    p.stdout.on("data", (d) => { out += d; });
    p.on("error", () => { clearTimeout(kill); resolve(null); });
    p.on("close", () => { clearTimeout(kill); resolve(memOf(out)); });
  });
}
// the words without a leading direction mark: the app may keep the brief's U+200E in its transcript or drop it
const bare = (s) => flatWords(s).replace(/^[‎‏]+\s*/, "");
// a session the app made for the priming under way: made since it was asked, its first words the priming's
const primedBy = (r) => !!priming && (Number(r.createdAt) || 0) >= priming.at - 60000 && bare(firstWords(r)) === bare(priming.said);
// a brief session the pool does not know — its priming lost (the door restarted, the app slower than PRIME_SHOW_MS, a
// drive that ended «unknown»): made in the last day, its first words the brief. A round takes it into the pool.
const strayBrief = (r) => !!pool && !pool.knows(r.sessionId) && Date.now() - (Number(r.createdAt) || 0) < 86400000 &&
  !r.isArchived && (Number(r.completedTurns) || 0) <= 1 && isBrief(firstWords(r));
const soon = (ms) => setTimeout(() => { poolRound().catch(() => {}); }, ms).unref();
// one retry at a time while only the hand (or the line) kept a round from priming — never a pile of timers — backing off
// 5, 10, 20, 40, then 60 s (the reader: a line held at the cap all night is no reason for a round every 5 s)
let againTimer = null, againTries = 0;
const POOL_AGAIN_MS = Math.max(200, Number(process.env.BINA_CLAUDE_POOL_AGAIN_MS ?? 5000) || 5000);
export const againDelay = (tries, base = POOL_AGAIN_MS) => Math.min(60000, base * 2 ** Math.min(tries, 10));
function poolAgain() {
  if (againTimer) return;
  againTimer = setTimeout(() => { againTimer = null; poolRound().catch(() => {}); }, againDelay(againTries++));
  againTimer.unref();
}
// How many the pool keeps primed, from the app's container's memory (DGO-3349). Room short, or the box critical: none.
// SWAP alone — its room still over the tight line and one session's worth — keeps ONE, never more: measured on the Dell
// 2026-12-15 02:03Z, 2,175 MB of room and 1,787 MB in swap held by the idle sessions the app's AppArmor will not let the
// reap end (issues/the-live-session-cap-cannot-end-…); «a quarter of its limit in swap: nothing» kept the pool at 0 all
// night, and every one of his new conversations was a cold one (106.8 s to first words, the stage 3 rerun).
const POOL_PER_MB = 350;
export function poolTarget(mem, { most = POOL_MOST, floor = MIN_MB, tightMb = BOX_TIGHT_MB } = {}) {
  const box = boxOf(mem, tightMb);
  const full = targetOf(mem, { most, floor, per: POOL_PER_MB });
  if (!box.tight) return full;
  if (box.critical || !(box.room >= tightMb + POOL_PER_MB)) return 0;
  return Math.min(1, full);
}
// …and never past the MACHINE's own room, where that is the smaller: the container's limit says nothing of it (the HP,
// 2026-12-23: 3,834 MB of room under the container's 5,120, and 1,398 MB available in a machine of 7,946). The same
// sum as targetOf's, on /proc/meminfo's MemAvailable — a priming never takes the machine under the floor at which a
// worker's turn yields to the owner's (MIN_MB). Not read: the container's count stands, as before.
// Its SWAP is no reason for none: a machine short by the reaper's own measure (`tight`, by its swap or by what is
// available — the HP always is, its swap 6,0xx of 6,144 MB) that has the room in MemAvailable keeps its ONE, never
// more — as a container tight by its swap alone does (poolTarget: «nothing» there kept the Dell's pool at 0 all
// night, every new conversation a cold one).
export function machineTarget(vm, { most = POOL_MOST, floor = MIN_MB, per = POOL_PER_MB } = {}) {
  if (!vm || !Number.isFinite(vm.avail)) return most;
  const fits = Math.max(0, Math.floor((vm.avail - floor) / per));
  return Math.min(most, vm.tight ? Math.min(1, fits) : fits);
}
// A pool that primes none says why — never at 0 with no line, as the HP's stood (DGO-3982): once for as long as that
// reason stands, with the numbers of its first round; said again after another reason, or a priming, came between.
// That a new conversation is a cold one is said only while none is primed (a pool of two may hold one).
let poolOff = null;
function poolSays(kind, words) {
  if (kind && kind !== poolOff) console.error(`[bina-claude] pool: no priming — ${words}` +
                                              (pool.primed().length ? "" : "; a new conversation is a cold one meanwhile"));
  poolOff = kind;
}
// One round: retire what left (pool.mjs), find the session a priming asked for, then ask for one more when wanted —
// only while the hand is free and nothing waits in the line, so no message ever waits behind a priming it found there.
// The drive returns once Return is pressed (`nowait`: ~6 s of the hand, not the app's ~40 s); the app shows the session
// a moment later, and a round finds it by its words. A WORKER's turn running elsewhere is no reason to wait — it does not
// touch the hand, and on an office whose agents work in the app one always runs. The OWNER's busy turn is (DGO-3303,
// steerableOwnerTurn): he may steer it, and a steer must find the hand free — so right after HIS take, the refill waits
// for his turn's end (his next new conversation meanwhile may be a cold one: the conductor's trade, 2026-12-15). One the
// app does not show in PRIME_SHOW_MS, or one refused, backs off PRIME_BACK_MS.
// A busy turn the owner or his screen asked for (turns.owned: lane owner|group) — never one waiting on him (a steer is
// refused there anyway, and a question open all night would hold the pool all night: the reader) nor a hung one —
// running, just delivered and not shown yet (20 s), or being typed: its session id, else null. Only within STEER_HOLD_MS
// of this door's delivery into it: a steer comes early in a turn, and his group's hour-long agent turns would otherwise
// hold the pool for hours (the reader, round 2).
const STEER_HOLD_MS = Math.max(60000, Number(process.env.BINA_CLAUDE_STEER_HOLD_MS ?? 600000) || 600000);
function steerableOwnerTurn() {
  const now = Date.now();
  for (const [id, s] of live()) {
    const d = delivered.get(id);
    if (d && MID_TURN.has(s.status)) d.shown = true;   // the app shows its turn: the 20 s grace below is over (as turnsNow)
    if (s.status === "busy" && !deadFile(s) && !hung.has(id) && turns.owned(id) && d && now - d.at < STEER_HOLD_MS) return id;
  }
  for (const [id, d] of delivered) if (!d.shown && now - d.at < 20000 && turns.owned(id)) return id;
  for (const d of inFlight) {
    if (d.phase !== "running") continue;
    if (d.verb === "send" && d.target && turns.owned(d.target)) return d.target;
    if (d.verb === "new" && d.owner) return "his new conversation";
  }
  return null;
}
let ownerHeld = null;                             // the turn that holds the pool now (said once — the reader)
function heldByOwner() {
  const id = steerableOwnerTurn();
  // keyed by its turn (the delivery's time), not its session: his next turn in that session is said again (round 2)
  const key = id ? `${id}:${(delivered.get(id) || {}).at || ""}` : null;
  if (key && key !== ownerHeld) console.error(`[bina-claude] pool: no priming while the owner's turn in ${id} runs — he may steer it`);
  ownerHeld = key;
  return !!id;
}
async function poolRound() {
  if (!pool || rounding) return;
  rounding = true;
  try {
    const recs = records();
    const gone = pool.retire(recs, live(), deadFile);
    if (gone.length) console.error(`[bina-claude] pool: ${gone.join(", ")} left the pool (archived, its record or process gone, or its brief never answered) — spent, shown to nobody`);
    // one primed on another model than the office's is never taken by a start that names none (DGO-3700): spent, so
    // the pool primes one on the office's (read at most once a minute: officeModel). The office's model the same as the
    // POOL's last round saw (poolHome — never another reader's read, which a «/model» change reaches first: the
    // reader), its priming asked for it: the app recorded another — primed again only after PRIME_BACK_MS, never a
    // cold session a round (the reader)
    // …and on another effort the same way (DGO-3976). One after another so, where the app never takes it (no tree of it
    // here): twice as long each time, up to 64 × — never a session opened every 10 min for nobody (the second reader)
    const home = await officeModel(), want = officeSet({}), key = `${home ? home.id : ""} ${want.effort || ""}`, app = poolHome === key;
    poolHome = key;
    if (!app) primeOff = 0;
    for (const id of pool.primed()) {
      const r = recs.get(id);
      if (!r || !r.model) continue;
      if ((!home || r.model === home.id) && (!want.effort || !r.effort || r.effort === want.effort)) { primeOff = 0; continue; }
      pool.spend(id);
      const back = PRIME_BACK_MS * 2 ** Math.min(primeOff, 6);
      if (app) { primeBack = Date.now() + back; primeOff++; }
      const off = home && r.model !== home.id;      // else it is the effort
      console.error(`[bina-claude] pool: ${id} was primed on ${off ? r.model : r.effort}, not on the office's ${off ? home.id : want.effort} — spent, shown to nobody` +
                    (app ? `; the app recorded it so: next priming in ${back / 60000} min` : ""));
    }
    for (const r of recs.values()) {
      if (primedBy(r) || !strayBrief(r)) continue;
      pool.add(r.sessionId);
      console.error(`[bina-claude] pool: ${r.sessionId}, a brief session no priming here was waiting for, joined the pool`);
    }
    if (priming) {
      const hit = [...recs.values()].find(primedBy);
      if (hit) {
        pool.add(hit.sessionId);
        console.error(`[bina-claude] pool: primed ${hit.sessionId} in ${Math.round((Date.now() - priming.at) / 1000)} s`);
        priming = null;
        leavePrime(null);                         // its words became the session: none rest in the box
      } else if (Date.now() - priming.at > PRIME_SHOW_MS) {
        console.error(`[bina-claude] pool: the app showed no session for the priming in ${PRIME_SHOW_MS / 1000} s — next try in ${PRIME_BACK_MS / 60000} min`);
        priming = null; primeBack = Date.now() + PRIME_BACK_MS;
      } else soon(10000);
      return;
    }
    // the cheap looks first (the reader): nothing wanted even at its most, or backing off — the container's memory is
    // not asked for (a docker exec), nor a priming
    if (!pool.wanted(POOL_MOST) || Date.now() < primeBack) return;
    // nor while the hand is busy, a message waits in the line, or a start may have changed the New page's model and it
    // is not put back yet (a priming then would start on THAT model — DGO-3491, the fourth reader): the lowest priority.
    // Asked again soon, not at the next minute's round (on an office whose lanes work all night the hand is busy at most
    // minutes' ticks, and the pool stayed at 0 — the conductor, 2026-12-15 02:30Z), backing off 5 → 60 s
    // …nor while a turn the OWNER or his screen started is busy (DGO-3303, the conductor): he may steer it, and a steer
    // must find the hand free. Measured 2026-12-15 06:25Z: a priming started 06:25:17, right after his request, held the
    // hand on the New page until ~06:26:00; his steer (06:25:26) waited behind it, was pressed at 06:26:21 after the
    // turn's last step, and the app ran it as a new turn at 06:26:33. A priming never waits for the hand (it starts only
    // on a free one), and a steer waiting for it gets it first when it frees (handFreed) — so this is the whole rule
    if (driving || turns.length() || startsOpen || restoring || heldByOwner()) { poolAgain(); return; }
    againTries = 0;                               // the hand was free: the next busy spell's wait starts short again
    poolMem = await desktopMemory();
    // asked again after that look (a docker exec, up to 10 s): his message may have come meanwhile (the reader)
    if (driving || heldByOwner()) { poolAgain(); return; }
    // a priming is a start too: never on a sign-in the app already refused one on (DGO-3526) — said once, as each reason
    if ((staleNow() || {}).blocked) { poolSays("stale", "the app refused a conversation on a sign-in claude.ai calls too old (session_stale_relogin)"); return; }
    const box = poolTarget(poolMem), vm = memoryNow(), target = Math.min(box, machineTarget(vm));
    if (target) poolSays(null);                   // one is asked for below: no reason stands, the next is said anew
    else if (!poolMem) poolSays("unread", `the memory of the app's container (${DESKTOP}) was not read, or it has no limit of its own`);
    else if (!box) poolSays("box", `the app's container has ${poolMem.max - poolMem.current} MB of room` + (poolMem.swap ? ` and ${poolMem.swap} MB in swap` : ""));
    else poolSays("machine", `the machine has ${vm.avail} MB available, under its floor's ${MIN_MB} and one session's ${POOL_PER_MB}`);
    if (!pool.wanted(target)) return;
    // a mark after the brief: this priming's session is told apart from any other the app shows — the SAME words again
    // while an earlier priming's may rest in the New page's box (primeLeft)
    const words = primeLeft || `${BRIEF} (${crypto.randomUUID().slice(0, 8)})`;
    priming = { said: flatWords(words), at: Date.now() };
    leavePrime(words);                            // before the drive: a restart mid-typing keeps them too (the reader)
    try {
      // primed on the office's model and effort, as every start that names none (DGO-3700, DGO-3976)
      const j = await drive(["new"], wrap(words, { nowait: true, ...(Object.keys(want).length ? { set: want } : {}) }));
      leavePrime(null);                                       // Return was pressed: the box holds none of it
      if (j.id) { pool.add(j.id); priming = null; }           // a driver that waited for it
      else soon(20000);
    } catch (e) {
      // ended before Return: its words may rest in the New page's box, and the next priming types them again — the
      // drive finds its own text there, never a stranger's beside a new mark (DGO-3982, the drive's session: from
      // 02:45Z the pool's 136 characters rested there, each next priming the same words with another mark). Not only
      // when the answer says left: 06:09:45Z ended «not-sent» with no `left`, and the drive's own record kept that
      // text as resting there until the next priming replaced it at 06:20:55Z. The same words are never wrong where
      // nothing rests. Return pressed («not-confirmed»): the box is empty
      leavePrime(e.code === "not-confirmed" ? null : words);
      // refused before Return: nothing was made. Any other end: the app may still show it — the next rounds look
      if (UNSENT.has(e.code)) { priming = null; primeBack = Date.now() + PRIME_BACK_MS; }
      // the drive's own words with its code: «left-in-composer» alone took a round to read back (10:25Z, DGO-3349)
      console.error(`[bina-claude] pool: not primed (${e.code || "error"}: ${String(e.message || "").slice(0, 300)})` +
                    (priming ? " — looking for it a while" : ` — next try in ${PRIME_BACK_MS / 60000} min`));
    }
  } catch (e) { console.error(`[bina-claude] pool: ${e.message}`); }
  finally { rounding = false; }
}

// A new conversation refused says so in the door's log — its code and the drive's own words, in ONE line (the conductor,
// 2026-12-15): the stage 3 video's cold «היי אופוס» at 02:03:46Z was refused, its text taken back, and its reason went
// only into the HTTP answer — nowhere it could be read after (no toast on his screen, nothing in this log).
// Never a line for what the line will try again — this door's own hand («locked») among them: it says those itself, its
// first try and every tenth (the reader: a busy night wrote «refused (cold; locked)» every few seconds). A DIRECT start is
// retried by nobody: every refusal of it is said, «locked» too (the second reader). The words are the drive's: it leaves
// a message's own text out of its refusals (drive `gave`).
export function refusalLine(how, e, fromLine = false) {
  if (e && fromLine && lineRetries(e)) return null;   // the line tries it again (its own hand's «locked» too) and says it
  return `[bina-claude] a new conversation refused (${how}; ${e && e.code ? e.code : "error"}): ` +
         String((e && e.message) || e || "").replace(/\s+/g, " ").slice(0, 400);
}
function saidRefused(how, e, fromLine = false) {
  const line = refusalLine(how, e, fromLine);
  if (line) console.error(line);
}
// A message sent STRAIGHT IN says how it ended here too (DGO-3982), as a new conversation, a steer and the line's own
// do: its refusal went into the HTTP answer alone. 2026-12-23, two messages to an idle session: refused at 04:24Z after
// 76.6 s («the app shows another page than this session») and at 04:28Z after 26.6 s («the text is not in the
// composer») — and this log held no line of either: what failed, and after how long, stood only on the sender's screen.
// The code is said as it is, as the line's own end is (lineFailed): whether the text went in is the code's to say
// («usage-limit» did, «left-in-composer» did not — the reader). Not said: the hand busy at that moment («locked» in
// under a second: nothing was tried, the two «locked» before the drive say none either, and a sender that cannot follow
// a line asks again — a line each time would be a busy night's flood, as a start's was). The words are the drive's,
// which leaves a message's own text out of its refusals; a file's own name is cut out of them (a receipt's path ends
// with it), with what follows it.
export function directEndLine(id, e, ms) {
  const code = (e && e.code) || "error";
  if (code === "locked" && ms < 1000) return null;
  const words = String((e && e.message) || e || "").replace(/\s+/g, " ")
    .replace(/(\.claude\/uploads\/bina-door\/[A-Za-z0-9_-]{1,80}\/[0-9a-f]{8}-).*/, "$1…").slice(0, 400);
  return `[bina-claude] a direct message to ${id} ended «${code}» after ${(ms / 1000).toFixed(1)} s: ${words}`;
}

// The most a text typed into the app may be, in characters (94ba0a314). The drive presses Send only on a box whose words
// its accessibility read gives back as the message (the tree's press), and that read does not reach a long text. Measured
// 2026-12-15 04:3xZ in a probe session's own window (ci-artifacts/dgo-3360/bigbrief/): 8,262 characters read back whole in
// 0.9 s; 9,236 and 10,241 in 4.2–4.4 s; 12,311 and more never (a part, or nothing, for 30 s) — while the box held all of
// it, up to 81,971 (its copy gave it back whole). A 73 KB brief took the warm pool's session and was refused at Send
// («nothing was sent»), the session left renamed and empty; a long message to a going session was typed into its
// composer and refused there. So a text over this — a new conversation's, or a message's (the conductor) — is refused
// before any session is taken or anything is typed; the lanes' briefs are ≤ 4,014 characters.
// …and LINES: the read's reach is in lines more than characters (measured 05:2xZ, the same window): Hebrew lines of ~30
// characters read whole at 69 and 103 lines (2,060 / 3,084 characters), never at 136 (4,107 — every line there, each
// cut short); ASCII ones whole at 115 lines, never at 138; one line of 8,192 characters whole in 0.6 s. So at most
// TEXT_LINES_MOST (100) lines too; the lanes' briefs are ≤ 46.
const TEXT_MOST = ((n) => (n > 0 ? n : 8000))(Number(process.env.BINA_CLAUDE_TEXT_MOST));
const TEXT_LINES_MOST = ((n) => (n > 0 ? n : 100))(Number(process.env.BINA_CLAUDE_TEXT_LINES_MOST));
// (`words`: the text as the sender gave it, never an envelope read back — a text that itself began with the envelope's
// mark would lose its first line to typedOf and pass; the reader)
function tooLong(words) {
  const s = String(words), n = s.length, lines = s.split("\n").length;
  if (n <= TEXT_MOST && lines <= TEXT_LINES_MOST) return;
  throw new Fail(413, "too-large", `too long to type into the app (${n} characters, ${lines} line${lines === 1 ? "" : "s"}; ` +
                 `at most ${TEXT_MOST} characters and ${TEXT_LINES_MOST} lines) — nothing was taken or typed; send it as a ` +
                 "file the session reads");
}

// `cold`: never a warm-pool session — a start whose text already rests on the New page goes there again (leftOnNewPage)
async function startSession(text, owner = false, opts = {}) {
  // the words this start types, for as long as it runs (startsTyped): the session the app makes of them is its own
  const typing = flatWords(typedOf(text));
  startsTyped.set(typing, (startsTyped.get(typing) || 0) + 1);
  try { return await startSessionNow(text, owner, opts); }
  finally { const n = (startsTyped.get(typing) || 1) - 1; if (n > 0) startsTyped.set(typing, n); else startsTyped.delete(typing); }
}
async function startSessionNow(text, owner = false, { fromLine = false, cold = false } = {}) {
  // a start whose message names no model or no effort opens on the office's (DGO-3700, DGO-3976) — one the line kept from
  // before this door knew them too (a promise made while the group was not read, a restart's line): as last read
  const said = setOf(text), full = officeSet(said);
  refuseModelOff(said);                          // …never on the app's own instead, a model nobody chose (the reader)
  // a sign-in the app already refused a conversation on (DGO-3526): no start, warm or cold — nothing is typed
  const stale = staleFail();
  if (stale) { saidRefused("a sign-in too old", stale, fromLine); throw stale; }
  if (full.model !== said.model || full.effort !== said.effort) text = withSet(text, full);
  // the warm pool first: a primed session whose process is up and idle, in the settings asked — only while the hand is
  // free: behind another drive its send is refused «locked», the cold start after it too, and the session was spent
  // one read of the records for the take and the send: a second could miss the record mid-write (the second reader)
  const recs = pool && !driving && !cold ? records() : null;
  let warm = recs ? pool.take(recs, live(), deadFile, setOf(text)) : null;
  // its transcript holds the brief and nothing else — somebody may have typed in it from the app's sidebar a moment
  // ago, before its record counted the turn: then it is theirs (taken, unnamed: shown as the app names it)
  if (warm && typedIn(recs.get(warm)).length !== 1) {
    console.error(`[bina-claude] pool: ${warm} holds more than its brief — given back; a new conversation instead`);
    warm = null;
  }
  if (warm) {
    const rec = recs.get(warm);
    warmText = text;
    try {
      await sendTo(rec, text, owner);
      pool.named(warm, wordsOf(text));
      soon(2000);
      return warm;
    } catch (e) {
      if (UNSENT.has(e.code)) {
        pool.add(warm);                            // nothing went in: it is the pool's again
        console.error(`[bina-claude] pool: ${warm} took nothing (${e.code}) — a new conversation instead`);
      } else if (e.code === "left-in-composer") {
        // nothing was pressed (the drive says `left` only for a text typed and never sent), but the text rests in that
        // session's box — which the app's own sidebar still shows: a cold start now could have it sent twice (the
        // reader). So never a new conversation: refused as before, the session it touched NAMED in the answer
        // (`touched`, 94ba0a314). One the drive found busy or waiting is somebody's now (a turn began in it): named by
        // the request and listed, as before. Any other is retired — spent: hidden from the door's list, never taken
        // again — never left renamed and empty there
        const theirs = ["busy", "waiting"].includes(e.drove);
        // (a retired one that runs a turn after all — the text sent from the app's screen — is shown again: pool.retire)
        if (theirs) pool.named(warm, wordsOf(text)); else pool.spend(warm, wordsOf(text));
        e.touched = warm;
        e.message += ` (the warm pool's ${warm} took it${theirs ? "; a turn began in it, so it is listed" : "; retired from the pool"})`;
        saidRefused(`warm ${warm}, its text left in its box`, e, fromLine);
        throw e;
      } else {
        // it may have gone in: never a second copy in a new conversation. Named by the request, and adopted by a
        // queued promise once its transcript shows the words (adoptLate)
        pool.named(warm, wordsOf(text));
        if (LATE.has(e.code)) lateWarm.set(warm, { said: flatWords(typedOf(text)), at: Date.now() });
        saidRefused(`warm ${warm}, it may have gone in`, e, fromLine);
        throw e;
      }
    } finally { warmText = null; }
  }
  // A COLD start in a mode the app asked its person to confirm for this workspace, a moment ago («Bypass all
  // permissions?» — the drive's `mode-unconfirmed`; DGO-3347's 3+1 trial): refused at once, in the drive's own line,
  // with nothing pressed — never another dialog raised and cancelled for every lane while the yes is not there. Asked
  // again after MODE_HOLD_MS, or as soon as a cold start in that mode went through (a warm one never meets it).
  const askedMode = setOf(text).mode || null;
  if (askedMode && modeHeld && modeHeld.mode === askedMode && Date.now() - modeHeld.at < MODE_HOLD_MS) {
    // «said … ago», never «said by the app»: the words are the drive's own — the app's dialog for its person, or (since
    // 2026-12-15) the drive's guard on a screen whose mode cannot be set, which no person's yes clears (the reader)
    const held = new Fail(409, "mode-unconfirmed", `${modeHeld.why} — said ${Math.round((Date.now() - modeHeld.at) / 60000)} min ago; not asked again before ${new Date(modeHeld.at + MODE_HOLD_MS).toISOString().slice(11, 16)}Z`);
    saidRefused(`cold, «${askedMode}» held`, held, fromLine);
    throw held;
  }
  const overlapped = startsOpen > 0;                  // another start runs: its model is what this one finds there
  startsOpen++;
  const mark = logMark(DESK);                         // where the app's log ends before this start (DGO-3572)
  let j;
  try { j = await drive(["new"], text, null, null, owner); leavePrime(null); }   // pressed: the New page's box is empty
  catch (err) {
    if (err && err.code === "not-confirmed") leavePrime(null);                    // …pressed too
    // A start the app could not make because Anthropic refused its account a token: the drive saw only that no
    // conversation showed its words (Examplex: «not-confirmed», said «not known whether sent» — the phone handed over for
    // minutes), while the app's own log says why, in the same seconds. Said as that, with Anthropic's code: no session
    // took the words, so they may go again once the account is fixed — never retried by the line (lineRetries).
    const r = err.code === "locked" ? null : startRefused(DESK, mark);
    // …the app's own latch on a sign-in too old (DGO-3526): said as that, and the watch's notice asked for at once
    const stale = r && r.code === "session_stale_relogin" ? (staleFail() || staleOf(r)) : null;
    const e = stale ? Object.assign(stale, { ...(err.was ? { was: err.was } : {}), ...(err.was_effort ? { was_effort: err.was_effort } : {}) })
      : !r ? err : Object.assign(new Fail(409, "account-refused", `nothing was sent: Anthropic refused the app's ` +
      `signed-in account a token (${r.code}), so the app could not start ${r.session} — ${refusalHint(r.code)}`),
      { refused: r.code, ...(err.was ? { was: err.was } : {}), ...(err.was_effort ? { was_effort: err.was_effort } : {}) });
    saidRefused("cold", e, fromLine);
    if (LATE.has(e.code) && full.effort) effortLate.push({ said: flatWords(typedOf(text)), asked: full.effort, why: e.effort_not_set || null, at: Date.now() });
    if (pageMoved(e, full)) putBack(e.was, overlapped);
    if (e.code === "mode-unconfirmed" && askedMode) {
      modeHeld = { mode: askedMode, at: Date.now(), why: String(e.message || "").replace(/^nothing was sent: /, "") };
      console.error(`[bina-claude] a cold start in «${askedMode}» refused (${modeHeld.why.slice(0, 200)}) — such starts refused at once for ${MODE_HOLD_MS / 60000} min`);
    }
    throw e;
  }
  finally { startsOpen--; }
  if (askedMode && modeHeld && modeHeld.mode === askedMode) modeHeld = null;   // it went through: the yes is there
  if (j.mismatch) {                                   // the stop first: it waits for the hand ahead of the put-back
    const refused = otherModel(j);
    if (j.id) refusedMade.add(j.id);
    saidRefused("cold, the app recorded another model", refused, fromLine);
    if (pageMoved(j, full)) putBack(j.was, overlapped);
    throw refused;
  }
  if (askedMode && j.mode_mismatch) {                // said, or — a wider mode than asked — refused and stopped (DGO-3863)
    const refused = modeOff(j);
    if (refused) {
      if (j.id) refusedMade.add(j.id);
      saidRefused("cold, the app recorded a wider mode", refused, fromLine);
      if (pageMoved(j, full)) putBack(j.was, overlapped);
      throw refused;
    }
  }
  if (j.effort_mismatch) effortOff(j);
  if (pageMoved(j, full)) putBack(j.was, overlapped);
  turns.own(j.id, owner);
  delivered.set(j.id, { at: Date.now(), seq: 0 });
  if (owner) yieldForOwner(j.id);
  return j.id;
}

// A new session the app recorded on another model than the one asked (DGO-3491: «היי הייקו» answered on Opus, a switch
// the owner forbade, msg 4613). The drive chose the model by name and read it back before Send, so this is the app
// changing it after: refused in one line — never handed on as the one asked — and its turn stopped (Esc, as the owner
// stops one) so the other model does not answer. The stop is not awaited by the refusal: it WAITS for the hand, served
// in turn (the drive that made the session let the hand go at Return, and the line or the pool has it by now — without
// the wait it was refused «locked» and never tried again, the reader). Never a second start: the line keeps it «may
// have been delivered» (lineFailed), and a retry of a promise gets this same answer.
const STOP_WAIT_MS = 180000;

// THE ACCOUNT'S PLAN for /v1/health (DGO-3091; the contract is עזריה's: {five_hour_pct, week_pct, sampled_ms, resets_ms},
// and beside them five_hour {pct, banner_seen, read_ms} — the conductor 17:3xZ). Read from what the app itself shows,
// never guessed: the drive notes every composer read (DESK/.bina-claude-usage.json: the «Usage: Weekly · all models:
// 36%, Resets Wed 6:00 AM» button, the 5-hour banner seen or not, and when), and a send it saw the limit refuse (`refused`
// with its reset: that window at 100 % until then). The app's own history (plan-usage-history.json: the week's `sd`,
// the 5-hour `fh` — never written on the Dell's account) is the fallback, the signed-in account's org only. A read older
// than an hour is not «now». A 5-hour figure that is absent is just that (null): «not limited» only on a fresh read that
// saw no banner, which `five_hour` says for its reader to judge.
const PLAN_FRESH_MS = 3600000;
const readJsonFile = (f) => { try { const v = JSON.parse(fs.readFileSync(f, "utf8")); return v && typeof v === "object" ? v : null; } catch { return null; } };
export function planFrom(usage, history, org, now = Date.now(), refused = null) {
  const num = (v) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null);
  const isFresh = (t) => !!t && now - t <= PLAN_FRESH_MS && t - now <= 300000;
  // the signed-in account's org only — none known, no history (the second reader: another account's week)
  const samples = org ? (history && Array.isArray(history.samples) ? history.samples : [])
    .filter((s) => s && num(s.t) && s.u && typeof s.u === "object" && s.org === org) : [];
  const last = samples.reduce((a, s) => (!a || s.t > a.t ? s : a), null);
  const readAt = usage ? num(usage.read_ms) : null;
  const fromRead = isFresh(readAt) && num(usage.week_pct) !== null;
  let week = fromRead ? num(usage.week_pct) : (last ? num(last.u.sd) : null);
  const sampled = fromRead ? readAt : (last ? last.t : null);
  // the 5-hour part by ITS read (the strip above the composer), fresh or not at all; the history's only when fresh
  const fh = usage && usage.five_hour && typeof usage.five_hour === "object" ? usage.five_hour : null;
  const fiveAt = fh ? num(fh.read_ms) : null;
  const fiveRead = !!fh && isFresh(fiveAt);
  let five = fiveRead ? num(fh.pct) : null;
  if (five === null && last && isFresh(last.t)) five = num(last.u.fh);
  let weekReset = fromRead && num(usage.resets_ms) > now ? usage.resets_ms : null;
  let fiveReset = fiveRead && num(fh.resets_ms) > now ? fh.resets_ms : null;
  // a refusal of the limit whose window has not reset: THAT window at 100 % until then — the all-models week by
  // «seven_day», the 5 hours by «five_hour»; a per-model week or no kind changes no figure (never a guess)
  if (refused && num(refused.resets_ms) > now) {
    const kind = String(refused.kind || "");
    if (kind === "seven_day") { week = 100; weekReset = refused.resets_ms; }
    else if (kind === "five_hour") { five = 100; fiveReset = refused.resets_ms; }
  }
  // `resets_ms` is the reset of the window that binds — the week's when it is full, else the 5 hours' when they are,
  // else the week's (the second reader, round 2: a 5-hour reset said as the week's); the 5 hours' own beside it
  const resets = week !== null && week >= 100 ? weekReset : five !== null && five >= 100 ? fiveReset : weekReset;
  return { week_pct: week, five_hour_pct: five, sampled_ms: sampled, resets_ms: resets,
           five_hour: { pct: five, banner_seen: fiveRead && !!fh.banner_seen, read_ms: fiveAt, resets_ms: fiveReset,
                        ...(fiveRead && fh.banner ? { banner: fh.banner } : {}) } };
}
// the signed-in account's org: the one folder the app keeps its sessions under for that account — or, for an account
// in more than one organization, the one of them the app's history sampled last (the HP's has two since 2026-12-11,
// and with none chosen the plan read no history at all: DGO-3630). Never an org of another account.
function orgNow(history) {
  try {
    const account = (readJsonFile(path.join(DESK, ".config/Claude/config.json")) || {}).lastKnownAccountUuid;
    const orgs = account ? fs.readdirSync(path.join(DESK, ".config/Claude/claude-code-sessions", account)) : [];
    if (orgs.length < 2) return orgs[0] || null;
    const last = (history && Array.isArray(history.samples) ? history.samples : [])
      .filter((s) => s && orgs.includes(s.org) && Number.isFinite(s.t)).reduce((a, s) => (!a || s.t > a.t ? s : a), null);
    return last ? last.org : null;
  } catch { return null; }
}
const historyNow = () => readJsonFile(path.join(DESK, ".config/Claude/plan-usage-history.json"));
function planNow() {
  try {
    const history = historyNow();
    return planFrom(readJsonFile(path.join(DESK, ".bina-claude-usage.json")), history, orgNow(history), Date.now(),
                    readJsonFile(path.join(DESK, ".bina-claude-refused.json")));
  } catch { return null; }
}

// WHAT A SESSION COST (DGO-3630, usage-cost.mjs): its tokens at the API's list prices, and its share of the plan. The
// transcripts written in the last WINDOW_MS are read in the background, COST_MB a tick — the HP had 579 MB of them in
// a day and 2 GB in a week (2026-12-17), a scan the door must never stall on: its 72 h took 17 s of reading, and a
// 16 MB tick held the loop up to 604 ms, so 4 MB a second; a session's own are read when it is asked for, at most
// COST_ASK_MB at once (its figure is not known until they are: null, never a part) — 8, ~0.3 s of a loop every turn
// of the office waits on (64 held it ~2.4 s a GET: the second reader); the rest is the background pump's.
const PLAN_DECLARED = { name: process.env.BINA_CLAUDE_PLAN || "", month_usd: Number(process.env.BINA_CLAUDE_PLAN_USD || 0) };
const COST_EVERY_MS = Number(process.env.BINA_CLAUDE_COST_EVERY_MS || 1000);
const COST_MB = Number(process.env.BINA_CLAUDE_COST_MB || 4), COST_ASK_MB = Number(process.env.BINA_CLAUDE_COST_ASK_MB || 8);
const tally = createTally();
let costCaught = false, costLast = 0;
let transcriptsAt = 0, transcriptsWere = [];
const transcriptsAll = (behind = false) => {           // reading on a backlog, the list of 10 s ago does: N files on the HP
  if (behind && Date.now() - transcriptsAt < 10000) return transcriptsWere;
  const root = path.join(DESK, ".claude/projects");
  try {
    transcriptsWere = [...fs.globSync(path.join(root, "*", "*.jsonl")), ...fs.globSync(path.join(root, "*", "*", "subagents", "*.jsonl"))];
    transcriptsAt = Date.now();
    return transcriptsWere;
  } catch { return []; }
};
const costPace = pacer(COST_MB << 20);                  // by the time a tick takes (pace.mjs)
// caught up, the transcripts are listed again every 30 s; behind, every tick reads on (main() starts it)
function costTick() {
  if (costCaught && Date.now() - costLast < 30000) return;
  costPace((bytes) => {
    costLast = Date.now();
    try { costCaught = tally.pump(transcriptsAll(!costCaught), Date.now() - WINDOW_MS, bytes); } catch { costCaught = false; }
  });
}

// ── whose uncommitted work nobody carries (DGO-3671) ───────────────────────────────────────────────────────────────
// The index of the transcripts' writes (writes.mjs), read on WRITES_MB a tick and kept on disk; `/v1/orphans` asks the
// checkout's `git status` and names each changed file whose last writer this door no longer holds. Measured on the HP
// 2026-12-18: a week of transcripts (726, 1.9 GB) is read in 33 s at full speed — here 4 MB a second (the cost
// tally's own budget: a larger tick holds the event loop), about 8 minutes once, then what is new; the index on disk
// is ~0.4 MB.
const WRITES_EVERY_MS = Number(process.env.BINA_CLAUDE_WRITES_EVERY_MS ?? 1000);
const WRITES_MB = Number(process.env.BINA_CLAUDE_WRITES_MB) || 4;
const WRITES_DAYS = Number(process.env.BINA_CLAUDE_WRITES_DAYS) || DEFAULT_WRITE_DAYS;
const writesPace = pacer(WRITES_MB << 20);
const writes = createWrites({ file: path.join(STATE, "writes.json"), list: () => transcriptsAll(!writesCaught), days: WRITES_DAYS,
                              log: (m) => console.error(m) });
let writesCaught = false, writesLast = 0;
function writesTick() {                              // caught up, listed again every 30 s, as the cost's tally is
  if (writesCaught && Date.now() - writesLast < 30000) return;
  writesPace((bytes) => {
    writesLast = Date.now();
    try { writesCaught = writes.pump(bytes); } catch (e) { writesCaught = false; console.error(`[bina-claude] the index of writes: ${e.message}`); }
  });
}
// the checkout as the sessions name it: where this office keeps it, and the in-container path a session may use
const ROOTS = [...new Set([OFFICE, "/workspace/office"])];
const everyCache = new Map();
async function orphansNow() {
  let z;
  try {
    z = await new Promise((ok, no) => {
      // --no-optional-locks: a status never takes .git/index.lock, so a session's commit in the checkout never meets it
      const g = spawn("git", ["-C", OFFICE, "--no-optional-locks", "status", "--porcelain=v1", "-z", "-uall"],
                      { stdio: ["ignore", "pipe", "pipe"] });
      const out = [], err = [];
      const t = setTimeout(() => { g.kill("SIGKILL"); no(new Error("git status took over 30 s")); }, 30000);
      g.stdout.on("data", (d) => out.push(d));
      g.stderr.on("data", (d) => err.push(d));
      g.on("error", (e) => { clearTimeout(t); no(e); });
      g.on("close", (code) => { clearTimeout(t); code === 0 ? ok(Buffer.concat(out).toString("utf8")) : no(new Error(Buffer.concat(err).toString("utf8").trim() || `git exited ${code}`)); });
    });
  } catch (e) { throw new Fail(503, "no-checkout", `the checkout ${OFFICE} could not be read: ${e.message}`); }
  // this door holds a session of the signed-in account, archived ones too; any account's record still names it
  const held = new Set([...records().values()].map((r) => r.cliSessionId).filter(Boolean));
  const all = everyRecord(DESK, everyCache);
  return { checkout: OFFICE, days: WRITES_DAYS, caught: writes.caught(), transcripts: writes.read(),
           ...orphansOf({ changed: changedOf(z), roots: ROOTS, index: writes, held: (c) => held.has(c), who: (c) => all.get(c) || null }) };
}
// the plan's price and what an API dollar costs out of it, read again at most once a minute
let shareMemo = { at: 0, v: null };
function planShare() {
  if (Date.now() - shareMemo.at < 60000) return shareMemo.v;
  let v = null;
  try {
    const history = historyNow(), org = orgNow(history);
    const samples = org && history && Array.isArray(history.samples) ? history.samples
      .filter((s) => s && s.org === org && s.u && typeof s.u.sd === "number" && Number.isFinite(s.t))
      .map((s) => ({ t: s.t, sd: s.u.sd, fh: s.u.fh })).sort((a, b) => a.t - b.t) : [];
    const price = planPrice(PLAN_DECLARED, samples);
    if (price) {
      const rate = costCaught ? rateFrom(samples, tally.spent, price.month_usd) : null;
      v = { ...price, source: PLANS_SOURCE, per_api_usd: rate ? Number(rate.per_api_usd.toPrecision(6)) : null,
            ...(rate ? { quota_week_usd: Math.round(rate.quota_week_usd), climbed_pct: rate.climbed_pct,
                         from: iso(rate.from_ms), to: iso(rate.to_ms) } : { reading: !costCaught }) };
    }
  } catch { v = null; }
  shareMemo = { at: Date.now(), v };
  return v;
}
// {usd, …} for a started session: 0 before its transcript has a line; null while its transcripts are being read
function costOf(rec) {
  const file = transcriptOf(rec);
  const s = file ? tally.session([file, ...fs.globSync(path.join(file.replace(/\.jsonl$/, ""), "subagents", "*.jsonl"))], COST_ASK_MB << 20)
    : { usd: 0, unpriced: [] };
  if (!s) return null;
  return { usd: Number(s.usd.toFixed(6)), currency: "USD", basis: "api-list-price", source: PRICES_SOURCE,
           ...(s.unpriced.length ? { unpriced: s.unpriced } : {}), plan: planShare() };
}
// The New page put back as the drive found it (DGO-3491, the conductor 15:57Z: «the drive leaves the app as it found
// it»): a start on another model answers `was`, the model the New page showed before — the app carries the one chosen
// to its NEXT new session (the owner's own, the warm pool's priming). Asked as a call of its own (`drive restore`),
// waiting for the hand in turn, never awaited by the start's answer — never inside the start after its Return, where a
// failed link read as «not sent» and a second session was started (the third reader). Its outcome is only said.
// HOME: the model the New page showed before the office changed it — named by a LONE start's `was` only: a start that
// ran beside another finds that other's model there, never the home one (the fourth reader: A's haiku, then B's `was`
// «Haiku» put back after A's «Opus», and the page stayed on Haiku). Forgotten once put back with no start open.
// The office's model, when there is one, is HOME whatever the page showed (DGO-3700): the app's own default never is.
let homeModel = null, startsOpen = 0, restoring = 0;
// A put-back that failed (the owner typing on the New page, the hand busy past its wait) is tried again, twice, a minute
// apart; HOME is forgotten only once it is put back with no start open — and while one is owed the warm pool primes
// nothing (the fifth reader: a failed one was never tried again, and the pool primed on the asked model).
const PUT_BACK_TRIES = 3, PUT_BACK_AGAIN_MS = Number(process.env.BINA_CLAUDE_PUT_BACK_AGAIN_MS || 60000);
// Its effort with it (DGO-3976): the app carries the level chosen for a new session to the next one too, so after a «max»
// the page goes back to the office's. A start that only moved the page ONTO the office's own level owes nothing.
const pageMoved = (j, set) => !!(j && (j.was || (j.was_effort && set.effort !== officeSet({}).effort)));
function putBack(was, overlapped, tries = 1) {
  if (!overlapped && homeModel === null) homeModel = was || null;
  const office = officeNow();
  const name = (office && office.name) || homeModel || (overlapped ? null : was) || "";
  const m = name ? catalog().find((x) => x.name === name) : null, effort = m ? effortOn(officeRead.effort, m.id) : officeSet({}).effort;
  if (!name && !effort) return;
  restoring++;
  const done = () => { if (!startsOpen && restoring === 1) homeModel = null; };
  drive(["restore", name, ...(effort ? [effort] : [])], "", { ms: STOP_WAIT_MS }).then(
    (r) => {
      console.error(`[bina-claude] the New page put back on ${name || effort} (${(r.restored && r.restored.reads) || "read back"})`);
      done();
    },
    (e) => {
      const why = `${e.code || "error"}: ${String(e.message || "").slice(0, 200)}`;
      if (tries < PUT_BACK_TRIES) {
        console.error(`[bina-claude] the New page was not put back on ${name} (${why}) — again in ${PUT_BACK_AGAIN_MS / 1000} s`);
        restoring++;                                  // owed meanwhile: the pool waits for it
        setTimeout(() => { restoring--; putBack(name, false, tries + 1); }, PUT_BACK_AGAIN_MS);
      } else {
        // given up — HOME kept: the next lone start's `was` would be the model left here, never the home one (the sixth
        // reader); its put-back tries HOME again. The pool primes again (nothing owed now)
        console.error(`[bina-claude] the New page was not put back on ${name} (${why}) — given up after ${tries} tries; it is put back after the next start`);
      }
    })
    .finally(() => { restoring--; });
}
// A new session the app recorded on another effort than the one asked (DGO-3976): said — here and on the session
// (`effort_mismatch` in its summary) — and asked once more on its own page, where it holds from its next turn: then there
// is none, else it carries `tried` and the group is told (azaria-group relay/route.py). Never a reason to refuse the message.
const effortOffOf = new Map();
function effortOff(j) {
  const { asked, got, why } = j.effort_mismatch, said = `${j.id}: the app opened it on ${got || "no effort"}, not on ${asked}${why ? ` (${why})` : ""}`;
  effortOffOf.set(j.id, { asked, got: got || null });
  if (effortOffOf.size > 400) effortOffOf.delete(effortOffOf.keys().next().value);
  drive(["model", j.id], JSON.stringify({ effort: asked }), { ms: STOP_WAIT_MS }).then(
    () => { effortOffOf.delete(j.id); console.error(`[bina-claude] ${said} — set on its own page: ${asked} from its next turn`); },
    (e) => {
      if (effortOffOf.has(j.id)) effortOffOf.set(j.id, { asked, got: got || null, tried: true });
      console.error(`[bina-claude] ${said} — and it could not be set on its own page (${e.code || "error"}: ${String(e.message || "").slice(0, 200)})`);
    });
}
function otherModel(j) {
  const { asked, got } = j.mismatch, said = `${j.id}: the app opened it on ${got}, not on ${asked}`;
  pressStop("refused", [j.id], { ms: STOP_WAIT_MS }).then(
    (c) => console.error(`[bina-claude] ${said} — ${c.cancelled ? "its turn was stopped" : `nothing to stop (${c.note || "no turn"})`}`),
    (e) => console.error(`[bina-claude] ${said} — its turn could not be stopped (${e.code || e.message})`));
  return new Fail(409, "model-mismatch", `the app opened the new conversation on ${got}, not on ${asked}: refused — ` +
                  `it is not ${asked}; a stop of its turn is asked (${j.id})`);
}

// A new session the app opened in ANOTHER PERMISSION MODE than its start asked (DGO-3863). On a screen whose mode
// cannot be set (desktop/drive MODE_SETTABLE), a start asking bypassPermissions goes on with no key pressed, in the New
// page's own mode, and the drive reads back the mode the app recorded: `mode_mismatch: {asked, got}`. Nothing here read
// it, so the session was handed on as asked: on Examplex (2026-12-20) 0 of its 241 sessions were ever bypassPermissions,
// and the «default» ones stopped at a Bash approval nobody answered, with no word anywhere but this log's wait lines.
// A mode NARROWER than asked is SAID — one line here, `mode_mismatch` in /v1/health and on the session (its caller says
// it where it is heard) — never refused: the work goes on, only a step the app asks a person for waits, and a refusal
// would stop every start of that office until a person says yes on its screen. A mode WIDER than asked, or one not
// known, is refused and its turn stopped, as another model is (otherModel): the session may do what it was not given.
// …except under the widest mode asked: nothing is wider than bypassPermissions, so a record that does not say its mode
// is said as not known, never refused — else every lane start would be stopped the day the app leaves the field out
// (the second reader)
const MODE_RANK = { plan: 0, default: 1, acceptEdits: 2, auto: 3, bypassPermissions: 4 };
const MODE_WIDEST = Math.max(...Object.values(MODE_RANK));
const rankOf = (m) => (typeof m === "string" && Object.hasOwn(MODE_RANK, m) ? MODE_RANK[m] : null);
export const widerMode = (asked, got) => rankOf(asked) !== MODE_WIDEST &&
  (rankOf(got) === null || rankOf(asked) === null || rankOf(got) > rankOf(asked));
function modeOff(j) {
  const asked = String(j.mode_mismatch.asked || ""), got = j.mode_mismatch.got == null ? null : String(j.mode_mismatch.got);
  const said = `${j.id}: the app opened it in «${got ?? "?"}», not in the asked «${asked}»`;
  if (widerMode(asked, got)) {
    pressStop("refused", [j.id], { ms: STOP_WAIT_MS }).then(
      (c) => console.error(`[bina-claude] ${said} — ${c.cancelled ? "its turn was stopped" : `nothing to stop (${c.note || "no turn"})`}`),
      (e) => console.error(`[bina-claude] ${said} — its turn could not be stopped (${e.code || e.message})`));
    return new Fail(409, "mode-mismatch", `the app opened the new conversation in «${got ?? "an unknown mode"}», not in ` +
                    `the asked «${asked}»: refused — it may do what it was not given; a stop of its turn is asked (${j.id})`);
  }
  modeOffCount++;
  modeOffLast = { id: j.id, asked, got, at: Date.now() };
  modeOffOf.set(j.id, { asked, got });
  if (modeOffOf.size > 400) modeOffOf.delete(modeOffOf.keys().next().value);
  console.error(`[bina-claude] ${said} — the app's own mode for its folder (this screen's mode cannot be set; only a ` +
                `person's yes on its screen makes it «${asked}»): a step the app asks a person for waits there ` +
                `(${modeOffCount} such start(s) since this door started)`);
  return null;
}

async function sendTo(rec, text, owner = false, wait = null, onKeys = null) {
  // a session whose process is gone is started again by the app at its next message: never on a sign-in the app
  // already refused a conversation on (DGO-3526). One whose process is up takes it as it always did. (Its end is said by
  // its caller's line: directEndLine, lineFailed)
  const stale = staleFail();
  if (stale) { const st = live().get(rec.sessionId); if (!st || deadFile(st)) throw stale; }
  const seq = refresh(rec).seq;   // what was there before this message
  const id = rec.sessionId, was = turns.owned(id);
  turns.own(id, owner);
  try { await drive(["send", id], text, wait, onKeys); }
  catch (e) { if (UNSENT.has(e.code) && was !== owner) turns.own(id, was); throw e; }
  delivered.set(id, { at: Date.now(), seq });
  noteSent(id);
  if (owner) yieldForOwner(id);
}

// ── a session's own window (DGO-3303) ──────────────────────────────────────────────────────────────────────────────
// A session the office sends to often gets a window of its own (desktop/drive `popout`): its messages then need no link
// and no page — the hand's part is activate, paste, «Send» by name (measured on the Dell 2026-12-14: 2.0 s through its
// window against 7–51 s through the main window under load). Opening one holds the hand ~8 s, closing ~2 s: both only
// while the hand is free and nothing waits in the line. HOT: WINDOW_HOT messages or more in WINDOW_HOT_MS. CAP:
// min(BINA_CLAUDE_WINDOWS, (room − floor) / WINDOW_MB) — a window costs ~30–40 MB (measured: three closed freed
// 80–120 MB of the container's anon) — and none while the container is short (boxOf). IDLE: a window whose session had
// no message for WINDOW_IDLE_MS and is not mid-turn is closed by its own «Close» (never a signal).
const WINDOWS_MOST = Math.max(0, Number(process.env.BINA_CLAUDE_WINDOWS ?? 4) || 0);
const WINDOW_MB = 50;
const WINDOW_HOT = Math.max(1, Number(process.env.BINA_CLAUDE_WINDOW_HOT ?? 2) || 2);
const WINDOW_HOT_MS = 10 * 60000;
const WINDOW_IDLE_MS = Math.max(1000, Number(process.env.BINA_CLAUDE_WINDOW_IDLE_MS ?? 15 * 60000) || 15 * 60000);
const POPOUTS = path.join(DESK, ".bina-claude-popouts.json");    // the drive's record of the windows it opened
const sentTimes = new Map();                                        // sid → the times of its recent messages
function noteSent(id) {
  const now = Date.now(), ts = (sentTimes.get(id) || []).filter((t) => now - t < 2 * WINDOW_HOT_MS);
  ts.push(now);
  sentTimes.set(id, ts);
  // sessions long quiet and with no window are forgotten (the map never grows without bound — the reader)
  const open = windowsOpen();
  for (const [sid, list] of sentTimes) if (!open[sid] && now - Math.max(...list) > 2 * WINDOW_HOT_MS) sentTimes.delete(sid);
}
const windowsOpen = () => { try { const j = JSON.parse(fs.readFileSync(POPOUTS, "utf8")); return j && typeof j === "object" ? j : {}; } catch { return {}; } };
export function windowCap(mem, most = WINDOWS_MOST) {
  if (!most || !mem || !(mem.max > 0) || boxOf(mem).tight) return 0;
  return Math.max(0, Math.min(most, Math.floor((mem.max - mem.current - MIN_MB) / WINDOW_MB)));
}
let windowing = false, windowMem = null;
// session → until when the round leaves it be: the drive answered «restored» (the app keeps it in a window of its own
// it restored at launch, on no record here) — never asked again every 30 s, each try the app's one hand (the reader)
const restoredUntil = new Map();
async function windowRound() {
  if (!WINDOWS_MOST || windowing || driving || turns.length()) return;
  windowing = true;
  try {
    const now = Date.now(), st = live(), busy = (sid) => { const s = st.get(sid); return !!s && MID_TURN.has(s.status); };
    const opened = windowsOpen();
    for (const sid of Object.keys(opened)) {                  // idle ones first: their room is the next one's
      // its last message — or, after a door restart (none known), the window's own opening: never all closed at once
      const last = Math.max(Number(opened[sid].at) || 0, ...(sentTimes.get(sid) || [0]));
      if (now - last < WINDOW_IDLE_MS || busy(sid) || inFlightTo(sid)) continue;
      if (driving || turns.length()) return;
      try {
        const j = await drive(["unpop", sid], "");
        console.error(`[bina-claude] windows: ${sid}'s own window ${j.closed ? "closed" : "was gone already"} (no message for ${Math.round((now - last) / 60000)} min)`);
      } catch (e) { console.error(`[bina-claude] windows: ${sid}'s window not closed (${e.code || e.message})`); }
    }
    // version 2's read alone, as it was (DGO-3982): on an engine of version 1 this round has read nothing since it
    // was written, so no session there ever had a window of its own — and the HP's screen maximises every window
    // (openbox). A first window there is a step of its own, proven on that screen; the pool's fix does not open one
    windowMem = (await desktopMemory(false)) || windowMem;
    const cap = windowCap(windowMem);
    for (const [sid, ts] of sentTimes) {
      const open = windowsOpen();
      if (Object.keys(open).length >= cap || driving || turns.length()) break;
      if (open[sid] || ts.filter((t) => now - t < WINDOW_HOT_MS).length < WINDOW_HOT || !records().has(sid)) continue;
      if (busy(sid) || inFlightTo(sid)) continue;          // never while its own turn runs or a message of it is on its way
      if ((restoredUntil.get(sid) || 0) > now) continue;
      try { const j = await drive(["popout", sid], ""); console.error(`[bina-claude] windows: ${sid} in its own window (${j.window}; ${Object.keys(windowsOpen()).length} of ${cap})`); }
      catch (e) {
        if (e.code === "restored") {
          const at = Date.now();                    // from its answer, not the round's start (the reader; its test)
          restoredUntil.set(sid, at + WINDOW_IDLE_MS);
          for (const [k, until] of restoredUntil) if (until <= at) restoredUntil.delete(k);   // never grows without bound
          console.error(`[bina-claude] windows: ${sid} is in a window the app restored at its launch, on no record here — ` +
                        `not asked again for ${Math.round(WINDOW_IDLE_MS / 60000)} min`);
        } else console.error(`[bina-claude] windows: ${sid} not in its own window (${e.code || e.message})`);
      }
    }
  } catch (e) { console.error(`[bina-claude] windows: ${e.message}`); }
  finally { windowing = false; }
}

// ── the office's command line, for the group (DGO-2858) ─────────────────────────────────────────────
// The owner, msg 3130: «אם אני כותב dgo זה אוטומטית ממפה את זה ישירות לשורת פקודה … תגובה בשברירי שנייה … כל הפקודות של
// הלשכה». `./dgo` with his words as its argv — no shell, so no word is ever run as a command of its own — in the
// checkout, under this door's token, whose holder can already open a session that runs anything. → {code, out, ms,
// timed_out}: stdout and stderr in the order they came, without colours, at most EXEC_MAX bytes; killed after EXEC_S.
const EXEC_S = Number(process.env.BINA_CLAUDE_EXEC_S || 120), EXEC_MAX = 1 << 20;
const ANSI = /\x1b\[[0-?]*[ -/]*[@-~]/g;
function execDgo(argv) {
  if (!Array.isArray(argv) || !argv.length || argv.some((a) => typeof a !== "string"))
    throw new Fail(400, "argv", "argv: the words after «dgo», a list of strings");
  return new Promise((resolve) => {
    const t0 = Date.now(), chunks = [];
    let size = 0, killed = false, ended = false;
    // its own process group: `./dgo` is bash, its work runs in children that hold the output open — the time limit ends
    // the whole group, and the answer comes 2 s after bash exits even if a child that left the group still holds it
    const child = spawn(path.join(OFFICE, "dgo"), argv, { cwd: OFFICE, stdio: ["ignore", "pipe", "pipe"], detached: true,
                                                          env: { ...process.env, NO_COLOR: "1", TERM: "dumb" } });
    const group = (sig) => { try { process.kill(-child.pid, sig); } catch {} };
    const keep = (c) => { if (size < EXEC_MAX) { chunks.push(c); size += c.length; } };
    child.stdout.on("data", keep);
    child.stderr.on("data", keep);
    const timer = setTimeout(() => {
      killed = true; group("SIGTERM");
      setTimeout(() => group("SIGKILL"), 5000).unref();
    }, EXEC_S * 1000);
    const end = (code, why) => {
      if (ended) return;
      ended = true; clearTimeout(timer);
      if (why) chunks.push(Buffer.from(why));
      resolve({ code: killed ? 124 : (code ?? 1), out: Buffer.concat(chunks).toString("utf8").replace(ANSI, ""),
                ms: Date.now() - t0, timed_out: killed });
    };
    child.on("error", (e) => end(127, String(e.message)));
    child.on("exit", (code) => setTimeout(() => end(code), 2000).unref());
    child.on("close", (code) => end(code));
  });
}

// ── HTTP ──────────────────────────────────────────────────────────────────────────────────────────
function readBody(req, limit = 4 << 20) {
  return new Promise((resolve, reject) => {
    const chunks = []; let n = 0;
    req.on("data", (c) => { n += c.length; if (n > limit) { reject(new Fail(413, "too-large", "body too large")); req.destroy(); } else chunks.push(c); });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}
async function json(req) {
  const b = await readBody(req);
  if (!b.length) return {};
  try { return JSON.parse(b.toString("utf8")); } catch { throw new Fail(400, "bad-json", "body is not JSON"); }
}
function authorized(req) {
  const m = /^Bearer\s+(.+)$/i.exec(req.headers.authorization || "");
  if (!m) return false;
  const a = Buffer.from(m[1].trim()), b = Buffer.from(TOKEN);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
function sse(res) {
  res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", connection: "keep-alive", "x-accel-buffering": "no" });
  res.write(":ok\n\n");
  const send = (type, data, id) => { res.write(`${id !== undefined ? `id: ${id}\n` : ""}event: ${type}\ndata: ${JSON.stringify(data)}\n\n`); };
  const keep = setInterval(() => { try { res.write(":ping\n\n"); } catch {} }, 15000);
  return { send, close: () => { clearInterval(keep); try { res.end(); } catch {} } };
}

// Is the app signed in? Its own config names the account it last opened, and that name OUTLIVES a sign-out —
// measured 2026-11-04 (DGO-1347): it answered «signed in» in the minute the owner's screen showed the sign-in
// page, and every reader of `dgo bina-claude status` believed it. What a sign-out DOES remove is the session
// cookie the app keeps for claude.ai, so the cookie is what is asked. Nothing secret is read — presence only,
// never a value. The cookie's ABSENCE, though, is a sign-out only when the app started without it: the running
// app takes it off the disk while it stays signed in (DGO-1684; signin-watch.mjs desktopSignIn says how).
// `token` (DGO-3572): a sign-in is not a token — whether Anthropic gives the account one is the app's own last word on
// it (signin-watch.mjs tokenState). It changes no `logged_in`: the relay and עזריה's door read that as «signed out»,
// and a refused account is not one (its step is not a sign-in).
// `stale` (DGO-3526): claude.ai refuses the sign-in as too old, as the app's own log says it (signin-watch.mjs
// signInLog) — `blocked` once the app refused a conversation on it. It changes no `logged_in` either: latched, the
// newer app still starts conversations on a held credential (Exampleu 2026-12-23); blocked, every start is refused here
// (staleFail) and health says so. `account`: the one the DGO recorded as signed in (the watch's), else the config's.
function login() {
  const r = desktopSignIn(DESK), token = desktopToken(DESK), stale = staleNow(), account = accountNow();
  const more = { ...(stale ? { stale } : {}), ...(account ? { account } : {}) };
  // the app's own word that it signed itself out is the answer, whatever its cookie still says (DGO-3526): on Exampleu
  // the cookie stayed on disk from its /logout at 17:12:55 to the next sign-in, and the office read «signed in»
  const out = r.state === true ? desktopSignInLog(DESK).out : null;
  if (out) {
    const who = accountName(account);
    return { logged_in: false, method: null, token, ...more,
             how: `the app signed itself out at ${out.at} (its log), though its cookie is still on disk — sign in again ` +
                  `from «${TILE_EN}» in the console${who ? `, choosing ${who}` : ""}` };
  }
  return r.state === true ? { logged_in: true, method: "claude-desktop (its claude.ai session cookie)", token, ...more }
    : { logged_in: r.state, method: null, how: r.why, token, ...more };
}
// The latch as the app's log says it now, or null: {since, at, blocked: bool, blocked_at?, session?, how}
function staleNow() {
  const s = desktopSignInLog(DESK).stale;
  if (!s) return null;
  const who = accountName(accountNow());
  return { since: s.since, at: s.at, blocked: !!s.blocked, ...(s.blocked ? { blocked_at: s.blocked.at, session: s.blocked.session } : {}),
           how: `claude.ai refuses this app's sign-in as too old (session_stale_relogin, since ${s.since} in the app's log) — ` +
                `sign in again from «${TILE_EN}» in the console${who ? `, choosing ${who}` : ""}` };
}
function accountNow() {
  const rec = watch ? watch.record() : null;
  if (rec) return rec;
  const uuid = currentAccount(DESK);
  return uuid ? { uuid, email: accountEmail(DESK, uuid) } : null;
}
// A conversation is never started on a sign-in the app already refused one on (DGO-3526): on Exampleu the app signed
// itself out five minutes after the office's second such start, and came back on the previous account. Refused here
// before anything is typed — the app is not asked — and the watch is asked at once, so the notice with the tile's link
// is out before any logout. null while there is no block.
function staleFail() {
  const s = staleNow();
  if (!s || !s.blocked) return null;
  if (watch) watch.tick();
  return Object.assign(new Fail(409, "signin-stale", `nothing was sent: ${s.how}; the app refused ${s.session} on it at ` +
                                `${s.blocked_at}, and the app signs itself out after such starts, so none is started on it`),
                       { stale: true });
}
// …a start the app has just refused on it, should its log's tail not say the latch (startRefused saw the refusal)
function staleOf(r) {
  if (watch) watch.tick();
  return Object.assign(new Fail(409, "signin-stale", `nothing was sent: claude.ai refuses this app's sign-in as too old ` +
                                `(session_stale_relogin), so the app could not start ${r.session} — sign in again from «${TILE_EN}» in the console`),
                       { stale: true });
}
// What a refused token asks of a person, by Anthropic's code (DGO-3572)
function refusalHint(code) {
  return code === "missing_client_attestation"
    ? "an old claude-desktop is refused this (Examplex 2026-12-17: 5.11492.5 refused for a new account, 19.28495.1 not): " +
      "update the app's image (DGO-3574)"
    : `open «${TILE_EN}» in the console: the app says there what the account needs`;
}

// ── the sign-in family (the owner's standard, msg 3410, DGO-2951) ────────────────────────────────
// `./dgo bina-claude login status|<mail>|code <code>|cancel`, one family every wrapped app keeps. What this
// vendor allows is a browser round trip it starts ITSELF: the app opens its sign-in page, Google is filled in
// there, and claude.ai answers by handing `claude://login/google-auth?code=…` back to the running app
// (desktop/signin-browser, DGO-1506). There is no address-and-emailed-code road, and no way to push the app's
// own «Sign in» from here — so `start` and `code` answer `supported: false` WITH the reason and the exact
// screen that does it, rather than a success the office does not have. `cancel` closes a sign-in window left
// open, which is a real act.
const SIGNIN_WINDOW = () => `${process.env.HOME || "/config"}/.claude-open-url.log`;

function loginStart(email) {
  const r = desktopSignIn(DESK);
  if (r.state === true) return { ok: true, already: true, email: email || null, how: "already signed in — nothing to start" };
  return { ok: false, supported: false, step: "start", email: email || null,
           why: "this vendor signs in on its own screen: the app opens https://claude.com/cai/login (a browser round trip on Google's page) and claude.ai hands claude://login/google-auth back to it — an address and an emailed code are not part of that. Open the app's sign-in from its screen (hooks/show, or ./dgo bina-claude screen) and it lands by itself" };
}

function loginCode(code) {
  if (!code) return { ok: false, supported: false, step: "code", why: "no code was given" };
  return { ok: false, supported: false, step: "code",
           why: "this vendor hands its code back to the app itself (claude://login/google-auth?code=…), not to a person: there is nothing here to type a code into. If the app shows a code, hand it the same way the sign-in window does and the app takes it" };
}

function loginCancel() {
  return { ok: true, step: "cancel", how: "a sign-in window left open closes itself (BINA_CLAUDE_SIGNIN_MAX_S), and a new press replaces it — nothing here is left in flight" };
}

// ── the sign-out alarm (DGO-1430) ─────────────────────────────────────────────────────────────────
// A Claude that has lost its account is not idle, it is STOPPED. On 2026-11-04 07:29 UTC the desktop app
// lost its claude.ai session and the manager and the group bot that run in it stood still for 48 hours
// while nothing in the office said a word. `login()` above (DGO-1347) is the measurement; this is the
// alarm: one notice when an episode of `logged_in === false` outlives the grace, one line when it ends,
// and the episode on the volume so a restart neither posts twice nor forgets an open one.
//
// The DECISION is one pure function — (state, observation, now) → (state, action) — so it is tested
// without a clock, a container or a network (test_signout.mjs, `node --test`). The caller only does what
// it says and records the outcome: a POST that failed leaves the episode unposted, and the next tick
// tries again — the notice is upserted by source+source_id, so a retry is never a second NOTICE. (It is
// not a second LINE in the group either: the retry asks the board first — `existingNotice()` below.)
const ALARM_EVERY = 60000;
const DEFAULT_GRACE_S = 180;

// A grace that is not a positive number is not a grace: `3m`, ``, `0`, `-5` all used to become NaN, and
// `now - began < NaN` is always false — an alarm that skipped the grace and fired on the app's 1–4 s
// start-up flap after every reboot (the second reader, DGO-1430). Number(raw) is NaN for anything but a
// plain count, so the parse and the rule are the same test. Milliseconds, or null for «that is not one».
export function graceOf(raw, fallbackS = DEFAULT_GRACE_S) {
  if (raw === undefined || raw === null || String(raw).trim() === "") return fallbackS * 1000;
  const s = Number(raw);
  return Number.isFinite(s) && s > 0 ? s * 1000 : null;
}
const ALARM_GRACE = (() => {
  const ms = graceOf(process.env.BINA_CLAUDE_SIGNOUT_GRACE_S);
  if (ms !== null) return ms;
  console.error(`[bina-claude] BINA_CLAUDE_SIGNOUT_GRACE_S=${JSON.stringify(process.env.BINA_CLAUDE_SIGNOUT_GRACE_S)}` +
                ` is not a positive number of seconds — using ${DEFAULT_GRACE_S}` +
                " (an unreadable grace would alarm on the start-up flap)");
  return DEFAULT_GRACE_S * 1000;
})();
const NOTIFY_URL = process.env.BINA_CLAUDE_NOTIFY_URL || "http://notifications:8977/api/notifications";
const SIGNIN_LINK = process.env.BINA_CLAUDE_SIGNIN_LINK || "";
const SIGNOUT_FILE = path.join(STATE, "signout.json");
const ALARM_SOURCE = APP_ID;
const SIGNOUT_TITLE = "Claude נותק מהחשבון — הסשנים בו עצרו";
const SIGNIN_TITLE = "Claude מחובר שוב";
const SIGNOUT_TITLE_EN = "Claude was signed out of its account — its sessions stopped";
const SIGNIN_TITLE_EN = "Claude is signed in again";
// What the body names when no address is configured: the tile the person already has.
const SIGNIN_TILE = `האריח «${TILE}» בקונסול`;
const SIGNIN_TILE_EN = "the Claude Desktop tile in the console";

// The hour the OWNER reads, not the container's. An office that sets TZ=Etc/UTC in its .env (the HP
// does) would say an hour he does not read, and DGO-1357 measured what that costs — «מאז 12:16» was
// 14:16 on his phone; the relay says its link notices in his clock for the same reason
// (apps/dashboard/group.py owner_time). BINA_CLAUDE_TZ names another clock explicitly.
const CLOCK = process.env.BINA_CLAUDE_TZ || "Asia/Jerusalem";

let clockWarned = false;
function parts(ms, clock = CLOCK) {
  try {
    const o = {};
    for (const p of new Intl.DateTimeFormat("en-GB", {
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
      hourCycle: "h23", timeZone: clock,
    }).formatToParts(new Date(ms))) o[p.type] = p.value;
    return o;
  } catch {                                   // an office that named a clock the runtime does not know
    // Said once, never silently: every hour in a notice would otherwise be UTC while the reader believes it
    // is his own clock — the DGO-1357 trap, this time a typo in BINA_CLAUDE_TZ.
    if (!clockWarned) {
      clockWarned = true;
      console.error(`[bina-claude] BINA_CLAUDE_TZ=${JSON.stringify(clock)} is not a time zone this runtime ` +
                    "knows — every hour is said in UTC");
    }
    const d = new Date(ms), p = (n) => String(n).padStart(2, "0");
    return { day: p(d.getUTCDate()), month: p(d.getUTCMonth() + 1), year: String(d.getUTCFullYear()),
             hour: p(d.getUTCHours()), minute: p(d.getUTCMinutes()) };
  }
}

// When it happened, in the owner's clock — with the DATE when it was not today. A sign-out that began
// three days ago must not read «מאז 09:29», which a person takes for this morning (DGO-1430: the app had
// been out since 2026-11-04 while the line named a time that read as today's).
export function when(ms, now = Date.now(), clock = CLOCK) {
  const t = parts(ms, clock), n = parts(now, clock);
  const hhmm = `${t.hour}:${t.minute}`;
  return t.year === n.year && t.month === n.month && t.day === n.day ? hhmm : `${t.day}.${t.month} ${hhmm}`;
}
const hhmm = (ms) => when(ms, ms);            // for a log line: always this time, never a date

// One episode, in the shape the volume keeps:
//   began      the first observation that said «signed out». It is the alarm's own moment — the app does not
//              write down when its cookie went — so it is only ever a fact about the ALARM.
//   seen       whether this alarm WATCHED the sign-in the episode follows: a «signed in» reading no more
//              than two ticks before `began`. It is what decides whether the notice may say «מאז HH:MM»;
//              an adapter that starts on an app already out, or that comes back after hours of unreadable
//              readings, did not see the beginning, and says «נמצא מנותק ב-HH:MM» instead (DGO-1430: the
//              first line said «מאז 13:28» — the adapter's own start — while the app had been out since
//              2026-11-04 07:29 UTC).
//   posted     the error notice's write went through;  notice  its id, the handle the close needs.
//   attempted  the source_id of an error POST that MAY have reached the board and was never confirmed
//              («the answer came after the abort», «the process died after the POST»). One rule comes of
//              it: a source_id that may exist is never posted blind — the board is asked first, and a
//              board that cannot answer means the tick is skipped, not a second red line.
//   last_in    when a «signed in» reading was last seen. A RESTART keeps it, which is what makes `seen` a
//              measurement of this alarm rather than a hope; it is also why a long gap cannot be dressed
//              up as «מאז <the restart>».
function episode(state) {
  const s = state && typeof state === "object" ? state : {};
  const began = Number(s.began), lastIn = Number(s.last_in);
  return { began: Number.isFinite(began) && began > 0 ? began : null,
           seen: !!s.seen,                 // a state file written before this field reads as «not seen»
           posted: !!s.posted,
           notice: s.notice == null ? null : s.notice,
           attempted: s.attempted == null ? null : String(s.attempted),
           last_in: Number.isFinite(lastIn) && lastIn > 0 ? lastIn : null };
}
// The notice's identity: one episode is ONE notice, whatever the adapter's restarts and retries.
const sourceId = (since) => `signed-out-${Math.floor(since / 1000)}`;
// «the alarm watched the beginning» — a «signed in» reading this close to the first «signed out» one.
const SEEN_WITHIN = 2 * ALARM_EVERY;
const IDLE = { began: null, seen: false, posted: false, notice: null, attempted: null, last_in: null };

export function decideSignout(state, observation, now, graceMs = ALARM_GRACE) {
  const s = episode(state);
  const li = observation ? observation.logged_in : null;
  // Neither a sign-out nor a sign-in: the store is away (the app's container is not up, or it is being
  // rebuilt). An alarm that fired on «I cannot see it» would cry wolf on every bring-up.
  if (li !== true && li !== false) return { state: s, action: null };
  if (li === true) {
    // «signed in» is remembered outside the episode: it is what makes the NEXT episode's beginning a thing
    // this alarm watched, rather than one it walked in on.
    s.last_in = now;
    if (s.began === null) return { state: s, action: null };
    // Nothing was ever said about this episode: it ended inside the grace and is forgotten here. An
    // episode whose write was ATTEMPTED is not forgotten — the board may hold a red line for it, and only
    // the board can say (the second reader, DGO-1430: that answer came after the abort, so the state still
    // said «not posted», and the red line stayed the group's last word for ever).
    if (!s.posted && !s.attempted) return { state: { ...s, began: null, seen: false }, action: null };
    return { state: s, action: { kind: "close", since: s.began, notice: s.notice } };
  }
  // Still out. The episode begins at the first observation that said so, and it is announced once it has
  // outlived the grace without a break — the app's start-up flap (1–4 s) and a sign-in in progress
  // (about a minute) are both inside it. `seen` is settled HERE, once, and never revised.
  if (s.began === null) {
    s.began = now;
    s.seen = s.last_in !== null && now - s.last_in <= SEEN_WITHIN;
  }
  if (s.posted || now - s.began < graceMs) return { state: s, action: null };
  return { state: s, action: { kind: "post", since: s.began, seen: s.seen } };
}

let signout = { ...IDLE };

// What the episode needs from a file that is there but is not JSON (a write cut in half by a power loss,
// a full disk): the numbers and flags themselves, read out of the text. Salvaged so the FIRST notice of an
// open episode is not orphaned by a second one — its id is the only handle the close has, and the close's
// source_id is derived from `began`, so a `began` that cannot be trusted leaves no episode to keep.
// A number must END where a number ends: `"began":17939645` is a write cut mid-number, and read as 17939645
// it is January 1970 — an episode the grace has always already passed, posted at once (the second reader,
// DGO-1430). The floor is the same idea: this alarm did not exist before 2026.
const SALVAGE_FLOOR = Date.UTC(2026, 0, 1);
export function salvageEpisode(raw) {
  const num = (key) => {
    const m = new RegExp(`"${key}"\\s*:\\s*(\\d{6,})(?=\\s*[,}])`).exec(raw);
    return m ? Number(m[1]) : null;
  };
  const flags = (key) => new RegExp(`"${key}"\\s*:\\s*true`).test(raw);
  const m = /"notice"\s*:\s*("([^"]*)"|(\d+))/.exec(raw);
  const notice = !m ? null : (m[3] !== undefined ? Number(m[3]) : m[2]);
  const began = num("began");
  const usable = began !== null && began >= SALVAGE_FLOOR;
  return episode({ began: usable ? began : null, seen: flags("seen"), posted: usable && flags("posted"),
                   notice: usable ? notice : null, last_in: num("last_in"),
                   attempted: /"attempted"\s*:\s*"([^"]*)"/.exec(raw)?.[1] ?? null });
}

function loadSignout() {
  let raw;
  try {
    raw = fs.readFileSync(SIGNOUT_FILE, "utf8");
  } catch (e) {
    signout = { ...IDLE };
    // No file is the first start of a fresh office — ordinary. Anything else is not, and one line says so
    // before the alarm goes on to open an episode it cannot know is a second one.
    if (e.code !== "ENOENT") {
      console.error(`[bina-claude] ${SIGNOUT_FILE} cannot be read (${e.code || e.message}) — ` +
                    `the alarm starts with no episode; if one was open, it will be posted again`);
    }
    return;
  }
  try {
    signout = episode(JSON.parse(raw));
    return;
  } catch { /* not JSON: salvaged below */ }
  const kept = salvageEpisode(raw);
  const recovered = kept.began !== null || kept.notice != null || kept.posted;
  signout = recovered ? kept : { ...IDLE };
  console.error(`[bina-claude] ${SIGNOUT_FILE} is not JSON (${raw.length} bytes) — ` +
                (recovered
                  ? `kept the episode it still names: notice ${kept.notice ?? "(no id)"}, posted ${kept.posted}` +
                    `${kept.began !== null ? `, began ${hhmm(kept.began)}` : ""}`
                  : "nothing in it was readable, so no episode was kept"));
}
function saveSignout() {
  try {
    fs.mkdirSync(STATE, { recursive: true });
    fs.writeFileSync(`${SIGNOUT_FILE}.tmp`, JSON.stringify(signout));
    fs.renameSync(`${SIGNOUT_FILE}.tmp`, SIGNOUT_FILE);
  } catch (e) { console.error(`[bina-claude] sign-out state not written: ${e.message}`); }
}

// One notice to the office's board. Returns its id; throws on anything else, so the caller retries.
async function notify(body) {
  const r = await fetch(NOTIFY_URL, { method: "POST", headers: { "content-type": "application/json" },
                                      body: JSON.stringify(body), signal: AbortSignal.timeout(10000) });
  if (!r.ok) throw new Error(`${NOTIFY_URL} answered ${r.status} for ${body.source_id}`);
  const j = await r.json().catch(() => null);
  return j && j.id != null ? j.id : null;
}
async function markRead(id) {
  const url = `${NOTIFY_URL.replace(/\/+$/, "")}/${encodeURIComponent(id)}/read`;
  const r = await fetch(url, { method: "POST", signal: AbortSignal.timeout(10000) });
  if (!r.ok) throw new Error(`${url} answered ${r.status}`);
}

// Is this episode's notice already on the board, and at which level? ONE read, and its answer has THREE
// states, because «not there» and «could not ask» are not the same fact: ok:false means the board said
// nothing — a red line is never posted on that (the second reader, DGO-1430: both calls timing out made the
// adapter post again every tick, and every re-POST is a `notice.recurred` on a stream the group reads).
async function existingNotice(sid) {
  try {
    const r = await fetch(`${NOTIFY_URL.replace(/\/+$/, "")}?source=${encodeURIComponent(ALARM_SOURCE)}&limit=50`,
                          { signal: AbortSignal.timeout(10000) });
    if (!r.ok) return { ok: false, why: `the board answered ${r.status}` };
    const j = await r.json();
    const hit = (j.notifications || j.items || []).find((n) => String(n.source_id) === sid);
    return { ok: true, id: hit ? hit.id : null, level: hit ? String(hit.level || "").toLowerCase() : null };
  } catch (e) { return { ok: false, why: e.message }; }
}

let alarmBusy = false;

// One turn of the alarm, with its effects named instead of reached for — the board's lookup, its POST, its
// mark-read and the pen that writes the episode to the volume. The pen is here for one reason: `attempted`
// must reach the disk BEFORE the POST leaves, or a process that dies between the two (or an answer that
// arrives after the abort) leaves a red line on the board and a state that says nothing was said.
export async function alarmStep(state, observation, now, io) {
  const d = decideSignout(state, observation, now);
  const next = d.state;
  const a = d.action;
  if (!a) return { state: next, step: "none" };
  const sid = sourceId(a.since);

  if (a.kind === "post") {
    // A source_id this adapter may already have sent: the board is asked, never posted at blind.
    if (next.attempted === sid) {
      const had = await io.existing(sid);
      if (!had.ok) return { state: next, step: "waiting", why: `the board did not answer (${had.why})` };
      if (had.id != null) {                                    // it landed: adopt it, do not say it twice
        return { state: { ...next, notice: had.id, posted: true, attempted: null },
                 step: "adopted", since: a.since, notice: had.id };
      }
    }
    io.commit({ ...next, attempted: sid });                     // ON DISK before it leaves
    next.attempted = sid;
    next.notice = await io.notify({
      source: ALARM_SOURCE, source_id: sid, level: "error", title: SIGNOUT_TITLE,
      // «מאז» only when this alarm watched the sign-in it follows; otherwise the moment it FOUND the app out,
      // said as the finding it is — with the date when that was not today. The relay writes the title and
      // the body (not the link field), so the address is in the body.
      body: `${a.seen ? `מאז ${when(a.since, now)}` : `נמצא מנותק ב-${when(a.since, now)}`}.` +
            ` להתחבר: ${SIGNIN_LINK || SIGNIN_TILE} → Continue with Google.`,
      // …and its English twin (the board's own contract, DGO-3313)
      title_en: SIGNOUT_TITLE_EN,
      body_en: `${a.seen ? `Since ${when(a.since, now)}` : `Found signed out at ${when(a.since, now)}`}.` +
               ` To sign in: ${SIGNIN_LINK || SIGNIN_TILE_EN} → Continue with Google.`,
      link: SIGNIN_LINK,
    });
    next.posted = true;
    next.attempted = null;
    return { state: next, step: "post", since: a.since, seen: a.seen, notice: next.notice };
  }

  // The close. The board is asked FIRST, every time: an episode whose red line never landed has nothing to
  // close (posting the info would create a green notice about nothing), and an episode whose closing answer
  // was lost already reads «info» there (posting again would be a second green line). A board that cannot
  // answer keeps the episode for the next tick.
  const had = await io.existing(sid);
  if (!had.ok) return { state: next, step: "waiting", why: `the board did not answer (${had.why})` };
  if (had.id == null) {                                         // nothing was ever said: nothing to close
    return { state: { ...next, began: null, seen: false }, step: "forgot", since: a.since };
  }
  let id = had.id;
  if (had.level !== "info") {
    id = (await io.notify({
      source: ALARM_SOURCE, source_id: sid, level: "info", title: SIGNIN_TITLE,
      body: `שוב מחובר. ההתראה מ-${when(a.since, now)} נסגרה.`, link: SIGNIN_LINK,
      title_en: SIGNIN_TITLE_EN, body_en: `Signed in again. The notice from ${when(a.since, now)} is closed.`,
    })) ?? id;
  }
  const closed = { ...IDLE, last_in: now };   // the episode ends with the closing LINE, not with the read
  try { await io.markRead(id); }              // the board's own red dot: best effort, never blocking
  catch (e) { console.error(`[bina-claude] the sign-out notice ${id} was closed but not marked read: ${e.message}`); }
  return { state: closed, step: "closed", since: a.since, notice: id, already: had.level === "info" };
}

async function alarmTick() {
  if (alarmBusy) return;             // the previous tick is still posting: one notice, never two in flight
  alarmBusy = true;
  try {
    const done = await alarmStep(signout, login(), Date.now(), {
      existing: existingNotice, notify, markRead,
      commit: (s) => { signout = s; saveSignout(); },
    });
    signout = done.state;
    if (done.step === "post") {
      console.log(`[bina-claude] ${done.seen ? "signed out since" : "found signed out at"} ${hhmm(done.since)}` +
                  ` — notice ${done.notice ?? "(no id)"}`);
    } else if (done.step === "adopted") {
      console.log(`[bina-claude] the sign-out notice from ${hhmm(done.since)} was already on the board` +
                  ` — notice ${done.notice}, nothing was said twice`);
    } else if (done.step === "closed") {
      console.log(`[bina-claude] signed in again — the sign-out notice from ${hhmm(done.since)} is closed` +
                  `${done.already ? " (it had already been said)" : ""}`);
    } else if (done.step === "forgot") {
      console.log(`[bina-claude] signed in again — nothing had been posted about the sign-out at ` +
                  `${hhmm(done.since)}, so there is nothing to close`);
    } else if (done.step === "waiting") {
      console.log(`[bina-claude] the sign-out alarm waits a tick: ${done.why}`);
    }
  } catch (e) {
    // A POST that failed says nothing about the sign-in: the episode stays as it was and the next tick
    // tries again. Nothing here may take the adapter down with it.
    console.error(`[bina-claude] sign-out alarm: ${e.message}`);
  } finally {
    alarmBusy = false;
    saveSignout();
  }
}

const notHere = (what) => new Fail(501, "not-implemented", `${what} is not offered over agent.v1 for the desktop app yet — do it on its screen (apps/bina-claude/README.md)`);

async function route(req, res, url) {
  const p = url.pathname;
  // What this door declares it can do (app.schema.json `limits`; office-harness-plan §3.4), read as /v1/health is: no
  // token, nothing secret — Azaria's door asks it so its callers decide from the declaration, never by failing.
  // steer (DGO-3301): a message to a session mid-turn is typed into its composer and joins that turn — measured on the
  // Dell 2026-12-14, the app took it off its own queue at the turn's next tool boundary and the same turn answered it.
  if (req.method === "GET" && p === "/v1/limits") {
    return { concurrency: MAX_TURNS || null, headless: false, steer: true, receipts: true, first_words: "transcript" };
  }
  if (p === "/v1/health") {
    // an answer older than three asks is none: the desktop did not answer, and a send would not go through it either
    const stale = handoff.checked_ms > 0 && Date.now() - handoff.checked_ms > 180000;
    // …and an account Anthropic refused a token is no door either: signed in, and no conversation can start (DGO-3572)
    const lg = login(), refused = lg.token && lg.token.state === false ? lg.token : null;
    // …nor a sign-in claude.ai refuses as too old, once the app refused a conversation on it (DGO-3526): latched alone it
    // still starts them on a held credential, and stays a door
    const tooOld = lg.stale && lg.stale.blocked ? lg.stale : null;
    // …nor an app a dialog stands over: no conversation starts under it (dialog.mjs, DGO-4341)
    const dialog = dialogs.state();
    const out = { ok: handoff.session !== false && !stale && !refused && !tooOld && !dialog, provider: APP_ID, version: VERSION, harness: "claude-desktop", harness_ms: 0,
                  uptime_s: Math.round((Date.now() - startedAt) / 1000), stream: true, desktop: DESKTOP, login: lg,
                  handoff,
                  signout: { since_ms: signout.began, seen: signout.seen, posted: signout.posted,
                             notice: signout.notice, attempted: signout.attempted,
                             last_in_ms: signout.last_in, grace_s: ALARM_GRACE / 1000 },
                  max_turns: MAX_TURNS, queued: turns.length(),
                  ...(modeHeld && Date.now() - modeHeld.at < MODE_HOLD_MS ? { mode_unconfirmed: { mode: modeHeld.mode, at: modeHeld.at } } : {}),
                  // the last start the app opened in another mode than asked, and how many since this door started (DGO-3863)
                  ...(modeOffLast ? { mode_mismatch: { ...modeOffLast, count: modeOffCount } } : {}),
                  // the dialog that stands over the app (DGO-4341): its names, since when, and when a call last met it
                  ...(dialog ? { dialog } : {}),
                  // the hand (DGO-3303): typing now, calls not yet answered, and those waiting for the hand
                  hand: { driving, in_flight: inFlight.size, waiting: handWaiters.length },
                  // sessions in a window of their own (DGO-3303): how many, the most, the room's cap
                  windows: WINDOWS_MOST ? { open: Object.keys(windowsOpen()).length, most: WINDOWS_MOST, cap: windowCap(windowMem) } : null,
                  // the warm pool (DGO-3349): how many are primed, the most, the app's container memory it was sized by
                  pool: pool ? { most: POOL_MOST, primed: pool.primed().length, priming: !!priming, memory_mb: poolMem } : null,
                  // the account's plan as the app shows it (DGO-3091): its week, its 5-hour window, when it resets
                  plan: planNow(),
                  // the cap of live sessions (DGO-3349): over it by `over_cap` idle sessions the app refused to end in
                  // its last round — said here and in the log, nothing more
                  reap: { cap: reaped.cap, over_cap: reaped.refused, refused: reaped.refused, refused_total: reaped.total,
                          room_mb: reaped.room, at: iso(reaped.at || null) } };
    // the turns (DGO-3169): `active` is what the cap counts — the workers' that move; `running` every turn, `owner`
    // the owner's (never counted, never held), `hung` each one with no step for HUNG_MS, by its last tool call.
    // `owner_outside`: his turns take nothing from the cap, so a caller keeps no slot for his group (relay door_room)
    const n = turnsNow(), rec = records(), t = Date.now();
    Object.assign(out, { active: n.workers, running: n.running, owner: n.owner, owner_outside: true, min_mb: MIN_MB,
                         hung: [...hung].map(([id, h]) => ({ id, title: (rec.get(id) || {}).title || "", last_tool: h.tool,
                                                             idle_min: Math.round((t - h.since) / 60000), since: iso(h.since) })) });
    if (url.searchParams.get("deep")) { const t = Date.now(); out.sessions = records().size; out.list_ms = Date.now() - t; }
    if (!out.ok) Object.assign(out, stale
      ? { code: "no-answer", error: `the desktop has not answered \`drive live\` for ${Math.round((Date.now() - handoff.checked_ms) / 1000)} s: ` +
                                    "no message can be handed to the app (desktop/drive)" }
      : handoff.session === false
      ? { code: "no-app-session", error: "the running app's own session (its bus and keyring) was not found: no message " +
                                         "can be handed to the app (desktop/drive)" }
      : tooOld
      ? { code: "signin-stale", error: `${tooOld.how}; the app refused ${tooOld.session} on it at ${tooOld.blocked_at}: no ` +
                                       "conversation is started on it" }
      : refused
      ? { code: "account-refused", refused: refused.code,
          error: `Anthropic refused the app's signed-in account a token (${refused.code}, ${refused.at} in the app's log): ` +
                 `no conversation can start — ${refusalHint(refused.code)}` }
      : { code: "dialog", error: errorOf(dialog) });
    return out;
  }
  // SPAN_SOURCE_BINA_CLAUDE (app.json) — outside the token gate and read-only, as azaria's lane is: an
  // any-concurrency span source is a bare GET that holds no credential. Reachable only from the office
  // network and the docker host's loopback; every label is bounded (spans.mjs).
  if (req.method === "GET" && (p === "/timeline/spans" || p === "/v1/timeline/spans")) {
    const since = Number(url.searchParams.get("since") || 0);
    const hours = Number(url.searchParams.get("hours") || 0);
    const limit = Math.max(1, Math.min(50000, Number(url.searchParams.get("limit")) || 20000));
    return spans.read(since > 0 ? { since, limit } : { hours, limit });
  }
  if (!authorized(req)) throw new Fail(401, "token", "missing or wrong bearer token");
  if (p === "/v1/login" && req.method === "GET") return login();
  if (p === "/v1/login" && req.method === "POST") return loginStart((await json(req)).email);
  if (p === "/v1/login/code" && req.method === "POST") return loginCode((await json(req)).code);
  if (p === "/v1/login/cancel" && req.method === "POST") return loginCancel();
  if (p === "/v1/exec" && req.method === "POST") return await execDgo((await json(req)).argv);   // the group's «dgo …»
  // the app's own menus (DGO-2575): its model picker's catalog, its run modes, what a new session starts with
  if (p === "/v1/models") {
    // the office's default: its chosen model on this app when there is one (DGO-3700), else the app's own choice — as
    // last read, never waiting for the group (bina-ds reads this list within 5 s): the read refreshed behind the answer
    officeModel().catch(() => {});
    const om = officeNow(), off = om ? null : officeDisabled();
    // `composer`: what a new session starts on — the office's model and effort, else the app's last (its screen shows it)
    // …and the DGO's model when the app marks it disabled is said as that (`disabled`: the app's words) — a start that
    // names none is refused then, so «the app's choice» would be untrue
    return { default: { provider: "anthropic", model: om ? om.id : off ? off.id : "the app's choice", effort: officeSet({}).effort || null,
                        ...(om || off ? { from: `the office's model «${officeRead.word}»` } : {}),
                        ...(off ? { disabled: off.said || `the Claude app marks ${off.name} disabled` } : {}) },
             groups: [], models: catalog(), modes: MODES, composer: { model: null, effort: null, mode: null, ...composerNow(), ...officeSet({}) } };
  }
  if (p === "/v1/presets") return { presets: [{ id: "claude-desktop", name: "the Claude desktop app", isDefault: true, description: "sessions of the official app, on its screen" }] };
  // WHAT THIS DOOR OPENS (DGO-2905). The relay asks every door this question before it offers «@<model>»'s first words
  // (apps/azaria-group/relay/quick.py OPENING = "/v1/opening"): the providers whose opening it can stream, and whose
  // balance it can read. Until this route existed the relay asked azaria only — its own answer named deepseek-official
  // — so a «/sonnet» message opened nothing and the group waited for the whole answer (the owner's msg 3213: «אני לא
  // מקבל תגובה מיידית מקלוד»). A door that opens nothing for a provider says it by leaving it out, never by answering
  // the route away: quick.can() reads this list and nothing else.
  if (p === "/v1/opening") return { providers: ["claude"], balances: [] };
  // the checkout's uncommitted files whose writer this door no longer holds, with its session and item (DGO-3671)
  if (p === "/v1/orphans" && req.method === "GET") return orphansNow();
  // the sessions that stopped mid-work, every account's («נעצרו»), and their resume in the signed-in one (DGO-3646)
  if (p === "/v1/stopped" && req.method === "GET") {
    const r = await runStops(["list", "--json", ...(["1", "true", "yes"].includes(url.searchParams.get("all")) ? ["--all"] : [])], 120);
    try { return JSON.parse(r.out); } catch { throw new Fail(503, "stops", `stops.py could not say (${(r.err || r.out).trim().slice(-200)})`); }
  }
  const resume = p.match(/^\/v1\/stopped\/([A-Za-z0-9_:.-]+)\/resume$/);
  if (resume && req.method === "POST") {
    const b = await json(req);
    const r = await runStops(["resume", "--json", ...(b && b.again ? ["--again"] : []), "--", resume[1]], 300);
    let j;
    try { j = JSON.parse(r.out.trim().split("\n").pop()); } catch { throw new Fail(503, "stops", `stops.py could not say (${(r.err || r.out).trim().slice(-200)})`); }
    if (j.ok) return [j.code === "queued" ? 202 : 201, j];
    throw new Fail({ "not-stopped": 404, ambiguous: 400, resumed: 409, "account-out": 409, busy: 409 }[j.code] || 502, j.code, j.why);
  }
  if (p === "/v1/permissions") { const now = (composerNow() || {}).mode; return { permissions: MODES.map((m) => ({ ...m, isDefault: m.id === now })) }; }
  if (p === "/v1/sessions" && req.method === "GET") {
    const st = live();
    const all = url.searchParams.get("all");
    // a primed session of the warm pool is nobody's yet: not listed until a request takes it (DGO-3349)
    const shown = (r) => (all || !r.isArchived) && !(pool && (pool.hides(r.sessionId) || primedBy(r) || strayBrief(r)));
    return { sessions: [...records().values()].filter(shown).map((r) => summary(r, st.get(r.sessionId)))
      .sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || "")) };
  }
  if (p === "/v1/sessions" && req.method === "POST") {
    const b = await json(req);
    // the model, effort and mode chosen for the new session: its composer is set to them before its first Return — the
    // office's model and effort where its caller names none (DGO-3700, DGO-3976)
    refuseDisabled(b);                            // …and one named that the app marks disabled is never the office's instead
    await officeModel(OFFICE_START_MS);           // read for its put-back too
    const named = settingsOf(b, ["model", "effort", "mode"]), set = officeSet(named);
    if (!set.model) refuseOfficeDisabled();       // none named, and the DGO's own is one the app marks disabled
    if (typeof b.text === "string" && b.text.trim()) {
      const payload = wrap(b.text.trim(), Object.keys(set).length ? { set } : {});
      tooLong(b.text.trim());                       // before any session is taken, or a place in the line (94ba0a314)
      const stale = staleFail();                    // …and a sign-in the app refused a conversation on (DGO-3526)
      if (stale) { saidRefused("a sign-in too old", stale); throw stale; }
      // at the cap, or while another message is being typed: a promise of the session, its message in the line. Not
      // when the drive under way is this very message, retried by a caller whose answer never came back: the line
      // would send it again — it gets the driver's «locked», as before the cap. Sent into a warm session, the drive is
      // a `send`: the same words being sent there (warmText) are that retry too (DGO-3349, the second reader). Its keys
      // done, the hand may already be free while the app makes the session (DGO-3303): a retry is refused all the same
      // …and by what its caller itself said: the office's level or model changed between the two would hide it in `payload`
      const said = `${JSON.stringify(named)}\n${b.text.trim()}`;
      // Already in the line with its text left on the New page (leftWaiting): that promise, its place as it stands —
      // asked first: the drive under way may be the line typing this very start again. (A sender that cannot follow a
      // line is not given one: its start is its own, beside it — two requests, two conversations.)
      const waits = b.queue === false ? null : leftWaiting(said);
      if (waits) {
        const place = turns.place(waits);
        return [202, { id: waits, preset: "claude-desktop", queued: true, queue: place, qid: turns.qids(waits)[0], note: leftNote(place) }];
      }
      if (isTheDrive("new", null, payload) || warmText === payload || startsSaid.has(said)) throw lockedFail();
      if (!driving && turns.allows(ownerOf(b))) {   // memory critical: the app's pulse first (pulseAnswer, DGO-3982)
        await pulseAnswer();
        if (isTheDrive("new", null, payload) || warmText === payload || startsSaid.has(said)) throw lockedFail();
      }
      if (driving || !turns.allows(ownerOf(b), "new")) {   // (…or the app cannot take a start now: appWait, DGO-3982)
        const id = `pending-${crypto.randomUUID()}`;
        pending.set(id, { at: Date.now(), start: null, id: null, set, text: payload });
        // (what its caller said goes with it: should the line type it and leave it, the same start asked again is found)
        const { place, qid } = turns.enqueue("new", id, payload, ownerOf(b), false, { said, typed: false });
        return [202, { id, preset: "claude-desktop", queued: true, queue: place, qid, note: queuedNote(place, false, true) }];
      }
      startsSaid.add(said);
      const began = Date.now();
      let sid;
      try { sid = await startSession(payload, ownerOf(b)); }
      catch (e) {
        // typed on the New page and never sent: the line types the same words there again (leftOnNewPage) — its sender
        // gets the promise of its session, as at the cap, never the end of its message. A sender that says it cannot
        // follow a line (`queue: false`) keeps this refusal, as on a promise's route (behind a drive or at the cap this
        // route queues it as it always did)
        if (!leftOnNewPage(e) || b.queue === false) throw e;
        const id = `pending-${crypto.randomUUID()}`;
        pending.set(id, { at: Date.now(), start: null, id: null, set, text: payload });
        const { place, qid } = turns.enqueue("new", id, payload, ownerOf(b), false, { since: began, said, late: !!e.late });   // `left`
        return [202, { id, preset: "claude-desktop", queued: true, queue: place, qid, note: leftNote(place) }];
      } finally { startsSaid.delete(said); }
      return [201, { id: sid, preset: "claude-desktop", ...(modeOffOf.has(sid) ? { mode_mismatch: modeOffOf.get(sid) } : {}),
                     ...(effortOffOf.has(sid) ? { effort_mismatch: effortOffOf.get(sid) } : {}) }];
    }
    const id = `pending-${crypto.randomUUID()}`;
    pending.set(id, { at: Date.now(), start: null, id: null, set });
    return [201, { id, preset: "claude-desktop" }];
  }
  if (p === "/v1/search") {
    const q = (url.searchParams.get("q") || "").toLowerCase();
    const st = live();
    return { items: [...records().values()].filter((r) => !(pool && (pool.hides(r.sessionId) || primedBy(r) || strayBrief(r))))
      .map((r) => summary(r, st.get(r.sessionId))).filter((s) => (s.title || "").toLowerCase().includes(q)), hasMore: false };
  }
  const m = /^\/v1\/sessions\/([^/]+)(?:\/([a-z]+))?$/.exec(p);
  if (!m) throw new Fail(404, "no-route", `no route ${req.method} ${p}`);
  const given = promiseNamed(decodeURIComponent(m[1]));   // a promise by its first hex too (DGO-3670)
  const verb = m[2] || "";
  const hit = find(given);
  if (hit.pendingId) {
    // its files come before its first message (DGO-2575): kept beside the app until that message attaches them
    if (verb === "upload" && req.method === "POST") return takeFile(req, url, given);
    // Before its first message only one thing can happen to it: that message starts it.
    if (verb === "messages" && req.method === "POST") {
      const pb = await json(req);
      const files = receiptsOf(pb.files, [given]), set = (pending.get(given) || {}).set || {};
      const words = String(pb.text || "").trim() || (files.length ? FILES_ONLY : "");
      if (!words) throw new Fail(400, "no-text", "a message needs text");
      // what it carries goes with it to the driver, through the line too: the settings chosen for the session and its files
      const text = wrap(words, { ...(Object.keys(set).length ? { set } : {}), ...(files.length ? { files } : {}) });
      tooLong(words);                               // its first message starts it: before any session is taken (94ba0a314)
      // One start per promise: a second POST while the first runs (a retry) waits for the same session.
      // A start that pressed nothing may be tried again; one that may have started a session keeps its
      // answer, so a retry never starts a second one.
      const pd = pending.get(given);
      // the line may have started this promise while its message was being read: then the message goes to that
      // session — never a second start. (A start of this route's own, pd.start, keeps its de-duplication below.)
      // A start the account's limit refused made its session all the same (`session`, never `id`: find() would send a
      // retry of its own message into it — and never turns.keep, which turns every message waiting for the promise into
      // a send to it, a retry of the start's own words in another envelope too: the fifth reader). A LATER message (other
      // words) goes to that session: through the line, under the promise — where a message sent again is the same item,
      // and the line sends it on to the session (lineStart's refusedTo) — or at once for a sender that cannot follow a
      // line (`queue: false`), as to any session. A retry of its own words gets the start's answer below, never typed
      // twice (DGO-3091)
      const later = !!(pd.failed && pd.session && !sameSaid(pd.text, text));
      if (later && pb.queue !== false) {
        const { place, qid } = turns.enqueue("new", given, text, ownerOf(pb));
        return [202, { accepted: true, queued: true, queue: place, qid, id: given, note: queuedNote(place) }];
      }
      const to = pd.id && !pd.start ? pd.id : later ? pd.session : null;
      if (to) {
        let started = records().get(to);
        if (!started) { await new Promise((r) => setTimeout(r, 500)); started = records().get(to); }
        if (!started) throw new Fail(409, "not-sent", `${given} has just started as ${to}, not shown by the app yet: nothing was sent — send again in a moment`);
        const [status, answer] = await takeMessage(started, pb);
        return [status, { ...answer, id: started.sessionId }];
      }
      // A start that may have been delivered answers only a retry of its OWN message with its code: «not-confirmed» is
      // «typed, not seen yet», and a later message was typed nowhere. Said as what it is — nothing was sent, the
      // promise has no session to give it — so its sender looks for the session or starts one (DGO-2613: the group's
      // relay took four hours of the owner's messages as delivered to a promise whose start had ended «not-confirmed»)
      // (its own words in another envelope — files sent again, new receipts — are its own: the fifth reader)
      if (pd.failed && !sameSaid(pd.text, text)) {
        throw new Fail(409, "no-session", `${given}'s start ended «${pd.failed}» and may have been delivered, so this ` +
                       "later message was not sent — find the session it may have become, or start a new one");
      }
      // a model the app marks disabled — the promise's own, named before the mark, or none named and the DGO's own:
      // said now, with the hand busy or at the cap too — never «queued» first and learned from the line (the reader).
      // Before the promise's earlier end is forgotten: this answer is its sender's, and the read keeps what it said
      if (!pd.start) refuseModelOff(setOf(text));
      // …and a sign-in the app already refused a conversation on (DGO-3526): said now, never queued for the line to learn
      if (!pd.start) { const stale = staleFail(); if (stale) throw stale; }
      delete pd.unsent; delete pd.endedAt;              // an earlier start that sent nothing is not this message's answer
      // at the cap, or a message of it already waits (it goes after it; a retry of the same keeps its place and id).
      // A start that may have been delivered keeps its answer in pd.start: a later message gets that answer. A sender
      // that cannot follow a line (`queue: false`) is never queued: it starts now, counted — unless a message of this
      // promise waits, which goes first (429 «at-cap»).
      if (!pd.start && pb.queue === false && turns.place(given)) {
        throw new Fail(429, "at-cap", `a message of ${given} waits in the line: nothing was sent — send again when it is in`);
      }
      // While another drive runs it waits there too (its own start, under way, is pd.start: a retry awaits that).
      // Memory critical, a start it would type now waits for the app's pulse first (pulseAnswer, DGO-3982)
      if (!pd.start && pb.queue !== false && !turns.place(given) && !driving && turns.allows(ownerOf(pb))) await pulseAnswer();
      if (!pd.start && pb.queue !== false && (turns.place(given) || driving || !turns.allows(ownerOf(pb), "new"))) {
        if (!turns.place(given)) pd.text = text;        // the message that will start it (a later one waits behind)
        const { place, qid } = turns.enqueue("new", given, text, ownerOf(pb));
        return [202, { accepted: true, queued: true, queue: place, qid, id: given, note: queuedNote(place, false, true) }];
      }
      // what became of it is written beside the line too (a day): after a restart the promise still reads as the
      // session it became, or — a start that may have been delivered — as that, never started a second time
      if (!pd.start) pd.text = text;
      if (!pd.start && ownerOf(pb)) pd.owner = true;    // a late session adopted for it is his too (adoptLate)
      // typed on the New page and never sent (leftOnNewPage): the promise stays unstarted and its message goes into the
      // line, which types the same words there again — never for a sender that cannot follow a line (`queue: false`)
      const again = (e) => leftOnNewPage(e) && pb.queue !== false;
      if (!pd.start) pd.began = Date.now();
      if (!pd.start) pd.start = startSession(text, ownerOf(pb)).then((id) => { pd.id = id; turns.keep(given, id); return id; }, (e) => {
        if (UNSENT.has(e.code) || again(e)) pd.start = null;
        else { pd.failed = e.code || "unknown"; pd.why = e.message; pd.endedAt = Date.now(); turns.noteFailed(given, "direct", pd.failed, true, text); }
        // refused for the limit: its session is real (DGO-3091) — never its `id`, never turns.keep (the route above says why)
        if (e.session) { pd.session = e.session; if (e.resets_ms) pd.resets_ms = e.resets_ms; }
        throw e;
      });
      try { return [202, { accepted: true, queue: 0, id: await pd.start }]; }
      catch (e) {
        if (!again(e) || pd.failed) throw e;
        if (!turns.place(given)) pd.text = text;        // the message that will start it (a later one waits behind)
        // (`left` only for the words that start typed: another message that awaited the same start was typed nowhere)
        const { place, qid } = turns.enqueue("new", given, text, ownerOf(pb), false, sameSaid(pd.text, text) && { since: pd.began, late: !!e.late });
        return [202, { accepted: true, queued: true, queue: place, qid, id: given, note: leftNote(place) }];
      }
    }
    // read before it started: whether its start is under way, or why a start that may have sent ended (a caller that
    // lost its own record of it — Azaria's door after a restart — learns here what became of its message, DGO-2044)
    if (!verb && req.method === "GET") {
      const pd = pending.get(given);
      // a promise waiting in the line IS starting — the line starts it by itself: a reader that took «not starting»
      // for «never sent» (Azaria's door, ui.mjs) would tell the person the message was lost and have it sent twice.
      // One whose start ended (it may have been delivered) never starts again, whatever of it still waits: that is
      // its answer.
      const queue = turns.place(given), failed = pd && pd.failed;
      // a start the line gave up on having sent nothing: said while nothing of it waits or runs (`maybe` false)
      const unsent = pd && !failed && !queue && !pd.start ? pd.unsent : null;
      // …and when the line gave it up, with its words: a drop read «idle (blank)» before, its time nowhere (DGO-3670)
      const ended = (failed || unsent) && pd.endedAt ? { failed_at: new Date(pd.endedAt).toISOString() } : {};
      return { id: given, title: "", running: false, blank: true, preset: "claude-desktop", turns: 0,
               starting: !failed && !!(queue || (pd && pd.start)),
               ...(failed ? { failed, maybe: true, ...ended, ...(pd.why ? { error: pd.why } : {}) } : unsent ? { failed: unsent, maybe: false,
                   ...ended, ...(pd.unsentWhy ? { error: pd.unsentWhy } : {}),
                   ...(unsent === "account-refused" && pd.refused ? { refused: pd.refused } : {}) } : {}),
               // a start the account's limit refused: the session the app made of it, where a later message goes (DGO-3091)
               ...(failed && pd.session ? { session: pd.session } : {}),
               ...(queue && !failed ? { queued: true, queue } : {}) };
    }
    throw new Fail(409, "not-started", `${given} starts with its first message`);
  }
  const rec = hit.rec;
  const id = rec.sessionId;
  // one session read alone carries what it cost (DGO-3630) — never the list, which would read 88 transcripts
  if (!verb && req.method === "GET") return { ...summary(rec, live().get(id)), cost: costOf(rec) };
  if (verb === "messages" && req.method === "POST") return takeMessage(rec, await json(req));
  if (verb === "upload" && req.method === "POST") return takeFile(req, url, id);
  if ((verb === "model" || verb === "mode") && req.method === "POST") return setComposer(rec, verb, await json(req));
  if (verb === "messages") {
    const limit = Math.max(1, Math.min(500, Number(url.searchParams.get("limit") || 50)));
    const evs = refresh(rec).events;
    // what waits in the line for this session rides with every read (DGO-2126): a reader that lost its own record of
    // what it sent (Azaria's door after a restart) still sees «queued», and where
    const line = turns.qids(id);
    // …and the context it uses (DGO-2575): the parser was just refreshed, so the ring is there the moment it opens
    return { events: evs.slice(-limit), has_more: evs.length > limit, context: contextOf(rec),
             ...(line.length ? { line, line_places: line.map((q) => turns.placeOf(q)) } : {}) };
  }
  if (verb === "events") {
    const history = Math.max(0, Number(url.searchParams.get("history") || 0));
    const since = Number(url.searchParams.get("since") ?? -1);
    const pr = refresh(rec);
    const evs = pr.events;
    const running = summary(rec, live().get(id)).running || pr.open;
    const stream = sse(res);
    stream.send("open", { id, history: history > 0 });
    const past = since >= 0 ? evs.filter((e) => e.seq > since) : (history ? evs.slice(-history) : []);
    stream.send("snapshot", { events: past, running });
    // A follower that attaches after the turn it came for began — `dgo agent new|send -F` always does,
    // and the app may even have FINISHED a short turn by then — gets that turn from its turn.start: the
    // one this adapter delivered in the last two minutes (only a turn that began AFTER the delivery, never
    // the one before it), or else the one running.
    if (since < 0) {
      // a message of this session still in the line is not delivered yet: the turn to replay is the one it starts
      const d = turns.place(id) ? null : delivered.get(id);
      const last = past.length ? past[past.length - 1].seq : 0;
      const start = d && Date.now() - d.at < 120000
        ? evs.find((e) => e.type === "turn.start" && e.seq > d.seq)
        : (running ? evs.findLast((e) => e.type === "turn.start") : null);
      if (start) for (const e of evs) if (e.seq >= start.seq && e.seq > last) stream.send(e.type, e, e.seq);
    }
    pr.subs.add(stream.send);
    req.on("close", () => { pr.subs.delete(stream.send); stream.close(); });
    return null;
  }
  // Esc on the session's running turn, as the owner stops one (desktop/drive cancel, DGO-1684). A session waiting on
  // an approval is refused — Esc there would answer it for a person; one waiting on a question is declined (DGO-3597).
  // its own window, now (DGO-3303): {open: true|false} — through the hand, waiting for it up to 30 s (a lane that knows
  // it will be busy; the measure). The window round opens and closes them by itself too.
  if (verb === "window" && req.method === "POST") {
    const b = (await json(req)) || {};
    const j = await drive([b.open === false ? "unpop" : "popout", id], "", { ms: 30000, owner: ownerOf(b) });
    return { id, window: j.window || null, open: b.open !== false && !!j.window, closed: !!j.closed };
  }
  if (verb === "cancel" && req.method === "POST") {
    // it waits for the hand (CANCEL_WAIT_MS, before every other waiter); past that, a stop's own words. A stop of this
    // session already under way is this one
    let stop = stopping.get(id);
    if (!stop) {
      stop = pressStop("door", [id], { ms: CANCEL_WAIT_MS, first: true }).finally(() => stopping.delete(id));
      stopping.set(id, stop);
    }
    const j = await stop.catch((e) => {
      if (e.code !== "locked" || !e.held) throw e;
      throw new Fail(409, "locked", `nothing was stopped: another call drove the app for ${CANCEL_WAIT_MS / 1000} s — ` +
                     "ask the stop again");
    });
    return { id, cancelled: !!j.cancelled, ...(j.note ? { note: j.note } : {}) };
  }
  // the question it waits on (DGO-3597), read off its page: the one watchWaits read, or now. Null when it waits on none
  if (verb === "question" && req.method === "GET") {
    const st = live().get(id), w = waitOf(id, st);
    if (!st || st.status !== "waiting" || st.waitingFor !== QUESTION) return { id, waiting_for: (st && st.status === "waiting" && st.waitingFor) || null, question: null };
    if (w && w.read) return { id, waiting_for: QUESTION, question: w.question };
    const j = await drive(["question", id], "", { ms: 30000 });
    if (w) Object.assign(w, { question: j.question || null, read: true });
    return { id, waiting_for: QUESTION, question: j.question || null };
  }
  // …answered with one of its options, by its label, as a person answers it on the app's card: {option}. Never an
  // approval — the driver refuses one, re-reading what the session waits on before every press
  if (verb === "answer" && req.method === "POST") {
    const b = (await json(req)) || {};
    if (typeof b.option !== "string" || !b.option.trim()) throw new Fail(400, "no-option", "which option: {\"option\": \"<its label>\"}");
    const j = await drive(["answer", id], JSON.stringify({ option: b.option.trim() }), { ms: CANCEL_WAIT_MS, first: true, owner: ownerOf(b) });
    const w = waitOf(id, live().get(id)) || waits.get(id);
    if (w) Object.assign(w, { tried: true, done: true, outcome: `נענתה מהמסוף: «${j.option}».`, outcomeEn: `Answered from the console: «${j.option}».` });
    console.error(`[bina-claude] ${id}'s question was answered «${j.option}» through the door`);
    return { id, answered: true, option: j.option };
  }
  if (verb === "commands") return { commands: [] };
  if (verb === "goal") return { goal: null };
  if (verb === "subagents") return { subagents: [] };
  throw notHere(verb || req.method);
}

// The entry point (entrypoint.sh runs `node /opt/bina-claude/adapter/server.mjs`, and restarts it if it
// ever stops): the token, the order on the volume, the alarm's clock, then the contract's door.
function main() {
  fs.mkdirSync(STATE, { recursive: true });
  TOKEN = fs.readFileSync(TOKEN_FILE, "utf8").trim();
  confirming.recover();   // DGO-3303: what a restart cut while it was confirmed — «may have been delivered»
  turns.start();   // the line (turn-queue.mjs): starts a waiting turn when one ends
  setInterval(reapIdle, Math.max(1000, Number(process.env.BINA_CLAUDE_REAP_MS ?? 300000) || 300000)).unref();   // the cap of live sessions (DGO-2620)
  // the warm pool's round (DGO-3349): retire, find a priming's session, prime one more when the office is quiet
  if (pool) setInterval(() => { poolRound().catch(() => {}); }, Math.max(200, Number(process.env.BINA_CLAUDE_POOL_ROUND_MS ?? 60000) || 60000)).unref();
  // sessions' own windows (DGO-3303): opened for the hot ones, closed for the idle ones, in the room there is
  if (WINDOWS_MOST) setInterval(() => { windowRound().catch(() => {}); }, Math.max(200, Number(process.env.BINA_CLAUDE_WINDOW_ROUND_MS ?? 30000) || 30000)).unref();
  // the DGO's model and level read with nobody asking too: Claude's own settings hold the level for what this door does
  // not open (settings-effort.mjs), and a change of it in Azaria must reach them with no session started here (DGO-3976)
  if (OFFICE_MODEL_URL && OFFICE_MODEL_URL !== "off") {
    const read = () => { officeModel().catch((e) => console.error(`[bina-claude] the DGO's settings: ${e.message}`)); };
    read(); setInterval(read, OFFICE_MODEL_EVERY_MS).unref();
  }
  setTimeout(askDead, 5000).unref();               // the dead live files, and whether the hand-off has its session
  setInterval(askDead, 60 * 1000).unref();
  // what the transcripts spent, for a session's share of the plan (DGO-3630)
  if (COST_EVERY_MS > 0) { setTimeout(costTick, 1000).unref(); setInterval(costTick, COST_EVERY_MS).unref(); }
  // the transcripts' writes, for whose uncommitted work nobody carries (DGO-3671)
  if (WRITES_EVERY_MS > 0) { setTimeout(writesTick, 2000).unref(); setInterval(writesTick, WRITES_EVERY_MS).unref(); }
  // the turns that stopped moving (DGO-3169): named, not counted, cancelled past their limit
  const hungEvery = Number(process.env.BINA_CLAUDE_HUNG_EVERY_MS) || 60000;   // tests: short
  setTimeout(watchHung, Math.min(hungEvery, 10000)).unref();
  setInterval(() => { try { watchHung(); } catch (e) { console.error(`[bina-claude] the hung-turn watch failed: ${e.message}`); } }, hungEvery).unref();
  // …and the turns that wait on a person (DGO-3597): a question read, answered at its limit; every long wait told
  if (process.env.BINA_CLAUDE_WAIT_WATCH !== "off") {
    setInterval(() => { try { watchWaits(); } catch (e) { console.error(`[bina-claude] the waiting-turn watch failed: ${e.message}`); } }, hungEvery).unref();
  }
  // the waker, half a round after the reaper: a cut session is the longest idle, the one the reaper ends first (DGO-2887)
  if (process.env.BINA_CLAUDE_WAKE_CUT !== "off") {
    setTimeout(() => setInterval(wakeCut, 5 * 60 * 1000).unref(), 150 * 1000).unref();
  }
  // the stops' round, between the waker's: a cut the waker wakes is no longer stopped by the next round (DGO-3646)
  if (process.env.BINA_CLAUDE_STOPS !== "off") {
    setTimeout(() => { stopsRound(); setInterval(stopsRound, 5 * 60 * 1000).unref(); }, 270 * 1000).unref();
  }
  console.error(`[bina-claude] at most ${MAX_SESSIONS || "any number of"} live session(s) (BINA_CLAUDE_MAX_SESSIONS)`);
  console.error(`[bina-claude] at most ${MAX_TURNS || "any number of"} workers' turn(s) at once (BINA_CLAUDE_MAX_TURNS) — ` +
                `the owner's never wait; below ${MIN_MB} MB free a worker's yields to his; a turn with no step for ` +
                `${HUNG_MS / 60000} min is hung${HUNG_CANCEL_MS ? `, cancelled at ${HUNG_CANCEL_MS / 60000}` : ""}; ${turns.length()} waiting`);
  // DGO-1430's alarm (alarmTick) is NOT started: the sign-in watch above (signin-watch.mjs, DGO-1684) is the one
  // alarm. Both posted `source: bina-claude` at level error, so every sign-out rang the phone and the group twice,
  // and this one also spoke on a fresh office that was never signed in (the release that took both lines,
  // DGO-969). Its pure step (alarmStep) stays, tested by test_signout.mjs.

  // a kept connection lives 65 s, not node's 5: a caller that asks every few seconds sent its next request into one this
  // door was just closing — «fetch failed», ECONNRESET, on a machine at a load of 100 (DGO-3360)
  http.createServer({ keepAliveTimeout: 65000 }, async (req, res) => {
    const url = new URL(req.url, "http://adapter");
    try {
      const out = await route(req, res, url);
      if (out === null) return;   // a stream owns the response
      const [status, body] = Array.isArray(out) ? out : [200, out];
      res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
      res.end(JSON.stringify(body));
    } catch (e) {
      const status = e instanceof Fail ? e.status : 500;
      if (!res.headersSent) res.writeHead(status, { "content-type": "application/json; charset=utf-8" });
      // a send the account's limit refused says when its window resets, and the session that took it — as `id` too,
      // the field a message's answer names its session by (עזריה's openApp reads it; the third reader) (DGO-3091)
      res.end(JSON.stringify({ error: e.message || String(e), code: e.code || "internal",
                               ...(e.resets_ms ? { resets_ms: e.resets_ms } : {}), ...(e.session ? { session: e.session, id: e.session } : {}),
                               // the code Anthropic refused the account's token with (DGO-3572), for the screen's words
                               ...(e.refused ? { refused: e.refused } : {}),
                               // the pool's session a refused start touched (94ba0a314): named, never its `id`
                               ...(e.touched ? { touched: e.touched } : {}) }));
    }
  }).listen(PORT, "0.0.0.0", () => console.log(`[bina-claude] agent.v1 over the Claude desktop app on :${PORT} · ${DESKTOP}`));
}

// Imported — by test_signout.mjs — this file offers only its pure decision and starts nothing.
if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) main();
