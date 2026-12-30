// DGO-1731 / DGO-3645: a session's model set through the door is that session's own. The harness's selectModel also
// saves the selection as the office's DEFAULT model — in memory and in the profile's layer, under its writer lock
// `<profile>/package.json.lock`, which it waits 2 s for and then gives up. The door holds that lock across a session's
// selection, so the harness saves nothing, and says what the harness's catalog names after (never the file).
// The functions are read out of server.mjs itself (the server listens on import), so this tests the code that
// runs, not a copy. Run: node test_model_default.mjs   (exit 1 on a failed check; G72 runs it).
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { startLevel } from "./model-facts.mjs";
const here = path.dirname(fileURLToPath(import.meta.url));
const src = readFileSync(path.join(here, "server.mjs"), "utf8");
const fn = (name) => new RegExp(`(?:async )?function ${name}\\([\\s\\S]*?\\n}\\n`).exec(src)?.[0];
const line = (name) => new RegExp(`(?:const|let) ${name} = [^\\n]*\\n`).exec(src)?.[0];
const cls = (name) => new RegExp(`class ${name} [\\s\\S]*?\\n}\\n`).exec(src)?.[0];
const FNS = ["lockHolderGone", "takeOverGoneLock", "takeHarnessLock", "releaseHarnessLock", "harnessDefault",
  "putDefaultBack", "guardDefault", "namesModel", "inModelTurn", "selectSessionModel", "selectSessionModelSoon", "selectOne", "levelOfDefault", "levelAtStart"];
const LINES = ["OFFICE", "sleep", "HARNESS_LOCK", "MODEL_HOLD_MS", "LOCK_WAIT_MS", "LATE_SAVE_MS", "ASKED_SAVE_MS", "GUARD_MS",
  "modelTurn", "modelLine", "modelWatch", "turnsOf"];
for (const n of FNS) if (!fn(n)) { console.error(`FAIL could not find ${n} in server.mjs`); process.exit(1); }
for (const n of LINES) if (!line(n)) { console.error(`FAIL could not find ${n} in server.mjs`); process.exit(1); }
if (!cls("Fail")) { console.error("FAIL could not find class Fail in server.mjs"); process.exit(1); }
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
check(/^const MODEL_HOLD_MS = 3500;$/m.test(src), true, "the door holds the lock 3.5 s after the harness answers (its writer waits 2 s)");
check(/^const LATE_SAVE_MS = 1000;$/m.test(src), true, "…and reads the default 1 s after it lets go (the harness retries every 200 ms at most)");
check(/^const GUARD_MS = 10000;$/m.test(src), true, "…and watches it 10 s more behind its answer");
// the times scaled down for the test: the fake harness waits 200 ms for its lock; the door holds 400 ms, waits 300 ms
const HOLD = 400, WAIT = 300, LATE = 300, ASKED = 600, GUARD = 1200, HARNESS_WAIT = 200;
const SCALE = { MODEL_HOLD_MS: HOLD, LOCK_WAIT_MS: WAIT, LATE_SAVE_MS: LATE, ASKED_SAVE_MS: ASKED, GUARD_MS: GUARD };
const scaled = LINES.map((n) => (n in SCALE ? `const ${n} = ${SCALE[n]};\n` : line(n))).join("");
// eslint-disable-next-line no-new-func
const { selectSessionModel, selectSessionModelSoon, turnsOf, HARNESS_LOCK, idle, levelOfDefault, levelAtStart } = new Function(
  "readFileSync", "writeFileSync", "rmSync", "process", "createHash", "startLevel",
  `${cls("Fail")}${scaled}${FNS.map(fn).join("\n")}
return { selectSessionModel, selectSessionModelSoon, turnsOf, HARNESS_LOCK, idle: () => modelTurn, levelOfDefault, levelAtStart };`,
)(readFileSync, writeFileSync, rmSync, process, createHash, startLevel);

// live processes that are not this one, as in the container: the harness (its lock carries its pid) and another writer
const alive = () => spawn("sleep", ["120"], { stdio: "ignore" });
const harnessProc = alive(), writerProc = alive();
const HPID = harnessProc.pid, WPID = writerProc.pid;
const claimOf = (lock, record) => `${lock}.takeover-${createHash("sha256").update(record).digest("hex").slice(0, 16)}`;

