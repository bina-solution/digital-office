"""release — «גרסה חדשה» under «עדכונים» (DGO-3510, msg 4989): which version this DGO is on, the latest public release,
what that release changes (its release.json), and the choice the office made about it.

Read: /registry/version.json (scripts/version_fact.py: `git describe` of this DGO's HEAD, written at every move of it),
/registry/locale.json (the office's language: every word of the card and of a refusal here follows it, DGO-3486),
/registry/office.apps.json (an office on the release line — its version.json's origin is not the public repository —
links its release-request page where it has bs-group), and the public repository's latest release from GitHub's API,
no key: read only when a screen asks, kept 15 minutes (2 after a failure), an outage said in its own words with the
last answer kept. The release's asset release.json (scripts/release/manifest.py: the core, each base tree, each app)
is read once per tag. When the API refuses (403/429: its 60 keyless calls an hour per address are spent — the HP's one
address is shared by every app that asks GitHub), the release is read without it: github.com's /releases/latest
redirects to the tag, and the list is that tag's download address; when it was published is then not known.

Written: /data/release-choice.json — the office's choice («all»: everything the version brings · «chosen» with the apps
· «later»), by whom and when, the same one-record pattern as bs-group's release-approval.json. Applying it is not here:
scripts/follow.sh reads it (release_gate, DGO-3510 step 5b) — with settings.json's release.auto — and takes the version,
or the core and the chosen apps only, recorded as one commit that version.json then names as its «part».
"""
import calendar
import http.client
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

REGISTRY = os.getenv("AZG_REGISTRY") or "/registry"
DATA = os.getenv("AZARIA_GROUP_DATA") or "/data"
CHOICE = os.path.join(DATA, "release-choice.json")
#: the public repository every DGO takes its releases from (push-public.sh's remote)
REPO = os.getenv("AZG_RELEASE_REPO") or "bina-solution/digital-office"
API = (os.getenv("AZG_GITHUB_API") or "https://api.github.com").rstrip("/")
WEB = (os.getenv("AZG_GITHUB_WEB") or "https://github.com").rstrip("/")
TAG_AT = re.compile(r"/releases/tag/([^/?#]+)$")
ASSET = "release.json"                  # the name push-public.sh attaches it under
SCHEMA = "dgo.release.v1"
KEEP, KEEP_FAILED = 15 * 60, 2 * 60
CHOICES = ("all", "chosen", "later")
VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
APP_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
#: the Updates app's door on the office network (DGO-3844 step 3), and the schema of its facts
UPDATES = (os.getenv("AZG_UPDATES_URL") or "http://updates:8971").rstrip("/")
UPDATES_SCHEMA = "dgo.updates.v1"
UPDATES_STALE = 3 * 3600                # follow's cycle checks every 30 min: facts older than this are nobody's answer
UPDATES_AHEAD = 300                     # …and a check stamped further ahead than this is a clock gone wrong

_lock = threading.Lock()
#: at: the last try · read: the last answer · the answer kept through an outage, which `error` and `detail` name ·
#: asset: the release's list's address · listed: when the list was last tried
_seen = {"at": 0.0, "read": 0.0, "ok": False, "latest": None, "asset": "", "listed": 0.0, "manifest": None,
         "manifest_state": "", "error": "", "detail": ""}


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
    """A refusal in the office's language, as the card's words are."""
    return en if lang() == "en" else he


def vkey(v):
    """«0.4.0-rc.1» → an order where 0.3.12 < 0.4.0-rc.1 < 0.4.0 (a pre-release comes before its release)."""
    m = VERSION.match(str(v or ""))
    if not m:
        return None
    pre = m.group(4) or ""
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1,
            tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".") if x))


def _get(url, timeout=10, limit=2_000_000):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "dgo-azaria-group"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(limit).decode("utf-8"))


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None                                       # the redirect is the answer: never followed


