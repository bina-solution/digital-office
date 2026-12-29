"""wake.py — the calendar's clock: an entry whose time came wakes whoever it is tagged for.

    azaria   a session opens at Azaria's door (agent.v1), with the entry's brief; its last words are kept on the entry
    claude   the same door, on the office's Claude Desktop
    run      the office's own run (the Shabbat protocol): `shabbat-start` in the app's state folder, which the office's
             run clock takes within five minutes (scripts/shabbat.py, «An app asks for a run») — a run that is on
             already stays the one run
    remind   a notice on the office's board

ONE MOMENT, ONE START. The wake's row is written first, as `again` («nothing was sent»); right before the door is called
it is `starting`. A door that says «nothing was sent», or that cannot be reached at all, is asked again (TRIES times),
each time by the entry as it is THEN: one that moved or went is no longer started. A start that MAY have gone in — the
connection cut in the middle, a 504, the office stopped while it was `starting` — is never repeated: it is said, and a
person looks. An entry whose time passed while the office was off is started late, up to LATE; an older one is said as
missed, never started hours later as if nothing happened.

The door may take minutes to answer (a session of the Claude app opens on a screen), so each start and each reading has a
thread of its own, AT_ONCE of them: a slow one holds up neither the other wakes nor the clock.

A refusal of the model's provider ends the wake with a plain line. It goes to no other model.
"""
from __future__ import annotations

import datetime as dt
import http.client
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from store import UTC, iso, moment, now

TICK = 15.0                                   # how often the clock looks
FOLLOW = 30.0                                 # how often a session that works is read
LATE = dt.timedelta(hours=3)
BACK = dt.timedelta(days=3)                   # an older time is not even said: the office was off for days
TRIES, AGAIN = 5, (60, 180, 420, 900)         # seconds between the tries of a start that surely did not go in
LONGEST = dt.timedelta(hours=12)              # a session still working then is no longer followed
SAID = 6000
AT_ONCE = 6
CATALOG = 600.0                               # how long the door's list of models is kept
STILL = 6                                     # readings in a row of a session that rests with its turn unended: it was cut
UNFINISHED = {"interrupted", "cancelled", "canceled", "aborted", "idle"}

AGENT = os.environ.get("CALENDAR_AGENT_URL", "http://azaria:3081").rstrip("/")
AGENT_ID = os.environ.get("CALENDAR_AGENT_SERVICE", "azaria")
VAULT = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
BOARD = os.environ.get("NOTIFICATIONS_URL", "http://notifications:8977/api/notifications")

WORDS = {
    "he": {"done": "{who} סיים: {title}", "failed": "{who} לא התעורר: {title}", "ended": "{who} לא סיים: {title}",
           "missed": "היומן פספס: {title}", "missed_why": "הזמן היה {due}, והלשכה הייתה כבויה.",
           "unknown": "לא ידוע אם {who} התעורר: {title}",
           "unknown_why": "הבקשה אולי נכנסה, לכן היומן לא שולח אותה שוב. כדאי לבדוק בשיחות.",
           "remind": "{title}", "run": "הריצה התבקשה: {title}", "run_why": "השעון של הלשכה מרים אותה תוך חמש דקות.",
           "refused": "הספק של המודל סירב לבקשה. אפשר לבחור באירוע מודל אחר.", "door": "היישום של עזריה לא ענה.", "azaria": "עזריה", "claude": "עזריה",
           "empty": "השיחה נגמרה בלי תשובה.", "cut": "השיחה נעצרה באמצע.", "long": "השיחה עובדת כבר 12 שעות. היומן הפסיק לעקוב."},
    "en": {"done": "{who} finished: {title}", "failed": "{who} was not woken: {title}", "ended": "{who} did not finish: {title}",
           "missed": "The calendar missed: {title}", "missed_why": "It was due at {due}, and the DGO was off.",
           "unknown": "Not known whether {who} was woken: {title}",
           "unknown_why": "The request may have gone in, so it is not sent again. Look at the conversations.",
           "remind": "{title}", "run": "The run was asked for: {title}", "run_why": "The DGO's run clock starts it within five minutes.",
           "refused": "The model's provider refused the request. The entry can name another model.", "door": "Azaria's app did not answer.", "azaria": "Azaria",
           "claude": "Azaria", "empty": "The conversation ended with no answer.", "cut": "The conversation was cut in the middle.",
           "long": "The conversation has worked for 12 hours. The calendar no longer follows it."}}

