#!/usr/bin/env python3
"""Platform-owned Browser42 task watchdog.

Tasks are durable JSON records on the Browser42 shared data volume. An active task that stops
heartbeating is marked stalled and its evidence remains intact for inspection. On a stall the task's
tab group is RELEASED (the reaper reaps a terminal task's tab within its interval anyway, and a kept
tab would hold a lane up to MAX_TABS) and the owner is told so; the browser itself is never touched.
"""

import json
import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen


DATA = Path(os.environ.get("DATA", "/data"))
TASKS = DATA / "tasks"
INTERVAL = int(os.environ.get("BROWSER42_TASK_WATCHDOG_INTERVAL", "5"))
STALL_SECONDS = int(os.environ.get("BROWSER42_TASK_STALL_SECONDS", "300"))
TOTAL_SECONDS = int(os.environ.get("BROWSER42_TASK_TOTAL_SECONDS", "1800"))
# A queued (allocated) task has no owner yet and nothing heartbeats it while it waits
# for a runner slot, so the generic activity clock never fires for it. Silence here
# means nobody is coming — give the queue its own short budget (0805c: a start sat
# silently for 19 minutes because allocated was only governed by TOTAL_SECONDS).
ALLOCATED_STALL_SECONDS = int(os.environ.get("BROWSER42_TASK_ALLOCATED_STALL_SECONDS", "240"))
ACTIVE = {"allocated", "active", "verifying"}
# RETENTION (DGO-1921). Task records and the MCP's output were written and never removed: on 2026-11-17
# the HP held 889 task directories (151 MB, back to 2026-10-06) and every console log the MCP ever
# wrote, and this sweep read all 889 every 5 s. A task nobody drives keeps its evidence for
# TASK_KEEP_DAYS after its last write, an MCP output file for OUTPUT_KEEP_DAYS; 0 keeps them forever.
# This is the one process that already reads every task, so it prunes them, once an hour.
OUTPUT = DATA / "output"
PRUNED = DATA / ".pruned"            # tombstones, beside tasks/ and not in it: no glob of tasks/ sees them
TASK_KEEP_DAYS = int(os.environ.get("BROWSER42_TASK_KEEP_DAYS", "14"))
OUTPUT_KEEP_DAYS = int(os.environ.get("BROWSER42_OUTPUT_KEEP_DAYS", "7"))
PRUNE_EVERY_SECONDS = 3600
PRUNE_LIMIT = 200
# any-concurrency span ingest + broker, so a stalled task's tab lane is closed and its
# group is released (R1/R3). Best-effort only — monitoring must never break the sweep.
BROKER = os.environ.get("BROKER", "ws://browser42-browser:8765")
SPANS_URL = os.environ.get("ANY_CONCURRENCY_SPANS_URL", "http://any-concurrency:8080/ingest/span")
SPANS_ENABLED = os.environ.get("BROWSER42_SPANS_ENABLED", "1") not in {"0", "false", "no", ""}
# A stalled task is a task nobody is driving: the owner gets ONE notice carrying the hand-off link
# (handoff.py, mounted beside this file — DGO-571). Empty NOTIFICATIONS_URL = no notice.
NOTIFICATIONS_URL = os.environ.get("NOTIFICATIONS_URL", "http://notifications:8977")
try:
    import handoff
except ImportError:                                     # pragma: no cover - an older compose, no mount
    handoff = None

try:
    import fcntl
except ImportError:  # pragma: no cover - local Windows unit tests use the fallback.
    fcntl = None


def broker_command(command: dict, timeout: int = 3) -> dict:
    """Best-effort websocket command to the browser42 broker (close tab group)."""
    from websockets.sync.client import connect as websocket_connect
    with websocket_connect(BROKER, open_timeout=timeout, close_timeout=1) as socket:
        socket.send(json.dumps({"role": "client", "command": {"protocolVersion": 1, **command}}))
        return json.loads(socket.recv(timeout=timeout + 2))


