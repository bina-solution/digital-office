// find.mjs — «עזריה ברגע»: from a sentence to the few acts it may mean, in memory, with no model and no request (DGO-4571).
//
// THE CARDS are what the DGO already says about itself, never a second list: every operative (apps/<app>/operatives/*.md:
// its `when`, its Hebrew title, its `inputs`) and the player's keys, which have no operative of their own (acts.mjs KEYS).
// Read once when the engine is lit, and again when a file changes.
//
// THE MATCH is by the pieces of words, as «עזריה בגוף» reads (web/body.js): 3–5 letters of each word, so «תשמיע» and
// «השמע», «בטרייה» and «הסוללה», meet as far as Hebrew lets them; a rare piece weighs more than a common one (BM25).
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { join } from "node:path";

const FINAL = { "ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ" };
export const wordsOf = (text) => (String(text || "").toLowerCase().normalize("NFKD").replace(/[\u0591-\u05c7'’`׳"״]/g, "")
  .match(/[a-z]+|[\u05d0-\u05ea]+|\d+/g) || []).map((w) => w.replace(/[ךםןףץ]/g, (c) => FINAL[c]));

export function pieces(text) {
  const out = [], w = wordsOf(text);
  for (let i = 0; i < w.length; i++) {
    const x = w[i];
    out.push("w" + x); if (i) out.push("b" + w[i - 1] + " " + x);
    if (/^[\u05d0-\u05ea]/.test(x) && x.length > 3 && "והבכלמשת".includes(x[0])) out.push("w" + x.slice(1));
    const y = "<" + x + ">"; for (let k = 3; k <= 4; k++) for (let j = 0; j + k <= y.length; j++) out.push("g" + y.slice(j, j + k));
  }
  return out;
}

// one operative's front matter: the few fields a card needs (the whole contract is apps/operatives/README.md)
export function readOperative(text) {
  const head = (/^---\n([\s\S]*?)\n---/.exec(text) || [])[1]; if (!head) return null;
  const one = (k) => ((new RegExp(`^${k}:[ \\t]*(.*)$`, "m").exec(head) || [])[1] || "").trim();
  const when = ((/^when:\n((?:[ \t]+- .*\n?)+)/m.exec(head) || [])[1] || "").split("\n").map((l) => l.replace(/^\s+- /, "").replace(/^["'](.*)["']$/, "$1").trim()).filter(Boolean);
  const inputs = {}; for (const m of (one("inputs").match(/^\{([\s\S]*)\}$/) || ["", ""])[1].matchAll(/(\w+):\s*"([^"]*)"/g)) inputs[m[1]] = m[2];
  return { id: one("id"), title: one("title"), he: one("title_he"), when, inputs, acts: one("acts") === "true", people: one("reaches_people") === "true" };
}

export const KEYS = [
  { id: "music.pause", title: "Stop the music", he: "עצירת המוזיקה", when: ["תעצור את המוזיקה", "תפסיק את השיר", "תכבה את המוזיקה", "די עם השיר"], inputs: {}, acts: true },
  { id: "music.resume", title: "Go on with the music that was stopped", he: "המשך המוזיקה", when: ["תמשיך את המוזיקה", "תמשיך לנגן", "תחזיר את המוזיקה"], inputs: {}, acts: true },
  { id: "music.next", title: "The next song", he: "השיר הבא", when: ["תעביר לשיר הבא", "השיר הבא", "תדלג על השיר"], inputs: {}, acts: true },
  { id: "music.previous", title: "The previous song", he: "השיר הקודם", when: ["תחזור לשיר הקודם", "השיר הקודם"], inputs: {}, acts: true },
];

export function cardsOf(root) {
  const out = [...KEYS];
  for (const base of ["apps", "platform-base"]) for (const app of existsSync(join(root, base)) ? readdirSync(join(root, base)) : []) {
    const dir = join(root, base, app, "operatives"); if (app === "operatives" || !existsSync(dir)) continue;
    for (const f of readdirSync(dir)) if (f.endsWith(".md")) { const c = readOperative(readFileSync(join(dir, f), "utf8")); if (c && c.id) out.push({ ...c, app }); }
  }
  return out;
}

export function indexOf(cards) {
  const rows = []; // one row a phrase: a card is as near as its nearest phrase
  cards.forEach((c, at) => { for (const p of [...c.when, c.he]) if (p) rows.push({ at, set: new Set(pieces(p)) }); });
  const df = new Map(); for (const r of rows) for (const p of r.set) df.set(p, (df.get(p) || 0) + 1);
  const idf = (p) => Math.log(1 + rows.length / (df.get(p) || 0.5));
  const post = new Map(); rows.forEach((r, i) => { r.len = Math.sqrt([...r.set].reduce((s, p) => s + idf(p) ** 2, 0)); for (const p of r.set) { if (!post.has(p)) post.set(p, []); post.get(p).push(i); } });
  return { cards, find(text, n = 5) {
    const q = new Set(pieces(text)), got = new Map(); let len = 0;
    for (const p of q) { const w = idf(p) ** 2; len += w; for (const i of post.get(p) || []) got.set(i, (got.get(i) || 0) + w); }
    const best = new Map(); for (const [i, s] of got) { const v = s / (rows[i].len * Math.sqrt(len) || 1); if (v > (best.get(rows[i].at) || 0)) best.set(rows[i].at, v); }
    return [...best].sort((a, b) => b[1] - a[1]).slice(0, n).map(([at, sure]) => ({ ...cards[at], sure: +sure.toFixed(3) }));
  } };
}
