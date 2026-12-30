// Azaria's agent.v1 door on the office's DEFAULT engine (engine.mjs; the owner, msgs 1895/1915). With no choice made
// nothing changes; on «claude» a new conversation opens in the Claude app and every request on it reaches the app that
// holds it as it came and comes back as the app answered (status, body, a stream), the app's conversations are in the
// list, an explicit preset stays Azaria's, a replaced token is read again once, and a failure is said by WHEN it
// happened in the words the group's relay acts on: 502 «nothing was sent» only when nothing left this door, 504 «may or
// may not have been delivered» once the request went out. Fake agent.v1 apps stand in for bina-claude (and a second
// Claude app, bina-claude-2). Run: node test_engine.mjs
import http from "node:http";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createEngines } from "./engine.mjs";

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// the fake Claude apps, one server: /<app>/v1/… — what each was asked (app, method, path, token, body)
const fakes = { token: { "bina-claude": "tok-1", "bina-claude-2": "tok-b" }, calls: [], busy: false };
const last = () => fakes.calls.at(-1) || {};
const fake = http.createServer(async (req, res) => {
  const [, app, ...rest] = req.url.split("/");
  const url = "/" + rest.join("/");
  let body = "";
  for await (const c of req) body += c;
  fakes.calls.push({ app, method: req.method, url, auth: req.headers.authorization || "", body });
  const send = (code, j) => { res.writeHead(code, { "content-type": "application/json" }); res.end(JSON.stringify(j)); };
  if (fakes.hang && (url === "/v1/health" || url === "/v1/models")) return;          // took the request, never answers
  // the real app answers its health before its token gate (apps/bina-claude/adapter/server.mjs)
  if (req.method === "GET" && url === "/v1/health") return send(200, { ok: true, provider: "bina-claude", max_turns: 8, active: 6, queued: 1,
                                                                       ...(fakes.ownerOutside ? { owner_outside: true, running: 9 } : {}),
                                                                       ...(fakes.notOk || {}) });
  if (req.headers.authorization !== `Bearer ${fakes.token[app]}`) return send(401, { error: "missing or wrong bearer token", code: "token" });
  if (req.method === "GET" && url === "/v1/sessions") return send(200, { sessions: [{ id: `local_${app.length}aa`, title: `of ${app}` }] });
  if (req.method === "POST" && url === "/v1/sessions") {
    if (body.includes("FAILSTART")) return req.socket.destroy();          // the app took the start and broke off
    return send(201, { id: app === "bina-claude" ? "local_new1" : "local_new2", preset: "claude-desktop" });
  }
  if (req.method === "POST" && url.endsWith("/messages")) {
    if (body.includes("RESET")) return req.socket.destroy();               // read the whole message, then the app went away
    return fakes.busy ? send(409, { error: "the session waits on the owner (permission prompt); nothing was sent", code: "waiting" })
                      : send(202, { accepted: true, app });
  }
  if (req.method === "GET" && url === "/v1/sessions/local_new1?x=1") return send(200, { id: "local_new1", running: true });
  if (url === "/v1/sessions/local_new1/media/t1") { res.writeHead(200, { "content-type": "image/png" }); return res.end("bytes"); }
  if (url === "/v1/sessions/local_new1/media/t4") return send(500, { error: "x" });
  if (url === "/v1/sessions/local_new1/media/t2") { res.writeHead(200, { "content-type": "text/html" }); return res.end("<p>"); }
  if (req.method === "GET" && url === "/v1/models") return send(200, { default: { provider: "anthropic" },
    models: fakes.noModels ? [] : [{ id: "claude-opus-5-5" }, { id: "claude-sonnet-5-5" }] });
  if (req.method === "GET" && url.endsWith("/events")) {
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.write("event: open\ndata: {}\n\n");
    return url.includes("local_cut") ? setTimeout(() => res.socket.destroy(), 50) : res.end();
  }
  send(404, { error: "no route", code: "no-route" });
});
await new Promise((r) => fake.listen(0, "127.0.0.1", r));
const port = fake.address().port;

const home = mkdtempSync(path.join(tmpdir(), "engine-"));
let reads = 0;
const eng = createEngines({ home, deployment: "office", apiOf: (a) => `http://127.0.0.1:${port}/${a}`,
                            tokenReader: async (container, a) => { reads += 1; return container === `${a}-office` ? fakes.token[a] || "none" : "wrong"; } });

