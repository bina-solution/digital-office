// A dialog that stands over the app is said (dialog.mjs, DGO-4341): from 2026-12-25 10:00 the app's «Need more usage?»
// stood there 37 hours, 540 calls were refused under it, and health said ok all along. Most of this is the module
// alone — the clock, the drive's note, the kept state and the board are the test's, so none of it waits on a loaded
// machine: the names read from the drive's own words; health from the drive's note, at any age, until a call finds the
// dialog gone or a conversation starts; ONE notice for each dialog that stands, asked once a call is refused under one
// a call before it met, or once it stood a quarter of an hour, and read once it stayed gone as long, across a restart
// of the adapter too. The last case is the door itself — the real server on a fake app home, a fake `docker` whose
// `new` leaves the drive's note and answers as it is told, and a board that keeps what it is sent.
import test, { after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv } from "./office.mjs";
import { APP_ID, TILE } from "../identity.mjs";
import { TILE_EN } from "../signin-watch.mjs";
import { createDialogs, errorOf, namesIn } from "../dialog.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const dirs = [];
const tmp = () => dirs[dirs.push(fs.mkdtempSync(path.join(os.tmpdir(), "dialog-"))) - 1];
after(() => dirs.forEach((d) => fs.rmSync(d, { recursive: true, force: true })));

// the drive's own words (desktop/drive: covered_by, dialog_over)
const over = (names) => `a dialog is up over the app («${names.join("», «")}»)`;
const metBy = (...names) => ({ ok: false, code: "not-sent", error: `nothing was sent: ${over(names)} — nothing clicked` });
const stoodFor = (...names) => ({ ok: false, code: "locked", error: `${over(names)} — nothing was typed; try again in a moment` });
const UNREAD = { ok: false, code: "locked", error: "a dialog stood over the app just now, and its screen could not be read — nothing was typed; try again in a moment" };
const LOCKED = { ok: false, code: "locked", error: "another call is driving the app right now" };
const TAIL = "and no conversation has started since — the drive closes one it knows by itself, any other is closed by a person, in the app";
const AT = Date.parse("2026-12-28T10:00:00Z");
const QUARTER = 15 * 60000;                                   // how long a dialog stands before it is told, and stays gone before it is over
const READ = "/api/notifications/7/read";
const OFFICE = "hp-laptop";
const BODY = `כל עוד הוא שם, היישום בלשכה ${OFFICE} לא פותח שיחות חדשות ולא מקבל הודעות. לראות ולסגור: האריח «${TILE}» בקונסול.`;
const refusal = (status) => Object.assign(new Error(`notifications answered ${status}`), { status });

/** The module with the test's clock, note, kept state and board. `board`: what the board does with the next notices,
 *  in turn — "refuse", "no id", "lost": it takes the notice and its answer never comes, or a promise it waits for
 *  first; `reads`: with the next rows it is asked to read — "refuse", or "none": it has no such row. With nothing
 *  listed it takes each: one id to a source_id, as the DGO's does. `start()` is the adapter starting again: the module
 *  anew, on what was kept. */
function dialogs(board = [], reads = []) {
  const dir = tmp(), noteFile = path.join(dir, "note"), stateFile = path.join(dir, "dialog.json");
  const clock = { t: AT }, sent = [], logs = [], ids = new Map();
  const post = async (p, body) => {
    sent.push({ path: p, ...body });
    const how = (body ? board : reads).shift();
    if (how === "refuse") throw refusal(503);
    if (how === "none") throw refusal(404);
    if (!body || how === "no id") return {};
    await how;
    if (!ids.has(body.source_id)) ids.set(body.source_id, 7 + ids.size);
    if (how === "lost") throw new Error("the answer never came");
    return { id: ids.get(body.source_id), created: true };
  };
  const t = {
    clock, logs, stateFile,
    start() { t.d = createDialogs({ noteFile, stateFile, post, office: OFFICE, now: () => clock.t, log: (s) => logs.push(s) }); return t; },
    note: (at) => fs.writeFileSync(noteFile, JSON.stringify(at ? { at: at / 1000 } : {})),
    // one call of the drive, a second long: what it leaves in its note — `true` it met a dialog, `false` its look
    // found none, nothing: the note untouched — and then its answer
    call(verb, j, met) {
      const from = clock.t;
      clock.t += 1000;
      if (met !== undefined) t.note(met ? clock.t : 0);
      t.d.met(verb, j, from);
    },
    refused: (j, verb = "new") => t.call(verb, j, true),
    gone: () => t.call("send", { ok: true }, false),            // a call's look found none, and it went on
    pass: (ms) => { clock.t += ms; },
    told: () => sent.filter((s) => s.path === "/api/notifications"),
    read: () => sent.filter((s) => s.path !== "/api/notifications").map((s) => s.path),
    landed: () => new Promise((r) => setImmediate(r)),          // the board's answers, taken
  };
  return t.start();
}

