#!/usr/bin/env python3
"""apps/meet — the recorder takes what the meeting providers offer (DGO-2364).

A provider app (apps/meet-zoom: `meet-<service>`, meeting-provider.v1) fetches recordings made elsewhere and OFFERS
them (its outbox). This is the other half: an s6 longrun beside Jibri (jibri/s6/61-meet-pull) that every
MEET_PULL_SECONDS asks which providers this office runs and what each offers, brings one offered file at a time
onto the store's own disk, places it with the SAME tool `dgo meet import` uses (tools/import/import_recording.py,
mounted beside this file) — whole, in one step, once — and tells the provider «taken», so it lets go of its copy.
From there it is a meeting like any other: the workflow transcribes it, writes its item, «קדימה» gives it its page.

The recorder is on meet-net alone, so every question goes through meet-start's recorder door (/api/recorder/provider,
start/server.py): the same door, the same secret and the same peer check the watchdog (watch.py) uses.

THE RECORDER COMES FIRST. A round does nothing while a meeting is being recorded — not a question, not a byte — and
the tool refuses for itself if one begins meanwhile; whatever was not taken is asked again next round. One file at a
time. An item «פגישות» cannot take is told to its provider with the reason (it shows it on its tile) and left for an
hour, not asked every five minutes.

Nothing here knows Zoom: a provider is an id, an outbox and files.
"""
import argparse
import calendar
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import import_recording as imp  # noqa: E402 — the placing itself (mounted beside this file in the recorder)

START = os.environ.get("MEET_START_MACHINES", "http://meet-start:8001").rstrip("/")
SECRET = os.environ.get("MEET_RECORDER_WATCH_SECRET", "").strip()
STORE = os.environ.get("MEET_IMPORT_STORE", "/storage/recordings")
try:
    EVERY = int(os.environ.get("MEET_PULL_SECONDS", "300") or 0)
except ValueError:
    EVERY = 300
FIRST_AFTER = 90                 # the recorder's own start comes first
LEAVE_SECONDS = 3600             # an item that was refused is not asked again for an hour
_left = {}                       # (provider, id) -> the time it may be asked again


def say(*words):
    print("meet-pull:", *words, flush=True)


class DoorError(Exception):
    """The door's «no», or no answer. `later`: nothing is wrong with the item — the door, meet-start or the provider
    did not answer (a restart, a timeout); the next round asks again, and the item is not «left for an hour»."""

    def __init__(self, why, later=False):
        super().__init__(why)
        self.later = later


