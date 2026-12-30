#!/usr/bin/env python3
"""test_prune.py — the declared cleanup keeps each app's newest rollback tag, every image a container holds, and the
stopped container of every service its project still declares (DGO-2874); the rest, orphans, go (DGO-3883).

The engine is faked with docker's own rules: an image a container holds is refused, an image under two names is refused
by its id without force, a name of an image that has another one is only untagged. Read from what the engine was asked
to do and what is left on it, never only from the report. No daemon, no stack: prune.py is the standard library until
its CLI imports docker.

    python3 platform-base/machine/test_prune.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prune  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def sha(c):
    return "sha256:" + c * 64


DAY = 86400
NOW = time.time()
COMPOSE = {"com.docker.compose.project": "exw-vps", "com.docker.compose.oneoff": "False"}


class Engine:
    """The low-level API surface prune.py calls, over a small engine state."""

    def __init__(self):
        self.imgs = {
            sha("a"): {"RepoTags": ["ghcr.io/x/drive:latest"], "Created": 50 * DAY},           # a running container's
            sha("b"): {"RepoTags": ["ghcr.io/x/drive:previous"], "Created": 40 * DAY},         # drive's newest rollback
            sha("c"): {"RepoTags": ["ghcr.io/x/drive:rollback-20261014T043214Z"], "Created": 10 * DAY},
            sha("d"): {"RepoTags": ["ghcr.io/x/computers:latest"], "Created": 45 * DAY},       # nothing uses it
            sha("e"): {"RepoTags": [], "Created": 30 * DAY},                                    # dangling, a leftover holds it
            sha("f"): {"RepoTags": ["fence:pre-dgo2994", "fence:latest-old"], "Created": 20 * DAY},
            sha("g"): {"RepoTags": ["jitsi/web:stable-11248", "jitsi/web:old"], "Created": 15 * DAY,  # upstream's tag
                       "RepoDigests": ["jitsi/web@sha256:" + "3" * 64]},                        # pulled: a digest too
            sha("h"): {"RepoTags": ["<none>:<none>"], "Created": 5 * DAY},                      # dangling, unused
            sha("i"): {"RepoTags": ["reg.local:5000/app:previous"], "Created": 8 * DAY},       # a port in the repo
            sha("j"): {"RepoTags": ["busy:latest"], "Created": 9 * DAY},                        # the engine refuses it
            sha("k"): {"RepoTags": ["archify:latest"], "Created": 12 * DAY},                    # an app asleep on demand
            sha("l"): {"RepoTags": ["mailserver:15"], "Created": 12 * DAY},                     # a finished one-shot
            sha("m"): {"RepoTags": ["ghcr.io/x/drive:latest-new"], "Created": NOW - 600},      # built 10 min ago
            sha("n"): {"RepoTags": [], "RepoDigests": ["one/p@sha256:" + "1" * 64, "two/p@sha256:" + "2" * 64],
                       "Created": 7 * DAY},                                                     # pinned under two names
            sha("o"): {"RepoTags": ["tie:rollback-a"], "Created": 3 * DAY},                     # a tie in Created…
            sha("p"): {"RepoTags": ["tie:previous"], "Created": 3 * DAY},                       # …goes to `previous`
            sha("q"): {"RepoTags": ["sticky:old", "sticky:older"], "Created": 6 * DAY, "sticky": True},
            sha("r"): {"RepoTags": ["client/app:1"], "Created": 60 * DAY},                     # a kept client container's
            sha("s"): {"RepoTags": ["pulled/a:1"], "Created": 4 * DAY,                          # its tag takes pulled/a@…,
                       "RepoDigests": ["pulled/a@sha256:" + "4" * 64, "mirror/a@sha256:" + "5" * 64]},  # mirror/a@… stays
            sha("t"): {"RepoTags": ["ui-capture:latest"], "Created": 30 * DAY,                 # a tool run on demand,
                       "Labels": {"binaos.keep": "true"}},                                      # declared kept (DGO-3592)
            sha("u"): {"RepoTags": ["tool/off:1"], "Created": 30 * DAY, "Labels": {"binaos.keep": "false"}},
            sha("v"): {"RepoTags": ["<none>:<none>"], "Created": 31 * DAY,                     # the one a rebuild left
                       "Labels": {"binaos.keep": "true"}},                                      # dangling: no tag, goes
        }
        self.ctrs = [
            {"Id": "c1", "Names": ["/drive"], "ImageID": sha("a"), "State": "running", "Labels": COMPOSE},
            {"Id": "c2", "Names": ["/intelligent_galois"], "ImageID": sha("e"), "State": "exited", "Labels": {},
             "Image": sha("e")[7:19], "Status": "Exited (0) 3 days ago"},
            {"Id": "c3", "Names": ["/paused-one"], "ImageID": sha("a"), "State": "paused", "Labels": {}},
            {"Id": "c4", "Names": ["/archify"], "ImageID": sha("k"), "State": "exited",
             "Labels": {**COMPOSE, "binaos.on-demand.idle": "1"}},
            {"Id": "c5", "Names": ["/exw-vps-mailserver-init-1"], "ImageID": sha("l"), "State": "exited", "Labels": COMPOSE},
            {"Id": "c6", "Names": ["/exw-vps-forward-auth-run-dfec20a968c1"], "ImageID": sha("a"), "State": "created",
             "Labels": {**COMPOSE, "com.docker.compose.oneoff": "True"}, "Image": "ghcr.io/x/drive:latest", "Status": "Created"},
            {"Id": "c7", "Names": ["/client-crm"], "ImageID": sha("r"), "State": "exited", "Labels": {"binaos.keep": "True"}},
        ]
        self.calls: list = []
        self.cache = [{"ID": "k1", "Size": 1000}, {"ID": "k2", "Size": 500}]

    # reads
    def images(self, *a, **k):
        return [{"Id": i, **{f: v for f, v in d.items() if f != "sticky"}} for i, d in self.imgs.items()]

    def containers(self, all=False, **k):
        return [dict(c) for c in self.ctrs if all or c["State"] in ("running", "paused")]

    def info(self):
        return {"DockerRootDir": "/var/lib/docker"}

    def _url(self, p):
        return p

    def _get(self, url, params=None):
        return params["type"]

    def _result(self, kind, json=False):
        if kind == "image":
            return {"Images": [{"Id": i, "Size": 300, "SharedSize": 20} for i in self.imgs]}
        return {"BuildCache": list(self.cache)}

    # writes
    def remove_container(self, cid, v=False, link=False, force=False):
        self.calls.append(("remove_container", cid, force))
        self.ctrs = [c for c in self.ctrs if c["Id"] != cid]

    def remove_image(self, ref, force=False, noprune=False):
        self.calls.append(("remove_image", ref, force))
        iid = ref if ref in self.imgs else next((i for i, d in self.imgs.items()
                                                 if ref in d["RepoTags"] + d.get("RepoDigests", [])), None)
        if iid is None:
            raise RuntimeError(f'404 Client Error: Not Found ("No such image: {ref}")')
        d = self.imgs[iid]
        if iid == sha("j"):      # a container created between the plan and the removal: the engine's own refusal
            raise RuntimeError(f"409 Conflict: unable to delete {iid[7:19]} (must be forced) - image is being used by "
                               "stopped container 1234")
        names = [t for t in d["RepoTags"] if t != "<none>:<none>"] + d.get("RepoDigests", [])
        if ref == iid and len(names) > 1 and not force:
            raise RuntimeError(f"409 Conflict: unable to delete {iid[7:19]} (must be forced) - image is referenced in "
                               "multiple repositories")
        if ref != iid and (len(names) > 1 or d.get("sticky")):
            for f in ("RepoTags", "RepoDigests"):
                if ref in d.get(f, []):
                    d[f].remove(ref)
            said = [{"Untagged": ref}]
            repo = ref.rpartition(":")[0] if "@" not in ref else None
            if repo and not any(t.rpartition(":")[0] == repo for t in d["RepoTags"]):
                # the classic store: a repository's last tag takes its digests with it
                gone = [g for g in d.get("RepoDigests", []) if g.startswith(repo + "@")]
                d["RepoDigests"] = [g for g in d.get("RepoDigests", []) if g not in gone]
                said += [{"Untagged": g} for g in gone]
                if not d["RepoTags"] and not d["RepoDigests"] and not d.get("sticky"):
                    del self.imgs[iid]
                    said.append({"Deleted": iid})
            return said
        if any(c["ImageID"] == iid for c in self.ctrs) and not force:
            raise RuntimeError(f"409 Conflict: unable to delete {iid[7:19]} (must be forced) - image is being used by "
                               "a container")
        del self.imgs[iid]
        return [{"Untagged": t} for t in names] + [{"Deleted": iid}]

    def prune_containers(self, filters=None):
        raise AssertionError("container prune takes compose services' stopped containers too: never called")

    def prune_builds(self, all=False, **k):
        self.calls.append(("prune_builds", all))
        n, self.cache = len(self.cache), []
        return {"CachesDeleted": ["k1", "k2"][:n], "SpaceReclaimed": 1500}


def names_of(section):
    return {t for x in section for t in x["tags"] or x["digests"] or [x["id"]]}


FREE = {"held": False, "holder": ""}

# ── the declaration: on by default, `-id` turns it off ──────────────────────────────────────────────────────────────
A = prune.ACTION
check(prune.allowed_actions("") == {A}, "empty MACHINE_CLEANUP_ALLOWED_ACTIONS: the declared cleanup alone")
check(prune.allowed_actions(" docker_builder_prune_all , ") == {A, "docker_builder_prune_all"}, "a listed action adds to it")
check(prune.allowed_actions(f"-{A}") == set(), f"-{A} turns it off")
check(prune.allowed_actions(f"docker_image_prune_all,-{A},{A}") == {"docker_image_prune_all"},
      "…and listing it again beside its `-` does not bring it back")

# ── the dry run: says everything, asks the engine to remove nothing ────────────────────────────────────────────────
e = Engine()
with tempfile.TemporaryDirectory() as tmp:
    rep = prune.run(e, dry_run=True, heavy=FREE, path=Path(tmp))
check(not e.calls, "a dry run asks the engine for no write")
im = rep["images"]
want_remove = {"ghcr.io/x/drive:rollback-20261014T043214Z", "ghcr.io/x/computers:latest", sha("e"), "jitsi/web:old",
               "jitsi/web:stable-11248", sha("h"), "busy:latest", "one/p@sha256:" + "1" * 64,
               "two/p@sha256:" + "2" * 64, "tie:rollback-a", "sticky:old", "sticky:older", "pulled/a:1", "tool/off:1",
               sha("v")}
check(names_of(im["remove"]) == want_remove, f"what it would remove: {sorted(names_of(im['remove']))}")
check(names_of(im["keep_declared"]) == {"ui-capture:latest"} and "declared kept (binaos.keep)" in im["keep_declared"][0]["why"],
      "an image labelled binaos.keep=true is kept though no container holds it — a tool run on demand (DGO-3592); "
      "binaos.keep=false is no declaration")
check(sha("v") in names_of(im["remove"]),
      "…but the old one a rebuild left dangling goes, though it carries the same label: no tag, no declaration")
check("kept as declared (binaos.keep): 1" in prune.text(rep) and "ui-capture:latest" in prune.text(rep),
      "…and the dry run says it")
check(names_of(im["keep_rollback"]) == {"ghcr.io/x/drive:previous", "fence:pre-dgo2994", "fence:latest-old",
                                        "reg.local:5000/app:previous", "tie:previous"},
      "each repository's newest rollback tag is kept; an upstream `stable-…` is not one")
check(next(k for k in im["keep_rollback"] if "tie:previous" in k["tags"])["why"] == "the newest rollback tag of tie (previous)",
      "a tie in Created goes to `previous`, the office's own")
check(names_of(im["keep_in_use"]) == {"ghcr.io/x/drive:latest", "archify:latest", "mailserver:15", "client/app:1"},
      "the images a running container, a sleeping on-demand app, a finished one-shot and a kept container hold are kept")
check(any("drive, paused-one" in k["why"] for k in im["keep_in_use"]), "…and it says which containers hold them")
check(names_of(im["keep_fresh"]) == {"ghcr.io/x/drive:latest-new"} and "10 min ago" in im["keep_fresh"][0]["why"],
      "an image built ten minutes ago is kept: its container may not be made yet")
old = next(r for r in im["remove"] if "ghcr.io/x/drive:rollback-20261014T043214Z" in r["tags"])
check("ghcr.io/x/drive:previous is kept" in old["why"], f"an older rollback says which one is kept: {old['why']}")
check(next(k for k in im["keep_rollback"] if "reg.local:5000/app:previous" in k["tags"])["why"]
      == "the newest rollback tag of reg.local:5000/app (previous)", "a registry's port is not read as the tag")
check([c["name"] for c in rep["containers"]["remove"]] == ["intelligent_galois", "exw-vps-forward-auth-run-dfec20a968c1"],
      "stopped containers it would remove: a `docker run` left behind and a `compose run` one-off")
check(rep["containers"]["keep_stopped"] == 3, "…never the on-demand app asleep, the finished one-shot or a binaos.keep one")
check(sha("e") in names_of(im["remove"]), "an image only a leftover container holds goes with it")
check(im["unique_bytes_estimate"] == 280 * len(im["remove"]), "its estimate is the removed images' own layers (Size − SharedSize)")
check("by the engine's estimate" in prune.text(rep) and "at least" not in prune.text(rep),
      "…and it is said as an estimate, never a floor (EXW: 4.07 GB said, 3.30 GB freed)")
check(rep["build_cache"] == {"records": 2, "bytes": 1500}, "the build cache it would remove is measured")
check(rep["disk_free_before"] and rep["disk_free_after"] is None, "a dry run reads the disk once")
txt = prune.text(rep)
check("dry run" in txt and "kept as rollback: 4" in txt and "kept 3 that are started again or declared kept" in txt,
      "the text report reads (4 rollback images: fence's two names are one image)")

# ── DGO-4813: on WSL the room there is, is C:'s — the VM's disk is a file on it, declared larger than the drive ───
def free_line(**over):
    return prune.text({**rep, **over}).splitlines()[-1]


said = free_line(disk_free_before=859510000000, host_c_free=4800000000)
check(said.startswith("disk free: 4.80 GB on Windows' C:") and "859.51 GB reads as free" in said,
      f"C: the emptier: the report's free space is C:'s, and says why the VM looks free: {said}")
said = free_line(dry_run=False, disk_free_before=859 * 10**9, disk_free_after=861 * 10**9, host_c_free=4800000000)
check(said.startswith("disk free: 4.80 GB on Windows' C: before this cleanup") and "2.00 GB measured freed" in said,
      f"…after a cleanup it is said as the measure before it, with what was freed inside: {said}")
check(free_line(disk_free_before=10**9, host_c_free=50 * 10**9) == "disk free: 1.00 GB", "the VM's own disk the emptier: as before")
check(free_line(disk_free_before=10**9) == "disk free: 1.00 GB", "no Windows drive under the engine: as before")
with tempfile.TemporaryDirectory() as tmp:
    fact = {"updated_at": time.time(), "mem_total": 16 << 30, "mem_free": 4 << 30, "c_free": 4800000000,
            "c_total": 510795968512, "vhdx_path": "C:\\x\\ext4.vhdx"}
    check(prune.host_c_free(Path(tmp)) is None, "no host.json: no figure")
    (Path(tmp) / "host.json").write_text(json.dumps(fact))
    check(prune.host_c_free(Path(tmp)) == 4800000000, "Windows' own fresh measure of C: is read")
    (Path(tmp) / "host.json").write_text(json.dumps({**fact, "updated_at": time.time() - 3600}))
    check(prune.host_c_free(Path(tmp)) is None, "…an hour old it is no measurement")

# ── the heavy-work slot: --apply waits for it, and for a slot nobody can read; a dry run does not ─────────────────
for heavy, what in (({"held": True, "holder": "dgo run | pid 7 on hp | since 13:00Z"}, "held"),
                    ({"held": None, "why": "the host's lock table is not readable"}, "unreadable")):
    e = Engine()
    try:
        prune.run(e, dry_run=False, heavy=heavy)
        check(False, f"a slot {what} refuses --apply")
    except prune.Busy as ex:
        check(not e.calls and (heavy.get("holder") or heavy["why"]).split(" |")[0] in str(ex),
              f"a slot {what} refuses --apply, says why, and touches nothing")
    check(prune.run(e, dry_run=True, heavy=heavy)["dry_run"] and not e.calls, f"…a dry run still answers ({what})")
e = Engine()
check(not prune.run(e, dry_run=False, heavy={"held": None, "why": "no heavy-work slot on this office yet"})["dry_run"],
      "an office that never had a slot has nothing to wait for")

# ── the caller's own hold (DGO-3625): a heavy job under its disk floor runs the cleanup from inside its own slot ─────
# heavy_admit's holder line names the pid and host that admitted it; that job passes them (--held-by=<pid>@<host>)
MINE = {"held": True, "holder": "dgo run --build | pid 4242 on hp-dgo | since 2026-12-17 22:40:00 UTC"}
e = Engine()
rep = prune.run(e, dry_run=False, heavy=MINE, caller="4242@hp-dgo")
check(not rep["dry_run"] and ("prune_builds", True) in e.calls and rep["heavy"].get("own"),
      "the slot held by the job that asked: --apply runs (images, containers, the build cache)")
check("held by the job that asked" in prune.text(rep) and "waits for it" not in prune.text(rep), "…and the report says whose")
for caller, what in (("4243@hp-dgo", "another pid"), ("4242@dell", "the same pid on another host"),
                     ("42@hp-dgo", "a pid the holder's only ends with"), (None, "no caller"), ("", "an empty caller")):
    e = Engine()
    try:
        prune.run(e, dry_run=False, heavy=MINE, caller=caller)
        check(False, f"a slot held by someone else refuses --apply ({what})")
    except prune.Busy as ex:
        check(not e.calls and "pid 4242 on hp-dgo" in str(ex)
              and (not caller or f"not by the job that asked ({caller})" in str(ex)),
              f"a slot held by someone else refuses --apply, says whose, and touches nothing ({what})")
e = Engine()
try:
    prune.run(e, dry_run=False, heavy={"held": True, "holder": "x | pid 4242 on hp-dgo | since y | pid 7 on dell | since z"},
              caller="4242@hp-dgo")
    check(False, "a label that names the caller's pid is no proof: the holder is the line's last pid")
except prune.Busy:
    check(not e.calls, "a label that names the caller's pid is no proof: the holder is the line's last pid")
e = Engine()
try:
    prune.run(e, dry_run=False, heavy={"held": None, "why": "the host's lock table is not readable", "holder": MINE["holder"]},
              caller="4242@hp-dgo")
    check(False, "a slot nobody can read is nobody's own: --apply refused")
except prune.Busy:
    check(not e.calls, "a slot nobody can read is nobody's own: --apply refused")
e = Engine()
check(prune.run(e, dry_run=False, heavy=FREE, caller="4242@hp-dgo")["heavy"].get("own") is None and e.calls,
      "a free slot with a caller: it runs, and the slot is not said to be the caller's")
# heavy_slot keeps the first 300 characters of the line; a long label pushes the pid past them — main() reads it in full
long = "compose up -d --build " + " ".join(f"service-{i}" for i in range(40)) + " | pid 4242 on hp-dgo | since 22:40"
cut = {"held": True, "holder": long[:300]}
e = Engine()
try:
    prune.run(e, dry_run=False, heavy=cut, caller="4242@hp-dgo")
    check(False, "a holder line cut before its pid proves nothing")
except prune.Busy:
    check(not e.calls, "a holder line cut before its pid proves nothing")
e = Engine()
rep = prune.run(e, dry_run=False, heavy={**cut, "holder_line": long}, caller="4242@hp-dgo")
check(rep["heavy"].get("own") and "holder_line" not in rep["heavy"], "…the line in full does, and the report keeps the short one")

# ── the verb: an office that turned it off says so, and --held-by must be <pid>@<host> ─────────────────────────────
import os  # noqa: E402
for argv, env, want in ((["--apply", "--held-by=4242@hp-dgo"], f"-{prune.ACTION}", "this office turned it off"),
                        (["--apply", "--held-by=me"], "", "--held-by=<pid>@<host>"),
                        (["--apply", "--held-by"], "", "--held-by=<pid>@<host>")):
    os.environ["MACHINE_CLEANUP_ALLOWED_ACTIONS"] = env
    try:
        prune.main(argv)
        check(False, f"{argv}: refused before the engine is asked")
    except SystemExit as ex:
        check(want in str(ex.code) and "Traceback" not in str(ex.code), f"{argv}: refused before the engine is asked ({want})")
os.environ.pop("MACHINE_CLEANUP_ALLOWED_ACTIONS", None)

# …and end to end: main() reads the holder line in full from the locks folder (heavy_slot keeps 300 characters), with
# the image's `desk` and `docker` played by stand-ins
import contextlib  # noqa: E402
import io  # noqa: E402
import types  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "heavy.holder").write_text(long + "\n")
    e = Engine()
    sys.modules["desk"] = types.SimpleNamespace(heavy_slot=lambda locks, proc: {"held": True, "holder": long[:300]})
    sys.modules["docker"] = types.SimpleNamespace(from_env=lambda timeout: types.SimpleNamespace(api=e, close=lambda: None))
    os.environ.update(LOCKS_DIR=tmp, HOST_ROOT=tmp)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        prune.main(["--apply", "--held-by=4242@hp-dgo"])
    check("applied" in said.getvalue() and "held by the job that asked" in said.getvalue() and e.calls,
          "main(): the holder line read in full names the caller — --apply runs inside its own hold")
    e = Engine()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            prune.main(["--apply", "--held-by=4243@hp-dgo"])
        check(False, "main(): another pid on that line — refused")
    except SystemExit as ex:
        check(not e.calls and "not by the job that asked (4243@hp-dgo)" in str(ex.code), "main(): another pid on that line — refused")
    for k in ("desk", "docker"):
        sys.modules.pop(k, None)
    for k in ("LOCKS_DIR", "HOST_ROOT"):
        os.environ.pop(k, None)

# ── --apply: leftover containers, then images, then the cache — never forced ──────────────────────────────────────
e = Engine()
with tempfile.TemporaryDirectory() as tmp:
    rep = prune.run(e, dry_run=False, heavy=FREE, path=Path(tmp))
check([c[0] for c in e.calls[:2]] == ["remove_container"] * 2 and e.calls[-1] == ("prune_builds", True),
      "the order: leftover containers first, the build cache last")
check({c["Id"] for c in e.ctrs} == {"c1", "c3", "c4", "c5", "c7"},
      "the containers left: running, paused, asleep, the one-shot, the kept one")
check(all(c[2] is False for c in e.calls if c[0] in ("remove_image", "remove_container")), "nothing is removed with force")
left = {t for d in e.imgs.values() for t in d["RepoTags"] + d.get("RepoDigests", [])}
check(left == {"ghcr.io/x/drive:latest", "ghcr.io/x/drive:previous", "fence:pre-dgo2994", "fence:latest-old",
               "reg.local:5000/app:previous", "busy:latest", "archify:latest", "mailserver:15", "ghcr.io/x/drive:latest-new",
               "tie:previous", "client/app:1", "ui-capture:latest"}, f"what is left on the engine: {sorted(left)}")
check(sha("g") not in e.imgs and ("remove_image", "jitsi/web@sha256:" + "3" * 64, False) not in e.calls,
      "a pulled image goes with its last tag, and its digest is not named after it is gone")
check(sha("s") not in e.imgs and ("remove_image", "pulled/a@sha256:" + "4" * 64, False) in e.calls
      and "pulled/a:1" in names_of(rep["images"]["remove"]),
      "a digest its tag already took answers 404, and the image still goes and is said removed")
check(sha("e") not in e.imgs and sha("h") not in e.imgs and sha("n") not in e.imgs,
      "the dangling images and the one pinned under two names are gone")
check(("remove_image", "jitsi/web:old", False) in e.calls and ("remove_image", "two/p@sha256:" + "2" * 64, False) in e.calls,
      "an image under two names is removed name by name — tags, then digests — after its id is refused")
check(names_of(rep["images"]["refused"]) == {"busy:latest"} and "being used by" in rep["images"]["refused"][0]["why"],
      "an image the engine refuses is reported in its words, and the rest went on")
check(names_of(rep["images"]["untagged_only"]) == {"sticky:old", "sticky:older"} and sha("q") in e.imgs,
      "an image the engine only untagged is said apart…")
check(not ({"busy:latest", "sticky:old"} & names_of(rep["images"]["remove"])),
      "…and neither it nor a refused one is reported as removed")
check(rep["images"]["unique_bytes_estimate"] == 280 * len(rep["images"]["remove"]), "…nor counted")
check([c["name"] for c in rep["containers"]["remove"]] == ["intelligent_galois", "exw-vps-forward-auth-run-dfec20a968c1"],
      "the containers removed are the ones the engine removed")
check(rep["build_cache"] == {"records": 2, "space_reclaimed": 1500}, "the build cache: what the engine reclaimed")
check(rep["disk_free_after"] is not None, "--apply reads the disk before and after")
txt = prune.text(rep)
check("applied" in txt and "refused: 1" in txt and "only untagged" in txt, "the text report says what was refused and untagged")
check("measured)" in txt.splitlines()[-1], "…and what the disk gained, measured")

# ── a service its project no longer declares (DGO-3883): vps1's examplex-staging, the HP's community stack ───────────
# The host's / as the machine container sees it: the office compiled at /srv/office, its compose file all includes
# (as .generated/compose.yml is), one of them a {path, project_directory} dict, and an override that adds no service.
with tempfile.TemporaryDirectory() as tmp:
    host = Path(tmp)
    office = host / "srv" / "office"
    for rel, body in {
        ".generated/compose.yml": "include:\n  - compose.yml\n  - apps/a/docker-compose.yml\n"
                                  "  - path: .generated/parts/b.yml\n    project_directory: apps/b\n",
        ".generated/routing.override.yml": "services:\n  a:\n    labels: [x=1]\n",
        "compose.yml": "networks:\n  office: {}\n",
        "apps/a/docker-compose.yml": "include:\n  - compose.yml\n"         # inside an included file: ITS folder's
                                     "services:\n  a:\n    image: a:latest\n  a-seed:\n    image: a:latest\n",
        "apps/a/compose.yml": "services:\n  a-held:\n    image: a:latest\n",
        ".generated/parts/b.yml": "services:\n  b:\n    image: b:latest\n",
        "bad/compose.yml": "services: [unclosed\n",
        "half/compose.yml": "services:\n  p1:\n    image: p:1\n",
        "yaml11/compose.yml": "services:\n  on:\n    image: x:1\n",           # YAML 1.1 reads `on` as True
        "badinc/compose.yml": "include: 5\nservices:\n  y:\n    image: y:1\n",
    }.items():
        (office / rel).parent.mkdir(parents=True, exist_ok=True)
        (office / rel).write_text(body, encoding="utf-8")
        os.utime(office / rel, (NOW - DAY, NOW - DAY))                    # written a day ago, not mid-write
    files = ",".join(["/srv/office/.generated/compose.yml", "/srv/office/.generated/routing.override.yml",
                      "/srv/office/data/.moves/wait/a.yml"])     # a transient override named at creation, gone since

    def ctr(cid, project, service, state, files=files, workdir="/srv/office", **extra):
        labels = {"com.docker.compose.project": project, "com.docker.compose.oneoff": "False",
                  "com.docker.compose.service": service, "com.docker.compose.project.config_files": files,
                  "com.docker.compose.project.working_dir": workdir, **extra}
        return {"Id": cid, "Names": [f"/{cid}"], "ImageID": sha("a"), "Image": "a:latest", "State": state,
                "Status": "Exited (0) 2 weeks ago" if state == "exited" else "Up", "Labels": labels}

    ctrs = [
        ctr("o1", "office", "a", "running"), ctr("o2", "office", "b", "running"),
        ctr("o3", "office", "a-seed", "exited"),                                   # a declared one-shot, finished
        ctr("o4", "office", "community", "exited"),                                # its app disabled: no longer declared
        ctr("o5", "office", "sleeper", "exited", **{"binaos.on-demand.idle": "7200"}),
        ctr("o6", "office", "client", "exited", **{"binaos.keep": "True"}),
        ctr("o7", "office", "a-held", "exited"),                                   # declared only by a nested include
        ctr("w1", "owner", "x", "exited", files="/home/owner/ws/compose.yml"),     # nothing of it runs: never judged
        ctr("u1", "unread", "z", "running", files="/nowhere/compose.yml", workdir="/nowhere"),
        ctr("u2", "unread", "gone", "exited", files="/nowhere/compose.yml", workdir="/nowhere"),
        ctr("b1", "bad", "y", "running", files="/srv/office/bad/compose.yml"),
        ctr("b2", "bad", "gone", "exited", files="/srv/office/bad/compose.yml"),
        ctr("h1", "half", "p1", "running", files="/srv/office/half/compose.yml"),  # a read that misses a running service
        ctr("h2", "half", "p2", "running", files="/srv/office/half/compose.yml"),
        ctr("h3", "half", "gone", "exited", files="/srv/office/half/compose.yml"),
    ]
    names = prune.declared({"/srv/office/.generated/compose.yml", "/srv/office/.generated/routing.override.yml",
                            "/srv/office/data/.moves/wait/a.yml"}, "/srv/office", host)
    check(names == {"a", "a-seed", "a-held", "b"},
          f"the declared services: the files' own, their includes' (a nested one from its own folder), a gone file "
          f"skipped ({names})")
    for rel, what in (("bad", "a file that does not parse"), ("yaml11", "a service key YAML 1.1 reads as a bool"),
                      ("badinc", "an `include:` that is not a list")):
        check(prune.declared({f"/srv/office/{rel}/compose.yml"}, "/srv/office", host) is None, f"{what}: not trusted")
    os.utime(office / "half/compose.yml", None)                         # written just now: may be half written
    check(prune.declared({"/srv/office/half/compose.yml"}, "/srv/office", host) is None,
          "a file written in the last two minutes: not trusted")
    os.utime(office / "half/compose.yml", (NOW - DAY, NOW - DAY))
    found = prune.orphans(ctrs, host)
    check(found == {"o4", "o5", "o6"}, f"a stopped service the project no longer declares is an orphan ({sorted(found)})")
    check(not {"w1", "u2", "b2", "h3"} & found,
          "…never in a project with nothing running, files it cannot read, a file that does not parse, or a read that "
          "misses a running service")
    gone = [c["Id"] for c in ctrs if prune.leftover(c, found)]
    check(gone == ["o4"], f"on-demand idle and binaos.keep still win over it, a declared one-shot stays ({gone})")
    e = Engine()
    e.ctrs = [c for c in ctrs if c["Id"] in {"o1", "o2", "o3", "o4", "o5"}]
    rep = prune.run(e, dry_run=False, heavy=FREE, path=Path(tmp), host_root=host)
    check([x for x in e.calls if x[0] == "remove_container"] == [("remove_container", "o4", False)],
          "--apply removes the orphan alone, never forced (its volumes stay)")
    check(rep["containers"]["keep_stopped"] == 2 and "no longer declared" in prune.text(rep),
          "the report keeps the rest and says why the orphan went")
    e = Engine()
    e.ctrs = [c for c in ctrs if c["Id"] in {"o1", "o4"}]
    prune.run(e, dry_run=False, heavy=FREE, path=Path(tmp), host_root=host / "elsewhere")
    check(not [x for x in e.calls if x[0] == "remove_container"], "a host root where the files are not: nothing goes")
    # the HP's office runs from two checkouts: the newest container's says what the project is now, the old one's
    # files are never read (through C:'s drvfs that read ran past two minutes) — but what runs from it must be declared
    old = dict(files="/mnt/c/old/.generated/compose.yml", workdir="/mnt/c/old")
    two = [{**ctr("o1", "office", "a", "running"), "Created": 200}, {**ctr("m1", "office", "b", "running", **old),
           "Created": 100}, ctr("o4", "office", "community", "exited", **old)]
    check(prune.orphans(two, host) == {"o4"}, "two checkouts: judged by the newest container's, the old one's not read")
    two[1]["Labels"]["com.docker.compose.service"] = "asr"
    check(prune.orphans(two, host) == set(), "…and a service that runs but the newest read does not declare: nothing goes")
    two[1]["Labels"]["com.docker.compose.service"], two[0]["Created"] = "b", 50
    check(prune.orphans(two, host) == set(), "…nor when the newest running container is the old checkout's (unreadable)")
    real, prune.orphans = prune.orphans, lambda *a: 1 / 0
    e = Engine()
    try:
        rep = prune.run(e, dry_run=False, heavy=FREE, path=Path(tmp), host_root=host)
    finally:
        prune.orphans = real
    check([x[1] for x in e.calls if x[0] == "remove_container"] == ["c2", "c6"],
          "orphans() failing never stops the cleanup: the rest of it runs as before")

# an update under way holds its way back by a name of its own (DGO-4655): kept beside a newer `previous` and beside
# another office's, on the same repository, and it takes no other rollback's place
turn = [{"Id": "t1", "RepoTags": ["o/api:rollback-turn-exw"], "Created": 1 * DAY},
        {"Id": "t2", "RepoTags": ["o/api:rollback-turn-examplen"], "Created": 2 * DAY},
        {"Id": "t3", "RepoTags": ["o/api:previous"], "Created": 3 * DAY},
        {"Id": "t4", "RepoTags": ["o/mail:previous"], "Created": 1 * DAY},
        {"Id": "t5", "RepoTags": ["o/mail:rollback-turn-exw"], "Created": 2 * DAY},
        {"Id": "t6", "RepoTags": ["o/mail:rollback-old"], "Created": 0}]
gone, kept = prune.plan(turn, [], now=90 * DAY)
check([x["id"] for x in gone] == ["t6"], f"an update's own names are kept, and each repository's newest rollback with them: {gone}")
check(all("way back" in k["why"] for k in kept if k["id"] in ("t1", "t2", "t5")), "…and the report says why")

print("PASS" if not FAIL else f"FAILED {len(FAIL)}")
sys.exit(1 if FAIL else 0)