// a door shaped like server.mjs's hooks: /v1/engine, the list, a new conversation, and one conversation's requests
const door = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  const p = url.pathname;
  if (await eng.handle(req, res, p)) return;
  if (req.method === "GET" && p === "/v1/sessions") {
    const c = await eng.list();
    const rows = Array.isArray(c) ? c : c.sessions, ok = Array.isArray(c) ? true : c.ok;      // (an older list was a bare array)
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ sessions: [{ id: "session-h1", title: "harness" }, ...rows], partial: !ok }));
  }
  if (req.method === "POST" && p === "/v1/sessions") {
    let raw = ""; for await (const c of req) raw += c;
    const b = raw ? JSON.parse(raw) : {};
    const to = eng.claudeFor(b);
    const [status, doc] = to ? await eng.create(to, b) : [201, { id: "session-h2", preset: b.preset || null }];
    res.writeHead(status, { "content-type": "application/json" });
    return res.end(JSON.stringify(doc));
  }
  const m = p.match(/^\/v1\/sessions\/([A-Za-z0-9_.-]+)/);
  if (m && eng.isClaudeId(m[1])) return eng.forward(req, res, p, url.search, m[1]);
  res.writeHead(404); res.end("{}");
});
await new Promise((r) => door.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${door.address().port}`;
const ask = async (method, p, body) => {
  const r = await fetch(base + p, { method, headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(8000),
                                    ...(body ? { body: JSON.stringify(body) } : {}) });
  const text = await r.text();
  let json = null; try { json = JSON.parse(text); } catch { /* a stream */ }
  return { status: r.status, json, text, type: r.headers.get("content-type") || "" };
};

// 1. no choice made: Azaria's own, and nothing reaches a Claude app
check((await ask("GET", "/v1/engine")).json, { engine: "azaria", app: null, engines: ["azaria", "claude"] }, "no choice made: the engine is Azaria's own");
check((await ask("POST", "/v1/sessions", { text: "hi" })).json, { id: "session-h2", preset: null }, "no choice made: a new conversation is the harness's");
check((await ask("GET", "/v1/sessions")).json, { sessions: [{ id: "session-h1", title: "harness" }], partial: false }, "no choice made: the list is the harness's alone, whole");
check([await eng.models(), await eng.turns()], [null, null], "no choice made: the door's catalog and turns are the harness's alone");
check(fakes.calls.length, 0, "no choice made: no Claude app is asked");
check([(await eng.models("claude")).map((m) => m.id), last().app], [["claude-opus-5-5", "claude-sonnet-5-5"], "bina-claude"],
  "no choice made, the Claude app's catalog asked for (engine «claude»): the app's models — the group's «/sonnet» on any default (DGO-3134)");

// 2. a wrong choice is refused in words, and nothing is written
check((await ask("PUT", "/v1/engine", { engine: "gpt" })).status, 400, "an engine that is not one of the two is refused");
check((await ask("PUT", "/v1/engine", { engine: "claude", app: "Bad App" })).status, 400, "an app that is not an app id is refused");
check((await ask("GET", "/v1/engine")).json.engine, "azaria", "after the refusals the choice is unchanged");

// 3. the office chooses Claude
check((await ask("PUT", "/v1/engine", { engine: "claude" })).json, { engine: "claude", app: "bina-claude" }, "the office chooses Claude: kept, with the app");
check(JSON.parse(readFileSync(eng.file, "utf8")), { engine: "claude", app: "bina-claude" }, "the choice is one file in Azaria's home");
check((await eng.models()).map((m) => m.id), ["claude-opus-5-5", "claude-sonnet-5-5"], "on Claude the door's catalog carries the app's models (a desk lane picks opus/sonnet there)");
check([await eng.turns(), last().auth], [{ max_turns: 8, active: 6, queued: 1 }, ""], "on Claude the door's health carries the app's cap of running turns, asked without a token");
fakes.ownerOutside = true;
check(await eng.turns(), { max_turns: 8, active: 6, queued: 1, owner_outside: true },
  "an app whose cap is the workers' only says so (DGO-3169): the relay keeps no slot for the group's answerer");
fakes.ownerOutside = false;
// an app that is not ok is said in its own code and words (DGO-4759) — beside its cap, and with no cap at all
fakes.notOk = { ok: false, code: "dialog", error: "a dialog stands over the app («Usage limit reached»)" };
check(await eng.turns(), { max_turns: 8, active: 6, queued: 1, app: { id: "bina-claude", ok: false, code: "dialog", error: "a dialog stands over the app («Usage limit reached»)" } },
  "an app that is not ok: its own code and words ride beside its cap of running turns");
fakes.notOk = { ok: false, code: "account-refused", max_turns: 0 };
check(await eng.turns(), { app: { id: "bina-claude", ok: false, code: "account-refused", error: "" } },
  "…and with no cap to say: an app that can start no conversation is never silence, and a word it left out is empty, never «undefined»");
fakes.notOk = null;
check(await eng.turns(), { max_turns: 8, active: 6, queued: 1 }, "an app that is ok again: its cap alone, as before");
fakes.noModels = true;
check(await eng.models(), null, "an empty catalog of the app is no catalog: the harness's alone");
fakes.noModels = false;
fakes.hang = true;
const quick = createEngines({ home, deployment: "office", apiOf: (a) => `http://127.0.0.1:${port}/${a}`, turnsMs: 300, modelsMs: 300,
                              tokenReader: async (c, a) => fakes.token[a] });
