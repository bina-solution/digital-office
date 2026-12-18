"""test_tasks_identity.py — whose Plane account a `tasks` command runs as when no `--as` is given (DGO-3629).

    python3 apps/project-pln/test_tasks_identity.py

The owner, msg 5683: Azaria answers in her own account, not in his. So an agent's WRITE (a comment, a new item, a
state) goes out as the agent's account when the office has one; a READ keeps the office's account (`list` with no
project is «what is mine», and that stays the owner's), and so does `take`, which assigns to whoever runs it. An
office with no agent account writes as before and says so. No network: the vault is faked.
"""
import contextlib
import importlib.util
import io
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.update(TASKS_CACHE=os.path.join(tempfile.mkdtemp(), "cache.json"), PLANE_LOCAL_API_TOKEN="fake",
                  PLANE_WORKSPACE="bina")
os.environ.pop("PLANE_API_URL", None)
os.environ.pop("PLANE_AGENT_AS", None)      # AGENT_AS is read when tasks.py loads: these tests name «azaria»
SPEC = importlib.util.spec_from_file_location("tasks_identity_mod", os.path.join(HERE, "tasks.py"))
t = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(t)


class Identity(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.answer = ({"secret": {"token": "agent-token"}}, 200)
        self._http, self._remote = t.http, t.REMOTE
        t.REMOTE = False
        t._AGENT_CHOSEN.clear()

        def fake(method, url, *a, **k):
            self.asked.append(url)
            return self.answer
        t.http = fake

    def tearDown(self):
        t.http, t.REMOTE = self._http, self._remote

    def test_a_write_goes_out_as_the_agents_account(self):
        for verb in ("comment", "new", "done", "start", "edit", "attach", "label", "batch"):
            self.assertEqual(t.default_identity(verb), "azaria", verb)
        self.assertEqual(len(self.asked), 1, "one vault read for the whole process (a batch's actions share it)")
        self.assertTrue(self.asked[0].endswith("/plane_local_api_token-azaria/secret"))

    def test_a_read_and_take_keep_the_offices_account_and_ask_nothing(self):
        for verb in ("list", "show", "take"):
            self.assertEqual(t.default_identity(verb), "local", verb)
        self.assertEqual(self.asked, [])

    def test_an_office_with_no_agent_account_writes_as_before_and_says_so(self):
        self.answer = ({}, 404)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(t.default_identity("comment"), "local")
            self.assertEqual(t.default_identity("done"), "local")
        self.assertIn("has no Plane account for the agent", err.getvalue())
        self.assertEqual(err.getvalue().count("[project-pln]"), 1, "the fallback is said once")

    def test_a_vault_that_does_not_answer_is_said_as_that(self):
        self.answer = (None, 503)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(t.default_identity("comment"), "local")
        self.assertIn("the vault did not answer (HTTP 503)", err.getvalue())

    def test_a_linked_office_asks_no_vault(self):
        t.REMOTE = True
        self.assertEqual(t.default_identity("comment"), "local")
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
