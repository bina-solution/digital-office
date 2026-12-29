"""versions — «גרסאות» of כל מקביל: which batch of the line each office holds, and what the line published.

The owner, 2026-11-26 (msg 1949, DGO-2612): «איך כל העדכונים שעשינו בימים האחרונים וזה עדיין בגרסה ישנה ? חייב ניהול
עדכונים מאורגן גם לליבת הלשכה וגם לכל יישום … ללחוץ לחיצה ארוכה על "כל מקביל" למעלה ולבחור בגרסאות ואז אני רואה מפה של
כל מי שאני עוקב אחריו ואת העדכונים שהם פרסמו». This is that screen's one source: GET /api/versions.

THE SAME READING AS `dgo versions status` (platform-base/updates/core/versions, DGO-2138), so the screen and the verb never
disagree:
  - the line is <remote>/<DGO_FOLLOW> (dgo-stable when it is empty) on the remote where it is newest (a tie: more
    «-dgo» branches, then the name) — a client office follows the public copy's main (DGO-3540);
  - an office is a `<name>-dgo` branch, its newest copy on any remote, and THIS office its own local branch, whatever
    its name (a client's is office/<name>); a release tag (vX.Y.Z) names the commit it marks, and counts as published;
  - an office holds the newest first-parent commit of the line its tip reaches; behind = the line's first-parent commits
    after it (one `rev-list --count` per office); ahead = its commits not on the line yet.
ON TOP, for the screen:
  - the batches the line published (scripts/version.py's BATCH_RE), when, and by which offices: the authors of the
    commits each batch carries name their office («Bina Claude (hp-laptop)»);
  - what this office still lacks, per app: the files the line changed since the commit it holds;
  - the follow's last cycle (data/follow/state, scripts/follow.sh): whether it took, and why not.
READ-ONLY. git runs with --no-optional-locks against the checkout's .git mounted read-only, and never fetches: the refs
are as the office last fetched them, and the answer says when (FETCH_HEAD's time). One reading is kept for TTL seconds
and redone in the background: on the HP's C: drive one reading took 53 s (measured 2026-12-03).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import threading
import time
from typing import Any

GIT_DIR = os.environ.get("VERSIONS_GIT_DIR", "/repo.git")
FOLLOW_STATE = os.environ.get("VERSIONS_FOLLOW_STATE", "/follow/state")
LINE = "dgo-stable"
DEPTH = 400              # the Go reader's bound: the chain read; an office further back is found by --skip
BATCHES = 30             # the published batches the screen lists
TTL = float(os.environ.get("VERSIONS_TTL", "300"))
RETRY = 30.0             # a failed reading is asked again this soon: on drvfs git's EIO comes in bursts (2026-12-03)
STUCK = 900.0            # a background reading older than this is given up on, and the next ask starts another
BATCH_RE = re.compile(r"^(?:line: |\S+ → dgo-stable, )?batch (\d+)\b")   # scripts/version.py's
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")                            # scripts/version.py's: a release
AUTHOR_OFFICE = re.compile(r"\(([A-Za-z0-9._-]+)\)\s*$")                 # «Bina Claude (hp-laptop)»
# A branch as a person names its office (AGENTS.md's table of offices and branches; DGO-2026's client herds). A branch
# not named here is shown by its own name, so a new office never needs this map to appear.
NAMES = {
    "mac-dgo": ("Mac", "macbook", "herd"), "hp-dgo": ("HP", "hp-laptop", "herd"),
    "vps1-dgo": ("vps1", "vps1", "herd"), "dell-dgo": ("Dell", "dell", "herd"),
    "claude-dgo": ("claude-cloud", "claude-cloud", "sandbox"),
    "exw-vps-dgo": ("EXW · השרת", "exw", "client"), "exw-wtablet-dgo": ("EXW · הטאבלט", "exw-tablet", "client"),
    "exf-dgo": ("EXF", "examplef", "client"),
}
# what is the office's core and not an app: the compiler, the base layers, the scripts, the command itself
CORE_DIRS = ("platform/", "platform-base/", "scripts/", "packaging/")
CORE_FILES = ("dgo", "dgo.cmd", "bbox", "bbox.cmd", "compose.yml")   # the old name's shims stay core until cli-108


class GitError(RuntimeError):
    pass


def git(*args: str, ok_codes: tuple[int, ...] = (0,)) -> str:
    """git, read-only. A call that fails on an I/O error is asked again on a short backoff: a checkout on a Windows
    drive (drvfs) hands back EIO in bursts (platform/manager/datahome.py, read_text) — measured here on 2026-12-03,
    every git call of one reading failed «unable to open loose object … Input/output error» for minutes. Output is read
    as UTF-8 with replacement: one author or subject in another encoding must not fail the whole screen."""
    env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="*",
               GIT_TERMINAL_PROMPT="0")
    for wait in (0.5, 1, 2, 4, 0):
        p = subprocess.run(["git", "--no-optional-locks", "--git-dir", GIT_DIR, *args], capture_output=True,
                           encoding="utf-8", errors="replace", timeout=90, env=env)
        if p.returncode in ok_codes:
            return p.stdout.strip()
        if "Input/output error" not in p.stderr or not wait:
            break
        time.sleep(wait)
    raise GitError(f"git {args[0]}: {(p.stderr or p.stdout).strip()[:200]}")


def label(subject: str, sha: str, tags: dict[str, str] | None = None) -> str:
    m = BATCH_RE.match(subject)
    if m:
        return f"batch {m.group(1)}"
    return (tags or {}).get(sha) or sha[:9]


def release_tags() -> dict[str, str]:
    """commit → its release tag (vX.Y.Z), the newest when one commit carries several. The public line's first-parent
    chain is one exported commit per release, each tagged (bina-solution/digital-office main, measured 2026-12-19:
    v0.3.12 → v0.4.0 → v0.4.1 → v0.4.2), so a tag is what names the release an office holds. Read where follow.sh keeps
    the ones it fetches too (refs/follow/tags, its tag_at), as it does."""
    out: dict[str, tuple[tuple[int, ...], str]] = {}
    for ln in git("for-each-ref", "--format=%(objectname)\t%(*objectname)\t%(refname:lstrip=-1)",
                  "refs/follow/tags/v*", "refs/tags/v*").splitlines():
        sha, peeled, name = (ln.split("\t") + ["", ""])[:3]
        m = TAG_RE.match(name)
        if not m:
            continue
        key, c = tuple(int(x) for x in m.groups()), peeled or sha
        if c not in out or key > out[c][0]:
            out[c] = (key, name)
    return {c: v[1] for c, v in out.items()}


def line_remote(line: str = LINE) -> str:
    when: dict[str, int] = {}
    offices: dict[str, int] = {}
    for ln in git("for-each-ref", "--format=%(refname)\t%(committerdate:unix)", "refs/remotes/").splitlines():
        ref, _, t = ln.partition("\t")
        rest = ref.removeprefix("refs/remotes/")
        remote, _, branch = rest.partition("/")
        if not branch or "/" in branch:
            continue
        if branch == line:
            when[remote] = int(t or 0)
        elif branch.endswith("-dgo"):
            offices[remote] = offices.get(remote, 0) + 1
    if not when:
        raise GitError(f"no remote here carries {line}: the line was never fetched")
    return sorted(when, key=lambda r: (-when[r], -offices.get(r, 0), r))[0]


def office_tips(here: str) -> list[dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    out = git("for-each-ref", "--format=%(refname)\t%(objectname)\t%(committerdate:unix)", "refs/remotes/", "refs/heads/")
    for ln in out.splitlines():
        f = ln.split("\t")
        if len(f) != 3:
            continue
        if f[0].startswith("refs/heads/"):
            branch = f[0].removeprefix("refs/heads/")
            if not here or branch != here:
                continue                       # a local branch speaks only for this office
            src = "local"                      # …whatever its name: a client's is office/<name> (DGO-3540)
        else:
            src, _, branch = f[0].removeprefix("refs/remotes/").partition("/")
            if not branch.endswith("-dgo") or "/" in branch:
                continue
        t = int(f[2] or 0)
        cur = best.get(branch)
        if cur is None or (cur["from"] != "local" and (src == "local" or t > cur["at"])):
            best[branch] = {"branch": branch, "sha": f[1], "from": src, "at": t}
    return list(best.values())


def iso(t: int | float | None) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds") if t else ""


def follow_state(path: str = FOLLOW_STATE) -> dict[str, str]:
    """The follow's last cycle as scripts/follow.sh wrote it (KEY=VALUE), only the keys the screen says."""
    keep = ("LAST_AT", "LAST_RESULT", "LAST_DETAIL", "FAILED_TARGET", "FAILED_AT", "TAKING_WHAT")
    out: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                k, sep, v = ln.rstrip("\n").partition("=")
                if sep and k in keep:
                    out[k.lower()] = v
    except OSError:
        pass
    return out


