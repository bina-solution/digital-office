#!/usr/bin/env node
/* connect-selftest — the pairing offer's FORMAT, executed.

   `apps/dgo-extend/static/connect.js` makes one promise to the rest of the pairing work: one offer
   format, one parser, three doors (QR, camera, pasted text). The promise is only worth what checks
   it, and the browser half cannot run in node — so this file loads the same script, takes the PURE
   half it exports on `module.exports`, and asserts the behaviour every screen depends on:

     · an offer survives encode → parse unchanged (the QR carries exactly what the other side read)
     · the grouped text form parses back — a person who typed it with different spacing is not an
       error, and a code that was truncated IS one, with a reason
     · the six-digit confirmation code is compared as DIGITS (123456 == "123 456"), and an empty
       code never matches: the confirm button's whole safety is this function
     · an expired offer is refused by the reader, not by the network

       node apps/dgo-extend/tests/connect-selftest.mjs

   Non-zero exit on the first broken promise. It is a contract test, not a browser test: it says
   nothing about pixels; the server's half and the two languages against each other are
   tests/pair_contract.py. */

import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const require = createRequire(import.meta.url);
const C = require(join(ROOT, "apps/dgo-extend/static/connect.js"));

let fails = 0;
function ok(name, cond, detail) {
  if (cond) { console.log(`ok    ${name}`); return; }
  fails++;
  console.log(`FAIL  ${name}${detail ? `  — ${detail}` : ""}`);
}
function throws(name, fn, re) {
  try { fn(); ok(name, false, "it did not throw"); }
  catch (e) { ok(name, re.test(e.message), `message: ${e.message}`); }
}

/* The WIRE offer — the object apps/dgo-extend/pairing.py mints (`new_offer`). This file checks the
   page's own half; tests/pair_contract.py is the one that runs both languages against each other. */
const WIRE = {
  v: 1,
  offer_id: "7f3a91c2d4e5f60718293a4b5c6d7e8f",
  office: "hp-laptop",
  label: "הלפטופ",
  identity: { ed25519: "r1QoNoPc9DH0vFFq2GMHhASMM9oBJQQcMCxSMjxB6Pk=",
              wg: "OUBWvxLVZJDWW19J9sZPePVPi3i1rickvdqcXagbbns=", fingerprint: "3A4B-3343-4492-5A1A" },
  ephemeral: "MCowBQYDK2VuAyEAq1x1x1x1x1x1x1x1x1x1x1x1x1x1x1x1x1x1x1x1x1w=",
  endpoints: ["192.168.16.102:51830"],
  listen: { endpoint: "192.168.16.102", port: 51830 },
  used_slots: [1],
  created_at: Math.floor(Date.now() / 1000),
  expires_at: Math.floor(Date.now() / 1000) + 600,
};
const OFFER = {
  office_id: "hp-laptop", label: "הלפטופ", identity_pubkey: WIRE.identity.ed25519,
  fingerprint: "3A4B-3343-4492-5A1A", ephemeral_pubkey: WIRE.ephemeral,
  endpoints: ["192.168.16.102:51830"], rendezvous_id: WIRE.offer_id, expires_at: WIRE.expires_at,
  direction: "",
};
const view = (o) => { const { wire, ...rest } = o; return JSON.stringify(rest); };

/* ── one format, round trip ─────────────────────────────────────────────────── */
const text = C.encodeOffer(WIRE);
ok("the offer text carries the version prefix", text.startsWith("DGOPAIR1:"), text.slice(0, 12));
const back = C.parseOffer(text);
ok("the screen's view names what the wire carried",
  view(back) === JSON.stringify(OFFER), view(back));
ok("the untouched wire object rides along", JSON.stringify(back.wire) === JSON.stringify(WIRE));

const grouped = C.groupText(text);
ok("the display form is the same characters in six groups",
  C.stripSpace(grouped) === text && grouped.split(" ").length === C.OFFER_GROUPS,
  grouped.slice(0, 40));
ok("a code typed back with different spacing still parses",
  view(C.parseOffer(grouped.replace(/ /g, "\n  "))) === JSON.stringify(OFFER));

/* ── two codes, told apart by prefix before anything is parsed ──────────────── */
ok("an offer is an offer", C.kindOf(grouped) === "offer");
ok("a reply is a reply, whatever its spacing", C.kindOf("DGOPAIRR1: eyJ2 IjoxfQ") === "reply");
ok("anything else is neither", C.kindOf("hello") === "" && C.kindOf("") === "");
throws("a reply is never read as an offer", () => C.parseOffer("DGOPAIRR1:eyJ2IjoxfQ"), /קוד תשובה/);

