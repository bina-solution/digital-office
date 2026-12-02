#!/usr/bin/env python3
"""azaria-group — «עזריה בקבוצה»: the office's group, Azaria kept in it, who may speak, scheduled reports (DGO-2504).

ONE APP, THE SAME IN EVERY OFFICE. The owner, 2026-11-25: «a seperated dgo app called azaria-group it uses tg or
whatsapp selcted group and give 4 channles … unified all across all dgos». This service is three of the four: the API
(below), the screen (../static, served here), and the CLI's door (../cli.py is piped into this container by the hooks).
The fourth, the flow, is `dgo:flow:azaria-group` (flowpub, mounted from the platform).

WHAT IT KNOWS, AND FROM WHERE (nothing here is a second copy of another app's state):
- the office's CHOICES — the group, Azaria on/off and how she answers, access, reports — in its own store,
  /data/settings.json (data/azaria-group/state). The screen, the CLI and the API write that one file, through check():
  a value of the wrong kind, an unknown key or an unknown report is refused in Hebrew and nothing is saved.
- the group's LIVE STATE — the relay's own status JSON (`dgo:telegram:relay:status`, written by the relay, DGO-2501),
  the desk's records (`dgo:desk:requests`) and the group's remembered messages (`dgo:desk:msgs:<chat>`), read from
  the office's redis, never written here; and the account that hears the group, from the telegram app's own API.
- its grade — grade.py beside this file, the one grader of the channel (`./dgo azaria-group status` and
  `./dgo telegram channel status` both print it).

Endpoints: GET /healthz · GET /api/status · GET|POST /api/settings · GET /api/feed?n=40 · GET /api/desk ·
GET /ops · POST /status|/settings|/feed|/desk|/flow ({"ok":true,"op":…,"data":…}) · GET / and /<tab> = the screen.
"""
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "static")
DATA = os.getenv("AZARIA_GROUP_DATA") or "/data"
SETTINGS = os.path.join(DATA, "settings.json")
STATUS_KEY = "dgo:telegram:relay:status"
BOT_KEY = "dgo:azaria-group:bot"        # the bot's reader's own state (relay/botsource.py STATE_KEY)
REPORTS_KEY = "dgo:azaria-group:reports"  # what each scheduled report did last + the clock (relay/reports.py STATE_KEY)
REQUESTS = "dgo:desk:requests"
ANSWERS = "dgo:desk:answers"
MSGS = "dgo:desk:msgs:%s"
APP = "azaria-group"
TABS = ("feed", "azaria", "access", "reports", "setup")
OPS = ["status", "settings", "feed", "desk", "flow"]
MAX_BODY = 65536

sys.path.insert(0, HERE)
import grade  # noqa: E402  (the channel's one grader)

sys.path.insert(0, "/opt/dgo")
try:
    import flowpub  # noqa: E402
except ImportError:                    # a test, or an office that did not mount it: events are not published
    flowpub = None

