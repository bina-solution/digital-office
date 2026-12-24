#!/usr/bin/env python3
"""pre-update-backup — the scoped backup an update takes before it runs, and the retention that keeps them from piling up.

    pre-update-backup take  [--commit C] [--ref R] [--dry-run]   # back up what THIS update can damage, once per target
    pre-update-backup prune [--dry-run]                          # remove the copies RETENTION no longer keeps
    pre-update-backup plan  [--ref R]                            # the same scope, listed with sizes — writes nothing
    pre-update-backup list                                       # every copy here: age, bytes, commit, scope
    pre-update-backup mark  --commit C [--healthy]               # what the health check found, for the retention
    pre-update-backup superseded [--hours H]                     # a fresh copy exists → its path (for `dgo export`)

WHY (DGO-3006; the bs115 meeting, 7:09 — «גיבוי לפני עדכון — לא לגבות את כל השרת כל פעם, ולנקות גיבויים ישנים»).
An update merges a target into the office's branch and runs `dgo run` on it (scripts/follow.sh take; `dgo update` per
app), and nothing backs anything up first: `dgo export` carries EVERY app's volumes and secrets — measured 2026-11-28 on
vps1, 15 GB staged against 9.7 GB free, with the file stores (recordings 7.4 GB, n8n storage 3.6 GB, the ASR cache
3.4 GB) dwarfing everything the update can actually damage. So this takes the small part, and the expensive part only
where the update reaches it:

  state/        platform.state.yaml (the office's own declaration, uncommitted edits included), .env (every password on
                the host), .state/outbox (work items not sent yet), traefik's acme.json — and the compiled `.generated/`
                tree a `dgo run` writes from those declarations. A wrong merge is undone from here, or from git; a wrong
                RENDER is undone only here.
  db/           the logical dump of every database the office runs, taken by the app that owns it — its own
                hooks/backup, the contract `dgo export` obeys (an app with a live database owns its dump), and the
                archiver's own per-declaration pg_dump for a store an app declares in `data.sql` and ships no hook for.
                ALWAYS, whatever the app scope: an update renders and recreates every service, and a dump costs seconds
                against a volume's gigabytes.
  volumes/      the named volumes and the `data/<app>/` folders of the apps the update REACHES, tarred read-only.
  manifest.json what each artifact is, who owns it, its sha256, its bytes, its mode, and the hook's facts.

WHAT THE UPDATE REACHES ("the scope"), with nothing to declare — the single source is the update's own diff: the apps
whose files the OLD commit's `git diff --name-only` differs from the NEW one's, read as the tree reads an app's folder
(`apps/<id>/…`, `platform-base/<id>/…`, `instances/<id>/…`). A file outside every app's folder is the platform's —
"if you edit a file outside an app's folder so that it works, that is the bug" (AGENTS.md) — and then the scope is the
WHOLE office's stores, said, because the render reaches every service. A take that names no app at all is the same.

RETENTION (declared, in the constants below — the shape apps/examplech-services/backup.py keeps its own daily copy with):
the last KEEP copies that hold a database are a floor and are never removed; an older one stays while it is younger
than RETENTION_DAYS. A copy whose target made the office unhealthy (`"healthy": false`, written by `mark`) gets
BROKEN_DAYS instead: it is the one thing nobody can re-create. A copy that is incomplete, or holds no database, is kept
only while it is younger than RETENTION_DAYS and only while a good copy exists — never the last thing in the directory.
And a prune touches nothing but a `<stamp>/` directory holding THIS program's manifest under THIS program's directory:
the hand-made `data/backups/dgo1985-digital-office/` beside them is not ours and is never read for deletion.
Deleting cannot be undone, so the rule is a pure function (prune_plan) held against fixtures by
scripts/test_pre_update_backup.py, and every run prints what it keeps and what it removes.

They live in data/backups/pre-update/ — gitignored, and data/ is where the office's own state lives (G118). They are
local on purpose: a copy that undoes an update, not one that survives the machine (that is data-management's restic
repository and the off-site target). Exit codes: 0 done, 1 refused, 2 nothing to do (this commit already has its copy,
or this office's backups are off), 3 something failed (said, and the copy's manifest says `complete: false`).

OFF UNLESS THE OFFICE TURNS THEM ON (DGO-4083, the owner's msg 7485: «יישום גיבויים צריך להיות ברירת מחדל כבוי … אם אני
מתקין עכשיו לשכה חדשה, שלא מתחיל לייצר לי גיבויים בלי שביקשתי»). `take` copies only where the office's .env says
DGO_BACKUPS=on; anywhere else it says so and exits 2, and the take goes on with no copy. A copy on the machine it
copies filled Exampleu's disk (10.9 GB, DGO-4061), Examplen's (5.7 GB twice, DGO-4088) and vps1's (19 GB, DGO-3664), and
protects nothing the machine's own loss takes with it. follow runs THIS file from the merged checkout, so the switch
holds from the very take that brings it: an older follow.sh reads exit 2 as «nothing to do».
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import time

# G10: this file prints Hebrew (a scope's app names, what a copy carries); python on Windows would write it
# in the console's codepage and die on its own output.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO = pathlib.Path(__file__).resolve().parents[1]
ARCHIVER = REPO / "scripts" / "deployment-archive.py"

#: how many copies that hold a database are never removed, whatever their age
KEEP = 5
#: a copy older than this is removed once it is not among those KEEP
RETENTION_DAYS = 14
#: an older copy whose target made the office unhealthy is kept this long instead
BROKEN_DAYS = 90
#: a copy this young already holds everything a whole-server export would add for an update's sake (hours)
SUPERSEDES_HOURS = 2
#: where the copies live, under the checkout (gitignored)
BACKUP_DIR = "data/backups/pre-update"
#: the office's switch for the backups it takes by itself, in its .env (DGO-4083); only these words turn them on
BACKUPS_SWITCH = "DGO_BACKUPS"
ON_WORDS = ("on", "1", "true", "yes")
#: this program's name in a copy's manifest — what makes a directory there OURS (and so removable) or a person's
ENTRY = "pre-update-backup"

#: what an update can damage besides a database. Read from the checkout as it is: .env untracked, platform.state.yaml
#: with the edits since its last commit. `.state/outbox` is project-pln's unsent work items.
STATE_PATHS = [".env", "platform.state.yaml", ".state/outbox"]
#: the platform's own key material the archiver carries for the deployment (traefik's acme.json is every issued TLS key)
PLATFORM_SECRETS = ["platform-base/traefik/config/acme.json"]
#: the compiler's output — rendered by every `dgo run` from the two declarations above, and the thing a bad render breaks
GENERATED_DIR = ".generated"
#: the platform's own database, which no app declares because no app owns it (data-management)
PLATFORM_DATABASE = "data_management"

STAMP = "%Y%m%d-%H%M%S"


def say(msg):
    print(f"[pre-update] {msg}", flush=True)


def warn(msg):
    print(f"[pre-update] {msg}", file=sys.stderr, flush=True)


def backups_on(env_file=None) -> bool:
    """Does this office take backups by itself? Only DGO_BACKUPS=on in its .env says yes (DGO-4083). The line is
    read as scripts/lib.sh read_env_value reads it: the first one, a quoted value up to its quote, a bare one up to a
    trailing ` # comment`. No .env, no line or any other word is off."""
    f = pathlib.Path(env_file) if env_file else REPO / ".env"
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    for line in lines:
        if not line.startswith(BACKUPS_SWITCH + "="):
            continue
        v = line.split("=", 1)[1].strip()
        if v[:1] in ("'", '"'):
            v = v[1:].split(v[0], 1)[0]
        else:
            v = v.split(" #", 1)[0]
        return v.strip().lower() in ON_WORDS
    return False


def archiver():
    """scripts/deployment-archive.py as a module — its inventory, its hook runner and its dumps, never a second copy.

    What is state, which app owns it, and how a store is snapshotted are the archiver's statements (each app's
    `data.volumes`/`data.paths`/`data.sql`, and its own hooks/backup). A backup that kept its own list would be the
    second list AGENTS.md warns about: the one that silently misses an app added tomorrow.
    """
    spec = importlib.util.spec_from_file_location("deployment_archive", ARCHIVER)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── the scope: the apps whose own files the update changes ─────────────────────────────────────

def app_of_path(relpath):
    """(root, app id) for a repo-relative path — an app's own folder is `<root>/<id>/…` (G9's layering), or None.

    `instances/` holds an app's further copies (DGO-1920), and their data is carried like the app's.
    """
    p = str(relpath).replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    parts = p.lstrip("/").split("/")
    if len(parts) >= 2 and parts[0] in ("apps", "platform-base", "instances"):
        return parts[0], parts[1]
    return None, None


def changed_paths(old, new):
    """The paths whose bytes differ between two commits (a delete and a rename's old name included: both are damage)."""
    r = subprocess.run(["git", "diff", "--name-only", old, new, "--"], cwd=REPO, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"[pre-update] git diff {old[:12]}..{new[:12]} failed: {r.stderr.strip()[-500:]}")
    return [l.strip() for l in r.stdout.splitlines() if l.strip()]


def scope_apps(paths):
    """({app ids}, [paths outside every app]) — which apps the update touches, and the platform-wide files, if any."""
    apps, shared = set(), []
    for rel in paths:
        root, aid = app_of_path(rel)
        (apps.add(aid) if root is not None else shared.append(rel))
    return apps, shared


def working_tree_paths():
    """The paths the working tree differs from HEAD in (a `take` outside the follow cycle names no target)."""
    r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO,
                       capture_output=True, text=True)
    return [l[3:].strip() for l in r.stdout.splitlines() if l[3:].strip()]


