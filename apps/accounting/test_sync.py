"""test_sync.py — what the books take from «מסמכים», and what they leave (DGO-2929).

    python3 apps/accounting/test_sync.py

The real `sync` and `books` and the real documents index, over a stand-in for its HTTP answer:
  1. a draft and a cancelled document are not posted, and are named;
  2. the document's own VAT is posted, through the index, and a VAT nobody read is derived and marked so;
  3. a foreign-currency document is not posted as if it were shekels;
  4. every document is read, past the first page, and a server that ignores the offset is a fault;
  5. a document the books refuse (a closed period) does not stop the ones after it;
  6. an entry held for a document that no longer stands is shown to a person until it is reversed;
  7. a second pass posts nothing;
  8. an index from before the VAT column opens, and its next sync fills it;
  9. an invoice cancelled by its credit note is posted, and so is the note: together they are zero, in either order;
 10. an entry the sync asked a person to reverse is posted again, right, once the document stands — and one they reversed
     unasked never is, whatever the document says later;
 11. a negative receipt is money back, and an entry that has it as money in is shown;
 12. a replacement the books refuse (its month closed) is not lost;
 13. an amount is shekels however it is written: a whole number is not agorot;
 14. an invoice-receipt is a sale and its payment: the customer owes nothing after it.
"""
import os
import sqlite3
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "core", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "documents", "server"))
import books  # noqa: E402
import documents_core as core  # noqa: E402
import sync  # noqa: E402


def ledger(i, status="issued", **kw):
    """A row as apitools' ledger answers it."""
    return {"id": i, "doc_number": 1000 + i, "doc_type": "INVOICE", "status": status, "customer_name": "לקוח %d" % i,
            "total": 1180.0, "vat": 180.0, "currency": "ILS", "doc_date": "%02d/11/2026" % (i % 28 + 1), **kw}


