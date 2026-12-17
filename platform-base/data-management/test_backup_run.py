"""test_backup_run.py — one backup of an office into restic through the store (backup_run.py, DGO-1523).

The real app under uvicorn, the fake generic drive of test_restic_store.py, a fake vault, a fake export
(the archiver itself is the program /api/export has always run), and — when docker is reachable — the
REAL helper container (restic/restic:0.18.0 by digest) on a docker network it shares with this process:

  - the first run makes the key in the vault once, creates the repository, backs up and checks;
  - a second run reuses the key and adds only what changed;
  - a key the repository does not open is never answered with a new repository;
  - a missing key in front of an existing repository, a silent vault, no room, a failed export, a
    second run at once, an undeclared target: each stops before anything is sent, and says so;
  - the key and the run's token are never on the helper's argv, in the log or in the result;
  - restic's backup is capped (`--limit-upload`, the helper's $6): the target's limit_upload_kib or the default, and
    a helper given no cap calls no restic;
  - the helper's CPU is a quarter of the host's cores as the engine counts them (0.25 to 1), or the target's own
    `cpus`, with GOMAXPROCS of it rounded up; restic's backup reads one file at a time (`--read-concurrency 1`),
    and — with a restic binary — the real restic takes it;
  - FILES IN PLACE (C14): the export stages the dumps alone, each volume and folder it left in place is mounted
    read-only at its fixed place (never one it cannot mount as it says), the room asked for is what was staged, and
    — with a restic binary — a snapshot made so restores through the archiver's import, its facts compared.

    # inside the data-management image, with the docker socket, on a network the helper joins, and
    # with the shared directory at the same path inside and outside (the helper mounts staging by it):
    docker network create probe-net
    docker run --rm --network probe-net --name probe -e TEST_SELF_HOST=probe -e TEST_NETWORK=probe-net \\
        -e TEST_SHARED_DIR=/tmp/shared -v /tmp/shared:/tmp/shared -v /var/run/docker.sock:/var/run/docker.sock \\
        -v "$PWD":/t -w /t -v <restic binary>:/usr/local/bin/restic:ro <data-management image> \\
        python3 test_backup_run.py
"""
from __future__ import annotations

import http.server
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("DEPLOYMENT_NAME", "exampleu")     # the office a run through the API backs up

import test_restic_store as T  # noqa: E402  (its fake drive, its WORK dir and the env it sets)
import uvicorn  # noqa: E402

import backup_run as BR  # noqa: E402
import inventory as INV  # noqa: E402
import restic_store as RS  # noqa: E402

# A first run's estimate sizes the office itself (docker system df, the archiver's `dc config` and its walk), and every
# run asks the daemon which containers write under staging: neither belongs in a test of the run's decisions, nor in
# test_herd_store's or test_mirror's, which import this module. Both are off here (no estimate, no container), which
# is the run as it was before them; the tests of the room put the real ones back, each with its own fakes.
REAL_ESTIMATE, REAL_MOUNTED = BR.estimate, BR.mounted
BR.estimate = lambda log: None
BR.mounted = lambda root: []

SHARED =pathlib.Path(os.environ.get("TEST_SHARED_DIR") or tempfile.mkdtemp(prefix="backup-run-"))
SELF_HOST = os.environ.get("TEST_SELF_HOST") or ""
NETWORK = os.environ.get("TEST_NETWORK") or ""
RESTIC = os.environ.get("RESTIC_BIN") or shutil.which("restic")


def _docker_ok() -> bool:
    if not (SELF_HOST and NETWORK and shutil.which("docker")):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


DOCKER = _docker_ok()


class FakeVault(http.server.ThreadingHTTPServer):
    """connections' instance API: GET /api/instances/<id>/secret (200/404), POST /api/instances (200/409)."""
    daemon_threads = True

    def __init__(self):
        self.instances: dict[str, dict] = {}
        self.posts = 0
        self.fail = 0
        self.gets: dict[str, int] = {}
        self.swap: tuple[str, int, str] | None = None   # (id, on the n-th read, the key it holds from then)
        super().__init__(("127.0.0.1", T._port()), _VaultHandler)


class _VaultHandler(http.server.BaseHTTPRequestHandler):
    server: FakeVault

    def log_message(self, *a):
        pass

    def _send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.server.fail:
            return self._send(self.server.fail, {"error": "vault down"})
        parts = self.path.strip("/").split("/")
        if len(parts) == 4 and parts[:2] == ["api", "instances"] and parts[3] == "secret":
            n = self.server.gets[parts[2]] = self.server.gets.get(parts[2], 0) + 1
            sw = self.server.swap
            if sw and sw[0] == parts[2] and n >= sw[1] and parts[2] in self.server.instances:
                self.server.instances[parts[2]]["secret"] = {"key": sw[2]}
            rec = self.server.instances.get(parts[2])
            return self._send(200, {"secret": rec["secret"]}) if rec else self._send(404, {"error": "unknown"})
        return self._send(404, {})

    def do_POST(self):
        self.server.posts += 1                          # every attempt to make a key, answered or not
        if self.server.fail:
            return self._send(self.server.fail, {"error": "vault down"})
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if b["id"] in self.server.instances:
            return self._send(409, {"error": "exists"})
        self.server.instances[b["id"]] = {"protocol": b["protocol"], "secret": b["secret"]}
        return self._send(200, {"id": b["id"]})


VAULT: FakeVault
SERVER: uvicorn.Server
OFFICE = "exampleu"


