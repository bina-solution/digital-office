#!/usr/bin/env python3
"""test_disk_fault.py — a disk the kernel locked against writing, or counted an error on, is SAID: once, in both
languages, and ended when it is written again, also across a restart of the computer (DGO-4824).

The Dell, 2026-12-30 12:01: a write error locked its second disk, and only a build that failed told it. The mounts
below are that machine's own lines. No disk is broken here: the lines and the kernel's counts are handed to
_disk_faults(), and the notices service is a recorder in place of app._notify.

    python3 platform-base/machine/test_disk_fault.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["OFFICE_LOCALE_FILE"] = "/nonexistent/locale.json"       # the texts asserted here are the Hebrew office's
os.environ["POWER_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


# ── what the kernel says ──
ROOT = "6722 4871 8:2 / /host/root ro,relatime master:1 - ext4 /dev/sda2 rw"
EFI = ("9047 6722 8:1 / /host/root/boot/efi ro,relatime master:232 - vfat /dev/sda1 "
       "rw,fmask=0077,dmask=0077,codepage=437,iocharset=iso8859-1,shortname=mixed,errors=remount-ro")
DATA = "9048 6722 8:21 / /host/root/mnt/dgo-data ro,relatime master:228 - ext4 /dev/sdb5 "
BOOT, NOW, BEFORE = 1000.0, 5000.0, 500.0


def faults(options, errs=None):
    return app._disk_faults("\n".join((ROOT, EFI, DATA + options)), errs or {}, BOOT)


SIX = {"sdb5": (6, NOW)}
check(faults("rw,emergency_ro", SIX) == {"/mnt/dgo-data": (6, True)}, "the Dell's lines: its second disk is locked, 6 errors")
check(faults("rw,emergency_ro") == {"/mnt/dgo-data": (0, True)}, "locked, and no count to read: still said")
check(faults("ro,errors=remount-ro", SIX) == {"/mnt/dgo-data": (6, True)}, "an old kernel's `ro` with errors counted: locked")
check(faults("rw", SIX) == {"/mnt/dgo-data": (6, False)}, "a kernel that goes on saying `rw`: the errors alone tell it")
check(faults("rw", {"sdb5": (6, BEFORE)}) == {}, "errors from before the computer started, and it is written: nothing")
check(faults("ro") == {}, "a disk mounted read-only on purpose: nothing")
check(faults("rw,discard,errors=remount-ro,data=ordered") == {}, "`errors=remount-ro` among its options (WSL's): nothing")
check(faults("rw") == {}, "a sound disk: nothing (this container's own mounts are all read-only, and are not asked)")
check(isinstance(app._disk_faults(), dict), "this machine's own mounts and counts are read")

# ── said once, ended when it is written again ──
POSTS: list[dict] = []
UP = {"ok": True}
THERE = {"mounted": True}
BAD = {"/mnt/dgo-data": (6, True)}
app._notify = lambda method, url, body=None: UP["ok"] and (POSTS.append(body) or True)
app._get_json = lambda url: None                                     # an office with no board has no list to read


def look(found):
    POSTS.clear()
    app.fault_watch(found, lambda mount: THERE["mounted"])
    return [(p["source_id"], (p.get("meta") or {}).get("state")) for p in POSTS]


BOOTS = [1]
app._boot_id = lambda: f"boot-{BOOTS[0]}"


def restart():
    """The computer started again, and this container with it."""
    BOOTS[0] += 1
    app._fault_state["said"] = None


DATA_ID, ROOT_ID = "machine-fault-/mnt/dgo-data", "machine-fault-/"
check(look({}) == [], "no faulty disk: nothing said")
check(look(BAD) == [(DATA_ID, None)], "a locked disk: said")
p = POSTS[0]
check(p["level"] == "error" and p["title"] == "הדיסק /mnt/dgo-data ננעל לקריאה בלבד" and "6 שגיאות" in p["body"]
      and p["title_en"].startswith("The disk /mnt/dgo-data"), "it names the disk and the errors, in both languages")
check(look(BAD) == [], "still locked at the next look: not said again")
check(look({**BAD, "/": (1, False)}) == [(ROOT_ID, None)], "a second disk is said on its own")
check(POSTS[0]["title"] == "שגיאות בדיסק /", "and one not known to be locked is not called locked")
check(look(BAD) == [], "an errors-only disk that falls out of the look in the same start (a clock that jumped): not ended")
check(look({**BAD, "/": (2, True)}) == [(ROOT_ID, None)] and POSTS[0]["title"] == "הדיסק / ננעל לקריאה בלבד",
      "a disk said for its errors that is locked now: said again")
check(look(BAD) == [(ROOT_ID, "resolved")], "one written again: it alone is ended")

# ── the computer is restarted, and this container with it ──
restart()
check(look(BAD) == [], "a start while it is still locked: not said a second time")
restart()
THERE["mounted"] = False
check(look({}) == [], "a start that does not find the disk at all: its notice stays")
THERE["mounted"] = True
restart()
check(look({}) == [(DATA_ID, "resolved")], "a start that finds it repaired: ended")
restart()
check(look({}) == [], "and ended once")
look({"/": (1, False)})
restart()
check(look({}) == [(ROOT_ID, "resolved")], "errors alone, and a start without a new one: ended")

# ── the notices service is away ──
UP["ok"] = False
look(BAD)
UP["ok"] = True
check(look(BAD) == [(DATA_ID, None)], "nobody to tell at first: said at the next look")
UP["ok"] = False
look({})
UP["ok"] = True
check(look({}) == [(DATA_ID, "resolved")], "written again while the service is away: ended at the next look")
check(json.loads((app.POWER_DIR / app.FAULTS_FILE).read_text()) == {"said": {}}, "the file holds what is said now")

print()
print("FAILED: " + "; ".join(FAIL) if FAIL else "ALL PASSED")
sys.exit(1 if FAIL else 0)