def area_of(path: str) -> tuple[str, str]:
    """(kind, id) of a changed file: an app's own folder, a base layer, the office's core, else what it is under."""
    parts = path.split("/")
    if parts[0] == "apps" and len(parts) > 2:
        return "app", parts[1]
    if parts[0] == "platform-base" and len(parts) > 2:
        return "core", parts[1]
    if path.startswith(CORE_DIRS) or path in CORE_FILES:
        return "core", "core"
    return "other", parts[0]


def office_of(tip: dict[str, Any], here: str, line_ref: str, chain: list[dict[str, Any]],
              tags: dict[str, str] | None = None) -> dict[str, Any]:
    name, office_id, kind = NAMES.get(tip["branch"],
                                      (tip["branch"].removeprefix("office/").removesuffix("-dgo"), "", "other"))
    o: dict[str, Any] = {"branch": tip["branch"], "name": name, "office": office_id, "kind": kind,
                         "from": tip["from"], "tip": tip["sha"][:9], "tip_at": iso(tip["at"]),
                         "here": tip["branch"] == here, "holds": "", "holds_sha": "", "holds_at": "",
                         "behind": -1, "batches_behind": -1, "ahead": 0, "error": ""}
    try:
        k = int(git("rev-list", "--first-parent", "--count", line_ref, "^" + tip["sha"]) or 0)
        held = chain[k] if k < len(chain) else None
        if held is None:
            # further back than the chain read: the commit at that depth, as the Go reader finds it — an office
            # that old is the worst case, never «off the line»
            ln = git("log", "--first-parent", f"--skip={k}", "-n", "1", "--format=%H\t%ct\t%s", line_ref)
            sha, t, subject = (ln.split("\t", 2) + ["", ""])[:3]
            if len(sha) >= 9:
                held = {"sha": sha, "at": int(t or 0), "subject": subject, "label": label(subject, sha, tags)}
        if held:
            o.update(holds=held["label"], holds_sha=held["sha"][:9], holds_at=iso(held["at"]), behind=k,
                     batches_behind=sum(1 for c in chain[:k] if c["published"]))
        o["ahead"] = int(git("rev-list", "--count", f"{line_ref}..{tip['sha']}") or 0)
    except GitError as e:                       # one unreadable office never fails the others
        o["error"] = str(e)
    return o


