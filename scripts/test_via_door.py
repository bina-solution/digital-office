#!/usr/bin/env python3
"""test_via_door.py — `dgo via` asks the far office's JOB DOOR first, and its host shell only when the door is not the
way (scripts/via.py, DGO-1797 package 10). The link is stood in for: `_remote_json` (the door's calls through
scripts/remote.py) and `subprocess.run` (the Computers exec) are replaced, so what is proved is what via DOES with each
answer — never a live office.

    python3 scripts/test_via_door.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path

# the cases name Hebrew answers: on Windows python's own stdout is not UTF-8, and printing one would crash the test (G10)
for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError):
        _stream.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import via  # noqa: E402

fails = 0


def check(name, cond, got=None):
    global fails
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   got {got!r}"))
    fails += 0 if cond else 1


class Door:
    """A far office's door: what POST answers, how the job ends, and its log in pages."""

    def __init__(self, post=202, state="done", exit_code=0, log="", error=""):
        self.post, self.state, self.exit, self.log, self.error = post, state, exit_code, log.encode(), error
        self.calls = []

    def __call__(self, office, alias, path, method="GET", body=None, timeout=30):
        self.calls.append((method, path, body))
        if method == "POST":
            if self.post == 202:
                return 202, json.dumps({"ok": True, "data": {"id": "1762800000-0a1b2c3d", "state": "queued"}})
            return self.post, json.dumps({"ok": False, "error": self.error})
        if path.endswith("/log") or "/log?offset=" in path:
            off = int(path.rsplit("=", 1)[1])
            page = self.log[off:off + 7]                     # small pages, cut on whole characters as door.py cuts
            while page:
                try:
                    return 200, page.decode()
                except UnicodeDecodeError:
                    page = page[:-1]
            return 200, ""
        return 200, json.dumps({"ok": True, "data": {"state": self.state, "exit": self.exit}})


class Shell:
    """The Computers exec: what it answers when the host shell is asked."""

    def __init__(self, out=None):
        self.out = out if out is not None else {"code": 0, "stdout": "from the shell\n", "stderr": ""}
        self.asked = 0

    def __call__(self, call, capture_output=True, text=True, **kw):
        self.asked += 1
        self.call, self.input = call, kw.get("input")

        class P:
            stdout = json.dumps(self.out)
            stderr = ""
        return P()


def run(argv, door, shell, env=None):
    via._remote_json, via.subprocess.run = door, shell
    out, err = io.StringIO(), io.StringIO()
    old = dict(os.environ)
    os.environ.update(env or {})
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = via.main(argv)
    finally:
        os.environ.clear()
        os.environ.update(old)
    return rc, out.getvalue(), err.getvalue()


via.time.sleep = lambda s: None                              # no real waits in a test
PUBLISHED = {"hp-laptop", "vps1"}                              # the offices whose door this one sees
via._door_published = lambda office: office in PUBLISHED

d, s = Door(), Shell()
rc, out, err = run(["portable-ubuntu", "status"], d, s)
check("an office that publishes no door is never asked one: no call, straight to its host shell",
      d.calls == [] and s.asked == 1 and rc == 0, (d.calls, s.asked))

d, s = Door(log="args: status — בדיקה\n"), Shell()
rc, out, err = run(["hp-laptop", "status"], d, s)
check("a door that takes the verb runs it: its whole log, its exit, and no host shell asked",
      rc == 0 and out == "args: status — בדיקה\n" and s.asked == 0, (rc, out, s.asked))
check("…asked as the named job bbox with the words as typed",
      d.calls[0] == ("POST", "/api/door/jobs", {"name": "bbox", "args": {"verb": ["status"]}}), d.calls[0])

rc, out, err = run(["hp-laptop", "computers", "herd"], Door(state="failed", exit_code=3), Shell())
check("a job that failed there exits with its own code", rc == 3, rc)
rc, out, err = run(["hp-laptop", "status"], Door(state="timeout", exit_code=124), Shell())
check("a job stopped at its timeout there exits 124 and says so", rc == 124 and "timeout" in err, (rc, err))

