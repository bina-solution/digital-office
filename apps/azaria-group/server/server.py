#!/usr/bin/env python3
"""azaria-group — «עזריה בקבוצה»: the office's group, Azaria kept in it, who may speak, scheduled reports (DGO-2504).

ONE APP, THE SAME IN EVERY OFFICE. The owner, 2026-11-25: «a seperated dgo app called azaria-group it uses tg or
whatsapp selcted group and give 4 channles … unified all across all dgos». This service is three of the four: the API
(below), the screen (../static, served here), and the CLI's door (../cli.py is piped into this container by the hooks).
The fourth, the flow, is `dgo:flow:azaria-group` (flowpub, mounted from the platform).

WHAT IT KNOWS, AND FROM WHERE (nothing here is a second copy of another app's state):
- the office's CHOICES — the group, Azaria on/off and how he answers, access, reports — in its own store,
  /data/settings.json (data/azaria-group/state). The screen, the CLI and the API write that one file, through check():
  a value of the wrong kind, an unknown key or an unknown report is refused in Hebrew and nothing is saved.
- the group's LIVE STATE — the relay's own status JSON (`dgo:telegram:relay:status`, written by the relay, DGO-2501),
  the desk's records (`dgo:desk:requests`) and the group's remembered messages (`dgo:desk:msgs:<chat>`), read from
  the office's redis, never written here; and the account that hears the group, from the telegram app's own API.
- its grade — grade.py beside this file, the one grader of the channel (`./dgo azaria-group status` and
  `./dgo telegram channel status` both print it).

- the SETUP (DGO-2790): what a new office still lacks for Azaria to answer in its group through its own bot — the bot's
  token (the vault's `telegram_bot` rows, listed without their values), the bot in a group, the group chosen — and the
  one place the owner gives the token: POST /api/bot-token writes it straight into the vault and never answers it back.
- the LOOK (DGO-2823): the bot named «Azaria», Azaria's mark as its picture, the office's logo («זהות») — or the DGO mark
  while it has none (msg 5638) — as the group's —
  look.py beside this file, run by look_loop() every look.EVERY seconds and at once when the group or the bot changes.

Endpoints: GET /healthz · GET /api/status · GET|POST /api/settings · GET /api/feed?n=40 · GET /api/desk ·
POST /api/bot-token ({"token"}) · POST /api/test (the connection, checked; one message to the group) · POST /api/look
(the look, checked and set now) · POST /api/apply (the running Claude sessions asked to take the model and the effort set
here, DGO-3976: the relay does it, GET /api/status `apply` says what became of it) · GET /ops · POST /status|/settings|/feed|/desk|/flow ({"ok":true,"op":…,"data":…}) ·
GET / and /<tab> = the screen.
"""
import http.client
import datetime
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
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
IDLE_KEY = "dgo:azaria-group:relay:idle"  # why the relay does not run, in its own words (relay/run.py tell_idle)
#: the names that answer the group right now, as the relay's own «/» menu found them (route.menu: the door's catalog):
#: [{v: name, d: what it runs on}] — written by run.py's menu thread every 10 minutes, read by the screen's list
#: (msg 5050: «בחירה מתוך רשימה ולהופיע מה שמוגדר עכשיו», never a typed word)
MODELS_KEY = "dgo:azaria-group:model-choices"
LOOKING_FILE = os.path.join(DATA, "setup-looking")   # the setup card is on a screen (relay/run.py screen_looks)
#: the vault row the relay takes its bot from (relay/run.py TELEGRAM_BOT_LABEL's default, relay_group.bot_token)
BOT_PROTOCOL = "telegram_bot"
BOT_LABEL = "בוט טלגרם ראשי"
BOT_TOKEN = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,64}")    # what @BotFather hands out (botsource.TOKEN_RE's shape)
REQUESTS = "dgo:desk:requests"
ANSWERS = "dgo:desk:answers"
MSGS = "dgo:desk:msgs:%s"
APP = "azaria-group"
TABS = ("feed", "azaria", "access", "reports", "setup")
OPS = ["status", "settings", "feed", "desk", "flow"]
MAX_BODY = 65536
#: the paths that change something of the group («/settings» only when it carries a change)
WRITES = ("/api/bot-token", "/api/test", "/api/apply", "/api/look", "/api/settings")

sys.path.insert(0, HERE)
import grade  # noqa: E402  (the channel's one grader)
import look  # noqa: E402  (the bot's name and picture, the group's picture)
import peers  # noqa: E402  (who writes to this service: DGO-4354)
STRANGER = {"ok": False, "detail": "שינוי בקבוצה נעשה מהמסך של היישום, מעזריה או משורת הפקודה של הלשכה"}
import release  # noqa: E402  (the office's language, and what the Updates app offers: DGO-4559)

sys.path.insert(0, "/opt/dgo")
try:
    import flowpub  # noqa: E402
except ImportError:                    # a test, or an office that did not mount it: events are not published
    flowpub = None
sys.path.append(os.path.join(os.path.dirname(HERE), "relay"))     # last: nothing of the relay's shadows this server
try:
    import dropped  # noqa: E402       # the providers that refused the office (relay/dropped.py, DGO-3119)
except ImportError:
    dropped = None
try:
    import desk  # noqa: E402          # the desk's one rule «nobody carries it» (relay/desk.py, DGO-3646)
except ImportError:
    desk = None
import efforts  # noqa: E402           # the thinking levels and their words (relay/efforts.py)
import updates  # noqa: E402           # the items' events in the group: its defaults and kinds (relay/updates.py)

