// test_reveal.mjs — ui/reveal.js gives each password field its eye (msg 1980, DGO-2632): shown, hidden again, hidden
// before the form is sent, and the field never moved — a focused field keeps its focus and its keyboard.
// Run: node platform-base/forward-auth/test_reveal.mjs   (no browser: the page's few objects are stood in for;
// G72 runs it with every gate pass — platform-base/*/test_*)
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const src = readFileSync(fileURLToPath(new URL("./ui/reveal.js", import.meta.url)), "utf8");
let failed = 0;

function element(tag) {
  const on = {};
  const attrs = {};
  return {
    tag, children: [], className: "", innerHTML: "", title: "", type: "", moved: 0,
    setAttribute(k, v) { attrs[k] = String(v); }, getAttribute: (k) => attrs[k],
    addEventListener(ev, fn) { (on[ev] = on[ev] || []).push(fn); },
    fire(ev) { (on[ev] || []).forEach((fn) => fn({})); },
    appendChild(c) { if (c.parentNode && c.parentNode !== this) c.moved++; c.parentNode = this; this.children.push(c); },
    insertBefore(c) { c.moved++; c.parentNode = this; this.children.unshift(c); },
  };
}

// a page: n password fields, each in its .xn-pw; one form unless said otherwise; <html lang> as lang.go sets it
function page(n, { form = true, focused = 0, lang = "he" } = {}) {
  const theForm = form ? element("form") : null;
  const fields = [];
  for (let i = 0; i < n; i++) {
    const wrap = element("span");
    wrap.className = "xn-pw";
    const input = element("input");
    input.type = "password";
    input.value = "סוד-" + i;
    input.form = theForm;
    input.focused = i === focused;
    input.focus = () => { fields.forEach((f) => { f.focused = false; }); input.focused = true; };
    wrap.children.push(input);
    input.parentNode = wrap;
    fields.push(input);
  }
  const document = {
    documentElement: { lang },
    querySelectorAll: (q) => (q === '.xn-pw > input[type="password"]' ? fields : []),
    createElement: (tag) => element(tag),
  };
  vm.runInNewContext(src, { document });
  return { fields, form: theForm, eye: (i) => fields[i].parentNode.children[1] };
}

function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${what}${ok ? "" : `: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
}

let p = page(1);
const eye = p.eye(0);
check("the eye stands beside the field, in its .xn-pw", [p.fields[0].parentNode.children.length, eye.tag], [2, "button"]);
check("it is a button that sends nothing (type=button)", eye.type, "button");
check("at first the password is hidden, and the eye says so",
      [p.fields[0].type, eye.getAttribute("aria-pressed"), eye.title], ["password", "false", "הצגת הסיסמה"]);
check("the .xn-pw is marked, so the typing leaves room for the eye", p.fields[0].parentNode.className, "xn-pw xn-pw-eye");
check("the field never moved (a focused field keeps its focus and its keyboard)",
      [p.fields[0].moved, p.fields[0].focused], [0, true]);
eye.fire("click");
check("pressed: the password shows, aria-pressed says it, the focus is back in the field",
      [p.fields[0].type, eye.getAttribute("aria-pressed"), eye.title, p.fields[0].focused], ["text", "true", "הסתרת הסיסמה", true]);
check("the eye's name stays the same — aria-pressed alone carries the state", eye.getAttribute("aria-label"), "הצגת הסיסמה");
eye.fire("click");
check("pressed again: hidden", [p.fields[0].type, eye.getAttribute("aria-pressed")], ["password", "false"]);
eye.fire("click");
p.form.fire("submit");
check("a shown password is hidden before the form is sent, its value untouched",
      [p.fields[0].type, p.fields[0].value, eye.getAttribute("aria-pressed")], ["password", "סוד-0", "false"]);

p = page(2, { focused: 1 });
p.eye(0).fire("click");
check("two fields (a new password and again): each its own eye, one shown, the other not",
      [p.fields.map((f) => f.type), p.fields.map((f) => f.parentNode.children.length)], [["text", "password"], [2, 2]]);
check("…and neither field moved", p.fields.map((f) => f.moved), [0, 0]);

p = page(1, { form: false });
p.eye(0).fire("click");
check("a field outside a form still works", p.fields[0].type, "text");

p = page(1, { lang: "en" });
check("an English page's eye speaks English (DGO-3313)",
      [p.eye(0).getAttribute("aria-label"), p.eye(0).title], ["Show password", "Show password"]);
p.eye(0).fire("click");
check("…and says so when shown", p.eye(0).title, "Hide password");

check("a page with no password field: nothing made", (() => {
  let made = 0;
  vm.runInNewContext(src, { document: { documentElement: { lang: "he" }, querySelectorAll: () => [],
                                        createElement: () => { made++; return element("x"); } } });
  return made;
})(), 0);

console.log(failed ? `test_reveal: ${failed} failed` : "test_reveal: all passed");
process.exit(failed ? 1 : 0);
