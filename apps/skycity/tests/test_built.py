"""What people built is kept whole, and nobody's work is written over (built.py); an app's own things are taken as far as they are things (giving.py). DGO-4701."""
import json
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from built import BACK, MOST, Built, Late, Wrong  # noqa: E402
from giving import Giving, ask, fetch, floor, pictures, shapes, things  # noqa: E402

SOFA = {"i": "a1", "p": "sofa", "x": 40.123, "z": -30, "y": 0, "t": 90}


class Kept(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "built"
        self.b = Built(self.root)

    def test_a_place_nobody_built_in_has_nothing_and_no_file(self):
        self.assertEqual(self.b.marks(), {})
        self.assertEqual(self.b.get("floor/calendar"), {"v": 0, "pieces": [], "known": []})
        self.assertFalse(self.root.exists())

    def test_what_is_put_is_there_for_everybody_and_after_a_restart(self):
        self.b.put("floor/calendar", 0, [SOFA], ["calendar.hp"])
        again = Built(self.root)
        self.assertEqual(again.marks(), {"floor/calendar": 1})
        self.assertEqual(again.get("floor/calendar"), {"v": 1, "pieces": [{"i": "a1", "p": "sofa", "x": 40.12, "z": -30, "y": 0, "t": 90}], "known": ["calendar.hp"]})

    def test_two_who_build_at_once_the_second_is_told_and_nothing_is_lost(self):
        self.b.put("city", 0, [SOFA], [])
        with self.assertRaises(Late) as e:
            self.b.put("city", 0, [], [])
        self.assertEqual((e.exception.now["v"], len(e.exception.now["pieces"])), (1, 1))
        self.assertEqual(len(self.b.get("city")["pieces"]), 1)

    def test_the_versions_before_are_kept_and_not_for_ever(self):
        for v in range(BACK + 5):
            self.b.put("city", v, [{**SOFA, "x": v}], [])
        back = sorted(int(p.name.split(".")[1]) for p in (self.root / "back").glob("city.*.json"))
        self.assertEqual(back, list(range(5, BACK + 5)))
        self.assertEqual(self.b.marks(), {"city": BACK + 5})

    def test_a_place_is_no_path_and_a_thing_is_a_thing(self):
        for at in ("", "../x", "floor/../../etc", "floor/", "floor/a/b", "city.json", None):
            with self.assertRaises(Wrong):
                self.b.put(at, 0, [], [])
        for bad in ({**SOFA, "x": float("nan")}, {**SOFA, "x": 1e9}, {**SOFA, "t": "90"}, {**SOFA, "p": "So fa"}, {**SOFA, "i": ""}, {**SOFA, "path": "javascript:x"}, {**SOFA, "text": 5}, {"p": "sofa"}, "sofa", {**SOFA, "y": True}):
            with self.assertRaises(Wrong, msg=str(bad)):
                self.b.put("city", 0, [bad], [])
        with self.assertRaises(Wrong):
            self.b.put("city", 0, [SOFA, SOFA], [])
        with self.assertRaises(Wrong):
            self.b.put("city", 0, [{**SOFA, "i": f"a{n}"} for n in range(MOST + 1)], [])
        self.assertEqual(self.b.marks(), {})

    def test_the_pictures_on_a_thing_are_addresses_in_its_app(self):
        self.b.put("city", 0, [{**SOFA, "pics": ["/f/a.webp", "/f/b.webp"]}], [])
        self.assertEqual(self.b.get("city")["pieces"][0]["pics"], ["/f/a.webp", "/f/b.webp"])
        for bad in ("/f/a.webp", [], ["https://elsewhere/x.webp"], ["/a"] * 4, [5]):
            with self.assertRaises(Wrong, msg=str(bad)):
                self.b.put("city", 1, [{**SOFA, "pics": bad}], [])

    def test_what_is_not_known_is_not_kept(self):
        self.b.put("city", 0, [{**SOFA, "onclick": "x"}], [])
        self.assertNotIn("onclick", self.b.get("city")["pieces"][0])

    def test_one_broken_file_is_one_place(self):
        self.b.put("floor/drive", 0, [SOFA], [])
        (self.root / "city.json").write_text("{")
        self.assertEqual(Built(self.root).marks(), {"floor/drive": 1})


class Given(unittest.TestCase):
    WEEK = {"id": "week", "he": "לוח השבוע", "en": "The week", "on": "wall", "path": "/week"}

    def test_an_apps_things_and_what_is_none(self):
        self.assertEqual(things({"schema": "world.v1", "pieces": [self.WEEK, {**self.WEEK}, {"id": "x", "he": "x", "on": "wall"}, {**self.WEEK, "id": "bad", "path": "//e vil"}, {"id": "note", "he": "ברוכים", "on": "sheet", "text": " שלום "}, 7]}),
                         [self.WEEK, {"id": "note", "he": "ברוכים", "en": "ברוכים", "on": "sheet", "text": "שלום"}])
        for d in (None, [], {"schema": "calendar.v1", "pieces": [self.WEEK]}, {"schema": "world.v1", "pieces": 3}):
            self.assertEqual(things(d), [])

    def test_an_app_that_refuses_now_did_not_say_it_gives_nothing(self):
        class Says(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(Says.code)
                self.end_headers()

            def log_message(self, *_):
                pass
        s = HTTPServer(("127.0.0.1", 0), Says)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for Says.code, got in ((404, {}), (401, None), (500, None), (503, None)):
            self.assertEqual(ask(f"http://127.0.0.1:{s.server_port}"), got, Says.code)

    def test_an_answer_made_to_be_too_deep_is_no_answer(self):
        class Deep(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"[" * 60_000)

            def log_message(self, *_):
                pass
        s = HTTPServer(("127.0.0.1", 0), Deep)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.assertEqual(ask(f"http://127.0.0.1:{s.server_port}"), {})

    def test_every_app_of_the_herd_is_asked_once_and_no_other_organisations(self):
        with tempfile.TemporaryDirectory() as d:
            root, asked = Path(d), []
            (root / "herd.offices.json").write_text(json.dumps({"offices": {"hp-laptop": {"aliases": ["white"]}}}))
            (root / "remote.white.calendar.json").write_text(json.dumps({"alias": "calendar", "door": {"base": "http://calendar.white:9001/"}, "remote": {"office": "white", "commit": "a"}}))
            (root / "remote.client.books.json").write_text(json.dumps({"alias": "books", "door": {"base": "http://books.client:9002"}, "remote": {"office": "client", "commit": "a"}}))
            (root / "office.apps.json").write_text(json.dumps({"apps": [{"alias": "draw", "service": "draw", "port": 80}, {"alias": "nothing"}]}))
            g = Giving(root, ask=lambda base: asked.append(base) or ({"http://calendar.white:9001": {"pieces": [self.WEEK]}, "http://draw:80": None}[base]))
            g.round()
            self.assertEqual(sorted(asked), ["http://calendar.white:9001", "http://draw:80"])
            self.assertEqual(g.look(), {"calendar.white": {"pieces": [self.WEEK]}})
            asked.clear()
            g.round()
            self.assertEqual(asked, [], "asked again at once")
            (root / "remote.white.calendar.json").unlink()
            g.round()
            self.assertEqual({k for k in g.known}, {"draw"})

    def test_an_app_that_sleeps_while_the_server_rises_has_its_floor(self):
        with tempfile.TemporaryDirectory() as d:
            root, kept = Path(d), Path(d, "gave.json")
            (root / "office.apps.json").write_text(json.dumps({"apps": [{"alias": "shop", "service": "shop", "port": 80}, {"alias": "gone", "service": "gone", "port": 80}]}))
            Giving(root, ask=lambda _base: {"pieces": [self.WEEK]}, kept=kept).round()
            (root / "office.apps.json").write_text(json.dumps({"apps": [{"alias": "shop", "service": "shop", "port": 80}]}))
            asked = []
            g = Giving(root, ask=lambda base: asked.append(base), kept=kept)      # it rose again, and the app does not answer
            self.assertFalse(g.whole)
            g.round()
            self.assertEqual((asked, g.look()), (["http://shop:80"], {"shop": {"pieces": [self.WEEK]}}), "one that left the herd is not kept")
            Giving(root, ask=lambda _base: {}, kept=kept).round()                  # it woke, and gives nothing now
            self.assertEqual(Giving(root, ask=lambda _base: None, kept=kept).known, {})
            for broken in ("{", "[]", '{"rules": 1, "gave": []}', '{"rules": 1, "gave": {"shop": 5}}', json.dumps({"rules": 0, "gave": {"shop": {"pieces": [self.WEEK]}}})):
                kept.write_text(broken)
                self.assertEqual(Giving(root, kept=kept).known, {}, broken)

    def test_a_floor_is_what_a_person_could_have_built_there(self):
        wall = {"i": "week-1", "p": "canvas", "x": -4, "z": 2.5, "t": 90, "path": "/week", "pics": ["/week.webp", "/phone.webp"]}
        d = {"schema": "world.v1", "floor": [wall, wall, {**wall, "i": "far", "x": 30}, {**wall, "i": "l" * 100},{**wall, "i": "js", "path": "javascript:x"}, {**wall, "i": "many", "pics": ["/a"] * 4}, {**wall, "i": "out", "pics": ["http://elsewhere/x"]}, "sofa"]}
        self.assertEqual(floor(d), [{**wall, "y": 0}])
        for d in (None, [], {"schema": "calendar.v1", "floor": [wall]}, {"schema": "world.v1", "floor": {}}):
            self.assertEqual(floor(d), [])
        self.assertEqual(len(floor({"schema": "world.v1", "floor": [{**wall, "i": f"w{n}"} for n in range(500)]})), 120)

    def test_a_picture_is_one_the_app_named_and_no_other_address_of_it(self):
        with tempfile.TemporaryDirectory() as d:
            root, got = Path(d), []
            (root / "office.apps.json").write_text(json.dumps({"apps": [{"alias": "design", "service": "design", "port": 80}]}))
            answers = {"/a.webp": ("image/webp", b"RIFF")}
            g = Giving(root, ask=lambda _: {"pieces": [{**self.WEEK, "pics": ["/a.webp", "/gone.webp"]}]}, fetch=lambda base, path: got.append(base + path) or answers.get(path))
            g.round()
            self.assertEqual(g.pic("design", "/a.webp"), ("image/webp", b"RIFF"))
            self.assertEqual(g.pic("design", "/a.webp"), ("image/webp", b"RIFF"))
            self.assertEqual(got, ["http://design:80/a.webp"], "fetched again at once")
            for app, path in (("design", "/api/projects"), ("design", ""), ("other", "/a.webp"), ("design", "/gone.webp")):
                self.assertIsNone(g.pic(app, path), path)
            self.assertEqual(got[1:], ["http://design:80/gone.webp"], "an address nobody named was read")
            b, answers["/old.webp"] = Built(root / "built"), ("image/webp", b"OLD")      # the app hangs others now, and one of before stands where a person left it
            b.put("floor/design", 0, [{**SOFA, "p": "canvas", "app": "design", "pics": ["/old.webp"]}], [])
            self.assertIsNone(g.pic("design", "/old.webp"))
            g.shows = b.shows
            self.assertEqual(g.pic("design", "/old.webp"), ("image/webp", b"OLD"))
            self.assertIsNone(g.pic("design", "/other.webp"))
            g.seen["design", "/a.webp"] = (0, *g.seen["design", "/a.webp"][1:])
            answers.clear()
            self.assertEqual(g.pic("design", "/a.webp"), ("image/webp", b"RIFF"), "a sleeping app takes its picture away")
            with patch("giving.HELD", 10):                 # bytes, not how many: a few large ones are a server without memory
                for n in range(4):
                    b.put("city", n, [{**SOFA, "p": "canvas", "app": "design", "pics": [f"/{n}.webp"]}], [])
                    answers[f"/{n}.webp"] = ("image/webp", b"12345")
                    self.assertEqual(g.pic("design", f"/{n}.webp"), ("image/webp", b"12345"))
                    self.assertLessEqual(sum(len(v[2]) for v in g.seen.values()), 10)

    def test_an_app_that_holds_pictures_of_others(self):
        d = {"schema": "world.v1", "pictures": {"mail": ["/w.webp", "/p.webp"], "../x": ["/a"], "calendar": ["http://elsewhere/x"], "drive": "x", "chat": []}}
        self.assertEqual(pictures(d), {"mail": ["/w.webp", "/p.webp"]})
        for d in (None, {"schema": "world.v1", "pictures": ["/a"]}, {"schema": "x", "pictures": {"mail": ["/a"]}}):
            self.assertEqual(pictures(d), {})
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "office.apps.json").write_text(json.dumps({"apps": [{"alias": "design", "service": "design", "port": 80}, {"alias": "zoo", "service": "zoo", "port": 80}]}))
            g = Giving(root, ask=lambda base: {"pictures": {"mail": ["/w.webp"], **({"zoo": ["/z.webp"]} if "zoo" in base else {})}}, fetch=lambda base, path: ("image/webp", b"RIFF"))
            g.round()
            self.assertEqual(g.faces(), {"mail": {"of": "design", "pics": ["/w.webp"]}, "zoo": {"of": "zoo", "pics": ["/z.webp"]}})
            self.assertEqual(g.pic("design", "/w.webp"), ("image/webp", b"RIFF"))
            self.assertIsNone(g.pic("design", "/z.webp"))

    def test_a_thing_of_an_app_s_own_shape(self):
        box = ["box", "black", 0, 1.3, 0, 0.2, 0.26, 0.46]
        good = {"id": "film-camera", "he": " מצלמה ", "w": 1, "d": 1, "h": 1.7, "make": [box, ["tube", "steel", 0, 0, 0, 0, 1.3, 0, 0.02, 8, 0.03], ["ball", "glow", 0, 1, 0, 0.1]], "holds": "app", "small": "yes", "face": {"w": 1, "h": 1, "y": 1, "z": 0}, "more": 1}
        say = lambda *s: shapes({"schema": "world.v1", "shapes": list(s)})
        self.assertEqual(say(good), [{"id": "film-camera", "he": "מצלמה", "en": "מצלמה", "w": 1, "d": 1, "h": 1.7, "make": good["make"], "holds": "app", "face": good["face"]}])
        self.assertEqual(len(say(good, good, {**good, "id": "film-lamp"})), 2)
        for part in (["box", "black", 0, 0, 0, 1, 1], ["box", "black", True, 0, 0, 1, 1, 1], ["tube", "steel", 0, 0, 0, 1, 1, 1, 0.1, 2], ["tube", "steel", 0, 0, 0, 1, 1, 1, 0.1, 500], ["ball", "glow", 0, 0, 0, 40], ["ball", "glow", 0, 0, 0, float("nan")], ["sphere", "glow", 0, 0, 0, 1], ["box", "a b", 0, 0, 0, 1, 1, 1], "box", []):
            self.assertEqual(say({**good, "make": [part]}), [], part)
        for more in ({"id": "Camera"}, {"he": " "}, {"w": 0}, {"h": 99}, {"d": "1"}, {"make": []}, {"make": [box] * 161}, {"make": None}):
            self.assertEqual(say({**good, **more}), [], more)
        self.assertNotIn("face", say({**good, "face": {**good["face"], "w": 1e-5, "h": 12}})[0], "a face nobody can write on")
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "office.apps.json").write_text(json.dumps({"apps": [{"alias": "film", "service": "film", "port": 80}, {"alias": "zoo", "service": "zoo", "port": 80}, {"alias": "film-club", "service": "club", "port": 80}]}))
            g = Giving(Path(t), ask=lambda _base: {"shapes": say(good, {**good, "id": "sofa"}, {**good, "id": "film-club-door"})})
            g.round()
            self.assertEqual({k: [s["id"] for s in v["shapes"]] for k, v in g.look().items()}, {"film": ["film-camera"], "zoo": [], "film-club": ["film-club-door"]}, "a thing was given in another's name")

    def test_only_a_picture_comes_through(self):
        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", {"/p.webp": "image/webp", "/s.svg": "image/svg+xml"}.get(self.path, "text/html"))
                self.end_headers()
                self.wfile.write(b"RIFF")

            def log_message(self, *_):
                pass
        s = HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        base = f"http://127.0.0.1:{s.server_port}"
        self.assertEqual([fetch(base, p) for p in ("/p.webp", "/s.svg", "/page")], [("image/webp", b"RIFF"), None, None])


class Door(unittest.TestCase):
    """Whatever the page asks for has a place at the sign-in door: what is not named there answers 403 to everybody but this machine, and no picture made here shows it."""

    def test_every_address_of_the_app_is_named_at_the_door(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        reads, writes = (set(re.findall(r'"(/[^"]*)"', re.search(k + r"=\w+\(\{([^}]*)\}\)", src)[1])) for k in ("person_reads", "person_writes"))
        asked = re.findall(r'^@app\.(get|post|put|delete)\("([^"{]*)', src, re.M)
        self.assertGreater(len(asked), 8)
        for verb, path in asked:
            if path != "/healthz" and not path.startswith(("/static/", "/land/", "/earth/", "/media/", "/pic/")):
                self.assertIn(path, reads if verb == "get" else writes, f"{verb} {path}")


if __name__ == "__main__":
    unittest.main()
