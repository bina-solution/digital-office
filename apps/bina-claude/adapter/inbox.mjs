// inbox.mjs — the driver's inside route (DGO-3982): the adapter's side of scripts/claude-hooks/driver-inbox.
//
// WHY. Every act of the driver went through the app's screen: one window, one focus, one composer, shared by every
// caller and by the owner's own screen. Of the 102 faults reported on «Azaria with Claude Desktop as the provider»
// until 2026-12-22, 53 are that screen's own — its hand (36), its line (13), its cold start (4). The app closes its
// strong outside doors on purpose (REVERSE-MAP.md) and nothing here goes around them. Claude Code's own hooks run
// inside every session, so a session can take its own messages: the Stop hook hands over one that waits at the end
// of a turn, and its background twin (`asyncRewake`) wakes an idle session with one. The screen stays the second
// route, never the first.
//
// This module decides WHICH route a message may take, puts it, and SETTLES it; it changes nothing by being loaded.
// A session has an inbox only when the driver opens one, and a session with none is untouched by both hooks.
//
//   routeOf(status, {busy, lastStopAt})   "waiter" | "stop-hook" | null — null means: the screen, as before
//   wrapFor(id, from, text)               what the session reads: where the words come from, then the words
//   seenIn(rows, id)                      the acknowledgement: the session's transcript shows the hook row of `id`
//   createInbox({exec, script}).open | status | put | withdraw | waiting | reclaim | deliver | settle
//
// ONE FATE PER MESSAGE. A put is not a delivery. A message is delivered when the session's own transcript shows it;
// until then it can be taken back whole (`withdraw`), and only a message that was taken back — or never landed — may
// be carried by another route. A put this side lost sight of (its call timed out) is «unknown», never «not put»:
// typing it on the screen then would deliver it twice.
import { spawn } from "node:child_process";

// «waiter=<pid|none> alive=<0|1> waiting=<n> stop=<epoch|0> fifo=<0|1>» — driver-inbox status
export function parseStatus(line) {
  const out = { waiter: null, alive: false, waiting: 0, stop: 0, fifo: false };
  for (const kv of String(line || "").trim().split(/\s+/)) {
    const i = kv.indexOf("=");
    if (i < 1) continue;
    const k = kv.slice(0, i), v = kv.slice(i + 1);
    if (k === "waiter") out.waiter = /^\d+$/.test(v) ? Number(v) : null;
    else if (k === "alive") out.alive = v === "1";
    else if (k === "waiting") out.waiting = Number(v) || 0;
    else if (k === "stop") out.stop = Number(v) || 0;
    else if (k === "fifo") out.fifo = v === "1";
  }
  return out;
}

// Which inside route may carry a message now, or null (the screen).
//   an IDLE session   only with a waiter alive and nothing already waiting: a live waiter leaves nothing waiting, so
//                     a message that waits there means the wake is not working
//   a BUSY session    only when its Stop hook is known to run: its stamp (`stop`) is not older than the end of the
//                     session's last turn (`lastStopAt`, epoch seconds). A caller that does not know when the last
//                     turn ended gets no route (the second reader: a stamp from an earlier day proves only that the
//                     hook ran once, and a default that trusted it left a message in an inbox nobody reads)
// A session whose hooks were never seen is never trusted with a message: it would sit in the inbox unread.
const STAMP_SLACK_S = 5;
export function routeOf(status, { busy = false, lastStopAt = null } = {}) {
  if (!status) return null;
  if (!busy) return status.alive && status.waiting === 0 ? "waiter" : null;
  if (!(status.stop > 0)) return null;
  if (!(typeof lastStopAt === "number" && lastStopAt > 0)) return null;
  if (status.stop < lastStopAt - STAMP_SLACK_S) return null;
  return "stop-hook";
}

const ID = /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}$/;
const SID = /^[A-Za-z0-9_-]{1,80}$/;
// The mark is a word no command line begins with: Claude Code labels a hook's row with «[command hook]» or with the
// command's own text in brackets, and a mark that a label could spell would acknowledge nothing (the second reader).
const MARK = "[driver-inbox-message ";
export const markOf = (id) => `${MARK}${id}]`;

