"""test_emit.py — `./dgo redis emit` writes one flow.v1 event from the host, through flowpub (no redis, no docker).

    python3 platform-base/redis/test_emit.py

Why: an app's CLI runs on the host, where flowpub cannot reach redis (DGO-1885). What is asked: the event flowpub
builds and its TTL go to redis in ONE command (a process killed between two would leave a new stream with no TTL,
which fails the deployment export); flowpub's own EXPIRE is not sent twice; the stream id is printed and the exit is
0; an event the contract refuses, or a --data that is not a JSON object, is 2 and sends nothing; redis away is 1;
the password never reaches a command line (it is flow.cli's stdin, not an argument here).
"""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["FLOW_CONTAINER"] = "redis-test"
os.environ["FLOW_PW"] = "pw-never-an-argument"
import flow      # noqa: E402
import flowpub   # noqa: E402
import emit      # noqa: E402


class Emit(unittest.TestCase):
    def setUp(self):
        self.calls, self.answer, self.raises = [], '"1795645318108-0"', None
        self.real = emit.flow.cli

        def cli(*args, timeout=30):
            self.calls.append(args)
            if self.raises:
                raise self.raises
            return self.answer
        emit.flow.cli = cli

    def tearDown(self):
        emit.flow.cli = self.real

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = emit.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_one_command_carries_the_event_and_its_ttl(self):
        rc, out, _ = self.run_main(["project-pln", "task.done", "DGO-1 → הושלם", "--data", '{"ref": "DGO-1"}',
                                    "--link", "https://c/go/DGO-1"])
        self.assertEqual((rc, out.strip()), (0, "1795645318108-0"))
        self.assertEqual(len(self.calls), 1, "the EXPIRE publish_now sends next is not a second command")
        call = self.calls[0]
        self.assertEqual(call[:2], ("EVAL", emit.LUA_WITH_TTL))
        self.assertEqual(call[2:5], ("1", "dgo:flow:project-pln", str(flowpub.TTL_S)))
        sent = list(call[5:])
        self.assertEqual(sent[:6], ["XADD", "dgo:flow:project-pln", "MAXLEN", "~", str(flowpub.MAXLEN), "*"])
        fields = dict(zip(sent[6::2], sent[7::2]))
        self.assertEqual((fields["type"], fields["title"], fields["app"], fields["link"]),
                         ("task.done", "DGO-1 → הושלם", "project-pln", "https://c/go/DGO-1"))
        self.assertNotIn("pw-never-an-argument", " ".join(map(str, call)))

    def test_the_contract_refuses_before_anything_is_sent(self):
        for argv in (["Not An App", "task.done", "x"], ["project-pln", "nodot", "x"]):
            self.assertEqual(self.run_main(argv)[0], 2, argv)
        self.assertEqual(self.calls, [])

    def test_data_must_be_a_json_object(self):
        for data in ("not json", "[1, 2]"):
            self.assertEqual(self.run_main(["project-pln", "task.done", "x", "--data", data])[0], 2)
        self.assertEqual(self.calls, [])

    def test_redis_away_is_one(self):
        self.raises = flow.FlowError("redis did not answer")
        self.assertEqual(self.run_main(["project-pln", "task.done", "x"])[0], 1)
        self.raises, self.answer = None, ""                      # redis-cli timed out
        self.assertEqual(self.run_main(["project-pln", "task.done", "x"])[0], 1)
        self.answer = "OOM command not allowed when used memory > 'maxmemory'."   # not JSON: not sent, not refused
        self.assertEqual(self.run_main(["project-pln", "task.done", "x"])[0], 1)

    def test_usage(self):
        self.assertEqual(self.run_main(["project-pln", "task.done"])[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
