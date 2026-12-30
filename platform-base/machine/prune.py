"""prune — the declared disk cleanup: what nothing uses goes, each app's newest rollback tag stays (DGO-2874).

    ./dgo machine prune            what it would remove and what it keeps, and why — nothing is removed
    ./dgo machine prune --apply    remove it: stopped containers left behind (never a declared service's), then every
                                   image no container uses except each app's newest rollback tag, then the build cache;
                                   the disk's free space before and after
    … --json                       the report as the API answers it
    … --held-by=<pid>@<host>       the heavy-work slot is held by the job that asks, and by it only: the pid and host
                                   heavy_admit wrote on the slot's holder line (lib.sh disk_admit, DGO-3625)

The owner's standing yes covers exactly this, on every office (DGO-2737, msg 3125: «unused images (each app's newest
rollback tag kept), build cache and stopped containers»), so it is on by default: `-docker_prune_keep_rollback` in
MACHINE_CLEANUP_ALLOWED_ACTIONS is how an office turns it off. `docker_image_prune_all` is `prune -a`: it takes the
rollback tags with the rest, so a lane that needed room improvised and asked him again (msg 3113).

The same file is the API's action (app.py: POST /api/cleanup/docker_prune_keep_rollback[?dry_run=1]) and the verb:
the hook pipes it into the machine container (`python - [--apply]`), so it runs from the checkout with no rebuild, on
any office whose machine image has the docker SDK.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

ACTION = "docker_prune_keep_rollback"

#: A ROLLBACK TAG. `previous` is the office's own: app-update.sh and bina-ds's self-update name the image they replace
#: `<repo>:previous`, and put it back by it. The rest are the herd's hand-made ones, measured 2026-12-17: the HP's
#: `pre-dgo2994` and `rollback-dgo3549`, EXW's `rollback-20261014T043214Z` (its move runbook). Upstream release tags
#: are not ours: EXF's `stable-11248` is Jitsi's own (ghcr.io/jitsi/web:stable-11248), as are `stable-alpine` and the like.
ROLLBACK_TAG = re.compile(r"^(previous|rollback(-.+)?|pre-dgo.+)$")

#: …and the name an update under way holds its way back by (lib.sh build_turn_hold, DGO-4655). Kept whatever else its
#: repository has, a newer `previous` or another office's name on the same engine: the update itself drops it, and the
#: cleanup runs inside that update when the disk is short.
TURN_TAG = re.compile(r"^rollback-turn-.+$")

#: Not running (a paused one counts as running).
STOPPED = {"exited", "created", "dead"}

#: A stopped container of a compose SERVICE is the office's own state, never debris: autoheal puts an on-demand app to
#: sleep with a plain stop (binaos.on-demand.idle), a hold stops an app by hand, a one-shot job ends exited — and the
#: waker only STARTS containers (app-management `_wake`: «Nothing is CREATED here»), so a removed one is an app that
#: answers «missing» (the second reader, DGO-2874). What goes is what nobody starts again: a container no compose project
#: made (a `docker run` left behind) and a `compose run` one-off.
COMPOSE_PROJECT, COMPOSE_ONEOFF, IDLE = "com.docker.compose.project", "com.docker.compose.oneoff", "binaos.on-demand.idle"
#: …and a container someone declared to keep, autoheal's own word for it (a client's `docker run -d`, a CI runner).
#: An IMAGE that carries it is kept too: a tool run on demand (ui-capture) has no container between its runs, so the
#: cleanup the disk floor starts by itself took it again and again, and the UI map's camera stood dark (DGO-3592)
KEEP = "binaos.keep"

#: An image built in the last hour may be a build's whose container is not made yet: `dgo update` builds, tags, and
#: only then recreates, and holds the heavy-work slot for each step but not between them (scripts/app-update.sh).
FRESH_S = 3600


def leftover(c: dict, orphaned: frozenset | set = frozenset()) -> bool:
    """A stopped container nobody starts again (COMPOSE_PROJECT above), or one `orphans` found."""
    labels = c.get("Labels") or {}
    if c.get("State") not in STOPPED or IDLE in labels or str(labels.get(KEEP, "")).lower() == "true":
        return False
    return COMPOSE_PROJECT not in labels or labels.get(COMPOSE_ONEOFF) == "True" or c.get("Id") in orphaned


#: …and a compose service its own project no longer declares (DGO-3883). The compiler drops a disabled app's services,
#: so nothing starts its container again: compose calls it an orphan (`up --remove-orphans`). vps1's examplex-staging sat
#: exited four weeks and the HP's community stack two, each holding its image, kept by the rule above. Which services a
#: project declares is read from the files its RUNNING containers name (their config_files label) and what they
#: include, in the working_dir it was last compiled in (orphans), through the host's root: on the HP that read gave 85
#: services, and `dc config --services` 85 (2026-12-21). A file named there that is gone is skipped, since the next
#: `dc up` cannot use it either. A file that cannot be read or parsed, or a read that misses a service that RUNS, is not
#: trusted: nothing of that project goes on this ground. A project with nothing running is never judged here.
SERVICE, CONFIG_FILES, WORKING_DIR = ("com.docker.compose.service", "com.docker.compose.project.config_files",
                                      "com.docker.compose.project.working_dir")


#: A compose file written in the last FRESH_FILE_S may be half written: the compiler truncates, then writes.
FRESH_FILE_S = 120


def declared(files: set[str], workdir: str, host_root: Path) -> set[str] | None:
    """The services these compose files declare, with their includes; None when the read is not to be trusted. An
    include resolves against the project directory of the file that names it, as compose does: the working_dir for the
    files the containers name; for an included file its entry's `project_directory`, else its own folder."""
    try:
        import yaml
    except ImportError:
        return None
    on_host = lambda p: host_root / p.lstrip("/")  # noqa: E731
    join = lambda base, p: os.path.normpath(p if p.startswith("/") else f"{base}/{p}")  # noqa: E731
    seen: set[str] = set()

    def read(path: str, base: str, depth: int) -> set[str] | None:
        if depth > 4:
            return None
        if path in seen:
            return set()
        seen.add(path)
        try:
            f = on_host(path)
            if time.time() - f.stat().st_mtime < FRESH_FILE_S:
                return None
            doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError, yaml.YAMLError):
            return None
        if not isinstance(doc, dict):
            return None
        services, includes = doc.get("services") or {}, doc.get("include") or []
        if not isinstance(services, dict) or not isinstance(includes, list):
            return None
        out = set(services)
        if any(not isinstance(k, str) for k in out):    # YAML 1.1: a service named `on` or `no` reads as a bool
            return None
        for inc in includes:
            spec = {"path": inc} if isinstance(inc, str) else inc if isinstance(inc, dict) else {}
            ps, pd = spec.get("path"), spec.get("project_directory")
            for p in [ps] if isinstance(ps, str) else ps if isinstance(ps, list) else [None]:
                if not isinstance(p, str) or (pd is not None and not isinstance(pd, str)):
                    return None
                target = join(base, p)
                got = read(target, join(base, pd) if pd else os.path.dirname(target), depth + 1)
                if got is None:
                    return None
                out |= got
        return out

    names: set[str] = set()
    for f in sorted(files):
        try:
            if not on_host(f).exists():
                continue
        except OSError:
            return None
        got = read(f, workdir, 0)
        if got is None:
            return None
        names |= got
    return names


