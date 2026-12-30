#!/usr/bin/env python3
"""outbox.py — the ticket writes that found no path to Plane, kept until one is back (DGO-1100, any-201).

`tasks start|done|comment|take|attach|label|unlabel|link|new|edit|rm` and `plan` are WRITES. When this office has no path
to its Plane — it does not run the app here and no linked office publishes it, or the door that does
is not answering, or the herd's hub is not answering either — a write used to fail and the words were
lost. They are kept here instead, in the order they were asked for, and sent by the first run that
HAS a path (hooks/tasks and hooks/plan flush before they do their own work), or on demand:

    ./dgo project-pln tasks flush

The store is this office's own: `<repo>/.state/outbox/project-pln/` (git-ignored; `PLN_OUTBOX_DIR`
moves it, which is how the test runs it in a scratch directory).
- `pending/<seq>/entry.json` — one write: its verb, its arguments, and the files it carried.
- `last-seen` — when this office last reached Plane, which is what an offline read answers with.

The order is the files' own: `<seq>` is zero-padded, one past the last that waits, and claimed under a lock, so the
queue replays in the order it was written and two runs never claim the same number. An entry is removed only after
its command answered success, so nothing is lost; a command that failed stops the queue (order is
the contract), and the entry stays for the next attempt. The one exception is an `attach` that Plane
answered and refused part of FOR GOOD (exit ANSWERED_REFUSED: a file type it takes not): the rest
landed, a replay cannot change the answer, so it is said and leaves the queue. A
request that Plane accepted and whose answer died on the way back still looks unsent here, and is sent again: an item
or a comment goes out under the entry's own `key`, and Plane answers the second with the first (tasks.py WRITE_KEY).
Not closed for a write that goes through the herd's hub (`dgo via`): the key does not travel, the hub gives its own.
State changes (`start`, `done`, `take`) and `plan` are upserts and say the same thing twice harmlessly.

NOTHING WAITS ON THE QUEUE WITHOUT END (DGO-2578; issues/…one-slow-attach-in-the-plane-outbox…). Every verb flushes
before its own work, and one replayed attach that never ended held every Plane write of the HP from 18:04 to 18:36 on
2026-11-25 (load 60–126): the replay had no limit, and every other run waited on its lock. Now:
- two locks: `lock` only numbers a new entry (milliseconds), so `queue` never waits on a replay; `replay.lock` is held
  by the ONE flush that sends. A flush that finds another one sending exits BUSY at once — the hooks then keep their
  own WRITE behind the queue (its place in the order) and try one flush more, so it is never left waiting for a
  sender that just ended; a read goes on. An entry is built aside and moved in whole, so a sending flush never reads
  half of one; it reads the queue again after each entry, so a write kept while it sends usually goes out with it.
- one replay runs at most REPLAY_S (600 s: the applier's own retries end inside it, so a replay is cut only when
  something hangs), in a process group of its own, ended whole at the limit or when the flush is told to stop
  (TERM, HUP unless ignored, Ctrl-C). A flush killed outright leaves its group's id in `replaying`, and the next
  flush ends that group first — or, when it cannot see or end it (another user's, or another PID namespace: the
  HP's root in bina-ds shares this outbox), waits for it, at most ORPHAN_S after it began. An entry whose replay
  was cut, by any of these, stays first in line and is not tried again before RETRY_S: every verb flushes first and
  each would pay the limit again, and the cut replay's `docker exec` may still be finishing inside the container,
  so an early retry could race it (a comment written twice is the window above).
- one flush starts no entry after FLUSH_S; what is left waits in line.
- the flush a VERB starts does not live inside that verb (`send`, DGO-4716): it is a process of its own, no child of
  the caller's and in no group or session of his. Inside it, a caller's own limit (`timeout 40 dgo … show`, an agent's
  tool call that ran out) cut the write that was going out, and the cut wrote RETRY_S on it with the whole queue behind. On a loaded
  machine one write takes minutes, so every short caller did it again: on 2026-12-29 the HP's queue stood for more than
  an hour at 12-14 writes, and what had been cut HAD landed and was sent again — one `new` made six items. The caller
  shows what the sender says and waits for it as before; a READ waits READ_WAIT_S at most, then answers. (A systemd unit
  that ends still takes its sender with it, as it took the flush: the head is then postponed.)
What is NOT closed: while the head waits for its retry, or after a send that failed, a run's own write goes out live
ahead of it (the hooks' `flush || true`, as before for a failure) — a queued `start` may land after a live `done`. A
send that fails for another reason, one that may pass (exit 1), still stops the queue at its head. A write Plane
refuses for good (the item it names does not exist: exit ANSWERED_REFUSED), or whose words are no command, no longer
does: it is set aside in `held/`, kept and said (DGO-3094). An entry another user wrote is sent only by a run that can
also take it out of the queue — never from here, to be sent again by its owner's. `tasks batch` is not counted a
write by hooks/tasks, so it is never kept. A flush of the code before `replay.lock` holds `lock` while it sends: this
lands on an office when none runs there.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DEFAULT_DIR = os.environ.get("PLN_OUTBOX_DIR") or os.path.join(REPO, ".state", "outbox", "project-pln")
WRITE_VERBS = ("start", "done", "comment", "take", "attach", "label", "unlabel", "link", "new", "edit", "rm", "item",
               "plan")   # new/edit/rm/item: DGO-1252; unlabel was a write the list had missed
#: The exit of a write Plane ANSWERED and refused part of (tasks.py `attach`: a file it takes no such type of —
#: the others landed). Sent and said; never sent again. The same number is tasks.py's ANSWERED_REFUSED.
ANSWERED_REFUSED = 4
#: The exit of a write refused for its LANGUAGE (tasks.py's LANGUAGE_REFUSED, kept_language.py's REFUSED, DGO-3486). This
#: office's own replay only warns, but a replay sent through the hub is refused there — the hub does not know it is one
#: (the second reader) — and so is one where the rule or the language differs: never sendable, set aside like the above.
LANGUAGE_REFUSED = 6
#: The exit of a write whose own words are wrong (tasks.py's USAGE_REFUSED: a flag it does not know). A write kept while
#: another run was sending is kept unread, so the refusal comes at the replay — exit 1 there read as «maybe next time»,
#: and one `done … --proof` held every Plane write of the HP behind it for twenty minutes (2026-12-27, DGO-4511).
USAGE_REFUSED = 7
#: flush's exit when another run is sending the queue right now: the hooks keep a write behind it (above)
BUSY = 5


def _seconds(name: str, default: float) -> float:
    """A limit from the environment (the test shortens them); a value that is not a number is the default — never
    an error here, where it would stop `queue` too and lose the write it was keeping."""
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


REPLAY_S = _seconds("PLN_OUTBOX_REPLAY_S", 600)
FLUSH_S = _seconds("PLN_OUTBOX_FLUSH_S", 900)
RETRY_S = _seconds("PLN_OUTBOX_RETRY_S", 600)
ORPHAN_S = _seconds("PLN_OUTBOX_ORPHAN_S", 1200)
#: how long a READ waits for the queue it started: on a machine at rest one write is out within it, and the read shows it
READ_WAIT_S = _seconds("PLN_OUTBOX_READ_WAIT_S", 5)


def log(msg: str) -> None:
    print(f"[project-pln] {msg}", flush=True)


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


@contextlib.contextmanager
def locked(d: str, name: str = "lock", wait: float | None = None):
    """One holder at a time, across processes and across two `dgo` runs typed at once. Yields True once held; with
    `wait`, gives up after that many seconds and yields False instead (another run holds it)."""
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w") as fh:
        held = True
        if wait is None:
            fcntl.flock(fh, fcntl.LOCK_EX)
        else:
            end = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= end:
                        held = False
                        break
                    time.sleep(0.1)
        try:
            yield held
        finally:
            if held:
                fcntl.flock(fh, fcntl.LOCK_UN)


def pending(d: str) -> list:
    p = os.path.join(d, "pending")
    if not os.path.isdir(p):
        return []
    return sorted(x for x in os.listdir(p) if os.path.isdir(os.path.join(p, x)))


def count(d: str) -> int:
    return len(pending(d))


def queue(d: str, verb: str, args: list, copies: list, key: str = "") -> int:
    """Keep one write: its verb, its arguments, and a copy of every file it carried (the plan file of
    `plan`, the documents of `attach`). Returns the number waiting — what the reply says."""
    if not well_formed(verb, args):
        # refused HERE, where its caller still hears it: kept, it could never be sent (DGO-3094: desk.to_items
        # queued `[<ref>, --comment, …]`, and its replay ran `tasks <ref> --comment …`)
        raise ValueError("a tasks write is kept with its verb first — %s %s" % (verb, " ".join(map(str, args[:2]))))
    with locked(d):
        p = os.path.join(d, "pending")
        # one past the LAST that waits — never a gap a partial flush left at the head, which sorts before what is older
        seq = max([int(n) for n in pending(d) if n.isdigit()] or [0]) + 1
        entry = os.path.join(p, "%06d" % seq)
        while os.path.exists(entry):                 # the same sequence twice can only be a leftover
            seq += 1
            entry = os.path.join(p, "%06d" % seq)
        # built aside and moved in whole: the flush that sends does not take this lock, and must never read half of it
        work = os.path.join(d, "building", "%06d-%d" % (seq, os.getpid()))
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(os.path.join(work, "files"))
        mapped, files = {}, {}
        for i, src in enumerate(copies):
            if not os.path.isfile(src):
                continue
            # by its OWN name, in a directory of its own (two files of one write may share a name): an attach
            # replayed from here lands on the item as the file the person named, not «0-<name>» — which is
            # also what lets the replay see the files that landed before the line went down (DGO-1628)
            os.makedirs(os.path.join(work, "files", str(i)))
            shutil.copy2(src, os.path.join(work, "files", str(i), os.path.basename(src)))
            dst = os.path.join(entry, "files", str(i), os.path.basename(src))   # where it will be read from
            mapped[src] = dst
            files[src] = dst
        # the arguments travel as typed, with each carried file named by its copy — the same rewrite
        # `dgo via --put` does, and the reason `--comment @<file>` keeps its `@`
        new_args = [mapped[a] if a in mapped
                    else "@" + mapped[a[1:]] if a.startswith("@") and a[1:] in mapped else a
                    for a in args]
        with open(os.path.join(work, "entry.json"), "w", encoding="utf-8") as fh:
            # its key goes with it: a write that died on the way may have landed, and is sent again under the same one
            json.dump({"seq": seq, "created": now(), "verb": verb, "args": new_args, "files": files,
                       "key": key or os.urandom(12).hex()}, fh, ensure_ascii=False)
        os.makedirs(p, exist_ok=True)
        # root's write is the owner's to send and take out too — and so is what root kept here before this line
        _own(os.path.join(d, "building"), d)
        _own(p, d)
        for attempt in range(5):
            try:
                os.rename(work, entry)
                break
            except PermissionError:                  # /mnt/c: Windows holds a file of it open a moment (an indexer)
                if attempt == 4:
                    raise
                time.sleep(0.2)
        return len(pending(d))


def dgo() -> str:
    return os.environ.get("PLN_BBOX") or os.path.join(REPO, "dgo")


def _started(pid: int) -> str:
    """A process's start time (/proc/<pid>/stat, field 22) — what tells a recorded process from a later one that was
    given its number. "" where there is no such process, or no /proc."""
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as fh:
            stat = fh.read()
        return stat[stat.rfind(")") + 2:].split()[19]
    except (OSError, IndexError):
        return ""


def _pid_ns() -> str:
    """This process's PID namespace ("pid:[4026531836]"): a recorded pid means something only inside the same one."""
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return ""


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:                          # there, and not this user's
        return True


