#!/usr/bin/env python3
"""Every relay test imports tests_offline (directly, or through test_desk.py) before anything of the relay's own
(DGO-3338): 2026-12-14 02:31Z, relay tests run in the relay's container opened real Claude Desktop sessions on
production with fixture words — a file without the guard is the next one that could."""
import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
#: the modules beside this file (and the app's server/), whose constants an import reads from the environment
LOCAL = {f[:-3] for f in os.listdir(HERE) if f.endswith(".py")} | {"server", "look", "grade"}


def first_local_import(path: str) -> str:
    """The first module of this app a test file imports at its top level ("" for none) — module constants such as
    commands.VAULT are read from the environment at that import, so the guard must come before it (the second reader)."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        names = [a.name.split(".")[0] for a in node.names] if isinstance(node, ast.Import) else (
            [node.module.split(".")[0]] if isinstance(node, ast.ImportFrom) and node.module and not node.level else [])
        hit = [n for n in names if n in LOCAL]
        if hit:
            return hit[0]
    return ""


class GuardIsFirst(unittest.TestCase):
    def test_every_relay_test_imports_the_guard_before_the_relay(self):
        wrong = {}
        for name in sorted(os.listdir(HERE)):
            if name.startswith("test_") and name.endswith(".py") and name != os.path.basename(__file__):
                first = first_local_import(os.path.join(HERE, name))
                if first not in ("tests_offline", ""):
                    wrong[name] = first
        self.assertEqual(wrong, {}, "these relay tests import the relay before the guard: they could reach a real "
                                    "door, vault, bot or settings file")

    def test_the_guard_takes_every_real_address_away(self):
        import tests_offline  # noqa: F401
        self.assertEqual((os.environ["AGENT_URL"], os.environ["CONNECTIONS_URL"]), (tests_offline.CLOSED,) * 2)
        for name in ("ROUTE_AGENT_URL", "AZARIA_GROUP_BOT_TOKEN", "TELEGRAM_GROUP", "AZARIA_GROUP_CHAT_ID"):
            self.assertNotIn(name, os.environ, name)


if __name__ == "__main__":
    unittest.main()
