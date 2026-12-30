// tail.mjs — the end of a long conversation, read without reading all of it (DGO-4614, requirement r21).
//
// The harness opens a conversation by decoding its whole log. The first opening of the largest ones took 12-35 s on the HP
// (2026-12-29, a loaded machine), and the screen waited for it to show the last messages. The log is a chain of small zstd
// frames, each ending on a whole line, so its end can be read alone: from the last frame back, until enough is there.
//
// The page is cut by the harness's own rule (`paginate` in dsh-api-session-controller 0.2.2: back to the Nth message, and
// to the first event that message was made of), so the screen gets the very events the harness would have sent. Whatever
// is not plainly this case answers null, and the harness is asked: another format, a helper's log, a cut frame, no zstd.
// Only for a conversation the harness does not hold open (forget.mjs openNow): one it holds may have events not yet here.
import { closeSync, fstatSync, openSync, readSync, readdirSync } from "node:fs";
import path from "node:path";
import * as zlib from "node:zlib";

const MAGIC = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]), LOG = "session.v4.jsonl.zstd";
const ls = (d) => { try { return readdirSync(d); } catch { return []; } };

function logOf(home, id) {
  for (const cwd of ls(path.join(home, "sessions"))) {
    const dir = path.join(home, "sessions", cwd, id), files = ls(dir).filter((f) => /^session\.v\d+\.jsonl/.test(f));
    if (files.length) return files.every((f) => Number(/\d+/.exec(f)[0]) <= 4) && files.includes(LOG) ? path.join(dir, LOG) : null;
  }
  return null;
}
const frame = (b) => { try { return zlib.zstdDecompressSync(b).toString("utf8"); } catch { return null; } };
const appended = (ev) => ev.surfaceOp === "append";      // the harness's isAppendSurfaceEvent: what a person saw, not a replaced copy
const lines = (text) => text.split("\n").filter(Boolean).map((l) => JSON.parse(l));

/** The last `most` messages of a conversation and everything between them, as the harness's own events; null = ask it. */
export async function tail(home, id, most) {
  if (!zlib.zstdDecompressSync || !(most > 0) || !/^[A-Za-z0-9-]+$/.test(id)) return null;
  const file = logOf(home, id);
  if (!file) return null;
  const fd = openSync(file, "r");
  try {
    const size = fstatSync(fd).size;
    const read = (from, to) => { const b = Buffer.alloc(to - from); let n = 0; while (n < b.length) { const r = readSync(fd, b, n, b.length - n, from + n); if (!r) break; n += r; } return b.subarray(0, n); };
    const head = read(0, Math.min(size, 65536)), second = head.indexOf(MAGIC, 4);
    const first = second > 0 ? frame(head.subarray(0, second)) : null;
    const header = first && JSON.parse(first.slice(0, first.indexOf("\n") >>> 0));
    if (!header || header.type !== "session" || header.version !== 4 || header.id !== id || header.origin === "subagent" || header.cwd === undefined) return null;

    const out = [];                                 // the events, newest first
    let count = 0, cut = null, to = size, step = 1 << 20, busy = Date.now();
    const done = () => cut !== null && out.length && out.at(-1).seq <= cut;
    while (to > 0 && !done()) {
      const from = Math.max(0, to - step), b = read(from, to);
      let end = b.length, missed = 0;
      for (let at = b.lastIndexOf(MAGIC); at >= 0 && !done(); at = at > 0 ? b.lastIndexOf(MAGIC, at - 1) : -1) {
        const text = frame(b.subarray(at, end));
        if (text === null) { if ((missed += 1) > 8) return null; continue; }          // the four bytes inside a frame; or a frame cut by a stop
        end = at; missed = 0;
        if (Date.now() - busy > 15) { await new Promise((r) => setImmediate(r)); busy = Date.now(); }   // the door answers others meanwhile
        for (const ev of lines(text).reverse()) {
          if (ev.type === "session") continue;
          if (!Number.isSafeInteger(ev.seq) || (out.length && ev.seq !== out.at(-1).seq - 1)) return null;     // a gap: not a plain log
          out.push(ev);
          if (cut === null && (ev.type === "user/message" || ev.type === "assistant/message") && appended(ev) && (count += 1) >= most)
            cut = Math.min(ev.seq, ...(ev.sourceEventSeqs || []));
        }
      }
      if (end === b.length && from > 0) { step *= 4; if (step > 1 << 26) return null; continue; }   // one frame longer than what was read
      to = from + end;
      if (from === 0) { if (!done() && end !== 0) return null; break; }             // bytes no frame came out of: cut by a stop
    }
    if (cut === null && out.length && out.at(-1).seq !== 0) return null;
    return out.filter((e) => cut === null || e.seq >= cut).reverse();
  } catch { return null; } finally { closeSync(fd); }
}