for code, why in ((404, "no such route"), (403, "this office takes no jobs from macbook"),
                  (400, "is not one of the verbs")):
    d, s = Door(post=code, error=why), Shell()
    rc, out, err = run(["vps1", "link", "status"], d, s)
    check(f"a door that answers {code} is not the way: the host shell is asked, as before",
          rc == 0 and out == "from the shell\n" and s.asked == 1 and len(d.calls) == 1, (rc, out, s.asked, d.calls))

d, s = Door(), Shell()
rc, out, err = run(["vps1", "project-pln", "tasks", "list"], d, s)
check("a verb off the door's own list never costs a call to the door: straight to the host shell",
      d.calls == [] and s.asked == 1 and rc == 0, (d.calls, s.asked))

d, s = Door(), Shell()
rc, out, err = run(["vps1", "status"], d, s, env={"DGO_VIA_DOOR": "off"})
check("DGO_VIA_DOOR=off: the door is not asked", d.calls == [] and s.asked == 1, d.calls)
tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "via-door-put.txt"
tmp.write_text("x")
d, s = Door(), Shell()
rc, out, err = run(["vps1", "--put", str(tmp), "project-pln", "tasks", "attach", "DGO-1", str(tmp)], d, s)
tmp.unlink()
check("a call that carries files (--put) never goes to the door", d.calls == [] and s.asked == 1, d.calls)

# --stdin (DGO-3686): what is piped in is the verb's standard input there — the exec's `stdin`, sent on the link
# caller's own stdin, and in no argument of any process on the way
SECRET = '{"to": "0501234567", "text": "הודעה שאסור שתיקרא ברשימת התהליכים"}'
d, s = Door(), Shell()
old_stdin, sys.stdin = sys.stdin, io.StringIO(SECRET)
try:
    rc, out, err = run(["vps1", "--stdin", "status"], d, s)
finally:
    sys.stdin = old_stdin
sent = json.loads(s.input or "{}")
check("--stdin: what was piped in is the exec's stdin, and the command is the verb alone",
      rc == 0 and sent.get("stdin") == SECRET and sent.get("command") == via.pick("vps1") + via.WHERE + via.FAR + "status",
      (rc, sent))
found_by = re.search(r'-x "\$W/([\w.-]+)"', via.WHERE)         # the name WHERE finds the checkout by
check("…and the verb is run there by the very name the checkout was found by",
      bool(found_by) and via.FAR.endswith("./" + found_by.group(1) + " "), (via.FAR, found_by and found_by.group(1)))
check("…it is in no argument of the call through the link (the body goes in on that call's stdin)",
      s.call[-2:] == ["-d", "@-"] and not any("0501234567" in a or "--data-raw" in a for a in s.call), s.call)
check("…and a call that pipes something in never goes to the door, a door verb included", d.calls == [], d.calls)
# what is piped is the request's body, not an argument: the one-argument limit does not bind it (a screenshot's
# worth of text went through), the Computers app's own does; and it is read once
BIG = "x" * (300 << 10)
d, s = Door(), Shell()
old_stdin, sys.stdin = sys.stdin, io.StringIO(BIG)
try:
    rc, out, err = run(["vps1", "--stdin", "--stdin", "status"], d, s)
finally:
    sys.stdin = old_stdin
check("--stdin: 300 KiB piped in is sent whole — more than one argument carries — and a second --stdin sends it, not nothing",
      rc == 0 and json.loads(s.input or "{}").get("stdin") == BIG, (rc, err[:200], len(s.input or "")))
d, s = Door(), Shell()
old_stdin, sys.stdin = sys.stdin, io.StringIO("x" * (1 << 20))
try:
    rc, out, err = run(["vps1", "--stdin", "status"], d, s)
finally:
    sys.stdin = old_stdin
