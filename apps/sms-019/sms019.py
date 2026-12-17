"""sms019 — the ONLY place that knows how to talk to 019's SMS API (019sms.co.il).

Source, read 2026-11-24 (every field name below is verbatim from these pages):
  https://docs.019sms.co.il/guide/                     the Bearer token, the username in every body
  https://docs.019sms.co.il/sms/send-sms.html          `sms`: user, source, destinations.phone, message
  https://docs.019sms.co.il/sms/get-balance.html       `balance`: balance, international_balance
  https://docs.019sms.co.il/sms/reports.html           `dlr`: transactions.external_id, from, to (<= 1 week)
  https://docs.019sms.co.il/sms/errors-and-status.html the `status` codes of an answer and of a DLR
  …/sms/{cancel-campaign,contact-lists,blacklist,verify-phone,birthday-campaigns,subscribers}.html, /otp/*.html
  …/whatsapp/{get-balance,get-phones,templates,send-message}.html   a second door, one URL per action

One URL takes every action (`POST https://019sms.co.il/api`); the ROOT KEY of the JSON body names the action,
and the answer comes back in the format the request was sent in. `https://019sms.co.il/api/test` answers the
same request without performing it (docs.019sms.co.il/sms/).

Standard library only, and the HTTP is one injectable function (`transport`), so every test fakes 019 and
nothing here can reach it from a test. The token is a parameter of each call: it is never stored on the
client, logged, raised in an error or returned.
"""
from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API_URL = "https://019sms.co.il/api"
TEST_URL = "https://019sms.co.il/api/test"
WA_URL = "https://019sms.co.il/whatsapp-api"
TIMEOUT_S = 20
#: this office's own cap on one call (019 allows 2500 in a bulk): a mistake is never a mass mailing
RECIPIENTS_MAX = 500

#: send-sms.html: «Must be maximum 1005 characters»
MESSAGE_MAX = 1005
#: send-sms.html: «Must be maximum 11 characters and contains only numeric value (no +sign) and English letters»
SOURCE_RE = re.compile(r"^[A-Za-z0-9]{1,11}$")
#: an Israeli mobile number in the local form 019 asks for (send-sms.html: «5xxxxxxx or 05xxxxxxx»)
MOBILE_RE = re.compile(r"^05\d{8}$")
#: verify-phone.html: «Must be a legal mobile or landline number»
ANY_PHONE_RE = re.compile(r"^0(5\d{8}|7\d{8}|[23489]\d{7})$")

#: errors-and-status.html — the answer's `status`, in the office's own words (what a person reads)
ERRORS = {
    1: ("bad_request", "019 could not parse the request"),
    2: ("bad_request", "a field is missing"),
    3: ("auth_failed", "user name or API token refused"),
    4: ("no_credit", "not enough credit"),
    5: ("not_allowed_now", "no permission to send SMS at this time"),
    6: ("provider_error", "019 process failure"),
    7: ("bad_request", "this format must be sent as bulk"),
    8: ("blocked", "every number is on a blocked list"),
    9: ("bad_phone", "a destination number is too short or too long"),
    10: ("auth_failed", "the API token expired"),
    11: ("auth_failed", "the token does not match the user name (or a newer token exists)"),
    12: ("no_credit", "not enough money"),
    50: ("ip_not_allowed", "this office's IP address is not allowed on the 019 account"),
    429: ("rate_limited", "too many requests per second"),
    502: ("bad_request", "019 does not know this action type"),
    503: ("auth_failed", "the user name does not exist on the account"),
    510: ("bad_request", "there is no phone to verify"),
    511: ("not_allowed", "the account has no permission for this function"),
    514: ("not_allowed", "permission denied"),
    515: ("unverified_source", "the sender name is not approved on the 019 account"),
    714: ("bad_request", "temp_bl is not valid"),
    933: ("bad_request", "the phone or the reason is not valid"),
    944: ("not_in_blacklist", "some of the numbers are not in the blacklist"),
    955: ("already_cancelled", "the campaign is already cancelled"),
    966: ("already_sent", "the campaign was already sent"),
    970: ("not_cancelled", "the campaigns were not cancelled; 019 asks to contact support"),
    977: ("not_found", "the campaign does not exist or is not this account's"),
    980: ("bad_message", "a link in the message is not valid"),
    986: ("bad_request", "the unsubscribe value is not valid"),
    988: ("not_found", "the contact list does not exist"),
    715: ("blocked", "every number is temporarily blocked"),
    989: ("bad_message", "the message is too long or too short"),
    992: ("bad_source", "the sender name is too long or too short"),
    997: ("bad_request", "not a valid command"),
    998: ("provider_error", "019 reported an unknown error"),
    999: ("provider_error", "019 asks to contact support"),
}

