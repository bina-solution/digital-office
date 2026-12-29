"""storage_apply — a cleanup planned and done from the storage index, measured on the disk that runs out (DGO-4073).

    plan(index, ids, allowed)          what the selection frees, its risk and what is kept — nothing is done
    vet(node, allowed)                 None when the node may be acted on, else why not (the plan's and apply's one test)
    Applier(ctx).run(index, ids, by)   the selection done: every node vetted again, then looked at AGAIN on the disk
                                       just before it goes, then the action; the floor disk measured before and after —
                                       on WSL after the guest's trim, which is when a delete in the DGO reaches C: — and
                                       one line appended to the history

Only the actions storage-rules.yaml declares, and of those the ones this office allows (MACHINE_STORAGE_ACTIONS), are
ever run; anything else is refused and nothing is done. A selection with one refused node is refused whole: the plan
said what would happen, and apply does exactly that or nothing.

The last look (the second readers, 2026-12-23) — taken before the first item and again before every next one:
- the engine must answer: what containers mount is otherwise unknown;
- the recipes, memories and schedules are read again (an index may be a day old), with the locked worktrees, and so are
  the host's command lines (a script run from a folder is not held open);
- what every process holds — its folder, its program, its open files, its mapped files — is read by a one-shot
  container in the host's process namespace (ptrace, to read only, AppArmor's confinement lifted for it alone; no
  network, nothing mounted, seconds), as (device, inode): a namespace's path names nothing outside it, an inode is the
  file itself. A process it could not read refuses the job — never «nothing seen, so nothing held»;
- each folder is the same folder (device and inode, as the index saw it), no link is on its way, it lies on C: and no
  other drive, no protect rule names it or anything in it, it is walked again entry by entry (written in the last
  day: it stays), and nothing a process holds is in it.

How each action acts — never forced, never wider than its node:
    image_remove         the engine removes the image (refused by it while a container holds it); prune.py's own rule
                         is asked again first, so each app's newest rollback tag is never the one taken
    build_cache_prune    `docker builder prune --filter until=<build_cache_days>`
    container_tmp_clean  inside the running container, the regular files under /tmp this app chose from the outside
                         (its top layer): old by both their times, held by nobody and in no folder a process is in, not
                         a lock, a pid or a socket, not under a hidden /tmp/.X* folder, not in a worktree — each one's
                         age checked again as it goes. (A process in that container could swap a folder on the way for
                         a link between the choice and the `find`; what it reaches is still that container's own files)
    volume_remove        the engine removes the volume (refused by it while a container mounts it)
    dir_remove           a one-shot container of machine's own image, with no network and only the folder's PARENT
                         mounted: `rm -rf --one-file-system -- /w/<name>`. machine itself sees the host read-only, and
                         keeps it so (dgo-security.md §3.2: its host mount should shrink, not grow)
    sessions_archive     the same one-shot container: `gzip -9` of exactly the conversation files this app chose, each
                         old by both its times and held by nobody, each one's age checked again as it goes (not on C:)
"""
from __future__ import annotations

import json
import os
import re
import stat
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import storage_index as si

ACTIONS = ("image_remove", "build_cache_prune", "container_tmp_clean", "volume_remove", "dir_remove", "sessions_archive")
#: the actions that take what a build may be about to use: they wait for the heavy-work slot, as prune.py does
HEAVY = {"image_remove", "build_cache_prune"}
#: the actions that look at the host's folders first
LOOK = {"dir_remove", "sessions_archive"}
#: an action that works file by file, by each file's own age: its folder being written is what it is for
BY_FILE = ("sessions_archive",)
#: how many files one command names (a command line is bounded; 400 paths of a few hundred bytes are far inside it)
CHUNK = 400

