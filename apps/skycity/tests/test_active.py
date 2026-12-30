"""Who is at an app now, as its desk says it (DGO-4678): the agent by the verb he ran, a person by what his own page has open."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from active import WITHIN, Active, names  # noqa: E402

HERD = [{"id": "hp", "apps": [{"id": i} for i in ("plane.hp", "drive.hp", "computers.hp", "telegram.hp")]}, {"id": "dell", "apps": [{"id": "skycity"}, {"id": "mail"}]}]


class At(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.now = Path(d.name), 1_798_000_000.0
        for app, alias in (("project-pln", "plane"), ("drive", "drive"), ("drive", "recorder"), ("computers", "computers"), ("telegram", "telegram")):
            (self.dir / f"remote.hp.{alias}.json").write_text(json.dumps({"app": app, "alias": alias}))
        (self.dir / "remote.hp.half.json").write_text('{"app": "ha')
        self.a = Active("hp", self.dir, lambda: self.now)

    def ran(self, command, ago=0.0, **more):
        at = datetime.fromtimestamp(self.now - ago, timezone.utc).isoformat().replace("+00:00", "Z")
        return {"type": "tool.call", "name": "Bash", "at": at, "args": {"command": command}, **more}

    def told(self, you="", guests=()):
        return self.a.told(you, list(guests), HERD)

    def test_an_app_is_called_what_its_desk_is_called(self):
        n = names("hp", self.dir)
        self.assertEqual((n["project-pln"], n["plane"], n["drive"], n["recorder"]), ("plane.hp", "plane.hp", "drive.hp", "recorder.hp"))
        (self.dir / "office.apps.json").write_text(json.dumps({"apps": [{"app": "project-pln", "alias": "plane"}, {"app": "x"}]}))
        self.assertEqual(names("", self.dir), {"project-pln": "plane", "plane": "plane"})
        self.assertEqual(names("", self.dir / "none"), {})

    def test_an_agent_is_at_the_app_whose_verb_he_ran_for_ten_minutes(self):
        self.a.read("s1", [self.ran("cd /x; timeout 60 ./dgo project-pln tasks show DGO-1", 130)])
        self.a.read("s2", [self.ran("/home/o/MyDGO/dgo project-pln tasks list | head", 200), self.ran("./dgo telegram list", 40)])
        self.assertEqual(self.told(), {"plane.hp": [{"n": 2, "ago": 130}], "telegram.hp": [{"n": 1, "ago": 40}]})
        self.now += WITHIN - 100
        self.assertEqual(self.told(), {"telegram.hp": [{"n": 1, "ago": 540}]})
        self.now += 100
        self.assertEqual((self.told(), self.a.did), ({}, {}))

    def test_what_is_not_an_act_in_an_app_puts_nobody_at_it(self):
        self.a.read("s1", [self.ran("vi apps/drive/app.py"), self.ran("dgo run; dgo apps up drive; mydgo drive"), self.ran("grep -rn './dgo drive ls' apps/ # and ./dgo drive ls"), self.ran('git commit -m "it\'s ./dgo drive ls \\" now"'), self.ran("./x ssh dell 'cd o && ./dgo drive ls'"),
                           self.ran("cat > f <<'E'\n./dgo drive rm all\nE\n"),
                           self.ran("./dgo drive ls", WITHIN + 5), {**self.ran("./dgo drive ls"), "at": None}, {**self.ran("./dgo drive ls"), "type": "tool.result"}, {"type": "tool.call", "args": {"command": 7}}, {"type": "tool.call"}])
        self.assertEqual(self.told(), {})

    def test_a_person_is_at_what_his_page_has_open_and_then_for_ten_minutes_more(self):
        self.a.came("person85@example.com", "drive.hp~0,mail~240")
        self.now += 5
        self.a.came("person85@example.com", "")              # his telephone, where nothing is open
        self.assertEqual(self.told("person85@example.com"), {"drive.hp": [{"who": "dana", "ago": 5, "you": True}], "mail": [{"who": "dana", "ago": 245, "you": True}]})
        self.assertEqual(self.told("noam")["drive.hp"], [{"who": "dana", "ago": 5}])
        self.now += WITHIN
        self.assertEqual(self.told(), {})
        self.a.came("noam", "")
        self.assertEqual(self.a.open, {})

    def test_a_page_writes_no_word_of_its_own_on_a_desk(self):
        self.a.came("", "drive.hp~0")
        self.a.came("dana", "nosuch.hp~0,<b>x</b>~0,drive.hp~-4,mail~9999,drive.hp~1x,a b~0," + ",".join(["mail~0"] * 9))
        self.assertEqual(self.told(), {})
        self.assertEqual(self.a.told("", [], None), {}, "nothing is said before the herd is known")

    def test_whoever_is_known_by_name_on_an_app_of_ours_is_at_it_too_and_once(self):
        self.a.came("person85@example.com", "drive.hp~90")
        (self.dir / "office.apps.json").write_text(json.dumps({"apps": [{"app": "mailer", "alias": "mail"}]}))
        at = lambda who, app, of, ago, last=0, **more: {"who": who, "app": app, "of": of, "last": last, "pages": [{"site": "x", "path": "", "ago": ago, **more}]}      # noqa: E731
        g = [at("dana", "drive", "hp", 20, 1), at("", "mailer", "", 3), at("noam", "", "", 1), at("ruth", "mailer", "", WITHIN + 9), at("noam", "mailer", "", 2, did="knock"), at("noam", "mailer", "", 2, did="file"), at("azaria", "mailer", "", 2), {"who": "noam", "app": "mailer", "of": "", "last": 1}]
        self.assertEqual(self.told("", g), {"drive.hp": [{"who": "dana", "ago": 20}]})
        self.a.read("s1", [self.ran("./dgo drive ls", 20)])
        self.assertEqual(self.told("", g)["drive.hp"], [{"who": "dana", "ago": 20}, {"n": 1, "ago": 20}], "a person before the agent")
        self.assertEqual(self.told("", [at("noam", "mailer", "", 480, 0, did="page")]).get("mail"), [{"who": "noam", "ago": 480}], "when that page was opened, and not when he last did anything; by the name of its desk")
        self.a.came("azaria", "mail~0")
        self.assertNotIn("mail", self.told(), "the agent's own browser is no person")


if __name__ == "__main__":
    unittest.main()
