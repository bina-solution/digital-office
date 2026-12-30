// DGO-3502 (the owner, msg 4981): sending messages in the middle of a working conversation in Azaria — both
// «הפרעה» (a steer into the running turn) and «לתור» (the queue). This test holds the door's half: a message with
// `mode: "steer"` reaches the harness as session/prompt with mode steer; a plain one stays queue; the list carries
// the harness inbox as `queue_items`; a queued message can be steered now or removed through session/updateQueue;
// a steered message for a conversation of the Claude desktop app is refused; «קלוד קוד» takes one, and says what waits in
// its conversations, which goes now or comes back as Azaria's own does (DGO-4616).
// Run: node test_queue_steer.mjs
import { readFileSync } from "node:fs";
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";          // no Claude app here
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi, withFiles } = await import("./ui.mjs");
// The Claude apps of this test: one, at an address nothing answers, with a token of its own. Without them the door asks
// the apps of the machine it runs on («קלוד קוד» at its fixed address, DGO-4336): a `docker exec` for the live token, and
// the live conversations in the list this test reads.
const NO_CLAUDE = {
  claudeApps: () => [{ id: "bina-claude", key: "", title: null, kind: "desktop", api: "http://127.0.0.1:9", container: "none", declared: null }],
  claudeToken: async () => "tok",
};

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

const SID = "session-11111111-1111-1111-1111-111111111111";
const rows = [{
  id: SID, title: "שיחה בעבודה", running: true, updated_at: "2026-12-15T11:30:00Z", queue: 1,
  queue_items: [{ id: "item-1", placement: "queued", text: "מה קורה עם המשימה?", files: 0 }],
}];
const calls = [];
const rpc = async (method, args) => {
  calls.push([method, args]);
  if (method === "session/prompt") return { accepted: true };
  if (method === "session/updateQueue") return { accepted: true };
  if (method === "session/updateQueue-fail") throw Object.assign(new Error("gone"), { code: "session/queue-item-not-found" });
  return { groups: [] };
};
const handle = createUi({ listSessions: async () => rows, snapshotEvents: async () => [], prompt: async () => {},
                          rpc, refreshList: () => {}, office: "/tmp", ...NO_CLAUDE });

async function call(method, p, body) {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {},
                headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body !== undefined ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; } };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await handle(req, res, u.pathname, u.searchParams);
  let data = null;
  try { data = JSON.parse(res.text); } catch { /* not JSON */ }
  return { status: res.status, data };
}
const lastPrompt = () => calls.filter(([m]) => m === "session/prompt").slice(-1)[0];

// the list carries the harness queue for the screen's queue dock
const list = await call("GET", "/ui/sessions");
check(list.data.sessions.map((s) => [s.id, s.queue_items]),
  [[SID, [{ id: "item-1", placement: "queued", text: "מה קורה עם המשימה?", files: 0 }]]],
  "the road's list carries the harness inbox as queue_items");

// a plain message while working stays in the queue (mode queue — the harness's followup)
calls.length = 0;
const queued = await call("POST", `/ui/sessions/${SID}/messages`, { text: "תור", tz: "Asia/Jerusalem" });
check([queued.status, queued.data.mode, lastPrompt()[0], lastPrompt()[1].request.mode], [202, "queue", "session/prompt", "queue"],
  "a message while working goes to the queue: session/prompt mode queue");

// «הפרעה»: the same message with mode steer enters the running turn at its next step
calls.length = 0;
const steered = await call("POST", `/ui/sessions/${SID}/messages`, { text: "עכשיו", mode: "steer", tz: "Asia/Jerusalem" });
check([steered.status, steered.data.mode, lastPrompt()[1].request.mode, lastPrompt()[1].request.content[0].text],
  [202, "steer", "steer", "עכשיו"], "«הפרעה» sends the message into the running turn: session/prompt mode steer");

// «המשך מאיפה שנעצר» (DGO-3360, r24): the failed turn goes on as it was — no message of the person's is made up for it
calls.length = 0;
const again = await call("POST", `/ui/sessions/${SID}/retry`, {});
check([again.status, calls.map(([m]) => m), lastPrompt()[1].request.sessionId, lastPrompt()[1].request.content],
  [202, ["session/prompt"], SID, []], "going on from where it stopped sends no words of its own");
