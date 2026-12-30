#!/usr/bin/env python3
"""The engine and the door of «אבטחת איכות» (DGO-4197): a check is found beside its app, what changed is measured, and a
check that could not run is never a pass. A throwaway checkout, no docker, no network."""
import ast
import contextlib
import http.client
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="qa-"))
os.environ.update(QA_REPO=str(ROOT), QA_DATA=str(ROOT / "data" / "qa"))
sys.path.insert(0, str(HERE))
import qa  # noqa: E402
import server  # noqa: E402


def put(rel, text):
    f = ROOT / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False), encoding="utf-8")


def git(*a):
    subprocess.run(["git", "-C", str(ROOT), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


class G72:
    """The gate's three doors the engine uses, as the gate has them."""
    ran = []

    def discover(self, repo):
        return sorted(repo.glob("apps/*/tests/test_*.py")) + sorted(repo.glob("scripts/test_*.py"))

    def run(self, test, repo):
        self.ran.append(test.name)
        text = test.read_text(encoding="utf-8")
        return ("NOT RUN", "needs node") if "needs" in text else ("FAIL", "it broke") if "broken" in text else ("PASS", "OK")

    def built_images(self, repo):
        return {}

    def mask(self, text):
        return text.replace("hunter2", "***")


class Gates:
    def discover_all(self):
        return ["palette-lint", "warn-lint"]

    GATE_ARGS = {"warn-lint": ["--warn"]}


def runner():
    r = qa.Runner.__new__(qa.Runner)
    r.g72, r.gates, r.built, r.kit = G72(), Gates(), {}, None
    return r


class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        put("apps/clock/app.json", {"id": "clock", "title": {"he": "שעון", "en": "Clock"}, "layer": 3, "routing": [{"module": {"icon": "clock"}}]})
        put("apps/clock/tests/test_wake.py", '"""It wakes on time. And more."""\n')
        put("apps/clock/tests/test_other.py", '"""broken on purpose."""\n')
        put("apps/clock/qa/open.py", "print('ok')\n")
        put("apps/clock/qa/qa.json", {"also": ["scripts/shabbat.py"], "checks": [
            {"id": "wakes", "run": "tests/test_wake.py", "he": "מעיר בזמן"},
            {"id": "open", "run": "qa/open.py", "he": "נפתח", "kind": "flow", "when": "night"},
            {"id": "gone", "run": "tests/nope.py", "he": "אין"}, {"id": "out", "run": "../../scripts/test_x.py", "he": "בחוץ"},
            {"id": "wakes", "run": "qa/open.py", "he": "פעמיים"}, {"id": "mute", "run": "qa/open.py"}, {"id": "A b", "run": "qa/open.py", "he": "שם"}]})
        put("scripts/refactor/qa/qa.json", {"checks": [{"run": "palette-lint.py", "he": "צבע אחד"}]})
        put("scripts/qa/qa.json", {"checks": [{"run": "test_x.py", "he": "דבר של הליבה"}]})
        put("apps/bare/app.json", {"id": "bare", "title": {"he": "ריק", "en": "Bare"}})
        put("scripts/test_x.py", '"""needs a thing this machine has not."""\n')
        put("scripts/shabbat.py", "1\n")
        put("scripts/refactor/palette-lint.py", '"""palette-lint — one palette."""\nprint("PASS hunter2")\n')
        put("scripts/refactor/warn-lint.py", '"""warn-lint — only warns."""\nprint("FAIL, said and let through")\n')
        put(".gitignore", "data/\n")
        git("init", "-q"); git("add", "-A"); git("commit", "-qm", "one")
        cls.apps = {a["id"]: a for a in qa.catalog(G72(), Gates())}

    def test_found_where_it_sits(self):
        self.assertEqual(list(self.apps), ["rules", "scripts", "bare", "clock"])
        clock = self.apps["clock"]
        self.assertEqual([(c["id"], c["kind"], c["when"], c["he"]) for c in clock["checks"]],
                         [("clock/wakes", "code", "change", "מעיר בזמן"), ("clock/open", "flow", "night", "נפתח"),
                          ("clock/tests/test_other.py", "code", "change", "")])
        self.assertEqual((clock["he"], clock["icon"], clock["core"], self.apps["scripts"]["core"]), ("שעון", "clock", False, True))
        self.assertEqual(self.apps["bare"]["checks"], [])
        self.assertEqual(self.apps["rules"]["checks"][0]["en"], "one palette.")
        put("one.mjs", "// DGO-7 (msg 12, MAP.md): a door that opens: once.\n// Run: node one.mjs\n")
        put("long.mjs", "// msg 1 / DGO-2: " + "word " * 90 + "\n")
        self.assertEqual(qa.said_by(ROOT / "one.mjs"), "a door that opens: once.")
        self.assertTrue(qa.said_by(ROOT / "long.mjs").startswith("word word") and len(qa.said_by(ROOT / "long.mjs")) <= 181)
        (ROOT / "one.mjs").unlink(), (ROOT / "long.mjs").unlink()

    def test_a_line_nobody_can_run_is_said(self):
        self.assertEqual(self.apps["clock"]["wrong"], ["gone: no such file: tests/nope.py", "out: «run» leaves the app's folder",
                                                       "wakes: it is there twice", "mute: no «he»", "A b: an id is small letters, digits and -"])
        self.assertEqual([(c["id"], c["he"], c["en"]) for c in self.apps["scripts"]["checks"]],
                         [("scripts/test_x.py", "דבר של הליבה", "needs a thing this machine has not.")])
        self.assertEqual([c["he"] for c in self.apps["rules"]["checks"]], ["צבע אחד", ""])
        put("apps/bare/qa/qa.json", "{not json")
        try:
            self.assertTrue(qa.declaration(ROOT / "apps" / "bare")[1][0].startswith("qa.json:"))
        finally:
            (ROOT / "apps/bare/qa/qa.json").unlink()

    def test_what_changed_starts_from_the_day_it_was_installed(self):
        apps, seen = list(self.apps.values()), qa.DATA / "first.json"
        seen.unlink(missing_ok=True)
        due = lambda: [c["id"] for _, c in qa.pick(apps, None, "changed", {}, qa.tree())]
        self.assertEqual(due(), [], "nothing ran here yet, and nothing changed either")
        put("apps/clock/new.txt", "x")
        self.assertEqual(due(), ["clock/wakes", "clock/tests/test_other.py"])
        (ROOT / "apps/clock/new.txt").unlink()
        qa.write(seen, {k: v for k, v in qa.read(seen, {}).items() if k != "clock"})
        self.assertEqual(due(), ["clock/wakes", "clock/tests/test_other.py"], "an app that came later is new, and is checked")
        seen.unlink()

    def test_a_check_cut_off_on_a_busy_machine_is_not_called_a_failure(self):
        r, load = runner(), os.getloadavg
        r.g72.run = lambda *_: ("FAIL", "still running after 60 s")
        try:
            for busy, want in ((999, "none"), (0, "bad")):
                os.getloadavg = lambda busy=busy: (busy, 0, 0)
                self.assertEqual(r.one({"kind": "code", "file": "scripts/test_x.py"})[0], want)
        finally:
            os.getloadavg = load

    def test_an_engine_that_did_not_list_the_images_is_said_and_asked_again(self):
        r, asked = runner(), []
        r.images = lambda: (asked.append(1), setattr(r, "built", {}), ({}, None))[-1]
        r.g72.run = lambda *_: ("NOT RUN", "needs the package `x` (its own image has it)")
        got = r.one({"kind": "code", "file": "scripts/test_x.py"})
        self.assertEqual((got[0], got[1].split(";")[0]), ("none", "the engine did not list this DGO's images in time"))
        self.assertIsNone(r.built, "the next check that needs an image asks again")
        r.g72.run = lambda *_: ("NOT RUN", "it starts a browser")          # what no image would mend keeps its own words
        self.assertEqual(r.one({"kind": "code", "file": "scripts/test_x.py"}), ("none", "it starts a browser"))

    def test_a_check_that_says_it_did_not_run_is_not_a_pass(self):
        r = runner()
        for said, want in (("not run: no playwright here (the office's browser image has it)", "none"), ("OK", "ok"),
                           ("ran 12, 1 not run", "ok")):
            r.g72.run = lambda *_, said=said: ("PASS", said)
            self.assertEqual(r.one({"kind": "code", "file": "scripts/test_x.py"})[0], want, said)

    def test_run_keeps_three_verdicts_and_what_changed(self):
        apps, results, said = list(self.apps.values()), {}, []
        marks = qa.tree()
        counts = qa.run(qa.pick(apps, None, "all", results, marks), marks, results, runner(), said.append)
        self.assertEqual(counts, {"ok": 3, "bad": 1, "none": 2})
        self.assertEqual((results["rules/palette-lint"]["said"], results["rules/warn-lint"]["v"]), ("PASS ***", "none"))
        self.assertEqual((results["clock/tests/test_other.py"]["v"], results["scripts/test_x.py"]["v"]), ("bad", "none"))
        due = lambda: [c["id"] for _, c in qa.pick(apps, None, "changed", results, qa.tree())]
        self.assertEqual(due(), [], "nothing changed: nothing is due, a failure included")
        put("apps/clock/new.txt", "x")                              # not committed, and it counts
        self.assertEqual(due(), ["clock/wakes", "clock/tests/test_other.py"], "a night check waits for the night")
        (ROOT / "apps/clock/new.txt").unlink()
        put("scripts/shabbat.py", "2\n")                            # what the app says its checks read
        rows = {c["id"]: c for a in qa.report(apps, results, qa.tree())["apps"] for c in a["checks"]}
        self.assertTrue(rows["clock/open"]["old"] and not rows["clock/open"]["due"], "a night check of an app that changed says so")
        git("commit", "-qam", "two")                                # the same bytes, committed: the mark is the same
        self.assertEqual(qa.fingerprint(self.apps["clock"], qa.tree()), qa.fingerprint(self.apps["clock"], before := qa.tree()))
        self.assertEqual(before["scripts/shabbat.py"], qa.hashlib.sha1(b"blob 2\x002\n").hexdigest())
        self.assertEqual(due(), ["scripts/test_x.py", "clock/wakes", "clock/tests/test_other.py"])
        put("scripts/shabbat.py", "1\n")
        doc = qa.report(apps, results, qa.tree())
        self.assertEqual(doc["total"], {"ok": 3, "bad": 1, "none": 2, "new": 0, "due": 0})
        self.held()
        self.door(results)

    def held(self):
        """One run at a time: a second is told so, and what a killed one left does not hold the screen."""
        mine = qa.lock()
        qa.write(qa.DATA / "run.json", {"name": "x", "total": 9, "done": 1})
        said = []
        self.assertEqual(qa.ask("clock", None, say=said.append), 3)
        self.assertIn("1 of 9", said[0])
        self.assertTrue((qa.DATA / "run.json").exists(), "the run that holds it keeps its line")
        mine.close()
        real, qa.catalog, qa.run = (qa.catalog, qa.run), lambda: (_ for _ in ()).throw(KeyboardInterrupt), None
        try:
            with self.assertRaises(KeyboardInterrupt):
                qa.ask("clock", None, say=said.append)
        finally:
            qa.catalog, qa.run = real
        self.assertFalse((qa.DATA / "run.json").exists(), "a run that was cut leaves nothing")

    def door(self, results):
        """The screen's door, over what the run left."""
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Door)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def ask(method, path, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request(method, path, None if body is None else json.dumps(body), headers)
            r = c.getresponse()
            return r.status, r.read(), r.headers
        code, body, head = ask("GET", "/api/state")
        self.assertEqual((code, json.loads(body)["data"]["total"]["bad"]), (200, 1))
        self.assertEqual(ask("GET", "/api/state", **{"If-None-Match": head["ETag"]})[0], 304)
        results["clock/tests/test_other.py"].update(v="ok", at="2099-01-01T00:00:00Z")
        qa.write(qa.DATA / "results.json", results)
        self.assertEqual(json.loads(ask("GET", "/api/state")[1])["data"]["total"]["bad"], 0, "a result shows as it comes")
        self.assertEqual(ask("POST", "/api/run", {"which": "all"})[0], 403, "a page of another site cannot ask")
        self.assertEqual([ask("POST", "/api/run", b, **{"X-Qa": "1"})[0] for b in
                          ({"what": "clock/wakes"}, {"which": "changed"}, {}, {"what": "../x"}, {"which": "rm"}, {"what": "a", "which": "all"})],
                         [202, 202, 400, 400, 400, 400])
        self.assertEqual([json.loads(f.read_text())["name"] for f in sorted((qa.DATA / "ask").glob("[0-9]*.json"))], ["clock/wakes", "changed"])
        os.utime(qa.DATA / "report.json", (1, 1))                   # an old count, and somebody looks at it
        self.assertEqual((json.loads(ask("GET", "/api/state")[1])["data"]["asked"], qa.read(qa.DATA / "ask" / "measure.json", {})), (2, {"measure": True}))
        self.assertEqual(ask("POST", "/api/stop", {}, **{"X-Qa": "1"})[0], 200)
        self.assertEqual(list((qa.DATA / "ask").glob("*.json")), [])
        self.assertEqual(json.loads(ask("POST", "/api/auto", {"night": True, "each": "yes"}, **{"X-Qa": "1"})[1])["data"], {"each": False, "night": True})
        self.assertEqual([ask("GET", p)[0] for p in ("/", "/app/clock", "/check/clock/tests/test_other.py", "/app.js", "/../qa.py", "/none")],
                         [200, 200, 200, 200, 404, 404])
        srv.shutdown()

    def test_a_screen_of_every_app_that_is_on(self):
        put("apps/tiles/app.json", {"id": "tiles", "layer": 3, "routing": [
            {"module": {"id": "tiles", "embed": True, "name": "אריחים"}}, {"host": "api"}, {"module": {"id": "rec", "embed": True, "name": "הקלטות"}},
            {"module": {"id": "out", "embed": True, "external": True}}, {"module": {"id": "own", "embed": False}},
            {"module": {"id": "part", "embed": True, "tile": False}}]})
        put("apps/console/app.json", {"id": "console", "layer": 2, "routing": [{"module": {"embed": False}}]})
        try:
            apps = {a["id"]: a for a in qa.catalog(G72(), Gates(), on={"tiles", "console"})}
            self.assertEqual([(c["id"], c["tile"], c["he"]) for c in apps["tiles"]["checks"]],
                             [("tiles/screen", "tiles", "המסך נפתח, בטלפון ובמחשב"), ("tiles/screen-rec", "rec", "המסך «הקלטות» נפתח, בטלפון ובמחשב")])
            self.assertEqual([c["tile"] for c in apps["console"]["checks"]], ["-"])
            self.assertEqual([c["id"] for _, c in qa.pick(list(apps.values()), None, "screens", {}, {})],
                             ["console/screen", "tiles/screen", "tiles/screen-rec"], "only what opens inside the console")
            off = {a["id"]: a for a in qa.catalog(G72(), Gates(), on=set())}
            self.assertEqual(off["tiles"]["checks"], [], "an app that is off has no screen")
        finally:
            for x in ("tiles", "console"):
                (ROOT / f"apps/{x}/app.json").unlink(), (ROOT / f"apps/{x}").rmdir()

    def test_a_live_desktop_is_never_opened(self):
        """A stream takes the size of whoever looks at it: a camera there takes the desktop from under whoever works on it."""
        folder = ROOT / "apps" / "desk"
        put("apps/desk/app.json", {"id": "desk", "routing": [{"module": {"id": "desk", "embed": True}}]})
        try:
            put("apps/desk/docker-compose.yml", "services:\n  desk:\n    image: x\n")
            self.assertEqual(len(qa.screens_of(folder, "desk")), 1)
            for stream in ("SELKIES_ENABLE_RESIZE=true", "VNC_PORT=1", "KASM_USER=a"):
                put("apps/desk/docker-compose.yml", f"services:\n  desk:\n    environment:\n      - {stream}\n")
                self.assertEqual(qa.screens_of(folder, "desk"), [], stream)
        finally:
            shutil.rmtree(folder)

    def test_one_browser_shoots_the_screens_of_a_run(self):
        opened, closed, results, r, load = [], [], {}, runner(), os.getloadavg
        saw = {"a": {"ok": True, "why": "", "ms": 900, "phone": {"pic": True, "diff": 0.2}, "desktop": {"pic": True, "diff": 0}},
               "b": {"ok": False, "why": "phone: it did not draw in 45 s", "phone": {"pic": True, "diff": None}, "desktop": {"pic": False, "diff": None}},
               "c": {"ok": None, "why": "this DGO's console has no such tile"}}

        class Camera:
            def __init__(self, tiles):
                opened.append(tiles)

            def shot(self, tile):
                return saw[tile]

            def close(self):
                closed.append(1)
        app, code = {"id": "clock", "folder": "apps/clock", "also": []}, self.apps["clock"]["checks"][0]
        pairs = [(app, {"id": f"clock/screen-{t}", "kind": "screen", "tile": t}) for t in "abc"] + [(app, code)]
        real, qa.Camera, os.getloadavg = qa.Camera, Camera, lambda: (0, 0, 0)
        try:
            said = []
            self.assertEqual(qa.run(pairs, {}, results, r, said.append), {"ok": 2, "bad": 1, "none": 1})
            self.assertEqual((opened, closed, said[0].split()[1]), ([["a", "b", "c"]], [1], "clock/wakes"), "one browser, after the code")
            os.getloadavg = lambda: (999, 0, 0)
            for why in ("phone: it did not draw in 45 s", "phone: the console did not open", "phone: TimeoutError: Page.goto: Timeout 120000ms exceeded."):
                saw["b"]["why"] = why
                self.assertEqual(r.screen(pairs[1][1])[0], "none", "a busy machine is no verdict")
            saw["b"]["why"] = "phone: the app gave no screen: «היישום לא ענה»"
            self.assertEqual(r.screen(pairs[1][1])[0], "bad", "a busy machine excuses no answer")
            os.getloadavg = lambda: (0, 0, 0)
            self.a_screen_that_was_not_shot(r, saw, pairs)
            r.one = lambda check: (_ for _ in ()).throw(KeyboardInterrupt)
            with self.assertRaises(KeyboardInterrupt):
                qa.run(pairs, {}, results, r, said.append)
            self.assertEqual(closed, [1, 1], "a run that is cut off leaves no browser")
        finally:
            qa.Camera, os.getloadavg = real, load
        self.assertEqual(sorted(qa.read(qa.DATA / "screens.json", {})), ["clock/screen-a", "clock/screen-b"])
        self.pictures(r, saw["a"], pairs[0][1])

    def a_screen_that_was_not_shot(self, r, saw, pairs):
        """With no new picture the one before it stands, with its own time; and a raw value a person let stand passes."""
        seen = lambda: qa.read(qa.DATA / "screens.json", {})["clock/screen-a"]
        before, good = seen(), saw["a"]
        saw["a"] = {"ok": False, "why": "phone: Error: Page.goto", "phone": {"pic": False, "diff": None}}
        self.assertEqual(r.screen(pairs[0][1])[0], "bad")
        self.assertEqual([seen()[k] for k in ("at", "when", "phone")], [before["at"], before["when"], 0.2])
        saw["a"] = {**good, "ok": False, "why": "phone: the screen prints a raw value: «is undefined»", "raw": "is undefined"}
        self.assertEqual(r.screen(pairs[0][1])[0], "bad")
        self.assertTrue(server.accept("clock/screen-a", seen()["at"]))
        self.assertEqual(r.screen(pairs[0][1])[0], "ok", "a person said it belongs there")
        saw["a"] = {**saw["a"], "raw": "NaN", "why": "phone: the screen prints a raw value: «NaN»"}
        self.assertEqual(r.screen(pairs[0][1])[0], "bad", "…and nothing else does")
        saw["a"] = good
        self.assertEqual(r.screen(pairs[0][1])[0], "ok")

    def pictures(self, r, saw, check):
        """A screen is marked when its app's code changed and it moved more than it moves by itself; and a person's word
        makes its picture the one the next is held to."""
        folder = qa.DATA / "screens" / "a"
        folder.mkdir(parents=True)
        base = lambda: [(folder / f"{x}.base.jpg").read_bytes() for x in ("phone", "desktop")]

        def shoot(code, phone):
            for x in ("phone", "desktop"):
                (folder / f"{x}.jpg").write_bytes(b"new")
                (folder / f"{x}.base.jpg").write_bytes(b"old")
            r.fp, saw["phone"] = code, {"pic": True, "diff": phone}
            r.screen(check)
            one = qa.read(qa.DATA / "screens.json", {})["clock/screen-a"]
            return one["over"]["phone"], one["phone"], base()[0]
        self.assertEqual(shoot(r.fp, 0.3), (False, 0, b"new"), "the same code: its numbers moved, and that is all")
        self.assertEqual(shoot("two", 0.4), (False, 0, b"new"), "new code, and no more than it moves by itself")
        self.assertEqual(qa.read(qa.DATA / "screens.json", {})["clock/screen-a"]["own"]["phone"], 0.3, "…and nothing is learned from it")
        self.assertEqual(shoot("two", 1.0), (False, 0, b"new"))
        self.assertEqual(qa.read(qa.DATA / "screens.json", {})["clock/screen-a"]["own"]["phone"], 0.3, "one odd picture never hides the next change")
        self.assertEqual(shoot("three", 0.9), (True, 0.9, b"old"), "new code, and another screen")
        self.assertEqual(shoot("three", 0.9), (True, 0.9, b"old"), "…it waits for a person, however often it is shot")
        shots = qa.read(qa.DATA / "screens.json", {})
        qa.write(qa.DATA / "report.json", {"apps": [{"id": "clock", "wrong": [], "checks": [{"id": "clock/screen-a", "tile": "a", "v": "ok", "at": "x"}]}]})
        self.assertEqual((server.state()["apps"][0]["checks"][0]["moved"], server.state()["total"]["moved"]), (True, 1))
        self.assertFalse(server.accept("clock/screen-a", "an hour ago"), "the picture a person did not see is not accepted")
        os.utime(folder / "phone.jpg", (time.time() + 60,) * 2)
        self.assertFalse(server.accept("clock/screen-a", shots["clock/screen-a"]["at"]), "…nor one that a cut-off run left")
        os.utime(folder / "phone.jpg")
        self.assertTrue(server.accept("clock/screen-a", shots["clock/screen-a"]["at"]))
        self.assertEqual(base(), [b"new", b"new"])
        self.assertEqual((server.state()["total"]["moved"], qa.read(qa.DATA / "screens.json", {})["clock/screen-a"]["fp"]), (0, "three"))
        qa.write(qa.DATA / "screens.json", {**shots, "bent": {"tile": "../../x", "at": "x"}})
        self.assertFalse(server.accept("bent", "x") or server.accept("nothing", None), "a tile's name never leaves the folder")
        self.assertEqual([bool(server.SHOT.fullmatch(p)) for p in ("/shots/a/phone.jpg", "/shots/-/desktop.base.jpg", "/shots/../phone.jpg",
                                                                   "/shots/a/../../results.json", "/shots/a/other.jpg")], [True, True, False, False, False])

    def test_the_camera_says_why_it_could_not(self):
        cam = qa.Camera.__new__(qa.Camera)
        cam.lines, cam.why, cam.proc, cam.box = qa.queue.Queue(), "", None, "x"
        cam.lines.put({"tile": "a", "ok": True})
        cam.lines.put(None)
        self.assertTrue(cam.shot("a")["ok"])
        cam.why = "the camera ended"
        self.assertEqual(cam.shot("b"), {"tile": "b", "ok": None, "why": "the camera ended"})
        cam.why = ""
        self.assertEqual(cam.shot("c", wait=0.01)["ok"], None)
        cam.proc, cam.docker = 1, lambda *_: (_ for _ in ()).throw(subprocess.TimeoutExpired("docker", 120))
        cam.close()                                # a slow engine costs the run nothing

    def test_a_screen_is_drawn_by_what_runs(self):
        """The files alone say nothing of a screen: the app is rebuilt after it was edited, or never."""
        app, marks = {"id": "clock", "folder": "apps/clock", "also": []}, {"apps/clock/app.json": "1"}
        put("apps/clock/docker-compose.yml", "services:\n  clock: {}\n")
        bin_, path = ROOT / "data" / "bin", os.environ["PATH"]
        put("data/bin/docker", '#!/bin/sh\n[ "$1" = ps ] && printf "aa\\tclock\\tdgo\\nbb\\tother\\tdgo\\n" || '
                               '{ [ "$4" = aa ] && [ -z "$5" ] && printf "clock\\t$IMG\\t$START\\t$MOUNT\\t\\n"; }\n')
        (bin_ / "docker").chmod(0o755)
        os.environ.update(PATH=f"{bin_}:{path}", COMPOSE_PROJECT="dgo")

        def drawn(img, start, mount=""):
            os.environ.update(IMG=img, START=start, MOUNT=mount)
            return qa.drawn_by(app, marks)
        try:
            one = drawn("i1", "t1")
            self.assertEqual(one, drawn("i1", "t2"), "started again on the same image: the same code")
            self.assertNotEqual(one, drawn("i2", "t2"), "rebuilt")
            code = str(qa.HOST_REPO / "apps/clock")
            self.assertNotEqual(drawn("i1", "t1", code), drawn("i1", "t2", code), "its code is mounted: it reads it as it starts")
            marks["apps/clock/app.json"] = "2"
            self.assertNotEqual(one, drawn("i1", "t1"), "edited")
        except ImportError:
            self.skipTest("no yaml here")
        finally:
            os.environ["PATH"] = path
            for k in ("COMPOSE_PROJECT", "IMG", "START", "MOUNT"):
                os.environ.pop(k, None)
            (ROOT / "apps/clock/docker-compose.yml").unlink()

    def test_the_door_it_goes_in_by_is_its_own(self):
        """A throwaway DGO on the same machine is never the one the camera signs in to."""
        cam = qa.Camera.__new__(qa.Camera)
        cam.running = None
        cam.docker = lambda *_: "try\tforward-auth\ttry-auth\ti\tn\nmine\tforward-auth\tmine-auth\ti\tn\nmine\tqa\tmine-qa\ti\tn,m\n\t\tloose\ti\tn"
        kept = {k: os.environ.pop(k, None) for k in ("COMPOSE_PROJECT", "COMPOSE_PROJECT_NAME")}
        try:
            self.assertEqual([cam.service("forward-auth", "name"), cam.service("qa", "nets"), cam.service("none", "name")], ["mine-auth", "n,m", ""])
            os.environ["COMPOSE_PROJECT_NAME"], cam.running = "try", None
            self.assertEqual(cam.service("forward-auth", "name"), "try-auth", "what is said wins")
        finally:
            os.environ.pop("COMPOSE_PROJECT_NAME", None)
            os.environ.update({k: v for k, v in kept.items() if v is not None})

    def test_the_camera_knows_the_consoles_own_cards(self):
        """What it reads as «not the app's screen» is what the console writes: the two files change together or not at all."""
        console = HERE.parent.parent / "platform-base" / "console"
        if not (console / "app.py").is_file():
            self.skipTest("the console is not beside it here")
        cam, server_side = (HERE / "shoot.py").read_text(encoding="utf-8"), (console / "app.py").read_text(encoding="utf-8")
        said = re.search(r"^NO_SUCH = (\(.+\))$", cam, re.M)
        shell = (console / "static" / "app.js").read_text(encoding="utf-8")
        self.assertEqual([x in shell for x in ast.literal_eval(said[1])], [True, True])
        for mark in ("data-card", "xn-sub"):
            self.assertTrue(mark in cam and mark in server_side, mark)
        self.assertIn('"X-DGO-Wake"', server_side)
        self.assertIn('"x-dgo-wake": "no"', cam)

    def test_a_commit_passed_only_when_everything_ran_on_its_own_files(self):
        apps, marks = list(self.apps.values()), qa.tree()
        every = {c["id"]: {"v": "ok", "fp": qa.fingerprint(a, marks)} for a in apps for c in a["checks"]}
        git("add", "-A"); git("commit", "-qm", "as it is", "--allow-empty")
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        got = qa.passed(apps, every, marks)
        self.assertEqual((got["passed"], got["commit"], got["why"]), (True, head, []))
        self.assertEqual(qa.passed(apps, {**every, "clock/open": {"v": "none"}}, marks)["none"], 1, "said beside the answer")
        for wrong, word in (({"clock/open": {"v": "bad"}}, "1 failed: clock/open"), ({"clock/wakes": {"v": "ok", "fp": "older"}}, "did not run on these files"),
                            ({"clock/wakes": {}}, "did not run on these files")):
            got = qa.passed(apps, {**every, **wrong}, marks)
            self.assertFalse(got["passed"])
            self.assertIn(word, got["why"][0])
        self.assertFalse(qa.passed(apps, {}, marks)["passed"], "a fresh DGO ran nothing, and says so")
        was = (ROOT / "scripts/shabbat.py").read_text()
        put("scripts/shabbat.py", "3\n")
        self.assertIn("not the commit's", qa.passed(apps, every, marks)["why"][0])
        put("scripts/shabbat.py", was)

    def test_a_question_about_nothing_is_refused(self):
        with self.assertRaises(SystemExit):
            qa.pick(list(self.apps.values()), "nothing", None, {}, {})

    def test_a_question_is_left_only_for_a_runner_that_would_take_it(self):
        """`qa ask`: a name `qa list` measured, a runner whose beat is fresh, and never the same question twice."""
        asks, beat, report = qa.DATA / "ask", qa.DATA / "beat", qa.DATA / "report.json"
        was = report.read_bytes() if report.exists() else None
        waiting = lambda: sorted(json.loads(f.read_text())["name"] for f in asks.glob("*.json"))
        qa.write(report, {"apps": [{"id": "clock", "checks": [{"id": "clock/wakes"}, {"id": "clock/open"}]}]})
        def refused(*a):
            raise PermissionError("a folder the runner made closed")
        try:
            with contextlib.redirect_stdout(io.StringIO()) as told, contextlib.redirect_stderr(io.StringIO()) as said:
                beat.unlink(missing_ok=True)
                self.assertEqual(qa.ask_runner(["clock"]), 3, "no runner here")
                beat.touch()
                self.assertEqual(qa.ask_runner(["clock", "nothing"]), 2)
                self.assertEqual(waiting(), [], "a question that was refused left nothing")
                self.assertEqual((qa.ask_runner(["clock", "clock"]), qa.ask_runner(["clock", "clock/wakes"])), (0, 0))
                self.assertEqual(waiting(), ["clock", "clock/wakes"], "asked once, however often")
                self.assertIn("asked for clock/wakes: the runner beside the screen takes them in its turn · "
                              "already asked for clock", told.getvalue())
                real, qa.write = qa.write, refused
                try:
                    self.assertEqual(qa.ask_runner(["clock/open"]), 3, "a question it could not write is a refusal it says")
                finally:
                    qa.write = real
                for n in range(qa.WAITING - 2):
                    qa.leave("", f"w{n}")
                self.assertEqual((qa.ask_runner(["clock/open"]), qa.ask_runner(["clock"])), (3, 0),
                                 "full, but that one waits already")
                os.utime(beat, (1, 1))
                self.assertEqual(qa.ask_runner(["clock"]), 3, "a runner that went silent takes nothing")
            for word in ("«nothing»", "the question for clock/open could not be left: a folder the runner made closed",
                         "too many questions already wait"):
                self.assertIn(word, said.getvalue())
        finally:
            for f in (*asks.glob("*.json"), beat):
                f.unlink(missing_ok=True)
            report.write_bytes(was) if was is not None else report.unlink()

    def test_the_folder_of_questions_is_open_to_the_three_users_that_meet_there(self):
        """The runner starts with a closed umask, as a container does, and the CLI is another user: the folder it makes
        for the questions takes a question from all of them."""
        asks, was = qa.DATA / "ask", os.umask(0o022)
        try:
            shutil.rmtree(asks, ignore_errors=True)
            self.assertEqual((qa.shared(), stat.S_IMODE(asks.stat().st_mode)), (asks, 0o777))
        finally:
            os.umask(was)

    def test_what_qa_keeps_is_given_at_once_with_every_result_since(self):
        """`qa list --kept` counts nothing: the last count, each check with the result that came after it. A count says
        when its checks were looked for, and a look at an old one asks the runner for a new one, where the runner waits."""
        report, results, running = files = [qa.DATA / n for n in ("report.json", "results.json", "run.json")]
        was = {f: f.read_bytes() if f.exists() else None for f in files}
        asks, real, counted = qa.DATA / "ask", (qa.catalog, qa.now), []
        ticks = (f"2026-12-28T10:00:{n:02d}Z" for n in range(60))

        def kept_list():
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(qa.main(["list", "--kept", "--json"]), 0)
            return json.loads(said.getvalue())["data"]
        try:
            running.unlink(missing_ok=True)
            shutil.rmtree(asks, ignore_errors=True)
            qa.catalog, qa.now = (lambda: counted.append(next(ticks)) or list(self.apps.values())), lambda: next(ticks)
            qa.write(results, {"clock/wakes": {"v": "ok", "s": 1, "at": "2026-12-27T08:00:00Z", "said": "", "h": "1"}})
            first = qa.count()
            self.assertEqual((first["seen"], first["at"]), ("2026-12-28T10:00:00Z", "2026-12-28T10:00:02Z"),
                             "before it looked for the checks, and when it ended")
            qa.write(results, {"clock/wakes": {"v": "bad", "s": 2, "at": "2026-12-28T11:00:00Z", "said": "no", "h": "10"}})
            got = kept_list()
            wakes = next(c for a in got["apps"] for c in a["checks"] if c["id"] == "clock/wakes")
            self.assertEqual((wakes["v"], wakes["at"], got["total"]["bad"], got["last"], got["seen"]),
                             ("bad", "2026-12-28T11:00:00Z", 1, "2026-12-28T11:00:00Z", first["seen"]))
            self.assertEqual((qa.read(report, {})["total"]["bad"], len(counted)), (0, 1), "the count is as it was: nobody counted")
            os.utime(report, (1, 1))                                  # an old count, and somebody looks at it
            qa.kept()
            self.assertFalse(asks.exists(), "the look made the folder of questions itself, closed to the others")
            asks.mkdir()
            qa.write(running, {"name": "x"})
            qa.kept()
            self.assertEqual(list(asks.iterdir()), [], "a run is going: it counts when it ends")
            running.unlink()
            qa.kept()
            self.assertEqual([(f.name, qa.read(f, {})) for f in asks.iterdir()], [("measure.json", {"measure": True})])
            (asks / "measure.json").unlink()
            report.touch()
            qa.kept()
            self.assertEqual(list(asks.iterdir()), [], "a fresh count is not asked for again")
            report.unlink()                                           # nothing was ever counted here: it says so,
            with contextlib.redirect_stderr(io.StringIO()) as said:   # counts nothing, and the runner is asked to
                self.assertEqual(qa.main(["list", "--kept", "--json"]), 1)
            self.assertIn("nothing was counted here yet", said.getvalue())
            self.assertEqual((len(counted), [f.name for f in asks.iterdir()]), (1, ["measure.json"]))
        finally:
            qa.catalog, qa.now = real
            shutil.rmtree(asks, ignore_errors=True)
            for f, b in was.items():
                f.write_bytes(b) if b is not None else f.unlink(missing_ok=True)

    def test_a_run_reports_the_checks_it_began_with_and_says_when_it_looked_for_them(self):
        real, ticks = (qa.catalog, qa.run, qa.now), (f"2026-12-28T12:00:{n:02d}Z" for n in range(60))
        report = qa.DATA / "report.json"
        was = report.read_bytes() if report.exists() else None

        def run(pairs, marks, results, say, name):
            next(ticks)                                               # a long run: the clock moves while it goes
            return {"ok": 0, "bad": 0, "none": 0}
        try:
            qa.catalog, qa.run, qa.now = (lambda: next(ticks) and list(self.apps.values())), run, lambda: next(ticks)
            self.assertEqual(qa.ask("clock", None, say=lambda *_: None), 0)
            kept = qa.read(report, {})
            self.assertEqual((kept["seen"], kept["at"]), ("2026-12-28T12:00:00Z", "2026-12-28T12:00:03Z"),
                             "before it looked for the checks, and after the run")
        finally:
            qa.catalog, qa.run, qa.now = real
            report.write_bytes(was) if was is not None else report.unlink(missing_ok=True)

    def test_the_runners_node_is_no_older_than_the_newest_an_app_is_built_from(self):
        """An app's tests run on the runner's node: on Debian's 20 the driver's failed a call its own 24 has (DGO-4625)."""
        apps = HERE.parent

        def node(f):
            return [int(n) for n in re.findall(r"(?mi)^FROM\s+(?:--\S+\s+)*node:(\d+)", f.read_text(encoding="utf-8"))]
        built = {} if apps.name != "apps" else {                      # alone in an image, this folder has no app beside it
            f.relative_to(apps).as_posix(): max(n) for deep in ("*", "*/*", "*/*/*") for f in apps.glob(deep + "/Dockerfile*")
            if f.is_file() and f.parent != HERE and "node_modules" not in f.parts and (n := node(f))}
        if not built:
            self.skipTest("no app built from node sits beside this one")
        self.assertGreaterEqual(max(node(HERE / "Dockerfile"), default=0), max(built.values()),
                                f"the runner's node is older than an app's: {built}")


if __name__ == "__main__":
    unittest.main()