#: The office's choices, as a new office starts (nothing of one company here: the group is chosen on the screen).
DEFAULTS = {
    "provider": "telegram",
    # source: how the group is heard — «account» (the owner's Telegram account, the telegram app's stream) or «bot» (the
    # office's own bot, polled by the relay service: relay/botsource.py, azg-201)
    "group": {"title": "", "chat_id": "", "source": "account"},
    # lanes: the desk's parallel workers (relay/lanes.py, DGO-2620) — HOW MANY, not which model: four, msg 1975. A lane
    # that names no model starts on the provider's own default, so the desk outlives a change of provider (msg 3429)
    # model: who answers the group — THE ONE SETTING (DGO-3338, context/dgo/azaria.md §4.4): «הגדר מודל <שם>» and «/model»
    # in the group, this screen and the CLI all write it; "" is nothing chosen (the newest Opus, relay/route.py
    # DEFAULT_MODEL). The door the group's own session runs through is derived from it (route.door_of), never chosen
    # effort: the thinking level EVERY new session of the DGO starts on when its caller names none (DGO-3976) — «הגדר
    # מאמץ <רמה>» in the group, this screen and the CLI write it, the Claude app's door reads it; "" is Extra (xhigh)
    "azaria": {"on": True, "mode": "all", "model": "", "effort": "", "desk": True, "renew": True, "lanes": 4},
    "access": {"door_requests": True, "only_approved": False, "people": []},
    # every: the report's cadence in days — 1 is every day, 14 once in two weeks, counted from the day it last went out
    # (relay/reports.py, due; the owner, msg 4628 — DGO-3298)
    "reports": [
        {"id": "door-daily", "on": False, "at": "08:00", "every": 1},
        {"id": "board-news", "on": False, "at": "20:00", "every": 1},
        {"id": "herd", "on": False, "at": "09:30", "every": 1},
        {"id": "desk", "on": False, "at": "18:00", "every": 1},
        {"id": "work", "on": False, "at": "09:00", "every": 1},
        {"id": "search", "on": False, "at": "07:00", "every": 1},
        # the end-of-Shabbat report (DGO-2960): its hour is the Shabbat's own end — «at» is only the earliest hour it
        # may go out at, so 00:00 means «the moment havdalah is over» (relay/reports.py, due). Once a week by its own
        # clock, so it has no «every»
        {"id": "shabbat", "on": False, "at": "00:00"},
    ],
    "rules": {"errors": True, "links": True, "warnings": False},
    # updates: every item event in short lines, at most one message in `window` minutes, a switch per kind (DGO-3317,
    # msg 4661 — the relay's updates.py, its one source)
    "updates": json.loads(json.dumps(updates.DEFAULT)),
    # search: the phrases whose place on Google the «search» report follows, and the office's own sites (DGO-1765)
    "search": {"phrases": [], "sites": []},
    # look: the bot's name, the DGO mark as its picture, the office's logo as the group's — kept so (look.py, DGO-2823)
    "look": dict(look.DEFAULT),
}
REPORT_IDS = tuple(r["id"] for r in DEFAULTS["reports"])
#: the providers a relay exists for (relay/run.py why_idle, azg-204): only these can be chosen — any other stops the relay
RELAYS = ("telegram",)
CHAT_ID = re.compile(r"-?\d{1,20}")
PERSON = re.compile(r"[0-9]{3,20}")       # a Telegram user id (ASCII digits: «٥٠٠١» would match no one, ever)
MAX_LANES = 6                    # relay/lanes.py MAX_LANES: the ceiling of the desk's workers
HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
MAX_EVERY = 365                  # a report's cadence, in days: at most once a year
#: a model's name as he gives it: short («opus», «ds»), full («claude/claude-opus-5-5», «deepseek-official/deepseek-v4-pro»,
#: «dgo-ollama-local/qwen3:1.7b»), or «off» (Azaria herself). Whether the door has it is the door's answer at each
#: message (relay/route.py resolve), never a list here: a list is what kept the desk on one provider (msg 3429)
MODEL_NAME = re.compile(r"[a-z0-9][a-z0-9_.:+/-]{0,95}")
#: `azaria.door` is gone (DGO-3338): the door is derived from the model, so a door chosen beside it could only disagree
#: with it — tonight's three failures came from that (§3.3). Its writers are told where the choice lives now.
DOOR_GONE = ("עזריה בקבוצה · door: הבחירה הזו הוסרה — מי שעונה נקבע לפי המודל, והדלת נגזרת ממנו. לבחירה: "
             "«הגדר מודל <שם>» בקבוצה (או ‎/model <name>‎), כאן azaria.model=<name>")


