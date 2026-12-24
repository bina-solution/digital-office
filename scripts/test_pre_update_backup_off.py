#!/usr/bin/env python3
"""test_pre_update_backup_off.py — the copy before an update is taken only where the office turned backups on.

    python3 scripts/test_pre_update_backup_off.py

WHY (DGO-4083). The owner, msg 7485: «יישום גיבויים צריך להיות ברירת מחדל כבוי … אם אני מתקין עכשיו לשכה חדשה, שלא
מתחיל לייצר לי גיבויים בלי שביקשתי». follow took scripts/pre-update-backup.py's copy before every take on every office,
and on the machine it copies: 10.9 GB filled Exampleu's disk (DGO-4061), 5.7 GB twice filled Examplen's (DGO-4088), and six
copies held 19 GB of vps1 (DGO-3664). What is held here, on the real script, in a temp checkout of its own (nothing of
the checkout that runs this is read or written; the archiver is a stub that only says it was reached):
  * backups_on reads the office's .env as lib.sh read_env_value does: the first DGO_BACKUPS line, quoted or bare with a
    trailing comment; only on/1/true/yes (any case) is on — no .env, no line, empty, off, or any other word is off;
  * take, while off: exit 2 (follow's «nothing to do», in an older follow.sh as in this one), the line that says why,
    and no copy — not one byte under data/backups/pre-update, and the archiver's inventory never asked; a copies
    folder it cannot read is said and still answers 2 (follow refuses a take on any other exit);
  * take, while on: past the switch to the copy itself (the archiver's inventory is asked);
  * take --dry-run is a question and is answered either way (the plan);
  * mark with no copy to mark: 0 and said while off (follow's «could not record» is for a copy that should be there),
    1 while on, as before.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

# the checks' names carry «» and Hebrew: UTF-8 out on every OS, as the script itself does (G10)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = HERE / "pre-update-backup.py"
fails = 0


def ok(name, cond, detail=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else f"\n     {detail}"))
    fails += 0 if cond else 1


tmp = pathlib.Path(tempfile.mkdtemp(prefix="pre-update-off-"))
try:
    # a checkout of its own: the script, a stub archiver beside it, one commit
    (tmp / "scripts").mkdir()
    shutil.copy2(SCRIPT, tmp / "scripts" / "pre-update-backup.py")
    (tmp / "scripts" / "deployment-archive.py").write_text(
        "print('[stub] the archiver was loaded')\n\n"
        "class Reached(Exception):\n    pass\n\n"
        "def installed_apps():\n    raise Reached('the archiver was asked for the apps')\n",
        encoding="utf-8")
    git = ["git", "-C", str(tmp), "-c", "user.name=t", "-c", "user.email=t@t.invalid"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
    head = subprocess.run(git[:3] + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    spec = importlib.util.spec_from_file_location("pre_update_backup", tmp / "scripts" / "pre-update-backup.py")
    M = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(M)
    env = tmp / ".env"
    copies = tmp / "data" / "backups" / "pre-update"

    def with_env(text):
        if text is None:
            env.unlink(missing_ok=True)
        else:
            env.write_text(text, encoding="utf-8")

    # ── backups_on: the .env line as lib.sh reads it ──
    cases = [
        (None, False, "no .env"),
        ("DGO_FOLLOW=main\n", False, "no DGO_BACKUPS line (a fresh office, every office until it says so)"),
        ("DGO_BACKUPS=\n", False, "empty (.env.ex's line)"),
        ("DGO_BACKUPS=off\n", False, "off"),
        ("DGO_BACKUPS=no\n", False, "no"),
        ("DGO_BACKUPS=onn\n", False, "a word that is not on"),
        ("# DGO_BACKUPS=on\n", False, "a comment is no line"),
        ("XDGO_BACKUPS=on\n", False, "another name ending in it"),
        ("DGO_BACKUPS=on\n", True, "on"),
        ("DGO_BACKUPS=ON\n", True, "ON"),
        ("DGO_BACKUPS=1\n", True, "1"),
        ("DGO_BACKUPS=true\n", True, "true"),
        ("DGO_BACKUPS=yes\n", True, "yes"),
        ("DGO_BACKUPS=on   # the owner, DGO-4083\n", True, "bare, with a trailing comment"),
        ("DGO_BACKUPS='on'\n", True, "single-quoted"),
        ('DGO_BACKUPS="on" # a comment after the quote\n', True, "double-quoted, a comment after it"),
        ('DGO_BACKUPS="on # inside"\n', False, "double-quoted, a # inside the quotes is part of the value"),
        ("DGO_BACKUPS=on#x\n", False, "a # with no space before it is part of the value, as lib.sh's ` #`"),
        ("DGO_BACKUPS=off\nDGO_BACKUPS=on\n", False, "the first line wins, as lib.sh's _env_raw"),
    ]
    for text, want, why in cases:
        with_env(text)
        ok(f"backups_on: {why} → {'on' if want else 'off'}", M.backups_on() is want, repr(text))

    def take(*args):
        # one stream, in the order written, as follow's pre_update_backup captures it (`> log 2>&1`)
        r = subprocess.run([sys.executable, str(tmp / "scripts" / "pre-update-backup.py"), "take",
                            "--commit", head, *args], cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding="utf-8", errors="replace")
        return r.returncode, r.stdout

    def nothing_written():
        return not copies.exists() or not any(copies.iterdir())

    # ── take, while off ──
    for text, why in ((None, "no .env"), ("DGO_BACKUPS=\n", "empty"), ("DGO_BACKUPS=off\n", "off")):
        with_env(text)
        rc, out = take()
        ok(f"take, off ({why}): exit 2, follow's «nothing to do»", rc == 2, out)
        ok(f"take, off ({why}): says backups are off and no copy is taken",
           "backups are off in this DGO" in out and "no copy taken" in out, out)
        ok(f"take, off ({why}): not a byte under data/backups/pre-update", nothing_written(), out)
        ok(f"take, off ({why}): the archiver is not even loaded (a broken one never stops a take)",
           "Reached" not in out and "archiver was loaded" not in out, out)
    with_env("DGO_BACKUPS=off\n")
    rc, out = take("--ref", head)
    ok("take --ref, off: exit 2 and no copy", rc == 2 and nothing_written(), out)

    rc, out = take("--dry-run")
    ok("take --dry-run, off: a question, still answered (the plan asks the archiver)", "Reached" in out, out)
    ok("take --dry-run, off: no copy", nothing_written(), out)
    with_env("DGO_BACKUPS=off\n")
    rc, out = take("--ref", head)

    # follow.sh reads the reason off the log: the last «[pre-update] » line (pre_update_backup, rc 0|2); "" when none,
    # so a run that printed nothing is a FAIL, never a crash that skips the checks after it
    def last_line(out):
        return ([ln for ln in out.splitlines() if ln.startswith("[pre-update] ")][-1:] or [""])[0]
    ok("take, off: follow's «backup:» line is the reason", "backups are off" in last_line(out), out)

    # ── take, while off: the copies an earlier take left still go by their retention ──
    import json, time  # noqa: E401,E402
    def copy(name, **man):
        d = copies / name
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"by": "pre-update-backup", **man}), encoding="utf-8")
        return d
    good = copy("20261222-000000", complete=True, created_ts=time.time() - 86400,
                artifacts={"db/x.sql.gz": {"kind": "database", "bytes": 10}})
    stale = copy("20261120-000000", complete=False, created_ts=time.time() - 30 * 86400)
    person = copies / "hand-made"
    person.mkdir()
    rc, out = take()
    ok("take, off, earlier copies: still exit 2, the reason the last line",
       rc == 2 and "backups are off" in last_line(out), out)
    ok("take, off, earlier copies: the retention removes what it no longer keeps (an incomplete copy, 30 days old)",
       not stale.exists(), out)
    ok("take, off, earlier copies: it keeps what it keeps, and never touches a folder it did not make",
       good.exists() and person.exists() and len(list(copies.iterdir())) == 2, out)
    shutil.rmtree(copies)

    # ── take, while off, a copies folder this user cannot read (root's, as on the Dell): still «off», never a refusal ──
    # follow refuses a take on any exit but 0|2 («no backup before the take»), so a prune that cannot list must not
    # turn a DGO with backups off into one that cannot update
    copies.mkdir(parents=True)
    copies.chmod(0o300)
    try:
        os.listdir(copies)
        readable = True              # root, a capability, or a filesystem without modes: the case cannot be made here
    except PermissionError:
        readable = False
    try:
        rc, out = (None, "") if readable else take()
    finally:
        copies.chmod(0o700)
    if readable:
        print("SKIP take, off, unreadable copies folder: this user reads it anyway")
    else:
        ok("take, off, unreadable copies folder: still exit 2 (the take goes on), the prune's failure said",
           rc == 2 and "could not be pruned" in out, f"rc {rc}: {out}")
        ok("take, off, unreadable copies folder: the reason is still follow's «backup:» line",
           "backups are off" in last_line(out), out)
    shutil.rmtree(copies)

    # ── take, while on: past the switch ──
    with_env("DGO_BACKUPS=on\n")
    rc, out = take()
    ok("take, on: past the switch to the copy (the archiver is asked for the apps)", "Reached" in out, f"rc {rc}: {out}")

    # ── mark: nothing to mark ──
    for text, want, why in (("DGO_BACKUPS=off\n", 0, "off: 0, said"), ("DGO_BACKUPS=on\n", 1, "on: 1, as before")):
        with_env(text)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            M.backup_root = lambda: copies
            rc = M.mark(head, False)
        ok(f"mark with no copy, {why}", rc == want and (want or "backups are off" in buf.getvalue()), buf.getvalue())
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
