#!/usr/bin/env python3
"""updates — «עדכונים», the one app that owns every update of a DGO (DGO-3844, the owner's voice msg 6333).

A version is published on the public repository, and the DGO updates through this app, like everyone. This file is
its engine. It reads what this DGO runs, what the public repository offers on its channel, and what the next version
changes, app by app (step 1); and it holds the ONE choice about that version (step 2), which follow takes. The screen
and the API are step 3 (the plan: ci-artifacts/dgo-3844/notes.md on the HP, the simulation linked from the item).

    updates.py status  [--json]                 what runs here and what is offered — no network, the last check
    updates.py check   [--json]                 ask the public repository now (git only), and keep its answer
    updates.py apps    [--version vX.Y.Z] [--json]   what the next (or the named) version changes: core, base, apps
    updates.py history [--json]                 the public releases, newest first, and what this DGO recorded
    updates.py choose  vX.Y.Z all|later|chosen --apps <id>…   record the choice about the newest release
    updates.py choice  [--json]                 the choice recorded, or none
    updates.py settings [auto=on|off] [tell=on|off] [channel=stable|preview]   what a person set, or set it

INSTALLING IS FOLLOW'S, and there is one engine (scripts/follow.sh, release_gate → release_take/take): a release is
its own tag; a patch of the version that runs here is taken by itself; a new version waits for the choice — «all»
(the tag), «chosen» (the core, then each chosen app, a stage at a time) or «later» — and the take backs up, builds,
runs, watches health and rolls back. This app does not install a second way: `choose` writes data/updates/choice.json
({version, choice, apps, at, by}), and follow reads it, with «update without asking» (settings.json's auto), by
`choice --json`. It is the one place of both since DGO-4559: azaria-group's card is gone, and what it kept was handed
over (set_prefs, adopt). A choice for the version follow is taking stands over auto; while nobody set auto, an office
with no azaria-group still takes a new version by itself. Only a DGO that follows the public main (DGO_FOLLOW=main) can
choose, and only about the newest release vX.Y.Z — never an rc, never a patch follow takes by itself regardless
(«later» for it, or «chosen» where its version runs whole): `choose` refuses what would not be read.

WHAT IS KEPT, in data/updates (the door's own data home): state.json (the last check), facts.json (what the door
serves), choice.json, settings.json, and history.jsonl — a line for each version that came to run here (note_install).
AZARIA IN THE GROUP reads `offer` (offer(), through server.py) and tells of it; nothing about a version is decided there.

THE SOURCE is the public repository and nothing else (bina-solution/digital-office): .env's DGO_UPDATES_SOURCE (a
remote's name or a URL) when it names one, else the remote of this checkout whose address ends in that name, else
its address on GitHub. It is read with git alone — `git ls-remote --tags`, and `git fetch` of one tag — never with
GitHub's API: a client cannot read it (DGO-3540, 16.12) and it allows 60 calls an hour to an address. The address is
never printed (the git door's path names a connection); the repository's name is.

THE CHANNEL is the one chosen in the settings, else .env's DGO_UPDATES_CHANNEL: `stable` (the default) offers vX.Y.Z,
`preview` also vX.Y.Z-rc.N.

WHAT IS INSTALLED, in the order it is asked (the releases are the v* tags known here: refs/tags, the ones the
follower fetched into refs/follow/tags/, and the ones a check fetched into refs/dgo-updates/tags/, a namespace of this
app's own, so `git describe` and every other reader of refs/tags see nothing new):
  1. HEAD IS a release's commit — a DGO installed from the public repository and nothing on top;
  2. a release's commit is an ancestor of HEAD — that release, plus the DGO's own commits on top of it (a merge is
     not counted): a version cannot be installed over them (they go upstream, to the DGO's own apps, or to .env),
     and the count is said as a finding, never hidden (DGO-3540: 88–236 such commits per client, 44–148 conflicts
     on a merge);
  3. a release's «Public-copy-of: <sha>» is an ancestor of HEAD — a DGO of ours, on the internal line, that holds
     that release's content (the public tags are exported history, never an ancestor of a line branch);
  4. none of these: unknown, and said so.

WHAT A VERSION CHANGES is the split of the paths between two releases: `apps/<id>/…` is that app's, `platform-base/
<id>/…` that base part's, every other path the core's — the rule scripts/release/changes.py publishes as release.json,
so the screen and the release say the same numbers. (changes.py should import this one once v0.4.3 is out; until
then the two are the same fifteen lines, and test_updates.py holds the two equal.) A moved file counts at its old
path and its new one (`--no-renames`), as release.json counts it.

A release is told by its OBJECT, not its name: the check keeps {tag: object} as the source lists them, and a ref
here counts as that release only when it holds that object. A git answer that does not come (a timeout, a failure)
is said as «not read», never taken as «nothing».

Written by `check`: data/updates/state.json (the last answer: when, the tags, the newest on the channel, an error in
its own words) and refs/dgo-updates/tags/<tag> (the newest release, so `apps` can diff it: fetched, or
named from the follower's tag when that is here already); by `choose`:
data/updates/choice.json. The working tree, HEAD, the branch and refs/tags are never touched here.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time

_HERE = pathlib.Path(__file__).resolve()
# the checkout this file is in (<root>/platform-base/updates/); in the door's container it is /app/updates.py, with
# no checkout above it — there the folder itself stands in, and nothing reads git (server.py, DGO_UPDATES_DATA=/data)
REPO = pathlib.Path(os.environ.get("DGO_UPDATES_REPO") or (_HERE.parents[2] if len(_HERE.parents) > 2 else _HERE.parent))
DATA = pathlib.Path(os.environ.get("DGO_UPDATES_DATA") or REPO / "data" / "updates")
PUBLIC = "bina-solution/digital-office"
PUBLIC_URL = f"https://github.com/{PUBLIC}.git"
NS = "refs/dgo-updates/tags/"
FOLLOW_NS = "refs/follow/tags/"      # the release tags the follower fetched (scripts/follow.sh): read here, never written
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)\.?(\d+))?$")
PRE = {"alpha": 0, "beta": 1, "rc": 2}
NET_S = 60


# ── small pieces ─────────────────────────────────────────────────────────────────────────────────────────────────
class Unread(Exception):
    """git did not give an answer (it failed, or did not answer in time): said as such, never read as «nothing»."""


_SSH: dict = {}


def ssh_command() -> str | None:
    """ssh that never asks for a password (BatchMode) — unless this checkout already says how to ssh
    (core.sshCommand, e.g. with its own key) or the caller's GIT_SSH_COMMAND does: theirs wins."""
    if os.environ.get("GIT_SSH_COMMAND"):
        return None
    if str(REPO) not in _SSH:
        try:
            p = subprocess.run(["git", "-C", str(REPO), "config", "--get", "core.sshCommand"], capture_output=True,
                               text=True, stdin=subprocess.DEVNULL, timeout=30)
            own = p.returncode == 0 and bool(p.stdout.strip())
        except subprocess.TimeoutExpired:
            own = False
        _SSH[str(REPO)] = None if own else "ssh -o BatchMode=yes"
    return _SSH[str(REPO)]


