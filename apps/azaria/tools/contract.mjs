// contract.mjs — one suite of agent.v1 (context/dgo/agent-contract.md) for every provider: the same questions, asked of
// the live door from inside its own container, so its token never leaves it. It reads only: no session is opened, no
// message goes in, no model is called. `./dgo azaria contract` runs it in each provider that is up (hooks/contract).
//   node contract.mjs [<port>]     → one JSON line {provider, passed, failed: [«what», got], unasked: [«what»]}
import { existsSync, readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const EVENTS = new Set(["turn.start", "turn.end", "step.start", "step.end", "user", "inbox", "reasoning", "assistant", "delta", "attempt.start", "attempt.finish",
  "tool.call", "tool.result", "retry", "retry.start", "approval.asked", "approval.decided", "goal", "title", "given", "error", "end"]);
const NOBODY = "local_00000000-0000-4000-8000-000000000000", NOTHING = "session-00000000-0000-4000-8000-000000000000";

export async function contract(base, token) {
  const failed = [], passed = [], unasked = [];
  const check = (ok, what, got) => { if (ok) passed.push(what); else failed.push([what, String(typeof got === "string" ? got : JSON.stringify(got)).slice(0, 200)]); };
  const ask = async (path, { method = "GET", body, auth = true } = {}) => {
    try {
      const r = await fetch(base + path, { method, signal: AbortSignal.timeout(30000), headers: { ...(auth ? { authorization: `Bearer ${token}` } : {}), ...(body !== undefined ? { "content-type": "application/json" } : {}) },
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
      const text = await r.text();
      let json = null; try { json = JSON.parse(text); } catch { /* not JSON */ }
      return { status: r.status, json, text };
    } catch (e) { return { status: 0, json: null, text: String(e?.message || e) }; }
  };
  const said = (r) => [r.status, r.json ?? r.text];
  const refused = (r, status) => r.status === status && typeof r.json?.error === "string" && typeof r.json?.code === "string";

  // what it is, with no token
  const h = await ask("/v1/health", { auth: false });
  check(h.status === 200 && h.json?.ok === true, "health answers with no token, and is ok", said(h));
  for (const k of ["provider", "version", "harness"]) check(typeof h.json?.[k] === "string" && h.json[k], `health names its ${k}`, h.json?.[k]);
  check(typeof h.json?.stream === "boolean" && Number.isFinite(h.json?.uptime_s), "health says whether it streams, and since when it runs", h.json);
  const l = await ask("/v1/limits", { auth: false }), d = l.json || {};
  check(l.status === 200, "it declares its limits with no token", said(l));
  check((d.concurrency === null || Number.isInteger(d.concurrency)) && ["headless", "steer", "receipts"].every((k) => typeof d[k] === "boolean") && typeof d.first_words === "string", "the declaration has every field, each of its kind", d);
  // who may ask
  check(refused(await ask("/v1/sessions", { auth: false }), 401), "no token: 401, with an error and a code", "not refused so");
  const wrong = await fetch(`${base}/v1/sessions`, { headers: { authorization: "Bearer wrong" }, signal: AbortSignal.timeout(30000) }).then((r) => r.status, (e) => String(e.message));
  check(wrong === 401, "a wrong token: 401", wrong);
  // the list, and one conversation of it
  const list = await ask("/v1/sessions"), rows = list.json?.sessions;
  check(list.status === 200 && Array.isArray(rows), "the list is {sessions: […]}", said(list));
  const odd = (rows || []).find((s) => typeof s.id !== "string" || typeof s.running !== "boolean" || !("title" in s) || !("updated_at" in s));
  check(!odd, "every row has an id, a title, whether it runs, and when it moved", odd && { id: odd.id, running: odd.running, keys: Object.keys(odd) });
  check(new Set((rows || []).map((s) => s.id)).size === (rows || []).length, "no conversation is in the list twice", (rows || []).length);
  const own = (rows || []).find((s) => !s.running && !s.blank && !String(s.id).startsWith("pending-"));
  if (own) {
    const id = encodeURIComponent(own.id), one = await ask(`/v1/sessions/${id}`);
    check(one.status === 200 && one.json?.id === own.id, "a conversation of the list is read by its id", said(one));
    const m = await ask(`/v1/sessions/${id}/messages?limit=5`), ev = m.json?.events;
    check(m.status === 200 && Array.isArray(ev) && typeof m.json?.has_more === "boolean", "its last messages are {events: […], has_more}", said(m));
    const strange = (ev || []).map((e) => e.type).filter((t) => !EVENTS.has(t));
    check(!strange.length, "its events are the contract's words", strange);
    const seqs = (ev || []).map((e) => e.seq).filter(Number.isFinite);
    check(seqs.every((s, i) => !i || s >= seqs[i - 1]), "its events come oldest first", seqs);
  } else unasked.push("reading a conversation (none at rest in the list)");      // said, never counted as held
  // what it refuses, and how: an error a person can read and a code a program can
  for (const id of [NOBODY, NOTHING]) {
    const r = await ask(`/v1/sessions/${id}`);
    if (r.status !== 404 || !refused(r, 404)) check(false, `no such conversation (${id.split("-")[0]}…): 404, with an error and a code`, said(r)); else check(true, `no such conversation (${id.split("-")[0]}…)`);
  }
  const lost = await ask(`/v1/sessions/${NOTHING}/messages`, { method: "POST", body: { text: "x" } });
  check(refused(lost, 404), "a message to no conversation: 404, and it goes nowhere", said(lost));
  const route = await ask("/v1/no-such-route");
  check(refused(route, 404), "no such route: 404, with an error and a code", said(route));
  const models = await ask("/v1/models");
  check(models.status === 200 && models.json && typeof models.json === "object", "it has a catalog of models", said(models));
  return { provider: h.json?.provider || null, passed: passed.length, failed, unasked };
}

if (import.meta.url === pathToFileURL(process.argv[1] || "").href || process.argv[1] === "-" || !process.argv[1]) {
  const f = process.env.AGENT_TOKEN_FILE, token = f && existsSync(f) ? readFileSync(f, "utf8").trim() : "";
  console.log(JSON.stringify(await contract(`http://127.0.0.1:${process.argv[2] || 3091}`, token)));
}