def orphans(containers: list[dict], host_root: Path) -> set[str]:
    """Ids of the stopped containers whose compose service their own project no longer declares (SERVICE above)."""
    projects: dict[str, list[dict]] = {}
    for c in containers:
        labels = c.get("Labels") or {}
        if labels.get(COMPOSE_PROJECT) and labels.get(SERVICE):
            projects.setdefault(labels[COMPOSE_PROJECT], []).append(c)
    out: set[str] = set()
    for cs in projects.values():
        running = [c for c in cs if c.get("State") not in STOPPED]
        if not running or not any(c.get("State") in STOPPED for c in cs):
            continue
        # the project as it was last compiled: the files of its newest running container's working_dir. The HP's
        # office runs from two (2026-12-21), 65 containers made from its checkout and 14 still from the one it moved
        # from on C:, whose read through drvfs ran past two minutes; every running service of the project, wherever
        # it was made from, must still be in this read
        workdir = str(max(running, key=lambda c: c.get("Created") or 0)["Labels"].get(WORKING_DIR) or "")
        files = {f for c in running if c["Labels"].get(WORKING_DIR) == workdir
                 for f in str(c["Labels"].get(CONFIG_FILES) or "").split(",") if f}
        names = declared(files, workdir, host_root) if workdir and files else None
        if not names or any(c["Labels"][SERVICE] not in names for c in running):
            continue
        out |= {c["Id"] for c in cs if c.get("State") in STOPPED and c["Labels"][SERVICE] not in names}
    return out


