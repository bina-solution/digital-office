// What a step opened is handed over by the step's id: a picture, a sound or a video, and nothing else (DGO-4662).
//   node --test test_media.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { mediaOf } from "../media.mjs";

const D = fs.mkdtempSync(path.join(os.tmpdir(), "media-")), PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(40, 1)]);
process.on("exit", () => fs.rmSync(D, { recursive: true, force: true }));
const put = (name, bytes) => { const f = path.join(D, name); fs.writeFileSync(f, bytes); return f; };
const step = (id, file, by = "file_path") => ({ type: "tool.call", id, name: "Read", args: { [by]: file } });

test("a picture, by its step; a film by an argument called `path`", async () => {
  const events = [step("a", put("x.png", PNG)), step("b", put("y.mp4", "film"), "path"), step("a", put("z.PNG", PNG))];
  assert.deepEqual(await mediaOf(events, "a"), { type: "image/png", bytes: PNG });
  assert.deepEqual(await mediaOf(events, "b"), { type: "video/mp4", bytes: Buffer.from("film") });
});

test("nothing else leaves", async () => {
  const secret = put(".env", "KEY=1"), big = put("big.png", PNG); fs.truncateSync(big, 41 * 1024 * 1024); fs.mkdirSync(path.join(D, "dir.png"));
  const files = { secret, lie: put("lie.png", "KEY=1"), empty: put("empty.png", ""), big, dir: path.join(D, "dir.png"), gone: path.join(D, "gone.png"), relative: "x.png", none: undefined, odd: { a: 1 }, link: path.join(D, "link.mp3"), pipe: path.join(D, "pipe.mp3") }; fs.symlinkSync(secret, files.link); execFileSync("mkfifo", [files.pipe]);
  for (const [id, file] of Object.entries(files)) assert.equal(await mediaOf([step(id, file)], id), null, id);
  assert.equal(await mediaOf([{ type: "tool.result", id: "r", args: { file_path: put("r.png", PNG) } }], "r"), null, "a step, and not what came back");
  assert.equal(await mediaOf([step("a", put("x.png", PNG))], put("x.png", PNG)), null, "a path is not a key");
  for (const none of [null, undefined, []]) assert.equal(await mediaOf(none, "a"), null);
});
