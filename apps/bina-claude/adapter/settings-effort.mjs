// settings-effort.mjs — the DGO's thinking level where Claude itself looks for one (DGO-3976, msg 7139: «חייב שברמת המוצר
// ברירת מחדל מתחיל אקסטרה ואפשר לנהל הכל מעזריה»): `modelSettings` in the app's user's ~/.claude/settings.json. A session
// this door opens is asked for its level; one opened by hand in the app, or by a scheduled task of the app, never passes
// here and inherits the level of Claude's own settings files.
// Measured on Claude Code 2.1.355, 2026-12-30 (get_settings «applied», on a user's file): none → medium; `effortLevel` at
// the top → medium still, it is not taken from a user's file; `modelSettings.<model>.effortLevel` → that; a family's name
// («opus») is its newest model only, so each model of the app's catalog is named; the level named for a session (--effort)
// wins over it all, and CLAUDE_CODE_EFFORT_LEVEL in the file's `env` would win over THAT, so it is not used.
// Merged, one key of a model's entry: the rest of the file is the app's and its owner's. The door runs as root and the
// file is the app's user's, so the write is done as that user, for the reason entrypoint.sh gives.
import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// what the key may hold: the schema Claude Code 2.1.355 and the app 20.10192 share has no «max»
const LEVELS = ["low", "medium", "high", "xhigh"], FAMILIES = ["opus", "sonnet", "fable", "haiku"], MODEL = /^claude-[a-z0-9.-]{2,60}$/;
export const levelFor = (word) => (word === "max" ? "xhigh" : LEVELS.includes(word) ? word : "xhigh");

// → the settings the file holds, {} when there is none yet, null when they cannot be read as settings (then nothing is
// written). Only an ordinary file of an ordinary size: the path is the app's user's, and the door must not wait on a pipe
function settingsIn(file) {
  try {
    const st = fs.statSync(file);
    if (!st.isFile() || st.size > 4 << 20) return null;
    const s = JSON.parse(fs.readFileSync(file, "utf8"));
    return isMap(s) ? s : null;
  } catch (e) { return e.code === "ENOENT" ? {} : null; }
}
const isMap = (o) => !!o && typeof o === "object" && !Array.isArray(o);
// → the file's `modelSettings` with `level` on every model named and on every one that holds a level already (the DGO's
// is the one managed); `fill`: only where there is none. null when that is what the file says
export function withLevel(s, level, models = [], fill = false) {
  const had = isMap(s.modelSettings) ? s.modelSettings : {}, out = { ...had };
  let changed = false;
  for (const k of new Set([...FAMILIES, ...models.filter((m) => MODEL.test(m)), ...Object.keys(had).filter((m) => had[m]?.effortLevel)])) {
    const now = isMap(had[k]) ? had[k] : {};
    if (now.effortLevel === level || (fill && now.effortLevel)) continue;
    out[k] = { ...now, effortLevel: level }; changed = true;
  }
  return changed ? out : null;
}

// `known`: the DGO's setting was read (now or before). When it never was, a level already there stays
let lastSaid = "";
export async function keepLevel({ file, word, models = [], known = true, uid, gid, log = () => {} }) {
  const level = levelFor(word), s = settingsIn(file);
  if (!s || !withLevel(s, level, models, !known)) return false;
  const me = fileURLToPath(import.meta.url), run = [process.execPath, me, file, level, known ? "all" : "fill", ...models];
  if (process.getuid && process.getuid() === 0 && uid) run.unshift("setpriv", `--reuid=${uid}`, `--regid=${gid}`, "--clear-groups");
  const said = await new Promise((r) => execFile(run[0], run.slice(1), { timeout: 15000 }, (e, out, err) => r(e ? (err || e.message).trim().split("\n").pop() : "")));
  if (said !== lastSaid || !said) log(said ? `Claude's own settings do not hold the level ${level}: ${said}`     // a refusal is said once, not every round
                                           : `a session opened by hand or by a scheduled task starts on ${level} too`);
  lastSaid = said;
  return !said;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  const [file, level, how, ...models] = process.argv.slice(2), s = settingsIn(file), tmp = `${file}.effort.new`;
  try {
    if (!s) throw new Error("the settings file does not parse, so it is left as it is");
    const modelSettings = withLevel(s, levelFor(level), models, how === "fill");
    if (modelSettings) {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(tmp, JSON.stringify({ ...s, modelSettings }, null, 2) + "\n", { mode: fs.existsSync(file) ? fs.statSync(file).mode & 0o777 : 0o644 });
      fs.renameSync(tmp, file);
    }
  } catch (e) { console.error(e.message); process.exit(1); }
}