def _end(pgid: int, p: subprocess.Popen | None = None) -> bool:
    """End a replay's whole process group — the dgo, its python, its docker client: TERM, then KILL what stayed.
    True when the group is gone; False when it is not this user's to end."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        end = time.monotonic() + 3
        while time.monotonic() < end:
            if p is not None:
                p.poll()                             # the leader is ours: reap it, or it stays in the group
            if not _group_alive(pgid):
                return True
            time.sleep(0.1)
    return not _group_alive(pgid)


def _boot_time() -> float:
    try:
        with open("/proc/stat", encoding="utf-8") as fh:
            return float(next(ln.split()[1] for ln in fh if ln.startswith("btime ")))
    except (OSError, ValueError, StopIteration, IndexError):
        return 0.0


def _end_orphan(d: str):
    """A flush killed outright left its replay running. Under replay.lock nothing else of THIS namespace can be
    replaying, so the recorded leader — the same process, by its start time — still alive is that orphan: its group
    is ended, and the head (its entry: nothing newer is numbered before it) is postponed BEFORE the mark goes.
    Nothing else is ever ended: a leader gone while its group lives cannot be told from a stranger's group that was
    given the number later, and this may run as root. A mark from before the machine started is stale.
    True: one was ended; False: none; None: one may still run where this run cannot see, read or end it (another
    PID namespace, another user's) — the queue waits for it, at most ORPHAN_S after it began."""
    mark = os.path.join(d, "replaying")
    try:
        mtime = os.path.getmtime(mark)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    age = time.time() - mtime
    if age < 0:                                      # a clock that jumped back: counted from now, never stretched
        with contextlib.suppress(OSError):
            os.utime(mark)
        age = 0.0
    try:
        with open(mark, encoding="utf-8") as fh:
            pid_s, started, ns = (fh.read().split() + ["", "", ""])[:3]
        pid = int(pid_s)
    except ValueError:
        pid, started, ns = 0, "", ""
    except OSError:                                  # there and not readable here (another user's): it may still run
        return None if age < ORPHAN_S else False
    ended = False
    if mtime < _boot_time():
        pass                                         # stale: nothing of it survived the restart
    elif ns and ns != _pid_ns():
        if age < ORPHAN_S:
            return None
    elif pid and started and _started(pid) == started:
        log("שליחה של ריצה שנקטעה עוד רצה — מסיים אותה לפני שממשיכים")
        if not _end(pid):
            if age < ORPHAN_S:
                return None
        else:
            ended = True
            names = pending(d)
            if names:
                _postpone(os.path.join(d, "pending", names[0]))
    elif pid and not _started(pid) and _group_alive(pid) and age < ORPHAN_S:
        return None                                  # its leader is gone, members may run: waited for, never ended
    with contextlib.suppress(OSError):
        os.remove(mark)
    return ended


def replay(d: str, cmd: list, env: dict):
    """Run one kept write in a process group of its own; its exit, or None when it ran past REPLAY_S and was ended.
    TERM and HUP end it as Ctrl-C does — it is not in the caller's group, so a caller's `timeout` would not reach it.
    The handlers are in place before it starts, and the mark is written inside the guard: whatever stops this run,
    the group is ended or named."""
    def stop(signum, _frame):
        raise SystemExit(128 + signum)

    old = {}
    for s in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(s) is signal.SIG_IGN:   # a `nohup`'d flush keeps ignoring the terminal's end
            continue
        with contextlib.suppress(ValueError):       # not the main thread: no handler, the mark still names the group
            old[s] = signal.signal(s, stop)
    mark = os.path.join(d, "replaying")
    p, gone = None, True
    try:
        p = subprocess.Popen(cmd, env=env, start_new_session=True)
        with open(mark, "w", encoding="utf-8") as fh:
            fh.write("%d %s %s\n" % (p.pid, _started(p.pid), _pid_ns()))
        return p.wait(timeout=REPLAY_S)
    except subprocess.TimeoutExpired:
        gone = False
        gone = _end(p.pid, p)
        return None
    except BaseException:
        if p is not None:
            gone = False                             # a second signal inside _end leaves it False: the mark stays
            gone = _end(p.pid, p)
        raise
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        if gone:                                     # the group is confirmed gone, or ended by itself: unnamed now
            with contextlib.suppress(OSError):
                os.remove(mark)


def _rewrite(entry: str, e: dict) -> None:
    tmp = os.path.join(entry, "entry.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(e, fh, ensure_ascii=False)
    os.replace(tmp, os.path.join(entry, "entry.json"))


def _removed(entry: str) -> bool:
    """Take a sent entry out of the queue; False (said) when it is still there — another user's files — so the run
    stops rather than send it again."""
    shutil.rmtree(entry, ignore_errors=True)
    if os.path.exists(entry):
        log("%s: נשלח, אך אי אפשר להוציא אותו מהתור (הרשאות) — נעצר" % os.path.basename(entry))
        return False
    return True


def well_formed(verb: str, args: list) -> bool:
    """A replay runs `tasks <args>` (or `plan <args>`), so a tasks write's words begin with its own verb — what
    hooks/tasks queues, `"${PASSTHRU[@]}"` with VERB its first."""
    return verb == "plan" or bool(args) and args[0] == verb


def _removable(entry: str) -> bool:
    """Can THIS run take the entry out of the queue once it is sent? An entry another user wrote (the HP's root in
    bina-ds shares this outbox) cannot be removed by a run of abc: sent from here, it would stay first in line and
    its owner's next run would send it again — a comment written twice. Such an entry waits for a run that can."""
    for top, _dirs, _files in os.walk(entry):
        if not os.access(top, os.W_OK | os.X_OK):
            return False
    return os.access(os.path.dirname(entry), os.W_OK | os.X_OK)


def _own(path: str, d: str) -> None:
    """What root keeps here belongs to the outbox's owner. Azaria writes as root (bina-ds) into the checkout's outbox,
    which its owner's runs flush too: a root-owned entry is one they can neither take out once sent nor set aside, so
    it waited for a root run with a path to Plane — 15 writes from 2026-12-07 14:02 to 12-09 (DGO-3094). Nothing on
    a system without uids, or when the owner is root itself."""
    if getattr(os, "geteuid", lambda: -1)() != 0:
        return
    try:
        st = os.stat(d)
    except OSError:
        return
    if st.st_uid == 0:
        return
    for top, _dirs, files in os.walk(path):
        for p in [top] + [os.path.join(top, f) for f in files]:
            with contextlib.suppress(OSError):
                os.chown(p, st.st_uid, st.st_gid)


def _set_aside(d: str, entry: str, e: dict, why: str) -> bool:
    """A write that no replay can ever send — Plane answered that its item does not exist, or its words are not a
    command — leaves the line KEPT, in `held/<seq>-<verb>-<ref>`, and is said: first in line it would hold every later
    write of this office for good (DGO-3094, 2026-12-07: 21 writes behind one comment on a ref that never existed;
    the same on vps1, 2026-11-09 — issues/a-queued-attach-replays-a-staged-path-…, its last open task)."""
    args = [str(a) for a in e.get("args") or []]
    ref = next((a for a in args if re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", a)), "")
    name = "-".join(x for x in (os.path.basename(entry), e.get("verb") or "", ref) if x)
    # a queue that emptied numbers from 000001 again: the same name may be held already, and a rename onto it fails —
    # which would hold the line exactly as the entry did (the second reader, DGO-3094)
    if os.path.exists(os.path.join(d, "held", name)):
        name += time.strftime("-%Y%m%d-%H%M%S")
    dst = os.path.join(d, "held", name)
    try:
        os.makedirs(os.path.join(d, "held"), exist_ok=True)
        _own(os.path.join(d, "held"), d)
        os.rename(entry, dst)
    except OSError as err:
        log("%s: %s — ואי אפשר להעביר אותו ל-held/ (%s); נעצר, %d ממתין" % (os.path.basename(entry), why, err, count(d)))
        return False
    log("%s: %s — נשמר ב-held/%s ולא יישלח שוב; %d ממתין" % (os.path.basename(entry), why, name, count(d)))
    return True


def _postpone(entry: str, e: dict | None = None) -> None:
    """The entry's replay was cut: it may still land (its `docker exec` goes on in the container), so it is not sent
    again before RETRY_S."""
    try:
        if e is None:
            with open(os.path.join(entry, "entry.json"), encoding="utf-8") as fh:
                e = json.load(fh)
        e["next_try"] = time.time() + RETRY_S
        _rewrite(entry, e)
    except (OSError, ValueError) as err:
        log("לא נרשם מתי לנסות שוב (%s)" % err)


def flush(d: str, quiet: bool = False) -> int:
    """Send what is waiting, oldest first, and stop at the first failure (order is the contract) — or at a replay past
    REPLAY_S, or after FLUSH_S; BUSY at once when another run is sending (the module's note)."""
    if os.environ.get("PLN_OUTBOX_REPLAY"):
        # Inside a replay this queue is being sent already, by the flush that holds its lock, so a
        # second flush would wait for that lock forever. Measured 2026-11-05 on vps1: hooks/plan flushes
        # before its apply, also when it IS the replay; a queued plan hung there, and every later write
        # of the office waited behind the same lock (nine writers from five sessions, 75 minutes).
        return 0
    with locked(d, "replay.lock", wait=1.0) as held:
        if not held:
            log("התור נשלח עכשיו בריצה אחרת — לא ממתין לה; %d ממתין" % count(d))
            return BUSY
        with locked(d, wait=2.0) as free:            # a flush of the code before replay.lock sends under `lock`
            pass
        if not free:
            log("התור נשלח עכשיו בריצה אחרת (גרסה קודמת) — לא ממתין לה; %d ממתין" % count(d))
            return BUSY
        orphan = _end_orphan(d)
        if orphan is None:
            log("שליחה של ריצה שנקטעה אולי עוד רצה, ומכאן אי אפשר לסיים אותה (משתמש אחר או קונטיינר) — התור ממתין"
                " לה; %d ממתין" % count(d))
            return 3
        if not pending(d):
            if not quiet:
                log("התיבה ריקה — אין כתיבה שממתינה")
            return 0
        sent = 0
        began = time.monotonic()
        while True:
            names = pending(d)                       # again after each entry: one kept meanwhile goes out with this run
            if not names:
                break
            name = names[0]
            if time.monotonic() - began > FLUSH_S:
                log("נגמר הזמן של ריצה אחת (%d ש׳) — נשלחו %d, %d נשארו בתור" % (FLUSH_S, sent, len(names)))
                return 3
            entry = os.path.join(d, "pending", name)
            try:
                with open(os.path.join(entry, "entry.json"), encoding="utf-8") as fh:
                    e = json.load(fh)
            except (FileNotFoundError, ValueError):
                log("%s: קובץ פגום בתיבה — מדלג" % name)
                sent += 1
                if not _removed(entry):                      # nothing recoverable in it
                    return 3
                continue
            except OSError as err:                           # there, and not readable this moment: kept, never dropped
                log("%s: לא נקרא (%s) — נשאר בתור, %d ממתין" % (name, err, len(names)))
                return 3
            again = float(e.get("next_try") or 0)
            if time.time() < again <= time.time() + RETRY_S:   # a clock that jumped back never stretches the wait
                log("הראשון בתור נקטע בניסיון הקודם — ינוסה שוב ב-%s; %d ממתין"
                    % (time.strftime("%H:%M", time.localtime(again)), len(names)))
                return 3
            verb = e.get("verb") or ""
            if not _removable(entry):
                log("%s: נכתב על ידי משתמש אחר — יישלח בריצה שלו, שיכולה גם להוציא אותו מהתור; %d ממתין"
                    % (name, len(names)))
                return 3
            if not well_formed(verb, e.get("args") or []):
                if not _set_aside(d, entry, e, "אינו פקודה (המילים לא מתחילות ב-%s)" % (verb or "פועל")):
                    return 3
                continue
            cmd = [dgo(), "project-pln", "plan" if verb == "plan" else "tasks"] + list(e.get("args") or [])
            log("בתור — נשלח עכשיו: %s" % " ".join(cmd[1:]))
            env = dict(os.environ)
            env["PLN_OUTBOX_REPLAY"] = "1"          # never queue again from inside a replay
            if not e.get("key"):                    # kept by the code before keys: one is given now, for every send
                e["key"] = os.urandom(12).hex()
                with contextlib.suppress(OSError):
                    _rewrite(entry, e)
            env["PLN_WRITE_KEY"] = e["key"]
            if verb == "plan":                      # an upsert has no use for one, and must not hand it to what it runs
                del env["PLN_WRITE_KEY"]
            try:
                rc = replay(d, cmd, env)
            except OSError as err:
                log("לא נשלח (%s) — נשאר בתור, %d ממתין" % (err, count(d)))
                return 3
            except BaseException:                    # this run was told to stop mid-send: cut, as at the limit
                _postpone(entry, e)
                raise
            if rc is None:
                _postpone(entry, e)
                log("לא נשלח תוך %d ש׳ — הופסק; נשאר ראשון בתור וינוסה שוב בעוד %d דק׳, %d ממתין"
                    % (REPLAY_S, RETRY_S // 60, count(d)))
                return 3
            if rc == ANSWERED_REFUSED:
                # Plane ANSWERED and refused: the item it names does not exist (tasks.py `find`, any verb), or — an
                # attach — part of its files (a type it takes not) while the rest landed. Sending it again cannot
                # change the answer, and kept first in line it would stop every later write of this office behind it
                # for good (DGO-1628's second reader). Which of the two the replay said is in the lines above, so the
                # entry leaves the line KEPT in held/, never deleted: an attach on a missing item landed nothing, and
                # its copies are the only ones (the second reader, DGO-3094).
                why = "Plane ענה וסירב (נאמר למעלה)" if verb == "attach" else "Plane ענה שאין פריט כזה (נאמר למעלה)"
                if not _set_aside(d, entry, e, why):
                    return 3
                continue
            if rc == LANGUAGE_REFUSED:
                if not _set_aside(d, entry, e, "נדחה: הטקסט אינו בשפת הלשכה (נאמר למעלה, DGO-3486)"):
                    return 3
                continue
            if rc == USAGE_REFUSED:
                if not _set_aside(d, entry, e, "הפקודה עצמה שגויה (נאמר למעלה), ושליחה חוזרת לא תשנה זאת"):
                    return 3
                continue
            if rc != 0:
                log("לא נשלח (exit %d) — נשאר בתור, %d ממתין" % (rc, count(d)))
                return 3
            sent += 1
            if not _removed(entry):
                return 3
        log("נשלחו %d — התיבה ריקה" % sent)
        return 0


def _sender(d: str, quiet: bool, out: int, tell: int) -> None:
    """The process that sends, after the forks: its own session, its words to `out`, its exit to `tell`. Never returns."""
    rc = 3
    try:
        nul = os.open(os.devnull, os.O_RDONLY)
        for fd, to in ((nul, 0), (out, 1), (out, 2)):
            os.dup2(fd, to)
        # nothing else of the caller's stays open here: a lock his shell holds on a descriptor would be held on by us
        os.closerange(3, tell)
        os.closerange(tell + 1, 65536)
        rc = flush(d, quiet)
    except SystemExit as err:                        # told to stop mid-send: flush has postponed the entry
        rc = err.code if isinstance(err.code, int) else 3
    except BaseException as err:  # noqa: BLE001 — said to whoever waits; there is no one above to raise to
        log("השליחה נעצרה באמצע, ומה שלא נשלח נשאר בתור: %s" % err)
    finally:
        with contextlib.suppress(OSError, ValueError):
            sys.stdout.flush()
            sys.stderr.flush()
        with contextlib.suppress(OSError):           # the caller may be gone by now
            os.write(tell, b"%d" % rc)
        os._exit(rc & 255)


def send(d: str, quiet: bool = False, read: bool = False) -> int:
    """`flush` in a process that outlives the caller (the module's note): its words are shown as they come and its exit
    is ours. A caller that is stopped leaves it sending. With `read`, waited for READ_WAIT_S at most, then BUSY."""
    if os.environ.get("PLN_OUTBOX_REPLAY") or not pending(d):
        return flush(d, quiet)                       # nothing to send: no process for it
    sys.stdout.flush()
    with tempfile.TemporaryFile() as out:
        hear, tell = os.pipe()
        first = os.fork()
        if first == 0:
            try:
                os.setsid()
                if os.fork():                        # the sender is nobody's child: a tool that ends its caller by
                    os._exit(0)                      # walking the process tree does not find it
            except BaseException:  # noqa: BLE001
                os._exit(3)                          # `tell` closes unsaid: the caller reads an end with no exit
            _sender(d, quiet, out.fileno(), tell)
        os.close(tell)
        os.waitpid(first, 0)
        shown, end = 0, time.monotonic() + READ_WAIT_S
        try:
            while True:
                done = bool(select.select([hear], [], [], 0.2)[0])
                said = os.pread(out.fileno(), 1 << 20, shown)
                shown += len(said)
                with contextlib.suppress(OSError):   # `… | head -3`: nobody reads us any more, the sender goes on
                    sys.stdout.buffer.write(said)
                    sys.stdout.buffer.flush()
                if done and not said:
                    code = os.read(hear, 8)
                    if not code:                     # the sender itself was killed; the next run ends what it left
                        log("השליחה נעצרה באמצע; %d ממתין" % count(d))
                    return int(code) if code else 3
                if read and not done and time.monotonic() > end:
                    log("%d כתיבות ממתינות ונשלחות עכשיו ברקע — הקריאה לא מחכה להן" % count(d))
                    return BUSY
        finally:
            os.close(hear)


def seen(d: str) -> int:
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "last-seen"), "w", encoding="utf-8") as fh:
        fh.write(now() + "\n")
    return 0


def last_seen(d: str) -> str:
    try:
        with open(os.path.join(d, "last-seen"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def main(argv: list) -> int:
    d = DEFAULT_DIR
    while argv[:1] in (["--dir"],):
        d = argv[1]
        argv = argv[2:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    verb, rest = argv[0], argv[1:]
    if verb == "queue":
        want, copies, args, key, i = "", [], [], "", 0
        while i < len(rest):
            a = rest[i]
            if a == "--verb":
                want = rest[i + 1]
                i += 2
                continue
            if a == "--key":                         # said, never read from the environment: one caller may keep many
                key = rest[i + 1]
                i += 2
                continue
            if a == "--copy":
                copies.append(rest[i + 1])
                i += 2
                continue
            if a == "--":
                args = rest[i + 1:]
                break
            i += 1
        if not want or want not in WRITE_VERBS or not args:
            sys.stderr.write("usage: outbox.py queue --verb <verb> [--key KEY] [--copy FILE]… -- <args…>\n")
            return 2
        try:
            print(queue(d, want, args, copies, key))
        except ValueError as err:
            sys.stderr.write("outbox.py queue: %s\n" % err)
            return 2
        return 0
    if verb == "flush":
        return flush(d, quiet="--quiet" in rest)
    if verb == "send":
        return send(d, quiet="--quiet" in rest, read="--read" in rest)
    if verb == "count":
        print(count(d))
        return 0
    if verb == "seen":
        return seen(d)
    if verb == "lastseen":
        print(last_seen(d))
        return 0
    sys.stderr.write("unknown command %r\n" % verb)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
