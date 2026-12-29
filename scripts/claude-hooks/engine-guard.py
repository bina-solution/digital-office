#!/usr/bin/env python3
"""engine-guard — no session sends the one Docker command that takes the whole office down (DGO-1872).

Registered in .claude/settings.json as a `PreToolUse` hook on every tool that runs a shell command (Bash,
Monitor, PowerShell), for a command that names «history».

WHY. On an engine whose BuildKit is older than v0.29.0 (Docker 28.5.2 among them) a build-history list panics dockerd
(moby/buildkit#6614), and the engine that comes back stops every container the crash left running. Twice on the HP, both
times an agent looking at a build's progress: 2026-11-13, six hours; 2026-12-28 00:27:46, `docker buildx history ls`,
almost eleven. The rule was written in context/dgo/running-the-stack.md after the first; a rule only in prose did not
stop the second.

WHAT IS REFUSED. `docker buildx history …`, its alias `docker builder history …` and `docker-buildx history …`, wherever
the shell would run them: after `&&`, `|`, `;` or a word such as `timeout 8`, inside `$(…)` and backticks, and in the
text handed to `bash -c`, `ssh`, `wsl`, `watch` and the like, or piped into a shell. Its `--help` passes. Text that only names it (a commit message, a
grep, a heredoc written to a file, a comment) passes too.

WHAT IT CANNOT SEE. A script file that holds the command (one written and run in the same call too), another language
that calls it (`python3 -c`), and a name built from pieces (`${D} buildx …`). The tracked shell files are read for it by
test_engine_guard.py. An agent that is not Claude Code does not run this hook. The end of the whole
question is the engine itself (DGO-1871); this file goes when every office's engine is fixed.

SAFETY. Anything it cannot read passes: a guard that fails must not stop the work.
"""
from __future__ import annotations

import json
import re
import sys

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

REASON = (
    "engine-guard: `docker buildx history` is refused. On this engine it can crash dockerd, and then the whole office "
    "stops (the HP: 6 hours on 2026-11-13, almost 11 on 2026-12-28; DGO-1872, moby/buildkit#6614). To see where a build "
    "stands, read its log (data/follow/run-*.log, or the output of the command that builds) or `docker top` of the "
    "container that builds. Do not look for another way to ask the engine for its build history."
)

#: options between the words: `-H unix://…`, `--context x`, `--builder=b`, `-D`. One way to read each option: two ways
#: («-{1,2}») made 20 options take five seconds
_OPTS = r"(?:\s+-[\w-]+(?:=\S+)?(?:\s+(?!-)\S+)?)*"
_ASKS = re.compile(
    r"(?<![\w.-])(?:docker(?:\.exe)?" + _OPTS + r"\s+(?:buildx|builder)|docker-buildx(?:\.exe)?)" + _OPTS
    + r"\s+history(?![\w./-])(?P<rest>[^;|&\n)]*)")
#: a word whose quoted argument is itself run by a shell
_SHELLS = re.compile(r"(?<![\w.-])(?:ba|z|da|k)?sh(?![\w.-])|(?<![\w.-])(?:eval|ssh|wsl(?:\.exe)?|su|pwsh|powershell(?:\.exe)?|cmd(?:\.exe)?|watch|flock|tmux|parallel)(?![\w.-])")
#: …unless a program that searches or records stands between them: `wsl -- grep -rn '…'`, `rg -t sh '…'`
_READS = re.compile(r"(?:^|\s)(?:[ef]?grep|rg|git)\s")
#: what follows is piped into a shell: `echo '…' | sudo bash`
_INTO_SHELL = re.compile(r"[^;&\n|]*(?:\|[^;&\n|]*)*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:(?:ba|z|da)?sh|ssh)(?![\w.-])")
#: a program that only prints or searches what it is given
_TALKS = re.compile(r"(?:^|[;|&(\n]\s*)(?:(?:then|do|else|\{)\s+)?"
                    r"(?:echo|printf|e?grep|rg|git\s+(?:grep|log|commit))\b[^;|&\n]*\Z")    # \Z: `$` also ends the line before
