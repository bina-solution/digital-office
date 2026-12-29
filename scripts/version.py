#!/usr/bin/env python3
"""version — what this office runs: three layers, then each running container's image (v040-1001, C1, DGO-2623).

    dgo version [--json]                    → scripts/version.py show --project <compose project> [--json]
    scripts/version.py record --since <epoch> --project <p> [--head <sha>] [<image ref>…]   (lib.sh, after a build)
    scripts/version.py made --service <s> --image <ref> --sum <sum> -- <path>…   (lib.sh build_turn_keep, DGO-4086)

THE THREE LAYERS, in the order they are asked:
  1. the public release, the one a stranger installs: the newest v* tag of the `public` remote (best effort, 5 s);
  2. the line's batch this office stands on, from git alone, the way `dgo versions status` reads it
     (platform-base/updates/core/versions). The line is <remote>/<DGO_FOLLOW> on the remote where it is newest. The office
     holds the newest of its FIRST-PARENT commits that HEAD contains, and its batch is the nearest first-parent subject
     at or below that commit which names one («batch 157: …», «line: batch 157 — …»). The follow's log is never the
     source here. On the HP it said dfd046cb3 (11-24) while HEAD held a682dcf56, because a helper had finished that
     take by hand (2026-11-28). The log is a second witness, printed only when it names another commit;
  3. this office's own commit and branch, «-dirty» when a tracked file differs from it.

THE IMAGES. Each running container of the office has its image ID looked up in data/versions/images.json. That file is
written by the build: `record`, called by lib.sh's dcx after every compose build and by ccr_build_serial. A container
reads «built at <branch>@<short>[-dirty]», or «older build» when that commit is not HEAD. It reads «unknown» when its
image was built before the record began, and «not built here» when the office pulls the image.
NOTHING PER COMMIT IS PUT IN A SERVICE'S COMPOSE CONFIG, neither a build label nor an env. A value that moves with
every commit gives every image a new ID and every service a new config hash, so each take would rebuild every image
and recreate every container, even those whose code did not change (the manager's correction, 2026-11-28). The
record sits outside compose, so a commit changes no service.

THE RECORD. `record` adds an entry only for an image the build MADE: one created since the build began and not yet in
the record. A cache hit keeps its image, and its entry if it has one. The record is written through a tmp file and a
rename, and not written at all when nothing is new. Root writes it too (the follow's take runs as root in
follow-runner), so a folder or file that root makes is handed to the owner of the checkout's data/, and the office's
user can write it next time (the fault 409637934 fixed for a log). A record that cannot be written is one line on
stderr and exit 0, so it never fails a build.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LINE_DEFAULT = "dgo-stable"          # the line every office takes from (AGENTS.md), when .env names no DGO_FOLLOW
PUBLIC = "public"                    # the remote of the public copy
PUBLIC_REPO = "bina-solution/digital-office"   # its address: a client office clones it, so there it is `origin`
PUBLIC_WAIT_S = 5
SLACK_S = 5                          # an image created this close before the build began is still the build's
# a batch's number where a line commit's subject puts it: «batch 98: …», «line: batch 157 — …», or the older
# «mac-dgo → dgo-stable, batch 52: …». Anchored, as in the Go reader: a subject that only MENTIONS a batch is no batch.
BATCH_RE = re.compile(r"^(?:line: |\S+ → dgo-stable, )?batch (\d+)\b")
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# the follow's own words for the commit it last stood on (scripts/follow.sh: finish took|current)
LOG_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC) (?:took (?:\S+ )?([0-9a-f]{7,40}) into"
                    r"|current \S+ green at ([0-9a-f]{7,40}) is in)")


def record_path(repo: Path) -> Path:
    return repo / "data" / "versions" / "images.json"


# ── git and the engine, asked ─────────────────────────────────────────────────────────────────────────────────────
def run(cmd: list[str], timeout: float = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired):
        return 124, ""
    return r.returncode, r.stdout


def git(repo: Path, *args: str, timeout: float = 60) -> str | None:
    rc, out = run(["git", "-C", str(repo), *args], timeout)
    return out.strip() if rc == 0 else None


def docker(*args: str, timeout: float = 60) -> tuple[int, str]:
    return run(["docker", *args], timeout)


def described(*args: str) -> list[dict]:
    """`docker [image] inspect <ids…>` as docker's own JSON, never a --format template. This CLI types its template
    data loosely, so `{{join .RepoTags ","}}` fails («expected []string; got []interface {}»): the output stopped
    after the first image, and the take of 2026-11-28 recorded nothing and said nothing. A ref that is gone fails
    alone: the objects found are still printed."""
    _, out = docker(*args)
    try:
        d = json.loads(out or "[]")
    except ValueError:
        return []
    return [o for o in d if isinstance(o, dict)] if isinstance(d, list) else []


def labels(o: dict) -> dict:
    return ((o.get("Config") or {}).get("Labels") or {}) if isinstance(o.get("Config"), dict) else {}


def short(sha: str | None) -> str:
    return (sha or "")[:9]


def head_from_files(repo: Path) -> tuple[str | None, str | None]:
    """HEAD and its branch read from .git itself, for a caller with no git (app-management builds with none)."""
    try:
        gd = repo / ".git"
        if gd.is_file():                                   # a worktree: «gitdir: <path>»
            gd = (repo / gd.read_text(encoding="utf-8").strip().removeprefix("gitdir: ")).resolve()
        common = gd
        if (gd / "commondir").is_file():
            common = (gd / (gd / "commondir").read_text(encoding="utf-8").strip()).resolve()
        head = (gd / "HEAD").read_text(encoding="utf-8").strip()
        if re.fullmatch(r"[0-9a-f]{40}", head):
            return head, None
        ref = head.removeprefix("ref: ")
        for base in (gd, common):
            if (base / ref).is_file():
                return (base / ref).read_text(encoding="utf-8").strip(), ref.removeprefix("refs/heads/")
        for line in (common / "packed-refs").read_text(encoding="utf-8").splitlines():
            sha, _, name = line.partition(" ")
            if name == ref:
                return sha, ref.removeprefix("refs/heads/")
    except OSError:
        pass
    return None, None


def read_env(repo: Path, key: str) -> str:
    val = ""
    try:
        for line in (repo / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(rf"^\s*(?:export\s+)?{key}\s*=\s*(.*?)\s*$", line)
            if m:
                val = m.group(1).strip("'\"")
    except OSError:
        pass
    return val


# ── layer 3: this office ──────────────────────────────────────────────────────────────────────────────────────────
def office(repo: Path) -> dict:
    sha = git(repo, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    branch, dirty = None, None
    if sha:
        branch = git(repo, "symbolic-ref", "-q", "--short", "HEAD")
        # tracked files only: an untracked file is not in any image the office builds from its tree. Without optional
        # locks: a plain status may refresh .git/index, leaving it root's when the follow's take asks, and holding
        # index.lock under a merge (the second reader)
        out = git(repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=no", timeout=300)
        dirty = None if out is None else bool(out)
    else:
        sha, branch = head_from_files(repo)
    branch = branch or "detached"
    version = f"{branch}@{short(sha)}{'-dirty' if dirty else ''}" if sha else "unknown"
    return {"commit": sha, "branch": branch, "dirty": dirty, "version": version}


# ── layer 1: the public release ───────────────────────────────────────────────────────────────────────────────────
def newest_tag(names) -> str | None:
    tags = [(tuple(int(x) for x in m.groups()), n) for n in names for m in [TAG_RE.match(n)] if m]
    return max(tags)[1] if tags else None


def public_remote(repo: Path) -> str | None:
    """The remote of the public copy: the one named PUBLIC, else the one whose address is PUBLIC_REPO. Every client
    office clones the public copy, so its `origin` is it — by name alone each client said «public release unknown»
    (Examplef, 2026-12-17)."""
    remotes = (git(repo, "remote") or "").split()
    if PUBLIC in remotes:
        return PUBLIC
    at = re.compile(r"[/:]" + re.escape(PUBLIC_REPO) + r"(?:\.git)?/?$")
    return next((r for r in remotes if at.search(git(repo, "remote", "get-url", r) or "")), None)


def public(repo: Path) -> dict:
    """The public copy's newest v* tag, asked of the remote; where it does not answer, the newest one tagged here
    is said beside the miss (`local`), never in its place."""
    local = newest_tag((git(repo, "tag", "-l", "v*") or "").split())
    name = public_remote(repo)
    if name is None:
        return {"remote": PUBLIC, "tag": None, "local": local,
                "error": f"this checkout has no remote named {PUBLIC}, nor one at {PUBLIC_REPO}"}
    rc, out = run(["git", "-C", str(repo), "ls-remote", "--tags", "--refs", name, "v*"], PUBLIC_WAIT_S)
    if rc != 0:
        return {"remote": name, "tag": None, "local": local,
                "error": f"{name} did not answer in {PUBLIC_WAIT_S} s" if rc == 124 else f"{name} could not be read"}
    tag = newest_tag(r.partition("\t")[2].removeprefix("refs/tags/") for r in out.splitlines())
    return {"remote": name, "tag": tag, "local": local, "error": None if tag else f"{name} has no v* tag"}


# ── layer 2: the line's batch ─────────────────────────────────────────────────────────────────────────────────────
def batch_of(subject: str) -> int | None:
    m = BATCH_RE.match(subject or "")
    return int(m.group(1)) if m else None


def line(repo: Path, follow: str) -> dict:
    out = git(repo, "for-each-ref", "--format=%(refname)%09%(committerdate:unix)", "refs/remotes/") or ""
    best = None
    for row in out.splitlines():
        ref, _, when = row.partition("\t")
        remote, _, branch = ref.removeprefix("refs/remotes/").partition("/")
        if branch != follow or not when.isdigit():
            continue
        if best is None or int(when) > best[0] or (int(when) == best[0] and remote < best[1]):   # the newest
            best = (int(when), remote)
    res = {"line": follow, "remote": None, "tip": None, "tip_at": None, "holds": None, "holds_subject": None,
           "batch": None, "batch_commit": None, "after_batch": 0, "ahead_commits": None, "ahead_batches": None,
           "green": None, "green_commit": None, "error": None}
    if best is None:
        res["error"] = f"no remote here carries {follow}: fetch the line first"
        return res
    ref = f"refs/remotes/{best[1]}/{follow}"
    res.update(remote=best[1], tip=git(repo, "rev-parse", "-q", "--verify", ref + "^{commit}"),
               tip_at=dt.datetime.fromtimestamp(best[0], dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    # ONE count: the line's first-parent commits HEAD cannot reach are exactly the ones after the newest it holds
    n = git(repo, "rev-list", "--first-parent", "--count", ref, "^HEAD")
    if n is None or not n.isdigit():
        res["error"] = f"{ref} could not be compared with HEAD"
        return res
    k = int(n)
    held = git(repo, "log", "--first-parent", f"--skip={k}", "-n", "1", "--format=%H%x09%s", ref)
    res["ahead_commits"] = k
    if not held:
        res["error"] = f"HEAD holds none of {ref}'s first-parent commits"
        return res
    sha, _, subject = held.partition("\t")
    res.update(holds=sha, holds_subject=subject)
    chain = git(repo, "log", "--first-parent", "-n", "300", "--format=%H%x09%s", sha) or ""
    for i, row in enumerate(chain.splitlines()):
        c, _, s = row.partition("\t")
        if batch_of(s) is not None:
            res.update(batch=batch_of(s), batch_commit=c, after_batch=i)
            break
    newer = git(repo, "log", "--first-parent", "-n", str(k), "--format=%s", ref) if k else ""
    nums = {b for b in (batch_of(s) for s in (newer or "").splitlines()) if b is not None}
    res["ahead_batches"] = len({b for b in nums if res["batch"] is None or b > res["batch"]})
    green = git(repo, "rev-parse", "-q", "--verify", f"refs/follow/green/{follow}^{{commit}}")
    if green:
        rc, _ = run(["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, green])
        res.update(green=rc == 0, green_commit=green)
    return res


def follow_witness(repo: Path, held: str | None) -> dict | None:
    """The follow's log, last word: the commit it says it took or stood on. Returned only when it is another one."""
    p = repo / "data" / "follow" / "log"
    try:
        with p.open("rb") as f:
            f.seek(max(0, p.stat().st_size - 512 * 1024))
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    last = None
    for row in text.splitlines():
        m = LOG_RE.match(row)
        if m:
            last = (row.strip(), m.group(2) or m.group(3))
    if not last:
        return None
    said = last[1]
    if held and (held.startswith(said) or said.startswith(held)):
        return None
    return {"says": said, "line": last[0][:200]}