#: (dev, ino) of every process's folder, program, open and mapped files, each once; `C <path>` each folder a process is
#: in, as it names it; `U <pid>` for one whose look the kernel refused; last `END <ids> <cwds> <unread>`, so an output
#: cut short is known. A process that ended meanwhile is no refusal; nor is a file on a FUSE mount its owner alone may
#: enter (root's stat is refused there, its link is readable): such a mount is never inside a folder this removes — the
#: walk refuses at its mount point. Run with the host's pid namespace, CAP_SYS_PTRACE and AppArmor unconfined, in a
#: one-shot container (Applier.open_files).
OPEN_FILES = """import os
GONE = (FileNotFoundError, ProcessLookupError)
ids, cwds, unread = set(), set(), []
for p in os.listdir('/proc'):
    if not p.isdigit():
        continue
    b = '/proc/' + p + '/'
    try:
        fds = os.listdir(b + 'fd')
    except GONE:
        continue
    except OSError:
        unread.append(p)
        continue
    bad = False
    for n in ['cwd', 'exe'] + ['fd/' + f for f in fds]:
        try:
            s = os.stat(b + n)
        except GONE:
            continue
        except PermissionError:
            try:
                os.readlink(b + n)
            except GONE:
                pass
            except OSError:
                bad = True
            continue
        except OSError:
            bad = True
            continue
        ids.add((s.st_dev, s.st_ino))
    try:
        cwds.add(os.readlink(b + 'cwd'))
    except GONE:
        pass
    except OSError:
        bad = True
    try:
        with open(b + 'maps') as f:
            for line in f:
                x = line.split()
                if len(x) >= 6 and x[4] != '0':
                    ma, mi = x[3].split(':')
                    ids.add((os.makedev(int(ma, 16), int(mi, 16)), int(x[4])))
    except GONE:
        pass
    except OSError:
        bad = True
    if bad:
        unread.append(p)
cwds = [c for c in cwds if c.isprintable()]
for d, i in ids:
    print(d, i)
for c in cwds:
    print('C', c)
for p in unread:
    print('U', p)
print('END', len(ids), len(cwds), len(unread))
"""


class Refused(Exception):
    def __init__(self, status: int, detail: Any):
        super().__init__(str(detail))
        self.status, self.detail = status, detail


def vet(n: dict | None, allowed: set[str]) -> str | None:
    """Why this node may NOT be acted on, or None. Order matters only for the words: any one is enough."""
    if n is None:
        return "unknown_node"
    a = n.get("action") or "none"
    if a == "none":
        return (n.get("withheld") or {}).get("why") or "no_action"
    if a not in ACTIONS or a not in allowed:
        return "not_allowed"
    if n.get("protected"):
        return "protected"
    if [u for u in n.get("in_use") or [] if not (a in BY_FILE and u.get("why") == "written")]:
        return "in_use"
    return None


def plan(index: dict, ids: list[str], allowed: set[str] | None = None) -> dict:
    """{"items": [...], "gain", "refused", "floor": {free_before, free_after_estimate}} — nothing is done."""
    nodes = index.get("nodes") or {}
    allowed = set(index.get("allowed_actions") or []) if allowed is None else allowed
    items, gain, refused = [], 0, []
    for i in dict.fromkeys(ids or []):
        n = nodes.get(i)
        why = vet(n, allowed)
        row = {"id": i, "ok": why is None}
        if n is not None:
            row.update(label=n.get("label"), path=n.get("path"), kind=n.get("kind"), action=n.get("action"),
                       gain=n.get("gain", 0) if why is None else 0, risk=n.get("risk"), kept=n.get("kept"),
                       owner=n.get("owner"), in_use=n.get("in_use") or [], estimated=bool(n.get("gain_estimated")))
        if why:
            row["why"] = why
            refused.append(i)
        else:
            gain += n.get("gain", 0)
        items.append(row)
    floor = index.get("floor") or {}
    free = floor.get("free")
    return {"items": items, "gain": gain, "refused": refused, "ok": bool(items) and not refused,
            "floor": {"id": floor.get("id"), "label": floor.get("label"), "free_before": free,
                      "free_after_estimate": (free + gain) if free is not None else None},
            "index_at": index.get("generated_at")}


# ── the trim that gives a VM's deletes back to its host ───────────────────────────────────────────────────────────────
#: the two sides that answer data/power/fstrim.request — the first to see it takes it: the guest's pass
#: (scripts/wsl/guest-trim.sh: guest-trim.json, `at` when it ended) and Windows' keepalive
#: (scripts/windows/platform-disk-trim.ps1: fstrim.json, `last_started`, done once `running` is false). On 2026-12-24
#: Windows took it, and a wait on guest-trim.json alone ran its whole 420 s and said «no trim» of one that had run.
TRIM_ANSWERS = (("guest-trim.json", "at", "guest"), ("fstrim.json", "last_started", "windows"))


def _trim_doc(power_dir: Path, name: str, key: str) -> tuple[Any, dict]:
    try:
        doc = json.loads((power_dir / name).read_text())
        return (doc.get(key), doc) if isinstance(doc, dict) else (None, {})
    except (OSError, ValueError):
        return None, {}


