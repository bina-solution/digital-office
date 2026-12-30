// changes.mjs — what each turn of a Claude conversation changed in files, one file's difference, and the undo (DGO-4612).
//
// Claude Code keeps checkpoints of its own (`rewind_files`), and they are not used: going back by them writes over whatever a
// person or another conversation wrote to the file since, and here many conversations work in one checkout. The record is the
// one Azaria's conversations have (changes-store.mjs), whose rule is that a file goes back only while it is as the
// conversation left it. It is written from the CLI's own seam: a `PreToolUse` and a `PostToolUse` hook on the tools that write
// files (between.mjs gives them to every process), a helper's writes among them. A change made by a command is not recorded.
import { execFile } from "node:child_process";
import path from "node:path";
import { Changes, markOf } from "./changes-store.mjs";

export const WRITES = "Edit|Write|MultiEdit|NotebookEdit";
const DAY = 86_400_000;

export function createChanges({ home, office, log = () => {} }) {
  const store = new Changes({ home, log: (m) => log(`file changes: ${m}`) });
  const open = new Map(), last = new Map();                       // a call at work → its turn and file; a conversation → its last turn
  const sweep = () => { try { store.sweep(); } catch (e) { log(`file changes: ${e.message}`); } };
  sweep();
  setInterval(sweep, DAY).unref();
  return {
    /** One hook of the CLI: just before a tool writes to a file, or just after it did. Never throws: a turn does not stop for its record.
     *  `gone`: the CLI no longer waits for the answer. The copy then is maybe of the file already written, so no undo is offered on it. */
    async tool(uuid, turn, input, gone = () => false) {
      try {
        const at = input.tool_input || {}, name = at.file_path || at.notebook_path, call = `${uuid} ${input.tool_use_id}`;
        if (typeof name !== "string" || !name || !turn) return;
        if (input.hook_event_name === "PreToolUse") {
          const file = path.resolve(input.cwd || office, name);
          if (last.get(uuid) !== turn) { last.set(uuid, turn); await store.trim(uuid); }
          await store.before(uuid, turn, file);
          open.set(call, { turn, file, late: gone() });
          if (open.size > 1000) open.delete(open.keys().next().value);   // calls that never went through
        } else if (input.hook_event_name === "PostToolUse") {
          const was = open.get(call);
          if (!was) return;
          open.delete(call);
          await store.after(uuid, was.turn, was.file, was.late ? "" : markOf(was.file));   // a mark that is not the file's: «mixed»
        }
      } catch (e) { log(`file changes: ${e.message}`); }
    },
    turns: (uuid) => store.turns(uuid),
    /** One file, before the turn and after it, as a unified difference; null: this turn did not change it. */
    async diff(uuid, turn, file) {
      const s = store.sides(uuid, turn, file);
      if (!s) return null;
      if (s.big) return { turn, file, tooBig: true };
      const from = s.before || "/dev/null", to = s.after || "/dev/null";
      const diff = await new Promise((done, no) => execFile("diff", ["-u", "--label", s.before ? `a/${file}` : from, "--label", s.after ? `b/${file}` : to, "--", from, to],
        { maxBuffer: 8 << 20, timeout: 10000 }, (e, out) => (e && e.code !== 1 ? no(e) : done(out))));
      return { turn, file, diff };
    },
    /** All of a turn's files go back (`redo`: come again), or none: then `blocked` names each one and why. */
    undo: (uuid, { turn, redo }) => store.back(uuid, { turn, redo: redo === true }),
  };
}
