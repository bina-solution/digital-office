#!/usr/bin/env python3
"""One command waits for the host's memory once, not once per build (DGO-4206).

    python3 scripts/test_heavy_host_wait.py

`dgo update a b c` builds three times, and each build waited the whole DGO_HEAVY_HOST_WAIT anew for a Windows that had
not had the memory for days. Every case runs lib.sh's heavy_admit on a REPO_ROOT and a slot of its own, with a
data/power/host.json that says Windows is short. `sleep` is a function that only counts, so nothing waits here.
"""
import json
import os
import pathlib
import subprocess
import tempfile
import time
import unittest

LIB = os.environ.get("HEAVY_LIB") or str(pathlib.Path(__file__).resolve().parent / "lib.sh")
SLEEP = 'sleep() { echo "$1" >> "${REPO_ROOT}/slept"; }; '


class HostWait(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name).resolve()
        (self.repo / "data" / ".locks").mkdir(parents=True)
        (self.repo / "data" / "power" / "history").mkdir(parents=True)
        self.host(700)

    def host(self, mb):
        (self.repo / "data" / "power" / "host.json").write_text(json.dumps(
            {"os": "windows", "updated_at": int(time.time()), "mem_free": mb * 1048576}, separators=(",", ":")))

    def slept(self):
        f = self.repo / "slept"
        n = sum(int(x) for x in f.read_text().split()) if f.exists() else 0
        f.unlink(missing_ok=True)
        return n

    def run_sh(self, script, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DGO_", "BBOX_", "HEAVY_"))}
        env.update({"REPO_ROOT": str(self.repo), "NO_COLOR": "1", "DGO_HEAVY_MIN_MB": "1", "DGO_HEAVY_WAIT": "600",
                    "DGO_HEAVY_HOST_MIN_MB": "1500", "DGO_HEAVY_HOST_WAIT": "60", "DGO_HEAVY_POLL_S": "1"}, **extra)
        p = subprocess.run(["bash", "-c", f'. "{LIB}" >/dev/null 2>&1; {SLEEP}{script}'], env=env, text=True,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=50)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stderr

    def test_three_builds_of_one_command_wait_once(self):
        err = self.run_sh('for a in a b c; do ( heavy_admit "build $a" ); done')
        self.assertEqual(self.slept(), 60)
        for a in "abc":
            self.assertIn(f"starting 'build {a}' with 700 MB free on the host (this command waited 60s for it)", err)

    def test_a_script_the_command_starts_is_the_same_command(self):
        self.run_sh(f'( heavy_admit one ); bash -c \'. "{LIB}" >/dev/null 2>&1; {SLEEP}heavy_admit two\'')
        self.assertEqual(self.slept(), 60)

    def test_another_command_waits_its_own(self):
        self.run_sh("( heavy_admit one )")
        self.run_sh("( heavy_admit two )")
        self.assertEqual(self.slept(), 120)

    def test_a_build_that_queued_long_behind_the_slot_does_not_wait_again(self):
        self.run_sh('( heavy_admit one ); echo "$(( $(date +%s) - 600 )) 60" > "${REPO_ROOT}/data/.locks/host-waited.${DGO_HOST_WAIT_ID}"; ( heavy_admit two )')
        self.assertEqual(self.slept(), 60)

    def test_a_command_back_long_after_waits_anew(self):
        self.run_sh('( heavy_admit one ); echo "$(( $(date +%s) - 661 )) 60" > "${REPO_ROOT}/data/.locks/host-waited.${DGO_HOST_WAIT_ID}"; ( heavy_admit two )')
        self.assertEqual(self.slept(), 120)

    def test_only_the_rest_is_waited(self):
        self.run_sh('echo "$(date +%s) 40" > "${REPO_ROOT}/data/.locks/host-waited.${DGO_HOST_WAIT_ID}"; ( heavy_admit one )')
        self.assertEqual(self.slept(), 20)

    def test_a_note_that_cannot_be_read_is_no_wait_made(self):
        self.run_sh('echo "x y" > "${REPO_ROOT}/data/.locks/host-waited.${DGO_HOST_WAIT_ID}"; ( heavy_admit one )')
        self.assertEqual(self.slept(), 60)

    def test_a_host_with_room_waits_for_nothing_and_leaves_no_note(self):
        self.host(1600)
        self.assertNotIn("Windows", self.run_sh("( heavy_admit one ); ( heavy_admit two )"))
        self.assertEqual(self.slept(), 0)
        self.assertEqual(list((self.repo / "data" / ".locks").glob("host-waited.*")), [])

    def test_the_first_line_says_how_often_the_last_day_had_it(self):
        now = int(time.time())
        rows = [{"t": now - 60 * i, "host_free_mb": 1600 if i < 5 else 700} for i in range(120)]
        rows.append({"t": now - 90000, "host_free_mb": 9000})     # older than a day: not counted
        for r in rows:
            day = time.strftime("%Y-%m-%d", time.gmtime(max(r["t"], now - 86400)))
            with open(self.repo / "data" / "power" / "history" / f"{day}.jsonl", "a") as f:
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
        err = self.run_sh("( heavy_admit one ); ( heavy_admit two )")
        self.assertEqual(err.count("waiting once in this command for the host's memory, 60s at most, and then building: "
                                   "Windows had 1500 MB free in 5 of the last day's 120 minutes"), 1)

    def test_a_note_that_cannot_be_written_says_nothing(self):
        # a folder stands where the note goes: nobody's rights matter here, root's neither
        err = self.run_sh('mkdir "${REPO_ROOT}/data/.locks/host-waited.${DGO_HOST_WAIT_ID}"; ( heavy_admit one )')
        self.assertNotIn("host-waited", err)

    def test_with_no_history_the_line_is_not_said(self):
        self.assertNotIn("Windows had", self.run_sh("( heavy_admit one )"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