class Busy(Exception):
    """The heavy-work slot is held: a build or a recreate may be between its new image and its container."""


#: The slot's holder line as heavy_admit writes it (scripts/lib.sh): «<label> | pid <pid> on <host> | since <UTC>».
HOLDER = re.compile(r"\| pid (\d+) on (\S*) \| since [^|]*$")


def own_hold(heavy: dict, caller: str | None) -> bool:
    """The slot is held by the job that asked for this cleanup, and by it only (DGO-3625): a heavy job under its disk
    floor runs it from inside its own hold (lib.sh disk_admit, after heavy_admit), and passes the pid and host its
    admission wrote on the holder line (`--held-by=<pid>@<host>`). The line must name exactly those; anyone else's hold,
    a slot that cannot be read, or no caller at all is not its own — a build of another job may have made an image
    whose container is not there yet."""
    m = HOLDER.search(heavy.get("holder_line") or heavy.get("holder") or "")
    return bool(caller and heavy.get("held") is True and m and f"{m.group(1)}@{m.group(2)}" == caller)


def allowed_actions(declared: str, default=(ACTION,)) -> set[str]:
    """MACHINE_CLEANUP_ALLOWED_ACTIONS read with this action on by default: `a,b` adds, `-a` takes away."""
    said = [a.strip() for a in (declared or "").split(",") if a.strip()]
    off = {a[1:] for a in said if a.startswith("-")}
    return ({a for a in said if not a.startswith("-")} | set(default)) - off


def _refs(im: dict) -> list[tuple[str, str]]:
    """(repository, tag) of each of the image's tags; a dangling image has none."""
    out = []
    for ref in im.get("RepoTags") or []:
        repo, _, tag = ref.rpartition(":")        # rpartition: a registry's port is a colon too (host:5000/app:tag)
        if repo and tag and ref != "<none>:<none>":
            out.append((repo, tag))
    return out


def _name(c: dict) -> str:
    return ((c.get("Names") or ["?"])[0]).lstrip("/")


