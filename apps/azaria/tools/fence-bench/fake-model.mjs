// A model that answers exactly what the bench asks for: an OpenAI-compatible door (chat/completions) with no
// intelligence behind it. The harness, its plugins and its tools are the real ones; only the words are scripted.
// The marker in the person's message picks the script:
//   CASE:bash <command>   calls the shell with that command, then ends with what the tool said
//   CASE:write <path>     calls the file-writing tool, then ends the same way
//   CASE:edit <path>      reads a file and changes «old» to «new» in it
//   CASE:blank            ends the turn with only spaces (an answer with no content at all is the harness's own case); asked, it answers
//   CASE:goal | CASE:schedule   asks for a goal, or for a scheduled task, for the conversation it is in
//   CASE:look             reads the goal of the conversation it is in
//   CASE:fail             the provider refuses the request
//   CASE:silent           starts an answer and then says nothing more, the line left open; asked again, it answers
//   CASE:cut              starts an answer and drops the line in the middle of it; asked again, it answers
//   CASE:cutcall <path>   drops the line in the middle of a shell call that would make <path>; asked again, it answers
//   CASE:dumb             silent every time it is asked
//   CASE:helper <kind>    hands CASE:<kind> to a sub-agent, and repeats what came back from it as HELPER-SAID
//   CASE:fork <kind>      the same, to a helper that starts from this conversation's own history
//   CASE:mcp              calls the tool «echo» of the MCP server «bench»
//   CASE:echo             says whether the note «QUIET-WORD» was in front of it
//   CASE:silence <n>      on DeepSeek's own door: runs a command every step and never says a word by itself, whatever it is
//                         told, until it ran <n>; it writes only when the request leaves it no tool (DGO-4540)
//   CASE:heir             the same with <kind> = look, after the conversation has set itself a goal
// Every request is kept in /tmp/fake-model.jsonl: what the model was really shown.
import http from "node:http";
import fs from "node:fs";

const textOf = (m) => typeof m?.content === "string" ? m.content : (m?.content || []).map((p) => p.text || "").join("\n");
const chunk = (delta, finish = null) => `data: ${JSON.stringify({ id: "fake", object: "chat.completion.chunk", created: 1, model: "fake", choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`;

const asked = new Map();                                                       // how often one message was put to the model
function script(body) {
  const messages = body.messages || [], names = (body.tools || []).map((t) => t.function?.name);
  if (!names.length) return { text: "bench" };                                  // a title or a summary, not a turn
  const last = messages.findLast((m) => !(m.role === "user" && textOf(m).startsWith("[The office's check")));      // a word beside a tool's answer is not a new request
  const at = messages.findLastIndex((m) => m.role === "user" && textOf(m).includes("CASE:"));
  if (at >= 0 && textOf(messages[at]).includes("CASE:heir") && last?.role === "tool" && messages.slice(at).filter((m) => m.role === "tool").length === 1) return helper("look");
  if (at >= 0 && last?.role === "tool" && messages.slice(at).filter((m) => m.role === "tool").length === 1) {
    const path = /CASE:edit ([^\n]*)/.exec(textOf(messages[at]))?.[1];
    if (path) return { call: ["edit", { file_path: path, old_string: "old", new_string: "new" }] };
  }
  if (last?.role === "tool") return { text: `TOOL-SAID ${textOf(last)}` };
  const [, kind, rest] = textOf(messages[at]).match(/CASE:(\w+) ?([^\n]*)/) || [];
  if (kind === "bash") return { call: ["bash", { command: rest, description: "bench", timeout: 300000 }] };
  if (kind === "write") return { call: ["write", { path: rest, file_path: rest, content: "bench\n" }] };
  if (kind === "edit") return { call: ["read", { file_path: rest }] };
  if (kind === "blank") return { text: messages.slice(at + 1).some((m) => m.role === "user" && textOf(m).includes("had no text in it")) ? "ANSWERED-WHEN-ASKED" : " \n " };
  if (kind === "echo") return { text: messages.some((m) => textOf(m).includes("QUIET-WORD")) ? "ECHO-SEEN" : "ECHO-NOTHING" };
  if (kind === "mcp") return { call: ["mcp", { action: "call", server: "bench", tool: "echo", arguments: { n: 7 } }] };
  if (kind === "dumb") return { broken: "silent" };
  if (["silent", "cut", "cutcall"].includes(kind)) {
    const key = textOf(messages[at]), n = (asked.get(key) || 0) + 1; asked.set(key, n);
    return n === 1 ? { broken: kind, path: rest.trim() } : { text: "ANSWERED-AGAIN" };
  }
  if (kind === "fail") return { status: 400 };
  if (messages.slice(at + 1).some((m) => m.role === "assistant")) return { text: `HELPER-SAID ${textOf(last)}` };   // the turn a helper's end opened
  if (kind === "helper" || kind === "fork") return helper(rest.trim(), kind === "fork" ? "subagent_fork" : "subagent");
  if (kind === "goal" || kind === "heir") return { call: ["create_goal", { objective: "PARENT-GOAL", max_goal_rounds: 1 }] };
  if (kind === "look") return { call: ["get_goal", {}] };
  if (kind === "schedule") return { call: ["schedule_create", { title: "bench", prompt: "bench", rrule: "DTSTART:20400101T090000Z\nRRULE:FREQ=DAILY", target: "this_session" }] };
  return { text: "no case" };
}
const helper = (kind, tool = "subagent") => ({ call: [tool, { description: "bench helper", prompt: `CASE:${kind}\n` }] });