class Sync(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.book = books.Book(os.path.join(self.dir.name, "book.json"))
        self.index = core.Index(":memory:")
        self.deaf = False
        was = sync._get
        sync._get = self.answer
        self.addCleanup(lambda: setattr(sync, "_get", was))

    def answer(self, path):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(path).query))
        return {"ok": True, "data": {"rows": self.index.list(q.get("direction"), limit=q["limit"],
                                                             offset=0 if self.deaf else q.get("offset", 0))}}

    def give(self, *rows):
        self.index.replace_provider("local", [core.LedgerProvider._row(r) for r in rows])

    def why(self, res, i):
        return next(s["why"] for s in res["skipped"] if s["id"] == "local:%d" % i)

    def test_1_a_draft_and_a_cancelled_document_are_not_income(self):
        self.give(ledger(1), ledger(2, "draft"), ledger(3, "cancelled"), ledger(4, "sent"), ledger(5, "paid"))
        res = sync.run(self.book)
        self.assertEqual({p["id"] for p in res["posted"]}, {"local:1", "local:4", "local:5"})
        self.assertIn("טיוטה", self.why(res, 2))
        self.assertIn("בוטל", self.why(res, 3))

    def test_2_the_documents_own_vat_is_posted(self):
        self.give(ledger(1, vat=100.0), ledger(2, vat=0.0), ledger(3, vat=None))
        sync.run(self.book)
        by = {e["document"]: {x["account"]: x["amount"] for x in e["lines"]} for e in self.book.state["entries"]}
        self.assertEqual(by["local:1"], {"1100": 118000, "4010": 108000, "2100": 10000})
        self.assertEqual(by["local:2"], {"1100": 118000, "4010": 118000})        # an exempt document stays exempt
        self.assertEqual(by["local:3"], {"1100": 118000, "4010": 100000, "2100": 18000})
        derived = {r["id"]: sync.classify(r)["derived_vat"] for r in sync.rows()}
        self.assertEqual(derived, {"local:1": False, "local:2": False, "local:3": True})

    def test_3_a_foreign_currency_is_not_shekels(self):
        self.give(ledger(1, currency="USD"), ledger(2))
        res = sync.run(self.book)
        self.assertEqual([p["id"] for p in res["posted"]], ["local:2"])
        self.assertIn("USD", self.why(res, 1))

    def test_4_every_document_is_read(self):
        self.give(*[ledger(i) for i in range(1, 1203)])
        self.assertEqual(len({r["id"] for r in sync.rows()}), 1202)
        self.assertEqual(len(sync.rows(limit=30)), 30)
        self.deaf = True
        with self.assertRaises(sync.Unavailable):
            sync.rows()

    def test_5_a_refused_document_does_not_stop_the_rest(self):
        self.book.close_period("2026-10")
        self.give(ledger(1), ledger(2, doc_date="05/10/2026"), ledger(3, doc_date="01/09/2026"))
        res = sync.run(self.book)
        self.assertEqual({p["id"] for p in res["posted"]}, {"local:1", "local:3"})
        self.assertIn("2026-10", self.why(res, 2))

    def test_6_an_entry_without_its_document_is_shown_until_it_is_reversed(self):
        self.give(ledger(1), ledger(2))
        sync.run(self.book)
        self.give(ledger(1), ledger(2, "cancelled"))
        res = sync.run(self.book)
        self.assertEqual([a["id"] for a in res["attention"]], ["local:2"])
        self.book.reverse(res["attention"][0]["entry"])
        again = sync.run(self.book)
        self.assertEqual((again["attention"], again["posted"]), ([], []))

    def test_7_a_second_pass_posts_nothing(self):
        self.give(ledger(1), ledger(2))
        self.assertEqual(len(sync.run(self.book)["posted"]), 2)
        self.assertEqual(sync.run(self.book)["posted"], [])

    def test_8_an_index_from_before_the_vat_column_opens(self):
        path = os.path.join(self.dir.name, "old.db")
        old = sqlite3.connect(path)
        old.executescript(core.SCHEMA.replace(", vat REAL", "").replace(", cancelled_by TEXT", ""))
        old.execute("INSERT INTO documents (id, provider, direction, type, ref, synced_at) "
                    "VALUES ('local:1', 'local', 'out', 'INVOICE', '{\"id\": \"1\"}', 1)")
        old.commit()
        old.close()
        index = core.Index(path)
        self.assertIsNone(index.list()[0]["vat"])
        index.replace_provider("local", [core.LedgerProvider._row(ledger(1, "cancelled", cancelled_by="2"))])
        self.assertEqual((index.list()[0]["vat"], index.list()[0]["cancelled_by"]), (180.0, "2"))

    def balances(self):
        out = {}
        for e in self.book.state["entries"]:
            for x in e["lines"]:
                out[x["account"]] = out.get(x["account"], 0) + (x["amount"] if x["side"] == "debit" else -x["amount"])
        return {k: v for k, v in out.items() if v}

    def test_9_an_invoice_and_its_credit_note_are_zero(self):
        note = ledger(2, doc_type="CREDIT_NOTE", total=-1180.0, vat=-180.0)
        gone = ledger(1, "cancelled", cancelled_by="2")
        self.give(gone, note)                                              # both new to the books
        res = sync.run(self.book)
        self.assertEqual((len(res["posted"]), res["attention"]), (2, []))
        self.assertEqual({a: v for a, v in self.balances().items() if a not in ("4010", "4090")}, {})
        self.assertEqual(sum(v for a, v in self.balances().items() if a in ("4010", "4090")), 0)
        self.book = books.Book(os.path.join(self.dir.name, "second.json"))
        self.give(ledger(1))
        sync.run(self.book)
        self.give(gone, note)                                              # the invoice was already in the books
        res = sync.run(self.book)
        self.assertEqual(([p["id"] for p in res["posted"]], res["attention"]), (["local:2"], []))
        self.assertEqual(self.balances().get("1100"), None)

    def test_10_a_reversed_entry_comes_back_only_when_the_document_changed(self):
        self.give(ledger(1), ledger(2))
        sync.run(self.book)
        self.book.reverse(self.book.entry_of("documents", "local:1")["id"])
        self.assertEqual(sync.run(self.book)["posted"], [])                 # a person's decision
        # a draft an older version posted: reversed, then issued with the same amounts
        self.give(ledger(1), ledger(2, "draft"))
        self.book.reverse(sync.run(self.book)["attention"][0]["entry"])
        self.give(ledger(1), ledger(2))                                    # …before any pass came between
        self.assertEqual([p["id"] for p in sync.run(self.book)["posted"]], ["local:2"])
        self.assertEqual(sync.run(self.book)["posted"], [])
        self.assertEqual(self.balances(), {"1100": 118000, "4010": -100000, "2100": -18000})
        # and one whose VAT is known now
        self.give(ledger(1), ledger(2, vat=0.0))
        self.book.reverse(sync.run(self.book)["attention"][0]["entry"])
        sync.run(self.book)
        self.assertEqual(self.balances(), {"1100": 118000, "4010": -118000})
        # the first was reversed unasked: a change of its document does not bring it back
        self.give(ledger(1, vat=0.0), ledger(2, vat=0.0))
        res = sync.run(self.book)
        self.assertEqual((res["posted"], res["attention"]), ([], []))

    def test_12_a_replacement_the_books_refuse_is_not_lost(self):
        self.give(ledger(1))
        sync.run(self.book)
        self.give(ledger(1, vat=0.0))
        self.book.reverse(sync.run(self.book)["attention"][0]["entry"])
        self.book.close_period("2026-11")
        for _ in range(2):
            res = sync.run(self.book)
            self.assertEqual((res["posted"], [a["id"] for a in res["attention"]]), ([], ["local:1"]))
        self.book.state["closed"].clear()
        self.assertEqual(len(sync.run(self.book)["posted"]), 1)
        self.assertEqual(self.balances(), {"1100": 118000, "4010": -118000})

    def test_13_a_credit_note_comes_off_the_turnover(self):
        self.give(ledger(1, "cancelled", cancelled_by="2"), ledger(2, doc_type="CREDIT_NOTE", total=-1180.0, vat=-180.0))
        sync.run(self.book)
        vat = self.book.vat_return("2026-11")
        self.assertEqual((vat["taxable_turnover_he"], vat["output_vat_he"], vat["due"]), (0, 0, 0))
        detail = self.book.pcn874("2026-11", "123456789")
        self.assertEqual((detail["records"], detail["vat_he"]), (2, 0))
        self.assertIn("-0000001000-0000000180", detail["text"])
        profit = self.book.pnl("2026-11-01", "2026-11-30")
        self.assertEqual((profit["income_total"], profit["net"], profit["gross"]), (0, 0, 0))
        sheet = self.book.balance_sheet()
        self.assertEqual((sheet["result_he"], sheet["balanced"]), (0, True))

    def test_14_an_invoice_receipt_is_a_sale_and_its_payment(self):
        self.give(ledger(1, doc_type="INVOICE_RECEIPT"))
        sync.run(self.book)
        left = {r["code"]: r["balance"] for r in self.book.trial_balance()["rows"]}
        self.assertEqual({k: v for k, v in left.items() if v}, {"1020": 118000, "4010": 100000, "2100": 18000})     # the customer owes nothing
        self.assertEqual(sync.run(self.book)["attention"], [])
        paid = sync.classify({"id": "indox:1", "direction": "in", "type": "INVOICE_RECEIPT", "state": "completed", "date": "2026-11-02", "total": 118, "vat": 18})
        self.assertEqual({(x["account"], x["side"]): x["amount"] for x in paid["lines"]},
                         {("6090", "debit"): 100.0, ("1320", "debit"): 18.0, ("2010", "credit"): 118.0, ("2010", "debit"): 118.0, ("1020", "credit"): 118.0})

    def test_11_a_negative_receipt_is_money_back(self):
        paid = ledger(1, "cancelled", doc_type="RECEIPT", vat=None, cancelled_by="2")
        back = ledger(2, doc_type="RECEIPT", total=-1180.0, vat=None)
        self.give(paid, back)
        self.assertEqual(len(sync.run(self.book)["posted"]), 2)
        self.assertEqual(self.balances(), {})
        # the old sync's entry for it: the same amount on the wrong side
        self.book = books.Book(os.path.join(self.dir.name, "second.json"))
        self.book.post({"date": "2026-11-03", "source": "documents", "source_ref": "local:2", "lines": [
            {"account": "1020", "side": "debit", "amount": 1180.0}, {"account": "1100", "side": "credit", "amount": 1180.0}]})
        res = sync.run(self.book)
        self.assertEqual([a["id"] for a in res["attention"]], ["local:2"])
        self.book.reverse(res["attention"][0]["entry"])
        sync.run(self.book)
        self.assertEqual(self.balances(), {})

    def test_13_a_whole_amount_is_shekels(self):
        for amount in (1000, 1000.0, "1000", "1,000", "₪1000.00"):
            kept = self.book.post({"date": "2026-11-03", "lines": [
                {"account": "1010", "side": "debit", "amount": amount},
                {"account": "1011", "side": "credit", "amount_agorot": 100000}]})["entry"]
            self.assertEqual((kept["total"], kept["total_he"]), (100000, 1000.0), repr(amount))
        for amount in (0, "", None):
            with self.assertRaises(books.Refused):
                self.book.post({"date": "2026-11-03", "lines": [{"account": "1010", "side": "debit", "amount": amount},
                                                                {"account": "1011", "side": "credit", "amount": amount}]})


if __name__ == "__main__":
    unittest.main()
