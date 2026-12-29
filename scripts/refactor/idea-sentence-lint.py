#!/usr/bin/env python3
"""G147 — the idea's sentence is one: every door that quotes it quotes it word for word (DGO-4475).

    python3 scripts/refactor/idea-sentence-lint.py              # exit 1 on a door that drifted, or a blind scan
    python3 scripts/refactor/idea-sentence-lint.py --self-test

context/dgo/the-idea.md says every door follows it, and gives the sentence twice: whole («In one sentence: …») and in
one short form «for a door with one line: …». Six doors quote them, in two languages. Nothing held the words: DGO-4133
(2026-12-24) changed the first line of both public READMEs, and the page's paragraph on what each door says was two
days stale before anybody read it (the daily run of 2026-12-27, cell 1.6).

What is held, from the page itself (the English) and from the docs site's Hebrew home (the Hebrew, which the page
does not carry):
- the whole sentence is in `README.md`, after «the digital office is»;
- the short form is in `scripts/release/public/README-public.md`, in `dgo`'s help text, and in the English docs home —
  in its description AND in its body, each on its own (a quote in one place never vouches for the other);
- the Hebrew short form, as the Hebrew docs home writes it in its description, is in that home's body and in
  `README.he.md`.

A quote counts where it starts at a word and goes on to a full stop, a dash, a bracket or the end — not into «, and
sells it» or a longer subject — and not inside an HTML comment. The comparison collapses runs of white space, drops
Markdown `*` and invisible direction marks, and reads «:» and «—» between two clauses as one separator (README.md writes
«securely: one», the page «securely — one»). It prints how many files and quotes it read, and a scan that finds no quote
at the source fails, so a green run is never a blind one. Found by a second reader the first version did not have: the
Hebrew home vouched for itself, either place of the English home sufficed, and a quote in a comment passed.
"""
from __future__ import annotations

import contextlib
import io
import pathlib
import re
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
PAGE = "context/dgo/the-idea.md"
HE_HOME = "docs/src/content/docs/he/index.md"
EN_HOME = "docs/src/content/docs/en/index.md"
# (file, part): part is "file" (all of it), "front" (the front matter) or "body" (after it)
WHOLE_DOORS = [("README.md", "file")]
SHORT_DOORS = [("scripts/release/public/README-public.md", "file"), ("dgo", "file"), (EN_HOME, "front"), (EN_HOME, "body")]
HE_DOORS = [(HE_HOME, "body"), ("README.he.md", "file")]
INVISIBLE = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff"), None)


def norm(s: str) -> str:
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S).translate(INVISIBLE).replace("*", "")
    s = re.sub(r"\s*(?::|—)\s+", " | ", s)          # «securely: one» and «securely — one» are one separator
    return re.sub(r"\s+", " ", s).strip()


def split_front(raw: str) -> tuple[str, str]:
    m = re.match(r"---\n(.*?)\n---\n?(.*)\Z", raw, re.S)
    return (m.group(1), m.group(2)) if m else ("", raw)


def read(root: pathlib.Path, rel: str, part: str = "file") -> str | None:
    try:
        raw = (root / rel).read_text(encoding="utf-8")
    except OSError:
        return None
    front, body = split_front(raw)
    return norm({"file": raw, "front": front, "body": body}[part])


def holds(text: str, quote: str, lead: str = "") -> bool:
    """The quote starts at a word (after `lead`, when there is one) and is not run on into more words."""
    pat = (re.escape(lead) if lead else r"(?<!\w)") + re.escape(quote) + r"(?![\w,])"
    return re.search(pat, text, re.I) is not None


def check(root: pathlib.Path) -> tuple[list[str], int, int]:
    """(problems, files read, quotes looked for)"""
    bad: list[str] = []
    seen: set[str] = set()
    looked = 0
    page = read(root, PAGE)
    if page is None:
        return [f"{PAGE}: cannot be read — the source of the sentence"], 0, 0
    seen.add(PAGE)
    # `norm` read the page's «:» as a separator, so the patterns say « | » where the page has a colon
    whole = re.search(r"In one sentence \| the digital office is ([^.]+)\.", page)
    short = re.search(r"for a door with one line \| «([^»]+)»", page)
    try:                                              # the Hebrew home's front matter, as written (not normalised)
        front, _ = split_front((root / HE_HOME).read_text(encoding="utf-8"))
        he = re.search(r"^description:[^\n]*?(מערכת הפעלה אחת[^.\n]*)", front, re.M)
    except OSError:
        he = None
    if not (whole and short):
        bad.append(f"{PAGE}: the whole sentence or its short form was not found — the page changed its shape, so this gate "
                   "reads nothing (change it with the page)")
    if not he:
        bad.append(f"{HE_HOME}: no `description:` with «מערכת הפעלה אחת…» to take the Hebrew short form from")
    wanted = [(WHOLE_DOORS, whole.group(1) if whole else None, "the whole sentence", "digital office is "),
              (SHORT_DOORS, short.group(1) if short else None, "the short form", ""),
              (HE_DOORS, he.group(1) if he else None, "the Hebrew short form", "")]
    for doors, quote, what, lead in wanted:
        if not quote:
            continue
        quote = norm(quote)
        for rel, part in doors:
            text = read(root, rel, part)
            looked += 1
            if text is None:
                bad.append(f"{rel}: cannot be read ({what})")
                continue
            seen.add(rel)
            if not holds(text, quote, lead):
                where = "" if part == "file" else f" ({'description' if part == 'front' else 'body'})"
                bad.append(f"{rel}{where}: does not carry {what} word for word: «{quote[:90]}…»")
    return bad, len(seen), looked


