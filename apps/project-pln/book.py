"""book.py — every project as a book (DGO-4674; the owner in dgo103, 41:34: «ואז כאילו אני רואה ספר לכל פרויקט», and 41:53, a
journal that opens into the space and its pages are turned).

    GET /timeline/book?p=DGO                → the book: a page of this app (book.html), with no word of a project in it
    GET /timeline/book.json                 → the projects open to whoever asks
    GET /timeline/book.json?p=DGO           → one project: what it is, and its chapters (Plane's modules)
                          …&c=<chapter>     → the tasks of a chapter
                          …&t=<number>      → one task, as it is written
    GET /timeline/book.json?p=me            → what waits for whoever asks: the open tasks on his name, and for the DGO's owner those
                                              that wait on his word, first; a chapter for every project, and the first of them all
                                              for the desk he has in Sky City (`first`; DGO-4670)
    GET /.well-known/world.json             → world.v1: a book for every project, and how the app's floor in Sky City begins
                                              (apps/skycity/giving.py says what that is)

It reads what spans.py already keeps of every item, at the timeline's own pace: turning a page never costs Plane a read.

WHO SEES WHAT is Plane's own word. The browser carries Plane's session, and Plane is asked which projects that session is a member
of; those are the books that open, and no other says even that it exists. A guest of a project sees in Plane only what he wrote
himself, so its book does not open to him. The covers (world.json) carry the projects' names alone, and never a task: all of them to
the city's server, which is another container, and to a person's browser only his own.

WHO MAY ASK FROM ANOTHER PAGE: the world is a page of another address, so a browser lets it read an answer only where this says so
(`reader`): `p=me` alone, and the world of these DGOs alone, under the very console this app was asked through.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.request

PAGE, DATA, WELL_KNOWN = "/timeline/book", "/timeline/book.json", "/.well-known/world.json"
SESSION_NAME = os.environ.get("SESSION_COOKIE_NAME", "session-id")
SESSION = re.compile(r"(?:^|;\s*)" + re.escape(SESSION_NAME) + r"=([A-Za-z0-9_-]{8,256})\s*(?:;|$)")
MEMBER, HOLD, HELD = 15, 60, 256                           # the least role that sees a whole project · a session's answer is kept, seconds · sessions kept
KIND = {"started": "doing", "completed": "done", "cancelled": ""}       # Plane's groups; what is in no group of these waits
ORDER = {"doing": 0, "wait": 1, "done": 2}
NONE, TEXT, LENT = "none", 20_000, 24                      # the chapter of what is in no chapter · letters of one task · books a floor takes
ME, DESK = "me", 12                                        # the book of whoever asks: no project's key, those are in capitals · tasks told to his desk
OWNER = "בעלים"                                            # the label of what waits on the owner of the DGO, as «הקבוצה» counts it (apps/bs-group/cli.py)
URGENT = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
CONSOLE, WORLD = re.compile(r"[^.]+(?:\.[^.]+)?\.(console\..+)"), re.compile(r"https?://skycity(?:\.[a-z0-9-]+)?\.(console\..+)")
_roles: dict = {}                                          # a session's print → (until when, {project id: role})
_names: dict = {}                                          # …and → (until when, its person's id)


class Closed(Exception):
    """Nobody is signed in, or this is not his to read: `code` is what is answered."""

    def __init__(self, code: int, why: str):
        super().__init__(why)
        self.code = code


def _plane(base: str, path: str, cookie: str, kept: dict, read, now: float | None):
    """What Plane says of whoever holds this session, kept for a minute."""
    found, now = SESSION.search(cookie or ""), time.time() if now is None else now
    if not found:
        raise Closed(401, "sign in to Plane")
    key = hashlib.sha256(found[1].encode()).hexdigest()
    if key in kept and kept[key][0] > now:
        return kept[key][1]
    req = urllib.request.Request(base + path, headers={"Cookie": f"{SESSION_NAME}={found[1]}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            got = json.loads(r.read())
    except urllib.error.HTTPError as e:
        kept.pop(key, None)
        raise Closed(401 if e.code in (401, 403) else 503, "sign in to Plane" if e.code in (401, 403) else f"Plane answered {e.code}") from None
    except (OSError, ValueError) as e:
        raise Closed(503, f"Plane did not answer ({type(e).__name__})") from None
    said = read(got if isinstance(got, dict) else {})
    while len(kept) >= HELD:
        kept.pop(next(iter(kept)))
    kept[key] = (now + HOLD, said)
    return said


def rights(base: str, ws: str, cookie: str, now: float | None = None) -> dict:
    """{project id: role} of whoever holds this session, from Plane itself."""
    return _plane(base, f"/api/users/me/workspaces/{ws}/project-roles/", cookie, _roles, lambda d: {str(k): v for k, v in d.items() if isinstance(v, int)}, now)


def person(base: str, cookie: str, now: float | None = None) -> str:
    """His id in Plane; one that Plane did not say is nobody's, and nothing waits for it."""
    return _plane(base, "/api/users/me/", cookie, _names, lambda d: str(d.get("id") or ""), now)