test("the names are the drive's own words: where a call met a dialog, and where one still stood before a start typed", () => {
  assert.deepEqual(namesIn(metBy("Need more usage?")), ["Need more usage?"]);
  assert.deepEqual(namesIn(stoodFor("Need more usage?", "Low disk space")), ["Need more usage?", "Low disk space"]);
  assert.deepEqual(namesIn(metBy("")), [], "a dialog with no name is one too");
  for (const j of [UNREAD, LOCKED, { ok: true, id: "s1" }, { ok: true, error: over(["x"]) }, null]) assert.equal(namesIn(j), null, JSON.stringify(j));
  const drive = fs.readFileSync(path.join(HERE, "..", "..", "desktop", "drive"), "utf8");
  assert.equal(drive.split('"a dialog is up over the app («" + "», «".join(').length - 1, 2, "the drive still says them so, in both places");
});

test("health is the drive's note: a dialog at any age, with no name while no call was refused under it here, until the note is emptied or a conversation starts", () => {
  const t = dialogs();
  assert.equal(t.d.state(), null, "no note: none was met");
  t.note(t.clock.t - 60000);                                  // met a minute ago, by a call this door did not see
  const h = t.d.state();
  assert.deepEqual(h, { names: [], seen: "2026-12-28T09:59:00.000Z" });
  assert.equal(errorOf(h), `a dialog stands over the app: a call last met it 2026-12-28T09:59:00.000Z, ${TAIL}`);
  t.pass(7 * 3600000);                                        // a quiet night closes no dialog
  assert.deepEqual(t.d.state(), h);
  t.note(0);                                                  // a call's look found it gone
  assert.equal(t.d.state(), null);
  t.note(t.clock.t - 60000);
  assert.ok(t.d.state());
  t.call("new", { ok: true, id: "s1" });                      // …or a conversation started, whatever the note still holds
  assert.equal(t.d.state(), null);
  t.note(1e19);                                               // a time no date holds is no dialog, and breaks no health
  assert.equal(t.d.state(), null);
});

test("calls refused under a dialog: health names it at once; the board gets ONE notice, when a second call is refused; its row is read once the dialog stayed gone a quarter of an hour, and one that stands after that is a notice of its own", async () => {
  const t = dialogs();
  t.refused(metBy("Need more usage?"));
  const h = t.d.state();
  assert.deepEqual(h, { names: ["Need more usage?"], since: "2026-12-28T10:00:01.000Z", seen: "2026-12-28T10:00:01.000Z" });
  assert.equal(errorOf(h), `a dialog stands over the app («Need more usage?»): a call last met it 2026-12-28T10:00:01.000Z, ${TAIL}`);
  assert.equal(t.told().length, 0, "one refusal is no news: a dialog the drive knows is closed by its next call");
  t.refused(stoodFor("Need more usage?"));
  assert.deepEqual(t.told(), [{ path: "/api/notifications", source: APP_ID, source_id: `dialog-${AT + 1000}`, level: "error", link: `/#/m/${APP_ID}`,
                               title: `חלון קופץ «\u200eNeed more usage?\u200e» עומד מעל «${TILE}»`, body: BODY,
                               title_en: `The dialog "Need more usage?" stands over "${TILE_EN}"`,
                               body_en: `While it is there, the app in the DGO ${OFFICE} opens no new conversation and takes no message. ` +
                                        `To see and close: the "${TILE_EN}" tile in the console.` }]);
  await t.landed();
  t.refused(metBy("Need more usage?"), "send");               // a message into an open conversation is refused under it too
  t.refused(metBy("Need more usage?"));
  await t.landed();
  assert.equal(t.told().length, 1, "the board took it: however many calls are refused under it, a person is told once");
  assert.deepEqual(t.logs.filter((l) => /is on the board/.test(l)), ["[bina-claude] the dialog over the app («Need more usage?») is on the board: notice 7"]);
  assert.deepEqual(t.d.state(), { names: ["Need more usage?"], since: "2026-12-28T10:00:01.000Z", seen: "2026-12-28T10:00:04.000Z" });
  // a call that could not read the screen names nothing and leaves the note its time: the dialog is not gone
  t.call("new", UNREAD);
  t.pass(QUARTER);
  assert.deepEqual([t.d.state().names, t.read()], [["Need more usage?"], []], "however long it stands");
  // a call's look found it gone and the drive emptied its note, whatever else that call answers: health is ok at once,
  // and its row waits — the app may raise it again at the next send
  t.call("new", LOCKED, false);
  assert.equal(t.d.state(), null);
  t.pass(QUARTER - 1);
  assert.deepEqual([t.d.state(), t.read()], [null, []], "gone, and not over yet");
  t.pass(1);
  t.d.state();                                                // health's look is the clock
  assert.deepEqual(t.read(), [READ]);
  assert.equal(t.logs.at(-1), "[bina-claude] the dialog over the app («Need more usage?») is over: no call met it for a quarter of an hour");
  // one that stands after that: a refusal is no news again, and the second posts a notice of its own — the board rings
  // a row it already has only hours after its last ring, so the same row told again would be silent
  t.refused(metBy("Need more usage?"));
  const since = t.clock.t;
  assert.equal(t.told().length, 1);
  t.refused(stoodFor("Need more usage?"));                    // the board is still asked to read the first one's row…
  await t.landed();                                           // …and is asked for this one's as soon as it answered
  assert.deepEqual(t.told().map((n) => n.source_id), [`dialog-${AT + 1000}`, `dialog-${since}`]);
});

