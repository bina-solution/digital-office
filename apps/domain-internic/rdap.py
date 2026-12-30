"""rdap — the REGISTRY's truth beside the panel's (DGO-4364).

The panel (portal.read_domains) says what InterNIC's own database holds; the registry says what the world resolves.
On 2026-12-25 03:32Z the registrar (PDR, PublicDomainRegistry — InterNIC resells it for gTLDs) held knesset.cloud
because the registrant's e-mail was not verified within ICANN's 15 days. RDAP showed the nameservers
ns1/ns2.verification-hold.suspended-domain.com; the panel went on listing sitesdepot and nothing wrong, and the
office saw nothing for ~42 hours. The hold was in the nameservers' NAMES only: the status list said just «client
transfer prohibited».

So, for every domain the panel lists, this reads its RDAP record from the registry that answers for its TLD, found
in IANA's bootstrap (RFC 9224, kept in /data a week). Not through rdap.org, which follows the same bootstrap: on
2026-12-27 it answered 429 to two of nine names in one round and to the next single question too, so it is only the
fallback for a bootstrap that cannot be read. Then it flags:

  suspended    clientHold / serverHold / verification-hold in its status or in a nameserver's name, or a nameserver
               named «suspended»: the domain does not resolve
  ns_mismatch  the registry's nameserver set is not the panel's
  verify_due   a gTLD 12+ days after its registration, not held, with no evidence that the registrant's e-mail was
               verified: a reminder naming the step, the verification mail from the registrar to the registrant's
               address. The evidence is the registry itself (past the 15 days and one more with no hold: the
               registrar would have held it) or a mark the office's own shell writes (`registrant-verified`,
               mark_verified below). No RDAP server says «verified» (PDR's own, rdapserver.net, was read too).

  no_zone      every nameserver of the domain (the registry's, or the panel's where no registry answers) says that it does not hold the domain (REFUSED, or no such name): it
               is registered, and nothing on it opens. Asked of those nameservers themselves, so it covers a .il too:
               digitaloffice.org.il sat like that until a person asked why it does not open (DGO-4746). Said once, not
               daily: a name bought and not used yet is no alarm. One silent nameserver, and nothing is claimed

It runs on every `domains` read and once a day (app.py's loop, over the panel's list as the last read left it: the
daily round never drives the shared browser, and a nameserver set it compares with is said with the day the panel was
read), every two hours while a domain is in its reminder days. A finding goes to the flow when it first appears and once a day while
it lasts, and `registry.cleared` goes when the registry answers without it; a registry that did not answer clears
nothing. A ccTLD with no RDAP service (.il) is said as such, never flagged.

Nothing here writes to the registrar or to the panel: a registrant's contact is changed only with the owner's yes
(msg 8460).
"""
from __future__ import annotations

import datetime as dt
import http.client
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

#: IANA's bootstrap: which registry's RDAP server answers for which TLD
BOOTSTRAP_URL = os.environ.get("DOMAIN_INTERNIC_RDAP_BOOTSTRAP", "https://data.iana.org/rdap/dns.json")
BOOTSTRAP_MAX_AGE_S = 7 * 24 * 3600
#: a bootstrap that could not be read is asked again after this, not at every name
BOOTSTRAP_RETRY_S = 600
#: the fallback when the bootstrap cannot be read: a redirector over the same bootstrap (rate-limited)
RDAP_URL = os.environ.get("DOMAIN_INTERNIC_RDAP_URL", "https://rdap.org/domain/")
STATE_DIR = Path(os.environ.get("DOMAINS_STATE_DIR", "/data"))
STATE_FILE = STATE_DIR / "registry.json"
BOOTSTRAP_FILE = STATE_DIR / "rdap-bootstrap.json"
AGENT = {"User-Agent": "dgo-domain-internic/1 (rdap)"}
TIMEOUT_S = 15
WORKERS = 4
#: ICANN's 2013 RAA, Whois Accuracy Program Specification: a registrant e-mail not verified within 15 days of a
#: registration is suspended by the registrar (knesset.cloud: registered 12-09 13:17Z, held 12-25 03:32Z)
VERIFY_DAYS = 15
REMIND_DAYS = 12
#: this long past the deadline with no hold, the registrar evidently had nothing to hold it for
GRACE_DAYS = 1
#: a finding that lasts is said again once a day, never at every read
REPUBLISH_S = 23 * 3600
HOLDS = ("clienthold", "serverhold", "verificationhold")
#: the name the registrar's own verification mail goes out under, by its IANA registrar id; else its RDAP name
SENDERS = {"303": "PublicDomainRegistry"}
#: what a finding's going away is said as, by its kind
CLEARED = {"suspended": "המרשם כבר לא מראה השעיה — הדומיין שוחרר",
           "no_zone": "שרתי השמות של הדומיין מכירים אותו עכשיו",
           "ns_mismatch": "שרתי השמות אצל המרשם שוב אלה שבפאנל",
           "verify_due": "התזכורת לאימות המייל נסגרה"}

