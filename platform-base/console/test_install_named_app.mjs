#!/usr/bin/env node
/* test_install_named_app.mjs — on a fresh office, an address that names a running app opens that app, not the wizard.
 *
 *     node platform-base/console/test_install_named_app.mjs
 *
 * The phone's «הרחבת לשכה» button opens `/#/m/dgo-extend`. On a phone that was never set up as an office of its own the
 * server answers `/` with the wizard, and the wizard drew itself over the address (DGO-4040). This runs the SHIPPED
 * function out of static/install.js, and asks that the page's own start goes through it.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(process.env.CONSOLE_INSTALL || path.join(HERE, "static/install.js"), "utf8");
const start = src.indexOf("async function namedApp(");
const body = start < 0 ? "" : src.slice(start, src.indexOf("\n}\n", start) + 2);
let bad = 0;
const ok = (what, cond) => { console.log(`${cond ? "ok  " : "FAIL"} ${what}`); if (!cond) bad++; };
ok("install.js has namedApp()", !!body);
if (body) {
  let asked = 0;
  const run = (hash, answer) => {
    const fetch = async () => { asked++; if (answer instanceof Error) throw answer; return answer; };
    return new Function("fetch", `${body}; return namedApp;`)(fetch)(hash);
  };
  const list = { ok: true, json: async () => ({ modules: [{ id: "apps" }, { id: "dgo-extend" }, { id: "drive.vps1" }] }) };
  ok("a running app's address leaves the wizard", await run("#/m/dgo-extend", list) === "/open#/m/dgo-extend");
  ok("the address keeps what follows the app", await run("#/m/dgo-extend/connect?x=1", list) === "/open#/m/dgo-extend/connect?x=1");
  ok("a linked office's app too, by its whole name", await run("#/m/drive.vps1/files", list) === "/open#/m/drive.vps1/files");
  ok("an app nobody runs stays in the wizard", await run("#/m/mail", list) === "" && await run("#/m/drive", list) === "");
  ok("a list that failed stays in the wizard", await run("#/m/dgo-extend", new Error("down")) === "" && await run("#/m/dgo-extend", { ok: false }) === "");
  asked = 0;
  ok("the plain address asks nothing", await run("", list) === "" && await run("#/", list) === "" && asked === 0);
}
ok("the page's start goes through it", /namedApp\(location\.hash\)/.test(src) && !/\n(?:};|.*};)\nrender\(\);\n/.test(src));
// the page's own two ways in: its load, and an address that changes under it — never in the middle of an install
const tail = src.slice(src.indexOf("async function start("));
const page = async (st, hash) => {
  let went = "", drawn = 0, onhash = null;
  const location = { hash: "", replace: (to) => { went = to; } };
  const namedApp = async (h) => (h === "#/m/dgo-extend" ? "/open" + h : "");
  new Function("st", "location", "namedApp", "render", "addEventListener", tail)(st, location, namedApp, () => { drawn++; }, (e, f) => { onhash = f; });
  await new Promise(r => setTimeout(r)); location.hash = hash; onhash(); await new Promise(r => setTimeout(r));
  return { went, drawn };
};
if (src.includes("async function start(")) {
  ok("an address that changes under the wizard opens the app", (await page({}, "#/m/dgo-extend")).went === "/open#/m/dgo-extend");
  ok("an install under way is not left", (await page({ installing: true }, "#/m/dgo-extend")).went === "");
  ok("the last screen's own way out stays its own", (await page({ done: true }, "#/m/dgo-extend")).went === "");
  ok("a plain load draws the wizard", (await page({ installing: true }, "")).drawn === 1);
} else ok("the page starts in start()", false);
// the last button: an office that installed the world opens by it (DGO-4671), and any other on its apps, as ever
const last = src.slice(src.indexOf('$("#next").onclick = () => {'), src.indexOf('$("#back").onclick')), button = {}, press = (results) => {
  const went = [], location = { hash: "", replace: (to) => went.push(to), reload() { went.push("reload " + this.hash); } };
  new Function("$", "st", "location", "S_TERMS", "S_APPS", "S_INSTALL", "S_PEOPLE", last)(() => button, { step: 9, done: true, results }, location, 1, 2, 9, 3); button.onclick(); return went.join();
};
ok("a new office with the world opens at the way in", press({ skycity: { st: "ok" } }) === "/start");
ok("one without it, or where it was not installed, opens on its apps", press({}) === "reload #/m/apps" && press({ skycity: { st: "bad" } }) === "reload #/m/apps");
process.exit(bad ? 1 : 0);
