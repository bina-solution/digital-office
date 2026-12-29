"""morning — the ONLY place that knows how to talk to morning's API (חשבונית ירוקה, morning.co).

Source: morning's own OpenAPI document, «morning API Documentation» 2.0.0 (https://developers.morning.co), read
2026-12-23. Every field name, code and address below is from it:
  POST /idp/v1/oauth/token     {grant_type, client_id, client_secret} -> {accessToken, expiresAt}; one hour
  POST /documents/search       the documents, newest first, a page at a time
  GET  /documents/{id}, /documents/{id}/linked, /documents/{id}/download/links, /documents/info?type=
  POST /documents/preview      the document as a PDF, creating nothing
  POST /documents              CREATES a real document at once: morning has no draft
  POST /clients/search, GET /clients/{id}, POST /clients, POST /expenses/search, POST /documents/payments/search

Standard library only, and the HTTP is one injectable function (`transport`), so a test fakes morning and nothing
here can reach it from one. The key is a parameter of each client: never logged, raised in an error or returned.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

#: the two environments and their addresses (the spec's `servers`): each takes its own keys
ENVS = {
    "production": {"api": "https://api.greeninvoice.co.il/api/v1", "auth": "https://api.morning.co"},
    "sandbox": {"api": "https://sandbox.d.greeninvoice.co.il/api/v1", "auth": "https://api.sandbox.morning.dev"},
}
TIMEOUT_S = 25
PAGE_MAX = 100

#: morning's document code -> the DGO's word (apps/documents types.json) and the name a person reads
TYPES = {
    10: ("QUOTE", "הצעת מחיר"), 20: ("PAYMENT_CONFIRMATION", "חשבון / אישור תשלום"), 100: ("ORDER", "הזמנה"),
    200: ("SHIPMENT", "תעודת משלוח"), 210: ("RETURN_NOTE", "תעודת החזרה"), 300: ("PAYMENT_REQUEST", "חשבון עסקה"),
    305: ("INVOICE", "חשבונית מס"), 320: ("INVOICE_RECEIPT", "חשבונית מס / קבלה"), 330: ("CREDIT_NOTE", "חשבונית זיכוי"),
    400: ("RECEIPT", "קבלה"), 405: ("DONATION_RECEIPT", "קבלה על תרומה"), 410: ("DONATION_CANCEL", "ביטול תרומה"),
    500: ("PURCHASE_ORDER", "הזמנת רכש"), 600: ("DEPOSIT_RECEIPT", "קבלת פיקדון"), 610: ("DEPOSIT_WITHDRAWAL", "משיכת פיקדון"),
}
CODE_OF = {word: code for code, (word, _) in TYPES.items()}
#: 0 open · 1 closed · 2 closed by hand · 3 this document cancels another · 4 this document was cancelled
STATUS = {0: "open", 1: "closed", 2: "closed", 3: "cancels", 4: "cancelled"}
#: how a payment was made
PAY_TYPES = {"withholding": 0, "cash": 1, "cheque": 2, "card": 3, "transfer": 4, "paypal": 5, "app": 10, "other": 11}
PAY_WORDS = {v: k for k, v in PAY_TYPES.items()}
#: how a payment may be said in a document prepared here: «other» wants a second code of its own, so it is read and never written
PAY_MAKES = tuple(k for k in PAY_TYPES if k != "other")
#: VAT of one row: added to the price (the business's default), already in it, or none
ROW_VAT = {"added": 0, "included": 1, "exempt": 2}


def unheard(e: Exception) -> str:
    """Why no answer came, in words a person reads: never the name of a code's exception (DGO-4558)."""
    late = isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError)
    return "it took too long" if late else "the connection failed"


class MorningError(Exception):
    """morning's refusal, in the DGO's words. `sent` says whether a document MAY have been created: False only where
    morning answered that it refused, or where nothing left this machine."""

    def __init__(self, state: str, message: str, code=None, sent: bool = False):
        super().__init__(message)
        self.state, self.message, self.code, self.sent = state, message, code, sent


