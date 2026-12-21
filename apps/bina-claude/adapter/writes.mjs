// Who wrote which file of the checkout, and whose uncommitted work nobody carries any more (DGO-3671).
//
// Measured on the HP 2026-12-18 (DGO-3642): the account of the office's Claude was switched at 00:13Z and every session
// of the old account left every door — lane-2's, e01fc967's and lane-3's among them, each with files changed in the
// checkout and not committed. The office showed none of it: the desk found those files only by searching the
// transcripts by hand, one by one, and handed them to the release owner with the transcripts' paths.
//
// The transcripts stay on disk after a switch (.claude/projects/*/<cli>.jsonl, a subagent's under <cli>/subagents/),
// and so do every account's session records (claude-code-sessions/<account>/<org>/local_*.json, each naming its
// transcript's id, `cliSessionId`). So the adapter keeps an index of the writes in them — every Edit, Write, MultiEdit
// and NotebookEdit with its file and time, the last one per file — read on from where it stopped, a byte budget at a
// time, and kept on disk with its offsets, so a restart reads only what is new. A transcript last written more than
// `days` ago is not read (its writes are that old). What a session changed through its shell (sed, a redirect, a
// script) is not in the index: such a file is said as «no writer found», never guessed.
//
// orphansOf() is the answer: each file `git status` names, its last writer, and whether this door holds that session
// now (the signed-in account's records, archived ones too). One whose writer it does not hold is an orphan — with the
// session's own id from whichever account's record names it, its title, and its item. A file changed AFTER its last
// file-tool write (gone, or written later: a shell, git, the `dgo` CLI, another app) is not that writer's: it is said
// apart, never blamed — the second reader measured 12 of 19 such on the HP (platform.state.yaml +23 h, written by dgo).
import fs from "node:fs";
import path from "node:path";

export const WRITERS = new Set(["Edit", "Write", "MultiEdit", "NotebookEdit"]);
export const DEFAULT_DAYS = 7;
const DAY = 86400000;
const ITEM_TRIES = 5;
// a file tool's write lands within seconds of its line's time; later than this, someone else changed the file
export const LATER_MS = 5 * 60000;

// One transcript line → the writes it holds: [{ file, at }] (an absolute path, the line's time in ms). Only an answer's
// line is parsed: the app's request-shape lines name every tool's schema («"name":"Write"», «"file_path"») and are
// large, one per request.
const SHAPE = '{"type":"api-request-shape"';
export function writesOf(s) {
  if (s.startsWith(SHAPE) || !s.includes('"type":"assistant"') || !s.includes('"tool_use"')
      || !(s.includes('"file_path"') || s.includes('"notebook_path"'))) return [];
  let r;
  try { r = JSON.parse(s); } catch { return []; }
  const m = r && r.type === "assistant" && r.message;
  if (!m || !Array.isArray(m.content)) return [];
  const at = Date.parse(r.timestamp || "") || 0, out = [];
  for (const c of m.content) {
    if (!c || c.type !== "tool_use" || !WRITERS.has(c.name) || !c.input) continue;
    const f = c.input.file_path || c.input.notebook_path;
    if (typeof f === "string" && f.startsWith("/")) out.push({ file: path.normalize(f), at });
  }
  return out;
}

// An item of the office named in a session's words (DGO-3671, EXF-12, EXX-124): the shape the group's relay links
// (say_group.ITEM_REF), less what is no item. What the app put around the person's words (<system-reminder> blocks:
// the office's entry file names DGO-2758 and others in every session) is not read.
const ITEM_REF = /(?<![\w/.])([A-Z][A-Z0-9]{0,9}-\d{1,6})(?![\w/-])/g;
const NOT_ITEM = new Set(["UTF", "SHA", "ISO", "RFC", "TLS", "SSL", "HTTP", "UTC", "GMT", "CVE", "MD", "AES", "X", "IPV"]);
export function itemOf(text) {
  const words = String(text || "").replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, " ");
  for (const m of words.matchAll(ITEM_REF)) if (!NOT_ITEM.has(m[1].split("-")[0])) return m[1];
  return null;
}

// a user line's words (its text parts), or "" when it is no person's words (a tool's result: never parsed, they are
// the large lines)
function userWords(s) {
  if (s.startsWith(SHAPE) || !s.includes('"type":"user"') || s.includes('"tool_result"')) return "";
  let r;
  try { r = JSON.parse(s); } catch { return ""; }
  const c = r && r.type === "user" && r.message && r.message.content;
  if (typeof c === "string") return c;
  if (!Array.isArray(c) || c.some((x) => x && x.type === "tool_result")) return "";
  return c.filter((x) => x && x.type === "text").map((x) => x.text || "").join("\n");
}

