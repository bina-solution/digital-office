#!/usr/bin/env python3
"""test_build_turns.py — a small machine builds its images one at a time, and stops before the disk is full (DGO-4086).

The functions are lib.sh's own, sourced; the engine, compose and the disk are stand-ins that write down what they were
asked. The block of `dgo run` itself is run too, cut out of the command, so that «out of room» is seen to end the run
before `up` and not only to return a number. «Built from this code» (scripts/version.py made) is asked of a real git
repository and a stand-in engine.
"""
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]

CONFIG = {"name": "office", "services": {
    "db": {"image": "postgres:16"},
    "api": {"image": "office/api:latest", "build": {"context": "/x/api"}, "depends_on": {"db": {}}},
    "mail": {"image": "office/mail:latest", "build": {"context": "/x/mail", "dockerfile": "Dockerfile.box",
             "args": {"V": "1"}, "additional_contexts": {"s": "/x/shared", "b": "docker-image://alpine"}}},
    "worker": {"image": "office/api:latest", "build": {"context": "/x/api"}, "depends_on": {"api": {}}},
    "web": {"build": {"context": "/x/web"}, "depends_on": {"worker": {}}},
}}

# free, and drive (the Windows drive's GiB; none = not WSL): one number per question, the last one repeated. A build writes
# begin and end, so an overlap would show.
STUBS = r'''
. "$ROOT/scripts/lib.sh" >/dev/null 2>&1
note() { printf '%s\n' "$*" >> "$T/log"; }
docker() {
  case "$1 ${2:-}" in
    "info --format") printf '%s\n' "$ENGINE" ;;
    "image inspect") case "${!#}" in *:rollback-turn-*) grep -qxF -- "${!#}" "$T/held" 2>/dev/null; return ;; esac
                     case " $MISSING " in *" ${!#} "*) return 1 ;; esac; echo "sha256:old-${!#}" ;;
    "tag "*) case "$3" in *:rollback-turn-*) echo "$3" >> "$T/held" ;; *) case " $GONE " in *" $2 "*) return 1 ;; esac ;; esac
             note "tag $2 $3" ;;
    "ps -aq") case " ${RUNS_ON:-} " in *" ${4#ancestor=} "*) echo c1 ;; esac ;;
    "rmi "*) note "docker $*"; grep -vxF -- "$2" "$T/held" > "$T/held.n"; mv "$T/held.n" "$T/held" ;;
    "image ls") cat "$T/held" 2>/dev/null; echo office/api:latest; echo office/api:rollback-turn-another; echo office/api:previous ;;
    *) note "docker $*" ;;
  esac
}
_dcx_run() {
  case "$1" in
    config) cat "$T/config.json" ;;
    build) note "begin $2"; sleep 0.05; note "end $2"
           case " $BROKEN " in *" $2 "*) echo "${SAYS:-the step failed}"; return 1 ;; esac ;;
  esac
}
disk_free_gb() { local n; n="$(head -n1 "$T/free")"; [ "$(wc -l < "$T/free")" -le 1 ] || sed -i.bak 1d "$T/free"; echo "$n"; }
wsl_volume() { local n; [ -s "$T/drive" ] || return 0; n="$(head -n1 "$T/drive")"; [ "$(wc -l < "$T/drive")" -le 1 ] || sed -i.bak 1d "$T/drive"
               echo "C $(( n * 1073741824 )) 500000000000 1"; }
disk_reclaim() { note "reclaim $* keep=${DGO_BUILD_CACHE_GB:-}"; }
deploy_ledger_gate() { note "ledger $*"; }
compose_admit() { note "admit $*"; }
real_keep="$(declare -f build_turn_keep)"; real_clean="$(declare -f build_turn_clean)"
build_turn_keep() { case " $MADE " in *" $1 "*) note "keep $1"; back="${back}$2 sha256:before-$1"$'\n'; return 0 ;; esac; return 1; }
build_turn_clean() { note "clean $1 $2"; case " $EDITED " in *" ${2%%$'\t'*} "*) return 1 ;; esac; }
images_record() { shift 2; note "record $*"; }
build_head() { echo abc; }
'''


