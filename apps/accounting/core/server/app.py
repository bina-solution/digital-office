"""accounting — the office's books, and the course that teaches them.

One app owns accounting: the chart, the journal, the ledger, VAT, the Israeli reports, and the reading
of «מסמכים» into entries. It never reaches into another app's store: documents are READ (documents.v1),
the business is read from «זהות» when it answers, and everything this app keeps lives in its own book.

Response envelope, the office's contract: {"ok": bool, "op": str, "data": …}.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import books
import israel
import sync

PORT = int(os.environ.get("ACCOUNTING_PORT", "8982"))
ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
COURSE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "content", "course")
BRAND_URL = os.environ.get("BRAND_URL", "").rstrip("/")
SYNC_INTERVAL = int(os.environ.get("ACCOUNTING_SYNC_SECONDS", "900"))

BOOK = books.book()
SYNC_STATE = {"last": 0, "result": None, "error": ""}


def ok(op, data, **extra):
    return 200, {"ok": True, "op": op, "data": data, **extra}


def fail(msg, code=400):
    return code, {"ok": False, "error": msg}


# ── the course ────────────────────────────────────────────────────────────────────────────────────

def course_index():
    chapters = []
    for ch in israel.CURRICULUM_INDEX:
        num, title, level, summary = ch
        chapters.append({"id": num, "title": title, "level": level, "summary": summary,
                         "file": "%s-%s" % (num, _slug(num))})
    files = sorted(os.listdir(COURSE)) if os.path.isdir(COURSE) else []
    return {"chapters": chapters, "files": files, "count": len(chapters),
            "about": "12 פרקים שנכתבו על ידי הלשכה מעל המקורות הפתוחים: חוק מע\"מ, פקודת מס הכנסה, "
                     "תקנות ניהול ספרים ופרסומי רשות המסים. אינו העתקה של ספר מוגן."}


def _slug(num):
    for name in os.listdir(COURSE):
        if name.startswith(num + "-"):
            return name[len(num) + 1:-3]
    return ""


def chapter(num):
    num = str(num).zfill(2)[:2]
    for name in sorted(os.listdir(COURSE)):
        if re.match(r"^%s-" % num, name) and name.endswith(".md"):
            with open(os.path.join(COURSE, name), encoding="utf-8") as f:
                text = f.read()
            title = next((c[1] for c in israel.CURRICULUM_INDEX if c[0] == num), name)
            return {"id": num, "title": title, "file": name, "md": text}
    return None


# ── the brand: who the business is (read, never copied) ──────────────────────────────────────────

def brand():
    if not BRAND_URL:
        return {"available": False}
    try:
        with urllib.request.urlopen(BRAND_URL + "/api/brand", timeout=6) as r:
            d = json.loads(r.read().decode("utf-8"))
        b = d["brand"]
        return {"available": True, "name": b.get("name") or b.get("legal_name") or "",
                "vat_id": re.sub(r"\D", "", str(b.get("business_number") or "")), "kind": b.get("entity_type") or "",
                "raw_keys": sorted(b.keys()) if isinstance(b, dict) else []}
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return {"available": False, "error": str(e)}


def calendar():
    """The office's calendar asks for it (`calendar-feed.v1`): what the business files, last year to next."""
    b = brand()
    if BRAND_URL and not b["available"]:
        return 503, {"ok": False, "error": "«זהות» לא ענתה, ולכן לא ידוע איזה עסק זה"}
    y = datetime.date.today().year
    return 200, {"schema": "calendar.v1", "he": "הנהלת חשבונות", "en": "Accounting", "colour": "olive",
                 "events": israel.dues(b.get("kind", ""), (y - 1, y, y + 1))}        # what is no longer sent goes


# ── operations ────────────────────────────────────────────────────────────────────────────────────

def op_accounts(q):
    return ok("accounts", {"rows": BOOK.accounts(), "count": len(BOOK.accounts())})


def op_add_account(body):
    acc = BOOK.add_account(body.get("code"), body.get("name") or "",
                           body.get("class") or "", body.get("nature"), body.get("tag") or "custom")
    return ok("account.add", acc)


