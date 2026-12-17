"""governor.py — how the office's Android emulator is started, pinned and kept cool (DGO-1797, package 11).

The emulator becomes an app the owner sees and uses (DGO-1797: nothing started on the Dell's host by hand). Its
rules come from the workflow that ran it until now, android-install-check.yml, where they were measured:

  * HEAT: it starts only under 80°C, is PAUSED (SIGSTOP, never killed) at 85°C, resumed under 80°C, and STOPPED
    at 90°C. On 2026-11-09 a boot on two threads took the Dell from 83 to 92°C in 81 s and it switched itself off,
    the herd's only runner with it; on one core it climbs 81→91°C in 5 s and cools in 5 s.
  * ONE physical core: cpu0 and its hyperthread sibling (`thread_siblings_list`), two virtual cores inside it (0.2.1:
    one vCPU starved Android — see emulator_argv; qemu already filled both threads with the software GPU) — while
    nobody watches. A device somebody watches (an open display) runs on every core of the machine while it is cool
    (spread()), and goes back to its one core when the display closes or the package reaches 80°C. Its quota is 2
    cores (docker-compose.yml, held by the CPU budget's floor; the budget had scaled it to 1.13 on the Dell): spread,
    those 2 can be two physical cores — more heat than two threads of one — so it is the 75/80 °C rule here that
    holds the heat, and spread is where Android finds an idle core while somebody waits on it, not more cores.
  * x86_64 Android with its own arm64 translation, on KVM — on the machine's GPU where the display has one
    (`-gpu host`: start.sh gives Xvnc the render node, DGO-2871), else the software GPU (swiftshader_indirect). On the
    Dell, 2026-12-04: Settings scrolled at 4 fps with its median frame 550 ms on the software GPU (every frame the
    CPU's, its quota throttled in 100 of 100 periods), and at 50–54 fps with its median frame 22–24 ms on the Intel
    HD 5500, qemu 110–180 %, 69–73 °C.

Pure: no process is started here. The supervisor (server.py) reads the temperature, asks decide() what to do,
and signals the emulator; this file is what its tests hold.
"""
from __future__ import annotations

import glob
import os

START_BELOW = 80      # °C: the emulator starts only under this
PAUSE_AT = 85         # °C: SIGSTOP at or above this
RESUME_BELOW = 80     # °C: SIGCONT under this, after a pause
STOP_AT = 90          # °C: stopped at or above this, and it says why
DISK_FLOOR_GB = 20    # GB free on the office's disk: under it the device is stopped (the office keeps its room)

#: the states the screen shows (the design, §2(iii)): off, waiting at the door, booting, running, paused for heat —
#: and stopping: a running device asked to stop saves its quick-boot snapshot first (a minute at most), so its next
#: start takes seconds instead of the four minutes a cold boot took on the Dell (246 s, measured 2026-11-11)
OFF, WAITING, BOOTING, RUNNING, PAUSED, STOPPING = "off", "waiting", "booting", "running", "paused", "stopping"
SAVE_S = 120          # s: what a stop waits for the snapshot to be saved before it kills the emulator
IDLE_STOP_MIN = 20    # min: a device nobody watches or uses for this long stops by itself (0: never)
SPREAD_BELOW = 75     # °C: a watched device is given every core under this; it goes back to one at START_BELOW

#: what the device draws with: the machine's GPU (through the display's DRI3, start.sh) or the CPU
GPUS = ("host", "swiftshader_indirect")


def package_temp(root: str = "/sys/class/thermal") -> int | None:
    """The CPU package's temperature in °C (the x86_pkg_temp zone), or None where the machine says nothing — a
    machine that cannot be read is never taken as cool."""
    for zone in sorted(glob.glob(os.path.join(root, "thermal_zone*"))):
        try:
            with open(os.path.join(zone, "type"), encoding="utf-8") as f:
                if f.read().strip() != "x86_pkg_temp":
                    continue
            with open(os.path.join(zone, "temp"), encoding="utf-8") as f:
                return int(f.read().strip()) // 1000
        except (OSError, ValueError):
            continue
    return None


