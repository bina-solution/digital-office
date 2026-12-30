// test_search.mjs — the search in every conversation (search.mjs, DGO-3360), on a home of its own:  node test_search.mjs
import { mkdirSync, mkdtempSync, rmSync, writeFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { zstdCompressSync } from "node:zlib";
import { createSearch, runProcess as real } from "./search.mjs";

// node 22's zstd stream ends after the first packed piece, 24's (the image's) reads them all
if (parseInt(process.versions.node, 10) < 24) { console.log(`NOT RUN needs node 24, as Azaria's image has (here: ${process.versions.node})`); process.exit(1); }
let bad = 0;
const check = (ok, what, got) => { console.log(`${ok ? "ok  " : "BAD "} ${what}${ok ? "" : ` — ${JSON.stringify(got)}`}`); if (!ok) bad++; };
const home = mkdtempSync(path.join(tmpdir(), "search-"));
const user = (seq, text, kind = "user") => ({ type: "user/message", seq, time: 1798400000000 + seq, data: { content: [{ type: "text", text }], source: { kind } } });
const says = (seq, text, more = []) => ({ type: "assistant/message", seq, time: 1798400000000 + seq, data: { message: { content: [{ type: "text", text }, ...more] } } });
// the harness appends packed pieces to one file: two of them here, as on the disk
const talk = (id, ...parts) => {
  const d = path.join(home, "sessions", "--office--", id); mkdirSync(d, { recursive: true });
  writeFileSync(path.join(d, "session.v4.jsonl.zstd"), Buffer.concat(parts.map((p) => zstdCompressSync(Buffer.from(p.map((e) => JSON.stringify(e)).join("\n") + "\n")))));
};
try {
  talk("session-a", [user(1, "תשלח את החשבונית לרואה החשבון"), says(2, "שלחתי.", [{ type: "reasoning", text: "סוד־המחשבה" }])], [says(9, "Done: invoice 4711 «נשלחה» 100%")]);
  talk("session-b", [user(1, "מה מזג האוויר?"), user(2, "הודעת־תוסף שלא אדם כתב", "plugin"), { type: "tool/result", seq: 3, data: { text: "פלט־של־כלי" } }]);
  mkdirSync(path.join(home, "claude"));
  writeFileSync(path.join(home, "claude", "local_c.json"), JSON.stringify({ events: [{ type: "user", seq: 1, at: "2026-12-28T10:00:00Z", text: "עוד חשבונית אחת", source: "user" }] }));
  const s = createSearch({ home, fresh: 60000 }), ids = (r) => r.items.map((i) => i.sessionId).sort().join();
  const first = await s.search("חשבונית");
  check(ids(first) === "local_c,session-a" && first.pending === 0, "a part of a word is found, in Azaria's conversations and in Claude's", first);
  check(first.items.find((i) => i.sessionId === "session-a")?.snippet.includes("החשבונית"), "the words around it come with it", first.items);
  check(ids(await s.search("INVOICE 4711")) === "session-a", "every word, in any case, from the second packed piece too", null);
  check(ids(await s.search("מה מזג")) === "session-b", "a word of two letters is looked for as well", null);
  for (const w of ["סוד־המחשבה", "פלט־של־כלי", "הודעת־תוסף"]) check(!(await s.search(w)).items.length, `not what nobody said (${w})`, w);
  for (const w of ['"', "OR *", "' ; DROP TABLE said", "NEAR(", "%"]) { const r = await s.search(w).catch((e) => e.message); check(Array.isArray(r.items), `a sign is a sign (${w})`, r); }
  check(ids(await s.search("100%")) === "session-a", "…and is found as written", null);
  talk("session-b", [user(1, "מה מזג האוויר?"), says(2, "גשם בחיפה")]);
  const soon = createSearch({ home, fresh: 1 }), early = await soon.search("בחיפה");   // asked before the build could read it
  check(ids(early) === "session-b" || early.pending === 1, "words not read yet are said to be, never a plain «nothing found»", early);
  await soon.warm();
  check(ids(await s.search("בחיפה")) === "session-b", "what was said since the last search is found", null);
  rmSync(path.join(home, "sessions", "--office--", "session-a"), { recursive: true });
  check(ids(await s.search("חשבונית")) === "local_c", "a conversation that was deleted is not found any more", null);
  check((statSync(path.join(home, "cache", "search.db")).mode & 0o777) === 0o600, "the index is its owner's alone", null);
  writeFileSync(path.join(home, "sessions", "--office--", "session-b", "session.v4.jsonl.zstd"), Buffer.concat([zstdCompressSync(Buffer.from(JSON.stringify(user(1, "שורה שלמה")) + "\n")), zstdCompressSync(Buffer.from("x".repeat(4000))).subarray(0, 9)]));
  check(ids(await s.search("שורה שלמה")) === "session-b", "a log that is being written gives what is whole in it", null);
  // only what is in his list: another conversation is never shown, nor counted before the limit
  const list = await s.search("חשבונית", { ids: ["session-b"] });
  check(!list.items.length, "a Claude conversation in no list is not shown", list);
  writeFileSync(path.join(home, "claude", "list-claude-code.json"), JSON.stringify({ rows: [{ id: "local_c", title: "חשבוניות" }] }));
  const listed = await s.search("חשבונית", { ids: ["session-b"] });
  check(ids(listed) === "local_c" && listed.items[0].title === "חשבוניות", "one that is in a list Azaria keeps is, with its title, app or no app", listed);
  for (let i = 0; i < 4; i++) talk(`session-x${i}`, [says(100 + i, "חשבונית שאיש לא רואה")]);
  const few = await s.search("חשבונית", { ids: ["session-b"], limit: 1 });
  check(ids(few) === "local_c" && !few.hasMore, "hidden ones do not push out the ones he sees", few);
  talk("session-l", [says(1, `${"מילה ".repeat(9000)} סוף־ארוך`)]);
  check(ids(await s.search("סוף־ארוך")) === "session-l", "the end of a long answer is found too", null);
  // a question while a long build is running: it answers from what is there, and says how much is missing
  let end; const slow = createSearch({ home, fresh: 50, run: (a, i, m) => (a[0] === "build" ? new Promise((r) => { end = () => r({}); }) : real(a, i, m)) });
  const during = await slow.search("חשבונית"); end();
  check(during.items.length > 0 && during.pending === 0, "a question does not wait for the build", during);
  writeFileSync(path.join(home, "cache", "search.db"), "not a database at all, ".repeat(400));
  for (const x of ["-wal", "-shm"]) rmSync(path.join(home, "cache", `search.db${x}`), { force: true });
  check(ids(await s.search("בחיפה")) === "" && ids(await s.search("אחת")) === "local_c", "a broken index is made again by itself", null);
  // a build that was cut in the middle of a conversation reads it again
  const cut = new (await import("node:sqlite")).DatabaseSync(path.join(home, "cache", "search.db"));
  const stamp = cut.prepare("SELECT stamp FROM talk WHERE id='local_c'").get().stamp;
  cut.exec("DELETE FROM said WHERE id='local_c'"); cut.prepare("UPDATE talk SET stamp=?, first=0, last=0 WHERE id='local_c'").run(`try1 ${stamp}`);
  check(ids(await s.search("אחת")) === "local_c", "a conversation whose reading was cut is read again", null);
  cut.prepare("UPDATE talk SET stamp=? WHERE id='local_c'").run(`try3 ${stamp}`);
  const left = await s.search("אחת"); cut.close();
  check(left.pending === 0 && ids(left) === "local_c", "one that always fails is left as it was, and not for ever pending", left);
  const all = await Promise.all(["חשבונית", "שלמה", "אחת"].map((w) => s.search(w).catch((e) => ({ items: [], e: e.message }))));
  check(all.every((r) => r.items.length > 0), "searches at once do not trip on each other", all);
} finally { rmSync(home, { recursive: true, force: true }); }
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