def span_push(payload: dict) -> None:
    """Best-effort span ingest; monitoring must never break the sweep."""
    if not SPANS_ENABLED:
        return
    try:
        request = Request(SPANS_URL, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=1.5):
            pass
    except Exception:
        pass


def span_close_tab(slug: str, opened_at: int, status: str = "error") -> None:
    end_ms = int(time.time() * 1000)
    started_ms = opened_at * 1000
    span_push({
        "id": f"b42tab:{slug}", "src": "browser42", "svc": f"tab:{slug}", "svcid": f"tab:{slug}",
        "label": f"🖥️ {slug}", "status": status, "s": started_ms, "e": end_ms, "d": max(0, end_ms - started_ms),
        "meta": {"kind": "tab", "slug": slug},
    })


def span_watchdog_stale(slug: str, reason: str, stage: str, created_at: int,
                        first_activity_at: int, last_activity_at: int, current: int) -> None:
    """Emit a point span whenever the watchdog marks a task stale (same conventions as task-runner.py)."""
    now_ms = int(current) * 1000
    span_push({
        "id": f"b42:watchdog:{slug}:{reason}:{int(current)}", "src": "browser42", "svc": "watchdog", "svcid": slug,
        "label": f"stall:{reason}", "status": "failed", "s": now_ms, "e": now_ms, "d": 0,
        "meta": {"slug": slug, "reason": reason, "stage": stage, "created_at": created_at,
                 "first_activity_at": first_activity_at, "last_activity_at": last_activity_at},
    })


def notify_stalled(task: dict, failure: dict) -> bool:
    """Tell the owner the truth: the task stalled and its tab is being released (just below — and the
    reaper would reap a terminal task's tab within its interval anyway; keeping it would hold a lane
    up to MAX_TABS, a policy this file does not own). So the notice promises no tab in front: it links
    to the live view, where the browser is. Best-effort, like the spans."""
    if handoff is None or not NOTIFICATIONS_URL:
        return False
    slug = str(task.get("slug") or "")
    if failure.get("code") == "queue_timeout":
        # A task that never left the queue met a full browser: capacity, not a person's step. It was posted as
        # «נדרש אדם» under its own slug, one warning row per task (45 of the HP's 99 unread rows, DGO-2111 root 16).
        # Now it is ONE row under a stable id, new once a day. Its time is the day's FIRST timeout (a real moment, the
        # same all day, so the row is not news again within the day). Its text counts the day's timeouts, so a queue
        # that stays full shows in the number (the second reader: midnight was a false time, and a hidden count).
        at = int(task.get("updated_at") or time.time())
        day = at // 86400
        tally = DATA / ".capacity-day.json"
        try:
            seen = json.loads(tally.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seen = {}
        if seen.get("day") != day:
            seen = {"day": day, "first": at, "count": 0}
        seen["count"] = int(seen.get("count", 0)) + 1
        try:                                           # tmp + replace: a write cut short never resets the day
            tmp = tally.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(seen), encoding="utf-8")
            tmp.replace(tally)
        except OSError:
            pass
        body = (f"{seen['count']} משימות לא התחילו היום, האחרונה «{slug}»: התור של דפדפן הלשכה מלא (queue_timeout). "
                "זו קיבולת, לא צעד של אדם — משימות חדשות יתחילו כשהעומס ירד.")
        # the English twin (DGO-3313)
        body_en = (f"{seen['count']} tasks did not start today, the last one «{slug}»: the office browser's queue is full "
                   "(queue_timeout). This is capacity, not a person's step — new tasks will start when the load drops.")
        return handoff.notify_human("browser-capacity", body, handoff.view_link(), url=NOTIFICATIONS_URL,
                                    title="דפדפן הלשכה עמוס — משימות לא התחילו", since=seen["first"],
                                    title_en="The office browser is busy — tasks did not start", body_en=body_en)
    body = (f"המשימה «{slug}» נעצרה בשלב «{failure.get('stage', '?')}» ({failure.get('code', '?')}) "
            "והכרטיסייה שלה שוחררה. דפדפן הלשכה נמצא בקישור.")
    body_en = (f"The task «{slug}» stopped at the stage «{failure.get('stage', '?')}» ({failure.get('code', '?')}) "
               "and its tab was released. The office browser is at the link.")      # the English twin (DGO-3313)
    # a stall is no activity for a while, not a person's step: its title says what happened (handoff's default is
    # «נדרש אדם», which three stalls under load said on 12-14 while nothing waited for anyone)
    # ONE row for them all, the last one named (it comes back unread with its time): nothing waits for a person in any of
    # them, and a row for each task was 123 of the HP's last 500 (DGO-4636). The tasks themselves are on the app's list
    return handoff.notify_human("task-stalled", body, handoff.view_link(), url=NOTIFICATIONS_URL,
                                title=f"דפדפן הלשכה — משימה נעצרה: {slug}", since=task.get("updated_at"),
                                title_en=f"The office browser — a task stopped: {slug}", body_en=body_en)


