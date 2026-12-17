#!/usr/bin/env python3
"""office-branch — every office commits on ITS OWN branch, and an agent never leaves it.

Registered in .claude/settings.json twice: as a `PreToolUse` hook on Bash (filtered to `git *`), where it
refuses the git commands that would break the rule, and as a `SessionStart` hook, where it prints the
office's branch and whether the checkout is on it, so no session has to remember.

THE RULE (AGENTS.md rule 6; the owner, 2026-10-08 and again 2026-10-21: "you should always stay on
dgo-mac and same for every other dgo should stay on his branch"). On the DGO line each office has one
branch of its own — mac-dgo, hp-dgo, vps1-dgo, dell-dgo, claude-dgo — cut from `dgo`. An office's
checkout commits and pushes on that branch only; it takes the other offices' work by merging
`dgo-stable`, and nothing else is merged, rebased, reset, force-pushed, created, renamed or deleted
from a session. The branch is DECLARED, per office, as `DGO_BRANCH=<branch>` in the office's `.env`
(or in the environment); an office that declares nothing is warned, never blocked (AGENTS.md rule 8:
warn first, refuse once every office declares).

WHY A HOOK. The rule was written on 2026-10-08 and broken by 2026-10-21 — the MacBook ran `dgo-pair`
for 17 days — because nothing checked it: a rule only in prose is a rule each session re-reads or not.
The DGOs security review (S8) found three offices on three code lines, so a security fix proven on one
office was absent on the others. The hook makes the branch a fact the harness enforces.

WHAT IS REFUSED (on `git …` commands, each segment of `a && b; c` judged alone)
  * `git switch …`, `git checkout <ref>` (a path checkout, `git checkout -- <path>`, is fine; checking
    out the office's own branch is fine), `-b/-B/--orphan/--detach`;
  * `git branch` that creates, deletes, moves or forces (listing is fine);
  * `git commit` and `git push` while HEAD is not the office's branch; a push with `--force*`,
    `--delete`, `--mirror`, `--all`, or a refspec naming another branch;
  * `git merge` of anything but `dgo-stable` (or the office's own branch from a remote), `git pull
    --rebase`, `git rebase` (except --abort/--quit), `git reset` to a commit, `git tag` that writes,
    `git filter-repo`/`filter-branch`/`replace`/`update-ref`/`symbolic-ref`.
  Everything else — status, log, diff, add, fetch, stash, show, blame, … — passes untouched.

THE OWNER'S EXPLICIT ASK. When the owner asks, in chat, for one of the forbidden acts (a merge of
something else, a branch), run it with `DGO_GIT_OVERRIDE=1 git …` so the reason is on the command line;
the hook lets it through and says so.

SAFETY. The hook can never wedge a session on its own: a git command it cannot parse, a missing git, or
any exception lets the command through (exit 0) with a warning. `onFailure: block` in settings.json
covers the one failure the hook cannot judge from inside — an interpreter that is not there — because
every office needs python3 for dgo anyway, and a loud refusal beats a guard that silently vanished.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

# it says the office's branch in Hebrew too: UTF-8 out, or a Windows console's code page crashes the print (G10)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

OVERRIDE = "DGO_GIT_OVERRIDE"
STABLE = "dgo-stable"
GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix"}
GLOBAL_FLAGS = {"--no-pager", "--paginate", "-p", "-P", "--bare", "--no-replace-objects", "--literal-pathspecs",
                "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks"}
SEPARATORS = {"&&", "||", ";", "|", "&"}
BRANCH_LIST_FLAGS = {"-a", "--all", "-r", "--remotes", "-l", "--list", "-v", "-vv", "--verbose", "--show-current",
                     "--no-color", "--color", "--column", "--no-column", "-i", "--ignore-case"}
BRANCH_LIST_WITH_VALUE = {"--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--format",
                          "--sort", "-u", "--set-upstream-to", "--unset-upstream"}
#: the options of `git tag` that take a VALUE — a `-l` in that slot is the value, not the list (the second reader)
TAG_WITH_VALUE = {"--format", "--sort", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
                  "--message", "--file", "--trailer", "--cleanup", "-u", "--local-user", "-m", "-F"}
#: every form of `git tag` that writes, short and long (with `=` forms matched by prefix)
TAG_WRITES = ("-d", "--delete", "-a", "--annotate", "-s", "--sign", "-u", "--local-user", "-f", "--force", "-m",
              "--message", "-F", "--file", "-e", "--edit", "--trailer")


def lists(args: list[str], with_value) -> bool:
    """Does `-l`/`--list` stand as itself here — not as the value of an option before it (`--format -l` is a format)?"""
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in with_value:
            skip = True
            continue
        if a in ("-l", "--list"):
            return True
    return False


BRANCH_MUTATING = {"-d", "-D", "--delete", "-m", "-M", "--move", "-c", "-C", "--copy", "-f", "--force",
                   "--edit-description"}


def run_git(root: str, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def declared_branch(root: str) -> str:
    """`DGO_BRANCH` from the environment, else from `<root>/.env` — the last assignment wins, quotes dropped."""
    value = os.environ.get("DGO_BRANCH", "").strip()
    if value:
        return value
    try:
        with open(os.path.join(root, ".env"), encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                m = re.match(r"^\s*(?:export\s+)?DGO_BRANCH\s*=\s*(.*?)\s*$", line)
                if m:
                    value = m.group(1).strip().strip('"').strip("'")
    except OSError:
        pass
    return value


def head_branch(root: str) -> str:
    return run_git(root, "rev-parse", "--abbrev-ref", "HEAD")  # "HEAD" when detached, "" outside a repo


REDIRECT_BARE = re.compile(r"^(\d*>>?|<|&>|>\|)$")          # `>` `>>` `2>` `<` `&>` — the target is the next token
REDIRECT_WHOLE = re.compile(r"^(\d*>&\d+|&>\S+|\d*>>?\S+|<\S+)$")  # `2>&1` `&>/dev/null` `>out` `2>/dev/null` `<in`


#: a here-document operator — `<<WORD`, `<<'WORD'`, `<<"WORD"`, `<<-WORD` (a `<<<` here-string is not one)
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
#: what a command the guard cannot read may not do unseen
UNREADABLE_VERB = re.compile(r"\bgit\b[^;&|\n]*?\b(push|merge|rebase|reset|switch|checkout|branch|tag|pull|"
                             r"filter-repo|filter-branch|replace|update-ref|symbolic-ref)\b")


def strip_heredocs(command: str) -> str:
    """The command without the BODIES of its here-documents: a body is data the shell hands a program on stdin, never
    a command. On 2026-11-06 an apostrophe inside `git commit -F - <<'MSG' … MSG` made the whole command unreadable to
    shlex, the guard let it through, and the push beside it reached dgo-stable from a Mac session (issues/the-office-
    branch-guard-lets-…). A body is dropped only up to its own terminator line; an operator whose terminator never
    comes (a `<<` inside quotes, say) drops nothing, so no command after it can hide. Never raises."""
    try:
        lines = command.split("\n")
        out: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            out.append(line)
            i += 1
            for m in HEREDOC.finditer(line):
                word, dash = m.group(3), m.group(1) == "-"
                end = next((j for j in range(i, len(lines))
                            if (lines[j].lstrip("\t") if dash else lines[j]) == word), None)
                if end is None:
                    continue                    # no terminator: not a body the guard can tell apart — keep it all
                i = end + 1                     # the body and its terminator are not commands
        return "\n".join(out)
    except Exception:                           # the guard never wedges a session on its own bug
        return command


def space_operators(text: str) -> str:
    """The text with `;`, `&&`, `||`, `|` and a background `&` spaced out wherever they stand OUTSIDE quotes.

    shlex splits words on whitespace only, so `git log -1; git push origin HEAD:dgo-stable` was ONE command whose verb
    is `log`, and the push inside it was never judged — the 2026-11-06 push of the 27th batch went out exactly this way
    (`… | cut -c1-120; git push …`). A redirection keeps its `&` (`2>&1`, `&>file`, `>&2`) and `>|` its bar, so a
    redirection is still never read as a refspec (a27f51a9). Never raises."""
    try:
        out: list[str] = []
        quote = ""
        i, n = 0, len(text)
        while i < n:
            c = text[i]
            if quote:
                out.append(c)
                if c == "\\" and quote == '"' and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                if c == quote:
                    quote = ""
                i += 1
                continue
            if c == "\\" and i + 1 < n:
                out.append(text[i:i + 2])
                i += 2
                continue
            if c in ("'", '"'):
                quote = c
            elif c == ";":
                c = " ; "
            elif c == "|":
                if text[i:i + 2] == "||":
                    out.append(" || ")
                    i += 2
                    continue
                if not (i and text[i - 1] == ">"):
                    c = " | "
            elif c == "&":
                if text[i:i + 2] == "&&":
                    out.append(" && ")
                    i += 2
                    continue
                if not ((i and text[i - 1] in "<>") or text[i + 1:i + 2] == ">"):
                    c = " & "
            out.append(c)
            i += 1
        return "".join(out)
    except Exception:                           # the guard never wedges a session on its own bug
        return text


def segments(command: str) -> list[list[str]]:
    """The command split into shell segments, each a token list (quotes honoured, operators split off,
    redirections dropped — `2>&1` is not a refspec). Here-document BODIES are not read (`strip_heredocs`)."""
    text = space_operators(strip_heredocs(command).replace("\n", " ; "))
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError:
        # still unreadable: a forbidden git verb in it is SAID (stage one of AGENTS.md rule 8 — warn, then refuse)
        verb = UNREADABLE_VERB.search(text)
        return [["git", "__unreadable__", verb.group(1)]] if verb else []
    out: list[list[str]] = [[]]
    skip_next = False
    for tok in tokens:
        if skip_next:
            skip_next = False
            continue
        if tok in SEPARATORS:
            out.append([])
        elif REDIRECT_BARE.match(tok):
            skip_next = True
        elif REDIRECT_WHOLE.match(tok) or tok.startswith("<<"):
            continue                            # a redirection, or a here-document's operator (its body is gone)
        else:
            out[-1].append(tok)
    return [s for s in out if s]


def git_invocation(seg: list[str]) -> tuple[bool, dict, list[str]]:
    """(is a git command, assignments before it, the args after `git`) — `env`/`sudo` prefixes skipped."""
    assigns: dict = {}
    i = 0
    while i < len(seg):
        tok = seg[i]
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", tok)
        if m:
            assigns[m.group(1)] = m.group(2)
            i += 1
            continue
        if tok in ("env", "sudo", "command", "exec", "nice", "time"):
            i += 1
            continue
        break
    if i < len(seg) and os.path.basename(seg[i]) == "git":
        return True, assigns, seg[i + 1:]
    return False, assigns, []


def split_global(args: list[str]) -> tuple[dict, str, list[str]]:
    """git's own options before the verb → ({'-C': dir, ...}, verb, verb args)."""
    opts: dict = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in GLOBAL_WITH_VALUE and i + 1 < len(args):
            opts.setdefault(a, args[i + 1])
            i += 2
            continue
        if any(a.startswith(g + "=") for g in GLOBAL_WITH_VALUE):
            k, v = a.split("=", 1)
            opts.setdefault(k, v)
            i += 1
            continue
        if a in GLOBAL_FLAGS or (a.startswith("-") and a not in ("-h", "--help") and len(args) > i + 1 and a.startswith("--") is False and a in ("-p", "-P")):
            i += 1
            continue
        if a.startswith("-"):
            i += 1
            continue
        return opts, a, args[i + 1:]
    return opts, "", []


