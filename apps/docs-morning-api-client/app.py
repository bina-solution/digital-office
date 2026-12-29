"""docs-morning-api-client — «מורנינג»: the client's account at morning (חשבונית ירוקה), inside the DGO.

A provider app (context/dgo/provider-apps.md) of the accounting apps: morning's own words live in morning.py, a request
becomes an exact document in prepare.py, this file is the DGO's side. Interface `docs-provider.v1` — the language
«הנהלת חשבונות» and «מסמכים» speak with any provider of documents.

  ui    the console tile: the account at a glance — documents, what waits, customers, expenses, what was prepared
  cli   ./dgo docs-morning-api-client <verb> (hooks/ -> cli.py inside this container)
  api   {"ok": true, "op": …, "data": …} or {"ok": false, "op": …, "state": …, "error": …}
  flow  dgo:flow:docs-morning-api-client — document.prepared / .issued / .refused / .unverified / .not_created; never a customer's name

A DOCUMENT IS MADE IN TWO STEPS, because morning has no draft and a tax document cannot be taken back:
  1. POST /api/prepare   checks everything, asks morning for the PDF as it will look (which creates nothing), keeps it and
                         answers with the sums and a CODE of exactly this document
  2. POST /api/issue     {prepared, code, approved_by, words}: a named person's yes to that code. Sent once. If morning does
                         not answer, the document is `unverified` and is looked for (POST /api/verify), never sent again,
                         and no other like it goes out until its fate is known.
A yes is taken only from inside this container (the CLI at the DGO's own shell): a name in a request from anywhere else is
no person this app can see (provider-apps.md «Writes and consent»).
On the production account only the people named in DOCS_MORNING_APPROVERS may approve; with none named, none is issued.
"""
from __future__ import annotations

import base64
import binascii
import calendar
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import morning
import prepare
from store import Store, iso, same_client

APP_ID, INTERFACE, PORT = "docs-morning-api-client", "docs-provider.v1", 8965
log = logging.getLogger(APP_ID)
#: each environment has its own row in «חיבורים ומפתחות», and its own two fields
ROWS = {"production": ("docs-morning-api", "MORNING_CLIENT_ID", "MORNING_CLIENT_SECRET"),
        "sandbox": ("docs-morning-sandbox", "MORNING_SANDBOX_CLIENT_ID", "MORNING_SANDBOX_CLIENT_SECRET")}
PREPARED_TTL_S = 24 * 3600
#: how long after a send that got no answer morning is still given to list the document
SETTLE_S = 120
CHECK_TTL_S = 300
BODY_MAX = 256 * 1024
LINK = "#/m/docs-morning-api-client/"
HERE = Path(__file__).parent
OPS = ["ops", "status", "documents", "document", "links", "linked", "clients", "client", "client_add", "expenses", "payments", "prepare", "prepared", "issue", "verify", "withdraw"]

sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub                   # the DGO's ONE flow.v1 publisher (platform-base/redis)
except ImportError:
    _flowpub = None


class Say(Exception):
    """An answer that is not a success: (HTTP status, state, sentence)."""

    def __init__(self, http: int, state: str, message: str, **more):
        super().__init__(message)
        self.http, self.state, self.message, self.more = http, state, message, more


