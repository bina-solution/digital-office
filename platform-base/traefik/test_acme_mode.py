"""The edge enforces acme.json's 600 itself, on every start — run by the gate that runs every plane's tests (G72).

traefik SKIPS its ACME resolver when acme.json is readable beyond its owner («permissions 660 for
/etc/traefik/acme.json are too open, please use 600»), and every https host then serves traefik's self-signed
default certificate: a browser warns, and the office's console cannot be opened. hooks/prepare sets 600, but only
on `dgo run`; a `dc up`, the apps screen, a restart and a reboot start the edge without it. Measured on Exampleu,
2026-11-28 (EXU-159): a recursive host ACL on the checkout (DGO-2608) had made the file an effective 660 under a
running edge, and the next recreate served the default certificate for 2¼ minutes.

So the edge's own entrypoint tightens the mode and then runs the image's entrypoint with the same command line.
This holds that: the entrypoint is there, and its script — run here with sh, against a file of the test's own and
a stand-in for the image's entrypoint — leaves 600 from 660, creates a missing file at 600, keeps a 600 file and a
symlink to one silently, starts the edge anyway when nothing can be done (its directory missing), and hands every
argument through whole.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

import yaml

COMPOSE = pathlib.Path(__file__).with_name("docker-compose.yml")
TARGET = "/etc/traefik/acme.json"
IMAGE_ENTRY = 'exec /entrypoint.sh "$$@"'


def entry_script(text):
    """The edge's entrypoint script as compose hands it to the container, or a problem."""
    svc = (yaml.safe_load(text).get("services") or {}).get("traefik-deployment")
    if not svc:
        return None, "no traefik-deployment service in " + str(COMPOSE)
    ep = svc.get("entrypoint")
    if not (isinstance(ep, list) and len(ep) == 4 and ep[:2] == ["/bin/sh", "-c"]):
        return None, f"the edge's entrypoint is {ep!r}, not [/bin/sh, -c, <script>, <name>]: nothing enforces 600"
    script = ep[2]
    if TARGET not in script:
        return None, f"the edge's entrypoint script never names {TARGET}"
    if not script.rstrip().endswith(IMAGE_ENTRY):
        return None, f"the edge's entrypoint script does not end with {IMAGE_ENTRY} (the image's own, same arguments)"
    if "$" in script.replace("$$", ""):
        return None, "the edge's entrypoint script has a lone $: compose would put a variable of its own there"
    return script.replace("$$", "$"), None  # compose's escape, as the container receives it


WANT = ["--providers.docker=true", "--log.level=INFO", "--entrypoints.x.address=:1 2"]  # one with a space


def run_case(script, start):
    """Run the script with sh against a file of our own; (mode after, stderr, the stand-in's arguments).
    start: a mode, None (no file), "link600" (a symlink to a 600 file), "nodir" (its directory is missing)."""
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "nodir" if start == "nodir" else "", "acme.json")
        stub = os.path.join(d, "entrypoint.sh")
        got = os.path.join(d, "args")
        pathlib.Path(stub).write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {got}\n')
        os.chmod(stub, 0o755)
        if isinstance(start, int):
            pathlib.Path(f).write_text("{}")
            os.chmod(f, start)
        elif start == "link600":
            real = os.path.join(d, "real.json")
            pathlib.Path(real).write_text("{}")
            os.chmod(real, 0o600)
            os.symlink(real, f)
        body = script.replace(TARGET, f).replace("/entrypoint.sh", stub)
        r = subprocess.run(["sh", "-c", body, "edge", *WANT], capture_output=True, text=True, timeout=20)
        mode = oct(os.stat(f).st_mode & 0o777)[2:] if os.path.exists(f) else None
        args = pathlib.Path(got).read_text().splitlines() if os.path.exists(got) else None
        return mode, r.stderr, args