def _where(url, timeout=10):
    """Where `url` sends its reader (its Location), not followed; "" when it answers in place."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "dgo-azaria-group"})
    try:
        with urllib.request.build_opener(_Stay).open(req, timeout=timeout):
            return ""
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e.headers.get("Location") or ""
        raise


def _keyless(where):
    """The latest release as the API would have said it, read without the API (neither address counts against its
    limit): its tag from github.com's /releases/latest redirect, its list at the tag's download address (a 404 there:
    no list attached). When it was published is not said here: "" (the teller waits from its first sight of it)."""
    loc = str(where("%s/%s/releases/latest" % (WEB, REPO)) or "")
    m = TAG_AT.search(loc)
    if not m:
        raise ValueError("github.com named no latest release (%r)" % loc[:120])
    tag = urllib.parse.unquote(m.group(1))
    return {"tag_name": tag, "name": tag, "html_url": "%s/%s/releases/tag/%s" % (WEB, REPO, tag), "published_at": "",
            "assets": [{"name": ASSET, "browser_download_url": "%s/%s/releases/download/%s/%s" % (WEB, REPO, tag,
                                                                                                    ASSET)}]}


def _manifest(url, tag, fetch):
    """(release.json, its state): «ok», «none» (the release has no such asset yet), «unreachable» (its download failed:
    tried again in 2 minutes, the list alone) or «unreadable» (it is not this release's list: tried again with the
    release, in 15 — a fast retry of a file that is wrong would spend GitHub's 60 keyless calls an hour)."""
    if not url:
        return None, "none"
    try:
        doc = fetch(url)
    except urllib.error.HTTPError as e:
        # read without the API, the list's address is a guess until the asset is attached: a 404 is «none», read again
        # with the release in 15 minutes, not every 2
        return None, ("none" if e.code == 404 else "unreachable")
    except (OSError, ValueError, urllib.error.URLError):
        return None, "unreachable"
    part = lambda rows: isinstance(rows, list) and all(isinstance(r, dict) and isinstance(r.get("id"), str)  # noqa: E731
                                                       and isinstance(r.get("files", 0), int) for r in rows)
    ok = isinstance(doc, dict) and doc.get("schema") == SCHEMA and vkey(doc.get("version")) == vkey(tag) \
        and part(doc.get("apps")) and part(doc.get("base")) and isinstance(doc.get("core"), dict)
    return (doc, "ok") if ok else (None, "unreadable")


class Refused(ValueError):
    """The Updates app refused a choice, with its reason (a choice follow would never read)."""


def _door(path="/api/updates", body=None, timeout=4):
    """The Updates app's door (DGO-3844 step 3, platform-base/updates/server.py): the facts the host's `dgo updates
    check` read — ONE reader of the public repository, by git — and the ONE choice follow reads. None when it does not
    answer: an office before step 3, or the door down; the card then reads GitHub and keeps its own record, as before.
    A choice it refuses → Refused, with its reason; any other failure of a POST → OSError, said, never a quiet fallback
    (a choice written beside a door that answers would be a second record)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(UPDATES + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            doc = json.loads(r.read(500_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            why = str((json.loads(e.read(20_000).decode("utf-8")) or {}).get("error") or "")
        except (ValueError, AttributeError, UnicodeDecodeError):
            why = ""
        if data is not None and e.code == 409:
            raise Refused(why or "refused") from None
        if data is not None:
            raise OSError("Updates answered %d%s" % (e.code, (": " + why) if why else "")) from None
        return None
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, UnicodeDecodeError):
        if data is not None:
            raise OSError("Updates did not answer") from None
        return None
    return doc if isinstance(doc, dict) else None


def _epoch(iso):
    try:
        return float(calendar.timegm(time.strptime(str(iso or ""), "%Y-%m-%dT%H:%M:%SZ")))
    except (ValueError, OverflowError):
        return 0.0


def _from_updates(facts, now):
    """The latest release as the Updates app read it (its facts, `_door`), in latest()'s shape; None when they are no
    facts (never read yet): GitHub is read then. Its list is counted from what runs HERE, so it is never «partial»."""
    if not isinstance(facts, dict) or facts.get("schema") != UPDATES_SCHEMA or not facts.get("checked_at"):
        return None
    age = now - _epoch(facts.get("checked_at"))
    if age > UPDATES_STALE or age < -UPDATES_AHEAD:
        return None     # nobody refreshes them (a check run once by hand, a follow that stopped), or a clock gone wrong
        #                 that would keep them fresh for ever: GitHub, as before
    tag, ok_at, err = str(facts.get("release") or ""), _epoch(facts.get("ok_at")), str(facts.get("error") or "")
    out = {"at": now, "read": ok_at, "ok": bool(ok_at) and not err, "latest": None, "asset": "", "listed": now,
           "manifest": None, "manifest_state": "", "error": "", "detail": ""}
    if vkey(tag) is not None:
        out["latest"] = {"tag": tag, "version": tag.lstrip("v"), "name": tag,
                         "url": "%s/%s/releases/tag/%s" % (WEB, REPO, tag), "at": str(facts.get("published_at") or "")}
        man = facts.get("manifest")
        if isinstance(man, dict) and str(man.get("version") or "").lstrip("v") == tag.lstrip("v") \
                and isinstance(man.get("apps"), list):
            out["manifest"], out["manifest_state"] = man, "ok"
        else:
            out["manifest_state"] = "unreadable" if facts.get("manifest_error") else "none"
    elif ok_at:
        out["error"] = "none"                                 # read, and the public repository has no release yet
    if err:                                                   # its last check failed: said, the last answer kept
        out.update(ok=False, error="unreachable", detail=err[:160])
    return out


def latest(now=None, get=None, want_list=True, where=None, facts=None):
    """The public repository's latest release as last read, read again when older than KEEP (KEEP_FAILED after a
    failure). Its list is read only for a DGO that shows it (`want_list`: not one on the release line). `where` reads a
    redirect (_where) for the read without the API. The Updates app's `facts`, where it gave them, ARE the answer."""
    now = now or time.time()
    upd = _from_updates(facts, now)
    if upd is not None:
        with _lock:
            _seen.update(upd)
            return dict(_seen)
    with _lock:
        s = _seen
        fetch = get or _get
        if s["at"] and now - s["at"] < (KEEP if s["ok"] else KEEP_FAILED):
            # the release is fresh; its list alone is read when it never was here, or its download failed 2 min ago
            if want_list and s["ok"] and s["latest"] and (s["manifest_state"] == "" or (
                    s["manifest_state"] == "unreachable" and now - s["listed"] >= KEEP_FAILED)):
                s["manifest"], s["manifest_state"] = _manifest(s["asset"], s["latest"]["tag"], fetch)
                s["listed"] = now
            return dict(s)
        try:
            try:
                rel = fetch("%s/repos/%s/releases/latest" % (API, REPO))
            except urllib.error.HTTPError as e:
                if e.code not in (403, 429):
                    raise
                try:                                      # its keyless limit is spent here: read it from github.com
                    rel = _keyless(where or _where)
                except (OSError, ValueError, urllib.error.URLError) as k:
                    raise ValueError("HTTP %s, and github.com: %s" % (e.code, getattr(k, "reason", k))) from k
            if not isinstance(rel, dict):
                raise ValueError("the latest release is no object")
            tag = str(rel.get("tag_name") or "")
            if vkey(tag) is None:
                raise ValueError("the latest release's tag is %r" % tag)
            info = {"tag": tag, "version": tag.lstrip("v"), "name": rel.get("name") or tag,
                    "url": rel.get("html_url") or "", "at": rel.get("published_at") or ""}
            asset = next((a for a in rel.get("assets") or [] if isinstance(a, dict) and a.get("name") == ASSET), {})
            url = str(asset.get("browser_download_url") or "")
            if s["latest"] and s["latest"]["tag"] == tag and s["manifest_state"] == "ok":
                doc, ms = s["manifest"], "ok"                 # a tag's list, once read, is that tag's: read once
            elif want_list:
                doc, ms = _manifest(url, tag, fetch)
                s["listed"] = now
            else:
                doc, ms = None, ""                            # nobody here shows it: never read
            s.update(at=now, read=now, ok=True, latest=info, asset=url, manifest=doc, manifest_state=ms, error="",
                     detail="")
        except urllib.error.HTTPError as e:
            if e.code == 404:                                 # the repository has no release at all yet
                s.update(at=now, read=now, ok=True, latest=None, manifest=None, manifest_state="", error="none",
                         detail="")
            else:
                s.update(at=now, ok=False, error="unreachable", detail="HTTP %s" % e.code)
        except (OSError, ValueError, urllib.error.URLError) as e:
            s.update(at=now, ok=False, error="unreachable", detail=str(getattr(e, "reason", e))[:160])
        return dict(s)


