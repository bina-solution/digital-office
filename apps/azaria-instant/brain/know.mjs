// know.mjs — what the DGO knows about itself, held in memory and found in milliseconds (DGO-4571; the owner: «RAG מהיר …
// שאוסף את הקונטקסט היחיד והמאורגן מאופרטיבים ואובסידיאן וקונטקסט בשבריר שנייה»).
//
// TWO PLACES, both written elsewhere and only read here:
//   the operatives  apps/<app>/operatives/*.md — what can be done, and how (`when`, `inputs`, the body)
//   the vault       .generated/vault — Obsidian's own notes, compiled from the context docs and the apps' briefs
//                   (apps/obsidian/vault.yaml). It is already cut to what this DGO may hold, so nothing is filtered here.
//
// A note is cut into passages at its headings; each is found by the pieces of its words (find.mjs `pieces`, BM25), and its
// title and heading weigh more than its text. «חיפוש» is given the notes themselves (`rows`), so both find the same things.
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { pieces, readOperative } from "./find.mjs";

const PASSAGE = 900;                      // characters: what a small model reads in a blink
const K1 = 1.2, B = 0.6, HEAD = 2.5;      // BM25's two knobs, and what a word in the heading weighs beside one in the text

const files = (dir) => { const out = []; for (const e of existsSync(dir) ? readdirSync(dir, { withFileTypes: true }) : []) { const p = join(dir, e.name); if (e.isDirectory()) { if (e.name[0] !== ".") out.push(...files(p)); } else if (e.name.endsWith(".md")) out.push(p); } return out; };
const plain = (s) => s.replace(/<!--[\s\S]*?-->/g, " ").replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\[\[([^\]|]*\|)?([^\]]*)\]\]/g, "$2").replace(/[*_`>|#]+/g, " ").replace(/-{3,}/g, " ").replace(/\s+/g, " ").trim();

function saysOf(root, app) { for (const base of ["apps", "platform-base"]) try { const m = JSON.parse(readFileSync(join(root, base, app, "app.json"), "utf8")); return { title: m.title.he, summary: (m.summary || {}).he || "" }; } catch { /* not here */ } return null; }

/** Every note: {id, kind, title, app, text, at}. `root` holds apps/ and platform-base/, `vault` the compiled vault. */
export function notesOf(root, vault) {
  const out = [];
  for (const base of ["apps", "platform-base"]) for (const app of existsSync(join(root, base)) ? readdirSync(join(root, base)) : []) {
    const dir = join(root, base, app, "operatives"); if (app === "operatives" || !existsSync(dir)) continue;
    for (const p of files(dir)) { const raw = readFileSync(p, "utf8"), c = readOperative(raw); if (c && c.id) out.push({ id: `operative/${c.id}`, kind: "operative", app, title: c.he || c.title, text: `${c.when.join(" · ")}\n${raw.replace(/^---\n[\s\S]*?\n---/, "")}`, at: statSync(p).mtimeMs }); }
  }
  for (const p of files(vault)) {
    const raw = readFileSync(p, "utf8").replace(/^---\n[\s\S]*?\n---/, ""), name = relative(vault, p).slice(0, -3), app = (/^Apps\/(.+)$/.exec(name) || [])[1] || "", said = app ? saysOf(root, app) : null;
    // an app's brief is in English; what the app is called and does, in Hebrew, is its own declaration's
    out.push({ id: `note/${name}`, kind: "note", app, title: said ? said.title : name.split("/").pop(), text: (said ? `# ${said.title}\n${said.title}. ${said.summary}\n` : "") + raw, at: statSync(p).mtimeMs });
  }
  return out;
}

/** A note → its passages: cut at headings, and a long part at its paragraphs. */
export function passagesOf(note) {
  const out = []; let head = "", buf = "";
  const put = () => { const t = plain(buf); if (t.length > 20) out.push({ note, head: plain(head), text: t }); buf = ""; };
  let code = false;
  for (const line of note.text.split("\n")) {
    if (/^\s*```/.test(line)) code = !code;
    const h = !code && /^#{1,4}\s+(.*)$/.exec(line); if (h) { put(); head = h[1]; continue; }
    if (buf.length + line.length > PASSAGE && buf.length > PASSAGE / 3) put();
    buf += line.slice(0, 4 * PASSAGE) + "\n";
  }
  put(); return out;
}

const breath = () => new Promise((ok) => setImmediate(ok));
/** The notes → what finds in them. Built a few passages at a time, so a sentence that comes meanwhile is still answered at once. */
export async function knowledge(notes) {
  const all = notes.flatMap(passagesOf), post = new Map(), N = all.length, len = new Float32Array(N); let sum = 0;
  for (let i = 0; i < N; i++) {
    const p = all[i], tf = new Map(), add = (t, w) => { for (const x of pieces(t)) if (x[0] !== "b") tf.set(x, (tf.get(x) || 0) + w); };
    add(p.text, 1); add(`${p.note.title} ${p.head}`, HEAD);
    for (const [x, n] of tf) { len[i] += n; let r = post.get(x); if (!r) post.set(x, r = []); r.push(i, n); } sum += len[i];
    if (i % 4 === 3) await breath();
  }
  const mean = sum / (N || 1);
  /** The passages nearest a question, at most two of one note: [{id, kind, app, title, head, text, score}] */
  function find(q, n = 5) {
    const got = new Float32Array(N), seen = new Map(), out = [];
    for (const x of new Set(pieces(q))) { const r = post.get(x); if (!r) continue; const df = r.length / 2, idf = Math.log(1 + (N - df + 0.5) / (df + 0.5)) * (x[0] === "w" ? 2 : 0.5); for (let j = 0; j < r.length; j += 2) { const i = r[j], f = r[j + 1]; got[i] += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * len[i] / mean)); } }
    for (const i of [...got.keys()].filter((i) => got[i] > 0).sort((a, b) => got[b] - got[a])) {
      const p = all[i], k = seen.get(p.note.id) || 0; if (k > 1) continue; seen.set(p.note.id, k + 1);
      out.push({ id: p.note.id, kind: p.note.kind, app: p.note.app, title: p.note.title, head: p.head, text: p.text, score: +got[i].toFixed(1) }); if (out.length >= n) break;
    }
    return out;
  }
  const rows = () => notes.map((n) => ({ id: n.id, kind: n.kind, app: n.app, title: n.title, text: plain(n.text).slice(0, 20000), at: new Date(n.at).toISOString() }));
  return { find, rows, notes: notes.length, passages: N };
}
