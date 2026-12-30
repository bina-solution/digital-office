import assert from "node:assert/strict";
import test from "node:test";
import { address, inside, keyEvents, passive, screen, sniff, throughHere } from "../rules.mjs";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { Browser } from "../browser.mjs";
import { goes, part, Reel, start } from "../film.mjs";
import { Gate, sameOrigin } from "../gate.mjs";
import { wayOut } from "../way-out.mjs";

test("an address is an address, words are a search, and nothing else opens", () => {
  assert.equal(address("example.co.il"), "https://example.co.il/");
  assert.equal(address(" example.co.il/a?b=1 "), "https://example.co.il/a?b=1");
  assert.equal(address("http://example.com"), "http://example.com/");
  assert.equal(address("example.com:8443/x"), "https://example.com:8443/x");
  assert.match(address("מזג אוויר"), /^https:\/\/search\.brave\.com\/search\?q=%D7/);
  assert.equal(address("a b", "https://find.example/?q="), "https://find.example/?q=a%20b");
  assert.match(address("what is 3.14"), /search\?q=/);
  assert.match(address("3.14"), /search\?q=/);
  for (const bad of ["", "   ", "file:///profile/Default/Cookies", "javascript:alert(1)", "chrome://settings", "data:text/html,x", "view-source:https://a.b"]) assert.equal(address(bad), null, bad);
});
test("which addresses are inside", () => {
  for (const h of ["connections", "localhost", "127.0.0.1", "10.0.0.4", "172.18.0.1", "192.168.16.105", "169.254.169.254", "100.64.0.1", "[::1]", "::ffff:10.0.0.1", "fd00::1", "x.internal", "console.localhost"]) assert.ok(inside(h), h);
  for (const h of ["example.com", "8.8.8.8", "93.184.216.7", "93.184.216.8", "2606:2800:220:1::1"]) assert.ok(!inside(h), h);
});
test("what could run is never served from the console's origin", () => {
  for (const t of ["text/html", "text/javascript", "application/javascript", "application/xhtml+xml", "text/plain", "application/pdf", "application/json"]) assert.equal(passive(t, "https://a.b/x.html"), null, t);
  assert.equal(passive("image/webp"), "image/webp");
  assert.equal(passive("application/octet-stream", "https://a.b/f.woff2?v=1"), "font/woff2");
  assert.equal(passive("application/octet-stream", "https://a.b/f.html"), null);
});
test("a stylesheet keeps naming its files through here", () => {
  const w = (u) => `r?u=${encodeURIComponent(u)}`;
  assert.equal(throughHere("a{background:url(../i/p.png)}", "https://a.b/css/s.css", w), `a{background:url("${w("https://a.b/i/p.png")}")}`);
  assert.equal(throughHere("@import 'x.css';", "https://a.b/s.css", w), `@import url("${w("https://a.b/x.css")}");`);
  assert.equal(throughHere('@import url("x.css");', "https://a.b/s.css", w), `@import url("${w("https://a.b/x.css")}");`);
  assert.equal(throughHere("a{background:url(data:image/png;base64,AA)}", "https://a.b/s.css", w), "a{background:url(data:image/png;base64,AA)}");
});
test("keys", () => {
  assert.deepEqual(keyEvents({ key: "Enter" }).map((e) => [e.type, e.text]), [["keyDown", "\r"], ["keyUp", undefined]]);
  assert.equal(keyEvents({ key: "a", mods: 2 })[0].text, undefined);
  assert.equal(keyEvents({ key: "ש" })[0].text, "ש");
  assert.deepEqual(keyEvents({ key: "Nonsense" }), []);
});
test("a screen's size is kept to what a page can be laid out in", () => {
  assert.deepEqual(screen({ w: 390, h: 700, dpr: 3, touch: true }), { width: 390, height: 700, deviceScaleFactor: 3, mobile: true });
  assert.equal(screen({ w: 1e9, h: "x", dpr: 99 }).width, 2560);
  assert.equal(screen({ w: 1200, h: 800, touch: true }).mobile, false);
});
test("the door opens to the edge, the console and the link, by address", async () => {
  let t = 0; const asked = [];
  const g = new Gate(["console", "dgo-net"], { now: () => t, lookup: async (n) => { asked.push(n); if (n === "dgo-net") throw Object.assign(new Error(), { code: "ENOTFOUND" }); return [{ address: "172.18.0.7" }]; } });
  assert.ok(await g.admits("::ffff:172.18.0.7"));
  assert.ok(!(await g.admits("172.18.0.9")));
  const n = asked.length; for (let i = 0; i < 50; i++) await g.admits("172.18.0.9");
  assert.equal(asked.length, n, "a flood of strangers asks nothing");
  t = 3500; await g.admits("172.18.0.9"); assert.ok(asked.length > n, "…and a recreated console is found again");
  assert.ok(!(await g.admits("127.0.0.1")), "the pages run on this container's own loopback");
});
test("another site's page cannot use the person's cookie", () => {
  assert.ok(sameOrigin({ host: "console.x.il", origin: "https://console.x.il" }));
  assert.ok(sameOrigin({ host: "dgo-browser:8790", "x-forwarded-host": "console.x.il", origin: "https://console.x.il" }));
  assert.ok(!sameOrigin({ host: "console.x.il", origin: "https://evil.example" }));
  assert.ok(!sameOrigin({ host: "console.x.il", "sec-fetch-site": "cross-site" }));
});
test("the road out does not lead inside: not by a number, not by a name that resolves there", async () => {
  const site = http.createServer((q, r) => r.end("site")); await new Promise((r) => site.listen(0, "127.0.0.1", r));
  const p = site.address().port;
  const names = { "good.example": "127.0.0.1", "rebind.example": "172.18.0.5", connections: "172.18.0.6" };
  const road = await wayOut({ allow: [`good.example:${p}`], lookup: async (h) => { if (!names[h]) throw new Error("no such name"); return [{ address: names[h] }]; } });
  const ask = (url) => new Promise((yes, no) => http.get({ host: "127.0.0.1", port: road.port, path: url, headers: { host: "x" } }, (r) => { r.resume(); yes(r.statusCode); }).on("error", no));
  const tunnel = (to) => new Promise((yes) => { const s = net.connect(road.port, "127.0.0.1", () => s.write(`CONNECT ${to} HTTP/1.1\r\n\r\n`)); s.once("data", (d) => { yes(+String(d).split(" ")[1]); s.destroy(); }); });
  assert.equal(await ask(`http://good.example:${p}/`), 200);
  assert.equal(await tunnel(`good.example:${p}`), 200);
  for (const bad of [`127.0.0.1:${p}`, "rebind.example:443", "connections:8990", "[::1]:80", "169.254.169.254:80"]) { assert.equal(await ask(`http://${bad}/`), 403, bad); assert.equal(await tunnel(bad), 403, bad); }
  assert.equal(await ask("http://nowhere.example/"), 502);
  road.close(); site.close();
});

