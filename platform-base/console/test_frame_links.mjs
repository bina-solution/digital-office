#!/usr/bin/env node
/* test_frame_links.mjs — which link inside an app's frame belongs to the SHELL.
 *
 *     node platform-base/console/test_frame_links.mjs
 *
 * The failure this guards, measured on the live office 2026-10-12 (DGO-501/ui2-060): the work-item
 * link the office's own task tool hands the owner — `http://console.<host>/#/m/project-pln/…` — was
 * clicked inside the CHAT's frame. Same origin, so the browser's default action navigated the frame:
 * the chat window turned into the console and the desk never moved. The owner asked for «הכל באותו
 * דסקטופ כשרק הקישור משתנה בלי שנוצר דף חדש בכרום».
 *
 * The live half (a real console, desktop mode, a deep link clicked inside a window) is
 * `scripts/ui-coverage/desktop-links.py`; this is the half a node process can hold.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const win = {};
new Function("window", fs.readFileSync(path.join(HERE, "static/frame-links.js"), "utf8"))(win);
const { isConsoleLink, appRouteOf, goRouteOf, wantsOwnTab } = win.BinaFrameLinks;

const ORIGIN = "http://console.localhost";
let bad = 0;
const check = (name, got, want) => {
  const ok = got === want;
  if (!ok) { bad++; console.log(`  FAIL  ${name}\n        got ${JSON.stringify(got)} want ${JSON.stringify(want)}`); }
  else console.log(`  ok    ${name}`);
};

console.log("a console address is the shell's:");
check("the item link the office hands out", isConsoleLink(`${ORIGIN}/#/m/project-pln/bina/projects/p/issues/i`, ORIGIN), true);
check("…with the console's root written out", isConsoleLink(`${ORIGIN}/#/m/drive`, ORIGIN), true);
check("…as a bare hash in the same document", isConsoleLink("#/m/bina", ORIGIN), true);
check("…and with a query inside the route", isConsoleLink(`${ORIGIN}/#/m/my-docs?open=7`, ORIGIN), true);

console.log("\nan app's own screens are NOT — they are what the frame is for:");
check("a route under the app's proxy path", isConsoleLink(`${ORIGIN}/a/bina/#/thread/3`, ORIGIN), false);
check("a path inside the app", isConsoleLink(`${ORIGIN}/a/drive/files/9`, ORIGIN), false);
check("the app's own root", isConsoleLink(`${ORIGIN}/a/mail/`, ORIGIN), false);

console.log("\nneither is anything that is not this console:");
check("another host", isConsoleLink("http://drive.localhost/#/m/drive", ORIGIN), false);
check("a fragment that names no module", isConsoleLink(`${ORIGIN}/#elsewhere`, ORIGIN), false);
check("an empty href", isConsoleLink("", ORIGIN), false);
check("a javascript: href", isConsoleLink("javascript:void(0)", ORIGIN), false);

console.log("\na link that sends the WHOLE window to another app opens that app on the desk (DGO-3149):");
check("telegram's account (azaria-group)", appRouteOf(`${ORIGIN}/a/telegram/account`, "_top", ORIGIN), "#/m/telegram/account");
check("the office browser's root", appRouteOf(`${ORIGIN}/a/browser42/`, "_top", ORIGIN), "#/m/browser42");
check("…through _parent", appRouteOf(`${ORIGIN}/a/computers/`, "_parent", ORIGIN), "#/m/computers");
check("with a query", appRouteOf(`${ORIGIN}/a/social-list/?connect=x`, "_top", ORIGIN), "#/m/social-list?connect=x");
check("a link inside the frame itself stays the frame's", appRouteOf(`${ORIGIN}/a/browser42/`, "", ORIGIN), "");
check("…and one for a new tab", appRouteOf(`${ORIGIN}/a/browser42/`, "_blank", ORIGIN), "");
check("another host is not this console's", appRouteOf("http://domain-internic.localhost/a/browser42/", "_top", ORIGIN), "");
check("a path that is no app", appRouteOf(`${ORIGIN}/api/signout`, "_top", ORIGIN), "");
check("a link with a fragment of its own", appRouteOf(`${ORIGIN}/a/bina/#/thread/3`, "_top", ORIGIN), "");

// the office's one link, /go/<ref>, in a frame (DGO-3149): an app's ref is the shell's route, opened in place
check("Internic's «תצוגת הדפדפן», on this office", goRouteOf(`${ORIGIN}/go/browser42`, "_top", ORIGIN), "#/m/browser42");
check("…on a linked office", goRouteOf(`${ORIGIN}/go/browser42.hp-laptop`, "_top", ORIGIN), "#/m/browser42.hp-laptop");
check("…with a route and a query", goRouteOf(`${ORIGIN}/go/bina-claude.mac/session/4/?x=1`, "", ORIGIN), "#/m/bina-claude.mac/session/4?x=1");
check("…followed in the frame itself, too", goRouteOf(`${ORIGIN}/go/drive`, "_self", ORIGIN), "#/m/drive");
check("a work item is the server's to resolve", goRouteOf(`${ORIGIN}/go/DGO-1433`, "_top", ORIGIN), "");
check("…and a meeting", goRouteOf(`${ORIGIN}/go/meet/exu101`, "_top", ORIGIN), "");
check("a /go/ link for a new tab keeps it", goRouteOf(`${ORIGIN}/go/browser42`, "_blank", ORIGIN), "");
check("another host's /go/", goRouteOf("http://console.example.com/go/browser42", "_top", ORIGIN), "");
check("/go/ alone", goRouteOf(`${ORIGIN}/go/`, "_top", ORIGIN), "");
check("a key in small letters is still a key: the server's", goRouteOf(`${ORIGIN}/go/dgo-1433`, "_top", ORIGIN), "");
check("…unless a tile has that name (sms-019), as links.py reads it", goRouteOf(`${ORIGIN}/go/sms-019`, "", ORIGIN, id => id === "sms-019"), "#/m/sms-019");
check("an app's _top link to ITSELF (its sign-in, its sign-out) stays the app's",
  appRouteOf(`${ORIGIN}/a/connections/oauth/start`, "_top", ORIGIN, "/a/connections/"), "");
check("…while one to another app is the shell's, a name that only begins the same included",
  appRouteOf(`${ORIGIN}/a/browser42/`, "_top", ORIGIN, "/a/browser42x/"), "#/m/browser42");

console.log("\nthe click itself, through attach():");
{
  globalThis.location = { origin: ORIGIN };
  const click = (href, target, baseTarget, from) => {
    let handler = null;
    const opened = [];
    const a = { href, getAttribute: n => (n === "target" ? target : null) };
    const doc = {
      location: { pathname: from },
      addEventListener: (t, f) => { if (t === "click") handler = f; },
      querySelector: q => (q === "base[target]" && baseTarget ? { getAttribute: () => baseTarget } : null),
    };
    win.BinaFrameLinks.attach({ document: doc }, u => opened.push(u));
    const e = { target: { closest: () => a }, button: 0, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    handler(e);
    return JSON.stringify([e.defaultPrevented, opened[0] || ""]);
  };
  const shell = r => JSON.stringify([true, `${ORIGIN}/${r}`]), untouched = JSON.stringify([false, ""]);
  check("Internic's «תצוגת הדפדפן» (/go/browser42, _top): the shell opens the office browser",
    click(`${ORIGIN}/go/browser42`, "_top", null, "/a/domain-internic/"), shell("#/m/browser42"));
  check("a link with no target of its own, on a page whose <base target> is _top", click(`${ORIGIN}/a/browser42/`, null, "_top", "/a/domain-internic/"), shell("#/m/browser42"));
  check("…and with neither: the frame's own navigation", click(`${ORIGIN}/a/browser42/`, null, null, "/a/domain-internic/"), untouched);
  check("an app's own sign-in through _top: the browser's", click(`${ORIGIN}/a/connections/oauth/start`, "_top", null, "/a/connections/"), untouched);
}

console.log("\nand a person asking for their own tab keeps it:");
check("ctrl-click", wantsOwnTab({ ctrlKey: true }), true);
check("cmd-click", wantsOwnTab({ metaKey: true }), true);
check("middle-click", wantsOwnTab({ button: 1 }), true);
check("a plain left click", wantsOwnTab({ button: 0 }), false);
check("no event at all", wantsOwnTab(null), false);

console.log();
if (bad) { console.log(`${bad} check(s) failed`); process.exit(1); }
console.log("frame links: a console address goes to the shell, everything else stays in the frame");
