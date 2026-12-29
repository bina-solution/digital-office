// The files of a message reach Claude Code by their names, or the message is refused — never dropped without a word
// (DGO-3651, 2026-12-28: a picture sent by `dgo azaria --app claude-code new -f` was «uploaded», and Claude saw none).
//   node --test test_files.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { withFiles, withPictures } from "../claude.mjs";

const ID = "local_cdc4eaf0-f9e1-41d1-94f0-c3c3da5f30ce", UP = `.claude/uploads/bina-door/${ID}/65a4072c-a b.jpg`;

test("each file is named by its path, after his words and in their language", () => {
  const he = `מה בתמונה?\n\nהקבצים שצורפו להודעה הזאת:\n~/${UP}`;
  assert.equal(withFiles(ID, "מה בתמונה?", [UP]), he, "by the upload's `attachment`");
  assert.equal(withFiles(ID, "מה בתמונה?", [{ receipt: UP, name: "a b.jpg" }]), he, "by its receipt");
  assert.equal(withFiles(ID, "what is it?", [UP, UP]), `what is it?\n\nThe files attached to this message:\n~/${UP}\n~/${UP}`);
  assert.match(withFiles(ID, "", [UP]), /^\(קבצים מצורפים\)\n\n/, "a picture alone is a message");
});

test("no files: his words as they are", () => {
  for (const none of [undefined, null, []]) assert.equal(withFiles(ID, "שלום", none), "שלום");
});

test("what is not a file of this conversation is refused", () => {
  const dir = `.claude/uploads/bina-door/${ID}/`;
  for (const bad of ["/etc/passwd", `${dir}../65a4072c-x`, `${dir}65a4072c-x/../../y`, `${dir}65a4072c-x\n~/y`, UP.replace(ID, "local_other"), { name: "x" }, null, 7])
    assert.throws(() => withFiles(ID, "x", [bad]), (e) => e.status === 400 && e.code === "files", JSON.stringify(bad));
  assert.throws(() => withFiles(ID, "x", "a"), (e) => e.status === 400);
});

test("the lines are the ones Azaria's screen knows as files, and hides", () => {
  const ui = fs.readFileSync(new URL("../../../azaria/adapter/ui.mjs", import.meta.url), "utf8");
  for (const lead of ["הקבצים שצורפו להודעה הזאת:", "The files attached to this message:"]) assert.ok(ui.includes(`"${lead}"`), lead);
});

// DGO-4544: a picture is IN the message, beside the text — the model sees it with the words, not a step later
test("a message's pictures go in it as image blocks, by their bytes; everything else stays a path", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "pictures-")), dir = `.claude/uploads/bina-door/${ID}`;
  fs.mkdirSync(path.join(home, dir), { recursive: true });
  const put = (name, bytes) => { fs.writeFileSync(path.join(home, dir, name), bytes); return `${dir}/${name}`; };
  const PNG = Buffer.from("89504e470d0a1a0a00", "hex"), JPG = Buffer.from("ffd8ffe000", "hex"), WEBP = Buffer.from("RIFF0000WEBPVP8 "), GIF = Buffer.from("GIF89a..");
  const sent = (files, words = "מה בתמונה?") => withPictures(home, withFiles(ID, words, files));
  const kinds = (c) => (typeof c === "string" ? c : c.slice(1).map((b) => b.source.media_type));
  const png = put("00000001-צילום מסך.png", PNG), text = withFiles(ID, "מה בתמונה?", [png]);
  assert.deepEqual(sent([png]), [{ type: "text", text }, { type: "image", source: { type: "base64", media_type: "image/png", data: PNG.toString("base64") } }],
                   "the text first, whole, with the path; then the picture");
  assert.deepEqual(kinds(sent([png, put("00000002-a.png", JPG), put("00000003-b", WEBP), put("00000004-c.gif", GIF)])),
                   ["image/png", "image/jpeg", "image/webp", "image/gif"], "several, each by its bytes: a JPEG named .png is a JPEG");
  assert.deepEqual(kinds(sent([png], "")), ["image/png"], "a picture with no words");
  assert.deepEqual(kinds(sent([put("00000005-r.pdf", "%PDF-1.7"), png])), ["image/png"], "a document beside it stays a path");
  for (const [why, f] of [["a document", put("00000006-t.xlsx", "PK..")], ["a text named .png", put("00000007-x.png", "#!/bin/sh")], ["an empty file", put("00000008-e.png", "")], ["one that is gone", `${dir}/00000009-gone.png`]])
    assert.equal(sent([f]), withFiles(ID, "מה בתמונה?", [f]), `${why}: the message as it was`);
  fs.symlinkSync("/etc/hostname", path.join(home, dir, "0000000a-l.png"));
  assert.equal(typeof sent([`${dir}/0000000a-l.png`]), "string", "a link is not followed");
  assert.equal(withPictures(home, "ראה ~/.claude/uploads/bina-door/../0000000b-x.png"), "ראה ~/.claude/uploads/bina-door/../0000000b-x.png", "nothing outside the uploads");
  const big = put("0000000c-big.png", Buffer.concat([PNG, Buffer.alloc(12 << 20)])), big2 = put("0000000d-big.png", Buffer.concat([PNG, Buffer.alloc(12 << 20)]));
  assert.deepEqual(kinds(sent([big, big2, png])), ["image/png", "image/png"], "past the message's room a picture stays a path, and a smaller one after it still goes in");
  fs.rmSync(home, { recursive: true, force: true });
});

test("every message to the CLI passes there, and its history shows no note of the CLI's own", () => {
  const src = fs.readFileSync(new URL("../claude.mjs", import.meta.url), "utf8");
  assert.equal((src.match(/type: "user", message: \{ role: "user", content: /g) || []).length, 1, "one place writes a message");
  assert.match(src, /content: withPictures\(this\.hub\.env\.HOME, text\)/);
  assert.match(src, /!\(e\.isMeta && b\.text\.startsWith\("\[Image: "\)\)/);
});

test("a message asks for them", () => {
  const src = fs.readFileSync(new URL("../claude.mjs", import.meta.url), "utf8");
  assert.match(src, /hub\.message = \(s, b = \{\}\) => \{\n\s+const text = withFiles\(s\.id, .*b\.files\);/);
});
