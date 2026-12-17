#!/usr/bin/env python3
"""test_context_index — context/dgo/README.md covers every document of its folder, once (DGO-1062).

    python3 scripts/test_context_index.py

The folder's index is how an agent finds the deeper material without reading the whole folder: a document the
index does not name is one nobody finds, and one with two rows is two answers to «where is X». So: every file and
directory directly in context/dgo or context/private/docs (but the README and dotfiles) is named in the README, as a whole name; no entry
has two index rows (a table row whose first cell names it); no row names an entry that is not there. A document
that has no place in the index does not belong in the folder — it moves to context/private/obsidian/ or is deleted (git keeps it); until it does,
it is in TO_MOVE below, a list that may only shrink (an entry there that is gone, or indexed, fails too).
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
#: the folder's two halves since the context move (DGO-2683): its README stays the index of both, by bare name
CONTEXT = ROOT / "context" / "dgo"
FOLDERS = (CONTEXT, ROOT / "context" / "private" / "docs")
#: the first cell of a table row: `name` or [name](target) — a path out of the folder (../../dgo) is not an entry
ROW = re.compile(r"^\|\s*(?:`([^`]+)`|\[([^\]]+)\]\([^)]*\))\s*\|")

#: documents found here with no place in the index, waiting to move. Empty since DGO-1062's second step: the 29 dated
#: reports, QA runs and plans it held went to legacy/ai-context-20261110/, its three working notes to
#: context/private/obsidian/Sessions/. A name added here is a document that must leave, and the list must reach empty again.
TO_MOVE = set()  # entry names, as entries() lists them


def present() -> tuple[pathlib.Path, ...]:
    """The folders that EXIST here. `context/private` is the office's own half and is never in a commit, a push or a
    clone (the owner's msg 3219, DGO-2906) — so in CI, and in any fresh clone, `context/private/docs` is simply not
    there, and iterdir() raised FileNotFoundError: the whole file failed in CI while passing on a machine that holds
    the private half (measured 2026-12-06 19:51Z, gates-hosted run 47690028985). A folder that is not here has no
    entries to index; the half that IS tracked is still checked on every machine."""
    return tuple(d for d in FOLDERS if d.is_dir())


def entries() -> list[str]:
    return sorted(p.name for d in present() for p in d.iterdir() if not p.name.startswith(".") and p.name != "README.md")


def readme() -> str:
    return (CONTEXT / "README.md").read_text(encoding="utf-8")


def rows() -> list[str]:
    out = []
    for line in readme().splitlines():
        m = ROW.match(line)
        if m:
            name = (m.group(1) or m.group(2)).strip().rstrip("/")
            if "/" not in name:                     # ../../dgo, archive/x.md: pointers past the folder's top
                out.append(name)
    return out


def named(entry: str, text: str) -> bool:
    return re.search(r"(?<![\w./-])" + re.escape(entry) + r"(?![\w-])", text) is not None


class ContextIndex(unittest.TestCase):
    def test_every_entry_is_in_the_index(self):
        text = readme()
        missing = [e for e in entries() if e not in TO_MOVE and not named(e, text)]
        self.assertEqual(missing, [], f"{len(missing)} document(s) of context/dgo and context/private/docs the README does not name")

    def test_no_entry_has_two_rows(self):
        r = rows()
        self.assertEqual(sorted({e for e in r if r.count(e) > 1}), [])

    def test_no_row_names_an_entry_that_is_not_there(self):
        # Verified where both halves are here. Rows name documents by BARE name, and a document of
        # context/private/docs is not «not there» on a clone that does not hold the private half — it is simply not
        # read here (present()). Asked there anyway, the check would fail on every clone and on CI for ever, which is
        # how the whole file failed in CI while passing on a machine holding it (2026-12-06 19:51Z, run 47690028985).
        if not (ROOT / "context" / "private" / "docs").is_dir():
            self.skipTest("context/private is not in this clone (the owner's msg 3219, DGO-2906): a row for it cannot be verified here")
        there = set(entries())
        self.assertEqual(sorted({n for n in rows() if n not in there}), [])

    def test_to_move_only_shrinks(self):
        there, text = set(entries()), readme()
        self.assertEqual(sorted(TO_MOVE - there), [], "moved: take it off TO_MOVE")
        self.assertEqual(sorted(e for e in TO_MOVE if named(e, text)), [], "indexed after all: take it off TO_MOVE")


if __name__ == "__main__":
    unittest.main(verbosity=1)
