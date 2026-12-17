#!/usr/bin/env python3
"""The group a posted answer is announced for (say_group.group_id, DGO-2790), without Telegram or redis:
    python3 apps/azaria-group/relay/test_say_group_id.py
Measured on Examplen 2026-12-03: a session with no checkout posted with `docker exec azaria-group-relay … say_group.py
--announce`, past the hook that sets AZARIA_GROUP_CHAT_ID — and none of its answers reached the group's stream."""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import say_group     # noqa: E402

GROUP = "-1005661411437"


def settings(group):
    fake = types.ModuleType("server")
    fake.load_settings = lambda: {"group": group}
    return fake


class GroupIdTests(unittest.TestCase):
    def gid(self, env, server):
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.dict(sys.modules, {"server": server}):
            if "AZARIA_GROUP_CHAT_ID" not in env:
                os.environ.pop("AZARIA_GROUP_CHAT_ID", None)
            return say_group.group_id()

    def test_the_hooks_group_wins(self):
        self.assertEqual(self.gid({"AZARIA_GROUP_CHAT_ID": GROUP}, settings({"chat_id": "-100999"})), GROUP)

    def test_past_the_hook_the_apps_settings_name_the_group(self):
        # Examplen's answers: `docker exec … say_group.py --announce`, no AZARIA_GROUP_CHAT_ID
        self.assertEqual(self.gid({}, settings({"chat_id": GROUP, "source": "bot"})), GROUP)

    def test_a_blank_hook_value_falls_to_the_settings(self):
        self.assertEqual(self.gid({"AZARIA_GROUP_CHAT_ID": " "}, settings({"chat_id": GROUP})), GROUP)

    def test_no_group_chosen_is_none(self):
        self.assertEqual(self.gid({}, settings({"chat_id": ""})), "")

    def test_settings_that_cannot_be_read_are_none(self):
        broken = types.ModuleType("server")
        broken.load_settings = mock.Mock(side_effect=OSError("no /data"))
        self.assertEqual(self.gid({}, broken), "")

    def test_announce_hands_the_group_to_the_echo(self):
        got = {}
        fake_bs = types.ModuleType("botsource")
        fake_bs.echo = lambda res, gid, redis_fn=None: got.setdefault("gid", gid) and ""
        fake_desk = types.ModuleType("desk")
        fake_desk._redis = lambda: None
        with mock.patch.dict(sys.modules, {"botsource": fake_bs, "desk": fake_desk}), \
                mock.patch.object(say_group, "group_id", lambda: GROUP):
            self.assertEqual(say_group.announce({"chat": {"id": int(GROUP)}}), "")
        self.assertEqual(got["gid"], GROUP)


if __name__ == "__main__":
    unittest.main()
