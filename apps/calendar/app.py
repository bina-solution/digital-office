"""calendar — «יומן», the DGO's calendar: what happens and when, and what the DGO starts by itself at its time (DGO-3104).

The owner (bs114, 2026-12-05): «צריך להיות פשוט … יומן של הלשכה … ושמה יש לעזריה משתמש … כשיש משימה שהיא מתאייגת לעזריה זה
מעיר אותו». So an entry tagged for Azaria opens her session at its time, with its brief, and keeps what she answered;
«run» asks for the office's own run (the Shabbat protocol) the same way.

  recur.py  when an entry happens (wall-clock, a rule, the Shabbat)      store.py  the one file: entries and wakes
  wake.py   the clock                                                    cli.py    `dgo calendar …`
  feeds.py  the calendars of the apps on the business's other computers
  accounts.py  a person's calendars elsewhere (Google, Outlook, iCloud), by their iCal address; ical.py reads the file

Who may call (platform-base/forward-auth/signin.py, the one door for a Python app): the app's own CLI on its loopback; a
service with the app's token (CALENDAR_API_TOKEN) — an app, which reads and feeds a calendar of its own, no more; an
admin of the office from the app's own page. An entry can wake an agent, so nobody else writes one.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import accounts
import feeds
import recur
import store as kept
import wake

sys.path.insert(0, "/opt/dgo")                            # signin built in; flowpub and the Shabbat clock mounted
import signin  # noqa: E402

try:                                                      # the office's one flow.v1 publisher (DGO-1402)
    import flowpub  # noqa: E402
except ImportError:
    flowpub = None

APP_ID = "calendar"
DATA = Path(os.environ.get("CALENDAR_DATA", "/data"))
TOKEN = os.environ.get("CALENDAR_API_TOKEN", "")
STATIC = Path(__file__).resolve().parent / "static"
LOCALE = Path(os.environ.get("CALENDAR_LOCALE", "/registry/locale.json"))
#: the longest question: a year and a month, what the month view of a year asks for
WIDEST = dt.timedelta(days=400)


def language() -> str:
    """The office's language (platform.state.yaml `language`, compiled into the registry): he unless it says otherwise."""
    try:
        return str(json.loads(LOCALE.read_text(encoding="utf-8")).get("language") or "he")[:2]
    except (OSError, ValueError, AttributeError):
        return "he"


def emit(kind: str, title: str, link: str = "", data: dict | None = None) -> None:
    if flowpub is not None:
        flowpub.emit(APP_ID, kind, title, link=link, data=data or {})


DATA.mkdir(parents=True, exist_ok=True)
STORE = kept.Store(DATA / "calendar.db", os.environ.get("TZ") or kept.TZ)
FEEDS, ACCOUNTS = feeds.ours(STORE), accounts.Accounts(STORE)
CLOCK = wake.Clock(STORE, DATA, emit=emit, language=language)


@asynccontextmanager
async def _life(_app):
    stop = threading.Event()
    if os.environ.get("CALENDAR_CLOCK", "1") == "1":
        threading.Thread(target=CLOCK.run, args=(stop,), name="clock", daemon=True).start()
        threading.Thread(target=FEEDS.run, args=(stop,), name="feeds", daemon=True).start()
        threading.Thread(target=ACCOUNTS.run, args=(stop,), name="accounts", daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="calendar", version="0.1.0", lifespan=_life, docs_url=None, redoc_url=None, openapi_url=None)


class Paths:
    """The paths a person's page reads, or changes: exact ones, and those under a prefix."""

    def __init__(self, exact, under):
        self.exact, self.under = set(exact), tuple(under)

    def __contains__(self, path) -> bool:
        return path in self.exact or str(path).startswith(self.under)


READS = Paths({"/", "/api/events", "/api/calendars", "/api/state", "/api/wakes", "/api/models"}, ("/day/", "/event/", "/static/", "/api/event/"))
WRITES = Paths({"/api/event", "/api/accounts"}, ("/api/event/", "/api/calendars/"))
SIGNIN = signin.SignIn(os.environ.get("CALENDAR_WHOAMI_URL", signin.WHOAMI_URL))
WORDS = signin.Words(
    title="יומן",
    no_grant="אין לך הרשאה ליומן. בעלי הלשכה נותנים אותה.",
    no_session="הכניסה שלך ללשכה לא אומתה. היומן נפתח מתוך הלשכה, למי שמחובר אליה.",
    api_no_grant="the calendar is the DGO's admins'",
    api_no_session="the calendar answers its own CLI, a caller with its token and an admin's page")


