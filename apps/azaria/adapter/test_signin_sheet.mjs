// DGO-2610 (the owner, msg 1934): Claude's sign-in happens INSIDE Azaria — never by sending him to the Claude app.
// Inside the console a «התחברות» is a button that opens Azaria's sheet with the official app's own screen framed from
// the console's origin (/a/<app>/); outside it (azaria.<domain>, where that frame is refused) it opens the console's
// Azaria — never the Claude tile (/go/bina-claude…). Read out of web/app.js itself. Run: node test_signin_sheet.mjs
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const src = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web", "app.js"), "utf8");
const block = /\n  const inConsole = [\s\S]*?\n  const signinBtn = [\s\S]*?\);\n/.exec(src)?.[0];
const claudeIdLine = /\n  const claudeId = [^\n]*\n/.exec(src)?.[0];
if (!block || !claudeIdLine) { console.error("FAIL could not find the sign-in helpers in web/app.js"); process.exit(1); }

let failed = 0;
const check = (ok, what, got) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${got}`}`); if (!ok) failed += 1; };

// `L`: the page's language runtime (index.html), as a Hebrew office — the checks read Hebrew words
const HE = (he) => he;
function helpers(href) {
  const u = new URL(href);
  const location = { pathname: u.pathname, origin: u.origin, hostname: u.hostname, host: u.host, protocol: u.protocol };
  const sibling = (label) => (location.pathname.startsWith("/a/") && label === "console" ? location.origin
    : `${location.protocol}//${location.host.replace(/^[^.]+\./, `${label}.`)}`);
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const ic = () => "";
  const window = { top: 1 };
  // eslint-disable-next-line no-new-func
  return new Function("location", "sibling", "esc", "ic", "window", "L", "claudeApp",
    `${claudeIdLine}${block}\nreturn { inConsole, claudeScreen, signinBtn };`)(location, sibling, esc, ic, window, HE, () => null);
}

const inside = helpers("https://console.bina-solutions.digital-office.co.il/a/bina/");
const b1 = inside.signinBtn({ id: "bina-claude-2" });
check(inside.inConsole, "inside the console the screen knows it is framed", inside.inConsole);
check(/<button[^>]*data-act="signin"[^>]*data-app="bina-claude-2"/.test(b1), "inside: «התחברות» opens Azaria's own sheet for that app", b1);
check(!/\/go\//.test(b1), "inside: no link out to the Claude tile", b1);
check(inside.claudeScreen("bina-claude-2") === "https://console.bina-solutions.digital-office.co.il/a/bina-claude-2/",
  "the framed screen is the app's own, from the console's origin", inside.claudeScreen("bina-claude-2"));
check(inside.claudeScreen("evil\"><x") === "https://console.bina-solutions.digital-office.co.il/a/bina-claude/",
  "an app id that is not a Claude app's falls back to the first app", inside.claudeScreen("evil\"><x"));

const outside = helpers("https://azaria.bina-solutions.digital-office.co.il/");
const b2 = outside.signinBtn({ id: "bina-claude" });
check(!outside.inConsole, "on azaria.<domain> the screen is not framed", outside.inConsole);
check(/href="https:\/\/console\.bina-solutions\.digital-office\.co\.il\/go\/bina"/.test(b2), "outside: it opens the console's Azaria", b2);
check(!/\/go\/bina-claude/.test(b2) && !/data-act="signin"/.test(b2), "outside: never the Claude tile, never a frame that would be refused", b2);

// the composer's line (second reader): the in-Azaria sign-in ONLY for an installed, signed-out app — never before the
// screen has heard (a signed-in app would be framed), never for a stopped or absent one (nothing to sign in to)
const pick = (re, what) => { const m = re.exec(src); if (!m) { console.error(`FAIL could not find ${what} in web/app.js`); process.exit(1); } return m[0]; };
const lineSrc = [
  pick(/\n  const CLAUDE_IS = [^\n]*\n/, "CLAUDE_IS"),
  pick(/\n  const installClaude = [^\n]*\n/, "installClaude"),
  pick(/\n  function claudeState\(c\) \{[\s\S]*?\n  \}\n/, "claudeState"),
  pick(/\n  const CLAUDE_WORD = [\s\S]*?\};\n/, "CLAUDE_WORD"),
  pick(/\n  const claudeFix = [\s\S]*?\n  \};\n/, "claudeFix"),
  pick(/\n  const outTarget = [^\n]*\n/, "outTarget"),
  pick(/\n  const claudeLine = [\s\S]*?\n  \};\n/, "claudeLine"),
].join("");
function line(models, app) {
  const u = new URL("https://console.bina-solutions.digital-office.co.il/a/bina/");
  const location = { pathname: u.pathname, origin: u.origin, hostname: u.hostname, host: u.host, protocol: u.protocol };
  const sibling = () => location.origin;
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const ic = () => "";
  const window = { top: 1 };
  const st = { models };
  const claudeApp = (id) => ((models && models.claudes) || []).find((c) => c.id === id) || null;
  // eslint-disable-next-line no-new-func
  return new Function("location", "sibling", "esc", "ic", "window", "st", "claudeApp", "L",
    `${claudeIdLine}${block}${lineSrc}\nreturn claudeLine(${JSON.stringify(app)});`)(location, sibling, esc, ic, window, st, claudeApp, HE);
}
const out = { id: "bina-claude-2", installed: true, signed_in: false };
const down = { id: "bina-claude-2", installed: false, declared: true };
check(/data-act="signin"/.test(line({ claudes: [out] }, "bina-claude-2")), "composer: a signed-out app offers «התחברות כאן» inside Azaria", line({ claudes: [out] }, "bina-claude-2"));
check(!/data-act="signin"/.test(line(null, "bina-claude-2")) && /בודק/.test(line(null, "bina-claude-2")),
  "composer: before the screen has heard, no sign-in (a signed-in app would be framed)", line(null, "bina-claude-2"));
check(!/data-act="signin"/.test(line({ claudes: [down] }, "bina-claude-2")) && /במסך היישומים/.test(line({ claudes: [down] }, "bina-claude-2")),
  "composer: a stopped app gets its own fix, not a sign-in frame", line({ claudes: [down] }, "bina-claude-2"));

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