def is_path(root: str, tok: str) -> bool:
    return os.path.exists(os.path.join(root, tok)) or os.path.exists(tok)


def positionals(args: list[str]) -> list[str]:
    out = []
    for a in args:
        if a == "--":
            break
        if not a.startswith("-"):
            out.append(a)
    return out


def own_ref(ref: str, branch: str) -> bool:
    """`mac-dgo`, `origin/mac-dgo`, `office/mac-dgo`, `refs/heads/mac-dgo`, `refs/remotes/x/mac-dgo`."""
    return ref == branch or ref.endswith("/" + branch)


def judge(root: str, verb: str, args: list[str], branch: str, head: str) -> tuple[str, str]:
    """('allow' | 'deny' | 'warn', reason). `branch` empty means the office declared nothing."""
    on_own = bool(branch) and head == branch
    where = f"HEAD is `{head}`" if head else "this is not a git checkout"
    need = f"this office commits on `{branch}` ({where})" if branch else "DGO_BRANCH is not declared in .env"

    if verb == "switch":
        return "deny", f"`git switch` leaves the office's branch; {need}. Stay on it (AGENTS.md rule 6)."
    if verb == "checkout":
        if any(a in ("-b", "-B", "--orphan", "--detach", "-t", "--track") or a.startswith("--orphan=") for a in args):
            return "deny", f"`git checkout` that creates or detaches a branch is refused; {need}."
        if "--" in args:
            return "allow", ""
        pos = positionals(args)
        if not pos:
            return "allow", ""
        target = pos[0]
        if is_path(root, target):
            return "allow", ""
        if branch and own_ref(target, branch):
            return "allow", ""
        return "deny", f"`git checkout {target}` would leave the office's branch; {need}. Paths are checked out with `git checkout -- <path>`."
    if verb == "branch":
        if any(a in BRANCH_MUTATING for a in args):
            return "deny", "`git branch` may not create, delete, move or force a branch from a session (AGENTS.md rule 6)."
        if lists(args, BRANCH_LIST_WITH_VALUE):
            return "allow", ""        # with --list every word is a PATTERN: a read (DGO-2371)
        skip = False
        for a in args:
            if skip:
                skip = False
                continue
            if a in BRANCH_LIST_WITH_VALUE:
                skip = True
                continue
            if any(a.startswith(f + "=") for f in BRANCH_LIST_WITH_VALUE):
                continue
            if a.startswith("-"):
                continue
            return "deny", f"`git branch {a}` creates a branch; a session never does (AGENTS.md rule 6)."
        return "allow", ""
    if verb == "commit":
        if not branch:
            return "warn", "DGO_BRANCH is not declared in this office's .env — the commit goes through, but declare the office's branch (mac-dgo, hp-dgo, vps1-dgo, dell-dgo, claude-dgo) so the guard can hold it."
        if not on_own:
            return "deny", f"a commit on `{head}` is refused: {need}. Check the office's branch out first (the owner's instruction, 2026-10-21)."
        return "allow", ""
    if verb == "push":
        if any(a in ("-f", "--force", "--force-with-lease", "--force-if-includes", "-d", "--delete", "--mirror", "--all", "--prune") or a.startswith("--force") for a in args):
            return "deny", "a push that forces, deletes or mirrors is refused from a session (AGENTS.md rule 6)."
        if not branch:
            return "warn", "DGO_BRANCH is not declared in this office's .env — the push goes through, but declare the office's branch so the guard can hold it."
        if not on_own:
            return "deny", f"a push from `{head}` is refused: {need}."
        pos = positionals(args)
        for spec in pos[1:]:  # pos[0] is the remote
            spec = spec.lstrip("+")
            src, _, dst = spec.partition(":")
            names = [n for n in (src, dst) if n and n != "HEAD"]
            for n in names:
                n = re.sub(r"^refs/heads/", "", n)
                if not own_ref(n, branch):
                    return "deny", f"a push that names `{n}` is refused: this office pushes `{branch}` only."
        return "allow", ""
    if verb == "merge":
        # every word not an option is judged as a source, past a `--` too (git merge drops it and merges what follows),
        # and an abort passes only when no branch is named: `git merge -m --abort origin/hp-dgo` merges (the second
        # reader, 2026-12-17). A message's words still read as sources, so a message goes as `--file=<path>` (issues/
        # the-branch-guard-read-a-merge-message-as-the-branch-to-merge-…).
        sources = [a for a in args if a != "--" and not a.startswith("-")]
        if not sources and any(a in ("--abort", "--continue", "--quit") for a in args):
            return "allow", ""
        if not branch:
            return "warn", "DGO_BRANCH is not declared — the merge goes through, but an office takes others' work only by merging dgo-stable into its own branch."
        if not on_own:
            return "deny", f"a merge while on `{head}` is refused: {need}."
        for src in sources:
            if own_ref(src, STABLE) or own_ref(src, branch):
                continue
            return "deny", f"`git merge {src}` is refused: an office takes the others' work by merging `{STABLE}` into `{branch}`, nothing else (AGENTS.md rule 6). The owner's explicit ask runs with {OVERRIDE}=1."
        return "allow", ""
    if verb == "pull":
        if any(a in ("-r", "--rebase") or a.startswith("--rebase=") for a in args):
            return "deny", "`git pull --rebase` rewrites the branch; fetch and merge instead (AGENTS.md rule 6)."
        if branch and not on_own:
            return "deny", f"a pull into `{head}` is refused: {need}."
        pos = positionals(args)
        for spec in pos[1:]:
            if branch and not own_ref(spec, branch) and not own_ref(spec, STABLE):
                return "deny", f"`git pull … {spec}` merges another branch; an office pulls its own branch or merges `{STABLE}`."
        return "allow", ""
    if verb == "rebase":
        if any(a in ("--abort", "--quit") for a in args):
            return "allow", ""
        return "deny", "`git rebase` rewrites history; never from a session (AGENTS.md rule 6)."
    if verb == "reset":
        if any(a in ("--hard", "--soft", "--keep", "--merge") for a in args):
            return "deny", "`git reset` that moves the branch or discards the tree is refused (AGENTS.md rule 6). To unstage: `git reset -- <path>`."
        pos = positionals(args)
        if pos and pos[0] != "HEAD" and not is_path(root, pos[0]):
            return "deny", f"`git reset {pos[0]}` moves the branch; refused (AGENTS.md rule 6)."
        return "allow", ""
    if verb == "tag":
        listing = lists(args, TAG_WITH_VALUE)   # with --list the words are PATTERNS: a read (DGO-3178)
        writes = any(a in TAG_WRITES or any(a.startswith(w + "=") for w in TAG_WRITES if w.startswith("--"))
                     or (a.startswith("-m") and len(a) > 2 and not a.startswith("--")) for a in args)
        if writes or (positionals(args) and not listing):
            return "deny", "a tag is written or deleted only on the owner's explicit ask (AGENTS.md rule 6)."
        return "allow", ""
    if verb in ("filter-repo", "filter-branch", "replace", "update-ref", "symbolic-ref"):
        return "deny", f"`git {verb}` rewrites refs or history; refused from a session (AGENTS.md rule 6)."
    return "allow", ""


