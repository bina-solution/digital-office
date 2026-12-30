// DGO-4128: where «עזריה בשוטף» stands is read ONCE — liveState — and the line in the list's foot, the home's card and
// the «now» card all draw that reading (the bar's mark did too, until DGO-4265 took it out). The night it was written
// (2026-12-24) the guard's sessions did not come up for hours: 29 slots of 40 were empty while the sheet's dot said
// «working». So the cases here are the status as
// scripts/azaria-live.py gives it (`status --json`), that night's among them, read out of web/app.js itself.
// And app.css: a slot of the board is 44 high under a thumb (G132).
// Run: node test_live_state.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web");
const src = readFileSync(path.join(WEB, "app.js"), "utf8");
const css = readFileSync(path.join(WEB, "app.css"), "utf8");
const part = (re, name) => {
  const m = re.exec(src)?.[0];
  if (!m) { console.error(`FAIL could not find ${name} in web/app.js`); process.exit(1); }
  return m;
};
const code = part(/\n  const LIVE_PUSHED = [^\n]*\n/, "LIVE_PUSHED") + part(/\n  const LIVE_STATE = \{[\s\S]*?\};\n/, "LIVE_STATE")
  + part(/\n  function liveState\(v, at = Date\.now\(\)\) \{[\s\S]*?\n  \}\n/, "liveState") + part(/\n  const liveOn = [^\n]*\n/, "liveOn");
const { liveState, liveOn, LIVE_STATE } = new Function("L", `${code}\nreturn { liveState, liveOn, LIVE_STATE };`)((he) => he);

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// slot 4.10 of the night: 03:21–03:36 (the script rounds a 14.4-minute slot to whole minutes)
const now = { n: "4.10", starts: "2026-12-24T03:21+02:00", ends: "2026-12-24T03:36+02:00", written: "" };
const at = (hm) => Date.parse(`2026-12-24T${hm}+02:00`);
const cells = (before) => [{ n: "4.8", state: "thin" }, { n: "4.9", state: before }, { n: "4.10", state: "now" }, { n: "5.1", state: "future" }];
const on = (more) => ({ live: true, at: "18:00", since: "2026-12-23T19:13:27+02:00", now, cells: cells("worked"), last: {}, ...more });
// the guard looks every 5 minutes: a look «in this slot» and one «in the slot before»
const look = (more) => ({ at: "2026-12-24T03:26:10+02:00", slot: "4.10", ...more });
const lookBefore = (more) => ({ at: "2026-12-24T03:16:10+02:00", slot: "4.9", ...more });

check(liveState(null).s, "unknown", "nothing read yet: not known — never «off»");
check(liveState({ failed: true }).s, "unknown", "the read failed: not known");
check(liveState({ live: false }).s, "off", "switched off");
check(liveState({ live: true, at: "18:00", cells: [] }).s, "armed", "on, and no slot now: the cycle has not begun");

check(liveState(on({ now: { ...now, written: "03:25" } }), at("03:28:30")), { s: "run", n: "4.10", frac: 0.5 },
  "the slot's file was written in this slot: at work, half-way through it");
check(liveState(on({ last: look({ ok: true, kind: "worked" }) }), at("03:27")).s, "run", "the guard's last look found the session at work");
check(liveState(on({ last: lookBefore({ ok: true, kind: "worked" }) }), at("03:22")).s, "run",
  "the guard has not looked at this slot yet: its last look, on the slot before, stands");
check(liveState(on({ now: { ...now, written: "03:25" }, last: look({ ok: false, kind: "nudged" }) }), at("03:27")).s, "run",
  "written after the guard pushed: the writing is the later word");

for (const kind of ["nudged", "nudge_failed", "open_failed"])
  check(liveState(on({ last: look({ ok: false, kind }) }), at("03:30")).s, "stall", `the guard's last look: ${kind} — stalled`);
check(liveState(on({ last: look({ ok: false, kind: "waiting" }) }), at("03:30")).s, "wait",
  "a session is being brought up and the slot before this one was worked: waiting, not stalled");
check(liveState(on({ last: look({ ok: false, kind: "opened_queued" }) }), at("03:30")).s, "wait", "a new session is in the line: waiting");

// the guard's last look is news only since Live was switched on, and no older than the slot before this one — the
// script never clears it at a switch, and a guard that stopped looking leaves it standing (the second reader)
const yesterday = { at: "2026-12-23T03:26:10+02:00", slot: "4.10" };
check(liveState(on({ since: "2026-12-24T03:22:00+02:00", last: { ...yesterday, ok: false, kind: "nudged" } }), at("03:23")).s, "wait",
  "switched on a minute ago, yesterday's «pushed» still in the file: not stalled");
check(liveState(on({ since: "2026-12-24T03:22:00+02:00", last: { ...yesterday, ok: true, kind: "worked" } }), at("03:23")).s, "wait",
  "…and yesterday's «at work» is not at work: a session is being brought up");
check(liveState(on({ cells: cells("empty"), last: { at: "2026-12-23T23:10:00+02:00", slot: "2.5", ok: true, kind: "worked" } }), at("03:25")).s, "stall",
  "the guard stopped looking four hours ago with «at work» left behind, the slot before ended empty: stalled, not at work");