// ── a fake harness that does what harness 0.2.2 does (read off its code and measured, DGO-3645) ─────────────────────
// `session/selectModel` selects and answers at once; in the background its config editor saves the selection as the
// default: `withFileLock(<profile>/package.json)` — a `wx` lock holding the writer's pid, a lock whose holder exited
// taken over under its record's claim file (dsh-atomic-write `takeOverExitedLock`), given up after `waitMs` — and only
// INSIDE it the default changes. `session/modelCatalog` answers the default it holds. `startMs`: how long its save
// waits before it asks for the lock (its hmr queue busy, say), for its first selection only; `backMs`, the same for
// a put-back session's save.
// `createFails`: how many sessions it refuses to open first. Every call's timeout is kept (`ms`).
const DS = { provider: "deepseek-official", model: "deepseek-flash" };
const GLM = { provider: "glm", model: "glm-5.4" };
function harnessTakeOver(lock) {
  const read = () => { try { return readFileSync(lock, "utf8"); } catch { return undefined; } };
  const exited = (r) => {
    if (!/^\d+\n$/.test(r || "")) return false;
    const pid = Number(r.trim());
    if (pid === HPID) return false;
    try { process.kill(pid, 0); return false; } catch (e) { return e.code === "ESRCH"; }
  };
  const record = read();
  if (!exited(record)) return false;
  const claim = claimOf(lock, record);
  try { writeFileSync(claim, `${HPID}\n`, { flag: "wx" }); } catch { return false; }
  try {
    if (read() !== record || !exited(record)) return false;
    rmSync(lock, { force: true });
    return true;
  } finally { rmSync(claim, { force: true }); }
}
function fakeHarness({ def = DS, startMs = 0, backMs = 0, fail = "", catalog = true, createFails = 0, groups = [] } = {}) {
  const h = { def: { ...def }, selected: [], at: [], saved: [], refused: [], saving: [], catalog, created: [], archived: [], ms: {}, creates: 0 };
  async function withLock(op) {
    const lock = HARNESS_LOCK();
    for (let until = Date.now() + HARNESS_WAIT; ;) {
      try { writeFileSync(lock, `${HPID}\n`, { flag: "wx" }); break; } catch (e) { if (e.code !== "EEXIST") throw e; }
      if (harnessTakeOver(lock)) continue;
      if (Date.now() >= until) throw new Error(`atomic-write: timed out waiting for the writer lock at ${lock}`);
      await sleep(20);
    }
    try { return op(); } finally { rmSync(lock, { force: true }); }
  }
  h.call = async (method, args, ms) => {
    (h.ms[method] ||= []).push(ms);
    if (method === "session/modelCatalog") {
      if (!h.catalog) throw new Error("the catalog is not answering");
      return { default: { ...h.def }, groups };
    }
    if (method === "session/create") {
      if (h.creates++ < createFails) throw new Error("the harness opened no session");
      h.created.push(args.request.cwd);
      return { sessionId: `session-back-${h.created.length}` };
    }
    if (method === "session/rename") return {};
    if (method === "workspace/archiveSession") { h.archived.push(args.request.sessionId); return { archivedSessionIds: h.archived }; }
    if (method !== "session/selectModel") throw new Error(`unexpected ${method}`);
    const r = args.request;
    if (fail === "refuse") throw new Error("404 no such session");
    const sel = { provider: r.provider, model: r.model, ...(r.reasoningEffort ? { reasoningEffort: r.reasoningEffort } : {}) };
    h.selected.push(`${r.sessionId}:${sel.provider}/${sel.model}`);
    h.at.push(Date.now());
    const wait = r.sessionId.startsWith("session-back-") ? backMs : h.selected.length === 1 ? startMs : 0;
    h.saving.push((async () => {
      await sleep(wait);
      try { await withLock(() => { h.def = sel; }); h.saved.push(`${sel.provider}/${sel.model}`); }
      catch (e) { h.refused.push(e.message); }
    })());
    if (fail === "after") throw new Error("selectModel timed out");
    return { selected: sel };
  };
  h.settled = () => Promise.all(h.saving);
  return h;
}

