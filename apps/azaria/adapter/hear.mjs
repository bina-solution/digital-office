// hear.mjs — a recording said to Azaria becomes words in his conversation (DGO-3816; the owner, msg 8183: «וידאו
// והקלטה אמור להופיע בתוך הבועה מבלי לעבור מסך»).
//
// The bubble on the phone's home records and hands the sound over ONCE. From there it is this door's work, not the
// phone's: a phone locks, a tab closes, and the message must reach the conversation all the same. So a take is
// answered at once and its hearing goes on here:
//
//   POST /ui/hear/warm                    the microphone was pressed: the speech model starts loading now, while he
//                                         speaks (measured on the Dell under load, 2026-12-25: a cold model took 189 s,
//                                         and it is put away after five quiet minutes)
//   POST /ui/sessions/<id>/voice?rid=…    the sound itself (the body), and beside it what goes with the words: the
//                                         receipts of a video and its pictures, his time zone, the Claude app
//   GET  /ui/sessions/<id>/voice?rid=…    how it stands: hearing · sent (with the words) · failed (with why)
//   POST /ui/hear/act                     the sound so far, or typed words: is it one plain thing for the phone to do
//                                         (acts.mjs, DGO-4438)? Answered in the call; it goes into no conversation
//
// He waits for these words, so they are asked of the service's fast model (`model=fast`, DGO-4034: ivrit.ai's streaming
// zipformer, 72 MB; on voice notes its word error rate is 8.8% beside the big model's 7.1%). On the Dell at load 25 the
// big one took 100 s of processor for 14 s of speech, at any number of threads. A service that has no fast one
// answers with its own (apps/hear/asr/app.py _model).
//
// The words are the DGO's own speech service's (SPEECH_URL: this DGO's `hear`, or the machine that carries it) and
// never an outside one's. A recording that could not be heard is not lost and not guessed: the sound itself goes into
// the conversation as a file, with a line that says it was not heard.
//
// `rid` names the take: the same one sent twice — an answer lost on the way — is one message. It is the take's whole name
// here: a Claude conversation changes its own id once the app has started it, and a take on its way in goes on with it.

import { readFileSync, writeFileSync } from "node:fs";
import { actOf } from "./acts.mjs";
import { createInstantAsk } from "./instant.mjs";

const KEEP_MS = 30 * 60000;            // a finished take is answered for this long, then forgotten
const BUSY_MS = 5 * 60000;             // the message before it is still being handed over (409): asked again this long
const AWAKE_MS = 3 * 24 * 3600000;     // the speech model is kept awake this long after he last spoke (the first song of a
                                       // morning, or after Shabbat, is as quick as the next)…
const NUDGE_MS = 4 * 60000;            // …by a touch each this long: the service puts it away after five quiet minutes, and
                                       // waking it took 9.5-11 s (the Dell, 2026-12-27) — a song asked for by then is slow
const ACT_MS = 4000;                   // the bar on the phone waits this long for an act, then sends the words as ever
const EXT = { "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav", "audio/webm": "webm" };

// half a second of a quiet tone: enough for the service to load its model, and nobody's voice
function tone() {
  const rate = 16000, n = rate / 2, b = Buffer.alloc(44 + n * 2);
  b.write("RIFF", 0); b.writeUInt32LE(36 + n * 2, 4); b.write("WAVEfmt ", 8); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24); b.writeUInt32LE(rate * 2, 28);
  b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i += 1) b.writeInt16LE(Math.round(900 * Math.sin(i / 12)), 44 + i * 2);
  return b;
}

/**
 * @param url     the speech service (`http://hear:8987`)
 * @param send    (id, {text, receipts, tz, rid, app}) → the message goes into the conversation
 * @param upload  (id, name, type, bytes, app) → its receipt
 * @param spoke   the file that keeps when he last spoke, so that an update or a restart does not let the model sleep
 * @param words   {mark(video), unheard(video), failed} — the lines this writes, in the DGO's language. An error is said in
 *                its own words only where it carries some that are meant for a person (`said`)
 */
