#!/usr/bin/env python3
"""screen-language-lint (G149) — a screen's Hebrew that no English stands beside only goes down, file by file.

    python3 scripts/refactor/screen-language-lint.py                     # the gate
    python3 scripts/refactor/screen-language-lint.py --list FILE …       # each line it counts
    python3 scripts/refactor/screen-language-lint.py --update-baseline   # record lower counts

WHY. The owner, msg 4658 (DGO-3313): an American client's screens showed Hebrew. An app was translated, and the next
sentence written into it was Hebrew alone again: nothing counted it. `lang-coverage.py` answers «did I miss one?» for
the file a person names; this holds every screen file to the number it has.

WHAT IT COUNTS: a string (or the text of an HTML page) with a Hebrew letter and no English of its own —
  · not inside a call of a language function (CALLS below: `L(he, en)` and the names files give it);
  · not one of a pair: `["עברית", "English"]`, `{ he: "…", en: "…" }`, an element or tag with its English attribute;
  · not a comment, a regex, or a line marked `@i18n-ok` (on it, or on the line above): a value the code compares.
A new file starts at 0. The baseline is `screen-language-baseline.json`, and it is only ever lowered.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
BASELINE = pathlib.Path(__file__).with_name("screen-language-baseline.json")
HEB = re.compile(r"[\u0590-\u05FF]")
#: the language functions, by the names the files give them
CALLS = {"L", "Lx", "t", "tt", "tr", "say", "T", "W", "w", "LL", "loc", "bi", "__dgoSay"}
SUFFIXES = (".js", ".mjs", ".html")
#: what no person reads as a screen: tests, QA, build output, somebody else's code
SKIP = re.compile(r"(^|/)(test[^/]*|tests|qa|vendor|node_modules|dist|build|fixtures|legacy|attic|plugins|tools|sim|patches|revo-grid)/"
                  r"|(^|/)test[_-]|\.test\.|\.min\.js$|/lib/client\.js$")
PAIR = re.compile(r"\s*,\s*([\"'`])((?:\\.|(?!\1).)*)\1", re.S)
OK = re.compile(r"@?i18n-ok|@lang-ok")


def strings(text: str):
    """(position, end, words, covered) of every string literal of a script, comments and regexes left out."""
    out, i, n = [], 0, len(text)
    calls: list[bool] = []           # one entry per open bracket: is it a language call's (or inside one)?
    templates: list[int] = []        # the bracket depth at which each open `${` was entered
    prev, word = "", ""              # the last sign that is not a space, and the name just before a bracket

    def literal(start: int, quote: str, at: int) -> int:
        j = at
        while j < n:
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == quote:
                break
            if quote == "`" and text.startswith("${", j):
                break
            j += 1
        out.append((start, j, text[at:j], bool(calls and calls[-1])))
        return j

    while i < n:
        c = text[i]
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "/" and (prev in "" or prev in "=(,:[!&|?{};>" or word in ("return", "typeof")):
            j, cls = i + 1, False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    cls = True
                elif text[j] == "]":
                    cls = False
                elif text[j] == "/" and not cls:
                    break
                j += 1
            i, prev, word = j + 1, "/", ""
            continue
        if c in "\"'`" or (c == "}" and templates and templates[-1] == len(calls)):
            if c == "}":
                templates.pop()
                c = "`"
            j = literal(i, c, i + 1)
            if j < n and c == "`" and text[j] == "$":
                templates.append(len(calls))
                i, prev, word = j + 2, "{", ""
            else:
                i, prev, word = j + 1, '"', ""
            continue
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            word, prev, i = text[i:j], "a", j
            continue
        if c in "([{":
            calls.append(bool(calls and calls[-1]) or (c == "(" and word in CALLS))
        elif c in ")]}" and calls:
            calls.pop()
        if not c.isspace():
            prev, word = c, ""
        i += 1
    return out


def lone_strings(text: str, base: int = 0):
    """Positions of the Hebrew strings of a script with no English beside them."""
    found = []
    all_ = strings(text)
    for start, end, words, covered in all_:
        m = HEB.search(words)
        if not m or covered:
            continue
        nxt = PAIR.match(text, end + 1)
        if nxt and nxt.group(2) and not HEB.search(nxt.group(2)):
            continue                                    # ["עברית", "English"]
        if re.search(r"\b(?:he|label_he|name_he|title_he)[\"']?\s*:\s*$", text[max(0, start - 14):start]):
            continue                                    # { he: "…", en: "…" }
        found.append(base + start + 1 + m.start())
    return found


def lone_html(text: str):
    """The same for a page: its scripts by the rule above, and its own text and attributes."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))
    found = []
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", text, re.S | re.I):
        found += lone_strings(m.group(1), m.start(1))
    page = re.sub(r"<!--.*?-->|<script\b.*?</script>|<style\b.*?</style>", blank, text, flags=re.S | re.I)
    # an element that carries its English is covered with everything in it
    for m in list(re.finditer(r"<([a-zA-Z][\w-]*)\b[^>]*\bdata-(?:lang-)?en\s*=[^>]*>", page)):
        close = page.find("</" + m.group(1), m.end())
        stop = close if close >= 0 and not m.group(0).endswith("/>") else m.end()
        page = page[:m.start()] + re.sub(r"[^\n]", " ", page[m.start():stop]) + page[stop:]
    # a tag whose attributes have their English twins (data-title-en, data-label-en …)
    page = re.sub(r"<[^>]*\bdata-(?:lang-)?[a-z-]+-en\s*=[^>]*>", blank, page)
    at = 0
    for line in page.split("\n"):
        m = HEB.search(line)
        if m:
            found.append(at + m.start())
        at += len(line) + 1
    return found


