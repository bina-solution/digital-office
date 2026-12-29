"""flow_event.py — a write the `tasks` verb made, as one flow.v1 event for `dgo:flow:project-pln` (DGO-1885).

    python3 apps/project-pln/flow_event.py --out <the applier's raw output> [--link-base URL] [--as SLUG] -- <args as typed>

hooks/tasks calls this once Plane took a write (exit 0) and sends what it prints through `./dgo redis emit`
(platform-base/redis/emit.py: flowpub's publish_now from the host), so «כל מקביל» — whose `flow` lane reads every
`dgo:flow:*` — shows a work item moving, and an agent listens instead of polling (`./dgo redis flow project-pln`).
The owner, 2026-11-25 (DGO-1885): «תדאג שיראו שם את כל האפליקציות כולל אתרים, פגישות, משימות». Until this, tasks
were on the timeline only as the `plane` lane, a picture rebuilt from Plane every few minutes, and on no stream.

WHAT IT PRINTS. Four lines — the type, the title, the data (one line of JSON) and the link (empty when the office
has no console) — or nothing when the write is not one this tells. It sends nothing itself: the hook runs the
emit hook under its OWN bash, after the verb's answer, in the background (from Windows Python, `bash` is WSL's
launcher, not Git-Bash's — the second reader, DGO-1885; the trap DGO-2188 recorded).

WHAT AN EVENT SAYS. One instant per write: `task.created`, `task.cancelled`, `task.taken`, `task.commented`,
`task.edited`, … — an item that moves (`task.in_progress`, `task.done`) is told by spans.py, from Plane, whoever
moved it. Never a bar: an item's life is days, the timeline closes an open bar after
hours, and a ref is reused when an item comes back; the `plane` lane draws the item's span. The title is the ref
and the state the applier logged («DGO-12 → בתהליך»), a new item's name — never a comment's words: every agent of
the office reads the stream (the contract's rule), and the words are on the item.

WHAT IT MISSES. A change made in Plane's own screen, by `batch`, or on the herd's hub (the hub's own run tells it
there) does not pass here; a move among them is told by spans.py, anything else is not. Each write
is sent by its own background emit, so two writes a moment apart (an outbox flush, `start` then `done`) can land
in the other order: the stream tells that a write happened; the item's state is Plane's (`tasks show`).
"""
from __future__ import annotations

import json
import re
import sys

REF_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9]*-\d+)\b")
#: the applier's own log line for a state change: `[project-pln] DGO-12 → בתהליך (started)`
MOVED_RE = re.compile(r"\]\s*(\S+)\s*→\s*(.+?)\s*\((started|completed|cancelled)\)")
#: verb → (type, title with {ref}/{state}, the state when none was logged)
#: `start` and `done` are not here: an item that MOVES is told by spans.py, which sees every move — Plane's own screen
#: included — so a move made by this verb is told once, by it, with the next build. `rm` stays: spans.py builds only
#: what is started or completed, and never sees a cancel.
KINDS = {
    "rm": ("task.cancelled", "{ref} → {state}", "בוטל"),
    "take": ("task.taken", "{ref} נלקח לעבודה", ""),
    "comment": ("task.commented", "תגובה על {ref}", ""),
    "edit": ("task.edited", "{ref} נערך", ""),
    "attach": ("task.attached", "קבצים צורפו ל-{ref}", ""),
    "label": ("task.labelled", "תוויות של {ref} שונו", ""),
    "unlabel": ("task.labelled", "תוויות של {ref} שונו", ""),
    "link": ("task.linked", "{ref} קושר לפריטים", ""),
}
#: the flags of `tasks` that take a value (hooks/tasks reads the same list for `comment`)
VALUED = {"--project", "--assignee", "--state", "--comment", "--as", "--name", "--priority", "--module", "--due"}


def split(args: list[str]) -> tuple[list[str], dict[str, str]]:
    """The words, and the valued flags (the last one said wins, as argparse reads them)."""
    pos, flags, it = [], {}, iter(args)
    for a in it:
        if a in VALUED:
            flags[a] = next(it, "")
        elif not a.startswith("--"):
            pos.append(a)
    return pos, flags


def event(args: list[str], out_text: str, link_base: str = "", by: str = "") -> tuple | None:
    """(type, title, data, link) for one write, or None when it is not one this tells."""
    pos, flags = split(args)
    if pos[:1] == ["item"] and len(pos) > 1 and pos[1] in ("new", "edit", "rm"):
        pos = pos[1:]                                    # `item new|edit|rm` is the same verb
    if not pos:
        return None
    verb = pos[0]
    if verb == "new":
        # the applier logs `<REF> created`; its printed line is `<REF>  <state>  <url>` — either names it
        made = re.search(r"\b([A-Za-z][A-Za-z0-9]*-\d+) created\b", out_text) or REF_RE.search(out_text)
        if not made:
            return None
        ref = made.group(1).upper()
        # the name as tasks.py reads it: --name, or the words after the project (said as a word or as --project)
        words, project = pos[1:], flags.get("--project", "")
        if words and project and words[0] == project:
            words = words[1:]
        elif words and not project:
            words = words[1:]
        name = " ".join((flags.get("--name") or " ".join(words)).split())[:120]
        title = f"נפתח {ref}" + (f": {name}" if name else "")
        typ, data = "task.created", {"ref": ref, "verb": "new"}
    elif verb in KINDS and len(pos) > 1 and REF_RE.fullmatch(pos[1]):
        ref = pos[1].upper()
        typ, fmt, default = KINDS[verb]
        moved = [m for m in MOVED_RE.finditer(out_text) if m.group(1).upper() == ref]
        state = " ".join(moved[-1].group(2).split())[:60] if moved else default
        title = fmt.format(ref=ref, state=state)
        data = {"ref": ref, "verb": verb}
    else:
        return None
    if by:
        data["by"] = by
    link = f"{link_base.rstrip('/')}/go/{ref}" if link_base else ""
    return typ, title, data, link


def main(argv: list[str], out=None) -> int:
    path, link_base, by, args = "", "", "", []
    it = iter(argv)
    for a in it:
        if a == "--out":
            path = next(it, "")
        elif a == "--link-base":
            link_base = next(it, "")
        elif a == "--as":
            by = next(it, "")
        elif a == "--":
            args = list(it)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        text = ""
    ev = event(args, text, link_base, by)
    if ev is not None:
        typ, title, data, link = ev
        lines = [typ, " ".join(title.split()), json.dumps(data, ensure_ascii=False), link]
        # bytes, LF only: Windows Python would write CRLF, and bash's `read` would keep the CR
        (out or sys.stdout.buffer).write(("\n".join(lines) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
