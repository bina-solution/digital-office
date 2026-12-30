// azaria adapter — the `agent.v1` contract (context/dgo/agent-contract.md) served over the DeepSeek
// Harness running in this same container, plus the office timeline's lane.
//
// The harness speaks its own RPC: POST /api/<namespace>/<method> with
//   {"type":"client-request","rpcId","method":"<namespace>/<method>","payload":{"args":{…}}}
// where args are named after the server method's parameters (session/create(request),
// session/list(_request), goals/get(agentId), commands/execute(agentId, line, submittedAttachments)),
// and live data flows over ONE WebSocket at /api/remote.mux ({type:"open"|"cancel"} in,
// {type:"item"|"end"|"error"} out). This process translates the platform's small, stable REST+SSE
// contract onto those calls, so nothing outside this container depends on the harness's wire
// protocol — a harness upgrade that renames a method is fixed here, once.
//
// Reach: the container publishes this port on the docker HOST's loopback only
// (127.0.0.1:${BINA_DS_AGENT_PORT} in docker-compose.yml). On the macOS engine Lima forwards a guest
// loopback port to the Mac's loopback, so `dgo agent` on any host talks to 127.0.0.1 directly: no
// edge, no DNS, no process spawned per call. Nothing else is reachable this way.
//
// Auth, both hops: callers present the office's action token (Bearer) to this server; this server
// presents the same token to the harness, which customize.sh taught to accept it. The token is
// minted by entrypoint.sh into the volume and never leaves the container except through the
// operator's own `dgo agent login` (which reads it via the engine — the same trust as docker).
import { createServer } from "node:http";
import { createHash, randomUUID, timingSafeEqual } from "node:crypto";
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { createUi, mediaOf, pictureType, serveBytes, serveGiven } from "./ui.mjs";
import { updates } from "./updates.mjs";
import { withHelpers } from "./family.mjs";
import { perMinuteCap } from "./model-pick.mjs";
import { startLevel, withFacts } from "./model-facts.mjs";
import { createEngines } from "./engine.mjs";
import { createClaudeFirst } from "./claude-first.mjs";
import { stoppedByPerson } from "./stopped.mjs";
import { createSearch } from "./search.mjs";
import { createForget, openNow } from "./forget.mjs";
import { createChanges } from "./changes.mjs";
import { view as settingsView } from "./settings-view.mjs";
import { createMcp } from "./mcp.mjs";
import { createAccounts } from "./accounts.mjs";
import { tail } from "./tail.mjs";
import { createFaces } from "./faces.mjs";
import { createScale } from "./scale.mjs";
import { createOpening, OPENERS } from "./opening.mjs";
import { createTanks, TANKS, WORLD } from "./tanks.mjs";
import { VaultSource } from "../plugins/vault-key/lib/vault.mjs";
import { watchRelease } from "./released.mjs";
import { createRefusals, lastEnd } from "./refused.mjs";

const PORT = Number(process.env.BINA_DS_ADAPTER_PORT || 3081);
// The harness listens on ONE address since 0.2.x — the container's own (entrypoint.sh, DSH_BIND_HOST).
const HARNESS = `http://${process.env.DSH_BIND_HOST || "127.0.0.1"}:${process.env.DSH_PORT || 3080}`;
const HARNESS_WS = HARNESS.replace(/^http/, "ws") + "/api/remote.mux";
const OFFICE = process.env.DSH_OFFICE_ROOT || "/workspace/office";
const PROFILE_DIR = process.env.DSH_PROFILE_DIR || "/opt/bina/harness/profile";
const TOKEN = (process.env.BINA_DS_API_TOKEN || readFileSync(`${process.env.DSH_HOME || "/data/dsh"}/api-token`, "utf8")).trim();
const VERSION = "agent.v1 / azaria 2";
const TZ = process.env.TZ || "Asia/Jerusalem";
const STARTED = Date.now();

class Fail extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

// The timeline lane's store — the same module the harness plugin (plugins/timeline-lanes) writes
// through, so the capture and this projection cannot drift apart. Loaded on FIRST USE rather than at
// startup on purpose: the lane is an addition to this process, and agent.v1 must keep answering even
// if the store is missing from an image, so a broken lane degrades to one failing route.
let ledgerModule = null;
/** The lane's store module, or a 503 that names the real reason. A failed load is not cached. */
function ledger() {
  if (!ledgerModule) {
    ledgerModule = import("../plugins/timeline-lanes/lib/ledger.js").catch((error) => {
      ledgerModule = null;
      throw new Fail(503, "timeline/store", `the timeline store module is unavailable (${error?.code ?? error?.message})`);
    });
  }
  return ledgerModule;
}

