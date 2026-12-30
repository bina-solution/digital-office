// server.mjs — «קלוד קוד» (DGO-4336): Claude Code, the unmodified CLI, as an app provider of the DGO.
//
// Two doors, one process:
//   :3091 agent.v1 (context/dgo/agent-contract.md) — what Azaria's engine speaks to any Claude app (apps/azaria/adapter/
//         engine.mjs: `http://<app>:3091`, the token read from this container's AGENT_TOKEN_FILE). Health, limits and
//         /healthz answer without the token; everything else needs it.
//   :8080 the app's screen in the console (behind the DGO's sign-in, routing `auth: sso`): whether the copy is signed in
//         to a Claude account, the one button that signs it in through Claude Code's own flow (signin.mjs), and a try.
// Sessions are the CLI's own, headless (claude.mjs). Nothing here reads, keeps or forwards a Claude credential.
import { execFile } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { cliEnv, createHub, EFFORTS, Fail, MODES, SIGNED_OUT } from "./claude.mjs";
import { mediaOf } from "./media.mjs";
import { createPeerGate, screenPeers } from "./peers.mjs";
import { createSignin, SigninFail } from "./signin.mjs";
import { createWords } from "./words.mjs";
import { createOpening } from "./opening.mjs";
import { createOfficeEffort } from "./office-effort.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const env = process.env;
const APP_ID = env.CLAUDE_CODE_APP_ID || "claude-code";
const PORT = Number(env.CLAUDE_CODE_AGENT_PORT_IN || 3091);
const SCREEN_PORT = Number(env.CLAUDE_CODE_SCREEN_PORT || 8080);
const HOME = env.HOME || "/data/home";
const CONFIG = env.CLAUDE_CONFIG_DIR || path.join(HOME, ".claude");
const STATE = env.CLAUDE_CODE_STATE || "/data/state";
const OFFICE = env.BBOX_REPO_HOST || env.CLAUDE_CODE_OFFICE || process.cwd();
const BIN = env.CLAUDE_BIN || "claude";
const STATIC = env.CLAUDE_CODE_STATIC || path.join(HERE, "..", "static");
const TOKEN_FILE = env.AGENT_TOKEN_FILE || path.join(STATE, "api-token");
const MAX_TURNS = Math.max(0, Number(env.CLAUDE_CODE_MAX_TURNS ?? 4) || 0);
const MAX_LIVE = Math.max(1, Number(env.CLAUDE_CODE_MAX_LIVE ?? 6) || 6);
const NOTIFY_URL = env.CLAUDE_CODE_NOTIFY_URL || "http://notifications:8977/api/notifications";
// the tile's link is the shell's own route, with no host, as «קלוד דסקטופ»'s notice gives it: a link a person is given
// is built by the one builder or not at all (G95) — the notice is opened on the office's console
const LINK = env.CLAUDE_CODE_SIGNIN_LINK || `/#/m/${APP_ID}`;
const log = (s) => console.error(`[${APP_ID}] ${s}`);
const startedAt = Date.now();
let TOKEN = "", VERSION = "";

// the CLI's environment: its own config dir, no auto-update (the image pins the version), none of this app's CLAUDE_CODE_*
// knobs (the CLI reads that namespace as its own, DGO-4365) and no credential of anyone's (claude.mjs cliEnv)
const childEnv = cliEnv(env, { HOME, CLAUDE_CONFIG_DIR: CONFIG, DISABLE_AUTOUPDATER: "1" });

async function notify(n) {
  const r = await fetch(NOTIFY_URL, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(10000),
                                      body: JSON.stringify({ source: APP_ID, ...n, meta: { app: APP_ID, ...(n.meta || {}) } }) });
  if (!r.ok) throw new Error(`notifications answered ${r.status}`);
}