def plan(images: list[dict], containers: list[dict], now: float | None = None) -> tuple[list[dict], list[dict]]:
    """(remove, keep), each entry {"id", "tags", "digests", "why"}. `containers` are the ones that stay: the images
    they hold are in use. Of the images that carry a rollback tag, the newest per repository (by its Created; on a tie
    `previous`, the office's own) is kept, and so is an image built in the last FRESH_S, and one labelled KEEP."""
    now = time.time() if now is None else now
    users: dict[str, list[str]] = {}
    for c in containers:
        users.setdefault(c.get("ImageID") or "", []).append(_name(c))
    newest: dict[str, tuple[tuple, str, str]] = {}        # repository → ((Created, is previous), image id, tag)
    for im in images:
        for repo, tag in _refs(im):
            key = (im.get("Created", 0), tag == "previous")
            if ROLLBACK_TAG.match(tag) and not TURN_TAG.match(tag) and (repo not in newest or key > newest[repo][0]):
                newest[repo] = (key, im["Id"], tag)
    remove, keep = [], []
    for im in images:
        entry = {"id": im["Id"], "tags": [f"{r}:{t}" for r, t in _refs(im)],
                 "digests": [d for d in im.get("RepoDigests") or [] if not d.startswith("<none>")]}
        rollback = [(r, t) for r, t in _refs(im) if ROLLBACK_TAG.match(t) and not TURN_TAG.match(t)]
        turn = [f"{r}:{t}" for r, t in _refs(im) if TURN_TAG.match(t)]
        if im["Id"] in users:
            names = users[im["Id"]]
            keep.append({**entry, "why": "in use by " + ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")})
        # the containers' own test (leftover), on a TAGGED image only: a rebuild leaves the old one dangling with the
        # same label, and kept for that it would stay for good, a Chromium image a cycle (the second reader)
        elif _refs(im) and str((im.get("Labels") or {}).get(KEEP, "")).lower() == "true":
            keep.append({**entry, "why": f"declared kept ({KEEP}): a tool run on demand, no container between its runs"})
        elif turn:
            keep.append({**entry, "why": f"an update's way back ({turn[0]}): the update drops it itself"})
        elif any(newest[r][1] == im["Id"] for r, _ in rollback):
            r, t = next((r, t) for r, t in rollback if newest[r][1] == im["Id"])
            keep.append({**entry, "why": f"the newest rollback tag of {r} ({t})"})
        elif now - im.get("Created", 0) < FRESH_S:
            keep.append({**entry, "why": f"built {int((now - im.get('Created', 0)) // 60)} min ago: a build or an "
                                         "update may not have its container yet"})
        else:
            why = "no container uses it"
            if rollback:
                r, _ = rollback[0]
                why += f"; an older rollback of {r} — {r}:{newest[r][2]} is kept"
            remove.append({**entry, "why": why})
    return remove, keep


def _df(api, kind: str) -> dict:
    """`system df` for one kind only (`image`, `build-cache`): the whole of it also measures every volume, which takes
    minutes on a big disk. {} when the engine does not say — then nothing is estimated."""
    try:
        return api._result(api._get(api._url("/system/df"), params={"type": kind}), True) or {}
    except Exception:  # an estimate never stops the cleanup
        return {}


def _remove(api, im: dict) -> list:
    """Never forced: the engine itself refuses an image a container holds, whatever the plan said. An image under two
    names is refused by its id without force («referenced in multiple repositories»), so each name goes in turn — its
    tags, then its digests (an image pinned by digest under two names has no tag at all)."""
    try:
        return api.remove_image(im["id"]) or []
    except Exception as e:
        if "referenced in multiple repositories" not in str(e):
            raise
    out: list = []
    for ref in im["tags"] + im["digests"]:
        try:
            out += api.remove_image(ref) or []
        except Exception as e:
            # the last tag of a repository takes its digest with it, so that digest is gone by the time it is named
            if "No such image" not in str(e) and getattr(getattr(e, "response", None), "status_code", None) != 404:
                raise
        if any("Deleted" in x for x in out if isinstance(x, dict)):
            break
    return out


def free_path(api, host_root: Path) -> Path:
    """The filesystem the engine writes to, as this container sees the host (`/` is mounted at HOST_ROOT)."""
    try:
        root = (api.info() or {}).get("DockerRootDir") or "/var/lib/docker"
    except Exception:
        root = "/var/lib/docker"
    for p in (host_root / root.lstrip("/"), host_root, Path("/")):
        if p.exists():
            return p
    return Path("/")


def _free(path) -> int | None:
    try:
        return shutil.disk_usage(path).free if path else None
    except OSError:
        return None


def run(api, dry_run: bool = True, heavy: dict | None = None, path=None, caller: str | None = None,
        host_root: Path | None = None) -> dict:
    """The cleanup on the low-level docker API, and its report: what was (or would be) removed, what is kept and why.
    `caller` is `<pid>@<host>` of a job that holds the slot itself (own_hold); its own hold does not stop it.
    `host_root` is where this container sees the host's / (the compose files `orphans` reads)."""
    own = own_hold(heavy or {}, caller)
    heavy = {k: v for k, v in (heavy or {}).items() if k != "holder_line"}
    if own:
        heavy["own"] = True
    elif not dry_run and heavy.get("held"):
        raise Busy(f"the heavy-work slot is held ({heavy.get('holder') or 'a build or a recreate'})"
                   + (f", and not by the job that asked ({caller})" if caller else "")
                   + ": an image it just made may not have its container yet — run it again when the slot is free")
    # unknown is not free: only an office that never had a slot (desk.heavy_slot's own words) has nothing to wait for
    if not dry_run and heavy.get("held") is None and "no heavy-work slot" not in str(heavy.get("why")):
        raise Busy(f"the heavy-work slot cannot be read ({heavy.get('why') or 'no answer'}), so a build in progress "
                   "cannot be ruled out")
    before = _free(path)
    every = api.containers(all=True) or []
    try:   # the cleanup never depends on this step: anything it did not foresee judges nothing
        orphaned = orphans(every, Path(os.getenv("HOST_ROOT", "/host/root")) if host_root is None else host_root)
    except Exception:
        orphaned = set()
    gone = [c for c in every if leftover(c, orphaned)]
    said_c = [{"name": _name(c), "image": c.get("Image"), "status": c.get("Status"),
               **({"why": "its service is no longer declared"} if c.get("Id") in orphaned else {})} for c in gone]
    containers: dict = {"remove": said_c, "refused": [],
                        "keep_stopped": sum(1 for c in every if c.get("State") in STOPPED and not leftover(c, orphaned))}
    gone_ids = {c["Id"] for c in gone}
    if not dry_run:
        for s, c in zip(said_c, gone):
            try:
                api.remove_container(c["Id"])          # not forced, and its volumes stay
            except Exception as e:  # one the engine refuses never stops the rest
                containers["refused"].append({**s, "why": str(e)[:300]})
                gone_ids.discard(c["Id"])
        containers["remove"] = [s for s, c in zip(said_c, gone) if c["Id"] in gone_ids]
    stay = [c for c in (every if dry_run else api.containers(all=True) or []) if c["Id"] not in gone_ids]
    unique = {i.get("Id"): max(0, int(i.get("Size") or 0) - max(0, int(i.get("SharedSize") or 0)))
              for i in _df(api, "image").get("Images") or []}
    remove, keep = plan(api.images() or [], stay)
    for r in remove:
        r["unique_bytes"] = unique.get(r["id"])
    refused, untagged = [], []
    if not dry_run:
        done = []
        for r in remove:
            try:
                said = _remove(api, r)
            except Exception as e:  # one image the engine refuses never stops the rest
                refused.append({**r, "why": str(e)[:300]})
                continue
            # a name taken away while the image stays under another is not a removal: said apart, never counted
            (done if any("Deleted" in x for x in said if isinstance(x, dict)) else untagged).append(r)
        remove = done
    records = _df(api, "build-cache").get("BuildCache") or []
    cache: dict = {"records": len(records), "bytes": sum(int(b.get("Size") or 0) for b in records)}
    if not dry_run:
        res = api.prune_builds(all=True) or {}
        cache = {"records": len(res.get("CachesDeleted") or []), "space_reclaimed": res.get("SpaceReclaimed")}
    return {
        "action": ACTION, "dry_run": dry_run, "heavy": heavy,
        "containers": containers,
        "images": {"remove": remove, "refused": refused, "untagged_only": untagged,
                   "keep_rollback": [k for k in keep if k["why"].startswith(("the newest rollback", "an update's way back"))],
                   "keep_fresh": [k for k in keep if k["why"].startswith("built ")],
                   "keep_declared": [k for k in keep if k["why"].startswith("declared kept")],
                   "keep_in_use": [k for k in keep if k["why"].startswith("in use")],
                   # the engine's own Size − SharedSize, an estimate and not a floor: on Docker 29's containerd store
                   # EXW's said 4.07 GB and its disk gained 3.30 GB (2026-12-17). The measure is the disk's free space
                   "unique_bytes_estimate": sum(r.get("unique_bytes") or 0 for r in remove)},
        "build_cache": cache,
        "disk_free_before": before, "disk_free_after": None if dry_run else _free(path),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def _gb(n) -> str:
    return "?" if n is None else (f"{n / 1e9:.2f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB")


def text(rep: dict) -> str:
    dry, im = rep["dry_run"], rep["images"]
    verb = "would remove" if dry else "removed"
    out = [f"machine prune — {'dry run: nothing was removed (--apply removes what is listed)' if dry else 'applied'}"]
    hv = rep["heavy"]
    if hv.get("own"):
        out.append(f"  the heavy-work slot is held by the job that asked for this cleanup ({hv.get('holder')})")
    elif hv.get("held"):
        out.append(f"  the heavy-work slot is held now ({hv.get('holder')}): --apply waits for it")
    elif hv.get("held") is None:
        out.append(f"  the heavy-work slot: {hv.get('why') or 'not read'}")
    ct = rep["containers"]
    out.append(f"stopped containers: {verb} {len(ct['remove'])} left behind; kept {ct['keep_stopped']} that are started "
               "again or declared kept (a compose service asleep on demand, held, or a finished one-shot; binaos.keep)")
    out += [f"  {x['name']}  {x['image']}  {x['status']}" + (f"  ({x['why']})" if x.get("why") else "")
            for x in ct["remove"]]
    out += [f"  refused: {x['name']}  {x['why']}" for x in ct["refused"]]
    name = lambda r: ", ".join(r["tags"]) or ", ".join(r["digests"]) or r["id"][7:19]  # noqa: E731
    out.append(f"images: {verb} {len(im['remove'])}, about {_gb(im['unique_bytes_estimate'])} of their own layers by "
               "the engine's estimate")
    out += [f"  {name(r)}  {_gb(r.get('unique_bytes'))}  {r['why']}" for r in im["remove"]]
    if im["untagged_only"]:
        out.append(f"images only untagged (still on disk under another name): {len(im['untagged_only'])}")
        out += [f"  {name(r)}" for r in im["untagged_only"]]
    if im["refused"]:
        out.append(f"images the engine refused: {len(im['refused'])}")
        out += [f"  {name(r)}  {r['why']}" for r in im["refused"]]
    out.append(f"kept as rollback: {len(im['keep_rollback'])}")
    out += [f"  {', '.join(k['tags'])}  {k['why']}" for k in im["keep_rollback"]]
    if im["keep_fresh"]:
        out.append(f"kept as built in the last hour: {len(im['keep_fresh'])}")
        out += [f"  {name(k)}  {k['why']}" for k in im["keep_fresh"]]
    if im.get("keep_declared"):                             # .get: a report saved before DGO-3592 has no such list
        out.append(f"kept as declared ({KEEP}): {len(im['keep_declared'])}")
        out += [f"  {name(k)}  {k['why']}" for k in im["keep_declared"]]
    out.append(f"kept in use: {len(im['keep_in_use'])} images a container holds")
    b = rep["build_cache"]
    out.append(f"build cache: {_gb(b.get('bytes'))} in {b['records']} records — would remove all of it" if dry
               else f"build cache: removed {b['records']} records, {_gb(b.get('space_reclaimed'))}")
    a, b = rep["disk_free_before"], rep["disk_free_after"]
    c = rep.get("host_c_free")
    if c is not None and (a is None or c < a):
        # the engine's disk is a file on C: and may be declared larger than C: itself: on the HP it read 859 GB free
        # while C: had 4.8 GB of 511 (DGO-4813). The room there is, is C:'s
        out.append(f"disk free: {_gb(c)} on Windows' C:" + ("" if dry else " before this cleanup")
                   + f" (inside the VM {_gb(a if dry else b)} reads as free, but its disk is a file on C:"
                   + (f"; {_gb(b - a)} measured freed there" if None not in (a, b) else "") + ")")
        return "\n".join(out)
    out.append(f"disk free: {_gb(a)}" + ("" if dry else f" → {_gb(b)}"
                                         + (f" ({_gb(b - a)} measured)" if a is not None and b is not None else "")))
    return "\n".join(out)


def host_c_free(power_dir: Path) -> int | None:
    """C:'s free bytes as Windows last measured them, where the engine's disk is a file on C: (windows_disk.facts_of);
    None anywhere else, or when the measure is stale."""
    try:
        import windows_disk              # the image's own, beside this file in /app (as desk is, in main)
        return (windows_disk.host_facts(power_dir, time.time()) or {}).get("c_free")
    except Exception:
        return None


def main(argv: list[str]) -> None:
    caller = next((a.split("=", 1)[1] for a in argv if a.startswith("--held-by=")), None)
    flags = {a for a in argv if not a.startswith("--held-by=")}
    if flags - {"--apply", "--json"} or (caller is not None and not re.fullmatch(r"\d+@\S*", caller)):
        sys.exit(__doc__)
    apply = "--apply" in flags
    if apply and ACTION not in allowed_actions(os.getenv("MACHINE_CLEANUP_ALLOWED_ACTIONS", "")):
        sys.exit(f"machine prune: this office turned it off (-{ACTION} in MACHINE_CLEANUP_ALLOWED_ACTIONS) — "
                 "nothing was removed")
    import docker
    host, locks = Path(os.getenv("HOST_ROOT", "/host/root")), Path(os.getenv("LOCKS_DIR", "/data/locks"))
    try:
        import desk                      # the image's own, beside this file in /app (the hook runs `python -` there)
        heavy = desk.heavy_slot(locks, host / "proc" / "locks")
    except Exception:
        heavy = {"held": None, "why": "the heavy-work slot is not readable here"}
    if caller:   # the holder line in full: heavy_slot keeps its first 300 characters, and a long label pushes the pid out
        try:
            heavy["holder_line"] = (locks / "heavy.holder").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pass
    client = docker.from_env(timeout=540)
    try:
        rep = run(client.api, dry_run=not apply, heavy=heavy, path=free_path(client.api, host), caller=caller,
                  host_root=host)
    except Busy as e:
        sys.exit(f"machine prune: {e} — nothing was removed")
    finally:
        client.close()
    rep["host_c_free"] = host_c_free(Path(os.getenv("POWER_DIR", "/data/power")))
    print(json.dumps(rep,ensure_ascii=False, indent=1) if "--json" in flags else text(rep))


if __name__ == "__main__":
    main(sys.argv[1:])
