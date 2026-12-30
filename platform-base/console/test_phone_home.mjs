#!/usr/bin/env node
/* test_phone_home.mjs — the phone's home as a launcher (the approved simulation, msg 2199; msg 2295, DGO-1883).
 *
 *     node platform-base/console/test_phone_home.mjs
 *
 * Which apps stand on the home and in which folder is static/home-layout.js (test_home_layout.mjs); here is how it is
 * drawn: a cell a place, a folder's tile and its box, and the drawer with every app by its name. A kind this office does
 * not run is left out, never replaced by a guess. This runs the SHIPPED functions, lifted out of static/app.js.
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
  PHONE_SUGGEST: constOf("PHONE_SUGGEST"), kindOf: constOf("kindOf"), pickKinds: fnOf("pickKinds"), homeCell: fnOf("homeCell"),
  folderTile: fnOf("folderTile"), phoneHome: fnOf("phoneHome"), folderBox: fnOf("folderBox"), shellLocale: constOf("shellLocale"),
};
// the arrangement, as it is shipped: no document, so its first half alone; `view` as its second half gives it, nothing kept
const lay = {};
new Function("window", "globalThis", "document", fs.readFileSync(path.join(HERE, "static/home-layout.js"), "utf8"))(lay, lay, undefined);
const viewOf = (saved, groupOf, t) => (kinds) => {
  const list = kinds.map((e) => ({ k: String(e.tile.alias || e.tile.id).split(".")[0], group: groupOf(e.tile), front: e.tile.home === true, folder: e.tile.folder }));
  return lay.HOME_LAYOUT.shown(lay.HOME_LAYOUT.whole(saved, list), list, t);
};
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}
const kind = (id, name, name_en, more) => ({ tile: { id, name, name_en, ...more }, copies: [] });
// shell-lang.js's globals (loaded before app.js), as it answers them: Hebrew, or the English office when a case says so
const lang = (en) => ({ SHELL_LANG: { en: () => en }, t: (he, e) => (en && e ? e : he),
  modName: (m) => (en && m.name_en) || m.name || "" });
// `box`: a folder's id — its box as it is drawn when it opens; none, the home
const home = (kinds, offices, en = false, { saved = null, box = "" } = {}) => { const L = lang(en), group = (m) => m.group || "ניהול הלשכה"; return new Function("kinds", "offices", "homeTile",
  "officesSection", "brandSvg", "esc", "GROUP_HUE", "groupOf", "mIcon", "t", "modName", "SHELL_LANG", "HOME_LAYOUT", "homeModel", "box",
  `${Object.values(parts).join("\n")}\nreturn box ? (folderBox(box) || {}).html : phoneHome(kinds, offices);`)(
  kinds, offices || [], (m) => `<a data-hid="${m.id}">${L.modName(m)}</a>`,
  (title, list) => (list.length ? `<section data-sec="${title}">${list.map((o) => o.id).join(",")}</section>` : ""), () => "",
  (s) => String(s), { "ניהול הלשכה": "mark" }, group, (n) => `<svg data-ic="${n}"></svg>`,
  L.t, L.modName, L.SHELL_LANG, { view: viewOf(saved, group, L.t) }, () => ({ kinds }), box); };
const ids = (html) => [...html.matchAll(/data-hid="([^"]+)"/g)].map((m) => m[1]);
const part = (html, cls) => { const i = html.indexOf(`class="${cls}"`); return i < 0 ? "" : html.slice(i, html.indexOf("</div>", i)); };
// the home's places, in their order: an app's kind, or a folder by its name
const places = (html) => [...html.slice(html.indexOf('class="ph-grid"'), html.indexOf('id="phoneFolder"')).matchAll(/data-key="([^"]+)"[^]*?(?:class="lt-nm">([^<]*)<|data-hid=)/g)].map((m) => m[2] || m[1]);

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) { bad++; console.log(`FAIL  ${name}\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`); }
};

const office = [kind("bina", "עזריה"), kind("drive", "קבצים"), kind("plane", "ניהול פרויקטים"), kind("dashboard", "מרכז הבקרה"),
  kind("recorder", "הקלטות"), kind("telegram", "טלגרם"), kind("browser42", "דפדפן הלשכה"), kind("git", "ניהול גרסאות")];
const html = home(office, [{ id: "vps1", herd: true }, { id: "exampleu", herd: false }]);

check("the home: Azaria, and the folders with everything else — no meetings and no sites here, and nothing in their place",
  places(html), ["bina", "ארגון", "לשכה"]);
check("no second row with no names under it", html.includes("ph-dock"), false);
check("the drawer's suggestions: no mail here, nothing put in its place",
  ids(part(html, "pd-sug")), ["bina", "drive", "plane", "recorder"]);
check("the drawer holds every app, by its Hebrew name",
  ids(part(html, "pd-all")), ["browser42", "recorder", "telegram", "dashboard", "git", "plane", "bina", "drive"]);
check("the drawer ends with the computers, then the linked offices",
  [...html.matchAll(/data-sec="([^"]+)">([^<]*)/g)].map((m) => `${m[1]}:${m[2]}`), ["מחשבי הלשכה:vps1", "לשכות מקושרות:exampleu"]);
check("the drawer starts closed and out of reach", /class="pd"[^>]*\binert\b/.test(html), true);
check("an office with no app at all draws an empty launcher, never an error", places(home([])), []);

// A FOLDER (msg 9475; its tile is the demo's, msg 2388): four of its apps in small, and its box, drawn when it opens
const biz = "ניהול העסק", mgmt = office.concat([kind("computers", "מחשבים"), kind("security", "אבטחה"), kind("apps", "יישומים"),
  kind("settings", "הגדרות"), kind("alerts", "התראות"), kind("meet", "פגישות"), kind("sites", "אתרים"), kind("own", "העסק", "", { group: biz, home: true })]);
const fh = home(mgmt);
check("the business's own app stands on the home itself, after Azaria, the meetings and the sites; then the folders",
  places(fh), ["bina", "meet", "sites", "own", "ארגון", "לשכה"]);
const tileOf = (html, f) => { const i = html.indexOf(`data-folder="${f}"`); return html.slice(i, html.indexOf("</button>", i)); };
check("a folder's tile shows four of its apps in small, in their group's colour",
  [...tileOf(fh, "dgo").matchAll(/<i data-hue="mark"><svg/g)].length, 4);
const fb = home(mgmt, [], false, { box: "dgo" });
check("its box holds every app of it the office runs, each a place with its «−»", [ids(fb), (fb.match(/class="ph-off"/g) || []).length],
  [["dashboard", "recorder", "telegram", "browser42", "git", "computers", "security", "apps", "settings", "alerts"], 10]);
check("…and its name, written over where it stands", /<input class="pf-name" value="לשכה" maxlength="40"/.test(fb), true);
check("a folder has no «−»: it goes when its last app leaves it", (part(fh, "ph-grid"), [...fh.slice(0, fh.indexOf('id="phoneFolder"')).matchAll(/class="ph-off"/g)].length), 4);
check("the box over the home starts closed and out of reach", /class="pf" id="phoneFolder"[^>]*\binert\b/.test(fh), true);
check("a folder that is not there has no box", home(mgmt, [], false, { box: "nope" }), undefined);
const wh = home([kind("bina", "עזריה"), kind("quotes", "Quotes", "", { folder: "Our Apps" }), kind("yard", "The yard", "", { folder: "Our Apps" })]);
check("a folder an app declares (DGO-4636) stands after the DGO's, and the drawer lists its apps still",
  [places(wh), ids(part(wh, "pd-all"))], [["bina", "Our Apps"], ["bina", "quotes", "yard"]]);
const saved = { v: 1, home: ["recorder", { f: "me:1", n: "שלי", a: ["drive", "plane"] }, "bina"], gone: ["telegram"] };
check("as the person arranged it: their order, their folder and its name; what they took off is in the drawer alone",
  [places(home(office, [], false, { saved })), ids(home(office, [], false, { saved, box: "me:1" })), ids(part(home(office, [], false, { saved }), "pd-all")).includes("telegram")],
  [["recorder", "שלי", "bina", "לשכה"], ["drive", "plane"], true]);

// AN ENGLISH OFFICE (DGO-3311, EXW's phone): the folder, the drawer's search and headings in English, and the drawer's
// apps by the English names their tiles show — not by the Hebrew ones underneath
const enOffice = [kind("drive", "קבצים", "Files"), kind("telegram", "טלגרם", "Telegram"), kind("bina", "עזריה", "Azaria"),
  kind("computers", "מחשבים", "Computers"), kind("security", "אבטחה", "Security")];
const en = home(enOffice, [{ id: "vps1", herd: true }, { id: "exampleu", herd: false }], true);
check("an English office's folders are in English, and one word is DGO, never office (msg 4691)", places(en), ["bina", "Organization", "DGO"]);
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