def head_commit():
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def resolve(ref):
    """The commit `ref` names in this checkout, or "" — a ref the checkout cannot resolve is refused, never guessed."""
    r = subprocess.run(["git", "rev-parse", "-q", "--verify", f"{ref}^{{commit}}"],
                       cwd=REPO, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


# ── what one copy holds: the plan, listed once and executed by take ─────────────────────────────

def state_items():
    """[(repo path, absolute path)] — the declarations and the compile, whatever the app scope."""
    A = archiver()
    out = []
    for rel in STATE_PATHS + PLATFORM_SECRETS:
        src = A.carried_source(rel)            # a link is read at its target; a dangling one is refused, not skipped
        if src is not None and src.exists():
            out.append((rel, src))
    gen = REPO / GENERATED_DIR
    if gen.is_dir():
        out.append((GENERATED_DIR + "/", gen))
    return out


def db_items(A, apps):
    """[(how, ...)] the app's own dump (how='hook'), or the archiver's per-declaration dump (how='decl', for a store an
    app declares in data.sql and ships no hooks/backup for). Every installed app, not only the scope's."""
    out = []
    for root, aid in apps:
        hook = A.app_hook(root, aid, "backup")
        if hook:
            out.append(("hook", root, aid, hook))
    for aid, decl in A.app_sql_decls(apps):
        root = next((r for r, a in apps if a == aid), None)
        if root is None or A.app_hook(root, aid, "backup"):
            continue                              # the app owns its dump, and was listed above
        out.append(("decl", aid, decl))
    return out


def running_apps(A):
    """{(root, id)} of the apps this office runs (the compiler's enabled set), or None when it cannot be read. A hooks/backup
    dumps a LIVE database. An app declared off is still asked — its data may live in a database another app runs (n8n's
    and supabase's in the shared supabase-db) — but when it fails and no database it declares runs (declared_db_live),
    that is said, not a failure: a take that keeps the app off does not touch it. vps1, 2026-12-17: project-pln, off
    there, failed every take's copy («plane-db-staging is not running»), so follow took nothing at all (DGO-3557).
    None (unread, or empty): every hook's failure counts, as before."""
    try:
        on = {(r, a) for r, a in A.enabled_apps()}
    except Exception:                             # noqa: BLE001 — unread is not «none runs»
        return None
    return on or None


def declared_db_live(A, root, aid):
    """True when a database the app declares in data.sql answers on a running instance — the archiver's own test
    (dump_app_sql: an instance whose name starts with the declared one, `select 1` on the declared database) — or when
    that cannot be read. An off app's hook failing then is a live database's dump failing, and it counts: n8n's and
    supabase's data sit in the shared supabase-db (the second reader, DGO-3557)."""
    try:
        decls = [d for a, d in A.app_sql_decls([(root, aid)]) if a == aid]
        if not decls:
            return False
        inst = A.pg_instances()
        for d in decls:
            pat, db = d.get("instance"), d.get("database")
            for c, u, _m in inst:
                if pat and not c.startswith(pat):
                    continue
                r = A.run(["docker", "exec", "-i", c, "psql", "-U", u, "-d", db, "-tAc", "select 1"],
                          env=A.docker_env(), timeout=60)
                if r.returncode == 0:
                    return True
        return False
    except Exception:                             # noqa: BLE001 — cannot tell: the failure counts
        return True


def store_items(A, apps, claimed):
    """[(kind, name, app)] the scope's named volumes and `data/<app>/…` folders — never another app's, never a cache."""
    out = []
    for vol, aid in sorted(A.declared_volumes(apps).items()):
        if aid not in claimed:
            out.append(("volume", vol, aid))
    owner, _located = A.path_owner_map()
    scoped = {a for _r, a in apps}
    for relpath in sorted(owner):
        if owner[relpath] in scoped and (REPO / relpath).is_dir():
            out.append(("bind", relpath, owner[relpath]))
    return out


def _bytes_of(text):
    """`docker system df -v` prints sizes as 12.3kB / 816.4MB / 1.182GB: the number it means, in bytes."""
    t = str(text).strip()
    scale = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12, "pb": 1e15}
    for unit in ("pb", "tb", "gb", "mb", "kb", "b"):
        if t.lower().endswith(unit):
            try:
                return int(float(t[:-len(unit)]) * scale[unit])
            except ValueError:
                return 0
    return 0