// ── the harness: unary RPC ──────────────────────────────────────────────────────
async function rpc(method, args = {}, timeoutMs = 120000) {
  let r;
  try {
    r = await fetch(`${HARNESS}/api/${method}`, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${TOKEN}` },
      body: JSON.stringify({ type: "client-request", rpcId: randomUUID(), method, payload: { args } }),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (e) {
    throw new Fail(502, "harness/unreachable", `the harness is not answering (${e.code || e.name})`);
  }
  const text = await r.text();
  if (!r.ok) throw new Fail(502, `harness/http-${r.status}`, text.slice(0, 300));
  const res = JSON.parse(text).result || {};
  if (res.ok === false) {
    const code = res.error?.code || "harness/error";
    throw new Fail(/not-found/.test(code) ? 404 : /bad-request|invalid/.test(code) ? 400 : 502, code,
      res.error?.message || code);
  }
  return res.value;
}

// ── the harness: streams over the one WebSocket mux ─────────────────────────────
// `ws` is the harness's own dependency; it accepts request headers, which the browser WebSocket
// cannot — and the mux needs the Bearer on the upgrade. Resolved from the profile's store.
let WS;
try {
  WS = createRequire(`${PROFILE_DIR}/package.json`)("ws");
} catch {
  try { WS = createRequire(`${PROFILE_DIR}/node_modules/.pnpm/node_modules/ws/package.json`)("ws"); } catch { WS = undefined; }
}

class Mux {
  constructor() { this.socket = null; this.opening = null; this.streams = new Map(); }
  async socketReady() {
    if (this.socket && this.socket.readyState === 1) return this.socket;
    if (this.opening) return this.opening;
    if (!WS) throw new Fail(501, "stream/unavailable", "no WebSocket client in this image");
    this.opening = new Promise((resolve, reject) => {
      const s = new WS(HARNESS_WS, { headers: { authorization: `Bearer ${TOKEN}` } });
      const fail = (e) => { this.opening = null; reject(new Fail(502, "stream/connect", `mux connect failed (${e?.message || e})`)); };
      s.once("error", fail);
      s.once("open", () => {
        s.off("error", fail);
        s.on("message", (data) => this.onMessage(String(data)));
        s.on("close", () => { this.socket = null; this.failAll("mux closed"); });
        s.on("error", () => {});
        this.socket = s; this.opening = null; resolve(s);
      });
    });
    return this.opening;
  }
  onMessage(text) {
    let m; try { m = JSON.parse(text); } catch { return; }
    const st = this.streams.get(m.streamId);
    if (!st) return;
    if (m.type === "item") st.onItem(m.value);
    else if (m.type === "end") { this.streams.delete(m.streamId); st.onEnd(); }
    else if (m.type === "error") { this.streams.delete(m.streamId); st.onError(new Fail(502, m.error?.code || "stream/error", m.error?.message || "stream error")); }
  }
  failAll(reason) {
    for (const [id, st] of this.streams) { this.streams.delete(id); st.onError(new Fail(502, "stream/closed", reason)); }
  }
  /** Open one stream; returns {cancel}. Items/end/error are delivered to the handlers. */
  async open(endpoint, args, handlers) {
    const s = await this.socketReady();
    const streamId = randomUUID();
    this.streams.set(streamId, handlers);
    s.send(JSON.stringify({ type: "open", streamId, endpoint, payload: { args } }));
    return {
      cancel: () => {
        if (this.streams.delete(streamId) && s.readyState === 1) s.send(JSON.stringify({ type: "cancel", streamId }));
      },
    };
  }
}
const mux = new Mux();

// ── sessions ────────────────────────────────────────────────────────────────────
// The text of a queued message (DGO-3502): a prompt's content is parts — text, and files/images by receipt.
const queueText = (parts) => (parts || []).map((p) => (typeof p === "string" ? p : p?.type === "text" ? String(p.text || "") : "")).join("").trim();
// What waits for the session (DGO-3920): the harness's queue, then its inbox (next-turn, next-step) — the person's
// messages only, each once. The inbox's «next-turn» IS the queue, and its «next-step» holds what goes into the running
// turn: `queueItems` in the harness names them «queued» and «steering», and `session/updateQueue` finds a message in
// either by the same id (read in 0.2.2-rc.3 and tried live, DGO-3521). Both get those names here: the screen took
// «next-turn» for a place its buttons do not reach, and a waiting message had none. An inbox entry is read in whichever shape it comes (content / message.content / text), and
// one the queue already lists (same id) is not listed twice.
const waiting = (s, v) => {
  // (0.2.x tells of what waits by the inbox alone; a queue told once, by an older harness, would be listed for ever)
  const inbox = ["next-turn", "next-step"].some((place) => Array.isArray(v?.inbox?.[place]));
  const out = (!inbox && Array.isArray(s.queueItems) ? s.queueItems : []).filter((q) => q && q.placement !== "context");
  const seen = new Set(out.map((q) => q.id).filter(Boolean));
  for (const place of ["next-turn", "next-step"]) {
    const box = v?.inbox?.[place];
    for (const e of (Array.isArray(box) ? box : [])) {
      // a person's message only: the inbox carries the plugins' own notes too (talk-between's reminders, kind «plugin»)
      if (!e || e.placement === "context" || (e.id && seen.has(e.id)) || (e.source?.kind && e.source.kind !== "user")) continue;
      const content = Array.isArray(e.content) ? e.content : Array.isArray(e.message?.content) ? e.message.content
        : typeof e.text === "string" ? [e.text] : typeof e === "string" ? [e] : [];
      // (an entry without an id is shown, and nothing can be done with it: its made-up id says so to the screen)
      out.push({ id: e.id || `local-${place}-${out.length}`, placement: place === "next-step" ? "steering" : "queued", rpcId: e.source?.rpcId, content });
      if (e.id) seen.add(e.id);
    }
  }
  return out;
};
// How many turns a conversation has had (DGO-3645, msg 5763): the harness's own count (`sessionStats`), else its outline.
// A list row has no true count, so it gives none — null, never a made-up 0: «0 turns» on all 943 rows, the glm session's
// own 8 answers included, was read as «a balance that ran out» (msg 5736). Harness 0.2.x leaves both out of the summary
// `session/list` carries (`summary: false`): the control stream brings them, but only for a conversation it has named since
// this door started, so a list would count some of its rows and not others. One session's read asks the harness for its
// count (the route below).
const turnsOf = (v) => (Number.isInteger(v?.sessionStats?.turns) ? v.sessionStats.turns : Array.isArray(v?.turnOutline) ? v.turnOutline.length : null);
const summary = (s) => {
  const v = s.projections?.values || {};
  const goal = v.goal?.goal;
  return {
    id: s.sessionId,
    title: v.title || null,
    running: !!s.running,
    blank: !!s.blank,
    cwd: s.cwd || null,
    updated_at: s.updatedAt ? new Date(s.updatedAt).toISOString() : null,
    preset: v.agentPreset || null,
    permissions: v.permissions?.currentValue || null,
    // the model the NEXT turn runs on: a selection made since the last turn is `next` (DGO-1731 — `show` named
    // the last turn's model after a `--set`, and the set looked as if it had not taken)
    model: v.modelSelection?.next || v.modelSelection?.lastUsed || null,
    ran_on: v.modelSelection?.lastUsed?.provider || null,            // whose its words already are (titles.mjs)
    goal: goal ? { objective: goal.objective, phase: goal.phase, rounds: v.goal.roundsStarted, max_rounds: goal.maxGoalRounds } : null,
    todos: v.todos || null,
    // what the agent asked the person and still waits on (ask_user_question), and whether a failed turn can
    // be continued — the screen answers and retries from here (EXU-64)
    questions: (v.userQuestions?.active || []).map((q) => ({ call_id: q.callId, state: q.state, questions: q.questions })),
    can_retry: !!v.conversationContinuation,
    // how its last turn ended when it ended on an error, whether or not it can be continued (noteTurnEnd), and when
    // anything last happened in it — the list says «failed» and «nothing moved for N minutes» from these (DGO-4604)
    turn_failed: (!s.running && s.failed) || null,
    moved_at: s.movedAt ? new Date(s.movedAt).toISOString() : null,
    turns: null,                // no true count in a list row (turnsOf, above); `GET /v1/sessions/<id>?fresh=1` asks the harness
    tokens: v.tokenUsage || null,
    // the money this conversation has cost, folded by the cost-meter plugin (DGO-3507): usd + office currency
    cost: v.costMeter || null,
    helper_of: s.helperOf || null,                                   // the conversation that opened this one as its helper
    // A message sent while a turn runs is moved by the harness from its queue into the INBOX at once (next-turn /
    // next-step) and waits there for the turn's end — so the queue reads empty while the message waits (DGO-3920, the
    // owner, msg 6694: «כתוב ממתין וזה נעלם»; measured 21.12 21:47Z: accepted, then queue 0 / [] for 34 s, then answered
    // as the next turn). `queueItems` alone counted only the queue, and an EMPTY one hid the inbox; both are counted now.
    queue: waiting(s, v).length,
    // the messages waiting, for the screen's queue dock (DGO-3502): id, where it waits, its words — the queue's and the
    // inbox's. `context` items are notices of the harness itself, not the person's — never shown as a queued message.
    queue_items: waiting(s, v).map((q) => ({
      id: q.id, placement: q.placement || "queued", text: queueText(q.content),        // whole: taken back, it is what returns to his box
      ...(q.rpcId ? { rid: q.rpcId } : {}),                                            // the name the screen gave it as it was sent
      files: (q.content || []).filter((p) => p && typeof p === "object" && p.type !== "text").length,
    })),
    stale: !!s.stale,
  };
};

// ── the live session model ───────────────────────────────────────────────────────
// `session/list` is the harness's most expensive call — it rebuilds every session's projections per
// call — and under load it is the one thing that never answers (measured 2026-09-30: >120 s while
// GET / answered in under a second). The control stream carries the same projections once, as a
// baseline, and then only their deltas; so the model here is kept current by push and every read is
// a memory lookup. The list still runs — once at start, then in the background on a slow cadence —
// for the fields the stream does not carry (running, cwd, blank, updatedAt); until it has answered
// for a session, that session reads `stale: true`.
const LIST_REFRESH_MS = 20000;
// A list asked for because something just changed (a message sent, a conversation started) waits this long, once for
// all the asks in it: the harness builds the list from every conversation's file — ~400 ms of its one thread for ~560
// of them, measured by a CPU profile on 2026-11-30 — and run at once it landed in the same second as the turn the
// message had just started, before its model call (DGO-2758). The new conversation reaches the screen by the stream.
const LIST_SOON_MS = 8000;
// What one frame of the control stream changed. Harness 0.2.x sends a frame per event with every projection it moved,
// `changes: [{key, val}, …]`; the harness before it sent one `key` and `value`. Read as the old shape only, every frame
// of 0.2.x was dropped and the live model stood still at the stream's first words (DGO-3673): a message taken back from
// the queue was still listed as waiting 27 s later, until the next `session/list` (measured live 2026-12-22, DGO-3521).
const changesOf = (item) => (Array.isArray(item.changes) ? item.changes.filter((c) => c && c.key) : item.key ? [{ key: item.key, val: item.value }] : []);
class Live {
  // what a person chose for a conversation, or its name: written on it, and nothing happened in it (DGO-4604)
  static NOT_A_MOVE = new Set(["title", "titleInput", "modelSelection", "permissions", "agentPreset", "sandboxMode"]);
  constructor() { this.items = new Map(); this.ready = false; this.stream = null; this.opening = null; this.listAt = 0; this.listPending = null; this.soon = null; }
  refreshSoon() {
    if (this.soon) return;
    this.soon = setTimeout(() => { this.soon = null; this.refreshList(true); }, LIST_SOON_MS);
    this.soon.unref?.();
  }
  ensure() {
    if (this.stream) return Promise.resolve();
    if (!this.opening) {
      this.opening = mux.open("session/control", {}, {
        onItem: (item) => this.apply(item),
        onEnd: () => this.reset(),
        onError: () => this.reset(),
      }).then((st) => { this.stream = st; }, () => {}).finally(() => { this.opening = null; });
    }
    return this.opening;
  }
  reset() { this.stream = null; this.ready = false; }
  entry(id) {
    let cur = this.items.get(id);
    if (!cur) { cur = { sessionId: id, projections: { asOfSeq: -1, values: {} }, seqs: {}, stale: true }; this.items.set(id, cur); }
    return cur;
  }
  apply(item) {
    if (item.type === "baseline") {
      const v = item.value || {};
      for (const cur of this.items.values()) cur.seqs = {};                  // the harness as it is now: what was told before it does not outrank it
      for (const [id, proj] of Object.entries(v.projections || {})) this.mergeProjections(this.entry(id), proj);
      for (const [id, items] of Object.entries(v.queues || {})) this.entry(id).queueItems = items;
      for (const [id, jobs] of Object.entries(v.jobs || {})) this.entry(id).jobs = jobs;
      this.ready = true;
      this.refreshList();
    } else if (item.type === "projection") {
      const changes = changesOf(item);
      if (!changes.length) return;
      const cur = this.entry(item.sessionId), at = Number(item.seq) || 0, values = { ...cur.projections.values };
      for (const { key, val } of changes) {
        if (at < (cur.seqs[key] ?? -1)) continue;                            // a list asked later already said more
        values[key] = val; cur.seqs[key] = at;
        if (key === "modelSelection") cur.selected = null;                   // the harness's own word on it: noted no more
      }
      cur.projections = { asOfSeq: Math.max(at, cur.projections.asOfSeq ?? -1), values };
      if (changes.some((c) => !Live.NOT_A_MOVE.has(c.key))) this.moved(cur);
      this.onMoved?.(item.sessionId);                                        // its turn may have ended (noteTurnEndSoon, DGO-4358)
      if (changes.some((c) => c.key === "conversationContinuation" && c.val)) goOnAfterFailure(item.sessionId);
    } else if (item.type === "queue") { this.entry(item.sessionId).queueItems = item.items; }
    else if (item.type === "jobs") { const cur = this.entry(item.sessionId); cur.jobs = item.jobs; this.moved(cur); }
  }
  // Something happened in it, and so in the conversation that opened it: one that waits for its helpers' work is not still
  moved(cur) {
    const now = Date.now();
    for (let c = cur, n = 0; c && n < 9; c = c.helperOf ? this.items.get(c.helperOf) : null, n += 1) c.updatedAt = c.movedAt = now;
  }
  // `since`: when the list these projections come from was asked for (none: the stream's baseline, the truth now)
  mergeProjections(cur, proj, since = Infinity) {
    if (!proj) return;
    // key by key: the stream moves each one at its own event, and a list is as old as the moment it was asked for — it
    // tells what the stream never did, and takes nothing back
    const at = proj.asOfSeq ?? 0, values = { ...cur.projections.values };
    for (const [key, val] of Object.entries(proj.values || {})) {
      if (at < (cur.seqs[key] ?? -1)) continue;
      // a list asked for before the door's selection cannot know it: the selection stays; one asked after it is the truth
      if (key === "modelSelection" && cur.selected) { if (since <= cur.selected.at) continue; cur.selected = null; }
      values[key] = val; cur.seqs[key] = at;
    }
    cur.projections = { asOfSeq: Math.max(at, cur.projections.asOfSeq ?? -1), values };
  }
  // A model selected through the door, once the harness took it: on the row at once. The stream did not carry it, and
  // the list that did came 10 s later (measured 2026-12-20 on a blank session) — the relay's first message goes in
  // that gap, and Azaria's screen named the office's default all through its turn (DGO-3802, msg 6107).
  noteSelection(id, m) {
    const cur = this.entry(id), was = cur.projections.values.modelSelection || null;
    const sel = { provider: String(m.provider), model: String(m.model), ...(m.effort ? { reasoningEffort: String(m.effort) } : {}) };
    cur.selected = { at: Date.now() };
    cur.projections = { ...cur.projections, values: { ...cur.projections.values, modelSelection: { lastUsed: was?.lastUsed ?? null, next: sel } } };
  }
  // How the last turn ended, when it is over: {code} for an error, null for an answer or a stop. A turn that is running
  // says nothing yet, and the row does not read this while one runs (DGO-4604).
  noteEnd(id, events) {
    const at = (events || []).findLastIndex((e) => e.type === "turn.end"), cur = this.items.get(id);
    if (!cur || at < 0 || events.slice(at + 1).some((e) => e.type === "turn.start")) return;
    const r = events[at].reason;
    cur.failed = r && r.kind === "error" ? { code: String((r.error && r.error.code) || "") } : null;
  }
  refreshList(force = false) {
    if (this.listPending) return this.listPending;
    if (!force && Date.now() - this.listAt < LIST_REFRESH_MS) return Promise.resolve();
    // the harness's own `updatedAt` is the person's last MESSAGE: taken as it came, it put the clock back every 20 s, and
    // a turn that ended an hour after it was asked for never read as new (DGO-4604)
    const later = (s, cur) => (cur.movedAt > (Number(s.updatedAt) || 0) ? cur.movedAt : s.updatedAt);
    const since = Date.now();
    this.listPending = rpc("session/list", { _request: {} }, 600000).then((v) => {
      for (const s of v?.items || []) {
        const cur = this.entry(s.sessionId);
        Object.assign(cur, { running: s.running, blank: s.blank, cwd: s.cwd, updatedAt: later(s, cur), stale: false });
        this.mergeProjections(cur, s.projections, since);
        if (s.origin === "subagent" && s.parentSessionId) cur.helperOf = s.parentSessionId;   // its cost is the parent's too (family.mjs)
      }
      const first = !this.listAt;
      this.listAt = Date.now();
      if (first) this.onFirst?.();
    }, () => {}).finally(() => { this.listPending = null; });
    return this.listPending;
  }
  async sessions(fresh = false) {
    await this.ensure();
    // `fresh` means "ask the harness now" and waits for one list. Otherwise the answer is what the
    // model holds RIGHT NOW: after the baseline that is every attached session with its
    // projections; cold sessions arrive when the background list finishes (`partial` says so).
    // Measured 2026-09-30 under the spin: the list took 100-240 s, the baseline ~110 s — an instant
    // partial answer is worth more than a timeout, and on a healthy harness both are sub-second.
    if (fresh) await this.refreshList(true);
    else if (!this.ready && !this.listAt) await this.refreshList(true); // no stream at all: the list is the only source
    else this.refreshList();
    return [...this.items.values()];
  }
  get partial() { return !this.listAt; }
}
const live = new Live();
const rawSessions = (fresh = false) => live.sessions(fresh);

// ── a provider that refuses every request is not where a new conversation opens (DGO-4358, refused.mjs) ───────────
// Every turn's end is read here, in the one process every screen reads, whether a screen is open or not: a
// conversation's projections move while its turn runs and when it ends, so its last turn is looked at once they have
// stood still for END_SETTLE_MS (a turn the provider refuses is over in under a second — measured: 0.4–0.8 s). What
// that end says goes to the provider the turn ran on (the selection's `lastUsed`): a refusal of the «refuses every
// request» class is kept, a turn that ended well clears it. Each end is noted once; a turn still running is left to
// its own end. Nothing is selected, continued or moved here.
const END_SETTLE_MS = 3000;
const refusals = createRefusals({ file: `${process.env.DSH_HOME || "/data/dsh"}/refused-providers.json`, log: (m) => console.error(`azaria: ${m}`) });
const endTimers = new Map(), endNoted = new Map();                   // session → its pending look / the last end's seq it noted
function noteTurnEndSoon(id) {
  clearTimeout(endTimers.get(id));
  const t = setTimeout(() => { endTimers.delete(id); noteTurnEnd(id).catch(() => {}); }, END_SETTLE_MS);
  t.unref?.();
  endTimers.set(id, t);
}
live.onMoved = noteTurnEndSoon;
// After a restart no end was read yet, and a turn that failed on a key or a quota (nothing of it stays in the projections)
// looked in the list like one that ended well (DGO-4604): the newest conversations' ends are read once, one at a time.
const FIRST_ENDS = 60;
live.onFirst = async () => {
  const rows = [...live.items.values()].filter((s) => !s.running && !s.blank && !s.stale && !s.helperOf);
  for (const s of rows.sort((a, b) => (Number(b.updatedAt) || 0) - (Number(a.updatedAt) || 0)).slice(0, FIRST_ENDS))
    await noteTurnEnd(s.sessionId).catch(() => {});
};
async function noteTurnEnd(id) {
  // the provider the last turn ran on, read BEFORE the events and again after: a model chosen while they were read
  // would give this end to another provider. Such an end, or one whose provider is not known yet, stays to be noted.
  const ranOn = () => live.items.get(id)?.projections?.values?.modelSelection?.lastUsed?.provider || null;
  const provider = ranOn();
  const events = await snapshotEvents(id, 12), end = lastEnd(events);
  live.noteEnd?.(id, events);                                          // the row's «failed», before anything below returns
  if (!end || endNoted.get(id) === end.seq) return;
  if (!provider || ranOn() !== provider) return;
  endNoted.set(id, end.seq);
  if (!end.verdict) return;
  if (refusals.note(provider, end.verdict, end.at ?? Date.now()))
    console.error(end.verdict === "refused"
      ? `azaria: ${provider} refused a turn of ${id} as it refuses every request — a new conversation on the screen does not open on it until a turn on it ends well`
      : `azaria: a turn on ${provider} ended well (${id}) — a new conversation may open on it again`);
}

// ── a failed turn goes on by itself, once (DGO-2758, msg 2612) ───────────────────
// The harness retries a failed model call five times inside the turn (~18 s in all), then ends the turn and
// offers to continue it (`conversationContinuation`). When the turn died on a PASSING failure — the network,
// the provider's server, a timeout, the office vault — it is continued here, once, a few seconds later: the
// owner's turn 3 failed on one 500 from the vault, which answered again a second later, and the screen said
// only «התור נכשל». Once per failed turn (its turn.end), never for a refusal (a key, a quota, a request the
// provider rejects), never past anything that happened since, and in this one process that every screen reads,
// so two open screens never continue it twice.
const PASSING = new Set(["TRANSPORT", "SERVER", "TIMEOUT", "RATE_LIMIT", "EMPTY_RESPONSE"]);
const wentOn = new Set();
const contd = new Map();                                             // session → the failed end this door went on from
// ONE MODEL'S OWN CEILING (a 429 that names one model's input tokens per minute, model-pick.mjs perMinuteCap) that ended
// the turn as QUOTA is not gone on from: waiting does not help, the next turn is as large. The screen says what it is, and
// he chooses. Until 2026-12-27 the door moved such a conversation to the provider's next model by itself (DGO-3870); the
// owner's rule is no move between models on a failure (msgs 3979, 4613, DGO-4489).
function goOnAfterFailure(id) {
  setTimeout(async () => {
    try {
      const events = await snapshotEvents(id, 40);
      const at = events.findLastIndex((e) => e.type === "turn.end");
      const end = events[at], err = end?.reason?.kind === "error" ? end.reason.error : null;
      const key = `${id}:${end?.seq}`;
      if (!err || wentOn.has(key)) return;
      const cap = ["QUOTA", "RATE_LIMIT"].includes(err.code) ? perMinuteCap(err.message) : null;
      if (!cap && !PASSING.has(err.code)) return;
      if (events.slice(at + 1).some((e) => e.type === "turn.start" || e.type === "user")) return;
      if (!live.items.get(id)?.projections?.values?.conversationContinuation) return;
      // ONCE: the turn it went on with failed too — a provider that is down would be asked again every half minute, all
      // night. Only a message of the person's, or a turn that ended well, opens a new «once» (DGO-3673)
      const from = contd.get(id);
      // (events that begin after that failure do not show what came between: a long turn of his, then)
      if (from !== undefined && Number(events[0]?.seq) <= from && !events.some((e) => Number(e.seq) > from && Number(e.seq) < Number(end.seq)
        && ((e.type === "user" && (!e.source || e.source === "user")) || (e.type === "turn.end" && e.reason?.kind !== "error")))) return;
      wentOn.add(key);                     // before anything is awaited: a second item for this turn finds it taken
      contd.set(id, Number(end.seq));
      if (cap && err.code !== "RATE_LIMIT") {
        console.error(`azaria: ${id} — the turn hit ${cap.model || "its model"}'s ${cap.cap ?? "?"} input tokens a minute, and it stays there: no model is chosen for him`);
        return;
      }
      await rpc("session/prompt", { request: { requestId: randomUUID(), sessionId: id, mode: "queue", content: [] } });
      console.error(`azaria: ${id} — the turn that failed (${err.code}: ${String(err.message || "").slice(0, 200)}) goes on by itself`);
    } catch (e) { console.error(`azaria: ${id} — could not continue the failed turn: ${e.message}`); }
  }, 4000).unref?.();
}
async function listSessions(fresh) { return withHelpers((await live.sessions(fresh)).map(summary)).filter((s) => !forget.deleted(s.id)); }

