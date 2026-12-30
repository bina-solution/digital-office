#!/usr/bin/env python3
"""test_dgo_status_asleep.py — an on-demand app autoheal put to sleep is ASLEEP in `dgo status`, never DOWN (DGO-3792).

    python3 scripts/test_dgo_status_asleep.py

Measured on hp-laptop, 2026-12-19: `dgo status` printed archify, attendance, cameras, calculator and kadima as «DOWN
(Exited (137) …)» while autoheal's log said «ASLEEP archify-hp: on demand, and its network quiet for 121 min — opening
it starts it again». The line meant to catch an outage was wrong five times over.

Two parts, each run for real in bash:
  1. lib.sh's asleep_containers, the engine stood in by a docker function that honours the two filters the real one
     must pass (a filter left out lets its containers in): a stop's 137 or 143 is asleep; the OOM killer's 137, a
     crash's exit 1, an always-on sibling without autoheal's label and a running container are not; an engine that
     does not answer names nobody.
  2. dgo's status block, read out of dgo itself on test_dgo_status_checks' harness: an asleep container leaves DOWN and
     the declared-on count for one «asleep on demand» line, a crash beside it is still DOWN, and with asleep_containers
     answering nothing (it could not read) every container is counted as before.
Needs bash and nothing else; G72 reads scripts/test_*.py.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_dgo_status_checks as harness  # noqa: E402 — the status block's own harness (DGO-2003)

LIB = HERE / "lib.sh"

MEASURE = r"""
docker() {
  [ -n "${DOCKER_FAIL:-}" ] && return 1
  case "$1" in
    ps) # the engine as it is: a filter the call leaves out lets its containers in
      printf 'archify-office\ncad-office\nkadima-office\nbooks-office\n'
      case " $* " in *" label=binaos.on-demand.idle "*) ;; *) echo sibling-office ;; esac
      case " $* " in *" status=exited "*) ;; *) echo running-office ;; esac ;;
    inspect) case "${@: -1}" in
      archify-office) echo "/archify-office 137 false" ;;     # stopped at the end of the grace: asleep
      kadima-office)  echo "/kadima-office 143 false" ;;      # took the SIGTERM: asleep
      cad-office)     echo "/cad-office 137 true" ;;          # the OOM killer's 137: fallen, not asleep
      books-office)   echo "/books-office 1 false" ;;         # crashed: fallen
      sibling-office) echo "/sibling-office 143 false" ;;     # an always-on sibling, without the label: never asleep
      running-office) echo "/running-office 0 false" ;;       # running: its exit code is 0, and it is not asleep
    esac ;;
  esac
}
"""

ROWS = ("console-office\tUp 1 hour (healthy)\tconsole\n"
        "archify-office\tExited (137) 11 hours ago\tarchify\n"
        "books-office\tExited (1) 2 hours ago\tbooks\n")


def main() -> int:
    if not shutil.which("bash"):
        print("NOT RUN no bash on this machine")
        return 1
    bad = 0

    def check(ok, what, out=""):
        nonlocal bad
        print(("PASS  " if ok else "FAIL  ") + what)
        if not ok:
            bad += 1
            print("\n".join("        " + l for l in str(out).splitlines()[-14:]))

    with tempfile.TemporaryDirectory() as t:
        work = pathlib.Path(t)
        # 1. lib.sh's measurement
        s1 = work / "measure.sh"
        s1.write_text("set -uo pipefail\nREPO_ROOT=%s\n. %s >/dev/null 2>&1\n%s\nasleep_containers\n" % (work, LIB, MEASURE))
        r = subprocess.run(["bash", str(s1)], capture_output=True, text=True, timeout=300)
        got = r.stdout.split()
        check(sorted(got) == ["archify-office", "kadima-office"],
              "1. a stop's 137 and 143 are asleep; the OOM killer's 137, a crash, a sibling without the label and a "
              "running container are not", r.stdout + r.stderr)
        r = subprocess.run(["bash", str(s1)], capture_output=True, text=True, timeout=300, env={**os.environ, "DOCKER_FAIL": "1"})
        check(r.stdout.strip() == "", "1. an engine that does not answer names nobody", r.stdout + r.stderr)

        # 2. dgo's status block
        hook = work / "repo/apps/n8n/hooks/status"
        hook.parent.mkdir(parents=True)
        hook.write_text("")
        hook.chmod(0o755)
        pre = harness.PRE.replace(
            r"""docker) [ "${1:-}" = ps ] && printf 'console-office\tUp 1 hour (healthy)\tconsole\n' ;;""",
            r"""docker) [ "${1:-}" = ps ] && printf "$ROWS" ;;""")
        if pre == harness.PRE:
            check(False, "2. the harness's docker stub was found (test_dgo_status_checks changed its PRE?)")
            return 1
        for name, stub, want in (("asleep", "asleep_containers() { echo archify-office; }", True),
                                 ("unread", "asleep_containers() { return 1; }", False)):
            script = work / ("status-%s.sh" % name)
            script.write_text("REPO_ROOT=%s\nROWS=%s\n%s\noff_services() { :; }\n%s\n%s" % (
                work / "repo", "'" + ROWS.replace("\t", "'$'\\t''").replace("\n", "'$'\\n''") + "'", pre, stub, harness.block()))
            if subprocess.run(["bash", "-n", str(script)]).returncode:
                check(False, "2. the status block read out of dgo does not parse")
                return 1
            calls = work / "calls"
            calls.unlink(missing_ok=True)
            r = subprocess.run(["bash", str(script)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300,
                               env={**os.environ, "CALLS": str(calls), "FAIL": "", "FAILRC": "1", "FAILERR": ""})
            out = r.stdout + r.stderr
            if want:
                check("DOWN: archify-office" not in out and "asleep on demand: archify —" in out,
                      "2. an asleep container is «asleep on demand», never DOWN", out)
                check("DOWN: books-office" in out, "2. …and a crash beside it is still DOWN", out)
                check("containers: 1 up / 2 declared on" in out, "2. …and the asleep one leaves the declared-on count", out)
            else:
                check("DOWN: archify-office" in out and "asleep on demand" not in out
                      and "containers: 1 up / 3 declared on" in out,
                      "2. asleep_containers that cannot read: every container counted as before", out)
            check("END-REACHED" in out, "2. the status reaches its last line (%s)" % name, out)
    print("%d failed" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