class Turns(unittest.TestCase):
    def sh(self, script, free=(100,), drive=(), engine="2 8000000000", missing="", broken="", made="", gone="", edited="", **env):
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            (tmp / "config.json").write_text(json.dumps(CONFIG))
            (tmp / "free").write_text("".join(f"{n}\n" for n in free))
            (tmp / "drive").write_text("".join(f"{n}\n" for n in drive))
            (tmp / "log").write_text("")
            r = subprocess.run(["bash", "-c", STUBS + script], capture_output=True, text=True, env={
                "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": t, "ROOT": str(ROOT), "T": t, "ENGINE": engine,
                "MISSING": missing, "BROKEN": broken, "MADE": made, "GONE": gone, "EDITED": edited, **env})
            return r, (tmp / "log").read_text().splitlines()

    def why(self, **kw):
        return self.sh("build_turn_why", **kw)[0].stdout.strip()

    # ── which machine ──
    def test_a_small_engine_builds_in_turn_and_says_why(self):
        self.assertEqual(self.why(engine="2 8000000000"), "2 cores")
        self.assertEqual(self.why(engine="4 16000000000"), "4 cores")
        self.assertIn("MB of memory", self.why(engine="8 8000000000"))

    def test_a_large_engine_on_a_tight_disk_builds_in_turn(self):
        self.assertEqual(self.why(engine="8 32000000000", free=(15,)), "15 GiB free")

    def test_a_machine_with_room_keeps_the_bake(self):
        self.assertEqual(self.why(engine="8 32000000000", free=(200,)), "")

    def test_an_engine_that_does_not_answer_is_judged_by_its_disk_alone(self):
        self.assertEqual(self.why(engine="", free=(200,)), "")
        self.assertEqual(self.why(engine="", free=(9,)), "9 GiB free")

    def test_one_command_may_choose(self):
        self.assertEqual(self.why(engine="2 8000000000", DGO_BUILD_TURNS="0"), "")
        self.assertEqual(self.why(engine="8 32000000000", free=(200,), DGO_BUILD_TURNS="1"), "DGO_BUILD_TURNS=1")

    # ── what is built ──
    def specs(self, *named):
        r, _ = self.sh("build_turn_specs " + " ".join(named))
        return [ln.split("\t") for ln in r.stdout.splitlines()]

    def test_every_built_service_once_per_image(self):
        self.assertEqual([s[:2] for s in self.specs()],
                         [["api", "office/api:latest"], ["mail", "office/mail:latest"], ["web", "office-web"]])

    def test_a_named_service_brings_what_it_depends_on(self):
        self.assertEqual([s[0] for s in self.specs("web")], ["api", "web"])

    def test_a_caller_that_pulled_the_rest_builds_the_named_alone(self):
        # follow.sh images_build (DGO-4655): `api` was pulled a moment ago, and a build of it would replace the pulled one
        r, log = self.sh("export BUILD_TURN_NAMED=1; build_in_turn '2 cores' web")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x for x in log if x.startswith("begin")], ["begin web"])

    def test_the_line_carries_what_the_image_is_built_from(self):
        mail = self.specs("mail")[0]
        self.assertEqual(mail[3:], ["/x/mail", "/x/mail/Dockerfile.box", "/x/shared"])
        self.assertRegex(mail[2], r"^[0-9a-f]{16}\+$")                   # «+»: it takes build args
        self.assertRegex(self.specs("api")[0][2], r"^[0-9a-f]{16}$")

    def test_the_words_of_a_run_that_are_no_service(self):
        for words in ("--wait-timeout 600", "--build", "-t 5 --build"):
            _, log = self.sh(f"build_in_turn '2 cores' {words}")
            self.assertEqual(len([x for x in log if x.startswith("begin")]), 3, words)
        _, log = self.sh("build_in_turn '2 cores' --build --wait-timeout 600 mail")
        self.assertEqual([x for x in log if x.startswith("begin")], ["begin mail"])

    # ── how ──
    def test_one_at_a_time_and_recorded_once(self):
        r, log = self.sh("build_in_turn '2 cores'")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x for x in log if x.startswith(("begin", "end"))],
                         ["begin api", "end api", "begin mail", "end mail", "begin web", "end web"])
        rec = [x for x in log if x.startswith("record")]
        self.assertEqual(len(rec), 1)
        self.assertRegex(rec[0], r"^record --proof office/api:latest=[0-9a-f]{16} --proof office/mail:latest=[0-9a-f]{16}\+ "
                                 r"--proof office-web=[0-9a-f]{16} office/api:latest office/mail:latest office-web$")
        self.assertEqual(log.count("clean abc /x/api\t/x/api/Dockerfile"), 2)          # before the build and after it
        self.assertIn("ledger build", log)
        self.assertIn("admit build", log)

    def test_a_failed_build_is_said_and_the_others_are_made(self):
        r, log = self.sh("build_in_turn '2 cores'", broken="mail")
        self.assertEqual(r.returncode, 1)
        self.assertIn("build failed: mail", r.stdout + r.stderr)
        self.assertIn("end web", log)
        self.assertTrue([x for x in log if x.startswith("record") and x.endswith(" office/api:latest office-web")], log)

    def test_a_failed_build_is_a_failure_where_nothing_can_be_written(self):
        r, log = self.sh("mktemp() { return 1; }; build_in_turn '2 cores'", broken="api mail web")
        self.assertEqual(r.returncode, 1)
        self.assertFalse([x for x in log if x.startswith("record")])

    def test_an_image_built_from_edited_files_is_recorded_without_a_proof(self):
        _, log = self.sh("build_in_turn '2 cores' api", edited="/x/api")
        self.assertIn("record --proof office/api:latest= office/api:latest", log)

    # ── the room: asked before each image, and again after the cache went back ──
    def test_no_room_gives_the_names_back_and_stops(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(9, 2, 2))
        self.assertEqual(r.returncode, 28)
        self.assertEqual([x for x in log if x.startswith("begin")], ["begin api"])
        self.assertIn("tag sha256:old-office/api:latest office/api:latest", log)
        self.assertIn("reclaim --cache keep=2", log)
        self.assertIn("NOT brought up", r.stdout + r.stderr)

    def test_a_name_that_cannot_go_back_is_said(self):
        r, _ = self.sh("build_in_turn '2 cores'", free=(9, 2, 2), gone="sha256:old-office/api:latest")
        self.assertEqual(r.returncode, 28)
        self.assertRegex(r.stdout + r.stderr, r"stay on the image built now.*office/api:latest")

    def test_the_cache_that_goes_back_is_room_enough(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(9, 2, 7))
        self.assertEqual(r.returncode, 0)
        self.assertIn("end web", log)
        self.assertFalse([x for x in log if x.startswith("tag") and ":rollback-turn-" not in x])     # no name went back

    def test_still_short_the_whole_cache_goes_and_the_run_goes_on(self):
        # EXW, 2026-12-29: 2 GB of cache was kept while the run ended for want of room (DGO-4655)
        r, log = self.sh("build_in_turn '2 cores'", free=(9, 2, 2, 2, 7))
        self.assertEqual(r.returncode, 0)
        self.assertLess(log.index("reclaim --cache keep=2"), log.index("docker builder prune -af"))
        self.assertLess(log.index("docker builder prune -af"), log.index("begin mail"))
        self.assertEqual(log.count("docker builder prune -af"), 1)
        self.assertIn("end web", log)

    def test_the_whole_cache_goes_only_when_part_of_it_was_not_enough(self):
        for free in ((9,), (9, 2, 7)):
            self.assertNotIn("docker builder prune -af", self.sh("build_in_turn '2 cores'", free=free)[1])

    def test_a_full_windows_drive_never_takes_the_whole_cache(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(800,), drive=(20, 7, 7))
        self.assertEqual(r.returncode, 28)
        self.assertNotIn("docker builder prune -af", log)

    def test_a_way_back_with_no_room_empties_the_cache_once(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(1,), DGO_ALLOW_ROLLBACK="1")
        self.assertEqual((r.returncode, log.count("docker builder prune -af")), (0, 1))
        self.assertIn("end web", log)

    def test_no_room_even_then_ends_the_run_with_one_emptying(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(9, 2, 2))
        self.assertEqual((r.returncode, log.count("docker builder prune -af")), (28, 1))

    # ── a way back: the image a build replaces keeps a name until the office is judged on the new one (DGO-4655) ──
    NAMED = 'office_project() { echo exw; }; REPO_ROOT="$T"; '
    OPEN = 'mkdir -p "$T/data/follow"; echo "TAKING=aaa bbb" > "$T/data/follow/state"; '
    SHUT = 'mkdir -p "$T/data/follow"; echo "TAKING=" > "$T/data/follow/state"; '

    @staticmethod
    def turned(log):
        return [x for x in log if x.startswith("tag") and ":rollback-turn-" in x]

    def test_every_image_is_kept_before_its_build(self):
        _, log = self.sh(self.NAMED + "build_in_turn '2 cores'")
        for svc, name, kept in (("api", "office/api:latest", "office/api"), ("mail", "office/mail:latest", "office/mail"),
                                ("web", "office-web", "office-web")):
            self.assertLess(log.index(f"tag sha256:old-{name} {kept}:rollback-turn-exw"), log.index(f"begin {svc}"))
        self.assertFalse([x for x in log if x.startswith("docker rmi")])            # held until somebody judges

    def test_a_name_with_a_registry_port_is_read_whole(self):
        _, log = self.sh(self.NAMED + "build_turn_hold sha256:x reg:5000/a/b; build_turn_hold sha256:y reg:5000/a/c:1.2")
        self.assertEqual(self.turned(log),
                         ["tag sha256:x reg:5000/a/b:rollback-turn-exw", "tag sha256:y reg:5000/a/c:rollback-turn-exw"])

    def test_inside_a_take_a_held_name_does_not_move_whoever_builds(self):
        _, log = self.sh(self.NAMED + self.OPEN + "build_in_turn '2 cores'; echo again >> $T/log; build_in_turn '2 cores' api")
        self.assertEqual(len(self.turned(log)), 3)
        self.assertFalse(self.turned(log[log.index("again"):]))

    def test_outside_one_it_moves_on_except_from_what_a_container_runs_on(self):
        twice = self.NAMED + self.SHUT + "build_in_turn '2 cores'; echo again >> $T/log; build_in_turn '2 cores'"
        _, log = self.sh(twice, RUNS_ON="office/mail:rollback-turn-exw")
        self.assertEqual([x.split()[2] for x in self.turned(log[log.index("again"):])],
                         ["office/api:rollback-turn-exw", "office-web:rollback-turn-exw"])

    def test_a_name_moved_to_a_proven_image_keeps_the_one_it_was_on(self):
        script = self.NAMED + """eval "$real_keep"; python3() { echo sha256:made; }; back=""
build_turn_keep api office/api:latest aa $'/x/api'"""
        _, log = self.sh(script)
        self.assertLess(log.index("tag sha256:old-office/api:latest office/api:rollback-turn-exw"),
                        log.index("tag sha256:made office/api:latest"))
        self.assertFalse(self.turned(self.sh(script, DGO_ALLOW_ROLLBACK="1")[1]))

    def test_going_back_and_an_image_that_is_not_here_keep_nothing(self):
        _, log = self.sh(self.NAMED + "build_in_turn '2 cores'", DGO_ALLOW_ROLLBACK="1")
        self.assertFalse(self.turned(log))
        _, log = self.sh(self.NAMED + "build_in_turn '2 cores'", missing="office/mail:latest")
        self.assertEqual(len(self.turned(log)), 2)

    def test_the_kept_names_go_and_no_other_does(self):
        _, log = self.sh(self.NAMED + "build_in_turn '2 cores'; build_turn_drop")
        self.assertEqual([x for x in log if x.startswith("docker rmi")],
                         [f"docker rmi {n}:rollback-turn-exw" for n in ("office/api", "office/mail", "office-web")])

    def test_out_of_room_this_runs_names_go_once_every_name_is_back(self):
        out = self.NAMED + "build_in_turn '2 cores'"
        _, log = self.sh(out, free=(9, 2, 2))
        self.assertLess(log.index("tag sha256:old-office/api:latest office/api:latest"),
                        log.index("docker rmi office/api:rollback-turn-exw"))
        _, log = self.sh(out, free=(9, 2, 2), gone="sha256:old-office/api:latest")
        self.assertEqual(len(self.turned(log)), 1)                                    # it was held…
        self.assertFalse([x for x in log if x.startswith("docker rmi")])              # …and is the only name left

    def test_out_of_room_a_name_an_earlier_run_left_stays(self):
        _, log = self.sh(self.NAMED + "echo office/api:rollback-turn-exw > $T/held; build_in_turn '2 cores'", free=(9, 2, 2),
                         RUNS_ON="office/api:rollback-turn-exw")
        self.assertIn("tag sha256:old-office/api:latest office/api:latest", log)
        self.assertFalse([x for x in log if x.startswith("docker rmi")])

    def test_a_run_drops_them_only_whole_healthy_and_outside_a_take(self):
        line = re.search(r"^ *(\[ \$# -gt 0 \] .*build_turn_drop)$", (ROOT / "dgo").read_text(), re.M)[1]
        run = (ROOT / "dgo").read_text()
        self.assertLess(run.index("\n    run_verdict\n"), run.index(line))
        held = self.NAMED + "echo office/api:rollback-turn-exw > $T/held; "
        for state, words, fatal, drops in ((self.SHUT, "", "", 1), ("", "", "", 1), (self.OPEN, "", "", 0),
                                           (self.SHUT, "api", "", 0), (self.SHUT, "", "1", 0)):
            _, log = self.sh(held + state + f"DGO_RUN_FATAL={fatal}; set -- {words}; {line}")
            self.assertEqual(len([x for x in log if x.startswith("docker rmi")]), drops, (state, words, fatal))

    def test_the_follow_drops_them_when_a_take_is_verified_and_when_none_is_open(self):
        follow = (ROOT / "scripts/follow.sh").read_text()
        self.assertRegex(follow, r'\n  st_set VERIFIED "\$\{merged\}" AFTER_PENDING [^\n]+\n  build_turn_drop ')
        top = follow[follow.index("\nrecover() {"):follow.index('  prev="${taking%% *}"; tgt="${taking#* }"; merged="$(st_get MERGED)"')]
        for taking, said in (("", "DROP"), ("a b", "on")):
            r, _ = self.sh(f'st_get() {{ echo "{taking}"; }}; build_turn_drop() {{ echo DROP; }};{top}  echo on; }}; recover')
            self.assertEqual(r.stdout.strip(), said)

    def test_a_full_disk_brings_up_an_office_whose_images_are_proven_this_codes(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(1,), made="api mail web")
        self.assertEqual(r.returncode, 0)
        self.assertFalse([x for x in log if x.startswith("begin")])

    def test_one_image_that_is_not_proven_stops_it(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(1,), made="api web")
        self.assertEqual(r.returncode, 28)
        self.assertFalse([x for x in log if x.startswith("begin")])

    def test_a_name_moved_to_a_proven_image_goes_back_too(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(1,), made="api")
        self.assertEqual(r.returncode, 28)
        self.assertIn("tag sha256:before-api office/api:latest", log)

    def test_a_build_that_fills_the_disk_itself_stops_it(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(9, 9, 9, 0), broken="web")
        self.assertEqual(r.returncode, 28)
        self.assertIn("tag sha256:old-office/api:latest office/api:latest", log)

    def test_a_build_that_says_the_disk_was_full_stops_it_though_its_step_is_gone(self):
        r, _ = self.sh("build_in_turn '2 cores'", broken="web", SAYS="write /x: no space left on device")
        self.assertEqual(r.returncode, 28)

    # ── under WSL: the engine's disk reads nearly empty while the Windows drive it is a file on fills ──
    def test_a_full_windows_drive_stops_it_though_the_engine_has_room(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(800,), drive=(20, 7, 7))
        self.assertEqual(r.returncode, 28)
        self.assertEqual([x for x in log if x.startswith("begin")], ["begin api"])
        self.assertIn("reclaim --cache keep=2", log)
        self.assertIn("tag sha256:old-office/api:latest office/api:latest", log)
        self.assertIn("C: has 7 GiB free, 8 wanted", r.stdout + r.stderr)

    def test_a_large_machine_whose_windows_drive_is_tight_builds_in_turn(self):
        big = {"engine": "8 32000000000", "free": (800,)}
        self.assertEqual(self.why(drive=(25,), **big), "25 GiB free on C:")
        self.assertEqual(self.why(drive=(200,), **big), "")

    def test_a_mistyped_limit_stops_nothing(self):
        for key in ("DGO_BUILD_ROOM_HOST_GB", "DGO_BUILD_ROOM_GB"):
            r, _ = self.sh("build_in_turn '2 cores'", free=(800,), drive=(20,), **{key: "8GB"})
            self.assertEqual(r.returncode, 0, key)

    def test_a_windows_drive_with_room_builds_everything(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(800,), drive=(8,))
        self.assertEqual(r.returncode, 0)
        self.assertFalse([x for x in log if x.startswith("reclaim")])

    def test_a_build_that_fills_the_windows_drive_stops_it(self):
        r, _ = self.sh("build_in_turn '2 cores'", free=(800,), drive=(20, 20, 20, 1), broken="web")
        self.assertEqual(r.returncode, 28)
        self.assertIn("C: has 1 GiB free", r.stdout + r.stderr)

    def test_with_room_every_image_is_built_even_one_that_is_proven(self):
        _, log = self.sh("build_in_turn '2 cores'", made="api mail web")
        self.assertEqual(len([x for x in log if x.startswith("begin")]), 3)

    # ── going back ──
    def test_a_rollback_takes_every_proven_image_before_it_gives_room_back(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(1,), made="mail web", DGO_ALLOW_ROLLBACK="1")
        self.assertEqual(r.returncode, 0)
        self.assertEqual([x for x in log if x.startswith("begin")], ["begin api"])
        self.assertLess(log.index("keep web"), log.index("reclaim --cache keep=2"))

    def test_a_rollback_whose_images_are_all_here_builds_nothing(self):
        r, log = self.sh("build_in_turn '2 cores'", made="api mail web", DGO_ALLOW_ROLLBACK="1")
        self.assertEqual(r.returncode, 0)
        self.assertFalse([x for x in log if x.startswith(("begin", "record", "reclaim"))])

    def test_a_rollback_never_stops_for_room(self):
        r, log = self.sh("build_in_turn '2 cores'", free=(1,), broken="mail", DGO_ALLOW_ROLLBACK="1",
                         SAYS="no space left on device")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len([x for x in log if x.startswith("begin")]), 3)

    # ── the two questions themselves ──
    def test_keep_moves_the_name_to_the_proven_image(self):
        script = """eval "$real_keep"; python3() { note "asked $*"; echo "$ANSWER"; }; back=""
build_turn_keep api office/api:latest aa+ $'/x/api\\t/x/api/Dockerfile'; echo "rc=$? back=$back" """
        r, log = self.sh(script, ANSWER="sha256:made")
        self.assertIn("rc=0 back=office/api:latest sha256:old-office/api:latest", r.stdout)
        self.assertIn("tag sha256:made office/api:latest", log)
        self.assertTrue([x for x in log if x.endswith("--sum aa+ -- /x/api /x/api/Dockerfile")], log)
        r, log = self.sh(script, ANSWER="")
        self.assertIn("rc=1 back=", r.stdout)
        self.assertFalse([x for x in log if x.startswith("tag")])

    def test_clean_reads_the_files_and_not_the_whole_checkout(self):
        with tempfile.TemporaryDirectory() as d:
            script = f"""eval "$real_clean"; cd {d}; export GIT_CONFIG_GLOBAL=/dev/null; REPO_ROOT={d}
git init -q; mkdir api other; echo 1 > api/a; echo 1 > other/b; git add .; git -c user.name=t -c user.email=t@t.invalid commit -qm x
c=$(git rev-parse HEAD); q() {{ build_turn_clean "$1" $'{d}/api\t{d}/api/a' && echo "$2 yes" || echo "$2 no"; }}
echo 2 > other/b; q $c elsewhere; echo n > api/new; q $c untracked; rm api/new; echo 2 > api/a; q $c edited; q "" nocommit"""
            r, _ = self.sh(script)
        self.assertEqual(r.stdout.split("\n")[:-1], ["elsewhere yes", "untracked no", "edited no", "nocommit no"], r.stderr)

    # ── the run itself ──
    def run_block(self, rc, why="2 cores", prebuilt="", bridge_dead=False, words="one two", **env):
        src = (ROOT / "dgo").read_text(encoding="utf-8")
        block = re.search(r"\n(    if \[ -z \"\$\{DGO_PREBUILT:-\}\" \] && ! ccr_have_proxy_ca && .*?\n    fi\n)", src, re.S)
        up = re.search(r"\n(    _bf=\"--build\".*?)\n", src)
        self.assertTrue(block and up, "the block of `dgo run` this test reads is gone")
        self.assertLess(block.start(), up.start())
        return self.sh(f"""set -euo pipefail
ccr_have_proxy_ca() {{ return 1; }}
dgo_container_dns_broken() {{ return {0 if bridge_dead else 1}; }}
build_turn_why() {{ echo '{why}'; }}
build_in_turn() {{ note "turns $*"; return {rc}; }}
run_problem() {{ note "problem $1"; }}
DGO_PREBUILT='{prebuilt}'
set -- {words}
{block.group(1)}{up.group(1)}
note "up ${{_bf:-without --build}} $*"
[ -z "${{SHOW_EXIT:-}}" ] || note "exit asked: $DGO_RUN_FATAL_EXIT"
""", DGO_RUN_FATAL_EXIT="0", **env)

    def test_the_run_builds_first_and_brings_up_without_a_build(self):
        r, log = self.run_block(0)
        self.assertEqual((r.returncode, log), (0, ["turns 2 cores one two", "up without --build one two"]), r.stderr)

    def test_the_run_ends_before_up_when_the_room_ran_out(self):
        r, log = self.run_block(28)
        self.assertEqual((r.returncode, log), (28, ["turns 2 cores one two"]), r.stderr)

    def test_a_failed_build_never_starts_the_bake(self):
        r, log = self.run_block(1)
        self.assertEqual((r.returncode, log), (0, ["turns 2 cores one two", "problem fatal", "up without --build one two"]), r.stderr)

    def test_a_rollback_whose_build_failed_is_no_success(self):
        self.assertIn("exit asked: 3", self.run_block(1, SHOW_EXIT="1", DGO_ALLOW_ROLLBACK="1")[1])
        self.assertIn("exit asked: 0", self.run_block(0, SHOW_EXIT="1", DGO_ALLOW_ROLLBACK="1")[1])
        self.assertIn("exit asked: 0", self.run_block(1, SHOW_EXIT="1")[1])

    def test_a_machine_with_room_runs_as_before(self):
        self.assertEqual(self.run_block(0, why="")[1], ["up --build one two"])
        self.assertEqual(self.run_block(0, prebuilt="1")[1], ["up without --build one two"])

    def test_a_build_asked_by_the_caller_does_not_start_the_bake_either(self):
        self.assertEqual(self.run_block(0, words="--build one")[1], ["turns 2 cores --build one", "up without --build one"])

    def test_a_dead_bridge_is_not_built_over_again(self):
        self.assertEqual(self.run_block(0, bridge_dead=True)[1], ["up --build one two"])


