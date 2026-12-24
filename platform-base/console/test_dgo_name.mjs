#!/usr/bin/env node
/* test_dgo_name.mjs — whose DGO the home names under the day (the owner, msg 4689, DGO-3330).
 *
 *     node platform-base/console/test_dgo_name.mjs
 *
 * A personal DGO is named by its own record (`office.name`: Willi's, though its «זהות» holds one of his businesses), a
 * company's by its business in «זהות» (`/api/brand-names`: brand.v1 `name` / `name_en`, the office's language chosen
 * when the line is drawn), neither by the bare product name; a read that failed keeps the names last read. This runs
 * the SHIPPED block, lifted out of static/app.js, against the records the offices answered on 2026-12-13.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "static/app.js"), "utf8");
// the block is one stretch of app.js: its key, the kept names, dgoNames, dgoName and dgoLine
const start = src.indexOf("const DGO_NAME_KEY = ");
const lineAt = src.indexOf("function dgoLine(", start);
const end = lineAt < 0 ? -1 : src.indexOf("\n}\n", lineAt);
if (start < 0 || end < 0) {
  console.log("FAIL  static/app.js has no DGO_NAME_KEY … dgoLine block");
  process.exit(1);
}
const BLOCK = src.slice(start, end + 2);

// one boot of the shell: /api/office's answer, /api/brand-names' answer (or a failure), what the browser kept
async function boot({ office = {}, brand = {}, en = false, stored = null, plane = true }) {
  const asked = [];
  const lang = { en };
  const fetch = (url) => {
    asked.push(url);
    if (brand === "down") return Promise.reject(new Error("unreachable"));
    if (brand === "500") return Promise.resolve({ ok: false, json: () => Promise.reject(new Error("html")) });
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ brand }) });
  };
  const store = new Map(stored == null ? [] : [["dgo-names", stored]]);
  const localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) };
  const SHELL_LANG = { en: () => lang.en };
  const t = (he, e) => (lang.en && e ? e : he);
  const run = new Function("getOffice", "fetch", "localStorage", "SHELL_LANG", "t",
    `${BLOCK}\nconst first = dgoLine(dgoName(DGO_NAMES));\n` +
    "return dgoNames().then((n) => ({ first, n, line: () => dgoLine(dgoName(n)) }));");
  const out = await run(() => Promise.resolve(plane ? { office, installed: true } : { office: {}, installed: null }),
    fetch, localStorage, SHELL_LANG, t);
  return { first: out.first, line: out.line(), other: (lang.en = !en, out.line()), asked, stored: store.get("dgo-names") };
}

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) { bad++; console.log(`FAIL  ${name}\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`); }
};

// Willi's DGO (EXW, English): its record names the person; «זהות» holds DFW Top Fence, one of his businesses
let r = await boot({ office: { name: "Willi" }, en: true, brand: { name_en: "DFW Top Fence" } });
check("a personal DGO: its own record's name wins over a business in «זהות»", r.line, "Willi's digital office");
check("…and the names were asked of the console's own server", r.asked, ["/api/brand-names"]);
r = await boot({ en: true, brand: { name_en: "DFW Top Fence" } });
check("EXW before its record is named: the business «זהות» holds", r.line, "DFW Top Fence's digital office");

// the HP (Hebrew): no record name, «זהות» holds the business in both languages
r = await boot({ brand: { name: "בינה סולושנס", name_en: "Bina Solutions" } });
check("a company's DGO in Hebrew: «זהות»'s Hebrew name", r.line, "הלשכה הדיגיטלית של בינה סולושנס");
check("…and in English, chosen when the line is drawn: an s-final name takes an apostrophe alone", r.other,
  "Bina Solutions' digital office");

// EXF (English): «זהות» has only the English name
r = await boot({ en: true, brand: { name_en: "Example shop" } });
check("EXF: the English name", r.line, "Example shop' digital office");
check("…a Hebrew shell over the same names says it as it is", r.other, "הלשכה הדיגיטלית של Example shop");

// Exampleu (Hebrew): the record and «זהות» agree
r = await boot({ office: { name: "דוגמה" }, brand: { name: "דוגמה", name_en: "Exampleu" } });
check("Exampleu", r.line, "הלשכה הדיגיטלית של דוגמה");

// Examplek / vps1: no app serves brand.v1 there (`{}`)
r = await boot({ office: { name: "לקוח לדוגמה" } });
check("no «זהות» on this DGO: the record's name", r.line, "הלשכה הדיגיטלית של לקוח לדוגמה");
r = await boot({});
check("neither: the bare product name, in Hebrew and in English", [r.line, r.other], ["הלשכה הדיגיטלית", "Digital Office"]);

// the wizard's name field left empty: the record holds the product's name, which is nobody's (a phone, DGO-3605)
r = await boot({ office: { name: "הלשכה הדיגיטלית" } });
check("the product's own name in the record is no name", [r.first, r.line, r.other],
  ["הלשכה הדיגיטלית", "הלשכה הדיגיטלית", "Digital Office"]);
r = await boot({ office: { name: "The Digital Office" }, en: true });
check("…nor in English", r.line, "Digital Office");
r = await boot({ office: { name: "הלשכה הדיגיטלית" }, brand: { name: "דוגמה" } });
check("…and it does not hide the business «זהות» holds", r.line, "הלשכה הדיגיטלית של דוגמה");
r = await boot({ office: { name: "הלשכה הדיגיטלית של דני" }, stored: JSON.stringify({ mine: "הלשכה הדיגיטלית" }) });
check("…a kept one is drawn bare too, and a name that is already the whole line is the line", [r.first, r.line],
  ["הלשכה הדיגיטלית", "הלשכה הדיגיטלית של דני"]);
r = await boot({ office: { name: "Willi's Digital Office" }, en: true });
check("…in English too", r.line, "Willi's Digital Office");

// «זהות» asked and silent (null), the console's server down, or its answer not JSON
r = await boot({ office: { name: "דוגמה" }, brand: null });
check("«זהות» silent: the record's name still stands", r.line, "הלשכה הדיגיטלית של דוגמה");
const kept = JSON.stringify({ mine: "", he: "בינה סולושנס", en: "Bina Solutions" });
r = await boot({ brand: null, stored: kept });
check("«זהות» silent and no record name: the names last read stay, and stay kept", [r.first, r.line, r.stored],
  ["הלשכה הדיגיטלית של בינה סולושנס", "הלשכה הדיגיטלית של בינה סולושנס", kept]);
r = await boot({ brand: "down", stored: kept });
check("the console's server unreachable: the same", r.line, "הלשכה הדיגיטלית של בינה סולושנס");
r = await boot({ brand: "500", stored: kept });
check("an answer that is not JSON: the same", r.line, "הלשכה הדיגיטלית של בינה סולושנס");

// what the browser kept: drawn first, replaced by what is read now; anything malformed is nothing
r = await boot({ office: { name: "Willi" }, en: true, stored: JSON.stringify({ mine: "", en: "DFW Top Fence" }) });
check("the kept names are drawn before the read, then the read ones are kept", [r.first, r.line, JSON.parse(r.stored).mine],
  ["DFW Top Fence's digital office", "Willi's digital office", "Willi"]);
r = await boot({ en: true, stored: "Willi" });
check("a kept value that is not the names' JSON: the bare name, never a throw", r.first, "Digital Office");
r = await boot({ en: true, brand: { name_en: { file: "logo.png" } } });
check("a name that is not text is no name", r.line, "Digital Office");

// the name is the page's text, never its markup — homeTitle escapes it; here: dgoLine passes it through untouched
r = await boot({ en: true, office: { name: "<b>x</b>" } });
check("dgoLine leaves the name as text for esc()/textContent", r.line, "<b>x</b>'s digital office");

console.log(bad ? `\n${bad} failure(s)` : "ok — whose DGO the home names: record, «זהות», the bare name");
process.exit(bad ? 1 : 0);
