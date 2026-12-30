// test_speak.mjs — what was asked aloud at a press is answered aloud (DGO-4822, the owner's msg 9593): the door that asks
// the DGO's own voice (speak.mjs), and the page's half that says an answer while it is written (web/speaker.js).
//   node apps/azaria/adapter/test_speak.mjs
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { createSpeak, voiceUrl } from "./speak.mjs";

const web = (f) => new URL(`../web/${f}`, import.meta.url);
const m = { exports: {} };
new Function("module", "window", readFileSync(web("speaker.js"), "utf8"))(m, undefined);
const { create, ready, spoken } = m.exports;
let bad = 0;
const check = (what, ok, got) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok || got === undefined ? "" : ` — ${JSON.stringify(got)}`}`); if (!ok) bad += 1; };
const nap = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f) => { for (let i = 0; i < 1000 && !f(); i += 1) await nap(10); };      // an event, however loaded the machine

/* ── where the voice is ── */
check("the voice is beside the ears", voiceUrl({ SPEECH_URL: "http://speech.portable-ubuntu:9004" }) === "http://voice.portable-ubuntu:9004");
check("a DGO that hears by itself speaks by itself", voiceUrl({}) === "http://voice:8080" && voiceUrl({ SPEECH_URL: "http://hear:8987" }) === "http://voice:8080");
check("a named one is the one", voiceUrl({ VOICE_URL: "http://v:1/", SPEECH_URL: "http://speech.x:9004" }) === "http://v:1");

/* ── the door ── */
const asked = []; let cut = 0, warmed = 0, mode = "ok";
const voice = createServer(async (req, res) => {
  let b = ""; for await (const c of req) b += c;
  if (req.url === "/warm") { warmed += 1; res.writeHead(202); return res.end("{}"); }
  asked.push(JSON.parse(b));
  if (mode === "full" || mode === "mute") { res.writeHead(mode === "full" ? 429 : 422); return res.end("{}"); }
  res.on("close", () => { if (!res.writableEnded) cut += 1; });
  res.writeHead(200, { "content-type": "application/x-ndjson" });
  res.write('{"type":"start"}\n');
  if (mode === "slow") return;
  res.end('{"type":"audio","index":0,"text":"א","seconds":1,"wav":"AAAA"}\n{"type":"end"}\n');
}).listen(0);
await new Promise((r) => voice.once("listening", r));
let clock = 0, nudge = null, ended = 0;
const said = [], door = createSpeak({ url: `http://127.0.0.1:${voice.address().port}`, now: () => clock, log: (l) => said.push(l), every: (f) => { nudge = f; return () => { ended += 1; }; } });
const front = createServer(async (req, res) => { let b = ""; for await (const c of req) b += c; await door.speak(res, JSON.parse(b)); }).listen(0);
await new Promise((r) => front.once("listening", r));
const at = `http://127.0.0.1:${front.address().port}`, post = (b, signal) => fetch(at, { method: "POST", body: JSON.stringify(b), signal });

let r = await post({ text: " שלום. ", continues: true }), t = await r.text();
check("his words go to the voice, and its events come back as they are", r.status === 200 && t.split("\n").length === 4 && asked[0].text === "שלום." && asked[0].format === "events" && asked[0].continues === true && asked[0].language === "he", [r.status, t, asked[0]]);
await (await post({ text: "Hello there." })).text();
check("English is said as English, and a first sentence continues nothing", asked[1].language === "en" && asked[1].continues === false);
check("no words, nothing asked", (await post({ text: "  " })).status === 400 && asked.length === 2);
mode = "full"; check("a voice that is busy is said as such, and the page is only silent", (await post({ text: "א." })).status === 429);
mode = "mute"; check("words with nothing to say in them are said as such: the ones after them go on", (await post({ text: "```" })).status === 422);
mode = "slow"; { const c = new AbortController(), p = await post({ text: "ב." }, c.signal); c.abort(); await p.text().catch(() => {}); await until(() => cut); }
check("silenced in the middle: the voice is let go at once", cut === 1, cut);
door.warm(); door.warm(); await until(() => warmed); await nap(60);
check("a press wakes it, and a second press at once does not again", warmed === 1, warmed);
clock = 8 * 60000; nudge(); await until(() => warmed === 2); check("it is kept awake between presses", warmed === 2, warmed);
clock = 13 * 3600000; nudge(); await nap(60); check("…and let go half a day after the last", warmed === 2 && ended === 1, [warmed, ended]);
voice.close(); voice.closeAllConnections(); mode = "ok";
check("no voice at all is an answer, not a wait", (await post({ text: "ג." })).status === 502 && said.length > 0);
front.close(); front.closeAllConnections();

