// changes.mjs — what each turn of a conversation changed in files, one file's difference, and the undo (DGO-4612, r14).
// The record is the harness plugin's (plugins/turn-undo/lib/store.js), read here straight off the disk; taking back goes
// through the harness, by the plugin's command, because only it knows whether the conversation is at work.
import { execFile } from "node:child_process";
import { Changes } from "../plugins/turn-undo/lib/store.js";

const fail = (status, code, message) => Object.assign(new Error(message), { status, code });
const WHY = { "changed-since": "it was changed after this turn", mixed: "something else wrote to it during the turn", "too-big": "too large to keep a copy of",
              "no-copy": "its copy is no longer kept", "not-changed": "this turn has no such change to take" };

export function createChanges({ home, run }) {
  const store = new Changes({ home });
  return {
    turns: (id) => store.turns(id),
    /** One file, before the turn and after it, as a unified difference. */
    async diff(id, turn, file) {
      const s = store.sides(id, turn, file);
      if (!s) throw fail(404, "changes/file", "this turn did not change that file");
      if (s.big) return { turn, file, tooBig: true };
      const text = await new Promise((done, no) => execFile("diff", ["-u", "--label", s.before ? `a/${file}` : "/dev/null", "--label", s.after ? `b/${file}` : "/dev/null", "--", s.before || "/dev/null", s.after || "/dev/null"],
        { maxBuffer: 8 << 20, timeout: 10000 }, (e, out) => (e && e.code !== 1 ? no(fail(502, "changes/diff", "the difference could not be read")) : done(out))));
      return { turn, file, diff: text };
    },
    /** {turn?, files?, redo?} → {turn, files}. Nothing is written unless every file can go back. */
    async undo(id, { turn, files, redo } = {}) {
      const v = await run(id, `/${redo === true ? "turn-redo" : "turn-undo"} ${JSON.stringify({ turn, files })}`);
      let r; try { r = JSON.parse(v?.result?.text); } catch { throw fail(502, "undo", `the harness did not answer: ${v?.result?.text || "it does not know this command"}`); }
      if (r.error === "running") throw fail(409, "undo/running", "the conversation is at work: stop it first");
      if (r.error) throw fail(400, "undo", `this cannot be taken back: ${r.error}`);
      if (r.blocked) throw Object.assign(fail(409, "undo/blocked", r.blocked.map((b) => `${b.file}: ${WHY[b.why] || b.why}`).join("\n")), { blocked: r.blocked });
      return r;
    },
  };
}
