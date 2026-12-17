// The driver's source in parts (server.mjs driverArgs, DGO-3344): Linux takes at most 128 KiB in one argument, and the
// driver reached its 112 KiB guard with no room for the close of the app's toasts. Every part fits, the parts give the
// source back, cuts fall at line ends, and python3 runs the joined source with the driver's own argv.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { driverArgs } from "../server.mjs";

const ARG_MAX_ONE = 128 * 1024;
const here = path.dirname(fileURLToPath(import.meta.url));
const parts = (a) => a.slice(3);

test("the real driver: every part under one argument's limit, joined it is the source", () => {
  const source = fs.readFileSync(path.join(here, "..", "..", "desktop", "drive"), "utf8");
  const a = driverArgs(source);
  assert.deepEqual(a.slice(0, 2), ["-I", "-c"]);
  for (const p of parts(a)) assert.ok(Buffer.byteLength(p) < ARG_MAX_ONE, `${Buffer.byteLength(p)} bytes in one part`);
  assert.equal(parts(a).join(""), source);
});

test("a Hebrew-heavy source is cut by bytes, at line ends", () => {
  const line = "# " + "שלום ".repeat(40) + "\n";              // ~400 bytes, ~200 characters
  const source = line.repeat(1200);                          // ~480 KB
  const a = driverArgs(source);
  assert.ok(parts(a).length >= 5);
  for (const p of parts(a)) {
    assert.ok(Buffer.byteLength(p) <= 100 * 1024);
    assert.ok(p.endsWith("\n"));
  }
  assert.equal(parts(a).join(""), source);
});

test("a short source is one part; an empty one still gives python one", () => {
  assert.equal(parts(driverArgs("print(1)\n")).length, 1);
  assert.deepEqual(parts(driverArgs("")), [""]);
});

test("python3 runs the joined parts and the driver's argv is its own", () => {
  const body = "# pad\n".repeat(40000) + "import sys\nprint(repr(sys.argv[1:]), __name__)\n";   // ~240 KB: three parts
  const a = driverArgs(body);
  assert.ok(parts(a).length >= 3);
  const r = spawnSync("python3", [...a, "reap", "2"], { encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  assert.equal(r.stdout.trim(), "['reap', '2'] __main__");
});
