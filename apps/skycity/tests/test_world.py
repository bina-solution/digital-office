"""What the world says of a conversation: its name, who asked, and what he does this minute — never the machine's own words."""
import http.client
import json
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from active import Active  # noqa: E402
from desk import Desks  # noqa: E402

NS: dict = {"re": re, "time": time, "urllib": urllib, "NoDoor": RuntimeError, "READS": {"Read", "Grep"}, "Desks": Desks, "Active": Active, "AGENT_OFFICE": ""}
exec(compile(SRC[SRC.index("ASKED = "):SRC.index("class World:")], "app.py", "exec"), NS)     # the reading alone: no server, no sign-in

exec(compile("REGISTRY = Path('/registry')\n" + SRC[SRC.index("def named("):SRC.index("class Door:")], "app.py", "exec"), NS | (NAMED := {"json": json, "Path": Path}), NAMED)

BRIEF = "You are Azaria («עזריה»), the office's agent.\n\nTG: ED 12:13 UTC msg 9030 [הודעה קולית] תבנה לי יישום חדש\n— הקשר: ההודעות האחרונות\n1. Answer him"


class Named(unittest.TestCase):
    def test_a_console_is_given_the_name_the_tile_has_there(self):
        with tempfile.TemporaryDirectory() as d:
            r, write = Path(d), lambda n, o: (Path(d) / n).write_text(json.dumps(o), encoding="utf-8")
            write("remote.hp-laptop.bina-claude.json", {"app": "bina-claude", "alias": "bina-claude"}), write("remote.hp-laptop.bina.json", {"app": "azaria", "alias": "bina"})
            write("remote.macbook.bina.json", {"app": "azaria", "alias": "bina"}), write("office.apps.json", {"apps": [{"app": "mail", "alias": "mail"}, {"app": "azaria", "alias": "bina"}]})
            self.assertEqual([NAMED["named"]("azaria", o, r) for o in ("hp-laptop", "macbook", "", "gone")], ["bina.hp-laptop", "bina.macbook", "bina", "azaria.gone"])


class Words(unittest.TestCase):
    def test_a_message_of_the_group_is_named_by_what_was_asked(self):
        self.assertEqual(NS["asked"]([{"type": "user", "text": BRIEF}]), ("ED", "תבנה לי יישום חדש"))

    def test_the_brief_is_never_shown_as_the_subject(self):
        self.assertEqual(NS["asked"]([{"type": "user", "text": "You are lane-1 of the group desk"}]), ("", ""))

    def test_the_three_kinds(self):
        self.assertEqual([NS["kind"](t) for t in ("You are lane-2 of the group desk", "You are Azaria", "תיקון המיילים")], ["group", "answer", "talk"])

    def test_the_step_is_the_newest_and_in_words(self):
        got = NS["doing"]([{"type": "assistant", "text": "מצאתי את הסיבה."}, {"type": "tool.call", "name": "Bash", "args": {"command": "secret --token x", "description": "מריץ את הבדיקות"}}, {"type": "tool.result", "text": "ok"}])
        self.assertEqual(got, {"act": "tool", "now": "מריץ את הבדיקות", "said": "מצאתי את הסיבה."})

    def test_a_command_is_never_shown(self):
        got = NS["doing"]([{"type": "tool.call", "name": "Bash", "args": {"command": "secret --token x"}}])
        self.assertEqual((got["act"], got["now"]), ("tool", ""))

    def test_what_the_office_says_to_a_session_is_not_what_was_asked(self):
        ev = [{"type": "user", "text": "תבנה לי יומן"}, {"type": "user", "text": "DESK SWEEP — the owner's requests"}, {"type": "user", "text": "Your turn ended and nothing woke it"}]
        self.assertEqual(NS["asked"](ev), ("", "תבנה לי יומן"))

    def test_a_tools_own_name_is_not_a_step(self):
        for name, args in (("ListAgents", {}), ("ToolSearch", {"query": "select:SendMessage"})):
            self.assertEqual(NS["doing"]([{"type": "tool.call", "name": "Bash", "args": {"description": "קודם"}}, {"type": "tool.call", "name": name, "args": args}])["now"], "")
        self.assertEqual(NS["doing"]([{"type": "tool.call", "name": "Read", "args": {"file_path": "/a/b.py"}}])["now"], "b.py")

    def test_reading_is_told_from_working(self):
        self.assertEqual(NS["doing"]([{"type": "tool.call", "name": "Read", "args": {"file_path": "/a/b.py"}}])["act"], "read")

    def test_what_the_office_adds_to_a_first_message_is_not_its_name(self):
        added = "(השיחה הזאת נפתחה אצל עזריה, בלשכה: אתה עזריה, בלשון זכר, ועונה בשמו. אם שוא"
        self.assertEqual([NS["line"]("היי " + added, 80), NS["asked"]([{"type": "user", "text": "היי\n\n" + added}]), NS["line"]("(השיחה הזאת נפתחה מחדש)", 80)], ["היי", ("", "היי"), "(השיחה הזאת נפתחה מחדש)"])

    def test_a_long_line_ends_on_a_word(self):
        self.assertTrue(NS["line"]("מילה " * 40, 50).endswith("מילה…"))