#: The office's choices, as a new office starts (nothing of one company here: the group is chosen on the screen).
DEFAULTS = {
    "provider": "telegram",
    # source: how the group is heard — «account» (the owner's Telegram account, the telegram app's stream) or «bot» (the
    # office's own bot, polled by the relay service: relay/botsource.py, azg-201)
    "group": {"title": "", "chat_id": "", "source": "account"},
    # lanes: the desk's parallel workers, one model family each (relay/lanes.py, DGO-2620) — the owner's four, msg 1975
    "azaria": {"on": True, "mode": "all", "door": "claude", "desk": True, "renew": True,
               "lanes": ["opus", "opus", "sonnet", "sonnet"]},
    "access": {"door_requests": True, "only_approved": False, "people": []},
    "reports": [
        {"id": "door-daily", "on": False, "at": "08:00"},
        {"id": "board-news", "on": False, "at": "20:00"},
        {"id": "herd", "on": False, "at": "09:30"},
        {"id": "desk", "on": False, "at": "18:00"},
        {"id": "search", "on": False, "at": "07:00"},
    ],
    "rules": {"errors": True, "links": True, "warnings": False},
    # search: the phrases whose place on Google the «search» report follows, and the office's own sites (DGO-1765)
    "search": {"phrases": [], "sites": []},
}
REPORT_IDS = tuple(r["id"] for r in DEFAULTS["reports"])
CHAT_ID = re.compile(r"-?\d{1,20}")
PERSON = re.compile(r"[0-9]{3,20}")       # a Telegram user id (ASCII digits: «٥٠٠١» would match no one, ever)
LANE_FAMILIES = ("opus", "sonnet", "haiku", "fable")
HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
#: what each leaf may hold — anything else is refused, never stored (the second reader: `group=-100…` stored a string
#: where a section belongs, and every read of the status died on it until the file was edited by hand)
LEAVES = {
    "group": {"title": str, "chat_id": "chat_id", "source": ("account", "bot")},
    "azaria": {"on": bool, "mode": ("all", "addressed"), "door": ("claude", "ds"), "desk": bool, "renew": bool,
               "lanes": "lanes"},
    "access": {"door_requests": bool, "only_approved": bool, "people": "people"},
    "rules": {"errors": bool, "links": bool, "warnings": bool},
    "search": {"phrases": "phrases", "sites": "sites"},
}
SAID = {"group": "הקבוצה", "azaria": "עזריה בקבוצה", "access": "ניהול הגישה", "rules": "ההתראות",
        "search": "מעקב חיפוש"}
#: a site the search report looks for: a domain as Google shows it — «digital-office.co.il», never an address
DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
SUFFIXES = ("co", "com", "org", "net", "ac", "gov", "muni", "k12", "idf", "edu")
_lock = threading.Lock()


# ── redis: the few reads this needs, over the wire protocol (the image carries no client) ─────────────────────────
class Redis:
    def __init__(self, host=None, port=None, password=None, timeout=5.0):
        self.host = host or os.getenv("REDIS_HOST") or "redis"
        self.port = int(port or os.getenv("REDIS_PORT") or 6379)
        self.password = (os.getenv("REDIS_PASSWORD") or "") if password is None else password
        self.timeout = timeout

    def _reply(self, f):
        line = f.readline()
        if not line:
            raise ConnectionError("redis closed the connection")
        kind, rest = line[:1], line[1:].rstrip(b"\r\n")
        if kind == b"+":
            return rest.decode("utf-8", "replace")
        if kind == b"-":
            raise ConnectionError("redis refused: " + rest.decode("utf-8", "replace")[:200])
        if kind == b":":
            return int(rest)
        if kind == b"$":
            n = int(rest)
            return None if n < 0 else f.read(n + 2)[:-2].decode("utf-8", "replace")
        if kind == b"*":
            n = int(rest)
            return None if n < 0 else [self._reply(f) for _ in range(n)]
        raise ConnectionError("redis sent an unknown reply")

    def cmds(self, *commands):
        """Each command in turn on one connection → their replies."""
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            f = s.makefile("rb")
            out = []
            for args in ((("AUTH", self.password),) if self.password else ()) + commands:
                s.sendall(b"*%d\r\n" % len(args) + b"".join(
                    b"$%d\r\n%s\r\n" % (len(a), a) for a in (str(x).encode("utf-8") for x in args)))
                out.append(self._reply(f))
            return out[1:] if self.password else out


def _pairs(flat):
    flat = flat if isinstance(flat, list) else []
    return dict(zip(flat[0::2], flat[1::2]))


def _json(raw, default=None):
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def chat_of(v) -> str:
    """A chat id as the office writes it — «-100…» — from a number or a string; "" when it is not one."""
    s = str(v if v is not None else "").strip()
    return s if CHAT_ID.fullmatch(s) else ""


