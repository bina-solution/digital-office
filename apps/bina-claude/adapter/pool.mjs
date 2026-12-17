// pool.mjs — a warm pool of primed Claude Desktop sessions (DGO-3349, the owner's msgs 3911 and 4728).
//
// WHY. A new conversation in the app is the slowest step there is: measured on the Dell 2026-12-14, the drive's part
// is ~6 s and the app's own is ~34 s (a scratch workspace, the session's process, its MCP servers), 40–72 s in all,
// while a message to a session whose process is up takes 1–3 s. So the door opens sessions IN ADVANCE, each primed with
// one short message, and a new conversation is the next message of one of them. A taken session is the caller's from
// then on; the pool itself never answers anyone, and its sessions are not shown in the door's list until taken.
//
// SIZE, from memory: the app's container (4 GiB on the Dell) is the limit, never the machine's — target =
// min(most, floor((room − floor) / per)), room = the container's memory.max less what it cannot give back (its charge
// less reclaimable cache, server.mjs memOf), read each round; none while the door calls the container short (its room
// or its swap, boxOf). Nothing here relies on anything being ended to make room: a primed session's process is
// counted in that room like any other.
// RETIRED, never by age: a primed session costs only its idle process, and ending one from here is not possible — the
// app's AppArmor refuses every signal to its children (issues/the-live-session-cap-cannot-end-…) — while the app's own
// Archive would end it only to start an identical one. So a primed session leaves the pool when a request takes it, or
// when it is archived, its record or process is gone two rounds running (the app's restart), or its brief's turn never
// ended: it is then SPENT — the office's, shown to nobody, out of the reaper's keep list. One somebody wrote in from
// the app's own sidebar is GIVEN BACK — theirs, shown again. A primed one is in the keep list.
//
// State is one JSON file the door keeps (statePath): {primed: [{id, at}], taken: {id: {title, at}}, kept: [id…],
// spent: [id…]}. The keep list (keepPath, desktop/drive's KEEP: one session id a line) keeps the lines nobody here wrote.
import fs from "node:fs";
import path from "node:path";

const BRIEF_HEAD = "A session the office opened in advance (DGO-3349)";
export const BRIEF = `‎${BRIEF_HEAD}: the next message is its request. Answer this one with one word only: ready`;
// the pool's own first message (its words may carry a mark after them): the brief's turn is nobody's conversation
export const isBrief = (text) => String(text || "").replace(/^[\s‎‏]+/, "").startsWith(BRIEF_HEAD);
const IDS_KEEP = 400;            // taken titles and spent ids remembered (the screen's list names them by their request)
const STUCK_MS = 600000;         // a brief's turn not over 10 min after its session joined: it never will be

export function targetOf(mem, { most = 1, floor = 500, per = 350 } = {}) {
  if (!mem || !(mem.max > 0) || !(mem.current >= 0)) return 0;          // not measured: no pool, never a guess
  return Math.max(0, Math.min(most, Math.floor((mem.max - mem.current - floor) / per)));
}

// a request's settings as the door wraps them (server.mjs `wrap`): {model, effort, mode} a new session must start with
const ENVELOPE = "⁣bina-envelope⁣";
export function setOf(payload) {
  if (typeof payload !== "string" || !payload.startsWith(ENVELOPE)) return {};
  try {
    const s = JSON.parse(payload.slice(ENVELOPE.length).split("\n", 1)[0]).set;
    return s && typeof s === "object" ? s : {};
  } catch { return {}; }
}
export const modeOf = (payload) => setOf(payload).mode || null;
export function wordsOf(payload) {
  const text = typeof payload === "string" && payload.startsWith(ENVELOPE) ? payload.slice(payload.indexOf("\n") + 1) : String(payload || "");
  return text.replace(/\s+/g, " ").trim();
}

// where a session's record holds what a request may ask for (desktop/drive's as_set)
const HELD = { model: "model", effort: "effort", mode: "permissionMode" };
const fits = (r, want) => Object.entries(HELD).every(([k, f]) => !want[k] || (r || {})[f] === want[k]);

