// low.sh: which of a session's commands run behind its words, and which keep their place (DGO-2907, DGO-4590)
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const LOW = path.join(path.dirname(fileURLToPath(import.meta.url)), "../low.sh");
const env = { ...process.env }; delete env.CLAUDE_PROJECT_DIR;
const nice = (cmd, more = {}) => +execFileSync(LOW, [cmd], { env: { ...env, ...more }, encoding: "utf8" }).trim().split("\n").pop();
const here = +execFileSync("nice", { encoding: "utf8" }), low = Math.min(19, here + 10);

test("a test, a search, a commit: behind the session's words", () => {
  for (const c of ["nice", "true node --test x.mjs; nice", "true dgo project-pln tasks show DGO-1; nice", "true scripts/dcx; nice"]) assert.equal(nice(c), low, c);
});
test("a command that takes the heavy-job slot keeps its place: everyone waits for it (DGO-4590)", () => {
  for (const c of ["true ./scripts/dc up -d x; nice", "cd / && true /a/b/scripts/dc build x; nice", "true ./dgo apps up x; nice", "true ./dgo run; nice", "true ./dgo update x; nice", "true ./dgo apply; nice"]) assert.equal(nice(c), here, c);
});
test("a hook keeps its place", () => assert.equal(nice("nice", { CLAUDE_PROJECT_DIR: "/x" }), here));
test("the command arrives whole: quotes, lines and its exit code", () => {
  assert.equal(execFileSync(LOW, ["printf '%s|' \"a b\" 'c\"d'\nprintf e"], { env, encoding: "utf8" }), 'a b|c"d|e');
  assert.throws(() => execFileSync(LOW, ["exit 7 # scripts/dc up"], { env, stdio: "ignore" }), (e) => e.status === 7);
});
