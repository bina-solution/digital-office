#!/usr/bin/env node
/* frame-back.mjs — the console's «back» walks the ADDRESS, never an app's frame behind it (DGO-2677).
 *
 *     node scripts/ui-coverage/frame-back.mjs [--static <dir>] [--case <letter>]
 *
 * Measured live 2026-12-05 on the public console at 375×812 (the Shabbat manager's walk, shot
 * context/private/daily/2026-12-04-fri/shabbat/08-glim/shots/console-375-back-desync.jpg): every app opened
 * after the first needed TWO backs, and Documents → home → Files → one back showed Documents under the
 * address and the title of «קבצים». The shell re-aimed its one kept frame with `f.src = …`, and a frame
 * navigated that way is a new entry in the page's one back list (HTML «navigate»: only the same URL from
 * the same origin is a replace), so «back» moved the frame and left the address where it was.
 *
 * This runs the CHECKOUT's console — static/index.html and every script it loads, unchanged — in a headless
 * Chromium, with no office: a stub of the console's few `/api/*` answers and two same-origin apps (`/a/drive/`,
 * `/a/mail/`) on 127.0.0.1:<p1>, and an app on its own host (Documents) on localhost:<p2> — another origin
 * and another site, as `my-docs.hp-laptop.console…` is to the console. A frame on another host cannot be read
 * from the page, so where each frame IS comes from the browser (DevTools: the frame tree, and the
 * out-of-process frames as targets of their own). Each case starts on a fresh tab; after every step it
 * prints the history length the step added, the address, the shell's title and the frame's own URL.
 *
 * `--static <dir>` serves another console static directory (e.g. a worktree of the commit before the fix):
 * the same walk, red before and green after. Exit 0 = every case holds, 1 = one does not, 2 = NOT RUN
 * (no Chromium here: set UI_CHROME_BIN, as the ui-capture image does).
 */
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const arg = (name) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : null; };
const STATIC = path.resolve(arg("--static") || path.join(HERE, "../../platform-base/console/static"));
const ONLY = arg("--case");
const CHROME = [process.env.UI_CHROME_BIN, "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"]
  .find((p) => p && fs.existsSync(p));
if (!CHROME) { console.log("NOT RUN no Chromium here (set UI_CHROME_BIN)"); process.exit(2); }
if (!fs.existsSync(path.join(STATIC, "index.html"))) { console.log(`NOT RUN no console at ${STATIC}`); process.exit(2); }

// ── the console, with no office behind it ─────────────────────────────────────────────────────────
// An app page: its title, a route of its own on request — what its rail does (`history.pushState`) — and, on request,
// work it guards with «Leave site?» (`beforeunload`), as Files does during an upload and Mail with unsaved rules.
const appPage = (name) => `<!doctype html><meta charset="utf-8"><title>${name}</title><body style="margin:0"><h1 style="height:90vh">${name}</h1><script>
let busy = false;
addEventListener("beforeunload", (e) => { if (busy) { e.preventDefault(); e.returnValue = ""; } });
addEventListener("message", (e) => {
  if (e.data && e.data.type === "test:route") history.pushState(null, "", e.data.path);
  if (e.data && e.data.type === "test:guard") busy = true;
});
</script></body>`;
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".json": "application/json" };
let DOCS = "";   // Documents' own host, known once its server listens
const API = {
  "/api/me": () => ({ name: "בדיקה" }),
  "/api/version": () => ({ shell: "frame-back", registry: "frame-back" }),
  "/api/office": () => ({ installed: true, office: { name: "בדיקה" } }),
  "/api/signout": () => ({ url: "" }),
  "/api/shade-notes": () => ({ ok: false }),
  "/api/modules": () => ({ modules: [
    { id: "my-docs", name: "מסמכים", icon: "file", external: true, url: DOCS + "/docs/" },
    { id: "drive", name: "קבצים", icon: "folder", embed: "/a/drive/" },
    { id: "mail", name: "דואר", icon: "mail", embed: "/a/mail/" },
  ] }),
};
function shellServer(q, r) {
  const u = new URL(q.url, "http://x");
  const send = (code, type, body) => { r.writeHead(code, { "content-type": type, "cache-control": "no-store" }); r.end(body); };
  if (API[u.pathname]) return send(200, TYPES[".json"], JSON.stringify(API[u.pathname]()));
  if (u.pathname.startsWith("/api/") || u.pathname.startsWith("/a/app-management/")) return send(404, TYPES[".json"], "{}");
  const app = /^\/a\/(drive|mail)\//.exec(u.pathname);
  if (app) return send(200, TYPES[".html"], appPage(app[1] + " " + u.pathname));
  const file = path.join(STATIC, path.normalize(u.pathname === "/" ? "/index.html" : u.pathname));
  if (!file.startsWith(STATIC) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, "text/plain", "no");
  send(200, TYPES[path.extname(file)] || "application/octet-stream", fs.readFileSync(file));
}
const listen = (fn) => new Promise((ok) => { const s = http.createServer(fn); s.listen(0, "127.0.0.1", () => ok(s)); });
const S = await listen(shellServer);
const D = await listen((q, r) => { r.writeHead(200, { "content-type": TYPES[".html"] }); r.end(appPage("docs " + q.url)); });
const SHELL = `http://127.0.0.1:${S.address().port}`;
DOCS = `http://localhost:${D.address().port}`;

