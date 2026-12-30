"""skycity — «סקיי סיטי»: the DGO as a place a person walks through (DGO-4560).

The owner (msg 9039, 2026-12-28): the digital office as a world in first person — Azaria at the reception, a desk for every
conversation that works now with all it holds on it, a hall for every conversation that ever ended, in a city in the clouds
above the real country. The page draws it on the visitor's own device (static/world/), so no server needs a graphics card;
here is only what is TRUE in it right now:

    GET /api/world     who works now, on what, and what he does this minute; how many rest; who is on the sites (guests.py);
                       the DGOs of this herd, all in number 1 (neighbours.py)
    GET /api/resting   the names of those who rest, once, when their hall is entered
    GET /api/country   the country below: its towns, and where its tiles stand; POST /api/find an address in it (country.py)
    GET /earth/…       the whole Earth beyond it, a tile of its picture or of its heights (earth.py)
    GET /api/built     what people built in a place of it, and PUT to keep another list there (built.py)
    GET /api/pieces    what the herd's apps give of their own to build with, and how their floors begin (giving.py)
    GET /api/now?app=  what is so now with the things of an app's floor, as the app says it (standing.py)
    GET /api/tanks     what the DGO has and how much of it is taken: computers, credit, as the apps in charge say it (tanks.py)
    GET /pic/<app>?at= a picture that app named among them
    GET /api/street    this organisation on the street everybody shares, and POST what an admin decides of it (street_net.py)
    POST /api/say      a person's words to Azaria at the reception, and GET /api/said what he answers (talk.py)

It reads Azaria's door (agent.v1) and the security app's reading of the edge, and writes to the conversations of its own reception alone; one that is archived it takes out of the archive (`Gone`). What a conversation says is its owner's: admins only, by the platform's
sign-in door (platform-base/forward-auth/signin.py).
"""
from __future__ import annotations

import functools
import http.client
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from anyio import CapacityLimiter, to_thread
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse

sys.path.insert(0, "/opt/dgo")
import signin  # noqa: E402
from active import Active  # noqa: E402
from built import Built, Late, Wrong  # noqa: E402
from country import Country  # noqa: E402
from desk import Desks  # noqa: E402
from earth import Earth, both  # noqa: E402
from giving import OPEN, Giving  # noqa: E402
from standing import Standing  # noqa: E402
from tanks import Tanks  # noqa: E402
from guests import Guests, holds  # noqa: E402
from neighbours import Herd  # noqa: E402
from people import People  # noqa: E402
from shelf import Shelf  # noqa: E402
import street_net  # noqa: E402
from talk import Refused, Talk  # noqa: E402

AGENT = os.environ.get("SKYCITY_AGENT_URL", "http://azaria:3081").rstrip("/")
AGENT_ID = os.environ.get("SKYCITY_AGENT_SERVICE", "azaria")
AGENT_OFFICE = os.environ.get("SKYCITY_AGENT_OFFICE", "").strip()     # whose Azaria the people are: empty, this DGO's own; a linked DGO's id, that one's
REGISTRY = Path(os.environ.get("SKYCITY_REGISTRY_DIR", "/registry"))
VAULT = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
STATIC = Path(__file__).resolve().parent / "static"
FRESH = 4.0                       # seconds one reading serves everybody who looks
NAME, ZONE = os.environ.get("SKYCITY_NAME", "").strip(), os.environ.get("TZ", "").strip()      # whose house it is, and the hour on its wall
MOST = 31                         # desks in the building: who works beyond them is counted, not seated
SHORT, SOFAS = 20 * 60, 6         # a short rest, in seconds, and the seats there are for it by the desks (static/world/pause.js)
READS = {"Read", "Grep", "Glob", "WebFetch", "WebSearch", "ToolSearch", "read", "search"}


class NoDoor(RuntimeError):
    """Azaria's door, or the vault that holds its key, did not answer. `code`: what the door did say, when it said no."""

    code = 0


