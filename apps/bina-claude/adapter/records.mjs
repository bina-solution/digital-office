// records.mjs — a transcript's record, read so that it can never be larger than the adapter (DGO-2188).
//
// Claude Code's transcript is one JSON object a line, and a line holds whatever the turn held: a file a tool wrote,
// a screenshot as base64, a page a tool read. Measured on the HP, 2026-11-24: the live session's transcript was
// 289 MB in 17,290 lines — the longest 26.6 MB, nine over 8 MB. The adapter parsed each whole and kept the
// arguments of every tool call among its last 3,000 events, in a container whose node heap is 259 MB (384m) —
// and died of «JavaScript heap out of memory» once a minute, 59 times in the hour after it started; at 1 GiB
// (heap 560 MB) it died just the same. A bigger heap moves the line; a record that is cut does not need one.
//
//   shrink(line)   the same JSON with every string longer than STRING_MAX cut to it (its end marked «…»). The
//                  record keeps its shape — its type, its ids, the head of each text — so everything read from it
//                  (a turn's start, a tool's call and its result) is still there. A line that is not long is
//                  returned as it is: nothing is copied.
//   bounded(v)     what an EVENT keeps of a value: every string cut to KEEP_MAX, like a tool's result already is.
//   textOf(s)      what an event keeps of a text.
export const STRING_MAX = 65536;      // a string inside a record, as it is parsed
export const KEEP_MAX = 8000;         // a string inside an event that is kept (a tool's result was always 8000)
export const TEXT_MAX = 64000;        // a message's text inside an event that is kept

const BACKSLASH = 92;

// Is the quote at `at` escaped? An odd run of backslashes before it.
function escaped(line, at, from) {
  let run = 0;
  for (let k = at - 1; k > from && line.charCodeAt(k) === BACKSLASH; k--) run++;
  return run % 2 === 1;
}

export function shrink(line, max = STRING_MAX) {
  if (line.length <= max * 2) return line;                 // no string in it can be worth cutting
  const parts = [];
  let i = 0;
  const n = line.length;
  while (i < n) {
    const open = line.indexOf('"', i);
    if (open < 0) { parts.push(line.slice(i)); break; }
    let close = open + 1;
    for (;;) {
      close = line.indexOf('"', close);
      if (close < 0 || !escaped(line, close, open)) break;
      close++;
    }
    if (close < 0) {                                       // a string that never ends: not a record — as it is,
      parts.push(line.slice(i)); break;                    // for JSON.parse to refuse (the caller skips it)
    }
    if (close - open - 1 <= max) parts.push(line.slice(i, close + 1));
    else {
      let cut = open + 1 + max;
      if (escaped(line, cut, open)) cut--;                 // never between a backslash and what it escapes
      const u = line.lastIndexOf("\\u", cut);              // …nor inside a \uXXXX
      if (u > open && cut - u < 6 && !escaped(line, u, open)) cut = u;
      parts.push(line.slice(i, cut), '…"');
    }
    i = close + 1;
  }
  return parts.join("");
}

export function textOf(s, max = TEXT_MAX) {
  return typeof s === "string" && s.length > max ? `${s.slice(0, max)}…` : s;
}

export function bounded(v, max = KEEP_MAX, depth = 0) {
  if (typeof v === "string") return v.length > max ? `${v.slice(0, max)}…` : v;
  if (!v || typeof v !== "object") return v;
  if (depth >= 8) return Array.isArray(v) ? [] : {};       // deeper than any tool's arguments: its shape, not its weight
  if (Array.isArray(v)) return v.slice(0, 200).map((x) => bounded(x, max, depth + 1));
  const out = {};
  for (const k of Object.keys(v).slice(0, 200)) out[k] = bounded(v[k], max, depth + 1);
  return out;
}