/* ── refusals: each one names its own reason ────────────────────────────────── */
throws("an empty paste is refused", () => C.parseOffer("   "), /לא הודבק/);
throws("a code with no prefix is refused", () => C.parseOffer("hello world"), /לא קוד הצטרפות/);
{
  const html = C.hebrewWithTokens("אמור להתחיל ב־DGOPAIR1: ולא ב־<b> & HTTP 502");
  ok("a Latin token in a Hebrew sentence is ONE left-to-right word, colon included",
     html.includes('<span class="tok">DGOPAIR1:</span>'));
  ok("a status keeps its number inside the same token", html.includes('<span class="tok">HTTP 502</span>'));
  ok("markup in the sentence is escaped, and an entity is never cut by a token",
     html.includes("&lt;") && html.includes("&amp;") && !/&<span/.test(html));
}
{
  // a sentence the server worded: only what IT marked is a token, and the mark never survives
  const html = C.ticks("מוסיפים `networkingMode=mirrored` תחת `[wsl2]`, ואז `wsl --shutdown` <b>&");
  ok("a backticked run is one token, with its own punctuation inside it",
     html.includes('<span class="tok">networkingMode=mirrored</span>') &&
     html.includes('<span class="tok">[wsl2]</span>') && html.includes('<span class="tok">wsl --shutdown</span>'));
  ok("the marks are gone and the rest of the sentence is escaped", !html.includes("`") && html.includes("&lt;b&gt;&amp;"));
  ok("a sentence with nothing marked has no token", !C.ticks("כך הוגדר לה.").includes("<span"));
  // whichever way the server marks it: its own marks win (a command of several words is ONE token)
  ok("a marked sentence keeps a several-word command whole",
     C.sentence("הרץ `dgo link identity mint` על המכונה").includes('<span class="tok">dgo link identity mint</span>'));
  ok("an unmarked sentence is still read for Latin runs",
     C.sentence("אמור להתחיל ב־DGOPAIR1: כאן").includes('<span class="tok">DGOPAIR1:</span>'));
}
throws("a future format is refused BY NAME, not mis-parsed",
  () => C.parseOffer("DGOPAIR2:eyJhIjoxfQ"), /DGOPAIR2/);
throws("the page's first format is refused by name too",
  () => C.parseOffer("dgo1:eyJhIjoxfQ"), /dgo1/);
throws("a truncated code says it was truncated",
  () => C.parseOffer(text.slice(0, Math.floor(text.length * 0.8))), /חסר|אינו קריא/);
throws("a payload that is not an object is refused",
  () => C.parseOffer("DGOPAIR1:" + Buffer.from("[1,2,3]").toString("base64url")), /אינו הצעה/);
throws("a missing field is named",
  () => {
    const o = { ...WIRE }; delete o.offer_id;
    C.parseOffer(C.encodeOffer(o));
  }, /offer_id/);
throws("an offer with no identity is refused",
  () => C.parseOffer(C.encodeOffer({ ...WIRE, identity: { wg: "x" } })), /זהות/);
ok("an office that only dials publishes no address, and that is a legitimate offer",
  C.parseOffer(C.encodeOffer({ ...WIRE, endpoints: [], listen: undefined })).endpoints.length === 0);

/* ── expiry: the reader refuses it, the network is not asked ────────────────── */
ok("an offer inside its ten minutes is live", C.offerExpired(OFFER) === false);
ok("an offer past its expiry is expired",
  C.offerExpired({ ...OFFER, expires_at: Math.floor(Date.now() / 1000) - 1 }) === true);
ok("an offer with no expiry is not treated as expired",
  C.offerExpired({ ...OFFER, expires_at: 0 }) === false);

/* ── the six digits: the one function the confirm button rests on ───────────── */
ok("the same code in different renderings matches", C.codesMatch("123456", "123 456") === true);
ok("a different code does not match", C.codesMatch("123456", "654321") === false);
ok("an empty code never matches", C.codesMatch("", "") === false && C.codesMatch(null, undefined) === false);
ok("a partial code is not a match", C.codesMatch("12345", "123456") === false);
ok("non-digits are ignored when reading the code", C.digitsOf("12-34-56") === "123456");

/* ── what the screen shows before anyone agrees ─────────────────────────────── */
const d = C.describeOffer(OFFER);
ok("the summary names the office, its tunnel address and the rendezvous",
  d.office_id === "hp-laptop" && d.endpoints.length === 1 && d.rendezvous_id === WIRE.offer_id,
  JSON.stringify(d));
