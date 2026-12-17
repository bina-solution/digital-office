"""test_dbstats.py — Plane's database is analyzed after every start and once a day (DGO-3095), with no network.

    python3 apps/project-pln/test_dbstats.py

Why: stale planner statistics made one page of DGO's work items cost the database 4.2–5.3 s instead of 0.26–0.38 s
(dbstats.py says how it was measured). Asked here: one ANALYZE, in autocommit, on DATABASE_URL; a database not up yet
is waited for and asked again; one that never answers is said once, by the error's type, and the run exits 1; no
DATABASE_URL is nothing analyzed and no failure; neither the address nor an error's text is ever printed; supervisord
runs it after the migrator, then once a day, and the image carries it.
"""
import contextlib
import importlib.util
import io
import os
import re
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SECRET = "postgresql://plane:s3cret-pass@plane-db:5432/plane"


def load():
    spec = importlib.util.spec_from_file_location("dbstats_under_test", os.path.join(HERE, "dbstats.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Conn:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql):
        self.log.append(sql)


class DbStats(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.sql, self.calls, self.slept = [], [], []

    def run_main(self, fail_first=0, env=None):
        def connect(url, **kw):
            self.calls.append((url, kw))
            if len(self.calls) <= fail_first:
                raise ConnectionError(f"connection to {SECRET} failed")
            return Conn(self.sql)
        out = io.StringIO()
        with mock.patch.dict(os.environ, env if env is not None else {"DATABASE_URL": SECRET}, clear=True), \
                contextlib.redirect_stdout(out):
            rc = self.m.main(connect=connect, sleep=self.slept.append)
        return rc, out.getvalue()

    def test_one_analyze_in_autocommit_on_the_database_url(self):
        rc, out = self.run_main()
        self.assertEqual((rc, self.sql), (0, ["ANALYZE"]))
        self.assertEqual(self.calls[0][0], SECRET)
        self.assertTrue(self.calls[0][1].get("autocommit"), "ANALYZE of the whole database runs outside a transaction")
        self.assertRegex(out, r"^dbstats: ANALYZE in \d+\.\ds\n$")

    def test_a_database_still_starting_is_waited_for(self):
        rc, out = self.run_main(fail_first=3)
        self.assertEqual((rc, self.sql, len(self.calls)), (0, ["ANALYZE"], 4))
        self.assertEqual(self.slept, [self.m.WAIT_S] * 3)

    def test_a_database_that_never_answers_is_said_once_by_type(self):
        rc, out = self.run_main(fail_first=10 ** 6)
        self.assertEqual((rc, self.sql, len(self.calls)), (1, [], self.m.TRIES))
        self.assertIn("ConnectionError", out)
        self.assertEqual(out.count("\n"), 1)

    def test_no_secret_is_ever_printed(self):
        for fail in (0, 2, 10 ** 6):
            self.calls.clear()
            _, out = self.run_main(fail_first=fail)
            self.assertNotIn("s3cret", out)
            self.assertNotIn("plane-db", out)

    def test_no_database_url_is_nothing_analyzed(self):
        rc, out = self.run_main(env={})
        self.assertEqual((rc, self.calls), (0, []))
        self.assertIn("nothing analyzed", out)

    def test_supervisord_runs_it_after_the_migrator_then_daily_and_the_image_has_it(self):
        conf = open(os.path.join(HERE, "supervisor.conf"), encoding="utf-8").read()
        prog = re.search(r"^\[program:dbstats\]\n(.*?)(?=^\[|\Z)", conf, re.M | re.S)
        self.assertIsNotNone(prog, "supervisor.conf declares [program:dbstats]")
        body = prog.group(1)
        cmd = re.search(r"^command=(.*)$", body, re.M).group(1)
        self.assertIn("python3 /app/dbstats.py", cmd)
        first = re.search(r"sleep (\d+);", cmd)
        self.assertTrue(first and 30 <= int(first.group(1)) <= 600, "it waits for the migrator before the first run")
        self.assertRegex(cmd, r"sleep 86400\"?$", "then once a day")
        self.assertRegex(body, r"(?m)^autorestart=true$", "supervisord starts it again after the day")
        docker = open(os.path.join(HERE, "Dockerfile"), encoding="utf-8").read()
        self.assertRegex(docker, r"(?m)^COPY dbstats\.py /app/dbstats\.py$")


if __name__ == "__main__":
    unittest.main(verbosity=2)
