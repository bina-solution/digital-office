"""test_book.py — every project as a book (book.py, DGO-4674), no network but a Plane of its own on this machine.

    python3 apps/project-pln/test_book.py

Asked here: whose book opens (Plane says it, of the session the browser carries: nobody signed in is 401, a guest of a project and a
stranger to it are told the same 404, and one's answer is never another's); what is in it (the chapters that move first, what was
cancelled or archived in none, a task of no chapter in a chapter of its own at the end); a task's words as lines; the covers, with a name
alone on them; that the page is one file with no word of a project in it; and what waits for whoever asks (DGO-4670): what is open and on his
name, of the projects that are his, by its day and then by how urgent it is, and which page of another address may read it.
"""
import email.message
import importlib.util
import io
import json
import os
import re
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SEEN: list = []


class Plane(BaseHTTPRequestHandler):
    """The two questions that are asked of Plane: a session's projects, and whose it is."""
    SESSIONS = {"member-of-one": {"p1": 20}, "guest-of-one": {"p1": 5}, "member-of-two": {"p1": 15, "p2": 20, "gone": 20}}

    def do_GET(self):                                                # noqa: N802
        SEEN.append((self.path, self.headers.get("Cookie")))
        name = (self.headers.get("Cookie") or "").partition("=")[2]
        roles = self.SESSIONS.get(name)
        if roles is not None and self.path == "/api/users/me/":
            roles = {"id": "u-" + name, "email": "x"}
        body = json.dumps(roles if roles is not None else {"detail": "no"}).encode()
        self.send_response(200 if roles is not None else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def load(base):
    spec = importlib.util.spec_from_file_location("spans_book_under_test", os.path.join(HERE, "spans.py"))
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, {"PLANE_WORKSPACE": "bina", "PLANE_API_URL": base}), mock.patch("sys.path", [HERE, *__import__("sys").path]):
        spec.loader.exec_module(mod)
    states = [{"id": s, "group": g, "name": n} for s, g, n in (("w", "backlog", "ממתין"), ("d", "started", "בתהליך"), ("f", "completed", "הושלם"), ("x", "cancelled", "בוטל"))]

    def item(n, state, modules=(), **more):
        return {"id": f"i{n}", "sequence_id": n, "name": f"משימה  {n}", "state": state, "module_ids": list(modules), "updated_at": f"2026-12-{n:02d}T10:00:00Z", **more}
    rows = [item(1, "f", ["m1"], completed_at="2026-12-20T10:00:00Z"), item(2, "f", ["m1"], completed_at="2026-12-21T10:00:00Z"), item(3, "w", ["m2"]), item(4, "d", [{"module_id": "m3"}], description_html="<p>פתיחה</p><ul><li><p>אחד</p></li><li>שניים &amp; עוד</li></ul><p>&gt; **ציטוט** של `קוד`</p><script>x()</script>"),
            item(5, "w", ["m3"]), item(6, "f", ["m3"], completed_at="2026-12-06T10:00:00Z"), item(7, "w"), item(8, "x", ["m2"]), item(9, "d", ["m2"], archived_at="2026-12-01")]
    mod._kept["p1"] = {"states": states, "items": {r["id"]: r for r in rows}, "modules": [{"id": "m1", "name": "נגמר"}, {"id": "m2", "name": "מחכה"}, {"id": "m3", "name": "זז"}, {"id": "m4", "name": "ריק"}]}
    mod._kept["p2"] = {"states": states, "items": {"j": item(1, "w")}, "modules": []}
    mod._kept["gone"] = {"states": states, "items": {}, "modules": []}
    mod._projects.update({"p1": {"key": "DGO", "name": "הלשכה", "about": "מה זה", "away": False}, "p2": {"key": "EXW", "name": "לקוח", "about": "", "away": False}, "gone": {"key": "OLD", "name": "ישן", "about": "", "away": True}})
    mod._cache.update(at=1.0, tried=time.time(), took=1.0)
    return mod


