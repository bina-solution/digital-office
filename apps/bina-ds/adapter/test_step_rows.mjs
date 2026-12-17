// DGO-2575 (msg 2815): a step of Azaria's work as a person reads it on a phone. The row printed the tool's argument as
// it came, and the phone cut it from the end — «/workspace/office/apps/azaria-group/AGE…» lost the one word that
// mattered, and every command opened with «cd /workspace/office && ». stepHTML (read out of web/app.js itself, so this
// tests the code the screen runs): a file leads with its NAME, then the two folders above it, dim, never the office's
// root; a command loses its leading `cd … &&`; anything else is shown whole. And app.css: the name keeps its width and
// the folders are what an ellipsis takes.
// Run: node test_step_rows.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web");
const src = readFileSync(path.join(WEB, "app.js"), "utf8");
const css = readFileSync(path.join(WEB, "app.css"), "utf8");
const part = (re, name) => {
  const m = re.exec(src)?.[0];
  if (!m) { console.error(`FAIL could not find ${name} in web/app.js`); process.exit(1); }
  return m;
};
const code = part(/\n  const FILE_STEP = [^\n]*\n/, "FILE_STEP") + part(/\n  function stepHTML\(s\) \{[\s\S]*?\n  \}\n/, "stepHTML");
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const stepHTML = new Function("esc", `${code}\nreturn stepHTML;`)(esc);

let failed = 0;
const check = (got, want, what) => {
  const ok = got === want;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const file = (base, dir) => `<span class="mono fn" dir="ltr">${base}</span>` + (dir ? `<span class="mono fd" dir="ltr">${dir}</span>` : "");
const whole = (text) => `<span class="mono" dir="ltr">${text}</span>`;

check(stepHTML({ name: "read_file", arg: "/workspace/office/apps/azaria-group/AGENT.md" }), file("AGENT.md", "apps/azaria-group"),
  "a file read: its name first and whole, the two folders above it after it — never the office's root");
check(stepHTML({ name: "edit", arg: "./web/app.js" }), file("app.js", "web"), "an edit of a relative path: the name, then its one folder");
check(stepHTML({ name: "write_file", arg: "~/notes/x.md" }), file("x.md", "notes"), "a path from home: «~» is no folder");
check(stepHTML({ name: "read_file", arg: "AGENT.md" }), whole("AGENT.md"), "a bare name: shown as it is");
check(stepHTML({ name: "read_file", arg: "a file with spaces/x" }), whole("a file with spaces/x"), "not a path: shown whole");
check(stepHTML({ name: "bash", arg: "cd /workspace/office && ./dgo status" }), whole("./dgo status"),
  "a command: its leading `cd … &&` dropped");
check(stepHTML({ name: "bash", arg: "ls && cd x && pwd" }), whole("ls &amp;&amp; cd x &amp;&amp; pwd"),
  "…only a LEADING cd: the rest of a command is shown whole");
check(stepHTML({ name: "search", arg: "<b>x</b>" }), whole("&lt;b&gt;x&lt;/b&gt;"), "escaped, whatever the tool");
check(stepHTML({ name: "read_file", arg: "/a/b/<x>/y.md" }), file("y.md", "b/&lt;x&gt;"), "a file's parts escaped too");
check(stepHTML({ name: "list" }), whole("list"), "no argument: the tool's name");

const rule = (sel) => (new RegExp(`${sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\{([^}]*)\\}`).exec(css) || [])[1] || "";
check(/flex:0 1 auto/.test(rule(".tools li .step .fn")), true, "app.css: the name keeps its width (flex 0 1 auto)");
check(/min-width:0/.test(rule(".tools li .step .fd")) && /flex:1 1 0/.test(rule(".tools li .step .fd")), true,
  "app.css: the folders take what is left, and are what an ellipsis takes (min-width 0)");

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