def every_of(v):
    """A report's «every» → whole days 1…MAX_EVERY, or None (a bool is not a number: True would read as 1)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= MAX_EVERY else None


#: what each leaf may hold — anything else is refused, never stored (the second reader: `group=-100…` stored a string
#: where a section belongs, and every read of the status died on it until the file was edited by hand)
LEAVES = {
    "group": {"title": str, "chat_id": "chat_id", "source": ("account", "bot")},
    "azaria": {"on": bool, "mode": ("all", "addressed"), "model": "model", "effort": "effort", "desk": bool, "renew": bool,
               "lanes": "lanes", "providers": "providers"},
    "access": {"door_requests": bool, "only_approved": bool, "people": "people"},
    "rules": {"errors": bool, "links": bool, "warnings": bool},
    "updates": {"on": bool, "window": "window", "photos": bool, "kinds": "kinds"},
    "search": {"phrases": "phrases", "sites": "sites"},
    "look": {"on": bool, "name": "botname", "bot_photo": bool, "group_photo": bool},
}
SAID = {"group": "הקבוצה", "azaria": "עזריה בקבוצה", "access": "ניהול הגישה", "rules": "ההתראות",
        "updates": "עדכוני משימות", "search": "מעקב חיפוש", "look": "מראה הקבוצה"}
#: a site the search report looks for: a domain as Google shows it — «digital-office.co.il», never an address
DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
SUFFIXES = ("co", "com", "org", "net", "ac", "gov", "muni", "k12", "idf", "edu")
_lock = threading.Lock()
_look_lock = threading.Lock()          # one look at a time: the loop's and POST /api/look's
_look_wake = threading.Event()         # the group or the bot changed: the loop looks now, not at its next turn
LOOK_FIRST = 45                        # after a start the loop waits for the vault and the relay first (seconds)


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
                        if LEAVES[sec][k] == "kinds":       # a kind the file does not name keeps its default
                            out[sec][k].update(_leaf(sec, k, v))
                        else:
                            out[sec][k] = _leaf(sec, k, v)
                    except ValueError:
                        pass
    old = doc.get("azaria") if isinstance(doc.get("azaria"), dict) else {}
    if "model" not in old and old.get("door") == "ds":
        # a file from before the one setting (DGO-3338): «ds» with no model sent his plain messages to the answerer on
        # Azaria's own harness — «off» says exactly that; «claude» was the newest Opus, the "" it reads as anyway
        out["azaria"]["model"] = "off"
    by = {r["id"]: r for r in out["reports"]}
    for r in doc.get("reports") or []:
        if isinstance(r, dict) and r.get("id") in by:
            if isinstance(r.get("on"), bool):
                by[r["id"]]["on"] = r["on"]
            if isinstance(r.get("at"), str) and HHMM.fullmatch(r["at"]):
                by[r["id"]]["at"] = r["at"]
            if "every" in by[r["id"]] and every_of(r.get("every")):
                by[r["id"]]["every"] = r["every"]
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
    if kind == "botname":
        # the bot's name as everyone sees it — Telegram takes 0–64 characters; "" leaves the name as it is (DGO-2823)
        if not isinstance(v, str) or len(v.strip()) > 64:
            raise ValueError("%s: שם הבוט, עד 64 תווים" % where)
        return v.strip()
    if kind == "chat_id":
        c = chat_of(v)
        if v not in ("", None) and not c:
            raise ValueError("%s: מזהה קבוצה הוא מספר, כמו ‎-1001234567890" % where)
        return c
    if kind == "lanes":
        # HOW MANY lanes (a count), or one model per lane when one is chosen for it (relay/lanes.py); «3» and
        # «opus,sonnet» from the CLI are the same two shapes; [] or 0 = none. A model is any name the door lists —
        # never a fixed list of families: that list is what kept the desk on one provider (msg 3429)
        if isinstance(v, bool):
            raise ValueError("%s: מספר מסלולים, כמו 4" % where)
        if isinstance(v, int):
            if 0 <= v <= MAX_LANES:
                return v
            raise ValueError("%s: עד %d מסלולים" % (where, MAX_LANES))
        words = v.replace(" ", ",").split(",") if isinstance(v, str) else v
        if not (isinstance(words, list) and all(isinstance(w, str) for w in words)):
            raise ValueError("%s: מספר מסלולים (4) או רשימת מודלים, כמו deepseek-chat,opus" % where)
        # «6» typed at the CLI is a COUNT, not the name of a model called «6» (measured 2026-12-07: `dgo azaria-group
        # set azaria.lanes=6` stored ["6"], lanes.plan() read it as ONE lane whose model is «6» and the door refused
        # it — the desk ran on no lanes at all. A lone digit string is the count, exactly as the docstring says.
        if len(words) == 1 and isinstance(words[0], str) and words[0].strip().isdigit():
            n = int(words[0].strip())
            if 0 <= n <= MAX_LANES:
                return n
            raise ValueError("%s: עד %d מסלולים" % (where, MAX_LANES))
        out = [" ".join(w.split())[:64] for w in words if w.strip()]
        if len(out) > MAX_LANES:
            raise ValueError("%s: עד %d מסלולים" % (where, MAX_LANES))
        return out
    if kind == "window":
        # at most one message in this many minutes (relay/updates.py); «5» from the CLI is the number
        n = int(v.strip()) if isinstance(v, str) and v.strip().isascii() and v.strip().isdigit() else v
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= updates.MAX_WINDOW:
            raise ValueError("%s: מספר דקות שלם, 1 עד %d" % (where, updates.MAX_WINDOW))
        return n
    if kind == "kinds":
        # a switch per kind of event: {created, status, comment, files, edits} → true / false; the ones not named stay
        if not isinstance(v, dict) or not v:
            raise ValueError("%s: סוגי אירועים, כמו updates.kinds.comment=false" % where)
        bad = [k for k in v if k not in updates.KIND_IDS]
        if bad:
            raise ValueError("%s: אין סוג בשם %s — יש: %s" % (where, bad[0], ", ".join(updates.KIND_IDS)))
        if not all(isinstance(x, bool) for x in v.values()):
            raise ValueError("%s: כל סוג הוא כן או לא (true / false)" % where)
        return dict(v)
    if kind == "providers":
        # DGO-3908: {model word: provider id} — the provider a model's name goes to when none is said; "" takes one
        # away (the model's own default again). Merged into what is kept (save_settings), never replacing it.
        if not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()):
            raise ValueError("%s: מודל וספק, כמו azaria.providers.opus=claude-desktop" % where)
        out = {k.strip().lower(): x.strip().lower() for k, x in v.items() if k.strip()}
        bad = [k for k, x in out.items() if "/" in k + x or not MODEL_NAME.fullmatch(k)
               or (x and not MODEL_NAME.fullmatch(x))]                 # a provider is one id, never «a/b»
        if bad:
            raise ValueError("%s: «%s» — שם מודל וספק באנגלית, כמו opus=claude-platform" % (where, bad[0][:40]))
        return out
    if kind == "model":
        m = v.strip().lower() if isinstance(v, str) else None
        m = "off" if m in ("azaria", "עזריה") else m          # Azaria herself, by her name: the answerer
        if m is None or (m and not MODEL_NAME.fullmatch(m)):
            raise ValueError("%s: שם של מודל באנגלית, כמו opus, ds או deepseek-official/deepseek-v4-pro (off — עזריה "
                             "עצמה; ריק — אופוס, ברירת המחדל)" % where)
        return m
    if kind == "effort":
        e = efforts.setting(v)
        if e is None:
            raise ValueError("%s: רמת מאמץ — low, medium, high, xhigh (Extra) או max; ריק — Extra, ברירת המחדל" % where)
        return e
    if kind == "people":
        # a person is their Telegram id — what a command is allowed by, never a name anyone can take — and a name to
        # read it by: «123456789 משה» (azg-401)
        if not (isinstance(v, list) and all(isinstance(p, str) for p in v)):
            raise ValueError("%s: רשימה של אנשים, כמו ‎123456789 משה" % where)
        out = [" ".join(p.split())[:100] for p in v if p.strip()]     # a long name is cut, never the reason a save fails
        bad = [p for p in out if not PERSON.fullmatch(p.split()[0])]
        if bad:
            raise ValueError(release.said("%s: כל איש מתחיל במזהה הטלגרם שלו (מספר), למשל ‎123456789 משה — לא «%s»" % (where, bad[0][:40]),
                                          "each person starts with their Telegram id (a number), like 123456789 Moshe — not “%s”" % bad[0][:40]))
        return out
    if kind == "phrases":
        # what people type into Google, at most eight; «א|ב» from the CLI is the same list; [] = none
        words = v.split("|") if isinstance(v, str) else v
        if not (isinstance(words, list) and all(isinstance(w, str) for w in words)):
            raise ValueError("%s: רשימת ביטויים, כמו פתרונות תוכנה לעסקים|הלשכה הדיגיטלית" % where)
        out = [" ".join(w.split()) for w in words if w.strip()]
        if len(out) > 8 or any(len(w) > 80 for w in out):
            raise ValueError(release.said("%s: עד שמונה ביטויים, כל אחד עד 80 תווים" % where,
                                          "up to eight phrases, each up to 80 characters"))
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
            raise ValueError(release.said("%s: עד שמונה אתרים, כל אחד שם מתחם כמו digital-office.co.il — לא «%s»"
                                          % (where, (bad or out)[0][:40]),
                                          "up to eight sites, each a domain name like example.com — not “%s”" % (bad or out)[0][:40]))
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
            if v not in RELAYS:
                # one tap on the screen's «וואטסאפ» stopped the relay without a word: 2026-12-02 22:51–23:58 nobody
                # heard the group for 67 minutes and ten of the owner's messages waited (DGO-2805)
                raise ValueError(release.said("לוואטסאפ עוד אין ממסר בלשכה — הבחירה הייתה משתיקה את הקבוצה. הספק נשאר כמו שהוא",
                                              "WhatsApp has no relay in the DGO yet — choosing it would silence the group. The provider stays as it is"))
            out[k] = v
        elif k in LEAVES:
            if not isinstance(v, dict) or not v:
                raise ValueError("%s: הגדרה של חלק, כמו %s.%s=…" % (SAID[k], k, next(iter(LEAVES[k]))))
            if k == "azaria" and "door" in v:
                raise ValueError(DOOR_GONE)
            unknown = [x for x in v if x not in LEAVES[k]]
            if unknown:
                raise ValueError("%s: אין הגדרה בשם %s" % (SAID[k], ", ".join(map(str, unknown))))
            out[k] = {x: _leaf(k, x, y) for x, y in v.items()}
        elif k == "reports":
            if not isinstance(v, list) or not v:
                raise ValueError("דוחות: רשימה של {id, on, at, every}")
            reps = []
            for r in v:
                if not isinstance(r, dict) or r.get("id") not in REPORT_IDS:
                    raise ValueError("אין דוח בשם %r — יש: %s" % ((r or {}).get("id") if isinstance(r, dict) else r,
                                                                  ", ".join(REPORT_IDS)))
                extra = [x for x in r if x not in ("id", "on", "at", "every")]
                if extra:
                    raise ValueError("דוח %s: אין לו הגדרה בשם %s" % (r["id"], ", ".join(extra)))
                if "on" in r and not isinstance(r["on"], bool):
                    raise ValueError("דוח %s: on הוא true או false" % r["id"])
                if "at" in r and not (isinstance(r["at"], str) and HHMM.fullmatch(r["at"])):
                    raise ValueError("דוח %s: שעה נכתבת HH:MM" % r["id"])
                if "every" in r:
                    if r["id"] == "shabbat":
                        raise ValueError("סיכום השבת יוצא פעם בשבוע, עם צאת השבת — אין לו «כל כמה ימים»")
                    if not every_of(r["every"]):
                        raise ValueError("דוח %s: every הוא מספר ימים שלם, 1 עד %d" % (r["id"], MAX_EVERY))
                reps.append(dict(r))
            out[k] = reps
        else:
            raise ValueError("אין הגדרה בשם %s" % k)
    return out


def _unmoved() -> dict:
    """What this file still holds for the Updates app (DGO-4559): `release`, the old «לעדכן בלי לשאול», until handover()
    gave it over — a save of anything else in the meantime keeps it."""
    old = (_json(_read(SETTINGS), {}) or {})
    return {"release": old["release"]} if isinstance(old, dict) and isinstance(old.get("release"), dict) else {}


def handover() -> bool:
    """`release` out of this file, its one value given to Updates first. → nothing is left to give; False: Updates did
    not answer, so it stays here and is given again."""
    with _lock:
        old = _unmoved().get("release")
    if old is None:
        return True
    if not release.handover(old.get("auto")):
        return False
    with _lock:
        doc = _json(_read(SETTINGS), {})
        doc.pop("release", None)
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, SETTINGS)
    return True


def handover_loop():
    while True:
        try:
            if handover():
                return
        except Exception as e:  # noqa: BLE001 — a disk that refused: said, and tried again
            print("[azaria-group] the update settings were not handed over: %s" % e, flush=True)
        time.sleep(60)


def save_settings(change) -> dict:
    change = check(change)
    with _lock:
        cur = load_settings()
        for k, v in change.items():
            if k in LEAVES:
                kinds = v.pop("kinds", None) if k == "updates" else None
                provs = v.pop("providers", None) if k == "azaria" else None
                cur[k].update(v)
                if provs is not None:         # DGO-3908: one model's provider set or taken away, the others stay
                    kept = cur[k].setdefault("providers", {})
                    for m, p in provs.items():
                        if p:
                            kept[m] = p
                        else:
                            kept.pop(m, None)
                if kinds:                     # one kind switched: the others stay as they were
                    cur[k]["kinds"].update(kinds)
            elif k == "reports":
                by = {r["id"]: r for r in cur["reports"]}
                for r in v:
                    by[r["id"]].update({x: r[x] for x in ("on", "at", "every") if x in r})
            else:
                cur[k] = v
        # heard through the bot nobody's message is the owner's own (`out`): «only approved» with nobody approved would
        # keep EVERYONE from Azaria, the owner too — refused with what to do, never saved (the second reader)
        if cur["group"].get("source") == "bot" and cur["access"].get("only_approved") \
                and not people_ids(cur["access"]):
            raise ValueError(release.said(
                "ניהול הגישה: בלשכה שנשמעת דרך הבוט «רק אנשים מאושרים» בלי אף איש ברשימה ישאיר את כולם "
                "בחוץ, גם את הבעלים — הוסיפו קודם אנשים («דיברו בקבוצה לאחרונה» → «הוסף»)",
                "In a DGO heard through the bot, “Only approved people” with nobody on the list would keep everyone out, the "
                "owner too — add people first (“Spoke in the group recently” → “Add”)"))
        os.makedirs(DATA, exist_ok=True)
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(dict(cur, **_unmoved()), fh, ensure_ascii=False, indent=1)
        os.replace(tmp, SETTINGS)
    if flowpub:
        flowpub.emit(APP, "settings.changed", "הגדרות הקבוצה השתנו: " + ", ".join(sorted(change)),
                     data={"keys": sorted(change)})
    if {"group", "look"} & set(change):        # a group chosen, or the look's own choices: the look follows at once
        _look_wake.set()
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


def updates_state(r=None):
    """What the next item-updates message holds and what the last one did ({next, last, examples, zone}) — the relay's
    poster writes it (relay/updates.py); None before it ever did."""
    try:
        raw, = (r or Redis()).cmds(("GET", updates.STATE_KEY))
        doc = json.loads(raw) if raw else None
    except (OSError, ConnectionError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def models_state(r=None):
    """The names the group can answer on now, as the relay's last «/» menu found them ([{v, d}], relay/run.py
    publish_choices) — [] before the relay wrote them (the screen still shows the one value set now)."""
    try:
        raw, = (r or Redis()).cmds(("GET", MODELS_KEY))
        rows = json.loads(raw) if raw else []
    except (OSError, ConnectionError, ValueError):
        return []
    out = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and isinstance(row.get("v"), str) and row["v"]:
            out.append({"v": row["v"], "d": str(row.get("d") or "")[:160]})
    return out


def ask_apply(r=None) -> dict:
    """«החל על כולן» / `dgo azaria-group apply` (DGO-3976): the running sessions of the Claude app asked to take the model
    and the effort set here (efforts.APPLY_KEY). The relay does it within seconds (run.py) and says what became of it."""
    ask, put = efforts.ask(time.time())
    try:
        (r or Redis()).cmds(*put)
    except (OSError, ConnectionError, ValueError):
        raise ValueError(release.said("הבקשה לא נשמרה: מאגר הלשכה לא ענה. לנסות שוב בעוד דקה",
                                      "The request was not saved: the DGO's store did not answer. Try again in a minute"))
    return {"ok": True, "ask": ask}


# what apply_state reads: the last ask in line, and the last result
APPLY_READS = (("LINDEX", efforts.APPLY_KEY, "-1"), ("GET", efforts.APPLIED_KEY))


def apply_state(r=None) -> dict:
    """What the screen says of it: {asked: the last ask in line, {id, at} | None once all were done, last: the last result |
    None}."""
    try:
        ask, last = (r or Redis()).cmds(*APPLY_READS)
    except (OSError, ConnectionError, ValueError):
        return {"asked": None, "last": None}
    ask, last = _json(ask or "", None), _json(last or "", None)
    return {"asked": ask if isinstance(ask, dict) else None, "last": last if isinstance(last, dict) else None}


class Batch:
    """The keys status() reads, in ONE round trip, then answered from memory to each reader that asks (relay_status,
    relay_idle, bot_state, reports_state): the screen asks every 10 s while the setup card is open, and each Redis()
    call is a connection and a name lookup of its own (measured on a client's host: a lookup that fails takes 4 s).
    A key is read with GET; a reader that asks another way (apply_state's LINDEX) is named by its whole command."""

    def __init__(self, r, keys):
        self.r = r or Redis()
        asks = [k if isinstance(k, tuple) else ("GET", k) for k in keys]
        try:
            self.got = dict(zip(asks, self.r.cmds(*asks)))
        except (OSError, ConnectionError, ValueError):
            self.got = None

    def cmds(self, *commands):
        if self.got is None:
            raise ConnectionError("redis did not answer")
        if all(c in self.got for c in commands):
            return [self.got[c] for c in commands]
        return self.r.cmds(*commands)


def looking() -> None:
    """The setup card is on a screen now (GET /api/status drew it): the relay looks at the bot only then (relay/run.py
    screen_looks) — a file in the app's own store, which both services mount, touched at each draw."""
    try:
        with open(LOOKING_FILE, "w", encoding="utf-8") as fh:
            fh.write(str(int(time.time())))
    except OSError:
        pass


def relay_idle(r=None, relay=None):
    """The relay's own word on why it does not run ({at, why, he, token_env}, relay/run.py tell_idle) — None when it
    runs: it removes the word as it starts, the word expires once the service stops, and a status written after the
    word is a relay that ran since."""
    try:
        raw, = (r or Redis()).cmds(("GET", IDLE_KEY))
    except (OSError, ConnectionError, ValueError):
        return None
    idle = grade.load(raw)
    if idle and relay and grade.parse(relay.get("at")) > grade.parse(idle.get("at")):
        return None
    return idle


# ── the setup: the office's own bot, in its group, the group chosen (DGO-2790) ─────────────────────────────────
class Unavailable(Exception):
    """Another app did not answer (the vault, Telegram): said in Hebrew, 503 — the owner tries again; nothing saved."""


def vault(method, path, body=None, timeout=15):
    """One call to the office's vault («סודות», the connections app), direct in the office's network — never a value in
    what is raised (the vault's own refusal names no value)."""
    url = (os.getenv("CONNECTIONS_URL") or "http://connections:8990").rstrip("/") + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"content-type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = _json(resp.read().decode("utf-8", "replace"), {})
    except urllib.error.HTTPError as e:
        said = _json(e.read().decode("utf-8", "replace"), {})
        said = str(said.get("error") or "")[:160] if isinstance(said, dict) else ""
        raise Unavailable(release.said("«סודות» %s (HTTP %s%s)" % ("לא שמר" if method != "GET" else "לא מסר את השורה", e.code,
                                                                   ": " + said if said else ""),
                                       "Secrets %s (HTTP %s)" % ("did not save it" if method != "GET" else "did not hand over the row", e.code)))
    except (OSError, ValueError, http.client.HTTPException) as e:
        sys.stderr.write("[azaria-group] the vault did not answer %s %s: %r\n" % (method, path.split("?")[0], e))
        raise Unavailable(release.said("«סודות» לא ענה — נסו שוב בעוד רגע", "Secrets did not answer — try again in a moment"))
    return doc if isinstance(doc, dict) else {}


def bot_rows() -> list:
    """The vault's bot rows — id, label, @name — never a value (its list never carries one)."""
    rows = vault("GET", "/api/instances?protocol=" + BOT_PROTOCOL).get("instances")
    return [x for x in rows or [] if isinstance(x, dict) and x.get("protocol") == BOT_PROTOCOL]


def bot_row(rows):
    """The row the relay takes (relay_group.bot_token): the one named BOT_LABEL, else the only one."""
    rows = rows or []
    return next((x for x in rows if (x.get("label") or "").strip() == BOT_LABEL), None) or \
        (rows[0] if len(rows) == 1 else None)


def connected(acc) -> bool:
    acc = acc if isinstance(acc, dict) else {}
    acc = acc.get("data") if isinstance(acc.get("data"), dict) else acc
    return bool(acc.get("connected"))


def idle_now(idle, st):
    """The relay's word as it stands now: a «no group» word written before the group was chosen is the relay about to
    start with it (its next pass, ≤ 20 s) — said as that, never «עוד לא נבחרה קבוצה» under the group's own name (the
    owner's screen, msg 2959)."""
    if idle and chat_of(st["group"].get("chat_id")) and str(idle.get("why") or "").startswith("no group is chosen"):
        return dict(idle, why="starting: a group was just chosen", he="הקבוצה נבחרה — המאזין מתחיל להקשיב בה")
    return idle


def relay_listening(relay, idle, now=None) -> bool:
    """The relay hears the group now: it writes its status (at least once a minute, or said when it would next — the
    grader's rule) and says no reason to wait."""
    if idle or not isinstance(relay, dict):
        return False
    due = max(grade.parse(relay.get("at")) + 60, grade.parse(relay.get("next_write_by")))
    return (now or time.time()) - due <= grade.STALE_S


def setup_of(st, acc, bot, idle, rows, relay=None, now=None) -> dict:
    """The setup card's steps, each done or not, from what the office has NOW: 1 the bot's token (a vault row the relay
    takes, .env's variable, or a bot the reader already knows), 2 the bot in a group (the group chosen: it was not taken
    out; none chosen: the relay's look found a group), 3 the group chosen, 4 the relay listening in it. `needed` where
    the group is heard through the office's bot, or where no group is chosen yet and no account of the owner's is
    connected, and one of the first three is open — or the group is chosen and the relay is on its way to it
    (`connecting`, its own word why: the owner's screen said «לא עובד» in the seconds after his choice, msg 2959). An
    office whose group is heard through the owner's account never sees the card, also while its telegram app is away
    (the second reader: «צריך הגדרה» and a token field over an outage)."""
    bot = bot if isinstance(bot, dict) else {}
    row = bot_row(rows)
    chosen = chat_of(st["group"].get("chat_id"))
    chats = [{"id": chat_of(c.get("id")), "title": str(c.get("title") or "")[:120], "status": str(c.get("status") or "")}
             for c in bot.get("chats") or [] if isinstance(c, dict) and chat_of(c.get("id"))
             and c.get("status") not in ("left", "kicked")]
    name = str(bot.get("bot") or (row or {}).get("account_hint") or "").lstrip("@")
    err = str(bot.get("error") or "")
    token = (bool(row) or bool((idle or {}).get("token_env")) or bool(bot.get("bot"))) \
        and not any(s in err for s in ("holds no bot token", "does not know this bot's token"))
    in_group = str(bot.get("member") or "") not in ("left", "kicked") if chosen else bool(chats)
    listening = bool(chosen) and relay_listening(relay, idle, now)
    # only the relay on its way — a first session opening, a choice it has not taken yet: any other reason (another
    # provider, an unknown door, a door that never opens a session) is not «מתחבר…» for ever (the second reader)
    connecting = bool(chosen) and str((idle or {}).get("why") or "").startswith("starting")
    steps = {"token": token, "in_group": in_group, "group": bool(chosen), "listening": listening}
    setting_up = st["group"].get("source") == "bot" or not (chosen or connected(acc))
    return {"needed": setting_up and (not (token and in_group and chosen) or connecting), "steps": steps,
            "connecting": connecting, "waits_for": str(release.said((idle or {}).get("he"), (idle or {}).get("why")) or "") if connecting else "",
            "bot": name, "chats": chats, "chosen": chosen, "title": str(st["group"].get("title") or ""),
            "account": connected(acc), "label": BOT_LABEL, "error": release.said(grade.bot_error_he(err), grade.bot_error_en(err)) if err else ""}


def telegram(token, method, timeout=15) -> dict:
    """One Bot API call for the token's check — getMe, getWebhookInfo, never getUpdates (the relay is the bot's one
    reader). ValueError in Hebrew when Telegram refuses the token, Unavailable when it did not answer. The token is in
    the URL only: nothing raised or logged here carries it."""
    url = (os.getenv("TELEGRAM_API") or "https://api.telegram.org").rstrip("/") + "/bot%s/%s" % (token, method)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            doc = _json(resp.read().decode("utf-8", "replace"), {})
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):
            raise ValueError(release.said("טלגרם לא מכיר את הטוקן הזה — מעתיקים אותו שוב מ-@BotFather, כמו שהוא",
                                          "Telegram does not know this token — copy it again from @BotFather, exactly as it is"))
        raise Unavailable(release.said("טלגרם לא ענה כמו שצריך (HTTP %s) — הטוקן לא נשמר, נסו שוב בעוד רגע" % e.code,
                                       "Telegram did not answer properly (HTTP %s) — the token was not saved, try again in a moment" % e.code))
    except (OSError, ValueError, http.client.HTTPException) as e:
        sys.stderr.write("[azaria-group] Telegram did not answer %s: %s\n" % (method, type(e).__name__))
        raise Unavailable(release.said("טלגרם לא ענה — הטוקן לא נשמר, נסו שוב בעוד רגע",
                                       "Telegram did not answer — the token was not saved, try again in a moment"))
    if not (isinstance(doc, dict) and doc.get("ok")):
        raise ValueError(release.said("טלגרם סירב לטוקן הזה", "Telegram refused this token"))
    return doc.get("result") if isinstance(doc.get("result"), dict) else {}


def store_bot_token(token) -> dict:
    """The owner's bot token, from the setup card, straight into the vault as the row the relay takes (BOT_LABEL) —
    checked with Telegram first, never answered back, never logged. A bot that already answers elsewhere through a
    webhook is refused: Telegram hands a bot's messages to ONE reader. The same bot again replaces its token; another
    bot takes the row's place. Either way the label is left on ONE row — an older one is removed after the kept one is
    written, and a removal that fails is said, never «not saved» (the second reader: a retry kept two rows, and the
    relay may take either). With no group chosen and no account of the owner's connected, the group is then heard
    through this bot (`group.source` bot) — an office heard through the account is never moved by it."""
    tok = token.strip() if isinstance(token, str) else ""
    if not BOT_TOKEN.fullmatch(tok):
        raise ValueError(release.said("טוקן של בוט נראה כך: ‎123456789:AAE…‎ — מעתיקים אותו מ-@BotFather כמו שהוא",
                                      "A bot's token looks like 123456789:AAE… — copy it from @BotFather exactly as it is"))
    me = telegram(tok, "getMe")
    name = str(me.get("username") or "")
    if not me.get("is_bot") or not name:
        raise ValueError(release.said("זה לא טוקן של בוט", "This is not a bot's token"))
    if telegram(tok, "getWebhookInfo").get("url"):
        raise ValueError(release.said("הבוט ‎@%s‎ כבר מחובר למקום אחר (webhook), וטלגרם מוסר הודעות של בוט לקורא אחד בלבד — צרו "
                                      "ב-@BotFather בוט חדש ללשכה הזו" % name,
                                      "The bot @%s is already connected elsewhere (webhook), and Telegram hands a bot's messages to "
                                      "one reader only — create a new bot in @BotFather for this DGO" % name))
    secret = {"token": tok, "username": name}
    mine = [x for x in bot_rows() if (x.get("label") or "").strip() == BOT_LABEL]
    same = [x for x in mine if str(x.get("account_hint") or "").lstrip("@").casefold() == name.casefold()]
    if same:
        kept = same[0]["id"]
        vault("PUT", "/api/instances/%s/secret" % kept, {"secret": secret, "replace": True})
    else:
        kept = vault("POST", "/api/instances", {"protocol": BOT_PROTOCOL, "label": BOT_LABEL,
                                                "account_hint": "@" + name, "secret": secret}).get("id")
    notes = []
    for old in [x for x in mine if x.get("id") != kept]:     # one row under the name the relay reads
        try:
            vault("DELETE", "/api/instances/%s" % old["id"])
        except Unavailable:
            notes.append(release.said("שורה ישנה בשם «%s» נשארה ב«סודות» — מוחקים אותה שם" % BOT_LABEL,
                                      "An old row named “%s” stayed in Secrets — delete it there" % BOT_LABEL))
    st = load_settings()
    source = st["group"].get("source")
    if source != "bot" and not chat_of(st["group"].get("chat_id")) and not connected(account()):
        try:
            source = save_settings({"group": {"source": "bot"}})["group"]["source"]
        except ValueError as e:
            notes.append(str(e))
    note = " · ".join(notes)
    if flowpub:
        flowpub.emit(APP, "bot.token.stored", "הטוקן של הבוט ‎@%s‎ נשמר ב«סודות»" % name,
                     data={"bot": name, "label": BOT_LABEL, "replaced": bool(mine)})
    sys.stderr.write("[azaria-group] the bot's token is in the vault: @%s (%s)\n" % (name, "replaced" if mine else "new"))
    _look_wake.set()                          # a new bot is named and pictured as every office's is (look.py)
    return {"ok": True, "bot": name, "label": BOT_LABEL, "replaced": bool(mine), "source": source, "note": note}


#: Telegram's refusals as the owner reads them (its own English is the log's)
TG_SAID = (("chat not found", "טלגרם לא מוצא את הקבוצה — הבוט לא בה, או שהיא קיבלה מזהה חדש",
            "Telegram does not find the group — the bot is not in it, or it was given a new ID"),
           ("bot was kicked", "הבוט הוצא מהקבוצה — מוסיפים אותו שוב", "The bot was removed from the group — add it again"),
           ("not enough rights", "לבוט אין הרשאה לכתוב בקבוצה — מנהל הקבוצה נותן לו אותה",
            "The bot may not write in the group — an administrator of the group allows it"),
           ("have no rights", "לבוט אין הרשאה לכתוב בקבוצה — מנהל הקבוצה נותן לו אותה",
            "The bot may not write in the group — an administrator of the group allows it"),
           ("not a member", "הבוט לא חבר בקבוצה — מוסיפים אותו", "The bot is not a member of the group — add it"),
           ("unauthorized", "טלגרם לא מכיר את הטוקן — צריך את הטוקן הנוכחי מ-@BotFather",
            "Telegram does not know the token — it needs the current one from @BotFather"))
#: Azaria is masculine in Hebrew, always (the owner, msg 1865: «עזריה זה זכר אמרתי מליון פעם»; relay/DESK.md)
TEST_TEXT = "✓ בדיקה מהלשכה: עזריה מחובר לקבוצה הזו.\nכותבים כאן «עזריה, …» — והוא עונה."
TEST_TEXT_EN = "✓ A test from your DGO: Azaria is connected to this group.\nWrite “Azaria, …” here to get an answer."


def tg_try(token, method, params=None, timeout=15):
    """One Bot API call for «בדוק את החיבור» → (its result, "") or (None, why in the owner's words) — never raised, never
    a getUpdates (the relay is the bot's one reader), and the token only in the URL: nothing said or logged carries it."""
    url = (os.getenv("TELEGRAM_API") or "https://api.telegram.org").rstrip("/") + "/bot%s/%s" % (token, method)
    data = json.dumps(params).encode("utf-8") if params is not None else None
    try:
        # built INSIDE the try: an address Request() refuses raises with the URL — the token — in its words (the second
        # reader: TELEGRAM_API without a scheme put it into a 400's detail)
        req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                     headers={"content-type": "application/json"} if data is not None else {})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = _json(resp.read().decode("utf-8", "replace"), {})
    except urllib.error.HTTPError as e:
        doc = _json(e.read().decode("utf-8", "replace"), {})
    except (OSError, ValueError, http.client.HTTPException) as e:
        sys.stderr.write("[azaria-group] Telegram did not answer %s: %s\n" % (method, type(e).__name__))
        return None, release.said("טלגרם לא ענה — נסו שוב בעוד רגע", "Telegram did not answer — try again in a moment")
    if isinstance(doc, dict) and doc.get("ok"):
        return doc.get("result"), ""
    said = str(doc.get("description") or "") if isinstance(doc, dict) else ""
    sys.stderr.write("[azaria-group] Telegram refused %s: %s\n" % (method, said[:200]))
    return None, next((release.said(he, en) for k, he, en in TG_SAID if k in said.lower()),
                      release.said("טלגרם סירב לבקשה", "Telegram refused the request"))


