// server.mjs — «dgo-browser»: the DGO's browser, streamed as HTML.
//
//   GET  /            the screen (static/)                 GET  /healthz        alive, and whether Chromium sleeps
//   WS   /ws          one viewer: the page out, hands in   GET  /ev + POST /in  the same line where a socket cannot pass
//   GET  /m?t=&u=     a film the page plays: its pieces after number `n`, or the file itself, by range
//   GET  /r?t=&u=     a page's picture, font or style      POST /up?t=&name=    a file for the page's file field
//   GET  /dl/<id>     a file the page downloaded
// The CLI's verbs (/v1/…) are on a unix socket and on no port: the pages run in this container too, and a page can
// ask any port of it.
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import zlib from "node:zlib";
import { pipeline } from "node:stream/promises";
import { fileURLToPath } from "node:url";
import { WebSocketServer } from "ws";
import { Browser } from "./browser.mjs";
import { Engine } from "./engine.mjs";
import { Gate, sameOrigin } from "./gate.mjs";
import { address, screen } from "./rules.mjs";
import { wayOut } from "./way-out.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const E = process.env;
const PORT = Number(E.PORT || 8790);
const RRWEB = E.RRWEB_DIR || path.join(HERE, "node_modules/@rrweb");
const gate = new Gate((E.DGO_BROWSER_PEERS || `console traefik-deployment traefik-${E.DEPLOYMENT_NAME || "bina-deployment"} dgo-net`).split(/\s+/).filter(Boolean));
const SOCKET = E.DGO_BROWSER_SOCKET || "/tmp/dgo-browser.sock";
const out = await wayOut({ allow: (E.DGO_BROWSER_ALLOW || "").split(/[\s,]+/).filter(Boolean) });
const minutes = (v, or) => (Number(v) > 0 ? Number(v) : or) * 60e3;

const engine = new Engine({ bin: E.CHROMIUM || "/usr/bin/chromium", profile: E.PROFILE || "/profile", args: [
  // everything Chromium asks goes through way-out.mjs — "<-loopback>" takes back its own exception for this container
  `--proxy-server=http://127.0.0.1:${out.port}`, "--proxy-bypass-list=<-loopback>",
  ...(E.CHROMIUM_ARGS || "--renderer-process-limit=8 --lang=he-IL").split(/\s+/).filter(Boolean)] });
const browser = new Browser({
  engine, data: E.DATA || "/data", search: E.DGO_BROWSER_SEARCH || undefined,
  recorder: fs.readFileSync(path.join(RRWEB, "record/umd/record.min.js"), "utf8"),
  agent: fs.readFileSync(path.join(HERE, "page/agent.js"), "utf8"), media: fs.readFileSync(path.join(HERE, "page/media.js"), "utf8"),
  limits: { tabs: Number(E.DGO_BROWSER_TABS) || 24, discardMs: minutes(E.DGO_BROWSER_DISCARD_MIN, 3), sleepMs: minutes(E.DGO_BROWSER_SLEEP_MIN, 5) },
});

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml" };
// The replayed page inherits this policy: whatever a site writes, the viewer's machine asks nobody but the DGO, and runs
// only what carries this opening's own number, which a site cannot know (WebKit's frame needs it: static/app.js `hears`).
const csp = (nonce) => `default-src 'none'; script-src 'nonce-${nonce}'; ` + "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' blob:; " +
  "connect-src 'self' ws: wss:; frame-src 'none'; form-action 'none'; base-uri 'self'";
const STATIC = { "/": path.join(HERE, "static/index.html"), "/app.js": path.join(HERE, "static/app.js"), "/media.js": path.join(HERE, "static/media.js"), "/app.css": path.join(HERE, "static/app.css"),
  "/replay.js": path.join(RRWEB, "replay/umd/replay.min.js"), "/replay.css": path.join(RRWEB, "replay/dist/style.min.css") };
const stamp = Object.fromEntries(Object.entries(STATIC).filter(([k]) => k !== "/").map(([k, f]) => [k, crypto.createHash("sha1").update(fs.readFileSync(f)).digest("hex").slice(0, 10)]));

const say = (res, status, body, headers = {}) => {
  const json = typeof body === "object" && !Buffer.isBuffer(body);
  const type = headers["content-type"] || "";
  if (body.length > 1500 && /^text\/|svg/.test(type) && /\bgzip\b/.test(res.req.headers["accept-encoding"] || "")) {
    body = zlib.gzipSync(body, { level: 5 });
    headers = { ...headers, "content-encoding": "gzip", vary: "accept-encoding" };
  }
  res.writeHead(status, { "content-type": json ? "application/json; charset=utf-8" : "text/plain; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff", ...headers });
  res.end(json ? JSON.stringify(body) : body);
};

