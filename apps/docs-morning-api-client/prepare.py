"""prepare — a document, asked in the DGO's words, becomes morning's own body, with every sum worked out and every rule
checked BEFORE morning is asked for anything. Pure: no network, no clock of its own, no store.

morning has no draft: `POST /documents` creates a real, numbered document and may e-mail it to the customer. So nothing
here is ever sent to be created; what comes out is shown to a person first (app.py)."""
from __future__ import annotations

import hashlib
import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from morning import CODE_OF, PAY_MAKES, PAY_TYPES, ROW_VAT, TYPES

#: what may be prepared. Donations, deposits and purchase orders are read here and made in morning itself.
MAKES = ("QUOTE", "ORDER", "SHIPMENT", "RETURN_NOTE", "PAYMENT_REQUEST", "INVOICE", "INVOICE_RECEIPT", "CREDIT_NOTE", "RECEIPT")
PAID = ("INVOICE_RECEIPT", "RECEIPT")
FIELDS = {"type", "client", "rows", "payments", "date", "due", "currency", "lang", "description", "remarks", "links", "send_to", "cancels", "caller", "ref"}
CLIENT = {"id", "name", "tax_id", "address", "city", "zip", "phone", "country"}
ROW = {"description", "quantity", "price", "vat", "item", "sku"}
PAY = {"by", "amount", "date", "bank", "branch", "account", "cheque", "card_last4", "transaction"}
#: a tax invoice whose sum before VAT reaches this, in shekels, needs an allocation number, and that needs the customer's
#: tax id (the Tax Authority's schedule; the same rows as accounting's israel.py ALLOCATION_THRESHOLD)
ALLOCATION = (("2024-05-05", 25_000), ("2025-01-01", 20_000), ("2026-01-01", 10_000), ("2026-06-01", 5_000))
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
CENT = Decimal("0.01")


class Refused(ValueError):
    pass


def money(v, what: str) -> Decimal:
    try:
        d = Decimal(str(v).replace(",", ""))
    except (InvalidOperation, ValueError):
        raise Refused(f"{what}: {v!r} is not a number") from None
    if not d.is_finite():
        raise Refused(f"{what}: {v!r} is not a number")
    return d


def cents(d: Decimal) -> Decimal:
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def _only(d, allowed: set, what: str) -> dict:
    if not isinstance(d, dict):
        raise Refused(f"{what} is an object")
    odd = sorted(set(d) - allowed)
    if odd:                                      # a field dropped in silence is a document that says less than was asked
        raise Refused(f"{what}: unknown field {', '.join(odd)} (the fields are {', '.join(sorted(allowed))})")
    return d


def _day(v, what: str) -> str:
    s = str(v or "")
    if not DAY.match(s):
        raise Refused(f"{what}: a day is written YYYY-MM-DD")
    return s


def threshold(day: str) -> int:
    best = ALLOCATION[0][1]
    for since, amount in ALLOCATION:
        if day >= since:
            best = amount
    return best


def sums(rows: list, exempt_business: bool) -> dict:
    """{net, exempt, vat, total} of the asked rows, as the customer will read them. Each row says its own VAT rate."""
    due = free = tax = Decimal(0)
    for r in rows:
        line, kind, rate = r["quantity"] * r["price"], r["vat"], r["rate"]
        if kind == "exempt" or exempt_business:
            free += line
            continue
        base = line / (1 + rate) if kind == "included" else line
        due, tax = due + base, tax + base * rate
    net, exempt, vat = cents(due), cents(free), cents(tax)
    return {"net": net, "exempt": exempt, "vat": vat, "total": net + exempt + vat}


