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
};
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}
const kind = (id, name) => ({ tile: { id, name }, copies: [] });
const home = (kinds, offices) => new Function("kinds", "offices", "homeTile", "officesSection", "brandSvg", "esc", "GROUP_HUE",
  "groupOf", "mIcon", `${Object.values(parts).join("\n")}\nreturn phoneHome(kinds, offices);`)(
  kinds, offices || [], (m) => `<a data-hid="${m.id}">${m.name}</a>`,
  (title, list) => (list.length ? `<section data-sec="${title}">${list.map((o) => o.id).join(",")}</section>` : ""), () => "",
  (s) => String(s), { "ניהול הלשכה": "mark" }, () => "ניהול הלשכה", (n) => `<svg data-ic="${n}"></svg>`);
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
const mgmt = office.concat([kind("computers", "מחשבים"), kind("security", "אבטחה"), kind("apps", "אפליקציות"),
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

console.log(bad ? `test_phone_home: ${bad} failing` : "test_phone_home: ok");
process.exit(bad ? 1 : 0);