// ── a headless Chromium, driven over its DevTools protocol (node's own WebSocket) ────────────────────
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "frame-back-"));
const chrome = spawn(CHROME, ["--headless=new", "--no-sandbox", "--no-first-run", "--remote-debugging-port=0",
  "--user-data-dir=" + profile, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const wsUrl = await new Promise((ok, no) => {
  let buf = ""; const t = setTimeout(() => no(new Error("Chromium did not start: " + buf.slice(-300))), 30000);
  chrome.stderr.on("data", (d) => { buf += d; const m = /ws:\/\/\S+/.exec(buf); if (m) { clearTimeout(t); ok(m[0]); } });
});
const ws = new WebSocket(wsUrl);
await new Promise((ok) => ws.addEventListener("open", ok));
let seq = 0; const pending = new Map();
// «Leave site?» is answered as the case says (`DIALOG.leave`) and counted; a frame on another site is a target of its
// own, so each one that attaches gets its dialogs reported too
const DIALOG = { leave: true, seen: [] };
ws.addEventListener("message", (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); return; }
  if (m.method === "Page.javascriptDialogOpening") {
    DIALOG.seen.push(m.params.type);
    cdp("Page.handleJavaScriptDialog", { accept: DIALOG.leave }, m.sessionId);
  }
  if (m.method === "Target.attachedToTarget") cdp("Page.enable", {}, m.params.sessionId);
});
const cdp = (method, params = {}, sessionId) => new Promise((ok) => { const id = ++seq; pending.set(id, ok); ws.send(JSON.stringify({ id, method, params, sessionId })); });
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const SETTLE = 900;   // a step's navigations, its hashchange and the shell's route() — on a loaded machine too

