// usage-cost.mjs — what a Claude session cost: its tokens at the API's list prices, and its share of the subscription
// (DGO-3630, msg 5683: «ביחס לטוקנים, למחיר של התוכנית ולכמות שמקבלים, אפשר לחשב את המחיר»).
//
// The office runs Claude on a subscription, so no request has a price of its own: the desk said «through Claude
// (subscription)» and nothing more (DGO-3507). Two figures are computed instead, both from what the app itself keeps:
//
//   api   the tokens of every answer in the session's transcript (its subagents' too) at the API's list price for the
//         model that answered — what the same work would have cost on the API. Claude Code writes ONE answer as a line
//         per content block, each line with the same message id and the same usage (measured on the HP 2026-12-17:
//         up to 7 lines, always adjacent, never different), so an answer is counted once.
//   plan  what that work took out of the subscription: the plan's price times the part of its quota the work used.
//         The app shows how much of the week's limit is used (its own history, a sample every ~15 minutes: `sd`); the
//         transcripts say what the tokens spent between two samples cost at the API. Over the climbs of the last
//         WINDOW_MS, API dollars per 1 % of the week is their ratio, the week's quota is 100 of them, and an API dollar
//         costs the plan's week price over that quota. A reset (the figure drops) is no climb. Usage of the same
//         account elsewhere (claude.ai, another machine) climbs the figure with no transcript here, so the quota is
//         read smaller and the share larger — an estimate, said as one.
//
// The plan's price is the owner's to state (BINA_CLAUDE_PLAN / BINA_CLAUDE_PLAN_USD — O7 on DGO-3571). Until he does,
// the public price of the plan the app's own figures point to: no 5-hour figure in the app's history for the last
// 7 days is Ultra (the one plan with «No 5-hour limit», claude.com/pricing), else Max — said as an estimate, with why.
import fs from "node:fs";
import { StringDecoder } from "node:string_decoder";
import { shrink } from "./records.mjs";

export const PRICES_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing";
export const PLANS_SOURCE = "https://claude.com/pricing";

// $ per million tokens, read from PRICES_SOURCE on 2026-12-17: input, output, the cache-read multiplier of the input,
// and fast mode's own input and output. A 5-minute cache write is 1.25× the input and a 1-hour one 2× (the page's
// «Prompt caching»); the multipliers apply on top of fast mode's prices too.
const row = (i, o, r = 0.1, fast = null) => ({ i, o, r, fast });
const PRICES = {
  "claude-fable-5-2": row(8, 40, 0.025, [16, 80]), "claude-mythos-5-2": row(8, 40, 0.025, [16, 80]),
  "claude-fable-5-1": row(10, 50, 0.025), "claude-mythos-5-1": row(10, 50, 0.025),
  "claude-fable-5": row(10, 50), "claude-mythos-5": row(10, 50),
  "claude-opus-5-5": row(4, 20, 0.05, [8, 40]), "claude-opus-5": row(5, 25, 0.1, [10, 50]),
  "claude-opus-4-8": row(5, 25), "claude-opus-4-7": row(5, 25), "claude-opus-4-6": row(5, 25), "claude-opus-4-5": row(5, 25),
  "claude-opus-4-1": row(15, 75), "claude-opus-4": row(15, 75),
  "claude-sonnet-5-5": row(2, 10, 0.05), "claude-sonnet-5": row(2, 10),
  "claude-sonnet-4-6": row(3, 15), "claude-sonnet-4-5": row(3, 15), "claude-sonnet-4": row(3, 15),
  "claude-haiku-5-5": row(0.1, 0.5), "claude-haiku-4-5": row(1, 5),
};
// Haiku 5.5 is priced by its prompt: over 100,000 tokens (input, cache reads and writes together) a request pays these
const LONG = { "claude-haiku-5-5": { over: 100000, i: 0.5, o: 2.5 } };
const SEARCH_USD = 10 / 1000;   // web search; a web fetch costs only its tokens
const US_ONLY = 1.1;            // inference_geo "us"

// a model id as the price table names it: no date suffix, no `[1m]`, no platform prefix
export function modelKey(model) {
  return String(model || "").toLowerCase().replace(/\[1m\]$/, "").replace(/^(anthropic\.|us\.anthropic\.)/, "")
    .replace(/@.*$/, "").replace(/-\d{8}$/, "");
}

