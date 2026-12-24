// node apps/azaria/adapter/test_released.mjs — the port goes back when the office's version has no azaria (DGO-4070).
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { gone, watchRelease } from "./released.mjs";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const root = mkdtempSync(join(tmpdir(), "azaria-released-"));
const app = join(root, "apps", "azaria"), manifest = join(app, "app.json");
const put = () => { mkdirSync(app, { recursive: true }); writeFileSync(manifest, "{}"); };
try {
  put(); writeFileSync(join(root, "dgo"), "");
  const stops = [], names = ["azaria-test", "azaria-llm-routes-test"];
  let end = watchRelease({ office: root, names, settle: 300, stop: async (n) => { stops.push(n); return true; }, log: () => {} });
  await wait(500);
  assert.deepEqual(stops, [], "an office that has the app: nothing is stopped");
  rmSync(manifest); await wait(60); put(); await wait(600);
  assert.deepEqual(stops, [], "a checkout being written takes the file away and puts it back: nothing is stopped");
  rmSync(manifest); await wait(700);
  assert.deepEqual(stops, [names], "the app left the checkout: both containers, once");
  end();

  end = watchRelease({ office: root, names, settle: 50, stop: async (n) => { stops.push(n); return true; }, log: () => {} });
  await wait(300);
  assert.equal(stops.length, 2, "started again on such a checkout (the machine restarted): seen at the start too");
  end();

  rmSync(join(root, "dgo"));
  assert.equal(gone(root), false, "an empty mount is not a version without the app");
  writeFileSync(join(root, "bbox"), "");   // until cli-108
  assert.equal(gone(root), true, "a version before 0.4 has bbox in place of dgo");

  // run by itself at a container's start: the stop goes to the engine at once
  const bin = join(root, "bin"), asked = join(root, "asked");
  mkdirSync(bin); writeFileSync(join(bin, "docker"), `#!/bin/sh\necho "$@" >> '${asked}'\n`, { mode: 0o755 });
  const run = () => spawnSync(process.execPath, [fileURLToPath(new URL("./released.mjs", import.meta.url)), "--once"],
    { env: { ...process.env, PATH: `${bin}:${process.env.PATH}`, DSH_OFFICE_ROOT: root, DEPLOYMENT_NAME: "test" }, encoding: "utf8" });
  assert.equal(run().status, 0);
  assert.equal(readFileSync(asked, "utf8"), "stop azaria-test azaria-llm-routes-test\n");
  put(); run();
  assert.equal(readFileSync(asked, "utf8").split("\n").length, 2, "an office that has the app: nothing is asked");
  console.log("released: ok");
} finally { rmSync(root, { recursive: true, force: true }); }