def ask(mod, path, session=None, cookie=None, more=None):
    h = mod.Handler.__new__(mod.Handler)
    h.path, h.wfile, h.client_address, sent, heads = path, io.BytesIO(), ("10.0.0.9", 5555), [], {}
    h.headers = email.message.Message()
    if session or cookie:
        h.headers["Cookie"] = cookie if cookie is not None else f"csrftoken=a; session-id={session}; b=c"
    for name, value in (more or {}).items():
        h.headers[name] = value
    h.send_response, h.send_header, h.end_headers = sent.append, heads.__setitem__, lambda: None
    h.do_GET()
    raw = h.wfile.getvalue()
    return sent[0], json.loads(raw) if "json" in heads["Content-Type"] else raw.decode(), heads


class Book(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plane = HTTPServer(("127.0.0.1", 0), Plane)
        threading.Thread(target=cls.plane.serve_forever, daemon=True).start()
        cls.mod = load(f"http://127.0.0.1:{cls.plane.server_port}")

    @classmethod
    def tearDownClass(cls):
        cls.plane.shutdown()

    def setUp(self):
        self.mod.book._roles.clear()
        self.mod.book._names.clear()
        SEEN.clear()

    def test_nobody_reads_a_book_without_planes_word(self):
        for q in ("", "?p=DGO", "?p=DGO&c=m1", "?p=DGO&t=4"):
            self.assertEqual(ask(self.mod, "/timeline/book.json" + q)[0], 401)
            self.assertEqual(ask(self.mod, "/timeline/book.json" + q, "somebody-else")[0], 401)
        self.assertEqual({c for _p, c in SEEN}, {"session-id=somebody-else"}, "only Plane's own session goes on to Plane")

    def test_what_waits_for_him_is_open_and_on_his_name_and_of_his_projects(self):
        on = lambda *who, **more: {"assignees": [{"id": "u-" + w} for w in who], **more}
        k1, k2 = (self.mod._kept[p]["items"] for p in ("p1", "p2"))
        his = {"i1": on("member-of-two"), "i3": on("member-of-two", priority="low"), "i4": on("member-of-one", "member-of-two", target_date="2026-12-31"), "i5": on("member-of-two", priority="urgent"),
               "i7": on("member-of-one"), "i8": on("member-of-two"), "i9": on("member-of-two")}
        with mock.patch.dict(k1, {i: {**k1[i], **more} for i, more in his.items()}), mock.patch.dict(k2, {"j": {**k2["j"], **on("member-of-two", "member-of-one", priority="low")}}):
            code, d, _h = ask(self.mod, "/timeline/book.json?p=me", "member-of-two")
            self.assertEqual((code, d["key"], d["doing"], d["wait"], d["done"]), (200, "me", 1, 3, 0), "what is done, cancelled or archived waits for nobody")
            self.assertEqual([(c["id"], c["doing"], c["wait"]) for c in d["chapters"]], [("DGO", 1, 2), ("EXW", 0, 1)])
            self.assertEqual([(t["ref"], t["due"]) for t in d["first"]], [("DGO-4", "2026-12-31"), ("DGO-5", ""), ("DGO-3", ""), ("EXW-1", "")], "a day first, then the urgent, then what moved last")
            self.assertEqual(d["first"][0]["path"], "/bina/browse/DGO-4/")
            one = ask(self.mod, "/timeline/book.json?p=me", "member-of-one")[1]
            self.assertEqual([t["ref"] for t in one["first"]], ["DGO-4", "DGO-7"], "a task on his name, in a project that is not his")
            self.assertEqual([t["ref"] for t in ask(self.mod, "/timeline/book.json?p=me&c=DGO", "member-of-one")[1]["tasks"]], ["DGO-4", "DGO-7"])
            self.assertEqual(ask(self.mod, "/timeline/book.json?p=me&c=DGO&t=4", "member-of-one")[1]["task"]["ref"], "DGO-4")
            self.assertEqual([ask(self.mod, "/timeline/book.json?p=me" + q, "member-of-one")[0] for q in ("&c=EXW", "&c=EXW&t=1", "&c=DGO&t=99", "&c=DGO&t=x")], [404, 404, 404, 400])
            self.assertEqual(ask(self.mod, "/timeline/book.json?p=me", "guest-of-one")[1]["first"], [])
        self.assertEqual([ask(self.mod, "/timeline/book.json?p=me" + q)[0] for q in ("", "&c=DGO")], [401, 401])
        # what waits on the owner's word has a label and nobody's name: it is his, and first, and no other member's
        word = {"labels": [{"name": "בעלים"}]}
        with mock.patch.dict(k1, {"i3": {**k1["i3"], **on("member-of-two"), "target_date": "2026-04-01"}, "i5": {**k1["i5"], **word}, "i7": {**k1["i7"], **word, "priority": "high"}, "i6": {**k1["i6"], **word}}):
            first = lambda who: [t["ref"] for t in ask(self.mod, "/timeline/book.json?p=me", who)[1]["first"]]
            self.assertEqual(first("member-of-two"), ["DGO-3"], "nobody said who the owner is")
            with mock.patch.object(self.mod, "_owner", ["u-member-of-two"]):
                self.assertEqual((first("member-of-two"), first("member-of-one")), (["DGO-7", "DGO-5", "DGO-3"], []))
        self.assertEqual(self.mod.book.waiting(self.mod._kept["p1"], "", ""), [], "whom Plane did not name has everything that is on nobody's name")

    def test_only_the_world_of_the_same_console_reads_what_waits_for_him(self):
        def says(origin, host="plane.hp.console.a.co", q="?p=me", session="member-of-one"):
            h = ask(self.mod, "/timeline/book.json" + q, session, more={"Origin": origin, "X-Forwarded-Host": host})[2]
            self.assertEqual("Access-Control-Allow-Origin" in h, "Access-Control-Allow-Credentials" in h)
            return h.get("Access-Control-Allow-Origin")
        for good, host in (("https://skycity.white.console.a.co", "plane.hp.console.a.co"), ("https://skycity.console.a.co", "plane.console.a.co"), ("http://skycity.white.console.localhost:81", "plane.console.localhost:81")):
            self.assertEqual(says(good, host), good)
        self.assertEqual(says("https://skycity.white.console.a.co", session=None), "https://skycity.white.console.a.co", "he is not told that he is not signed in")
        for bad in ("https://skycity.white.console.evil.co", "https://skycity.console.a.co.evil.co", "https://sites.white.console.a.co", "https://skycity.x.y.console.a.co", "https://xskycity.console.a.co", "https://evil.co/skycity.console.a.co", "null", ""):
            self.assertIsNone(says(bad), bad)
        self.assertIsNone(says("https://skycity.console.a.co", ""), "nobody said through which console it was asked")
        for q in ("", "?p=DGO", "?p=DGO&t=4", "?p=DGO&p=me"):
            self.assertIsNone(says("https://skycity.white.console.a.co", q=q), "a book of all is read from another page")

    def test_a_guest_and_a_stranger_are_told_the_same(self):
        guest, stranger = ask(self.mod, "/timeline/book.json?p=DGO", "guest-of-one"), ask(self.mod, "/timeline/book.json?p=EXW", "member-of-one")
        self.assertEqual((guest[0], guest[1]), (stranger[0], stranger[1]))
        self.assertEqual(guest[0], 404)
        self.assertEqual(ask(self.mod, "/timeline/book.json?p=NONE", "member-of-one")[1], guest[1])
        self.assertEqual(ask(self.mod, "/timeline/book.json", "guest-of-one")[1], {"books": []})

    def test_one_mans_answer_is_never_anothers_and_a_page_turned_asks_plane_once(self):
        self.assertEqual([b["key"] for b in ask(self.mod, "/timeline/book.json", "member-of-two")[1]["books"]], ["DGO", "EXW"], "the one that moved last comes first")
        self.assertEqual([b["key"] for b in ask(self.mod, "/timeline/book.json", "member-of-one")[1]["books"]], ["DGO"])
        for _ in range(4):
            self.assertEqual(ask(self.mod, "/timeline/book.json?p=DGO", "member-of-one")[0], 200)
        self.assertEqual(len(SEEN), 2)

    def test_the_answer_is_kept_by_nobody_on_the_way(self):
        self.assertEqual(ask(self.mod, "/timeline/book.json?p=DGO", "member-of-one")[2]["Cache-Control"], "private, no-store")

    def test_the_chapters_that_move_come_first_and_what_was_cancelled_is_nowhere(self):
        d = ask(self.mod, "/timeline/book.json?p=DGO", "member-of-one")[1]
        self.assertEqual([(c["name"], c["doing"], c["wait"], c["done"]) for c in d["chapters"]], [("זז", 1, 1, 1), ("מחכה", 0, 1, 0), ("נגמר", 0, 0, 2), ("", 0, 1, 0)])
        self.assertEqual((d["name"], d["doing"], d["wait"], d["done"]), ("הלשכה", 1, 3, 3))

    def test_a_chapter_and_the_one_of_no_chapter(self):
        tasks = lambda c: [(t["ref"], t["kind"]) for t in ask(self.mod, "/timeline/book.json?p=DGO&c=" + c, "member-of-one")[1]["tasks"]]
        self.assertEqual(tasks("m3"), [("DGO-4", "doing"), ("DGO-5", "wait"), ("DGO-6", "done")])
        self.assertEqual(tasks("m1"), [("DGO-2", "done"), ("DGO-1", "done")])
        self.assertEqual(tasks("none"), [("DGO-7", "wait")])
        self.assertEqual(tasks("no-such"), [])

    def test_a_task_as_it_is_written(self):
        t = ask(self.mod, "/timeline/book.json?p=DGO&t=4", "member-of-one")[1]["task"]
        self.assertEqual((t["name"], t["text"], t["path"]), ("משימה 4", "פתיחה\n• אחד\n• שניים & עוד\nציטוט של קוד", "/bina/browse/DGO-4/"))
        self.assertEqual([ask(self.mod, f"/timeline/book.json?p=DGO&t={n}", "member-of-one")[0] for n in ("8", "9", "99", "x")], [404, 404, 404, 400])

    def test_a_plane_that_does_not_answer_is_not_a_closed_door(self):
        with mock.patch.object(self.mod, "BASE", "http://127.0.0.1:9"):
            self.assertEqual(ask(self.mod, "/timeline/book.json?p=DGO", "member-of-one")[0], 503)

    def test_the_covers_carry_a_name_and_nothing_of_the_work(self):
        code, d, _h = ask(self.mod, "/.well-known/world.json")
        self.assertEqual((code, d["schema"], len(d["pieces"])), (200, "world.v1", 2))
        self.assertEqual(d["pieces"][0], {"id": "book-dgo", "he": "הלשכה", "en": "הלשכה", "on": "book", "path": "/timeline/book?p=DGO"})
        self.assertNotIn("משימה", json.dumps(d, ensure_ascii=False).replace("המשימות", ""))
        self.assertNotIn("ישן", json.dumps(d, ensure_ascii=False))
        self.assertEqual(SEEN, [])

    def test_a_persons_browser_is_told_of_his_own_books_alone(self):
        keys = lambda **k: [p["id"] for p in ask(self.mod, "/.well-known/world.json", **k)[1]["pieces"]]
        self.assertEqual((keys(session="member-of-one"), keys(session="guest-of-one"), keys(session="nobody-at-all"), keys(cookie="dgo_session=x")), (["book-dgo"], [], [], []))

    def test_the_floor_is_in_the_room_and_no_two_things_stand_in_one_place(self):
        many = {f"q{i}": {"key": f"K{i}", "name": f"פרויקט {i}", "about": "", "away": False} for i in range(40)}
        d = self.mod.book.world({k: {"items": {}} for k in many}, many)
        self.assertEqual(len(d["pieces"]), 24)
        self.assertLessEqual(len(d["floor"]), 120)
        self.assertEqual(len({r["i"] for r in d["floor"]}), len(d["floor"]))
        self.assertTrue(all(abs(r["x"]) <= 17 and abs(r["z"]) <= 11.6 for r in d["floor"]))
        at = [(r["x"], r["z"]) for r in d["floor"]]
        close = [(a, b) for i, a in enumerate(at) for b in at[i + 1:] if (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 < 0.8 ** 2]
        self.assertEqual(close, [])

    def test_before_the_first_read_it_says_wait(self):
        with mock.patch.dict(self.mod._cache, {"at": 0.0, "tried": time.time(), "took": 1.0}):
            self.assertEqual([ask(self.mod, p, "member-of-one")[0] for p in ("/timeline/book.json?p=DGO", "/.well-known/world.json", "/timeline/book")], [503, 503, 200])

    def test_the_chapters_are_read_where_plane_keeps_them(self):
        """Plane's list of items names no module: the book had no chapter, and the timeline's `module` was always empty."""
        class Conn:
            def __init__(self, rows): self.rows = rows
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, sql): return iter(self.rows)
        said = {}

        def connect(url, **k):
            said.update(k, url=url)
            return Conn([("i1", "m1"), ("i1", "m2"), ("i2", "m1")])

        def broken(url, **k):
            raise OSError("postgres://user:secret@host")
        m = self.mod
        with mock.patch.dict(os.environ, {"DATABASE_URL": "x"}), mock.patch.object(m, "log") as log:
            self.assertEqual(m.memberships(connect), {"i1": ["m1", "m2"], "i2": ["m1"]})
            self.assertIn("default_transaction_read_only=on", said["options"])
            self.assertEqual(m.memberships(broken), {"i1": ["m1", "m2"], "i2": ["m1"]}, "a read that failed leaves what was known")
            self.assertNotIn("secret", str(log.call_args_list))
        state = [{"id": "d", "group": "started", "name": "בתהליך"}]
        item = {"id": "i1", "sequence_id": 1, "name": "x", "state": "d", "updated_at": "2026-12-20T10:00:00Z"}
        asked = []

        def page(key, path, until_ms=None):
            asked.append(path)
            return [{"id": "p9", "identifier": "NEW", "name": "חדש"}] if path == "/projects/" else [{"id": "m1", "name": "ראשון"}, {"id": "m2", "name": "שני"}]
        with mock.patch.object(m, "token", lambda: "k"), mock.patch.object(m, "page", page), mock.patch.object(m, "memberships", lambda: {"i1": ["m1", "m2"]}), \
                mock.patch.object(m, "project_rows", lambda key, pid: (state, [{"id": "m1", "name": "ראשון"}], [item])), mock.patch.dict(m._kept, {"p9": {"items": {"i1": item}, "modules": []}}), mock.patch.dict(m._projects), mock.patch.dict(m._identifiers):
            self.assertEqual(m.build(None)[0]["meta"]["module"], "ראשון")
            self.assertEqual([x["id"] for x in m._kept["p9"]["modules"]], ["m1", "m2"], "a module opened since they were read is read now")
            self.assertEqual(m._projects, {"p9": {"key": "NEW", "name": "חדש", "about": "", "away": False}}, "a project that is gone has no book")

    def test_what_stands_round_the_items_is_two_questions_for_the_whole_workspace(self):
        """Two pages of Plane's API for each project held the first build after a start for 22 minutes (DGO-4771)."""
        m, pages, asked = self.mod, [], []

        class Conn:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, sql, args):
                asked.append(args)
                if "owner_id" in sql:
                    return iter([("u-owner",)])
                return iter([("p1", "s1", "בתהליך", "started"), ("p2", "s2", "ממתין", "backlog")] if "FROM states" in sql else [("p1", "m1", "פרק", None), ("p1", "m2", "עוד", None)])

        def broken(url, **k):
            raise OSError("postgres://user:secret@host")
        with mock.patch.dict(os.environ, {"DATABASE_URL": "x"}), mock.patch.object(m, "log") as log, mock.patch.object(m, "page", lambda key, path, until_ms=None: pages.append(path) or [{"id": "api"}]):
            m.lists(lambda url, **k: Conn())
            self.assertEqual([m.listed("k", p, w) for p, w in (("p1", "states"), ("p1", "modules"), ("p2", "modules"))], [[{"id": "s1", "name": "בתהליך", "group": "started"}], [{"id": "m1", "name": "פרק"}, {"id": "m2", "name": "עוד"}], []])
            self.assertEqual((pages, asked, m._owner), ([], [("bina",)] * 3, ["u-owner"]))
            m.lists(broken)
            self.assertEqual((m.listed("k", "p1", "states"), pages), ([{"id": "api"}], ["/projects/p1/states/"]), "a build whose tables did not answer asks Plane's API, as before")
            self.assertNotIn("secret", str(log.call_args_list))
            self.assertEqual(m._owner, ["u-owner"], "a read that failed leaves the owner that was known")
            m._owner[0] = ""

    def test_no_item_is_kept_without_its_chapters_even_for_a_moment(self):
        m, seen = self.mod, []

        def page(key, path, until_ms=None):
            if "/issues/" in path:
                if until_ms is not None:                             # the page of what changed while it read: the items are kept by now
                    seen.append([it.get("module_ids") for it in m._kept["p8"]["items"].values()])
                return [{"id": "i1", "sequence_id": 1, "updated_at": "2026-12-20T10:00:00Z"}]
            return []
        with mock.patch.object(m, "page", page), mock.patch.dict(m._members, {"i1": ["m1"]}), mock.patch.dict(m._kept):
            m.project_rows("k", "p8", now=1e9)
        self.assertEqual(seen, [[["m1"]]])

    def test_the_items_are_read_from_the_tables_and_by_the_list_only_without_them(self):
        import datetime
        m, asked, D = self.mod, [], datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        row = {"id": "i1", "name": "x", "state": "d", "sequence_id": 7, "priority": "high", "created_at": D, "updated_at": D, "target_date": datetime.date(2026, 12, 30), "is_draft": False,
               "assignees": [{"display_name": "dana"}]}

        class Conn:
            def __enter__(self): return self
            def __exit__(self, *a): return False

            def execute(self, sql, args):
                asked.append((sql, args))
                return [tuple(row.get(f) for f in m._FIELDS)]

        def broken(url, **k): raise OSError("postgres://user:secret@host")
        lists = []
        with mock.patch.dict(os.environ, {"DATABASE_URL": "x"}), mock.patch.object(m, "log") as log, mock.patch.object(m, "page", lambda key, path, until_ms=None: lists.append((path, until_ms)) or None):
            it = m.items_of("k", "p1", 5000, connect=lambda url, **k: Conn())[0]
            self.assertEqual((it["updated_at"], it["target_date"], it["labels"], it["assignees"][0]["display_name"]), ("2026-12-20T10:00:00+00:00", "2026-12-30", [], "dana"))
            self.assertEqual((asked[0][1], lists), (("p1", m.WS, 5.0), []))
            for left_out in ("i.deleted_at IS NULL", "i.archived_at IS NULL", "NOT i.is_draft", "p.archived_at IS NULL", "DISTINCT FROM 'triage'"):
                self.assertIn(left_out, asked[0][0])
            self.assertIsNone(m.items_of("k", "p1", 5000, connect=broken))
            self.assertEqual(lists, [("/projects/p1/issues/?expand=labels,assignees&order_by=-updated_at", 5000)])
            self.assertNotIn("secret", str(log.call_args_list))

    def test_who_opens_a_book_does_not_wait_for_the_first_read(self):
        m, gate = self.mod, threading.Event()
        with mock.patch.dict(m._cache, {"at": 0.0, "tried": 0.0, "took": 0.0}), mock.patch.object(m, "build", lambda since: gate.wait(5) and None):
            t = time.time()
            self.assertEqual([ask(m, "/timeline/book.json?p=DGO", "member-of-one")[0] for _ in range(3)], [503] * 3)
            self.assertLess(time.time() - t, 2)
            gate.set()
            for _ in range(200):
                if not m._refreshing.is_set():
                    break
                time.sleep(0.01)

    def test_the_page_is_one_file_in_the_dgos_language(self):
        code, page, heads = ask(self.mod, "/timeline/book?p=DGO")
        self.assertEqual((code, heads["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn('<html lang="he" dir="rtl">', page)
        self.assertNotIn("innerHTML = d", page)
        self.assertEqual(re.findall(r"""(?:src|href)=["'](?:https?:)?//""", page), [])


if __name__ == "__main__":
    unittest.main()