ok("the fingerprint shown is the office's own, as its identity states it",
  d.fingerprint === "3A4B-3343-4492-5A1A", d.fingerprint);
ok("an offer without one falls back to a short form of the key",
  /^[0-9A-Z]{4}-[0-9A-Z]{4}$/.test(C.describeOffer({ ...OFFER, fingerprint: "" }).fingerprint));
ok("the countdown renders as m:ss", C.formatCountdown(600) === "10:00" && C.formatCountdown(-5) === "0:00");

/* ── the refusal that is a decision, and the screen that must offer it ──────── */
/* `pair_api._guard_replace` answers 409 with the platform's own sentence plus a protocol
   instruction ("כדי להחליף אותה שלחו replace: true"). BOTH confirm screens have to read that as
   a decision and offer the second, explicit press; the joining screen had no way forward at all
   until 2026-10-11, at the END of the flow, after both codes had been exchanged. */
const REFUSAL = { status: 409,
  message: "כבר קיימת כאן רשומה בשם hp-laptop — צימוד קודם. כדי להחליף אותה שלחו replace: true." };
const said = C.replaceRefusal(REFUSAL);
ok("a record-already-here refusal is recognised, whichever screen met it",
  said === "כבר קיימת כאן רשומה בשם hp-laptop — צימוד קודם.", JSON.stringify(said));
ok("the protocol instruction is never what a person reads", !/replace/.test(said), said);
ok("a 409 that names no replace is not that refusal",
  C.replaceRefusal({ status: 409, message: "אין slot פנוי (1–254) בשתי הלשכות" }) === "");
ok("another status is not that refusal",
  C.replaceRefusal({ status: 400, message: "כדי להחליף אותה שלחו replace: true." }) === "");
ok("a refusal with no body at all is not that refusal",
  C.replaceRefusal(new Error("Failed to fetch")) === "" && C.replaceRefusal(null) === "");

// ── ONE CODE (v04b-101): an invite is routed to the join, and what it says is read before anything is sent ──
// The text is join_api.invite_text's own shape: DGOJOIN1: + base64url(JSON, sorted keys), padding dropped.
const b64url = (s) => Buffer.from(s).toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const INV = { v: 1, hub: "https://link.example.org", id: "0123456789abcdef", key: "K".repeat(43) + "=",
              pin: "P".repeat(43) + "=", office: "", label: "vps1", direction: "both" };
const invite = C.INVITE_PREFIX + b64url(JSON.stringify(INV));
ok("an invite is an invite, whatever its spacing",
  C.kindOf(invite) === "invite" && C.kindOf(C.groupText(invite, 6) + "\n") === "invite");
ok("an invite is neither an offer nor a reply", C.kindOf(invite) !== "offer" && C.kindOf(invite) !== "reply");
const read = C.parseInvite(C.groupText(invite, 6));
ok("an invite says whose door it opens, for whom, and what is linked",
  read.host === "link.example.org" && read.label === "vps1" && read.office === "" && read.direction === "both",
  JSON.stringify(read));
ok("what the screen shows never carries the invite's key", !JSON.stringify(read).includes(INV.key));
ok("an invite on a port keeps its port",
  C.parseInvite(C.INVITE_PREFIX + b64url(JSON.stringify({ ...INV, hub: "https://link.example.org:8443" }))).host
    === "link.example.org:8443");
throws("a cut invite says it was cut", () => C.parseInvite(invite.slice(0, 30)), /חסרה|אינה קריאה/);
throws("an invite of another version is refused by name",
  () => C.parseInvite(C.INVITE_PREFIX + b64url(JSON.stringify({ ...INV, v: 2 }))), /גרסת/);
throws("an invite to a plain-http door is refused",
  () => C.parseInvite(C.INVITE_PREFIX + b64url(JSON.stringify({ ...INV, hub: "http://link.example.org" }))), /https/);
throws("an offer is not read as an invite", () => C.parseInvite("DGOPAIR1:abc"), /אינה הזמנה/);

// ── why the camera did not turn on (DGO-3799) ─────────────────────────────────────────────────────
// The phone opens the screen on dgo-extend.localhost: a SECURE context. The old reason, guessed from the host's name,
// called it insecure; the reason now follows the browser's own verdict, and names what the person can act on.
const notAllowed = { name: "NotAllowedError" };
ok("a camera refused on a secure page is a missing permission, never an insecure connection",
  /הרשאה/.test(C.cameraReason(notAllowed, true)) && !/לא מאובטח/.test(C.cameraReason(notAllowed, true)),
  C.cameraReason(notAllowed, true));