def git(*args: str, timeout: int = 30, need: bool = False) -> tuple[int, str]:
    """Run git in the checkout: (exit code, stdout stripped); `need` raises Unread instead of a non-zero code.
    It never prompts (no terminal, no ssh password, stdin closed), never takes the index lock a `status` would
    refresh (GIT_OPTIONAL_LOCKS=0: other writers share this checkout) and never starts a gc or maintenance.
    Unread says the verb and the exit code only: git's own words can name the source's address."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    ssh = ssh_command()
    if ssh:
        env["GIT_SSH_COMMAND"] = ssh
    cmd = ["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", "-C", str(REPO), *args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        if need:
            raise Unread(f"git {args[0]} did not answer in {timeout} s")
        return 124, ""
    if need and p.returncode:
        raise Unread(f"git {args[0]} failed (exit {p.returncode})")
    return p.returncode, p.stdout.strip()


def env_file() -> dict:
    """The office's .env, KEY=VALUE as compose reads it: quotes and an inline ` #` comment off. Missing → {}."""
    out = {}
    try:
        lines = (REPO / ".env").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not m:
            continue
        v = re.sub(r"\s+#.*$", "", m.group(2)).strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[m.group(1)] = v
    return out


def version_key(tag: str) -> tuple | None:
    """vX.Y.Z[-rc.N] → a key that sorts releases (an rc before its release); None for any other tag."""
    m = TAG.match(tag)
    if not m:
        return None
    maj, mnr, pat, pre, n = m.groups()
    return (int(maj), int(mnr), int(pat), 1 if pre is None else 0, PRE.get(pre or "", 0), int(n or 0))


def on_channel(tag: str, channel: str) -> bool:
    k = version_key(tag)
    return k is not None and (channel == "preview" or k[3] == 1)


def newest(tags, channel: str) -> str | None:
    ok = [t for t in tags if on_channel(t, channel)]
    return max(ok, key=version_key) if ok else None


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


PREFS = {"auto": None, "tell": True, "channel": ""}       # «הגדרות» of the app; None: nobody set it, "": .env's
CHANNELS = ("stable", "preview")


def prefs() -> dict:
    """The app's settings as a person set them (data/updates/settings.json), each checked: a value that is none of a
    key's is that key's default. auto: a new version is taken without a choice (follow reads it, `choice --json`);
    None while nobody chose — off, but an office with no azaria-group takes one by itself then, as it always did ·
    tell: Azaria in the group tells of a version · channel: over .env's DGO_UPDATES_CHANNEL when one is chosen."""
    try:
        doc = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    doc = doc if isinstance(doc, dict) else {}
    out = dict(PREFS)
    for k in ("auto", "tell"):
        if isinstance(doc.get(k), bool):
            out[k] = doc[k]
    if doc.get("channel") in CHANNELS:
        out["channel"] = doc["channel"]
    return out


_prefs_lock = threading.Lock()          # the door answers in threads: a value handed over never crosses a person's


def set_prefs(patch, by: str = "", adopt: bool = False) -> dict:
    """Write what `patch` names into the settings; → prefs(). ValueError, said, for a key or a value that is none.
    `adopt`: the value another app kept until now (azaria-group's «לעדכן בלי לשאול», DGO-4559) — it is taken only
    for a key nobody has set here, so an app that hands its old value again never undoes a person's choice."""
    if not isinstance(patch, dict) or not patch:
        raise ValueError("the settings are sent as an object: auto, tell, channel")
    for k, v in patch.items():
        if k not in PREFS:
            raise ValueError(f"unknown setting «{str(k)[:40]}»: auto, tell, channel")
        if (k == "channel" and v not in CHANNELS) or (k != "channel" and not isinstance(v, bool)):
            raise ValueError("channel is stable or preview" if k == "channel" else f"{k} is on or off")
    with _prefs_lock:
        try:
            doc = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        doc = doc if isinstance(doc, dict) else {}
        new = {k: v for k, v in patch.items() if not (adopt and k in doc)}
        if new:
            write_json("settings.json", {**doc, **new, "at": time.time(), "by": by or ""})
    return prefs()


def settings() -> dict:
    e = env_file()
    channel = prefs()["channel"] or (e.get("DGO_UPDATES_CHANNEL") or "stable").strip().lower()
    return {"channel": channel if channel in CHANNELS else "stable",
            "channel_said": e.get("DGO_UPDATES_CHANNEL", ""),
            # follow's cycle names ITS source (origin, or the linked office's git door) in a name only it sets: the
            # facts are about the release follow takes, so that source wins over .env's (DGO-3844 step 3)
            "source_said": (os.environ.get("DGO_UPDATES_FOLLOW_SOURCE") or e.get("DGO_UPDATES_SOURCE", "")).strip(),
            "follow": e.get("DGO_FOLLOW", "").strip(), "follow_hold": e.get("DGO_FOLLOW_HOLD", "").strip()}