// USD of one answer's usage at the list price; null for a model the table does not price (never guessed)
export function usdOf(model, u) {
  const p = PRICES[modelKey(model)];
  if (!p || !u || typeof u !== "object") return null;
  const n = (v) => (Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : 0);
  const c = u.cache_creation && typeof u.cache_creation === "object" ? u.cache_creation : null;
  const w1h = c ? n(c.ephemeral_1h_input_tokens) : 0;
  // a write the breakdown does not place is a 5-minute one, the API's default
  const w5m = c ? Math.max(n(c.ephemeral_5m_input_tokens), n(u.cache_creation_input_tokens) - w1h) : n(u.cache_creation_input_tokens);
  const input = n(u.input_tokens), read = n(u.cache_read_input_tokens);
  let [i, o] = u.speed === "fast" && p.fast ? p.fast : [p.i, p.o];
  const long = LONG[modelKey(model)];
  if (long && input + read + w5m + w1h > long.over) [i, o] = [long.i, long.o];
  const tokens = (input * i + w5m * i * 1.25 + w1h * i * 2 + read * i * p.r + n(u.output_tokens) * o) / 1e6;
  const search = u.server_tool_use && typeof u.server_tool_use === "object" ? n(u.server_tool_use.web_search_requests) : 0;
  return tokens * (u.inference_geo === "us" ? US_ONLY : 1) + search * SEARCH_USD;
}

// ── the transcripts, each read on from where it stopped ──────────────────────────────────────────────────────────────
export const BUCKET_MS = 300000;            // what every transcript spent, per 5 minutes
const KEEP_MS = 8 * 24 * 3600000;
const SAME = 16;                            // the last answers of a transcript, so its repeated lines count once

export function createTally({ chunk = 4 << 20 } = {}) {
  const files = new Map();                  // transcript → {offset, rest, decoder, last, usd, unpriced}
  const buckets = new Map();                // 5-minute slot (ms) → USD

  const stateOf = (file) => {
    let st = files.get(file);
    if (!st) files.set(file, st = { offset: 0, rest: "", decoder: new StringDecoder("utf8"), last: [], usd: 0, unpriced: new Set() });
    return st;
  };

  function line(st, s) {
    if (!s.includes('"assistant"') || !s.includes('"usage"')) return;
    let r;
    try { r = JSON.parse(shrink(s)); } catch { return; }
    const m = r && r.type === "assistant" && r.message;
    if (!m || !m.usage || r.isApiErrorMessage === true) return;
    const id = `${m.id || ""}|${r.requestId || ""}`;
    if (id !== "|") {
      if (st.last.includes(id)) return;
      st.last.push(id);
      if (st.last.length > SAME) st.last.shift();
    }
    const usd = usdOf(m.model, m.usage);
    if (usd === null) {
      if (m.model && m.model !== "<synthetic>") st.unpriced.add(String(m.model));
      return;
    }
    if (!(usd > 0)) return;
    st.usd += usd;
    const t = Date.parse(r.timestamp || "");
    if (Number.isFinite(t)) buckets.set(t - (t % BUCKET_MS), (buckets.get(t - (t % BUCKET_MS)) || 0) + usd);
  }

  // what `file` holds past what was read, `budget` bytes at most; the bytes read. A file that shrank was rewritten:
  // read again from its start (its old figure goes, its slots stay — a rewrite of a transcript was never measured).
  function read(file, budget = Infinity) {
    const st = stateOf(file);
    let used = 0, fd;
    try {
      const size = fs.statSync(file).size;
      if (size < st.offset) Object.assign(st, { offset: 0, rest: "", decoder: new StringDecoder("utf8"), last: [], usd: 0 });
      if (size <= st.offset) return 0;
      fd = fs.openSync(file, "r");
      while (st.offset < size && used < budget) {
        const buf = Buffer.alloc(Math.max(1, Math.min(chunk, size - st.offset, budget - used)));
        const n = fs.readSync(fd, buf, 0, buf.length, st.offset);
        if (!n) break;
        st.offset += n;
        used += n;
        const more = st.decoder.write(n < buf.length ? buf.subarray(0, n) : buf);
        if (!more.includes("\n")) { st.rest += more; continue; }   // a long line is joined once, at its end (server.mjs readOn)
        const lines = (st.rest + more).split("\n");
        st.rest = lines.pop();
        for (const s of lines) if (s) line(st, s);
      }
    } catch { /* gone or unreadable now: the next read goes on from where this one stopped */ }
    finally { if (fd !== undefined) try { fs.closeSync(fd); } catch {} }
    return used;
  }

  const done = (file) => { try { return fs.statSync(file).size <= stateOf(file).offset; } catch { return true; } };

  return {
    read,
    // a session's figure over its transcripts: null while one of them is not read to its end within `budget`
    session(list, budget = Infinity) {
      let usd = 0, left = budget;
      const unpriced = new Set();
      for (const f of list) {
        left -= read(f, left);
        if (!done(f)) return null;
        const st = stateOf(f);
        usd += st.usd;
        for (const m of st.unpriced) unpriced.add(m);
      }
      return { usd, unpriced: [...unpriced] };
    },
    // the transcripts written since `since`, `budget` bytes in all — true once every one is read to its end
    pump(list, since, budget) {
      let left = budget, all = true;
      for (const f of list) {
        let mtime;
        try { mtime = fs.statSync(f).mtimeMs; } catch { continue; }
        if (mtime < since) continue;
        if (left > 0) left -= read(f, left);
        if (!done(f)) all = false;
      }
      for (const k of buckets.keys()) if (k < Date.now() - KEEP_MS) buckets.delete(k);
      return all;
    },
    // USD of every transcript read, from `from` to `to` (ms), by whole 5-minute slots: from the one `from` falls in to
    // the one before `to`'s — so back-to-back spans never count a slot twice
    spent(from, to) {
      const lo = from - (from % BUCKET_MS), hi = to - (to % BUCKET_MS);
      let usd = 0;
      for (const [k, v] of buckets) if (k >= lo && k < hi) usd += v;
      return usd;
    },
  };
}

