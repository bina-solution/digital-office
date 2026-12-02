"""restic's REST backend (v2), served by data-management and written through the generic drive (DGO-1513).

WHAT IT IS

    restic talks to  rest:http://<run>:<token>@data-management:8080/repo/<target>/  and every object
    it writes lands as a file in a files app the owner picked: an office, an engine, an account, a
    folder (context/private/docs/office-backup.md §3.3). The folder holds restic's own local layout

        config  keys/<id>  locks/<id>  snapshots/<id>  index/<id>  data/<first 2 hex>/<id>

    so a copy of it downloaded by hand opens with `restic -r <folder>` and nothing of DGO.

    Every call goes to the generic drive's HTTP API (apps/drive/ENGINES.md «For backup»), never to an
    engine, so a target on drive-local and a target on drive-google are one code path.

A FOLDER ON THIS OFFICE'S OWN DISK

    An office that runs no files app (the Dell: herd.yaml places the drive on the HP alone) keeps a store
    as a plain folder: a target `{path: <FOLDER_ROOT>/<name>, append_only, link…}`, served by this office's
    own data-management. Only the six storage calls differ (`Folder` beside `Drive`, `open_store`); every
    request is handled as above, by the same code, with the same refusals. The folder lies under ONE root
    inside data-management's own data (FOLDER_ROOT, data/data-management/state/backups), never anywhere
    else on the machine; a write is whole before it is visible (a temp file beside it, fsynced, then
    renamed), never over a name that exists; the folder IS restic's local layout, so `restic -r <path>`
    opens it with nothing of DGO.

WHAT IT REFUSES

    - A request without the token of a run opened here for THIS target: 401. data-management's API
      has no caller check of its own (SSO is at Traefik only), and any container on traefik-network,
      n8n included, could otherwise read or write a repository. A token exists only in this process,
      for the run that opened it; nothing here mints one over HTTP.
    - An object whose name is not the sha256 of its bytes: 400. Every restic file except `config` is
      named by its own hash, so the write is checked whole before the drive makes it visible.
    - A second write of a name: 403, as restic's rest-server answers, unless the same object is
      already there (a retry of a write whose answer was lost). A name or kind restic never uses:
      404, before the drive is asked anything.
    - A run whose target changed since it opened (folder, account, append_only): 401. Two targets
      whose folders overlap on one account: the targets file is refused whole.
    - On an append-only target (the herd store): every delete except locks/, 403. No office can erase
      its own copies; `forget` and `prune` run only where the target is not append-only.
    - A write that would leave less than MIN_FREE where the store's bytes go: 507, with a line on this
      service's log. Measured where it can be: a folder's disk (statvfs), a files app that reports a
      ceiling (its /api/storage `limit`). A lock is never refused for it: every read (check, restore)
      needs one, and a store at its floor must still be read.

THE HERD STORE: ANOTHER OFFICE'S RUNS, OVER THE LINK (DGO-1523, slice 3)

    A target may be GIVEN to one linked office (`link: <office>`, append-only always): that office
    opens a run on it at POST /api/repo-runs, through this office's link door (`backup-store`, a door
    with no tile whose paths are /repo/ and /api/repo-runs, DGO-945), with a proof made with the pair's
    own secret (link_proof.py). The answer is the run's token and whether the repository exists. Every
    /repo call of that run must come through the same link (`x-dgo-office`); the run is closed with its
    own token at DELETE /api/repo-runs. Nothing else is opened over the link, and a refusal is one
    401 whatever its reason (the reason goes to this office's log).

    The office that backs up declares the other end as a REMOTE target: `{remote: <the door's
    address>, target: <the store's target id>, link: <the store's office>}`. It is not served here
    (/repo answers 401 for it); backup_run.py asks the store over the link.

    The door delivers to the name in the capability's endpoint, `data-management`. On an engine two
    offices share, that bare name answers for both, so the herd store's office runs alone on its engine
    (the HP does); a door that delivers to a container name is the link's own item, for every door.

    Until a run opens a token, /repo answers 401 to everyone.
"""
from __future__ import annotations

import base64
import errno
import hashlib
import hmac
import io
import json
import os
import pathlib
import re
import secrets
import stat as _stat
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse

import link_proof as LINK

# ── what restic sends ───────────────────────────────────────────────────────────────────────────
KINDS = ("data", "keys", "locks", "snapshots", "index")
_NAME = re.compile(r"[0-9a-f]{64}")      # always .fullmatch: `^…$` lets a name with a trailing \n through
V2 = "application/vnd.x.restic.rest.v2"
# restic's largest pack is 128 MiB (--pack-size); anything much larger is not restic.
MAX_OBJECT = int(os.environ.get("DATA_REPO_MAX_OBJECT") or 160 * 1024 * 1024)
# A run's token lives while the run is busy: each admitted call extends it by RUN_IDLE, never past
# RUN_MAX from the opening. A first backup over a slow uplink may take a day; a forgotten token is a
# door left open, so an idle one closes in hours.
RUN_IDLE = float(os.environ.get("DATA_REPO_RUN_IDLE") or 2 * 3600)
RUN_MAX = float(os.environ.get("DATA_REPO_RUN_MAX") or 72 * 3600)
# the folder mark (drive-local's `system`): the holding office leaves a marked folder out of its own
# backup, and a person cannot rename, move or delete it from the drive's screen
SYSTEM_MARK = "data-management"
# Every folder target ({path}) lies under this one root, inside data-management's own data (its state dir,
# data/data-management/state): a targets file cannot point a store anywhere else on the machine.
FOLDER_ROOT = pathlib.PurePosixPath(os.environ.get("DATA_REPO_FOLDER_ROOT")
                                    or pathlib.PurePosixPath(os.environ.get("DATA_STATE_DIR", "/state")) / "backups")
# The store's floor: no write may leave less free than this where its bytes go. A folder's disk is the holding
# office's own system disk (the Dell's /: its engine, its images, its databases), so more is kept than the 2 GB a
# run keeps for its own staging (backup_run.MIN_FREE).
MIN_FREE = int(os.environ.get("DATA_REPO_MIN_FREE") or 5 * 1024 ** 3)
# a files app's free room is asked at most once a minute per account, and every write since counts against it
ROOM_TTL = 60.0