#: send-message.html and templates.html, «Reason explanation»: `ans.reason` -> (state, words). The two tables never
#: give one number two meanings.
WA_REASONS = {
    2: ("bad_source", "the WhatsApp number is not on the account, or the request is malformed"),
    3: ("provider_error", "a general WhatsApp error"),
    4: ("bad_phone", "the destination is empty, malformed, or not on WhatsApp"),
    5: ("bad_message", "the message is empty"),
    6: ("whatsapp_refused", "a WhatsApp error, or the template was rejected"),
    7: ("needs_template", "more than 24 hours since the customer's last message: send a template"),
    8: ("needs_template", "the first message to this customer: send a template"),
    9: ("rate_limited", "WhatsApp's rate limit, try again"),
    12: ("bad_template", "a problem with the template's name or variables"),
    13: ("bad_template", "the template's language does not fit"),
    14: ("bad_template", "the template's header does not fit"),
    15: ("bad_template", "the template needs a header variable"),
    17: ("bad_template", "the template's variables are missing or too many"),
    18: ("bad_template", "the template needs a website variable"),
    19: ("bad_template", "the template is too long"),
    20: ("bad_template", "the template needs a coupon code or its expiration"),
    21: ("rate_limited", "WhatsApp refused a high volume of sends, try again"),
    22: ("rate_limited", "WhatsApp's rate limit, try again"),
}

#: templates.html «templates -> status»
TEMPLATE_STATES = {0: "pending", 1: "approved", 2: "rejected", 3: "rejected", 4: "rejected", 5: "rejected",
                   6: "paused", 7: "banned", 9: "deleted", 10: "flagged", 11: "approved"}
TEMPLATE_SENDABLE = {"approved", "flagged"}

#: errors-and-status.html «DLR statuses» — a transaction's `status` -> our delivery state
DELIVERED = {"0", "102"}
NO_RECEIPT = {"-1"}                        # «נשלח -ללא אישור מסירה»: sent, and no receipt will come
PENDING = {"2"}                            # «Timeout»: 019 has not heard back yet (UNCONFIRMED: final or not)


class ProviderError(Exception):
    """019 answered, and the answer was a refusal (`state` names which), or it could not be reached
    (`state` == "unreachable"). The message never carries the token."""

    def __init__(self, state: str, message: str, code: int | None = None):
        super().__init__(message)
        self.state, self.message, self.code = state, message, code

    def as_dict(self) -> dict:
        return {"state": self.state, "error": self.message, "provider_status": self.code}


def normalize_phone(raw: str) -> str:
    """Any common way of writing an Israeli mobile number -> «05XXXXXXXX», or ValueError saying why.

    Accepted: 050-123-4567, 0501234567, 501234567, +972 50 123 4567, 972501234567, 00972501234567. A number
    that is not an Israeli mobile is refused: SMS to a landline does not arrive, and an international send
    needs `includes_international` and the account's international balance — not offered here yet."""
    s = re.sub(r"[\s\-().]", "", str(raw or ""))
    if s.startswith("+"):
        s = s[1:]
    if s.startswith("00"):
        s = s[2:]
    if s.startswith("972"):
        s = "0" + s[3:]
    elif s.startswith("5") and len(s) == 9:
        s = "0" + s
    if not s.isdigit():
        raise ValueError("a phone number has digits only (and +, spaces, dashes)")
    if not MOBILE_RE.fullmatch(s):
        raise ValueError("not an Israeli mobile number (05X-XXXXXXX)")
    return s


