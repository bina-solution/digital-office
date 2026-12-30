// refused.mjs — which providers refuse every request now, as the screen's model sheet shows them (DGO-4358, DGO-4489).
//
// The harness's `routableProviders` means «has a key», and nothing more: a provider that answers every request of this
// DGO's with a refusal stays in it. The door sees every turn's end; it keeps, per provider, the last end of this class,
// and forgets it at the first turn on that provider that ends well. While such a refusal is younger than REFUSAL_MS the
// provider is left out of the `routableProviders` THE SCREEN gets (ui.mjs models()) and named in `refusingProviders`: the
// sheet lists it as one that cannot be used now. It picks nothing: until 2026-12-27 a NEW conversation fell through to the
// next provider, and he was moved to another office's small model without a word. The owner's rule is no automatic move
// between models on a failure (msgs 3979, 4613), so the model he chose stands and the refusal is said on the screen. The
// harness's own catalog, the CLI's and the group's answers are untouched; GET /v1/models only names the refusing ones
// beside it, so that the group's relay offers none of them under another's refusal (azaria-group/relay/taps.py, DGO-3360).
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { perMinuteCap } from "./model-pick.mjs";

// the same words the screen reads as «ספק המודל סירב לבקשה» (web/app.js reasonHe; test_refused.mjs holds the two equal):
// whatever status the provider says it under — a 402, Z.ai's 429, Anthropic's 400
export const REFUSES_ALL = /^\W*(?:\w+: ?)?402\b|insufficient[ _]balance|credit balance is too low|please recharge|credits are depleted/i;
export const REFUSAL_MS = 6 * 60 * 60 * 1000;

/** What one turn's end says of the provider it ran on: "refused" (this class), "ok" (the model answered), or null —
 *  a passing failure, a key, one model's per-minute ceiling (model-pick.mjs: not the provider's refusal), a stop. */
export function verdictOf(end) {
  const r = end && end.reason, kind = typeof r === "string" ? r : r && r.kind;
  if (kind === "completed" || kind === "max-tokens") return "ok";
  const err = kind === "error" ? r.error : null;
  if (!err) return null;
  const text = `${err.code ? `${err.code}: ` : ""}${err.message || ""}`;
  return !perMinuteCap(err.message) && REFUSES_ALL.test(text) ? "refused" : null;
}

/** The last turn of a conversation's events, when it is over: its end's seq, time and verdict. A turn that began after
 *  the last end is still running — it says its own word when it ends, and the model it runs on may not be the one the
 *  earlier turn had. */
export function lastEnd(events) {
  const at = (events || []).findLastIndex((e) => e.type === "turn.end");
  if (at < 0 || events.slice(at + 1).some((e) => e.type === "turn.start")) return null;
  const end = events[at], when = Date.parse(end.at || ""), seq = Number(end.seq);
  if (!Number.isFinite(seq)) return null;                            // an end that cannot be told from the next is not noted
  return { seq, at: Number.isFinite(when) ? when : null, verdict: verdictOf(end) };
}

/** The providers that refuse, kept in memory and (with `file`) across a restart. */
export function createRefusals({ file = "", ttl = REFUSAL_MS, now = Date.now, log = () => {} } = {}) {
  const held = new Map();                                            // provider → when its last refusal was
  // provider → the last time it was known good (a turn that ended well, a new key). Ends are read conversation by
  // conversation, in no order — one's refusal of two hours ago may be read after another's answer of a minute ago, and
  // after a restart every conversation's last end is read again — so a refusal no younger than this is never taken.
  const good = new Map();
  if (file) {
    try {
      const doc = JSON.parse(readFileSync(file, "utf8"));
      for (const [id, v] of Object.entries((doc && doc.providers) || {})) if (id && Number.isFinite(v && v.at)) held.set(id, v.at);
      for (const [id, v] of Object.entries((doc && doc.good) || {})) if (id && Number.isFinite(v && v.at)) good.set(id, v.at);
    } catch (e) { if (e.code !== "ENOENT") log(`refused: ${file} was not read (${e.message}) — starting with none`); }
  }
  const rows = (map) => Object.fromEntries([...map].map(([id, at]) => [id, { at }]));
  const save = () => {
    if (!file) return;
    try {
      writeFileSync(`${file}.tmp`, `${JSON.stringify({ providers: rows(held), good: rows(good) })}\n`);
      renameSync(`${file}.tmp`, file);
    } catch (e) { log(`refused: ${file} was not written (${e.message}) — kept in memory`); }
  };
  const list = () => {
    const t = now();
    let dropped = false;
    // (a «good» older than the window guards nothing: a refusal that old would not be held either)
    for (const map of [held, good]) for (const [id, at] of map) if (t - at >= ttl) { map.delete(id); dropped = true; }
    if (dropped) save();
    return [...held.keys()].sort();
  };
  return {
    /** One turn's end on `provider`, at `when`. A refusal is kept (the newest one) unless the provider was good since;
     *  a turn that ended well AFTER it clears it; an end older than what is held changes nothing. True when the
     *  providers left out changed. */
    note(provider, verdict, when = now()) {
      if (!provider || (verdict !== "refused" && verdict !== "ok")) return false;
      const at = Number.isFinite(when) ? when : now(), cur = held.get(provider), ok = good.get(provider);
      if (verdict === "refused") {
        if (now() - at >= ttl || (ok !== undefined && ok >= at) || (cur !== undefined && cur >= at)) return false;
        held.set(provider, at);
        save();
        return true;
      }
      if (ok === undefined || ok < at) good.set(provider, at);
      const cleared = cur !== undefined && cur <= at && held.delete(provider);
      // the file is written when the list changes, and at most once a minute for a later good time alone
      if (cleared || ok === undefined || at - ok >= 60000) save();
      return cleared;
    },
    /** The provider was given a new key: what it refused under the old one is not known of the new. */
    forgive(...providers) {
      let changed = false;
      for (const id of providers) if (id) { good.set(id, now()); if (held.delete(id)) changed = true; }
      save();
      return changed;
    },
    list,
    /** The catalog as the screen gets it: the same, less the refusing providers in `routableProviders`. A catalog that
     *  names no routable list (the screen then reads every group as routable) gets one, of its groups, only when
     *  there is something to leave out. */
    forScreen(catalog) {
      const out = list();
      if (!out.length || !catalog || typeof catalog !== "object") return catalog;
      const base = Array.isArray(catalog.routableProviders) ? catalog.routableProviders
        : Array.isArray(catalog.groups) ? catalog.groups.map((g) => g && g.id).filter(Boolean) : null;
      if (!base || !base.some((id) => out.includes(id))) return catalog;
      return { ...catalog, routableProviders: base.filter((id) => !out.includes(id)), refusingProviders: base.filter((id) => out.includes(id)) };
    },
  };
}
