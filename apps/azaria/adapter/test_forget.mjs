// DGO-4614: a deleted conversation is gone from the disk, and nothing else is. Run: node test_forget.mjs
import { existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createForget, openNow } from "./forget.mjs";

let failed = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); };
const home = mkdtempSync(path.join(os.tmpdir(), "forget-"));
const id = (n) => `session-0000000${n}-0000-4000-8000-000000000000`;
const dir = (n, cwd = "--workspace-office--") => path.join(home, "sessions", cwd, id(n));
const cache = (n) => path.join(home, "storages", "session_projcache", "sessions", `${id(n)}.json`);
const make = (n, cwd) => { mkdirSync(dir(n, cwd), { recursive: true }); writeFileSync(path.join(dir(n, cwd), "session.v4.jsonl.zstd"), "x");
  mkdirSync(path.dirname(cache(n)), { recursive: true }); writeFileSync(cache(n), "{}"); };
const list = path.join(home, "forget.json");
try {
  [1, 2, 3, 4].forEach((n) => make(n, n === 2 ? "--elsewhere--" : undefined));
  let held = new Set();
  const f = createForget({ home, open: () => held });
  check(f.forget([id(1), id(2)]), { deleted: [id(1), id(2)], waiting: [] }, "two that nothing holds → deleted at once, whatever folder they were started in");
  check([existsSync(dir(1)), existsSync(dir(2, "--elsewhere--")), existsSync(cache(1)), existsSync(path.join(home, "forgetting")), existsSync(list)], [false, false, false, false, false], "…their files, their cache and the note are gone");
  check([existsSync(dir(3)), existsSync(cache(3)), existsSync(dir(4))], [true, true, true], "…and the others are whole");

  held = new Set([id(3)]);
  check([f.forget([id(3)]), f.deleted(id(3)) && f.deleted(id(3).slice(8)), f.deleted(id(4)), existsSync(dir(3))], [{ deleted: [], waiting: [id(3)] }, true, false, true], "one the harness holds open waits, untouched, and the door knows it");
  check(statSync(list).mode & 0o777, 0o600, "…written down, for this app alone");
  check(f.sweep(), [], "…still held → still waits");
  check(createForget({ home, open: () => held }).deleted(id(3)), true, "…and a door that starts again knows it");
  execFileSync(process.execPath, [fileURLToPath(new URL("./forget.mjs", import.meta.url)), "--once"], { env: { ...process.env, DSH_HOME: home } });
  check([existsSync(dir(3)), existsSync(list), existsSync(dir(4))], [false, false, true], "a start, before the harness, finishes it");

  // brought back from the archive while it waits: neither it nor its helper goes; a helper left waiting alone still does
  [6, 7].forEach((n) => make(n)); held = new Set([id(6), id(7)]);
  f.forget([id(6), id(7)]); f.stillArchived(new Set([id(6)]));
  check([f.deleted(id(6)), f.deleted(id(7))], [true, true], "still in the archive → still waits");
  f.stillArchived(new Set()); held = new Set(); f.sweep();
  check([f.deleted(id(6)), existsSync(dir(6)), existsSync(dir(7)), existsSync(list)], [false, true, true, false], "brought back → it and its helper stay, and the note is gone");
  held = new Set([id(7)]); f.forget([id(6), id(7)]); f.stillArchived(new Set());
  check([existsSync(dir(6)), f.deleted(id(6)), f.deleted(id(7))], [false, true, true], "the conversation gone and off the archive's list, its helper still open → the helper still waits");
  held = new Set(); check([f.sweep(), existsSync(dir(7))], [[id(7)], false], "…and goes when it is closed");

  for (const bad of ["../../etc", "", "session-", `${id(4)}/..`, "."]) {
    let e; try { f.forget([id(4), bad]); } catch (x) { e = x; }
    check([e?.status, existsSync(dir(4))], [400, true], `«${bad}» is no id → refused, and nothing is deleted with it`);
  }
  writeFileSync(list, JSON.stringify({ v: 1, waiting: { "../sessions": id(4), [id(4)]: id(4) } }));
  check([createForget({ home, open: () => new Set() }).sweep(), readdirSync(path.join(home, "sessions")).length], [[id(4)], 2], "a note that names a path outside → that line is not read");
  writeFileSync(list, "{half"); check(createForget({ home, open: () => new Set() }).sweep(), [], "a broken note deletes nothing");

  if (existsSync("/proc/self/fd")) {
    make(5); openSync(path.join(dir(5), "session.v4.jsonl.zstd"), "r");
    check([openNow().has(id(5)), openNow().has(id(4))], [true, false], "a file this process holds is seen as open");
    check(createForget({ home }).forget([id(5)]).waiting, [id(5)], "…and its conversation waits");
  }
} finally { rmSync(home, { recursive: true, force: true }); }
console.log(failed ? `${failed} failed` : "all checks passed"); process.exit(failed ? 1 : 0);