BRIEF = """{brief}

---
You were woken by the DGO's calendar («{app}»). Entry {id} · «{title}» · {when}.{place}
Do what the entry says, to its end; nobody is at the screen, so ask nothing and choose. A DGO rule and a permission stay
as they are: a calendar entry never widens them. Finish with a short summary in {lang}: it is kept on the entry
(`dgo calendar show {id}`) and is what the person reads."""


def log(line: str) -> None:
    print(f"[calendar] {now()} {line}", flush=True)


class NotSent(ConnectionError):
    """The door did not take the start, and surely nothing of it went in."""


class Maybe(ConnectionError):
    """The start may have gone in: never sent again."""


def _own_id() -> str:
    """This container's id, which the vault checks its caller by."""
    try:
        got = re.search(r"/containers/([0-9a-f]{64})/", Path("/proc/self/mountinfo").read_text(encoding="utf-8"))
        return got.group(1) if got else socket.gethostname()
    except OSError:
        return socket.gethostname()


class Door:
    """Azaria's door. Its token is the vault's, by declaration (`token_readers` of apps/azaria), five minutes in memory."""

    def __init__(self):
        self.token, self.at = "", 0.0

    def _token(self) -> str:
        if self.token and time.time() - self.at < 300:
            return self.token
        req = urllib.request.Request(f"{VAULT}/api/agent-token/{AGENT_ID}", headers={"X-Conn-Container": _own_id()})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                self.token = str((json.loads(r.read().decode("utf-8")) or {}).get("token") or "")
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise NotSent(f"the vault did not give the door's token ({str(e)[:120]})") from e
        if not self.token:
            raise NotSent("the vault holds no token for the door")
        self.at = time.time()
        return self.token

    def __call__(self, method: str, path: str, body=None, timeout: float = 280):
        req = urllib.request.Request(AGENT + path, method=method,
                                     data=None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"content-type": "application/json", "authorization": "Bearer " + self._token()})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as e:
            try:
                words = e.read()[:4000].decode("utf-8", "replace")
            except (OSError, http.client.HTTPException):       # the answer itself was cut: its code still counts
                words = ""
            if e.code == 401:
                self.token = ""
            sure = e.code in (400, 401, 403, 404, 413, 422, 429) or "nothing was sent" in words
            raise (NotSent if sure else Maybe)(f"HTTP {e.code} {words[:300]}") from e
        except urllib.error.URLError as e:                # raised while connecting or sending: it did not arrive whole
            raise NotSent(str(e.reason)[:200]) from e
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise Maybe(str(e)[:200] or type(e).__name__) from e


def end_of(events: list) -> tuple[str, str]:
    """The session's last finished turn (agent.v1) → (answer | refused | cut | empty | "", words). "" while it works."""
    evs = [e for e in events or [] if isinstance(e, dict)]
    ends = [i for i, e in enumerate(evs) if e.get("type") == "turn.end"]
    if not ends or any(e.get("type") == "turn.start" for e in evs[ends[-1] + 1:]):
        return "", ""
    reason = evs[ends[-1]].get("reason")
    kind = str(reason.get("kind") or "") if isinstance(reason, dict) else str(reason or "")
    if kind == "error":
        err = reason.get("error")
        return "refused", plain(str((err.get("message") if isinstance(err, dict) else err) or ""))[:SAID]
    start = max([i for i, e in enumerate(evs[:ends[-1]]) if e.get("type") == "turn.start"] or [-1])
    said = [e for e in evs[start + 1:ends[-1]] if e.get("type") == "assistant" and str(e.get("text") or "").strip()]
    tooled = {e.get("seq") for e in evs[start + 1:ends[-1]] if e.get("type") == "tool.call" and e.get("seq") is not None}
    words = [e["text"] for e in said if e.get("seq") not in tooled] or [e["text"] for e in said]
    if kind in UNFINISHED:
        return "cut", (words[-1].strip() if words else "")[:SAID]
    return ("answer", words[-1].strip()[:SAID]) if words else ("empty", "")


def plain(words: str) -> str:
    """The provider's own sentence, out of the JSON it may come in («400 {"error": {"message": …}}»)."""
    try:
        d = json.loads(words[words.index("{"):])
        err = d.get("error")
        said = err.get("message") if isinstance(err, dict) else err or d.get("message")
        return str(said) if said else words
    except (ValueError, AttributeError):
        return words


def picked(model: str) -> dict:
    """`provider/model[@effort]` → what the door takes; {} for the office's own."""
    spec, _, effort = model.partition("@")
    provider, _, name = spec.partition("/")
    return {"provider": provider, "model": name, **({"effort": effort} if effort else {})} if name else {}


def last_words(events: list) -> str:
    said = [e["text"] for e in events or [] if isinstance(e, dict) and e.get("type") == "assistant" and str(e.get("text") or "").strip()]
    return said[-1].strip()[:SAID] if said else ""


