#!/usr/bin/env node
/* test_own_host_domain.mjs — on a REAL domain an app on its own host is asked first, and the browser's dead page is
 * never what a person sees (DGO-2238, v040-001).
 *
 *     node platform-base/console/test_own_host_domain.mjs
 *
 * The owner's phone, 2026-11-24: a linked office's Plane tile at the public door showed the browser's own error page
 * — grey, one icon, no sentence — for about five seconds, then «נדרשת כניסה». The console framed the host first and
 * asked it 3 s and 5.5 s later; a host whose sign-in had run out framed the identity provider's login page, which
 * refuses to be framed. Now the host is asked FIRST on a real domain too. What is provable without a browser is the
 * DECISION, so `domainOpen` is read out of app.js and every path is walked with stand-ins for what it calls:
 *   known → the frame at once; asks → the «מתחבר…» card, a hidden sign-in, asked again → the frame;
 *   still asks → the top-level trip; the trip spent → the «נדרשת כניסה» card; an older edge (no answer) → the frame
 *   as before; the person who moved on → nothing drawn over where they went.
 * And the wiring: route() sends a real domain's own-host tile to it, before any frame is shown.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const DIR = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(DIR, "static", "app.js"), "utf8");
const fn = (name) => {
  const m = src.match(new RegExp(`(async )?function ${name}\\(([\\s\\S]*?)\\n\\}`));
  if (!m) { console.log(`FAIL  ${name} is not in static/app.js`); process.exit(1); }
  return m[0];
};
const domainOpen = new Function(`${fn("domainOpen")}\nreturn domainOpen;`)();

let failed = 0;
const check = (what, ok, got) => {
  if (!ok) failed++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${what}${ok ? "" : ` — got ${JSON.stringify(got)}`}`);
};

// One walk: `answers` is what the host says each time it is asked; `stay` how many here() calls say «still here»
// (Infinity: the person stays); `trips` whether the top-level trip may leave. Returns what was drawn, in order.
async function walk(answers, { stay = Infinity, trips = true } = {}) {
  const drawn = [];
  let asked = 0, seen = 0;
  const outcome = await domainOpen(
    async () => answers[Math.min(asked++, answers.length - 1)],
    () => seen++ < stay,
    () => drawn.push("frame"),
    () => drawn.push("opening"),
    async () => { drawn.push("silent"); },
    () => { drawn.push("trip"); return trips; },
    () => drawn.push("card"));
  return { outcome, drawn: drawn.join(" ") };
}

const cases = [
  ["the host knows this browser → the frame at once, nothing before it", ["ok"], {}, "frame", "frame"],
  ["it asks, the hidden sign-in takes → the opening card, then the frame (no dead page, no button)",
   ["signin", "ok"], {}, "silent", "opening silent frame"],
  ["it still asks → the top-level trip through the sign-in and back", ["signin", "signin"], {}, "trip",
   "opening silent trip"],
  ["the trip already spent on this page → the «נדרשת כניסה» card", ["signin", "signin"], { trips: false }, "card",
   "opening silent trip card"],
  ["an older edge that cannot be asked (no answer) → the frame, as before", ["address"], {}, "frame", "frame"],
  ["a host that is down → the frame and its own later checks, as before", ["down"], {}, "frame", "frame"],
  ["the person moved on while the host was asked → nothing drawn", ["ok"], { stay: 0 }, "moved", ""],
  ["moved on during the hidden sign-in → nothing drawn over where they went", ["signin", "ok"], { stay: 1 }, "moved",
   "opening silent"],
  ["moved on while the host was asked the second time → no frame", ["signin", "ok"], { stay: 2 }, "moved",
   "opening silent"],
  ["moved on after the second «sign in» → no trip, no card", ["signin", "signin"], { stay: 2 }, "moved",
   "opening silent"],
  ["the second answer is no answer (a blip) → the frame, never a trip to a host that did not answer",
   ["signin", "address"], {}, "silent", "opening silent frame"],
];
for (const [what, answers, opts, outcome, drawn] of cases) {
  const got = await walk(answers, opts);
  check(what, got.outcome === outcome && got.drawn === drawn, got);
}
// the frame is never drawn before the host has answered «known» (the whole point: no frame → no dead page)
const neverEarly = await walk(["signin", "signin"], { trips: false });
check("a host that asks for a sign-in never gets the frame", !neverEarly.drawn.includes("frame"), neverEarly);

// The wiring, read from route(): a real domain's own-host tile goes to openOnDomain BEFORE showEmbed is reached.
const route = src.slice(src.indexOf("if (m.external) {"), src.indexOf("if (m.embed) openTouch"));
const iDomain = route.indexOf("if (m.signed_in) return openOnDomain(m, url);");
const iLocal = route.indexOf("if (NO_NESTED_HOST && m.signed_in) return openOwnHost(m, url);");
const iFrame = route.indexOf("showEmbed(url);");
check("route(): *.localhost asks through openOwnHost, a real domain through openOnDomain, both before the frame",
      iLocal > 0 && iDomain > iLocal && iFrame > iDomain, { iLocal, iDomain, iFrame });
check("the card has an «opening» state with nothing to press",
      /need === "opening"[\s\S]{0,700}?action = "";/.test(src), null);
// …and what openOnDomain hands in: a 4 s limit on each question, one run at a time, the hidden frame given the host's
// `signed_in` path and sandboxed without top navigation, the trip and the card as on *.localhost
const ood = fn("openOnDomain"), ssi = fn("silentSignIn"), brief = fn("askHostBriefly");
check("each question has a 4 s limit that ends as «address» (→ the frame), and openOnDomain asks through it",
      /Promise\.race\(\[ownHostState\(m\), new Promise\(r => setTimeout\(\(\) => r\("address"\), 4000\)\)\]\)/.test(brief)
      && /askHostBriefly\(m\)/.test(ood), null);
check("openOnDomain: a newer run makes an older one stop drawing", /run === DOMAIN_OPEN_RUN/.test(ood), null);
check("openOnDomain: hidden sign-in on the host's signed_in path; the trip; the card",
      /silentSignIn\(externalUrl\(m\) \+ m\.signed_in\)/.test(ood) && /enterOwnHost\(m\)/.test(ood)
      && /renderExternalNotice\(m, url, "signin"\)/.test(ood), null);
check("silentSignIn: sandboxed, no top navigation, settles by 4 s",
      /allow-scripts allow-same-origin allow-forms/.test(ssi) && !/allow-top-navigation/.test(ssi) && /setTimeout\(end, 4000\)/.test(ssi), null);

// …and desktop windows (desktop.js) by the same decision: every ask of a real domain's own-host window — opening, a
// return to the tab, a wake, «נסה שוב» — goes through openWinOnDomain → domainOpen (limited, silent first, one run at a
// time, the trip only when opening), decided from the tile as the registry has it now; *.localhost keeps askOwnHost's.
const desk = fs.readFileSync(path.join(DIR, "static", "desktop.js"), "utf8");
const win = desk.slice(desk.indexOf("function realDomainTile("), desk.indexOf("async function askOwnHost("));
check("desktop: a real domain only (never *.localhost/an address), from the registry's tile now, signed_in tiles",
      /if \(noNestedHost\(location\.hostname\)\) return null;/.test(win) && /modById\(/.test(win) && /m\.signed_in \? m : null/.test(win), null);
check("desktop: domainOpen with the limited ask, a per-window run token, the hidden sign-in, the trip only when opening",
      /domainOpen\(\(\) => askHostBriefly\(m\), here,/.test(win) && /w\.ext\.run === run/.test(win)
      && /silentSignIn\(externalUrl\(m\) \+ m\.signed_in\)/.test(win) && /!!opening && enterOwnHost\(m\)/.test(win), null);
check("desktop: a new run first, then an office measured off gets its card; «נסה שוב» is one try",
      win.indexOf("const run = (w.ext.run") > 0 && win.indexOf("const run = (w.ext.run") < win.indexOf("if (isOff(m) && !anyway)")
      && /const anyway = !!w\.ext\.anyway; w\.ext\.anyway = false;/.test(win), null);
check("desktop: never over guardFrame's «refused» card", /&& !w\.ext\.refused && !!w\.frame/.test(win), null);
check("desktop: the frame is left alone when it already shows the app",
      /const src = wayIn\(m, extSrc\(w\)\);[^\n]*\n\s*if \(was \|\| w\.frame\.getAttribute\("src"\) !== src\) aimFrame\(w\.frame, src\);/.test(win), null);

// A host with no certificate yet (Let's Encrypt's 50 a week, DGO-3808): the fetch is REFUSED → this console's own path,
// for an app of this business's own machines alone, and its own host again once it answers.
const way = new Function("fetch", "location", `${src.match(/const UNREACHED = [^\n]*/)[0]}
const ownHerd = (m) => { const r = m && m.remote; return !r || typeof r !== "object" || r.herd === true; };
${fn("externalUrl")}\n${fn("ownHostState")}\n${fn("wayIn")}\nreturn { ownHostState, wayIn };`);
const there = { hostname: "console.x.co.il", protocol: "https:", port: "" };
let answer = "refused";
const { ownHostState, wayIn } = way(async () => { if (answer === "refused") throw new TypeError("Failed to fetch"); return { type: answer }; }, there);
const eyes = { id: "vision.dell", host: "vision.dell", signed_in: "/.dgo/signed-in", proxy: "/a/vision.dell/", remote: { office: "dell", herd: true } };
const url = "https://vision.dell.console.x.co.il/job?id=1", client = { ...eyes, remote: { office: "client", herd: false } };
check("before the host was asked → its own host", wayIn(eyes, url) === url, wayIn(eyes, url));
const said = await ownHostState(eyes);
check("a host that refuses → this console's path, with the page inside it", said === "address" && wayIn(eyes, url) === "/a/vision.dell/job?id=1", wayIn(eyes, url));
check("…never for another business's DGO, nor for an app with no path here",
      wayIn(client, url) === url && wayIn({ ...eyes, proxy: undefined }, url) === url, null);
answer = "basic"; await ownHostState(eyes);
check("…and its own host again once it answers", wayIn(eyes, url) === url, wayIn(eyes, url));
// …and the address bar of such a frame: read under ITS mount here, whole segments (the second reader: `/a/vision/` was a
// prefix of `/a/vision.dell/`, and the bar became `#/m/vision.dell.dell/`)
const bar = (m, pathname) => {
  let hash = "#/m/" + m.id;
  const frame = { contentWindow: { location: { pathname, href: "https://console.x.co.il" + pathname }, addEventListener() {} } };
  new Function("$", "MODULES", "parseModuleHash", "location", "history", `${fn("watchFrameRoute")}\nwatchFrameRoute();`)(
    () => frame, [m], () => [hash, m.id], { origin: "https://console.x.co.il", hash }, { replaceState: (a, b, h) => { hash = h; } });
  return hash;
};
const tile = { ...eyes, external: true, embed: "/a/vision/" };
check("the address bar keeps the app's name, at its root and inside it",
      bar(tile, "/a/vision.dell/") === "#/m/vision.dell" && bar(tile, "/a/vision.dell/s/1") === "#/m/vision.dell/s/1",
      [bar(tile, "/a/vision.dell/"), bar(tile, "/a/vision.dell/s/1")]);
check("…and a local app's as before", bar({ id: "drive", embed: "/a/drive/" }, "/a/drive/folder/5") === "#/m/drive/folder/5", null);
check("openOnDomain frames what wayIn says",/showEmbed\(wayIn\(m, url\)\)/.test(ood), null);
check("desktop: opening, every later ask, and the return to the tab all route a real domain's window here",
      /const md = realDomainTile\(w\);[^\n]*\n\s*if \(md\) openWinOnDomain\(w, md, true\)/.test(desk)
      && /async function askOwnHost\(w, opening\) \{\s*const md = realDomainTile\(w\);\s*if \(md\) return openWinOnDomain\(w, md, opening\);/.test(desk)
      && /w\.ext\.ask \|\| realDomainTile\(w\)/.test(desk), null);

console.log(failed ? `\ntest_own_host_domain: ${failed} FAILED` : "\ntest_own_host_domain: all passed");
process.exit(failed ? 1 : 0);