def reader(origin: str, host: str) -> str:
    """The page that may read his own book from another address, as its browser names it, or "": Sky City of any of these DGOs, under
    the same console as this app (`plane.hp-laptop.console.<domain>`, and `skycity.portable-ubuntu.console.<domain>`)."""
    here, world = CONSOLE.fullmatch((host or "").split(",")[0].strip().lower()), WORLD.fullmatch((origin or "").lower())
    return origin if here and world and here[1] == world[1] else ""


def lines(raw: str) -> str:
    """What a person wrote, as lines: a paragraph is a line of its own, and an item of a list begins with a dot."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw or "")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?i)<li\b[^>]*>", "\n• ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|h[1-6]|ul|ol|tr|blockquote|pre)>", "\n", s)
    out = []
    for line in html.unescape(re.sub(r"<[^>]+>", "", s)).split("\n"):
        # an agent writes a description in markdown, and Plane keeps its signs as they were typed: they are not read aloud
        line = re.sub(r"^(?:[-*] )", "• ", re.sub(r"^(?:>\s*|#{1,6} )+", "", re.sub(r"\*\*|`", "", " ".join(line.split()))))
        if line == "•":                                    # the paragraph inside an item of a list: its dot waits for its words
            out.append(line)
        elif out and out[-1] == "•" and line:
            out[-1] = "• " + line
        elif line or (out and out[-1]):
            out.append(line)
    return re.sub(r"\n+(?=• )", "\n", "\n".join(x for x in out if x != "•")).strip()[:TEXT]


def _alive(k: dict):
    """(item, kind, its state's name) of every item a book tells of: what was cancelled or put away is not in it."""
    states = {s.get("id"): s for s in (k.get("states") or [])}
    for it in list(dict(k.get("items") or {}).values()):
        st = states.get(it.get("state")) or {}
        kind = KIND.get(st.get("group", ""), "wait")
        if kind and it.get("sequence_id") is not None and not it.get("archived_at") and not it.get("deleted_at") and not it.get("is_draft"):
            yield it, kind, st.get("name", "")


def _chapters_of(it: dict, known: dict) -> list:
    ids = [m if isinstance(m, str) else (m.get("module_id") or m.get("id")) for m in (it.get("module_ids") or [])]
    return [m for m in ids if m in known] or [NONE]


def _last(k: dict) -> str:
    """When anything in a project last moved: the books stand by it, on the shelf and on the floor."""
    return max((str(it.get("updated_at") or "") for it in list(dict(k.get("items") or {}).values())), default="")


def _day(value) -> str:
    return str(value or "")[:10]


def contents(k: dict, project: dict) -> dict:
    """A project's first pages. The chapters that move now come first, then those that wait, then the ones that were finished:
    whoever opens it reads where the story stands, and the end of the book is what is behind."""
    known = {m["id"]: m for m in (k.get("modules") or []) if m.get("id") and not m.get("archived_at")}
    rows: dict = {}
    for it, kind, _state in _alive(k):
        for m in _chapters_of(it, known):
            row = rows.setdefault(m, {"id": m, "name": " ".join(str((known.get(m) or {}).get("name") or "").split()), "doing": 0, "wait": 0, "done": 0, "at": ""})
            row[kind] += 1
            row["at"] = max(row["at"], str(it.get("updated_at") or ""))
    chapters = sorted(rows.values(), key=lambda r: r["at"], reverse=True)
    chapters.sort(key=lambda r: (r["id"] == NONE, 0 if r["doing"] else 1 if r["wait"] else 2))
    total = {kind: 0 for kind in ORDER}
    for _it, kind, _state in _alive(k):
        total[kind] += 1
    return {"key": project["key"], "name": project["name"], "about": project["about"], **total,
            "chapters": [{**r, "at": _day(r["at"])} for r in chapters]}


def _row(it: dict, project: dict, kind: str, state: str) -> dict:
    return {"n": it["sequence_id"], "ref": f"{project['key']}-{it['sequence_id']}", "name": " ".join(str(it.get("name") or "").split()), "kind": kind, "state": state}


def chapter(k: dict, project: dict, cid: str) -> list:
    """A chapter's tasks: what is in motion, what waits, and what was done, the last one touched first."""
    known = {m["id"]: m for m in (k.get("modules") or []) if m.get("id") and not m.get("archived_at")}
    got = [(it, kind, state) for it, kind, state in _alive(k) if cid in _chapters_of(it, known)]
    got.sort(key=lambda g: str(g[0].get("completed_at") or g[0].get("updated_at") or ""), reverse=True)
    got.sort(key=lambda g: ORDER[g[1]])
    return [_row(it, project, kind, state) for it, kind, state in got]


def _word(it: dict) -> bool:
    return any(isinstance(x, dict) and x.get("name") == OWNER for x in it.get("labels") or [])


def waiting(k: dict, me: str, owner: str = "") -> list:
    """(item, kind, its state's name) of what waits for him and is not done, as he should come to it: what waits on his word, where he is
    the owner (nobody puts his name on it: the label says it); then what is on his name, what has a day by its day, then by how urgent
    it was said to be, then the one that moved last."""
    got = [(it, kind, state) for it, kind, state in _alive(k) if kind != "done" and me
           and (me == owner and _word(it) or any(isinstance(a, dict) and str(a.get("id")) == me for a in it.get("assignees") or []))]
    got.sort(key=lambda g: str(g[0].get("updated_at") or ""), reverse=True)
    got.sort(key=_when)
    return got


def _when(g: tuple) -> tuple:
    return not _word(g[0]), _day(g[0].get("target_date")) or "9", URGENT.get(str(g[0].get("priority") or ""), 4)


def mine(q: dict, me: str, kept: dict, projects: dict, ws: str, owner: str = "") -> dict:
    """His own book: a chapter is a project, a page a task of it that waits for him."""
    open_, key = {pid: waiting(kept[pid], me, owner) for pid in projects}, (q.get("c") or [""])[0]
    if key:
        pid = next((i for i, p in projects.items() if p["key"] == key), None)
        if pid is None:
            raise Closed(404, "no such book for you")
        if not q.get("t"):
            return {"tasks": [_row(it, projects[pid], kind, state) for it, kind, state in open_[pid]]}
        got = task(kept[pid], projects[pid], int(q["t"][0]), ws)
        if got is None:
            raise Closed(404, "no such task in this book")
        return {"task": got}
    rows = [{"id": projects[pid]["key"], "name": projects[pid]["name"], "doing": sum(g[1] == "doing" for g in got), "wait": sum(g[1] == "wait" for g in got), "done": 0,
             "at": max(str(g[0].get("updated_at") or "") for g in got)} for pid, got in open_.items() if got]
    rows.sort(key=lambda r: r["at"], reverse=True)
    every = sorted(((*g, pid) for pid, got in open_.items() for g in got), key=lambda g: str(g[0].get("updated_at") or ""), reverse=True)
    every.sort(key=_when)
    return {"key": ME, "name": "", "about": "", **{kind: sum(r[kind] for r in rows) for kind in ORDER}, "chapters": [{**r, "at": _day(r["at"])} for r in rows],
            "first": [{**_row(it, projects[pid], kind, state), "due": _day(it.get("target_date")), "path": f"/{ws}/browse/{projects[pid]['key']}-{it['sequence_id']}/"} for it, kind, state, pid in every[:DESK]]}


def task(k: dict, project: dict, number: int, ws: str) -> dict | None:
    for it, kind, state in _alive(k):
        if it["sequence_id"] == number:
            ref = f"{project['key']}-{number}"
            who = [a.get("display_name") or a.get("first_name") or "" for a in (it.get("assignees") or []) if isinstance(a, dict)]
            return {"ref": ref, "name": " ".join(str(it.get("name") or "").split()), "kind": kind, "state": state, "who": [w for w in who if w],
                    "made": _day(it.get("created_at")), "due": _day(it.get("target_date")), "done": _day(it.get("completed_at")) if kind == "done" else "",
                    "text": lines(it.get("description_html") or "") or " ".join(str(it.get("description_stripped") or "").split())[:TEXT],
                    "path": f"/{ws}/browse/{ref}/"}
    return None


def page() -> bytes:
    """The book itself, in the DGO's language (its locale.json, as every app here reads it)."""
    try:
        with open(os.environ.get("PLANE_LOCALE_FILE") or "/registry/locale.json", encoding="utf-8") as f:
            english = json.load(f).get("active") == "en"
    except (OSError, ValueError, AttributeError):
        english = False
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "book.html"), "rb") as f:
        raw = f.read()
    return raw.replace(b'<html lang="he" dir="rtl">', b'<html lang="en" dir="ltr">', 1) if english else raw