# ── the credential: leased per call, never kept ──
def _self_container_id() -> str:
    """Our own container id, the broker's second factor (platform-base/connections/identity.py)."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    i = line.find(marker)
                    while i != -1:
                        c = line[i + len(marker):i + len(marker) + 64]
                        if len(c) == 64 and all(ch in "0123456789abcdef" for ch in c):
                            return c
                        i = line.find(marker, i + 1)
        except OSError:
            continue
    return ""


def lease(connection: str) -> dict:
    url = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/") + "/api/broker/lease"
    headers = {"Content-Type": "application/json", **({"X-Conn-Container": i} if (i := _self_container_id()) else {})}
    body = json.dumps({"service": APP_ID, "connections": [connection]}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers, method="POST"), timeout=10) as r:
            return (json.loads(r.read() or b"{}") or {}).get("env") or {}
    except urllib.error.HTTPError as e:
        raise Say(503, "vault_refused", f"«חיבורים ומפתחות» refused the key (HTTP {e.code})") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("the vault did not answer: %s", type(e).__name__)
        raise Say(503, "vault_unreachable", "«חיבורים ומפתחות» did not answer") from None


class Service:
    """Everything the four channels do, without HTTP. `lease`, `transport` and `clock` are injectable: a test hands in a
    made-up vault and a made-up morning."""

    def __init__(self, store: Store, env: str = "sandbox", approvers=(), lease=lease, transport=None, clock=time.time, emit=None, previews=None):
        if env not in morning.ENVS:
            raise SystemExit(f"DOCS_MORNING_ENV is sandbox or production, not {env!r}")
        self.store, self.env, self.approvers = store, env, tuple(a.strip() for a in approvers if a.strip())
        self._lease, self._transport, self._clock, self._emit = lease, transport, clock, emit
        self.previews = Path(previews) if previews else None
        self._check: dict = {}

    def emit(self, kind: str, title: str, data: dict) -> None:
        """Ids, words and sums. Never a customer's name: the stream is read by every app."""
        if self._emit:
            self._emit(kind, title, data)
        elif _flowpub is not None:
            _flowpub.emit(APP_ID, kind, title, data, LINK)

    def client(self) -> morning.Client:
        row, kid, sec = ROWS[self.env]
        env = self._lease(row) or {}
        a, b = str(env.get(kid) or "").strip(), str(env.get(sec) or "").strip()
        if not a or not b:
            raise Say(409, "credential_missing", f"«חיבורים ומפתחות» holds no morning key for this environment: the row {row}")
        return morning.Client(self.env, a, b, transport=self._transport, clock=self._clock)

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self._clock()))

    # ── the state ──
    def status(self, check: bool = False) -> dict:
        now = self._clock()
        if check or not self._check or now - self._check["_t"] > CHECK_TTL_S:
            try:
                page = self.client().documents(pageSize=1)
                self._check = {"ok": True, "state": "ok", "documents": page["total"], "at": iso(now), "_t": now}
            except (Say, morning.MorningError) as e:
                self._check = {"ok": False, "state": e.state, "error": e.message, "at": iso(now), "_t": now}
        waiting = {"prepared": self.store.count("prepared", iso(now)), "unverified": self.store.count("unverified")}
        return {"provider": "morning", "environment": self.env, "connection": ROWS[self.env][0], "approvers": list(self.approvers),
                "may_issue": self.env == "sandbox" or bool(self.approvers), "check": {k: v for k, v in self._check.items() if k != "_t"}, "waiting": waiting}

    # ── the two steps ──
    def prepare(self, ask: dict) -> dict:
        m, origin = self.client(), None
        if ask.get("cancels"):
            odd = set(ask) - {"cancels", "send_to", "caller", "ref", "date", "remarks"}
            if odd:
                raise Say(400, "bad_input", "a cancellation takes the invoice as it is: only cancels, send_to, date and remarks")
            origin = m.raw_document(str(ask["cancels"]))
            ask = {**prepare.cancelling(origin), **{k: ask[k] for k in ("send_to", "caller", "ref", "date", "remarks") if ask.get(k)}}
        word = str(ask.get("type") or "").upper()
        if word not in prepare.MAKES:
            raise Say(400, "bad_input", f"type is one of {', '.join(prepare.MAKES)}")
        cid = str((ask.get("client") or {}).get("id") or "") if isinstance(ask.get("client") or {}, dict) else ""
        info, who = m.info(morning.CODE_OF[word]), (m.client(cid) if cid else None)
        made = prepare.build(ask, info, who, str(info.get("today") or "")[:10] or self._today(), origin)
        pdf = m.preview(made["body"])                      # morning's own refusal, if any, comes here — before a person is asked
        now, pid = self._clock(), self.store.new_id()
        if not self._keep(pid, pdf):                       # a yes is to a document that was seen
            raise Say(502, "no_preview", "morning gave no PDF of this document, so there is nothing to show a person: try again")
        rec = self.store.add(id=pid, code=prepare.code_of(self.env, made["body"], pid), env=self.env, state="prepared", at=iso(now), expires=iso(now + PREPARED_TTL_S),
                             body=made["body"], view=made["view"], caller=str(ask.get("caller") or "")[:80] or None, ref=str(ask.get("ref") or "")[:200] or None)
        v = made["view"]
        self.emit("document.prepared", f"מורנינג: {v['type_he']} על {v['total']:,.2f} {v['currency']} מוכנה לאישור", {"id": rec["id"], "type": v["type"], "total": v["total"], "currency": v["currency"], "env": self.env})
        return self.public(rec)

    def _keep(self, pid: str, pdf: str) -> bool:
        try:
            raw = base64.b64decode(pdf.split(",", 1)[-1], validate=False)
            if not (self.previews and raw.startswith(b"%PDF")):
                return False
            self.previews.mkdir(parents=True, exist_ok=True)
            (self.previews / f"{pid}.pdf").write_bytes(raw)
            return True
        except (OSError, ValueError, binascii.Error) as e:
            log.warning("preview %s not kept: %s", pid, type(e).__name__)
            return False

    def preview_file(self, pid: str) -> Path | None:
        f = self.previews / f"{pid}.pdf" if self.previews and pid.isalnum() else None
        return f if f and f.is_file() else None

    def public(self, rec: dict) -> dict:
        out = {k: rec.get(k) for k in ("id", "code", "env", "state", "at", "expires", "caller", "ref", "approved_by", "words", "sent_at", "ended_at", "doc_id", "number", "error")}
        if out["state"] == "prepared" and iso(self._clock()) > rec["expires"]:
            out["state"] = "expired"
        return {**out, "document": rec["view"], "preview": f"/api/prepared/{rec['id']}/preview.pdf" if self.preview_file(rec["id"]) else None}

    def issue(self, b: dict) -> dict:
        rec = self.store.get(str(b.get("prepared") or ""))
        if not rec:
            raise Say(404, "not_found", "no such prepared document")
        by, words = str(b.get("approved_by") or "").strip(), str(b.get("words") or "").strip()
        if rec["state"] != "prepared":
            raise Say(409, rec["state"], {"issued": f"already issued: number {rec['number']}", "unverified": "it was sent and morning did not answer: ask `check`, it is never sent again",
                                          "issuing": "it is being sent right now"}.get(rec["state"], f"it is {rec['state']}: prepare it again"), data=self.public(rec))
        if iso(self._clock()) > rec["expires"]:
            self.store.move(rec["id"], "prepared", "expired", ended_at=iso(self._clock()))
            raise Say(409, "expired", "it was prepared more than a day ago: prepare it again")
        if rec["env"] != self.env:
            raise Say(409, "other_env", f"it was prepared for the {rec['env']} account and this DGO is on {self.env}: prepare it again")
        if str(b.get("code") or "") != rec["code"]:
            raise Say(409, "wrong_code", "the code is not this document's: show the person the prepared document and use its code")
        if not by or not words:
            raise Say(400, "no_approval", "who approved it, and in what words? (approved_by, words)")
        if self.env == "production" and by not in self.approvers:
            raise Say(403, "not_an_approver", "on the real account a document is approved by: " + (", ".join(self.approvers) or "nobody yet — DOCS_MORNING_APPROVERS is empty"))
        m = self.client()                                   # a missing key stops here, before the state moves
        sent = iso(self._clock())
        how, other = self.store.begin(rec, bool(b.get("again")), approved_by=by[:120], words=words[:1000], sent_at=sent)
        if how == "cancelled":
            raise Say(409, "cancelled_before", f"this invoice was cancelled already, by credit note {other['number']}", data=self.public(other))
        if how == "like" and other["state"] == "issued":
            raise Say(409, "issued_before", f"a document like this one was issued on {other['sent_at'][:10]}: number {other['number']}. A second one is a yes of its own (again)", data=self.public(other))
        if how == "like":
            raise Say(409, "fate_unknown", f"a document like this one was sent and its fate is not known ({other['id']}): `check` it first", data=self.public(other))
        if how == "lost":
            raise Say(409, "issuing", "it is being sent right now")
        v = rec["view"]
        facts = {"id": rec["id"], "type": v["type"], "total": v["total"], "currency": v["currency"], "env": self.env}
        try:
            doc = m.create(rec["body"])
            if not (isinstance(doc, dict) and doc.get("id")):
                raise morning.MorningError("no_answer", "morning answered without a document", sent=True)
        except morning.MorningError as e:
            state = "unverified" if e.sent else "refused"
            rec = self.store.move(rec["id"], "issuing", state, ended_at=iso(self._clock()), error=f"{e.state}: {e.message}")
            self.emit("document." + state, f"מורנינג: {v['type_he']} — " + ("אין תשובה, בודקים אם נוצרה" if e.sent else "נדחתה"), {**facts, "reason": e.state})
            raise Say(502 if e.sent else 409, state, ("morning did not answer, so the document may exist: `check` looks for it; it is never sent again" if e.sent else f"morning refused: {e.message}"), data=self.public(rec)) from None
        except Exception:                                    # anything else after the send: what is not known is said, never guessed
            self.store.move(rec["id"], "issuing", "unverified", ended_at=iso(self._clock()), error="the answer could not be read")
            raise
        rec = self.store.move(rec["id"], "issuing", "issued", ended_at=iso(self._clock()), doc_id=doc["id"], number=str(doc.get("number") or ""), answer=doc)
        self.emit("document.issued", f"מורנינג: {v['type_he']} {rec['number']} הופקה", {**facts, "doc": doc["id"], "number": rec["number"]})
        return {**self.public(rec), "links": doc.get("url") or {}}

    def verify(self, pid: str, is_doc: str = "", none: bool = False, by: str = "") -> dict:
        """What became of a document that was sent and got no answer: morning's own list, by type, day, sum and customer.
        Only a list with nothing like it says «not created». Where it cannot tell, a person who looked says which one it is
        (`is_doc`), or that there is none (`none`), with their name — never against what the list plainly shows."""
        rec = self.store.get(pid)
        if not rec:
            raise Say(404, "not_found", "no such prepared document")
        if rec["state"] != "unverified":
            return self.public(rec)
        if is_doc or none:
            if not by:
                raise Say(400, "no_approval", "who looked in morning, and found it or found none? (approved_by)")
            if self.env == "production" and by not in self.approvers:
                raise Say(403, "not_an_approver", "on the real account this is said by: " + (", ".join(self.approvers) or "nobody yet — DOCS_MORNING_APPROVERS is empty"))
        v, body = rec["view"], rec["body"]
        sent = calendar.timegm(time.strptime(rec["sent_at"], "%Y-%m-%dT%H:%M:%SZ"))
        m, rows, page, taken = self.client(), [], 1, self.store.taken()
        while True:
            got = m.documents(type=[body["type"]], fromDate=v["date"], toDate=v["date"], pageSize=100, page=page)
            rows, page = rows + got["rows"], page + 1
            if page > min(int(got["pages"] or 1), 50):
                break
        free = [d for d in rows if d["id"] not in taken]
        new = [d for d in free if not d["created"] or float(d["created"]) >= sent - 60]
        def sum_is(d): return abs(abs(float(d["total"] or 0)) - v["total"]) < 0.011
        def client_is(d): return same_client(v["client"], d["client"])
        hit = [d for d in new if sum_is(d) and client_is(d)]
        near = [d for d in free if sum_is(d) and client_is(d) or d in new and (sum_is(d) or client_is(d))]      # one that looks too early may be it: two clocks
        if is_doc:
            hit = [d for d in free if d["id"] == is_doc]
            if not hit:
                raise Say(409, "not_it", "morning lists no such document of this kind and day")
        if len(hit) == 1 and hit[0]["created"] or is_doc:
            rec = self.store.move(pid, "unverified", "issued", doc_id=hit[0]["id"], number=hit[0]["number"], ended_at=iso(self._clock()), error=None) or self.store.get(pid)
            self.emit("document.issued", f"מורנינג: {v['type_he']} {rec['number']} הופקה", {"id": pid, "type": v["type"], "total": v["total"], "currency": v["currency"], "env": self.env, "doc": rec["doc_id"], "number": rec["number"]})
        elif near and not none:
            raise Say(409, "ambiguous", f"morning lists {len(near)} document(s) that may be this one: a person looks, and says which (or that none is)", documents=[{k: d[k] for k in ("id", "number", "total")} for d in near])
        elif self._clock() - sent < SETTLE_S:
            raise Say(409, "too_soon", "morning does not list it yet: ask again in two minutes")
        else:
            rec = self.store.move(pid, "unverified", "not_created", ended_at=iso(self._clock()), **({"error": f"looked for by {by[:120]}: none"} if none else {})) or self.store.get(pid)
            self.emit("document.not_created", f"מורנינג: {v['type_he']} לא נוצרה", {"id": pid, "type": v["type"], "env": self.env})
        return self.public(rec)

    def withdraw(self, pid: str) -> dict:
        rec = self.store.move(pid, "prepared", "withdrawn", ended_at=iso(self._clock()))
        if not rec:
            raise Say(409, "not_prepared", "only a document that waits for approval is withdrawn")
        return self.public(rec)

    def client_add(self, b: dict) -> dict:
        names = {"name": "name", "tax_id": "taxId", "emails": "emails", "phone": "phone", "address": "address", "city": "city", "zip": "zip", "country": "country", "contact": "contactPerson"}
        odd = sorted(set(b) - set(names) - {"approved_by"})
        if odd or not str(b.get("name") or "").strip():
            raise Say(400, "bad_input", ("unknown field " + ", ".join(odd)) if odd else "a customer has a name")
        by = str(b.get("approved_by") or "").strip()
        if self.env == "production" and by not in self.approvers:
            raise Say(403, "not_an_approver", "on the real account a customer is added by: " + (", ".join(self.approvers) or "nobody yet — DOCS_MORNING_APPROVERS is empty"))
        m = self.client()
        same = [c for c in m.clients(name=str(b["name"]).strip(), size=100)["rows"] if (c["name"] or "").strip() == str(b["name"]).strip() or (b.get("tax_id") and c["tax_id"] == str(b["tax_id"]))]
        if same:
            raise Say(409, "exists", "this customer is already in morning", data=same[0])
        return m.client_add({**{names[k]: v for k, v in b.items() if k in names and v not in (None, "", [])}, "send": False})


