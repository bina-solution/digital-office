#!/usr/bin/env node
/* test_hear.mjs — a recording said in the bubble becomes ONE message, and none is lost (DGO-3816).
 *
 *     node apps/azaria/adapter/test_hear.mjs
 *
 * The shipped hear.mjs against a real HTTP server that plays the speech service.
 */
import http from "node:http";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createHear } from "./hear.mjs";

let bad = 0;
const eq = (got, want, name) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad += 1; console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); };

const asked = [];
let answer = { code: 200, body: { text: " מה  יש לי\nמחר " } };
const srv = http.createServer((req, res) => {
  const parts = []; req.on("data", (c) => parts.push(c));
  req.on("end", () => { asked.push({ path: req.url, body: Buffer.concat(parts).toString("latin1") }); res.writeHead(answer.code, { "content-type": "application/json" }); res.end(JSON.stringify(answer.body)); });
});
await new Promise((r) => srv.listen(0, "127.0.0.1", r));

let clock = 1e6, sent = [], kept = [], refuse = null, busy = 0, naps = 0;
const hear = createHear({
  url: `http://127.0.0.1:${srv.address().port}`, language: "he", now: () => clock, log: () => {},
  send: async (id, m) => { if (busy) { busy -= 1; throw Object.assign(new Error("busy"), { status: 409, said: "wait" }); } if (refuse === true) throw new Error("the harness is not answering"); if (refuse) throw Object.assign(new Error("inner words"), { said: refuse }); sent.push({ id, ...m }); },
  upload: async (id, name, type, bytes) => { kept.push({ id, name, type, size: bytes.length }); return "r-kept"; },
  nap: async (ms) => { clock += ms; naps += 1; },
  words: { failed: "it did not go in", mark: (v) => (v ? "V" : "A"), unheard: (v) => (v ? "video not heard" : "not heard") },
});
const sound = Buffer.from("SOUND");

// the words
eq(hear.take("s-1", sound, { rid: "r1", type: "audio/webm;codecs=opus", tz: "Asia/Jerusalem" }), { accepted: true, state: "hearing" }, "a take is answered at once, before it was heard");
await hear._run("r1");
eq(sent, [{ id: "s-1", text: "A מה יש לי מחר", receipts: [], tz: "Asia/Jerusalem", rid: "r1" }], "its words go into the conversation under the take's own name");
eq(hear.state("r1"), { state: "sent", message: "A מה יש לי מחר" }, "and the phone that asks is told them");
eq([asked[0].path, /name="language"\r\n\r\nhe/.test(asked[0].body), /filename="take\.webm"/.test(asked[0].body)], ["/v1/audio/transcriptions", true, true], "the DGO's own speech service is asked, in the DGO's language");
eq(kept, [], "a recording that was heard is not also kept as a file");

eq(/name="model"\r\n\r\nfast/.test(asked[0].body), true, "its fast model is asked: he waits for the words");

// kept awake after he spoke, and let go when he has been quiet for three days
{
  let tick = null, gone = 0, t = 5e6, n = asked.length;
  const h = createHear({ url: `http://127.0.0.1:${srv.address().port}`, now: () => t, log: () => {}, send() {}, upload() {}, words: {}, every: (f) => { tick = f; return () => { gone += 1; }; } });
  // `want` calls are waited for (a loaded machine is slow to make them), then a moment more for one too many
  const calls = async (want = 0) => { for (const end = Date.now() + 5000; asked.length - n < want && Date.now() < end;) await new Promise((r) => setTimeout(r, 20)); await new Promise((r) => setTimeout(r, 60)); const c = asked.length - n; n = asked.length; return c; };
  h.warm(); eq([await calls(1), !!tick], [1, true], "a press wakes the speech model, and a touch is set to keep it so");
  t += 240000; tick(); eq(await calls(1), 1, "four minutes later it is touched");
  t += 13 * 3600000; tick(); eq([await calls(1), gone], [1, 0], "and the next morning it is still awake");
  t += 73 * 3600000; tick(); eq([await calls(), gone], [0, 1], "three days with nobody speaking: it is let go");

  // an update starts this door again: it knows he spoke
  const dir = mkdtempSync(path.join(tmpdir(), "hear-")), spoke = path.join(dir, "spoke.json");
  const again = () => { tick = null; return createHear({ url: `http://127.0.0.1:${srv.address().port}`, spoke, now: () => t, log: () => {}, send() {}, upload() {}, words: {}, every: (f) => { tick = f; return () => { gone += 1; }; } }); };
  const first = again(); eq([await calls(), !!tick], [0, false], "nobody spoke here yet: nothing is woken at the start");
  first.warm(); await calls(1);
  t += 3600000; again(); eq([await calls(1), !!tick], [1, true], "started again an hour after he spoke: the model is woken at once, and kept so");
  t += 80 * 3600000; again(); eq([await calls(), !!tick], [0, false], "started again long after: it is left asleep");
  rmSync(dir, { recursive: true });
  asked.splice(1);
}

