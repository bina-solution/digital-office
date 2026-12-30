"""release — what the Updates app offers, for Azaria in the group (DGO-4559, the owner's msg 9045: «כל מה שקשור לעדכונים
צריך לעבור מעזריה בקבוצה ליישום עדכונים … ושעזריה בקבוצה רק יתממשק איתו כדי להמשיך את הצעת העדכון בזמן אמת בקבוצה»).

One read, of one door: GET http://updates:8971/api/updates → `offer` (platform-base/updates/updates.py offer(): is there a
version, does it wait, install by itself or run here, what it changes, the choice made) and `settings` (`tell`: is the
group told). Nothing about a version is decided, read from the public repository or recorded here: the version, the
choice, «לעדכן בלי לשאול», the history and the settings are Updates' own (its screen «עדכונים» in the console).

`handover()`: what this app kept until DGO-4559 — «לעדכן בלי לשאול» in its settings.json (release.auto) — is given to
Updates once, and only where nobody has set it there.

Also here, for the rest of this app: the office's language (locale.json, DGO-3486) and `said`, a refusal in it.
"""
import http.client
import json
import os
import re
import urllib.error
import urllib.request

REGISTRY = os.getenv("AZG_REGISTRY") or "/registry"
#: the public repository every DGO takes its releases from: a version's page there
REPO = os.getenv("AZG_RELEASE_REPO") or "bina-solution/digital-office"
WEB = (os.getenv("AZG_GITHUB_WEB") or "https://github.com").rstrip("/")
UPDATES = (os.getenv("AZG_UPDATES_URL") or "http://updates:8971").rstrip("/")
VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
STATES = ("unread", "none", "unknown", "line", "patch", "waiting", "current")


def _read(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def lang():
    return "en" if str((_read(os.path.join(REGISTRY, "locale.json"), {}) or {}).get("active") or "he")[:2] == "en" \
        else "he"


def said(he, en):
    """A refusal in the office's language, as the screen's words are."""
    return en if lang() == "en" else he


def vkey(v):
    """«0.4.6» → an order; None for anything that is no published version."""
    m = VERSION.match(str(v or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def _door(path="/api/updates", body=None, timeout=5):
    """The Updates app's answer; None when it gave none (an office without it, the door down, no JSON)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(UPDATES + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            doc = json.loads(r.read(1_000_000).decode("utf-8"))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def state():
    """What the group is told, from Updates' own words: {state, version, url, running, in_part, published_at, list,
    choice, hold, failed, tell}. `unread` when Updates gives no fresh answer: nothing is told then."""
    doc = _door() or {}
    off = doc.get("offer") if isinstance(doc.get("offer"), dict) else {}
    st = off.get("state") if off.get("state") in STATES else "unread"
    v = off.get("version") if vkey(off.get("version")) else None
    if v is None and st not in ("none", "unread"):
        st = "unread"
    tell = (doc.get("settings") or {}).get("tell") if isinstance(doc.get("settings"), dict) else None
    return {"state": st, "version": v, "url": "%s/%s/releases/tag/v%s" % (WEB, REPO, v) if v else "",
            "running": off.get("running"), "in_part": bool(off.get("in_part")), "repo": REPO,
            "published_at": off.get("published_at"), "list": off.get("list") if isinstance(off.get("list"), dict) else None,
            "choice": off.get("choice") if isinstance(off.get("choice"), dict) else {},
            "auto": bool((doc.get("settings") or {}).get("auto")) if isinstance(doc.get("settings"), dict) else False,
            "hold": str(off.get("hold") or ""), "failed": off.get("failed"), "tell": tell is not False}


def handover(auto):
    """This app's old «לעדכן בלי לשאול», given to Updates: only a value that was switched on is worth giving (off is
    Updates' own default). → given, or there was nothing to give; False when Updates did not answer (asked again)."""
    if auto is not True:
        return True
    return _door("/api/updates/settings", {"auto": True, "adopt": True, "by": "azaria-group"}) is not None
