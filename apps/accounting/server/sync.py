"""sync — reading «מסמכים» and turning every document that is an accounting event into an entry.

The boundary is the point: this app never writes to another app's store. It READS the documents index
(`documents.v1`), decides what the document means in the books, and posts. `source`+`source_ref` make
the read repeatable — a sync every hour posts nothing twice.

A document that is not an accounting event (הצעת מחיר, הזמנה, NDA) is kept as a document and is NOT
posted. That is a decision, not a gap: a quote is not income.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

import israel

DOCUMENTS = os.environ.get("DOCUMENTS_URL", "http://documents:8080").rstrip("/")
TIMEOUT = float(os.environ.get("DOCUMENTS_TIMEOUT", "20"))


class Unavailable(Exception):
    pass


def _get(path):
    url = DOCUMENTS + path
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Unavailable("%s: %s" % (url, e))


def health():
    try:
        _get("/api/documents?limit=1")
        return {"ok": True, "endpoint": DOCUMENTS}
    except Unavailable as e:
        return {"ok": False, "endpoint": DOCUMENTS, "error": str(e)}


def rows(limit=500, direction=None, date_from=None, date_to=None):
    q = "/api/documents?limit=%d" % int(limit)
    if direction:
        q += "&direction=" + direction
    got = _get(q)
    if not got.get("ok"):
        raise Unavailable("documents answered %r" % (got,))
    out = got.get("data", {}).get("rows", [])
    if date_from:
        out = [r for r in out if str(r.get("date") or "") >= date_from]
    if date_to:
        out = [r for r in out if str(r.get("date") or "") <= date_to]
    return out


def rule_for(row):
    """Which accounting event is this document? The first rule that names it wins."""
    typ = row.get("type") or ""
    direc = row.get("direction") or ""
    if row.get("provider") == "drive" or direc == "file":
        return None
    for rule in israel.DOC_RULES:
        w = rule["when"]
        if w.get("type") and isinstance(w["type"], list) and typ not in w["type"]:
            continue
        if w.get("direction") not in (None, "any", direc):
            continue
        return rule
    return None


def amounts(row):
    """total, net and VAT in agorot. The document's own VAT wins; otherwise it is derived at the
    rate in force on its date — and derived VAT is marked as derived, so a reader knows."""
    total = row.get("total")
    if total in (None, ""):
        return None
    total_a = int(round(float(total) * 100))
    vat_a = row.get("vat")
    derived = False
    if vat_a in (None, ""):
        rate = israel.vat_rate(row.get("date") or "")
        vat_a = int(round(total_a - total_a / (1.0 + rate)))
        derived = True
    else:
        vat_a = int(round(float(vat_a) * 100))
    net_a = total_a - vat_a
    return {"total": total_a, "net": net_a, "vat": vat_a, "derived": derived}


def classify(row):
    """What would be posted, without posting it. This is the screen the owner reviews."""
    rule = rule_for(row)
    if rule is None:
        if row.get("provider") == "drive" or row.get("direction") == "file":
            return {"id": row.get("id"), "skip": "קובץ, לא מסמך חשבונאי"}
        return {"id": row.get("id"), "skip": "אין כלל"}
    name = row.get("type_name") or row.get("type")
    if not rule["lines"]:
        return {"id": row.get("id"), "type": name, "rule": rule["id"],
                "skip": rule["he"]}
    am = amounts(row)
    if not am:
        return {"id": row.get("id"), "type": name, "rule": rule["id"],
                "skip": "אין סכום על המסמך — לא ניתן לרשום"}
    lines = []
    for ln in rule["lines"]:
        amt = {"total": am["total"], "net": am["net"], "vat": am["vat"]}[ln["amount"]]
        if amt == 0:
            continue
        acct = None
        lines.append({"account": ln["account"], "side": ln["side"],
                      "amount": round(amt / 100.0, 2)})
    return {"id": row.get("id"), "date": row.get("date"), "type": name,
            "party": row.get("party"), "number": row.get("number"),
            "rule": rule["id"], "why": rule["he"], "lines": lines,
            "derived_vat": am["derived"],
            "allocation": row.get("allocation_number") or "",
            "needs_allocation": (row.get("type") in ("INVOICE", "INVOICE_RECEIPT")
                                 and (am["net"] / 100.0) >= israel.allocation_threshold(row.get("date") or ""))}


def post(book, row, actor="documents-sync"):
    """Post one document. Returns what happened, always with a reason."""
    plan = classify(row)
    if plan.get("skip"):
        return {"id": plan["id"], "posted": False, "skip": plan["skip"]}
    lines = [{"account": l["account"], "side": l["side"],
              "amount_agorot": int(round(l["amount"] * 100))} for l in plan["lines"]]
    if not lines:
        return {"id": plan["id"], "posted": False, "skip": "אין שורות"}
    res = book.post({
        "date": plan["date"], "memo": "%s %s %s" % (plan["type"], plan["number"] or "", plan["party"] or ""),
        "source": "documents", "source_ref": plan["id"], "document": plan["id"],
        "lines": lines,
    }, actor=actor)
    return {"id": plan["id"], **res, "plan": plan}
