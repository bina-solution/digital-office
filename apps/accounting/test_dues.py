"""test_dues.py — what the business files and when, and the calendar the office reads it from (DGO-4175).

    python3 apps/accounting/test_dues.py

The real server over HTTP, beside a stand-in for «זהות»:
  1. an exempt dealer has two days a year, with what each is about and the Authority's page;
  2. a company has its own return, and a kind nobody wrote down has no date at all;
  3. the business's number and kind are read from «זהות» as it answers them; when it does not answer, neither is guessed;
  4. every report the screen explains says where that is written.
"""
import datetime
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "core", "server"))
DATA = tempfile.TemporaryDirectory()
os.environ.update(ACCOUNTING_DATA=DATA.name, DOCUMENTS_URL="", BRAND_URL="")
import app      # noqa: E402
import israel   # noqa: E402


def serve(test, handler):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    test.addCleanup(s.server_close)
    test.addCleanup(s.shutdown)
    return f"http://127.0.0.1:{s.server_port}"


class Dues(unittest.TestCase):
    def test_an_exempt_dealer(self):
        got = israel.dues("עוסק פטור", (2027,))
        self.assertEqual([(e["key"], e["start"], e["title"]) for e in got], [
            ("osek-patur-2027", "2027-01-31", "הצהרת עוסק פטור למע״מ על 2026"),
            ("micro-2027", "2027-03-31", "דיווח מקוצר לעסק זעיר על 2026"),
            ("1301-2027", "2027-05-31", "דוח שנתי למס הכנסה על 2026")])
        self.assertTrue(all(e["all_day"] and "https://www." in e["notes"] and "{" not in e["notes"] for e in got))

    def test_other_kinds(self):
        self.assertEqual([e["key"] for e in israel.dues("עוסק מורשה", (2027,))], ["1301-2027"])
        self.assertEqual([e["key"] for e in israel.dues("חברה בע״מ", (2026, 2027))], ["1214-2026", "1214-2027"])
        self.assertEqual(israel.dues("שותפות", (2027,)) + israel.dues("", (2027,)), [])

    def test_every_report_says_where_it_is_written(self):
        self.assertEqual([k for k, f in israel.FORMS.items() if not f["source"].startswith("https://")], [])

    def test_the_calendar(self):
        answer = {"brand": {"name": "עסק", "entity_type": "עוסק פטור", "business_number": "12-345678-2"}, "missing": []}

        class Brand(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                raw = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        door, app.BRAND_URL = serve(self, app.H) + "/.well-known/calendar.json", serve(self, Brand)
        self.addCleanup(setattr, app, "BRAND_URL", "")
        doc, y = json.load(urllib.request.urlopen(door, timeout=10)), datetime.date.today().year
        self.assertEqual((doc["schema"], len(doc["events"]), doc["events"][-1]["key"]), ("calendar.v1", 9, f"1301-{y + 1}"), "last year's stay: what is no longer sent goes")
        self.assertEqual((app.brand()["vat_id"], app.brand()["kind"]), ("100000017", "עוסק פטור"))
        form = door.split("/.well")[0] + "/api/pcn874?period=2026-01"
        self.assertTrue(json.load(urllib.request.urlopen(form, timeout=10))["data"]["text"].startswith("O123456782"))
        answer["brand"]["business_number"] = "1234567890"
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(form, timeout=10)
        self.assertEqual(e.exception.code, 400, "ten digits would move the rest of the line")
        e.exception.close()
        app.BRAND_URL = "http://127.0.0.1:1"
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(door, timeout=10)
        self.assertEqual(e.exception.code, 503, "an answer with no dates would take the dates out of the calendar")
        e.exception.close()


if __name__ == "__main__":
    unittest.main()