def is_public(url: str) -> bool:
    return bool(re.search(r"bina-solution/digital-office(\.git)?/?$", url))


def source() -> dict:
    """Where releases come from: {"name": the repository's name, "url": for git only — never printed, "via"}. The
    name is the public repository's only when the address IS it; any other address DGO_UPDATES_SOURCE names (a
    mirror, the office's git door, a test) is called «the source DGO_UPDATES_SOURCE names», its address unsaid."""
    said = settings()["source_said"]
    _, remotes = git("remote", "-v")
    urls = {}
    for line in remotes.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            urls.setdefault(parts[0], parts[1])
    if said:
        url, via = (urls[said], f"remote {said} (DGO_UPDATES_SOURCE)") if said in urls else (said, "DGO_UPDATES_SOURCE")
        return {"name": PUBLIC if is_public(url) else "the source DGO_UPDATES_SOURCE names", "url": url, "via": via}
    for name, url in sorted(urls.items()):
        if is_public(url):
            return {"name": PUBLIC, "url": url, "via": f"remote {name}"}
    return {"name": PUBLIC, "url": PUBLIC_URL, "via": "github.com"}


def local_releases() -> dict:
    """Every release ref this checkout holds: {tag: [(ref, object, commit)…]}, refs/tags before the follower's namespace
    and this app's: what follow fetched already is not asked for again (DGO-3844). A name can be held more than once —
    the line's own tag in refs/tags, the public one under FOLLOW_NS or NS — so a
    release is told by its OBJECT (what the public repository lists), never by its name alone."""
    out: dict = {}
    _, refs = git("for-each-ref", "--sort=refname", "--format=%(refname) %(objectname) %(*objectname)", "refs/tags/")
    _, mine = git("for-each-ref", "--sort=refname", "--format=%(refname) %(objectname) %(*objectname)", FOLLOW_NS, NS)
    for line in (refs + "\n" + mine).splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        ref, obj = parts[0], parts[1]
        commit = parts[2] if len(parts) > 2 else obj    # an annotated tag: the commit it points at
        tag = ref.rsplit("/", 1)[-1]
        if version_key(tag) is not None:
            out.setdefault(tag, []).append((ref, obj, commit))
    return out


def public_tags(state: dict | None = None) -> dict:
    """{tag: object} the last good check listed at the source; {} before one. (A state of step 1's first hours kept
    names alone: {tag: None}, matched by name until the next check.)"""
    tags = (read_state() if state is None else state).get("tags") or {}
    return dict.fromkeys(tags) if isinstance(tags, list) else dict(tags)


def releases() -> dict:
    """The releases that count, {tag: commit}. Once a check has listed the source's tags, only those, each by the
    object the source names — a DGO of ours also carries the line's own tags (v0.4.0-rc.1 sits under the HP's HEAD),
    which no client ever installs, and one could share a public tag's name. Before a check, every v* tag here."""
    held, public = local_releases(), public_tags()
    out = {}
    for tag, refs in held.items():
        if public and tag not in public:
            continue
        want = public.get(tag)
        pick = next((r for r in refs if want is None or r[1] == want), None)
        if pick:
            out[tag] = pick[2]
    return out


def merged(rel: dict) -> set:
    """Which of these releases are under HEAD — ONE walk of the history (`for-each-ref --merged`), by commit. Asked
    one by one (`merge-base --is-ancestor`) it was 6.5 s a tag at the HP's load of 45 (measured 20.12)."""
    out = git("for-each-ref", "--merged", "HEAD", "--format=%(objectname) %(*objectname)", "refs/tags/", FOLLOW_NS, NS,
              timeout=180, need=True)[1]
    under = {w for line in out.splitlines() for w in line.split()}
    return {t for t, c in rel.items() if c in under}


def is_ancestor(a: str, b: str = "HEAD") -> bool:
    """Is commit `a` under `b`? A commit this checkout does not hold is not — a client never holds the line commit
    a public release names in «Public-copy-of» (the second reader, 20.12). Only a git that does not answer is Unread."""
    rc, _ = git("cat-file", "-e", f"{a}^{{commit}}")
    if rc == 124:
        raise Unread("git cat-file did not answer in 30 s")
    if rc:
        return False
    rc, _ = git("merge-base", "--is-ancestor", a, b, timeout=180)
    if rc not in (0, 1):
        raise Unread(f"git merge-base did not answer (exit {rc})")
    return rc == 0


def copy_of(commit: str) -> str:
    """The line commit a public release copies («Public-copy-of: <sha>», push-public.sh writes it), or ''. The
    release's commit is held here, so a git that does not answer is Unread, never «no copy»."""
    _, body = git("log", "-1", "--format=%B", commit, timeout=60, need=True)
    m = re.search(r"^Public-copy-of:\s*([0-9a-f]{7,40})\s*$", body, flags=re.M)
    return m.group(1) if m else ""