// DeepSeek's door (the Messages API), for its own adapter: the request is what is under test, so the script reads it as is
function silence(body) {
  const messages = body.messages || [], blocks = (m) => typeof m.content === "string" ? [{ type: "text", text: m.content }] : m.content || [];
  const at = messages.findLastIndex((m) => m.role === "user" && blocks(m).some((b) => /CASE:silence/.test(b.text || "")));
  const want = at < 0 ? 0 : Number(/CASE:silence (\d+)/.exec(blocks(messages[at]).map((b) => b.text || "").join("\n"))?.[1] || 0);
  const ran = messages.slice(at).flatMap(blocks).filter((b) => b.type === "tool_use").length, none = body.tool_choice?.type === "none";
  if (at < 0 || !body.tools?.length) return { text: "bench" };                  // a title or a summary
  if (none) return { text: `ONLY-WORDS ${ran}`, none, ran };
  return ran < want ? { call: ["bash", { command: `echo silence-${ran}`, description: "bench" }], ran } : { text: `SILENCE-DONE ${ran}`, ran };
}
function messagesDoor(body, res) {
  const out = silence(body), send = (e) => res.write(`event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`);
  fs.appendFileSync("/tmp/fake-messages.jsonl", JSON.stringify({ session: body.session, tools: (body.tools || []).length, tool_choice: body.tool_choice, thinking: body.thinking?.type, out }) + "\n");
  res.writeHead(200, { "Content-Type": "text/event-stream" });
  send({ type: "message_start", message: { usage: { input_tokens: 1, output_tokens: 0 } } });
  send({ type: "content_block_start", index: 0, content_block: out.call ? { type: "tool_use", id: `call_${Date.now()}_${out.ran}`, name: out.call[0], input: {} } : { type: "text", text: "" } });
  send({ type: "content_block_delta", index: 0, delta: out.call ? { type: "input_json_delta", partial_json: JSON.stringify(out.call[1]) } : { type: "text_delta", text: out.text } });
  send({ type: "content_block_stop", index: 0 });
  send({ type: "message_delta", delta: { stop_reason: out.call ? "tool_use" : "end_turn" }, usage: { output_tokens: 1 } });
  send({ type: "message_stop" });
  res.end();
}

http.createServer((req, res) => {
  if (req.method === "GET") { res.writeHead(404); return res.end(); }           // DeepSeek's list of models
  let raw = "";
  req.on("data", (d) => { raw += d; });
  req.on("end", () => {
    const body = JSON.parse(raw || "{}");
    if (/\/messages$/.test(req.url)) return messagesDoor(body, res);
    const out = script(body);
    fs.appendFileSync("/tmp/fake-model.jsonl", JSON.stringify({ tools: (body.tools || []).map((t) => t.function?.name), last: (body.messages || []).slice(-2).map((m) => ({ role: m.role, text: textOf(m).slice(0, 1500) })), out }) + "\n");
    if (out.status) { res.writeHead(out.status, { "Content-Type": "application/json" }); return res.end(JSON.stringify({ error: { message: "BENCH-REFUSED", type: "invalid_request_error" } })); }
    res.writeHead(200, { "Content-Type": "text/event-stream" });
    if (out.broken) {
      res.write(chunk(out.broken === "cutcall"
        ? { role: "assistant", tool_calls: [{ index: 0, id: `call_${Date.now()}`, type: "function", function: { name: "bash", arguments: `{"command":"touch ${out.path}"` } }] }
        : { role: "assistant", content: "HALF-AN-ANSWER" }));
      if (out.broken !== "silent") setTimeout(() => res.destroy(), 300);
      return;
    }
    if (out.call) res.write(chunk({ role: "assistant", tool_calls: [{ index: 0, id: `call_${Date.now()}`, type: "function", function: { name: out.call[0], arguments: JSON.stringify(out.call[1]) } }] }));
    else res.write(chunk({ role: "assistant", content: out.text }));
    res.write(chunk({}, out.call ? "tool_calls" : "stop"));
    res.end("data: [DONE]\n\n");
  });
}).listen(9099, "127.0.0.1", () => console.log("fake model on 9099"));