// A viewer is a line with two ends, whatever carries it.
function viewer(send, waiting, q) {
  const can = JSON.stringify(String(q.get("can") || "").split(" ").filter((c) => /^\w+:\w+$/.test(c)).slice(0, 40));
  return { send, waiting, tab: null, pixels: false, behind: false, own: new Set(), under: new Set(), can: can === "[]" ? "" : can, screen: screen({ w: q.get("w"), h: q.get("h"), dpr: q.get("dpr"), touch: q.get("touch") === "1" }) };
}
// `tab`: the tab the link names. `open`: an address the link asks for — the tab that already shows it, or a new one.
function named(q) {
  const u = q.get("open") && address(q.get("open"), browser.search);
  if (!u) return q.get("tab") || "";
  return ([...browser.tabs.values()].find((t) => t.url === u) || browser.open(u)).id;
}
const start = (v, q) => (async () => browser.look(v, named(q)))().catch((e) => v.send(JSON.stringify({ t: "bad", why: "engine", say: e.message })));
const heard = (v, m) => { if (m && typeof m === "object" && typeof m.k === "string") browser.hand(v, m); };

// The line without a socket. The console ends every stream it carries after 55 s, so what was said is kept, by
// number: the browser comes back with the last number it heard and goes on from there, on the same page.
const streams = new Map();
function stream(q) {
  const id = crypto.randomBytes(18).toString("base64url");
  let n = 0, res = null, kept = [], bytes = 0, gone = null;
  const s = { begun: false, v: null, carry(to, from) {
    clearTimeout(gone);
    if (res && res !== to) res.end();
    res = to;
    to.write("retry: 60\n\n");
    for (const [i, m] of kept) if (i > from) to.write(m);
    if (from >= 0 && kept.length && kept[0][0] > from + 1 && s.v.tab) browser.again(s.v.tab);      // more was said than is kept
    const beat = setInterval(() => to.write(": \n\n"), 15000);
    to.on("close", () => {
      clearInterval(beat);
      if (res !== to) return;
      res = null;
      gone = setTimeout(() => { streams.delete(id); browser.leave(s.v); }, 15000);
    });
  } };
  s.v = viewer((m) => {
    // a socket packs what it carries and a stream does not: a page's text is five times itself without this
    const text = `id: ${id}.${++n}\n` + (typeof m !== "string" ? `event: b\ndata: ${m.toString("base64")}\n\n`
      : m.length > 3000 ? `event: z\ndata: ${zlib.deflateRawSync(m, { level: 4 }).toString("base64")}\n\n` : `data: ${m}\n\n`);
    kept.push([n, text]); bytes += text.length;
    while (bytes > 12e6 && kept.length > 1) bytes -= kept.shift()[1].length;
    if (res) res.write(text);
  }, () => (res ? res.writableLength : 0), q);
  streams.set(id, s);
  s.v.send(JSON.stringify({ t: "line", id }));
  return s;
}
async function body(req, max) {
  const parts = []; let n = 0;
  for await (const c of req) { n += c.length; if (n > max) throw new Error("too large"); parts.push(c); }
  return Buffer.concat(parts);
}