const signin = createSignin({ bin: BIN, env: childEnv, configDir: CONFIG, stateDir: STATE, notify, link: LINK, log });
const officeEffort = createOfficeEffort({ url: env.CLAUDE_CODE_OFFICE_SETTINGS_URL ?? "http://azaria-group:8080/api/settings", stateDir: STATE, log });
const hub = createHub({ effort: officeEffort.word, bin: BIN, env: childEnv, office: OFFICE, configDir: CONFIG, stateDir: STATE, signin, notify, log,
                        maxTurns: MAX_TURNS, maxLive: MAX_LIVE, idleMin: Number(env.CLAUDE_CODE_IDLE_MIN) || 10,
                        hungMin: Number(env.CLAUDE_CODE_HUNG_MIN) || 20, rssMaxMb: Number(env.CLAUDE_CODE_RSS_MB ?? 1500) });

const words = createWords({ bin: BIN, env: childEnv });
const opening = createOpening({ bin: BIN, env: childEnv, log,
                                // after a restart: the model of the last conversation, until one is asked of the door
                                model: () => hub.defaults.model || ((x) => (x && x.model && x.model.model) || "")(hub.list(true)[0]),
                                who: () => (signin.known() || {}).email || "",
                                signedIn: () => { const st = signin.known(); return !!(st && st.known && st.logged_in); } });

// the first words of a reply as the model writes them (opening.mjs); a refusal before any word is this door's own status
async function openingTo(req, res, b) {
  const gone = new AbortController();
  res.on("close", () => gone.abort());
  let out = null;
  try { await opening.ask(b, (text) => { out = out || sse(res); out.send("delta", { text }); }, gone.signal); }
  catch (e) {
    if (!out) { if (gone.signal.aborted) return null; throw e; }
    out.send("error", { message: e.message });
    out.close();
    return null;
  }
  out.send("end", {});
  out.close();
  return null;
}

// ── the catalog ───────────────────────────────────────────────────────────────────────────────────────────────────
// What the CLI answers `initialize` with (value, resolvedModel, displayName, supportedEffortLevels…), in the row shape
// Azaria's picker reads from every Claude app ({id, name, section, efforts, recommended, window}). Until a first
// session asked, the families the CLI takes as aliases — each resolved by the CLI itself at the session's start.
const ALIASES = [["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"], ["fable", "Fable"]];
const effortRow = (e) => ({ id: e, name: e === "xhigh" ? "Extra high" : e[0].toUpperCase() + e.slice(1) });
function catalog() {
  const rows = hub.models.filter((m) => m && m.value && m.value !== "default");
  if (!rows.length) return ALIASES.map(([id, name]) => ({ id, name, section: "main", efforts: (id === "haiku" ? [] : EFFORTS).map(effortRow), recommended: null, window: null }));
  return rows.map((m) => ({ id: m.resolvedModel || m.value, alias: m.value, name: m.displayName || m.value, section: "main",
                            efforts: (m.supportsEffort ? m.supportedEffortLevels || EFFORTS : []).map(effortRow),
                            recommended: null, window: null, ...(m.description ? { description: m.description } : {}) }));
}