// What the session reads. A hook's output reaches the model as relayed text, never as the person's own turn, and this
// says so in plain words: who the words are from, that the driver carried them, and that they are the next message.
// The mark stands FIRST and the sender's name can carry no bracket, so the first mark of a row is the driver's own.
export function wrapFor(id, from, text) {
  if (!ID.test(String(id))) throw new Error("inbox: a message id of letters, digits, . _ - (1–80), please");
  const body = typeof text === "string" ? text.replace(/\s+$/, "") : "";
  if (!body.trim()) throw new Error("inbox: a message needs text");
  const who = String(from || "").replace(/[[\]]/g, "").replace(/\s+/g, " ").trim().slice(0, 60) || "the office";
  return `${markOf(id)} A message for this session, carried by the office's driver through the session's own hook ` +
         `instead of being typed into the app's screen (DGO-3982). It is this session's next message, from ${who}: ` +
         `take it as you take a message the driver types here. The words below are theirs, relayed as they were sent.\n\n` +
         `${body}\n`;
}

// The acknowledgement, read from the session's transcript (the files door): a row the hook wrote (`rowSource: "hook"`)
// whose FIRST mark is this message's. A mark quoted inside a person's words stands after the driver's own, so it
// acknowledges nothing; a row a person typed is no hook row at all.
export function seenIn(rows, id) {
  const mark = markOf(id);
  for (const r of rows || []) {
    if (!r || r.rowSource !== "hook") continue;
    const c = r.message && r.message.content;
    const text = typeof c === "string" ? c : Array.isArray(c) ? c.map((b) => (b && b.text) || "").join("\n") : "";
    const at = text.indexOf(MARK);
    if (at >= 0 && text.startsWith(mark, at)) return true;
  }
  return false;
}

// One call into the app's container, the way the adapter runs the drive: `docker exec -i -u abc -e HOME=/config`.
// At its limit the CLIENT is ended and the answer is code 124 — the command inside may still finish, which is why a
// put that ends 124 is «unknown».
export const dockerExec = (container, { user = "abc", home = "/config", timeoutMs = 20000, bin = "docker" } = {}) => (args, stdin = null) =>
  new Promise((resolve) => {
    const p = spawn(bin, ["exec", "-i", "-u", user, "-e", `HOME=${home}`, container, ...args], { stdio: ["pipe", "pipe", "pipe"] });
    let out = "", err = "", done = false;
    const end = (code) => { if (!done) { done = true; clearTimeout(t); resolve({ code, out, err }); } };
    const t = setTimeout(() => { try { p.kill("SIGKILL"); } catch { /* gone already */ } end(124); }, timeoutMs);
    p.stdout.on("data", (d) => { out += d; });
    p.stderr.on("data", (d) => { err += d; });
    p.on("error", (e) => { err += String(e && e.message || e); end(127); });
    p.on("close", (code) => end(code == null ? 1 : code));
    p.stdin.on("error", () => { /* the command ended before it read: its code says why */ });
    p.stdin.end(stdin == null ? "" : stdin);
  });

const REFUSED = new Set([64, 66, 73, 74, 75]);    // the script's own refusals: it says «nothing put»
const pause = (ms) => new Promise((r) => setTimeout(r, ms));

