"""One backup of this office into a restic repository on a target (DGO-1523, the run).

ONE RUN

    1. Admission. One run at a time in this process; none sooner than DATA_RUN_MIN_INTERVAL after the
       last one started (POST /api/backup has no caller check of its own, and every run on an
       append-only target is a copy nobody can remove); free space on the archive root of what the last
       run staged and a fifth — on a first run, of its estimate (`estimate`) — plus DATA_RUN_MIN_FREE.
       A run that does not start says why (Refused), never a silent success. What a run cut short left
       in staging goes first: the containers still writing there (`stop_mounted`), then its files.
    2. The key: backup_key-<office> in this office's vault. It is made there once, and only while the
       repository does not exist yet. A missing key in front of an existing repository stops the run:
       a new key cannot open it, and nobody would know until the day of a restore.
    3. The export: the archiver (scripts/deployment-archive.py export --mode full --files-in-place), the
       one program export and import have always used, into a staging directory under the archive root.
       Only the hooks' dumps (and the secrets and declarations) are staged: every volume and folder it
       would tar is recorded in its manifest instead, and the caches (data.cache) are left out (C14: vps1's
       whole office staged as tarballs was about 15 GB against 9.7 GB free, and a gzip stream is uploaded
       whole every night). Free space under DATA_RUN_MIN_FREE while it runs (the floor) stops it as its
       deadline does, with its containers.
    4. restic, in a throwaway helper container (pinned by digest; a quarter of the host's cores, 0.25 to 1
       CPU, or the target's `cpus`, with GOMAXPROCS to match (`cpu_share`); 1 GiB; the staging directory
       read-only at /backup/office, and each store the export left in place read-only at its fixed place
       under /backup/files — `in_place`; one snapshot of both), talking to THIS service's /repo/<target>/ with a token for this
       run only (restic_store.py). The repository address, which carries the token, and the key go to
       the helper on its STDIN, into a tmpfs: never an argv, never an environment the engine keeps in
       the container's config, never a log (the helper's log driver is none).
    5. init when the repository does not exist (and only then: a key it does not open stops the run);
       the stale locks of a run cut short are removed (never a live one); backup with --host <office>
       and tags, its upload capped at the target's `limit_upload_kib` (LIMIT_UPLOAD_KIB when it names
       none), one file read at a time (--read-concurrency 1, HELPER); on a target that may delete,
       forget by KEEP (7/4/6), pruned on PRUNE_DAY (`retention`);
       then check --read-data-subset=<weekday>/7, so every byte is read once a week.
    6. The token is closed and the staging directory removed on every path out of the run; what a
       process that died mid-run left there is removed when the next run starts.
    7. For a new repository the key is read back from the vault once more and must be the one that
       made it. The result (snapshot, sizes, the check) is kept in the service's volume.

THE HERD STORE, ON ANOTHER OFFICE (slice 3)

    A REMOTE target ({remote, target, link}, restic_store.py) is a store another office keeps, reached
    through that office's link door. The run asks it over the link FIRST, before anything is made or
    exported: POST <remote>/api/repo-runs with a proof made with the pair's secret (link_proof.py). The
    answer says whether the repository exists, so the key rule above holds across offices, and a store
    that does not admit this office stops the run with nothing sent. That first run is closed at once;
    after the export a second one is opened for the helper, whose repository address is the store's
    door with that run's token. It is closed on every path out of the run.

THE NIGHTLY RUN

    A target with `nightly_utc: "HH:MM"` is due once that time of day plus its `spread` (the same every night for
    one office and target, ≤ DATA_NIGHTLY_SPREAD) has passed since its last start (`due`), and app.py's schedule
    starts it. A night the service was down is caught up when it is back. A target never run waits for the first
    such time after this service first saw it scheduled (`first_seen`): never the moment it is written.

    NOTHING AT ALL while the office's backups are off (`backups_on`, DGO-4083): only DGO_BACKUPS=on in its .env
    turns them on, and a fresh office has no such line. A target in the file waits; a run a person starts (the
    API, the screen's «back up now») is asked for, and runs.

    A target that may delete then forgets by KEEP and prunes on PRUNE_DAY, or on any night once its last prune is
    PRUNE_OVERDUE old (`retention`) — and never while another office is pulling it: the store marks the target for
    the helper's whole run (restic_store.Runs.begin_delete), a pull asked for meanwhile is answered 503, and a
    night that finds a pull open deletes nothing (DGO-1517).

WHAT IT IS NOT YET

    One snapshot of the whole office, not one per app: the archiver's per-app export carries no office
    part (secrets, declarations). The files are read in place, so a night sends only the files that
    changed; the hooks' dumps are still compressed (pg_dump -Fc), so each night sends them whole. Both
    are ob-4's.

    A restore: `restic restore <snapshot> --target <dir>` (as root, so owners come back), then
    `deployment-archive.py import <dir>/backup/office`, which reads each in-place store from
    <dir>/backup/files/… where it would unpack a tarball, and compares the facts after.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import pathlib
import re
import secrets
import shutil
import signal
import subprocess
import threading
import base64
import http.client
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import link_proof as LINK
import restic_store as STORE

# restic 0.18.0, by digest: a moving tag is a different program on the day somebody pulls (G74)
RESTIC_IMAGE = os.environ.get("DATA_RESTIC_IMAGE") or (
    "restic/restic:0.18.0@sha256:4cf4a61ef9786f4de53e9de8c8f5c040f33830eb0a10bf3d614410ee2fcb6120")
# How the helper reaches this service: its container name, which is unique per office (compose's
# container_name), not the bare service name, which two offices on one engine would both answer to.
SELF = os.environ.get("DATA_REPO_SELF") or \
    f"data-management-{os.environ.get('DEPLOYMENT_NAME') or 'bina-deployment'}:8080"
NETWORK = os.environ.get("DATA_RUN_NETWORK") or os.environ.get("BBOX_SHARED_NETWORK") or "traefik-network"  # DGO-2368
# restic's own cache (index, snapshots, tree packs; never file data), kept across nights in this app's declared volume
# `restic-cache` (docker-compose.yml, app.json data.volumes + data.cache): compose's `<project>_restic-cache`, so the
# inventory reads it as this app's and the off-server copy leaves it out. restic keys it by repository id inside, so
# targets never mix. Without it (`--no-cache`, 870f6882e) every night re-fetched each parent tree over HTTP: on the HP,
# 2026-12-10, a backup ran 5 h 28 min and uploaded nothing in its last hour — 3,043 GETs of the same two tree packs, 0
# data writes (DGO-3095 cell 9.1).
def cache_volume() -> str:
    import inventory as INV          # as live_databases' caller does: inventory is imported where it is used
    return os.environ.get("DATA_RESTIC_CACHE") or f"{INV.project_name()}_restic-cache"
# The name THIS office has on its links (`DGO_OFFICE_ID`), which the store's door writes as the asker
# (x-dgo-office) and the proof must name. It is not DEPLOYMENT_NAME: the MacBook is `local` to compose
# and `macbook` to every link. Without a declared id the run's own office name is used.
LINK_OFFICE = os.environ.get("DGO_OFFICE_ID") or ""
VAULT = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
MIN_FREE = int(os.environ.get("DATA_RUN_MIN_FREE") or 2 * 1024 ** 3)
#: the machine app reads the Windows drive under a WSL guest (its /api/storage `windows`, DGO-2922)
MACHINE = (os.environ.get("DATA_MACHINE_URL") or "http://machine:8080").rstrip("/")
MIN_INTERVAL = float(os.environ.get("DATA_RUN_MIN_INTERVAL") or 3600)
# a first backup of a large office over a slow uplink takes long; past this a hung step is stopped
RUN_TIMEOUT = float(os.environ.get("DATA_RUN_TIMEOUT") or 24 * 3600)
EXPORT_TIMEOUT = float(os.environ.get("DATA_EXPORT_TIMEOUT") or 12 * 3600)
# how often the export's disk is read while it runs: free space under MIN_FREE (the floor) stops it (archiver_export)
FLOOR_EVERY = 5.0
_OFFICE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}")
_ONE = threading.Lock()
# What a target that may delete keeps (DGO-1517, «7/4/6»): the last snapshot of each of the last 7 days, of each of
# the last 4 weeks and of each of the last 6 months. Forgotten every night; their unreferenced data pruned on PRUNE_DAY
# (ISO weekday, 7 = Sunday), so the week's prune is one night's long step and the other six stay short. An append-only
# target (the herd store, a store given to another office) and a remote one keep every snapshot: nothing is forgotten.
KEEP = (("daily", 7), ("weekly", 4), ("monthly", 6))
PRUNE_DAY = 7
# A prune missed on its day (the night failed, or another office was pulling the store) is not a week's wait: any
# night after PRUNE_OVERDUE since the last one prunes; past PRUNE_LATE the result says so (DGO-1517, the reader).
PRUNE_OVERDUE = 8 * 86400
PRUNE_LATE = 14 * 86400
# Offices whose nights all say 03:00 do not all reach one store at 03:00: each target starts at its slot plus a
# spread of up to NIGHTLY_SPREAD seconds, the same every night for one office and target (DGO-1517, «+ פיזור»)
NIGHTLY_SPREAD = int(os.environ.get("DATA_NIGHTLY_SPREAD") or 3600)
#: the words of DGO_BACKUPS that turn the office's own backups on; any other, or none, is off (DGO-4083)
BACKUPS_ON_WORDS = ("on", "1", "true", "yes")


def backups_on() -> bool:
    """Does this office back up by itself? DGO_BACKUPS (its .env, handed in by the compose file), read at each call:
    on only when it says so. Off is the product's default (the owner, msg 7485: a new office makes no backup nobody
    asked for) — scripts/pre-update-backup.py reads the same line for the copy before an update."""
    return (os.environ.get("DGO_BACKUPS") or "").strip().lower() in BACKUPS_ON_WORDS
# What restic may send, in KiB/s (`--limit-upload`), for a target that names no `limit_upload_kib` of its own
# (restic_store.check_target: a whole number, LIMIT_UPLOAD_MIN_KIB to _MAX_KIB). Uncapped, a backup runs at the path's
# full rate through the same uplink that serves the office's public door: on 2026-11-28 (13:58–14:09 IST) vps1's
# first copy to the HP's store took vps1's public sites and its SSH down for about six minutes while its load stayed
# at 1.6. 4096 KiB/s is about 34 Mbit/s, a third of the 100 Mbit/s port a small server commonly has, so its sites and
# SSH keep the rest; at it vps1's first copy (about 11 GB read in place) takes under an hour, a night's changes a
# minute or two, and RUN_TIMEOUT's 24 h carries about 330 GiB. A target on a wider path says more; one on a narrower
# path (the path's own rate, measured) says less.
LIMIT_UPLOAD_KIB = 4096
# The helper's share of the host's CPU (`--cpus`, `cpu_share`): CPU_SHARE of the cores the ENGINE counts on its host
# (`host_cores`, `docker info`'s NCPU), never under CPU_SHARE_MIN nor over CPU_SHARE_MAX; a target may name its own
# (`cpus`, restic_store.CPUS_MIN to _MAX). It was 1 on every host until 2026-11-28: on vps1 (2 cores, 5–24 % IO wait
# and 9–16 % steal at rest) that is half the machine, and the backup that took vps1's public door and its SSH down for
# six minutes sent only about 2 MiB/s, so the upload was not all of it. A quarter leaves a 2-core server 1.5 cores for
# its sites and SSH; from 4 cores up the helper keeps the one core it always had. The count is the engine's, the host
# the helper runs on: os.cpu_count() in this container is not that (a cpuset narrows it; an engine in a VM counts
# the VM's). restic 0.18.0 is built with Go 1.24, whose runtime sizes GOMAXPROCS by the host's cores and not by the
# container's quota, so it would run that many threads into a share smaller than one core and be throttled in bursts:
# the helper is given GOMAXPROCS of its share rounded up (`gomaxprocs`), at least 1.
CPU_SHARE = 0.25
CPU_SHARE_MIN = 0.25
CPU_SHARE_MAX = 1.0


def retention(spec: dict, weekday: int, pruned: float | None = None, now: float | None = None) -> str:
    """What the night's helper does after the backup: `none` (keeps every snapshot), `forget` or `prune` — prune on
    PRUNE_DAY, or on any night once the last prune (`pruned`, a unix time; None when none is recorded) is
    PRUNE_OVERDUE old. Whether another office is pulling the store is `run`'s to decide, for the helper's whole
    run (restic_store.Runs.begin_delete): then nothing is deleted at all."""
    if "remote" in spec or spec.get("mirror") or spec.get("append_only", True) is not False:
        return "none"
    if weekday == PRUNE_DAY:
        return "prune"
    if pruned is not None and (time.time() if now is None else now) - pruned >= PRUNE_OVERDUE:
        return "prune"
    return "forget"


def _when(value) -> float | None:
    """An ISO time a result kept (`pruned`) as a unix time, or None when there is none or it does not read."""
    try:
        return datetime.datetime.fromisoformat(str(value)).timestamp() if value else None
    except (TypeError, ValueError):
        return None


def spread(office: str, target: str) -> int:
    """Seconds after its slot a target's night starts: from the office and the target, so the same every night."""
    if NIGHTLY_SPREAD <= 0:
        return 0
    digest = hashlib.sha256(f"{office}\0{target}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % min(NIGHTLY_SPREAD, 23 * 3600)


class Refused(Exception):
    """Nothing was started, and the sentence says why."""


class Failed(Exception):
    """The run started and did not finish; the sentence says where."""


# ── the vault ───────────────────────────────────────────────────────────────────────────────────
def _vault(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """(status, json) from this office's vault; (0, {...}) when it did not answer at all."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(VAULT + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except (urllib.error.URLError, OSError) as e:
        return 0, {"error": str(e)}
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {}


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def read_key(office: str) -> str:
    """backup_key-<office> as the vault holds it now; '' when it holds none."""
    iid = f"backup_key-{office}"
    st, js = _vault("GET", f"/api/instances/{iid}/secret")
    if st not in (200, 404):
        # the vault did not answer: that is not «the key is gone», and nothing may be made on it
        raise Failed(f"the vault did not answer ({st or 'no answer'}): {iid} was not read, and none is made")
    return ((js.get("secret") or {}).get("key") or "") if st == 200 else ""


def office_key(office: str, repo_exists: bool) -> tuple[str, str]:
    """(key, fingerprint) of backup_key-<office>, made in the vault once and only for a new repository."""
    iid = f"backup_key-{office}"
    key = read_key(office)
    if key:
        return key, fingerprint(key)
    if repo_exists:
        raise Failed(f"{iid} is not in this office's vault, but the repository exists and only that key opens "
                     "it: put it back from the vault's own backup. No new key is made.")
    st, js = _vault("POST", "/api/instances", {
        "id": iid, "protocol": "backup_key", "label": f"Backup key · {office}",
        "account_hint": "opens this office's restic backups; a restore needs it",
        "secret": {"key": secrets.token_urlsafe(32)}})
    if st not in (200, 409):                       # 409: made a moment ago by another run; read it back
        raise Failed(f"the vault did not keep {iid} ({st or 'no answer'})")
    key = read_key(office)                         # what is stored is what encrypts
    if not key:
        raise Failed(f"{iid} was not read back from the vault")
    return key, fingerprint(key)


# ── the helper ──────────────────────────────────────────────────────────────────────────────────
# $1 office, $2 run id, $3 the check's subset, $4 the retention (none | forget | prune, `retention`), $5 the keep
# policy's flags (split on purpose: `--keep-daily 7 …`), $6 the backup's upload cap in KiB/s (`--limit-upload`: the
# target's limit_upload_kib or LIMIT_UPLOAD_KIB; read first, so a helper given none stops before restic is called,
# never a run at the path's full rate). Line 1 of stdin is the repository address (with the run's
# token), line 2 the key, line 3 the in-place stores' excludes (split on purpose: `--exclude=/backup/files/paths/…`,
# from `in_place`, which admits no space or pattern character; no line 3 is none). Each step prints one JSON line of
# its own; restic's own lines pass. The backup is always of /backup/office AND /backup/files (made empty when nothing is in place), so
# every night of one office has the same paths, and `forget --group-by host,paths` keeps them one group. The forget
# runs before the check, so the night's check reads the repository a prune left; a forget that failed fails the run
# (exit 21) even when the check passed, or a store that stopped forgetting would fill up unseen. The backup reads one
# file at a time (`--read-concurrency 1`; restic's default is 2), so the night's read of every store in place is one
# stream on the host's disk beside its apps, not two (2026-11-28, vps1: see CPU_SHARE).
HELPER = r"""set -eu
limit=$6
IFS= read -r RESTIC_REPOSITORY
IFS= read -r k
IFS= read -r x || x=
umask 077
printf %s "$k" > /run/k/key
k=
export RESTIC_REPOSITORY RESTIC_PASSWORD_FILE=/run/k/key
rc=0
# --no-lock: opening only reads the config, and a lock taken here is refused by the very stale exclusive lock the
# `unlock` below exists to clear — one check cut off by a crash (12-07 12:04 UTC) failed every night after it
restic --no-cache --no-lock cat config >/dev/null 2>/run/k/err || rc=$?
if [ "$rc" -eq 10 ]; then
  restic --no-cache -q init >/dev/null
  echo '{"step":"init","ok":true}'
elif [ "$rc" -ne 0 ]; then
  echo "{\"step\":\"open\",\"ok\":false,\"rc\":$rc}"
  head -c 400 /run/k/err >&2
  exit 20
fi
# the locks a run cut short left (a timeout, a restart that dropped its token): stale ones only, so
# a live run elsewhere keeps its own; without this every later check fails on them
restic --no-cache -q unlock
echo '{"step":"unlock","ok":true}'
mkdir -p /backup/files
# the backup and the forget walk the parent's trees: they use the cache (--cache-dir=/cache, cache_volume(); a flag, so
# the helper's one environment variable stays GOMAXPROCS, and ONE word, so the subcommand stays the first word that is
# not a flag); the check keeps --no-cache, as it makes a fresh one anyway
restic -q --cache-dir=/cache backup --limit-upload "$limit" --read-concurrency 1 /backup/office /backup/files --host "$1" --tag "office=$1" --tag "run=$2" --json $x
frc=0
case "$4" in
  forget|prune)
    p=
    [ "$4" = prune ] && p=--prune
    # this office's snapshots only, grouped by host and path: never by tags, which carry each run's own id
    restic -q --cache-dir=/cache forget --host "$1" --group-by host,paths $5 $p >/run/k/err 2>&1 || frc=$?
    if [ "$frc" -ne 0 ]; then head -c 400 /run/k/err >&2; fi
    echo "{\"step\":\"forget\",\"ok\":$([ "$frc" -eq 0 ] && echo true || echo false),\"prune\":$([ -n "$p" ] && echo true || echo false)}"
    ;;
esac
rc=0
restic --no-cache -q check --read-data-subset "$3" >/run/k/err 2>&1 || rc=$?
if [ "$rc" -ne 0 ]; then head -c 400 /run/k/err >&2; fi
echo "{\"step\":\"check\",\"ok\":$([ "$rc" -eq 0 ] && echo true || echo false),\"subset\":\"$3\"}"
if [ "$rc" -eq 0 ] && [ "$frc" -ne 0 ]; then exit 21; fi
exit "$rc"
"""


def keep_flags() -> str:
    """restic forget's policy flags for KEEP: `--keep-daily 7 --keep-weekly 4 --keep-monthly 6`."""
    return " ".join(f"--keep-{unit} {int(n)}" for unit, n in KEEP)


_NCPU = re.compile(r"[1-9][0-9]{0,4}")


def host_cores() -> int | None:
    """How many cores the engine counts on the host it runs containers on (`docker info`'s NCPU): the machine the helper
    shares. None when the engine does not say — no answer, or not a whole number of at least 1."""
    try:
        p = subprocess.run(["docker", "info", "--format", "{{.NCPU}}"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    out = (p.stdout or "").strip()
    return int(out) if p.returncode == 0 and _NCPU.fullmatch(out) else None


def cpu_share(cores: int | None) -> float:
    """The helper's `--cpus` on a host of `cores` (CPU_SHARE): 0.25 CPU on 1 core, 0.5 on 2, 1 from 4 cores up. A host
    whose cores are unknown gets CPU_SHARE_MIN: a slower night, never a heavier one."""
    if not cores:
        return CPU_SHARE_MIN
    return min(CPU_SHARE_MAX, max(CPU_SHARE_MIN, cores * CPU_SHARE))


def gomaxprocs(cpus: float) -> int:
    """How many threads Go may run restic's code on within a share of `cpus`: the share rounded up, at least 1."""
    return max(1, math.ceil(cpus))


def helper_argv(name: str, staging: pathlib.Path, office: str, run_id: str, subset: str,
                keep: str = "none", mounts: list[str] = (), limit_kib: int = LIMIT_UPLOAD_KIB,
                cpus: float = CPU_SHARE_MIN) -> list[str]:
    """The helper's command line. It carries no secret: those go on stdin (see HELPER). `mounts` are `in_place`'s: each
    in-place store read-only at its fixed place under /backup/files (its excludes go on stdin's line 3). `limit_kib` is
    the backup's upload cap ($6): a whole number of KiB/s, as restic_store.check_target admits one. `cpus` is the
    helper's CPU share (`cpu_share`, or a target's `cpus`), with GOMAXPROCS to match: its one environment variable."""
    if keep not in ("none", "forget", "prune"):
        raise ValueError(f"retention {keep!r}")
    if not (type(limit_kib) is int and STORE.LIMIT_UPLOAD_MIN_KIB <= limit_kib <= STORE.LIMIT_UPLOAD_MAX_KIB):
        raise ValueError(f"upload cap {limit_kib!r}: a whole number of KiB/s, "
                         f"{STORE.LIMIT_UPLOAD_MIN_KIB} to {STORE.LIMIT_UPLOAD_MAX_KIB}")
    if not STORE.cpus_ok(cpus):
        raise ValueError(f"CPU share {cpus!r}: a number of CPUs, {STORE.CPUS_MIN:g} to {STORE.CPUS_MAX:g}")
    # NO IO WEIGHT, on purpose: `--blkio-weight` (cgroup io.weight) and ionice are weights for the BFQ scheduler (or
    # the iocost controller), and vps1's disk — a QEMU disk under mq-deadline, as virtual disks mostly are, or under
    # none — ignores them: a weight here would read as a restraint where there is none. A hard cap (cgroup v2 io.max,
    # docker's --device-read-bps) has to name the block device the data lies on, which is the host's and not one for
    # every store read in place; it is not done here. The helper's IO is held by its CPU share, GOMAXPROCS, the
    # backup's one file at a time (HELPER) and the upload cap.
    return ["docker", "run", "--rm", "-i", "--init", "--name", name, "--network", NETWORK,
            "--cpus", f"{cpus:g}", "-e", f"GOMAXPROCS={gomaxprocs(cpus)}",
            "--memory", "1g", "--pids-limit", "256", "--log-driver", "none",
            "--tmpfs", "/run/k:size=1m,mode=0700",
            "-v", f"{cache_volume()}:/cache",
            "-v", f"{staging}:/backup/office:ro", *mounts,
            "--entrypoint", "/bin/sh", RESTIC_IMAGE, "-c", HELPER, "restic-run", office, run_id, subset,
            keep, keep_flags(), str(limit_kib)]


# what `in_place` admits: a docker volume's name; one part of a checkout path (never `.` or `..`: checked apart); a
# host path for `--mount` (absolute; no comma, quote or control character, which its CSV parser would read)
_VOLUME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")
_PART = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.-]{0,127}")
_HOST = re.compile(r"/[^,\"\x00-\x1f]{0,4000}")


def _relpath_ok(path: str) -> bool:
    return bool(path) and all(_PART.fullmatch(p) and p not in (".", "..") for p in path.split("/"))


def in_place(staging: pathlib.Path) -> tuple[list[str], list[str]]:
    """The stores the export left where they lie (deployment-archive.py FILES IN PLACE), read from its manifest: the
    helper's docker arguments — each mounted READ-ONLY at its fixed place, /backup/files/volumes/<volume> or
    /backup/files/paths/<checkout path> — and restic's excludes (what the archiver's tar of that folder would have left
    out: a store inside it that its own hook dumps). Fixed places, so one office's nights stay one snapshot group.
    An entry this run cannot mount as it says is the run's end, never a snapshot without it."""
    p = staging / "manifest.json"
    if not p.exists():
        return [], []
    try:
        man = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Failed(f"the export's manifest did not read ({type(e).__name__}), so what it left in place is not "
                     "known: nothing was sent") from e
    arts = man.get("artifacts") if isinstance(man, dict) else None
    if not isinstance(arts, dict):
        return [], []
    mounts: list[str] = []
    excludes: list[str] = []
    for rel, e in sorted(arts.items()):
        if not isinstance(e, dict) or e.get("kind") != "in-place":
            continue
        of, source, place = e.get("of"), str(e.get("source") or ""), str(e.get("place") or "")
        ok = False
        if of in ("volume", "volume-dormant"):
            name = rel[len("volumes/"):-len(".in-place")] if rel.startswith("volumes/") and rel.endswith(".in-place") \
                else ""
            ok = bool(_PART.fullmatch(name) and name not in (".", "..") and place == f"files/volumes/{name}"
                      and _VOLUME.fullmatch(source))
            if ok:
                mounts += ["-v", f"{source}:/backup/{place}:ro"]
        elif of == "bind":
            path = str(e.get("note") or "").split("  ")[0]
            ex = e.get("exclude") or []
            ok = bool(_relpath_ok(path) and rel == "binds/" + path.replace("/", "__") + ".in-place"
                      and place == f"files/paths/{path}"
                      and _HOST.fullmatch(source) and ".." not in source.split("/") and source.endswith("/" + path)
                      and isinstance(ex, list) and all(isinstance(x, str) and _relpath_ok(x) for x in ex))
            if ok:
                # --mount, not -v: a source that is not there fails the helper, where -v would make it, empty, on the host
                mounts += ["--mount", f"type=bind,source={source},target=/backup/{place},readonly"]
                excludes += [f"--exclude=/backup/{place}/{x}" for x in ex]
        if not ok:
            raise Failed(f"the export left {rel} in place, and not as this run can mount it ({of!r}, "
                         f"{source[:120]!r} at {place[:120]!r}): nothing was sent")
    return mounts, excludes


def staged_bytes(staging: pathlib.Path) -> int:
    """What the export staged, in bytes (what the next run must find room for): the files under `staging`."""
    n = 0
    for cur, _dirs, names in os.walk(staging):
        for f in names:
            try:
                n += os.lstat(os.path.join(cur, f)).st_size
            except OSError:
                continue
    return n


def _parse(stdout: str) -> dict:
    out = {"steps": []}
    for line in stdout.splitlines():
        try:
            js = json.loads(line)
        except ValueError:
            continue
        if not isinstance(js, dict):
            continue
        if js.get("message_type") == "summary":
            out["snapshot"] = js.get("snapshot_id")
            out["files"] = js.get("total_files_processed")
            out["bytes"] = js.get("total_bytes_processed")
            out["added"] = js.get("data_added")
        elif js.get("step"):
            out["steps"].append(js)
    return out


# ── the herd store on another office ────────────────────────────────────────────────────────────
class Bounded:
    """One HTTP exchange with another office that ends by `deadline` (time.monotonic()), whatever the other side
    does: a timer shuts the socket at the deadline, so neither a trickled answer nor trickled HEADERS hold this
    office's one run (the mirror's second reader). Never follows a redirect (http.client does not), so a 3xx never
    carries a proof or a run's token to an address the other office names. Use as a context manager; `.resp` is the
    answer, `.read(limit)` its whole body — refused when longer than `limit`, or shorter than its Content-Length, or
    of no known length (a body cut short is never taken for a short one)."""

    def __init__(self, url: str, method: str = "GET", headers: dict | None = None, body: bytes | None = None,
                 deadline: float | None = None, read_timeout: float = 60.0):
        self.deadline = deadline if deadline is not None else time.monotonic() + 120
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise OSError(f"not an http(s) address: {url[:120]}")
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("the deadline passed before the request")
        conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        self.conn = conn_cls(u.hostname, u.port, timeout=min(read_timeout, left))
        self.sock = None
        self.timer = threading.Timer(left, self._shut)
        self.timer.daemon = True
        self.timer.start()
        try:
            self.conn.connect()
            # held HERE: an answer that says `Connection: close` (or is HTTP/1.0) makes getresponse() drop the
            # connection's own reference, and a timer that looked there found nothing to shut while a chunk-size
            # line trickled in for days (the mirror's third reader)
            self.sock = self.conn.sock
            self.conn.request(method, (u.path or "/") + (f"?{u.query}" if u.query else ""), body=body,
                              headers=dict(headers or {}))
            self.resp = self.conn.getresponse()
        except BaseException:
            self.close()
            raise

    def _shut(self):
        for sock in (self.sock, getattr(self.conn, "sock", None)):
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def late(self) -> bool:
        return time.monotonic() >= self.deadline

    def read(self, limit: int) -> bytes:
        declared = self.resp.getheader("Content-Length")
        chunked = (self.resp.getheader("Transfer-Encoding") or "").lower() == "chunked"
        if declared is None and not chunked:
            raise ValueError("an answer of no known length is not believed (no Content-Length, not chunked)")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            raise ValueError(f"an answer of {declared} bytes is longer than {limit}")
        buf, n = [], 0
        while True:
            if self.late():
                raise TimeoutError("the answer ran past its deadline")
            chunk = self.resp.read1(1 << 16)
            if not chunk:
                break
            n += len(chunk)
            if n > limit:
                raise ValueError(f"the answer is longer than {limit} bytes")
            buf.append(chunk)
        if self.late():
            raise TimeoutError("the answer ran past its deadline")
        if declared is not None and n != int(declared):
            raise ValueError(f"the answer was cut short: {n} of the {declared} bytes it declared")
        return b"".join(buf)

    def close(self):
        self.timer.cancel()
        try:
            self.conn.close()
        except Exception:                                 # noqa: BLE001 — closing never raises
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


#: what a dropped, refused, cut or stalled exchange raises (TimeoutError and ValueError included)
EXCHANGE_BROKEN = (OSError, http.client.HTTPException, ValueError, RecursionError)


class Remote:
    """A store another office keeps, asked through its link door (restic_store.py, /api/repo-runs)."""

    def __init__(self, spec: dict, office: str):
        self.base, self.target, self.link, self.office = spec["remote"], spec["target"], spec["link"], office

    DEADLINE = 120.0                                      # one call, headers and body, whatever the other side does

    def _call(self, method: str, headers: dict) -> tuple[int, dict]:
        url = f"{self.base}/api/repo-runs" + (f"?target={self.target}" if method == "POST" else "")
        try:
            # never a redirect, and a deadline on the whole exchange: the office at the other end may be a client's
            # (a mirror's pull, DGO-1523) — a 3xx would carry the proof or the run's token to any address it names,
            # inside this office's network, and a stalled answer would hold this office's one run
            with Bounded(url, method, headers, b"" if method == "POST" else None,
                         deadline=time.monotonic() + self.DEADLINE) as x:
                status, raw = x.resp.status, x.read(1 << 16)
        except EXCHANGE_BROKEN as e:
            # a refused, dropped, cut or stalled exchange (IncompleteRead, BadStatusLine, the deadline)
            raise Refused(f"the herd store on {self.link} did not answer at {self.base}: "
                          f"{type(e).__name__}: {e}") from e
        try:
            js = json.loads(raw or b"{}")
        except (ValueError, RecursionError):
            return status, {}
        return status, js if isinstance(js, dict) else {}

    def open(self) -> dict:
        """{user, token, exists} of a run the store opened for this office. Refused when it did not."""
        try:
            secret = LINK.link_secret(self.link)
        except LINK.Unavailable as e:
            raise Refused(f"this office's vault did not answer, so the link with {self.link} was not read: {e}") from e
        if not secret:
            raise Refused(f"no link with {self.link} in this office's vault: its herd store is reached only over it")
        st, js = self._call("POST", {LINK.HEADER: LINK.make(self.office, self.target, secret)})
        if st == 401:
            raise Refused(f"the herd store on {self.link} did not admit {self.office} to {self.target} "
                          f"(its own log says why)")
        if st != 200 or not (isinstance(js.get("user"), str) and re.fullmatch(r"run-[0-9a-f]{16}", js["user"])
                             and isinstance(js.get("token"), str) and re.fullmatch(r"[A-Za-z0-9_-]{20,100}", js["token"])
                             and isinstance(js.get("exists"), bool)):
            # its own sentence goes on (a 503 «forgetting/pruning that store now», DGO-1517): every hop keeps it
            said = js.get("detail") if isinstance(js, dict) else None
            raise Refused(f"the herd store on {self.link} answered {st} for {self.target}, not a run"
                          + (f": {str(said)[:200]}" if said else ""))
        return js

    def close(self, run: dict) -> None:
        """Best effort, never raising: a run left open closes itself when idle (restic_store.RUN_IDLE),
        and nothing that goes wrong here may keep this office's one run from being released."""
        auth = base64.b64encode(f"{run['user']}:{run['token']}".encode()).decode()
        try:
            self._call("DELETE", {"Authorization": f"Basic {auth}"})
        except Exception:                                   # noqa: BLE001 — see the docstring
            pass

    def repository(self, run: dict) -> str:
        u = urllib.parse.urlsplit(self.base)
        return f"rest:{u.scheme}://{run['user']}:{run['token']}@{u.netloc}/repo/{self.target}/"


def due(slot: str, last_start: float | None, now: datetime.datetime, offset: int = 0,
        seen: float | None = None) -> bool:
    """Is a nightly run at `slot` (HH:MM, UTC) plus `offset` seconds (`spread`) due at `now`, its last start at
    `last_start`? Once that night's start time has passed and nothing started since its bare slot (a start at or after
    the slot — a run by hand, or last night's under the rule before the spread — is that night's: the first night
    after this deploy is not an extra daytime run, the reader).

    A target never run is due once a start time has passed since this service first saw it scheduled (`seen`, a unix
    time: `first_seen`), and never at once; with no `seen` it is not due. Its first copy is the whole office, the
    largest upload it will ever make, so it goes at the quiet hour its slot names, not the moment the target is
    written. It was due at once until 2026-11-28 («a nightly backup that waits a day for its first copy is a day
    without one»): vps1's target, written at 01:13:59Z for a 01:30 slot, started by itself that second, before
    anyone had sized it (its export would have filled vps1's disk), and that day's first copy to the HP's store, at
    13:58 IST, took vps1's public door down for six minutes (LIMIT_UPLOAD_KIB). A wait of a day at most is the price.
    A night the service was down is caught up when it is back, as every night is. A run by hand (POST /api/backup)
    is not asked: it starts when it is asked, and the nights after it go by its start."""
    hh, mm = (int(x) for x in slot.split(":"))
    now = now.astimezone(datetime.timezone.utc)
    today = now.replace(hour=hh, minute=mm, second=0, microsecond=0) + datetime.timedelta(seconds=offset)
    if today - datetime.timedelta(days=1) > now:          # an offset that carried tonight's slot past midnight
        today -= datetime.timedelta(days=1)
    latest = today if now >= today else today - datetime.timedelta(days=1)
    if last_start is None:
        return seen is not None and seen < latest.timestamp()
    return last_start < latest.timestamp() - offset


# ── the run ─────────────────────────────────────────────────────────────────────────────────────
def archiver_export(repo: pathlib.Path):
    """The default export: the archiver, the same program /api/export runs, into `staging`. Stopped past its deadline
    (EXPORT_TIMEOUT) and at the floor: free space on staging's disk, read every FLOOR_EVERY seconds while it runs,
    under MIN_FREE — the room asked for at the start is the last export's size or a first one's estimate, and either
    may be short (vps1's first night, 2026-11-28: 9.7 GB free went to 4.5 GB before a hand stopped it). A stop kills
    the archiver's whole process group, so a hook it ran starts no tar after it; the tars already running are the
    daemon's, and `run` stops them (stop_mounted)."""
    def export(staging: pathlib.Path, log) -> None:
        # --files-in-place: the dumps staged, every volume and folder left where it lies for the helper (`in_place`)
        argv = ["python3", str(repo / "scripts" / "deployment-archive.py"), "export", "--mode", "full",
                "--files-in-place", "--out", str(staging)]
        p = subprocess.Popen(argv, cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             start_new_session=True)
        assert p.stdout is not None

        def stop():
            try:
                os.killpg(p.pid, signal.SIGKILL)      # the archiver and every child of it: a hook goes on otherwise
            except OSError:
                p.kill()

        # a hung tar or pg_dump would hold the one run forever: past its deadline it is killed
        late, ended, low = threading.Event(), threading.Event(), {}
        watchdog = threading.Timer(EXPORT_TIMEOUT, lambda: (late.set(), stop()))
        watchdog.start()

        def floor():
            while not ended.wait(FLOOR_EVERY):
                try:
                    free = shutil.disk_usage(staging).free
                except OSError:
                    continue
                if free < MIN_FREE and p.poll() is None:
                    low["free"] = free
                    stop()
                    return
        watch = threading.Thread(target=floor, daemon=True)
        watch.start()
        try:
            for line in p.stdout:
                log(line.rstrip())
            rc = p.wait()
        finally:
            watchdog.cancel()
            ended.set()
            watch.join(timeout=30)
        if low:
            raise Failed(f"the export stopped at the floor: {low['free'] / 1e9:.1f} GB free on the archive root, "
                         f"under the {MIN_FREE / 1e9:.1f} GB kept to spare; nothing was sent")
        if late.is_set():
            raise Failed(f"the export ran past {EXPORT_TIMEOUT / 3600:.0f} h and was stopped; nothing was sent")
        if rc != 0:
            raise Failed(f"the export stopped (exit {rc}); nothing was sent")
    return export


def host_drive_free(fetch=None) -> int | None:
    """Free bytes on the Windows drive that holds this WSL guest's disk, as the machine app measures it; None off WSL,
    or when the machine app does not answer — then the archive root's own check is all there is, as before."""
    try:
        if fetch is None:
            with urllib.request.urlopen(MACHINE + "/api/storage", timeout=15) as r:
                doc = json.loads(r.read().decode("utf-8"))
        else:
            doc = fetch()
        win = (doc or {}).get("windows") if isinstance(doc, dict) else None
        return int(win["free"]) if isinstance(win, dict) and win.get("free") is not None else None
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return None


def estimate(log) -> int | None:
    """What a first export will stage, in bytes, asked before anything is made. It stages the hooks' dumps (and the
    secrets and declarations, a few KB): FILES IN PLACE leaves every volume and folder where it lies for restic, and
    the caches out — vps1's 7.4 GB of recordings, 3.6 GB of n8n's binary data and 3.4 GB asr cache take no room here
    (C14, 2026-11-28: 9.7 GB free; the export staged as tarballs was about 15 GB). So it is the office's live
    databases, each at its own size as the inventory reads it (inventory.py live_databases, pg_database_size, the
    module behind /api/inventory): a hook's pg_dump -Fc of one is smaller than it. A hook that also copies files
    (Examplex's SQLite and its files) is not sized: the floor guards that. None, and said, when no database could be
    sized: then the floor guards the export alone."""
    try:
        import inventory as INV
        found = INV.live_databases(INV.project_name())
    except Exception as e:                                          # noqa: BLE001 — said, and the floor guards
        log(f"no estimate of this first export ({type(e).__name__}: {str(e)[:200]}): the floor guards it alone")
        return None
    dbs = [(c.get("container"), d.get("bytes")) for c in found for d in c.get("databases") or []]
    sized = [(c, b) for c, b in dbs if b is not None]
    unread = [str(c.get("container")) for c in found if c.get("error")]
    if not sized:
        log("no estimate of this first export (no database was sized"
            + (f"; not read: {', '.join(unread[:5])}" if unread else "") + "): the floor guards it alone")
        return None
    total = sum(b for _c, b in sized)
    log(f"this first export is estimated at {total / 1e9:.1f} GB: the dumps of {len(sized)} database(s) in "
        f"{len({c for c, _b in sized})} instance(s), at their databases' size; its volumes and folders are read in "
        "place and its caches left out"
        + (f"; {len(dbs) - len(sized)} database(s) of no known size" if len(sized) < len(dbs) else "")
        + (f"; not read: {', '.join(unread[:5])}" if unread else ""))
    return total


def mounted(root: pathlib.Path) -> list[tuple[str, str, str]]:
    """[(id, name, source)] of every running container with a bind mount whose source lies under `root`: the
    throwaway tars of the archiver and of the apps' hooks (`docker run --rm … -v <staging>/…:/out alpine tar czf …`),
    and the helper of a run cut short. Asked of the daemon, which runs them: they are no child of this process, and
    outlive it. The archive root has the same path inside this service and on the host (its compose file)."""
    ps = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True, timeout=60)
    if ps.returncode != 0:
        raise OSError(f"docker ps exited {ps.returncode}: {ps.stderr.strip()[-200:]}")
    ids = ps.stdout.split()
    if not ids:
        return []
    # one that ended between the two calls makes inspect exit 1, and it still prints the others
    got = subprocess.run(["docker", "inspect", *ids], capture_output=True, text=True, timeout=120)
    tops = {pathlib.PurePosixPath(str(root)), pathlib.PurePosixPath(os.path.realpath(root))}
    out = []
    for c in json.loads(got.stdout or "[]"):
        for m in c.get("Mounts") or []:
            src = pathlib.PurePosixPath(str(m.get("Source") or "/"))
            if m.get("Type") == "bind" and any(src == top or top in src.parents for top in tops):
                out.append((str(c.get("Id")), str(c.get("Name") or "").lstrip("/"), str(src)))
                break
    return out


def stop_mounted(root: pathlib.Path, log) -> list[str]:
    """Stop every container `mounted` finds under `root` (docker rm -f: what it writes is removed with staging, and
    nothing of it is kept), each one said; the names stopped. Never raises: a listing that failed is said, and the
    run goes on as it would have."""
    try:
        found = mounted(root)
    except Exception as e:                                          # noqa: BLE001 — said, never the run's end
        log(f"the containers writing under {root} were not listed ({type(e).__name__}: {str(e)[:200]}): "
            "a tar an export started may still be writing there")
        return []
    stopped = []
    for cid, name, source in found:
        try:
            r = subprocess.run(["docker", "rm", "-f", cid], capture_output=True, text=True, timeout=60)
            ok, why = r.returncode == 0, r.stderr.strip()[-200:]
        except Exception as e:                                      # noqa: BLE001 — said
            ok, why = False, f"{type(e).__name__}: {e}"
        if ok:
            stopped.append(name or cid)
            log(f"stopped {name or cid[:12]}: it was writing into {source}")
        else:
            log(f"{name or cid[:12]} writes into {source} and was NOT stopped: {why}")
    return stopped


def left_out(staging: pathlib.Path) -> dict:
    """What the export named and did not carry, from its manifest (DGO-1510): every volume on the engine that no
    installed app declares — this project's and the others' — with its size, and the anonymous ones counted. The
    run's result carries it, so the run's report names them as its manifest does. A listing that failed, or a manifest
    that says nothing of it, is UNKNOWN, never «nothing left out»; and a report never stops the backup."""
    def unknown(why: str) -> dict:
        return {"volumes": None, "anonymous": None, "error": why}
    try:
        man = json.loads((staging / "manifest.json").read_text(encoding="utf-8"))
        if man.get("undeclared_volumes_error"):
            return unknown(str(man["undeclared_volumes_error"])[:300])
        if not isinstance(man.get("undeclared_volumes"), list):
            return unknown("the export's manifest does not say which volumes no app declares")
        return {"volumes": [{k: v.get(k) for k in ("name", "project", "size")} for v in man["undeclared_volumes"]],
                "anonymous": int(man.get("anonymous_volumes") or 0)}
    except Exception as e:                                          # noqa: BLE001 — a report, never the run's end
        return unknown(f"the export's manifest did not read: {type(e).__name__}")


def run(target: str, office: str, archive_root: pathlib.Path, state_dir: pathlib.Path, export, log,
        weekday: int | None = None) -> dict:
    """One backup of `office` to `target`. Returns the result (also kept in state_dir); raises Refused
    when nothing was started and Failed when the run stopped. Never two at once in one process."""
    if not _OFFICE.fullmatch(office or ""):
        raise Refused(f"office id {office!r} is not a name a key or a restic host can carry")
    if not _ONE.acquire(blocking=False):
        raise Refused("a backup run is already going in this service")
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
    staging = archive_root / ".restic-staging" / run_id
    close = None                                      # how the helper's run is closed, once one is open
    held = False                                      # the target marked against a pull (Runs.begin_delete)
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        try:
            spec = STORE.targets().get(target)
        except ValueError as e:
            raise Refused(str(e)) from e
        if spec is None:
            raise Refused(f"no backup target {target!r} is declared")
        if spec.get("link") and "remote" not in spec:
            # the store this office keeps FOR another one: its first repository must be that office's,
            # made with that office's key — a run from here would make it with this office's key
            raise Refused(f"{target} is kept here for {spec['link']}: only {spec['link']} backs up into it")
        began = _started(state_dir, target)
        if began is not None and datetime.datetime.now(datetime.timezone.utc).timestamp() - began < MIN_INTERVAL:
            raise Refused(f"a run to {target} started less than {MIN_INTERVAL / 60:.0f} min ago")
        if spec.get("mirror"):
            # a client office's repository, kept here (DGO-1523): filled by its pull alone, never by an export of
            # this office; the night counts as started once the client admitted the pull (a refusal retries)
            import mirror as MIRROR
            try:
                result = MIRROR.pull(target, spec, LINK_OFFICE or office, log,
                                     began=lambda: _mark_started(state_dir, target))
            except MIRROR.Refused as e:
                raise Refused(str(e)) from e
            except MIRROR.Failed as e:
                raise Failed(str(e)) from e
            _keep(state_dir, target, result)
            return result
        # what a run cut short left here (a process that died mid-run never reached its finally):
        # only this process runs backups, and it holds the one run now, so nothing here is alive —
        # but its tars run in the daemon's containers, which outlive it (a restart, a kill), and go
        # first: removed under them, staging would go on filling the disk where nobody sees it
        root = archive_root / ".restic-staging"
        stop_mounted(root, log)
        for old in root.glob("*"):
            shutil.rmtree(old, ignore_errors=True)
        archive_root.mkdir(parents=True, exist_ok=True)
        prev = last(state_dir, target) or {}
        # what the last run STAGED: restic's bytes now count the files read in place too, which take no room here; a
        # run from before FILES IN PLACE kept no `staged`, and staged everything it sent
        size = int((prev["staged"] if "staged" in prev else prev.get("bytes")) or 0)
        guess = None if size else estimate(log)          # a first run has no last export to go by
        need = MIN_FREE + int(1.2 * (size or guess or 0))
        free = shutil.disk_usage(archive_root).free
        if free < need:
            why = ("the last export and a fifth" if size else
                   f"this first export, estimated at {guess / 1e9:.1f} GB, and a fifth" if guess else
                   "no estimate of this first export")
            raise Refused(f"{free / 1e9:.1f} GB free on the archive root, {need / 1e9:.1f} GB needed "
                          f"({why}, and {MIN_FREE / 1e9:.1f} GB to spare)")
        # …and the drive UNDER it: on WSL the guest's disk is a file on Windows' C:, and the guest's own free space
        # (865 GB on the HP) says nothing of it. 2026-12-11: the night's run added 14.1 GB to a repository on this
        # machine and C: went from 11 GB free to 0 — the next run would have written into a full drive (DGO-2922).
        host_free = host_drive_free()
        # what the repository grows by lands here only when the repository is HERE (a folder, or the drive-local
        # files app); a herd store or Google Drive takes it elsewhere, and only the staging is this disk's (the reader)
        local_repo = "remote" not in spec and (bool(spec.get("path"))
                                               or str(spec.get("connection_id") or "").startswith("drive_local"))
        host_need = need + (int(prev.get("added") or 0) if local_repo else 0)
        if host_free is not None and host_free < host_need:
            raise Refused(f"{host_free / 1e9:.1f} GB free on the Windows drive under this machine's disk, "
                          f"{host_need / 1e9:.1f} GB needed (the export"
                          f"{', what the last run added to its repository here' if local_repo else ''}, and "
                          f"{MIN_FREE / 1e9:.1f} GB to spare) — free the drive first")
        remote = Remote(spec, LINK_OFFICE or office) if "remote" in spec else None
        if remote:
            # asked over the link before anything is made: whether it admits this office, and whether
            # the repository is there (the key rule below depends on it)
            first = remote.open()
            remote.close(first)
            exists = first["exists"]
        else:
            try:
                exists = STORE.repository_exists(spec)
            except Exception as e:                                  # noqa: BLE001 — named in the sentence
                raise Refused(f"the target's files app did not answer, so whether the repository exists is "
                              f"unknown: {str(e)[:200]}") from e
        key, fp = office_key(office, exists)
        where = f"{target} (the herd store on {remote.link})" if remote else target
        limit = spec.get("limit_upload_kib", LIMIT_UPLOAD_KIB)
        log(f"run {run_id}: office {office} → {where} ({'existing' if exists else 'new'} repository, key {fp}; "
            f"upload capped at {limit} KiB/s)")

        _mark_started(state_dir, target)
        staging.mkdir(parents=True)
        try:
            export(staging, log)
        except BaseException:
            # an export stopped (the floor, its deadline) leaves its tars writing for the daemon: they go with it
            stop_mounted(root, log)
            raise
        not_carried = left_out(staging)
        files = in_place(staging)                        # before a token is opened: a manifest it cannot mount sends nothing
        staged = staged_bytes(staging)
        log(f"run {run_id}: {staged / 1e9:.2f} GB staged; {len(files[0]) // 2} store(s) read in place")
        # the helper's CPU: a quarter of the host's cores (cpu_share), or the target's own `cpus` — never more than the
        # host has, which the engine refuses (a night lost to a number)
        cores = host_cores()
        counted = f"{cores} {'core' if cores == 1 else 'cores'}"
        cpus = spec.get("cpus")
        if cpus is None:
            cpus = cpu_share(cores)
            why = (f"a quarter of the host's {counted}, {CPU_SHARE_MIN:g} to {CPU_SHARE_MAX:g}" if cores else
                   "the least: the engine did not say how many cores the host has")
        elif cores and cpus > cores:
            why, cpus = f"the target says {cpus:g}, the host has {counted}", float(cores)
        else:
            why = "the target's own"
        log(f"run {run_id}: restic on {cpus:g} CPU — {why}; GOMAXPROCS {gomaxprocs(cpus)}, one file read at a time")

        if remote:
            try:
                lease = remote.open()
            except Refused as e:
                raise Failed(f"after the export: {e}") from e
            close = lambda: remote.close(lease)          # noqa: E731
            repo = remote.repository(lease)
        else:
            user, token = STORE.RUNS.open(target)
            close = lambda: STORE.RUNS.close(user)       # noqa: E731
            repo = f"rest:http://{user}:{token}@{SELF}/repo/{target}/"
        n = weekday or datetime.date.today().isoweekday()
        pruned = _when(prev.get("pruned"))
        keep = retention(spec, n, pruned)
        # A night that deletes holds the target against a pull for the helper's WHOLE run, taken atomically with
        # "no pull is open" (restic_store.Runs.begin_delete), and lets go only after the run's token is closed (the
        # finally below); a pull already open means nothing is deleted tonight.
        waited = False
        if keep != "none":
            held = STORE.RUNS.begin_delete(target)
            if not held:
                keep, waited = "none", True
                log(f"run {run_id}: another office is pulling {target}: nothing is forgotten or pruned tonight")
        name = f"restic-run-{run_id.lower()}"
        mounts, excludes = files
        argv = helper_argv(name, staging, office, run_id, f"{n}/7", keep, mounts, limit, cpus)
        try:
            p = subprocess.run(argv, input=f"{repo}\n{key}\n{' '.join(excludes)}\n", capture_output=True, text=True,
                               timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired as e:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
            raise Failed(f"restic ran past {RUN_TIMEOUT / 3600:.0f} h and was stopped") from e
        res = _parse(p.stdout)
        for s in res["steps"]:
            log(f"  {s.get('step')}: {'ok' if s.get('ok') else 'FAILED'}")
        if p.returncode != 0 or not res.get("snapshot"):
            raise Failed(f"restic exited {p.returncode}"
                         f"{'' if res.get('snapshot') else ' without a snapshot'}: {p.stderr.strip()[-400:]}")
        if not exists and fingerprint(read_key(office)) != fp:
            # the vault rewrote itself around the new key (a concurrent write it does not lock against):
            # the repository just made opens with a key nobody holds any more
            raise Failed(f"backup_key-{office} in the vault is no longer the key this new repository was made "
                         f"with ({fp}): the repository cannot be trusted to open; it must be made again")
        finished = datetime.datetime.now(datetime.timezone.utc)
        policy = "/".join(str(k) for _, k in KEEP)
        if waited:
            said = f"nothing forgotten tonight: another office was pulling this store ({policy} next night)"
        elif keep == "none":
            said = "every snapshot kept (append-only)"
        else:
            said = f"{policy} forgotten" + (", pruned" if keep == "prune" else "")
        if keep != "prune" and retention(spec, PRUNE_DAY) == "prune" and pruned is not None \
                and finished.timestamp() - pruned >= PRUNE_LATE:
            said += f"; NOT PRUNED since {datetime.datetime.fromtimestamp(pruned, datetime.timezone.utc):%Y-%m-%d}"
        result = {"run": run_id, "target": target, "office": office, "started": started,
                  "finished": finished.isoformat(),
                  "snapshot": res["snapshot"], "files": res.get("files"), "bytes": res.get("bytes"),
                  "staged": staged,
                  "added": res.get("added"), "check": f"{n}/7 ok", "key": f"backup_key-{office}",
                  "key_fingerprint": fp, "image": RESTIC_IMAGE, "retention": said,
                  # the clock of the overdue prune, carried from run to run: the last prune — or, before the first,
                  # the first night this target was kept by the rule, so a target whose prunes are always blocked
                  # is overdue too (the third reader)
                  # (None for a store that keeps everything; a carried value that does not read is a new baseline)
                  "pruned": (None if retention(spec, PRUNE_DAY) != "prune"
                             else finished.isoformat() if keep == "prune" or pruned is None
                             else prev.get("pruned")),
                  "not_carried": not_carried}
        if remote:
            result["store"] = {"office": remote.link, "target": remote.target}
        _keep(state_dir, target, result)
        log(f"run {run_id}: snapshot {res['snapshot'][:8]} · {res.get('files')} files · "
            f"{(res.get('added') or 0) / 1e6:.1f} MB added · check {n}/7 ok")
        if not_carried.get("error"):
            log(f"run {run_id}: which volumes no app declares is UNKNOWN: {not_carried['error']}")
        elif not_carried["volumes"] or not_carried["anonymous"]:
            log(f"run {run_id}: NOT carried — {len(not_carried['volumes'])} volume(s) no app declares, "
                f"{not_carried['anonymous']} anonymous: "
                + ", ".join(f"{v['name']} ({v['size'] or 'size unknown'})" for v in not_carried["volumes"]))
        return result
    finally:
        try:
            if close:
                close()
        finally:
            try:
                if held:          # after the token: no pull opens while a helper with a live token could delete
                    STORE.RUNS.end_delete(target)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
                _ONE.release()


def _started(state_dir: pathlib.Path, target: str) -> float | None:
    try:
        return float((state_dir / f"last-start-{target}").read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def _mark_started(state_dir: pathlib.Path, target: str) -> None:
    """When the last run to `target` began, kept past a restart: the interval holds across one."""
    state_dir.mkdir(parents=True, exist_ok=True)
    f = state_dir / f"last-start-{target}"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(str(datetime.datetime.now(datetime.timezone.utc).timestamp()))
    os.replace(tmp, f)


SEEN_FILE = "first-seen.json"


def _seen_kept(state_dir: pathlib.Path) -> dict:
    """SEEN_FILE as it is, or {} when it does not read (whatever the reason: it is a record, never a reason to stop)."""
    try:
        kept = json.loads((state_dir / SEEN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return kept if isinstance(kept, dict) else {}


def _seen_write(state_dir: pathlib.Path, seen: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / SEEN_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def first_seen(state_dir: pathlib.Path, scheduled, now: float) -> dict[str, float]:
    """{target: when this service first saw it scheduled} for each target of `scheduled` (those with a nightly slot)
    that has never started: `due`'s clock for a first copy, kept in SEEN_FILE past a restart. A target that has
    started, or is gone or no longer scheduled, leaves the file, so one written again later is seen anew and waits for
    its slot again. A file that does not read, or a time in it that is not one (or is later than `now`), is no
    record: that target is seen now — a night's wait, never a start. Raises OSError when the file cannot be written."""
    kept = _seen_kept(state_dir)
    out: dict[str, float] = {}
    for tid in scheduled:
        if _started(state_dir, tid) is not None:
            continue
        v = kept.get(tid)
        ok = type(v) is float and math.isfinite(v) and v <= now        # what this writes is a float, always
        out[tid] = v if ok else float(now)
    if out != kept:
        _seen_write(state_dir, out)
    return out


def seen_anew(state_dir: pathlib.Path, target: str, now: float) -> None:
    """A first copy the schedule started and the run refused (no room, the store not reachable): the target is seen
    again at `now`, so it waits for its next slot. The schedule's hourly retry would otherwise start the whole office's
    first copy at whatever hour the refusal clears — midday, after somebody freed the disk (the second reader). A
    target that has started goes by its last start: nothing is written. Raises OSError when the file cannot be
    written."""
    if _started(state_dir, target) is not None:
        return
    seen = _seen_kept(state_dir)
    seen[target] = float(now)
    _seen_write(state_dir, seen)


def _keep(state_dir: pathlib.Path, target: str, result: dict) -> None:
    """The last good run per target, whole or not at all."""
    state_dir.mkdir(parents=True, exist_ok=True)
    f = state_dir / f"last-backup-{target}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2), encoding="utf-8")
    os.replace(tmp, f)


def last(state_dir: pathlib.Path, target: str) -> dict | None:
    f = state_dir / f"last-backup-{target}.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
