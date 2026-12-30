#!/usr/bin/env python3
"""test_herd_offices — which linked offices are the owner's own herd, compiled into computers' registry (DGO-1800).

    python3 platform/manager/test_herd_offices.py      # needs PyYAML (reconcile.py imports it)

computers keeps the whole view for a door read from a herd office and narrows every other linked office to what
it was given. An office is the herd's by its WireGuard KEY, never by its name (herd.yaml: «a client's machine may
be called `portable`») — so the registry carries each office's key and the set of keys; ids and aliases are only
said. Read as YAML, failing closed. The Go twin writes the same file, held by the render oracle
(platform/golib/compiler/render_test.go) and herdoffices_test.go — the same cases, the same JSON.
"""
import importlib.util
import json
import pathlib
import sys
import tempfile
import unittest

import yaml  # noqa: F401 — reconcile.py imports it: said here, so G72 names it NOT RUN where absent

HERE = pathlib.Path(__file__).resolve().parent
K1, K2 = "A" * 43 + "=", "+0B1Hc+7nYPESAjx/uu3JSDeuYQYadu7dvV0eb/C5B8="


def _load():
    spec = importlib.util.spec_from_file_location("reconcile_herd_offices", HERE / "reconcile.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reconcile_herd_offices"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load()

# (name, herd.yaml text, the JSON both compilers write) — herdoffices_test.go holds the same three
CASES = [
    ("each office by its key; aliases said, quoted or not, bad and repeated ones dropped; one without a key is none",
     "offices:\n"
     f"  a:\n    label: A\n    tier: base\n    wg_public_key: '{K1}'\n    aliases: ['a-1', \"a2\", BAD, a-1, 7, x/y]   # a comment\n"
     f"  b:\n    wg_public_key: {K2}\n    tier: urgent\n"
     "  nokey:\n    aliases: [portable]\n"
     "  badkey:\n    wg_public_key: 'not-a-key'\n"
     "hub: a\n",
     {"offices": {"a": {"wg_public_key": K1, "aliases": ["a-1", "a2"], "tier": "base"},
                  "b": {"wg_public_key": K2, "aliases": [], "tier": "other"}},
      "keys": sorted([K1, K2]), "consoles": {}}),
    ("a duplicate key is its last, as safe_load reads it",
     f"offices:\n  a:\n    wg_public_key: '{K1}'\n    aliases: [one]\n    aliases: [two]\n",
     {"offices": {"a": {"wg_public_key": K1, "aliases": ["two"], "tier": "other"}}, "keys": [K1], "consoles": {}}),
    ("no offices block", "hub: vps1\n", {"offices": {}, "keys": [], "consoles": {}}),
    ("an id YAML does not type as a string is no office", f"offices:\n  7:\n    wg_public_key: '{K1}'\n",
     {"offices": {}, "keys": [], "consoles": {}}),
    ("a client's console from its link door, by its id and its aliases; a door that is none, and a name of ours, give none",
     f"offices:\n  a:\n    wg_public_key: '{K1}'\nclients:\n"
     "  exw:\n    aliases: [exw-vps, BAD, exw]\n    door: https://link.willi.example.co\n"
     "  a:\n    door: https://link.other.example.co\n  nodoor:\n    herd: X\n"
     "  odd:\n    door: http://link.odd.example.co\n  path:\n    door: https://link.p.example.co/x\n",
     {"offices": {"a": {"wg_public_key": K1, "aliases": [], "tier": "other"}}, "keys": [K1],
      "consoles": {"exw": "console.willi.example.co", "exw-vps": "console.willi.example.co"}}),
    ("an office of the herd says its own console, by its id and its aliases; one that is no host is none (DGO-4754)",
     f"offices:\n  a:\n    aliases: [a-1]\n    wg_public_key: '{K1}'\n    console: console.a.example.co\n"
     f"  b:\n    wg_public_key: '{K2}'\n    console: https://console.b.example.co/\n",
     {"offices": {"a": {"wg_public_key": K1, "aliases": ["a-1"], "tier": "other"},
                  "b": {"wg_public_key": K2, "aliases": [], "tier": "other"}},
      "keys": sorted([K1, K2]), "consoles": {"a": "console.a.example.co", "a-1": "console.a.example.co"}}),
    ("not YAML", "offices: [unclosed\n", {"offices": {}, "keys": [], "consoles": {}}),
    ("an empty file (safe_load gives None)", "", {"offices": {}, "keys": [], "consoles": {}}),
]


class HerdOffices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.tmp.name)
        (self.repo / "apps" / "computers").mkdir(parents=True)
        self.keep, rc.REPO = rc.REPO, self.repo

    def tearDown(self):
        rc.REPO = self.keep
        self.tmp.cleanup()

    def herd(self, text):
        (self.repo / "apps" / "computers" / "herd.yaml").write_text(text, encoding="utf-8")
        return rc.herd_offices()

    def test_the_real_herd_is_its_offices_by_their_keys(self):
        rc.REPO = HERE.parent.parent
        got = rc.herd_offices()
        # the HP's key is `white-laptop` since the owner's msg 3674 (86de7024f); its old name still answers for it.
        # The owner's phone is the herd's by its key since msg 7990 (DGO-4050, 971d73b53): «מחשבים» keeps its whole
        # view for it, as for his computers
        self.assertEqual(sorted(got["offices"]), ["dell", "macbook", "phone", "vps1", "white-laptop"])
        self.assertIn("hp-laptop", got["offices"]["white-laptop"]["aliases"])
        self.assertEqual(got["offices"]["dell"]["aliases"], ["portable-ubuntu", "portable"])
        self.assertEqual(got["offices"]["phone"]["aliases"], ["phone-0a0b0c"])
        self.assertEqual(len(got["keys"]), 5)
        # the owner's msg 7401 (DGO-4045): what each one's silence means (a phone's is never an alert: pair_api.is_phone)
        self.assertEqual({k: o["tier"] for k, o in got["offices"].items()},
                         {"dell": "extra", "macbook": "other", "phone": "other", "vps1": "base", "white-laptop": "base"})
        self.assertEqual(got["consoles"].get("exw-vps"), "console.willi.digital-office.co.il")   # DGO-4559
        # the herd's own offices with a console on the internet (DGO-4754): where a long press sends whoever moves an app
        self.assertEqual({k: v for k, v in got["consoles"].items() if k in ("white-laptop", "hp-laptop", "vps1", "dell")},
                         {"white-laptop": "console.bina-solutions.digital-office.co.il",
                          "hp-laptop": "console.bina-solutions.digital-office.co.il",
                          "vps1": "console.staging.digital-office.co.il"})
        self.assertNotIn("portable", json.dumps(got["keys"]))   # a name is never an identity

    def test_the_cases_both_compilers_hold(self):
        for name, text, want in CASES:
            self.assertEqual(self.herd(text), want, name)

    def test_a_herd_file_that_cannot_be_read_gives_no_office(self):
        self.assertEqual(rc.herd_offices(), {"offices": {}, "keys": [], "consoles": {}})            # absent
        (self.repo / "apps" / "computers" / "herd.yaml").write_bytes(b"offices:\n  a: \xff\n")
        self.assertEqual(rc.herd_offices(), {"offices": {}, "keys": [], "consoles": {}})            # not UTF-8


if __name__ == "__main__":
    unittest.main()
