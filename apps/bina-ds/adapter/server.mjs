// bina-ds adapter — the `agent.v1` contract (context/dgo/agent-contract.md) served over the DeepSeek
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
import { randomUUID, timingSafeEqual } from "node:crypto";
import { closeSync, openSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createUi } from "./ui.mjs";
import { createEngines } from "./engine.mjs";
import { createOpening } from "./opening.mjs";
import { VaultSource } from "../plugins/vault-key/lib/vault.mjs";

const PORT = Number(process.env.BINA_DS_ADAPTER_PORT || 3081);
// The harness listens on ONE address since 0.2.x — the container's own (entrypoint.sh, DSH_BIND_HOST).
const HARNESS = `http://${process.env.DSH_BIND_HOST || "127.0.0.1"}:${process.env.DSH_PORT || 3080}`;
const HARNESS_WS = HARNESS.replace(/^http/, "ws") + "/api/remote.mux";
const OFFICE = process.env.DSH_OFFICE_ROOT || "/workspace/office";
const PROFILE_DIR = process.env.DSH_PROFILE_DIR || "/opt/bina/harness/profile";
const TOKEN = (process.env.BINA_DS_API_TOKEN || readFileSync(`${process.env.DSH_HOME || "/data/dsh"}/api-token`, "utf8")).trim();
const VERSION = "agent.v1 / bina-ds 2";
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
    goal: goal ? { objective: goal.objective, phase: goal.phase, rounds: v.goal.roundsStarted, max_rounds: goal.maxGoalRounds } : null,
    todos: v.todos || null,
    // what the agent asked the person and still waits on (ask_user_question), and whether a failed turn can
    // be continued — the screen answers and retries from here (EXU-64)
    questions: (v.userQuestions?.active || []).map((q) => ({ call_id: q.callId, state: q.state, questions: q.questions })),
    can_retry: !!v.conversationContinuation,
    turns: (v.turnOutline || []).length,
    tokens: v.tokenUsage || null,
    // the money this conversation has cost, folded by the cost-meter plugin (DGO-3507): usd + office currency
    cost: v.costMeter || null,
    queue: s.queueItems ? s.queueItems.length : (v.inbox?.["next-turn"]?.length || 0) + (v.inbox?.["next-step"]?.length || 0),
    // the messages waiting in the harness inbox, for the screen's queue dock (DGO-3502): id, where it waits, its words.
    // `context` items are notices of the harness itself, not the person's — never shown as a queued message.
    queue_items: (s.queueItems || []).filter((q) => q && q.placement !== "context").map((q) => ({
      id: q.id, placement: q.placement || "queued", text: queueText(q.content).slice(0, 2000),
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
class Live {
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
    if (!cur) { cur = { sessionId: id, projections: { asOfSeq: -1, values: {} }, stale: true }; this.items.set(id, cur); }
    return cur;
  }
  apply(item) {
    if (item.type === "baseline") {
      const v = item.value || {};
      for (const [id, proj] of Object.entries(v.projections || {})) this.mergeProjections(this.entry(id), proj);
      for (const [id, items] of Object.entries(v.queues || {})) this.entry(id).queueItems = items;
      for (const [id, jobs] of Object.entries(v.jobs || {})) this.entry(id).jobs = jobs;
      this.ready = true;
      this.refreshList();
    } else if (item.type === "projection") {
      const cur = this.entry(item.sessionId);
      cur.projections = { asOfSeq: item.seq, values: { ...cur.projections.values, [item.key]: item.value } };
      cur.updatedAt = Date.now();
      if (item.key === "conversationContinuation" && item.value) goOnAfterFailure(item.sessionId);
    } else if (item.type === "queue") { this.entry(item.sessionId).queueItems = item.items; }
    else if (item.type === "jobs") { this.entry(item.sessionId).jobs = item.jobs; }
  }
  mergeProjections(cur, proj) {
    if (!proj) return;
    if ((proj.asOfSeq ?? 0) >= (cur.projections.asOfSeq ?? -1)) cur.projections = { asOfSeq: proj.asOfSeq ?? 0, values: { ...cur.projections.values, ...(proj.values || {}) } };
  }
  refreshList(force = false) {
    if (this.listPending) return this.listPending;
    if (!force && Date.now() - this.listAt < LIST_REFRESH_MS) return Promise.resolve();
    this.listPending = rpc("session/list", { _request: {} }, 600000).then((v) => {
      for (const s of v?.items || []) {
        const cur = this.entry(s.sessionId);
        Object.assign(cur, { running: s.running, blank: s.blank, cwd: s.cwd, updatedAt: s.updatedAt, stale: false });
        this.mergeProjections(cur, s.projections);
      }
      this.listAt = Date.now();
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
function goOnAfterFailure(id) {
  setTimeout(async () => {
    try {
      const events = await snapshotEvents(id, 40);
      const at = events.findLastIndex((e) => e.type === "turn.end");
      const end = events[at], err = end?.reason?.kind === "error" ? end.reason.error : null;
      if (!err || !PASSING.has(err.code) || wentOn.has(`${id}:${end.seq}`)) return;
      if (events.slice(at + 1).some((e) => e.type === "turn.start" || e.type === "user")) return;
      if (!live.items.get(id)?.projections?.values?.conversationContinuation) return;
      wentOn.add(`${id}:${end.seq}`);
      await rpc("session/prompt", { request: { requestId: randomUUID(), sessionId: id, mode: "queue", content: [] } });
      console.error(`bina-ds: ${id} — the turn that failed (${err.code}: ${String(err.message || "").slice(0, 200)}) goes on by itself`);
    } catch (e) { console.error(`bina-ds: ${id} — could not continue the failed turn: ${e.message}`); }
  }, 4000).unref?.();
}
async function listSessions(fresh) { return (await live.sessions(fresh)).map(summary); }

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

// a model's first words for any provider the office has (opening.mjs, DGO-3143): the group's relay asks here, never the
// provider. Its keys are leased in this container's own name, as the harness's are (plugins/vault-key), and kept 10 min.
const vault = new VaultSource({ url: process.env.CONNECTIONS_URL || "http://connections:8990", service: "bina-ds",
                                cacheSeconds: 600, log: (m) => console.error(`opening: ${m}`) });
const opening = createOpening({ secret: (spec) => vault.secret(spec.ref, spec.connection), forget: (spec) => vault.forget(spec.connection) });

// עזריה's own screen: one list of Azaria's and Claude's conversations (ui.mjs, ../web/). EXU-64.
const ui = createUi({ listSessions, snapshotEvents: (id, limit) => snapshotEvents(id, limit), prompt, rpc,
                      refreshList: (force) => (force ? live.refreshSoon() : live.refreshList()), office: OFFICE,
                      archived: () => { shelf.ensure(); return shelf.archived; },
                      setArchived: (ids) => { shelf.archived = new Set(ids || []); },
                      follow: (res, id, q) => follow(res, id, q), upload: uploadTo,
                      officeEngine: () => engines.current() });

// a file or an image the person attached, handed to the harness for a session → its receipt (rc.3 takes a
// prompt's file parts by receipt; an image's receipt enters the message as that image)
async function uploadTo(id, name, mediaType, body) {
  let r;
  try {
    r = await fetch(`${HARNESS}/api/session/uploadFileBinary?${new URLSearchParams({ sessionId: id, name, ...(mediaType ? { mediaType } : {}) })}`, {
      method: "POST", headers: { "content-type": "application/octet-stream", authorization: `Bearer ${TOKEN}` }, body,
    });
  } catch (e) { throw new Fail(502, "harness/unreachable", `upload failed (${e.code || e.name})`); }
  const j = JSON.parse(await r.text());
  if (j.ok === false) throw new Fail(400, j.error?.code || "upload", j.error?.message || "upload rejected");
  return { receipt: j.value?.receiptId, image: !!j.value?.image, name };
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
      out.push({ ...base, type: "user", text: blocksText(c), source: d.source?.kind || null });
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
      out.push({ ...base, type: "tool.result", id: m.source?.callId || d.callId || null, ok: !isErr, text: blocksText(blocks) });
      break;
    }
    case "llm/retry": out.push({ ...base, type: "retry", provider: d.provider, reason: d.reason || d.failure?.message || null, attempt: d.retry ?? null, of: d.maxRetries ?? null }); break;
    case "llm/retry-started": out.push({ ...base, type: "retry.start", attempt: d.retry }); break;
    case "agent/inbox/spliced": {
      // inserted = a steer or queued message reached the agent; an empty splice is the inbox being
      // consumed at a step boundary — bookkeeping, not something a reader needs to see
      const txt = blocksText((d.inserted || []).flatMap((i) => i.content || []));
      if (txt) out.push({ ...base, type: "inbox", target: d.target, text: txt });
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
// back after it selects, unless the request asks for the office's default too (`default: true`). The web picker
// is untouched: a person who chooses there still chooses the default, as the harness means.
// Harness 0.2.x keeps that default somewhere else (DGO-3188): not in `$DSH_HOME/settings.yaml`, which it no longer
// has, but as a row of the profile's patch layer, `$DSH_HOME/profiles/<profile>/cordis.patch.yml` — `- id:
// agent-default-model` with the values under its `config:` (tools/llm-routes.mjs reads it there, EXU-64). Until
// then this guard read «no default» before and after every selection, answered `kept`, and put nothing back:
// on the HP, 2026-12-10 05:47, one `--set` moved the office's default to the Dell's 16k route for two hours.

/** The `agent-default-model` entry of a settings document: the index of its first line and of the line after
 *  it, and the provider, model and effort it names; null when the document has none. Block and flow form, and
 *  the 0.2.x row of the profile's layer (`- id: agent-default-model` at the start of a line, its config indented
 *  under it). The block is its key line and the indented lines under it (blank lines inside it
 *  included, blank lines after it not). Pure. */
function defaultEntry(settingsText) {
  const lines = String(settingsText || "").split("\n");
  const at = lines.findIndex((l) => /^agent-default-model:/.test(l) || /^- id: ["']?agent-default-model["']?\s*$/.test(l));
  if (at < 0) return null;
  const flow = /^agent-default-model:\s*\{([^}]*)\}/.exec(lines[at]);
  let to = at + 1, body;
  if (flow) body = flow[1].split(",");
  else {
    for (let i = at + 1; i < lines.length && /^(\s|$)/.test(lines[i]); i++) if (lines[i].trim()) to = i + 1;
    body = lines.slice(at + 1, to);
  }
  const val = (key) => {
    for (const l of body) {
      const m = new RegExp(`^\\s*${key}:\\s*(?:"([^"]*)"|'([^']*)'|([^\\s#"',}][^\\s#,}]*))`).exec(l.replace(/\r$/, ""));
      if (m) return m[1] ?? m[2] ?? m[3];
    }
    return "";
  };
  return { from: at, to, provider: val("provider"), model: val("model"), effort: val("reasoningEffort") };
}

/** The settings document with the office's default as it was BEFORE a session's selection, or null when
 *  nothing is to be written: the entry does not name what this call selected (the harness did not write it, or
 *  somebody chose since, and theirs stands), or it already says what it said before. `beforeText` "" is a
 *  document that had no default, and its entry is taken out again. The other lines are kept as they are,
 *  comments included. Pure. */
function keepDefault(afterText, beforeText, selected) {
  const now = defaultEntry(afterText), was = defaultEntry(beforeText);
  if (!now || now.provider !== selected.provider || now.model !== selected.model) return null;
  if (was && was.provider === now.provider && was.model === now.model && was.effort === now.effort) return null;
  const lines = String(afterText).split("\n");
  lines.splice(now.from, now.to - now.from, ...(was ? String(beforeText).split("\n").slice(was.from, was.to) : []));
  return lines.join("\n");
}

// where the office's default is kept: the profile's layer under harness 0.2.x (DGO-3188), else settings.yaml (0.1.x);
// a layer that is there but cannot be opened stays the answer, so its read fails and the guard says «unknown»
const SETTINGS_FILE = () => { const h = process.env.DSH_HOME || "/data/dsh", layer = `${h}/profiles/${process.env.DSH_PROFILE || "bina"}/cordis.patch.yml`; try { closeSync(openSync(layer, "r")); return layer; } catch (e) { return e.code === "ENOENT" ? `${h}/settings.yaml` : layer; } };
const readSettings = () => { try { return readFileSync(SETTINGS_FILE(), "utf8"); } catch (e) { return e.code === "ENOENT" ? "" : null; } };

/** What became of the office's default after a session's selection, and its putting back. The document is
 *  written the way the harness writes it: under its `<file>.lock` sibling (O_EXCL, at most 2 s), renamed
 *  into place, mode 0600 (tools/llm-routes.mjs `edit`). The harness may write the selection a moment after it
 *  answers, so the entry is read for up to 1 s until it differs from before. The answer says only what was
 *  measured: "kept" (the entry is the one from before), "restored" (it named this selection and was put back),
 *  "changed" with why (asked for; or it names something else, somebody else's, left as it is; or it could not
 *  be written), "unknown" with why (the document could not be read, or it names the default in a form
 *  defaultEntry does not read — a flow-form row, say: never «kept» for what was not seen, DGO-3188). */
async function keepOfficeDefault(beforeText, selected, asked = false) {
  const file = SETTINGS_FILE(), lock = `${file}.lock`, was = defaultEntry(beforeText);
  const same = (a, b) => (!a && !b) || (!!a && !!b && a.provider === b.provider && a.model === b.model && a.effort === b.effort);
  const said = (e) => (e ? `${e.provider}/${e.model}${e.effort ? `@${e.effort}` : ""}` : "no default");
  const theirs = (e) => ({ default: "changed", why: `the default names ${said(e)}, not this selection; left as it is` });
  const unread = { default: "unknown", why: "the office's settings could not be read after the selection" };
  const unseen = (t) => !defaultEntry(t) && /agent-default-model/.test(String(t || ""));
  const odd = { default: "unknown", why: "the office's settings name the default in a form this door does not read" };
  const names = (e) => !!e && e.provider === selected.provider && e.model === selected.model;
  if (unseen(beforeText)) return odd;
  // the selection IS the default from before: whatever the harness writes, nothing moves (no 1 s wait)
  if (names(was) && (was.effort || "") === (selected.effort || "")) return { default: "kept" };
  let text = readSettings();
  for (let i = 0; i < 5 && text !== null && same(defaultEntry(text), was); i++) {
    await new Promise((r) => setTimeout(r, 200)); text = readSettings();
  }
  if (text === null) return unread;
  if (unseen(text)) return odd;
  const now = defaultEntry(text);
  if (same(now, was)) return { default: "kept" };
  if (asked) return names(now) ? { default: "changed", why: "asked" } : theirs(now);
  if (keepDefault(text, beforeText, selected) === null) return theirs(now);
  let fd = null;
  for (let wait = 25, until = Date.now() + 2000; fd === null; wait = Math.min(wait * 2, 400)) {
    try { fd = openSync(lock, "wx"); } catch (e) {
      if (e.code !== "EEXIST" || Date.now() > until) return { default: "changed", why: `the settings lock was not taken (${e.code})` };
      await new Promise((r) => setTimeout(r, wait));
    }
  }
  try {
    const fresh = readSettings();
    if (fresh === null) return unread;
    if (unseen(fresh)) return odd;
    if (same(defaultEntry(fresh), was)) return { default: "kept" };
    const out = keepDefault(fresh, beforeText, selected);
    if (out === null) return theirs(defaultEntry(fresh));
    const tmp = `${file}.adapter.${process.pid}`;
    try {
      writeFileSync(tmp, out, { mode: 0o600 });
      renameSync(tmp, file);
    } catch (e) {
      rmSync(tmp, { force: true });
      return { default: "changed", why: `the default could not be put back (${e.code || e.message})` };
    }
    return { default: "restored" };
  } finally {
    closeSync(fd);
    rmSync(lock, { force: true });
  }
}

/** Select one session's model and keep the office's default unless `b.default === true` (A SESSION'S MODEL IS ITS
 *  OWN). One selection at a time in this process: two overlapping ones would each read the other's model as
 *  «before», and the last put-back would leave the office on a session's model (the second reader). `call` is the
 *  harness's RPC. The answer is the route's. */
let modelTurn = Promise.resolve();
function selectSessionModel(call, id, b) {
  const run = modelTurn.then(() => selectOne(call, id, b));
  modelTurn = run.catch(() => {});
  return run;
}
async function selectOne(call, id, b) {
  const before = readSettings();
  const sel = { provider: String(b.provider), model: String(b.model), effort: b.effort ? String(b.effort) : "" };
  try {
    await call("session/selectModel", { request: { sessionId: id, provider: b.provider, model: b.model, ...(b.effort ? { reasoningEffort: b.effort } : {}) } });
  } catch (e) {
    // the harness may have written the default before it failed or timed out: put it back all the same (the bench's
    // `finally`), then answer the error as before
    if (before !== null && b.default !== true) await keepOfficeDefault(before, sel).catch(() => {});
    throw e;
  }
  const kept = before === null ? { default: "unknown", why: "the office's settings could not be read before the selection" }
    : await keepOfficeDefault(before, sel, b.default === true);
  const e = defaultEntry(readSettings() || "");
  return { id, provider: b.provider, model: b.model, effort: b.effort || null, ...kept,
    office_default: e ? { provider: e.provider, model: e.model, effort: e.effort || null } : null };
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
  const out = { ok: harness === "up", provider: "bina-ds", version: VERSION, harness, harness_ms: ms, uptime_s: Math.round((Date.now() - STARTED) / 1000), stream: !!WS, timeline, ...((await turns) || {}) };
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
  if (req.method === "GET" && p === "/v1/health") { const h = await health(q.get("deep") === "1", q.get("engine") || ""); return [h.ok ? 200 : 502, h]; }
  // the screen of עזריה and its door (ui.mjs): behind the office's sign-in, not this token
  if (await ui(req, res, p, q)) return null;
  // ── the office timeline's lane (SPAN_SOURCE_BINA, apps/bina-ds/app.json) ─────────────────────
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
  // ── collections
  if (req.method === "GET" && p === "/v1/sessions") {
    const own = await listSessions(q.get("fresh") === "1"), claudes = await engines.list(url.search);
    return [200, { sessions: [...own, ...claudes.sessions], partial: live.partial || !claudes.ok }];
  }
  if (req.method === "POST" && p === "/v1/sessions") {
    const b = await jsonBody(req);
    const claudeApp = engines.claudeFor(b);                                 // the office's default engine is its Claude app
    if (claudeApp) return await engines.create(claudeApp, b);
    const created = await rpc("session/create", { request: { cwd: b.cwd || OFFICE, ...(b.preset ? { agentPreset: b.preset } : {}) } });
    const id = created.sessionId;
    if (b.title) await rpc("session/rename", { request: { sessionId: id, title: String(b.title) } }).catch(() => {});
    if (b.text || (b.files && b.files.length)) await prompt(id, b.text, b.files, false);
    live.refreshSoon();
    return [201, { id, preset: created.agentPreset || null }];
  }
  if (req.method === "GET" && p === "/v1/models") {
    // on «claude» the default engine's own catalog rides beside the harness's groups as `models` (engine.mjs);
    // `?engine=claude` asks for the Claude app's on any default (the group's «/sonnet», DGO-3134)
    const [catalog, models] = await Promise.all([rpc("session/modelCatalog", {}), engines.models(q.get("engine") || "")]);
    return [200, models ? { ...catalog, models } : catalog];
  }
  if (req.method === "GET" && p === "/v1/presets") return [200, await rpc("agentPresets/list", {})];
  if (req.method === "GET" && p === "/v1/permissions") return [200, await rpc("permissionPresets/catalog", {})];
  if (req.method === "GET" && p === "/v1/search") {
    const query = q.get("q") || "";
    if (!query) throw new Fail(400, "query", "q is required");
    return [200, await rpc("session/search", { request: { query } })];
  }
  if (req.method === "GET" && p === "/v1/watch") { await watch(res, q); return null; }

  // ── one session
  const m = p.match(/^\/v1\/sessions\/([A-Za-z0-9_.-]+)(?:\/([a-z]+))?(?:\/([a-z]+))?$/);
  if (!m) throw new Fail(404, "route", `no route ${req.method} ${p}`);
  if (engines.isClaudeId(m[1])) { await engines.forward(req, res, p, url.search, m[1]); return null; }   // the Claude app's
  const id = await resolveId(m[1]);
  const sub = m[2] || "", act = m[3] || "";

  if (!sub && req.method === "GET") {
    const s = (await listSessions(q.get("fresh") === "1")).find((x) => x.id === id);
    if (!s) throw new Fail(404, "session", `no session ${id}`);
    return [200, s];
  }
  if (sub === "messages" && req.method === "POST") {
    const b = await jsonBody(req);
    await prompt(id, b.text, b.files, !!b.steer);
    return [202, { accepted: true, id }];
  }
  if (sub === "messages" && req.method === "GET") {
    const limit = Math.max(1, Math.min(500, Number(q.get("limit") || 20)));
    const events = await snapshotEvents(id, limit);
    return [200, { id, has_more: false, events }];
  }
  if (sub === "events" && req.method === "GET") { await follow(res, id, q); return null; }
  if (sub === "cancel" && req.method === "POST") { await rpc("session/cancel", { request: { sessionId: id } }); return [202, { accepted: true, id }]; }
  if (sub === "rename" && req.method === "POST") {
    const b = await jsonBody(req);
    if (!b.title) throw new Fail(400, "title", "title is required");
    await rpc("session/rename", { request: { sessionId: id, title: String(b.title) } }); live.refreshList(true);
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
    const body = await readBody(req);
    let r;
    try {
      r = await fetch(`${HARNESS}/api/session/uploadFileBinary?${new URLSearchParams({ sessionId: id, name })}`, {
        method: "POST", headers: { "content-type": "application/octet-stream", authorization: `Bearer ${TOKEN}` }, body,
      });
    } catch (e) { throw new Fail(502, "harness/unreachable", `upload failed (${e.code || e.name})`); }
    const j = JSON.parse(await r.text());
    if (j.ok === false) throw new Fail(400, j.error?.code || "upload", j.error?.message || "upload rejected");
    return [201, { id, receipt: j.value?.receiptId, attachment: j.value?.file }];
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
    const r = await selectSessionModel(rpc, id, b);   // A SESSION'S MODEL IS ITS OWN, above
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
    stream = await mux.open("session/follow", followRequest(address(id), history, true), {
      onItem: (item) => {
        if (raw) { out.send("raw", item, item.event?.seq); return; }
        if (item.type === "event" && item.event) {
          if (item.event.seq <= since) return;
          for (const e of normalize(item.event)) out.send(e.type, e, item.event.seq);
        } else if (item.type === "snapshot") {
          // the history the follow request asked for: {header, cursor, records:[{type:"event", event}]}
          const evs = snapshotRecords(item.records, history, since).flatMap((r) => normalize(r.event));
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
function snapshotEvents(id, history) {
  return new Promise((resolve, reject) => {
    let stream = null, settled = false;
    const finish = (fn, v) => { if (settled) return; settled = true; clearTimeout(timer); try { stream?.cancel(); } catch {} fn(v); };
    const timer = setTimeout(() => finish(reject, new Fail(504, "snapshot/timeout", "the harness sent no history within 60s")), 60000);
    // 0.2.x accepts `assistantStream` only as `true` ("const": true) and refuses a request that says
    // `false` ("wire field request failed boundary validation"); a snapshot wants no stream, so it is left out.
    mux.open("session/follow", { request: { address: address(id), maxMessages: history } }, {
      onItem: (item) => {
        if (item.type !== "snapshot") return;
        finish(resolve, (item.records || []).flatMap((r) => (r.type === "event" && r.event ? normalize(r.event) : [])));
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
          out.send("update", { id: item.sessionId, key: item.key, value: item.value, seq: item.seq });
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
}).listen(PORT, "0.0.0.0", () => console.log(`bina-ds adapter: ${VERSION} + the timeline lane on :${PORT} (stream: ${WS ? "ws" : "unavailable"})`));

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