test("a dialog that stood a quarter of an hour is told though no second call was refused under it — by health's look alone, and only while the drive's note holds its time; one the next call found gone is never told", async () => {
  const t = dialogs();
  t.refused(metBy("Low disk space"));                         // one refusal, and the DGO hands the app nothing more
  t.pass(QUARTER - 1);
  t.d.state();
  assert.equal(t.told().length, 0, "not yet");
  t.pass(1);
  assert.deepEqual(t.d.state().names, ["Low disk space"]);
  assert.deepEqual(t.told().map((n) => [n.source_id, n.title_en]), [[`dialog-${AT + 1000}`, `The dialog "Low disk space" stands over "${TILE_EN}"`]]);
  await t.landed();
  t.pass(QUARTER);
  t.d.state();
  assert.equal(t.told().length, 1, "once");
  const u = dialogs();
  u.refused(metBy("Low disk space"));
  u.call("new", UNREAD, true);                                // refused again, by a call that could not read the screen: it names none
  assert.equal(u.told().length, 0, "a refusal that names no dialog is no second one");
  u.pass(QUARTER);
  u.d.state();
  assert.equal(u.told().length, 1, "…and the dialog stood a quarter of an hour");
  const v = dialogs();
  v.refused(metBy("Low disk space"));
  v.note(0);                                                  // a call's look closed it, and that call has not answered yet
  v.pass(QUARTER);
  assert.deepEqual([v.d.state(), v.told().length], [null, 0], "nothing stands: nothing to tell");
  const w = dialogs();
  w.refused(metBy("Low disk space"));
  w.gone();                                                   // the next call closed it, and it stayed closed
  w.pass(QUARTER - 1);
  w.d.state();
  w.pass(3600000);
  assert.deepEqual([w.d.state(), w.told().length, w.read()], [null, 0, []], "over, with no row to read: nobody was told");
  w.refused(metBy("Low disk space"));
  assert.deepEqual([w.told().length, w.d.state().since], [0, new Date(w.clock.t).toISOString()], "and one met after that is another dialog, at its first refusal");
  const x = dialogs();
  x.refused(metBy("Low disk space"));
  x.pass(10 * 60000);
  x.gone();                                                   // found gone ten minutes on…
  x.pass(4 * 60000);
  x.note(x.clock.t);                                          // …and a call that has not answered yet meets one
  x.pass(60000);
  x.d.state();
  assert.equal(x.told().length, 0, "gone, by the last answer: the quarter since it was first met tells nothing");
  const y = dialogs();
  y.refused(metBy("Low disk space"));
  const began = y.clock.t + QUARTER - 30000;                  // a start began half a minute before the quarter was over…
  y.pass(QUARTER + 30000);
  y.d.met("new", { ok: true, id: "s1" }, began);              // …and answers after it, with no look between
  assert.deepEqual([y.told().length, y.d.state()], [0, null], "a conversation started: nothing stood, and nothing is told");
});