// Which conversations the person archived: the harness's Workspace registry holds it, and its follow stream
// sends a baseline and then `archived` frames — kept here like the session model, so the screen's list is a
// memory read. Archiving is the harness's way to put a conversation away (it has no delete). EXU-64.
class Shelf {
  constructor() { this.archived = new Set(); this.stream = null; this.opening = null; }
  ensure() {
    if (this.stream) return Promise.resolve();
    if (!this.opening) {
      this.opening = mux.open("workspace/follow", {}, {
        onItem: (f) => {
          if (f.type === "baseline") this.archived = new Set(f.value?.archivedSessionIds || []);
          else if (f.type === "archived") this.archived = new Set(f.archivedSessionIds || []);
          else return;
          forget.stillArchived(this.archived);
        },
        onEnd: () => { this.stream = null; },
        onError: () => { this.stream = null; },
      }).then((s) => { this.stream = s; }, () => {}).finally(() => { this.opening = null; });
    }
    return this.opening;
  }
}
const shelf = new Shelf();

// agent.v1 on the office's DEFAULT engine — Azaria's own, or the office's Claude app (engine.mjs; msgs 1895/1915)
const engines = createEngines();
createClaudeFirst({ current: engines.current, home: process.env.DSH_HOME || "/data/dsh", log: (m) => console.error(`[azaria] ${m}`) }).start();

// a model's first words for any provider the office has (opening.mjs, DGO-3143): the group's relay asks here, never the
// provider. Its keys are leased in this container's own name, as the harness's are (plugins/vault-key), and kept 10 min.
const vault = new VaultSource({ url: process.env.CONNECTIONS_URL || "http://connections:8990", service: process.env.DGO_APP_ID || "azaria",
                                cacheSeconds: 600, log: (m) => console.error(`opening: ${m}`) });
const opening = createOpening({ secret: (spec) => vault.secret(spec.ref, spec.connection), forget: (spec) => vault.forget(spec.connection),
                                claude: (method, b, signal) => ui.opening(method, b, signal) });

const tanks = createTanks({ catalog: async () => refusals.forScreen(await rpc("session/modelCatalog", {})), balance: (id) => opening.balance(id),
                            balances: Object.keys(OPENERS).filter((id) => OPENERS[id].balance), plans: () => ui.plans() });

// what was said in every conversation, found by its words, in a process of its own (search.mjs, DGO-3360)
const search = createSearch({ home: process.env.DSH_HOME || "/data/dsh", log: (m) => console.error(`[azaria] ${m}`) });

// which model each face of Azaria answers on (faces.mjs, DGO-4344): made with the screen, which knows the office's apps
let faces = null;

// עזריה's own screen: one list of Azaria's and Claude's conversations (ui.mjs, ../web/). EXU-64.
const ui = createUi({ listSessions, snapshotEvents: (id, limit) => snapshotEvents(id, limit), prompt, rpc,
                      ask: (b) => opening.words(b), titlesFile: `${process.env.DSH_HOME || "/data/dsh"}/titles.json`, keptDir: `${process.env.DSH_HOME || "/data/dsh"}/claude`,
                      refreshList: (force) => (force ? live.refreshSoon() : live.refreshList()), office: OFFICE,
                      archived: () => { shelf.ensure(); return shelf.archived; },
                      setArchived: (ids) => { shelf.archived = new Set(ids || []); },
                      follow: (res, id, q) => follow(res, id, q), upload: uploadTo,
                      scale: (o) => createScale({ ...o, home: process.env.DSH_HOME || "/data/dsh", office: OFFICE, log: (m) => console.error(`[azaria] ${m}`) }),
                      waitingIn: (id) => { const s = live.items.get(id); return s ? waiting(s, s.projections?.values || {}) : []; },
                      accounts: createAccounts({ file: path.join(process.env.DSH_HOME || "/data/dsh", "provider-accounts.json"), url: process.env.CONNECTIONS_URL || "http://connections:8990", keyNow: (o) => { vault.forget(o.connection); return vault.secret(o.ref, o.connection); }, forget: (o) => vault.forget(o.connection) }),   // several of one provider (DGO-4609)
                      mcp: createMcp({ home: process.env.DSH_HOME || "/data/dsh", log: (m) => console.error(`[azaria] ${m}`) }), settings: () => settingsView(),   // the settings' own pages (DGO-4610, DGO-4613)
                      remove: (id) => deleteSession(id), changes: () => changes,          // for good, and what its turns changed in files (DGO-4614, DGO-4612)
                      faces: (apps) => (faces = createFaces({ engines, rpc, apps, setOfficeModel: (b) => setOfficeModel(b) })), refusals,
                      selectModel: (id, m) => selectSessionModelSoon(rpc, id, m).then((r) => { live.noteSelection(id, m); return r; }) });

// a file or an image the person attached, handed to the harness for a session → its receipt (rc.3 takes a
// prompt's file parts by receipt; an image's receipt enters the message as that image)
// A picture is one by its bytes, said or not (DGO-4544): `dgo azaria new -f <picture>` said no type, and every provider's
// model was given a file to open instead of the picture. One the harness then refuses (broken, too large) is a file, as it was.
async function uploadTo(id, name, type, body) {
  const picture = /^image\//.test(type || "") ? null : pictureType(body);
  if (picture) try { return await handOver(id, name, picture, body); } catch (e) { if (e.status !== 400) throw e; }
  return handOver(id, name, type, body);
}
async function handOver(id, name, mediaType, body) {
  let r;
  try {
    r = await fetch(`${HARNESS}/api/session/uploadFileBinary?${new URLSearchParams({ sessionId: id, name, ...(mediaType ? { mediaType } : {}) })}`, {
      method: "POST", headers: { "content-type": "application/octet-stream", authorization: `Bearer ${TOKEN}` }, body,
    });
  } catch (e) { throw new Fail(502, "harness/unreachable", `upload failed (${e.code || e.name})`); }
  const j = JSON.parse(await r.text());
  if (j.ok === false) throw new Fail(400, j.error?.code || "upload", j.error?.message || "upload rejected");
  return { receipt: j.value?.receiptId, image: !!j.value?.image, name, attachment: j.value?.file || j.value?.image };
}

const FULL_ID = /^session-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$|^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

async function resolveId(idOrPrefix) {
  // A complete id needs no lookup: the harness validates it on use. Only a PREFIX costs a list —
  // and the list is the harness's most expensive call, so a busy engine must not tax every verb.
  if (FULL_ID.test(idOrPrefix)) return idOrPrefix;
  const items = await rawSessions();
  const exact = items.find((x) => x.sessionId === idOrPrefix);
  if (exact) return exact.sessionId;
  const hits = items.filter((x) => x.sessionId.startsWith(idOrPrefix) || x.sessionId.startsWith("session-" + idOrPrefix));
  if (hits.length === 1) return hits[0].sessionId;
  if (hits.length > 1) throw new Fail(409, "session/ambiguous", `${hits.length} sessions match "${idOrPrefix}": ${hits.map((h) => h.sessionId.slice(0, 16)).join(", ")}`);
  throw new Fail(404, "session/not-found", `no session ${idOrPrefix}`);
}

const address = (sessionId) => ({ kind: "session", sessionId });

// DGO-1250: a session moved to the archive, or brought back. The harness keeps the archive in its WORKSPACE
// registry — workspace/archiveSession | unarchiveSession({sessionId}), idempotent (an id already there is no
// error) — and answers with the whole archived set; its session namespace has no archive, and no delete at all
// (dsh 0.1.6, read from its typert.remote-client.d.ts). What it says comes back measured: archived or not.
async function archiveSession(id, archived) {
  const v = await rpc(archived ? "workspace/archiveSession" : "workspace/unarchiveSession", { request: { sessionId: id } });
  const ids = Array.isArray(v?.archivedSessionIds) ? v.archivedSessionIds : [];
  // an id given as a bare uuid is the harness's `session-<uuid>` (FULL_ID takes both forms)
  const same = (x) => x === id || x === `session-${id}` || `session-${x}` === id;
  return { id, archived: ids.some(same), archived_ids: ids };
}