# ── the office's choices ──────────────────────────────────────────────────────────────────────────────────────
def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def load_settings():
    """The defaults, with what the office chose laid over them — reports merged BY ID, so a report the app learns later
    appears in an office that already has a file (the second reader)."""
    doc = _json(_read(SETTINGS), {})
    doc = doc if isinstance(doc, dict) else {}
    out = json.loads(json.dumps(DEFAULTS))
    if doc.get("provider") in ("telegram", "whatsapp"):
        out["provider"] = doc["provider"]
    for sec in LEAVES:
        mine = doc.get(sec)
        if isinstance(mine, dict):
            for k, v in mine.items():
                if k in LEAVES[sec]:
                    if LEAVES[sec][k] == "people" and isinstance(v, list):
                        # an old entry without an id (the rule before azg-401 took names) drops alone — never the whole
                        # list, which the next save of any setting would then erase from the file (the second reader)
                        v = [p for p in v if isinstance(p, str) and p.split()[:1] and PERSON.fullmatch(p.split()[0])]
                    try:                      # a value of the wrong kind in an old file is the default, never shown ON
                        out[sec][k] = _leaf(sec, k, v)
                    except ValueError:
                        pass
    by = {r["id"]: r for r in out["reports"]}
    for r in doc.get("reports") or []:
        if isinstance(r, dict) and r.get("id") in by:
            if isinstance(r.get("on"), bool):
                by[r["id"]]["on"] = r["on"]
            if isinstance(r.get("at"), str) and HHMM.fullmatch(r["at"]):
                by[r["id"]]["at"] = r["at"]
    return out


def _leaf(sec, key, v):
    kind = LEAVES[sec][key]
    where = "%s · %s" % (SAID[sec], key)
    if kind is bool:
        if not isinstance(v, bool):
            raise ValueError("%s: כן או לא (true / false), לא %r" % (where, v))
        return v
    if kind is str:
        if not isinstance(v, str) or len(v) > 200:
            raise ValueError("%s: טקסט קצר" % where)
        return v.strip()
    if kind == "chat_id":
        c = chat_of(v)
        if v not in ("", None) and not c:
            raise ValueError("%s: מזהה קבוצה הוא מספר, כמו ‎-1001234567890" % where)
        return c
    if kind == "lanes":
        # one model family per lane, at most six (relay/lanes.py); «opus,sonnet» from the CLI is the same list; [] = none
        words = v.replace(" ", ",").split(",") if isinstance(v, str) else v
        if not (isinstance(words, list) and all(isinstance(w, str) for w in words)):
            raise ValueError("%s: רשימת מודלים, כמו opus,opus,sonnet,sonnet" % where)
        out = [w.strip().lower() for w in words if w.strip()]
        bad = [w for w in out if w not in LANE_FAMILIES]
        if bad or len(out) > 6:
            raise ValueError("%s: עד שישה מסלולים, כל אחד מ-%s — לא «%s»"
                             % (where, " / ".join(LANE_FAMILIES), (bad or out)[0][:20]))
        return out
    if kind == "people":
        # a person is their Telegram id — what a command is allowed by, never a name anyone can take — and a name to
        # read it by: «123456789 משה» (azg-401)
        if not (isinstance(v, list) and all(isinstance(p, str) for p in v)):
            raise ValueError("%s: רשימה של אנשים, כמו ‎123456789 משה" % where)
        out = [" ".join(p.split())[:100] for p in v if p.strip()]     # a long name is cut, never the reason a save fails
        bad = [p for p in out if not PERSON.fullmatch(p.split()[0])]
        if bad:
            raise ValueError("%s: כל איש מתחיל במזהה הטלגרם שלו (מספר), למשל ‎123456789 משה — לא «%s»" % (where, bad[0][:40]))
        return out
    if kind == "phrases":
        # what people type into Google, at most eight; «א|ב» from the CLI is the same list; [] = none
        words = v.split("|") if isinstance(v, str) else v
        if not (isinstance(words, list) and all(isinstance(w, str) for w in words)):
            raise ValueError("%s: רשימת ביטויים, כמו פתרונות תוכנה לעסקים|הלשכה הדיגיטלית" % where)
        out = [" ".join(w.split()) for w in words if w.strip()]
        if len(out) > 8 or any(len(w) > 80 for w in out):
            raise ValueError("%s: עד שמונה ביטויים, כל אחד עד 80 תווים" % where)
        return out
    if kind == "sites":
        # the office's own sites, as Google shows them: «https://www.x.co.il/» is x.co.il; «a,b» from the CLI is a list
        words = v.replace(" ", ",").split(",") if isinstance(v, str) else v
        if not (isinstance(words, list) and all(isinstance(w, str) for w in words)):
            raise ValueError("%s: רשימת אתרים, כמו digital-office.co.il,bina-solutions.co.il" % where)
        out = []
        for w in words:
            w = re.sub(r"^https?://", "", w.strip().lower()).split("/")[0]
            w = w[4:] if w.startswith("www.") else w
            if w and w not in out:
                out.append(w)
        # «co.il» alone is a suffix every Israeli site ends in: it would be «place 1» on any search (the second reader)
        bad = [w for w in out if not DOMAIN.fullmatch(w) or (w.count(".") == 1 and w.split(".")[0] in SUFFIXES)]
        if bad or len(out) > 8:
            raise ValueError("%s: עד שמונה אתרים, כל אחד שם מתחם כמו digital-office.co.il — לא «%s»"
                             % (where, (bad or out)[0][:40]))
        return out
    if v not in kind:
        raise ValueError("%s: אחד מ-%s" % (where, " / ".join(kind)))
    return v