def count(path: pathlib.Path):
    """[(line number, the line)] — one per line."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not HEB.search(text):
        return []
    lines = text.split("\n")
    hits = sorted({text.count("\n", 0, p) for p in (lone_html(text) if path.suffix == ".html" else lone_strings(text))})
    return [(i + 1, lines[i].strip()) for i in hits
            if not OK.search(lines[i]) and not (i and OK.search(lines[i - 1]))]


def files():
    out = subprocess.run(["git", "ls-files", "-z", "--", "apps", "platform-base"], cwd=ROOT, capture_output=True, check=True).stdout
    return sorted(f for f in out.decode("utf-8").split("\0") if f.endswith(SUFFIXES) and not SKIP.search(f) and (ROOT / f).is_file())


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if args[:1] == ["--list"]:
        for f in args[1:]:
            for ln, line in count(pathlib.Path(f)):
                print(f"{f}:{ln}  {line[:160]}")
        return 0
    read = files()
    if len(read) < 100:
        print(f"screen-language-lint — G149 FAIL: only {len(read)} screen file(s) read: the scan itself is broken")
        return 1
    now = {f: n for f in read if (n := len(count(ROOT / f)))}
    base = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    if "--update-baseline" in args:
        # only ever lowered: a file that rose keeps its old number, and the gate goes on failing it
        new = {f: min(n, base.get(f, n if not base else 0)) for f, n in now.items()}
        BASELINE.write_text(json.dumps({f: n for f, n in sorted(new.items()) if n}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        base = {f: n for f, n in new.items() if n}
    rose = [(f, base.get(f, 0), n) for f, n in now.items() if n > base.get(f, 0)]
    for f, was, n in rose:
        print(f"FAIL G149 {f}: {was} -> {n} line(s) of Hebrew with no English beside them")
        for ln, line in count(ROOT / f)[:6]:
            print(f"        :{ln}  {line[:130]}")
    if rose:
        print("  Say both: L(he, en) (context/dgo/platform-language.md); a value the code compares is marked /* @i18n-ok */."
              "\n  Every line counted: python3 scripts/refactor/screen-language-lint.py --list <file>")
    fell = sum(1 for f, n in base.items() if now.get(f, 0) < n)
    print(f"screen-language-lint — G149: {len(read)} screen files read · {sum(now.values())} line(s) in {len(now)} file(s), "
          f"{sum(base.values())} recorded" + (f" · {fell} file(s) fell: --update-baseline records it" if fell else ""))
    return 1 if rose else 0


if __name__ == "__main__":
    sys.exit(main())
