// How many turns the office's Claude runs at once (DGO-2126). On 2026-11-20 09:17Z the HP starved: one manager's
// lanes ran TEN turns at once in its Claude Desktop — 3.5 of 5 GiB, load 92 on 6 CPUs, 133 MB free, swap full
// (issues/the-hps-claude-desktop-keeps-a-claude-process-per-request-and-starves-the-hp.yaml). Asking every manager to
// remember a number failed twice, and agent.v1 cannot reach a desktop turn once it runs, so the cap holds where turns
// START through this adapter: a turn asked for while N run — a new session's first message, or a message to a session
// that is idle — waits in a line here, the sender is told so (`queued`, its place, and `qid`, the line's id for it),
// and the line starts it when a turn ends. N is the office's: BINA_CLAUDE_MAX_TURNS, DEFAULT_CAP (8) when it says
// nothing, 0 for no cap.
//
// The line is on disk (one JSON file in the adapter's state): an adapter restart keeps it — and beside it, for a day,
// what became of what left it: the session each promise it started became, and what it gave up on (by qid), so a
// sender that asks after a deploy still learns. A turn is marked SENT on disk before its start leaves, so a restart in
// the middle of one never starts it again: it is reported «may have been delivered» instead (a drive goes on inside
// the app's container after the adapter dies). A start that pressed nothing stays in line and is tried again — 3 s,
// doubling, at most a minute apart — and never holds the line behind it; the app being away or another drive clears
// by itself, so such a start is never dropped for that — only by the line's age limit (DEFAULT_MAX_AGE_MIN), as anything
// that waited too long, unless its sender asked to keep it. One refused for the owner's own work in the app (a draft in that box,
// another page up) is given up after OWNER_TRIES, reported «not sent»: trying it again pulls his screen. A start that
// may have been delivered leaves the line and is reported to its sender, never sent twice — but one whose text the app
// took and never sent (`resumes`, below) stays, and the same words are typed again a few times. What the line does not do:
// stop a turn that runs, or hold a turn started on the app's own screen (the owner's typing, a session's own side
// sessions) — those are counted, never queued.
//
// THE CAP IS THE WORKERS' (DGO-3169, the owner's msg 4004: «לא אמור להיות תור … רק סשנים שעזריה בקבוצה מריץ לאורך
// זמן»). A turn the owner asks for — his console's Claude chat (agent.v1 `lane: "owner"`), his group (`lane: "group"`)
// — never waits for the cap: measured 2026-12-10, his new chat said «בתור ל-Claude · מקום 2» while 6 turns ran of 4.
// His turns are not counted either (`own`: who asked for a session's last turn, kept on disk a day), so N bounds only
// the long-running workers. What the cap was for, the HP's memory, is kept by the floor (`room`): below it a worker's
// turn waits in the line, never his.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

// the office's number when BINA_CLAUDE_MAX_TURNS says nothing usable: the one docker-compose.yml sets and every copy
// runs (8 — the desk's four lanes, its answerer, the Shabbat manager and a spare, DGO-2623), so the code, app.json's
// `limits.concurrency` and the compose file say one number (DGO-3341: they said 4, 4 and 8, and 8 ran)
export const DEFAULT_CAP = 8;
// A start refused for the owner's own work in the app — a draft in that session's box, another page up — is given up
// after this many tries, reported «not sent»: each try follows the session's link and reads its box, which would
// pull the owner's screen about every minute for as long as he works.
export const OWNER_TRIES = 2;

// BINA_CLAUDE_MAX_TURNS → the cap: a whole number 0…64 (0 = no cap); nothing or anything else → the default, said once.
export function capOf(raw, log = () => {}) {
  if (raw === undefined || raw === null || String(raw).trim() === "") return DEFAULT_CAP;
  const s = String(raw).trim();
  if (/^[0-9]{1,2}$/.test(s) && Number(s) <= 64) return Number(s);
  log(`[bina-claude] BINA_CLAUDE_MAX_TURNS=${JSON.stringify(raw)} is not a whole number 0–64: the cap is ${DEFAULT_CAP}`);
  return DEFAULT_CAP;
}

