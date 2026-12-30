#!/usr/bin/env node
/* test_home_layout.mjs — what stands on the phone's home, and how a person's own arrangement of it is kept (msg 9475).
 *
 *     node platform-base/console/test_home_layout.mjs
 *
 * The SHIPPED static/home-layout.js, its first half: the default, the merge of what a person arranged with what the DGO
 * runs now, and each act a hand does. No browser. Exampleu's list is the one its console answered on 2026-12-29. */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const root = {};
new Function("window", "globalThis", "document", fs.readFileSync(path.join(HERE, "static/home-layout.js"), "utf8"))(root, root, undefined);
const H = root.HOME_LAYOUT;
let bad = 0;
const check = (name, got, want) => {
  if (JSON.stringify(got) === JSON.stringify(want)) return;
  bad++; console.log(`FAIL  ${name}\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`);
};
const he = (h) => h, en = (h, e) => e;
const draw = (l, list, t = he) => H.shown(l, list, t).map((n) => (n.f ? `${n.name}(${n.apps.join(" ")})` : n.k));
const AI = "בינה מלאכותית", BIZ = "ניהול העסק", WORK = "עבודה וקבצים", TALK = "תקשורת", WEB = "העסק ברשת", ADMIN = "ניהול הלשכה", DEV = "פיתוח ואוטומציות";
const exampleu = [["bina", AI], ["bina-claude", AI], ["drive", WORK], ["security", ADMIN], ["recorder", TALK], ["azaria-group", TALK], ["digital-assets", BIZ],
  ["obsidian", WORK], ["sites", WEB], ["any-concurrency", DEV], ["alerts", ADMIN], ["assets", BIZ, 1], ["examplem", BIZ, 1], ["app-management", ADMIN],
  ["computers", ADMIN], ["data-management", ADMIN], ["connections", ADMIN], ["dgo-extend", ADMIN], ["archify", DEV], ["settings", ADMIN], ["ollama", AI],
  ["plane", WORK], ["meet", TALK], ["meet-zoom", TALK], ["zoom-desktop", TALK], ["hear", AI], ["n8n", DEV], ["browser42", WORK]]
  .map(([k, group, front]) => ({ k, group, front: !!front }));

// ── the default ──
const first = H.whole(null, exampleu);
check("Exampleu: Azaria, the meetings, the sites, its own two, and three folders that hold everything else", draw(first, exampleu), ["bina", "meet", "sites", "assets", "examplem",
  "ארגון(drive azaria-group digital-assets plane)", "עבודה(bina-claude recorder obsidian meet-zoom zoom-desktop hear browser42)",
  "לשכה(security any-concurrency alerts app-management computers data-management connections dgo-extend archify settings ollama n8n)"]);
const all = (l) => l.home.flatMap((n) => (n.f ? n.a : [n])).concat(l.gone);
check("every app stands in one place, and none is lost", [all(first).length, new Set(all(first)).size], [exampleu.length, exampleu.length]);
check("an English DGO's folders", H.shown(first, exampleu, en).filter((n) => n.f).map((n) => n.name), ["Organization", "Work", "DGO"]);
const small = [{ k: "bina", group: AI }, { k: "settings", group: ADMIN }];
check("a small DGO has only the folders it has apps for", draw(H.whole(null, small), small), ["bina", "לשכה(settings)"]);
check("no app at all is an empty home, never an error", draw(H.whole(null, []), []), []);
check("a word no group knows is «עבודה»", H.place({ k: "x", group: "יישומים נוספים" }), "work");
const named = [{ k: "quotes", group: BIZ, folder: "Our Apps" }, { k: "drive", group: WORK, folder: "Our Apps" }, { k: "bina", group: AI }];
check("an app that names its folder stands in it alone, after the DGO's folders (DGO-4636)", draw(H.whole(null, named), named), ["bina", "Our Apps(quotes drive)"]);
check("`home` wins over `folder`", H.place({ k: "x", group: BIZ, folder: "Our Apps", front: true }), "");