// A transcript's session (its `cliSessionId`): <proj>/<cli>.jsonl, or <proj>/<cli>/subagents/<agent>.jsonl — a
// subagent's writes are its session's.
export function cliOf(transcript) {
  const base = path.basename(transcript, ".jsonl");
  const dir = path.dirname(transcript);
  return path.basename(dir) === "subagents" ? path.basename(path.dirname(dir)) : base;
}

// The index. `list()` names the transcripts; `file` keeps it on disk. pump(budget) reads on, `budget` bytes at most,
// and says whether every transcript is read to its end.
export function createWrites({ file, list, days = DEFAULT_DAYS, chunk = 4 << 20, now = Date.now, log = () => {},
                               saveEvery = 30000 }) {
  let st = null;                      // { v, off: {transcript: bytes read to a line's end}, last: {file: {cli, at}}, items: {cli: ref} }
  const rest = new Map();             // transcript → {rest, at}: the partial last line's BYTES (a character cut by a read
                                      // stays whole in them), and how far the file is read — in memory only
  const tries = new Map();            // session → its person's messages read for an item, while none was named
  let dirty = false, savedAt = 0, caught = false;

  function load() {
    if (st) return st;
    try {
      const j = JSON.parse(fs.readFileSync(file, "utf8"));
      st = { v: 1, off: j.off || {}, last: j.last || {}, items: j.items || {} };
    } catch { st = { v: 1, off: {}, last: {}, items: {} }; }
    return st;
  }
  function save(force = false) {
    if (!dirty || (!force && now() - savedAt < saveEvery)) return;
    try {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      const tmp = `${file}.${process.pid}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify(st), { mode: 0o600 });
      fs.renameSync(tmp, file);
      dirty = false; savedAt = now();
    } catch (e) { log(`[bina-claude] the index of writes could not be written (${e.code || e.message})`); }
  }

  function line(cli, s) {
    for (const w of writesOf(s)) {
      const was = st.last[w.file];
      if (!was || w.at >= was.at) { st.last[w.file] = { cli, at: w.at }; dirty = true; }
    }
    // its item: the first one its person's first words name (the brief) — looked for in its first ITEM_TRIES messages,
    // then null: a session that named none is not read for one for ever
    if (!Object.hasOwn(st.items, cli)) {
      const words = userWords(s);
      if (words) {
        const ref = itemOf(words), n = (tries.get(cli) || 0) + 1;
        tries.set(cli, n);
        if (ref || n >= ITEM_TRIES) { st.items[cli] = ref; dirty = true; }
      }
    }
  }

  // read `t` on from its offset, `budget` bytes at most → the bytes read
  function read(t, budget) {
    let used = 0, fd;
    try {
      const size = fs.statSync(t).size;
      let r = rest.get(t);
      if (!r || size < (st.off[t] || 0)) {                     // first read here, or rewritten: from a line's end
        if (size < (st.off[t] || 0)) st.off[t] = 0;
        rest.set(t, r = { rest: Buffer.alloc(0), at: st.off[t] || 0 });
      }
      if (size <= r.at) return 0;
      const cli = cliOf(t);
      fd = fs.openSync(t, "r");
      while (r.at < size && used < budget) {
        const buf = Buffer.alloc(Math.max(1, Math.min(chunk, size - r.at, budget - used)));
        const n = fs.readSync(fd, buf, 0, buf.length, r.at);
        if (!n) break;
        r.at += n; used += n;
        // split on the newline BYTE and decode whole lines only: the offset kept is a line's end in bytes, never
        // inside a character a read cut (the second reader: a Hebrew character cut there lost its line on a restart)
        const data = r.rest.length ? Buffer.concat([r.rest, buf.subarray(0, n)]) : buf.subarray(0, n);
        let from = 0;
        for (let nl = data.indexOf(10); nl !== -1; nl = data.indexOf(10, from)) {
          if (nl > from) line(cli, data.toString("utf8", from, nl));
          from = nl + 1;
        }
        r.rest = Buffer.from(data.subarray(from));
        const done = r.at - r.rest.length;                     // to the end of the last whole line
        if (done !== st.off[t]) { st.off[t] = done; dirty = true; }
      }
    } catch { /* gone or unreadable now: the next pump goes on from where this one stopped */ }
    finally { if (fd !== undefined) try { fs.closeSync(fd); } catch { /* closed */ } }
    return used;
  }

  return {
    pump(budget = Infinity) {
      load();
      let left = budget, all = true;
      const since = now() - days * DAY, seen = new Set();
      for (const t of list()) {
        let s;
        try { s = fs.statSync(t); } catch { continue; }
        if (s.mtimeMs < since) continue;
        seen.add(t);
        if (left > 0) left -= read(t, left);
        if (s.size > (rest.get(t) || { at: st.off[t] || 0 }).at) all = false;
      }
      for (const t of Object.keys(st.off)) if (!seen.has(t)) { delete st.off[t]; rest.delete(t); dirty = true; }
      for (const [f, w] of Object.entries(st.last)) if (w.at < since - days * DAY) { delete st.last[f]; dirty = true; }
      caught = all;
      save(all);
      return all;
    },
    caught: () => caught,
    read: () => Object.keys(load().off).length,
    last: (f) => load().last[path.normalize(f)] || null,
    item: (cli) => load().items[cli] || null,
  };
}

// `git status --porcelain=v1 -z` → [{ path, status }] (a rename's new path; its old one is not a file to carry)
export function changedOf(z) {
  const out = [], parts = String(z || "").split("\0");
  for (let i = 0; i < parts.length; i++) {
    const e = parts[i];
    if (e.length < 4) continue;
    const status = e.slice(0, 2), p = e.slice(3);
    out.push({ path: p, status: status.trim() || status });
    if (/[RC]/.test(status)) i++;            // the old path follows — a rename in the index or the worktree (" R")
  }
  return out;
}

// Every account's session records, by transcript id (`cliSessionId`) → { id, title, account } — a session the app no
// longer lists is still named by the record its account keeps. `cache` is the caller's (file → mtime, size, the three
// fields only: a whole record is large — the second reader measured 753 records holding 58 MB — and a record's file
// that is gone leaves it).
export function everyRecord(desk, cache = new Map()) {
  const out = new Map();
  let files = [];
  try { files = fs.globSync(path.join(desk, ".config/Claude/claude-code-sessions", "*", "*", "local_*.json")); } catch { /* none */ }
  const seen = new Set(files);
  for (const f of cache.keys()) if (!seen.has(f)) cache.delete(f);
  for (const f of files) {
    try {
      const s = fs.statSync(f);
      let c = cache.get(f);
      if (!c || c.mtimeMs !== s.mtimeMs || c.size !== s.size) {
        const r = JSON.parse(fs.readFileSync(f, "utf8"));
        c = { mtimeMs: s.mtimeMs, size: s.size, cli: r && r.cliSessionId, id: r && r.sessionId, title: (r && r.title) || "" };
        cache.set(f, c);
      }
      if (c.cli && c.id) out.set(c.cli, { id: c.id, title: c.title, account: path.basename(path.dirname(path.dirname(f))) });
    } catch { /* mid-write: read again next time */ }
  }
  return out;
}

// The answer: each changed file's last writer, and the orphans among them — those whose writer this door does not
// hold. `roots`: the checkout as the sessions saw it (an absolute path each, the first the one git read);
// `held(cli)`: this door holds that session; `who(cli)`: its record of any account, or null; `index`: createWrites();
// `mtimeOf(p)`: the file's mtime in ms now, null when it is gone.
export function orphansOf({ changed, roots, index, held, who, mtimeOf = (p) => {
  try { return fs.statSync(path.join(roots[0], p)).mtimeMs; } catch { return null; }
} }) {
  const orphans = [], none = [], later = [];
  let kept = 0;
  for (const c of changed) {
    let w = null;
    for (const r of roots) {
      const x = index.last(path.join(r, c.path));
      if (x && (!w || x.at > w.at)) w = x;
    }
    if (!w) { none.push(c.path); continue; }
    if (held(w.cli)) { kept++; continue; }
    const m = mtimeOf(c.path);
    if (m === null || m > w.at + LATER_MS) { later.push(c.path); continue; }   // gone, or changed after: not its

    const rec = who(w.cli) || null;
    orphans.push({ path: c.path, status: c.status, session: rec ? rec.id : null, cli: w.cli,
                   title: rec ? rec.title : "", account: rec ? rec.account : null,
                   item: itemOf(rec && rec.title) || index.item(w.cli), at: new Date(w.at).toISOString() });
  }
  orphans.sort((a, b) => b.at.localeCompare(a.at));
  return { changed: changed.length, held: kept, unknown: none.length, unknown_paths: none.slice(0, 50),
           later: later.length, later_paths: later.slice(0, 50), orphans };
}
