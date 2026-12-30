// test_first.mjs — the part that writes only the first words (first.mjs, DGO-2907). node --test adapter/test/
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { Fail } from "../claude.mjs";
import { createFirst } from "../first.mjs";

async function up(ask, token = "T") {
  const s = http.createServer(createFirst({ token: () => token, opening: { list: () => ({ providers: ["claude"], balances: [] }), ask } }));
  await new Promise((r) => s.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${s.address().port}`;
  const go = (p, o = {}) => fetch(url + p, { ...o, headers: { authorization: "Bearer T", ...o.headers } });
  return { go, post: (b) => go("/v1/opening", { method: "POST", body: JSON.stringify(b) }), stop: () => { s.closeAllConnections(); s.close(); } };
}

test("its health is open, everything else needs the app's token", async () => {
  const a = await up(async () => {}), b = await up(async () => {}, "");
  try {
    assert.deepEqual(await (await a.go("/healthz", { headers: { authorization: "" } })).json(), { ok: true });
    assert.equal((await a.go("/v1/opening", { headers: { authorization: "Bearer X" } })).status, 401);
    assert.equal((await b.go("/v1/opening", { headers: { authorization: "Bearer " } })).status, 401, "no token written yet: nobody passes");
    assert.deepEqual(await (await a.go("/v1/opening")).json(), { providers: ["claude"], balances: [] });
    assert.equal((await a.go("/v1/sessions")).status, 404, "it opens no session");
  } finally { a.stop(); b.stop(); }
});

test("the words are streamed as the app's own door streams them", async () => {
  const a = await up(async (b, say) => { say(b.text); say("!"); });
  try {
    const r = await a.post({ text: "שלום" });
    assert.match(r.headers.get("content-type"), /event-stream/);
    assert.equal(await r.text(), 'event: delta\ndata: {"text":"שלום"}\n\nevent: delta\ndata: {"text":"!"}\n\nevent: end\ndata: {}\n\n');
  } finally { a.stop(); }
});

test("a refusal before a word has its own status; after one it is an error in the stream", async () => {
  const a = await up((b, say) => { if (b.early) throw new Fail(404, "no-opening", "signed out"); say("x"); return Promise.reject(new Fail(504, "timeout", "late")); });
  try {
    const r = await a.post({ early: 1 });
    assert.deepEqual([r.status, (await r.json()).code], [404, "no-opening"]);
    assert.match(await (await a.post({})).text(), /event: delta[\s\S]*event: error\ndata: \{"message":"late"\}/);
    assert.equal((await a.go("/v1/opening", { method: "POST", body: "{" })).status, 400);
  } finally { a.stop(); }
});
