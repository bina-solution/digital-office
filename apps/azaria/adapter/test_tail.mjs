// DGO-4614: the end of a conversation read off its log is the page the harness would cut. Run: node test_tail.mjs
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import * as zlib from "node:zlib";
import { tail } from "./tail.mjs";

// node 22 hands back a cut zstd frame as if it were whole, 24 (the image's) throws: what is checked here is 24's
if (parseInt(process.versions.node, 10) < 24) { console.log(`NOT RUN needs node 24, as Azaria's image has (here: ${process.versions.node})`); process.exit(1); }
let failed = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)?.slice(0, 300)}, want ${JSON.stringify(want)?.slice(0, 300)}`}`); };
const home = mkdtempSync(path.join(os.tmpdir(), "tail-")), Z = (x) => zlib.zstdCompressSync(Buffer.from(x));
const head = (id, more = {}) => ({ type: "session", version: 4, id, createdAt: 1, cwd: "/w", ...more });
const write = (id, frames, { h = head(id), file = "session.v4.jsonl.zstd", cut = 0 } = {}) => {
  const dir = path.join(home, "sessions", "--w--", id); mkdirSync(dir, { recursive: true });
  const b = Buffer.concat([Z(`${JSON.stringify(h)}\n`), ...frames.map((f) => Z(f.map((e) => `${JSON.stringify(e)}\n`).join("")))]);
  writeFileSync(path.join(dir, file), cut ? b.subarray(0, b.length - cut) : b);
};
const ev = (seq, type, more = {}) => ({ type, seq, time: seq, data: {}, ...more });
const msg = (seq, who, more = {}) => ev(seq, `${who}/message`, { surfaceOp: "append", ...more });
// the harness's rule, written plainly over the whole log
const page = (all, most) => { let n = 0; for (let i = all.length - 1; i >= 0; i -= 1) if (/^(user|assistant)\/message$/.test(all[i].type) && all[i].surfaceOp === "append" && (n += 1) >= most) return all.slice(Math.min(all[i].seq, ...(all[i].sourceEventSeqs || []))); return all; };
const seqs = (l) => l && [l.length, l[0]?.seq, l.at(-1)?.seq];
try {
  const all = [];
  for (let i = 0; all.length < 6000; i += 1) {
    const s = all.length;
    all.push(ev(s, "turn/start"), msg(s + 1, "user"), ev(s + 2, "assistant/delta", { data: { t: Math.random().toString(36).repeat(20) } }), msg(s + 3, "assistant", { sourceEventSeqs: [s + 2] }), ev(s + 4, "turn/end"));
    if (i % 7 === 0) all.push(msg(s + 5, "assistant", { surfaceOp: { replace: [1, 2] } }));     // a model's copy: not a message a person saw
  }
  const frames = []; for (let i = 0; i < all.length; i += 1 + (i % 5)) frames.push(all.slice(i, i + 1 + (i % 5)));
  write("long", frames);
  for (const n of [1, 2, 20, 400, 1999, 100000]) check(seqs(await tail(home, "long", n)), seqs(page(all, n)), `the last ${n} messages → the page the harness cuts`);
  check(await tail(home, "long", 20), page(all, 20), "…event for event");

  write("short", [[ev(0, "turn/start"), msg(1, "user")]]);
  check(seqs(await tail(home, "short", 400)), [2, 0, 1], "a short one → all of it");
  const wide = [ev(0, "turn/start"), msg(1, "user", { data: { b: Array.from({ length: 160000 }, () => Math.random().toString(36)).join("") } }), msg(2, "assistant")];
  write("wide", [[wide[0]], [wide[1]], [wide[2]]]);
  check(seqs(await tail(home, "wide", 2)), [2, 1, 2], "a message larger than one read → read whole");

  write("helper", [[msg(0, "user")]], { h: head("helper", { origin: "subagent" }) });
  write("older", [[msg(0, "user")]], { file: "session.v3.jsonl.zstd" });
  write("gap", [[msg(0, "user")], [msg(2, "assistant")]]);
  write("torn", frames.slice(0, 200), { cut: 9 });
  write("other", [[msg(0, "user")]], { h: head("somebody-else") });
  for (const id of ["helper", "older", "gap", "other", "missing", "../w"]) check(await tail(home, id, 5), null, `«${id}» → the harness is asked`);
  write("torn-short", [[msg(0, "user")], [msg(1, "assistant")]], { cut: 9 });
  for (const id of ["torn", "torn-short"]) check(await tail(home, id, 3), null, `«${id}», cut in the middle of its last frame → the harness is asked, never an empty page`);
} finally { rmSync(home, { recursive: true, force: true }); }
console.log(failed ? `${failed} failed` : "all checks passed"); process.exit(failed ? 1 : 0);