# ── targets ─────────────────────────────────────────────────────────────────────────────────────
#
# A target is where one repository lives. They are written by the screen that picks them (ob-9);
# until then by hand, into the service's own store — data/data-management/state (its old volume
# data_management_state only where the office still waits on the move). The file is read on every request, so a change
# needs no restart, and a malformed file is a 503 naming itself, never a guess.
#
# `url` is the files app's generic API, written by whoever picks the target, from the compiled
# registry. There is no default: the platform does not name the app it writes through (G33).
_TARGET_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_CONN_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")


def _targets_file() -> pathlib.Path:
    return pathlib.Path(os.environ.get("DATA_REPO_TARGETS")
                        or pathlib.Path(os.environ.get("DATA_STATE_DIR", "/state")) / "backup-targets.json")


def _clean_folder(folder) -> str:
    """'/גיבויים/exampleu' as the drive itself will resolve it — each segment NFC and trimmed (drive-local's
    split_path) — absolute, no empty, '.', '..' or backslash segment, and never the drive's root."""
    if not isinstance(folder, str) or not folder.startswith("/") or "\\" in folder or "\x00" in folder:
        raise ValueError(f"folder {folder!r} must be an absolute path with no backslash")
    segs = [unicodedata.normalize("NFC", s).strip() for s in folder.strip("/").split("/")]
    if not segs or any(s in ("", ".", "..") for s in segs):
        raise ValueError(f"folder {folder!r} is not a clean path below the drive's root")
    return "/" + "/".join(segs)


# one segment of a folder target's path, and of every path a Folder is asked: a plain name, never `.`/`..`
_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _clean_path(tid: str, path) -> str:
    """A folder target's place: an absolute path BELOW FOLDER_ROOT (never the root itself), each segment a plain
    name. Raises ValueError."""
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError(f"target {tid}: path must be an absolute path under {FOLDER_ROOT}")
    try:
        rel = pathlib.PurePosixPath(path).relative_to(FOLDER_ROOT)
    except ValueError:
        raise ValueError(f"target {tid}: path must lie under {FOLDER_ROOT}") from None
    if not rel.parts or not all(_SEGMENT.fullmatch(s) for s in rel.parts):
        raise ValueError(f"target {tid}: path must be a folder below {FOLDER_ROOT}, each segment a plain name")
    return str(FOLDER_ROOT / rel)


_SLOT = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_REMOTE_KEYS = {"remote", "target", "link", "nightly_utc", "limit_upload_kib", "cpus"}
# The upload cap a target may name, in KiB/s (`limit_upload_kib`, restic's --limit-upload on the backup run from
# this office; backup_run.LIMIT_UPLOAD_KIB when it names none): under the least a day carries about 5 GiB, and over the
# most (10 GiB/s) no path an office backs up over is that wide — either is a typo, not a choice, and a number restic
# cannot read would fail every night. A whole number: restic reads no fraction, and it goes on the helper's command line.
LIMIT_UPLOAD_MIN_KIB = 64
LIMIT_UPLOAD_MAX_KIB = 10 * 1024 * 1024
# The CPU share a target may name for its backup's helper (`cpus`, docker's --cpus; backup_run.cpu_share, a quarter of
# the host's cores, when it names none): a number of CPUs, a fraction or whole. Under CPUS_MIN a night's backup
# crawls, and over CPUS_MAX the share restrains nothing: either is a typo more likely than a choice. A share over the
# host's own cores, which the engine would refuse, is run at the host's cores (backup_run.run).
CPUS_MIN = 0.1
CPUS_MAX = 4.0
_MIRROR_KEYS = {"remote", "target", "link"}


def cpus_ok(value) -> bool:
    """Is `value` a CPU share a target may name: a number (never true/false, never a string) from CPUS_MIN to
    CPUS_MAX? NaN and the infinities are outside it."""
    return type(value) in (int, float) and CPUS_MIN <= value <= CPUS_MAX


def _plain_address(tid: str, field: str, value) -> str:
    url = str(value or "").rstrip("/")
    u = urllib.parse.urlsplit(url)
    # `@` anywhere in the authority: credentials have no place here (an empty user name passes a
    # `username` check), and an error that names the address would print them
    if u.scheme not in ("http", "https") or not u.hostname or u.query or u.fragment or "@" in u.netloc:
        raise ValueError(f"target {tid}: {field} is not a plain http(s) address")
    return url


def _link_office(tid: str, value) -> str:
    if not isinstance(value, str) or not LINK.OFFICE_RE.fullmatch(value):
        raise ValueError(f"target {tid}: link must be an office id as the link names it")
    return value