let t0 = Date.now();
check([await quick.turns(), await quick.models(), Date.now() - t0 < 1500], [null, null, true], "an app that takes the request and never answers: null within the deadline");
fakes.hang = false;
const slowToken = createEngines({ home, deployment: "office", apiOf: (a) => `http://127.0.0.1:${port}/${a}`, turnsMs: 300, modelsMs: 300,
                                  tokenReader: () => new Promise(() => {}) });
t0 = Date.now();
check([await slowToken.turns(), await slowToken.models(), Date.now() - t0 < 1500], [{ max_turns: 8, active: 6, queued: 1 }, null, true],
  "a token read that hangs: health never waits on it, and the catalog gives up at its deadline");

const made = await ask("POST", "/v1/sessions", { text: "TG: ED msg 6 היי", engine: "default" });
check([made.status, made.json], [201, { id: "local_new1", preset: "claude-desktop", engine: "claude", app: "bina-claude" }],
  "a new conversation opens in the Claude app, under the app's own id");
check([last().app, JSON.parse(last().body), last().auth], ["bina-claude", { text: "TG: ED msg 6 היי" }, "Bearer tok-1"],
  "the app is handed the caller's body without the door's own fields, with ITS token read from its container");
check((await ask("POST", "/v1/sessions", { text: "x", preset: "raphael" })).json.id, "session-h2", "an explicit preset stays Azaria's");
check((await ask("POST", "/v1/sessions", { text: "x", engine: "azaria" })).json.id, "session-h2", "engine azaria stays Azaria's");

const sent = await ask("POST", "/v1/sessions/local_new1/messages", { text: "TG: ED msg 8", queue: false });
check([sent.status, sent.json, JSON.parse(last().body)], [202, { accepted: true, app: "bina-claude" }, { text: "TG: ED msg 8", queue: false }],
  "a message on the Claude conversation reaches the app with its body as it came, and the app's answer comes back");
fakes.busy = true;
const held = await ask("POST", "/v1/sessions/local_new1/messages", { text: "TG: ED msg 11", queue: false });
check([held.status, held.json.code], [409, "waiting"], "the app's refusal comes back as it said it (status and code), for the relay to act on");
fakes.busy = false;
check((await ask("GET", "/v1/sessions/local_new1?x=1")).json, { id: "local_new1", running: true }, "a read keeps its query");
const ev = await ask("GET", "/v1/sessions/local_new1/events");
check([ev.status, /event-stream/.test(ev.type), ev.text.includes("event: open")], [200, true, true], "a stream is passed through as a stream");
const cut = await ask("GET", "/v1/sessions/local_cut1/events").catch((e) => ({ status: -1, text: String(e.name) }));
check([cut.status, cut.text.includes("event: open")], [200, true], "a stream the app cuts ends for the caller too (it never hangs open)");

check((await ask("GET", "/v1/sessions")).json, { sessions: [{ id: "session-h1", title: "harness" }, { id: "local_11aa", title: "of bina-claude", engine: "claude", app: "bina-claude" }], partial: false },
  "the list carries the app's conversations beside the harness's");

