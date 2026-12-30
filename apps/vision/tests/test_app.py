"""app.py over real sockets, with the document engine stood in for: the reading, the refusals, what is never written down.

    python3 apps/vision/tests/test_app.py        (standard library; no container, no network)
"""
import http.client
import json
import logging
import pathlib
import socket
import sys
import threading
import time
import unittest

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from vision import app  # noqa: E402

PDF, PNG = b"%PDF-1.7 x", b"\x89PNG\r\n\x1a\n x"
MD5 = "a" * 32
READ = {"file_hash": MD5, "ocr_n_words": 3, "ocr_engine": "pdf_textlayer",
        "ocr_json": {"fullTextAnnotation": {"text": "חשבונית של דנה"}, "textAnnotations": [{"description": "אחר"}]}}


class Fake:
    """The engine: `answers` in order, the last for ever. `gate` holds an answer until the test lets it go."""

    def __init__(self):
        self.asked, self.answers, self.gate = [], [(200, READ)], threading.Event()
        self.gate.set()

    def ask(self, method, path, body=None, kind="", timeout=None):
        self.asked.append((method, path, b"".join(body) if isinstance(body, list) else body, kind))
        self.gate.wait(10)
        got = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(got, Exception):
            raise got
        return got[0], "application/json", got[1] if isinstance(got[1], bytes) else json.dumps(got[1]).encode()

    def up(self):
        return True


