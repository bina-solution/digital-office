// cli.mjs — the verbs of «עזריה ברגע», inside its container (hooks/cli). Exit 0 done · 1 refused or no answer · 2 a wrong call.
const [verb, ...rest] = process.argv.slice(2), JSON_ = rest.includes("--json"), words = rest.filter((a) => a !== "--json").join(" ").trim();
const get = (path, body) => fetch(`http://127.0.0.1:${process.env.AZARIA_INSTANT_PORT || 8994}${path}`, { headers: { authorization: `Bearer ${process.env.AZARIA_INSTANT_TOKEN || ""}`, "content-type": "application/json" }, ...(body ? { method: "POST", body: JSON.stringify(body) } : {}) });
const he = (o) => (o && typeof o === "object" ? process.env.LANG_ === "en" ? o.en : o.he : o);
const fail = (m, code = 1) => { console.error(`[azaria-instant] ${m}`); process.exit(code); };
const ok = async (r) => { const o = await r.json(); if (!r.ok) fail(o.error || r.status); return o; };
const mb = (n) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.round(n / 1e6)} MB`);
try {
  if (verb === "ask") {
    if (!words) fail("ask <a sentence>", 2);
    const r = await get("/api/ask", { text: words }); if (!r.ok) await ok(r);
    for (const l of (await r.text()).trim().split("\n")) { if (JSON_) { console.log(l); continue; } const e = JSON.parse(l), p = e.plan;
      console.log(`${String(e.ms).padStart(7)} ms  ${e.move ? `moves: ${e.move}` : e.say ? he(e.say) : p ? `${he(p.say || p.ask)}${p.confirm ? "  [after his tap]" : ""}\n            ${p.act} ${JSON.stringify(p.in)} by ${p.by}${p.call ? `\n            ${p.call.method} ${p.call.app}${p.call.path} ${p.call.body ? JSON.stringify(p.call.body) : ""}` : ""}` : `to Azaria (${e.pass}${e.hint ? `, ${e.hint}` : ""})`}`); }
  } else if (verb === "know") {
    if (!words) fail("know <a question>", 2); const o = await ok(await get(`/api/know?q=${encodeURIComponent(words)}`));
    if (JSON_) console.log(JSON.stringify(o)); else { for (const p of o.passages) console.log(`${p.id}${p.head ? ` › ${p.head}` : ""}\n    ${p.text.slice(0, 200)}`); console.log(`${o.passages.length} in ${o.ms} ms`); }
  } else if (verb === "state" || verb === "model") {
    const o = await ok(await (verb === "model" ? get("/api/model", { id: words === "none" ? "" : words }) : get("/api/state"))); if (JSON_) console.log(JSON.stringify(o)); else {
      console.log(`holds ${o.holds.acts} acts, ${o.holds.notes} notes in ${o.holds.passages} passages · ${o.memory_mb} MB · asked ${o.asked}${o.first_ms.middle === null ? "" : ` · first sign ${o.first_ms.middle} ms, nine of ten under ${o.first_ms.nine_of_ten}`}`);
      const e = o.engine; console.log(`the card: ${!e.set ? "no engine" : !e.model ? "no model chosen" : `${e.model}, ${e.warm ? `warm, ${e.took} ms a sentence` : e.slow ? `not used: ${(e.slow / 1000).toFixed(1)} s a sentence here` : e.doing ? `${e.doing.what}${e.doing.of ? ` ${Math.round(e.doing.got / e.doing.of * 100)}%` : ""}` : e.wrong || "not ready"}`}`);
      for (const m of e.models || []) console.log(`  ${m.chosen ? "●" : "○"} ${m.id.padEnd(12)} ${mb(m.bytes).padStart(7)}  ${he(m.note)}${m.why ? ` — ${he(m.why)}` : ""}`); }
  } else fail(`no such verb: ${verb}`, 2);
} catch (e) { fail(e.cause?.code === "ECONNREFUSED" ? "it does not answer yet" : e.message); }