def _source_page():
    """Where this office's release-request page is (bs-group's), when it has one."""
    for a in (_read(os.path.join(REGISTRY, "office.apps.json"), {}) or {}).get("apps") or []:
        if a.get("app") == "bs-group" and a.get("alias"):
            return "/#/m/%s/release-request" % a["alias"]
    return ""


def state(now=None, get=None, where=None):
    """The card's state: «line» (this DGO takes its code from the release line, not from public releases — its origin is
    another repository than REPO), «waiting», «current», «unknown» (no version tag known here), «none» (no public
    release yet) or «unreadable» (GitHub never answered)."""
    mine = _read(os.path.join(REGISTRY, "version.json"))
    mine = mine if isinstance(mine, dict) and mine.get("commit") else None
    mk = vkey((mine or {}).get("version"))
    origin = str((mine or {}).get("origin") or "")
    # the HP, the Dell, vps1: they merge dgo-stable, and a public release is made FROM them — never offered TO them
    # (publishing tags the public copy, not this repository, so a version compare alone would)
    line = bool(origin) and origin.lower() != REPO.lower()
    door = _door()
    facts = (door or {}).get("facts")
    via = "updates" if _from_updates(facts, now or time.time()) is not None else "github"
    seen = latest(now, get, want_list=not line, where=where, facts=facts if via == "updates" else None)
    rel = seen["latest"]
    out = {"lang": lang(), "repo": REPO, "mine": mine, "latest": rel, "manifest": None, "manifest_state": "",
           "checked": seen["at"], "read": seen["read"], "error": seen["error"], "detail": seen["detail"],
           "next": "", "page": "", "choice": {}, "part": None, "via": via}
    if not line and rel is not None and mk is not None and mk > vkey(rel["version"]):
        line = True                                           # ahead of every public release: on the line, said or not
    if line:
        out["state"] = "line"
        base = "%d.%d.%d" % mk[:3] if mk else ""              # 0.4.0-rc.1 → the 0.4.0 it is the candidate of
        if base and ((rel is not None and vkey(base) > vkey(rel["version"])) or (rel is None and seen["read"])):
            out["next"] = base                                # …only while it is not out (and GitHub said so)
        out["page"] = _source_page()
    elif rel is None:                                         # the last answer was «no release yet», or none came
        out["state"] = "none" if seen["read"] else "unreadable"
    elif mk is None:
        out["state"] = "unknown"
    elif mk < vkey(rel["version"]):
        out["state"] = "waiting"
        out["manifest"], out["manifest_state"] = seen["manifest"], seen["manifest_state"]
        frm = vkey((seen["manifest"] or {}).get("from"))
        if out["manifest_state"] == "ok" and frm and frm != mk:
            # the list is from the version before the release, and this DGO skipped versions: the apps it lists are
            # not all that change here, so only «עדכן הכל» is offered
            out["manifest_state"] = "partial"
        # the choice follow acts on: of the card's own record and the Updates app's, the later one for this version
        # (follow's release_gate, choice_lines — the same rule, so the card never shows one and follow take another)
        mine_rec = _read(CHOICE, {}) or {}
        theirs = (door or {}).get("choice") or {}
        # (whole seconds, as choice_lines reads them; a stamp that is no positive number is no choice there either)
        recs = [r for r in (mine_rec, theirs) if isinstance(r, dict) and r.get("version") == rel["version"]
                and r.get("choice") in CHOICES and isinstance(r.get("at"), (int, float))
                and not isinstance(r.get("at"), bool) and r["at"] > 0]
        if recs:
            out["choice"] = max(recs, key=lambda r: (int(r["at"]), r is theirs))   # a tie: Updates', as follow
        # taken IN PART already (follow's release_build, version_fact's «part»): the core and these apps are in
        part = (mine or {}).get("part")
        if isinstance(part, dict) and part.get("version") == rel["version"]:
            out["part"] = part
    else:
        out["state"] = "current"                              # on it, or on a tag pushed before its release was made
    return out