// ── the subscription ─────────────────────────────────────────────────────────────────────────────────────────────────
export const WINDOW_MS = 72 * 3600000;
const WEEK_DAYS = 7, YEAR_DAYS = 365.25;
export const PLANS = { pro: { name: "Pro", month_usd: 20 }, max: { name: "Max", month_usd: 100 }, ultra: { name: "Ultra", month_usd: 200 } };

// the plan's monthly price: the declared one, else the public price of the plan the app's history points to —
// `samples` [{t, sd, fh}] of the account's organization, oldest first; null with no sample at all (nothing to go by)
export function planPrice(declared, samples, now = Date.now()) {
  const usd = Number(declared && declared.month_usd);
  if (Number.isFinite(usd) && usd > 0) return { name: (declared && declared.name) || null, month_usd: usd, estimate: false, why: "declared" };
  const week = (samples || []).filter((s) => s && s.t > now - WEEK_DAYS * 24 * 3600000 && s.t <= now + 300000);
  if (!week.length) return null;
  const five = week.some((s) => typeof s.fh === "number");
  return { ...(five ? PLANS.max : PLANS.ultra), estimate: true, why: five ? "five-hour-limit" : "no-five-hour-limit" };
}

// What an API dollar costs out of the subscription, from the week's figure the app sampled and the API dollars the
// transcripts say were spent between the samples (`spent(from, to)`); null below `minPct` points of climb — a figure
// in whole percents says too little about a smaller one.
export function rateFrom(samples, spent, monthUsd, { now = Date.now(), window = WINDOW_MS, minPct = 10 } = {}) {
  const s = (samples || []).filter((x) => x && typeof x.sd === "number" && x.t >= now - window && x.t <= now + 300000)
    .sort((a, b) => a.t - b.t);
  let pct = 0, api = 0;
  for (let k = 1; k < s.length; k++) {
    if (s[k].sd < s[k - 1].sd) continue;                  // a reset: no climb
    pct += s[k].sd - s[k - 1].sd;
    api += spent(s[k - 1].t, s[k].t);
  }
  if (pct < minPct || !(api > 0) || !(monthUsd > 0)) return null;
  const quota = api / pct * 100;                          // the week's limit, in API dollars
  const weekUsd = monthUsd * 12 * WEEK_DAYS / YEAR_DAYS;
  return { per_api_usd: weekUsd / quota, quota_week_usd: quota, climbed_pct: pct, api_usd: api, from_ms: s[0].t, to_ms: s[s.length - 1].t };
}
