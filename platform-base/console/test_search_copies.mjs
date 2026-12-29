#!/usr/bin/env node
/* test_search_copies.mjs — the screen search finds every computer's copy of an app (DGO-2683).
 *
 *     node platform-base/console/test_search_copies.mjs
 *
 * The owner searched the hub's console on his phone for «קבצים» and got the hub's own files only (msg 3169: «למה אני לא
 * רואה פה גם את הקבצים של הhp ?»): the search lists one row per kind of app, and the HP's «קבצים» is the same kind as the
 * hub's. «המחשב הלבן» found every app of the HP but the ones the hub runs too. And no name twice (msg 918, DGO-1883):
 * every copy of a kind is a chip on its one row (`also`), as the desk's dock folds them into one tile. This runs the SHIPPED functions, lifted out
 * of static/app.js, over a registry shaped as the hub's was (measured 2026-12-04: 40 tiles, 21 of them the HP's).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "static/app.js"), "utf8");
const fnOf = (name) => {
  const start = src.indexOf(`function ${name}(`);
  const end = start < 0 ? -1 : src.indexOf("\n}\n", start);
  return start < 0 || end < 0 ? "" : src.slice(start, end + 2);
};
const constOf = (name) => (src.match(new RegExp(`^const ${name} = .*;$`, "m")) || [""])[0];
const parts = {
  kindOf: constOf("kindOf"), ownHerd: constOf("ownHerd"), rather: fnOf("rather"), homeModel: fnOf("homeModel"),
  remoteInfo: fnOf("remoteInfo"), moduleMatches: fnOf("moduleMatches"), homeTiles: constOf("homeTiles"),
  paletteMods: constOf("paletteMods"), searchRows: fnOf("searchRows"),
};
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}
const search = (modules, typed) => new Function("MODULES", "typed", "t", "officeName", "modName",
  `${Object.values(parts).join("\n")}\nreturn searchRows(typed);`)(modules, typed, (he) => he, (r) => (r && r.label && (r.label.he || r.label)) || "", (m) => (m && m.name) || "");

const HP = { en: "HP", he: "המחשב הלבן" }, DELL = { en: "Dell", he: "הדל הישן" };
const own = (id, name, desc) => ({ id, alias: id, name, desc });
const copy = (alias, name, desc, office, label, extra) => ({
  id: `${alias}.${office}`, name, desc: `${desc} · ${label.he}`, label,
  remote: { alias, office, label, herd: true, ok: true, ...extra } });
const REG = [
  own("drive", "קבצים", "מסמכים, תמונות, הקלטות וסרטונים"),
  copy("drive", "קבצים", "מסמכים, תמונות, הקלטות וסרטונים", "hp-laptop", HP),
  own("security", "אבטחה", "מי ניגש ולאן פונים"),
  copy("security", "אבטחה", "מי ניגש ולאן פונים", "hp-laptop", HP),
  copy("bina-claude", "קלוד דסקטופ", "Claude Desktop, בתוך הלשכה", "hp-laptop", HP),
  copy("bina-claude", "קלוד דסקטופ", "Claude Desktop, בתוך הלשכה", "portable-ubuntu", DELL),
  { id: "recorder", alias: "recorder", name: "הקלטות", desc: "הקלטה בלחיצה — נשמרת ב«קבצים» ומגיעה לכל הסוכנים" },
  copy("cameras", "מצלמות", "תצוגה חיה, צילום והעלאה ל«קבצים»", "hp-laptop", HP),
  copy("my-docs", "מסמכים", "הצעות מחיר, חשבוניות וקבלות", "hp-laptop", HP),
  // another business's office: not the herd's (the home shows it on its office's card); in the search, a chip on its kind's row
  { id: "drive.exampleu", name: "קבצים", desc: "מסמכים · דוגמה",
    remote: { alias: "drive", office: "exampleu", label: "דוגמה", ok: true } },
];

let failed = 0;
const check = (what, ok, got) => {
  console.log(`${ok ? "PASS" : "FAIL"}  ${what}${ok ? "" : `\n      got: ${JSON.stringify(got)}`}`);
  if (!ok) failed++;
};
const ids = (typed) => search(REG, typed).map((m) => m.id);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const alsoOf = (row) => (row.also || []).map((m) => m.id);
const names = (rows) => rows.map((m) => m.name);
const twice = (rows) => names(rows).filter((n, i, a) => a.indexOf(n) !== i);

// nothing typed: ONE row per kind, the copy the home opens — another business's copy of a kind on that kind's row, as
// the desk's dock folds every copy into one tile (msg 918: «אפלקציות כפולות צריכות להיות מקובצות כמו בדסקטופ», DGO-1883)
check("nothing typed: one row per kind, this office's own copy first",
  same(ids(""), ["drive", "security", "bina-claude.hp-laptop", "recorder", "cameras.hp-laptop", "my-docs.hp-laptop"]),
  ids(""));
check("…the HP's and the business's «קבצים» ride the hub's row, in the registry's order",
  same(alsoOf(search(REG, "")[0]), ["drive.hp-laptop", "drive.exampleu"]), alsoOf(search(REG, "")[0]));

// «קבצים»: one row, the hub's own files, every other copy on it — never the same name twice (the owner's photo, 918)
for (const typed of ["", "קבצים", "הקלטות", "קלוד"]) {
  check(`«${typed}»: no name stands twice`, !twice(search(REG, typed)).length, twice(search(REG, typed)));
}
const files = search(REG, "קבצים");
check("«קבצים» opens the hub's own files, the HP's and the business's on its row (msg 3169: the HP's are found)",
  files[0].id === "drive" && same(alsoOf(files[0]), ["drive.hp-laptop", "drive.exampleu"]), files.map((m) => [m.id, alsoOf(m)]));

// the computer's names, both of them: every kind the HP runs, each row opening the HP's copy
for (const typed of ["המחשב הלבן", "HP", "hp"]) {
  const got = ids(typed);
  check(`«${typed}»: the rows of «קבצים» and «אבטחה» open the HP's copy (the kinds the hub runs too)`,
    got.includes("drive.hp-laptop") && got.includes("security.hp-laptop"), got);
  check(`«${typed}»: no row opens an app of the hub itself, nor the Dell's`,
    !got.includes("drive") && !got.includes("security") && !got.includes("bina-claude.portable-ubuntu"), got);
}
check("«Dell» (the English name) opens the Dell's copy, «הדל הישן» too",
  ids("Dell").includes("bina-claude.portable-ubuntu") && ids("הדל הישן").includes("bina-claude.portable-ubuntu"),
  [ids("Dell"), ids("הדל הישן")]);

// a kind whose tile is the HP's (the hub does not run it): its row opens the HP's, the Dell's is its chip
const claude = search(REG, "קלוד");
check("«קלוד»: one row, the HP's, with the Dell's on it",
  same(claude.map((m) => [m.id, alsoOf(m)]), [["bina-claude.hp-laptop", ["bina-claude.portable-ubuntu"]]]),
  claude.map((m) => [m.id, alsoOf(m)]));

// the registry is read, never written: a row is a new object
check("the registry's entries are not marked", REG.every((m) => !("also" in m)), REG.filter((m) => "also" in m));

if (failed) {
  console.log(`\n${failed} failed`);
  process.exit(1);
}
console.log("\nall passed");
