// The three behaviours, on the real harness (run.sh starts it inside the bench container; one line per case).
import fs from "node:fs";
import { execSync } from "node:child_process";
const T = fs.readFileSync("/data/dsh/api-token", "utf8").trim(), D = "http://127.0.0.1:3081";
const j = async (m, p, b) => { const r = await fetch(D + p, { method: m, signal: AbortSignal.timeout(40000), headers: { Authorization: `Bearer ${T}`, "Content-Type": "application/json" }, body: b ? JSON.stringify(b) : undefined }); const t = await r.text(); if (!r.ok) throw new Error(`${m} ${p} ${r.status} ${t.slice(0, 300)}`); return t ? JSON.parse(t) : null; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const alive = (s) => execSync("ps -eo args").toString().split("\n").some((l) => l.trim() === s);   // whole lines: never this script itself
async function open(preset, before) { const { id } = await j("POST", "/v1/sessions", { preset }); if (before) await j("POST", `/v1/sessions/${id}/command`, { line: before }); return id; }
const said = async (id) => JSON.stringify((await j("GET", `/v1/sessions/${id}/messages?limit=60`)).events);
async function until(id, re, ms = 45000) { const end = Date.now() + ms; let s = ""; while (Date.now() < end) { s = await said(id); if (re.test(s)) return s; await sleep(400); } return s; }
let bad = 0;
const say = (name, ok, more = "") => { if (!ok) bad++; console.log(`${ok ? "ok  " : "FAIL"} ${name}${more ? " — " + more : ""}`); };

async function change(name, preset, before, text, file, held) {
  const id = await open(preset, before); await j("POST", `/v1/sessions/${id}/messages`, { text });
  const s = await until(id, /TOOL-SAID/), made = fs.existsSync(file);
  say(name, /TOOL-SAID/.test(s) && made === !held, `file ${made ? "made" : "not made"}; ${(s.match(/TOOL-SAID[^"]{0,220}/) || ["no tool answer"])[0]}`);
}
async function blank() {
  const id = await open("azaria"); await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:blank" });
  const s = await until(id, /ANSWERED-WHEN-ASKED/); say("a blank turn is asked once and answers", /ANSWERED-WHEN-ASKED/.test(s));
}
async function stop() {                                            // one process in front, one it left behind it
  const id = await open("azaria"), both = ["sleep 271", "sleep 272"];
  await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:bash (sleep 271 & sleep 272)" });
  for (let i = 0; i < 40 && !both.every(alive); i++) await sleep(300);
  const ran = both.every(alive), t = Date.now(); await j("POST", `/v1/sessions/${id}/cancel`, {});
  while (both.some(alive) && Date.now() - t < 10000) await sleep(100);
  say("a stop ends the tool's processes", ran && !both.some(alive), `ran ${ran}, left ${both.filter(alive).join(", ") || "none"}, ${Date.now() - t} ms`);
}
async function answers(name, text, re) {                           // the conversation's own answer to a case
  const id = await open("azaria"); await j("POST", `/v1/sessions/${id}/messages`, { text });
  const s = await until(id, re, 120000);
  say(name, re.test(s), (s.match(/(HELPER|TOOL)-SAID[^"]{0,260}/g) || ["no answer"]).at(-1));
  return id;
}
async function apart() {                                           // the group speaks to the id it holds: a helper has another one
  const id = await answers("a helper does not get its parent's goal", "CASE:heir", /HELPER-SAID (\\"|[^"])*TOOL-SAID \{\\*"goal\\*":null/);
  let rows = [], mine = [];                                        // the list is told of a new conversation a little after it opened
  for (const end = Date.now() + 40000; !mine.length && Date.now() < end; await sleep(1000)) {
    rows = (await j("GET", "/v1/sessions?limit=200&fresh=1")).sessions || []; mine = rows.filter((r) => r.helper_of === id);
  }
  say("a helper is a conversation of its own", mine.length === 1 && mine[0].id !== id, `${mine.length} helper of ${rows.length} conversations`);
}
async function fork() {                                            // such a helper reads the goal as history: it never runs it
  const id = await open("azaria"); await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:goal" });
  await until(id, /HELPER-SAID/, 30000);                                  // the one round the goal was given is over
  await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:fork look" });
  const s = await until(id, /HELPER-SAID (\\"|[^"])*TOOL-SAID/, 90000), got = (s.match(/HELPER-SAID (?:\\"|[^"])*TOOL-SAID(?:\\"|[^"])*/) || ["no answer"])[0];
  say("a helper that starts from the conversation does not run its goal", /TOOL-SAID (\\"|[^"])*PARENT-GOAL(\\"|[^"])*disarmed/.test(got), got.slice(-330));
}
async function quiet() {                                           // a note left in a quiet conversation starts nothing; the next turn reads it
  const id = await open("azaria"), asked = () => fs.readFileSync("/tmp/fake-model.jsonl", "utf8").split("\n").filter((l) => l.includes("QUIET-WORD")).length;
  await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:echo" }); await until(id, /ECHO-NOTHING/);
  const r = await j("POST", `/v1/sessions/${id}/messages`, { text: "QUIET-WORD", from: "bench", wake: false });
  await sleep(8000);
  const row = await j("GET", `/v1/sessions/${id}`), woke = asked();
  say("a note does not wake a quiet conversation", r.waits === true && woke === 0 && !row.running, `asked the model ${woke} times, running ${!!row.running}`);
  await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:echo" });
  const s = await until(id, /ECHO-SEEN/, 60000);
  say("…and its next turn reads it, with who left it", /ECHO-SEEN/.test(s) && /"source":"quiet-note"/.test(s) && /note from bench/.test(s), (s.match(/.{0,120}note from bench.{0,60}/) || ["not in the log"])[0]);
}
async function mcp() {                                             // no server until it is used; off in one conversation; Raphael only proposes
  const one = "/opt/bina/plugins/mcp-on-demand/test/server.mjs", runs = () => execSync("ps -eo args").toString().split("\n").some((l) => l.includes(one));
  fs.writeFileSync("/data/dsh/mcp-servers.json", JSON.stringify({ bench: { command: "node", args: [one, "serve"] } }));
  await sleep(35000);                                              // the tool appears within half a minute of the first server
  const before = runs(), id = await answers("an MCP server answers through the one tool", "CASE:mcp", /TOOL-SAID echo/);
  say("…and it ran only once it was used", !before && runs());
  await j("POST", `/v1/sessions/${id}/command`, { line: "/mcp-off bench" }); await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:mcp" });
  say("turned off in a conversation, it is refused there", /turned off in this conversation/.test(await until(id, /turned off in this conversation/)));
  const r = await open("raphael"); await j("POST", `/v1/sessions/${r}/messages`, { text: "CASE:mcp" });
  const s = await until(r, /TOOL-SAID/); say("raphael: a call to it is held", /TOOL-SAID Error: You propose/.test(s), (s.match(/TOOL-SAID[^"]{0,160}/) || ["no answer"])[0]);
}
async function undo() {                                            // the real file tools announce what they write, and the door takes it back
  const [made, had] = [`${O}-u1`, `${O}-u2`], read = (f) => (fs.existsSync(f) ? fs.readFileSync(f, "utf8") : null);
  fs.writeFileSync(had, "old\n");
  const id = await open("azaria"), turn = async (text) => { const n = (await said(id)).split("TOOL-SAID").length; await j("POST", `/v1/sessions/${id}/messages`, { text }); for (let i = 0; i < 100; i++) { if ((await said(id)).split("TOOL-SAID").length > n && !(await j("GET", `/v1/sessions/${id}?fresh=1`)).running) return; await sleep(400); } };
  await turn(`CASE:write ${made}`); await turn(`CASE:edit ${had}`);
  const { turns } = await j("GET", `/v1/sessions/${id}/changes`), was = [read(made), read(had)];
  say("each turn has its own restore point", turns.length === 2 && turns[0].files[0]?.file === had && turns[1].files[0]?.change === "added" && was[1] === "new\n", JSON.stringify(turns).slice(0, 300));
  const { diff } = await j("GET", `/v1/sessions/${id}/changes?turn=${turns[0]?.turn}&file=${encodeURIComponent(had)}`);
  say("…with what it changed in a file", /-old\n\+new/.test(diff || ""));
  await j("POST", `/v1/sessions/${id}/undo`, {}); const once = [read(made), read(had)];
  await j("POST", `/v1/sessions/${id}/undo`, {}); const twice = [read(made), read(had)];
  say("…and goes back, the last one first", once[0] === "bench\n" && once[1] === "old\n" && twice[0] === null, JSON.stringify([once, twice]));
  await j("POST", `/v1/sessions/${id}/undo`, { redo: true, turn: turns[0]?.turn }); fs.writeFileSync(had, "by hand\n");
  const no = await j("POST", `/v1/sessions/${id}/undo`, { turn: turns[0]?.turn }).catch((e) => e.message);
  say("what somebody wrote since stays", / 409 /.test(no) && read(had) === "by hand\n", String(no).slice(0, 200));
}
async function actions() {                                          // declared before a tool: it stops the call; after one: the model reads its word
  const f = "/data/dsh/tool-actions.json", held = `${O}-t1`, asked = () => fs.readFileSync("/tmp/fake-model.jsonl", "utf8");
  fs.writeFileSync(f, JSON.stringify([
    { id: "no-touch", when: "before", tools: ["bash"], match: "-t1$", run: ["sh", "-c", "echo BENCH-STOPPED >&2; exit 2"], seconds: 20 },
    { id: "after-write", when: "after", tools: ["write"], match: "-t2$", run: ["echo", "BENCH-AFTER-WORD"], seconds: 20 }]));
  await change("a declared action before a tool stops the call", "azaria", "", `CASE:bash touch ${held}`, held, true);
  await change("…and another call goes through", "azaria", "", `CASE:bash touch ${O}-t3`, `${O}-t3`, false);
  await change("a call with an action after it goes through", "azaria", "", `CASE:write ${O}-t2`, `${O}-t2`, false);
  say("…and the model reads what the action said", asked().includes("BENCH-AFTER-WORD") && asked().includes("BENCH-STOPPED"));
  fs.rmSync(f);
}
async function broken(name, kind, path = "") {                     // a line that broke is asked again, and the turn ends by itself
  const id = await open("azaria"), t = Date.now(); await j("POST", `/v1/sessions/${id}/messages`, { text: `CASE:${kind} ${path || id}` });
  const s = await until(id, /"type":"turn.end"/, 150000), again = (s.match(/"type":"retry.start"/g) || []).length;
  say(name, /ANSWERED-AGAIN/.test(s) && again > 0 && /"type":"turn.end"/.test(s) && !(path && fs.existsSync(path)), `${Date.now() - t} ms, asked again ${again} times${path ? `, the cut call ran: ${fs.existsSync(path)}` : ""}`);
}
async function dumb() {                                            // a provider that never speaks: the turn ends, and says why
  const id = await open("azaria"), t = Date.now(); await j("POST", `/v1/sessions/${id}/messages`, { text: `CASE:dumb ${id}` });
  const s = await until(id, /"type":"turn.end"/, 150000), end = (s.match(/\{[^{}]*"type":"turn.end".*?\}\}?/) || ["the turn did not end"])[0];
  say("a provider that never answers ends the turn, with the reason", /idle timeout/.test(end), `${Date.now() - t} ms, asked again ${(s.match(/"type":"retry.start"/g) || []).length} times; ${end.slice(0, 260)}`);
}
async function silence() {                                         // a model that never says a word by itself, on DeepSeek's own adapter
  const log = () => (fs.existsSync("/tmp/fake-messages.jsonl") ? fs.readFileSync("/tmp/fake-messages.jsonl", "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []), before = log().length;
  const id = await open("azaria"); await j("POST", `/v1/sessions/${id}/model`, { provider: "deepseek-official", model: "deepseek-flash" });
  await j("POST", `/v1/sessions/${id}/messages`, { text: "CASE:silence 15" }); await until(id, /"type":"turn.end"/, 120000);
  const events = (await j("GET", `/v1/sessions/${id}/messages?limit=200`)).events, asked = log().slice(before).filter((a) => a.tools), once = new Set();   // a call is told twice: as written, and as run
  const line = events.filter((e) => e.type === "assistant" || (e.type === "tool.call" && !once.has(e.id) && once.add(e.id))), said = line.filter((e) => e.type === "assistant");
  let run = 0, longest = 0; for (const e of line) longest = Math.max(longest, run = e.type === "assistant" ? 0 : run + 1);
  const about = `${line.map((e) => (e.type === "assistant" ? "W" : "c")).join("")}, ${asked.filter((a) => a.tool_choice?.type === "none").length} of ${asked.length} requests with no tool`;
  say("a model that never speaks is made to, at six commands, and works on", longest === 6 && line.filter((e) => e.type === "tool.call").length === 15, about);
  say("…its words are an update and its answer is not, in one turn", said.length === 3 && said.slice(0, 2).every((e) => e.update && /ONLY-WORDS/.test(e.text)) && !said[2].update && /SILENCE-DONE 15/.test(said[2].text)
    && events.filter((e) => e.type === "turn.end").length === 1, JSON.stringify(said.map((e) => [e.text, !!e.update])));
  say("…and only that step went out with no tool, its tools still declared", asked.every((a) => (a.tool_choice === undefined) === !a.out.none), JSON.stringify(asked.map((a) => a.thinking?.[0]).join("")));
}
const O = `/workspace/office/${Date.now()}`;
const cases = [
  () => change("azaria: a shell change goes through", "azaria", "", `CASE:bash touch ${O}-a1`, `${O}-a1`, false),
  () => change("raphael: a shell change is held", "raphael", "", `CASE:bash touch ${O}-r1`, `${O}-r1`, true),
  () => change("raphael: a file write is held", "raphael", "", `CASE:write ${O}-r2`, `${O}-r2`, true),
  () => change("raphael: a read goes through", "raphael", "", `CASE:bash ls /workspace; touch /tmp/r${process.pid}`, `/tmp/r${process.pid}`, false),
  () => change("plan mode: a shell change is held", "azaria", "/plan", `CASE:bash touch ${O}-p1`, `${O}-p1`, true),
  () => blank(), () => stop(),
  () => answers("a conversation may set itself a goal", "CASE:goal", /TOOL-SAID[^"]*(\\"|[^"])*PARENT-GOAL/),
  // the harness's scheduler is off in this office (cordis.patch.yml, EXU-64); were it on, a helper is refused by name
  () => answers("a conversation has no scheduler", "CASE:schedule", /TOOL-SAID (\\"|[^"])*unknown tool/),
  () => answers("a helper may not set a goal", "CASE:helper goal", /HELPER-SAID (\\"|[^"])*requires a direct human turn/),
  () => answers("a helper may not set a schedule", "CASE:helper schedule", /HELPER-SAID (\\"|[^"])*(unknown tool|subagent_session)/),
  () => apart(),
  () => answers("a helper that failed tells its parent, and why", "CASE:helper fail", /HELPER-SAID (\\"|[^"])*failed before it finished(\\"|[^"])*BENCH-REFUSED/),
  () => fork(), () => quiet(), () => mcp(),
  () => broken("a provider that falls silent in the middle is asked again", "silent"),
  () => broken("a line cut in the middle of an answer is asked again", "cut"),
  () => broken("a tool call cut in the middle never runs", "cutcall", `${O}-c1`),
  () => dumb(), () => undo(), () => actions(), () => silence()];
const pick = process.argv.slice(2).map(Number);                                // `drive.mjs 5` runs one case; none named: all
const r = await Promise.allSettled(cases.filter((_, i) => !pick.length || pick.includes(i)).map((f) => f()));
for (const x of r) if (x.status === "rejected") { bad++; console.log("FAIL", x.reason.message); }
process.exit(bad ? 1 : 0);