def _own_id() -> str:
    """This container, as the vault checks it."""
    try:
        m = re.search(r"/containers/([0-9a-f]{64})/", Path("/proc/self/mountinfo").read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    except OSError:
        pass
    return socket.gethostname()


def linked(office: str, alias: str, registry: Path = REGISTRY) -> str:
    """Where a linked DGO's agent answers from here: the link's name and the port the compiler gave it."""
    try:
        row = json.loads((registry / f"remote.{office}.{alias}.json").read_text(encoding="utf-8"))
        return f"http://{row['module']['host']}:{int(row['agent_api_port'])}"
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise NoDoor(f"{office} does not give its Azaria here ({type(e).__name__})") from e


def named(app: str, office: str = "", registry: Path = REGISTRY) -> str:
    """What a console calls the app: `<alias>.<office>` of a linked DGO; this DGO's own, its alias alone (the page adds whose)."""
    try:
        if office:
            for p in sorted(registry.glob(f"remote.{office}.*.json")):
                d = json.loads(p.read_text(encoding="utf-8"))
                if d.get("app") == app and d.get("alias"):
                    return f"{d['alias']}.{office}"
        else:
            for d in json.loads((registry / "office.apps.json").read_text(encoding="utf-8"))["apps"]:
                if d.get("app") == app and d.get("alias"):
                    return str(d["alias"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"skycity: the registry does not say what {app} is called ({type(e).__name__})", flush=True)
    return f"{app}.{office}" if office else app


class Door:
    """Azaria's door. This DGO's: its token is the vault's, by declaration (`token_readers` of apps/azaria).
    A linked DGO's (`SKYCITY_AGENT_OFFICE`): the credential that DGO handed to this one's vault over the link."""

    def __init__(self, office: str = AGENT_OFFICE):
        self.office, self.base, self.token, self.at = office, AGENT, "", 0.0

    def _vault(self, path: str) -> dict:
        req = urllib.request.Request(VAULT + path, headers={"X-Conn-Container": _own_id()})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                got = json.loads(r.read())
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise NoDoor(f"the vault did not give the door's token ({str(e)[:120]})") from e
        return got if isinstance(got, dict) else {}

    def key(self) -> str:
        if not self.token or time.time() - self.at > 300:
            if self.office:
                s = self._vault(f"/api/instances/dgo_link-serve-{self.office}-{AGENT_ID}-agent/secret").get("secret") or {}
                if s.get("office") != self.office:         # ids are joined with dashes: the secret says whose it is
                    raise NoDoor(f"the vault holds no key of {self.office}'s Azaria")
                self.base = linked(self.office, str(s.get("alias") or AGENT_ID))
            else:
                s = self._vault(f"/api/agent-token/{AGENT_ID}")
            self.token = str(s.get("token") or "")
            if not self.token:
                raise NoDoor("the vault holds no token for the door")
            self.at = time.time()
        return self.token

    def get(self, path: str):
        return self._ask(path)

    def post(self, path: str, body: dict):
        return self._ask(path, json.dumps(body).encode(), 45)

    def _ask(self, path: str, body: bytes | None = None, seconds: float = 15):
        try:
            with self.open(path, body, seconds) as r:
                return json.loads(r.read())
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise NoDoor(f"Azaria's door did not answer: {str(e)[:160]}") from e

    def open(self, path: str, body: bytes | None = None, seconds: float = 15, more: dict | None = None):
        """The answer as it comes; whoever asked closes it."""
        for again in (True, False):
            key = self.key()                              # first: it also says where the door is
            req = urllib.request.Request(self.base + path, data=body, headers={**(more or {}), "authorization": "Bearer " + key, "content-type": "application/json"})
            try:
                return urllib.request.urlopen(req, timeout=seconds)
            except urllib.error.HTTPError as e:
                if e.code == 401 and again:
                    self.token = ""
                    continue
                no = NoDoor(f"Azaria's door answered {e.code}")
                no.code = e.code
                raise no from e
            except (OSError, http.client.HTTPException) as e:
                raise NoDoor(f"Azaria's door did not answer: {str(e)[:160]}") from e
        raise NoDoor("Azaria's door refused the token")


# ── what a conversation is about, in words a person can read ──────────────────
ASKED = re.compile(r"TG: ([^\n]{1,40}?) \d\d:\d\d UTC msg \d+ (?:\[[^\]]*\] )?(.{3,400})", re.S)
MACHINE = re.compile(r"^\s*(You are |אתה עונה בקבוצת|<|DESK SWEEP|Your turn |Stop hook|\[SYSTEM|This session is being continued)")   # what the office itself says to a session: no one's request

ADDED = re.compile(r"(?<=\S)\s*(\((השיחה הזאת נפתחה|This conversation was opened)|<previous-conversation).*", re.S)      # what the office adds to a person's first message, whole or cut where a name ends


def line(text: str, most: int) -> str:
    text = ADDED.sub("", str(text or ""))
    text = re.sub(r"[*_`#>]+", "", re.sub(r"\s+", " ", str(text or ""))).strip()
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def kind(title: str) -> str:
    """group: he sits at the group's table · answer: one message of the group · talk: a conversation with its own name."""
    if re.match(r"\s*(You are lane-|אתה עונה בקבוצת)", title):
        return "group"
    return "answer" if MACHINE.match(title) else "talk"


def words(e: dict) -> str:
    return e.get("text") if isinstance(e.get("text"), str) else ""


def asked(events: list) -> tuple[str, str]:
    """Who asked and what, from the newest message of the group that is in these events."""
    for e in reversed(events):
        if str(e.get("type", "")).startswith("user"):
            m = ASKED.search(words(e))
            if m:
                return m[1].strip(), line(re.split(r"\n1\. |— הקשר:", m[2])[0], 110)
            if words(e) and not MACHINE.match(words(e)):
                return "", line(words(e), 110)
    return "", ""


def doing(events: list) -> dict:
    """What he does this minute: {act: tool|read|think|write, now: the step in words, said: the last thing he said}."""
    out, step = {"act": "think", "now": "", "said": ""}, False
    for e in reversed(events):
        t = str(e.get("type", ""))
        if not out["said"] and t in ("assistant", "text"):
            out["said"] = line(words(e), 180)
        if not step:
            if t == "tool.call":
                a = e.get("args") if isinstance(e.get("args"), dict) else {}
                out["act"] = "read" if e.get("name") in READS else "tool"
                # his own words for it, the file's name, what he looks up. A tool's name («ListAgents», «select:…») is no
                # word of a person's: "" then, and the page says what the act is, in its reader's language
                asks = str(a.get("query") or "")
                out["now"] = line(a.get("description") or str(a.get("file_path") or "").rsplit("/", 1)[-1] or ("" if asks.startswith("select:") else asks), 110)
                step = True
            elif t == "reasoning" and words(e):
                out["now"], step = line(words(e), 110), True
            elif t in ("assistant", "text") and words(e):
                out["act"], out["now"], step = "write", line(words(e), 110), True
        if out["said"] and step:
            break
    return out


def tag(s: dict) -> list:
    """What is written on a box, and on whoever rests: [id, title, when, kind]."""
    title = str(s.get("title") or "")
    return [s["id"], "" if MACHINE.match(title) else line(title, 70), str(s.get("updated_at") or "")[:16], kind(title)]


class Gone:
    """Who is in the archive, and who left since the last reading: put there, taken out of it, or deleted (DGO-4668).

    Azaria's list says `archived` of its own conversations; a Claude app's list leaves out the archived ones unless `all=1` is
    asked, so those are who is in the one list and not in the other. The long list is asked for when somebody is missing or came out
    of his box, and once in LONG seconds. A reading that is not whole, or in which many are missing at once, is an agent that has just started: nobody left.
    And nobody was deleted until the door itself says that there is no such conversation: a list can be short for other reasons."""
    LONG, MANY, SHOWN = 60, 12, 120

    def __init__(self, door):
        self.door, self.here, self.boxed, self.at, self.left, self.rev, self.whole, self.said = door, None, {}, 0.0, [], int(time.time()), False, set()      # `rev` never comes back after a restart

    def read(self, rows: list, partial: bool) -> None:
        if partial:
            return
        now, here = time.time(), {s["id"]: s for s in rows if not s.get("archived")}
        lost = {k: s for k, s in (self.here or {}).items() if k not in here}
        self.left = [o for o in self.left if now - o["at"] < self.SHOWN]
        said = {s["id"] for s in rows if s.get("archived")}
        if lost or now - self.at > self.LONG or said != self.said or any(k in here for k in self.boxed):
            try:
                got = self.door.get("/v1/sessions?all=1")
            except NoDoor:
                return                                     # who left is known at the next reading: `here` is as it was
            if isinstance(got, dict) and got.get("partial"):
                return
            every = [s for s in (got if isinstance(got, list) else got.get("sessions") or []) if isinstance(s, dict) and s.get("id") and not s.get("blank")]
            new = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - self.LONG))      # one that began between the two lists is in no box
            put = {s["id"]: s for s in every if s.get("archived") or s["id"] not in here and (s["id"] in lost or s["id"] in self.boxed or str(s.get("updated_at") or "")[:19] < new)}
            out = {k: s for k, s in self.boxed.items() if k not in put}
            if self.whole and len(lost) <= self.MANY and len(out) <= self.MANY:
                for k, s in lost.items():
                    self._left(s, "archive" if k in put else "cliff" if self._deleted(k) else "", "hall", now)
                for k, s in out.items():
                    self._left(s, "back" if k in here else "cliff" if self._deleted(k) else "", "box", now)
            if put.keys() != self.boxed.keys():
                self.rev += 1
            self.boxed, self.at, self.whole, self.said = put, now, True, said
        self.here = here

    def _deleted(self, sid: str) -> bool:
        try:
            self.door.get(f"/v1/sessions/{urllib.parse.quote(sid, safe='')}")
        except NoDoor as e:
            return e.code == 404
        return False

    def _left(self, s: dict, to: str, was: str, now: float) -> None:
        if to:
            self.left.append({"id": s["id"], "title": tag(s)[1], "to": to, "from": was, "at": int(now)})

    def told(self) -> dict:
        return {"left": self.left, "boxed": len(self.boxed), "boxed_rev": self.rev}

    def boxes(self) -> list:
        return [tag(s) for s in sorted(self.boxed.values(), key=lambda s: str(s.get("updated_at") or ""), reverse=True)]

    def out(self, sid: str) -> dict:
        """Out of the archive, back to the hall. Only one that is in a box: the world touches no other conversation."""
        if sid not in self.boxed:
            raise Refused("not in the archive")
        try:
            self.door.post(f"/v1/sessions/{urllib.parse.quote(sid, safe='')}/unarchive", {})
        except NoDoor as e:
            if e.code in (404, 501):                       # an app that has not learned it yet
                raise Refused("its app cannot take it out of the archive yet") from e
            raise
        return {"ok": True}


