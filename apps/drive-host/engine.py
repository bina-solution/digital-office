"""drive-host — the computer's own folders as drives of «קבצים» (apps/drive/ENGINES.md, DGO-2683).

The owner, 2026-11-28: «the entire host main directory and the dgo folder within it should be accessible
in drive — its not an addon, its a shift from showing only sub data to being a full files app of the dgo
os». Two drives, declared in app.json (`engine.profiles`) and made at start — nobody connects anything:
  * `dgo`  «תיקיית DGO» — the DGO folder (the checkout), mounted at /roots/dgo;
  * `host` «התיקייה הראשית» — the host's main directory that holds it, mounted at /roots/host.
Each is a vault row of protocol `drive_host` (id `drive_host-<drive>`, no credential: the folder is this
engine's own mount). What a drive can do and its guards are hostfs.py's; this file serves them to the
generic `drive` app over drive-engine.v1 (engine_rpc.py) and has no screen of its own.

NOT THE DEFAULT. The protocol is not private: «קבצים»'s default drive stays the office storage's admin
profile, so apps and agents keep writing there. The rows say `first`, and «קבצים» lists them first.

ONLY THE OFFICE'S ADMIN. Both drives are declared `admin` (as drive-local marks a profile), and every op
asks «קבצים» who is acting (its /engine/whoami, the office storage's answer): a presented key must be an
admin profile's, and a request without one acts as the drive «קבצים» is bound to, which must be an
admin's. Not known — refused (503), never assumed.
"""
import hashlib
import json
import os
import re
import threading
import time

import requests
from flask import Flask, g, jsonify, request

import connections_client as cx
import engine_rpc
import hostfs
from engine_rpc import EngineError
from opsupport import AdapterError

_SENTRY_DSN = os.getenv("SENTRY_DSN")
if _SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=_SENTRY_DSN, environment=os.getenv("SENTRY_ENVIRONMENT", os.getenv("DEPLOYMENT_NAME", "production")),
                        release=os.getenv("SENTRY_RELEASE"), traces_sample_rate=0.0, send_default_pii=False)
    except Exception:  # never let telemetry break the app
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
APP_JSON = os.environ.get("DRIVE_HOST_APP_JSON", os.path.join(HERE, "app.json"))
DRIVE_URL = os.environ.get("DRIVE_URL", "http://drive:8975")
PROTOCOL = hostfs.PROTOCOL
with open(os.path.join(HERE, "provider.json"), encoding="utf-8") as _f:
    PROVIDER = json.load(_f)
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

app = Flask(__name__)