calls.length = 0;
const claudeAgain = await call("POST", "/ui/sessions/local_11111111-1111-1111-1111-111111111111/retry", {});
check([claudeAgain.status, calls.length], [501, 0], "…and is refused, in words, where the engine cannot");

// the queue dock's two actions, through session/updateQueue
calls.length = 0;
const steerQ = await call("POST", `/ui/sessions/${SID}/queue`, { item_id: "item-1", action: "steer" });
check([steerQ.status, calls[0][0], calls[0][1].request.sessionId, calls[0][1].request.itemId, calls[0][1].request.action],
  [202, "session/updateQueue", SID, "item-1", { kind: "steer" }], "«עכשיו» on a queued message steers it: session/updateQueue steer");
calls.length = 0;
const removeQ = await call("POST", `/ui/sessions/${SID}/queue`, { item_id: "item-1", action: "remove" });
check([removeQ.status, calls[0][1].request.action], [202, { kind: "remove" }], "«הסרה» takes it out of the queue");

// a bad action is refused and asks the harness nothing
calls.length = 0;
const bad = await call("POST", `/ui/sessions/${SID}/queue`, { item_id: "item-1", action: "explode" });
check([bad.status, calls.length], [400, 0], "an unknown queue action is refused, nothing sent");

// the name the screen gives a message goes to the harness, and only a name
calls.length = 0;
await call("POST", `/ui/sessions/${SID}/messages`, { text: "שם", rid: "0123456789abcdef-01" });
check(lastPrompt()[1].request.requestId, "0123456789abcdef-01", "a message goes under the name its screen gave it");
await call("POST", `/ui/sessions/${SID}/messages`, { text: "שם", rid: "no spaces, please" });
check(/^[0-9a-f-]{36}$/.test(lastPrompt()[1].request.requestId), true, "…and under one of the door's own when that is no name");

// the queue sent on when nothing runs (a stop, a failed run): one message wakes the harness, and is taken back out
{
  let inbox = [{ id: "item-1", rpcId: "r1", placement: "queued" }]; const did = [];
  const wake = createUi({ listSessions: async () => rows, snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {}, office: "/tmp", ...NO_CLAUDE, waitingIn: () => inbox,
    rpc: async (method, a) => {
      did.push([method, a.request.mode || a.request.action.kind, a.request.itemId || null]);
      if (method === "session/prompt") setTimeout(() => { inbox = [{ id: "wake", rpcId: a.request.requestId, placement: "queued" }]; }, 80);     // the run it starts took item-1
      else inbox = inbox.filter((x) => x.id !== a.request.itemId);
      return { accepted: true };
    } });
  const r = await callOn(wake, "POST", `/ui/sessions/${SID}/queue`, { item_id: "item-1", action: "go" });
  check([r.status, did, inbox], [202, [["session/prompt", "queue", null], ["session/updateQueue", "remove", "wake"]], []], "«שליחה»: the harness is woken, and what woke it is out of the queue again");
  did.length = 0; const no = await callOn(wake, "POST", `/ui/sessions/${SID}/queue`, { item_id: "item-1", action: "go" });
  check([no.status, did], [409, []], "nothing waits any more: nothing is sent");
}

// a queued message that is already gone: the door's own Hebrew words
const goneUi = createUi({ listSessions: async () => rows, snapshotEvents: async () => [], prompt: async () => {},
  rpc: async (method) => { if (method === "session/updateQueue") throw Object.assign(new Error("x"), { code: "session/queue-item-not-found" }); return {}; },
  refreshList: () => {}, office: "/tmp", ...NO_CLAUDE });
async function callOn(h, method, p, body) {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {},
                headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body !== undefined ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; } };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await h(req, res, u.pathname, u.searchParams);
  let data = null; try { data = JSON.parse(res.text); } catch { /* not JSON */ }
  return { status: res.status, data };
}
const gone = await callOn(goneUi, "POST", `/ui/sessions/${SID}/queue`, { item_id: "item-1", action: "steer" });
check([gone.status, /כבר לא בתור/.test(gone.data.error || "")], [409, true], "a queue item that already left says so in Hebrew (409)");

