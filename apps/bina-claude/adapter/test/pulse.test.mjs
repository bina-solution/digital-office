// The app's pulse before a start under critical memory (server.mjs pulseSays, DGO-3982): only the tree's own «the app
// did not answer» holds a start; no tree, no app found, or no answer is the old way — the drive says its own word.
import test from "node:test";
import assert from "node:assert/strict";
import { pulseSays } from "../server.mjs";

test("pulseSays: the app answered, or nothing of the tree is here → a start may be typed", () => {
  for (const a of [{ ok: true, took: 0.55 }, { ok: true, asked: false }, null, undefined, "x", { no_tree: "FileNotFoundError" },
                   { ok: false, why: "bus" }, { ok: false, why: "app" }]) assert.equal(pulseSays(a), null, JSON.stringify(a));
});

test("pulseSays: the tree's own «not answered» words, «busy» and «late» → why no start is typed now", () => {
  assert.equal(pulseSays({ ok: false, why: "read failed twice: the app answered one call only after 0.9 s — nothing else was asked of it" }),
               "read failed twice: the app answered one call only after 0.9 s — nothing else was asked of it");
  assert.equal(pulseSays({ ok: false, why: "busy" }), "busy");
  assert.equal(pulseSays({ ok: false, why: "late" }), "late");
  assert.equal(pulseSays({ ok: false }), "no answer");
});
