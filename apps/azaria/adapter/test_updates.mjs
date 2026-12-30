// The words of a step that could only speak are an update, and an answer never is (DGO-4540).
// normalize() is read out of server.mjs, as test_pictures.mjs does; the events are the harness's own shapes.
// Run: node test_updates.mjs
import { readFileSync } from "node:fs";
import { updates } from "./updates.mjs";
import { ONLY_KIND, ON_KIND } from "../plugins/talk-between/lib/index.js";

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const server = readFileSync(new URL("./server.mjs", import.meta.url), "utf8");
const cut = /\nconst blocksText = [\s\S]*?\nfunction normalize\(ev\) \{[\s\S]*?\n\}\n/.exec(server)?.[0];
if (!cut) { console.error("FAIL could not find normalize"); process.exit(1); }
const normalize = new Function(`${cut}\nreturn normalize;`)();

let seq = 0;
const user = (kind, text = "x") => ({ seq: ++seq, type: "user/message", data: { source: { kind }, content: [{ type: "text", text }] } });
const step = (...blocks) => ({ seq: ++seq, type: "assistant/message", data: { message: { content: blocks } } });
const words = (text) => ({ type: "text", text }), call = { type: "tool-call", id: "c", name: "bash", arguments: "{}" };
const said = (log) => log.flatMap(updates(normalize)).filter((e) => e.type === "assistant").map((e) => [e.text, !!e.update]);

const start = () => ({ seq: ++seq, type: "turn/start", data: { turn: 1 } });
check(said([start(), user("user"), step(call), user(ONLY_KIND), step(words("found it")), user(ON_KIND), step(call), step(words("done"))]),
  [["found it", true], ["done", false]], "the ordered words are an update; the answer after them is not");
check(said([start(), user("user"), step(call), user("talk-between"), step(words("answer"))]), [["answer", false]], "a plain reminder marks nothing");
check(said([start(), user("user"), step(call), user(ONLY_KIND), start(), user("user"), step(words("next"))]), [["next", false]], "an order left from another turn marks nothing");
const live = updates(normalize);                                     // a stream: the snapshot, then one event at a time
[start(), user("user"), step(call), user(ONLY_KIND)].forEach((e) => live(e));
check(live(step(words("live")))[0].update, true, "an order read in the snapshot marks the words that come live");
check((server.match(/updates\(normalize\)/g) || []).length, 3, "the stream and both ways of reading a page use it");
// …and the stream reads what stood before it even when none of it is asked for: follow() itself, on a scripted harness
const follow = /\nfunction snapshotRecords\([\s\S]*?\n\}\n[\s\S]*?\nasync function follow\([\s\S]*?\n\}\n/.exec(server)?.[0];
if (!follow) { console.error("FAIL could not find follow"); process.exit(1); }
const sent = [], log = [start(), user("user"), step(call), user(ONLY_KIND)], word = step(words("live"));
const mux = { open: async (_, __, on) => { on.onItem({ type: "snapshot", records: log.map((event) => ({ type: "event", event })) }); on.onItem({ type: "event", event: word }); return { cancel() {} }; } };
const sse = () => ({ send: (kind, d) => sent.push([kind, d]), close() {} });
await new Function("updates", "normalize", "normalizeFrame", "mux", "sse", "address", "followRequest", `${follow}\nreturn follow;`)(
  updates, normalize, () => [], mux, sse, (id) => id, () => ({}))({ on() {} }, "s", new URLSearchParams("history=0"));
check(sent.filter(([k]) => k === "snapshot").map(([, d]) => d.events.length), [0], "a stream opened with no history sends none");
check(sent.filter(([k]) => k === "assistant").map(([, d]) => !!d.update), [true], "…and still knows that the words were ordered");
process.exit(failed ? 1 : 0);