_LOCK = threading.Lock()
_BOOT_LOCK = threading.Lock()
_BOOT: dict = {"at": 0.0, "table": None, "tried": 0.0}


def _table(doc: dict) -> dict:
    """{tld: the registry's RDAP base} from the bootstrap's services, an https base first."""
    out = {}
    for service in doc.get("services") or []:
        if not (isinstance(service, list) and len(service) >= 2):
            continue
        urls = sorted((str(u) for u in service[1] or []), key=lambda u: not u.startswith("https://"))
        for tld in service[0] or []:
            if urls:
                out[str(tld).lower()] = urls[0]
    return out


def bootstrap(now_s: float | None = None) -> dict | None:
    """IANA's bootstrap as {tld: base}, kept in /data for a week; None when it was never read and cannot be now."""
    now_s = now_s or time.time()
    with _BOOT_LOCK:
        if _BOOT["table"] is not None and now_s - _BOOT["at"] < BOOTSTRAP_MAX_AGE_S:
            return _BOOT["table"]
        doc, at = None, 0.0
        try:
            kept = json.loads(BOOTSTRAP_FILE.read_text(encoding="utf-8"))
            doc, at = kept.get("doc"), float(kept.get("at") or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        if (doc is None or now_s - at >= BOOTSTRAP_MAX_AGE_S) and now_s - _BOOT["tried"] >= BOOTSTRAP_RETRY_S:
            _BOOT["tried"] = now_s
            try:
                with urllib.request.urlopen(urllib.request.Request(BOOTSTRAP_URL, headers=AGENT),
                                            timeout=TIMEOUT_S) as r:
                    fresh = json.loads(r.read() or b"{}")
                if isinstance(fresh, dict) and _table(fresh):
                    doc, at = fresh, now_s
                    BOOTSTRAP_FILE.parent.mkdir(parents=True, exist_ok=True)
                    tmp = BOOTSTRAP_FILE.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"at": at, "doc": doc}), encoding="utf-8")
                    tmp.replace(BOOTSTRAP_FILE)
            except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
                pass                                             # a week-old copy still names the registries
        table = _table(doc) if isinstance(doc, dict) else {}
        if not table:
            return None
        _BOOT.update(at=at, table=table)
        return table


def base_for(domain: str, table: dict) -> str | None:
    """The RDAP base of the registry that holds `domain`: its longest suffix the bootstrap names."""
    labels = domain.strip().rstrip(".").lower().split(".")
    for i in range(1, len(labels)):
        base = table.get(".".join(labels[i:]))
        if base:
            return base
    return None