@app.middleware("http")
async def _an_app_feeds(request: Request, call_next):
    """The token is an app's, and an app does one thing here: it sends its own calendar whole. An entry can wake an
    agent, so the token neither writes one nor wakes one. (Inside the door below: it runs after it.)"""
    if signin.bearer_ok(request.headers.get("authorization"), TOKEN) and not (
            request.method == "GET" or (request.method == "PUT" and request.url.path.startswith("/api/feed/"))):
        return JSONResponse({"ok": False, "detail": "the token reads, and feeds a calendar (PUT /api/feed/<calendar>)"}, status_code=403)
    return await call_next(request)


app.middleware("http")(signin.door(SIGNIN, token=lambda: TOKEN, loopback_env="CALENDAR_TRUST_LOOPBACK",
                                   person_reads=READS, person_writes=WRITES, words=WORDS))


@app.exception_handler(ValueError)
async def _refused(_request: Request, e: ValueError):
    return JSONResponse({"ok": False, "detail": str(e)}, status_code=404 if str(e).startswith("no entry") else 400)


async def body(request: Request) -> dict:
    """The request's JSON object — taken only as JSON, exactly: no page of another site can send that unasked."""
    if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
        raise ValueError("send JSON (content-type: application/json)")
    raw = await request.body()
    if len(raw) > 4_000_000:
        raise ValueError("the request is too long")
    try:
        got = json.loads(raw or b"{}")
    except ValueError as e:
        raise ValueError("the request is not JSON") from e
    if not isinstance(got, dict):
        raise ValueError("send one JSON object")
    return got


def by(request: Request) -> str:
    return str(request.scope.get("dgo.person") or request.headers.get("x-calendar-by") or "cli")[:80]


def ok(op: str, data, status: int = 200) -> JSONResponse:
    return JSONResponse({"ok": True, "op": op, "data": data}, status_code=status)


def _time(text: str, name: str) -> dt.datetime:
    try:
        got = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError(f"{name} is a day or a time: 2026-12-25, 2026-12-25T08:00") from e
    return got if got.tzinfo else got.replace(tzinfo=recur.zone(STORE.tz))


def whole(e: dict) -> dict:
    """An entry as its page shows it: itself, its next five days, and what its wakes came to."""
    at = dt.datetime.now(kept.UTC)
    # a yearly entry's next day is up to a year away; a rarer rule simply shows none
    coming = recur.occurrences(e, at, at + dt.timedelta(days=370))[:5]
    return {**e, "wakes_at": STORE.next_wake(e, at), "next": [{"occ": o["occ"], "start": o["start"].isoformat(timespec="minutes"),
                           "end": o["end"].isoformat(timespec="minutes")} for o in coming],
            "wakes": STORE.wakes(e["id"], most=20)}


@app.get("/healthz")
def healthz():
    """Alive, and its clock looks: a clock that stopped is a calendar that wakes nobody."""
    stuck = os.environ.get("CALENDAR_CLOCK", "1") == "1" and (dt.datetime.now(kept.UTC) - kept.moment(CLOCK.beat)).total_seconds() > 300
    return JSONResponse({"ok": not stuck, "beat": CLOCK.beat, "trouble": CLOCK.trouble}, status_code=503 if stuck else 200)


@app.get("/api/state")
def state():
    with STORE.lock:
        n = STORE.db.execute("SELECT COUNT(*), COUNT(wake) FROM events").fetchone()
    return ok("state", {"tz": STORE.tz, "language": language(), "beat": CLOCK.beat, "trouble": CLOCK.trouble,
                        "entries": n[0], "waking": n[1], "meet": FEEDS.tile("meet"),
                        "running": len(STORE.wakes(states=("running", "again", "starting")))})


@app.get("/api/calendars")
def calendars():
    return ok("calendars", ACCOUNTS.told())