test("a dialog met by a call that answered something else is said from that answer, with no name: told once it stood a quarter of an hour, or as soon as a call that began after that answer is refused under it, by the name that call gives", async () => {
  const t = dialogs();
  t.call("send", { ok: true }, true);                         // its message was sent, and a dialog came up before the call ended
  assert.deepEqual(t.d.state(), { names: [], since: "2026-12-28T10:00:01.000Z", seen: "2026-12-28T10:00:01.000Z" });
  t.call("list", { ok: true });                               // a call that looks at nothing changes nothing
  t.pass(QUARTER - 1001);
  t.d.state();
  assert.equal(t.told().length, 0, "not yet");
  t.pass(1);
  t.d.state();
  assert.deepEqual(t.told().map((n) => [n.source_id, n.title]), [[`dialog-${AT + 1000}`, `חלון קופץ עומד מעל «${TILE}»`]]);
  const u = dialogs();
  u.call("model", { ok: false, code: "failed", error: "the model menu did not open" }, true);   // …or it failed, and said why another way
  u.refused(stoodFor("Low disk space"));                      // the next start's look did not get rid of it
  assert.deepEqual(u.told().map((n) => [n.source_id, n.title_en]), [[`dialog-${AT + 1000}`, `The dialog "Low disk space" stands over "${TILE_EN}"`]]);
  assert.deepEqual(u.d.state().names, ["Low disk space"]);
  const v = dialogs();
  v.call("new", { ok: true, id: "s1" }, true);                // a conversation started, and a dialog came up before its call ended
  assert.deepEqual(v.d.state(), { names: [], since: "2026-12-28T10:00:01.000Z", seen: "2026-12-28T10:00:01.000Z" },
                   "it stands, and is said, though a conversation started: it was met after that call began");
  const w = dialogs();
  w.call("send", { ok: true });                               // no note, or an empty one: nothing was met
  w.call("model", LOCKED, false);
  assert.equal(w.d.state(), null);
  w.refused(metBy("Low disk space"));
  assert.equal(w.d.state().since, new Date(w.clock.t).toISOString(), "so the first refusal is where it begins");
  // two calls at once: a send's keys free the hand while it waits for its line, the next call meets a dialog, and the
  // send's answer comes before that call's refusal — which is still the dialog's first meeting
  const x = dialogs(), sent = x.clock.t;
  x.pass(1000);
  const began = x.clock.t;
  x.pass(2000);
  x.note(x.clock.t);                                          // the next send's click met it…
  x.pass(2000);
  x.d.met("send", { ok: true }, sent);                        // …the first one's line came…
  x.pass(9000);
  x.d.met("send", metBy("Need more usage?"), began);          // …and then the refusal of the one that met it
  assert.deepEqual([x.told().length, x.d.state().names], [0, ["Need more usage?"]], "met once, whichever answer came first: no news");
  x.refused(stoodFor("Need more usage?"));                    // a call that began after it was said did not get rid of it
  assert.equal(x.told().length, 1);
});

test("a dialog the drive closes and the app raises again is one dialog: found gone and back within the quarter of an hour, it is told at its second refusal and once only; back after that, it is another", async () => {
  const t = dialogs();
  t.refused(metBy("Need more usage?"));
  t.gone();                                                   // the next call closed it, and went on
  t.pass(QUARTER - 2000);
  t.refused(metBy("Need more usage?"));                       // …and the app raised it again
  assert.deepEqual(t.told().map((n) => n.source_id), [`dialog-${AT + 1000}`], "its second refusal: a person is told, by when it first stood");
  await t.landed();
  for (let i = 0; i < 5; i++) { t.gone(); t.pass(60000); t.refused(metBy("Need more usage?")); }
  await t.landed();
  assert.deepEqual([t.told().length, t.read()], [1, []], "closed and raised five more times: one row, unread all along");
  assert.equal(t.d.state().since, "2026-12-28T10:00:01.000Z");
  t.gone();
  t.call("list", UNREAD, true);                               // met again by a call that names none: not gone either
  t.pass(QUARTER);
  assert.deepEqual([t.d.state().names, t.read()], [["Need more usage?"], []]);
  t.gone();
  t.pass(QUARTER);
  t.refused(metBy("Need more usage?"));                       // gone a quarter of an hour, and then met: another dialog
  assert.deepEqual([t.told().length, t.read()], [1, [READ]], "the first one's row is read, and one refusal of the new one is no news");
  assert.equal(t.d.state().since, new Date(t.clock.t).toISOString());
});