class WhoseAzaria(unittest.TestCase):
    """The world may run on one DGO and show another's conversations: the key and the address are that one's."""

    def door(self, office, secret, row=None):
        asked = []
        with tempfile.TemporaryDirectory() as d:
            if row is not None:
                (Path(d) / "remote.hp-laptop.bina.json").write_text(json.dumps(row), encoding="utf-8")
            ns = {"Path": Path, "json": json, "time": time, "http": http, "urllib": urllib, "REGISTRY": Path(d), "AGENT": "http://azaria:3081",
                  "AGENT_ID": "azaria", "AGENT_OFFICE": "", "VAULT": "http://vault", "_own_id": lambda: "me"}
            exec(compile(SRC[SRC.index("class NoDoor"):SRC.index("def _own_id")] + SRC[SRC.index("def linked("):SRC.index("# ── what a conversation")], "app.py", "exec"), ns)
            door = ns["Door"](office)
            door._vault = lambda path: asked.append(path) or secret
            try:
                return door.key(), door.base, asked
            except ns["NoDoor"] as e:
                return "", str(e), asked

    ROW = {"module": {"host": "bina.hp-laptop"}, "agent_api_port": 10064}

    def test_this_dgos_own(self):
        self.assertEqual(self.door("", {"token": "t"}), ("t", "http://azaria:3081", ["/api/agent-token/azaria"]))

    def test_a_linked_dgos(self):
        got = self.door("hp-laptop", {"secret": {"token": "t", "office": "hp-laptop", "alias": "bina"}}, self.ROW)
        self.assertEqual(got, ("t", "http://bina.hp-laptop:10064", ["/api/instances/dgo_link-serve-hp-laptop-azaria-agent/secret"]))

    def test_another_dgos_key_is_not_taken(self):
        self.assertEqual(self.door("hp-laptop", {"secret": {"token": "t", "office": "hp", "alias": "bina"}}, self.ROW)[0], "")

    def test_a_dgo_that_stopped_giving_is_said(self):
        self.assertIn("does not give its Azaria", self.door("hp-laptop", {"secret": {"token": "t", "office": "hp-laptop", "alias": "bina"}})[1])


