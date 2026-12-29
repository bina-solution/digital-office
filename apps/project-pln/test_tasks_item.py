"""test_tasks_item.py — tasks.py `new`, `edit`, `rm` (DGO-1252) against a FAKE Plane (no network).

    python3 apps/project-pln/test_tasks_item.py

What is asked:
- `new DGO "name"` posts one item with the name, the description and the priority given. The words are
  escaped (a `<` in a request is text, not markup), and `item new` is the same verb.
- `edit` keeps the old description on the item, as a comment, BEFORE it replaces it (the owner's words are
  the brief); with nothing to change it refuses.
- `rm` never deletes: without a reason it refuses; with one it moves the item to the cancelled state and
  posts the reason. A project with no cancelled state changes nothing.
- A bad priority is refused before anything is sent.

Measured on the live office (2026-11-10): DGO-1733 was made, edited and cancelled the same way.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ.update(TASKS_CACHE=os.path.join(TMP, "cache.json"), PLANE_API_URL="http://127.0.0.1",
                  PLANE_LOCAL_API_TOKEN="fake", PLANE_WORKSPACE="bina")
SPEC = importlib.util.spec_from_file_location("tasks_item_mod", os.path.join(HERE, "tasks.py"))
t = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(t)

STATE = {}


def reset(cancelled=True):
    t._ISSUES.clear()
    STATE.clear()
    states = [{"id": "s_back", "group": "backlog", "name": "מלאי"}, {"id": "s_start", "group": "started", "name": "בתהליך"}]
    if cancelled:
        states.append({"id": "s_cancel", "group": "cancelled", "name": "בוטל"})
    STATE.update(calls=[], states=states,
                 issue={"id": "i12", "sequence_id": 12, "name": "t", "state": "s_back", "label_ids": [], "assignees": [],
                        "description_html": "<p>the owner's words</p>"})
    try:
        os.remove(os.environ["TASKS_CACHE"])
    except OSError:
        pass


def fake_page(self, path):
    STATE.setdefault("pages", []).append(path)
    if path.endswith("/issues/i12/comments/") and "comments" in STATE:   # the item's comments, as a test sets them
        if STATE["comments"] is None:
            sys.exit("[project-pln] GET /comments/ → HTTP 403: no")
        return list(STATE["comments"])
    if path == "/projects/":
        return [{"id": "p1", "identifier": "DGO", "name": "DGO"}]
    if path.endswith("/states/"):
        return list(STATE["states"])
    return []


def fake_call(self, method, path, body=None):
    STATE["calls"].append((method, path, body))
    if method == "POST" and path == "/projects/p1/issues/":
        return {"id": "i99", "sequence_id": 99, "name": body["name"], "state": "s_back"}
    return {}


def fake_http(method, url, body=None, headers=None, tries=6):
    if "/issues/i12/" in url and "read" in STATE:          # the item's own read, as a test sets it
        return STATE["read"]
    if "/work-items/DGO-12/" in url or "/issues/i12/" in url:
        return json.loads(json.dumps(STATE["issue"])), 200
    if "/work-items/DGO-3581/" in url:                     # Plane's own answer for an item that is not there
        return {"error": "The requested resource does not exist."}, 404
    return {"error": "n/a"}, 404


t.Plane.page = fake_page
t.Plane.call = fake_call
t.http = fake_http


def run(*argv, cancelled=True, read=None):
    reset(cancelled)
    if read is not None:
        STATE["read"] = read
    out, code = io.StringIO(), 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = t.main(list(argv)) or 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            out.write(str(e.code))
    return code, out.getvalue(), STATE["calls"]


class Item(unittest.TestCase):
    def show(self, *flags):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            t.main(["show", "DGO-12", *flags])
        return out.getvalue()

    def test_show_comments_prints_them_oldest_first_and_only_when_asked(self):
        # issues/a-work-items-comments-cannot-be-read-from-the-tasks-cli.yaml: «read the item and its comment» took
        # eight rounds; `show --comments` prints them (every page, through Plane.page), and --json carries them
        rows = [{"created_at": "2026-12-13T21:29:00Z", "actor_detail": {"display_name": "solomon"},
                 "comment_stripped": "Done and live"},
                {"created_at": "2026-12-13T21:24:00Z", "actor_detail": {"display_name": "solomon"},
                 "comment_html": "<p>Progress: a &lt;b&gt; tag<br>written</p>"}]
        reset()
        STATE["comments"] = rows
        text = self.show("--comments")
        self.assertIn("comments (2):", text)
        self.assertLess(text.index("Progress: a <b> tag"), text.index("Done and live"), "oldest first, text kept")
        self.assertIn("— 2026-12-13 21:24 UTC  solomon", text)
        reset()
        STATE["comments"] = rows
        self.assertNotIn("comments", self.show("--body"), "--body alone reads no comments (the Stop hook's call)")
        self.assertFalse([x for x in STATE["pages"] if "comments" in x])
        reset()
        STATE["comments"] = None
        self.assertIn("comments: [project-pln] GET /comments/ → HTTP 403", self.show("--comments"),
                      "a refusal is said, never «no comments»")

    def test_a_comments_time_is_said_in_utc(self):
        # DGO-3473: Plane answers in the office's zone; its first 16 characters were printed as UTC, two hours late
        self.assertEqual(t.utc_minute("2026-12-14T05:38:12.123456+02:00"), "2026-12-14 03:38 UTC")
        self.assertEqual(t.utc_minute("2026-12-13T21:29:00Z"), "2026-12-13 21:29 UTC")
        self.assertEqual(t.utc_minute("2026-12-14T05:38:12"), "2026-12-14 05:38", "no zone given: none named")
        self.assertEqual(t.utc_minute("yesterday, late in the evening"), "yesterday, late in the evening",
                         "unreadable: as given, whole, no zone named")
        self.assertEqual(t.utc_minute("0001-01-01T00:30:00+02:00"), "0001-01-01T00:30:00+02:00", "past the calendar")
        self.assertEqual(t.utc_minute(None), "")
        reset()                                          # …and through `show --comments`, as a reader sees it
        STATE["comments"] = [{"created_at": "2026-12-14T05:38:12.123456+02:00", "actor_detail": {"display_name": "s"},
                              "comment_stripped": "made at 03:38 UTC"}]
        self.assertIn("— 2026-12-14 03:38 UTC  s", self.show("--comments"))

    def test_new_posts_one_item_escaped(self):
        code, out, calls = run("new", "DGO", "a name", "--comment", "line 1 <b>\nline 2", "--priority", "high")
        self.assertEqual(code, 0, out)
        posts = [c for c in calls if c[0] == "POST" and c[1] == "/projects/p1/issues/"]
        self.assertEqual(len(posts), 1)
        body = posts[0][2]
        self.assertEqual(body["name"], "a name")
        self.assertEqual(body["priority"], "high")
        self.assertEqual(body["description_html"], "<p>line 1 &lt;b&gt;</p><p>line 2</p>")
        self.assertIn("DGO-99", out)

    def test_a_comment_is_html_that_reads_on_a_phone(self):
        """DGO-3783: `tasks comment` posted `<p>{body}</p>` — one paragraph, newlines collapsed, `**`, `- ` and `|`
        raw, a `<` read as a tag. Now the comment goes through the same builder as a description."""
        text = ("**the head** with `**not bold**`\n- one <b>\n- two\n| a | b |\n|---|---|\n| 1 | **2** |\nthe end\n|x|\n"
                "צ'ק \"x\" ``")
        code, out, calls = run("comment", "DGO-12", "--comment", text)
        self.assertEqual(code, 0, out)
        posted = [c[2]["comment_html"] for c in calls if c[0] == "POST" and c[1].endswith("/comments/")]
        # newlines between blocks, items and rows, a tab between cells: HTML does not draw them, and Plane's
        # comment_stripped — which removes tags with nothing in their place — keeps them for every reader
        self.assertEqual(posted, ["<p><strong>the head</strong> with <code>**not bold**</code></p>\n"
                                  "<ul><li>one &lt;b&gt;</li>\n<li>two</li></ul>\n"
                                  "<table><tr><th>a</th>\t<th>b</th></tr>\n<tr><td>1</td>\t<td><strong>2</strong></td></tr></table>\n"
                                  "<p>the end</p>\n<p>|x|</p>\n<p>צ'ק \"x\" ``</p>"])
        stripped = re.sub(r"<[^>]+>", "", posted[0])
        self.assertEqual(stripped.split("\n")[:3], ["the head with **not bold**", "one &lt;b&gt;", "two"])

    def test_item_new_is_the_same_verb(self):
        code, out, calls = run("item", "new", "--project", "DGO", "named", "here")
        self.assertEqual(code, 0, out)
        self.assertEqual([c[2]["name"] for c in calls if c[1] == "/projects/p1/issues/"], ["named here"])

    def check(self, *argv):
        """`check` as the hook asks it (PLN_CHECK_ONLY): (exit, what it said, the requests it made)."""
        reset()
        t.KEPT.clear()
        out = io.StringIO()
        t.CHECK_ONLY = True
        try:
            with contextlib.redirect_stdout(out):
                code = t.check(list(argv))
        finally:
            t.CHECK_ONLY = False
        return code, out.getvalue(), STATE["calls"] + STATE.get("pages", [])

    def test_what_a_write_keeps_is_judged_before_any_request(self):
        # msg 4834, DGO-3486 stage 2: the hook asks this file what the write keeps (PLN_CHECK_ONLY) and `check` refuses
        # it, 6, when it is not in the DGO's language — before one request. Stage 1 (3edbcded3) warned here and posted.
        english = "the session fails without effort, and the fix is already committed and live on the office"
        os.environ["DGO_LANGUAGE"] = "he"
        try:
            for argv in (("new", "DGO", english), ("new", "DGO", "שם בעברית", "--comment", english),
                         ("item", "new", "DGO", "--name", english), ("comment", "DGO-12", english),
                         ("comment", "DGO-12", *english.split()), ("edit", "DGO-12", "--name", english),
                         ("rm", "DGO-12", "--comment", english), ("park", "DGO-12", "--comment", english),
                         ("start", "DGO-12", "--comment", english), ("done", "DGO-12", "--comment", english)):
                code, out, asked = self.check(*argv)
                self.assertEqual((code, asked), (6, []), argv)
                self.assertIn("Write it again in Hebrew", out, argv)
            for argv in (("new", "DGO", "שם בעברית", "--comment", "commit 1c1fe3d98 ב-hp-dgo"),
                         ("new", "DGO", "DGO-12 1c1fe3d98"),          # Hebrew among the code; or no words at all
                         ("take", "DGO-12", "--comment", english)):   # take posts no comment: nothing it keeps
                self.assertEqual(self.check(*argv)[:2], (0, ""), argv)
            os.environ["DGO_LANGUAGE"] = "en"
            self.assertEqual(self.check("new", "DGO", english)[0], 0)
            self.assertEqual(self.check("comment", "DGO-12", "שוחזר: הסשן נכשל בלי מאמץ, והתיקון כבר נשמר וחי")[0], 6)
        finally:
            os.environ.pop("DGO_LANGUAGE", None)
        # out of PLN_CHECK_ONLY (in the container, where the hook already asked) the write goes as it always did
        code, out, calls = run("new", "DGO", english)
        self.assertEqual(code, 0, out)
        self.assertTrue([c for c in calls if c[0] == "POST"])

    def test_the_words_this_file_writes_itself_are_in_the_dgos_language(self):
        saved = t.LANGUAGE
        try:
            t.LANGUAGE = "en"
            code, out, calls = run("edit", "DGO-12", "--comment", "תיאור חדש")
            self.assertEqual(code, 0, out)
            kept = [b["comment_html"] for m, p, b in calls if p.endswith("/comments/")]
            self.assertTrue(kept and kept[0].startswith("<p>The description before the edit:</p>"), kept)
            t.LANGUAGE = "he"
            calls = run("edit", "DGO-12", "--comment", "תיאור חדש")[2]
            self.assertTrue(any(b["comment_html"].startswith("<p>התיאור לפני העריכה:</p>") for m, p, b in calls
                                if p.endswith("/comments/")))
        finally:
            t.LANGUAGE = saved

    def test_new_refuses_without_a_name_or_project(self):
        for argv in (["new", "DGO"], ["new"], ["new", "dgo", "x"]):
            code, _, calls = run(*argv)
            self.assertNotEqual(code, 0, argv)
            self.assertFalse([c for c in calls if c[0] == "POST"], argv)

    def test_edit_keeps_the_old_description_first(self):
        code, out, calls = run("edit", "DGO-12", "--name", "new name", "--comment", "new words")
        self.assertEqual(code, 0, out)
        writes = [(m, p) for m, p, _ in calls if m in ("POST", "PATCH")]
        self.assertEqual(writes[0], ("POST", "/projects/p1/issues/i12/comments/"), writes)
        self.assertIn("the owner's words", calls[[c[1] for c in calls].index("/projects/p1/issues/i12/comments/")][2]["comment_html"])
        patch = [b for m, p, b in calls if m == "PATCH"][0]
        self.assertEqual(patch["name"], "new name")
        self.assertEqual(patch["description_html"], "<p>new words</p>")

    def test_a_due_date_is_set_changed_and_taken_off(self):                  # DGO-4175: «יומן» shows it
        def sent(*argv):
            run(*argv)
            return [c[2] for c in STATE["calls"] if c[0] in ("POST", "PATCH")]
        self.assertEqual(sent("new", "DGO", "a", "--due", "2027-01-15"), [{"name": "a", "target_date": "2027-01-15"}])
        self.assertEqual(sent("edit", "DGO-12", "--due", "2027-01-16"), [{"target_date": "2027-01-16"}])
        self.assertEqual(sent("edit", "DGO-12", "--due", "none"), [{"target_date": None}])
        reset()
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            STATE["issue"]["target_date"] = "2027-01-16"
            t.main(["show", "DGO-12", "--json"])
        self.assertEqual(json.loads(out.getvalue())["tasks"][0]["due"], "2027-01-16")
        for bad in (("new", "DGO", "a", "--due", "15/01/2027"), ("edit", "DGO-12", "--due", "2027-02-30"),
                    ("edit", "DGO-12", "--due", ""), ("start", "DGO-12", "--due", "2027-01-16")):
            self.assertEqual(sent(*bad), [], bad)

    def test_edit_with_nothing_refuses(self):
        code, _, calls = run("edit", "DGO-12")
        self.assertNotEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")])

    def test_rm_needs_a_reason_and_never_deletes(self):
        code, _, calls = run("rm", "DGO-12")
        self.assertNotEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] != "GET"])
        code, out, calls = run("rm", "DGO-12", "--comment", "a duplicate of DGO-1")
        self.assertEqual(code, 0, out)
        self.assertFalse([c for c in calls if c[0] == "DELETE"])
        self.assertIn(("PATCH", "/projects/p1/issues/i12/", {"state": "s_cancel"}), calls)
        self.assertTrue([c for c in calls if c[1].endswith("/comments/") and "duplicate" in c[2]["comment_html"]])

    def test_park_needs_a_reason_and_puts_the_item_back_in_the_queue_never_cancelled(self):
        code, _, calls = run("park", "DGO-12")
        self.assertNotEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] != "GET"])
        code, out, calls = run("park", "DGO-12", "--comment", "not worked tonight; the APK's signing first")
        self.assertEqual(code, 0, out)
        writes = [c for c in calls if c[0] in ("POST", "PATCH", "DELETE")]
        self.assertTrue(writes[0][1].endswith("/comments/") and "signing" in writes[0][2]["comment_html"],
                        "the reason goes first")
        self.assertIn(("PATCH", "/projects/p1/issues/i12/", {"state": "s_back"}), calls, "back to the queue")
        self.assertFalse([c for c in calls if c[0] == "DELETE" or c[2] == {"state": "s_cancel"}])

    def test_park_refuses_words_without_the_flag(self):
        code, _, calls = run("park", "DGO-12", "why", "not")
        self.assertNotEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")])

    def test_rm_without_a_cancelled_state_changes_nothing(self):
        code, _, calls = run("rm", "DGO-12", "--comment", "why", cancelled=False)
        self.assertNotEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")])

    def test_bad_priority_is_refused_before_anything(self):
        code, _, calls = run("new", "DGO", "x", "--priority", "soon")
        self.assertNotEqual(code, 0)
        self.assertFalse(calls)

    # ── the second reader's cases (DGO-1252) ──
    def test_edit_refuses_when_the_old_words_cannot_be_kept(self):
        for read in (({"error": "busy"}, 503), ({}, 200), ({"description_stripped": "x"}, 200)):
            code, _, calls = run("edit", "DGO-12", "--comment", "new", read=read)
            self.assertNotEqual(code, 0, read)
            self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")], read)

    def test_edit_keeps_an_image_only_description(self):
        img = '<p><img src="x.png"></p>'
        code, out, calls = run("edit", "DGO-12", "--comment", "new", read=({"id": "i12", "description_html": img}, 200))
        self.assertEqual(code, 0, out)
        self.assertTrue([c for c in calls if c[1].endswith("/comments/") and img in c[2]["comment_html"]])

    def test_rm_posts_the_reason_before_it_cancels(self):
        code, out, calls = run("rm", "DGO-12", "--comment", "why")
        self.assertEqual(code, 0, out)
        writes = [(m, p) for m, p, _ in calls if m in ("POST", "PATCH")]
        self.assertEqual(writes, [("POST", "/projects/p1/issues/i12/comments/"), ("PATCH", "/projects/p1/issues/i12/")])

    def test_stray_words_and_foreign_flags_are_refused(self):
        for argv in (["edit", "DGO-12", "--priority", "low", "a name"],      # a name without --name
                     ["rm", "DGO-12", "--comment", "why", "extra"],
                     ["start", "DGO-12", "--priority", "high"],               # a flag of another verb
                     ["comment", "DGO-12", "--name", "x"],
                     ["new", "DGO", "a", "--name", "b"],                      # the name twice
                     ["edit", "DGO-12", "--project", "EXF", "--name", "x"]):  # the ref names another project
            code, _, calls = run(*argv)
            self.assertNotEqual(code, 0, argv)
            self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")], argv)

    def test_new_with_the_project_said_twice(self):
        code, out, calls = run("new", "DGO", "the name", "--project", "DGO")
        self.assertEqual(code, 0, out)
        self.assertEqual([c[2]["name"] for c in calls if c[1] == "/projects/p1/issues/"], ["the name"])

    def test_a_ref_plane_says_does_not_exist_is_refused_at_once(self):
        # DGO-3094: a comment on «DGO-3581» (a msg id taken for a ref) paged all of DGO twice, was cut as «gave up»,
        # queued as if Plane were away, and held every later Plane write of the HP behind it
        for argv in (["comment", "DGO-3581", "--comment", "x"], ["done", "DGO-3581"], ["show", "DGO-3581"]):
            code, out, calls = run(*argv)
            self.assertEqual(code, t.ANSWERED_REFUSED, (argv, out))
            self.assertFalse([pg for pg in STATE.get("pages", []) if "/issues/" in pg], argv)   # never paged
            self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")], argv)

    def test_a_ref_whose_project_does_not_exist_is_refused_for_good(self):
        # msg 825, 2026-12-09: the desk queued a comment on «DGO-1805,DGO-2118,DGO-1972,DGO-1797» (four refs kept as one);
        # «no project with identifier …» exited 1 — «may pass» — and every later Plane write of the HP waited behind it
        for argv in (["comment", "DGO-1805,DGO-2118,DGO-1972,DGO-1797", "--comment", "x"], ["done", "NOPE-5"]):
            code, out, calls = run(*argv)
            self.assertEqual(code, t.ANSWERED_REFUSED, (argv, out))
            self.assertFalse([c for c in calls if c[0] in ("POST", "PATCH")], argv)

    def test_no_projects_listed_at_all_is_no_answer_and_may_pass(self):
        # the second reader: a 200 with an empty body pages as [] — that is not Plane saying «no such project»
        listed = t.project_list
        t.project_list = lambda p, fresh=False: []               # not through the cache another test module may fill
        try:
            code, out, _ = run("comment", "DGO-12", "--comment", "x")
        finally:
            t.project_list = listed
        self.assertEqual(code, 1, out)

    def test_a_route_this_edition_lacks_still_pages_the_project(self):
        code, out, _ = run("show", "DGO-77")                  # «n/a»: not Plane's «does not exist»
        self.assertNotEqual(code, t.ANSWERED_REFUSED, out)
        self.assertTrue([pg for pg in STATE.get("pages", []) if "/issues/" in pg])

    def test_rm_in_a_batch(self):
        line = json.dumps({"verb": "rm", "ref": "DGO-12", "comment": "a duplicate"})
        code, out, calls = run("batch", line)
        self.assertEqual(code, 0, out)
        self.assertIn(("PATCH", "/projects/p1/issues/i12/", {"state": "s_cancel"}), calls)
        code, out, calls = run("batch", json.dumps({"verb": "rm", "ref": "DGO-12"}))
        self.assertNotEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] == "PATCH"])


if __name__ == "__main__":
    unittest.main()