test("bytes with no header are named by what they are, and a page is never one of them", () => {
  const b = (h) => Buffer.from(h, "hex");
  assert.equal(sniff(b("89504e470d0a1a0a")), "image/png");
  assert.equal(sniff(b("ffd8ffe000104a46")), "image/jpeg");
  assert.equal(sniff(b("524946460000000057454250")), "image/webp");
  assert.equal(sniff(Buffer.from("\0\0\0\x20ftypavif", "latin1")), "image/avif");
  assert.equal(sniff(Buffer.from('<?xml version="1.0"?>\n<svg xmlns="x">')), "image/svg+xml");
  for (const no of ["<html><svg>", "<!doctype html>", "alert(1)", ""]) assert.equal(sniff(Buffer.from(no)), "", no);
});

test("a picture refused just as the page arrives is asked for again", async () => {
  const engine = Object.assign(new EventEmitter(), { awake: false, profile: os.tmpdir(), start: async () => { engine.awake = true; }, stop: async () => {} });
  let asked = 0;
  engine.send = async (m, p) => {
    if (m === "Browser.getVersion") return { userAgent: "HeadlessChrome/150", product: "HeadlessChrome/150.0.1.2" };
    if (m === "Target.createTarget") { setImmediate(() => engine.emit("event", "Target.attachedToTarget", { sessionId: "s", targetInfo: { targetId: "t", type: "page", url: p.url }, waitingForDebugger: true })); return { targetId: "t" }; }
    if (m === "Page.startScreencast" && ++asked < 3) throw new Error("Page.startScreencast: Not attached to an active page");
    return {};
  };
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "dgor-"));
  const browser = new Browser({ engine, recorder: "", agent: "", data, files: data, log() {} });
  const viewer = { pixels: true, can: "", own: new Set(), under: new Set(), screen: screen({ w: 390, h: 800 }), send() {}, waiting: () => 0 };
  try { await browser.look(viewer, browser.open().id); assert.equal(asked, 3); }
  finally { clearInterval(browser.clock); await new Promise((r) => setTimeout(r, 50)); fs.rmSync(data, { recursive: true, force: true }); }
});