def volume_sizes(A):
    """{volume name: bytes} as the engine measures them — read-only (`docker volume ls` does not print a size; the
    engine's own `docker system df -v` does, and asking nobody else is the point of a plan)."""
    try:
        r = subprocess.run(["docker", "system", "df", "-v"], capture_output=True, text=True,
                           env=A.docker_env(), timeout=180)
    except Exception:                              # noqa: BLE001 — no engine to ask: sizes stay unknown, the plan stands
        return {}
    if r.returncode != 0:
        return {}
    out, inside = {}, False
    for line in r.stdout.splitlines():
        if line.startswith("Local Volumes space usage"):
            inside = True
            continue
        if not inside:
            continue
        if line.startswith("VOLUME NAME"):
            continue
        if not line.strip() or line.rstrip().endswith(":"):
            break
        parts = line.split()
        if len(parts) >= 3:
            out[parts[0]] = _bytes_of(parts[-1])
    return out


def _dir_size(p):
    try:
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except OSError:
        return 0


def plan(commit="", ref=""):
    """Print what a copy would hold, with its sizes, and write nothing. 0 said, 1 nothing to name."""
    A = archiver()
    commit = commit or head_commit()
    if not commit:
        warn("no commit to name: run this inside the office's checkout")
        return 1
    installed = A.installed_apps()
    if ref:
        new = resolve(ref)
        if not new:
            warn(f"{ref} is not a commit in this checkout")
            return 1
        say(f"update: {commit[:12]} → {new[:12]} ({ref})")
        touched, shared = scope_apps(changed_paths(commit, new))
    else:
        say(f"update: the working tree against {commit[:12]}")
        touched, shared = scope_apps(working_tree_paths())
    whole = bool(shared) or not touched
    # every database, whatever the scope (an update renders and recreates every service, and one app writes another's
    # tables — n8n writes INDOX's); the STORES only of the apps whose own files the update changes, which is all it can
    # damage: an app the diff never names is not recreated from different code, so its volume is not in this copy.
    apps = installed
    stores = [(r, a) for r, a in installed if a in touched]
    if whole:
        say("scope: the whole office's state and databases — "
            + ("it changes files outside every app's folder, so the render reaches every service" if shared
               else "nothing says which apps it touches"))
        if shared:
            say(f"  platform-wide: {' '.join(shared[:10])}{' …' if len(shared) > 10 else ''}")
    if stores:
        say(f"stores: {len(stores)} app(s) whose own files it changes — {', '.join(sorted(a for _r, a in stores))}")
    else:
        say("stores: none — the update changes no app's own files, so no app's volume or folder is in it")
    total = 0
    for rel, src in state_items():
        n = _dir_size(src) if src.is_dir() else src.stat().st_size
        total += n
        say(f"  state    {rel:<44} {n/1e6:9.1f} MB")
    on = running_apps(A)
    for item in db_items(A, installed):
        if item[0] == "hook" and on is not None and (item[1], item[2]) not in on:
            say(f"  db       {item[2]:<44} {'off here: asked; fails the copy only if a database it declares runs':>32}")
        elif item[0] == "hook":
            say(f"  db       {item[2]:<44} {'its own hooks/backup (a logical dump)':>32}")
        else:
            say(f"  db       {item[1]:<44} {item[2].get('database', '') + ' — data.sql, dumped by pg_dump':>32}")
    claimed = set()                               # what a hook claims is only known by running it: the plan lists all
    sizes = volume_sizes(A)
    project = A.project_name()
    absent = []
    for kind, name, aid in store_items(A, stores, claimed):
        if kind == "volume" and ("/" in name or name in (".", "..")):
            continue                              # a folder the datamoves ledger names, not an engine volume (take)
        if kind == "bind":
            n = _dir_size(REPO / name)
            say(f"  folder   {name:<44} {n/1e6:9.1f} MB  {aid}")
            total += n
        elif sizes.get(f"{project}_{name}"):
            n = sizes[f"{project}_{name}"]
            say(f"  volume   {name:<44} {n/1e6:9.1f} MB  {aid}")
            total += n
        else:
            absent.append(aid)                    # never created: an app never started has nothing to carry
    say(f"  ⇒ {total/1e6:.1f} MB to copy (the dumps are counted when taken): {len(state_items())} state path(s), the "
        f"compile, every database, and {len(store_items(A, stores, claimed)) - len(absent)} store(s)"
        + (f"; {len(absent)} declared store(s) do not exist on this engine yet" if absent else ""))
    return 0