async function verbs(req, res, url) {
  const [, , verb, id] = url.pathname.split("/");
  const find = () => {
    const u = url.searchParams.get("url");
    if (u) { const a = address(u, browser.search); if (!a) throw new Error(`not an address: ${u}`); return { tab: browser.open(a), mine: true }; }
    const tab = browser.tabs.get(id) || [...browser.tabs.values()].find((t) => id && t.id.startsWith(id));
    if (!tab) throw new Error(`no tab ${id || ""}`);
    return { tab };
  };
  const done = async (f, fn) => { try { return await fn(f.tab); } finally { if (f.mine && !url.searchParams.has("keep")) await browser.close(f.tab.id); } };
  if (verb === "status") return say(res, 200, { ok: true, awake: engine.awake, sandbox: engine.sandbox, tabs: browser.list(), viewers: browser.list().reduce((n, t) => n + t.watched, 0) });
  if (verb === "tabs") return say(res, 200, browser.list());
  if (req.method !== "POST") return say(res, 405, { error: "POST" });
  if (verb === "open") { const f = find(); await browser.work(f.tab, 15000, async () => {}); return say(res, 200, { id: f.tab.id, url: f.tab.url, title: f.tab.title }); }
  if (verb === "close") { const f = find(); await browser.close(f.tab.id); return say(res, 200, { closed: f.tab.id }); }
  if (verb === "text") return say(res, 200, await done(find(), (t) => browser.text(t)));
  if (verb === "shot") return say(res, 200, await done(find(), (t) => browser.shot(t, url.searchParams.has("full"))), { "content-type": "image/png" });
  if (verb === "wake") { await browser.wake(); return say(res, 200, { awake: true }); }
  if (verb === "sleep") { await browser.sleep(); return say(res, 200, { awake: false }); }
  return say(res, 404, { error: `no verb ${verb}` });
}

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, "http://x");
    const p = url.pathname, q = url.searchParams;
    if (p === "/healthz") return say(res, 200, { ok: true, awake: engine.awake });
    if (!(await gate.admits(req.socket.remoteAddress))) return say(res, 403, "this opens through the DGO's console only\n");
    if (STATIC[p] && req.method === "GET") {
      const page = p === "/";
      // somebody opens the screen: Chromium wakes while the screen is still on its way to them, and not after it. A door
      // that only asks whether the app is there (a health check, the console's catalog) is no person, and wakes nobody.
      if (page && /^(document|iframe)$/.test(req.headers["sec-fetch-dest"] || "")) browser.wake().catch(() => {});
      let b = fs.readFileSync(STATIC[p]);
      const nonce = page && crypto.randomBytes(16).toString("base64");
      if (page) b = b.toString("utf8").replaceAll("<script ", `<script nonce="${nonce}" `).replace(/(src|href)="([a-z]+\.(?:js|css))"/g, (w, a, f) => (stamp["/" + f] ? `${a}="${f}?v=${stamp["/" + f]}"` : w));
      return say(res, 200, b, { "content-type": TYPES[path.extname(STATIC[p])], "cache-control": page ? "no-cache" : "private, max-age=31536000, immutable", ...(page ? { "content-security-policy": csp(nonce) } : {}) });
    }
    if (!sameOrigin(req.headers)) return say(res, 403, "another site's page may not ask this\n");
    if (p === "/r" && req.method === "GET") {
      const t = browser.tabs.get(q.get("t"));
      const u = q.get("u") || "";
      const a = t && await browser.asset(t, u, (x) => `r?t=${t.id}&u=${x ? encodeURIComponent(x) : ""}`).catch(() => null);
      // named a style, or the viewer's browser says of a missing sheet that its type is wrong, on top of the 404
      if (!a) return say(res, 404, "", { "content-type": "text/css", "cache-control": "no-store" });
      return say(res, 200, a.body, { "content-type": a.type, "cache-control": "private, max-age=3600", "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox" });
    }
    if (p === "/m" && req.method === "GET") {
      const t = browser.tabs.get(q.get("t")), u = q.get("u") || "";
      if (u.startsWith("blob:whole-")) {
        const r = t && browser.reel(t, u), f = r && await r.whole(10000);
        if (!f) return say(res, 404, "");
        const m = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range || ""), a = m ? Number(m[1]) : 0, z = Math.min(f.body.length - 1, m && m[2] ? Number(m[2]) : Infinity);
        if (a > z) return say(res, 416, "", { "content-range": `bytes */${f.body.length}` });
        return say(res, m ? 206 : 200, f.body.subarray(a, z + 1), { "content-type": f.type, "content-length": z - a + 1, "accept-ranges": "bytes", ...(m ? { "content-range": `bytes ${a}-${z}/${f.body.length}` } : {}), "content-security-policy": "default-src 'none'; sandbox" });
      }
      if (u.startsWith("blob:")) {
        const r = t && browser.reel(t, u), n = Math.max(0, Number(q.get("n")) | 0);
        const b = r && await r.since(n, 20000);
        return b ? say(res, 200, b, { "content-type": "application/octet-stream" }) : say(res, 410, "");
      }
      const f = t && await browser.film(t, out.port, u, /^bytes=\d*-\d*$/.test(req.headers.range || "") ? req.headers.range : "", q.get("k") || "").catch(() => null);
      if (!f) return say(res, 404, "");
      if (res.destroyed) return void f.body.destroy();                // whoever asked is gone
      res.writeHead(f.status, { ...f.headers, "cache-control": "private, max-age=3600", "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'; sandbox" });
      return void await pipeline(f.body, res).catch(() => {});
    }
    if (p === "/ev" && req.method === "GET") {
      res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store, no-transform", "x-accel-buffering": "no" });
      const [id, n] = String(req.headers["last-event-id"] || "").split(".");
      const s = streams.get(id) || stream(q);
      s.carry(res, streams.get(id) === s && n ? Number(n) : -1);
      return s.begun ? undefined : void (s.begun = true, start(s.v, q));
    }
    if (p === "/in" && req.method === "POST") {
      const s = streams.get(q.get("s"));
      if (!s) return say(res, 410, "");
      for (const m of JSON.parse((await body(req, 4e6)).toString("utf8"))) heard(s.v, m);
      return say(res, 204, "");
    }
    if (p === "/up" && req.method === "POST") {
      const t = browser.tabs.get(q.get("t"));
      if (!t || !t.chooser) return say(res, 409, "the page is not waiting for a file\n");
      const dir = path.join(browser.files, "up", crypto.randomBytes(8).toString("hex"));
      fs.mkdirSync(dir, { recursive: true });
      const file = path.join(dir, path.basename(q.get("name") || "file").replace(/[\0/\\]/g, "_") || "file");
      await pipeline(req, fs.createWriteStream(file, { mode: 0o600 }));
      (t.gifts ||= []).push(file);
      if (q.get("last") === "1") { const all = t.gifts; t.gifts = []; await browser.give(t, all); }
      return say(res, 200, { ok: true });
    }
    if (p.startsWith("/dl/") && req.method === "GET") {
      const id = p.slice(4), d = browser.downloads.get(id);
      if (!d || !d.ready) return say(res, 404, "");
      const file = path.join(browser.files, "down", id);
      res.writeHead(200, { "content-type": "application/octet-stream", "content-length": fs.statSync(file).size, "content-disposition": `attachment; filename*=UTF-8''${encodeURIComponent(d.name)}`, "cache-control": "no-store", "x-content-type-options": "nosniff" });
      return void await pipeline(fs.createReadStream(file), res);
    }
    return say(res, 404, "");
  } catch (e) {
    if (res.headersSent) return res.destroy();
    say(res, 500, { error: e.message });
  }
});