_HEREDOC = re.compile(r"(?<![<(\w])<<(?!<)(?P<dash>-?)\s*(?P<q>\\|['\"]?)(?P<tag>[A-Za-z_][\w.-]*)")
_TICKS = re.compile(r"(?<!\\)`([^`]*)`")
_NEAR = 2000          # how far around a word its own command is read: a long command stays quick to read
_DEPTH = 6


def _heredocs(text: str) -> tuple[str, list[str]]:
    """The text without the bodies of its heredocs, and what of them a shell runs.

    That is the whole body when a shell reads it (`bash <<'E'`, `ssh host <<E`, `cat <<E | bash`), and each substitution
    in a body whose tag is not quoted. A `<<word` no line closes is not a heredoc (`grep '<<EOF' f`).
    """
    kept, run, lines, i = [], [], text.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        for m in _HEREDOC.finditer(line):
            end = next((n for n in range(i, len(lines))
                        if (lines[n].lstrip("\t") if m["dash"] else lines[n]).rstrip("\r") == m["tag"]), -1)
            if end < 0:
                continue
            body = "\n".join(lines[i:end])
            i = end + 1
            if not m["q"]:
                run += _TICKS.findall(body)
                run += [body[s.end():_closing(body, s.end())] for s in re.finditer(r"(?<!\\)\$\(", body)]
            if _SHELLS.search(re.split(r"[;|&]", line[:m.start()])[-1]) or _INTO_SHELL.match(line, m.end()):
                run.append(body)
    return "\n".join(kept), run


def _closing(text: str, i: int) -> int:
    """The index of the `)` that closes the `$(` whose text starts at i."""
    depth, quote = 1, ""
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    return len(text)


def asks_history(text: str, depth: int = 0) -> bool:
    """Would a shell that runs this text ask an engine for its build history?"""
    if depth > _DEPTH or "history" not in text:
        return False
    text, bodies = _heredocs(text.replace("\\\n", " "))
    if any(asks_history(b, depth + 1) for b in bodies):
        return True
    bare, i = "", 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            bare += text[i + 1:i + 2]
            i += 2
        elif text.startswith("$(", i):
            end = _closing(text, i + 2)
            if asks_history(text[i + 2:end], depth + 1):
                return True
            bare += "\0"
            i = end + 1
        elif c == "`":
            end = text.find("`", i + 1)
            end = len(text) if end < 0 else end
            if asks_history(text[i + 1:end], depth + 1):
                return True
            bare += "\0"
            i = end + 1
        elif c in "'\"":
            j = i + 1
            while j < len(text) and text[j] != c:
                if c == '"' and text.startswith("$(", j):      # a substitution runs inside double quotes too
                    end = _closing(text, j + 2)
                    if asks_history(text[j + 2:end], depth + 1):
                        return True
                    j = end + 1
                    continue
                j += 2 if c == '"' and text[j] == "\\" else 1
            word = text[i + 1:j]
            if c == '"':
                if any(asks_history(b, depth + 1) for b in _TICKS.findall(word)):
                    return True
                word = re.sub(r'\\(["\\$`])', r"\1", word)
            if re.search(r"\s", word):
                if asks_history(word, depth + 1):       # first, it is the cheap question; then: does a shell run it?
                    here = re.split(r"[;|&\n]", bare[-_NEAR:])[-1]
                    if (_SHELLS.search(here) and not _READS.search(here)) or _INTO_SHELL.match(text, j + 1, j + _NEAR):
                        return True
                bare += "\0"
            else:
                bare += word                                    # `docker "buildx" history` is the command itself
            i = j + 1
        elif c == "#" and (not bare or bare[-1].isspace()):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        else:
            bare += c
            i += 1
    for m in _ASKS.finditer(bare):
        if re.search(r"(?:^|\s)(?:--help|-h)(?:\s|$)", m["rest"]):
            continue
        if _TALKS.search(bare[max(0, m.start() - _NEAR):m.start()]) and not _INTO_SHELL.match(bare, m.end()):
            continue
        return True
    return False


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        command = str((payload.get("tool_input") or {}).get("command") or "")
        refused = payload.get("tool_name") in ("Bash", "Monitor", "PowerShell") and asks_history(command)
    except Exception as e:  # noqa: BLE001 — see SAFETY above
        print(f"engine-guard: could not read this command ({type(e).__name__}); it goes through", file=sys.stderr)
        return 0
    if refused:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": REASON}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
