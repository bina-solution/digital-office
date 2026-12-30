import { spawnSync } from "node:child_process";
import os from "node:os";

// The checkout, as the door's tests hand it to the server they start (its drive is read from there): the one line of
// the tests that names the setting (G127 counts BBOX_ settings until their DGO_ names come, cli-105c).
// No test reads a live group's model (DGO-3700): one that plays the group gives its own BINA_CLAUDE_OFFICE_MODEL_URL.
export const officeEnv = (repo) => ({ BBOX_REPO_HOST: repo, BINA_CLAUDE_OFFICE_MODEL_URL: "off" });

/** 1 on a quiet machine, 8 on a busy one: more than two waiting for each core, or a bare node that takes over 0.2 s to
 *  start (some 60 ms at rest, over a second at a load of 90). A test of who comes before whom is written in times that
 *  follow one another («typed for 1.5 s, a stop 0.2 s in»), and every step of it starts processes: `paced` times stretch
 *  together, so the order it proves is the same one on a busy machine. Two steps and none between: a scale read off one
 *  quick start was 3 while the machine was at 100, and the order was lost again (DGO-3360). */
export const SLOW = (() => {
  const t = Date.now();
  spawnSync(process.execPath, ["-e", "0"]);
  return os.loadavg()[0] > 2 * os.cpus().length || Date.now() - t > 200 ? 8 : 1;
})();
/** An environment whose `*_MS` times are stretched by it. */
export const paced = (env) => Object.fromEntries(Object.entries(env).map(([k, v]) => [k, /_MS$/.test(k) ? String(Number(v) * SLOW) : v]));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/** What must come is waited for a minute at least, however little its test asked: the bound is there for a test that is
 *  wrong to end, and on a busy machine 5–20 s of it ran out before what was right had come (the HP, 2026-12-29,
 *  DGO-3360). A test that proves something does NOT come waits its own time, never here. */
export const until = async (fn, ms = 0) => {
  for (const end = Date.now() + Math.max(ms, 60000); Date.now() < end; await sleep(50)) if (await fn()) return true;
  return false;
};
/** The door the test started answers. */
export const up = async (base) => {
  if (!await until(() => fetch(`${base}/v1/health`).then(() => true, () => false), 240000)) throw new Error("the door never came up");
};
