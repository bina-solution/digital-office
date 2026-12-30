#!/usr/bin/env python3
"""Every notice follow.sh can post has a Hebrew body (DGO-4762): the sentences are read out of follow.sh itself."""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import follow_he  # noqa: E402

CALL = re.compile(r'(?:^|[ {|])(?:tell|tell_svc|post_notice (?:info|warning|error|"\$\{level\}")) (?=")', re.M)


def closing(s, i, close):
    """The index after the `close` that ends the expansion opened before i, over nested expansions and quotes."""
    while s[i] != close:
        if s.startswith("$'", i):
            i = s.index("'", i + 2) + 1
        elif s.startswith("${", i):
            i = closing(s, i + 2, "}")
        elif s.startswith("$(", i):
            i = closing(s, i + 2, ")")
        elif s[i] == "(" and close == ")":
            i = closing(s, i + 1, ")")
        elif s[i] == "'" and close == ")":
            i = s.index("'", i + 1) + 1
        elif s[i] == "\\":
            i += 2
        else:
            i += 1
    return i + 1


def quoted(s, i):
    """The double-quoted word at i → (its text with every expansion as one of its readings, the index after it)."""
    out, i = [""], i + 1
    while s[i] != '"':
        if s.startswith("${", i):
            end = closing(s, i + 2, "}")
            m = re.fullmatch(r"\w+:\+(.*)", s[i + 2:end - 1], re.S)
            reads = [""] + quoted('"' + m[1] + '"', 0)[0] if m else ["7"]
        elif s.startswith("$(", i):
            end = closing(s, i + 2, ")")
            said = re.findall(r"(?:echo|printf) ('[^']*'|\"[^\"]*\")", s[i:end]) if "||" in s[i:end] else []
            reads = [r for w in said for r in quoted('"' + w[1:-1] + '"', 0)[0]] or ["7"]
            if "] || printf" in s[i:end]:
                reads.append("")
            if "date -u" in s[i:end]:
                reads = ["7"]
        elif re.match(r"\$\w", s[i:]):
            end, reads = i + 2, ["7"]
        elif s[i] == "\\":
            end, reads = i + 2, [s[i + 1]]
        else:
            end, reads = i + 1, [s[i]]
        out, i = [o + r for o in out for r in reads], end
    return out, i + 1


def bodies(source):
    code = "\n".join("" if ln.lstrip().startswith("#") else ln for ln in source.split("\n"))
    for m in CALL.finditer(code):
        _, i = quoted(code, m.end())
        while code[i] in " \\\n":
            i += 1
        for body in quoted(code, i)[0]:
            if re.search(r"[A-Za-z]{3}", body):          # «$2» and a commit's subject: nothing of ours to translate
                yield code.count("\n", 0, m.start()) + 1, body


class FollowHebrew(unittest.TestCase):
    def test_every_sentence_has_its_hebrew(self):
        found = list(bodies((HERE / "follow.sh").read_text(encoding="utf-8")))
        self.assertGreater(len({line for line, _ in found}), 38, "the reader lost follow.sh's calls")
        missing = [f"follow.sh:{line}: {b}" for line, b in found if not re.search("[א-ת]", follow_he.hebrew(b).replace("עדכן הכל", ""))]
        self.assertEqual(missing, [])
        for line, b in found:
            self.assertNotRegex(follow_he.hebrew(b), r"None|\\\d|\b(the|was|nothing|session)\b", f"follow.sh:{line}")

    def test_the_two_read_on_the_live_screen(self):          # vps1's alerts, the crawl of 2026-12-29
        n = follow_he.notice({"title": "לא ניתן לעדכן: התנגשות במיזוג — vps1",
                              "body": "Merging dgo-stable e386e874b into vps1-dgo conflicts in a/b.py c.js — aborted; vps1-dgo is "
                                      "unchanged. A session must merge it by hand."})
        self.assertEqual(n["body"], "במיזוג של dgo-stable e386e874b לתוך vps1-dgo יש התנגשות בקבצים: a/b.py c.js. "
                                    "המיזוג בוטל, ו-vps1-dgo לא השתנה. סשן צריך למזג ידנית.")
        self.assertTrue(n["body_en"].startswith("Merging dgo-stable"))

    def test_a_twin_given_is_kept_and_an_unknown_body_stays(self):
        n = follow_he.notice({"title": "המשרד מעודכן שוב — x", "body": "back to normal: took", "body_en": "mine"})
        self.assertEqual((n["title"], n["body"], n["body_en"]), ("הלשכה שוב מעודכנת — x", "חזר לתקינות: took", "mine"))
        self.assertEqual(follow_he.notice({"title": "t", "body": "mail: a fix"}), {"title": "t", "body": "mail: a fix"})


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):          # a failure prints Hebrew: a Windows console would die on it (G10)
        stream.reconfigure(encoding="utf-8")
    unittest.main()