// ── how much of the model's context window a conversation uses: the ring beside the run mode (DGO-2575) ──────────────
// The owner, msg 1652: «תמפה כל מה שקלוד מציע לעזריה» — and the official app's composer has a ring beside its run mode
// (COMPOSER-MAP.md, «Context used»). The app's own record of a session (local_*.json) holds no usage, no token count and
// no window: all 88 records on the HP were read for one, 2026-11-27. Its transcript does — every answer carries the API's
// `usage` — and the app's ring is drawn from that, by a rule read from its own bundle (ion-dist.asar of 2026-10-29;
// a later app may change it, and then this follows):
//
//   used    the input of the LAST record that settles it: input_tokens + cache_read_input_tokens +
//           cache_creation_input_tokens of a main-chain answer whose sum is above 0. output_tokens is not counted (the
//           app does not, and neither does Claude Code's own used_percentage) — what the next turn sends is the input.
//   unknown a compaction (`system`/`compact_boundary`) is its compactMetadata.postTokens when that is a number above 0,
//           else not known; an API error that says the prompt was too long is not known — until the next answer.
//   window  the model's max_input_tokens in the app's live catalog (server.mjs catalog()); Claude Code's `[1m]` suffix
//           is 1,000,000 by name. A model the catalog does not hold has no window. The catalog's number is the most a
//           model CAN take, not always the window Claude Code runs it at: its own model table (the app's bundled CLI,
//           claude-code 2.1.309) gives Opus 4.6 and Sonnet 4.6 context {window: 200000, maximum_window: 1e6,
//           supports_1m_suffix} — the session runs at 200K, and 1M is opt-in, only by `[1m]` in the id (which the app
//           offers as a model of its own). So those two, by their bare id, are 200,000 (OPT_IN_1M below), or the ring
//           would say 17% where Claude Code is at 85% and about to compact.
//
// Every other record says nothing: a user line, a tool's result, a cost line, a subagent's answer (isSidechain — its
// context is its own), and a synthetic error with zero usage («API overloaded», model `<synthetic>`). Nothing is ever
// guessed: an unknown side is null, and the screen then draws no ring.
//
//   contextStep(r)          a number (the context is that from here on), null (not known from here on), or undefined
//                           (this record says nothing: what was known stays)
//   windowOf(model, models) the window of a model id, over catalog() — its entries carry `window`; null when unknown
export const ONE_M = 1000000;
// the models Claude Code runs at its default window unless `[1m]` asks for the million (its table: maximum_window set)
const OPT_IN_1M = new Set(["claude-opus-4-6", "claude-sonnet-4-6"]), DEFAULT_WINDOW = 200000;
const TOO_LONG = /prompt is too long|prompt too long/i;
const tokens = (n) => (Number.isFinite(Number(n)) && Number(n) > 0 ? Number(n) : 0);

export function contextStep(r) {
  if (!r || typeof r !== "object" || r.isSidechain) return undefined;
  if (r.type === "system" && r.subtype === "compact_boundary") {
    const m = r.compactMetadata || r.compact_metadata || {};
    const post = m.postTokens ?? m.post_tokens;
    return typeof post === "number" && post > 0 ? post : null;
  }
  if (r.type !== "assistant" || !r.message) return undefined;
  const u = r.message.usage || {};
  const sum = tokens(u.input_tokens) + tokens(u.cache_read_input_tokens) + tokens(u.cache_creation_input_tokens);
  if (sum > 0) return sum;
  if (r.isApiErrorMessage === true || (typeof r.error === "string" && r.error)) {
    const c = r.message.content;
    const text = typeof c === "string" ? c : Array.isArray(c) ? c.filter((x) => x && x.type === "text").map((x) => x.text || "").join("\n") : "";
    if (TOO_LONG.test(text)) return null;
  }
  return undefined;
}

export function windowOf(model, models) {
  if (typeof model !== "string" || !model) return null;
  if (/\[1m\]$/i.test(model)) return ONE_M;
  const m = (Array.isArray(models) ? models : []).find((x) => x && x.id === model);
  const w = m ? Number(m.window) : NaN;
  if (!(Number.isFinite(w) && w > 0)) return null;
  return OPT_IN_1M.has(model) ? Math.min(w, DEFAULT_WINDOW) : w;
}