def check(text):
    script, problem = entry_script(text)
    if problem:
        return [problem]
    problems = []
    cases = ((0o660, "660", "600"), (None, "a missing file", "600"), (0o600, "600", "600"),
             ("link600", "a symlink to a 600 file", "600"), ("nodir", "a missing directory", None))
    for start, say, want_mode in cases:
        mode, err, args = run_case(script, start)
        if mode != want_mode:
            problems.append(f"from {say}, the edge starts with acme.json at {mode}: traefik would skip ACME")
        if args != WANT:  # the edge starts, with its whole command line, whatever happened before
            problems.append(f"from {say}, the image's entrypoint got {args}, not {WANT}")
        if start == 0o660 and not ("was 660" in err and "now 600" in err):
            problems.append(f"tightening 660 does not say so in the edge's log: {err.strip()!r}")
        if start in (0o600, "link600") and err.strip():
            problems.append(f"from {say}, nothing to do, and yet the log says {err.strip()!r}")
    return problems


def selftest():
    good = COMPOSE.read_text(encoding="utf-8")
    assert check(good) == [], check(good)
    d = yaml.safe_load(good)
    ep = d["services"]["traefik-deployment"]
    # the file as it was before EXU-159: no entrypoint — the outage this exists for
    before = {**d, "services": {**d["services"], "traefik-deployment": {k: v for k, v in ep.items() if k != "entrypoint"}}}
    assert any("nothing enforces 600" in p for p in check(yaml.safe_dump(before))), check(yaml.safe_dump(before))
    # a guard that forgets the chmod: 660 stays 660
    nochmod = ep["entrypoint"][2].replace('  chmod 600 "$$f"\n', "")
    assert nochmod != ep["entrypoint"][2]
    lost = {**d, "services": {**d["services"], "traefik-deployment": {**ep, "entrypoint": ep["entrypoint"][:2] + [nochmod, "edge"]}}}
    assert any("from 660" in p for p in check(yaml.safe_dump(lost))), check(yaml.safe_dump(lost))
    # a guard that drops the arguments: the edge would start with none of its command line
    noargs = ep["entrypoint"][2].replace(IMAGE_ENTRY, "exec /entrypoint.sh")
    dropped = {**d, "services": {**d["services"], "traefik-deployment": {**ep, "entrypoint": ep["entrypoint"][:2] + [noargs, "edge"]}}}
    assert any("does not end with" in p for p in check(yaml.safe_dump(dropped))), check(yaml.safe_dump(dropped))
    # a $ compose would take as its own variable (it renders empty: the guard would chmod nothing)
    lone = ep["entrypoint"][2].replace('chmod 600 "$$f"', 'chmod 600 "$f"')
    assert lone != ep["entrypoint"][2]
    bad = {**d, "services": {**d["services"], "traefik-deployment": {**ep, "entrypoint": ep["entrypoint"][:2] + [lone, "edge"]}}}
    assert any("lone $" in p for p in check(yaml.safe_dump(bad))), check(yaml.safe_dump(bad))


if __name__ == "__main__":
    probe = subprocess.run(["sh", "-c", "stat -L -c %a /"], capture_output=True, text=True)
    if probe.returncode != 0:  # the image's busybox and GNU both have it; a BSD stat does not
        # a deliberate failure, never a silent pass: G72 knows no "not run" for this, and a guard that is not
        # checked must not read as checked
        print("FAIL: cannot check the edge's acme.json guard here: this host's stat has no -c (a BSD stat); the guard"
              " runs in the traefik image's busybox, so run this on Linux")
        sys.exit(1)
    selftest()
    problems = check(COMPOSE.read_text(encoding="utf-8"))
    for p in problems:
        print("FAIL:", p)
    if problems:
        sys.exit(1)
    print("ok: the edge starts with acme.json at 600 from 660, from a missing file, from 600 and through a symlink,"
          " starts anyway when nothing can be done, and keeps its whole command line (5 cases)")
