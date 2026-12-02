"""meet-zoom — what the adapter remembers, and one round of bringing Zoom's recordings to the office's door.

The ledger is one JSON file in the app's own data folder: every Zoom meeting this office has seen, by its UUID, and
where it stands —

    seen     Zoom lists it, its recording is not finished yet
    ready    its file is here, in outbox/<id>/, waiting for «פגישות» to take it
    taken    «פגישות» has it (its session and file are written here); our copy is gone
    failed   a fetch failed `tries` times; `why` says Zoom's own words; tried again after `retry_at`

A meeting is fetched once: the UUID is its identity here, and the same UUID is the `source-id` «פגישות» names its
folder by, so neither side can make a second meeting of one recording. Nothing here holds a credential.

ONE FILE A MEETING, THE ONE «פגישות» TAKES: the best video, else the sound alone (Zoom's own transcript and chat are
not fetched: «פגישות» makes its own, in Hebrew). A recording Zoom keeps in SEVERAL PIECES (the host stopped and started
the cloud recording) is not taken in part: it is `failed` with «several-pieces», and the tile says so.

THE DISK IS SHARED (on an office it is the disk the meeting recorder writes to — the second reader): a file is fetched
only when the disk keeps MEET_ZOOM_DISK_RESERVE_MB free beside it, and only while fewer than MAX_WAITING recordings wait
for «פגישות»; the rest wait in Zoom's cloud for the next round.

The ledger is shared between the round and the doors: every change and every listing holds its lock.
"""
import hashlib
import http.client
import json
import os
import shutil
import threading
import time
from datetime import date, datetime, timedelta, timezone

from zoom import ZoomError, pick_files, ready

NAMES = {"video": "video.mp4", "audio": "audio.m4a"}
MAX_TRIES = 6
RETRY_SECONDS = (300, 900, 3600, 6 * 3600, 24 * 3600, 24 * 3600)
MAX_WAITING = 2
OUTBOX_MAX = 50
try:
    DISK_RESERVE = max(0, int(os.environ.get("MEET_ZOOM_DISK_RESERVE_MB", "2048"))) << 20
except ValueError:
    DISK_RESERVE = 2048 << 20


def rec_id(uuid: str) -> str:
    """A name for a folder and an address: a Zoom UUID carries «/» and «+»."""
    return hashlib.sha256(uuid.encode("utf-8")).hexdigest()[:24]