def check_target(tid: str, t) -> dict:
    """One target, validated. Raises ValueError.

    A store here: {url, connection_id, folder, append_only} on a files app, or {path, append_only} — a folder of
    this office's own disk, under FOLDER_ROOT (+ link: the office it is given to over the link, append-only
    always; + nightly_utc). A store on another office: {remote, target, link} (+ nightly_utc): the door's
    address, the store's own target id, the office that keeps it. Either kind of store this office backs up into
    may say `limit_upload_kib`: the cap on its backup's upload, a whole number of KiB/s from LIMIT_UPLOAD_MIN_KIB to
    LIMIT_UPLOAD_MAX_KIB (backup_run.LIMIT_UPLOAD_KIB when it says none), and `cpus`: its helper's CPU share, a number
    from CPUS_MIN to CPUS_MAX (backup_run.cpu_share when it says none). A store kept for another office, or a mirror,
    says neither: nothing of this office's is uploaded into it from here.

    A MIRROR (a client's office, DGO-1523): a store here may say `mirror_to: <office>` — that one linked office
    may READ it over the link, never write (the client's own backups land in it); and a store here may say
    `mirror: {remote, target, link}` — it is filled only by pulling that office's `mirror_to` target
    (mirror.py), append-only always, and no backup of this office runs into it."""
    if not _TARGET_ID.fullmatch(tid or ""):
        raise ValueError(f"target id {tid!r} must be lowercase letters, digits and dashes")
    if not isinstance(t, dict):
        raise ValueError(f"target {tid}: not an object")
    slot = t.get("nightly_utc")
    if slot is not None and not (isinstance(slot, str) and _SLOT.fullmatch(slot)):
        raise ValueError(f"target {tid}: nightly_utc must be HH:MM (UTC)")
    limit = t.get("limit_upload_kib")
    if limit is not None and not (type(limit) is int and LIMIT_UPLOAD_MIN_KIB <= limit <= LIMIT_UPLOAD_MAX_KIB):
        raise ValueError(f"target {tid}: limit_upload_kib must be a whole number of KiB/s, "
                         f"{LIMIT_UPLOAD_MIN_KIB} to {LIMIT_UPLOAD_MAX_KIB}")
    cpus = t.get("cpus")
    if cpus is not None and not cpus_ok(cpus):
        raise ValueError(f"target {tid}: cpus must be a number of CPUs, {CPUS_MIN:g} to {CPUS_MAX:g}")
    if "remote" in t:
        if set(t) - _REMOTE_KEYS:
            raise ValueError(f"target {tid}: a remote target has remote, target, link, nightly_utc, "
                             f"limit_upload_kib and cpus only")
        url = _plain_address(tid, "remote", t.get("remote"))
        if urllib.parse.urlsplit(url).path not in ("", "/"):
            raise ValueError(f"target {tid}: remote is the store's door, with no path")
        store = t.get("target")
        if not isinstance(store, str) or not _TARGET_ID.fullmatch(store):
            raise ValueError(f"target {tid}: target must be the store's own target id")
        out = {"remote": url, "target": store, "link": _link_office(tid, t.get("link"))}
    else:
        if "path" in t:
            # a folder of this office's own disk: its place is the path alone, never also a files app's
            if {"url", "connection_id", "folder"} & set(t):
                raise ValueError(f"target {tid}: a folder on this office's disk has a path, "
                                 f"not a files app's url, connection_id or folder")
            out = {"path": _clean_path(tid, t.get("path"))}
        else:
            url = _plain_address(tid, "url", t.get("url"))
            cid = t.get("connection_id") or ""
            if cid and not _CONN_ID.fullmatch(str(cid)):
                raise ValueError(f"target {tid}: connection_id has characters an id never has")
            out = {"url": url, "connection_id": str(cid), "folder": _clean_folder(t.get("folder"))}
        ao = t.get("append_only", True)
        if not isinstance(ao, bool):
            raise ValueError(f"target {tid}: append_only must be true or false")
        out["append_only"] = ao
        if t.get("link") is not None:
            # given to another office: its copies are its only proof of the past, so it never deletes them;
            # and it is that office's, so this one never runs a backup into it (backup_run refuses it too)
            if ao is not True:
                raise ValueError(f"target {tid}: a target given to a linked office is append-only")
            if slot is not None:
                raise ValueError(f"target {tid}: a target given to a linked office is not this office's to schedule")
            if limit is not None:
                raise ValueError(f"target {tid}: a target given to a linked office is not this office's to cap: "
                                 f"that office's own target caps its upload")
            if cpus is not None:
                raise ValueError(f"target {tid}: a target given to a linked office is not this office's to back up "
                                 f"into, so it has no cpus: that office's own target says its helper's share")
            out["link"] = _link_office(tid, t.get("link"))
        if t.get("mirror_to") is not None:
            if "link" in out:
                raise ValueError(f"target {tid}: a target given to a linked office is not also read by one")
            out["mirror_to"] = _link_office(tid, t.get("mirror_to"))
        if t.get("mirror") is not None:
            m = t.get("mirror")
            if not isinstance(m, dict) or set(m) != _MIRROR_KEYS:
                raise ValueError(f"target {tid}: mirror is {{remote, target, link}} — the office it is pulled from")
            if "link" in out or "mirror_to" in out:
                raise ValueError(f"target {tid}: a mirror is filled by its pull alone, so it is given to no office")
            if ao is not True:
                raise ValueError(f"target {tid}: a mirror is append-only: it never loses what it pulled")
            if limit is not None:
                raise ValueError(f"target {tid}: a mirror is filled by its pull: no backup from here uploads into "
                                 f"it, so there is nothing to cap")
            if cpus is not None:
                raise ValueError(f"target {tid}: a mirror is filled by its pull: no backup's helper runs for it "
                                 f"here, so it has no cpus")
            url = _plain_address(tid, "mirror.remote", m.get("remote"))
            if urllib.parse.urlsplit(url).path not in ("", "/"):
                raise ValueError(f"target {tid}: mirror.remote is the office's door, with no path")
            if not isinstance(m.get("target"), str) or not _TARGET_ID.fullmatch(m["target"]):
                raise ValueError(f"target {tid}: mirror.target must be the other office's own target id")
            out["mirror"] = {"remote": url, "target": m["target"], "link": _link_office(tid, m.get("link"))}
    if slot is not None:
        out["nightly_utc"] = slot
    if limit is not None:
        out["limit_upload_kib"] = limit
    if cpus is not None:
        out["cpus"] = float(cpus)
    return out


def targets() -> dict:
    """Every declared target, validated. A missing file is no targets; a broken one raises."""
    f = _targets_file()
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"{f.name} cannot be read: {e}") from e
    items = raw.get("targets") if isinstance(raw, dict) else None
    if not isinstance(items, dict):
        raise ValueError(f"{f.name} has no 'targets' object")
    try:
        out = {tid: check_target(tid, t) for tid, t in items.items()}
    except ValueError as e:
        raise ValueError(f"{f.name}: {e}") from e
    # Two ids over one place would give the open one's run the append-only one's objects to delete:
    # on one account, no target's folder may equal or sit inside another's — nor, on this office's disk,
    # one folder target's path another's (a files app's url is never empty, so the two kinds never meet).
    seen = sorted(((("", "", t["path"] + "/") if "path" in t else (t["url"], t["connection_id"], t["folder"] + "/")),
                   tid) for tid, t in out.items() if "remote" not in t)
    for (a, ta), (b, tb) in zip(seen, seen[1:]):
        if a[:2] == b[:2] and b[2].startswith(a[2]):
            raise ValueError(f"{f.name}: targets {ta} and {tb} overlap in one place ({b[2].rstrip('/')})")
    return out