export function createHear({ url, send, upload, words, spoke = "", language = "he", limitMs = 6 * 60000, now = Date.now, log = console.error,
                             nap = (ms) => new Promise((r) => setTimeout(r, ms)),
                             every = (f, ms) => { const t = setInterval(f, ms); t.unref(); return () => clearInterval(t); },
                             instant = createInstantAsk() }) {
  const takes = new Map();             // rid → { state, message, error, at }
  let warmAt = 0, spokeAt = 0, sleep = null;

  async function transcribe(bytes, type, ms = limitMs, query = "") {
    const mime = String(type || "").split(";")[0] || "audio/webm", form = new FormData();
    form.set("file", new Blob([bytes], { type: mime }), `take.${EXT[mime] || "webm"}`);
    form.set("language", language);
    form.set("model", "fast");
    const r = await fetch(`${url}/v1/audio/transcriptions${query}`, { method: "POST", body: form, signal: AbortSignal.timeout(ms) });
    const body = await r.text();
    if (!r.ok) throw new Error(`speech/http-${r.status}: ${body.slice(0, 160)}`);
    let text = "";
    try { text = JSON.parse(body).text; } catch { text = body; }
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  // once a minute at most: a person who presses the mic again does not queue a second load behind the first. `vad`: the
  // model is loaded and, no speech in it, nothing is written. Without it the big model wrote half a second of tone for
  // 70 s with his own recording waiting behind it (the Dell, 2026-12-26); with it, 1.4 s
  function warm() {
    spokeAt = now();
    if (spoke) try { writeFileSync(spoke, JSON.stringify({ at: spokeAt })); } catch (e) { log(`[azaria] hear: when he last spoke was not kept: ${e && e.message}`); }
    return stayAwake();
  }
  function stayAwake() {
    if (!sleep) sleep = every(() => {
      if (now() - spokeAt > AWAKE_MS) { sleep(); sleep = null; } else touch();
    }, NUDGE_MS);
    return touch();
  }
  function touch() {
    if (now() - warmAt < 60000) return { accepted: true, already: true };
    warmAt = now();
    transcribe(tone(), "audio/wav", limitMs, "?vad=true").catch((e) => { warmAt = 0; log(`[azaria] hear: the speech service did not warm up: ${e && e.message}`); });
    return { accepted: true };
  }

  // → { text, act }: the act these words ask for, or null. Asked in a breath of his speech, and never in the way of it:
  // not heard in time, or not heard at all, is null, and the recording goes its ordinary way
  // `words`: only the words are wanted, and nobody here is asked what they mean
  async function act(bytes, type, words = false) {
    let text = "";
    try { text = await transcribe(bytes, type, ACT_MS); } catch (e) { log(`[azaria] hear: an act was not heard: ${e && e.message}`); }
    return { text, act: words ? null : await meant(text) };
  }
  // the rules know the plain ways to say it; what they do not know, «עזריה ברגע» may (DGO-4571)
  async function meant(text) { return actOf(text) || await instant(text); }

  const say = (t) => ({ state: t.state, ...(t.message ? { message: t.message } : {}), ...(t.error ? { error: t.error } : {}) });
  function sweep() { for (const [k, t] of takes) if (t.done && now() - t.done > KEEP_MS) takes.delete(k); }

  // → { accepted, state } at once; the hearing and the sending go on behind it (`run`, for whoever wants to wait)
  function take(id, bytes, { rid, type = "", receipts = [], tz = null, app = null, video = false, from = null, from_app = null } = {}) {
    sweep();
    const was = takes.get(rid);
    if (was && was.state !== "failed") return { accepted: true, again: true, ...say(was) };
    const t = { state: "hearing", at: now() };
    takes.set(rid, t);
    t.run = (async () => {
      let heard = "";
      try { heard = await transcribe(bytes, type); } catch (e) { log(`[azaria] hear: ${id}: ${e && e.message}`); }
      try {
        const mine = [...receipts];
        // not heard, and no video that carries the sound: the recording itself goes, so that nothing he said is lost
        if (!heard && !video) mine.push(await upload(id, `recording.${EXT[String(type).split(";")[0]] || "webm"}`, String(type).split(";")[0], bytes, app));
        const text = `${words.mark(video)} ${heard || words.unheard(video)}`;
        for (const since = now(); ;) {
          try { await send(id, { text, receipts: mine, ...(tz ? { tz } : {}), rid, ...(app ? { app } : {}), ...(from ? { from, ...(from_app ? { from_app } : {}) } : {}) }); break; }
          catch (e) { if (!e || e.status !== 409 || now() - since > BUSY_MS) throw e; await nap(3000); }
        }
        Object.assign(t, { state: "sent", message: text, done: now() });
      } catch (e) {
        log(`[azaria] hear: ${id}: the recording did not go into the conversation: ${e && e.message}`);
        Object.assign(t, { state: "failed", error: (e && e.said) || words.failed, done: now() });
      }
    })();
    return { accepted: true, ...say(t) };
  }

  // started again within that time: the model is woken now, not at his next press
  if (spoke) {
    try { spokeAt = Number(JSON.parse(readFileSync(spoke, "utf8")).at) || 0; } catch { spokeAt = 0; }   // no file: nobody spoke here yet
    if (spokeAt && now() - spokeAt <= AWAKE_MS) stayAwake();
  }

  // how a take stands; null = this door knows nothing of it (it restarted since: the phone still holds the sound)
  function state(rid) { const t = takes.get(rid); return t ? say(t) : null; }

  return { warm, take, act, meant, state, _run: (rid) => (takes.get(rid) || {}).run };
}
