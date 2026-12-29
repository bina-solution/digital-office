// connect.js — the pairing screens of dgo-extend: show a code, scan a code, paste a code.
//
// The three doors in context/dgo/dgo-extend-plan.md §8 all produce the SAME object — a pairing offer
// — and this file is built around that: one encoder, one parser, one summary, three ways to get the
// text in. What the screen must never do is invent a secret: the offer carries public material only
// (office id, identity public key, ephemeral public key, endpoints, a rendezvous id, an expiry), it
// is what a photographed QR would leak, and the grant itself is written on the server.
//
// THE SERVER CONTRACT this page speaks (pair_api.py owns it; the format is pairing.py's):
//
//   POST api/pair/offer            {direction}          → {rendezvous_id, text, offer, expires_at}
//   GET  api/pair/offer/<rid>                            → {state, code?, peer?, expires_at}
//                                                          state: waiting | claimed | confirmed | expired
//   POST api/pair/reply            {text}               → {state, rendezvous_id, code, peer}
//   POST api/pair/offer/<rid>/confirm  {code}            → {ok, link:{…}}
//   POST api/pair/claim            {text, direction}     → {rendezvous_id, code, peer, reply_text, expires_at}
//   POST api/pair/claim/<rid>      {confirm:true, code}  → {ok, link:{…}}
//
// TWO CODES, BOTH VISUAL. The joining office shows an OFFER; the hosting office reads it and shows a
// REPLY; the joining office reads that back. Nothing crosses a network during a pairing, so it works
// between two machines that accept no inbound connection at all — the only network fact a pairing
// carries is where the tunnel will be dialed afterwards.
//
// WHY THE CODE IS SHOWN ON BOTH SCREENS BEFORE ANY WRITE: the same ECDH-derived six digits rendered
// independently on the two machines is what turns "someone scanned a QR" into "these two people are
// looking at the same link". A tap that agreed without it would approve whatever the camera
// delivered, so each office writes only on its own operator's confirmation.
"use strict";

// the office's language: the page's runtime (bina-lang, inlined in connect.html's head) publishes `L(he, en)`; in
// node (tests/connect-selftest.mjs) there is none, and the words are the Hebrew the tests read
var L = (typeof window !== "undefined" && typeof window.L === "function") ? window.L : function (he) { return he; };

// ── the codes: one format, three doors ──────────────────────────────────────────────────────────
// `DGOPAIR1:` + base64url(JSON) is an OFFER and `DGOPAIRR1:` + base64url(JSON) is a REPLY — exactly
// what apps/dgo-extend/pairing.py writes and reads (`offer_text` / `reply_text`); the gate runs both
// languages against each other (tests/pair_contract.py), because the first version of this page spoke
// a format of its own and nothing noticed. The SAME string is displayed as six whitespace-separated
// groups so a person can read it aloud or type it. The prefix is the version: a future format is
// `DGOPAIR2:` and an old reader refuses it by name instead of mis-parsing it.
var OFFER_PREFIX = "DGOPAIR1:";
var REPLY_PREFIX = "DGOPAIRR1:";
// …and the third code, ONE code (v04b-101): an INVITE the hosting office minted (join_api.py `invite_text`,
// `DGOJOIN1:` + base64url(JSON)). Pasted or scanned on the JOINING office's screen it starts the join at once
// (`POST api/join/accept`): no second code to carry back, no six digits — the invite is the host's consent, and
// the host's identity key it carries pins who may answer.
var INVITE_PREFIX = "DGOJOIN1:";
var OFFER_GROUPS = 6;
var OFFER_TTL_S = 600;                       // an offer lives ten minutes
// the fields of the WIRE offer a reader must find (pairing.parse_offer refuses the same ones)
var OFFER_FIELDS = ["offer_id", "office", "identity", "ephemeral", "expires_at"];