const home = mkdtempSync(path.join(os.tmpdir(), "model-default-"));
const wasHome = process.env.DSH_HOME, wasProfile = process.env.DSH_PROFILE;
process.env.DSH_HOME = home; delete process.env.DSH_PROFILE;       // the profile «bina», as the image runs it
const profile = path.join(home, "profiles", "bina");
mkdirSync(profile, { recursive: true });
const lock = path.join(profile, "package.json.lock");
const ask = (h, b, id = "session-x") => selectSessionModel(h.call, id, { ...GLM, ...b });
const caught = async (p) => { try { await p; return null; } catch (e) { return e; } };
try {
  check([Number.isInteger(HPID), Number.isInteger(WPID), HPID !== process.pid], [true, true, true], "the harness and another writer run as processes of their own");
  check(HARNESS_LOCK(), lock, "the lock is the harness's own: <DSH_HOME>/profiles/<profile>/package.json.lock");

  // THE HP's CASE of 2026-12-18 (msg 5744, and the item's repro at 00:33Z): `--set glm/glm-5.4` on one session moved
  // the office's default from deepseek-flash, though the door said «restored»
  let h = fakeHarness();
  let r = await ask(h, {});
  await h.settled();
  check([r.default, r.office_default], ["kept", { ...DS, effort: null }], "a session set to glm-5.4 → kept, and the answer names the harness's default");
  check(h.def, DS, "…the harness's default (what a new session starts on) never moved");
  check([h.selected, h.saved], [["session-x:glm/glm-5.4"], []], "…the session WAS selected, and the harness saved nothing");
  check(/timed out waiting for the writer lock at .*package\.json\.lock/.test(h.refused[0] || ""), true, "…because its save found the door's lock and gave up");
  check(existsSync(lock), false, "…and the lock is given back");
  check([h.ms["session/selectModel"], [...new Set(h.ms["session/modelCatalog"])]], [[20000], [10000]],
    "…and its calls under the lock end soon (the select 20 s, a catalog read 10 s), never the RPC's 120 s");

  // THE DEFAULT'S OWN LEVEL (DGO-3921): none named → the DGO's, once, on the default itself; one a person chose stays
  const rated = [{ id: DS.provider, models: [{ id: DS.model, reasoning: { efforts: ["low", "high", "xhigh"].map((id) => ({ id })) } }] }];
  h = fakeHarness({ groups: rated });
  check([await levelOfDefault(h.call), h.def, h.archived], ["xhigh", { ...DS, reasoningEffort: "xhigh" }, ["session-back-1"]], "a default with no level gets «xhigh», and the session it was set on is archived");
  check([await levelOfDefault(h.call), h.created.length], ["", 1], "…once: the next start opens nothing");
  h = fakeHarness({ def: { ...DS, reasoningEffort: "low" }, groups: rated });
  check([await levelOfDefault(h.call), h.def.reasoningEffort, h.created.length], ["", "low", 0], "a level somebody chose stays");
  h = fakeHarness({ groups: [{ id: DS.provider, models: [{ id: DS.model }] }] }); check([await levelOfDefault(h.call), h.created.length], ["", 0], "a model that lists no level: nothing");
  h = fakeHarness({ groups: rated }); const moved = levelOfDefault((m, a, t) => h.call(m, a, t).then((v) => { if (m === "session/modelCatalog") h.def = { ...GLM }; return v; }));
  check([await moved, h.created.length], ["", 0], "a default that moved while it waited its turn is left as it is");
  h = fakeHarness({ groups: rated, catalog: false }); setTimeout(() => { h.catalog = true; }, 60);
  check([await levelAtStart(h.call, 20, 20), h.def.reasoningEffort], ["xhigh", "xhigh"], "an engine that comes up after the door is asked again");
  h = fakeHarness({ groups: rated, catalog: false }); check([await levelAtStart(h.call, 3, 5), h.ms["session/modelCatalog"].length], ["", 3], "…and not for ever");
  h = fakeHarness({ groups: rated, createFails: 9 }); check([await levelAtStart(h.call, 20, 5), h.creates, h.def.reasoningEffort], ["", 3, undefined], "no session to set it on: tried three times, said, nothing changed");
  h = fakeHarness({ groups: rated, createFails: 1 }); check([await levelAtStart(h.call, 20, 5), h.def.reasoningEffort], ["xhigh", "xhigh"], "…and one that opened the second time sets it");
  h = fakeHarness({ groups: rated }); let reads = 0;
  check([await levelAtStart((m, a, t) => (m === "session/modelCatalog" && ++reads === 2 ? Promise.reject(new Error("too slow")) : h.call(m, a, t)), 20, 5), h.def.reasoningEffort], ["xhigh", "xhigh"], "a second read that fails is asked again");
  h = fakeHarness({ groups: rated }); reads = 0;
  check([await levelAtStart((m, a, t) => (m === "session/modelCatalog" && ++reads === 1 ? Promise.resolve({ default: { ...DS }, groups: [] }) : h.call(m, a, t)), 20, 5), h.def.reasoningEffort], ["xhigh", "xhigh"], "a catalog that is not whole yet is asked again");
  h = fakeHarness({ groups: rated });
  check([await levelAtStart((m, a, t) => h.call(m, a, t).then((v) => { if (m === "session/create") h.def = { ...GLM, reasoningEffort: "low" }; return v; }), 20, 5), h.def.provider, h.def.reasoningEffort, h.archived.length], ["", GLM.provider, "low", 1], "somebody chose while the session opened: his choice stays");

  // `default: true`: the owner's explicit act — the harness saves it, said as asked
  h = fakeHarness();
  r = await ask(h, { default: true });
  check([r.default, r.why, r.office_default.model, h.def.model], ["changed", "asked", "glm-5.4", "glm-5.4"], "`default: true` → the selection is the office's default, said as asked");
  h = fakeHarness({ def: GLM });
  r = await ask(h, { default: true });
  check([r.default, h.def], ["kept", GLM], "`default: true` on the default's own model → kept");
  await h.settled();

  // asked, and the harness's save has not landed after the wait: unknown, never «kept»
  h = fakeHarness({ startMs: ASKED + 300 });
  r = await ask(h, { default: true });
  check([r.default, r.why], ["unknown", `asked, but after ${ASKED / 1000} s the default still names deepseek-official/deepseek-flash`],
    "asked, and the save had not landed → unknown, saying what the default names");
  await h.settled();

  // the selection is the default's own model: under the lock like any other
  h = fakeHarness({ def: GLM });
  r = await ask(h, {});
  await h.settled();
  check([r.default, h.def, h.saved], ["kept", GLM, []], "selecting the default's own model → kept, its save refused like any other");
  // …so a person's choice in the harness's own picker a moment before is never saved over
  h = fakeHarness({ def: GLM });
  const picked = { provider: "google-gemini", model: "gemini-3-pro" };
  const theirs = async (m, a, ms) => { if (m === "session/selectModel") h.def = { ...picked }; return h.call(m, a, ms); };
  r = await selectSessionModel(theirs, "session-x", { ...GLM });
  await h.settled();
  check([r.default, h.def, h.saved], ["changed", picked, []], "the default's own model, selected just after a person chose another → theirs stands");

  // the harness's save waited through the hold and takes the lock as it is let go: put back, said «restored»
  const office = [process.env.DSH_OFFICE_ROOT || "/workspace/office"];
  h = fakeHarness({ startMs: HOLD - 100 });
  r = await ask(h, {});
  await h.settled();
  check([r.default, /after the door let its settings go .*; put back \(on session-back-1, archived\)/.test(r.why || ""), (r.office_default || {}).model, h.def, h.created, h.archived],
    ["restored", true, "deepseek-flash", DS, office, ["session-back-1"]],
    "a save that waited through the hold lands as it is let go → the default put back on a session of its own, archived");
  check(h.selected, ["session-x:glm/glm-5.4", "session-back-1:deepseek-official/deepseek-flash"], "…the session itself stays on its own model");
  // …or starts after the hold (its queue was busy)
  h = fakeHarness({ startMs: HOLD + 100 });
  r = await ask(h, {});
  await h.settled();
  check([r.default, (r.office_default || {}).model, h.def, h.archived], ["restored", "deepseek-flash", DS, ["session-back-1"]],
    "a save that came after the hold → put back as well");
  const behindIt = () => idle();                  // the turn before it, its watch and all, is over
  // …and when no session can be opened to put it back on, said as it is, never «kept»
  h = fakeHarness({ startMs: HOLD - 100, createFails: 99 });
  r = await ask(h, {});
  await h.settled();
  check([r.default, /it could not be put back yet .* tried again behind this answer/.test(r.why || ""), h.def.model], ["changed", true, "glm-5.4"],
    "a late save with no session to put it back on → changed, saying so");
  await behindIt();
  check([h.creates, h.def.model], [3, "glm-5.4"], "…tried twice more behind the answer, and no more");
  // a put-back that could not be made at first is made by the watch behind the answer
  h = fakeHarness({ startMs: HOLD - 100, createFails: 1 });
  r = await ask(h, {});
  await behindIt();
  await h.settled();
  check([r.default, h.creates, h.def, h.archived], ["changed", 2, DS, ["session-back-1"]], "a put-back refused once → made behind the answer, the default back");
  // a save later still, past the read after the hold (the harness busy for seconds): «kept» was true when said, and
  // the watch behind the answer puts it back
  h = fakeHarness({ startMs: HOLD + LATE + 300 });
  r = await ask(h, {});
  check(r.default, "kept", "a save later than the read after the hold → the answer is «kept», as it was then…");
  await behindIt();
  await h.settled();
  check([h.def, h.archived], [DS, ["session-back-1"]], "…and the watch behind it puts the default back when the save lands");
  // a put-back whose own save is late is waited for — the next selection's lock never refuses it
  h = fakeHarness({ startMs: HOLD - 100, backMs: ASKED + 200 });
  const [late, after] = await Promise.all([ask(h, {}), ask(h, { provider: "glm-coding", model: "glm-5.3" }, "session-b")]);
  await behindIt();
  await h.settled();
  check([late.default, /the put-back on session-back-1 had not landed — watched behind this answer/.test(late.why || ""), after.default, h.def, h.archived],
    ["changed", true, "kept", DS, ["session-back-1"]],
    "a put-back whose save came late → said so, then waited for: it lands before the next selection holds the lock");

  // somebody else's choice meanwhile stands, and is named
  h = fakeHarness();
  const other = async (m, a) => { const v = await h.call(m, a); if (m === "session/selectModel") h.def = { provider: "google-gemini", model: "gemini-3-pro" }; return v; };
  r = await selectSessionModel(other, "session-x", { ...GLM });
  check([r.default, /names google-gemini\/gemini-3-pro, not this selection/.test(r.why || "")], ["changed", true], "somebody else chose meanwhile → changed, naming theirs");
  await h.settled();

  // the lock held by a live writer past the wait → 409, NOTHING selected (a selection without it would move the default)
  await idle();                                   // the turn before it, its watch and all, is over: times from here
  writeFileSync(lock, `${WPID}\n`);
  h = fakeHarness();
  const t0 = Date.now();
  let threw = await caught(ask(h, {}));
  check([threw && threw.status, threw && threw.code, h.selected], [409, "model/settings-busy", []], "the harness's lock held by a live writer → 409, nothing selected");
  check(Date.now() - t0 < WAIT + 400, true, "…within the wait");
  check(readFileSync(lock, "utf8"), `${WPID}\n`, "…and the writer's lock is left as it was");
  rmSync(lock);

  // a lock with the door's own pid is an earlier life's (a restart hands the pids out again): taken over
  writeFileSync(lock, `${process.pid}\n`);
  h = fakeHarness();
  r = await ask(h, {});
  await h.settled();
  check([r.default, h.selected.length, h.def, existsSync(lock)], ["kept", 1, DS, false], "a lock with the door's own pid (an earlier life's) → taken over, kept, given back");

  // a lock whose writer exited is taken over, as the harness does
  writeFileSync(lock, "2147483646\n");
  h = fakeHarness();
  r = await ask(h, {});
  await h.settled();
  check([r.default, h.selected.length, existsSync(lock)], ["kept", 1, false], "a dead writer's lock → taken over, selected, kept, given back");

  // …but not while another contender holds its claim (the harness taking it over): the door waits, as the harness does
  writeFileSync(lock, "2147483646\n");
  writeFileSync(claimOf(lock, "2147483646\n"), `${HPID}\n`);
  h = fakeHarness();
  threw = await caught(ask(h, {}));
  check([threw && threw.status, h.selected, readFileSync(lock, "utf8")], [409, [], "2147483646\n"],
    "a dead writer's lock under the harness's takeover claim → never removed by the door, nothing selected");
  rmSync(claimOf(lock, "2147483646\n"));
  r = await ask(h, {});
  await h.settled();
  check([r.default, existsSync(lock), existsSync(claimOf(lock, "2147483646\n"))], ["kept", false, false], "…the claim gone, it is taken over, and no claim is left");

  // the harness refuses the selection: its error, the lock given back, and the next one runs
  h = fakeHarness({ fail: "refuse" });
  threw = await caught(ask(h, {}));
  check([threw && threw.message, existsSync(lock)], ["404 no such session", false], "a refused selection answers the harness's error, the lock given back");
  h = fakeHarness();
  r = await ask(h, {});
  check(r.default, "kept", "…and the next selection runs");

  // the harness selected and THEN failed (a timeout): the lock is held through its save all the same
  h = fakeHarness({ fail: "after" });
  threw = await caught(ask(h, {}));
  await h.settled();
  check([threw && threw.message, h.def, h.saved], ["selectModel timed out", DS, []], "a selection that failed after selecting → the error, and the default never saved");

  // two overlapping selections (lanes setting two sessions at once): one at a time, both kept
  h = fakeHarness();
  const [a, b] = await Promise.all([ask(h, {}, "session-a"), ask(h, { provider: "glm-coding", model: "glm-5.3" }, "session-b")]);
  await h.settled();
  check([a.default, b.default, h.def, h.saved], ["kept", "kept", DS, []], "two overlapping selections → both kept, the office's default never moved");

  // …and the second does not wait the first one's watch out (DGO-4632): its hold and its read, and it goes on
  await idle();
  h = fakeHarness();
  await Promise.all(["a", "b", "c", "d"].map((x, i) => ask(h, { provider: "glm-coding", model: `glm-${i}` }, `session-${x}`)));
  const lastAnswer = Date.now(), gaps = h.at.slice(1).map((t1, i) => t1 - h.at[i]);
  check([gaps.length >= 3, gaps.every((g) => g < HOLD + GUARD), h.at[1] - h.at[0] >= HOLD], [true, true, true], `four conversations' models at once → each waits a hold, and no watch (${gaps.join(", ")} ms)`);
  await idle(); await h.settled();
  check([h.def, Date.now() - lastAnswer >= GUARD - 100], [DS, true], "…the default is where it was, and it is watched whole behind the last of them");

  // what the first one's watch still waited for goes to the second: the first's save lands somewhere in the second's turn
  for (const [ms, where] of [[HOLD + LATE + HOLD + 100, "as the second lets go"], [2 * (HOLD + LATE) + 500, "behind the second's answer"]]) {
    h = fakeHarness({ startMs: ms });
    const [w1] = await Promise.all([ask(h, {}, "session-a"), ask(h, { provider: "glm-coding", model: "glm-5.3" }, "session-b")]);
    await idle(); await h.settled();
    check([w1.default, h.saved[0], h.def, h.archived], ["kept", "glm/glm-5.4", DS, ["session-back-1"]], `a save of the first that lands ${where} → the default put back`);
  }
  // …also when the catalog could not be read before the second's selection: what the first knew is what is put back
  h = fakeHarness({ startMs: HOLD + LATE + HOLD + 100 });
  const blind = async (m, a, ms) => {
    if (m === "session/selectModel" && a.request.sessionId === "session-b") h.catalog = true;
    const v = await h.call(m, a, ms);
    if (m === "session/modelCatalog" && h.selected.length === 1 && h.answered) h.catalog = false;
    return v;
  };
  const first = selectSessionModel(blind, "session-a", { ...GLM }).then((v) => { h.answered = true; return v; });
  await Promise.all([first, selectSessionModel(blind, "session-b", { provider: "glm-coding", model: "glm-5.3" })]);
  h.catalog = true; await idle(); await h.settled();
  check([h.saved[0], h.def], ["glm/glm-5.4", DS], "…and when the catalog did not answer before the second");
  // …also when the second was refused
  h = fakeHarness({ startMs: HOLD + LATE + HOLD + 200 });
  const refusing = async (m, a, ms) => { if (m === "session/selectModel" && a.request.sessionId === "session-b") throw new Error("404 no such session"); return h.call(m, a, ms); };
  const pair = await Promise.all([selectSessionModel(refusing, "session-a", { ...GLM }), caught(selectSessionModel(refusing, "session-b", { provider: "glm-coding", model: "glm-5.3" }))]);
  await idle(); await h.settled();
  check([pair[0].default, pair[1]?.message, h.saved[0], h.def], ["kept", "404 no such session", "glm/glm-5.4", DS], "…and when the second was refused");
  // the office's own model does wait the watch out: a late save would undo it
  h = fakeHarness({ startMs: HOLD + LATE + 300 });
  const [, chosen] = await Promise.all([ask(h, {}, "session-a"), ask(h, { provider: "google-gemini", model: "gemini-3-pro", default: true }, "session-b")]);
  await idle(); await h.settled();
  check([chosen.default, h.def.model, h.archived], ["changed", "gemini-3-pro", ["session-back-1"]], "a choice of the office's default waits for the watch before it, and stands");

  // the catalog does not answer → unknown, never «kept» for what was not read
  h = fakeHarness({ catalog: false });
  r = await ask(h, {});
  await h.settled();
  check([r.default, /could not be read after/.test(r.why || ""), h.def], ["unknown", true, DS], "the catalog unread → unknown, saying why (and still nothing saved)");

  // Azaria's screen (ui.mjs): answered as soon as the harness has selected; the hold goes on behind, and the next
  // selection waits for it
  await idle();
  h = fakeHarness();
  let t = Date.now();
  r = await selectSessionModelSoon(h.call, "session-s", { ...GLM });
  check([r, Date.now() - t < HOLD / 2, existsSync(lock)], [null, true, true], "the screen's selection → answered at once, the lock still held behind it");
  const next = await ask(h, { provider: "glm-coding", model: "glm-5.3" }, "session-t");
  await h.settled();
  check([next.default, h.at[1] - h.at[0] >= HOLD, h.def, h.saved, existsSync(lock)], ["kept", true, DS, [], false],
    "…the next selection waits out its hold; the default never moved, and the lock is given back");
  await idle();
  h = fakeHarness({ fail: "refuse" });
  t = Date.now();
  threw = await caught(selectSessionModelSoon(h.call, "session-s", { ...GLM }));
  check([threw && threw.message, Date.now() - t < HOLD / 2], ["404 no such session", true], "the screen's refused selection → the harness's error, at once");
  // the screen's answer is gone by the time a late save lands: the door puts the default back all the same
  h = fakeHarness({ startMs: HOLD - 100 });
  r = await selectSessionModelSoon(h.call, "session-s", { ...GLM });
  await idle();                                   // waits for it, behind
  await h.settled();
  check([r, h.def, h.archived], [null, DS, ["session-back-1"]], "the screen's selection whose save came late → put back behind the answer");
  await ask(fakeHarness({ def: GLM }), {});          // waits for the refused one's hold, behind
  writeFileSync(lock, `${WPID}\n`);
  h = fakeHarness();
  threw = await caught(selectSessionModelSoon(h.call, "session-s", { ...GLM }));
  check([threw && threw.status, h.selected], [409, []], "the screen's selection with the lock busy → 409, nothing selected");
  rmSync(lock);

  // the profile is the one the harness runs (DSH_PROFILE), not «bina» always
  process.env.DSH_PROFILE = "other";
  mkdirSync(path.join(home, "profiles", "other"), { recursive: true });
  check(HARNESS_LOCK(), path.join(home, "profiles", "other", "package.json.lock"), "DSH_PROFILE=other → that profile's lock");
} finally {
  if (wasHome === undefined) delete process.env.DSH_HOME; else process.env.DSH_HOME = wasHome;
  if (wasProfile === undefined) delete process.env.DSH_PROFILE; else process.env.DSH_PROFILE = wasProfile;
  rmSync(home, { recursive: true, force: true });
  harnessProc.kill(); writerProc.kill();
}