// Whether a NEW turn may start now. `active` counts the workers' turns that run (the owner's and hung ones are not
// counted: server.mjs); `queued` the waiting turns that could start now: one of those is never jumped — a free slot
// belongs to the turn that has waited longest.
// THE OWNER'S TURN NEVER WAITS (`owner`, DGO-3169): his group's (agent.v1 `lane: "group"`, DGO-3141 — measured
// 2026-12-09 20:16Z: his «/sonnet היי» 6th of 8 behind workers) and his console's (`lane: "owner"`) start whatever
// the count. DGO-3141 let them one over the cap; msg 4004 says no limit for him at all.
export function mayStart({ cap, active, queued, owner = false }) {
  if (!cap || owner) return true;
  return queued === 0 && active < cap;
}

// When a start that pressed nothing is tried again: 3 s, 6 s, 12 s … at most a minute after its last try.
export const backoff = (tries) => Math.min(60000, 3000 * 2 ** Math.max(0, tries - 1));

// NOTHING WAITS IN THE LINE FOR HOURS (DGO-3159, the owner's msg 3980: «אתה שולח הודעות לסשנים לא נכונים»). Measured
// 2026-12-10 02:55: 13 items waited, the oldest 499 min — messages to sessions that had moved on or been ended for
// memory, and lane starts that never began. Delivered that late, a message reaches a session that no longer needs it:
// the wrong session. An item older than the line's limit leaves it, never driven, and its sender is told «stale» —
// nothing was sent. BINA_CLAUDE_LINE_MAX_AGE_MIN: whole minutes (30), «0» keeps everything as before.
// A WORKER'S START IS NOT A LATE MESSAGE (DGO-3670). Measured 2026-12-18 on the HP: the desk's worker for DGO-3642
// (`pending-53002f31`, #3 in line) was dropped «stale» at 02:28:56Z because four workers' turns ran past 30 min — nine
// starts that day — and the desk's promise named a worker that would never run. A start makes a new session: late, it
// reaches no session that moved on. So the time a worker's start (`new`, not the owner's: his never wait) waits only
// for room — the cap full, or the memory floor — is not counted (`capped`, kept on the item and on disk); the limit
// takes only a start that could have gone and did not. A message to a session keeps the short limit (DGO-3159), and
// one that was a promise's later word keeps the wait it had as one when its start makes it a session's message.
export const DEFAULT_MAX_AGE_MIN = 30;
export function maxAgeOf(raw, log = () => {}) {
  const v = raw === undefined || raw === null ? "" : String(raw).trim();
  if (v === "") return DEFAULT_MAX_AGE_MIN * 60000;
  if (/^\d{1,5}$/.test(v)) return Number(v) * 60000;
  log(`[bina-claude] BINA_CLAUDE_LINE_MAX_AGE_MIN=${JSON.stringify(v)} is not whole minutes: ${DEFAULT_MAX_AGE_MIN} it is`);
  return DEFAULT_MAX_AGE_MIN * 60000;
}