/* ── what may be said now ── */
const upto = (s, from = 0, done = false) => s.slice(from, ready(s, from, done));
check("a whole sentence, and not the one being written", upto("בסדר. אני בוד") === "בסדר.");
check("nothing before the first one ends", upto("בסדר") === "" && upto("בסדר.") === "");
check("all of it once it is written", upto("בסדר", 0, true) === "בסדר");
check("a figure is not cut at its point", upto("עלה 3.5 שקלים ל") === "" && upto("1. לחם") === "");
check("a line is a sentence", upto("כותרת\nעוד") === "כותרת\n");
check("a block of code is not for the ear, open or closed, and what is before it stays where it was", spoken("הנה.\n```sh\nrm x\nls") === "הנה.\n" && spoken("הנה.\n\n```\nls\n```\n\nזהו. ו") === "הנה.\nזהו. ו" && spoken("א.\n```\nx\n```\nב.\n```\ny") === "א.\nב.\n");
{ const long = "משפט אחד קצר. ".repeat(300); let i = 0, parts = 0; while (i < long.length && parts < 99) { const to = ready(long, i, true); if (to - i > 1500) break; i = to; parts += 1; } check("a long answer goes in parts, whole", i === long.length && parts > 2, [i, parts]); }

/* ── the player ── */
const played = [], stops = []; let now = 0;
const context = () => ({ state: "running", get currentTime() { return now; }, destination: {}, decodeAudioData: async (b) => ({ duration: b.byteLength }),
  createBufferSource: () => { const s = { connect() {}, start(w) { played.push([w, s.buffer.duration]); }, stop() { stops.push(1); } }; return s; } });
const reqs = []; let hold = null, status = 200;
const ask = async (b, signal) => { reqs.push({ ...b, signal }); if (hold) await hold.p; const body = new Blob([`{"type":"start"}\n{"type":"audio","index":0,"wav":"${btoa("xx")}"}\n{"type":"audio","index":1,"wav":"${btoa("yyy")}"}\n{"type":"end"}\n`]).stream(); return { ok: status === 200, status, body }; };
const sp = create({ ask, context });
sp.feed("לא התחיל.", true); await nap(20); check("nothing is said before a press", reqs.length === 0);
hold = {}; hold.p = new Promise((r2) => { hold.go = r2; });
sp.begin(); sp.feed("ראשון. שני", false); sp.feed("ראשון. שני. שלישי. ר", false); await nap(20);
check("one request at a time", reqs.length === 1 && reqs[0].text === "ראשון." && reqs[0].continues === false, reqs.map((x) => x.text));
hold.go(); hold = null; await nap(40);
check("what was written meanwhile goes together, as a continuation", reqs.length === 2 && reqs[1].text === "שני. שלישי." && reqs[1].continues === true, reqs.map((x) => x.text));
check("the sounds follow one another with no hole", played.length === 4 && played.slice(1).every((p, i) => Math.abs(p[0] - (played[i][0] + played[i][1])) < 1e-9), played);
sp.feed("ראשון. שני. שלישי. ר", false); sp.feed("ראשון.", true); await nap(20);
check("nothing is said twice", reqs.length === 2, reqs.map((x) => x.text));
sp.feed("ראשון. שני. שלישי. רביעי", true); await nap(20); check("the last words, when he is done", reqs[2] && reqs[2].text === "רביעי", reqs[2]);
sp.feed("ראשון. שני. שלישי. רביעי\n\n---\n", true); await nap(20); check("a line of marks is not asked for", reqs.length === 3);
sp.stop(); check("silence is at once, and the request ends with it", stops.length > 0 && reqs[2].signal.aborted && !sp.on());
{ // an attempt that failed and was made again
  const from = reqs.length, words = () => reqs.slice(from).map((x) => x.text); sp.begin();
  sp.feed("בודק. מצאתי שתיים. ו", false); await nap(20); sp.feed("", false); sp.feed("בודק. מצ", false); await nap(20);
  check("the same answer on its way again is not said twice", words().join("|") === "בודק. מצאתי שתיים.", words());
  sp.feed("בודק. מצאתי שלוש. זה", false); await nap(20);
  check("another one is said from its first sentence that differs", words().join("|") === "בודק. מצאתי שתיים.|מצאתי שלוש.", words());
  sp.feed("\n\nבודק. מצאתי שלוש.\n\nזהו.", true); await nap(20);
  check("written down with other spaces it is the same answer", words().at(-1) === "זהו." && words().length === 3, words()); sp.stop();
}
{ // the voice does not say these words, or has no room now
  const got = [], naps = []; let answers = [422, 200, 429, 429, 200]; const p0 = played.length;
  const sp2 = create({ context, nap: async (ms) => { naps.push(ms); }, ask: async (b) => { got.push(b.text); const st2 = answers.shift() ?? 429; return { ok: st2 === 200, status: st2, body: st2 === 200 ? new Blob([`{"type":"audio","wav":"${btoa("x")}"}\n`]).stream() : null }; } });
  sp2.begin(); sp2.feed("אחת. ש", false); await nap(20); sp2.feed("אחת. שתיים. ש", false); await nap(20); sp2.feed("אחת. שתיים. שלוש.", true); await nap(20);
  check("what cannot be said is passed over, and a busy voice is asked again", got.join("|") === "אחת.|שתיים.|שלוש.|שלוש.|שלוש." && naps.length === 2 && played.length === p0 + 2, [got, naps]);
  sp2.begin(); got.length = 0; sp2.feed("ארבע.", true); await nap(20); check("…a few times, and not for good", got.length === 6, got.length);
}
status = 502; const n = reqs.length; sp.begin(); sp.feed("א. ב. ג", false); await nap(20); sp.feed("א. ב. ג. ד. ה", false); await nap(20);
check("no voice: asked once, and silent", reqs.length === n + 1, reqs.length - n);