test("a film is kept by its pieces: the start stays, the oldest go, and only known words are taken", async () => {
  const read = (b) => { const out = []; for (let i = 0; i < b.length;) { const h = b.readUInt32LE(i), n = b.readUInt32LE(i + 4); out.push([...JSON.parse(b.toString("utf8", i + 8, i + 8 + h)), n]); i += 8 + h + n; } return out; };
  const r = new Reel(2200);
  const box = (k, n, x = 0) => { const b = Buffer.alloc(n, x); b.writeUInt32BE(n, 0); b.write(k, 4, "latin1"); return b; }, head = Buffer.concat([box("ftyp", 24), box("moov", 76)]);
  assert.equal(r.add("eval", ["x"]), false);
  assert.equal(r.add("add", [0, "x".repeat(2000)]), false);
  r.add("url", ["blob:x"]); r.add("add", [0, "video/mp4"]); r.add("put", [0, [0, 0, null, "segments"]], Buffer.concat([head, box("moof", 300)]));
  for (let i = 1; i < 5; i++) r.add("put", [0, [0, 0, null, "segments"]], box("moof", 300, i));
  assert.equal(r.url, "blob:x");
  assert.deepEqual(read(await r.since(0, 10)).map((x) => [x[0], x[1], x.at(-1)]), [[0, "url", 0], [1, "add", 0], [2, "put", 100], [5, "put", 300], [6, "put", 300], [7, "put", 300]]);
  assert.deepEqual(read(await r.since(7, 10)).map((x) => x[0]), [7]);
  assert.equal((await r.since(8, 20)).length, 0);
  const next = r.since(8, 5000); r.add("end", []); assert.equal(read(await next)[0][1], "end");
  const gone = r.since(9, 5000); r.close(); assert.equal(await gone, null);
  // from the middle of a part nothing can be read: when its first piece goes, the rest of it goes too
  const p = new Reel(1200); p.add("url", ["blob:y"]);
  for (const b of [box("moof", 400), Buffer.alloc(400, 1), Buffer.alloc(100, 1), box("moof", 300), Buffer.alloc(100, 1)]) p.add("put", [0, []], b);
  assert.deepEqual(read(await p.since(0, 10)).filter((x) => x[1] === "put").map((x) => [x[0], x.at(-1)]), [[4, 300], [5, 100]]);
  assert.equal(p.add("put", [0, []], Buffer.alloc(17e6)), false);
  const many = Buffer.concat([box("ftyp", 24), box("moov", 2e5)]);
  for (let i = 0; i < 5000; i++) p.add("put", [0, []], many);
  assert.ok(p.bytes < 5e6, `${p.bytes} bytes are kept of starts alone`);
  for (let i = 0; i < 1e5; i++) p.add(i % 2 ? "type" : "cut", [0, 1, 2]);
  assert.ok(p.said.size < 3e4, p.said.size);
  assert.equal(start(Buffer.concat([Buffer.from("1a45dfa3", "hex"), Buffer.alloc(60), Buffer.from("1f43b675", "hex"), Buffer.alloc(500)])), 64);
});