def build(ask: dict, info: dict, client: dict | None, today: str, origin: dict | None = None) -> dict:
    """-> {body, view}. `info` is morning's /documents/info for this type; `client` the customer on file, when one was
    named by id; `origin` the invoice this document cancels, whole. Raises Refused in a sentence."""
    _only(ask, FIELDS, "the document")
    if ask.get("cancels") and not origin:
        raise Refused("cancels takes a whole invoice and nothing else; a part of one is credited with links")
    word = str(ask.get("type") or "").upper()
    if word not in MAKES:
        raise Refused(f"type is one of {', '.join(MAKES)}")
    code, day = CODE_OF[word], _day(ask.get("date") or today, "date")
    currency, lang = str(ask.get("currency") or "ILS").upper(), str(ask.get("lang") or "he")
    if currency != "ILS":                        # morning takes a foreign sum at a rate of 1 to the shekel unless it is told one
        raise Refused("only a document in shekels is prepared here: make one in another currency in morning itself")
    if lang not in ("he", "en"):
        raise Refused("lang is he or en")
    warnings: list[str] = []

    # the customer
    asked = _only(ask.get("client") or {}, CLIENT, "client")
    if asked.get("id"):
        if len(asked) > 1:
            raise Refused("client: an id of a customer on file, or a new customer's details, not both")
        if not client:
            raise Refused("client: no such customer in morning")
        who = {"name": client["name"], "tax_id": client.get("tax_id"), "id": client["id"]}
        body_client: dict = {"id": client["id"]}
    else:
        if not str(asked.get("name") or "").strip():
            raise Refused("client: a name, or the id of a customer on file")
        who = {"name": asked["name"].strip(), "tax_id": str(asked.get("tax_id") or "") or None, "id": None}
        names = {"name": "name", "tax_id": "taxId", "address": "address", "city": "city", "zip": "zip", "phone": "phone", "country": "country"}
        body_client = {names[k]: str(v).strip() for k, v in asked.items() if v not in (None, "")}
    send_to = [str(m).strip() for m in _list(ask, "send_to")]
    for m in send_to:
        if not MAIL.match(m):
            raise Refused(f"send_to: {m!r} is not an e-mail address")
    body_client["emails"] = send_to            # said even when empty: morning mails whoever stands here
    mailed = list(send_to)
    if client and client.get("emailed") and client.get("emails"):
        mailed = list(dict.fromkeys(mailed + client["emails"]))
        warnings.append("morning שולח ללקוח הזה כל מסמך במייל, לפי ההגדרה שלו בכרטיס הלקוח")

    # the rows
    rate = Decimal(str(info.get("vatRate") if info.get("vatRate") is not None else "0.18"))
    exempt_business = bool(info.get("exemption"))
    rows = []
    for i, r in enumerate(_list(ask, "rows"), 1):
        _only(r, ROW, f"row {i}")
        if not str(r.get("description") or "").strip():
            raise Refused(f"row {i}: what is it for?")
        vat = str(r.get("vat") or "added")
        if vat not in ROW_VAT:
            raise Refused(f"row {i}: vat is added, included or exempt")
        q, p = money(r.get("quantity", 1), f"row {i} quantity"), money(r.get("price"), f"row {i} price")
        if q <= 0:
            raise Refused(f"row {i}: the quantity is more than 0")
        rows.append({"description": str(r["description"]).strip(), "quantity": q, "price": p, "vat": vat, "item": r.get("item"), "sku": r.get("sku"), "rate": rate})
    if origin:                                   # the rate of the day it was made, not of today
        for r, was in zip(rows, origin.get("income") or []):
            r["rate"] = Decimal(str(was["vatRate"])) if was.get("vatRate") is not None else rate
    if word != "RECEIPT" and not rows:
        raise Refused("a document needs at least one row")
    if word == "RECEIPT" and rows:
        raise Refused("a receipt has payments, not rows")
    free = {r["vat"] == "exempt" for r in rows}
    if len(free) == 2 and (info.get("settings") or {}).get("mixedVatEnabled") is False:
        raise Refused("this business does not mix rows with VAT and rows without it in one document")
    total = sums(rows, exempt_business)
    if origin and abs(total["total"] - money(origin.get("amount"), "the invoice")) > CENT / 2:
        raise Refused(f"the credit note would come to {total['total']} and the invoice is {origin.get('amount')}: cancel it in morning itself")

    # the money that came in
    pays, paid = [], Decimal(0)
    for i, p in enumerate(_list(ask, "payments"), 1):
        _only(p, PAY, f"payment {i}")
        if p.get("by") not in PAY_MAKES:
            raise Refused(f"payment {i}: by is one of {', '.join(PAY_MAKES)}")
        if p["by"] == "cheque" and not all(str(p.get(k) or "").strip() for k in ("bank", "branch", "account", "cheque")):
            raise Refused(f"payment {i}: a cheque needs bank, branch, account and cheque")
        amount = money(p.get("amount"), f"payment {i} amount")
        if amount <= 0:
            raise Refused(f"payment {i}: the amount is more than 0")
        paid += amount
        row = {"date": _day(p.get("date") or day, f"payment {i} date"), "type": PAY_TYPES[p["by"]], "price": float(amount), "currency": currency}
        for ours, theirs in (("bank", "bankName"), ("branch", "bankBranch"), ("account", "bankAccount"), ("cheque", "chequeNum"), ("card_last4", "cardNum"), ("transaction", "transactionId")):
            if p.get(ours):
                row[theirs] = str(p[ours])
        pays.append(row)
    if pays and word not in PAID:
        raise Refused("payments belong to a receipt or to an invoice-receipt")
    if word in PAID and not pays:
        raise Refused("a receipt says how it was paid: payments")
    if word == "RECEIPT":
        total = {"net": Decimal(0), "exempt": Decimal(0), "vat": Decimal(0), "total": cents(paid)}
    elif word == "INVOICE_RECEIPT" and abs(cents(paid) - total["total"]) > CENT:
        raise Refused(f"the payments come to {cents(paid)}, the document to {total['total']}")
    if total["total"] <= 0:
        raise Refused("the document comes to 0 or less")

    # the law
    if word in ("INVOICE", "INVOICE_RECEIPT") and not exempt_business:
        least = threshold(day)
        if total["net"] >= least and not who["tax_id"]:
            raise Refused(f"a tax invoice of {least:,} ILS or more before VAT needs the customer's tax id (an allocation number)")
    last = str(info.get("lastDocumentDate") or "")[:10]
    if last and day < last and word in ("INVOICE", "INVOICE_RECEIPT", "CREDIT_NOTE", "RECEIPT"):
        raise Refused(f"the last {TYPES[code][1]} is dated {last}: a new one cannot be earlier")
    links = [str(x) for x in _list(ask, "links")]
    if word == "CREDIT_NOTE" and not links and not ask.get("cancels"):
        raise Refused("a credit note names the invoice it credits: links or cancels")

    body: dict = {"type": code, "date": day, "lang": lang, "currency": currency, "vatType": 0 if exempt_business or free != {True} and len(free) < 2 else 2 if len(free) == 2 else 1,
                  "rounding": False, "client": body_client,          # said, so that the business's own default never changes a sum that was shown
                  "income": [{"description": r["description"], "quantity": float(r["quantity"]), "price": float(r["price"]), "currency": currency,
                              "vatType": ROW_VAT[r["vat"]], **({"itemId": r["item"]} if r["item"] else {}), **({"catalogNum": r["sku"]} if r["sku"] else {}),
                              **({"vatRate": float(r["rate"])} if origin else {})} for r in rows]}
    if pays:
        body["payment"] = pays
    if ask.get("due"):
        body["dueDate"] = _day(ask["due"], "due")
    for k in ("description", "remarks"):
        if ask.get(k):
            body[k] = str(ask[k])
    if ask.get("cancels"):
        body["linkedDocumentIds"], body["linkType"] = [str(ask["cancels"])] + links, "cancel"
    elif links:
        body["linkedDocumentIds"], body["linkType"] = links, "link"
    view = {"type": word, "type_he": TYPES[code][1], "client": who, "date": day, "currency": currency, "will_mail": mailed, "number": info.get("number"),
            "vat_rate": 0 if not rows or exempt_business else float(rows[0]["rate"]), "rows": [{**r, "quantity": float(r["quantity"]), "price": float(r["price"]), "rate": float(r["rate"])} for r in rows],
            "payments": [{"by": p["by"], "amount": b["price"], "date": b["date"]} for p, b in zip(ask.get("payments") or [], pays)],
            "due": body.get("dueDate"), "description": body.get("description"), "remarks": body.get("remarks"), "lang": lang,
            **{k: float(v) for k, v in total.items()}, "cancels": ask.get("cancels") or None, "cancels_number": str(origin.get("number") or "") if origin else None,
            "links": links, "warnings": warnings}
    return {"body": body, "view": view}


