from __future__ import annotations

import asyncio
import glob
import json
import os
import platform
import re
import socket
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import docker
import desk
import history
import prune
import windows_disk
import requests  # the docker SDK's own transport (its dependency): a cleanup's read timeout is its exception
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, Response

# ── Sentry/GlitchTip error reporting (platform standard) ──────────────────────────
# Wired declaratively: glitchtip-push mints this service's project + deterministic DSN into
# MACHINE_SENTRY_DSN in .env; compose maps it to SENTRY_DSN. No-op if unset. sentry-sdk
# auto-enables the FastAPI/Starlette integration.
_SENTRY_DSN = os.getenv("SENTRY_DSN")
if _SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=_SENTRY_DSN,
            environment=os.getenv("SENTRY_ENVIRONMENT", os.getenv("DEPLOYMENT_NAME", "production")),
            release=os.getenv("SENTRY_RELEASE"),
            traces_sample_rate=0.0,
            send_default_pii=False,
        )
    except Exception:  # never let telemetry break the app
        pass

APP_ROOT = Path(__file__).parent
HOST_ROOT = Path(os.getenv("HOST_ROOT", "/host/root"))
DEPLOYMENT_PATH = Path(os.getenv("DEPLOYMENT_PATH", "/host/root/root/digital-office"))
POLL_TIMEOUT_S = float(os.getenv("MACHINE_DU_TIMEOUT_S", "20"))
# the declared cleanup (prune.py) is on without being listed — the owner's standing yes (DGO-2874); `-<id>` turns it off
CLEANUP_ALLOWED_ACTIONS = prune.allowed_actions(os.getenv("MACHINE_CLEANUP_ALLOWED_ACTIONS", ""))
DEPLOYMENT_NAME = os.getenv("DEPLOYMENT_NAME", "bina-deployment")
MAX_STAT_WORKERS = int(os.getenv("MACHINE_STAT_WORKERS", "8"))
OVERVIEW_CACHE_TTL_S = float(os.getenv("MACHINE_OVERVIEW_CACHE_TTL_S", "8"))
# The heavy disk walk (`du` of /var/lib/docker, /usr, the logs, home, the deployment, and `docker system df`)
# is taken again at most this often while a screen is open. Once a minute it re-walked EXF's 67 GB Docker
# tree all the time the owner watched it, on a 2-vCPU server the provider was throttling (DGO-1231); the
# folder sizes it shows do not move by the minute, and the disk's own use beside them stays live.
STORAGE_HEAVY_TTL_S = float(os.getenv("MACHINE_STORAGE_HEAVY_TTL_S", "900"))
# Background collector: keep the overview cache warm off the request path so the
# page loads instantly. Poll fast only while it's actually being watched (a
# request within ACTIVE_WINDOW_S), then relax to an idle heartbeat — light + optimised.
REFRESH_INTERVAL_S = float(os.getenv("MACHINE_REFRESH_INTERVAL_S", "10"))
ACTIVE_WINDOW_S = float(os.getenv("MACHINE_ACTIVE_WINDOW_S", "90"))
# …and nobody watching, the snapshot is still kept younger than this, so no request ever waits for a build (DGO-2886,
# the owner: «זה אמור להראות את הנתון בשבריר שנייה»). A cold request waited for one: inspects of every container
# (0.8 s) and two readings a second apart — 5.3 s, and a 30 s timeout, on the HP at 02:0xZ 2026-12-05. A build costs
# ~0.25 s of CPU since b0d8f5d9e, so one every second tick (20 s) idle is ~1% of a core. 1.5 intervals, not 2: the
# tick that sees it due comes up to one interval later, and the snapshot must stay under 3 × REFRESH_INTERVAL_S.
KEEP_WARM_S = min(float(os.getenv("MACHINE_KEEP_WARM_S", str(1.5 * REFRESH_INTERVAL_S))), 1.5 * REFRESH_INTERVAL_S)
# Rolling metrics history for the resource chart (points × interval = window;
# 180 × 10s ≈ 30 min). Recorded by the collector so the chart is populated the
# instant the page loads — not built up client-side from empty.
HISTORY_POINTS = int(os.getenv("MACHINE_HISTORY_POINTS", "180"))

app = FastAPI(title="Automation Machine", version="0.1.0")
app.add_middleware(GZipMiddleware, minimum_size=1024)

_docker_client: docker.DockerClient | None = None
_executor = ThreadPoolExecutor(max_workers=MAX_STAT_WORKERS)
_cpu_prev: tuple[int, int] | None = None
_storage_cache: tuple[float, dict[str, Any]] | None = None
_overview_cache: tuple[float, dict[str, Any]] | None = None
_overview_lock = asyncio.Lock()
_last_access: float = 0.0  # last /api/overview hit — gates background poll cadence
_history: deque[dict[str, Any]] = deque(maxlen=HISTORY_POINTS)
_prev_net: tuple[float, int, int] | None = None  # (t, rx_total, tx_total) for rate calc
_cpu_pct: float | None = None       # sampled once per collector tick (delta is stateful)
_net_rate: tuple[int, int] = (0, 0)  # latest host rx/tx bytes-per-second
_building: bool = False              # a full container build is in flight


def docker_client() -> docker.DockerClient:
    global _docker_client
    if _docker_client is None:
        _docker_client = docker.from_env()
    return _docker_client


@app.get("/")
def index() -> HTMLResponse:
    """This service has no screen: «מחשבים» draws its readings (DGO-890, DGO-4097). An old bookmark is walked there."""
    return HTMLResponse('<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><title>מחשבים</title>'
                        '<script>if (location.pathname.startsWith("/a/")) location.replace("/a/computers/")</script>'
                        '<p>המסך הזה נמצא ביישום «מחשבים».</p></html>')


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"ok": "true"}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _host_path(path: str) -> Path:
    return HOST_ROOT / path.lstrip("/")


def _parse_os_release() -> dict[str, str]:
    data: dict[str, str] = {}
    for line in _read_text(_host_path("/etc/os-release")).splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key] = value.strip().strip('"')
    return data


def _cpu_times() -> tuple[int, int] | None:
    line = _read_text(_host_path("/proc/stat")).splitlines()[0:1]
    if not line:
        return None
    parts = [int(x) for x in line[0].split()[1:]]
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    total = sum(parts)
    return idle, total


def _cpu_percent() -> float | None:
    global _cpu_prev
    current = _cpu_times()
    if current is None:
        return None
    if _cpu_prev is None:
        _cpu_prev = current
        return None
    prev_idle, prev_total = _cpu_prev
    idle, total = current
    _cpu_prev = current
    total_delta = max(total - prev_total, 1)
    idle_delta = max(idle - prev_idle, 0)
    return round(max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)), 1)


def _cpu_info() -> dict[str, Any]:
    text = _read_text(_host_path("/proc/cpuinfo"))
    model = "unknown"
    cores = 0
    for line in text.splitlines():
        if line.startswith("processor"):
            cores += 1
        if line.startswith("model name") and model == "unknown":
            model = line.split(":", 1)[1].strip()
    load = _read_text(_host_path("/proc/loadavg")).split()
    return {
        "model": model,
        "cores": cores or (os.cpu_count() or 0),
        "load1": float(load[0]) if len(load) > 0 else None,
        "load5": float(load[1]) if len(load) > 1 else None,
        "load15": float(load[2]) if len(load) > 2 else None,
        # read the collector-sampled value — never call _cpu_percent() here, or two
        # callers per tick would split the stateful idle/total delta and skew the %
        "percent": _cpu_pct,
    }


def _mem_info() -> dict[str, Any]:
    values: dict[str, int] = {}
    for line in _read_text(_host_path("/proc/meminfo")).splitlines():
        parts = line.replace(":", "").split()
        if len(parts) >= 2:
            values[parts[0]] = int(parts[1]) * 1024
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", 0)
    used = max(total - available, 0)
    swap_total = values.get("SwapTotal", 0)
    swap_free = values.get("SwapFree", 0)
    return {
        "total": total,
        "available": available,
        "used": used,
        "percent": round((used / total * 100) if total else 0, 1),
        "swap_total": swap_total,
        "swap_used": max(swap_total - swap_free, 0),
    }


def _gpu_info(sys_drm: str = "/sys/class/drm") -> dict[str, Any] | None:
    """The graphics card that has a memory of its own: how much, and how much of it is taken (the kernel's own counters, amdgpu).
    None where there is none, and where the kernel does not say: a processor's built-in graphics works in the computer's own
    memory, which is counted already."""
    best = None
    for card in glob.glob(f"{sys_drm}/card[0-9]*/device/mem_info_vram_total"):
        here = Path(card).parent
        try:
            total, used = int(_read_text(Path(card)) or 0), int(_read_text(here / "mem_info_vram_used") or 0)
            busy = _read_text(here / "gpu_busy_percent").strip()
        except ValueError:
            continue
        if total > 0 and (best is None or total > best["total"]):
            best = {"total": total, "used": min(used, total), "percent": round(min(used, total) / total * 100, 1), "busy": float(busy) if busy.isdigit() else None}
    return best


# ── the disk, watched where it is MEASURED (DGO-70) ───────────────────────────────────────────────
# This service already samples the machine's root every REFRESH_INTERVAL_S (10 s), so the "a filling
# disk is said within a minute" half of the item costs one comparison here — and a watcher that reads
# a number nobody looks at is the item's whole subject: `df` under 80% at rest, and a fill that is
# SAID when it happens rather than discovered by a person whose build just failed.
#
# The notice goes through the office's own notification centre (the same door every watcher uses),
# with an id of its own so the owner can close it and so a recovery closes it: posted on a
# TRANSITION (under → over, over → under) and not on every tick, because a notice on a schedule is a
# notice nobody reads.
DISK_WARN_PCT = float(os.environ.get("MACHINE_DISK_WARN_PCT", "80"))
DISK_ERROR_PCT = float(os.environ.get("MACHINE_DISK_ERROR_PCT", "92"))
NOTIFY_URL = (os.environ.get("MACHINE_NOTIFY_URL") or "http://notifications:8977/api/notifications").rstrip("/")
# A DISK THAT KEEPS FILLING IS SAID AGAIN (DGO-4812). The HP's C: is over the 80 % at its best (51 GB free of 511 is
# 90 %), so its notice opened once and nothing after that was a transition: on 2026-12-30 C: went to 0 and Windows took
# the VM's disk away with no second word. While the notice is open it is said again each time the free space falls under
# the next of these; a step is said again only after the free space was half again above it, so a disk that hovers
# around one does not repeat itself.
DISK_STEPS_GB = (20, 10, 5, 2)
DISK_NOTICES = ("machine-disk", *(f"machine-disk-{n}" for n in range(1, len(DISK_STEPS_GB) + 1)))
_disk_alarm_state: dict[str, Any] = {"over": False, "step": 0}


def disk_step(free: float) -> int:
    """How many of DISK_STEPS_GB this much free space is under."""
    return sum(free < gb * (1 << 30) for gb in DISK_STEPS_GB)


# ── a notice is written in both languages (DGO-3678) ───────────────────────────────────────────────────────────────
# Each alarm was written in the office's language of the moment (`_t`) and in it alone. On EXW, a notice written while
# the office was Hebrew stayed Hebrew after it went English. Now each alarm is written in every language: its own words
# in the office's language, as before (every reader of a notice's title reads them), and its twin in the other
# (`title_<code>`, `body_<code>`). `lang` says which is which. The notifications board shows the one in the office's
# language whenever it is read. `_WRITING.lang` is the language `_t` writes in while this happens; it is per thread,
# because the watchers and a probe request may write at once.
_WRITING = threading.local()
_LANGS = ("he", "en")


def _in_both(alarm_fn):
    """The alarm in the office's language, with its twin in the other: what `alarm_fn` says in each language."""
    def both(*a: Any, **kw: Any) -> dict[str, Any] | None:
        said: dict[str, Any] = {}
        try:
            for code in _LANGS:
                _WRITING.lang = code
                said[code] = alarm_fn(*a, **kw)
        finally:
            _WRITING.lang = None
        own = _office_lang()
        if not said[own]:
            return said[own]
        alarm = dict(said[own], lang=own)
        for code, other in said.items():
            if code != own and other:
                alarm.update({f"title_{code}": other["title"], f"body_{code}": other["body"]})
        return alarm
    both.__name__, both.__doc__ = alarm_fn.__name__, alarm_fn.__doc__
    return both


def _notice_of(alarm: dict[str, Any]) -> dict[str, Any]:
    """The POST for an alarm, its language and its twins with it: the same five lines the watchers each wrote."""
    return {"source": "machine", "source_id": alarm["id"], "title": alarm["title"], "body": alarm["body"],
            "level": alarm["level"], "link": "/#/m/machine",
            **{k: v for k, v in alarm.items() if k == "lang" or k.startswith(("title_", "body_"))}}


@_in_both
def disk_alarm(percent: float, free: int, drive: str = "") -> dict[str, Any] | None:
    """The sentence a given reading deserves — None while the machine is fine.

    Pure, so the proof does not have to fill a disk: `/api/disk/probe` runs THIS function on a
    reading somebody hands it and, when told to, posts the result through the same call the loop
    makes. `drive` names the Windows drive under the VM (disk_watch) instead of the engine's disk.
    """
    gb = free / (1 << 30)
    what = _t(f"כונן {drive} של Windows" if drive else "הדיסק של המנוע",
              f"Windows drive {drive}" if drive else "The engine's disk")
    # on the drive under the VM, a file deleted inside gives back only part of its size at once (about 55 %, measured
    # on the HP 2026-12-10); the rest comes back when the .vhdx is compacted
    under = _t((" דיסק ה-WSL הוא קובץ על הכונן הזה, ומבפנים הוא נראה פנוי. מחיקה בתוכו מחזירה לכונן רק כמחצית מיד;"
                " השאר חוזר בדחיסת ה-vhdx."),
               (" The WSL disk is a file on this drive, and from inside it looks free. Deleting inside gives the drive"
                " back only about half at once; the rest comes back when the .vhdx is compacted.")) if drive else ""
    if percent >= DISK_ERROR_PCT:
        return {"id": "machine-disk", "level": "error",
                "title": _t(f"{what} כמעט מלא — {percent:.0f}%", f"{what} almost full — {percent:.0f}%"),
                "body": _t(f"נשארו {gb:.1f} GB פנויים. כל בנייה, כל גיבוי וכל ייבוא נכשלים מכאן והלאה.{under}",
                           f"{gb:.1f} GB free. Every build, every backup and every import fails from here on.{under}")}
    if percent >= DISK_WARN_PCT:
        return {"id": "machine-disk", "level": "warn",
                "title": _t(f"{what} מתמלא — {percent:.0f}%", f"{what} is filling up — {percent:.0f}%"),
                "body": _t(f"נשארו {gb:.1f} GB פנויים (הסף {DISK_WARN_PCT:.0f}%)."
                           + (under if drive else " מה שמתפנה לבד: images שאינן בשימוש ומטמון בנייה (dgo status מראה כמה)."),
                           f"{gb:.1f} GB free (threshold {DISK_WARN_PCT:.0f}%)."
                           + (under if drive else " What frees itself: unused images and the build cache (dgo status shows how much)."))}
    return None


