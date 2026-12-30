#!/usr/bin/env node
/* test_own_name.mjs — `#/m/<alias>.<this office>` opens this office's own tile (DGO-4662).
 *
 *     node platform-base/console/test_own_name.mjs
 *
 * An app of a linked office is the tile `<alias>.<office>` on every console but its own, where it is `<alias>`. A link
 * written once (Sky City's «לשיחה איתו», `#/m/bina.hp-laptop/?s=…`) opened everywhere and said «אין מסך בשם הזה» at home.
 * The server's resolver has had the rule since DGO-1433; this holds that the shell asks it, once, and goes there.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const S = path.join(path.dirname(fileURLToPath(import.meta.url)), "static"), app = fs.readFileSync(path.join(S, "app.js"), "utf8");
const win = {}; new Function("window", fs.readFileSync(path.join(S, "module-ref.js"), "utf8"))(win);
const fnOf = (name) => { const a = app.indexOf(`function ${name}(`), b = app.indexOf("\n}\n", a); return a < 0 ? "" : app.slice(a, b + 2); };
let bad = 0;
const check = (name, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad++; console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `\n        got  ${JSON.stringify(got)}\n        want ${JSON.stringify(want)}`}`); };

// a shell: an address, its tiles, and a server that knows this office is hp-laptop
async function open(hash, { answer = { ok: true, json: async () => ({ to: "/#/m/bina", tile: "bina" }) }, leave = "" } = {}) {
  const did = [], asked = [], location = { hash, replace(to) { this.hash = to; did.push("to " + to); shell.route(); } };
  const env = { location, document: { documentElement: { classList: { remove() {} } } }, window: win, BinaModuleRef: win.BinaModuleRef, MODULES: [{ id: "bina", alias: "bina" }, { id: "mail.macbook", remote: { alias: "mail" } }],
    openModule: (m, tail) => did.push(`open ${m.id}${tail}`), renderNoSuchScreen: (n) => did.push("none " + n), renderHome: () => did.push("home"), renderNoModules() {}, renderOffice() {},
    fetch: async (u) => { asked.push(u); if (leave) location.hash = leave; if (!answer) throw new Error("no network"); return answer; } };
  const shell = new Function(...Object.keys(env), `${app.match(/^const LEGACY_MODULE_IDS = .*$/m)[0]}\n${(app.match(/^const OWN_NAMES = .*$/m) || [""])[0]}\n${fnOf("parseModuleHash")}\n${fnOf("askOwnName")}\n${fnOf("route")}\nreturn { route };`)(...Object.values(env));
  shell.route(); await new Promise((r) => setTimeout(r, 5));
  return { did, asked, shell };
}

let r = await open("#/m/bina.hp-laptop/?s=abc");
check("this office's own app by its full name: its own tile, with the conversation", r.did, ["to #/m/bina/?s=abc", "open bina/?s=abc"]);
check("…and the server was asked once", r.asked, ["/go/bina.hp-laptop"]);
check("a linked office's tile is opened as it is, and nobody is asked", ((x) => [x.did, x.asked])(await open("#/m/mail.macbook/in")), [["open mail.macbook/in"], []]);
r = await open("#/m/gone.hp-laptop", { answer: { ok: false } }); r.shell.route();
check("a name nobody has is said, and asked for once", [r.did, r.asked], [["none gone.hp-laptop", "none gone.hp-laptop"], ["/go/gone.hp-laptop"]]);
check("no answer from the server: said, never an empty page", (await open("#/m/bina.hp-laptop", { answer: null })).did, ["none bina.hp-laptop"]);
check("a name with no office in it is said at once", ((x) => [x.did, x.asked])(await open("#/m/nope")), [["none nope"], []]);
check("he went on while it was asked: his new screen is left alone", (await open("#/m/bina.hp-laptop", { leave: "#/m/mail.macbook" })).did, []);
console.log(`\n${bad === 0 ? "all passed" : bad + " FAILED"}`);
process.exit(bad === 0 ? 0 : 1);