# ── runs: who may call ──────────────────────────────────────────────────────────────────────────
class Busy(Exception):
    """A pull asked for a store this office's own night is forgetting/pruning now: answered 503, asked again."""


class Runs:
    """The tokens of the runs this process opened. Only a digest is kept; the token itself goes to
    the run's restic helper as a file on tmpfs (never an argv or a log), and dies with this process.
    A run is bound to the target AS IT WAS when the run opened: a target changed under a run (its
    folder, its account, append_only turned off) ends that run instead of widening it."""

    def __init__(self, clock=time.monotonic):
        self._lock = threading.Lock()
        self._runs: dict[str, dict] = {}
        self._clock = clock
        self._deleting: dict[str, int] = {}     # target → this office's own nights forgetting/pruning it now

    def _read_open(self, target: str, now: float) -> bool:
        """Callers hold the lock."""
        return any(r["target"] == target and r.get("read") and r["expires"] > now and r["until"] > now
                   for r in self._runs.values())

    def begin_delete(self, target: str) -> bool:
        """Mark `target` as being forgotten/pruned by this office's own night (DGO-1517) — unless a run that only
        reads it is open (another office's pull, DGO-1523): then False and nothing marked. Atomic with
        `open(read=True)`, which refuses while the mark stands: a pull never lists what the night is deleting, and the
        night never deletes under a pull — for the whole of the helper's run, not only at its start (the reader)."""
        with self._lock:
            if self._read_open(target, self._clock()):
                return False
            self._deleting[target] = self._deleting.get(target, 0) + 1
            return True

    def end_delete(self, target: str) -> None:
        with self._lock:
            n = self._deleting.get(target, 0) - 1
            if n > 0:
                self._deleting[target] = n
            else:
                self._deleting.pop(target, None)

    def open(self, target: str, idle: float = RUN_IDLE, cap: float = RUN_MAX, link: str = "",
             read: bool = False) -> tuple[str, str]:
        """(user, token) for one run on one target, a store HERE, declared now. `link`: the office that
        opened it over the link; then every call of the run must come over that link. `read`: the run reads
        and lists, and every write or delete of it is refused (a mirror's pull, DGO-1523)."""
        spec = targets().get(target)
        if spec is None or "remote" in spec:
            raise KeyError(f"no target {target!r} is a store here")
        user, token = "run-" + secrets.token_hex(8), secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            if read and self._deleting.get(target):
                raise Busy(f"{target} is being forgotten/pruned by this office's night; a pull waits for it to end")
            self._runs[user] = {"target": target, "spec": spec, "idle": idle, "until": now + cap,
                                "digest": hashlib.sha256(token.encode()).digest(), "link": link,
                                "read": bool(read), "expires": min(now + idle, now + cap)}
        return user, token

    def close(self, user: str) -> None:
        with self._lock:
            self._runs.pop(user, None)

    def reading(self, target: str) -> bool:
        """Is a run that only reads `target` open now (another office's pull, DGO-1523)? A question for a screen or a
        test: the night itself asks `begin_delete`, which answers and marks under one lock."""
        with self._lock:
            return self._read_open(target, self._clock())

    def _run_of(self, authorization: str | None, office: str | None) -> tuple[str, dict] | None:
        """(user, run) for Basic <user:token> of an open, unexpired run, called over the link it was
        opened on (if any); None otherwise. Callers hold the lock."""
        if not authorization or not authorization[:6].lower() == "basic ":
            return None
        try:
            user, _, token = base64.b64decode(authorization[6:].strip(), validate=True).decode().partition(":")
        except (ValueError, UnicodeDecodeError):
            return None
        now = self._clock()
        for u in [u for u, r in self._runs.items() if r["expires"] <= now]:
            del self._runs[u]
        run = self._runs.get(user)
        if not run or not hmac.compare_digest(run["digest"], hashlib.sha256(token.encode()).digest()):
            return None
        # a run another office opened over the link answers only through that link's door: its token
        # used past the door (from a container here) or through another office's door is not that run
        if run.get("link") and (office or "") != run["link"]:
            return None
        return user, run

    def admits(self, authorization: str | None, target: str, office: str | None = None) -> dict | None:
        """The target as the run opened it, for Basic <user:token> of an open, unexpired run of exactly
        this target (over its own link, when it was opened over one); None otherwise. An admitted call
        keeps the run alive (up to its cap)."""
        with self._lock:
            got = self._run_of(authorization, office)
            if not got or got[1]["target"] != target:
                return None
            run = got[1]
            run["expires"] = min(self._clock() + run["idle"], run["until"])
            return {**run["spec"], "read": run["read"]}

    def close_own(self, authorization: str | None, office: str | None) -> bool:
        """Close the run whose own token this is (over its own link); False when there is none."""
        with self._lock:
            got = self._run_of(authorization, office)
            if not got:
                return False
            del self._runs[got[0]]
            return True


RUNS = Runs()


# ── the drive, through its generic HTTP API ─────────────────────────────────────────────────────
class DriveUnavailable(Exception):
    """The drive did not answer, or answered 5xx: restic retries a 503."""


