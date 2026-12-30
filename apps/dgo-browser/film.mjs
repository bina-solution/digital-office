// film.mjs — what a page plays, on its way to the viewer's machine as it came: the pieces a player gave the browser
// (`Reel`), and a film with an address of its own, fetched the way the browser would (`fetchFilm`).
import http from "node:http";
import tls from "node:tls";

const text = JSON.stringify;
const WORDS = { url: 1, add: 2, put: 2, cut: 3, stop: 1, type: 2, long: 1, end: 0, file: 1 };
const LARGE = 16e6, STARTS = 4e6, TALK = 8e6, HOLD = 300;
// The start of a film says how the rest is read (mp4: ftyp and moov, webm: what stands before the first cluster). Without
// it no later piece can be played, so it is kept, and it is cut from a piece that has more in it. Its length, or 0.
export function start(b) {
  const most = Math.min(b.length, 3e5);
  if (b.length > 8 && b.readUInt32BE(0) === 0x1a45dfa3) { const c = b.indexOf("1f43b675", 0, "hex"); return c < 0 ? (b.length <= most ? b.length : 0) : c <= most ? c : 0; }
  let i = 0, moov = false;
  while (i + 8 <= most) {
    const n = b.readUInt32BE(i), k = b.toString("latin1", i + 4, i + 8);
    if (n < 8 || !/^(ftyp|moov|free|skip|uuid)$/.test(k)) break;
    if (k === "moov") moov = true;
    i += n;
  }
  return moov && i <= most && i <= b.length ? i : 0;
}
// A film can be read again only from where a part of it begins, which need not be where a piece does: where in this piece
// that is, or -1. Sound with no box around it (mp3, aac) is read again from anywhere.
export function part(b, type = "") {
  if (/^audio\/(mpeg|aac)/i.test(type)) return 0;
  if (b.length > 8 && (/^(styp|moof|sidx|prft|emsg|ftyp|moov)$/.test(b.toString("latin1", 4, 8)) || [0x1f43b675, 0x1a45dfa3].includes(b.readUInt32BE(0)))) return 0;
  const webm = /\/webm/i.test(type), mark = Buffer.from(webm ? "1f43b675" : "6d6f6f66", "hex");      // a cluster, or «moof»
  for (let i = -1, tries = 0; tries++ < 1000 && (i = b.indexOf(mark, i + 1)) >= 0;) {
    if (webm ? b.subarray(i + 4, i + 24).includes(0xe7) : i >= 4 && b.toString("latin1", i + 8, i + 12) === "mfhd") return webm ? i : i - 4;
  }
  return -1;
}

// Everything one player was given, by number. A viewer asks for what comes after the last it has, so one that comes
// late, or lost its line, builds the same film from the start that is still kept.
export class Reel {
  constructor(max = 40e6) { this.max = max; this.said = new Map(); this.next = 0; this.pieces = 0; this.words = 0; this.talk = 0; this.starts = 0; this.types = new Map(); this.url = ""; this.file = null; this.over = false; this.used = Date.now(); this.waiting = new Set(); }