ok("the permission's reason says where to give it on the phone", /בהגדרות הטלפון ← DGO ← הרשאות ← מצלמה/.test(C.cameraReason(notAllowed, true)));
ok("an insecure page is said only when the browser says it", /לא מאובטח/.test(C.cameraReason(notAllowed, false)));
ok("no camera, a busy camera and no camera API each say their own",
  /לא נמצאה מצלמה/.test(C.cameraReason({ name: "NotFoundError" }, true)) &&
  /תפוסה/.test(C.cameraReason({ name: "NotReadableError" }, true)) &&
  /לא נותן גישה/.test(C.cameraReason({ name: "NoMediaDevices" }, true)));
ok("an unknown failure keeps its name and the way around it",
  /WeirdError/.test(C.cameraReason({ name: "WeirdError" }, true)) && /תמונה/.test(C.cameraReason(undefined, true)));

// ── the phone and the hub (DGO-3799) ──────────────────────────────────────────────────────────────
// A DGO's address is what a person says; any of its doors stands for it. The phone itself is no DGO's address.
ok("a DGO's address is read whatever door, scheme or path it was typed with",
  ["bina-solutions.digital-office.co.il", "https://console.bina-solutions.digital-office.co.il/#/m/x",
   "  Dgo-Extend.Bina-Solutions.Digital-Office.co.il/phone ", "link.bina-solutions.digital-office.co.il."]
    .every((a) => C.hostBase(a) === "bina-solutions.digital-office.co.il"));
ok("a door's label never cuts a name down to its TLD", C.hostBase("link.example") === "link.example");
ok("the phone itself, a bare word and an IP are no DGO's address",
  ["localhost", "console.localhost:8080", "dgo-extend.localhost", "bina", "10.0.0.5", "", "http://"]
    .every((a) => C.hostBase(a) === ""));
const N = "0123456789abcdef01234567";
ok("the second way goes to the DGO's own «חיבור טלפון», with the phone's mark",
  C.hubPhoneUrl("bina-solutions.digital-office.co.il", N) ===
    "https://dgo-extend.bina-solutions.digital-office.co.il/connect?phone=1&from=phone&n=" + N, C.hubPhoneUrl("bina-solutions.digital-office.co.il", N));
ok("no address, or no mark, goes nowhere", C.hubPhoneUrl("localhost", N) === "" && C.hubPhoneUrl("example.org", "") === "" &&
  C.hubPhoneUrl("example.org", "<x>") === "");
ok("the hub hands the invite back to the phone's own pairing screen, never to an address it was given",
  C.phoneReturnUrl(invite, N) === "http://dgo-extend.localhost:8080/connect?join=" + encodeURIComponent(invite) + "&n=" + N &&
  C.phoneReturnUrl(invite, "https://evil.example/") === "http://dgo-extend.localhost:8080/connect?join=" + encodeURIComponent(invite));
const now = 1_000_000_000_000, asked = { n: N, base: "example.org", at: now - 60_000 };
ok("an invite handed back for the phone's own request joins", C.handedBack(invite, N, asked, now) === true);
ok("an invite in a link the phone did not ask for never joins by itself",
  C.handedBack(invite, N, null, now) === false &&                                  // nothing asked
  C.handedBack(invite, "f".repeat(24), asked, now) === false &&                     // another mark
  C.handedBack(invite, N, { ...asked, at: now - 16 * 60_000 }, now) === false &&    // asked too long ago
  C.handedBack(invite, N, { ...asked, base: "other.org" }, now) === false &&        // from another DGO than the one asked
  C.handedBack(invite, N, { ...asked, base: "le.org" }, now) === false &&           // a suffix is not a DGO's name
  C.handedBack(invite, N, { ...asked, base: C.hostBase("example.org:8443") }, now) === true && // a port is no other DGO
  C.handedBack("DGOPAIR1:abc", N, asked, now) === false);                           // not an invite
ok("an office with no door sends the phone to its hub's «חיבור טלפון», by the console's own /go/ form",
  C.hubConsoleUrl("https://link.example.org") === "https://console.example.org/go/dgo-extend/connect?phone=1" && C.hubConsoleUrl("") === "");

console.log(fails ? `\n${fails} broken promise(s).` : "\nall promises kept.");
process.exit(fails ? 1 : 0);
