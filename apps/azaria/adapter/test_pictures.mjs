// The pictures of a conversation, end to end on the screen (DGO-3651, msg 5797: «הוא לא מציג לי בכלל תמונות» — his
// attached picture showed as the text «[image Screenshot_….jpg]» in his bubble, though the model had it).
//   1. the adapter's events: `text` keeps «[image <name>]» for a terminal, and `files` says what each block is — the
//      harness's content address (`sha256:<hex>` → id), name, type, size; for a user message, a tool result, a steer
//   2. the screen: his words lose their markers, each picture is drawn above them (one in its own shape, several as
//      squares), a name is escaped, an id that is not a sha256 is never put in a URL
//   3. /ui/files/<sha256>: the stored picture, behind the screen's guard, only when its bytes open as a picture
//   4. a picture on a model that takes none is refused by the harness's admission — said as that, not «could not do this»
//   5. a conversation Claude answers: the file lines its message carries become the same `files`
// normalize() is read out of server.mjs and the helpers out of web/app.js (as test_screen_asfile.mjs does).
// Run: node test_pictures.mjs
import { mkdtempSync, mkdirSync, rmSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const server = readFileSync(path.join(HERE, "server.mjs"), "utf8");
const web = readFileSync(path.join(HERE, "..", "web", "app.js"), "utf8");
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const cut = (src, re, name) => { const m = re.exec(src)?.[0]; if (!m) { console.error(`FAIL could not find ${name}`); process.exit(1); } return m; };

// ── 1. the adapter's events ────────────────────────────────────────────────────────────────────────────────────────
const normalize = new Function(`${cut(server, /\nconst blocksText = [\s\S]*?\nfunction normalize\(ev\) \{[\s\S]*?\n\}\n/, "normalize")}\nreturn normalize;`)();
const SHA = "a".repeat(64), SHA2 = "b".repeat(64), FSHA = "c".repeat(64);
const pic = (sha, name, w = 1080, h = 2340) => ({ type: "image", attachment: { attachmentId: `sha256:${sha}`, mediaType: "image/jpeg", width: w, height: h, bytes: 1234, name } });
let ev = normalize({ seq: 9, type: "user/message", data: { source: { kind: "user" }, content: [
  { type: "text", text: "תעצור את הסשן של גלם 4.3" }, pic(SHA, "Screenshot_20261218_032038_Chrome.jpg"),
  { type: "file", attachment: { attachmentId: `sha256:${FSHA}`, name: "report.pdf", bytes: 99 } }] } })[0];
check(ev.text, "תעצור את הסשן של גלם 4.3[image Screenshot_20261218_032038_Chrome.jpg][file report.pdf]",
      "a user message: `text` is as before — the terminal still reads «[image <name>]»");
check(ev.files, [{ kind: "image", id: SHA, name: "Screenshot_20261218_032038_Chrome.jpg", marker: "[image Screenshot_20261218_032038_Chrome.jpg]", type: "image/jpeg", w: 1080, h: 2340, bytes: 1234 },
                 { kind: "file", id: FSHA, name: "report.pdf", marker: "[file report.pdf]", bytes: 99 }],
      "…and `files` names each block: the harness's sha256 as id, name, type and size, and the exact marker `text` has for it");
check("files" in normalize({ seq: 1, type: "user/message", data: { content: [{ type: "text", text: "היי" }] } })[0], false,
      "a message with no picture has no `files` (every other reader sees the same event as before)");
ev = normalize({ seq: 2, type: "user/message", data: { content: [{ type: "image", attachment: { attachmentId: "not-a-sha", name: "x.png" } }] } })[0];
check([ev.files[0].id, ev.files[0].name], [null, "x.png"], "an attachment id that is not `sha256:<64 hex>` gives no id (nothing to fetch), only its name");
ev = normalize({ seq: 3, type: "tool/result", data: { message: { source: { callId: "c1" }, content: [{ type: "tool-result", content: [{ type: "text", text: "shot" }, pic(SHA2, "page.png", 800, 600)] }] } } })[0];
check([ev.type, ev.files.map((f) => [f.kind, f.id, f.w, f.h])], ["tool.result", [["image", SHA2, 800, 600]]], "a tool result's picture (a browser screenshot) is in its `files` too");
ev = normalize({ seq: 4, type: "agent/inbox/spliced", data: { target: "t", inserted: [{ content: [{ type: "text", text: "ועוד" }, pic(SHA, "more.jpg")] }] } })[0];
check([ev.type, ev.text, ev.files.map((f) => f.id)], ["inbox", "ועוד[image more.jpg]", [SHA]], "…and a steer that carried a picture");

// ── 2. the screen ──────────────────────────────────────────────────────────────────────────────────────────────────
const L = (he) => he;
const helpers = cut(web, /\n  const isPic = [\s\S]*?\n  \}\)\.join\(""\)\}<\/div>`;\n/, "the picture helpers");
const H = new Function("L", "esc", "ic", "BASE", `${helpers}\nreturn { picsOf, restOf, wordsOf, picURL, picsHTML };`)(
  L, (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])), () => "",
  new URL("https://console.example/a/bina/"));
const userEv = normalize({ seq: 9, type: "user/message", data: { content: [{ type: "text", text: "תעבור על זה" }, pic(SHA, "Screenshot.jpg")] } })[0];
check(H.wordsOf(userEv.text, userEv.files), "תעבור על זה", "his words without «[image Screenshot.jpg]» — what his bubble shows");
check(H.wordsOf("שורה [image x.jpg] נשארת", null), "שורה [image x.jpg] נשארת", "a message with no `files` (an older adapter, a Claude conversation) is shown as it was");
const onlyPic = normalize({ seq: 5, type: "user/message", data: { content: [pic(SHA, "a.jpg")] } })[0];
check(H.wordsOf(onlyPic.text, onlyPic.files), "", "a picture with no words: no words (the bubble is left out, only the picture is drawn)");
check(H.picURL({ id: SHA }), `https://console.example/a/bina/ui/files/${SHA}`, "a picture's address is the screen's own door, under the page's base");
const one = H.picsHTML(H.picsOf(userEv.files));
check([/class="uimgs one"/.test(one), /style="aspect-ratio:1080\/2340"/.test(one), (one.match(/data-img="/g) || []).length, one.includes(`src="https://console.example/a/bina/ui/files/${SHA}?small"`)],
      [true, true, 1, true], "one picture: its own shape (its box drawn to 1080×2340 before it loads), a button that opens it, its small image from ui/files/<id>");
const three = H.picsHTML([pic(SHA, "1"), pic(SHA2, "2"), pic(SHA, "3")].map((b) => normalize({ seq: 1, type: "user/message", data: { content: [b] } })[0].files[0]));
check([/class="uimgs many"/.test(three), /aspect-ratio/.test(three), (three.match(/data-img="/g) || []).length], [true, false, 3], "three pictures: a row of squares, each opens");
const evil = H.picsHTML([{ kind: "image", id: SHA, name: `"><img src=x onerror=alert(1)>` }]);
check([/onerror=alert/.test(evil.replace(/&[a-z#0-9]+;/g, "")) && !/"><img src=x/.test(evil), /&quot;&gt;&lt;img/.test(evil)], [true, true], "a picture's name is escaped wherever it is written");
check([H.picsOf([{ kind: "image", id: "../../etc/passwd", name: "x" }]).length, H.restOf([{ kind: "image", id: null, name: "x" }]).length], [0, 1],
      "an id that is not a sha256 is never drawn as a picture (no URL is built from it) — it stays a named chip");
check(/data-img/.test(cut(web, /const b = e\.target\.closest\("[^"]*"\);/, "the click selector")) && /if \(b\.dataset\.img\) return openImage\(b\.dataset\.img, b\.dataset\.name \|\| ""\);/.test(web), true,
      "a tap on a picture opens it whole");
check(/text: wordsOf\(text, e\.files\), files: e\.files/.test(web) && /st\.draft = u\.text;/.test(web), true,
      "editing a message puts his words back in the composer — never the «[image …]» marker as text");
check((web.match(/files: e\.files \|\| null/g) || []).length, 1, "his bubble row carries the event's files");

// ── 3. /ui/files/<sha256> ──────────────────────────────────────────────────────────────────────────────────────────
const store = mkdtempSync(path.join(tmpdir(), "attachments-"));
const PNG = Buffer.from("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8ffff3f0005fe02fe0dd8f2b30000000049454e44ae426082", "hex");
const put = (sha, bytes) => { mkdirSync(path.join(store, "objects", sha.slice(0, 2)), { recursive: true }); writeFileSync(path.join(store, "objects", sha.slice(0, 2), sha), bytes); };
put(SHA, PNG); put(SHA2, Buffer.from("#!/bin/sh\necho not a picture\n"));
process.env.BINA_DS_ATTACHMENTS_DIR = store;
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_DS_UI_PEERS = "none.invalid";
// a sharp of the test's own: it answers a small WebP, and counts how often it is asked
const fake = path.join(mkdtempSync(path.join(tmpdir(), "sharp-")), "index.js");
writeFileSync(fake, `global.made = 0; const o = { rotate: () => o, resize: () => o, webp: () => o, toBuffer: async () => { global.made++; return Buffer.concat([Buffer.from("RIFF0000WEBP"), Buffer.alloc(50)]); } }; module.exports = () => o;`);
process.env.BINA_DS_SHARP = fake;
let refusal = null;
const { createUi } = await import("./ui.mjs");
let GAVE = [], sent = null, forks = 0; const ups = [];
const h = createUi({ listSessions: async () => [], snapshotEvents: async () => GAVE, prompt: async () => {}, refreshList: () => {},
                     office: mkdtempSync(path.join(tmpdir(), "office-")), claudeApps: () => [], otherApps: () => [],
                     rpc: async (method, p) => { if (method === "session/prompt" && refusal) throw refusal; if (method === "session/fork") { forks++; return { sessionId: "session-fork" }; }
                                                    if (method === "session/prompt") sent = p.request; return { groups: [] }; },
                     upload: async (id, name, type, bytes) => { ups.push([id, name, type, bytes.length]); return { receipt: `r-${ups.length}` }; } });
async function call(method, p, { signedIn = true, site = "same-origin", body } = {}) {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {},
                headers: { ...(signedIn ? { "x-test-signed-in": "owner" } : {}), ...(site ? { "sec-fetch-site": site } : {}), ...(body !== undefined ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; } };
  const res = { status: 0, headers: {}, body: null, writeHead(s, hd) { this.status = s; this.headers = hd || {}; }, end(b) { this.body = b === undefined ? null : b; }, write() {} };
  const u = new URL(p, "http://x");
  await h(req, res, u.pathname, u.searchParams);
  return res;
}
let r = await call("GET", `/ui/files/${SHA}`);
check([r.status, r.headers["content-type"], Buffer.compare(Buffer.from(r.body), PNG), r.headers["cache-control"], r.headers["x-content-type-options"]],
      [200, "image/png", 0, "private, max-age=31536000, immutable", "nosniff"],
      "a stored picture: its own bytes, its type read from them, kept by the browser for good (the address is the content)");
r = await call("GET", `/ui/files/${SHA2}`);
check(r.status, 404, "stored bytes that do not open as a picture are not served");
r = await call("GET", `/ui/files/${"d".repeat(64)}`);
check(r.status, 404, "a picture this office does not keep: 404 (the screen then shows its name)");
r = await call("GET", `/ui/files/${SHA.slice(0, 63)}%2e%2e`);
check([r.status, r.headers["content-type"]], [404, "application/json; charset=utf-8"], "anything that is not 64 lower-case hex never reaches the store");
r = await call("GET", `/ui/files/${SHA}`, { signedIn: false });
check(r.status, 401, "…and the screen's guard comes first: no sign-in, no picture");
r = await call("GET", `/ui/files/${SHA}`, { site: "cross-site" });
check(r.status, 403, "…nor for a page of another site");

// ── 4. a picture on a model that takes none ────────────────────────────────────────────────────────────────────────
refusal = Object.assign(new Error('Model "deepseek-v4-pro" does not support image input.'), { code: "session/attachment-invalid", status: 400 });
r = await call("POST", "/ui/sessions/session-0000/messages", { body: { text: "מה בתמונה?", receipts: ["r1"] } });
const said = JSON.parse(r.body || "{}");
check([r.status, /המודל deepseek-v4-pro לא רואה תמונות, ולכן ההודעה לא נשלחה/.test(said.error || "")], [400, true],
      "the harness refused the picture at its admission: his screen says the model cannot see pictures and the message was not sent");
refusal = Object.assign(new Error("Image exceeds the configured byte limit."), { code: "session/attachment-invalid", status: 400 });
r = await call("POST", "/ui/sessions/session-0000/messages", { body: { text: "x", receipts: ["r1"] } });
check(/לא רואה תמונות/.test(JSON.parse(r.body || "{}").error || ""), false, "…and only that refusal: another attachment error is not said as «cannot see pictures»");

check([JSON.parse(r.body || "{}").code ?? null, said.code], [null, "no-image-input"], "…its code goes with it (the screen keeps the line above the composer); a refusal with no code carries none");
check(/st\.noEyes = e\.code === "no-image-input" \? \{ id, text: e\.message \} : null;/.test(web) && /if \(!st\.noEyes \|\| !here\(\)\) toast\(e\.message\);/.test(web)
      && /<div class="fwarn" role="alert" dir="auto">\$\{esc\(st\.noEyes\.text\)\}<\/div>/.test(web), true,
      "the screen: that refusal stays above the composer while his picture waits there (never a toast gone before it is read)");


// ── 5. a conversation that Claude answers ──────────────────────────────────────────────────────────────────────────
const { asWritten, withFiles } = await import("./ui.mjs");
const { createHash } = await import("node:crypto");
const RC = [".claude/uploads/bina-door/local_x/0a1b2c3d-page 1.png", ".claude/uploads/bina-door/local_x/0a1b2c3e-old.jpg", ".claude/uploads/bina-door/local_x/0a1b2c3f-report.pdf"];
const idOf = createHash("sha256").update(RC[0]).digest("hex"), kept = path.join(path.dirname(store), "claude-pictures");
mkdirSync(kept, { recursive: true }); writeFileSync(path.join(kept, idOf), PNG);
let cl = asWritten([{ type: "user", seq: 1, text: withFiles("תראה", RC) }])[0];
check([cl.text, cl.files.map((f) => [f.kind, f.id, f.name])], ["תראה", [["image", idOf, "page 1.png"], ["image", null, "old.jpg"], ["file", null, "report.pdf"]]],
      "his files to Claude are on the screen: a picture kept here by its id, one from before by its name, a document by its name");
cl = asWritten([{ type: "user", seq: 1, text: withFiles("", RC.slice(0, 1)) }])[0];
check([cl.text, H.wordsOf(cl.text, cl.files)], ["(קבצים מצורפים)", ""], "a picture with no words: only the picture is drawn, not «(attached files)»");
check("files" in asWritten([{ type: "user", text: withFiles("🎥 שלום", RC) }])[0], false, "a film's own pieces are not files he attached");
r = await call("GET", `/ui/files/${idOf}`);
check([r.status, r.headers["content-type"]], [200, "image/png"], "…and that picture is served by the same door");
rmSync(path.join(kept, idOf));

// …and a picture sent to Azaria's own engine is one by its bytes, on both roads to the harness, whatever the sender said
// (DGO-4544: `dgo azaria new -f <picture>` said no type, and every provider's model was given a file instead of a picture)
const { pictureType } = await import("./ui.mjs");
check([PNG, Buffer.from("ffd8ffe0", "hex"), Buffer.from("RIFF0000WEBP"), Buffer.from("GIF89a"), Buffer.from("%PDF-1.7"), Buffer.alloc(0)].map(pictureType),
      ["image/png", "image/jpeg", "image/webp", "image/gif", null, null], "a picture is known by its bytes; a document is none");
const given = [], refuse = { on: false };
const uploadTo = new Function("HARNESS", "TOKEN", "Fail", "pictureType", "fetch", `${cut(server, /\nasync function uploadTo\([\s\S]*?\n\}\nasync function handOver\([\s\S]*?\n\}\n/, "uploadTo")}\nreturn uploadTo;`)(
  "http://h", "t", class extends Error { constructor(status, code, m) { super(m); this.status = status; } }, pictureType,
  async (u) => { const type = new URL(u).searchParams.get("mediaType"); given.push(type);
                 return { text: async () => JSON.stringify(refuse.on && type ? { ok: false, error: { message: "no" } } : { value: { receiptId: "r", ...(type ? { image: {} } : { file: {} }) } }) }; });
const ways = async (type, body) => { given.length = 0; const r = await uploadTo("s", "x", type, body).catch((e) => e.status); return [[...given], r.image ?? r]; };
check([await ways("", PNG), await ways("application/octet-stream", PNG), await ways("image/png", PNG), await ways("", Buffer.from("%PDF-1.7"))],
      [[["image/png"], true], [["image/png"], true], [["image/png"], true], [[null], false]], "…so it is handed over as a picture with no type said, or a wrong one; a document stays a file");
refuse.on = true;
check([await ways("", PNG), await ways("image/png", PNG)], [[["image/png", null], false], [["image/png"], 400]],
      "one the harness refuses as a picture is the file it was before; one SAID to be a picture is refused, as before");
check((server.match(/uploadFileBinary\?/g) || []).length, 1, "one road hands bytes to the harness");

// 6. a message with a picture, edited: the picture goes on with its words to the new version (DGO-3651)
const ID = createHash("sha256").update(PNG).digest("hex");
mkdirSync(path.join(store, "objects", ID.slice(0, 2)), { recursive: true }); writeFileSync(path.join(store, "objects", ID.slice(0, 2), ID), PNG);
refusal = null;
r = await call("POST", "/ui/sessions/session-0000/edit", { body: { seq: 5, text: "ומה כתוב בה?", files: [{ id: ID, name: "a.png" }] } });
check([r.status < 300, ups, sent && [sent.sessionId, sent.content]], [true, [["session-fork", "a.png", "image/png", PNG.length]], ["session-fork", [{ type: "text", text: "ומה כתוב בה?" }, { type: "file", receiptId: "r-1" }]]],
      "an edited message keeps its picture");
const DOC = createHash("sha256").update("a report").digest("hex"), at = path.join(store, "files", DOC.slice(0, 2), DOC);
mkdirSync(at, { recursive: true }); writeFileSync(path.join(at, "report.pdf"), "a report");
r = await call("POST", "/ui/sessions/session-0000/edit", { body: { seq: 5, text: "ומה כתוב בו?", files: [{ id: DOC, name: "report.pdf" }] } });
check([r.status < 300, ups.at(-1)], [true, ["session-fork", "report.pdf", "", 8]], "…and its document");
const before = forks;
r = await call("POST", "/ui/sessions/session-0000/edit", { body: { seq: 5, text: "ומה?", files: [{ id: "0".repeat(64), name: "a.png" }] } });
check([r.status, forks], [410, before], "a picture that is gone refuses the edit, and no version is opened");

// 7. a file Azaria handed over (`present`): served by its place in the conversation, never by a path the browser gives
const dir = mkdtempSync(path.join(tmpdir(), "gave-")), film = path.join(dir, "סרטון 1.mp4"), page = path.join(dir, "x.html"), shot = path.join(dir, "a.png");
writeFileSync(film, "0123456789"); writeFileSync(page, "<script>1</script>"); writeFileSync(shot, PNG);
GAVE = [{ type: "given", seq: 9, files: [{ path: shot }, { path: film }, { path: page }, { path: path.join(dir, "gone.png") }] }];
async function get(p, headers = {}) {
  const got = [], res = new (await import("node:stream")).Writable({ write(c, _e, cb) { got.push(c); cb(); } });
  res.writeHead = (s, hd) => { res.status = s; res.headers = hd || {}; };
  const done = new Promise((ok) => res.on("finish", ok));
  await h({ method: "GET", socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...headers } }, res, p, new URLSearchParams());
  await done;
  return { status: res.status, headers: res.headers, body: Buffer.concat(got) };
}
const G = "/ui/sessions/session-0000/given/9";
r = await get(`${G}/0`);
check([r.status, r.headers["content-type"], Buffer.compare(r.body, PNG)], [200, "image/png", 0], "a picture he handed over is served");
r = await get(`${G}/1`, { range: "bytes=2-4" });
check([r.status, r.headers["content-type"], r.headers["content-range"], String(r.body)], [206, "video/mp4", "bytes 2-4/10", "234"], "a video plays by Range");
r = await get(`${G}/1`, { range: "bytes=50-" });
check(r.status, 416, "a range past its end is refused");
r = await get(`${G}/2`);
check([r.headers["content-type"], /^attachment;/.test(r.headers["content-disposition"])], ["application/octet-stream", true], "a page he wrote is a download, never opened as this screen's own");
check([(await get(`${G}/3`)).status, (await get(`${G}/7`)).status, (await get("/ui/sessions/session-0000/given/8/0")).status], [404, 404, 404], "a file that is gone, or that he never handed over: 404");
rmSync(dir, { recursive: true });

// 8. in the conversation a heavy picture is drawn small, a tap opens the picture itself
const BIG = Buffer.concat([PNG, Buffer.alloc(200 * 1024)]), B = createHash("sha256").update(BIG).digest("hex");
mkdirSync(path.join(store, "objects", B.slice(0, 2)), { recursive: true }); writeFileSync(path.join(store, "objects", B.slice(0, 2), B), BIG);
const small = path.join(path.dirname(store), "small-pictures", `${B}.webp`);
rmSync(small, { force: true });                                    // (an earlier run's)
const two = await Promise.all([call("GET", `/ui/files/${B}?small`), call("GET", `/ui/files/${B}?small`)]);
r = await call("GET", `/ui/files/${B}?small`);
check([...two, r].map((x) => [x.status, x.headers["content-type"], x.body.length]).concat(global.made), [[200, "image/webp", 62], [200, "image/webp", 62], [200, "image/webp", 62], 1], "a heavy picture is drawn small, and made once");
check([(await call("GET", `/ui/files/${B}`)).body.length, (await call("GET", `/ui/files/${ID}?small`)).body.length], [BIG.length, PNG.length], "the picture itself is whole, and a light one is left as it is");
rmSync(small, { force: true });
const heavy = path.join(mkdtempSync(path.join(tmpdir(), "gave-")), "big.png"); writeFileSync(heavy, BIG);
GAVE = [{ type: "given", seq: 11, files: [{ path: heavy }] }];
check([(await get("/ui/sessions/session-0000/given/11/0")).body.length, await h({ method: "GET", socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner" } }, r = { writeHead(s, hd) { this.hd = hd; }, end(b) { this.b = b; } }, "/ui/sessions/session-0000/given/11/0", new URLSearchParams("small")) && r.b.length], [BIG.length, 62], "…and so is one he handed over");

console.log(failed ? `FAILED ${failed}` : "PASS");
process.exit(failed ? 1 : 0);