def setUpModule():
    global VAULT, SERVER
    T.setUpModule()                                   # the fake drive and the targets file
    BR.MIN_INTERVAL = 0                               # runs back to back here; the interval has its own test
    VAULT = FakeVault()
    threading.Thread(target=VAULT.serve_forever, daemon=True).start()
    BR.VAULT = f"http://127.0.0.1:{VAULT.server_address[1]}"
    if DOCKER:
        # a second listener of the same app, on every interface, for the helper container to reach
        port = T._port()
        SERVER = uvicorn.Server(uvicorn.Config(T.APP.app, host="0.0.0.0", port=port, log_level="warning",
                                               lifespan="off"))
        threading.Thread(target=SERVER.run, daemon=True).start()
        for _ in range(100):
            if SERVER.started:
                break
            time.sleep(0.05)
        BR.SELF = f"{SELF_HOST}:{port}"
        BR.NETWORK = NETWORK
    tgt = json.loads((T.WORK / "targets.json").read_text())
    tgt["targets"]["herd-run"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/run")
    tgt["targets"]["herd-wrongkey"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/wrongkey")
    tgt["targets"]["herd-swapped"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/swapped")
    tgt["targets"]["herd-unlock"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/unlock")
    # a repository on THIS machine (the drive-local files app), as the HP's office-daily (DGO-2922)
    tgt["targets"]["here-run"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/here",
                                      connection_id="drive_local-test")
    (T.WORK / "targets.json").write_text(json.dumps(tgt, ensure_ascii=False))


def tearDownModule():
    if DOCKER:
        SERVER.should_exit = True
    VAULT.shutdown()
    T.tearDownModule()


def fake_export(files: dict[str, bytes], calls: list | None = None):
    def export(staging: pathlib.Path, log):
        if calls is not None:
            calls.append(staging)
        for rel, data in files.items():
            p = staging / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        (staging / "manifest.json").write_text(json.dumps({"artifacts": sorted(files)}))
        log(f"exported {len(files)} file(s)")
    return export


class Recorder:
    """subprocess.run as backup_run calls it, with every argv and stdin kept for the assertions."""

    def __init__(self):
        self.calls: list[tuple[list, str]] = []
        self._real = subprocess.run

    def __call__(self, argv, *a, **kw):
        self.calls.append((list(argv), kw.get("input") or ""))
        return self._real(argv, *a, **kw)


def _local_snapshots(folder: str, key: str) -> list[dict]:
    """The drive's folder opened as a plain local repository, with nothing of DGO."""
    pw = SHARED / "pw-check"
    pw.write_text(key)
    try:
        p = subprocess.run([RESTIC, "-r", str(T.DRIVE.root / folder.strip("/")), "--no-cache", "snapshots", "--json"],
                           env={"PATH": os.environ.get("PATH", ""), "RESTIC_PASSWORD_FILE": str(pw)},
                           capture_output=True, text=True, timeout=120)
    finally:
        pw.unlink()
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


# ── without docker: the parts that decide ───────────────────────────────────────────────────────
class Decisions(unittest.TestCase):
    def setUp(self):
        VAULT.instances.clear()
        VAULT.posts = 0
        VAULT.fail = 0

    def test_the_key_is_made_once_and_only_for_a_new_repository(self):
        k1, fp1 = BR.office_key(OFFICE, repo_exists=False)
        k2, fp2 = BR.office_key(OFFICE, repo_exists=True)
        self.assertEqual((k1, fp1), (k2, fp2))
        self.assertEqual(VAULT.posts, 1)
        self.assertEqual(VAULT.instances[f"backup_key-{OFFICE}"]["protocol"], "backup_key")

    def test_a_missing_key_in_front_of_an_existing_repository_is_never_replaced(self):
        with self.assertRaises(BR.Failed) as c:
            BR.office_key(OFFICE, repo_exists=True)
        self.assertIn("No new key", str(c.exception))
        self.assertEqual(VAULT.posts, 0)

    def test_a_vault_that_does_not_answer_makes_nothing(self):
        for st in (500, 503):
            VAULT.fail = st
            with self.assertRaises(BR.Failed):
                BR.office_key(OFFICE, repo_exists=False)
        VAULT.fail = 0
        self.assertEqual((VAULT.posts, VAULT.instances), (0, {}))
        BR.VAULT, saved = "http://127.0.0.1:9", BR.VAULT        # nothing listens there
        try:
            with self.assertRaises(BR.Failed):
                BR.office_key(OFFICE, repo_exists=False)
        finally:
            BR.VAULT = saved

    def test_the_helper_argv_carries_no_secret_and_a_pinned_image(self):
        argv = BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7")
        self.assertIn("@sha256:", BR.RESTIC_IMAGE)
        self.assertEqual(argv[argv.index("--log-driver") + 1], "none")
        self.assertIn("/s:/backup/office:ro", argv)
        self.assertFalse(any("RESTIC_PASSWORD=" in a for a in argv))
        # its one environment variable is GOMAXPROCS (CPU_SHARE), never a secret: no other -e, --env or --env-file
        self.assertEqual([a for a in argv if a.startswith(("-e", "--env"))], ["-e"])
        self.assertRegex(argv[argv.index("-e") + 1], r"^GOMAXPROCS=[0-9]+$")
        # restic's cache is kept across nights (2026-12-10: without it a backup re-fetched each parent tree over HTTP
        # for 5 h and uploaded nothing): one named volume, never a host path
        self.assertIn(f"{BR.cache_volume()}:/cache", argv)
        # this app's declared volume (compose's <project>_restic-cache, data.volumes + data.cache), never a host path
        self.assertTrue(BR.cache_volume().endswith("_restic-cache"), BR.cache_volume())
        self.assertNotIn("/", BR.cache_volume())

    def test_the_helper_argv_carries_the_upload_cap_as_its_sixth_argument(self):
        # 2026-11-28: vps1's first copy, uncapped, took its public door down for six minutes (LIMIT_UPLOAD_KIB)
        argv = BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7")
        tail = argv[argv.index("restic-run") + 1:]
        self.assertEqual(len(tail), 6, "the helper's $1…$6")
        self.assertEqual(tail[-1], str(BR.LIMIT_UPLOAD_KIB), "a target that names no cap has the default")
        self.assertGreaterEqual(BR.LIMIT_UPLOAD_KIB, RS.LIMIT_UPLOAD_MIN_KIB)
        self.assertEqual(BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7", limit_kib=512)[-1], "512")
        for bad in (63, 0, -1, "4096", 4096.0, True, None, RS.LIMIT_UPLOAD_MAX_KIB + 1):
            with self.assertRaises(ValueError, msg=repr(bad)):
                BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7", limit_kib=bad)

    def test_the_helpers_cpu_is_a_quarter_of_the_hosts_cores_and_gomaxprocs_its_share_rounded_up(self):
        # 2026-11-28: the helper's 1 CPU was half of vps1's 2 cores while its backup took vps1's public door down
        def cpu(argv):
            return argv[argv.index("--cpus") + 1], [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
        for cores, want in ((1, "0.25"), (2, "0.5"), (3, "0.75"), (4, "1"), (6, "1"), (16, "1"), (None, "0.25")):
            argv = BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7", cpus=BR.cpu_share(cores))
            self.assertEqual(cpu(argv), (want, ["GOMAXPROCS=1"]), f"{cores} cores")
            self.assertLess(argv.index("--cpus"), argv.index(BR.RESTIC_IMAGE), "docker's option, not the helper's")
            self.assertEqual(len(argv[argv.index("restic-run") + 1:]), 6, "the helper's $1…$6 are where they were")
        # a target's own share: GOMAXPROCS is it rounded up
        for cpus, want in ((0.1, ("0.1", ["GOMAXPROCS=1"])), (1.5, ("1.5", ["GOMAXPROCS=2"])),
                           (2, ("2", ["GOMAXPROCS=2"])), (2.5, ("2.5", ["GOMAXPROCS=3"])), (4.0, ("4", ["GOMAXPROCS=4"]))):
            self.assertEqual(cpu(BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7", cpus=cpus)), want, cpus)
        for bad in (0.09, 0, -1, 4.01, "1", True, None, float("nan"), float("inf")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                BR.helper_argv("n", pathlib.Path("/s"), OFFICE, "r1", "3/7", cpus=bad)

    def test_the_hosts_cores_are_the_engines_count_and_unknown_when_it_does_not_say(self):
        asked = []

        def engine(argv, *a, **kw):
            asked.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, stdout="6\n", stderr="")
        with mock.patch.object(BR.subprocess, "run", engine):
            self.assertEqual(BR.host_cores(), 6)
        self.assertEqual(asked, [["docker", "info", "--format", "{{.NCPU}}"]], "the engine's count, not this container's")
        for rc, out in ((0, "0\n"), (0, ""), (0, "two"), (0, "2 4"), (0, "-2"), (0, "٣"), (1, "2\n")):
            with mock.patch.object(BR.subprocess, "run",
                                   lambda argv, *a, **kw: subprocess.CompletedProcess(argv, rc, stdout=out, stderr="")):
                self.assertIsNone(BR.host_cores(), (rc, out))
        for err in (FileNotFoundError("docker"), subprocess.TimeoutExpired("docker", 60)):
            with mock.patch.object(BR.subprocess, "run", side_effect=err):
                self.assertIsNone(BR.host_cores(), err)

    def test_restic_lines_become_a_result(self):
        out = "\n".join([json.dumps({"step": "init", "ok": True}),
                         json.dumps({"message_type": "summary", "snapshot_id": "ab" * 32,
                                     "total_files_processed": 3, "total_bytes_processed": 99, "data_added": 7}),
                         "not json", json.dumps({"step": "check", "ok": True, "subset": "1/7"})])
        r = BR._parse(out)
        self.assertEqual((r["snapshot"], r["files"], r["added"]), ("ab" * 32, 3, 7))
        self.assertEqual([s["step"] for s in r["steps"]], ["init", "check"])

    def test_refusals_happen_before_anything_is_sent(self):
        calls = []
        for target, why in (("nobody", "no backup target"),):
            with self.assertRaises(BR.Refused) as c:
                BR.run(target, OFFICE, SHARED, SHARED / "state", fake_export({"a": b"x"}, calls), lambda s: None)
            self.assertIn(why, str(c.exception))
        with self.assertRaises(BR.Refused):
            BR.run("herd-run", "Not An Office", SHARED, SHARED / "state", fake_export({}, calls), lambda s: None)
        saved = BR.MIN_FREE
        BR.MIN_FREE = 1 << 62
        try:
            with self.assertRaises(BR.Refused) as c:
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export({}, calls), lambda s: None)
            self.assertIn("GB free", str(c.exception))
        finally:
            BR.MIN_FREE = saved
        self.assertTrue(BR._ONE.acquire(blocking=False))
        try:
            with self.assertRaises(BR.Refused) as c:
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export({}, calls), lambda s: None)
            self.assertIn("already going", str(c.exception))
        finally:
            BR._ONE.release()
        self.assertEqual(calls, [], "an export ran for a refused run")
        self.assertEqual(VAULT.posts, 0, "a key was made for a refused run")

    def test_a_failed_export_sends_nothing_and_leaves_nothing(self):
        def broken(staging, log):
            (staging / "half").write_bytes(b"half an archive")
            raise BR.Failed("the export stopped (exit 1)")
        opened = []
        real_open = RS.RUNS.open
        RS.RUNS.open = lambda *a, **k: opened.append(a) or real_open(*a, **k)
        try:
            with self.assertRaises(BR.Failed):
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state", broken, lambda s: None)
        finally:
            RS.RUNS.open = real_open
        self.assertEqual(opened, [], "a token was opened for an export that failed")
        self.assertEqual(list((SHARED / ".restic-staging").iterdir()), [], "staging left behind")

    def test_the_runs_result_names_what_the_export_left_out(self):
        # DGO-1510: «every run's report and manifest name the unclaimed volumes with their size». The archiver's
        # manifest names them; the run's result (what is kept and shown) carries the same list, or says the
        # listing failed. The helper is faked here: what is tested is what the run makes of the export.
        def export_naming(man_extra):
            def export(staging, log):
                (staging / "a").write_bytes(b"x")
                (staging / "manifest.json").write_text(json.dumps({"artifacts": ["a"], **man_extra}))
            return export

        summary = json.dumps({"message_type": "summary", "snapshot_id": "cd" * 32, "total_files_processed": 1,
                              "total_bytes_processed": 1, "data_added": 1})
        real_run = BR.subprocess.run

        def helper(argv, *a, **kw):
            if argv[:2] == ["docker", "run"]:
                return subprocess.CompletedProcess(argv, 0, stdout=summary + "\n", stderr="")
            return real_run(argv, *a, **kw)

        named = {"undeclared_volumes": [{"name": "exf-release", "project": None, "ours": False, "size": "33MB"},
                                        {"name": "exampleu_old", "project": "exampleu", "ours": True, "size": None}],
                 "anonymous_volumes": 2}
        failed = {"undeclared_volumes_error": "TimeoutExpired: docker volume ls"}
        BR.subprocess.run = helper
        try:
            lines: list[str] = []
            r = BR.run("herd-run", OFFICE, SHARED, SHARED / "state-left-out", export_naming(named), lines.append)
            self.assertEqual(r["not_carried"], {"volumes": [{"name": "exf-release", "project": None, "size": "33MB"},
                                                            {"name": "exampleu_old", "project": "exampleu", "size": None}],
                                                "anonymous": 2})
            self.assertEqual(BR.last(SHARED / "state-left-out", "herd-run")["not_carried"], r["not_carried"])
            self.assertTrue(any("exf-release (33MB)" in s and "exampleu_old (size unknown)" in s and "2 anonymous" in s
                                for s in lines), lines)
            BR.MIN_INTERVAL, saved = 0, BR.MIN_INTERVAL
            try:
                r = BR.run("herd-run", OFFICE, SHARED, SHARED / "state-left-out", export_naming(failed), lines.append)
            finally:
                BR.MIN_INTERVAL = saved
            self.assertEqual(r["not_carried"], {"volumes": None, "anonymous": None,
                                                "error": "TimeoutExpired: docker volume ls"})
            self.assertTrue(any("UNKNOWN" in s for s in lines), lines)
        finally:
            BR.subprocess.run = real_run

    def test_a_manifest_that_says_nothing_of_the_listing_is_unknown_never_nothing_left_out(self):
        # an older archiver, an app-scoped export, a manifest that is not what it should be: UNKNOWN, and never the
        # run's end — the list is a report (the second reader)
        d = pathlib.Path(tempfile.mkdtemp(prefix="left-out-"))
        for body in (json.dumps({"artifacts": []}), json.dumps(["not", "a", "dict"]),
                     json.dumps({"undeclared_volumes": [1, 2]}), json.dumps({"undeclared_volumes": None}), "{torn"):
            (d / "manifest.json").write_text(body)
            out = BR.left_out(d)
            self.assertEqual((out["volumes"], out["anonymous"]), (None, None), body)
            self.assertTrue(out["error"], body)
        (d / "manifest.json").unlink()
        self.assertIsNone(BR.left_out(d)["volumes"])
        (d / "manifest.json").write_text(json.dumps({"undeclared_volumes": [], "anonymous_volumes": 0}))
        self.assertEqual(BR.left_out(d), {"volumes": [], "anonymous": 0})

    def test_runs_keep_their_interval_across_a_restart(self):
        state = SHARED / "state-interval"
        BR._mark_started(state, "herd-run")               # kept in the volume: a restarted service reads it
        saved, BR.MIN_INTERVAL = BR.MIN_INTERVAL, 3600
        calls = []
        try:
            with self.assertRaises(BR.Refused) as c:
                BR.run("herd-run", OFFICE, SHARED, state, fake_export({}, calls), lambda s: None)
            self.assertIn("min ago", str(c.exception))
        finally:
            BR.MIN_INTERVAL = saved
        self.assertEqual((calls, VAULT.posts), ([], 0))

    def test_what_a_run_cut_short_left_in_staging_goes_at_the_next_start(self):
        left = SHARED / ".restic-staging" / "20261109T000000Z-dead"
        (left / "volumes").mkdir(parents=True)
        (left / "volumes" / "n8n.tar.gz").write_bytes(b"x" * 1000)
        saved, BR.MIN_FREE = BR.MIN_FREE, 1 << 62       # refused at the room check, after the sweep
        try:
            with self.assertRaises(BR.Refused):
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export({}), lambda s: None)
        finally:
            BR.MIN_FREE = saved
        self.assertFalse(left.exists())

    def test_the_room_asked_for_is_the_last_export_and_a_fifth(self):
        state = SHARED / "state-room"
        BR._keep(state, "herd-run", {"snapshot": "x", "bytes": shutil.disk_usage(SHARED).free})
        with self.assertRaises(BR.Refused) as c:
            BR.run("herd-run", OFFICE, SHARED, state, fake_export({}), lambda s: None)
        self.assertIn("the last export", str(c.exception))

    def test_a_full_windows_drive_under_the_guest_refuses_the_run(self):
        # DGO-2922: the HP's night run added 14.1 GB to its repository and C: went to 0, while the guest showed 865 GB
        state = SHARED / "state-host"
        BR._keep(state, "herd-run", {"snapshot": "x", "staged": 1000, "added": 14_000_000_000})
        saved = BR.host_drive_free
        try:
            BR.host_drive_free = lambda fetch=None: 0
            with self.assertRaises(BR.Refused) as c:
                BR.run("herd-run", OFFICE, SHARED, state, fake_export({}), lambda s: None)
            self.assertIn("Windows drive", str(c.exception))
            BR.host_drive_free = lambda fetch=None: None      # off WSL, or the machine app silent: as before
            try:
                BR.run("herd-run", OFFICE, SHARED, state, fake_export({}), lambda s: None)
            except BR.Refused as e:
                self.assertNotIn("Windows drive", str(e))
            except Exception:                                 # noqa: BLE001 — what follows admission is not asked here
                pass
            # room for the export but not for 14 GB more: refused only where the repository grows on this machine
            BR.host_drive_free = lambda fetch=None: BR.MIN_FREE + 10_000
            here = SHARED / "state-here"
            BR._keep(here, "here-run", {"snapshot": "x", "staged": 1000, "added": 14_000_000_000})
            with self.assertRaises(BR.Refused) as c:
                BR.run("here-run", OFFICE, SHARED, here, fake_export({}), lambda s: None)
            self.assertIn("added to its repository here", str(c.exception))
            try:
                BR.run("herd-run", OFFICE, SHARED, state, fake_export({}), lambda s: None)
            except BR.Refused as e:
                self.assertNotIn("Windows drive", str(e))     # a herd store grows elsewhere (the reader)
            except Exception:                                 # noqa: BLE001
                pass
        finally:
            BR.host_drive_free = saved
        self.assertEqual(BR.host_drive_free(lambda: {"windows": {"free": 5}}), 5)
        self.assertIsNone(BR.host_drive_free(lambda: {"root": {"free": 9}}))

    def test_an_export_that_hangs_is_stopped_at_its_deadline(self):
        probe = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            probe.kill()
        except PermissionError:
            probe.wait()
            # Ubuntu 26.04's stacked AppArmor label denies signals inside a container (DGO-1604): the
            # watchdog cannot work here, so this host proves nothing about it either way
            self.skipTest("this host denies signals inside a container (DGO-1604)")
        probe.wait()
        repo = SHARED / "fake-repo"
        (repo / "scripts").mkdir(parents=True, exist_ok=True)
        (repo / "scripts" / "deployment-archive.py").write_text(
            "import sys, time\nprint('exporting', flush=True)\ntime.sleep(60)\n")
        saved, BR.EXPORT_TIMEOUT = BR.EXPORT_TIMEOUT, 1.0
        t0 = time.monotonic()
        try:
            with self.assertRaises(BR.Failed) as c:
                BR.archiver_export(repo)(SHARED / "fake-out", lambda s: None)
        finally:
            BR.EXPORT_TIMEOUT = saved
        self.assertIn("ran past", str(c.exception))
        self.assertLess(time.monotonic() - t0, 20)

    def test_the_default_address_is_this_offices_own_container(self):
        # compose's container_name: two offices on one engine both answer to the bare service name
        env = dict(os.environ, DEPLOYMENT_NAME="exampleu")
        env.pop("DATA_REPO_SELF", None)
        p = subprocess.run([sys.executable, "-c", "import backup_run as b; print(b.SELF)"], cwd=str(HERE), env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.stdout.strip(), "data-management-exampleu:8080", p.stderr)


# ── the room: a first run's estimate, the floor, the containers under staging ───────────────────
GB = 10 ** 9


def _disk(free):
    """shutil.disk_usage as the run reads it, with `free()` free."""
    return lambda path: types.SimpleNamespace(total=100 * GB, used=100 * GB - free(), free=free())


def _signals_or_skip(test: unittest.TestCase):
    probe = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        probe.kill()
    except PermissionError:
        probe.wait()
        test.skipTest("this host denies signals inside a container (DGO-1604)")
    probe.wait()


class FakeEngine:
    """The docker daemon as backup_run asks it (`ps -q`, `inspect`, `rm -f`), its containers only rows; any other
    command goes to the real subprocess.run. In a `with`, it is the engine of the real `mounted`."""

    def __init__(self):
        self.containers: dict[str, dict] = {}
        self.removed: list[str] = []
        self.on_rm = lambda name: None
        self._real = subprocess.run

    def add(self, name: str, *binds, volume: str | None = None) -> str:
        cid = f"{len(self.containers) + 1:012x}"
        mounts = [{"Type": "bind", "Source": str(b), "Destination": "/out", "RW": True} for b in binds]
        if volume:
            mounts.append({"Type": "volume", "Name": volume, "Source": f"/var/lib/docker/volumes/{volume}/_data",
                           "Destination": "/v", "RW": False})
        self.containers[cid] = {"Id": cid, "Name": "/" + name, "Mounts": mounts}
        return cid

    def __call__(self, argv, *a, **kw):
        argv = list(argv)
        if argv[:3] == ["docker", "ps", "-q"]:
            return subprocess.CompletedProcess(argv, 0, stdout="".join(c + "\n" for c in self.containers), stderr="")
        if argv[:2] == ["docker", "inspect"]:
            rows = [self.containers[i] for i in argv[2:] if i in self.containers]
            return subprocess.CompletedProcess(argv, 0 if len(rows) == len(argv) - 2 else 1,
                                               stdout=json.dumps(rows), stderr="")
        if argv[:3] == ["docker", "rm", "-f"]:
            name = self.containers.pop(argv[3])["Name"].lstrip("/")
            self.on_rm(name)
            self.removed.append(name)
            return subprocess.CompletedProcess(argv, 0, stdout=argv[3] + "\n", stderr="")
        return self._real(argv, *a, **kw)

    def __enter__(self):
        self._saved = BR.subprocess.run, BR.mounted
        BR.subprocess.run, BR.mounted = self, REAL_MOUNTED
        return self

    def __exit__(self, *exc):
        BR.subprocess.run, BR.mounted = self._saved


# An archiver that fills its staging: a child of it (as a hook's tar client is) writes `tick` until it is killed,
# and the archiver itself never ends on its own
FILLING = r"""import os, subprocess, sys, time
tick = os.path.join(sys.argv[sys.argv.index("--out") + 1], "tick")
subprocess.Popen([sys.executable, "-c", "import sys, time\nt0 = time.time()\nwhile time.time() - t0 < 30:\n"
                  "    open(sys.argv[1], 'a').write('x')\n    time.sleep(0.02)\n", tick],
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
while not os.path.exists(tick):
    time.sleep(0.01)
print("exporting", flush=True)
time.sleep(60)
"""


class Room(unittest.TestCase):
    """vps1's first night (2026-11-28, job 55339a03bdca): no last export to size the room by, nothing that read the
    disk while the export ran (9.7 GB free went to 4.5 GB), and a tar container that wrote 1.8 GB more after the
    service was restarted. Each is a test here, with fakes: no docker, and no disk but a temporary directory."""

    def setUp(self):
        VAULT.instances.clear()
        VAULT.posts = 0
        VAULT.fail = 0

    def test_a_first_run_is_refused_by_its_estimate(self):
        calls, asked = [], []
        state = SHARED / "state-estimate"
        # vps1's own numbers: 9.7 GB free, and a full export of about 15 GB (recordings, n8n's storage, asr_data)
        with mock.patch.object(BR, "estimate", lambda log: asked.append(1) or 15 * GB), \
                mock.patch.object(BR.shutil, "disk_usage", _disk(lambda: int(9.7 * GB))):
            with self.assertRaises(BR.Refused) as c:
                BR.run("herd-run", OFFICE, SHARED, state, fake_export({"a": b"x"}, calls), lambda s: None)
        said = str(c.exception)
        self.assertIn("9.7 GB free", said)
        self.assertIn(f"{(BR.MIN_FREE + 18 * GB) / 1e9:.1f} GB needed", said)
        self.assertIn("this first export, estimated at 15.0 GB, and a fifth", said)
        self.assertEqual((asked, calls, VAULT.posts), ([1], [], 0), "something was made for a refused run")
        # a run with a last export goes by it, and is never estimated
        BR._keep(state, "herd-run", {"snapshot": "x", "bytes": 15 * GB})
        with mock.patch.object(BR, "estimate", lambda log: self.fail("a run with a last export was estimated")), \
                mock.patch.object(BR.shutil, "disk_usage", _disk(lambda: int(9.7 * GB))):
            with self.assertRaises(BR.Refused) as c:
                BR.run("herd-run", OFFICE, SHARED, state, fake_export({}, calls), lambda s: None)
        self.assertIn("the last export and a fifth", str(c.exception))

    def test_an_estimate_that_fits_or_none_at_all_lets_the_run_start(self):
        # no estimate is no refusal (the floor guards the export alone): a run is never refused for good by a sizing
        for guess in (5 * GB, None):
            calls = []

            def export(staging, log):
                calls.append(staging)
                raise BR.Failed("stopped here by the test")
            with mock.patch.object(BR, "estimate", lambda log, g=guess: g), \
                    mock.patch.object(BR.shutil, "disk_usage", _disk(lambda: int(9.7 * GB))):
                with self.assertRaises(BR.Failed):
                    BR.run("herd-run", OFFICE, SHARED, SHARED / f"state-fits-{guess}", export, lambda s: None)
            self.assertEqual(len(calls), 1, f"the export did not start with an estimate of {guess}")

    def test_the_estimate_counts_what_is_staged_only(self):
        # C14: the export leaves every volume and folder in place (restic reads them there) and the caches out, so a
        # first run's room is its hooks' dumps: the office's databases, at their own size. vps1's 7.4 GB of recordings,
        # 3.6 GB of n8n's binary data and 3.4 GB asr cache are not counted — they were what refused it (bab93e9f0).
        dbs = [{"container": "db-a-p", "error": None,
                "databases": [{"name": "app", "bytes": int(0.4 * GB)}, {"name": "postgres", "bytes": 8 * 1024 ** 2}]},
               {"container": "db-b-p", "error": None,
                "databases": [{"name": "postgres", "bytes": int(0.2 * GB)}, {"name": "logs", "bytes": None}]},
               {"container": "db-c-p", "error": "no psql login worked (tried app)", "databases": []}]
        asked, lines = [], []

        def live_databases(project, table_limit=40):
            asked.append(project)
            return dbs
        files = mock.Mock(side_effect=AssertionError("the volumes or the folders were sized: they are not staged"))
        with mock.patch.object(INV, "project_name", lambda: "p"), \
                mock.patch.object(INV, "live_databases", live_databases), \
                mock.patch.object(INV, "live_volumes", files), mock.patch.object(INV, "stateful_binds", files), \
                mock.patch.object(INV, "all_apps", files):
            got = REAL_ESTIMATE(lines.append)
        self.assertEqual(got, int(0.4 * GB) + 8 * 1024 ** 2 + int(0.2 * GB))
        self.assertEqual(asked, ["p"])
        self.assertTrue(any("estimated at 0.6 GB" in s and "3 database(s) in 2 instance(s)" in s
                            and "read in place" in s and "1 database(s) of no known size" in s
                            and "db-c-p" in s for s in lines), lines)
        # vps1's night: 9.7 GB free, and this estimate, is admitted (2 GB + a fifth of 0.6 GB)
        with mock.patch.object(BR, "estimate", lambda log: got), \
                mock.patch.object(BR.shutil, "disk_usage", _disk(lambda: int(9.7 * GB))):
            with self.assertRaises(BR.Failed) as c:
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state-staged-estimate",
                       lambda staging, log: (_ for _ in ()).throw(BR.Failed("stopped here by the test")), lambda s: None)
        self.assertIn("stopped here by the test", str(c.exception))

        # nothing sized, or an inventory that broke: no estimate, said — never a refusal of its own
        lines.clear()
        with mock.patch.object(INV, "project_name", lambda: "p"), \
                mock.patch.object(INV, "live_databases", lambda project, table_limit=40: dbs[2:]):
            self.assertIsNone(REAL_ESTIMATE(lines.append))
        with mock.patch.object(INV, "project_name", lambda: "p"), \
                mock.patch.object(INV, "live_databases", mock.Mock(side_effect=OSError("no docker"))):
            self.assertIsNone(REAL_ESTIMATE(lines.append))
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(all("no estimate" in s and "the floor guards it alone" in s for s in lines), lines)
        self.assertIn("db-c-p", lines[0])

    def test_the_floor_stops_an_export_that_fills_the_disk(self):
        _signals_or_skip(self)
        repo = SHARED / "fake-repo-floor"
        (repo / "scripts").mkdir(parents=True, exist_ok=True)
        (repo / "scripts" / "deployment-archive.py").write_text(FILLING)
        staging = pathlib.Path(tempfile.mkdtemp(prefix="floor-", dir=SHARED))
        tick = staging / "tick"
        # the disk fills as the export writes: 9.7 GB free before its first byte, 1.5 GB once it writes
        free = _disk(lambda: int(1.5 * GB) if tick.exists() else int(9.7 * GB))
        lines: list[str] = []
        t0 = time.monotonic()
        with mock.patch.object(BR, "FLOOR_EVERY", 0.05), mock.patch.object(BR.shutil, "disk_usage", free):
            with self.assertRaises(BR.Failed) as c:
                BR.archiver_export(repo)(staging, lines.append)
        self.assertLess(time.monotonic() - t0, 20, "the floor did not stop the export")
        self.assertIn("the export stopped at the floor: 1.5 GB free", str(c.exception))
        self.assertIn("nothing was sent", str(c.exception))
        self.assertIn("exporting", lines)
        # the archiver's child went with it (its process group): what it wrote stops growing
        time.sleep(0.2)
        n = tick.stat().st_size
        time.sleep(0.5)
        self.assertEqual(tick.stat().st_size, n, "a child of the export wrote on after the floor")

    def test_a_stopped_export_takes_its_containers_with_it_and_no_other(self):
        root = SHARED / ".restic-staging"
        lines: list[str] = []
        with FakeEngine() as engine:
            engine.add("data-management-exampleu", SHARED)                 # the archive root itself: this service's
            engine.add("n8n-exampleu", "/repo/data/n8n/home")
            engine.add("lookalike", str(root) + "-old")                  # a name that only begins like staging's

            made = []

            def export(staging, log):
                # the archiver's tar and a hook's, as tonight's: each its own container, writing into staging
                made.append(staging)
                engine.add("tar-asr", staging / "volumes", volume="exampleu_asr_data")
                engine.add("hook-n8n-tar", staging / "apps" / "n8n")
                raise BR.Failed("the export stopped at the floor: 1.9 GB free on the archive root; nothing was sent")
            with self.assertRaises(BR.Failed) as c:
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state-stop", export, lines.append)
        self.assertIn("at the floor", str(c.exception))
        self.assertEqual(sorted(engine.removed), ["hook-n8n-tar", "tar-asr"])
        self.assertEqual(sorted(c["Name"] for c in engine.containers.values()),
                         ["/data-management-exampleu", "/lookalike", "/n8n-exampleu"])
        self.assertIn(f"stopped tar-asr: it was writing into {made[0] / 'volumes'}", lines)
        self.assertIn(f"stopped hook-n8n-tar: it was writing into {made[0] / 'apps' / 'n8n'}", lines)
        self.assertFalse(made[0].exists(), "staging left behind")

    def test_a_run_cut_short_has_its_containers_stopped_before_its_files_go(self):
        root = SHARED / ".restic-staging"
        left = root / "20261128T011400Z-dead"
        (left / "volumes").mkdir(parents=True)
        (left / "volumes" / "apitools_asr_data.tar.gz.part").write_bytes(b"x" * 1000)
        seen, lines = [], []
        with FakeEngine() as engine:
            engine.add("tar-asr", left / "volumes", volume="exampleu_asr_data")     # left by a restart of the service
            engine.add("data-management-exampleu", SHARED)
            engine.on_rm = lambda name: seen.append((name, left.exists()))
            with mock.patch.object(BR, "MIN_FREE", 1 << 62):                     # refused at the room, after the sweep
                with self.assertRaises(BR.Refused):
                    BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export({}), lines.append)
        self.assertEqual(seen, [("tar-asr", True)], "the tar was not stopped, or only once its directory was gone")
        self.assertFalse(left.exists())
        self.assertEqual([c["Name"] for c in engine.containers.values()], ["/data-management-exampleu"])
        self.assertIn(f"stopped tar-asr: it was writing into {left / 'volumes'}", lines)

    def test_an_engine_that_does_not_answer_is_said_and_stops_nothing(self):
        lines: list[str] = []
        with mock.patch.object(BR, "mounted", REAL_MOUNTED), \
                mock.patch.object(BR.subprocess, "run", side_effect=FileNotFoundError("docker")):
            self.assertEqual(BR.stop_mounted(SHARED / ".restic-staging", lines.append), [])
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("were not listed", lines[0])


# ── FILES IN PLACE: what the export left where it lies is mounted, never staged (C14) ───────────
def in_place_manifest(staging: pathlib.Path, artifacts: dict) -> None:
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "manifest.json").write_text(json.dumps({"files_in_place": True, "artifacts": artifacts}))


def _entry(of, source, place, note, **extra):
    return {"kind": "in-place", "of": of, "source": source, "place": place, "note": note, "bytes": 0, "sha256": "",
            "app": "x", **extra}


VOL = _entry("volume", "exampleu_rec_vol", "files/volumes/rec_vol", "rec")
REC = _entry("bind", "/repo/data/rec/files", "files/paths/data/rec/files", "data/rec/files",
             exclude=[])
HOME = _entry("bind", "/repo/data/home", "files/paths/data/home", "data/home  (excluded: data/home/db)", exclude=["db"])
LEFT = {"volumes/rec_vol.in-place": VOL, "binds/data__rec__files.in-place": REC,
        "binds/data__home.in-place": HOME,
        "volumes/asr_cache.CACHE": {"kind": "skipped", "bytes": 0, "sha256": "", "note": "a cache"},
        "apps/db/db.dump": {"kind": "app-backup", "bytes": 5000, "sha256": "x", "note": "db"}}
SUMMARY = json.dumps({"message_type": "summary", "snapshot_id": "ef" * 32, "total_files_processed": 35062,
                      "total_bytes_processed": 15 * 10 ** 9, "data_added": 4096})


class InPlace(unittest.TestCase):
    """vps1's night (2026-11-28): the whole office staged as tarballs on its own disk, ~15 GB against 9.7 GB free, and
    a gzip stream that restic uploads whole every night. Now the export stages the dumps, records every volume and
    folder in place, and the helper mounts each read-only at a fixed place. With fakes: no docker."""

    def setUp(self):
        VAULT.instances.clear()
        VAULT.posts = 0
        VAULT.fail = 0

    def test_the_nightly_export_asks_the_archiver_for_files_in_place(self):
        repo = SHARED / "fake-repo-argv"
        (repo / "scripts").mkdir(parents=True, exist_ok=True)
        (repo / "scripts" / "deployment-archive.py").write_text(
            "import json, sys\nout = sys.argv[sys.argv.index('--out') + 1]\n"
            "open(out + '/argv.json', 'w').write(json.dumps(sys.argv[1:]))\n")
        staging = pathlib.Path(tempfile.mkdtemp(prefix="argv-", dir=SHARED))
        BR.archiver_export(repo)(staging, lambda s: None)
        self.assertEqual(json.loads((staging / "argv.json").read_text())[:4],
                         ["export", "--mode", "full", "--files-in-place"])

    def test_an_in_place_volume_and_folder_are_mounted_read_only_and_not_staged(self):
        staging = pathlib.Path(tempfile.mkdtemp(prefix="in-place-", dir=SHARED))
        in_place_manifest(staging, LEFT)
        mounts, excludes = BR.in_place(staging)
        self.assertEqual(mounts, [
            "--mount", "type=bind,source=/repo/data/home,target=/backup/files/paths/data/home,readonly",
            "--mount", "type=bind,source=/repo/data/rec/files,target=/backup/files/paths/data/rec/files,"
                       "readonly",
            "-v", "exampleu_rec_vol:/backup/files/volumes/rec_vol:ro"])
        self.assertEqual(excludes, ["--exclude=/backup/files/paths/data/home/db"])
        argv = BR.helper_argv("n", staging, OFFICE, "r1", "3/7", "none", mounts)
        self.assertIn(f"{staging}:/backup/office:ro", argv)
        self.assertEqual(argv[argv.index(f"{staging}:/backup/office:ro") + 1:argv.index("--entrypoint")], mounts)
        self.assertEqual(argv[-3:], ["none", BR.keep_flags(), str(BR.LIMIT_UPLOAD_KIB)],
                         "the helper's $4 and $5 are where they were, and the cap is $6")
        self.assertFalse(any("asr" in a or "db.dump" in a for a in argv), "a cache or a dump was mounted")
        # nothing in place (an older archiver, a fake export): no mount, and /backup/files is still backed up, empty
        bare = pathlib.Path(tempfile.mkdtemp(prefix="in-place-none-", dir=SHARED))
        (bare / "manifest.json").write_text(json.dumps({"artifacts": ["a"]}))
        self.assertEqual(BR.in_place(bare), ([], []))
        self.assertEqual(BR.in_place(bare / "nowhere"), ([], []))
        argv = BR.helper_argv("n", bare, OFFICE, "r1", "3/7")
        self.assertEqual(argv[argv.index(f"{bare}:/backup/office:ro") + 1], "--entrypoint")

    def test_an_entry_it_cannot_mount_as_it_says_stops_the_run(self):
        bad = [("volumes/rec_vol.in-place", dict(VOL, place="files/volumes/other")),
               ("volumes/rec_vol.in-place", dict(VOL, source="exampleu_x:/etc")),
               ("volumes/../x.in-place", dict(VOL, place="files/volumes/../x")),
               ("binds/data__rec__files.in-place", dict(REC, source="/elsewhere/recordings2")),
               ("binds/data__rec__files.in-place", dict(REC, source="/repo/data/rec/files,readonly=false")),
               ("binds/data__..__etc.in-place", dict(REC, note="data/../etc", place="files/paths/data/../etc")),
               ("binds/x.in-place", REC),
               ("binds/data__home.in-place", dict(HOME, exclude=["*"])),
               ("binds/data__home.in-place", dict(HOME, exclude=["../../etc"])),
               ("sql/db.dump.in-place", dict(VOL, of="sql"))]
        for rel, e in bad:
            staging = pathlib.Path(tempfile.mkdtemp(prefix="in-place-bad-", dir=SHARED))
            in_place_manifest(staging, {rel: e})
            with self.assertRaises(BR.Failed, msg=f"{rel} {e}") as c:
                BR.in_place(staging)
            self.assertIn("nothing was sent", str(c.exception))
        torn = pathlib.Path(tempfile.mkdtemp(prefix="in-place-torn-", dir=SHARED))
        (torn / "manifest.json").write_text("{torn")
        with self.assertRaises(BR.Failed):
            BR.in_place(torn)

    def test_a_run_mounts_what_is_in_place_and_keeps_what_it_staged(self):
        def export(staging, log):
            in_place_manifest(staging, LEFT)
            (staging / "apps" / "db").mkdir(parents=True)
            (staging / "apps" / "db" / "db.dump").write_bytes(b"d" * 5000)
        seen = []
        real_run = BR.subprocess.run

        def helper(argv, *a, **kw):
            if argv[:2] == ["docker", "run"]:
                seen.append((list(argv), kw.get("input") or ""))
                return subprocess.CompletedProcess(argv, 0, stdout=SUMMARY + "\n", stderr="")
            return real_run(argv, *a, **kw)
        state, lines = SHARED / "state-in-place", []
        with mock.patch.object(BR.subprocess, "run", helper):
            r = BR.run("herd-run", OFFICE, SHARED, state, export, lines.append)
        argv, stdin = seen[0]
        self.assertIn("exampleu_rec_vol:/backup/files/volumes/rec_vol:ro", argv)
        self.assertIn("type=bind,source=/repo/data/home,target=/backup/files/paths/data/home,readonly", argv)
        self.assertEqual(stdin.split("\n")[2], "--exclude=/backup/files/paths/data/home/db", "stdin's line 3")
        manifest = len(json.dumps({"files_in_place": True, "artifacts": LEFT}))
        self.assertEqual(r["staged"], 5000 + manifest)
        self.assertEqual(r["bytes"], 15 * 10 ** 9, "restic's own count, files read in place included")
        self.assertTrue(any("3 store(s) read in place" in s for s in lines), lines)
        # the next night asks room for what was staged, never for restic's 15 GB: on vps1's 9.7 GB it starts
        with mock.patch.object(BR.shutil, "disk_usage", _disk(lambda: int(9.7 * GB))), \
                mock.patch.object(BR, "estimate", lambda log: self.fail("a run with a last one was estimated")):
            with self.assertRaises(BR.Failed) as c:
                BR.run("herd-run", OFFICE, SHARED, state,
                       lambda staging, log: (_ for _ in ()).throw(BR.Failed("stopped here by the test")), lambda s: None)
        self.assertIn("stopped here by the test", str(c.exception))

    def test_a_manifest_it_cannot_mount_sends_nothing(self):
        def export(staging, log):
            in_place_manifest(staging, {"volumes/rec_vol.in-place": dict(VOL, place="files/volumes/../../x")})
        opened, made = [], []
        real_open = RS.RUNS.open
        with mock.patch.object(RS.RUNS, "open", lambda *a, **k: opened.append(a) or real_open(*a, **k)), \
                mock.patch.object(BR.subprocess, "run", lambda argv, *a, **k: made.append(argv)):
            with self.assertRaises(BR.Failed) as c:
                BR.run("herd-run", OFFICE, SHARED, SHARED / "state-bad-in-place", export, lambda s: None)
        self.assertIn("nothing was sent", str(c.exception))
        self.assertEqual((opened, [a for a in made if a[:2] == ["docker", "run"]]), ([], []))
        self.assertEqual(list((SHARED / ".restic-staging").iterdir()), [], "staging left behind")

    def test_a_run_caps_its_upload_at_its_targets_limit_or_the_default(self):
        saved = (T.WORK / "targets.json").read_text()
        tgt = json.loads(saved)
        tgt["targets"]["herd-capped"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/capped",
                                             limit_upload_kib=512)
        (T.WORK / "targets.json").write_text(json.dumps(tgt, ensure_ascii=False))
        seen = []
        real_run = BR.subprocess.run

        def helper(argv, *a, **kw):
            if argv[:2] == ["docker", "run"]:
                seen.append(list(argv))
                return subprocess.CompletedProcess(argv, 0, stdout=SUMMARY + "\n", stderr="")
            return real_run(argv, *a, **kw)
        try:
            for target, want in (("herd-capped", "512"), ("herd-run", str(BR.LIMIT_UPLOAD_KIB))):
                lines: list[str] = []
                with mock.patch.object(BR.subprocess, "run", helper):
                    BR.run(target, OFFICE, SHARED, SHARED / f"state-cap-{target}", fake_export({"a": b"x"}), lines.append)
                self.assertEqual(seen[-1][-1], want, f"{target}: the helper's $6")
                self.assertTrue(any(f"upload capped at {want} KiB/s" in s for s in lines), lines)
        finally:
            (T.WORK / "targets.json").write_text(saved)

    def test_a_run_gives_its_helper_a_quarter_of_the_hosts_cores_or_its_targets_own_share(self):
        # 2026-11-28: restic ran at --cpus 1 on vps1's 2 cores, and its backup took vps1's public door down
        saved = (T.WORK / "targets.json").read_text()
        tgt = json.loads(saved)
        tgt["targets"]["herd-cpus"] = dict(tgt["targets"]["herd-exampleu"], folder="/גיבויים/cpus", cpus=2.5)
        (T.WORK / "targets.json").write_text(json.dumps(tgt, ensure_ascii=False))
        real_run = BR.subprocess.run
        cases = [("herd-run", "2", "0.5", 1, "a quarter of the host's 2 cores, 0.25 to 1"),
                 ("herd-run", "6", "1", 1, "a quarter of the host's 6 cores, 0.25 to 1"),
                 ("herd-run", "16", "1", 1, "a quarter of the host's 16 cores, 0.25 to 1"),
                 ("herd-run", None, "0.25", 1, "the least: the engine did not say how many cores the host has"),
                 ("herd-cpus", "16", "2.5", 3, "the target's own"),
                 ("herd-cpus", "2", "2", 2, "the target says 2.5, the host has 2 cores")]
        try:
            for target, ncpu, want, procs, why in cases:
                seen, lines = [], []

                def helper(argv, *a, ncpu=ncpu, seen=seen, **kw):
                    if argv[:2] == ["docker", "info"]:
                        return subprocess.CompletedProcess(argv, 0 if ncpu else 1, stdout=f"{ncpu or ''}\n", stderr="")
                    if argv[:2] == ["docker", "run"]:
                        seen.append(list(argv))
                        return subprocess.CompletedProcess(argv, 0, stdout=SUMMARY + "\n", stderr="")
                    return real_run(argv, *a, **kw)
                state = pathlib.Path(tempfile.mkdtemp(prefix="state-cpu-", dir=SHARED))
                with mock.patch.object(BR.subprocess, "run", helper):
                    BR.run(target, OFFICE, SHARED, state, fake_export({"a": b"x"}), lines.append)
                (argv,) = seen
                self.assertEqual(argv[argv.index("--cpus") + 1], want, f"{target} on {ncpu} cores")
                self.assertEqual(argv[argv.index("-e") + 1], f"GOMAXPROCS={procs}", f"{target} on {ncpu} cores")
                self.assertTrue(any(f"restic on {want} CPU — {why}; GOMAXPROCS {procs}," in s for s in lines), lines)
        finally:
            (T.WORK / "targets.json").write_text(saved)

    def test_the_helper_backs_up_the_archive_and_the_files_with_their_excludes(self):
        # the HELPER script itself, under sh, its fixed paths moved into a temp directory and restic a recorder
        t = pathlib.Path(tempfile.mkdtemp(prefix="helper-sh-", dir=SHARED))
        (t / "bin").mkdir()
        (t / "bin" / "restic").write_text(
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$RESTIC_LOG\"\n"
            "case \"$*\" in *' backup '*) echo '{\"message_type\":\"summary\",\"snapshot_id\":\"ab\"}' ;; esac\n")
        (t / "bin" / "restic").chmod(0o755)
        script = BR.HELPER.replace("/backup/", f"{t}/backup/").replace("/run/k/", f"{t}/run/k/")
        (t / "run" / "k").mkdir(parents=True)
        (t / "backup" / "office").mkdir(parents=True)
        for excludes, line3 in ((f"--exclude={t}/backup/files/paths/data/home/db", True), ("", True), ("", False)):
            log = t / f"log{len(excludes)}{line3}"
            p = subprocess.run(["sh", "-c", script, "restic-run", OFFICE, "r1", "1/7", "none", BR.keep_flags(), "4096"],
                               input="rest:http://u:p@x/repo/t/\nthe key\n" + (f"{excludes}\n" if line3 else ""),
                               capture_output=True, text=True, timeout=60,
                               env={"PATH": f"{t / 'bin'}:{os.environ.get('PATH', '')}", "RESTIC_LOG": str(log)})
            self.assertEqual(p.returncode, 0, p.stderr)
            backup = [x for x in log.read_text().splitlines() if " backup " in f" {x} "]
            # the cap ($6) on restic's backup line: 2026-11-28, vps1's first copy, uncapped, took its public door down;
            # and one file read at a time, so the read of the stores in place is one stream on the host's disk
            self.assertEqual(backup, [f"-q --cache-dir=/cache backup --limit-upload 4096 --read-concurrency 1 "
                                      f"{t}/backup/office {t}/backup/files "
                                      f"--host {OFFICE} --tag office={OFFICE} --tag run=r1 --json"
                                      + (f" {excludes}" if excludes else "")])
            self.assertTrue((t / "backup" / "files").is_dir(), "the helper did not make /backup/files")
        # a helper given no cap stops before restic is called: never a run at the path's full rate
        log = t / "log-no-cap"
        p = subprocess.run(["sh", "-c", script, "restic-run", OFFICE, "r1", "1/7", "none", BR.keep_flags()],
                           input="rest:http://u:p@x/repo/t/\nthe key\n\n", capture_output=True, text=True, timeout=60,
                           env={"PATH": f"{t / 'bin'}:{os.environ.get('PATH', '')}", "RESTIC_LOG": str(log)})
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(log.exists(), "restic was called with no cap")


@unittest.skipUnless(RESTIC, "needs restic")
class InPlaceRoundTrip(unittest.TestCase):
    """A snapshot made this way restores: the REAL archiver's in-place export of a temp checkout, the HELPER script
    under sh with a real restic into a local repository (its mounts laid out as the helper's would be: each folder
    whole, so the exclude is restic's), `restic restore`, and the REAL `deployment-archive.py import` of what came
    back (docker faked as in scripts/test_deployment_archive_in_place.py), its facts compared."""

    def test_a_snapshot_made_in_place_restores_through_the_archiver(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "ip_test", HERE.parent.parent / "scripts" / "test_deployment_archive_in_place.py")
        IP = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(IP)
        repo = IP.checkout("round-trip-")
        staging = pathlib.Path(tempfile.mkdtemp(prefix="round-trip-staging-", dir=SHARED))
        rc, man, *_ = IP.export(IP.load(), repo, staging, files_in_place=True)
        self.assertEqual(rc, 0)
        os.environ.pop("ARCHIVE_FILES_IN_PLACE", None)
        mounts, excludes = BR.in_place(staging)
        t = pathlib.Path(tempfile.mkdtemp(prefix="round-trip-", dir=SHARED))
        shutil.copytree(staging, t / "backup" / "office")
        volumes = {"rec_vol": {"a.txt": b"volume a", "sub/b.bin": os.urandom(3000)}, "asr_keep": {"k": b"keep"},
                   "old_vol": {"o": b"old"}}
        for i in range(0, len(mounts), 2):          # what docker would mount: a volume's tree, a folder whole
            flag, value = mounts[i], mounts[i + 1]
            if flag == "-v":
                name, place = value.split(":")[0], value.split(":")[1]
                for rel, body in volumes[name[len("acme_"):]].items():
                    (t / place.lstrip("/") / rel).parent.mkdir(parents=True, exist_ok=True)
                    (t / place.lstrip("/") / rel).write_bytes(body)
            else:
                opts = dict(x.split("=", 1) for x in value.split(",") if "=" in x)
                shutil.copytree(opts["source"], t / opts["target"].lstrip("/"))
        self.assertTrue((t / "backup/files/paths/data/home/db/PG_VERSION").is_file(), "the folder is mounted whole")
        pw = t / "pw"
        pw.write_text("k")
        env = {"PATH": f"{pathlib.Path(RESTIC).parent}:{os.environ.get('PATH', '')}", "RESTIC_PASSWORD_FILE": str(pw)}
        subprocess.run([RESTIC, "--no-cache", "-r", str(t / "repo"), "init"], env=env, capture_output=True, check=True,
                       timeout=120)
        script = BR.HELPER.replace("/backup/", f"{t}/backup/").replace("/run/k/", f"{t}/run/k/") \
                          .replace("--cache-dir=/cache", f"--cache-dir={t}/cache")
        (t / "run" / "k").mkdir(parents=True)
        p = subprocess.run(["sh", "-c", script, "restic-run", OFFICE, "r1", "1/7", "none", BR.keep_flags(),
                            str(BR.LIMIT_UPLOAD_KIB)],
                           input=f"{t / 'repo'}\nk\n" + " ".join(x.replace("=/backup/", f"={t}/backup/")
                                                                for x in excludes) + "\n",
                           capture_output=True, text=True, timeout=600, env={"PATH": env["PATH"]})
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn({"step": "check", "ok": True, "subset": "1/7"}, BR._parse(p.stdout)["steps"])
        out = t / "restored"
        subprocess.run([RESTIC, "--no-cache", "-r", str(t / "repo"), "restore", "latest", "--target", str(out)],
                       env=env, capture_output=True, check=True, timeout=300)
        office = out / str(t).lstrip("/") / "backup" / "office"
        self.assertFalse((office.parent / "files/paths/data/home/db").exists(), "restic did not exclude the dump's store")
        rc, said, calls, vroot, target, hooks = IP.import_into(IP.load(), office, man["facts"])
        self.assertEqual(rc, 0, said[-8:])
        for vol, tree in volumes.items():
            self.assertEqual(IP.tree(vroot / f"here_{vol}"), tree, vol)
        self.assertEqual(IP.tree(target / "data/rec/files"), IP.tree(repo / "data/rec/files"))
        self.assertEqual(IP.tree(target / "data/home"), {"config": b"cfg"})
        self.assertIn(("db", str(office / "apps" / "db")), hooks)
        self.assertTrue(any("every recorded fact matches" in s for s in said), said[-4:])


@unittest.skipUnless(RESTIC, "needs restic")
class RealResticReadsOneFileAtATime(unittest.TestCase):
    """The HELPER under sh with the REAL restic behind a shim that writes each call down, into a local repository it
    makes: its backup carries --read-concurrency 1 and restic takes it — a flag restic does not know fails the
    backup, so a snapshot made is the flag taken (2026-11-28, vps1)."""

    def test_real_restic_takes_the_helpers_backup_line(self):
        t = pathlib.Path(tempfile.mkdtemp(prefix="read-one-", dir=SHARED))
        (t / "bin").mkdir()
        calls = t / "calls"
        (t / "bin" / "restic").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\nexec "{RESTIC}" "$@"\n')
        (t / "bin" / "restic").chmod(0o755)
        (t / "backup" / "office").mkdir(parents=True)
        for i in range(3):
            (t / "backup" / "office" / f"f{i}").write_bytes(os.urandom(4096))
        (t / "run" / "k").mkdir(parents=True)
        script = BR.HELPER.replace("/backup/", f"{t}/backup/").replace("/run/k/", f"{t}/run/k/") \
                          .replace("--cache-dir=/cache", f"--cache-dir={t}/cache")
        p = subprocess.run(["sh", "-c", script, "restic-run", OFFICE, "r1", "1/7", "none", BR.keep_flags(),
                            str(BR.LIMIT_UPLOAD_KIB)], input=f"{t / 'repo'}\nk\n\n", capture_output=True, text=True,
                           timeout=600, env={"PATH": f"{t / 'bin'}:{os.environ.get('PATH', '')}"})
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        res = BR._parse(p.stdout)
        self.assertTrue(res.get("snapshot"), p.stdout[-400:])
        self.assertEqual((res.get("files"), [s["step"] for s in res["steps"]]), (3, ["init", "unlock", "check"]))
        backup = [x for x in calls.read_text().splitlines() if " backup " in f" {x} "]
        self.assertEqual(len(backup), 1, backup)
        self.assertIn(" --read-concurrency 1 ", f" {backup[0]} ")
        # what restic does with a flag it does not know: refuses the backup (so the snapshot above is the flag taken)
        (t / "pw").write_text("k")
        bad = subprocess.run([RESTIC, "--no-cache", "-r", str(t / "repo"), "backup", "--read-concurrency-of-none", "1",
                              str(t / "backup" / "office")], capture_output=True, text=True, timeout=120,
                             env={"PATH": os.environ.get("PATH", ""), "RESTIC_PASSWORD_FILE": str(t / "pw")})
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("unknown flag", bad.stderr)


# ── with docker: the real helper ────────────────────────────────────────────────────────────────
@unittest.skipUnless(DOCKER and RESTIC, "needs docker on a shared network (TEST_SELF_HOST, TEST_NETWORK) and restic")
class RealHelper(unittest.TestCase):
    def setUp(self):
        VAULT.fail = 0

    def test_runs_keys_restic_and_secrets(self):
        VAULT.instances.clear()
        VAULT.posts = 0
        rec = Recorder()
        BR.subprocess.run, real = rec, BR.subprocess.run
        logs: list[str] = []
        files = {"apps/plane/plane.dump": os.urandom(2 * 1024 * 1024), "volumes/notes.txt": "פגישה\n".encode() * 999}
        try:
            r1 = BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export(files), logs.append, weekday=2)
            files["volumes/notes.txt"] = b"changed\n"
            r2 = BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export(files), logs.append, weekday=3)
        finally:
            BR.subprocess.run = real

        key = VAULT.instances[f"backup_key-{OFFICE}"]["secret"]["key"]
        self.assertEqual(VAULT.posts, 1, "the key is made once")
        self.assertEqual(r1["key_fingerprint"], r2["key_fingerprint"])
        self.assertNotEqual(r1["snapshot"], r2["snapshot"])
        self.assertLess(r2["added"], 1024 * 1024, "the second run sent the unchanged dump again")
        self.assertEqual((r1["check"], r2["check"]), ("2/7 ok", "3/7 ok"))
        self.assertEqual(BR.last(SHARED / "state", "herd-run")["snapshot"], r2["snapshot"])

        snaps = _local_snapshots("/גיבויים/run", key)
        self.assertEqual(len(snaps), 2)
        self.assertEqual({s["hostname"] for s in snaps}, {OFFICE})
        self.assertTrue(all(f"office={OFFICE}" in s["tags"] for s in snaps))
        # both, every night: the staged archive and the stores read in place (C14) — one group for forget
        self.assertEqual({tuple(s["paths"]) for s in snaps}, {("/backup/files", "/backup/office")})

        # the secrets: on stdin only — never on an argv, in the log, or in what is kept
        helpers = [(a, i) for a, i in rec.calls if a[:2] == ["docker", "run"]]
        self.assertEqual(len(helpers), 2)
        for argv, stdin in helpers:
            self.assertNotIn(key, " ".join(argv))
            self.assertIn(key, stdin)
            address = urllib.parse.urlsplit(stdin.splitlines()[0][len("rest:"):])
            token = address.password
            self.assertTrue(token and len(token) >= 40 and address.username.startswith("run-"), address.username)
            self.assertNotIn(token, " ".join(argv))
            for text in logs + [json.dumps(r1), json.dumps(r2)]:
                self.assertNotIn(token, text)
                self.assertNotIn(key, text)
        self.assertEqual(RS.RUNS._runs, {}, "a run's token outlived the run")
        self.assertEqual(list((SHARED / ".restic-staging").iterdir()), [])

        # the key is gone from the vault, the repository is there: the next run stops, sends nothing
        del VAULT.instances[f"backup_key-{OFFICE}"]
        with self.assertRaises(BR.Failed) as c:
            BR.run("herd-run", OFFICE, SHARED, SHARED / "state", fake_export(files), logs.append)
        self.assertIn("No new key", str(c.exception))
        self.assertEqual(VAULT.posts, 1)
        self.assertEqual(len(_local_snapshots("/גיבויים/run", key)), 2)

    def test_a_key_the_repository_does_not_open_is_never_answered_with_a_new_repository(self):
        VAULT.instances.clear()
        office = "wrongkey"
        BR.run("herd-wrongkey", office, SHARED, SHARED / "state", fake_export({"a": b"first"}), lambda s: None)
        first = VAULT.instances[f"backup_key-{office}"]["secret"]["key"]
        VAULT.instances[f"backup_key-{office}"]["secret"]["key"] = "not the key that made it"
        logs: list[str] = []
        with self.assertRaises(BR.Failed):
            BR.run("herd-wrongkey", office, SHARED, SHARED / "state", fake_export({"a": b"second"}), logs.append)
        self.assertEqual(len(_local_snapshots("/גיבויים/wrongkey", first)), 1, "the repository was touched")
        self.assertIn("  open: FAILED", logs, "stopped by the helper's own gate (restic exit 12), not later")
        self.assertNotIn("  init: ok", logs)
        self.assertEqual(RS.RUNS._runs, {})

    def test_a_new_repositorys_key_must_still_be_the_vaults_when_the_run_ends(self):
        VAULT.instances.clear()
        VAULT.gets.clear()
        office = "swapped"
        # read 1: none (404) · make it · read 2: the key that makes the repository · read 3, at the end: another
        VAULT.swap = (f"backup_key-{office}", 3, "a key the vault was rewritten with")
        try:
            with self.assertRaises(BR.Failed) as c:
                BR.run("herd-swapped", office, SHARED, SHARED / "state", fake_export({"a": b"x"}), lambda s: None)
        finally:
            VAULT.swap = None
        self.assertIn("no longer the key", str(c.exception))
        self.assertIsNone(BR.last(SHARED / "state", "herd-swapped"), "a run that cannot be opened was kept as good")

    def test_the_helper_clears_stale_locks_before_it_backs_up(self):
        VAULT.instances.clear()
        logs: list[str] = []
        BR.run("herd-unlock", "unlocks", SHARED, SHARED / "state-unlock", fake_export({"a": b"y"}), logs.append)
        self.assertIn("  unlock: ok", logs)