def mask_phone(phone: str) -> str:
    """050-***-4567 — what the event stream and a log may carry."""
    p = str(phone or "")
    return f"{p[:3]}-***-{p[-4:]}" if len(p) >= 7 else "***"


def check_source(source: str) -> str:
    s = str(source or "").strip()
    if not SOURCE_RE.fullmatch(s):
        raise ValueError("the sender name must be 1-11 English letters or digits (019's rule)")
    return s


def check_message(text: str) -> str:
    t = str(text or "")
    if not t.strip():
        raise ValueError("the message is empty")
    if len(t) > MESSAGE_MAX:
        raise ValueError(f"the message is {len(t)} characters; 019 takes at most {MESSAGE_MAX}")
    return t


def normalize_any_phone(raw: str) -> str:
    """An Israeli mobile or landline (a sender to verify) -> «0XXXXXXXX», or ValueError."""
    s = re.sub(r"[\s\-().+]", "", str(raw or ""))
    s = s[2:] if s.startswith("00") else s
    s = "0" + s[3:] if s.startswith("972") else s
    s = s if s.startswith("0") or not s else "0" + s
    if not ANY_PHONE_RE.fullmatch(s):
        raise ValueError("not an Israeli phone number")
    return s


def intl(phone: str) -> str:
    """972501234567 — WhatsApp's «international number without +»."""
    return "972" + normalize_phone(phone)[1:]


def wa_number(raw) -> str:
    s = re.sub(r"[\s\-+]", "", str(raw or ""))
    if not re.fullmatch(r"[1-9]\d{8,14}", s):
        raise ValueError("a WhatsApp number is international digits, without +")
    return s


_GSM = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿"
           "abcdefghijklmnopqrstuvwxyzäöñüà")
_GSM_EXT = set("^{}\\[~]|€\f")


def parts(text: str) -> int:
    """How many SMS parts a text is BY THE GSM STANDARD (160/153, with Hebrew 70/67). 019's docs name no part
    length and no billing rule, so every screen calls this an estimate (AGENT.md, open questions)."""
    t = str(text or "")
    if all(c in _GSM or c in _GSM_EXT for c in t):
        n = sum(2 if c in _GSM_EXT else 1 for c in t)
        return 1 if n <= 160 else math.ceil(n / 153)
    n = len(t.encode("utf-16-le")) // 2
    return 1 if n <= 70 else math.ceil(n / 67)


def texts(value) -> list[str]:
    """`errors` comes as a list, one string, or absent (contact-lists.html) -> a list of strings."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [x for v in value for x in texts(v)]
    return [str(value)] if value not in (None, "") else []


def rows(value) -> list[dict]:
    """A repeated element: a list, or the one element itself (the JSON is made from XML)."""
    if isinstance(value, dict):
        value = [value]
    return [r for r in (value or []) if isinstance(r, dict)] if isinstance(value, list) else []


def dlr_state(status) -> str:
    """A DLR transaction's status -> delivered | sent_no_receipt | pending | undelivered."""
    s = str(status).strip()
    if s in DELIVERED:
        return "delivered"
    if s in NO_RECEIPT:
        return "sent_no_receipt"
    if s in PENDING:
        return "pending"
    return "undelivered"


def _urllib_transport(url: str, body: bytes | None, headers: dict, timeout: float,
                      method: str = "POST") -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b""


def _date(dt: datetime) -> str:
    """reports.html: «Format : dd/mm/yy hh:mm»."""
    return dt.strftime("%d/%m/%y %H:%M")