// ── turns: the harness's own count, never a made-up 0 (DGO-3645) ────────────────────────────────────────────
check(turnsOf({ sessionStats: { turns: 29, steps: 29 }, turnOutline: new Array(29) }), 29, "sessionStats names the count");
check(turnsOf({ turnOutline: [{}, {}, {}] }), 3, "…else the outline's length (a harness whose list carries it)");
check(turnsOf({ costMeter: {}, tokenUsage: {} }), null, "a 0.2.x list row (neither) → null, not 0");
check(turnsOf({ sessionStats: { turns: 0 } }), 0, "a real 0 stays 0");
check(turnsOf(undefined), null, "no values → null");

// ── the route, the summary, the screen and the container's start ─────────────────────────────────────────
const route = src.slice(src.indexOf('if (sub === "model" && req.method === "POST")'), src.indexOf('if (sub === "preset" && req.method === "POST")'));
check(/const r = await selectSessionModel\(rpc, id, b\);[^\n]*\n\s*live\.refreshList\(true\);\n\s*return \[200, r\];/.test(route), true,
  "the route selects through selectSessionModel and answers what it says");
check(/model: v\.modelSelection\?\.next \|\| v\.modelSelection\?\.lastUsed \|\| null,/.test(src), true,
  "the summary names the model the NEXT turn runs on");
