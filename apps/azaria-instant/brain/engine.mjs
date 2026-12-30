// engine.mjs — the model on the graphics card that helps «עזריה ברגע» when the reader is not sure (DGO-4571).
//
// One model at a time, chosen by the person from models.json: it is fetched once, its bytes are checked against the
// fingerprint written there, the engine (llama.cpp's server as a router, engine/engine.sh) loads it, and one word is asked of it so
// the first real sentence finds it warm, and it is timed: one that is slower here than anybody waits is not used. Nothing ever waits for it: until it is warm the sentence goes on to Azaria.
// One piece of this work runs at a time: another choice stops it and starts after it. An engine that does not answer (the
// machine has just started, the engine itself has) and a download that was cut are tried again, by themselves.
//
// THE QUARTER: a model whose file is more than a quarter of this machine's memory is shown and not run; the CPU's quarter
// and the memory's are the containers' own limits (docker-compose.yml), and the threads are engine/engine.sh's.
import { createHash } from "node:crypto";
import { createReadStream, createWriteStream, existsSync, mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { totalmem } from "node:os";
import { join } from "node:path";
import { Readable, Transform } from "node:stream";
import { pipeline } from "node:stream/promises";

const he = (h, e) => ({ he: h, en: e });
// a sentence among as many acts as one is ever asked with: what the model is measured by before anybody waits for it
const TRY = ["stop the music", "play a song", "the next song", "send a message", "call a person", "set a reminder", "open an app", "drive to a place"].map((title, i) => ({ id: `try.${i}`, title, he: "פעולה" }));
// the file, and a tenth more for what it works in
// and never more than the engine's container may hold (`room`)
export const fits = (m, memory = totalmem(), room = Infinity) => m.bytes * 1.1 <= Math.min(memory / 4, room);

export function createEngine({ url, models, dir, prompt, grammar, actOf, timeoutMs = 2500, now = () => performance.now(), memory = totalmem(), room = Infinity, fetch: get = fetch, log = () => {}, again = (n) => Math.min(60000, 3000 * 2 ** n) }) {
  const chosenAt = join(dir, "chosen.json"), files = join(dir, "models"), fileOf = (m) => join(files, `${m.id}.gguf`); mkdirSync(files, { recursive: true });
  let chosen = "", warm = false, doing = null, wrong = null, slow = 0, took = 0, run = 0, seen = 0, stop = null, last = Promise.resolve();
  try { chosen = JSON.parse(readFileSync(chosenAt, "utf8")).model || ""; } catch { /* nobody chose */ }
  const of = (id) => models.find((m) => m.id === id);
  const why = (m) => (!m.runs ? m.why : !fits(m, memory, room) ? he("צריך יותר מרבע מהזיכרון של המחשב הזה", "It needs more than a quarter of this machine's memory") : null);

  async function call(path, body, ms = 5000, stop = null) { const r = await get(url + path, { signal: stop ? AbortSignal.any([AbortSignal.timeout(ms), stop]) : AbortSignal.timeout(ms), ...(body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}) }); const o = await r.json().catch(() => ({})); if (!r.ok) throw new Error(`engine ${r.status} ${(o.error && o.error.message) || ""}`.trim()); return o; }
  const statusOf = async (id) => ((await call("/models")).data.find((d) => d.id === id) || { status: {} }).status;

  const final = (m) => Object.assign(new Error(m), { final: true });      // what trying again will not change

  async function fetchFile(m, signal) {
    if (existsSync(fileOf(m)) && statSync(fileOf(m)).size === m.bytes) return;
    const part = fileOf(m) + ".part", had = existsSync(part) ? statSync(part).size : 0; doing = { what: "fetch", got: had, of: m.bytes };
    if (had < m.bytes) {
      const r = await get(m.url, { signal, headers: had ? { range: `bytes=${had}-` } : {} }); if (!r.ok) throw (r.status >= 500 || r.status === 429 ? new Error : final)(`the model's file: ${r.status}`);
      if (r.status !== 206) doing.got = 0;
      const count = new Transform({ transform(c, _e, next) { if (doing && doing.of) doing.got += c.length; next(null, c); } });
      await pipeline(Readable.fromWeb(r.body), count, createWriteStream(part, { flags: r.status === 206 ? "a" : "w" }), { signal });
    }
    doing = { what: "check" }; const h = createHash("sha256"); await pipeline(createReadStream(part), h, { signal });
    if (h.digest("hex") !== m.sha256) { rmSync(part, { force: true }); throw final("the file is not the one that was measured"); }
    renameSync(part, fileOf(m));
  }

  /** The chosen model is made ready; asked again it goes on where it stopped. */
  function ready(tries = 0) {
    const mine = ++run, before = last; if (stop) stop.abort(); const { signal } = stop = new AbortController(); warm = false; if (!tries) wrong = null; slow = 0; took = 0; doing = of(chosen) && !why(of(chosen)) ? { what: "wait" } : null;
    last = before.then(() => (mine === run ? make(mine, signal, tries) : null)); return last;
  }
  async function make(mine, signal, tries) {
    const m = of(chosen); if (!url) { doing = null; return; }
    try {
      if (!m || why(m)) { for (const d of (await call("/models")).data) if (d.status.value === "loaded") await call("/models/unload", { model: d.id }); return; }
      await fetchFile(m, signal); if (mine !== run) return;
      doing = { what: "load" }; await call("/models?reload=1"); const s = await statusOf(m.id); if (s.value !== "loaded" && s.value !== "loading") await call("/models/load", { model: m.id }, 20000);
      for (let v; (v = await statusOf(m.id)).value !== "loaded";) { if (mine !== run) return; if (v.failed || v.value === "unloaded") throw final("the engine could not load it"); await new Promise((ok) => setTimeout(ok, 1500)); }
      if (mine !== run) return;
      doing = { what: "warm" }; await letter("stop the music", TRY, 900000, signal); let ms = Infinity;
      // the best of three: a machine that is busy for a moment does not cost a good model its place
      for (const said of ["אפשר כבר לעבור לשיר אחר", "תגיד לדני שאני בדרך", "איך מגיעים לנתבג"]) { if (mine !== run) return; const t = now(); await letter(said, TRY, 900000, signal); ms = Math.min(ms, Math.round(now() - t)); if (ms <= timeoutMs / 2) break; }
      if (mine !== run) return;
      // slower than anybody waits: it would only hold his sentence back on its way to Azaria, so the card is given back
      if (ms > timeoutMs) { slow = ms; doing = null; log(`engine: ${m.id} takes ${ms} ms a sentence here: not used`); await call("/models/unload", { model: m.id }).catch(() => {}); return; }
      took = ms; warm = true; doing = wrong = null; seen = Date.now(); log(`engine: ${m.id} is warm, ${ms} ms a sentence`);
    } catch (e) {
      if (mine !== run) return; const said = String(e.message || e).slice(0, 200); if (!tries || e.final) log(`engine: ${m ? m.id : "no model"}: ${said}`);
      if (e.final || !m || why(m)) { doing = null; wrong = m && !why(m) ? said : null; } else { doing = { what: "wait" }; if (tries > 1) wrong = said; setTimeout(() => { if (mine === run) ready(tries + 1); }, again(tries)).unref?.(); }
    }
  }
  async function letter(said, cards, ms, stop) { const o = await call("/v1/chat/completions", { model: chosen, messages: [{ role: "user", content: prompt(said, cards) }], grammar: grammar(cards), max_tokens: 2, temperature: 0, cache_prompt: true, chat_template_kwargs: { enable_thinking: false } }, ms, stop); return o.choices[0].message.content; }

  return {
    ready, chosen: () => chosen,
    warm() { if (warm && Date.now() - seen > 10000) { seen = Date.now(); statusOf(chosen).then((s) => { if (s.value !== "loaded") throw new Error(s.value); }).catch(() => { if (warm) ready(); }); } return warm; },
    // an engine that is gone is found out by the first sentence that fails, and no other waits for it
    async ask(said, cards) { try { return actOf(await letter(said, cards, timeoutMs), cards); } catch (e) { if (warm && e.name !== "TimeoutError") ready(); throw e; } },
    choose(id) { if (id && (!of(id) || why(of(id)))) return false; if (id === chosen && (warm || doing)) return true; chosen = id; writeFileSync(chosenAt + ".new", JSON.stringify({ model: id })); renameSync(chosenAt + ".new", chosenAt); ready(); return true; },
    state: () => ({ set: !!url, model: chosen, warm, doing, wrong, slow, took, models: models.map((m) => ({ id: m.id, name: m.name, maker: m.maker, bytes: m.bytes, note: m.note, chosen: m.id === chosen, here: existsSync(fileOf(m)), why: why(m) })) }),
  };
}
