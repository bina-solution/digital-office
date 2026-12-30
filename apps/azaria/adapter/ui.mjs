// ui.mjs — the screen of עזריה (EXU-64): ONE list of every conversation, Azaria's and Claude's, one
// conversation view, one composer — the simulation the owner approved («Awesome go. Complete everything»),
// made real. The owner, 2026-11-14 00:49: «זה חייב להיות אחיד מקום אחד כמו הסימולציה שעשית לא עיצובים
// שונים לספקים שונים».
//
// Served by this adapter, on its own port (3081), behind the office's sign-in: `azaria.<domain>` and the
// console tile route here. The page is ../web/ (static); its data is the `/ui/…` door below, which speaks
// to the two engines through the ONE contract both already serve — agent.v1:
//   · Azaria — this adapter's own functions (the harness, DeepSeek or a local model);
//   · Claude — the office's OFFICIAL Claude app (apps/bina-claude, `http://bina-claude:3091`), signed in
//     once. Its messages run in that app, on that sign-in; this door holds bina-claude's action token
//     (taken from its container, as `dgo agent --app bina-claude` does) and never hands it to a browser.
//     Anthropic's terms keep a claude.ai sign-in in Anthropic's own flow
//     (code.claude.com/docs/en/legal-and-compliance), so no Claude sign-in is offered here.
//
// Who may call: a request that carries the identity header the office's edge adds after sign-in
// (DSH_TRUST_PROXY_AUTH_HEADER — the trust the harness itself places in it), from this page itself
// (Sec-Fetch-Site), and every write as JSON.
import { execFile } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { createReadStream, readFileSync, existsSync, readdirSync, realpathSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { mkdir, open, readdir, readFile, writeFile } from "node:fs/promises";
import { lookup } from "node:dns/promises";
import path from "node:path";
import { promisify } from "node:util";
import { gzip } from "node:zlib";
import { flagship } from "./model-pick.mjs";
import { hebrewModel, withFacts } from "./model-facts.mjs";
import { SMALL } from "./opening.mjs";
import { createTitles } from "./titles.mjs";
import { createKept } from "./kept.mjs";
import { createHear } from "./hear.mjs";
import { createBody } from "./body.mjs";
import { createSpeak, voiceUrl } from "./speak.mjs";

const WEB = process.env.BINA_DS_WEB_DIR || new URL("../web/", import.meta.url).pathname;
const EDGE = (process.env.DSH_TRUST_PROXY_AUTH_HEADER || "").toLowerCase();
const CLAUDE_API = (process.env.BINA_CLAUDE_API || "http://bina-claude:3091").replace(/\/+$/, "");
const CLAUDE_CONTAINER = process.env.BINA_CLAUDE_CONTAINER || `bina-claude-${process.env.DEPLOYMENT_NAME || "bina-deployment"}`;
const FILES = { "index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8", "app.css": "text/css; charset=utf-8",
                "lineman.js": "text/javascript; charset=utf-8",   // Azaria's line man, the figure of a working row (DGO-4096)
                "speaker.js": "text/javascript; charset=utf-8",   // what was asked aloud at a press is answered aloud (DGO-4822)
                // «עזריה בגוף» (DGO-4562): the movements, the reader, its weights, and its place in the settings
                "body-moves.js": "text/javascript; charset=utf-8", "body.js": "text/javascript; charset=utf-8", "body-model.js": "text/javascript; charset=utf-8",
                "body-ui.js": "text/javascript; charset=utf-8", "body.css": "text/css; charset=utf-8",
                // his studio (msg 9386): asked for only when somebody opens it. three.js and the cloth's engine are one file, its weights two
                ...Object.fromEntries(["studio", "cut", "hands", "pose", "cloth", "fabric", "tailor"].map((f) => [`studio/${f}.js`, "text/javascript; charset=utf-8"])), "studio/studio.css": "text/css; charset=utf-8", "studio/wardrobe.json": "application/json; charset=utf-8",
                "vendor/cloth.min.js": "text/javascript; charset=utf-8", "vendor/nedo.fp16.nedw": "application/octet-stream", "vendor/nedo.fp32.nedw": "application/octet-stream",
                "vendor/markdown-it.min.js": "text/javascript; charset=utf-8" };
const bodyKept = createBody();
const ID = /^[A-Za-z0-9_.-]{1,96}$/;
const headerOf = (req, name) => String(req.headers[name] || "");

// ── the office's language (context/dgo/platform-language.md, DGO-3321) ──────────────────────────
// ONE fact for the whole office, compiled into .generated/registry/locale.json. The console writes it into every page it
// frames through its proxy — but this screen is a console PASSTHROUGH (app.json: the edge sends /a/bina/* straight here)
// and azaria.<domain> is served here too, so the page never heard it, and an English office (EXW, msg 4675) got Hebrew.
// So this door does what the console's proxy does for the pages it frames: `<html lang dir>` and `<meta name="bina-lang">`
// on the page (pageHTML), and its own sentences in the same language (L). Re-read when the file changes (looked at at most
// every 2 s), so a switch needs no restart; the last good document while it is half-written; Hebrew while there is none.
let officeDir = process.env.DSH_OFFICE_ROOT || "/workspace/office";  // createUi's `office`
const LANG_FALLBACK = { active: "he", dir: "rtl" };
const langSeen = { at: 0, mtime: null, doc: LANG_FALLBACK };
function officeLanguage() {
  if (Date.now() - langSeen.at < 2000) return langSeen.doc;
  langSeen.at = Date.now();
  const file = path.join(officeDir, ".generated", "registry", "locale.json");
  try {
    const mtime = statSync(file).mtimeMs;
    if (mtime !== langSeen.mtime) {
      const d = JSON.parse(readFileSync(file, "utf8"));
      if (d && /^[a-z]{2,3}(-[a-z0-9]{2,8})?$/.test(String(d.active || "")) && (d.dir === "rtl" || d.dir === "ltr")) {
        Object.assign(langSeen, { mtime, doc: { active: d.active, dir: d.dir } });
      }
    }
  } catch { /* no file (never compiled): Hebrew; half-written: the last good one */ }
  return langSeen.doc;
}
// a sentence of this door in the office's language: the Hebrew is the source, the English rides beside it
const L = (he, en) => (officeLanguage().active === "en" ? en : he);
// an office's {he, en} label in that language, the other one when that one is missing
const labelIn = (l) => (l ? String(L(l.he || l.en || "", l.en || l.he || "")) : "");
// The page, with the office's language on it before its first frame (the console's _apply_html_lang + _inject_lang):
// the direction IS the layout, so it is written into the document, not flipped by a script after it painted.
const HTML_OPEN = /<html\b[^>]*>/i, HEAD_OPEN = /<head\b[^>]*>/i;
// AZARIA'S OPENING WORDS (DGO-4266, the owner, msg 8216: «אני עדיין לא רואה את המשפטים האלה»). The old screen drew its
// blank conversation's title from a pool («הנני מוכן ומזומן», «כל מה שתבקש», …): plugins/locale-he/phrases.json, the
// key "conversation/hero.headline", which its build baked into the old client alone. The pool stays in that one file;
// this page gets it, in Hebrew, as data in its head (#bina-hello), and app.js picks one per new conversation. Read once:
// it changes only with the image. No pool (the file missing or broken): nothing, and the screen keeps its fixed words.
const HELLO_FILE = new URL("../plugins/locale-he/phrases.json", import.meta.url).pathname;
let helloPool = null;
function hello() {
  if (helloPool === null) {
    try {
      const v = JSON.parse(readFileSync(HELLO_FILE, "utf8"))["conversation/hero.headline"];
      helloPool = Array.isArray(v) ? v.filter((s) => typeof s === "string" && s.trim()).map((s) => s.trim()) : [];
    } catch { helloPool = []; }
  }
  return helloPool;
}
// `who`: a mark of the person signed in, never the name. The screen keeps on the device what it showed last (app.js
// `onDevice`, DGO-4534), and another person signing in there finds none of it.
function pageHTML(html, who = "") {
  const { active, dir } = officeLanguage();
  const m = HTML_OPEN.exec(html);
  if (m) {
    let tag = m[0];
    for (const [name, value] of [["lang", active], ["dir", dir]]) {
      const attr = new RegExp(`(\\s${name}\\s*=\\s*)("[^"]*"|'[^']*'|[^\\s>]+)`, "i");
      tag = attr.test(tag) ? tag.replace(attr, `$1"${value}"`) : `${tag.slice(0, -1)} ${name}="${value}">`;
    }
    html = html.slice(0, m.index) + tag + html.slice(m.index + m[0].length);
  }
  // the pool at the head's end, so it never pushes <meta charset> out of the first 1024 bytes
  const pool = active === "he" ? hello() : [];
  const close = pool.length ? html.search(/<\/head\s*>/i) : -1;
  if (close >= 0) html = `${html.slice(0, close)}<script type="application/json" id="bina-hello">${JSON.stringify(pool).replace(/</g, "\\u003c")}</script>${html.slice(close)}`;
  const mark = who ? createHash("sha256").update(`azaria-screen:${who}`).digest("hex").slice(0, 16) : "";
  const meta = `<meta name="bina-lang" content="${active}" data-dir="${dir}">${mark ? `<meta name="azaria-who" content="${mark}">` : ""}`;
  const h = HEAD_OPEN.exec(html);
  return h ? html.slice(0, h.index + h[0].length) + meta + html.slice(h.index + h[0].length) : html;
}

// THE PICTURES OF A CONVERSATION (DGO-3651, msg 5797 «הוא לא מציג לי בכלל תמונות»). The harness keeps every picture a
// message or a tool result carried once, normalized, by the sha256 of its bytes: `$DSH_HOME/attachments/v1/objects/<2>/<64>`
// (dsh-attachment-local `normalizedImagePath`; the session log names it `sha256:<hex>`). The screen asks /ui/files/<hex>
// for one: behind screenGuard like all of /ui (the office's edge, its sign-in, a page of this origin) — the person it
// admits already reads every conversation, and a content address of 256 bits is named nowhere but in those logs, so a
// picture is not scoped to its session (that would cost the harness's most expensive read for every thumbnail).
// Only a picture: the stored bytes must open as PNG, JPEG, WebP or GIF, or the answer is 404.
const ATTACHMENTS = process.env.BINA_DS_ATTACHMENTS_DIR || path.join(process.env.DSH_HOME || "/data/dsh", "attachments", "v1");
const PICTURE_ID = /^\/ui\/files\/([a-f0-9]{64})$/;
export function pictureType(b) {
  if (b.length >= 8 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47) return "image/png";
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "image/jpeg";
  if (b.length >= 12 && b.toString("latin1", 0, 4) === "RIFF" && b.toString("latin1", 8, 12) === "WEBP") return "image/webp";
  if (b.length >= 6 && /^GIF8[79]a$/.test(b.toString("latin1", 0, 6))) return "image/gif";
  return null;
}
// A picture for a conversation Claude answers goes to the Claude app's own computer, which this screen does not read: one
// copy stays here as it passes, under the sha256 of its receipt (a receipt names one file, once).
const CLAUDE_PICTURES = path.join(path.dirname(ATTACHMENTS), "claude-pictures");
const claudePictureId = (receipt) => createHash("sha256").update(receipt).digest("hex");
async function keepClaudePicture(receipt, bytes) {
  if (!pictureType(bytes)) return;
  try { await mkdir(CLAUDE_PICTURES, { recursive: true, mode: 0o700 }); await writeFile(path.join(CLAUDE_PICTURES, claudePictureId(receipt)), bytes, { mode: 0o400 }); }
  catch (e) { console.error(`[azaria] ui: a picture for Claude was sent, and is not kept for the screen: ${e && e.message}`); }
}
async function storedBytes(sha) {
  for (const file of [path.join(ATTACHMENTS, "objects", sha.slice(0, 2), sha), path.join(CLAUDE_PICTURES, sha)]) {
    try { return await readFile(file); } catch { /* not stored here */ }
  }
  return null;
}
// …and a file that is no picture, which the harness keeps under its own name: files/<xx>/<sha>/<name>
async function storedFile(sha) {
  const dir = path.join(ATTACHMENTS, "files", sha.slice(0, 2), sha);
  try { const [name] = await readdir(dir); return name ? await readFile(path.join(dir, name)) : null; } catch { return null; }
}
// The conversation draws a picture small (DGO-3651): a phone's 1.1 MB photograph came down whole over the link for a
// 240px box and stood half empty for seconds; at most 960×1280 it is some 90 KB. A tap still opens the picture itself.
// Made once, by the harness's own sharp, and kept beside the store; without sharp, or for an animation, the picture as it is.
const SMALL_DIR = path.join(path.dirname(ATTACHMENTS), "small-pictures"), SMALL_FROM = 150 * 1024;
let resize;
function sharpOf() {
  if (resize === undefined) {
    try { resize = createRequire(import.meta.url)(process.env.BINA_DS_SHARP || "/opt/bina/harness/profile/node_modules/.pnpm/node_modules/sharp"); }
    catch (e) { resize = null; console.error(`[azaria] ui: pictures are drawn in full size, sharp did not load: ${e && e.message}`); }
  }
  return resize;
}
const making = new Map();                                         // one picture is made once, however many screens ask
async function smallOf(bytes, key) {
  if (bytes.length < SMALL_FROM || pictureType(bytes) === "image/gif" || !sharpOf()) return bytes;
  const file = path.join(SMALL_DIR, `${key}.webp`);
  try { return await readFile(file); } catch { /* not made yet */ }
  if (!making.has(key)) making.set(key, (async () => {
    try {
      const small = await sharpOf()(bytes).rotate().resize({ width: 960, height: 1280, fit: "inside", withoutEnlargement: true }).webp({ quality: 80 }).toBuffer();
      if (small.length >= bytes.length) return bytes;
      await mkdir(SMALL_DIR, { recursive: true, mode: 0o700 }).then(() => writeFile(file, small, { mode: 0o600 })).catch(() => { /* a full disk: it is made again next time */ });
      return small;
    } catch { return bytes; }
  })().finally(() => making.delete(key)));
  return making.get(key);
}
async function servePicture(res, sha, small = false) {
  let bytes = await storedBytes(sha);
  if (small && bytes && pictureType(bytes)) bytes = await smallOf(bytes, sha);
  const type = bytes && pictureType(bytes);
  if (!type) { res.writeHead(404, { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" }); res.end("no such picture"); return; }
  // the address is the content: the same id is always the same bytes, so the browser keeps it
  res.writeHead(200, { "content-type": type, "content-length": bytes.length, "cache-control": "private, max-age=31536000, immutable",
                       "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'; sandbox" });
  res.end(bytes);
}

// A FILE AZARIA HANDED OVER (`present`, DGO-3651): /ui/sessions/<id>/given/<seq>/<n>. The path is never the browser's: it
// is read from the conversation's own event, so only a file he presented there is served. A picture, a sound and a video
// play in place (by Range, as a phone's player asks); anything else is a download.
const GIVEN = /^\/ui\/sessions\/([^/]+)\/given\/(\d{1,9})\/(\d{1,2})$/;
const PLAYS = { mp4: "video/mp4", m4v: "video/mp4", mov: "video/mp4", webm: "video/webm", mp3: "audio/mpeg", m4a: "audio/mp4", ogg: "audio/ogg", oga: "audio/ogg", opus: "audio/ogg", wav: "audio/wav", pdf: "application/pdf" };
// `media`: another app asks for what a step opened (mediaOf, below) — a picture, a sound or a video, and nothing else.
export async function serveGiven(req, res, file, small = false, media = false) {
  let fh = null, info = null;
  const no = () => { res.writeHead(404, { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" }); res.end("no such file"); };
  try { fh = file ? await open(file, "r") : null; info = fh && await fh.stat(); } catch { /* moved or deleted since */ }
  if (!info || !info.isFile()) { await fh?.close(); return no(); }
  const first = Buffer.alloc(16);
  await fh.read(first, 0, 16, 0);
  const name = path.basename(file), type = pictureType(first) || PLAYS[path.extname(name).slice(1).toLowerCase()] || null;
  if (media && !/^(image|audio|video)\//.test(type || "")) { await fh.close(); return no(); }
  if (small && /^image\//.test(type || "") && info.size < 50 * 1024 * 1024) {
    const bytes = await fh.readFile({ position: 0 }).catch(() => null);
    const out = bytes && await smallOf(bytes, createHash("sha256").update(bytes).digest("hex"));
    if (out) {
      await fh.close();
      res.writeHead(200, { "content-type": pictureType(out) || type, "content-length": out.length, "cache-control": "private, max-age=60", "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'; sandbox" });
      res.end(out);
      return;
    }
  }
  const head = { "content-type": type || "application/octet-stream", "accept-ranges": "bytes", "cache-control": "private, max-age=60", "x-content-type-options": "nosniff",
                 // (Chrome's own PDF page does not open under `sandbox`)
                 "content-security-policy": type === "application/pdf" ? "default-src 'none'; object-src 'self'; style-src 'unsafe-inline'" : "default-src 'none'; sandbox",
                 "content-disposition": `${type ? "inline" : "attachment"}; filename*=UTF-8''${encodeURIComponent(name).replace(/['()*]/g, (c) => `%${c.charCodeAt(0).toString(16)}`)}` };
  const m = /^bytes=(\d*)-(\d*)$/.exec(String(req.headers.range || "")), last = info.size - 1;
  let from = 0, to = last, status = 200;
  if (m && (m[1] || m[2]) && info.size) {
    from = m[1] ? Number(m[1]) : Math.max(0, info.size - Number(m[2]));
    to = m[1] && m[2] ? Math.min(last, Number(m[2])) : last;
    if (from > to) { await fh.close(); res.writeHead(416, { "content-range": `bytes */${info.size}` }); res.end(); return; }
    status = 206; head["content-range"] = `bytes ${from}-${to}/${info.size}`;
  }
  res.writeHead(status, { ...head, "content-length": info.size ? to - from + 1 : 0 });
  await fh.close();
  if (!info.size || req.method === "HEAD") { res.end(); return; }
  const src = createReadStream(file, { start: from, end: to });
  src.on("error", () => res.destroy());
  res.on("close", () => src.destroy());                         // a player that seeks drops the read it had
  src.pipe(res);
}

// the same, of what a Claude app handed over from its own container ({ type, bytes }): whole, by the part a player asks for, or small
export async function serveBytes(req, res, { type, bytes }, small = false) {
  if (small && pictureType(bytes)) bytes = await smallOf(bytes, createHash("sha256").update(bytes).digest("hex"));
  const head = { "content-type": pictureType(bytes) || type, "accept-ranges": "bytes", "cache-control": "private, max-age=60", "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'; sandbox" };
  const m = !small && /^bytes=(\d*)-(\d*)$/.exec(String(req.headers.range || "")), last = bytes.length - 1;
  if (!m || !(m[1] || m[2])) { res.writeHead(200, { ...head, "content-length": bytes.length }); res.end(bytes); return; }
  const from = m[1] ? Number(m[1]) : Math.max(0, bytes.length - Number(m[2])), to = m[1] && m[2] ? Math.min(last, Number(m[2])) : last;
  if (from > to) { res.writeHead(416, { "content-range": `bytes */${bytes.length}` }); res.end(); return; }
  res.writeHead(206, { ...head, "content-length": to - from + 1, "content-range": `bytes ${from}-${to}/${bytes.length}` });
  res.end(bytes.subarray(from, to + 1));
}

// THE PICTURE, SOUND OR VIDEO A STEP OF A CONVERSATION OPENED OR HANDED OVER (DGO-4639): Sky City shows it over his head
// where it wrote the file's name. `key` is the step's own (a tool call's id, or the seq of what was handed over), so the
// path is the event's and never the caller's. `within`: the one directory a path may be in — a conversation of a Claude app
// names files of ITS container, and only the office's checkout is the same place in both.
const MEDIA = /\.(png|jpe?g|webp|gif|mp4|m4v|mov|webm|mp3|m4a|og[ga]|opus|wav)$/i;
export function mediaOf(events, key, within = "") {
  for (const e of [...(events || [])].reverse()) {
    const paths = e.type === "tool.call" && String(e.id) === key ? [e.args?.file_path || e.args?.path]
      : e.type === "given" && String(e.seq) === key ? (e.files || []).map((f) => f.path) : [];
    for (const p of paths) {
      if (typeof p !== "string" || !path.isAbsolute(p) || !MEDIA.test(p)) continue;
      try { const real = realpathSync(p); if (!within || real.startsWith(realpathSync(within) + path.sep)) return real; } catch { /* moved or deleted since */ }
    }
  }
  return null;
}

class UiError extends Error { constructor(status, message, code = null) { super(message); this.status = status; this.code = code; } }

// ── who may reach the screen: the office's edge and its console, by address ────────────────────
// The identity header is added by the edge after the office's sign-in; on the office network any
// container could ALSO send it, so the screen answers only connections from the edge (traefik: the
// standalone host and the console's passthrough) and from the console (its /a/<alias>/ proxy), the
// same rule bina-claude's front door keeps (apps/bina-claude/adapter/gate.mjs). …and the link proxy
// (`dgo-net`, whose namespace dgo-link runs in): a LINKED office's console frames this screen through it,
// after that office's own edge signed the person in — the owner opening the HP's Azaria from vps1's public
// console, refused here with this very message since 11-19 (msg 2104, the gate's own answer f20a9b278). The
// names resolve at run time (below); BINA_DS_UI_PEERS overrides them.
const PEERS = (process.env.BINA_DS_UI_PEERS || `traefik-${process.env.DEPLOYMENT_NAME || "bina-deployment"},console-${process.env.DEPLOYMENT_NAME || "bina-deployment"},dgo-net`)
  .split(",").map((s) => s.trim()).filter(Boolean);
// Re-asked every 10 s (a recreated edge's old address is admitted at most that long). ONE lookup at a
// time, shared by every request waiting on it, and a stranger can force a fresh one at most every 3 s —
// a flood from the network must not queue the real edge behind thousands of DNS questions (the same
// rule as bina-claude's gate, DGO-1074; second reader, EXU-64). A name whose lookup fails for a moment
// keeps its last good answer unless DNS says it no longer exists.
const PEER_TTL = 10000, PEER_MISS = 3000;
const peerKnown = new Map();                                                // name → [addresses]
let peerSet = new Set(["127.0.0.1", "::1"]), peerAt = 0, peerPending = null;
function peerRefresh() {
  if (!peerPending) {
    peerPending = (async () => {
      for (const name of PEERS) {
        try { peerKnown.set(name, (await lookup(name, { all: true })).map((a) => a.address)); }
        catch (e) { if (e && e.code === "ENOTFOUND") peerKnown.delete(name); }
      }
      peerSet = new Set(["127.0.0.1", "::1", ...[...peerKnown.values()].flat()]);
      peerAt = Date.now();
    })().finally(() => { peerPending = null; });
  }
  return peerPending;
}
async function peerAllowed(req) {
  const ip = String(req.socket.remoteAddress || "").replace(/^::ffff:/, "");
  if (Date.now() - peerAt > PEER_TTL) await peerRefresh();
  if (peerSet.has(ip)) return true;
  if (Date.now() - peerAt > PEER_MISS) await peerRefresh();                 // a recreated edge: ask once more
  return peerSet.has(ip);
}

// ── Claude: the official app's agent.v1, with its token — every Claude app of the office ──────────
// One office may run several Claude Desktops, each on its own account (DGO-1920 instances; the owner, 2026-11-17:
// «2-3 claude desktops on hp every one with diffrent account»). The first keeps the template's id, `bina-claude`;
// each further one is an instance the compiler writes as instances/<id>/app.json with `instance_of: bina-claude`,
// its names the template's with the prefix replaced (platform/manager/instances.py derive_name): its service
// `<id>` on 3091, its container `<id>-<office>`. Found from that declaration, never from a list kept here.
const CLAUDE_OF = "bina-claude";
// …and «קלוד קוד» (DGO-4336), Claude Code headless on its own sign-in, the same agent.v1 on its service's 3091: a provider
// beside the desktop, never instead of it. Each family is found the same way — its template's id, its instances
// (`instance_of`) — and each row says which it is (`kind`), so the screen names it and never takes one for the other.
const CLAUDE_FAMILIES = [
  { of: CLAUDE_OF, kind: "desktop", title: null },
  { of: "claude-code", kind: "code", title: { he: "קלוד קוד", en: "Claude Code" } },
];
// Read at most every 30 s, and a read that fails (a slow or EIO checkout: /mnt/c on the HP) keeps the last good
// list — an app must not vanish for one request and its conversations go to another (second reader). An instance
// that is turned off keeps its folder, so only the ones the compiler RESOLVED (its start order) are apps here.
const appsCache = new Map();                                         // office → { at, apps }
function claudeAppsIn(office) {
  const hit = appsCache.get(office);
  if (hit && Date.now() - hit.at < 30000) return hit.apps;
  let on = null;
  try { const r = JSON.parse(readFileSync(path.join(office, ".generated", "resolved.json"), "utf8")); if (Array.isArray(r.order)) on = new Set(r.order); }
  catch { /* not compiled here: every declared one */ }
  // `declared`: whether the office runs this app at all (the compiler's resolved order), apart from whether it
  // ANSWERS — an app that is down, restarting or slow is not «not installed», and is never offered an install
  // (second reader, DGO-2126). null: this office's order could not be read, so it is not known.
  const dn = process.env.DEPLOYMENT_NAME || "bina-deployment";
  // the desktop is always a row (an office without it is offered its install); «קלוד קוד» only where the office runs it,
  // or where the order cannot be read (then it is not known, as for the desktop)
  const apps = [{ id: CLAUDE_OF, key: "", title: null, kind: "desktop", api: CLAUDE_API, container: CLAUDE_CONTAINER, declared: on ? on.has(CLAUDE_OF) : null }];
  for (const f of CLAUDE_FAMILIES.slice(1)) {
    if (!on || on.has(f.of)) apps.push({ id: f.of, key: "", title: f.title, kind: f.kind, api: `http://${f.of}:3091`, container: `${f.of}-${dn}`, declared: on ? true : null });
  }
  let names = [];
  try { names = readdirSync(path.join(office, "instances")); }
  catch (e) { if (!(e && e.code === "ENOENT")) return hit ? hit.apps : apps; }
  let failed = false;
  for (const name of names.sort()) {
    const f = CLAUDE_FAMILIES.find((x) => name.startsWith(`${x.of}-`));
    if (!f || !ID.test(name) || (on && !on.has(name))) continue;
    let m = null;
    try { m = JSON.parse(readFileSync(path.join(office, "instances", name, "app.json"), "utf8")); }
    catch (e) { if (!(e && e.code === "ENOENT")) failed = true; continue; }
    if (!m || m.instance_of !== f.of || m.id !== name) continue;
    apps.push({ id: name, key: String(m.instance_key || ""), title: m.title && typeof m.title === "object" ? m.title : f.title, kind: f.kind,
                api: `http://${name}:3091`, container: `${name}-${dn}`, declared: on ? true : null });
  }
  if (failed && hit) return hit.apps;
  appsCache.set(office, { at: Date.now(), apps });
  return apps;
}
// ── every Claude Desktop this office can REACH: its own, and each linked office's ────────────────
// The owner (msg 3367): «לא מראה לי את כל הקלוד דסקטופ שיש לנו גישה אליהם … שאוכל גם לראות ולהשתמש בקלוד שרץ
// בדל». A linked office publishes its apps as `remote:` entries, and layer 0 renders one record per app
// (`.generated/registry/remote.<office>.<alias>.json`) carrying the name the far office gives it, its office's own
// label and the agent API's port on the link. The list is read from those records — the compiler's, never a list
// kept here — so an office that is linked or unlinked is offered or dropped by its own declaration.
// These are NOT the office's own apps: a conversation is not opened in them from this door (its sign-in and its
// token are the far office's), so the screen offers what it can honestly offer — to see that it answers and to open
// its own screen. Health is asked without a token on purpose: an agent.v1 door answers its health before its gate.
const remoteCache = new Map();                                      // office → { at, apps }
function remoteClaudeApps(office) {
  const hit = remoteCache.get(office);
  if (hit && Date.now() - hit.at < 30000) return hit.apps;
  const reg = path.join(office, ".generated", "registry");
  const apps = [];
  try {
    for (const f of readdirSync(reg).filter((n) => n.startsWith("remote.") && n.endsWith(".json")).sort()) {
      let r = null;
      try { r = JSON.parse(readFileSync(path.join(reg, f), "utf8")); } catch { continue; }
      const app = String((r && r.app) || ""), rem = (r && r.remote) || {};
      if (app !== CLAUDE_OF && !app.startsWith(`${CLAUDE_OF}-`)) continue;
      // no agent API published, or no office to name: it cannot be asked anything from here, so it is not offered
      const port = Number(r && r.agent_api_port) || 0;
      if (!port || !rem.office) continue;
      const id = String((r && r.id) || `${app}.${rem.office}`);
      const l = rem.label && typeof rem.label === "object" ? rem.label : null;
      apps.push({ id, key: app.slice(CLAUDE_OF.length + 1) || "", title: r.title && typeof r.title === "object" ? r.title : null,
                  api: `http://${id}:${port}`, container: null, declared: true, remote: true,
                  office: String(rem.office), office_name: labelIn(l) || String(rem.office) });
    }
  } catch { /* no registry here: this office sees only its own */ }
  remoteCache.set(office, { at: Date.now(), apps });
  return apps;
}
// Each app's action token, read from its own container (as `dgo agent --app <id>` does), never handed to a browser.
const claudeTokens = new Map(), tokenFailedAt = new Map();
function readClaudeToken(app) {
  // (no token, no request: nothing left this door — a message is «not sent», never «not known», code no-exec)
  const absent = () => L("יישום קלוד של הלשכה אינו זמין", "The DGO's Claude app is not available");
  if (Date.now() - (tokenFailedAt.get(app.id) || 0) < 60000) return Promise.reject(new UiError(502, absent(), "no-exec"));
  return new Promise((resolve, reject) => {
    execFile("docker", ["exec", app.container, "sh", "-c", 'cat "$AGENT_TOKEN_FILE"'], { timeout: 10000 }, (err, out) => {
      const t = String(out || "").trim();
      if (err || !t) { tokenFailedAt.set(app.id, Date.now()); return reject(new UiError(502, err ? absent() : L("ליישום קלוד אין עדיין טוקן פעולה", "The Claude app has no action token yet"), "no-exec")); }
      resolve(t);
    });
  });
}
let farKeyRefused = () => {};                                        // createUi's: a far door's key is read again (scale.mjs)
let tokenReader = readClaudeToken;                                   // a test hands its own (createUi's `claudeToken`)
async function tokenOf(app) {
  if (!claudeTokens.has(app.id)) claudeTokens.set(app.id, await tokenReader(app));
  return claudeTokens.get(app.id);
}
// What this screen hands the Claude app is a person's own turn (agent.v1 `lane: "owner"`, DGO-3169): the app's cap of
// running turns is the workers', and his message never waits in its line for it (msg 4004: «לא אמור להיות תור»).
const OWNER = "owner";
// What the Claude door's refusal MEANS, in the words the person reads (the codes are bina-claude's agent.v1
// and its desktop driver's; the English original goes to this container's log, never to the screen —
// «לא נשלח: nothing was sent: the text is not in the composer…» reached the owner's phone, EXU-64 07:41).
// Each entry is read when it is said (a getter), so it is in the office's language of that moment.
const sentNothing = () => L("לא נשלח דבר — אפשר לשלוח שוב.", "Nothing was sent — you can send again.");
// Anthropic refused the app's account a token, so the app started no conversation (bina-claude `account-refused`,
// DGO-3572): Anthropic's own code in the words when the door gave it — the phone said «handing over…» while it happened
const refusedSays = (why) => `${L(`Anthropic דחתה את החשבון שמחובר ליישום קלוד${why ? ` (${why})` : ""}, ולכן השיחה לא נפתחה.`,
  `Anthropic refused the account the Claude app is signed in with${why ? ` (${why})` : ""}, so the conversation did not start.`)} ${sentNothing()}`;
// a code's words, with Anthropic's code when the door gave it (`refused`: its answer, or a promise's read)
const saysFor = (code, refused) => (code === "account-refused" && refused
  ? refusedSays(String(refused).replace(/[^a-z_]/g, "").slice(0, 60)) : CLAUDE_SAYS[code]);
const CLAUDE_SAYS = {
  get "account-refused"() { return refusedSays(""); },
  get "not-sent"() { return `${L("המסך של יישום קלוד לא היה מוכן לקבל את ההודעה.", "The Claude app's screen was not ready to take the message.")} ${sentNothing()}`; },
  get "no-window"() { return `${L("המסך של יישום קלוד לא פתוח.", "The Claude app's screen is not open.")} ${sentNothing()}`; },
  get "dropped"() { return `${L("יישום קלוד לא פתח שיחה חדשה בזמן.", "The Claude app did not open a new conversation in time.")} ${sentNothing()}`; },
  get "not-focused"() { return `${L("יישום קלוד מציג עכשיו שיחה אחרת.", "The Claude app is showing another conversation now.")} ${sentNothing()}`; },
  get "no-app"() { return `${L("יישום קלוד לא ענה.", "The Claude app did not answer.")} ${sentNothing()}`; },
  get "no-app-session"() { return `${L("יישום קלוד של הלשכה לא זמין כרגע.", "The DGO's Claude app is not available right now.")} ${sentNothing()}`; },
  get "no-exec"() { return `${L("יישום קלוד של הלשכה לא זמין כרגע.", "The DGO's Claude app is not available right now.")} ${sentNothing()}`; },
  get "locked"() { return L("קלוד מטפל ברגע זה בהודעה אחרת. לא נשלח דבר — שלחו שוב בעוד רגע.", "Claude is handling another message right now. Nothing was sent — send again in a moment."); },
  get "busy"() { return L("השיחה הזאת עובדת עכשיו. אפשר לשלוח כשהיא מסיימת, או לעצור אותה.", "This conversation is working now. You can send when it finishes, or stop it."); },
  get "waiting"() { return L("השיחה הזאת מחכה לאישור או לתשובה שלך ביישום הרשמי.", "This conversation is waiting for your approval or answer in the official app."); },
  get "no-session"() { return L("השיחה הזאת לא נמצאה ביישום קלוד.", "This conversation was not found in the Claude app."); },
  get "not-confirmed"() { return L("ההודעה נמסרה לקלוד אבל עוד לא מופיעה בשיחה. בדקו ברשימה לפני ששולחים שוב.", "The message was handed to Claude but does not show in the conversation yet. Check the list before sending again."); },
  get "unknown"() { return L("לא ידוע אם ההודעה נשלחה. בדקו ברשימה לפני ששולחים שוב.", "It is not known whether the message was sent. Check the list before sending again."); },
  // the text went into the app's composer, and something stopped it before Return (a turn began, another page came up)
  get "left-in-composer"() { return L("ההודעה נכנסה לתיבת הכתיבה ביישום קלוד אבל לא נשלחה — היא מחכה שם. אפשר לשלוח אותה משם.", "The message went into the Claude app's composer but was not sent — it is waiting there. You can send it from there."); },
  get "too-large"() { return L("ההודעה ארוכה מדי ליישום קלוד.", "The message is too long for the Claude app."); },
  get "no-text"() { return L("ההודעה ריקה.", "The message is empty."); },
  // it waited in the line past its limit (bina-claude's line, DGO-3159): that late it would reach a session that moved on
  get "stale"() { return `${L("ההודעה חיכתה בתור יותר מדי זמן ולא נמסרה, כדי שלא תגיע באיחור.", "The message waited in the queue too long and was not handed over, so that it does not arrive late.")} ${sentNothing()}`; },
  get "not-started"() { return L("השיחה עוד נפתחת ביישום קלוד — אפשר לעצור אותה כשהיא מתחילה.", "The conversation is still opening in the Claude app — you can stop it once it starts."); },
  // «קלוד קוד» refuses a message while it is signed out, before sending anything (apps/claude-code, DGO-4336)
  get "signed-out"() { return `${L("יישום קלוד אינו מחובר לחשבון Claude — מחברים אותו במסך שלו.", "The Claude app is not signed in to a Claude account — sign it in on its screen.")} ${sentNothing()}`; },
  // «קלוד דסקטופ» starts nothing on a sign-in claude.ai refuses as too old, before anything is typed (DGO-3526)
  get "signin-stale"() { return `${L("ההתחברות של יישום קלוד לחשבון Claude ישנה מדי. מתחברים מחדש במסך שלו.", "The Claude app's sign-in to its Claude account is too old. Sign in again on its screen.")} ${sentNothing()}`; },
};
// The refusals after which NOTHING reached the app (bina-claude's own UNSENT, and a text it would not take): the
// words may be sent again. Every other failure (unknown, not-confirmed, a timeout, a code not known here) may have
// delivered the message, so it is said as «not known», and the words are not offered again (DGO-2044, second reader).
const UNSENT = new Set(["no-text", "not-sent", "dropped", "stale", "locked", "busy", "waiting", "no-window", "no-app",
                        "no-app-session", "not-focused", "no-session", "no-exec", "too-large", "token", "account-refused", "signed-out",
                        "signin-stale"]);
// What a refused answer to a Claude conversation's question means (DGO-3597)
const ANSWER_SAYS = {
  get "waiting"() { return L("קלוד מחכה לאישור הרשאה, לא לתשובה. אישור הוא הבדיקה של היישום עצמו, ואף סקריפט לא לוחץ עליו.", "Claude is waiting for a permission approval, not an answer. An approval is the app's own check, and no script presses it."); },
  get "not-waiting"() { return L("השאלה כבר נסגרה — קלוד ממשיך.", "The question is already closed — Claude goes on."); },
  get "no-option"() { return L("התשובה הזאת אינה אחת האפשרויות של השאלה.", "That answer is not one of the question's options."); },
  get "no-card"() { return L("השאלה לא הוצגה ביישום קלוד בזמן — אפשר לנסות שוב.", "The Claude app did not show the question in time — you can try again."); },
  get "not-chosen"() { return L("האפשרות לא נבחרה ביישום קלוד — אפשר לנסות שוב.", "The option was not chosen in the Claude app — you can try again."); },
  get "locked"() { return L("קלוד מטפל ברגע זה בהודעה אחרת — אפשר לענות בעוד רגע.", "Claude is handling another message right now — you can answer in a moment."); },
  get "not-confirmed"() { return L("התשובה נשלחה, אבל קלוד עדיין לא המשיך — אפשר לנסות שוב בעוד רגע.", "The answer was sent, but Claude has not gone on yet — try again in a moment."); },
};
// What a refused STOP means (a stop is not a message: «send again» would be wrong here); the screen says «לא נעצר: …»
const CANCEL_SAYS = {
  get "waiting"() { return ANSWER_SAYS.waiting; },
  get "locked"() { return L("קלוד מטפל ברגע זה בהודעה אחרת — אפשר לעצור בעוד רגע.", "Claude is handling another message right now — you can stop in a moment."); },
  get "busy"() { return L("יישום קלוד עסוק כרגע בשיחה אחרת — אפשר לעצור בעוד רגע.", "The Claude app is busy with another conversation — you can stop in a moment."); },
  get "dropped"() { return L("יישום קלוד לא הציג את השיחה בזמן — אפשר לנסות שוב.", "The Claude app did not show the conversation in time — you can try again."); },
  get "not-confirmed"() { return L("נלחץ Esc, אבל השיחה עדיין עובדת — אפשר לנסות שוב, או לעצור ביישום הרשמי.", "Esc was pressed, but the conversation is still working — try again, or stop it in the official app."); },
  get "unknown"() { return L("יישום קלוד לא ענה בזמן — ייתכן שהשיחה כבר נעצרה.", "The Claude app did not answer in time — the conversation may have stopped already."); },
  get "not-started"() { return L("השיחה עוד נפתחת ביישום קלוד — אפשר לעצור אותה כשהיא מתחילה.", "The conversation is still opening in the Claude app — you can stop it once it starts."); },
  get "no-app"() { return L("יישום קלוד לא עונה כרגע — אפשר לנסות לעצור בעוד רגע.", "The Claude app is not answering right now — try stopping in a moment."); },
  get "no-exec"() { return L("יישום קלוד של הלשכה לא זמין כרגע — אפשר לנסות לעצור בעוד רגע.", "The DGO's Claude app is not available right now — try stopping in a moment."); },
  get "token"() { return L("יישום קלוד לא קיבל את הבקשה — אפשר לנסות לעצור בעוד רגע.", "The Claude app did not accept the request — try stopping in a moment."); },
};
async function claude(app, method, p, body, timeoutMs) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const token = await tokenOf(app);
    let r;
    try {
      // a file's bytes go as they are (an upload, DGO-2575); everything else is JSON
      const raw = Buffer.isBuffer(body);
      r = await fetch(app.api + p, {
        method,
        headers: { authorization: `Bearer ${token}`, ...(body ? { "content-type": raw ? "application/octet-stream" : "application/json" } : {}) },
        body: body ? (raw ? body : JSON.stringify(body)) : undefined,
        // a message is handed to the app by its driver, which may take 150 s and is given 200 s by the
        // door: waiting less here gave up on a call that could still send (and said so in English)
        signal: AbortSignal.timeout(timeoutMs || (method === "GET" ? 15000 : 210000)),
      });
    } catch (e) {
      console.error(`[azaria] ui: ${app.id} ${method} ${p}: ${e && e.message}`);
      // a connection that never opened sent nothing; a timeout may have (the app could be pressing keys)
      if (e && e.cause && ["ECONNREFUSED", "ENOTFOUND", "EAI_AGAIN", "EHOSTUNREACH"].includes(e.cause.code)) {
        throw new UiError(502, method === "GET" ? L("יישום קלוד לא עונה כרגע.", "The Claude app is not answering right now.") : CLAUDE_SAYS["no-app"], "no-app");
      }
      throw new UiError(504, method === "GET" ? L("יישום קלוד לא ענה בזמן.", "The Claude app did not answer in time.") : CLAUDE_SAYS.unknown, method === "GET" ? "no-answer" : "unknown");
    }
    if (r.status === 401 && attempt === 0) { claudeTokens.delete(app.id); if (app.far) farKeyRefused(app); continue; }   // a recreated app has a new token
    const text = await r.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { /* not JSON */ }
    if (!r.ok) {
      console.error(`[azaria] ui: ${app.id} ${method} ${p} → ${r.status} ${(json && json.code) || ""}: ${((json && json.error) || text).slice(0, 300)}`);
      const code = json && typeof json.code === "string" ? json.code : null;
      // a refusal this door does not know: for a read, the app did not answer as it should; for a message, it may
      // have gone, so it is not said to be unsent
      const said = saysFor(code, json && json.refused) || (method === "GET" ? L("יישום קלוד לא ענה כמו שצריך.", "The Claude app did not answer as it should.") : CLAUDE_SAYS.unknown);
      throw new UiError(r.status === 404 ? 404 : 502, said, code || (method === "GET" ? "no-answer" : "unknown"));
    }
    return json;
  }
}
// The whole of a Claude conversation. The door's /messages gives its last 500 events at most; its event
// stream opens with a `snapshot` of as many past events as asked, uncapped — that snapshot is read, and the
// stream closed (nothing is followed). A dead read says so in Hebrew.
const ALL = 100000;
// The files of a message to Claude go by their names, as its last lines, and it reads them from there. The app's own «add
// files» is a file chooser that never opens on the DGO's desktop: a message with a file was refused, six times over, with
// every other new conversation waiting behind it (measured live on the HP, 2026-12-26: a video from the bubble; DGO-3816).
// The lines are for the model: the screen is given the message as he wrote it (`asWritten`).
const FILES_LEAD = ["הקבצים שצורפו להודעה הזאת:", "The files attached to this message:"];
// A film that was heard already comes with its words and its pictures: told so, Claude answers from them. Not told, it spent
// minutes looking for a tool that opens the film (live from the bubble, 2026-12-27).
const FILM_LEAD = ["הקבצים של הסרטון הזה (מה שנאמר בו כתוב למעלה, והתמונות צולמו ממנו, ולכן אין צורך לפתוח את הסרטון עצמו):",
                   "The files of this video (what is said in it is written above and the pictures were taken from it, so the video itself need not be opened):"];
const literal = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const FILE_LINES = new RegExp(`(?<!\\n)\\n+(?:${[...FILES_LEAD, ...FILM_LEAD].map(literal).join("|")})(?:\\n+~/\\.claude/uploads/bina-door/[^\\n]+)+\\s*$`);
export const withFiles = (text, receipts) => (receipts.length
  ? `${text || L("(קבצים מצורפים)", "(attached files)")}\n\n${L(...(/^🎥 \S/u.test(text || "") && receipts.length > 1 ? FILM_LEAD : FILES_LEAD))}\n${receipts.map((r) => `~/${r}`).join("\n")}` : text);
// Whom he wrote to: a conversation opened on this screen is Azaria's, whichever model answers in it (the owner, msg 7980:
// always Azaria, Claude only in the model's name). The Claude app knows only its own name, and «מי אתה» in the bubble was
// answered «אני Claude» (live, 2026-12-26; DGO-4375) — so the first message says it, on its last line. A command (/…) is
// the app's own and goes as it is.
const AZARIA_LINE = ["(השיחה הזאת נפתחה אצל עזריה, בלשכה: אתה עזריה, בלשון זכר, ועונה בשמו. אם שואלים איזה מודל עונה, אומרים את שמו האמיתי ושהוא רץ ביישום קלוד של הלשכה.)",
                     "(This conversation was opened with Azaria, in the DGO: you are Azaria, and answer in his name. Asked which model answers, say its real name and that it runs in the DGO's Claude app.)"];
// (nor does the line make a message too long for the app, whose limit is 8,000 characters and 100 lines)
export const toAzaria = (text) => (text.startsWith("/") || text.length > 7700 || text.split("\n").length > 97 ? text : `${text}\n\n${L(...AZARIA_LINE)}`);
function written(text) {
  let t = text;
  for (const line of AZARIA_LINE) if (t.trimEnd().endsWith(line)) t = t.trimEnd().slice(0, -line.length).trimEnd();
  return FILE_LINES.test(t) ? t.replace(FILE_LINES, "") : t;
}
// …and an app that names a conversation by its first message names it by his words alone: what this door added to them,
// whole or cut where the name ends, is no part of it (the owner, 2026-12-27: «היי (השיחה הזאת נפתחה אצל עזריה, בלשכ…»)
export function plainTitle(title) {
  let t = String(title || "");
  for (const added of [...AZARIA_LINE, ...FILES_LEAD, ...FILM_LEAD, "<previous-conversation"]) {
    const at = t.indexOf(added.slice(0, 22));
    if (at > 0) t = t.slice(0, at);
    else if (/^[(<]/.test(added)) for (let n = 21; n > 3; n -= 1) if (t.length > n && t.replace(/…$/, "").endsWith(added.slice(0, n))) { t = t.replace(/…$/, "").slice(0, -n); break; }
  }
  return t.trim() || title || null;
}
// The name a file is kept under for Claude: its path is typed into the app's composer, which rewrites some characters
// («@», «…», «²», a direction mark — measured, desktop/drive `words`), and a path so rewritten names nothing.
export const plainName = (name) => String(name).normalize("NFC").replace(/[^\p{L}\p{M}\p{Nd} ._()-]+/gu, "_");
export const asWritten = (events) => events.map((e) => {
  const t = e && e.type === "user" && typeof e.text === "string" ? written(e.text) : null;
  if (t === null || t === e.text) return e;
  const files = sentToClaude(e.text, t);
  return { ...e, text: t, ...(files.length ? { files } : {}) };
});
// …and what went with it, as an Azaria conversation's events say it (server.mjs filesOf; DGO-3651): until then a picture sent
// to a conversation that Claude answers was not on the screen at all — its line was taken off, and nothing stood for it. A
// picture this door kept as it passed (keepClaudePicture) has an id; any other file has its name. A film's own pieces are
// not files he attached: the film is drawn as itself.
const FILE_LINE = /^~\/(\.claude\/uploads\/bina-door\/[^\n/]+\/[0-9a-f]{8}-([^\n]+?))\s*$/gm;
function sentToClaude(raw, words) {
  if (FILM_LEAD.some((lead) => raw.includes(lead))) return [];
  const alone = ["(קבצים מצורפים)", "(attached files)"].includes(words) ? words : "";   // files with no words: these stand for them
  return [...raw.slice(words.length).matchAll(FILE_LINE)].map(([, receipt, name], i) => {
    const kind = /\.(png|jpe?g|webp|gif)$/i.test(name) ? "image" : "file", id = claudePictureId(receipt);
    return { kind, id: kind === "image" && existsSync(path.join(CLAUDE_PICTURES, id)) ? id : null, name, marker: i ? "" : alone };
  });
}
// the same, for the live stream: whole lines only, and only one that names such a file is opened
export function streamAsWritten() {
  const dec = new TextDecoder();
  let rest = "";
  return (chunk) => {
    rest += dec.decode(chunk, { stream: true });
    const end = rest.lastIndexOf("\n") + 1, whole = rest.slice(0, end);
    rest = rest.slice(end);
    const ours = (t) => t.includes("uploads/bina-door/") || AZARIA_LINE.some((line) => t.includes(line));
    if (!ours(whole)) return whole;
    return whole.split("\n").map((l) => {
      if (!l.startsWith("data: ") || !ours(l)) return l;
      try {
        const d = JSON.parse(l.slice(6));
        return `data: ${JSON.stringify(Array.isArray(d.events) ? { ...d, events: asWritten(d.events) } : asWritten([d])[0])}`;
      } catch { return l; }
    }).join("\n");
  };
}
async function claudeAll(app, id) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const token = await tokenOf(app);
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 30000);
    try {
      const r = await fetch(`${app.api}/v1/sessions/${encodeURIComponent(id)}/events?history=${ALL}`,
        { headers: { authorization: `Bearer ${token}` }, signal: ctl.signal });
      if (r.status === 401 && attempt === 0) { claudeTokens.delete(app.id); if (app.far) farKeyRefused(app); continue; }
      if (!r.ok) throw new UiError(r.status === 404 ? 404 : 502, CLAUDE_SAYS["no-session"]);
      const dec = new TextDecoder();
      let buf = "";
      for await (const chunk of r.body) {
        buf += dec.decode(chunk, { stream: true });
        for (let i = buf.indexOf("\n\n"); i >= 0; i = buf.indexOf("\n\n")) {
          const block = buf.slice(0, i);
          buf = buf.slice(i + 2);
          if (!/^event: snapshot$/m.test(block)) continue;
          const data = block.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
          return asWritten(JSON.parse(data).events || []);
        }
      }
      return [];
    } catch (e) {
      if (e instanceof UiError) throw e;
      console.error(`[azaria] ui: Claude history of ${id}: ${e && e.message}`);
      throw new UiError(504, L("ההיסטוריה המלאה של קלוד לא נטענה בזמן. אפשר לנסות שוב.", "Claude's whole history did not load in time. You can try again."));
    } finally { clearTimeout(timer); ctl.abort(); }
  }
  throw new UiError(502, L("יישום קלוד של הלשכה לא זמין כרגע.", "The DGO's Claude app is not available right now."));
}
// An app that is only slow is there: a health read that runs out of its 5 s is answered with its last one, for ten minutes.
// (2026-12-24, load 57: a conversation that was working said «not answering» above its box.) A closed port is «not there»,
// and «signed out» is never said from memory: a sign-in is offered only on the app's own word. `slow` asks it nothing more.
const STATUS_KEPT_MS = 600000, lastStatus = new Map();
async function claudeStatus(app) {
  try {
    const h = await (await fetch(app.api + "/v1/health", { signal: AbortSignal.timeout(5000) })).json();
    // The app says it does not KNOW (`login.known === false`: its own check of the account ran out of time on a loaded host) —
    // that is no answer, and «not signed in» is not said from it: the last answer stands for the ten minutes, like a slow read.
    // An app that has never been known signed in says what it said (DGO-4453: the model picker flickered «not connected»).
    if (h?.login?.known === false) {
      const was = lastStatus.get(app.id);
      if (was && was.is.signed_in && Date.now() - was.at < STATUS_KEPT_MS) return { ...was.is, active: h?.active ?? was.is.active, slow: true };
    }
    const is = { installed: true, signed_in: !!h?.login?.logged_in, active: h?.active ?? 0 };
    lastStatus.set(app.id, { at: Date.now(), is });
    return is;
  } catch (e) {
    const was = lastStatus.get(app.id);
    if (was && was.is.signed_in && e && e.name === "TimeoutError" && Date.now() - was.at < STATUS_KEPT_MS) return { ...was.is, slow: true };
    lastStatus.delete(app.id);
    return { installed: false, signed_in: false, active: 0 };
  }
}
// What the screen is told about each Claude app: its id (the console's tile is `#/m/<id>`), its key and title, its state.
const claudeFacts = async (apps) => (await Promise.all(apps.map((app) => claudeStatus(app))))
  .map((s, i) => ({ id: apps[i].id, key: apps[i].key || "", title: apps[i].title, kind: apps[i].kind || "desktop",
                    declared: typeof apps[i].declared === "boolean" ? apps[i].declared : null,
                    // a Claude Desktop of a LINKED office (msg 3367): which office runs it and what that office calls itself
                    ...(apps[i].remote ? { remote: true, office: apps[i].office, office_name: apps[i].office_name } : {}),
                    ...s }));

// ── where Azaria may run (DGO-2036): the cloud providers, where each one's key comes from, and the
// office's computers that serve a local model ──────────────────────────────────────────────────────
// A key never crosses this screen. It is kept in the office's secrets (the `connections` app), and the
// harness reads it from there on every request once the provider's reference points at its connection:
// the vault-key plugin's `vault:<connection>` value (plugins/vault-key), written through the same
// `credentials/set` its card in the full interface uses. This table is that plugin's OFFERS — the four
// connections app.json declares; the broker grants this container nothing else. Each id is the route's own (the
// catalog's group id), so its row reads whether that route can run. GLM (msg 2597, DGO-2753) is Z.ai's two pi-ai
// routes, `glm` and `glm-coding`, which read one reference, ZAI_API_KEY: one key, one row, named by the first route.
// `group`: the provider's id in the harness's own catalog (session/modelCatalog), when it is not the row's id. The
// row's id stays what the screen and PUT /ui/providers/<id> use; its models and «routable» are read from the catalog
// by either name. Measured 2026-12-20 on azaria-hp: the catalog says `deepseek-official` and `google-gemini`, so
// both rows showed «connected» with no models while Gemini answered in the group (msg 6209, DGO-3827).
const OFFERS = {
  deepseek: { ref: "DEEPSEEK_API_KEY", connection: "deepseek-key", name: "DeepSeek", group: "deepseek-official" },
  openai: { ref: "OPENAI_API_KEY", connection: "openai-key", name: "OpenAI" },
  anthropic: { ref: "ANTHROPIC_API_KEY", connection: "anthropic-key", name: "Anthropic" },
  glm: { ref: "ZAI_API_KEY", connection: "zai-key", name: "GLM (Z.ai)" },
  google: { ref: "GEMINI_API_KEY", connection: "gemini-key", name: "Google Gemini", group: "google-gemini" },
  // OpenRouter (msg 6480, DGO-3871): one key, every model it serves — its route is tools/cloud-routes.mjs's row
  openrouter: { ref: "OPENROUTER_API_KEY", connection: "openrouter-key", name: "OpenRouter" },
  // «רשת עזריה» (DGO-4390): the key of this office's Bina Net account, and the models Bina serves — the same table's row
  "bina-net": { ref: "BINA_NET_API_KEY", connection: "bina-net-key", name: "Bina Net" },
};
// A local model's route is `dgo-ollama-<office>` (tools/llm-routes.mjs): this office's own Ollama, or a
// linked office's. A label is what an office calls ITSELF, so it is shown only for an office of our own herd (the
// compiled herd registry: its ids and their aliases); any other office is named by the id this office paired
// with, as llm-routes names its route, and marked as outside the herd — a peer can never present itself as one of
// ours, nor as «המחשב של הלשכה» (second reader, DGO-2036).
// The office's secrets, where a key pasted on this screen is written (setKey): the connections app's own write for a
// declared connection's value — the one its screen uses, audited there as an edit. Only the OFFERS are written.
const VAULT = (process.env.BINA_DS_VAULT_URL || "http://connections:8990").replace(/\/+$/, "");
const VAULT_POINTER = "vault:", KEY_MAX = 512;
async function vaultWrite(connection, value) {
  const r = await fetch(`${VAULT}/api/set/${encodeURIComponent(connection)}`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ value }),
    signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw new UiError(502, keyRefused());
}
const keyRefused = () => L("הסודות של הלשכה לא קיבלו את המפתח, ולכן לא שונה דבר. אפשר לנסות שוב.",
                           "The office's secrets did not take the key, so nothing changed. You can try again.");
const LOCAL = /^dgo-ollama-([a-z0-9][a-z0-9-]{0,62})$/;
function computerOf(office, route) {
  const id = (LOCAL.exec(route) || [])[1] || "";
  if (id === "local") return { id, name: L("המחשב של הלשכה", "The DGO's computer"), here: true, ours: true };
  const reg = path.join(office, ".generated", "registry");
  let ours = false;
  try {
    const herd = JSON.parse(readFileSync(path.join(reg, "herd.offices.json"), "utf8"));
    for (const [oid, o] of Object.entries((herd && herd.offices) || {}))
      if (oid === id || (Array.isArray(o && o.aliases) && o.aliases.includes(id))) ours = true;
  } catch { /* no herd registry here: no office is known to be ours */ }
  if (!ours) return { id, name: `${id} · ${L("מחוץ לעדר", "outside the herd")}`, here: false, ours: false };
  try {
    for (const f of readdirSync(reg).filter((n) => n.startsWith(`remote.${id}.`) && n.endsWith(".json")).sort()) {
      const r = JSON.parse(readFileSync(path.join(reg, f), "utf8"));
      const l = r && r.remote && r.remote.label;
      if (l && (l.he || l.en)) return { id, name: labelIn(l), here: false, ours: true };
    }
  } catch { /* its registry is unreadable: its id */ }
  return { id, name: id, here: false, ours: true };
}

// ── one row of the list, whatever the engine ───────────────────────────────────────────────────
const label = (m) => (m && m.model ? String(m.model) : "");
// a row's model with its Hebrew name beside it (DGO-4140), a Claude model's without its company, as its own app says it
const named = (m) => { const he = m && hebrewModel(label(m).replace(/^claude-|-\d{8}(?=$|\[)|\[.*\]$/g, "")); return he ? { ...m, he } : m || null; };
function azariaRow(s) {
  const asks = (s.questions || []).filter((q) => q && q.questions && q.questions.length);
  return { id: s.id, engine: "azaria", title: plainTitle(s.title), running: !!s.running, waiting: asks.length ? "question" : null,
           updated_at: s.updated_at || null, turns: s.turns ?? null, model: named(s.model), model_label: label(s.model), ran_on: s.ran_on || null, preset: s.preset || null,
           cost: s.cost || null,
           // what keeps it working beyond this message (DGO-3934): the row's badge and its menu read it
           goal: s.goal && s.goal.objective ? { objective: String(s.goal.objective).slice(0, 300), phase: s.goal.phase || null, rounds: s.goal.rounds || 0, max_rounds: s.goal.max_rounds || null } : null,
           todos: Array.isArray(s.todos) ? s.todos : null, questions: asks, can_retry: !!s.can_retry, turn_failed: !!s.turn_failed, moved_at: s.moved_at || null, queue: s.queue || 0,
           // the messages in the harness inbox, for the queue dock (DGO-3502)
           queue_items: Array.isArray(s.queue_items) ? s.queue_items : [] };
}
// How much of its model's context window a Claude conversation uses, as its app's door measured it (DGO-2575: the ring
// beside the run mode; bina-claude server.mjs contextOf): {used, window} in tokens, or null — a door that says nothing,
// or anything that is not two counts, is no ring, never a guess.
const contextOf = (c) => (c && Number.isFinite(c.used) && c.used >= 0 && Number.isFinite(c.window) && c.window > 0
  ? { used: Math.round(c.used), window: Math.round(c.window) } : null);
function claudeRow(s, app) {
  return { id: s.id, engine: "claude", app: app.id, app_key: app.key || null, ...(app.far ? { computer: app.name } : {}), title: plainTitle(s.title), running: !!s.running, waiting: s.waiting_for || null,
           // since when it waits, and — a question — what it asks and its options, read off its page by its door (DGO-3597)
           waiting_since: s.waiting_since || null, question: s.question && Array.isArray(s.question.options) ? s.question : null,
           updated_at: s.updated_at || s.created_at || null, turns: s.turns ?? null, model: named(s.model), model_label: label(s.model), preset: "claude-desktop",
           // what the app's composer shows for it (DGO-2575): its effort and run mode — the app's record — and the context
           // it uses (null unless someone reads or follows it: the door's parser is current only then)
           effort: s.effort || null, permissions: s.permissions || null, context: contextOf(s.context), stopped: s.running ? null : limitOf(s.stopped),
           // what waits in it, where its app says it (DGO-4616): the words as he wrote them, without what this door added
           ...(Array.isArray(s.queue_items) && !app.far ? { can_queue: true, queue: s.queue_items.length, queue_items: s.queue_items.map(waitsIn) } : {}) };
}
const waitsIn = (q) => {
  const raw = String(q.text || ""), text = written(raw);
  return { id: q.id, ...(q.rid ? { rid: q.rid } : {}), placement: q.placement === "steering" ? "steering" : "queued", text, files: sentToClaude(raw, text).length };
};
/** A conversation the subscription's limit cut, as its door says it, with when that limit resets (DGO-4609). Null once that
 *  time has passed, and from a door that names no time (the official app's, whose `stopped` is another shape). */
function limitOf(v) {
  const at = v && v.why === "usage-limit" ? Date.parse(v.resets_at) : NaN;
  return at > Date.now() ? { why: "usage-limit", resets_at: new Date(at).toISOString(), type: typeof v.type === "string" ? v.type : null } : null;
}
// the end of a Claude conversation, as its app has it now
async function tailOf(app, id, limit) {
  const m = await claude(app, "GET", `/v1/sessions/${encodeURIComponent(id)}/messages?limit=${limit}`);
  // the context it uses rides with the read (DGO-2575): the door has just refreshed its parser, so the ring is there
  // the moment the conversation opens. (The whole conversation's read needs none: the list's row carries it.)
  return { id, engine: "claude", app: app.id, events: asWritten(m?.events || []), more: !!m?.has_more,
           ...(m && typeof m === "object" && "context" in m ? { context: contextOf(m.context) } : {}),
           ...(Array.isArray(m?.line) && m.line.length ? { line: m.line, places: m.line_places } : {}) };
}
// A Claude conversation's settings as the screen sends them, kept to what the official app's menus offer (DGO-2575):
// a model id of the app's catalog shape, one of its five efforts, one of its five modes.
const EFFORTS = new Set(["low", "medium", "high", "xhigh", "max"]);
const MODES = new Set(["default", "acceptEdits", "plan", "auto", "bypassPermissions"]);
function claudeSettingsOf(b) {
  const o = {};
  if (typeof b.model === "string" && /^claude-[a-z0-9-]{1,60}$/.test(b.model)) o.model = b.model;
  if (EFFORTS.has(b.effort)) o.effort = b.effort;
  if (MODES.has(b.mode)) o.mode = b.mode;
  return o;
}
const engineOf = (id) => (id.startsWith("local_") || id.startsWith("pending-") ? "claude" : "azaria");

const MAX_UPLOAD = 25 << 20;
export function createUi({ listSessions, snapshotEvents, prompt, rpc, refreshList, office, archived = () => new Set(), setArchived = () => {}, remove = null, changes = () => null, mcp = null, settings = null, accounts = null,
                           follow = null, upload = null, claudeApps = null, claudeToken = null, faces: facesOf = null,
                           vaultSet = null, selectModel = null, waitingIn = () => [], ask = null, titlesFile = "", keptDir = "", refusals = null, scale: scaleOf = null }) {
  // a conversation's model, through the door's guard (server.mjs selectSessionModelSoon: the office's default does not
  // move with it, DGO-3645); the harness's own call where the door gives none
  const selectFor = (id, m) => (selectModel ? selectModel(id, m)
    : rpc("session/selectModel", { request: { sessionId: id, provider: m.provider, model: m.model, ...(m.effort ? { reasoningEffort: m.effort } : {}) } }));
  // the Azarias of the herd's other computers that new conversations go to when this one is full (scale.mjs, DGO-4753)
  const scale = scaleOf && scaleOf({ running: () => runningHere() });
  if (scale) farKeyRefused = scale.forget;
  const localToken = claudeToken || readClaudeToken;
  tokenReader = (app) => (app.far ? scale.token(app) : localToken(app));   // this door's own: nothing kept from another
  if (office) { officeDir = office; Object.assign(langSeen, { at: 0, mtime: null, doc: LANG_FALLBACK }); }   // whose language it speaks
  claudeTokens.clear(); tokenFailedAt.clear(); appsCache.clear();
  const appsNow = claudeApps || (() => claudeAppsIn(office));
  const faces = facesOf && facesOf(appsNow);
  // Which Claude app holds a conversation: the one the screen names (`app`, from this door's own row), else the one
  // whose list showed it (or that opened it here), else the first — the only one an office had before instances.
  const owner = new Map();
  // every door a conversation can be in: this office's Claude apps, and the far Azarias
  const doors = () => (scale ? [...appsNow(), ...scale.apps()] : appsNow());
  const appOf = (id, hint) => {
    const apps = doors(), by = (x) => (x ? apps.find((a) => a.id === x) : null);
    return by(hint) || by(owner.get(id)) || by(scale && scale.at(id)) || apps[0];
  };
  // what each Claude app last said, kept by Azaria: the list and a conversation open without waiting for it (kept.mjs, DGO-4140)
  const kept = createKept({ dir: keptDir, log: (m) => console.error(`[azaria] ${m}`) });
  // Claude's small model, by the DGO's own sign-in and with no session: the titles' second provider (DGO-4459)
  const claudeWords = async ({ system, text }) => {
    const app = appsNow().find((x) => x.kind === "code");
    if (!app) throw new Error("no «קלוד קוד» in this DGO to ask");      // @i18n-ok a log line
    return (await claude(app, "POST", "/v1/words", { system, text }, 60000))?.text || "";
  };
  // its opening door, as a stream (opening.mjs, DGO-2907): the response as it came, null when no such app is here. Asked of
  // the app's part that does only this (`<app>-first`, its first.mjs) and, where that part is not up (or says 503: not ready), of the app itself
  // the plan of every Claude app that is signed in, as the app itself heard it (tanks.mjs). Two apps on one account hear the
  // same week: it is one plan, and said once
  const plans = async () => {
    const all = await Promise.all(appsNow().map(async (a) => {
      try {
        const h = await (await fetch(a.api + "/v1/health", { signal: AbortSignal.timeout(5000) })).json();
        return h?.login?.logged_in ? { id: a.key ? `${a.id}-${a.key}` : a.id, name: ["Claude", String(h.login.plan || "").replace(/^./, (c) => c.toUpperCase()), a.key ? a.title : ""].filter(Boolean).join(" "), plan: h.plan || {} } : null;
      } catch { return null; }
    })), weeks = new Set();
    return all.filter((p) => { const w = p && p.plan.seven_day?.resets_at; if (!p || (w && weeks.has(w))) return false; if (w) weeks.add(w); return true; });
  };
  const claudeOpening = async (method, b, signal) => {
    const app = appsNow().find((x) => x.kind === "code");
    if (!app) return null;
    let api = app.api.replace(`//${app.id}:`, `//${app.id}-first:`);
    for (let attempt = 0; ; attempt++) {
      const ask = async (at) => fetch(`${at}/v1/opening`, { method, signal, body: b ? JSON.stringify(b) : undefined,
        headers: { authorization: `Bearer ${await tokenOf(app)}`, ...(b ? { "content-type": "application/json" } : {}) } });
      let r = await ask(api).catch((e) => { if (api === app.api || signal?.aborted) throw e; return null; });
      if (api !== app.api && (!r || r.status === 503)) r = await ask(api = app.api);
      if (r.status !== 401 || attempt) return r;
      claudeTokens.delete(app.id);                 // a recreated app has a new token
    }
  };
  // a conversation's opening is not in its last 500 events when it has more: a later message must not name it
  const opened = (d, first) => (first && d?.has_more && !d.first ? [] : d?.events || []);
  // every conversation's title in the DGO's language, one way for every engine (titles.mjs, DGO-4140)
  const titles = ask && titlesFile ? createTitles({ file: titlesFile, lang: () => officeLanguage().active, ask, second: { ask: claudeWords, has: (r) => r.engine === "claude" }, log: (m) => console.error(`[azaria] ${m}`),
    said: async (r, first) => (r.engine === "claude" ? opened(await claude(appOf(r.id, r.app), "GET", `/v1/sessions/${encodeURIComponent(r.id)}/messages?limit=500${first ? "&first=1" : ""}`), first)
      : await snapshotEvents(r.id, first ? ALL : 30)).filter((e) => e && e.type === "user" && (!e.source || e.source === "user")).map((e) => e.text),   // a notice is not his words
    may: (r) => { const p = r.ran_on || (r.model && r.model.provider) || ""; return /^dgo-ollama-|ollama|local/.test(p) ? "" : r.engine === "azaria" && p === SMALL ? "words" : "title"; } }) : null;
  // ── a message to Claude goes in the BACKGROUND (DGO-2044; the owner: «זה ממש לא אמור לקחת דקה … זה אמור להיות
  // מילי שניות») ──────────────────────────────────────────────────────────────────────────────────────────────────
  // Handing a message to the official app drives the app's own screen, and that takes seconds (measured on Exampleu:
  // 24 s to start a conversation). The screen must not wait for it: the door answers at once, drives each app's
  // messages one after another (the app takes one at a time — two at once is its «locked»), and the conversation
  // says what happened when it is read: still going (`sending`), started under its real id (`resolved`), or not
  // sent and why (`failed`: the reason in Hebrew and the text, so the screen gives the text back).
  const lanes = new Map();                                          // app id → the tail of its queue
  const sending = new Map();                                        // conversation id → { at, text, app }
  const waiting = new Map();                                        // conversation id → [{ text, app }] (msg 8572: never refused while one is on its way)
  const failedSend = new Map();                                     // conversation id → { at, text, error, maybe? }
  const resolvedTo = new Map();                                     // pending id → { id: the real id it started as, at }
  const held = new Map();                                           // pending id → when it was opened with no words yet: his files, or his recording, come first
  const unreached = new Map();                                      // pending id → when its app first could not be asked
  const realOf = (pid) => (resolvedTo.has(pid) ? resolvedTo.get(pid).id : undefined);
  function resolve(pid, real, appId) {
    resolvedTo.set(pid, { id: real, at: Date.now() });
    owner.set(real, appId);
    if (scale) scale.own(real, appId);
  }
  // a failure is said for an hour, and a promise's real id is kept for a day (bina-claude forgets its promises then)
  function prune() {
    const now = Date.now();
    for (const [k, v] of failedSend) if (now - v.at > 3600000) failedSend.delete(k);
    for (const [k, v] of held) if (now - v > 3600000) held.delete(k);
    for (const [k, v] of resolvedTo) if (now - v.at > 86400000) resolvedTo.delete(k);
    for (const [k, q] of waiting) if (!q.length) waiting.delete(k);
    for (const [k, at] of unreached) if (now - at > 3600000) unreached.delete(k);
  }
  // What a failure means for the words: an UNSENT refusal reached nothing (they may go again); any other may have
  // delivered them — then it is «not known», and the screen does not offer them again (a second send would repeat)
  const failure = (e, text) => {
    const code = e && typeof e.code === "string" ? e.code : null;
    const error = e instanceof UiError ? e.message : (code && CLAUDE_SAYS[code]) || CLAUDE_SAYS.unknown;
    return { at: Date.now(), text, code, error, ...(UNSENT.has(code) ? {} : { maybe: true }) };
  };
  function inBackground(app, id, text, call) {
    prune();
    held.delete(id);
    failedSend.delete(id);
    // The conversation already has a message on its way: this one waits in THIS door's line, behind it, and goes
    // when the one before is in (the owner, msg 8572: «אין שום הגבלה על התור»). The app's own line is kept for
    // what the app holds itself; the door never refuses a message for the conversation being busy.
    if (sending.has(id)) {
      const q = waiting.get(id) || [];
      q.push({ at: Date.now(), text, app: app.id, call });
      waiting.set(id, q);
      refreshList(true);
      return;
    }
    go(app, id, { at: Date.now(), text, app: app.id, call });
  }
  // One message of the door's line to the app now (msg 8572): `sending` is its record, and when it is in, the next
  // one the door holds for the conversation goes, and so on.
  function go(app, id, rec) {
    sending.set(id, { at: rec.at, text: rec.text, app: rec.app });
    const run = (lanes.get(app.id) || Promise.resolve()).catch(() => {}).then(rec.call);
    lanes.set(app.id, run.catch(() => {}));
    const next = () => { const r = takeNext(id); if (r) { refreshList(true); go(app, id, r); } };
    run.then((r) => {
      if (!sending.has(id)) return;
      // held in the app's line (its cap of running turns, bina-claude DGO-2126): still on its way — the list keeps
      // it, and each read asks the app whether its line has sent it yet, or gave it up and why, by the id the line
      // gave it (`qid`); a promise's read asks the promise (starting, started as …, or why not)
      if (r && r.queued) {
        Object.assign(sending.get(id), { queued: Date.now(), qid: typeof r.qid === "string" ? r.qid : null, place: Number(r.queue) || 1 });
        refreshList(true);
        return;
      }
      sending.delete(id);
      if (r && typeof r.id === "string" && r.id !== id && ID.test(r.id)) {
        // the promise started: whatever the door holds behind it is held under the id it goes on as (msg 8572)
        resolve(id, r.id, app.id);
        const q = waiting.get(id);
        if (q) { waiting.delete(id); waiting.set(r.id, [...(waiting.get(r.id) || []), ...q]); }
        refreshList(true);
        const moved = takeNext(r.id);
        if (moved) go(app, r.id, moved);
        return;
      }
      next();
      refreshList(true);
    }, (e) => {
      if (!sending.has(id)) return;
      sending.delete(id);
      failedSend.set(id, failure(e, rec.text));
      next();
      refreshList(true);
    });
  }
  function takeNext(id) {
    const q = waiting.get(id);
    const rec = q && q.shift();
    if (!q || !q.length) waiting.delete(id);
    return rec || null;
  }
  // The message behind a conversation's message just finished by a read (not by its own call): the door's line goes on
  function carryOn(id) {
    const t = realOf(id) || id;
    if (sending.has(t)) return;
    const rec = takeNext(id) || takeNext(t);
    if (rec) go(doors().find((a) => a.id === rec.app) || appOf(t), t, rec);
  }
  const pendingRow = (pid, s, failed) => {
    const app = doors().find((a) => a.id === s.app);
    return { id: pid, engine: "claude", app: s.app, app_key: (app && app.key) || null, ...(app && app.far ? { computer: app.name } : {}), title: String(s.text || "").slice(0, 60) || null,
             running: !failed, waiting: null, updated_at: new Date(s.at).toISOString(), turns: 0, model: null, model_label: "",
             preset: "claude-desktop", ...(failed ? { failed: true, ...(s.maybe ? { maybe: true } : {}) } : { sending: true }) };
  };
  // A conversation whose app is not known (the door restarted, and that app's list is slow): its app answers, and
  // the others answer 404 and press nothing — bina-claude finds a conversation by its full id before driving
  // anything — so each is asked in turn, and the one that answers is its owner from then on (second reader).
  async function viaApp(id, hint, call) {
    const apps = appsNow(), first = appOf(id, hint);
    const known = !!((hint && doors().some((a) => a.id === hint)) || owner.has(id) || (scale && scale.at(id)));
    try { return await call(first); }
    catch (e) {
      if (known || !(e instanceof UiError) || e.status !== 404) throw e;
      for (const app of apps) {
        if (app.id === first.id) continue;
        try { const r = await call(app); owner.set(id, app.id); return r; }
        catch (e2) { if (!(e2 instanceof UiError) || e2.status !== 404) throw e2; }
      }
      throw e;
    }
  }
  // Azaria's own list the same way (DGO-4534): a harness that does not answer held the whole list back, with no bound
  const azariaRows = async () => {
    let t; const late = new Promise((_, no) => { t = setTimeout(() => no(new Error("the harness did not answer in 4s")), 4000); });
    try { return (await Promise.race([listSessions(false), late])).filter((s) => !s.stale && !(s.blank && !s.title)).map(azariaRow); } finally { clearTimeout(t); }
  };
  async function rowsOf(app) {
    const v = await claude(app, "GET", app.far ? "/v1/sessions?engine=claude" : "/v1/sessions", null, 4000);
    started(app, v?.sessions || []);
    const its = app.far ? scale.mine(app, v?.sessions || []) : v?.sessions || [];
    return its.filter((s) => !s.archived && !(s.blank && !s.title)).map((s) => claudeRow(s, app));
  }
  // a promise whose first message waited in the app's line, and that the line has started: the app's row names the
  // promise it came from, so it is listed under its own id from now on (bina-claude, DGO-2126) — and so is one whose
  // start may have been delivered, once the app has adopted the session it made (msg 2177)
  function started(app, list) {
    for (const s of list) {
      if (typeof s.from !== "string" || resolvedTo.has(s.from) || !ID.test(String(s.id))) continue;
      const q = sending.get(s.from), lost = failedSend.get(s.from);
      if ((q && q.queued) || (lost && lost.maybe)) { resolve(s.from, s.id, app.id); sending.delete(s.from); failedSend.delete(s.from); }
    }
  }
  // how many conversations work on this computer now (scale.mjs): the harness's and its Claude apps', and the ones just opened
  async function runningHere() {
    const lists = await Promise.all([kept.list("azaria", azariaRows, false), ...appsNow().map((app) => kept.list(app.id, () => rowsOf(app), false))]);
    const opening = [...sending].filter(([pid, s]) => pid.startsWith("pending-") && !resolvedTo.has(pid) && !scale.is(s.app)).length;
    return lists.flatMap((l) => l.rows || []).filter((r) => r.running).length + opening;
  }
  // Each Claude app's list, never allowed to hold Azaria's back: a slow or absent app answers with the last list
  // it gave (and says it is not answering) after 4 s.
  async function sessions(fresh = false) {
    prune();
    const apps = scale ? [...appsNow(), ...scale.busy()] : appsNow();
    const [a, ...cs] = await Promise.allSettled([kept.list("azaria", azariaRows, fresh), ...apps.map((app) => kept.list(app.id, () => rowsOf(app), fresh))]);
    const rows = [];
    // a conversation that started from a promise of this door says which (`from`): the screen moves the promise's pin,
    // draft and place to it, even when it was not the open conversation
    const fromOf = new Map([...resolvedTo].map(([pid, v]) => [v.id, pid]));
    const shelved = archived();
    const { rows: mine, ...az } = a.value;                            // kept.list never rejects
    for (const r of mine) rows.push({ ...r, archived: shelved.has(r.id) });
    const said = {};
    apps.forEach((app, i) => {
      const { rows: its, ...how } = cs[i].value;                      // kept.list never rejects
      said[app.id] = app.far ? { ...how, name: app.name } : how;
      for (const r of its) { owner.set(r.id, app.id); rows.push(fromOf.has(r.id) ? { ...r, from: fromOf.get(r.id) } : r); }
    });
    // a conversation opened here whose first message is still being handed over (or was not): in the list at once
    for (const [pid, s] of sending) if (pid.startsWith("pending-") && !resolvedTo.has(pid)) rows.push(pendingRow(pid, s, false));
    for (const [pid, f] of failedSend) if (pid.startsWith("pending-") && !resolvedTo.has(pid) && !sending.has(pid)) rows.push(pendingRow(pid, { ...f, app: appOf(pid).id }, true));
    rows.sort((x, y) => String(y.updated_at || "").localeCompare(String(x.updated_at || "")));
    // …and what is in them is kept ahead of their first open, one at a time, behind this answer
    // (of an app whose own list came just now: a kept row does not know who is at work)
    kept.warm(rows.filter((r) => r.engine === "claude" && !r.id.startsWith("pending-") && said[r.app]?.ok && !said[r.app].kept), (r) => tailOf(apps.find((x) => x.id === r.app) || apps[0], r.id, 400));
    if (scale) scale.warm(rows.filter((r) => r.running && !scale.is(r.app)).length);
    return {
      sessions: titles ? titles.say(rows) : rows,
      engines: {
        azaria: az,
        claude: said[apps[0].id],                                   // the first app, as before instances
        claudes: said,
      },
    };
  }

  // `here`: what a new conversation needs to open, and nothing of the linked offices — a first message waits for this
  // answer, and eight offices over the internet stood in its way (0.7 s, 5 s when one is off; DGO-2907)
  async function models(here = false) {
    let catalog = null;
    try { catalog = await rpc("session/modelCatalog", {}); } catch { /* the harness answers later */ }
    const chosen = faces ? faces.read(catalog).catch(() => null) : null;     // the model of each face (faces.mjs)
    // the model the office picks of each provider when nobody named one (model-pick.mjs, DGO-3870): the screen's
    // fallback and a provider's card start there — never on the catalog's first, never on an open model like Gemma
    if (catalog && Array.isArray(catalog.groups)) {
      const d = catalog.default;
      catalog = withFacts(catalog);
      catalog = { ...catalog, groups: catalog.groups.map((g) => ({ ...g, pick: flagship(g.models, { declared: d && d.provider === g.id ? d.model : "" }) || null })) };
    }
    // a local model's computer, by the name the link gave it: the screen says «Dell», not a route id
    const computers = {};
    for (const g of (Array.isArray(catalog?.groups) ? catalog.groups : [])) if (LOCAL.test(g.id)) computers[g.id] = computerOf(office, g.id).name;
    // each Claude app's own menus (DGO-2575): its live model catalog, its run modes, and what its composer starts a new
    // conversation with — read from that app's door; one that does not answer leaves the screen its measured list
    const apps = appsNow(), far = here ? [] : claudeFacts(remoteClaudeApps(office)), claudes = await claudeFacts(apps);
    // (`far`: the Claude Desktops of the linked offices, asked beside these — seen and opened here, never run from this door)
    const menus = await Promise.all(apps.map((app, i) => (claudes[i].installed && !claudes[i].slow ? claude(app, "GET", "/v1/models", null, 5000).catch(() => null) : null)));
    claudes.forEach((c, i) => { const m = menus[i]; if (m && Array.isArray(m.models) && m.models.length) { c.catalog = { models: withFacts({ models: m.models }).models, modes: m.modes || null }; c.composer = m.composer || null; } });
    // a provider whose last turn was refused as it refuses every request, with none that ended well since, is shown as
    // one that cannot be used now (refused.mjs, DGO-4358). It moves nobody: the model he chose stays his choice (DGO-4489)
    if (refusals) catalog = refusals.forScreen(catalog);
    return { azaria: catalog, claude: claudes[0], claudes, remote_claudes: await far, computers, faces: await chosen };
  }

  // THE MODEL OF ONE FACE OF AZARIA, or of them all (`default`), set from the settings (faces.mjs, DGO-4344)
  const FACE_SAYS = { "no-app": ["יישום קלוד הזה לא נמצא בלשכה.", "This Claude app is not in this DGO."],
                      model: ["המודל הזה לא זמין בלשכה.", "This model is not available in this DGO."],
                      group: ["הקבוצה לא ענתה, והמודל שלה לא השתנה.", "The group did not answer, and its model did not change."] };
  async function setFace(b) {
    if (!faces) throw new UiError(501, L("אי אפשר לקבוע מודל כרגע.", "A model cannot be set right now."));
    try { return { faces: await faces.set(b) }; }
    catch (e) {
      console.error(`[azaria] ui: the model of ${b?.face || "default"} was not set: ${e.message}`);
      throw new UiError(e.status || 502, L(...(FACE_SAYS[e.code] || ["המודל לא נשמר.", "The model was not saved."])), e.code);
    } finally { refreshList(true); }
  }

  // Azaria Live («עזריה בשוטף», DGO-4099): the Shabbat protocol as a standing feature — its switch, the 24-hour cycle
  // from 18:00 cut ten by ten, the slot now, the session the guard keeps on it, the hundred slots. One engine, the
  // office's scripts/azaria-live.py, read and switched here exactly as the CLI does; the guard itself runs on the run
  // clock's tick (scripts/shabbat.py kick), never in this process.
  function liveRun(args, by) {
    return new Promise((resolve, reject) => {
      execFile("python3", [path.join(officeDir, "scripts", "azaria-live.py"), ...args], {
        cwd: officeDir, timeout: 30000, maxBuffer: 4 << 20, env: { ...process.env, ...(by ? { DGO_LIVE_BY: by } : {}) },
      }, (err, out, errOut) => {
        if (err) return reject(new UiError(502, L("עזריה בשוטף לא ענה: ", "Azaria Live did not answer: ") + String(errOut || err.message).trim().slice(-200)));
        try { resolve(JSON.parse(String(out).trim().split("\n").pop())); }
        catch { reject(new UiError(502, L("עזריה בשוטף ענה משהו שאינו JSON", "Azaria Live answered something that is not JSON"))); }
      });
    });
  }
  async function liveSet(b, who) {
    if (typeof b?.on !== "boolean") throw new UiError(400, L("on הוא true או false", "on is true or false"));
    await liveRun(b.on ? ["on", "18:00"] : ["off"], who || "azaria-screen");
    return liveRun(["status", "--json"]);
  }

  // Every place a conversation can run, and what each one needs: a cloud provider (is its key there, and
  // does it come from the office's secrets), a computer of the office with a local model, the Claude app.
  async function providers() {
    const [catalog, creds, claudes, accs] = await Promise.all([
      rpc("session/modelCatalog", {}).catch(() => null),
      rpc("credentials/describe", { refs: Object.values(OFFERS).map((o) => o.ref) }).catch(() => null),
      claudeFacts(appsNow()),
      accounts ? accounts.list(OFFERS) : null,
    ]);
    const views = (creds && (creds.views || creds)) || {};
    const groups = Array.isArray(catalog?.groups) ? catalog.groups : [];
    const routable = Array.isArray(catalog?.routableProviders) ? new Set(catalog.routableProviders) : null;
    // what is not known is said so (null), never «no»: a catalog that did not answer is not every provider down
    const can = (id) => (!catalog ? null : routable ? routable.has(id) : groups.some((g) => g.id === id));
    const cloud = Object.entries(OFFERS).map(([id, o]) => {
      const v = views[o.ref] || {};
      const g = groups.find((x) => x.id === id || (o.group && x.id === o.group));
      const said = !!creds && typeof v.configured === "boolean";       // what the harness did not say is unknown
      return { id, name: o.name, connection: o.connection, configured: said ? v.configured : null,
               vault: said ? String(v.source || "").startsWith("office-vault:") : null,
               routable: g ? can(g.id) : !catalog ? null : [id, o.group].some((x) => x && can(x)),
               models: g ? (g.models || []).length : 0, accounts: accs ? accs[id] : null };
    });
    const local = groups.filter((g) => LOCAL.test(g.id)).map((g) => ({ id: g.id, computer: computerOf(office, g.id),
      models: (g.models || []).map((m) => m.id), routable: can(g.id) }));
    return { cloud, local, claude: claudes[0], claudes, remote_claudes: await claudeFacts(remoteClaudeApps(office)), keys_read: !!creds };
  }
  // A provider's key, taken from the office's secrets: its reference points at its connection from now on
  // (the value is the pointer, never a key). Refused for anything outside the table above, and never written over
  // a key that already works from elsewhere (typed into the full interface, the launch environment): the pointer
  // is the whole value, so it would replace that key with whatever the vault holds — maybe nothing (second reader).
  async function bindKey(id) {
    const o = Object.hasOwn(OFFERS, id) ? OFFERS[id] : null;
    if (!o) throw new UiError(404, L("אין ספק כזה", "No such provider"));
    let v = null;
    try { const d = await rpc("credentials/describe", { refs: [o.ref] }); v = ((d && (d.views || d)) || {})[o.ref] || null; }
    catch { v = null; }
    // an answer that does not SAY whether the key is there (no view, another shape) is not «no key» (second reader)
    if (!v || typeof v.configured !== "boolean") throw new UiError(503, L("לא ידוע כרגע מאיפה המפתח של הספק, ולכן לא שונה דבר. אפשר לנסות שוב.", "It is not known right now where the provider's key comes from, so nothing changed. You can try again."));
    if (v.configured && !String(v.source || "").startsWith("office-vault:"))
      throw new UiError(409, L(`ל-${o.name} כבר יש מפתח שעובד, והוא נשאר כמו שהוא.`, `${o.name} already has a key that works, and it stays as it is.`));
    await rpc("credentials/set", { ref: o.ref, value: `vault:${o.connection}` });
    refusals?.forgive(id, o.group);                                  // another key: what the old one was refused is not known of it
    return { id, connection: o.connection };
  }

  // A NEW KEY for a provider, pasted on this screen (msg 2577, DGO-2753: «שיהיה פה אפשרות לעדכן את הטוקן»): the
  // value goes from the field straight into the office's secrets, into the provider's own connection (OFFERS), and
  // the provider's reference points there from now on — so a key typed earlier into the full interface is REPLACED,
  // which is what «update» means; DGO-2036's refusal to point over a working key stays for «חיבור מהסודות», which
  // writes no key. The key is never returned, never logged and never in an address: every failure is said in this
  // door's own words, and what comes back is where the key lives and whether the harness now sees one.
  // a provider's key is one token: no spaces or line breaks, not a pointer, of a sane length
  function keyIn(body) {
    const key = body && typeof body.key === "string" ? body.key.trim() : "";
    if (key.length < 8 || key.length > KEY_MAX || /\s/.test(key) || key.startsWith(VAULT_POINTER))
      throw new UiError(400, L("זה לא נראה כמו מפתח של ספק: מדביקים את המפתח עצמו, בשורה אחת.", "That does not look like a provider's key: paste the key itself, on one line."));
    return key;
  }
  // several accounts of one provider (accounts.mjs, DGO-4609)
  const ACCOUNT_SAYS = {
    "account/none": () => L("החשבון הזה כבר לא קיים.", "This account is no longer there."),
    "account/vault": () => keyRefused(),
    "account/elsewhere": () => L("המפתח הקיים הוגדר בממשק המלא, ולכן אי אפשר לשמור אותו כחשבון. קודם מעדכנים אותו כאן, ואז מוסיפים חשבון.", "The key there now was set in the full interface, so it cannot be kept as an account. Update it here first, then add an account."),
    "account/same": () => L("זה המפתח שכבר בשימוש.", "This is the key already in use."),
    "account/used": () => L("זה החשבון שבשימוש. עוברים לחשבון אחר, ואז אפשר להסיר אותו.", "This is the account in use. Go over to another one, then remove it."),
  };
  async function account(id, parts, body) {
    const o = Object.hasOwn(OFFERS, id) ? OFFERS[id] : null;
    if (!o || !accounts) throw new UiError(404, L("אין ספק כזה", "No such provider"));
    const put = (p, key) => setKey(p, { key });
    const first = L("החשבון הקודם", "The account before");
    const state = async () => {
      const d = await rpc("credentials/describe", { refs: [o.ref] }), v = ((d && (d.views || d)) || {})[o.ref];
      if (!v || typeof v.configured !== "boolean") throw new UiError(503, L("לא ידוע כרגע מאיפה המפתח של הספק, ולכן לא שונה דבר. אפשר לנסות שוב.", "It is not known right now where the provider's key comes from, so nothing changed. You can try again."));
      return { has: v.configured, vault: String(v.source || "").startsWith("office-vault:") };
    };
    try {
      if (parts.length === 3) {
        const key = keyIn(body), title = String(body.title || "").trim().slice(0, 60);
        if (!title) throw new UiError(400, L("צריך שם לחשבון, כדי להבדיל ביניהם.", "The account needs a name, to tell them apart."));
        await accounts.add(id, o, { title, key, first }, await state(), put);
      } else if (parts[4] === "use") await accounts.go(id, o, parts[3], first, await state(), put);
      else if (parts[4] === "remove") await accounts.remove(id, o, parts[3]);
      else throw new UiError(404, L("אין כאן דבר כזה", "Nothing like that here"));
    } catch (e) { const say = ACCOUNT_SAYS[e.code]; throw say && !(e instanceof UiError) ? new UiError(e.status, say(), e.code) : e; }
    return { accounts: ((await accounts.list({ [id]: o })) || {})[id] || null };
  }
  async function setKey(id, body) {
    const o = Object.hasOwn(OFFERS, id) ? OFFERS[id] : null;
    if (!o) throw new UiError(404, L("אין ספק כזה", "No such provider"));
    const key = keyIn(body);
    try { await (vaultSet || vaultWrite)(o.connection, key); accounts?.fresh(o); }      // the quick opening here reads the new one too
    catch (e) { throw e instanceof UiError ? e : new UiError(502, keyRefused()); }
    try { await rpc("credentials/set", { ref: o.ref, value: `${VAULT_POINTER}${o.connection}` }); refusals?.forgive(id, o.group); }
    catch { throw new UiError(502, L(`המפתח נשמר בסודות של הלשכה, אבל ${o.name} עוד לא הופנה אליו. אפשר לנסות שוב.`, `The key is saved in the office's secrets, but ${o.name} does not point to it yet. You can try again.`)); }
    let v = null;
    try { const d = await rpc("credentials/describe", { refs: [o.ref] }); v = ((d && (d.views || d)) || {})[o.ref] || null; }
    catch { v = null; }
    const said = !!v && typeof v.configured === "boolean";
    return { id, connection: o.connection, configured: said ? v.configured : null,
             vault: said ? String(v.source || "").startsWith("office-vault:") : null };
  }

  // A window of the last `limit` events (fast, what a poll needs), or the WHOLE conversation (`ALL`): the
  // owner must be able to read a conversation from its first message (EXU-64 07:48). `more` says whether
  // earlier events exist beyond the window.
  async function messages(id, limit, hint, fresh = false) {
    if (engineOf(id) === "claude") {
      // what is happening to a message handed over in the background, said with the conversation
      let s = sending.get(id);
      let f = failedSend.get(id), real = realOf(id), starting = false, place = 0;
      const known = !!s;                                 // this door's own record of a message it handed over
      // A message the app's line holds: the app's summary says whether it still waits (`line`, the waiting ids), or
      // the line gave it up and why (`line_failed`, by id: never another sender's); otherwise the line sent it. A
      // conversation the app no longer has: not sent. Not answering: still on its way.
      if (s && s.queued && !id.startsWith("pending-")) {
        let gone = false;
        const said = await viaApp(id, hint, (app) => claude(app, "GET", `/v1/sessions/${encodeURIComponent(id)}`))
          .catch((e) => { if (e instanceof UiError && e.status === 404) gone = true; return null; });
        const waits = said && typeof said === "object" &&
          (s.qid && Array.isArray(said.line) ? said.line.includes(s.qid) : Number(said.queue) > 0);
        s.gone = gone ? (s.gone || 0) + 1 : 0;          // a 404 twice running: one alone may be a record mid-write
        if (s.gone >= 2 || (said && typeof said === "object" && !waits)) {
          const lf = said && s.qid && Array.isArray(said.line_failed) ? said.line_failed.find((x) => x && x.qid === s.qid) : null;
          sending.delete(id);
          if (s.gone >= 2) { f = failure({ code: "no-session" }, s.text); failedSend.set(id, f); }
          else if (lf && typeof lf.code === "string") { f = failure({ code: lf.code }, s.text); failedSend.set(id, f); }
          s = undefined;
          carryOn(id);                                // the message the door holds behind it, now (msg 8572)
        } else if (waits) {                             // its place in the whole line, now
          const i = s.qid && Array.isArray(said.line) ? said.line.indexOf(s.qid) : -1;
          const at = i >= 0 && Array.isArray(said.line_places) ? Number(said.line_places[i]) : Number(said.line_place);
          if (at > 0) s.place = at;
        }
        if (s) place = s.place || 0;
      }
      // A start that may have been delivered (not confirmed, no answer) can still turn out to have made its session: the
      // app adopts the session that appears with the start's words (bina-claude, msg 2177 — this screen said «לא ידוע אם
      // נשלח» for hours over a «היי» that had been answered). So such a promise is asked again, at most every 20 s, for
      // the day the app keeps it; once it names a session, the conversation moves there and the warning goes.
      if (id.startsWith("pending-") && f && f.maybe && !real && Date.now() - (f.at || 0) < 86400000 &&
          Date.now() - (f.askedAt || f.at || 0) > (Number(process.env.BINA_DS_LATE_ASK_MS) || 20000)) {   // tests: short
        f.askedAt = Date.now();
        let via = null;
        const said = await viaApp(id, hint, (app) => { via = app; return claude(app, "GET", `/v1/sessions/${encodeURIComponent(id)}`); })
          .catch(() => null);
        if (said && typeof said.id === "string" && said.id !== id && ID.test(said.id)) {
          resolve(id, said.id, (via || appOf(id, hint)).id);
          real = said.id;
          failedSend.delete(id);
          f = undefined;
        }
      }
      // A promise this door does not know (the door restarted, a deploy) — or one whose first message waits in the
      // app's line — is asked of the app: started (under its id), being started, refused (why), or never asked.
      if (id.startsWith("pending-") && !f && !real && (!s || s.queued)) {
        let via = null, gone = false;
        const said = await viaApp(id, hint, (app) => { via = app; return claude(app, "GET", `/v1/sessions/${encodeURIComponent(id)}`); })
          .catch((e) => { if (e instanceof UiError && e.status === 404) gone = true; return null; });
        if (said || gone) unreached.delete(id);          // it answered: only an unbroken five minutes of silence counts
        const waited = Date.now() - (unreached.get(id) || Date.now());
        const words = (s && s.text) || "";               // known when this door handed it over
        if (said && typeof said.id === "string" && said.id !== id && ID.test(said.id)) { resolve(id, said.id, (via || appOf(id, hint)).id); real = said.id; }
        // no app keeps this promise any more (it restarted, or a day went by): its start may have sent before it forgot
        else if (gone) {
          f = { at: Date.now(), text: words, code: "no-session", maybe: true,
                error: L("יישום קלוד כבר לא מכיר את השיחה הזאת — ייתכן שההודעה נשלחה לפני כן. בדקו ברשימה.",
                         "The Claude app no longer knows this conversation — the message may have been sent before. Check the list.") };
          failedSend.set(id, f);
        }
        // the app cannot be asked right now (a deploy): still on its way, asked again next read — for five minutes
        else if ((!said && waited < 300000) || (said && said.starting)) {
          starting = true;
          if (said && said.queued) place = Number(said.queue) || 0;   // waiting in the app's line: its place
          if (!said && !unreached.has(id)) unreached.set(id, Date.now());
        }
        else if (!said) { f = { at: Date.now(), text: words, code: "unknown", maybe: true, error: CLAUDE_SAYS.unknown }; failedSend.set(id, f); unreached.delete(id); }
        // opened a moment ago for what is still on its way into it (a recording being heard): nothing was lost
        else if (said.blank && !said.failed && held.has(id)) { /* it waits for its first words */ }
        else {
          // what the app says is kept (the list then carries the row, and every later read says the same)
          const code = typeof said.failed === "string" ? said.failed : (said.blank ? "never-started" : "unknown");
          f = { at: Date.now(), text: words, code,
                error: code === "never-started" ? `${L("ההודעה לא הגיעה ליישום קלוד.", "The message did not reach the Claude app.")} ${sentNothing()}` : (saysFor(code, said.refused) || CLAUDE_SAYS.unknown),
                ...(code === "never-started" || UNSENT.has(code) ? {} : { maybe: true }) };
          failedSend.set(id, f);
        }
        if (s && (real || f)) { sending.delete(id); s = undefined; carryOn(id); }   // the line started it, or it will not go
      }
      // a message the door holds behind one on its way (msg 8572): its number, said so the screen can say «בתור»
      const behind = (waiting.get(id) || []).length;
      // `queued`: its place in the Claude app's line, while it waits there (the screen says «בתור» instead of «מעבירים»)
      const told = { ...(s || starting ? { sending: true } : {}), ...((s || starting) && place > 0 ? { queued: place } : {}),
                     ...(behind > 0 ? { behind } : {}),
                     ...(f ? { failed: { error: f.error, text: f.text, at: f.at, ...(f.code ? { code: f.code } : {}), ...(f.maybe ? { maybe: true } : {}) } } : {}),
                     ...(real ? { resolved: real } : {}) };
      // a conversation not started yet has nothing to read in the app: what is happening to it is the answer
      if (id.startsWith("pending-") && !real) return { id, engine: "claude", app: (s && s.app) || appOf(id, hint).id, events: [], more: false, ...told };
      const read = real || id;
      let r;
      try {
        const ask = () => viaApp(read, hint, async (app) => {
          if (limit < ALL) return { ...await tailOf(app, read, limit), id };
          // the door's parser keeps a conversation's last 3,000 events (bina-claude's KEEP): say so when reached
          const events = await claudeAll(app, read);
          return { id, engine: "claude", app: app.id, events, more: false, capped: events.length >= 2990 };
        });
        // a message on its way is followed by the app's own word only; the whole conversation is the app's to give
        r = limit >= ALL || s || starting ? await ask() : await kept.read(read, ask, { fresh, limit });
        if (r.kept) { delete r.line; delete r.places; Object.assign(r, { id, events: r.events.slice(-limit) }); }
      } catch (e) {
        // the app could not be read, but what happened to the message handed over is known: that is the answer
        // (without `events`, so the screen keeps what it shows)
        if (s || f || real) return { id, engine: "claude", ...told };
        throw e;
      }
      // A message of this conversation waits in the app's line though this door holds no record of it (it restarted,
      // or another door or the CLI sent it): still «on its way», and its place — the app says so with every read.
      // (When this door's own message has just gone, another sender's waiting one is not said as this one's.)
      const { line, places, ...read_ } = r;
      if (!known && !told.sending && !f && Array.isArray(line) && line.length) {
        const at = Array.isArray(places) ? Number(places[0]) : 0;
        Object.assign(told, { sending: true, ...(at > 0 ? { queued: at } : {}) });
      }
      return { ...read_, ...told };
    }
    const events = await snapshotEvents(id, limit);
    keepGiven(id, events);
    return { id, engine: "azaria", events, more: limit < ALL && events.length >= limit };
  }

  // where each file he handed over is, by the event that said so: known from the last read, and asked once more when not
  const givenAt = new Map();
  function keepGiven(id, events) {
    for (const e of events) if (e.type === "given") e.files.forEach((f, n) => givenAt.set(`${id}/${e.seq}/${n}`, f.path));
    while (givenAt.size > 2000) givenAt.delete(givenAt.keys().next().value);
  }
  async function givenPath(id, seq, n) {
    const key = `${id}/${Number(seq)}/${Number(n)}`;
    if (!givenAt.has(key)) keepGiven(id, await snapshotEvents(id, ALL).catch(() => []));
    return givenAt.get(key) || null;
  }

  // One message to Azaria: its text, the files attached to it (by the receipts their upload gave), and the
  // person's own time zone. rc.3's prompt parts: text · {file, receiptId} (an image's receipt enters as the image).
  // `mode` (DGO-3502): "queue" waits in the harness inbox for the next turn; "steer" puts the message into the
  // RUNNING turn's next step, so the agent reads it now — the harness's own `agent.steer`.
  // `rid`: the name the screen gave this message — it comes back on the waiting message and on the event of its reading.
  const ridOf = (b) => (typeof b.rid === "string" && /^[\w-]{16,64}$/.test(b.rid) ? b.rid : null);
  async function promptAzaria(id, text, receipts, tz, mode = "queue", rid = null) {
    const content = [];
    if (text) content.push({ type: "text", text });
    for (const r of receipts) content.push({ type: "file", receiptId: r });
    if (!content.length) throw new UiError(400, L("ההודעה ריקה", "The message is empty"));
    try {
      await rpc("session/prompt", { request: { requestId: rid || randomUUID(), sessionId: id, mode: mode === "steer" ? "steer" : "queue", content, ...(tz ? { clientTimeZone: tz } : {}) } });
    } catch (e) { throw noEyes(e) || e; }
  }
  // A picture on a model that takes none (DGO-3651): the harness refuses the prompt at its admission — `session/attachment-invalid`,
  // «Model "<id>" does not support image input.» (dsh-api-session-controller; with plugins/image-reader, only when the same
  // provider has no model that sees). Said as that, in his words and with the model's name, instead of «could not do that».
  function noEyes(e) {
    const m = e && e.code === "session/attachment-invalid" && /Model "([^"]+)" does not support image input/i.exec(String(e.message || ""));
    if (!m) return null;
    return new UiError(400, L(`המודל ${m[1]} לא רואה תמונות, ולכן ההודעה לא נשלחה. אפשר לבחור מודל שרואה תמונות ולשלוח שוב, או לשלוח בלי התמונה.`,
                              `The model ${m[1]} cannot see pictures, so the message was not sent. Pick a model that sees pictures and send again, or send it without the picture.`), "no-image-input");
  }
  const receiptsOf = (b) => (Array.isArray(b.receipts) ? b.receipts.filter((r) => typeof r === "string" && r).slice(0, 20) : []);
  const tzOf = (b) => (typeof b.tz === "string" && /^[A-Za-z_]+(\/[A-Za-z0-9_+-]+)*$/.test(b.tz) ? b.tz : null);

  // A CONVERSATION THAT GOES ON WITH ANOTHER ENGINE (DGO-4344; the owner: «להחליף ספק באמצע סשן קיים»). A model of the same
  // engine is switched in place (switchModel). Between Azaria's harness and a Claude app, or two Claude apps, no engine
  // can take over another's conversation: the next message opens a new one there (`from`: the one it goes on from), and
  // what was said comes with it — a note under his words, which the screen folds (app.js CARRIED). As much of its end as
  // the engine's one message takes (the Claude app: toAzaria's limit), and the command that reads the rest.
  const CARRIED = /\s*<previous-conversation\b[\s\S]*?<\/previous-conversation>/g;
  async function withPrevious(text, b, toClaude) {
    if (typeof b.from !== "string" || !ID.test(b.from) || text.startsWith("/")) return text;
    const hint = typeof b.from_app === "string" ? b.from_app : null;
    const r = await messages(b.from, 200, hint).catch(() => null), id = r?.resolved || b.from;
    const its = engineOf(id) === "claude" ? appOf(id, hint) : null, log = `./dgo azaria ${its ? (its.far ? `--office ${its.office} ` : `--app ${its.id} `) : ""}log ${id}`;
    const open = `<previous-conversation id="${id}">`, close = "</previous-conversation>";
    const head = L(`השיחה הזאת ממשיכה שיחה קודמת, שעברה עכשיו למודל אחר. ממשיכים מאותה נקודה. כך היא הסתיימה (השיחה המלאה: ${log}):`,
                   `This conversation goes on from an earlier one, which has just moved to another model. Go on from the same point. Its end (the whole of it: ${log}):`);
    let chars = (toClaude ? 7600 - text.length : 24000) - open.length - head.length - close.length, lines = toClaude ? 90 - text.split("\n").length : 400;
    const said = [];
    if (chars < 0 || lines < 6) return text;                         // no room beside his own words: they go alone
    for (const e of [...(r?.events || [])].reverse()) {
      if ((e.type !== "user" && e.type !== "assistant") || (e.source && e.source !== "user") || !e.text || /^\s*</.test(e.text)) continue;
      const line = `${e.type === "user" ? L("האדם", "The person") : L("עזריה", "Azaria")}: ${e.text.replace(CARRIED, "").replace(/\s+/g, " ").trim().slice(0, 1500)}`;
      if ((chars -= line.length + 1) < 0 || (lines -= 1) < 0) break;
      said.unshift(line);
    }
    return `${text}\n\n${open}\n${head}\n${said.join("\n")}\n${close}`;
  }

  async function create(b) {
    const text = typeof b.text === "string" ? b.text.trim() : "";
    if (b.engine === "claude") {
      if (!text && !b.hold) throw new UiError(400, L("ההודעה ריקה", "The message is empty"));
      // the Claude app it runs in: the one chosen (by its id, only one of this office's), else the first
      const apps = appsNow();
      let app = typeof b.app === "string" && b.app ? apps.find((a) => a.id === b.app) || (scale && scale.is(b.app) ? apps[0] : null) : apps[0];
      if (!app) throw new UiError(404, L("יישום קלוד הזה לא נמצא בלשכה.", "This Claude app is not in this DGO."));
      // the conversation opens AT ONCE: the app gives a promise of one (`pending-…`) in milliseconds, and its first
      // message — which drives the app's own screen — starts it in the background, under the same id
      // (asking for a promise sends nothing: if the app does not answer, it is «not answering», never «not known»).
      // The model, effort and mode chosen for it go with the promise: the app's composer is set to them before the
      // first message goes (DGO-2575). `hold`: the files come first, then the message (send below).
      // …in the Azaria of another computer of the herd when this one is full (scale.mjs). Not one that goes on from a
      // conversation here (its log is here), nor one whose files come first, nor one on an instance's own account. A far
      // door that does not give the promise was sent nothing: the conversation opens here
      const to = scale && !app.key && !b.from && !b.hold ? await scale.place(app, { model: claudeSettingsOf(b).model || "" }) : null;
      const there = to && await claude(to, "POST", "/v1/sessions", { ...claudeSettingsOf(b), engine: "claude" }, 15000).catch(() => null);
      if (there && ID.test(String(there.id || "")) && engineOf(there.id) === "claude") app = to;
      const r = app.far ? there : await claude(app, "POST", "/v1/sessions", claudeSettingsOf(b), 15000).catch(() => { throw new UiError(502, CLAUDE_SAYS["no-app"], "no-app"); });
      const pid = typeof r?.id === "string" ? r.id : "";
      if (!ID.test(pid)) throw new UiError(502, `${L("יישום קלוד לא פתח שיחה.", "The Claude app did not open a conversation.")} ${sentNothing()}`);
      owner.set(pid, app.id);
      if (app.far) scale.own(pid, app.id);
      if (b.hold) { held.set(pid, Date.now()); return { id: pid, engine: "claude", app: app.id, held: true }; }
      inBackground(app, pid, text, async () => claude(app, "POST", `/v1/sessions/${encodeURIComponent(pid)}/messages`, { text: toAzaria(await withPrevious(text, b, true)), lane: OWNER }));
      return { id: pid, engine: "claude", app: app.id, pending: true, ...(app.far ? { computer: app.name } : {}) };
    }
    // `hold`: open the conversation without a message yet — its files are uploaded to it first
    if (!text && !b.hold) throw new UiError(400, L("ההודעה ריקה", "The message is empty"));
    const created = await rpc("session/create", { request: { cwd: office, ...(b.preset ? { agentPreset: String(b.preset) } : {}) } });
    const id = created.sessionId;
    // A model chosen for this conversation (the picker's choice, or a fallback from a default without a key).
    if (b.model && b.model.provider && b.model.model) {
      // refused (the harness's settings busy, a model it does not have): the conversation just opened is archived again,
      // never left in the list blank, and the error goes back to the screen with nothing sent
      try { await selectFor(id, { provider: String(b.model.provider), model: String(b.model.model), ...(b.model.effort ? { effort: String(b.model.effort) } : {}) }); }
      catch (e) { await rpc("workspace/archiveSession", { request: { sessionId: id } }).catch(() => {}); throw e; }
    }
    if (text) await promptAzaria(id, await withPrevious(text, b, false), [], tzOf(b));
    refreshList(true);
    return { id, engine: "azaria" };
  }

  async function send(id, b) {
    const text = typeof b.text === "string" ? b.text.trim() : "";
    const receipts = receiptsOf(b);
    if (engineOf(id) === "claude") {
      const now = b.mode === "steer";
      if (now && appOf(realOf(id) || id, typeof b.app === "string" ? b.app : null)?.kind === "desktop") throw new UiError(400, L("הפרעה היא רק בשיחה של עזריה — בקלוד אפשר להוסיף לתור ולעצור.", "Steering is only for Azaria's conversation — in Claude, queue or stop."));
      if (!text && !receipts.length) throw new UiError(400, L("ההודעה ריקה", "The message is empty"));
      // accepted at once; handed to the app in the background (its read-back says how it went). Its files were taken
      // by the app's door already (upload below) and lie beside the app: the message names them (withFiles)
      const hint = typeof b.app === "string" ? b.app : null, target = realOf(id) || id, tgt = realOf(target) || target;
      // the message on its way is not a reason to refuse another (the owner, msg 8572: «תמיד צריך לאפשר לי… אין שום
      // הגבלה על התור»): it waits in the door's line behind it and goes when it is in
      // (what the conversation is called is asked when the message actually goes: a queued one may have started meanwhile)
      inBackground(appOf(target, hint), target, text || receipts.map((r) => r.split("/").pop()).join(", "),
        async () => {
          const t = realOf(id) || realOf(target) || target;
          const words = t.startsWith("pending-") ? toAzaria(await withPrevious(withFiles(text, receipts), b, true)) : withFiles(text, receipts);
          return viaApp(t, hint, (app) => claude(app, "POST", `/v1/sessions/${encodeURIComponent(t)}/messages`,
            { text: words, lane: OWNER, ...(ridOf(b) ? { rid: ridOf(b) } : {}), ...(now ? { steer: true } : {}) }));
        });
      const q = (waiting.get(target) || waiting.get(tgt) || []).length;
      return { accepted: true, id: target, background: true, ...(q ? { queue: q } : {}) };
    } else {
      await promptAzaria(id, await withPrevious(text, b, false), receipts, tzOf(b), b.mode === "steer" ? "steer" : "queue", ridOf(b));
      refreshList(true);
      return { accepted: true, id, mode: b.mode === "steer" ? "steer" : "queue" };
    }
    return { accepted: true, id };
  }

  // The queue sent on when nothing runs. A run that was stopped, or that failed, leaves what waited where it is, and the
  // harness starts again only for a NEW message (read in 0.2.2-rc.3, seen on a throwaway of it: two messages waited after
  // a stop until a third came — DGO-3521). So one is sent, and taken back out at once: the run it starts takes the queue's
  // first message, then the next, in their order. Its words harm nothing should she read them after all.
  async function goOn(id, itemId) {
    const there = waitingIn(id);
    if (!there.some((q) => q.id === itemId)) throw new UiError(409, L("ההודעה הזאת כבר לא בתור.", "That message is no longer in the queue."));
    const rid = randomUUID();
    await promptAzaria(id, L("להמשיך עם ההודעות שממתינות.", "Go on with the waiting messages."), [], null, "queue", rid);
    const out = (async () => {
      for (let i = 0; i < 600; i += 1) {
        const mine = waitingIn(id).find((q) => q.rpcId === rid);
        if (mine) {
          await rpc("session/updateQueue", { request: { sessionId: id, itemId: mine.id, action: { kind: "remove" } } })
            .catch((e) => { if (!/queue-item-not-found/.test(String(e?.code || ""))) console.error(`azaria: ${id} — the message that woke the queue stayed in it (${e.message})`); });
          return;
        }
        await new Promise((r) => setTimeout(r, i < 60 ? 50 : 200));
      }
    })();
    await Promise.race([out, new Promise((r) => { setTimeout(r, 3000).unref?.(); })]);   // (a slow engine: looked for on, behind the answer)
    refreshList(true);
    return { accepted: true, id, item_id: itemId, action: "go" };
  }

  // One message already waiting in Azaria's queue (DGO-3502): send it into the running turn now («steer» — the
  // harness's own queue action), or take it out of the queue. The screen's queue dock, beside the composer.
  async function queueAction(id, itemId, b) {
    const kind = typeof b.action === "string" ? b.action : "";
    if (typeof itemId !== "string" || !itemId || !["steer", "remove", "go"].includes(kind)) throw new UiError(400, L("בקשה לא תקינה", "An invalid request"));
    if (engineOf(id) === "claude") {
      const t = realOf(id) || id, hint = typeof b.app === "string" ? b.app : null;
      if (appOf(t, hint)?.kind === "desktop") throw new UiError(501, AZARIA_ONLY());
      try { await viaApp(t, hint, (app) => claude(app, "POST", `/v1/sessions/${encodeURIComponent(t)}/queue/${encodeURIComponent(itemId)}`, { action: kind })); }
      catch (e) {
        if (e.code === "not-waiting") throw new UiError(409, L("ההודעה הזאת כבר לא בתור.", "That message is no longer in the queue."));
        if (e.code === "steer-unavailable") throw new UiError(409, L("אי אפשר להפריע כרגע, כי שום דבר לא רץ. ההודעה תיכנס בתורה.", "Cannot interrupt now: nothing is running. The message will go in its turn."));
        throw e;
      }
      refreshList(true);
      return { accepted: true, id, item_id: itemId, action: kind };
    }
    if (kind === "go") return goOn(id, itemId);
    try {
      await rpc("session/updateQueue", { request: { sessionId: id, itemId, action: { kind } } });
    } catch (e) {
      const code = String((e && e.code) || "");
      if (/queue-item-not-found/.test(code)) throw new UiError(409, L("ההודעה הזאת כבר לא בתור.", "That message is no longer in the queue."));
      if (/steer-unavailable/.test(code)) throw new UiError(409, L("אי אפשר להפריע כרגע — עזריה כבר לא באמצע צעד. היא תגיע בתורה.", "Cannot steer now — Azaria is no longer mid-step. It will go in its turn."));
      throw e;
    }
    refreshList(true);
    return { accepted: true, id, item_id: itemId, action: kind };
  }

  // A failed turn continued as it was (the harness's conversationContinuation): an empty prompt resumes it.
  async function retry(id) {
    if (engineOf(id) === "claude") throw new UiError(501, AZARIA_ONLY());
    await rpc("session/prompt", { request: { requestId: randomUUID(), sessionId: id, mode: "queue", content: [] } });
    refreshList(true);
    return { accepted: true, id };
  }

  // A sent message, edited: the conversation is forked just before it (the original stays as it was), and the
  // new words go to the fork — the Claude apps' edit-and-branch.
  async function edit(id, b) {
    if (engineOf(id) === "claude") throw new UiError(501, AZARIA_ONLY());
    const seq = Math.floor(Number(b.seq)), text = typeof b.text === "string" ? b.text.trim() : "";
    if (!(seq > 0) || !text) throw new UiError(400, L("בקשה לא תקינה", "An invalid request"));
    // the message's pictures and files go on with it (DGO-3651): read from the store before anything opens, so one that is
    // gone refuses the edit and never drops out of it unsaid
    const kept = [];
    for (const f of (Array.isArray(b.files) ? b.files : []).slice(0, 20)) {
      const bytes = f && /^[a-f0-9]{64}$/.test(f.id || "") ? await storedBytes(f.id) || await storedFile(f.id) : null;
      if (!bytes) throw new UiError(410, L("קובץ שצורף להודעה כבר לא שמור כאן, ולכן אי אפשר לערוך אותה.", "A file of this message is no longer kept here, so it cannot be edited."));
      kept.push({ name: plainName(String(f.name || "file").slice(0, 180)), type: pictureType(bytes) || "", bytes });
    }
    const v = await rpc("session/fork", { request: { sessionId: id, atSeq: seq - 1 } });
    const fork = v?.sessionId || v;
    if (typeof fork !== "string") throw new UiError(502, L("עזריה לא הצליח לפתוח את הגרסה החדשה של השיחה.", "Azaria could not open the new version of the conversation."));
    const receipts = [];
    for (const f of kept) receipts.push((await upload(fork, f.name, f.type, f.bytes)).receipt);
    await promptAzaria(fork, text, receipts, tzOf(b));
    refreshList(true);
    return { id: fork, engine: "azaria", forked_from: id };
  }

  // The answer to what Azaria asked (ask_user_question): one item per question, by its id.
  async function answer(id, b) {
    if (engineOf(id) === "claude") {
      // a Claude conversation's question, answered by one of its options (DGO-3597): its door picks it on the app's
      // card, as a person would. An approval is never answered from here — the door refuses one
      const option = typeof b.option === "string" ? b.option.trim() : "";
      if (!option) throw new UiError(400, L("לא נבחרה תשובה", "No answer was chosen"));
      const t = realOf(id) || id;
      const r = await viaApp(t, typeof b.app === "string" ? b.app : null,
                             (app) => claude(app, "POST", `/v1/sessions/${encodeURIComponent(t)}/answer`, { option })).catch((e) => {
        if (e instanceof UiError && ANSWER_SAYS[e.code]) throw new UiError(e.status === 504 ? 504 : 409, ANSWER_SAYS[e.code], e.code);
        throw e;
      });
      refreshList(true);
      return { accepted: true, id, option: (r && r.option) || option };
    }
    const callId = typeof b.call_id === "string" ? b.call_id : "";
    const answers = Array.isArray(b.answers) ? b.answers.map((a) => ({ id: String(a.id), selected: Array.isArray(a.selected) ? a.selected.map(String) : [],
      ...(typeof a.custom === "string" && a.custom.trim() ? { custom: a.custom.trim() } : {}) })) : [];
    if (!callId || !answers.length) throw new UiError(400, L("לא נבחרה תשובה", "No answer was chosen"));
    // `agentId` is the parameter's wire name (dsh-user-questions typert.host.js: name `agent`, wire `agentId`), as on
    // every other agent-scoped call here; `agent` was refused by the strict schema — never seen while the tool ran
    // legacy and no question ever reached this screen (DGO-4371)
    const ok = await rpc("userQuestions/answer", { agentId: id, callId, answer: { answers } });
    if (ok === false) throw new UiError(409, L("עזריה עוד מחכה לתשובה במסך אחר, או שהשאלה כבר נסגרה. נסו שוב בעוד רגע.", "Azaria is still waiting for an answer on another screen, or the question was already closed. Try again in a moment."));
    refreshList(true);
    return { accepted: true, id };
  }

  // the body of an upload, up to its limit
  async function bodyOf(req) {
    const parts = [];
    let size = 0;
    for await (const chunk of req) { size += chunk.length; if (size > MAX_UPLOAD) throw new UiError(413, L("הקובץ גדול מדי (עד 25MB).", "The file is too large (up to 25MB).")); parts.push(chunk); }
    if (!size) throw new UiError(400, L("הקובץ ריק", "The file is empty"));
    return Buffer.concat(parts);
  }

  // A file the person attached, uploaded to Azaria's conversation before the message that carries it.
  async function uploadFile(req, id, q) {
    const name = String(q.get("name") || "file").slice(0, 180).replace(/[\\/\0]/g, "_");
    const mediaType = /^[a-z]+\/[a-z0-9.+-]+$/i.test(q.get("type") || "") ? q.get("type") : "";
    return keepFile(id, name, mediaType, await bodyOf(req), q.get("app"));
  }
  async function keepFile(id, name, mediaType, bytes, app) {
    if (engineOf(id) === "claude") {
      // a file for a Claude conversation is kept by its app's door, beside the app, until the message that carries it
      // attaches it with the app's own «add files» (DGO-2575); its receipt is the door's
      const target = realOf(id) || id;
      const r = await viaApp(target, app || null, (one) => claude(one, "POST", `/v1/sessions/${encodeURIComponent(target)}/upload?${new URLSearchParams({ name: plainName(name) })}`, bytes, 60000));
      if (!r || typeof r.receipt !== "string") throw new UiError(502, L("יישום קלוד לא קיבל את הקובץ.", "The Claude app did not take the file."));
      await keepClaudePicture(r.receipt, bytes);
      return { receipt: r.receipt, name };
    }
    return upload(id, name, mediaType, bytes);
  }

  // A recording from the bubble on the phone's home (DGO-3816; hear.mjs): heard here, and sent into its conversation.
  // (an error's own words reach him only where they were written for him: a UiError's)
  const forPerson = (p) => Promise.resolve(p).catch((e) => { throw e instanceof UiError ? Object.assign(e, { said: e.message }) : e; });
  const hear = createHear({
    url: (process.env.SPEECH_URL || "http://hear:8987").replace(/\/+$/, ""), language: process.env.VOICE_LANGUAGE || "he",
    spoke: process.env.DSH_HOME ? path.join(process.env.DSH_HOME, "spoke.json") : "",
    send: (id, b) => forPerson(send(id, b)),
    upload: async (id, name, type, bytes, app) => (await forPerson(keepFile(id, name, type, bytes, app))).receipt,
    words: { failed: L("עזריה לא ענה כרגע. אפשר לשלוח שוב.", "Azaria did not answer just now. You can send it again."),
             mark: (video) => (video ? "🎥" : "🎤"),
             unheard: (video) => (video ? L("סרטון. הדיבור שבו לא תומלל.", "A video. Its speech was not transcribed.")
                                        : L("הקלטה קולית. היא לא תומללה, והיא מצורפת כקובץ.", "A voice recording. It was not transcribed, and is attached as a file.")) },
  });
  const aloud = createSpeak({ url: voiceUrl() });       // …and his answer, spoken (speak.mjs, DGO-4822)
  // Is what he said, or wrote, one plain thing for the phone to do (acts.mjs)? The bar on the phone does it itself.
  async function actAsked(req, q) {
    if (/^application\/json\b/i.test(headerOf(req, "content-type"))) {
      const text = String((await readJson(req)).text || "").slice(0, 500);
      return { text, act: await hear.meant(text) };
    }
    return hear.act(await bodyOf(req), /^audio\/[a-z0-9.+-]+$/i.test(q.get("type") || "") ? q.get("type") : "audio/webm", q.get("words") === "1");
  }
  async function voice(req, id, q) {
    const bytes = await bodyOf(req);
    const type = /^audio\/[a-z0-9.+-]+$/i.test(q.get("type") || "") ? q.get("type") : "audio/webm";
    const rid = ridOf({ rid: q.get("rid") });
    if (!rid) throw new UiError(400, L("בקשה לא תקינה", "An invalid request"));
    return hear.take(id, bytes, { rid, type, receipts: receiptsOf({ receipts: q.getAll("receipt") }), tz: tzOf({ tz: q.get("tz") }),
                                  app: q.get("app"), video: q.get("video") === "1", from: q.get("from"), from_app: q.get("from_app") });
  }

  // A conversation's own name, and putting it away (the harness archives; it has no delete) or back. These are
  // the harness's: a Claude conversation is renamed and archived in the official app itself.
  const AZARIA_ONLY = () => L("את זה עושים לשיחת קלוד ביישום הרשמי.", "For a Claude conversation, that is done in the official app.");
  async function rename(id, b) {
    if (engineOf(id) === "claude") throw new UiError(501, AZARIA_ONLY());
    const title = typeof b.title === "string" ? b.title.trim().slice(0, 120) : "";
    if (!title) throw new UiError(400, L("השם ריק", "The name is empty"));
    await rpc("session/rename", { request: { sessionId: id, title } });
    if (titles) titles.own(id, title);
    refreshList(true);
    return { id, title };
  }
  async function shelve(id, on) {
    if (engineOf(id) === "claude") throw new UiError(501, AZARIA_ONLY());
    const r = on
      ? await rpc("workspace/archiveSession", { request: { sessionId: id, stopActivity: true } })
      : await rpc("workspace/unarchiveSession", { request: { sessionId: id } });
    if (Array.isArray(r?.archivedSessionIds)) setArchived(r.archivedSessionIds);
    return { id, archived: on };
  }
  // The tool servers of the settings screen (mcp.mjs, DGO-4610): its refusals, in words
  const MCP_SAYS = {
    "mcp/address": () => L("זו לא כתובת של שרת. כותבים כתובת מלאה שמתחילה ב־https.", "That is not a server's address. Write a full address that starts with https."),
    "mcp/key": () => L("זה לא נראה כמו מפתח: מדביקים את המפתח עצמו, בשורה אחת.", "That does not look like a key: paste the key itself, on one line."),
    "mcp/there": () => L("השרת הזה כבר מחובר.", "This server is already connected."),
    "mcp/none": () => L("אין שרת כזה.", "No such server."),
    "mcp/silent": () => L("אין בכתובת הזאת שרת כלים שעונה, ולכן לא נוסף דבר.", "No tool server answers at this address, so nothing was added."),
    "mcp/refused": () => L("השרת לא קיבל את המפתח, ולכן לא נוסף דבר.", "The server refused the key, so nothing was added."),
    "mcp/no-signin": () => L("השרת לא פתח כניסה. אפשר לנסות שוב, או להסיר ולחבר עם מפתח.", "The server opened no sign-in. Try again, or remove it and connect with a key."),
    "mcp/denied": () => L("הכניסה לא אושרה בשירות. אפשר לנסות שוב מההגדרות של עזריה.", "The sign-in was not approved at the service. You can try again from Azaria's settings."),
    "mcp/no-state": () => L("הכניסה הזאת כבר לא בתוקף. מתחילים אותה שוב מההגדרות של עזריה.", "This sign-in is no longer valid. Start it again from Azaria's settings."),
    "mcp/unread": () => L("לא ניתן לקרוא את רשימת השרתים, ולכן לא שונה דבר.", "The list of servers could not be read, so nothing changed."),
  };
  const said = async (work) => { try { return await work(); } catch (e) { const say = MCP_SAYS[e.code] || (e instanceof UiError ? null : ACCOUNT_SAYS[e.code]); throw say ? new UiError(e.status || 502, say(), e.code) : e; } };
  async function tools(req, parts) {
    if (req.method === "GET" && parts.length === 1) return said(() => mcp.view());
    const b = req.method === "POST" ? await readJson(req) : null, name = String(parts[1] || "");
    if (b && parts.length === 1) return said(() => mcp.add(b));
    if (b && parts.length === 3 && parts[2] === "turn" && typeof b.on === "boolean") return said(() => mcp.turn(name, b.on));
    if (b && parts.length === 3 && parts[2] === "remove") return said(() => mcp.remove(name));
    if (b && parts.length === 3 && parts[2] === "signin") {
      // where the server sends them back: this very screen's own address, never one a page made up. Through another DGO's
      // console the link writes this app's own name into Origin, and the address the person sees is what the edge forwards
      let back; try { back = new URL(String(b.back || "")); } catch { back = null; }
      const seen = `${headerOf(req, "x-forwarded-proto")}://${headerOf(req, "x-forwarded-host")}`;
      if (!back || ![headerOf(req, "origin"), seen].includes(back.origin) || !back.pathname.endsWith("/ui/mcp/back") || back.search || back.hash) throw new UiError(400, L("הכניסה נפתחת רק מהמסך של עזריה.", "A sign-in opens only from Azaria's screen."));
      return said(() => mcp.signin(name, back.href));
    }
    throw new UiError(404, L("אין כאן דבר כזה", "Nothing like that here"));
  }
  // the server's own page returns here, from another site: only the state it was given opens this door (mcp.back)
  async function signedIn(res, q) {
    let title, line, status = 200;
    try { const r = await said(() => mcp.back({ state: q.get("state") || "", code: q.get("code") || "", iss: q.get("iss") || "", error: q.get("error") || "" }));
      title = L("הכניסה הושלמה", "Signed in"); line = L(`${r.title} מחובר לעזריה. אפשר לסגור את הלשונית הזאת.`, `${r.title} is connected to Azaria. You can close this tab.`); }
    catch (e) { status = e.status || 502; title = L("הכניסה לא הושלמה", "Not signed in"); line = e instanceof UiError ? e.message : L("אפשר לנסות שוב מההגדרות של עזריה.", "You can try again from Azaria's settings."); }
    const text = (s) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`), he = L("he", "en") === "he";
    res.writeHead(status, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "referrer-policy": "no-referrer", "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'" });
    res.end(`<!doctype html><html lang="${he ? "he" : "en"}" dir="${he ? "rtl" : "ltr"}"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${text(title)}</title><body style="font:16px/1.5 system-ui;display:grid;place-content:center;min-height:90vh;margin:0;padding:20px;text-align:center"><h1 style="font-size:20px;margin:0">${text(title)}</h1><p>${text(line)}</p>`);
  }
  // Deleted for good, from the archive alone (DGO-4614): the door in server.mjs decides, here its refusal is said in words
  const NOT_DELETED = {
    "session/not-archived": () => L("מוחקים רק שיחה שכבר בארכיון. העבירו אותה לארכיון קודם.", "Only a conversation in the archive is deleted. Move it to the archive first."),
    "session/running": () => L("השיחה עוד עובדת. עצרו אותה ואז מחקו.", "It is still working. Stop it, then delete it."),
    "session/archive-unread": () => L("לא הצלחנו לקרוא את הארכיון, ולכן שום דבר לא נמחק. אפשר לנסות שוב.", "The archive could not be read, so nothing was deleted. You can try again."),
  };
  async function erase(id) {
    if (engineOf(id) === "claude" || !remove) throw new UiError(501, AZARIA_ONLY());
    try { return await remove(id); }
    catch (e) { const say = NOT_DELETED[e.code]; throw say ? new UiError(e.status || 409, say(), e.code) : e; }
  }
  // What each turn changed in files, one file's difference, and the undo (DGO-4612; changes.mjs)
  const HELD = {
    "changed-since": () => L("השתנה שוב אחרי התור הזה", "was changed again after this turn"),
    mixed: () => L("מישהו אחר כתב בו באותו זמן", "somebody else wrote to it at the same time"),
    "too-big": () => L("גדול מכדי לשמור ממנו עותק", "too large to keep a copy of"),
    "no-copy": () => L("העותק שלו כבר לא שמור", "its copy is no longer kept"),
  };
  // a Claude conversation's record is its app's own, asked of its door; the official desktop app keeps none
  const claudeRecord = (id) => {
    const t = realOf(id) || id, none = () => new UiError(501, L("השינויים בקבצים נשמרים לשיחות של עזריה ושל «קלוד קוד» בלבד.", "File changes are kept for conversations of Azaria and of Claude Code only."));
    if (appOf(t)?.kind === "desktop") throw none();
    const ask = async (method, rest, body) => {
      try { return await viaApp(t, null, (app) => claude(app, method, `/v1/sessions/${encodeURIComponent(t)}/${rest}`, body, 15000)); }
      catch (e) { throw e.code === "not-implemented" ? none() : e; }
    };
    return {
      turns: async () => (await ask("GET", "changes")).turns || [],
      diff: async (_, turn, file) => { const { tooBig, diff } = await ask("GET", `changes?${new URLSearchParams({ turn, file })}`); return { turn, file, tooBig, diff }; },
      undo: async (_, b) => {
        const r = await ask("POST", "undo", b);
        if (r.blocked) throw Object.assign(new Error("blocked"), { code: "undo/blocked", blocked: r.blocked });
        return { turn: r.turn, files: r.files };
      },
    };
  };
  const recordOf = (id) => {
    const c = engineOf(id) === "claude" ? claudeRecord(id) : changes();
    if (!c) throw new UiError(501, L("הרישום של השינויים בקבצים לא פועל כרגע.", "The record of file changes is not running right now."));
    return c;
  };
  async function changed(id, q) {
    const c = recordOf(id), file = q.get("file");
    if (!file) return { id, turns: await c.turns(id) };
    try { return { id, ...await c.diff(id, Number(q.get("turn")), file) }; }
    catch (e) { throw e.code === "changes/file" ? new UiError(404, L("התור הזה לא שינה את הקובץ הזה.", "This turn did not change that file."), e.code) : e; }
  }
  async function takeBack(id, b) {
    const c = recordOf(id);
    if (!Number.isSafeInteger(b.turn)) throw new UiError(400, L("לא נאמר איזה תור לבטל.", "Which turn to undo was not said."));
    try { return { id, ...await c.undo(id, { turn: b.turn, redo: b.redo === true }) }; }
    catch (e) {
      if (e.code === "undo/running") throw new UiError(409, L("השיחה עובדת עכשיו. עצרו אותה ואז נסו שוב.", "The conversation is at work. Stop it, then try again."), e.code);
      if (e.blocked) throw new UiError(409, `${L("שום קובץ לא שונה.", "No file was changed.")} ${e.blocked.map((x) => `${path.basename(x.file)}: ${(HELD[x.why] || (() => L("אי אפשר להחזיר אותו", "it cannot go back")))()}`).join(" · ")}`, e.code);
      throw e;
    }
  }
  // The goal that keeps a conversation working is held, or goes on, from its row (DGO-3934)
  async function goalAct(id, act) {
    if (engineOf(id) === "claude") throw new UiError(501, L("גול יש לשיחה של עזריה בלבד", "Only an Azaria conversation has a goal"));
    const g = await rpc("goals/get", { agentId: id });
    if (!g) throw new UiError(404, L("לשיחה הזאת אין גול", "This conversation has no goal"));
    const now = await rpc(`goals/${act}`, { agentId: id, ref: { id: g.id, revision: g.revision } });
    refreshList(true);
    return { id, goal: { phase: (now && now.phase) || (act === "pause" ? "paused" : "active") } };
  }

  // The model of a conversation that already runs, switched as in the Claude apps: the next turn answers on it.
  // A Claude conversation's model, effort, fast mode or Ultracode (`model`), or its run mode (`mode`): its app's door
  // sets them in the official app's own menus and answers with what the app's record now says (DGO-2575)
  async function claudeSet(id, b, verb) {
    const set = claudeSettingsOf(b);
    if (verb === "mode" ? !set.mode : !Object.keys(set).some((k) => k !== "mode")) throw new UiError(400, L("לא נבחר מה לשנות", "Nothing was chosen to change"));
    const hint = typeof b.app === "string" ? b.app : null, target = realOf(id) || id;
    const body = verb === "mode" ? { mode: set.mode } : Object.fromEntries(Object.entries(set).filter(([k]) => k !== "mode"));
    const r = await viaApp(target, hint, (app) => claude(app, "POST", `/v1/sessions/${encodeURIComponent(target)}/${verb}`, body, 120000));
    refreshList(true);
    return { id: target, ...(r || {}) };
  }
  async function switchModel(id, b) {
    if (engineOf(id) === "claude") return claudeSet(id, b, "model");
    const provider = typeof b.provider === "string" ? b.provider : "", model = typeof b.model === "string" ? b.model : "";
    if (!provider || !model) throw new UiError(400, L("לא נבחר מודל", "No model was chosen"));
    await selectFor(id, { provider, model, ...(b.effort ? { effort: String(b.effort) } : {}) });
    refreshList(true);
    return { id, model: { provider, model } };
  }

  async function cancel(id, hint) {
    if (engineOf(id) === "claude") {
      const t = realOf(id) || id;
      // A stop is ALWAYS taken (the owner, msg 8572): what the door held for this conversation is dropped, not sent
      // after his stop. A message still being handed over reaches the app a moment later — the stop goes to the app
      // right behind it, in the app's own line, and is answered as taken now, never refused.
      waiting.delete(id); waiting.delete(t);
      const stop = () => {
        const x = realOf(id) || realOf(t) || t;
        return viaApp(x, hint, (app) => claude(app, "POST", `/v1/sessions/${encodeURIComponent(x)}/cancel`, {})).catch((e) => {
          if (e instanceof UiError && CANCEL_SAYS[e.code]) throw new UiError(e.status === 504 ? 504 : 409, CANCEL_SAYS[e.code], e.code);
          throw e;
        });
      };
      if (sending.has(id) || sending.has(t)) {
        const app = appOf(t, hint);
        lanes.set(app.id, (lanes.get(app.id) || Promise.resolve()).catch(() => {}).then(() => stop().catch((e) => {
          console.error(`azaria: ${t} — a stop behind a hand-over was refused (${e.message})`);
        })));
        refreshList(true);
        return { accepted: true, id: t, stopping: true };
      }
      await stop();
    }
    else { await rpc("session/cancel", { request: { sessionId: id } }); refreshList(true); }
    return { accepted: true, id };
  }

  // The open conversation, live (Server-Sent Events, from `since`): Azaria's own follow — durable events and the
  // answer's text as it is written — or the Claude door's stream (it re-reads the transcript every second).
  async function stream(req, res, id, q) {
    const n = Math.floor(Number(q.get("since") ?? -1));
    const since = Number.isFinite(n) ? n : -1;
    if (engineOf(id) !== "claude") {
      if (!follow) { res.writeHead(501); res.end(); return; }
      await follow(res, id, new URLSearchParams({ since: String(since), history: "60" }));
      return;
    }
    const ctl = new AbortController();
    req.on("close", () => ctl.abort());
    try {
      const read = realOf(id) || id;                                 // a conversation opened here: its real id once it started
      const app = appOf(read, q.get("app"));
      const token = await tokenOf(app);
      const r = await fetch(`${app.api}/v1/sessions/${encodeURIComponent(read)}/events?since=${since}`,
        { headers: { authorization: `Bearer ${token}` }, signal: ctl.signal });
      if (r.status === 401) claudeTokens.delete(app.id);
      if (!r.ok || !r.body) { res.writeHead(502, { "content-type": "text/plain; charset=utf-8" }); res.end(); return; }
      res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", connection: "keep-alive", "x-accel-buffering": "no" });
      const written = streamAsWritten();
      for await (const chunk of r.body) { const out = written(chunk); if (out) res.write(out); }
    } catch { /* the reader went away, or the door did: the screen reopens from its last event */ }
    try { res.end(); } catch { /* closed */ }
  }

  async function readJson(req) {
    if (!/^application\/json\b/i.test(String(req.headers["content-type"] || ""))) throw new UiError(415, L("בקשה לא תקינה", "An invalid request"));
    const parts = [];
    let size = 0;
    for await (const chunk of req) { size += chunk.length; if (size > 400000) throw new UiError(413, L("ההודעה ארוכה מדי", "The message is too long")); parts.push(chunk); }
    try { return size ? JSON.parse(Buffer.concat(parts).toString("utf8")) : {}; } catch { throw new UiError(400, L("בקשה לא תקינה", "An invalid request")); }
  }

  const packed = new Map();
  async function serveFile(req, res, name) {
    const file = path.join(WEB, name);
    if (!existsSync(file)) { res.writeHead(404, { "content-type": "text/plain; charset=utf-8" }); res.end("not found"); return; }
    // the screen's own files, packed, with a mark: 380 KB of it were sent whole at every opening (DGO-4140)
    // …and by a name that says which copy it is (DGO-4534): the page asks for `app/app.js?v=<its mark>`, and the phone
    // keeps that copy for good and asks nothing. Only the page itself is asked for again, and it names the new ones
    const tagOf = (b) => createHash("sha1").update(b).digest("base64url");
    const body = name !== "index.html" ? readFileSync(file) : pageHTML(readFileSync(file, "utf8"), String(req.headers[EDGE] || "").trim())
      .replace(/((?:src|href)=")app\/([\w./-]+)(")/g, (all, a, f, z) => (f in FILES && existsSync(path.join(WEB, f)) ? `${a}app/${f}?v=${tagOf(readFileSync(path.join(WEB, f)))}${z}` : all));
    const tag = tagOf(body);
    const named = name !== "index.html" && new URL(req.url, "http://x").searchParams.get("v") === tag;
    const head = { "content-type": FILES[name], "cache-control": named ? "private, max-age=31536000, immutable" : "no-cache", "x-content-type-options": "nosniff", etag: `"${tag}"`, vary: "accept-encoding" };
    if (String(req.headers["if-none-match"] || "").includes(tag)) { res.writeHead(304, head); res.end(); return; }
    const zip = /\bgzip\b/.test(req.headers["accept-encoding"] || "") && /^text\/|javascript|json|svg/.test(FILES[name]);
    if (zip && packed.get(name)?.tag !== tag) packed.set(name, { tag, body: await promisify(gzip)(body, { level: 6 }) });
    res.writeHead(200, zip ? { ...head, "content-encoding": "gzip" } : head);
    res.end(zip ? packed.get(name).body : body);
  }

  /** The screen and its door. Answers null when the path is not the screen's (agent.v1 goes on). */
  async function handle(req, res, p, q) {
    const isUi = p === "/" || p === "/index.html" || p.startsWith("/app/") || p === "/ui" || p.startsWith("/ui/");
    if (!isUi) return null;
    if (!(await peerAllowed(req))) {
      res.writeHead(403, { "content-type": "text/plain; charset=utf-8" });
      res.end("this screen is reached through the office's edge");
      return true;
    }
    if (!EDGE || !String(req.headers[EDGE] || "").trim()) {
      res.writeHead(401, { "content-type": "text/plain; charset=utf-8" });
      res.end("sign in to the office first");
      return true;
    }
    const site = req.headers["sec-fetch-site"];
    if (mcp && req.method === "GET" && p === "/ui/mcp/back") { await signedIn(res, q); return true; }      // before the check below: it comes from the server's site
    if (p.startsWith("/ui") && site !== undefined && site !== "same-origin" && site !== "none") {
      res.writeHead(403, { "content-type": "application/json; charset=utf-8" });
      res.end(JSON.stringify({ error: "not from this page" }));
      return true;
    }
    if (req.method === "GET" && (p === "/" || p === "/index.html")) { await serveFile(req, res, "index.html"); return true; }
    if (req.method === "GET" && p.startsWith("/app/")) {
      const name = p.slice(5);
      if (!(name in FILES) || name === "index.html") { res.writeHead(404); res.end(); return true; }
      await serveFile(req, res, name);
      return true;
    }
    const pic = PICTURE_ID.exec(p);
    if (pic && req.method === "GET") { await servePicture(res, pic[1], q.has("small")); return true; }
    const given = GIVEN.exec(p);
    if (given && (req.method === "GET" || req.method === "HEAD") && ID.test(given[1])) {
      await serveGiven(req, res, await givenPath(given[1], given[2], given[3]), q.has("small"));
      return true;
    }
    const live = /^\/ui\/sessions\/([^/]+)\/stream$/.exec(p);
    if (live && req.method === "GET" && ID.test(live[1])) {
      try { await stream(req, res, live[1], q); } catch { try { res.end(); } catch { /* closed */ } }
      return true;
    }
    if (p === "/ui/speak" && req.method === "POST") {
      try { await aloud.speak(res, await readJson(req)); }
      catch (e) { if (!res.headersSent) { res.writeHead(e instanceof UiError ? e.status : 400, { "cache-control": "no-store" }); } res.end(); }
      return true;
    }
    let status = 200, payload;
    try {
      const parts = p.split("/").filter(Boolean).slice(1);          // after "ui"
      if (req.method === "GET" && parts[0] === "sessions" && parts.length === 1) payload = await sessions(q.get("fresh") === "1");
      else if (req.method === "GET" && parts[0] === "models" && parts.length === 1) payload = await models(q.get("here") === "1");
      else if (req.method === "POST" && parts[0] === "model" && parts.length === 1) payload = await setFace(await readJson(req));
      else if (req.method === "GET" && parts[0] === "model" && parts.length === 1) payload = { faces: faces ? await faces.read() : null };
      else if (req.method === "GET" && parts[0] === "body" && parts.length === 1) payload = bodyKept.read();
      else if (req.method === "POST" && parts[0] === "body" && parts.length === 1) payload = bodyKept.write(await readJson(req));
      else if (req.method === "GET" && parts[0] === "load" && parts.length === 1) payload = await bodyKept.load();
      else if (scale && req.method === "GET" && parts[0] === "scale" && parts.length === 1) payload = await scale.view();
      else if (scale && req.method === "POST" && parts[0] === "scale" && parts.length === 1) { scale.set(await readJson(req)); payload = await scale.view(); }
      else if (mcp && parts[0] === "mcp") payload = await tools(req, parts);
      else if (settings && req.method === "GET" && parts[0] === "settings" && parts.length === 1) payload = await settings();
      else if (req.method === "GET" && parts[0] === "providers" && parts.length === 1) payload = await providers();
      else if (req.method === "GET" && parts[0] === "live" && parts.length === 1) payload = await liveRun(["status", "--json"]);
      else if (req.method === "POST" && parts[0] === "live" && parts.length === 1)
        payload = await liveSet(await readJson(req), headerOf(req, "x-authentik-username").slice(0, 80));
      // a credential write is JSON or nothing (readJson refuses anything else, and it is not caught here)
      else if (req.method === "POST" && parts[0] === "providers" && parts.length === 3 && parts[2] === "vault" && ID.test(parts[1])) {
        await readJson(req);
        payload = await bindKey(parts[1]);
      }
      // a new key for a provider: the body is the key, the answer is only where it now lives (setKey)
      else if (req.method === "POST" && parts[0] === "providers" && parts[2] === "accounts" && (parts.length === 3 || parts.length === 5) && ID.test(parts[1])) payload = await account(parts[1], parts, await readJson(req));
      else if (req.method === "POST" && parts[0] === "providers" && parts.length === 3 && parts[2] === "key" && ID.test(parts[1]))
{
        const b = await readJson(req), put = () => setKey(parts[1], b), o = Object.hasOwn(OFFERS, parts[1]) ? OFFERS[parts[1]] : null;
        payload = o && accounts ? await said(() => accounts.renew(parts[1], o, keyIn(b), put)) : await put();
      }
      else if (req.method === "POST" && parts[0] === "hear" && parts[1] === "warm" && parts.length === 2) { payload = hear.warm(); if (q.get("aloud") === "1") aloud.warm(); status = 202; }
      else if (req.method === "POST" && parts[0] === "hear" && parts[1] === "act" && parts.length === 2) payload = await actAsked(req, q);
      else if (req.method === "POST" && parts[0] === "sessions" && parts.length === 1) { payload = await create(await readJson(req)); status = 201; }
      else if (req.method === "POST" && parts[0] === "sessions" && parts.length === 4 && ID.test(parts[1]) && parts[2] === "goal" && (parts[3] === "pause" || parts[3] === "resume")) {
        await readJson(req).catch(() => ({}));
        payload = await goalAct(parts[1], parts[3]);
      }
      else if (parts[0] === "sessions" && parts.length === 3 && ID.test(parts[1])) {
        const id = parts[1];
        if (req.method === "GET" && parts[2] === "messages") {
          const lim = q.get("limit") === "all" ? ALL : Math.max(1, Math.min(500, Math.floor(Number(q.get("limit"))) || 200));
          payload = await messages(id, lim, q.get("app"), q.get("fresh") === "1");
        }
        else if (req.method === "POST" && parts[2] === "messages") { payload = await send(id, await readJson(req)); status = 202; }
        else if (req.method === "POST" && parts[2] === "queue") { const cb = await readJson(req); payload = await queueAction(id, cb.item_id, cb); status = 202; }
        else if (req.method === "POST" && parts[2] === "cancel") { const cb = await readJson(req).catch(() => ({})); payload = await cancel(id, typeof cb.app === "string" ? cb.app : null); status = 202; }
        else if (req.method === "POST" && parts[2] === "model") payload = await switchModel(id, await readJson(req));
        else if (req.method === "POST" && parts[2] === "mode") {
          if (engineOf(id) !== "claude") throw new UiError(501, L("מצב ריצה יש לשיחת קלוד", "Only a Claude conversation has a run mode"));
          payload = await claudeSet(id, await readJson(req), "mode");
        }
        else if (req.method === "POST" && parts[2] === "rename") payload = await rename(id, await readJson(req));
        else if (req.method === "POST" && parts[2] === "answer") payload = await answer(id, await readJson(req));
        else if (req.method === "POST" && parts[2] === "retry") { await readJson(req).catch(() => ({})); payload = await retry(id); status = 202; }
        else if (req.method === "POST" && parts[2] === "edit") { payload = await edit(id, await readJson(req)); status = 201; }
        else if (req.method === "POST" && parts[2] === "voice") { payload = await voice(req, id, q); status = 202; }
        else if (req.method === "GET" && parts[2] === "voice") payload = hear.state(q.get("rid")) || { state: "unknown" };
        else if (req.method === "POST" && parts[2] === "upload") { payload = await uploadFile(req, id, q); status = 201; }
        else if (req.method === "POST" && (parts[2] === "archive" || parts[2] === "unarchive")) {
          await readJson(req).catch(() => ({}));
          payload = await shelve(id, parts[2] === "archive");
        }
        else if (req.method === "POST" && parts[2] === "delete") { await readJson(req); payload = await erase(id); }
        else if (req.method === "GET" && parts[2] === "changes") payload = await changed(id, q);
        else if (req.method === "POST" && parts[2] === "undo") payload = await takeBack(id, await readJson(req));
        else throw new UiError(404, L("אין כאן דבר כזה", "Nothing like that here"));
      } else throw new UiError(404, L("אין כאן דבר כזה", "Nothing like that here"));
    } catch (e) {
      status = e instanceof UiError ? e.status : (e.status || 502);
      // the harness's own words (English, a code) go to the log; the person reads what it means
      if (!(e instanceof UiError)) console.error(`[azaria] ui: ${req.method} ${p}: ${e && (e.code || "")} ${e && e.message}`);
      payload = { error: e instanceof UiError ? e.message : L("עזריה לא הצליח לבצע את זה כרגע. אפשר לנסות שוב.", "Azaria could not do that right now. You can try again."),
                  ...(e instanceof UiError && e.code ? { code: e.code } : {}) };      // the screen acts on it (DGO-3651: «no-image-input»)
    }
    // The screen asks for its list every few seconds: an answer it already holds is said in one word (304), and a long
    // one is packed — 1,168 conversations were 793 KB, again and again, on a phone (DGO-4140).
    const head = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" };
    let body = JSON.stringify(payload);
    if (req.method === "GET" && status === 200) {
      const tag = createHash("sha1").update(body).digest("base64url");
      head.etag = `"${tag}"`;
      if (String(req.headers["if-none-match"] || "").includes(tag)) { res.writeHead(304, head); res.end(); return true; }
    }
    if (body.length > 4096 && /\bgzip\b/.test(req.headers["accept-encoding"] || "")) {
      body = await promisify(gzip)(body, { level: 4 });
      Object.assign(head, { "content-encoding": "gzip", vary: "accept-encoding" });
    }
    res.writeHead(status, head);
    res.end(body);
    return true;
  }
  // `named`: a name a person gave outside this screen (`dgo azaria rename`) stands too
  return Object.assign(handle, { named: (id, title) => titles && titles.own(id, title), opening: claudeOpening, plans });
}