// 4. a failure is said by when it happened
const reset = await ask("POST", "/v1/sessions/local_new1/messages", { text: "RESET after reading" });
check([reset.status, reset.json.code, /may or may not have been delivered/.test(reset.json.error), /nothing was sent/.test(reset.json.error)],
  [504, "cut", true, false], "the app read the message and broke off: 504 «may or may not have been delivered» (the relay never sends it twice)");
const failStart = await ask("POST", "/v1/sessions", { text: "FAILSTART" });
check([failStart.status, failStart.json.code], [504, "cut"], "a start the app broke off: an answer in words (504, the relay then looks for the session), never a 500");

// 5. a rotated token is read again once
fakes.token["bina-claude"] = "tok-2";
const r1 = reads;
const again = await ask("POST", "/v1/sessions/local_new1/messages", { text: "after rotation" });
check([again.status, reads - r1, last().auth], [202, 1, "Bearer tok-2"], "a rotated token: the app's 401 makes the door read the token again ONCE, and the message goes");
const r2 = reads;
check([(await ask("POST", "/v1/sessions/local_new1/messages", { text: "ok" })).status, reads - r2], [202, 0], "the new token is kept: no read for the next message");

// 6. a conversation stays with the app that holds it, whatever the default is now
check((await ask("POST", "/v1/sessions", { text: "in the second app", engine: "claude", app: "bina-claude-2" })).json.app, "bina-claude-2",
  "a conversation asked for in another Claude app opens there");
check((await ask("POST", "/v1/sessions/local_new2/messages", { text: "to 2" })).json.app, "bina-claude-2", "…and its messages go to that app, not the default's");
check((await ask("PUT", "/v1/engine", { engine: "azaria" })).json, { engine: "azaria", app: null }, "the office chooses Azaria again");
check((await ask("POST", "/v1/sessions", { text: "x" })).json.id, "session-h2", "…a new conversation is the harness's");
check((await ask("POST", "/v1/sessions/local_new2/messages", { text: "still 2" })).json.app, "bina-claude-2", "…and a Claude conversation still reaches its own app");
check((await ask("PUT", "/v1/engine", { engine: "claude" })).json.engine, "claude", "(back on Claude for the last checks)");

// 6b. which app holds each conversation outlives a restart of this door (DGO-4336: two Claude apps, both `local_…`)
await new Promise((r) => setTimeout(r, 700));
const reborn = createEngines({ home, deployment: "office", apiOf: (a) => `http://127.0.0.1:${port}/${a}`, tokenReader: async () => "x" });
check([reborn.appFor("local_new2"), reborn.appFor("local_new1")], ["bina-claude-2", "bina-claude"],
  "after a restart, a conversation still goes to the app that holds it, not to the default's");

const shown = async (k) => { const m = await eng.media("local_new1", k); return m && [m.type, m.bytes.toString()]; };
check([await shown("t1"), await shown("t2"), await shown("t3")], [["image/png", "bytes"], null, null],
  "what a step of a Claude conversation opened comes from its own app: a picture, a sound or a video, and nothing else (DGO-4662)");
check(await shown("t4").catch((e) => e.status), 502, "…and an app that failed is not «there is none»");
// 7. an app that cannot be reached: nothing left this door, and the list says it is partial
fake.close();
await new Promise((r) => setTimeout(r, 50));
const away = await ask("POST", "/v1/sessions/local_new1/messages", { text: "away" });
check([away.status, away.json.code, /nothing was sent/.test(away.json.error)], [502, "no-app", true],
  "an app that does not answer at all: 502 «no-app», «nothing was sent» (the relay asks again)");
check((await ask("GET", "/v1/sessions")).json.partial, true, "the list says partial when the Claude app could not be asked");
check([await eng.models(), await eng.turns()], [null, null], "an app that is away: the catalog and turns are the harness's alone, never an error");
check(eng.isClaudeId("local_new1") && eng.isClaudeId("pending-1a2b") && !eng.isClaudeId("session-1") && !eng.isClaudeId("local_/../x"),
  true, "a Claude conversation is known by its id alone (local_…, pending-…), never by a path");

door.close();
rmSync(home, { recursive: true, force: true });
console.log(failed ? `FAILED ${failed}` : "PASS");
process.exit(failed ? 1 : 0);
