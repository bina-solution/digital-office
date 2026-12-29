// apps/bina-claude/adapter/flowtell.mjs — a Claude turn of this office, told on the office's event stream
// (flow.v1, `dgo:flow:bina-claude`; DGO-1885).
//
// The owner, 2026-11-25: «תדאג שיראו שם את כל האפליקציות» — and «כל מקביל»'s `flow` lane reads every
// `dgo:flow:*` stream, while an agent that wants to know what Claude Desktop does listens there instead of
// polling. The turns are already known: spans.mjs reads them off Claude Code's transcripts for the timeline's
// `bina_claude` lane, and any-concurrency asks for the delta every 5 s. So this watches what those reads answer:
// a turn that opens is a bar's start, the same turn closing is its end — nothing is read twice, and nothing new
// is stored.
//
// THROUGH THE ONE PUBLISHER. The adapter is node; flowpub.py (platform-base/redis, mounted at /opt/dgo) has a
// command line for what cannot import it: `start <app> <kind> <title> --span <id>` and `end <app> <kind> <id> <t0>`.
// The span is the TURN's own id, so a start and an end always meet — across an adapter restart mid-turn, or a start
// whose process was cut before it answered (the second reader, DGO-1885). The end carries the turn's true start
// (`t0`), so a bar is drawn from the prompt to the answer even when its start was not told. No flowpub mounted (an
// office whose compose predates this) is no stream, and nothing else changes.
//
// ON ITS OWN CLOCK ONLY (server.mjs): a 60 s delta read every 15 s. Never on the timeline's reads — the screen asks
// for its whole window, up to 7 days, and every closed turn of the week would have been told as news. A turn that
// ended before this store started watching is not news either, whatever read returns it, and one pass tells at most
// PASS_MAX: an adapter that comes back finds what it missed in its first read, the baseline.
//
// WHAT A BAR SAYS: «סבב <n> · סשן <8 chars>» (in the DGO's language) and {session, turn} — never the prompt: the timeline's own label carries
// an excerpt of it, and every agent of the office reads the stream (the contract's rule).
// The first read is a baseline: a turn already closed then is not told, one already open is told when it ends.
import { execFile } from "node:child_process";
import fs from "node:fs";
import { APP_ID, L } from "./identity.mjs";

// the instance's own id (`bina-claude`, `bina-claude-2` — identity.mjs): each Claude Desktop tells on its own stream
export const APP = APP_ID;
const KIND = "turn";
const DONE_MAX = 5000;
const PASS_MAX = 20;          // calls one pass may make; the rest wait for the next pass
const OK = new Set(["success", "canceled"]);     // Esc ends a turn the owner chose to end: not a failure

const sidOf = (id) => String(id).replace(/[^A-Za-z0-9_-]/g, "-").slice(-64);

export function createFlowTell({ flowpub = process.env.FLOWPUB || "/opt/dgo/flowpub.py", run = execFile,
                                  exists = fs.existsSync, now = Date.now } = {}) {
  const since = now();                            // a turn that ended before this is not news
  let baseline = null;                            // the turns met at the first read: never started
  const open = new Map();                         // turn id → { pending, end }
  const done = new Set();
  const title = (s) => `${L("סבב", "Turn")} ${(s.meta && s.meta.turn) || "?"} · ${String(s.svc || "").slice(0, 40)}`;
  const data = (s) => JSON.stringify({ session: String(s.svcid || "").slice(0, 8), turn: (s.meta && s.meta.turn) || null });
  const call = (args, then) => {
    try {
      run("python3", [flowpub, ...args], { timeout: 10000, windowsHide: true }, () => then && then());
    } catch { if (then) then(); }               // never in the adapter's way
  };
  const finish = (s) => {
    const t0 = Number.isFinite(s.s) ? s.s : now();
    call(["end", APP, KIND, sidOf(s.id), String(Math.round(t0)), OK.has(s.status) ? "ok" : "failed", title(s), "--data", data(s)]);
  };
  const forget = (id) => {
    done.add(id);
    if (done.size > DONE_MAX) done.delete(done.values().next().value);
  };

  function observe(spans) {
    if (!Array.isArray(spans) || !exists(flowpub)) return;
    const turns = spans.filter((s) => s && s.meta && s.meta.kind === "turn" && typeof s.id === "string");
    if (baseline === null) {
      baseline = new Set();
      for (const s of turns) { if (s.e === null) baseline.add(s.id); else forget(s.id); }
      return;
    }
    let calls = 0;
    for (const s of turns) {
      if (done.has(s.id) || calls >= PASS_MAX) continue;
      const running = s.e === null;
      let o = open.get(s.id);
      if (running) {
        if (o || baseline.has(s.id)) continue;
        o = { pending: true, end: null };
        open.set(s.id, o);
        calls += 1;
        // the end waits for its start to be sent: an end that reached redis first would be reopened by it
        call(["start", APP, KIND, title(s), "--span", sidOf(s.id), "--data", data(s)], () => {
          o.pending = false;
          if (o.end) finish(o.end);
        });
        continue;
      }
      open.delete(s.id);
      baseline.delete(s.id);
      forget(s.id);
      if (!o && Number.isFinite(s.e) && s.e < since) continue;   // ended before this store watched: not news
      calls += 1;
      if (o && o.pending) o.end = s;
      else finish(s);
    }
  }
  return { observe };
}