// a conversation deleted for good (forget.mjs, DGO-4614). One the harness still held open goes when nothing holds it.
const forget = createForget({ home: process.env.DSH_HOME || "/data/dsh", log: (m) => console.error(`[azaria] ${m}`) });
const offShelf = async (ids) => { for (const id of ids) await archiveSession(id, false).catch(() => {}); };   // the archive's list drops a gone one
setInterval(() => { if (forget.waiting()) shelf.ensure(); offShelf(forget.sweep()); }, 600_000).unref?.();
/** What the archive holds now, asked afresh: the shelf's own copy may be from before a stream that ended. */
function archivedNow() {
  return new Promise((resolve, reject) => {
    let stream = null, settled = false;
    const finish = (fn, v) => { if (settled) return; settled = true; clearTimeout(timer); try { stream?.cancel(); } catch {} fn(v); };
    const no = () => finish(reject, new Fail(503, "session/archive-unread", "the archive could not be read, so nothing was deleted: try again"));
    const timer = setTimeout(no, 30000);
    mux.open("workspace/follow", {}, { onItem: (f) => { if (f.type === "baseline") finish(resolve, new Set(f.value?.archivedSessionIds || [])); }, onEnd: no, onError: no })
      .then((s) => { stream = s; if (settled) { try { s.cancel(); } catch {} } }, no);
  });
}
/** Delete a conversation and the helpers it opened: only one that is in the archive already, and none of them running.
 *  Nothing brings it back, so putting it away and deleting it are two acts. Both facts are asked of the harness now (a
 *  list that fails refuses, it does not fall back on what was known), the archive last. */
async function deleteSession(id) {
  const notThere = () => new Fail(409, "session/not-archived", "only a conversation in the archive is deleted: archive it first");
  if (!(await archivedNow()).has(id)) throw notThere();
  const all = (await rpc("session/list", { _request: {} }, 600000))?.items || [], family = [id];
  for (let i = 0; i < family.length; i += 1) for (const s of all) if (s.origin === "subagent" && s.parentSessionId === family[i] && !family.includes(s.sessionId)) family.push(s.sessionId);
  if (all.some((s) => s.running && family.includes(s.sessionId))) throw new Fail(409, "session/running", "it is still running: stop it first");
  if (!(await archivedNow()).has(id)) throw notThere();
  const r = forget.forget(family);
  await offShelf(r.deleted);
  return { id, ...r };
}

/** A message that joins and never wakes (plugins/quiet-note, DGO-4606): a quiet conversation stays quiet, and its next
 *  turn, whoever starts it, reads the note. `from` names who left it. Refused, never sent as an ordinary message. */
async function leave(id, { text, from, files, steer }) {
  if (!String(text || "").trim()) throw new Fail(400, "text", "text is required");
  if (steer || files?.length) throw new Fail(400, "wake", "a message that does not wake is text alone, and never a steer");
  const v = await rpc("commands/execute", { agentId: id, line: `/quiet-note ${JSON.stringify({ text: String(text), from })}`, submittedAttachments: [] });
  if (v?.result?.kind !== "success") throw new Fail(502, "wake", `the note was not left: ${v?.result?.text || "the harness does not know this command"}`);
}

/** What each turn changed in files, and its undo (plugins/turn-undo, DGO-4612). The door reads the record; only the harness,
 *  which knows whether the conversation is at work, writes to the files. */
const changes = createChanges({ home: process.env.DSH_HOME || "/data/dsh",
  run: (id, line) => rpc("commands/execute", { agentId: id, line, submittedAttachments: [] }, 60000) });

async function prompt(id, text, files, steer) {
  const content = [];
  if (text && String(text).trim()) content.push({ type: "text", text: String(text) });
  // rc.3's prompt parts take an attachment by its receipt alone — {file, receiptId}; an image's receipt enters as the
  // image (ui.mjs promptAzaria does the same). The upload's own `attachment` object is no part: sent as one, every
  // prompt with a file failed «wire field "request" failed boundary validation» (DGO-3638, `dgo agent new -f`).
  for (const f of files || []) {
    const receiptId = typeof f === "string" ? f : f?.receipt;
    if (!receiptId) throw new Fail(400, "files", "a file without its receipt — upload it first (POST …/upload)");
    content.push({ type: "file", receiptId });
  }
  if (!content.length) throw new Fail(400, "text", "text or files required");
  await rpc("session/prompt", { request: {
    requestId: randomUUID(), sessionId: id, mode: steer ? "steer" : "queue", content, clientTimeZone: TZ,
  } });
}

// ── event normalization ─────────────────────────────────────────────────────────
// The harness log is rich (assistant/message content blocks, tool/call, tool/result, step/*,
// turn/*, llm/retry, agent/inbox/spliced, approval/*, goal/change…). The contract answers a compact
// vocabulary a terminal can render; ?raw=1 passes the originals through untouched.
const blocksText = (blocks) => (blocks || []).map((b) => (typeof b === "string" ? b : b?.type === "text" ? b.text : b?.type === "image" ? `[image ${b.attachment?.name || ""}]` : b?.type === "file" ? `[file ${b.attachment?.name || ""}]` : "")).join("");
// …and the same blocks' pictures and files, as a screen draws them (DGO-3651, msg 5797 «הוא לא מציג לי בכלל תמונות»): `text`
// keeps its «[image <name>]» for a terminal; `files` says what each one is — the content address the harness stored it by
// (`sha256:<hex>` → `id`, which the screen's /ui/files/<id> serves), its name, and for a picture its type and size.
// The text form is exactly `blocksText`'s, so a reader can take each one out of `text` by its marker.
function filesOf(blocks) {
  const out = [];
  for (const b of blocks || []) {
    if (!b || (b.type !== "image" && b.type !== "file")) continue;
    const a = b.attachment || {}, m = /^sha256:([a-f0-9]{64})$/.exec(String(a.attachmentId || ""));
    out.push({ kind: b.type, id: m ? m[1] : null, name: a.name || "", marker: `[${b.type} ${a.name || ""}]`,
               ...(b.type === "image" ? { type: a.mediaType || null, w: a.width || null, h: a.height || null } : {}),
               ...(Number.isFinite(a.bytes) ? { bytes: a.bytes } : {}) });
  }
  return out;
}
const withFiles = (ev, blocks) => { const f = filesOf(blocks); if (f.length) ev.files = f; return ev; };
const parseArgs = (s) => { if (typeof s !== "string") return s; try { return JSON.parse(s); } catch { return s; } };

function normalize(ev) {
  const d = ev.data || {};
  const base = { seq: ev.seq, at: ev.time ? new Date(ev.time).toISOString() : null, turn: d.turn, step: d.step };
  const out = [];
  switch (ev.type) {
    case "turn/start": out.push({ ...base, type: "turn.start" }); break;
    case "turn/end": out.push({ ...base, type: "turn.end", reason: d.reason || d.outcome || null }); break;
    case "step/start": out.push({ ...base, type: "step.start" }); break;
    case "step/end": out.push({ ...base, type: "step.end" }); break;
    case "user/message": {
      // the text sits at data.content; data.source.kind says who wrote it — "user" (a person),
      // "plugin" (a background-job notice, a steer's carrier), "agent" (a subagent's hand-back)
      const c = d.content || d.message?.content || [];
      // …and under the id it waited by (the harness keeps it), with the name its sender gave it: the screen knows a
      // waiting message that was read by these, never by its words (two «כן» are two messages) — DGO-3521
      out.push(withFiles({ ...base, type: "user", text: blocksText(c), source: d.source?.kind || null, ...(d.id ? { id: d.id } : {}), ...(d.source?.rpcId ? { rid: d.source.rpcId } : {}) }, c));
      break;
    }
    case "assistant/message": {
      for (const b of d.message?.content || []) {
        if (b.type === "reasoning" && b.text) out.push({ ...base, type: "reasoning", text: b.text });
        else if (b.type === "text" && b.text) out.push({ ...base, type: "assistant", text: b.text });
        else if (b.type === "tool-call") out.push({ ...base, type: "tool.call", id: b.id, name: b.name, args: parseArgs(b.arguments) });
      }
      break;
    }
    case "tool/call":
      if (d.name) out.push({ ...base, type: "tool.call", id: d.callId || d.id, name: d.name, args: parseArgs(d.arguments) });
      break;
    case "tool/result": {
      const m = d.message || d;
      const blocks = (m.content || []).flatMap((b) => (b?.type === "tool-result" ? b.content || [] : [b]));
      const isErr = (m.content || []).some((b) => b?.type === "tool-result" && b.isError) || !!d.isError;
      out.push(withFiles({ ...base, type: "tool.result", id: m.source?.callId || d.callId || null, ok: !isErr, text: blocksText(blocks) }, blocks));
      break;
    }
    // files Azaria hands over at the end of a turn (the harness's `present`): the screen draws them under the answer (DGO-3651)
    case "deliverables/presented": {
      const files = (d.files || []).filter((f) => f && typeof f.path === "string").map((f) => ({ path: f.path, name: f.path.split("/").pop(), about: f.description || "" }));
      if (files.length) out.push({ ...base, type: "given", files });
      break;
    }
    case "llm/retry": out.push({ ...base, type: "retry", provider: d.provider, reason: d.reason || d.failure?.message || null, attempt: d.retry ?? null, of: d.maxRetries ?? null, wait_ms: Number.isFinite(d.delayMs) ? Math.round(d.delayMs) : null }); break;
    case "llm/retry-started": out.push({ ...base, type: "retry.start", attempt: d.retry }); break;
    case "agent/inbox/spliced": {
      // inserted = a steer or queued message reached the agent; an empty splice is the inbox being
      // consumed at a step boundary — bookkeeping, not something a reader needs to see
      const ins = (d.inserted || []).flatMap((i) => i.content || []), txt = blocksText(ins);
      if (txt) out.push(withFiles({ ...base, type: "inbox", target: d.target, text: txt }, ins));
      break;
    }
    case "approval/asked": out.push({ ...base, type: "approval.asked", request: d }); break;
    case "approval/decided": out.push({ ...base, type: "approval.decided", decision: d.decision || d }); break;
    case "goal/change": out.push({ ...base, type: "goal", goal: d.goal || d }); break;
    case "session/title": out.push({ ...base, type: "title", title: d.title || d.value || null }); break;
    case "system/message": break; // the prompt scaffold; never rendered
    case "session-log-deepseek/delivery-accepted": break;
    default: if (ev.type === "session/not-found") out.push({ ...base, type: "error", code: ev.type }); break;
  }
  return out;
}

function normalizeFrame(frame) {
  // assistant-stream frames: live tokens before the durable assistant/message lands
  if (frame.type === "start") return [{ type: "attempt.start", turn: frame.turn, step: frame.step, attempt: frame.attemptId }];
  if (frame.type === "end") return [{ type: "attempt.end", attempt: frame.attemptId }];
  if (frame.type !== "chunk") return [];
  const c = frame.chunk || {};
  const t = c.type || "";
  const text = c.delta ?? c.text ?? c.textDelta ?? null;
  if (/reasoning/.test(t) && typeof text === "string") return [{ type: "delta", kind: "reasoning", text }];
  if (/text/.test(t) && typeof text === "string") return [{ type: "delta", kind: "text", text }];
  if (/tool/.test(t)) return [{ type: "delta", kind: "tool", name: c.name || c.toolName || null, text: typeof text === "string" ? text : "" }];
  if (t === "finish") return [{ type: "attempt.finish", reason: c.reason?.kind || c.reason || null, message: c.reason?.failure?.message || null }];
  return [];
}