@contextmanager
def task_lock(path: Path):
    lock_path = path.parent / ".lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def mark_stale(path: Path, task: dict, current: int) -> bool:
    with task_lock(path):
        task = json.loads(path.read_text(encoding="utf-8"))
        if task.get("state") not in ACTIVE:
            return False
        heartbeat = int(task.get("heartbeat_at", 0))
        stage = task.get("stage", "allocated")
        created_at = int(task.get("created_at", heartbeat))
        # Legacy/old-format tasks may lack first_activity_at; anchor on created_at — but
        # ONLY once the task has left the queue. An allocated task has done no activity and
        # must be governed exclusively by queue_timeout.
        raw_first = task.get("first_activity_at")
        first_activity = int(raw_first) if raw_first else (created_at if stage != "allocated" else 0)
        failure = None
        # FINAL-ARCHITECTURE clocks (see context/private/docs/browser42-final-architecture.md):
        # - a queued (allocated) task is NEVER killed by a wall clock; TOTAL_SECONDS is the
        #   maximum time a start may sit in the queue before the caller gives up on it.
        # - once a task has done ANY activity, the activity clock governs it: stalled iff
        #   nothing happened (heartbeat / stage transition / command) for STALL_SECONDS.
        # - TOTAL_SECONDS also caps total wall time measured from FIRST ACTIVITY, so a task
        #   that keeps heartbeating forever still cannot run away.
        last_activity = heartbeat
        for timing in (task.get("stage_timings") or {}).values():
            entered = int(timing.get("entered_at", 0))
            if entered > last_activity:
                last_activity = entered
        if stage == "allocated" and current - last_activity > ALLOCATED_STALL_SECONDS:
            failure = {"code": "queue_timeout", "message": f"task sat in the allocation queue with no activity for {ALLOCATED_STALL_SECONDS}s", "stage": stage}
        elif stage == "allocated" and current - created_at > TOTAL_SECONDS:
            failure = {"code": "queue_timeout", "message": "task never left the allocation queue", "stage": stage}
        elif first_activity and current - first_activity > TOTAL_SECONDS:
            failure = {"code": "task_timeout", "message": "task exceeded total budget since first activity", "stage": stage}
        elif first_activity and current - last_activity > STALL_SECONDS:
            failure = {"code": "stall_timeout", "message": f"no activity for {STALL_SECONDS}s", "stage": stage}
        if failure is None:
            return False
        task["state"] = "stalled"
        task["updated_at"] = current
        task["revision"] = task.get("revision", 0) + 1
        task["failure"] = failure
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(task, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
        with (path.parent / "events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": current, "event": "watchdog_stalled", "state": "stalled", "failure": failure}, sort_keys=True) + "\n")
        # The owner's notice — it says the tab is released, so it promises nothing the close below
        # takes away. Best-effort, like everything after the record.
        try:
            notify_stalled(task, failure)
        except Exception:
            pass
        # Release the tab group and close its lane on any-concurrency. Best-effort.
        try:
            broker_command({"action": "close", "slug": task.get("slug")})
        except Exception:
            pass
        try:
            span_close_tab(task.get("slug"), created_at, "error")
        except Exception:
            pass
        try:
            span_watchdog_stale(task.get("slug"), failure["code"], stage, created_at, first_activity, last_activity, current)
        except Exception:
            pass
        return True