def http(method: str, url: str, body, headers: dict, timeout: float = TIMEOUT_S):
    """(status, parsed answer). An HTTP refusal is an answer; no answer raises URLError / OSError."""
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={"Accept": "application/json", **headers,
                                 **({"Content-Type": "application/json"} if data is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, code = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    try:
        return code, json.loads(raw or b"{}")
    except ValueError:
        return code, {}


class Client:
    #: {(env, client id): (token, expires)} — a token lives an hour; asking for one per call would double every call
    _tokens: dict = {}

    def __init__(self, env: str, client_id: str, secret: str, transport=None, clock=time.time, wait=time.sleep):
        if env not in ENVS:
            raise MorningError("bad_env", f"unknown environment {env!r}")
        self.env, self._id, self._secret = env, client_id, secret
        self._http, self._clock, self._wait = transport or http, clock, wait

    # ── the door ──
    def _token(self, fresh: bool = False) -> str:
        key = (self.env, self._id)
        kept = self._tokens.get(key)
        if kept and not fresh and kept[1] - 60 > self._clock():
            return kept[0]
        try:
            code, doc = self._http("POST", ENVS[self.env]["auth"] + "/idp/v1/oauth/token",
                                   {"grant_type": "client_credentials", "client_id": self._id, "client_secret": self._secret}, {})
        except (urllib.error.URLError, OSError) as e:
            raise MorningError("unreachable", f"morning's sign-in did not answer ({unheard(e)})") from None
        token = doc.get("accessToken") if code == 200 and isinstance(doc, dict) else None
        if not token:
            self._tokens.pop(key, None)
            word = str((doc or {}).get("error") or "") if isinstance(doc, dict) else ""
            state, said = {
                "invalid_client": ("auth_failed", "morning refused the key: the id or the secret is wrong, or the account is blocked"),
                "invalid_grant": ("auth_failed", "the API key expired, was revoked or is not approved yet"),
                "unauthorized_client": ("no_plan", "the business's morning plan does not include API access"),
            }.get(word, ("auth_failed" if code in (400, 401, 403) else "provider_error", f"morning's sign-in answered HTTP {code}"))
            raise MorningError(state, said, code)
        self._tokens[key] = (token, float(doc.get("expiresAt") or self._clock() + 3000))
        return token

    def _call(self, method: str, path: str, body=None, creates: bool = False):
        """One call. A READ is asked again once after a stale token or a «too many requests»; a call that CREATES is
        sent once and never again, and an answer that did not arrive says so (`sent`)."""
        for attempt in (0, 1):
            token = self._token(fresh=attempt == 1 or creates)
            try:
                code, doc = self._http(method, ENVS[self.env]["api"] + path, body, {"Authorization": "Bearer " + token})
            except (urllib.error.URLError, OSError) as e:
                raise MorningError("no_answer" if creates else "unreachable",
                                   f"morning did not answer ({unheard(e)})", sent=creates) from None
            if 200 <= code < 300:
                return doc
            if not creates and attempt == 0 and code in (401, 429):
                if code == 429:
                    self._wait(1.5)
                continue
            break
        said = str(doc.get("errorMessage") or doc.get("message") or doc.get("error_description") or "")[:300] if isinstance(doc, dict) else ""
        ecode = doc.get("errorCode") if isinstance(doc, dict) else None
        state = {400: "refused", 401: "auth_failed", 403: "not_allowed", 404: "not_found", 409: "refused", 422: "refused",
                 429: "rate_limited"}.get(code, "provider_error")
        # only a plain refusal says that nothing was created: a 5xx, a request that timed out there or a redirect does not
        raise MorningError(state, said or f"morning answered HTTP {code}", ecode or code, sent=creates and (code >= 500 or code == 408 or code < 400))

    # ── reading ──
    def documents(self, **f) -> dict:
        body = {"page": 1, "pageSize": 25, "sort": "documentDate", **{k: v for k, v in f.items() if v not in (None, "", [])}}
        body["pageSize"] = max(1, min(int(body["pageSize"]), PAGE_MAX))
        return self._page(self._call("POST", "/documents/search", body), document)

    def document(self, did: str) -> dict:
        return document(self._call("GET", "/documents/" + _seg(did)))

    def raw_document(self, did: str) -> dict:
        return self._call("GET", "/documents/" + _seg(did))

    def linked(self, did: str) -> list:
        doc = self._call("GET", f"/documents/{_seg(did)}/linked")
        return [document(d) for d in (doc if isinstance(doc, list) else doc.get("items") or [])]

    def links(self, did: str) -> dict:
        doc = self._call("GET", f"/documents/{_seg(did)}/download/links")
        return {k: doc.get(k) for k in ("origin", "he", "en") if doc.get(k)}

    def info(self, code: int) -> dict:
        return self._call("GET", f"/documents/info?type={int(code)}")

    def clients(self, name: str = "", page: int = 1, size: int = 25) -> dict:
        body = {"page": page, "pageSize": max(1, min(size, PAGE_MAX)), **({"name": name} if name else {})}
        return self._page(self._call("POST", "/clients/search", body), customer)

    def client(self, cid: str) -> dict:
        return customer(self._call("GET", "/clients/" + _seg(cid)))

    def expenses(self, **f) -> dict:
        return self._page(self._call("POST", "/expenses/search", {"page": 1, "pageSize": 25, **{k: v for k, v in f.items() if v}}), expense)

    def payments(self, **f) -> dict:
        """The payments of the documents asked for: morning answers documents, each with its own payments. `total` counts the documents."""
        doc = self._call("POST", "/documents/payments/search", {"page": 1, "pageSize": 25, **{k: v for k, v in f.items() if v}})
        return {**self._page(doc, lambda d: None), "rows": [payment(p, d) for d in doc.get("items") or [] for p in d.get("payment") or []]}

    @staticmethod
    def _page(doc: dict, row) -> dict:
        return {"rows": [row(d) for d in doc.get("items") or []], "total": doc.get("total") or 0,
                "page": doc.get("page") or 1, "pages": doc.get("pages") or 1}

    # ── writing ──
    def preview(self, body: dict) -> str:
        """The PDF, base64, of the document this body would make. Creates nothing."""
        return str(self._call("POST", "/documents/preview", body).get("file") or "")

    def create(self, body: dict) -> dict:
        return self._call("POST", "/documents", body, creates=True)

    def client_add(self, body: dict) -> dict:
        return customer(self._call("POST", "/clients", body, creates=True))


def _seg(v: str) -> str:
    """An id in an address: morning's are UUIDs, so anything else is a mistake and never leaves this machine."""
    s = str(v or "").strip()
    if not s or len(s) > 64 or not all(c.isalnum() or c == "-" for c in s):
        raise MorningError("bad_id", "not a morning id")
    return s


# ── morning's rows in the words of docs-provider.v1 ──
def document(d: dict) -> dict:
    word, he = TYPES.get(d.get("type"), ("UNKNOWN", str(d.get("type"))))
    c = d.get("client") or {}
    status = STATUS.get(d.get("status"), "unknown")
    no_vat = d.get("vatType") == 1 or bool((d.get("business") or {}).get("exemption"))       # then a VAT that is not said is 0, never one to work out
    return {"id": d.get("id"), "number": str(d.get("number") or ""), "type": word, "type_he": he, "date": d.get("documentDate"),
            "due": d.get("dueDate"), "status": status, "cancelled": status == "cancelled", "currency": d.get("currency") or "ILS",
            "total": d.get("amount"), "total_ils": d.get("amountLocal"), "net": d.get("amountDueVat"), "exempt": d.get("amountExemptVat"),
            "vat": 0 if d.get("vat") is None and no_vat else d.get("vat"), "vat_rate": d.get("vatRate"), "open": d.get("amountOpened"),
            "allocation": d.get("allocationNumber") or (d.get("data") or {}).get("taxAuthorityConfirmationNumber"),
            "description": d.get("description") or "", "created": d.get("creationDate"), "cancellable": d.get("cancellable"),
            "client": {"id": c.get("id"), "name": c.get("name"), "tax_id": c.get("taxId")}}


def customer(c: dict) -> dict:
    return {"id": c.get("id"), "name": c.get("name"), "tax_id": c.get("taxId"), "emails": c.get("emails") or [], "phone": c.get("phone") or c.get("mobile"),
            "address": c.get("address"), "city": c.get("city"), "active": c.get("active", True), "emailed": bool(c.get("send")), "balance": c.get("balanceAmount")}


def expense(e: dict) -> dict:
    return {"id": e.get("id"), "number": e.get("number"), "date": e.get("date"), "reported": e.get("reportingDate"), "supplier": (e.get("supplier") or {}).get("name"),
            "supplier_tax_id": (e.get("supplier") or {}).get("taxId"), "currency": e.get("currency"), "total": e.get("amount"), "vat": e.get("vat"),
            "net": e.get("amountExcludeVat"), "description": e.get("description") or "", "allocation": e.get("allocationNumber")}


def payment(p: dict, d: dict) -> dict:
    c = d.get("client") or {}
    return {"id": p.get("id"), "date": str(p.get("date") or d.get("documentDate") or "")[:10], "by": PAY_WORDS.get(p.get("type"), "other"), "by_he": p.get("name"),
            "amount": p.get("price"), "currency": p.get("currency") or d.get("currency"), "description": p.get("description") or "",
            "document": {"id": d.get("id"), "number": str(d.get("number") or ""), "type": TYPES.get(d.get("type"), ("UNKNOWN", ""))[0]},
            "client": {"id": c.get("id"), "name": c.get("name")}}