def test_connection(r=None) -> dict:
    """«בדוק את החיבור» (the owner, msg 2959: «שאני שם טוקן יהיה אפשרות בדיקה»): each link of the chain checked now and
    said in his words, in order — the token in «סודות», Telegram knowing the bot, the bot's place in the chosen group, a
    test message sent there, the relay listening, Azaria's session. A link that breaks ends the chain where nothing
    after it can be checked. → {ok, checks: [{level 0 ✓ / 1 ⚠ / 2 ✗, he}]}; never the token. `he` is the sentence as
    the screen shows it, in the DGO's language (DGO-3313) — the name is from when there was one."""
    checks = []

    def say(level, he, en):
        checks.append({"level": level, "he": release.said(he, en)})

    def done():
        worst = max([c["level"] for c in checks] or [0])
        sys.stderr.write("[azaria-group] connection test: %d checks, worst %d\n" % (len(checks), worst))
        if flowpub:
            flowpub.emit(APP, "setup.tested", "בדיקת החיבור: " + ["הכול תקין", "משהו מחכה", "משהו לא עובד"][worst],
                         data={"worst": worst, "checks": len(checks)})
        return {"ok": worst == 0, "worst": worst, "checks": checks}
    st = load_settings()
    chosen = chat_of(st["group"].get("chat_id"))
    title = str(st["group"].get("title") or chosen)
    rr = Batch(r, (STATUS_KEY, IDLE_KEY, BOT_KEY))
    relay, _ = relay_status(rr)
    idle = idle_now(relay_idle(rr, relay), st)
    try:
        row = bot_row(bot_rows())
        secret = vault("GET", "/api/instances/%s/secret" % row["id"]).get("secret") if row else None
    except Unavailable as e:
        say(2, str(e), "Secrets did not answer — the bot's token is read there")
        return done()
    tok = str((secret or {}).get("token") or "") if isinstance(secret, dict) else ""
    if not tok and not row and ((idle or {}).get("token_env") or (bot_state(rr) or {}).get("bot")):
        # an office whose bot is declared in its .env (relay_group.bot_token, msg 2252): this service never holds that
        # value — said, and the relay is still checked (the second reader: a working office got ✗ «אין טוקן»)
        say(1, "הטוקן של הבוט מוגדר בקובץ ההגדרות של הלשכה, לא ב«סודות» — את הבוט עצמו הבדיקה מכאן לא בודקת",
            "The bot's token is set in this DGO's configuration file, not in Secrets — the bot itself is not tested from here")
        return relay_checks(say, relay, idle, chosen, done)
    if not tok:
        say(2, "אין טוקן של בוט ב«סודות» — מדביקים אותו בשלב 1", "There is no bot token in Secrets — paste it in step 1")
        return done()
    say(0, "הטוקן שמור ב«סודות»", "The token is saved in Secrets")
    me, why = tg_try(tok, "getMe")
    if not isinstance(me, dict):
        say(2, why, why)
        return done()
    say(0, "טלגרם מכיר את הבוט ‎@%s‎" % me.get("username"), "Telegram knows the bot @%s" % me.get("username"))
    if not chosen:
        say(1, "עוד לא נבחרה קבוצה — אין לאן לשלוח הודעת בדיקה",
            "No group is chosen yet — there is nowhere to send a test message")
    else:
        m, why = tg_try(tok, "getChatMember", {"chat_id": chosen, "user_id": me.get("id")})
        where = str((m or {}).get("status") or "") if isinstance(m, dict) else ""
        if where in ("administrator", "creator"):
            say(0, "הבוט מנהל בקבוצה «%s» — שומע כל הודעה" % title,
                "The bot is an administrator of the group “%s” — it hears every message" % title)
        elif where in ("member", "restricted"):
            every = me.get("can_read_all_group_messages")
            say(0 if every else 1,
                "הבוט בקבוצה «%s»%s" % (title, "" if every else " — אבל שומע רק פניות אליו: כדאי למנות אותו למנהל"),
                "The bot is in the group “%s”%s" % (title, "" if every else " — but hears only what is addressed to it: "
                                                    "better to make it an administrator"))
        elif where in ("left", "kicked"):
            say(2, "הבוט לא בקבוצה «%s» — מוסיפים אותו שוב" % title,
                "The bot is not in the group “%s” — add it again" % title)
        else:
            say(2, why, why)
        if where not in ("", "left", "kicked"):
            sent, why = tg_try(tok, "sendMessage", {"chat_id": chosen, "text": release.said(TEST_TEXT, TEST_TEXT_EN)})
            if sent:
                say(0, "הודעת בדיקה נשלחה לקבוצה — רואים אותה בטלגרם",
                    "A test message was sent to the group — it is there in Telegram")
            else:
                say(2, "הודעת הבדיקה לא נשלחה: " + why, "The test message was not sent: " + why)
    return relay_checks(say, relay, idle, chosen, done)