def read(here: str, follow: str) -> dict[str, Any]:
    # The line is the branch this office follows (DGO_FOLLOW), as scripts/version.py reads it: dgo-stable for the herd,
    # main of the public copy for a client office. Read as dgo-stable always, every client's card said «המעקב לא נקרא —
    # no remote here carries dgo-stable» and never offered the update (Exampler, 2026-12-19, DGO-3540).
    line = follow or LINE
    remote = line_remote(line)
    line_ref = f"refs/remotes/{remote}/{line}"
    tags = release_tags()
    chain = []
    for ln in git("log", "--first-parent", "-n", str(DEPTH), "--format=%H\t%ct\t%an\t%s", line_ref).splitlines():
        sha, t, author, subject = (ln.split("\t", 3) + ["", "", ""])[:4]
        if len(sha) >= 9:
            chain.append({"sha": sha, "at": int(t or 0), "author": author, "subject": subject,
                          "label": label(subject, sha, tags),
                          "published": bool(BATCH_RE.match(subject)) or sha in tags})   # a batch, or a release
    if not chain:
        raise GitError(f"the line {line_ref} has no commits")
    offices = [office_of(t, here, line_ref, chain, tags) for t in office_tips(here)]
    offices.sort(key=lambda o: (not o["here"], o["kind"] != "herd", o["name"].lower()))

    me = next((o for o in offices if o["here"]), None)
    # A batch is published by the offices whose commits it carries: the line's first-parent commits since the batch
    # before it, each author naming its office («Bina Claude (hp-laptop)»), the batch's own commit included (it is
    # usually the coordinator's, «user», which names none).
    names = {v[1]: v[0] for v in NAMES.values()}
    batches, carried = [], set()
    for i in range(len(chain) - 1, -1, -1):
        c = chain[i]
        m = AUTHOR_OFFICE.search(c["author"])
        if m:
            carried.add(m.group(1))
        if not c["published"]:
            continue
        summary = BATCH_RE.sub("", c["subject"]).lstrip(" :—-–").strip()
        batches.append({"label": c["label"], "sha": c["sha"][:9], "at": iso(c["at"]), "summary": summary,
                        "by": [names.get(o, o) for o in sorted(carried)],
                        "here": bool(me) and me["behind"] >= 0 and i >= me["behind"]})
        carried = set()
    batches = batches[::-1][:BATCHES]

    pending: dict[tuple[str, str], int] = {}
    if me and me["behind"] > 0 and me["holds_sha"]:
        # -z: a Hebrew file name comes back as it is, not quoted into «other»
        for path in git("diff", "--name-only", "-z", me["holds_sha"], line_ref).split("\0"):
            if path:
                key = area_of(path)
                pending[key] = pending.get(key, 0) + 1
    waiting = [{"kind": k, "id": i, "files": n} for (k, i), n in sorted(pending.items(), key=lambda kv: -kv[1])]

    fetched = ""
    try:
        fetched = iso(os.stat(os.path.join(GIT_DIR, "FETCH_HEAD")).st_mtime)
    except OSError:
        pass
    return {"remote": remote, "follow": follow or LINE, "here": here, "fetched_at": fetched,
            "line": {"label": chain[0]["label"], "sha": chain[0]["sha"][:9], "at": iso(chain[0]["at"]),
                     "subject": chain[0]["subject"]},
            "offices": offices, "batches": batches, "waiting": waiting, "follow_state": follow_state()}