const wss = new WebSocketServer({ noServer: true, maxPayload: 4e6, perMessageDeflate: { threshold: 1024, zlibDeflateOptions: { level: 3 }, concurrencyLimit: 4 } });
server.on("upgrade", async (req, sock, head) => {
  sock.on("error", () => sock.destroy());
  const url = new URL(req.url, "http://x");
  if (url.pathname !== "/ws" || !sameOrigin(req.headers) || !(await gate.admits(sock.remoteAddress))) return sock.end("HTTP/1.1 403 Forbidden\r\nconnection: close\r\n\r\n");
  wss.handleUpgrade(req, sock, head, (ws) => {
    const v = viewer((m) => { if (ws.readyState === 1) ws.send(m, { compress: typeof m === "string" }); }, () => ws.bufferedAmount, url.searchParams);
    let alive = true;
    ws.on("pong", () => { alive = true; });
    ws.on("message", (d) => { let m; try { m = JSON.parse(d.toString()); } catch { return; } heard(v, m); });
    ws.on("error", () => {});
    const beat = setInterval(() => { if (!alive) return ws.terminate(); alive = false; ws.ping(); }, 25000);
    ws.on("close", () => { clearInterval(beat); browser.leave(v); });
    start(v, url.searchParams);
  });
});

// Yesterday's downloads and uploads are nobody's any more.
fs.rmSync(browser.files, { recursive: true, force: true });
setInterval(() => {
  for (const [id] of browser.downloads) { try { if (Date.now() - fs.statSync(path.join(browser.files, "down", id)).mtimeMs > 3600e3) { fs.rmSync(path.join(browser.files, "down", id), { force: true }); browser.downloads.delete(id); } } catch { /* not there yet */ } }
  try { for (const d of fs.readdirSync(path.join(browser.files, "up"))) { const f = path.join(browser.files, "up", d); if (Date.now() - fs.statSync(f).mtimeMs > 3600e3) fs.rmSync(f, { recursive: true, force: true }); } } catch { /* none */ }
}, 600e3).unref();

process.on("unhandledRejection", (e) => console.error(`[server] ${e && e.message}`));
fs.rmSync(SOCKET, { force: true });
const own = http.createServer(async (req, res) => {
  try { await verbs(req, res, new URL(req.url, "http://x")); } catch (e) { if (res.headersSent) res.destroy(); else say(res, 500, { error: e.message }); }
});
own.listen(SOCKET, () => fs.chmodSync(SOCKET, 0o600));
for (const s of ["SIGTERM", "SIGINT"]) process.on(s, () => { server.close(); browser.sleep().catch(() => {}).finally(() => process.exit(0)); });
server.listen(PORT, () => console.log(`[server] dgo-browser on :${PORT}`));