class World:
    """One reading of the door for all who look, and what was learned of each conversation that works."""

    def __init__(self, door: Door):
        self.door, self.lock, self.at, self.now, self.rest, self.about, self.why, self.thin, self.many, self.sat, self.desks = door, threading.Lock(), 0.0, {}, [], {}, "", 0, 0, {}, Desks(line, asked, doing)
        self.gone, self.active = Gone(door), Active(AGENT_OFFICE)

    def look(self) -> dict:
        with self.lock:
            if time.time() - self.at > FRESH:
                try:
                    self._read()
                    self.why = ""
                except NoDoor as e:
                    self.why = str(e)
                except (AttributeError, KeyError, TypeError, ValueError) as e:
                    self.why = f"Azaria's door answered what is not a list of conversations ({type(e).__name__})"
                self.at = time.time()                       # a refusal is good for as long as an answer: whoever waited does not ask again
            if self.why:
                raise NoDoor(self.why)
            return self.now

    def resting(self) -> list:
        self.look()
        return self.rest

    def _read(self) -> None:
        got = self.door.get("/v1/sessions")
        rows = [s for s in (got if isinstance(got, list) else got.get("sessions") or []) if isinstance(s, dict) and s.get("id") and not s.get("blank")]
        self.gone.read(rows, isinstance(got, dict) and bool(got.get("partial")))
        rows = [s for s in rows if not s.get("archived")]                  # they are in their boxes, and not in the hall
        work = sorted((s for s in rows if s.get("running")), key=lambda s: str(s.get("created_at") or s.get("updated_at")))
        rest = sorted((s for s in rows if not s.get("running")), key=lambda s: str(s.get("updated_at") or ""), reverse=True)
        lately, many = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - SHORT)), len(rest)
        short = [s for s in rest[:SOFAS] if str(s.get("updated_at") or "")[:19] >= lately]      # who ended a little while ago sits by the desks, and is not counted in the hall
        known = {s["id"] for s in work + short}
        self.about = {k: v for k, v in self.about.items() if k in known}
        with ThreadPoolExecutor(6) as pool:
            seated, sat = list(pool.map(self._one, work[:MOST])), list(pool.map(self._sat, short))
        self.sat, rest = {s["id"]: r for s, r in zip(short, sat)}, rest[len(short):]
        named = [tag(s) for s in rest]
        if many * 2 < self.many and self.thin < 30:
            self.thin += 1                                 # an agent that has just started counts what it has read so far: a hall is not emptied for that,
            went = {o["id"] for o in self.gone.left if o["to"] != "back"}      # but of these it is known that they left
            self.rest = [r for r in self.rest if r[0] not in self.sat and r[0] not in went]
            here = {s["id"] for s in rows} | went          # and whoever it has not come to yet did not end: he keeps his desk (DGO-4560, the visit of 28.12)
            seated += [s for s in self.now.get("working", []) if s["id"] not in here][:MOST - len(seated)]
        else:
            self.thin, self.many, self.rest = 0, many, named
        self.desks.keep({s["id"] for s in seated})
        self.now = {"ok": True, "at": int(time.time()), "working": seated, "more": max(0, len(work) - MOST), "resting": len(self.rest), "paused": [r for _at, _tries, r in self.sat.values()], **self.gone.told()}

    def _sat(self, s: dict) -> tuple:
        """What he who ended said last. It is read once; when nothing was heard, twice more, and then he sits with an empty page."""
        at, tries, row = self.sat.get(s["id"]) or ("", 0, {})
        if at != s.get("updated_at"):
            tries = 0
        elif row["said"] or tries > 2:
            return at, tries, row
        return s.get("updated_at"), tries + 1, self._one(s)

    def _one(self, s: dict) -> dict:
        title, sid = str(s.get("title") or ""), s["id"]
        known = self.about.get(sid)
        try:
            got = self.door.get(f"/v1/sessions/{sid}/messages?limit={(6 if known else 60) if s.get('running') else 120}")
            if known and s.get("running") and self.desks.missed(sid, got):      # nobody looked for a while: what he did meanwhile is on his desk too
                got = self.door.get(f"/v1/sessions/{sid}/messages?limit=60")
            events = [e for e in (got.get("events") if isinstance(got, dict) else None) or [] if isinstance(e, dict)]
        except NoDoor:
            events = []                                    # he still works; only what he does this minute is not known
        self.active.read(sid, events)                      # …and the apps he did something in say so on their desks, also after he ended
        if s.get("running"):
            self.desks.read(sid, events)
        who, what = asked(events)
        if what or not known:
            self.about[sid] = known = (who or (known or ("", ""))[0], what or (known or ("", ""))[1])
        k, model, ctx = kind(title), s.get("model") or {}, s.get("context") or {}
        return {"id": sid, "kind": k, "title": line(title, 80) if k == "talk" else known[1], "ask": known[1], "who": known[0], "model": str(model.get("model") or ""),
                "since": s.get("last_start") or s.get("created_at") or s.get("updated_at"), "turns": s.get("turns"), "held": int(ctx.get("used") or 0), "queue": int(s.get("queue") or 0), **doing(events)}