def people_ids(access) -> list:
    """The Telegram ids of access → people (each entry «<id> <name>»): who may command besides the owner's own account."""
    out = []
    for p in (access or {}).get("people") or []:
        first = str(p).split()[:1]
        if first and PERSON.fullmatch(first[0]):
            out.append(first[0])
    return out


def check(change) -> dict:
    """A change from the screen, the CLI or the API → the same change, every leaf of the right kind; or ValueError in
    Hebrew, and then NOTHING is saved (all or nothing)."""
    if not isinstance(change, dict) or not change:
        raise ValueError("שינוי הוא אובייקט JSON שיש בו לפחות הגדרה אחת")
    out = {}
    for k, v in change.items():
        if k == "provider":
            if v not in ("telegram", "whatsapp"):
                raise ValueError("ספק הוא telegram או whatsapp")
            out[k] = v
        elif k in LEAVES:
            if not isinstance(v, dict) or not v:
                raise ValueError("%s: הגדרה של חלק, כמו %s.%s=…" % (SAID[k], k, next(iter(LEAVES[k]))))
            unknown = [x for x in v if x not in LEAVES[k]]
            if unknown:
                raise ValueError("%s: אין הגדרה בשם %s" % (SAID[k], ", ".join(map(str, unknown))))
            out[k] = {x: _leaf(k, x, y) for x, y in v.items()}
        elif k == "reports":
            if not isinstance(v, list) or not v:
                raise ValueError("דוחות: רשימה של {id, on, at}")
            reps = []
            for r in v:
                if not isinstance(r, dict) or r.get("id") not in REPORT_IDS:
                    raise ValueError("אין דוח בשם %r — יש: %s" % ((r or {}).get("id") if isinstance(r, dict) else r,
                                                                  ", ".join(REPORT_IDS)))
                extra = [x for x in r if x not in ("id", "on", "at")]
                if extra:
                    raise ValueError("דוח %s: אין לו הגדרה בשם %s" % (r["id"], ", ".join(extra)))
                if "on" in r and not isinstance(r["on"], bool):
                    raise ValueError("דוח %s: on הוא true או false" % r["id"])
                if "at" in r and not (isinstance(r["at"], str) and HHMM.fullmatch(r["at"])):
                    raise ValueError("דוח %s: שעה נכתבת HH:MM" % r["id"])
                reps.append(dict(r))
            out[k] = reps
        else:
            raise ValueError("אין הגדרה בשם %s" % k)
    return out


