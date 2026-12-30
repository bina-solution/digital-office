// engine.mjs — Azaria's agent.v1 door answers with the office's DEFAULT engine (the owner, msgs 1895/1915, 2026-11-26).
//
// «עזריה בקבוצה משתמש בעזריה … ועזריה בקבוצה משתמש במה שמוגדר ברירת מחדל (כרגע זה קלוד דסקטופ דרך יישום עזריה)»;
// «גם כאן זה צריך לעבור דרך יישום עזריה כדי שיעבוד בהמשך מול כל ספק».
//
// Azaria's SCREEN already runs a conversation on either engine (ui.mjs `POST /ui/sessions {engine}`): her own harness,
// or the office's official Claude app (apps/bina-claude, agent.v1 on :3091). Her agent.v1 door — what `dgo agent`,
// a linked office and azaria-group's relay speak — ran only the harness. This file gives that door the same choice,
// made ONCE per office: $DSH_HOME/default-engine.json, {"engine": "azaria" | "claude", "app": "<a Claude app id>"},
// read and written at GET / PUT /v1/engine. With no file the engine is Azaria's own, exactly as before.
//
// On «claude» a new conversation (POST /v1/sessions without a `preset`, or with `engine: "claude"`) is opened IN the
// Claude app, and from then on it is that app's: its id is the app's (`local_…`, or `pending-…` until it starts),
// and every request on it (`/v1/sessions/<id>[/…]`) is forwarded to the app as it came — method, query and body —
// and its answer goes back as the app gave it: the status, the body, a stream. A caller therefore reads the app's
// own words (`"code":"waiting"`, `"at-cap"`, …), which is what azaria-group's relay acts on. The list
// (GET /v1/sessions) carries the app's conversations beside the harness's while the engine is «claude».
// An explicit `preset` (or `engine: "azaria"`) is always a harness conversation, so Raphael and the local preset are
// unchanged. Which Claude app: the file's `app` (default `bina-claude`), its container `<app>-<office>`, its door
// `http://<app>:3091`; its action token read from its own container as ui.mjs and `dgo agent --app` read it, held in
// memory, read again once when the app answers 401. A permission mode is never set here: a conversation runs in the
// mode the Claude app gives it.
//
// EVERY FACE OF AZARIA HAS A MODEL (DGO-4344; the owner, 2026-12-27: «לקבוע בכל רגע נתון בהגדרות על איזה מודל כל אחד
// מהפנים של עזריה»). The same file holds it: the default's Claude `model` and `effort`, and `faces`, one entry for each
// of FACES that was ever set — {"follow": true} (as the default) or a choice of its own: {engine: "azaria", provider,
// model, effort?} | {engine: "claude", app, model?, effort?}. What a face means, and who writes it, is faces.mjs.
import { execFile } from "node:child_process";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";

export const ENGINES = ["azaria", "claude"];
export const FACES = ["chat", "widget", "press", "group", "live"];
const EFFORT = /^[a-z][a-z0-9-]{0,20}$/;
const CLAUDE_MODEL = /^claude-[a-z0-9-]{1,60}$/;
const APP_ID = /^[a-z0-9][a-z0-9-]{0,62}$/;
const CLAUDE_ID = /^(local_|pending-)[A-Za-z0-9_.-]{1,96}$/;
const CLAUDE_DEFAULT = "bina-claude";
const LIST_MS = 15000;
const TURNS_MS = 2500;              // inside /v1/health, beside the harness's own 4 s probe (self-update's curl waits 5 s)
const MODELS_MS = 5000;             // as ui.mjs reads the same catalog

class EngineFail extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

function readToken(container) {
  return new Promise((resolve, reject) => {
    execFile("docker", ["exec", container, "sh", "-c", 'cat "$AGENT_TOKEN_FILE"'], { timeout: 10000 }, (err, out) => {
      const t = String(out || "").trim();
      if (err || !t) return reject(new EngineFail(502, "no-app", `the Claude app's token could not be read from ${container}; nothing was sent`));
      resolve(t);
    });
  });
}