# ── taking one ──────────────────────────────────────────────────────────────────────────────────

def backup_root():
    return REPO / BACKUP_DIR


def _sha256(p: pathlib.Path):
    h, n = hashlib.sha256(), 0
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def _copy(src: pathlib.Path, dst: pathlib.Path):
    """A state file whole, under `.part` and renamed: a run cut short never leaves half a declaration recorded."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, part)
    os.chmod(part, src.stat().st_mode & 0o777)
    part.rename(dst)
    return dst


def _safe_member(rel: str) -> bool:
    """A tar member may land only under the directory it is unpacked into."""
    p = pathlib.PurePosixPath(rel)
    return not p.is_absolute() and ".." not in p.parts


def _tar_dir(src: pathlib.Path, dst: pathlib.Path, prefix: str):
    """tar a folder with the host's own tar, then read it back and prove that nothing in it escapes its own directory."""
    part = dst.with_name(dst.name + ".part")
    with tarfile.open(part, "w:gz") as t:
        for p in sorted(src.rglob("*")):
            t.add(p, arcname=str(pathlib.PurePosixPath(prefix) / p.relative_to(src)), recursive=False)
    with tarfile.open(part, "r:gz") as t:
        members = t.getmembers()
        bad = [m.name for m in members if not _safe_member(m.name)]
    if bad:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{src}: archived members escaping it: {bad[:3]}")
    part.rename(dst)
    return len([m for m in members if m.isfile()])


