#!/usr/bin/env node
/* test_shade_notes.mjs — the phone's shade shows the OFFICE'S notifications, as the demo he approved (msg 2388,
 * DGO-1883): each under the app it came from, a tap opening where it points, nothing made up.
 *
 *     node platform-base/console/test_shade_notes.mjs
 *
 * Runs the SHIPPED paintNotes (static/app.js), lifted out with the helpers it reads, on a stand-in for the box.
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
const parts = { latinHeavy: constOf("latinHeavy"), hebrewHeavy: constOf("hebrewHeavy"), otherScript: constOf("otherScript"),
  shellLocale: constOf("shellLocale"),
  NOTE_KIND: constOf("NOTE_KIND"), kindOf: constOf("kindOf"), noteWhen: fnOf("noteWhen"), paintNotes: fnOf("paintNotes") };
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) { console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`); process.exit(1); }

const tiles = [{ id: "telegram", name: "טלגרם", icon: "message", group: "תקשורת" },
  { id: "bina", name: "עזריה", icon: "bot", group: "בינה מלאכותית" },
  { id: "browser42.vps1", alias: "browser42", name: "דפדפן הלשכה", icon: "browser", group: "עבודה וקבצים" },
  { id: "alerts", name: "התראות", icon: "bell", group: "ניהול הלשכה" }];
// `t`, `modName` and `SHELL_LANG` are shell-lang.js's (loaded before app.js): Hebrew, or the English office when a case
// says so (DGO-3311)
const paint = (d, withTiles = tiles, en = false) => {
  const box = { innerHTML: "" };
  new Function("box", "d", "homeTiles", "GROUP_HUE", "groupOf", "mIcon", "esc", "t", "modName", "SHELL_LANG",
    `${Object.values(parts).join("\n")}\npaintNotes(box, d);`)(
    box, d, () => withTiles, { "תקשורת": "sky", "עבודה וקבצים": "lime", "ניהול הלשכה": "mark", "בינה מלאכותית": "violet" }, (m) => m.group,
    (n) => `<svg data-ic="${n}"></svg>`, (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;"),
    (he, e) => (en && e ? e : he), (m) => (en && m.name_en) || m.name || "", { en: () => en });
  return box.innerHTML;
};
const cards = (html) => [...html.matchAll(/<a class="sh-note lt" data-hue="([^"]+)"(?: href="([^"]*)")?>.*?data-ic="([^"]+)".*?<small>([^<·]*)/g)]
  .map((m) => ({ hue: m[1], href: m[2] || "", icon: m[3], app: m[4].trim() }));

let bad = 0;
const check = (name, got, want) => {
  if (JSON.stringify(got) !== JSON.stringify(want)) { bad++; console.log(`FAIL  ${name}\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`); }
};
const now = new Date().toISOString();
const notes = [
  { source: "telegram", title: "טלגרם: סוכן הקבוצה לא מקבל הודעות", body: "הודעה 2352 מחכה", link: "/#/m/telegram", last_seen: now },
  { source: "browser42", title: "דפדפן הלשכה — נדרש אדם", body: "the task stalled at capturing and its tab was released", link: "http://console.localhost/a/browser42/", last_seen: now },
  { source: "raphael", title: "רפאל: 5 נפחי נתונים בסיכון", body: "", link: "", last_seen: "2026-10-12T10:00:00Z" },
];
const html = paint({ ok: true, notes });
check("each note under the app it came from; one from no app the office shows is the notifications app's own",
  cards(html).map((c) => [c.app, c.icon, c.hue]), [["טלגרם", "message", "sky"], ["דפדפן הלשכה", "browser", "lime"], ["התראות", "bell", "mark"]]);
check("a tap opens the place in this console the note points to, else the app it came from",
  cards(html).map((c) => c.href), ["#/m/telegram", "#/m/browser42.vps1", "#/m/alerts"]);
check("a body mostly in another script is left out; the title always shows",
  [html.includes("הודעה 2352 מחכה"), html.includes("the task stalled"), html.includes("נדרש אדם")], [true, false, true]);
check("today's note says its time; an older one its date", [/· <span class="num">\d{1,2}:\d{2}<\/span>/.test(html), /<span class="num">12\.10/.test(html)], [true, true]);
check("the list has the demo's heading", html.startsWith('<h2 class="sh-sec">התראות</h2>'), true);
check("none unread is said, never made up", paint({ ok: true, notes: [] }).includes("אין התראות חדשות"), true);
check("no answer from the notifications app is said as that", paint({ ok: false, notes: [] }).includes("ההתראות לא זמינות כרגע"), true);
check("an office without the notifications app still draws a note, linking nowhere it does not have",
  cards(paint({ ok: true, notes: [notes[2]] }, tiles.slice(0, 2))).map((c) => [c.app, c.href]), [["התראות", ""]]);
check("Azaria's agent writes as `bina-ds`: its note stands under Azaria",
  cards(paint({ ok: true, notes: [{ source: "bina-ds", title: "בינה עודכנה והופעלה מחדש", link: "/go/bina" }] })).map((c) => [c.app, c.href]),
  [["עזריה", "#/m/bina"]]);
check("a title is text, never markup", paint({ ok: true, notes: [{ source: "x", title: "<img src=x onerror=1>" }] }).includes("<img"), false);

// AN ENGLISH OFFICE (DGO-3311): the heading, the apps' names and the dates in English, and «another script» is Hebrew there
const enTiles = tiles.map((m) => ({ ...m, name_en: { telegram: "Telegram", bina: "Azaria", "browser42.vps1": "Office browser",
  alerts: "Notifications" }[m.id] }));
const enHtml = paint({ ok: true, notes }, enTiles, true);
check("an English office's list: its heading, and each note under its app's English name",
  [enHtml.startsWith('<h2 class="sh-sec">Notifications</h2>'), cards(enHtml).map((c) => c.app)],
  [true, ["Telegram", "Office browser", "Notifications"]]);
check("…the body left out is the Hebrew one, and the English one shows",
  [enHtml.includes("הודעה 2352 מחכה"), enHtml.includes("the task stalled")], [false, true]);
check("…an older note's date is written in English, day first as the Hebrew office's (en-IL)", /<span class="num">12\/10</.test(enHtml), true);
const digits = { source: "telegram", title: "Disk", body: "91% · 14:05", last_seen: now };
check("a body of neither script (digits, a time) shows in both languages",
  [paint({ ok: true, notes: [digits] }).includes("91% · 14:05"), paint({ ok: true, notes: [digits] }, enTiles, true).includes("91% · 14:05")], [true, true]);
check("…and none unread, or no answer, is said in English",
  [paint({ ok: true, notes: [] }, tiles, true).includes("No new notifications"),
    paint({ ok: false, notes: [] }, tiles, true).includes("Notifications are not available right now")], [true, true]);

console.log(bad ? `test_shade_notes: ${bad} failing` : "test_shade_notes: ok");
process.exit(bad ? 1 : 0);
