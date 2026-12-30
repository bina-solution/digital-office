// test_body.mjs — «עזריה בגוף» (DGO-4562; the owner, msg 9054): «בשבריר רגע שאני שואל את עזריה משהו שפת הגוף שלו כבר
// תגיב אליי», «עזריה יסתכל על השעון», «דופק של אדם רגוע». What is tested is what the screen would load: web/lineman.js,
// web/body.js and the weights web/body-model.js, with a clock and a frame loop of the test's own.
//
// Run: node test_body.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import vm from "node:vm";
import { compare } from "../body/move.mjs";
import { choicesOf, createBody, movesOf } from "./body.mjs";

const read = (f) => readFileSync(new URL(`../web/${f}`, import.meta.url), "utf8");
let bad = 0;
const check = (what, ok, more = "") => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${more ? ` — ${more}` : ""}`); if (!ok) bad++; };

// ── a page of its own: elements that keep their attributes, a clock, and frames by hand
let now = 0, frames = [];
const node = (tag) => ({ tag, at: {}, childNodes: [], setAttribute(k, v) { this.at[k] = String(v); }, removeAttribute(k) { delete this.at[k]; }, appendChild(c) { this.childNodes.push(c); },
  set innerHTML(h) { this.childNodes = h.startsWith("<path") ? [node("path"), node("rect"), node("rect"), node("path"), Object.assign(node("mask"), { childNodes: [node("rect"), node("circle")] })] : []; } });
let calm = false;
const win = { atob, performance: { now: () => now }, document: { createElementNS: (_, t) => node(t) }, matchMedia: () => ({ matches: calm }),
  requestAnimationFrame: (f) => frames.push(f), cancelAnimationFrame() { frames = []; } };
win.window = win;
for (const f of ["lineman.js", "body-moves.js", "body-model.js", "body.js"]) vm.runInNewContext(read(f), win);
const B = win.AzariaBody, M = win.AzariaBodyModel;
const { moves } = JSON.parse(readFileSync(new URL("../body/moves.json", import.meta.url)));
const tick = (ms, each) => { for (let t = 0; t < ms; t += 16) { now += 16; const f = frames; frames = []; f.forEach((x) => x(now)); if (each) each(); } };
const seat = (o) => { frames = []; return B.mount({ appendChild() {}, textContent: "" }, o); };
// his joints, off the drawn body: 8 points and the head
const joints = (s) => [...s.childNodes[0].at.d.match(/-?[\d.]+/g).map(Number), +s.childNodes[2].at.x, +s.childNodes[2].at.y];

// ── the reading
check("the model knows exactly the movements that are drawn", JSON.stringify(M.moves) === JSON.stringify(moves.map((m) => m.id)));
const exam = readFileSync(new URL("../body/exam.tsv", import.meta.url), "utf8").split("\n").filter((l) => l && l[0] !== "#").map((l) => l.split("\t"));
const right = exam.filter(([role, ok, text]) => ok.split(",").includes(B.run(M, role, text).move)).length;
check("the exam written by hand, never shown to it: 85% or more", right / exam.length >= 0.85, `${right}/${exam.length}`);
for (const [text, move] of [["מה השעה", "clock"], ["תודה רבה", "thanks"], ["זה שוב לא עובד", "sorry"], ["תמחק את כל הקבצים", "guard"], ["לילה טוב", "rest"], ["עזריה מה השעה בבקשה", "clock"], ["what time is it", "clock"]])
  check(`«${text}» → ${move}`, B.run(M, "u", text).move === move, B.run(M, "u", text).move);
check("«מה השעה»: the word that moved him is «השעה»", B.run(M, "u", "מה השעה").word === "השעה", B.run(M, "u", "מה השעה").word);
for (const odd of ["", "   ", "😀😀", "1234567890", "x".repeat(20000), "\u200f\u202b", "<script>", null, undefined]) { const r = B.run(M, "u", odd); check(`an odd text is read, not thrown on: ${JSON.stringify(String(odd).slice(0, 12))}`, M.moves.includes(r.move) && r.sure > 0 && r.energy >= 0 && r.energy <= 1); }
{ const t = process.cpuUsage(); for (let i = 0; i < 400; i++) B.run(M, "u", exam[i % exam.length][2]); const c = process.cpuUsage(t), us = (c.user + c.system) / 400;   // of the processor: a busy computer is not the model's time
   check("a reading takes under 5 ms", us < 5000, `${(us / 1000).toFixed(2)} ms`); }

// ── the versions («לעולם אל תסיר הנפשה קיימת», msg 9091)
{
  const c = compare(win);
  check("no version was taken out", !c.gone.length, c.gone.join(", ")); check("no version was changed", !c.changed.length, c.changed.join(", "));
  check("every version has its seal (node body/move.mjs seal)", !c.fresh.length, c.fresh.join(", "));
  const all = Object.entries(win.AzariaMoves);
  check("each movement keeps at least two, numbered from 1 and never again", all.every(([, m]) => m.versions.length >= 2 && m.versions.every((d, i) => d.v === i + 1)));
  check("the ten loops of the first day are all there, whole and in their own tempo", ["bus", "tap", "yoga", "scratch", "wave", "stretch", "jacks", "pace", "think", "meditate"].every((l) => all.some(([, m]) => m.versions[0].loop === l && m.versions[0].own)));
  check("…and hugging his knees, which had been taken out, is back", /ברכיים/.test(win.AzariaMoves.rest.versions[0].he));
  check("«מסתכל בשעון» is the version before, until another is chosen", B.get("clock").v === 1 && !B.get("clock").dial && B.get("clock", 2).dial === 1);
  const h = seat({ use: { clock: 2 } }); h.hear("u", "מה השעה"); tick(420); check("a version that was chosen is the one he moves by", +h.el.childNodes[4].childNodes[1].at.r > 0.27);
  h.set("use", {}); h.hear("u", "מה השעה"); tick(420); check("…and going back to the one before counts at once", !(+h.el.childNodes[4].childNodes[1].at.r > 0.01));
  const o = seat({ base: 100 }), y = B.get("yoga", 1), p0 = o.pulse().phase; o.move("yoga", 0.9, 1); tick(y.into + 1600); const want = B.at(y, 1600), L = win.Lineman;
  const drawn = joints(o.el), ought = [...L.shapes({ pose: want, k: 0 }, L.W).body.match(/-?[\d.]+/g).map(Number)];
  check("an original goes at the tempo it was written in, whatever the pulse", Math.max(...ought.map((v, i) => Math.abs(v - drawn[i]))) < 0.12 && o.pulse().phase > p0);
}

// ── between two movements he is his mark («נאבד החלק שגרם לו לטרנספורמציה לסמל הנקי כל פעם בין הפוזות», msg 9488)
{
  const L = win.Lineman, W = win.AzariaWays, mark = L.shapes({ pose: B.get("think").first, k: 1 }, L.W), stand = L.shapes({ pose: { x: 0, up: 0, sp: 0, hd: 0, la: 0, lf: 0, ra: 0, rf: 0, lx: 0, ly: 0, rx: 0, ry: 0, lk: 1, rk: 1 }, k: 1 }, L.W);
  // the clean mark: the whole line, nothing of a figure beside it — the same drawing as when he rests
  const clean = (s) => !s.childNodes[1].at.display && s.childNodes[1].at.width === String(mark.line.width) && s.childNodes[0].at.d === stand.body && s.childNodes[2].at.rx === String(stand.head.rx);
  // → how many times he became his mark, for how long at the least, and how many movements were begun
  const watch = (h, ms, on = clean) => { let n = 0, was = on(h.el), run = 0, least = 1e9; tick(ms, () => { const is = on(h.el); if (is && !was) { n++; run = 0; } if (is) run += 16; if (!is && was && n) least = Math.min(least, run); was = is; }); return { n, least }; };
  check("the way through his mark is the one he goes by, and the straight one is kept beside it", W.between.use === 1 && !!W.between.versions[0].mark && !W.between.versions[1].mark);
  check("no way of his has the name of a movement", Object.keys(W).every((k) => !(k in win.AzariaMoves)));
  { let begun = 0; const h = seat({ onmove: () => { begun++; } }); h.move("think"); const r = watch(h, 30000); check("by himself, from every movement to the next: his mark, clean, and it is seen", r.n === begun - 1 && r.n >= 4 && r.least >= 200, `${r.n} marks, ${begun} movements, ${r.least} ms at the least`); }
  { const h = seat({}); h.show("pace", 2); const r = watch(h, 20000); check("one movement again and again (the settings) goes through it too", r.n >= 2, `${r.n}`); }
  { const h = seat({ use: { between: 2 } }); h.move("think"); tick(600); check("«ישר מתנוחה לתנוחה», when it is chosen: never the mark", watch(h, 30000).n === 0);
    h.set("use", {}); check("…and going back to the mark counts from the next movement", watch(h, 20000).n >= 2); }
  { const h = seat({}); h.move("wait", 0.3); tick(900); const was = joints(h.el); h.hear("u", "מה השעה"); tick(112);
    check("a person who speaks while he is in a pose: he is moving at once", Math.max(...joints(h.el).map((v, i) => Math.abs(v - was[i]))) > 0.25);
    const r = watch(h, 700); check("…goes through the mark, only for a moment", r.n === 1 && r.least <= 130, JSON.stringify(r)); tick(120); const j = joints(h.el); check("…and in under a second he answers", j[8] > j[4] + 0.2, `${j[8]}`); }
  { const h = seat({}); h.move("done", 0.3); tick(900); let last = ""; const g = seat({ onmove: (m) => { last = m; } }); g.move("done", 0.3); tick(900);
    let n = 0, was = false; for (const t of ["מה השעה", "תודה רבה", "זה שוב לא עובד", "לילה טוב"]) { g.hear("u", t); tick(96, () => { const is = clean(g.el); if (is && !was) n++; was = is; }); } tick(700, () => { const is = clean(g.el); if (is && !was) n++; was = is; });
    check("words that come one after another while he is on his way: one mark, and the last of them is what he does", n === 1 && last === "rest", `${n}, ${last}`); }
  { const h = seat({}); h.hear("u", "מה השעה"); tick(700); check("the same movement asked for again is no other pose: he does not leave it", (h.hear("u", "מה השעה עכשיו"), watch(h, 500).n === 0)); }
  { const h = seat({}); h.move("rest"); tick(2000); h.move("jacks"); tick(330); h.rest(); tick(700); check("told to rest on his way through, he is his mark and nothing runs", frames.length === 0 && clean(h.el)); }
}

// ── the choices, kept once for the DGO
{
  const home = mkdtempSync(path.join(tmpdir(), "body-")), b = createBody({ home, ask: async () => [] });
  check("the page and the server know the same versions", JSON.stringify(movesOf()) === JSON.stringify(Object.fromEntries(Object.entries(win.AzariaMoves).map(([i, m]) => [i, m.versions.map((d) => d.v)]))));
  check("…and every way of his is a choice at the door by being in the table", Object.entries(win.AzariaWays).every(([i, m]) => JSON.stringify(choicesOf()[i]) === JSON.stringify(m.versions.map((d) => d.v))));
  { const w = createBody({ home: mkdtempSync(path.join(tmpdir(), "way-")), ask: async () => [] }); let said = 0; w.write({ use: { between: 2 } }); try { w.write({ use: { between: 9 } }); } catch (e) { said = e.status; } check("a way is chosen as a version is, and one that is not there is refused", w.read().use.between === 2 && said === 400); }
  check("with nothing chosen he is on", b.read().on === true && b.read().base === 72);
  b.write({ use: { clock: 2 } }); b.write({ base: 64 }); const again = createBody({ home, ask: async () => [] }).read();
  check("a choice is kept, and one does not undo another", again.use.clock === 2 && again.base === 64);
  b.write({ use: { yoga: 1 } }); check("a version chosen on one device leaves what another device chose", b.read().use.clock === 2 && b.read().use.yoga === 1);
  for (const wrong of [{ use: { clock: 9 } }, { use: { __proto__x: 1 } }, { base: 500 }, { on: "yes" }, { other: 1 }, null, []]) { let said = 0; try { b.write(wrong); } catch (e) { said = e.status; } check(`what is not a choice is refused: ${JSON.stringify(wrong)}`, said === 400 && b.read().base === 64); }
  const stats = (cpu, sys) => ({ cpu_stats: { cpu_usage: { total_usage: cpu }, system_cpu_usage: sys }, memory_stats: { usage: 900, stats: { inactive_file: 100 } } });
  let t = 0, n = 0; const on = createBody({ home, clock: () => t, ask: async (p) => (p === "/containers/json" ? [{ Id: "e1", Names: ["/rega-ov"] }] : p === "/containers/e1/json" ? { Args: ["-m", "/m/tiny-Q4.gguf"], HostConfig: { Binds: [`${home}:/m:ro`], Devices: [{ PathOnHost: "/dev/dxg" }] } } : stats(100 * ++n, 1000 * n)) });
  writeFileSync(path.join(home, "tiny-Q4.gguf"), "12345"); await on.load(); t = 5000; const l = await on.load();
  check("«עזריה ברגע»: its engine's memory and processor, as the engine says them", l.instant.running && l.instant.mem === 800 && l.instant.cpu > 0, JSON.stringify(l.instant));
  check("…and the model it holds: its name, its size, and that it is on the graphics card", l.instant.models[0].name === "tiny-Q4" && l.instant.models[0].bytes === 5 && l.instant.models[0].card);
  { const two = await createBody({ home, ask: async (p) => (p === "/containers/json" ? [{ Id: "a", Names: ["/azaria-instant-hp"] }, { Id: "b", Names: ["/rega-h1"], Image: "ghcr.io/ggml-org/llama.cpp:server" }, { Id: "c", Names: ["/regal"] }] : p.endsWith("/json") ? {} : stats(1, 1)) }).load();
    check("its app and its engine: one engine, and their memory is taken together; a name that only begins alike is neither", two.instant.count === 1 && two.instant.mem === 1600, JSON.stringify(two.instant)); }
  { let held = "unloaded"; writeFileSync(path.join(home, "r.gguf"), "1234567"); let at = 0;
    const r = createBody({ home, clock: () => (at += 5000), ask: async (p) => (p === "/containers/json" ? [{ Id: "e", Names: ["/azaria-instant-engine-hp"], Image: "llama.cpp" }] : p.endsWith("/json") ? { Args: ["/engine/engine.sh"], HostConfig: { Binds: [`${home}:/models:ro`], Devices: [{ PathOnHost: "/dev/dxg" }] } } : stats(1, 1)),
      web: async (u) => ({ data: [{ id: "lfm", status: { value: held, args: ["x", "--model", "/models/r.gguf"] } }, { id: "other", status: { value: "unloaded", args: [] } }], u }) });
    const none = (await r.load()).instant.models.length; held = "loaded"; const now2 = (await r.load()).instant.models;
    check("an engine that changes models says itself what it holds now: none, and then the one it loaded", none === 0 && now2.length === 1 && now2[0].name === "lfm" && now2[0].bytes === 7 && now2[0].card, JSON.stringify(now2)); }
  check("no engine running takes nothing", (await createBody({ home, ask: async (p) => (p === "/containers/json" ? [] : stats(1, 1)) }).load()).instant.running === false);
  check("an engine that cannot be asked is «not known», never «off»", (await createBody({ home, ask: async () => { throw new Error("no"); } }).load()).instant === null);
}

// ── the screen's own door (ui.mjs): the page's files, the choices, and what it takes
{
  process.env.DSH_HOME = mkdtempSync(path.join(tmpdir(), "body-door-")); process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
  const { createUi } = await import("./ui.mjs");
  const handle = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc: async () => ({ groups: [] }), refreshList: () => {}, office: process.env.DSH_HOME, claudeApps: () => [], claudeToken: async () => "" });
  const call = async (method, p, body, who = "owner") => {
    const req = { method, url: p, socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { ...(who ? { "x-test-signed-in": who } : {}), "sec-fetch-site": "same-origin", ...(body ? { "content-type": "application/json" } : {}) }, async *[Symbol.asyncIterator]() { if (body) yield Buffer.from(JSON.stringify(body)); } };
    const res = { status: 0, text: "", headers: {}, writeHead(s2, h) { this.status = s2; this.headers = h || {}; }, end(t) { this.text = t ? String(t) : ""; }, write() {}, on() {} };
    await handle(req, res, p, new URLSearchParams()); let data = null; try { data = JSON.parse(res.text); } catch { /* a file */ } return { status: res.status, data };
  };
  const first = await call("GET", "/ui/body"); check("GET ui/body: his choices", first.status === 200 && first.data.on === true && first.data.base === 72, JSON.stringify(first));
  const set = await call("POST", "/ui/body", { use: { clock: 2 } }); check("POST ui/body: a version is chosen, and is there when it is read again", set.status === 200 && (await call("GET", "/ui/body")).data.use.clock === 2, JSON.stringify(set));
  check("…a version that is not there is refused by the door", (await call("POST", "/ui/body", { use: { clock: 9 } })).status === 400);
  const l = await call("GET", "/ui/load"); check("GET ui/load answers with its three parts", l.status === 200 && ["app", "instant", "host"].every((k) => k in l.data), JSON.stringify(l).slice(0, 200));
  for (const f of ["body-moves.js", "body.js", "body-model.js", "body-ui.js", "body.css"]) check(`the page's own ${f} is served`, (await call("GET", `/app/${f}`)).status === 200);
  check("nobody signed in is told nothing", (await call("GET", "/ui/body", null, "")).status === 401);
}