def relay_checks(say, relay, idle, chosen, done):
    """The connection test's last links: the relay listening in the group, and Azaria's session."""
    if relay_listening(relay, idle):
        say(0, "המאזין מקשיב בקבוצה", "The listener hears the group")
        if relay.get("session") and not str(relay["session"]).startswith("pending-"):
            say(0, "השיחה של עזריה פתוחה — כותבים בקבוצה «עזריה, …» והוא עונה",
                "Azaria's session is open — write “Azaria, …” in the group to get an answer")
        else:
            say(1, "השיחה של עזריה עוד נפתחת — עוד רגע הוא עונה",
                "Azaria's session is still opening — answers start in a moment")
    elif idle:
        say(1 if chosen else 2, "המאזין עוד לא מקשיב: " + str(idle.get("he") or idle.get("why") or ""),
            "The listener does not hear the group yet: " + str(idle.get("why") or "it is starting"))
    else:
        say(2, "המאזין לא כתב מצב — השירות שלו לא רץ", "The listener wrote no status — its service is not running")
    return done()


def status(r=None, acc=None, ask_account=True) -> dict:
    """The channel's grade and what the screen draws. `ask_account`: ask the other apps too — the telegram app's account
    and the vault's bot rows (a test passes False)."""
    r = Batch(r, (STATUS_KEY, IDLE_KEY, BOT_KEY, REPORTS_KEY, updates.STATE_KEY, MODELS_KEY, *APPLY_READS))
    relay, err = relay_status(r)
    st = load_settings()
    idle = idle_now(relay_idle(r, relay), st)
    # heard through the bot (the office chose it, or the relay says so): the bot is graded, the account is not — an
    # office's telegram app being down is then nobody's business here
    by_bot = st["group"].get("source") == "bot" or (relay or {}).get("source") == "bot"
    # no group chosen yet: the relay's look at the bot (the setup card's groups) is read too
    bot = bot_state(r) if by_bot or not chat_of(st["group"].get("chat_id")) else None
    if by_bot:
        acc = None
    elif ask_account and acc is None:
        acc = account()
    rows = None
    if ask_account and (by_bot or not connected(acc)):
        try:
            rows = bot_rows()
        except Unavailable:
            rows = None
    code, title, lines, facts = grade.grade(relay, acc, time.time(),
                                            account_known=not by_bot and (acc is not None or account_matters(relay)),
                                            bot=bot, bot_matters=by_bot, mode=st["azaria"].get("mode") or "all",
                                            idle=idle)
    # a provider that refuses the office (402, 401): one line each (relay/dropped.py) — it stays the group's model until
    # he changes it (DGO-3158), so its messages get its refusal, not an answer; said, not graded (the relay is up)
    gone, now = (dropped.down(), dropped.door_now()) if dropped is not None else ({}, {})
    off, off_he = dropped.lines(gone, now.get("service") or "", now.get("provider") or "") if gone else ([], [])
    # `lines_he`: the same lines in the screen's words (msg 2253); `lines` stay the CLI's
    return {"grade": ["ok", "waits", "down"][code], "code": code, "title": title, "lines": list(lines) + off,
            "lines_he": list(facts.get("he") or []) + off_he, "dropped": gone, "door_now": now,
            "problems": facts["problems"], "relay": relay, "redis": err or "ok", "group": group_of(st, relay),
            "settings": st, "bot": bot, "reports": reports_state(r), "updates": updates_state(r), "idle": idle,
            "setup": setup_of(st, acc, bot, idle, rows, relay),
            # the bot's name and picture and the group's picture, as the last look found and left them (look.py)
            "look": look.public(look.load(DATA)),
            # the switches are SAVED here and read by the relay once it is this app's own service (azg-301) — a relay
            # that says why it waits is that service
            "enforced": bool((relay or {}).get("settings_from") == APP or idle),
            # the screen's «מי עונה בקבוצה» list: the names the relay's own «/» menu routes now (msg 5050)
            "models": models_state(r),
            # the running sessions asked to take the model and the effort set here, and what became of it (DGO-3976)
            "apply": apply_state(r)}


