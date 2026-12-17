// The office's folder after a sign-in (home-folder.mjs, DGO-1920): handed once per NEW account, never to one that
// has worked here (in any folder, the app's scratch workspace aside — DGO-2002), never mid-work (an adapter restart
// must not move a working screen), never while signed out — and a failed hand-off is tried again, not marked done.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { atWork, createHomeFolder, decide, hasSessions, recordsOf, sessionFiles } from "../home-folder.mjs";

const OFFICE = "/mnt/c/Users/user/Desktop/Desktop/MyDGO";

function desk({ account, sessions = [] }) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "home-folder-"));
  fs.mkdirSync(path.join(d, ".config", "Claude"), { recursive: true });
  if (account) fs.writeFileSync(path.join(d, ".config", "Claude", "config.json"), JSON.stringify({ lastKnownAccountUuid: account }));
  sessions.forEach(([acct, cwd], i) => {
    const dir = path.join(d, ".config", "Claude", "claude-code-sessions", acct, "org");
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, `local_${i}.json`), JSON.stringify({ sessionId: `local_${i}`, cwd }));
  });
  return d;
}

test("decide: only a signed-in account, never handed, that has not worked here", () => {
  assert.equal(decide({ signedIn: false, account: "a", handed: [], worked: false }).hand, null);
  assert.equal(decide({ signedIn: null, account: "a", handed: [], worked: false }).hand, null);
  assert.equal(decide({ signedIn: true, account: null, handed: [], worked: false }).hand, null);
  assert.equal(decide({ signedIn: true, account: "a", handed: ["a"], worked: false }).hand, null);
  assert.equal(decide({ signedIn: true, account: "a", handed: [], worked: true }).hand, null);
  assert.equal(decide({ signedIn: true, account: "a", handed: [], worked: false, busy: true }).hand, null);
  assert.equal(decide({ signedIn: true, account: "a", handed: ["b"], worked: false }).hand, "a");
});

test("the sessions the app can open are the signed-in account's — every store when no account is named", () => {
  const names = (d) => sessionFiles(d).map((f) => path.basename(path.dirname(path.dirname(f))) + "/" + path.basename(f)).sort();
  assert.deepEqual(names(desk({ account: "new", sessions: [["old", "/a"], ["new", "/b"]] })), ["new/local_1.json"]);
  assert.deepEqual(names(desk({ sessions: [["old", "/a"], ["new", "/b"]] })), ["new/local_1.json", "old/local_0.json"]);
  const odd = desk({ sessions: [["old", "/a"]] });
  fs.writeFileSync(path.join(odd, ".config", "Claude", "config.json"), JSON.stringify({ lastKnownAccountUuid: 7 }));
  assert.deepEqual(names(odd), ["old/local_0.json"]);   // not a string: no account named, so nothing is hidden
});

test("sessions count for their own account only, in any folder", () => {
  const d = desk({ account: "new", sessions: [["old", "/somewhere/else"]] });
  assert.equal(hasSessions(d, "old"), true);
  assert.equal(hasSessions(d, "new"), false);
});

test("a session started with no folder (the app's scratch workspace) is not work in a folder (DGO-2002)", () => {
  const scratch = "/config/.config/Claude/scratch-workspaces/acct/org/scratch-2026-11-18-f3ef74";
  assert.equal(hasSessions(desk({ account: "a", sessions: [["a", scratch]] }), "a"), false);
  assert.equal(hasSessions(desk({ account: "a", sessions: [["a", scratch], ["a", "/repo"]] }), "a"), true);
  // a folder of the person's own that is merely named so, a record with no cwd, one it cannot read: all work
  assert.equal(hasSessions(desk({ account: "a", sessions: [["a", "/home/u/scratch-workspaces/x"]] }), "a"), true);
  assert.equal(hasSessions(desk({ account: "a", sessions: [["a", undefined]] }), "a"), true);
  const d = desk({ account: "a", sessions: [["a", scratch]] });
  const [rec] = fs.globSync(path.join(d, ".config/Claude/claude-code-sessions/a/*/local_*.json"));
  fs.writeFileSync(rec, "{\"cwd\": \"/con");                // caught mid-write
  assert.equal(hasSessions(d, "a"), true);
});

