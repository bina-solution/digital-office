#!/usr/bin/env python3
"""storage_index — every byte of this computer's disks: whose it is, whether it is in use, and what may be done (DGO-4071).

    python storage_index.py                  an incremental pass: folders whose mtime did not move are taken from the
                                             cache, file by file only where something changed or was written today
    python storage_index.py --full           every file stat'ed again (the nightly pass)
    python storage_index.py --out PATH       where the index goes (default /data/machine/storage-index.json)
    python storage_index.py --survey         also ask Windows to measure C: again when its survey is old

Read-only: it walks, reads and asks; the one thing it writes beside its own index and cache is Windows' survey request
(data/power/disk-survey.request), which platform-disk-facts.ps1 answers. The machine service runs it nightly and on
demand, as root, at nice 19 and the idle I/O class (app.py `_storage_scan`).

What the 12-23 session (DGO-4054) did by hand, each a part here:
- THE FLOOR DISK is the one that runs out: on WSL it is Windows' C:, where the DGO's own disk (ext4.vhdx) is one file;
  elsewhere the disk that holds the engine.
- ROOT, so nothing is hidden: a user's `du` on the Dell saw 116 of 195 GB. What cannot be measured is said, with why.
- WINDOWS MEASURES ITSELF (data/power/disk-survey.json): a walk of C: through the 9p bridge took more than 15 minutes
  for one folder, so C: is never walked from here.
- IN USE, OWNER, ACTION come from storage-rules.yaml; classify() and build() are pure, so the tests feed them facts.
"""
from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any

HOST_ROOT = os.getenv("HOST_ROOT", "/host/root").rstrip("/")
DEPLOYMENT_PATH = os.getenv("DEPLOYMENT_PATH", HOST_ROOT + "/root/digital-office")
DEPLOYMENT_NAME = os.getenv("DEPLOYMENT_NAME", "bina-deployment")
DATA_DIR = Path(os.getenv("MACHINE_DATA_DIR", "/data/machine"))
POWER_DIR = Path(os.getenv("POWER_DIR", "/data/power"))
RULES_PATH = Path(__file__).with_name("storage-rules.yaml")
WINDOWS_DRIVE = os.getenv("MACHINE_WINDOWS_DRIVE", "mnt/c")

#: a filesystem that holds files of its own on a block device: what is walked. tmpfs, overlay, proc, 9p, squashfs are not
REAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "jfs", "reiserfs", "ntfs", "ntfs3", "vfat", "exfat",
           "fuseblk"}
GIB = 1 << 30


# ── paths and patterns ─────────────────────────────────────────────────────────────────────────────────────────────────
def host_of(path: str) -> str:
    """The host's path of a path this container sees under HOST_ROOT."""
    if path == HOST_ROOT:
        return "/"
    return path[len(HOST_ROOT):] if path.startswith(HOST_ROOT + "/") else path


def seen_of(host_path: str) -> str:
    """…and back: where this container sees a host path."""
    return HOST_ROOT + (host_path if host_path != "/" else "")


def _component(p: str, sep: str) -> str:
    s = re.escape(sep)
    out = ""
    for ch in p:
        out += f"[^{s}]*" if ch == "*" else f"[^{s}]" if ch == "?" else re.escape(ch)
    return out


def glob_re(pattern: str, sep: str = "/") -> str:
    """A path pattern as a regex over a whole path: `*` is one component, `**` any number (none included)."""
    s = re.escape(sep)
    head = ""
    if sep == "\\":
        if re.match(r"^[A-Za-z]:", pattern):
            head, pattern = re.escape(pattern[:2]), pattern[2:]
        else:                               # `**\swap.vhdx`: on any drive
            head = "[A-Za-z]:"
    out = head
    for part in [x for x in pattern.split(sep) if x]:
        out += f"(?:{s}[^{s}]+)*" if part == "**" else s + _component(part, sep)
    return out or s


def ancestors(path: str, sep: str = "/"):
    """The path, then each folder above it, up to the root."""
    p = path
    while True:
        yield p
        if p in ("/", "") or (sep == "\\" and re.fullmatch(r"[A-Za-z]:\\?", p)):
            return
        parent = p.rsplit(sep, 1)[0]
        if sep == "/":
            parent = parent or "/"
        elif re.fullmatch(r"[A-Za-z]:", parent):
            parent += "\\"
        if parent == p:
            return
        p = parent