class Drive:
    """The calls restic's six needs map to (apps/drive/ENGINES.md «For backup»), on one connection."""

    def __init__(self, base: str, connection_id: str = "", timeout: float = 120.0):
        self.base, self.cid, self.timeout = base.rstrip("/"), connection_id, timeout

    def _url(self, endpoint: str, query: dict) -> str:
        q = dict(query)
        if self.cid:
            q["connection_id"] = self.cid
        return f"{self.base}{endpoint}" + ("?" + urllib.parse.urlencode(q) if q else "")

    def _call(self, method: str, endpoint: str, query: dict | None = None, *, json_body=None,
              data=None, headers: dict | None = None):
        """(status, response) — the response is open; the caller reads or closes it."""
        hdrs = dict(headers or {})
        if json_body is not None:
            data = json.dumps(json_body).encode()
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(self._url(endpoint, query or {}), data=data, method=method, headers=hdrs)
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            resp = e                                      # a 4xx/5xx is an answer, read like any other
        except (urllib.error.URLError, OSError) as e:
            raise DriveUnavailable(f"drive {self.base} did not answer: {e}") from e
        status = getattr(resp, "status", None) or resp.code
        if status >= 500:
            try:
                body = resp.read(300)
            finally:
                resp.close()
            if status in (502, 503, 504):                 # the engine restarting, or a gateway: retry
                raise DriveUnavailable(f"drive answered {status}: {body[:200]!r}")
            # 500/501 (an account that cannot do paths, say) will answer the same in fifteen minutes:
            # 403 is one restic does not retry, and the sentence says why
            raise HTTPException(403, f"the files app cannot serve this target (HTTP {status}): {body[:200]!r}")
        return status, resp

    def _json(self, method, endpoint, query=None, **kw):
        status, resp = self._call(method, endpoint, query, **kw)
        try:
            body = resp.read()
        finally:
            resp.close()
        try:
            return status, json.loads(body or b"{}")
        except ValueError:
            return status, {}

    def stat(self, path: str) -> dict | None:
        """The file at `path` ({id, size, …}), or None when nothing is there: exactly 404."""
        status, js = self._json("GET", "/api/fs", {"path": path})
        if status == 404:
            return None
        if status != 200:
            raise HTTPException(502, f"drive stat answered {status}")
        return js.get("file") if js.get("kind") == "file" else None

    def folder(self, path: str) -> dict | None:
        """{id, folders: [...], files: [...]} of the folder at `path`, or None. `files` is the drive's
        first page (drive-local: up to 1000; Google: the whole folder)."""
        status, js = self._json("GET", "/api/fs", {"path": path})
        if status == 404:
            return None
        if status != 200:
            raise HTTPException(502, f"drive folder answered {status}")
        if js.get("kind") != "folder":
            return None
        return {"id": (js.get("folder") or {}).get("id") or "", "folders": js.get("folders") or [],
                "files": js.get("files") or []}

    def files(self, folder_id: str, page: int = 1000) -> list[dict]:
        """Every live file of one folder, paged. An engine that ignores the page (Google lists the
        whole folder) ends the loop the first time a page adds nothing new."""
        seen: dict[str, dict] = {}
        offset = 0
        while True:
            status, js = self._json("GET", "/api/files", {"folder": folder_id, "limit": page, "offset": offset})
            if status != 200:
                raise HTTPException(502, f"drive list answered {status}")
            batch = js.get("files") or []
            new = 0
            for f in batch:
                if f.get("id") and f["id"] not in seen:
                    seen[f["id"]] = f
                    new += 1
            if len(batch) < page or not new:
                return list(seen.values())
            offset += page

    def mkdir(self, path: str, system: str | None = None) -> None:
        status, _ = self._json("POST", "/api/fs/mkdir", json_body={"path": path, "system": system})
        if status != 200:
            raise HTTPException(502, f"drive mkdir answered {status}")

    def free(self) -> int | None:
        """Bytes left on this account, where its files app reports a ceiling (`/api/storage`: limit − used);
        None where it reports none (drive-local without DRIVE_STORAGE_LIMIT) or does not answer. Asked at most
        once per ROOM_TTL per account; the writes since count against it (`_spent`)."""
        key, now = (self.base, self.cid), time.monotonic()
        with _ROOM_LOCK:
            got = _ROOM.get(key)
            if got and now - got[0] < ROOM_TTL:
                return got[1]
        try:
            status, js = self._json("GET", "/api/storage")
        except (DriveUnavailable, HTTPException):
            status, js = 0, {}
        lim, used = js.get("limit"), js.get("used")
        free = None
        if status == 200 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lim, used)):
            free = max(0, int(lim) - int(used))
        with _ROOM_LOCK:
            _ROOM[key] = (now, free)
        return free

    def _spent(self, size: int) -> None:
        with _ROOM_LOCK:
            got = _ROOM.get((self.base, self.cid))
            if got and got[1] is not None:
                _ROOM[(self.base, self.cid)] = (got[0], max(0, got[1] - size))

    def put_new(self, path: str, fileobj, size: int, floor: bool = True) -> int:
        """Write `fileobj` as a NEW file at `path`: 201, or 409 when the name is taken. `floor`: refused (507)
        when it would leave less than MIN_FREE on an account that reports its ceiling."""
        if floor:
            _floor(self.free(), size, f"{self.base} ({self.cid or 'its default account'})")
        status, resp = self._call("PUT", "/api/fs/content", {"path": path, "mode": "exclusive"}, data=fileobj,
                                  headers={"Content-Length": str(size), "Content-Type": "application/octet-stream"})
        resp.close()
        if status == 201:
            self._spent(size)
        return status

    def get(self, path: str, rng: str | None):
        """(status, headers, response) of the bytes at `path`, Range passed through."""
        status, resp = self._call("GET", "/api/fs/content", {"path": path}, headers={"Range": rng} if rng else None)
        return status, resp.headers, resp

    def delete(self, file_id: str) -> bool:
        """A hard delete: to the trash, then out of it (the drive's delete acts on the trash only, and
        Google's trash counts against the account's quota)."""
        for path in ("/api/trash", "/api/delete"):
            status, js = self._json("POST", path, json_body={"ids": [file_id]})
            if status != 200:
                raise HTTPException(502, f"drive {path} answered {status}")
        if not js.get("deleted"):
            raise HTTPException(502, "the drive kept the bytes (its storage refused the delete)")
        return True


# what each files app account had free when last asked (Drive.free): (monotonic time, bytes or None)
_ROOM: dict[tuple[str, str], tuple[float, int | None]] = {}
_ROOM_LOCK = threading.Lock()