DOOR = Door()
WORLD, GUESTS, TALK, SHELF, HERD, COUNTRY, EARTH = World(DOOR), Guests(), Talk(DOOR, doing), Shelf(STATIC), Herd(AGENT_OFFICE), Country(), Earth()
BUILT, PEOPLE = Built(), People()
GIVING = Giving(shows=BUILT.shows, kept=EARTH.root / "gave.json")
STANDING = Standing(GIVING, OPEN.open, re.compile(r"[A-Za-z0-9:._-]{1,60}"))
TANKS = Tanks(GIVING, OPEN.open)
GIVING.look()                                              # the apps are asked as the server rises, and not by the first visitor
STREET = street_net.StreetNet(herd=HERD.look)
threading.Thread(target=STREET.run, daemon=True).start()
app = FastAPI(title="skycity", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=2000)


class Under(frozenset):
    """Exact paths, and what is under /static/, /land/, /earth/, /media/ and /pic/."""

    def __contains__(self, p) -> bool:
        return super().__contains__(p) or str(p).startswith(("/static/", "/land/", "/earth/", "/media/", "/pic/"))


class Linked(signin.Link):
    """The link's door, whose offices are known before anybody comes. A person of a linked DGO is believed by the pair's key,
    and the key is the vault's: asked for by the first visitor after an update, on a busy machine, it cost him eight seconds of
    nothing, and once «no key» (DGO-4599). So it is asked for at the start, and he finds it here."""

    def warm(self, registry: Path = REGISTRY) -> list:
        offices = sorted({p.name.split(".")[1] for p in registry.glob("remote.*.*.json")})
        return [o for o in offices if self._secrets and self._secrets.get(o)]

    def heat(self, registry: Path = REGISTRY, tries: int = 20, pause: float = 15) -> list:
        """The same, until every one is known: a vault that answered late once left everybody who came through the link
        outside for a quarter of an hour, as if the DGO had no key (DGO-4701)."""
        known = self.warm(registry)
        for _ in range(tries):
            late = sorted({p.name.split(".")[1] for p in registry.glob("remote.*.*.json")} - set(known))
            if not late or not self._secrets:
                break
            time.sleep(pause)
            for o in late:
                self._secrets.forget(o)
            known = self.warm(registry)
        return known