def save_settings(change) -> dict:
    change = check(change)
    with _lock:
        cur = load_settings()
        for k, v in change.items():
            if k in LEAVES:
                cur[k].update(v)
            elif k == "reports":
                by = {r["id"]: r for r in cur["reports"]}
                for r in v:
                    by[r["id"]].update({x: r[x] for x in ("on", "at") if x in r})
            else:
                cur[k] = v
        # heard through the bot nobody's message is the owner's own (`out`): «only approved» with nobody approved would
        # keep EVERYONE from Azaria, the owner too — refused with what to do, never saved (the second reader)
        if cur["group"].get("source") == "bot" and cur["access"].get("only_approved") \
                and not people_ids(cur["access"]):
            raise ValueError("ניהול הגישה: בלשכה שנשמעת דרך הבוט «רק אנשים מאושרים» בלי אף איש ברשימה ישאיר את כולם "
                             "בחוץ, גם את הבעלים — הוסיפו קודם אנשים («דיברו בקבוצה לאחרונה» → «הוסף»)")
        os.makedirs(DATA, exist_ok=True)
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cur, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, SETTINGS)
    if flowpub:
        flowpub.emit(APP, "settings.changed", "הגדרות הקבוצה השתנו: " + ", ".join(sorted(change)),
                     data={"keys": sorted(change)})
    return cur


# ── what the group is doing ──────────────────────────────────────────────────────────────────────────────────
def relay_status(r=None):
    try:
        raw, = (r or Redis()).cmds(("GET", STATUS_KEY))
    except (OSError, ConnectionError, ValueError):
        return None, "redis did not answer"
    return grade.load(raw), ""                       # a dict, or None — never a list or a string to .get on


