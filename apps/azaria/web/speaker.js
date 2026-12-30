/* speaker.js — what was asked aloud at a press is answered aloud (DGO-4822, the owner's msg 9593: «גם יקשיב … וגם ידבר»).
 *
 * The answer is spoken while it is written: every whole sentence that is there and was not said yet is asked of the voice
 * (POST ui/speak, adapter/speak.mjs) in one request, and what is written meanwhile goes together in the next. The sounds
 * are laid one after another on one clock, so there is no hole between two sentences that are both here.
 *
 * `begin()` a new answer · `feed(text, done)` all of it so far · `stop()` silence, at once.
 * It speaks and nothing else: no voice, no sound on this device — the written answer is there as ever.
 * Pure but for what it is handed, so adapter/test_speak.mjs runs it without a browser.
 */
(function (root) {
  "use strict";

  const MOST = 1500;                     // letters in one request (the door takes 4,000)

  const AGAIN_MS = 2000, AGAINS = 5;     // a voice that is busy with others is asked again, this often and this many times

  // What of an answer is for the ear: a block of code is not, whether it has closed yet or not. Its lines are kept one
  // under another with nothing between them, so the piece that was streamed and the same piece written down are one text.
  const spoken = (text) => String(text || "").replace(/(^|\n)[ \t]*```[\s\S]*?(?:\n[ \t]*```[^\n]*|$)/g, "\n").replace(/\s*\n\s*/g, "\n").trimStart();

  // Where the last whole sentence of `text` past `from` ends. A number and its point («1. …», a list) end nothing.
  function whole(text, from) {
    let to = from;
    for (const m of text.slice(from).matchAll(/(?:(?<!\d)\.|[!?…])["'”״)\]*_]*(?=\s)|\n/g)) to = from + m.index + m[0].length;
    return to;
  }
  // How far `text` may be said now, from `from`: to the end of its last whole sentence, or all of it once it is `done`.
  function ready(text, from, done) {
    const to = done ? text.length : whole(text, from);
    // a long answer that is here whole goes in parts, each to the end of a sentence where it has one
    if (to - from <= MOST) return to;
    const part = text.slice(from, from + MOST), at = Math.max(part.lastIndexOf("\n"), part.lastIndexOf(". "), part.lastIndexOf("? "), part.lastIndexOf("! "));
    return from + (at > MOST / 3 ? at + 1 : MOST);
  }
  // Where to go on when the answer was written again and is not the one that was said (an attempt that failed and was made
  // again): from the start of the first sentence that differs.
  function back(text, heard) {
    let same = 0;
    while (same < heard.length && text[same] === heard[same]) same += 1;
    return same === heard.length || same === text.length ? heard.length : whole(text.slice(0, same), 0);
  }
  // words a voice can say: a line of marks alone is nothing to ask for
  const sayable = (s) => /[\p{L}\p{N}]/u.test(s);

  function create({ ask, context, log = () => {}, nap = (ms) => new Promise((r) => setTimeout(r, ms)) }) {
    let run = null, ctx = null;

    function stop() {
      const r = run; run = null;
      if (!r) return;
      r.gone.abort();
      for (const s of r.sources) try { s.stop(); } catch { /* it had ended */ }
    }
    function begin() {
      stop();
      run = { text: "", heard: "", done: false, said: 0, asked: 0, busy: false, until: 0, sources: new Set(), gone: new AbortController() };
      // the device's sound is opened now, so that the first word does not wait for it
      try { ctx = ctx || context(); if (ctx.state === "suspended") ctx.resume().catch(() => {}); } catch (e) { run = null; log(e); }
    }
    function feed(text, done) {
      const r = run;
      if (!r) return;
      // what was said is said: an answer that is only on its way again waits until it is past that place
      r.said = back(r.text = spoken(text), r.heard); r.heard = r.heard.slice(0, r.said); r.done = !!done;
      next(r);
    }
    async function next(r) {
      if (r.busy || r.mute || run !== r) return;
      const to = ready(r.text, r.said, r.done), words = r.text.slice(r.said, to).trim();
      if (to <= r.said) return;
      r.said = to; r.heard = r.text.slice(0, to);
      if (!sayable(words)) return next(r);
      r.busy = true;
      try {
        const b = { text: words, continues: r.asked++ > 0 };
        let a = await ask(b, r.gone.signal);
        for (let i = 0; a.status === 429 && i < AGAINS && run === r; i += 1) { await nap(AGAIN_MS); if (run === r) a = await ask(b, r.gone.signal); }
        if (a.status !== 422) await play(r, a);                     // (422: there is nothing in these words to say; the ones after them are said)
      }
      catch (e) { if (run === r) { log(e); r.mute = true; } return; }      // no voice now: what is already here is heard to its end, and no more is asked
      r.busy = false;
      next(r);
    }
    async function play(r, answer) {
      if (!answer.ok) throw new Error(`speak/http-${answer.status}`);
      const reader = answer.body.getReader(), utf8 = new TextDecoder();
      for (let left = ""; ;) {
        const { value, done } = await reader.read();
        if (run !== r) return;
        left += done ? "" : utf8.decode(value, { stream: true });
        const lines = left.split("\n"); left = lines.pop();
        for (const l of lines) if (l.trim()) {
          const e = JSON.parse(l);
          if (e.type === "error") throw new Error("speak/voice");
          if (e.type === "audio") await lay(r, e.wav);              // a whole wav a sentence (apps/voice app.py, `events`)
        }
        if (done) return;
      }
    }
    async function lay(r, b64) {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const buffer = await ctx.decodeAudioData(bytes.buffer);
      if (run !== r) return;
      const s = ctx.createBufferSource();
      s.buffer = buffer; s.connect(ctx.destination);
      const at = Math.max(ctx.currentTime + 0.03, r.until);
      r.until = at + buffer.duration;
      r.sources.add(s); s.onended = () => r.sources.delete(s);
      s.start(at);
    }
    return { begin, feed, stop, on: () => !!run };
  }

  const api = { create, ready, spoken };
  if (typeof module === "object" && module.exports) module.exports = api; else root.AzariaSpeaker = api;
})(typeof window === "object" ? window : globalThis);