def session_line(root: str) -> str:
    branch, head = declared_branch(root), head_branch(root)
    if not head:
        return "office-branch: not a git checkout."
    if not branch:
        return (f"office-branch: HEAD is `{head}`; DGO_BRANCH is NOT declared in .env — every office commits on its own "
                "branch (mac-dgo, hp-dgo, vps1-dgo, dell-dgo, claude-dgo; AGENTS.md rule 6). Declare it; until then the guard only warns.")
    if head == branch:
        return f"office-branch: this office commits on `{branch}` and HEAD is on it. Take others' work only by `git merge {STABLE}`."
    return (f"office-branch: MISMATCH — this office commits on `{branch}` but HEAD is `{head}`. Commits and pushes are refused "
            f"until the checkout is back on `{branch}` (the owner's instruction, 2026-10-21; AGENTS.md rule 6).")


def vault_line(root: str) -> str:
    """The office's vault, when this machine has one (DGO-1642).

    One line, at session start, because that is what makes «סשן שנפתח על תיקיית הלשכה מתחיל ממנה» true
    for a Claude Code session too: the vault is NOT in the checkout, so nothing else would ever mention
    it. Silent when there is no vault — an office without Obsidian must not be told about a folder that
    is not there, and a line printed always is a line nobody reads.
    """
    path = os.path.join(root, os.pardir, "vault")
    for candidate in ("/workspace/vault", os.path.normpath(path)):
        if os.path.isdir(candidate) and os.path.isfile(os.path.join(candidate, "00 - START HERE.md")):
            return (f"הכספת של הלשכה: `{candidate}` — התחל מ-`00 - START HERE.md` (מה זו הלשכה, "
                    f"מה מותקן, ואיפה כל דבר כתוב).")
    return ""


