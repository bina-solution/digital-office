// updates.mjs — the words of a step that could only speak are an update, never the answer (DGO-4540).
//
// After a run of commands with no word, plugins/talk-between has one step sent with its tools off, and the turn goes on
// after it. Its words call no tool, which is how a reader knows an answer: the group would have posted «found the file,
// checking it now» as the reply to the message. So they carry `update: true`, the mark both Claude adapters give their
// model's word between commands (DGO-4537). The mark is of what stands before the words in the log: the plugin's order,
// which joins only the step it is meant for. One whose request failed for good is over with its turn.
import { ONLY_KIND } from "../plugins/talk-between/lib/index.js";

/** One reader of one log, in its order: the harness's event → its lines, as `normalize` gives them, marked. */
export function updates(normalize) {
  let ordered = false;
  return (ev) => {
    const lines = normalize(ev);
    if (ev?.type === "user/message") { if (ev.data?.source?.kind === ONLY_KIND) ordered = true; }
    else if (ev?.type === "assistant/message") {
      if (ordered) for (const e of lines) if (e.type === "assistant") e.update = true;
      ordered = false;
    } else if (ev?.type === "turn/start") ordered = false;
    return lines;
  };
}