def node_id(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


# ── the rules ──────────────────────────────────────────────────────────────────────────────────────────────────────────
class Rules:
    """storage-rules.yaml with its placeholders filled for THIS computer: the checkout and the engine's root."""

    def __init__(self, doc: dict, checkout: str, docker_root: str):
        self.doc = doc
        self.settings = doc.get("settings") or {}
        self.kinds = doc.get("kinds") or {}
        self.checkout = checkout.rstrip("/") or "/"
        self.docker = docker_root.rstrip("/") or "/"

        def fill(p: str) -> str:
            p = p.replace("{checkout}", self.checkout).replace("{docker}", self.docker)
            return p if p.startswith("/") or p.startswith("**") else "/" + p

        self.fill = fill
        self.classify = [(re.compile(glob_re(fill(r["path"])) + r"\Z"), r["kind"]) for r in doc.get("classify") or []
                         if r.get("path")]
        self.win_classify = [(re.compile(glob_re(r["windows"], "\\") + r"\Z", re.I), r["kind"])
                             for r in doc.get("classify") or [] if r.get("windows")]
        self.protect = []
        for r in doc.get("protect") or []:
            if r.get("path"):
                self.protect.append(("/", re.compile(glob_re(fill(r["path"])) + r"\Z"), bool(r.get("only")), r.get("why") or {}))
            elif r.get("windows"):
                self.protect.append(("\\", re.compile(glob_re(r["windows"], "\\") + r"\Z", re.I), bool(r.get("only")),
                                     r.get("why") or {}))
        # a copy is known by its name (`match`, any folder) or by its place (`at`, a path pattern); `app: parent` gives it
        # to the app its parent folder is named for (data/.moves/aside/<app>/<copy>)
        self.copies = [(re.compile(fnmatch.translate(c["match"]), re.I) if c.get("match") else None,
                        re.compile(glob_re(fill(c["at"])) + r"\Z") if c.get("at") else None, c.get("of"), c.get("app"))
                       for c in doc.get("copies") or [] if c.get("match") or c.get("at")]
        # who owns a path that its folder's name does not say (data/.moves is the data move's, not an app called .moves)
        self.owners = [(re.compile(glob_re(fill(r["path"])) + r"\Z"), dict(r.get("owner") or {}))
                       for r in doc.get("owners") or [] if r.get("path")]
        wi = doc.get("work_items") or {}
        self.item_name = re.compile(wi.get("name") or r"^(?P<project>[A-Za-z]{2,5})-?(?P<number>\d{1,6})(?![0-9])")
        self.item_roots = [fill(r) for r in wi.get("roots") or []]
        self.closed = set(wi.get("closed") or ["completed", "cancelled"])
        expand = [fill(r["path"]) for r in doc.get("classify") or [] if r.get("path")]
        expand += [fill(p) for p in doc.get("expand") or []]
        expand += [fill(r["path"]) for r in doc.get("age") or []]
        expand += [r + "/*" for r in self.item_roots]
        expand += [fill(c["at"]) for c in doc.get("copies") or [] if c.get("at")]
        self.expand = re.compile("|".join(f"(?:{glob_re(p)})" for p in expand) + r"|/[^/]+|/[^/]+/[^/]+|/")
        self.age = [(re.compile(glob_re(fill(r["path"])) + r"\Z"), self._days(r.get("days")),
                     re.compile(fnmatch.translate(r["files"])) if r.get("files") else None) for r in doc.get("age") or []]
        self.actions = doc.get("actions") or {}
        self.in_use = doc.get("in_use") or {}
        self.unmeasured = doc.get("unmeasured") or {}

    def _days(self, v) -> float:
        if isinstance(v, (int, float)):
            return float(v)
        return float(self.settings.get(str(v), 0) or 0)

    def s(self, key: str, default: float) -> float:
        try:
            return float(self.settings.get(key, default))
        except (TypeError, ValueError):
            return float(default)

    def kind_of(self, path: str, windows: bool = False, only_names: bool = False) -> str | None:
        """The kind of the deepest folder (this one, then each above it) a classify line names; `only_names`: None when
        no line does (C:'s rows then keep windows_disk's category)."""
        rules = self.win_classify if windows else self.classify
        for p in ancestors(path, "\\" if windows else "/"):
            for rx, kind in rules:
                if rx.match(p):
                    return kind
        return None if only_names else "other"

    def protected(self, path: str, windows: bool = False) -> dict | None:
        """The `why` of the protection that keeps this path, or None. A plain one keeps everything inside it."""
        sep = "\\" if windows else "/"
        for i, p in enumerate(ancestors(path, sep)):
            for rsep, rx, only, why in self.protect:
                if rsep == sep and rx.match(p) and (i == 0 or not only):
                    return why
        return None

    def copy_of(self, name: str, path: str = "") -> tuple[bool, str | None, str | None]:
        """(a copy?, whose, its app): by its place first, then by its name."""
        for by_name, by_path, of, app in self.copies:
            if by_path is not None and path and by_path.match(path):
                return True, of, (path.rsplit("/", 2)[-2] if app == "parent" else app)
        for by_name, by_path, of, app in self.copies:
            if by_name is not None and by_name.match(name):
                return True, of, app
        return False, None, None

    def owner_at(self, path: str) -> dict | None:
        for rx, owner in self.owners:
            if rx.match(path):
                return dict(owner)
        return None

    def age_for(self, path: str):
        for rx, days, files in self.age:
            if rx.match(path):
                return days, files
        return None

    def allowed(self, env: str = "") -> set[str]:
        """The actions apply may run: storage-rules' defaults, then MACHINE_STORAGE_ACTIONS (`id` on, `-id` off)."""
        on = {a for a, v in self.actions.items() if (v or {}).get("default")}
        for a in [x.strip() for x in (env or "").split(",") if x.strip()]:
            if a.startswith("-"):
                on.discard(a[1:])
            elif a in self.actions:
                on.add(a)
        return on

    def words(self, kind: str) -> dict:
        k = self.kinds.get(kind) or {}
        return {"he": k.get("he") or kind, "en": k.get("en") or kind}


def load_rules(path: Path = RULES_PATH) -> dict:
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


# ── the disks ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def unescape(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def parse_mountinfo(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        parts = line.split()
        if " - " not in line or len(parts) < 10:
            continue
        left, right = line.split(" - ", 1)
        lp, rp = left.split(), right.split()
        out.append({"majmin": lp[2], "root": unescape(lp[3]), "mount": unescape(lp[4]), "fstype": rp[0],
                    "source": unescape(rp[1]) if len(rp) > 1 else ""})
    return out


def find_disks(mounts: list[dict], host_root: str = HOST_ROOT) -> tuple[list[dict], set[str]]:
    """(the disks to walk, the mount points to skip). A disk is one real filesystem seen under host_root, walked once
    from its primary mount (its own root, the shortest path). Another mount of the same filesystem is skipped unless it
    shows the very folder that would be there anyway (a bind of /var/lib/docker onto itself): WSL mounts the whole disk
    a second time at /mnt/wslg/distro, and walking both counted it twice."""
    under = [m for m in mounts if m["mount"] == host_root or m["mount"].startswith(host_root + "/")]
    by_dev: dict[str, list[dict]] = {}
    for m in under:
        if m["fstype"] in REAL_FS:
            by_dev.setdefault(m["majmin"], []).append(m)
    disks, skip = [], set()
    for dev, ms in by_dev.items():
        ms.sort(key=lambda m: (m["root"] != "/", len(m["mount"])))
        primary = ms[0]
        hp = host_of(primary["mount"])
        disks.append({"id": "root" if hp == "/" else re.sub(r"[^a-z0-9]+", "-", hp.lower()).strip("-"),
                      "mount": primary["mount"], "host_mount": hp, "majmin": dev, "fstype": primary["fstype"],
                      "source": primary["source"]})
        for m in ms[1:]:
            rel = m["mount"][len(primary["mount"]):] if m["mount"].startswith(primary["mount"] + "/") else None
            natural = rel is not None and m["root"].rstrip("/") == (primary["root"].rstrip("/") + rel)
            if not natural:
                skip.add(m["mount"])
    disks.sort(key=lambda d: (d["host_mount"] != "/", d["host_mount"]))
    return disks, skip


def statvfs(path: str, timeout: float = 5.0) -> dict | None:
    """used = blocks − free (df's own), free = what a user may still write. A 9p drive can hang: read in a thread."""
    box: dict = {}

    def read():
        try:
            box["st"] = os.statvfs(path)
        except OSError as e:
            box["err"] = str(e)

    t = threading.Thread(target=read, daemon=True)
    t.start()
    t.join(timeout)
    st = box.get("st")
    if st is None:
        return None
    total = st.f_frsize * st.f_blocks
    return {"total": total, "used": st.f_frsize * (st.f_blocks - st.f_bfree), "free": st.f_frsize * st.f_bavail}


# ── the walk ───────────────────────────────────────────────────────────────────────────────────────────────────────────
class Cache:
    """Per folder (by device and inode): its mtime, the bytes and count of the files directly in it, and the newest of
    their mtimes. A folder whose mtime did not move and that had nothing written in the last day is not stat'ed file
    by file again. An in-place write (a log appended) does not move a folder's mtime: the nightly --full pass, and
    apply's own re-walk of what it removes, are what catch it."""

    def __init__(self, path: Path | None, full: bool):
        self.db = None
        self.rows: list[tuple] = []
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(str(path), timeout=30)
            self.db.execute("create table if not exists d (dev integer, ino integer, mtime integer, own integer, "
                            "files integer, newest real, primary key (dev, ino))")
            if full:
                self.db.execute("delete from d")
            self.db.commit()
        except sqlite3.Error:
            self.db = None

    def get(self, dev: int, ino: int):
        if self.db is None:
            return None
        try:
            return self.db.execute("select mtime, own, files, newest from d where dev=? and ino=?", (dev, ino)).fetchone()
        except sqlite3.Error:
            return None

    def put(self, *row) -> None:
        if self.db is None:
            return
        self.rows.append(row)
        if len(self.rows) >= 5000:
            self.flush()

    def flush(self) -> None:
        if self.db is None or not self.rows:
            return
        try:
            self.db.executemany("insert or replace into d values (?,?,?,?,?,?)", self.rows)
            self.db.commit()
        except sqlite3.Error:
            pass
        self.rows = []

    def close(self) -> None:
        self.flush()
        if self.db is not None:
            self.db.close()


def walk(root: str, rules: Rules, cache: Cache, skip: set[str], now: float, emit_extra: set[str] | None = None,
         stats: dict | None = None) -> dict[str, dict]:
    """{host path: {bytes, files, newest[, old]}} for every folder the rules list, walked from `root` (a path this
    container sees) without leaving its filesystem. Bytes are allocated blocks, as df counts them; a file with more
    than one name is counted once."""
    sys.setrecursionlimit(20000)
    stats = stats if stats is not None else {}
    stats.setdefault("dirs", 0)
    stats.setdefault("statted", 0)
    stats.setdefault("reused", 0)
    stats.setdefault("unreadable", [])
    stats.setdefault("errors", 0)
    fresh_cutoff = now - rules.s("fresh_hours", 24) * 3600
    extra = emit_extra or set()
    out: dict[str, dict] = {}
    hard: set = set()
    try:
        st0 = os.lstat(root)
    except OSError:
        return out
    dev = st0.st_dev

    def visit(path: str, st, age) -> tuple[int, int, float, int]:
        hp = host_of(path)
        stats["dirs"] += 1
        if age is None:
            a = rules.age_for(hp)
            age = (now - a[0] * 86400, a[1]) if a else None
        # a time is the later of mtime and ctime: `tar x`, `cp -p` and `rsync -a` keep a file's old mtime, but its ctime
        # is when it landed here — a tree restored a minute ago is written a minute ago (the second reader)
        own, files, newest, old = st.st_blocks * 512, 0, max(st.st_mtime, st.st_ctime), 0
        subdirs = []
        cached = None if age else cache.get(st.st_dev, st.st_ino)
        reuse = cached is not None and cached[0] == st.st_mtime_ns and cached[3] < fresh_cutoff
        try:
            with os.scandir(path) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            subdirs.append(e)
                            continue
                        if reuse:
                            continue
                        est = e.stat(follow_symlinks=False)
                        stats["statted"] += 1
                        if est.st_nlink > 1:
                            k = (est.st_dev, est.st_ino)
                            if k in hard:
                                continue
                            hard.add(k)
                        b = est.st_blocks * 512
                        own += b
                        files += 1
                        t = max(est.st_mtime, est.st_ctime)
                        if t > newest:
                            newest = t
                        if age and t < age[0] and (age[1] is None or age[1].match(e.name)):
                            old += b
                    except OSError:
                        stats["errors"] += 1
        except PermissionError:
            stats["unreadable"].append(hp)
        except OSError:
            stats["errors"] += 1
        if reuse:
            own, files, newest = cached[1], cached[2], cached[3]
            stats["reused"] += 1
        elif not age:
            cache.put(st.st_dev, st.st_ino, st.st_mtime_ns, own, files, newest)
        tot, totf, totn, toto = own, files, newest, old
        for e in subdirs:
            p = e.path
            if p in skip:
                continue
            try:
                est = e.stat(follow_symlinks=False)
            except OSError:
                stats["errors"] += 1
                continue
            if est.st_dev != dev:
                continue
            b, f, n, o = visit(p, est, age)
            tot += b
            totf += f
            totn = max(totn, n)
            toto += o
        if hp in extra or rules.expand.fullmatch(hp):
            # `fid`: which folder this is — apply refuses a path that names another folder by then (moved, replaced)
            rec = {"bytes": tot, "files": totf, "newest": totn, "fid": [st.st_dev, st.st_ino]}
            if age:
                rec["old"] = toto
            out[hp] = rec
        return tot, totf, totn, toto

    visit(root, st0, None)
    cache.flush()
    return out


# ── what the engine says ───────────────────────────────────────────────────────────────────────────────────────────────
def _layer(path: str) -> str:
    m = re.search(r"/overlay2/([^/]+)/", (path or "") + "/")
    return m.group(1) if m else ""


def docker_facts(api, now: float | None = None) -> dict:
    """Containers (with their mounts and layers), images (with their layers), volumes, and the build cache — from the
    engine, never guessed. {"error": …} when it does not answer: then the engine's folders are only the engine's."""
    try:
        info = api.info() or {}
        containers = api.containers(all=True) or []
        images = api.images() or []
        volumes = (api.volumes() or {}).get("Volumes") or []
    except Exception as e:
        return {"error": str(e)[:300]}
    root = info.get("DockerRootDir") or "/var/lib/docker"
    ctrs = []
    for c in containers:
        try:
            ins = api.inspect_container(c["Id"])
        except Exception:
            ins = {}
        gd = ((ins.get("GraphDriver") or {}).get("Data") or {})
        upper = _layer(gd.get("UpperDir") or "")
        labels = c.get("Labels") or {}
        ctrs.append({"id": c["Id"], "name": ((c.get("Names") or ["?"])[0]).lstrip("/"), "image": c.get("Image") or "",
                     "image_id": c.get("ImageID") or "", "state": c.get("State") or "", "labels": labels,
                     "service": labels.get("com.docker.compose.service") or "",
                     "layers": [x for x in (upper, upper + "-init" if upper else "") if x],
                     "mounts": [{"type": m.get("Type"), "name": m.get("Name") or "", "source": m.get("Source") or "",
                                 "dest": m.get("Destination") or ""} for m in (ins.get("Mounts") or c.get("Mounts") or [])]})
    imgs = []
    for im in images:
        try:
            ins = api.inspect_image(im["Id"])
        except Exception:
            ins = {}
        gd = ((ins.get("GraphDriver") or {}).get("Data") or {})
        layers = [_layer(p) for p in (gd.get("LowerDir") or "").split(":") if p] + [_layer(gd.get("UpperDir") or "")]
        imgs.append({**im, "layers": [x for x in layers if x]})
    cache = []
    try:
        df = api._result(api._get(api._url("/system/df"), params={"type": "build-cache"}), True) or {}
        cache = df.get("BuildCache") or []
    except Exception:
        pass
    # which images prune.py would remove, judged on THIS read of the images and containers: a second read can fall
    # after an update retagged `latest` as `previous`, and then an image shows a tag it no longer has (the HP,
    # 2026-12-23: azaria's update between the two reads)
    pruned: dict[str, Any] = {"remove": [], "keep": []}
    try:
        import prune as _prune
        pruned["remove"], pruned["keep"] = _prune.plan(images, [c for c in containers if not _prune.leftover(c)],
                                                       time.time() if now is None else now)
    except Exception as e:
        pruned["error"] = str(e)[:200]
    return {"root": root, "driver": info.get("Driver") or "", "containers": ctrs, "images": imgs, "prune": pruned,
            "volumes": [{"name": v.get("Name") or "", "labels": v.get("Labels") or {}, "mountpoint": v.get("Mountpoint") or ""}
                        for v in volumes],
            "build_cache": [{"size": int(b.get("Size") or 0), "last_used": b.get("LastUsedAt") or b.get("CreatedAt") or "",
                             "in_use": bool(b.get("InUse")), "shared": bool(b.get("Shared"))} for b in cache]}


def namer(checkout_seen: str):
    """apps/computers/tools/herd_map.py's Namer over this checkout (every app.json and compose, herd.yaml's names), read
    from the checkout itself: the one place a container and a volume are given to an app. None when it cannot load."""
    try:
        spec = importlib.util.spec_from_file_location("herd_map", Path(checkout_seen) / "apps/computers/tools/herd_map.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        apps, svc2app, vol2app = mod.manifests(Path(checkout_seen))
        target = {}
        try:
            import yaml
            target = yaml.safe_load((Path(checkout_seen) / "apps/computers/herd.yaml").read_text(encoding="utf-8")) or {}
        except Exception:
            pass
        return mod.Namer(apps, svc2app, vol2app, target.get("names") or {}, target.get("volume_names") or {}), target
    except Exception:
        return None, {}


# ── Windows, as it measured itself ─────────────────────────────────────────────────────────────────────────────────────
def windows_facts(power_dir: Path, host_root: str = HOST_ROOT, now: float | None = None) -> dict | None:
    """C: as Windows measured it, through windows_disk.py — the ONE reader of host.json and disk-survey.json (DGO-4072):
    C:'s rows each with its OWN bytes (the survey's rows nest), the vhdx at what it holds on C: (not its sparse
    length), and the gap the vhdx keeps beyond the guest's data. C:'s used and free are read here by statvfs (the
    brief's own measure), else from the tick's facts. None off WSL."""
    now = time.time() if now is None else now
    try:
        if "microsoft" not in Path("/proc/version").read_text().lower():
            return None
    except OSError:
        return None
    import windows_disk as wd
    facts = wd.host_facts(power_dir, now) or {}
    c = statvfs(f"{host_root}/{WINDOWS_DRIVE}")
    if c is None and facts.get("c_total"):
        c = {"total": int(facts["c_total"]), "free": int(facts["c_free"]),
             "used": int(facts["c_total"]) - int(facts["c_free"])}
    survey = wd.read_survey(power_dir)
    rows, notes = wd.accounted_rows(facts, survey) if survey else ([], ["no_survey"])
    gap = wd.vhdx_gap(facts, wd.guest_disk(Path(host_root)))
    return {"c": c, "facts": facts, "survey_at": (survey or {}).get("updated_at"), "rows": rows, "notes": notes,
            "gap": gap}


def ask_survey(power_dir: Path, every_h: float, survey_at, now: float) -> bool:
    """Ask Windows for a new survey of C: when the last is older than `every_h` (it walks for about an hour, idle). The
    health tick also starts one by itself every night (DGO-4072); a request while one runs starts no second."""
    try:
        age = now - float(survey_at or 0)
        req = power_dir / "disk-survey.request"
        if age > every_h * 3600 and not req.exists():
            req.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)) + " storage index\n")
            return True
    except OSError:
        pass
    return False