class TheHall(unittest.TestCase):
    def test_an_agent_that_has_just_started_does_not_empty_it(self):
        ns = {**NS, "threading": threading, "time": time, "ThreadPoolExecutor": ThreadPoolExecutor, "Door": object, "SHORT": 1200, "SOFAS": 6, "MOST": 40, "FRESH": 0}
        exec(compile(SRC[SRC.index("class World:"):SRC.index("DOOR = Door()")], "app.py", "exec"), ns)
        many = [0]
        door = type("D", (), {"get": lambda _s, _p: [{"id": str(i), "title": "x"} for i in range(many[0])]})()
        w, seen = ns["World"](door), []
        for many[0] in (100, 8, 60, 8, 8):
            w._read()
            seen.append(w.now["resting"])
        self.assertEqual((seen, len(w.rest)), ([100, 100, 60, 60, 60], 60), "a few that left are gone at once, a hall that is suddenly empty is asked again")
        for _ in range(30):
            w._read()
        self.assertEqual(w.now["resting"], 8, "and when it stays so, it is so")

    def test_the_app_he_did_something_in_is_known_after_he_ended(self):
        ns, now = {**NS, "threading": threading, "ThreadPoolExecutor": ThreadPoolExecutor, "Door": object, "SHORT": 1200, "SOFAS": 6, "MOST": 40, "FRESH": 0}, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        exec(compile(SRC[SRC.index("class World:"):SRC.index("DOOR = Door()")], "app.py", "exec"), ns)
        rows, step = [{"id": "w", "title": "w", "running": True, "created_at": "1", "updated_at": now}], {"type": "tool.call", "seq": 1, "at": now, "args": {"command": "./dgo mail list"}}
        w = ns["World"](type("D", (), {"get": lambda _s, p: list(rows) if p == "/v1/sessions" else {"events": [] if rows[0]["running"] else [step]}})())
        w.active.called = {"": (float("inf"), {"mail": "mail"})}
        herd = [{"apps": [{"id": "mail"}]}]
        w._read()
        self.assertEqual(w.active.told("", [], herd), {})
        rows[0]["running"] = False                         # his last step came between two readings
        w._read()
        self.assertEqual((w.now["working"], [r["id"] for r in w.now["paused"]], w.active.told("", [], herd)["mail"][0]["n"]), ([], ["w"], 1))

    def test_nor_do_those_who_work_get_up_for_it(self):
        ns = {**NS, "threading": threading, "time": time, "ThreadPoolExecutor": ThreadPoolExecutor, "Door": object, "SHORT": 1200, "SOFAS": 6, "MOST": 3, "FRESH": 0}
        exec(compile(SRC[SRC.index("class World:"):SRC.index("DOOR = Door()")], "app.py", "exec"), ns)
        rows = []
        door = type("D", (), {"get": lambda _s, p: list(rows) if p == "/v1/sessions" else {"events": []}})()
        w, rest = ns["World"](door), [{"id": f"r{i}", "title": "x"} for i in range(100)]
        a, b, c = ({"id": k, "title": k, "running": True, "created_at": k} for k in "abc")
        who = lambda: [s["id"] for s in w.now["working"]]
        rows[:] = [a, b, *rest]
        w._read()
        rows[:] = [a, *rest[:4]]                           # it started again and has come to four of the hundred, and to one of the two
        w._read()
        self.assertEqual(who(), ["a", "b"], "he whom it has not read yet still sits at his desk")
        rows[:] = [a, {**b, "running": False}, c, *rest[:4]]
        w._read()
        self.assertEqual(who(), ["a", "c"], "he whom it read, and who ended, gets up")
        rows[:] = [a, *rest]
        w._read()
        self.assertEqual(who(), ["a"], "and a whole list is taken as it is")

    def test_who_is_known_to_have_left_is_not_kept(self):
        class NoDoor(RuntimeError):
            code = 404
        rows = [{"id": "w", "title": "w", "running": True, "created_at": "1"}, {"id": "r", "title": "r"}]

        def get(_s, p):
            if p.split("?")[0] == "/v1/sessions":
                return list(rows)
            if p.count("/") == 3 and p.split("/")[3] not in {s["id"] for s in rows}:
                raise NoDoor()
            return {"events": []}
        ns = {**NS, "threading": threading, "ThreadPoolExecutor": ThreadPoolExecutor, "Door": object, "SHORT": 1200, "SOFAS": 6, "MOST": 3, "FRESH": 0, "NoDoor": NoDoor, "urllib": urllib}
        exec(compile(SRC[SRC.index("def tag("):SRC.index("DOOR = Door()")], "app.py", "exec"), ns)
        w = ns["World"](type("D", (), {"get": get})())
        w._read()
        rows.clear()
        w._read()
        self.assertEqual((w.now["working"], w.now["resting"], sorted((o["id"], o["to"]) for o in w.now["left"])), ([], 0, [("r", "cliff"), ("w", "cliff")]), "the only two of a small office")