# ── HTTP ──
def _ops() -> dict:
    try:
        provider = json.loads((HERE / "provider.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        provider = {}
    return {"app": APP_ID, "interface": INTERFACE, "provider": provider, "ops": OPS, "types": {w: he for w, he in morning.TYPES.values()}, "makes": list(prepare.MAKES)}


def _netloc(value: str) -> str:
    v = str(value or "").split(",")[0].strip().lower()
    host = urlparse(v if "://" in v else "//" + v).netloc
    return host[:host.rfind(":")] if host.endswith((":80", ":443")) else host


def _foreign(headers) -> str:
    """Why this POST is not same-origin JSON, or "": a page of another site cannot make this app do anything (sms-019)."""
    if (headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
        return "the request must be application/json"
    if (headers.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site"):
        return "the request came from another site"
    origin = headers.get("Origin")
    if origin is not None and ("://" not in origin or _netloc(origin) not in {_netloc(headers.get(h)) for h in ("Host", "X-Forwarded-Host")} - {""}):
        return "the request came from another site"
    return ""


def _int(q: dict, k: str, d: int, most: int) -> int:
    try:
        return max(1, min(int(q.get(k) or d), most))
    except ValueError:
        raise Say(400, "bad_input", f"{k} is a number") from None


def get(svc: Service, p: str, q: dict):
    """(op, data) of one GET. Reads go to morning now; nothing of its book is kept here."""
    s = [x for x in p.split("/") if x][1:]
    if s == ["status"]:
        return "status", svc.status(check=q.get("check") == "1")
    if s and s[0] == "prepared":
        if len(s) == 1:
            n, page, state = _int(q, "n", 50, 500), _int(q, "page", 1, 10000), q.get("state") or ""
            return "prepared", {"rows": [svc.public(r) for r in svc.store.rows(n, state, page)], "total": svc.store.count(state), "page": page}
        rec = svc.store.get(s[1])
        if not rec or len(s) > 2:
            raise Say(404, "not_found", "no such prepared document")
        return "prepared", svc.public(rec)
    page, size = _int(q, "page", 1, 10000), _int(q, "n", 25, morning.PAGE_MAX)
    if s == ["documents"]:
        kinds = [k for k in (q.get("type") or "").upper().split(",") if k]
        if any(k not in morning.CODE_OF for k in kinds):
            raise Say(400, "bad_input", f"type is one of {', '.join(morning.CODE_OF)}")
        states = [k for k in (q.get("status") or "").split(",") if k]
        if any(k not in morning.STATUS.values() for k in states):
            raise Say(400, "bad_input", "status is open, closed, cancels or cancelled")
        return "documents", svc.client().documents(page=page, pageSize=size, type=[morning.CODE_OF[k] for k in kinds], status=[c for c, w in morning.STATUS.items() if w in states],
                                                   fromDate=q.get("from"), toDate=q.get("to"), clientId=q.get("client"), clientName=q.get("name"), description=q.get("q"), number=int(q["number"]) if (q.get("number") or "").isdigit() else None)
    if s and s[0] == "documents":
        m = svc.client()
        if len(s) == 2:
            return "document", {**m.document(s[1]), "links": m.links(s[1])}
        if len(s) == 3 and s[2] in ("links", "linked"):
            return s[2], getattr(m, s[2])(s[1])
    if s == ["clients"]:
        return "clients", svc.client().clients(q.get("q") or "", page, size)
    if len(s) == 2 and s[0] == "clients":
        return "client", svc.client().client(s[1])
    if s == ["expenses"] and any(q.get(k) and not q[k].endswith("-01") for k in ("from", "to")):
        raise Say(400, "bad_input", "expenses are listed by the month they were reported in: from and to are the first of a month (YYYY-MM-01)")
    if s in (["expenses"], ["payments"]):
        return s[0], getattr(svc.client(), s[0])(page=page, pageSize=size, fromDate=q.get("from"), toDate=q.get("to"))
    raise Say(404, "no_route", f"no route {p}")


def post(svc: Service, p: str, b: dict, inside: bool = False):
    """`inside`: the call was made in this container — the CLI at the DGO's own shell. Only there is a person's yes a yes."""
    if not inside and (p in ("/api/issue", "/api/clients") or p == "/api/verify" and (b.get("none") or b.get("document"))):
        raise Say(403, "consent_elsewhere", "a person's yes is taken at the DGO's own shell: ./dgo morning")
    if p == "/api/prepare":
        return "prepare", svc.prepare(b)
    if p == "/api/issue":
        return "issue", svc.issue(b)
    if p == "/api/verify":
        return "verify", svc.verify(str(b.get("prepared") or ""), str(b.get("document") or ""), bool(b.get("none")), str(b.get("approved_by") or "").strip())
    if p == "/api/withdraw":
        return "withdraw", svc.withdraw(str(b.get("prepared") or ""))
    if p == "/api/clients":
        return "client_add", svc.client_add(b)
    raise Say(404, "no_route", f"no route {p}")


#: morning's states -> the HTTP status a caller sees
HTTP_OF = {"not_found": 404, "bad_id": 400, "refused": 409, "auth_failed": 409, "no_plan": 409, "not_allowed": 409, "rate_limited": 429}


def make_handler(svc: Service):
    class Handler(BaseHTTPRequestHandler):
        server_version = APP_ID

        def log_message(self, fmt, *args):                   # the path only: a query may carry a customer's name
            log.info("%s %s", self.command, urlparse(self.path).path)

        def _out(self, code: int, raw: bytes, ctype: str, **more):
            self.send_response(code)
            for k, v in {"Content-Type": ctype, "Cache-Control": "no-store", "Content-Length": str(len(raw)), **more}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _json(self, code: int, doc: dict):
            self._out(code, json.dumps(doc, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _do(self, run):
            try:
                op, data = run()
                return self._json(200, {"ok": True, "op": op, "data": data})
            except Say as e:
                return self._json(e.http, {"ok": False, "state": e.state, "error": e.message, **e.more})
            except prepare.Refused as e:
                return self._json(400, {"ok": False, "state": "bad_input", "error": str(e)})
            except morning.MorningError as e:
                return self._json(HTTP_OF.get(e.state, 502), {"ok": False, "state": e.state, "error": e.message, "code": e.code})
            except Exception:                                  # noqa: BLE001 — a fault is an answer, and its trace is ours
                log.exception("failed")
                return self._json(500, {"ok": False, "state": "error", "error": "an error in this app; its log has it"})

        def do_GET(self):
            u = urlparse(self.path)
            p, q = u.path, {k: v[-1] for k, v in parse_qs(u.query).items()}
            if p == "/healthz":
                return self._json(200, {"ok": True})
            if p == "/ops":
                return self._json(200, {"ok": True, "op": "ops", "data": _ops()})
            if p.startswith("/api/prepared/") and p.endswith("/preview.pdf"):
                f = svc.preview_file(p.split("/")[3])
                if not f:
                    return self._json(404, {"ok": False, "state": "not_found", "error": "no preview was kept"})
                return self._out(200, f.read_bytes(), "application/pdf", **{"X-Content-Type-Options": "nosniff"})
            if p.startswith("/api/"):
                return self._do(lambda: get(svc, p, q))
            name = p.rsplit("/", 1)[-1]
            kind = {"app.js": "text/javascript; charset=utf-8", "app.css": "text/css; charset=utf-8"}.get(name)
            f = HERE / "static" / (name if kind else "index.html")       # every other path is a screen of the page
            return self._out(200, f.read_bytes(), kind or "text/html; charset=utf-8")

        def do_POST(self):
            p = urlparse(self.path).path
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > BODY_MAX:
                self.close_connection = True
                return self._json(413, {"ok": False, "state": "bad_input", "error": "the body is too big"})
            raw = self.rfile.read(n) if n else b"{}"
            why = _foreign(self.headers)
            if why:
                return self._json(403, {"ok": False, "state": "foreign_request", "error": why})
            try:
                b = json.loads(raw or b"{}")
            except ValueError:
                b = None
            if not isinstance(b, dict):
                return self._json(400, {"ok": False, "state": "bad_input", "error": "the body is a JSON object"})
            return self._do(lambda: post(svc, p, b, self.client_address[0] in ("127.0.0.1", "::1")))

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    data = Path(os.environ.get("DOCS_MORNING_DATA_DIR", "/data"))
    data.mkdir(parents=True, exist_ok=True)
    svc = Service(Store(str(data / "morning.db")), env=(os.environ.get("DOCS_MORNING_ENV") or "sandbox").strip(),
                  approvers=(os.environ.get("DOCS_MORNING_APPROVERS") or "").split(","), previews=data / "previews")
    lost = svc.store.recover(iso(time.time()))
    if lost:
        log.warning("%d document(s) were being sent when this service stopped: unverified", lost)
    log.info("%s on :%d, the %s account", APP_ID, PORT, svc.env)
    ThreadingHTTPServer(("0.0.0.0", PORT), make_handler(svc)).serve_forever()


if __name__ == "__main__":
    main()
