// words.mjs — a few words from the CLI's small model, with no session (DGO-4459): POST /v1/words {system, text} → {text}.
//
// For the DGO's own small asks — a conversation's title (apps/azaria/adapter/titles.mjs) when the provider that writes them
// has no balance. One `claude -p` that ends with its answer: no tools, none of the checkout's or the account's settings and
// instructions (measured 2026-12-27 on 2.1.355: 662 tokens in, 2 s), and no transcript, so it is no conversation in anyone's
// list. One at a time, and it takes no place among the turns.
import { spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { Fail } from "./claude.mjs";

const MAX_CHARS = 8000;

export function createWords({ bin, env, cwd = tmpdir(), timeoutMs = 45000 }) {
  let busy = false;
  return async function words(b) {
    const text = String((b && b.text) || "").trim(), system = String((b && b.system) || "").trim();
    if (!text || !system) throw new Fail(400, "words", "system and text are required");
    if (text.length + system.length > MAX_CHARS) throw new Fail(413, "too-large", `at most ${MAX_CHARS} characters`);
    if (busy) throw new Fail(429, "busy", "one at a time");
    busy = true;
    try {
      const args = ["-p", "--model", "haiku", "--tools", "", "--setting-sources", "", "--no-session-persistence", "--output-format", "json", "--system-prompt", system];
      const said = await new Promise((resolve, reject) => {
        const p = spawn(bin, args, { cwd, env, stdio: ["pipe", "pipe", "ignore"] });
        const late = setTimeout(() => { p.kill("SIGKILL"); reject(new Fail(504, "timeout", `no answer in ${timeoutMs / 1000} s`)); }, timeoutMs);
        let out = "";
        p.stdout.setEncoding("utf8");
        p.stdout.on("data", (c) => { out += c; });
        p.stdin.on("error", () => { /* it ended before it read: its answer says why */ });
        p.on("error", (e) => { clearTimeout(late); reject(new Fail(502, "no-start", e.message)); });
        p.on("close", () => { clearTimeout(late); resolve(out); });
        p.stdin.end(text);                                // on stdin: a text that starts with «-» is no flag
      });
      let r = {};
      try { r = JSON.parse(said); } catch { /* not its answer */ }
      if (r.is_error || typeof r.result !== "string") throw new Fail(502, "provider", String(r.result || "no answer").slice(0, 300));
      return { text: r.result };
    } finally { busy = false; }
  };
}