// ── http plumbing ─────────────────────────────────────────────────────────────────────────────────────────────────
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
  try { const j = JSON.parse(b.toString("utf8")); return j && typeof j === "object" ? j : {}; } catch { throw new Fail(400, "bad-json", "body is not JSON"); }
}
// ── files ───────────────────────────────────────────────────────────────────────────
// A FILE FOR A CONVERSATION (DGO-3651). This app answers Azaria's new conversations by default, and a picture sent in one
// was refused: «upload is not offered». It is kept under the CLI's HOME, in the shape every Claude app gives its receipts
// (bina-claude, DGO-2575); Azaria's door names it in the message as `~/<receipt>`, and Claude Code opens it by that path —
// a picture as a picture, a PDF as a PDF. Kept a week: what the CLI read is in its own transcript by then.
const UPLOADS = ".claude/uploads/bina-door", UPLOAD_KEPT_MS = 7 * 86400000;
function pruneUploads() {
  const root = path.join(HOME, UPLOADS), old = Date.now() - UPLOAD_KEPT_MS;
  let dirs = [];
  try { dirs = fs.readdirSync(root); } catch { return; }
  for (const d of dirs) { try { if (fs.statSync(path.join(root, d)).mtimeMs < old) fs.rmSync(path.join(root, d), { recursive: true, force: true }); } catch { /* gone meanwhile */ } }
}
async function takeFile(req, url, s) {
  const name = String(url.searchParams.get("name") || "file").replace(/[\\/\0\r\n]/g, "_").slice(0, 180) || "file";
  const body = await readBody(req, 25 << 20);
  if (!body.length) throw new Fail(400, "empty", "the file is empty");
  pruneUploads();
  const dir = path.join(HOME, UPLOADS, s.id.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 80));
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  const file = `${crypto.randomBytes(4).toString("hex")}-${name}`;
  fs.writeFileSync(path.join(dir, file), body, { mode: 0o600 });
  const receipt = `${UPLOADS}/${path.basename(dir)}/${file}`;
  return [201, { receipt, attachment: receipt, name }];
}
function authorized(req) {
  const m = /^Bearer\s+(.+)$/i.exec(req.headers.authorization || "");
  if (!m || !TOKEN) return false;
  const a = Buffer.from(m[1].trim()), b = Buffer.from(TOKEN);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
function sse(res) {
  res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", connection: "keep-alive", "x-accel-buffering": "no" });
  res.write(":ok\n\n");
  const send = (type, data, id) => { try { res.write(`${id !== undefined ? `id: ${id}\n` : ""}event: ${type}\ndata: ${JSON.stringify(data)}\n\n`); } catch { /* gone */ } };
  const keep = setInterval(() => { try { res.write(":ping\n\n"); } catch { /* gone */ } }, 15000);
  return { send, close: () => { clearInterval(keep); try { res.end(); } catch { /* gone */ } } };
}
function follow(req, res, s, url) {
  const history = Math.max(0, Number(url.searchParams.get("history") || 0));
  const since = Number(url.searchParams.get("since") ?? -1);
  const stream = sse(res);
  stream.send("open", { id: s.id, history: history > 0 });
  const all = s.past(3000);
  const past = since >= 0 ? all.filter((e) => e.seq > since) : history ? all.slice(-history) : [];
  stream.send("snapshot", { events: past, running: s.running || hub.placeOf(s.id) > 0 });
  // a turn already under way: its events so far, so a reader that came late sees the turn from its start
  if (since < 0 && s.running) {
    const start = all.findLast((e) => e.type === "turn.start"), last = past.length ? past[past.length - 1].seq : 0;
    if (start) for (const e of all) if (e.seq >= start.seq && e.seq > last) stream.send(e.type, e, e.seq);
  }
  const sub = (e) => stream.send(e.type, e, e.seq);
  s.subs.add(sub);
  req.on("close", () => { s.subs.delete(sub); stream.close(); });
  return null;
}
const loginOf = (st, full) => {
  const p = signin.pending();
  return { known: !!(st && st.known), logged_in: !!(st && st.logged_in), method: (st && st.method) || null,
           plan: (st && st.plan) || (hub.account && hub.account.subscriptionType) || null, expires_at: (st && st.expires_at) || null,
           checked_at: (st && st.checked_at) || null, signing_in: !!p,
           // the last check the CLI did not answer (a held answer, DGO-4453): what is said is the last known one, and this says since when
           ...(st && st.unanswered_at ? { unanswered_at: st.unanswered_at } : {}),
           ...(full ? { email: (st && st.email) || (hub.account && hub.account.email) || null,
                        organization: (st && st.organization) || (hub.account && hub.account.organization) || null } : {}) };
};

// ── agent.v1 ──────────────────────────────────────────────────────────────────────────────────────────────────────
async function agent(req, res, url) {
  const p = url.pathname;
  if (p === "/healthz") return { ok: true };
  if (req.method === "GET" && p === "/v1/limits") return { concurrency: MAX_TURNS || null, headless: true, steer: true, receipts: true, first_words: "stream" };
  if (p === "/v1/health") {
    const st = signin.known(), n = hub.turnsNow(), out = !!(st && st.known && !st.logged_in);
    return { ok: !out, provider: APP_ID, version: VERSION, harness: "claude-code", harness_ms: 0, uptime_s: Math.round((Date.now() - startedAt) / 1000),
             stream: true, login: loginOf(st, false), max_turns: MAX_TURNS, active: n.workers, running: n.running, owner: n.owner,
             owner_outside: true, queued: hub.lineLength(), live: n.live, max_live: MAX_LIVE, plan: hub.limits,
             ...(out ? { code: "signed-out", error: SIGNED_OUT } : {}),
             ...(url.searchParams.get("deep") ? { sessions: hub.all().length } : {}) };
  }
  if (!authorized(req)) throw new Fail(401, "token", "missing or wrong bearer token");
  if (p === "/v1/login" && req.method === "GET") return { ...loginOf(await signin.status(), true), link: LINK };
  if (p.startsWith("/v1/login")) throw new Fail(405, "on-the-screen", `a sign-in is made on the app's screen (${LINK}), by the person whose account it is`);
  if (p === "/v1/models") {
    return { default: { provider: "anthropic", model: hub.defaults.model || "the account's default", effort: hub.defaults.effort },
             groups: [], models: catalog(), modes: MODES, composer: { ...hub.defaults } };
  }
  if (p === "/v1/presets") return { presets: [{ id: "claude-code", name: "Claude Code", isDefault: true, description: "sessions of the Claude Code CLI, headless, on the office checkout" }] };
  if (p === "/v1/opening" && req.method === "GET") return opening.list();
  if (p === "/v1/opening" && req.method === "POST") return openingTo(req, res, await json(req));
  if (p === "/v1/words" && req.method === "POST") return words(await json(req));
  if (p === "/v1/permissions") return { permissions: MODES.map((m) => ({ ...m, isDefault: m.id === hub.defaults.mode })) };
  if (p === "/v1/sessions" && req.method === "GET") return { sessions: hub.list(!!url.searchParams.get("all")) };
  if (p === "/v1/sessions" && req.method === "POST") return hub.create(await json(req));
  // a message that waits, put into the running turn or taken back, as Azaria's own queue does it (DGO-4616)
  const q = req.method === "POST" && p.match(/^\/v1\/sessions\/([^/]+)\/queue\/([A-Za-z0-9-]+)$/);
  if (q) {
    const { action } = await json(req);
    if (!["steer", "remove", "go"].includes(action)) throw new Fail(400, "action", "action is steer, remove or go");
    return [202, await hub.get(q[1]).requeue(q[2], action)];
  }
  const shown = req.method === "GET" && p.match(/^\/v1\/sessions\/([^/]+)\/media\/([A-Za-z0-9_.-]{1,120})$/);
  if (shown) {                                              // what a step opened (media.mjs)
    const file = await mediaOf(hub.get(shown[1]).past(3000), shown[2]);
    if (!file) throw new Fail(404, "media", "no picture, sound or video of that step is here");
    res.writeHead(200, { "content-type": file.type, "content-length": file.bytes.length, "cache-control": "no-store", "x-content-type-options": "nosniff" });
    res.end(file.bytes);
    return null;
  }
  const m = p.match(/^\/v1\/sessions\/([^/]+)(?:\/([a-z]+))?$/);
  if (!m) throw new Fail(404, "no-route", `no route ${req.method} ${p}`);
  const s = hub.get(m[1]), verb = m[2] || "";
  if (!verb && req.method === "GET") return s.summary();
  if (!verb && req.method === "DELETE") return hub.archive(s);
  if (verb === "messages" && req.method === "POST") return hub.message(s, await json(req));
  if (verb === "messages") {
    const limit = Math.max(1, Math.min(500, Number(url.searchParams.get("limit") || 50)));
    const evs = s.past(3000);
    // `first=1`: from the conversation's opening, not its end (who opened it and for what: Azaria's titles, DGO-4459)
    if (url.searchParams.get("first") === "1") return { events: evs.slice(0, limit), has_more: evs.length > limit, first: true };
    return { events: evs.slice(-limit), has_more: evs.length > limit };
  }
  if (verb === "events") return follow(req, res, s, url);
  if (verb === "upload" && req.method === "POST") return takeFile(req, url, s);
  if (verb === "cancel" && req.method === "POST") {
    if (!s.running && hub.placeOf(s.id)) { hub.dropLine(s.id); return [202, { id: s.id, cancelled: true, note: "its message left the line; nothing had started" }]; }
    return [202, { id: s.id, ...(await s.interrupt()) }];
  }
  if (verb === "rename" && req.method === "POST") return hub.rename(s, (await json(req)).title);
  if (verb === "model" && req.method === "POST") return hub.model(s, await json(req));
  if (verb === "mode" && req.method === "POST") return hub.mode(s, await json(req));
  if (verb === "archive" && req.method === "POST") return hub.archive(s);
  if (verb === "unarchive" && req.method === "POST") return hub.unarchive(s);      // out of the archive again (DGO-4668)
  // what each turn changed in files, and its undo (changes.mjs, DGO-4612). An undo that cannot be answers 200 with `blocked`
  if (verb === "changes" && req.method === "GET") {
    const name = url.searchParams.get("file");
    if (!name) return { id: s.id, turns: hub.changes.turns(s.rec.uuid) };
    const one = await hub.changes.diff(s.rec.uuid, Number(url.searchParams.get("turn")), name);
    if (!one) throw new Fail(404, "changes/file", "this turn did not change that file");
    return { id: s.id, ...one };
  }
  if (verb === "undo" && req.method === "POST") {
    const b = await json(req);
    if (!Number.isSafeInteger(b.turn)) throw new Fail(400, "undo/turn", "turn is the number of the turn to take back");
    if (s.busy) throw new Fail(409, "undo/running", "the conversation is at work: stop it first");
    return { id: s.id, ...(await hub.changes.undo(s.rec.uuid, b)) };
  }
  if (verb === "commands") return { commands: [] };
  if (verb === "goal") return { goal: null };
  if (verb === "subagents") return { subagents: [] };
  throw new Fail(501, "not-implemented", `${verb || req.method} is not offered by «קלוד קוד»`);
}

// ── the screen ────────────────────────────────────────────────────────────────────────────────────────────────────
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png" };
function file(res, rel) {
  const f = path.join(STATIC, path.normalize(rel).replace(/^(\.\.[/\\])+/, ""));
  if (!f.startsWith(STATIC)) throw new Fail(404, "no-file", "no such file");
  let body;
  try { body = fs.readFileSync(f); } catch { throw new Fail(404, "no-file", "no such file"); }
  res.writeHead(200, { "content-type": TYPES[path.extname(f)] || "application/octet-stream", "cache-control": "no-cache" });
  res.end(body);
  return null;
}
const tries = new Set();                                 // the sessions this screen opened, the only ones it follows
// only the edge, the console and a linked console reach the screen, after the office's sign-in (peers.mjs)
const peerAllowed = createPeerGate(screenPeers(env));
async function screen(req, res, url) {
  const p = url.pathname;
  if (p === "/healthz") return { ok: true };
  if (!(await peerAllowed(req.socket.remoteAddress)))
    throw new Fail(403, "not-through-the-console", "«קלוד קוד»'s screen opens through the office's console, after its sign-in");
  if (req.method === "POST" && req.headers["x-requested-with"] !== "claude-code") throw new Fail(403, "csrf", "a request of this screen only");
  if (p === "/api/state") {
    const st = await signin.status(url.searchParams.get("fresh") === "1");
    return { app: APP_ID, version: VERSION, login: loginOf(st, true), pending: signin.pending(), turns: hub.turnsNow(), max_turns: MAX_TURNS,
             sessions: hub.all().length, limits: hub.limits };
  }
  if (p === "/api/connect" && req.method === "POST") return { pending: await signin.start(await json(req)) };
  if (p === "/api/connect/code" && req.method === "POST") {
    const r = await signin.submit((await json(req)).code);
    return { ok: r.ok, said: r.said, login: loginOf(r.status, true) };
  }
  if (p === "/api/connect/cancel" && req.method === "POST") return signin.cancel();
  if (p === "/api/disconnect" && req.method === "POST") { const r = await signin.logout(); return { ok: r.ok, login: loginOf(r.status, true) }; }
  if (p === "/api/try" && req.method === "POST") {
    const b = await json(req), text = String(b.text || "").trim().slice(0, 4000);
    if (!text) throw new Fail(400, "no-text", "text is required");
    const [, out] = hub.create({ text, title: `בדיקה מהמסך · ${text.slice(0, 40)}`, source: "screen", lane: "owner" });
    tries.add(out.id);
    return { id: out.id };
  }
  const t = p.match(/^\/api\/try\/(local_[0-9a-f-]{36})\/events$/);
  if (t && tries.has(t[1])) return follow(req, res, hub.get(t[1]), url);
  if (req.method === "GET" && (p === "/" || p === "/index.html")) return file(res, "index.html");
  if (req.method === "GET" && /^\/[a-z0-9._-]+\.(js|css|svg|png)$/.test(p)) return file(res, p.slice(1));
  throw new Fail(404, "no-route", "no such page");
}

function serve(handler) {
  return async (req, res) => {
    const url = new URL(req.url, "http://adapter");
    try {
      const out = await handler(req, res, url);
      if (out === null) return;
      const [status, body] = Array.isArray(out) ? out : [200, out];
      res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
      res.end(JSON.stringify(body));
    } catch (e) {
      const status = e instanceof Fail || e instanceof SigninFail ? e.status : 500;
      if (status === 500) log(`${req.method} ${url.pathname}: ${e.stack || e.message}`);
      if (!res.headersSent) res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
      res.end(JSON.stringify({ error: e.message || String(e), code: e.code || "internal", ...(e.extra || {}) }));
    }
  };
}

function main() {
  fs.mkdirSync(STATE, { recursive: true });
  TOKEN = fs.readFileSync(TOKEN_FILE, "utf8").trim();
  execFile(BIN, ["--version"], { env: childEnv, timeout: 20000 }, (err, out) => { VERSION = String(out || "").trim().split(/\s/)[0] || ""; log(`Claude Code ${VERSION || "(version unknown)"}`); });
  signin.status(true).then((s) => log(s.logged_in ? `signed in (${s.plan || s.method || "account"}), until ${s.expires_at || "?"}` : "not signed in — the screen's button signs it in"));
  setInterval(() => { signin.status(true).catch(() => {}); }, 60000).unref();
  setTimeout(() => signin.watch().catch(() => {}), 20000).unref();
  setInterval(() => { signin.watch().catch((e) => log(`watch: ${e.message}`)); }, 15 * 60000).unref();
  // a kept connection lives 65 s, not node's 5: Azaria's screen, asking every few seconds, met one just closing (DGO-3360)
  http.createServer({ keepAliveTimeout: 65000 }, serve(agent)).listen(PORT, "0.0.0.0", () => log(`agent.v1 on :${PORT} · office ${OFFICE} · at most ${MAX_TURNS || "any"} workers' turns`));
  http.createServer(serve(screen)).listen(SCREEN_PORT, "0.0.0.0", () => log(`the screen on :${SCREEN_PORT}`));
  for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => { log(`${sig}: closing the sessions`); signin.stop(); opening.stop(); hub.shutdown(); setTimeout(() => process.exit(0), 3000).unref(); });
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) main();
export { agent, screen, catalog, hub, signin };