// one plain thing for the phone: answered in the call, and in no conversation
{
  const before = sent.length;
  answer = { code: 200, body: { text: "תנגן את השיר הנני של זושא" } };
  const a = await hear.act(sound, "audio/webm");
  eq([a.text, a.act.app, a.act.act, a.act.q], ["תנגן את השיר הנני של זושא", "music", "play", "הנני של זושא"], "a song asked for is heard as an act");
  eq(await hear.act(sound, "audio/webm", true), { text: "תנגן את השיר הנני של זושא", act: null }, "over a world only the words are wanted: nobody here says what they mean (DGO-4648)");
  answer = { code: 200, body: { text: "מה יש לי מחר" } };
  eq(await hear.act(sound, "audio/webm"), { text: "מה יש לי מחר", act: null }, "anything else is not");
  answer = { code: 503, body: { error: "busy" } };
  eq(await hear.act(sound, "audio/webm"), { text: "", act: null }, "and a speech service that is down is no act, not an error");
  eq(sent.length, before, "none of them went into a conversation");
  answer = { code: 200, body: { text: " מה  יש לי\nמחר " } }; asked.splice(1);
}

// the same take twice
hear.take("s-1", sound, { rid: "r1", type: "audio/webm" }); await hear._run("r1");
eq([sent.length, asked.length], [1, 1], "the same take handed over again is one message");
eq(hear.state("r9"), null, "a take this door does not know is not claimed");
hear.take("real-id", sound, { rid: "r1", type: "audio/webm" }); await hear._run("r1");
eq(sent.length, 1, "…also when its conversation got its real id meanwhile: a take is known by its own name alone");

// not heard
answer = { code: 503, body: { error: "busy" } }; sent = [];
hear.take("s-1", sound, { rid: "r2", type: "audio/mp4" }); await hear._run("r2");
eq([kept, sent[0].text, sent[0].receipts], [[{ id: "s-1", name: "recording.m4a", type: "audio/mp4", size: 5 }], "A not heard", ["r-kept"]], "a recording that could not be heard goes in as itself, and says so");
kept = []; sent = [];
hear.take("s-1", sound, { rid: "r3", type: "audio/webm", video: true, receipts: ["vid", "pic"] }); await hear._run("r3");
eq([kept, sent[0].text, sent[0].receipts], [[], "V video not heard", ["vid", "pic"]], "a video carries its own sound: nothing is sent twice");

// not sent
answer = { code: 200, body: { text: "שלום" } }; sent = []; refuse = "Azaria did not answer";
hear.take("s-1", sound, { rid: "r4", type: "audio/webm" }); await hear._run("r4");
eq(hear.state("r4"), { state: "failed", error: "Azaria did not answer" }, "a message that did not go in says why, in the words meant for a person");
refuse = null; hear.take("s-1", sound, { rid: "r4", type: "audio/webm" }); await hear._run("r4");
eq([sent.length, hear.state("r4").state], [1, "sent"], "and the same take can be sent again");

sent = []; refuse = true; hear.take("s-1", sound, { rid: "r7", type: "audio/webm" }); await hear._run("r7"); refuse = null;
eq(hear.state("r7"), { state: "failed", error: "it did not go in" }, "an inner error is never read out to a person");
sent = []; busy = 3; hear.take("s-1", sound, { rid: "r8", type: "audio/webm" }); await hear._run("r8");
eq([sent.length, naps, hear.state("r8").state], [1, 3, "sent"], "the message before it is still going in: it waits its turn and goes once");
sent = []; busy = 1e9; hear.take("s-1", sound, { rid: "ra", type: "audio/webm" }); await hear._run("ra"); busy = 0;
eq([sent.length, hear.state("ra")], [0, { state: "failed", error: "wait" }], "…and not for ever");
hear.take("s-1", sound, { rid: "rb", type: "audio/webm" }); await hear._run("rb");

// finished takes are forgotten in time, and not before
clock += 29 * 60000; hear.take("s-1", sound, { rid: "r5", type: "audio/webm" }); await hear._run("r5");
eq(!!hear.state("rb"), true, "a phone that comes back after 29 minutes still learns what became of it");
clock += 2 * 60000; hear.take("s-1", sound, { rid: "r6", type: "audio/webm" }); await hear._run("r6");
eq(hear.state("rb"), null, "half an hour later it is let go");

// warming
const before = asked.length;
eq([hear.warm(), hear.warm()], [{ accepted: true }, { accepted: true, already: true }], "pressing the microphone twice warms the service once");
for (let i = 0; i < 100 && asked.length === before; i += 1) await new Promise((r) => setTimeout(r, 20));
eq([asked.length - before, asked[before].body.includes("RIFF")], [1, true], "it is warmed with a tone, nobody's voice");
eq(asked[before].path, "/v1/audio/transcriptions?vad=true", "…and only its model is loaded: nothing is written, so his own recording does not wait behind it");
clock += 61000; eq(hear.warm(), { accepted: true }, "a minute later it may be warmed again");
await new Promise((r) => setTimeout(r, 200)); srv.close(); srv.closeAllConnections?.();
console.log(bad ? `test_hear: ${bad} FAILED` : "test_hear: ok"); process.exit(bad ? 1 : 0);
