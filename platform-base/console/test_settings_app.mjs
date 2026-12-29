#!/usr/bin/env node
/* test_settings_app.mjs — «הגדרות», the DGO's one Settings app (static/settings-app.js, DGO-2686/3955), and the rings it
 * turns on (static/app.js, DGO-3956). Runs the SHIPPED code: the model over made-up answers, in both languages.
 *
 *     node platform-base/console/test_settings_app.mjs
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const read = (f) => fs.readFileSync(path.join(HERE, "static", f), "utf8");
let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) { bad++; console.log(`FAIL  ${name}\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`); }
};

const answers = {
  conns: { connections: [{ id: "a", group: "Infra & Edge", status: "healthy", title: "Edge", title_he: "כניסה" }, { id: "b", group: "Infra & Edge", status: "unset", title: "Mail" }, { id: "c", group: "Custom (user-added)", status: "broken", title: "X" }] },
  apps: { counts: { running: 40, total: 55 } }, ents: { entities: [1, 2] },
  herd: { computers: [{ local: true, office: "hp" }, { office: "dell", label: "Dell", gives: { machine: true } }, { office: "exw", label: "EXW" }] },
  lang: { active: "he", available: [{ code: "he", label: "עברית", label_en: "Hebrew" }, { code: "en", label: "English", label_en: "English" }] },
  office: { office: { hue: "sky" }, installed: true }, ver: { version: "v0.4.5" },
  vers: { follow: "dgo-stable", here: "hp-dgo", offices: [{ here: true, name: "hp", behind: 3, batches_behind: 1 }], follow_state: { last_result: "blocked", last_at: "2026-12-24T01:00:00Z" } },
};
function app(en) {
  const window = { t: (he, e) => (en ? e : he), modName: (m) => (en ? m.name_en : m.name), modDesc: (m) => (en ? m.desc_en : m.desc),
    groupName: (g) => (en ? "DGO management" : g), location: { host: "x" }, addEventListener() {} };
  window.parent = window;
  new Function("window", "document", "location", "localStorage", read("settings-app.js"))(window, { documentElement: { classList: { contains: () => false } } }, window.location, {});
  const S = window.BinaSettings;
  for (const [k, body] of Object.entries(answers)) S._data[k] = { st: "ok", body, at: Date.now() };
  return S;
}
const mods = [{ id: "accounts", name: "חשבונות", name_en: "Accounts", desc: "מי נכנס", desc_en: "Who enters" }, { id: "computers", name: "מחשבים", name_en: "Computers" },
  { id: "connections", name: "סודות", name_en: "Secrets" }, { id: "drive.dell", name: "קבצים", name_en: "Files", remote: { office: "dell", herd: true, label: { he: "דל", en: "Dell" }, mark: { color: "plum", animal: "fox" } } }];
let on = false;
const ctx = { modules: mods, groups: ["ניהול הלשכה"], groupOf: () => "ניהול הלשכה", me: { name: "Owner", groups: ["admins"] }, signout: "https://sso.x/out", icon: () => "<svg></svg>",
  theme: { get: () => "midnight", set() {} }, rings: { get: () => on, set: (v) => { on = v; }, own() {} } };
const words = (P) => Object.values(P).flatMap((p) => [p.title, p.sub, p.lead, ...p.groups.flatMap((g) => [g.head, g.note, ...g.rows.flatMap((r) => [r.t, r.s, r.v, r.said, r.off, r.app, r.label])])]).filter(Boolean).map(String);

const conns = { connections: ["healthy", "unset", "missing", "needs_action", "degraded"].map((status, i) => ({ id: String(i), group: "Apps & Data", status, title: status })) };
{ const S = app(false); S._data.conns = { st: "ok", body: conns, at: Date.now() }; const p = S._model(ctx).connections;
  check("a connection that is not set up is «no key», one that needs a hand is not", [p.meter.ok, p.meter.no, p.meter.bad], [1, 2, 2]); }
{ const S = app(false); S._data.office = { st: "ok", body: { office: {}, installed: true }, at: Date.now() };
  check("a colour nobody chose is not shown as chosen", S._model(ctx).appearance.groups.flatMap((g) => g.rows).find((r) => r.k === "hues").value, ""); }
{ const S = app(false); S._data.herd = undefined; const p = S._model({ ...ctx, modules: mods.filter((m) => m.id !== "computers") }).computers;
  check("an app that is not here is said to be not here, not awaited", [p.sub, p.groups[0].rows[0].v], ["לא פועל בלשכה הזאת", "לא פועל בלשכה הזאת"]); }
// a reset of bare elements that weighs as much as a class takes the fill and the padding off every component that is a button
check("the page's resets weigh nothing", read("settings-app.css").split("\n").filter((l) => /^\.st\s+(:is\()?button\b.*(background:none|font:inherit)/.test(l)), []);
const he = app(false)._model(ctx), en = app(true)._model(ctx);
check("six sections, in the approved simulation's order", ["accounts", "connections", "apps", "computers", "appearance", "updates"].every((id) => he[id] && he[id].groups.length), true);
check("an English DGO reads no Hebrew in any row (its own language's name apart)", words(en).filter((w) => /[א-ת]/.test(w.replace("עברית", ""))), []);
check("the same pages in both languages", Object.keys(en), Object.keys(he));
const row = (P, page, t) => P[page].groups.flatMap((g) => g.rows).find((r) => r.t === t);
check("one place for the accounts, the language and the DGO's colour (dgo101 05:56–06:16)", [!!row(he, "accounts", "חשבונות"), row(he, "appearance", "שפת הלשכה").value, row(he, "appearance", "צבע הלשכה").value], ["" !== "", "he", "sky"].map((v, i) => (i ? v : true)));
const ring = row(he, "appearance", "מסגרת בצבע המחשב");
check("the rings are a switch, off until a person turns them on", [ring.k, ring.on, (ring.set(true), row(app(false)._model(ctx), "appearance", "מסגרת בצבע המחשב").on)], ["switch", false, true]);
check("a secret is its title and its state, never a value", JSON.stringify(he["conn-0"]).includes("password"), false);
check("a stopped round is said, with the changes that wait", [he.updates.upd.stopped, he.updates.badge], [true, 1]);
check("search finds a setting by another word for it", [app(false)._search(he, "dark").some((x) => x.r && x.r.k === "theme"), app(false)._search(he, "צבע").some((x) => x.r && x.r.k === "hues")], [true, true]);

// ── the rings (app.js) ──
const src = read("app.js");
const fnOf = (name) => { const i = src.indexOf(`function ${name}(`); return src.slice(i, src.indexOf("\n}\n", i) + 2); };
const R = new Function("remoteInfo", "esc", "ownHerd", "MODULES", `let OWN_HUE = "sky";\n${(src.match(/^const RING_HUES = .*$/m) || [""])[0]}\n${fnOf("ringHues")}\n${fnOf("ringCopies")}\n${fnOf("ringHtml")}\n${fnOf("ringPart")}\nreturn { ringCopies, ringHtml, ringPart, ringHues };`)(
  (m) => (m.remote ? { office: m.remote.office, hue: m.remote.mark.color, off: m.remote.ok === false } : null), String, (m) => m.remote.herd !== false, []);
const own = { id: "drive" }, dell = { id: "drive.dell", remote: { office: "dell", mark: { color: "plum" } } }, vps = { id: "drive.vps1", remote: { office: "vps1", ok: false, mark: { color: "lime" } } };
check("one arc per computer, this DGO's own first, in one order whichever copy the tile opens", [R.ringCopies(vps, [own, dell, vps]).map((m) => m.id), R.ringCopies(own, null).map((m) => m.id)], [["drive", "drive.dell", "drive.vps1"], ["drive"]]);
check("each arc wears its DGO's colour by name, and one that does not answer says so", [...R.ringHtml([own, dell, vps]).matchAll(/data-office-hue="(\w+)"( class="off")?/g)].map((m) => m[1] + (m[2] ? "-off" : "")), ["sky", "plum", "lime-off"]);
const mk = (office, color, herd) => ({ id: "x." + office, remote: { office, herd, mark: { color } } });
check("two of the business's computers never wear one colour, and a mark that is free keeps its own", [...R.ringHues([mk("dell", "blue"), mk("mac", "lime"), mk("vps1", "sky"), mk("client", "sky", false), mk("vps1", "sky")], "grey")],
  [["", "grey"], ["dell", "violet"], ["mac", "lime"], ["vps1", "sky"]]);
const box = { left: 0, top: 0, width: 56, height: 56 };
check("a press on an arc is that computer; in the middle, all of them", [R.ringPart(28, 28, box, 2), R.ringPart(56, 28, box, 2), R.ringPart(0, 28, box, 2), R.ringPart(28, 90, box, 2)], [-1, 0, 1, -1]);
check("a press on the app's name is the app, not a computer", [R.ringPart(40, 64, box, 2), R.ringPart(10, 70, box, 3)], [-1, -1]);
check("a DGO with no colour of its own yet leaves the others theirs and takes a free one", [...R.ringHues([mk("hp", "grey"), mk("mac", "lime")], "")], [["", "sky"], ["hp", "grey"], ["mac", "lime"]]);
check("…and is first at it, before a mark that was taken", [...R.ringHues([mk("dell", "blue"), mk("mac", "lime"), mk("vps1", "sky")], "")], [["", "grey"], ["dell", "violet"], ["mac", "lime"], ["vps1", "sky"]]);

console.log(bad ? `test_settings_app: ${bad} FAILED` : "test_settings_app: ok");
process.exit(bad ? 1 : 0);