def _list(ask: dict, key: str) -> list:
    v = ask.get(key)
    if v is not None and not isinstance(v, list):
        raise Refused(f"{key} is a list")
    return v or []


def code_of(env: str, body: dict, pid: str) -> str:
    """The code a person approves: of this body, in this environment, prepared this once. Another word, sum or customer is
    another code, and so is the same document prepared again."""
    return hashlib.sha256((env + "\n" + pid + "\n" + json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))).encode()).hexdigest()[:12]


def cancelling(doc: dict) -> dict:
    """What asks for the credit note that cancels `doc` (morning's own full document): its rows, its customer, all of it."""
    if doc.get("type") not in (305, 320):
        raise Refused("only a tax invoice is cancelled by a credit note; close or answer the others in morning")
    if doc.get("status") == 4:
        raise Refused("this document is already cancelled")
    if doc.get("cancellable") is False:
        raise Refused("morning says this document cannot be cancelled")
    if (doc.get("currency") or "ILS") != "ILS":
        raise Refused("this invoice is not in shekels: cancel it in morning, so the rate stays its own")
    back = {v: ("exempt" if doc.get("vatType") == 1 else k) for k, v in ROW_VAT.items()}
    rows = [{"description": r.get("description") or "—", "quantity": r.get("quantity") or 1, "price": r.get("price"), "vat": back.get(r.get("vatType") or 0, "added")} for r in doc.get("income") or []]
    c = doc.get("client") or {}
    client = {"id": c["id"]} if c.get("id") else {k: v for k, v in (("name", c.get("name")), ("tax_id", c.get("taxId"))) if v}
    if doc.get("discount") or doc.get("rounding"):
        raise Refused("this invoice has a discount or a rounding: cancel it in morning, so the sums stay equal")
    return {"type": "CREDIT_NOTE", "client": client, "rows": rows, "currency": doc.get("currency") or "ILS", "lang": doc.get("lang") or "he",
            "description": f"ביטול {TYPES[doc['type']][1]} {doc.get('number')}", "cancels": doc["id"]}
