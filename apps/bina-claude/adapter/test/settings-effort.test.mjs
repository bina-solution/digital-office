// The DGO's level in Claude's own settings file, for a session the door does not open (DGO-3976, msg 7139): settings-effort.mjs. The door that
// keeps it is in effort.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { keepLevel, levelFor, withLevel } from "../settings-effort.mjs";

const put = (o) => { const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "level-")), "settings.json"); if (o !== undefined) fs.writeFileSync(f, typeof o === "string" ? o : JSON.stringify(o)); return f; };
const read = (f) => JSON.parse(fs.readFileSync(f, "utf8"));
const on = (f, m = "opus") => read(f).modelSettings[m].effortLevel;
const FAMILIES = { opus: { effortLevel: "xhigh" }, sonnet: { effortLevel: "xhigh" }, fable: { effortLevel: "xhigh" }, haiku: { effortLevel: "xhigh" } };

test("the level is the setting's, xhigh when none is chosen, and the nearest the file may hold for «max»", () => {
  assert.deepEqual(["", null, "low", "high", "max", "nonsense"].map(levelFor), ["xhigh", "xhigh", "low", "high", "xhigh", "xhigh"]);
});

test("each model of the catalog is named, and the rest of the file and of a model's entry stays; the same level again writes nothing", async () => {
  const f = put({ language: "hebrew", modelSettings: { "claude-opus-5-5": { autoCompactWindow: 280000 } } }), said = [], models = ["claude-opus-5-5", "../x"];
  assert.equal(await keepLevel({ file: f, word: "", models, log: (t) => said.push(t) }), true);
  assert.deepEqual(read(f), { language: "hebrew", modelSettings: { "claude-opus-5-5": { autoCompactWindow: 280000, effortLevel: "xhigh" }, ...FAMILIES } });
  assert.match(said[0], /starts on xhigh too/);
  assert.equal(await keepLevel({ file: f, word: "xhigh", models }), false);
  assert.equal(await keepLevel({ file: f, word: "high", models }), true);
  assert.deepEqual([on(f), on(f, "claude-opus-5-5")], ["high", "high"]);
  assert.equal(await keepLevel({ file: f, word: "high", models: [...models, "claude-opus-6"] }), true, "a model the catalog has now");
  assert.equal(on(f, "claude-opus-6"), "high");
});

test("a level kept on a model by name follows the DGO's; with the setting never read, one already there stays", () => {
  const s = { modelSettings: { "claude-old": { effortLevel: "low" } } };
  assert.equal(withLevel(s, "xhigh")["claude-old"].effortLevel, "xhigh");
  const filled = withLevel(s, "xhigh", [], true);
  assert.deepEqual([filled["claude-old"].effortLevel, filled.opus.effortLevel], ["low", "xhigh"]);
  assert.equal(withLevel({ modelSettings: FAMILIES }, "xhigh"), null);
});

test("no file yet: made; one that does not parse: left as it is", async () => {
  const none = put(undefined), broken = put("{ not json");
  assert.equal(await keepLevel({ file: none, word: null }), true);
  assert.equal(on(none), "xhigh");
  assert.equal(await keepLevel({ file: broken, word: null }), false);
  assert.equal(fs.readFileSync(broken, "utf8"), "{ not json");
});

test("not an ordinary file: never read, never written; a folder that refuses the write is said once, with its reason", async () => {
  const f = put(undefined);
  fs.symlinkSync("/dev/zero", f);
  assert.equal(await keepLevel({ file: f, word: "" }), false);
  assert.equal(fs.readlinkSync(f), "/dev/zero");
  if (process.getuid() === 0) return;                      // root is refused nothing
  const shut = put({ language: "hebrew" }), said = [], dir = path.dirname(shut);
  fs.chmodSync(dir, 0o500);
  try { for (let i = 0; i < 2; i++) assert.equal(await keepLevel({ file: shut, word: "", log: (t) => said.push(t) }), false); }
  finally { fs.chmodSync(dir, 0o700); }
  assert.equal(said.length, 1);
  assert.match(said[0], /EACCES/);
  assert.deepEqual(read(shut), { language: "hebrew" });
});
