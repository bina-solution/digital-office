"""said — what an app's server says in Hebrew, in English, for an office whose language is English (DGO-3868).

One source, vendored byte for byte beside each server that uses it (theme-token-lint.py, VENDORED_COPIES). The app
keeps its own table in `english.py` and passes every answer through it on the way OUT, so what the office already
keeps in Hebrew is English too; a Hebrew office never enters here.

    english = said.table(SAID)                 # SAID: [(Hebrew, English)], `{}` = any words, in the same order
    english("נחסם 93.184.216.4")                    # → "Blocked 93.184.216.4"; a sentence the table does not know stays as it is
    said.walk(answer, english, raw=("stdout",))  # a JSON answer, the values under `raw` keys untouched
    said.unknown(files, SAID, own=("fn",))     # the Hebrew of these sources the table lacks — what an app's test asks

A sentence is matched WHOLE, so a person's own words — a note, a name — stay as they were written.
"""
from __future__ import annotations

import ast
import json
import os
import re
from functools import lru_cache

HEBREW = re.compile(r"[֐-׿]")
QUOTES = ("«", "»", "„", "”", "“")
_FLAG = re.compile("^([\U0001F1E6-\U0001F1FF]+ ?)(.+)$", re.S)


def office_language(registry: str) -> str:
    """The office's declared language, from the compiled locale artifact (reconcile.py `language_artifact`); «he» when
    there is none, or it names a language other than the two."""
    try:
        with open(os.path.join(registry, "locale.json"), encoding="utf-8") as f:
            code = str((json.load(f) or {}).get("active") or "").strip().lower()
    except (OSError, ValueError, AttributeError):
        return "he"
    return code if code in ("he", "en") else "he"


def table(said: list, places: dict | None = None):
    """`english(text)` over one table. `places`: Hebrew → English names known only by the flag before them, so that
    «ירדן» alone stays a person's name."""
    exact = {he: en for he, en in said if "{}" not in he}
    # a sentence that begins with any words is asked last, so «{}: {}…» never takes one that has its own line; each
    # form's own words are asked before its pattern, so a text that is not it costs no pattern (a page of N rows)
    forms = [(he.split("{}"), re.compile("(.*?)".join(re.escape(x) for x in he.split("{}")), re.S), en.split("{}"))
             for he, en in sorted(said, key=lambda p: (p[0].startswith("{}"), -len(p[0].replace("{}", "")))) if "{}" in he]
    places = places or {}

    @lru_cache(maxsize=8192)
    def english(text: str) -> str:
        if not HEBREW.search(text):
            return text
        if text in exact:
            return exact[text]
        for own, form, en in forms:
            if not (text.startswith(own[0]) and text.endswith(own[-1]) and all(x in text for x in own)):
                continue
            m = form.fullmatch(text)
            if m:
                out = en[0]
                for i, (words, rest) in enumerate(zip(m.groups(), en[1:])):
                    # what stands in quotes is a name a person gave, though it may be a word of the table
                    out += (words if own[i][-1:] in QUOTES and own[i + 1][:1] in QUOTES else english(words)) + rest
                if HEBREW.search(out) and " · " in text:   # a line of parts, taken by the form of its last one
                    parts = " · ".join(english(x) for x in text.split(" · "))
                    if len(HEBREW.findall(parts)) < len(HEBREW.findall(out)):
                        return parts
                return out
        flagged = _FLAG.match(text)
        if flagged:
            place = " — ".join(places.get(x) or x for x in flagged.group(2).split(" — "))
            if not HEBREW.search(place):
                return flagged.group(1) + place
        for mark in ("\n", " · ", "; "):         # a message of lines; a line of parts (a place, a list of faults)
            if mark in text:
                return mark.join(english(x) for x in text.split(mark))
        at = text.find(". ") if text.count(". ") < 8 else -1    # a refusal and what to do about it: both known, or neither
        while at > 0:
            first, rest = english(text[:at]), english(text[at + 2:])
            if HEBREW.search(first):             # …its own line may end with the point
                first = english(text[:at + 1])[:-1]
            if not HEBREW.search(first + rest):
                return first + ". " + rest
            at = text.find(". ", at + 2)
        if "/" in text:                          # a list of countries, never a path that only looks like one
            parts = [english(x) for x in text.split("/")]
            if all(HEBREW.search(x) for x in text.split("/")) and not any(HEBREW.search(x) for x in parts):
                return "/".join(parts)
        return text

    return english


def walk(v, english, raw: tuple = ()):
    """A JSON answer with every string through `english`; keys, numbers and the shape as they were."""
    if isinstance(v, str):
        return english(v)
    if isinstance(v, dict):
        return {k: x if k in raw else walk(x, english, raw) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [walk(x, english, raw) for x in v]
    return v


def sentences(path: str):
    """(function, line, words) of every Hebrew literal of a Python source that is not a docstring."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr)}

    def go(node, fn):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn = node.name
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs \
                and HEBREW.search(node.value):
            yield fn, node.lineno, node.value
        for child in ast.iter_child_nodes(node):
            yield from go(child, fn)
    yield from go(tree, "")


def unknown(paths: list, said: list, own: tuple = ()) -> tuple:
    """(how many Hebrew sentences the sources hold, [«file:line words»] the table does not know). `own`: functions whose
    Hebrew has an English twin beside it, or is no sentence."""
    known = "\n".join(re.sub(r"\{\w*\}", "\0", he) for he, _ in said)
    seen, missing = 0, []
    for path in paths:
        for fn, line, words in sentences(path):
            if fn in own or "֐" in words:        # …or a pattern that finds Hebrew, which nobody reads
                continue
            for part in (x.strip(" \t·") for x in re.split(r"\n| · ", words)):
                if HEBREW.search(part) and not part.startswith("#"):       # «#»: a comment of a script it writes
                    seen += 1
                    if any(x.strip() not in known for x in re.split("%[sd]", re.sub(r"\{\w*\}", "\0", part)) if HEBREW.search(x)):
                        missing.append(f"{os.path.basename(path)}:{line} «{part}»")
    return seen, missing


def broken(said: list, english) -> list:
    """The rows of a table that would not come out whole: Hebrew in the English, an uneven count of `{}`, or a sentence
    another row takes."""
    out = []
    for he, en in said:
        got = english(he.replace("{}", "X7"))
        if HEBREW.search(en) or he.count("{}") != en.count("{}") or HEBREW.search(got) or got.count("X7") != he.count("{}"):
            out.append(f"«{he}» → «{got}»")
    return out