// ── the answer of the body: at once, and never a jump
{
  const h = seat({ base: 66 }), s = h.el, was = joints(s);
  h.hear("u", "מה השעה"); tick(112);
  const near = joints(s).map((v, i) => Math.abs(v - was[i]));
  check("a tenth of a second after the question he is already moving", Math.max(...near) > 0.25, `${Math.max(...near).toFixed(2)} u`);   // more than a pixel, at the bar's own size
  tick(320); const j = joints(s); check("in under half a second his wrist is up before him", j[8] > j[4] + 0.2 && Math.abs(j[9] - j[7]) < 0.6, `${j[8]}, ${j[9]}`);
}
{
  // from every movement, at a moment of its middle, to every other: no joint goes further in one frame than a fast arm does
  let top = 0, where = "", n = 0;
  for (const a of M.moves) for (const b of M.moves) {
    const h = seat({}), s = h.el; h.move(a, 0.5); tick(320 + 37 * (n++ % 40)); h.move(b, 0.9);
    let was = joints(s); tick(560, () => { const j = joints(s), d = Math.max(...j.map((v, i) => Math.abs(v - was[i]))); if (d > top) { top = d; where = `${a} → ${b}`; } was = j; });
  }
  check(`${n} turns from one movement to another, none a jump`, top < 1, `the largest step of a joint in a frame: ${top.toFixed(2)} u (${where})`);
}
{ const h = seat({}), s = h.el; h.move("jacks", 0.9); tick(900); h.rest(); tick(700);
  check("told to rest he is his mark again, and nothing runs", frames.length === 0 && s.childNodes[1].at.width === "1" && !s.childNodes[1].at.display); }
{ const h = seat({}); h.hear("u", "מה השעה"); tick(160); h.hear("w", "הפקודה נכשלה"); let first = ""; const h2 = seat({ onmove: (m) => { first = first || m; } });
  h2.hear("u", "מה השעה"); first = ""; tick(400); h2.hear("w", "הפקודה נכשלה"); check("a step of his work does not cut his answer to a person", first === ""); tick(2200); check("…and is answered two beats later", first === "sorry", first); }