# A task no clock governs (finished, closed, stalled …) is read once, not every pass: it becomes active again only
# by a write, which changes its file. The HP, 2026-12-04 (DGO-2818): 785 tasks, 784 of them done, each read, locked
# and read again every 5 s — 46 min of CPU a day, the container held back by its cap in 69% of its periods. Keyed by
# the file's (mtime, size, inode), and only for a file not written in the last second; the hourly prune pass forgets
# it all besides.
_settled: dict = {}


def sweep(current=None) -> list[str]:
    current = int(time.time()) if current is None else current
    stalled, seen = [], set()
    for path in TASKS.glob("*/task.json"):
        try:
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size, st.st_ino)
            seen.add(path)
            if _settled.get(path) == sig:
                continue
            task = json.loads(path.read_text(encoding="utf-8"))
            if task.get("state") not in ACTIVE:
                # remembered only once its time is a second old (git's rule for its index): two writes within one tick
                # of the clock can share mtime, size and a reused inode (the second reader measured it on this kernel)
                if time.time_ns() - st.st_mtime_ns > 1_000_000_000:
                    _settled[path] = sig
                continue
            _settled.pop(path, None)
            if mark_stale(path, task, current):
                stalled.append(task.get("slug", path.parent.name))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    for path in [p for p in _settled if p not in seen]:     # pruned, or moved away
        del _settled[path]
    return stalled


def prune(current=None, limit: int = PRUNE_LIMIT) -> dict:
    """Remove task directories nobody drives and MCP output files past their keep (RETENTION above).

    A task directory is first moved to a tombstone under PRUNED and then deleted, so a delete cut short
    never leaves a half directory in tasks/ (where the reaper and the next pass would read it), and its
    slug is free at once; the next pass finishes what is left there. Dot-entries are never pruned
    (`output/.gitkeep` is the checkout's), and one pass removes at most `limit` entries so a backlog
    cannot hold up the stall sweep."""
    current = time.time() if current is None else current
    removed = {"tasks": 0, "output": 0}
    if PRUNED.is_dir():
        for tombstone in PRUNED.iterdir():
            shutil.rmtree(tombstone, ignore_errors=True)
    if TASK_KEEP_DAYS > 0:
        cutoff = current - TASK_KEEP_DAYS * 86400
        for path in TASKS.glob("*/task.json"):
            if removed["tasks"] >= limit:
                break
            try:
                if path.stat().st_mtime > cutoff:
                    continue
                if json.loads(path.read_text(encoding="utf-8")).get("state") in ACTIVE:
                    continue
                PRUNED.mkdir(exist_ok=True)
                tombstone = PRUNED / f"{path.parent.name}-{int(current)}"
                path.parent.rename(tombstone)
                shutil.rmtree(tombstone, ignore_errors=True)
                removed["tasks"] += 1
            except (OSError, ValueError):
                continue
    if OUTPUT_KEEP_DAYS > 0 and OUTPUT.is_dir():
        cutoff = current - OUTPUT_KEEP_DAYS * 86400
        for entry in OUTPUT.iterdir():
            if removed["output"] >= limit:
                break
            try:
                if entry.name.startswith(".") or entry.lstat().st_mtime > cutoff:
                    continue
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                removed["output"] += 1
            except OSError:
                continue
    return removed


if __name__ == "__main__":
    pruned_at = 0.0
    while True:
        for slug in sweep():
            print(f"task stalled: {slug}", flush=True)
        if time.time() - pruned_at >= PRUNE_EVERY_SECONDS:
            pruned_at = time.time()
            _settled.clear()                                 # every task read again on the next pass
            removed = prune()
            if removed["tasks"] or removed["output"]:
                print(f"pruned {removed['tasks']} task(s) older than {TASK_KEEP_DAYS} d and "
                      f"{removed['output']} MCP output(s) older than {OUTPUT_KEEP_DAYS} d", flush=True)
        time.sleep(INTERVAL)