function b64urlEncode(str) {
  var bytes = new TextEncoder().encode(str);
  var bin = "";
  for (var i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64urlDecode(s) {
  var t = String(s).replace(/-/g, "+").replace(/_/g, "/");
  while (t.length % 4) t += "=";
  var bin = atob(t);
  var bytes = new Uint8Array(bin.length);
  for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

function stripSpace(s) {
  return String(s == null ? "" : s).replace(/\s+/g, "");
}

// The display form: the same characters, grouped so a human can carry them across a room without
// losing their place. Grouping is presentation only — `ungroup` is the inverse and the parser always
// ungroups first, so a code that was typed back with different spacing still parses.
function groupText(text, groups) {
  var t = stripSpace(text);
  var n = Math.max(1, groups || OFFER_GROUPS);
  var size = Math.ceil(t.length / n);
  var out = [];
  for (var i = 0; i < t.length; i += size) out.push(t.slice(i, i + size));
  return out.join(" ");
}

// encodeOffer takes the WIRE object (what the server minted) — the page never invents an offer; this
// exists for the simulation and the contract test, which need to produce the text a server would.
function encodeOffer(offer) {
  return OFFER_PREFIX + b64urlEncode(JSON.stringify(offer));
}

// Which of the two codes is this? By prefix, after dropping the display spaces — asked before any
// parsing, because a reply pasted where an offer is expected must be routed, not rejected.
function kindOf(text) {
  var t = stripSpace(text);
  if (t.indexOf(REPLY_PREFIX) === 0) return "reply";
  if (t.indexOf(OFFER_PREFIX) === 0) return "offer";
  if (t.indexOf(INVITE_PREFIX) === 0) return "invite";
  return "";
}

// parseInvite reads what an invite SAYS, for the screen to show before anything is sent: whose door it opens
// and for which office. The server reads it again, whole, and is the only judge (join_api.parse_invite); the
// access key inside is never shown and never leaves this page except to this office's own server.
function parseInvite(text) {
  var t = stripSpace(text);
  if (t.indexOf(INVITE_PREFIX) !== 0) throw new Error(L("זו אינה הזמנה — הזמנה מתחילה ב־", "This is not an invite — an invite starts with ") + INVITE_PREFIX);
  var obj;
  try {
    obj = JSON.parse(b64urlDecode(t.slice(INVITE_PREFIX.length)));
  } catch (e) {
    throw new Error(L("ההזמנה אינה קריאה — כנראה הועתקה חסרה (חסרים תווים בסוף)", "The invite cannot be read — it was probably copied short (characters are missing at the end)"));
  }
  if (!obj || typeof obj !== "object" || obj.v !== 1) throw new Error(L("גרסת ההזמנה אינה מוכרת", "The invite's version is not known"));
  var m = /^https:\/\/([a-z0-9.\-]+)(:\d+)?\/?$/.exec(String(obj.hub || ""));
  if (!m) throw new Error(L("כתובת הלשכה שבהזמנה אינה https://<host>", "The DGO address in the invite is not https://<host>"));
  return { host: m[1] + (m[2] || ""), label: String(obj.label || m[1]).slice(0, 60),
           office: String(obj.office || ""), direction: String(obj.direction || "") };
}

// parseOffer is the only reader of the offer on this side, and it fails in Hebrew with the reason —
// an offer that is a screenshot of the wrong thing, truncated, or from a future version must say
// which. It returns the VIEW the screens draw (office_id, fingerprint, endpoints, …) and keeps the
// untouched wire object under `wire`. A reply is never parsed here: its payload is sealed, and the
// server is the one holding the key that opens it.
function parseOffer(text) {
  var t = stripSpace(text);
  if (!t) throw new Error(L("לא הודבק קוד", "No code was pasted"));
  if (t.indexOf(REPLY_PREFIX) === 0) throw new Error(L("זה קוד תשובה, לא הצעת הצטרפות", "This is an answer code, not a join offer"));
  if (t.indexOf(OFFER_PREFIX) !== 0) {
    var m = /^(DGOPAIR\d+|dgo\d+):/.exec(t);
    if (m) throw new Error(L("הקוד בפורמט " + m[1] + " — הגרסה הזו קוראת " + OFFER_PREFIX + " בלבד",
                             "The code is in the format " + m[1] + " — this version reads only " + OFFER_PREFIX));
    throw new Error(L("זה לא קוד הצטרפות — הוא אמור להתחיל ב־", "This is not a join code — it should start with ") + OFFER_PREFIX);
  }
  var obj;
  try {
    obj = JSON.parse(b64urlDecode(t.slice(OFFER_PREFIX.length)));
  } catch (e) {
    throw new Error(L("הקוד אינו קריא — כנראה הועתק חסר (חסרים תווים בסוף)", "The code cannot be read — it was probably copied short (characters are missing at the end)"));
  }
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) throw new Error(L("הקוד אינו הצעה תקפה", "The code is not a valid offer"));
  var missing = OFFER_FIELDS.filter(function (f) { return obj[f] === undefined || obj[f] === null || obj[f] === ""; });
  if (missing.length) throw new Error(L("בהצעה חסרים שדות: ", "The offer is missing fields: ") + missing.join(", "));
  var ident = obj.identity || {};
  if (typeof ident !== "object" || !ident.ed25519) throw new Error(L("בהצעה אין זהות של הלשכה המצטרפת", "The offer carries no identity of the joining DGO"));
  return {
    office_id: String(obj.office),
    label: String(obj.label || obj.office),
    identity_pubkey: String(ident.ed25519),
    fingerprint: String(ident.fingerprint || ""),
    ephemeral_pubkey: String(obj.ephemeral),
    // an office that can only DIAL publishes no address, and that is a legitimate offer
    endpoints: Array.isArray(obj.endpoints) ? obj.endpoints : [],
    rendezvous_id: String(obj.offer_id),
    expires_at: Number(obj.expires_at) || 0,
    direction: obj.direction || "",
    wire: obj
  };
}

function offerExpired(offer, now) {
  var ts = Number(offer && offer.expires_at) || 0;
  if (!ts) return false;
  var t = typeof now === "number" ? now : Date.now() / 1000;
  return ts < t;
}

// The six digits both screens must agree on. Compared as digits, never as a string: one screen may
// render them with a separator and the other without, and that is not a mismatch.
function digitsOf(code) { return String(code == null ? "" : code).replace(/\D/g, ""); }
function codesMatch(a, b) {
  var x = digitsOf(a), y = digitsOf(b);
  return x.length > 0 && x === y;
}

function formatCountdown(seconds) {
  var s = Math.max(0, Math.floor(seconds || 0));
  var m = Math.floor(s / 60);
  return m + ":" + String(s % 60).padStart(2, "0");
}

function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

// A Hebrew sentence that carries a Latin token — a prefix, a route, an id. The token becomes ONE
// left-to-right word (`.tok`), so its own punctuation stays on its own side: unwrapped, the colon of
// `DGOPAIR1:` was drawn on the far side of the word. Split BEFORE escaping, so an entity is never cut.
function hebrewWithTokens(text) {
  var str = String(text == null ? "" : text), out = "", last = 0, m;
  // a sentence with no Hebrew letter (an English office's own words) has no other direction to isolate a token
  // from: cut into Latin runs, every word of it would be drawn as a token (DGO-3313)
  if (!/\p{Script=Hebrew}/u.test(str)) return escapeHtml(str);
  var re = /[A-Za-z][A-Za-z0-9_.\/-]*:?(?: \d[\d.:]*)*/g;
  while ((m = re.exec(str))) {
    out += escapeHtml(str.slice(last, m.index)) + '<span class="tok">' + escapeHtml(m[0]) + "</span>";
    last = m.index + m[0].length;
  }
  return out + escapeHtml(str.slice(last));
}

// A sentence the SERVER worded, in which a `backticked` run is something a person types or looks for
// (a file, a line of configuration, a command). The run becomes one token; nothing else is guessed —
// `hebrewWithTokens` would cut `networkingMode=mirrored` in two at the equals sign.
function ticks(text) {
  return escapeHtml(text).replace(/`([^`]+)`/g, '<span class="tok">$1</span>');
}

// A sentence from the server, whichever way it marks what is to be typed: the server's own marks win
// (a command of several words is ONE token), and a sentence with none is read for Latin runs.
function sentence(text) {
  return /`[^`]+`/.test(String(text == null ? "" : text)) ? ticks(text) : hebrewWithTokens(text);
}

// THE REFUSAL THAT IS A DECISION, not an error: the office already holds a record under the other
// office's name, so the server answers 409 and names `replace` (pair_api._guard_replace). It is taken
// on whichever screen met it — and BOTH screens must offer it: the copy of this that lived inside
// `claim` alone left the JOINING screen with no way forward at all, at the END of the flow, after both
// codes had been exchanged (measured 2026-10-11: the owner pressed אישור and the office's whole answer
// was «כדי להחליף אותה שלחו replace: true» — a protocol instruction, with nothing to press).
// The sentence returned is the platform's own, with that instruction taken off; "" means it is not this.
function replaceRefusal(err) {
  var status = Number((err || {}).status) || 0;
  var message = String((err || {}).message || "");
  if (status !== 409 || !/replace/.test(message)) return "";
  return message.replace(/\s*(?:כדי להחליף|To replace it)[^.]*\.?\s*$/, "").trim();
}

// describeOffer — what a person must see BEFORE agreeing, in the order they need it.
function describeOffer(offer) {
  var eps = (offer.endpoints || []).map(function (e) {
    return typeof e === "string" ? e : [e.host, e.port].filter(Boolean).join(":");
  });
  return {
    office_id: String(offer.office_id || ""),
    fingerprint: String(offer.fingerprint || shortFingerprint(offer.identity_pubkey)),
    endpoints: eps,
    rendezvous_id: String(offer.rendezvous_id || ""),
    expires_at: Number(offer.expires_at) || 0
  };
}

// A fingerprint a person can compare aloud: the first four groups' worth of characters of the
// identity key, uppercase. Not a security boundary on its own — the six-digit code is — it exists so
// two screens can be told apart at a glance.
function shortFingerprint(pub) {
  var s = stripSpace(pub).replace(/^ed25519:/, "").replace(/[^A-Za-z0-9]/g, "").toUpperCase();
  if (!s) return "";
  return (s.slice(0, 4) + "-" + s.slice(4, 8));
}

// Why the camera did not turn on, in the words a person can act on: `e` is what getUserMedia threw, `secure` the
// BROWSER's own verdict on the page (window.isSecureContext). «Insecure» is never a guess from the host's name: the
// guess called every *.localhost insecure, the phone opens this screen on dgo-extend.localhost — a secure context —
// and so it was sent to fix a connection that was fine, while the real cause, a camera its app had not been given,
// went unsaid (DGO-3799).
function cameraReason(e, secure) {
  var name = (e && e.name) || "";
  if (secure === false)
    return L("הדפדפן חוסם מצלמה בחיבור לא מאובטח — פתחו את הלשכה ב־https", "The browser blocks the camera on an insecure connection — open the DGO over https");
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError")
    return L("לא ניתנה הרשאה למצלמה. בטלפון: בהגדרות הטלפון ← DGO ← הרשאות ← מצלמה; בדפדפן: סמל המנעול שליד הכתובת. אחר כך לוחצים שוב.",
             "The camera was not allowed. On a phone: Settings → Apps → DGO → Permissions → Camera; in a browser: the lock beside the address. Then press again.");
  if (name === "NotFoundError" || name === "OverconstrainedError" || name === "DevicesNotFoundError")
    return L("לא נמצאה מצלמה במכשיר הזה — אפשר לבחור תמונה של הקוד, או להדביק אותו", "No camera was found on this device — choose a picture of the code, or paste it");
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError")
    return L("המצלמה תפוסה בידי יישום אחר — סוגרים אותו ולוחצים שוב", "Another app is holding the camera — close it and press again");
  if (name === "NoMediaDevices")
    return L("הדפדפן הזה לא נותן גישה למצלמה — אפשר לבחור תמונה של הקוד, או להדביק אותו", "This browser gives no access to a camera — choose a picture of the code, or paste it");
  return L("המצלמה לא נדלקה: ", "The camera did not turn on: ") + (name || L("שגיאה", "error")) + L(" — אפשר לבחור תמונה שצולמה בטלפון", " — you can choose a picture taken with a phone");
}

// ── THE PHONE AND THE HUB (DGO-3799): the addresses between them, pure so the selftest holds them ─────────────
// A DGO's address is the name a person says — bina-solutions.digital-office.co.il — and its doors are labels on
// it: console., dgo-extend., link., auth., signin. Any of them, typed or read off an invite, stands for the DGO.
var DOOR_LABELS = ["console", "dgo-extend", "link", "auth", "signin"];
var HOST_RE = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d{1,5})?$/;
// the phone's own pairing screen, as its core serves it: 127.0.0.1:8080 for *.localhost (CameraOrigins.CORE_PORT).
// The screen itself, not the console around it: the mark the phone wrote before it left lives in this screen's
// own storage, and no console link is built by hand (G95).
var PHONE_SCREEN = "http://dgo-extend.localhost:8080/";
var HANDBACK_TTL_MS = 15 * 60 * 1000;
var NONCE_RE = /^[a-f0-9]{16,64}$/;

// hostBase is the DGO an address names, or "" for what is no DGO's address on the internet (the phone itself).
function hostBase(addr) {
  var s = String(addr == null ? "" : addr).trim().toLowerCase().replace(/^[a-z][a-z0-9+.-]*:\/\//, "");
  s = s.split(/[\/?#]/)[0].replace(/\.$/, "");
  if (!HOST_RE.test(s)) return "";
  var name = s.replace(/:\d+$/, "");
  if (name === "localhost" || /\.localhost$/.test(name) || /^[\d.]+$/.test(name)) return "";
  var cut = s.split(".");
  // a door's label comes off, never down to a bare TLD: «link.example» stays a name of two labels
  if (cut.length > 2 && DOOR_LABELS.indexOf(cut[0]) >= 0) cut.shift();
  return cut.join(".");
}
// hubPhoneUrl is where the phone goes for the second way: the DGO's own sign-in, then its «חיבור טלפון» with
// the phone's one-time mark, which comes back with the invite (handedBack). "" for an address that is no DGO's.
// The hub's half is the pairing page itself with ?phone=1 — never a path of its own: every lowercase name is an
// office's id, and /phone was the declaration page of the herd's office «phone» (the second reader, DGO-3799).
function hubPhoneUrl(addr, nonce) {
  var base = hostBase(addr);
  if (!base || !NONCE_RE.test(String(nonce || ""))) return "";
  return "https://dgo-extend." + base + "/connect?phone=1&from=phone&n=" + nonce;
}
// phoneReturnUrl is the one place the hub sends an invite: the phone's own pairing screen, on the device that
// asked — a fixed address, never one read from the request (no open redirect).
function phoneReturnUrl(text, nonce) {
  var n = NONCE_RE.test(String(nonce || "")) ? String(nonce) : "";
  return PHONE_SCREEN + "connect?join=" + encodeURIComponent(stripSpace(text)) + (n ? "&n=" + n : "");
}
// handedBack: an invite that came in a link joins only when it answers THIS phone's own request — the mark it
// wrote before it left for the sign-in, still fresh, from the DGO it was sent to. Anything else is a link someone
// made, and a link someone made never joins a phone by itself.
function handedBack(text, nonce, asked, now) {
  if (!asked || !NONCE_RE.test(String(nonce || "")) || asked.n !== nonce) return false;
  if (!(now - Number(asked.at) >= 0 && now - Number(asked.at) < HANDBACK_TTL_MS)) return false;
  var inv;
  try { inv = parseInvite(text); } catch (e) { return false; }
  // names, not ports: an address typed with one (example.org:8443) is the same DGO as its invite's host
  var base = String(asked.base || "").replace(/:\d+$/, ""), host = inv.host.replace(/:\d+$/, "");
  return !!base && (host === base || host.slice(-(base.length + 1)) === "." + base);
}
// hubConsoleUrl is the «חיבור טלפון» of the DGO a hub address names (an office with no door of its own sends
// the phone to its hub's); "" when the address is no DGO's. The console's own form, /go/<ref>, which it resolves
// when the link is opened and which survives a typed sign-in — a #/m/ route does not (G95, DGO-1433).
function hubConsoleUrl(hub) {
  var base = hostBase(hub);
  return base ? "https://console." + base + "/go/dgo-extend/connect?phone=1" : "";
}

// ─────────────────────────────────────────────────────────────────────────────────────────────────
// The browser half. Guarded so the pure half above is testable in node (tests/connect-selftest.mjs).
// ─────────────────────────────────────────────────────────────────────────────────────────────────
var API = {
  OFFER_PREFIX: OFFER_PREFIX, REPLY_PREFIX: REPLY_PREFIX, INVITE_PREFIX: INVITE_PREFIX, OFFER_GROUPS: OFFER_GROUPS,
  OFFER_TTL_S: OFFER_TTL_S, OFFER_FIELDS: OFFER_FIELDS, kindOf: kindOf, parseInvite: parseInvite,
  encodeOffer: encodeOffer, parseOffer: parseOffer, groupText: groupText, stripSpace: stripSpace,
  offerExpired: offerExpired, codesMatch: codesMatch, digitsOf: digitsOf,
  formatCountdown: formatCountdown, describeOffer: describeOffer, shortFingerprint: shortFingerprint,
  hebrewWithTokens: hebrewWithTokens, ticks: ticks, sentence: sentence,
  replaceRefusal: replaceRefusal, cameraReason: cameraReason,
  hostBase: hostBase, hubPhoneUrl: hubPhoneUrl, phoneReturnUrl: phoneReturnUrl, handedBack: handedBack,
  hubConsoleUrl: hubConsoleUrl
};
if (typeof module !== "undefined" && module.exports) { module.exports = API; }
if (typeof window !== "undefined") { window.DgoConnect = API; }

if (typeof document !== "undefined") (function () {
  var $ = function (id) { return document.getElementById(id); };
  var esc = escapeHtml;
  var MODES = ["show", "scan", "paste"];
  var mode = "show";
  var NAV = null, QR_LIB = (typeof qrcode === "function") ? qrcode : null;
  // `role` is which office this screen is in THIS pairing: the joiner showed the offer and confirms
  // on the offer's route; the host read it and confirms on the claim's. It decides the confirm route,
  // so it is set where the server answered, never guessed from which panel is open.
  var state = { offer: null, rid: null, timer: null, poll: null, code: null, link: null,
                scanner: null, stream: null, role: null, zoom: 1, cam: null };
  // which screen this is (DGO-3799): PHONE — a phone that waits for an invite, its own screen (enterPhone);
  // HUB — the computer's «חיבור טלפון», connect?phone=1 (enterHub). Neither shows the pairing's three doors.
  var PHONE = false, HUB = false;

  // ── one place every server call goes through, so the "not built yet" answer is one behaviour ──
/* @bina-said:start */
// (in the office's language: the page's `L` from the bina-lang runtime when it has one, else the Hebrew — DGO-3313)
var binaSaid = (status) => ((L) => (!status ? L("אין תשובה מהשירות", "The service did not answer")
  : status < 300 ? L("התשובה אינה מה שהמסך ציפה לו — רענן את הדף", "The response wasn't what this page expected — refresh the page")
  : status === 401 ? L("הכניסה פגה — רענן את הדף", "Your sign-in expired — refresh the page")
  : status === 403 ? L("אין הרשאה לפעולה הזאת", "You don't have permission to do this")
  : status === 404 ? L("השירות לא מכיר את הבקשה הזאת", "The service doesn't recognize this request")
  : status > 501 && status < 505 ? L("השירות אינו זמין כרגע", "The service is not available right now")
  : status >= 500 ? L("השירות נתקל בשגיאה", "The service ran into an error")
  : L("הבקשה נדחתה", "The request was refused")))(
    (typeof window !== "undefined" && typeof window.L === "function") ? window.L : (he) => he);
// a request that could not even be sent answers like one that was refused, with status 0
var binaNoAnswer = () => ({ ok: false, status: 0, json: async () => ({}), text: async () => "" });
/* @bina-said:end */
  async function api(path, opts) {
    var r = await fetch(path, opts).catch(binaNoAnswer);
    var body = {};
    try { body = await r.json(); } catch (e) { /* empty body is a legitimate answer */ }
    if (!r.ok) {
      var err = new Error(body.error || binaSaid(r.status));
      err.status = r.status;
      // THE SERVER'S OWN SENTENCE, when it sent one, is about THIS request — a lost claim, a code
      // that does not match, a record that is already here. Only a body-less 404/405/501 is the
      // route itself missing, and only that one should be guessed at.
      err.said = !!body.error;
      err.body = body;   // the rest of a refusal: a phone's 409 names the verbs that stand (phoneMode)
      throw err;
    }
    return body;
  }
  function post(p, b) {
    return api(p, { method: "POST", headers: { "content-type": "application/json" },
                    body: JSON.stringify(b || {}) });
  }

  function alerts(html, kind) {
    $("alerts").innerHTML = html ? '<div class="callout ' + (kind || "") + '">' + html + "</div>" : "";
  }

  // A 404/405 with NO sentence from the server is not a user error: it is the server half not having
  // landed yet (pairing.py, DGO-33). Saying which endpoint is missing is the difference between a
  // screen an engineer can finish and one that looks broken.
  // …and a 404 that DID carry a sentence is a different thing entirely: the office answered in its own
  // words — «אין כאן בקשת צימוד חיה במזהה הזה (אולי היא פגה, או שהיישום אותחל)» — and reading that
  // as "this server is an older version" sends the operator looking for a missing command while the
  // real answer was already on the screen (measured 2026-10-11 12:06: the owner pressed אישור nine
  // times against exactly that sentence).
  function notBuilt(e, path) {
    // The office already says, at the top of this page, why it refuses (it has no identity yet):
    // the same sentence a second time, in red, is noise — the first one is brought into view.
    var known = $("selfRefused");
    if (known && e.status === 409) {
      alerts("");
      try { known.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (x) { /* not fatal */ }
      return false;
    }
    var missing = !e.said && (e.status === 404 || e.status === 405 || e.status === 501);
    alerts(missing
      ? "<b>" + L("השרת של הלשכה הזאת אינו מכיר את הפעולה.", "This DGO's server does not know the action.") + "</b> " +
        L("חסרה לו הפקודה", "It lacks the command") + " <span class='tok'>" +
        esc(path) + "</span> " + L("— הוא מריץ גרסה שקודמת לצימוד מהמסך.", "— it runs a version older than pairing from the screen.")
      : "<b>" + L("הפעולה נכשלה:", "The action failed:") + "</b> " + sentence(e.message), missing ? "warn" : "bad");
    return missing;
  }

  // ── the menu: an app DECLARES its menu, the component builds it (DGO-52) ─────────────────────
  function mountNav() {
    if (NAV || typeof BinaNav === "undefined") return NAV;
    var el = $("sideNav"); if (!el) return null;
    NAV = BinaNav.mount(el, {
      id: "dgo-connect",
      brand: { name: L("הצטרפות לשכה", "Pair a DGO"), sub: L("הרחבת הלשכה", "DGO Extend"), avatar: L("ה", "D") },
      sections: [
        { id: "way", title: L("דרך החיבור", "The way to link"), items: [] }
      ],
      footer: { text: L("הקוד נוצר בלשכה הזו · עשר דקות", "The code is made in this DGO · ten minutes") }
    });
    return NAV;
  }

  // icon names the shared menu actually draws (bina-nav's set): an unknown name falls back to a dot
  var WAYS = { show: { label: L("הצגת קוד", "Show a code"), icon: "grid" }, scan: { label: L("סריקה במצלמה", "Scan with the camera"), icon: "image" },
               paste: { label: L("הדבקת קוד", "Paste a code"), icon: "edit" },
               useLabel: { label: L("סריקה במצלמה", "Scan with the camera"), icon: "camera" } };
  var STEP_NAMES = [L("בחירת דרך", "Choose a way"), L("הקוד", "The code"), L("קוד אישור", "Confirmation code"), L("סיום", "Done")];

  function currentStep() {
    if (state.link) return 3;
    if (state.code) return 2;
    if ((mode === "show" && state.rid && state.role === "joiner") || (mode !== "show" && state.offer && state.role !== "joiner")) return 1;
    return 0;
  }

  function renderNav() {
    var nav = mountNav(); if (!nav) return;
    nav.setItems("way", MODES.map(function (m) {
      return { id: m, label: WAYS[m].label, icon: WAYS[m].icon, title: WAYS[m].label,
               active: m === mode, onClick: function () { setMode(m); } };
    }), 0);
  }

  function renderWays() {
    var host = $("ways"); if (!host) return;
    host.innerHTML = MODES.map(function (m) {
      return '<button type="button" class="btn ' + (m === mode ? "" : "ghost") + ' sm" data-way="' + m +
             '" aria-pressed="' + (m === mode) + '">' + esc(WAYS[m].label) + "</button>";
    }).join("");
    Array.prototype.forEach.call(host.querySelectorAll("button"), function (b) {
      b.addEventListener("click", function () { setMode(b.dataset.way); });
    });
  }

  function setMode(m) {
    if (PHONE || HUB) return;   // the phone's screen and the hub's «חיבור טלפון» have no doors to switch between
    if (MODES.indexOf(m) < 0) m = "show";
    mode = m;
    renderWays();
    MODES.forEach(function (x) { $("panel" + x[0].toUpperCase() + x.slice(1)).classList.toggle("hidden", x !== m); });
    $("panelDone").classList.toggle("hidden", !state.link);
    if (m !== "scan") stopCamera();
    renderNav();
  }

  function renderSteps() {
    var cur = currentStep();
    var html = "";
    for (var i = 0; i < 3; i++) {
      html += '<span class="cx-step" data-on="' + (i === cur ? 1 : 0) + '" data-done="' + (i < cur ? 1 : 0) + '">' +
              // a step that is behind you carries the office's drawn check, not a text glyph
              '<span class="n">' + (i < cur ? BinaNav.svg("check") : (i + 1)) + "</span>" + esc(STEP_NAMES[i]) + "</span>";
    }
    $("steps").innerHTML = html;
  }

  // ── the QR itself: the encoder is vendored (static/vendor/qrcode), and drawing is a canvas of
  //    modules — no third-party image tag, nothing fetched, so it renders offline as well.
  function drawQr(text, canvas, level) {
    var cv = canvas || $("qr");
    if (!QR_LIB || !text) { cv.classList.add("hidden"); return; }
    // The reply is the longer of the two codes (a sealed grant and a signature), so it is drawn at
    // the LOW correction level: fewer, larger modules read better off a screen than a denser code
    // that could survive damage a screen never has.
    var qr = QR_LIB(0, level || "M");
    qr.addData(text);
    qr.make();
    // A denser code gets a bigger picture, not smaller modules: the offer fits 280px, the reply (about
    // twice the text) is drawn up to 560px so a laptop camera can still resolve one module.
    // AS LARGE AS THE SCREEN ALLOWS. The other office reads this with a camera, across a desk, and
    // the size of one module on THIS screen is what decides whether it can — 280px was a code a
    // laptop camera could see and not read (measured 2026-10-04). Drawn at whole pixels per module
    // (a fractional scale blurs the edges a decoder looks for) and then shown at up to the smaller
    // side of the window.
    var n = qr.getModuleCount(), pad = 4;
    var room = Math.max(280, Math.min(window.innerWidth - 48, window.innerHeight - 120, 900));
    var scale = Math.max(3, Math.floor(room / (n + pad * 2)));
    cv.width = cv.height = (n + pad * 2) * scale;
    var ctx = cv.getContext("2d");
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = "#000";
    for (var r = 0; r < n; r++) for (var c = 0; c < n; c++) {
      if (qr.isDark(r, c)) ctx.fillRect((c + pad) * scale, (r + pad) * scale, scale, scale);
    }
    cv.classList.remove("hidden");
    cv.style.maxWidth = "100%"; cv.style.height = "auto"; cv.style.imageRendering = "pixelated";
    cv.style.cursor = "zoom-in";
    cv.title = L("לחיצה מציגה את הקוד על כל המסך", "Click to show the code full screen");
    // one click = the code alone, on a white page, as large as the display: what a camera wants
    cv.onclick = function () {
      if (document.fullscreenElement) { document.exitFullscreen(); return; }
      var host = cv.parentElement;
      host.style.background = "#fff";
      (host.requestFullscreen ? host.requestFullscreen() : Promise.reject()).catch(function () {});
    };
    if (!canvas) $("qrEmpty").classList.add("hidden");
  }

  function renderOffer(offer, text) {
    state.offer = offer;
    $("offerText").textContent = groupText(text);
    $("offerTextBox").classList.remove("hidden");
    $("btnCopy").classList.remove("hidden");
    $("btnStopOffer").classList.remove("hidden");
    $("btnOffer").textContent = L("קוד חדש", "New code");
    drawQr(text);
    var d = describeOffer(offer);
    var left = d.expires_at ? d.expires_at - Date.now() / 1000 : OFFER_TTL_S;
    $("offerState").innerHTML = '<span class="pill ok">' + L("הצעה פעילה", "Offer active") + '</span> ' +
      '<span class="cx-timer" id="ttl" data-low="' + (left < 60 ? 1 : 0) + '">' + formatCountdown(left) + "</span>";
    var box = document.createElement("div");
    box.className = "cx-kv";
    box.innerHTML = '<div><div class="k">' + L("מזהה הלשכה", "DGO ID") + '</div><div class="v mono">' + esc(d.office_id) + "</div></div>" +
      '<div><div class="k">' + L("טביעת זהות", "Fingerprint") + '</div><div class="v mono">' + esc(d.fingerprint) + "</div></div>" +
      '<div><div class="k">' + L("כתובת למנהרה", "Tunnel address") + '</div>' + (d.endpoints.length
        ? '<div class="v mono">' + esc(d.endpoints.join(" · ")) + "</div>"
        : '<div class="v">' + L("אין — הלשכה הזאת רק מחייגת", "None — this DGO only dials out") + '</div>') + "</div>" +
      '<div><div class="k">' + L("מזהה הזדמנות", "Rendezvous ID") + '</div><div class="v mono" title="' + esc(d.rendezvous_id) + '">' +
        esc(d.rendezvous_id.slice(0, 8)) + "</div></div>";
    var prev = $("qrBox").querySelector(".cx-kv"); if (prev) prev.remove();
    $("qrBox").appendChild(box);
    $("showConfirm").innerHTML = L(
      '<div class="callout"><b>השלב הבא:</b> בלשכה המארחת סורקים את הקוד הזה, והיא מציגה <b>קוד תשובה</b>. ' +
      'את קוד התשובה קוראים כאן — ב„סריקה במצלמה” או ב„הדבקת קוד” — ואז שני המסכים מציגים את אותן שש ספרות.</div>',
      '<div class="callout"><b>Next step:</b> the hosting DGO scans this code, and it shows an <b>answer code</b>. ' +
      'The answer code is read here — with “Scan with the camera” or “Paste a code” — and then both screens show the same six digits.</div>');
    tick();
  }

  function tick() {
    if (state.timer) clearInterval(state.timer);
    state.timer = setInterval(function () {
      var el = $("ttl"); if (!el || !state.offer || !state.offer.expires_at) return;
      var left = state.offer.expires_at - Date.now() / 1000;
      el.textContent = formatCountdown(left);
      el.dataset.low = left < 60 ? "1" : "0";
      if (left <= 0) { clearInterval(state.timer); expireOffer(); }
    }, 1000);
  }

  function expireOffer() {
    stopPolling();
    $("offerState").innerHTML = '<span class="pill bad">' + L("פג תוקף", "Expired") + '</span>';
    alerts(L("תוקף הקוד פג — יש להציג קוד חדש.", "The code expired — show a new code."), "warn");
    renderNav();
  }

  // ── show: mint the offer, then WAIT for the other side. The poll is the screen's whole job. ──
  async function mintOffer() {
    var btn = $("btnOffer"); btn.disabled = true;
    alerts("");
    try {
      var res = await post("api/pair/offer", { direction: $("direction").value });
      var text = res.text || res.qr_text || encodeOffer(res.offer);
      // drawn from the TEXT the server minted, through the same parser the other office will use:
      // a field this screen shows is then a field the other screen will read.
      var offer = parseOffer(text);
      state.rid = res.rendezvous_id || offer.rendezvous_id;
      state.role = "joiner";
      renderOffer(offer, text);
      startPolling();
    } catch (e) {
      notBuilt(e, "POST /api/pair/offer");
    } finally { btn.disabled = false; renderNav(); renderSteps(); }
  }

  function startPolling() {
    stopPolling();
    state.poll = setInterval(async function () {
      if (!state.rid) return;
      try {
        var res = await api("api/pair/offer/" + encodeURIComponent(state.rid));
        if (res.state === "claimed" && res.code) {
          stopPolling();
          state.code = res.code;
          state.role = "joiner";
          renderConfirm(res.code, res.peer || {}, "offer");
        } else if (res.state === "expired") {
          expireOffer();
        } else if (res.state === "confirmed") {
          stopPolling();
          done(res.link || {});
        }
      } catch (e) { /* a poll that fails is retried; only the mint is a user-visible failure */ }
    }, 2500);
  }
  function stopPolling() { if (state.poll) clearInterval(state.poll); state.poll = null; }

  // ── the confirmation step, shared by all three doors: the SAME markup and the same rule ──────
  // WHICH PANEL a door reads and writes: the number of this ternary is why a refusal could be
  // answered on one screen and not the other — it is named once, here.
  function panel(side) {
    return $(side === "offer" ? "showConfirm" : (side === "scan" ? "scanOut" : "pasteOut"));
  }

  // ONE refusal, ONE way forward, on BOTH roles: the same decision the host has always been able to
  // take, offered where the refusal was met. The words are the platform's own minus the protocol
  // instruction, which is a thing to SEND and never a thing to read.
  function offerReplace(box, e, retry) {
    var said = replaceRefusal(e);
    if (!said || state.replace || !box) return false;
    box.insertAdjacentHTML("beforeend",
      '<div class="callout warn"><b>' + hebrewWithTokens(said) + "</b>" +
      '<div class="cx-actions"><button class="btn" id="btnReplace" type="button">' +
      L("להחליף את הרשומה הקיימת ולהמשיך", "Replace the existing record and continue") + "</button></div></div>");
    $("btnReplace").addEventListener("click", function () { state.replace = true; this.disabled = true; retry(); });
    return true;
  }

  function renderConfirm(code, peer, side, replyText) {
    var box = panel(side);
    var other = side === "offer" ? "pasteOut" : "showConfirm";
    if (other) $(other).innerHTML = "";
    // THE HOST'S HALF: the reply is shown before the six digits, because the other office cannot
    // compute them until it has read it. Public material and a sealed grant — it may be photographed.
    var codeBox =
      '<div class="callout ok" id="confirmBox"><b>' + L("קוד האישור", "The confirmation code") + "</b> " +
      L("— ודאו שהוא זהה בשתי הלשכות לפני האישור.", "— make sure it is the same in both DGOs before you confirm.") +
      '<div class="cx-code" id="sasCode">' + esc(digitsOf(code).replace(/(\d{3})(\d{3})/, "$1 $2")) + "</div>" +
      (peer.office_id ? '<div class="small">' + L("הלשכה השנייה:", "The other DGO:") + ' <span class="tok">' + esc(peer.office_id) +
        '</span> · ' + L("טביעת זהות", "fingerprint") + ' <span class="tok">' + esc(peer.fingerprint || "") + "</span></div>" : "") +
      "</div>" +
      '<div class="cx-actions"><button class="btn" id="btnConfirm" type="button">' + L("הקודים זהים — אישור", "The codes match — confirm") + "</button>" +
      '<span class="pg-hint">' + L("אישור כאן כותב את הקישור ואת המפתחות. אין דרך חזרה חוץ מהסרת הקישור.", "Confirming here writes the link and the keys. There is no way back except removing the link.") + "</span></div>";
    var reply = replyText
      ? '<div class="callout"><b>' + L("קוד התשובה", "The answer code") + "</b> " +
        L("— הלשכה המצטרפת סורקת אותו (או מדביקה את הטקסט) במסך הצימוד שלה.", "— the joining DGO scans it (or pastes the text) on its pairing screen.") +
        '<div class="cx-actions"><button class="btn ghost sm" id="btnCopyReply" type="button">' + L("העתקת קוד התשובה", "Copy the answer code") + "</button></div></div>" +
        '<div class="field"><label>' + L("קוד התשובה כטקסט", "The answer code as text") + '</label><div class="keybox" id="replyText"></div></div>' +
        '<div class="cx-qr"><canvas id="replyQr" width="0" height="0"></canvas></div>'
      : "";
    box.innerHTML = codeBox + reply;
    $("btnConfirm").addEventListener("click", function () { confirmCode(side); });
    if (replyText) {
      $("replyText").textContent = groupText(replyText);
      drawQr(replyText, $("replyQr"), "L");
      $("btnCopyReply").addEventListener("click", async function () {
        try { await navigator.clipboard.writeText(replyText); this.textContent = L("הועתק", "Copied"); }
        catch (e) { this.textContent = L("העתקה ידנית", "Copy by hand"); }
      });
    }
    renderNav(); renderSteps();
    try { $("confirmBox").scrollIntoView({ block: "start", behavior: "smooth" }); } catch (e) {}
  }

  async function confirmCode(side) {
    var btn = $("btnConfirm"); if (btn) btn.disabled = true;
    var path = state.role === "joiner" ? ("api/pair/offer/" + encodeURIComponent(state.rid) + "/confirm")
                                       : ("api/pair/claim/" + encodeURIComponent(state.rid));
    try {
      var res = await post(path, { code: state.code, confirm: true, replace: !!state.replace });
      state.render = res.render || null;
      done(res.link || res);
    } catch (e) {
      if (btn) btn.disabled = false;
      // The joining office meets the same record-already-here refusal the host can answer; before
      // this line it met a dead end (2026-10-11), after both codes had already been exchanged.
      if (offerReplace(panel(side), e, function () { confirmCode(side); })) return;
      notBuilt(e, "POST /" + path);
    }
  }

  function done(link, joined) {
    state.link = link;
    stopPolling(); stopCamera();
    var spent = $("btnConfirm"); if (spent && spent.parentElement) spent.parentElement.remove();
    var r = state.render || {};
    var listens = (link.dial === "host") === (link.role === "joiner");
    // the KEY says which side this office is, the value is only the address: a sentence and an
    // address in one cell was cut at every width (the screenshots of 2026-10-05)
    var relay = link.dial === "relay";
    var tunnelKey = relay ? L("המנהרה", "The tunnel") : (listens ? L("הלשכה הזאת מאזינה בכתובת", "This DGO listens at") : L("הלשכה הזאת מחייגת אל", "This DGO dials"));
    var addr = relay ? "" : (link.endpoint || "") + ":" + (link.port || "");
    var dir = { use: L("משתמשים כאן ביישומים שלה", "We use its apps here"), serve: L("היא משתמשת ביישומים מכאן", "It uses the apps from here"),
                both: L("דו־כיווני", "Both ways") }[link.direction] || "";
    $("doneOut").innerHTML =
      (joined
        ? '<div class="callout ok"><b>' + L("הלשכה הזאת הצטרפה.", "This DGO joined.") + "</b> " +
          L("הקישור נכתב בשתי הלשכות — ההזמנה הייתה האישור של הלשכה השנייה — והמנהרה עולה דרך דלת הקישור שלה.",
            "The link is written in both DGOs — the invite was the other DGO's approval — and the tunnel comes up through its link door.") + "</div>"
        : '<div class="callout ok"><b>' + L("הצימוד נכתב בלשכה הזאת.", "The pairing is written in this DGO.") + "</b> " +
          L("הקישור עולה כשגם הלשכה השנייה מאשרת את אותו קוד אצלה.", "The link comes up when the other DGO confirms the same code too.") + "</div>") +
      (r.ok === false ? '<div class="callout warn"><b>' + L("המנהרה עוד לא רונדרה:", "The tunnel is not rendered yet:") + "</b> " + esc(r.error || "") + "</div>" : "") +
      '<div class="cx-kv">' +
      '<div><div class="k">' + L("לשכה", "DGO") + '</div><div class="v">' + esc(link.label || link.office || "") +
        ' <span class="mono">' + esc(link.office || "") + "</span></div></div>" +
      '<div><div class="k">' + L("טביעת זהות", "Fingerprint") + '</div><div class="v mono">' + esc(link.fingerprint || "") + "</div></div>" +
      '<div><div class="k">' + L("מה הקישור מאפשר", "What the link allows") + '</div><div class="v">' + esc(dir) + "</div></div>" +
      '<div><div class="k">' + esc(tunnelKey) + "</div>" + (relay
        ? '<div class="v">' + L("דרך לשכה שלישית", "Through a third DGO") + "</div>"
        : '<div class="v"><span class="tok">' + esc(addr) + "</span></div>") + "</div>" +
      "</div>" +
      '<div class="cx-actions"><button class="btn" id="btnDoneList" type="button" ' +
      'title="' + L("חוזר לרשימת הלשכות המחוברות — הלשכה הזאת מופיעה שם עם מצב הקישור", "Back to the list of linked DGOs — this DGO appears there with the link's state") + '">' +
      L("לרשימת הלשכות המחוברות", "To the list of linked DGOs") + "</button></div>";
    $("btnDoneList").addEventListener("click", function () { location.href = "./"; });
    $("panelDone").classList.remove("hidden");
    setMode(mode);
    renderNav(); renderSteps();
  }

  // ── scan: the camera stays in this browser. Native BarcodeDetector first (Chrome on the platforms
  //    that have it), the vendored decoder otherwise — the same offer either way.
  async function startCamera() {
    alerts("");
    var video = $("cam");
    try {
      // no mediaDevices at all: an insecure page (the browser hides it there) or a browser without cameras — said
      // by cameraReason, not as «undefined is not an object»
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw { name: "NoMediaDevices" };
      // FULL RESOLUTION, asked for explicitly. The default a browser hands out is 640x480, and a
      // code on another machine's screen across a desk is then ~1 pixel per module — measured
      // 2026-10-04: the laptop's camera saw the other screen plainly and decoded nothing. `ideal`
      // (never `exact`) so a camera that has less still opens.
      state.stream = await navigator.mediaDevices.getUserMedia({ video: {
        facingMode: "environment", width: { ideal: 3840 }, height: { ideal: 2160 }, frameRate: { ideal: 15 } } });
      video.srcObject = state.stream;
      await video.play();
      tuneCamera();
      $("camOff").classList.add("hidden");
      $("camFrame").classList.remove("hidden");
      $("camBox").dataset.on = "1";
      $("camZoomRow").classList.remove("hidden");
      $("btnScan").disabled = true;
      $("btnScanStop").disabled = false;
      $("scanState").innerHTML = '<span class="pill ok">' + L("המצלמה פועלת", "The camera is on") + '</span>';
      if (PHONE) phoneCamera(true);
      await detectLoop(video);
    } catch (e) {
      cameraFailed(e);
    }
  }

  function cameraFailed(e) {
    stopCamera();
    var why = cameraReason(e, window.isSecureContext !== false);
    $("camOff").classList.remove("hidden");
    $("camOff").textContent = why;
    $("scanState").innerHTML = '<span class="pill bad">' + L("המצלמה כבויה", "The camera is off") + '</span>';
    // the phone's screen keeps no box for a camera that is off: the reason stands under the button
    if (PHONE) $("phoneSay").innerHTML = '<div class="callout warn">' + esc(why) + "</div>";
  }

  function stopCamera() {
    if (state.scanner) { try { state.scanner.stop(); } catch (e) {} state.scanner = null; }
    if (state.stream) { state.stream.getTracks().forEach(function (t) { t.stop(); }); state.stream = null; }
    var v = $("cam"); if (v) { v.srcObject = null; v.style.transform = ""; }
    state.stopNative = true;
    if ($("camFrame")) $("camFrame").classList.add("hidden");
    if ($("camBox")) $("camBox").dataset.on = "0";
    if ($("camZoomRow")) $("camZoomRow").classList.add("hidden");
    if ($("camOff")) $("camOff").classList.remove("hidden");
    if ($("btnScan")) $("btnScan").disabled = false;
    if ($("btnScanStop")) $("btnScanStop").disabled = true;
    if (PHONE) phoneCamera(false);
  }

  // Continuous focus and exposure where the camera offers them, and its optical/digital zoom as a
  // control: a webcam focused on the person in front of it is not focused on a screen a metre away.
  function tuneCamera() {
    var track = state.stream && state.stream.getVideoTracks()[0];
    if (!track) return;
    var caps = (track.getCapabilities && track.getCapabilities()) || {};
    var adv = {};
    if (caps.focusMode && caps.focusMode.indexOf("continuous") >= 0) adv.focusMode = "continuous";
    if (caps.exposureMode && caps.exposureMode.indexOf("continuous") >= 0) adv.exposureMode = "continuous";
    if (Object.keys(adv).length) track.applyConstraints({ advanced: [adv] }).catch(function () {});
    var set = track.getSettings ? track.getSettings() : {};
    state.cam = { track: track, caps: caps, w: set.width || 0, h: set.height || 0 };
    var z = $("camZoom");
    if (z) {
      // ONE slider, two meanings: the camera's own zoom when it has one, and always the DIGITAL zoom
      // of the scan (the middle of the frame, enlarged before decoding) — which needs no hardware.
      z.min = 1; z.max = 6; z.step = 0.5; z.value = state.zoom || 1;
      z.oninput = function () {
        state.zoom = Number(z.value) || 1;
        $("cam").style.transform = "scale(" + state.zoom + ")";
        if (caps.zoom) {
          var hz = Math.min(caps.zoom.max, Math.max(caps.zoom.min, caps.zoom.min * state.zoom));
          track.applyConstraints({ advanced: [{ zoom: hz }] }).catch(function () {});
        }
      };
      z.oninput();
    }
    scanNote();
  }

  function scanNote(extra) {
    var c = state.cam || {};
    $("scanState").innerHTML = '<span class="pill ok">' + L("המצלמה פועלת", "The camera is on") + '</span> <span class="pg-hint">' +
      esc((c.w && c.h ? c.w + "×" + c.h : "") + (extra ? " · " + extra : "")) + "</span>";
  }

  // THE SCAN. One frame is tried several ways before the next is taken, because the code is small
  // in the frame far more often than it is blurred: the whole frame first (a code held close), then
  // the frame cut into overlapping tiles and each tile ENLARGED before decoding (a code that is a
  // small square somewhere on another screen), then the zoomed middle. Enlarging helps a decoder the
  // same way moving closer does — its finder-pattern search has a minimum module size.
  function scanRegions(w, h, zoom) {
    var out = [{ x: 0, y: 0, w: w, h: h, up: 1 }];
    if (zoom > 1) {
      var zw = w / zoom, zh = h / zoom;
      out.push({ x: (w - zw) / 2, y: (h - zh) / 2, w: zw, h: zh, up: Math.min(4, zoom) });
    }
    [2, 3].forEach(function (n) {
      var tw = w / n * 1.5, th = h / n * 1.5;                  // 50% overlap: a code on a seam is whole in a neighbour
      for (var r = 0; r < n; r++) for (var c = 0; c < n; c++) {
        var x = Math.min(w - tw, Math.max(0, c * (w / n) - (tw - w / n) / 2));
        var y = Math.min(h - th, Math.max(0, r * (h / n) - (th - h / n) / 2));
        out.push({ x: x, y: y, w: tw, h: th, up: n });
      }
    });
    return out;
  }

  async function detectLoop(video) {
    var native = ("BarcodeDetector" in window) ? new window.BarcodeDetector({ formats: ["qr_code"] }) : null;
    if (!native && typeof QrScanner === "undefined") { cameraFailed({ name: L("אין מפענח", "no decoder") }); return; }
    if (!native) { try { QrScanner.WORKER_PATH = "static/vendor/qr-scanner/qr-scanner-worker.min.js"; } catch (e) {} }
    state.stopNative = false;
    state.scanner = { kind: native ? "native" : "vendored", stop: function () { state.stopNative = true; } };
    var canvas = document.createElement("canvas");
    var ctx = canvas.getContext("2d", { willReadFrequently: true });
    var pass = 0;

    async function decode(source) {
      if (native) {
        var found = await native.detect(source);
        return found && found.length ? found[0].rawValue : "";
      }
      try {
        var res = await QrScanner.scanImage(source, { returnDetailedScanResult: true });
        return (res && (res.data || res)) || "";
      } catch (e) { return ""; }                              // "no code in this picture" is not an error
    }

    while (!state.stopNative && state.stream) {
      var w = video.videoWidth, h = video.videoHeight;
      if (w && h) {
        var regions = scanRegions(w, h, state.zoom || 1);
        // the whole frame every pass, plus a few tiles in rotation — a full sweep takes a second or
        // two, and no single pass stalls the page
        var todo = [regions[0]].concat([0, 1, 2, 3].map(function (i) {
          return regions[1 + ((pass * 4 + i) % (regions.length - 1))];
        }));
        pass++;
        for (var i = 0; i < todo.length && !state.stopNative; i++) {
          var g = todo[i];
          try {
            var text = "";
            if (g.up === 1 && native) {
              text = await decode(video);
            } else {
              // capped: an enlarged tile of a 4K frame must not become a 100-megapixel canvas
              var scale = Math.min(g.up, 2400 / Math.max(g.w, g.h));
              canvas.width = Math.round(g.w * scale); canvas.height = Math.round(g.h * scale);
              ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
              ctx.drawImage(video, g.x, g.y, g.w, g.h, 0, 0, canvas.width, canvas.height);
              text = await decode(canvas);
            }
            if (text) return onScanned(text);
          } catch (e) { /* a frame that fails to decode is not an error */ }
        }
        scanNote(L("מחפש קוד… קרבו את המסך או הגדילו את הקוד אם הוא קטן בתמונה", "Looking for a code… bring the screen closer, or zoom in if the code is small in the picture"));
      }
      await new Promise(function (r) { setTimeout(r, 120); });
    }
  }

  function onScanned(text) {
    stopCamera();
    $("scanState").innerHTML = '<span class="pill ok">' + L("נסרק", "Scanned") + '</span>';
    if (PHONE) { phoneJoin(text); return; }   // the phone joins on the scan itself (phoneMode)
    acceptText(text, "scan");
  }

  // ── paste and scan land in the same place: parse, show what was read, then claim ──────────────
  async function acceptText(text, side) {
    var box = $(side === "scan" ? "scanOut" : "pasteOut");
    if (kindOf(text) === "reply") return acceptReply(text, side);
    if (kindOf(text) === "invite") return acceptInvite(text, side);
    var offer;
    try {
      offer = parseOffer(text);
    } catch (e) {
      box.innerHTML = '<div class="callout bad"><b>' + L("הקוד לא נקרא:", "The code was not read:") + "</b> " + hebrewWithTokens(e.message) + "</div>";
      return;
    }
    if (offerExpired(offer)) {
      box.innerHTML = '<div class="callout warn"><b>' + L("תוקף הקוד פג.", "The code expired.") + "</b> " + L("בקשו מהלשכה השנייה קוד חדש.", "Ask the other DGO for a new code.") + "</div>";
      return;
    }
    state.offer = offer;
    var d = describeOffer(offer);
    box.innerHTML =
      '<div class="callout"><b>' + L("נקראה הצעת הצטרפות.", "A join offer was read.") + "</b> " + L("זה מה שהיא אומרת — ודאו שזו הלשכה שהתכוונתם אליה.", "This is what it says — make sure it is the DGO you meant.") + "</div>" +
      '<div class="cx-kv">' +
      '<div><div class="k">' + L("הלשכה", "DGO") + '</div><div class="v">' + esc(offer.label || d.office_id) +
        ' <span class="mono">' + esc(d.office_id) + "</span></div></div>" +
      '<div><div class="k">' + L("טביעת זהות", "Fingerprint") + '</div><div class="v mono">' + esc(d.fingerprint) + "</div></div>" +
      '<div><div class="k">' + L("כתובת למנהרה", "Tunnel address") + '</div>' + (d.endpoints.length
        ? '<div class="v mono">' + esc(d.endpoints.join(" · ")) + "</div>"
        : '<div class="v">' + L("אין — היא רק מחייגת", "None — it only dials out") + "</div>") + "</div>" +
      '<div><div class="k">' + L("פג בעוד", "Expires in") + '</div><div class="v"><span class="num">' +
        esc(formatCountdown(d.expires_at - Date.now() / 1000)) + "</span></div></div>" +
      "</div>" +
      // TWO OFFICES THAT ONLY DIAL cannot be paired, and both facts are on this screen already: the
      // offer names no address, and this office's own answer says it has none either. Said HERE,
      // with why this office cannot be dialed and what would change it — not after another code
      // was made, exchanged and refused.
      (!d.endpoints.length && DIAL_ONLY
        ? '<div class="callout warn" id="noListener"><b>' + L("אי אפשר לצמד את שתי הלשכות האלה ישירות.", "These two DGOs cannot be paired directly.") + "</b> " +
          L("שתיהן רק מחייגות, ואין מי שיקבל את החיוג.", "Both only dial out, and there is no one to take the call.") + " <b>" + L("הלשכה הזאת:", "This DGO:") + "</b> " + ticks(DIAL_ONLY.reason) + " " +
          ticks(DIAL_ONLY.fix) + "</div>"
        : '<div class="cx-actions"><button class="btn" id="btnClaim" type="button">' + L("יצירת קוד תשובה וקוד אישור", "Create the answer code and the confirmation code") + "</button></div>");
    var go = $("btnClaim");
    if (go) go.addEventListener("click", function () { claim(text, side); });
    renderNav(); renderSteps();
  }

  async function claim(text, side) {
    var btn = $("btnClaim"); if (btn) btn.disabled = true;
    var box = $(side === "scan" ? "scanOut" : "pasteOut");
    try {
      var res = await post("api/pair/claim",
                           { text: stripSpace(text), direction: $("direction").value, replace: !!state.replace });
      state.rid = res.rendezvous_id;
      state.code = res.code;
      state.role = "host";
      renderConfirm(res.code, res.peer || {}, side, res.reply_text || "");
    } catch (e) {
      if (btn) btn.disabled = false;
      // A record under the other office's name already exists here. Replacing it is a decision, so it
      // is a second, explicit press — never the default of the first one, and never one screen's
      // privilege (the one place this lives is `offerReplace`).
      if (offerReplace(box, e, function () { claim(text, side); })) return;
      notBuilt(e, "POST /api/pair/claim");
    }
  }

  // ── ONE CODE (v04b-101): an invite the other office made. What it says is shown first — whose door it
  //    opens — and one press joins: this office's server signs its offer with the invite and asks that door.
  //    The answer is the joiner's own state; a join that waits (the host asks a person) or fails is followed
  //    here until it ends, and said in the server's own words.
  var JOIN_SAID = { asking: L("שולח את הבקשה ללשכה המזמינה…", "Sending the request to the inviting DGO…"), waiting: L("ממתין לאישור במסך של הלשכה המזמינה", "Waiting for approval on the inviting DGO's screen"),
                    failed: L("ההצטרפות נכשלה", "The join failed"), refused: L("הלשכה המזמינה דחתה את הבקשה", "The inviting DGO refused the request"), invalid: L("הקוד לא נקרא", "The code was not read"),
                    off: L("אין הצטרפות פעילה", "No active join") };
  function acceptInvite(text, side) {
    var box = $(side === "scan" ? "scanOut" : "pasteOut");
    var inv;
    try {
      inv = parseInvite(text);
    } catch (e) {
      box.innerHTML = '<div class="callout bad"><b>' + L("הקוד לא נקרא:", "The code was not read:") + "</b> " + hebrewWithTokens(e.message) + "</div>";
      return;
    }
    // the invite's direction is the INVITING office's sentence (join_api.invite_create; its «הזמנה» dialog: use = «הלשכה
    // הזאת רואה את שלה», this = the host): read here, on the joining side, it is said mirrored (DGO-3799)
    var dirSaid = { serve: L("הלשכה הזאת תראה את שלה", "This DGO will see its apps"), use: L("היא תראה את הלשכה הזאת", "It will see this DGO"),
                    both: L("שתיהן יראו זו את זו", "Both will see each other") }[inv.direction] || "";
    box.innerHTML =
      '<div class="callout"><b>' + L("נקראה הזמנה.", "An invite was read.") + "</b> " +
      L("קוד אחד, בלי קוד תשובה ובלי השוואת ספרות: הלשכה שהזמינה כבר הסכימה, והזהות שלה חתומה בהזמנה.",
        "One code, with no answer code and no comparing digits: the inviting DGO already agreed, and its identity is signed into the invite.") + "</div>" +
      '<div class="cx-kv">' +
      '<div><div class="k">' + L("מזמינה", "Inviting DGO") + '</div><div class="v">' + esc(inv.label) + "</div></div>" +
      '<div><div class="k">' + L("דלת הקישור שלה", "Its link door") + '</div><div class="v"><span class="tok">' + esc(inv.host) + "</span></div></div>" +
      '<div><div class="k">' + L("למי ההזמנה", "Who the invite is for") + '</div><div class="v">' + (inv.office
        ? L('<span class="mono">' + esc(inv.office) + "</span> בלבד", 'Only <span class="mono">' + esc(inv.office) + "</span>")
        : L("לכל לשכה, פעם אחת", "Any DGO, once")) + "</div></div>" +
      (dirSaid ? '<div><div class="k">' + L("מה יקושר", "What will be linked") + '</div><div class="v">' + esc(dirSaid) + "</div></div>" : "") +
      "</div>" +
      '<div class="cx-actions"><button class="btn" id="btnJoin" type="button" ' +
      'title="' + L("הלשכה הזאת מצטרפת ללשכה המזמינה דרך דלת הקישור שלה — בלי .env ובלי הפעלה מחדש", "This DGO joins the inviting DGO through its link door — no .env and no restart") + '">' +
      L("הצטרפות", "Join") + "</button></div>" +
      '<div id="joinState" aria-live="polite"></div>';
    $("btnJoin").addEventListener("click", function () { join(text, side); });
    renderNav(); renderSteps();
  }

  function joinSaid(st) {
    var s = st.state || "off";
    var html = '<div class="callout ' + (s === "failed" || s === "refused" || s === "invalid" ? "bad" : "") + '">' +
               "<b>" + esc(JOIN_SAID[s] || s) + "</b>" + (st.error ? " — " + sentence(st.error) : "") +
               (st.note ? " " + ticks(st.note) : "") + "</div>";
    if (s === "waiting" && st.fingerprint) {
      html += '<div class="cx-kv"><div><div class="k">' + L("טביעת הזהות של הלשכה הזאת", "This DGO's fingerprint") + '</div><div class="v mono">' +
              esc(st.fingerprint) + "</div></div></div>";
    }
    if (s === "failed" || s === "refused") {
      html += '<div class="cx-actions"><button class="btn ghost" id="btnJoinAgain" type="button">' + L("לנסות שוב", "Try again") + "</button></div>";
    }
    return html;
  }

  async function join(text, side) {
    var btn = $("btnJoin"); if (btn) btn.disabled = true;
    var out = $("joinState");
    out.innerHTML = '<div class="callout">' + esc(JOIN_SAID.asking) + "</div>";
    var st;
    try {
      st = await post("api/join/accept", { text: stripSpace(text), direction: $("direction").value });
    } catch (e) {
      if (btn) btn.disabled = false;
      out.innerHTML = "";
      notBuilt(e, "POST /api/join/accept");
      return;
    }
    // a join that is not over yet is followed: the loop on the server carries it, this only reads
    for (var i = 0; i < 60 && (st.state === "asking" || st.state === "waiting"); i++) {
      out.innerHTML = joinSaid(st);
      await new Promise(function (r) { setTimeout(r, 3000); });
      try { st = (await api("api/join")).joiner || st; } catch (e) { /* the next read answers */ }
    }
    if (st.state === "joined") {
      out.innerHTML = "";
      state.role = "joiner";
      done(st.link || { office: st.peer, label: st.peer, direction: (parseInvite(text).direction || "") }, true);
      return;
    }
    out.innerHTML = joinSaid(st);
    var again = $("btnJoinAgain");
    if (again) again.addEventListener("click", async function () {
      again.disabled = true;
      try { await post("api/join/again", {}); } catch (e) { /* said by the next read */ }
      join(text, side);
    });
    if (btn) btn.disabled = false;
  }

  // The JOINER's second step: the host's reply, read back. The server opens it (it holds the offer's
  // ephemeral key), verifies the signature, and answers the six digits this office must show.
  async function acceptReply(text, side) {
    var box = $(side === "scan" ? "scanOut" : "pasteOut");
    box.innerHTML = '<div class="callout">' + L("קורא את קוד התשובה…", "Reading the answer code…") + "</div>";
    try {
      var res = await post("api/pair/reply", { text: stripSpace(text) });
      stopPolling();
      state.rid = res.rendezvous_id;
      state.code = res.code;
      state.role = "joiner";
      $("showConfirm").innerHTML = "";
      renderConfirm(res.code, res.peer || {}, side);
    } catch (e) {
      box.innerHTML = "";
      notBuilt(e, "POST /api/pair/reply");
    }
  }

  // WHICH OFFICE THIS SCREEN IS. The other operator compares the name and the fingerprint with what
  // their own screen says it read, so both are on the page before any code is. Best effort: a server
  // that predates this answer leaves the line empty.
  // WHETHER THIS OFFICE CAN BE DIALED decides which offices it can be paired with at all, so it is
  // said before any code is shown: an office that only dials needs the OTHER one to be reachable.
  var DIAL_ONLY = null;
  function renderReach() {
    var el = $("reachLine"); if (!el) return;
    el.innerHTML = DIAL_ONLY
      ? '<div class="callout" id="dialOnly"><b>' + L("הלשכה הזאת רק מחייגת", "This DGO only dials out") + "</b> " +
        L("— אפשר לצמד אותה רק ללשכה שאפשר לחייג אליה. ", "— it can be paired only with a DGO it can dial. ") +
        ticks(DIAL_ONLY.reason) + " " + ticks(DIAL_ONLY.fix) + "</div>"
      : "";
  }

  async function loadSelf() {
    try {
      var p = await api("api/pair"), h = p.home || {};
      DIAL_ONLY = p.dial_only || null;
      // a phone that joined connects one more office the way it connected the first: the code, not the pairing's screen
      if (!HUB && p.phone) { enterPhone(); $("btnBack").classList.remove("hidden"); return; }
      renderReach();
      if (!h.id) return;
      $("selfLine").innerHTML = (h.named
        ? L("הלשכה הזאת:", "This DGO:") + " <b>" + esc(h.label) + "</b>"
        : L("ללשכה הזאת עוד אין שם — בלשכה השנייה היא תופיע כ־", "This DGO has no name yet — in the other DGO it will appear as ") + '<span class="tok">' + esc(h.id) +
          '</span>. <a class="link" href="./">' + L("מתן שם", "Name it") + "</a>") +
        " · " + L("טביעת זהות", "fingerprint") + ' <span class="tok">' + esc(h.fingerprint || "") + "</span>";
    } catch (e) {
      // 409 = the office REFUSES in words (it has no identity yet, and the sentence names the
      // command): said here, before a code is asked for and refused. Anything else is an older
      // server, and the line stays empty.
      // …and a PHONE that waits for an invite says so the same way, naming «connect» as the one verb that stands:
      // it gets its own screen, not the pairing's (DGO-3799)
      if (!HUB && e.status === 409 && e.body && (e.body.stands || []).indexOf("connect") >= 0) { enterPhone(); return; }
      var el = $("reachLine");
      if (el && e.status === 409 && e.message) {
        el.innerHTML = '<div class="callout warn" id="selfRefused">' + sentence(e.message) + "</div>";
        // ...and the one verb that could only be refused the same way is not offered
        var mint = $("btnOffer");
        if (mint) { mint.disabled = true; mint.title = L("ללשכה הזאת עוד אין זהות — ראו למעלה", "This DGO has no identity yet — see above"); }
      }
    }
  }

  // WHAT THIS OFFICE GIVES IN THE LINK BEING MADE — the second half of the owner's decision ("give,
  // take or both; and if give, which apps"). The apps are one declaration for the whole office, so
  // this line states it and sends the person to the office's own card to change it.
  var GIVING = null;
  function renderGiveLine() {
    var el = $("giveLine"); if (!el) return;
    var dir = $("direction").value, g = GIVING;
    if (!g || dir === "use") { el.innerHTML = dir === "use" && g ? L("בקישור הזה הלשכה הזאת רק לוקחת — היא לא נותנת יישומים.", "In this link this DGO only takes — it gives no apps.") : ""; return; }
    var change = ' <a class="link" href="./">' + L("שינוי", "Change") + "</a>";
    // …and its doors for machines (DGO-945), so "nothing" is never said over a door that is open
    var doors = (g.doors || []).length;
    var doorsLine = doors ? (doors === 1 ? L(" היא נותנת גם דלת אחת למכונות (בלי מסך).", " It also gives one door for machines (with no screen).")
      : L(" היא נותנת גם " + esc(doors) + " דלתות למכונות (בלי מסך).", " It also gives " + esc(doors) + " doors for machines (with no screen).")) : "";
    el.innerHTML = g.mode === "all" ? L("הלשכה הזאת נותנת את כל היישומים שלה (" + esc(g.count) + ").", "This DGO gives all of its apps (" + esc(g.count) + ").") + doorsLine + change
      : g.mode === "some" ? L("הלשכה הזאת נותנת " + esc(g.count) + " מתוך " + esc(g.total) + " יישומים.", "This DGO gives " + esc(g.count) + " of " + esc(g.total) + " apps.") + doorsLine + change
      : doors ? L("הלשכה הזאת לא נותנת יישומים — הלשכה השנייה לא תראה יישומים שלה.", "This DGO gives no apps — the other DGO will not see any of its apps.") + doorsLine + change
      : (g.chosen ? L("הלשכה הזאת הוגדרה לא לתת דבר — הלשכה השנייה לא תראה יישומים שלה.", "This DGO is set to give nothing — the other DGO will not see any of its apps.") + change
                  : L("עם אישור הצימוד הלשכה הזאת תיתן את כל היישומים שלה (" + esc(g.total) + "). אפשר לצמצם אחר כך במסך הלשכות.",
                      "Once the pairing is confirmed this DGO gives all of its apps (" + esc(g.total) + "). It can be narrowed later on the DGOs screen."));
  }
  async function loadGiving() {
    try { GIVING = await api("api/pair/giving"); } catch (e) { GIVING = null; }
    renderGiveLine();
  }
  $("direction").addEventListener("change", renderGiveLine);

  // ── THE PHONE (DGO-3799): one sentence, one button — the computer shows a code, the phone scans it and is
  //    connected. The scan is the person's consent and the invite the host's, so the join starts on the scan
  //    itself. The second way is the DGO's own sign-in at its address; the third, a code pasted.
  var ASKED_KEY = "dgo-extend.phone-asked", HOST_KEY = "dgo-extend.phone-host";
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  function nonce() {
    var b = new Uint8Array(12);
    (window.crypto || window.msCrypto).getRandomValues(b);
    return Array.prototype.map.call(b, function (x) { return (x < 16 ? "0" : "") + x.toString(16); }).join("");
  }
  // a line of the page in both languages, so the language switch keeps it (data-lang-he/en are what it reads)
  function said(el, he, en) {
    if (!el) return;
    el.setAttribute("data-lang-he", he); el.setAttribute("data-lang-en", en);
    el.textContent = L(he, en);
  }
  function retitle(he, en, subHe, subEn) {
    said(document.querySelector(".pg-head h1"), he, en);
    said(document.querySelector(".pg-head .pg-sub"), subHe, subEn);
    document.title = L(he, en);
    var nav = mountNav(); if (nav) nav.setBrand({ name: L(he, en) });
  }
  // what neither screen has: the three doors, their steps and panels, the pairing's lines, «חזרה ללשכות»
  function bare() {
    ["ways", "steps", "panelShow", "panelScan", "panelPaste", "panelDone", "selfLine", "reachLine", "btnBack"].forEach(function (id) {
      var el = $(id); if (el) el.classList.add("hidden");
    });
    document.querySelector(".pg").classList.add("jn");
    alerts("");
  }

  function enterPhone() {
    if (PHONE || HUB) return;
    stopCamera();
    PHONE = true;
    bare();
    retitle("חיבור הטלפון לעדר", "Connect the phone to the herd",
            "קוד על מסך המחשב, סריקה כאן — והטלפון מחובר.", "A code on the computer's screen, a scan here — and the phone is connected.");
    var nav = mountNav();
    if (nav) nav.setItems("way", [
      { id: "scan", label: L("סריקת הקוד", "Scan the code"), icon: "camera", onClick: phoneScan },
      { id: "addr", label: L("כתובת וסיסמה", "Address and password"), icon: "key",
        onClick: function () { $("phoneHost").focus(); $("phoneAddr").scrollIntoView({ block: "center" }); } }
    ], 0);
    try { $("phoneHost").value = localStorage.getItem(HOST_KEY) || ""; } catch (e) { /* a private window keeps nothing */ }
    $("phoneMode").classList.remove("hidden");
    handBack();
  }
  // the camera box is the scan panel's own (its decoder, its frame): on the phone it moves under the button
  function phoneScan() {
    if (state.starting && !state.stream) return;   // still opening (Android's dialog, the first frames): one request
    if (state.stream) { stopCamera(); return; }
    var box = $("camBox"), host = $("phoneCam");
    if (box && host && box.parentNode !== host) host.appendChild(box);
    $("phoneSay").innerHTML = "";
    state.starting = true;
    startCamera().then(function () { state.starting = false; }, function () { state.starting = false; });
  }
  function phoneCamera(on) {
    var b = $("btnPhoneScan"); if (!b) return;
    if (!on) state.starting = false;
    said(b, on ? "עצירת המצלמה" : "סריקת הקוד", on ? "Stop the camera" : "Scan the code");
    b.classList.toggle("ghost", !!on);
  }

  function phoneShow(html) {
    $("phoneMode").classList.add("hidden");
    var done = $("phoneDone");
    done.innerHTML = html;
    done.classList.remove("hidden");
  }
  function phoneBack() {
    $("phoneDone").classList.add("hidden");
    $("phoneDone").innerHTML = "";
    $("phoneMode").classList.remove("hidden");
  }
  // the office's drawn check (the page stamps BinaNav; a glyph would be an emoji, G129)
  function check() { return (typeof BinaNav !== "undefined" && BinaNav.svg) ? BinaNav.svg("check") : ""; }

  // A code read (scanned, pasted or handed back) joins the phone: its own server signs the offer with the invite
  // and asks the hub's door; the answer is followed here until it ends, in the hub's own words.
  async function phoneJoin(text, how, agreed) {
    var say = $(how === "paste" ? "phonePasteSay" : "phoneSay");
    var inv;
    try {
      inv = parseInvite(text);
    } catch (e) {
      say.innerHTML = '<div class="callout warn">' + esc(L("זה לא קוד חיבור של לשכה. במחשב, בלשכה: הרחבת הלשכה ← חיבור טלפון — וסורקים את הקוד שם.",
        "This is not a DGO's connect code. On the computer, in the DGO: DGO Extend → Connect a phone — and scan the code there.")) + "</div>";
      return;
    }
    // The scan joins at once only where the phone gives nothing: «serve» is the inviting DGO's sentence for «the phone
    // sees my apps», what «חיבור טלפון» mints. Any other invite would have the phone serve the inviter, so it is shown
    // first — who, and what it would see — and joins on a press (the second reader, DGO-3799).
    if (inv.direction !== "serve" && !agreed) {
      // what the phone itself has to give, by name and with nothing ticked: it is given only by its owner, here
      // (DGO-4050). A core that gives nothing answers 404, and the question is then the connection alone.
      var own = [];
      try { own = (await api("api/pair/giving")).apps || []; } catch (e) { own = []; }
      phoneShow("<h2>" + esc(L("להתחבר אל ", "Connect to ") + inv.label + "?") + "</h2>" +
                '<div class="pg-note">' + (inv.direction === "both" ? esc(L("הטלפון יקבל את היישומים שהלשכה הזאת נותנת לו.", "The phone gets the apps that DGO gives it.")) + "<br>" : "") +
                (own.length ? esc(L("מה הטלפון ייתן לה? אפשר גם כלום, ואפשר לשנות בכל רגע.", "What does the phone give it? Nothing is fine too, and it can be changed at any time."))
                  : esc(L("הטלפון לא נותן לה דבר עד שתאשרו.", "The phone gives it nothing until you allow it."))) + "</div>" +
                (own.length ? '<div class="jn-apps" id="phoneGives">' + own.map(function (a) {
                  return '<label><input type="checkbox" value="' + esc(a.alias) + '"> ' + esc(L(a.name, a.name_en || a.name)) + "</label>"; }).join("") + "</div>" : "") +
                '<div class="pg-note"><span class="tok">' + esc(inv.host) + "</span></div>" +
                '<div class="cx-actions"><button class="btn jn-go" id="btnPhoneYes" type="button">' + esc(L("חיבור", "Connect")) + "</button>" +
                '<button class="btn ghost" id="btnPhoneNo" type="button">' + esc(L("ביטול", "Cancel")) + "</button></div>");
      $("btnPhoneYes").addEventListener("click", function () {
        phoneJoin(text, how, { give: [].slice.call(document.querySelectorAll("#phoneGives input:checked")).map(function (c) { return c.value; }) });
      });
      $("btnPhoneNo").addEventListener("click", phoneBack);
      return;
    }
    phoneShow('<div class="jn-spin" aria-hidden="true"></div><h2>' + esc(L("מתחבר אל ", "Connecting to ") + inv.label) + "…</h2>" +
              '<div class="pg-note">' + esc(L("הזהות של הטלפון והקישור נכתבים", "The phone's identity and the link are being written")) + "</div>");
    var st;
    try {
      // the phone's own side of the link: it uses that DGO's apps, and gives what was ticked — which is written after
      // the join, and until then is nothing
      st = await post("api/join/accept", { text: stripSpace(text), direction: "use" });
    } catch (e) {
      return phoneFailed(e.message);
    }
    for (var i = 0; i < 90 && (st.state === "asking" || st.state === "waiting"); i++) {
      if (st.state === "waiting") {
        phoneShow('<div class="jn-spin" aria-hidden="true"></div><h2>' + esc(JOIN_SAID.waiting) + "</h2>" +
                  (st.note ? '<div class="pg-note">' + ticks(st.note) + "</div>" : ""));
      }
      await sleep(2000);
      try { st = (await api("api/join")).joiner || st; } catch (e) { /* the next read answers */ }
    }
    if (st.state === "joined") return phoneJoined(inv, await phoneGive(st, agreed));
    phoneFailed((JOIN_SAID[st.state] || st.state) + (st.error ? " — " + st.error : "") + (st.note ? " " + st.note : ""));
  }
  // what the phone's owner ticked, written once the office is known by its id. "" when it was done, or the sentence.
  async function phoneGive(st, agreed) {
    var give = (agreed && agreed.give) || [];
    if (!give.length) return "";
    try {
      var to = (st.link && st.link.office) || st.peer || (((await api("api/pair")).items || [])[0] || {}).office;
      await post("api/pair/terms", { office: to, give: "some", apps: give });
      return "";
    } catch (e) { return L("החיבור נוצר, אבל מה שסומן לא ניתן: ", "The connection was made, but what was ticked was not given: ") + e.message; }
  }
  function phoneJoined(inv, unsaid) {
    phoneShow('<div class="jn-big" aria-hidden="true">' + check() + "</div><h2>" + esc(L("הטלפון מחובר לעדר", "The phone is connected to the herd")) + "</h2>" +
              '<div class="pg-note">' + esc(L("של ", "of ") + inv.label) +
              (inv.office ? " · " + esc(L("בשם ", "named ")) + '<span class="tok">' + esc(inv.office) + "</span>" : "") + "</div>" +
              (unsaid ? '<div class="callout warn">' + sentence(unsaid) + "</div>" : "") +
              '<div class="cx-actions"><button class="btn jn-go" id="btnPhoneApps" type="button">' + esc(L("ליישומים", "To the apps")) + "</button></div>");
    // the apps come over the new connection some seconds after it is made, and a home drawn before them stays empty for
    // minutes: it is opened once they are here, or after 20 s without them
    $("btnPhoneApps").addEventListener("click", async function () {
      this.disabled = true; this.textContent = L("היישומים בדרך…", "The apps are on their way…");
      for (var end = Date.now() + 20000; Date.now() < end; await sleep(700)) {
        try { if ((await (await fetch("/api/modules", { cache: "no-store" })).json()).modules.some(function (m) { return m.remote; })) break; } catch (e) { /* asked again */ }
      }
      try { window.top.location.href = "/"; } catch (e) { location.href = "./"; }
    });
  }
  function phoneFailed(why) {
    phoneShow('<div class="callout bad">' + sentence(why) + "</div>" +
              '<div class="cx-actions"><button class="btn jn-go" id="btnPhoneAgain" type="button">' + esc(L("לנסות שוב", "Try again")) + "</button></div>");
    $("btnPhoneAgain").addEventListener("click", async function () {
      this.disabled = true;
      // the code given is stopped, so the phone waits for an invite again and a new scan is a new join
      try { await api("api/join/accept", { method: "DELETE" }); } catch (e) { /* said by the next join */ }
      phoneBack();
    });
  }

  // THE SECOND WAY: the DGO's address, and its own sign-in — the user name and password go to the DGO's page,
  // never to this one. The phone leaves a one-time mark; the hub's «חיבור» hands the invite back with it.
  function phoneSignin() {
    var n = nonce(), url = hubPhoneUrl($("phoneHost").value, n);
    if (!url) {
      $("phoneAddrSay").innerHTML = '<div class="callout warn">' + esc(L("כתובת של לשכה היא שם כמו bina-solutions.digital-office.co.il",
        "A DGO's address is a name like bina-solutions.digital-office.co.il")) + "</div>";
      return;
    }
    try {
      localStorage.setItem(HOST_KEY, hostBase($("phoneHost").value));
      localStorage.setItem(ASKED_KEY, JSON.stringify({ n: n, base: hostBase($("phoneHost").value), at: Date.now() }));
    } catch (e) { /* without storage the code comes back to the paste box, and a press joins */ }
    $("btnPhoneSignin").disabled = true;
    try { window.top.location.href = url; } catch (e) { location.href = url; }
  }
  // …and back: ?join=<invite>&n=<mark>. The invite leaves the address at once (it holds a key); it joins only as
  // the answer to this phone's own request (handedBack), and otherwise waits in the paste box for a press.
  function handBack() {
    var q = new URLSearchParams(location.search), text = q.get("join"), n = q.get("n") || "";
    if (!text) return;
    try { history.replaceState(null, "", location.pathname); } catch (e) { /* not fatal */ }
    try {
      if (window.top !== window && /[?&]join=/.test(window.top.location.hash)) window.top.history.replaceState(null, "", "#/m/dgo-extend/connect");
    } catch (e) { /* a frame of another origin keeps its own address */ }
    var asked = null;
    try { asked = JSON.parse(localStorage.getItem(ASKED_KEY) || "null"); localStorage.removeItem(ASKED_KEY); } catch (e) { asked = null; }
    if (handedBack(text, n, asked, Date.now())) { phoneJoin(text, "addr"); return; }
    $("phonePaste").open = true;
    $("phonePasteText").value = stripSpace(text);
    $("phonePasteSay").innerHTML = '<div class="callout warn">' + esc(L("הקוד הגיע בקישור שהטלפון לא ביקש — לוחצים «חיבור» רק אם ידוע מאיפה הוא.",
      "The code came in a link this phone did not ask for — press «Connect» only if you know where it came from.")) + "</div>";
  }

  // ── THE HUB'S «חיבור טלפון» (connect?phone=1): a QR for one phone — an invite by a name of its own, ten minutes,
  //    one use — and the moment a phone took it. The code is a live invite, so it lives no longer than it must: one
  //    when the page opens, a new one only on a press once it expired, and an unused one is revoked when the next is
  //    made and when the page closes — a code photographed off a screen is then good for nothing (the second reader).
  // until: the code's end by this page's own clock — a sign-in that ran out answers every read with a page, not a
  // list, and the screen must still end the wait; misses: reads in a row that found no answer (the second reader)
  // turn: which making of a code is the newest — an answer to an older one is revoked, never drawn (a slow first code
  // that gave everything was drawn under «3 apps», DGO-4050's second reader); minting: one is on its way
  var HQ = { id: null, poll: null, busy: false, live: false, until: 0, misses: 0, kept: false, turn: 0, minting: false };
  var HUB_TTL_S = 600;
  function phoneName() { return "phone-" + nonce().slice(0, 6); }
  // what the phone gets, chosen on this page (DGO-4050): `rows` — what this DGO gives, one box for one app (its tiles
  // go together), `picked` — null for what every linked office gets, else the ticked ones. An administration app
  // (`held`) reaches a phone only when it is ticked, so it never starts ticked. The choice is in the invite, so a
  // changed choice is a new code.
  var HG = { rows: null, picked: null, timer: null };
  function hubFree() { return (HG.rows || []).filter(function (b) { return !b.held; }); }
  function hubGetsLine() {
    var n = (HG.picked || hubFree()).length;
    $("hubGets").textContent = !HG.rows ? L("את היישומים שהלשכה הזאת נותנת", "The apps this DGO gives")
      : !n ? L("שום יישום", "No app") : n === 1 ? L("יישום אחד", "One app") : L(n + " יישומים", n + " apps");
    $("btnHubChoose").classList.toggle("hidden", !(HG.rows || []).length);
  }
  async function hubGiving() {
    try {
      // asked for a phone's name: which apps reach it only by name is that office's own answer
      var g = await api("api/pair/giving?office=" + phoneName()), by = {};
      HG.rows = [];
      // never asked yet: the first pairing gives everything, and that is what is on offer
      (g.apps || []).filter(function (a) { return a.given || !g.chosen; }).forEach(function (a) {
        var k = a.app || a.alias, name = L(a.name, a.name_en || a.name), b = by[k];
        if (b) { b.name += " · " + name; b.held = b.held || !!a.by_name; return; }
        HG.rows.push(by[k] = { alias: a.alias, name: name, held: !!a.by_name });
      });
    } catch (e) { HG.rows = null; }
    hubGetsLine();
  }
  function hubChoose() {
    if (!HG.rows) return;
    var box = $("hubApps"), open = box.classList.toggle("hidden");
    if (open) return;
    var one = function (b) {
      return '<label><input type="checkbox" value="' + esc(b.alias) + '"' + ((HG.picked ? HG.picked.indexOf(b.alias) >= 0 : !b.held) ? " checked" : "") + "> " +
        esc(b.name) + "</label>";
    }, held = HG.rows.filter(function (b) { return b.held; });
    box.innerHTML = hubFree().map(one).join("") + (held.length ? '<span class="jn-held">' +
      esc(L("יישומי ניהול — עוברים רק אם מסמנים אותם", "Administration apps — given only when ticked")) + "</span>" + held.map(one).join("") : "");
  }
  function hubPicked() {
    var ticked = [].slice.call(document.querySelectorAll("#hubApps input:checked")).map(function (c) { return c.value; });
    var free = hubFree().map(function (b) { return b.alias; });
    HG.picked = ticked.length === free.length && ticked.every(function (a) { return free.indexOf(a) >= 0; }) ? null : ticked;
    hubGetsLine();
    // one new code a moment after the last tick, not one a tick
    clearTimeout(HG.timer);
    $("hubQr").style.opacity = ".12";
    HG.timer = setTimeout(hubMint, 700);
  }
  async function mintPhone() {
    // both ways: the phone gets this DGO's apps, and this DGO asks the phone for what its owner gives it there — with
    // `serve` it never asked, and a phone that was given stayed invisible here (DGO-4050)
    var ask = { office: phoneName(), direction: "both", ttl_seconds: HUB_TTL_S, reusable: false, label: L("טלפון", "Phone") };
    if (HG.picked) ask.apps = HG.picked;
    var res = await post("api/invite", ask);
    if (!res || !res.text || !res.invite) {
      // a DGO that answers without an invite (a phone's core) mints none: said as the refusal it is
      var e = new Error(L("הלשכה הזאת לא יוצרת הזמנות", "This DGO does not make invites")); e.status = 409; throw e;
    }
    return res;
  }
  function hubRevoke(closing) {
    if (!HQ.id || !HQ.live) return;
    HQ.live = false;
    try {
      fetch("api/invite/" + encodeURIComponent(HQ.id), { method: "DELETE", keepalive: !!closing }).catch(function () {});
    } catch (e) { /* the code expires in ten minutes anyway */ }
  }
  function enterHub() {
    HUB = true;
    bare();
    retitle("חיבור טלפון", "Connect a phone",
            "סורקים את הקוד ביישום DGO שבטלפון, והטלפון מצטרף לעדר.", "Scan the code with the DGO app on the phone, and the phone joins the herd.");
    var nav = mountNav();
    if (nav) nav.setItems("way", [
      { id: "phone", label: L("חיבור טלפון", "Connect a phone"), icon: "phone", active: true, onClick: function () {} },
      { id: "pair", label: L("הצטרפות לשכה", "Pair a DGO"), icon: "link", onClick: function () { location.href = "connect"; } }
    ], 0);
    var q = new URLSearchParams(location.search);
    if (q.get("from") === "phone") { hubAsk(q.get("n") || ""); return; }
    $("hubPhone").classList.remove("hidden");
    var base = hostBase(location.host);
    if (base) $("hubAlt").innerHTML = esc(L("אין מצלמה? בטלפון: ", "No camera? On the phone: ")) + "<b>" + esc(L("כתובת הלשכה", "the DGO's address")) +
      '</b> — <span class="tok">' + esc(base) + "</span> — " + esc(L("ושם המשתמש והסיסמה שלכם.", "and your user name and password."));
    // leaving revokes the code on the screen; a page the browser kept and shows again (back) makes a new one, or it
    // would show a revoked code under «waiting» with nothing reading it (the second reader)
    window.addEventListener("pagehide", function () { HQ.kept = HQ.live || HQ.minting; HQ.turn++; hubStop(); hubRevoke(true); });
    window.addEventListener("pageshow", function (e) { if (e.persisted && HQ.kept) { HQ.kept = false; hubMint(); } });
    $("btnHubChoose").addEventListener("click", hubChoose);
    $("hubApps").addEventListener("change", hubPicked);
    hubGiving();
    hubMint();
  }
  function hubStop() { if (HQ.poll) clearInterval(HQ.poll); HQ.poll = null; }
  function hubState(html, ok) { var el = $("hubState"); el.innerHTML = html; el.dataset.ok = ok ? "1" : "0"; }
  function hubDrop(id) { fetch("api/invite/" + encodeURIComponent(id), { method: "DELETE" }).catch(function () { /* it expires in ten minutes anyway */ }); }
  async function hubMint() {
    var turn = ++HQ.turn;
    clearTimeout(HG.timer);
    hubStop();
    if (HQ.live) {
      // the code on the screen may have been taken in the two seconds since the last read: that phone is told so
      var old = null, id = HQ.id;
      try { old = ((await api("api/invite")).invites || []).filter(function (r) { return r.id === id; })[0]; } catch (e) { old = null; }
      if (turn !== HQ.turn) return;
      if (old && old.state === "used") { HQ.live = false; hubJoined(old); return; }
    }
    hubRevoke(false);
    hubGetsLine();
    $("hubOk").classList.add("hidden");
    $("hubQr").style.opacity = "";
    hubState('<span class="jn-dot"></span>' + esc(L("יוצר קוד…", "Making a code…")));
    var res;
    HQ.minting = true;
    try { res = await mintPhone(); } catch (e) { if (turn === HQ.turn) { HQ.minting = false; hubNoDoor(e); } return; }
    if (turn !== HQ.turn) { hubDrop(res.invite.id); return; }
    HQ.minting = false;
    HQ.id = res.invite.id;
    HQ.live = true;
    HQ.until = Date.now() + HUB_TTL_S * 1000;
    HQ.misses = 0;
    drawQr(res.text, $("hubQr"), "M");
    hubWaiting();
    HQ.poll = setInterval(hubRead, 2000);
  }
  function hubWaiting() {
    hubState('<span class="jn-dot"></span>' + esc(L("ממתין לסריקה · הקוד בתוקף 10 דקות", "Waiting for a scan · the code is good for 10 minutes")));
  }
  // one read at a time: a slow answer is never overtaken by the next tick (two reads at an expiry minted twice)
  async function hubRead() {
    if (document.hidden || HQ.busy || !HQ.poll) return;
    // past the code's end by this page's clock, the read still runs once: a phone that took it in the last seconds
    // is connected, never told «expired»; anything else ends the wait
    var late = Date.now() > HQ.until;
    HQ.busy = true;
    var id = HQ.id, row = null;
    try {
      var list = (await api("api/invite")).invites || [];
      row = list.filter(function (r) { return r.id === id; })[0] || null;
    } catch (e) { row = null; } finally { HQ.busy = false; }
    if (!HQ.poll || id !== HQ.id) return;
    if (row && row.state === "used") { HQ.live = false; hubStop(); hubJoined(row); return; }
    if (late || (row && (row.state === "expired" || row.state === "revoked"))) { hubStop(); hubRevoke(false); hubExpired(); return; }
    if (!row) {
      // no answer, or a page instead of the list (a sign-in that ran out): said after three reads in a row
      if (++HQ.misses === 3) hubState('<span class="jn-dot"></span>' + esc(L("הלשכה לא עונה — אם החיבור שלכם פג, רעננו את הדף", "The DGO does not answer — if your sign-in ran out, reload the page")));
      return;
    }
    if (HQ.misses >= 3) hubWaiting();
    HQ.misses = 0;
  }
  function hubExpired() {
    $("hubQr").style.opacity = ".12";
    hubState(esc(L("הקוד פג — הוא לא נסרק בעשר דקות.", "The code expired — it was not scanned in ten minutes.")) +
             ' <button class="btn sm" id="btnHubNew" type="button">' + esc(L("קוד חדש", "A new code")) + "</button>");
    $("btnHubNew").addEventListener("click", hubMint);
  }
  function hubJoined(row) {
    clearTimeout(HG.timer);
    // what the code it took gives, not what was ticked a moment too late
    HG.picked = !row.apps ? null : (HG.rows || []).filter(function (b) { return row.apps.indexOf(b.alias) >= 0; }).map(function (b) { return b.alias; });
    hubGetsLine();
    $("hubQr").style.opacity = ".12";
    $("hubOk").innerHTML = check();
    $("hubOk").classList.remove("hidden");
    $("hubApps").classList.add("hidden");
    $("btnHubChoose").classList.add("hidden");
    hubState('<span class="jn-dot" data-ok="1"></span><b>' + esc(L("הטלפון ", "The phone ")) + '<span class="tok">' + esc(row.last_office || row.office || "") + "</span> " +
             esc(L("מחובר", "is connected")) + "</b>" +
             ' <a class="btn sm" href="./">' + esc(L("מה עובר בינינו", "What passes between us")) + "</a>" +
             ' <button class="btn ghost sm" id="btnHubAgain" type="button">' + esc(L("חיבור טלפון נוסף", "Connect another phone")) + "</button>", true);
    $("btnHubAgain").addEventListener("click", hubMint);
  }
  // an office with no door of its own (409: no DGO_LINK_HOST) mints no invite: it says so in its own words, and
  // where it has joined a hub, points at that hub's «חיבור טלפון» — the phone joins the herd there
  async function hubNoDoor(e) {
    $("hubQr").classList.add("hidden");
    if (e.status !== 409) {
      // not a refusal: the DGO did not answer, or failed — said, with the way to ask again
      hubState('<div class="callout bad">' + sentence(e.message) + '</div> <button class="btn sm" id="btnHubNew" type="button">' +
               esc(L("לנסות שוב", "Try again")) + "</button>");
      $("btnHubNew").addEventListener("click", hubMint);
      return;
    }
    hubState('<div class="callout warn">' + sentence(e.message) + "</div>");
    try {
      var j = (await api("api/join")).joiner || {}, joined = j.joined || {}, hubs = [];
      Object.keys(joined).forEach(function (k) { if (joined[k] && joined[k].hub) hubs.push(joined[k].hub); });
      if (!hubs.length && j.code && j.code.hub) hubs.push(j.code.hub);
      var url = hubs.length ? hubConsoleUrl(hubs[0]) : "";
      if (url) $("hubAlt").innerHTML = esc(L("הלשכה הזאת מצטרפת לעדר של ", "This DGO joins the herd of ")) + '<span class="tok">' + esc(hostBase(hubs[0])) + "</span>" +
        esc(L(" — הטלפון מתחבר שם: ", " — the phone connects there: ")) + '<a class="link" target="_top" href="' + esc(url) + '">' + esc(L("חיבור טלפון", "Connect a phone")) + "</a>";
    } catch (x) { /* the sentence above stands alone */ }
  }

  // connect?phone=1&from=phone: the phone came through the DGO's own sign-in. One press mints its invite and hands it
  // back to the phone's own pairing screen, on the phone — never to another host (phoneReturnUrl).
  async function hubAsk(n) {
    $("hubAsk").classList.remove("hidden");
    var label = hostBase(location.host);
    try { var p = await api("api/pair"); label = (p.home && p.home.label) || label; } catch (e) { /* the address names it */ }
    said($("hubAskTitle"), "לחבר את הטלפון הזה ל־" + label + "?", "Connect this phone to " + label + "?");
    $("btnHubYes").addEventListener("click", async function () {
      var b = this; b.disabled = true;
      $("hubAskSay").innerHTML = "";
      try {
        var res = await mintPhone();
        location.replace(phoneReturnUrl(res.text, n));
      } catch (e) {
        b.disabled = false;
        $("hubAskSay").innerHTML = '<div class="callout bad">' + sentence(e.message) + "</div>";
      }
    });
    $("btnHubNo").addEventListener("click", function () { location.replace(PHONE_SCREEN + "connect"); });
  }

  // ── wiring ───────────────────────────────────────────────────────────────────────────────────
  $("btnPhoneScan").addEventListener("click", phoneScan);
  $("btnPhoneSignin").addEventListener("click", phoneSignin);
  $("phoneHost").addEventListener("keydown", function (ev) { if (ev.key === "Enter") phoneSignin(); });
  $("btnPhonePaste").addEventListener("click", function () { phoneJoin($("phonePasteText").value, "paste"); });
  $("btnBack").addEventListener("click", function () { location.href = "./"; });
  $("btnOffer").addEventListener("click", mintOffer);
  $("btnStopOffer").addEventListener("click", async function () {
    stopPolling();
    if (state.rid) { try { await post("api/pair/offer/" + encodeURIComponent(state.rid) + "/cancel", {}); } catch (e) {} }
    state.offer = null; state.rid = null; state.code = null; state.role = null;
    $("offerText").textContent = "";
    $("offerTextBox").classList.add("hidden");
    $("btnCopy").classList.add("hidden"); $("btnStopOffer").classList.add("hidden");
    $("btnOffer").textContent = L("הצגת קוד", "Show a code");
    var oldFacts = $("qrBox").querySelector(".cx-kv"); if (oldFacts) oldFacts.remove();
    $("qr").classList.add("hidden"); $("qrEmpty").classList.remove("hidden");
    $("offerState").innerHTML = "";
    $("showConfirm").innerHTML = "";
    renderNav(); renderSteps();
  });
  $("btnCopy").addEventListener("click", async function () {
    try { await navigator.clipboard.writeText(stripSpace($("offerText").textContent)); this.textContent = L("הועתק", "Copied"); }
    catch (e) { this.textContent = L("העתקה ידנית", "Copy by hand"); }
  });
  $("btnScan").addEventListener("click", startCamera);
  $("btnScanStop").addEventListener("click", function () { stopCamera(); $("scanState").innerHTML = ""; });
  $("btnPickImage").addEventListener("click", function () { $("fileImg").click(); });
  $("fileImg").addEventListener("change", async function () {
    var f = this.files && this.files[0]; if (!f) return;
    $("scanState").innerHTML = '<span class="pill unset">' + L("מפענח תמונה…", "Decoding the picture…") + "</span>";
    try {
      if (typeof QrScanner === "undefined") throw new Error(L("אין מפענח", "No decoder"));
      QrScanner.WORKER_PATH = "static/vendor/qr-scanner/qr-scanner-worker.min.js";
      var res = await QrScanner.scanImage(f, { returnDetailedScanResult: true });
      onScanned(res && (res.data || res));
    } catch (e) {
      $("scanState").innerHTML = '<span class="pill bad">' + L("לא נמצא קוד בתמונה", "No code found in the picture") + "</span>";
    }
  });
  $("btnParse").addEventListener("click", function () { acceptText($("pasteText").value, "paste"); });

  setMode("show");
  setMode(mode);
  renderSteps();
  if (new URLSearchParams(location.search).get("phone") === "1") enterHub();
  loadSelf();
  loadGiving();
})();
