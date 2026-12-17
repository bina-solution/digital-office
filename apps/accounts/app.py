"""accounts — «חשבונות»: the office's accounts, each linked to the entity it is (msg 1980, DGO-2632).

The owner, msg 1980: «ביישום חשבונות לשכה זה רק השם משתמש בלשכה וקישור לישות והרשאות לישומים ופיצרים בישומים» — and
everything about the person (mail, phone, Telegram, Google) is kept in «ישויות». So an account here is:

  * its user name, its role and its ways in — the office's sign-in's (forward-auth), read, never copied (office.py);
  * the entity it is — this app's one record (store.py), with the role an invitation is to carry;
  * the person — «ישויות»' (office.py asks it).

What this app never does: keep a password, send a code, make or change a sign-in. Those stay the sign-in's — its
members page and the office's shell (`dgo accounts invite|telegram` hand over to `dgo forward-auth …`, hooks/cli).

Who may call (the office's one door for a Python app, platform-base/forward-auth/signin.py): its own CLI on loopback;
a service with ACCOUNTS_API_TOKEN; a person who is an admin of the office — the screen, its reads, and the links it
changes (`person_writes`, JSON only); an admin of the herd through the link's door (the owner's phone, DGO-2135).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse

import office
import store

sys.path.insert(0, "/opt/dgo")                              # the office's door, built into the image (Dockerfile)
import signin  # noqa: E402

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
TOKEN = os.environ.get("ACCOUNTS_API_TOKEN", "")


class _Under:
    """`path in it`: the screen's own files and everything under the given prefixes."""

    def __init__(self, exact: set[str], prefixes: tuple[str, ...]):
        self.exact, self.prefixes = exact, prefixes

    def __contains__(self, path) -> bool:
        return path in self.exact or any(str(path).startswith(p) for p in self.prefixes)


PERSON_READS = _Under({"/", "/app.css", "/app.js"}, ("/api/", "/u/"))
PERSON_WRITES = _Under(set(), ("/api/accounts/",))
WORDS = signin.Words(
    title="חשבונות",
    no_grant="«חשבונות» פתוחה למנהלי הלשכה. מנהל יכול לפתוח לך אותה.",
    no_session="הכניסה שלך ללשכה לא אומתה. «חשבונות» נפתחת מתוך הלשכה, למי שמחובר אליה.",
    api_no_grant="«חשבונות» is read and changed by the office's admins",
    api_no_session="accounts answers its own CLI and a caller with its token")
SIGNIN = signin.SignIn(os.environ.get("ACCOUNTS_WHOAMI_URL", signin.WHOAMI_URL))

app = FastAPI(title="accounts", docs_url=None, redoc_url=None, openapi_url=None)
app.middleware("http")(signin.door(SIGNIN, token=lambda: TOKEN, loopback_env="ACCOUNTS_TRUST_LOOPBACK",
                                   person_reads=PERSON_READS, person_writes=PERSON_WRITES, words=WORDS))


@app.on_event("startup")
def _startup() -> None:
    store.init()


def _err(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


def _actor(request: Request) -> str:
    """Who made the change, from what proved it: the admin the door let in, a service with the token, or the CLI."""
    person = request.scope.get("dgo.person")
    if person:
        return f"{person} (המסך)"
    if signin.bearer_ok(request.headers.get("authorization"), TOKEN):
        said = (request.headers.get("x-actor") or "").strip()[:40]
        return f"service:{said}" if said else "service"
    return "cli"


async def _body(request: Request) -> dict | JSONResponse:
    """A change is JSON or nothing — the media type exactly (entities/app.py says why)."""
    ctype = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if ctype != "application/json":
        return _err("a change is sent as JSON (content-type: application/json)", 415)
    try:
        body = await request.json()
    except ValueError:
        return _err("the body is not JSON")
    return body if isinstance(body, dict) else _err("the body is a JSON object")


def _entity_of():
    """An entity per id, asked once per answer (a roster of a few people names each entity once)."""
    seen: dict = {}

    def get(eid: str):
        if eid not in seen:
            try:
                seen[eid] = office.entity(eid)
            except office.Unreachable:
                seen[eid] = {"id": eid, "name": "", "unreachable": True}
        return seen[eid]
    return get


def _roster() -> dict:
    try:
        fa = office.signin()
        out = office.roster(fa, store.listing(), _entity_of())
        out["signin"] = {"ok": True}
    except office.Unreachable as e:
        # the links are still this app's to show; what the sign-in would add is said missing, never guessed
        out = office.roster({}, store.listing(), _entity_of())
        out["signin"] = {"ok": False, "said": str(e)}
    return out


# ── the screen ───────────────────────────────────────────────────────────────────────────────────────
@app.get("/")
def screen():
    return FileResponse(STATIC / "index.html")


@app.get("/u/{name}")
def screen_at(name: str):
    """A link to one account's card opens the screen there (G83)."""
    return FileResponse(STATIC / "index.html")


@app.get("/app.css")
def css():
    return FileResponse(STATIC / "app.css", media_type="text/css")


@app.get("/app.js")
def js():
    return FileResponse(STATIC / "app.js", media_type="text/javascript")


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "accounts"}


# ── accounts.v1 ──────────────────────────────────────────────────────────────────────────────────────
@app.get("/api/accounts")
async def api_list():
    return await run_in_threadpool(_roster)


@app.get("/api/accounts/{name}")
async def api_get(name: str):
    got = await run_in_threadpool(_roster)
    for a in got["accounts"]:
        if a["name"] == name:
            return dict(a, roads=got["roads"], signin=got["signin"])
    return _err(f"no account {name} in this office", 404)


@app.put("/api/accounts/{name}")
async def api_put(name: str, request: Request):
    """The account's entity and the role its invitation is to carry; the entity must be a person «ישויות» knows."""
    b = await _body(request)
    if isinstance(b, JSONResponse):
        return b
    eid = b.get("entity")
    if eid is not None and (not isinstance(eid, str) or eid and not store.ENTITY.match(eid)):
        return _err("entity: an entity's id (ent_…), or \"\" to unlink")   # never a URL's text (the second reader)
    if eid:
        try:
            ent = await run_in_threadpool(office.entity, str(eid))
        except office.Unreachable as e:
            return _err(f"«ישויות» did not answer, so the link was not made: {e}", 503)
        if ent is None:
            return _err(f"«ישויות» has no entity {eid}", 404)
        if ent.get("kind") != "person":
            return _err(f"{ent.get('name') or eid} is not a person: an account is a person's", 400)
    try:
        return await run_in_threadpool(store.put, name, eid, b.get("role"), actor=_actor(request))
    except store.Refused as e:
        return _err(str(e))


@app.delete("/api/accounts/{name}")
async def api_remove(name: str, request: Request):
    """The link only: the account's sign-in stays as it is."""
    try:
        await run_in_threadpool(store.remove, name, actor=_actor(request))
    except LookupError:
        return _err(f"no link for {name}", 404)
    return {"ok": True}


@app.get("/api/people")
async def api_people(q: str = ""):
    try:
        return {"people": await run_in_threadpool(office.people, q)}
    except office.Unreachable as e:
        return _err(f"«ישויות» did not answer: {e}", 503)


@app.get("/api/events")
async def api_events(name: str = "", limit: int = 50):
    return {"events": await run_in_threadpool(store.events, name, limit)}
