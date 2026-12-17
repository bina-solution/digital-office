#!/usr/bin/env python3
"""emoji-lint — gate G129: the office says nothing with an emoji (the owner, msg 3903: «בכללי אסור להשתמש באימוג'ים בשום מקום»).

    python3 scripts/refactor/emoji-lint.py              # WARN lines and a count per app; exit 0 (staged: warn first)
    python3 scripts/refactor/emoji-lint.py --list       # every line
    python3 scripts/refactor/emoji-lint.py --strict     # exit 1 on any finding (when the count is 0)
    python3 scripts/refactor/emoji-lint.py --self-test

DGO-3151. An emoji the office SAYS — in a screen's strings, a bot's reply, a message template — is the finding. The
group's own way out strips them already (apps/dashboard/group.py and apps/azaria-group/relay/say_group.py no_emoji, the
second for the relay's lines); what the apps' own code writes is still there: 2026-12-10 06:0x, 224 in 484 screen files,
110 of them in the INDOX chat bot's menu texts to clients. This gate reads every tracked source of apps/ and
platform-base/ (python, js, html, go, shell, yaml), comments and tests left out, and the two no_emoji patterns themselves
(a filter names what it removes), and says how many files it read; reading none fails. A person may send an emoji: that is
what they write, never in these files. Staged as AGENTS.md's rule 8: WARN until the count is 0, then --strict.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# it prints apps' lines, Hebrew and bidi marks among them: UTF-8 out on every OS (G10 — a Windows console is not)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⭕️⃣]")
EXTS = (".py", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".html", ".vue", ".go", ".sh", ".yaml", ".yml")
COMMENT = re.compile(r"^\s*(#|//|/?\*|<!--|--)")
SKIP_PARTS = {"node_modules", "vendor", "dist", "build", "__pycache__", "tests", "test", "testdata", "fixtures"}
# a filter that removes emoji names them: its own pattern is not the office speaking
FILTERS = {"apps/dashboard/group.py", "apps/azaria-group/relay/say_group.py"}


def is_test(name: str) -> bool:
    return name.startswith("test_") or name.endswith(("_test.py", "_test.go")) or ".test." in name or ".spec." in name


def tracked(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "apps", "platform-base"], capture_output=True, text=True,
                             timeout=60).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        out = []
    if not any(out):   # not a git tree (the self-test's): every file under the two folders
        out = [str(p.relative_to(root)) for base in ("apps", "platform-base") for p in (root / base).rglob("*") if p.is_file()]
    return [f for f in out if f]


def scan(root: Path, listed: list[str]):
    """→ (files read of those listed, findings [(path, line no, text)])."""
    files_read, findings = 0, []
    for rel in listed:
        parts = Path(rel).parts
        if not rel.endswith(EXTS) or is_test(parts[-1]) or SKIP_PARTS.intersection(parts) or rel in FILTERS:
            continue
        p = root / rel
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        files_read += 1
        for i, line in enumerate(text.split("\n"), 1):
            if EMOJI.search(line) and not COMMENT.match(line):
                findings.append((rel, i, line.strip()[:120]))
    return files_read, findings


def report(root: Path, strict: bool, listing: bool) -> int:
    out = tracked(root)
    # the test is on the listed files themselves (unread-error-lint's rule C), and again below on what could be read
    if not out:
        print("emoji-lint: no file listed under apps/ or platform-base/ — a gate that reads nothing proves nothing")
        return 1
    n, findings = scan(root, out)
    per = Counter("/".join(Path(f).parts[:2]) for f, _, _ in findings)
    if listing:
        for f, i, t in findings:
            print(f"{f}:{i}  {t}")
    else:
        for app, c in per.most_common():
            print(f"{'FAIL' if strict else 'WARN'} G129 {app}: {c} line(s) say an emoji")
    print(f"emoji-lint — G129: {n} source files read (apps/, platform-base/; tests and comments left out); "
          f"{len(findings)} line(s) with an emoji in {len(per)} app(s)")
    if n == 0:
        print("emoji-lint: no source file read — a gate that reads nothing proves nothing")
        return 1
    return 1 if (strict and findings) else 0


def self_test() -> int:
    bad = []
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)

        def put(rel, body):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        put("apps/bot/app.py", "MENU = 'how can I help? \U0001F31F'\n# a comment ✅ is not said\n")
        put("apps/bot/test_app.py", "assert '✅'\n")
        put("apps/ui/static/app.js", "const ok = 'done';\n// ⚠️ only a comment\n")
        put("platform-base/x/msg.yaml", "line: \"⚠️ down\"\n")
        put("apps/dashboard/group.py", "EMOJI = re.compile('[\U0001F000-\U0001FAFF]')\n")
        put("apps/bot/node_modules/lib.js", "x = '\U0001F600'\n")
        n, findings = scan(root, tracked(root))
        got = sorted(f"{f}:{i}" for f, i, _ in findings)
        if got != ["apps/bot/app.py:1", "platform-base/x/msg.yaml:1"]:
            bad.append(f"findings {got} (want the bot's menu and the yaml message; not a comment, a test, a filter's own "
                       "pattern or node_modules)")
        if report(root, True, False) != 1 or report(root, False, False) != 0:
            bad.append("--strict must fail on findings, the default only warn")
    with tempfile.TemporaryDirectory() as d:
        if report(Path(d), False, False) != 1:
            bad.append("a tree with no source must fail: reading nothing proves nothing")
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "apps/x").mkdir(parents=True)
        (Path(d) / "apps/x/notes.txt").write_text("\U0001F31F\n", encoding="utf-8")
        if report(Path(d), False, False) != 1:
            bad.append("files listed but none of them source (n == 0) must fail too")
    for b in bad:
        print("SELF-TEST FAIL:", b)
    print("emoji-lint self-test:", "FAILED" if bad else "OK")
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--self-test" in a:
        sys.exit(self_test())
    sys.exit(report(ROOT, strict="--strict" in a, listing="--list" in a))