check(liveState(on({ last: look({ at: "", ok: true }) }), at("03:25")).s, "wait", "a look with no time is no look");
check(liveState(on({ since: "", cells: cells("empty"), last: {} }), at("03:25")).s, "stall", "no «since» in the file: Live is taken as on all along");

// the night itself: «waiting … queued» for hours, the slot before this one empty, Live on since the evening
const night = on({ cells: cells("empty"), last: lookBefore({ at: "2026-12-24T03:20:11+02:00", ok: false, kind: "waiting", session_state: "queued" }) });
check(liveState(night, at("03:25")).s, "stall", "the night of 12-24: the whole slot before this one ended empty with Live on — stalled, whatever the guard calls its wait");
check(liveState({ ...night, since: "2026-12-24T03:15:00+02:00" }, at("03:25")).s, "wait",
  "switched on in the middle of the slot before: its emptiness is not Live's — waiting");
check(liveState({ ...night, now: { ...now, n: "4.8" } }, at("03:25")).s, "wait", "the first slot there is: nothing before it to have lost");

check(liveState(on(), at("03:00")).frac, 0, "before the slot's start: the ring is empty, never negative");
check(liveState(on(), at("04:00")).frac, 1, "after its end: full, never more");
check(liveState(on({ now: { ...now, starts: "x", ends: "y" } }), at("03:25")).frac, 0, "a slot whose times cannot be read: an empty ring, not NaN");

check(["run", "wait", "stall"].map((s) => liveOn({ s })), [true, true, true], "a slot is running in run, wait and stall");
check(["off", "armed", "unknown"].map((s) => liveOn({ s })), [false, false, false], "…and in no other state");
check(["off", "armed", "run", "wait", "stall"].every((s) => typeof LIVE_STATE[s] === "string" && LIVE_STATE[s]), true, "every state has its word");
check(LIVE_STATE.stall, "נתקע", "beside «עזריה בשוטף» the word is masculine");