async function tab(width, height) {
  const { result: { targetId } } = await cdp("Target.createTarget", { url: "about:blank" });
  const { result: { sessionId } } = await cdp("Target.attachToTarget", { targetId, flatten: true });
  await cdp("Page.enable", {}, sessionId);
  await cdp("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: false, flatten: true }, sessionId);
  await cdp("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 1024 }, sessionId);
  const ev = async (expression) => {
    const r = await cdp("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true }, sessionId);
    if (r.result && r.result.exceptionDetails) throw new Error(expression + " → " + JSON.stringify(r.result.exceptionDetails.exception || r.result.exceptionDetails.text));
    return r.result.result.value;
  };
  // where the page's frames ARE: an in-process frame from the frame tree, one on another site as a target of its own
  const frames = async () => {
    const tree = (await cdp("Page.getFrameTree", {}, sessionId)).result.frameTree;
    const own = (tree.childFrames || []).map((c) => c.frame.url);
    const other = (await cdp("Target.getTargets")).result.targetInfos.filter((x) => x.type === "iframe" && x.attached).map((x) => x.url);
    return own.concat(other);
  };
  const close = () => cdp("Target.closeTarget", { targetId });
  // a press in the middle of the shell's frame: the person's activation inside the app, which «Leave site?» needs
  const press = async () => {
    const r = await ev(`(() => { const b = document.getElementById("frame").getBoundingClientRect(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; })()`);
    for (const type of ["mousePressed", "mouseReleased"]) await cdp("Input.dispatchMouseEvent", { type, x: r.x, y: r.y, button: "left", clickCount: 1 }, sessionId);
  };
  return { ev, frames, close, press, resize: (w, h) => cdp("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: w < 1024 }, sessionId) };
}

// ── the walk ───────────────────────────────────────────────────────────────────────────────────────
const short = (u) => String(u || "-").replace(SHELL, "").replace(DOCS, "docs-host");
// which module a frame's URL belongs to, and the inner route it is on
const appOf = (u) => (String(u).startsWith(DOCS + "/docs/") ? "my-docs" : (/^\/a\/(drive|mail)\//.exec(String(u).replace(SHELL, "")) || [])[1] || null);
async function look(t, base) {
  const s = await t.ev(`({ len: history.length, hash: location.hash, title: (document.getElementById("viewTitle") || {}).textContent || "",
    framed: !document.getElementById("embedwrap").classList.contains("hidden"),
    attr: (document.getElementById("frame") || { getAttribute: () => "" }).getAttribute("src") })`);
  const fr = await t.frames();
  return { ...s, added: s.len - base, frame: fr.length === 1 ? fr[0] : fr.join(",") };
}
// the title column: the app's name in the shell's bar (the home writes its date there, cut to a word)
const line = (step, s) => `     ${step.padEnd(36)} +${String(s.added).padEnd(3)} ${(s.hash || "#").padEnd(22)} ${(s.framed ? s.title : "(home)").slice(0, 8).padEnd(8)} ${short(s.frame)}`;

const CASES = [];
const kase = (letter, name, width, run) => CASES.push({ letter, name, width, run });
let failed = 0;

async function begin(width) {
  DIALOG.leave = true; DIALOG.seen = [];
  const t = await tab(width, width < 1024 ? 812 : 800);
  await t.ev(`location.href = ${JSON.stringify(SHELL + "/#/")}`);
  for (let i = 0; i < 60; i++) {   // the shell is up once its registry is in
    await sleep(250);
    try { if (await t.ev(`typeof MODULES !== "undefined" && MODULES.length === 3 && !!document.querySelector(".bottomnav, .dk")`)) break; } catch (e) { /* loading */ }
  }
  await sleep(SETTLE);
  const base = await t.ev("history.length");
  const out = [];
  const step = async (label, expr) => { if (expr) await t.ev(expr); await sleep(SETTLE); const s = await look(t, base); out.push(line(label, s)); return s; };
  const open = (id, rest = "") => step(`open ${id}${rest}`, `location.hash = ${JSON.stringify("#/m/" + id + rest)}`);
  const back = () => step("back", "history.back()");
  const route = (p) => step(`the app's own route ${p}`, `document.getElementById("frame").contentWindow.postMessage({ type: "test:route", path: ${JSON.stringify(p)} }, "*")`);
  // the app starts work it guards, after the person pressed in it
  const guard = async () => { await t.press(); return step("the app guards its work", `document.getElementById("frame").contentWindow.postMessage({ type: "test:guard" }, "*")`); };
  return { t, out, step, open, back, route, guard };
}
// The rule a phone's step must keep: the address names the screen. An app's address → the frame shows that app
// (its pane visible, its title); the home → no frame over it.
function phoneHolds(s) {
  const m = /^#\/m\/([^/?]+)/.exec(s.hash);
  if (!m) return !s.framed ? "" : `the home's address ${s.hash || "#/"} over a frame on ${short(s.frame)}`;
  if (!s.framed) return `${s.hash} with no frame showing`;
  if (appOf(s.frame) !== m[1]) return `${s.hash} («${s.title}») while the frame shows ${short(s.frame)}`;
  return "";
}

kase("A", "home → Documents → back: one back home", 375, async (w) => {
  await w.open("my-docs");
  const s = await w.back();
  return s.hash === "#/" ? "" : `one back left the address on ${s.hash}`;
});
kase("B", "Documents again: every open is ONE back, and adds ONE entry", 375, async (w) => {
  const a = await w.open("my-docs"); await w.back();
  const b = await w.open("my-docs");
  const c = await w.back();
  if (c.hash !== "#/") return `the second open needed more than one back (after one: ${c.hash})`;
  return b.added === a.added ? "" : `the second open added ${b.added} entries, the first ${a.added}`;
});
kase("C", "Documents → home → Files → back: the address and the screen together", 375, async (w) => {
  await w.open("my-docs"); await w.step("home", `location.hash = "#/"`);
  const f = await w.open("drive");
  const bad = phoneHolds(f); if (bad) return "on Files: " + bad;
  const s = await w.back();
  if (s.hash !== "#/") return `one back from Files: ${phoneHolds(s) || s.hash}`;
  // …and the back loads nothing behind the home: the frame keeps the app it had
  return short(s.frame) === short(f.frame) ? phoneHolds(s) : `the back to the home moved the hidden frame to ${short(s.frame)}`;
});
kase("D", "back inside an app is the app's: Files' own route, back, back", 375, async (w) => {
  await w.open("drive");
  const r = await w.route("/a/drive/folder/5");
  if (r.hash !== "#/m/drive/folder/5") return `the app's route did not reach the address (${r.hash})`;
  const s = await w.back();
  if (s.hash !== "#/m/drive" || short(s.frame) !== "/a/drive/") return `back inside Files: ${s.hash} over ${short(s.frame)}`;
  const h = await w.back();
  return h.hash === "#/" ? "" : `the next back did not reach the home (${h.hash})`;
});
kase("E", "a link to another screen of the same app, then back ×3: never out of step", 375, async (w) => {
  await w.open("drive"); await w.route("/a/drive/folder/5");
  await w.open("drive", "/folder/9");
  const seen = [];
  for (let i = 0; i < 3; i++) {
    const s = await w.back(); seen.push(s.hash);
    const bad = phoneHolds(s); if (bad) return `back ${i + 1}: ${bad}`;
    // the address's tail IS the app's path under its mount (`#/m/drive/folder/5` ⇄ `/a/drive/folder/5`)
    const tail = short(s.frame).replace(/^\/a\/drive/, "").replace(/^\/$/, "");
    if (s.framed && s.hash !== "#/m/drive" + tail) return `back ${i + 1}: ${s.hash} while the frame is on ${short(s.frame)}`;
  }
  return seen[seen.length - 1] === "#/" ? "" : `three backs ended on ${seen.join(" → ")}`;
});
kase("H", "Documents → Files: Files' own route still reaches the address, and every back keeps them together", 375, async (w) => {
  await w.open("my-docs");
  await w.open("drive");                    // the frame re-aimed: its window is a new one
  const r = await w.route("/a/drive/folder/5");
  if (r.hash !== "#/m/drive/folder/5") return `after the re-aim the app's route did not reach the address (${r.hash})`;
  const want = ["#/m/drive", "#/m/my-docs", "#/"];
  for (let i = 0; i < want.length; i++) {
    const s = await w.back();
    const bad = phoneHolds(s); if (bad) return `back ${i + 1}: ${bad}`;
    if (s.hash !== want[i]) return `back ${i + 1} reached ${s.hash}, not ${want[i]}`;
  }
  return "";
});
kase("F", "a phone widened into the desk: emptying its frame adds no entry", 375, async (w) => {
  const o = await w.open("my-docs");
  await w.t.resize(1280, 800); await sleep(1500);
  const s = await w.step("widened → the desk", "");
  if (s.added !== o.added) return `the take-over added ${s.added - o.added} entr${s.added - o.added === 1 ? "y" : "ies"}`;
  if (s.attr !== "about:blank") return `the phone's frame was not emptied (src ${s.attr})`;
  const b = await w.back();
  return b.hash === "#/" ? "" : `one back from the desk stayed on ${b.hash}`;
});
kase("G", "the desk with a live budget of one: a window put to sleep and woken adds no entry", 1280, async (w) => {
  await w.t.ev(`BinaDesktop.wm.setPref("live", 1)`);
  const a = await w.open("drive");
  const b = await w.open("mail");           // Files sleeps
  const c = await w.open("drive");          // Files wakes, Mail sleeps
  const per = [a.added, b.added - a.added, c.added - b.added];
  if (per.some((n) => n !== 1)) return `entries added per open: ${per.join(", ")} (one each is the address alone)`;
  // every window that is awake shows its own app — a back never puts one window's page into another's frame
  const own = () => w.t.ev(`BinaDesktop.wm.wins().filter((x) => !x.sleeping && !x.native && x.frame)
    .map((x) => { let p = "?"; try { p = x.frame.contentWindow.location.pathname; } catch (e) { /* not ours */ } return p.startsWith("/a/" + x.mid + "/") ? "" : x.mid + " shows " + p; })
    .filter(Boolean).join("; ")`);
  const seen = [];
  for (let i = 0; i < 3; i++) {
    seen.push((await w.back()).hash);
    const wrong = await own(); if (wrong) return `back ${i + 1}: ${wrong}`;
  }
  return seen.join(" → ") === "#/m/mail → #/m/drive → #/" ? "" : `three backs: ${seen.join(" → ")}`;
});
kase("I", "Files guards an upload: «Leave site?» is still asked — stay keeps Files, leave goes on, no entry", 375, async (w) => {
  const a = await w.open("drive");
  await w.guard();
  DIALOG.leave = false;
  const b = await w.open("mail");
  if (!DIALOG.seen.includes("beforeunload")) return "the browser did not ask «Leave site?» for Files' guarded work";
  if (short(b.frame) !== "/a/drive/") return `the person stayed, and the frame went to ${short(b.frame)}`;
  DIALOG.leave = true; DIALOG.seen = [];
  const c = await w.open("my-docs");
  if (!DIALOG.seen.includes("beforeunload")) return "the second time the browser did not ask";
  if (appOf(c.frame) !== "my-docs") return `the person left, and the frame is on ${short(c.frame)}`;
  const per = [a.added, b.added - a.added, c.added - b.added];
  if (per.some((n) => n !== 1)) return `entries added per open: ${per.join(", ")} (one each is the address alone)`;
  const want = ["#/m/mail", "#/m/drive", "#/"];
  for (let i = 0; i < want.length; i++) {
    const s = await w.back();
    const bad = phoneHolds(s); if (bad) return `back ${i + 1}: ${bad}`;
    if (s.hash !== want[i]) return `back ${i + 1} reached ${s.hash}, not ${want[i]}`;
  }
  return "";
});
kase("J", "Documents on its own host guards its work: asked across origins too, and no entry", 375, async (w) => {
  const a = await w.open("my-docs");
  await w.guard();
  const b = await w.open("drive");
  if (!DIALOG.seen.includes("beforeunload")) return "the browser did not ask «Leave site?» for Documents' guarded work";
  if (short(b.frame) !== "/a/drive/") return `the person left, and the frame is on ${short(b.frame)}`;
  if (b.added - a.added !== 1) return `the open after leaving added ${b.added - a.added} entries`;
  const s = await w.back();
  return s.hash === "#/m/my-docs" ? phoneHolds(s) : `one back reached ${s.hash}`;
});

console.log(`console: ${STATIC}\nshell ${SHELL} · Documents on ${DOCS}\n`);
console.log(`     ${"step".padEnd(36)} ${"len".padEnd(4)} ${"address".padEnd(22)} ${"title".padEnd(8)} the frame's own URL`);
try {
  for (const c of CASES) {
    if (ONLY && c.letter !== ONLY) continue;
    const w = await begin(c.width);
    let why;
    try { why = await c.run(w); } catch (e) { why = "threw: " + e.message; }
    await w.t.close();
    if (why) failed++;
    console.log(`${why ? "FAIL" : "PASS"} ${c.letter} ${c.name} (${c.width}px)\n${w.out.join("\n")}${why ? "\n     ✗ " + why : ""}\n`);
  }
} finally {
  chrome.kill(); S.close(); D.close(); ws.close();
  await new Promise((ok) => { chrome.once("exit", ok); setTimeout(ok, 3000); });
  fs.rmSync(profile, { recursive: true, force: true });
}
console.log(failed ? `${failed} FAILED` : "all held");
process.exit(failed ? 1 : 0);