  // `head`: [what, …]. It comes from the page, so it is taken only in a shape that is known.
  add(what, rest, body = null) {
    if (this.over || !Object.hasOwn(WORDS, what) || (body && body.length > LARGE) || (!body && (this.words >= 2e4 || this.talk >= TALK))) return false;
    const head = [what, ...rest.slice(0, WORDS[what])];
    if (text(head).length > 1000) return false;
    this.used = Date.now();
    if (what === "url") this.url = String(rest[0]);
    if (what === "add" || what === "type") { if (this.types.size > 100) return false; this.types.set(rest[0], String(rest[1])); }
    if (what === "file") { if (!body) return false; this.file = { type: /^(audio|video)\/[\w.+-]+$/.test(rest[0]) ? rest[0] : "application/octet-stream", body }; this.#wake(); return true; }
    const n = body ? start(body) : 0;
    if (n && this.starts + n <= STARTS) { this.#keep(head, body.subarray(0, n), true); body = body.subarray(n); if (!body.length) body = null; }
    if (body || !n) this.#keep(head, body, false);
    this.#trim();
    this.#wake();
    return true;
  }
  // a piece costs what it holds and what it takes to hold it, or a million pieces of one letter would cost nothing
  #keep(head, body, first) { const talk = text(head).length + HOLD; this.said.set(this.next++, { head, body, first, talk }); if (!body) { this.words++; this.talk += talk; } else if (first) this.starts += body.length; else this.pieces += body.length + talk; }
  get bytes() { return this.pieces + this.starts + this.talk + (this.file ? this.file.body.length : 0); }
  // The oldest pieces go, each up to where a part begins, and with them what was said about a film that is not here any more.
  #trim() {
    if (this.pieces <= this.max) return;
    const broken = new Set();
    let over = true;
    for (const [n, s] of this.said) {
      if (n === this.next - 1) break;
      if (s.first) continue;
      if (!s.body) { if (over && /^(cut|stop|long)$/.test(s.head[0])) { this.said.delete(n); this.words--; this.talk -= s.talk; } continue; }
      over = this.pieces > this.max;
      if (!over && !broken.size) break;
      const i = s.head[1];
      if (!over) {
        const at = broken.has(i) ? part(s.body, this.types.get(i)) : 0;
        if (at > 0) { this.pieces -= at; s.body = Buffer.from(s.body.subarray(at)); }
        if (at >= 0) { broken.delete(i); continue; }
      }
      broken.add(i); this.pieces -= s.body.length + s.talk; this.said.delete(n);
    }
  }
  close() { this.over = true; this.said.clear(); this.file = null; this.pieces = this.starts = this.words = this.talk = 0; this.#wake(); }
  #wake() { for (const w of this.waiting) w(); this.waiting.clear(); }
  #news(ms) { return new Promise((r) => { const t = setTimeout(() => { this.waiting.delete(w); r(); }, ms), w = () => { clearTimeout(t); r(); }; this.waiting.add(w); }); }

  // What was said from number `n` on, up to about `most` bytes, waiting for the first of it no longer than `ms`.
  // null: the film is over with its page. Each: its number and words' length, its bytes' length, the words, the bytes.
  async since(n, ms, most = 3e6) {
    this.used = Date.now();
    if (!this.over && n >= this.next) await this.#news(ms);
    if (this.over) return null;
    const out = [];
    let size = 0;
    for (const [i, s] of this.said) {
      if (i < n) continue;
      if (size >= most) break;
      const head = Buffer.from(text([i, ...s.head])), len = Buffer.alloc(8);
      len.writeUInt32LE(head.length, 0); len.writeUInt32LE(s.body ? s.body.length : 0, 4);
      out.push(len, head); if (s.body) out.push(s.body);
      size += s.body ? s.body.length : 0;
    }
    return Buffer.concat(out);
  }
  // A film the page holds whole; it may be a moment behind its name.
  async whole(ms) { for (const end = Date.now() + ms; !this.file && !this.over && Date.now() < end;) await this.#news(end - Date.now()); return this.file; }
}

// A cookie goes with a film as the browser would send it: to the site of the page itself, or if it was made for being sent
// from anywhere. Without this a page could make the server ask another site for something in the person's name.
export function goes(cookie, host) {
  if (cookie.sameSite === "None") return true;
  const d = String(cookie.domain || "").replace(/^\./, "").toLowerCase(), h = String(host || "").toLowerCase();
  return Boolean(d) && (h === d || h.endsWith("." + d));
}

// Asked through the browser's own road out (way-out.mjs), so an address that leads inside is refused here too.
const SLOW = 30000;
function ask(port, url, headers) {
  return new Promise((yes, no) => {
    const u = new URL(url), h = { ...headers, host: u.host };
    const late = (q) => { q.setTimeout(SLOW, () => q.destroy(new Error("too slow"))); q.on("error", no); return q; };
    // once it answers it may be as slow as the film is long: a player that is stopped takes nothing
    const go = (o) => { const q = late(http.request({ ...o, headers: h }, (r) => { q.setTimeout(0); yes(r); })); q.end(); };
    if (u.protocol === "http:") return void go({ host: "127.0.0.1", port, path: url });
    const c = late(http.request({ host: "127.0.0.1", port, method: "CONNECT", path: `${u.hostname}:${u.port || 443}` }));
    c.on("connect", (r, sock) => {
      if (r.statusCode !== 200) { sock.destroy(); return no(new Error(`the way out said ${r.statusCode}`)); }
      sock.setTimeout(0);
      const s = late(tls.connect({ socket: sock, servername: u.hostname, ALPNProtocols: ["http/1.1"] }));
      s.once("secureConnect", () => { s.setTimeout(0); go({ createConnection: () => s, path: u.pathname + u.search }); });
    });
    c.end();
  });
}

// `cookies(url)`: what the browser itself would send there. Only a film comes back, never a page.
export async function fetchFilm({ port, url, range, agent, referer, cookies }) {
  for (let hop = 0; hop < 6; hop++) {
    const cookie = await cookies(url);
    const res = await ask(port, url, { "user-agent": agent, accept: "*/*", "accept-encoding": "identity", ...(range ? { range } : {}), ...(referer ? { referer } : {}), ...(cookie ? { cookie } : {}) });
    if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) { res.destroy(); url = new URL(res.headers.location, url).href; if (!/^https?:/.test(url)) return null; continue; }
    const type = String(res.headers["content-type"] || "").split(";")[0].trim().toLowerCase();
    const named = { mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm", mp3: "audio/mpeg", m4a: "audio/mp4", ogg: "audio/ogg", wav: "audio/wav" }[(/\.(\w+)$/.exec(new URL(url).pathname) || [])[1]?.toLowerCase()];
    const kind = /^(video|audio)\/[\w.+-]+$/.test(type) && !/mpegurl/.test(type) ? type : /^(application|binary)\/octet-stream$|^$/.test(type) ? named : null;
    if (!kind || !(res.statusCode === 200 || res.statusCode === 206 || res.statusCode === 416)) { res.destroy(); return null; }
    const headers = { "content-type": kind, "accept-ranges": res.headers["accept-ranges"] || (res.statusCode === 206 ? "bytes" : "none") };
    for (const k of ["content-length", "content-range"]) if (res.headers[k]) headers[k] = res.headers[k];
    return { status: res.statusCode, headers, body: res };
  }
  return null;
}
