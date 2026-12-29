"""test_flow_event.py — a write of the `tasks` verb becomes one flow.v1 event for `dgo:flow:project-pln` (no network).

    python3 apps/project-pln/test_flow_event.py

Why: tasks were on «כל מקביל» only as a picture rebuilt from Plane, and on no stream (DGO-1885). What is asked: each
write is one instant named by its ref (a cancel by the state the applier logged) — never a bar (an item lives for
days and its ref is reused); a move (start, done) is not told here: spans.py tells every move, the board's own; a new item is named by the ref the applier made and its name, in every form tasks.py takes
it (a word, --project, --name, several words); a comment's words never travel; `item new` is `new`; a read, an
unknown verb or a write with no ref tells nothing; the link is the console's /go/<ref>; what is printed is four
LF-only lines the hook reads, and nothing for a write that is not told.
"""
import importlib.util
import io
import json
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("flow_event_under_test", os.path.join(HERE, "flow_event.py"))
fe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fe)
MADE = "[project-pln] DGO-1900 created\n  DGO-1900  מלאי  https://x/DGO-1900\n"


class Event(unittest.TestCase):
    def test_a_move_is_told_by_spans_py_not_here(self):
        for args in (["start", "DGO-12"], ["done", "DGO-12", "--comment", "closed"], ["done", "dgo-7"]):
            self.assertIsNone(fe.event(args, "[project-pln] DGO-12 → בתהליך (started)"), args)

    def test_rm_is_told_here_named_by_the_logged_state(self):
        typ, title, data, link = fe.event(["rm", "DGO-12", "--comment", "why"],
                                          "[project-pln] DGO-12 → בוטל (cancelled), with the reason", "https://console.example", "azaria")
        self.assertEqual((typ, title), ("task.cancelled", "DGO-12 → בוטל"))
        self.assertEqual(data, {"ref": "DGO-12", "verb": "rm", "by": "azaria"})
        self.assertEqual(link, "https://console.example/go/DGO-12")
        self.assertEqual(fe.event(["rm", "DGO-7", "--comment", "x"], "")[1], "DGO-7 → בוטל")   # nothing logged

    def test_new_is_named_as_tasks_py_reads_the_name(self):
        name = "«כל מקביל» לכל האפליקציות"
        for args in (["new", "DGO", name, "--priority", "high"], ["item", "new", "DGO", name],
                     ["new", "--project", "DGO", name], ["new", "DGO", "--name", name],
                     ["new", "DGO", name, "--project", "DGO"], ["new", "DGO", "«כל", "מקביל»", "לכל", "האפליקציות"],
                     ["new", "DGO", name, "--due", "2027-01-15"], ["new", "DGO", name, "--module", "דיווח"]):     # the module's name is no word of the title (DGO-3753)
            typ, title, data, _ = fe.event(args, MADE)
            self.assertEqual((typ, title, data["ref"]), ("task.created", f"נפתח DGO-1900: {name}", "DGO-1900"), args)

    def test_a_comment_tells_that_it_was_made_never_its_words(self):
        typ, title, data, _ = fe.event(["comment", "DGO-12", "סוד של הלקוח", "--as", "azaria"], "[project-pln] commented on DGO-12")
        self.assertEqual((typ, title), ("task.commented", "תגובה על DGO-12"))
        self.assertNotIn("סוד", json.dumps(data, ensure_ascii=False) + title)

    def test_reads_unknown_verbs_and_missing_refs_tell_nothing(self):
        for args in (["show", "DGO-12"], ["list", "--project", "DGO"], ["batch", "@x.jsonl"], ["start"],
                     ["start", "--comment", "x"], ["new", "DGO", "no ref made"], []):
            self.assertIsNone(fe.event(args, "nothing"), args)

    def test_no_link_without_a_console(self):
        self.assertEqual(fe.event(["take", "DGO-3"], "")[3], "")


class Main(unittest.TestCase):
    def printed(self, args, text):
        with tempfile.NamedTemporaryFile("w", suffix=".out", delete=False, encoding="utf-8") as f:
            f.write(text)
        buf = io.BytesIO()
        try:
            rc = fe.main(["--out", f.name, "--link-base", "https://c", "--as", "local", "--"] + args, out=buf)
        finally:
            os.unlink(f.name)
        self.assertEqual(rc, 0)
        return buf.getvalue()

    def test_four_lf_lines_the_hook_reads(self):
        raw = self.printed(["comment", "DGO-5", "hi"], "[project-pln] commented on DGO-5")
        self.assertNotIn(b"\r", raw)
        typ, title, data, link = raw.decode("utf-8").split("\n")[:4]
        self.assertEqual((typ, title, json.loads(data)["ref"], link),
                         ("task.commented", "תגובה על DGO-5", "DGO-5", "https://c/go/DGO-5"))

    def test_a_read_prints_nothing(self):
        self.assertEqual(self.printed(["show", "DGO-5"], "DGO-5  x"), b"")

    def test_a_missing_output_file_is_no_failure(self):
        self.assertEqual(fe.main(["--out", "/nonexistent/x", "--", "comment", "DGO-1", "hi"], out=io.BytesIO()), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
