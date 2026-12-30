// server.mjs — «עזריה ברגע», lit and ready (DGO-4571). It understands; it never acts: a sentence comes in, what to do goes
// back, and whoever asked does it (the phone with its own hands, Azaria's screen). So nothing here can reach a person.
//
//   POST /api/ask       {text}      a line of JSON for each thing as it is known: {move} · {say} · {plan} · {pass} (brain/instant.mjs)
//   GET  /api/know      ?q=&n=      the passages of the operatives, Obsidian and the context nearest a question (brain/know.mjs)
//   GET  /api/knowledge             every note, for «חיפוש» (search.json); its token is asked for
//   GET  /api/state                 is it lit, which model, what it holds and how fast it answered
//   POST /api/model     {id}        which model helps when the reader is not sure ("" = none)
//   GET  /healthz
//
// Everything is read into memory once, before the first sentence, and again when one of the files changes.
import http from "node:http";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { timingSafeEqual } from "node:crypto";
import { open } from "./brain/read.mjs";
import { cardsOf, indexOf } from "./brain/find.mjs";
import { createInstant } from "./brain/instant.mjs";
import { createEngine } from "./brain/engine.mjs";
import { actOfLetter, grammarOf, promptOf } from "./brain/prompt.mjs";
import { knowledge, notesOf } from "./brain/know.mjs";

const HERE = new URL(".", import.meta.url).pathname, E = process.env;
const PORT = +(E.AZARIA_INSTANT_PORT || 8994), OFFICE = E.AZARIA_INSTANT_OFFICE || "/office", VAULT = E.AZARIA_INSTANT_VAULT || "/vault", DATA = E.AZARIA_INSTANT_DATA || "/data";
const LOOK_MS = +(E.AZARIA_INSTANT_LOOK_MS || 60e3);
const ENGINE = (E.AZARIA_INSTANT_ENGINE || "").replace(/\/+$/, ""), TOKEN = E.AZARIA_INSTANT_TOKEN || "";
const say = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const json = (f, or) => { try { return JSON.parse(readFileSync(f, "utf8")); } catch { return or; } };

/* ── what is held: the reader, the cards, the knowledge ── */
const reader = open(json(join(HERE, "reader.json"))), models = json(join(HERE, "models.json"), { models: [] }).models;
let words, know, instant, stamp = "";
const engine = createEngine({ url: ENGINE, models, dir: DATA, room: (+E.AZARIA_INSTANT_ENGINE_MB || Infinity) * 2 ** 20, prompt: promptOf, grammar: grammarOf, actOf: actOfLetter, log: say });
if (ENGINE) engine.ready();
// what would make it read again: an operative written or changed, or a vault compiled anew
const stampOf = () => [...["apps", "platform-base"].flatMap((b) => { try { return readdirSync(join(OFFICE, b)).map((a) => join(OFFICE, b, a, "operatives")); } catch { return []; } }).flatMap((d) => { try { return readdirSync(d).map((f) => join(d, f)); } catch { return []; } }), VAULT, join(VAULT, "00 - START HERE.md")].map((f) => { try { return statSync(f).mtimeMs; } catch { return 0; } }).join();
const LINES = ["תשמיע לי את השיר החדש של עומר אדם", "תזכיר לי מחר בשמונה לקנות חלב", "תגיד לאמא שאני מאחר"];
/** Reads all of it anew. What was held goes on answering until the new is whole, so nobody ever waits for a reading. */
async function hold() {
  const t = performance.now(); stamp = stampOf(); const w = indexOf(cardsOf(OFFICE)), k = await knowledge(notesOf(OFFICE, VAULT));
  words = w; know = k; instant = createInstant({ reader, words, model: engine, log: say });
  say(`holds ${w.cards.length} acts, ${k.notes} notes in ${k.passages} passages, in ${Math.round(performance.now() - t)} ms`);
}
await hold();
// the first real sentence finds the code already hot: it is run here until the machine has made it fast
for (let i = 0; i < 40; i++) for (const s of LINES) { instant.plan(...((r) => [r.act, r.in, s])(reader.read(s))); if (i < 8) { words.find(s); know.find(s); } }
// a vault that is being compiled right now is read at the next look
let reading = false;
setInterval(async () => { if (reading || stampOf() === stamp) return; reading = true; try { await hold(); } catch (e) { stamp = ""; say("read again later:", e.message); } finally { reading = false; } }, LOOK_MS).unref();