def _his(cookie: str, kept: dict, projects: dict, base: str, ws: str) -> dict:
    roles = rights(base, ws, cookie)
    return {pid: p for pid, p in projects.items() if roles.get(pid, 0) >= MEMBER and pid in kept and not p.get("away")}


def covers(cookie: str, *, kept: dict, projects: dict, base: str, ws: str) -> dict:
    """The library as whoever asks may know of it. A person comes through the edge with his cookies, and is told of his own projects
    alone, as by book.json; the city's server asks from inside the network and carries none."""
    if cookie:
        try:
            projects = _his(cookie, kept, projects, base, ws)
        except Closed as e:
            if e.code != 401:
                raise
            projects = {}
    return world(kept, projects)


def answer(q: dict, cookie: str, *, kept: dict, projects: dict, base: str, ws: str, owner: str = "") -> dict:
    """What book.json answers whoever holds this session. `projects`: id → {"key", "name", "about", "away"}, as spans.py read them;
    `owner`: the id of the workspace's owner."""
    his = _his(cookie, kept, projects, base, ws)
    want = (q.get("p") or [""])[0]
    if not want:
        return {"books": [{"key": p["key"], "name": p["name"]} for pid, p in sorted(his.items(), key=lambda kv: _last(kept[kv[0]]), reverse=True)]}
    if want == ME:
        return mine(q, person(base, cookie), kept, his, ws, owner)
    pid = next((i for i, p in his.items() if p["key"] == want), None)
    if pid is None:
        raise Closed(404, "no such book for you")
    if q.get("t"):
        got = task(kept[pid], his[pid], int(q["t"][0]), ws)
        if got is None:
            raise Closed(404, "no such task in this book")
        return {"task": got}
    if q.get("c"):
        return {"tasks": chapter(kept[pid], his[pid], q["c"][0])}
    return contents(kept[pid], his[pid])