// ── HTTP plumbing ───────────────────────────────────────────────────────────────
function authorized(req) {
  const h = req.headers.authorization || "";
  if (!h.startsWith("Bearer ")) return false;
  const a = Buffer.from(h.slice(7)), b = Buffer.from(TOKEN);
  return a.length === b.length && timingSafeEqual(a, b);
}
async function readBody(req, limit = 64 << 20) {
  const chunks = []; let n = 0;
  for await (const c of req) { n += c.length; if (n > limit) throw new Fail(413, "too-large", "body too large"); chunks.push(c); }
  return Buffer.concat(chunks);
}
async function jsonBody(req) {
  const b = await readBody(req, 8 << 20);
  if (!b.length) return {};
  try { return JSON.parse(b.toString("utf8")); } catch { throw new Fail(400, "bad-json", "body is not JSON"); }
}
function sse(res) {
  res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", connection: "keep-alive", "x-accel-buffering": "no" });
  res.write(":ok\n\n");
  const send = (type, data, id) => { res.write(`${id !== undefined ? `id: ${id}\n` : ""}event: ${type}\ndata: ${JSON.stringify(data)}\n\n`); };
  const keep = setInterval(() => { try { res.write(":ping\n\n"); } catch {} }, 15000);
  return { send, close: () => { clearInterval(keep); try { res.end(); } catch {} } };
}

// ── A SESSION'S MODEL IS ITS OWN (DGO-1731, 2026-11-11) ─────────────────────────────────────────────
// The harness's `session/selectModel` (what its web model picker sends) also rewrites the office's DEFAULT
// model (`agent-default-model`). That default decides two things for the whole office: the model every
// new session starts on, and the default preset (tools/llm-routes.mjs pairs the lean local one with a local
// default). Through this door a model is set for ONE session: an
// errand, a test, `dgo agent model <id> --set`. Until now the office's default moved with it, unseen. Measured
// on the HP 2026-11-11: two such calls (03:5x and 07:2x UTC) moved it from qwen3:1.7b to DeepSeek and then to the
// Dell's qwen3:4b, so every new session started on whatever the last caller tried. So the door puts the default
// back after it selects, unless the request asks for the office's default too (`default: true`). The harness's own
// web picker is untouched: a person who chooses there still chooses the default, as the harness means. Azaria's
// screen (ui.mjs) chooses one conversation's model, and goes through this guard (selectSessionModelSoon, DGO-3645).
// Harness 0.2.x keeps that default somewhere else (DGO-3188): not in `$DSH_HOME/settings.yaml`, which it no longer
// has, but as a row of the profile's patch layer, `$DSH_HOME/profiles/<profile>/cordis.patch.yml` — `- id:
// agent-default-model` with the values under its `config:` (tools/llm-routes.mjs reads it there, EXU-64). Until
// then this guard read «no default» before and after every selection, answered `kept`, and put nothing back:
// on the HP, 2026-12-10 05:47, one `--set` moved the office's default to the Dell's 16k route for two hours.
// And then the put-back reached the FILE and not the harness (DGO-3645, msg 5763). Harness 0.2.x holds the default in
// memory as well: its config editor (dsh-config-editor `edit`) sets the plugin's config first and writes the layer
// after, both under ITS writer lock, `<profile>/package.json.lock` (dsh-atomic-write `withFileLock`). The door wrote the
// layer back under another lock, and the harness's watcher (dsh-hmr `watchConfig`) reloads only a text that differs
// from the one it loaded last — the put-back was that very text. So the door said «restored» while every new session
// started on the session's model: on the HP, 2026-12-18 04:53–06:12Z, the layer named glm/glm-5.4 and the harness
// glm-coding/glm-5.3-flash, until a hand edit of the layer made it reload; a glm-5.3 session in the group moved the
// whole office to Gemini the same way (msg 5744). Now nothing is put back, because nothing is saved: the door holds the
// harness's own writer lock across a session's selection. The harness waits for that lock 2 s (DEFAULT_LOCK_WAIT_MS),
// gives up, and saves nothing — not in memory, not in the layer — and logs «model selection changed for the Session but
// the default was not saved». What the answer says of the default is read off the harness's catalog, the default a new
// session really starts on, before and after; never off the file. While the door holds the lock, every other settings
// write of the harness waits too (2 s, then fails): 3.5 s a selection, a selection a few times a day. A request with
// `default: true` takes no lock: the harness saves it, as asked. A save that waited past the hold (the harness busy)
// is seen in the catalog after the door lets go, and the default is put back the way an operator does it; the door
// watches 10 s more behind its answer, for a save later still. Another conversation's selection takes that watch over
// and does not wait for it; one that sets the default waits it out (guardDefault, DGO-4632).

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// the harness's writer lock: `withFileLock(join(profile.dir, "package.json"))`, a `wx` sibling holding its owner's pid
const HARNESS_LOCK = () => `${process.env.DSH_HOME || "/data/dsh"}/profiles/${process.env.DSH_PROFILE || "bina"}/package.json.lock`;
// how long the lock is held after the harness answers: its background save waits 2 s for it, then gives up
const MODEL_HOLD_MS = 3500;
// how long the door waits for the lock when one of the harness's own writes holds it (those take milliseconds)
const LOCK_WAIT_MS = 5000;
// how long the default is read after the lock is let go: a save that waited past the hold (its process was busy) takes
// the lock within 200 ms of it (the harness's longest retry), and is then reported, not hidden
const LATE_SAVE_MS = 1000;
// how long a selection that asked to be the default is read for, until the harness's background save lands
const ASKED_SAVE_MS = 5000;
// how long the default is watched behind a selection's answer: a save that waited longer still (the harness busy for
// seconds), or a put-back whose own save was late. Another conversation's selection does not wait for it (guardDefault)
const GUARD_MS = 10000;

/** Whether the lock's record (`<pid>\n`) names a writer that is gone: the harness's `holderExited`, except that this
 *  door's own pid counts as gone — the door asks for the lock only while it holds none (one selection at a time), so
 *  its pid there is a door's of an earlier life of this container, whose pids a restart hands out again. */
function lockHolderGone(record) {
  if (!/^\d+\n$/.test(record)) return false;
  const pid = Number(record.trim());
  if (pid === 0 || pid > 2147483647) return false;
  if (pid === process.pid) return true;
  try { process.kill(pid, 0); return false; } catch (e) { return e.code === "ESRCH"; }
}

/** The harness's `takeOverExitedLock`, on the same claim file: contenders that read the same dead record serialize on
 *  `<lock>.takeover-<sha256(record)[:16]>`, and under it the record is read again before the lock is removed — so the
 *  door never removes a lock the harness took after the dead one, nor the harness the door's. → whether it removed it. */
function takeOverGoneLock(lock) {
  const read = () => { try { return readFileSync(lock, "utf8"); } catch { return undefined; } };
  const record = read();
  if (record === undefined || !lockHolderGone(record)) return false;
  const claim = `${lock}.takeover-${createHash("sha256").update(record).digest("hex").slice(0, 16)}`;
  try { writeFileSync(claim, `${process.pid}\n`, { flag: "wx", mode: 0o600 }); } catch { return false; }
  try {
    if (read() !== record || !lockHolderGone(record)) return false;
    try { rmSync(lock, { force: true }); return true; } catch { return false; }
  } finally { try { rmSync(claim, { force: true }); } catch {} }
}

/** Take the harness's writer lock the way the harness takes it: `wx`, its holder's pid on the one line, a lock whose
 *  holder is gone taken over (takeOverGoneLock). → the path to give back (releaseHarnessLock); throws 409 when a live
 *  writer holds it past the wait, and then nothing is selected (a selection without it would move the office's default). */
async function takeHarnessLock() {
  const lock = HARNESS_LOCK();
  for (let wait = 20, until = Date.now() + LOCK_WAIT_MS; ; wait = Math.min(wait * 2, 200)) {
    try { writeFileSync(lock, `${process.pid}\n`, { flag: "wx", mode: 0o600 }); return lock; } catch (e) {
      if (e.code !== "EEXIST") throw new Fail(500, "model/settings-lock", `the harness's settings lock could not be taken (${e.code || e.message}); nothing was selected`);
    }
    if (takeOverGoneLock(lock)) continue;
    if (Date.now() >= until) {
      let holder = "?";
      try { holder = readFileSync(lock, "utf8").trim() || "?"; } catch {}
      throw new Fail(409, "model/settings-busy", `the harness's settings are being written (pid ${holder} holds ${lock}); nothing was selected — try again`);
    }
    await sleep(wait);
  }
}
function releaseHarnessLock(lock) {
  try { rmSync(lock, { force: true }); } catch (e) { console.error(`[model] the harness's settings lock ${lock} was not removed (${e.code || e.message})`); }
}

/** The harness's default model — what a new session starts on — as {provider, model, effort}, or null unread. Its
 *  calls (and the selection's) are given short timeouts: some run while the door holds the harness's settings. */
async function harnessDefault(call) {
  try {
    const d = (await call("session/modelCatalog", {}, 10000))?.default;
    return d && d.provider && d.model ? { provider: String(d.provider), model: String(d.model), effort: d.reasoningEffort ? String(d.reasoningEffort) : null } : null;
  } catch { return null; }
}

/** Put the office's default back the way an operator does (`--set … --default`, on a session of its own): a blank
 *  session, `before` selected on it with no lock held — the harness saves it as the default — read until the catalog
 *  names it, the session archived. For a save that came after the hold (its harness busy): without it, a selection
 *  from Azaria's screen, answered before, would leave the whole office on one conversation's model, said only in a
 *  log. → the put-back session's id once the harness took its selection (its save is then on its way), or "" when
 *  none was made (no session opened, the selection refused — the door's log says which). `still`, asked once the session
 *  is open (up to half a minute, on a loaded machine): false when somebody chose meanwhile, and then nothing is selected. */
async function putDefaultBack(call, before, title = "DGO-3645: the office's default model, put back after a late save", still = null) {
  const back = (e) => e && e.provider === before.provider && e.model === before.model && (e.effort || null) === (before.effort || null);
  let k = "", made = false;
  try {
    k = String((await call("session/create", { request: { cwd: OFFICE } }, 20000))?.sessionId || "");
    if (!k) throw new Error("the harness opened no session");
    await call("session/rename", { request: { sessionId: k, title } }, 10000).catch(() => {});
    if (still && !(await still())) throw new Error("the default was chosen anew meanwhile, or could not be read");
    await call("session/selectModel", { request: { sessionId: k, provider: before.provider, model: before.model, ...(before.effort ? { reasoningEffort: before.effort } : {}) } }, 20000);
    made = true;
    for (const until = Date.now() + ASKED_SAVE_MS; !back(await harnessDefault(call)) && Date.now() < until;) await sleep(250);
  } catch (e) {
    console.error(`[model] the office's default was not put back to ${before.provider}/${before.model} (${e.message})`);
  } finally {
    if (k) await call("workspace/archiveSession", { request: { sessionId: k } }, 10000).catch(() => {});
  }
  return made ? k : "";
}

/** THE OFFICE'S MODEL, CHOSEN IN AZARIA'S SETTINGS (DGO-4344 stage 2; the owner, msg 8549: «כל הרעיון היה שאוכל להגדיר
 *  פה את המודלים»). The screen's «המודל של הלשכה» says the office's model and could only show it; this is the write
 *  path behind it — one setting for the whole office, the harness's own default (agent-default-model), put the way an
 *  operator does it: a blank session of its own, its model selected and the harness's background save of the default
 *  read back from the catalog, the session archived — putDefaultBack's own road. It answers only when the catalog
 *  really names the model asked for (what a new conversation will start on); anything else is a refusal, never a
 *  «saved». One at a time, on the model turn every selection in this door shares. */
async function setOfficeModel(b) {
  const provider = String((b && b.provider) || ""), model = String((b && b.model) || ""), asked = b && b.effort ? String(b.effort) : null;
  if (!provider || !model) throw new Fail(400, "model", "provider and model are required");
  const fail = (status, code, message) => Object.assign(new Error(message), { status, code });
  const cat = await rpc("session/modelCatalog", {}, 20000).catch(() => null);
  const group = cat && Array.isArray(cat.groups) ? cat.groups.find((g) => g.id === provider) : null;
  const m = group && Array.isArray(group.models) ? group.models.find((x) => x.id === model) : null;
  if (!m) throw fail(400, "model/no-model", `the catalog holds no ${provider}/${model}`);
  const levels = Array.isArray(m.reasoning?.efforts) ? m.reasoning.efforts.filter((e) => e && e.id) : [];
  if (asked && !levels.some((e) => e.id === asked)) throw fail(400, "model/effort", `${provider}/${model} has no thinking level «${asked}»`);
  const effort = asked || startLevel(provider, m) || null;
  const want = { provider, model, effort };
  const names = (e) => !!e && e.provider === provider && e.model === model && (e.effort || null) === (effort || null);
  const run = inModelTurn("default", async () => {
    const k = await putDefaultBack(rpc, want, "עזריה: המודל של הלשכה נבחר מההגדרות");
    const now = await harnessDefault(rpc);
    if (!names(now)) throw fail(502, "model/not-saved", `the office's default was not saved: the catalog names ${now ? `${now.provider}/${now.model}` : "nothing"}; nothing was changed`);
    return { office_default: now, ...(k ? { session: k } : {}) };
  });
  modelTurn = run.then(() => {}, () => {});
  return run;
}