check(/\n\s*turns: null, [^\n]*\n/.test(src), true, "a list row gives no turn count (null): neither the list nor the stream's stale copy has a true one");
const one = src.slice(src.indexOf('if (!sub && req.method === "GET") {'), src.indexOf('if (sub === "messages" && req.method === "POST")'));
check(/if \(s\.turns === null && \(q\.get\("fresh"\) === "1" \|\| q\.get\("turns"\) === "1"\)\) s\.turns = turnsOf\(\(await rpc\("session\/projections", \{ request: \{ sessionId: id \} \}, 3000\)/.test(one), true,
  "one session's fresh read (or `?turns=1`) asks the harness for its turns; the relay's cached read every second does not");
check(/selectModel: \(id, m\) => selectSessionModelSoon\(rpc, id, m\)/.test(src), true, "Azaria's screen is given the guard");
const ui = readFileSync(path.join(here, "ui.mjs"), "utf8");
check([(ui.match(/session\/selectModel/g) || []).length, (ui.match(/await selectFor\(id, /g) || []).length,
  /const selectFor = \(id, m\) => \(selectModel \? selectModel\(id, m\)/.test(ui)], [1, 2, true],
  "the screen's two conversation paths (a new one, a switch) select through the guard; the bare call only where none is given");
check(/catch \(e\) \{ await rpc\("workspace\/archiveSession", \{ request: \{ sessionId: id \} \}\)\.catch\(\(\) => \{\}\); throw e; \}/.test(ui), true,
  "a new conversation whose selection is refused is archived again, never left blank in the list");
const boot = readFileSync(path.join(here, "..", "harness", "entrypoint.sh"), "utf8");
const rmAt = boot.indexOf('rm -f "${PROFILE_DIR}/package.json.lock" "${PROFILE_DIR}"/package.json.lock.takeover-*');
check([rmAt > 0, rmAt < boot.indexOf("node /opt/bina/adapter/server.mjs"), rmAt < boot.indexOf("set -- node_modules/.bin/dsh")], [true, true, true],
  "the container's start drops a lock and claims an earlier life left, before the door and the harness start");

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