test("the notice says what the refusal that told it named — several in the plural, one with no name without one — and health what the last refusal named", async () => {
  const t = dialogs();
  t.refused(metBy("Need more usage?"));
  t.refused(stoodFor("Need more usage?", "Low disk space"));
  const both = t.told()[0];
  assert.deepEqual([both.title, both.title_en], [`חלונות קופצים «\u200eNeed more usage?\u200e», «\u200eLow disk space\u200e» עומדים מעל «${TILE}»`,
                                                 `The dialogs "Need more usage?", "Low disk space" stand over "${TILE_EN}"`]);
  assert.match(both.body, /^כל עוד הם שם, /);
  assert.match(both.body_en, /^While they are there, /);
  await t.landed();
  t.refused(stoodFor("Low disk space"));
  assert.deepEqual([t.d.state().names, t.told().length], [["Low disk space"], 1], "the same dialog: health follows the names, the notice is one");
  const u = dialogs();
  u.refused(metBy(""));
  u.refused(metBy(""));
  const n = u.told()[0];
  assert.deepEqual([n.title, n.title_en, n.body, u.d.state().names], [`חלון קופץ עומד מעל «${TILE}»`, `A dialog stands over "${TILE_EN}"`, BODY, []]);
  assert.match(errorOf(u.d.state()), /^a dialog stands over the app: /);
});

test("a conversation that started ends it, though no call's look emptied the drive's note — by when its call began: a start from before the dialog was met ends nothing", async () => {
  const t = dialogs();
  t.refused(metBy("Low disk space"));
  t.refused(stoodFor("Low disk space"));
  await t.landed();
  // a person closed it; the calls that follow had no time to ask the tree, so the note keeps its time
  t.call("send", { ok: true });
  assert.ok(t.d.state(), "a message into a conversation that was open is no start");
  t.call("new", { ok: false, code: "busy", error: "the app is busy" });
  assert.ok(t.d.state(), "nor is a start refused for another reason");
  t.d.met("new", { ok: true, id: "s0" }, AT);                 // a start that began before the dialog came up answers only now
  assert.ok(t.d.state(), "nor a start that began before the dialog was met: its keys were done by then");
  t.pass(QUARTER);
  assert.deepEqual([t.d.state().names, t.read()], [["Low disk space"], []]);
  t.call("new", { ok: true, id: "s1" });
  assert.equal(t.d.state(), null);
  t.d.met("new", { ok: true, id: "s2" }, AT);                 // …and another that began before it answers after this one
  assert.equal(t.d.state(), null, "the later beginning stands: an older start's answer moves nothing back");
  t.pass(QUARTER);
  t.d.state();
  assert.deepEqual(t.read(), [READ], "gone since that start, a quarter of an hour: over");
  t.refused(metBy("Low disk space"));
  assert.deepEqual(t.d.state().names, ["Low disk space"], "and a dialog met after that stands again");
});

test("a board that refused the notice, or gave it no id, is asked again a minute later, by health's look alone — the same row, one asking at a time; a dialog over while the board was asked is read as soon as its row is known", async () => {
  let open;
  const t = dialogs(["refuse", "no id", new Promise((r) => { open = r; })]);
  const failed = (why) => `[bina-claude] the notice of the dialog over the app («Low disk space») failed (${why}); the board is asked again in a minute`;
  t.refused(metBy("Low disk space"));
  t.refused(stoodFor("Low disk space"));
  await t.landed();
  assert.equal(t.logs.at(-1), failed("notifications answered 503"));
  t.refused(stoodFor("Low disk space"));                      // a call refused within the minute asks the board nothing
  t.pass(58000);
  t.d.state();
  assert.equal(t.told().length, 1, "left alone for a minute");
  t.pass(1000);
  t.d.state();                                                // the DGO went quiet: no call is refused, and health's look asks
  await t.landed();
  assert.deepEqual([t.told().length, t.logs.at(-1)], [2, failed("the board gave the notice no id")]);
  t.pass(60000);
  t.d.state();                                                // asked a third time: the board holds its answer…
  t.refused(stoodFor("Low disk space"));                      // …a call refused meanwhile asks it no second time…
  assert.equal(t.told().length, 3);
  t.gone();                                                   // …and the dialog is gone, and stays so
  t.pass(QUARTER);
  assert.deepEqual([t.d.state(), t.read()], [null, []], "over, and no row is known yet");
  open();
  await t.landed();
  assert.deepEqual([t.told().map((n) => n.source_id), t.read()], [Array(3).fill(`dialog-${AT + 1000}`), [READ]]);
});

