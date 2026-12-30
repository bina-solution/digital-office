// first.mjs — the part `claude-code-first`: the first words of a reply (opening.mjs), in a container of their own (DGO-2907).
//
//   GET  /healthz            → {ok}, no token
//   GET  /v1/opening         → as the app's own door answers it; the read keeps one process standing
//   POST /v1/opening         → the app's own stream (server.mjs), under the app's own token
//
// WHY A CONTAINER. Inside `claude-code` the standing process shares ONE processor weight with every session and every
// command they run. On the HP, 2026-12-29, load 100 on 6 cores, the app got 0.66 of a core for 14 sessions, and the same
// four questions, asked of both at the same second: the app's door wrote no word in 6 s, four times of four; this process
// at a weight of its own wrote its first word in 1.54–1.65 s, four of four. A `nice` cannot do that: it orders the
// processes inside a container, never the container among the others.
//
// The account is the app's own: the same CLI on the same config dir. Nothing here reads, keeps or forwards the credential.
import { execFile } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { cliEnv, Fail } from "./claude.mjs";
import { createOpening } from "./opening.mjs";

const CHECK_MS = 60000, BODY = 8 << 20;

export function createFirst({ opening, token, log = () => {} }) {
  const allowed = (req) => {
    const got = Buffer.from(String(req.headers.authorization || "").replace(/^Bearer\s+/i, "")), want = Buffer.from(token());
    return want.length > 0 && got.length === want.length && crypto.timingSafeEqual(got, want);
  };
  async function body(req) {
    const chunks = []; let n = 0;
    for await (const c of req) { n += c.length; if (n > BODY) throw new Fail(413, "too-large", "body too large"); chunks.push(c); }
    try { const j = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}"); return j && typeof j === "object" ? j : {}; }
    catch { throw new Fail(400, "bad-json", "body is not JSON"); }
  }
  async function stream(req, res) {
    const b = await body(req), gone = new AbortController();
    res.on("close", () => gone.abort());
    const send = (type, data) => {
      if (!res.headersSent) res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", "x-accel-buffering": "no" });
      res.write(`event: ${type}\ndata: ${JSON.stringify(data)}\n\n`);
    };
    try { await opening.ask(b, (text) => send("delta", { text }), gone.signal); }
    catch (e) {
      if (gone.signal.aborted) return;
      if (!res.headersSent) throw e;                       // no word yet: a refusal with its own status
      send("error", { message: e.message });
      return res.end();
    }
    send("end", {});
    res.end();
  }
  return async (req, res) => {
    const say = (status, doc) => { res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }); res.end(JSON.stringify(doc)); };
    try {
      const p = new URL(req.url, "http://first").pathname;
      if (p === "/healthz") return say(200, { ok: true });
      if (!allowed(req)) throw new Fail(401, "auth", "missing or wrong Bearer token");
      if (p !== "/v1/opening") throw new Fail(404, "no-route", `no route ${req.method} ${p}`);
      if (req.method === "GET") return say(200, opening.list());
      if (req.method !== "POST") throw new Fail(405, "method", "GET or POST");
      await stream(req, res);
    } catch (e) {
      if (!(e instanceof Fail)) log(`${req.method} ${req.url}: ${e.stack || e.message}`);
      if (res.headersSent) return res.end();
      say(e instanceof Fail ? e.status : 500, { error: e.message, code: e.code || "internal" });
    }
  };
}

function main() {
  const env = process.env, STATE = env.CLAUDE_CODE_STATE || "/data/state", HOME = env.HOME || "/data/home";
  const BIN = env.CLAUDE_BIN || "claude", LAST = path.join(STATE, "first-model");
  const log = (s) => console.error(`[claude-code-first] ${s}`);
  const read = (f) => { try { return fs.readFileSync(f, "utf8").trim(); } catch { return ""; } };
  const child = cliEnv(env, { HOME, CLAUDE_CONFIG_DIR: env.CLAUDE_CONFIG_DIR || path.join(HOME, ".claude"), DISABLE_AUTOUPDATER: "1" });

  // is the app signed in, and to whom: the CLI's own answer. One it did not give leaves the last one standing; before the
  // first one nothing is known, and the caller is told 503 (it then asks the app's own door), never «signed out»
  let who = null, known = false;
  const check = () => execFile(BIN, ["auth", "status", "--json"], { env: child, timeout: 20000 }, (_e, out) => {
    try { const j = JSON.parse(out); who = j.loggedIn ? String(j.email || "signed in") : null; known = true; } catch { /* no answer */ }
    opening.ready();
    setTimeout(check, known ? CHECK_MS : 2000);
  });
  const opening = createOpening({ bin: BIN, env: child, log, signedIn: () => !!who, who: () => who || "", model: () => read(LAST) });

  // the model asked last is kept, so a restart has its process standing before the next message
  const sure = () => { if (!known) throw new Fail(503, "starting", "the sign-in is not read yet"); };
  const asked = { list() { sure(); return opening.list(); }, ask(b, say, signal) {
    sure();
    const done = opening.ask(b, say, signal);              // a refusal throws here, and its model is not kept
    if (b.model !== read(LAST)) try { fs.writeFileSync(LAST, b.model + "\n"); } catch (e) { log(`the model was not kept: ${e.message}`); }
    return done;
  } };
  // the token is the app's own, written at its start: read at each call, so a new one needs no restart here
  const server = http.createServer(createFirst({ opening: asked, token: () => read(env.AGENT_TOKEN_FILE || path.join(STATE, "api-token")), log }));
  server.listen(Number(env.CLAUDE_CODE_AGENT_PORT_IN || 3091), "0.0.0.0", () => log("the first words on :3091"));
  check();
  for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => { opening.stop(); process.exit(0); });
}
if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) main();
