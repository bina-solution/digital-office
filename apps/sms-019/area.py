"""area — the personal area over 019's API: everything past «send one SMS», for the four channels.

`Area` is mixed into app.Service (which owns the credential, the store and the stream). Each method returns
(http status, answer), and `ROUTES` is the ONE table of the HTTP routes; the screen and the CLI call them.

What every change here keeps:
  * a SEND needs an `idempotency_key` and `confirm` = the exact number of recipients (preview() says it);
  * every other change that removes, blocks or reaches a person needs `confirm: true`;
  * RECIPIENTS_MAX recipients in one call, held on the server;
  * `test: true` uses 019's /api/test where the docs offer it, and is refused where they do not;
  * the stream carries counts, ids and masked numbers: never a text, a whole number, a code or a token.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

import sms019
from store import new_id

try:
    from zoneinfo import ZoneInfo
    ISRAEL = ZoneInfo("Asia/Jerusalem")
except Exception:                                        # noqa: BLE001 — no tz data: winter time, said in AGENT.md
    ISRAEL = timezone(timedelta(hours=2))

MAX = sms019.RECIPIENTS_MAX
BLACKLIST_TTL_S = 300
#: how far back the preview reads the blacklist (its docs name no range limit)
BLACKLIST_YEARS = 5
DONE = ("sent", "scheduled", "test", "cancelled")
TZ_NOTE = "the docs name no clock: Israel time is assumed"


class CredentialError(Exception):
    def __init__(self, state: str, message: str):
        super().__init__(message)
        self.state, self.message = state, message


class Refuse(Exception):
    """A request this app refuses itself, before 019 is asked."""

    def __init__(self, state: str, message: str, http: int = 400, data=None):
        super().__init__(message)
        self.state, self.message, self.http, self.data = state, message, http, data


def need(ok, message: str, state: str = "bad_input", http: int = 400, data=None) -> None:
    if not ok:
        raise Refuse(state, message, http, data)


def words(value, name: str, most: int, required: bool = True) -> str:
    v = str(value or "").strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    need(v or not required, f"{name} is missing")
    need(len(v) <= most, f"{name} is longer than {most} characters")
    return v


def number(value, name: str, low: int, high: int) -> int:
    """0 where it was not given."""
    if value in (None, ""):
        return 0
    s = str(value).strip()
    need(s.isascii() and s.isdigit() and low <= int(s) <= high and not isinstance(value, bool),
         f"{name} is a number between {low} and {high}")
    return int(s)


def reason_of(b: dict):
    """Why, as the person said it, for the stream: with anything that looks like a number struck out."""
    return re.sub(r"\+?\d[\d\-\s]{4,}\d", "***", words(b.get("reason"), "reason", 120, False)) or None


def digits(value, name: str) -> str:
    s = str(value or "").strip()
    need(re.fullmatch(r"[0-9]{1,20}", s), f"{name} is digits only")
    return s


def phone_items(raw) -> list[str]:
    """A list, or one text with a number per line (or between commas)."""
    if isinstance(raw, str):
        raw = re.split(r"[\n,;]+", raw)
    need(isinstance(raw, list), "phones is a list of numbers")
    return [str(x).strip() for x in raw if str(x or "").strip()]


def phones_of(raw, normalize=sms019.normalize_phone) -> tuple[list[str], list[str]]:
    """(the numbers in order, repeats and all; the ones that are not a number)."""
    good, bad = [], []
    for item in phone_items(raw):
        try:
            good.append(normalize(item))
        except ValueError:
            bad.append(item[:40])
    return good, bad


def good_phones(raw, normalize=sms019.normalize_phone, most: int = MAX) -> list[str]:
    good, bad = phones_of(raw, normalize)
    good = list(dict.fromkeys(good))
    need(not bad, f"not a valid number: {', '.join(bad[:5])}", data={"invalid": bad[:50]})
    need(good, "no number was given")
    need(len(good) <= most, f"{len(good)} numbers; at most {most} in one call", "too_many")
    return good


def contacts_of(raw) -> list[dict]:
    """[«0501234567» or {"phone", "df1"…"df6"}] -> the same, each number once and checked."""
    if isinstance(raw, str):
        raw = phone_items(raw)
    need(isinstance(raw, list) and raw, "no number was given")
    out: dict[str, dict] = {}
    for c in raw:
        c = c if isinstance(c, dict) else {"phone": c}
        ph = good_phones([c.get("phone") or ""])[0] if c.get("phone") else ""
        need(ph, "a contact without a number")
        out.setdefault(ph, {"phone": ph, **{k: str(c[k])[:200] for k in ("df1", "df2", "df3", "df4", "df5", "df6")
                                           if c.get(k)}})
    need(len(out) <= MAX, f"{len(out)} numbers; at most {MAX} in one call", "too_many")
    return list(out.values())


def when_of(raw) -> datetime | None:
    """A scheduled time as a person wrote it, «2026-11-30T10:30», on Israel's clock -> aware, or None (now)."""
    if not raw:
        return None
    try:
        at = datetime.strptime(str(raw).replace(" ", "T")[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=ISRAEL)
    except ValueError:
        raise Refuse("bad_input", "the time is YYYY-MM-DDTHH:MM") from None
    need(at > datetime.now(timezone.utc), "the scheduled time has passed", "in_the_past")
    return at


def range_of(q: dict, days: int | None, default_days: int, back: int | None = None) -> tuple[datetime, datetime]:
    """(from, to) of a report, «2026-11-01» or «2026-11-01T10:00», on 019's clock. A `to` with no hour is its whole day."""
    def one(raw: str, end: bool) -> datetime:
        raw = raw.strip().replace(" ", "T")
        try:
            return datetime.strptime(raw + ("T23:59" if end else "T00:00") if "T" not in raw else raw[:16],
                                     "%Y-%m-%dT%H:%M")
        except ValueError:
            raise Refuse("bad_input", "a date is YYYY-MM-DD or YYYY-MM-DDTHH:MM") from None
    today = datetime.now(ISRAEL).replace(tzinfo=None)
    to = one(q["to"], True) if q.get("to") else today.replace(hour=23, minute=59, second=0, microsecond=0)
    frm = one(q["from"], False) if q.get("from") else (to - timedelta(days=default_days)).replace(hour=0, minute=0)
    need(frm <= to, "the start date is after the end date")
    need(days is None or to - frm <= timedelta(days=days), f"at most {days} days in one request (019's limit)")
    need(back is None or frm >= today - timedelta(days=back), f"at most {back} days back (019's limit)")
    return frm, to


def digest_of(kind: str, body: dict) -> str:
    """What a key was used FOR. Over the whole request but its confirmation, so a key is never spent on another one."""
    rest = {k: v for k, v in body.items() if k not in ("confirm", "idempotency_key")}
    return hashlib.sha256(json.dumps([kind, rest], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def public(rec: dict) -> dict:
    return {k: v for k, v in (rec or {}).items() if k not in ("digest", "key")}


class Area:
    """The methods below are the routes (ROUTES). `b` is a JSON body, `q` a query."""

    _bl: tuple | None = None                              # (read at, {number}, rows that are no mobile) — the preview's blacklist

    # ── the one way to 019 ──────────────────────────────────────────────────────────────────────────────
    def _door(self, sender: bool = False):
        """(client, sender). Raises Refuse/ProviderError/CredentialError."""
        env, missing = self._credential()
        missing = [m for m in missing if sender or m != self.ENV_SENDER]
        if missing:
            raise CredentialError("credential_missing", "missing in «חיבורים ומפתחות»: " + ", ".join(missing))
        source = ""
        if sender:
            try:
                source = sms019.check_source(env[self.ENV_SENDER])
            except ValueError as e:
                raise Refuse("bad_source", str(e), 409) from None
        return self._client(env), source

    def run(self, op: str, fn) -> tuple[int, dict]:
        """fn() -> the answer's data, or its (http, doc). Every refusal is named, none carries a secret."""
        try:
            out = fn()
        except Refuse as e:
            doc = {"ok": False, "op": op, "state": e.state, "error": e.message}
            return e.http, ({**doc, "data": e.data} if e.data is not None else doc)
        except CredentialError as e:
            return (409 if e.state == "credential_missing" else 503), {"ok": False, "op": op, "state": e.state,
                                                                       "error": e.message}
        except sms019.ProviderError as e:
            http = {"unreachable": 503, "rate_limited": 429, "credential_missing": 409, "token_required": 409}.get(
                e.state, 502)
            return http, {"ok": False, "op": op, **e.as_dict()}
        except ValueError as e:
            return 400, {"ok": False, "op": op, "state": "bad_input", "error": str(e)}
        return out if isinstance(out, tuple) else (200, {"ok": True, "op": op, "data": out})

    @staticmethod
    def _confirmed(b: dict, what: str) -> None:
        need(b.get("confirm") is True, f"{what} needs confirm: true", "confirm_needed", 409)

    @staticmethod
    def _test(b: dict) -> bool:
        need(isinstance(b.get("test", False), bool), "test is true or false")
        return bool(b.get("test"))

    # ── the balance ─────────────────────────────────────────────────────────────────────────────────────
    def balance_view(self, q: dict):
        client, _ = self._door()
        bal = client.balance()
        out = {"sms": bal["sms"], "international": bal["international"]}
        try:
            out["whatsapp"] = {"credits": client.wa_balance(), "state": "ok", "error": None}
        except sms019.ProviderError as e:
            out["whatsapp"] = {"credits": None, "state": e.state, "error": e.message}
        return out

    # ── sending: the plan, then the send ────────────────────────────────────────────────────────────────
    def _plan(self, b: dict, client) -> dict:
        """What a send would do: its recipients [(number, text)], and everything wrong with it."""
        invalid: list[str] = []
        pairs: list[tuple[str, str]] = []
        bulk = b.get("messages") is not None
        if bulk:
            need(isinstance(b["messages"], list), "messages is a list of {phone, text}")
            need(not b.get("phones") and not b.get("lists"), "messages cannot be mixed with phones or lists")
            for m in b["messages"]:
                need(isinstance(m, dict), "messages is a list of {phone, text}")
                good, bad = phones_of([m.get("phone") or "?"])
                invalid += bad
                pairs += [(p, sms019.check_message(m.get("text") if isinstance(m.get("text"), str) else ""))
                          for p in good]
        else:
            text = sms019.check_message(b.get("text") if isinstance(b.get("text"), str) else "")
            numbers, invalid = phones_of(b.get("phones") or [])
            ids = b.get("lists") or []
            need(isinstance(ids, list) and len(ids) <= 10, "lists is a list of at most 10 contact list ids")
            for lid in ids:
                members, bad = phones_of([m["phone"] for m in client.list_members(digits(lid, "list id"))])
                numbers, invalid = numbers + members, invalid + bad
            pairs = [(p, text) for p in numbers]
        seen = list(dict.fromkeys(pairs))
        need(seen or invalid, "no number was given")
        need(len(seen) <= MAX, f"{len(seen)} recipients; at most {MAX} in one call", "too_many")
        unsub = {"": 0, None: 0, "link": 3, "reply": 2}.get(b.get("unsubscribe"))
        need(unsub is not None, "unsubscribe is «link» or «reply»")
        need(not (unsub and bulk), "unsubscribe is not documented for a bulk")
        return {"kind": "bulk" if bulk else "sms", "pairs": seen, "invalid": invalid, "unsub": unsub,
                "duplicates": len(pairs) - len(seen), "at": when_of(b.get("at"))}

    def _blocked(self, client, numbers: set[str]) -> dict:
        """Which of these are in the blacklist. A list that could not be read is SAID, never «none»."""
        now = datetime.now(timezone.utc)
        if not self._bl or (now - self._bl[0]).total_seconds() > BLACKLIST_TTL_S:
            to = datetime.now(ISRAEL).replace(tzinfo=None) + timedelta(days=1)
            try:
                rows = client.blacklist(to - timedelta(days=365 * BLACKLIST_YEARS), to)
            except sms019.ProviderError as e:
                return {"checked": False, "state": e.state, "numbers": []}
            known, odd = phones_of([r["phone"] for r in rows])
            # a row that is not an Israeli mobile cannot be one of the recipients, which all are
            self._bl = (now, set(known), len(odd))
        return {"checked": True, "state": "ok", "numbers": sorted(numbers & self._bl[1])}

    def _chosen(self, b: dict, client, source: str) -> str:
        """The sender of this send (msg 3837): the approved name, or a number 019 lists as verified for this account."""
        want = str(b.get("source") or "").strip()
        if not want or want == source:
            return source
        try:
            phone = sms019.normalize_any_phone(want)
        except ValueError:
            raise Refuse("bad_source", "not a sender number", 409) from None
        mine = {sms019.normalize_any_phone(r["phone"]) for r in client.verified_phones() if r.get("phone")}
        if phone not in mine:
            raise Refuse("unverified_source", "this number is not a verified sender at 019", 409)
        return want

    def sms_preview(self, b: dict):
        client, source = self._door(sender=True)
        source = self._chosen(b, client, source)
        plan = self._plan(b, client)
        per = [sms019.parts(t) for _, t in plan["pairs"]]
        return {"kind": plan["kind"], "count": len(plan["pairs"]), "duplicates": plan["duplicates"],
                "invalid": plan["invalid"][:50], "parts_each": max(per, default=0), "parts": sum(per),
                "parts_note": "an estimate by the GSM standard; 019 documents no part length",
                "sender": source, "at": plan["at"].strftime("%Y-%m-%dT%H:%M") if plan["at"] else None,
                "at_note": TZ_NOTE if plan["at"] else None, "max": MAX,
                "blacklist": self._blocked(client, {p for p, _ in plan["pairs"]})}

    def _key(self, kind: str, b: dict, op: str):
        """(key, digest, the answer to give now). The answer is None where the key is new."""
        key = words(b.get("idempotency_key"), "idempotency_key", 200)
        digest, prior = digest_of(kind, b), self.store.send_by_key(key)
        return key, digest, (self._again(prior, digest, op) if prior else None)

    @staticmethod
    def _again(prior: dict, digest: str, op: str) -> tuple[int, dict]:
        need(prior["digest"] == digest, "this idempotency_key was used for another request", "key_reused", 409)
        ok = prior["state"] in DONE
        doc = {"ok": ok, "op": op, "data": public(prior), "duplicate": True}
        if not ok:
            doc.update(state=prior["state"], error="this idempotency_key was already used and nothing was sent again: "
                       + (prior["error"] or prior["state"]))
        return (200 if ok else 409), doc

    def _reserve(self, key: str, digest: str, op: str, **rec):
        sent = self.store.reserve(key=key, digest=digest, **rec)
        return sent, (None if sent else self._again(self.store.send_by_key(key), digest, op))

    @staticmethod
    def _send_event(rec: dict) -> dict:
        return {k: rec.get(k) for k in ("id", "kind", "count", "target", "state", "send_at", "shipment_id", "caller", "ref",
                                        "provider_status")} | {"test": bool(rec.get("test"))}

    def _send_failed(self, sid: str, e, prefix: str):
        """019 refused (failed), or nobody knows (unknown: it did not answer, and may have done it)."""
        state = "unknown" if e.state == "unreachable" else "failed"
        rec = self.store.update_send(sid, state=state, error=e.message, provider_status=e.code)
        self.emit(prefix + ".failed", f"019: השליחה נכשלה — {e.state}", {**self._send_event(rec), "reason": e.state})
        return state

    def sms_send(self, b: dict):
        op, test = "sms_send", self._test(b)
        key, digest, again = self._key("sms", b, op)
        if again:
            return again
        client, source = self._door(sender=True)
        source = self._chosen(b, client, source)
        plan = self._plan(b, client)
        need(not plan["invalid"], f"not a valid number: {', '.join(plan['invalid'][:5])}",
             data={"invalid": plan["invalid"][:50]})
        pairs, at = plan["pairs"], plan["at"]
        need(type(b.get("confirm")) is int and b["confirm"] == len(pairs),
             f"confirm must be the number of recipients, {len(pairs)}", "confirm_needed", 409, {"count": len(pairs)})
        sid = new_id()
        name = words(b.get("name"), "name", 30, required=False)
        # 019 cancels BY NAME, so a scheduled send's name is its own: never another campaign's (<= 50 characters)
        campaign = (f"{name} {sid}".strip() if at or name else "")
        send_at = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else None
        caller, ref = words(b.get("caller"), "caller", 80, False) or None, words(b.get("ref"), "ref", 200, False) or None
        rec, again = self._reserve(
            key, digest, op, id=sid, kind=plan["kind"], count=len(pairs), parts=sum(sms019.parts(t) for _, t in pairs),
            name=name or None, campaign_name=campaign or None, send_at=send_at, test=test, caller=caller, ref=ref,
            target=sms019.mask_phone(pairs[0][0]) if len(pairs) == 1 else None)
        if again:
            return again
        msgs = [{"id": new_id(), "phone": p, "text": t, "source": source, "caller": caller, "ref": ref, "test": test,
                 "send_at": send_at} for p, t in pairs]
        self.store.add_batch(sid, msgs)
        timing = at.strftime("%d/%m/%y %H:%M") if at else ""
        try:
            if plan["kind"] == "bulk":
                res = client.send_bulk([(m["id"], m["phone"], m["text"]) for m in msgs], source, timing, campaign, test)
            else:
                res = client.send_many([(m["id"], m["phone"]) for m in msgs], pairs[0][1], source, timing, campaign,
                                       plan["unsub"], test)
        except sms019.ProviderError as e:
            state = self._send_failed(sid, e, "campaign")
            self.store.update_batch(sid, state=state, error=e.message, provider_status=e.code)
            raise
        state = "test" if test else ("scheduled" if at else "sent")
        self.store.update_batch(sid, state=state, shipment_id=res["shipment_id"])
        rec = self.store.update_send(sid, state=state, shipment_id=res["shipment_id"])
        self.emit("campaign." + state, {
            "test": f"019: בדיקת שליחה ל-{len(pairs)} נמענים (לא נשלח)", "scheduled": f"019: תוזמנה שליחה ל-{len(pairs)} נמענים",
            "sent": f"019: נשלח SMS ל-{len(pairs)} נמענים"}[state], self._send_event(rec))
        return public(rec)

    def campaigns(self, q: dict):
        return [public(r) for r in self.store.sends(n=number(q.get("n"), "n", 1, 200) or 50, state=q.get("state") or "",
                                                    kind=q.get("kind") or "")]

    def campaign_cancel(self, b: dict):
        """{id} — one of this app's scheduled sends (cancelled by its own name), or {campaign_id} — 019's number."""
        test = self._test(b)
        rec = None
        if b.get("id"):
            rec = self.store.get_send(str(b["id"]))
            need(rec, "no such send", "not_found", 404)
            need(rec["state"] == "scheduled" and rec["campaign_name"], "only a scheduled send can be cancelled",
                 "not_scheduled", 409)
        self._confirmed(b, "cancelling a campaign")
        client, _ = self._door()
        try:
            if rec:
                res = client.cancel(name=rec["campaign_name"], test=test)
            else:
                res = client.cancel(campaign_id=digits(b.get("campaign_id"), "campaign_id"), test=test)
        except sms019.ProviderError as e:
            known = {"already_cancelled": "cancelled", "already_sent": "sent"}.get(e.state)
            if rec and known and not test:                # 019 knows better: the row says what 019 says
                self.store.update_send(rec["id"], state=known)
                self.store.update_batch(rec["id"], only="scheduled", state=known)
            raise
        need(res["count"] is None or str(res["count"]) != "0", "019 cancelled no campaign of that name", "not_cancelled", 502)
        if rec and not test:
            self.store.update_batch(rec["id"], only="scheduled", state="cancelled")
            rec = self.store.update_send(rec["id"], state="cancelled")
        if not test:
            self.emit("campaign.cancelled", "019: שליחה מתוזמנת בוטלה",
                      {"id": rec["id"] if rec else None, "campaign_id": None if rec else str(b.get("campaign_id")),
                       "count": rec["count"] if rec else None, "reason": reason_of(b)})
        return {"message": res["message"], "test": test, "send": public(rec) if rec else None}

    # ── reports ─────────────────────────────────────────────────────────────────────────────────────────
    def report_dlr(self, q: dict):
        frm, to = range_of(q, 7, 1)
        return self._door()[0].dlr_by_date(frm, to)

    def report_incoming(self, q: dict):
        frm, to = range_of(q, 7, 6, back=365)
        return self._door()[0].incoming(frm, to)

    # ── contact lists ───────────────────────────────────────────────────────────────────────────────────
    def lists(self, q: dict):
        return self._door()[0].lists()

    def list_one(self, q: dict, lid: str):
        return {"id": lid, "members": self._door()[0].list_members(lid)}

    def list_create(self, b: dict):
        name, contacts = words(b.get("name"), "name", 100), contacts_of(b.get("contacts"))
        return self._list_done(b, "created", "נוצרה רשימת אנשי קשר", None, len(contacts),
                               lambda c, t: c.list_create(name, contacts, t))

    def list_add(self, b: dict, lid: str):
        contacts = contacts_of(b.get("contacts"))
        return self._list_done(b, "added", "נוספו מספרים לרשימה", lid, len(contacts),
                               lambda c, t: c.list_add(lid, contacts, t))

    def list_remove(self, b: dict, lid: str):
        phones = good_phones(b.get("phones") or [])
        self._confirmed(b, "removing numbers from a list")
        return self._list_done(b, "removed", "הוסרו מספרים מהרשימה", lid, len(phones),
                               lambda c, t: c.list_remove(lid, phones, t))

    def list_delete(self, b: dict, lid: str):
        self._confirmed(b, "deleting a list")
        return self._list_done(b, "deleted", "נמחקה רשימת אנשי קשר", lid, None, lambda c, t: c.list_delete(lid, t))

    def _list_done(self, b, what, title, lid, count, fn):
        test = self._test(b)
        res = fn(self._door()[0], test)
        if not test:
            self.emit("list." + what, "019: " + title,
                      {"list_id": lid or res.get("id"), "count": count, "refused": len(res["errors"]),
                       "reason": reason_of(b)})
        return {**res, "id": lid or res.get("id"), "count": count, "test": test}

    # ── the blacklist ───────────────────────────────────────────────────────────────────────────────────
    def blacklist(self, q: dict):
        frm, to = range_of(q, None, 365)
        return self._door()[0].blacklist(frm, to)

    def blacklist_add(self, b: dict):
        return self._black(b, "added", "נוספו מספרים לחסומים", lambda c, p, t: c.blacklist_add(p, t))

    def blacklist_remove(self, b: dict):
        reason = words(b.get("reason"), "reason", 200)
        return self._black(b, "removed", "הוסרו מספרים מהחסומים", lambda c, p, t: c.blacklist_remove(p, reason, t))

    def _black(self, b, what, title, fn):
        phones, test = good_phones(b.get("phones") or []), self._test(b)
        self._confirmed(b, "changing the blacklist")
        res = fn(self._door()[0], phones, test)
        if not test:
            self._bl = None
            self.emit("blacklist." + what, "019: " + title,
                      {"count": len(phones), "phones": [sms019.mask_phone(p) for p in phones[:20]]})
        return {**res, "count": len(phones), "test": test}

    # ── senders, birthday campaigns, sub-accounts ───────────────────────────────────────────────────────
    def senders(self, q: dict):
        return self._door()[0].verified_phones(subs=q.get("subs") == "1")

    def sender_verify(self, b: dict):
        phones, test = good_phones(b.get("phones") or [], sms019.normalize_any_phone, 10), self._test(b)
        self._confirmed(b, "starting a verification (019 sends a link to the number)")
        res = self._door()[0].verify_phone(phones, test)
        if not test:
            self.emit("sender.verify_started", "019: התחיל אימות של מספר שולח",
                      {"phones": [sms019.mask_phone(p) for p in phones]})
        return {**res, "test": test}

    def birthdays(self, q: dict):
        return self._door()[0].birthdays()

    def birthday_edit(self, b: dict):
        cid, test = digits(b.get("id"), "id"), self._test(b)
        text = sms019.check_message(b.get("message") if isinstance(b.get("message"), str) else "")
        self._confirmed(b, "replacing a birthday message")
        res = self._door()[0].birthday_edit(cid, text, test)
        if not test:
            self.emit("birthday.edited", "019: הודעת יום הולדת עודכנה", {"campaign_id": cid})
        return {**res, "id": cid, "test": test}

    def subaccounts(self, q: dict):
        return self._door()[0].subaccounts()

    # ── WhatsApp ────────────────────────────────────────────────────────────────────────────────────────
    def whatsapp(self, q: dict):
        """Is it set up? `missing` names what is not, in words the screen shows."""
        out = {"state": "ok", "missing": [], "credits": None, "phones": [], "error": None}
        client, _ = self._door()
        try:
            out["credits"], out["phones"] = client.wa_balance(), client.wa_phones()
        except sms019.ProviderError as e:
            out.update(state="not_set_up" if e.state in ("token_required", "auth_failed") else e.state, error=e.message)
            if e.state == "token_required":
                out["missing"] = ["SMS019_API_TOKEN"]
            elif e.state == "auth_failed":
                out["missing"] = ["הרשאת WhatsApp לטוקן בחשבון 019"]
            return out
        if not out["phones"]:
            out.update(state="not_set_up", missing=["מספר WhatsApp מאומת בחשבון 019"])
        return out

    def wa_templates(self, q: dict):
        return self._door()[0].wa_templates(words(q.get("phone"), "phone", 20))

    def _wa_send(self, b: dict, kind: str, prepare):
        op = kind
        need(not self._test(b), "019 documents no test mode for WhatsApp", "no_test_mode")
        key, digest, again = self._key(kind, b, op)
        if again:
            return again
        source, phone = sms019.wa_number(b.get("source")), sms019.normalize_phone(b.get("phone"))
        need(type(b.get("confirm")) is int and b["confirm"] == 1, "confirm must be the number of recipients, 1",
             "confirm_needed", 409, {"count": 1})
        fire = prepare(source, phone)                     # checks what can be checked before the key is spent
        rec, again = self._reserve(key, digest, op, kind=kind, count=1, target=sms019.mask_phone(phone),
                                   caller=words(b.get("caller"), "caller", 80, False) or None,
                                   ref=words(b.get("ref"), "ref", 200, False) or None)
        if again:
            return again
        try:
            res = fire()
        except sms019.ProviderError as e:
            self._send_failed(rec["id"], e, "whatsapp")
            raise
        rec = self.store.update_send(rec["id"], state="sent", shipment_id=res["provider_id"])
        self.emit("whatsapp.sent", f"019: נשלחה הודעת WhatsApp ל-{rec['target']}", self._send_event(rec))
        return public(rec)

    def wa_text(self, b: dict):
        def prepare(source, phone):
            text = b.get("text") if isinstance(b.get("text"), str) else ""
            need(text.strip(), "the message is empty")
            need(len(text) <= 4096, "the message is longer than 4096 characters")
            client, reply = self._door()[0], words(b.get("reply_to"), "reply_to", 300, False)
            return lambda: client.wa_text(source, phone, text, reply)
        return self._wa_send(b, "whatsapp_text", prepare)

    def wa_template(self, b: dict):
        def prepare(source, phone):
            tid = words(b.get("template_id"), "template_id", 200)
            need(re.fullmatch(r"[A-Za-z0-9_\-]+", tid), "template_id is letters, digits, _ and -")
            variables = b.get("variables") or []
            need(isinstance(variables, list) and len(variables) <= 5 and all(isinstance(v, str) for v in variables),
                 "variables is a list of at most 5 texts")
            need(all(v.strip() and "\n" not in v and "    " not in v for v in variables),
                 "a variable is not empty, has no new line and no 4 spaces in a row (019's rule)")
            extra = b.get("extra") or {}
            need(isinstance(extra, dict) and all(isinstance(v, str) and len(v) <= 500 for v in extra.values()),
                 "extra is texts")
            need(len(extra.get("couponCode") or "") <= 15, "couponCode is at most 15 characters")
            client, _ = self._door()
            found = [t for t in client.wa_templates(source, tid) if t["id"] == tid]
            need(found, "the template is not on this WhatsApp number", "not_found", 404)
            t = found[0]
            need(t["state"] in sms019.TEMPLATE_SENDABLE, f"the template is not approved ({t['state']})", "not_approved", 409)
            need(len(variables) == t["variables"], f"the template has {t['variables']} variables")
            need(not t["media"] or (extra.get("headerLink") or "").startswith("https://"),
                 "the template needs headerLink, an https address of its " + (t["media"] or "file"))
            need(not t["website_variable"] or extra.get("websiteVariable"), "the template needs websiteVariable")
            body = t["body"]
            for i, v in enumerate(variables, 1):
                body = re.sub(r"\{\{\s*%d\s*\}\}" % i, lambda _m, v=v: v, body)
            need(len(body) <= 1024, "the template with its variables is longer than 1024 characters (019's rule)")
            return lambda: client.wa_template(source, phone, tid, variables, extra)
        return self._wa_send(b, "whatsapp_template", prepare)

    # ── one-time codes: the code is never returned, kept or published ───────────────────────────────────
    def otp_send(self, b: dict):
        op, test, channel = "otp_send", self._test(b), b.get("channel") or "sms"
        need(channel in ("sms", "whatsapp"), "channel is sms or whatsapp")
        need(not (test and channel == "whatsapp"), "019 documents no test mode for a WhatsApp code", "no_test_mode")
        key, digest, again = self._key("otp", b, op)
        if again:
            return again
        phone = sms019.normalize_phone(b.get("phone"))
        app_id, tries = number(b.get("app_id"), "app_id", 1, 1000), number(b.get("max_tries"), "max_tries", 3, 5)
        valid, lang = number(b.get("valid_time"), "valid_time", 1, 15), number(b.get("language"), "language", 1, 2)
        text = words(b.get("text"), "text", sms019.MESSAGE_MAX, False)
        need(not text or "[code]" in text, "the text must contain [code]")
        need(type(b.get("confirm")) is int and b["confirm"] == 1, "confirm must be the number of recipients, 1",
             "confirm_needed", 409, {"count": 1})
        client, source = self._door(sender=channel == "sms")
        rec, again = self._reserve(key, digest, op, kind="otp_" + channel, count=1, target=sms019.mask_phone(phone),
                                   test=test, caller=words(b.get("caller"), "caller", 80, False) or None)
        if again:
            return again
        try:
            if channel == "sms":
                client.otp_send(phone, source, app_id, tries, valid, text, test)
            else:
                client.otp_send_whatsapp(phone, app_id, tries, lang)
        except sms019.ProviderError as e:
            self._send_failed(rec["id"], e, "otp")
            raise
        rec = self.store.update_send(rec["id"], state="test" if test else "sent")
        self.emit("otp.test" if test else "otp.sent", f"019: {'נבדקה שליחת' if test else 'נשלח'} קוד ל-{rec['target']}",
                  self._send_event(rec))
        return public(rec)

    def otp_validate(self, b: dict):
        phone, test, channel = sms019.normalize_phone(b.get("phone")), self._test(b), b.get("channel") or "sms"
        need(channel in ("sms", "whatsapp"), "channel is sms or whatsapp")
        code = str(b.get("code") or "").strip()
        need(re.fullmatch(r"[0-9]{6}", code), "the code is 6 digits")
        app_id, client = number(b.get("app_id"), "app_id", 1, 1000), self._door()[0]
        try:
            client.otp_validate(phone, code, app_id, channel, test)
            valid = True
        except sms019.ProviderError as e:
            if e.state != "bad_code":
                raise
            valid = False
        if not test:
            self.emit("otp.validated" if valid else "otp.refused", f"019: קוד של {sms019.mask_phone(phone)} — "
                      + ("אומת" if valid else "לא אומת"), {"phone": sms019.mask_phone(phone), "channel": channel})
        return {"valid": valid, "test": test}

    # ── e-mail: not set up ──────────────────────────────────────────────────────────────────────────────
    def email(self, q: dict):
        """019's e-mail API (sendmsg.co.il) takes a token of its own, valid 12 hours and made from a SiteID and an
        API password 019's support gives (email/ in the docs). This app makes no token, so it stays not set up."""
        return {"state": "not_set_up", "missing": ["SiteID של חשבון Sendmsg", "סיסמת API מהתמיכה של 019",
                                                   "טוקן מייל: תקף 12 שעות, והאפליקציה אינה יוצרת טוקנים"]}

    def email_refused(self, b: dict):
        raise Refuse("not_set_up", "019's e-mail API needs a token of its own, which the office does not hold", 409,
                     self.email({}))


#: method, path, op, the Area method. A group in a path is the method's second argument.
ROUTES = [
    ("GET", r"/api/balance", "balance", "balance_view"),
    ("POST", r"/api/sms/preview", "sms_preview", "sms_preview"),
    ("POST", r"/api/sms/send", "sms_send", "sms_send"),
    ("GET", r"/api/campaigns", "campaigns", "campaigns"),
    ("POST", r"/api/campaigns/cancel", "campaign_cancel", "campaign_cancel"),
    ("GET", r"/api/reports/dlr", "report_dlr", "report_dlr"),
    ("GET", r"/api/reports/incoming", "report_incoming", "report_incoming"),
    ("GET", r"/api/lists", "lists", "lists"),
    ("POST", r"/api/lists", "list_create", "list_create"),
    ("GET", r"/api/lists/(\d{1,20})", "list", "list_one"),
    ("POST", r"/api/lists/(\d{1,20})/add", "list_add", "list_add"),
    ("POST", r"/api/lists/(\d{1,20})/remove", "list_remove", "list_remove"),
    ("POST", r"/api/lists/(\d{1,20})/delete", "list_delete", "list_delete"),
    ("GET", r"/api/blacklist", "blacklist", "blacklist"),
    ("POST", r"/api/blacklist/add", "blacklist_add", "blacklist_add"),
    ("POST", r"/api/blacklist/remove", "blacklist_remove", "blacklist_remove"),
    ("GET", r"/api/senders", "senders", "senders"),
    ("POST", r"/api/senders/verify", "sender_verify", "sender_verify"),
    ("GET", r"/api/birthday", "birthday", "birthdays"),
    ("POST", r"/api/birthday/edit", "birthday_edit", "birthday_edit"),
    ("GET", r"/api/subaccounts", "subaccounts", "subaccounts"),
    ("GET", r"/api/whatsapp", "whatsapp", "whatsapp"),
    ("GET", r"/api/whatsapp/templates", "whatsapp_templates", "wa_templates"),
    ("POST", r"/api/whatsapp/text", "whatsapp_text", "wa_text"),
    ("POST", r"/api/whatsapp/template", "whatsapp_template", "wa_template"),
    ("POST", r"/api/otp/send", "otp_send", "otp_send"),
    ("POST", r"/api/otp/validate", "otp_validate", "otp_validate"),
    ("GET", r"/api/email", "email", "email"),
    ("POST", r"/api/email/(?:send|lists|lists/add)", "email", "email_refused"),
]


def dispatch(svc, method: str, path: str, arg: dict) -> tuple[int, dict] | None:
    """(http, answer) of the route, or None where there is none."""
    for m, pattern, op, name in ROUTES:
        if m == method:
            hit = re.fullmatch(pattern, path)
            if hit:
                return svc.run(op, lambda: getattr(svc, name)(arg, *hit.groups()))
    return None