class TheApi(unittest.TestCase):
    """POST /api/backup runs a job; a refused run is `skipped`, never `done`."""

    def _job(self, target):
        req = urllib.request.Request(T.BASE + f"/api/backup?target={target}", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            job = json.loads(r.read())["job"]
        for _ in range(600):
            with urllib.request.urlopen(T.BASE + f"/api/jobs/{job}", timeout=30) as r:
                js = json.loads(r.read())
            if js.get("state") not in ("starting", "running"):
                return js
            time.sleep(0.2)
        self.fail("the job never finished")

    def test_an_undeclared_target_is_skipped_with_its_reason(self):
        js = self._job("nobody")
        self.assertEqual(js["state"], "skipped")
        self.assertTrue(any("no backup target" in line for line in js["log"]))

    def test_no_backup_starts_while_a_restore_or_an_export_runs(self):
        for kind in ("import", "export"):
            T.APP.JOBS["busy-" + kind] = {"id": "busy-" + kind, "kind": kind, "state": "running", "log": []}
            try:
                req = urllib.request.Request(T.BASE + "/api/backup?target=herd-run", data=b"", method="POST")
                with self.assertRaises(urllib.error.HTTPError) as c:
                    urllib.request.urlopen(req, timeout=30)
                self.assertEqual(c.exception.code, 409)
            finally:
                del T.APP.JOBS["busy-" + kind]

    def test_no_recorded_backup_is_a_404(self):
        try:
            urllib.request.urlopen(T.BASE + "/api/backup/last?target=nobody", timeout=30)
            self.fail("answered")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
