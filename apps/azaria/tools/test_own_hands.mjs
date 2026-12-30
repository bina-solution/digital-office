// DGO-4617 («עזריה מושלם» r17, r18, r20): Azaria's own hands, tried on real files and real commands. The harness's file
// system, its shell and its child processes are mounted as the harness mounts them, in a folder of the test's own; nothing
// of the DGO is read or written. Before it these held by the harness's word only, and one did not: a whole-file write of a
// Windows file left it with Unix line ends (measured 2026-12-28), so the row «line ends are kept» was not true.
// Run: node test_own_hands.mjs [edit|shell|secrets]   (exit 1 on a failed check; G72 runs it in the azaria image; without
// the harness it is NOT RUN, never a pass).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";
const load = async (pkg) => {
  const d = (fs.existsSync(PNPM) ? fs.readdirSync(PNPM) : []).find((x) => x.startsWith(`@deepseek-ai+${pkg}@`));
  if (!d) { console.error(`No module named '@deepseek-ai/${pkg}' — the harness is not installed here; this test runs in the azaria image`); process.exit(1); }
  const dir = path.join(PNPM, d, "node_modules", "@deepseek-ai", pkg), at = JSON.parse(fs.readFileSync(path.join(dir, "package.json"), "utf8"));
  const e = at.exports?.["."], file = (typeof e === "string" ? e : e?.default || e?.import || e?.node) || at.main || "./lib/index.js";
  return import(pathToFileURL(path.join(dir, typeof file === "string" ? file : file.default)).href);
};
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const only = process.argv[2] || "";
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "own-hands-"));
process.on("exit", () => fs.rmSync(dir, { recursive: true, force: true }));

// a secret in the harness's own process, and one in the project's own `.env`: neither may reach a command of hers
process.env.OWN_HANDS_API_KEY = "sk-in-the-process";
fs.writeFileSync(path.join(dir, ".env"), "OWN_HANDS_FROM_FILE=from-the-project\n");

const { Context } = await load("cordis");
const ctx = new Context();
const mounted = async (key, plugin, config) => {
  await ctx.plugin(plugin, config);
  for (let i = 0; i < 100 && !ctx.get(key); i += 1) await new Promise((r) => setTimeout(r, 20));
  if (!ctx.get(key)) { console.error(`FAIL the harness's «${key}» did not come up`); process.exit(1); }
  return ctx.get(key);
};

if (!only || only === "edit") {
  const own = await mounted("fs", (await load("dsh-fs-local")).default, { cwd: dir });
  const file = (n, text, mode) => { const p = path.join(dir, n); fs.writeFileSync(p, text); if (mode) fs.chmodSync(p, mode); return p; };
  const text = (p) => fs.readFileSync(p, "utf8"), mode = (p) => (fs.statSync(p).mode & 0o777).toString(8);
  const win = file("run.cmd", "one\r\ntwo\r\nthree\r\n", 0o755), w = await own.resolve(win);
  await own.editText(w, { oldString: "two", newString: "TWO\nmore" });
  check(text(win), "one\r\nTWO\r\nmore\r\nthree\r\n", "an edit of a Windows file: its line ends stay, the new line has them too");
  check(mode(win), "755", "…and it can still be run");
  await own.writeText(w, "a\nb\n");
  check([text(win), mode(win)], ["a\r\nb\r\n", "755"], "the whole file written again: the same line ends, the same right to run");
  const lin = file("run.sh", "one\ntwo\n", 0o755), l = await own.resolve(lin);
  await own.writeText(l, "a\nb\n");
  check([text(lin), mode(lin)], ["a\nb\n", "755"], "a Unix file stays a Unix file");
  await own.writeText(await own.resolve(path.join(dir, "new.txt")), "a\nb\n");
  check(text(path.join(dir, "new.txt")), "a\nb\n", "a new file is written as given");

  const many = file("many.txt", Array.from({ length: 12 }, (_, i) => `line-${i}.`).join("\n")), m = await own.resolve(many);
  await Promise.all(Array.from({ length: 12 }, (_, i) => own.editText(m, { oldString: `line-${i}.`, newString: `done-${i}.` })));
  check(text(many).split("\n").filter((x) => x.startsWith("done-")).length, 12, "twelve edits of one file at once: none lost (one at a time)");

  const big = file("big.txt", "x".repeat(2_000_000)), b = await own.resolve(big);
  let torn = 0, reads = 0, done = false;
  const reader = (async () => { while (!done) { const s = fs.statSync(big).size; reads += 1; if (s !== 2_000_000 && s !== 3_000_000) torn += 1; await new Promise((r) => setImmediate(r)); } })();
  await own.writeText(b, "y".repeat(3_000_000));
  done = true; await reader;
  check([torn, reads > 0], [0, true], "a big file being written: whoever reads it sees the old whole or the new whole, never half");
  check(fs.readdirSync(dir).filter((n) => /tmp|stag/i.test(n)), [], "…and nothing is left beside it");
  let stale = null;
  const seen = await own.stat(m).catch(() => null);
  fs.writeFileSync(many, "someone else wrote");
  await own.editText(m, { oldString: "done-1.", newString: "x" }, seen?.version ? { kind: "version", version: seen.version } : { version: "old" }).catch((e) => { stale = e.code; });
  check([stale, text(many)], ["FS_STALE_VERSION", "someone else wrote"], "a file that changed since it was read: the edit is refused, the other's words stand");
}

