#!/usr/bin/env python3
"""test_no_edit — what the group's bot sends is never rewritten and never taken back (DGO-3143).

The owner, msg 3844 (2026-12-09): «תבטל לגמרי את כל העניין של עריכת ההודעה בקבוצה פה … אתה עונה … ואחר כך ממשיך לשלוח
עוד הודעות שמעדכנות ומגיבות על ההודעה שלי, בלי עריכה וכל החוסר יציבות שזה מביא». Until then a «@<model>» answer was
written INTO a reply as it grew — rewritten every second (route.Words), again at its end (route.say) — and a step that
turned out narration was deleted (route.take_back). Every one of those is gone, and this test fails if one comes back:
every module of the relay (each .py beside this file that is not a test) is read for the Bot API's verbs that change a
message after it was sent, and for a bot method that would.

Two uses stay, each by name, neither a reply:
- say_group.py `--edit pinned`: the ONE pinned board of what waits on him, which he asked to be edited in place (msg 2348:
  «עדיף שתערוך את אותה הודעה ולא כל הזמן לשלוח אחת חדשה»); a message number is refused (test_say_once).
- media.py `--forward`: reading an old file, asked for by name — the copy it forwards to learn the file's id is deleted.
"""
import os
import re
import unittest
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)

HERE = os.path.dirname(os.path.abspath(__file__))
#: the Bot API's verbs that change or remove a message that was already sent
VERBS = re.compile(r"\b(editMessage(?:Text|Caption|Media|ReplyMarkup|LiveLocation)|deleteMessages?)\b")
#: a call of a bot method that would do it (route.Words / route.say / route.take_back until DGO-3143)
CALLS = re.compile(r"\.(edit|delete)\(|\"(edit|delete)\"|def (edit|delete)\(self")
ALLOWED = {("say_group.py", "editMessageText"): "the pinned board (msg 2348), `--edit pinned` only",
           ("media.py", "deleteMessage"): "the copy `--forward` makes to read an old file, asked for by name"}
ALLOWED_CALLS = {"say_group.py": "def edit(tok, …): the pinned board", "media.py": "Bot.delete: the forwarded copy"}


def modules():
    return sorted(f for f in os.listdir(HERE) if f.endswith(".py") and not f.startswith("test_"))


def code_lines(path):
    """(number, line) of every line that is code: comments and docstrings say these verbs, and may."""
    out, doc = [], None
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            s = line.strip()
            if doc:
                if doc in s:
                    doc = None
                continue
            for q in ('"""', "'''"):
                if s.startswith(q) and not (s.count(q) >= 2 and len(s) > 3):
                    doc = q
                    break
            if doc or s.startswith("#") or s.startswith(('"""', "'''")):
                continue
            out.append((n, line.split(" #", 1)[0]))
    return out


def findings(name, lines):
    found = []
    for n, line in lines:
        for m in VERBS.finditer(line):
            if (name, m.group(1)) not in ALLOWED:
                found.append("%s:%d %s" % (name, n, m.group(1)))
        if CALLS.search(line) and name not in ALLOWED_CALLS:
            found.append("%s:%d %s" % (name, n, line.strip()[:80]))
    return found


class NoEdit(unittest.TestCase):
    def test_no_module_of_the_relay_rewrites_or_deletes_a_message(self):
        names = modules()
        # what it read, not only what it found (AGENTS.md, «Tightening a contract»)
        for need in ("route.py", "commands.py", "quick.py", "relay_group.py", "say_group.py", "run.py"):
            self.assertIn(need, names)
        self.assertGreaterEqual(len(names), 14, names)      # 14 on 2026-12-10
        found = []
        for name in names:
            found += findings(name, code_lines(os.path.join(HERE, name)))
        self.assertEqual(found, [], "a message of the group rewritten or taken back (msg 3844)")

    def test_it_finds_what_the_relay_did_before(self):
        # the lines DGO-3143 removed, as they were: the scan must see each of them
        before = [(1045, '        sent = first if first and ctx.bot.edit(chat, first, RLM + text) else ctx.bot.reply(chat, msg, RLM + text)'),
                  (547, '                return http_json("%s/bot%s/editMessageText" % (BOT_API, self.token()), body, timeout=30)'),
                  (746, '    gone, delete = False, getattr(ctx.bot, "delete", None)'),
                  (560, '            got = http_json("%s/bot%s/deleteMessage" % (BOT_API, self.token()),')]
        self.assertEqual(len(findings("route.py", before)), 4)

    def test_the_two_uses_that_stay_are_where_they_are_named(self):
        for (name, verb), why in ALLOWED.items():
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                self.assertIn(verb, f.read(), "%s no longer uses %s (%s): take it off ALLOWED" % (name, verb, why))

    def test_the_bot_keeps_no_way_to_rewrite_or_take_back(self):
        import commands
        self.assertFalse(hasattr(commands.Bot, "edit"))
        self.assertFalse(hasattr(commands.Bot, "delete"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
