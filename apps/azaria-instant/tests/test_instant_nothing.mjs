// test_instant_nothing.mjs — the shipped weights on sentences that ask for nothing, never learnt from: not one is done by itself (DGO-4571).
// On 2026-12-28 the reader was live for an hour and was sure that «תעצרי את התשלום דחוף» stops the music.
import { readFileSync } from "node:fs";
import { createInstant } from "../brain/instant.mjs";
import { open } from "../brain/read.mjs";
import { inExam } from "../make/mark.mjs";

const at = (f) => readFileSync(new URL(f, import.meta.url), "utf8"), inst = createInstant({ reader: open(JSON.parse(at("../reader.json"))) }); let bad = 0;
const does = async (t) => { const { plan } = await inst.ask(t); return !!(plan && plan.call && !plan.confirm && plan.call.path === "/api/use"); };
const said = at("../make/teach.jsonl").split("\n").filter(Boolean).map((l) => JSON.parse(l)).filter((l) => l.call.startsWith("said#") && inExam(l.call)).map((l) => l.text), hard = at("../make/hard.tsv").split("\n").filter((l) => /^(NO|YES)\t/.test(l)).map((l) => l.split("\t"));
const did = []; for (const t of [...said, ...hard.filter((l) => l[0] === "NO").map((l) => l[1])]) if (await does(t)) did.push(t);
if (said.length < 1000 || hard.length < 100) { bad++; console.log("✗ the sentences are not here", said.length, hard.length); }
if (did.length) { bad++; console.log("✗ done, and nobody asked:\n  " + did.join("\n  ")); } else console.log("ok", said.length + hard.filter((l) => l[0] === "NO").length, "sentences that ask for nothing, none is done");
let yes = 0; const want = hard.filter((l) => l[0] === "YES"); for (const [, t] of want) yes += await does(t); console.log(`   of ${want.length} that do ask, ${yes} are done at once; the rest is Azaria's`);
console.log(bad ? `${bad} wrong` : "all right"); process.exit(bad ? 1 : 0);
