#!/usr/bin/env python3
"""relay-language-lint — gate G136: what the relay says in the group comes from the DGO's language, and the fixed
Hebrew it still says only goes down.

WHY (DGO-3486, the owner's msg 4834: «כל ההתנהגות בלשכה צריכה להיות בשפה של הלשכה … ותמיד נגזר מהשפה של הלשכה …
וזה צריך להיות ברמת המוצר»). Measured 2026-12-16: Examplef declares `language: en` and runs the relay, and its group
read «עדכוני משימות» and «⚠️ לחץ על המשאבים…» — words the relay's code says in Hebrew whatever the DGO's language.
The relay held 329 such literals in 15 files at HEAD that day. A language table (updates.py's WORDS, keyed "he"/"en" and chosen through
relay/language.py) is the way out; this gate keeps the count from growing back while the files move to it.

WHAT IT COUNTS. Every tracked apps/azaria-group/relay/*.py but its tests: each string constant with a Hebrew letter,
except a docstring (prose for maintainers), a value of a dict that has both an "he" and an "en" key (a language table:
it IS derived), and a literal whose first line is marked `# @i18n-ok`, or under a comment line marked so (a value the
code COMPARES — the
owner's own words it listens for — kept Hebrew on purpose; the same marker as lang-coverage.py's `@i18n-ok`). The
counts are a BASELINE — debt, not permission: a file's count may not rise, a file that had none may not gain one, and a
count that FELL without being recorded fails too, so the number only goes down.

    python3 scripts/refactor/relay-language-lint.py             # the check
    python3 scripts/refactor/relay-language-lint.py --self-test # the shapes it counts and spares
"""
import ast
import pathlib
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")          # it prints Hebrew: a Windows console would die on it (G10)
REPO = pathlib.Path(__file__).resolve().parents[2]
HEBREW = re.compile(r"[א-ת]")
MARK = "@i18n-ok"

#: file → fixed Hebrew literals, measured 2026-12-16 on hp-dgo (DGO-3486). Shrink only: a file that moves its words
#: to a language table lowers its number here in the same commit.
BASELINE = {
    # balance.py, board.py, botsource.py, commands.py, dropped.py, media.py, relay_group.py, reports.py, route.py,
    # say_group.py, updates.py, voice.py: 0 — through language.words() (DGO-3486)
    "apps/azaria-group/relay/desk.py": 12,
    "apps/azaria-group/relay/language.py": 1,
    "apps/azaria-group/relay/run.py": 15,
}


def fixed_hebrew(text):
    """The line numbers of the fixed Hebrew literals one Python source holds (see WHAT IT COUNTS)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    lines = text.splitlines()
    spared = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and body \
                and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            spared.add(id(body[0].value))                          # a docstring
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            if {"he", "en"} <= keys:                               # a language table
                for v in node.values:
                    spared.update(id(n) for n in ast.walk(v))
        if isinstance(node, ast.JoinedStr):                       # an f-string is ONE literal, whatever its pieces
            spared.update(id(v) for v in node.values)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            hebrew = any(isinstance(v, ast.Constant) and isinstance(v.value, str) and HEBREW.search(v.value)
                         for v in node.values)
        else:
            hebrew = isinstance(node, ast.Constant) and isinstance(node.value, str) and HEBREW.search(node.value)
        if not hebrew:
            continue
        if id(node) in spared:
            continue
        n = node.lineno
        here = lines[n - 1] if 0 < n <= len(lines) else ""
        above = lines[n - 2] if 1 < n <= len(lines) + 1 else ""
        if MARK in here or (above.strip().startswith("#") and MARK in above):
            continue
        found.append(n)
    return sorted(found)


def scan():
    # the tracked files, read as the checkout holds them: an uncommitted edit counts here as it will once committed
    rels = subprocess.run(["git", "-C", str(REPO), "ls-files", "apps/azaria-group/relay/*.py"],
                          capture_output=True, text=True).stdout.split()
    files = [r for r in rels if r.count("/") == 3 and not pathlib.PurePosixPath(r).name.startswith("test")]
    counts = {}
    for rel in sorted(files):
        try:
            text = (REPO / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue                              # deleted in the checkout, not yet in git: nothing it says
        n = len(fixed_hebrew(text))
        if n:
            counts[rel] = n
    return files, counts


def judge(counts, baseline):
    out = []
    for rel in sorted(set(counts) | set(baseline)):
        now, was = counts.get(rel, 0), baseline.get(rel, 0)
        if now > was:
            out.append(f"{rel}: {now} fixed Hebrew literal(s), the baseline says {was} — say it through a language "
                       "table (updates.py WORDS + relay/language.py), or mark a value the code compares `# @i18n-ok`")
        elif now < was:
            out.append(f"{rel}: {now}, the baseline says {was} — record the fall (BASELINE): the number only goes down")
    return out


def main():
    files, counts = scan()
    if not files:
        print("G136 FAIL — no relay file read")
        return 1
    problems = judge(counts, BASELINE)
    print(f"G136 — {len(files)} relay file(s) read; {sum(counts.values())} fixed Hebrew literal(s) in {len(counts)} "
          f"({sum(BASELINE.values())} in the baseline)")
    for p in problems:
        print(f"  FAIL  {p}")
    print("G136 " + ("FAIL" if problems else "PASS"))
    return 1 if problems else 0


def self_test():
    src = '''"""מודול — a docstring is prose."""
WORDS = {"he": {"head": "עדכוני משימות"}, "en": {"head": "Task updates"}}
ONLY_HE = {"he": "שלום"}
def f():
    """תיעוד."""
    say("לחץ על המשאבים")
    if text == "תן הרשאות":  # @i18n-ok — the owner's words the code listens for
        pass
    # @i18n-ok: a command word
    x = "שבת"
    y = f"נשלח {n} מתוך {m} הודעות"
    return "English only"
'''
    cases = [
        (fixed_hebrew(src), [3, 6, 11], "a fixed message, a one-language dict and an f-string (once) count; "
                                         "docstrings, a language table and a marked line do not"),
        (fixed_hebrew("x = (\n"), [], "a file that does not parse is no finding here"),
        (judge({"a.py": 3}, {"a.py": 3}), [], "the baseline holds"),
        (len(judge({"a.py": 4}, {"a.py": 3})), 1, "a new literal fails"),
        (len(judge({"b.py": 1}, {})), 1, "a file that had none may not gain one"),
        (len(judge({"a.py": 2}, {"a.py": 3})), 1, "a fall not recorded fails"),
        (len(judge({}, {"a.py": 3})), 1, "a file brought to zero is taken out of the baseline"),
    ]
    bad = 0
    for got, want, what in cases:
        if got != want:
            bad += 1
            print(f"  self-test FAIL: {what}: got {got!r}")
    print(f"G136 self-test: {len(cases) - bad} of {len(cases)} as intended")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main())
