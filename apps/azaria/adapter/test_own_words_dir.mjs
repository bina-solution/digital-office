// DGO-4615 («עזריה מושלם» r19): every paragraph of the person's own message stands in its own direction. The bubble took
// ONE direction for all of it, so an English line inside a Hebrew message had its full stop on the wrong side. The rules
// are read out of web/app.css, the function out of web/app.js. Run: node test_own_words_dir.mjs   (exit 1 on a failure).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web");
const css = readFileSync(path.join(WEB, "app.css"), "utf8"), src = readFileSync(path.join(WEB, "app.js"), "utf8");
let failed = 0;
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failed += 1; };
const rule = (sel) => (new RegExp(`(?:^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\{([^}]*)\\}`).exec(css) || [])[1] || "";
for (const [sel, what] of [[".msg-u", "his message"], [".tk-said", "the words of his recording"]]) {
  const r = rule(sel);
  check(/unicode-bidi:plaintext/.test(r), `${what}: each paragraph takes the direction of its own first letter`);
  check(/text-align:start/.test(r), `${what}: …and stands on the side it begins on`);
  check(/white-space:pre-wrap/.test(r), `${what}: his line breaks are kept — they are what makes a paragraph`);
}
const dirOf = new Function(`${/\n  const dirOf = [^\n]*\n/.exec(src)?.[0] || ""}return dirOf;`)();
check(dirOf("שלום עולם\nHi") === "rtl", "the bubble itself: a Hebrew message is a Hebrew bubble");
check(dirOf("Hello") === "auto", "…and an English one takes its own");
// the row's other two: Enter in the middle of a composition, and a table on a phone
check(/if \(e\.key === "Enter" && !e\.shiftKey && !coarse && !e\.isComposing\) \{/.test(src), "the composer: Enter does not send while a word is being composed, nor on a touch keyboard");
check([...src.matchAll(/e\.key === "Enter"[^{]*\{/g)].filter((m) => /Save|saveKey/.test(src.slice(m.index, m.index + 160))).every((m) => /isComposing/.test(m[0])), "…and no field is saved by that Enter either");
check(/overflow-x:auto/.test(rule(".md .tbl")), "a table: it scrolls in its own box…");
check(/rules\.table_open = \(tokens, i\) => `<div class="tbl">/.test(src), "…which every table of an answer is put in");
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