export function createInbox({ exec, script }) {
  const call = async (verb, sid, stdin, ...rest) => {
    try { return await exec(["bash", script, verb, String(sid), ...rest], stdin); }
    catch (e) { return { code: 1, out: "", err: String(e && e.message || e) }; }
  };
  const said = (r) => (r.err || r.out || `exit ${r.code}`).trim().slice(0, 300);

  // give a session an inbox: its next stop stamps `stop` and arms a waiter
  const open = async (sid) => SID.test(String(sid)) && (await call("open", sid, null)).code === 0;

  // null when the app's container did not answer: the caller takes the screen
  const status = async (sid) => {
    if (!SID.test(String(sid))) return null;
    const r = await call("status", sid, null);
    return r.code === 0 ? parseStatus(r.out) : null;
  };

  //   {state: "put", name}          it stands in the inbox
  //   {state: "have", was, name}    this id was put before: was = flying | new | taken | withdrawn | void | gone
  //   {state: "refused", why}       nothing was put (no inbox, no text, a bad id, cut on its way)
  //   {state: "unknown", why}       it MAY have been put: settle it with withdraw() before another route carries it
  const put = async (sid, id, from, text) => {
    if (!SID.test(String(sid))) return { state: "refused", why: "inbox: not a session id" };
    let body;
    try { body = wrapFor(id, from, text); } catch (e) { return { state: "refused", why: e.message }; }
    const r = await call("put", sid, body, String(id), String(Buffer.byteLength(body, "utf8")), "-");
    if (r.code === 0) {
      const m = /^put (\S+\.msg)\s*$/m.exec(r.out);
      if (m) return { state: "put", name: m[1] };
      const h = /^have (\w+)(?: (\S+))?\s*$/m.exec(r.out);
      if (h) return { state: "have", was: h[1], name: h[2] || null };
    }
    return REFUSED.has(r.code) ? { state: "refused", why: said(r) } : { state: "unknown", why: said(r) };
  };

  //   "withdrawn" | "void"    it will never be handed over: another route may carry the words
  //   "taken"                 a hook has it (one that could not print it puts it back: ask again)
  //   "gone"                  its id is known and its words are nowhere (swept after a week): nothing to carry
  //   "unknown"               the inbox did not answer: ask again, and type nothing meanwhile
  // The script settles every id in one call — there is no «in flight» answer: a put that died on its way is taken
  // back whole from where it stopped.
  const withdraw = async (sid, id) => {
    if (!SID.test(String(sid)) || !ID.test(String(id))) return "void";      // such a message was never put
    const r = await call("withdraw", sid, null, String(id));
    const m = r.code === 0 ? /^(withdrawn|taken|void|gone)\b/m.exec(r.out) : null;
    return m ? m[1] : "unknown";
  };

  // The ids that wait in a session's inbox, oldest first; null when the inbox did not answer.
  const waiting = async (sid) => {
    if (!SID.test(String(sid))) return [];
    const r = await call("waiting", sid, null);
    return r.code === 0 ? r.out.split("\n").map((s) => s.trim()).filter((s) => ID.test(s)) : null;
  };

  // What waits in an inbox that THIS driver no longer follows (it restarted between deliver() and settle(), so the
  // message is in nobody's hands): each taken back, so the screen may carry its words and the session's next stop
  // never hands over a second copy (the second reader). → [{id, state}], or null when the inbox did not answer.
  const reclaim = async (sid) => {
    const ids = await waiting(sid);
    if (ids == null) return null;
    const out = [];
    for (const id of ids) out.push({ id, state: await withdraw(sid, id) });
    return out;
  };

  // The decision for one message:
  //   {via: "waiter" | "stop-hook", name}   it stands in the inbox on that route — now settle() it
  //   {via: null, why}                      nothing was put: the screen may carry it
  //   {via: "unknown", why}                 it may have been put — settle() it; never the screen before that
  const deliver = async (sid, id, from, text, { busy = false, lastStopAt = null } = {}) => {
    const st = await status(sid);
    const via = routeOf(st, { busy, lastStopAt });
    if (!via) {
      return { via: null, why: !st ? "the app's container did not answer"
        : !busy ? (st.alive ? "an earlier message still waits in its inbox" : "no waiter is alive")
          : !(st.stop > 0) ? "its hooks were never seen to run"
            : !(typeof lastStopAt === "number" && lastStopAt > 0) ? "the end of its last turn is not known"
              : "its Stop hook has not run since its last turn ended" };
    }
    const p = await put(sid, id, from, text);
    if (p.state === "put" || (p.state === "have" && (p.was === "new" || p.was === "taken"))) return { via, name: p.name };
    if (p.state === "refused") return { via: null, why: p.why };
    if (p.state === "have" && (p.was === "void" || p.was === "withdrawn")) return { via: null, why: `this message was taken back from the inbox before (${p.was})` };
    return { via: "unknown", why: p.why || "the put was not answered" };
  };

  // After deliver(): wait for the session's own record of the message (`seen()` reads its transcript).
  //   {delivered: true}                          the transcript shows the hook row with this id
  //   {delivered: false, screen: true, state}    taken back whole, or it never landed: another route may carry it
  //   {delivered: false, screen: false, state}   a hook took it and the transcript does not show it («taken»), its
  //                                              words are gone, or the inbox did not answer: NOT settled — say so to
  //                                              the one who asked; never type a second copy
  // A transcript that cannot be read is a transcript that does not show it yet (the second reader: a `seen()` that
  // threw ended settle() with the message still in the inbox, and the caller's screen copy made it two).
  const settle = async (sid, id, { seen, waitMs = 60000, graceMs = 15000, everyMs = 500, sleep = pause, now = Date.now } = {}) => {
    const shown = async () => { try { return !!(await seen()); } catch { return false; } };
    const until = now() + waitMs;
    while (now() < until) {
      if (await shown()) return { delivered: true };
      await sleep(everyMs);
    }
    const end = now() + graceMs;
    let state = "unknown";
    for (;;) {
      if (await shown()) return { delivered: true };
      state = await withdraw(sid, id);
      if (state === "withdrawn" || state === "void") {
        // its row may have been written between the last look and the taking back of a message put back by its hook
        return (await shown()) ? { delivered: true } : { delivered: false, screen: true, state };
      }
      if (now() >= end) break;
      await sleep(everyMs);
    }
    return (await shown()) ? { delivered: true } : { delivered: false, screen: false, state };
  };

  return { open, status, put, withdraw, waiting, reclaim, deliver, settle };
}