def _refused(url: str, code: int, read) -> None:
    """What the notices service said when it refused (`read` is the error's own e.read), in the log —
    its words, never thrown away."""
    try:
        said = read(200)
    except Exception:                       # noqa: BLE001 — a body that breaks off while read is no body
        said = b""
    print(f"[machine] {url} answered HTTP {code}: {said!r}", flush=True)


def _get_json(url: str) -> dict | None:
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        _refused(url, e.code, e.read)
        return None
    except Exception:                       # noqa: BLE001 — reading the list is best-effort too
        return None


def _notify(method: str, url: str, body: dict | None = None) -> bool:
    import urllib.error
    import urllib.request
    try:
        req = urllib.request.Request(url, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        _refused(url, e.code, e.read)
        return False
    except Exception:                       # noqa: BLE001 — a notice that cannot be sent is not a fault of the machine
        return False


def disk_watch() -> None:
    """One tick of the watch: say it when it starts, again when it is under the next of DISK_STEPS_GB, close it when it
    ends."""
    try:
        usage = _disk_usage(HOST_ROOT)
    except Exception:                       # noqa: BLE001 — an unreadable root is not a disk alarm
        return
    alarm = disk_alarm(usage["percent"], usage["free"])
    # the drive the VM's disk is a file on (_host_facts' c_free): on the HP, 2026-12-10 07:10, the VM read 811 GB free
    # while C: had 9.9 GB of 511 (98 %), and this watch said nothing. The emptier of the two is said, as lib.sh's floor
    # counts it (wsl_volume) — under the same notice id, so one notice opens and one recovery closes it.
    fact = _host_facts()
    host, said_c = fact or {}, False
    # C:'s notice open and no fresh host fact at all (a keepalive that missed its runs, as Windows starves): unknown is
    # not a recovery — closed now, it would open again with the next fact. A FRESH fact without C:'s figures (the .vhdx
    # on another drive) is no longer C:'s case, and closes it (the second reader, twice)
    held_c = fact is None and bool(_disk_alarm_state.get("c"))
    if host.get("c_total"):
        c_pct = 100.0 * (host["c_total"] - host["c_free"]) / host["c_total"]
        c_alarm = disk_alarm(c_pct, host["c_free"], drive="C:") if c_pct > usage["percent"] else None
        if c_alarm:
            alarm, said_c = c_alarm, True
    elif held_c and alarm is None:
        return
    over = alarm is not None
    free = host["c_free"] if said_c else usage["free"]
    was = _disk_alarm_state.get("step", 0) if _disk_alarm_state["over"] else 0
    # C:'s notice held open with no fresh fact: the VM's own disk says nothing about how far C: is, so the step stays
    step = was if held_c else disk_step(free) if over else 0
    if over and (not _disk_alarm_state["over"] or step > was):
        # a step under an open notice has an id of its own: the phones ring a notice they know only once in four hours
        # (push.PUSH_REPEAT_MIN), and C: can fall from 20 GB to 0 in less. The new one ends the ones before it
        said = f"machine-disk-{step}" if _disk_alarm_state["over"] else "machine-disk"
        if not _notify("POST", NOTIFY_URL, {**_notice_of(alarm), "source_id": said,
                                            "resolves": [i for i in DISK_NOTICES if i != said]}):
            return                          # nobody was told: the next tick says it (as the memory watch does)
    _disk_alarm_state["step"] = max(step, min(was, disk_step(free / 1.5))) if over and not held_c else step
    if not over and _disk_alarm_state["over"]:
        # A RECOVERY CLOSES ITS OWN NOTICE, the way every watcher here does it: read the open ones
        # and mark this one — there is no "close by source" door, and inventing one for this call
        # would be a second way to do what the notice list already does.
        listing = _get_json(NOTIFY_URL + "?limit=60") or {}
        for row in (listing.get("notifications") or []):
            if row.get("source_id") in DISK_NOTICES and not row.get("is_read"):
                _notify("POST", f"{NOTIFY_URL}/{row.get('id')}/read")
    _disk_alarm_state["over"] = over
    _disk_alarm_state["c"] = over and (said_c or held_c)


# ── a disk the kernel gave up writing to (DGO-4824) ───────────────────────────────────────────────
# On 2026-12-30 at 12:01 two writes to the Dell's second drive were never answered. The kernel locked its filesystem
# to read-only, and nothing said so: it was found because a build failed. The kernel tells it to anybody who asks,
# this container among them, but not in one way: in the filesystem's own options the word is `emergency_ro` (6.15 and
# on) or `ro` (old kernels; a disk mounted read-only on purpose says it too, with no error counted), and the kernels
# between them go on saying `rw`. What all of them keep is the count of errors in /sys/fs/ext4, with the time of the
# last one. So a disk is said when it is locked, and also when an error was counted on it since the computer started.
# Said once for each disk, and ended once the disk is written again. What mends it is a restart of the computer, which
# this container does not outlive, so what was said is kept in a file; the end is a notice of its own
# (`meta.state: resolved`), because an office with no board (apps/notify-relay) has no list to read. ext2/3/4 only:
# xfs and btrfs keep no such count. A machine whose only disk is the locked one cannot keep a notice at all.
FAULTS_FILE = "disk-faults.json"
_fault_state: dict[str, Any] = {"said": None}       # {mount: {locked, boot}}, as in the file
#: `ro` or `emergency_ro` among the filesystem's own options, the last word of its line (`errors=remount-ro` is neither).
_RO = re.compile(r" - ext[234] \S+ (?:\S+,)?(emergency_)?ro(?:,\S+)?$")


@_in_both
def fault_alarm(mount: str, errors: int, locked: bool) -> dict[str, Any]:
    """The sentence a faulty disk deserves. Pure, like disk_alarm."""
    count = _t(f"נספרו בו {errors} שגיאות.", f"{errors} errors were counted on it.") if errors > 1 else \
        _t("נספרה בו שגיאה.", "An error was counted on it.") if errors else ""
    first = _t("קודם להעתיק ממנו את מה שאין לו עותק. אחר כך לבדוק את הכונן ולתקן את מערכת הקבצים (fsck).",
               "First copy off it what has no copy. Then check the drive and repair the filesystem (fsck).")
    if locked:
        title = _t(f"הדיסק {mount} ננעל לקריאה בלבד", f"The disk {mount} locked itself to read-only")
        what = _t("הקבצים שעליו עדיין נקראים, וכל כתיבה אליו נכשלת.", "Its files can still be read; every write to it fails.")
    else:
        title = _t(f"שגיאות בדיסק {mount}", f"Errors on the disk {mount}")
        what = _t("ייתכן שהמערכת גם נעלה אותו לקריאה בלבד.", "The system may have locked it to read-only as well.")
    return {"id": f"machine-fault-{mount}", "level": "error", "title": title,
            "body": " ".join(part for part in (count, what, first) if part)}


@_in_both
def fault_over(mount: str) -> dict[str, Any]:
    return {"id": f"machine-fault-{mount}", "level": "info",
            "title": _t(f"הדיסק {mount} נכתב שוב", f"The disk {mount} is written again"),
            "body": _t("אין בו שגיאות מאז שהמחשב הופעל.", "No error was counted on it since the computer started.")}


def _ext_errors() -> dict[str, tuple[int, float]]:
    """{block device: (errors counted since its last fsck, when the last one was)}, of those that have any."""
    out: dict[str, tuple[int, float]] = {}
    for path in glob.glob("/sys/fs/ext4/*/errors_count"):
        try:
            count = int(Path(path).read_text())
            if count:
                out[Path(path).parent.name] = (count, float(Path(path).with_name("last_error_time").read_text()))
        except (OSError, ValueError):       # unmounted between the list and the read
            continue
    return out


def _disk_faults(text: str | None = None, errs: dict[str, tuple[int, float]] | None = None,
                 booted: float | None = None) -> dict[str, tuple[int, bool]]:
    """{mount: (errors counted, locked for sure)} of the disks the kernel gave up on, or counted an error on since the
    computer started."""
    errs = _ext_errors() if errs is None else errs
    text = Path("/proc/self/mountinfo").read_text(errors="replace") if text is None else text
    ro = {line.split()[2]: m for line in text.splitlines() if (m := _RO.search(line))}
    if not ro and not errs:                 # every tick of a sound machine ends here
        return {}
    booted = time.time() - float(Path("/proc/uptime").read_text().split()[0]) if booted is None else booted
    out: dict[str, tuple[int, bool]] = {}
    for d in storage_index.find_disks(storage_index.parse_mountinfo(text), str(HOST_ROOT))[0]:
        if not d["fstype"].startswith("ext"):
            continue
        try:
            name = os.path.basename(os.readlink(f"/sys/dev/block/{d['majmin']}"))    # /dev/mapper/x is dm-0 there
        except OSError:                     # a drive that fell off its bus is no longer listed
            name = os.path.basename(d["source"])
        count, last = errs.get(name, (0, 0.0))
        word = ro.get(d["majmin"])
        locked = bool(word and (word.group(1) or count))
        if locked or (count and last >= booted):
            out[d["host_mount"]] = (count, locked)
    return out


def _mounted(mount: str) -> bool:
    return os.path.ismount(f"{HOST_ROOT}{mount}")


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def fault_watch(faults: dict[str, tuple[int, bool]] | None = None, mounted=_mounted) -> None:
    """One tick: say each faulty disk once, and again if it only had errors and is locked now; end it once the disk is
    written again. A disk that is not there at all (the restart could not repair it) is not mended: its notice stays.
    So does one said for its errors alone, until the computer starts again: «since it started» is read off the wall
    clock, and a clock that jumps forward would end it by itself."""
    st = _fault_state
    try:
        faults = _disk_faults() if faults is None else faults
        boot = _boot_id()
    except (OSError, ValueError):           # nothing could be read: nothing is known, and nothing is ended
        return
    if st["said"] is None:
        st["said"] = (_power_read(FAULTS_FILE) or {}).get("said") or {}
    was, said = st["said"], dict(st["said"])
    for mount, (count, locked) in faults.items():
        before = was.get(mount)
        if (before and (before["locked"] or not locked)) \
                or _notify("POST", NOTIFY_URL, _notice_of(fault_alarm(mount, count, locked))):
            said[mount] = {"locked": locked, "boot": boot}      # a post that failed is not said: the next tick tries
    for mount, before in was.items():
        if mount not in faults and (before["locked"] or before["boot"] != boot) and mounted(mount) \
                and _notify("POST", NOTIFY_URL, {**_notice_of(fault_over(mount)), "meta": {"state": "resolved"}}):
            said.pop(mount)
    if said != was:
        st["said"] = said
        try:
            tmp = POWER_DIR / f".{FAULTS_FILE}.tmp"
            tmp.write_text(json.dumps({"said": said}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(POWER_DIR / FAULTS_FILE)
        except OSError as e:                # this container still knows; the next one says it again, or cannot end it
            print(f"[machine] {FAULTS_FILE} was not written: {e}", flush=True)


# ── memory, watched the same way (DGO-2111 root 25) ───────────────────────────────────────────────
# vps1 on 2026-11-19 (memory: «ping yes, TCP no»), the Dell's freezes and the Mac's engine of 11-19 night
# all ran out of memory with nothing said: the overview held the number every 10 s and nobody was told.
# The notice is the disk's: one id, posted on a TRANSITION, closed by a recovery. Memory moves in spikes
# where a disk only fills, so a notice needs the low reading to HOLD for MEM_SUSTAIN_TICKS ticks in a row
# (a minute at 10 s), and it closes only at MEM_CLEAR_AVAIL_PCT, above the warning, so a machine hovering
# at the line does not open and close it all day. A post that fails (the notices service is the first to
# starve) is not counted as said: the watch tries again after another minute that stays low.
MEM_WARN_AVAIL_PCT = float(os.environ.get("MACHINE_MEM_WARN_AVAIL_PCT", "5"))
MEM_ERROR_AVAIL_PCT = float(os.environ.get("MACHINE_MEM_ERROR_AVAIL_PCT", "2"))
MEM_CLEAR_AVAIL_PCT = float(os.environ.get("MACHINE_MEM_CLEAR_AVAIL_PCT", "10"))
MEM_SUSTAIN_TICKS = int(os.environ.get("MACHINE_MEM_SUSTAIN_TICKS", "6"))
_mem_alarm_state: dict[str, Any] = {"over": False, "low_ticks": 0}


@_in_both
def mem_alarm(available_pct: float, available: int, swap_used: int, swap_total: int) -> dict[str, Any] | None:
    """The sentence a given memory reading deserves — None while the machine is fine. Pure, like disk_alarm."""
    mb = available / (1 << 20)
    swap = _t(f" ה-swap בשימוש {swap_used / (1 << 30):.1f} מתוך {swap_total / (1 << 30):.1f} GB."
              if swap_total else " אין למכונה swap.",
              f" Swap in use: {swap_used / (1 << 30):.1f} of {swap_total / (1 << 30):.1f} GB."
              if swap_total else " This machine has no swap.")
    if available_pct < MEM_ERROR_AVAIL_PCT:
        return {"id": "machine-memory", "level": "error",
                "title": _t(f"הזיכרון של המכונה כמעט נגמר — נשארו {mb:.0f} MB",
                            f"Machine memory almost gone — {mb:.0f} MB left"),
                "body": _t(f"{available_pct:.1f}% מהזיכרון פנוי, כבר דקה.{swap} "
                           f"מכאן שירותים נתקעים, ומה שגדל עוד נהרג (OOM).",
                           f"{available_pct:.1f}% of memory free, for a minute now.{swap} "
                           f"From here services hang, and whatever grows more is killed (OOM).")}
    if available_pct < MEM_WARN_AVAIL_PCT:
        return {"id": "machine-memory", "level": "warn",
                "title": _t(f"הזיכרון של המכונה אוזל — {available_pct:.0f}% פנוי",
                            f"Machine memory running low — {available_pct:.0f}% free"),
                "body": _t(f"נשארו {mb:.0f} MB פנויים (הסף {MEM_WARN_AVAIL_PCT:.0f}%), כבר דקה.{swap} "
                           f"מי צורך הכי הרבה: עמודת הזיכרון במסך המכונה.",
                           f"{mb:.0f} MB free (threshold {MEM_WARN_AVAIL_PCT:.0f}%), for a minute now.{swap} "
                           f"Who uses the most: the memory column on the machine screen.")}
    return None


def mem_watch(mem: dict[str, Any] | None = None) -> None:
    """One tick: count a low reading, say it once it held, close it once the machine is well above the line."""
    m = mem if mem is not None else _mem_info()
    total = int(m.get("total") or 0)
    if not total:
        return                              # an unreadable /proc/meminfo is not an alarm
    pct = m["available"] / total * 100
    alarm = mem_alarm(pct, m["available"], m["swap_used"], m["swap_total"])
    st = _mem_alarm_state
    st["low_ticks"] = st["low_ticks"] + 1 if alarm else 0
    if alarm and not st["over"] and st["low_ticks"] >= MEM_SUSTAIN_TICKS:
        if _notify("POST", NOTIFY_URL, _notice_of(alarm)):
            st["over"] = True
        else:
            st["low_ticks"] = 0
    elif st["over"] and pct >= MEM_CLEAR_AVAIL_PCT:
        listing = _get_json(NOTIFY_URL + "?limit=60") or {}
        for row in (listing.get("notifications") or []):
            if row.get("source_id") == "machine-memory" and not row.get("is_read"):
                _notify("POST", f"{NOTIFY_URL}/{row.get('id')}/read")
        st["over"] = False


# ── the office's language (DGO-3313): the notices this app writes follow it ─────────────────────────
def _office_lang() -> str:
    """«he» or «en» — the office's language from the compiled registry's locale.json (OFFICE_LOCALE_FILE or
    MACHINE_REGISTRY_DIR/locale.json, mounted read-only by docker-compose.yml); «he» when there is none."""
    path = os.environ.get("OFFICE_LOCALE_FILE") or os.path.join(
        os.environ.get("MACHINE_REGISTRY_DIR") or "/registry", "locale.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return "he"
    code = str(doc.get("active") or "") if isinstance(doc, dict) else ""
    return code if code in ("he", "en") else "he"


def _t(he: str, en: str) -> str:
    """The words in the language being written (`_in_both`), else in the office's."""
    return en if (getattr(_WRITING, "lang", None) or _office_lang()) == "en" else he


# ── the machine's load (DGO-2231): no office was told when its computer was saturated ───────────────────────────
# Measured 2026-11-24/25: the HP at load 22–80 on 6 cores for hours (its links' door stopped answering, Plane's
# workers timed out), vps1 at 2.5–3 on 2 cores — and no notice anywhere. The 15-minute load average over
# LOAD_WARN_PER_CORE × cores, held LOAD_SUSTAIN_TICKS ticks (5 minutes at 10 s) → one notice, «warn»; over
# LOAD_ERROR_PER_CORE × cores → «error»; closed once the 15-minute load is back under LOAD_CLEAR_PER_CORE × cores.
LOAD_WARN_PER_CORE = float(os.environ.get("MACHINE_LOAD_WARN_PER_CORE", "2"))
LOAD_ERROR_PER_CORE = float(os.environ.get("MACHINE_LOAD_ERROR_PER_CORE", "5"))
LOAD_CLEAR_PER_CORE = float(os.environ.get("MACHINE_LOAD_CLEAR_PER_CORE", "1"))
LOAD_SUSTAIN_TICKS = int(os.environ.get("MACHINE_LOAD_SUSTAIN_TICKS", "30"))
_load_alarm_state: dict[str, Any] = {"over": False, "high_ticks": 0}


@_in_both
def load_alarm(load15: float, cores: int) -> dict[str, Any] | None:
    """The sentence a 15-minute load deserves on `cores` cores — None while it is fine. Pure, like mem_alarm."""
    if cores <= 0:
        return None
    per = load15 / cores
    if per >= LOAD_ERROR_PER_CORE:
        return {"id": "machine-load", "level": "error",
                "title": _t(f"המחשב חנוק — עומס {load15:.0f} על {cores} ליבות",
                            f"The computer is choked — load {load15:.0f} on {cores} cores"),
                "body": _t(f"העומס הממוצע של רבע השעה האחרונה הוא פי {per:.1f} ממספר הליבות, כבר חמש דקות. "
                           f"בעומס כזה שירותים לא עונים בזמן והקישורים נופלים. מי צורך: עמודת המעבד במסך המכונה.",
                           f"The 15-minute load average is {per:.1f} times the number of cores, for five minutes now. "
                           f"Under that load services do not answer in time and the links drop. Who uses it: the CPU column on the machine screen.")}
    if per >= LOAD_WARN_PER_CORE:
        return {"id": "machine-load", "level": "warn",
                "title": _t(f"המחשב עמוס — עומס {load15:.1f} על {cores} ליבות",
                            f"The computer is busy — load {load15:.1f} on {cores} cores"),
                "body": _t(f"העומס הממוצע של רבע השעה האחרונה הוא פי {per:.1f} ממספר הליבות, כבר חמש דקות. "
                           f"מי צורך: עמודת המעבד במסך המכונה.",
                           f"The 15-minute load average is {per:.1f} times the number of cores, for five minutes now. "
                           f"Who uses it: the CPU column on the machine screen.")}
    return None


def load_watch(load15: float | None = None, cores: int | None = None) -> None:
    """One tick, as mem_watch: count a high reading, say it once it held, close it once the load is well down."""
    if load15 is None:
        try:
            load15 = float(_read_text(_host_path("/proc/loadavg")).split()[2])
        except (ValueError, IndexError):
            return
    cores = cores if cores is not None else (os.cpu_count() or 0)
    alarm = load_alarm(load15, cores)
    st = _load_alarm_state
    st["high_ticks"] = st["high_ticks"] + 1 if alarm else 0
    if alarm and not st["over"] and st["high_ticks"] >= LOAD_SUSTAIN_TICKS:
        if _notify("POST", NOTIFY_URL, _notice_of(alarm)):
            st["over"] = True
        else:
            st["high_ticks"] = 0
    elif st["over"] and cores and load15 < LOAD_CLEAR_PER_CORE * cores:
        listing = _get_json(NOTIFY_URL + "?limit=60") or {}
        for row in (listing.get("notifications") or []):
            if row.get("source_id") == "machine-load" and not row.get("is_read"):
                _notify("POST", f"{NOTIFY_URL}/{row.get('id')}/read")
        st["over"] = False


# ── a container that never rests (DGO-3180): an office at rest should use next to nothing ───────────────────────────
# telegram-desktop burned a flat 0.31 cores for at least 11 hours (until 2026-12-09 13:22) and nothing said it: load_watch
# speaks of the machine, never of one container. Here each REST minute — the 15-minute load under IDLE_REST_PER_CORE ×
# the cores, the computer not in use (desk.json), the heavy-work slot free — keeps that minute's record line's containers
# (history.py: the eight largest; one absent used less, and counts 0). Every IDLE_WINDOW_MIN rest minutes each container
# is judged against its own rest: its median over twice its base AND its 10th percentile over the base — a flat burn, not
# a burst — where the base is its median over the record's rest minutes of the last IDLE_BASE_DAYS days, never under
# IDLE_FLOOR_CORES and never over IDLE_BASE_MAX_CORES. Judged so IDLE_SUSTAIN_WINDOWS windows in a row → one notice for
# that container; its first window at rest closes it. While its notice is open a container is judged against the base it
# was said on (a burn that fills half the week's record would otherwise become its own base and close its own notice), and
# after a restart the open notices are taken back from the notices service, so none is left open with nobody to close it
# (the second reader, 2026-12-10). Replayed over the HP's record (11-25 → 12-09, 2026-12-10): 14 notices in 15 days — every flat burner of the
# record among them (telegram-desktop 0.31, browser42-task-watchdog 0.06 twice, supabase-meta 0.05, any-concurrency
# 0.04), 2 on the record's first day before any base, and 7 an agent's container at work while the load stayed low
# (bina-claude-desktop 4, browser42-browser 2, bina-claude 1): «no agent at work» is this watch's next condition.
IDLE_WINDOW_MIN = int(os.environ.get("MACHINE_IDLE_WINDOW_MIN", "30"))
IDLE_SUSTAIN_WINDOWS = int(os.environ.get("MACHINE_IDLE_SUSTAIN_WINDOWS", "2"))
IDLE_REST_PER_CORE = float(os.environ.get("MACHINE_IDLE_REST_PER_CORE", "0.5"))
IDLE_FLOOR_CORES = float(os.environ.get("MACHINE_IDLE_FLOOR_CORES", "0.02"))
IDLE_BASE_MAX_CORES = float(os.environ.get("MACHINE_IDLE_BASE_MAX_CORES", "0.1"))
IDLE_BASE_DAYS = 7
_idle_state: dict[str, Any] = {"win": [], "held": {}, "over": set(), "said_on": {}, "synced": False,
                               "base": {}, "base_at": 0.0}


@_in_both
def idle_alarm(name: str, cores: list[float], base: float) -> dict[str, Any] | None:
    """The sentence one container's window of rest minutes deserves — None while it rests. Pure, like load_alarm."""
    if not cores:
        return None
    v = sorted(cores)
    med, p10 = v[len(v) // 2], v[len(v) // 10]
    b = min(max(base, IDLE_FLOOR_CORES), IDLE_BASE_MAX_CORES)
    if med <= 2 * b or p10 <= b:
        return None
    return {"id": f"machine-idle-{name}", "level": "warn",
            "title": _t(f"{name} לא נח — {med:.2f} ליבות כשהמחשב במנוחה",
                        f"{name} does not rest — {med:.2f} cores while the computer is idle"),
            "body": _t(f"ב-{len(v)} דקות של מנוחה (עומס נמוך, המחשב לא בשימוש ואין עבודה כבדה) {name} השתמש בחציון "
                       f"{med:.2f} ליבות, ובדקות השקטות שלו לא פחות מ-{p10:.2f} — יותר מפי שניים מהרגיל שלו במנוחה "
                       f"({b:.2f}). מכולה כזאת לוקחת מהמחשב בלי הפסקה. מי צורך: עמודת המעבד במסך המכונה.",
                       f"In {len(v)} minutes of rest (low load, the computer not in use, no heavy work) {name} used a median "
                       f"of {med:.2f} cores, and in its quietest minutes no less than {p10:.2f} — more than twice its usual at rest "
                       f"({b:.2f}). A container like that takes from the computer without stopping. Who uses it: the CPU column on the machine screen.")}


def _idle_base(now: float) -> dict[str, float]:
    """Each container's median cores over the rest minutes (by load) of the record's last IDLE_BASE_DAYS days, a
    minute it is not named in counting 0; read once an hour, and empty while the record holds under a day of rest."""
    st = _idle_state
    if now - st["base_at"] < 3600:
        return st["base"]
    st["base_at"] = now
    try:
        rows = history.read(POWER_DIR / "history", now - IDLE_BASE_DAYS * 86400)
    except (TypeError, ValueError):         # a line whose time is not a number: the last hour's base stands
        return st["base"]
    named: dict[str, list[float]] = {}
    n, first, last = 0, None, None
    for r in rows:
        try:                                # a line the record cannot vouch for is left out, not the hour's base
            if not float(r["load15"]) < IDLE_REST_PER_CORE * float(r["cores"]):
                continue
            minute = [(str(entry[0]), float(entry[1])) for entry in r.get("top") or []]
            t = float(r["t"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        for name, cores in minute:
            named.setdefault(name, []).append(cores)
        n, first, last = n + 1, first if first is not None else t, t
    base: dict[str, float] = {}
    if n >= 60 and last - first >= 86400:
        for name, v in named.items():
            base[name] = ([0.0] * (n - len(v)) + sorted(v))[n // 2]
    st["base"] = base
    return base


def _idle_quiet() -> bool:
    """Nobody at the computer and no heavy job running: what «at rest» needs beyond a low load."""
    d = _desk_now()
    if d and d.get("in_use"):
        return False
    return not desk.heavy_slot(LOCKS_DIR, HOST_ROOT / "proc" / "locks").get("held")


def idle_watch(top: list | None, load15: float | None, cores: int | None, now: float | None = None,
               quiet: bool | None = None) -> None:
    """One recorded minute: kept when the machine rests; every IDLE_WINDOW_MIN kept minutes each container is judged."""
    if not top or load15 is None or not cores or load15 >= IDLE_REST_PER_CORE * cores:
        return
    if not (_idle_quiet() if quiet is None else quiet):
        return
    st = _idle_state
    st["win"].append({str(entry[0]): float(entry[1]) for entry in top})
    if len(st["win"]) < IDLE_WINDOW_MIN:
        return
    win, st["win"] = st["win"], []
    base = _idle_base(now if now is not None else time.time())
    if not st["synced"]:                    # the first window since a start: the notices still open are ours to close
        listing = _get_json(NOTIFY_URL + "?limit=60")
        if listing is not None:
            for row in (listing.get("notifications") or []):
                sid = str(row.get("source_id") or "")
                if sid.startswith("machine-idle-") and not row.get("is_read"):
                    st["over"].add(sid[len("machine-idle-"):])
            st["synced"] = True
    for name in sorted({n for m in win for n in m} | set(st["held"]) | st["over"]):
        alarm = idle_alarm(name, [m.get(name, 0.0) for m in win], st["said_on"].get(name, base.get(name, 0.0)))
        if not alarm:
            st["held"].pop(name, None)
            if name in st["over"]:
                listing = _get_json(NOTIFY_URL + "?limit=60") or {}
                for row in (listing.get("notifications") or []):
                    if row.get("source_id") == f"machine-idle-{name}" and not row.get("is_read"):
                        _notify("POST", f"{NOTIFY_URL}/{row.get('id')}/read")
                st["over"].discard(name)
                st["said_on"].pop(name, None)
            continue
        st["held"][name] = st["held"].get(name, 0) + 1
        if name not in st["over"] and st["held"][name] >= IDLE_SUSTAIN_WINDOWS:
            if _notify("POST", NOTIFY_URL, _notice_of(alarm)):
                st["over"].add(name)
                st["said_on"][name] = base.get(name, 0.0)
            else:
                st["held"][name] = 0        # as mem_watch: a post that failed is not said; try again after the sustain


# ── a container in a crash loop (DGO-3868): it starts, falls, and the engine starts it again, for hours ─────────────
# EXW, 2026-10-15: authentik fell and rose 1,600 times and every sign-in answered 500. The office said nothing; a script
# put by hand on that one server has watched it since, in Hebrew only. Here, for every office and in both languages:
# every CRASH_EVERY_S one list call, and an inspect of only the containers the list shows restarting or up under ten
# minutes (a container that has stood longer is in no loop, so an office at rest costs the one call). CRASH_RESTARTS
# restarts inside CRASH_WINDOW_S, and more of them at each of the last two looks → one notice for that container. The
# engine waits up to a minute between restarts, so a loop at its slowest makes 13 in the window; a service that waits
# for its database as the office starts can make seven in its first seconds, and then stands: the second look finds no
# more, and nothing is said (the second reader). The notice is closed once the container has stood ten minutes, was
# stopped, or is gone.
CRASH_EVERY_S = float(os.environ.get("MACHINE_CRASH_EVERY_S", "300"))
CRASH_WINDOW_S = float(os.environ.get("MACHINE_CRASH_WINDOW_S", "900"))
CRASH_RESTARTS = int(os.environ.get("MACHINE_CRASH_RESTARTS", "6"))
#: The list's age text of a container up under ten minutes: «Up 5 seconds», «Up Less than a second», «Up About a minute».
_YOUNG = re.compile(r"^Up (?:Less than a second|About a minute|\d+ seconds?|\d minutes?)\b")
_crash_state: dict[str, Any] = {"at": None, "seen": {}, "over": set(), "synced": False}
_crash_engine: docker.DockerClient | None = None


@_in_both
def crash_alarm(name: str, restarts: int, minutes: int, exit_code: int = 0, oom: bool = False) -> dict[str, Any] | None:
    """The sentence a container's restarts in the last minutes deserve — None under CRASH_RESTARTS. Pure, like idle_alarm."""
    if restarts < CRASH_RESTARTS:
        return None
    # the engine clears the exit code when it starts the container again, so 0 here is «not known», and is not said
    why = (_t("הוא נהרג כי נגמר לו הזיכרון. ", "It was killed for running out of memory. ") if oom
           else _t(f"קוד היציאה האחרון: {exit_code}. ", f"Its last exit code: {exit_code}. ") if exit_code else "")
    return {"id": f"machine-crash-{name}", "level": "error",
            "title": _t(f"{name} נופל וקם שוב ושוב — {restarts} פעמים ב-{minutes} דקות",
                        f"{name} keeps falling and starting again — {restarts} times in {minutes} minutes"),
            "body": _t(f"{why}מה שתלוי בו לא עובד בינתיים. הסיבה כתובה בסוף היומן שלו.",
                       f"{why}What depends on it does not work meanwhile. The reason is at the end of its log.")}


def _open_crash_notices() -> dict[str, list[Any]] | None:
    """{name: [notice ids]} of this watch's unread notices; None while the notices service does not answer. Asked by
    source and unread, not from the newest 60 of all: a loop lasts hours, and its one notice sinks below them."""
    listing = _get_json(NOTIFY_URL + "?unread=1&source=machine&limit=500")
    if listing is None:
        return None
    out: dict[str, list[Any]] = {}
    for row in listing.get("notifications") or []:
        sid = str(row.get("source_id") or "")
        if sid.startswith("machine-crash-") and not row.get("is_read"):
            out.setdefault(sid[len("machine-crash-"):], []).append(row.get("id"))
    return out


def _young_containers() -> dict[str, dict[str, Any]]:
    """{name: {id, restarts, exit_code, oom}} of the containers restarting now or up under ten minutes."""
    global _crash_engine
    if _crash_engine is None:               # its own client: an engine that hangs holds the other watches 20 s, not 60
        _crash_engine = docker.from_env(timeout=20)
    api = _crash_engine.api
    out: dict[str, dict[str, Any]] = {}
    for line in api.containers():           # the running ones, the restarting among them
        if line.get("State") != "restarting" and not _YOUNG.match(str(line.get("Status") or "")):
            continue
        try:
            attrs = api.inspect_container(line["Id"])
        except docker.errors.NotFound:      # gone between the list and the inspect
            continue                        # (any other refusal drops this look: a container left out would read as standing)
        state = attrs.get("State") or {}
        out[_safe_container_name(str(attrs.get("Name") or "").lstrip("/"))] = {
            "id": line["Id"], "restarts": int(attrs.get("RestartCount") or 0),
            "exit_code": int(state.get("ExitCode") or 0), "oom": bool(state.get("OOMKilled"))}
    return out


def crash_watch(now: float | None = None, young: dict[str, dict[str, Any]] | None = None) -> None:
    """Every CRASH_EVERY_S: count each young container's restarts inside the window, say a loop once, close it once over."""
    st = _crash_state
    now = time.monotonic() if now is None else now
    if st["at"] is not None and now - st["at"] < CRASH_EVERY_S:
        return
    st["at"] = now
    if young is None:
        try:
            young = _young_containers()
        except Exception:                   # noqa: BLE001 — an engine that does not answer says nothing of its containers
            return
    if not st["synced"]:                    # the first look since a start: the notices still open are ours to close
        known = _open_crash_notices()
        if known is not None:
            st["over"].update(known)
            st["synced"] = True
    for name, c in young.items():
        # another container under the name, or a count that went back (a person's restart): counted from here
        seen = [s for s in st["seen"].get(name, []) if s[1] == c["id"] and s[2] <= c["restarts"]
                and now - s[0] <= CRASH_WINDOW_S + 60]       # a look lands a tick late, never on the second
        seen.append((now, c["id"], c["restarts"]))
        st["seen"][name] = seen
        falling = len(seen) > 2 and seen[-3][2] < seen[-2][2] < seen[-1][2]
        alarm = falling and crash_alarm(name, c["restarts"] - seen[0][2], round((now - seen[0][0]) / 60),
                                        c["exit_code"], c["oom"])
        if alarm and name not in st["over"] and _notify("POST", NOTIFY_URL, _notice_of(alarm)):
            st["over"].add(name)            # a post that failed is not said: the next look tries again
    for name in [n for n in st["seen"] if n not in young]:
        st["seen"].pop(name)
    over = [n for n in st["over"] if n not in young]
    known = _open_crash_notices() if over else None
    for name in over if known is not None else []:      # the service is away, or refused one: closed at the next look
        if all([_notify("POST", f"{NOTIFY_URL}/{i}/read") for i in known.get(name, [])]):
            st["over"].discard(name)


def _disk_usage(path: Path) -> dict[str, Any]:
    st = os.statvfs(path)
    total = st.f_frsize * st.f_blocks
    free = st.f_frsize * st.f_bavail
    used = total - free
    return {"path": str(path), "total": total, "used": used, "free": free, "percent": round((used / total * 100) if total else 0, 1)}


def _du_bytes(path: Path) -> int | None:
    try:
        output = subprocess.check_output(
            ["nice", "-n", "19", "du", "-sx", "--block-size=1", str(path)],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=POLL_TIMEOUT_S,
        )
        return int(output.split()[0])
    except Exception:
        return None


_storage_measuring = False


def _c_drive(detail: bool = False) -> dict[str, Any] | None:
    """C: accounted for, as Windows measured it (windows_disk.py, DGO-4072) — None where the office's disk is no file
    on a Windows C: (no fresh host fact with C:'s figures). The facts whole: the paths stay inside `c_drive`, which
    gives them at the storage door only."""
    facts = windows_disk.facts_of(_power_read("host.json"), time.time())
    if not facts or "c_total" not in facts:
        return None
    return windows_disk.c_drive(facts, windows_disk.read_survey_cached(POWER_DIR), windows_disk.guest_disk(HOST_ROOT),
                                time.time(), detail)


def _storage_overview(measure: bool = True, detail: bool = False) -> dict[str, Any]:
    """Disk use as it is now, with the last heavy measurement beside it.

    The heavy half — seven `du` walks and `docker system df` — takes tens of seconds on a busy
    machine, and it used to be measured ON the answer's path whenever it was a minute old. Every
    sixth collection of the whole screen waited for it, and so did the first request after a pause
    (22.6 s, measured 2026-10-06). It is measured behind the answer now: the answer carries the
    last measurement and its time, and an empty one — `generated_at: null` — until the first exists.
    `measure=False` (a build nobody watches, kept warm — DGO-2886) carries the last one and starts none: the walk
    of /var/lib/docker and `system df` (over 60 s on the HP) are not a thing to run every 15 minutes all night.
    """
    global _storage_measuring
    if measure and not _storage_measuring and (not _storage_cache
                                               or time.time() - _storage_cache[0] >= STORAGE_HEAVY_TTL_S):
        _storage_measuring = True
        threading.Thread(target=_storage_measure, daemon=True).start()
    heavy = _storage_cache[1] if _storage_cache else {"top_paths": [], "docker_df": {}, "generated_at": None}
    # the Windows drive is a 9p mount that can hang while Windows is short of memory: a build nobody watches carries
    # the last reading of it rather than touching it every 20 s all night (the second reader, DGO-2886)
    if measure or "windows" not in _windows_last:
        _windows_last["windows"] = _windows_drive()
    # C: accounted for, from what Windows measured of itself (DGO-4072): files in data/power and /sys, never the 9p
    # mount — its totals in the overview, its largest rows on the storage door (`detail`)
    return {"root": _disk_usage(HOST_ROOT), "windows": _windows_last["windows"], "c_drive": _c_drive(detail), **heavy}


_windows_last: dict[str, Any] = {}


#: WSL's virtual disk (the root above) is a file on a Windows drive, and so is its swap: on the HP the root read 16%
#: with 847 GB free while C:, where both live, was 91% with 45 GB (the owner's photo, group msg 2308; msg 2300: «תמיד
#: תברר את שורש העניין»). On WSL the overview carries that drive too, so a screen can say which one is filling.
WINDOWS_DRIVE = os.getenv("MACHINE_WINDOWS_DRIVE", "mnt/c")
PROC_VERSION = Path("/proc/version")


def _windows_drive() -> dict[str, Any] | None:
    """The Windows drive behind WSL's disk, as `_disk_usage` measures — None off WSL, or when it does not answer
    (a drvfs mount can return Input/output error while Windows itself is short of memory)."""
    try:
        if "microsoft" not in PROC_VERSION.read_text().lower():
            return None
        path = HOST_ROOT / WINDOWS_DRIVE
        if not path.is_dir() or path.stat().st_dev == HOST_ROOT.stat().st_dev:
            return None                     # no such mount: the folder is the root disk's own
        return {**_disk_usage(path), "label": WINDOWS_DRIVE.rsplit("/", 1)[-1].upper() + ":"}
    except OSError:
        return None


def _storage_measure() -> None:
    global _storage_cache, _storage_measuring
    try:
        _storage_cache = (time.time(), _storage_heavy())
    finally:
        _storage_measuring = False


def _storage_heavy() -> dict[str, Any]:
    paths = [
        ("Docker", _host_path("/var/lib/docker")),
        ("Deployment", DEPLOYMENT_PATH),
        ("OS /usr", _host_path("/usr")),
        ("var logs", _host_path("/var/log")),
        ("home", _host_path("/home")),
    ]
    top_paths = []
    for label, path in paths:
        if path.exists():
            size = _du_bytes(path)
            if size is not None:
                top_paths.append({"label": label, "path": str(path).replace(str(HOST_ROOT), ""), "size": size})
    top_paths.sort(key=lambda item: item["size"], reverse=True)

    try:
        raw = docker_client().df()
        # what a reader reads of it, no more (DGO-2886): the engine's whole answer — every image's tags, digests and
        # labels, 916 build-cache entries — was 962 KB of the HP's 1.26 MB overview, encoded on every request (0.2–
        # 1.4 s each). The screens (this page, computers' host.js) read the images' sizes and use, the volumes' sizes
        # and the counts; computers' herd map reads the volumes' names, labels and references — security's shape plus
        # those.
        docker_df = {
            "LayersSize": raw.get("LayersSize", 0),
            "Images": [{"Size": i.get("Size") or i.get("VirtualSize") or 0, "Containers": i.get("Containers", 0)}
                       for i in raw.get("Images") or []],
            "Containers": [{"SizeRw": c.get("SizeRw", 0) or 0} for c in raw.get("Containers") or []],
            "Volumes": [{"Name": v.get("Name", ""), "Labels": v.get("Labels"), "Links": v.get("Links"),
                         "UsageData": {"Size": (v.get("UsageData") or {}).get("Size", 0),
                                       "RefCount": (v.get("UsageData") or {}).get("RefCount")}}
                        for v in raw.get("Volumes") or []],
            "BuildCache": [{"Size": b.get("Size", 0)} for b in raw.get("BuildCache") or []],
        }
    except Exception as exc:
        docker_df = {"error": str(exc)}

    return {"top_paths": top_paths, "docker_df": docker_df, "generated_at": _iso_now()}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hostname() -> str:
    return _read_text(_host_path("/etc/hostname")).strip() or socket.gethostname()


def _uptime_seconds() -> float | None:
    text = _read_text(_host_path("/proc/uptime")).split()
    return float(text[0]) if text else None


def _container_health(attrs: dict[str, Any]) -> str | None:
    """The engine's health verdict — of a container that runs. On a stopped one the engine keeps the
    last probe's answer for good ("unhealthy": the probe that failed as it went down); that is its
    history, not its state, and counted it paints a red "not healthy" over a machine where
    everything that runs is well."""
    state = attrs.get("State", {})
    health = state.get("Health")
    return health.get("Status") if isinstance(health, dict) and state.get("Running") else None


def _safe_container_name(name: str) -> str:
    suffix = f"-{DEPLOYMENT_NAME}"
    return name[:-len(suffix)] if name.endswith(suffix) else name


def _container_summary(container: Any) -> dict[str, Any]:
    attrs = container.attrs
    state = attrs.get("State", {})
    return {
        "id": container.short_id,
        "name": _safe_container_name(container.name),
        "raw_name": container.name,
        "image": attrs.get("Config", {}).get("Image", ""),
        "status": state.get("Status") or container.status,
        "health": _container_health(attrs),
        "started_at": state.get("StartedAt"),
        "restart_count": attrs.get("RestartCount", 0),
        "labels": attrs.get("Config", {}).get("Labels") or {},
    }


#: Each running container's CPU counters as the previous collection read them, and when that was.
#: A container's CPU share is the difference between two readings — ours, not the engine's.
_prev_cpu: dict[str, tuple[int, int]] = {}
_prev_cpu_at = 0.0


#: Each container's inspect, kept until its line in the engine's list changes (DGO-2818). A collection asked the engine
#: ~160 times — an inspect for every container (containers.list does one each) and a stats call for every running one:
#: on the HP (80 running, 2026-12-04) ~0.5 s of this service's CPU and ~0.3 s of the engine's a build, every 10 s while
#: anything polled. What a row shows from the inspect — health, start, restarts, image, labels, pid, network mode —
#: changes with the list's line (State, «Up 2 hours (healthy)», «Restarting …», its names: compose renames a new
#: container before it starts it) or with a new container. The line's age text moves an hour, a day, a week at a time,
#: so a restart nobody watched can leave it as it was: what is kept is forgotten when a collection starts cold
#: (`_containers`), and an entry older than INSPECT_KEEP_S is inspected again whatever its line (the second reader).
INSPECT_KEEP_S = 300
_inspected: dict[str, tuple[tuple, float, Any]] = {}


def _listed_containers() -> list[Any]:
    """The containers, as containers.list(all=True) gives them, from ONE list call and an inspect of what changed."""
    client = docker_client()
    out, seen, now = [], set(), time.monotonic()
    for line in client.api.containers(all=True):
        cid = line["Id"]
        seen.add(cid)
        key = (line.get("State"), line.get("Status"), line.get("Created"), tuple(line.get("Names") or ()))
        hit = _inspected.get(cid)
        if hit is None or hit[0] != key or now - hit[1] > INSPECT_KEEP_S:
            try:
                hit = (key, now, client.containers.get(cid))
            except docker.errors.NotFound:          # gone between the list and the inspect
                continue
            _inspected[cid] = hit
        out.append(hit[2])
    for cid in [c for c in list(_inspected) if c not in seen]:
        _inspected.pop(cid, None)
    return out


_host_mem: list = [0.0, 0]


def _host_now() -> tuple[int, int, int]:
    """The host's CPU time in ns and its online CPUs, read with each container as the engine reads them for
    `system_cpu_usage` (/proc/stat's first line, user … softirq) and `online_cpus` — a share is the difference of two
    such pairs, and the first after an idle stretch is measured over one second — and its memory, read once a minute."""
    lines = _read_text(_host_path("/proc/stat")).splitlines()
    total = sum(int(v) for v in lines[0].split()[1:8]) * (1_000_000_000 // os.sysconf("SC_CLK_TCK"))
    online = sum(1 for ln in lines if ln.startswith("cpu") and ln[3:4].isdigit())
    if time.monotonic() - _host_mem[0] > 60 or not _host_mem[1]:
        _host_mem[:] = [time.monotonic(), int(_mem_info().get("total") or 0)]
    return total, online, _host_mem[1]


def _cgroup_stats(container: Any) -> dict[str, Any] | None:
    """The engine's one-shot reading, in its own shape, from the files it reads itself — no call to the engine
    (DGO-2818). cgroup v1 only; where a file is not there (cgroup v2, another layout), None and the engine is asked.
    Measured on the HP against `stats(one_shot=True)` for all 80 running containers: CPU time, memory used, cache and
    pids equal; the limit is the engine's — the host's memory where no limit is set; the network is the container's
    eth* interfaces, as the engine counts them (not dgo-net's WireGuard ones), and none for a host-network one."""
    cg = HOST_ROOT / "sys" / "fs" / "cgroup"
    cid = container.id
    try:
        acct = next((p for p in (cg / "cpuacct" / "docker" / cid / "cpuacct.usage",
                                 cg / "cpu,cpuacct" / "docker" / cid / "cpuacct.usage") if p.exists()),
                    cg / "cpuacct" / "docker" / cid / "cpuacct.usage")
        cpu = int(acct.read_text())
        mem = cg / "memory" / "docker" / cid
        usage = int((mem / "memory.usage_in_bytes").read_text())
        limit = int((mem / "memory.limit_in_bytes").read_text())
        stat = dict(ln.split() for ln in (mem / "memory.stat").read_text().splitlines() if ln.count(" ") == 1)
        pids = int((cg / "pids" / "docker" / cid / "pids.current").read_text())
        networks: dict[str, dict[str, int]] = {}
        if (container.attrs.get("HostConfig") or {}).get("NetworkMode") != "host":
            pid = int((container.attrs.get("State") or {}).get("Pid") or 0)
            dev = _read_text(_host_path(f"/proc/{pid}/net/dev")) if pid > 0 else ""
            if not dev:
                return None                         # the process is not readable here: the engine says it
            for ln in dev.splitlines()[2:]:
                name, _, nums = ln.partition(":")
                name, nums = name.strip(), nums.split()
                if name.startswith("eth") and name[3:].isdigit():
                    networks[name] = {"rx_bytes": int(nums[0]), "tx_bytes": int(nums[8])}
        system, online, host_mem = _host_now()
    except (OSError, ValueError, IndexError):
        return None
    return {"cpu_stats": {"cpu_usage": {"total_usage": cpu}, "system_cpu_usage": system, "online_cpus": online},
            "memory_stats": {"usage": usage, "limit": min(limit, host_mem or limit),
                             "stats": {"cache": int(stat.get("cache", 0))}},
            "pids_stats": {"current": pids}, "networks": networks}


def _stats_for_container(container: Any) -> dict[str, Any]:
    row = _container_summary(container)
    try:
        # ONE reading, no waiting. Without `one_shot` the engine reads every container twice, a
        # second apart, to fill `precpu_stats`: 1.9 s a container (measured 2026-10-06: six in
        # 11.2 s, against 0.02 s for six one-shot readings). With 53 running containers through 8
        # workers one collection took 16–68 s, so the screen that says "live" was that old — and
        # 53 one-second sampling streams were open on the engine for as long as anyone watched.
        # From the cgroup files where they are (the same numbers, no engine call — DGO-2818).
        stats = _cgroup_stats(container) or container.stats(stream=False, one_shot=True)
        cpu = stats.get("cpu_stats", {})
        now = (cpu.get("cpu_usage", {}).get("total_usage", 0), cpu.get("system_cpu_usage", 0))
        was = _prev_cpu.get(container.id)
        _prev_cpu[container.id] = now
        cpu_delta, system_delta = (now[0] - was[0], now[1] - was[1]) if was else (0, 0)
        online = cpu.get("online_cpus") or len(cpu.get("cpu_usage", {}).get("percpu_usage") or []) or 1
        row["cpu_percent"] = round((cpu_delta / system_delta * online * 100)
                                   if system_delta > 0 and cpu_delta >= 0 else 0, 2)

        mem = stats.get("memory_stats", {})
        usage = int(mem.get("usage", 0))
        cache = int((mem.get("stats") or {}).get("cache", 0))
        limit = int(mem.get("limit", 0))
        used = max(usage - cache, 0)
        row["memory"] = {"used": used, "limit": limit, "percent": round((used / limit * 100) if limit else 0, 1)}
        row["pids"] = (stats.get("pids_stats") or {}).get("current", 0)

        nets = stats.get("networks") or {}
        rx = sum(int(n.get("rx_bytes", 0)) for n in nets.values())
        tx = sum(int(n.get("tx_bytes", 0)) for n in nets.values())
        row["net"] = {"rx": rx, "tx": tx}  # cumulative since container start
    except Exception as exc:
        row["stats_error"] = str(exc)
        row["cpu_percent"] = 0
        row["memory"] = {"used": 0, "limit": 0, "percent": 0}
        row["net"] = {"rx": 0, "tx": 0}
        row["pids"] = 0
    return row


async def _containers(include_stats: bool = True) -> list[dict[str, Any]]:
    global _prev_cpu_at
    if time.time() - _prev_cpu_at > 3 * REFRESH_INTERVAL_S:
        _inspected.clear()                  # a cold start: what was kept may be from before a restart nobody watched
    containers = await asyncio.to_thread(_listed_containers)
    if not include_stats:
        return [_container_summary(c) for c in containers]
    running = [c for c in containers if c.status == "running"]
    stopped = [_container_summary(c) for c in containers if c.status != "running"]
    loop = asyncio.get_running_loop()

    async def reading():
        return await asyncio.gather(*[loop.run_in_executor(_executor, _stats_for_container, c) for c in running])

    # Nothing recent to difference against (the first collection, or the first after nobody
    # watched): a share measured across the whole idle stretch would be an average of hours, shown
    # as "now". Two readings a second apart instead — once, then the collector's own cadence is the gap.
    if time.time() - _prev_cpu_at > 3 * REFRESH_INTERVAL_S:
        _prev_cpu.clear()
        await reading()
        await asyncio.sleep(1)
    stats_rows = await reading()
    _prev_cpu_at = time.time()
    for gone in set(_prev_cpu) - {c.id for c in running}:
        _prev_cpu.pop(gone, None)
    return sorted([*stats_rows, *stopped], key=lambda item: (item.get("status") != "running", item["name"]))


async def _build_overview(measure_storage: bool = True) -> dict[str, Any]:
    os_release = _parse_os_release()
    containers = await _containers(include_stats=True)
    running = sum(1 for c in containers if c.get("status") == "running")
    unhealthy = sum(1 for c in containers if c.get("health") == "unhealthy")
    net_rx = sum((c.get("net") or {}).get("rx", 0) for c in containers)
    net_tx = sum((c.get("net") or {}).get("tx", 0) for c in containers)
    return {
        "generated_at": _iso_now(),
        "host": {
            "hostname": _hostname(),
            "os": os_release.get("PRETTY_NAME") or platform.platform(),
            "kernel": platform.release(),
            "architecture": platform.machine(),
            "uptime_seconds": _uptime_seconds(),
        },
        "cpu": _cpu_info(),
        "memory": _mem_info(),
        "gpu": _gpu_info(),
        "storage": _storage_overview(measure_storage),
        "docker": {"containers_total": len(containers), "containers_running": running, "containers_unhealthy": unhealthy},
        "net": {"rx_total": net_rx, "tx_total": net_tx},
        "containers": containers,
        "cleanup_enabled": bool(CLEANUP_ALLOWED_ACTIONS),
        "cleanup_allowed_actions": sorted(CLEANUP_ALLOWED_ACTIONS),
    }


def _host_facts() -> dict[str, Any] | None:
    """The machine UNDER this one, as a host-side part of the office last wrote it — or None.

    Where the office runs in a VM (WSL, the macOS engine), everything this service measures is the
    VM's: on 2026-10-06 this screen read "memory 64%" while Windows had 275 MB free of 16 GB and
    WSL stopped answering for two minutes. The VM cannot see that; the host can, so the office's
    host-side pass writes it (`data/power/host.json` — on Windows the health task, every five
    minutes: `scripts/windows/platform-keepalive.ps1`). Older than fifteen minutes it is not a
    measurement any more, and nothing is shown rather than an old number.

    `short` is the state: less than 1 GiB free, or less than 8% — the margin under which the VM
    starts to be starved (the two minutes of silence came at 1.7%).

    The file's ONE reader is windows_disk.facts_of (DGO-4072): the storage scanner, its own process, reads it there
    too. With C:'s figures it passes on what else C: holds (the vhdx, WSL's swap, the Recycle Bin, the survey) — its
    figures, never the paths that name the person's Windows profile: this goes into every overview's `vm_host` and
    /api/power, which other DGOs read (windows_disk.PRIVATE_HOST_KEYS)."""
    return windows_disk.without_private(windows_disk.facts_of(_power_read("host.json"), time.time()))


#: the office's self-update state (scripts/follow.sh writes data/follow/state), read through the host root this app
#: already mounts read-only — never a bind of its own: docker would create a missing data/follow as root, and a follow
#: running as the office's user could then write no state at all (second reader)
FOLLOW_DIR = Path(os.getenv("FOLLOW_DIR") or (DEPLOYMENT_PATH / "data" / "follow"))
#: what of it an overview says: when, what came of it, why, the last take's merge once proven healthy, the target it
#: failed on, a take under way, and what that last take was of (its follow target, or the office's own branch)
FOLLOW_KEYS = {"LAST_AT": "at", "LAST_RESULT": "result", "LAST_DETAIL": "detail", "VERIFIED": "verified",
               "FAILED_TARGET": "failed_target", "FAILED_AT": "failed_at", "TAKING": "taking",
               "TAKING_WHAT": "last_take_of",
               # when it was last up to date (a take or a cycle that found it current): a follow that skips on load
               # every cycle has a fresh LAST_AT and no other sign — the Dell skipped all night (DGO-1838)
               "CURRENT_EPOCH": "current_epoch"}


def _follow_state() -> dict[str, Any] | None:
    """This office's follow — its last cycle (when, took / current / skipped / blocked / failed, the reason), the last
    take's merge once proven healthy, the target it failed on — or None where nothing follows here. Served in the overview, so a LINKED
    office reads why a machine did or did not take a green version: until now that was in a file only a shell on the
    machine could read (2026-11-11/12: the HP's and the Dell's takes could be explained only by a terminal on them —
    issues/an-offices-follow-result-can-be-read-only-by-a-shell-on-it-…, DGO-1848). Read fresh: a few lines."""
    try:
        text = (FOLLOW_DIR / "state").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    out: dict[str, Any] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in FOLLOW_KEYS:
            out[FOLLOW_KEYS[key]] = value.strip()[:400] or None
    return out or None


#: the build's own part of the answer, encoded once — in the build's thread, not in each request (DGO-2886): the HP's
#: overview is ~440 KB (101 containers with their compose labels, which Raphael's checks read), and encoding it on
#: every request took 0.2–1.4 s beside a build. A request adds only its small parts (`_snapshot_response`).
_overview_json: list = [None, b"", b""]     # [the cache tuple it encodes, its bytes, its lean bytes]


def _encode(doc: dict[str, Any]) -> bytes:
    """As FastAPI's JSONResponse encodes."""
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _lean(doc: dict[str, Any]) -> dict[str, Any]:
    """The answer to `containers=0`: what a brief view draws — no services, no docker sizes, no folder walk (computers
    drops them for its brief view; asking for this, 362 KB stay here instead of crossing to it — DGO-2886). The
    containers' count stays."""
    st = {k: v for k, v in (doc.get("storage") or {}).items() if k not in ("docker_df", "top_paths")}
    return dict(doc, containers=[], storage=st)


def _encode_both(doc: dict[str, Any]) -> tuple[bytes, bytes]:
    return _encode(doc), _encode(_lean(doc))


def _snapshot_response(cached: tuple[float, dict[str, Any]], lean: bool = False) -> Response:
    """`_snapshot(cached)` as the bytes a reply sends: the build's part as it was encoded once, the rest added."""
    if _overview_json[0] is not cached:     # a snapshot no build encoded (a test's, or a race): encode it now
        _overview_json[:] = [cached, *_encode_both(cached[1])]
    snap = _snapshot((cached[0], {}))
    return Response(_overview_json[2 if lean else 1][:-1] + b"," + _encode(snap)[1:], media_type="application/json")


def _snapshot(cached: tuple[float, dict[str, Any]]) -> dict[str, Any]:
    """Return the cached overview with a freshness marker + the rolling history
    (no deep copy — the background loop replaces the tuple wholesale, never
    mutates in place; history is a separate ring buffer attached per request)."""
    snap = dict(cached[1])
    snap["cache_age_s"] = round(time.time() - cached[0], 1)
    # Under its OWN key. As `host` it replaced the overview's host block — this machine's name,
    # system, kernel, architecture and uptime — and the details card printed "undefined" three
    # times and "windows" for a Linux VM for half a day (2026-10-06).
    snap["vm_host"] = _host_facts()
    snap["follow"] = _follow_state()
    snap["history"] = list(_history)
    if _history:
        last = _history[-1]
        snap["net_rate"] = {"rx": last.get("rx", 0), "tx": last.get("tx", 0)}
    return snap


async def _full_build_once() -> None:
    """Do the expensive full collection (containers + per-container stats) and
    update the served cache + the shared host net RATE. Runs CONCURRENTLY so it
    never blocks the 10s host-sampling cadence."""
    global _overview_cache, _building, _net_rate, _prev_net
    try:
        # the heavy storage walk only while somebody watches — or when there is none yet (a fresh start: the first
        # viewer finds it made); a build kept warm for nobody carries the last one
        result = await _build_overview(measure_storage=time.time() - _last_access < ACTIVE_WINDOW_S
                                       or _storage_cache is None)
        cached = (time.time(), result)
        _overview_json[:] = [cached, *await asyncio.to_thread(_encode_both, result)]   # encoded here, once (DGO-2886)
        _overview_cache = cached
        net = result.get("net") or {}
        total = (net.get("rx_total", 0), net.get("tx_total", 0))
        now = time.time()
        if _prev_net is not None:
            pt, prx, ptx = _prev_net
            dt = max(now - pt, 1e-3)
            _net_rate = (max(0, round((total[0] - prx) / dt)),
                         max(0, round((total[1] - ptx) / dt)))
        _prev_net = (now, total[0], total[1])
    except Exception:
        pass  # keep the last good snapshot
    finally:
        _building = False


@app.get("/api/overview")
async def overview(containers: int = 1) -> Response:
    """Serve the cached snapshot instantly while the background collector keeps it warm — a
    request never blocks on a live collection then. It builds once, here, on the two occasions
    there is nothing warm to serve: the very first hit, and the first after an idle stretch.
    `containers=0`: the lean answer a brief view draws (`_lean`), encoded once as well."""
    lean = not containers
    global _overview_cache, _last_access
    _last_access = time.time()

    # Warm = the collector is still refreshing it (it does every REFRESH_INTERVAL_S while somebody
    # watches). A snapshot older than three of those is from before the collector went idle — a
    # cold start with old numbers in it: the screen opened on two-hour-old tiles under
    # "עודכן לפני 2 שע׳" and stayed so until the next poll (measured 2026-10-06, after an
    # afternoon nobody looked at the machine).
    def warm() -> bool:
        return _overview_cache is not None and time.time() - _overview_cache[0] < 3 * REFRESH_INTERVAL_S

    # …and a snapshot while the collector is building a newer one: a slow build (the HP under load) must not let a
    # request build a second one beside it (the second reader, DGO-2886); the answer says its age (`_snapshot`)
    if warm() or (_overview_cache is not None and _building):
        return _snapshot_response(_overview_cache, lean)
    # cold start: build once under the lock so concurrent first-hits share it
    async with _overview_lock:
        if warm() or (_overview_cache is not None and _building):
            return _snapshot_response(_overview_cache, lean)
        result = await _build_overview()
        cached = (time.time(), result)
        _overview_json[:] = [cached, *await asyncio.to_thread(_encode_both, result)]
        _overview_cache = cached
        return _snapshot_response(_overview_cache, lean)


RECORD_EVERY_S = 60
_rec: dict[str, Any] = {"at": 0.0, "names_at": 0.0, "names": {}, "recorder": None}


def _record_minute() -> None:
    """One line of the month's record (history.py): the host, and the CPU each container used this minute. The
    containers' names come from ONE docker list every ten minutes; their CPU from the host's cgroup files."""
    now = time.time()
    if now - _rec["names_at"] > 600:
        try:
            rows = docker_client().api.containers()
            _rec["names"] = {r["Id"]: (r.get("Names") or ["/?"])[0].lstrip("/") for r in rows}
            _rec["names_at"] = now
        except Exception:  # noqa: BLE001 — the host's line is still written
            pass
    rec = _rec["recorder"] or history.Recorder(POWER_DIR, HOST_ROOT)
    _rec["recorder"] = rec
    try:
        parts = _read_text(_host_path("/proc/loadavg")).split()
        load1, load15 = float(parts[0]), float(parts[2])
    except (ValueError, IndexError):
        load1 = load15 = None
    m = _mem_info()
    # the HOST's free memory beside the VM's own figures, while its fact is fresh (_host_facts): the VM's «mem» said 65 %
    # while Windows had 378 MB free (2026-12-09), and the minute record had no way to show the band the VM froze in —
    # «never fell» over a day needs both the gaps (a frozen VM writes none) and this number (DGO-3095, S1)
    hf = _host_facts()
    top = rec.containers_cpu(_rec["names"], now)
    rec.write({"load1": load1, "load15": load15, "cores": os.cpu_count(), "cpu": round(_cpu_pct or 0, 1),
               "host_free_mb": (hf["mem_free"] >> 20) if hf else None,
               "mem": round(m.get("percent") or 0, 1), "swap_gb": round((m.get("swap_used") or 0) / (1 << 30), 2),
               "disk": round(_disk_usage(HOST_ROOT)["percent"], 1), "top": top,
               # the CPU package's heat, the minute the Dell's hand-made sampler kept outside the office (DGO-1122;
               # msg 825 ask 7): what a machine that cut its own power read before it
               "pkg_c": desk.pkg_temp_c(HOST_ROOT)}, now)
    idle_watch(top, load15, os.cpu_count(), now)    # DGO-3180: and a container that never rests is said, off this minute


def _watch_all() -> None:
    disk_watch()                    # DGO-70: a filling disk is SAID, not discovered
    fault_watch()                   # DGO-4824: and a disk that takes no more writes
    mem_watch()                     # DGO-2111 root 25: and so is a machine out of memory
    load_watch()                    # DGO-2231: and a machine that cannot keep up
    crash_watch()                   # DGO-3868: and a container that falls and starts again, every 5 minutes


def _cheap_host() -> bool:
    """A build here is the cheap one: the containers' cgroup v1 files are readable (`_cgroup_stats`). On cgroup v2
    every running container is asked of the engine — ~0.8 s of CPU for 80 — so nobody watching, nothing is kept warm
    there (the second reader, DGO-2886)."""
    cg = HOST_ROOT / "sys" / "fs" / "cgroup"
    return (cg / "cpuacct" / "docker").is_dir() or (cg / "cpu,cpuacct" / "docker").is_dir()


def _build_due(now: float) -> bool:
    """A full build this tick: while watched (a request within ACTIVE_WINDOW_S), when there is no snapshot, or — where
    a build is cheap — once the snapshot is KEEP_WARM_S old."""
    return (now - _last_access < ACTIVE_WINDOW_S or _overview_cache is None
            or (now - _overview_cache[0] >= KEEP_WARM_S and _cheap_host()))


async def _refresh_loop() -> None:
    """Background collector — keeps `_overview_cache` warm off the request path.
    Wakes every REFRESH_INTERVAL_S and does the full collection every tick while
    the page is being watched (a request within ACTIVE_WINDOW_S), and when idle
    once the snapshot is KEEP_WARM_S old (`_build_due`) — one engine call and the
    cgroup files since DGO-2818 — so no request ever waits for a build (DGO-2886)."""
    global _cpu_pct, _building
    while True:
        # 0) the full container build (cache + net) FIRST in the tick — every tick while watched, else once the
        #    snapshot is KEEP_WARM_S old — fired CONCURRENTLY so the stats collection never stalls the cadence; first,
        #    so no error below skips it, and it starts at the tick's first await: the watchers' thread (DGO-2886)
        started = False
        try:
            if _build_due(time.time()) and not _building:
                _building = started = True
                asyncio.create_task(_full_build_once())
        except Exception:
            if started:                     # only this tick's own flag: never a running build's
                _building = False
        try:
            # 1) cheap host sample EVERY tick (proc reads only) → smooth 10s-resolution
            #    cpu/mem/disk history whether watched or idle. cpu sampled once here.
            _cpu_pct = _cpu_percent()
            _history.append({
                "t": round(time.time(), 1),
                "cpu": round(_cpu_pct or 0, 1),
                "mem": round(_mem_info()["percent"], 1),
                "disk": round(_disk_usage(HOST_ROOT)["percent"], 1),
                "running": _overview_cache[1]["docker"]["containers_running"] if _overview_cache else 0,
                "rx": _net_rate[0],
                "tx": _net_rate[1],
            })
            # their notices are blocking HTTP calls (up to 10 s each): in a thread, so a slow notice centre holds no
            # request and no build (the second reader, DGO-2886)
            await asyncio.to_thread(_watch_all)
            if time.time() - _rec["at"] >= RECORD_EVERY_S:       # DGO-2227: and the month is kept, a line a minute
                _rec["at"] = time.time()
                await asyncio.to_thread(_record_minute)
        except Exception:
            pass  # keep the last good snapshot; retry next tick
        await asyncio.sleep(REFRESH_INTERVAL_S)


@app.on_event("startup")
async def _start_collector() -> None:
    asyncio.create_task(_refresh_loop())


@app.get("/api/history/week")
async def history_week(days: float = 7) -> dict[str, Any]:
    """The month's record summed (history.py): the hours' load and CPU, the top consumers in core-hours, and the
    minutes the load stood over 2× the cores. Read only; `dgo machine week` prints it."""
    days = max(0.04, min(float(days), float(history.KEEP_DAYS)))
    return await asyncio.to_thread(history.week, POWER_DIR, days)


@app.post("/api/disk/probe")
async def disk_probe(payload: dict | None = None) -> dict[str, Any]:
    """Run the disk watch on a GIVEN reading — the proof, without filling a disk.

    `{"percent": 91, "free_gb": 12, "notify": "http://…"}`: the same `disk_alarm()` the loop calls,
    and (only when `notify` is given) the same POST — aimed wherever the caller says, so a proof run
    never writes into the owner's notice list. The real reading is in the answer either way.
    """
    body = payload or {}
    usage = _disk_usage(HOST_ROOT)
    percent = float(body.get("percent", usage["percent"]))
    free = int(float(body.get("free_gb", usage["free"] / (1 << 30))) * (1 << 30))
    alarm = disk_alarm(percent, free)
    posted = None
    target = str(body.get("notify") or "")
    if alarm and target:
        posted = _notify("POST", target.rstrip("/"), _notice_of(alarm))
    return {"real": usage, "percent": percent, "alarm": alarm, "posted": posted,
            "warn_pct": DISK_WARN_PCT, "error_pct": DISK_ERROR_PCT}


@app.get("/api/storage")
def storage() -> dict[str, Any]:
    return _storage_overview(detail=True)


@app.get("/api/cleanup/options")
def cleanup_options() -> dict[str, Any]:
    options = [
        {
            "id": prune.ACTION,
            "title": "Prune what nothing uses — each app's rollback kept",
            "risk": "low",
            "description": "Remove stopped containers left behind (never a compose service's), the build cache and every "
                           "image no container uses, except each app's newest rollback tag (:previous, rollback-…, "
                           "pre-dgo…) and what was built in the last hour. ?dry_run=1 lists it first.",
        },
        {
            "id": "docker_container_prune",
            "title": "Prune stopped containers",
            "risk": "low",
            "description": "Remove containers that are already stopped. Running services are untouched.",
        },
        {
            "id": "docker_image_prune_dangling",
            "title": "Prune dangling images",
            "risk": "low",
            "description": "Remove untagged image layers left by rebuilds.",
        },
        {
            "id": "docker_builder_prune_all",
            "title": "Prune Docker build cache",
            "risk": "low",
            "description": "Remove rebuild cache. Future builds may take longer.",
        },
        {
            "id": "docker_image_prune_all",
            "title": "Prune inactive images",
            "risk": "medium",
            "description": "Remove images not used by any container. They can be pulled or rebuilt again.",
        },
    ]
    for option in options:
        option["enabled"] = option["id"] in CLEANUP_ALLOWED_ACTIONS
        if not option["enabled"]:
            option["disabled_reason"] = (f"Turned off: -{prune.ACTION} in MACHINE_CLEANUP_ALLOWED_ACTIONS"
                                         if option["id"] == prune.ACTION else "Not in MACHINE_CLEANUP_ALLOWED_ACTIONS")
    return {
        "enabled": bool(CLEANUP_ALLOWED_ACTIONS),
        "allowed_actions": sorted(CLEANUP_ALLOWED_ACTIONS),
        "options": options,
    }


# A prune takes minutes on a full disk: the Dell's 22.7 GB of build cache (2026-11-11, DGO-1811) outlasted the
# Docker SDK's default 60 s read timeout, and the action answered 500 while the daemon finished the work. The
# cleanup calls get a client of their own, with a timeout a prune fits in, under the edge's own 600 s
# (traefik's respondingTimeouts): past it a caller through the edge gets nothing back whatever this says.
def _cleanup_timeout() -> int:
    try:
        value = int(os.getenv("MACHINE_CLEANUP_TIMEOUT_S") or "540")
    except ValueError:                       # a knob's typo never stops the app
        return 540
    return value if value > 0 else 540


CLEANUP_ACTIONS = {"docker_container_prune", "docker_image_prune_dangling", "docker_image_prune_all",
                   "docker_builder_prune_all", prune.ACTION}


#: WHICH CONTAINERS A PRESET MAY CAP, and how (DGO-3024, the owner's msg 3498: «אפשרות לנהל אם זה מופעל או לא
#: ובאיזו עצימות, וגם הגבלת משאבים מכל סוג»). A declared allowlist, like the cleanup actions: a name not in it is
#: refused, and an empty list means «קדימה» may plan but not cap. The value applied is the container's CPU QUOTA —
#: `docker update --cpus` — which is reversible because the previous setting is returned and kept by the caller.
LIMIT_CONTAINERS = {
    name.strip() for name in os.getenv("MACHINE_LIMIT_CONTAINERS", "").split(",") if name.strip()
}


def _engine_update_cpus(cid: str, cpus: float) -> None:
    """`POST /containers/<id>/update {"NanoCpus": n}` over the engine's own socket.

    The SDK's `update_container` has no nano_cpus keyword in the version this image carries (measured 2026-12-07:
    «got an unexpected keyword argument 'nano_cpus'»), and `cpu_quota` is refused beside a NanoCpus the office already
    set («Conflict: Cannot update … cpu-quota with non-zero NanoCpus»). So the one field both shapes accept is written
    as the engine's own JSON, over the socket the container already mounts — no SDK, no CLI, nothing new to install."""
    import http.client
    import socket
    import json as _json
    # the mount's target, always: compose hands the HOST's socket path to the volume line only, never to this
    # container's environment, so a host path read here would name a socket that is not inside the container
    path = "/var/run/docker.sock"
    body = _json.dumps({"NanoCpus": int(cpus * 1_000_000_000)}).encode()

    class _UnixHTTP(http.client.HTTPConnection):
        def __init__(self):
            super().__init__("localhost")

        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(20)
            self.sock.connect(path)

    conn = _UnixHTTP()
    try:
        conn.request("POST", f"/containers/{cid}/update", body=body,
                     headers={"content-type": "application/json"})
        res = conn.getresponse()
        text = res.read().decode("utf-8", "replace")
    finally:
        conn.close()
    if res.status not in (200, 204):
        raise RuntimeError("the engine refused it: %s %s" % (res.status, text[:160]))


@app.post("/api/limit")
def apply_limit(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Cap ONE container's CPUs, and answer with what it was: `{"container": "bina-ds-hp", "cpus": 1.5}`.
    Refused by name when the container is not in MACHINE_LIMIT_CONTAINERS — the office's own screen decides the
    intensity, but the list of what that intensity may touch is declared here, not on the screen."""
    body = body or {}
    name = str(body.get("container") or "").strip()
    try:
        cpus = float(body.get("cpus"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="cpus must be a number")
    if cpus <= 0:
        raise HTTPException(status_code=400, detail="cpus must be above zero")
    if name not in LIMIT_CONTAINERS:
        raise HTTPException(status_code=403, detail=f"{name} is not in MACHINE_LIMIT_CONTAINERS — nothing was changed")
    client = docker.from_env(timeout=30)
    try:
        c = client.containers.get(name)
        before = (c.attrs.get("HostConfig") or {}).get("NanoCpus")
        # NanoCpus, NOT cpu_quota: a container the office started with `cpus:` carries NanoCpus, and the engine refuses
        # a cpu_quota beside it («Conflict: Cannot update … cpu-quota with non-zero NanoCpus», measured 2026-12-07 —
        # the two are one setting expressed twice). NanoCpus is the one both shapes accept.
        _engine_update_cpus(c.id, cpus)
        return {"ok": True, "container": name, "cpus": cpus,
                "before_cpus": round(before / 1e9, 3) if before else None}
    except docker.errors.NotFound:
        raise HTTPException(status_code=404, detail=f"no container {name}")
    except docker.errors.APIError as e:
        raise HTTPException(status_code=502, detail=f"the engine refused it: {str(e)[:160]}")


@app.post("/api/cleanup/{action_id}")
def run_cleanup(action_id: str, dry_run: bool = False) -> dict[str, Any]:
    # a dry run changes nothing, so it answers even where the action is turned off; only the declared one has one
    if action_id not in CLEANUP_ALLOWED_ACTIONS and not (dry_run and action_id == prune.ACTION):
        if action_id == prune.ACTION:          # on by default: what turned it off is the `-id`, and adding it back does nothing
            raise HTTPException(status_code=403, detail=f"Cleanup action is turned off. Remove -{action_id} from MACHINE_CLEANUP_ALLOWED_ACTIONS to enable it.")
        raise HTTPException(status_code=403, detail=f"Cleanup action is disabled. Add {action_id} to MACHINE_CLEANUP_ALLOWED_ACTIONS to enable it.")
    if action_id not in CLEANUP_ACTIONS:
        raise HTTPException(status_code=404, detail="Unknown cleanup action")
    if dry_run and action_id != prune.ACTION:
        raise HTTPException(status_code=400, detail=f"Only {prune.ACTION} has a dry run; nothing was done")
    timeout = _cleanup_timeout()
    client = docker.from_env(timeout=timeout)
    try:
        if action_id == prune.ACTION:
            try:
                report = prune.run(client.api, dry_run=dry_run, heavy=desk.heavy_slot(LOCKS_DIR, HOST_ROOT / "proc" / "locks"),
                                   path=prune.free_path(client.api, HOST_ROOT))
            except prune.Busy as e:
                raise HTTPException(status_code=409, detail=f"{e} — nothing was removed") from None
            report["host_c_free"] = prune.host_c_free(POWER_DIR)
            if dry_run:
                return {"action": action_id, "result": report, "generated_at": _iso_now()}
            result = report
        elif action_id == "docker_container_prune":
            result = client.containers.prune()
        elif action_id == "docker_image_prune_dangling":
            result = client.images.prune(filters={"dangling": True})
        elif action_id == "docker_image_prune_all":
            result = client.images.prune(filters={"dangling": False})
        else:
            result = client.api.prune_builds(all=True)
    except requests.exceptions.ReadTimeout:
        # the daemon keeps going after the read gives up: say so, never «failed»
        raise HTTPException(status_code=504, detail=f"{action_id} did not answer in {timeout} s; the daemon may "
                            "still finish it — the storage card shows what it freed") from None
    finally:
        client.close()
    global _overview_cache, _storage_cache
    _overview_cache = None
    _storage_cache = None
    return {"action": action_id, "result": result, "generated_at": _iso_now()}


# ── Storage: every byte of the disks, whose it is, and its cleanup (DGO-4071, DGO-4073) ───────────────────────────────
# storage_index.py walks the disks as root (a process of its own, nice 19, the idle I/O class) and writes the index;
# storage-rules.yaml says what every kind is and may have done to it; storage_apply.py plans and applies, measured on the
# floor disk. A request reads the last index: it never waits for a walk (on the HP a full one is minutes).
import uuid  # noqa: E402

import storage_apply  # noqa: E402
import storage_index  # noqa: E402
from fastapi import Request  # noqa: E402

STORAGE_DIR = Path(os.getenv("MACHINE_DATA_DIR", "/data/machine"))
STORAGE_INDEX = STORAGE_DIR / "storage-index.json"
STORAGE_HISTORY = STORAGE_DIR / "storage-history.jsonl"
#: an index older than this is not acted on: what it says may have moved (the plan still reads it)
STORAGE_APPLY_MAX_AGE_S = 26 * 3600
_scan: dict[str, Any] = {"proc": None, "started": None, "full": False, "last_exit": None}
_scan_lock = threading.Lock()
_apply_state: dict[str, Any] = {"running": None}
_apply_lock = threading.Lock()
_index_cache: tuple[float, dict] | None = None


def _storage_rules() -> "storage_index.Rules":
    doc = storage_index.load_rules()
    idx = _read_index() or {}
    return storage_index.Rules(doc, storage_index.host_of(str(DEPLOYMENT_PATH)), idx.get("docker_root") or "/var/lib/docker")


def _storage_allowed() -> set[str]:
    return storage_index.Rules(storage_index.load_rules(), "/", "/").allowed(os.getenv("MACHINE_STORAGE_ACTIONS", ""))


def _read_index() -> dict | None:
    """The last index, read again only when its file changed."""
    global _index_cache
    try:
        m = STORAGE_INDEX.stat().st_mtime
    except OSError:
        return None
    if _index_cache is None or _index_cache[0] != m:
        try:
            _index_cache = (m, json.loads(STORAGE_INDEX.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None
    return _index_cache[1]


def _scan_running() -> bool:
    p = _scan.get("proc")
    if p is not None and p.poll() is not None:
        _scan["last_exit"], _scan["proc"] = p.returncode, None
    return _scan.get("proc") is not None


def _storage_scan(full: bool = False) -> bool:
    """Start a pass (False when one is running). Its own process, at the lowest CPU and I/O priority there is."""
    import sys
    with _scan_lock:
        if _scan_running():
            return False
        STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        cmd = ["nice", "-n", "19", "ionice", "-c3", sys.executable, str(APP_ROOT / "storage_index.py"),
               "--out", str(STORAGE_INDEX), "--survey"] + (["--full"] if full else [])
        log = open(STORAGE_DIR / "storage-scan.log", "ab")
        _scan.update(proc=subprocess.Popen(cmd, stdout=log, stderr=log, cwd=str(APP_ROOT)), started=time.time(), full=full)
        log.close()
        return True


def _storage_nightly() -> None:
    """The nightly full pass at storage-rules' scan_hour (the machine's local hour), when the last full one is 20 h old;
    a first pass five minutes after start when there is no index at all."""
    time.sleep(300)
    if _read_index() is None:
        _storage_scan(full=True)
    while True:
        try:
            rules = storage_index.load_rules()
            hour = int((rules.get("settings") or {}).get("scan_hour", 3))
            idx = _read_index() or {}
            last_full = storage_index._ts(idx.get("last_full_at") or "") if idx else 0
            if time.localtime().tm_hour == hour and time.time() - last_full > 20 * 3600:
                _storage_scan(full=True)
        except Exception:  # the loop outlives any one bad night
            pass
        time.sleep(600)


@app.on_event("startup")
async def _start_storage_nightly() -> None:
    threading.Thread(target=_storage_nightly, daemon=True, name="storage-nightly").start()


def _node_lean(n: dict) -> dict:
    keep = ("id", "label", "path", "bytes", "kind", "owner", "in_use", "protected", "action", "gain", "last_touch",
            "red", "withheld", "risk", "kept", "parent", "old_bytes", "volume", "tags", "worktree", "gain_estimated",
            "measured_at", "live")
    out = {k: n[k] for k in keep if k in n and n[k] not in (None, [], {})}
    out["children"] = len(n.get("children") or [])
    return out


@app.get("/api/storage/index")
def storage_index_api(nodes: int = 0) -> dict[str, Any]:
    """The last index: the floor disk, every disk's bar by kind and what was not measured (with why), the cards, and the
    first two levels of every disk. `?nodes=1` gives every node. Never waits for a walk."""
    idx = _read_index()
    scan = {"running": _scan_running(), "started": storage_index._iso(_scan.get("started")), "full": _scan.get("full"),
            "last_exit": _scan.get("last_exit")}
    if idx is None:
        return {"generated_at": None, "scan": scan}
    all_nodes = idx.get("nodes") or {}
    out = {k: v for k, v in idx.items() if k != "nodes"}
    out["scan"] = scan
    if nodes:
        out["nodes"] = {k: _node_lean(v) for k, v in all_nodes.items()}
    else:
        top: dict[str, dict] = {}
        for d in idx.get("disks") or []:
            dn = all_nodes.get(d.get("node") or "")
            if not dn:
                continue
            top[dn["id"]] = {**_node_lean(dn), "children_ids": dn["children"]}
            for c in dn["children"]:
                cn = all_nodes.get(c)
                if cn:
                    top[c] = {**_node_lean(cn), "children_ids": cn["children"][:50]}
        for r in idx.get("recommendations") or []:
            for c in r.get("nodes") or []:
                if c in all_nodes and c not in top:
                    top[c] = _node_lean(all_nodes[c])
        out["nodes"] = top
    return out


@app.get("/api/storage/node/{nid}")
def storage_node(nid: str) -> dict[str, Any]:
    """One node, the path up to its disk, and its children (largest first)."""
    if not re.fullmatch(r"[0-9a-f]{12}", nid or ""):
        raise HTTPException(status_code=400, detail="a node id is 12 hex characters")
    idx = _read_index()
    nodes = (idx or {}).get("nodes") or {}
    n = nodes.get(nid)
    if n is None:
        raise HTTPException(status_code=404, detail="no such node in the last index")
    up, p = [], n.get("parent")
    while p and p in nodes and len(up) < 40:
        up.append({"id": p, "label": nodes[p].get("label"), "bytes": nodes[p].get("bytes")})
        p = nodes[p].get("parent")
    return {"node": {**_node_lean(n), "self_bytes": n["bytes"] - sum(nodes[c]["bytes"] for c in n["children"] if c in nodes)},
            "up": list(reversed(up)), "children": [_node_lean(nodes[c]) for c in n["children"] if c in nodes],
            "generated_at": idx.get("generated_at")}


@app.get("/api/storage/history")
def storage_history(limit: int = 50) -> dict[str, Any]:
    """The cleanups done, newest first (when, who, what, and what came back on the floor disk), and the one running."""
    rows: list[dict] = []
    try:
        with STORAGE_HISTORY.open(encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return {"running": _apply_state.get("running"), "history": list(reversed(rows))[:max(1, min(limit, 500))]}


@app.post("/api/storage/scan")
def storage_scan(full: int = 0) -> Response:
    """Measure now. 202 when a pass started, 409 when one is running (its start is in the answer)."""
    started = _storage_scan(full=bool(full))
    body = {"started": started, "since": storage_index._iso(_scan.get("started")), "full": _scan.get("full")}
    return Response(json.dumps(body), status_code=202 if started else 409, media_type="application/json")


def _ids(body: dict | None) -> list[str]:
    ids = (body or {}).get("nodes") or []
    if not isinstance(ids, list) or len(ids) > 500 or not all(isinstance(i, str) and re.fullmatch(r"[0-9a-f]{12}", i)
                                                             for i in ids):
        # past 500 is refused, never cut: a selection cut short would be done in part, its rest silently not
        raise HTTPException(status_code=400, detail='{"nodes": ["<12-hex node id>", …]} — at most 500')
    return ids


@app.post("/api/storage/plan")
def storage_plan(body: dict | None = None) -> dict[str, Any]:
    """What the selection frees (measured), its risk and what is kept, and the floor disk after — nothing is done."""
    idx = _read_index()
    if idx is None:
        raise HTTPException(status_code=409, detail="no index yet — measure first (POST /api/storage/scan)")
    return storage_apply.plan(idx, _ids(body), _storage_allowed())


def _floor_free(idx: dict) -> int | None:
    """The floor disk's free bytes now: C: through the bridge on WSL, else the floor's own mount."""
    floor = (idx.get("floor") or {})
    if floor.get("id") == "C":
        st = storage_index.statvfs(str(HOST_ROOT / storage_index.WINDOWS_DRIVE))
    else:
        label = floor.get("label") or "/"
        st = storage_index.statvfs(str(HOST_ROOT) + (label if label != "/" else ""))
    return (st or {}).get("free")


def _guest_trim(wait_s: float) -> dict | bool:
    """Ask for a trim (data/power/fstrim.request) and wait until one ran: only then has a delete inside the DGO come back
    to C:. Which side answered and its exit, or False when none did in time."""
    t0 = time.time()
    marks = storage_apply.trim_marks(POWER_DIR)       # before the request: a new answer is one that differs from these
    try:
        (POWER_DIR / "fstrim.request").write_text(_iso_now() + " storage apply\n")
    except OSError:
        return False
    while time.time() - t0 < wait_s:
        time.sleep(10)
        got = storage_apply.trim_answer(POWER_DIR, marks)
        if got:
            return got
    return False


@app.post("/api/storage/apply")
def storage_apply_api(request: Request, body: dict | None = None) -> Response:
    """Do the selection: every node vetted, looked at again on the disk just before it goes, its action run, the floor
    disk measured before and after (after the trim on WSL), one line in the history. 202 with the job; its progress and
    result are in GET /api/storage/history. 403 when any node is refused — then nothing is done.

    A linked office never reaches this directly: a request the link's door carried (`x-dgo-office`) is refused here,
    and goes through the computers app of THIS office, which checks the door's signed identity and the herd
    (DGO-4073; dgo-security.md §3.11)."""
    if request.headers.get("x-dgo-office"):
        raise HTTPException(status_code=403, detail="a linked office applies through this office's computers app, which "
                                                    "checks who is asking — nothing was done")
    idx = _read_index()
    if idx is None:
        raise HTTPException(status_code=409, detail="no index yet — measure first (POST /api/storage/scan)")
    if time.time() - storage_index._ts(idx.get("generated_at") or "") > STORAGE_APPLY_MAX_AGE_S:
        raise HTTPException(status_code=409, detail="the index is older than a day — measure again first; nothing was done")
    ids = _ids(body)
    by = (body or {}).get("by") if isinstance((body or {}).get("by"), dict) else {}
    by = {k: str(v)[:120] for k, v in by.items() if k in ("user", "office", "via", "verified", "item")}
    by.setdefault("via", "local")
    # `by` is what the caller says; where the request came from is what the network says, and both are kept
    by["from"] = (request.client.host if request.client else "") or "?"
    allowed = _storage_allowed()
    p = storage_apply.plan(idx, ids, allowed)
    if not p["ok"]:
        raise HTTPException(status_code=403, detail={"error": "refused — nothing was done",
                                                     "items": [x for x in p["items"] if not x["ok"]]})
    if not _apply_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="a cleanup is running — nothing was done")
    try:
        rules = _storage_rules()
        on_wsl = (idx.get("floor") or {}).get("id") == "C"

        def report(state: dict) -> None:
            _apply_state["running"] = state

        def said(error: Any, status: int | None, refused: bool) -> None:
            """A job that ended without its own line is a line in the history too: who asked, what, and why. A Refused
            is said before anything was done; anything else may have come after items were done, and says so."""
            line = {"id": uuid.uuid4().hex[:12], "at": _iso_now(), "by": by, "index_at": idx.get("generated_at"),
                    "expected": p["gain"], "items": [{"id": i} for i in ids], "status": status, "done_at": _iso_now(),
                    **({"refused": error} if refused else
                       {"failed": error, "note": "the job stopped on an error: what it did before is unknown here — "
                                                 "measure again (POST /api/storage/scan) to see the disk as it is"})}
            _apply_state["running"] = {"error": error, "status": status, "done_at": line["done_at"]}
            try:
                STORAGE_HISTORY.parent.mkdir(parents=True, exist_ok=True)
                with STORAGE_HISTORY.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(line, ensure_ascii=False) + "\n")
            except OSError:
                pass

        def run() -> None:
            client = None
            try:
                client = docker.from_env(timeout=_cleanup_timeout())
                try:
                    image = client.api.inspect_container(f"machine-{DEPLOYMENT_NAME}")["Image"]
                except Exception:
                    image = "ghcr.io/bina-solution/digital-office/machine:latest"
                ctrs = storage_index.docker_facts(client.api).get("containers") or []
                keep_tmp = [w["path"] for w in storage_index.worktrees(rules.checkout, ctrs) if w["path"].startswith("/tmp/")]
                ctx = {"api": client.api, "rules": rules, "image": image, "history": STORAGE_HISTORY, "report": report,
                       "heavy": lambda: desk.heavy_slot(LOCKS_DIR, HOST_ROOT / "proc" / "locks"),
                       "floor": lambda: _floor_free(idx), "keep_tmp": keep_tmp,
                       "trim": (lambda: _guest_trim(rules.s("trim_wait_s", 420))) if on_wsl else None}
                job = storage_apply.Applier(ctx).run(idx, ids, by, allowed)
                _apply_state["running"] = None
                _apply_state["last"] = job
            except storage_apply.Refused as e:
                said(e.detail, e.status, True)
            except Exception as e:  # said in the answer the screen polls and in the history, never silent
                said(str(e)[:300], None, False)
            finally:
                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass
                _apply_lock.release()
                global _overview_cache, _storage_cache
                _overview_cache = None
                _storage_cache = None
                _storage_scan(full=False)            # the index says what is there now

        _apply_state["running"] = {"at": _iso_now(), "by": by, "expected": p["gain"], "items": len(ids), "state": "starting"}
        threading.Thread(target=run, daemon=True, name="storage-apply").start()
    except BaseException:
        _apply_lock.release()                # nothing started: the next cleanup is not locked out by this one
        raise
    return Response(json.dumps({"started": True, "expected": p["gain"], "floor": p["floor"], "items": p["items"]},
                               ensure_ascii=False), status_code=202, media_type="application/json")


# ── Power: how the office behaves when the machine it runs on locks, sleeps or closes its lid ──────
# The office runs inside a VM on the owner's laptop, and a sleeping laptop freezes the VM and every
# agent in it (measured 2026-09-29: 28 of 43 agent-hours spent frozen). Whether to stay awake is a
# HOST decision, so a small agent on the host enforces it (packaging/macos/power-agent.py, started
# with the engine). This service only owns the two files the owner and that agent share:
#   policy.json — what the owner chose per situation (written here, read by the host agent)
#   status.json — what the host agent sees and did (written by it, read here)
# Both live in data/power/ of the checkout, which the host and this container both see.
POWER_DIR = Path(os.getenv("POWER_DIR", "/data/power"))
POWER_STALE_S = 90  # the host agent writes every ~15 s; older than this, it is not running
POWER_CHOICES = ("run", "sleep")
POWER_DEFAULTS: dict[str, Any] = {
    "version": 1,
    # "run": keep the machine awake so the office keeps working; "sleep": let it sleep as usual.
    "lock": {"ac": "run", "battery": "run"},   # screen locked, display off, nobody at the keyboard
    "lid": {"ac": "run", "battery": "run"},    # lid closed
    "battery_floor": 20,                       # on battery below this %, always let it sleep
    "thermal_guard": True,                     # under serious thermal pressure, let it sleep
}


def _power_read(name: str) -> dict[str, Any] | None:
    try:
        import json

        return json.loads((POWER_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _power_policy() -> dict[str, Any]:
    import copy

    policy = copy.deepcopy(POWER_DEFAULTS)
    stored = _power_read("policy.json") or {}
    for key in ("lock", "lid"):
        for src in ("ac", "battery"):
            value = (stored.get(key) or {}).get(src)
            if value in POWER_CHOICES:
                policy[key][src] = value
    floor = stored.get("battery_floor")
    if isinstance(floor, int) and 5 <= floor <= 90:
        policy["battery_floor"] = floor
    if isinstance(stored.get("thermal_guard"), bool):
        policy["thermal_guard"] = stored["thermal_guard"]
    return policy


# Is somebody at the desk (DGO-1797)? desk.py asks the desktop itself every DESK_TICK_S and writes
# data/power/desk.json, which the heavy-work admit reads and this screen shows. A reading older than
# DESK_STALE_S is «unknown» — and unknown is never «in use», so a dead sampler holds no job.
DESK_TICK_S = 10
DESK_STALE_S = 60
LOCKS_DIR = Path(os.getenv("LOCKS_DIR", "/data/locks"))   # the office's data/.locks, read-only (docker-compose.yml)
DESK_RETRY_S = 300   # a desk that answered «unknown» (no GNOME, a refusal) is asked again this often, not every tick
# desk.json is written when its answer changes (in use or not, how, why) and otherwise every DESK_BEAT_S — under
# DESK_STALE_S, so its readers (this screen, the heavy-work admit) keep their freshness rule. It was rewritten every
# 10 s on every office, a server with no desktop too (DGO-2223); a machine with no desktop now wakes every DESK_BEAT_S.
# 20, not 30: a write is due only at a tick, and a tick waits on read_desk (up to ~5 s a bus that hangs, and a desktop
# may have two), so the file's age reaches beat + tick + 2 reads — under DESK_STALE_S with this margin.
DESK_BEAT_S = 20


def _desk_write_due(key, wrote, tick: float, wrote_at: float) -> bool:
    """Write desk.json now? Its answer changed, or the last write is DESK_BEAT_S old."""
    return key != wrote or tick - wrote_at >= DESK_BEAT_S


def _desk_loop() -> None:
    last: dict[str, Any] | None = None
    ask_at = 0.0
    wrote, wrote_at = None, -1e9
    while True:
        tick = time.monotonic()                  # the retry clock: a clock step on the host never delays it
        try:
            if last is None or last.get("in_use") is not None or tick >= ask_at:
                last = desk.read_desk(HOST_ROOT)
                ask_at = tick + (DESK_RETRY_S if last.get("in_use") is None else 0)
            key = (last.get("in_use"), last.get("how"), last.get("why"))
            if _desk_write_due(key, wrote, tick, wrote_at):
                desk.write_desk(POWER_DIR, {**last, "at": int(time.time())})
                wrote, wrote_at = key, tick
        except Exception:  # noqa: BLE001 — the sampler never stops the app
            pass
        time.sleep(DESK_TICK_S if last and last.get("in_use") is not None else DESK_BEAT_S)


@app.on_event("startup")
async def _start_desk() -> None:
    threading.Thread(target=_desk_loop, name="desk", daemon=True).start()


def _desk_now() -> dict[str, Any] | None:
    reading = _power_read("desk.json")
    if not reading or not isinstance(reading.get("at"), (int, float)):
        return None
    age = max(0, int(time.time() - reading["at"]))
    if age > DESK_STALE_S:
        return {**reading, "in_use": None, "how": "unknown", "why": f"the reading is {age} s old", "age_s": age}
    return {**reading, "age_s": age}


@app.get("/api/power")
def power() -> dict[str, Any]:
    status = _power_read("status.json")
    agent = "absent"
    age = None
    if status and isinstance(status.get("updated_at"), (int, float)):
        age = max(0, int(time.time() - status["updated_at"]))
        agent = "running" if age <= POWER_STALE_S else "stale"
    # …and WHICH host this is, when its host-side pass says so: the agent that enforces the policy
    # exists for macOS; on a Windows host its absence is not a fault to start something about.
    host = _host_facts()
    return {"policy": _power_policy(), "defaults": POWER_DEFAULTS, "status": status,
            "agent": agent, "age_s": age, "host_os": (host or {}).get("os") or "",
            # the host's own memory (free, total, the fact's age; None without a fresh fact): what a job that must not
            # starve the machine under the VM admits on, as a build does on data/power/host.json — newsflow's scheduled
            # pass (DGO-3095 S1). Asked here and not on /api/overview, whose every hit wakes the collector.
            "host": host,
            "desk": _desk_now(), "heat": {"pkg_c": desk.pkg_temp_c(HOST_ROOT)},
            # a battery on the machine itself, and whether this is an engine's VM on a person's computer (desk): with no
            # agent and no host OS, no battery AND no engine VM is a server — the card's one line (DGO-1801)
            "battery": desk.has_battery(HOST_ROOT), "engine_vm": desk.engine_vm(HOST_ROOT),
            "heavy": desk.heavy_slot(LOCKS_DIR, HOST_ROOT / "proc" / "locks"), "generated_at": _iso_now()}


@app.put("/api/power/policy")
def set_power_policy(body: dict[str, Any]) -> dict[str, Any]:
    import json

    policy = _power_policy()
    for key in ("lock", "lid"):
        for src, value in (body.get(key) or {}).items():
            if src not in ("ac", "battery") or value not in POWER_CHOICES:
                raise HTTPException(status_code=400, detail=f"{key}.{src} must be one of {POWER_CHOICES}")
            policy[key][src] = value
    if "battery_floor" in body:
        floor = body["battery_floor"]
        if not isinstance(floor, int) or not 5 <= floor <= 90:
            raise HTTPException(status_code=400, detail="battery_floor must be an integer between 5 and 90")
        policy["battery_floor"] = floor
    if "thermal_guard" in body:
        if not isinstance(body["thermal_guard"], bool):
            raise HTTPException(status_code=400, detail="thermal_guard must be true or false")
        policy["thermal_guard"] = body["thermal_guard"]
    POWER_DIR.mkdir(parents=True, exist_ok=True)
    tmp = POWER_DIR / ".policy.json.tmp"
    tmp.write_text(json.dumps(policy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(POWER_DIR / "policy.json")   # atomic: the host agent never reads half a file
    return {"policy": policy, "saved_at": _iso_now()}