# ── the floor of «פרויקטים» in Sky City: a library ───────────────────────────────────────────────────────────────────────
def world(kept: dict, projects: dict) -> dict:
    """A book for every project, and the room they stand in: one comes out of the lift into an aisle of books on their stands, the
    project that moved last nearest to him, with the shelves behind them. Lengths are metres from the floor's middle: x to the lift, z to
    the south; t is where a face looks, 0 south."""
    books = [p for pid, p in sorted(projects.items(), key=lambda kv: _last(kept.get(kv[0]) or {}), reverse=True) if not p.get("away") and pid in kept][:LENT]
    pieces = [{"id": f"book-{p['key'].lower()}", "he": p["name"][:60], "en": p["name"][:60], "on": "book", "path": f"{PAGE}?p={p['key']}"} for p in books]
    floor = [{"i": "name", "p": "plaque", "x": -16.8, "z": 0, "t": 90},
             {"i": "desk", "p": "desk", "x": 12.4, "z": -5.2, "t": 90},
             {"i": "about", "p": "sheet", "x": 12.6, "z": 4.6, "t": 90, "text": "הספרייה\nכל ספר הוא פרויקט.\nנגיעה בספר פותחת אותו: פרקים, ובכל פרק המשימות שלו."}]
    for n, (p, b) in enumerate(zip(books, pieces)):        # two by two along the aisle, and those past the first rows stand behind them
        row, south = divmod(n, 2)
        back, place = divmod(row, 8)
        floor.append({"i": b["id"], "p": "book", "x": round(9.2 - 2.9 * place - 1.45 * back, 2), "z": (2.6 + 2.8 * back) * (1 if south else -1), "t": 180 if south else 0,
                      "path": b["path"], "name": b["he"]})
    for n in range(12):                                    # the walls of books
        x = round(9.4 - 2.2 * n, 2)
        floor += [{"i": f"shelf-n{n}", "p": "shelf", "x": x, "z": -11.2, "t": 0}, {"i": f"shelf-s{n}", "p": "shelf", "x": x, "z": 11.2, "t": 180}]
    for n, x in enumerate((6.4, -1.2, -8.8)):
        floor += [{"i": f"read-n{n}", "p": "armchair", "x": x, "z": -9.2, "t": 0}, {"i": f"lamp-n{n}", "p": "lamp", "x": x + 0.9, "z": -9.4, "t": 0},
                  {"i": f"read-s{n}", "p": "armchair", "x": x, "z": 9.2, "t": 180}, {"i": f"lamp-s{n}", "p": "lamp", "x": x + 0.9, "z": 9.4, "t": 0}]
    return {"schema": "world.v1", "pieces": pieces, "floor": floor}
