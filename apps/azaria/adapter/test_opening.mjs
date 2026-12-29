// DGO-3143 (msg 3844): a model's first words through Azaria's app — opening.mjs — for the group's relay, which asks
// this door and never a provider. A local server plays the provider (DeepSeek's Anthropic-shaped stream) and another
// plays this door. Run: node test_opening.mjs   (exit 1 on a failed check).
import http from "node:http";
import { createOpening } from "./opening.mjs";

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const listen = (srv) => new Promise((r) => srv.listen(0, "127.0.0.1", () => r(srv.address().port)));

const KEY = "sk-test-0123456789abcdef0123";
const asked = [];                       // what the provider was asked: method, path, headers, body
let answer = "stream";                  // how the provider answers the next POST
const provider = http.createServer((req, res) => {
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", () => {
    const body = Buffer.concat(chunks).toString("utf8");
    asked.push({ method: req.method, path: req.url, key: req.headers["x-api-key"], body: body ? JSON.parse(body) : null });
    if (req.method === "HEAD") { res.writeHead(404); return res.end(); }
    if (req.url === "/user/balance") {
      res.writeHead(answer === "401" ? 401 : 200, { "content-type": "application/json" });
      return res.end(JSON.stringify({ is_available: false, balance_infos: [{ currency: "USD", total_balance: "0.00" }] }));
    }
    if (answer === "402") { res.writeHead(402, { "content-type": "application/json" }); return res.end(JSON.stringify({ error: { message: "Insufficient Balance for sk-****0123" } })); }
    if (answer === "401") { res.writeHead(401, { "content-type": "application/json" }); return res.end(JSON.stringify({ error: { message: "Authentication Fails" } })); }
    res.writeHead(200, { "content-type": "text/event-stream" });
    const ev = (type, data) => res.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...data })}\n\n`);
    ev("message_start", { message: {} });
    ev("ping", {});
    ev("content_block_delta", { delta: { type: "text_delta", text: "שלום" } });
    ev("content_block_delta", { delta: { type: "text_delta", text: ", בודק עכשיו." } });
    ev("message_stop", {});
    res.end();
  });
});
const pport = await listen(provider);

let leased = 0, forgot = 0;
const opening = createOpening({
  secret: async (spec) => { leased += 1; return spec.connection === "deepseek-key" ? KEY : undefined; },
  forget: () => { forgot += 1; },
  request: (opts, cb) => http.request({ ...opts, host: "127.0.0.1", port: pport, agent: undefined }, cb),
});
const readJson = async (req) => { const c = []; for await (const x of req) c.push(x); return c.length ? JSON.parse(Buffer.concat(c).toString("utf8")) : {}; };
const door = http.createServer(async (req, res) => {
  if (!(await opening.handle(req, res, new URL(req.url, "http://x").pathname, readJson))) { res.writeHead(404); res.end(); }
});
const dport = await listen(door);
const call = (method, body, path = "/v1/opening") => new Promise((resolve, reject) => {
  const data = body ? Buffer.from(JSON.stringify(body)) : null;
  const r = http.request({ host: "127.0.0.1", port: dport, path, method,
                           headers: data ? { "content-type": "application/json", "content-length": data.length } : {} }, (res) => {
    const c = [];
    res.on("data", (x) => c.push(x));
    res.on("end", () => resolve({ status: res.statusCode, type: res.headers["content-type"] || "", body: Buffer.concat(c).toString("utf8") }));
  });
  r.on("error", reject);
  r.end(data);
});
const events = (body) => body.split("\n\n").filter(Boolean).map((f) => {
  const kind = /^event: (.*)$/m.exec(f)?.[1], data = /^data: (.*)$/m.exec(f)?.[1];
  return [kind, data ? JSON.parse(data) : null];
});

// 1. which providers open here — and their keys and lines are made ready ahead
const list = await call("GET");
check([list.status, JSON.parse(list.body)], [200, { providers: ["deepseek-official"], balances: ["deepseek-official"] }],
  "GET lists the providers this door opens, and those whose balance it reads");
await new Promise((r) => setTimeout(r, 100));
check([leased > 0, asked.some((a) => a.method === "HEAD")], [true, true], "…and warms them: the key leased, the line opened (a HEAD)");

// 2. the first words, as the model writes them
asked.length = 0;
const got = await call("POST", { provider: "deepseek-official", model: "deepseek-flash", system: "brief", text: "היי" });
check([got.status, /event-stream/.test(got.type)], [200, true], "a provider it opens: a stream");
check(events(got.body), [["delta", { text: "שלום" }], ["delta", { text: ", בודק עכשיו." }], ["end", {}]],
  "its words as deltas, in order, then the end (pings and frames of no text are not passed on)");
const sent = asked.find((a) => a.method === "POST");
check([sent.path, sent.key, sent.body.model, sent.body.stream, sent.body.max_tokens, sent.body.system, sent.body.thinking],
  ["/anthropic/v1/messages", KEY, "deepseek-flash", true, 160, "brief", { type: "disabled" }],
  "the provider is asked with the vault's key, its model, a short opening, and thinking off (its first token is text)");
check(got.body.includes(KEY), false, "the key never leaves toward the caller");

// 3. with no Claude Code app here «claude» has no opening: its session's own words are its first
const claude = await call("POST", { provider: "claude", model: "claude-sonnet-5-5", text: "היי" });
check([claude.status, JSON.parse(claude.body).code], [404, "no-opening"], "a provider with no opening: 404 no-opening");

// 3b. «קלוד קוד» in this office (DGO-2907): listed once it says it opens, its stream handed on, its refusals said
let app = "stream";                     // how that app answers
const toldApp = [];
const withApp = createOpening({ secret: async () => undefined, request: () => ({ on() {}, end() {} }), claude: async (method, b) => {
  if (method === "GET") return Response.json({ providers: app === "out" ? [] : ["claude"], balances: [] });
  toldApp.push(b);
  if (app === "late") return Response.json({ error: "no word in 6 s", code: "timeout" }, { status: 504 });
  if (app === "out") return Response.json({ error: "signed out", code: "no-opening" }, { status: 404 });
  return new Response(":ok\n\nevent: delta\ndata: {\"text\":\"בודק\"}\n\nevent: end\ndata: {}\n\n");
} });
const adoor = http.createServer((req, res) => withApp.handle(req, res, new URL(req.url, "http://x").pathname, readJson));
const aport = await listen(adoor);
const atApp = (method, b) => fetch(`http://127.0.0.1:${aport}/v1/opening`, { method, body: b && JSON.stringify(b) }).then(async (r) => ({ status: r.status, body: await r.text() }));
const listed = async () => { await atApp("GET"); await new Promise((r) => setTimeout(r, 100)); return JSON.parse((await atApp("GET")).body).providers.includes("claude"); };
check(await listed(), true, "«claude» is listed while the app opens for it");
const C = { provider: "claude", model: "claude-opus-5-6", system: "brief", text: "היי", max_tokens: 160 };
const cs = await atApp("POST", C);
check([cs.status, cs.body.includes('{"text":"בודק"}'), cs.body.endsWith("event: end\ndata: {}\n\n")], [200, true, true], "its words are handed on as they came");
check(toldApp[0], C, "…asked on the very model the person chose");
app = "late";
const cl = await atApp("POST", C);
check([cl.status, JSON.parse(cl.body).code], [504, "timeout"], "no word in time: said, with nothing written");
app = "out";
const co = await atApp("POST", C);
check([co.status, JSON.parse(co.body).code, await listed()], [404, "no-opening", false], "signed out: no opening, and no longer listed");
adoor.close();