def op_journal(q):
    rows = BOOK.entries(q.get("from", [None])[0], q.get("to", [None])[0],
                        q.get("account", [None])[0], int(q.get("limit", ["200"])[0]))
    return ok("journal", {"rows": rows, "count": len(rows)})


def op_post(body):
    res = BOOK.post(body, actor=body.get("actor") or "api")
    code = 201 if res.get("posted") else 200
    return code, {"ok": True, "op": "journal.post", "data": res}


def op_reverse(body):
    return ok("journal.reverse", BOOK.reverse(body.get("entry"), body.get("memo") or ""))


def op_trial(q):
    return ok("trial_balance", BOOK.trial_balance(q.get("from", [None])[0], q.get("to", [None])[0]))


def op_pnl(q):
    return ok("profit_and_loss", BOOK.pnl(q.get("from", [None])[0], q.get("to", [None])[0]))


def op_balance(q):
    return ok("balance_sheet", BOOK.balance_sheet(q.get("as_of", [None])[0]))


def op_vat(q):
    period = q.get("period", [None])[0]
    if not period:
        return fail("period חסר (YYYY-MM)")
    return ok("vat.return", BOOK.vat_return(period))


def op_874(q):
    period = q.get("period", [None])[0]
    if not period:
        return fail("period חסר (YYYY-MM)")
    bid = re.sub(r"\D", "", q.get("business_id", [""])[0]) or brand().get("vat_id") or ""
    if len(bid) > 9:                                     # its place in the file is nine digits wide
        return fail("מספר העסק הוא 9 ספרות, וכאן יש %d" % len(bid))
    return ok("pcn874", BOOK.pcn874(period, bid))


def op_form(q, form):
    year = q.get("year", [None])[0]
    if not year:
        return fail("year חסר (YYYY)")
    if form == "611":
        return ok("form.611", BOOK.form_611(year))
    if form == "1214":
        return ok("form.1214", BOOK.form_1214(year))
    return fail("טופס לא נתמך: %s" % form, 404)


def op_reports(body):
    return ok("reports", {"forms": [{"id": k, **v} for k, v in israel.FORMS.items()]})


def op_terms(body):
    return ok("language", {
        "terms": [{"he": h, "en": e, "what": w} for h, e, w in israel.TERMS],
        "classes": israel.CLASS_HE,
        "vat_rates": israel.VAT_RATES,
        "vat_as_of": israel.VAT_AS_OF,
        "allocation": israel.ALLOCATION_THRESHOLD,
        "osek_patur": israel.OSEK_PATUR_CEILING,
        "rules": [{"id": r["id"], "he": r["he"], "when": r["when"]} for r in israel.DOC_RULES],
    })


def op_sync(q):
    """Read the documents index and post what is an accounting event. Idempotent by design; every document unless
    `limit` is asked."""
    try:
        limit = int(q["limit"][0]) if q.get("limit") else None
    except ValueError:
        return fail("limit הוא מספר", 400)
    dry = q.get("dry", ["0"])[0] in ("1", "true", "yes")
    try:
        if dry:
            got = sync.rows(limit=limit)
            return ok("documents.sync", {"read": len(got), "posted": [], "skipped": [], "attention": [],
                                         "plans": [sync.classify(r) for r in got], "dry": True})
        res = sync.run(BOOK, limit)
    except sync.Unavailable as e:
        SYNC_STATE["error"] = str(e)
        return fail("«מסמכים» אינו זמין: %s" % e, 503)
    _synced(res)
    return ok("documents.sync", {**res, "plans": [], "dry": False})


def _synced(res):
    import time as _t
    SYNC_STATE.update({"last": int(_t.time()), "error": "",
                       "result": {"read": res["read"], "posted": len(res["posted"])},
                       "attention": res["attention"][:50]})


def op_classify(q):
    limit = int(q.get("limit", ["50"])[0])
    try:
        rows = sync.rows(limit=limit)
    except sync.Unavailable as e:
        return fail("«מסמכים» אינו זמין: %s" % e, 503)
    return ok("documents.classify", {"rows": [sync.classify(r) for r in rows]})


def op_state(q):
    st = BOOK.state
    return ok("state", {
        "entries": len(st["entries"]), "accounts": len(BOOK.accounts()),
        "closed_periods": sorted(st["closed"]), "posted_sources": len(st["sources"]),
        "documents": sync.health(), "sync": SYNC_STATE,
        "book": BOOK.path, "brand": brand(),
    })