@app.exception_handler(OSError)
async def _elsewhere(_request: Request, e: OSError):
    """Something outside this app did not answer: an account's calendar, the vault."""
    return JSONResponse({"ok": False, "detail": str(e)}, status_code=502)


@app.post("/api/accounts")
async def add_account(request: Request):
    """A calendar of an account elsewhere: {url, name?}. The address goes to the vault and is in no answer."""
    b = await body(request)
    got = await run_in_threadpool(ACCOUNTS.add, b.get("url"), b.get("name"))
    emit("calendar.connected", got["account"]["host"], "/#/m/calendar/", {"calendar": got["id"]})
    return ok("account.add", got, 201)


@app.put("/api/calendars/{cid}")
async def put_calendar(cid: str, request: Request):
    b = await body(request)
    return ok("calendar", await run_in_threadpool(STORE.put_calendar, cid, b))


@app.delete("/api/calendars/{cid}")
def drop_calendar(cid: str):
    return ok("calendar.drop", {"id": cid, "events": ACCOUNTS.drop(cid) if cid in ACCOUNTS.mine() else STORE.drop_calendar(cid)})


@app.get("/api/events")
def events(request: Request):
    q = request.query_params
    lo = _time(q.get("from") or dt.datetime.now(recur.zone(STORE.tz)).date().isoformat(), "from")
    hi = _time(q["to"], "to") if q.get("to") else lo + dt.timedelta(days=7)
    if not lo < hi <= lo + WIDEST:
        raise ValueError("to is after from, by 400 days at most")
    return ok("events", STORE.span(lo, hi, q.get("calendar") or ""))


@app.get("/api/event/{eid}")
def event(eid: str):
    return ok("event", whole(STORE.event(eid)))


@app.get("/api/wakes")
def wakes(request: Request):
    most = request.query_params.get("most") or "50"
    return ok("wakes", STORE.wakes(most=min(500, int(most)) if most.isdigit() else 50))


@app.get("/api/models")
def models(request: Request):
    """The models a woken session can open on, by provider (`?who=azaria|claude`)."""
    return ok("models", CLOCK.models("claude" if request.query_params.get("who") == "claude" else "azaria"))


@app.post("/api/event")
async def add(request: Request):
    b, who = await body(request), by(request)
    await run_in_threadpool(CLOCK.known, b.get("wake"))
    e = await run_in_threadpool(STORE.add, b, who)
    emit("event.added", e["title"], f"/#/m/calendar/event/{e['id']}", {"event": e["id"], "start": e["start"]})
    return ok("event.add", whole(e), 201)


@app.patch("/api/event/{eid}")
async def change(eid: str, request: Request):
    b = await body(request)
    await run_in_threadpool(CLOCK.known, b.get("wake"))
    e = await run_in_threadpool(STORE.change, eid, b)
    emit("event.changed", e["title"], f"/#/m/calendar/event/{e['id']}", {"event": e["id"], "start": e["start"]})
    return ok("event.change", whole(e))


@app.delete("/api/event/{eid}")
def drop(eid: str, request: Request):
    occ = request.query_params.get("occ") or ""
    e = STORE.drop(eid, occ)
    emit("event.removed", e["title"], data={"event": eid, "occ": occ})
    return ok("event.drop", {"id": eid, "occ": occ, "title": e["title"]})


@app.post("/api/event/{eid}/wake")
async def wake_now(eid: str, request: Request):
    await body(request)
    return ok("event.wake", await run_in_threadpool(CLOCK.wake_now, eid))


@app.put("/api/feed/{cid}")
async def feed(cid: str, request: Request):
    """An app's own calendar, whole ({he, en, colour, events: [{key, title, start, …}]}): the token's callers only."""
    if request.scope.get("dgo.person"):
        raise ValueError("a feed is an app's")
    b = await body(request)
    return ok("feed", await run_in_threadpool(STORE.feed, cid, b))


@app.get("/")
def screen():
    return FileResponse(STATIC / "index.html")


@app.get("/day/{_day}")
@app.get("/event/{_eid}")
def screen_at(_day: str = "", _eid: str = ""):
    """A link to a day (day/<date>) or to one entry (event/<id>) opens the screen there (G83)."""
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")
