#!/usr/bin/env node
/* test_phone_home.mjs — the phone's home as a launcher (the approved simulation, msg 2199; msg 2295, DGO-1883).
 *
 *     node platform-base/console/test_phone_home.mjs
 *
 * The grid, the dock and the drawer's suggestions are the simulation's lists, by kind: a kind this office does not run
 * is left out (never replaced by a guess), an alternative kind stands in where the list names one, and the drawer holds
 * every app by its name. This runs the SHIPPED functions, lifted out of static/app.js, and reads the markup they build.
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
const constOf = (name) => (src.match(new RegExp(`^const ${name} = [^;]*;$`, "m")) || [""])[0];
const parts = {
  PHONE_FOLDER: constOf("PHONE_FOLDER"),
  PHONE_GRID: constOf("PHONE_GRID"), PHONE_DOCK: constOf("PHONE_DOCK"), PHONE_SUGGEST: constOf("PHONE_SUGGEST"),
  kindOf: constOf("kindOf"), pickKinds: fnOf("pickKinds"), folderTile: fnOf("folderTile"), phoneHome: fnOf("phoneHome"),
  shellLocale: constOf("shellLocale"),
};
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}
const kind = (id, name, name_en) => ({ tile: { id, name, name_en }, copies: [] });
// shell-lang.js's globals (loaded before app.js), as it answers them: Hebrew, or the English office when a case says so
const lang = (en) => ({ SHELL_LANG: { en: () => en }, t: (he, e) => (en && e ? e : he),
  modName: (m) => (en && m.name_en) || m.name || "" });
const home = (kinds, offices, en = false) => { const L = lang(en); return new Function("kinds", "offices", "homeTile",
  "officesSection", "brandSvg", "esc", "GROUP_HUE", "groupOf", "mIcon", "t", "modName", "SHELL_LANG",
  `${Object.values(parts).join("\n")}\nreturn phoneHome(kinds, offices);`)(
  kinds, offices || [], (m) => `<a data-hid="${m.id}">${L.modName(m)}</a>`,
  (title, list) => (list.length ? `<section data-sec="${title}">${list.map((o) => o.id).join(",")}</section>` : ""), () => "",
  (s) => String(s), { "ניהול הלשכה": "mark" }, () => "ניהול הלשכה", (n) => `<svg data-ic="${n}"></svg>`,
  L.t, L.modName, L.SHELL_LANG); };
const ids = (html) => [...html.matchAll(/data-hid="([^"]+)"/g)].map((m) => m[1]);
const part = (html, cls) => { const i = html.indexOf(`class="${cls}"`); return i < 0 ? "" : html.slice(i, html.indexOf("</div>", i)); };

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) { bad++; console.log(`FAIL  ${name}\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`); }
};

const office = [kind("bina", "עזריה"), kind("drive", "קבצים"), kind("plane", "ניהול פרויקטים"), kind("dashboard", "מרכז הבקרה"),
  kind("recorder", "הקלטות"), kind("telegram", "טלגרם"), kind("browser42", "דפדפן הלשכה"), kind("git", "ניהול גרסאות")];
const html = home(office, [{ id: "vps1", herd: true }, { id: "exampleu", herd: false }]);

check("the grid: the simulation's order, the kinds this office runs, «plane» standing in for «project-pln»",
  ids(part(html, "ph-grid")), ["dashboard", "plane", "drive", "telegram"]);
check("the dock: the simulation's four where they run (no Azaria-in-the-group here)",
  ids(part(html, "ph-dock")), ["bina", "recorder", "browser42"]);
check("the drawer's suggestions: no mail here, nothing put in its place",
  ids(part(html, "pd-sug")), ["bina", "drive", "plane", "recorder"]);
check("the drawer holds every app, by its Hebrew name",
  ids(part(html, "pd-all")), ["browser42", "recorder", "telegram", "dashboard", "git", "plane", "bina", "drive"]);
check("the drawer ends with the computers, then the linked offices",
  [...html.matchAll(/data-sec="([^"]+)">([^<]*)/g)].map((m) => `${m[1]}:${m[2]}`), ["מחשבי הלשכה:vps1", "לשכות מקושרות:exampleu"]);
check("the drawer starts closed and out of reach", /class="pd"[^>]*\binert\b/.test(html), true);
check("an office running none of the simulation's apps draws an empty launcher, never an error",
  ids(part(home([kind("git", "ניהול גרסאות")]), "ph-grid")), []);

// «ניהול הלשכה» is a folder, as the demo's (msg 2388): in the grid's ninth place, four of its apps in small on its tile,
// and every app of its list the office runs inside it, in the list's order; one such app is that app's own tile, none
// is nothing — never an empty folder
const mgmt = office.concat([kind("computers", "מחשבים"), kind("security", "אבטחה"), kind("apps", "יישומים"),
  kind("settings", "הגדרות מסוף"), kind("alerts", "התראות")]);
const fh = home(mgmt);
check("the folder stands in the grid where the demo has it, between the automations and the next tiles",
  [...part(fh, "ph-grid").matchAll(/data-hid="([^"]+)"|class="lt pf-tile"/g)].map((m) => m[1] || "folder"),
  ["dashboard", "plane", "drive", "telegram", "folder"]);
check("its tile shows four of its apps in small, in their group's colour",
  [...fh.matchAll(/<i data-hue="mark"><svg data-ic="([^"]+)"/g)].map((m) => m[1]).length, 4);
check("it opens over the home holding every app of its list the office runs, in the list's order",
  ids(fh.slice(fh.indexOf('class="pf-grid"'))).slice(0, 5), ["computers", "security", "apps", "settings", "alerts"]);
check("the folder starts closed and out of reach", /class="pf"[^>]*\binert\b/.test(fh), true);
const one = home(office.concat([kind("computers", "מחשבים")]));
check("one app of the folder's list is that app's own tile, and no folder", [ids(part(one, "ph-grid")).includes("computers"),
  one.includes("pf-tile"), one.includes('id="phoneFolder"')], [true, false, false]);
check("an office running none of the folder's list has no folder", [html.includes("pf-tile"), html.includes('id="phoneFolder"')], [false, false]);
// «הטלפון» (DGO-3686) is the folder's, beside «מחשבים»: measured on the Android app 2026-12-18, the console's /api/modules
// listed it and the home did not draw it — only the drawer did
const core = [kind("computers", "מחשבים"), kind("connections", "סודות"), kind("apps", "יישומים"), kind("settings", "הגדרות מסוף"),
  kind("dgo-extend", "הרחבת הלשכה"), kind("alerts", "התראות"), kind("phone", "הטלפון")];
const ch = home(core);
check("a phone's own office: «הטלפון» is in the folder, right after the computers",
  ids(ch.slice(ch.indexOf('class="pf-grid"'))).slice(0, 7), ["computers", "phone", "connections", "apps", "settings", "dgo-extend", "alerts"]);

// AN ENGLISH OFFICE (DGO-3311, EXW's phone): the folder, the drawer's search and headings in English, and the drawer's
// apps by the English names their tiles show — not by the Hebrew ones underneath
const enOffice = [kind("drive", "קבצים", "Files"), kind("telegram", "טלגרם", "Telegram"), kind("bina", "עזריה", "Azaria"),
  kind("computers", "מחשבים", "Computers"), kind("security", "אבטחה", "Security")];
const en = home(enOffice, [{ id: "vps1", herd: true }, { id: "exampleu", herd: false }], true);
check("an English office's folder is «DGO admin» (one word is DGO, never office — msg 4691), on it and over the home",
  [/class="lt-nm">DGO admin</.test(en), en.includes('aria-label="DGO admin"'), en.includes("ניהול הלשכה")], [true, true, false]);
check("…its drawer lists every app by its English name", ids(part(en, "pd-all")), ["bina", "computers", "drive", "security", "telegram"]);
check("…and its search and headings are English, with no Hebrew left in the launcher",
  [en.includes("Search the DGO"), [...en.matchAll(/data-sec="([^"]+)"/g)].map((m) => m[1]), /[֐-׿]/.test(en)],
  [true, ["The DGO's computers", "Linked DGOs"], false]);

// The launcher takes the home's sections off a phone only where it is drawn beside them: an office's page is `at-home`
// too and its whole body is an `.lh` (officePage) — a rule hiding every `#content>.lh` showed «המחשב הלבן» on the
// owner's phone as its title alone (DGO-2771)
const css = fs.readFileSync(path.join(HERE, "static/style.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const lhOf = /#content\s*>\s*\.lh(?![\w-])/;
const hides = [...css.matchAll(/([^{}]*)\{[^}]*display\s*:\s*none/g)]
  .flatMap((m) => m[1].split(",").map((s) => s.trim()).filter((s) => lhOf.test(s)));
check("a phone hides the home's sections only beside the launcher, never an office's page",
  [hides.length > 0, hides.filter((s) => !s.includes(":has(~.ph)")), fnOf("officePage").includes('class="lh lh-office"')],
  [true, [], true]);

console.log(bad ? `test_phone_home: ${bad} failing` : "test_phone_home: ok");
process.exit(bad ? 1 : 0);
