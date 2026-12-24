#!/usr/bin/env python3
"""dgo-caller-lint — gate G127: every place that calls `bbox` as the office's CLI, counted (DGO-1235, cli-101).

    python3 scripts/refactor/dgo-caller-lint.py               # the gate: counts per shape and per folder, files read;
                                                               # FAIL when a shape counts MORE than the baseline
    python3 scripts/refactor/dgo-caller-lint.py --measure     # the same counts, never fails (a desk's report)
    python3 scripts/refactor/dgo-caller-lint.py --folders     # …with every folder, not only the largest
    python3 scripts/refactor/dgo-caller-lint.py --list        # every hit: path:line  shape  text
    python3 scripts/refactor/dgo-caller-lint.py --write-baseline   # after a rename step: today's counts, lower
    python3 scripts/refactor/dgo-caller-lint.py --rename PATH… --shapes cli,cmd,path   # the rename itself
    python3 scripts/refactor/dgo-caller-lint.py --self-test

WHY. The CLI is renamed bbox → dgo (DGO-1236 and after). AGENTS.md rule 8: before a contract is tightened, every
caller is enumerated mechanically, by a tool that says how many files it read — never from memory or a grep someone
ran once (counted 2026-11-03 by hand: CLI 1,261, the socket 213, bbox.cmd 135 — that hand count was `./bbox`
alone; with bare `bbox <verb>` in prose and help text it is about five times that, which is why a tool counts).

WHAT IS COUNTED, by shape (one line may hold several) — MENTIONS of the CLI, not only commands that run it: a
sentence telling a person to type `bbox run` is a line the rename must change too:
  cli       `./bbox`, or `bbox <verb>` — the word `bbox` standing alone, followed by a lowercase word or a
            placeholder (`<app>`, `${cmd}`, `[args]`, a quoted word), and help's title `${c1}bbox${c0}`
  cmd       `bbox.cmd` (the Windows entry)
  socket    `bbox-docker.sock` (the engine's socket the guest exposes)
  home      `~/.bbox`, `$HOME/.bbox`, `${HOME}/.bbox` (the CLI's own state)
  func      `bbox_<name>` — lib.sh's functions and every caller of one (also the `bbox_agent` package's imports)
  path      the checkout's `bbox` reached by a path: "${REPO_ROOT}/bbox" run, ../bbox, /workspace/office/bbox,
            f"{p}/bbox" — the callers `./bbox` cannot see (second reader, 2026-11-10)
  agent     `dgo agent …`, the office agent's command under its former name: it is `dgo azaria` (DGO-3965). The verb
            still answers to both; what this holds is that nothing new teaches the old one
WHAT IS NOT: a bounding box — OCR (apps/apitools, the OCR research doc) says `bbox_*` for a rectangle and «the bbox
order» for one, so `func` and a bare `bbox <word>` are skipped there (its hooks still call `./bbox apitools …`);
legacy/ (an archive nobody runs); the alias's own files `bbox` and `bbox.cmd` (they are the old name until cli-108); a
state directory named bbox (/var/lib/bbox, ~/.config/bbox, …/bbox/); `bbox` followed by `=`, `:`, `[`, `)` or a quote,
or after `=` (a value, not the CLI); and `bbox bbox.cmd dgo …` (a list of the checkout's files).
  env       `BBOX_<NAME>` — a setting (cli-105c): counted and held like the others, but printed APART from the
            callers (≈1,150 uses would drown them). lib.sh's DGO_TWO_NAMES are the settings already MOVED to their
            DGO_ name; one of them still used under its former name outside a line kept «until cli-108» FAILS
NOT YET COUNTED, decided: Hebrew-prefixed forms (`ל-bbox run`)
and the bare noun (`bbox` in backticks, «bbox is…», `bbox:701` line references) are prose a person reads, rewritten
with the docs; the log tag `[bbox]` (LOG_TAG, parsed by converge.py and the Android app) and the Lima instance's
default name (BBOX_VM_NAME) are names of their own, renamed in their own steps. The 2026-11-03 hand count may have
swapped its socket and bbox.cmd labels (213/135 there; 184/213 here).
It reads the WORKING TREE of the tracked paths: run it in a clean worktree for a baseline — in a shared checkout
it also counts other writers' uncommitted edits.

THE MEASURE, AND G127 (cli-101, msg 2207: «מעכשו כלי שורת הפקודה נקרא dgo … לנקות מכל מקום»). It was a measure
only while every new brief still had to write `./bbox`. Since batch 169 (7791fc68c, cli-102) `./dgo` is the command
on every office, and since 1ddbe4413 its help, screens and library say so — a new `bbox` is now a choice, not a
necessity. So a bare run is the gate: it compares each shape with scripts/refactor/dgo-caller-baseline.json, which
may only fall (`--write-baseline` after each rename step, in the step's own commit), and the files read are held
too. `--check` is the same run, kept for the callers that name it. The count by folder says where the rest is. One
more line, never held, is every line that says `bbox` in any case — the desk's `grep -il bbox` — so the two
numbers can be read side by side: the shapes are the CLI's part of it, the rest is OCR's bounding box, `BBOX_*`
settings, the `[bbox]` tag and prose. cli-108 makes the shapes 0.

HISTORY IS NOT A USE. A record (RECORDS: issues/, the plans, research, hand-offs, reports, notes, the older vault, a
transcript) says what was typed on its day, and so does a use inside «…» — the office's quote marks. Both are counted
apart and printed, never held and never renamed: rewriting them would rewrite what happened.

THE RENAME IS THIS TOOL'S SHAPES, NOT A REPLACE (dgo-cli.yaml cli-1: «מנגנון מילה-מודע, לא החלפה עיוורת»). `--rename
PATH… --shapes …` renames exactly what the gate counts — the same expressions, the same skips (records, quotes, OCR's
`bbox_*`, legacy/, binaries) — so a bounding box, a `[bbox]` tag or a sentence about the box is never touched, and a
file's bytes, line endings and mode are kept. `link` is cli-103's form: `bbox dgo …` → `dgo link …`. `--names` limits
`func` to the names given (cli-105: lib.sh's functions, not the bbox_agent package). A line that says «until cli-108»
keeps the former name on purpose — the old socket dockerd still listens on for one release — and is never renamed
(it is counted: cli-108 removes it). Each step reads its whole diff before it commits, and writes the lower baseline
in the same commit.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# G10: this file holds Hebrew and quotes callers' lines back; python on Windows would write them in the console's
# codepage and die on its own output.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[2]
BASELINE = REPO / "scripts" / "refactor" / "dgo-caller-baseline.json"
#: the archive nobody runs
SKIP_PREFIXES = ("legacy/",)
#: OCR, where `bbox` is a bounding box: `bbox_<name>` is its function and `bbox <word>` a sentence about the box («the
#: bbox order», «page bbox stays original») — only those two are skipped there; the same app's hooks call `./bbox
#: apitools …` and default to `bbox-docker.sock` like any other (second reader, twice)
OCR_PREFIXES = ("apps/apitools/", "context/private/docs/local-ocr-research.md")
#: this tool and its baseline name every shape on purpose
SELF = {"scripts/refactor/dgo-caller-lint.py", "scripts/refactor/dgo-caller-baseline.json"}
#: the alias's own two files (cli-102): they ARE the old name until cli-108 ends them — never counted, never renamed
ALIAS = {"bbox", "bbox.cmd"}
#: HISTORY STAYS AS IT WAS (msg 2207's brief: «quotes of what was, old log lines and git history stay»). A record says
#: what was typed, measured or sent on its day, so it is counted apart, never held and never renamed: a defect's record
#: (issues/), the plans Plane is rendered from — the owner's requests word for word and each item's measured state
#: (apps/project-pln/plans/) — research and its transcripts, the agents' hand-offs as sent, reports as delivered, the
#: sessions' notes and the day's folders (a Shabbat's plan, log and hand-off), the older vault, a changelog, and a
#: transcript anywhere (.jsonl).
RECORDS = ("issues/", "apps/project-pln/plans/", "context/private/research/", "context/private/agents/",
           "context/private/reports/", "context/private/notes/", "context/private/daily/", "context/private/obsidian/",
           "digital-office/sim/ALIGNMENT-CHANGELOG.md")
RECORD_SUFFIXES = (".jsonl",)
#: …and inside any file, a use within «…» — the office's quote marks: the owner's words, a message as it was sent. A
#: quote may run over lines (apps/indox/hooks/drain.py's), to its » or the paragraph's end (quote_spans)
QUOTE = re.compile(r"«[^»]*»")
#: cli-103 (DGO-2484): dgo-extend's alias `dgo` is `link` — `bbox dgo link status` is `dgo link status`, `bbox dgo
#: identity mint` is `dgo link identity mint`, `bbox dgo status` (hooks/state's) is `dgo link state`, and a bare `bbox
#: dgo` — the app's name in a sentence — is `dgo link` (a bare `dgo link` runs the link hook's status). Rename only — and
#: only where the word after is one of the app's verbs, or nothing: `bbox bbox.cmd dgo debian-install.sh` is a list of
#: the checkout's files (gates-hosted.yml), not the command.
LINK = re.compile(r"(?<![\w./-])(\./)?(?:bbox|dgo)(\.cmd)?([ \t]+)dgo(?![\w-]|\.\w)"
                  r"(?:[ \t]+(link|status)\b|(?=[ \t]+(?:accept|api|converge|down|history|identity|join|label|migrate|"
                  r"onboard|prepare|project|state|test|transport|up)\b)|(?=[ \t]*(?:$|[`'\")\]»,;:.!?…#]|—)))")
SHAPES = {
    # bare `bbox <word>`: not a value (`DGO_CLI_NAME=bbox exec …`), and not a list of the checkout's names (`bbox
    # bbox.cmd dgo …`, gates-hosted.yml's paths) — but `bbox dgo-cloud admin` and `bbox dgo …` are the command.
    # Help and usage text name it before a placeholder too — `bbox <app> <verb>`, `bbox ${cmd} api`, `bbox [args]`,
    # awk's `"bbox " tok` — and help's own title `${c1}bbox${c0}` (cli-104: 46 such lines the word alone missed)
    "cli": re.compile(r"(?:(?<![\w./-])\./bbox(?![\w.-])|(?<![\w./$=-])bbox(?=[ \t]+(?:[a-z][a-z0-9-]*\b|<[a-z]|\$\{?[A-Za-z_]|\[[a-z][a-z-]*\]|[\"'][ \t]*[a-z_]))(?![ \t]+(?:is|of|in|the|a|an|for|and|or|to|from|with|that|which)\b|[ \t]+bbox(?![\w-]))|(?<=\})bbox(?=\$\{))"),
    "cmd": re.compile(r"(?<![\w-])bbox\.cmd\b"),
    "socket": re.compile(r"bbox-docker\.sock"),
    "home": re.compile(r"(?:~|\$HOME|\$\{HOME\})/\.bbox\b"),
    "func": re.compile(r"(?<![\w.])bbox_[a-z][a-z0-9_]*"),
    # the checkout's own `bbox` reached by a PATH: "${REPO_ROOT}/bbox" run, $(dirname …)/bbox, ../bbox,
    # /workspace/office/bbox "$@", f"{p}/bbox" — the callers `./bbox` cannot see. A state directory named
    # bbox (/var/lib/bbox, /var/backups/bbox, ~/.config/bbox) is not the CLI and is not counted.
    # …and by a language's own join: filepath.Join(d, "bbox"), os.path.join(root, "bbox"), Path(r, "bbox"),
    # h.root+"/bbox", root / "bbox" — the checkout finders and hand-offs that break silently at a rename (the
    # second reader's v2 FAIL: 38 such lines). The Lima instance directory (…/lima/bbox) and a temp dir named bbox
    # are state, not the CLI.
    "path": re.compile(r"(?:\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\{[a-z_]+\}|\)|\.\.|/(?!lib/|backups/|\.?config/|\.?lima/|tmp/)"
                       r"[A-Za-z0-9_.-]+)/bbox(?![\w./-])"   # …/bbox/ is a folder named bbox, not the command
                       r"""|(?:join\([^()]*?,\s*|Join\([^()]*?,\s*|Path\([^()]*?,\s*|[\w)]\s*/\s*|\+\s*)["']/?bbox["']"""),
    # a setting by its name, in any language: `${BBOX_TMP}`, `os.environ["BBOX_VIA"]`, `!BBOX_DIR!`, `BBOX_HEAVY=off` —
    # not a part of a longer name (`XBBOX_Y`), nor a pattern (`BBOX_*`, `"BBOX_${s}"`, lib.sh's own bridge) — but right
    # after a string's escape it IS one: ".env": "A=1\nBBOX_X=2", f"cd …\nBBOX_X=1 bash …" (the `n` of `\n` read as
    # a longer name hid 12 lines, among them converge's hand-off to another office: DGO-2484 round 4)
    "env": re.compile(r"(?:(?<![A-Za-z0-9_])|(?<=\\[ntr]))BBOX_[A-Z0-9][A-Z0-9_]*"),
    # the agent's verb by its former name (DGO-3965): typed (`./dgo agent list`, "${REPO_ROOT}/dgo" agent --app …), or
    # as a list of words (["./dgo", "agent", …], [str(DGO), "agent", …]), or through a variable ("${DGO}" agent …).
    # `dgo agents`, `dgo agent-x` are other words, and «the DGO agent» is the office's agent, not a command
    "agent": re.compile(r"""(?<![\w-])(?:(?:dgo(?:\.cmd)?|\$\{?DGO\}?)["']?[ \t]+agent(?![\w-])"""
                        r"""|(?:dgo["']|DGO)\)?,[ \t]*["']agent(?=["']))"""),
}
#: the shapes that are the CLI — the headline's callers; `env` is a setting, printed apart (cli-105c)
CALLERS = [s for s in SHAPES if s != "env"]


def tracked() -> list[str]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def folder(rel: str) -> str:
    """The folder a hit is counted under: two levels deep (apps/indox, context/private, scripts/ops), the
    top-level folder for a file one level down (scripts/lib.sh → scripts), `.` for a file at the root."""
    parts = rel.split("/")[:-1]
    return "/".join(parts[:2]) or "."


def is_record(rel: str) -> bool:
    return rel.startswith(RECORDS) or rel.endswith(RECORD_SUFFIXES)


def quote_spans(line: str, carry: bool = False) -> tuple[list[tuple[int, int]], bool]:
    """The «…» stretches of one line, and whether a quote is still open at its end; `carry`: one was open before it.
    A blank line ends a paragraph, and an unclosed quote with it."""
    if not line.strip():
        return [], False
    if not carry and "«" not in line:
        return [], False
    spans, start = [], (0 if carry else None)
    for i, ch in enumerate(line):
        if ch == "«" and start is None:
            start = i
        elif ch == "»" and start is not None:
            spans.append((start, i + 1))
            start = None
    if start is not None:
        spans.append((start, len(line)))
    return spans, start is not None


def matches(line: str, quotes=()):
    """(shape, match, quoted) for every use on one line; quoted: the use is inside one of the `quotes` spans."""
    if not any(w in line for w in ("bbox", "BBOX_", "agent")):   # every shape says one: most lines are done here
        return
    for shape, rx in SHAPES.items():
        for m in rx.finditer(line):
            yield shape, m, any(a <= m.start() < b for a, b in quotes)


def skipped_in(rel: str, shape: str, m) -> bool:
    """OCR's bounding box (OCR_PREFIXES): its `bbox_*` and a bare `bbox <word>` are the box, not the CLI."""
    return rel.startswith(OCR_PREFIXES) and (shape == "func" or (shape == "cli" and m.group(0) == "bbox"))


#: the uses a scan found inside «…» quotes, by shape — history, counted apart
QUOTED = Counter()


#: the uses on a line that keeps the former name on purpose for one release (KEEP) — each a shim cli-108 removes,
#: counted apart and listed by --list, never held: the old socket dockerd still listens on, a command sent to an office
#: on the release before, the Mac engine made before the rename
SHIMS = Counter()


#: cli-105c: the settings lib.sh has MOVED to their DGO_ name (its DGO_TWO_NAMES, read from the file: one list, not
#: two). lib.sh moves each from its former name when it is sourced, so a use of the former name outside a line kept
#: «until cli-108» is a reader that gets nothing — every such (path, line, name) is a FAIL
MOVED: set = set()
MOVED_LEFT: list = []


def moved_names(root: Path = REPO) -> set:
    """`BBOX_<S>` for every S in lib.sh's `DGO_TWO_NAMES="…"` — empty when lib.sh does not say it."""
    try:
        text = (root / "scripts" / "lib.sh").read_text(encoding="utf-8")
    except OSError:
        return set()
    m = re.search(r'^DGO_TWO_NAMES="([A-Z0-9_ \n]*)"', text, re.M)
    return {"BBOX_" + s for s in m.group(1).split()} if m else set()


def scan_text(text: str, into: Counter = QUOTED, rel: str = "", shims: Counter = SHIMS):
    """[(line number, shape, the line)] for one file's text; a use inside «…» is counted `into` instead, and one on a
    line that says KEEP into `shims` (SHIMS; a record's own counter — scan)."""
    hits, carry = [], False
    for n, line in enumerate(text.splitlines(), 1):
        quotes, carry = quote_spans(line, carry)
        for shape, m, quoted in matches(line, quotes):
            if skipped_in(rel, shape, m):
                continue
            if quoted:
                into[shape] += 1
            elif KEEP in line:
                shims[shape] += 1
            else:
                hits.append((n, shape, line.strip()[:160]))
                if shape == "env" and m.group(0) in MOVED and not is_record(rel):
                    MOVED_LEFT.append((rel, n, m.group(0)))
    return hits


#: what a scan did with every tracked path — so the totals add up to `git ls-files` (AGENTS.md rule 8: check
#: what the tool scanned, not only what it found)
SKIPPED = Counter()


#: every line that says `bbox` in any case, and the files they are in — the desk's measure, printed, never held
TRACE = Counter()
#: the uses in records (RECORDS), and the record files that hold them — history, counted apart
IN_RECORDS = Counter()


def scan(paths=None, root: Path = REPO):
    """(files read, Counter per shape, Counter per file, every hit); SKIPPED says what was not read, and why."""
    files, per_shape, per_file, every = 0, Counter(), Counter(), []
    SKIPPED.clear()
    TRACE.clear()
    QUOTED.clear()
    IN_RECORDS.clear()
    SHIMS.clear()
    MOVED_LEFT.clear()
    for rel in (paths if paths is not None else tracked()):
        if rel in SELF:
            SKIPPED["this tool"] += 1
            continue
        if rel in ALIAS:
            SKIPPED["the alias"] += 1
            continue
        if rel.startswith(SKIP_PREFIXES):
            SKIPPED["legacy/"] += 1
            continue
        p = root / rel
        try:
            raw = p.read_bytes()
        except OSError:
            SKIPPED["unreadable"] += 1
            continue
        if b"\0" in raw[:8192]:
            SKIPPED["binary"] += 1                          # a binary file holds no caller
            continue
        files += 1
        if b"bbox" not in raw.lower() and b"agent" not in raw:
            continue
        text = raw.decode("utf-8", "replace")
        said = sum(1 for line in text.splitlines() if "bbox" in line.lower())
        if said:
            TRACE["lines"] += said
            TRACE["files"] += 1
        record = is_record(rel)
        kept = Counter()
        for n, shape, line in scan_text(text, Counter() if record else QUOTED, rel, kept if record else SHIMS):
            if record:
                IN_RECORDS["uses"] += 1
                IN_RECORDS[rel] = 1
                continue
            per_shape[shape] += 1
            per_file[rel] += 1
            every.append((rel, n, shape, line))
        if kept:    # a record that names the marker — a note's «the 36 until-cli-108 lines» (DGO-2484) — is history like
            IN_RECORDS["uses"] += sum(kept.values())    # its other uses: never a shim, never held (36 → 38 on batch 221)
            IN_RECORDS[rel] = 1
    return files, per_shape, per_file, every


#: which `bbox` of a match is the name itself: the last for `./bbox`, `~/.bbox` and a path (whatever comes before it —
#: `${bbox_root}/bbox`, `join(self.bbox_dir, "bbox")` — is someone else's word), the first for the others
LAST_BBOX = {"cli", "home", "path"}


#: a line that keeps the former name on purpose for one release says so — the old socket dockerd still listens on, the
#: alias's own check — and is never renamed (it is counted: cli-108 removes it)
KEEP = "until cli-108"


def rename_line(line: str, shapes, rel: str = "", carry: bool = False, names=None) -> tuple[str, Counter, bool]:
    """The line with every use of the chosen shapes in its dgo form, how many per shape, and whether a «…» quote is still
    open after it (`carry`: one was open before it). Only the name itself changes, four letters to three; a use inside
    «…» stays as it was, and so does OCR's box (skipped_in) and a line that says KEEP. `names`: only these `bbox_*`
    names of the func shape (lib.sh's functions, not the bbox_agent package). `link` is cli-103's form (LINK), done
    before the others."""
    done = Counter()
    if KEEP in line:
        return line, done, quote_spans(line, carry)[1]
    if "link" in shapes and "dgo" in line:
        quotes, _ = quote_spans(line, carry)

        def to_link(m):
            if any(a <= m.start() < b for a, b in quotes):
                return m.group(0)
            done["link"] += 1
            return (f"{m.group(1) or ''}dgo{m.group(2) or ''}{m.group(3)}link"
                    + (" state" if m.group(4) == "status" else ""))
        line = LINK.sub(to_link, line)
    quotes, after = quote_spans(line, carry)
    at = {}
    for shape, m, quoted in matches(line, quotes):
        if shape in shapes and not quoted and not skipped_in(rel, shape, m) and not (
                shape in ("func", "env") and names is not None and m.group(0) not in names):
            word = m.group(0)
            if shape == "env":                             # a setting keeps its case: BBOX_TMP → DGO_TMP
                at[m.start()] = ("BBOX", "DGO")
            elif shape == "agent":
                at[m.start() + word.rfind("agent")] = ("agent", "azaria")
            else:
                at[m.start() + (word.rfind("bbox") if shape in LAST_BBOX else word.find("bbox"))] = ("bbox", "dgo")
            done[shape] += 1
    for i in sorted(at, reverse=True):                     # two shapes can claim one name (`./bbox` is cli and path)
        line = line[:i] + at[i][1] + line[i + len(at[i][0]):]
    return line, done, after


def rename(paths, shapes, root: Path = REPO, names=None) -> tuple[list[str], Counter, list[str]]:
    """Rename every use of the chosen shapes in the tracked text files at or under `paths` — never a record, this
    tool, legacy/ or a binary; bytes, line endings and modes kept. (files written, uses per shape, files refused)."""
    # a path as typed: `.` is the whole tree, `./docs/` is docs, an absolute path inside the checkout is its relative one
    wanted = []
    for w in paths:
        w = str(Path(w).resolve().relative_to(root.resolve())) if Path(w).is_absolute() else w
        w = w.strip("/")
        while w.startswith("./"):
            w = w[2:]
        wanted.append("" if w in (".", "") else w)
    every = ([r for r in tracked() if any(w == "" or r == w or r.startswith(w + "/") for w in wanted)]
             if root == REPO else wanted)
    written, total, refused = [], Counter(), []
    for rel in every:
        if rel in SELF or rel in ALIAS or rel.startswith(SKIP_PREFIXES) or is_record(rel):
            continue
        p = root / rel
        if p.is_symlink():                                  # its target is a file of its own, renamed there or not
            continue
        try:
            raw = p.read_bytes()
        except OSError:
            refused.append(f"{rel}: unreadable")
            continue
        if b"\0" in raw[:8192] or (b"bbox" not in raw and b"dgo" not in raw and b"BBOX_" not in raw):
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            refused.append(f"{rel}: not UTF-8 — left as it is")
            continue
        out, carry = [], False
        for line in text.splitlines(keepends=True):
            new, done, carry = rename_line(line, shapes, rel, carry, names)
            out.append(new)
            total.update(done)
        new_text = "".join(out)
        if new_text != text:
            p.write_bytes(new_text.encode("utf-8"))
            written.append(rel)
    return written, total, refused


def self_test() -> int:
    fails = 0

    def check(name, ok, got=""):
        nonlocal fails
        print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f" -> {got}"))
        fails += 0 if ok else 1

    old = ("./bbox run\nbbox apps enable mail\nbbox.cmd run\n/run/bbox-docker.sock\n~/.bbox/state\n"
           "bbox_engine_up \"$@\"\nsource lib.sh; bbox_say hi\n")
    got = Counter(s for _, s, _ in scan_text(old))
    check("every shape of the old name is found",
          got == Counter({"cli": 2, "cmd": 1, "socket": 1, "home": 1, "func": 2}), dict(got))
    renamed = old.replace("bbox", "dgo")
    check("the same text renamed to dgo counts 0", not scan_text(renamed), scan_text(renamed))
    boxes = ("x0, y0 = word.bbox\nbboxes = page.bboxes\nbbox = (1, 2, 3, 4)\nrow['bbox']\nbbox: [1,2]\n"
             "draw(bbox)\nthe bbox is a rectangle\nbbox [x0, y0, x1, y1]\nbbox <= limit\n")
    check("a bounding box is not a caller", not scan_text(boxes), scan_text(boxes))
    helps = ("  bbox <app> api [<METHOD> <path>]\ndie \"usage: bbox ${cmd} <verb>\"\nbbox [args]\n"
             "${c1}bbox${c0} — deployment CLI\nprintf \"  %-34s\", \"bbox \" tok \" \" $1\n")
    got = Counter(s for _, s, _ in scan_text(helps))
    check("help and usage name the command before a placeholder too (5)", got == Counter({"cli": 5}), dict(got))
    check("…and renamed they count 0", not scan_text(helps.replace("bbox", "dgo")), scan_text(helps.replace("bbox", "dgo")))
    paths = ('exec "${REPO_ROOT}/bbox" run "$@"\n"$REPO_ROOT/bbox" via hp\n"$(dirname "$0")/../../bbox" run\n'
             'exec /workspace/office/bbox "$@"\nf"grep -q x {p}/bbox"\n')
    got = Counter(s for _, s, _ in scan_text(paths))
    check("the checkout's bbox reached by a path is a caller (5 shapes)", got == Counter({"path": 5}), dict(got))
    joins = ('isFile(filepath.Join(d, "bbox"))\nos.path.join(REPO, "bbox")\nPath(root, "bbox")\n'
             'cmd := h.root + "/bbox"\nexe = repo / "bbox"\n')
    got = Counter(s for _, s, _ in scan_text(joins))
    check("the checkout's bbox reached by a language's join is a caller (5 shapes)", got == Counter({"path": 5}),
          dict(got))
    state = ("/var/lib/bbox/state\n/var/backups/bbox\n~/.config/bbox/agent.json\nscripts/bbox_agent/x.py\n"
             "~/.lima/bbox/lima.yaml\nBBOX_TMP=/ev/mnt/tmp/bbox\n")
    got = Counter(s for _, s, _ in scan_text(state))
    check("a state directory named bbox, and the bbox_agent package's folder, are not a path caller",
          "path" not in got, dict(got))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "apps" / "apitools" / "hooks").mkdir(parents=True)
        (root / "apps" / "apitools" / "ocr.py").write_text("def bbox_union(a): pass\n")
        (root / "apps" / "apitools" / "hooks" / "test").write_text('"${REPO_ROOT}/bbox" apitools ocr\n./bbox run\n')
        (root / SKIP_PREFIXES[0]).mkdir()
        (root / SKIP_PREFIXES[0] / "old.sh").write_text("./bbox run\n")
        (root / "doc.md").write_text("Run `./bbox run`, then `bbox help`.\n")
        # the skipped file is made and named from SKIP_PREFIXES itself: the case tests the skip through the constant,
        # and the fixture (a file in a temporary root) is no reference into the real archive for G34 to count
        files, per_shape, _, _ = scan(["apps/apitools/ocr.py", "apps/apitools/hooks/test", SKIP_PREFIXES[0] + "old.sh",
                                       "doc.md"], root)
        check("apitools' OCR bbox_ is skipped but its hooks' callers count; legacy/ is skipped; a doc is read",
              files == 3 and per_shape == Counter({"cli": 3, "path": 1}) and SKIPPED["legacy/"] == 1,
              (files, dict(per_shape), dict(SKIPPED)))
        check("every line that says bbox in any case is the desk's trace (ocr.py, the hook's two, the doc's one)",
              TRACE == Counter({"lines": 4, "files": 3}), dict(TRACE))
    got = [folder(p) for p in ("dgo", "scripts/lib.sh", "scripts/ops/x.sh", "apps/indox/a/b/c.py",
                               "context/private/docs/d.md")]
    check("a hit is counted under its folder, two levels deep",
          got == [".", "scripts", "scripts/ops", "apps/indox", "context/private"], got)
    base = {"counts": {"cli": 10, "socket": 2}, "files_read": 100, "folders": {"docs/src": 7, "scripts": 5}}
    rc, said = judge(base, {"cli": 11, "socket": 2}, 100, Counter({"docs/src": 8, "scripts": 3}))
    check("a shape that counts more FAILS and names the folder that grew", rc == 1 and any("docs/src: 7 → 8" in s
          for s in said), said)
    rc, said = judge(base, {"cli": 9, "socket": 1}, 100, Counter({"docs/src": 6, "scripts": 4}))
    check("fewer passes and says the baseline can follow", rc == 0 and "2 fewer" in said[0], said)
    rc, said = judge(base, {"cli": 0, "socket": 0}, 90, Counter())
    check("a scan over fewer files FAILS, however low its count", rc == 1, said)
    rc, _ = judge({"counts": {"cli": 10}}, {"cli": 1}, 100, Counter())
    check("a baseline that does not say how many files it read FAILS", rc == 1)
    rc, said = judge({**base, "shims": 2}, {"cli": 9, "socket": 1}, 100, Counter(), shims=3)
    check("one more «until cli-108» shim than the baseline FAILS — the marker is no way around the count", rc == 1, said)
    rc, _ = judge({**base, "shims": 2}, {"cli": 9, "socket": 1}, 100, Counter(), shims=2)
    check("…and as many passes", rc == 0)
    QUOTED.clear()
    hits = scan_text("the owner: «./bbox run is slow» — run ./bbox run\n")
    check("a use inside «…» is history (counted apart), the one outside is a use",
          [s for _, s, _ in hits] == ["cli"] and QUOTED == Counter({"cli": 1}), (hits, dict(QUOTED)))
    check("issues/, the plans, research and a transcript are records; a doc and a hook are not",
          [is_record(p) for p in ("issues/x.yaml", "apps/project-pln/plans/v040.yaml", "context/private/research/a/b.md",
                                  "a/b/t.jsonl", "context/private/docs/x.md", "apps/x/hooks/y")]
          == [True, True, True, True, False, False])
    for before, shapes, after in (
            ("run ./bbox run, then bbox apps list and bbox.cmd run", {"cli", "cmd"},
             "run ./dgo run, then dgo apps list and dgo.cmd run"),
            ('exec "${REPO_ROOT}/bbox" run; os.path.join(REPO, "bbox")', {"cli", "path"},
             'exec "${REPO_ROOT}/dgo" run; os.path.join(REPO, "dgo")'),
            ("DOCKER_HOST=unix:///run/bbox-docker.sock ~/.bbox/macos bbox_engine_up", {"cli", "cmd", "path"},
             "DOCKER_HOST=unix:///run/bbox-docker.sock ~/.bbox/macos bbox_engine_up"),
            ("DOCKER_HOST=unix:///run/bbox-docker.sock ~/.bbox/macos bbox_engine_up", {"socket", "home", "func"},
             "DOCKER_HOST=unix:///run/dgo-docker.sock ~/.dgo/macos dgo_engine_up"),
            ("x0 = word.bbox; bboxes = page.bboxes; the bbox is a box; [bbox] tag; BBOX_VM_NAME",
             {"cli", "cmd", "path", "func"}, "x0 = word.bbox; bboxes = page.bboxes; the bbox is a box; [bbox] tag; BBOX_VM_NAME"),
            ("he said «./bbox run» and we ran ./bbox run", {"cli"}, "he said «./bbox run» and we ran ./dgo run"),
            ("`./bbox dgo link status`, ./dgo dgo link up macbook, bbox dgo identity mint, bbox dgo status, `bbox dgo`",
             {"link"}, "`./dgo link status`, ./dgo link up macbook, dgo link identity mint, dgo link state, `dgo link`"),
            ("dgo-extend's alias dgo; bbox dgo-extend; «./bbox dgo link status»", {"link"},
             "dgo-extend's alias dgo; bbox dgo-extend; «./bbox dgo link status»"),
            ("platform-base/bina-ui bbox bbox.cmd dgo debian-install.sh .env.ex", {"link"},
             "platform-base/bina-ui bbox bbox.cmd dgo debian-install.sh .env.ex"),
            ("run bbox dgo.\nthen bbox dgo — or bbox dgo up vps1", {"link"},
             "run dgo link.\nthen dgo link — or dgo link up vps1"),
            ("./bbox dgo                        # this office and its linked offices", {"link"},
             "./dgo link                        # this office and its linked offices")):
        got = rename_line(before, shapes)[0]
        check(f"rename {sorted(shapes)}: {before[:48].replace(chr(10), ' ')}…", got == after, got)
    got = rename_line("def bbox_union(a): pass  # ./bbox apitools ocr; the bbox order", {"cli", "func"},
                      "apps/apitools/src/ocr.py")[0]
    check("OCR's bbox_ and a sentence about its box stay; the CLI beside them is renamed",
          got == "def bbox_union(a): pass  # ./dgo apitools ocr; the bbox order", got)
    # the second reader's cases: only the name itself changes — a word before it in the same match is someone else's
    for before, after in (('os.path.join(self.bbox_dir, "bbox")', 'os.path.join(self.bbox_dir, "dgo")'),
                          ('f"{bbox_root}/bbox"', 'f"{bbox_root}/dgo"'),
                          ('exec /home/bbox/bbox "$@"', 'exec /home/bbox/dgo "$@"'),
                          ("DGO_ALIAS_HOP=1 DGO_CLI_NAME=bbox exec bash", "DGO_ALIAS_HOP=1 DGO_CLI_NAME=bbox exec bash"),
                          ("platform-base/bina-ui bbox bbox.cmd dgo dgo.cmd", "platform-base/bina-ui bbox bbox.cmd dgo dgo.cmd"),
                          ("usage: bbox dgo-cloud admin <email>", "usage: dgo dgo-cloud admin <email>")):
        got = rename_line(before, {"cli", "path"})[0]
        check(f"only the name: {before}", got == after, got)
    QUOTED.clear()
    hits = scan_text("The owner: «implment bbox cli to\nenable bbox indox main»; run ./bbox indox\n\n«open bbox run\n\n./bbox run\n")
    check("a quote over two lines is history to its », and a blank line ends an unclosed one",
          [n for n, _, _ in hits] == [2, 6] and QUOTED == Counter({"cli": 3}), (hits, dict(QUOTED)))
    renamed = rename_line(old, {"cli", "cmd", "socket", "home", "func", "path"})[0]
    check("every shape renamed counts 0 after", not scan_text(renamed), scan_text(renamed))
    # cli-105: only the names asked (lib.sh's functions, not the bbox_agent package), and a line kept until cli-108
    got = rename_line("bbox_select_engine; from bbox_agent import x; bbox_node", {"func"},
                      names={"bbox_select_engine", "bbox_node"})[0]
    check("--names renames only the bbox_* names given", got == "dgo_select_engine; from bbox_agent import x; dgo_node", got)
    got = rename_line("DGO_FORMER_SOCK=/run/bbox-docker.sock   # the former path, answered until cli-108", {"socket"})[0]
    check("a line that keeps the former name until cli-108 is never renamed",
          got == "DGO_FORMER_SOCK=/run/bbox-docker.sock   # the former path, answered until cli-108", got)
    SHIMS.clear()
    hits = scan_text('X=/run/bbox-docker.sock   # until cli-108\nY=/run/bbox-docker.sock\n')
    check("…and is counted as a shim, apart, while the same use without it is held",
          [n for n, _, _ in hits] == [2] and SHIMS == Counter({"socket": 1}), (hits, dict(SHIMS)))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "context/private/notes").mkdir(parents=True)
        (root / "context/private/notes/x.md").write_bytes("cli-108: delete bbox.cmd, scripts/bbox_agent, every «until "
                                                          "cli-108» line\nuntil cli-108: bbox.cmd\n".encode("utf-8"))
        (root / "x.sh").write_bytes(b"X=/run/bbox-docker.sock   # until cli-108\n")
        scan(["context/private/notes/x.md", "x.sh"], root)
        check("…but a record that names the marker is history, never a shim (a note of DGO-2484's: 36 → 38)",
              SHIMS == Counter({"socket": 1}) and IN_RECORDS["uses"] == 3, (dict(SHIMS), dict(IN_RECORDS)))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "issues").mkdir()
        (root / "issues" / "x.yaml").write_bytes(b"ran ./bbox run\n")
        (root / "doc.md").write_bytes("Run `./bbox run`\r\nthen «./bbox x» — שלום\r\n".encode("utf-8"))
        written, total, refused = rename(["issues/x.yaml", "doc.md"], {"cli"}, root)
        check("rename writes the doc with its CRLF and Hebrew, keeps the quote, and never touches a record",
              written == ["doc.md"] and total == Counter({"cli": 1}) and not refused
              and (root / "doc.md").read_bytes() == "Run `./dgo run`\r\nthen «./bbox x» — שלום\r\n".encode("utf-8")
              and (root / "issues" / "x.yaml").read_bytes() == b"ran ./bbox run\n",
              (written, dict(total), refused))
    # cli-105c: a setting by its name is counted as env — never a part of a longer name, a pattern or lib.sh's bridge
    sets = ('BBOX_HEAVY=off ./dgo run\nos.environ.get("BBOX_DISK_MIN_GB")\nif defined BBOX_MOVED_TO set "X=!BBOX_DIR!"\n'
            '${BBOX_TMP:-/tmp}\nXBBOX_Y=1\ncase "$v" in BBOX_*) ;; esac\nexport "BBOX_${s}=${!v}"\n')
    got = [(n, s) for n, s, _ in scan_text(sets)]
    check("a setting is env wherever it is named, and never a longer name, a pattern or the bridge's own",
          got == [(1, "env"), (2, "env"), (3, "env"), (3, "env"), (4, "env")], got)
    got = [(n, s) for n, s, _ in scan_text('f"cd {p}\\nBBOX_HEAVY=1 bash x\\n"\n".env": "A=1\\tBBOX_VIA=2\\r\\nXBBOX_Y=3"\n')]
    check("…and right after a string's escape (\\n, \\t, \\r) it is one too, still never a longer name",
          got == [(1, "env"), (2, "env")], got)
    got = rename_line('BBOX_HEAVY=off BBOX_VIA=1 ./bbox run "${BBOX_HEAVY:-on}"', {"env"}, names={"BBOX_HEAVY"})[0]
    check("--shapes env --names renames only those settings, in their case, and nothing of the CLI",
          got == 'DGO_HEAVY=off BBOX_VIA=1 ./bbox run "${DGO_HEAVY:-on}"', got)
    got = rename_line("BBOX_HEAVY=off DGO_HEAVY=off ./dgo run   # both names until cli-108", {"env"})[0]
    check("…and a hand-off that passes both names until cli-108 keeps the former",
          got == "BBOX_HEAVY=off DGO_HEAVY=off ./dgo run   # both names until cli-108", got)
    MOVED.clear()
    MOVED.update({"BBOX_HEAVY"})
    MOVED_LEFT.clear()
    SHIMS.clear()
    scan_text('X="${BBOX_HEAVY:-}"\nY="${BBOX_VIA:-}"\nBBOX_HEAVY=off DGO_HEAVY=off x   # until cli-108\n', rel="x.sh")
    rc, said = judge({"counts": {}, "files_read": 1}, {}, 1, Counter(), 1, MOVED_LEFT)
    check("a moved setting still read under its former name FAILS (the shim line and an unmoved name do not)",
          MOVED_LEFT == [("x.sh", 1, "BBOX_HEAVY")] and rc == 1 and "x.sh:1" in "\n".join(said), (MOVED_LEFT, said))
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "scripts").mkdir()
        (Path(d) / "scripts" / "lib.sh").write_text('# x\nDGO_TWO_NAMES="HEAVY HEAVY_FD\n  DISK_MIN_GB"   # until cli-108\n')
        got = moved_names(Path(d))
        check("the moved names are read from lib.sh's DGO_TWO_NAMES, over lines",
              got == {"BBOX_HEAVY", "BBOX_HEAVY_FD", "BBOX_DISK_MIN_GB"}, got)
    MOVED.clear()
    MOVED_LEFT.clear()
    # DGO-3965: the agent's verb by its former name
    verbs = ('./dgo agent list\n`dgo agent` is\ndgo.cmd agent new\nbash "${REPO_ROOT}/dgo" agent --app x\n'
             'run(["./dgo", "agent", "list"])\nrun([DGO, "agent", "--app"])\nrun([str(REPO / "dgo"), "agent"])\n'
             'run([str(DGO), "agent"])\n"$DGO" agent list\n${DGO} agent list\n')
    others = ("./dgo azaria list\nthe office agent\nthe DGO agent\ndgo agents\ndgo agent-x\nthe dgo_agent package\ndgo apps enable agent\n"
              "a dgo-agent image\n{\"kind\": \"agent\"}\n")
    got = scan_text(verbs)
    check("the agent's verb by its former name is a use, typed or as a list of words (10), and nothing else is",
          [(n, s) for n, s, _ in got] == [(n, "agent") for n in range(1, 11)] and not scan_text(others),
          (got, scan_text(others)))
    got = "".join(rename_line(line, {"agent"})[0] for line in verbs.splitlines(keepends=True))
    check("…renamed it is `dgo azaria`, and counts 0", got == verbs.replace("agent", "azaria") and not scan_text(got), got)
    got = rename_line("bbox agent list; «dgo agent list»; ./dgo agent list", {"cli", "agent"})[0]
    check("…a quote keeps it", got == "dgo agent list; «dgo agent list»; ./dgo azaria list", got)
    rc, _ = judge({"counts": {"agent": 3}, "files_read": 1}, {"agent": 4}, 1, Counter())
    check("…and one more than the baseline FAILS", rc == 1)
    print("dgo-caller-lint self-test: " + ("PASS" if not fails else f"{fails} FAILED"))
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="G127: every caller of bbox as the CLI, counted (DGO-1235, cli-101)")
    ap.add_argument("--list", action="store_true", help="every hit, one per line")
    ap.add_argument("--check", action="store_true", help="the default: fail when a shape counts more than the baseline")
    ap.add_argument("--measure", action="store_true", help="print the counts and never fail")
    ap.add_argument("--folders", action="store_true", help="every folder, not only the largest")
    ap.add_argument("--write-baseline", action="store_true", help="write today's counts as the baseline (only lower)")
    ap.add_argument("--raise", dest="raise_baseline", action="store_true",
                    help="with --write-baseline: allow a higher count (a shape newly counted)")
    ap.add_argument("--rename", nargs="+", metavar="PATH",
                    help="rename the --shapes uses in the tracked files at or under PATH (records and quotes kept)")
    ap.add_argument("--shapes", default="", help="for --rename: a comma list of " + ", ".join([*SHAPES, "link"]))
    ap.add_argument("--names", default="", help="for --rename with func or env: only these bbox_*/BBOX_* names (a comma list)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.rename:
        shapes = {s for s in a.shapes.split(",") if s}
        if not shapes or shapes - {*SHAPES, "link"}:
            print(f"dgo-caller-lint --rename: --shapes is a comma list of {', '.join([*SHAPES, 'link'])}")
            return 2
        names = {n for n in a.names.split(",") if n} or None
        written, total, refused = rename(a.rename, shapes, names=names)
        print(f"dgo-caller-lint --rename {','.join(sorted(shapes))}: {len(written)} file(s) written, "
              + (", ".join(f"{s} {c}" for s, c in sorted(total.items())) or "nothing to rename"))
        for r in refused:
            print(f"  refused: {r}")
        return 1 if refused else 0
    MOVED.clear()
    MOVED.update(moved_names())
    files, per_shape, per_file, every = scan()
    if files == 0:
        print("dgo-caller-lint — FAIL: no file was read; a count over nothing proves nothing")
        return 1
    if a.list:
        for rel, n, shape, line in every:
            print(f"{rel}:{n}  {shape:6}  {line}")
    total = sum(per_shape.get(s, 0) for s in CALLERS)
    print(f"dgo-caller-lint — {files} tracked text file(s) read; {total} caller(s) in "
          f"{len({r for r, _, s, _ in every if s != 'env'})} file(s): "
          + ", ".join(f"{s} {per_shape.get(s, 0)}" for s in CALLERS))
    print(f"  settings (env, cli-105c): {per_shape.get('env', 0)} use(s) of BBOX_* in "
          f"{len({r for r, _, s, _ in every if s == 'env'})} file(s); moved to DGO_ by lib.sh (DGO_TWO_NAMES): "
          f"{len(MOVED)} name(s), {len(MOVED_LEFT)} use(s) left under the former name")
    every_path = len(tracked())                          # asked again, not taken from the scan's own count
    seen = files + sum(SKIPPED.values())
    print(f"  not read: {sum(SKIPPED.values())} (" + ", ".join(f"{k} {v}" for k, v in sorted(SKIPPED.items()))
          + f") — read + not read = {seen}; `git ls-files` says {every_path}")
    if seen != every_path:
        print("dgo-caller-lint — FAIL: the scan did not account for every tracked path")
        return 1
    print(f"  history, kept as it was (not held, never renamed): {IN_RECORDS['uses']} use(s) in "
          f"{len(IN_RECORDS) - 1 if IN_RECORDS else 0} record file(s), {sum(QUOTED.values())} inside «…» quotes")
    print(f"  one-release shims, kept «until cli-108» (not held — cli-108 removes them): {sum(SHIMS.values())} use(s)"
          + (" (" + ", ".join(f"{s} {c}" for s, c in sorted(SHIMS.items())) + ")" if SHIMS else ""))
    print(f"  every line that says bbox in any case (the desk's measure, not held): {TRACE['lines']} line(s) in "
          f"{TRACE['files']} file(s)")
    per_folder, folder_files = Counter(), Counter()
    for rel, c in per_file.items():
        per_folder[folder(rel)] += c
        folder_files[folder(rel)] += 1
    if not a.list:
        shown = per_folder.most_common() if a.folders else per_folder.most_common(25)
        print(f"  by folder ({len(per_folder)}" + ("" if a.folders else ", the 25 largest; --folders for all") + "):")
        for name, c in shown:
            print(f"  {c:6}  {folder_files[name]:4} file(s)  {name}")
    counts = {s: per_shape.get(s, 0) for s in SHAPES}
    if a.write_baseline:
        # a ratchet's baseline only falls: a higher count is written only when asked by name (a shape newly counted)
        try:
            was = json.loads(BASELINE.read_text(encoding="utf-8"))["counts"]
        except (OSError, ValueError, KeyError):
            was = {}
        up = [f"{s} {was[s]} → {counts[s]}" for s in SHAPES if s in was and counts[s] > was[s]]
        if up and not a.raise_baseline:
            print("dgo-caller-lint — refused: the baseline may only fall (" + ", ".join(up)
                  + "); `--write-baseline --raise` when a shape is newly counted")
            return 1
        BASELINE.write_text(json.dumps({"counts": counts, "shims": sum(SHIMS.values()), "files_read": files,
                                        "files_with_callers": len(per_file), "folders": dict(sorted(per_folder.items()))},
                                       indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  baseline written: {BASELINE.relative_to(REPO)}")
    if a.measure:
        return 0
    try:
        doc = json.loads(BASELINE.read_text(encoding="utf-8"))
        doc["counts"]
    except (OSError, ValueError, KeyError):
        print(f"dgo-caller-lint — FAIL: no readable baseline at {BASELINE.relative_to(REPO)}")
        return 1
    rc, said = judge(doc, counts, files, per_folder, sum(SHIMS.values()), MOVED_LEFT)
    print("\n".join(said))
    return rc


def judge(doc: dict, counts: dict, files: int, per_folder: Counter, shims: int = 0,
          moved_left=()) -> tuple[int, list[str]]:
    """(exit code, what to print) for today's counts against a baseline document: a shape may only fall, and so may
    the one-release shims — a line that says «until cli-108» is a reason a person wrote, never a way around the count.
    A setting lib.sh moved (DGO_TWO_NAMES) and still used under its former name fails whatever the counts."""
    if moved_left:
        return 1, ([f"dgo-caller-lint — FAIL: {len(moved_left)} use(s) of a setting lib.sh moved to its DGO_ name "
                    "(DGO_TWO_NAMES) still under the former name — lib.sh unsets it when sourced, so this reads nothing:"]
                   + [f"    {rel}:{n}  {name} → DGO_{name[5:]}" for rel, n, name in moved_left[:40]]
                   + ([f"    … and {len(moved_left) - 40} more"] if len(moved_left) > 40 else [])
                   + ["  rename them (`--rename PATH… --shapes env --names …`), or keep one on purpose with «until cli-108»"])
    base = doc["counts"]
    if "shims" in doc and shims > int(doc["shims"]):
        return 1, [f"dgo-caller-lint — FAIL: more one-release shims than the baseline ({doc['shims']} → {shims}): a "
                   "line kept on the former name «until cli-108» is a call that must reach an office on the release "
                   "before — say why in the commit and write the baseline with `--write-baseline --raise`"]
    # a scan that quietly reads fewer files lowers every count and would pass: the files read are held too —
    # and a baseline that does not say how many it read cannot be held to it
    if "files_read" not in doc:
        return 1, [f"dgo-caller-lint — FAIL: {BASELINE.relative_to(REPO)} does not say how many files it read"]
    if files < int(doc["files_read"]) * 0.95:
        return 1, [f"dgo-caller-lint — FAIL: {files} file(s) read, the baseline read {doc.get('files_read')} — "
                   f"a count over fewer files proves nothing"]
    up = {s: (base.get(s, 0), counts.get(s, 0)) for s in SHAPES if counts.get(s, 0) > base.get(s, 0)}
    if up:
        said = ["dgo-caller-lint — FAIL: more callers than the baseline (it may only fall): "
                + ", ".join(f"{s} {b} → {c}" for s, (b, c) in up.items())]
        # where the new ones are: the folders that count more than they did (a baseline without folders names
        # none — it was written before they were kept)
        said += [f"    {f}: {doc['folders'].get(f, 0)} → {c}" for f, c in per_folder.most_common()
                 if "folders" in doc and c > doc["folders"].get(f, 0)]
        said.append("  the command is `./dgo` (`dgo.cmd` on Windows), and the agent's verb is `dgo azaria` — write that; "
                    "`--list` names every line")
        return 1, said
    down = sum(base.get(s, 0) for s in SHAPES) - sum(counts.get(s, 0) for s in SHAPES)
    return 0, ["dgo-caller-lint — PASS: no shape counts more than the baseline"
               + (f" ({down} fewer than it — `--write-baseline` holds the new count)" if down else "")]


if __name__ == "__main__":
    sys.exit(main())