class AzariaIsAway(unittest.TestCase):
    """The visitors are the sites' and the doors' to say: Azaria's silence never takes them off the screen (DGO-4815)."""

    def world(self, look):
        import asyncio
        class NoDoor(RuntimeError):
            pass
        async def pool(f, *a):
            return f(*a)
        def answer():
            if look is None:
                raise NoDoor("Azaria's door did not answer")
            return look
        any_ = lambda **k: type("O", (), {n: staticmethod(v) if callable(v) else v for n, v in k.items()})      # noqa: E731
        guests = [{"id": "g1"}, {"id": "g2"}]
        ns = {"NoDoor": NoDoor, "Request": object, "sys": sys, "time": time, "run_in_threadpool": pool, "holds": lambda ua: "", "agent": lambda t: "", "NAME": "", "ZONE": "",
              "PEOPLE": any_(came=lambda *a: None, told=lambda you, seen: ([{"name": "dana"}], seen)),
              "GUESTS": any_(look=lambda: guests, count={"people": 2, "robots": 0}), "HERD": any_(told=lambda q: {}, look=lambda: {}),
              "STREET": any_(neighbours=lambda: ["vps1"], number=lambda: 1), "BUILT": any_(marks=lambda: []), "COUNTRY": any_(file=any_(exists=lambda: False)),
              "WORLD": any_(look=answer, active=any_(came=lambda *a: None, told=lambda *a: []), desks=any_(told=lambda d: {}))}
        exec(compile(SRC[SRC.index("def without_azaria"):SRC.index("SMALL: dict")].replace('@app.get("/api/world")', ""), "app.py", "exec"), ns)
        request = any_(scope={"dgo.person": "ed"}, headers={}, query_params={})
        return asyncio.run(ns["api_world"](request))

    def test_the_guests_are_told_and_he_is_said_away(self):
        w = self.world(None)
        self.assertEqual([g["id"] for g in w["guests"]], ["g1", "g2"])
        self.assertEqual((w["ok"], w["away"], w["guests_all"]["people"], w["people"][0]["name"]), (False, True, 2, "dana"))
        self.assertIn("did not answer", w["detail"])
        self.assertNotIn("working", w)                       # nobody at work is not a thing that is known

    def test_when_he_answers_nothing_changed(self):
        w = self.world({"ok": True, "working": [1]})
        self.assertEqual((w["ok"], w["working"], len(w["guests"])), (True, [1], 2))
        self.assertNotIn("away", w)


