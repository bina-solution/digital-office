// between.mjs — a session never runs a long stretch of commands with no word to the person reading it (DGO-4537).
//
// Azaria's own engine has this floor as a plugin (apps/azaria/plugins/talk-between, DGO-2758); a session of Claude Code never
// passes through that engine, so here it stands on the CLI's own seam: a `PostToolBatch` hook of type `http`, given to each
// process by `--settings` beside the hooks of the checkout (they merge). It fires once a batch of tool calls is done, before
// the model's next step, and its answer's `additionalContext` is read by that step. Nothing is spawned, and an adapter that
// does not answer costs nothing: a hook that fails lets the turn go on.
//
// THE COUNT is the session's (claude.mjs, `silent`): its tool calls since its last visible words. Past AFTER of them the next
// step is told to speak and go on — never refused (the owner, msg 6765: «השומר לא צריך להגיד לו לעצור אלא פשוט לדבר ולהמשיך»).
// Told after 4, not after 6: calls come in batches of up to four, and «6 at most» is his ceiling (msg 2696: «2-3 גג 6»).
import http from "node:http";

export const AFTER = 3;
export const reminder = (n) => `The person reading you has heard nothing from you for ${n} commands. They see only your words, never your commands or your thinking. Before your next command, tell them in a sentence or two, in the language you answer them in, what you found and what comes next. Then go on working: do not stop, and do not end the turn.`;

/** What a word to the person is, in a `thinking` block. The current models write their line between commands as a PROGRESS
 *  UPDATE, and the API returns it inside a thinking block; shown with `display: "updates"`, every such block that has text is
 *  one, and the model's reasoning comes empty (platform.claude.com/docs/en/build-with-claude/thinking/progress-updates). The
 *  CLI says which display a block came with: `thinking_display` on its stdout, `thinkingDisplay` in its transcript. With
 *  any other display the text may be reasoning, and stays so. */
export const isUpdate = (text, display) => display === "updates" && !!String(text || "").trim();

/** @param silentOf - a session's uuid → its tool calls since its last words (undefined: not a session of this copy) */
export function createBetween({ silentOf, after = AFTER, log = () => {} }) {
  let port = 0;
  const srv = http.createServer((req, res) => {
    const chunks = [];
    let size = 0;
    // a batch's input carries every tool's output: only its head is kept, and only to know a sub-agent's batch by it
    req.on("data", (c) => { if (size < 65536) chunks.push(c); size += c.length; });
    req.on("error", () => {});
    req.on("end", () => {
      const head = Buffer.concat(chunks).toString("utf8").split('"tool_calls"')[0];
      const n = /"agent_id"\s*:\s*"/.test(head) ? 0 : silentOf(decodeURIComponent(req.url.slice(1))) || 0;
      res.setHeader("content-type", "application/json");
      res.end(n > after ? JSON.stringify({ hookSpecificOutput: { hookEventName: "PostToolBatch", additionalContext: reminder(n) } }) : "{}");
    });
  });
  const ready = new Promise((resolve) => {
    srv.on("error", (e) => { log(`no reminder to speak between commands: ${e.message}`); resolve(false); });
    srv.listen(0, "127.0.0.1", () => { port = srv.address().port; resolve(true); });
  });
  srv.unref();
  return {
    ready,
    /** the process's own settings: the hook, and the display that tells an update from reasoning, whatever a person's
     *  settings.json says (`showThinkingSummaries` would bring both with text and nothing to tell them apart) */
    settings: (uuid) => JSON.stringify({ showThinkingSummaries: false,
      ...(port ? { hooks: { PostToolBatch: [{ hooks: [{ type: "http", url: `http://127.0.0.1:${port}/${uuid}`, timeout: 5 }] }] } } : {}) }),
    close: () => srv.close(),
  };
}
