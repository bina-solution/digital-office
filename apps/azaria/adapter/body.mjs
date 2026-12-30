// body.mjs — the choices of «עזריה בגוף», kept once for the whole DGO, and what it and «עזריה ברגע» take (DGO-4562).
//
// The owner, msg 9091: «תעלה הכל להגדרות עזריה וגם שאוכל לראות מה בדיוק טעון על המשאבים כשעזריה ברגע / עזריה בגוף דלוקים …
// לעולם אל תסיר הנפשה קיימת חייב לאפשר גרסאות וככה אני תמיד אוכל לחזור אחורה».
//
//   read()   → {on, typing, work, base, span, use}: $DSH_HOME/body.json over the defaults. `use` is {movement or way: version}
//   write(b) → the same after the parts of `b` that are named; a part that is not a choice is refused whole, nothing kept
//   In the studio (web/studio, DGO-4756): `look` is what he looks like now {shape, wear, tint, air}, measured against the
//   wardrobe; `keep` puts one more look at the end of `looks`. A look that was kept is never taken out, as a version is not
//   load()   → {app, instant, host}: measured off the engine and the kernel now. Never a guess: what cannot be read is null
//
// «עזריה בגוף» itself takes nothing here (it runs in the page, which measures itself: web/body.js cost()). «עזריה ברגע» has an
// engine in a container of its own (DGO-4571): it is found by its name.
import http from "node:http";
import { readFileSync, renameSync, statSync, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import path from "node:path";
import vm from "node:vm";

export const DEFAULTS = { on: true, typing: true, work: true, base: 72, span: 1, use: {}, look: null, looks: [] };
const LOOKS = 60;
const ENGINE_NAME = new RegExp(process.env.AZARIA_INSTANT_NAME || "^/?(azaria-instant|azaria-rega|rega)(-|$)");
const refuse = (message) => Object.assign(new Error(message), { status: 400, code: "body" });

// the movements and their versions as the page has them (web/body-moves.js): a choice is one of these
export function movesOf(file = new URL("../web/body-moves.js", import.meta.url)) {
  const g = {}; vm.runInNewContext(readFileSync(file, "utf8"), g);
  return Object.fromEntries(Object.entries(g.AzariaMoves).map(([id, m]) => [id, m.versions.map((d) => d.v)]));
}

// …and his ways (AzariaWays, in the same file): one that was ever his is a choice here by being in the table
export function choicesOf(file = new URL("../web/body-moves.js", import.meta.url)) {
  const g = {}; vm.runInNewContext(readFileSync(file, "utf8"), g);
  return { ...movesOf(file), ...Object.fromEntries(Object.entries(g.AzariaWays).map(([id, m]) => [id, m.versions.map((d) => d.v)])) };
}

// what may be chosen in the studio, by the wardrobe itself (web/studio/wardrobe.json): a new fabric is a line there and nothing here
export const wardrobeOf = (file = new URL("../web/studio/wardrobe.json", import.meta.url)) => JSON.parse(readFileSync(file, "utf8"));
export function lookOf(b, W) {
  if (!b || typeof b !== "object" || Array.isArray(b)) throw refuse("a look is an object");
  const has = (list, id, what) => { if (!list.some((o) => o.id === id)) throw refuse(`${what}: ${String(id).slice(0, 30)} is not in the wardrobe`); return id; }, part = (v, a, z, what) => { if (!Number.isFinite(v) || v < a || v > z) throw refuse(`${what} is ${a} to ${z}`); return Math.round(v * 1000) / 1000; };
  const out = { shape: {}, wear: {}, tint: has(W.dyes, b.tint ?? "olive", "tint"), air: {} };
  for (const [k, v] of Object.entries(b.shape || {})) { const o = Object.hasOwn(W.shape, k) && W.shape[k]; if (!o) throw refuse(`${String(k).slice(0, 30)} is not a measure of his`); out.shape[k] = part(v, o.min, o.max, k); }
  for (const [k, w] of Object.entries(b.wear || {})) {
    const s = W.slots.find((o) => o.id === k); if (!s || !w || !s.cuts.includes(w.cut)) throw refuse(`${String(k).slice(0, 30)}: no such garment`);
    out.wear[k] = { cut: w.cut, fabric: has(W.fabrics, w.fabric, "fabric"), dye: has(W.dyes, w.dye, "dye") }; for (const d of Object.keys(W.dials)) if (w[d] !== undefined) out.wear[k][d] = part(w[d], 0, 1, d);
  }
  const a = b.air || {}; if (a.wind !== undefined) out.air.wind = part(a.wind, 0, 1, "wind"); if (a.from !== undefined) out.air.from = part(a.from, 0, 360, "from"); if (a.light !== undefined) out.air.light = has(W.air.light, a.light, "light");
  return out;
}

export function createBody({ home = process.env.DSH_HOME || "/data/dsh", moves = choicesOf, wardrobe = wardrobeOf, socket = "/var/run/docker.sock", ask = null, web = (u) => fetch(u, { signal: AbortSignal.timeout(2500) }).then((r) => r.json()), proc = (f) => readFileSync(f, "utf8"), clock = Date.now } = {}) {
  const file = path.join(home, "body.json");
  const read = () => { let d = {}; try { d = JSON.parse(readFileSync(file, "utf8")) || {}; } catch { /* no choice made yet */ } return { ...DEFAULTS, ...d, use: { ...d.use } }; };

  function write(b) {
    if (!b || typeof b !== "object" || Array.isArray(b)) throw refuse("a choice is an object");
    const next = read();
    for (const [k, v] of Object.entries(b)) {
      if (k === "on" || k === "typing" || k === "work") { if (typeof v !== "boolean") throw refuse(`${k} is true or false`); next[k] = v; }
      else if (k === "base") { if (!Number.isFinite(v) || v < 50 || v > 100) throw refuse("base is 50 to 100 beats a minute"); next.base = Math.round(v); }
      else if (k === "span") { if (!Number.isFinite(v) || v < 0 || v > 1.5) throw refuse("span is 0 to 1.5"); next.span = Math.round(v * 10) / 10; }
      else if (k === "use") {
        const has = moves();
        if (!v || typeof v !== "object") throw refuse("use is {movement: version}");
        for (const [id, n] of Object.entries(v)) if (!Object.hasOwn(has, id) || !has[id].includes(n)) throw refuse(`${String(id).slice(0, 40)}: there is no version ${String(n).slice(0, 10)}`);
        next.use = { ...next.use, ...v };                            // the one movement that was chosen: another device's choice stays
      } else if (k === "look") next.look = v === null ? null : lookOf(v, wardrobe());
      else if (k === "keep") {
        const id = String((v && v.id) || ""), name = String((v && v.name) || "").replace(/\s+/g, " ").trim().slice(0, 60);
        if (!/^m[a-z0-9]{4,16}$/.test(id) || !name) throw refuse("a look that is kept has an id and a name");
        if (next.looks.some((l) => l.id === id)) throw refuse("this look is kept already"); if (next.looks.length >= LOOKS) throw refuse(`${LOOKS} looks are kept, and none is taken out`);
        const { air, ...whole } = lookOf(v, wardrobe()); next.looks = [...next.looks, { id, name, on: new Date(clock()).toISOString().slice(0, 10), ...whole }];
      } else throw refuse(`${String(k).slice(0, 40)} is not a choice of his body`);
    }
    writeFileSync(`${file}.tmp`, JSON.stringify(next) + "\n", { mode: 0o644 }); renameSync(`${file}.tmp`, file);
    return next;
  }

  const engine = ask || ((p) => new Promise((resolve, reject) => {
    const r = http.request({ socketPath: socket, path: p, timeout: 4000 }, (a) => { let s = ""; a.setEncoding("utf8"); a.on("data", (c) => { s += c; }); a.on("end", () => { try { a.statusCode === 200 ? resolve(JSON.parse(s)) : reject(new Error(String(a.statusCode))); } catch (e) { reject(e); } }); });
    r.on("timeout", () => r.destroy(new Error("timeout"))); r.on("error", reject); r.end();
  }));
  // a container's memory, and its processor since the last look (of all the cores: 100% is the whole computer)
  const was = new Map();
  async function usage(id) {
    const s = await engine(`/containers/${encodeURIComponent(id)}/stats?stream=false&one-shot=true`), c = s.cpu_stats || {}, m = s.memory_stats || {};
    const now = { cpu: c.cpu_usage?.total_usage, sys: c.system_cpu_usage }, old = was.get(id); was.set(id, now);
    const cpu = old && now.sys > old.sys ? Math.max(0, 100 * (now.cpu - old.cpu) / (now.sys - old.sys)) : null;
    return { mem: m.usage ? m.usage - (m.stats?.inactive_file ?? m.stats?.total_inactive_file ?? 0) : null, cpu };
  }
  // the model it holds, by the words it was started with: its file's name and size, and whether it sits on the graphics card
  // (that memory is the card's own: the engine's figure does not hold it, so it is said apart)
  // …and an engine that changes models without a restart is asked itself which one it holds now (llama.cpp's router)
  const started = new Map(), CARD = /dxg|dri|nvidia/;
  async function modelsOf(c) {
    const s = started.get(c.Id) || await startedWith(c.Id); started.set(c.Id, s);
    if (s.name) return [{ name: s.name, bytes: s.sizeOf(s.file), card: s.card }];
    const d = await web(`http://${String(c.Names[0]).replace(/^\//, "")}:8080/v1/models`).catch(() => null);
    return ((d && d.data) || []).filter((m) => m.status && m.status.value === "loaded").map((m) => { const a = m.status.args || []; return { name: m.id, bytes: s.sizeOf(String(a[a.indexOf("--model") + 1] || "")), card: s.card }; });
  }
  async function startedWith(id) {
    const d = await engine(`/containers/${encodeURIComponent(id)}/json`), a = d.Args || [], at = a.findIndex((x) => x === "-m" || x === "--model"), file = at < 0 ? "" : String(a[at + 1] || "");
    const sizeOf = (f) => { for (const b of d.HostConfig?.Binds || []) { const [from, to] = b.split(":"); if (f.startsWith(`${to}/`)) try { return statSync(from + f.slice(to.length)).size; } catch { /* a folder this app does not see */ } } return null; };
    return { file, sizeOf, name: path.basename(file).replace(/\.gguf$/i, ""), card: (d.HostConfig?.Devices || []).some((x) => CARD.test(x.PathOnHost)) || !!(d.HostConfig?.DeviceRequests || []).length };
  }
  let kept = null;                                                   // many screens open, one look at the engine
  function load() {
    if (kept && clock() - kept.at < 1500) return kept.what;
    kept = { at: clock(), what: look() };
    return kept.what;
  }
  async function look() {
    const list = await engine("/containers/json").catch(() => null), h = hostname();
    // this app's own container: named by its id, or by its service where the hostname was set
    const me = (list || []).find((x) => x.Id.startsWith(h) || (x.Labels || {})["com.docker.compose.service"] === h);
    const app = me ? await usage(me.Id).catch(() => null) : null;
    // more than one may run (a trial of models beside the one in use): what they take is taken together
    const on = (list || []).filter((x) => (x.Names || []).some((n) => ENGINE_NAME.test(n))).slice(0, 12);
    const each = await Promise.all(on.map(async (c) => ({ ...(await usage(c.Id).catch(() => ({ mem: null, cpu: null }))), models: await modelsOf(c).catch(() => []) })));
    const sum = (k) => { const v = each.map((e) => e[k]).filter((n) => n !== null); return v.length ? v.reduce((a, b) => a + b, 0) : null; };
    const instant = list === null ? null : { running: on.length > 0, count: on.filter((c) => /llama|ollama|openvino/i.test(c.Image || "")).length, mem: sum("mem"), cpu: sum("cpu"), models: each.flatMap((e) => e.models) };
    let host = null;
    try {
      const kb = (k) => 1024 * Number(new RegExp(`^${k}:\\s+(\\d+)`, "m").exec(proc("/proc/meminfo"))[1]);
      host = { load: Number(proc("/proc/loadavg").split(" ")[0]), cores: (proc("/proc/cpuinfo").match(/^processor/gm) || []).length, total: kb("MemTotal"), free: kb("MemAvailable") };
    } catch { /* not a Linux kernel's files */ }
    return { app, instant, host };
  }
  return { read, write, load };
}
