// DGO-3360 («עזריה מושלם» r19): what is read on a phone in Hebrew — every paragraph, heading, list and table stands in the
// direction of its own words; Enter does not send while a letter is still being composed, nor on a touch screen; and a
// table scrolls inside its own box. The screen's own functions are run, with the renderer the image carries. That nothing
// sticks out at 256–412 px, on a real Chromium, is tools/phone-fit.mjs.
// Run: node test_directions.mjs   (exit 1 on a failed check; without the renderer it is NOT RUN, never a pass).
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web"), app = fs.readFileSync(path.join(WEB, "app.js"), "utf8"), css = fs.readFileSync(path.join(WEB, "app.css"), "utf8");
const lib = [path.join(WEB, "vendor", "markdown-it.min.js"), "/opt/bina/web/vendor/markdown-it.min.js"].find((f) => fs.existsSync(f));
if (!lib) { console.error("No module named 'markdown-it' — it is packed into the azaria image; this test runs there"); process.exit(1); }
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const cut = (re, what) => { const m = re.exec(app); if (!m) { console.error(`FAIL could not find ${what} in web/app.js`); process.exit(1); } return m[0]; };

// ── directions ──
const window = {}; vm.runInNewContext(fs.readFileSync(lib, "utf8"), { window, self: window, globalThis: window });
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const MD = new Function("window", "esc", "ic", "L", `${cut(/  const dirOf = [^\n]*\n/, "dirOf")}${cut(/  const MD = \(\(\) => \{\n[\s\S]*?\n  \}\)\(\);\n/, "the renderer")}return MD;`)(window, esc, () => "", (he) => he);
const dirs = (text) => [...MD.render(text).matchAll(/<(p|h\d|ul|ol|blockquote|table|code|pre)\b[^>]*?dir="(\w+)"/g)].map((m) => `${m[1]} ${m[2]}`);
check(dirs("שלום, זה עובד.\n\nThis one is in English."), ["p rtl", "p auto"], "two paragraphs, each in the direction of its own words");
check(dirs("EXW עלה לאוויר הבוקר, והכול עובד שם."), ["p rtl"], "a Hebrew sentence that opens with a name reads from the right");
check(dirs("The word שלום means peace, and it is also a greeting."), ["p auto"], "a Hebrew word inside English does not turn it over");
check(dirs("# כותרת על DGO\n\n- פריט ראשון\n- item\n"), ["h1 rtl", "ul rtl"], "a heading and a list too");
check(dirs("| שם | מצב |\n|---|---|\n| azaria | עובד מצוין |\n"), ["table rtl"], "a table with Hebrew columns starts from the right");
check(dirs("הריצו `./dgo azaria list --quiet --json` עכשיו"), ["p rtl", "code ltr"], "a command inside a Hebrew line stays from the left, and does not count as its words");

// ── a table on a phone ──
check(/<div class="tbl"><table [\s\S]*<\/table><\/div>/.test(MD.render("| א | ב |\n|---|---|\n| 1 | 2 |\n")), true, "a table stands in a box of its own");
check([/^\.md \.tbl\{[^}]*overflow-x:auto/m.test(css), /^\.md pre\{[^}]*overflow-x:auto/m.test(css)], [true, true], "…which scrolls sideways, and so does a block of code: the page does not");

// ── Enter ──
const body = cut(/    box\.addEventListener\("keydown", \(e\) => \{\n      if \(e\.key === "Enter"[\s\S]*?\n    \}\);\n/, "the box's Enter");
const press = (e, { touch = false, busy = false, engine = "azaria" } = {}) => {
  let hear = null, kept = 0; const sent = [], s = { engine };
  new Function("box", "coarse", "cur", "working", "send", body)({ addEventListener: (_, f) => { hear = f; } }, touch, () => s, () => busy, (_, how) => { sent.push(how || "send"); });
  hear({ key: "Enter", shiftKey: false, isComposing: false, ctrlKey: false, metaKey: false, preventDefault: () => { kept += 1; }, ...e }); return [sent, kept];
};
check(press({}), [["send"], 1], "Enter sends");
check(press({ isComposing: true }), [[], 0], "Enter that ends the composing of a letter does not");
check(press({ shiftKey: true }), [[], 0], "Shift+Enter is a new line");
check(press({}, { touch: true }), [[], 0], "on a touch screen Enter is a new line: only the button sends");
check([press({}, { busy: true }), press({ ctrlKey: true }, { busy: true })], [[["send"], 1], [["steer"], 1]], "while he works Enter goes to the queue, and Ctrl+Enter goes in now");
process.exit(failed ? 1 : 0);