def office_lang():
    """«he» or «en» — the office's language from the compiled registry's locale.json (the file the console and
    every app read); «he» when it is absent or half-written. The drives' names follow it (DGO-3868)."""
    path = os.environ.get("OFFICE_LOCALE_FILE") or os.path.join(
        os.environ.get("DGO_REGISTRY_DIR") or "/registry", "locale.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return "he"
    code = str(doc.get("active") or "") if isinstance(doc, dict) else ""
    return code if code in ("he", "en") else "he"


# ── the declaration: app.json `engine.profiles`, one drive each ─────────────────────
def declared():
    """[{id, display_name, admin}] — DRIVE_HOST_ENGINE_PROFILES (the compiler's render of the same block, or a
    test's) before app.json; an invalid id is skipped, never guessed at."""
    raw = (os.environ.get("DRIVE_HOST_ENGINE_PROFILES") or "").strip()
    try:
        if raw:
            decl = json.loads(raw)
        else:
            with open(APP_JSON, encoding="utf-8") as f:
                decl = ((json.load(f).get("engine") or {}).get("profiles")) or []
    except (OSError, ValueError) as e:
        print("[drive-host] the declaration could not be read:", e, flush=True)
        return []
    lang = office_lang()
    out = []
    for p in decl if isinstance(decl, list) else []:
        pid = str((p or {}).get("id") or "").strip()
        if _ID.match(pid):
            name = str(p.get("display_name") or pid)
            name_en = str(p.get("display_name_en") or "").strip()
            out.append({"id": pid, "display_name": (name_en if lang == "en" and name_en else name),
                        "admin": bool(p.get("admin"))})
    return out


def _decl(drive_id):
    return next((d for d in declared() if d["id"] == drive_id), None)


# ── made at start: every declared drive has its vault row, and only those ───────────
def reconcile():
    """One idempotent pass → {created, kept, removed, errors}. Fixed ids make two workers' passes one."""
    rep = {"created": [], "kept": [], "removed": [], "errors": []}
    rows, err = cx.vault_instances()
    if err:
        rep["errors"].append(err)
        return rep
    decl = declared()
    ids = {d["id"] for d in decl}
    # first what is no longer declared (every drive_host row is this engine's own) — before anything is made,
    # so a stale row holding a drive's fixed id is gone when that id is asked for
    for r in rows:
        if r.get("account_hint") not in ids:
            cx.delete_instance(r["id"])
            rep["removed"].append(r["id"])
    have = {r.get("account_hint") for r in rows if r.get("account_hint") in ids}
    for d in decl:
        if d["id"] in have:
            rep["kept"].append(d["id"])
            row = next(r for r in rows if r.get("account_hint") == d["id"])
            if row.get("label") != d["display_name"]:
                # the declared name follows the office's language (DGO-3868): keep the vault row's label in step
                cx.rename_instance(row.get("id"), d["display_name"])
            continue
        body, status = cx.add_instance(PROTOCOL, d["display_name"], {"drive": d["id"]}, account_hint=d["id"],
                                       iid=f"{PROTOCOL}-{d['id']}")
        if 200 <= status < 300 or status == 409:          # 409: the other worker made it first
            rep["created"].append(d["id"])
        else:
            rep["errors"].append(f"{d['id']}: {(body or {}).get('error') or status}")
    return rep


_DONE = False
_NEXT_TRY = 0.0
_LOCK = threading.Lock()


def _provision():
    """Retried until the vault answers: on a cold start this engine is up before connections is."""
    global _DONE, _NEXT_TRY
    if _DONE or time.time() < _NEXT_TRY or not _LOCK.acquire(blocking=False):
        return
    try:
        rep = reconcile()
        _DONE = not rep["errors"]
        if rep["created"] or rep["removed"] or rep["errors"]:
            print(f"[drive-host] reconcile: {rep}", flush=True)
    except Exception as e:                                 # noqa: BLE001 — a reconciler never takes the service down
        print("[drive-host] reconcile deferred:", e, flush=True)
    finally:
        _NEXT_TRY = time.time() + 15
        _LOCK.release()


#: Headers only a RELAYED request carries — through the edge or another office's link door, which writes
#: `X-DGO-Office` on every request it relays (apps/dgo-extend/link-proxy.py). connections refuses an instance's
#: secret on the same list. «קבצים» calls this engine directly, with none of them.
_RELAYED_BY = ("X-Forwarded-For", "X-Forwarded-Host", "X-Real-Ip", "X-DGO-Office", "X-Dgo-Identity", "X-DGO-From")


@app.before_request
def _only_this_office():
    """The computer's folders are this office's own: a relayed request (a linked office, if anyone ever named
    this door in `serve.services`) is refused before anything is read."""
    via = next((h for h in _RELAYED_BY if request.headers.get(h)), "")
    if via:
        return jsonify({"ok": False, "error": "קבצי המחשב נפתחים רק מתוך הלשכה עצמה", "status": 403,
                        "kind": "profile"}), 403, {engine_rpc.ERROR_HEADER: "profile"}
    _provision()


# ── only the office's admin ─────────────────────────────────────────────────────────
_ADMIN_TTL = 30
_admin_seen = {}            # sha256(key) or "" -> (expires_at, is_admin)


def require_admin(key=None):
    """Raises unless «קבצים» says the one acting is an admin profile (with `key`: that key's profile; without:
    the profile of the drive it is bound to). Kept 30 seconds per key."""
    k = hashlib.sha256(key.encode()).hexdigest() if key else ""
    now = time.time()
    hit = _admin_seen.get(k)
    if hit and hit[0] > now:
        ok = hit[1]
    else:
        try:
            r = requests.get(DRIVE_URL + "/engine/whoami", timeout=(3, 10),
                             headers={engine_rpc.PROFILE_KEY_HEADER: key} if key else {})
            doc = r.json() if r.content else {}
        except (requests.RequestException, ValueError):
            raise EngineError("לא ניתן לוודא כרגע שהפונה הוא מנהל הלשכה — נסו שוב בעוד רגע", 503, "profile")
        if r.status_code == 401:
            raise EngineError((doc or {}).get("error") or "מפתח הפרופיל אינו תקף", 401, "profile")
        if r.status_code != 200 or not isinstance(doc, dict):
            raise EngineError("לא ניתן לוודא כרגע שהפונה הוא מנהל הלשכה — נסו שוב בעוד רגע", 503, "profile")
        ok = bool(doc.get("is_admin"))
        if len(_admin_seen) > 1000:
            _admin_seen.clear()
        _admin_seen[k] = (now + _ADMIN_TTL, ok)
    if not ok:
        raise EngineError("כונני המחשב פתוחים למנהל הלשכה בלבד", 403, "profile")


# ── the drives ──────────────────────────────────────────────────────────────────────
_drives = {}


def adapter_for(cid):
    inst = cx.get_instance(cid)
    if not inst:
        raise AdapterError(f"unknown connection {cid!r}", 404)
    d = _decl(inst.get("account_hint") or "")
    if not d:
        raise AdapterError("הכונן הזה אינו מוכרז יותר בלשכה", 404)
    ad = _drives.get(d["id"])
    if ad is None or ad.label != d["display_name"]:
        ad = _drives[d["id"]] = hostfs.HostDrive(d["id"], d["display_name"])
    return ad


class Engine:
    def ops(self):
        return {**PROVIDER, "service": "drive-host", "routes": [],
                "protocols": {PROTOCOL: {"private": False}},
                "engines": [{"id": PROTOCOL, "app": "drive", "name": "קבצי המחשב", "icon": "server",
                             "private": False, "creates_profiles": False,
                             "description": "התיקיות האמיתיות של המחשב — תיקיית DGO והתיקייה הראשית שמחזיקה אותה. "
                                            "מוכרזות בלשכה ונפתחות למנהל בלבד."}],
                "providers": []}

    def adapter(self, cid):
        if not g.get("host_admin_ok"):
            require_admin(None)
        return adapter_for(cid)

    def as_error(self, e):
        if isinstance(e, AdapterError):
            return EngineError(e.message, e.status, "adapter")
        if isinstance(e, PermissionError):
            return EngineError("אין הרשאה לפריט הזה במחשב", 403, "adapter")
        if isinstance(e, FileNotFoundError):
            return EngineError("הפריט אינו קיים", 404, "adapter")
        if isinstance(e, FileExistsError):
            return EngineError("כבר יש פריט בשם הזה", 409, "adapter")
        if isinstance(e, OSError):
            return EngineError("הפעולה לא הצליחה במחשב (שגיאת מערכת קבצים)", 500, "adapter")
        return None

    def check_key(self, cid, key):
        require_admin(key)
        g.host_admin_ok = True

    def accounts(self, instances):
        """The rows of `drive_host`, in a person's words: the declared name, admin-only, listed first, and a
        drive whose folder is not mounted (or no longer declared) says so instead of looking healthy."""
        out = []
        for inst in instances:
            if inst.get("protocol") != PROTOCOL:
                continue
            hint = inst.get("account_hint") or ""
            d = _decl(hint)
            row = dict(inst, engine=PROTOCOL, is_private=False, app="drive", profile_id=hint,
                       is_admin=True, admin_only=True, first=True, default=False)
            if not d:
                row.update(status="needs_action", reason="הכונן הזה אינו מוכרז יותר בלשכה")
            else:
                row["label"] = d["display_name"]
                why = hostfs.HostDrive(d["id"], d["display_name"]).probe()
                if why:
                    row.update(status="needs_action", reason=why)
            out.append(row)
        return out

    def connect(self, b):
        return {"error": "כונני המחשב מוכרזים בלשכה ונוצרים מעצמם — אין מה לחבר כאן"}, 400

    def disconnect(self, cid):
        return {"error": "כונן של המחשב מוכרז בלשכה (apps/drive-host/app.json) — הוא אינו מנותק מכאן"}, 400


ENGINE = Engine()
app.register_blueprint(engine_rpc.blueprint(ENGINE))


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "drives": {d["id"]: os.path.isdir(os.path.join(hostfs.ROOTS_DIR, d["id"]))
                                               for d in declared()}})