def choose(body, by=""):
    """Record the office's choice about the waiting release. Only for the release that waits, and only its apps."""
    if not isinstance(body, dict):
        raise ValueError(said("הבחירה נשלחת כאובייקט", "The choice is sent as an object"))
    choice = body.get("choice")
    if choice not in CHOICES:
        raise ValueError(said("בחירה לא מוכרת: עדכן הכל, עדכן את הנבחרים או אחר כך",
                              "Unknown choice: update all, update the chosen ones, or later"))
    st = state()
    rel = st["latest"]
    if st["state"] != "waiting" or str(body.get("version") or "").lstrip("v") != rel["version"]:
        raise ValueError(said("אין גרסה שמחכה לבחירה הזו — המסך יתרענן", "No version waits for this choice — the "
                              "screen will refresh"))
    ids = [a.get("id") for a in ((st["manifest"] or {}).get("apps") or []) if not a.get("removed")]
    apps = body.get("apps") or []
    if choice == "chosen":
        if st["manifest_state"] != "ok":
            raise ValueError(said("לגרסה הזו אפשר רק «עדכן הכל»: רשימת היישומים שלה אינה כל מה שמשתנה כאן",
                                  "This version offers only «update all»: its list of apps is not all that changes here"))
        if not isinstance(apps, list) or not apps or not all(isinstance(a, str) and APP_ID.match(a) for a in apps):
            raise ValueError(said("לא נבחר אף יישום", "No app was chosen"))
        if any(a not in ids for a in apps):
            raise ValueError(said("יישום שנבחר אינו בגרסה הזו", "A chosen app is not in this version"))
        apps = [a for a in ids if a in apps]                  # the release's order, each once
    else:
        # «all» is EVERYTHING the version brings, whatever its list said (or whether it had one): applying it reads
        # the choice, never this list. «later» names none
        apps = []
    if st["via"] == "updates":
        # the ONE record, in the Updates app (DGO-3844 step 3): it decides on the facts its check read, as `dgo updates
        # choose` does; what it refuses is said with its reason, and nothing is written here beside it
        try:
            got = _door("/api/updates/choice", {"version": rel["version"], "choice": choice, "apps": apps, "by": by or ""})
        except Refused as e:
            raise ValueError(said("«עדכונים» לא רשם את הבחירה: %s" % e, "Updates did not record the choice: %s" % e)) from None
        except OSError as e:
            # a POST that timed out may have been written all the same (an fsync on a loaded host): what the door
            # holds now says which — this choice, or not this one
            held = ((_door() or {}).get("choice") or {})
            if (held.get("version"), held.get("choice"), held.get("apps")) == (rel["version"], choice, apps):
                return held
            raise ValueError(said("«עדכונים» לא ענה, וייתכן שהבחירה לא נרשמה (%s) — המסך יראה מה נרשם" % e,
                                  "Updates did not answer, and the choice may not be recorded (%s) — the screen will "
                                  "show what is" % e)) from None
        rec = (got or {}).get("choice")
        if not isinstance(rec, dict) or rec.get("version") != rel["version"]:
            raise ValueError(said("«עדכונים» ענה בלי הבחירה, והיא לא נרשמה", "Updates answered without the choice: "
                                  "it is not recorded"))
        return rec
    rec = {"version": rel["version"], "choice": choice, "apps": apps, "at": time.time(), "by": by or ""}
    os.makedirs(os.path.dirname(CHOICE) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".release-choice.", suffix=".tmp", dir=os.path.dirname(CHOICE) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.chmod(tmp, 0o644)                                  # mkstemp's 0600 would hide it from all but root
        os.replace(tmp, CHOICE)                               # two choices at once: the later one stands, whole
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return rec
