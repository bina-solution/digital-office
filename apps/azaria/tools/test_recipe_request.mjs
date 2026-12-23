// DGO-2822: a group relay's message gets the recipe of the person's own words, not none for being long. Measured
// 2026-12-03: on the «@ds» route the mail recipe never reached Azaria — the brief around «תשלח מייל ל…» is ~2,000
// characters, and a long text is never matched. This test reads `requestOf`, `withRecipes` and what they use out of
// llm-routes.mjs itself (the file runs a pass on import, as test_preset_pairing.mjs says) and runs them.
// Run: node test_recipe_request.mjs   (exit 1 on a failed check; G72 runs it).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "llm-routes.mjs"), "utf8");
const pick = (re, what) => {
  const m = re.exec(src);
  if (!m) { console.error(`FAIL could not find ${what} in llm-routes.mjs`); process.exit(1); }
  return m[0];
};
const parts = [
  pick(/^const RECIPE_MARK = .*$/m, "RECIPE_MARK"),
  pick(/^function textOf\([\s\S]*?\n}\n/m, "function textOf"),
  pick(/^const TG_LINE = .*$/m, "TG_LINE"),
  pick(/^function requestOf\([\s\S]*?\n}\n/m, "function requestOf"),
  pick(/^function withRecipes\([\s\S]*?\n}\n/m, "function withRecipes"),
];
// eslint-disable-next-line no-new-func
const { requestOf, withRecipes } = new Function("recipesFor", `${parts.join("\n")}\nreturn { requestOf, withRecipes };`)(null);

let failed = 0;
const check = (ok, what) => { console.log(`${ok ? "PASS" : "FAIL"} ${what}`); if (!ok) failed += 1; };

// the brief Azaria was given at 12:00 (session-8cdd0336), as the relay wrote it
const WORDS = "תשלח למייל ל person8@example.com עם הטקט היי ותעדכן כמה זמן לקח";
const BRIEF = [
  "You are Azaria («עזריה», always masculine in Hebrew), the office's agent, on deepseek-official/deepseek-flash: ED "
    + "chose this model for this one message by starting it with «@ds» in the group «בינה פתרונות» (DGO-2753).",
  "",
  `TG: ED 12:00 UTC msg 2946 @ds ${WORDS}`,
  "",
  "1. Answer him in Hebrew. He sees your answer in the group as you write it, from its first word.",
  "2. When the answer needs the office, use its tools first: `./dgo …`, bash, the files.",
].join("\n");

check(requestOf(BRIEF) === WORDS, "the brief's request is his words, without the brief and without «@ds»");
check(requestOf(`TG: ED 12:00 UTC msg 7 ${WORDS}`) === WORDS, "a TG line with no model named is his words too");
check(requestOf(`TG: ED 12:00 UTC msg 7 שלח מייל\nל dana@example.com\n\n1. Answer him.`) === "שלח מייל ל dana@example.com",
  "his own next lines are his words; the relay's steps after a blank line are not");
check(requestOf(`TG: ED 12:00 UTC msg 7 שלח מייל\n↩ msg 6 (ED): «x»`) === "שלח מייל", "a reply's quote is not his words");
const two = `TG: ED 12:00 UTC msg 7 שלח מייל\nTG: ED 12:01 UTC msg 8 תודה`;
check(requestOf(two) === two, "two TG lines are two messages: the whole text, as before");
check(requestOf("תשלח מייל ל dana@example.com") === "תשלח מייל ל dana@example.com", "a message that is no relay's is itself");

const asked = [];
const find = (texts) => { asked.push(...texts); return texts.map((t) => (t === WORDS ? "# Send an e-mail" : "")); };
const body = { tools: [{}], messages: [{ role: "system", content: "x" }, { role: "user", content: BRIEF }] };
check(withRecipes(body, find) === true, "the brief gets a recipe");
check(asked.length === 1 && asked[0] === WORDS, "the matcher is asked his words alone");
check(body.messages[1].content.startsWith(BRIEF) && body.messages[1].content.endsWith("# Send an e-mail"),
  "the recipe follows the brief, which stays as it was");

process.exit(failed ? 1 : 0);