/** THE DEFAULT HAS A LEVEL OF ITS OWN (DGO-3921, msg 6712 and 7139: «ברמת המוצר ברירת מחדל מתחיל אקסטרה»). The harness
 *  keeps a default with no level as the provider's own, and every conversation of Azaria's started on that. Once, after
 *  this door starts: a default that names no level gets the DGO's (model-facts.mjs startLevel). One that names a level —
 *  a person chose it — stays. It is the default that carries it, so a new conversation asks for no selection of its own
 *  (each holds the harness's settings 3.5 s, and the next one waits for that). → the level it set, "" when there is
 *  nothing to set; it throws when it could not find out or could not set it, so levelAtStart asks again (`put`: it tried). */
async function levelOfDefault(call) {
  const cat = await call("session/modelCatalog", {}, 20000), d = cat?.default;
  if (!d || !d.provider || !d.model) throw new Error("the catalog names no default yet");
  if (d.reasoningEffort) return "";
  const group = (cat.groups || []).find((g) => g.id === d.provider);
  if (!group) throw new Error(`the catalog holds no models of ${d.provider} yet`);
  const effort = startLevel(d.provider, group.models?.find((m) => m.id === d.model));
  if (!effort) return "";
  const run = inModelTurn("default", async () => {
    const now = await harnessDefault(call);                                 // its turn came: somebody may have chosen meanwhile
    if (!now) throw new Error("the default could not be read again");
    const same = (x) => !!x && !x.effort && x.provider === d.provider && x.model === d.model;
    if (!same(now)) return "";
    const k = await putDefaultBack(call, { ...now, effort }, "DGO-3921: the office's default model, on its thinking level", async () => same(await harnessDefault(call)));
    if (!k) throw Object.assign(new Error("its level could not be set (the line above says why)"), { put: true });
    console.log(`[model] the office's default ${d.provider}/${d.model} named no thinking level: it is «${effort}» now (on ${k}, archived)`);
    return effort;
  });
  modelTurn = run.catch(() => {});
  return run;
}

/** …asked until the harness answers: on a loaded machine its catalog came up minutes after this door (the HP, 2026-12-23:
 *  «sessionController is unavailable» at 60 s), and one look alone left the default as it was. A setting that fails is
 *  tried three times, not twenty: each opens a session. */
async function levelAtStart(call, tries = 20, pause = 60000) {
  for (let n = 1, puts = 0; ; n += 1) {
    try { return await levelOfDefault(call); } catch (e) {
      if (e.put) puts += 1;
      if (n >= tries || puts >= 3) { console.error(`[model] the default's level was not set, asked ${n} times: ${e.message}`); return ""; }
    }
    await sleep(pause);
  }
}

/** Behind a selection's answer, inside its turn: the catalog read every 500 ms for GUARD_MS, and the default put back
 *  if it comes to name the selection after all. A put-back whose own save is still on its way (`pending`) is waited
 *  for, not repeated: only a default seen back and then moved again is put back again, twice at most. A person who
 *  picks this very model in the harness's own picker within those 10 s is read as the late save (accepted: a
 *  selection's own model, in seconds, from the one picker that saves).
 *  Another conversation's selection does not wait the 10 s out (DGO-4632: four conversations opened together, 15.6 s
 *  more for each): once the default is seen in its place, what is still watched is handed to it (`modelWatch`), and
 *  its own watch goes on with both (so what was handed is looked at once more when that selection lets the lock go,
 *  a few seconds past its 10 s, and a person's own pick of that very model in between is read as the late save too). Whoever sets the default itself does wait: a late save would undo what they set.
 *  `sels`: the selections watched, each `{provider, model, effort, id, until}`. */
async function guardDefault(call, before, sels, pending) {
  const back = (e) => e.provider === before.provider && e.model === before.model && (e.effort || null) === (before.effort || null);
  let tries = 0;
  for (; sels.length; await sleep(500)) {
    const looked = sels;                             // the last look at a selection comes after its time, not up to 500 ms before it
    sels = sels.filter((s) => Date.now() < s.until);
    const now = await harnessDefault(call);
    if (!now) continue;
    if (back(now)) {
      pending = false;
      if (modelLine[0] === "session") { modelWatch = sels.length ? { before, sels } : null; return; }
      continue;
    }
    const sel = looked.find((s) => namesModel(now, s));
    if (pending || tries >= 2 || !sel) continue;
    tries += 1;
    const k = await putDefaultBack(call, before);
    pending = !!k;                                   // made: its save is on its way; not made: tried again, once
    console.error(`[model] session ${sel.id} on ${sel.provider}/${sel.model}: the harness saved it as the office's default after the answer — ${k ? `put back on ${k}, archived` : "not put back yet (the line above says why)"}`);
  }
}
/** Whether the default `e` names the selection `sel` (one with no level of its own matches any level). */
function namesModel(e, sel) {
  return e.provider === sel.provider && e.model === sel.model && (!sel.effort || e.effort === sel.effort);
}

/** Select one session's model; the office's default moves only when `b.default === true` (A SESSION'S MODEL IS ITS
 *  OWN). One selection at a time in this process, so two never hold the lock or read «before» across each other.
 *  `call` is the harness's RPC; `selected(err)`, when given, is told as soon as the harness has selected (null) or
 *  refused (its error), before the hold. The answer is the route's, and its `default` says only what was measured:
 *  "kept" (the harness names the default from before), "restored" with why (the harness saved this selection after
 *  the hold all the same, and the default was put back — putDefaultBack), "changed" with why ("asked"; somebody
 *  else's choice, left as it is; or a late save whose put-back did not land), "unknown" with why (the catalog could
 *  not be read, or a save that was asked for had not landed). */
let modelTurn = Promise.resolve();
const modelLine = [];     // who waits for the turn, in order: "session" (one conversation's model) or "default" (the office's)
let modelWatch = null;    // what a watch handed to the selection after it: {before, sels} (guardDefault)
/** `work` when its turn comes. The caller sets `modelTurn` to what ends the turn, in the same breath. */
function inModelTurn(kind, work) {
  modelLine.push(kind);
  return modelTurn.then(() => { modelLine.shift(); return work(); });
}
function selectSessionModel(call, id, b, selected) {
  let behind = null;   // the watch behind its answer (guardDefault): the turn ends with it, not with the answer
  const run = inModelTurn(b.default === true ? "default" : "session", () => selectOne(call, id, b, selected, (p) => { behind = p; }));
  modelTurn = run.then(() => behind, () => behind).catch(() => {});
  return run;
}
/** The same for Azaria's screen (ui.mjs): answered once the harness has selected or refused, while the hold and the
 *  reading of the default go on behind it — the person's first message does not wait the 3.5 s. (A selection made
 *  seconds after another still waits for that one's hold.) */
function selectSessionModelSoon(call, id, b) {
  return new Promise((resolve, reject) => {
    selectSessionModel(call, id, b, (e) => (e ? reject(e) : resolve(null))).then(resolve, reject);
  });
}
async function selectOne(call, id, b, selected = () => {}, behind = () => {}) {
  const asked = b.default === true;
  const sel = { provider: String(b.provider), model: String(b.model), effort: b.effort ? String(b.effort) : null };
  const request = { sessionId: id, provider: b.provider, model: b.model, ...(b.effort ? { reasoningEffort: b.effort } : {}) };
  const said = (e) => `${e.provider}/${e.model}${e.effort ? `@${e.effort}` : ""}`;
  const same = (a, c) => a.provider === c.provider && a.model === c.model && (a.effort || null) === (c.effort || null);
  const names = (e) => namesModel(e, sel);
  const handed = modelWatch;                                       // the watch of the selection before this one, now this one's
  modelWatch = null;
  const saved = (e) => names(e) || !!handed?.sels.some((s) => namesModel(e, s));   // a late save: this selection's, or a handed one's
  const select = async () => {
    try { await call("session/selectModel", { request }, 20000); } catch (e) { selected(e); throw e; }
    selected(null);
  };
  let before = await harnessDefault(call), now, back = null, whose = "this";
  if (asked) {
    await select();
    // the harness saves in the background: read until it names the selection
    now = await harnessDefault(call);
    for (const until = Date.now() + ASKED_SAVE_MS; now && !names(now) && Date.now() < until;) { await sleep(250); now = await harnessDefault(call); }
  } else {
    // under the lock even when the selection is the default's own model: a person's choice in the harness's own picker
    // a moment before would otherwise be saved over
    try {
      const lock = await takeHarnessLock();
      try {
        before = (await harnessDefault(call)) || before || handed?.before;   // read again under the lock: no save of the harness lands now
        if (before && handed && !same(before, handed.before) && handed.sels.some((s) => namesModel(before, s))) before = handed.before;   // …one landed just before it
        try { await select(); } finally {
          // held through the harness's background save even when the call failed: it may have selected before it did
          await sleep(MODEL_HOLD_MS);
        }
      } finally { releaseHarnessLock(lock); }
    } catch (e) {
      if (handed) behind(guardDefault(call, handed.before, handed.sels, false));   // not selected: what was handed is watched on
      throw e;
    }
    now = await harnessDefault(call);
    for (const until = Date.now() + LATE_SAVE_MS; now && before && same(now, before) && Date.now() < until;) { await sleep(250); now = (await harnessDefault(call)) || now; }
    if (now && before && !same(now, before) && saved(now)) {          // saved all the same, after the hold: put back
      if (!names(now)) whose = "an earlier";
      back = await putDefaultBack(call, before);
      now = (await harnessDefault(call)) || now;
    }
    // …and watched behind the answer, for a save later still and for a put-back whose own save is late — not for the
    // default's own model, whose save is the default it has (the next selection then need not wait)
    const sels = [...(handed?.sels || []), { ...sel, id, until: Date.now() + GUARD_MS }].filter((s) => before && !same(before, s));
    if (sels.length) behind(guardDefault(call, before, sels, !!back && !(now && same(now, before))));
  }
  const late = `the harness saved ${whose} selection as the office's default after the door let its settings go (${MODEL_HOLD_MS / 1000} s)`;
  const kept = !now ? { default: "unknown", why: "the harness's model catalog could not be read after the selection" }
    : asked ? (!names(now) ? { default: "unknown", why: `asked, but after ${ASKED_SAVE_MS / 1000} s the default still names ${said(now)}` }
      : before && same(now, before) ? { default: "kept" } : { default: "changed", why: "asked" })
    : !before ? { default: "unknown", why: "the harness's model catalog could not be read before the selection" }
    : same(now, before) ? (back ? { default: "restored", why: `${late}; put back (on ${back}, archived)` } : { default: "kept" })
    : saved(now) ? { default: "changed", why: `${late}; ${back ? `the put-back on ${back} had not landed — watched behind this answer` : "it could not be put back yet (the door's log says why) — tried again behind this answer"}` }
    : { default: "changed", why: `the default names ${said(now)}, not this selection; left as it is` };
  if (!asked && kept.default !== "kept" && kept.default !== "unknown") console.error(`[model] session ${id} on ${said(sel)}: the office's default — ${kept.default}: ${kept.why}`);
  return { id, provider: b.provider, model: b.model, effort: b.effort || null, ...kept, office_default: now };
}

// ── routes ──────────────────────────────────────────────────────────────────────
async function health(deep, engine = "") {
  const t0 = Date.now();
  // on «claude» (or asked `?engine=claude`: the group's session there, DGO-3143), the Claude app's cap of running turns
  const turns = engines.turns(engine);
  let harness = "down", ms = null;
  try {
    const r = await fetch(`${HARNESS}/`, { redirect: "manual", signal: AbortSignal.timeout(4000) });
    harness = r.status ? "up" : "down"; ms = Date.now() - t0;
  } catch { /* down */ }
  // The timeline lane reports itself here rather than through a second probe: an office that
  // cannot see the agent on כל מקביל should be able to ask this container why, in one GET.
  const timeline = await ledger().then((m) => m.ledgerStatus())
    .catch((e) => ({ available: false, reason: String(e?.code ?? e?.message ?? e) }));
  const out = { ok: harness === "up", provider: process.env.DGO_APP_ID || "azaria", version: VERSION, harness, harness_ms: ms, uptime_s: Math.round((Date.now() - STARTED) / 1000), stream: !!WS, timeline, ...((await turns) || {}) };
  if (deep && harness === "up") {
    const t1 = Date.now();
    try { const items = await live.sessions(true); out.sessions = items.filter((x) => !x.stale).length; out.list_ms = Date.now() - t1; out.live_model = live.ready; } catch (e) { out.ok = false; out.list_error = e.message; }
  }
  return out;
}