def marker_present(win_path: str, marker: str, host_root: str = HOST_ROOT) -> bool:
    """Is `<win_path>\\<marker>` a file? One stat through the bridge, in a thread: a 9p read can hang."""
    rel = win_path[3:].replace("\\", "/") if re.match(r"^[A-Za-z]:\\", win_path) else ""
    p = f"{host_root}/{WINDOWS_DRIVE}/{rel}/{marker.replace(chr(92), '/')}"
    box = {}
    t = threading.Thread(target=lambda: box.update(ok=os.path.isfile(p)), daemon=True)
    t.start()
    t.join(3)
    return bool(box.get("ok"))


# ── in use ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
PATH_TOKEN = re.compile(r"(?<![\w.~])(/(?:[\w.@%+=,:-]+/)*[\w.@%+=,:-]+)")
REL_TOKEN = re.compile(r"(?<![\w/.~-])((?:ci-artifacts|data|apps|platform-base|scripts|context|digital-office)/[\w.@%+=,-]+(?:/[\w.@%+=,-]+)*)")
HOME_TOKEN = re.compile(r"~/([\w.@%+=,-]+(?:/[\w.@%+=,-]+)*)")


def text_tokens(text: str, checkout: str, homes: list[str]) -> set[str]:
    """The host paths a text names: absolute ones, ones under the checkout (`ci-artifacts/dgo-4040/rig`), and `~/…`
    under every home (a recipe on the Dell writes `~/dgo-3799/src`)."""
    out = set()
    for m in PATH_TOKEN.finditer(text):
        out.add(m.group(1).rstrip(".,:;"))
    for m in REL_TOKEN.finditer(text):
        out.add(checkout.rstrip("/") + "/" + m.group(1).rstrip(".,:;"))
    for m in HOME_TOKEN.finditer(text):
        for h in homes:
            out.add(h.rstrip("/") + "/" + m.group(1).rstrip(".,:;"))
    return {t for t in out if len(t) > 1}