test("a notice the board took, whose answer was lost: asked again it is the same row, though a call found the dialog gone by then — and the row is read once it is over", async () => {
  const t = dialogs(["lost"]);
  t.refused(metBy("Low disk space"));
  t.refused(stoodFor("Low disk space"));                      // the board takes the notice, and its answer never comes
  await t.landed();
  t.gone();                                                   // no call is refused under it again
  t.pass(60000);
  t.d.state();
  await t.landed();
  assert.deepEqual(t.told().map((n) => n.source_id), Array(2).fill(`dialog-${AT + 1000}`), "asked again: the same row");
  t.pass(QUARTER);
  t.d.state();
  assert.deepEqual(t.read(), [READ]);
});

test("a row the board would not read is asked again a minute later, by an adapter that started again too; one the board no longer has is let go", async () => {
  const t = dialogs([], ["refuse", "refuse", "none"]);
  t.refused(metBy("Low disk space"));
  t.refused(stoodFor("Low disk space"));
  await t.landed();
  t.gone();
  t.pass(QUARTER);
  t.d.state();                                                // over: the board is asked to read its row, and refuses
  await t.landed();
  assert.equal(t.logs.at(-1), "[bina-claude] notice 7, of a dialog that is over, was not read on the board (notifications answered 503); the board is asked again in a minute");
  t.pass(59000);
  t.d.state();
  assert.equal(t.read().length, 1, "not before the minute is over");
  t.pass(1000);
  t.d.state();
  await t.landed();
  assert.equal(t.read().length, 2, "refused again");
  t.start();                                                  // the adapter starts again: the row to read was kept
  t.call("list", { ok: true });                               // an answer of the drive is a look too
  await t.landed();
  assert.equal(t.read().length, 3, "asked by an adapter that did not see the dialog — and the board no longer has the row");
  t.pass(3600000);
  t.d.state();
  t.start().d.state();
  assert.deepEqual(t.read(), Array(3).fill(READ), "let go: asked no more, by this adapter or the next");
});

test("an adapter that starts again keeps what is said: the dialog, its last names and its row — told once, and read by an adapter that did not post it — and that a conversation started since", async () => {
  const t = dialogs();
  t.refused(metBy("Need more usage?"));
  t.refused(stoodFor("Need more usage?"));
  await t.landed();
  t.refused(stoodFor("Low disk space"));                      // the last refusal names another
  const was = t.d.state();
  assert.deepEqual(was.names, ["Low disk space"]);
  t.start();
  assert.deepEqual(t.d.state(), was, "what is said was kept");
  t.refused(stoodFor("Low disk space"));
  await t.landed();
  assert.equal(t.told().length, 1, "not told twice");
  t.gone();
  t.start();                                                  // that it was found gone, and when, is kept too
  t.pass(QUARTER - 1000);
  assert.deepEqual([t.d.state(), t.read()], [null, []]);
  t.pass(1000);
  t.d.state();
  assert.deepEqual(t.read(), [READ], "its row is read by an adapter that did not post it");
  const s = dialogs();
  s.note(s.clock.t - 60000);
  s.call("new", { ok: true, id: "s1" });                      // a conversation started, and the note keeps its time
  assert.equal(s.start().d.state(), null, "an adapter that starts again does not say a dialog stands");
  const u = dialogs();
  u.refused(metBy("Low disk space"));                         // one refusal, and the adapter starts again
  u.start();
  u.refused(stoodFor("Low disk space"));
  assert.deepEqual(u.told().map((n) => n.source_id), [`dialog-${AT + 1000}`], "the second refusal tells, by when the first one was");
  await u.landed();
  u.start();
  u.refused(stoodFor("Low disk space"));
  assert.equal(u.told().length, 1, "its row was kept as soon as the board gave it");
  const v = dialogs(["refuse"]);
  v.refused(metBy("Low disk space"));
  v.refused(stoodFor("Low disk space"));                      // the board refuses, and the adapter starts again
  await v.landed();
  v.start().d.state();
  assert.equal(v.told().length, 2, "the row the board still owes is asked by the adapter that started again");
  const w = dialogs(["lost"]);
  w.refused(metBy("Low disk space"));
  w.pass(QUARTER);
  w.d.state();                                                // told by the clock: the board takes the notice, and its answer never comes
  await w.landed();
  w.start();                                                  // the adapter starts again…
  w.gone();                                                   // …and the first it hears is a call that found the dialog gone
  await w.landed();
  assert.equal(w.told().length, 2, "that a person was to be told was kept: the board is asked for the row it took");
  w.pass(QUARTER);
  w.d.state();
  assert.deepEqual(w.read(), [READ], "and that row is read once the dialog is over");
  // a state that cannot be read, or holds names that are no list or a time no date can hold, says nothing and breaks
  // nothing: health is the note alone
  const bare = { names: [], seen: "2026-12-28T10:00:03.000Z" };
  for (const kept of ["{", JSON.stringify({ said: { names: "Low disk space", since: AT, notice: null } }),
                      JSON.stringify({ said: { names: ["Low disk space"], since: 1e20, notice: null } })]) {
    fs.writeFileSync(u.stateFile, kept);
    assert.deepEqual(u.start().d.state(), bare, kept);
  }
  fs.writeFileSync(u.stateFile, JSON.stringify({ said: { names: ["Low disk space"], since: AT, asked: true } }));
  u.start().d.state();
  assert.deepEqual(u.told().at(-1).source_id, `dialog-${AT}`, "and one kept with no row is one the board still owes");
});

