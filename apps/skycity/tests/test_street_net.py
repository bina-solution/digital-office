"""This organisation on the shared street, against the network itself (apps/skycity-net), each through its own code.
    python3 apps/skycity/tests/test_street_net.py"""
import json
import stat
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "skycity-net")]
import net  # noqa: E402
import server  # noqa: E402
import street_net  # noqa: E402
from street_net import Refused, StreetNet, front  # noqa: E402

HERD = [{"apps": [{"name": "יומן", "name_en": "Calendar", "icon": "calendar"}, {"name": "קלוד של לקוח", "name_en": "A client's", "icon": "bot"}]},
        {"apps": [{"name": "\u200fיומן ", "name_en": " ", "icon": "calendar"}, {"name": "\u200f", "name_en": "", "icon": ""}]}]
DOOR = "console.bina.example/skycity.old"


def silent(*_a, **_k):
    raise Refused("URLError")


class Street(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.net = server.NET = net.Net(self.root / "net.json")
        server.CAME.clear()
        s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.url, self.clock = f"http://127.0.0.1:{s.server_port}", [5000.0]

    def dgo(self, name, **more):
        return StreetNet(self.url, self.root / name / "net" / "account.json", **{"herd": lambda: HERD, "now": lambda: self.clock[0], **more})

    def test_two_organisations_and_what_each_sees(self):
        a, b = self.dgo("a"), self.dgo("b")
        self.assertEqual((a.beat(), a.neighbours(), a.number(), self.net.of), (240, [], None, {}), "nobody asked to be seen, and somebody is")
        got = a.act({"act": "publish", "id": "bina", "he": "בינה פתרונות", "en": "BINA Solutions", "apps": ["יומן", "אין כזה"], "door": DOOR})
        self.assertEqual((got["published"], got["open"], got["plot"], "key" in got), (True, False, None, False))
        self.assertEqual([x["he"] for x in got["front"]], ["יומן", "קלוד של לקוח"], "each name once, and what he may pick from")
        b.act({"act": "publish", "id": "exw", "he": "EXW"})
        self.net.open("bina")
        self.net.open("exw")
        a.beat(), b.beat()
        self.assertEqual((a.number(), b.number()), (1, 2))
        [other] = a.neighbours()
        self.assertEqual((other["id"], other["no"], other["plot"], other["up"], other["apps"], other["door"]), ("exw", 2, 2, True, [], ""), "it chose to show its name alone")
        [other] = b.neighbours()                           # number 1 is where whoever looks lives: here it stands on a free plot, and its number is its own
        self.assertEqual((other["id"], other["no"], other["plot"], [x["name"] for x in other["apps"]], other["door"]), ("bina", 1, 2, ["יומן"], DOOR), "a name he did not pick went out")
        self.assertEqual([(h["id"], h["plot"]) for h in b.state()["street"]], [("bina", 1), ("exw", 2)])
        a.act({"act": "hide"})
        b.beat()
        self.assertEqual((b.neighbours(), a.state()["published"], a.state()["plot"]), ([], False, 1))
        a.act({"act": "leave"})
        self.assertEqual((a.me, list(self.net.of)), ({}, ["exw"]))

    def test_its_account_is_kept_and_its_key_is_nobodys_to_read(self):
        a = self.dgo("a")
        a.act({"act": "publish", "id": "bina", "he": "בינה", "apps": ["יומן"]})
        self.assertEqual(stat.S_IMODE(a.file.stat().st_mode), 0o600)
        self.assertNotIn(a.me["key"], json.dumps(a.state()))
        herd = [None]                                      # the server rose again, and the herd was not read yet: the same account, and the front keeps its names
        again = self.dgo("a", herd=lambda: herd[0])
        self.net.open("bina")
        self.assertEqual(again.beat(), 60, "it is said again soon, with the names")
        self.assertEqual((again.number(), self.net.city()[0]["up"], [x["he"] for x in self.net.city()[0]["apps"]]), (1, True, ["יומן"]))
        herd[0] = HERD[1:]
        self.assertEqual(again.beat(), 240)
        third = self.dgo("a", ask=silent)
        third.beat()
        self.assertEqual(third.number(), 1, "the sign over the door waited for the network")
        self.net.close("bina")
        again.beat()
        self.assertEqual((again.number(), self.dgo("a").number()), (None, None), "it says a number that is no longer its own")

    def test_an_account_that_was_removed_there_is_cleared_here(self):
        a = self.dgo("a")
        a.act({"act": "publish", "id": "bina", "he": "בינה"})
        self.net.leave("bina")
        self.assertFalse(a.state()["lost"])
        a.beat()                                           # nothing opens by itself: the account is still here, and an admin reads why
        self.assertTrue(a.state()["lost"])
        with self.assertRaises(Refused) as e:
            a.act({"act": "publish", "he": "בינה"})
        self.assertEqual((e.exception.code, bool(a.me)), (401, True))
        got = a.act({"act": "leave"})
        self.assertEqual((a.me, got["id"], got["lost"]), ({}, None, False))
        a.act({"act": "publish", "id": "bina", "he": "בינה"})
        self.assertIn("bina", self.net.of)

    def test_what_the_network_refused_is_not_kept(self):
        self.net.join({"id": "bina", "he": "אחר"})
        a = self.dgo("a")
        for d in ({"act": "publish", "id": "bina", "he": "בינה"}, {"act": "publish", "id": "x!", "he": "בינה"}, {"act": "hide"}, {"act": "paint"}, {}):
            with self.assertRaises(Refused, msg=d):
                a.act(d)
        self.assertEqual((a.me, a.file.exists()), ({}, False))
        a.act({"act": "publish", "id": "bina-2", "he": "\u200fבינה "})
        self.assertEqual(a.me["he"], "בינה", "a mark nobody sees, and it was refused for it")
        for d in ({"door": "javascript:x"}, {"he": " ", "id": "x"}):
            try:
                a.act({"act": "publish", "he": "אחר", **d})
            except Refused:
                pass
        self.assertEqual((a.me["he"], a.me["door"]), ("בינה", ""))

    def test_a_network_that_is_silent(self):
        a, b = self.dgo("a"), self.dgo("b")
        b.act({"act": "publish", "id": "exw", "he": "EXW"})
        self.net.open("exw")
        a.beat()
        self.assertTrue(a.neighbours()[0]["up"])
        a.ask = silent
        self.clock[0] += 901
        self.assertEqual((a.beat(), [h["up"] for h in a.neighbours()], a.state()["reached"]), (60, [False], False), "its lamps burn, and nobody heard of it")
        self.assertEqual(StreetNet("", self.root / "c", ask=silent).beat(), 3600)

    def test_what_the_street_says_is_taken_only_as_far_as_it_is_one(self):
        good = {"id": "exw", "plot": 9, "he": "EXW", "up": 1, "door": "javascript:alert(1)", "apps": [{"he": "x"}, 7, {"he": ["x"]}, {"he": "\ud800"}, {"he": "a\u202eb"}]}
        a = self.dgo("a", ask=lambda *_a, **_k: {"houses": [good, 7, {}, {**good, "plot": True}, {**good, "he": "x" * 99}, {**good, "he": "\ud800"}, {**good, "id": None}]})
        a.look()
        self.assertEqual(a.neighbours(), [{"id": "exw", "plot": 2, "no": 9, "he": "EXW", "en": "EXW", "up": False, "apps": [{"id": "exw:0", "name": "x", "name_en": "x", "icon": ""}], "door": ""}])
        json.dumps(a.neighbours(), ensure_ascii=False).encode()
        a.ask = lambda *_a, **_k: {"houses": [{**good, "id": f"o{n}", "plot": n + 1} for n in range(12)]}
        a.look()
        self.assertEqual(sorted(h["plot"] for h in a.neighbours()), [2, 3, 4, 5, 6, 8], "two houses on one plot, or one on none")

    def test_the_two_apps_say_a_door_and_a_front_alike(self):
        self.assertEqual((street_net.DOOR.pattern, street_net.APPS), (net.DOOR.pattern, net.APPS))
        self.assertIsNone(front(None))


if __name__ == "__main__":
    unittest.main()
