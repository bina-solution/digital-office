"""test_morning — the Morning app over a made-up morning: no network, no key, no real document.

    python3 -m unittest apps/docs-morning-api-client/test_morning.py        (standard library only)
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import app  # noqa: E402
import morning  # noqa: E402
import prepare  # noqa: E402
from store import Store  # noqa: E402

NOW = 1_798_100_000.0           # 2026-12-24
DAY = "2026-12-24"
KEYS = {"MORNING_SANDBOX_CLIENT_ID": "k1", "MORNING_SANDBOX_CLIENT_SECRET": "s-e-c-r-e-t", "MORNING_CLIENT_ID": "k2", "MORNING_CLIENT_SECRET": "p-r-o-d"}


class Fake:
    """morning, as its document describes it. `lose` makes the next create happen and its answer never arrive."""

    def __init__(self):
        self.calls, self.docs, self.clients, self.next = [], [], [], 1001
        self.lose = self.refuse = self.five = None
        self.last_date, self.exempt, self.no_pdf, self.mixed = "2026-12-01", False, False, True
        self.tokens = 0

    def __call__(self, method, url, body, headers, timeout=0):
        path = url.split("/api/v1", 1)[-1] if "/api/v1" in url else "/" + url.split("/", 3)[-1]
        self.calls.append((method, url, path, json.loads(json.dumps(body)) if body else None))
        if path == "/idp/v1/oauth/token":
            self.tokens += 1
            if body["client_secret"] not in ("s-e-c-r-e-t", "p-r-o-d"):
                return 401, {"error": "invalid_client"}
            return 200, {"accessToken": f"t{self.tokens}", "tokenType": "Bearer", "expiresAt": NOW + 3600}
        assert headers["Authorization"].startswith("Bearer t")
        if path.startswith("/documents/info"):
            return 200, {"type": int(path.split("=")[1]), "number": self.next, "vatRate": 0.18, "exemption": self.exempt, "today": DAY, "lastDocumentDate": self.last_date, "settings": {"mixedVatEnabled": self.mixed, "documentRounding": True}}
        if path == "/documents/preview":
            return 200, {"file": "" if self.no_pdf else base64.b64encode(b"%PDF-1.4 " + json.dumps(body).encode()).decode()}
        if path == "/documents" and method == "POST":
            if self.refuse:
                return 400, {"errorCode": 2403, "errorMessage": self.refuse}
            if self.five:
                return (502 if self.five is True else self.five), {}
            doc = self.make(body)
            if self.lose:
                raise urllib.error.URLError(TimeoutError())
            return 201, {"id": doc["id"], "number": doc["number"], "type": doc["type"], "url": {"origin": "https://m.example/x"}}
        if path == "/documents/search":
            rows = [d for d in self.docs if d["type"] in (body.get("type") or [d["type"]]) and (body.get("fromDate") or "") <= d["documentDate"] <= (body.get("toDate") or "9")]
            return 200, {"items": rows, "total": len(rows), "page": 1, "pages": 1}
        if path == "/clients/search":
            rows = [c for c in self.clients if (body.get("name") or "") in c["name"]]
            return 200, {"items": rows, "total": len(rows), "page": 1, "pages": 1}
        if path == "/clients" and method == "POST":
            c = {"id": f"c-{len(self.clients) + 1}", **body}
            self.clients.append(c)
            return 201, c
        if path.startswith("/clients/"):
            c = next((c for c in self.clients if c["id"] == path.split("/")[2]), None)
            return (200, c) if c else (404, {"errorMessage": "לא נמצא"})
        if path == "/expenses/search":
            return 200, {"items": [], "total": 0, "page": 1, "pages": 1}
        if path == "/documents/payments/search":
            return 200, {"items": [{"id": "d-9", "type": 400, "number": 60005, "documentDate": "2026-12-14T00:00:00", "currency": "ILS", "amount": 354, "client": {"id": "c-1", "name": "לקוח"},
                                    "payment": [{"id": "p-1", "date": "2026-12-14T00:00:00", "type": 4, "price": 251, "name": "העברה בנקאית"}, {"id": "p-2", "type": 1, "price": 103}]}], "total": 1, "page": 1, "pages": 1}
        if path.endswith("/download/links"):
            return 200, {"origin": "https://m.example/o", "he": "https://m.example/he"}
        if path.startswith("/documents/"):
            d = next((d for d in self.docs if d["id"] == path.split("/")[2]), None)
            return (200, d) if d else (404, {"errorMessage": "לא נמצא"})
        raise AssertionError(path)

    def make(self, body, at=NOW):
        net = sum(r["quantity"] * r["price"] for r in body.get("income") or []) or sum(p["price"] for p in body.get("payment") or [])
        vat = round(net * 0.18, 2) if body.get("income") else 0
        c = body["client"]
        doc = {"id": f"d-{self.next}", "number": self.next, "type": body["type"], "documentDate": body["date"], "status": 0, "amount": round(net + vat, 2), "amountDueVat": net, "vat": vat,
               "currency": body["currency"], "creationDate": at, "client": {"id": c.get("id"), "name": c.get("name") or next((x["name"] for x in self.clients if x["id"] == c.get("id")), None)},
               "income": body.get("income"), "cancellable": True, "lang": "he"}
        self.next += 1
        self.docs.append(doc)
        return doc

    def created(self):
        return [c for c in self.calls if c[0] == "POST" and c[2] == "/documents"]


def ask(**f):
    return {"type": "INVOICE", "client": {"name": "לקוח לדוגמה", "tax_id": "514000000"}, "rows": [{"description": "ייעוץ", "quantity": 2, "price": 100}], "date": DAY, **f}


class Case(unittest.TestCase):
    def setUp(self):
        morning.Client._tokens.clear()
        self.fake, self.said, self.now = Fake(), [], NOW
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.svc = self.service()

    def service(self, env="sandbox", approvers=(), keys=KEYS, store=None):
        return app.Service(store or Store(), env=env, approvers=approvers, lease=lambda row: dict(keys), transport=self.fake, clock=lambda: self.now,
                           emit=lambda k, t, d: self.said.append((k, t, d)), previews=self.tmp.name)

    def says(self, state, run, *a):
        with self.assertRaises(app.Say) as e:
            run(*a)
        self.assertEqual(e.exception.state, state, e.exception.message)
        return e.exception

    def yes(self, rec, **f):
        return {"prepared": rec["id"], "code": rec["code"], "approved_by": "דנה", "words": "כן, תפיק", **f}


class TwoSteps(Case):
    def test_prepare_creates_nothing_and_says_the_sums(self):
        r = self.svc.prepare(ask())
        self.assertEqual((r["document"]["net"], r["document"]["vat"], r["document"]["total"], r["state"]), (200.0, 36.0, 236.0, "prepared"))
        self.assertEqual(self.fake.created(), [])
        self.assertTrue(self.svc.preview_file(r["id"]).read_bytes().startswith(b"%PDF"))

    def test_issue_sends_exactly_what_was_shown_and_once(self):
        r = self.svc.prepare(ask())
        shown = next(c[3] for c in self.fake.calls if c[2] == "/documents/preview")
        done = self.svc.issue(self.yes(r))
        self.assertEqual((done["state"], done["number"], done["approved_by"]), ("issued", "1001", "דנה"))
        self.assertEqual([c[3] for c in self.fake.created()], [shown])
        self.says("issued", self.svc.issue, self.yes(r))
        self.assertEqual(len(self.fake.created()), 1)

    def test_no_yes_no_document(self):
        r = self.svc.prepare(ask())
        self.says("wrong_code", self.svc.issue, self.yes(r, code="000000000000"))
        self.says("no_approval", self.svc.issue, self.yes(r, approved_by=""))
        self.says("no_approval", self.svc.issue, self.yes(r, words=" "))
        self.assertEqual(self.fake.created(), [])

    def test_a_different_document_has_a_different_code(self):
        a, b, c = self.svc.prepare(ask()), self.svc.prepare(ask()), self.svc.prepare(ask(rows=[{"description": "ייעוץ", "quantity": 2, "price": 100.01}]))
        self.assertEqual(len({a["code"], b["code"], c["code"]}), 3)                # prepared twice: a yes to one is not a yes to the other
        self.assertNotEqual(a["code"], prepare.code_of("production", self.svc.store.get(a["id"])["body"], a["id"]))

    def test_a_day_later_it_is_prepared_again(self):
        r = self.svc.prepare(ask())
        self.now += app.PREPARED_TTL_S + 5
        self.says("expired", self.svc.issue, self.yes(r))
        self.assertEqual(self.fake.created(), [])

    def test_two_at_once_are_one_document(self):
        r, got = self.svc.prepare(ask()), []

        def go():
            try:
                got.append(self.svc.issue(self.yes(r))["state"])
            except app.Say as e:
                got.append(e.state)
        ts = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in ts], [t.join() for t in ts]
        self.assertEqual((len(self.fake.created()), got.count("issued") >= 1), (1, True))

    def test_the_real_account_needs_a_named_approver(self):
        s = self.service("production")
        self.assertFalse(s.status()["may_issue"])
        self.says("not_an_approver", s.issue, self.yes(s.prepare(ask())))
        s = self.service("production", ["דנה"])
        self.says("not_an_approver", s.issue, self.yes(s.prepare(ask()), approved_by="מישהו אחר"))
        self.assertEqual(self.fake.created(), [])
        self.assertEqual(s.issue(self.yes(s.prepare(ask())))["state"], "issued")
        self.assertTrue(self.fake.created()[0][1].startswith("https://api.greeninvoice.co.il/"))

    def test_sandbox_by_default_and_never_mixed(self):
        store = Store()
        r = self.service(store=store).prepare(ask())
        self.assertIn("sandbox", next(c[1] for c in self.fake.calls if c[2] == "/documents/preview"))
        self.says("other_env", self.service("production", ["דנה"], store=store).issue, self.yes(r))


class OneOnly(Case):
    """The same document, asked for again: what the code and the state of ONE record cannot see."""

    def test_the_same_document_prepared_again_is_not_issued_again(self):
        a, b, c = [self.svc.prepare(ask()) for _ in range(3)]
        self.svc.issue(self.yes(a))
        e = self.says("issued_before", self.svc.issue, self.yes(b))
        self.assertIn("1001", e.message)
        self.assertEqual(len(self.fake.created()), 1)
        self.assertEqual(self.svc.issue(self.yes(c, again=True))["state"], "issued")        # a second one, on a yes to a second one

    def test_no_answer_is_said_in_words(self):
        # DGO-4558: a person read «morning did not answer (URLError)»
        for e, words in ((urllib.error.URLError(TimeoutError()), "it took too long"), (TimeoutError(), "it took too long"),
                         (urllib.error.URLError(ConnectionRefusedError()), "the connection failed"), (ConnectionResetError(), "the connection failed")):
            self.assertEqual(morning.unheard(e), words)

    def test_nothing_like_it_goes_out_while_its_fate_is_unknown(self):
        a, b, c = self.svc.prepare(ask()), self.svc.prepare(ask()), self.svc.prepare(ask(remarks="שוב"))
        self.fake.lose = True
        self.says("unverified", self.svc.issue, self.yes(a))
        self.fake.lose = None
        self.fake.clients.append({"id": "c-7", "name": "לקוח  לדוגמה", "taxId": "514000000"})
        named = [self.svc.prepare(ask(client=x)) for x in ({"id": "c-7"}, {"name": "לקוח לדוגמה"}, {"name": "לקוח  לדוגמה", "tax_id": "514000000"}, {"name": "שם אחר", "tax_id": "514000000"})]
        for r in (b, c, *named):                                                            # however the customer is named, it is the same one
            self.says("fate_unknown", self.svc.issue, self.yes(r, again=True))
        self.assertEqual(self.svc.issue(self.yes(self.svc.prepare(ask(client={"name": "אחר", "tax_id": "2"}))))["state"], "issued")
        self.assertEqual(self.svc.verify(a["id"])["number"], "1001")
        self.assertEqual(len(self.fake.created()), 2)

    def test_mail_remarks_and_the_day_do_not_make_it_another_document(self):
        self.svc.issue(self.yes(self.svc.prepare(ask())))
        for f in ({"send_to": ["a@example.com"]}, {"remarks": "תודה"}, {"description": "x"}, {"date": "2026-12-25"}):
            self.says("issued_before", self.svc.issue, self.yes(self.svc.prepare(ask(**f))))
        self.assertEqual(self.svc.issue(self.yes(self.svc.prepare(ask(rows=[{"description": "הדרכה", "quantity": 2, "price": 100}]))))["state"], "issued")
        self.now += 8 * 86400                                                               # a monthly invoice repeats
        self.assertEqual(self.svc.issue(self.yes(self.svc.prepare(ask())))["state"], "issued")

    def test_an_invoice_is_cancelled_once(self):
        d = self.fake.make({"type": 305, "date": DAY, "currency": "ILS", "client": {"name": "לקוח"}, "income": [{"description": "ייעוץ", "quantity": 1, "price": 100, "vatType": 0, "vatRate": 0.18}]})
        a, b = self.svc.prepare({"cancels": d["id"]}), self.svc.prepare({"cancels": d["id"], "send_to": ["a@example.com"]})
        self.svc.issue(self.yes(a))
        self.says("cancelled_before", self.svc.issue, self.yes(b, again=True))
        self.assertEqual(len(self.fake.created()), 1)

    def test_two_alike_at_once_are_one_document(self):
        rs, got = [self.svc.prepare(ask()) for _ in range(6)], []

        def go(r):
            try:
                got.append(self.svc.issue(self.yes(r))["state"])
            except app.Say as e:
                got.append(e.state)
        ts = [threading.Thread(target=go, args=(r,)) for r in rs]
        [t.start() for t in ts], [t.join() for t in ts]
        self.assertEqual((len(self.fake.created()), got.count("issued")), (1, 1), got)


class NoAnswer(Case):
    def lost(self, **f):
        r = self.svc.prepare(ask(**f))
        self.fake.lose = True
        e = self.says("unverified", self.svc.issue, self.yes(r))
        self.fake.lose = None
        self.assertEqual(e.http, 502)
        return r

    def test_it_is_never_sent_again_and_is_found(self):
        r = self.lost()
        self.says("unverified", self.svc.issue, self.yes(r))
        self.assertEqual(len(self.fake.created()), 1)
        found = self.svc.verify(r["id"])
        self.assertEqual((found["state"], found["number"]), ("issued", "1001"))

    def test_a_server_error_may_have_created_it(self):
        r = self.svc.prepare(ask())
        self.fake.five = True
        self.says("unverified", self.svc.issue, self.yes(r))
        self.fake.five = None
        self.now += 10
        self.says("too_soon", self.svc.verify, r["id"])
        self.now += 300
        self.assertEqual(self.svc.verify(r["id"])["state"], "not_created")

    def test_two_alike_are_a_persons_to_tell_apart(self):
        r = self.lost()
        self.fake.make(self.svc.store.get(r["id"])["body"], at=NOW + 5)
        self.says("ambiguous", self.svc.verify, r["id"])

    def test_one_that_looks_too_early_is_a_persons_to_say(self):
        """An older one like it, or this one by a clock that runs behind ours: it cannot be told, so it is never «not created»."""
        old = self.fake.make({**self.svc.store.get(self.svc.prepare(ask())["id"])["body"]}, at=NOW - 3600)
        r, s = self.svc.prepare(ask()), None
        self.fake.five = True
        self.says("unverified", self.svc.issue, self.yes(r))
        self.now += 300
        self.says("ambiguous", self.svc.verify, r["id"])
        self.assertEqual(self.svc.verify(r["id"], none=True, by="דנה")["state"], "not_created")
        s = self.svc.prepare(ask())
        self.says("unverified", self.svc.issue, self.yes(s))
        self.assertEqual(self.svc.verify(s["id"], old["id"], by="דנה")["number"], str(old["number"]))

    def test_nobody_says_none_against_the_list(self):
        r = self.lost()
        self.says("no_approval", self.svc.verify, r["id"], "", True)
        self.assertEqual(self.svc.verify(r["id"], none=True, by="דנה")["state"], "issued")       # morning lists exactly it: it was created
        self.fake.lose, self.fake.five = None, True
        q = self.svc.prepare(ask(client={"name": "אחר"}))
        self.says("unverified", self.svc.issue, self.yes(q))
        self.says("too_soon", self.svc.verify, q["id"], "", True, "דנה")

    def test_on_the_real_account_an_approver_says_it(self):
        svc = self.service("production", ("דנה",))
        r = svc.prepare(ask())
        self.fake.five = True
        self.says("unverified", svc.issue, self.yes(r))
        self.now += 300
        for f in ({"none": True}, {"is_doc": "d-1"}):
            with self.assertRaises(app.Say) as e:
                svc.verify(r["id"], by="מישהו", **f)
            self.assertEqual(e.exception.state, "not_an_approver")
        self.assertEqual(svc.verify(r["id"], none=True, by="דנה")["state"], "not_created")

    def test_in_summer_too(self):
        """The hours of July are not those of December: the same waits, the same «older», on a machine set to Israel."""
        was = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Jerusalem"
        time.tzset()
        try:
            self.now = 1_783_000_000.0                                                     # 2026-07-02
            self.fake.make(self.svc.store.get(self.svc.prepare(ask(client={"name": "אחר"}))["id"])["body"], at=self.now - 1800)      # its sum alone, and older
            r = self.svc.prepare(ask())
            self.fake.five = True
            self.says("unverified", self.svc.issue, self.yes(r))
            self.now += 3
            self.says("too_soon", self.svc.verify, r["id"])
        finally:
            os.environ.pop("TZ") if was is None else os.environ.__setitem__("TZ", was)
            time.tzset()

    def test_something_close_is_not_said_to_be_nothing(self):
        r = self.svc.prepare(ask())
        self.fake.five = True
        self.says("unverified", self.svc.issue, self.yes(r))
        body = self.svc.store.get(r["id"])["body"]
        d = self.fake.make({**body, "client": {"name": "לקוח לדוגמה"}, "income": [{**body["income"][0], "price": 100.01}]}, at=NOW + 2)
        self.fake.make({**body, "client": {"name": "אחר לגמרי"}, "income": [{**body["income"][0], "price": 7}]}, at=NOW + 2)
        self.now += 300
        e = self.says("ambiguous", self.svc.verify, r["id"])
        self.assertEqual([x["id"] for x in e.more["documents"]], [d["id"]])
        self.says("not_it", self.svc.verify, r["id"], "d-77", False, "דנה")
        self.says("no_approval", self.svc.verify, r["id"], "", True)
        self.assertEqual(self.svc.verify(r["id"], d["id"], by="דנה")["number"], str(d["number"]))

    def test_only_a_plain_refusal_means_nothing_was_created(self):
        for code, state in ((408, "unverified"), (307, "unverified"), (503, "unverified"), (422, "refused"), (429, "refused")):
            r = self.svc.prepare(ask(remarks=str(code), client={"name": f"לקוח {code}", "tax_id": str(code)}))
            self.fake.five = code
            self.says(state, self.svc.issue, self.yes(r))

    def test_a_refusal_is_a_refusal(self):
        r = self.svc.prepare(ask())
        self.fake.refuse = "סכום לא תקין"
        e = self.says("refused", self.svc.issue, self.yes(r))
        self.assertIn("סכום לא תקין", e.message)
        self.assertEqual(self.svc.store.get(r["id"])["state"], "refused")

    def test_a_restart_in_the_middle_is_not_known(self):
        r = self.svc.prepare(ask())
        self.svc.store.move(r["id"], "prepared", "issuing", sent_at="2026-12-24T08:00:00Z")
        self.assertEqual(self.svc.store.recover("2026-12-24T08:01:00Z"), 1)
        self.assertEqual(self.svc.store.get(r["id"])["state"], "unverified")


class Rules(Case):
    def refused(self, words, **f):
        with self.assertRaises(prepare.Refused) as e:
            self.svc.prepare(ask(**f))
        self.assertIn(words, str(e.exception))
        self.assertEqual([c for c in self.fake.calls if c[2] in ("/documents/preview", "/documents")], [])

    def test_allocation_needs_the_customers_tax_id(self):
        self.refused("tax id", client={"name": "בלי מספר"}, rows=[{"description": "x", "price": 5000}])
        self.svc.prepare(ask(client={"name": "בלי מספר"}, rows=[{"description": "x", "price": 4999.99}]))
        self.assertEqual([prepare.threshold(d) for d in ("2025-12-31", "2026-05-31", "2026-06-01")], [20_000, 10_000, 5_000])

    def test_nothing_is_dropped_in_silence(self):
        self.refused("unknown field", discount=5)
        self.refused("unknown field", rows=[{"description": "x", "price": 1, "colour": "red"}])
        self.refused("unknown field", client={"name": "x", "vat_id": "1"})

    def test_what_a_document_must_hold(self):
        self.refused("not a number", rows=[{"description": "x", "price": "מאה"}])
        self.refused("not a number", rows=[{"description": "x", "price": "NaN"}])
        self.refused("at least one row", rows=[])
        self.refused("0 or less", rows=[{"description": "x", "price": -5}])
        self.refused("cannot be earlier", date="2026-11-01")
        self.refused("YYYY-MM-DD", date="24.12.2026")
        self.refused("payments", type="RECEIPT", rows=[])
        self.refused("the payments come to", type="INVOICE_RECEIPT", payments=[{"by": "transfer", "amount": 200}])
        self.refused("cheque needs", type="INVOICE_RECEIPT", payments=[{"by": "cheque", "amount": 236}])
        self.refused("names the invoice", type="CREDIT_NOTE")
        self.refused("e-mail", send_to=["person7@example.com, person31@example.com"])
        for k, v in (("links", "abc-1"), ("rows", 3), ("send_to", 5), ("payments", {"by": "cash"})):
            self.refused(f"{k} is a list", **{k: v})

    def test_a_vat_that_is_not_said_is_not_invented(self):
        row = {"id": "d", "type": 305, "amount": 100, "client": {}}
        self.assertEqual([morning.document({**row, **x})["vat"] for x in ({"vatType": 1}, {"business": {"exemption": True}}, {"vatType": 0}, {"vatType": 1, "vat": 3})], [0, 0, None, 3])

    def test_vat_three_ways(self):
        v = self.svc.prepare(ask(rows=[{"description": "a", "price": 100}, {"description": "b", "price": 118, "vat": "included"}, {"description": "c", "price": 50, "vat": "exempt"}]))["document"]
        self.assertEqual((v["net"], v["exempt"], v["vat"], v["total"]), (200.0, 50.0, 36.0, 286.0))
        self.fake.exempt = True
        v = self.svc.prepare(ask(type="PAYMENT_REQUEST"))["document"]
        self.assertEqual((v["vat"], v["total"]), (0.0, 200.0))

    def test_who_will_be_mailed_is_said(self):
        self.fake.clients = [{"id": "c-1", "name": "לקוח קבוע", "taxId": "5", "emails": ["person7@example.com"], "send": True}]
        r = self.svc.prepare(ask(client={"id": "c-1"}, send_to=["person32@example.com"]))["document"]
        self.assertEqual((r["will_mail"], len(r["warnings"])), (["person32@example.com", "person7@example.com"], 1))
        self.assertEqual(self.svc.prepare(ask())["document"]["will_mail"], [])

    def test_a_cancellation_is_the_whole_invoice(self):
        done = self.svc.issue(self.yes(self.svc.prepare(ask())))
        r = self.svc.prepare({"cancels": done["doc_id"]})
        body = self.svc.store.get(r["id"])["body"]
        self.assertEqual((body["type"], body["linkType"], body["linkedDocumentIds"], r["document"]["total"]), (330, "cancel", [done["doc_id"]], 236.0))
        self.says("bad_input", self.svc.prepare, {"cancels": done["doc_id"], "description": "אחרת"})

    def cancels(self, **f):
        doc = {"id": "d-1", "type": 305, "number": 7, "status": 0, "amount": 117, "currency": "ILS", "vatType": 0, "client": {"name": "ישן", "taxId": "9"}, "cancellable": True,
               "income": [{"description": "x", "quantity": 1, "price": 100, "vatType": 0, "vatRate": 0.17}], **f}
        self.fake.docs = [doc]
        r = self.svc.prepare({"cancels": "d-1"})
        return r["document"], self.svc.store.get(r["id"])["body"]

    def test_a_cancellation_comes_to_what_the_invoice_came_to(self):
        view, body = self.cancels()
        self.assertEqual((view["total"], view["cancels_number"], body["income"][0]["vatRate"]), (117.0, "7", 0.17))
        view, body = self.cancels(amount=100, vatType=1)
        self.assertEqual((view["total"], body["vatType"], body["income"][0]["vatType"]), (100.0, 1, 2))
        for odd in ({"amount": 118}, {"currency": "USD"}, {"rounding": True}):
            with self.assertRaises(prepare.Refused):
                self.cancels(**odd)
        self.fake.docs = [{**self.fake.docs[0], "rounding": False, "amount": 117, "currency": "ILS"}]
        for more in ({"rows": [{"description": "x", "price": 1}]}, {"type": "INVOICE"}, {"client": {"name": "אחר"}}):
            self.says("bad_input", self.svc.prepare, {"cancels": "d-1", **more})

    def test_the_vat_of_the_whole_document_is_said(self):
        x, y = {"description": "a", "price": 100}, {"description": "b", "price": 50, "vat": "exempt"}
        kinds = [self.svc.store.get(self.svc.prepare(ask(rows=r))["id"])["body"] for r in ([x], [y], [x, y])]
        self.assertEqual([(b["vatType"], b["rounding"]) for b in kinds], [(0, False), (1, False), (2, False)])
        self.fake.calls, self.fake.mixed = [], False
        self.refused("does not mix", rows=[x, y])

    def test_what_is_not_made_here(self):
        self.refused("in shekels", currency="USD")
        self.refused("by is one of", type="INVOICE_RECEIPT", payments=[{"by": "other", "amount": 236}])
        self.refused("more than 0", type="INVOICE_RECEIPT", payments=[{"by": "cash", "amount": 300}, {"by": "cash", "amount": -64}])

    def test_a_person_sees_everything_that_is_sent(self):
        v = self.svc.prepare(ask(type="INVOICE_RECEIPT", payments=[{"by": "transfer", "amount": 236}], due="2027-01-10", remarks="תודה", description="דצמבר"))["document"]
        self.assertEqual((v["payments"], v["due"], v["remarks"], v["description"], v["lang"]), ([{"by": "transfer", "amount": 236.0, "date": DAY}], "2027-01-10", "תודה", "דצמבר", "he"))
        self.fake.no_pdf = True
        self.says("no_preview", self.svc.prepare, ask(remarks="אחר"))
        self.assertEqual(len(self.svc.store.rows()), 1)

    def test_a_customer_is_not_added_twice(self):
        c = self.svc.client_add({"name": "חדש", "tax_id": "1"})
        self.assertFalse(self.fake.clients[0]["send"])
        self.says("exists", self.svc.client_add, {"name": "חדש"})
        self.says("not_an_approver", self.service("production").client_add, {"name": "עוד"})
        self.assertEqual((c["name"], len(self.fake.clients)), ("חדש", 1))


class Door(Case):
    def test_no_key_and_a_wrong_key_are_said(self):
        s = self.service(keys={})
        self.assertEqual(s.status()["check"]["state"], "credential_missing")
        s = self.service(keys={**KEYS, "MORNING_SANDBOX_CLIENT_SECRET": "n-o-t-i-t"})
        self.assertEqual(s.status()["check"]["state"], "auth_failed")
        self.assertNotIn("n-o-t-i-t", json.dumps(s.status()))

    def test_a_stale_token_is_asked_again_for_a_read_only(self):
        n = {"n": 0}

        def flaky(method, url, body, headers, timeout=0):
            if url.endswith("/documents/search") and not n["n"]:
                n["n"] = 1
                return 401, {}
            return self.fake(method, url, body, headers)
        s = app.Service(Store(), lease=lambda row: dict(KEYS), transport=flaky, clock=lambda: self.now, emit=lambda *a: None)
        self.assertTrue(s.status()["check"]["ok"])

    def test_a_yes_from_outside_is_no_yes(self):
        r = self.svc.prepare(ask())
        for path, body in (("/api/issue", self.yes(r)), ("/api/clients", {"name": "חדש", "approved_by": "דנה"}), ("/api/verify", {"prepared": r["id"], "none": True, "approved_by": "דנה"})):
            self.says("consent_elsewhere", app.post, self.svc, path, body)
        self.assertEqual((self.fake.created(), self.fake.clients), ([], []))
        self.assertEqual(app.post(self.svc, "/api/issue", self.yes(r), inside=True)[1]["state"], "issued")

    def test_the_lists(self):
        for i in range(5):
            self.svc.prepare(ask(remarks=str(i)))
        _, d = app.get(self.svc, "/api/prepared", {"n": "2", "page": "3"})
        self.assertEqual((len(d["rows"]), d["total"], d["page"]), (1, 5, 3))
        self.now += app.PREPARED_TTL_S + 5
        self.assertEqual(self.svc.status()["waiting"]["prepared"], 0)
        _, d = app.get(self.svc, "/api/payments", {})
        self.assertEqual([(p["by"], p["amount"], p["date"], p["document"]["number"], p["client"]["name"]) for p in d["rows"]], [("transfer", 251, "2026-12-14", "60005", "לקוח"), ("cash", 103, "2026-12-14", "60005", "לקוח")])
        self.says("bad_input", app.get, self.svc, "/api/expenses", {"from": "2026-12-05"})
        app.get(self.svc, "/api/expenses", {"from": "2026-12-01"})

    def test_over_http(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(self.svc))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_port}"

        def call(path, body=None, **h):
            req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json", **h} if body is not None else h)
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, r.headers.get_content_type(), r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.headers.get_content_type(), e.read()
        code, _, raw = call("/api/prepare", ask())
        rec = json.loads(raw)["data"]
        self.assertEqual(code, 200)
        self.assertEqual(call(rec["preview"])[:2], (200, "application/pdf"))
        self.assertEqual(call("/api/issue", self.yes(rec), Origin="https://evil.example")[0], 403)
        self.assertEqual(call("/api/issue", self.yes(rec), **{"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(self.fake.created(), [])
        self.assertEqual(call("/api/issue", self.yes(rec))[0], 200)
        self.assertEqual([call(p)[0] for p in ("/healthz", "/ops", "/api/status", "/api/documents?type=INVOICE&n=5", "/api/prepared", "/api/clients")], [200] * 6)
        self.assertEqual([call(p)[0] for p in ("/api/documents?type=NOPE", "/api/nope", "/api/documents/a%2Fb")], [400, 404, 400])
        self.assertEqual(call("/api/prepare", {"type": "INVOICE", "client": {"id": "../users"}})[0], 400)

    def test_the_stream_names_no_customer_and_nothing_names_the_key(self):
        r = self.svc.prepare(ask())
        self.svc.issue(self.yes(r))
        told = json.dumps(self.said, ensure_ascii=False)
        self.assertEqual([k for k, _, _ in self.said], ["document.prepared", "document.issued"])
        self.assertNotIn("לקוח לדוגמה", told)
        for secret in KEYS.values():
            if len(secret) > 3:
                self.assertNotIn(secret, told + json.dumps(self.svc.public(self.svc.store.get(r["id"])), ensure_ascii=False))


class Shell(Case):
    """cli.py as the hooks run it, against the app over HTTP."""

    def setUp(self):
        super().setUp()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(self.svc))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def run_cli(self, *args, stdin=None):
        r = subprocess.run([sys.executable, "-", *args] if stdin is None else [sys.executable, str(HERE / "cli.py"), *args], input=(HERE / "cli.py").read_text(encoding="utf-8") if stdin is None else stdin,
                           capture_output=True, text=True, env={**os.environ, "DOCS_MORNING_API": f"http://127.0.0.1:{self.srv.server_port}", "PYTHONIOENCODING": "utf-8"})
        return r.returncode, r.stdout, r.stderr

    def test_prepare_then_a_yes_then_the_document(self):
        code, out, _ = self.run_cli("draft", "--type", "INVOICE", "--client", "לקוח לדוגמה", "--tax-id", "514000000", "--row", "ייעוץ | 2 | 100", "--date", DAY)
        self.assertEqual(code, 0)
        self.assertIn("236.00 ₪", out)
        self.assertIn("NOT created", out)
        for word in ("ייעוץ", "514000000", "preview.pdf", DAY):
            self.assertIn(word, out)
        rec = self.svc.store.rows(5)[0]
        self.assertIn(rec["code"], out)
        self.assertEqual(self.run_cli("issue", rec["id"], "--code", rec["code"])[0], 2)          # nobody said yes
        self.assertEqual(self.run_cli("issue", rec["id"], "--code", "nope", "--approved-by", "דנה", "--words", "כן")[0], 1)
        self.assertEqual(self.fake.created(), [])
        code, out, _ = self.run_cli("issue", rec["id"], "--code", rec["code"], "--approved-by", "דנה", "--words", "כן, תפיק")
        self.assertEqual((code, "1001" in out), (0, True))
        self.assertEqual(self.run_cli("issue", rec["id"], "--code", rec["code"], "--approved-by", "דנה", "--words", "כן, תפיק")[0], 1)
        self.assertEqual(len(self.fake.created()), 1)

    def test_every_verb_and_the_usage(self):
        done = self.svc.issue(self.yes(self.svc.prepare(ask())))
        for args in (["status", "--check"], ["documents", "--type", "INVOICE", "-n", "3"], ["document", done["doc_id"]], ["clients", "לקוח"], ["drafts"], ["drafts", done["id"], "--json"], ["check", done["id"]],
                     ["client-add", "חדש", "--email", "person7@example.com", "--approved-by", "דנה"], ["draft", "--cancels", done["doc_id"]]):
            code, out, err = self.run_cli(*args)
            self.assertEqual((code, bool(out)), (0, True), (args, err))
        self.assertEqual(self.run_cli("draft", "-", stdin=json.dumps(ask()))[0], 0)
        for args in ([], ["nope"], ["document"], ["documents", "--colour", "red"], ["draft", "--row", "x"], ["documents", "--type", "NOPE"], ["draft", "-", "--send-to", "person7@example.com"]):
            self.assertEqual(self.run_cli(*args)[0], 2, args)


if __name__ == "__main__":
    unittest.main()