def main(root: pathlib.Path) -> int:
    bad, read_n, looked = check(root)
    if not looked:
        print("idea-sentence-lint — G147 FAIL: no quote was looked for — the scan is blind, not green")
        for b in bad:
            print("  " + b)
        return 1
    if bad:
        print(f"idea-sentence-lint — G147 FAIL: {len(bad)} place(s) of {looked} do not quote the idea word for word "
              f"({read_n} files read):")
        for b in bad:
            print("  " + b)
        print("  The idea page changes first and every door after it (context/dgo/the-idea.md); or the page follows a door "
              "the owner changed — one way or the other, one sentence.")
        return 1
    print(f"idea-sentence-lint — G147 PASS: {looked} quotes in {read_n} files, all word for word")
    return 0


def self_test() -> int:
    """Drift each door in turn — a word, an extension, a quote moved into a comment, one place of a two-place door — and
    see each named; break the page's anchors and see the gate refuse to be green; read the exit code, not only check()."""
    fails: list[str] = []
    files = {PAGE, *(r for r, _ in WHOLE_DOORS + SHORT_DOORS + HE_DOORS)}
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)

        def fresh() -> None:
            for rel in files:
                (t / rel).parent.mkdir(parents=True, exist_ok=True)
                (t / rel).write_text((ROOT / rel).read_text(encoding="utf-8"), encoding="utf-8")

        def edit(rel: str, old: str, new: str, part: str = "file") -> None:
            raw = (t / rel).read_text(encoding="utf-8")
            front, body = split_front(raw)
            if part == "body":
                if old not in body:
                    fails.append(f"self-test cannot find «{old[:40]}» in the body of {rel}")
                raw = raw[: len(raw) - len(body)] + body.replace(old, new)
            else:
                if old not in raw:
                    fails.append(f"self-test cannot find «{old[:40]}» in {rel}")
                raw = raw.replace(old, new)
            (t / rel).write_text(raw, encoding="utf-8")

        def named(label: str, rel: str, part_word: str = "") -> None:
            got = check(t)[0]
            if not any(rel in g and part_word in g for g in got):
                fails.append(f"{label}: not named (got {got[:2]})")
            fresh()

        fresh()
        if check(t)[0]:
            fails.append("the copy of the tree is not green: " + "; ".join(check(t)[0])[:240])
        edit("scripts/release/public/README-public.md", "on the computers you own or rent", "on the computers you rent")
        named("a word changed in README-public", "README-public.md")
        edit("dgo", "on the computers you own or rent", "on the computers you rent")
        named("a word changed in dgo's help", "dgo:")
        edit("README.md", "keeps every secret organised", "keeps every secret organised, and sells it")
        named("README.md's sentence run on", "README.md")
        edit("README.md", "The digital office is a place where", "DGO is a tool where an agent can do all of a business's work, alone "
             "and securely — it is a place where")
        named("README.md's subject changed", "README.md")
        edit("README.he.md", "מערכת הפעלה אחת לאנשים ולסוכנים", "מערכת הפעלה אחת לאנשים")
        named("a Hebrew word dropped in README.he.md", "README.he.md")
        edit(EN_HOME, "is one operating system for people and agents", "is a thing for people and agents", "body")
        named("the English home's body drifted (description intact)", EN_HOME, "body")
        edit(EN_HOME, "one operating system for people and agents, built so an agent can do a business's work alone and "
             "securely, on the computers you own or rent.", "one operating system for people and agents.")
        named("the English home's description drifted (body intact)", EN_HOME, "description")
        edit(HE_HOME, "בצורה מאובטחת", "בצורה כלשהי", "body")
        named("the Hebrew home's body drifted (description intact)", HE_HOME, "body")
        p = t / "scripts/release/public/README-public.md"
        raw = p.read_text(encoding="utf-8")
        quote = re.search(r"one operating system for people and agents.{0,200}?you own or rent", raw, re.S).group(0)
        p.write_text(raw.replace(quote, "a nice thing") + f"\n<!-- {quote} -->\n", encoding="utf-8")
        named("the sentence only inside an HTML comment", "README-public.md")
        edit(PAGE, "for a door with one line:", "for a one-line door:")
        if not any("changed its shape" in g for g in check(t)[0]):
            fails.append("a page that lost its short form was read as green")
        fresh()
        edit(HE_HOME, "description: הלשכה הדיגיטלית (DGO) — מערכת הפעלה אחת", "description: הלשכה הדיגיטלית (DGO) — משהו", "file")
        if not any("no `description:`" in g for g in check(t)[0]):
            fails.append("a Hebrew home without its description was read as green")
        fresh()
        edit("README.md", "keeps every secret organised", "keeps every secret organised, and sells it")
        with contextlib.redirect_stdout(io.StringIO()):          # main() prints its failure; the test reads its exit code
            rc = main(t)
        if rc != 1:
            fails.append("main() did not exit 1 on a drifted door")
    with tempfile.TemporaryDirectory() as empty:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(pathlib.Path(empty))
        if rc != 1:
            fails.append("main() did not exit 1 on a tree with no page")
    for f in fails:
        print("SELF-TEST FAIL", f)
    if not fails:
        print("idea-sentence-lint --self-test: a word, a run-on, a changed subject, one place of a two-place door and a quote in a "
              "comment are each named; a page that changed shape is not green; the exit code is 1")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(ROOT))