def decide(temp: int | None, state: str) -> str | None:
    """What to do now: "stop", "pause", "resume", "wait" (do not start yet) — or None, nothing to do.

    `state` is the emulator's: WAITING (asked for, not started), BOOTING or RUNNING (going), PAUSED (stopped by
    heat), OFF. An unreadable temperature holds a start and pauses nothing that runs: the hardware's own limit
    still stands, and a reading that comes back resumes the rule."""
    if state in (OFF, STOPPING):            # a stopping device is the supervisor's to finish (Supervisor.tick)
        return None
    if state == WAITING:
        return "wait" if temp is None or temp >= START_BELOW else "start"
    if temp is None:
        return None
    if temp >= STOP_AT:
        return "stop"
    if state in (BOOTING, RUNNING) and temp >= PAUSE_AT:
        return "pause"
    if state == PAUSED and temp < RESUME_BELOW:
        return "resume"
    return None


def spread(viewers: int, temp: int | None, state: str, wide: bool) -> bool:
    """Whether the device runs on every core of the machine (True) or on its one physical core (False), `wide` being
    where it runs now. Every core only while somebody watches it (an open display) and it is going (booting or
    running) and cool: given under SPREAD_BELOW, kept until START_BELOW — the line under which it may start at all —
    so a package near 80 °C does not move it back and forth every turn. An unreadable temperature is never cool."""
    if viewers <= 0 or state not in (BOOTING, RUNNING) or temp is None or temp >= START_BELOW:
        return False
    return wide or temp < SPREAD_BELOW


def cpu_set(said: str) -> set[int]:
    """`0,2` / `0-3` / `0-1,4` (taskset's, sysfs's and compose's way of saying cores) as a set; empty when unreadable."""
    out: set[int] = set()
    try:
        for part in (said or "").split(","):
            if not part.strip():
                continue
            lo, _, hi = part.partition("-")
            out.update(range(int(lo), int(hi or lo) + 1))
    except ValueError:
        return set()
    return out


def machine_cpus() -> str:
    """The cores this container may use, as taskset says them (`0,1,2,3`); "" where the machine does not say
    (macOS): a device there is never spread."""
    try:
        return ",".join(str(c) for c in sorted(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return ""


def pinned_cpus(root: str = "/sys/devices/system/cpu") -> str:
    """cpu0 and its hyperthread sibling (`0,4` or `0-1`), as taskset -c and compose `cpuset` take it; "0" when the
    machine does not say."""
    try:
        with open(os.path.join(root, "cpu0", "topology", "thread_siblings_list"), encoding="utf-8") as f:
            said = f.read().strip()
    except OSError:
        return "0"
    return said if said and all(c in "0123456789,-" for c in said) else "0"


def emulator_argv(avd: str, memory_mb: int, partition_mb: int, gpu: str = "swiftshader_indirect") -> list[str]:
    """The emulator's command line: the workflow's flags, with a window — the screen shows it through VNC, so no
    -no-window here (DISPLAY is the app's Xvnc). QUICK BOOT, not -no-snapshot: a stop asked of a running device saves
    the snapshot (`adb emu kill`, Supervisor.stop) and the next start loads it in seconds; a device that was killed
    (the heat's 90 °C, an exit) saved nothing, and the emulator, which loads only a snapshot a clean exit wrote, boots
    it cold. TWO vCPUs: the pin (taskset on cpu0 and its hyperthread sibling — one physical core) caps qemu at two
    hardware threads whatever the guest's core count, and the software GPU already filled both on one vCPU (qemu 183 %,
    70–72 °C; on two vCPUs 100–190 %, 72–73 °C, the dell 2026-11-13) — the heat rule stays the guard. On ONE vCPU Android 35's composer (priority -3, the
    software GPU) starves system_server until Android's own watchdog kills it, and the phone sits on «Pixel is
    starting…» (measured on the dell 2026-11-13: watchdog 05:41Z, ANRs, no home screen after 17 min). `gpu`: one of
    GPUS — anything else is the software GPU, which runs everywhere."""
    return ["emulator", "-avd", avd, "-no-audio", "-no-boot-anim", "-gpu", gpu if gpu in GPUS else GPUS[-1],
            "-cores", "2", "-memory", str(int(memory_mb)), "-partition-size", str(int(partition_mb))]