def room_hint(start_time: str) -> str:
    """zoom-YYMMDD-HHMM (UTC, as Zoom gives the start): a room name «פגישות» takes and a person can read."""
    try:
        t = datetime.strptime(start_time, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return "zoom-" + hashlib.sha256(str(start_time).encode()).hexdigest()[:10]
    return t.strftime("zoom-%y%m%d-%H%M")


def _now_iso(clock) -> str:
    return datetime.fromtimestamp(clock(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ledger:
    def __init__(self, folder: str, clock=time.time):
        self.folder, self.path, self.outbox = folder, os.path.join(folder, "ledger.json"), os.path.join(folder, "outbox")
        self._clock, self._lock = clock, threading.RLock()
        os.makedirs(self.outbox, exist_ok=True)
        self.data, self.set_aside = {}, ""
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)
        except OSError:
            pass
        except ValueError:
            self._aside("not JSON")
        if not isinstance(self.data, dict) or not isinstance(self.data.get("recordings", {}), dict):
            self._aside("not a ledger")
        self.data.setdefault("recordings", {})
        self.data.setdefault("poll", {})

    def _aside(self, why: str) -> None:
        """A ledger that cannot be read is KEPT, beside, and said — never silently overwritten (every recording of the
        window would be fetched again, and what the office knew would be gone with nobody told)."""
        self.data = {}
        aside = "%s.bad-%d" % (self.path, int(self._clock()))
        try:
            os.replace(self.path, aside)
            self.set_aside = "%s (%s)" % (os.path.basename(aside), why)
        except OSError:
            pass

    def save(self) -> None:
        with self._lock:
            tmp = self.path + ".part"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)

    def get(self, uuid: str) -> dict | None:
        with self._lock:
            return self.data["recordings"].get(uuid)

    def by_id(self, rid: str) -> dict | None:
        with self._lock:
            return next((r for r in self.data["recordings"].values() if r["id"] == rid), None)

    def all(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in sorted(self.data["recordings"].values(), key=lambda r: str(r.get("start_time") or ""),
                                            reverse=True)]

    def waiting(self) -> int:
        with self._lock:
            return sum(1 for r in self.data["recordings"].values() if r["state"] == "ready")

    def outbox_items(self) -> list[dict]:
        """What «פגישות» is offered: the ready ones, oldest first (at most OUTBOX_MAX), each with what its door asks for."""
        out = []
        with self._lock:
            ready_ones = [dict(r) for r in self.data["recordings"].values() if r["state"] == "ready"]
        for r in sorted(ready_ones, key=lambda r: str(r.get("start_time") or ""))[:OUTBOX_MAX]:
            files = r.get("files") or []
            out.append({"id": r["id"], "source": "zoom", "source_id": r["uuid"], "title": r.get("topic") or "",
                        # `start_time` is Zoom's own, in UTC (…Z): «פגישות» stamps the meeting on ITS clock from it
                        "host": r.get("host_email") or "", "start_time": r.get("start_time") or "",
                        "when": (r.get("start_time") or "").replace("T", " ").rstrip("Z"),
                        "room_hint": room_hint(r.get("start_time") or ""), "duration_minutes": r.get("duration"),
                        "take": files[0]["name"] if files else "", "files": files})
        return out

    def file_path(self, rid: str, name: str) -> str | None:
        r = self.by_id(rid)
        if not r or r["state"] != "ready" or name not in [f["name"] for f in r.get("files") or []]:
            return None
        p = os.path.join(self.outbox, rid, name)
        return p if os.path.isfile(p) else None

    def taken(self, rid: str, session: str, file: str) -> dict | None:
        """«פגישות» says it holds the meeting: remember where, and let go of our copy (only our own folder)."""
        with self._lock:
            r = self.by_id(rid)
            if not r or r["state"] not in ("ready", "taken"):
                return None
            if r["state"] == "ready":
                r.update(state="taken", session=str(session)[:80], file=str(file)[:240], taken_at=_now_iso(self._clock))
                r.pop("meet_says", None)
                shutil.rmtree(os.path.join(self.outbox, r["id"]), ignore_errors=True)
                self.save()
            return dict(r)

    def refused(self, rid: str, why: str) -> dict | None:
        """«פגישות» could not take an offered recording, and says why: kept beside it for the tile. The recording stays
        offered — «פגישות» asks again by itself — and our copy stays."""
        with self._lock:
            r = self.by_id(rid)
            if not r or r["state"] != "ready":
                return None
            r["meet_says"] = {"why": str(why)[:300], "at": _now_iso(self._clock)}
            self.save()
            return dict(r)


def room_for(folder: str, want: int) -> str:
    """'' when `want` bytes can be written and the reserve stays free, else why not."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return ""
    if free < want + DISK_RESERVE:
        return "the disk has %d MB free; this recording needs %d MB and %d MB stay free" % (free >> 20, want >> 20, DISK_RESERVE >> 20)
    return ""


def poll(zoom, ledger: Ledger, user: str, days: int = 30, today: date | None = None, publish=lambda kind, data: None,
         dry_run: bool = False, only_uuid: str = "") -> dict:
    """One round: ask Zoom for the user's recordings of the last `days`, fetch each finished one we do not have.
    Returns what happened, in counts and names; a refusal by Zoom is said as its state, never raised to the caller."""
    now = ledger._clock()
    today = today or datetime.fromtimestamp(now, timezone.utc).date()
    out = {"ok": True, "state": "polled", "listed": 0, "new": 0, "fetched": [], "waiting": [], "failed": [], "would_fetch": [],
           "held": 0}
    try:
        meetings = zoom.recordings(user, today - timedelta(days=days), today)
    except ZoomError as e:
        out.update(ok=False, state=e.state, detail=e.detail)
        if not dry_run:
            with ledger._lock:
                ledger.data["poll"] = {"at": int(now), "ok": False, "state": e.state, "detail": e.detail}
                ledger.save()
        return out
    out["listed"] = len(meetings)
    for m in meetings:
        uuid = m["uuid"]
        if only_uuid and uuid != only_uuid:
            continue
        r = ledger.get(uuid)
        if r is None:
            out["new"] += 1
            r = {"id": rec_id(uuid), "uuid": uuid, "meeting_id": m.get("id"), "topic": m.get("topic") or "",
                 "start_time": m.get("start_time") or "", "duration": m.get("duration"), "host_email": m.get("host_email") or "",
                 "state": "seen", "tries": 0, "seen_at": int(now)}
            if not dry_run:
                with ledger._lock:
                    ledger.data["recordings"][uuid] = r
                publish("zoom.recording.seen", {"id": r["id"], "topic": r["topic"], "start_time": r["start_time"]})
        if r["state"] in ("ready", "taken"):
            continue
        if r["state"] == "failed" and (r.get("tries", 0) >= MAX_TRIES or now < r.get("retry_at", 0)) and not only_uuid:
            continue
        if not ready(m):
            out["waiting"].append(r["id"])
            continue
        picked = pick_files(m)
        kind = "video" if picked["video"] else "audio"
        f = picked[kind]
        if dry_run:
            out["would_fetch"].append({"id": r["id"], "topic": r["topic"], "start_time": r["start_time"]})
            continue
        if picked["pieces"] > 1:
            with ledger._lock:
                r.update(state="failed", tries=MAX_TRIES, why="several-pieces: Zoom keeps this recording in %d pieces (the "
                         "recording was stopped and started again); a part of a meeting is not taken" % picked["pieces"])
                ledger.save()
            out["failed"].append({"id": r["id"], "why": r["why"], "tries": r["tries"]})
            publish("zoom.sync.failed", {"id": r["id"], "topic": r["topic"], "why": "several-pieces", "tries": r["tries"]})
            continue
        if ledger.waiting() >= MAX_WAITING:
            out["held"] += 1                                # «פגישות» has not taken the last ones yet: Zoom keeps it
            continue
        want = int(f.get("file_size") or 0)
        no_room = room_for(ledger.folder, want)
        if no_room:
            out.update(ok=False, state="disk-low", detail=no_room)
            break
        folder = os.path.join(ledger.outbox, r["id"])
        try:
            os.makedirs(folder, exist_ok=True)
            dest = os.path.join(folder, NAMES[kind])
            got = zoom.download(f["download_url"], dest + ".part")
            if got["bytes"] == 0 or (want and got["bytes"] != want):
                raise ZoomError("bad-answer", "%s arrived as %s bytes, Zoom lists %s" % (NAMES[kind], got["bytes"], want))
            os.replace(dest + ".part", dest)
            with ledger._lock:
                r.update(state="ready", files=[{"name": NAMES[kind], "kind": kind, "bytes": got["bytes"], "sha256": got["sha256"]}],
                         ready_at=int(now), why="")
                ledger.save()
            out["fetched"].append(r["id"])
            publish("zoom.recording.fetched", {"id": r["id"], "topic": r["topic"], "start_time": r["start_time"], "files": [NAMES[kind]]})
        except (ZoomError, OSError, http.client.HTTPException) as e:
            shutil.rmtree(folder, ignore_errors=True)       # our own folder: a half fetch is never offered
            tries = r.get("tries", 0) + 1
            state, why = (e.state, e.detail) if isinstance(e, ZoomError) else ("disk" if isinstance(e, OSError) else "bad-answer",
                                                                               ("%s: %s" % (type(e).__name__, e))[:160])
            with ledger._lock:
                r.update(state="failed", tries=tries, why="%s: %s" % (state, why),
                         retry_at=int(now) + RETRY_SECONDS[min(tries, len(RETRY_SECONDS)) - 1])
                ledger.save()
            out["failed"].append({"id": r["id"], "why": r["why"], "tries": tries})
            publish("zoom.sync.failed", {"id": r["id"], "topic": r["topic"], "why": r["why"], "tries": tries})
            if state in ("rate-limited", "key-refused", "unreachable"):
                out.update(ok=False, state=state, detail=why)    # Zoom is saying «not now» to everything: stop the round
                break
    if not dry_run:
        with ledger._lock:
            ledger.data["poll"] = {"at": int(now), "ok": out["ok"], "state": out["state"], "listed": out["listed"],
                                   "detail": out.get("detail", ""), "held": out["held"]}
            ledger.save()
    return out