def main() -> int:
    if "--session" in sys.argv:
        root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        print(session_line(root))
        line = vault_line(root)
        if line:
            print(line)
        return 0
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if payload.get("tool_name") != "Bash":
        return 0
    command = str((payload.get("tool_input") or {}).get("command") or "")
    cwd = payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    warnings: list[str] = []
    for seg in segments(command):
        is_git, assigns, args = git_invocation(seg)
        if not is_git:
            continue
        opts, verb, vargs = split_global(args)
        if not verb:
            continue
        if verb == "__unreadable__":
            warnings.append(f"office-branch: this command cannot be read (its quoting), and it names `git "
                            f"{vargs[0] if vargs else '?'}` — the guard could not judge it. Split it, or put text in a "
                            "file, so a forbidden act cannot pass unseen (stage one of AGENTS.md rule 8: refused next).")
            continue
        root = opts.get("-C") or cwd
        if not os.path.isabs(root):
            root = os.path.join(cwd, root)
        if assigns.get(OVERRIDE) == "1" or os.environ.get(OVERRIDE) == "1":
            warnings.append(f"{OVERRIDE}=1: `git {verb}` runs on the owner's explicit ask — say so in the report.")
            continue
        try:
            verdict, reason = judge(root, verb, vargs, declared_branch(root), head_branch(root))
        except Exception as exc:  # never wedge a session on the guard's own bug
            warnings.append(f"office-branch could not judge `git {verb}` ({exc}); it ran unchecked.")
            continue
        if verdict == "deny":
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": f"office-branch: {reason}"}}))
            return 0
        if verdict == "warn":
            warnings.append(f"office-branch: {reason}")
    if warnings:
        print(json.dumps({"systemMessage": " ".join(warnings)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
