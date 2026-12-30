// forget.mjs — a conversation that is really deleted (DGO-4614, requirement r21). The harness can only put one in its
// archive; its files stay. Read off harness 0.2.2: its list of conversations is made from the disk at every ask, so one
// whose folder is gone is gone, and the two search indexes (the harness's and search.mjs) drop what the disk no longer has.
//
// What goes: the conversation's folder under sessions/, its projection cache, its restore points (plugins/turn-undo). One the harness still holds open is not
// touched under its hands: its id is written down (forget.json), the door shows it no more, and its files go when nothing
// holds them — asked again every time, and once at every start before the harness comes up (entrypoint.sh, `--once`).
// What stays: files and pictures attached to it. They are kept by their content, and another conversation may hold the
// same ones.
import { existsSync, mkdirSync, readFileSync, readdirSync, readlinkSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";

const ID = /^(?:session-)?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const ls = (d) => { try { return readdirSync(d); } catch { return []; } };

/** The conversations a process of this container has open: their folders' names, off every open file. */
export function openNow(proc = "/proc") {
  const open = new Set();
  for (const pid of ls(proc)) {
    if (!/^\d+$/.test(pid)) continue;
    for (const fd of ls(`${proc}/${pid}/fd`)) {
      let to = ""; try { to = readlinkSync(`${proc}/${pid}/fd/${fd}`); } catch { continue; }
      const id = /\/sessions\/[^/]+\/([^/]+)\//.exec(to); if (id) open.add(id[1]);
    }
  }
  return open;
}

export function createForget({ home = "/data/dsh", open = () => openNow(), log = () => {} } = {}) {
  const list = path.join(home, "forget.json"), sessions = path.join(home, "sessions"), away = path.join(home, "forgetting");
  let waiting;                                      // id → the conversation it was deleted with (itself, or the one it helped)
  const gone = new Set();                           // deleted since this door started: a list asked for before still names them
  try { waiting = new Map(Object.entries(JSON.parse(readFileSync(list, "utf8")).waiting).filter(([id, of]) => ID.test(id) && ID.test(of))); } catch { waiting = new Map(); }
  const keep = () => {
    if (!waiting.size) { rmSync(list, { force: true }); return; }
    writeFileSync(`${list}.new`, JSON.stringify({ v: 1, waiting: Object.fromEntries(waiting) }), { mode: 0o600 }); renameSync(`${list}.new`, list);
  };
  /** One conversation's files. Its folder is moved out of the harness's sight whole, and only then emptied. */
  const remove = (id) => {
    for (const cwd of ls(sessions)) {
      const dir = path.join(sessions, cwd, id);
      if (!existsSync(dir)) continue;
      mkdirSync(away, { recursive: true, mode: 0o700 });
      renameSync(dir, path.join(away, `${id}.${Date.now()}`));
    }
    rmSync(path.join(home, "storages", "session_projcache", "sessions", `${id}.json`), { force: true });
    rmSync(path.join(home, "turn-undo", id), { recursive: true, force: true });
  };
  /** Whatever waits and is open no more → the ids that went now. What a stop left half emptied goes too. */
  function sweep() {
    const went = [];
    if (waiting.size) {
      const held = open();
      for (const id of [...waiting.keys()]) {
        if (held.has(id)) continue;
        try { remove(id); waiting.delete(id); gone.add(id); went.push(id); } catch (e) { log(`forget: ${id} — ${e.message}; it is tried again`); }
      }
      if (went.length) { try { keep(); } catch (e) { log(`forget: ${list} — ${e.message}`); } log(`forget: ${went.length} deleted for good: ${went.join(", ")}`); }
    }
    try { rmSync(away, { recursive: true, force: true }); } catch (e) { log(`forget: ${away} — ${e.message}`); }
    return went;
  }
  return {
    /** Whether the person deleted it, its files gone or still waiting: no door shows it, opens it or writes to it. */
    deleted: (id) => [id, `session-${id}`].some((x) => waiting.has(x) || gone.has(x)),
    waiting: () => waiting.size,
    /** Brought back from the archive (the harness's own screen can) while its files wait: it is not deleted, nor its helpers. */
    stillArchived(archived) {
      const back = [...waiting.keys()].filter((id) => waiting.get(id) === id && !archived.has(id));
      if (!back.length) return;
      for (const [id, of] of [...waiting]) if (back.includes(of)) waiting.delete(id);
      keep(); log(`forget: brought back from the archive, not deleted: ${back.join(", ")}`);
    },
    /** Delete the first and those it opened. Written down first, so a stop in the middle finishes at the next start. → {deleted, waiting} */
    forget(ids) {
      const bad = ids.find((id) => !ID.test(id));
      if (bad !== undefined) throw Object.assign(new Error(`not a conversation's id: ${bad}`), { status: 400, code: "session/id" });
      ids.forEach((id) => waiting.set(id, ids[0]));
      try { keep(); } catch (e) { ids.forEach((id) => waiting.delete(id)); throw e; }          // not written down: not deleted
      sweep();
      return { deleted: ids.filter((id) => !waiting.has(id)), waiting: ids.filter((id) => waiting.has(id)) };
    },
    sweep,
  };
}

if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href && process.argv[2] === "--once")
  createForget({ home: process.env.DSH_HOME || "/data/dsh", open: () => new Set(), log: console.log }).sweep();