def trim_marks(power_dir: Path, tries: int = 3, pause_s: float = 1.0) -> dict[str, Any]:
    """Each side's last answer, read BEFORE the request is written: a new answer is one that differs from it. Never a
    comparison of times — Windows writes whole seconds by its own clock, the guest a float by its own. A file there
    that does not parse is read again (Windows replaces fstrim.json across \\\\wsl$: a moment can hold half of it)."""
    out: dict[str, Any] = {}
    for name, key, _by in TRIM_ANSWERS:
        for i in range(tries):
            v, doc = _trim_doc(power_dir, name, key)
            if doc or not (power_dir / name).exists():
                break
            if i + 1 < tries:
                time.sleep(pause_s)
        out[name] = v
    return out


def trim_answer(power_dir: Path, marks: dict[str, Any]) -> dict | None:
    """The trim that answered THIS request since `marks` were read: `why: asked`, which both sides write only when they
    took the request themselves — a pass that was already trimming for its own reason is not it. Which side, its exit
    and when; None while none has, and while one is still running."""
    for name, key, by in TRIM_ANSWERS:
        v, doc = _trim_doc(power_dir, name, key)
        if v and v != marks.get(name) and doc.get("why") == "asked" and doc.get("running") is not True:
            try:
                at = si._iso(float(v))
            except (TypeError, ValueError, OverflowError, OSError):
                at = None
            return {"by": by, "exit": doc.get("exit"), "at": at}
    return None


# ── where a node is ──────────────────────────────────────────────────────────────────────────────────────────────────
def is_windows(path: str) -> bool:
    return re.match(r"^[A-Za-z]:\\", path or "") is not None


def _c_rest(path: str) -> str:
    """The part after `C:\\` — C: only: this computer's bridge is to C:, and no other drive is ever acted on."""
    if not re.match(r"^[Cc]:\\", path or ""):
        raise Refused(400, f"refused: {path} is not on C:")
    return path[3:].replace("\\", "/")


def windows_seen(path: str) -> str:
    return f"{si.HOST_ROOT}/{si.WINDOWS_DRIVE}/" + _c_rest(path)


def windows_host(path: str) -> str:
    return "/" + si.WINDOWS_DRIVE + "/" + _c_rest(path)


def seen_path(path: str) -> str:
    return windows_seen(path) if is_windows(path) else si.seen_of(path)


def holds(seen: str, ids: set, protect: list, to_rule: Callable[[str], str], fresh_after: float | None,
          limit: int | None = None) -> str | None:
    """Why the folder at `seen` must stay, walked once, entry by entry, with nothing kept in memory: an entry written
    after `fresh_after` (the later of its mtime and ctime), one a process holds (by device and inode), one a protect
    rule names (each entry's path as the rules spell it: `to_rule`), a part that cannot be read, or past `limit`."""
    try:
        st0 = os.lstat(seen)
    except OSError:
        return "gone"
    if (st0.st_dev, st0.st_ino) in ids:
        return "process"
    if fresh_after is not None and max(st0.st_mtime, st0.st_ctime) >= fresh_after:
        return "written"
    count, stack = 0, [seen]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    count += 1
                    if limit is not None and count > limit:
                        return "too_large"
                    try:
                        st = e.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    except OSError:
                        return "unreadable"
                    if (st.st_dev, st.st_ino) in ids:
                        return "process"
                    if fresh_after is not None and max(st.st_mtime, st.st_ctime) >= fresh_after:
                        return "written"
                    if protect:
                        rp = to_rule(e.path)
                        if any(rx.match(rp) for rx in protect):
                            return "protected_inside"
                    if stat.S_ISDIR(st.st_mode) and st.st_dev == st0.st_dev:
                        stack.append(e.path)             # rm --one-file-system does not cross into a mount either
        except FileNotFoundError:
            continue
        except OSError:
            return "unreadable"
    return None


def _windows_rule(seen: str) -> str:
    """A path this container sees under C:'s bridge, as the rules spell it (C:\\Users\\…)."""
    base = f"{si.HOST_ROOT}/{si.WINDOWS_DRIVE}"
    return "C:\\" + seen[len(base) + 1:].replace("/", "\\")