/* ── how fast it was: the last 200 sentences, no words kept ── */
const took = []; let asked = 0; const by = {};
const mid = (a, q) => (a.length ? [...a].sort((x, y) => x - y)[Math.min(a.length - 1, Math.floor(a.length * q))] : null);

const same = (a, b) => { const x = Buffer.from(a), y = Buffer.from(b); return x.length === y.length && timingSafeEqual(x, y); };
const known = (req) => !!TOKEN && same(String(req.headers.authorization || ""), `Bearer ${TOKEN}`);
const body = (req, most = 8192) => new Promise((ok, no) => { let n = 0; const c = []; req.on("data", (d) => { n += d.length; if (n > most) { no(Object.assign(new Error("too long"), { status: 413 })); req.destroy(); } else c.push(d); }); req.on("end", () => { try { ok(JSON.parse(Buffer.concat(c).toString("utf8") || "{}")); } catch { no(Object.assign(new Error("not JSON"), { status: 400 })); } }); req.on("error", no); });
const send = (res, status, o) => { const b = JSON.stringify(o); res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }); res.end(b); };

async function ask(req, res) {
  const { text } = await body(req); res.writeHead(200, { "content-type": "application/x-ndjson; charset=utf-8", "cache-control": "no-store", "x-accel-buffering": "no" }); res.socket?.setNoDelay(true);
  let first = null; const last = await instant.ask(text, (e) => { first ??= e.ms; if (!res.destroyed) res.write(JSON.stringify(e) + "\n"); });
  res.end(); asked++; const k = last.plan ? last.plan.by : "azaria"; by[k] = (by[k] || 0) + 1; took.push(first ?? last.ms); if (took.length > 200) took.shift();
}

const state = () => ({ lit: true, engine: engine.state(), holds: { acts: words.cards.length, notes: know.notes, passages: know.passages }, asked, by, first_ms: { middle: mid(took, 0.5), nine_of_ten: mid(took, 0.9) }, memory_mb: Math.round(process.memoryUsage().rss / 1e6) });

const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, "http://x"), at = `${req.method} ${u.pathname}`;
  try {
    if (at === "GET /healthz") return send(res, 200, { ok: true });
    // every door but the health is a known caller's: Azaria's server, «חיפוש», the CLI inside the container
    if (!known(req)) return send(res, TOKEN ? 401 : 503, { error: TOKEN ? "who asks?" : "AZARIA_INSTANT_TOKEN is not set" });
    if (at === "POST /api/ask") return await ask(req, res);
    if (at === "GET /api/know") { const t = performance.now(), q = (u.searchParams.get("q") || "").slice(0, 300), passages = know.find(q, Math.min(20, Math.max(1, +u.searchParams.get("n") || 5))); return send(res, 200, { q, passages, ms: +(performance.now() - t).toFixed(1) }); }
    if (at === "GET /api/knowledge") return send(res, 200, { notes: know.rows() });
    if (at === "GET /api/state") return send(res, 200, state());
    if (at === "POST /api/model") {
      const { id = "" } = await body(req); if (!engine.choose(String(id))) return send(res, 409, { error: "no such model, or it does not run here" }); return send(res, 200, state());
    }
    send(res, 404, { error: "no such door" });
  } catch (e) { say(at, e.status || 500, e.message); if (!res.headersSent) send(res, e.status || 500, { error: e.status ? e.message : "it failed" }); else res.end(); }
});
server.keepAliveTimeout = 65e3; server.listen(PORT, "0.0.0.0", () => say(`«עזריה ברגע» listens on ${PORT}`));
for (const s of ["SIGTERM", "SIGINT"]) process.on(s, () => { server.close(); setTimeout(() => process.exit(0), 300).unref(); });
