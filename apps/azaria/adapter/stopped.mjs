// stopped.mjs — whether a PERSON stopped a conversation's last turn, and nothing came after it (DGO-3360). The harness
// writes every stop (the screen's button, `dgo azaria stop`, the door's cancel) as turn.end {kind: aborted, reason:
// {kind: user}}; its own going down is {kind: disposed}, which is nobody's wish. A message or a turn after the stop is a
// new start. The group's relay reads the same rule in relay_group.agent_stopped.
export function stoppedByPerson(events) {
  for (const e of [...(events || [])].reverse()) {
    if (e?.type === "user" || e?.type === "turn.start") return false;
    if (e?.type === "turn.end") return e.reason?.kind === "aborted" && e.reason.reason?.kind === "user";
  }
  return false;
}
