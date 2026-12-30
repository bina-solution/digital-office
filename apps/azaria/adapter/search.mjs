// search.mjs — what was said in every conversation, found by its words (DGO-3360, requirement r21). The harness ships its
// own full-text search switched off: on, it would index 575 MB of packed logs inside the live process, and it matches
// whole words only («חשבונית» never finds «החשבונית»). This one runs in a process of its own (the build at the lowest priority),
// keeps only what a person or an agent SAID (no tool output, no reasoning), and finds a part of a word.
//
//   createSearch({ home, log }) → { search(query, {ids, limit}) → { items: [{sessionId, title?, at, who, seq, snippet, hits}],
//     hasMore, pending }, warm() }. `ids`: Azaria's own conversations a person has in his list — another is never shown; the
//     Claude apps' are those of the lists Azaria keeps (kept.mjs), whether the app is up or not. `pending`: conversations
//     whose newest words are not in the index yet — said, never hidden
//   node search.mjs build <home> <ms>   |   node search.mjs find <home>  (stdin: {query, ids, limit})   → one JSON line
//
// ONE writer: `build`, and one at a time. A question only reads, so it never waits for the writer nor fails beside it.
// The index is a copy: $DSH_HOME/cache/search.db. A conversation that is gone from the disk is gone from it at the next
// build, and a file that is broken, or of another version, is thrown away and built again.
import { spawn } from "node:child_process";
import { chmodSync, createReadStream, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { createZstdDecompress } from "node:zlib";

// PIECE: one row of the index. MOST: what one conversation may hold in the memory of the build — past it the oldest words go
const VERSION = 1, BUILD_MS = 15 * 60000, FRESH_MS = 2500, PIECE = 20000, MOST = 12e6;

export function createSearch({ home, log = () => {}, run = runProcess, fresh = FRESH_MS }) {
  let building = null;
  // the index, brought up to date behind everything else
  function warm() {
    building ||= run(["build", home, String(BUILD_MS)], "", BUILD_MS + 60000)
      .then((r) => { if (r.error) log(`search: ${r.error}`); }, (e) => log(`search: ${e.message}`)).finally(() => { building = null; });
    return building;
  }
  async function search(query, { ids = null, limit = 20 } = {}) {
    // what was said a moment ago is read first, when that is quick; a long build goes on, and the question does not wait for it
    let t; await Promise.race([warm(), new Promise((r) => { t = setTimeout(r, fresh); })]); clearTimeout(t);
    const r = await run(["find", home], JSON.stringify({ query, limit, ids: ids && [...ids] }), 30000);
    if (r.error) throw Object.assign(new Error(r.error), { status: 502, code: "search" });
    return r;
  }
  return { search, warm };
}

export function runProcess(args, input, most) {
  return new Promise((resolve, reject) => {
    // the build gives way to everything; a question has a person waiting, so it runs like any other
    // process (at 19, with the machine at load 60, one was killed at its limit: 2026-12-29)
    const node = [process.execPath, "--no-warnings", "--max-old-space-size=384", fileURLToPath(import.meta.url), ...args];
    const [cmd, ...rest] = args[0] === "build" ? ["nice", "-n", "19", ...node] : node;
    const p = spawn(cmd, rest, { stdio: ["pipe", "pipe", "pipe"], env: { PATH: process.env.PATH } });
    let out = "", err = "";
    let late = false;
    const t = setTimeout(() => { late = true; p.kill("SIGKILL"); }, most);
    p.stdin.on("error", () => {}); p.stdin.end(input);
    p.stdout.on("data", (d) => { out += d; }); p.stderr.on("data", (d) => { err = (err + d).slice(-400); });
    p.on("error", (e) => { clearTimeout(t); reject(e); });
    p.on("close", (code) => {
      clearTimeout(t);
      try { resolve(JSON.parse(out)); } catch { reject(new Error(late ? `the search did not end in ${Math.round(most / 1000)} s` : `the search process ended ${code}: ${err.trim() || "nothing said"}`)); }
    });
  });
}

// ── the process ────────────────────────────────────────────────────────────────────────────────────────────────────────
const ls = (d) => { try { return readdirSync(d, { withFileTypes: true }); } catch { return []; } };

// every conversation on the disk: the harness's own (the newest format of each), and Azaria's copies of the Claude apps'
function files(home) {
  const out = new Map(), sessions = path.join(home, "sessions"), claude = path.join(home, "claude");
  const add = (id, file) => { try { const s = statSync(file); out.set(id, { id, file, stamp: `${path.basename(file)} ${s.size} ${Math.round(s.mtimeMs)}`, at: s.mtimeMs }); } catch { /* gone meanwhile */ } };
  for (const w of ls(sessions)) if (w.isDirectory()) for (const s of ls(path.join(sessions, w.name))) if (s.isDirectory()) {
    const log = ls(path.join(sessions, w.name, s.name)).map((f) => [f.name, /^session\.v(\d+)\.jsonl(\.zstd)?$/.exec(f.name)]).filter(([, m]) => m).sort((a, b) => b[1][1] - a[1][1])[0];
    if (log) add(s.name, path.join(sessions, w.name, s.name, log[0]));
  }
  for (const f of ls(claude)) if (/^local_.*\.json$/.test(f.name)) add(f.name.slice(0, -5), path.join(claude, f.name));
  return [...out.values()].sort((a, b) => b.at - a.at);
}

// the conversations of the Claude apps' lists, as Azaria keeps them: id → title
function claudes(home) {
  const out = new Map();
  for (const f of ls(path.join(home, "claude"))) if (/^list-.*\.json$/.test(f.name)) {
    try { for (const r of JSON.parse(readFileSync(path.join(home, "claude", f.name), "utf8")).rows || []) if (r?.id) out.set(r.id, r.title || null); } catch { /* being written */ }
  }
  return out;
}

const words = (blocks) => (typeof blocks === "string" ? blocks : (Array.isArray(blocks) ? blocks : []).filter((b) => b?.type === "text" && typeof b.text === "string").map((b) => b.text).join("\n"));

// what was said in it: [seq, ms, who, text]; a person's words and the agent's, nothing a tool or a plugin wrote
export async function said(file, most = MOST) {
  const out = []; let size = 0, from = 0;
  const put = (seq, at, who, text) => {
    const t = String(text || "").replace(/\s+/g, " ").trim();
    for (let i = 0; i < t.length; i += PIECE) { const piece = t.slice(i, i + PIECE); out.push([seq ?? 0, at || 0, who, piece]); size += piece.length; }
    while (size > most && from < out.length - 1) { size -= out[from][3].length; out[from++] = null; }
  };
  if (file.endsWith(".json")) {
    for (const e of JSON.parse(readFileSync(file, "utf8")).events || []) {
      if (e.type === "user" && (!e.source || e.source === "user")) put(e.seq, Date.parse(e.at), "user", e.text);
      else if (e.type === "assistant") put(e.seq, Date.parse(e.at), "assistant", e.text);
    }
    return out.slice(from);
  }
  const raw = createReadStream(file), input = file.endsWith(".zstd") ? raw.pipe(createZstdDecompress()) : raw;
  raw.on("error", (e) => input.destroy(e));
  try {
    for await (const line of createInterface({ input, crlfDelay: Infinity })) {
      if (!line.startsWith('{"type":"user/message"') && !line.startsWith('{"type":"assistant/message"')) continue;
      let e; try { e = JSON.parse(line); } catch { continue; }                 // the line a crash cut
      const d = e.data || {};
      if (e.type === "assistant/message") put(e.seq, e.time, "assistant", words(d.message?.content));
      else if (!d.source?.kind || d.source.kind === "user") put(e.seq, e.time, "user", words(d.content || d.message?.content));
    }
  } catch (e) { if (!/^(ERR_ZSTD|ZSTD_|Z_BUF|ERR_STREAM_PREMATURE)/.test(e.code || "")) throw e; }   // still being written: what is whole counts
  return out.slice(from);
}

const DB = (home) => path.join(home, "cache", "search.db");
const broken = (e) => [11, 26].includes(e?.errcode) || /malformed|not a database/i.test(e?.message || "");
const version = (db) => db.prepare("PRAGMA user_version").get().user_version;

async function openToWrite(home) {
  const { DatabaseSync } = await import("node:sqlite"), file = DB(home);
  mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const open = () => { const db = new DatabaseSync(file); chmodSync(file, 0o600); db.exec("PRAGMA busy_timeout=5000; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"); return db; };
  let db;
  try { db = open(); if (version(db) === VERSION) return db; db.close(); } catch (e) { if (!broken(e)) throw e; try { db?.close(); } catch { /* it never opened */ } }
  for (const end of ["", "-wal", "-shm"]) rmSync(file + end, { force: true });
  db = open();
  db.exec(`BEGIN IMMEDIATE;
    CREATE TABLE talk (id TEXT PRIMARY KEY, stamp TEXT NOT NULL, first INTEGER, last INTEGER);
    CREATE VIRTUAL TABLE said USING fts5(text, id UNINDEXED, seq UNINDEXED, at UNINDEXED, who UNINDEXED, tokenize='trigram');
    PRAGMA user_version=${VERSION}; COMMIT`);
  return db;
}

const behindOf = (db, now) => { const kept = new Map(db.prepare("SELECT id, stamp FROM talk").all().map((r) => [r.id, r.stamp])); return { kept, behind: now.filter((f) => kept.get(f.id) !== f.stamp) }; };

// bring it up to date, newest conversation first, until the time given is over → how many are still behind
export async function refresh(db, home, budget) {
  const t0 = Date.now(), now = files(home), { kept, behind } = behindOf(db, now);
  const drop = db.prepare("DELETE FROM said WHERE rowid BETWEEN ? AND ?"), forget = db.prepare("DELETE FROM talk WHERE id=?");
  const add = db.prepare("INSERT INTO said(text, id, seq, at, who) VALUES (?,?,?,?,?)"), note = db.prepare("INSERT INTO talk VALUES (?,?,?,?)");
  // its rows are one run of row numbers, so taking them out reads nothing else
  const put = (id, stamp, rows) => {
    db.exec("BEGIN IMMEDIATE");
    try {
      const old = db.prepare("SELECT first, last FROM talk WHERE id=?").get(id);
      if (old) { if (old.last) drop.run(old.first, old.last); forget.run(id); }
      if (stamp) { let first = 0, last = 0; for (const [seq, at, who, text] of rows) { last = Number(add.run(text, id, seq, at, who).lastInsertRowid); first ||= last; } note.run(id, stamp, first, last); }
      db.exec("COMMIT");
    } catch (e) { db.exec("ROLLBACK"); throw e; }
  };
  const here = new Set(now.map((f) => f.id));
  for (const id of kept.keys()) if (!here.has(id)) put(id, null, []);          // deleted there: deleted here, always
  const mark = db.prepare("INSERT INTO talk VALUES (?,?,0,0) ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp");   // its rows stay
  let done = 0;
  for (const f of behind) {
    if (Date.now() - t0 >= budget) break;
    // noted as being read, and how many times: one whose reading was cut is read again, and one that brings this process
    // down three times is left as it was known
    const before = kept.get(f.id) || "", tries = before.endsWith(` ${f.stamp}`) ? Number(/^try(\d) /.exec(before)?.[1]) || 0 : 0;
    mark.run(f.id, tries >= 3 ? f.stamp : `try${tries + 1} ${f.stamp}`);
    if (tries >= 3) { done++; continue; }
    let rows = null; try { rows = await said(f.file); } catch { /* unreadable now: tried again at the next build */ }
    if (rows) put(f.id, f.stamp, rows);
    done++;
  }
  return behind.length - done;
}

// every word of the question, in one message; a word shorter than the index's three letters is looked for in the rows
export function find(db, query, { titles, limit = 20 }) {
  const parts = String(query).normalize("NFC").split(/\s+/).filter(Boolean).slice(0, 12), long = parts.filter((p) => [...p].length >= 3), short = parts.filter((p) => [...p].length < 3);
  if (!parts.length) return { items: [], hasMore: false };
  const where = [...(long.length ? ["said MATCH ?"] : []), ...short.map(() => "instr(lower(text), lower(?)) > 0")].join(" AND ");
  const args = [...(long.length ? [long.map((p) => `"${p.replace(/"/g, '""')}"`).join(" AND ")] : []), ...short];
  // every conversation that has them, newest first; only then the ones he may see are counted
  const seen = db.prepare(`SELECT id, max(at) AS at, count(*) AS hits, rowid AS r FROM said WHERE ${where} GROUP BY id ORDER BY at DESC`).all(...args).filter((r) => !titles || titles.has(r.id));
  const one = db.prepare("SELECT text, who, seq FROM said WHERE rowid=?");
  return { hasMore: seen.length > limit, items: seen.slice(0, limit).map((r) => {
    const m = one.get(r.r), title = titles?.get(r.id);
    return { sessionId: r.id, ...(title ? { title } : {}), at: r.at ? new Date(r.at).toISOString() : null, who: m.who, seq: m.seq, snippet: around(m.text, long[0] || parts[0]), hits: r.hits };
  }) };
}
function around(text, word, wide = 70) {
  const at = Math.max(0, text.toLowerCase().indexOf(word.toLowerCase())), from = Math.max(0, at - wide), to = Math.min(text.length, at + word.length + wide);
  return `${from ? "…" : ""}${text.slice(from, to).trim()}${to < text.length ? "…" : ""}`;
}

async function answer(home, { query, ids, limit }) {
  const now = files(home), nothing = { items: [], hasMore: false, pending: now.length };
  if (!existsSync(DB(home))) return nothing;
  const { DatabaseSync } = await import("node:sqlite");
  try {
    const db = new DatabaseSync(DB(home), { readOnly: true }); db.exec("PRAGMA busy_timeout=5000");
    if (version(db) !== VERSION) return nothing;                                // being made
    const titles = ids ? new Map([...ids.map((id) => [id, null]), ...claudes(home)]) : null;
    return { ...find(db, query, { titles, limit }), pending: behindOf(db, now).behind.length };
  } catch (e) { if (broken(e) || /no such table/.test(e.message)) return nothing; throw e; }   // the next build makes it anew
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [verb, home, budget] = process.argv.slice(2);
  try {
    let got;
    if (verb === "build") { const db = await openToWrite(home); got = { pending: await refresh(db, home, Number(budget)) }; db.close(); }
    else got = await answer(home, JSON.parse(readFileSync(0, "utf8")));
    console.log(JSON.stringify(got));
  } catch (e) {
    if (verb === "build" && broken(e)) for (const end of ["", "-wal", "-shm"]) rmSync(DB(home) + end, { force: true });
    console.log(JSON.stringify({ error: String(e?.message || e) })); process.exitCode = 1;
  }
}