class Client:
    """One account's door to 019. `username` and `token` are handed in per instance by the caller, which
    leased them a moment ago (app.py); the client keeps the token only as long as the caller holds it."""

    def __init__(self, username: str, token: str, transport=None, api_url: str = API_URL,
                 test_url: str = TEST_URL, timeout: float = TIMEOUT_S, password: str = "", wa_url: str = WA_URL):
        if not username or not (token or password):
            raise ProviderError("credential_missing", "the 019 user name, or both its API token and its password, is not set")
        self.username, self._token, self._password = username, token, password
        self._transport = transport or _urllib_transport
        self.api_url, self.test_url, self.timeout, self.wa_url = api_url, test_url, timeout, wa_url

    def __repr__(self):                                    # never the token, even in a traceback's locals
        return f"<sms019.Client user={self.username!r}>"

    def _clean(self, words) -> str:
        said = str(words or "").strip()
        for secret in (self._token, self._password):          # whatever 019 echoes, never a secret
            said = said.replace(secret, "***") if secret else said
        return said[:200]

    def _parse(self, raw: bytes) -> dict | None:
        """The answer's JSON object with a token or password it echoes struck out, or None."""
        try:
            text = raw.decode("utf-8") or "{}"
            for secret in (self._token, self._password):
                text = text.replace(secret, "***") if len(secret) >= 8 else text
            doc = json.loads(text)
        except (ValueError, UnicodeDecodeError):
            return None
        return doc if isinstance(doc, dict) else {"": doc}

    def _call(self, action: str, payload: dict, test: bool = False, also_ok: tuple = ()) -> dict:
        user = {"username": self.username}
        headers = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        else:
            # The account's own password, in the body: 019's older form. NOT in its documentation, which asks for a
            # token - only its refusal's words («Username or password is incorrect …») say a password is read at all.
            # Asked for by the owner's partner (Examplex group, msg 3595); proven or refused by `status --check`.
            user["password"] = self._password
        body = json.dumps({action: {"user": user, **payload}}, ensure_ascii=False).encode("utf-8")
        try:
            code, raw = self._transport(self.test_url if test else self.api_url, body, headers, self.timeout)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise ProviderError("unreachable", f"019 did not answer: {type(e).__name__}") from None
        doc = self._parse(raw)
        if doc is None:
            raise ProviderError("provider_error", f"019 answered HTTP {code} with something that is not JSON") from None
        if "" in doc:
            raise ProviderError("provider_error", f"019 answered HTTP {code} with an unexpected shape")
        try:
            status = int(str(doc.get("status", "")).strip())
        except ValueError:
            raise ProviderError("provider_error", f"019 answered HTTP {code} without a status") from None
        if status != 0 and status not in also_ok:
            state, words = ERRORS.get(status, ("provider_error", "019 refused the request"))
            said = self._clean(doc.get("message"))
            raise ProviderError(state, f"{words}" + (f" (019: {said})" if said else ""), status)
        return doc

    def balance(self) -> dict:
        """get-balance.html — {"sms": "42", "international": "40.5", "message": …}. Also the cheapest proof
        that the user name and token are accepted: it sends nothing and costs nothing."""
        doc = self._call("balance", {})
        return {"sms": doc.get("balance"), "international": doc.get("international_balance"),
                "message": doc.get("message")}

    def send(self, phone: str, text: str, source: str, external_id: str, test: bool = False) -> dict:
        """send-sms.html — ONE message to ONE number, tagged with our `external_id` (the phone element's `id`
        attribute, written in 019's JSON as {"$": {"id": …}, "_": number}) so its DLR can be asked for later.
        `test` uses 019's own /api/test, which answers without sending."""
        payload = {"source": check_source(source),
                   "destinations": {"phone": [{"$": {"id": external_id}, "_": normalize_phone(phone)}]},
                   "message": check_message(text)}
        doc = self._call("sms", payload, test=test)
        return {"shipment_id": str(doc.get("shipment_id") or "") or None, "message": doc.get("message")}

    def dlr(self, external_ids: list[str], since: datetime, until: datetime | None = None) -> list[dict]:
        """reports.html — the delivery reports of our messages, by external id (<= 1000 per request, a date
        range of <= 1 week). Returns [{external_id, status, state, he, en, date, shipment_id, operator}]."""
        ids = [str(i) for i in external_ids if i][:1000]
        if not ids:
            return []
        until = until or datetime.now(timezone.utc)
        # the range is in 019's clock, which the docs do not name (Israel, presumably): a day of slack on
        # each side, still inside the one-week limit, so the zone cannot hide a report
        frm = max(since - timedelta(days=1), until - timedelta(days=6))
        doc = self._call("dlr", {"transactions": {"external_id": ids},
                                 "from": _date(frm), "to": _date(until + timedelta(days=1))})
        out = []
        for t in doc.get("transactions") or []:
            if not isinstance(t, dict):
                continue
            st = str(t.get("status", "")).strip()
            out.append({"external_id": str(t.get("external_id") or ""), "status": st, "state": dlr_state(st),
                        # the JSON sample says `message_he`, the XML one and the push say `he_message`
                        "he": t.get("message_he") or t.get("he_message") or "",
                        "en": t.get("en_message") or "", "date": t.get("date") or "",
                        "shipment_id": str(t.get("shipment_id") or ""),
                        "operator": t.get("operator") or t.get("operaor") or ""})
        return out

    # ── sending to several ──────────────────────────────────────────────────────────────────────────────
    def send_many(self, recipients: list[tuple[str, str]], text: str, source: str, timing: str = "",
                  campaign_name: str = "", unsubscribe: int = 0, test: bool = False) -> dict:
        """send-sms.html «Send SMS» — one text to several numbers. recipients = [(external_id, number)]."""
        payload = {"source": check_source(source),
                   "destinations": {"phone": [{"$": {"id": i}, "_": normalize_phone(p)} for i, p in recipients]},
                   "message": check_message(text)}
        if timing:
            payload["timing"] = timing
        if unsubscribe:
            payload["add_unsubscribe"] = str(unsubscribe)
        if campaign_name:
            payload["campaign_name"] = campaign_name
        return self._sent(self._call("sms", payload, test=test))

    def send_bulk(self, messages: list[tuple[str, str, str]], source: str, timing: str = "",
                  campaign_name: str = "", test: bool = False) -> dict:
        """send-sms.html «Send bulk SMS» — a text of its own per number. messages = [(external_id, number, text)]."""
        src = check_source(source)
        payload = {"messages": {"sms": [
            {"source": src, "destinations": {"phone": [{"$": {"id": i}, "_": normalize_phone(p)}]},
             "message": check_message(t)} for i, p, t in messages]}}
        if timing:
            payload["timing"] = timing
        if campaign_name:
            payload["campaign_name"] = campaign_name
        return self._sent(self._call("bulk", payload, test=test))

    @staticmethod
    def _sent(doc: dict) -> dict:
        return {"shipment_id": str(doc.get("shipment_id") or "") or None, "message": doc.get("message")}

    def cancel(self, name: str = "", campaign_id: str = "", test: bool = False) -> dict:
        """cancel-campaign.html — by name (every scheduled send of this app carries a name of its own) or number."""
        doc = self._call("cancel", {"campaign_name": name} if name else {"campaign_id": str(campaign_id)}, test=test)
        return {"message": doc.get("message"), "count": doc.get("count")}

    # ── reports ─────────────────────────────────────────────────────────────────────────────────────────
    def dlr_by_date(self, frm: datetime, to: datetime) -> list[dict]:
        """reports.html «dlrByDate» (its table spells it dlrbyDate; the sample's spelling is sent)."""
        doc = self._call("dlrByDate", {"transactions": {"external_id": "null"}, "from": _date(frm), "to": _date(to)})
        return [{"external_id": str(t.get("external_id") or ""), "source": str(t.get("source") or ""),
                 "phone": str(t.get("phone") or ""), "status": str(t.get("status", "")).strip(),
                 "state": dlr_state(t.get("status", "")), "he": t.get("message_he") or t.get("he_message") or "",
                 "en": t.get("en_message") or "", "date": t.get("date") or "",
                 "shipment_id": str(t.get("shipment_id") or ""), "operator": t.get("operator") or ""}
                for t in rows(doc.get("transactions"))]

    def incoming(self, frm: datetime, to: datetime) -> list[dict]:
        doc = self._call("incoming", {"from": _date(frm), "to": _date(to)})
        return [{k: str(t.get(k) or "") for k in ("source", "destination", "message", "date")}
                for t in rows(doc.get("transactions"))]

    # ── contact lists ───────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _destinations(contacts: list[dict]) -> list[dict]:
        """[{phone, df1…df6}] — «must be formatted: 5xxxxxxx or 05xxxxxxx»."""
        return [{"phone": normalize_phone(c["phone"]),
                 **{k: str(c[k]) for k in ("df1", "df2", "df3", "df4", "df5", "df6") if c.get(k)}} for c in contacts]

    def lists(self) -> list[dict]:
        """getCL — one row per number -> one record per list: {id, name, count}."""
        out: dict[str, dict] = {}
        for r in rows(self._call("getCL", {}).get("contact_lists")):
            rec = out.setdefault(str(r.get("cl_id") or ""), {"id": str(r.get("cl_id") or ""),
                                                             "name": str(r.get("name") or ""), "count": 0})
            rec["count"] += 1 if r.get("phone") else 0
        return [v for k, v in out.items() if k]

    def list_members(self, list_id: str) -> list[dict]:
        """getCLbyID — the numbers of one list. A row that names another list (the docs' sample holds one) is dropped."""
        doc = self._call("getCLbyID", {"cl": {"id": str(list_id)}})
        return [{"phone": str(r.get("phone")), "name": str(r.get("name") or "")}
                for r in rows(doc.get("contact_lists"))
                if r.get("phone") and str(r.get("cl_id") or list_id) == str(list_id)]

    def list_create(self, name: str, contacts: list[dict], test: bool = False) -> dict:
        doc = self._call("newCL", {"cl": [{"name": name, "destinations": {
            "destination": self._destinations(contacts)}}]}, test=test)
        return {"id": (texts(doc.get("identifiers")) or [None])[0], "errors": texts(doc.get("errors"))}

    def list_add(self, list_id: str, contacts: list[dict], test: bool = False) -> dict:
        doc = self._call("addNumCL", {"cl": [{"id": str(list_id), "destinations": {
            "destination": self._destinations(contacts)}}]}, test=test)
        return {"errors": texts(doc.get("errors"))}

    def list_remove(self, list_id: str, phones: list[str], test: bool = False) -> dict:
        doc = self._call("rmNumCL", {"cl": [{"id": str(list_id), "destinations": {
            "phone": [normalize_phone(p) for p in phones]}}]}, test=test)
        return {"errors": texts(doc.get("errors"))}

    def list_delete(self, list_id: str, test: bool = False) -> dict:
        doc = self._call("removeCL", {"cl": {"id": [str(list_id)]}}, test=test)
        return {"errors": texts(doc.get("errors"))}

    # ── the blacklist ───────────────────────────────────────────────────────────────────────────────────
    def blacklist(self, frm: datetime, to: datetime) -> list[dict]:
        doc = self._call("blacklist", {"from": _date(frm), "to": _date(to)})
        return [{"phone": str(t.get("phone") or ""), "date": str(t.get("date") or "")}
                for t in rows(doc.get("transactions"))]

    def blacklist_add(self, phones: list[str], test: bool = False) -> dict:
        """blacklist.html — its sample answers status 946 for a success."""
        doc = self._call("addNumBL", {"phones": {"phone": [normalize_phone(p) for p in phones]}}, test=test,
                         also_ok=(946,))
        return {"message": doc.get("message")}

    def blacklist_remove(self, phones: list[str], reason: str, test: bool = False) -> dict:
        """blacklist.html — its only sample answers 944, «X deleted, Y not in the blacklist»: done in part."""
        doc = self._call("rmNumBL", {"phones": {"phone": [normalize_phone(p) for p in phones]}, "reason": reason},
                         test=test, also_ok=(944,))
        return {"message": doc.get("message"), "partial": str(doc.get("status")) == "944"}

    # ── senders, birthday campaigns, sub-accounts ───────────────────────────────────────────────────────
    def verified_phones(self, subs: bool = False) -> list[dict]:
        doc = self._call("getVerifiedPhones", {"is_subs": "1"} if subs else {})
        return [{"phone": str(r.get("PHONE") or "").strip(), "user_id": str(r.get("USER_ID") or ""),
                 "assigned": str(r.get("ASSIGNMENT_DATE") or ""), "updated": str(r.get("LAST_UPDATE") or "")}
                for r in rows(doc.get("verified_phones"))]

    def verify_phone(self, phones: list[str], test: bool = False) -> dict:
        doc = self._call("verify_phone", {"phone": [normalize_any_phone(p) for p in phones]}, test=test)
        return {"message": doc.get("verify_message") or doc.get("message")}

    def birthdays(self) -> list[dict]:
        doc = self._call("get_birthday_campaigns", {})
        box = doc.get("birthday_campaigns")
        return [{"id": str(r.get("CAMPAIGN_ID") or ""), "name": str(r.get("CAMPAIGN_NAME") or ""),
                 "created": str(r.get("CREATED_ON") or ""), "active": str(r.get("ACTIVE_DESTINATIONS") or "")}
                for r in rows(box.get("birthday_campaign") if isinstance(box, dict) else box)]

    def birthday_edit(self, campaign_id: str, text: str, test: bool = False) -> dict:
        doc = self._call("edit_birthday_campaign", {"campaign_id": str(campaign_id), "message": check_message(text)},
                         test=test)
        return {"message": doc.get("message")}

    def subaccounts(self) -> list[dict]:
        """subscribers.html «getBlanceSubs» (019's spelling). Balances only: nothing here changes a wallet."""
        return [{"name": str(r.get("name") or ""), "user_id": str(r.get("sms_user_id") or ""),
                 "amount": str(r.get("amount") if r.get("amount") is not None else "")}
                for r in rows(self._call("getBlanceSubs", {}).get("balances"))]

    # ── one-time codes. The answer of a send CARRIES THE CODE: it is dropped here and goes nowhere ──────
    def otp_send(self, phone: str, source: str, app_id: int = 0, max_tries: int = 0, valid_time: int = 0,
                 text: str = "", test: bool = False) -> None:
        payload = {"phone": normalize_phone(phone), "source": check_source(source)}
        for k, v in (("app_id", app_id), ("max_tries", max_tries), ("valid_time", valid_time), ("text", text)):
            if v:
                payload[k] = str(v)
        self._call("send_otp", payload, test=test)

    def otp_send_whatsapp(self, phone: str, app_id: int = 0, max_tries: int = 0, language: int = 0) -> None:
        payload = {"phone": intl(phone)}
        for k, v in (("app_id", app_id), ("max_tries", max_tries), ("language", language)):
            if v:
                payload[k] = str(v)
        data = self._rest("send-otp-whatsapp", payload)
        status = str(data.get("status", "")).strip()
        if status != "0":
            state, words = ERRORS.get(int(status) if status.isdigit() else -1,
                                      ("provider_error", "019 refused the request"))
            raise ProviderError(state, words, int(status) if status.isdigit() else None)

    def otp_validate(self, phone: str, code: str, app_id: int = 0, channel: str = "sms", test: bool = False) -> None:
        """validate-otp.html — its sample also holds `destination_type`, which no table explains: not sent."""
        payload = {"phone": normalize_phone(phone)}
        if app_id:
            payload["app_id"] = str(app_id)
        payload["code"] = str(code)
        if channel == "whatsapp":
            payload["service_type"] = "whatsapp"
        try:
            self._call("validate_otp", payload, test=test)
        except ProviderError as e:
            if e.code == 12:                              # errors: «When verifying OTP code: Unverified code»
                raise ProviderError("bad_code", "the code is not right or has expired", 12) from None
            raise

    # ── WhatsApp: one URL per action, the same Bearer token, no user name in the body ───────────────────
    def _rest(self, path: str, payload: dict | None = None, method: str = "POST") -> dict:
        """The answer's object (its `data` when it has one). A refusal's shape is not documented: anything but a
        success is named by the HTTP status and `success`."""
        if not self._token:
            raise ProviderError("token_required", "WhatsApp at 019 needs the API token; a password is not enough")
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "Authorization": f"Bearer {self._token}"}
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if method == "POST" else None
        args = (f"{self.wa_url}/{path}", body, headers, self.timeout)
        try:
            code, raw = self._transport(*args) if method == "POST" else self._transport(*args, method=method)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise ProviderError("unreachable", f"019 did not answer: {type(e).__name__}") from None
        doc = self._parse(raw)
        if code in (401, 403):
            raise ProviderError("auth_failed", "019's WhatsApp API refused the token", code)
        if code == 429:
            raise ProviderError("rate_limited", "too many requests", code)
        if doc is None or "" in doc:
            raise ProviderError("provider_error", f"019 answered HTTP {code} with something that is not JSON", code)
        data = doc["data"] if isinstance(doc.get("data"), dict) else doc
        if code >= 400:
            raise ProviderError("provider_error", f"019 answered HTTP {code}" + self._said(data), code)
        return data

    def _said(self, data: dict) -> str:
        said = self._clean(data.get("message") or data.get("error"))
        return f" (019: {said})" if said else ""

    def _wa(self, path: str, payload: dict | None = None, method: str = "POST") -> dict:
        data = self._rest(path, payload, method)
        ans = data.get("ans") if isinstance(data.get("ans"), dict) else {}
        if data.get("success") is not True or str(ans.get("status") or "OK").upper() != "OK":
            raw = str(ans.get("reason", "")).strip()
            reason = int(raw) if raw.isdigit() else None
            state, words = WA_REASONS.get(reason, ("whatsapp_refused", "019's WhatsApp API refused the request"))
            raise ProviderError(state, words + self._said(data), reason)
        return data

    def wa_balance(self):
        return self._wa("get-whatsapp-balance").get("whatsappCredits")

    def wa_phones(self) -> list[str]:
        return [str(p) for p in self._wa("get-whatsapp-phones", method="GET").get("phones") or []]

    def wa_templates(self, phone: str, template_id: str = "") -> list[dict]:
        path = f"get-phone-templates/{wa_number(phone)}" + (f"/{template_id}" if template_id else "")
        out = []
        for t in rows(self._wa(path, method="GET").get("templates")):
            st = str(t.get("status", "")).strip()
            body = str(t.get("body") or "")
            out.append({"id": str(t.get("templateId") or ""), "name": str(t.get("name") or "").strip(), "body": body,
                        "footer": str(t.get("footer") or ""), "language": str(t.get("language") or ""),
                        "state": TEMPLATE_STATES.get(int(st) if st.isdigit() else -1, "unknown"),
                        "variables": len(set(re.findall(r"\{\{\s*(\d+)\s*\}\}", body))),
                        "media": {"2": "image", "3": "video", "4": "document"}.get(str(t.get("headers") or ""), ""),
                        "website_variable": str(t.get("callToActionWebsiteType") or "") == "2"})
        return out

    def wa_text(self, source: str, phone: str, text: str, reply_to: str = "") -> dict:
        payload = {"source": int(wa_number(source)), "destination": int(intl(phone)), "message": text}
        if reply_to:
            payload["replyTo"] = reply_to
        return self._wa_sent(self._wa("send-whatsapp-message", payload))

    def wa_template(self, source: str, phone: str, template_id: str, variables: list[str], extra: dict) -> dict:
        payload = {"source": int(wa_number(source)), "destination": int(intl(phone)), "templateId": template_id}
        if variables:
            payload["dynamicFieldsObject"] = {str(i): v for i, v in enumerate(variables, 1)}
        payload.update({k: extra[k] for k in ("couponCode", "couponExpiration", "headerLink", "websiteVariable",
                                              "websiteVariable2") if extra.get(k)})
        return self._wa_sent(self._wa("send-whatsapp-template", payload))

    @staticmethod
    def _wa_sent(data: dict) -> dict:
        ans = data.get("ans") if isinstance(data.get("ans"), dict) else {}
        return {"provider_id": str(ans.get("unique") or "") or None}
