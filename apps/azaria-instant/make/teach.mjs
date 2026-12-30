// teach.mjs — the teacher of «עזריה ברגע» (DGO-4571): a big model writes what people say when they want each act, and marks
// in every sentence the words that are its inputs. train.mjs presses it into the tiny reader (the kind «עזריה בגוף» runs).
//
//   node teach.mjs <out.jsonl>      each line {act, text, in: {input: the words as said}, call}; run again on the same file,
//                                   it asks only for what is missing
//
// Every line is INVENTED by the teacher: no message of a person is sent, or kept here. The acts are the cards themselves
// (find.mjs cardsOf), so an operative written tomorrow is taught by running this again.
import { appendFileSync, existsSync, readFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { cardsOf } from "../brain/find.mjs";

const OUT = process.argv[2]; if (!OUT) { console.error("teach.mjs <out.jsonl>"); process.exit(2); }
const AT_ONCE = Number(process.env.AT_ONCE) || 1, ROOT = new URL("../../..", import.meta.url).pathname;

// one `claude -p` that ends with its answer: no tools, no settings, no transcript (as body/teach.mjs asks)
function ask(system, text) {
  return new Promise((resolve) => {
    const p = spawn(process.env.CLAUDE_BIN || "claude", ["-p", "--model", "sonnet", "--effort", "low", "--tools", "", "--setting-sources", "",
      "--no-session-persistence", "--output-format", "json", "--system-prompt", system], { cwd: tmpdir(), stdio: ["pipe", "pipe", "ignore"] });
    let out = ""; const late = setTimeout(() => p.kill("SIGKILL"), 300000);
    p.stdout.setEncoding("utf8"); p.stdout.on("data", (c) => { out += c; });
    p.on("error", (e) => { console.error("ask:", e.message); });
    p.on("close", () => { clearTimeout(late); let r = {}; try { r = JSON.parse(out); } catch { /* not its answer */ }
      if (r.is_error || typeof r.result !== "string") { console.error("ask:", String(r.result || "no answer").slice(0, 200)); resolve(""); } else resolve(r.result); });
    p.stdin.end(text);
  });
}

const SYSTEM = `You write realistic data for a Hebrew voice-and-text assistant named עזריה on an Israeli's phone and in a small business's digital office. Output ONLY JSON lines, one object per line, nothing else: {"t": "<the sentence>", "in": {"<input name>": "<the exact words of the sentence that are this input>"}}.
Rules: natural spoken Israeli Hebrew as people really say or type it (masculine and feminine address, slang, a typo now and then, mostly no punctuation; 2 to 14 words; about one in ten in English). Vary the VERB and the build of the sentence as much as the names: requests, questions, half-sentences, hints. Israeli names, places, songs, singers, shops. An input's value is a substring of the sentence, letter for letter, without the preposition or prefix glued to it when it can be cut (in לאמא it is אמא, in לתל אביב it is תל אביב). An input that was not said is left out.`;

const cards = cardsOf(ROOT), jobs = [];
const rich = (c) => /^(phone|music|calendar|mail|drive|entities|news)\./.test(c.id);
const setsOf = (c) => (rich(c) && Object.keys(c.inputs).length ? 3 : 2);
for (const c of cards) for (let set = 1; set <= setsOf(c); set++) {
  const n = rich(c) ? 60 : 40, near = cards.filter((o) => o.id !== c.id && o.id.split(".")[0] === c.id.split(".")[0]).map((o) => o.he).join(", ") || "-";
  jobs.push({ call: `${c.id}#${set}`, act: c.id, text: [
    `The act: «${c.he}» (${c.title || c.id}). Some ways it is said: ${c.when.slice(0, 6).join(" | ")}.`,
    `Inputs: ${Object.entries(c.inputs).map(([k, v]) => `${k} (${v.slice(0, 160)})`).join("; ") || 'none, "in" is {}'}.`,
    `The other acts, which these sentences must NOT mean: ${near}.`,
    `Write ${n} sentences that ask for this act${set > 1 ? `. Set ${set}: verbs, openings and subjects that are NOT the first ones that come to mind` : ", the most common ways first"}.`].join("\n") });
}
const NONE = ["small talk, thanks, greetings, feelings, jokes, compliments and complaints to עזריה", "questions of knowledge, opinions, explanations, advice, recipes, translations",
  "long jobs for an office agent: write, build, fix code, research, prepare a document, plan, change a website",
  "two different requests in one sentence, or one with a condition (send X and then remind me Y; if he answers, call him)",
  "sentences that MENTION songs, phones, messages, mails or meetings but do not ask to do anything with them now"];
NONE.forEach((about, i) => { for (let set = 1; set <= 2; set++) jobs.push({ call: `none${i}#${set}`, act: "none",
  text: `Write 60 sentences that are NOT one plain act: ${about}. "in" is {}.${set > 1 ? " Subjects that are not the first ones that come to mind." : ""}` }); });

// a whole day of one person: every plain act side by side, as they come, so what is near one another is told apart. The
// days in EXAM are never learnt from (train.mjs): they are the mark, and nobody here wrote them.
const DAYS = ["a driver on the road all day, hands on the wheel", "a grandmother with a new phone", "the owner of a small shop", "a secretary in an accountant's office", "a student who listens to music all day",
  "a mother of three in the afternoon", "a contractor on a building site", "a lawyer between meetings", "a teenager at home", "a man who does not hear well and speaks shortly", "a new immigrant whose Hebrew is simple", "the manager of a small company at her desk"];
const list = cards.map((c) => `${c.id}: ${c.he}${Object.keys(c.inputs).length ? ` [${Object.keys(c.inputs).join(", ")}]` : ""}`).join("\n");
DAYS.forEach((who, i) => jobs.push({ call: `day#${i + 1}`, text: `The acts, each with its inputs:\n${list}\n\nWrite 60 sentences that ${who} says to עזריה in one ordinary day, each a separate request, in the plain everyday words such a person really uses. Mostly the phone (music, calls, messages, reminders, navigation, opening apps), a third of them the office, the calendar, mail, files and tasks where this person has them, and about eight that are none of these acts. Add to every line "act": the id of the ONE act it asks for from the list, or "none". Choose the act by what the person wants done, not by a word in it.` }));

const had = new Set(existsSync(OUT) ? readFileSync(OUT, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l).call) : []);
const todo = jobs.filter((j) => !had.has(j.call)), all = todo.length; let done = 0, kept = 0, cut = 0;
// what matters most is taught first: the phone and the player, then what is no act at all
const first = (j) => (j.call.startsWith("day#") ? 2 : /^(phone|music|none)/.test(j.act) ? 1 : 0); todo.sort((a, b) => first(b) - first(a));

async function worker() {
  for (let j; (j = todo.shift());) {
    const lines = (await ask(SYSTEM, j.text)).split("\n").map((l) => { try { return JSON.parse(l.trim().replace(/,$/, "")); } catch { return null; } }).filter((d) => d && typeof d.t === "string" && d.t.trim());
    let add = "";
    for (const d of lines) {
      const said = d.t.trim(), act = j.act || (d.act === "none" || cards.some((c) => c.id === d.act) ? d.act : ""), may = act && act !== "none" ? Object.keys(cards.find((c) => c.id === act).inputs) : [];
      if (!act) { cut++; continue; }
      if (!j.act) d.in = Object.fromEntries(Object.entries(d.in || {}).filter(([k]) => may.includes(k)));   // a day's line may name an input the act has not
      if (Object.values(d.in || {}).some((v) => typeof v !== "string" || !v || !said.includes(v))) { cut++; continue; }
      kept++; add += JSON.stringify({ act, text: said, in: d.in || {}, call: j.call }) + "\n";
    }
    if (add) appendFileSync(OUT, add);
    console.log(`${++done}/${all} ${j.call} +${lines.length} kept ${kept} cut ${cut}`);
  }
}
await Promise.all(Array.from({ length: AT_ONCE }, worker));
