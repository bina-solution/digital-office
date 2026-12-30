// family.mjs — what a conversation cost WITH the helpers it opened (DGO-4608, «עזריה מושלם» r08).
//
// The cost-meter prices each session from its own log, and a sub-agent is a session of its own: a conversation that sent
// three helpers to read a diff showed only its own words' price (measured 2026-12-28: 179 helpers, under 35 conversations).
// Here a conversation's `cost` is its whole family's: its own, its helpers', and theirs. A fork (an edited message opens
// one) has a parent too and is no helper: only a session whose origin is «subagent» joins. A helper's own row keeps its
// own price, so a sum over ALL rows counts it twice: sum `cost.own` there.
import { money } from "../plugins/cost-meter/lib/pricing.js";

const usdOf = (c) => (c && Number.isFinite(c.usd) && c.usd > 0 ? c.usd : 0);

/** rows: [{id, cost, helper_of}] → the same rows, `cost` of the family wherever a helper cost something. */
export function withHelpers(rows) {
  const kids = new Map(), byId = new Map();
  for (const r of rows) {
    byId.set(r.id, r);
    if (r.helper_of) { const l = kids.get(r.helper_of); if (l) l.push(r); else kids.set(r.helper_of, [r]); }
  }
  // everyone under it, each once: a record that names itself its own ancestor ends here too
  const under = (id) => {
    const seen = new Set([id]), out = [], todo = [id];
    while (todo.length) for (const k of kids.get(todo.pop()) || []) if (!seen.has(k.id)) { seen.add(k.id); out.push(k); todo.push(k.id); }
    return out;
  };
  return rows.map((r) => {
    const all = kids.has(r.id) ? under(r.id) : [], paid = all.filter((k) => usdOf(k.cost));
    if (!paid.length) return r;
    const own = usdOf(r.cost), theirs = paid.reduce((n, k) => n + usdOf(k.cost), 0), base = r.cost || paid[0].cost;
    const say = (usd) => { const m = money(usd, { currency: base.currency, usdRate: base.rate }); return { usd, amount: m.amount, text: m.text }; };
    return { ...r, cost: { ...(r.cost || { currency: base.currency, rate: base.rate }), ...say(own + theirs), own: say(own), helpers: { count: all.length, ...say(theirs) } } };
  });
}