test("a scratch-only account is handed the office, once it has been quiet for a while (DGO-2002)", async () => {
  const scratch = "/config/.config/Claude/scratch-workspaces/a/o/scratch-2026-11-18-f3ef74";
  const d = desk({ account: "a", sessions: [["a", scratch]] });
  const rec = fs.globSync(path.join(d, ".config/Claude/claude-code-sessions/a/*/local_*.json"))[0];
  const calls = [];
  const h = createHomeFolder({ desk: d, folders: [OFFICE], stateFile: path.join(d, "s.json"), signedIn: () => true,
    log: () => {}, drive: async (a) => { calls.push(a); } });
  assert.equal(atWork(d, "a"), true);                        // the record was just written: at work
  await h.tick();
  assert.equal(calls.length, 0);                             // a working screen is not moved
  const old = (Date.now() - 10 * 60000) / 1000;
  fs.utimesSync(rec, old, old);
  await h.tick();
  assert.deepEqual(calls, [["home", OFFICE]]);               // quiet now: handed, once
});

test("a new account is handed the office once; a failed hand-off is tried again", async () => {
  const d = desk({ account: "new", sessions: [["old", OFFICE]] });
  const stateFile = path.join(d, "home-folder.json");
  const calls = [];
  let fail = true;
  const h = createHomeFolder({
    desk: d, folders: [OFFICE, "/workspace/office"], stateFile, signedIn: () => true, log: () => {},
    drive: async (args) => { calls.push(args); if (fail) throw new Error("the view was loading"); },
  });
  await h.tick();
  assert.deepEqual(calls, [["home", OFFICE]]);
  assert.equal(fs.existsSync(stateFile), false);           // not marked: the next minute tries again
  fail = false;
  await h.tick();
  assert.deepEqual(JSON.parse(fs.readFileSync(stateFile, "utf8")).handed, ["new"]);
  await h.tick();
  assert.equal(calls.length, 2);                             // once, and never again for this account
});

test("an account that has worked here (any folder), or a signed-out app, is never handed it", async () => {
  const d = desk({ account: "old", sessions: [["old", "/repo/some-worktree"]] });
  const calls = [];
  const mk = (signedIn) => createHomeFolder({ desk: d, folders: [OFFICE], stateFile: path.join(d, "s.json"),
    signedIn: () => signedIn, log: () => {}, drive: async (a) => { calls.push(a); } });
  await mk(true).tick();
  await mk(false).tick();
  assert.equal(calls.length, 0);
});

test("recordsOf: each record parsed once until its file changes; one just written, again; a changed one, seen (DGO-2818)", () => {
  const d = desk({ account: "a", sessions: [["a", OFFICE], ["a", OFFICE]] });
  const files = sessionFiles(d);
  const old = new Date(Date.now() - 60_000);
  files.forEach((f) => fs.utimesSync(f, old, old));                 // written a minute ago
  const cache = new Map();
  const first = recordsOf(d, cache);
  assert.deepEqual([...first.keys()].sort(), ["local_0", "local_1"]);
  assert.equal(cache.size, 2);
  const parse = JSON.parse;
  let parsed = 0;
  JSON.parse = (...a) => { parsed++; return parse(...a); };
  try {
    const again = recordsOf(d, cache);
    assert.equal(parsed, 1, "only the config read again, no record");   // currentAccount reads config.json
    assert.equal(again.get("local_0"), first.get("local_0"), "the same record, not parsed again");
    fs.writeFileSync(files[0], JSON.stringify({ sessionId: "local_0", cwd: OFFICE, title: "renamed" }));
    parsed = 0;
    assert.equal(recordsOf(d, cache).get("local_0").title, "renamed", "a changed file is read");
    assert.equal(parsed, 2);
    assert.equal(cache.has(files[0]), false, "…and, written this second, not kept yet");
    parsed = 0;
    recordsOf(d, cache);
    assert.equal(parsed, 2, "a file of this second is read on the next pass too");
  } finally {
    JSON.parse = parse;
  }
  fs.rmSync(files[1]);
  assert.deepEqual([...recordsOf(d, cache).keys()], ["local_0"]);
  assert.equal(cache.has(files[1]), false, "a removed record is forgotten");
  fs.writeFileSync(files[0], "{ half a rec");
  assert.equal(recordsOf(d, cache).size, 0, "a record mid-write is skipped, as before");
});