# ── what runs here ───────────────────────────────────────────────────────────────────────────────────────────────
def installed(count_changed: bool = True) -> dict:
    """What this DGO runs (the module's doc, «WHAT IS INSTALLED»). `count_changed`: also count the tracked files
    that differ from HEAD (a `git status`; the screen says it, a comparison does not need it)."""
    _, head = git("rev-parse", "HEAD")
    _, branch = git("rev-parse", "--abbrev-ref", "HEAD")
    changed = 0
    if count_changed:      # None when git did not answer: «0 changed» would hide what it could not count
        rc, dirty = git("status", "--porcelain", "--untracked-files=no", timeout=180)
        changed = len([x for x in dirty.splitlines() if x.strip()]) if rc == 0 else None
    rel = releases()
    out = {"head": head, "branch": branch, "changed_files": changed,
           "kind": "unknown", "version": None, "own_commits": 0, "line_commit": None, "unread": None}
    order = sorted(rel, key=version_key, reverse=True)
    for tag in order:
        if rel[tag] == head:
            out.update(kind="release", version=tag)
            return out
    try:
        under = merged(rel)
        own = next((t for t in order if t in under), None)
        # a line commit is asked only for releases newer than `own`, newest first: usually the first one answers
        newer = [t for t in order if own is None or version_key(t) > version_key(own)]
        line = next(((t, src) for t in newer for src in [copy_of(rel[t])] if src and is_ancestor(src)), None)
    except Unread as e:
        out.update(kind="unread", unread=str(e))
        return out
    # the newer answer wins: a line DGO also has an old release under it, and holds the newer one's content
    if line and (own is None or version_key(line[0]) >= version_key(own)):
        out.update(kind="line", version=line[0], line_commit=line[1])
    elif own:
        # the DGO's own commits on top of the release (a merge is not one); None when git did not answer
        rc, n = git("rev-list", "--count", "--no-merges", f"{rel[own]}..HEAD", timeout=180)
        out.update(kind="release+own", version=own, own_commits=int(n) if rc == 0 and n.isdigit() else None)
    return out


def read_state() -> dict:
    try:
        return json.loads((DATA / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".state.", dir=str(DATA))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o644)    # follow's cycle checks as root: the screen and `status` read it as anyone
    os.replace(tmp, DATA / "state.json")


def status() -> dict:
    s, src, here, last = settings(), source(), installed(), read_state()
    tags = public_tags(last)
    offered = newest(tags, s["channel"])
    behind = []
    if offered and here["version"]:
        behind = sorted((t for t in tags if on_channel(t, s["channel"])
                         and version_key(t) > version_key(here["version"])), key=version_key)
    return {"source": {"name": src["name"], "via": src["via"]}, "channel": s["channel"], "installed": here,
            "checked_at": last.get("checked_at"), "check_error": last.get("error"),
            "ok_at": last.get("ok_at") or (None if last.get("error") else last.get("checked_at")),
            "offered": offered, "behind": behind, "line": s["follow"], "hold": s["follow_hold"]}


# ── asking the public repository ─────────────────────────────────────────────────────────────────────────────────
def remote_tags(url: str) -> dict:
    """{tag: object} of every release tag at the source (git ls-remote — no objects are fetched)."""
    rc, out = git("ls-remote", "--tags", "--refs", url, timeout=NET_S)
    if rc:
        raise RuntimeError("the public repository did not answer git ls-remote" + (" in time" if rc == 124 else ""))
    tags = {}
    for line in out.splitlines():
        obj, _, ref = line.partition("\t")
        tag = ref.rsplit("/", 1)[-1]
        if ref.startswith("refs/tags/") and version_key(tag) is not None:
            tags[tag] = obj
    return tags


def check() -> dict:
    """Ask the source now. A check that fails keeps the last good answer (its tags, its newest, ok_at) beside its
    own error: an outage must not make the line's tags count again or the offer vanish."""
    s, src, last = settings(), source(), read_state()
    kept = public_tags(last)      # the newest is said again for THIS channel: it may have changed since
    state = {"checked_at": utc_now(), "source": src["name"], "via": src["via"], "channel": s["channel"],
             "tags": kept, "newest": newest(kept, s["channel"]), "ok_at": last.get("ok_at"),
             "fetched": None, "error": None}
    try:
        tags = remote_tags(src["url"])
    except RuntimeError as e:
        state["error"] = str(e)
        return publish(state)
    state.update(tags={t: tags[t] for t in sorted(tags, key=version_key)}, newest=newest(tags, s["channel"]),
                 ok_at=state["checked_at"])
    top = state["newest"]
    # fetched when no ref here holds the object the source names — a line tag of the same name is not it. The newest
    # release vX.Y.Z too where the channel's newest is an rc: that is the one follow takes and a choice is about
    for t in [x for x in dict.fromkeys([top, newest(tags, "stable")]) if x]:
        held = [r[0] for r in local_releases().get(t, []) if r[1] == tags[t]]
        if held:
            # held by the follower alone: named here too, with no network — follow prunes its tags by whichever source
            # answered it, and the installed release must not go unknown with them (the second reader, 29.12)
            if all(r.startswith(FOLLOW_NS) for r in held):
                git("update-ref", f"{NS}{t}", tags[t])
            continue
        rc, _ = git("fetch", "--no-tags", "--no-write-fetch-head", "--quiet", src["url"],
                    f"+refs/tags/{t}:{NS}{t}", timeout=NET_S * 5)
        if rc:
            state["error"] = f"{t} is offered, and fetching it failed (git exit {rc})"
            break
        state["fetched"] = state["fetched"] or t
    return publish(state)


def publish(state: dict) -> dict:
    """A check's answer kept: state.json (this module's own memory) and facts.json beside it (what the door serves and
    a choice is decided on). The facts ride back on the answer, never written into state.json."""
    write_state(state)
    f = facts(state)
    try:
        note_install(f["running"], f["in_part"])
        f["installs"] = installs()[-KEPT:]
    except OSError:
        pass                                # the install's line waits for the next check; the facts are still written
    write_json("facts.json", f)
    return {**state, "facts": f}


# ── what a version changes ───────────────────────────────────────────────────────────────────────────────────────
def split(paths) -> tuple[list, list, int]:
    """Paths of a diff → (apps, base, core): apps and base as [(id, files)], most files first (ties in the diff's
    order), core the count of every other path. A part is a FOLDER — scripts/release/changes.py's rule, kept equal."""
    apps, base, core = {}, {}, 0
    for p in paths:
        parts = p.split("/")
        if len(parts) > 2 and parts[0] == "apps":
            apps[parts[1]] = apps.get(parts[1], 0) + 1
        elif len(parts) > 2 and parts[0] == "platform-base":
            base[parts[1]] = base.get(parts[1], 0) + 1
        else:
            core += 1
    return (sorted(apps.items(), key=lambda kv: -kv[1]), sorted(base.items(), key=lambda kv: -kv[1]), core)