check("…and more than a command there takes as its standard input is refused here, in words, and nothing is sent",
      rc == 2 and "were piped in" in err and s.asked == 0, (rc, err[:200], s.asked))


class Terminal(io.StringIO):
    def isatty(self):
        return True


d, s = Door(), Shell()
old_stdin, sys.stdin = sys.stdin, Terminal("")
try:
    rc, out, err = run(["vps1", "--stdin", "status"], d, s)
finally:
    sys.stdin = old_stdin
check("--stdin with nothing piped in (a terminal) says so instead of waiting for a person to type",
      rc == 2 and "nothing is piped" in err and s.asked == 0, (rc, err[:200], s.asked))
d, s = Door(log="x\n"), Shell()
rc, out, err = run(["vps1", "status"], d, s)
check("without --stdin nothing changed: the door runs its verb, and a shell call carries its body as before",
      s.asked == 0 and len(d.calls) >= 1, (s.asked, d.calls))
d, s = Door(), Shell()
rc, out, err = run(["vps1", "project-pln", "tasks", "list"], d, s)
check("…the host shell's call keeps --data-raw and is given no stdin",
      s.input is None and s.call[-1].startswith("--data-raw="), (s.input, s.call[-1][:20]))

d = Door(post=403, error="this office takes no jobs from macbook")
s = Shell({"code": 255, "stdout": "", "stderr": "", "reason": "ssh: connect to host 172.18.0.1 port 22: Connection refused"})
rc, out, err = run(["hp-laptop", "status"], d, s)
check("neither a host shell nor a door: said in those words, with the door's own reason",
      rc == 255 and "has no host shell that answers, and no job door that runs this verb" in err
      and "takes no jobs from macbook" in err, (rc, err))

# Two offices on one machine (DGO-4022): Examplen's server lists Exampler's `computers` first, and `via examplen` ran in its
# checkout. The pick and WHERE run in a real shell, against a `docker` that answers as that server does.
import subprocess, tempfile  # noqa: E402,E401
with tempfile.TemporaryDirectory() as t:
    for o in ("exampler", "digital-office"):
        os.makedirs(f"{t}/{o}")
        Path(f"{t}/{o}/dgo").write_text("#!/bin/sh\n")              # the name WHERE finds a checkout by (cli-108)
        os.chmod(f"{t}/{o}/dgo", 0o755)
    os.makedirs(f"{t}/bin")
    Path(f"{t}/bin/docker").write_text(f"""#!/bin/sh
case "$*" in
  "ps -q --filter label=com.docker.compose.service=computers") echo c1; echo c2 ;;
  *Config.Env*c1) echo DGO_OFFICE_ID=exampler ;;
  *Config.Env*c2) echo DGO_OFFICE_ID=examplen ;;
  *working_dir*c1) echo {t}/exampler ;;
  *working_dir*c2) echo {t}/digital-office ;;
esac
""")
    os.chmod(f"{t}/bin/docker", 0o755)
    env = {**os.environ, "PATH": f"{t}/bin:" + os.environ.get("PATH", "")}
    def far(office):
        # Popen: run() above put a stand-in on subprocess.run (the module is via's own), and this is the real shell
        with subprocess.Popen(["sh", "-c", via.pick(office) + via.WHERE + "pwd"], env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            out, err = p.communicate(timeout=30)
        return out.strip(), err.strip()
    check("two offices on a machine: `via examplen` runs in Examplen's checkout, not in the one docker lists first",
          far("examplen") == (f"{t}/digital-office", ""), far("examplen"))
    check("…and `via exampler` in Exampler's", far("exampler") == (f"{t}/exampler", ""), far("exampler"))
    out, err = far("nosuch")
    check("…a word that is neither: the first, as before, and said on stderr (the step before refusing)",
          out == f"{t}/exampler" and "2 offices on this machine and none is nosuch" in err, (out, err))

print("via door: " + ("PASS" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
