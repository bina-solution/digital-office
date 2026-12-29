// DGO-3502 (the owner, msg 4981): sending messages in the middle of a working conversation in Azaria — both
// «הפרעה» (a steer into the running turn) and «לתור» (the queue). This test holds the door's half: a message with
// `mode: "steer"` reaches the harness as session/prompt with mode steer; a plain one stays queue; the list carries
// the harness inbox as `queue_items`; a queued message can be steered now or removed through session/updateQueue;
// a steered message for a Claude conversation is refused (a Claude app has no mid-turn steering).
// Run: node test_queue_steer.mjs
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";          // no Claude app here
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi } = await import("./ui.mjs");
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

console.log(failed ? `FAIL: ${failed} check(s)` : "PASS");
process.exit(failed ? 1 : 0);
