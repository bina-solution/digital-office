#!/usr/bin/env python3
"""branch_gates.py — a gate that goes red on this DGO's branch is an item the same night, not on the day a version is cut
(DGO-4760).

    python3 scripts/branch_gates.py              # run the fast gates on the branch as committed, and open the item
    python3 scripts/branch_gates.py --dry        # the same run: prints the item, opens nothing, keeps nothing
    python3 scripts/branch_gates.py install      # every night at 03:40, on this machine (systemd, as the checkout's owner)
    python3 scripts/branch_gates.py uninstall

WHY. The hosted proof runs on a branch when it is pushed, and an office's branch is pushed with a version alone. On
2026-12-29, 300 commits after the last one, the early gates of 0.4.9 found 13 red, and six more that evening: each from
another commit, none said by anything, and every one of them would have stopped the version on its day.

WHAT IT DOES. A clean work tree of HEAD (never the checkout itself: what sessions have open in it is not the branch),
`gates.sh --fast` in it at the lowest weight, and the tree is removed. A gate red now and not in the last run is one item
for the whole night: each gate, its own lines, and the commits since the last run that touched a file it names. A gate that
stays red is not said again; one that passes is forgotten, so the next time is new. A lane that did not reach its end proves
nothing about any gate, and is itself said once. A night whose item could not be opened keeps nothing, and the next one
says it.

WHERE. Only where somebody ran `install`: the DGO whose branch many sessions commit to. No run of a DGO installs it, so
a client's server never runs 87 gates. The tree is in the owner's cache folder, outside the checkout: a gate that somebody
runs on the checkout meanwhile would read it as the DGO's own files. What is kept is in `.state/branch-gates/`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

for stream in (sys.stdout, sys.stderr):              # it prints Hebrew: a Windows console would die on it (G10)
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
UNIT = "dgo-branch-gates"
LANE = "gates.sh"                                    # the lane itself, when it did not reach its end
LIMIT_S = 4 * 3600                                   # 7 min on the Dell, far more here at load 100; the gates' own lock is in it
RED = re.compile(r"^  (SELF-TEST )?FAIL  (\S+)  \(\d+ s\)")
END = re.compile(r"^gates: \d+ s in all")
NAMED = re.compile(r"^gates: \d+ FAILING — (.+?)(?: — the \w+ lane.*)?$")
PATH = re.compile(r"[\w.@+-]+(?:/[\w.@+-]+)+")


def git(root: Path, *a: str) -> str:
    r = subprocess.run(["git", "-c", "core.quotePath=false", "-C", str(root), *a],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(a[:3])}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def reds(log: str) -> dict | None:
    """{what is red, as the lane's last line names it: its own lines}, or None when the lane did not reach its end. A name is
    a gate, `<gate>:self-test`, `<gate>:self-test-ignored` or `gates-registry`."""
    out, name, done = {}, None, False
    lines = log.splitlines()
    for line in lines:
        m, named = RED.match(line), NAMED.match(line)
        done = done or bool(END.match(line))
        if m:
            name = m[2] + (":self-test" if m[1] else "")
            out.setdefault(name, [])
        elif named:                                  # the lane's own list: nothing red is lost to the form of its line
            for n in named[1].split():
                gate = n.split(":")[0]
                out.setdefault(n, [ln.strip() for ln in lines if f" {gate} " in ln and " PASS " not in ln and ln != line][:4])
        elif name and line.startswith("      "):
            out[name].append(line[6:].rstrip())
        else:
            name = None
    return out if done else None


def again(name: str) -> str:
    """The command that asks one red again."""
    gate, _, test = name.partition(":")
    if gate == "gates-registry":
        return "bash scripts/ci/gates.sh --verify-ci"
    if gate == LANE:
        return "python3 scripts/branch_gates.py --dry"
    return f"python3 scripts/refactor/{gate}.py{' --self-test' if test else ''}"


def touched(root: Path, lines: list, since: str, head: str) -> list:
    """The commits of since..head that touched a file these lines name, newest first, at most four."""
    named = sorted({m for ln in lines for m in PATH.findall(ln) if (root / m).is_file()})[:40]
    if not named or not since:
        return []
    try:
        return git(root, "log", "-n", "4", "--format=%h %s", f"{since}..{head}", "--", *named).splitlines()
    except RuntimeError:                             # the last run's commit is gone (a rewritten branch)
        return []


def item(root: Path, new: dict, since: str, head: str, branch: str) -> tuple:
    """(name, text) of the one item of a night."""
    n = len(new)
    if list(new) == [LANE]:
        name = f"באג: הריצה הלילית של השערים על {branch} לא הגיעה לסופה"
        text = [f"הקומיט: {head[:9]}. בלי סוף אין תשובה על אף שער, ולכן שער שהאדים לא ייאמר עד שזה יתוקן."]
    else:
        name = f"באג: {'שער אדום אחד' if n == 1 else f'{n} שערים אדומים'} בענף {branch}: {', '.join(sorted(new))}"
        text = [f"הריצה הלילית של השערים המהירים על {branch}, בקומיט {head[:9]}"
                + (f". הריצה הקודמת הייתה על {since[:9]}." if since else "."), "",
                "שער אדום עוצר את הגרסה הבאה. התיקון הוא בקוד שהשער מסמן, ולא בשער."]
    for gate in sorted(new):
        lines = [ln for ln in new[gate] if ln.strip()]
        text += ["", f"**{gate}**", "", "```", *(ln[:240] for ln in lines[:12]), "```"]
        by = touched(root, lines, since, head)
        text += ["", "הקומיטים שנגעו בקבצים האלה מאז הריצה הקודמת:", *(f"- {c[:160]}" for c in by)] if by else []
        text += ["", f"לבדיקה חוזרת: `{again(gate)}`"]
    return name[:240], "\n".join(text) + "\n"


def run_lane(tree: Path, limit: int = LIMIT_S) -> str:
    """The fast lane's whole log, at the lowest weight, ended with everything it started when it passes its limit."""
    low = ["nice", "-n", "19"] + (["ionice", "-c3"] if shutil.which("ionice") else [])
    # never in the DGO's one heavy slot: it builds nothing, and at this weight it would keep every build waiting behind it
    # for its hour. The gates' own lock stays: two gate runs side by side are what took the HP's memory (gates-lock.sh).
    p = subprocess.Popen([*low, "bash", "scripts/ci/gates.sh", "--fast"], cwd=tree, stdin=subprocess.DEVNULL, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                         env={**os.environ, "DGO_GATES_HEAVY": "off"}, start_new_session=True)
    try:
        return p.communicate(timeout=limit)[0]
    except BaseException as err:
        os.killpg(p.pid, signal.SIGKILL)
        said = p.communicate()[0]
        if isinstance(err, subprocess.TimeoutExpired):
            return said
        raise


def clear(root: Path, tree: Path) -> None:
    """The tree and its registration, in whatever state a killed run left them: by this path alone, never a prune."""
    try:
        git(root, "worktree", "remove", "--force", "--force", str(tree))
    except RuntimeError:
        pass                                         # not registered, or registered with no folder: `add -f -f` takes it over
    shutil.rmtree(tree, ignore_errors=True)


def open_item(root: Path, name: str, text: str) -> bool:
    """True once it is in Projects, or in the outbox that sends it there."""
    tasks = [str(root / "dgo"), "project-pln", "tasks"]
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as f:
        f.write(text)
    try:                                             # longer than ./dgo waits on its own lock: a cut one may still land
        r = subprocess.run([*tasks, "new", "DGO", name, "--comment", f"@{f.name}"], cwd=root, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=2700)
        print((r.stdout + r.stderr).strip()[-600:])
        ref = re.search(r"\bDGO-\d+\b", r.stdout)
        if r.returncode == 0 and ref:
            subprocess.run([*tasks, "label", ref[0], "באג"], cwd=root, capture_output=True, timeout=2700)
        return r.returncode == 0
    except subprocess.TimeoutExpired:
        print("branch-gates: Projects did not answer in 45 minutes")
        return False
    finally:
        os.unlink(f.name)


def night(root: Path, dry: bool = False, cache: Path | None = None) -> int:
    import fcntl                                     # not on Windows, where nothing installs this
    if os.geteuid() != root.stat().st_uid:           # what another user leaves here, the owner's nights could not replace
        print(f"branch-gates: run it as the checkout's owner: sudo -u {root.owner()} python3 {root}/scripts/branch_gates.py")
        return 1
    kept = root / ".state" / "branch-gates"
    kept.mkdir(parents=True, exist_ok=True)
    with open(kept / "lock", "w") as mine:
        try:
            fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("branch-gates: another run is on its way")
            return 1
        return one_run(root, dry, kept, cache or Path.home() / ".cache" / UNIT)


def one_run(root: Path, dry: bool, kept: Path, cache: Path) -> int:
    last = kept / "last.json"
    try:
        state = json.loads(last.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    since, was = state.get("commit", ""), state.get("red", [])
    head, branch = git(root, "rev-parse", "HEAD"), git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if head == since and LANE not in was and not dry:
        print(f"branch-gates: {branch} has not moved since {head[:9]}")
        return 0
    cache.mkdir(parents=True, exist_ok=True)
    tree = cache / hashlib.sha256(str(root).encode()).hexdigest()[:12]      # one for each checkout of this owner
    clear(root, tree)
    git(root, "worktree", "add", "--force", "--force", "--detach", str(tree), head)
    try:
        log = run_lane(tree)
    finally:
        clear(root, tree)
    (kept / "last.log").write_text(log, encoding="utf-8")
    found = reds(log)
    red = {LANE: log.splitlines()[-12:]} if found is None else found
    new = {g: lines for g, lines in red.items() if g not in was}
    print(f"branch-gates: {branch} {head[:9]}: {len(red)} red, {len(new)} of them new{': ' + ', '.join(sorted(new)) if new else ''}")
    if new:
        name, text = item(root, new, since, head, branch)
        if dry:
            print(f"\n{name}\n\n{text}")
        elif not open_item(root, name, text):
            return 1                                 # nothing kept: the next night finds them new again
    if not dry:
        if found is None:                            # no word on any gate: what was known stays, from the same commit
            keep = {"commit": since, "red": sorted({*was, LANE})}
        else:
            keep = {"commit": head, "red": sorted(red)}
        fresh = last.with_suffix(".new")
        fresh.write_text(json.dumps({"at": dt.datetime.now().astimezone().isoformat(timespec="minutes"), **keep},
                                    ensure_ascii=False) + "\n", encoding="utf-8")
        fresh.replace(last)
    return 0


def units(root: Path, owner: str) -> tuple:
    """The service and the timer, as text (the path quoted and its % doubled, as progress.py's)."""
    at = str(root).replace("%", "%%")
    svc = ["[Unit]", "Description=DGO: the fast gates on this DGO's branch, every night (scripts/branch_gates.py)",
           "After=docker.service", "", "[Service]", "Type=oneshot", f"User={owner}", f"WorkingDirectory=-{at}",
           f'ExecStart=/usr/bin/env python3 "{at}/scripts/branch_gates.py"', "Nice=19", "TimeoutStartSec=6h"]
    tim = ["[Unit]", "Description=DGO: the branch's gates, every night at 03:40 (scripts/branch_gates.py)", "", "[Timer]",
           "OnCalendar=*-*-* 03:40:00", "Persistent=false", "", "[Install]", "WantedBy=timers.target"]
    return "\n".join(svc) + "\n", "\n".join(tim) + "\n"


def timer(root: Path, on: bool) -> int:
    if not Path("/run/systemd/system").is_dir():
        print("branch-gates: this host has no systemd")
        return 1
    sys.path.insert(0, str(root / "scripts"))
    import office_unit
    d = Path("/etc/systemd/system")
    unit = office_unit.name(UNIT, root, d)
    sudo = [] if os.geteuid() == 0 else ["sudo", "-n"]
    files = dict(zip((f"{unit}.service", f"{unit}.timer"), units(root, root.owner())))
    if on:
        steps = [(["tee", str(d / f)], body) for f, body in files.items()]
        steps += [(["systemctl", "daemon-reload"], None), (["systemctl", "enable", "--now", f"{unit}.timer"], None)]
    else:
        steps = [(["systemctl", "disable", "--now", f"{unit}.timer"], None), (["rm", "-f", *(str(d / f) for f in files)], None),
                 (["systemctl", "daemon-reload"], None)]
    for cmd, body in steps:
        r = subprocess.run(sudo + cmd, input=body, text=True, capture_output=True)
        if r.returncode != 0:
            print(f"branch-gates: `{' '.join(cmd[:4])}` failed: {r.stderr.strip()[:200]}")
            return 1
    print(f"branch-gates: {unit}.timer {'installed — every night at 03:40' if on else 'removed'}")
    return 0


def main(argv: list) -> int:
    p = argparse.ArgumentParser(description="the fast gates on this DGO's branch, every night (DGO-4760)")
    p.add_argument("verb", nargs="?", choices=["run", "install", "uninstall"], default="run")
    p.add_argument("--dry", action="store_true", help="print the item, open nothing and keep nothing")
    a = p.parse_args(argv)
    return night(ROOT, a.dry) if a.verb == "run" else timer(ROOT, a.verb == "install")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