// a Claude conversation has no mid-turn steering: refused before anything is handed to the app
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";
const claudeSend = await call("POST", "/ui/sessions/local_one-old/messages", { text: "x", mode: "steer" });
check([claudeSend.status, claudeSend.data.error], [400, "הפרעה היא רק בשיחה של עזריה — בקלוד אפשר להוסיף לתור ולעצור."],
  "steer on a Claude conversation is refused in the door's own words");

// «קלוד קוד» (DGO-4616): the same strip, the same two acts, through its own door
{
  const { createServer } = await import("node:http");
  const id = "local_22222222-2222-2222-2222-222222222222", rid = "0123456789abcdef0123", said = [];
  let items = [{ id: "u-1", rid, placement: "queued", text: withFiles("ועוד דבר", [".claude/uploads/bina-door/x/0a1b2c3d-דף.pdf"]), source: "user" }];
  const door = createServer(async (req, res) => {
    let body = ""; for await (const c of req) body += c;
    const send = (status, o) => { res.writeHead(status, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
    if (req.method === "GET" && req.url.startsWith("/v1/sessions")) return send(200, { sessions: [{ id, title: "x", running: true, updated_at: new Date().toISOString(), queue: items.length, queue_items: items }] });
    said.push([req.method, req.url, body && JSON.parse(body)]);
    if (/\/queue\//.test(req.url)) { if (!items.length) return send(409, { error: "x", code: "not-waiting" }); items = []; return send(202, { id }); }
    return send(202, { accepted: true });
  });
  await new Promise((r) => door.listen(0, "127.0.0.1", r));
  const app = { id: "claude-code", key: "claude-code", title: null, kind: "code", api: `http://127.0.0.1:${door.address().port}`, container: "none", declared: null };
  const h = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc: async () => ({}), refreshList: () => {}, office: "/tmp",
                       claudeApps: () => [app], claudeToken: async () => "tok" });
  let row;
  for (let i = 0; i < 40 && !(row && row.can_queue); i += 1) { row = ((await callOn(h, "GET", "/ui/sessions")).data?.sessions || []).find((x) => x.id === id); await new Promise((r) => setTimeout(r, 100)); }
  check([row?.can_queue, row?.queue, row?.queue_items], [true, 1, [{ id: "u-1", rid, placement: "queued", text: "ועוד דבר", files: 1 }]], "what waits in a conversation of «קלוד קוד» is in its row, in his words");
  const sent = await callOn(h, "POST", `/ui/sessions/${id}/messages`, { text: "עכשיו", mode: "steer", rid, app: "claude-code" });
  for (let i = 0; i < 40 && !said.length; i += 1) await new Promise((r) => setTimeout(r, 50));
  check([sent.status, said[0]?.[1], said[0]?.[2]?.steer, said[0]?.[2]?.rid], [202, `/v1/sessions/${id}/messages`, true, rid], "a message for now goes in as one, under its name");
  const back = await callOn(h, "POST", `/ui/sessions/${id}/queue`, { item_id: "u-1", action: "steer", app: "claude-code" });
  check([back.status, said.at(-1).slice(1)], [202, [`/v1/sessions/${id}/queue/u-1`, { action: "steer" }]], "one that waits goes in now");
  const late = await callOn(h, "POST", `/ui/sessions/${id}/queue`, { item_id: "u-1", action: "remove", app: "claude-code" });
  check([late.status, /כבר לא בתור/.test(late.data.error || "")], [409, true], "…and one that was read already says so");
  door.close(); door.closeAllConnections?.();
}

// what the door declares (GET /v1/limits, no token): the board of Azaria and every caller read it there, never by failing
{
  const src = readFileSync(new URL("./server.mjs", import.meta.url), "utf8"), at = src.indexOf('p === "/v1/limits"'), gate = src.indexOf("if (!authorized(req))");
  check([at > 0 && at < gate, /p === "\/v1\/limits"\) return \[200, \{[^}]*steer: true/.test(src)], [true, true], "the door declares steer, before its token is asked");
}

console.log(failed ? `FAIL: ${failed} check(s)` : "PASS");
process.exit(failed ? 1 : 0);