_lock = threading.Lock()          # guards _cache
_first = threading.Lock()         # one first reading, however many ask for it at once
_cache: dict[str, Any] = {"at": 0.0, "body": None, "busy": 0.0}


def _read_now() -> dict[str, Any]:
    here = os.environ.get("DGO_BRANCH", "").strip()
    follow = os.environ.get("DGO_FOLLOW", "").strip()
    now = time.time()
    try:
        body = read(here, follow)
        body["ok"] = True
    except Exception as e:  # noqa: BLE001 — said on the screen, and asked again after RETRY
        body = {"ok": False, "error": f"{type(e).__name__}: {e}", "here": here, "follow": follow or LINE,
                "follow_state": follow_state()}
    body["office_id"] = os.environ.get("DGO_OFFICE_ID", "")
    body["read_at"] = iso(now)
    return body


def _keep(body: dict[str, Any]) -> None:
    """Store a reading. A failed one never replaces a good one: the good stays, saying the last try failed and why."""
    now = time.time()
    if body.get("ok"):
        _cache.update(at=now, body=body)
    elif _cache["body"] is not None and _cache["body"].get("ok"):
        _cache.update(at=now - TTL + RETRY, body=dict(_cache["body"], last_error=body.get("error", "")))
    else:
        _cache.update(at=now - TTL + RETRY, body=body)


def _refresh() -> None:
    try:
        body = _read_now()
        with _lock:
            _keep(body)
    finally:
        with _lock:
            _cache["busy"] = 0.0


def snapshot() -> dict[str, Any]:
    """The last reading at once. A reading older than TTL is redone in the background (one at a time; one stuck longer
    than STUCK — a git child in uninterruptible drvfs I/O — is given up on) and the screen gets it on its next ask.
    Only the very first ask waits for a reading, and asks that come meanwhile wait for that same one."""
    with _lock:
        body, now = _cache["body"], time.time()
        if body is not None:
            busy = bool(_cache["busy"]) and now - _cache["busy"] < STUCK
            if now - _cache["at"] >= TTL and not busy:
                _cache["busy"] = now
                threading.Thread(target=_refresh, name="versions-refresh", daemon=True).start()
                busy = True
            return dict(body, refreshing=busy)
    with _first:
        with _lock:
            if _cache["body"] is not None:
                return _cache["body"]
        body = _read_now()
        with _lock:
            _keep(body)
            return _cache["body"]