// ── the door itself ──────────────────────────────────────────────────────────────────────────────────────────────────
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "d".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// waited for as long as a loaded machine needs, and no longer than the thing takes; what it says is read when it fails
const until = async (ok, what) => { for (let i = 0; i < 6000 && !ok(); i++) await sleep(50); assert.ok(ok(), what()); };

const FAKE_DOCKER = `#!/bin/sh
verb=
for a in "$@"; do
  case "$a" in *memory.current*) printf '2097152000\\n6442450944\\n'; exit 0;; new) verb=new;; esac
done
if [ "$verb" = new ]; then
  cat > /dev/null
  cp "$FAKE_ROOT/note.json" "$FAKE_ROOT/desk/.bina-claude-drive.dialog"
  cat "$FAKE_ROOT/answer.json"
else
  echo '{"ok": true, "dead": [], "ended": [], "refused": [], "session": true}'
fi
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

/** The door on a fake app home. `kept`: what the adapter that ran before it left in the state folder; the board has
 *  every row but number 5. */
async function adapter(kept) {
  const root = tmp(), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const cat = path.join(desk, ".claude", "cache", "model-catalog"), logs = path.join(desk, ".config", "Claude", "logs");
  for (const d of [state, bin, cat, logs, path.join(desk, ".config/Claude/claude-code-sessions/x/y"), path.join(desk, ".claude", "sessions"),
                   path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [{ id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }] } } }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(state, "dialog.json"), JSON.stringify(kept));
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  fs.writeFileSync(path.join(desk, ".config", "Claude", "Cookies"), "SQLite format 3\0 .claude.ai sessionKey v10…");
  fs.writeFileSync(path.join(logs, "main.log"), "2026-12-28 10:00:00 [info] Starting app {\n");
  const sent = [];
  const board = http.createServer((req, res) => {
    let body = "";
    req.on("data", (d) => { body += d; });
    req.on("end", () => {
      sent.push({ path: req.url, ...JSON.parse(body || "{}") });
      const none = req.url === "/api/notifications/5/read";
      res.writeHead(none ? 404 : 200, { "content-type": "application/json" });
      res.end(JSON.stringify(none ? { error: "not_found" } : req.url === "/api/notifications" ? { id: 7, created: true } : {}));
    });
  });
  await new Promise((r) => board.listen(0, "127.0.0.1", r));
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO),
    NOTIFICATIONS_URL: `http://127.0.0.1:${board.address().port}`, DEPLOYMENT_NAME: OFFICE,
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_WINDOWS: "0", BINA_CLAUDE_LINE_EVERY_MS: "100" } });
  let err = "", up = false, n = 0;
  child.stderr.on("data", (d) => { err += d; });
  const stop = () => { child.kill("SIGKILL"); board.closeAllConnections(); board.close(); };
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 6000 && !up; i++) { try { await fetch(`${base}/v1/health`); up = true; } catch { await sleep(50); } }
  if (!up) { stop(); assert.fail(`the door did not come up in five minutes: ${err}`); }
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } })
      .catch((e) => assert.fail(`${p} was not answered (${(e.cause || e).message}): ${err}`));
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  return {
    sent, stop, log: () => err, health: async () => (await call("/v1/health")).json,
    kept: () => JSON.parse(fs.readFileSync(path.join(state, "dialog.json"), "utf8")),
    // one start. `note`: what the drive's call leaves in its note — "met" a dialog now, "gone" none, "kept" as the
    // call before left it; `refusal`: the drive's answer, or none: the conversation starts
    start: (note, refusal) => {
      if (note !== "kept") fs.writeFileSync(path.join(root, "note.json"), JSON.stringify(note === "met" ? { at: Date.now() / 1000 } : {}));
      fs.writeFileSync(path.join(root, "answer.json"),
                       JSON.stringify(refusal || { ok: true, id: `local_${String(n++).padStart(8, "0")}-0000-4000-8000-000000000000` }) + "\n");
      return call("/v1/sessions", { text: "היי" });
    },
  };
}