/* ── the page ── */
const app = readFileSync(web("app.js"), "utf8"), page = readFileSync(web("index.html"), "utf8"), ui = readFileSync(new URL("./ui.mjs", import.meta.url), "utf8");
check("the page loads it before app.js, and the door serves it", page.indexOf("app/speaker.js") > 0 && page.indexOf("app/speaker.js") < page.indexOf('src="app/app.js"') && /"speaker\.js":/.test(ui));
check("aloud at a press alone", /const aloud = HOST && window\.AzariaSpeaker && new URLSearchParams\(location\.search\)\.get\("press"\) === "1"/.test(app));
check("the microphone pressed silences him", /\["warm", "send", "stop", "new", "open"\]\.includes\(m\.op\)\) hush\(\)/.test(app));
{ // whose answer is said: the page's own function, over a conversation as it comes
  const cutOut = (a, b) => app.slice(app.indexOf(a), app.indexOf(b, app.indexOf(a)));
  const fed = []; let hushed = 0;
  const st = { adopted: new Map(), cur: "c", loadedFor: "c", stream: { id: "c", text: "" }, events: [] };
  const aloud = { of: null, voice: { feed: (x, d) => fed.push([x, d]) } };
  const sayOn = new Function("st", "aloud", "hush", `${cutOut("  const CARRIED =", "\n")}\n${cutOut("  const SYSTEM_MSG =", ";\n")};\n${cutOut("  const bare = (t)", "\n")}\n${cutOut("  function sayOn()", "  // the recording that is on its way in")}\nreturn sayOn;`)(st, aloud, () => { hushed += 1; aloud.of = null; });
  const T = Date.parse("2026-12-30T10:00:00Z"), at = (s2) => new Date(T + s2 * 1000).toISOString();
  const go = (events, live = "", of = {}) => { fed.length = 0; aloud.of = { rid: "r1", id: "c", at: T, after: -1, text: "🎤 מה השעה", ...of }; st.events = events; st.stream.text = live; sayOn(); return fed.at(-1); };
  const u = (seq, text, more = {}) => ({ seq, type: "user", source: "user", text, at: at(seq), ...more }), a = (seq, text) => ({ seq, type: "assistant", text }), end = (seq) => ({ seq, type: "turn.end" });
  let f = go([u(1, "🎤 מה השעה", { rid: "r1" }), a(2, "בודק.")], "עכשיו 12");
  check("what is written and what is being written, together", f && f[0] === "בודק.\n\nעכשיו 12" && f[1] === false && !!aloud.of, f);
  f = go([u(1, "🎤 מה השעה", { rid: "r1" }), a(2, "עכשיו 12:42.")], "עכשיו 12:42.");
  check("a piece that is in both for a moment is said once", f && f[0] === "עכשיו 12:42." && f[1] === true, f);
  f = go([u(1, "🎤 מה השעה", { rid: "r1" }), a(2, "עכשיו 12."), end(3), u(4, "goal", { source: "goal" }), a(5, "ממשיך.")], "עוד");
  check("his turn ended: that is the answer, and nothing after it is said", f && f[0] === "עכשיו 12." && f[1] === true && aloud.of === null, f);
  f = go([u(1, "🎤 מה השעה", { rid: "r1" }), a(2, "עכשיו 12."), u(3, "ומה התאריך", { rid: "r2" }), a(4, "שלושים.")], "עוד");
  check("written to again, from any device: the same", f && f[0] === "עכשיו 12." && aloud.of === null, f);
  check("the same words from before, under another name, are not it", !go([u(1, "🎤 מה השעה", { rid: "r0" }), a(2, "עכשיו 11.")]) && !!aloud.of);
  check("…and without names, by their time", !go([u(-7200, "🎤 מה השעה"), a(2, "עכשיו 10.")], "", { after: -9999 }) && !!aloud.of);
  f = go([u(1, "🎤 מה השעה\n<previous-conversation id=\"x\">\nשלום\n</previous-conversation>"), a(2, "עכשיו 12.")]);
  check("a message that carried the conversation before it is still it", f && f[0] === "עכשיו 12.", f);
  st.cur = "d"; go([]); check("another conversation is silence", hushed === 1 && aloud.of === null);
}
check("a screen he left is silence, and a recording from before a press is not said over it", /visibilitychange", \(\) => \{ if \(document\.hidden\) hush\(\); \}/.test(app) && /still === aloud\.still\) \{ aloud\.voice\.begin/.test(app));
console.log(bad ? `${bad} FAILED` : "all ok"); process.exit(bad ? 1 : 0);