// ── the acts ──
const before = JSON.stringify(first);
check("an app goes before another", draw(H.put(first, "examplem", { before: "meet" }), exampleu).slice(0, 5), ["bina", "examplem", "meet", "sites", "assets"]);
check("…and to the end with none named", draw(H.put(first, "bina"), exampleu).at(-1), "bina");
check("out of a folder to the home, before a folder", draw(H.put(first, "drive", { before: "f:org" }), exampleu).slice(4, 7), ["examplem", "drive", "ארגון(azaria-group digital-assets plane)"]);
check("into a folder, last", draw(H.put(first, "sites", { into: "org" }), exampleu)[4], "ארגון(drive azaria-group digital-assets plane sites)");
check("…and before one of its apps", draw(H.put(first, "sites", { into: "org", before: "plane" }), exampleu)[4], "ארגון(drive azaria-group digital-assets sites plane)");
check("inside its own folder an app changes its place", draw(H.put(first, "plane", { into: "org", before: "drive" }), exampleu)[5], "ארגון(plane drive azaria-group digital-assets)");
check("a folder moves whole", draw(H.moveFolder(first, "dgo", "bina"), exampleu)[0].slice(0, 5), "לשכה(");
check("a folder dropped on its own place stays", draw(H.moveFolder(first, "org", "f:org"), exampleu), draw(first, exampleu));
const two = H.join(first, "assets", "examplem", "ניהול העסק");
check("an app on an app is a folder of the two, where the other stood", draw(two, exampleu)[3], "ניהול העסק(assets examplem)");
check("a second new folder has an id of its own", H.join(two, "meet", "sites", "").home.filter((n) => n.f && n.f.startsWith("me:")).map((n) => n.f), ["me:2", "me:1"]);
check("…and with no name it is «תיקייה»", draw(H.join(first, "meet", "sites", ""), exampleu)[1], "תיקייה(meet sites)");
check("an app on itself changes nothing", draw(H.join(first, "meet", "meet", "x"), exampleu), draw(first, exampleu));
const abc = [{ k: "a" }, { k: "b" }, { k: "c" }];
check("a folder's only app, put back in it, keeps the folder in its place",
  draw(H.put({ v: 1, home: ["a", { f: "org", n: "שלי", a: ["b"] }, "c"], gone: [] }, "b", { into: "org" }), abc), ["a", "שלי(b)", "c"]);
check("a folder left with no app is gone", draw(H.put({ v: 1, home: ["a", { f: "org", a: ["b"] }], gone: [] }, "b", { before: "a" }), abc), ["b", "a"]);
check("a folder takes a name", draw(H.rename(first, "org", "  הבית שלי "), exampleu)[5].slice(0, 9), "הבית שלי(");
check("…an empty one gives it back its own", draw(H.rename(H.rename(first, "org", "אחר"), "org", ""), exampleu)[5].slice(0, 6), "ארגון(");
check("…and its own name is not kept as one, so it follows the DGO's language", H.rename(first, "org", "ארגון").home.find((n) => n.f === "org").n, undefined);
check("the acts never change what they were given", JSON.stringify(first), before);

// ── what was arranged, and what the DGO runs now ──
const mine = H.off(H.put(first, "plane", { before: "bina" }), "hear");
check("an app taken off is not on the home, and does not come back by itself", draw(H.whole(mine, exampleu), exampleu).join().includes("hear"), false);
check("…until it is put back", H.put(mine, "hear").gone, []);
const less = exampleu.filter((e) => e.k !== "meet" && e.group !== DEV);
check("an app whose computer is off is not drawn, and keeps its place",
  [draw(H.whole(mine, less), less).includes("meet"), draw(H.whole(mine, exampleu), exampleu).slice(0, 3)], [false, ["plane", "bina", "meet"]]);
const more = exampleu.concat([{ k: "loans", group: BIZ, front: true }, { k: "music", group: AI }, { k: "quotes", group: BIZ, folder: "Our Apps" }]);
const later = draw(H.whole(mine, more), more);
check("an app installed later stands where the default puts it: the business's after the apps, another in its folder, a folder of its own last",
  [later[6], later.find((x) => x.startsWith("עבודה")).endsWith("browser42 music)"), later.at(-1)], ["loans", true, "Our Apps(quotes)"]);
const bare = { v: 1, home: ["bina"], gone: all(first).filter((k) => k !== "bina") }, plus = exampleu.concat([{ k: "music", group: AI }]);
check("…and in a folder made again when the person has none", draw(H.whole(bare, plus), plus), ["bina", "עבודה(music)"]);
check("what is not an arrangement is the default",
  [null, {}, { v: 2, home: [] }, { v: 1, home: [1] }, { v: 1, home: [{ f: "x" }] }, { v: 1, home: [], gone: "x" }].map((x) => JSON.stringify(H.whole(x, exampleu)) === before), Array(6).fill(true));

console.log(bad ? `test_home_layout: ${bad} failing` : "test_home_layout: ok");
process.exit(bad ? 1 : 0);