# ── the images ────────────────────────────────────────────────────────────────────────────────────────────────────
def load_record(repo: Path) -> dict:
    try:
        d = json.loads(record_path(repo).read_text(encoding="utf-8"))
        imgs = d.get("images") if isinstance(d, dict) else None
        return imgs if isinstance(imgs, dict) else {}
    except (OSError, ValueError):
        return {}


def images(repo: Path, project: str, head: str | None) -> dict:
    rc, out = docker("ps", "-q", "--no-trunc", "--filter", f"label=com.docker.compose.project={project}")
    if rc != 0:
        return {"error": "the engine did not answer", "containers": []}
    ids = out.split()
    if not ids:
        return {"error": None, "containers": []}
    rows = [(str(c.get("Name") or ""), str(c.get("Image") or ""), str((c.get("Config") or {}).get("Image") or ""),
             str(labels(c).get("com.docker.compose.service") or "")) for c in described("inspect", *ids)]
    if not rows:
        return {"error": "the engine did not describe its running containers", "containers": []}
    img_ids = sorted({r[1] for r in rows if r[1]})
    built_here = {o.get("Id") for o in (described("image", "inspect", *img_ids) if img_ids else [])
                  if labels(o).get("com.docker.compose.project") == project}
    rec = load_record(repo)
    found = []
    for name, iid, ref, svc in rows:
        e = rec.get(iid)
        if e:
            older = e.get("commit") != head
            found.append({"container": name.lstrip("/"), "service": svc, "image": iid, "ref": ref,
                          "state": "older build" if older else "built", "version": e.get("version"),
                          "commit": e.get("commit"), "dirty": e.get("dirty"), "built": e.get("built")})
        else:
            found.append({"container": name.lstrip("/"), "service": svc, "image": iid, "ref": ref,
                          "state": "unknown" if iid in built_here else "not built here"})
    order = {"built": 0, "older build": 1, "unknown": 2, "not built here": 3}
    found.sort(key=lambda c: (order[c["state"]], c["container"]))
    return {"error": None, "containers": found}