test("the door: rows the adapter before it kept to read are read, and one the board no longer has is let go; calls refused under a dialog keep the drive's answer, health names the dialog, what is said is kept in the state folder, the board is told at the second refusal, and a conversation that starts ends it", async () => {
  const a = await adapter({ unread: [5, 6] });
  try {
    assert.equal((await a.health()).ok, true, "nothing stands over it yet");
    await until(() => a.kept().unread.length === 0, () => `the rows kept to read were not let go: ${JSON.stringify(a.kept())}${a.log()}`);
    // (each once in the list: an answer a loaded machine held past the door's ten seconds is asked again)
    assert.deepEqual([...new Set(a.sent.map((n) => n.path).filter((p) => p.endsWith("/read")))], ["/api/notifications/5/read", "/api/notifications/6/read"],
                     "the board's 404 is a row to let go, not a refusal: the next one is read after it");
    const before = await a.start("gone");
    assert.equal(before.status, 201, JSON.stringify(before.json) + a.log());
    const first = await a.start("met", metBy("Need more usage?"));
    assert.equal(first.json.code, "not-sent", JSON.stringify(first.json) + a.log());
    let h = await a.health();
    assert.deepEqual([h.ok, h.code, h.dialog.names], [false, "dialog", ["Need more usage?"]], "an app a dialog stands over is no door, whatever started before it");
    assert.equal(h.error, `a dialog stands over the app («Need more usage?»): a call last met it ${h.dialog.seen}, ${TAIL}`);
    assert.deepEqual([a.kept().said.names, a.kept().said.notice], [["Need more usage?"], null], "kept where an adapter that starts again reads it");
    const told = () => a.sent.find((n) => String(n.source_id).startsWith("dialog-"));
    assert.equal(told(), undefined, "one refusal is no news");
    const again = await a.start("met", stoodFor("Need more usage?"));
    assert.deepEqual([again.status, again.json.code], [409, "locked"], "the drive's own code, which the line asks again on");
    await until(told, () => `the board was not told${a.log()}`);
    assert.deepEqual([told().path, told().source, told().level, told().link], ["/api/notifications", APP_ID, "error", `/#/m/${APP_ID}`]);
    assert.deepEqual([told().title, told().body], [`חלון קופץ «\u200eNeed more usage?\u200e» עומד מעל «${TILE}»`, BODY],
                     "by the tile a person already has, and the DGO it is in");
    await until(() => a.kept().said.notice === 7, () => `the row the board gave was not kept${a.log()}`);
    // a person closed it, and the next start had no time for the look: the note keeps its time, the conversation starts
    const after = await a.start("kept");
    assert.equal(after.status, 201, JSON.stringify(after.json) + a.log());
    h = await a.health();
    assert.deepEqual([h.ok, h.code, h.dialog], [true, undefined, undefined], JSON.stringify(h.error));
    assert.ok(a.kept().said.gone >= a.kept().said.since, "gone since that start — over, and its row read, only once it stays so");
  } finally {
    a.stop();
  }
});