# ── the look just before acting ───────────────────────────────────────────────────────────────────────────────────────
def recheck_path(n: dict, rules: si.Rules, now: float, ctrs: list[dict], held: list, look: dict | None) -> str | None:
    """A folder about to go, looked at on the disk again — None when nothing holds it, else why it stays. `look`:
    {"ids": {(dev, ino)} or None (unread), "cwds": [...], "tokens": {host path: who}} as Applier.look_now read it, or
    None (nothing read)."""
    path = n.get("path") or ""
    if not path:
        return "no_path"
    win = is_windows(path)
    try:
        seen = seen_path(path)
    except Refused:
        return "not_on_c"
    # every folder on the way is the folder it says: an absolute link above it would point into THIS container's own
    # root, while the engine binds the host's (the second reader) — asked first, before anything follows a link
    if os.path.realpath(seen) != os.path.normpath(seen):
        return "link_in_path"
    try:
        st = os.lstat(seen)
    except OSError:
        return "gone"
    if not stat.S_ISDIR(st.st_mode):
        return "not_a_folder"
    if rules.protected(path, windows=win):
        return "protected"
    if not win:
        fid = n.get("fid")
        if not fid:
            return "no_identity"             # an index older than this check: measure again
        if [st.st_dev, st.st_ino] != list(fid):
            return "replaced"                # another folder by this name since the index: nothing it said holds
    # held by name: a memory, a recipe, a schedule or a locked worktree (read now), a command line
    names = [path.rstrip("\\/")] + ([windows_host(path).rstrip("/")] if win else [])
    if win:
        names = [x.lower() for x in names]
    named = [(t, "held: " + why) for t, why in held or []]
    named += [(t, "process: " + who) for t, who in ((look or {}).get("tokens") or {}).items()]
    for t, why in named:
        t = t.rstrip("/\\")
        t = t.lower() if win else t
        if any(t == p or t.startswith(p + "/") or t.startswith(p + "\\") for p in names):
            return why[:200]
    by_file = n.get("action") in BY_FILE
    fresh = None if by_file else now - rules.s("fresh_hours", 24) * 3600
    if win:
        # on C: no container mounts and no process of ours holds a file; the one walk through the bridge says written,
        # unreadable, and whether a protect rule names a file inside (another distro's ext4.vhdx in a «-backup» folder)
        return holds(seen, set(), [rx for sep, rx, _o, _w in rules.protect if sep == "\\"], _windows_rule, fresh)
    p = path.rstrip("/")
    for c in ctrs:
        for m in c.get("mounts") or []:
            src = (m.get("source") or "").rstrip("/")
            if not src:
                continue
            if src == p or src.startswith(p + "/"):
                return "mounted"
            if m.get("type") == "volume" and p.startswith(src + "/") and not by_file:
                return "mounted"             # inside a volume a container mounts
    ids: set = set()
    if not by_file:
        if not look or look.get("ids") is None:
            return "processes_unread"
        ids = look["ids"]
    return holds(seen, ids, [rx for sep, rx, _o, _w in rules.protect if sep == "/"], si.host_of, fresh)


def chosen_files(seen: str, older_than: float, pattern: str | None, held_ids: set, by_dev: bool,
                 skip: Callable[[str], bool] | None = None) -> tuple[list[str], int]:
    """([relative path], bytes) of the regular files under `seen` old by both their times, named by `pattern`, that no
    process holds and that lie in no folder a process holds (by (dev, ino), or by inode alone across an overlay: then a
    match elsewhere only keeps a file)."""
    out, total = [], 0
    rx = re.compile(pattern) if pattern else None
    base = seen.rstrip("/")
    stack = [base]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    rel = e.path[len(base) + 1:]
                    if "\n" in rel or (skip and skip(rel)):
                        continue
                    if ((st.st_dev, st.st_ino) if by_dev else st.st_ino) in held_ids:
                        continue                 # held, and if a folder (someone's working folder) all that is in it
                    if stat.S_ISDIR(st.st_mode):
                        stack.append(e.path)
                        continue
                    if not stat.S_ISREG(st.st_mode) or max(st.st_mtime, st.st_ctime) >= older_than:
                        continue
                    if rx and not rx.fullmatch(e.name):
                        continue
                    out.append(rel)
                    total += st.st_blocks * 512
        except OSError:
            continue
    return sorted(out), total