def _have_copies(root: pathlib.Path):
    """[(dir, manifest)] the copies THIS program took, newest first — never a directory without our manifest."""
    out = []
    if root.is_dir():
        for d in root.iterdir():
            m = d / "manifest.json"
            if not (d.is_dir() and m.is_file()):
                continue
            try:
                man = json.loads(m.read_text(encoding="utf-8"))
            except Exception:                     # noqa: BLE001 — a broken manifest is not a copy we can read
                continue
            if isinstance(man, dict) and man.get("by") == ENTRY:
                out.append((d, man))
    out.sort(key=lambda dm: dm[1].get("created_ts") or 0, reverse=True)
    return out


def take(commit="", ref="", dry_run=False):
    """One scoped copy for the update. 0 taken, 1 refused, 2 this commit already has one or backups are off, 3 something
    failed."""
    if not dry_run and not backups_on():
        # first, before the archiver is even loaded: a copy nobody wants never stops a take. The copies an earlier take
        # left still go by the retention they were taken under — off, nothing else would ever remove them. A prune that
        # cannot run (a copies folder this user cannot read) is said and never turns «off» into a refused take
        try:
            prune()
        except Exception as e:                    # noqa: BLE001 — said; the answer stays «off, no copy»
            warn(f"the old copies could not be pruned: {e}")
        say(f"backups are off in this DGO ({BACKUPS_SWITCH} in .env is not «on»; off is the product's default, "
            "DGO-4083) — no copy taken")
        return 2
    A = archiver()
    commit = commit or head_commit()
    if not commit:
        warn("no commit to name: run this inside the office's checkout")
        return 1
    if dry_run:
        return plan(commit, ref)
    key = resolve(ref) if ref else commit
    if ref and not key:
        warn(f"{ref} is not a commit in this checkout")
        return 1
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    for d, man in _have_copies(root):
        # once per TARGET commit: a copy already taken for the release being applied is not taken again, and a copy an
        # earlier cycle left incomplete is (the take that failed gets a whole one before it is retried)
        if (man.get("target_commit") or man.get("commit")) == key and man.get("complete"):
            say(f"{key[:12]} already has its copy: {d} — nothing taken")
            return 2

    installed = A.installed_apps()
    if ref:
        touched, shared = scope_apps(changed_paths(commit, key))
    else:
        touched, shared = scope_apps(working_tree_paths())
    whole = bool(shared) or not touched
    apps = installed                              # every database, whatever the scope (see plan's note)
    stores = [(r, a) for r, a in installed if a in touched]
    if whole:
        say("scope: the whole office's state — "
            + ("it changes files outside every app's folder, so the render reaches every service" if shared
               else "nothing says which apps it touches"))
    if stores:
        say(f"stores: {len(stores)} app(s) whose own files it changes — {', '.join(sorted(a for _r, a in stores))}")
    else:
        say("stores: none — the update changes no app's own files, so no app's volume or folder is in it")
    if shared:
        say(f"  platform-wide: {' '.join(shared[:10])}{' …' if len(shared) > 10 else ''}")

    stamp = time.strftime(STAMP, time.gmtime())
    out = root / stamp
    i = 1
    while out.exists():
        out = root / f"{stamp}-{i}"
        i += 1
    man = {"by": ENTRY, "commit": commit, "target": ref, "target_commit": resolve(ref) if ref else "",
           "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "created_ts": time.time(),
           "scope": {"whole_office": whole, "dumps": sorted(a for _r, a in apps),
                     "stores": sorted(a for _r, a in stores), "platform_wide": shared},
           "complete": False, "healthy": None, "artifacts": {}, "facts": {},
           "engine": A.engine_id(), "project": A.project_name()}
    out.mkdir(parents=True)
    # the manifest is written HERE, before the first artifact: a run killed mid-way leaves a directory the prune can see
    # (and reads as complete:false), never half a backup nothing counts
    mpath = out / "manifest.json"

    def save():
        mpath.write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")

    save()
    failed = []

    def artifact(rel, kind, app=None, mode=None, **extra):
        p = out / rel
        digest, size = _sha256(p)
        man["artifacts"][rel] = {"kind": kind, "app": app, "sha256": digest, "bytes": size,
                                 **({"mode": mode} if mode is not None else {}), **extra}
        save()
        say(f"  + {rel}  {size/1e6:.1f} MB")

    # 1. the declarations and the compile
    for rel, src in state_items():
        try:
            if src.is_dir():
                files = _tar_dir(src, out / "state" / (src.name + ".tar.gz"), src.name)
                artifact(f"state/{src.name}.tar.gz", "compiled", source=rel, files=files)
            else:
                dst = _copy(src, out / "state" / rel.replace("/", "__"))
                artifact("state/" + rel.replace("/", "__"), "state-file",
                         source=rel, mode=src.stat().st_mode & 0o777)
        except Exception as e:                    # noqa: BLE001 — one failure is said, and the rest still goes on
            failed.append(f"state/{rel}: {e}")
            warn(f"state/{rel}: {e}")

    # 2. the databases — every one, whatever the app scope (an update renders and recreates every service)
    os.environ.pop("ARCHIVE_FILES_IN_PLACE", None)   # a dump, never an in-place entry (the archiver's own signal)
    claimed = set()
    total = 0                                     # the copy's bytes as they land: no artifact is read twice to count it
    on = running_apps(A)
    for item in db_items(A, installed):
        if item[0] == "hook":
            _how, root_, aid, hook = item
            d = out / "db" / aid
            d.mkdir(parents=True, exist_ok=True)
            try:
                res = A._run_hook(hook, [str(d), "config"])
            except Exception as e:                # noqa: BLE001 — said, and the copy is marked incomplete
                if on is not None and (root_, aid) not in on and not declared_db_live(A, root_, aid):
                    why = (str(e).strip().splitlines() or [""])[-1][:200]
                    say(f"  db/{aid}: off in this office, no database it declares runs, and its hooks/backup found nothing "
                        f"to dump ({why}) — no failure: a take that keeps it off does not touch it")
                    man["facts"].setdefault(aid, {})["off"] = f"not dumped: off in this office, its hook said: {why}"
                    save()
                    shutil.rmtree(d, ignore_errors=True)
                    continue
                failed.append(f"db/{aid}: {e}")
                warn(f"db/{aid}: {e}")
                shutil.rmtree(d, ignore_errors=True)
                continue
            for rel in res["artifacts"]:
                artifact(f"db/{aid}/{rel}", "database", aid)
            # a volume the hook CLAIMS (SKIPVOL) is not tarred beside it: its dump is the copy of that store, and reading
            # a live database's files beside its dump is the torn snapshot the hooks exist to avoid (the archiver's rule)
            claimed.update(res["skipvols"])
            man["facts"].setdefault(aid, {}).update(res["facts"])
            save()
        else:
            _how, aid, decl = item
            rel = f"db/{aid}.{decl.get('database')}.dump"
            (out / "db").mkdir(exist_ok=True)
            try:
                res = A.dump_app_sql(aid, decl, out / rel)
            except Exception as e:                # noqa: BLE001
                failed.append(rel)
                warn(f"{rel}: {e}")
                continue
            if not res:
                warn(f"{rel}: no live tables matched {aid}'s data.sql declaration")
                continue
            artifact(rel, "database", aid, instance=res["container"], database=res["db"], note=res["note"])
    # …and the platform's own database, which no app declares (data-management). Its dump is pg_dump of the whole
    # database, live: the same generic path the archiver takes for a store nobody's hook claims.
    rel = f"db/{PLATFORM_DATABASE}.dump"
    (out / "db").mkdir(exist_ok=True)
    try:
        res = A.dump_app_sql(PLATFORM_DATABASE, {"database": PLATFORM_DATABASE}, out / rel)
    except Exception as e:                        # noqa: BLE001
        failed.append(rel)
        warn(f"{rel}: {e}")
        res = None
    if res:
        artifact(rel, "database", PLATFORM_DATABASE, instance=res["container"], database=res["db"], note=res["note"])
    else:
        # not fatal: many offices run no data-management database, and a copy of the declarations without it is still a
        # copy. Said, because a reader must be able to tell "no such database" from "it was not taken".
        warn(f"{rel}: the office's own database did not answer pg_dump — this copy holds no dump of it")

    # 3. the scope's own stores — read-only, tarred beside the dumps
    for kind, name, aid in store_items(A, stores, claimed):
        try:
            if kind == "volume" and not A._volume_exists(name):
                say(f"  - {name}: does not exist on this engine yet — nothing to carry")
                continue
            if kind == "volume" and ("/" in name or name in (".", "..")):
                # `declared_volumes` also names a store whose move into data/ is not proven, by the folder it waits in:
                # that is a folder, carried by the binds below, not something the engine knows as a volume
                say(f"  - {name}: a folder, not a docker volume — carried as the folder it is")
                continue
            if kind == "volume":
                (out / "volumes").mkdir(exist_ok=True)
                A._tar_volume(name, out / "volumes" / f"{name}.tar.gz")
                artifact(f"volumes/{name}.tar.gz", "volume", aid)
            else:
                (out / "binds").mkdir(exist_ok=True)
                dst = out / "binds" / (name.replace("/", "__") + ".tar.gz")
                A._tar_dir_as_root(REPO / name, dst)
                artifact("binds/" + name.replace("/", "__") + ".tar.gz", "bind", aid, source=name)
        except Exception as e:                    # noqa: BLE001
            failed.append(f"{kind}/{name}: {e}")
            warn(f"{kind}/{name}: {e}")

    man["complete"] = not failed
    man["failed"] = failed
    save()
    total = sum(e.get("bytes", 0) for e in man["artifacts"].values())
    if failed:
        warn(f"INCOMPLETE: {out} — {len(failed)} step(s) failed; manifest.json names them")
        return 3
    say(f"took {out} — {len(man['artifacts'])} artifact(s), {total/1e6:.1f} MB, {len(apps)} app(s)' databases, "
        f"{len(stores)} app(s)' stores, {commit[:12]}")
    prune()                                       # the retention is applied by the backup's own run, never by hand
    return 0