async function route(req, res) {
  const url = new URL(req.url, "http://x");
  const p = url.pathname.replace(/\/+$/, "") || "/";
  const q = url.searchParams;
  if (req.method === "GET" && p === "/healthz") return [200, { ok: true }];   // this door is up: the office's one address for it (G134)
  if (req.method === "GET" && p === "/v1/health") { const h = await health(q.get("deep") === "1", q.get("engine") || ""); return [h.ok ? 200 : 502, h]; }
  // What this door declares it can do (app.schema.json `limits`), read as /v1/health is: no token, nothing secret. Its own
  // harness has no cap of running turns; a message with `steer: true` enters the running turn at its next step (`prompt`).
  // what is left at every provider, for the bar of Sky City (tanks.mjs, msg 9469): asked by the herd without a token, as every
  // question about an app is, and it holds no key, no account and no conversation
  if (req.method === "GET" && p === WORLD) return [200, tanks.world()];
  if (req.method === "GET" && p === TANKS) return [200, await tanks.tanks()];
  if (req.method === "GET" && p === "/v1/limits") return [200, { concurrency: null, headless: true, steer: true, receipts: true, first_words: "stream" }];
  // the screen of עזריה and its door (ui.mjs): behind the office's sign-in, not this token
  const named = /^\/(?:ui|v1)\/sessions\/([A-Za-z0-9_.-]+)/.exec(p);
  if (named && forget.deleted(named[1])) throw new Fail(404, "session/deleted", `session ${named[1]} was deleted`);   // by either door (DGO-4614)
  if (await ui(req, res, p, q)) return null;
  // ── the office timeline's lane (SPAN_SOURCE_BINA, apps/azaria/app.json) ─────────────────────
  // Deliberately outside the token gate, and read-only on purpose: an any-concurrency span source
  // is a bare GET — it holds no credential for any app, which is exactly how INDOX's lane is
  // served too (`apps/any-concurrency/docs/custom-sources.md`). The rows are the agent's
  // own activity with every excerpt bounded, it is reachable only from the office network and the
  // docker host's loopback, and it answers `history_from` so a window it cannot cover reads as
  // "the store starts here" rather than as silence.
  if (req.method === "GET" && (p === "/timeline/spans" || p === "/v1/timeline/spans")) {
    const limit = Math.max(1, Math.min(50000, Number(q.get("limit") || 20000)));
    const since = Number(q.get("since") || 0);
    const hours = Number(q.get("hours") || 0);
    const store = await ledger();
    return [200, await store.readSpans({ dir: store.ledgerDir(), ...(since > 0 ? { since } : hours > 0 ? { hours } : {}), limit })];
  }
  // (The seder door, POST /v1/seder/<cycle>, the n8n clock's one verb, was removed with the whole feature: the owner,
  // msgs 1954–1955, 2026-11-26 — «תמחק את כל העניין הזה של הסדרים … תנקה ותמחק מכל מקום». Its records are archived on
  // the Dell, data/archive/sedarim-20261126.)
  if (!authorized(req)) throw new Fail(401, "auth", "missing or wrong Bearer token");
  if (await engines.handle(req, res, p)) return null;                      // GET / PUT /v1/engine
  if (await opening.handle(req, res, p, jsonBody)) return null;            // GET / POST /v1/opening (DGO-3143)
  if (p === "/v1/settings" && req.method === "GET") return [200, await settingsView()];      // in force: who set each part, and what is wrong
  if (p === "/v1/faces" && (req.method === "GET" || req.method === "PUT")) {  // the model of each face (faces.mjs)
    try { return [200, req.method === "PUT" ? await faces.set(await jsonBody(req)) : await faces.read()]; }
    catch (e) { throw e.status ? new Fail(e.status, e.code, e.message) : e; }
  }
  // ── collections
  if (req.method === "GET" && p === "/v1/sessions") {
    const own = await listSessions(q.get("fresh") === "1"), claudes = await engines.list(url.search);
    if (!shelf.stream) await Promise.race([shelf.ensure(), new Promise((r) => setTimeout(r, 1000))]);      // `archived`, as a Claude conversation says it (DGO-4668)
    return [200, { sessions: [...own.map((s) => (shelf.archived.has(s.id) ? { ...s, archived: true } : s)), ...claudes.sessions], partial: live.partial || !claudes.ok }];
  }
  if (req.method === "POST" && p === "/v1/sessions") {
    const b = await jsonBody(req);
    const claudeApp = engines.claudeFor(b);                                 // the office's default engine is its Claude app
    if (claudeApp) return await engines.create(claudeApp, b);
    const created = await rpc("session/create", { request: { cwd: b.cwd || OFFICE, ...(b.preset ? { agentPreset: b.preset } : {}) } });
    const id = created.sessionId;
    if (b.title) await rpc("session/rename", { request: { sessionId: id, title: String(b.title) } }).then(() => ui.named(id, String(b.title)), () => {});
    if (b.text || (b.files && b.files.length)) await prompt(id, b.text, b.files, false);
    live.refreshSoon();
    return [201, { id, preset: created.agentPreset || null }];
  }
  if (req.method === "GET" && p === "/v1/models") {
    // on «claude» the default engine's own catalog rides beside the harness's groups as `models` (engine.mjs);
    // `?engine=claude` asks for the Claude app's on any default (the group's «/sonnet», DGO-3134)
    const [catalog, models] = await Promise.all([rpc("session/modelCatalog", {}), engines.models(q.get("engine") || "")]);
    // `refusingProviders`: who answers every request with a refusal now (refused.mjs), beside the harness's own
    // `routableProviders`, which stays as it is: the group's buttons under a refusal do not offer one (DGO-3360)
    return [200, withFacts({ ...catalog, ...(models ? { models } : {}), refusingProviders: refusals.list() })];      // each provider's Hebrew name, each model's score
  }
  if (req.method === "GET" && p === "/v1/presets") return [200, await rpc("agentPresets/list", {})];
  if (req.method === "GET" && p === "/v1/permissions") return [200, await rpc("permissionPresets/catalog", {})];
  if (req.method === "GET" && p === "/v1/search") {
    const query = q.get("q") || "";
    if (!query) throw new Fail(400, "query", "q is required");
    // what was said, by any part of a word (search.mjs): only conversations a person has in his list, each with its title
    const title = new Map((await listSessions(false)).map((r) => [r.id, r.title]));
    const got = await search.search(query, { ids: title.keys() });
    return [200, { ...got, items: got.items.map((i) => ({ ...i, title: i.title || title.get(i.sessionId) || null })) }];
  }
  if (req.method === "GET" && p === "/v1/watch") { await watch(res, q); return null; }

  // ── what a step opened: a picture, a sound or a video, for the app that shows him at work (ui.mjs mediaOf, DGO-4639)
  const shown = req.method === "GET" && p.match(/^\/v1\/sessions\/([A-Za-z0-9_.-]+)\/media\/([A-Za-z0-9_.-]{1,120})$/);
  if (shown) {
    const claude = engines.isClaudeId(shown[1]), id = claude ? shown[1] : await resolveId(shown[1]);
    if (!claude && forget.deleted(id)) throw new Fail(404, "session/deleted", `session ${id} was deleted`);
    const file = mediaOf(claude ? await engines.events(id, 60) : await snapshotEvents(id, 60), shown[2], claude ? OFFICE : "");
    const his = claude && !file && await engines.media(id, shown[2]).catch((e) => { throw e.status ? new Fail(e.status, e.code, e.message) : e; });     // a file of the Claude app's own container (its /tmp)
    await (his ? serveBytes(req, res, his, q.has("small")) : serveGiven(req, res, file, q.has("small"), true));
    return null;
  }

  // ── one session
  const m = p.match(/^\/v1\/sessions\/([A-Za-z0-9_.-]+)(?:\/([a-z]+))?(?:\/([a-z]+))?$/);
  if (!m) throw new Fail(404, "route", `no route ${req.method} ${p}`);
  if (engines.isClaudeId(m[1])) { await engines.forward(req, res, p, url.search, m[1]); return null; }   // the Claude app's
  const id = await resolveId(m[1]);
  const sub = m[2] || "", act = m[3] || "";
  if (forget.deleted(id)) throw new Fail(404, "session/deleted", `session ${id} was deleted`);          // named by a prefix
  if (!sub && req.method === "DELETE") return [200, await deleteSession(id)];

  if (!sub && req.method === "GET") {
    if (!live.listAt) await live.refreshList(true);                       // who its helpers are comes with the list: its cost is told whole or not yet
    const s = (await listSessions(q.get("fresh") === "1")).find((x) => x.id === id);
    if (!s) throw new Fail(404, "session", `no session ${id}`);
    // its turns, counted by the harness for this one session (read without activating it, as `subagents` below) — on a
    // fresh read (`?fresh=1`: `dgo agent show`, which reads the whole list afresh anyway) or when asked (`?turns=1`);
    // never on the cached read the relay makes every second while a turn runs
    if (s.turns === null && (q.get("fresh") === "1" || q.get("turns") === "1")) s.turns = turnsOf((await rpc("session/projections", { request: { sessionId: id } }, 3000).catch(() => null))?.values);
    return [200, s];
  }
  if (sub === "messages" && req.method === "POST") {
    const b = await jsonBody(req);
    if (b.wake !== undefined && typeof b.wake !== "boolean") throw new Fail(400, "wake", "wake is true or false");
    if (b.wake === false) { await leave(id, b); return [202, { accepted: true, id, waits: true }]; }
    await prompt(id, b.text, b.files, !!b.steer);
    return [202, { accepted: true, id }];
  }
  if (sub === "messages" && req.method === "GET") {
    const limit = Math.max(1, Math.min(500, Number(q.get("limit") || 20)));
    const events = await snapshotEvents(id, limit);
    return [200, { id, has_more: false, events }];
  }
  if ((sub === "changes" && req.method === "GET") || (sub === "undo" && req.method === "POST")) {
    try { return [200, { id, ...(sub === "undo" ? await changes.undo(id, await jsonBody(req)) : q.get("file") ? await changes.diff(id, Number(q.get("turn")), q.get("file")) : { turns: changes.turns(id) }) }]; }
    catch (e) { throw e.status ? new Fail(e.status, e.code, e.message) : e; }
  }
  if (sub === "events" && req.method === "GET") { await follow(res, id, q); return null; }
  if (sub === "cancel" && req.method === "POST") { await rpc("session/cancel", { request: { sessionId: id } }); return [202, { accepted: true, id }]; }
  if (sub === "rename" && req.method === "POST") {
    const b = await jsonBody(req);
    if (!b.title) throw new Fail(400, "title", "title is required");
    await rpc("session/rename", { request: { sessionId: id, title: String(b.title) } }); ui.named(id, String(b.title)); live.refreshList(true);
    return [200, { id, title: String(b.title) }];
  }
  if ((sub === "archive" || sub === "unarchive") && req.method === "POST") {
    const r = await archiveSession(id, sub === "archive"); live.refreshList(true);
    return [200, r];
  }
  if (sub === "fork" && req.method === "POST") {
    const b = await jsonBody(req);
    const v = await rpc("session/fork", { request: { sessionId: id, ...(b.at_seq !== undefined ? { atSeq: Number(b.at_seq) } : {}) } });
    live.refreshList(true);
    return [201, { id: v?.sessionId || v, forked_from: id }];
  }
  if (sub === "upload" && req.method === "POST") {
    const name = q.get("name") || "upload.bin";
    // `type=image/…` (DGO-3651): the bytes are a PICTURE — the harness normalizes it and the attachment it answers enters a
    // message as that picture (a group photo the relay hands on), not as a file the model reads as text
    const type = /^image\/[a-z0-9.+-]+$/.test(q.get("type") || "") ? q.get("type") : "";
    const { receipt, attachment } = await uploadTo(id, name, type, await readBody(req));
    return [201, { id, receipt, attachment }];
  }
  if (sub === "command" && req.method === "POST") {
    const b = await jsonBody(req);
    if (!b.line || !String(b.line).startsWith("/")) throw new Fail(400, "line", "line must start with /");
    const v = await rpc("commands/execute", { agentId: id, line: String(b.line), submittedAttachments: (b.receipts || []).map((r) => ({ type: "file", receiptId: r })) });
    return [200, { id, result: v === undefined ? null : v }];
  }
  if (sub === "commands" && req.method === "GET") return [200, { id, commands: await rpc("commands/list", { agentId: id }) }];
  if (sub === "model" && req.method === "POST") {
    const b = await jsonBody(req);
    if (!b.provider || !b.model) throw new Fail(400, "model", "provider and model are required");
    const r = await selectSessionModel(rpc, id, b); live.noteSelection(id, b);   // A SESSION'S MODEL IS ITS OWN, above
    live.refreshList(true);
    return [200, r];
  }
  if (sub === "preset" && req.method === "POST") {
    const b = await jsonBody(req);
    if (!b.preset) throw new Fail(400, "preset", "preset is required");
    await rpc("agentPresets/select", { agentId: id, agentPreset: String(b.preset) }); live.refreshList(true);
    return [200, { id, preset: b.preset }];
  }
  // DeepSeek Harness 0.2.x has named subagents and no `subagents/list`: the session projects its own
  // catalog (`subagentCatalog`), read here without activating the session.
  if (sub === "subagents" && req.method === "GET") {
    const p = await rpc("session/projections", { request: { sessionId: id } });
    return [200, { id, subagents: p?.values?.subagentCatalog ?? [] }];
  }
  if (sub === "goal") {
    if (req.method === "GET") return [200, { id, goal: (await rpc("goals/get", { agentId: id })) ?? null }];
    if (req.method === "POST" && !act) {
      const b = await jsonBody(req);
      if (!b.objective) throw new Fail(400, "objective", "objective is required");
      return [201, { id, goal: await rpc("goals/create", { agentId: id, request: { objective: String(b.objective), ...(b.max_rounds ? { maxGoalRounds: Number(b.max_rounds) } : {}) } }) }];
    }
    if (req.method === "POST" && ["pause", "resume", "clear", "complete"].includes(act)) {
      const g = await rpc("goals/get", { agentId: id });
      if (!g) throw new Fail(404, "goal", "this session has no goal");
      return [200, { id, goal: await rpc(`goals/${act}`, { agentId: id, ref: { id: g.id, revision: g.revision } }) }];
    }
  }
  throw new Fail(404, "route", `no route ${req.method} ${p}`);
}