SIGNIN, LINK = signin.SignIn(os.environ.get("SKYCITY_WHOAMI_URL", signin.WHOAMI_URL)), Linked()
threading.Thread(target=lambda: print("skycity: known at the link's door:", ", ".join(LINK.heat()) or "nobody", flush=True), daemon=True).start()
app.middleware("http")(signin.door(
    SIGNIN, token=lambda: "", loopback_env="SKYCITY_TRUST_LOOPBACK", link=LINK,
    person_reads=Under({"/", "/start", "/api/world", "/api/resting", "/api/boxes", "/api/said", "/api/country", "/api/built", "/api/pieces", "/api/now", "/api/tanks", "/api/street"}), person_writes=frozenset({"/api/say", "/api/find", "/api/built", "/api/out", "/api/street"}),
    words=signin.Words(
        title="סקיי סיטי",
        no_grant="אין לך הרשאה ל«סקיי סיטי». בעלי הלשכה נותנים אותה.",
        no_session="הכניסה שלך ללשכה לא אומתה. «סקיי סיטי» נפתח מתוך הלשכה, למי שמחובר אליה.",
        api_no_grant="skycity is the DGO's admins'",
        api_no_session="skycity answers its own CLI, and an admin of the DGO from its page")))


@app.exception_handler(NoDoor)
async def _no_door(_request: Request, e: NoDoor):
    print(f"skycity: {e}", file=sys.stderr, flush=True)
    return JSONResponse({"ok": False, "detail": str(e)}, status_code=502)


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@functools.lru_cache(maxsize=2)
def agent(five_minutes: int) -> str:                       # a page asks every few seconds, and the registry changes when an app comes
    return named(AGENT_ID, AGENT_OFFICE)


