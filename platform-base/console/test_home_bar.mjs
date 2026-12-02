#!/usr/bin/env node
/* test_home_bar.mjs — the phone home's bar (msg 2062, DGO-1883): where it routes, and when it is there at all.
 *
 *     node platform-base/console/test_home_bar.mjs
 *
 * The bar only ROUTES to the office's real screens: its words to the agent's own tile (the copy the home opens), its
 * mic to the app that holds the bottom bar's centre (`tab: "center"`, the recorder) at that app's `go`. Each half is
 * there only when its app is, as the home has no tile for an app the office does not run. This runs the SHIPPED
 * functions, lifted out of static/app.js, over a set of tiles, and reads the markup they build.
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
  CENTER_GO: constOf("CENTER_GO"), CENTER_VIDEO: constOf("CENTER_VIDEO"), HOME_BAR_AGENT: constOf("HOME_BAR_AGENT"), kindOf: constOf("kindOf"),
  ownHerd: constOf("ownHerd"), remoteInfo: fnOf("remoteInfo"), rather: fnOf("rather"), homeModel: fnOf("homeModel"),
  remoteTip: fnOf("remoteTip"), brandSvg: fnOf("brandSvg"), homeBar: fnOf("homeBar"),
};
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}
const AGENT = (parts.HOME_BAR_AGENT.match(/"([^"]+)"/) || [])[1];
const bar = (MODULES) => new Function("MODULES", "mIcon", "esc", "document",
  `${Object.values(parts).join("\n")}\nreturn homeBar(homeModel().kinds);`)(
  MODULES, (n) => `<svg data-icon="${n}"></svg>`, (s) => String(s), { getElementById: () => null });
const hrefs = (html) => [...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1]);

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) bad++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `\n        got  ${JSON.stringify(got)}\n        want ${JSON.stringify(want)}`}`);
};
const T = (id, extra = {}) => ({ id, name: id, icon: "x", group: "ניהול העסק", ...extra });
const agent = (extra = {}) => T(AGENT, { alias: AGENT, name: "the-agent", icon: "bot", ...extra });
const H = (kind, office, extra = {}) => T(`${kind}.${office}`, { alias: kind, remote: { office, label: office, herd: true, ...extra } });

check("the words open the agent's own tile, the mic the centre's `go`, the camera its `video`",
  hrefs(bar([agent(), T("t-rec", { tab: "center", icon: "mic" }), T("t-files", { tab: true })])), [`#/m/${AGENT}`, "#/m/t-rec/go", "#/m/t-rec/video"]);
check("…the mic is drawn with the centre app's own glyph",
  bar([agent(), T("t-rec", { tab: "center", icon: "mic" })]).includes('data-icon="mic"'), true);
check("no centre app: the words alone, no mic", hrefs(bar([agent(), T("t-files", { tab: true })])), [`#/m/${AGENT}`]);
check("no agent of this business: no bar at all, even with the recorder", bar([T("t-rec", { tab: "center" })]), "");
check("another business's agent is its office's, never this home's bar",
  bar([T(`${AGENT}.client`, { alias: AGENT, remote: { office: "client" } }), T("t-rec", { tab: "center" })]), "");
check("the agent's copy is the home's: this office's own, wherever it stands",
  hrefs(bar([H(AGENT, "mac"), agent()]))[0], `#/m/${AGENT}`);
check("…else a machine of the herd whose office answers",
  hrefs(bar([H(AGENT, "mac", { ok: false }), H(AGENT, "dell")]))[0], `#/m/${AGENT}.dell`);
check("the line names the agent by its tile's name", bar([agent()]).includes("כתבו לthe-agent, או דברו איתו"), true);
check("the camera stands beside the mic, as the demo's (msg 2392): two actions, the camera last, on its own round",
  [...bar([agent(), T("t-rec", { tab: "center", icon: "mic" })]).matchAll(/class="(hb-act[^"]*)"[^>]*><svg data-icon="([^"]+)"/g)].map((m) => `${m[1]}:${m[2]}`),
  ["hb-act:mic", "hb-act hb-vid:video"]);
check("no centre app: no camera either", bar([agent()]).includes("hb-vid"), false);

console.log(`test_home_bar: ${bad ? bad + " FAILED" : "ok"}`);
process.exit(bad ? 1 : 0);