class WhoLeft(unittest.TestCase):
    """The doors at the ends of the rest hall (DGO-4668): who was deleted, who was put in the archive, and who came out of it."""

    def setUp(self):
        class NoDoor(RuntimeError):
            def __init__(self, why, code=0):
                super().__init__(why)
                self.code = code
        self.NoDoor, self.rows, self.old, self.asked, self.posts, self.no, self.elsewhere = NoDoor, {}, {}, [], [], None, set()
        me, ns = self, {**NS, "time": time, "NoDoor": NoDoor, "Refused": type("Refused", (Exception,), {}), "urllib": urllib}
        exec(compile(SRC[SRC.index("def tag("):SRC.index("class World:")], "app.py", "exec"), ns)
        self.ns = ns

        class D:
            def get(self, path):
                me.asked.append(path)
                if me.no:
                    raise me.no
                if "?" not in path:                         # one conversation: is it there?
                    sid = urllib.parse.unquote(path.split("/")[3])
                    if sid in me.rows or sid in me.old or sid in me.elsewhere:
                        return {"id": sid}
                    raise me.NoDoor("no such conversation", 404)
                return [*me.rows.values(), *me.old.values()]

            def post(self, path, body):
                me.posts.append(path)
                if me.no:
                    raise me.no
        self.gone = ns["Gone"](D())
        for i in range(30):
            self.rows[f"r{i}"] = {"id": f"r{i}", "title": f"שיחה {i}", "updated_at": f"2026-12-{i % 28 + 1:02d}T10:00:00Z"}

    def read(self, partial=False):
        self.gone.read(list(self.rows.values()), partial)
        return [(o["id"], o["to"], o["from"]) for o in self.gone.left]

    def test_the_first_reading_shows_nobody_out(self):
        self.old["z"] = {"id": "z", "title": "ישנה"}
        self.assertEqual((self.read(), self.gone.told()["boxed"]), ([], 1))

    def test_deleted_archived_and_back(self):
        self.read()
        self.rows.pop("r1")                                      # gone from both lists: deleted
        self.old["r2"] = self.rows.pop("r2")                     # a Claude conversation in the archive: in the long list alone
        self.rows["r3"] = {**self.rows["r3"], "archived": True}  # Azaria's own says so of itself
        self.assertEqual(sorted(self.read()), [("r1", "cliff", "hall"), ("r2", "archive", "hall"), ("r3", "archive", "hall")])
        self.assertEqual([b[0] for b in self.gone.boxes()], ["r3", "r2"], "the last to come first")
        rev = self.gone.told()["boxed_rev"]
        self.rows["r2"] = self.old.pop("r2")                     # seen at the very next reading, not in a minute
        self.assertIn(("r2", "back", "box"), self.read())
        self.assertEqual((self.gone.told()["boxed"], self.gone.told()["boxed_rev"]), (1, rev + 1))
        self.rows.pop("r3")
        self.assertIn(("r3", "cliff", "box"), self.read(), "deleted out of its box")
        self.assertEqual(len(self.gone.left), 5, "and each is said once")

    def test_he_is_told_for_a_while_and_no_more(self):
        self.read()
        self.rows.pop("r1")
        self.assertEqual(len(self.read()), 1)
        self.gone.left[0]["at"] -= self.gone.SHOWN + 1
        self.assertEqual(self.read(), [])

    def test_an_agent_that_starts_again_throws_nobody_off_the_edge(self):
        self.read()
        whole = dict(self.rows)
        for k in list(self.rows)[:20]:
            self.rows.pop(k)
        self.assertEqual(self.read(), [], "many at once is not many deletions")
        self.rows.update(whole)
        self.assertEqual(self.read(), [])
        self.rows.pop("r5")
        self.assertEqual(self.read(partial=True), [], "nor is a list that is not whole")
        self.no = self.NoDoor("no answer")
        self.assertEqual(self.read(), [], "who left is not known yet")
        self.no = None
        self.assertEqual(self.read(), [("r5", "cliff", "hall")], "and is known at the next reading")

    def test_a_list_that_is_short_for_another_reason_deletes_nobody(self):
        self.old["z"] = {"id": "z", "title": "בארכיון"}
        self.read()
        self.elsewhere = {"r1", "r2", "z"}                  # the default engine is another now: its conversations are, and are not listed
        self.rows.pop("r1"), self.rows.pop("r2"), self.old.pop("z")
        self.assertEqual((self.read(), self.gone.told()["boxed"]), ([], 0))

    def test_one_that_began_between_the_two_lists_is_in_no_box(self):
        self.old["new"] = {"id": "new", "title": "עכשיו", "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())}
        self.read()
        self.assertEqual(self.gone.told()["boxed"], 0)
        self.rows["new"] = self.old.pop("new")
        self.assertEqual(self.read(), [], "nor does it come out of one")

    def test_the_long_list_is_not_asked_for_at_every_reading(self):
        for _ in range(10):
            self.read()
        self.assertEqual(self.asked, ["/v1/sessions?all=1"])

    def test_only_a_box_is_taken_out(self):
        self.old["a/b"] = {"id": "a/b", "title": "ישנה"}
        self.read()
        with self.assertRaises(self.ns["Refused"]):
            self.gone.out("r1")
        self.assertEqual((self.gone.out("a/b"), self.posts), ({"ok": True}, ["/v1/sessions/a%2Fb/unarchive"]))
        self.no = self.NoDoor("not found", 404)
        with self.assertRaises(self.ns["Refused"]):
            self.gone.out("a/b")
        self.no = self.NoDoor("down", 502)
        with self.assertRaises(self.NoDoor):
            self.gone.out("a/b")

    def test_a_box_never_carries_the_brief(self):
        self.old["m"] = {"id": "m", "title": "You are lane-1 of the group desk"}
        self.read()
        self.assertEqual(self.gone.boxes()[0][1], "")


class ShortRest(unittest.TestCase):
    """Who ended a little while ago sits by the desks with his conversation in his hand; who ended long ago is in the hall (DGO-4663)."""

    def test_who_is_where(self):
        ns = {**NS, "threading": threading, "time": time, "ThreadPoolExecutor": ThreadPoolExecutor, "Door": object, "SHORT": 1200, "SOFAS": 2, "MOST": 3, "FRESH": 0}
        exec(compile(SRC[SRC.index("class World:"):SRC.index("DOOR = Door()")], "app.py", "exec"), ns)
        ago = lambda s: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - s))
        said, asked, rows = {"a": "סיימתי"}, [], [{"id": k, "title": k, "updated_at": ago(s)} for k, s in (("old", 90000), ("a", 60), ("b", 600), ("c", 900))]

        def get(_s, p):
            if p.split("?")[0] == "/v1/sessions":
                return list(rows)
            sid = p.split("/")[3]
            asked.append(sid)
            if isinstance(said.get(sid), tuple):
                return {"events": [{"type": "assistant", "text": said[sid][0]}]}
            return {"events": [{"type": "user", "text": "תבדוק את זה"}, {"type": "assistant", "text": said[sid]}] if sid in said else []}
        w = ns["World"](type("D", (), {"get": get})())
        w._read()
        self.assertEqual([(s["id"], s["ask"], s["said"]) for s in w.now["paused"]], [("a", "תבדוק את זה", "סיימתי"), ("b", "", "")], "the newest, as many as there are seats")
        self.assertEqual(([r[0] for r in w.rest], w.now["resting"]), (["c", "old"], 2), "nobody is in two places")
        said["b"] = "גם אני"
        asked.clear(), w._read()
        self.assertEqual((asked, w.now["paused"][1]["said"]), (["b"], "גם אני"), "what is known is not asked for again, and what was not heard is")
        said["b"], rows[2]["updated_at"] = "", ago(599)
        asked.clear(), [w._read() for _ in range(9)]
        self.assertEqual(asked, ["b"] * 3, "nor is one who said nothing asked for ever")
        rows[1]["updated_at"], rows[2]["running"] = ago(1300), True
        w._read()
        self.assertEqual(([s["id"] for s in w.now["working"]], [s["id"] for s in w.now["paused"]], [r[0] for r in w.rest]), (["b"], ["c"], ["a", "old"]), "one is back at a desk, and one has rested long enough")
        said["b"] = "עוד רגע"
        w._read()
        rows[2].update(running=False, updated_at=ago(1))
        said["b"] = ("בוצע",)                               # a long turn: what was asked is far above the last thirty
        w._read()
        self.assertEqual((w.now["paused"][0]["id"], w.now["paused"][0]["ask"], w.now["paused"][0]["said"]), ("b", "תבדוק את זה", "בוצע"), "what was learned at the desk goes with him to the sofa")