export function createEngines({ home = process.env.DSH_HOME || "/data/dsh", deployment = process.env.DEPLOYMENT_NAME || "bina-deployment",
                                tokenReader = readToken, apiOf = (app) => `http://${app}:3091`, timeoutMs = 250000,
                                turnsMs = TURNS_MS, modelsMs = MODELS_MS } = {}) {
  const file = path.join(home, "default-engine.json");
  const tokens = new Map();

  const kept = () => { try { return JSON.parse(readFileSync(file, "utf8")) || {}; } catch { return {}; } };   // no choice made: Azaria's own
  function keep(doc) {
    mkdirSync(home, { recursive: true });
    const tmp = `${file}.tmp`;
    writeFileSync(tmp, JSON.stringify(doc) + "\n", { mode: 0o644 });
    renameSync(tmp, file);
  }
  // a choice in Claude, by its shape: the app, and the model and level when they are named
  function inClaude(b) {
    const app = String(b.app || CLAUDE_DEFAULT);
    if (!APP_ID.test(app)) throw new EngineFail(400, "app", "app is a Claude app's id, e.g. bina-claude");
    if (b.model && !CLAUDE_MODEL.test(String(b.model))) throw new EngineFail(400, "model", "model is a Claude model's id, e.g. claude-opus-5-6");
    if (b.effort && !EFFORT.test(String(b.effort))) throw new EngineFail(400, "effort", "effort is a thinking level, e.g. xhigh");
    return { engine: "claude", app, ...(b.model ? { model: String(b.model) } : {}), ...(b.effort ? { effort: String(b.effort) } : {}) };
  }

  function current() {
    const d = kept();
    if (d.engine === "claude") { try { return inClaude(d); } catch { return { engine: "claude", app: CLAUDE_DEFAULT }; } }
    return { engine: "azaria", app: null };
  }

  function choose(b) {
    const engine = String((b && b.engine) || "");
    if (!ENGINES.includes(engine)) throw new EngineFail(400, "engine", `engine is one of ${ENGINES.join(", ")}`);
    const { faces } = kept();
    keep({ ...(engine === "claude" ? inClaude(b) : { engine }), ...(faces ? { faces } : {}) });
    return current();
  }

  // what was set for a face, as kept → {follow: true} | a choice | null (never set)
  const face = (name) => { const f = kept().faces?.[name]; return f && typeof f === "object" ? f : null; };
  function setFace(name, b) {
    if (!FACES.includes(name)) throw new EngineFail(400, "face", `face is one of ${FACES.join(", ")}`);
    let f = { follow: true };
    if (!b.follow) {
      if (!ENGINES.includes(b.engine)) throw new EngineFail(400, "engine", `engine is one of ${ENGINES.join(", ")}`);
      if (b.engine === "azaria" && !(b.provider && b.model)) throw new EngineFail(400, "model", "provider and model are required");
      f = b.engine === "claude" ? inClaude(b)
        : { engine: "azaria", provider: String(b.provider), model: String(b.model), ...(b.effort ? { effort: String(b.effort) } : {}) };
    }
    const d = kept();
    keep({ engine: "azaria", ...d, faces: { ...d.faces, [name]: f } });
    return f;
  }

  // the Claude app of a caller who asks for Claude and names no app — azaria-group, whose own setting names a model
  // alone: the app chosen for the group, else the default's
  const askedApp = () => { const g = face("group"); return g?.engine === "claude" ? g.app : current().app || CLAUDE_DEFAULT; };

  // the Claude app a NEW conversation goes to, or null for the harness
  function claudeFor(b) {
    const asked = String((b && b.engine) || "");
    if (asked === "azaria" || (b && b.preset && asked !== "claude")) return null;
    const cur = current();
    if (asked === "claude") return APP_ID.test(String((b && b.app) || "")) ? b.app : askedApp();
    return cur.engine === "claude" ? cur.app : null;
  }

  const isClaudeId = (id) => CLAUDE_ID.test(String(id || ""));

  async function tokenOf(app, fresh = false) {
    if (fresh || !tokens.has(app)) tokens.set(app, await tokenReader(`${app}-${deployment}`, app));
    return tokens.get(app);
  }

  // one request to the app → { status, headers, body } (buffered), or the response piped to `res` (a stream).
  // WHAT A FAILURE MEANS is said by WHEN it happened, because the relay acts on the words: a 502 «nothing was sent»
  // is sent again, a 504 «may or may not have been delivered» is taken as delivered and never sent twice. Before the
  // connection was made (refused, no such host) nothing left this door: 502. Once it was made the app may have read
  // the request — a reset mid-drive is the app restarting with the message in hand (second reader) — so it is a 504.
  // A fresh socket per request (agent: false): a kept-alive one that went stale would fail after «connect» with a
  // request that never arrived, and would be told as «may have been delivered» — the message lost.
  function send(app, token, method, pathAndQuery, body, accept, res, limitMs = timeoutMs) {
    return new Promise((resolve, reject) => {
      const u = new URL(apiOf(app) + pathAndQuery);
      const headers = { ...(token ? { authorization: `Bearer ${token}` } : {}), accept: accept || "application/json" };
      if (body && body.length) { headers["content-type"] = "application/json; charset=utf-8"; headers["content-length"] = body.length; }
      let connected = false;
      const r = http.request({ hostname: u.hostname, port: u.port || 80, path: u.pathname + u.search, method, headers, timeout: limitMs,
                               agent: false }, (up) => {
        if (res && up.statusCode !== 401 && /event-stream/.test(String(up.headers["content-type"] || ""))) {
          res.writeHead(up.statusCode, { "content-type": up.headers["content-type"], "cache-control": "no-store", connection: "keep-alive",
                                         "x-accel-buffering": "no" });
          up.pipe(res);
          res.on("close", () => up.destroy());
          up.on("close", () => { try { res.end(); } catch { /* gone */ } });   // a stream the app cut ends here too
          return resolve(null);
        }
        const chunks = [];
        up.on("data", (c) => chunks.push(c));
        up.on("end", () => resolve({ status: up.statusCode, type: up.headers["content-type"] || "application/json; charset=utf-8", body: Buffer.concat(chunks) }));
        up.on("error", () => reject(maybeSent(app)));
      });
      r.on("socket", (s) => { if (!s.connecting) connected = true; else s.once("connect", () => { connected = true; }); });
      // the request went out and no answer came: it may have been delivered — the caller is told so, never a retry
      // (a connection that never came up sent nothing: 502, the same rule as below)
      r.on("timeout", () => r.destroy(connected
        ? new EngineFail(504, "timeout", `the Claude app (${app}) did not answer in ${Math.round(limitMs / 1000)} s; the message may or may not have been delivered`)
        : new EngineFail(502, "no-app", `the Claude app (${app}) could not be reached in ${Math.round(limitMs / 1000)} s; nothing was sent`)));
      r.on("error", (e) => reject(e instanceof EngineFail ? e : connected ? maybeSent(app, e)
        : new EngineFail(502, "no-app", `the Claude app (${app}) did not answer (${e.code || e.message}); nothing was sent`)));
      if (body && body.length) r.write(body);
      r.end();
    });
  }
  const maybeSent = (app, e) => new EngineFail(504, "cut", `the connection to the Claude app (${app}) broke after the request went out (${(e && (e.code || e.message)) || "closed"}); the message may or may not have been delivered`);

  // a request with the app's token; a 401 (a replaced token) is asked again ONCE with the token read anew
  async function call(app, method, pathAndQuery, body, accept, res, limitMs) {
    let got = await send(app, await tokenOf(app), method, pathAndQuery, body, accept, res, limitMs);
    if (got && got.status === 401) got = await send(app, await tokenOf(app, true), method, pathAndQuery, body, accept, res, limitMs);
    return got;
  }

  async function readAll(req, limit = 8 << 20) {                     // the same cap as server.mjs's jsonBody
    const chunks = []; let n = 0;
    for await (const c of req) { n += c.length; if (n > limit) throw new EngineFail(413, "too-large", "body too large"); chunks.push(c); }
    return Buffer.concat(chunks);
  }

  function write(res, got) {
    if (!got) return;                                                  // a stream: already piped
    res.writeHead(got.status, { "content-type": got.type, "cache-control": "no-store" });
    res.end(got.body);
  }

  function failTo(res, e) {
    const status = e instanceof EngineFail ? e.status : 502;
    if (res.headersSent) { try { res.end(); } catch { /* gone */ } return; }
    res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
    res.end(JSON.stringify({ error: e.message, code: e.code || "no-app" }));
  }

  // GET / PUT /v1/engine → true when it answered
  async function handle(req, res, p) {
    if (p !== "/v1/engine") return false;
    try {
      if (req.method === "PUT" || req.method === "POST") {
        let b = {};
        const raw = await readAll(req);
        try { b = raw.length ? JSON.parse(raw.toString("utf8")) : {}; } catch { throw new EngineFail(400, "bad-json", "body is not JSON"); }
        write(res, { status: 200, type: "application/json; charset=utf-8", body: Buffer.from(JSON.stringify(choose(b))) });
      } else if (req.method === "GET") {
        // ?engine=claude: where a caller who asks for Claude and names no app would open (the group's relay)
        const claude = new URL(req.url, "http://x").searchParams.get("engine") === "claude";
        write(res, { status: 200, type: "application/json; charset=utf-8", body: Buffer.from(JSON.stringify({ ...(claude ? { engine: "claude", app: askedApp() } : current()), engines: ENGINES })) });
      } else throw new EngineFail(405, "method", "GET or PUT");
    } catch (e) { failTo(res, e); }
    return true;
  }

  // which Claude app each conversation is in (its id → the app), so a request goes to the app that holds it, whatever
  // the default is now; one not known here goes to the default's app. KEPT in a file beside the engine's choice
  // (DGO-4336): with two Claude apps both naming conversations `local_…`, a map lost at a restart of this door sent
  // «קלוד קוד»'s conversation to the desktop, which answered «no such session». The newest OWNERS_KEEP are kept.
  const ownersFile = path.join(home, "claude-owners.json"), OWNERS_KEEP = 5000;
  const owner = new Map();
  try {
    const kept = JSON.parse(readFileSync(ownersFile, "utf8"));
    for (const [id, app] of Object.entries(kept || {})) if (CLAUDE_ID.test(id) && APP_ID.test(String(app))) owner.set(id, String(app));
  } catch { /* none kept yet */ }
  let ownersT = null;
  const keepOwners = () => {
    if (ownersT) return;
    ownersT = setTimeout(() => {
      ownersT = null;
      while (owner.size > OWNERS_KEEP) owner.delete(owner.keys().next().value);
      try { mkdirSync(home, { recursive: true }); writeFileSync(`${ownersFile}.tmp`, JSON.stringify(Object.fromEntries(owner)) + "\n"); renameSync(`${ownersFile}.tmp`, ownersFile); }
      catch { /* the map still holds them for this run */ }
    }, 500);
    if (ownersT.unref) ownersT.unref();
  };
  const own = (id, app) => { if (owner.get(id) !== app) { owner.delete(id); owner.set(id, app); keepOwners(); } };
  const appFor = (id) => owner.get(id) || current().app || CLAUDE_DEFAULT;

  // a new conversation in the Claude app `app`, from the body POST /v1/sessions already read → [status, body]; a door
  // that could not open it answers in the words above (502 nothing sent / 504 maybe), never as this door's own fault
  async function create(app, b) {
    const { engine: _e, app: _a, ...asked } = b || {};
    // a caller who names no model gets the default's, when the default is this app
    const cur = current(), rest = asked.model || cur.app !== app || !cur.model ? asked
      : { ...asked, model: cur.model, ...(!asked.effort && cur.effort ? { effort: cur.effort } : {}) };
    let got;
    try { got = await call(app, "POST", "/v1/sessions", Buffer.from(JSON.stringify(rest))); }
    catch (e) { return [e instanceof EngineFail ? e.status : 502, { error: e.message, code: e.code || "no-app" }]; }
    let doc = null;
    try { doc = JSON.parse(got.body.toString("utf8")); } catch { doc = { error: got.body.toString("utf8").slice(0, 300) }; }
    if (doc && typeof doc === "object" && !Array.isArray(doc) && typeof doc.id === "string" && isClaudeId(doc.id)) {
      own(doc.id, app);
      return [got.status, { ...doc, engine: "claude", app }];
    }
    return [got.status, doc];
  }

  // any request on a Claude conversation, forwarded as it came; the answer written to `res`
  async function forward(req, res, p, search, id) {
    const app = appFor(id);
    try {
      // (a file from a screen in another office, DGO-4753: as large as that screen takes, ui.mjs MAX_UPLOAD)
      const body = req.method === "GET" || req.method === "HEAD" ? null : await readAll(req, /\/upload$/.test(p) ? 26 << 20 : undefined);
      const got = await call(app, req.method, p + (search || ""), body, req.headers.accept, res);
      // a promise that became a conversation keeps its app under its new id (only that answer is read for it)
      if (got && got.status < 300 && req.method === "POST" && String(id || "").startsWith("pending-")) {
        try { const d = JSON.parse(got.body.toString("utf8")); if (d && isClaudeId(d.id)) own(d.id, app); } catch { /* not JSON */ }
      }
      write(res, got);
    } catch (e) { failTo(res, e); }
  }

  // the last events of a Claude conversation; none when its app does not say
  async function events(id, limit) {
    const d = json(await call(appFor(id), "GET", `/v1/sessions/${encodeURIComponent(id)}/messages?limit=${limit}`).catch(() => null));
    return Array.isArray(d?.events) ? d.events : [];
  }
  // the picture, sound or video a step of a Claude conversation opened, from the app's own container; null when it has none to give.
  // An app that is away or fails is said as such, and never as «there is none»: whoever asked would remember it
  async function media(id, key) {
    const got = await call(appFor(id), "GET", `/v1/sessions/${encodeURIComponent(id)}/media/${encodeURIComponent(key)}`);
    if (got.status !== 200 && got.status !== 404) throw new EngineFail(502, "no-app", `the Claude app answered ${got.status} for what a step opened`);
    return got.status === 200 && /^(image|audio|video)\//.test(got.type) ? { type: got.type, bytes: got.body } : null;
  }

  // the Claude app's conversations, for the list, while the engine is «claude» → { sessions, ok }. The list is
  // everyone's, so the app gets LIST_MS, never the long wait a message may need; one that is away or slow is `ok:
  // false`, which the list says as `partial` (a caller looking for a conversation there knows it was not asked).
  // `?engine=claude` asks for the app's list on any default, as `models` does: the group's own session opened there with
  // `engine: "claude"` is looked for in it after a start the app could not confirm (azaria-group relay, DGO-3143)
  async function list(search) {
    const cur = current();
    const asked = new URLSearchParams(search || "").get("engine") === "claude";
    if (cur.engine !== "claude" && !asked) return { sessions: [], ok: true };
    const app = asked ? askedApp() : cur.app;
    try {
      const got = await call(app, "GET", "/v1/sessions" + (search || ""), null, undefined, undefined, LIST_MS);
      if (got.status !== 200) return { sessions: [], ok: false };
      const rows = (JSON.parse(got.body.toString("utf8")) || {}).sessions;
      if (!Array.isArray(rows)) return { sessions: [], ok: false };
      for (const s of rows) if (s && isClaudeId(s.id) && !owner.has(s.id)) own(s.id, app);
      return { sessions: rows.map((s) => ({ ...s, engine: "claude", app })), ok: true };
    } catch { return { sessions: [], ok: false }; }
  }

  // what the default engine says of itself, for the two answers of this door a caller plans by (azaria-group's desk
  // lanes, DGO-2620): its model catalog (GET /v1/models → `models`, which a lane picks its family from) and its cap of
  // running turns (GET /v1/health → max_turns/active/queued, of which the relay keeps one for the group's answerer).
  // The harness answers neither, so on «claude» a caller of this door saw DeepSeek's catalog and no cap (msg 1915:
  // «כדי שיעבוד בהמשך מול כל ספק»). null while the engine is Azaria's own or the app does not say: the harness's alone.
  // Each is a DEADLINE in all, the token read included (an http timeout is an idle one): the door's own answer never
  // waits longer for the app than that (the second reader).
  const within = (ms, p) => {
    let t;
    return Promise.race([p.catch(() => null), new Promise((r) => { t = setTimeout(() => r(null), ms); })]).finally(() => clearTimeout(t));
  };
  const json = (got) => { try { return got && got.status === 200 ? JSON.parse(got.body.toString("utf8")) : null; } catch { return null; } };
  // `engine` «claude» asks for the Claude app's catalog whatever the default: the app a conversation asked with
  // `engine: "claude"` opens in (claudeFor), which the group's «/sonnet» does on any default. The families left its «/»
  // menu when the HP's default became Azaria's own (2026-12-06, DGO-3134; msg 3429: «אם אני מחליף ספק, הכל אמור
  // להמשיך לעבוד חלק»). Not asked, a door on Azaria's own never reaches a Claude app.
  async function models(engine = "") {
    const cur = current();
    if (cur.engine !== "claude" && engine !== "claude") return null;
    return catalogOf(engine === "claude" ? askedApp() : cur.app);
  }
  // one Claude app's model list, null when it does not say
  async function catalogOf(app) {
    const d = json(await within(modelsMs, call(app, "GET", "/v1/models", null, undefined, undefined, modelsMs)));
    return d && Array.isArray(d.models) && d.models.length ? d.models : null;
  }
  async function turns(engine = "") {
    const cur = current();
    if (cur.engine !== "claude" && engine !== "claude") return null;
    // the app answers its health before its token gate (apps/bina-claude), so it is asked without one: a health of this
    // door, which nobody signs, never starts a `docker exec` for a token
    const app = engine === "claude" ? askedApp() : cur.app;
    const d = json(await within(turnsMs, send(app, "", "GET", "/v1/health", null, undefined, undefined, turnsMs)));
    const cap = Number(d && d.max_turns);
    // `owner_outside` (DGO-3169): the app counts only the workers' turns, never the owner's — the relay then keeps no
    // slot for his group's answerer
    const room = cap > 0 ? { max_turns: cap, active: Number(d.active) || 0, queued: Number(d.queued) || 0,
                             ...(d.owner_outside === true ? { owner_outside: true } : {}) } : null;
    // …and what the app says of itself while it is not ok, in its own code and words (DGO-4759): a caller that planned
    // by the cap alone never heard that no conversation could start there — a dialog over the app, a sign-in run out
    const said = d && d.ok === false ? { app: { id: app, ok: false, code: String(d.code || ""), error: String(d.error || "") } } : null;
    return room || said ? { ...room, ...said } : null;
  }

  return { current, choose, face, setFace, catalogOf, claudeFor, isClaudeId, handle, create, forward, events, media, list, models, turns, file, appFor };
}