def title(commit: str, root: str, part: str) -> dict:
    rc, raw = git("show", f"{commit}:{root}/{part}/app.json")
    try:
        t = json.loads(raw).get("title") if rc == 0 else None
    except ValueError:
        t = None
    return t if isinstance(t, dict) else {"he": part, "en": part}


def changes(to_tag: str | None = None, from_tag: str | None = None) -> dict:
    """What `to_tag` (default: the newest the last check offered) changes against `from_tag` (default: installed)."""
    rel, last = releases(), read_state()
    here = installed(count_changed=False) if not from_tag else {"version": from_tag}
    to_tag = to_tag or last.get("newest")
    from_tag = from_tag or here["version"]
    if not to_tag:
        if last.get("ok_at"):
            raise LookupError(f"nothing is offered on the {settings()['channel']} channel: name a version with --version")
        raise LookupError("no version to compare: run `dgo updates check` first, or name one with --version")
    if to_tag not in rel:
        raise LookupError(f"{to_tag} is not known here: `dgo updates check` fetches the newest one")
    if not from_tag or from_tag not in rel:
        raise LookupError("what this DGO runs is not a known release, so there is nothing to compare from")
    # --no-renames: a moved file is its old path AND its new one, as release.json counts it (scripts/release/manifest.py)
    rc, out = git("diff", "--no-renames", "--name-only", "-z", rel[from_tag], rel[to_tag], timeout=120)
    if rc:
        raise LookupError(f"git could not compare {from_tag} with {to_tag}")
    paths = [p for p in out.split("\0") if p]
    apps, base, core = split(paths)
    commit = rel[to_tag]
    return {"from": from_tag, "to": to_tag, "files": len(paths), "core": core,
            "base": [{"id": i, "files": n, "title": title(commit, "platform-base", i)} for i, n in base],
            "apps": [{"id": i, "files": n, "title": title(commit, "apps", i)} for i, n in apps],
            "same": from_tag == to_tag}


# ── the one choice (step 2) ──────────────────────────────────────────────────────────────────────────────────────
CHOICES = ("all", "chosen", "later")
APP_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def read_choice() -> dict:
    """The recorded choice, {} when none (or unreadable: a broken record is no choice, as follow reads it)."""
    try:
        rec = json.loads((DATA / "choice.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return rec if isinstance(rec, dict) else {}


def running() -> tuple:
    """The version that runs here AS FOLLOW'S release_gate READS IT: the release under HEAD, or the version taken IN
    PART (release_build's one commit, «Release-Chosen: vX.Y.Z», on HEAD's first-parent line) when that one is newer —
    follow's chosen_here. → (version or None, taken in part). Unread when git does not answer."""
    here = installed(count_changed=False)
    if here["kind"] == "unread":
        raise Unread(here["unread"] or "git did not answer")
    v = here["version"]
    _, body = git("log", "--first-parent", "-n", "1", "--format=%B", "--grep=^Release-Chosen: v", "HEAD",
                  timeout=60, need=True)
    m = re.search(r"^Release-Chosen: (v\d+\.\d+\.\d+)$", body, re.M)
    if m and (v is None or version_key(m.group(1)) > version_key(v)):
        return m.group(1), True
    return v, False


FACTS_SCHEMA = "dgo.updates.v1"
KEPT = 20               # releases and installs the screen shows
STALE_S = 3 * 3600      # follow's cycle checks every 30 min: older facts are nobody's answer (offer(), choose_on())
AHEAD_S = 300           # a check stamped further ahead than this is a clock gone wrong, never fresh for ever


def write_json(name: str, doc: dict) -> None:
    """DATA/<name>, whole or not at all: a temp file, fsync'd (an empty file after a power cut would read as «none»),
    0644 (mkstemp's 0600 would hide it from a reader that runs as another user: follow's cycle, the door's container),
    then one rename."""
    DATA.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=str(DATA))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, DATA / name)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def follow_failed(rel: dict) -> dict | None:
    """The release whose take failed and was rolled back, as follow's own state says it (data/follow/state:
    FAILED_TARGET, the commit it took) — {"version", "at"}, or None: nothing failed, or it was no release."""
    try:
        lines = (REPO / "data" / "follow" / "state").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    kv = dict(x.split("=", 1) for x in lines if "=" in x)
    tag = next((t for t, c in rel.items() if c == kv.get("FAILED_TARGET", "")), None)
    m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)", kv.get("FAILED_AT", ""))
    return {"version": tag, "at": f"{m.group(1)}T{m.group(2)}Z" if m else None} if tag else None


