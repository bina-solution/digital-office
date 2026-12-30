#!/usr/bin/env python3
"""test_disk_host_drive.py — the disk notice says the Windows drive under the VM when it is the emptier (DGO-3095, 7.5).
On the HP, 2026-12-10 07:10, data/power/host.json had C: at 9.9 GB free of 511 (98 %) while the VM's own disk read
811 GB free (16 %), and disk_watch, which read the VM's disk only, said nothing. Now the emptier of the two is said,
under the one «machine-disk» notice, and C:'s recovery closes it. host.json and the notice door are fakes; no docker.
    python3 platform-base/machine/test_disk_host_drive.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# The texts asserted here are Hebrew: pin the office's language so the test reads the same on an English
# office too (locale.json is mounted read-only at /registry since DGO-3313), whatever its `active` says.
os.environ["OFFICE_LOCALE_FILE"] = "/nonexistent/locale.json"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []
VHDX = "C:\\Users\\user\\AppData\\Local\\Packages\\CanonicalGroupLimited.Ubuntu_79rhkp1fndgsc\\LocalState\\ext4.vhdx"


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def host(c_free, c_total=510888243200, age=60, vhdx=VHDX):
    """host.json as the Windows keepalive writes it (the HP's own figures of 07:10)."""
    return {"updated_at": int(time.time()) - age, "os": "windows", "mem_total": 16805117952, "mem_free": 974467072,
            "c_free": c_free, "c_total": c_total, "vhdx_path": vhdx, "vhdx_sparse": True}


def tick(doc, vm_percent=16.0, open_rows=()):
    """One disk_watch over a VM disk at vm_percent and this host.json → the notice calls it made."""
    sent = []
    app._power_read = lambda name: doc if name == "host.json" else None
    app._disk_usage = lambda root: {"percent": vm_percent, "free": int((100 - vm_percent) * (10 << 30))}
    app._notify = lambda method, url, body=None: sent.append((method, url, body)) or True
    app._get_json = lambda url: {"notifications": list(open_rows)}
    app.disk_watch()
    return sent


app._disk_alarm_state["over"] = False
sent = tick(host(9864105984))
said = sent[0][2] if sent else {}
check(len(sent) == 1 and said.get("level") == "error", f"C: at 98 % under a VM at 16 %: one error notice (got {sent})")
check("כונן C: של Windows" in said.get("title", "") and "98%" in said.get("title", ""),
      f"…named for the Windows drive, with its percent (title {said.get('title')!r})")
check("9.2 GB" in said.get("body", "") and "WSL" in said.get("body", ""),
      f"…its free GB, and why the VM looks free (body {said.get('body')!r})")
check(said.get("source_id") == "machine-disk", "…under the one machine-disk id")

check(tick(host(9864105984)) == [], "still full on the next tick: nothing posted again (a transition, not a schedule)")
sent = tick(host(255444121600), open_rows=[{"id": 7, "source_id": "machine-disk", "is_read": False}])
check(sent == [("POST", f"{app.NOTIFY_URL}/7/read", None)], f"C: back to 50 %: its notice is closed (got {sent})")

app._disk_alarm_state["over"] = False
check(len(tick(host(9864105984))) == 1, "C: full again: its notice opens")
check(tick(host(9864105984, age=1200), open_rows=[{"id": 8, "source_id": "machine-disk", "is_read": False}]) == []
      and app._disk_alarm_state["over"], "…and a stale fact of C: while it is open closes nothing: unknown is no recovery")
check(tick(host(255444121600), open_rows=[{"id": 8, "source_id": "machine-disk", "is_read": False}])
      == [("POST", f"{app.NOTIFY_URL}/8/read", None)], "…the next fresh fact, C: at 50 %, closes it")

OPEN9 = [{"id": 9, "source_id": "machine-disk", "is_read": False}]
check(len(tick(host(9864105984))) == 1, "C: full: open")
check(tick(host(9864105984, vhdx="D:\\WSL\\ext4.vhdx"), open_rows=OPEN9) == [("POST", f"{app.NOTIFY_URL}/9/read", None)],
      "…a FRESH fact whose .vhdx is on D: is no longer C:'s case: closed, never held open for good")
check(len(tick(host(9864105984))) == 1, "C: full again: open")
check(tick(host(9864105984, age=1200), vm_percent=95.0) == [] and app._disk_alarm_state["c"],
      "…the VM's own disk full too while C:'s fact is stale: nothing new, and C: is still what holds it")
check(tick(host(9864105984, age=1200), open_rows=OPEN9) == [],
      "…the VM's disk recovers, C:'s fact still stale: not closed (C: may still be full)")
check(tick(host(255444121600), open_rows=OPEN9) == [("POST", f"{app.NOTIFY_URL}/9/read", None)],
      "…C:'s next fresh fact at 50 % closes it")

sent = tick(host(76633236480))
check(len(sent) == 1 and sent[0][2]["level"] == "warn" and "כמחצית" in sent[0][2]["body"]
      and "מתפנה לבד" not in sent[0][2]["body"],
      f"C: at 85 %: a warning, saying a delete inside gives back about half (got {sent})")
app._disk_alarm_state.update(over=False, c=False)

check(tick(host(9864105984, age=1200)) == [], "a host fact older than 15 min is no measurement: nothing said for C:")
check(tick(host(9864105984, vhdx="D:\\WSL\\ext4.vhdx")) == [],
      "the VM's disk on D:: host.json's C: figures are not its drive, nothing said for them")
check(len(tick(host(9864105984, vhdx="\\\\?\\C:\\WSL\\ext4.vhdx"))) == 1, "a \\\\?\\C: path is C:")
app._disk_alarm_state.update(over=False, c=False)
check(len(tick(host(9864105984, vhdx="c:\\WSL\\ext4.vhdx"))) == 1, "a lowercase c: is C:")
app._disk_alarm_state.update(over=False, c=False)

sent = tick(host(255444121600), vm_percent=95.0)
check(len(sent) == 1 and sent[0][2]["title"].startswith("הדיסק של המנוע"),
      "the VM's own disk the emptier: the engine's notice, as before")
app._disk_alarm_state["over"] = False

# DGO-4812: C: is over the 80 % at its best, so its notice was open for good and 2026-12-30's fall to 0 was never said
G = 1 << 30
app._disk_alarm_state.update(over=False, c=False, step=0)
check(len(tick(host(48 * G))) == 1, "C: with 48 GB of 476 free (90 %): its notice opens")
check(tick(host(24 * G)) == [], "…24 GB: over no step, nothing said again")
sent = tick(host(19 * G))
check(len(sent) == 1 and sent[0][2]["level"] == "error" and "19.0 GB" in sent[0][2]["body"]
      and sent[0][2]["source_id"] == "machine-disk-1" and "machine-disk" in sent[0][2]["resolves"]
      and "machine-disk-1" not in sent[0][2]["resolves"],
      f"…19 GB: said again with the new figure, under an id the phones have not rung, ending the one before (got {sent})")
check(tick(host(18 * G)) == [] and tick(host(21 * G)) == [] and tick(host(19 * G)) == [],
      "…hovering around 20 GB does not repeat it")
check(len(tick(host(9 * G))) == 1 and len(tick(host(4 * G))) == 1 and len(tick(host(1 * G))) == 1,
      "…and again under 10, under 5 and under 2 GB")
check(tick(host(1 * G, age=1200), vm_percent=95.0) == [] and tick(host(1 * G)) == [],
      "…a stale fact in between, with the VM's own disk full: C:'s step is kept, nothing repeats")
check(tick(host(31 * G)) == [] and len(tick(host(19 * G))) == 1,
      "…cleaned to 31 GB and full again: under 20 GB is said again, with no recovery in between")
check(len(tick(host(1 * G))) == 1, "…a fall through several steps in one tick is said once")
tick(host(31 * G))
refused = []
app._notify = lambda method, url, body=None: refused.append(body) and False
app.disk_watch.__globals__["_power_read"] = lambda name: host(9 * G) if name == "host.json" else None
app.disk_watch()
check(len(refused) == 1 and len(tick(host(9 * G))) == 1 and tick(host(9 * G)) == [],
      "…a notice the notices service refused is said at the next tick, once")
sent = tick(host(238 * G), open_rows=[{"id": 9, "source_id": "machine-disk-2", "is_read": False}])
check(sent == [("POST", f"{app.NOTIFY_URL}/9/read", None)] and app._disk_alarm_state["step"] == 0,
      f"…C: at 50 % closes it and forgets the steps (got {sent})")

check(app.disk_alarm(93, 5 << 30)["title"] == "הדיסק של המנוע כמעט מלא — 93%",
      "disk_alarm with no drive (/api/disk/probe) words it as before")
check(app.disk_alarm(85, 30 << 30)["body"] == "נשארו 30.0 GB פנויים (הסף 80%). מה שמתפנה לבד: images שאינן בשימוש "
      "ומטמון בנייה (dgo status מראה כמה).", "…its warning too, word for word")
print(f"test_disk_host_drive: {len(FAIL)} failing")
sys.exit(1 if FAIL else 0)