# ── retention: a pure rule, so it is proven where it cannot hurt ───────────────────────────────

def is_good(manifest):
    """Is this a copy the retention may stand on — complete, and holding a database with bytes in it? A copy that is
    incomplete (a step failed) or holds only the declarations is usable, but it is not a floor for anything."""
    if not manifest.get("complete"):
        return False
    return any((e or {}).get("kind") == "database" and (e or {}).get("bytes")
               for e in (manifest.get("artifacts") or {}).values())


def prune_plan(copies, now, keep=KEEP, days=RETENTION_DAYS, broken_days=BROKEN_DAYS):
    """Which of `copies` the retention removes, and why — a pure function of their manifests and the clock.

    `copies` is [(directory, manifest)]. What it holds:
      * only copies whose manifest says this program made them (`by`): the hand-made backup beside them is not even a
        candidate;
      * a GOOD copy is complete and holds a database (is_good). Only a good one is a floor: the newest good copy and
        the newest `keep` good ones are never removed, whatever their age;
      * a copy that is not good — incomplete, or holding no database — stays only while it is younger than `days`, and
        only while a good copy exists: it is what a person opens when a take failed, and it is never the last thing
        here (a failed take keeps one round of it, no more);
      * a good copy stays while it is younger than its window — `days`, or `broken_days` when its target made the
        office unhealthy (`"healthy": false`), the one thing nobody can re-create;
      * with no good copy at all nothing is removed: there is no floor to remove the rest against.
    Returns (kept [(dir, why)], removed [(dir, why)]), in the copies' order (newest first).
    """
    mine = []
    for d, m in copies:
        if not isinstance(m, dict) or m.get("by") != ENTRY:
            continue
        ts = m.get("created_ts")
        if not isinstance(ts, (int, float)):
            try:
                ts = time.mktime(time.strptime(str(m.get("created", "")), "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
            except Exception:                     # noqa: BLE001 — a copy with no readable time is taken as the newest
                ts = float("inf")
        mine.append((ts, os.fspath(d), m))
    mine.sort(key=lambda t: t[0], reverse=True)
    good = [t for t in mine if is_good(t[2])]
    if not good:
        return [(d, "kept: nothing here holds a database, so nothing is a floor to remove the rest against")
                for _ts, d, _m in mine], []
    rank_of = {d: i for i, (_ts, d, _m) in enumerate(good)}
    kept, removed = [], []
    for ts, d, m in mine:
        age_d = 0.0 if ts == float("inf") else (now - ts) / 86400.0
        rank = rank_of.get(d)
        if rank is None:                          # incomplete, or holding no database: a failed take's leftovers
            if age_d < days:
                kept.append((d, f"incomplete or holding no database, and younger than {days} days ({age_d:.1f} old)"))
            else:
                removed.append((d, f"incomplete or holding no database, and older than {days} days ({age_d:.1f} old)"))
        elif rank == 0:
            kept.append((d, "the newest copy that holds a database is never removed"))
        elif rank < keep:
            kept.append((d, f"among the last {keep} that hold a database"))
        elif m.get("healthy") is False and age_d < broken_days:
            kept.append((d, f"its target made the office unhealthy — kept {broken_days} days ({age_d:.1f} old)"))
        elif age_d < days:
            kept.append((d, f"younger than {days} days ({age_d:.1f} old)"))
        elif m.get("healthy") is False:
            removed.append((d, f"its target made the office unhealthy, and older than {broken_days} days "
                               f"({age_d:.1f} old)"))
        else:
            removed.append((d, f"older than {days} days and not among the last {keep} that hold a database "
                               f"({age_d:.1f} old)"))
    return kept, removed


def _size_of(d):
    return sum(p.stat().st_size for p in pathlib.Path(d).rglob("*") if p.is_file())


def prune(dry_run=False):
    """Apply prune_plan here. 0 when it removed nothing or everything it planned; 1 when a removal failed."""
    root = backup_root()
    if not root.is_dir():
        say(f"no copies under {root} — nothing to prune")
        return 0
    copies = _have_copies(root)
    kept, removed = prune_plan(copies, time.time())
    for d, why in kept:
        say(f"keep  {os.path.basename(d)}  ({why})")
    rc = 0
    for d, why in removed:
        if dry_run:
            say(f"would remove {os.path.basename(d)}  {_size_of(d)/1e6:.1f} MB  ({why})")
            continue
        try:
            shutil.rmtree(d)
            say(f"removed {os.path.basename(d)}  ({why})")
        except Exception as e:                    # noqa: BLE001
            warn(f"could not remove {d}: {e}")
            rc = 1
    if not removed:
        say(f"nothing to prune: {len(copies)} copy/copies, {len(kept)} kept (the last {KEEP} with a database, or "
            f"younger than {RETENTION_DAYS} days; {BROKEN_DAYS} for an unhealthy target)")
    elif dry_run:
        say(f"dry run: {len(removed)} of {len(copies)} would be removed, {len(kept)} kept — nothing was deleted")
    else:
        say(f"{len(removed)} removed, {len(kept)} kept, {len(copies)} were here")
    return rc


def mark(commit, healthy):
    """Record what the health check found about `commit`'s update — what the retention reads (BROKEN_DAYS)."""
    root = backup_root()
    hits = 0
    for _d, man in _have_copies(root):
        if man.get("commit") == commit or (man.get("target_commit") and man.get("target_commit") == commit):
            man["healthy"] = bool(healthy)
            (_d / "manifest.json").write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
            hits += 1
    if not hits and not backups_on():
        say(f"{commit[:12]}: no copy to mark — backups are off in this DGO ({BACKUPS_SWITCH})")
        return 0
    say(f"{commit[:12]}: marked {'healthy' if healthy else 'UNHEALTHY'} in {hits} copy/copies")
    return 0 if hits else 1


def superseded(hours=SUPERSEDES_HOURS):
    """The newest GOOD copy, when it is younger than `hours` — the answer `dgo export` asks before it copies the server.

    Exit 0 with the directory on stdout, 1 otherwise. A whole-server export right after a take re-copies gigabytes that
    a copy from minutes ago already holds (DGO-3006: «לא לגבות את כל השרת כל פעם»).
    """
    now = time.time()
    for d, m in _have_copies(backup_root()):
        if not is_good(m):
            continue
        ts = m.get("created_ts") or 0
        age_h = (now - ts) / 3600.0 if isinstance(ts, (int, float)) else 0.0
        if age_h <= hours:
            print(f"{d} ({age_h:.1f} h old, target {str(m.get('target_commit') or m.get('commit'))[:12]})")
            return 0
        return 1                                  # newest first: older than the window means none is fresh
    return 1


def cmd_list():
    root = backup_root()
    copies = _have_copies(root)
    if not copies:
        say(f"no copies under {root}")
        return 0
    for d, m in copies:
        scope = m.get("scope") or {}
        say(f"{d.name}  {m.get('created', '?')}  {_size_of(d)/1e6:8.1f} MB  commit {str(m.get('commit', ''))[:12]}"
            f"  target {str(m.get('target_commit') or m.get('target') or '')[:12]}"
            f"  {'complete' if m.get('complete') else 'INCOMPLETE'}"
            f"  healthy={m.get('healthy')}"
            f"  {'whole office' if scope.get('whole_office') else 'apps: ' + ','.join(scope.get('apps') or [])}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="pre-update-backup", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("take", help="one scoped copy for the update")
    t.add_argument("--commit", default="", help="the commit being updated FROM (default HEAD)")
    t.add_argument("--ref", default="", help="the update's target: a commit or ref (the follow's merge)")
    t.add_argument("--dry-run", action="store_true", help="the same as `plan`: say it, write nothing")
    pr = sub.add_parser("prune", help="remove the copies the retention no longer keeps")
    pr.add_argument("--dry-run", action="store_true", help="say what would be removed, delete nothing")
    pl = sub.add_parser("plan", help="what a copy would hold, with sizes — writes nothing")
    pl.add_argument("--commit", default="")
    pl.add_argument("--ref", default="")
    mk = sub.add_parser("mark", help="what the health check found about an update's target")
    mk.add_argument("--commit", required=True)
    mk.add_argument("--healthy", action="store_true", help="it became healthy (the default is unhealthy)")
    su = sub.add_parser("superseded", help="a copy younger than --hours holds what an export would add (exit 1 when none)")
    su.add_argument("--hours", type=int, default=SUPERSEDES_HOURS)
    sub.add_parser("list", help="every copy here: age, bytes, commit, scope")
    a = p.parse_args(argv)
    if a.cmd == "take":
        return take(a.commit, a.ref, a.dry_run)
    if a.cmd == "prune":
        return prune(a.dry_run)
    if a.cmd == "plan":
        return plan(a.commit, a.ref)
    if a.cmd == "mark":
        return mark(a.commit, a.healthy)
    if a.cmd == "superseded":
        return superseded(a.hours)
    return cmd_list()


if __name__ == "__main__":
    sys.exit(main())