// 4. a provider that refuses: ITS status in the body, never this door's own (a 401 here is the caller's token)
answer = "402";
const r402 = await call("POST", { provider: "deepseek-official", model: "deepseek-flash", text: "היי" });
const b402 = JSON.parse(r402.body);
check([r402.status, b402.code, b402.status], [502, "provider", 402], "a refusal: 502 «provider», its own status 402 in the body");
check([b402.error.includes("Insufficient Balance"), b402.error.includes("0123")], [true, false], "…its words, the key's masked end taken out");
answer = "401";
const r401 = await call("POST", { provider: "deepseek-official", model: "deepseek-flash", text: "היי" });
check([r401.status, JSON.parse(r401.body).status, forgot], [502, 401, 1], "a 401 from the provider: the lease is forgotten, the next asks the vault");

// 5. no model: refused before the provider is asked
const before = asked.length;
const nomodel = await call("POST", { provider: "deepseek-official", text: "היי" });
check([nomodel.status, asked.length === before], [400, true], "no model: 400, the provider is never asked");

// 6. the provider's balance (DGO-3139), asked here with the same key: its own status and JSON, as it said them
answer = "stream";
const bal = await call("GET", null, "/v1/opening/balance?provider=deepseek-official");
const bdoc = JSON.parse(bal.body);
check([bal.status, bdoc.status, bdoc.balance.balance_infos[0].total_balance], [200, 200, "0.00"], "the balance: its status and JSON passed on");
check(asked.at(-1).path === "/user/balance" && asked.at(-1).key === undefined, true, "…asked with the key as a Bearer, never in a body");
answer = "401";
const bal401 = await call("GET", null, "/v1/opening/balance?provider=deepseek-official");
check([bal401.status, JSON.parse(bal401.body).status, forgot], [200, 401, 2], "a 401 there: said as the provider's, and the lease forgotten");
const nobal = await call("GET", null, "/v1/opening/balance?provider=claude");
check([nobal.status, JSON.parse(nobal.body).code], [404, "no-balance"], "a provider with no balance here: 404 no-balance");

provider.close(); door.close();
if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
process.exit(0);
