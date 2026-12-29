// kept.mjs — what a Claude conversation last said, kept by Azaria (DGO-4140).
//
// The owner, msg 7810: «אני מקווה שעזריה שומר אצלו הכל ולא בונה על זה שהקלוד יהיה תמיד מחובר בשביל לגשת לסשנים.. והכל
// נטען בשברירי שנייה». This door asked the official app for its list and for a conversation's events on every read, and
// the screen waited for the app: up to 4 s for the list, 15 s for a conversation (43 s to open one on his phone, measured
// 2026-12-24 at load 45), and nothing at all while it was away. Now every answer of the app is also written here
// ($DSH_HOME/claude/), and the FIRST read of a screen waits for the app only WAIT_MS: past that — or when the app does not
// answer — what Azaria kept is the answer, marked `kept`, and the screen asks for the app's own word right behind it
// (`fresh`). Every later read of the screen is `fresh`: what he has just done never goes back to what it was.
//
//   list(app, ask, fresh) → {rows, ok, error?, kept?}   the app's rows: its own when they come in time, else the kept ones
//                         (a DGO's door with no home to write in keeps the list in memory, as it did)
//   read(id, ask, fresh)  → the conversation as `ask` answers it; or the kept one with `kept: true`
//
//   warm(rows, ask)       the newest conversations of the list, read ahead of their first open: one at a time, only when it
//                         changed since it was kept, never beside a read somebody waits for, and none while its app is away
//
// A refusal that is the app's word about the conversation (404: it does not have it) is never covered by a copy, and the
// copy goes with it.
import { mkdirSync, readFileSync, readdirSync, renameSync, statSync, unlinkSync, utimesSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";

const WAIT_MS = 350, MOST = 400, EVENTS = 500, WRITE_MS = 20000, TAIL = 400, WARM = 20, WARM_PAUSE_MS = 3000, WARM_REST_MS = 60000;
const NAME = /^[A-Za-z0-9_.-]{1,96}$/;

export function createKept({ dir, wait = WAIT_MS, log = () => {} }) {
  const lists = new Map(), saidOf = new Map(), asking = new Map(), wrote = new Map(), last = new Map(), askedAt = new Map();
  let ready = false;

  // a conversation at work is read every few seconds: its file is written at most once in WRITE_MS, with the last answer
  function put(name, doc, asked = Date.now()) {
    if (!dir || !NAME.test(name)) return;
    const again = last.has(name); last.set(name, doc); askedAt.set(name, asked);
    if (again) return;
    setTimeout(() => { const d = last.get(name); last.delete(name); if (d) write(name, d, askedAt.get(name)); }, wrote.has(name) ? WRITE_MS : 0).unref();
  }
  function write(name, doc, asked) {
    const text = JSON.stringify(doc), is = createHash("sha1").update(text).digest("base64");
    if (wrote.get(name) === is) return;                              // the same answer again
    try {
      if (!ready) { mkdirSync(dir, { recursive: true, mode: 0o700 }); ready = true; }
      const f = path.join(dir, `${name}.json`);
      writeFileSync(`${f}.new`, text, { mode: 0o600 });
      utimesSync(`${f}.new`, asked / 1000, asked / 1000);            // it is as new as its question, not as its writing: `warm` reads this
      renameSync(`${f}.new`, f);
      wrote.set(name, is);
      if (wrote.size % 50 === 0) prune();
    } catch (e) { log(`kept: ${name} not written (${e.message})`); }
  }
  const get = (name) => { if (last.get(name)) return last.get(name); try { return dir && NAME.test(name) ? JSON.parse(readFileSync(path.join(dir, `${name}.json`), "utf8")) : null; } catch { return null; } };
  function drop(name) { last.delete(name); wrote.delete(name); try { if (dir && NAME.test(name)) unlinkSync(path.join(dir, `${name}.json`)); } catch { /* none kept */ } }
  function prune() {
    const all = readdirSync(dir).filter((f) => f.startsWith("local_")).map((f) => [f, statSync(path.join(dir, f)).mtimeMs]).sort((a, b) => b[1] - a[1]);
    for (const [f] of all.slice(MOST)) unlinkSync(path.join(dir, f));
  }
  // one question to the app at a time per name: a slow app is not asked again while it still answers
  function ask(name, how) {
    if (!asking.has(name)) asking.set(name, Promise.resolve().then(how).finally(() => asking.delete(name)));
    return asking.get(name);
  }
  const LATE = Symbol("late");
  const inTime = (p) => { let t; return Promise.race([p, new Promise((r) => { t = setTimeout(() => r(LATE), wait); })]).finally(() => clearTimeout(t)); };

  async function list(app, how, fresh = false) {
    const name = `list-${app}`;
    // from before this process: who was working then says nothing about now
    if (!lists.has(app)) { const k = get(name); lists.set(app, k && Array.isArray(k.rows) ? k.rows.map((r) => ({ ...r, running: false, waiting: null, waiting_since: null, question: null, ...(r.questions ? { questions: [], queue: 0, queue_items: [] } : {}) })) : null); }
    const p = ask(name, how).then((rows) => { lists.set(app, rows); saidOf.set(app, { ok: true }); put(name, { rows }); return rows; },
                                  (e) => { saidOf.set(app, { ok: false, error: (e && e.message) || "unavailable" }); return null; });
    const late = fresh || !lists.get(app) ? (await p, false) : (await inTime(p)) === LATE;
    return { rows: lists.get(app) || [], ...(saidOf.get(app) || { ok: true }), ...(late ? { kept: true } : {}) };
  }

  // `limit`: how many events are asked for — two sizes are two questions, and a tail never takes the place of what is kept
  async function read(id, how, { fresh = false, limit = 0 } = {}) {
    const at = Date.now();
    const p = ask(`${id} ${limit}`, how).then((r) => { if (limit >= TAIL && r && Array.isArray(r.events) && r.events.length) put(id, { ...r, events: r.events.slice(-EVENTS) }, at); return r; },
                                              (e) => { if (e && e.status === 404) drop(id); throw e; });
    if (fresh) return p;
    let r = LATE;
    try { r = await inTime(p); } catch (e) { if (e && e.status === 404) throw e; r = e; }
    if (r !== LATE && !(r instanceof Error)) return r;
    const k = get(id);
    if (!k) return p;                                                // nothing kept: the app's answer, or its refusal, as before
    p.catch(() => {});
    return { ...k, kept: true };
  }
  // «שומר אצלו הכל»: a conversation never opened here was the app's alone, so its first open waited for the app — 15 s of
  // the 61 s measured on 2026-12-24. The list knows when each changed; a turn at work is left to whoever is reading it, once
  // something of it is kept (one at work and never opened here was the one that waited: 5 s and more, measured 12-24).
  // The app's door reads a conversation's whole transcript on its first read (one here is 239 MB) and answers nobody
  // meanwhile: so a read ahead waits for every read somebody asked for, and rests five times as long as it took.
  const warmed = new Map(), restUntil = new Map(), sleep = (ms) => new Promise((done) => setTimeout(done, ms));
  let warming = false;
  async function warm(rows, how, { most = WARM, pause = WARM_PAUSE_MS, rest = WARM_REST_MS } = {}) {
    if (!dir || warming) return;
    warming = true;
    try {
      for (const r of rows.slice(0, most)) {
        if (!NAME.test(r.id) || warmed.get(r.id) === r.updated_at || Date.now() < (restUntil.get(r.app) || 0)) continue;
        let at = 0; try { at = statSync(path.join(dir, `${r.id}.json`)).mtimeMs; } catch { /* not kept yet */ }
        if (r.running && at) continue;
        if (at < Date.parse(r.updated_at || "") || !at) {
          while (asking.size) await sleep(Math.min(pause, 500));
          const t = Date.now();
          try { await read(r.id, () => how(r), { fresh: true, limit: TAIL }); }
          catch (e) { if (!(e && e.status === 404)) { restUntil.set(r.app, Date.now() + rest); continue; } }
          await sleep(Math.max(pause, 5 * (Date.now() - t)));
        }
        warmed.set(r.id, r.updated_at);
      }
    } finally { warming = false; }
  }
  return { list, read, warm };
}
