// teach.mjs — the teacher of «עזריה בגוף» (DGO-4562): a big model writes what people and Azaria say, and marks the movement
// each line calls for. train.mjs distils it into the tiny model the screen runs. The way of needle (Cactus Compute, 26M):
// a big model's judgement of ONE choice out of a list, pressed into a model small enough to run where the person is.
//
//   node teach.mjs <out.jsonl> [--more N]     (about 20 minutes; each line {role, text, move, meant, energy, call};
//   run again on the same file, it asks only for what is missing)
//
// It is a tool of whoever trains the model, run by hand: the DGO's own doors for a few words (/v1/words) answer one at a
// time and people wait on them, so it asks the CLI itself. Every line is INVENTED by the teacher: no message of a person is
// sent, or kept here.
// Two passes: lines are written FOR a movement, and then marked blind, from the whole list, by a second ask that does not
// know what they were written for. A line stays only with the blind mark; what the two agree on weighs more.
import { readFileSync, appendFileSync, existsSync } from "node:fs";
import { spawn } from "node:child_process";
import { tmpdir } from "node:os";

const { moves, roles } = JSON.parse(readFileSync(new URL("./moves.json", import.meta.url)));
const OUT = process.argv[2], MORE = Number(process.argv[process.argv.indexOf("--more") + 1]) || 0;
if (!OUT) { console.error("teach.mjs <out.jsonl>"); process.exit(2); }
const AT_ONCE = Number(process.env.AT_ONCE) || 2;

// one `claude -p` that ends with its answer: no tools, no settings, no transcript (as the app «קלוד קוד» asks, words.mjs)
function ask(system, text) {
  return new Promise((resolve) => {
    const p = spawn(process.env.CLAUDE_BIN || "claude", ["-p", "--model", "sonnet", "--effort", "low", "--tools", "", "--setting-sources", "",
      "--no-session-persistence", "--output-format", "json", "--system-prompt", system], { cwd: tmpdir(), stdio: ["pipe", "pipe", "ignore"] });
    let out = "";
    const late = setTimeout(() => p.kill("SIGKILL"), 120000);
    p.stdout.setEncoding("utf8"); p.stdout.on("data", (c) => { out += c; });
    p.on("error", (e) => { console.error("ask:", e.message); });
    p.on("close", () => { clearTimeout(late); let r = {}; try { r = JSON.parse(out); } catch { /* not its answer */ }
      if (r.is_error || typeof r.result !== "string") { console.error("ask:", String(r.result || "no answer").slice(0, 200)); resolve(""); } else resolve(r.result); });
    p.stdin.end(text);
  });
}

const LIST = moves.map((m) => `${m.id}: ${m.when}`).join("\n");
// @i18n-ok: a prompt; his name as the model reads it
const WRITE = `You write realistic data for a Hebrew digital assistant named עזריה (Azaria), a member of a small business's digital office, on a phone. Output ONLY lines, one text per line: no numbering, no quotes, no comments, no blank lines. Vary the length (one word up to 15 words), the wording, the subject, the grammatical person; include slang, typos, missing punctuation, as real people type.`;
// @i18n-ok: a prompt; his name as the model reads it
const MARK = `You are the body language of a stick figure, an assistant named עזריה. For each numbered text choose the ONE movement a sensitive, natural actor would make at the moment of reading it. The movements:\n${LIST}\n\nAlso give the energy of the moment, 0 (deep calm) to 9 (very excited or alarmed); an ordinary calm request is 3. Output ONLY lines «number|movement|energy», one for each text, nothing else.`;
const SCENES = { u: ["work and business, computers, phones, apps, websites, files, mail, customers", "home, family, errands, feelings, small talk; spoken style, some long and rambling, a third of them only one to four words"],
                 // @i18n-ok: examples of the Hebrew the generator writes
                 w: ["short log lines in Hebrew of what he is doing on a computer, the web, documents, mail, calendar and messages (קורא…, מריץ…, מחפש…)"],
                 a: ["half are the first sentence of his answer, half the last one, after the work"] };

const jobs = [];
for (const m of moves) for (const [role, list] of Object.entries(SCENES)) list.forEach((scene, i) => {
  jobs.push({ m, role, scene, lang: "Hebrew", n: role === "u" ? 45 : 30 });
  if (role === "u" && i === 0) jobs.push({ m, role, scene, lang: "English", n: 30 });
  // the plainest ones: what most people would write first, and most often
  if (i === 0) for (const lang of role === "u" ? ["Hebrew", "English"] : ["Hebrew"])
    jobs.push({ m, role, scene: "(plain) the most common, most basic, everyday ways this is said or written, the first that come to mind; short; each in two or three close wordings", lang, n: lang === "English" ? 30 : 60 });
  for (let k = 0; k < MORE; k++) jobs.push({ m, role, scene: `(set ${k + 2}: other subjects and other words than the obvious ones) ${scene}`, lang: "Hebrew", n: 45 });
});
// what was asked, in short: «clock-u-H-plain», «clock-u-H-0», «clock-u-H-2-0» (its second set)
const callOf = (j) => { const set = (/^\(set (\d+)/.exec(j.scene) || [])[1]; return [j.m.id, j.role, j.lang[0], ...(set ? [set] : []), j.scene.startsWith("(plain)") ? "plain" : SCENES[j.role].findIndex((s) => j.scene.endsWith(s))].join("-"); };
let done = 0, kept = 0, agreed = 0;
const from = existsSync(OUT) ? readFileSync(OUT, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l).call) : [];
const had = new Set(from);
async function one(j, id) {
  if (had.has(id)) { done++; return; }
  const raw = await ask(WRITE, `Write ${j.n} texts in ${j.lang}. They are ${roles[j.role]}. Scene: ${j.scene}. Every text should call for this body language of the listener/speaker: «${j.m.en}» — ${j.m.when}. Do not name the movement itself.`);
  const lines = [...new Set(raw.split("\n").map((l) => l.replace(/^\s*(?:[-*•]|\d+[.)])\s*/, "").replace(/^["«]|["»]$/g, "").trim()).filter((l) => l && l.length < 160))];
  if (!lines.length) return;
  const marks = await ask(MARK, `These are ${roles[j.role]}.\n${lines.map((l, i) => `${i + 1}. ${l}`).join("\n")}`);
  const ids = new Set(moves.map((m) => m.id));
  let out = "";
  for (const l of marks.split("\n")) {
    const m = /^\s*(\d+)\s*\|\s*(\w+)\s*\|\s*(\d)/.exec(l);
    if (!m || !ids.has(m[2]) || !lines[m[1] - 1]) continue;
    out += JSON.stringify({ role: j.role, text: lines[m[1] - 1], move: m[2], meant: j.m.id, energy: +m[3], call: id }) + "\n";
    kept++; if (m[2] === j.m.id) agreed++;
  }
  appendFileSync(OUT, out);
  if (++done % 10 === 0) console.log(`${done}/${jobs.length} calls, ${kept} lines, the two passes agree on ${Math.round(100 * agreed / kept)}%`);
}
let at = 0;
await Promise.all(Array.from({ length: AT_ONCE }, async () => { while (at < jobs.length) { const i = at++; const j = jobs[i]; await one(j, callOf(j)); } }));
console.log(`${done}/${jobs.length} calls, ${kept} lines, agree ${Math.round(100 * agreed / (kept || 1))}%`);
