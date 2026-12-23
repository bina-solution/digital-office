#!/usr/bin/env node
/* test_shell_lang_attrs.mjs — an English office names the bar's icon buttons in English (DGO-3868).
 *
 *     node platform-base/console/test_shell_lang_attrs.mjs
 *
 * EXW's crawl (2026-12-20 22:45Z, 23 screens) found no Hebrew SHOWN, and 132 hidden rows that were four names of the
 * console's own bar: «מסך מלא», «יציאה ממסך מלא», «החשבון שלך», «החשבון שלך: מי מחובר, והתנתקות» — in `title` and
 * `aria-label`, which a long press and a screen reader read. shell-lang.js swapped only the TEXT of `data-en` nodes.
 * This runs the SHIPPED index.html, shell-lang.js, app.js's focusLabel and desktop.js's account button.
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const read = (f) => fs.readFileSync(path.join(HERE, "static", f), "utf8");
const HEB = /[\u0590-\u05ff]/;
let failed = 0;
const check = (ok, what) => { console.log((ok ? "ok   " : "FAIL ") + what); if (!ok) failed++; };

// ── the page's elements, as attributes (comments dropped: they quote Hebrew on purpose) ──────────────────────────
const html = read("index.html").replace(/<!--[\s\S]*?-->/g, "");
const tags = [...html.matchAll(/<([a-z]+)\b([^>]*)>/g)].map(([, tag, a]) => {
  const attrs = new Map([...a.matchAll(/([a-zA-Z-]+)="([^"]*)"/g)].map((m) => [m[1], m[2]]));
  return { tag, attrs };
});

// 1. every Hebrew name an element carries in an attribute has its English beside it
for (const { tag, attrs } of tags) {
  for (const [attr, pair] of [["title", "data-title-en"], ["aria-label", "data-label-en"]]) {
    const v = attrs.get(attr);
    if (!v || !HEB.test(v)) continue;
    const id = attrs.get("id") || tag;
    if (id === "focusBtn") continue;                                  // named by app.js focusLabel (case 3)
    if (attr === "title" && tag === "button" && attrs.has("data-en")) continue;   // shell-lang's text swap sets it
    check(attrs.has(pair), `#${id} ${attr}="${v}" carries ${pair}`);
  }
}

// ── a document just big enough for shell-lang.js ─────────────────────────────────────────────────────────────────
function el(tag, attrs) {
  const a = new Map(attrs);
  return {
    tagName: tag.toUpperCase(), textContent: "",
    getAttribute: (k) => (a.has(k) ? a.get(k) : null), setAttribute: (k, v) => a.set(k, String(v)),
    hasAttribute: (k) => a.has(k), querySelector: () => null,
    get title() { return a.get("title") || ""; }, set title(v) { a.set("title", String(v)); },   // as the DOM reflects it
  };
}
async function run(active) {
  const nodes = tags.filter(({ attrs }) => ["tbMe", "focusExit"].includes(attrs.get("id")))
    .map(({ tag, attrs }) => el(tag, attrs));
  const root = el("html", []);
  const document = {
    documentElement: root, title: "",
    querySelectorAll: (sel) => { const k = sel.slice(1, -1); return nodes.filter((n) => n.hasAttribute(k)); },
    dispatchEvent: () => true,
  };
  const ctx = {
    document, window: {}, CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o && o.detail; } },
    fetch: async () => ({ ok: true, json: async () => ({ active, dir: active === "en" ? "ltr" : "rtl", available: [] }) }),
  };
  vm.runInNewContext(read("shell-lang.js"), ctx);
  await ctx.window.SHELL_LANG.load();
  await new Promise((r) => setTimeout(r, 0));                          // load().then(apply) has run
  return { byId: Object.fromEntries(nodes.map((n) => [n.getAttribute("id"), n])), ctx };
}

// 2. shell-lang.js names them in the office's language, and gives the Hebrew back
{
  const { byId } = await run("en");
  check(byId.tbMe.getAttribute("title") === "Your account: who is signed in, and sign out", "EN: #tbMe title");
  check(byId.tbMe.getAttribute("aria-label") === "Your account", "EN: #tbMe aria-label");
  check(byId.focusExit.getAttribute("title") === "Exit full screen", "EN: #focusExit title");
  check(byId.focusExit.getAttribute("aria-label") === "Exit full screen", "EN: #focusExit aria-label");
}
{
  const { byId } = await run("he");
  check(byId.tbMe.getAttribute("aria-label") === "החשבון שלך", "HE: #tbMe aria-label stays Hebrew");
  check(byId.focusExit.getAttribute("title") === "יציאה ממסך מלא", "HE: #focusExit title stays Hebrew");
}

// 3. app.js's focusLabel: the state's name, in the office's language
{
  const src = read("app.js");
  const start = src.indexOf("function focusLabel(");
  const end = start < 0 ? -1 : src.indexOf("\n}\n", start);
  check(start >= 0 && end > start, "app.js has focusLabel()");
  if (start >= 0 && end > start) {
    const btn = el("button", [["id", "focusBtn"]]);
    for (const [en, on, want] of [[true, false, "Full screen"], [true, true, "Exit full screen"], [false, false, "מסך מלא"]]) {
      const ctx = { $: () => btn, t: (he, e) => (en ? e : he) };
      vm.runInNewContext(src.slice(start, end + 2) + "\nfocusLabel(" + on + ");", ctx);
      check(btn.getAttribute("title") === want && btn.getAttribute("aria-label") === want,
        `focusLabel(${on}) in ${en ? "English" : "Hebrew"}: «${want}» (got «${btn.getAttribute("title")}»)`);
    }
  }
  check(/addEventListener\("bina-lang",\s*\(\)\s*=>\s*focusLabel\(/.test(src), "app.js names #focusBtn again when the language arrives");
  // …and focusInit names it in every case, after boot awaited the language: on a cold load /api/language may answer
  // while the parser still waits for app.js, so `bina-lang` fires before the listener above exists (the second reader)
  const init = src.slice(src.indexOf("function focusInit("), src.indexOf("\n}\n", src.indexOf("function focusInit(")));
  check(/if \(focusSaved\(\)\) applyFocus\(true[^\n]*\n\s*else focusLabel\(false\)/.test(init),
    "focusInit names #focusBtn when no full screen was saved");
}

// 4. desktop.js's account button is named through the shell's t()
{
  const lines = read("desktop.js").split("\n");
  const at = lines.findIndex((l) => l.includes('<button class="dk-me"'));
  const line = at < 0 ? "" : lines.slice(at, at + 3).join("\n");             // the button and its name's line
  check(!!line && /window\.t\("החשבון שלך", "Your account"\)/.test(line), "desktop.js names .dk-me through window.t");
}

console.log(failed ? `\n${failed} failed` : "\nall passed");
process.exit(failed ? 1 : 0);
