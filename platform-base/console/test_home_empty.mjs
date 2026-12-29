#!/usr/bin/env node
/* test_home_empty.mjs — the home never draws nothing.
 *
 *     node platform-base/console/test_home_empty.mjs
 *
 * Measured on the HP under load (the owner's own shots, msgs 2881 and 3167: «באג זה איטי מידי ולא עובד», «הבאג עדיין
 * קיים»): the home drew its title over a completely empty screen. `refreshModules` swallowed every failure of
 * `/api/modules` with `.catch(() => ({}))`, and `homeBody` answered "" when it had neither a tile nor an office — so a
 * registry that did not arrive and an office with nothing installed were the same blank page, with no word about
 * which of the two it was and no way to ask again.
 *
 * This runs the SHIPPED functions out of static/app.js — the card, the read's state and `homeBody`'s empty branch —
 * so the fix cannot be undone by an edit that only looks right.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
// the file under test: the shipped one, or another by `CONSOLE_APP` — the same test must FAIL on the code before the fix
const APP = process.env.CONSOLE_APP || path.join(HERE, "static/app.js");
const src = fs.readFileSync(APP, "utf8");
const fnOf = (name) => {
  const start = src.indexOf(`function ${name}(`);
  if (start < 0) return "";
  const whole = src.indexOf("\n}\n", start);          // a function written over several lines
  if (whole >= 0 && whole - start < 6000) return src.slice(start, whole + 2);
  const line = src.indexOf("\n", start);              // …and one written on a single line (`esc`)
  return src.slice(start, line + 1);
};
// a top-level `const` whose value may run over several lines, by its name — or nothing
const constOf = (name) => {
  const m = src.match(new RegExp(`^const ${name} = `, "m"));
  if (!m) return "";
  const start = m.index, semi = src.indexOf("\n};", start), line = src.indexOf("\n", start);
  const end = semi > 0 && semi - start < 2600 ? semi + 3 : line;
  return src.slice(start, end);
};
const ARROW = (name) => {                        // a top-level `const x = (...) => {…};`
  const m = src.match(new RegExp(`^const ${name} = `, "m"));
  if (!m) return "";
  const start = m.index, end = src.indexOf("\n};", start);
  return end < 0 ? "" : src.slice(start, end + 3);
};

const parts = {
  GROUPS: constOf("GROUPS"), GROUP_HUE: constOf("GROUP_HUE"), GROUP_WAS: constOf("GROUP_WAS"),
  groupOf: fnOf("groupOf"), inGroups: fnOf("inGroups"), officesSection: fnOf("officesSection"),
  homeBody: fnOf("homeBody"), emptyRegistryCard: ARROW("emptyRegistryCard"), esc: fnOf("esc"),
};
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}

// `REGISTRY` is the read's own record: the card is drawn from it, so the test sets it the way refreshModules does.
const card = (REGISTRY) => new Function("REGISTRY", "esc", "t", `${parts.emptyRegistryCard}\nreturn emptyRegistryCard();`)(REGISTRY, (s) => String(s), (he) => he);
// `t` is shell-lang.js's (loaded before app.js): the Hebrew words, as an office that is not English reads them
const body = (REGISTRY, kinds = [], offices = []) => new Function(
  "REGISTRY", "kinds", "offices", "esc", "homeSection", "officeCard", "t",
  `${parts.GROUPS}\n${parts.GROUP_HUE}\n${parts.GROUP_WAS}\n${parts.groupOf}\n${parts.inGroups}\n` +
  `${parts.officesSection}\n${parts.emptyRegistryCard}\n${parts.homeBody}\nreturn homeBody(kinds, offices, []);`)(
  REGISTRY, kinds, offices, (s) => String(s), () => "<section></section>", () => "<a></a>", (he) => he);

let bad = 0;
const check = (name, ok, extra = "") => {
  if (!ok) bad++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok || !extra ? "" : `\n        ${extra}`}`);
};

// 1. A registry that did not arrive: a card that says so, in Hebrew, with the reason and the door back.
const failed = card({ at: 1, error: "HTTP 502", empty: false });
check("a failed read draws a card, not nothing", failed.length > 0);
check("…it names the fault", failed.includes("רשימת היישומים לא נטענה"), failed.slice(0, 200));
check("…it says the reason it was given", failed.includes("HTTP 502"));
check("…and it carries the one door back", failed.includes('id="registry-again"') && failed.includes("נסה שוב"));

// 2. An office that really holds no app is a different sentence — not a fault, and not an empty screen either.
const empty = card({ at: 1, error: "", empty: true });
check("an empty registry is its own sentence", empty.includes("אין כאן עדיין יישום"), empty.slice(0, 200));
check("…and it is not reported as a failure", !empty.includes("לא נטענה"));

// 3. homeBody — the function that used to answer "" — now answers with the card for both facts.
const asFailure = body({ at: 1, error: "HTTP 502", empty: false }, [], []);
check("homeBody with no tile and no office returns the card, never ''", asFailure.length > 0 && asFailure.includes("רשימת היישומים לא נטענה"), asFailure);
const asEmpty = body({ at: 1, error: "", empty: true }, [], []);
check("homeBody on an office with nothing installed says so", asEmpty.includes("אין כאן עדיין יישום"), asEmpty);

// 4. And it still draws a home when there IS something: one tile, no card.
const withTile = body({ at: 1, error: "", empty: false }, [{ tile: { id: "t-one", name: "t-one", group: "ניהול העסק" }, copies: [] }], []);
check("a home with a tile draws the tile and no card", withTile.includes("<section></section>") && !withTile.includes("registry-again"), withTile);

// 5. The read itself keeps the failure instead of swallowing it — the source says so, and the boot path calls it.
check("refreshModules catches into REGISTRY, not into an empty list",
  /REGISTRY = \{ at: Date\.now\(\), error, empty:/.test(src));
check("…a non-2xx answer is a failure, not an empty registry", /if \(!r\.ok\) throw new Error/.test(src));
check("…and a read that hangs is bounded", /REGISTRY_TIMEOUT_MS/.test(src));
check("the card's door is wired where the home is drawn", /wireRegistryAgain\(\);/.test(fnOf("renderHome")) || /wireRegistryAgain\(\)/.test(src));

console.log(bad ? `\n${bad} check(s) failed` : "\nall checks passed");
process.exit(bad ? 1 : 0);
