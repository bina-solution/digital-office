// What a step of a conversation opened, handed to another app of the office (DGO-4639, «במקום שם התמונה או הסרטון או הקול
// תציג או תנגן את המדיה»): the path is the event's own, only a picture, a sound or a video leaves, and a Claude app's
// conversation reaches the office's checkout alone. Run: node test_media.mjs
import { mkdtempSync, mkdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { mediaOf, serveBytes, serveGiven } from "./ui.mjs";

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const top = realpathSync(mkdtempSync(path.join(tmpdir(), "media-"))), office = path.join(top, "office"), out = path.join(top, "elsewhere");
mkdirSync(office); mkdirSync(out);
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(64, 1)]);
const put = (dir, name, bytes) => { const f = path.join(dir, name); writeFileSync(f, bytes); return f; };
const pic = put(office, "B.png", PNG), clip = put(office, "a.mp4", Buffer.from("0123456789")), env = put(office, ".env", "KEY=1"), lie = put(office, "lie.png", "KEY=1"), far = put(out, "far.png", PNG);
symlinkSync(far, path.join(office, "link.png"));
const call = (id, p, name = "Read") => ({ type: "tool.call", id, name, args: { file_path: p }, seq: 5 });

// ── whose path it is ──
const events = [call("t1", pic), call("t2", env), call("t3", far), call("t4", path.join(office, "link.png")), call("t5", "B.png"), call("t6", path.join(office, "gone.png")), call("t7", lie),
                { type: "given", seq: 9, files: [{ path: env }, { path: clip }] }, { type: "tool.call", id: "t8", name: "read", args: { path: clip } }];
check(mediaOf(events, "t1", office), pic, "the picture a step opened, by the step's own id");
check(mediaOf(events, "t8"), clip, "…a harness that calls the argument `path` too");
check(mediaOf(events, "9", office), clip, "what was handed over, by its seq: the first that is a picture, a sound or a video");
check(mediaOf(events, "t2", office), null, "a file that is none of the three is not named");
check([mediaOf(events, "t3", office), mediaOf(events, "t4", office), mediaOf(events, "t3")], [null, null, far], "a Claude conversation: the checkout alone, through a link too; Azaria's own: where he opened it");
check([mediaOf(events, "t5", office), mediaOf(events, "t6", office), mediaOf(events, "nobody", office), mediaOf(null, "t1", office)], [null, null, null, null], "a relative path, a file that is gone, a step that is not there, no events: nothing");

// ── what leaves ──
const files = { "/pic": pic, "/clip": clip, "/lie": lie, "/none": null };
const his = { "/his.png": { type: "image/png", bytes: PNG }, "/his.mp4": { type: "video/mp4", bytes: Buffer.from("0123456789") } };
const srv = createServer((q, r) => his[q.url] ? serveBytes(q, r, his[q.url], q.headers.small === "1") : serveGiven(q, r, files[q.url], false, true)).listen(0, "127.0.0.1");
await new Promise((ok) => srv.once("listening", ok));
const ask = async (p, headers = {}) => { const r = await fetch(`http://127.0.0.1:${srv.address().port}${p}`, { headers }); return [r.status, r.headers.get("content-type"), Buffer.from(await r.arrayBuffer())]; };
let [st, ty, b] = await ask("/pic");
check([st, ty, b.equals(PNG)], [200, "image/png", true], "the picture comes whole");
[st, ty, b] = await ask("/clip", { range: "bytes=2-4" });
check([st, ty, b.toString()], [206, "video/mp4", "234"], "a video comes by the part a player asks for");
check([(await ask("/lie"))[0], (await ask("/none"))[0]], [404, 404], "a file that only calls itself a picture does not leave, and nothing is «no such file»");
[st, ty, b] = await ask("/his.png", { small: "1", range: "bytes=0-1" });
check([st, ty, b.equals(PNG)], [200, "image/png", true], "what a Claude app handed over: the little picture comes whole");
check([(await ask("/his.mp4")), (await ask("/his.mp4", { range: "bytes=2-4" })), (await ask("/his.mp4", { range: "bytes=-3" })), (await ask("/his.mp4", { range: "bytes=99-" }))].map(([s, t, x]) => [s, t, x.toString()]),
      [[200, "video/mp4", "0123456789"], [206, "video/mp4", "234"], [206, "video/mp4", "789"], [416, null, ""]], "…and its film by the part a player asks for");
srv.close(); rmSync(top, { recursive: true, force: true });
console.log(failed ? `${failed} failed` : "all ok");
process.exit(failed ? 1 : 0);