def process_facts(proc: str) -> dict:
    """What the host's processes name: their command lines (always readable), their folder and open files (readable
    only where the kernel lets this container look — the rest are counted, never guessed), and the bytes of files
    deleted while still open, per device."""
    tokens: dict[str, str] = {}
    deleted: dict[int, int] = {}
    seen: set = set()
    total = unreadable = 0
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return {"tokens": {}, "deleted": {}, "total": 0, "unreadable": 0}
    for pid in pids:
        total += 1
        base = f"{proc}/{pid}"
        try:
            comm = Path(base, "comm").read_text().strip()
            args = Path(base, "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        for a in args:
            s = a.decode("utf-8", "replace")
            for m in PATH_TOKEN.finditer(s):
                if not m.group(1).startswith(HOST_ROOT + "/"):      # this service's own reads are not a use
                    tokens.setdefault(m.group(1), f"{comm} {pid}")
        try:
            cwd = os.readlink(f"{base}/cwd")
            if cwd != "/":
                tokens.setdefault(cwd, f"{comm} {pid} (folder)")
            for fd in os.listdir(f"{base}/fd"):
                try:
                    t = os.readlink(f"{base}/fd/{fd}")
                except OSError:
                    continue
                if not t.startswith("/"):
                    continue
                if t.endswith(" (deleted)"):
                    try:
                        st = os.stat(f"{base}/fd/{fd}")
                    except OSError:
                        continue
                    k = (st.st_dev, st.st_ino)
                    if k not in seen:
                        seen.add(k)
                        deleted[st.st_dev] = deleted.get(st.st_dev, 0) + st.st_blocks * 512
                elif not t.startswith(("/dev/", "/proc/", "/sys/")):
                    tokens.setdefault(t, f"{comm} {pid} (open)")
        except OSError:
            unreadable += 1
    return {"tokens": tokens, "deleted": deleted, "total": total, "unreadable": unreadable}


def file_tokens(patterns: list[str], rules: Rules, homes: list[str], claude_projects: list[str]) -> dict[str, str]:
    """{host path: the file that names it} for every file the patterns (host paths, placeholders filled) match."""
    out: dict[str, str] = {}
    pats = []
    for p in patterns:
        if "{claude-projects}" in p:
            pats += [p.replace("{claude-projects}", cp) for cp in claude_projects]
        else:
            pats.append(rules.fill(p))
    import glob
    for p in pats:
        for f in glob.glob(seen_of(p)):
            try:
                text = Path(f).read_text(encoding="utf-8", errors="replace")[:2_000_000]
            except OSError:
                continue
            for t in text_tokens(text, rules.checkout, homes):
                out.setdefault(t, host_of(f))
    return out


def worktrees(checkout: str, ctrs: list[dict]) -> list[dict]:
    """The checkout's git worktrees: where each is (a path a session in a container wrote is followed through that
    container's mounts, else into its own layer), its branch, and whether it is locked."""
    out = []
    wt_dir = Path(seen_of(checkout)) / ".git" / "worktrees"
    try:
        names = sorted(os.listdir(wt_dir))
    except OSError:
        return out
    for n in names:
        d = wt_dir / n
        try:
            gitdir = (d / "gitdir").read_text().strip()
        except OSError:
            continue
        path = gitdir[:-5] if gitdir.endswith("/.git") else str(Path(gitdir).parent)
        branch = ""
        try:
            head = (d / "HEAD").read_text().strip()
            branch = head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else ""
        except OSError:
            pass
        where = path if os.path.isdir(seen_of(path)) else ""
        via = ""
        if not where:
            for c in ctrs:
                for m in c["mounts"]:
                    if m["type"] == "bind" and m["dest"] and (path == m["dest"] or path.startswith(m["dest"].rstrip("/") + "/")):
                        cand = m["source"].rstrip("/") + path[len(m["dest"].rstrip("/")):]
                        if os.path.isdir(seen_of(cand)):
                            where, via = cand, c["name"]
                            break
                if where:
                    break
        out.append({"name": n, "path": path, "host_path": where, "via": via, "branch": branch,
                    "locked": (d / "locked").exists()})
    return out


def held_now(rules: Rules, homes: list[str], claude_projects: list[str], ctrs: list[dict]) -> list[tuple[str, str]]:
    """[(host path, why)] of what the recipes and memories name, what cron and systemd run, and the locked worktrees —
    read NOW, for apply's last look: an index may be a day old, and a memory written since may name the folder."""
    out: list[tuple[str, str]] = []
    iu = rules.in_use or {}
    for why, key in (("named", "named_by"), ("scheduled", "scheduled")):
        for t, f in file_tokens(list(iu.get(key) or []), rules, homes, claude_projects).items():
            out.append((t, f"{why} by {f}"))
    for w in worktrees(rules.checkout, ctrs):
        if w.get("locked") and w.get("host_path"):
            out.append((w["host_path"], f"locked worktree {w['name']}"))
    return out


def plane_states(api, refs: set[tuple[str, int]], deployment: str = DEPLOYMENT_NAME) -> dict:
    """{"DGO-4071": {"group", "changed", "name"}} from Plane's own database on this computer — the read progress.py
    makes every hour (`psql` in plane-db, a select only). {} when it does not answer: every state is then «unknown»."""
    if not refs or api is None:
        return {}
    pairs = ",".join(f"('{p.upper()}',{int(n)})" for p, n in sorted(refs) if re.fullmatch(r"[A-Za-z]{2,5}", p))
    if not pairs:
        return {}
    q = ("select p.identifier || '-' || i.sequence_id, s.\"group\", coalesce(to_char((select max(a.created_at) from "
         "issue_activities a where a.issue_id = i.id and a.deleted_at is null and a.field = 'state') at time zone 'UTC', "
         "'YYYY-MM-DD\"T\"HH24:MI:SS'), ''), left(replace(i.name, chr(31), ' '), 90) from issues i join projects p on "
         "p.id = i.project_id join states s on s.id = i.state_id where i.deleted_at is null and p.deleted_at is null "
         f"and (upper(p.identifier), i.sequence_id) in ({pairs});")
    try:
        ex = api.exec_create(f"plane-db-{deployment}", ["sh", "-c", 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" '
                                                         '-d "$POSTGRES_DB" -At -F "\x1f" -R "\x1e" -c "$0"', q])
        raw = api.exec_start(ex["Id"])
        if (api.exec_inspect(ex["Id"]) or {}).get("ExitCode") != 0:
            return {}
    except Exception:
        return {}
    out = {}
    for row in raw.decode("utf-8", "replace").split("\x1e"):
        f = row.strip("\n").split("\x1f")
        if len(f) >= 3 and f[0]:
            out[f[0]] = {"group": f[1], "changed": f[2] + "Z" if f[2] else "", "name": f[3] if len(f) > 3 else ""}
    return out


# ── the index ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _iso(t: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else None


def _ts(iso: str) -> float:
    """An ISO time read as UTC (Plane's and the engine's are)."""
    import calendar
    try:
        return float(calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")))
    except (ValueError, TypeError):
        return 0.0


def whose(name: str, of: str | None, herd: dict) -> dict:
    """Whose copy a name is: `of` when the rule says, else a client's word or a DGO's key or alias in the name."""
    if of == "self":
        return {"of": "self", "of_kind": "dgo"}
    clients = herd.get("clients") or {}
    offices = herd.get("offices") or {}
    if of:
        return {"of": of, "of_kind": "client" if of in clients else "dgo" if of in offices else "unknown"}
    low = name.lower()
    for key, c in clients.items():
        for w in [key] + [str(x) for x in (c or {}).get("words") or [] if re.fullmatch(r"[a-z0-9-]{3,}", str(x))]:
            if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low):
                return {"of": key, "of_kind": "client"}
    for key, o in offices.items():
        for w in [key] + list((o or {}).get("aliases") or []):
            if re.search(rf"(?<![a-z0-9]){re.escape(str(w).lower())}(?![a-z0-9])", low):
                return {"of": key, "of_kind": "dgo"}
    return {"of": "unknown", "of_kind": "unknown"}


class Builder:
    """Facts → the index. Pure: no I/O, so the tests give it facts and read what it decides."""

    def __init__(self, rules: Rules, facts: dict, now: float):
        self.r, self.f, self.now = rules, facts, now
        self.nodes: dict[str, dict] = {}
        self.fresh_cutoff = now - rules.s("fresh_hours", 24) * 3600
        self.allowed = rules.allowed(facts.get("actions_env", ""))
        self.herd = facts.get("herd") or {}
        self.namer = facts.get("namer")
        d = facts.get("docker") or {}
        self.ctrs = d.get("containers") or []
        #: the engine did not answer (or was not asked): then nobody knows what is mounted, and nothing is offered
        self.engine_unread = bool(d.get("error")) or "containers" not in d
        self.in_use: dict[str, list[dict]] = {}
        self._uses()

    # every reason a path is in use, put on the path and every folder above it
    def _mark(self, path: str, why: str, detail: str) -> None:
        if not path or not path.startswith("/"):
            return
        for p in ancestors(path.rstrip("/") or "/"):
            lst = self.in_use.setdefault(p, [])
            if len(lst) < 6 and not any(x["why"] == why and x["detail"] == detail for x in lst):
                lst.append({"why": why, "detail": detail})

    def _uses(self) -> None:
        for c in self.ctrs:
            run = "running" if c["state"] in ("running", "paused", "restarting") else "stopped"
            for m in c["mounts"]:
                if m["type"] == "bind" and m["source"]:
                    self._mark(m["source"], "mounted", f"{c['name']} ({run})")
        for t, who in (self.f.get("process_tokens") or {}).items():
            self._mark(t, "process", who)
        for t, f in (self.f.get("named") or {}).items():
            self._mark(t, "named", f)
        for t, f in (self.f.get("scheduled") or {}).items():
            self._mark(t, "scheduled", f)
        for w in self.f.get("worktrees") or []:
            if w.get("locked") and w.get("host_path"):
                self._mark(w["host_path"], "worktree", f"locked worktree {w['name']}")

    def uses_of(self, path: str) -> list[dict]:
        """In use: something inside it (or it) is mounted, open, named or scheduled. Being INSIDE a broad mount (the
        whole checkout bound into a container) is not using it."""
        return list(self.in_use.get(path, []))

    # ── nodes
    def add(self, key: str, **kw) -> dict:
        nid = node_id(key)
        n = {"id": nid, "key": key, "parent": None, "children": [], "bytes": 0, "kind": "other", "owner": {"type": "unknown"},
             "in_use": [], "protected": None, "action": "none", "gain": 0, "last_touch": None, "label": key}
        n.update(kw)
        self.nodes[nid] = n
        return n

    def link(self, child: dict, parent: dict | None) -> None:
        if parent is not None:
            child["parent"] = parent["id"]
            parent["children"].append(child["id"])

    def item_folder(self, path: str) -> str | None:
        """The folder right under a work root (`ci-artifacts/dgo-4071`) that holds this path, or None."""
        for root in self.r.item_roots:
            if path.startswith(root + "/"):
                return root + "/" + path[len(root) + 1:].split("/", 1)[0]
        return None

    def owner_of_path(self, path: str, kind: str) -> dict:
        r = self.r
        name = path.rsplit("/", 1)[-1]
        said = r.owner_at(path)
        if said:
            return said
        top = self.item_folder(path)
        if top:
            # a folder is its item's by the name of the folder right under the work root: one deeper inside an open
            # item's folder is that item's work whatever it is called
            m = r.item_name.match(top.rsplit("/", 1)[-1])
            return self.item_owner(m.group("project"), m.group("number")) if m else {"type": "unknown"}
        if kind == "app-data" and path.startswith(r.checkout + "/data/"):
            app = name if self.namer is None else (self.namer._known(name) if hasattr(self.namer, "_known") else name)
            return {"type": "app", "id": app or name}
        if kind in ("linux-system", "engine", "windows-system", "programs"):
            return {"type": "system"}
        if kind == "office-code":
            return {"type": "system", "id": "dgo"}
        m = re.match(r"^/home/([^/]+)", path)
        if m:
            return {"type": "person", "id": m.group(1)}
        if path == "/root" or path.startswith("/root/"):
            return {"type": "person", "id": "root"}
        return {"type": "unknown"}

    def item_owner(self, project: str, number: str) -> dict:
        ref = f"{project.upper()}-{int(number)}"
        st = (self.f.get("plane") or {}).get(ref)
        if not st:
            return {"type": "item", "id": ref, "state": "unknown"}
        return {"type": "item", "id": ref, "state": st.get("group") or "unknown", "changed": st.get("changed") or None,
                "name": st.get("name") or ""}

    #: an action that works file by file, by each file's own age: a folder being written (a conversation going on) is
    #: what it is for — only its old files are touched, and apply leaves every open one alone
    BY_FILE = ("sessions_archive",)

    def offer(self, n: dict, action: str, gain: int) -> None:
        """Put an action on a node, unless something keeps it — then say what."""
        if action == "none" or gain <= 0:
            return
        if self.engine_unread:
            # the engine did not answer: what containers mount is unknown, so nothing is offered (the second reader)
            n["withheld"] = {"why": "engine_unread"}
            return
        if n.get("protected"):
            n["withheld"] = {"why": "protected"}
            return
        uses = [u for u in n["in_use"] if not (action in self.BY_FILE and u.get("why") == "written")]
        if uses:
            n["withheld"] = {"why": "in_use"}
            return
        if action not in self.allowed:
            n["withheld"] = {"why": "not_allowed", "action": action}
            return
        n["action"], n["gain"] = action, int(gain)

    # ── a disk walked here
    def linux_disk(self, disk: dict) -> dict:
        r = self.r
        recs: dict[str, dict] = (self.f.get("walks") or {}).get(disk["id"]) or {}
        mount = disk["host_mount"]
        dnode = self.add(f"disk:{disk['id']}", label=mount, kind="disk", disk=disk["id"], path=mount)
        dk = r.docker
        layer_recs, age_recs = {}, {}
        paths = sorted(recs, key=lambda p: (p.count("/"), p))
        by_path: dict[str, dict] = {}
        for p in paths:
            if p.startswith(dk + "/overlay2/"):
                rest = p[len(dk) + len("/overlay2/"):]
                if "/" not in rest:
                    layer_recs[rest] = recs[p]
                elif rest.endswith("/diff/tmp"):
                    age_recs[rest.split("/", 1)[0]] = recs[p]
                continue
            if p == mount:
                continue
            parent = next((by_path[a] for a in list(ancestors(p))[1:] if a in by_path), dnode)
            if not (p == mount or p.startswith(mount.rstrip("/") + "/")):
                continue
            rec = recs[p]
            kind = r.kind_of(p)
            n = self.add(f"{disk['id']}:{p}", label=p.rsplit("/", 1)[-1] or p, path=p, disk=disk["id"],
                         bytes=rec["bytes"], files=rec.get("files", 0), last_touch=_iso(rec.get("newest")), kind=kind,
                         fid=rec.get("fid"))
            self.link(n, parent)
            by_path[p] = n
            if "old" in rec:
                n["old_bytes"] = rec["old"]
            self.judge_path(n, p, kind, rec)
        # the disk's own total is its root folder's walk
        root_rec = recs.get(mount) or {}
        dnode["bytes"] = root_rec.get("bytes", sum(self.nodes[c]["bytes"] for c in dnode["children"]))
        dnode["last_touch"] = _iso(root_rec.get("newest"))
        ov = by_path.get(dk + "/overlay2")
        if ov is not None:
            self.engine_layers(ov, layer_recs, age_recs)
        vol = by_path.get(dk + "/volumes")
        if vol is not None:
            self.volumes(vol)
        return dnode

    def judge_path(self, n: dict, p: str, kind: str, rec: dict) -> None:
        r = self.r
        name = p.rsplit("/", 1)[-1]
        n["protected"] = r.protected(p)
        n["in_use"] = self.uses_of(p)
        if rec.get("newest") and rec["newest"] >= self.fresh_cutoff:
            n["in_use"].append({"why": "written", "detail": _iso(rec["newest"])})
        # a copy or a backup, by its name, where people and work put things (never inside the system or the code)
        if kind in ("personal", "other", "work-items", "app-data"):
            is_copy, of, app = r.copy_of(name, p)
            if is_copy:
                n["kind"] = kind = "copies"
                n["owner"] = {"type": "copy", **whose(name, of, self.herd), **({"app": app} if app else {})}
                n["red"] = True
                self.offer(n, "dir_remove", rec["bytes"])
                return
        n["owner"] = self.owner_of_path(p, kind)
        if kind == "work-items" and self.item_folder(p) == p:
            self.judge_item(n)
        elif kind == "claude-sessions" and rec.get("old"):
            # what archiving gives back: the old conversations compress to about a tenth (gzip -9 of the JSON lines)
            self.offer(n, "sessions_archive", int(rec["old"] * 0.85))
            n["gain_estimated"] = True

    def judge_item(self, n: dict) -> None:
        """A work item's folder (or worktree) is offered once its item has been closed for item_closed_days."""
        r, o = self.r, n["owner"]
        if o.get("type") != "item":
            return
        if o.get("state") in r.closed and o.get("changed"):
            if self.now - _ts(o["changed"]) >= r.s("item_closed_days", 7) * 86400:
                self.offer(n, "dir_remove", n["bytes"])
            else:
                n["withheld"] = {"why": "closed_recently", "changed": o["changed"]}
        else:
            n["withheld"] = {"why": "item_unknown" if o.get("state") == "unknown" else "item_open"}

    def engine_layers(self, ov: dict, layer_recs: dict, age_recs: dict) -> None:
        """overlay2's folders given to what holds them: a container's own layer (its writes, /tmp among them), an image's
        layers (unique to it, or shared), and the rest — the build cache's and layers nothing names."""
        d = self.f.get("docker") or {}
        owner_ctr = {}
        for c in self.ctrs:
            for l in c["layers"]:
                owner_ctr[l] = c
        used_by: dict[str, set] = {}
        for im in d.get("images") or []:
            for l in im.get("layers") or []:
                used_by.setdefault(l, set()).add(im["Id"])
        removable = {r["id"]: r for r in (self.f.get("prune_remove") or [])}
        keep = {k["id"]: k for k in (self.f.get("prune_keep") or [])}
        # containers
        ctr_bytes: dict[str, int] = {}
        for l, rec in layer_recs.items():
            c = owner_ctr.get(l)
            if c is not None:
                ctr_bytes[c["id"]] = ctr_bytes.get(c["id"], 0) + rec["bytes"]
        for c in self.ctrs:
            if c["id"] not in ctr_bytes:
                continue
            app = self._app_of_ctr(c)
            n = self.add(f"ctr:{c['name']}", label=c["name"], kind="app-temp", bytes=ctr_bytes[c["id"]],
                         owner={"type": "app", "id": app or c["name"], "container": c["name"], "state": c["state"]})
            self.link(n, ov)
            upper = c["layers"][0] if c["layers"] else ""
            old = (age_recs.get(upper) or {}).get("old", 0)
            n["old_bytes"] = old
            n["tmp_bytes"] = (age_recs.get(upper) or {}).get("bytes", 0)
            if c["state"] == "running":
                self.offer(n, "container_tmp_clean", old)
            elif old:
                n["withheld"] = {"why": "not_running"}
        # images: what is theirs alone
        shared = 0
        uniq: dict[str, int] = {}
        for l, rec in layer_recs.items():
            if l in owner_ctr:
                continue
            ims = used_by.get(l)
            if not ims:
                continue
            if len(ims) == 1:
                i = next(iter(ims))
                uniq[i] = uniq.get(i, 0) + rec["bytes"]
            else:
                shared += rec["bytes"]
        for im in d.get("images") or []:
            iid = im["Id"]
            tags = [t for t in im.get("RepoTags") or [] if t != "<none>:<none>"]
            label = tags[0] if tags else iid[7:19]
            repo = label.rsplit(":", 1)[0] if tags else ""
            app = self._app_of_image(repo)
            n = self.add(f"image:{iid}", label=label, kind="app-versions", bytes=uniq.get(iid, 0), tags=tags,
                         created=_iso(im.get("Created")), owner={"type": "app", "id": app} if app else {"type": "unknown"})
            self.link(n, ov)
            if iid in keep:
                why = keep[iid].get("why") or ""
                if why.startswith("the newest rollback"):
                    n["protected"] = {"he": "גרסת ה-rollback האחרונה של היישום", "en": why}
                else:
                    n["in_use"].append({"why": "image", "detail": why})
            if iid in removable:
                self.offer(n, "image_remove", n["bytes"])
        if shared:
            self.link(self.add("image:shared", label="shared layers", kind="app-versions", bytes=shared,
                               owner={"type": "system"}), ov)
        # the rest of overlay2: the build cache's layers and what nothing names
        rest = sum(rec["bytes"] for l, rec in layer_recs.items() if l not in owner_ctr and l not in used_by)
        n = self.add("buildcache", label="build cache", kind="build-cache", bytes=rest, owner={"type": "engine"})
        self.link(n, ov)
        days = self.r.s("build_cache_days", 7)
        old = sum(b["size"] for b in d.get("build_cache") or []
                  if not b["in_use"] and not b["shared"] and b["last_used"] and self.now - _ts(b["last_used"]) > days * 86400)
        n["cache_bytes"] = sum(b["size"] for b in d.get("build_cache") or [])
        self.offer(n, "build_cache_prune", old)

    def volumes(self, vol: dict) -> None:
        """Each volume to its app (the compose labels, through herd_map's Namer), and in use by the containers that
        mount it, running or not; a live app's volume is protected."""
        d = self.f.get("docker") or {}
        refs: dict[str, list[str]] = {}
        for c in self.ctrs:
            for m in c["mounts"]:
                if m["type"] == "volume" and m["name"]:
                    refs.setdefault(m["name"], []).append(f"{c['name']} ({c['state']})")
        labels = {v["name"]: v.get("labels") or {} for v in d.get("volumes") or []}
        for cid in list(vol["children"]):
            n = self.nodes[cid]
            name = n["label"]
            lab = labels.get(name, {})
            app = ""
            if self.namer is not None:
                try:
                    app = self.namer.volume({"name": name, "key": lab.get("com.docker.compose.volume") or "",
                                             "project": lab.get("com.docker.compose.project") or ""})
                except Exception:
                    app = ""
            n["volume"] = name
            for who in refs.get(name, []):
                n["in_use"].append({"why": "mounted", "detail": who})
            copy = n["kind"] == "copies"
            if copy:
                # a copy kept as a volume goes by the engine, never by its folder: what judge_path put on it is undone,
                # and the volume is judged below like any other — an app's or a moved one is kept whatever its name
                n["action"], n["gain"] = "none", 0
                n.pop("withheld", None)
            mv = (self.f.get("moves") or {}).get(name)
            if mv:
                # a store the data move moved to data/<app>/ (or tried to): the old volume is kept until the move is
                # verified, and the move — not this index — is what removes it then (platform/manager/datahome.py)
                n["moved"] = mv
                app = app or mv["app"]
            if not copy or app:
                n["owner"] = {"type": "app", "id": app} if app else {"type": "unknown"}
            if mv and not refs.get(name):
                n["protected"] = ({"he": "הועבר לתיקייה; נשמר עד שההעברה תאומת", "en": "moved to its folder; kept until the move is verified"}
                                  if mv["state"] == "moved" else
                                  {"he": "ההעברה לתיקייה נכשלה; זה עדיין המקור", "en": "the move to its folder failed; this is still the original"})
            elif app or refs.get(name):
                n["protected"] = {"he": "נתונים של יישום", "en": "a live app's volume"}
            if copy:
                # `docker volume rm`, never forced — and only a copy no app declares, no move keeps and nothing mounts
                self.offer(n, "volume_remove", n["bytes"])
            self.inherit(n, n["owner"])
            if n.get("protected"):
                self.keep_inside(n)

    def keep_inside(self, n: dict) -> None:
        """Inside a kept volume nothing is removed whole — a copy-named folder in an app's data is still the app's — and
        only what works file by file, by each file's own age, stays offered (old conversations archived)."""
        for cid in n["children"]:
            c = self.nodes[cid]
            if c["action"] not in ("none",) + self.BY_FILE:
                c["action"], c["gain"] = "none", 0
                c["withheld"] = {"why": "inside_kept", "node": n["id"]}
            self.keep_inside(c)

    def inherit(self, n: dict, owner: dict) -> None:
        """What is inside a volume is its owner's, unless the index already knows better (a copy, an item)."""
        if owner.get("type") in (None, "unknown"):
            return
        for cid in n["children"]:
            c = self.nodes[cid]
            if (c.get("owner") or {}).get("type") in (None, "unknown"):
                c["owner"] = dict(owner)
            self.inherit(c, owner)

    def _app_of_ctr(self, c: dict) -> str:
        if self.namer is None:
            return c.get("service") or ""
        try:
            return self.namer.container({"service": c.get("service") or "", "name": c["name"], "image": c.get("image") or ""})
        except Exception:
            return c.get("service") or ""

    def _app_of_image(self, repo: str) -> str:
        if not repo or self.namer is None:
            return ""
        tail = repo.rsplit("/", 1)[-1]
        for cand in (tail, re.sub(r"^(digital-office|platform-os-net|digital-office|mydgo)-", "", tail)):
            try:
                a = self.namer._known(cand)
            except Exception:
                a = ""
            if a:
                return a
        return ""

    def worktree_nodes(self) -> None:
        r = self.r
        for w in self.f.get("worktrees") or []:
            hp = w.get("host_path")
            if not hp:
                continue
            n = next((x for x in self.nodes.values() if x.get("path") == hp), None)
            if n is None:
                continue
            n["kind"] = "work-items"
            n["worktree"] = {"name": w["name"], "branch": w["branch"], "locked": w["locked"], "via": w.get("via") or ""}
            m = r.item_name.match(w["name"]) or r.item_name.match(w["branch"].rsplit("/", 1)[-1] if w["branch"] else "")
            n["owner"] = self.item_owner(m.group("project"), m.group("number")) if m else {"type": "unknown"}
            n["action"], n["gain"] = "none", 0
            n.pop("withheld", None)
            if w["locked"] and not any(u["why"] == "worktree" for u in n["in_use"]):
                n["in_use"].append({"why": "worktree", "detail": f"locked worktree {w['name']}"})
            self.judge_item(n)

    # ── Windows' C:, from its own survey
    def windows_disk(self, w: dict) -> dict | None:
        """C:'s tree from windows_disk.accounted_rows: a row hangs under its nearest surveyed folder (the rows nest), its
        node holds its OWN bytes plus its children's, and the vhdx row is what it holds on C: now. A row's category is
        windows_disk's; storage-rules may only re-name it (a copy by its name, the folder Windows' tasks run, .claude)."""
        c = w.get("c")
        if not c:
            return None
        r = self.r
        root = self.add("disk:C", label="C:", kind="disk", disk="C", path="C:\\", bytes=c["used"])
        rows = [x for x in w.get("rows") or [] if isinstance(x, dict) and x.get("path")]
        by: dict[str, dict] = {}
        cat_kind = r.doc.get("windows_kinds") or {}
        for row in sorted(rows, key=lambda x: str(x["path"]).rstrip("\\").count("\\")):
            p = str(row["path"]).rstrip("\\")
            k = p.lower()
            if k in by or re.fullmatch(r"[A-Za-z]:", p):
                continue
            parent = next((by[a.lower()] for a in list(ancestors(p, "\\"))[1:] if a.lower() in by), root)
            kind = "office-disk" if row.get("kind") == "vhdx" else (r.kind_of(p, windows=True, only_names=True)
                                                                   or cat_kind.get(row.get("category"), "other"))
            key = "win:vhdx" if row.get("kind") == "vhdx" else f"win:{k}"
            n = self.add(key, label=p.rsplit("\\", 1)[-1], path=p, disk="C", bytes=int(row.get("bytes") or 0),
                         own=int(row.get("bytes") or 0), kind=kind, measured_at=_iso(row.get("at")),
                         protected=r.protected(p, windows=True))
            if row.get("kind"):
                n["live"] = row["kind"]
            if row.get("unreadable"):
                n["unreadable"] = True
            self.link(n, parent)
            by[k] = n
        # a node is its own bytes and its children's (the vhdx excepted: what is inside it is the guest's, already in it)
        for n in sorted((x for x in self.nodes.values() if x.get("disk") == "C" and x is not root),
                        key=lambda x: -x["path"].count("\\")):
            if n.get("live") != "vhdx":
                n["bytes"] = n["own"] + sum(self.nodes[ch]["bytes"] for ch in n["children"])
        marker = (r.in_use.get("windows_task_marker") or "").strip()
        for k, n in by.items():
            p = n["path"]
            n["owner"] = ({"type": "system", "id": "dgo"} if n["kind"] == "office-disk" else
                          {"type": "system"} if n["kind"] in ("windows-system", "programs") else
                          {"type": "person", "id": p.split("\\")[2]} if k.startswith("c:\\users\\") and p.count("\\") >= 2
                          else {"type": "unknown"})
            if marker and (w.get("markers") or {}).get(k):
                n["kind"] = "office-code"
                n["owner"] = {"type": "system", "id": "dgo"}
                n["in_use"].append({"why": "scheduled", "detail": "Windows' scheduled tasks run its " + marker})
                continue
            name = p.rsplit("\\", 1)[-1]
            if n["kind"] in ("personal", "other") and p.count("\\") >= 2 and not n.get("live"):
                is_copy, of, _app = r.copy_of(name)
                if is_copy:
                    n["kind"] = "copies"
                    n["red"] = True
                    n["owner"] = {"type": "copy", **whose(name, of, self.herd)}
                    if not any(by[x]["in_use"] for x in by if x.startswith(k + "\\")):
                        self.offer(n, "dir_remove", n["bytes"])
        return root

    # ── the whole index
    def build(self) -> dict:
        r, f = self.r, self.f
        disks_out, floor = [], None
        lin_nodes = {}
        for disk in f.get("disks") or []:
            dn = self.linux_disk(disk)
            lin_nodes[disk["id"]] = dn
        self.worktree_nodes()
        win = f.get("windows")
        cnode = self.windows_disk(win) if win else None
        guest = lin_nodes.get("root")
        # the DGO's virtual disk on C: holds the guest's disk, and what it keeps beyond the guest's data
        if cnode is not None and guest is not None:
            v = self.nodes.get(node_id("win:vhdx"))
            gap = win.get("gap") or {}
            if v is not None:
                self.link(guest, v)
                # windows_disk.vhdx_gap: on C: the vhdx is the guest's used + ext4's own blocks + what was deleted inside
                # and never given back (the gap, DGO-3876)
                if gap.get("fs_overhead"):
                    self.link(self.add("fs:root", label="ext4's own (inode tables, journal)", kind="linux-system",
                                       bytes=int(gap["fs_overhead"]), owner={"type": "system"}), v)
                if gap.get("gap"):
                    self.link(self.add("held:root", label="held by the virtual disk", kind="held", bytes=int(gap["gap"]),
                                       owner={"type": "system"}), v)
        for disk in f.get("disks") or []:
            st = (f.get("stat") or {}).get(disk["id"]) or {}
            st_end = (f.get("stat_end") or {}).get(disk["id"]) or {}
            dn = lin_nodes[disk["id"]]
            unmeasured = self.unmeasured_linux(disk, dn, st, st_end)
            disks_out.append(self.disk_summary(disk["id"], disk["host_mount"], st, dn, unmeasured, st_end))
        if cnode is not None:
            c = win["c"]
            unmeasured = self.unmeasured_windows(win, cnode)
            cs = self.disk_summary("C", "C:", c, cnode, unmeasured)
            v = self.nodes.get(node_id("win:vhdx"))
            if v is not None:                    # the part of C:'s bar that is the DGO's own disk, by its kinds
                cs["office_disk"] = {"node": v["id"], "bytes": v["bytes"], "kinds": self.kinds_of(v)}
            disks_out.insert(0, cs)
        self.kept_up()
        self.outermost()
        floor_id = "C" if cnode is not None else self.floor_linux(f)
        for d in disks_out:
            d["floor"] = d["id"] == floor_id
            if d["floor"]:
                floor = d
        for n in self.nodes.values():
            n["children"].sort(key=lambda c: -self.nodes[c]["bytes"])
            if n.get("kind") in r.kinds:
                n["risk"] = (r.kinds[n["kind"]] or {}).get("risk")
                n["kept"] = (r.kinds[n["kind"]] or {}).get("kept")
        recs = self.recommendations()
        return {"version": 1, "generated_at": _iso(self.now), "host": f.get("hostname") or "", "floor": floor,
                "docker_root": r.docker, "checkout": r.checkout,
                "disks": disks_out, "recommendations": recs, "allowed_actions": sorted(self.allowed),
                # where the recipes, memories and schedules were read: apply reads them AGAIN before it removes anything
                "sources": {"homes": list(f.get("homes") or []), "claude_projects": list(f.get("claude_projects") or [])},
                "kinds": {k: {"he": v.get("he"), "en": v.get("en"), "red": bool(v.get("red"))} for k, v in r.kinds.items()},
                "nodes": self.nodes, "facts": f.get("notes") or {}}

    #: why a node is KEPT (not merely not acted on): what keeps it keeps every folder above it too
    KEEPING = ("protected", "in_use", "item_open", "item_unknown", "closed_recently", "engine_unread", "inside_kept")

    def kept_up(self) -> None:
        """A folder holding something kept is never offered: removing it would take what is inside — a protected path,
        a folder in use, an open item's worktree (the second reader: only `in_use` was carried up, by path)."""
        for n in list(self.nodes.values()):
            why = ("protected" if n.get("protected") else "in_use" if n.get("in_use") else
                   (n.get("withheld") or {}).get("why"))
            if why not in self.KEEPING:
                continue
            busy = why == "in_use" and all(u.get("why") == "written" for u in n.get("in_use") or [])
            p = n.get("parent")
            while p:
                up = self.nodes[p]
                if up["action"] != "none" and not (busy and up["action"] in self.BY_FILE):
                    up["action"], up["gain"] = "none", 0
                    up["withheld"] = {"why": "holds_kept", "node": n["id"], "because": why}
                p = up.get("parent")

    def outermost(self) -> None:
        """An offer inside a folder that is itself offered is the same bytes twice: the outer one stays (removing it
        takes the inner), the inner says where it went. Whatever keeps an inner folder (in use, protected, an open
        item) already took the outer one's offer away (kept_up)."""
        for n in self.nodes.values():
            if n["action"] == "none":
                continue
            p = n.get("parent")
            while p:
                up = self.nodes[p]
                if up["action"] != "none":
                    n["action"], n["gain"] = "none", 0
                    n["withheld"] = {"why": "inside", "node": up["id"]}
                    break
                p = up.get("parent")

    def floor_linux(self, f: dict) -> str:
        """Off WSL, the floor is the disk that holds the engine (where builds, images and volumes go)."""
        dk = self.r.docker
        best = "root"
        for d in f.get("disks") or []:
            m = d["host_mount"].rstrip("/")
            if m and (dk == m or dk.startswith(m + "/")) and len(m) >= len(best if best != "root" else ""):
                best = d["id"]
        return best

    def self_bytes(self, n: dict) -> int:
        return n["bytes"] - sum(self.nodes[c]["bytes"] for c in n["children"])

    def unmeasured_linux(self, disk: dict, dn: dict, st: dict, st_end: dict | None = None) -> list[dict]:
        r, f = self.r, self.f
        out = []
        used = st.get("used")
        dev = (f.get("devs") or {}).get(disk["id"])
        deleted = int((f.get("deleted") or {}).get(dev, 0)) if dev is not None else 0
        if deleted:
            out.append({"reason": "deleted-open", "bytes": deleted, "measured": True})
        unread = (f.get("unreadable") or {}).get(disk["id"]) or []
        if unread:
            out.append({"reason": "permission", "bytes": None, "count": len(unread), "paths": unread[:20]})
        procs = f.get("processes") or {}
        if procs.get("unreadable"):
            out.append({"reason": "processes", "bytes": None, "count": procs["unreadable"], "of": procs.get("total")})
        if used is not None:
            rest = used - dn["bytes"] - deleted
            # what the walk did not find is never one thing: open deleted files /proc did not show AND what the disk lost
            # while the walk ran — the deleted-open that WAS measured is its own row above. On the HP root's rest was
            # +3.39 GB «deleted-open» with 12 KB of it measured, after a take had rebuilt 55 images (DGO-4173)
            row = {"reason": "walk-rest" if rest >= 0 else "changed", "bytes": rest, "measured": False, "residual": True}
            end = (st_end or {}).get("used")
            if end is not None:
                row["used_end"] = end
                row["moved"] = end - used
            out.append(row)
        for u in out:
            u.update(r.unmeasured.get(u["reason"]) or {})
        return out

    def unmeasured_windows(self, w: dict, cnode: dict) -> list[dict]:
        r = self.r
        c = w["c"]
        at = float(w.get("survey_at") or 0)
        tops = sum(self.nodes[x]["bytes"] for x in cnode["children"])
        rest = c["used"] - tops
        # the rest of C: is never one thing: what the survey cannot read (system, shadow copies) AND what C: changed while
        # it walked and since — on the HP it walks 4.4 h, and C: moved 2.45 GB in the 9 minutes after one index (DGO-4071)
        if not w.get("rows"):
            reason = "no-survey"
        elif self.now - at > 86400:
            reason = "survey-age"
        else:
            reason = "survey-rest"
        out = []
        unread = [n["path"] for n in self.nodes.values() if n.get("disk") == "C" and n.get("unreadable")]
        if unread:
            out.append({"reason": "survey-unread", "bytes": None, "count": len(unread), "paths": unread[:20]})
        started = (w.get("facts") or {}).get("survey_started_at")
        out.append({"reason": reason, "bytes": rest, "measured": False, "residual": True, "survey_at": _iso(at or None),
                    "survey_started_at": _iso(started if isinstance(started, (int, float)) else None),
                    "notes": w.get("notes") or []})
        for u in out:
            u.update(r.unmeasured.get(u["reason"]) or {})
        return out

    def kinds_of(self, top: dict) -> dict[str, int]:
        """Bytes per kind under a node: each node's own part (what its children do not hold) to its kind."""
        out: dict[str, int] = {}
        stack = [top]
        while stack:
            n = stack.pop()
            stack.extend(self.nodes[c] for c in n["children"])
            if n is top or n.get("kind") == "disk":
                continue
            b = self.self_bytes(n)
            if b:
                out[n["kind"]] = out.get(n["kind"], 0) + b
        return out

    def disk_summary(self, did: str, label: str, st: dict, dn: dict, unmeasured: list[dict],
                     st_end: dict | None = None) -> dict:
        r = self.r
        kinds = self.kinds_of(dn)
        own = self.self_bytes(dn)
        if own > 0:
            kinds["other"] = kinds.get("other", 0) + own
        explained = sum(u["bytes"] for u in unmeasured if u.get("bytes") and u.get("measured"))
        residual = next((u["bytes"] for u in unmeasured if u.get("residual")), 0) or 0
        used = st.get("used") or 0
        end = (st_end or {}).get("used")
        measured = dn["bytes"] if did != "C" else sum(self.nodes[c]["bytes"] for c in dn["children"])
        val = measured + explained
        diff_start = (val - used) / used * 100 if used else 0.0
        # a walk reads the disk across its whole run, so what it adds up is right when it lies between df at its start and
        # df at its end; against the start alone a disk that moved while it walked reads as a wrong sum (DGO-4173)
        lo, hi = (min(used, end), max(used, end)) if end else (used, used)
        edge = lo if val < lo else hi if val > hi else None
        diff = (val - edge) / edge * 100 if edge else 0.0
        tol = r.s("sum_tolerance_pct", 1)
        free = st.get("free") or 0
        state = "red" if free < r.s("floor_gb", 20) * GIB else "orange" if free < r.s("warn_gb", 40) * GIB else "green"
        bar = [{"kind": k, "bytes": b, **r.words(k), "red": bool((r.kinds.get(k) or {}).get("red"))}
               for k, b in sorted(kinds.items(), key=lambda kv: -kv[1]) if b > 0]
        if residual > 0:
            bar.append({"kind": "unmeasured", "bytes": residual, **r.words("unmeasured")})
        bar.append({"kind": "free", "bytes": free, **r.words("free")})
        return {"id": did, "label": label, "node": dn["id"], "total": st.get("total"), "used": used, "free": free,
                "state": state, "measured": measured, "unmeasured": unmeasured, "kinds": kinds, "bar": bar,
                "sum": {"used": used, "used_end": end, "measured": measured, "explained": explained,
                        "diff_pct": round(diff, 3), "diff_start_pct": round(diff_start, 3),
                        "ok": abs(diff) <= tol, "tolerance_pct": tol}}

    def recommendations(self) -> list[dict]:
        """The offered items grouped by what they are, largest first: one card per group, its number measured."""
        r = self.r
        groups: dict[tuple, dict] = {}
        for n in self.nodes.values():
            if n["action"] == "none" or n["gain"] <= 0:
                continue
            k = (n["action"], n["kind"])
            g = groups.setdefault(k, {"action": n["action"], "kind": n["kind"], **r.words(n["kind"]), "gain": 0, "nodes": [],
                                      "risk": (r.kinds.get(n["kind"]) or {}).get("risk"),
                                      "kept": (r.kinds.get(n["kind"]) or {}).get("kept"),
                                      "red": bool((r.kinds.get(n["kind"]) or {}).get("red"))})
            g["gain"] += n["gain"]
            g["nodes"].append(n["id"])
        out = sorted(groups.values(), key=lambda g: -g["gain"])
        for g in out:
            g["nodes"].sort(key=lambda i: -self.nodes[i]["gain"])
            g["count"] = len(g["nodes"])
        return out


# ── gathering, and the run ─────────────────────────────────────────────────────────────────────────────────────────────
def gather(full: bool = False, survey: bool = False, api=None, now: float | None = None,
           rules_path: Path = RULES_PATH, cache_path: Path | None = None) -> tuple[Rules, dict]:
    now = time.time() if now is None else now
    doc = load_rules(rules_path)
    notes: dict[str, Any] = {"full": full}
    if api is None:
        try:
            import docker
            api = docker.from_env(timeout=120).api
        except Exception as e:
            notes["docker"] = str(e)[:200]
    dk = docker_facts(api, now) if api is not None else {"error": "no engine"}
    if dk.get("error"):
        notes["engine"] = dk["error"]          # said in the index: with no engine, nothing is offered (Builder.offer)
    checkout = host_of(DEPLOYMENT_PATH.rstrip("/"))
    rules = Rules(doc, checkout, dk.get("root") or "/var/lib/docker")
    try:
        mounts = parse_mountinfo(Path("/proc/self/mountinfo").read_text())
    except OSError:
        mounts = []
    disks, skip = find_disks(mounts)
    nm, herd = namer(DEPLOYMENT_PATH)
    ctrs = dk.get("containers") or []
    wts = worktrees(checkout, ctrs)
    extra = {w["host_path"] for w in wts if w["host_path"]}
    extra |= {m["source"] for c in ctrs for m in c["mounts"] if m["type"] == "bind" and m["source"]}
    cache = Cache(cache_path if cache_path is not None else DATA_DIR / "storage-cache.sqlite", full)
    walks, stat, stat_end, devs, unreadable, wstats = {}, {}, {}, {}, {}, {}
    try:
        for d in disks:
            st = statvfs(d["mount"])
            stat[d["id"]] = st or {}
            try:
                devs[d["id"]] = os.lstat(d["mount"]).st_dev
            except OSError:
                pass
            s: dict = {}
            t0 = time.time()
            walks[d["id"]] = walk(d["mount"], rules, cache, skip, now, extra, s)
            s["seconds"] = round(time.time() - t0, 1)
            stat_end[d["id"]] = statvfs(d["mount"]) or {}    # and again at its end: the sum is judged between the two
            unreadable[d["id"]] = s.pop("unreadable", [])
            wstats[d["id"]] = s
    finally:
        cache.close()
    notes["walk"] = wstats
    claude_projects = sorted({p for w in walks.values() for p in w if p.endswith("/.claude/projects")})
    homes = sorted({p for w in walks.values() for p in w if re.fullmatch(r"/home/[^/]+|/root", p)})
    procs = process_facts(HOST_ROOT + "/proc")
    named = file_tokens(list((rules.in_use or {}).get("named_by") or []), rules, homes, claude_projects)
    scheduled = file_tokens(list((rules.in_use or {}).get("scheduled") or []), rules, homes, claude_projects)
    win = windows_facts(POWER_DIR, now=now)
    if win is not None:
        if survey:
            notes["survey_asked"] = ask_survey(POWER_DIR, rules.s("survey_every_hours", 20), win.get("survey_at"), now)
        marker = (rules.in_use.get("windows_task_marker") or "").strip()
        win["markers"] = {}
        if marker:
            for row in win.get("rows") or []:
                p = str(row.get("path") or "").rstrip("\\")
                if not row.get("kind") and p.lower().startswith("c:\\users\\") and 3 <= p.count("\\") <= 6:
                    if marker_present(p, marker):
                        win["markers"][p.lower()] = True
    refs = set()
    for w in walks.values():
        for p in w:
            if any(p.startswith(root + "/") and "/" not in p[len(root) + 1:] for root in rules.item_roots):
                m = rules.item_name.match(p.rsplit("/", 1)[-1])
                if m:
                    refs.add((m.group("project"), int(m.group("number"))))
    for wt in wts:
        m = rules.item_name.match(wt["name"])
        if m:
            refs.add((m.group("project"), int(m.group("number"))))
    plane = plane_states(api, refs)
    notes["plane"] = {"asked": len(refs), "answered": len(plane)}
    pruned = dk.get("prune") or {}
    prune_remove, prune_keep = pruned.get("remove") or [], pruned.get("keep") or []
    if pruned.get("error"):
        notes["prune"] = pruned["error"]
    facts = {"disks": disks, "stat": stat, "stat_end": stat_end, "walks": walks, "devs": devs, "unreadable": unreadable,
             "docker": dk, "namer": nm, "herd": herd, "worktrees": wts, "process_tokens": procs["tokens"],
             "deleted": procs["deleted"], "processes": {"total": procs["total"], "unreadable": procs["unreadable"]},
             "named": named, "scheduled": scheduled, "windows": win, "plane": plane,
             "moves": move_records(DEPLOYMENT_PATH.rstrip("/")), "homes": homes, "claude_projects": claude_projects,
             "prune_remove": prune_remove, "prune_keep": prune_keep,
             "actions_env": os.getenv("MACHINE_STORAGE_ACTIONS", ""), "hostname": _hostname(), "notes": notes}
    return rules, facts


def move_records(checkout: str) -> dict:
    """The data move's record of each volume it moved, or tried to (data/.moves/<app>/<store>.json, written by
    platform/manager/datahome.py, DGO-2019): volume name → {app, to, state, at, verified}."""
    out: dict = {}
    for f in sorted(Path(checkout, "data", ".moves").glob("*/*.json")):
        if f.parent.name in ("aside", "wait"):
            continue
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        vol = str(rec.get("volume") or "")
        if not vol:
            continue
        state = "failed" if rec.get("failed_at") else "moved" if rec.get("moved_at") else "pending"
        out[vol] = {"app": str(rec.get("app") or f.parent.name), "to": str(rec.get("store") or ""), "state": state,
                    "at": rec.get("moved_at") or rec.get("failed_at"), "verified": bool(rec.get("verified"))}
    return out


def _hostname() -> str:
    try:
        return Path(HOST_ROOT + "/etc/hostname").read_text().strip()
    except OSError:
        return os.uname().nodename


def write_atomic(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def main(argv: list[str]) -> int:
    full = "--full" in argv
    survey = "--survey" in argv or full
    out = DATA_DIR / "storage-index.json"
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1])
    t0 = time.time()
    rules, facts = gather(full=full, survey=survey)
    idx = Builder(rules, facts, time.time()).build()
    idx["seconds"] = round(time.time() - t0, 1)
    # when the last pass that stat'ed every file was: the nightly one is due by it
    prev = {}
    try:
        prev = json.loads(out.read_text(encoding="utf-8")) if str(out) != "-" else {}
    except (OSError, ValueError):
        pass
    idx["last_full_at"] = idx["generated_at"] if full else prev.get("last_full_at")
    if str(out) == "-":
        json.dump(idx, sys.stdout, ensure_ascii=False)
    else:
        write_atomic(out, idx)
        floor = idx.get("floor") or {}
        print(json.dumps({"out": str(out), "seconds": idx["seconds"], "nodes": len(idx["nodes"]),
                          "floor": {k: floor.get(k) for k in ("id", "free", "used", "state")},
                          "sums": {d["id"]: d["sum"] for d in idx["disks"]}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