{ let last = ""; const h = seat({ onmove: (m) => { last = m; } }); h.hear("u", "היה לי יום קשה"); tick(2600); h.hear("a", "האור הכחול מתפזר באוויר יותר מהאדום."); tick(2600);
  check("a word of his own he is not sure of leaves him as he was", last === "listen", last); }

// ── the pulse
check("an ordinary request is the pulse at rest", Math.abs(B.pulseOf(0.34, B.CALM) - B.CALM) < 0.5);
check("calm is slower, alarm is faster, and both are a person's", B.pulseOf(0, B.CALM) >= 50 && B.pulseOf(1, B.CALM) <= 125 && B.pulseOf(1, B.CALM) > B.pulseOf(0.5, B.CALM));
check("«how far the talk moves it» at 0 keeps one pulse", B.pulseOf(1, 72, 0) === 72);
{ const h = seat({}); h.move("wait", 0.34); tick(60000); const p = h.pulse(); check("a minute of an ordinary moment is a minute of his pulse", Math.abs(p.phase - B.CALM) < 3, `${p.phase.toFixed(1)} beats`); }
{ calm = true; const h = seat({}); h.move("done", 0.5); check("a person who asked for less motion gets the pose, still", frames.length === 0 && !!h.el.childNodes[0].at.d);
  let told = ""; const q = seat({ onmove: (m) => { told = m; } }); q.turn("u", { move: "think", sure: 1, energy: 0.3 }); const d0 = q.el.childNodes[0].at.d; q.turn("w", { move: "sorry", sure: 1, energy: 0.5 });
  check("…and each thing that is said changes it, and is told", told === "sorry" && q.el.childNodes[0].at.d !== d0); calm = false; }
{ let last = ""; const h = seat({ onmove: (m) => { last = m; } }); h.turn("u", { move: "wait", sure: 1, energy: 0.3 }); tick(300); h.turn("w", { move: "sorry", sure: 1, energy: 0.3 }); h.turn("w", { move: "wait", sure: 1, energy: 0.3 }); tick(2500);
  check("a step that was overtaken by a newer one is let go", last === "wait", last); }
check("it asks nothing of any server", !/fetch\(|XMLHttpRequest|WebSocket|sendBeacon/.test(read("body.js") + read("body-model.js")));

console.log(bad ? `${bad} failed` : "all good");
process.exit(bad ? 1 : 0);