def _floor(free: int | None, size: int, where: str) -> None:
    """Refuse (507) a write of `size` bytes that would leave less than MIN_FREE of `free`, with a line on this
    service's log. Unmeasured (None): nothing is refused."""
    if free is None or free - size >= MIN_FREE:
        return
    print(f"[data-management] store: a write of {size / 1e6:.1f} MB to {where} refused: {free / 1e9:.2f} GB free, "
          f"the floor is {MIN_FREE / 1e9:.1f} GB (DATA_REPO_MIN_FREE)", flush=True)
    raise HTTPException(507, f"the store is at its floor: {free / 1e9:.2f} GB free and {MIN_FREE / 1e9:.1f} GB "
                             f"are kept; nothing was written")


def _fsync_dir(d) -> None:
    """A rename or an unlink is durable once its folder is synced (where the filesystem lets a folder be)."""
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class _Part:
    """`length` bytes of an open file, read as a response is (read(n), close, with)."""

    def __init__(self, f, length: int):
        self._f, self._left = f, length

    def read(self, n: int = -1) -> bytes:
        if self._left <= 0:
            return b""
        buf = self._f.read(self._left if n is None or n < 0 else min(n, self._left))
        self._left -= len(buf)
        return buf

    def close(self) -> None:
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _range(rng: str, size: int) -> tuple[int, int] | None | bool:
    """(first, last) of one `bytes=` range of a file of `size` bytes; None when it cannot be satisfied (416);
    False when it is no range this reads (answered whole, as HTTP says)."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", rng or "")
    if not m or not (m[1] or m[2]):
        return False
    if not m[1]:                                       # the last n bytes
        n = int(m[2])
        return (max(0, size - n), size - 1) if n and size else None
    a = int(m[1])
    b = min(int(m[2]), size - 1) if m[2] else size - 1
    return (a, b) if a < size and a <= b else None


class Folder:
    """The calls Drive makes on a files app, made on a folder of THIS office's own disk (a target {path}).

    Paths are the repository's own: "" (the folder itself), "/config", "/keys/<id>", "/data/ab/<id>"; an
    id is the same path. Every one is kept inside the target's folder (`at`), and the folder inside
    FOLDER_ROOT, links resolved. A write is whole before it is visible: a temp file beside it (a name no
    listing shows), fsynced, then renamed under one lock — never over a name that exists (409, as the
    drive's mode=exclusive; this process is the folder's one writer)."""

    _write = threading.Lock()

    def __init__(self, path: str):
        self.root = pathlib.Path(path)

    def at(self, rel: str) -> pathlib.Path:
        segs = [s for s in (rel or "").split("/") if s]
        if not all(_SEGMENT.fullmatch(s) for s in segs):
            raise HTTPException(404, "not an object restic writes")
        p = self.root.joinpath(*segs)
        top, base, real = (os.path.realpath(x) for x in (self.root, str(FOLDER_ROOT), p))
        if not top.startswith(base + os.sep) or not (real == top or real.startswith(top + os.sep)):
            raise HTTPException(404, "not an object restic writes")
        return p

    def stat(self, rel: str) -> dict | None:
        try:
            st = os.stat(self.at(rel))
        except (FileNotFoundError, NotADirectoryError):
            return None
        return {"id": rel, "size": st.st_size} if _stat.S_ISREG(st.st_mode) else None

    def folder(self, rel: str) -> dict | None:
        try:
            entries = list(os.scandir(self.at(rel)))
        except (FileNotFoundError, NotADirectoryError):
            return None
        folders, files = [], []
        for e in entries:
            if e.name.startswith("."):                 # a write in flight
                continue
            if e.is_dir(follow_symlinks=False):
                folders.append({"id": f"{rel}/{e.name}", "name": e.name})
            elif e.is_file(follow_symlinks=False):
                files.append({"id": f"{rel}/{e.name}", "name": e.name, "size": e.stat(follow_symlinks=False).st_size})
        return {"id": rel, "folders": folders, "files": files}

    def files(self, folder_id: str, page: int = 1000) -> list[dict]:
        got = self.folder(folder_id)
        return got["files"] if got else []

    def mkdir(self, rel: str, system: str | None = None) -> None:
        self.at(rel).mkdir(parents=True, exist_ok=True)

    def put_new(self, rel: str, fileobj, size: int, floor: bool = True) -> int:
        p = self.at(rel)
        if os.path.lexists(p):
            return 409
        p.parent.mkdir(parents=True, exist_ok=True)
        if floor:
            st = os.statvfs(p.parent)
            _floor(st.f_bavail * st.f_frsize, size, str(p.parent))
        fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".up-")
        try:
            n = 0
            try:
                with os.fdopen(fd, "wb") as f:
                    while True:
                        buf = fileobj.read(1024 * 1024)
                        if not buf:
                            break
                        f.write(buf)
                        n += len(buf)
                    f.flush()
                    os.fsync(f.fileno())
            except OSError as e:
                if e.errno in (errno.ENOSPC, errno.EDQUOT):
                    _floor(0, size, str(p.parent))
                raise
            if n != size:
                raise HTTPException(400, f"body is {n} bytes, {size} were declared")
            with Folder._write:
                if os.path.lexists(p):
                    return 409
                os.rename(tmp, p)
                tmp = None
            _fsync_dir(p.parent)
            return 201
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass

    def get(self, rel: str, rng: str | None):
        try:
            f = open(self.at(rel), "rb")
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            return 404, {}, io.BytesIO(b"")
        size = os.fstat(f.fileno()).st_size
        r = _range(rng, size) if rng else False
        if r is False:
            return 200, {"Content-Length": str(size)}, _Part(f, size)
        if r is None:
            f.close()
            return 416, {"Content-Range": f"bytes */{size}"}, io.BytesIO(b"")
        f.seek(r[0])
        return 206, {"Content-Length": str(r[1] - r[0] + 1), "Content-Range": f"bytes {r[0]}-{r[1]}/{size}"}, \
            _Part(f, r[1] - r[0] + 1)

    def delete(self, file_id: str) -> bool:
        p = self.at(file_id)
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
        _fsync_dir(p.parent)
        return True


def open_store(spec: dict):
    """(the storage, the repository's folder in it) of a store HERE: its files app, or a folder of this office's
    own disk (`path`), which is the repository itself."""
    if "path" in spec:
        return Folder(spec["path"]), ""
    return Drive(spec["url"], spec["connection_id"]), spec["folder"]


def repository_exists(spec: dict) -> bool:
    """Does the store HERE hold a repository (its config)?"""
    d, base = open_store(spec)
    return d.stat(base + "/config") is not None


# ── the routes ──────────────────────────────────────────────────────────────────────────────────
router = APIRouter()


def _object_path(base: str, kind: str, name: str) -> str:
    if kind == "data":
        return f"{base}/data/{name[:2]}/{name}"
    return f"{base}/{kind}/{name}"


def _where(spec: dict | None):
    """What a run is bound to: where the repository is and who may do what there. Not its time of night:
    a slot changed during a long first backup must not end it."""
    if spec is None:
        return None
    return tuple(spec.get(k) for k in ("url", "connection_id", "folder", "path", "append_only", "link", "remote",
                                       "mirror_to", "mirror"))


def _open(request: Request, target: str):
    """(the target, its storage, the repository's folder in it), once the caller is admitted. Every route
    starts here.

    The token is checked FIRST, from memory: nothing about the targets file (not even that it is
    broken, nor what it says) reaches a caller who holds no run. One answer for «no such target» and
    «not your token», so probing names teaches nothing."""
    refused = HTTPException(401, "a run's token for this target is required",
                            headers={"WWW-Authenticate": 'Basic realm="restic"'})
    spec = RUNS.admits(request.headers.get("authorization"), target, request.headers.get(LINK.OFFICE_HEADER))
    if spec is None:
        raise refused
    try:
        now = targets().get(target)
    except ValueError as e:
        raise HTTPException(503, str(e)) from e
    if _where(now) != _where(spec):
        # moved, re-pointed, or append_only turned off under a running backup: that run is over
        raise HTTPException(401, "this target changed since the run opened; a new run is needed",
                            headers={"WWW-Authenticate": 'Basic realm="restic"'})
    return (spec, *open_store(spec))


def _writes(t: dict) -> None:
    """A run that only reads (a mirror's pull) writes and deletes nothing, not even a lock: restic's own locks are
    the source office's, and its pull never runs restic (DGO-1523)."""
    if t.get("read"):
        raise HTTPException(403, "this run reads only")


def _kind_name(kind: str, name: str | None = None) -> None:
    if kind not in KINDS or (name is not None and not _NAME.fullmatch(name)):
        raise HTTPException(404, "not an object restic writes")


async def _spool(request: Request, limit: int):
    """The request body in a temp file (memory up to 8 MiB), with its size and sha256 hex."""
    tmp = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    h, size = hashlib.sha256(), 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, "larger than any object restic writes")
            h.update(chunk)
            tmp.write(chunk)
    except BaseException:
        tmp.close()
        raise
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) != size:
        tmp.close()
        raise HTTPException(400, f"body is {size} bytes, Content-Length said {declared}")
    tmp.seek(0)
    return tmp, size, h.hexdigest()


async def _save(request: Request, t: dict, d, path: str, must_hash: str | None, floor: bool = True) -> Response:
    tmp, size, digest = await _spool(request, MAX_OBJECT)
    with tmp:
        if must_hash is not None and digest != must_hash:
            raise HTTPException(400, "the bytes are not the object their name says (sha256 differs)")
        status = await run_in_threadpool(d.put_new, path, tmp, size, floor)
    if status == 409:
        # A retry of a write that landed after its answer was lost (a timeout while the engine was
        # still storing) meets its own object. The name is the object's sha256 and every write through
        # here was checked against it, so the same name and size is the same object: done, not a
        # refusal restic would never retry. Anything else under that name was not written by restic.
        there = await run_in_threadpool(d.stat, path) if must_hash is not None else None
        if there is not None and int(there.get("size") or -1) == size:
            return Response(status_code=200)
        raise HTTPException(403, "an object of this name exists; restic never writes one twice")
    if status != 201:
        raise HTTPException(502, f"drive write answered {status}")
    return Response(status_code=200)


async def _head(d, path: str) -> Response:
    f = await run_in_threadpool(d.stat, path)
    if f is None:
        return Response(status_code=404)
    return Response(status_code=200, headers={"Content-Length": str(int(f.get("size") or 0))})


async def _load(request: Request, d, path: str) -> Response:
    status, hdrs, resp = await run_in_threadpool(d.get, path, request.headers.get("range"))
    if status == 404:
        resp.close()
        return Response(status_code=404)
    if status not in (200, 206):
        resp.close()
        raise HTTPException(502 if status != 416 else 416, f"drive read answered {status}")
    out = {"Content-Type": "application/octet-stream"}
    for h in ("Content-Length", "Content-Range"):
        if hdrs.get(h):
            out[h] = hdrs[h]

    def chunks():
        with resp:
            while True:
                buf = resp.read(256 * 1024)
                if not buf:
                    return
                yield buf

    return StreamingResponse(chunks(), status_code=status, headers=out)


async def _remove(t: dict, d, path: str, kind: str) -> Response:
    if t["append_only"] and kind != "locks":
        raise HTTPException(403, "this target is append-only: only a lock may be removed")
    f = await run_in_threadpool(d.stat, path)
    if f is None:
        return Response(status_code=404)
    await run_in_threadpool(d.delete, f["id"])
    return Response(status_code=200)


@router.api_route("/repo/{target}/", methods=["POST", "DELETE"])
async def repo_root(target: str, request: Request):
    """`POST ?create=true` makes the layout. Deleting a whole repository is never served."""
    t, d, base = _open(request, target)
    if request.method != "POST" or request.query_params.get("create") != "true":
        raise HTTPException(405, "only ?create=true is served here")
    _writes(t)
    try:
        await run_in_threadpool(make_layout, d, base)
    except DriveUnavailable as e:
        raise HTTPException(503, str(e)) from e
    return Response(status_code=200)


def make_layout(d, folder: str) -> None:
    """Every folder, data/00…ff included, made now and one at a time, as restic's local backend does: an engine
    that creates folders without a lock (drive-google) would otherwise get two data/ab from two packs uploaded at
    once, and a pack in the older one could be listed but never read. Each is marked, so a person cannot trash
    one from the drive's screen. A mirror's pull makes its own the same way (mirror.py)."""
    for f in [folder] + [f"{folder}/{k}" for k in KINDS] + [f"{folder}/data/{i:02x}" for i in range(256)]:
        d.mkdir(f, SYSTEM_MARK)


def list_objects(d, folder: str, kind: str) -> list[tuple[str, int]]:
    """[(name, size)] of one kind in the repository at `folder`, sorted: only names restic could have written, each
    in the place restic's layout puts it. What /repo/<t>/<kind>/ answers, and what a mirror's pull compares."""
    top = d.folder(f"{folder}/{kind}")
    if top is None:
        return []
    # (folder id, the prefix every name in it must have): data/ is split by the first two hex of
    # the name, as restic's local layout, and a file under the wrong prefix could not be read back
    if kind == "data":
        places = [(s["id"], s["name"], None) for s in top["folders"]
                  if s.get("id") and re.fullmatch(r"[0-9a-f]{2}", s.get("name") or "")]
    else:
        # the folder's own answer already carries its files: page only when it may be cut short
        first = top["files"] if len(top["files"]) < 1000 else None
        places = [(top["id"], "", first)]
    out = {}
    for fid, prefix, known in places:
        for f in (known if known is not None else d.files(fid)):
            name = f.get("name") or ""
            if _NAME.fullmatch(name) and name.startswith(prefix):
                out[name] = int(f.get("size") or 0)
    return sorted(out.items())


@router.api_route("/repo/{target}/config", methods=["HEAD", "GET", "POST", "DELETE"])
async def repo_config(target: str, request: Request):
    t, d, base = _open(request, target)
    path = f"{base}/config"
    try:
        if request.method == "HEAD":
            return await _head(d, path)
        if request.method == "GET":
            return await _load(request, d, path)
        _writes(t)
        if request.method == "POST":
            return await _save(request, t, d, path, None)
        raise HTTPException(403, "a repository's config is never deleted here")
    except DriveUnavailable as e:
        raise HTTPException(503, str(e)) from e


@router.get("/repo/{target}/{kind}/")
async def repo_list(target: str, kind: str, request: Request):
    """v2 (asked by Accept): [{name, size}]; v1: [name]. Only names restic could have written."""
    t, d, base = _open(request, target)
    _kind_name(kind)
    try:
        items = await run_in_threadpool(list_objects, d, base, kind)
    except DriveUnavailable as e:
        raise HTTPException(503, str(e)) from e
    if V2 in (request.headers.get("accept") or ""):
        return JSONResponse([{"name": n, "size": s} for n, s in items], media_type=V2)
    return JSONResponse([n for n, _ in items])


@router.api_route("/repo/{target}/{kind}/{name}", methods=["HEAD", "GET", "POST", "DELETE"])
async def repo_object(target: str, kind: str, name: str, request: Request):
    t, d, base = _open(request, target)
    _kind_name(kind, name)
    path = _object_path(base, kind, name)
    try:
        if request.method == "HEAD":
            return await _head(d, path)
        if request.method == "GET":
            return await _load(request, d, path)
        _writes(t)
        if request.method == "POST":
            return await _save(request, t, d, path, name, floor=kind != "locks")
        return await _remove(t, d, path, kind)
    except DriveUnavailable as e:
        raise HTTPException(503, str(e)) from e


# ── the herd store: a run opened by a linked office (DGO-1523, slice 3) ─────────────────────────
def _say(line: str) -> None:
    """One line on this service's log: why a linked office was refused. Never a token or a proof."""
    print(f"[data-management] herd store: {line}", flush=True)


@router.post("/api/repo-runs")
async def repo_runs_open(request: Request, target: str = Query(..., pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")):
    """A run on `target` for the linked office it is given to: {user, token, exists}. Refused alike
    (401) for every reason, and the reason is logged here; a vault that does not answer is 503.

    A target this office READS to one linked office (`mirror_to`, DGO-1523) opens a run that only reads, for
    that office alone: the office that keeps our client's copy pulls it; the client gets nothing of ours."""
    refused = HTTPException(401, "this office does not open that run for the asker")
    office = request.headers.get(LINK.OFFICE_HEADER)
    try:
        spec = targets().get(target)
    except ValueError as e:
        _say(f"the targets file is broken ({e}); nothing is opened")
        raise HTTPException(503, "this office's backup targets cannot be read") from e
    if spec is None or "remote" in spec or not (spec.get("link") or spec.get("mirror_to")):
        _say(f"{office or 'a request with no door'} asked for {target}, which is given to no linked office")
        raise refused
    given, read = (spec["link"], False) if spec.get("link") else (spec["mirror_to"], True)
    try:
        who = await run_in_threadpool(LINK.verify, request.headers.get(LINK.HEADER), office, target)
    except LINK.Unavailable as e:
        _say(f"the vault did not answer, so {office}'s proof for {target} could not be checked: {e}")
        raise HTTPException(503, "this office's vault did not answer; try again") from e
    except LINK.NotProved as e:
        _say(f"{office or 'a request with no door'} for {target}: {e}")
        raise refused from e
    if who != given:
        _say(f"{who} asked for {target}, which is {'read by' if read else 'given to'} {given}")
        raise refused
    try:
        exists = await run_in_threadpool(repository_exists, spec)
    except DriveUnavailable as e:
        raise HTTPException(503, str(e)) from e
    try:
        user, token = RUNS.open(target, link=who, read=read)
    except Busy as e:
        _say(f"{who}'s pull of {target} waits: {e}")
        raise HTTPException(503, "this office is forgetting/pruning that store now; try again later") from e
    _say(f"a {'reading ' if read else ''}run on {target} opened for {who} ({user})")
    return {"user": user, "token": token, "exists": exists}


@router.delete("/api/repo-runs")
async def repo_runs_close(request: Request):
    """The run whose own token this is, closed (over the link it was opened on)."""
    if not RUNS.close_own(request.headers.get("authorization"), request.headers.get(LINK.OFFICE_HEADER)):
        raise HTTPException(401, "no open run has this token")
    return {"closed": True}