// The line. `start(item)` starts one turn (it throws what the driver threw); `retryable(error)` says a failure pressed
// nothing (the item stays, backed off — unless `owners(error)`: the owner's own work refused it, given up after
// OWNER_TRIES); one that `resumes(error, item)` names stays too (below); any other failure may have been delivered, so
// the item leaves the line — never sent twice — and
// `failed(item, error)` records it for its sender. `active()` counts the turns that run now, `ready(item)` says
// whether this one can start now (a message to a session still in its own turn cannot), and `blocked()` is told when
// turns wait at the cap, or none of them can start. The first item that is ready and not backed off goes — never ahead
// of an earlier one for its own session — so one item never holds the others behind it, and one session's messages
// keep their order. Nothing is read before the first use: importing the adapter touches no file.
// `held(error)`: the refusal was only another drive of this same adapter holding the hand — it pressed nothing and
// ends by itself, so the item is neither backed off nor counted; the next look tries again (the adapter also looks the
// moment a drive ends). Backed off, such an item lost every race to the senders that reach the hand directly: msg 2243's
// test waited eight tries (minutes) behind back-to-back drives.
// `room()`: whether the machine has the memory for a worker's turn now (DGO-3169) — the owner's never asks it.
// `starts(item)`: whether a `new` item still starts a session — only then is its wait for room not counted (DGO-3670).
// A later word of a promise whose start the account's limit refused goes into the session that start made (server.mjs
// refusedTo): a message to a session, under the short limit (the second reader).
// `resumes(error, item)`: the failure typed the item's text into a box of the app and never sent it, and the same item
// may go into that same box again (server.mjs `resumes`, leftOnNewPage, says which): it stays in line, backed off
// (leftBackoff), up to LEFT_TRIES typings in all — and is then given up as any failure that is not retried. Counted
// apart (`left`; `leftAt`: when its text was first left; `leftSince`: when that typing began), so its starter can look
// for what became of that text before it types again. On the HP, 2026-12-22 16:41Z – 12-23 11:11Z: 42 starts refused,
// 36 of them with the text typed and one of twelve different steps after it not done in the drive's time — each the
// end of its message (DGO-3982).
// Each such try drives the app's screen for a whole call (up to 200 s) and holds the hand from every other sender, so
// they are few, and further apart than a try that pressed nothing: 10 s, doubling, at most two minutes — six typings
// reach across the stalls measured (tens of seconds to minutes), inside the line's age limit while the hand is free for
// each (the second reader: twelve a start, 3 s apart at first, was the hand for 30 of 38 minutes).
// BINA_CLAUDE_LEFT_TRIES: «1» types nothing again.
// One that waits past the age limit is given back as what it is — typed and never sent — never «stale: nothing sent».
// A START WAITS FOR THE APP WHILE MEMORY IS CRITICAL (DGO-3982). On the HP 2026-12-24 23:00–03:03Z not one start began
// from the line in four hours: each was typed 5–6 times, ~4–5 min apart, into an app the tree's own pulse refused at
// the model step («the app answered one call only after 0.9 s — nothing else was asked of it»), or given back by the
// age limit after one typing because it had waited 28 min behind the line's other drives. So:
// - `appWait()` (server.mjs: the machine or the app's container critical, and the tree's pulse not answered) says why
//   no start may be typed now: none is — each waits in the line, the other items go — and `allows(owner, "new")` sends
//   a direct start into the line too, the owner's as well;
// - `critical()`: while it holds, a start's whole time is a wait for room (DGO-3670's rule) — its own typing and its
//   back-off too, they are the app's slowness — and a typing that ended with no verdict about the page (`late`: the
//   drive's late end, which left what it reached) is not counted against LEFT_TRIES;
// - with memory fine, the time the line's own drive of ANOTHER item takes is not counted either: no start could go.
// Both have a ceiling (the second reader: swap may stay full long after the pressure, and a start must not wait, or be
// typed again, for ever): CRIT_HOLD_MS of time credited ONLY because memory was critical (`critHeld`), and LEFT_TRIES
// typings that ended late — past those, the time counts and the typings count, as with memory fine.
export const CRIT_HOLD_MS = 4 * 3600000;
export const LEFT_TRIES = ((n) => (n > 0 ? Math.floor(n) : 6))(Number(process.env.BINA_CLAUDE_LEFT_TRIES));
// BINA_CLAUDE_LEFT_AGAIN_MS: the first gap (10 s; tests: short) — each next one twice the last, at most twelve of it
const LEFT_AGAIN_MS = ((n) => (n > 0 ? n : 10000))(Number(process.env.BINA_CLAUDE_LEFT_AGAIN_MS));
export const leftBackoff = (tries) => Math.min(12 * LEFT_AGAIN_MS, LEFT_AGAIN_MS * 2 ** Math.max(0, tries - 1));
export function createTurnQueue({ file, cap, active, start, retryable = () => false, owners = () => false, held = () => false,
                                  failed = () => {}, ready = () => true, blocked = () => {}, room = () => true,
                                  starts = () => true, resumes = () => false, critical = () => false, appWait = () => null,
                                  log = console.error, every = 3000, now = () => Date.now(), maxAge = 0 }) {
  let items = null;            // read from disk on first use
  let kept = {};               // promise (pending id) → { id: the session the line started it as, at }
  let gone = [];               // [{ target, qid, code, maybe, at }]: what the line gave up on
  let mine = {};               // app session → when the owner asked for its last turn (`own`): not counted, never yields
  let busy = false;
  let timer = null;
  let looked = null;           // when the line last looked at room (capacity waits are counted between two looks)
  let cappedSaved = 0;         // when the capacity waits were last written: once a minute at most while they grow
  let waitSaid = -Infinity;    // when the starts that wait for the app were last said: once a minute at most
  let heldSaid = -Infinity;    // …and those that wait behind the start holding the New page
  const DAY = 86400000;
  const LOOK_GAP = 60000;      // a gap between two looks longer than this is not known to have been a wait at the cap

  function save(next = items) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const tmp = `${file}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify({ v: 1, items: next, kept, failed: gone, owner: mine }), { mode: 0o600 });
    fs.renameSync(tmp, file);
  }
  function prune() {
    const t = now();
    for (const [k, v] of Object.entries(kept)) if (!v || t - v.at > DAY) delete kept[k];
    for (const [k, at] of Object.entries(mine)) if (!(t - at < DAY)) delete mine[k];
    gone = gone.filter((x) => t - x.at < DAY).slice(-2000);   // a pruned one would read as «sent»: keep a day's worth
  }
  const trySave = () => { try { save(); } catch (e) { log(`[bina-claude] the line could not be written (${e.code || e.message})`); } };
  const report = (item, code, why) => {
    try { failed(item, Object.assign(new Error(why), { code })); } catch (e) { log(`[bina-claude] a failure of the line could not be recorded: ${e.message}`); }
  };

  // A start that was under way when the adapter stopped may have been delivered: never started again, reported.
  function load() {
    if (items) return items;
    let raw = null;
    try { raw = JSON.parse(fs.readFileSync(file, "utf8")); }
    catch (e) {
      if (e.code !== "ENOENT") {
        // never written over: what it held (waiting turns, the day's outcomes) stays beside it for a person to read
        const aside = `${file}.unreadable-${now()}`;
        try { fs.renameSync(file, aside); } catch { /* the line starts empty all the same */ }
        log(`[bina-claude] the line on disk could not be read (${e.code || e.message}): kept as ${path.basename(aside)}; it starts empty`);
      }
    }
    const all = raw && Array.isArray(raw.items)
      ? raw.items.filter((i) => i && i.qid && i.kind && i.target && typeof i.text === "string") : [];
    kept = raw && raw.kept && typeof raw.kept === "object" && !Array.isArray(raw.kept) ? raw.kept : {};
    gone = raw && Array.isArray(raw.failed) ? raw.failed.filter((x) => x && x.target && x.qid && x.code && x.at) : [];
    mine = raw && raw.owner && typeof raw.owner === "object" && !Array.isArray(raw.owner) ? raw.owner : {};
    for (const i of all) if (i.group) { i.owner = true; delete i.group; }   // the group's mark before DGO-3169: his
    prune();
    const lost = all.filter((i) => i.sent);
    items = all.filter((i) => !i.sent);
    for (const i of lost) {
      log(`[bina-claude] ${i.kind} ${i.target} was being started when the adapter stopped: it may have been delivered — not started again`);
      report(i, "unknown", "the adapter stopped while it was being started: it may have been delivered");
    }
    if (lost.length) trySave();
    return items;
  }

  // `kind` "new": the first message of a session promised under `target` (a pending id); "send": a message to the
  // app's session `target`. The same words for the same target while they still wait are one message (a retry whose
  // answer never came back, or the same message sent again by someone who could not see it waits): its place and id.
  // The line is written BEFORE the answer says «queued»: a write that fails queues nothing (the caller sees why).
  // `owner`: the owner asked for it (mayStart) — it goes before the workers' turns, and the cap never holds it: it
  // waits only for the hand or its own session.
  // → { place, qid }
  // `keep`: its sender says it waits as long as it takes (a wake): the age limit passes it by (dropStale).
  // `left`: its text was already typed into the app and left there by a start made outside the line, which hands it
  // over (server.mjs): counted as the line's own first such try, and tried again after the first back-off. `{ since,
  // said }`: when that start began (`leftSince`: what the app made before it is never this start's), and what its
  // caller said (`leftSaid`, on disk: the same start asked again is found by it after a restart too — leftOf).
  // `{ said, typed: false }`: nothing typed yet — only what its caller said, for the day the line types and leaves it
  function enqueue(kind, target, text, owner = false, keep = false, left = false) {
    load();
    const t = now();
    let i = items.findIndex((x) => x.kind === kind && x.target === target && x.text === text);
    if (i < 0) {
      const next = [...items, { qid: crypto.randomUUID(), kind, target, text, at: t, ...(owner ? { owner: true } : {}),
                                ...(keep ? { keep: true } : {}),
                                ...(left && left.typed !== false
                                  ? { left: 1, leftAt: t, leftSince: Number(left.since) || t, after: t + leftBackoff(1),
                                      ...(left.late && critical() ? { lateLeft: 1 } : {}) } : {}),
                                ...(left && typeof left.said === "string" ? { leftSaid: left.said } : {}) }];
      save(next);
      items = next;
      i = items.length - 1;
      log(`[bina-claude] queued: ${kind} ${target} — ${active()} turn(s) run, the cap is ${cap}; ${items.length} waiting`);
    }
    return { place: i + 1, qid: items[i].qid };
  }
  const place = (target) => { const i = load().findIndex((x) => x.target === target); return i < 0 ? 0 : i + 1; };
  const count = (target) => load().filter((x) => x.target === target).length;
  const qids = (target) => load().filter((x) => x.target === target).map((x) => x.qid);
  const placeOf = (qid) => { const i = load().findIndex((x) => x.qid === qid); return i < 0 ? 0 : i + 1; };
  // the promise of a start whose text was typed and left, by what its caller said — waiting, or being typed right now
  const leftOf = (said) => {
    const x = typeof said === "string" ? load().find((i) => i.kind === "new" && i.left && i.leftSaid === said) : null;
    return x ? x.target : null;
  };
  // A promise the line kept: the session it became is kept for a day, and what still waits for it goes to that
  // session from now on — on disk, in one write, so a restart never starts a second session from it.
  function keep(promise, session) {
    load();
    kept[promise] = { id: session, at: now() };
    for (const x of items) {
      if (x.target !== promise) continue;
      x.kind = "send"; x.target = session;
      delete x.left; delete x.leftAt; delete x.leftSince; delete x.leftSaid;   // a message to a session was typed nowhere
    }
    trySave();
  }
  const keptOf = (promise) => { load(); const k = kept[promise]; return k && now() - k.at < DAY ? k.id : null; };
  // every promise the line knows — waiting, kept, or given up on (a day): its reader finds one by its first hex too
  // (DGO-3670: the desk wrote `pending-53002f31`, and the door answered «no session»)
  const promises = () => {
    load();
    const all = [...items.map((x) => x.target), ...Object.keys(kept), ...gone.map((x) => x.target)];
    return [...new Set(all.filter((x) => String(x).startsWith("pending-")))];
  };
  const promiseOf = (session) => {
    load();
    for (const [k, v] of Object.entries(kept)) if (v.id === session && now() - v.at < DAY) return k;
    return null;
  };
  // What the line gave up on, by the target it was for (a session, or a promise it never started) and its qid.
  // `typed`: the words a promise's start typed, kept with its failure (a day, like the line's own words): a start that
  // may have been delivered can still be matched to the session it made after the adapter restarts (msg 2177)
  function noteFailed(target, qid, code, maybe, typed) {
    load();
    gone.push({ target, qid, code, maybe: !!maybe, at: now(), ...(typeof typed === "string" && maybe ? { typed } : {}) });
    prune();
    trySave();
  }
  const failedFor = (target) => { load(); const t = now(); return gone.filter((x) => x.target === target && t - x.at < DAY).map(({ qid, code, maybe, at }) => ({ qid, code, maybe, at })); };
  // the words a promise's start typed, when it may have been delivered (never part of what a reader is told)
  const typedFor = (target) => { load(); const t = now(); const x = gone.find((g) => g.target === target && g.maybe && typeof g.typed === "string" && t - g.at < DAY); return x ? x.typed : null; };
  // Who asked for a session's last turn (DGO-3169): set by each delivery — the owner's makes the turn his, anyone
  // else's a worker's again — and kept on disk a day, so a restart never counts his running turn, or lets it yield.
  function own(session, owner) {
    load();
    if (!owner && !Object.hasOwn(mine, session)) return;
    if (owner) mine[session] = now(); else delete mine[session];
    trySave();
  }
  const owned = (session) => { load(); return Object.hasOwn(mine, session) && now() - mine[session] < DAY; };
  // What could start now, in order: an item ready and not backed off, and never ahead of an earlier one for its own
  // session (or promise) — one session's messages go in the order they came. One backed off, or one whose session is
  // in its own turn, lets the others pass — and a newcomer too. The owner's turns come first (mayStart), each still
  // after an earlier one of its own session.
  function startable() {
    const t = now(), held = new Set(), out = [];
    for (const x of load()) {
      if (!held.has(x.target) && !(x.after > t) && ready(x)) out.push(x);
      held.add(x.target);
    }
    return [...out.filter((x) => x.owner), ...out.filter((x) => !x.owner)];
  }
  // the owner's newcomer never waits for the count or the memory; a worker's waits for both, and for every turn that
  // could start now. A START (`kind` "new") waits while the app cannot take one (appWait, DGO-3982) — the owner's too:
  // typed now, it would only be refused at the model step and given back
  // (the app is asked only for a start that would go but for it)
  const allows = (owner = false, kind = null) =>
    (owner || (room() && mayStart({ cap, active: cap ? active() : 0, queued: cap ? startable().length : 0 }))) &&
    !(kind === "new" && (holderOf() || appWait()));
  const isStart = (x) => x.kind === "new" && starts(x);
  // THE NEW PAGE IS HELD by a start whose text was typed there and left (`left`, DGO-3982 — the drive's session,
  // 2026-12-24 04:29Z: 16 of 16 reads of the night found the New page's box holding ANOTHER start of this door, and a
  // link fills only an empty box, so no start put its own text in; two starts left each other's text there by turns).
  // While it waits in the line no other start is typed: it goes first (its own back-off stands), the others once it
  // ends — the owner's too, whose start would only find the box taken — and a direct start goes into the line
  // (`allows(…, "new")`). Messages to sessions go meanwhile. The others' wait is the page's: not counted against the
  // age limit, as the hand's is not.
  const holderOf = () => load().find((x) => isStart(x) && x.left) || null;
  // typings a start had that count against LEFT_TRIES: not those that ended with no verdict under critical memory
  const counted = (x) => (x.left || 0) - (x.lateLeft || 0);

  // The time a worker's start waited only for room (DGO-3670): between the last look and this one, while the cap was
  // full or the machine below its floor, each worker's start not backed off and not being started waited for nothing
  // else. Kept on the item (`capped`), written with the line's next write or once a minute while it grows: a restart
  // loses a minute of it at most. A gap longer than LOOK_GAP (the adapter was down) is not known to have been such a wait.
  // Two more waits are room's (DGO-3982): `hand` — the line's own drive of another item is under way, and no start
  // could go, the owner's neither — and `crit` — the machine or the app's container is critical, and every start's
  // time is the app's: being typed, backed off between two typings, waiting for its pulse.
  function countCapped(t, { full = false, hand = false, crit = false, page = null } = {}) {
    const gap = looked === null ? 0 : Math.min(LOOK_GAP, Math.max(0, t - looked));
    looked = t;
    if (!(full || hand || crit || page) || !gap) return;
    let grew = false;
    for (const x of items) {
      if (!isStart(x)) continue;
      // (`page`: the start holding the New page — what waits behind it waits for the page; it itself ages as before)
      const plain = ((full || hand) && !(x.sent || x.after > t || (!hand && x.owner))) ||
                    (!!page && x !== page && !x.sent && !(x.after > t));
      if (!plain && !crit) continue;
      x.capped = (x.capped || 0) + gap;
      if (!plain) x.critHeld = (x.critHeld || 0) + gap;   // credited for critical memory alone: CRIT_HOLD_MS at most
      grew = true;
    }
    if (grew && t - cappedSaved >= LOOK_GAP) { cappedSaved = t; trySave(); }
  }

  // What waited past the line's limit leaves it, never driven, and its sender is told «stale» (DEFAULT_MAX_AGE_MIN says
  // why) — a start whose text was typed and left (`left`) was driven, and is told that. One being started now (`sent`)
  // is the start's own, never touched here, and one its sender asked to `keep`
  // (a wake) waits as long as it takes. Age counts from enqueue, less what a worker's start waited only for room
  // (`capped`, DGO-3670): a message held behind its own session's long turn goes stale — its sender is told, and sends
  // it again if it still holds — and a start, only once it could have gone for the whole limit and did not.
  // (what critical memory alone credited counts only up to CRIT_HOLD_MS — DGO-3982)
  const credit = (x) => (x.capped || 0) - Math.max(0, (x.critHeld || 0) - CRIT_HOLD_MS);
  function dropStale() {
    if (!maxAge) return;
    const t = now(), old = items.filter((x) => !x.sent && !x.keep && t - x.at - credit(x) > maxAge);
    if (!old.length) return;
    items = items.filter((x) => !old.includes(x));
    trySave();
    const lim = Math.round(maxAge / 60000);
    for (const x of old) {
      const min = Math.round((t - x.at) / 60000), held = Math.round(credit(x) / 60000);
      if ((x.critHeld || 0) > CRIT_HOLD_MS) {
        log(`[bina-claude] ${x.kind} ${x.target}: memory was critical for ${Math.round(x.critHeld / 60000)} min of its wait — ${CRIT_HOLD_MS / 60000} at most are not counted`);
      }
      if (x.left && x.kind === "new") {                // typed and never sent (`resumes`): said as that
        log(`[bina-claude] ${x.kind} ${x.target} was typed ${x.left}× and never sent, and waited ${min} min in the line, past its ${lim}-min limit: given back to its sender`);
        report(x, "left-in-composer", `typed ${x.left}× on the app's New page and never sent: it waited ${min} min in the line (the limit is ${lim}) — its text may rest in that box`);
        continue;
      }
      log(`[bina-claude] ${x.kind} ${x.target} waited ${min} min in the line${held ? ` (${held} of them for room)` : ""}, past its ${lim}-min limit: given back to its sender, nothing sent`);
      report(x, "stale", x.kind === "new"
        ? `never started: it waited ${min} min in the line, ${held} of them for a free slot — ${min - held} min it could have started and did not (the limit is ${lim})`
        : `not sent: it waited ${min} min in the line (the limit is ${lim}) — that late it would reach a session that has moved on`);
    }
  }

  // One turn at most per tick, and never two ticks at once: a start is visible to `active()` only after it began.
  async function tick() {
    load();
    // counted at every look, as before: the count is also where a delivered turn is seen running (server.mjs) — and
    // read before the age limit, so what waited only for room is not counted against it (DGO-3670). While a start is
    // under way a slot was free — but what waits behind it waits for the hand, and is not counted either (DGO-3982:
    // 28 min of it were counted as «could have started and did not», and a start was given back after one typing).
    let running = 0, roomy = true;
    if (items.length) {
      const crit = !!critical();
      if (busy) countCapped(now(), { hand: true, crit });
      else {
        running = cap ? active() : 0;
        roomy = room();
        countCapped(now(), { full: (!!cap && running >= cap) || !roomy, page: holderOf(), crit });
      }
    } else looked = null;
    dropStale();
    if (busy || !items.length) return null;
    const hold = holderOf();                            // after the age limit: one given back holds nothing
    const stuck = () => {
      try { blocked(); } catch (e) { log(`[bina-claude] the line's blocked hook failed: ${e.message}`); }
      return null;
    };
    // A start the app cannot take now (appWait: memory critical, its pulse not answered) is not typed: it waits, and
    // the next item that is no start goes. Asked only when a start could go — his, or a worker's with room and a free
    // slot — the pulse is the app's one cheap call.
    const can = startable();
    // …and while the New page is held, only its holder is typed there — on HIS terms when his start waits behind it: a
    // worker's holder at the cap or under the floor would hold his start for as long as they last (the second reader)
    const behind = hold ? can.filter((x) => isStart(x) && x !== hold) : [];
    const forHim = !!hold && behind.some((x) => x.owner);
    const goes = (x) => isStart(x) && (!hold || x === hold) &&
      (x.owner || (x === hold && forHim) || (roomy && mayStart({ cap, active: running, queued: 0 })));
    const wait = can.some(goes) ? appWait() : null;
    if (wait && now() - waitSaid > 60000) {              // said once a minute at most: the line looks every 3 s
      waitSaid = now();
      log(`[bina-claude] ${can.filter(isStart).length} start(s) wait in the line for the app — nothing typed: ${wait}`);
    }
    if (behind.length && !wait && now() - heldSaid > 60000) {
      heldSaid = now();
      log(`[bina-claude] ${behind.length} start(s) wait behind ${hold.kind} ${hold.target}: its text was left on the app's New page (typed ${hold.left}×) — no other start is typed there until it ends`);
    }
    const [head] = can.filter((x) => !(isStart(x) && (wait || (hold && x !== hold))));
    if (!head && (wait || behind.length)) return null;  // only starts could go, and they wait: said above
    // none ready — all wait on their sessions: one may be a dead process's file — or a worker's turn at the cap, or
    // below the memory floor (the owner's come first, and wait for neither)
    if (!head || (!head.owner && !(head === hold && forHim) && (!roomy || !mayStart({ cap, active: running, queued: 0 })))) return stuck();
    const t = now();
    busy = true;
    try {
      head.sent = t;
      try { save(); } catch (e) { delete head.sent; log(`[bina-claude] the line could not be written (${e.code || e.message}): nothing started`); return null; }
      try {
        const out = await start(head);
        items = items.filter((x) => x.qid !== head.qid);
        trySave();
        log(`[bina-claude] started from the line: ${head.kind} ${head.target}; ${items.length} waiting`);
        return out;
      } catch (e) {
        let late = false;                                // a typing that ended late under critical memory (DGO-3982)
        if (retryable(e) && held(e)) {
          delete head.sent;                              // as it was: first in its session's order, ready at once
        } else if (retryable(e) && owners(e) && (head.ownerTries || 0) + 1 >= OWNER_TRIES) {
          items = items.filter((x) => x.qid !== head.qid);
          log(`[bina-claude] ${head.kind} ${head.target}: the owner works in the app (${e.code}) — given up after ${OWNER_TRIES} such refusals, nothing was sent`);
          report(head, e.code, `given up after ${OWNER_TRIES} refusals for the owner's own work — nothing was sent: ${e.message}`);
        } else if (retryable(e)) {
          delete head.sent;
          head.tries = (head.tries || 0) + 1;
          if (owners(e)) head.ownerTries = (head.ownerTries || 0) + 1;   // counted apart: another drive is not his work
          head.after = now() + backoff(head.tries);
          if (head.tries === 1 || head.tries % 10 === 0) {
            log(`[bina-claude] ${head.kind} ${head.target} pressed nothing (${e.code}); tried ${head.tries}×, again in ${backoff(head.tries) / 1000} s`);
          }
        } else if (resumes(e, head) && ((late = !!(e.late && (head.lateLeft || 0) < LEFT_TRIES && critical())) ||
                                        counted(head) + 1 < LEFT_TRIES)) {
          // typed and never sent: the same words go into that same box again (`resumes`) — every such try is said, it
          // drove the app's screen for its whole call. One that ended with no verdict while memory is critical (`late`,
          // DGO-3982) is the app's slowness, not counted — LEFT_TRIES of them at most: the start waits for the app,
          // typed again once it answers
          delete head.sent;
          head.left = (head.left || 0) + 1;
          if (late) head.lateLeft = (head.lateLeft || 0) + 1;
          if (!head.leftAt) { head.leftAt = now(); head.leftSince = t; }   // …and when that first typing began
          head.after = now() + leftBackoff(head.left);
          log(`[bina-claude] ${head.kind} ${head.target} was typed and not sent (${e.code}); typed ${counted(head)}× of ${LEFT_TRIES} at most` +
              (head.lateLeft ? ` (and ${head.lateLeft}× more that ended late under critical memory, not counted)` : "") +
              `, the same words again in ${leftBackoff(head.left) / 1000} s`);
        } else {
          items = items.filter((x) => x.qid !== head.qid);
          log(`[bina-claude] a turn from the line failed (${e.code || e.message}) and left it — never sent twice: ${head.kind} ${head.target}`);
          report(head, e.code || "unknown", e.message);
        }
        trySave();
        return null;
      }
    } finally { busy = false; }
  }

  return {
    enqueue, place, placeOf, leftOf, count, qids, keep, keptOf, promises, promiseOf, noteFailed, failedFor, typedFor, allows, tick, own, owned,
    length: () => load().length,
    // always, even with no cap: a line kept on disk under an earlier cap still starts
    start() {
      load();
      if (!timer) timer = setInterval(() => { tick().catch((e) => log(`[bina-claude] the line's tick failed: ${e.message}`)); }, every);
      timer.unref?.();
      return this;
    },
    stop() { if (timer) clearInterval(timer); timer = null; },
  };
}