def _tmp_skip(keep: list[str]) -> Callable[[str], bool]:
    """What a /tmp clean never takes: anything under a hidden top-level folder (X11's sockets and locks, ICE, fonts),
    a lock, a pid or a socket file by its name, every path a worktree holds and every folder a process is in."""
    keep_rel = [k[len("/tmp/"):].rstrip("/") for k in keep if k.startswith("/tmp/") and len(k) > len("/tmp/")]

    def skip(rel: str) -> bool:
        if rel.startswith("."):
            return True
        name = rel.rsplit("/", 1)[-1]
        if name.endswith((".lock", "-lock", ".pid", ".sock", ".socket")):
            return True
        return any(rel == k or rel.startswith(k + "/") for k in keep_rel)
    return skip


# ── the doing ─────────────────────────────────────────────────────────────────────────────────────────────────────────
class Applier:
    """ctx: api (docker's low-level client), rules (si.Rules), image (machine's own image id), heavy() → the slot,
    floor() → the floor disk's free bytes now, trim() → True once the guest's trim has run (WSL; else None), history
    (a Path), now (callable), report(dict) (progress), keep_tmp (paths a /tmp clean leaves)."""

    def __init__(self, ctx: dict):
        self.c = ctx
        self.now: Callable[[], float] = ctx.get("now") or time.time
        self.layers: dict[str, list] = {}

    @staticmethod
    def needs_look(n: dict) -> bool:
        return n["action"] in LOOK | {"container_tmp_clean"} and not is_windows(n.get("path") or "")

    def run(self, index: dict, ids: list[str], by: dict, allowed: set[str]) -> dict:
        nodes = index.get("nodes") or {}
        p = plan(index, ids, allowed)
        if not p["items"]:
            raise Refused(400, "nothing was selected — nothing was done")
        if p["refused"]:
            raise Refused(403, {"error": "refused — nothing was done", "items": [x for x in p["items"] if not x["ok"]]})
        sel = [nodes[x["id"]] for x in p["items"]]
        if any(n["action"] in HEAVY for n in sel):
            self.heavy_free()
        api, rules = self.c["api"], self.c["rules"]
        # the last look, all of it before anything is done
        d = si.docker_facts(api) if api is not None else {"error": "no engine"}
        if d.get("error"):
            raise Refused(503, f"the engine did not answer ({str(d['error'])[:120]}): what is mounted is unknown — "
                               "nothing was done")
        ctrs = d.get("containers") or []
        self.layers = {c["id"]: c.get("layers") or [] for c in ctrs}
        held: list = []
        if any(n["action"] in LOOK for n in sel):
            src = index.get("sources")
            if not isinstance(src, dict):
                raise Refused(409, "the index does not say where its memories were read (it is older than this "
                                   "apply) — measure again first; nothing was done")
            held = si.held_now(rules, list(src.get("homes") or []), list(src.get("claude_projects") or []), ctrs)
        # command lines for every folder action (C: too: a host process may run a script from there); what processes
        # hold only where it can be asked (the guest's folders, a container's /tmp)
        look = (self.look_now(any(self.needs_look(n) for n in sel))
                if any(n["action"] in LOOK | {"container_tmp_clean"} for n in sel) else None)
        job = {"id": uuid.uuid4().hex[:12], "at": si._iso(self.now()), "by": by, "index_at": index.get("generated_at"),
               "floor": {"id": p["floor"]["id"], "label": p["floor"]["label"]}, "expected": p["gain"], "items": []}
        job["floor"]["free_before"] = self.c["floor"]()
        guest = False
        stop = None
        for i, n in enumerate(sel):
            row = {"id": n["id"], "label": n.get("label"), "path": n.get("path"), "action": n["action"],
                   "expected": n.get("gain", 0)}
            if stop:
                row.update(result="refused", why=stop)
                job["items"].append(row)
                continue
            self.report(job, row, "running")
            try:
                if i and (n["action"] in LOOK or n["action"] in ("container_tmp_clean", "volume_remove")):
                    # the look again: the one before may be minutes old by now (a rm, a trim)
                    try:
                        ctrs = self.containers_now()
                        if n["action"] != "volume_remove":
                            look = self.look_now(self.needs_look(n))
                    except Refused as e:
                        stop = "the last look could not be taken again — nothing more was done: " + str(e.detail)[:200]
                        row.update(result="refused", why=stop)
                        job["items"].append(row)
                        continue
                if n["action"] in LOOK:
                    why = recheck_path(n, rules, self.now(), ctrs, held, look)
                    if why:
                        row.update(result="skipped", why=why)
                        job["items"].append(row)
                        continue
                row.update(getattr(self, n["action"])(n, ctrs, look))
                row.setdefault("result", "done")
                if not is_windows(n.get("path") or ""):
                    guest = True
            except Refused as e:
                row.update(result="refused", why=str(e.detail)[:300])
            except Exception as e:  # one item that fails never stops the rest; it is said
                row.update(result="failed", why=str(e)[:300])
            job["items"].append(row)
        # what reached the disk that runs out: on WSL a delete in the DGO comes back to C: once the guest trims
        try:
            trim = self.c.get("trim")
            got = trim() if (trim and guest) else None
            # after a trim that WORKED; which side answered, and its exit, is kept beside it: a failed one is said
            if isinstance(got, dict):
                job["floor"]["after_trim"] = got.get("exit") == 0
                job["floor"]["trim"] = got
            else:
                job["floor"]["after_trim"] = bool(got) if got is not None else None
            job["floor"]["free_after"] = self.c["floor"]()
        except Exception as e:   # what was done stays said: the measure failing is one more fact, not the job's end
            job["floor"]["error"] = str(e)[:200]
        fb, fa = job["floor"].get("free_before"), job["floor"].get("free_after")
        job["freed"] = (fa - fb) if (fa is not None and fb is not None) else None
        job["done_at"] = si._iso(self.now())
        if job["freed"] is not None and job["freed"] < 0.5 * job["expected"]:
            job["short"] = ("less came back than expected: the disk is shared with everything else that writes, and on a "
                            "VM a delete returns only through the trim")
        try:
            self.record(job)
        except OSError as e:
            job["history_error"] = str(e)[:200]
        return job

    def heavy_free(self) -> None:
        """Refused while the heavy-work slot is held or cannot be read: a build may be using these images."""
        heavy = (self.c.get("heavy") or (lambda: {"held": False}))()
        if heavy.get("held") or (heavy.get("held") is None and "no heavy-work slot" not in str(heavy.get("why"))):
            raise Refused(409, f"the heavy-work slot is held or cannot be read ({heavy.get('holder') or heavy.get('why') or 'no answer'}): "
                               "a build may be using these images — nothing was done")

    def report(self, job: dict, row: dict, state: str) -> None:
        cb = self.c.get("report")
        if cb:
            cb({**job, "current": {**row, "state": state}})

    def record(self, job: dict) -> None:
        h: Path | None = self.c.get("history")
        if h is None:
            return
        h.parent.mkdir(parents=True, exist_ok=True)
        with h.open("a", encoding="utf-8") as f:
            f.write(json.dumps(job, ensure_ascii=False) + "\n")

    def containers_now(self) -> list[dict]:
        """The containers and their mounts as the engine says now (its list: one call), their layers as read before."""
        try:
            cs = self.c["api"].containers(all=True) or []
        except Exception as e:
            raise Refused(503, f"the engine did not answer ({str(e)[:120]})")
        return [{"id": c.get("Id"), "name": ((c.get("Names") or ["?"])[0]).lstrip("/"), "state": c.get("State") or "",
                 "layers": self.layers.get(c.get("Id"), []),
                 "mounts": [{"type": m.get("Type"), "name": m.get("Name") or "", "source": m.get("Source") or "",
                             "dest": m.get("Destination") or ""} for m in c.get("Mounts") or []]} for c in cs]

    def look_now(self, with_open: bool = True) -> dict:
        """What the host's command lines name, and — `with_open` — what every process holds (open_files); without it
        "ids" is None: unread, never «nothing held»."""
        look = self.open_files() if with_open else {"ids": None, "cwds": []}
        look["tokens"] = si.process_facts(si.HOST_ROOT + "/proc").get("tokens") or {}
        return look

    def open_files(self) -> dict:
        """{"ids": {(dev, ino)}, "cwds": [...]} of what every process on the host holds now, or Refused: what cannot be
        seen is never guessed, and an answer without its END line (cut short) is no answer."""
        out = self._oneshot(None, ["python", "-c", OPEN_FILES], timeout=120, want_out=True,
                            extra={"pid_mode": "host", "cap_add": ["SYS_PTRACE"], "security_opt": ["apparmor=unconfined"]})
        if out.get("exit"):
            raise Refused(503, f"the processes could not be read ({out.get('why') or out.get('exit')}) — nothing was done")
        ids, cwds, unread, end = set(), [], 0, None
        for line in (out.get("stdout") or "").split("\n"):      # the script's own line end, nothing else
            if not line:
                continue
            if line.startswith("C "):
                cwds.append(line[2:])
                continue
            f = line.split()
            if len(f) == 2 and f[0] == "U":
                unread += 1
            elif len(f) == 4 and f[0] == "END" and all(x.isdigit() for x in f[1:]):
                end = tuple(int(x) for x in f[1:])
            elif len(f) == 2 and f[0].isdigit() and f[1].isdigit():
                ids.add((int(f[0]), int(f[1])))
        if end != (len(ids), len(cwds), unread):
            raise Refused(503, f"the look's answer is not whole (it said {end}, {(len(ids), len(cwds), unread)} were "
                               "read) — nothing was done")
        if unread:
            raise Refused(503, f"{unread} processes could not be read: what they hold is unknown — nothing was done")
        if not ids:
            raise Refused(503, "no process was seen: the look did not work — nothing was done")
        return {"ids": ids, "cwds": cwds}

    # each action: the node, the containers as they are now, what is held → {"result", …}
    def image_remove(self, n: dict, ctrs, look) -> dict:
        import prune
        api = self.c["api"]
        iid = n["key"].split(":", 1)[1]
        every = api.containers(all=True) or []
        remove, _keep = prune.plan(api.images() or [], [c for c in every if not prune.leftover(c)], self.now())
        hit = next((r for r in remove if r["id"] == iid), None)
        if hit is None:
            raise Refused(409, "the image is no longer one prune.py would remove (a container, a rollback tag, or new)")
        said = prune._remove(api, hit)
        return {"result": "done" if any("Deleted" in x for x in said if isinstance(x, dict)) else "untagged", "engine": said[:5]}

    def build_cache_prune(self, n: dict, ctrs, look) -> dict:
        days = self.c["rules"].s("build_cache_days", 7)
        res = self.c["api"].prune_builds(filters={"until": f"{int(days * 24)}h"}) or {}
        return {"engine_reclaimed": res.get("SpaceReclaimed"), "records": len(res.get("CachesDeleted") or [])}

    def volume_remove(self, n: dict, ctrs, look) -> dict:
        name = n.get("volume") or ""
        if not name:
            raise Refused(400, "not a volume")
        if any(m.get("type") == "volume" and m.get("name") == name for c in ctrs for m in c.get("mounts") or []):
            raise Refused(409, "a container mounts it now")
        self.c["api"].remove_volume(name)          # never forced: the engine refuses one in use
        return {}

    def container_tmp_clean(self, n: dict, ctrs, look) -> dict:
        api, rules = self.c["api"], self.c["rules"]
        name = (n.get("owner") or {}).get("container") or n.get("label")
        c = next((x for x in ctrs if x["name"] == name), None)
        if c is None or c["state"] != "running":
            raise Refused(409, f"{name} is not running")
        upper = (c.get("layers") or [""])[0]
        if not upper or not re.fullmatch(r"[0-9a-f]{16,128}", upper):
            raise Refused(409, f"{name}'s own layer is not known — nothing was done")
        if not look or look.get("ids") is None:
            raise Refused(503, "what is held could not be read — nothing was done")
        seen = si.seen_of(f"{rules.docker}/overlay2/{upper}/diff/tmp")
        minutes = int(rules.s("temp_days", 2) * 1440)
        # chosen from the outside, in the container's own layer: a held file is known by its inode (through the
        # overlay the device differs, so a match by inode alone — one elsewhere only keeps a file, never takes one);
        # a folder some process is in, and a path a command line names (a script read once and closed), by the name
        # it gives (in its own namespace: a same name elsewhere only keeps)
        keep = (list(self.c.get("keep_tmp") or []) + [x for x in look.get("cwds") or [] if x.startswith("/tmp/")]
                + [t for t in look.get("tokens") or {} if t.startswith("/tmp/")])
        files, size = chosen_files(seen, self.now() - minutes * 60, None, {i for _d, i in look.get("ids") or set()},
                                   False, _tmp_skip(keep))
        removed, codes = 0, []
        for i in range(0, len(files), CHUNK):
            part = ["/tmp/" + f for f in files[i:i + CHUNK]]
            # inside the container, each one's age is asked again as it goes: a file written since stays
            cmd = ["find", *part, "-maxdepth", "0", "-type", "f", "-mmin", f"+{minutes}", "-cmin", f"+{minutes}",
                   "-delete", "-print"]
            ex = api.exec_create(c["id"], cmd, user="root")
            out = api.exec_start(ex["Id"]) or b""
            codes.append((api.exec_inspect(ex["Id"]) or {}).get("ExitCode"))
            removed += sum(1 for x in out.decode("utf-8", "replace").splitlines() if x.startswith("/tmp/"))
        # what kept files back is said: a process in /tmp/claude-1000 keeps all of it, and that is why less came back
        res = {"chosen": len(files), "chosen_bytes": size, "removed": removed,
               "kept_under": sorted({k.rstrip("/") for k in keep if k.startswith("/tmp/")})[:20]}
        if any(x not in (0, None) for x in codes):
            res["result"] = "partial"
            res["why"] = "find answered " + ",".join(str(x) for x in codes if x not in (0, None))
        return res

    def _oneshot(self, parent_host: str | None, cmd: list[str], extra: dict | None = None, timeout: float | None = None,
                 want_out: bool = False) -> dict:
        """A container of machine's own image, no network, only `parent_host` mounted (rw) at /w (or nothing), root,
        removed after."""
        api = self.c["api"]
        image = self.c["image"]
        binds = {parent_host: {"bind": "/w", "mode": "rw"}} if parent_host else {}
        hc = api.create_host_config(binds=binds, network_mode="none", mem_limit="256m", nano_cpus=500_000_000,
                                    **(extra or {}))
        ct = api.create_container(image, command=cmd, user="0", host_config=hc, network_disabled=True,
                                  labels={"binaos.storage-apply": "DGO-4073", "com.docker.compose.oneoff": "True"},
                                  entrypoint=[])
        stdout = ""
        try:
            api.start(ct["Id"])
            res = api.wait(ct["Id"], timeout=timeout or self.c.get("oneshot_timeout", 3600))
            logs = (api.logs(ct["Id"]) or b"").decode("utf-8", "replace")
            if want_out:
                stdout = (api.logs(ct["Id"], stdout=True, stderr=False) or b"").decode("utf-8", "replace")
        finally:
            try:
                api.remove_container(ct["Id"], force=True)
            except Exception:
                pass
        code = (res or {}).get("StatusCode")
        return {"exit": code, **({"stdout": stdout} if want_out else {}),
                **({"result": "failed", "why": logs.strip()[-300:]} if code else {})}

    def _parent_and_name(self, n: dict) -> tuple[str, str]:
        path = n.get("path") or ""
        host = windows_host(path) if is_windows(path) else path
        parent, _, name = host.rstrip("/").rpartition("/")
        if not parent or not name or name in (".", "..") or "/" in name or parent.count("/") < 1:
            raise Refused(400, f"refused: {path} is not a folder this may remove")
        return parent, name

    def dir_remove(self, n: dict, ctrs, look) -> dict:
        parent, name = self._parent_and_name(n)
        return self._oneshot(parent, ["rm", "-rf", "--one-file-system", "--", "/w/" + name])

    def sessions_archive(self, n: dict, ctrs, look) -> dict:
        if is_windows(n.get("path") or ""):
            raise Refused(409, "conversations on C: are Windows' to hold: what holds them cannot be seen from here")
        parent, name = self._parent_and_name(n)
        if not look or look.get("ids") is None:
            raise Refused(503, "what is held could not be read — nothing was done")
        minutes = int(self.c["rules"].s("sessions_days", 30) * 1440)
        files, size = chosen_files(seen_path(n["path"]), self.now() - minutes * 60, r".+\.jsonl", look["ids"], True)
        res = {"chosen": len(files), "chosen_bytes": size, "exit": 0}
        for i in range(0, len(files), CHUNK):
            part = [f"/w/{name}/{f}" for f in files[i:i + CHUNK]]
            # each one's age asked again as it goes: a conversation resumed since stays as it is
            out = self._oneshot(parent, ["find", *part, "-maxdepth", "0", "-type", "f", "-mmin", f"+{minutes}", "-cmin",
                                         f"+{minutes}", "-exec", "gzip", "-9", "--", "{}", "+"])
            if out.get("exit"):
                res.update(result="partial", exit=out["exit"], why=out.get("why"))
        return res
