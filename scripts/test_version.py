#!/usr/bin/env python3
"""test_version.py — `dgo version` and the build's record of what it made (scripts/version.py; v040-1001, C1).

    python3 scripts/test_version.py

What is held, each against throwaway git repositories and a docker stood in by a script on PATH:
  * the three layers: the public copy's newest v* tag (numerically, the newest tag here when the remote misses), the
    line's batch HEAD stands on (the newest first-parent commit it holds, the nearest batch subject at or below it,
    how many batches the line is ahead, and green), the follow's log as a witness only when it names another commit,
    and the office's own commit with «-dirty» for a tracked change only;
  * the record: only an image created since the build began and not yet recorded is added, so a cache hit keeps its
    entry. It is not written when nothing is new, an image the engine lost is dropped, and a write that cannot happen
    is said and exits 0. Root hands the folder and the file to the owner of data/;
  * the images: built at HEAD, older build, unknown and not built here;
  * lib.sh: dcx records after a build (whatever its exit), never after a plain up or a question, and keeps the exit
    code; images_record never fails;
  * THE PROPERTY THAT MATTERS MOST: what dcx hands compose (its arguments and its whole environment) is the same at
    two different commits. A commit must never reach a service's compose config, or every take would rebuild and
    recreate the whole office. Shown able to fail: a per-commit export makes the two differ.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "version.py"
spec = importlib.util.spec_from_file_location("dgo_version", SCRIPT)
version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version)

FAKE_DOCKER = r'''#!/usr/bin/env python3
import json, os, sys
st = json.load(open(os.environ["FAKE_DOCKER_STATE"]))
if st.get("fail"):
    sys.exit(1)
a = sys.argv[1:]
def label(args):
    for i, x in enumerate(args):
        if x == "--filter" and args[i + 1].startswith("label=com.docker.compose.project="):
            return args[i + 1].split("=", 2)[2]
    return None
imgs = {i["Id"]: i for i in st.get("images", [])}
if a[:2] == ["image", "ls"]:
    p = label(a)
    print("\n".join(i for i, v in imgs.items() if p is None or v.get("project") == p))
elif a[:2] == ["image", "inspect"]:
    if any(x.startswith("--format") for x in a):
        sys.exit("a template: the real CLI refuses some (join .RepoTags), so version.py must not send one")
    out, rc = [], 0
    for r in a[2:]:
        v = imgs.get(r) or next((x for x in imgs.values() if r in x.get("tags", [])), None)
        if not v:
            rc = 1                                     # as docker: the others are still printed
            continue
        lab = {k: v for k, v in (("com.docker.compose.project", v.get("project")),
                                 ("com.docker.compose.service", v.get("service"))) if v}
        out.append({"Id": v["Id"], "Created": v["Created"], "RepoTags": v.get("tags", []),
                    "Config": {"Labels": lab or None}})
    print(json.dumps(out))
    sys.exit(rc)
elif a[0] == "ps":
    print("\n".join(c["Name"] for c in st.get("containers", [])))
elif a[0] == "inspect":
    if any(x.startswith("--format") for x in a):
        sys.exit("a template: version.py must read docker's own JSON")
    print(json.dumps([{"Name": "/" + c["Name"], "Image": c["Image"],
                       "Config": {"Image": c["ref"], "Labels": {"com.docker.compose.service": c.get("service", "")}}}
                      for c in st.get("containers", []) if c["Name"] in a]))
'''


def sh(cwd, *args, env=None, check=True):
    r = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise AssertionError(f"{args}: {r.stderr}")
    return r.stdout.strip()


class Repo:
    """An office checkout with a line: L1 «batch 10», L2 «tests: … batch 10 …» (no batch), then hp-dgo = L2 + O1,
    while the line goes on: L3 «batch 11», L4 «line: batch 11 — …», L5 «batch 12». origin/dgo-stable is L5 (the
    newest remote), old/dgo-stable is L1; refs/follow/green/dgo-stable is L4. The dates are fixed, so two Repos are
    the same commits until one is given another."""

    def __init__(self, root: Path):
        self.root = root
        self.t = 1795000000
        root.mkdir(parents=True)
        sh(root, "git", "init", "-q", "-b", "line")
        sh(root, "git", "config", "user.email", "t@t.invalid")
        sh(root, "git", "config", "user.name", "t")
        (root / "f.txt").write_text("0\n")
        (root / ".env").write_text("DGO_FOLLOW=dgo-stable\n")
        sh(root, "git", "add", "f.txt")
        self.c0 = self.commit("init")
        self.l1 = self.commit("batch 10: dgo-stable takes mac-dgo — a")
        self.l2 = self.commit("tests: the red batch 10 left")         # names a batch, anchored nowhere: no batch
        sh(root, "git", "checkout", "-q", "-b", "hp-dgo")
        self.o1 = self.commit("own work on the office")
        sh(root, "git", "checkout", "-q", "line")
        self.l3 = self.commit("batch 11: dgo-stable takes hp-dgo — b")
        self.l4 = self.commit("line: batch 11 — the proof's fix")
        self.l5 = self.commit("batch 12: dgo-stable takes dell-dgo — c")
        sh(root, "git", "checkout", "-q", "hp-dgo")
        sh(root, "git", "update-ref", "refs/remotes/origin/dgo-stable", self.l5)
        sh(root, "git", "update-ref", "refs/remotes/old/dgo-stable", self.l1)
        sh(root, "git", "update-ref", "refs/follow/green/dgo-stable", self.l4)

    def commit(self, msg):
        self.t += 60
        (self.root / "f.txt").write_text(msg + "\n")
        env = dict(os.environ, GIT_COMMITTER_DATE=f"@{self.t} +0000", GIT_AUTHOR_DATE=f"@{self.t} +0000")
        sh(self.root, "git", "commit", "-q", "-am", msg, env=env)
        return sh(self.root, "git", "rev-parse", "HEAD")


class Layers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-version-"))
        self.r = Repo(self.tmp / "office")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_line_batch_from_git(self):
        ln = version.line(self.r.root, "dgo-stable")
        self.assertEqual(ln["remote"], "origin", "the newest remote carries the line")
        self.assertEqual(ln["holds"], self.r.l2)
        self.assertEqual((ln["batch"], ln["batch_commit"], ln["after_batch"]), (10, self.r.l1, 1))
        self.assertEqual((ln["ahead_commits"], ln["ahead_batches"]), (3, 2))
        self.assertIs(ln["green"], True)
        self.assertIsNone(ln["error"])

    def test_line_not_green_and_none_held(self):
        sh(self.r.root, "git", "update-ref", "refs/follow/green/dgo-stable", self.r.l1)
        self.assertIs(version.line(self.r.root, "dgo-stable")["green"], False)
        sh(self.r.root, "git", "checkout", "-q", "--orphan", "alone")
        sh(self.r.root, "git", "commit", "-q", "-m", "alone")
        ln = version.line(self.r.root, "dgo-stable")
        self.assertIsNone(ln["holds"])
        self.assertIn("holds none", ln["error"])
        self.assertIn("fetch the line", version.line(self.r.root, "no-such-line")["error"])

    def test_follow_log_is_a_witness_only_when_it_disagrees(self):
        d = self.r.root / "data" / "follow"
        d.mkdir(parents=True)
        (d / "log").write_text(f"2026-11-24 16:57:25 UTC took dgo-stable {self.r.l1[:9]} into hp-dgo at x, healthy\n")
        w = version.follow_witness(self.r.root, self.r.l2)
        self.assertEqual(w["says"], self.r.l1[:9])
        with (d / "log").open("a") as f:
            f.write(f"2026-11-28 05:05:14 UTC current dgo-stable green at {self.r.l2[:9]} is in hp-dgo\n")
        self.assertIsNone(version.follow_witness(self.r.root, self.r.l2))

    def test_office_dirty_only_for_tracked_changes(self):
        o = version.office(self.r.root)
        self.assertEqual(o["version"], f"hp-dgo@{self.r.o1[:9]}")
        (self.r.root / "new.txt").write_text("untracked\n")
        self.assertIs(version.office(self.r.root)["dirty"], False)
        (self.r.root / "f.txt").write_text("edited\n")
        self.assertEqual(version.office(self.r.root)["version"], f"hp-dgo@{self.r.o1[:9]}-dirty")

    def test_head_without_git(self):
        sh(self.r.root, "git", "pack-refs", "--all")
        self.assertEqual(version.head_from_files(self.r.root), (self.r.o1, "hp-dgo"))

    def test_public_newest_tag(self):
        bare = self.tmp / "public.git"
        sh(self.tmp, "git", "init", "-q", "--bare", str(bare))
        for t in ("v0.3.6", "v0.3.10", "v0.3.7", "x-1"):
            sh(self.r.root, "git", "tag", t, self.r.l1)
        self.assertEqual(version.public(self.r.root)["local"], "v0.3.10")
        self.assertIn("no remote named public", version.public(self.r.root)["error"])
        sh(self.r.root, "git", "remote", "add", "public", str(bare))
        sh(self.r.root, "git", "push", "-q", "public", "--tags")
        sh(self.r.root, "git", "tag", "v9.9.9", self.r.l1)          # here only: the remote's own word wins
        p = version.public(self.r.root)
        self.assertEqual((p["tag"], p["error"]), ("v0.3.10", None))
        sh(self.r.root, "git", "remote", "set-url", "public", str(self.tmp / "gone.git"))
        p = version.public(self.r.root)
        self.assertEqual((p["tag"], p["local"]), (None, "v9.9.9"))
        self.assertIn("could not be read", p["error"])

    def test_public_is_found_by_its_address_on_a_client(self):
        bare = self.tmp / "bina-solution" / "digital-office.git"     # a client clones the public copy: `origin`
        bare.parent.mkdir()
        sh(self.tmp, "git", "init", "-q", "--bare", str(bare))
        sh(self.r.root, "git", "tag", "v0.3.12", self.r.l1)
        sh(self.r.root, "git", "remote", "add", "origin", str(bare))
        sh(self.r.root, "git", "push", "-q", "origin", "--tags")
        p = version.public(self.r.root)
        self.assertEqual((p["remote"], p["tag"], p["error"]), ("origin", "v0.3.12", None))


class Engine(unittest.TestCase):
    """The record and the images, with docker stood in by FAKE_DOCKER."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-version-"))
        self.r = Repo(self.tmp / "office")
        (self.r.root / "data").mkdir()
        bindir = self.tmp / "bin"
        bindir.mkdir()
        (bindir / "docker").write_text(FAKE_DOCKER)
        (bindir / "docker").chmod(0o755)
        self.state = self.tmp / "docker.json"
        self.T = 1795000000
        self.env = mock.patch.dict(os.environ, {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
                                                "FAKE_DOCKER_STATE": str(self.state)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def iso(self, t):
        return version.dt.datetime.fromtimestamp(t, version.dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")

    def engine(self, **kw):
        imgs = [
            {"Id": "sha256:a", "Created": self.iso(self.T + 10), "project": "p", "service": "web", "tags": ["web:latest"]},
            {"Id": "sha256:b", "Created": self.iso(self.T - 100), "project": "p", "service": "db", "tags": ["db:latest"]},
            {"Id": "sha256:c", "Created": self.iso(self.T + 10), "project": "p", "service": "api", "tags": ["api:latest"]},
            {"Id": "sha256:d", "Created": self.iso(self.T + 10), "project": "other", "service": "x", "tags": ["x:1"]},
            {"Id": "sha256:e", "Created": self.iso(self.T + 10), "tags": ["serial:latest"]},
            {"Id": "sha256:r", "Created": self.iso(self.T - 9999), "tags": ["redis:7"]},
        ]
        st = {"images": imgs, "containers": [
            {"Name": "web-hp", "Image": "sha256:a", "ref": "web:latest", "service": "web"},
            {"Name": "api-hp", "Image": "sha256:c", "ref": "api:latest", "service": "api"},
            {"Name": "db-hp", "Image": "sha256:b", "ref": "db:latest", "service": "db"},
            {"Name": "redis-hp", "Image": "sha256:r", "ref": "redis:7", "service": "redis"}]}
        st.update(kw)
        self.state.write_text(json.dumps(st))

    def rec(self):
        return json.loads(version.record_path(self.r.root).read_text())["images"]

    def seed(self, images):
        p = version.record_path(self.r.root)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"images": images}))

    def test_record_only_what_the_build_made(self):
        self.engine()
        self.seed({"sha256:c": {"commit": self.r.l1, "version": f"hp-dgo@{self.r.l1[:9]}"},
                   "sha256:gone": {"commit": self.r.l1}})
        self.assertEqual(version.record(self.r.root, self.T, "p", ["serial:latest"]), 0)
        rec = self.rec()
        self.assertEqual(set(rec), {"sha256:a", "sha256:c", "sha256:e"}, "b is a cache hit, d another project's, "
                         "and the engine no longer has «gone»")
        self.assertEqual((rec["sha256:a"]["commit"], rec["sha256:a"]["version"], rec["sha256:a"]["dirty"]),
                         (self.r.o1, f"hp-dgo@{self.r.o1[:9]}", False))
        self.assertEqual(rec["sha256:a"]["service"], "web")
        self.assertEqual(rec["sha256:c"]["commit"], self.r.l1, "a recorded image keeps its entry")
        self.assertEqual(version.record_path(self.r.root).stat().st_uid, os.getuid())

    def test_record_dirty_and_no_write_when_nothing_is_new(self):
        self.engine()
        (self.r.root / "f.txt").write_text("edited\n")
        version.record(self.r.root, self.T, "p", [])
        self.assertTrue(self.rec()["sha256:a"]["version"].endswith("-dirty"))
        p = version.record_path(self.r.root)
        before = (p.read_text(), p.stat().st_mtime_ns)
        os.utime(p, ns=(1, 1))
        version.record(self.r.root, self.T + 1000, "p", [])        # everything older than this build: cache hits
        self.assertEqual((p.read_text(), p.stat().st_mtime_ns), (before[0], 1), "nothing new: not written")
        p.unlink()
        version.record(self.r.root, self.T + 1000, "p", [])
        self.assertFalse(p.exists(), "nothing new: no file made")

    def test_record_takes_the_commit_the_build_began_at(self):
        self.engine()
        (self.r.root / "f.txt").write_text("edited\n")
        version.record(self.r.root, self.T, "p", [], head=self.r.l1)   # HEAD moved to o1 while it built
        e = self.rec()["sha256:a"]
        self.assertEqual((e["commit"], e["dirty"], e["version"]), (self.r.l1, None, f"hp-dgo@{self.r.l1[:9]}"))
        version.record_path(self.r.root).unlink()
        version.record(self.r.root, self.T, "p", [], head=self.r.o1)   # HEAD where it began: dirty is read
        e = self.rec()["sha256:a"]
        self.assertEqual((e["commit"], e["dirty"]), (self.r.o1, True))

    def test_record_never_fails_the_build(self):
        self.engine(fail=True)
        r = subprocess.run([sys.executable, str(SCRIPT), "record", "--since", str(self.T), "--project", "p",
                            "--repo", str(self.r.root)], capture_output=True, text=True,
                           env=dict(os.environ))
        self.assertEqual(r.returncode, 0)
        self.assertIn("not written", r.stderr)
        self.engine()
        (self.r.root / "data" / "versions").write_text("a file where the folder goes\n")
        r = subprocess.run([sys.executable, str(SCRIPT), "record", "--since", str(self.T), "--project", "p",
                            "--repo", str(self.r.root)], capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(r.returncode, 0)
        self.assertIn("not written", r.stderr)

    def test_record_as_root_hands_folder_and_file_to_the_owner(self):
        self.engine()
        calls = []
        data = (self.r.root / "data").stat()
        with mock.patch.object(version.os, "geteuid", return_value=0), \
                mock.patch.object(version.os, "chown", side_effect=lambda p, u, g: calls.append((Path(p).name, u, g))):
            version.record(self.r.root, self.T, "p", [])
        self.assertIn(("versions", data.st_uid, data.st_gid), calls)
        self.assertIn(("images.json", data.st_uid, data.st_gid), calls)
        calls.clear()
        version.record_path(self.r.root).unlink()                   # as the office's user: written, no chown tried
        with mock.patch.object(version.os, "geteuid", return_value=1000), \
                mock.patch.object(version.os, "chown", side_effect=lambda p, u, g: calls.append(p)):
            version.record(self.r.root, self.T, "p", [])
        self.assertEqual(calls, [])
        self.assertIn("sha256:a", self.rec())

    def test_images_states(self):
        self.engine()
        self.seed({"sha256:a": {"commit": self.r.o1, "version": f"hp-dgo@{self.r.o1[:9]}"},
                   "sha256:c": {"commit": self.r.l1, "version": f"line@{self.r.l1[:9]}"}})
        im = version.images(self.r.root, "p", self.r.o1)
        got = {c["container"]: c["state"] for c in im["containers"]}
        self.assertEqual(got, {"web-hp": "built", "api-hp": "older build", "db-hp": "unknown",
                               "redis-hp": "not built here"})
        out = version.text({"public": {"tag": "v0.3.7", "remote": "public", "local": None, "error": None},
                            "line": version.line(self.r.root, "dgo-stable") | {"follows": True},
                            "office": version.office(self.r.root), "follow_log": None, "images": im, "project": "p"})
        self.assertIn("1 built at HEAD, 1 older build, 1 unknown", out)
        self.assertIn("older build", out)
        self.engine(fail=True)
        self.assertEqual(version.images(self.r.root, "p", self.r.o1)["error"], "the engine did not answer")

    def test_show_json(self):
        self.engine()
        r = subprocess.run([sys.executable, str(SCRIPT), "show", "--project", "p", "--json", "--repo",
                            str(self.r.root)], capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(r.returncode, 0, r.stderr)
        v = json.loads(r.stdout)
        self.assertEqual((v["line"]["batch"], v["office"]["commit"]), (10, self.r.o1))
        self.assertEqual(len(v["images"]["containers"]), 4)


def engine_answers() -> bool:
    try:
        return subprocess.run(["docker", "image", "ls", "-q"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@unittest.skipUnless(shutil.which("docker") and engine_answers(), "no engine answers here")
class RealEngine(unittest.TestCase):
    """The stand-in above cannot know what the real CLI refuses: the first record on the HP (2026-11-28) sent a
    template this CLI rejects and recorded nothing. Read only: two describes of what this engine already has."""

    def test_described_reads_the_real_cli(self):
        rc, out = version.docker("image", "ls", "-q", "--no-trunc")
        ids = out.split()[:3]
        if not ids:
            self.skipTest("the engine holds no image")
        objs = version.described("image", "inspect", *ids, "no-such-image:for-test-version")
        self.assertEqual({o["Id"] for o in objs}, set(ids), "every image, though one ref is gone")
        self.assertTrue(all(version.created_epoch(o["Created"]) for o in objs), [o["Created"] for o in objs])


def lib(script: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", f'. "{ROOT}/scripts/lib.sh" >/dev/null 2>&1\n' + script],
                          capture_output=True, text=True, timeout=300, env=dict(os.environ, **(env or {})))


STUBS = textwrap.dedent('''
    compose_when_idle_split() { return 1; }; compose_self_guard() { return 1; }; deploy_ledger_gate() { :; }
    compose_admit() { :; }; deploy_ledger_record() { :; }; export_host_tz() { :; }; export_cert_resolver() { :; }
    ccr_clamp_nofile() { :; }; dgo_assert_engine_socket() { :; }; image_refresh() { :; }; netns_rejoin() { :; }
    cpu_caps_apply() { :; }; filemount_refresh() { :; }
    _dcx_run() { return "${RC:-0}"; }
    images_record() { echo "RECORD $*"; }
''')


class LibWiring(unittest.TestCase):
    def test_dcx_records_after_a_build_only(self):
        for args, rc, want in (("build web", 0, True), ("up -d --build web", 0, True), ("build web", 1, True),
                               ("up -d web", 0, False), ("config", 0, False), ("ps", 0, False)):
            r = lib(STUBS + f'DGO_COMPOSE=/bin/true; dcx {args}; echo "rc=$?"', {"RC": str(rc)})
            self.assertIn(f"rc={rc}", r.stdout, f"dcx {args}: its exit code is the command's")
            self.assertEqual("RECORD " in r.stdout, want, f"dcx {args}: {r.stdout!r} {r.stderr[-300:]!r}")
            if want:
                since, head = r.stdout.split("RECORD ")[1].split()[:2]
                self.assertTrue(since.isdigit(), since)
                self.assertEqual(head, sh(ROOT, "git", "rev-parse", "HEAD"), "HEAD as the build began")

    def test_images_record_never_fails(self):
        tmp = Path(tempfile.mkdtemp(prefix="test-version-"))
        try:
            (tmp / "python3").write_text("#!/bin/sh\nexit 3\n")
            (tmp / "python3").chmod(0o755)
            r = lib(f'PATH="{tmp}:$PATH"; images_record 1795000000 a:b; echo "rc=$?"')
            self.assertIn("rc=0", r.stdout)
            self.assertIn("was not written", r.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ConfigIsTheSameAtEveryCommit(unittest.TestCase):
    """What dcx hands compose — arguments and the whole environment — at two commits. A per-commit value there would
    change every built service's config at every commit (C1's first design, corrected 2026-11-28)."""

    def differ(self, x: str, y: str) -> list[str]:
        """The arguments or variable NAMES that differ — never a value: the environment holds the caller's tokens."""
        return sorted({ln.partition("=")[0] for ln in set(x.splitlines()) ^ set(y.splitlines())})

    def dump(self, git_dir: Path, extra: str = "", cmd: str = "config") -> str:
        out = self.tmp / "compose.out"
        stub = self.tmp / "compose"
        stub.write_text(f'#!/bin/sh\n{{ printf "%s\\n" "$@"; env | LC_ALL=C sort; }} | grep -v '
                        f"-e '^GIT_DIR=' -e '^PWD=' -e '^OLDPWD=' -e '^_=' -e '^SHLVL=' > {out}\n")
        stub.chmod(0o755)
        if cmd != "config":
            # a build passes the gates in the way of a real one: the ledger (HEAD here is a throwaway repo's), the
            # heavy slot, the busy hold; and records nothing (images_record would ask the real engine)
            extra = ("deploy_ledger_gate() { :; }; compose_admit() { :; }; compose_when_idle_split() { return 1; }\n"
                     "compose_self_guard() { return 1; }; images_record() { :; }; deploy_ledger_record() { :; }\n"
                     "ccr_clamp_nofile() { :; }; dgo_assert_engine_socket() { :; }\n" + extra)
        # one command at two commits: the id a command waits for the host under (DGO_HOST_WAIT_ID) is a command's, no commit's
        r = lib(f'DGO_COMPOSE="{stub}"; {extra}\ndcx {cmd}; echo "rc=$?"',
                {"GIT_DIR": str(git_dir), "DGO_HOST_WAIT_ID": "one-command"})
        self.assertIn("rc=0", r.stdout, r.stderr[-500:])
        return out.read_text()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-version-"))
        self.a, self.b = Repo(self.tmp / "a"), Repo(self.tmp / "b")
        self.b.commit("a new commit")                               # b's HEAD is a's HEAD plus one commit
        self.ga, self.gb = self.a.root / ".git", self.b.root / ".git"
        self.assertNotEqual(sh(ROOT, "git", "rev-parse", "HEAD", env=dict(os.environ, GIT_DIR=str(self.ga))),
                            sh(ROOT, "git", "rev-parse", "HEAD", env=dict(os.environ, GIT_DIR=str(self.gb))))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_same_args_and_env_across_a_commit(self):
        self.assertEqual(self.differ(self.dump(self.ga), self.dump(self.gb)), [])
        self.assertEqual(self.differ(self.dump(self.ga, cmd="build web"), self.dump(self.gb, cmd="build web")), [])

    def test_the_check_sees_a_per_commit_value(self):
        leak = 'export_cert_resolver() { export DGO_BUILD_REVISION="$(git -C "${REPO_ROOT}" rev-parse HEAD)"; }'
        self.assertEqual(self.differ(self.dump(self.ga, leak), self.dump(self.gb, leak)), ["DGO_BUILD_REVISION"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