class Flow:
    def __init__(self):
        self.events = []

    def span_start(self, a, kind, title, data=None):
        self.events.append((a, f"{kind}.started", title, data))
        return "s1", 0, None

    def span_end(self, a, kind, title, sid, t0, failed, data=None):
        self.events.append((a, f"{kind}.{'failed' if failed else 'ended'}", title, data))

    def stats(self):
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        self.engine, self.flow = Fake(), Flow()
        app.flowpub, app.WAIT_BUSY = self.flow, 0.01
        self.server = app.serve(self.engine, 0, "127.0.0.1")
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.engine.gate.set()
        self.server.shutdown()
        self.server.server_close()

    def raw(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read(), r.headers

    def doc(self, method, path, body=None, **headers):
        status, answer, _ = self.raw(method, path, body, **headers)
        return status, json.loads(answer)

    def until(self, true, what):
        for _ in range(300):
            if true():
                return
            time.sleep(0.02)
        self.fail(what)


class Read(Base):
    def test_a_document_is_answered_at_once_and_read_after(self):
        self.engine.gate.clear()
        status, job = self.doc("POST", "/read", PDF)
        self.assertEqual((status, job["status"], job["kind"]), (202, "reading", "pdf"))
        self.assertNotIn("text", self.doc("GET", "/jobs")[1]["jobs"][0])
        self.engine.gate.set()
        self.until(lambda: self.doc("GET", "/job?id=" + job["id"])[1]["status"] == "done", "it was not read")
        got = self.doc("GET", "/job?id=" + job["id"])[1]
        self.assertEqual((got["text"], got["words"], got["file_id"]), ("חשבונית של דנה", 3, MD5))

    def test_a_form_and_the_bare_file_are_the_same_file(self):
        form = b'--x\r\nContent-Disposition: form-data; name="file"; filename="dana.png"\r\n\r\n' + PNG + b"\r\n--x--\r\n"
        for body, head in ((PNG, {}), (form, {"Content_Type": "multipart/form-data; boundary=x"})):
            status, job = self.doc("POST", "/read?wait=1", body, **head)
            self.assertEqual((status, job["status"], job["kind"], job["bytes"]), (200, "done", "picture", len(PNG)))
            self.assertIn(PNG + b"\r\n--", self.engine.asked[-1][2])

    def test_a_full_engine_is_waited_for(self):
        self.engine.answers = [(429, {}), (429, {}), (200, READ)]
        self.assertEqual(self.doc("POST", "/read?wait=1", PDF)[1]["status"], "done")
        self.assertEqual(len(self.engine.asked), 3)

    def test_a_failure_is_said(self):
        for answer, error in ((TimeoutError(), "timeout"), (ConnectionRefusedError(), "engine does not answer"),
                              ((500, {"error": "words of the document"}), "engine 500"),
                              ((200, {"error": "Unsupported file type"}), "engine refused the file"), ((200, []), "engine refused the file"), ((200, b"<html>"), "engine answer is not JSON")):
            self.engine.answers = [answer]
            status, job = self.doc("POST", "/read?wait=1", PDF)
            self.assertEqual((status, job["status"], job["error"], job["text"]), (502, "failed", error, None))

    def test_the_text_of_the_words_when_there_is_no_whole_one(self):
        self.engine.answers = [(200, {**READ, "ocr_json": {"textAnnotations": [{"description": " שלום \n"}, {"description": "x"}]}})]
        self.assertEqual(self.doc("POST", "/read?wait=1", PDF)[1]["text"], "שלום")
        self.engine.answers = [(200, {"file_hash": MD5, "ocr_json": {}})]
        self.assertEqual(self.doc("POST", "/read?wait=1", PDF)[1]["text"], "")

    def test_the_engine_and_the_kept_reading_are_the_callers_to_choose(self):
        self.doc("POST", "/read?wait=1&engine=google&again=1", PDF)
        self.assertEqual(self.engine.asked[-1][1], "/documentOcr?ocr_engine=google&cache=false")
        self.assertEqual(self.doc("POST", "/read?engine=other", PDF)[0], 400)

    def test_what_is_refused(self):
        self.assertEqual(self.doc("POST", "/read", b"")[0], 400)
        self.assertEqual(self.doc("POST", "/read?name=a.pdf", b"MZ program")[0], 415)
        for other in (b"RIFF\0\0\0\0WEBPVP8 ", b"II*\0 tif", b"BM bitmap"):      # the engine answers these with an empty 200
            self.assertEqual(self.doc("POST", "/read", other)[0], 415)
        self.assertEqual(self.doc("GET", "/job?id=vi_none")[0], 404)
        self.assertEqual(self.engine.asked, [])

    def test_the_fourth_waits_and_a_stopped_one_makes_room(self):
        self.engine.gate.clear()
        ids = [self.doc("POST", "/read", PDF)[1]["id"] for _ in range(app.MAX_ACTIVE)]
        status, _, head = self.raw("POST", "/read", PDF)
        self.assertEqual((status, head["Retry-After"]), (429, "5"))
        self.assertEqual(self.doc("POST", "/cancel?id=" + ids[0])[0], 200)
        self.assertEqual(self.doc("POST", "/read", PDF)[0], 202)
        self.engine.gate.set()
        self.until(lambda: self.doc("GET", "/health")[1]["reading"] == 0, "it still reads")
        self.assertEqual(self.doc("GET", "/job?id=" + ids[0])[1]["status"], "cancelled")
        self.assertIsNone(self.doc("GET", "/job?id=" + ids[0])[1]["text"])

    def test_a_stopped_one_is_not_asked_again(self):
        app.WAIT_BUSY = 0.3
        self.engine.answers = [(429, {}), (200, READ)]
        job = self.doc("POST", "/read", PDF)[1]
        self.until(lambda: self.engine.asked, "the engine was not asked")
        self.doc("POST", "/cancel?id=" + job["id"])
        self.until(lambda: self.server.RequestHandlerClass.reader.working == 0, "it still works")
        self.assertEqual(len(self.engine.asked), 1)

    def test_stopping_does_not_pile_work_on_the_engine(self):
        self.engine.gate.clear()
        for _ in range(2 * app.MAX_ACTIVE):
            status, job = self.doc("POST", "/read", PDF)
            self.assertEqual(status, 202)
            self.doc("POST", "/cancel?id=" + job["id"])
        self.assertEqual(self.doc("POST", "/read", PDF)[0], 429)

    def limit(self, name, value):
        self.addCleanup(setattr, app, name, getattr(app, name))
        setattr(app, name, value)

    def test_a_file_too_large_is_told_so_after_it_was_sent(self):
        self.limit("MAX_BYTES", 1 << 20)
        self.assertEqual(self.doc("POST", "/read", PDF + bytes(6 << 20))[0], 413)
        self.assertEqual(self.engine.asked, [])

    def test_the_files_in_memory_have_a_limit_and_are_let_go(self):
        room, big = self.server.RequestHandlerClass.reader.room, PDF + bytes(1 << 20)
        self.limit("MAX_HELD", 2 * len(big) + 10)
        self.engine.gate.clear()
        for _ in range(2):
            self.assertEqual(self.doc("POST", "/read", big)[0], 202)
        self.assertEqual(self.doc("POST", "/read", big)[0], 429)
        self.assertEqual(self.doc("POST", "/documentOcr", big)[0], 429)
        self.assertEqual(room.held, 2 * len(big))
        self.engine.gate.set()
        self.until(lambda: room.held == 0, "a file read is still held")
        for path, body in (("/read", b"MZ"), ("/documentOcr", big), ("/find", b"{")):
            self.doc("POST", path, body)
            self.until(lambda: room.held == 0, path)

    def test_a_form_with_more_than_the_file(self):
        form = (b'--x\r\nContent-Disposition: form-data; name="note"\r\n\r\nname="file"\r\n'
                b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n' + PDF + b"\r\n--x--\r\n")
        self.assertEqual(self.doc("POST", "/read?wait=1", form, Content_Type="multipart/form-data; boundary=x")[1]["bytes"], len(PDF))
        for wrong in (b"--x\r\n\r\n", b"--x--", form[:-9]):
            self.assertEqual(self.doc("POST", "/read", wrong, Content_Type="multipart/form-data; boundary=x")[0], 400)

    def test_a_line_that_is_no_request(self):
        with socket.create_connection(("127.0.0.1", self.port), 5) as s:
            s.sendall(b"what is this\r\n\r\n")
            self.assertIn(b"400", s.recv(4096))

    def test_an_old_text_goes_with_nobody_asking_for_it(self):
        job = self.doc("POST", "/read?wait=1", PDF)[1]
        self.limit("KEEP_SECONDS", 0)
        self.doc("GET", "/healthz")
        self.assertIsNone(self.server.RequestHandlerClass.reader.jobs[job["id"]]["text"])

    def test_a_text_is_not_kept_for_ever(self):
        job = self.doc("POST", "/read?wait=1", PDF)[1]
        self.addCleanup(setattr, app, "KEEP_SECONDS", app.KEEP_SECONDS)
        app.KEEP_SECONDS = 0
        got = self.doc("GET", "/job?id=" + job["id"])[1]
        self.assertEqual((got["status"], got["text"], got["file_id"]), ("done", None, None))


class Private(Base):
    def test_no_name_and_no_word_leaves_the_answer(self):
        with self.assertLogs("vision", logging.INFO) as log:
            self.doc("POST", "/read?wait=1&name=dana.pdf", PDF)
            self.doc("GET", "/jobs")
        self.until(lambda: len(self.flow.events) == 2, "the bar was not closed")
        said = "\n".join(log.output) + json.dumps(self.flow.events, ensure_ascii=False) + json.dumps(self.doc("GET", "/jobs")[1], ensure_ascii=False)
        for word in ("דנה", "dana", MD5):
            self.assertNotIn(word, said)
        self.assertNotIn(b"dana", self.engine.asked[0][2])
        self.assertEqual([e[1] for e in self.flow.events], ["read.started", "read.ended"])


class Door(Base):
    def test_the_engines_own_routes_answer_as_they_did(self):
        self.engine.answers = [(422, {"error": "its own words"})]
        self.assertEqual(self.doc("POST", "/documentJsonQuery?draw=true", b'{"a": 1}', Content_Type="application/json"),
                         (422, {"error": "its own words"}))
        self.assertEqual(self.engine.asked[-1], ("POST", "/documentJsonQuery?draw=true", b'{"a": 1}', "application/json"))
        self.assertEqual(self.doc("GET", "/documentImage?file_id=" + MD5)[0], 422)

    def test_nothing_else_of_the_engine_is_reached(self):
        for method, path in (("GET", "/documents"), ("POST", "/documents/1/issue"), ("GET", "/customers"), ("DELETE", "/jobs"),
                             ("GET", "/documentOcr"), ("GET", "/documentImage/../customers"), ("GET", "//customers")):
            self.assertGreaterEqual(self.raw(method, path)[0], 404, path)
        self.assertEqual(self.engine.asked, [])

    def test_an_engine_that_is_away(self):
        self.engine.answers = [ConnectionRefusedError()]
        self.assertEqual(self.doc("GET", "/documentImage?file_id=" + MD5)[0], 503)
        self.engine.answers = [TimeoutError()]
        self.assertEqual(self.doc("GET", "/documentImage?file_id=" + MD5)[0], 504)

    def test_find_asks_the_engine_its_question(self):
        body = json.dumps({"file_id": MD5, "after": 'סה"כ'})
        self.engine.answers = [(200, {"result": {"process_context": {}, "result": "118.00"}})]
        self.assertEqual(self.doc("POST", "/find", body), (200, {"after": ['סה"כ'], "value": "118.00"}))
        asked = json.loads(self.engine.asked[-1][2])
        self.assertEqual((asked["file_id"], asked["ocr_json_query"]["action_value"], asked["ocr_json_query"]["is_rtl"]), (MD5, ['סה"כ'], True))
        for wrong in ("{", "[]", '{"file_id": "../x", "after": "a"}', json.dumps({"file_id": MD5, "after": " "})):
            self.assertEqual(self.doc("POST", "/find", wrong)[0], 400, wrong)

    def test_find_with_nothing_there(self):
        """The engine's own shapes, read from it on 2026-12-29: a miss is a 200 that carries the whole document."""
        body = json.dumps({"file_id": MD5, "after": "Total"})
        for answer in ({"error": {"type": "NoMatchFound", "message": "…", "full_text": "the whole document"}, "process_context": {}},
                       {"process_context": {"fulltext_fallback": True}, "result": ","}):
            self.engine.answers = [(200, {"result": answer})]
            self.assertEqual(self.doc("POST", "/find", body), (200, {"after": ["Total"], "value": None}))
        self.engine.answers = [(200, {"result": {"error": {"type": "KeyError", "message": "the whole document"}}})]
        status, got = self.doc("POST", "/find", body)
        self.assertEqual(status, 502)
        self.assertNotIn("whole document", json.dumps(got))

    def test_the_screen(self):
        for path, word in (("/", "ראייה"), ("/app.css", "--accent"), ("/app.js", "VISION_ROOT")):
            status, body, _ = self.raw("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(word, body.decode())
        self.assertEqual(self.raw("GET", "/healthz")[0], 200)


if __name__ == "__main__":
    unittest.main()