def look_now(r=None) -> dict:
    """One look at the bot and the group now (look.cycle), with the bot the relay takes and the group it hears → what
    the status shows. A change made is an event of this app (`look.changed`)."""
    with _look_lock:
        st = load_settings()
        relay, _ = relay_status(r)
        token, missing = look.vault_token(BOT_LABEL)
        out = look.cycle(DATA, st["look"], token, group_of(st, relay)["chat_id"], missing)
    changed = [x["what"] for x in out["lines"] if x.get("changed")]
    sys.stderr.write("[azaria-group] look: worst %d%s\n" % (out["worst"], " · changed " + ", ".join(changed)
                                                             if changed else ""))
    if changed and flowpub:
        flowpub.emit(APP, "look.changed", "מראה הקבוצה: " + " · ".join(x["he"] for x in out["lines"] if x.get("changed")),
                     data={"changed": changed})
    return look.public(out)


def look_loop():
    """The look kept: once the services are up, then every look.EVERY seconds, and at once when woken (a group chosen,
    a bot's token stored, the look's own choices) — so a new office's group looks right as it is set up, and one that
    drifted is put back."""
    _look_wake.wait(LOOK_FIRST)
    while True:
        _look_wake.clear()
        try:
            look_now()
        except Exception as e:  # noqa: BLE001 — the loop outlives one bad look; the cause goes to the log
            sys.stderr.write("[azaria-group] look failed: %r\n" % e)
        _look_wake.wait(look.EVERY)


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
        rows, lanes, rests = r.cmds(("HGETALL", REQUESTS), ("HGETALL", "dgo:desk:lanes"), ("HGETALL", "dgo:desk:lanes:rest"))
    except (OSError, ConnectionError, ValueError):
        return []
    t = time.time()
    # request key -> since when: a lane works on it (`now`), or it was handed to a session (lanes.hold) whose time is not
    # up — handed, which is not yet worked on. Every other open row waits, whatever its state says (msg 6302, DGO-3837).
    held = {str(v["key"]): _num(v.get("at")) for v in (_json(x, {}) for x in _pairs(lanes).values())
            if isinstance(v, dict) and v.get("key")}
    now = dict(held)
    for k, v in ((k, _json(x, {})) for k, x in _pairs(rests).items()):
        if isinstance(v, dict) and v.get("hold") and _num(v.get("until")) > t:
            now.setdefault(str(k), _num(v.get("last")))
    out = []
    for _, raw in _pairs(rows).items():
        rec = _json(raw, {})
        if not isinstance(rec, dict) or rec.get("state") not in ("received", "working"):
            continue
        if chat and chat_of(rec.get("chat_id")) not in ("", chat):
            continue                              # another group's request
        proms = rec.get("promises") if isinstance(rec.get("promises"), list) else []
        try:
            stopped = desk.nobody_carries(rec, t, set(held)) if desk is not None else ""
            his = bool(desk is not None and desk.waits_on_him(rec, t))
        except Exception:                         # noqa: BLE001 — one odd record never empties the panel
            stopped, his = "", False
        key = "%s:%s" % (rec.get("chat_id"), rec.get("message_id"))
        out.append({"msg": rec.get("message_id"), "state": rec.get("state"), "at": str(rec.get("at") or ""),
                    "items": [str(x) for x in (rec.get("items") or []) if x][:6],
                    "text": str(rec.get("text") or "")[:160],
                    "promise": str((proms[-1] if proms and isinstance(proms[-1], dict) else {}).get("what") or "")[:120],
                    # its carrier died (the session gone, stopped mid-work, never started) and nothing carries it: the
                    # screen says «נעצר» with why, never «בעבודה» (DGO-3646)
                    "stopped": str(stopped or "")[:200],
                    "now": key in held, "handed": key in now and key not in held, "since": int(now.get(key) or 0), "his": his})
    out.sort(key=lambda x: x["at"])
    return out


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def desk_day(r=None) -> dict:
    """The last 24 hours of this group's desk: how many requests came, and how many were finished (msg 6302: work, not
    words, so a promise or an answer counts for nothing here)."""
    r = r or Redis()
    chat = group_of(load_settings(), relay_status(r)[0])["chat_id"]
    try:
        rows, = r.cmds(("HGETALL", REQUESTS))
    except (OSError, ConnectionError, ValueError):
        return {}
    cut = datetime.datetime.fromtimestamp(time.time() - 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    came = done = 0
    for raw in _pairs(rows).values():
        rec = _json(raw, {})
        if not isinstance(rec, dict) or (chat and chat_of(rec.get("chat_id")) not in ("", chat)):
            continue
        came += str(rec.get("at") or "") >= cut
        done += rec.get("state") in ("done", "closed") and any(
            isinstance(h, dict) and h.get("state") == "done" and str(h.get("at") or "") >= cut for h in rec.get("history") or [])
    return {"came": came, "done": done}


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
        except Unavailable as e:
            self._send(503, {"ok": False, "detail": str(e)})
        except Exception as e:  # noqa: BLE001 — a request never ends without an answer; the cause goes to the log
            sys.stderr.write("[azaria-group] %s %s failed: %r\n" % (self.command, self.path.split("?")[0], e))
            self._send(500, {"ok": False, "detail": release.said("השירות נכשל בבקשה הזו — הפרטים ביומן שלו",
                                                                     "The service failed on this request — the details are in its log")})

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
            st = status()
            if st["setup"]["needed"]:
                looking()
            return self._send(200, st)
        if p == "/api/settings":
            return self._send(200, load_settings())
        if p == "/api/feed":
            return self._send(200, {"messages": feed(count(q.get("n"), 40, 200))})
        if p == "/api/desk":
            return self._send(200, {"open": desk_open(), "day": desk_day()})
        seg = p.strip("/")
        if seg == "" or seg in TABS:                 # the screen: each tab is an address of its own (G83)
            with open(os.path.join(STATIC, "index.html"), "rb") as fh:
                return self._send(200, fh.read(), TYPES[".html"])
        return self._send(404, {"ok": False, "detail": "אין נתיב כזה"})

    def do_POST(self):
        self._guard(self._post)

    def _post(self):
        p = urlparse(self.path).path.rstrip("/")
        if p in WRITES and peers.note(self.client_address[0], p):
            return self._send(403, STRANGER)
        if p == "/api/bot-token":
            # JSON only: a form of another site cannot send it without asking first (CORS), so no page but this one
            # puts a bot into the office's vault
            if (self.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
                return self._send(415, {"ok": False, "detail": "הטוקן נשלח מהמסך של היישום (JSON)"})
            return self._send(200, store_bot_token(self._body().get("token")))
        if p == "/api/test":
            # it sends a message into the group: JSON only, like the token's door
            if (self.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
                return self._send(415, {"ok": False, "detail": "הבדיקה נשלחת מהמסך של היישום (JSON)"})
            self._body()
            return self._send(200, test_connection())
        if p == "/api/apply":
            # it changes every running session: JSON only, like the test's door
            if (self.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
                return self._send(415, {"ok": False, "detail": "ההחלה נשלחת מהמסך או מה-CLI של היישום (JSON)"})
            self._body()
            return self._send(200, ask_apply())
        if p == "/api/look":
            # it renames the bot and changes two pictures: JSON only, like the test's door
            if (self.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
                return self._send(415, {"ok": False, "detail": "המראה מוחל מהמסך או מה-CLI של היישום (JSON)"})
            self._body()
            return self._send(200, look_now())
        body = self._body()
        if p == "/api/settings":
            return self._send(200, save_settings(body))
        if p == "/settings":
            change = body.get("change")
            if change is not None and peers.note(self.client_address[0], p):
                return self._send(403, STRANGER)
            data = save_settings(change) if change is not None else load_settings()
            return self._send(200, {"ok": True, "op": "settings", "data": data})
        ops = {"/status": status, "/feed": lambda: feed(count(body.get("n"), 40, 200)), "/desk": desk_open,
               "/flow": lambda: flow(count(body.get("n"), 20, 200, "אירועים"))}
        if p in ops:
            return self._send(200, {"ok": True, "op": p[1:], "data": ops[p]()})
        return self._send(404, {"ok": False, "detail": "אין פעולה כזו"})


def main():
    port = int(os.getenv("PORT") or 8080)
    if dropped is not None:      # the relay's record of the providers that refused the office, read for the status
        os.environ.setdefault("DROPPED_FILE", dropped.where(DATA))
    print("[azaria-group] serving on :%d (settings %s)" % (port, SETTINGS), flush=True)
    threading.Thread(target=look_loop, name="look", daemon=True).start()
    threading.Thread(target=handover_loop, name="handover", daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
