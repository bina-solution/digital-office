"""test_station.py — the computers as one walks among them in Sky City (station.py, DGO-4674), no network.

    python3 apps/computers/tests/test_station.py

Asked here: a cabinet for every computer of the herd's list and none for a name that is no address, ours before a client's; each opens its
own page; this computer goes by its name and never by «this computer»; what the light says — working, working hard, not answering, linked
and not measured — from the reads its row already makes; one computer's strange answer is its own; who asks is not held by the slow one, a
round is one at a time, and nobody is asked while nobody looks; and the hall holds them all, no two things in one place.
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import station  # noqa: E402

GOOD = {"cpu": {"percent": 40.4}, "memory": {"percent": 75.3}, "storage": {"root": {"percent": 20.5}}}


class Herd:
    def __init__(self, rows, answers, directory="/nowhere"):
        self.rows, self.answers, self.dir, self.asked = rows, answers, directory, []

    def computers(self):
        return self.rows

    def named(self):                                       # the offices the herd names: a row made with a tier here, or one of `names`
        return {**{c["office"]: c["office"] for c in self.rows if c["tier"]}, **getattr(self, "names", {})}

    def get(self, where, service, path, query=None, ttl=4.0, timeout=10.0):
        self.asked.append((where, service, path))
        got = self.answers.get((where, service), (404, None, ""))
        if callable(got):
            got = got()
        return got


def pc(where, label="", tier="", gives=("machine", "security"), **more):
    return {"where": where, "office": where if where != "local" else "hp", "label": label or where, "label_en": "", "local": where == "local", "tier": tier,
            "gives": {s: s in gives for s in ("machine", "security", "phone")}, **more}


class TheComputers(unittest.TestCase):
    def test_each_has_its_cabinet_its_name_and_its_page(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "agent-context.json"), "w", encoding="utf-8") as f:
                json.dump({"where": {"names": ["המחשב הלבן", "white"]}}, f)
            w = station.Station(Herd([pc("client", "לקוח"), pc("local", "המחשב הזה", "base"), pc("mac", "המקבוק", "other"), pc("a/../b"), pc("phone-1", "הטלפון", "other", kind="phone")], {}, d)).world()
        self.assertEqual([(p["he"], p["path"], p["on"]) for p in w["pieces"]], [("המחשב הלבן", "/c/local", "rack"), ("המקבוק", "/c/mac", "rack"), ("הטלפון", "/c/phone-1", "phone"), ("לקוח", "/c/client", "rack")])
        self.assertEqual((w["schema"], w["now"]), ("world.v1", station.NOW))
        self.assertEqual({p["id"] for p in w["pieces"]}, {r["i"] for r in w["floor"] if r["i"].startswith("pc-")})

    def test_without_a_name_it_goes_by_its_id_and_never_this_computer(self):
        self.assertEqual(station.Station(Herd([pc("local", "המחשב הזה")], {})).rows()[0]["he"], "hp")

    def test_the_hall_holds_them_and_no_two_things_stand_in_one_place(self):
        w = station.Station(Herd([pc(f"c{i}") for i in range(40)], {})).world()
        self.assertEqual(len(w["pieces"]), station.MOST)
        self.assertTrue(all(abs(r["x"]) <= 17 and abs(r["z"]) <= 11.6 for r in w["floor"]))
        self.assertEqual(len({r["i"] for r in w["floor"]}), len(w["floor"]))
        at = [(r["x"], r["z"]) for r in w["floor"]]
        self.assertEqual([(a, b) for i, a in enumerate(at) for b in at[i + 1:] if (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 < 1.3 ** 2], [])

    def test_what_the_light_says(self):
        full = {**GOOD, "storage": {"root": {"percent": 97.9}}}
        herd = Herd([pc("ok"), pc("full"), pc("dead"), pc("silent", gives=()), pc("half"), pc("old", gives=("machine",)), pc("tel", kind="phone")],
                    {("ok", "machine"): (200, GOOD, ""), ("full", "machine"): (200, full, ""), ("dead", "machine"): (504, None, ""), ("dead", "security"): (502, None, ""), ("half", "machine"): (504, None, ""), ("half", "security"): (200, {"cpu": {}}, ""),
                     ("tel", "phone"): (200, {"battery": 9, "number": "050"}, "")})
        now = station.Station(herd, lambda b: {"battery": b["battery"]}).now()["now"]
        self.assertEqual({k: v["s"] for k, v in now.items()}, {"pc-ok": "ok", "pc-full": "look", "pc-dead": "off", "pc-silent": "quiet", "pc-half": "ok", "pc-old": "quiet", "pc-tel": "look"})
        self.assertEqual(now["pc-ok"]["he"], "עובד · מעבד 40% · זיכרון 75% · דיסק 20%")
        self.assertEqual(now["pc-half"]["he"], "עובד")
        self.assertNotIn("050", json.dumps(now))

    def test_a_strange_answer_is_its_own(self):
        def boom():
            raise RuntimeError("x")
        now = station.Station(Herd([pc("bad"), pc("ok")], {("bad", "machine"): boom, ("ok", "machine"): (200, GOOD, "")})).now()["now"]
        self.assertEqual({k: v["s"] for k, v in now.items()}, {"pc-bad": "off", "pc-ok": "ok"})

    def test_who_asks_is_not_held_by_the_slow_one_and_a_round_is_one_at_a_time(self):
        gate = threading.Event()

        def slow():
            gate.wait(5)
            return 200, GOOD, ""
        herd = Herd([pc("ok"), pc("slow")], {("ok", "machine"): (200, GOOD, ""), ("slow", "machine"): slow})
        s = station.Station(herd)
        s.at = 1.0                                         # a round was made once: from here nobody waits
        t = time.time()
        s.now()
        for _ in range(5):
            s.now()
        self.assertLess(time.time() - t, 1.0)
        gate.set()
        for _ in range(100):
            if not s.busy:
                break
            time.sleep(0.02)
        self.assertEqual(len(s.now()["now"]), 2)
        self.assertEqual(len(herd.asked), 2)


class TheTanks(unittest.TestCase):
    BODY = {"cpu": {"cores": 6, "percent": 98.1}, "memory": {"total": 12547772416, "used": 9351540736}, "gpu": {"total": 4294967296, "used": 4976640},
            "storage": {"root": {"total": 1081101176832, "used": 219570868224}, "windows": {"total": 510795968512, "used": 502498304000}}}

    def test_what_a_computer_has_and_how_much_of_it_is_taken(self):
        got = {t["k"]: (t["unit"], t["of"], t["in"]) for t in station.tanks_of(self.BODY)}
        self.assertEqual(got, {"cpu": ("core", 6, 5.9), "memory": ("byte", 12547772416, 9351540736), "gpu": ("byte", 4294967296, 4976640),
                               "disk": ("byte", 510795968512, 502498304000)})       # the drive it really has, never the file that may grow
        self.assertEqual([t["k"] for t in station.tanks_of(GOOD)], [])               # per cent alone is no size
        for odd in (None, [], {"cpu": 5, "memory": {"total": "many"}}, {"memory": {"total": 0, "used": 0}, "gpu": None}):
            self.assertEqual(station.tanks_of(odd), [])

    def test_ours_alone_and_the_one_that_is_mostly_off_only_while_it_answers(self):
        rows = [pc("local", "", "base"), pc("dell", "הדל", "extra"), pc("mac", "המקבוק", "other"), pc("client", "לקוח")]
        up = {(w, "machine"): (200, self.BODY, "") for w in ("local", "client")}
        st = station.Station(Herd(rows, {**up, ("dell", "machine"): (504, None, ""), ("mac", "machine"): (502, None, "")}))
        got = st.tanks()["tanks"]
        self.assertEqual([(g["id"], g["s"], len(g["holds"])) for g in got], [("hp", "look" if station.FULL < 90 else got[0]["s"], 4), ("dell", "off", 0)])
        st.herd.answers[("mac", "machine")] = (200, self.BODY, "")
        st.at = -1e9
        st.now()
        for _ in range(100):
            if not st.busy:
                break
            time.sleep(0.02)
        self.assertEqual([g["id"] for g in st.tanks()["tanks"]], ["hp", "dell", "mac"])

    def test_a_registry_that_names_the_herd_and_not_how_critical_each_is(self):
        rows = [pc("local"), pc("white"), pc("vps1", gives=()), pc("mac"), pc("client")]
        herd = Herd(rows, {**{(w, "machine"): (200, self.BODY, "") for w in ("local", "white", "client")}, ("mac", "machine"): (502, None, "")})
        herd.names = {"hp": "dell", **{n: n for n in ("white", "vps1", "mac")}}
        self.assertEqual([(g["id"], g["s"] == "quiet", len(g["holds"])) for g in station.Station(herd).tanks()["tanks"]], [("dell", False, 4), ("white", False, 4), ("vps1", True, 0)])
        self.assertEqual(station.Station(herd).rows()[0]["he"], "Dell")              # it has no name of its own: the herd's word for it

    def test_an_office_that_declares_no_id_is_ours_only_when_the_herd_gives_it_its_machine(self):
        import json
        from herd import Herd as Real
        with tempfile.TemporaryDirectory() as d:
            def put(name, body):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    json.dump(body, f)
            put("herd.offices.json", {"offices": {"dell": {"aliases": ["portable"]}, "white": {"aliases": ["hp"]}}})
            put("remote.hp.drive.json", {"alias": "drive", "app": "drive", "remote": {"office": "hp"}})
            self.assertEqual(Real(d, {}, deployed="portable").named(), {})            # a client's, whatever it calls itself
            put("remote.hp.machine.json", {"alias": "machine", "app": "machine", "remote": {"office": "hp"}})
            self.assertEqual(Real(d, {}, deployed="portable").named(), {"dell": "dell", "portable": "dell", "white": "white", "hp": "white", "local": "dell"})
            self.assertEqual(Real(d, {}, deployed="other").named(), {})
            self.assertEqual(Real(d, {}, office="hp").named()["hp"], "white")

    def test_a_dgo_that_is_no_herd_s_shows_its_own_computer(self):
        st = station.Station(Herd([pc("local"), pc("friend")], {(w, "machine"): (200, self.BODY, "") for w in ("local", "friend")}))
        self.assertEqual([g["id"] for g in st.tanks()["tanks"]], ["hp"])

    def test_what_stopped_answering_has_no_measurement(self):
        herd = Herd([pc("local", "", "base")], {("local", "machine"): (200, self.BODY, "")})
        st = station.Station(herd)
        self.assertEqual(len(st.tanks()["tanks"][0]["holds"]), 4)
        herd.answers[("local", "machine")] = herd.answers[("local", "security")] = (504, None, "")
        st.round()
        self.assertEqual(st.tanks()["tanks"][0]["holds"], [])


if __name__ == "__main__":
    unittest.main()