def account():
    """The account that hears the group, from the telegram app's own API — None when this office has no telegram app
    (then it is not graded: an office whose group is heard by its bot is not «down» for want of an account)."""
    url = (os.getenv("TELEGRAM_URL") or "http://telegram:8984").rstrip("/") + "/api/status"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            doc = json.loads(r.read().decode("utf-8", "replace"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def group_of(st, relay) -> dict:
    """The group, field by field: what the office chose, else what the relay knows (a name typed without the id still
    shows the relay's id — the second reader)."""
    g, relay = st["group"], relay or {}
    return {"title": str(g.get("title") or relay.get("chat") or ""),
            "chat_id": chat_of(g.get("chat_id")) or chat_of(relay.get("chat_id"))}


def account_matters(relay) -> bool:
    """Is the account part of this office's channel? Yes where the relay hears the group through it — its status says
    `source` «account» (a relay before that field: the only source there was). A telegram app that does not answer is
    then «something waits», never left out because it is down (the second reader)."""
    return bool(relay) and (relay.get("source") or "account") == "account"


def bot_state(r=None):
    """The bot's reader's own JSON (relay/botsource.py), or None — it is written only where the group is heard through
    the office's bot."""
    try:
        raw, = (r or Redis()).cmds(("GET", BOT_KEY))
    except (OSError, ConnectionError, ValueError):
        return None
    return grade.load(raw)


def reports_state(r=None):
    """What each scheduled report did last ({id: {day, at, result}}) and the office's clock its hours are read in
    (`zone`) — the relay's scheduler writes it (relay/reports.py); None before it ever did."""
    try:
        raw, = (r or Redis()).cmds(("GET", REPORTS_KEY))
        doc = json.loads(raw) if raw else None
    except (OSError, ConnectionError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def status(r=None, acc=None, ask_account=True) -> dict:
    relay, err = relay_status(r)
    st = load_settings()
    # heard through the bot (the office chose it, or the relay says so): the bot is graded, the account is not — an
    # office's telegram app being down is then nobody's business here
    by_bot = st["group"].get("source") == "bot" or (relay or {}).get("source") == "bot"
    bot = bot_state(r) if by_bot else None
    if by_bot:
        acc = None
    elif ask_account and acc is None:
        acc = account()
    code, title, lines, facts = grade.grade(relay, acc, time.time(),
                                            account_known=not by_bot and (acc is not None or account_matters(relay)),
                                            bot=bot, bot_matters=by_bot, mode=st["azaria"].get("mode") or "all")
    # `lines_he`: the same lines in the screen's words (msg 2253); `lines` stay the CLI's
    return {"grade": ["ok", "waits", "down"][code], "code": code, "title": title, "lines": lines,
            "lines_he": facts.get("he") or [], "problems": facts["problems"], "relay": relay, "redis": err or "ok", "group": group_of(st, relay),
            "settings": st, "bot": bot, "reports": reports_state(r),
            # the switches are SAVED here and read by the relay once it is this app's own service (azg-301)
            "enforced": bool((relay or {}).get("settings_from") == APP)}


def feed(n=40, r=None) -> list:
    """The group's last N messages as the relay remembered them (desk.remember): number, who, when, words — read by
    keys, then only the last N fetched (the hash keeps up to 3000)."""
    r = r or Redis()
    relay, _ = relay_status(r)
    chat = group_of(load_settings(), relay)["chat_id"]
    if not chat:
        return []
    try:
        keys, answers = r.cmds(("HKEYS", MSGS % chat), ("HKEYS", ANSWERS))
        ids = sorted(int(k) for k in (keys or []) if str(k).isdigit())[-n:]
        rows, = r.cmds(("HMGET", MSGS % chat, *[str(i) for i in ids])) if ids else ([],)
    except (OSError, ConnectionError, ValueError):
        return []
    answered, by_bot = set(), set()
    for k in answers or []:                       # one field per answer: «<chat>:<msg>:<answer>» (desk._answer_map)
        parts = str(k).rsplit(":", 2)
        if len(parts) == 3 and parts[0] == chat:
            answered.add(parts[1])
            by_bot.add(parts[2])                  # the answer is the bot's own message: drawn on its side
    out = []
    title = group_of(load_settings(), relay)["title"]
    for mid, raw in zip(ids, rows or []):
        m = _json(raw, {})
        m = m if isinstance(m, dict) else {}
        sid = m.get("sender_id")
        if title and str(m.get("sender") or "") == title:
            sid = None                    # the group speaking as itself (an anonymous admin): never offered as a person
        out.append({"msg": mid, "sender": str(m.get("sender") or ""), "at": str(m.get("at") or ""),
                    "text": str(m.get("text") or "")[:600], "answered": str(mid) in answered, "bot": str(mid) in by_bot,
                    # the speaker's Telegram id (desk.remember, from 2026-11-25): «ניהול גישה» offers people by it
                    "sender_id": str(sid) if sid is not None and PERSON.fullmatch(str(sid)) else ""})
    return out


def desk_open(r=None) -> list:
    r = r or Redis()
    relay, _ = relay_status(r)
    chat = group_of(load_settings(), relay)["chat_id"]
    try:
        rows, = r.cmds(("HGETALL", REQUESTS))
    except (OSError, ConnectionError, ValueError):
        return []
    out = []
    for _, raw in _pairs(rows).items():
        rec = _json(raw, {})
        if not isinstance(rec, dict) or rec.get("state") not in ("received", "working"):
            continue
        if chat and chat_of(rec.get("chat_id")) not in ("", chat):
            continue                              # another group's request
        proms = rec.get("promises") if isinstance(rec.get("promises"), list) else []
        out.append({"msg": rec.get("message_id"), "state": rec.get("state"), "at": str(rec.get("at") or ""),
                    "items": [str(x) for x in (rec.get("items") or []) if x][:6],
                    "text": str(rec.get("text") or "")[:160],
                    "promise": str((proms[-1] if proms and isinstance(proms[-1], dict) else {}).get("what") or "")[:120]})
    out.sort(key=lambda x: x["at"])
    return out


def flow(n=20, r=None) -> list:
    try:
        rows, = (r or Redis()).cmds(("XREVRANGE", "dgo:flow:" + APP, "+", "-", "COUNT", str(n)))
    except (OSError, ConnectionError, ValueError):
        return []
    return [{"id": e[0], **_pairs(e[1])} for e in (rows or []) if isinstance(e, list) and len(e) == 2]


def count(v, default, top, what="הודעות") -> int:
    if v is None or v == "":
        return default
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError("כמה %s — מספר, לא %r" % (what, v))
    if n < 1:
        raise ValueError("כמה %s — לפחות 1" % what)
    return min(n, top)


# ── HTTP ───────────────────────────────────────────────────────────────────────────────────────────────────────
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


class Handler(BaseHTTPRequestHandler):
    server_version = "azaria-group"

    def log_message(self, fmt, *args):
        if not self.path.startswith("/healthz"):
            sys.stderr.write("[azaria-group] %s %s\n" % (self.command, self.path.split("?")[0]))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("content-length") or 0)
        except ValueError:
            raise ValueError("אורך הבקשה אינו מספר")
        if n < 0 or n > MAX_BODY:
            raise ValueError("גוף הבקשה גדול מדי או שלילי")
        doc = _json(self.rfile.read(n).decode("utf-8", "replace"), None) if n else {}
        if not isinstance(doc, dict):
            raise ValueError("גוף הבקשה הוא אובייקט JSON")
        return doc

    def _guard(self, fn):
        try:
            fn()
        except ValueError as e:
            self._send(400, {"ok": False, "detail": str(e)})
        except Exception as e:  # noqa: BLE001 — a request never ends without an answer; the cause goes to the log
            sys.stderr.write("[azaria-group] %s %s failed: %r\n" % (self.command, self.path.split("?")[0], e))
            self._send(500, {"ok": False, "detail": "השירות נכשל בבקשה הזו — הפרטים ביומן שלו"})

    def _static(self, name):
        full = os.path.join(STATIC, os.path.basename(name))
        if os.path.isfile(full):
            with open(full, "rb") as fh:
                return self._send(200, fh.read(), TYPES.get(os.path.splitext(full)[1], "application/octet-stream"))
        return self._send(404, {"ok": False, "detail": "אין קובץ כזה"})

    def do_GET(self):
        self._guard(self._get)

    def _get(self):
        u = urlparse(self.path)
        q = {k: v[-1] for k, v in parse_qs(u.query).items()}
        p = u.path.rstrip("/") or "/"               # «/api/status/» is «/api/status»
        if "/static/" in u.path:                     # also under a tab with a trailing slash (/reports/static/…)
            return self._static(u.path.rsplit("/static/", 1)[1])
        if p == "/healthz":
            return self._send(200, {"ok": True})
        if p == "/ops":
            return self._send(200, {"ops": OPS})
        if p == "/api/status":
            return self._send(200, status())
        if p == "/api/settings":
            return self._send(200, load_settings())
        if p == "/api/feed":
            return self._send(200, {"messages": feed(count(q.get("n"), 40, 200))})
        if p == "/api/desk":
            return self._send(200, {"open": desk_open()})
        seg = p.strip("/")
        if seg == "" or seg in TABS:                 # the screen: each tab is an address of its own (G83)
            with open(os.path.join(STATIC, "index.html"), "rb") as fh:
                return self._send(200, fh.read(), TYPES[".html"])
        return self._send(404, {"ok": False, "detail": "אין נתיב כזה"})

    def do_POST(self):
        self._guard(self._post)

    def _post(self):
        p = urlparse(self.path).path.rstrip("/")
        body = self._body()
        if p == "/api/settings":
            return self._send(200, save_settings(body))
        if p == "/settings":
            change = body.get("change")
            data = save_settings(change) if change is not None else load_settings()
            return self._send(200, {"ok": True, "op": "settings", "data": data})
        ops = {"/status": status, "/feed": lambda: feed(count(body.get("n"), 40, 200)), "/desk": desk_open,
               "/flow": lambda: flow(count(body.get("n"), 20, 200, "אירועים"))}
        if p in ops:
            return self._send(200, {"ok": True, "op": p[1:], "data": ops[p]()})
        return self._send(404, {"ok": False, "detail": "אין פעולה כזו"})


def main():
    port = int(os.getenv("PORT") or 8080)
    print("[azaria-group] serving on :%d (settings %s)" % (port, SETTINGS), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