def _flat(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _ns(names) -> list[str]:
    return sorted({str(n).strip().rstrip(".").lower() for n in names or [] if str(n or "").strip()})


def _when(s) -> dt.datetime | None:
    """An RDAP date (2026-12-09T13:17:41.461Z) as an aware UTC moment, or None."""
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def _iso(d: dt.datetime | None) -> str | None:
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


def _day(d: dt.datetime) -> str:
    """A date as the screen's rows say one: 07.01.2027."""
    return d.astimezone(dt.timezone.utc).strftime("%d.%m.%Y")


def fetch(domain: str, timeout: float = TIMEOUT_S) -> dict:
    """The registry's RDAP answer for one domain: {"ok": True, "rdap": {…}, "url": <who answered>}, or a state —
    no_rdap (the TLD's registry has none: .il), not_found (the registry does not know the name), unreachable."""
    no_rdap = {"ok": False, "state": "no_rdap", "error": f"no RDAP service for .{domain.rsplit('.', 1)[-1]}"}
    table = bootstrap()
    if table is not None:
        base = base_for(domain, table)
        if not base:
            return no_rdap                                       # nothing asked: the bootstrap names no server
        url, direct = base.rstrip("/") + "/domain/" + urllib.parse.quote(domain), True
    else:
        url, direct = RDAP_URL + urllib.parse.quote(domain), False
    req = urllib.request.Request(url, headers={"Accept": "application/rdap+json, application/json", **AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            doc = json.loads(r.read() or b"{}")
            if not isinstance(doc, dict):
                return {"ok": False, "state": "unreachable", "error": "the answer is not an RDAP object"}
            return {"ok": True, "rdap": doc, "url": r.geturl()}
    except urllib.error.HTTPError as e:
        try:
            said = (e.read() or b"").decode("utf-8", "replace")
        except OSError:
            said = ""
        if e.code == 404:
            # through the fallback, rdap.org answers 404 itself for a TLD whose registry runs no RDAP; a 404 from a
            # registry is a name that registry does not hold
            if not direct and ("No RDAP service" in said or urllib.parse.urlsplit(e.geturl() or url).hostname
                               == urllib.parse.urlsplit(RDAP_URL).hostname):
                return no_rdap
            return {"ok": False, "state": "not_found", "error": "the registry does not hold this name",
                    "url": e.geturl()}
        return {"ok": False, "state": "unreachable", "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        # (an IncompleteRead or a bad status line is an HTTPException, not an OSError: the second reader)
        return {"ok": False, "state": "unreachable", "error": f"{type(e).__name__}: {e}"[:200]}


def _holds(domain: str, server: str, timeout: float = 2.0) -> bool | None:
    """Does this nameserver hold the domain: one SOA question over UDP, asked of the server itself. None: it did not
    say (silence, SERVFAIL, a name that does not resolve)."""
    ask = (b"".join(bytes([len(p)]) + p for p in domain.encode("idna").split(b".")) + b"\0" + struct.pack(">HH", 6, 1))
    try:
        to = socket.getaddrinfo(server, 53, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
    except OSError:
        return None
    for _ in range(2):
        mark = os.urandom(2)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(timeout)
                s.connect(to)
                s.send(mark + struct.pack(">HHHHH", 0, 1, 0, 0, 0) + ask)
                got = s.recv(4096)
        except OSError:
            continue
        if len(got) < 12 or got[:2] != mark:
            continue
        flags, _, found = struct.unpack(">HHH", got[2:8])
        code = flags & 15
        if code == 0:
            return bool(flags & 0x0400 or found)                 # authoritative, or it has the record
        return False if code in (3, 5) else None                 # NXDOMAIN, REFUSED: not a name it holds
    return None


def zone_at(domain: str, servers: list[str]) -> dict:
    """{"held": True | False | None, "servers": […]}: False only when every server asked said it does not hold it."""
    said: list = []
    for s in servers[:4]:
        said.append(_holds(domain, s))
        if said[-1]:                                             # one that holds it settles it
            break
    held = True if True in said else False if said and None not in said else None
    return {"held": held, "servers": list(servers)}


def _zone_flag(name: str, zone: dict, before: dict) -> list[dict]:
    if zone.get("held") is False:
        return [{"kind": "no_zone", "level": "warn", "once": True, "servers": zone.get("servers") or [],
                 "says": f"{name} רשום, אבל שרתי השמות שלו ({' '.join(zone.get('servers') or [])}) לא מכירים אותו — "
                         f"שום כתובת בו לא נפתחת",
                 "step": "לפתוח לו ניהול DNS בפורטל ולהוסיף רשומה ראשונה"}]
    if zone.get("held") is None:                                 # nobody said: what was known stays, marked stale
        return [dict(f, stale=True) for f in before.get("findings") or [] if f.get("kind") == "no_zone"]
    return []


def summary(doc: dict) -> dict:
    """What the registry says, in the fields that matter here."""
    events = {str(e.get("eventAction") or "").lower(): e.get("eventDate") for e in doc.get("events") or []}
    registrar, registrar_id = "", ""
    for ent in doc.get("entities") or []:
        if "registrar" not in (ent.get("roles") or []):
            continue
        card = ent.get("vcardArray") or []
        for item in (card[1] if len(card) > 1 and isinstance(card[1], list) else []):
            if isinstance(item, list) and len(item) > 3 and item[0] == "fn":
                registrar = str(item[3] or "")
        for pid in ent.get("publicIds") or []:
            if "registrar" in str(pid.get("type") or "").lower():
                registrar_id = str(pid.get("identifier") or "")
    return {"status": [str(s) for s in doc.get("status") or []],
            "nameservers": _ns(n.get("ldhName") for n in doc.get("nameservers") or []),
            "registered": _iso(_when(events.get("registration"))),
            # a transfer to a new registrar starts the 15 days again (RFC 8056's event `transfer`; the second reader)
            "transferred": _iso(_when(events.get("transfer"))),
            "changed": _iso(_when(events.get("last changed"))),
            "registrar": registrar, "registrar_id": registrar_id}


def is_gtld(domain: str) -> bool:
    """ICANN's verification binds the registrars of gTLDs; a ccTLD (two letters: .il, .co.il) keeps its own rules. An
    IDN TLD (xn--…) is left out rather than guessed: Israel's .ישראל is one."""
    tld = domain.strip().rstrip(".").rsplit(".", 1)[-1].lower()
    return len(tld) > 2 and not tld.startswith("xn--")


def sender(reg: dict) -> str:
    """Who the verification mail comes from, as its inbox shows it."""
    if reg.get("registrar_id") in SENDERS:
        return SENDERS[reg["registrar_id"]]
    name = reg.get("registrar") or ""
    return name.split("d/b/a", 1)[1].strip() if "d/b/a" in name else (name or "הרשם")


def findings(domain: str, panel: dict, reg: dict, now: dt.datetime, mark: dict | None = None,
             panel_at: str | None = None) -> tuple[list, dict]:
    """(the flags, the verification's state) of one domain, from its panel row (as read at `panel_at`: the daily
    round compares with the panel's LAST read, and says when that was) and the registry's summary."""
    out: list[dict] = []
    contact = str((panel or {}).get("contact") or "").strip()
    mail = f"מייל האימות מ-{sender(reg)} שנשלח לכתובת של בעל הדומיין" + (f" ({contact})" if contact else "")
    status_held = [s for s in reg["status"] if _flat(s) in HOLDS]
    ns_held = [n for n in reg["nameservers"] if any(h in _flat(n) for h in HOLDS) or "suspended" in n]
    held = status_held + ns_held
    for_verification = any("verificationhold" in _flat(x) for x in status_held + ns_held)
    if held:
        # what the record SAYS, not a status it does not have: PDR's record for knesset.cloud lists only
        # «client transfer prohibited», and the hold is in the NAMESERVERS' names. Calling that «the registrar
        # suspended it» claims a status the registry never returned (the owner, msg 8559).
        said = (f"{domain} לא נפתר: שרתי השמות אצל המרשם הם {', '.join(ns_held)}"
                if ns_held and not status_held else
                f"{domain} מוחזק אצל הרשם ({', '.join(status_held)}) — הוא לא נפתר בעולם")
        out.append({"kind": "suspended", "level": "bad", "evidence": held, "verification": for_verification,
                    "hold_in": "nameservers" if ns_held and not status_held else "status",
                    "says": said,
                    "step": (f"ללחוץ על הקישור ב{mail}; הרשם משחרר את הדומיין אחרי האימות" if for_verification
                             else f"לברר מול {reg.get('registrar') or 'הרשם'} למה הדומיין מוחזק")})
    panel_ns = _ns((panel or {}).get("nameservers"))
    # none at the registry is no delegation at all when its status says `inactive` (RFC 5731); an answer that leaves its
    # nameservers out without saying so tells nothing (the second reader, twice)
    inactive = any(_flat(s) == "inactive" for s in reg["status"])
    if panel_ns and (reg["nameservers"] or inactive) and panel_ns != reg["nameservers"]:
        when = f", כפי שנקרא ב-{_day(_when(panel_at))}" if _when(panel_at) else ""
        changed, read = _when(reg.get("changed")), _when(panel_at)
        # the registry changed AFTER the panel was last read (the daily round compares with that read): the panel may say
        # the same by now — said once, as a reason to read it, never a daily alarm (a hold is flagged on its own above)
        unconfirmed = bool(changed and read and changed > read and not held)
        out.append({"kind": "ns_mismatch", "level": "bad" if held or not reg["nameservers"] else "warn",
                    "registry": reg["nameservers"], "panel": panel_ns, "panel_read_at": panel_at,
                    **({"unconfirmed": True, "step": f"המרשם השתנה ב-{_day(changed)}, אחרי שהפאנל נקרא — "
                                                     f"קריאה מהפורטל (./dgo domain-internic domains) תכריע"}
                       if unconfirmed else {}),
                    "says": (f"שרתי השמות של {domain} אצל המרשם ({' '.join(reg['nameservers'])}) "
                             f"אינם אלה שבפאנל ({' '.join(panel_ns)}{when})" if reg["nameservers"] else
                             f"אצל המרשם אין ל-{domain} שרתי שמות — הוא לא נפתר בעולם; בפאנל: "
                             f"{' '.join(panel_ns)}{when}")})
    ver: dict = {"state": "n/a"}
    starts = [d for d in (_when(reg.get("registered")), _when(reg.get("transferred"))) if d]
    registered = max(starts) if starts else None
    if is_gtld(domain) and registered:
        due = registered + dt.timedelta(days=VERIFY_DAYS)
        remind = registered + dt.timedelta(days=REMIND_DAYS)
        ver = {"due": _iso(due), "remind_from": _iso(remind)}
        if held:
            ver["state"] = "held"
        elif mark:
            ver.update(state="marked", by=mark.get("by"), at=mark.get("at"))
        elif now >= due + dt.timedelta(days=GRACE_DAYS):
            ver["state"] = "passed"
        elif now >= remind:
            ver["state"] = "remind"
            out.append({"kind": "verify_due", "level": "warn", "due": _iso(due),
                        "says": f"מייל בעל הדומיין {domain} לא אומת — עד {_day(due)}, ואחרי זה הרשם משעה אותו",
                        "step": f"ללחוץ על הקישור ב{mail}",
                        "then": f'./dgo domain-internic registrant-verified {domain} --by "<מי>: <איך>"'})
        else:
            ver["state"] = "window"
    return out, ver


# ── the kept state: /data/registry.json ───────────────────────────────────────────────────────────────────────────
def load() -> dict:
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def _save(st: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE_FILE)


def _settle(st: dict, name: str, row: dict, publish, now: dt.datetime) -> None:
    """Store one domain's row; tell the flow what is new in its findings (or a day old) and what cleared since. Only a
    registry that ANSWERED clears a finding: an unread one keeps the last findings, marked stale."""
    told = st.setdefault("published", {}).setdefault(name, {})
    for f in row["findings"]:
        if f.get("stale") or now.timestamp() - float(told.get(f["kind"]) or 0) < REPUBLISH_S:
            continue
        if (f.get("unconfirmed") or f.get("once")) and told.get(f["kind"]):     # said once: a reason to look, no alarm
            continue
        publish(f"registry.{f['kind']}", f["says"] + (f" · {f['step']}" if f.get("step") else ""),
                {"domain": name, **{k: v for k, v in f.items() if k != "says"}})
        told[f["kind"]] = now.timestamp()
    answered = bool((row.get("registry") or {}).get("ok"))
    if answered or "no_zone" in told:                            # no_zone is the nameservers' word, not the registry's
        live = {f["kind"] for f in row["findings"]}
        grave = any(f.get("level") == "bad" for f in row["findings"])
        for kind in [k for k in told if k not in live and (answered or k == "no_zone")]:
            # the reminder ends in a hold (or in no delegation at all): that is no «closed», the bad finding's own event
            # says what happened (the second reader: «התזכורת נסגרה» went out in the very round it was suspended)
            if not (kind == "verify_due" and grave):
                publish("registry.cleared", f"{name}: {CLEARED.get(kind, kind)}", {"domain": name, "kind": kind})
            del told[kind]
    st.setdefault("domains", {})[name] = row


def _row(name: str, answer: dict, panel: dict, mark: dict | None, before: dict, now: dt.datetime,
         panel_at: str | None = None) -> dict:
    if answer.get("ok"):
        try:
            reg = summary(answer.get("rdap") or {})
            flags, ver = findings(name, panel, reg, now, mark, panel_at)
        except Exception as e:                                   # noqa: BLE001 — one registry's odd answer is its own
            answer = {"ok": False, "state": "unreachable", "error": f"an answer this reader cannot read: "
                                                                    f"{type(e).__name__}: {e}"[:200]}
        else:
            return {"registry": {"ok": True, **reg, "source": answer.get("url")}, "findings": flags,
                    "verification": ver, "checked_at": _iso(now)}
    stale = answer.get("state") == "unreachable"
    return {"registry": {k: answer.get(k) for k in ("ok", "state", "error")},
            "findings": [dict(f, stale=True) for f in before.get("findings") or []] if stale else [],
            "verification": (before.get("verification") if stale else None) or {"state": "n/a"},
            "checked_at": before.get("checked_at") if stale else _iso(now)}


#: a hold first: it is the cause, and the other nameservers are what it looks like
KINDS = {"suspended": 0, "ns_mismatch": 1, "no_zone": 2, "verify_due": 3}


def _alerts(rows: dict) -> list[dict]:
    order = {"bad": 0, "warn": 1}
    out = [{"domain": n, **f} for n, r in rows.items() for f in r.get("findings") or []]
    return sorted(out, key=lambda a: (order.get(a.get("level"), 2), a["domain"], KINDS.get(a["kind"], 9)))


def check(panel_rows: list[dict] | None, publish, now: dt.datetime | None = None, fetcher=None) -> dict:
    """One round: the registry of every domain on the panel's list (this read's `panel_rows`, or the last list kept
    when None), its findings beside the panel's row, the flow told, the state kept."""
    now = now or dt.datetime.now(dt.timezone.utc)
    fetcher = fetcher or fetch
    with _LOCK:
        st = load()
        if panel_rows is not None:
            st["panel"] = {"read_at": _iso(now), "domains": {
                str(r["name"]).lower(): {"nameservers": r.get("nameservers") or [], "contact": r.get("contact") or ""}
                for r in panel_rows if r.get("name")}}
        panel = (st.get("panel") or {}).get("domains") or {}
        if not panel:
            return {"ok": False, "state": "no_panel_list",
                    "error": "the panel's domain list was never read here: ./dgo domain-internic domains"}
        names = sorted(panel)

        def ask(name):                                           # a fault is that domain's, never the round's
            try:
                return fetcher(name)
            except Exception as e:                               # noqa: BLE001
                return {"ok": False, "state": "unreachable", "error": f"{type(e).__name__}: {e}"[:200]}
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            answers = dict(zip(names, pool.map(ask, names)))

            def ask_zone(name):
                try:                                             # the registry's servers are what the world asks; the
                    reg = answers[name]                          # panel's list may be older than a move elsewhere
                    live = summary(reg.get("rdap") or {})["nameservers"] if reg.get("ok") else []
                    return zone_at(name, live or _ns(panel[name].get("nameservers")))
                except Exception:                                # noqa: BLE001 — a name we cannot ask about says nothing
                    return {"held": None}
            zones = dict(zip(names, pool.map(ask_zone, names)))
        before, marks = st.get("domains") or {}, st.get("verified") or {}
        panel_at = (st.get("panel") or {}).get("read_at")
        st["domains"] = {}
        for name in names:
            was = before.get(name) or {}
            row = _row(name, answers[name], panel[name], marks.get(name), was, now, panel_at)
            row["findings"] = [f for f in row["findings"] if f["kind"] != "no_zone"]
            if not any(f["kind"] == "suspended" for f in row["findings"]):       # a hold is the cause, said on its own
                row["findings"] += _zone_flag(name, zones[name], was)
            _settle(st, name, row, publish, now)
        st["published"] = {n: k for n, k in (st.get("published") or {}).items() if n in panel and k}
        st["checked_at"] = _iso(now)
        _save(st)
        return {"ok": True, "checked_at": st["checked_at"], "panel_read_at": st["panel"]["read_at"],
                "domains": st["domains"], "alerts": _alerts(st["domains"])}


def attach(res: dict, publish, **kw) -> dict:
    """The panel's answer (portal.read_domains) with the registry's beside each row, and the round's alerts on top.
    The registry failing never fails the panel's answer: it is said in `registry`."""
    if not res.get("ok"):
        return res
    try:
        out = check(res.get("domains") or [], publish, **kw)
    except Exception as e:                                       # noqa: BLE001 — the panel's read stands
        return {**res, "registry": {"ok": False, "state": "unknown_error", "error": f"{type(e).__name__}: {e}"[:300]}}
    if not out.get("ok"):
        return {**res, "registry": out}
    for d in res.get("domains") or []:
        row = out["domains"].get(str(d.get("name") or "").lower()) or {}
        d.update(registry=row.get("registry"), findings=row.get("findings") or [], verification=row.get("verification"))
    return {**res, "registry": {"ok": True, "checked_at": out["checked_at"], "alerts": out["alerts"]}}


#: while a domain is in its last days before the registrar holds it, the registry is read this often, not once a day: a
#: hold then shows within two hours (the second reader: once a day, it could go unseen another 24)
REMIND_EVERY_S = 2 * 3600


def due(every_s: float, now: dt.datetime | None = None) -> bool:
    """Is a round due: a panel list kept, and no round for `every_s` — or for REMIND_EVERY_S while a domain is in its
    reminder days?"""
    st = load()
    if not (st.get("panel") or {}).get("domains"):
        return False
    last = _when(st.get("checked_at"))
    now = now or dt.datetime.now(dt.timezone.utc)
    if any((r.get("verification") or {}).get("state") == "remind" for r in (st.get("domains") or {}).values()):
        every_s = min(every_s, REMIND_EVERY_S)
    return last is None or (now - last).total_seconds() >= every_s


def last() -> dict:
    """The last round, as kept: nothing is fetched."""
    st = load()
    rows = st.get("domains") or {}
    return {"ok": True, "checked_at": st.get("checked_at"), "panel_read_at": (st.get("panel") or {}).get("read_at"),
            "domains": rows, "alerts": _alerts(rows), "verified": st.get("verified") or {}}


def brief() -> dict:
    """For /api/state and `status`: when, what is flagged, and every verification window still open."""
    full = last()
    return {"checked_at": full["checked_at"], "panel_read_at": full["panel_read_at"],
            "alerts": [{k: a.get(k) for k in ("domain", "kind", "level", "says", "step", "stale")} for a in full["alerts"]],
            "verification": [{"domain": n, **(r.get("verification") or {})} for n, r in sorted(full["domains"].items())
                             if (r.get("verification") or {}).get("state") in ("window", "remind")]}


def mark_verified(domain: str, by: str, publish, now: dt.datetime | None = None) -> dict:
    """The office's own shell says the registrant's e-mail of `domain` was verified (who, how). The reminder stops at
    once, from the registry's last answer; a hold the registry shows later is flagged whatever the mark says."""
    domain, by = (domain or "").strip().rstrip(".").lower(), (by or "").strip()
    if not domain or not by:
        return {"ok": False, "state": "invalid", "error": "registrant-verified <domain> --by \"<who>: <how>\""}
    now = now or dt.datetime.now(dt.timezone.utc)
    with _LOCK:
        st = load()
        panels = (st.get("panel") or {}).get("domains") or {}
        if domain not in panels:
            # a mark on a name the panel does not list would be a success line with nothing behind it (rule 12)
            return {"ok": False, "state": "unknown_domain",
                    "error": (f"{domain} is not on the panel's list as last read: {', '.join(sorted(panels))}" if panels
                              else "the panel's domain list was never read here: ./dgo domain-internic domains, then "
                                   "mark again")}
        mark = {"by": by, "at": _iso(now)}
        st.setdefault("verified", {})[domain] = mark
        publish("registry.verified", f"{domain}: מייל בעל הדומיין סומן כמאומת · {by}", {"domain": domain, **mark})
        row = (st.get("domains") or {}).get(domain)
        if row and (row.get("registry") or {}).get("ok"):
            reg = {k: row["registry"].get(k) for k in ("status", "nameservers", "registered", "transferred", "changed",
                                                        "registrar", "registrar_id")}
            flags, ver = findings(domain, panels[domain], reg, now, mark, (st.get("panel") or {}).get("read_at"))
            _settle(st, domain, {**row, "findings": flags, "verification": ver}, publish, now)
        elif row:
            # the registry did not answer last time: the reminder it left goes now, the hold (if any) stays
            ver = row.get("verification") or {"state": "n/a"}
            st["domains"][domain] = {**row, "findings": [f for f in row.get("findings") or []
                                                         if f.get("kind") != "verify_due"],
                                     "verification": {**ver, "state": "marked", **mark}
                                     if ver.get("state") in ("window", "remind") else ver}
            (st.get("published") or {}).get(domain, {}).pop("verify_due", None)
        _save(st)
        return {"ok": True, "domain": domain, "mark": mark,
                "verification": ((st.get("domains") or {}).get(domain) or {}).get("verification")}
