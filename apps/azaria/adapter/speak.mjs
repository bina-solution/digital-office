// speak.mjs — Azaria's answer, aloud (DGO-4822; the owner, msg 9593: «שעזריה בלחיצה יעבוד חלק גם יקשיב (עם יישום שמיעה
// שרץ בדל) וגם ידבר (עם יישום קול שרץ בדל)»). The page asks for the next words of an answer here, and plays them
// (web/speaker.js); the sound is made by the DGO's own voice (apps/voice), never by an outside one.
//
//   POST /ui/speak  { text, continues }   → the voice's own events, a JSON object a line, as they are made: a sentence is
//                                           heard while the one after it is still being made
//
// Where the voice is: VOICE_URL when it is named; else beside the ears — a DGO that hears on another computer
// (SPEECH_URL=http://speech.<computer>:9004) speaks there too; else this DGO's own `voice`.
//
// It is woken by the press, with the ears (hear.mjs `warm`), and kept awake while he is spoken to: put away it took 24.6 s to
// its first sound on the Dell, awake 0.7–1.9 s (2026-12-30). Nothing here holds the written answer: a voice that is not
// there is silence.

import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

const WARM_MS = 60000;                 // a press again within this long does not ask twice
const AWAKE_MS = 12 * 3600000;         // the voice is kept awake this long after the last press (0.9 GB on its computer)…
const NUDGE_MS = 8 * 60000;            // …by a touch each this long: it is put away after ten quiet minutes
const LIMIT_MS = 3 * 60000;            // one request's sound, from the first word to the last
const MAX_CHARS = 4000;                // …and its words; the page asks for a few sentences at a time

export function voiceUrl(env = process.env) {
  if (env.VOICE_URL) return env.VOICE_URL.replace(/\/+$/, "");
  const beside = /^(https?:\/\/)speech\.([^/]+)/.exec(env.SPEECH_URL || "");
  return beside ? `${beside[1]}voice.${beside[2]}` : "http://voice:8080";
}

export function createSpeak({ url, now = Date.now, log = console.error, ask = fetch,
                              every = (f, ms) => { const t = setInterval(f, ms); t.unref(); return () => clearInterval(t); } }) {
  let warmAt = -Infinity, pressedAt = -Infinity, sleep = null;
  function warm() {
    pressedAt = now();
    if (!sleep) sleep = every(() => { if (now() - pressedAt > AWAKE_MS) { sleep(); sleep = null; } else touch(); }, NUDGE_MS);
    touch();
  }
  function touch() {
    if (now() - warmAt < WARM_MS) return;
    warmAt = now();
    ask(`${url}/warm`, { method: "POST", signal: AbortSignal.timeout(20000) })
      .then((r) => { if (!r.ok) throw new Error(`http-${r.status}`); return r.body?.cancel(); })
      .catch((e) => { warmAt = -Infinity; log(`[azaria] speak: the voice did not wake: ${e && e.message}`); });
  }

  // the answer to `res` is written here, whole. The person silenced him, or closed the sheet: the request to the voice
  // ends with theirs, and what was not said yet is not made
  async function speak(res, b) {
    const text = typeof b?.text === "string" ? b.text.trim().slice(0, MAX_CHARS) : "";
    const no = (status) => { res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store" }); res.end(JSON.stringify({ spoken: false })); };
    if (!text) return no(400);
    const gone = new AbortController(), end = () => gone.abort();
    res.once("close", end);
    let r;
    try {
      r = await ask(`${url}/say`, { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ text, format: "events", continues: b.continues === true, language: /[\u0590-\u05FF]/.test(text) ? "he" : "en" }),
        signal: AbortSignal.any([gone.signal, AbortSignal.timeout(LIMIT_MS)]) });
    } catch (e) {
      if (gone.signal.aborted) return;
      log(`[azaria] speak: the voice did not answer: ${e && e.message}`);
      return no(502);
    }
    if (!r.ok || !r.body) {
      await r.body?.cancel().catch(() => {});
      log(`[azaria] speak: the voice said ${r.status}`);
      return no([422, 429].includes(r.status) ? r.status : 502);      // nothing to say in these words, or busy: the page goes on
    }
    res.writeHead(200, { "content-type": "application/x-ndjson", "cache-control": "no-store", "x-accel-buffering": "no" });
    try { await pipeline(Readable.fromWeb(r.body), res); }
    catch (e) { if (!gone.signal.aborted) log(`[azaria] speak: cut in the middle: ${e && e.message}`); }
  }
  return { warm, speak };
}
