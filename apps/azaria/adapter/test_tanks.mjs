// What is left at every provider (tanks.mjs, msg 9469). node adapter/test_tanks.mjs
import assert from "node:assert/strict";
import { createTanks, dollars, planTanks, TANKS } from "./tanks.mjs";

const NOW = Date.parse("2026-12-30T00:00:00Z"), week = { status: "allowed_warning", resets_at: "2027-01-02T18:00:00Z", utilization: 0.95 };
assert.deepEqual(planTanks({ seven_day: week, five_hour: { status: "allowed", resets_at: "2026-12-29T14:40:00Z", utilization: null } }, NOW).map((t) => [t.k, t.in, t.of, t.left]), [["week", 5, 100, true], ["hours", 100, 100, true]], "a window that was reset is whole again");
assert.equal(planTanks({ five_hour: { status: "allowed", resets_at: "2026-12-30T04:00:00Z", utilization: null } }, NOW)[0].in, null, "a window with no number is not one");
assert.equal(planTanks({ seven_day: { status: "rejected", resets_at: "2027-01-02T18:00:00Z" } }, NOW)[0].in, 0); assert.deepEqual(planTanks({}, NOW), []);
assert.equal(dollars({ balance_infos: [{ currency: "USD", total_balance: "-0.00" }] }), 0); assert.equal(dollars({ balance_infos: [{ currency: "USD", total_balance: "7.5" }] }), 7.5); assert.equal(dollars({}), null); assert.equal(dollars(null), null);

let asked = 0, now = NOW, usd = "12.00"; const make = (over = {}) => createTanks({ clock: () => now, catalog: async () => { asked++; return { routableProviders: ["deepseek-official", "google-gemini", "dgo-ollama-examplen", "dgo-ollama-portable-ubuntu"], refusingProviders: ["glm"] }; },
  balances: ["deepseek-official"], balance: async () => ({ status: 200, balance: { balance_infos: [{ currency: "USD", total_balance: usd }] } }), plans: async () => [{ id: "claude-code", name: "Claude Max", plan: { seven_day: week } }], ...over });
const t = make(), by = (r) => Object.fromEntries(r.tanks.map((g) => [g.id, g])); let g = by(await t.tanks());
assert.deepEqual(Object.keys(g), ["plan-claude-code", "credit-deepseek-official", "credit-google-gemini", "credit-glm", "local-models"], "every provider once, and the models of our own computers together");
assert.deepEqual([g["plan-claude-code"].s, g["plan-claude-code"].holds[0].in], ["look", 5]); assert.deepEqual([g["credit-deepseek-official"].holds[0].in, g["credit-deepseek-official"].holds[0].of], [12, 12]);
assert.deepEqual([g["credit-google-gemini"].s, g["credit-google-gemini"].holds[0].in, g["credit-google-gemini"].holds[0].of], ["quiet", null, 100], "one that does not say is said to be so"); assert.equal(g["credit-glm"].holds[0].in, 0); assert.deepEqual([g["local-models"].holds[0].of, g["local-models"].holds[0].in], [null, null]);
await t.tanks(); assert.equal(asked, 1, "kept for two minutes"); now += 121000; usd = "3.00"; await t.tanks(); await new Promise((r) => setTimeout(r, 5)); g = by(await t.tanks()); assert.deepEqual([g["credit-deepseek-official"].holds[0].in, g["credit-deepseek-official"].holds[0].of], [3, 12], "of the most there was");
const bad = by(await make({ plans: async () => { throw new Error("x"); }, balance: async () => { throw new Error("key sk-1"); } }).tanks()); assert.equal(bad["credit-deepseek-official"].holds[0].in, null); assert.ok(!JSON.stringify(bad).includes("sk-"), "nothing of a failure is said outside");
assert.deepEqual(t.world(), { schema: "world.v1", tanks: TANKS }); console.log("tanks: ok");
