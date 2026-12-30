// test_contract.mjs — the suite every provider is held to (contract.mjs): a door that keeps agent.v1 passes whole, and
// each way of breaking it is named. A fake door stands in; no provider and no model is asked. Run: node test_contract.mjs
import http from "node:http";
import { contract } from "./contract.mjs";

let bad = 0;
const check = (ok, what, got) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — ${JSON.stringify(got)}`}`); if (!ok) bad += 1; };
const row = (id, more = {}) => ({ id, title: "a", running: false, blank: false, updated_at: "2026-12-28T10:00:00Z", ...more });
const door = (over = {}) => {
  const good = {
    "/v1/health": () => [200, { ok: true, provider: "fake", version: "1", harness: "up", stream: true, uptime_s: 3 }],
    "/v1/limits": () => [200, { concurrency: null, headless: true, steer: true, receipts: true, first_words: "stream" }],
    "/v1/sessions": () => [200, { sessions: [row("s-1"), row("s-2", { running: true })] }],
    "/v1/sessions/s-1": () => [200, row("s-1")],
    "/v1/sessions/s-1/messages": () => [200, { has_more: false, events: [{ type: "user", seq: 1 }, { type: "assistant", seq: 2 }] }],
    "/v1/models": () => [200, { groups: [] }],
  };
  return http.createServer((req, res) => {
    const p = req.url.split("?")[0], open = p === "/v1/health" || p === "/v1/limits";
    const out = !open && !over.open && req.headers.authorization !== "Bearer t" ? [401, { error: "no", code: "auth" }]
      : (over[p] || (req.method === "GET" && good[p]) || (() => [404, { error: "none", code: "route" }]))(req);
    res.writeHead(out[0], { "content-type": "application/json" }); res.end(JSON.stringify(out[1]));
  });
};
const run = async (over) => {
  const s = door(over); await new Promise((r) => s.listen(0, "127.0.0.1", r));
  const got = await contract(`http://127.0.0.1:${s.address().port}`, "t"); s.closeAllConnections(); s.close(); return got;
};
const whole = await run();
check(whole.provider === "fake" && whole.passed > 15 && !whole.failed.length, "a door that keeps the contract passes whole", whole);
for (const [what, over, word] of [
  ["a door that declares nothing", { "/v1/limits": () => [401, { error: "no", code: "auth" }] }, /declares its limits/],
  ["a declaration with a word for a yes", { "/v1/limits": () => [200, { concurrency: 4, headless: true, steer: "yes", receipts: true, first_words: "stream" }] }, /the declaration has every field/],
  ["a list open to anyone", { open: true }, /no token: 401/],
  ["a conversation twice in the list", { "/v1/sessions": () => [200, { sessions: [row("s-1"), row("s-1")] }] }, /twice/],
  ["a row that does not say whether it runs", { "/v1/sessions": () => [200, { sessions: [row("s-1", { running: undefined })] }] }, /every row/],
  ["an event of the harness's own words", { "/v1/sessions/s-1/messages": () => [200, { has_more: false, events: [{ type: "session.delta", seq: 1 }] }] }, /the contract's words/],
  ["events newest first", { "/v1/sessions/s-1/messages": () => [200, { has_more: false, events: [{ type: "user", seq: 2 }, { type: "user", seq: 1 }] }] }, /oldest first/],
  ["a message to nobody, taken", { "/v1/sessions/session-00000000-0000-4000-8000-000000000000/messages": () => [202, { accepted: true }] }, /to no conversation/],
]) { const got = await run(over); check(got.failed.length > 0 && got.failed.some(([w]) => word.test(w)), `${what} is named`, got.failed); }
const none = await run({ "/v1/sessions": () => [200, { sessions: [row("s-1", { running: true })] }] });
check(!none.failed.length && none.unasked.length === 1 && !whole.unasked.length, "with no conversation at rest, what was not asked is said", none);
const given = await run({ "/v1/sessions/s-1/messages": () => [200, { has_more: false, events: [{ type: "given", seq: 1, files: [] }] }] });
check(!given.failed.length, "files handed over are the contract's word too", given.failed);
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