def thread(run) -> None:
    threading.Thread(target=run, name="wake", daemon=True).start()


class Clock:
    def __init__(self, store, state_dir, door=None, tell=None, emit=None, language=lambda: "he", clock=None, spawn=thread):
        self.store, self.dir = store, Path(state_dir)
        self.door, self.tell, self.emit = door or Door(), tell or notice, emit or (lambda *a, **k: None)
        self.language, self.spawn = language, spawn
        self.clock = clock or (lambda: dt.datetime.now(UTC))
        self.beat, self.trouble = now(), ""
        self.read_at, self.still, self.flying, self.lock = {}, {}, set(), threading.Lock()
        self.catalog: dict = {}

    def words(self) -> dict:
        return WORDS.get(self.language()) or WORDS["en"]

    def say(self, w: dict, what: str, why: str = "", level: str = "info") -> None:
        t = self.words()
        title = t[what].format(who=t.get(w["who"], t["azaria"]), title=w["title"])
        self.tell(f"wake-{w['id']}", title, why, level, f"/#/m/calendar/event/{w['event']}")
        self.emit(f"wake.{what}", title, link=f"/#/m/calendar/event/{w['event']}",
                  data={"event": w["event"], "occ": w["occ"], "who": w["who"], "session": w["session"]})

    def models(self, who: str) -> list[dict]:
        """What its session can open on, by provider: [{name, he, models: [{id: "provider/model", name, he, score}]}].
        The door's own list, kept ten minutes; one that is not read is empty, and then nothing is refused by it."""
        at, got = self.catalog.get(who, (-CATALOG, []))
        if got and time.monotonic() - at < CATALOG:
            return got
        try:
            doc = self.door("GET", "/v1/models" + ("?engine=claude" if who == "claude" else ""), None, 30) or {}
        except (NotSent, Maybe) as x:
            log(f"the door's models were not read ({str(x)[:160]})")
            return got
        groups = ([{"id": "claude", "name": "Claude", "he": "קלוד", "models": doc.get("models")}] if who == "claude" else doc.get("groups"))
        got = [{"name": str(g.get("name") or g["id"]), "he": str(g.get("he") or g.get("name") or g["id"]),
                "models": [{"id": f"{g['id']}/{m['id']}", "name": str(m.get("name") or m["id"]), "he": str(m.get("he") or m.get("name") or m["id"]),
                            "score": m.get("score")} for m in g.get("models") or [] if isinstance(m, dict) and m.get("id")]}
               for g in groups or [] if isinstance(g, dict) and g.get("id")]
        got = [g for g in got if g["models"]]
        self.catalog[who] = (time.monotonic(), got)
        return got

    def known(self, w) -> None:
        """A wake that names a model nobody has is refused when it is written, not at its time."""
        model = str(w.get("model") or "").partition("@")[0] if isinstance(w, dict) else ""
        there = [m["id"] for g in self.models(w["who"]) for m in g["models"]] if model and w.get("who") in ("azaria", "claude") else []
        if there and model not in there:
            raise ValueError(f"no model «{model}» here")

    def open(self, who: str, title: str, text: str, model: str) -> str:
        """The session, at work → its id."""
        body, want = {"engine": who, "title": title}, picked(model)
        if want and who == "azaria":
            # her door opens a session on the office's model, and takes another one before its first message: until that
            # message is sent, nothing of the wake is at work, and the whole of it may be asked again
            try:
                sid = str((self.door("POST", "/v1/sessions", body) or {}).get("id") or "")
                if not sid:
                    raise NotSent("the door named no session")
                self.door("POST", f"/v1/sessions/{sid}/model", want)
            except Maybe as x:
                raise NotSent(str(x)) from x
            self.door("POST", f"/v1/sessions/{sid}/messages", {"text": text})
            return sid
        sid = str((self.door("POST", "/v1/sessions", {**body, "text": text, **want}) or {}).get("id") or "")
        if not sid:
            raise Maybe("the door named no session")
        return sid

    def go(self, wid: int, run) -> bool:
        """`run` in a thread of its own, one per wake and AT_ONCE in all; False: no room now, the next look asks again."""
        with self.lock:
            if wid in self.flying or len(self.flying) >= AT_ONCE:
                return False
            self.flying.add(wid)

        def fly():
            try:
                run()
            except Exception as e:  # noqa: BLE001 — a wake that broke is said by its own row; the clock goes on
                log(f"wake {wid} broke: {type(e).__name__}: {str(e)[:200]}")
            finally:
                with self.lock:
                    self.flying.discard(wid)
        self.spawn(fly)
        return True

    # ── one look
    def look(self) -> None:
        at = self.clock()
        for e, occ, due in self.store.due(at, BACK):
            late = at - due > LATE and e["wake"]["who"] != "remind"
            wid = self.store.claim(e, occ, due, "missed" if late else "again")
            if wid is not None and late:
                w = self.store.mark(wid, ended=now(), next=None)
                log(f"«{e['title']}» was due {iso(due)}: missed")
                self.say(w, "missed", self.words()["missed_why"].format(due=self.local(due, e["tz"])), "warning")
        for w in reversed(self.store.wakes(states=("again",), most=500)):          # the oldest first
            if w["next"] and moment(w["next"]) <= at:
                self.go(w["id"], lambda w=w: self.begin(w))
        for w in self.store.wakes(states=("running",), most=500):
            if time.monotonic() - self.read_at.get(w["id"], -FOLLOW) >= FOLLOW and self.go(w["id"], lambda w=w: self.follow(w, at)):
                self.read_at[w["id"]] = time.monotonic()
        self.beat = now()
        self.trouble = "; ".join(f"{k}: {v}" for k, v in list(self.store.trouble.items())[:3])

    def begin(self, w: dict) -> None:
        """A wake that waits, by its entry as it is now: moved, changed or gone, its moment is no longer one."""
        e = self.store.stands(w)
        if e is None:
            log(f"«{w['title']}» moved or went before it was started: its wake of {w['due']} is dropped")
            return self.store.forget(w["id"])
        w = self.store.take(w["id"])                   # one caller only: a look that read an older row starts nothing
        return self.start(e, w) if w else None

    @staticmethod
    def local(t: dt.datetime, tz: str) -> str:
        import recur
        return t.astimezone(recur.zone(tz)).strftime("%d.%m.%Y %H:%M")

    def start(self, e: dict, w: dict) -> None:
        """The entry's wake, once: its row is `starting` already."""
        who, occ, wid = e["wake"]["who"], w["occ"], w["id"]
        if who == "remind":
            self.store.mark(wid, state="done", ended=now())
            return self.say(w, "remind", e["wake"]["brief"] or e["notes"])
        if who == "run":
            try:
                # its time is what asks: scripts/shabbat.py takes each writing of this file once
                (self.dir / "shabbat-start").write_text(f"24 # {e['id']} {occ}\n", encoding="utf-8")
            except OSError as x:
                w = self.store.mark(wid, state="failed", said=str(x)[:300], ended=now())
                return self.say(w, "failed", str(x)[:300], "error")
            w = self.store.mark(wid, state="done", said=self.words()["run_why"], ended=now())
            log(f"«{e['title']}»: the office's run was asked for")
            return self.say(w, "run", self.words()["run_why"])
        when = occ.removeprefix("now ")
        text = BRIEF.format(brief=e["wake"]["brief"] or e["notes"] or e["title"], app="יומן", id=e["id"], title=e["title"],
                            when=when.replace("T", " "), place=f" Where: {e['place']}." if e["place"] else "",
                            lang="Hebrew" if self.language() == "he" else "English")
        try:
            sid = self.open(who, f"{e['title']} · {when}"[:120], text, e["wake"].get("model") or "")
        except NotSent as x:
            tries = w["tries"] + 1
            log(f"«{e['title']}» ({who}): not started, try {tries} of {TRIES} — {x}")
            if tries < TRIES:
                self.store.mark(wid, state="again", tries=tries, said="",
                                next=iso(self.clock() + dt.timedelta(seconds=AGAIN[tries - 1])))
                return None
            w = self.store.mark(wid, state="failed", tries=tries, said=str(x)[:600], ended=now())
            return self.say(w, "failed", self.words()["door"], "error")
        except Exception as x:  # noqa: BLE001 — Maybe, and whatever else broke after the request may have left
            log(f"«{e['title']}» ({who}): it may have started — {type(x).__name__} {x}")
            w = self.store.mark(wid, state="unknown", tries=w["tries"] + 1, said=str(x)[:600], ended=now())
            return self.say(w, "unknown", self.words()["unknown_why"], "error")
        w = self.store.mark(wid, state="running", session=sid, tries=w["tries"] + 1, said="", next=None)
        log(f"«{e['title']}» ({who}): session {sid}")
        self.emit("wake.started", w["title"], link=f"/#/m/calendar/event/{e['id']}",
                  data={"event": e["id"], "occ": occ, "who": who, "session": sid})
        return None

    def follow(self, w: dict, at: dt.datetime) -> None:
        t, w = self.words(), self.store.wake_row(w["id"])
        if w.get("state") != "running":
            return None
        try:
            if w["session"].startswith("pending-"):          # a start the Claude app queued: what became of it
                row = self.door("GET", f"/v1/sessions/{w['session']}", None, 30) or {}
                if row.get("failed"):
                    said = str(row.get("error") or row["failed"])[:600]
                    w = self.store.mark(w["id"], state="unknown" if row.get("maybe") else "failed", said=said, ended=now())
                    return self.say(w, "unknown" if row.get("maybe") else "failed",
                                    t["unknown_why"] if row.get("maybe") else t["door"], "error")
                if row.get("starting") or str(row.get("id") or "").startswith("pending-"):
                    return self._too_long(w, at)
                w = self.store.mark(w["id"], session=str(row["id"]))
            got = self.door("GET", f"/v1/sessions/{w['session']}/messages?limit=200", None, 60) or {}
        except (NotSent, Maybe) as x:
            log(f"session {w['session']} was not read ({str(x)[:160]})")
            return self._too_long(w, at)
        kind, words = end_of(got.get("events"))
        if not kind:
            # a session whose process died writes no end of its turn: it rests, reading after reading
            try:
                rests = (self.door("GET", f"/v1/sessions/{w['session']}", None, 30) or {}).get("running") is False
            except (NotSent, Maybe):
                rests = False
            self.still[w["id"]] = self.still.get(w["id"], 0) + 1 if rests else 0
            if self.still[w["id"]] < STILL:
                return self._too_long(w, at)
            kind, words = "cut", last_words(got.get("events"))
        self.still.pop(w["id"], None)
        if kind == "answer":
            w = self.store.mark(w["id"], state="done", said=words, ended=now())
            return self.say(w, "done", words[:600])
        # the provider's own words stay on the entry; the board gets one plain line
        w = self.store.mark(w["id"], state="failed", said=words or t[kind], ended=now())
        log(f"session {w['session']}: {kind} — {words[:200]}")
        return self.say(w, "ended", t[kind], "error")

    def _too_long(self, w: dict, at: dt.datetime) -> None:
        if at - moment(w["at"]) > LONGEST:
            w = self.store.mark(w["id"], state="unknown", said=self.words()["long"], ended=now())
            self.say(w, "ended", self.words()["long"], "warning")

    def wake_now(self, eid: str) -> dict:
        """The entry's wake, asked for by hand: a row of its own, beside those of its times. Answers at once — the door
        may take minutes — and one that is still at work is not started again."""
        e = self.store.event(eid)
        if not e["wake"]:
            raise ValueError("the entry wakes nobody: set its wake first")
        with self.store.lock:
            if any(w["occ"].startswith("now ") for w in self.store.wakes(eid, states=("again", "starting", "running"))):
                raise ValueError("it is at work already")
            at = self.clock()
            wid = self.store.claim(e, "now " + iso(at), at)
        if wid is None:
            raise ValueError("it was woken this very second")
        w = self.store.wake_row(wid)
        self.go(wid, lambda: self.begin(w))                    # no room now: the clock's next look starts it
        return self.store.wake_row(wid)

    # ── the thread
    def settle(self) -> None:
        """After a restart: a start that was under way when the process ended may have gone in. Said, never repeated."""
        for w in self.store.wakes(states=("starting",), most=500):
            w = self.store.mark(w["id"], state="unknown", said="the calendar restarted while it was starting", ended=now())
            self.say(w, "unknown", self.words()["unknown_why"], "error")

    def run(self, stop: threading.Event) -> None:
        settled = False
        while not stop.wait(TICK if settled else 1):
            try:
                if not settled:
                    self.settle()
                    settled = True
                self.look()
            except Exception as e:  # noqa: BLE001 — the clock never dies: it says what went wrong, and looks again
                self.trouble = f"{type(e).__name__}: {e}"[:300]
                log(f"the clock's look failed: {self.trouble}")


def notice(source_id: str, title: str, body: str, level: str, link: str) -> bool:
    """One line on the office's board; a refusal is logged with the board's words, and stops nothing."""
    doc = {"source": "calendar", "source_id": source_id, "title": title[:200], "body": body[:600], "level": level, "link": link}
    req = urllib.request.Request(BOARD, method="POST", headers={"content-type": "application/json"},
                                 data=json.dumps(doc, ensure_ascii=False).encode("utf-8"))
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        print(f"[calendar] the board refused «{source_id}»: HTTP {e.code} {e.read()[:200]!r}", file=sys.stderr, flush=True)
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f"[calendar] the board did not take «{source_id}»: {str(e)[:160]}", file=sys.stderr, flush=True)
    return False