// no mark of Live in the bar (DGO-4265, msg 8213: «הבועה למעלה שסימנתי מיותרת»), and the three places read the one reading
check(/live-pill|livePill/.test(part(/\n  function renderTop\(\) \{[\s\S]*?\n  \}\n/, "renderTop")), false, "the bar holds no mark of Live: the home's card says the same slot under it");
check(/liveWord\(x\)/.test(part(/\n  function liveOne\(x\) \{[\s\S]*?\n  \}\n/, "liveOne")), true, "the slot of the moment, opened, says what the one reading says");
check(/liveState\(v\)/.test(part(/\n  function liveLine\(\) \{[\s\S]*?\n  \}\n/, "liveLine")), true, "the list's line reads liveState");
check(/data-live="\$\{x\.s\}"/.test(part(/\n  function liveBody\(\) \{[\s\S]*?\n  \}\n/, "liveBody")), true, "the «now» card carries the same state");
// `data-s` is a conversation's id to the page's click handler (it opens it before it reads data-act): the first phone
// proof pressed the mark and the page asked for a conversation named «stall». No STATE of Live's may carry it — the one
// thing of Live's that does is the way from a slot to the conversation that wrote in it, which is a conversation's id
const liveCode = part(/\n  \/\/ ONE reading of where Live stands[\s\S]*?\n  async function loadLive\(\) \{/, "Live's block");
const one = part(/\n  function liveOne\(x\) \{[\s\S]*?\n  \}\n/, "liveOne");
check((liveCode.match(/data-s=/g) || []).map(() => "data-s"), ["data-s"], "one thing Live draws carries data-s");
check(/\$\{ses \? `<button type="button" class="btn ghost sm live-go" data-s="\$\{esc\(ses\.id\)\}" data-act="live-go" data-n="\$\{esc\(x\.n\)\}">/.test(one), true,
  "…the slot's way to its conversation, drawn only when there is one, with that conversation's id — and named (act, slot) so a redraw gives the focus back to it");
check(/const ses = x\.session \? sessionOf\(x\.session\) : null;/.test(one), true, "…and only a conversation this screen lists");
check(/if \(b\.dataset\.s\) \{ if \(st\.pop\) st\.pop = null; return open\(b\.dataset\.s\); \}/.test(src), true,
  "the click handler reads data-s as a conversation to open, and closes the sheet it was pressed in (if this fails, re-read the handler)");
check(/\[data-s=/.test(css.split("\n").filter((ln) => ln.includes(".live-")).join("\n")), false, "…and no rule of Live's selects by it");
check(/\$\{x\.question \? `<p class="live-q" dir="auto">\$\{esc\(x\.question\)\}<\/p>` : ""\}/.test(one), true, "an opened slot shows its question, escaped");

// the guard's hours beside the slot of the moment, and the run's account: the status' own words, never worked out here
const guardCode = part(/\n  const liveHour = [\s\S]*?\n  const liveAccount = [^\n]*\n/, "the guard's hours and the account");
// `esc` here marks what went through it (⟦…⟧): a value drawn without it shows bare, and the check on it fails
const E = (x) => `⟦${x}⟧`;
const { liveGuard, liveAccount } = new Function("L", "esc", `${guardCode}\nreturn { liveGuard, liveAccount };`)((he) => he, E);
const T = (hm) => `2026-12-24T${hm}:02+02:00`;
check(liveGuard({}), "", "no hours from the guard: no line");
let g = liveGuard({ checked_at: T("05:35"), next_tick: T("05:40") });
check([g.includes("יסתכל שוב ב-") && g.includes("⟦05:40⟧"), g.includes("silent"), g.includes("שקט")], [true, false, false], "at work: when the guard looks again (the hour escaped), nothing more");
g = liveGuard({ checked_at: T("05:35"), guard_late: true, next_tick: T("05:40") });
check([g.includes("לא הסתכל מאז") && g.includes("⟦05:35⟧"), g.includes("יסתכל שוב"), g.includes("05:40")], [true, false, false], "a guard whose look is overdue: since when, and no next hour even if one is given");
g = liveGuard({ checked_at: T("05:35"), next_tick: T("05:40"), silent_since: T("05:21"), nudges: 1, unheard: 2, replace_at: T("05:45") });
check([g.includes('class="why live-guard silent"'), g.includes("שקט מאז") && g.includes("⟦05:21⟧"), g.includes("נאמר לסשן פעם אחת במשבצת הזאת"), g.includes("⟦2⟧ בדיקות ברצף בלי שורה חדשה"), g.includes("סשן אחר ייפתח ב-") && g.includes("⟦05:45⟧")],
  [true, true, true, true, true], "silent: since when, how often TOLD in this slot (nudges), how many looks found nothing (unheard), and the hour another session opens");
// `unheard` also counts a look that did not tell again (the guard's log: «not told again»): it is never said as «told»
g = liveGuard({ silent_since: T("05:21"), unheard: 2 });
check([g.includes("נאמר"), g.includes("⟦2⟧ בדיקות ברצף")], [false, true], "two looks in a row with no tell that reached the session: no «told» on the screen");
check([liveGuard({ silent_since: T("05:21"), unheard: 1 }).includes("בדיקה אחת בלי שורה חדשה"), liveGuard({ silent_since: T("05:21"), nudges: 2 }).includes("נאמר לסשן פעמיים"),
  liveGuard({ silent_since: T("05:21"), nudges: 3 }).includes("⟦3⟧ פעמים")], [true, true, true], "one look, told twice, told three times: said as counted");
check(liveGuard({ next_tick: T("05:40"), unheard: 2, nudges: 2, replace_at: T("05:45") }).includes("ייפתח"), false, "no hour of another session while the slot is being written");
check([liveAccount(undefined), liveAccount({ closed: 0, real: 0, cover_avg: 0 })], ["", ""], "no slot closed yet: no account");
g = liveAccount({ closed: 48, real: 136, cover_avg: 17 });
check([g.includes("⟦48⟧ משבצות"), g.includes("⟦136⟧"), g.includes("⟦17⟧%")], [true, true, true], "the account says the status' three numbers, each escaped");
check(liveAccount({ closed: 1, real: 4, cover_avg: 90 }).includes("נסגרה משבצת אחת"), true, "one slot closed is said in the singular");

// the opened slot, RUN (not only read): the hour of its last line, the word on the way to its conversation by the
// slot's state, and no way at all to a conversation this screen does not list
const oneCode = part(/\n  function liveOne\(x\) \{[\s\S]*?\n  \}\n/, "liveOne");
const liveOne = new Function("L", "esc", "liveWord", "LIVE_PHASES", "liveKey", "sessionOf", `${oneCode}\nreturn liveOne;`)(
  (he) => he, E, (x) => ({ s: x.state, word: x.state }), {}, () => "", (id) => (id === "local_listed" ? { id } : null));
const cell = { n: "5.10", starts: "05:45", ends: "06:00", lens: "kinghood", state: "worked", real: 6, cover: 100, question: "<b>q</b>", written_at: "05:58", session: "local_listed" };
g = liveOne(cell);
check([g.includes("השורה האחרונה") && g.includes("⟦05:58⟧"), g.includes("⟦<b>q</b>⟧"), g.includes('data-s="⟦local_listed⟧"') && g.includes('data-n="⟦5.10⟧"'), g.includes("לשיחה שכתבה בה")],
  [true, true, true, true], "a slot that ended: its last line's hour, its question escaped, and the way to the conversation that wrote in it");
check([liveOne({ ...cell, state: "now" }).includes("לשיחה שעובדת עליה"), liveOne({ ...cell, written_at: "" }).includes("השורה האחרונה"),
  liveOne({ ...cell, session: "local_gone" }).includes("live-go"), liveOne({ ...cell, session: undefined }).includes("live-go")],
  [true, false, false, false], "the slot of the moment says «working on it»; no last line, no hour; a conversation the list does not hold, or none named: no button");

// the status' own reading of silence (stage 2) comes before «a line was written in this slot»
const quiet = (extra, last) => liveState({ live: true, since: "2026-12-23T19:13:27+02:00", cells: [], now: { ...now, written: "03:22", silent_since: "2026-12-24T03:22:10+02:00", ...extra }, last }, at("03:30")).s;
check(quiet({}, { at: "2026-12-24T03:25:01+02:00", slot: "4.10", ok: true, kind: "worked" }), "stall", "written at :22, silent since: not «working» at :30, whatever the guard's last look found");
check(quiet({}, { at: "2026-12-24T03:25:01+02:00", slot: "4.10", ok: false, kind: "nudged" }), "stall", "…nor after the guard told the session");
check([quiet({}, { at: "2026-12-24T03:25:01+02:00", slot: "4.10", ok: false, kind: "opened_queued" }), quiet({}, { at: "2026-12-24T03:25:01+02:00", slot: "4.10", ok: false, kind: "waiting" })],
  ["wait", "wait"], "a session being brought up is «starting», silent or not");
check(quiet({}, undefined), "stall", "silent and the guard never looked: stalled");
check(liveState({ live: true, since: "2026-12-23T19:13:27+02:00", cells: [], now: { ...now, written: "03:28" }, last: {} }, at("03:30")).s, "run", "no silence in the status: a slot written in is at work, as before");
const sheet = part(/\n  function liveBody\(\) \{[\s\S]*?\n  \}\n/, "liveBody");
check([/\$\{liveGuard\(n\)\}/.test(sheet), /\$\{liveAccount\(v\.account\)\}/.test(sheet)], [true, true], "the screen of Live draws both");

// ── stage 3: Live is a SCREEN of the app, not a sheet; its row heads the list, its card stands on the home, the morning
// has its account, and the run's own conversation carries a strip. Every one of them reads liveState ────────────────
check(/st\.pop === "live"/.test(src), false, "no sheet of Live is left: one way to it");
// (the providers sheet is the settings' «ספקים ומפתחות» since DGO-4344: `?pop=providers` names no sheet either, and
// lands on that page of the settings)
check(/const ASKED_SHEET = \{ account: "account" \};/.test(src), true, "`?pop=live` names no sheet…");
check(/if \(q\.get\("pop"\) === "providers"\) return "providers";/.test(src), true, "…and `?pop=providers` opens the settings on «ספקים ומפתחות»");
check(/\n  if \(!HOST\) st\.cfg = askedCfg;\n  render\(\);\n/.test(src), true, "…set before the page is first drawn: the settings a link asked for open with it");
check(/\n    screen: new URLSearchParams\(location\.search\)\.get\("pop"\) === "live" \? "live" : "",/.test(src), true,
  "…it opens the screen (the one word, never a pass-through of the address)");
check(/if \(a === "live"\) \{ st\.liveSlot = null; openScreen\("live"\); return; \}/.test(src), true,
  "every press on Live — the row, the card, the strip — opens the one screen");
check(/if \(a === "live-toggle"\) return Date\.now\(\) - liveOpenedAt < 700 \? undefined : toggleLive\(\);/.test(src), true, "the switch takes no press in the moment after its screen opens (the second tap of a double tap on the list's row)");
check(/if \(a === "live-open"\) \{ st\.liveSlot = b\.dataset\.n; openScreen\("live"\); el\.body\.querySelector\("\.live-one"\)\?\.scrollIntoView\(\{ block: "center" \}\); return focusIn\(el\.body\.querySelector\(`\.live-grid button\[data-n="\$\{CSS\.escape\(b\.dataset\.n\)\}"\]`\)\); \}/.test(src), true,
  "a line of the morning's list opens its slot on the board, in view, with the focus on its square");
// where each of Live's places is hung: taken away, the functions below would still pass
check(/<div id="liverow"><\/div>\n\s*<button type="button" class="newbtn" data-act="new"/.test(src), true, "the row's place is in the side's frame, right above «new conversation»");
check(/\n    renderLiveRow\(\);[^\n]*\n  \}\n  \/\/ ── עזריה בשוטף/.test(src), true, "…and it is drawn with the list's foot");
check(/el\.body\.className = "hero";\n      el\.body\.innerHTML = `\$\{liveHome\(\)\}/.test(src), true, "the home's card stands first on the home: no heading over it (DGO-4265)");
check(/const out = \[\], strip = liveStrip\(st\.cur\);\n    if \(strip\) out\.push\(info\("livestrip", strip\)\);/.test(src), true, "the strip is the first block of the run's conversation");
check(/\.blk:has\(>\.live-strip\)\{position:sticky;top:0;z-index:5;margin-top:-6px;padding-top:6px;background:var\(--surface\)\}/.test(css), true,
  "…and it stays under the bar while the conversation scrolls, the gap above it its own: no line of the conversation shows cut there");
check(/if \(st\.screen\) try \{ const u = new URL\(location\.href\); u\.searchParams\.delete\("pop"\); history\.replaceState\(null, "", u\.href\); \} catch/.test(src), true, "`?pop=live` leaves the address once it was read");
const places = part(/\n  \/\/ ── Live's places outside its own screen[\s\S]*?\n  async function loadLive\(\) \{/, "Live's places");
for (const fn of ["liveRow", "liveHome", "liveStrip"]) check(new RegExp(`function ${fn}\\([a-z]*\\) \\{\\n    const (v = st\\.live, )?x = liveState\\((st\\.live|v)\\)`).test(places), true, `${fn} reads liveState`);
check((places.match(/data-s=/g) || []).length, 0, "none of them carries data-s (a conversation's id to the click handler)");
// the row, the card and the strip, RUN on the status of the night: what each says in each state
const mk = (code, names, vals) => new Function(...names, code)(...vals);
const I = (name, cls) => `<i:${name}${cls ? `.${cls}` : ""}>`;
const stub = { L: (he) => he, esc: E, ic: I, LIVE_STATE: { off: "כבוי", armed: "דלוק", run: "עובד", wait: "מתחיל", stall: "נתקע" }, LIVE_PHASES: {}, liveKey: () => "", liveOn: (x) => x.s === "run" || x.s === "wait" || x.s === "stall" };
// the clock these places read is GIVEN (the morning's account depends on the hour): 08:00 on this machine's own clock,
// whatever its zone, moved by `hour(h, m)`
class Clock extends Date { constructor(...a) { if (a.length) super(...a); else super(Clock.at); } static now() { return Clock.at; } }
const hour = (h, m = 0) => { Clock.at = new Date(2026, 11, 24, h, m, 0).getTime(); };
hour(8);
const EIGHT = Clock.at;
// `env`: what the device's store says was opened, whether a strip stands in the body. The answer carries the state and
// what was called, beside the functions
function placesOf(v, state, extra = {}, env = {}) {
  const st = { live: v, screen: "", ...extra }, calls = { open: [], render: [], stored: [], loads: 0 };
  const store = { get: (k, d) => env.opened ?? d, set: (k, val) => calls.stored.push([k, val]) };
  const el = { body: { querySelector: (s) => (s === ".live-strip" && env.strip ? {} : null) } };
  const open = (id) => { calls.open.push(id); st.cur = id; st.screen = ""; };
  const names = ["st", "store", "liveState", "liveLine", "liveGuardSay", "liveWord", "liveBody", "el", "focusIn", "render", "open", "api", "loadLive", "Date", ...Object.keys(stub)];
  const vals = [st, store, () => state, () => "LINE", () => "GUARD", (s) => ({ s: s.state }), () => "BODY", el, () => {}, (parts) => calls.render.push(parts ? parts.join() : "all"), open, () => {}, () => { calls.loads++; }, Clock, ...Object.values(stub)];
  return { st, calls, ...mk(`${places.replace(/\n  async function loadLive\(\) \{$/, "")}\nreturn { liveRow, liveHome, liveStrip, liveMorn, liveMorning, liveShown, openScreen, liveDrawn };`, names, vals) };
}
const endsIn = (min) => new Date(EIGHT + min * 60000).toISOString();
const morn = { live: true, at: "18:00", since: new Date(EIGHT - 20 * 3600000).toISOString(), run: { start: new Date(EIGHT - 14 * 3600000).toISOString() }, session: { id: "local_run" }, account: { closed: 50, real: 150, cover_avg: 21 },
  count: { worked: 18, thin: 12, empty: 20, now: 1, future: 49 }, now: { n: "6.1", ends: endsIn(9), question: "<b>q</b>", silent_since: "" },
  cells: [{ n: "5.9", state: "worked", lens: "basic", question: "מה נסגר" }, { n: "5.10", state: "empty", lens: "kinghood" }, { n: "6.1", state: "now", lens: "idea" }, { n: "6.2", state: "future", lens: "owner-will" }], log: ["a", "b"] };
let p = placesOf(morn,{ s: "run", n: "6.1", frac: 0.4 });
g = p.liveRow();
check([g.includes('data-act="live"'), g.includes('data-live="run"'), g.includes('aria-current="false"'), g.includes("<small>LINE</small>")], [true, true, true, true], "the list's row: a press to Live, the state, and the one line the foot said");
check(placesOf(morn,{ s: "run", n: "6.1", frac: 0.4 }, { screen: "live" }).liveRow().includes('aria-current="true"'), true, "…marked as the place one stands in while Live's screen is open");
check(placesOf(null, { s: "unknown" }).liveRow().includes('data-live="off"'), true, "…and drawn as off while nothing is known");
g = p.liveHome();
check([g.includes('data-live="run"'), g.includes("משבצת ⟦6.1⟧"), g.includes("⟦<b>q</b>⟧"), g.includes("נשארו 9 דק׳ · עבדו 18 מ-50"), g.includes('style="width:40%"'), (g.match(/<i class="s-/g) || []).length],
  [true, true, true, true, true, 4], "the home's card at work: the slot, its question escaped, the clock's minutes (9, by the given clock), worked of closed, the bar, the slots in small");
// the morning's account is OFFERED from 06:00 to noon, for a night Live was on through, until it was opened once
const offered = (v, env) => placesOf(v, { s: "run", n: "6.1", frac: 0.4 }, {}, env).liveMorn(v);
check([offered(morn), p.liveHome().includes('class="live-home morn" data-act="live-morning"')], [true, true], "08:00, a run that began at 18:00, Live on since before: offered, and its card stands on the home");
check(offered(morn, { opened: morn.run.start }), false, "opened once for this run on this device: not offered again");
check(offered(morn, { opened: "2026-12-22T18:00:00+02:00" }), true, "…what was opened was another run's: offered");
check([offered({ ...morn, since: new Date(EIGHT - 3600000).toISOString() }), offered({ ...morn, since: undefined })], [false, true], "Live switched on an hour ago has no night to account for; a status with no `since` was on all along");
check([offered({ ...morn, now: undefined }), offered({ ...morn, live: false }), offered(null)], [false, false, false], "no slot running, off, or nothing known: not offered");
const window_ = [[5, 59], [6, 0], [11, 59], [12, 0], [15, 0]].map(([h, m]) => { hour(h, m); return offered({ ...morn, since: undefined, run: { start: new Date(Clock.at - 13 * 3600000).toISOString() } }); });
hour(8);
check(window_, [false, true, true, false, false], "the hours: not before 06:00, from 06:00, until noon, not after");
// a screen of Live's is opened: where one stood is left as any conversation is, and nothing is kept while a message is on its way
let o = placesOf(morn, { s: "run", n: "6.1", frac: 0.4 }, { cur: "local_x" });
o.openScreen("live");
check([o.st.screen, o.calls.open, o.calls.render, o.calls.loads, o.st.drawer, o.st.pop], ["live", ["new"], ["all"], 1, false, null], "from a conversation: the home takes its place, the screen is set and drawn, the status is read");
o = placesOf(morn, { s: "run", n: "6.1", frac: 0.4 }, { cur: "new", outbox: { id: "new" } });
o.openScreen("live");
check([o.st.screen, o.calls.render, o.calls.loads], ["", [], 0], "while a message is on its way from the home: nothing is opened and nothing is kept for later");
o = placesOf(morn, { s: "run", n: "6.1", frac: 0.4 }, { cur: "new" });
o.openScreen("morning");
check([o.st.screen, o.calls.stored], ["morning", [["azaria.live.morning", morn.run.start]]], "the morning's account, opened: the device keeps that this run's was seen");
// after a read of the status: what of the body is drawn again
const drawn = (extra, env, v = morn) => { const q = placesOf(v, { s: "run", n: "6.1", frac: 0.4 }, extra, env); q.liveDrawn(); return q.calls.render; };
check([drawn({ screen: "live", cur: "new" }), drawn({ cur: "local_run", loadedFor: "local_run" }), drawn({ cur: "local_x", loadedFor: "local_x" }), drawn({ cur: "local_x", loadedFor: "local_x" }, { strip: true }),
  drawn({ cur: "local_run", loadedFor: null }), drawn({ cur: "local_x", loadedFor: "local_x", liveBusy: true }, { strip: true })], [["body"], ["body"], [], ["body"], [], []],
  "Live's screen; the run's own conversation (its strip); another conversation: nothing — but one where a strip still STANDS is drawn once more (the guard moved the run: a frozen strip); never one still loading, never while the switch is busy");
g = placesOf({ ...morn, now: { ...morn.now, silent_since: "2026-12-24T03:22:10+02:00" } }, { s: "stall", n: "6.1", frac: 0.4 }).liveHome();
check([g.includes('data-live="stall"'), g.includes('<span class="q warn">GUARD</span>'), g.includes("<b>q</b>")], [true, true, false], "…stalled and silent: the guard's words stand where the question stood");
check([placesOf(null, { s: "unknown" }).liveHome(), placesOf({ live: false, at: "18:00" }, { s: "off" }).liveHome().includes("24 שעות")], ["", true], "nothing known: no card; off: what Live is, in a line");
check([p.liveStrip("local_run").includes("משבצת ⟦6.1⟧"), p.liveStrip("local_other"), placesOf({ live: false }, { s: "off" }).liveStrip("local_run")], [true, "", ""], "the strip stands only in the run's own conversation, only while a slot runs");
g = p.liveMorning();
check([g.includes(">18/50<"), g.includes("⟦21⟧%"), (g.match(/class="live-line"/g) || []).length, g.includes('data-act="live-open" data-n="⟦5.9⟧"'), g.includes("⟦מה נסגר⟧"), g.includes("⟦a\nb⟧")],
  [true, true, 1, true, true, true], "the morning's account, from the status alone: worked of closed, the stamps' cover, one line per slot that worked — its question, the way to it — and the guard's log");
check(placesOf({ failed: true }, { s: "unknown" }, { screen: "morning" }).liveMorning(), "BODY", "no status: the morning's account falls back to Live's own word about it");
// counts that are not numbers never reach the page as they came: a count is a number or it is 0
g = placesOf({ ...morn, count: { worked: "<img src=x>", thin: "2", empty: null } }, { s: "run", n: "6.1", frac: 0.4 });
check([g.liveHome().includes("<img"), /עבדו 0 מ-2/.test(g.liveHome()), g.liveMorning().includes("<img"), g.liveMorning().includes(">0/2<")], [false, true, false, true], "the board's counts are written as numbers, whatever the status holds");
check([placesOf(morn,{}, { screen: "live", cur: "new" }).liveShown(), placesOf(morn,{}, { screen: "live", cur: "local_x" }).liveShown(), placesOf(morn,{}, { screen: "", cur: "new" }).liveShown(),
  placesOf(morn,{}, { screen: "live", cur: "new", outbox: { id: "new" } }).liveShown()], [true, false, false, false], "Live's screen is what the body shows only where the home stands, and never over a message on its way");
check(/if \(liveShown\(\)\) \{ el\.down\.hidden = true; return paintLive\(st\.screen === "morning" \? liveMorning\(\) : liveBody\(\)\); \}/.test(src), true, "renderBody draws the screen");
check(/\n    st\.screen = "";/.test(part(/\n  (async )?function open\(id[^\n]*\{[\s\S]*?\n  \}\n/, "open")), true, "opening a conversation leaves Live's screen");
check(/\n    \}\n    if \(liveShown\(\)\) \{ ttl = st\.screen === "morning" \? L\("חשבון הבוקר", "The morning's account"\) : L\("עזריה בשוטף", "Azaria Live"\); sub = ""; \}[^\n]*\n    const running = working\(s\);/.test(src), true,
  "the bar names Live's screen — set AFTER the chain that names a conversation or the home, so it wins and that chain is left as it is");
check(/\.on-live \.cwrap\{display:none\}/.test(css), true, "no composer under Live's screen");
check(/\.live-home\{flex:none;/.test(css), true, "the home's card keeps its own height: the home is a column that shrinks its children, and a shrunk card spilled its question over the tiles below (the first phone proof)");
check([/\.live-row\{[^}]*min-height:52px/.test(css), /\.live-home\{[^}]*min-height:56px/.test(css), /\.live-line\{[^}]*min-height:44px/.test(css)], [true, true, true], "the row, the card and a line of the morning's list are a thumb high everywhere");
check(["row", "home", "strip"].map((k) => new RegExp(`\\.live-${k}\\[data-live="stall"\\]\\{[^}]*border-style:dashed`).test(css)), [true, true, true], "stalled differs in form on each of them too: dashed");
check(/\n\.live-slot \.live-st\{font-size:12px\}/.test(css), true, "the chip is 12 inside a slot's line too (`.live-slot span` is the stronger rule there)");
check(/aria-current="\$\{st\.screen === "live" && liveShown\(\)\}"/.test(src), true, "the row is «the place one stands in» only while Live's screen is what the body shows");

const coarse = [...css.matchAll(/@media \(pointer:coarse\)\{([^\n]*)\}/g)].map((m) => m[1]).join("\n");
check(/\.live-one \.live-go\{min-height:44px\}/.test(coarse), true, "the way from a slot to its conversation is 44 high under a thumb (a small button is 30)");
check(/\.live-strip\{min-height:44px\}/.test(coarse) && /\.live-btns \.btn\{min-height:44px\}/.test(coarse), true, "the strip in a conversation and the morning's button are 44 high under a thumb");
check(/\.live-grid button\{min-height:44px\}/.test(coarse), true, "a slot of the board is 44 high under a thumb");

// ── stage 4: the run's own conversations stand first in the list, and the opened slot has the way to its neighbours ──
const listed = part(/\n  let liveIds = new Map\(\), liveIdsWas = "";\n  function liveListed\(v\) \{[\s\S]*?\n  \}\n  function groupOf\(s\) \{[\s\S]*?\n  \}\n/, "liveListed + groupOf");
const mkList = () => new Function("st", `${listed}\nreturn { liveListed, groupOf, ids: () => liveIds };`)({ pins: new Set(["p"]) });
const ls = mkList();
const run3 = { live: true, session: { id: "local_b" }, cells: [{ n: "1.1", session: "local_a" }, { n: "1.2", session: "local_a" }, { n: "1.3", session: "local_b" }, { n: "1.4" }] };
check([ls.liveListed(run3), [...ls.ids()], ls.liveListed(run3)], [true, [["local_a", "1.2"], ["local_b", "1.3"]], false],
  "the run's conversations are the status' own ids, each with the last slot it wrote in; the same status again changes nothing");
check([ls.groupOf({ id: "local_a" }), ls.groupOf({ id: "p" }), ls.groupOf({ id: "x", running: true })], ["live", "pinned", "now"], "they stand in a group of their own; every other conversation as before");
check([ls.liveListed({ ...run3, session: { id: "local_c" } }), ls.ids().get("local_c")], [true, ""], "the session of the moment that has not written yet is one of them");
check([ls.liveListed({ ...run3, session: { id: "p" } }), ls.groupOf({ id: "p" })], [true, "live"], "a pinned conversation that is the run's stands with the run, not with the pinned");
check([ls.liveListed({ ...run3, live: false }), ls.ids().size, mkList().liveListed({ failed: true }), mkList().liveListed(null)], [true, 0, false, false], "Live off, or no status: no such group");
check(/const GROUPS = \{ live: L\("הסשנים של עזריה בשוטף", "Live's sessions"\), pinned:/.test(src), true, "the group is the list's first");
check((src.match(/if \(liveListed\(st\.live\)\) render\(\["list"\]\);[^\n]*\n    liveDrawn\(\);/g) || []).length, 2, "after a read of the status — and after the switch — the list is drawn again only when the run's conversations changed");
const inCode = part(/\n  function liveIn\(s\) \{[\s\S]*?\n  \}\n/, "liveIn");
const liveIn = (st, ids) => new Function("st", "liveIds", "L", "esc", `${inCode}\nreturn liveIn;`)(st, ids, (he) => he, E);
const ids3 = new Map([["local_a", "1.2"], ["local_b", "1.3"]]), at14 = { live: { now: { n: "1.4" }, session: { id: "local_b" } } };
check([liveIn(at14, ids3)({ id: "local_b" }), liveIn(at14, ids3)({ id: "local_a" }), liveIn(at14, ids3)({ id: "zz" }), liveIn({ live: null }, new Map([["local_b", ""]]))({ id: "local_b" })],
  ['<span class="live-in">משבצת <bdi dir="ltr">⟦1.4⟧</bdi></span>', '<span class="live-in">עד <bdi dir="ltr">⟦1.2⟧</bdi></span>', "", ""],
  "a row of the group says the slot its conversation works on, or the last one it wrote in; any other row — and one with nothing to say — says nothing");
check(/<span class="m">\$\{state\}\$\{liveIn\(s\)\}/.test(src), true, "…in the row's own line");
const openCode = part(/\n  const liveStepTo = [^\n]*\n  function liveOpen\(cells\) \{[\s\S]*?\n  \}\n/, "liveStepTo + liveOpen");
const opened = (slot) => new Function("st", "L", "ic", "liveOne", `${openCode}\nreturn { liveOpen, liveStepTo };`)({ liveSlot: slot }, (he) => he, I, (x) => `ONE${x.n}`);
const liveOpen = (slot) => opened(slot).liveOpen;
const three = [{ n: "1.1" }, { n: "1.2" }, { n: "1.3" }], stepTo = opened("").liveStepTo;
check([stepTo(three, "1.2", -1), stepTo(three, "1.2", 1), stepTo(three, "1.1", -1), stepTo(three, "1.3", 1), stepTo(three, "9.9", 1), stepTo([], "1.1", 1)], ["1.1", "1.3", "", "", "", ""],
  "a step is one slot by the board's own order: nothing past its ends, nothing from a slot it does not hold");
g = liveOpen("1.2")(three);
check([g.startsWith('<div class="live-steps">'), g.endsWith("ONE1.2"), (g.match(/data-act="live-step"/g) || []).length, g.includes(" disabled"), g.includes("<span>2 מתוך 3</span>")], [true, true, 2, false, true],
  "the two arrows and where the slot stands in the board, ABOVE the opened slot: a card whose height changes would move arrows under it away from the thumb");
check([/data-d="-1" title="המשבצת הקודמת" aria-label="המשבצת הקודמת"/.test(g), /data-d="1" title="המשבצת הבאה" aria-label="המשבצת הבאה"/.test(g)], [true, true], "each arrow says where it goes: -1 the slot before, 1 the next");
check([/data-d="-1"[^>]* disabled/.test(liveOpen("1.1")(three)), /data-d="1"[^>]* disabled/.test(liveOpen("1.1")(three)), /data-d="1"[^>]* disabled/.test(liveOpen("1.3")(three)), liveOpen("9.9")(three)], [true, false, true, ""],
  "no way past the board's ends; a slot the board does not hold opens nothing");
check([/\n\.live-step\[data-d="-1"\] \.i\{transform:scaleX\(-1\)\}/.test(css), /\n\[dir="ltr"\] \.live-step\[data-d="-1"\] \.i\{transform:none\}/.test(css), /\n\[dir="ltr"\] \.live-step\[data-d="1"\] \.i\{transform:scaleX\(-1\)\}/.test(css)], [true, true, true],
  "one drawing serves both arrows: turned for «before» where the page reads right to left, and the other way round where it reads left to right");
check(/if \(had\) focusIn\(had\.dataset\.act === "live-step" && same && same\.disabled \? el\.body\.querySelector\("\.live-step:not\(\[disabled\]\)"\) : same\);/.test(src), true,
  "an arrow that went off at the board's end hands the focus to the other arrow — an arrow only: the switch, off while it works, keeps what it had");
check(/\$\{liveOpen\(v\.cells\)\}/.test(part(/\n  function liveBody\(\) \{[\s\S]*?\n  \}\n/, "liveBody")), true, "the board draws the opened slot with its arrows");
check(/if \(a === "live-step"\) \{ const to = liveStepTo\(\(st\.live && st\.live\.cells\) \|\| \[\], st\.liveSlot, b\.dataset\.d === "-1" \? -1 : 1\); if \(to\) st\.liveSlot = to; return render\(\["body"\]\); \}/.test(src), true,
  "a press on an arrow takes that step (the same function the arrows are drawn by)");
check(/\$\{had\.dataset\.d \? `\[data-d="\$\{CSS\.escape\(had\.dataset\.d\)\}"\]` : ""\}/.test(src), true, "a redraw gives the focus back to the arrow that was pressed");
check(/\n\.live-step\{width:44px;height:44px;/.test(css), true, "the arrows are 44 on every screen (a square of the board is narrower on a phone)");

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