// The follow request the harness takes. `maxMessages` must be a positive integer: the harness refuses 0
// («maxMessages must be a positive safe integer» — measured on Exampleu's office 2026-11-10, where every
// `dgo agent new -F` and `follow` without --history died on it). A caller that asked for NO history still gets
// none: the snapshot of the one message the harness sends is dropped (snapshotRecords).
function followRequest(address, history, assistantStream) {
  const asked = Math.max(0, Math.min(500, Math.floor(Number(history) || 0)));
  return { request: { address, maxMessages: Math.max(1, asked), assistantStream: !!assistantStream } };
}

// The snapshot's records a caller asked for: none for history 0, else the events after `since`.
function snapshotRecords(records, history, since) {
  if (!(Number(history) > 0)) return [];
  return (records || []).filter((r) => r && r.type === "event" && r.event && r.event.seq > since);
}

// live events of one session → SSE
async function follow(res, id, q) {
  const raw = q.get("raw") === "1";
  const since = Number(q.get("since") || -1);
  const history = Math.max(0, Math.min(500, Number(q.get("history") || 0)));
  const out = sse(res);
  let stream;
  const done = () => { stream?.cancel(); out.close(); };
  res.on("close", done);
  try {
    const told = updates(normalize);                // one reader for the whole stream: what it read first says what comes next
    stream = await mux.open("session/follow", followRequest(address(id), history, true), {
      onItem: (item) => {
        if (raw) { out.send("raw", item, item.event?.seq); return; }
        if (item.type === "event" && item.event) {
          if (item.event.seq <= since) return;
          for (const e of told(item.event)) out.send(e.type, e, item.event.seq);
        } else if (item.type === "snapshot") {
          // the history the follow request asked for: {header, cursor, records:[{type:"event", event}]}
          // every record is read, and the ones asked for are sent: an order before them marks the words after it
          const kept = new Set(snapshotRecords(item.records, history, since));
          const evs = (item.records || []).flatMap((r) => { const e = r?.type === "event" && r.event ? told(r.event) : []; return kept.has(r) ? e : []; });
          out.send("snapshot", { id, header: item.header || null, cursor: item.cursor ?? null, events: evs });
        } else if (item.type === "assistant-stream" && item.frame) {
          for (const e of normalizeFrame(item.frame)) out.send(e.type, e);
        }
      },
      onEnd: () => { out.send("end", { id }); out.close(); },
      onError: (e) => { out.send("error", { code: e.code, message: e.message }); out.close(); },
    });
    out.send("open", { id, since, history, raw, stream: true });
  } catch (e) {
    out.send("error", { code: e.code || "stream", message: e.message }); out.close();
  }
}

// One page of history = the opening snapshot of a follow, cancelled the moment it arrives. The harness
// pages a log only against a cursor its follow frame hands out (SessionPageRequest.throughSeq is
// "obtained from the corresponding follow opening frame"; -1 is the empty cut — measured 2026-09-30:
// `session/page` with throughSeq -1 answers zero records, always), so the stream is the one source
// that is consistent by construction, and it costs the same one round trip.
// One the harness does not hold open is read off the end of its own log instead (tail.mjs, DGO-4614): the harness would
// decode the whole of it first, 12-35 s for the largest.
async function snapshotEvents(id, history) {
  if (!openNow().has(id)) {
    const read = await tail(process.env.DSH_HOME || "/data/dsh", id, history);
    if (read) return read.flatMap(updates(normalize));
  }
  return snapshotOfHarness(id, history);
}
function snapshotOfHarness(id, history) {
  return new Promise((resolve, reject) => {
    let stream = null, settled = false;
    const finish = (fn, v) => { if (settled) return; settled = true; clearTimeout(timer); try { stream?.cancel(); } catch {} fn(v); };
    const timer = setTimeout(() => finish(reject, new Fail(504, "snapshot/timeout", "the harness sent no history within 60s")), 60000);
    // 0.2.x accepts `assistantStream` only as `true` ("const": true) and refuses a request that says
    // `false` ("wire field request failed boundary validation"); a snapshot wants no stream, so it is left out.
    mux.open("session/follow", { request: { address: address(id), maxMessages: history } }, {
      onItem: (item) => {
        if (item.type !== "snapshot") return;
        const told = updates(normalize);
        finish(resolve, (item.records || []).flatMap((r) => (r.type === "event" && r.event ? told(r.event) : [])));
      },
      onEnd: () => finish(resolve, []),
      onError: (e) => finish(reject, new Fail(/not-found/.test(e.code || "") ? 404 : 502, e.code || "stream", e.message)),
    }).then((s) => { stream = s; if (settled) { try { s.cancel(); } catch {} } }, (e) => finish(reject, e));
  });
}

// every session, live → SSE (the harness's control stream: baseline, then queue/jobs/projection deltas)
async function watch(res, q) {
  const out = sse(res);
  let stream;
  const done = () => { stream?.cancel(); out.close(); };
  res.on("close", done);
  try {
    stream = await mux.open("session/control", {}, {
      onItem: async (item) => {
        if (item.type === "baseline") {
          let sessions = [];
          try { sessions = await listSessions(false); } catch {}
          out.send("baseline", { sessions, queues: item.value?.queues || {}, jobs: item.value?.jobs || {} });
        } else if (item.type === "projection") {
          for (const c of changesOf(item)) out.send("update", { id: item.sessionId, key: c.key, value: c.val, seq: item.seq });
        } else if (item.type === "queue") {
          out.send("queue", { id: item.sessionId, items: item.items });
        } else if (item.type === "jobs") {
          out.send("jobs", { id: item.sessionId, jobs: item.jobs });
        }
      },
      onEnd: () => { out.send("end", {}); out.close(); },
      onError: (e) => { out.send("error", { code: e.code, message: e.message }); out.close(); },
    });
  } catch (e) { out.send("error", { code: e.code || "stream", message: e.message }); out.close(); }
}

createServer(async (req, res) => {
  let status, payload;
  try {
    const r = await route(req, res);
    if (r === null) return; // streaming route owns the response
    [status, payload] = r;
  } catch (e) {
    status = e instanceof Fail ? e.status : 500;
    payload = { error: e.message, code: e.code || "internal" };
    if (status === 500) console.error("adapter:", e);
  }
  if (res.headersSent) return;
  res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
  res.end(JSON.stringify(payload));
}).listen(PORT, "0.0.0.0", () => {
  // an update rolled back to a version without this app: the port and the hosts go back to the agent it has (DGO-4070)
  const dn = process.env.DEPLOYMENT_NAME;
  if (dn) watchRelease({ office: OFFICE, names: [`azaria-${dn}`, `azaria-llm-routes-${dn}`] });
  console.log(`azaria adapter: ${VERSION} + the timeline lane on :${PORT} (stream: ${WS ? "ws" : "unavailable"})`); setTimeout(rearmGoals, 45000); setTimeout(() => levelAtStart(rpc), 60000); setTimeout(() => search.warm(), 180000); });

// A RESTART NEVER ENDS THE WORK (DGO-3927, the owner msg 6807 «למה זה עצר ?», 2026-12-21): the harness comes
// back with every goal disarmed, so a deploy of this app silently stopped every running objective. Once, after
// boot, every goal still `active` (never one the owner paused — that phase is `paused` and is not touched) of a
// session updated in the last 24 h is resumed. goal-guard's ceiling and its no-progress stop still apply.
async function rearmGoals(attempt = 1) {
  try {
    const v = await rpc("session/list", { _request: {} }, 600000);
    if (!Array.isArray(v?.items)) throw new Error("no session list yet");
    const since = Date.now() - 24 * 3600 * 1000;
    for (const s of v?.items || []) {
      if (!(Date.parse(s.updatedAt ?? "") >= since || Number(s.updatedAt) >= since)) continue;
      if (s.origin === "subagent") continue;   // a helper opened on this conversation's history holds its goal as history: it is the parent's to run (DGO-4608)
      try {
        const g = await rpc("goals/get", { agentId: s.sessionId });
        if (!g || g.phase !== "active") continue;
        // a goal whose last turn a PERSON stopped is still `active` here (the harness only disarms it): his stop stands
        // (stopped.mjs, DGO-3360). One that cannot be read goes on, as before.
        if (stoppedByPerson(await snapshotEvents(s.sessionId, 60).catch(() => null))) { console.log(`azaria adapter: goal of ${s.sessionId} not re-armed (a person stopped it)`); continue; }
        await rpc("goals/resume", { agentId: s.sessionId, ref: { id: g.id, revision: g.revision } });
        console.log(`azaria adapter: goal of ${s.sessionId} re-armed after boot`);
      } catch (error) {
        console.log(`azaria adapter: goal of ${s.sessionId} not re-armed (${String(error?.message ?? error)})`);
      }
    }
  } catch (error) {
    console.log(`azaria adapter: goals not re-armed after boot, attempt ${attempt} (${String(error?.message ?? error)})`);
    if (attempt < 6) setTimeout(() => rearmGoals(attempt + 1), 30000);
  }
}

// ── the conversations written by an older harness: migrated when they are next written to ─────────
// DeepSeek Harness 0.2.x keeps a session in a newer log format. An older one is migrated when it is
// resumed: a message, a rename, an edit, a retry. Reading it (the screen's follow, `dgo agent messages`)
// decodes it in memory, writes nothing and keeps nothing loaded. Until it is resumed, the list knows only
// its cached title (no preset, model, permissions or turns). Until DGO-2126 this adapter resumed every
// `migration-required` session at each start (a rename to its own title, EXU-64), so that the list said
// everything about them. It no longer does (DGO-2111 root 20). The harness keeps a resumed session until
// its process ends (0.2.2-rc.3 has no idle eviction and no close call).
// - The HP's harness died at its 1120 MB heap limit 22 minutes after a start, inside the loop.
// - The MacBook's, which resumed 79 of 168 that way on 2026-11-20, held 822 MB seven hours later.
// - vps1's, where all 103 were refused, held 205 MB.
// On those two, after a first pass the loop found only what a rename cannot migrate (a subagent's
// session, «owned by subagent routing», or one whose preset the office no longer has), and it retried
// them at every start.