if (!only || only === "shell" || only === "secrets") {
  await mounted("subprocess", (await load("dsh-subprocess-local")).default, {});
  const sh = await mounted("shell", (await load("dsh-bash-local")).default, { cwd: dir });
  const run = async (command, more = {}) => {
    const t = Date.now(), r = await (await sh.execute(sh.resolve({ command, ...more }))).result();
    return { ...r, ms: Date.now() - t };
  };
  const out = (r) => String(r.stdout?.text ?? r.stdout ?? "").trim();
  if (only !== "secrets") {
    const ask = await run("read -p 'sure? ' a; echo \"[$a]\"", { timeoutMs: 8000 });
    check([out(ask), ask.ms < 5000], ["[]", true], "a command that waits for a keyboard: there is none, it ends at once and does not hang");
    const grep = await run("grep nothing .env");
    check([grep.exitCode, grep.timedOut ?? false], [1, false], "grep that found nothing: exit 1 is told as it is, not thrown as a failure");
    const pager = await run("echo \"$PAGER/$GIT_PAGER/$TERM\"");
    check(out(pager), "cat/cat/dumb", "no pager waits for a key");
    // a long command: at its limit it is handed over to the background, alive, and its end is still told
    const long = await sh.execute(sh.resolve({ command: "sleep 1; echo finished", timeoutMs: 200, onExpiry: "none" }));
    await new Promise((r) => setTimeout(r, 500));
    const alive = long.status, end = await long.result();
    check([alive, end.exitCode, out(end)], ["running", 0, "finished"], "a command past its limit goes on in the background, and its end is told");
    const tool = fs.readFileSync(path.join(PNPM, fs.readdirSync(PNPM).find((x) => x.startsWith("@deepseek-ai+dsh-tool-bash@")), "node_modules/@deepseek-ai/dsh-tool-bash/lib/index.js"), "utf8");
    const profile = path.join(path.dirname(PNPM), ".."), presets = path.join(profile, "agent-presets");
    const rows = ["cordis.patch.yml", ...fs.readdirSync(presets).map((d) => `agent-presets/${d}/preset.patch.yml`)].filter((n) => fs.existsSync(path.join(profile, n)));
    check([/config\.promoteOnTimeout \?\? true/.test(tool), rows.length > 1, rows.filter((n) => /promoteOnTimeout: false|enableRunInBackground: false/.test(fs.readFileSync(path.join(profile, n), "utf8")))],
      [true, true, []], "…which is what her shell tool asks for, and no preset of the DGO turns it off");
  }
  if (only !== "shell") {
    const env = await run("echo \"[$OWN_HANDS_API_KEY][$OWN_HANDS_FROM_FILE]\"; env | grep -c OWN_HANDS_ || true");
    check(out(env), "[][]\n0", "a key of the process, or of the project's .env, is not in a command's environment");
  }
}
if (only === "secrets" || !only) {
  const home = process.env.DSH_HOME || "/data/dsh";                    // (a throwaway of the image has no home of hers: nothing to close)
  if (fs.existsSync(`${home}/api-token`)) for (const p of [home, `${home}/sessions`, `${home}/api-token`]) if (fs.existsSync(p))
    check((fs.statSync(p).mode & 0o077).toString(8), "0", `${path.basename(p)}: closed to everyone but Azaria`);
}
if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
process.exit(0);