class Made(unittest.TestCase):
    """version.py made: an image is this code's only when the record proves it."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("dgo_version", ROOT / "scripts" / "version.py")
        self.v = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.v)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        self.git("init", "-q")
        (self.repo / "api").mkdir()
        self.old = self.commit("flask==1")
        self.new = self.commit("flask==2")
        self.here = {"sha256:old", "sha256:new"}

    def git(self, *a):
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a],
                              check=True, capture_output=True, text=True, env=env).stdout.strip()

    def commit(self, text):
        (self.repo / "api" / "requirements.txt").write_text(text)
        self.git("add", "api")
        self.git("commit", "-qm", text)
        return self.git("rev-parse", "HEAD")

    def made(self, total="aa", **entries):
        rec = {"sha256:old": {"commit": self.old, "dirty": False, "image": "office/api:latest", "built": "1"},
               "sha256:new": {"commit": self.new, "dirty": False, "image": "office/api:latest", "built": "2"}}
        for k, e in entries.items():
            rec["sha256:" + k].update(e)

        def docker(*a, **_):
            ref = a[-1]
            return (0, "sha256:new\n") if ref == "office/api:latest" else (0 if ref in self.here else 1, ref + "\n")
        with mock.patch.object(self.v, "load_record", return_value=rec), mock.patch.object(self.v, "docker", docker):
            return self.v.made(self.repo, "api", "office/api:latest", total, [str(self.repo / "api")])

    def test_the_image_of_this_code(self):
        self.assertEqual(self.made(), "sha256:new")

    def test_going_back_finds_the_earlier_image_though_the_name_moved_on(self):
        self.git("checkout", "-q", self.old)
        self.assertEqual(self.made(), "sha256:old")

    def test_a_requirements_file_alone_makes_it_another_code(self):
        self.commit("flask==3")
        self.assertEqual(self.made(), "")

    def test_what_is_not_known_is_not_proven(self):
        for bad in ({"dirty": True}, {"dirty": None}, {"commit": "f" * 40}, {"commit": ""}):
            self.assertEqual(self.made(new=bad), "", bad)

    def test_a_file_git_does_not_hold_yet(self):
        (self.repo / "api" / "new.py").write_text("x")
        self.assertEqual(self.made(), "")

    def test_an_image_the_engine_lost(self):
        self.here = {"sha256:old"}
        self.assertEqual(self.made(), "")

    def test_a_proof_is_asked_for_the_same_build_definition(self):
        proof = {"commit": self.new, "build": "aa"}
        self.assertEqual(self.made(new={"proofs": [proof], "dirty": True}), "sha256:new")    # edits elsewhere are no matter
        self.assertEqual(self.made(total="bb", new={"proofs": [proof]}), "")
        self.assertEqual(self.made(new={"proofs": []}), "")                                  # built from edited files

    def test_an_entry_from_before_the_proofs_cannot_speak_for_build_args(self):
        self.assertEqual(self.made(total="aa+"), "")

    def test_record_writes_the_proof_and_reads_it_back(self):
        # built long before «since»: a turn that was stopped records nothing, and its retry hits the cache
        obj = {"Id": "sha256:made", "Created": "2026-12-23T18:00:00Z", "RepoTags": ["office/api:latest"], "Config": {"Labels": {}}}

        def docker(*a, **_):
            return (0, "") if "ls" in a else (0, "sha256:made\n")
        with mock.patch.object(self.v, "described", return_value=[obj]), mock.patch.object(self.v, "docker", docker):
            late, proofs = 4e9, []
            self.v.record(self.repo, late, "office", ["office/api:latest"], self.new, {"office/api:latest": ""})
            self.assertEqual(self.v.load_record(self.repo), {})
            for commit, total in ((self.old, "aa"), (self.new, "aa"), (self.new, "bb")):
                self.v.record(self.repo, late, "office", ["office/api:latest"], commit, {"office/api:latest": total})
                proofs.append({"commit": commit, "build": total})
                self.assertEqual(self.v.load_record(self.repo)["sha256:made"]["proofs"], proofs)
            self.v.record(self.repo, late, "office", ["office/api:latest"], self.new, {"office/api:latest": ""})
            self.assertEqual(self.v.load_record(self.repo)["sha256:made"]["proofs"], proofs)     # an edit takes none away
            for commit, total in ((self.new, "bb"), (self.old, "aa")):
                self.git("checkout", "-q", commit)
                self.assertEqual(self.v.made(self.repo, "api", "office/api:latest", total, [str(self.repo / "api")]), "sha256:made")

    def test_a_new_image_from_edited_files_has_no_proof_though_the_checkout_reads_clean_later(self):
        obj = {"Id": "sha256:made", "Created": "2026-12-23T18:00:00Z", "RepoTags": ["office/api:latest"], "Config": {"Labels": {}}}
        with mock.patch.object(self.v, "described", return_value=[obj]), \
                mock.patch.object(self.v, "docker", lambda *a, **_: (0, "sha256:made\n")):
            self.v.record(self.repo, 0, "office", ["office/api:latest"], self.new, {"office/api:latest": ""})
            self.assertEqual(self.v.load_record(self.repo)["sha256:made"]["proofs"], [])
            self.assertEqual(self.v.made(self.repo, "api", "office/api:latest", "aa", [str(self.repo / "api")]), "")


if __name__ == "__main__":
    unittest.main()