class Cubes(unittest.TestCase):
    """What the server hands out of a conversation's files: what lies on a desk now, and nothing else."""

    def setUp(self):
        import io
        self.asked, outer = [], self
        self.now = 0
        self.clock = type("T", (), {"monotonic": staticmethod(lambda: outer.now)})

        class NoDoor(RuntimeError):
            code = 0

        class Answer(io.BytesIO):
            status, headers = 200, {"content-type": "image/webp", "content-length": "5", "set-cookie": "x=1"}

        class Said:
            def __init__(s, body=b"", status_code=200, headers=None, media_type=None):
                s.body, s.code, s.headers = b"".join(body) if hasattr(body, "__next__") else body, status_code, headers or {}

        def door(path, body=None, seconds=0, more=None):
            outer.asked.append((path, more))
            if outer.no:
                e = NoDoor("no")
                e.code = outer.no
                raise e
            a = Answer(outer.bytes)
            a.headers = {**a.headers, "content-type": outer.kind}
            return a
        self.no, self.bytes, self.kind = 0, b"small", "image/webp"
        ns = {"re": re, "http": http, "time": self.clock, "sys": sys, "Request": object, "Response": Said, "StreamingResponse": Said, "NoDoor": NoDoor, "app": type("A", (), {"get": staticmethod(lambda _p: lambda f: f)}),
              "DOOR": type("D", (), {"open": staticmethod(door)}), "WORLD": type("W", (), {"desks": type("K", (), {"holds": staticmethod(lambda s, k: "film" if (s, k) == ("a", "k1") else "")})})}
        exec(compile(SRC[SRC.index("SMALL: dict = {}"):SRC.index('@app.get("/api/resting")')], "app.py", "exec"), ns)
        self.NoDoor = NoDoor
        self.ns = ns
        self.get = lambda sid="a", key="k1", small=True, **h: ns["media"](sid, key, type("R", (), {"query_params": {small: "1"} if isinstance(small, str) else {"small": "1"} if small else {}, "headers": h}))

    def test_what_is_on_no_desk_is_not_asked_for(self):
        for sid, key in (("a", "k2"), ("b", "k1"), ("..", "k1"), ("a", "../k1"), ("a", "k1\n"), ("a", "")):
            self.assertEqual(self.get(sid, key).code, 404)
        self.assertEqual(self.asked, [])

    def test_the_little_one_is_asked_for_once(self):
        got = [self.get(), self.get()]
        self.assertEqual([(g.code, g.body, g.headers["content-type"]) for g in got], [(200, b"small", "image/webp")] * 2)
        self.assertEqual(self.asked, [("/v1/sessions/a/media/k1?small=1", None)])
        self.no = 404
        got = self.get(small=False)
        self.assertEqual((got.body, got.headers["cache-control"]), (b"small", "no-store"), "the file is gone, and what is on the cube opens, and is not kept as the whole one")

    def test_what_is_kept_has_an_end(self):
        self.bytes = b"x" * 1_400_000
        for i in range(40):
            self.ns["SMALL"][("old", str(i))] = ("image/webp", self.bytes)
        self.assertEqual(self.get().code, 200)
        self.assertLessEqual(sum(len(b) for _, b in self.ns["SMALL"].values()), self.ns["ALL"])
        self.assertIn(("a", "k1"), self.ns["SMALL"])
        self.ns["SMALL"].clear()
        self.bytes = b"x" * 1_500_001
        self.assertEqual((self.get().code, len(self.ns["SMALL"])), (404, 0), "one that is not little is not a little one")

    def test_the_screen_in_the_air_is_a_page_with_the_one_thing(self):
        got = self.get(small="see")
        self.assertIn("<video controls autoplay playsinline src='k1'></video>", got.body)
        self.assertIn("default-src 'none'", got.headers["content-security-policy"])
        self.assertEqual((self.get(key="k2", small="see").code, self.asked), (404, []))

    def test_none_to_have_is_remembered_for_a_while_and_a_door_that_is_away_is_not(self):
        self.no = 502
        self.assertRaises(self.NoDoor, self.get)
        self.no = 404
        self.assertEqual([self.get().code, self.get().code, len(self.asked)], [404, 404, 2])
        self.no, self.now = 0, 46
        self.assertEqual(self.get().code, 200, "the door was not ready, and now it is")
        self.no = 416
        self.assertEqual(self.get(small=False, range="bytes=99-").code, 416, "past the end of a film is not a door that is away")

    def test_a_film_is_never_a_little_picture_and_comes_by_its_part(self):
        self.kind = "video/mp4"
        self.assertEqual(self.get().code, 404)
        got = self.get(small=False, range="bytes=0-1")
        self.assertEqual((got.code, got.body, self.asked[-1]), (200, b"small", ("/v1/sessions/a/media/k1", {"range": "bytes=0-1"})))
        self.assertNotIn("set-cookie", got.headers)
        self.assertEqual(got.headers["content-encoding"], "identity", "a part of a film is never compressed")


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False, argv=["test_world"]).result.wasSuccessful() else 1)