def created_epoch(s: str) -> float | None:
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$", s.strip())
    if not m:
        return None
    return dt.datetime.fromisoformat(m.group(1) + ("+00:00" if m.group(2) == "Z" else m.group(2))).timestamp()


def _chown_like(p: Path, ref: Path) -> None:
    """Root's folder or file handed to the checkout's owner (best effort): the office's user writes it next."""
    if os.geteuid() != 0:
        return
    try:
        st = ref.stat()
        os.chown(p, st.st_uid, st.st_gid)
    except OSError:
        pass


def put_text(p: Path, text: str) -> bool:
    """`p` holds `text`, through a tmp file and a rename; not written at all when it already does (datahome's
    put_text). True when it was written."""
    try:
        if p.read_text(encoding="utf-8") == text:
            return False
    except (OSError, UnicodeDecodeError):
        pass
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return True


def made(repo: Path, service: str, image: str, total: str, paths: list[str]) -> str:
    """The id of an image on this engine built from exactly what the checkout holds now under `paths`, or «» when none
    is KNOWN to be. An entry's `proofs` (record, below) say from which commit's content and by which build definition;
    an entry from before the proofs stands in only when the whole checkout was clean and the definition takes no args
    (`total` ends in «+» when it does). The image the name is on comes first, then the newest."""
    def holds(proof: dict) -> bool:
        commit = str(proof.get("commit") or "")
        return proof.get("build") == total and bool(re.fullmatch(r"[0-9a-f]{40}", commit)) \
            and run(["git", "-C", str(repo), "diff", "--quiet", commit, "--", *paths])[0] == 0

    fresh = run(["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard", "--", *paths]) if paths else (1, "")
    if fresh[0] != 0 or fresh[1].strip():
        return ""

    def bare(ref: str) -> str:
        return ref[:-len(":latest")] if ref.endswith(":latest") else ref
    rec, now = load_record(repo), docker("image", "inspect", "-f", "{{.Id}}", image)
    mine = {i: e for i, e in rec.items() if isinstance(e, dict) and
            (bare(str(e.get("image") or "")) == bare(image) if e.get("image") else e.get("service") == service)}
    for iid in sorted(mine, key=lambda i: (now[0] == 0 and i == now[1].strip(), str(mine[i].get("built"))), reverse=True):
        e = mine[iid]
        old = [{"commit": e.get("commit"), "build": total}] if e.get("dirty") is False and not total.endswith("+") else []
        if any(holds(p) for p in e.get("proofs", old) if isinstance(p, dict)) \
                and docker("image", "inspect", "-f", "{{.Id}}", iid)[0] == 0:
            return iid
    return ""


