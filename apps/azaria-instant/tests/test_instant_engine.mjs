// test_instant_engine.mjs — the model on the card: fetched once, checked, warmed, changed, and never waited for (DGO-4571).
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createEngine } from "../brain/engine.mjs";

let bad = 0; const check = (what, ok, saw = "") => { if (!ok) { bad++; console.log("✗", what, saw); } else console.log("ok", what); };
const file = Buffer.from("the weights".repeat(50)), sha = createHash("sha256").update(file).digest("hex"), dir = mkdtempSync(join(tmpdir(), "instant-"));
const M = (id, more = {}) => ({ id, name: id, maker: "x", runs: true, bytes: file.length, url: `http://maker/${id}`, sha256: sha, note: { he: "", en: "" }, ...more });
const models = [M("a"), M("b"), M("forged", { sha256: "0".repeat(64) }), M("huge", { bytes: 1e12 }), M("other", { runs: false, why: { he: "אין מנוע", en: "no engine" } })];
const status = {}; const calls = []; let fetched = 0;
let down = false, clock = 0, each = 100; const J = (o, s = 200) => new Response(JSON.stringify(o), { status: s });
async function net(url, o = {}) {
  if (url.startsWith("http://maker/")) { fetched++; const from = +((/bytes=(\d+)-/.exec((o.headers || {}).range || "") || [])[1] || 0); calls.push(`fetch ${from}`); return new Response(file.subarray(from), { status: from ? 206 : 200 }); }
  if (down) throw new TypeError("fetch failed"); const path = url.slice("http://engine".length), b = o.body ? JSON.parse(o.body) : null; calls.push(path + (b && b.model ? ` ${b.model}` : ""));
  if (path.startsWith("/models/load")) { for (const k in status) status[k] = "unloaded"; status[b.model] = "loaded"; return J({ success: true }); }
  if (path.startsWith("/models/unload")) { status[b.model] = "unloaded"; return J({ success: true }); }
  if (path.startsWith("/models")) return J({ data: models.map((m) => ({ id: m.id, status: { value: status[m.id] || "unloaded" } })) });
  return J({ choices: [{ message: { content: "A" } }] });
}
const make = () => createEngine({ url: "http://engine", models, dir, prompt: (s) => s, grammar: () => "", actOf: (t, c) => c[0].id, memory: 12e9, fetch: net, again: () => 30, now: () => (clock += each) });
const until = async (f) => { for (let i = 0; i < 200 && !f(); i++) await new Promise((ok) => setTimeout(ok, 10)); return f(); };

let e = make(); check("nothing chosen: not warm", !e.warm() && e.chosen() === "");
check("a model that does not run here, or is more than a quarter, is not chosen", !e.choose("other") && !e.choose("huge") && !e.choose("nobody") && e.chosen() === "");
check("…and each says why", e.state().models.find((m) => m.id === "huge").why.en.includes("quarter") && e.state().models.find((m) => m.id === "other").why.en === "no engine");
check("a chosen one is said at once, and is not warm yet", e.choose("a") && e.chosen() === "a" && !e.warm());
check("it is fetched, checked, loaded and warmed", await until(() => e.warm()) && existsSync(join(dir, "models/a.gguf")) && calls.some((c) => c === "/v1/chat/completions a"), calls.join(" | "));
check("it answers with an act", await e.ask("x", [{ id: "music.pause" }]) === "music.pause");
e.choose("b"); await until(() => e.warm()); check("another takes its place, with no restart", status.b === "loaded" && status.a === "unloaded");
const n = fetched; e.choose("a"); await until(() => e.warm()); check("one that is here is not fetched again", fetched === n);
e.choose("forged"); await until(() => e.state().wrong); check("a file that is not the one that was measured is not run, or kept", !e.warm() && !existsSync(join(dir, "models/forged.gguf")) && !existsSync(join(dir, "models/forged.gguf.part")), JSON.stringify(e.state().wrong));
rmSync(join(dir, "models/b.gguf")); writeFileSync(join(dir, "models/b.gguf.part"), file.subarray(0, 100)); e.choose("b"); await until(() => e.warm()); check("a fetch that was cut goes on from where it stopped", calls.includes("fetch 100") && readFileSync(join(dir, "models/b.gguf")).equals(file));
e = make(); check("what was chosen is chosen after a restart", e.chosen() === "b"); e.choose(""); await until(() => status.b === "unloaded"); check("none: the card is given back", status.b === "unloaded" && !e.warm());
e.choose("a"); await until(() => e.warm()); down = true; e = make(); e.ready(); await new Promise((ok) => setTimeout(ok, 120)); check("the engine is not up yet: it waits, and says so", !e.warm() && e.state().doing?.what === "wait" && /fetch failed/.test(e.state().wrong), JSON.stringify(e.state().wrong));
down = false; check("…and is warm by itself once it is", await until(() => e.warm()));
down = true; await e.ask("x", [{ id: "music.pause" }]).catch(() => {}); check("an engine that is gone is known at the first sentence that fails", !e.warm()); down = false; check("…and comes back by itself", await until(() => e.warm()));
each = 9000; e.choose(""); e.choose("a"); await until(() => e.state().slow); check("a model that is too slow here holds nobody back, is said, and gives the card back", await until(() => status.a === "unloaded") && !e.warm() && e.state().slow === 9000); each = 100; e.choose("a"); check("…chosen again, it is measured again", await until(() => e.warm()) && e.state().took === 100);
rmSync(join(dir, "models/b.gguf")); const at = fetched; e.choose("b"); e.choose("b"); e.choose("a"); e.choose("b"); await until(() => e.warm()); check("chosen again and again, one download at a time, and the file is whole", readFileSync(join(dir, "models/b.gguf")).equals(file) && fetched - at <= 2 && !e.state().wrong, `${fetched - at} ${e.state().wrong}`);
check("a model the engine's own container cannot hold is not run", !createEngine({ url: "", models: [M("tight", { bytes: 2.84e9 })], dir, memory: 12.5e9, room: 2.86e9 }).choose("tight"));
check("a file that leaves no room to work in does not fit a quarter", !createEngine({ url: "", models: [M("tight", { bytes: 2.9e9 })], dir, memory: 12e9 }).choose("tight"));
rmSync(dir, { recursive: true }); console.log(bad ? `${bad} wrong` : "all right"); process.exit(bad ? 1 : 0);
