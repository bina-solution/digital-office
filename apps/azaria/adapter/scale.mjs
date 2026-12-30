// scale.mjs — «עזריה בסקייל» (DGO-4753; the owner, msg 9377, 2026-12-29: «נותן לבחור יישומי עזריה מלשכות אחרות והגדיר
// הגבלות על כמה שיחות במקביל יכול לעבוד על המארח (או כמה משאבים פנויים) וכמה יכול להפעיל בלשכה אחרת»).
//
// How many conversations work here at once, how much memory must stay free, and which other computers of the herd take
// the ones over that, and how many each. A new conversation opened on Azaria's screen that finds this computer full is
// opened IN the Azaria of another office, over the link, and from then on it is that office's: its files, memory and vault
// are the ones there. Nothing here is a second queue: with no computer that has room it opens here, as ever, and waits
// in its app's own line.
//
// WHICH OFFICES: the ones of this office's own herd (herd.offices.json, only when this office is in it) that are linked —
// found from the compiler's records, never a list kept here, so an office that joins appears by itself. One that gives no
// Azaria here is shown with that said. Never a client's: it is not in the herd. Azaria's screen and agent.v1 are one
// port (EXU-64), so her tile's door is her agent's too; an office of before that names the agent's port apart.
//
// WHEN A CONVERSATION MOVES: only a new one, only in a Claude app, only to an office that answered its health in the last
// seconds and quickly, has room by its own setting AND by the cap it says itself, and offers the very model that was
// chosen. It runs there in the Claude app that office's own Azaria uses. A model is never changed to make a conversation fit (the owner's rule: a model that fails stands and says so).
//
// The far office is one more agent.v1 door to the screen (ui.mjs), named `far-<office>`; its key is the one its link door
// handed to this office's vault (`dgo_link-serve-<office>-<app>-agent`), read in this container's own name.
import { mkdirSync, readFileSync, readdirSync, renameSync, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import path from "node:path";

export const DEFAULTS = { here: 8, min_free_mb: 1500, offices: {} };
const PREFIX = "far-", OFFICE = /^[a-z0-9][a-z0-9-]{0,62}$/, MAX = 50, OWNERS = 2000;
const SLOW_MS = 6000;                // a health that took longer: that computer is too loaded to be given more
const FACTS_MS = 20000;              // what a computer said of itself is believed this long
const KEY_MS = 600000;               // a far door's key is read from the vault again this often, and when it is refused
const PLACE_MS = 4000;               // a person waits for his conversation: a computer that did not say by then gets none
const NAMES = ["azaria", "bina-ds"]; // the app, and its name in an office that has not taken the new one

class ScaleFail extends Error { constructor(status, code, message) { super(message); this.status = status; this.code = code; } }
const whole = (v, lo, hi, what) => {
  const n = Number(v);
  if (typeof v === "boolean" || v === null || v === "" || !Number.isInteger(n) || n < lo || n > hi) throw new ScaleFail(400, "number", `${what} is a whole number from ${lo} to ${hi}`);
  return n;
};

export function createScale({ home = process.env.DSH_HOME || "/data/dsh", office = "/workspace", me = process.env.DGO_OFFICE_ID || "",
                              vault = process.env.CONNECTIONS_URL || "http://connections:8990", running = async () => 0,
                              slowMs = SLOW_MS, placeMs = PLACE_MS, ask = fetch, proc = (f) => readFileSync(f, "utf8"), clock = Date.now, log = () => {} } = {}) {
  const file = path.join(home, "scale.json"), ownersFile = path.join(home, "scale-owners.json"), reg = path.join(office, ".generated", "registry");
  const doc = (f) => { try { return JSON.parse(readFileSync(f, "utf8")); } catch { return null; } };
  function keep(f, d) { mkdirSync(home, { recursive: true }); writeFileSync(`${f}.tmp`, JSON.stringify(d) + "\n", { mode: 0o644 }); renameSync(`${f}.tmp`, f); }

  function read() {
    const d = doc(file) || {}, offices = {};
    for (const [id, o] of Object.entries(d.offices || {})) if (OFFICE.test(id) && o) offices[id] = { on: o.on === true, max: Number.isInteger(o.max) ? o.max : 10 };
    return { here: Number.isInteger(d.here) ? d.here : DEFAULTS.here, min_free_mb: Number.isInteger(d.min_free_mb) ? d.min_free_mb : DEFAULTS.min_free_mb, offices };
  }
  // one press on the page: {here} | {min_free_mb} | {office, on?, max?}
  function set(b) {
    const s = read();
    if (!b || typeof b !== "object") throw new ScaleFail(400, "body", "nothing to set");
    if (b.here !== undefined) s.here = whole(b.here, 1, MAX, "here");
    if (b.min_free_mb !== undefined) s.min_free_mb = whole(b.min_free_mb, 0, 65536, "min_free_mb");
    if (b.office !== undefined) {
      const o = apps().find((x) => x.office === b.office);
      if (!o) throw new ScaleFail(404, "office", "no such computer of this herd gives its Azaria here");
      const was = s.offices[o.office] || { on: false, max: 10 };
      if (b.on !== undefined && typeof b.on !== "boolean") throw new ScaleFail(400, "on", "on is true or false");
      s.offices[o.office] = { on: b.on === undefined ? was.on : b.on, max: b.max === undefined ? was.max : whole(b.max, 1, MAX, "max") };
    }
    keep(file, s);
    return s;
  }

  // ── the computers: every office of the herd whose Azaria is given to this one, from the compiler's records
  let seen = { at: 0, rows: [] };
  function far() {
    if (seen.at && clock() - seen.at < 30000) return seen.rows;
    const herd = new Set();
    for (const [id, o] of Object.entries((doc(path.join(reg, "herd.offices.json")) || {}).offices || {})) for (const n of [id, ...((o && o.aliases) || [])]) herd.add(String(n).toLowerCase());
    const rows = [];
    if (me && herd.has(String(me).toLowerCase())) {
      let names = [];
      try { names = readdirSync(reg); } catch { names = null; }
      if (!names) return seen.rows;                                  // a registry that cannot be read keeps the last good list
      const at = new Map();
      for (const f of names.filter((n) => n.startsWith("remote.") && n.endsWith(".json")).sort()) {
        const r = doc(path.join(reg, f)), id = String(r?.remote?.office || "").toLowerCase();
        if (!OFFICE.test(id) || !herd.has(id)) continue;
        const l = r.remote.label, o = at.get(id) || { id: PREFIX + id, key: "", kind: "desktop", far: true, office: id, title: null, container: null, declared: true, api: null, vault_ids: [],
                                                      name: l && typeof l === "object" ? l : { he: String(l || id), en: String(l || id) } };
        at.set(id, o);
        if (!NAMES.includes(r.app)) continue;
        const port = Number(r.agent_api_port) || 0, base = r.door && typeof r.door.base === "string" ? r.door.base.replace(/\/$/, "") : "";
        o.api = port ? `http://${r.id}:${port}` : base || null;
        o.vault_ids = NAMES.map((n) => `dgo_link-serve-${id}-${n}-agent`);
      }
      rows.push(...at.values());
    }
    seen = { at: clock(), rows };
    return rows;
  }
  const is = (app) => String((app && app.id) || app || "").startsWith(PREFIX);
  const row = (app) => far().find((x) => x.id === ((app && app.id) || app)) || null;
  // the doors a conversation can be in: every one that can be asked, on or off — one switched off keeps its conversations
  const apps = () => far().filter((x) => x.api);

  const keys = new Map();                                            // far id → { key, at }
  async function token(app) {
    const o = row(app);
    if (!o) throw new ScaleFail(502, "no-app", "that computer is not linked right now; nothing was sent");
    const hit = keys.get(o.id);
    if (hit && clock() - hit.at < KEY_MS) return hit.key;
    let s = null, said = 0;
    for (const id of o.vault_ids) {
      const r = await ask(`${vault}/api/instances/${encodeURIComponent(id)}/secret`, { headers: { "x-conn-container": hostname() }, signal: AbortSignal.timeout(slowMs) }).catch(() => null);
      if (r) said += 1;
      s = r && r.ok ? (await r.json().catch(() => null))?.secret : null;
      if (s && s.token) break;
    }
    if (!s && said < o.vault_ids.length) throw new ScaleFail(502, "no-app", "the vault did not answer in time; nothing was sent");   // slow, not «no key»
    // ids are joined with dashes, so the secret itself says whose it is
    if (!s || !s.token || String(s.office || "").toLowerCase() !== o.office) throw new ScaleFail(502, "no-exec", `${o.office} has not handed this office the key of its Azaria; nothing was sent`);
    keys.set(o.id, { key: String(s.token), at: clock() });
    return String(s.token);
  }
  const forget = (app) => keys.delete((app && app.id) || app);       // a key the far door no longer takes: read again

  // ── what each computer has now. A health is asked without a key (an agent.v1 door answers it before its gate)
  const facts = new Map();                                           // office → { at, what }
  function factsOf(o) {
    const hit = facts.get(o.id);
    if (hit && clock() - hit.at < FACTS_MS) return hit.what;
    const what = look(o);
    facts.set(o.id, { at: clock(), what });
    return what;
  }
  async function look(o) {
    if (!o.api) return { state: "none" };
    const t0 = clock();
    try {
      const h = await (await ask(`${o.api}/v1/health?engine=claude`, { signal: AbortSignal.timeout(slowMs) })).json();
      const auth = { headers: { authorization: `Bearer ${await token(o)}` }, signal: AbortSignal.timeout(slowMs * 2) };
      const [l, m] = await Promise.all(["/v1/sessions?engine=claude", "/v1/models?engine=claude"].map(async (p) => { const r = await ask(o.api + p, auth); if (r.status === 401) forget(o); if (!r.ok) throw new ScaleFail(502, "no-app", `${p} answered ${r.status}`); return r.json(); }));
      const rows = Array.isArray(l.sessions) ? l.sessions : [];
      return { state: h.ok === true ? (clock() - t0 > slowMs * 2 ? "slow" : "ready") : "down", running: rows.filter((s) => s.running).length, cap: Number(h.max_turns) || null,
               models: (Array.isArray(m.models) ? m.models : []).map((x) => String(x.id)) };
    } catch (e) {
      log(`scale: ${o.office}: ${e.message}`);
      return { state: e.code === "no-exec" ? "no-key" : e.name === "TimeoutError" ? "slow" : "down" };
    }
  }
  function freeMb() {
    try { return Math.round(Number(/^MemAvailable:\s+(\d+)/m.exec(proc("/proc/meminfo"))[1]) / 1024); } catch { return null; }   // not a Linux kernel: not judged
  }

  // conversations placed a moment ago and not yet seen running where they went take their place at once: of the ones placed
  // since `n` ran there, those that `running` does not show yet
  const placed = [];
  const take = (id, n) => { placed.push({ id, n: n || 0, at: clock() }); while (placed.length && clock() - placed[0].at > 45000) placed.shift(); };
  function withFresh(id, running) {
    const f = placed.filter((p) => p.id === id && clock() - p.at < 45000);
    return running + (f.length ? Math.max(0, f.length - Math.max(0, running - f[0].n)) : 0);
  }
  async function here() {
    const n = await running().catch(() => null), free = freeMb();
    return { running: n, free_mb: free };
  }

  // THE ONE DECISION: the computer a new conversation opens in instead of `app` here, or null — it opens here
  async function place(app, { model = "" } = {}) {
    const s = read(), on = apps().filter((o) => s.offices[o.office]?.on);
    if (!on.length) return null;
    const h = await here(), full = h.running !== null && withFresh("here", h.running) >= s.here, tight = h.free_mb !== null && h.free_mb < s.min_free_mb;
    if (!full && !tight) { take("here", h.running); return null; }
    // each computer has PLACE_MS of its own: one that is slow or away does not hold the others back
    const open = (await Promise.all(on.map(async (o) => {
      let t;
      const f = await Promise.race([factsOf(o), new Promise((r) => { t = setTimeout(() => r({ state: "slow" }), placeMs); })]).finally(() => clearTimeout(t));
      if (f.state !== "ready" || (model && !f.models.includes(model))) return null;
      const left = Math.min(s.offices[o.office].max, f.cap || MAX) - withFresh(o.id, f.running);
      return left > 0 ? { o, left, running: f.running } : null;
    }))).filter(Boolean).sort((a, b) => b.left - a.left);
    if (!open.length) return null;
    const { o, running: there } = open[0];
    take(o.id, there);
    log(`scale: a new conversation opens on ${o.office} (${full ? `${h.running} work here of ${s.here}` : `${h.free_mb} MB free here, ${s.min_free_mb} asked`})`);
    return o;
  }
  // near the limit the other computers are asked ahead, behind the list a screen reads: a new conversation then waits for none
  function warm(running) {
    const s = read(), free = freeMb();
    if (running < s.here - 1 && !(free !== null && free < s.min_free_mb)) return;
    for (const o of apps()) if (s.offices[o.office]?.on) factsOf(o);
  }

  // ── which conversations are ours there: only these are in this screen's list (the rest are that office's own)
  const owned = new Map(Object.entries(doc(ownersFile) || {}));
  function own(id, app) {
    if (!is(app) || owned.get(id) === (app.id || app)) return;
    owned.delete(id); owned.set(id, app.id || app);
    while (owned.size > OWNERS) owned.delete(owned.keys().next().value);
    try { keep(ownersFile, Object.fromEntries(owned)); } catch { /* held for this run */ }
  }
  const at = (id) => owned.get(id) || null;
  // the far doors that hold a conversation of ours: only their lists are read (an office's list is hundreds of rows)
  const busy = () => { const has = new Set(owned.values()); return apps().filter((x) => has.has(x.id)); };
  // the far door's list, kept to ours; a promise that became a conversation is ours under its new id too
  const mine = (app, rows) => rows.filter((s) => { if (typeof s.from === "string" && owned.has(s.from)) own(s.id, app); return owned.get(s.id) === app.id; });

  // the page «עזריה בסקייל»
  async function view() {
    const s = read(), h = await here();
    const offices = await Promise.all(far().map(async (o) => {
      const f = await factsOf(o), c = s.offices[o.office] || { on: false, max: 10 };
      return { office: o.office, name: o.name, on: c.on, max: c.max, state: f.state, running: f.running ?? null, cap: f.cap ?? null };
    }));
    return { here: s.here, min_free_mb: s.min_free_mb, running: h.running, free_mb: h.free_mb, offices };
  }

  return { read, set, view, place, far, apps, busy, warm, is, row, token, forget, own, at, mine };
}