def op_close(body):
    return ok("period.close", BOOK.close_period(body.get("period")))


def op_periods(q):
    st = BOOK.state
    months = sorted({e["date"][:7] for e in st["entries"]})
    return ok("periods", {"months": months, "closed": sorted(st["closed"])})


ROUTES = {
    ("GET", "/api/accounts"): op_accounts,
    ("POST", "/api/accounts"): op_add_account,
    ("GET", "/api/journal"): op_journal,
    ("POST", "/api/journal"): op_post,
    ("POST", "/api/journal/reverse"): op_reverse,
    ("GET", "/api/trial-balance"): op_trial,
    ("GET", "/api/profit-loss"): op_pnl,
    ("GET", "/api/balance-sheet"): op_balance,
    ("GET", "/api/vat"): op_vat,
    ("GET", "/api/pcn874"): op_874,
    ("GET", "/api/reports"): op_reports,
    ("GET", "/api/language"): op_terms,
    ("GET", "/api/course"): lambda q: ok("course", course_index()),
    ("GET", "/api/documents/classify"): op_classify,
    ("GET", "/api/state"): op_state,
    ("GET", "/api/periods"): op_periods,
    ("POST", "/api/periods/close"): op_close,
    ("POST", "/api/documents/sync"): op_sync,
}

MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml",
        ".json": "application/json; charset=utf-8", ".md": "text/markdown; charset=utf-8"}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code, payload, ctype="application/json; charset=utf-8", raw=None):
        body = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _static(self, path):
        rel = path.lstrip("/") or "index.html"
        full = os.path.normpath(os.path.join(ROOT, rel))
        if not full.startswith(ROOT) or not os.path.isfile(full):
            return self._send(404, {"ok": False, "error": "not found"})
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as f:
            return self._send(200, None, MIME.get(ext, "application/octet-stream"), raw=f.read())

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        q = parse_qs(u.query)
        if p == "/healthz":
            return self._send(200, {"ok": True})
        if p == "/.well-known/calendar.json":
            return self._send(*calendar())
        if p == "/api/course-index":
            return self._send(*ok("course", course_index()))
        m = re.match(r"^/api/course/(\d{1,2})$", p)
        if m:
            ch = chapter(m.group(1))
            return self._send(*(ok("course.chapter", ch) if ch else fail("פרק לא נמצא", 404)))
        m = re.match(r"^/api/forms/(1214|611)$", p)
        if m:
            return self._send(*op_form(q, m.group(1)))
        fn = ROUTES.get(("GET", p))
        if fn:
            code, payload = fn(q)
            return self._send(code, payload)
        if p.startswith("/api/"):
            return self._send(404, {"ok": False, "error": "no such op: %s" % p})
        # The address is the state: a screen of ours (`/ledger/1100`, `/course/02`) is not a file,
        # so the page is served and its router reads the path out of the URL.
        if p != "/" and not os.path.splitext(p)[1]:
            return self._static("/index.html")
        return self._static(p)

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        n = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except ValueError:
            return self._send(400, {"ok": False, "error": "גוף הבקשה אינו JSON"})
        fn = ROUTES.get(("POST", u.path))
        if not fn:
            return self._send(404, {"ok": False, "error": "no such op: %s" % u.path})
        try:
            code, payload = fn(body if u.path != "/api/documents/sync" else q)
        except books.Refused as e:
            return self._send(e.code, {"ok": False, "error": e.detail})
        return self._send(code, payload)

    def log_message(self, *a):
        pass


def _loop():
    """A quiet sync: read «מסמכים» and post what is new, so the books follow the office without a hand."""
    import time as _t
    while True:
        _t.sleep(SYNC_INTERVAL)
        try:
            _synced(sync.run(BOOK))
        except Exception as e:                       # a failing neighbour must not stop the books
            SYNC_STATE["error"] = str(e)


if __name__ == "__main__":
    if sync.DOCUMENTS and os.environ.get("ACCOUNTING_SYNC", "1") not in ("0", "false", "no"):
        threading.Thread(target=_loop, daemon=True).start()
    print("accounting on :%d (book %s)" % (PORT, BOOK.path), flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