def door(path, body, timeout=60):
    """One question at meet-start's recorder door: the opened answer (the caller reads and closes it)."""
    req = urllib.request.Request(START + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Authorization": "Bearer " + SECRET, "Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise DoorError("the door answered %s: %s" % (e.code, e.read(300).decode("utf-8", "replace").strip()),
                        later=e.code in (502, 503, 504))
    except (OSError, ValueError) as e:
        raise DoorError("the door did not answer (%s)" % type(e).__name__, later=True)


def ask(body):
    with door("/api/recorder/provider", body) as r:
        try:
            doc = json.loads(r.read(1 << 20).decode("utf-8"))
        except ValueError:
            raise DoorError("the door's answer is not JSON")
    if not isinstance(doc, dict):
        raise DoorError("the door's answer is not an object")
    return doc


FETCH_LOOK_BYTES = 64 << 20      # the recorder is asked again after every 64 MB that arrive…
FETCH_LOOK_SECONDS = 5           # …or every 5 seconds, whichever comes first


def fetch(provider, rid, name, dest, expect):
    """One offered file onto the store's disk, in pieces — exactly its declared size, and WATCHED as it comes (the
    second reader of the provider: a 1.5 GB download that began a minute before a meeting must not go on writing
    beside the live recording). A meeting that begins, or the disk come down to the recorder's reserve, stops it;
    a file that grows past its size stops it. Nothing is kept of a stopped fetch (the caller removes it)."""
    got, looked, last = 0, 0, time.time()
    with door("/api/recorder/provider/file", {"provider": provider, "id": rid, "name": name}, timeout=120) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > expect:
                raise DoorError("more than the %d bytes the provider declared arrived" % expect)
            f.write(chunk)
            if got - looked >= FETCH_LOOK_BYTES or time.time() - last >= FETCH_LOOK_SECONDS:
                looked, last = got, time.time()
                if imp.recording_now(STORE):
                    raise imp.Refused("a meeting began on the recorder while a file was fetched — stopped; the next "
                                      "round fetches it again", later=True)
                if shutil.disk_usage(os.path.dirname(dest)).free < imp.DISK_RESERVE:
                    raise imp.Refused("the recorder's disk came down to its reserve while a file was fetched — stopped",
                                      later=True)
        f.flush()
        os.fsync(f.fileno())
    if got != expect:
        raise DoorError("%d bytes arrived of %d" % (got, expect))
    return got


def local_when(item):
    """The meeting's start on the RECORDER'S clock, as its own recordings are stamped. A provider gives `start_time`
    in UTC (…Z); one that gives only `when` is taken at its word."""
    start = str(item.get("start_time") or "")
    try:
        local = time.localtime(calendar.timegm(time.strptime(start, "%Y-%m-%dT%H:%M:%SZ")))
    except (ValueError, OverflowError):
        return str(item.get("when") or ""), ""
    return time.strftime("%Y-%m-%dT%H:%M:%S", local), time.strftime("%y%m%d-%H%M", local)


def words_for(item, source, file=""):
    """The tool's own words for one offered item. The room: `<source>-<yymmdd-hhmm>` on the recorder's clock — a
    name a person reads in «פגישות» — or the provider's own hint when it gave no time."""
    when, stamp = local_when(item)
    room = ("%s-%s" % (source, stamp)) if stamp else str(item.get("room_hint") or "")
    return argparse.Namespace(
        file=file, room=room, when=when, source=source, source_id=str(item.get("source_id") or ""),
        title=str(item.get("title") or ""), host=str(item.get("host") or ""), who=str(item.get("who") or ""),
        # who OPENED it is this door's word, never a provider's: an `initiator` a provider wrote (qa-host) would keep a
        # real meeting from the workflow, or put a person's name on it (the second reader)
        url=str(item.get("url") or ""), original=str(item.get("take") or ""), initiator="",
        store=STORE, dry_run=False, even_while_recording=False, ask=False, size="")


def take(provider, item):
    """One offered recording into «פגישות». Returns the tool's answer; raises imp.Refused / DoorError with the reason."""
    rid, name = str(item.get("id") or ""), str(item.get("take") or "")
    source = str(item.get("source") or provider)
    files = item.get("files") if isinstance(item.get("files"), list) else []
    try:
        size = next((int(f.get("bytes") or 0) for f in files if isinstance(f, dict) and f.get("name") == name), 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:                                   # an unbounded stream onto the recorder's disk is never begun
        raise imp.Refused("the provider did not say how big %s is — not fetched" % (name or "the file"))
    args = words_for(item, source)
    args.size = str(size)
    asked = imp.ask(args)                           # the words, the recorder free, room for the file — before a byte moves
    if asked.get("state") == "already":             # placed in an earlier round that died before it could say so
        return asked
    root = imp.stage_root_of(STORE)
    imp.sweep_stale(root)
    fd, incoming = tempfile.mkstemp(prefix="in.", dir=root)      # this door's own kind of name: linked, never copied
    os.close(fd)
    try:
        fetch(provider, rid, name, incoming, size)
        args.file = incoming
        return imp.place(args)
    finally:
        try:
            os.unlink(incoming)
        except OSError:
            pass


def one_round():
    """Every provider's outbox, once. Returns how many meetings were taken."""
    if imp.recording_now(STORE):
        return 0                                    # not a question while a meeting is recorded
    taken = 0
    for provider in ask({"op": "list"}).get("providers") or []:
        try:
            items = ask({"op": "outbox", "provider": provider}).get("items") or []
        except DoorError as e:
            say(provider, "—", e)
            continue
        for item in items:
            rid = str((item or {}).get("id") or "") if isinstance(item, dict) else ""
            if not rid or time.time() < _left.get((provider, rid), 0):
                continue
            if imp.recording_now(STORE):
                return taken
            try:
                out = take(provider, item)
            except (imp.Refused, DoorError) as why:
                say(provider, rid, "not taken:", why)
                if getattr(why, "later", False):    # a meeting, another import: no fault of the item — the next round
                    return taken
                _left[(provider, rid)] = time.time() + LEAVE_SECONDS
                try:
                    ask({"op": "refused", "provider": provider, "id": rid, "why": str(why)[:300]})
                except DoorError:
                    pass
                continue
            except Exception as e:                  # noqa: BLE001 — one item never ends the rounds
                say(provider, rid, "not taken: %s: %s" % (type(e).__name__, str(e)[:160]))
                _left[(provider, rid)] = time.time() + LEAVE_SECONDS
                continue
            try:
                ask({"op": "taken", "provider": provider, "id": rid, "session": out.get("session") or "", "file": out.get("file") or ""})
            except DoorError as e:                  # the meeting IS placed; next round finds it «already» and says it again
                say(provider, rid, "placed, and the provider was not told yet:", e)
                continue
            taken += 1
            say(provider, rid, out.get("state"), out.get("session"), out.get("file"))
    return taken


def main():
    if not SECRET or EVERY <= 0:
        say("idle: no MEET_RECORDER_WATCH_SECRET" if not SECRET else "idle: MEET_PULL_SECONDS=0")
        while True:                                 # an s6 longrun that ended would be started again, for ever
            time.sleep(3600)
    say("every %d s, through %s" % (EVERY, START))
    time.sleep(FIRST_AFTER)
    while True:
        try:
            one_round()
        except DoorError as e:
            say(e)
        except Exception as e:                      # noqa: BLE001 — a round never ends the rounds
            say("a round failed: %s: %s" % (type(e).__name__, str(e)[:200]))
        time.sleep(EVERY)


if __name__ == "__main__":
    main()
