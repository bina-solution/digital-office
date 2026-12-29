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

import books
import israel

#: empty: this office has no «מסמכים» (a phone, app.json `runtime`) — said at once, and never asked for over the network
DOCUMENTS = os.environ.get("DOCUMENTS_URL", "http://documents:8080").rstrip("/")
TIMEOUT = float(os.environ.get("DOCUMENTS_TIMEOUT", "20"))


class Unavailable(Exception):
    pass


def _get(path):
    if not DOCUMENTS:
        raise Unavailable("היישום אינו מותקן בלשכה הזו")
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


PAGE = 500


def rows(limit=None, direction=None, date_from=None, date_to=None):
    """The documents, newest first: every one, or the newest `limit`. Read page by page until an EMPTY page — the list
    is by date, so a document entered late sits deep in it and a first page alone never reaches it (DGO-2929)."""
    out, seen = [], set()
    while limit is None or len(out) < limit:
        q = "/api/documents?limit=%d&offset=%d" % (PAGE if limit is None else min(PAGE, limit - len(out)), len(out))
        if direction:
            q += "&direction=" + direction
        got = _get(q)
        if not got.get("ok"):
            raise Unavailable("documents answered %r" % (got,))
        page = got.get("data", {}).get("rows", [])
        if not page:
            break
        ids = {r.get("id") for r in page}
        if ids <= seen:
            raise Unavailable("documents answered the same page twice")
        seen |= ids
        out += page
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


#: The states in which a document IS an event: the ledger's own (a draft is not a document yet) and INDOX's, whose
#: COMPLETED is the only one a person or the machine is done with. A state not listed here is not posted, and is named.
FINAL = ("issued", "sent", "paid", "completed")
STATE_HE = {"draft": "טיוטה — עוד לא מסמך", "cancelled": "בוטל", "": "בלי מצב"}


def standing(row):
    """Why this document is not posted now, or "" when it may be. A cancelled document that ANOTHER document cancels
    (a tax invoice by its credit note, an imported receipt by a negative one) stood until then: both are posted and they
    come to zero. Leaving the first out would post the reversal of a sale the books never had."""
    state = str(row.get("state") or "").strip().lower()
    if state not in FINAL and not (state == "cancelled" and row.get("cancelled_by")):
        return "%s — לא נרשם" % STATE_HE.get(state, "עוד בטיפול (%s)" % (row.get("state") or ""))
    cur = str(row.get("currency") or "ILS").strip().upper()
    if cur not in ("ILS", "NIS", "₪"):
        return "מטבע זר (%s): הספרים בשקלים, ונדרש שער — לא נרשם" % cur
    return ""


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
    held = standing(row)
    if held:
        return {"id": row.get("id"), "type": name, "rule": rule["id"], "skip": held}
    am = amounts(row)
    if not am:
        return {"id": row.get("id"), "type": name, "rule": rule["id"],
                "skip": "אין סכום על המסמך — לא ניתן לרשום"}
    lines = []
    for ln in rule["lines"]:
        amt = {"total": am["total"], "net": am["net"], "vat": am["vat"]}[ln["amount"]]
        if amt == 0:
            continue
        side = ln["side"]
        if amt < 0 and row.get("type") != "CREDIT_NOTE":     # a negative receipt is money back: the other side of the
            side = "credit" if side == "debit" else "debit"  # books. A credit note's own rule is written reversed already
        lines.append({"account": ln["account"], "side": side, "amount": round(abs(amt) / 100.0, 2)})
    return {"id": row.get("id"), "date": row.get("date"), "type": name,
            "party": row.get("party"), "number": row.get("number"),
            "rule": rule["id"], "why": rule["he"], "lines": lines,
            "derived_vat": am["derived"],
            "allocation": row.get("allocation_number") or "",
            "needs_allocation": (row.get("type") in ("INVOICE", "INVOICE_RECEIPT")
                                 and (am["net"] / 100.0) >= israel.allocation_threshold(row.get("date") or ""))}


def post(book, row, actor="documents-sync", replace=False):
    """Post one document (`replace`: in the place of its flagged, reversed entry). Returns what happened, always with a
    reason."""
    plan = classify(row)
    if plan.get("skip"):
        return {"id": plan["id"], "posted": False, "skip": plan["skip"]}
    lines = [{"account": l["account"], "side": l["side"],
              "amount_agorot": int(round(l["amount"] * 100))} for l in plan["lines"]]
    if not lines:
        return {"id": plan["id"], "posted": False, "skip": "אין שורות"}
    res = (book.replace if replace else book.post)({
        "date": plan["date"], "memo": "%s %s %s" % (plan["type"], plan["number"] or "", plan["party"] or ""),
        "source": "documents", "source_ref": plan["id"], "document": plan["id"],
        "lines": lines,
    }, actor=actor)
    return {"id": plan["id"], **res, "plan": plan}


#: agorot a line may differ by and still say the same: a VAT once derived and a VAT read off the document round apart
ROUNDING = 2


def same(plan, entry):
    """Does the entry the books hold say what the document says now?"""
    if plan["date"] and str(plan["date"])[:10] != entry["date"]:       # with no date of its own it was posted on its day
        return False
    now = {(l["account"], l["side"]): int(round(l["amount"] * 100)) for l in plan["lines"]}
    held = {(l["account"], l["side"]): l["amount"] for l in entry["lines"]}
    return all(abs(now.get(k, 0) - held.get(k, 0)) <= ROUNDING for k in now.keys() | held.keys())


def run(book, limit=None, actor="documents-sync"):
    """One pass over the documents: {read, posted, skipped, attention}. A document the books refuse (a closed period,
    a line of zero) is skipped with the books' own words and never stops the pass.

    `attention` — an entry the books hold that is not what its document says: a draft an older version posted, a document
    cancelled since, a negative receipt that was posted as money in. It is flagged, and a person reverses it; the sync
    does not. Once it is reversed, the sync posts the document right when it stands. An entry a person reversed without
    being asked stays reversed: that was their decision."""
    got = rows(limit)
    posted, skipped, attention = [], [], []
    for row in got:
        plan, held = classify(row), book.entry_of("documents", row.get("id"))
        asked = bool(held and held.get("reversed_by") and held.get("flagged"))
        if held and not held.get("reversed_by"):
            off = bool(plan.get("skip")) or not same(plan, held)
            book.flag(held["id"], off)
            if off:
                why = plan.get("skip") or "הפקודה בספרים אינה מה שכתוב במסמך עכשיו"
                attention.append({"id": row.get("id"), "entry": held["id"], "why": why})
        try:
            res = post(book, row, actor=actor, replace=asked)
        except books.Refused as e:
            res = {"id": row.get("id"), "posted": False, "skip": e.detail}
            if asked:                                      # reversed as asked, and its right entry did not get in yet
                attention.append({"id": row.get("id"), "entry": held["id"], "why": "הפקודה בוטלה, והנכונה לא נרשמה: " + e.detail})
        if res.get("posted"):
            posted.append({"id": res["id"], "entry": res.get("entry", {}).get("id") or "", "why": ""})
        else:
            skipped.append({"id": res.get("id"), "entry": "", "why": res.get("skip") or res.get("reason") or ""})
    return {"read": len(got), "posted": posted, "skipped": skipped, "attention": attention}