def record(repo: Path, since: float, project: str, refs: list[str], head: str = "", proofs: dict | None = None) -> int:
    rc, out = docker("image", "ls", "-q", "--no-trunc", "--filter", f"label=com.docker.compose.project={project}")
    if rc != 0:
        raise RuntimeError("the engine did not list the images")
    cand = sorted(set(out.split()) | set(refs))
    if not cand:
        return 0
    objs = described("image", "inspect", *cand)
    if not objs:
        raise RuntimeError(f"the engine described none of the {len(cand)} image(s) it listed")
    rec = load_record(repo)
    # the proof of a name just built (lib.sh build_in_turn): the commit whose content its files held before the build
    # and after it, and the sum of its build definition; None when they held edits
    said = {str(o.get("Id")): {"commit": head, "build": v} if v and head else None
            for o in objs for r, v in (proofs or {}).items() if {r, r + ":latest"} & set(o.get("RepoTags") or [])}
    new = {}
    for o in objs:
        iid, tags = str(o.get("Id") or ""), o.get("RepoTags") or []
        if not iid or iid in rec or iid in new:
            continue
        when = created_epoch(str(o.get("Created") or ""))
        if when is None or (when < since - SLACK_S and not said.get(iid)):
            continue                                   # a cache hit, or an image from before this build — unless proven
        new[iid] = {"built": dt.datetime.fromtimestamp(when, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "service": str(labels(o).get("com.docker.compose.service") or ""),
                    "image": str(tags[0]) if isinstance(tags, list) and tags else ""}
    if not new and all(p is None or p in rec.get(i, {}).get("proofs", []) for i, p in said.items()):
        return 0
    off = office(repo)
    if head and off["commit"] != head:
        # HEAD moved while it built (the HP's checkout takes a commit every few minutes): the build read the tree of
        # the commit it began at, and whether that tree had edits can no longer be told
        off = {"commit": head, "branch": off["branch"], "dirty": None, "version": f"{off['branch']}@{short(head)}"}
    for e in new.values():
        e.update(commit=off["commit"], branch=off["branch"], dirty=off["dirty"], version=off["version"])
    rc, out = docker("image", "ls", "-aq", "--no-trunc")
    alive = set(out.split()) if rc == 0 else set()
    rec = load_record(repo)                            # read again, just before the write: what another build added
    rec.update({i: e for i, e in new.items() if i not in rec})
    for i, p in said.items():                          # one image may be the build of several commits: the last few stay
        if i in rec and (p or i in new):               # a cache hit over edits takes no earlier proof away
            rec[i]["proofs"] = ([q for q in rec[i].get("proofs", []) if q != p] + ([p] if p else []))[-5:]
    if alive:                                          # an image the engine no longer has keeps no entry
        rec = {i: e for i, e in rec.items() if i in alive or i in new}
    p, data = record_path(repo), repo / "data"
    if not data.is_dir():
        data.mkdir()
        _chown_like(data, repo)
    if not p.parent.is_dir():
        p.parent.mkdir()
    _chown_like(p.parent, data)                        # also a folder an older root writer left as root's
    text = json.dumps({"written_by": "scripts/version.py record, after each build (v040-1001)", "images": rec},
                      indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    put_text(p, text)
    _chown_like(p, data)
    if new:
        print(f"[dgo] version record: {len(new)} image(s) built at {off['version']} (data/versions/images.json)",
              file=sys.stderr)
    return 0


# ── show ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def gather(repo: Path, project: str) -> dict:
    # the public copy is asked beside the rest: its 5 s are spent while the tree is scanned, never after it
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        pub = pool.submit(public, repo)
        follow = read_env(repo, "DGO_FOLLOW")
        off = office(repo)
        ln = line(repo, follow or LINE_DEFAULT)
        ln["follows"] = bool(follow)
        im = images(repo, project, off["commit"])
        return {"public": pub.result(), "line": ln, "office": off,
                "follow_log": follow_witness(repo, ln.get("holds")), "images": im,
                "record": "data/versions/images.json", "project": project}


def text(v: dict) -> str:
    out = []
    p = v["public"]
    out.append(f"public release  {p['tag']} — the newest v* tag of {p['remote']}" if p["tag"]
               else f"public release  unknown — {p['error']}"
               + (f" (the newest tag here: {p['local']})" if p.get("local") else ""))
    ln = v["line"]
    if ln["holds"]:
        what = f"batch {ln['batch']} ({short(ln['batch_commit'])})" if ln["batch"] is not None \
            else f"{short(ln['holds'])} (no batch named under it)"
        if ln["after_batch"]:
            what += f" +{ln['after_batch']} line commit(s) after it, at {short(ln['holds'])}"
        if ln["green"] is not None:
            what += ", green" if ln["green"] else f", not green yet (green: {short(ln['green_commit'])})"
        ahead = "its newest commit" if not ln["ahead_commits"] else \
            f"{ln['ahead_batches']} batch(es) and {ln['ahead_commits']} commit(s) ahead"
        out.append(f"the line        {what} — {ln['remote']}/{ln['line']} at {short(ln['tip'])} "
                   f"(as fetched, {ln['tip_at']}) is {ahead}" + ("" if ln["follows"] else "; this office does not follow it"))
    else:
        out.append(f"the line        unknown — {ln['error']}")
    o = v["office"]
    out.append(f"this office     {o['version']}" + (" (whether tracked files differ could not be read)"
                                                    if o["commit"] and o["dirty"] is None else ""))
    if v["follow_log"]:
        out.append(f"                the follow's log says {short(v['follow_log']['says'])}: {v['follow_log']['line']}")
    im = v["images"]
    if im["error"]:
        out.append(f"images          not read — {im['error']}")
        return "\n".join(out)
    cs = im["containers"]
    n = {s: sum(1 for c in cs if c["state"] == s) for s in ("built", "older build", "unknown", "not built here")}
    out.append(f"images          {len(cs)} running in {v['project']}: {n['built']} built at HEAD, {n['older build']} "
               f"older build, {n['unknown']} unknown (built before the record), {n['not built here']} not built here")
    w = max((len(c["container"]) for c in cs), default=0)
    for c in cs:
        if c["state"] in ("built", "older build"):
            said = f"built at {c['version']}" + (" — older build" if c["state"] == "older build" else "")
        elif c["state"] == "unknown":
            said = "unknown — built before the record"
        else:
            said = f"not built here — {c['ref']}"
        out.append(f"  {c['container'].ljust(w)}  {said}")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="dgo version", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--project", required=True)
    s.add_argument("--json", action="store_true")
    s.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)
    r = sub.add_parser("record")
    r.add_argument("--since", type=float, required=True)
    r.add_argument("--project", required=True)
    r.add_argument("--head", default="", help="the commit HEAD was at when the build began")
    r.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)
    r.add_argument("--proof", action="append", default=[], metavar="REF=SUM", help="the sum of its build definition; empty: edited")
    r.add_argument("images", nargs="*")
    m = sub.add_parser("made")
    m.add_argument("--service", required=True)
    m.add_argument("--image", required=True)
    m.add_argument("--sum", required=True)
    m.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)
    m.add_argument("paths", nargs="+")
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    if a.cmd == "made":
        print(made(repo, a.service, a.image, a.sum, a.paths))
        return 0
    if a.cmd == "record":
        try:
            return record(repo, a.since, a.project, a.images, a.head, dict(x.rsplit("=", 1) for x in a.proof if "=" in x))
        except Exception as e:                         # noqa: BLE001 — a record never fails the build that made it
            print(f"[dgo] version record not written: {e} — the build stands", file=sys.stderr)
            return 0
    v = gather(repo, a.project)
    print(json.dumps(v, indent=1, ensure_ascii=False) if a.json else text(v))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(newline="\n")
    sys.exit(main(sys.argv[1:]))
