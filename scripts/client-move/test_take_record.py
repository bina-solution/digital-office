#!/usr/bin/env python3
"""take_record's tests, on recorded probe answers written by hand (DGO-2344).

No office is asked. Every fixture below is the text the probe prints, with made-up names: an office «acme» at
/srv/acme-office, containers *-acme. The probe's own bash runs only to check its syntax and its framing (`p`), on
functions defined here, never on a real section.

    python3 scripts/client-move/test_take_record.py
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import take_record as T  # noqa: E402

NOW = 1795800000                                   # the probe's clock in every fixture (2026-11-27T…Z)
COMMIT = "0123456789abcdef0123456789abcdef01234567"

FIXTURE = {
    "clock": ([str(NOW)], [], 0),
    "dirs": (["      2 ", "     14 /srv/acme-office"], [], 0),
    "checkout": (["path /srv/acme-office", f"commit {COMMIT}", "branch main", "describe v0.3.2-4-g0123456",
                  "date 2026-11-20T09:14:30+00:00"], [], 0),
    "local": ([" M apps/widgets/app.py", "M  bbox", "R  docs/old.md -> docs/new.md", 'A  "caf\\303\\251 menu.txt"',
               "?? apps/acme-only/", "?? notes.txt"], [], 0),
    "excluded": (["exclude .claude/local/", "skip-worktree platform.state.yaml"], [], 0),
    "containers": (["web-acme\tacme/web:1.2\tUp 3 hours (healthy)\tacme",
                    "db-acme\tpostgres:16\tUp 3 hours (healthy)\tacme",
                    "worker-acme\tacme/worker:1.2\tUp 2 minutes (health: starting)\tacme",
                    "mail-acme\tacme/mail:1.2\tUp 5 days (unhealthy)\tacme",
                    "cron-acme\tacme/cron:1.2\tUp 1 hour\tacme",
                    "old-acme\tacme/old:0.9\tExited (137) 8 days ago\tacme",
                    "loop-acme\tacme/loop:1.2\tRestarting (1) 5 seconds ago\tacme",
                    "helper\tbusybox\tCreated\t"], [], 0),
    "follow": (["\x1b[1m[bbox]\x1b[0m [follow] declared: DGO_FOLLOW=main  DGO_BRANCH=main  gates: gates-hosted.yml",
                "[follow] HEAD 0123456 on main — 0 commit(s) of origin/main not in it (as of the last fetch)",
                "", "[follow] last cycle: 2026-11-28 12:26:47 UTC current — nothing new"], [], 0),
    "room": (["Filesystem     1-blocks        Used   Available Capacity Mounted on",
              "/dev/sda1   105089261568 63053557760 42035703808      61% /"], [], 0),
    "backups": (["entry\t1795700000.25\td\tacme-20261126-031500", "entry\t1795786400.5\td\tacme-20261127-031500",
                 "entry\t1795613600.0\tf\tacme-20261125-031500.tar", "size\t5368709120\tacme-20261127-031500"], [], 0),
    "data_management": (["container\tdata-management-acme", "state\t/state\tyes", "target\toffsite-a",
                         "target\toffsite-b", "last\toffsite-a\t2026-11-27T03:40:00+00:00"], [], 0),
}
ORDER = ("clock", "dirs", "checkout", "local", "excluded", "containers", "follow", "room", "backups",
         "data_management")


def answer(fixture=None, drop=(), cut_after=None, done=True) -> str:
    """The probe's framed answer for `fixture`, as `p` prints it: sections in ORDER, `drop` left out, the answer cut
    inside the section `cut_after` (its «@@rc» never came)."""
    fx, out = dict(FIXTURE, **(fixture or {})), []
    for name in ORDER:
        if name in drop:
            continue
        lines, err, rc = fx[name]
        out.append(f"@@begin {name}")
        out += lines
        out.append("")
        if name == cut_after:
            return "\n".join(out[:-1]) + "\n"
        out += [f"@@err {e}" for e in err]
        out.append(f"@@rc {rc}")
    if done:
        out.append("@@done")
    return "\n".join(out) + "\n"


def runner(rc=0, stdout=None, stderr=""):
    seen = {}

    def run(argv, timeout):
        seen["argv"], seen["timeout"] = argv, timeout
        return rc, answer() if stdout is None else stdout, stderr
    run.seen = seen
    return run


class Sections(unittest.TestCase):
    def test_frames(self):
        s = T.sections("noise before\n@@begin a\nx\ny\n\n@@err bad thing\n@@err\n@@rc 3\n@@begin b\n\n@@rc 0\n")
        self.assertEqual(s["a"], {"out": ["x", "y"], "err": ["bad thing", ""], "rc": 3})
        self.assertEqual(s["b"], {"out": [], "err": [], "rc": 0})

    def test_output_without_a_last_newline(self):
        # a section whose stdout did not end its line: `p`'s newline ends it, and nothing is dropped
        self.assertEqual(T.sections("@@begin a\nlast\n@@rc 0\n")["a"]["out"], ["last"])

    def test_cut_answer(self):
        s = T.sections("@@begin a\nx\n")
        self.assertIsNone(s["a"]["rc"])


class Parsers(unittest.TestCase):
    def test_checkout(self):
        got = T.parse_checkout(FIXTURE["checkout"][0])
        self.assertEqual(got, {"path": "/srv/acme-office", "commit": COMMIT, "branch": "main",
                               "describe": "v0.3.2-4-g0123456", "date": "2026-11-20T09:14:30+00:00"})
        with self.assertRaises(ValueError):
            T.parse_checkout(["path /srv/acme-office", "commit ", "branch main"])

    def test_dirs(self):
        self.assertEqual(T.parse_dirs(FIXTURE["dirs"][0]), {"(no compose project)": 2, "/srv/acme-office": 14})

    def test_local(self):
        got = T.parse_local(FIXTURE["local"][0])
        self.assertEqual(got["modified"], [
            {"path": "apps/widgets/app.py", "xy": " M"}, {"path": "bbox", "xy": "M "},
            {"path": "docs/new.md", "xy": "R ", "from": "docs/old.md"}, {"path": "café menu.txt", "xy": "A "}])
        self.assertEqual(got["untracked"], ["apps/acme-only/", "notes.txt"])
        self.assertEqual(got["counts"], {"modified": 4, "untracked": 2})
        self.assertEqual(T.parse_local([])["counts"], {"modified": 0, "untracked": 0})

    def test_unquote(self):
        self.assertEqual(T.unquote('"a\\"b\\\\c\\td"'), 'a"b\\c\td')
        self.assertEqual(T.unquote('"\\327\\251"'), "ש")
        self.assertEqual(T.unquote("plain name"), "plain name")

    def test_excluded(self):
        got = T.parse_excluded(FIXTURE["excluded"][0])
        self.assertEqual(got, {"exclude": [".claude/local/"], "skip_worktree": ["platform.state.yaml"],
                               "assume_unchanged": [],
                               "counts": {"exclude": 1, "skip_worktree": 1, "assume_unchanged": 0}})

    def test_container_state(self):
        cases = {"Up 3 hours (healthy)": ("running", "healthy"),
                 "Up 2 minutes (health: starting)": ("running", "starting"),
                 "Up 5 days (unhealthy)": ("running", "unhealthy"),
                 "Up 1 hour": ("running", "none"),
                 "Up 3 hours (Paused)": ("paused", "none"),
                 "Exited (137) 8 days ago": ("exited (137)", "none"),
                 "Exited (0) About a minute ago": ("exited (0)", "none"),
                 "Restarting (1) 5 seconds ago": ("restarting", "none"),
                 "Created": ("created", "none"),
                 "Dead": ("dead", "none")}
        for status, want in cases.items():
            self.assertEqual(T.container_state(status), want, status)

    def test_containers(self):
        got = T.parse_containers(FIXTURE["containers"][0])
        self.assertEqual([r["name"] for r in got["list"]], sorted(r.split("\t")[0] for r in FIXTURE["containers"][0]))
        self.assertEqual(got["counts"], {"total": 8, "running": 5, "healthy": 2, "unhealthy": 1, "starting": 1,
                                         "no_check": 1, "restarting": 1, "exited": 1})
        web = next(r for r in got["list"] if r["name"] == "web-acme")
        self.assertEqual(web, {"name": "web-acme", "image": "acme/web:1.2", "state": "running", "health": "healthy",
                               "project": "acme"})
        self.assertEqual(next(r for r in got["list"] if r["name"] == "helper")["project"], "")

    def test_follow(self):
        got = T.parse_follow(FIXTURE["follow"][0])
        self.assertEqual(got["lines"][0], "[bbox] [follow] declared: DGO_FOLLOW=main  DGO_BRANCH=main  gates: "
                                          "gates-hosted.yml")
        self.assertEqual(len(got["lines"]), 3)                 # the empty line is dropped
        with self.assertRaises(ValueError):
            T.parse_follow([""])

    def test_room(self):
        self.assertEqual(T.parse_room(FIXTURE["room"][0]), {"mount": "/", "size": 105089261568, "used": 63053557760,
                                                            "avail": 42035703808, "use_pct": 61})
        with self.assertRaises(ValueError):
            T.parse_room(["Filesystem 1-blocks Used Available Capacity Mounted on"])

    def test_backups(self):
        got = T.parse_backups(FIXTURE["backups"][0], float(NOW))
        self.assertEqual(got["count"], 3)
        self.assertEqual(got["newest"], {"name": "acme-20261127-031500", "kind": "dir", "mtime": "2026-11-27T13:33:20Z",
                                         "age_s": 13599, "bytes": 5368709120})     # whole seconds, from .5
        self.assertEqual(T.parse_backups(["absent"], NOW),
                         {"dir": T.BACKUP_DIR, "present": False, "count": 0, "newest": None})
        self.assertEqual(T.parse_backups([], NOW)["newest"], None)
        with self.assertRaises(ValueError):
            T.parse_backups(["acme-20261127-031500"], NOW)

    def test_data_management(self):
        got = T.parse_dm(FIXTURE["data_management"][0])
        self.assertEqual(got, {"running": True, "container": "data-management-acme", "state_dir": "/state",
                               "targets_file": True, "targets": ["offsite-a", "offsite-b"],
                               "last": {"offsite-a": "2026-11-27T03:40:00+00:00"}})
        self.assertEqual(T.parse_dm(["absent"]), {"running": False})
        none = T.parse_dm(["container\tdm-x", "state\t/state\tno", "targets\tnone"])
        self.assertEqual((none["state_dir"], none["targets_file"], none["targets"]), ("/state (absent)", False, []))
        self.assertIn("data-management: no targets file, 0 with a last backup",
                      T.headline(T.build("acme", "d", 0, answer({"data_management": (
                          ["container\tdm-x", "state\t/state\tyes", "targets\tnone"], [], 0)}), "")))


class Record(unittest.TestCase):
    def test_shape(self):
        run = runner()
        rec, code = T.record("acme", via="macbook", runner=run)
        self.assertEqual(code, 0)
        self.assertEqual(T.failed(rec), [])
        self.assertEqual(set(rec), {"tool", "office", "at", "door", *T.FIELDS})
        self.assertEqual(rec["tool"], T.TOOL)
        self.assertEqual(rec["at"], "2026-11-27T17:20:00Z")
        self.assertEqual(rec["door"], {"how": "bbox via macbook via acme computers exec computer_local-local",
                                       "exit": 0, "complete": True})
        self.assertEqual(rec["checkout"]["commit"], COMMIT)
        self.assertEqual(rec["checkout"]["dirs"], {"(no compose project)": 2, "/srv/acme-office": 14})
        self.assertEqual(rec["local"]["counts"], {"modified": 4, "untracked": 2})
        self.assertEqual(rec["containers"]["counts"]["healthy"], 2)
        self.assertEqual(rec["backups"]["newest"]["age_s"], 13599)
        self.assertEqual(rec["data_management"]["targets"], ["offsite-a", "offsite-b"])
        json.dumps(rec, ensure_ascii=False)                    # a record is plain JSON
        line = T.headline(rec)
        for part in ("acme", COMMIT[:9], "4 modified, 2 untracked", "8 containers", "2 healthy", "1 unhealthy",
                     "42.0 GB free on / (61% used)", "3 archives, newest 2026-11-27T13:33:20Z (3.8 h old",
                     "data-management: 2 targets, 1 with a last backup"):
            self.assertIn(part, line)
        self.assertNotIn("NOT READ", line)

    def test_door_forms(self):
        hp = T.door_argv("exampleu", None, None, 120)
        self.assertEqual(hp[1:7], [os.path.join(T.REPO, "bbox"), "computers", "exec", "computer_local-local.exampleu",
                                   "--timeout", "120"])
        mac = T.door_argv("examplex", "macbook", None, 120)
        self.assertEqual(mac[2:15], ["via", "macbook", "--timeout", "210", "via", "examplex", "--timeout", "165",
                                     "computers", "exec", "computer_local-local", "--timeout", "120"])
        for argv in (hp, mac):
            self.assertEqual(argv[-2], "--")
            self.assertEqual(shlex.split(argv[-1]), ["bash", "-c", T.PROBE])      # one argument, as written
        self.assertEqual(T.door_argv("x", None, "computer_ssh-1", 9999)[3:7],
                         ["exec", "computer_ssh-1", "--timeout", "600"])

    def test_a_failing_probe_is_written_down(self):
        out = answer({"local": ([], ["fatal: not a git repository (or any parent): .git"], 128)})
        rec, code = T.record("acme", runner=runner(stdout=out))
        self.assertEqual(code, 1)
        self.assertEqual(T.failed(rec), ["local"])
        self.assertEqual(rec["local"], {"error": "the probe exited 128: fatal: not a git repository (or any parent): "
                                                 ".git"})
        self.assertEqual(rec["checkout"]["commit"], COMMIT)    # the others are read all the same
        self.assertIn("NOT READ: local", T.headline(rec))

    def test_output_that_cannot_be_read(self):
        out = answer({"containers": (["a line with no tabs"], [], 0), "room": (["only a header"], [], 0)})
        rec, code = T.record("acme", runner=runner(stdout=out))
        self.assertEqual(code, 1)
        self.assertEqual(T.failed(rec), ["containers", "room"])
        self.assertIn("could not be read (ValueError: not a container line", rec["containers"]["error"])
        T.headline(rec)                                        # and the headline still prints

    def test_a_cut_answer(self):
        rec, code = T.record("acme", runner=runner(rc=124, stdout=answer(cut_after="follow"),
                                                   stderr="via: the command ran past 240 s on acme"))
        self.assertEqual(code, 1)
        self.assertEqual(rec["follow"], {"error": "not read: the probe did not finish (its answer was cut)"})
        for f in ("room", "backups", "data_management"):
            self.assertEqual(rec[f], {"error": "not read: the answer has no such section (the probe did not run)"})
        self.assertFalse(rec["door"]["complete"])
        self.assertEqual(rec["door"]["error"], "via: the command ran past 240 s on acme")
        self.assertEqual(rec["containers"]["counts"]["total"], 8)

    def test_warnings_are_kept(self):
        out = answer({"follow": (FIXTURE["follow"][0], ["warning: the git app did not answer"], 0)})
        rec, _ = T.record("acme", runner=runner(stdout=out))
        self.assertEqual(rec["follow"]["warnings"], ["warning: the git app did not answer"])

    def test_an_office_that_cannot_be_asked(self):
        rec, code = T.record("acme", via="macbook", runner=runner(
            rc=2, stdout="", stderr="via: macbook could not be asked — HTTP 502\n"))
        self.assertEqual(code, 2)
        self.assertEqual(T.failed(rec), list(T.FIELDS))
        self.assertEqual(rec["door"]["error"], "via: macbook could not be asked — HTTP 502")
        self.assertIn("could not be asked", rec["checkout"]["error"])
        self.assertIn("NOT READ", T.headline(rec))

    def test_cli_record(self):
        orig = T.ask
        T.ask = runner()
        try:
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = T.main(["record", "acme", "--via", "macbook"])
        finally:
            T.ask = orig
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["office"], "acme")
        self.assertIn(COMMIT[:9], err.getvalue())


@unittest.skipUnless(shutil.which("bash"), "no bash on this machine to run the probe's framing")
class Probe(unittest.TestCase):
    """The probe's own bash, run here on functions of this test — never on a real section."""

    def test_syntax(self):
        p = subprocess.run(["bash", "-n"], input=T.PROBE.encode(), capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr.decode())

    def test_framing(self):
        head = T.PROBE[:T.PROBE.index("# the checkout")]
        script = head + ("f_ok() { echo one; printf 'two'; }\n"
                         "f_bad() { echo out; echo 'it broke' >&2; echo 'twice' >&2; return 7; }\n"
                         "f_quiet() { :; }\n"
                         "p ok f_ok; p bad f_bad; p quiet f_quiet; printf '@@done\\n'\n")
        p = subprocess.run(["bash", "-c", script], capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        s = T.sections(p.stdout.decode())
        self.assertEqual(s["ok"], {"out": ["one", "two"], "err": [], "rc": 0})
        self.assertEqual(s["bad"], {"out": ["out"], "err": ["it broke", "twice"], "rc": 7})
        self.assertEqual(s["quiet"], {"out": [], "err": [], "rc": 0})
        self.assertEqual(p.stderr, b"")                        # a section's stderr never leaks past `p`

    def test_reads_only(self):
        # the words that would write on an office are not in the probe (follow.sh's own /tmp copy is its own)
        for word in (" rm ", "mkdir", "mktemp", " > /", ">>", " tee ", "docker run", "docker stop", "docker start",
                     "docker restart", "docker compose", "git fetch", "git pull", "git checkout", "git reset",
                     "git stash", "systemctl", "follow heal", "follow install", "follow clear"):
            self.assertNotIn(word, T.PROBE, word)
        self.assertIn("GIT_OPTIONAL_LOCKS=0", T.PROBE)
        self.assertIn("status\\)[[:space:]]*status", T.PROBE)   # follow is called only with its status arm there


class Diff(unittest.TestCase):
    def rec(self, **fx):
        return T.record("acme", runner=runner(stdout=answer(fx)))[0]

    def test_equal(self):
        self.assertEqual(T.diff(self.rec(), self.rec()), [])

    def test_what_is_left_out(self):
        a = self.rec()
        b = self.rec(clock=([str(NOW + 7200)], [], 0),                           # two hours later: the ages move
                     room=([FIXTURE["room"][0][0], "/dev/sda1   105089261568 63553557760 41535703808      61% /"],
                           [], 0),                                               # half a GB fewer
                     dirs=(["      2 ", "     15 /srv/acme-office"], [], 0),
                     follow=(FIXTURE["follow"][0], ["a warning"], 0))
        b["door"]["how"] = "another door"
        self.assertEqual(T.diff(a, b), [])

    def test_changes(self):
        a = self.rec()
        cont = [c for c in FIXTURE["containers"][0] if not c.startswith("old-acme")]
        cont = [c.replace("Up 5 days (unhealthy)", "Up 1 minute (healthy)") for c in cont]
        cont.append("new-acme\tacme/new:1.3\tUp 1 minute (healthy)\tacme")
        b = self.rec(
            checkout=([x.replace(COMMIT, "f" * 40) for x in FIXTURE["checkout"][0]], [], 0),
            local=(FIXTURE["local"][0][1:] + ["?? scratch.log"], [], 0),
            containers=(cont, [], 0),
            room=([FIXTURE["room"][0][0], "/dev/sda1   105089261568 73053557760 32035703808      70% /"], [], 0),
            data_management=([x.replace("03:40", "04:10") for x in FIXTURE["data_management"][0]], [], 0))
        self.assertEqual(T.diff(a, b), [
            f"~ checkout.commit: {COMMIT} → {'f' * 40}",
            "- local.modified[apps/widgets/app.py]: xy= M",
            "+ local.untracked[scratch.log]",
            "~ containers.list[mail-acme].health: unhealthy → healthy",
            "+ containers.list[new-acme]: image=acme/new:1.3, state=running, health=healthy, project=acme",
            "- containers.list[old-acme]: image=acme/old:0.9, state=exited (137), health=none, project=acme",
            "~ room.avail: 42.0 GB → 32.0 GB",
            "~ data_management.last.offsite-a: 2026-11-27T03:40:00+00:00 → 2026-11-27T04:10:00+00:00",
        ])

    def test_from_empty(self):
        a = self.rec(local=([], [], 0), data_management=(FIXTURE["data_management"][0][:2], [], 0))
        b = self.rec(local=(["?? new.txt"], [], 0))
        self.assertEqual(T.diff(a, b), ["+ local.untracked[new.txt]", "+ data_management.targets[offsite-a]",
                                        "+ data_management.targets[offsite-b]",
                                        "+ data_management.last.offsite-a: 2026-11-27T03:40:00+00:00"])

    def test_a_probe_that_failed_on_one_side(self):
        a = self.rec()
        b = self.rec(follow=([], ["scripts/follow.sh has no status arm here"], 3))
        got = T.diff(a, b)
        self.assertIn("+ follow.error: the probe exited 3: scripts/follow.sh has no status arm here", got)
        self.assertEqual(sum(line.startswith("- follow.lines[") for line in got), 3)

    def test_cli(self):
        d = tempfile.mkdtemp(prefix="take-record-test-")
        pa, pb, pc = (os.path.join(d, n) for n in ("a.json", "b.json", "c.json"))
        with open(pa, "w", encoding="utf-8") as f:
            json.dump(self.rec(), f)
        with open(pb, "w", encoding="utf-8") as f:
            json.dump(self.rec(local=([], [], 0)), f)
        with open(pc, "w", encoding="utf-8") as f:
            json.dump({"not": "a record"}, f)
        for args, code, said in ((["diff", pa, pa], 0, ""), (["diff", pa, pb], 1, "- local.untracked[notes.txt]"),
                                 (["diff", pa, pc], 2, "")):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(T.main(args), code, args)
            self.assertIn(said, out.getvalue())
        self.assertEqual(out.getvalue(), "")
        self.assertIn("is not a take_record/1 record", err.getvalue())


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):       # a failure can quote a Hebrew path: UTF-8 on Windows too (G10)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    unittest.main(verbosity=1)
