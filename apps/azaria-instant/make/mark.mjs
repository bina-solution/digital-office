// mark.mjs — how well a reader does on the days nobody taught it (teach.mjs DAYS, every third one; DGO-4571).
//
//   node mark.mjs <reader.json> <teach.jsonl> [--sure 0.8] [--misses]
//
// right    the act is the one that was meant · sure  it would have acted by itself · WRONG WHEN SURE  what a person would suffer
import { readFileSync } from "node:fs";
import { open } from "../brain/read.mjs";
import { SURE, SURE_PEOPLE } from "../brain/instant.mjs";
export const inExam = (call) => /^(day|said)#\d+$/.test(call) && +call.split("#")[1] % 3 === 0;

if (process.argv[1] === new URL(import.meta.url).pathname) {
  const r = open(JSON.parse(readFileSync(process.argv[2], "utf8"))), all = readFileSync(process.argv[3], "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)).filter((l) => inExam(l.call));
  let right = 0, sure = 0, good = 0, inputs = 0, had = 0, passed = 0, none = 0; const bad = [], unsure = [], ms = []; const PEOPLE = /^(phone\.(sms|call)|mail\.send)$/;
  for (const l of all) {
    const t = performance.now(), g = r.read(l.text); ms.push(performance.now() - t); const ok = g.act === l.act, at = PEOPLE.test(g.act) ? SURE_PEOPLE : SURE; right += ok;
    if (l.act === "none") { none++; passed += g.act === "none" || g.sure < at; }
    if (g.sure >= at && g.act !== "none") { sure++; good += ok; if (!ok) bad.push(`${l.text} → ${g.act} ${g.sure} (${l.act})`); else if (Object.keys(l.in).length) { had++; inputs += Object.entries(l.in).every(([k, v]) => (g.in[k] || "").trim() === v.trim()); } }
    else if (l.act !== "none" && !ok) unsure.push(`${l.text} → ${g.act} ${g.sure} (${l.act})`);
  }
  ms.sort((a, b) => a - b); const acts = all.length - none;
  console.log(`${all.length} sentences of days it never saw (${acts} acts, ${none} not) · right ${right} · sure ${sure}, of them right ${good} (${Math.round(good / sure * 100)}%) · done by itself and right ${Math.round(good / acts * 100)}% of the acts · every input right ${inputs}/${had} · not an act and left alone ${passed}/${none} · middle ${ms[ms.length >> 1].toFixed(2)} ms`);
  if (process.argv.includes("--misses")) console.log("WRONG WHEN SURE\n" + bad.join("\n") + "\nNOT SURE\n" + unsure.slice(0, 40).join("\n"));
}