def installs() -> list:
    """What was installed here, oldest first (history.jsonl): one line for each version the check found running."""
    out = []
    try:
        for line in (DATA / "history.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue                    # a line a power cut left half written loses itself alone
            if isinstance(row, dict) and row.get("version"):
                out.append(row)
    except OSError:
        pass
    return out


def note_install(version: str | None, in_part: bool) -> None:
    """A version that runs here and is not the last one written is an install (or a way back), whoever took it: the
    check runs at the end of the cycle that moved the office. The first line is what ran when this began."""
    if not version:
        return
    last = (installs() or [{}])[-1]
    if (last.get("version"), bool(last.get("part"))) == (version, bool(in_part)):
        return
    row = {"version": version, "part": bool(in_part), "from": last.get("version"), "at": utc_now()}
    DATA.mkdir(parents=True, exist_ok=True)
    new = not (DATA / "history.jsonl").exists()
    with open(DATA / "history.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    if new:
        os.chmod(DATA / "history.jsonl", 0o644)


def listing(c: dict, commit: str, full: str) -> dict:
    """A comparison (changes()) in release.json's shape: from, files, core, base, apps — an app the release removes
    marked «removed»: its folder is gone from it, so it is not one to take in part."""
    apps = []
    for a in c["apps"]:
        rc, _ = git("cat-file", "-e", f"{commit}:apps/{a['id']}/app.json")
        if rc == 124:
            raise Unread(f"git did not answer whether {full} still holds {a['id']}")
        apps.append(a if rc == 0 else {**a, "removed": True})
    return {"version": full[1:], "from": c["from"].lstrip("v"), "files": c["files"], "core": {"files": c["core"]},
            "base": c["base"], "apps": apps}


def facts(st: dict | None = None) -> dict:
    """Everything a choice is decided on, and everything the screen «עדכונים» shows, read from git HERE (DGO-3844 step
    3): the last check's answer (`st`, default the state it left), the newest release vX.Y.Z — the one follow takes,
    whatever the channel shows — when it was published, what runs here as follow reads it, and what that release
    changes against it, app by app, in release.json's shape (scripts/release/manifest.py: from, files, core, base,
    apps, an app the release removes marked «removed»). check() writes it as data/updates/facts.json, where the door
    (server.py, a container with no git) serves it and decides a choice on it (choose_on)."""
    s = settings()
    st = read_state() if st is None else st
    out = {"schema": FACTS_SCHEMA, "follow": s["follow"], "channel": s["channel"],
           "checked_at": st.get("checked_at"), "ok_at": st.get("ok_at"), "error": st.get("error"),
           "newest": st.get("newest"), "release": newest(public_tags(st), "stable") if st else None,
           "published_at": None, "running": None, "in_part": False, "unread": None,
           "manifest": None, "manifest_error": None, "brings": None,
           "hold": s["follow_hold"], "failed": None, "releases": [], "installs": []}
    try:
        out["running"], out["in_part"] = running()
    except Unread as e:
        out["unread"] = str(e)
        return out
    full, rel = out["release"], releases()
    out["failed"] = follow_failed(rel)
    out["releases"], out["installs"] = history(rel)["releases"][:KEPT], installs()[-KEPT:]
    if not full or full not in rel:
        return out
    rc, at = git("log", "-1", "--format=%ct", rel[full])
    if rc == 0 and at.isdigit():
        out["published_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(at)))
    try:
        if s["follow"] != "main":
            # the line is offered nothing: it is told what a published version brings, against the one before it
            before = newest([t for t in rel if version_key(t) < version_key(full)], "stable")
            out["brings"] = listing(changes(full, before), rel[full], full) if before else None
        elif out["running"] and version_key(full) > version_key(out["running"]):
            out["manifest"] = listing(changes(full, out["running"]), rel[full], full)
    except (LookupError, Unread) as e:
        out["manifest_error"] = str(e)
    return out


def _age(iso) -> float:
    try:
        at = dt.datetime.strptime(str(iso), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return float("inf")
    return (dt.datetime.now(dt.timezone.utc) - at).total_seconds()


def offer(f: dict, choice: dict | None = None) -> dict:
    """What the group is told of the newest release, from the facts alone — Azaria in the group reads this and decides
    nothing about a version itself (DGO-4559). `state`:
      unread   no fresh answer (never checked, over 3 h old, a clock gone wrong, git silent): nothing is told
      none     the public repository has no release · unknown: what runs here is no release
      line     an office of the internal line: told that a version was published, never offered it
      patch    a fix of the version that runs here: follow takes it by itself
      waiting  a new version: it waits for the one choice · current: it runs here"""
    out = {"state": "unread", "version": None, "running": None, "in_part": False, "published_at": None,
           "list": None, "choice": None, "hold": str(f.get("hold") or ""), "failed": None}
    age = _age(f.get("checked_at"))
    if f.get("schema") != FACTS_SCHEMA or f.get("unread") or not -AHEAD_S <= age <= STALE_S:
        return out
    rel, here = f.get("release"), f.get("running")
    out.update(version=(rel or "")[1:] or None, running=(here or "")[1:] or None, in_part=bool(f.get("in_part")),
               published_at=f.get("published_at"), list=f.get("manifest") or f.get("brings"))
    if not rel:
        out["state"] = "unread" if f.get("error") else "none"
    elif f.get("follow") != "main":
        out["state"] = "line"
    elif not here:
        out["state"] = "unknown"
    elif version_key(rel) <= version_key(here):
        out["state"] = "current"
    else:
        out["state"] = "patch" if version_key(rel)[:2] == version_key(here)[:2] else "waiting"
        c = choice or {}
        if c.get("version") == out["version"] and c.get("choice") in CHOICES:
            out["choice"] = {k: c.get(k) for k in ("version", "choice", "apps", "at", "by")}
        if (f.get("failed") or {}).get("version") == rel:
            out["failed"] = f["failed"]
    return out


def read_facts() -> dict:
    try:
        doc = json.loads((DATA / "facts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def shape(kind: str, apps, follow: str) -> list:
    """What a choice says before any fact is read: its kind, its apps, and a DGO that reads public releases at all."""
    if kind not in CHOICES:
        raise ValueError(f"unknown choice «{kind}»: all, chosen (with --apps) or later")
    if not isinstance(apps, (list, tuple)) or not all(isinstance(a, str) for a in apps):
        raise ValueError("the apps of a choice are a list of app ids")
    names = list(dict.fromkeys(apps))
    if names and kind != "chosen":
        raise ValueError(f"--apps goes with «chosen»; «{kind}» names no app")
    if follow != "main":
        raise ValueError(f"this DGO follows {follow or 'nothing'} (DGO_FOLLOW), not the public releases: "
                         "a choice here would never be read")
    return names


def choose_on(f: dict, version: str, kind: str, apps=None, by: str = "") -> dict:
    """Decide a choice on the facts `f` (facts()) and record it — no git, no network: the door's container calls this
    on the facts the host's last check wrote, `dgo updates choose` on the facts it has just read. A choice follow would
    never read is REFUSED, never recorded with a «recorded» line over nothing: ValueError, said."""
    # no facts: not even the line this DGO follows is known, so that is what is said
    if f.get("schema") != FACTS_SCHEMA or not f.get("checked_at"):
        raise ValueError("Updates has not read the public repository yet (`dgo updates check`): nothing recorded")
    age = _age(f["checked_at"])
    if age > STALE_S:
        raise ValueError(f"the last check was at {f['checked_at']}, over {STALE_S // 3600} hours ago — nobody refreshes "
                         "it, so nothing is decided on it (`dgo updates check`): nothing recorded")
    if age < -AHEAD_S:
        raise ValueError(f"the last check says {f['checked_at']}, ahead of this clock — no answer is decided on: "
                         "nothing recorded")
    names = shape(kind, apps or [], str(f.get("follow") or ""))
    tag = version if version.startswith("v") else f"v{version}"
    if f.get("error"):
        raise ValueError(f"the public repository was not read at the last check ({f['error']}): nothing recorded")
    # follow takes a release vX.Y.Z by its own tag and nothing else, whatever this DGO's channel shows (an rc is none)
    full = f.get("release")
    if not full:
        raise ValueError("the public repository lists no release yet")
    if tag != full:
        raise ValueError(f"the newest release is {full}: follow takes that one, so a choice for {tag} would never be read")
    if f.get("unread"):
        raise ValueError(f"what runs here was not read ({f['unread']}): nothing recorded")
    here, in_part = f.get("running"), bool(f.get("in_part"))
    if here and version_key(tag) <= version_key(here):
        raise ValueError(f"{tag} is not newer than {here}, which runs here")
    if here and version_key(tag)[:2] == version_key(here)[:2]:
        # a patch of the version that runs here: follow takes it by itself — whole, or in part with the same apps
        if kind == "later":
            raise ValueError(f"{tag} is a patch of {here}: follow takes it by itself, and «later» is never read for it")
        if kind == "chosen" and not in_part:
            raise ValueError(f"{tag} is a patch of {here}, which runs here whole: follow takes it whole — «chosen» is "
                             f"read for a patch only where {here} was taken in part")
    if kind == "chosen":
        if not names or not all(isinstance(a, str) and APP_ID.match(a) for a in names):
            raise ValueError("«chosen» names its apps: --apps <id>…")
        man = f.get("manifest")
        if not isinstance(man, dict) or not isinstance(man.get("apps"), list):
            why = f.get("manifest_error") or "what it changes here was not read"
            raise ValueError(f"only «all» can be chosen for {tag}: {why}")
        offered = [a["id"] for a in man["apps"] if isinstance(a, dict) and not a.get("removed")]
        bad = [a for a in names if a not in offered]
        if bad:
            raise ValueError(f"{tag} does not change {', '.join(bad)} — it changes: {', '.join(offered) or 'no app'}")
        names = [a for a in offered if a in names]          # the version's order (most files first), each once
    rec = {"version": tag[1:], "choice": kind, "apps": names, "at": time.time(), "by": by or ""}
    write_json("choice.json", rec)
    return rec


def choose(version: str, kind: str, apps=None, by: str = "") -> dict:
    """Record the office's ONE choice about the newest public release: «all» of it, the core and «chosen» apps, or
    «later». follow takes it (scripts/follow.sh release_gate reads `choice --json`). The public repository is asked
    NOW, never from an old answer: a choice for a version follow has already moved past is never read."""
    shape(kind, apps or [], settings()["follow"])          # said before the network is asked
    st = check()
    if st["error"]:
        raise ValueError(f"the public repository was not read now ({st['error']}): nothing recorded")
    return choose_on(st["facts"], version, kind, apps, by)


def history(rel: dict | None = None) -> dict:
    rel = releases() if rel is None else rel
    rows = []
    for tag in sorted(rel, key=version_key, reverse=True)[:KEPT]:
        _, at = git("log", "-1", "--format=%cI", rel[tag])
        rows.append({"version": tag, "at": at, "commit": rel[tag][:12]})
    return {"releases": rows, "installs": installs()}


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────
def say(line: str) -> None:
    print(f"[updates] {line}")


def show_status(st: dict) -> None:
    h = st["installed"]
    n = h["changed_files"]
    at = f"{h['branch']}@{h['head'][:9]}" + (" · tracked files not counted (git status did not answer)" if n is None
                                             else f" · {n} tracked file(s) changed" if n else "")
    say(f"source     {st['source']['name']} (via {st['source']['via']}) · channel {st['channel']}")
    if h["kind"] == "release":
        say(f"installed  {h['version']}, as published · {at}")
    elif h["kind"] == "release+own":
        own = "own commits not counted (git did not answer)" if h["own_commits"] is None else \
              f"{h['own_commits']} own commit(s) on top"
        say(f"installed  {h['version']} + {own} · {at}")
        if h["own_commits"] != 0:
            say("           a version is installed as it is, never merged over them: each moves once — a product fix "
                "upstream, an app of its own to its own repository, a setting to .env")
    elif h["kind"] == "line":
        say(f"installed  {h['version']}'s content, through the internal line ({h['line_commit'][:9]} is in HEAD) · {at}")
    elif h["kind"] == "unread":
        say(f"installed  not read: {h['unread']} · {at}")
    else:
        say(f"installed  unknown: no release known here is HEAD, under it, or copied from under it · {at}")
    when = f"checked {st['ok_at']}"
    if not st["checked_at"]:
        say("offered    not checked yet — dgo updates check")
    elif st["check_error"]:
        say(f"offered    the last check ({st['checked_at']}) failed: {st['check_error']}")
        when = f"the last good check, {st['ok_at']}" if st["ok_at"] else ""
    if not st["checked_at"] or not when:
        pass
    elif not st["offered"]:
        say(f"offered    nothing on the {st['channel']} channel ({when})")
    elif st["behind"]:
        say(f"offered    {st['offered']} — {len(st['behind'])} version(s) ahead: {' '.join(st['behind'])} "
            f"({when}) · dgo updates apps")
    else:
        say(f"offered    {st['offered']} is the newest {st['channel']} version — up to date ({when})")
    if st["line"]:
        say(f"line       this DGO also takes the internal line (DGO_FOLLOW={st['line']}): ours only, never a client's")
    if st["hold"]:
        say(f"hold       {st['hold']} (follow's DGO_FOLLOW_HOLD, until this app holds updates itself — step 2)")


def show_changes(c: dict) -> None:
    if c["same"]:
        say(f"{c['to']} is what this DGO runs — nothing to change")
        return
    say(f"{c['from']} → {c['to']}: {c['files']} file(s) · core {c['core']} · {len(c['base'])} base part(s) · "
        f"{len(c['apps'])} app(s)")
    for kind in ("base", "apps"):
        for x in c[kind]:
            say(f"  {kind:<4} {x['id']:<22} {x['files']:>4} file(s)  {x['title'].get('he', '')}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="dgo updates", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    for v in ("status", "check", "apps", "history", "choice"):
        p = sub.add_parser(v)
        p.add_argument("--json", action="store_true")
        if v == "apps":
            p.add_argument("--version", help="the version to compare with (default: the newest offered)")
            p.add_argument("--from", dest="from_tag", help="the version to compare from (default: installed)")
    p = sub.add_parser("settings")
    p.add_argument("set", nargs="*", metavar="key=value", help="auto=on|off · tell=on|off · channel=stable|preview")
    p.add_argument("--by", default="")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("choose")
    p.add_argument("version", help="the newest release offered, vX.Y.Z")
    p.add_argument("kind", choices=CHOICES)
    p.add_argument("--apps", nargs="+", default=[], help="with «chosen»: the apps to take with the core")
    p.add_argument("--by", default="", help="who chose (default: the user running it)")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.verb == "choose":
        try:
            who = getpass.getuser()
        except (OSError, KeyError, ImportError):
            who = "?"
        try:
            rec = choose(a.version, a.kind, a.apps, a.by or f"cli:{who}")
        except (ValueError, OSError) as e:
            why = str(e) if isinstance(e, ValueError) else f"{DATA / 'choice.json'} could not be written ({e.strerror or e})"
            print(json.dumps({"error": why}, ensure_ascii=False)) if a.json else say(f"not recorded: {why}")
            return 4
        if a.json:
            print(json.dumps(rec, ensure_ascii=False, indent=1))
        else:
            say(f"recorded: v{rec['version']} «{rec['choice']}»" + (f" — {' '.join(rec['apps'])}" if rec["apps"] else "")
                + "; follow takes it at its next cycle (`dgo follow` runs one now)")
        return 0
    if a.verb == "settings":
        try:
            pairs = dict(x.split("=", 1) if "=" in x else (x, "") for x in a.set)
            words = {"on": True, "off": False}
            now = set_prefs({k: v if k == "channel" else words.get(v, v) for k, v in pairs.items()}, a.by or "cli") \
                if pairs else prefs()
        except (ValueError, OSError) as e:
            why = str(e) if isinstance(e, ValueError) else f"{DATA / 'settings.json'} could not be written ({e.strerror or e})"
            print(json.dumps({"error": why}, ensure_ascii=False)) if a.json else say(f"not set: {why}")
            return 4
        now["channel"] = settings()["channel"]
        if a.json:
            print(json.dumps(now, ensure_ascii=False))
        else:
            say(f"auto {'not set' if now['auto'] is None else 'on' if now['auto'] else 'off'} (a new version is taken without a choice) · "
                f"tell {'on' if now['tell'] else 'off'} (Azaria in the group tells of a version) · channel {now['channel']}")
        return 0
    if a.verb == "choice":
        rec = read_choice()
        if a.json:
            print(json.dumps({"auto": prefs()["auto"], "choice": rec}, ensure_ascii=False))
        elif rec:
            try:
                at = dt.datetime.fromtimestamp(float(rec.get("at") or 0), dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ")
            except (TypeError, ValueError, OverflowError, OSError):
                at = "at an unreadable time"
            say(f"v{rec.get('version')} «{rec.get('choice')}»" + (f" — {' '.join(rec.get('apps') or [])}" if rec.get("apps") else "")
                + f", recorded {at}" + (f" by {rec['by']}" if rec.get("by") else ""))
        else:
            say("no choice recorded")
        return 0
    if a.verb == "status":
        st = status()
        print(json.dumps(st, ensure_ascii=False, indent=1)) if a.json else show_status(st)
        return 0
    if a.verb == "check":
        st = check()
        if a.json:
            print(json.dumps(st, ensure_ascii=False, indent=1))
        elif st["error"]:
            say(f"check failed: {st['error']}")
        else:
            say(f"{st['source']}: {len(st['tags'])} release(s); newest on {st['channel']}: {st['newest'] or 'none'}"
                + (f" (fetched into {NS})" if st["fetched"] else ""))
            show_status(status())
        return 2 if st["error"] else 0
    if a.verb == "apps":
        try:
            c = changes(a.version, a.from_tag)
        except LookupError as e:
            say(str(e))
            return 3
        print(json.dumps(c, ensure_ascii=False, indent=1)) if a.json else show_changes(c)
        return 0
    h = history()
    if a.json:
        print(json.dumps(h, ensure_ascii=False, indent=1))
    else:
        for r in h["releases"]:
            say(f"{r['version']:<10} published {r['at']}")
        say(f"{len(h['installs'])} install(s) recorded here" + ("" if h["installs"] else " (the next check writes the first)"))
        for r in h["installs"]:
            say(f"{r['version']:<10} seen running {r.get('at')}" + (f", from {r['from']}" if r.get("from") else "")
                + (" (in part)" if r.get("part") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
