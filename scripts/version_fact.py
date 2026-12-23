#!/usr/bin/env python3
"""version_fact — which version THIS DGO is on, as a fact an app can read without git (DGO-3510, msg 4989).

    scripts/version_fact.py [write|show] [--repo DIR]

`write` puts it in .generated/registry/version.json — the compiled registry every app that needs the office's facts
already mounts read-only at /registry (azaria-group reads its language there) — and only where the checkout has been
compiled (a probe worktree has no registry: nothing is written). `show` prints it. The fact is `git describe` of the
v* tags at HEAD: the nearest tag, how many commits came after it, the commit, the branch.

Who writes it: the git hook reference-transaction, once any move of HEAD, a branch or a v* tag is done — a commit, a
merge, a rebase and its abort, a checkout, a follow's `git reset --keep` (no other hook runs for a reset); post-checkout
after a checkout or switch, which a git before 2.46 does not report to reference-transaction when only HEAD's branch
changes (DGO-3520) — and `dgo run` after its render (a fresh clone, whose hooks were not wired yet). In every DGO: it is not in scripts/release,
which the public copy leaves out. Never fails its caller: a git that cannot answer leaves the last fact in place and
says why on stderr. Stdlib only.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

SCHEMA = "dgo.version.v1"
DESCRIBED = re.compile(r"^(?P<tag>.+)-(?P<ahead>\d+)-g(?P<sha>[0-9a-f]+)$")


# Asked as whoever runs it — root under WSL included (dgo.cmd's run, the desktop app's decision through `wsl -u root`),
# where git calls the owner's checkout dubious and answers nothing: safe.directory, as lib.sh and progress.py ask.
GIT = ["git", "-c", "safe.directory=*"]


def git(repo, *args):
    r = subprocess.run([*GIT, "-C", repo, *args], capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else None


def fact(repo):
    commit = git(repo, "rev-parse", "--verify", "-q", "HEAD^{commit}")
    if not commit:
        r = subprocess.run([*GIT, "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        raise RuntimeError("HEAD is no commit in %s (git: %s)" % (repo, (r.stderr.strip() or "no answer")[:200]))
    described = git(repo, "describe", "--tags", "--long", "--match", "v[0-9]*", commit) or ""
    m = DESCRIBED.match(described)
    tag, ahead = (m.group("tag"), int(m.group("ahead"))) if m else ("", int(git(repo, "rev-list", "--count", commit) or 0))
    copy = copied(repo, commit, tag)
    if copy:
        tag, ahead = copy[0], copy[1]
    return {
        "schema": SCHEMA,
        "version": tag[1:] if tag.startswith("v") else tag,
        "tag": tag,
        "ahead": ahead,
        "describe": described,
        "source": copy[2] if copy else "",
        "commit": commit,
        "branch": git(repo, "symbolic-ref", "-q", "--short", "HEAD") or "",
        "at": git(repo, "log", "-1", "--format=%cI", commit) or "",
        "origin": origin_of(repo),
        "part": part_of(repo, commit, tag),
    }


def vkey(v):
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", v or "")
    return tuple(int(x) for x in m.groups()) if m else None


def order(v):
    """A version's place: 0.3.12 < 0.4.0-rc.1 < 0.4.0 (a pre-release before its release); None for no version."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:-(.+))?$", v or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if m.group(4) else 1, m.group(4) or "") if m else None


def copied(repo, commit, tag):
    """The newest release whose SOURCE is in HEAD, when it is newer than the tag `git describe` found: (tag, ahead,
    source), or None. Since v0.4.1 a v* tag sits on the public copy, which is never in the line, and the copy names its
    source in its message, «Public-copy-of: <line commit>» (push-public.sh). `git describe` passed over those tags, and
    every office on the line said «0.4.0-rc.1 + 1,329» while it held 0.4.2's source (DGO-3791). Newest first, so the
    first source in HEAD ends the search: a few git calls for each move of HEAD."""
    here = order(tag)
    tags = sorted((t for t in (git(repo, "tag", "-l", "v[0-9]*") or "").split() if vkey(t)), key=order, reverse=True)
    for t in tags:
        if here is not None and order(t) <= here:
            break
        body = git(repo, "log", "-1", "--format=%B", t) or ""
        named = [x.split(":", 1)[1].strip() for x in body.splitlines() if x.startswith("Public-copy-of:")]
        src = named[-1] if named else ""              # the last one, as push-public.sh reads it (`tail -1`)
        if not re.fullmatch(r"[0-9a-f]{40}", src):
            continue
        r = subprocess.run([*GIT, "-C", repo, "merge-base", "--is-ancestor", src, commit], capture_output=True, timeout=30)
        if r.returncode == 0:
            return t, int(git(repo, "rev-list", "--count", "%s..%s" % (src, commit)) or 0), src
    return None


def part_of(repo, commit, tag):
    """The release this DGO took IN PART — scripts/follow.sh's release_build: ONE commit on its first-parent line whose
    message says «Release-Chosen: vX.Y.Z» and «Release-Apps: <app> …» (DGO-3510 step 5b) — while it is newer than the
    tag HEAD is described from (a whole take of a later version ends it): {"version", "apps"}, or None. `version`
    stays the tag's: the core and those apps are the release's, the other apps are not."""
    body = git(repo, "log", "--first-parent", "-n", "1", "--format=%B", "--grep=^Release-Chosen: v", commit) or ""
    v = next((x.split(":", 1)[1].strip() for x in body.splitlines() if x.startswith("Release-Chosen:")), "")
    apps = next((x.split(":", 1)[1].split() for x in body.splitlines() if x.startswith("Release-Apps:")), [])
    if vkey(v) is None or (vkey(tag) is not None and vkey(v) <= vkey(tag)):
        return None
    return {"version": v[1:] if v.startswith("v") else v, "apps": apps}


def origin_of(repo):
    """owner/name of the repository this DGO takes its code from (origin's last two path parts): the public one for a
    DGO that takes public releases, the dev one for an office on the release line. Never the address: it can carry a
    token."""
    m = re.search(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/*$", git(repo, "remote", "get-url", "origin") or "")
    return "%s/%s" % (m.group(1), m.group(2)) if m else ""


def write(repo):
    reg = os.path.join(repo, ".generated", "registry")
    if not os.path.isdir(reg):
        return None                                   # never compiled here: no app reads this checkout
    text = json.dumps(fact(repo), ensure_ascii=False, indent=1) + "\n"
    path = os.path.join(reg, "version.json")
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return path
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".version.", suffix=".tmp", dir=reg)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)                          # a root hook's umask 077 never hides it from the apps
        if os.geteuid() == 0:                         # …and a root hook leaves it the checkout's, as .generated is
            st = os.stat(reg)
            os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)                            # a full disk leaves no half file behind
        except OSError:
            pass
        raise
    return path


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    repo = ""
    if "--repo" in argv:
        i = argv.index("--repo")
        repo = argv[i + 1] if i + 1 < len(argv) else ""
        del argv[i:i + 2]
    verb = argv[0] if argv else "show"
    if verb not in ("write", "show"):
        print("usage: version_fact.py [write|show] [--repo DIR]", file=sys.stderr)
        return 2
    repo = repo or git(os.getcwd(), "rev-parse", "--show-toplevel") or os.getcwd()
    try:
        if verb == "show":
            print(json.dumps(fact(repo), ensure_ascii=False, indent=1))
        else:
            write(repo)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print("version_fact.py: the version fact was not %s — %s" % ("written" if verb == "write" else "read", e),
              file=sys.stderr)
        return 0 if verb == "write" else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
