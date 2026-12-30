#!/usr/bin/env python3
"""A write that is sent twice makes one item, one comment (tasks.py WRITE_KEY) — against a small Plane that answers
late, as the HP's did on 2026-12-29 (load 75-145): the write lands, its answer comes back after the client gave up.

  1. an answer that did not come in time: `http` asks again, Plane answers 409 with the first one's id, and the verb
     goes on with the item that is there — its number, not a twin;
  2. the same for a comment;
  3. a second RUN with the same key (the outbox's replay of a send that was cut) makes nothing new;
  4. two writes are two: another key, and two items of one run;
  5. a 409 that is not this write's own is still a failure, and other requests carry no key.

    python3 apps/project-pln/test_write_key.py
"""
import http.server
import importlib.util
import json
import os
import re
import sys
import threading
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ITEMS, COMMENTS, SEEN, LATE = [], [], [], {"left": 0, "by": 0.0}
LOCK = threading.Lock()


class MiniPlane(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_a):
        pass

    def say(self, code, body):
        raw = json.dumps(body).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:                            # the client gave up: what it asked for is done all the same
            pass

    def do_GET(self):
        one = re.search(r"/issues/([0-9a-f-]{36})/$", self.path)
        hit = next((i for i in ITEMS if one and i["id"] == one.group(1)), None)
        self.say(200 if hit else 404, hit or {"error": "The requested resource does not exist."})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        store = COMMENTS if self.path.endswith("/comments/") else ITEMS
        with LOCK:
            SEEN.append((self.path, body))
            same = next((x for x in store if body.get("external_id") and body.get("external_source")
                         and (x["external_id"], x["external_source"]) == (body["external_id"], body["external_source"])), None)
            if body.get("name") == "refused":
                return self.say(409, {"error": "Some other conflict", "id": str(uuid.uuid4())})
            if same:                               # Plane's own words, views/issue.py
                kind = "Work item comment" if store is COMMENTS else "Issue"
                return self.say(409, {"error": f"{kind} with the same external id and external source already exists",
                                      "id": same["id"]})
            made = {"external_id": None, "external_source": None, **body, "id": str(uuid.uuid4()), "sequence_id": len(store) + 1}
            store.append(made)
            late = LATE["left"] > 0
            LATE["left"] -= late
        if late:
            time.sleep(LATE["by"])
        return self.say(201, made)


def applier(key=""):
    """tasks.py as one run of the hook loads it: its own process, its own key."""
    os.environ.pop("PLN_WRITE_KEY", None)
    if key:
        os.environ["PLN_WRITE_KEY"] = key
    spec = importlib.util.spec_from_file_location("tasks_" + uuid.uuid4().hex, os.path.join(HERE, "tasks.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.WRITE_S = 1.5
    return m, m.Plane("k")


class OneWriteOnce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MiniPlane)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ.update(PLANE_API_URL="http://127.0.0.1:%d" % cls.srv.server_port, PLANE_LOCAL_API_TOKEN="fake",
                          PLANE_WORKSPACE="bina")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        for x in (ITEMS, COMMENTS, SEEN):
            x.clear()
        LATE.update(left=0, by=0.0)

    def test_an_item_whose_answer_came_late_is_made_once(self):
        LATE.update(left=1, by=4)
        _, p = applier()
        got = p.call("POST", "/projects/p1/issues/", {"name": "לאשר את המסך"})
        self.assertEqual(len([s for s in SEEN if s[0].endswith("/issues/")]), 2, "the client did not ask again — nothing is proved")
        self.assertEqual([i["name"] for i in ITEMS], ["לאשר את המסך"])
        self.assertEqual(got["sequence_id"], 1)    # the item that IS there, with its number

    def test_a_comment_whose_answer_came_late_is_written_once(self):
        LATE.update(left=1, by=4)
        _, p = applier()
        got = p.call("POST", "/projects/p1/issues/i12/comments/", {"comment_html": "<p>דיווח</p>"})
        self.assertEqual((len(SEEN), len(COMMENTS), got["id"]), (2, 1, COMMENTS[0]["id"]))

    def test_a_replay_with_the_same_key_makes_nothing_new(self):
        for _ in range(3):
            _, p = applier("k1")
            self.assertEqual(p.call("POST", "/projects/p1/issues/", {"name": "x"})["sequence_id"], 1)
            p.call("POST", "/projects/p1/issues/i12/comments/", {"comment_html": "y"})
        self.assertEqual((len(ITEMS), len(COMMENTS)), (1, 1))

    def test_two_writes_are_two(self):
        for key in ("k1", "k2", "", ""):
            applier(key)[1].call("POST", "/projects/p1/issues/", {"name": "same words"})
        _, p = applier("k3")                       # and one run that makes two (a batch)
        for _ in range(2):
            p.call("POST", "/projects/p1/issues/", {"name": "same words"})
        self.assertEqual(len(ITEMS), 6)

    def test_another_conflict_is_still_a_failure(self):
        _, p = applier()
        with self.assertRaises(SystemExit) as e:
            p.call("POST", "/projects/p1/issues/", {"name": "refused"})
        self.assertIn("409", str(e.exception))

    def test_only_what_makes_an_item_or_a_comment_carries_a_key(self):
        m, _ = applier()
        for method, path in (("POST", "/projects/p1/labels/"), ("POST", "/projects/p1/modules/m/module-issues/"),
                             ("POST", "/projects/p1/issues/i1/relations/"), ("PATCH", "/projects/p1/issues/i1/"), ("GET", "/projects/p1/issues/")):
            body = {"a": 1}
            self.assertIs(m.keyed(method, path, body), body, (method, path))


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False, verbosity=1).result.wasSuccessful() else 1)