def without_azaria(why: Exception, known: dict) -> dict:
    """What is true when Azaria does not answer: who visits is the doors' and the sites' to say, not his (DGO-4815, msg 9584).
    `ok` stays false and nothing is said of who works, so an empty office is never told as a fact; and it is a 200, since a
    proxy on the way (another DGO's link) puts its own page in place of a 502 and the guests would be lost with it."""
    print(f"skycity: {why}", file=sys.stderr, flush=True)
    return {**known, "ok": False, "away": True, "detail": str(why)}


@app.get("/api/world")
async def api_world(request: Request):
    you = str(request.scope.get("dgo.person") or "")
    await run_in_threadpool(PEOPLE.came, you, holds(request.headers.get("user-agent", "")))
    WORLD.active.came(you, request.query_params.get("at", "")[:600])
    seen, herd = GUESTS.look(), HERD.told(request.query_params.get("herd", ""))
    desks, guests = PEOPLE.told(you, seen)
    try:
        look = await run_in_threadpool(WORLD.look)
    except NoDoor as e:
        return without_azaria(e, {"you": you, "people": desks, "guests": guests, "guests_all": GUESTS.count, "neighbours": STREET.neighbours(), "number": STREET.number()})
    return {"you": you, "people": desks, **look, "active": WORLD.active.told(you, seen, HERD.look()), "guests": guests, "guests_all": GUESTS.count, "neighbours": STREET.neighbours(), "number": STREET.number(), "built": BUILT.marks(), **herd, **await run_in_threadpool(WORLD.desks.told, request.query_params.get("desk", "")), "country": COUNTRY.file.exists(), "name": NAME, "zone": ZONE, "agent": agent(int(time.time() // 300))}


SMALL: dict = {}                                            # (who, which) -> the little picture on a cube: its type and its bytes. The door knows a step only while it is among his last
NONE: dict = {}                                             # the same, of what the door had not -> when to ask again: it may be the door that was not ready
PASS = ("content-type", "content-length", "content-range", "accept-ranges", "content-security-policy", "content-disposition")
KEEP = {"cache-control": "private, max-age=86400", "x-content-type-options": "nosniff", "content-encoding": "identity"}      # identity: a part of a film is not compressed on its way
MOST, ALL = 1_500_000, 24_000_000                           # of a little picture, and of all that are kept
KEY = re.compile(r"[\w.-]{1,120}")
SEE = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><style>:root{color-scheme:dark}body{margin:0;height:100vh;display:grid;place-items:center}"
       "img,video{display:block;max-width:100vw;max-height:100vh}</style>")      # the screen in the air: the whole of it, as large as the screen lets it be
TAG = {"picture": "<img alt='' src='{}'>", "film": "<video controls autoplay playsinline src='{}'></video>", "sound": "<audio controls autoplay src='{}'></audio>"}


@app.get("/media/{sid}/{key}")
def media(sid: str, key: str, request: Request):
    """A picture, a film or a sound that lies on a desk as a cube, and nothing else: which one it is, the desk says and not the caller."""
    gone = Response("הקובץ כבר לא כאן.", 404, {"cache-control": "no-store"}, "text/plain; charset=utf-8")
    kind_ = KEY.fullmatch(sid) and KEY.fullmatch(key) and WORLD.desks.holds(sid, key)
    if not kind_:
        return gone
    if "see" in request.query_params:
        return Response(SEE + TAG[kind_].format(key), 200, {"cache-control": "no-store", "content-security-policy": "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"}, "text/html; charset=utf-8")
    small, one, had = "small" in request.query_params, (sid, key), SMALL.get((sid, key))
    if small and had:
        return Response(had[1], headers={**KEEP, "content-type": had[0]})
    if small and NONE.get(one, 0) > time.monotonic():
        return gone
    ranged = request.headers.get("range")
    try:
        r = DOOR.open(f"/v1/sessions/{sid}/media/{key}" + ("?small=1" if small else ""), None, 30, {"range": ranged} if ranged and not small else None)
        head = {k: r.headers[k] for k in PASS if r.headers.get(k)}
        if small:
            with r:
                body = r.read(MOST + 1) if head.get("content-type", "").startswith("image/") else b""
    except NoDoor as e:
        if e.code == 416:                                  # past the end of a film
            return Response(b"", 416, {"cache-control": "no-store"})
        if e.code != 404:
            raise
        if small:
            NONE[one] = time.monotonic() + 45
        # the step is too far back, or the file is gone: the little one is what there is, and it is not kept as the whole one
        return Response(had[1], headers={**KEEP, "cache-control": "no-store", "content-type": had[0]}) if had else gone
    except (OSError, http.client.HTTPException) as e:
        raise NoDoor(f"Azaria's door stopped in the middle: {str(e)[:160]}") from e
    if small:
        if not 0 < len(body) <= MOST:
            NONE[one] = time.monotonic() + 3600
            return gone
        while SMALL and sum(len(b) for _, b in list(SMALL.values())) + len(body) > ALL:
            SMALL.pop(next(iter(SMALL)), None)
        for old in [k for k, t in list(NONE.items()) if t < time.monotonic()]:
            NONE.pop(old, None)
        SMALL[one] = head["content-type"], body
        return Response(body, headers={**KEEP, "content-type": head["content-type"]})

    def pieces():
        with r:
            while piece := r.read(65536):
                yield piece
    return StreamingResponse(pieces(), r.status, {**KEEP, **head})


@app.get("/api/resting")
async def api_resting():
    return {"ok": True, "resting": await run_in_threadpool(WORLD.resting)}


@app.exception_handler(Refused)
async def _refused(_request: Request, e: Refused):
    return JSONResponse({"ok": False, "detail": str(e)}, status_code=403)


@app.get("/api/boxes")
async def api_boxes():
    await run_in_threadpool(WORLD.look)
    return {"ok": True, "boxes": WORLD.gone.boxes()}


@app.post("/api/out")
async def api_out(request: Request):
    """Out of the archive."""
    raw = await request.body()
    try:
        sid = str(json.loads(raw).get("id") or "") if len(raw) < 1000 else ""
    except (ValueError, AttributeError):
        sid = ""
    got = await run_in_threadpool(WORLD.gone.out, sid)
    WORLD.at = 0.0                                          # the next who looks sees him come out
    return got


@app.post("/api/say")
async def api_say(request: Request):
    raw = await request.body()
    try:
        d = json.loads(raw) if len(raw) < 20000 else None
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return JSONResponse({"ok": False, "detail": "not a saying"}, status_code=400)
    return await run_in_threadpool(TALK.say, d.get("text"), str(d.get("id") or ""), str(d.get("pass") or ""))


@app.get("/api/said")
async def api_said(request: Request):
    return await run_in_threadpool(TALK.said, request.query_params.get("id", ""), request.headers.get("x-sky-pass", ""))   # a header: an address is written in logs


@app.get("/api/street")
async def api_street():
    return {"ok": True, "name": NAME, **STREET.state()}


@app.post("/api/street")
async def api_street_act(request: Request):
    """JSON alone: another site's page cannot send it with this person's sign-in. The door let only an admin come here."""
    raw = await request.body()
    try:
        d = json.loads(raw) if len(raw) < 20_000 and request.headers.get("content-type", "").startswith("application/json") else None
    except ValueError:
        d = None
    try:
        return {"ok": True, "name": NAME, **await run_in_threadpool(STREET.act, d if isinstance(d, dict) else {})}
    except street_net.Refused as e:
        return JSONResponse({"ok": False, "detail": str(e), "code": e.code}, status_code=e.code if 400 <= e.code < 500 and e.code != 401 else 502)


@app.get("/api/country")
async def api_country():
    return {"ok": True, **await run_in_threadpool(COUNTRY.about)}


@app.post("/api/find")
async def api_find(request: Request):
    """What a person looks for on the map, or `at`: which house he touched. Answered out of our own file, and neither kept nor written in a log."""
    raw = await request.body()
    try:
        d = json.loads(raw) if len(raw) < 2000 else {}
        if d.get("at"):
            return {"ok": True, "found": await run_in_threadpool(COUNTRY.near, *map(float, d["at"][:2]))}
        text = d.get("text")
    except (ValueError, AttributeError, TypeError):
        text = ""
    return {"ok": True, "found": both(text, await run_in_threadpool(COUNTRY.find, text), await run_in_threadpool(EARTH.find, text))}


@app.get("/land/{version}/{layer}/{z}/{x}/{y}")
async def land(version: str, layer: str, z: int, x: int, y: int):
    status, headers, body = await run_in_threadpool(COUNTRY.tile, version, layer, z, x, y)
    return Response(body, status, headers)


@app.get("/api/built")
async def api_built(request: Request):
    return {"ok": True, **await run_in_threadpool(BUILT.get, request.query_params.get("at", ""))}


@app.put("/api/built")
async def api_build(request: Request):
    """The whole list of one place. JSON alone: another site's page cannot send it with this person's sign-in."""
    raw = b""
    async for part in request.stream():                    # no more of it is taken in than a place may hold
        raw += part
        if len(raw) > 200_000:
            return JSONResponse({"ok": False, "detail": "too much for one place"}, status_code=413)
    try:
        d = json.loads(raw) if request.headers.get("content-type", "").startswith("application/json") else None
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return JSONResponse({"ok": False, "detail": "not a place's list"}, status_code=400)
    try:
        return {"ok": True, "v": (await run_in_threadpool(BUILT.put, d.get("at"), d.get("v"), d.get("pieces"), d.get("known") or []))["v"]}
    except Late as e:
        return JSONResponse({"ok": False, "detail": str(e), **e.now}, status_code=409)


@app.exception_handler(Wrong)
async def _wrong(_request: Request, e: Wrong):
    return JSONResponse({"ok": False, "detail": str(e)}, status_code=400)


@app.get("/api/pieces")
async def api_pieces():
    gives = await run_in_threadpool(GIVING.look)
    return {"ok": True, "asking": not GIVING.whole, "faces": GIVING.faces(), **{name: {app: g[k] for app, g in gives.items() if g.get(k)} for name, k in (("pieces", "pieces"), ("floors", "floor"), ("shapes", "shapes"))}}


@app.get("/api/now")
async def api_now(app: str = ""):
    """What is so now with the things of an app's floor (standing.py), for whoever stands on it. null: it has no such word."""
    return JSONResponse({"ok": True, "now": STANDING.of(app)}, headers={"Cache-Control": "no-store"})


@app.get("/api/tanks")
async def api_tanks():
    """What the DGO has and how much of it is taken, for the tanks on the bar."""
    return JSONResponse({"ok": True, **await run_in_threadpool(TANKS.look)}, headers={"Cache-Control": "no-store"})


TILES = PICS = None


@app.get("/pic/{app_id}")
async def pic(app_id: str, at: str = ""):
    global PICS                                            # threads of their own, as the Earth's: an app that hangs keeps nobody but its own pictures
    PICS = PICS or CapacityLimiter(8)
    got = await to_thread.run_sync(GIVING.pic, app_id, at, limiter=PICS)
    if not got:
        return JSONResponse({"ok": False, "detail": "no such picture"}, status_code=404, headers={"Cache-Control": "no-store"})
    return Response(got[1], 200, {"Content-Type": got[0], "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@app.get("/earth/{layer}/{z}/{x}/{y}.pbf")
@app.get("/earth/{layer}/{z}/{x}/{y}.webp")
async def earth(layer: str, z: int, x: int, y: int):
    global TILES                                           # threads of their own: when the map's makers hang, only the Earth waits, never the world
    TILES = TILES or CapacityLimiter(16)
    status, headers, body = await to_thread.run_sync(EARTH.tile, layer, z, x, y, limiter=TILES)
    return Response(body, status, headers)


@app.get("/")
@app.get("/start")                                             # the way in (start.js): the same page, which reads there that it begins in the sky
async def page():
    status, headers, body = SHELF.page()
    return Response(body, status, headers)


@app.get("/static/{path:path}")
async def static_file(path: str, request: Request):
    status, headers, body = SHELF.file(path, request.headers.get("accept-encoding", ""), request.headers.get("if-none-match", ""))
    return Response(body, status, headers)
