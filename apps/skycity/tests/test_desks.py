"""What lies on a desk is what the conversation did: its tasks, the talk, the steps, the pictures. Never a command, never a word that only looks like a task."""
import re
import sys
import time
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from desk import Desks  # noqa: E402

SRC = (APP / "app.py").read_text(encoding="utf-8")
NS: dict = {"re": re, "READS": {"Read", "Grep"}}
exec(compile(SRC[SRC.index("ASKED = "):SRC.index("class World:")], "app.py", "exec"), NS)


def bash(seq, command, words=""):
    return {"seq": seq, "type": "tool.call", "name": "Bash", "args": {"command": command, "description": words}}


def says(seq, text, kind="assistant"):
    return {"seq": seq, "type": kind, "text": text}


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        self.d = Desks(NS["line"], NS["asked"], NS["doing"])

    def desk(self, *events, sid="a"):
        self.d.read(sid, list(events))
        return self.d.of[sid]["last"]

    def test_his_tasks_are_what_he_moves_and_speaks_of(self):
        got = self.desk(says(1, "UTF-8 and SHA-256 and GPT-5 again: UTF-8, SHA-256"), bash(2, "./dgo project-pln tasks start DGO-4662", "מתחיל"), says(3, "עובד על DGO-4662"),
                        says(4, "ראיתי גם את DGO-1 פעם אחת"), says(5, "ואת MEET-106", "user"), bash(6, "git log --grep DGO-77; git show DGO-77"), says(7, "DGO-77 סגור"))
        self.assertEqual([k for k, _ in got["tasks"]], ["DGO-4662", "DGO-77"], "in the order he came to them, and one mention is a mention")

    def test_a_task_has_its_name_from_the_tool_that_printed_it(self):
        self.desk({"seq": 1, "type": "tool.result", "text": "DGO-9  השולחן של כל עזריה\n  state: x\nDGO-8 → בתהליך\n  DGO-8  בתהליך  https://c/x\n  commented on DGO-8"}, sid="b")
        got = self.desk(bash(1, "x tasks comment DGO-9 --comment y"), bash(2, "x tasks done DGO-8"))
        self.assertEqual(got["tasks"], [["DGO-9", "השולחן של כל עזריה"], ["DGO-8", ""]])

    def test_a_file_he_writes_is_not_what_he_is_at(self):
        got = self.desk(bash(1, "cat > t.py <<'E'\ntasks start DGO-9\ntasks done DGO-9\nE\n./dgo project-pln tasks start DGO-4662"), says(2, "DGO-4662"))
        self.assertEqual([k for k, _ in got["tasks"]], ["DGO-4662"])

    def test_a_long_run_of_letters_does_not_hold_the_server(self):
        t = time.monotonic()
        for junk in ("a" * 20000, "a.-" * 7000, "<<a " * 5000, "\n" * 20000, "<<E\n" * 5000, "DGO-" * 5000, "tasks " * 3300):
            self.desk(bash(1 + len(self.d.of), junk), says(90, junk), {"seq": 91, "type": "tool.result", "text": junk}, sid=junk[:9])
        self.assertLess(time.monotonic() - t, 4)

    def test_what_was_done_while_nobody_looked_is_known_to_be_missing(self):
        self.assertTrue(self.d.missed("a", {"events": [says(5, "x")]}))
        self.desk(says(5, "x"))
        self.assertEqual([self.d.missed("a", {"events": [says(i, "x") for i in r]}) for r in (range(3, 8), range(6, 9), range(7, 9), ())], [False, False, True, False])

    def test_a_task_he_left_leaves_the_desk(self):
        self.desk(bash(1, "tasks start DGO-1"))
        got = self.desk(*[says(i, f"DGO-{2 + i % 4}") for i in range(2, 310)])
        self.assertEqual({k for k, _ in got["tasks"]}, {"DGO-2", "DGO-3", "DGO-4", "DGO-5"})

    def test_a_command_is_never_told(self):
        got = self.desk(bash(1, "curl -H 'token: hunter2' https://x/y"), bash(2, "cp /home/me/secret-place/shot-1.jpg /tmp/a.mp4 && rm b.ogg", "מעתיק"))
        self.assertEqual((got["steps"], got["media"]), (["מעתיק"], [["picture", "shot-1.jpg"], ["film", "a.mp4"], ["sound", "b.ogg"]]))
        self.assertNotRegex(str(got), "hunter2|secret-place|curl")

    def test_a_picture_he_looked_at_is_known_by_its_step(self):
        read = {"seq": 1, "type": "tool.call", "id": "toolu_1", "name": "Read", "args": {"file_path": "/tmp/a/shot-1.jpg"}}
        got = self.desk(read, bash(2, "cp /tmp/a/shot-1.jpg /tmp/b/new.png"))
        self.assertEqual(got["media"], [["picture", "shot-1.jpg", "toolu_1"], ["picture", "new.png"]], "named again in a command, it is still the one he looked at")
        self.assertEqual(self.desk({**read, "seq": 3, "id": "toolu_2"})["media"][-1], ["picture", "shot-1.jpg", "toolu_2"], "looked at again, it is the newest")
        self.assertEqual([self.d.holds(*x) for x in (("a", "toolu_2"), ("a", "toolu_1"), ("b", "toolu_2"), ("a", ""), ("a", "shot-1.jpg"))], ["picture", "", "", "", ""])
        self.assertNotIn("/tmp", str(got))
        got = self.desk({"seq": 4, "type": "tool.call", "id": "toolu_4", "name": "Read", "args": {"file_path": "/x/my-new.png", "why": "beside new.png"}}, {"seq": 5, "type": "tool.call", "id": "toolu_5", "name": "Read", "args": {"file_path": "/x/a b.png"}},
                        {"seq": 6, "type": "tool.call", "id": "toolu_6", "name": "Read", "args": {"file_path": "/x/a.png.txt"}})
        self.assertEqual(got["media"], [["picture", "shot-1.jpg", "toolu_2"], ["picture", "new.png"], ["picture", "my-new.png", "toolu_4"], ["picture", "a b.png", "toolu_5"], ["picture", "a.png"]], "each by its own name, whole")

    def test_the_talk_goes_by(self):
        got = self.desk(says(1, "TG: ED 12:13 UTC msg 9030 תבנה לי יישום חדש", "user"), says(2, "You are lane-1 of the desk", "user"), says(3, "מתחיל לבנות"), *[says(i, f"צעד {i}") for i in (4, 5, 6)])
        self.assertEqual(got["log"], [["him", "מתחיל לבנות"], ["him", "צעד 4"], ["him", "צעד 5"], ["him", "צעד 6"]])
        self.assertEqual(self.desk(says(7, "ומה עם זה?", "user"))["log"][-1], ["you", "ומה עם זה?"])

    def test_words_that_grow_are_one_saying(self):
        self.desk(says(1, "אני בודק"))
        self.assertEqual(self.desk(says(1, "אני בודק את השולחן"), says(2, "אני בודק את השולחן, והוא עומד"))["log"], [["him", "אני בודק את השולחן, והוא עומד"]])

    def test_a_page_is_told_what_changed(self):
        self.desk(says(1, "שלום")), self.desk(says(1, "היי"), sid="b")
        first = self.d.told("")
        self.assertEqual(set(first["desks"]), {"a", "b"})
        self.assertEqual(self.d.told(str(first["desk_rev"]))["desks"], {})
        self.desk(says(1, "שלום"))                          # read again, and nothing is new
        self.assertEqual(self.d.told(str(first["desk_rev"]))["desks"], {})
        self.desk(says(2, "עוד"))
        self.assertEqual(set(self.d.told(str(first["desk_rev"]))["desks"]), {"a"})
        self.assertEqual(set(self.d.told("999999999999")["desks"]), {"a", "b"}, "a page that is ahead of this server is told all")
        self.assertEqual(set(self.d.told("x'")["desks"]), {"a", "b"})
        self.d.keep({"b"})
        self.assertEqual(set(self.d.told("")["desks"]), {"b"})


if __name__ == "__main__":
    unittest.main()