test("what is let go of a film leaves the rest of it readable, whatever it is made of", async () => {
  const cluster = Buffer.concat([Buffer.from("1f43b67501ffffffffffffffe78100", "hex"), Buffer.alloc(50, 1)]), moof = Buffer.from("000000646d6f6f66000000106d666864", "hex");
  assert.equal(part(cluster, "video/webm"), 0);
  assert.equal(part(Buffer.concat([Buffer.alloc(30, 1), cluster]), 'video/webm; codecs="vp9"'), 30);
  assert.equal(part(Buffer.concat([Buffer.alloc(77, 1), moof]), "video/mp4"), 77);
  assert.equal(part(Buffer.alloc(300, 1), "video/mp4"), -1);
  assert.equal(part(Buffer.alloc(300, 1), "audio/mpeg"), 0);
  const slow = Buffer.from("xx" + "moof".repeat(4e6)), took = [1, 2, 3].map(() => { const t0 = Date.now(); assert.equal(part(slow, "video/mp4"), -1); return Date.now() - t0; });
  assert.ok(Math.min(...took) < 200, `${took} ms`);      // the best of three: the machine may be busy
  // sound with no box round it: only as much goes as must
  const r = new Reel(4000); r.add("url", ["blob:z"]); r.add("add", [0, "audio/mpeg"]);
  for (let i = 0; i < 20; i++) r.add("put", [0, []], Buffer.alloc(700, 1));
  assert.equal([...r.said.values()].filter((s) => s.body).length, 3);
  // pieces cut anywhere: what is left begins where a cluster does
  const w = new Reel(4000); w.add("url", ["blob:w"]); w.add("add", [0, "video/webm"]);
  for (let i = 0; i < 20; i++) w.add("put", [0, []], Buffer.concat([Buffer.alloc(300, 1), cluster, Buffer.alloc(300, 1)]));
  const left = [...w.said.values()].filter((s) => s.body); assert.ok(left.length >= 3); assert.equal(left[0].body.readUInt32BE(0), 0x1f43b675);
  assert.equal(w.pieces, left.reduce((n, s) => n + s.body.length + s.talk, 0));
  // words alone have an end too, and are counted
  const m = new Reel(); m.add("url", ["blob:m"]); for (let i = 0; i < 3e4; i++) m.add("type", [i % 50, "x".repeat(900)]);
  assert.ok(m.bytes > 7e6 && m.bytes < 9e6, m.bytes);
});

test("a film is asked for with the page's own cookies, and with another site's only if they may be sent from anywhere", () => {
  assert.equal(goes({ domain: ".example.co.il", sameSite: "Lax" }, "www.example.co.il"), true);
  assert.equal(goes({ domain: "www.example.co.il" }, "www.example.co.il"), true);
  assert.equal(goes({ domain: "bank.co.il", sameSite: "Strict" }, "evil.co.il"), false);
  assert.equal(goes({ domain: "bank.co.il" }, "evil.co.il"), false);
  assert.equal(goes({ domain: "ample.co.il" }, "example.co.il"), false);
  assert.equal(goes({ domain: "cdn.example", sameSite: "None" }, "evil.co.il"), true);
  assert.equal(goes({ domain: "" }, ""), false);
  // a frame of another site names nobody's site: only what may be sent from anywhere goes with its film
  assert.equal(goes({ domain: "bank.co.il", sameSite: "Lax" }, ""), false);
});