export function createPool({ statePath, keepPath, maxAgeMs = 0, now = () => Date.now() }) {
  let st = { primed: [], taken: {}, kept: [], spent: [] };
  try { st = { ...st, ...JSON.parse(fs.readFileSync(statePath, "utf8")) }; } catch { /* a first start */ }
  const save = () => { try { fs.writeFileSync(statePath, JSON.stringify(st)); } catch { /* the next change writes it */ } };

  // The keep list is written aside and renamed — a reaper reading it never sees it empty mid-write — and owned as the
  // file (or, the first time, its folder) was: this door runs as root, and the list's other writers (the Shabbat
  // manager) are the app's user, who could no longer add a line to a file root had made (the second reader).
  function writeKeep(text, still = () => true) {
    let was = null;
    try { was = fs.statSync(keepPath); } catch { try { was = fs.statSync(path.dirname(keepPath)); } catch { /* none */ } }
    const tmp = `${keepPath}.${process.pid}`;
    try {
      fs.writeFileSync(tmp, text);
      fs.chmodSync(tmp, was && was.isFile() ? was.mode & 0o777 : 0o644);
      if (was) try { fs.chownSync(tmp, was.uid, was.gid); } catch { /* not root: it is that user's already */ }
      if (!still()) throw Object.assign(new Error("the keep list changed meanwhile"), { code: "ECHANGED" });
      fs.renameSync(tmp, keepPath);
    } catch (e) { try { fs.unlinkSync(tmp); } catch { /* not made */ } throw e; }
  }
  // the reaper's keep list: the lines others wrote, as they are, and exactly the primed sessions of this pool. Read
  // again just before it is renamed: a line another writer added meanwhile is merged, not lost (no lock is shared)
  const readKeep = () => { try { return fs.readFileSync(keepPath, "utf8"); } catch { return ""; } };
  function syncKeep() {
    if (!keepPath) return;
    const mine = new Set(st.kept || []), want = st.primed.map((p) => p.id);
    for (let i = 0; i < 3; i++) {
      const was = readKeep();
      const next = [...was.split("\n").map((l) => l.trim()).filter((l) => l && !mine.has(l)), ...want];
      try { writeKeep(next.length ? next.join("\n") + "\n" : "", () => readKeep() === was); st.kept = want; return; }
      catch (e) { if (e.code !== "ECHANGED") return; /* kept as it was */ }
    }
  }
  // the keep list first, then the state that says which of its lines are this pool's (a restart reads them as such)
  const changed = () => { syncKeep(); save(); };

  // ready: its record there and not archived, its brief's turn — and nothing after it — over, its process up and idle
  const readyIn = (p, recs, live, dead) => {
    const r = recs.get(p.id), s = live.get(p.id);
    return !!r && !r.isArchived && Number(r.completedTurns) === 1 && !!s && s.status === "idle" && !dead(s);
  };

  return {
    primed: () => st.primed.map((p) => p.id),
    isPrimed: (id) => st.primed.some((p) => p.id === id),
    // not shown in the door's list: primed, or spent — the pool's, never anyone's
    hides: (id) => st.primed.some((p) => p.id === id) || (st.spent || []).includes(id),
    // primed, spent, taken or given back: a session the pool already knows (a brief session it does not is a stray)
    knows: (id) => st.primed.some((p) => p.id === id) || (st.spent || []).includes(id) || !!st.taken[id],
    titleOf: (id) => (st.taken[id] || {}).title || null,
    add(id) {
      if (!id || st.primed.some((p) => p.id === id)) return;
      st.primed.push({ id, at: now() });
      st.spent = (st.spent || []).filter((x) => x !== id);
      delete st.taken[id];                                      // a take that sent nothing: the pool's again
      if (st.unsent) delete st.unsent[id];                      // never retitled later by words that never went in
      changed();
    },
    // retired at once (spent: hidden, never taken again) — a take whose text rests unsent in its box (94ba0a314); its
    // request's words kept, for the day a turn runs in it after all (retire gives it back under them)
    spend(id, words = "") {
      if (!id) return;
      st.primed = st.primed.filter((p) => p.id !== id);
      delete st.taken[id];
      st.spent = [...(st.spent || []).filter((x) => x !== id), id].slice(-IDS_KEEP);
      st.unsent = { ...(st.unsent || {}), [id]: String(words || "").slice(0, 80) };
      for (const k of Object.keys(st.unsent)) if (!st.spent.includes(k)) delete st.unsent[k];
      changed();
    },
    // the oldest ready one in the settings asked ({model, effort, mode}; a mode alone as a string) — out of the pool
    take(recs, live, dead, want = {}) {
      const w = typeof want === "string" ? { mode: want } : (want || {});
      const p = st.primed.find((x) => readyIn(x, recs, live, dead) && fits(recs.get(x.id), w));
      if (!p) return null;
      st.primed = st.primed.filter((x) => x !== p);
      // taken from this moment, before its request is sent: a round during the send never reads it as a stray
      st.taken[p.id] = { title: "", at: now() };
      changed();
      return p.id;
    },
    // what the screen calls a taken session: its request's words, not the brief
    named(id, words) {
      st.taken[id] = { title: String(words || "").slice(0, 80), at: now() };
      if (st.unsent) delete st.unsent[id];                      // its own name now (the reader, round 3)
      const ids = Object.keys(st.taken);
      if (ids.length > IDS_KEEP) for (const k of ids.sort((a, b) => st.taken[a].at - st.taken[b].at).slice(0, ids.length - IDS_KEEP)) delete st.taken[k];
      save();
    },
    // out of the pool (their ids, now spent): one archived at once; one whose record or process is missing two rounds
    // running — a file caught mid-write reads as none for one round; one whose brief's turn never ended (an API error,
    // a usage limit) STUCK_MS after it joined; and, only when maxAgeMs is set, one older than that. One somebody wrote
    // in from the app's own sidebar (a second turn) is given back to them: shown again, never sent a request.
    retire(recs, live, dead) {
      const t = now(), out = [], back = [];
      st.primed = st.primed.filter((p) => {
        const r = recs.get(p.id), s = live.get(p.id), turns = Number((r || {}).completedTurns) || 0;
        if (r && turns > 1) { back.push(p.id); return false; }
        p.miss = !r || !s || dead(s) ? (p.miss || 0) + 1 : 0;
        const stuck = !!r && turns < 1 && !!s && s.status === "idle" && t - p.at > STUCK_MS;
        const gone = (r && r.isArchived) || p.miss >= 2 || stuck || (maxAgeMs > 0 && t - p.at > maxAgeMs);
        if (gone) out.push(p.id);
        return !gone;
      });
      for (const id of back) st.taken[id] = st.taken[id] || { title: "", at: t };   // known; named as it was, or by the app
      // one retired with its text unsent in its box (spend) that has run a turn since — the text sent from the app's
      // own screen, as the door's answer said it could be: somebody's now, shown again under its request's words, never
      // hidden for good (the reader, 94ba0a314)
      const sent = Object.keys(st.unsent || {}).filter((id) => Number((recs.get(id) || {}).completedTurns) > 1);
      for (const id of sent) {
        st.taken[id] = { title: st.unsent[id] || "", at: t };
        delete st.unsent[id];
      }
      if (sent.length) st.spent = (st.spent || []).filter((x) => !sent.includes(x));
      if (out.length) st.spent = [...(st.spent || []).filter((x) => !out.includes(x)), ...out].slice(-IDS_KEEP);
      if (out.length || back.length || sent.length) changed();
      return out;
    },
    // how many more to open now: the target less the primed
    wanted(target) { return Math.max(0, target - st.primed.length); },
    syncKeep,
  };
}
