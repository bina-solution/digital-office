#!/usr/bin/env python3
"""film.py — the phone's film, shot by a script (DGO-3686).

The film is two halves side by side: the phone's own screen, recorded on the device, and this office's panel
(panel.html) — every command that was run here and what it really answered, each at the second it happened.
This file is the director. It runs on an office of the herd, the one the business is run from, and drives both:

    the device   the office's Android device (apps/android-emulator) on the machine that runs it, reached through
                 this office's Computers (`dgo computers exec <id>`) and the device's own door. What a person does
                 with a finger is an `input tap` on the words `uiautomator` reads off the screen: no coordinate
                 is written in this file.
    the office   `dgo phone …`, `dgo via <hub> link join invite …`, `dgo azaria …`, typed as a person or Azaria
                 types them, and timed.

    film.py shoot --host <computer id> --apk <file on that machine> --fresh [--name phone-emu] [--only <shot>…]
    film.py cut   --host <computer id>          the studio lays the halves side by side: <work>/film.mp4
    film.py look  --host <computer id>          what is written on the phone's screen now, with its tap points
    film.py tap   --host <computer id> <words>  one tap on those words (a dry run's finger), then look

What it never does: it shows no invite (the panel says one was made; from the moment it is typed the cut covers
the phone's whole screen to the end of that shot, and the shot ends only when no field is left on the screen),
prints no password (the owner's is made here, kept in <work>/owner.pw, mode 600), types nothing into a field
that does not verifiably hold the cursor, and films no business data — the device is a test device with a
made-up owner. `shoot` refuses a device that already holds the app unless `--fresh` says its DGO may be wiped
(the app is uninstalled; nothing is removed on the hub).

The work folder is ci-artifacts/phone-film/ (not in git): film.json, the pictures, owner.pw, film.mp4.
Exit: 0 done · 1 a step did not happen (what the screen said is printed) · 2 usage.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import html
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DGO = os.path.join(REPO, "dgo")
PKG = "il.co.digitaloffice.app"
STUDIO = "/work/projects/phone-film"        # the film's folder inside the studio (kolnoa)
LEAD = 1.8                                   # the recorder already rolls this long when its start call returns
NODE, ATTR = re.compile(r"<node [^>]*>"), re.compile(r'([\w-]+)="([^"]*)"')
BOX = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
FIELDS = ("EditText", "AutoCompleteTextView")   # what a person types into, by its class's last word: whatever
#                                              page or app drew it (a password field is one by its own attribute)
REFUSED = "@@door-refused@@"                 # written by the device's machine when the device's door refused a line
MARKS = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c"))   # direction marks Android wraps a name in
PIECE = 40                                   # letters in one `input text`: about 2 a second on the Dell's phone
STALL = "isn't responding"                   # Android's own dialog: the device is starved, not the app's words

# What runs first in every script sent to the device's machine: its folder there, the device and the studio by
# what docker calls them on that office, and the door client this office carried over (device.py).
PRE = r'''set -u
W="$HOME/.cache/phone-film"; mkdir -p "$W"
emu="$(docker ps --format '{{.Names}}' | grep -m1 '^android-emulator-' || true)"
studio="$(docker ps --format '{{.Names}}' | grep -m1 '^kolnoa-' || true)"
[ -n "$emu" ] || { echo "no Android device runs on this machine (apps/android-emulator)" >&2; exit 4; }
ip="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$emu" | cut -d' ' -f1)"
door() { ANDROID_DEVICE_DOOR="http://${ip}:8080" python3 "$W/device.py" "$@"; }
'''


class Stop(Exception):
    """A step that did not happen: the message is what a person reads."""


class Refused(Stop):
    """The device's door refused a line (the device asleep, busy, gone): the line did not run."""


class Busy(Stop):
    """A recorder that is not this shot's already runs on the device: it is not this shot's to end."""


class Host:
    """The machine the device runs on, through this office's Computers. One script a call, read to its end."""

    def __init__(self, computer: str):
        self.computer = computer

    def sh(self, script: str, timeout: int = 120) -> str:
        for last in (False, False, True):
            got = subprocess.run([DGO, "computers", "exec", self.computer, "--timeout", str(timeout), "--stdin",
                                  "--", "bash -s"], input=PRE + script + "\n", capture_output=True, text=True,
                                 timeout=timeout + 120)
            if got.returncode == 0:
                return got.stdout
            said = (got.stderr or got.stdout or "").strip()
            # A machine whose SSH never answered ran nothing, so the same script may be sent again (a busy
            # machine does that). One that went silent in the middle may have run it: that is never repeated.
            if last or not ("banner exchange" in said or "port 22 timed out" in said):
                raise Stop(f"the device's machine answered {got.returncode}: "
                           + " | ".join(said.splitlines()[-3:])[:400])
            time.sleep(15)
        raise Stop("unreachable")

    def carry(self, path: str, into: str = "", name: str = "") -> None:
        """One file of this office to the machine's film folder, and from there into the studio's when asked."""
        name = name or os.path.basename(path)
        with open(path, "rb") as f:
            b64 = base64.encodebytes(f.read()).decode()
        script = f"base64 -d > \"$W/{name}\" <<'B64'\n{b64}B64\n"
        if into:
            script += f'docker exec "$studio" mkdir -p {into} && docker cp "$W/{name}" "$studio:{into}/{name}"\n'
        self.sh(script, 180)

    def fetch(self, there: str, here: str, step_mb: int = 3) -> int:
        """A file of the studio back to this office, a few MB a call, its sha256 compared at the end."""
        head = self.sh(f'docker cp "$studio:{there}" "$W/fetch.bin" && stat -c %s "$W/fetch.bin" && '
                       f'sha256sum "$W/fetch.bin" | cut -d" " -f1', 180).split()
        size, want = int(head[-2]), head[-1]
        digest = hashlib.sha256()
        with open(here, "wb") as out:
            for i in range(0, size, step_mb << 20):
                part = self.sh(f'dd if="$W/fetch.bin" bs=1M skip={i >> 20} count={step_mb} status=none | base64 -w0',
                               240)
                chunk = base64.b64decode("".join(part.split()))
                digest.update(chunk)
                out.write(chunk)
        self.sh('rm -f "$W/fetch.bin"')
        if digest.hexdigest() != want:
            raise Stop(f"{there} arrived different: sha256 {digest.hexdigest()[:12]} for {want[:12]}")
        return size


class Device:
    """The Android device, through its door. `sh` is a shell line on it; the rest is a finger and a pair of eyes."""

    def __init__(self, host: Host, say=lambda text: print(text, flush=True)):   # said when it happens: a log that
        #                                    held its lines back showed a stalled shot as a silent one
        self.host, self.say, self.stalls, self.again = host, say, 0, 0
        self.held = 0                            # letters in the field that has the cursor, at the last reading
        self.refused, self.blind = 0, False      # readings the door refused; a machine that reports no pressure
        self.size = (720, 1600)                  # the screen, as `wm size` says it (shoot reads it)
        self.fields: list[tuple[int, int, int, int]] = []   # the boxes of the fields on the last screen read
        self.cursor: tuple[int, int, int, int] | None = None   # the one of them that holds the cursor, if any

    def rest(self, pkg: str, limit: int = 300) -> float:
        """After an install: Android compiles the app's code now rather than under its first screens (a store's
        install does that by itself; a file's leaves it for a night on the charger), and the device is left
        until it has finished what an install leaves it doing. Its one-minute load when let go is the answer."""
        self.sh(f"(nohup cmd package compile -m speed -f {pkg} >/dev/null 2>&1 &)")
        end, load = time.time() + limit, 99.0
        while time.time() < end:
            got = self.sh("pgrep -f 'package compil[e]' >/dev/null && echo compiling; cut -d' ' -f1 /proc/loadavg")
            nums = re.findall(r"^\d+\.\d+$", got, re.M)
            load = float(nums[-1]) if nums else load
            if "compiling" not in got and load < 3:
                break
            time.sleep(8)
        return load

    def open(self, pkg: str, tries: int = 4) -> None:
        """Open an app as a tap on its icon does, and see its process live. Android kills a process that has not
        started in ten seconds («start timeout», read in the log of a starved device): the tap is given again,
        as a person gives it, and counted."""
        for n in range(tries):
            got = self.sh(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; sleep 14; "
                          f"pidof {pkg} >/dev/null && echo alive")
            if "alive" in got:
                self.again += n
                return
        raise Stop(f"{pkg} did not start in {tries} tries")

    def sh(self, line: str, timeout: int = 60) -> str:
        """A shell line on the device. Its own exit is the line's business (`pidof` answers 1 for «not
        running»); a line the device's DOOR refused is a step that did not happen — a tap, a key or a typing
        that was refused used to count as done. The door's sentence is never printed: it repeats the line, and
        a line may hold what was typed."""
        out = self.host.sh(f"door shell \"$(cat <<'LINE'\n{line}\nLINE\n)\" 2>\"$W/door.err\"; "
                           f"grep -q '^device: ' \"$W/door.err\" && echo '{REFUSED}'; rm -f \"$W/door.err\"; true",
                           timeout + 60)
        if REFUSED in out:
            raise Refused("the device's door refused a command (its sentence is not printed: it repeats the line)")
        return out

    def room(self, limit: float = 40.0, wait: int = 900) -> dict:
        """The device's machine, before a shot: its memory pressure (the share of the last ten seconds in which
        something waited for memory) and its load. A phone filmed on a machine that is out of memory is filmed
        stalling — measured: at 100% the device's own door timed out, at 14% it worked. So a shot waits for
        room, writes down the numbers it began at, and stops when room never comes."""
        end = time.time() + wait
        while True:
            got = self.host.sh("sed -n 1p /proc/pressure/memory 2>/dev/null; cut -d' ' -f1 /proc/loadavg")
            pressure = re.search(r"avg10=([\d.]+)", got)
            load = re.findall(r"^[\d.]+$", got, re.M)
            now = {"memory_pressure": float(pressure.group(1)) if pressure else None,
                   "load": float(load[-1]) if load else None}
            if now["memory_pressure"] is None:
                if not self.blind:               # said once: a shot that began unmeasured is not one that had room
                    self.blind = True
                    self.say("   this machine reports no memory pressure (/proc/pressure/memory): unmeasured")
                return now
            if now["memory_pressure"] <= limit:
                return now
            if time.time() > end:
                raise Stop(f"the device's machine has no room: memory pressure {now['memory_pressure']}% "
                           f"(the limit is {limit:g}%), load {now['load']} — nothing was filmed")
            self.say(f"   the device's machine is short of memory ({now['memory_pressure']}%): waiting for room")
            time.sleep(20)

    def screen(self) -> list[tuple[str, bool, tuple[int, int, int, int], str]]:
        """Everything written on the screen: (words, can it be pressed, its box, whose window). The fields a
        person types into are kept apart, by their boxes alone (`self.fields`): what was typed into one — a
        password, an invite — is never among the words, so it cannot reach a log or an error's sentence."""
        # the last reading is taken away first: a dump that fails (a device that is not idle) left the earlier
        # screen's file in place, and the script went on reading a screen that was no longer there
        # — and a dump that never ends (a device too starved to come idle) is ended, so one reading costs at
        # most its forty seconds and the step's own limit decides, not the device
        # — and the reading is removed once read: it holds a field's text, which this script drops and the
        # device should not keep
        try:
            xml = self.sh("rm -f /sdcard/Download/w.xml; timeout 40 uiautomator dump /sdcard/Download/w.xml "
                          ">/dev/null 2>&1; cat /sdcard/Download/w.xml 2>/dev/null; rm -f /sdcard/Download/w.xml; "
                          "true")
        except Refused:
            # a reading the door refused is an empty reading, counted: `wait` says how many when its words
            # never come, so a refusal is not taken for an empty screen
            self.refused, xml = self.refused + 1, ""
        out, self.fields, self.cursor, self.held = [], [], None, 0
        for tag in NODE.findall(xml):
            n = dict(ATTR.findall(tag))
            at = BOX.fullmatch(n.get("bounds", ""))
            if not at:
                continue
            box = tuple(int(v) for v in at.groups())
            if n.get("class", "").endswith(FIELDS) or n.get("password") == "true":
                if box[2] > box[0] and box[3] > box[1]:
                    self.fields.append(box)
                    if n.get("focused") == "true":
                        self.cursor = box
                        self.held = len(html.unescape(n.get("text") or ""))     # how many letters, never which
                continue
            words = html.unescape(n.get("text") or n.get("content-desc") or "").translate(MARKS).strip()
            if words:
                out.append((words, n.get("clickable") == "true", box, n.get("package", "")))
        return out

    def look(self) -> list:
        """The screen, with Android's «isn't responding» answered «Wait» and counted: a starved device is said
        in the film's numbers, not hidden, and never taken for the app's own screen."""
        for _ in range(8):
            seen = self.screen()
            # Android's question is the system's own window, and on Android 15 the reading holds nothing of it
            # (uiautomator: «null root node») — nor of the app under it. So a screen that could not be read is
            # asked of the window manager: is the question the window in front, and where is it.
            hit = [s[2] for s in seen if s[0] == "Wait"] if any(STALL in s[0] for s in seen) else []
            if not seen:
                try:
                    front = self.sh("dumpsys window windows 2>/dev/null | grep -A 60 'Window #.*Application Not "
                                    "Responding' | grep -m1 -oE ' frame=\\[[0-9]+,[0-9]+\\]\\[[0-9]+,[0-9]+\\]'; "
                                    "true")
                except Refused:                  # the same door that refused the reading: counted with it
                    self.refused, front = self.refused + 1, ""
                at = BOX.search(front)
                if at:
                    # «Wait» is the question's last row: 0.83 of the way down its frame (measured on the
                    # dialog itself — frame 656…1022, the row's middle at 960)
                    x1, y1, x2, y2 = (int(v) for v in at.groups())
                    row = int(y1 + (y2 - y1) * 0.83)
                    hit = [(x1, row - 1, x2, row + 1)]
            if not hit and not any(STALL in s[0] for s in seen):
                return seen
            self.stalls += 1
            self.say(f"   the device stalled (Android asked whether to wait): waiting — {self.stalls}")
            if hit:
                self.press(hit[0])
            time.sleep(6)
        raise Stop("the device stays stalled: Android keeps asking whether to wait for the app")

    @staticmethod
    def pick(seen: list, words: str, anywhere: bool = False):
        """The thing those words name: said exactly, else something pressable that holds them, else anything.
        Only what has a place on the screen: a page lists what is scrolled away too, with an empty box — unless
        `anywhere` asks whether the page holds the words at all."""
        there = [s for s in seen if anywhere or (s[2][2] > s[2][0] and s[2][3] > s[2][1])]
        for rule in (lambda s: s[0] == words, lambda s: words in s[0] and s[1], lambda s: words in s[0]):
            hit = [s for s in there if rule(s)]
            if hit:
                return hit[0]
        return None

    def press(self, box) -> None:
        self.sh(f"input tap {(box[0] + box[2]) // 2} {(box[1] + box[3]) // 2}")

    def wait(self, words: str, limit: int = 120, anywhere: bool = False):
        """Until the words are on the screen. What IS written there is the error when they never come."""
        end, seen = time.time() + limit, []
        while True:
            seen = self.look()
            hit = self.pick(seen, words, anywhere)
            if hit:
                return hit
            if time.time() > end:
                raise Stop(f"«{words}» never came in {limit} s; the screen says: "
                           + (" · ".join(s[0][:40] for s in seen[:14]) or "(nothing could be read)")
                           + (f" — the device's door refused {self.refused} readings" if self.refused else ""))
            time.sleep(2)

    def tap(self, words: str, limit: int = 120):
        hit = self.wait(words, limit)
        self.press(hit[2])
        return hit

    def reach(self, words: str, low: float = 0.85, tries: int = 10):
        """Scroll the page, as a thumb does, until the words stand clear of the screen's edges — above `low` of
        its height (the bar of actions; the keyboard when it is up). A row half under an edge has a box and
        takes no tap (seen on the terms' checkbox)."""
        w, h = self.size
        for _ in range(tries):
            hit = self.pick(self.look(), words)
            if hit and h * 0.14 < (hit[2][1] + hit[2][3]) / 2 < h * low:
                return hit
            self.sh(f"input swipe {w // 2} {int(h * (low - 0.1))} {w // 2} {int(h * (low - 0.42))} 350")
            time.sleep(1.5)
        raise Stop(f"«{words}» never came onto the screen by scrolling")

    def type(self, text: str) -> None:
        """Letters into the field that has the cursor. `input text` knows no other alphabet, and this file types
        only what it made itself — a name, an address, a password, an invite."""
        if not re.fullmatch(r"[A-Za-z0-9@._:+/=-]+", text):
            raise Stop("a text the device's keyboard verb cannot type")
        # The device's door ends a command after 60 s, and says nothing of it: of an invite's 475 letters 109 had
        # arrived, and the page called it «not a code» (measured, 2026-12-23). So a long text goes in pieces, and
        # each is counted in its field before the next.
        if len(text) <= PIECE:
            self.sh(f"input text {text}")
            return
        for at in range(0, len(text), PIECE):
            piece, there = text[at:at + PIECE], at + len(text[at:at + PIECE])
            self.sh(f"input text {piece}")
            for _ in range(8):
                self.look()
                if self.held >= there:
                    break
                time.sleep(2)
            if self.held != there:
                raise Stop(f"{self.held} letters stand in the field where {there} were typed, of {len(text)}")

    def down(self) -> None:
        """The keyboard, put away: BACK closes it and nothing else while it is up, and is not sent when it is not."""
        if "mInputShown=true" in self.sh("dumpsys input_method | grep -o 'mInputShown=[a-z]*' | head -1"):
            self.sh("input keyevent KEYCODE_BACK")
            time.sleep(1.5)

    def focus(self, label: str, low: float = 0.58) -> tuple[int, int, int, int]:
        """Put the cursor in a field, by the words written over it; its box is the answer. The field is the first
        one that starts under those words — and where the page names no field (its label is the way in), the
        words themselves. The keyboard takes its time to attach, and letters sent before it has are lost: two of
        five arrived when typed two seconds after the tap, all of them after five (measured on the device).
        `low`: how far down the words may stand — a page with nothing to scroll keeps them where they are."""
        hit = self.reach(label, low=low)
        box = next((b for b in sorted(self.fields, key=lambda b: b[1]) if b[1] >= hit[2][1]), hit[2])
        self.press(box)
        for _ in range(10):
            if "mInputShown=true" in self.sh("dumpsys input_method | grep -o 'mInputShown=[a-z]*' | head -1"):
                break
            time.sleep(1)
        else:
            raise Stop(f"the keyboard never came for «{label}»: nothing was typed")
        time.sleep(4)
        # The screen is read again, with the keyboard up. A tap that did not land leaves the cursor where it
        # was — in another field, where a password would be typed in clear — and a page that moved under the
        # keyboard has its field somewhere else than where it was measured. So the field that HAS the cursor
        # must be the one under these words, and its box as it stands now is the answer. Anything else stops
        # before a letter is sent.
        seen = self.look()
        if self.cursor is None:
            raise Stop(f"no field holds the cursor after the tap on «{label}»: nothing was typed")
        again = self.pick(seen, label)
        if again:
            want = next((b for b in sorted(self.fields, key=lambda b: b[1]) if b[1] >= again[2][1]), None)
            if want != self.cursor:
                raise Stop(f"the cursor is in another field than the one under «{label}»: nothing was typed")
        return self.cursor

    def fill(self, label: str, text: str) -> None:
        self.focus(label)
        self.type(text)

    def under(self, title: str, words: str, limit: int = 60, before: tuple = ()):
        """The thing those words name that stands first under a title: a card's own button, among its twins —
        and above the first of the titles in `before` that stands lower, so a row that does not have the words
        is not answered with the next row's. Where a thing stands is its middle: a row's button may begin a few
        points above the row's title (measured: 675 and 680), and still belongs to that row."""
        end = time.time() + limit
        while True:
            seen = self.look()
            top = self.pick(seen, title)
            rows = [s for s in (self.pick(seen, b) for b in before) if s and top and s[2][1] > top[2][1]]
            floor = min((s[2][1] for s in rows), default=10 ** 6)
            below = sorted((s for s in seen if top and s[0] == words and s[2][3] > s[2][1]
                            and top[2][1] <= (s[2][1] + s[2][3]) / 2 < floor), key=lambda s: s[2][1])
            if below:
                return below[0]
            if time.time() > end:
                raise Stop(f"«{words}» under «{title}» never came in {limit} s")
            time.sleep(2)

    def roll(self, take: str) -> None:
        """Start the device's recorder on a take. A recorder that already runs is somebody else's: nothing is
        started, and nothing of theirs is ended."""
        got = self.sh(f"if pidof screenrecord >/dev/null; then echo busy; exit 0; fi; "
                      f"mkdir -p /sdcard/Download/film; rm -f /sdcard/Download/film/{take}.mp4; "
                      f"(nohup screenrecord --time-limit 0 --bit-rate 4000000 /sdcard/Download/film/{take}.mp4 "
                      f">/dev/null 2>&1 &); sleep 1.5; pidof screenrecord >/dev/null && echo rolling")
        if "busy" in got:
            raise Busy("a recording already runs on the device, and it is not this shot's: nothing was started")
        if "rolling" not in got:
            raise Stop("the device's recorder did not start")

    def wrap(self, take: str, keep: str = "") -> float:
        """End the recording. A take that is kept goes into the studio and takes the shot's name there only
        once the studio has measured it: its length is the answer. One that is not kept is copied nowhere.
        Either way the take is then removed from the device, from the device's container, from this machine's
        film folder and from the studio — it is the phone's screen with no cover on it. A recorder that would
        not end is ended hard, and its file is not a clip."""
        got = self.host.sh(
            f'take="{take}"; keep="{keep}"\n'
            "still=\"$(door shell 'pkill -INT screenrecord; i=0; while pidof screenrecord >/dev/null && "
            "[ $i -lt 60 ]; do sleep 0.5; i=$((i+1)); done; pidof screenrecord >/dev/null && echo still; true')\"\n"
            "case \"$still\" in *still*) door shell 'pkill -KILL screenrecord; true' >/dev/null; keep=\"\"; "
            "echo 'the recorder did not end: its file is not a clip';; esac\n"
            'if [ -n "$keep" ]; then\n'
            '  docker exec "$emu" adb pull "/sdcard/Download/film/$take.mp4" "/tmp/$take.mp4" >/dev/null \\\n'
            '  && docker cp "$emu:/tmp/$take.mp4" "$W/$take.mp4" \\\n'
            f'  && docker exec "$studio" mkdir -p {STUDIO} \\\n'
            f'  && docker cp "$W/$take.mp4" "$studio:{STUDIO}/$take.mp4" \\\n'
            f'  && len="$(docker exec "$studio" ffprobe -v error -show_entries format=duration -of csv=p=0 '
            f'{STUDIO}/$take.mp4)" \\\n'
            f'  && docker exec "$studio" mv {STUDIO}/$take.mp4 {STUDIO}/$keep.mp4 \\\n'
            '  && echo "length $len"\n'
            'fi\n'
            'door shell "rm -f /sdcard/Download/film/$take.mp4; true" >/dev/null 2>&1\n'
            'docker exec "$emu" rm -f "/tmp/$take.mp4"\n'
            'rm -f "$W/$take.mp4"\n'
            f'[ -z "$studio" ] || docker exec "$studio" rm -f {STUDIO}/$take.mp4\n'
            "true", 300)
        if not keep:
            return 0.0
        length = re.search(r"^length ([\d.]+)\s*$", got, re.M)
        if not length:
            raise Stop(f"the clip of {keep} did not reach the studio: "
                       + " | ".join(got.strip().splitlines()[-2:])[-200:])
        return float(length.group(1))


class Film:
    """What happened, written down as it happens: film.json is the panel's only source."""

    def __init__(self, work: str, host: Host, dev: Device, doc: dict):
        self.work, self.host, self.dev, self.doc = work, host, dev, doc
        self.cur, self.t0, self.box = None, 0.0, {}

    def save(self) -> None:
        with open(os.path.join(self.work, "film.json"), "w", encoding="utf-8") as f:
            json.dump(self.doc, f, ensure_ascii=False, indent=1)

    @contextlib.contextmanager
    def shot(self, sid: str, title: str, speed: float = 1):
        """One shot: the device records from here to the end of the block, as a TAKE. Only a take whose shot
        happened becomes the shot's clip in the studio and its lines in film.json, the two together: a shot
        shot again that failed used to leave its new clip under the earlier take's times and covers, and the
        cut laid one on the other. A take that is not kept is removed wherever it lay."""
        old = [s for s in self.doc["shots"] if s["id"] == sid]
        n = old[0]["n"] if old else len(self.doc["shots"]) + 1
        name, take = f"shot-{n:02d}", f"take-{n:02d}"
        print(f"== shot {n} {sid} — {title}", flush=True)
        host = self.dev.room()
        self.t0 = time.time()
        self.cur = {"n": n, "id": sid, "title": title, "clip": name + ".mp4", "speed": speed, "events": [],
                    "host": host}
        ok, mine = False, False
        try:
            try:
                self.dev.roll(take)
            except Busy:
                raise                            # somebody else's recorder: not this shot's to end
            except Exception:
                mine = True                      # ours may have started after all: it is ended and removed below
                raise
            mine = True
            self.t0 = time.time() - LEAD
            yield self
            ok = bool(self.cur["events"])
        finally:
            end = time.time()
            if mine:
                try:
                    self.cur["clip_s"] = self.dev.wrap(take, name if ok else "")
                except Stop as e:
                    if ok:
                        raise
                    # the step that failed is what a person must read; the take's own trouble is said beside it
                    self.dev.say(f"   and its take was not put away: {e}")
            self.cur["dur"] = round(end - self.t0, 2)
            self.cur["stalls"] = self.dev.stalls
        if not ok:
            raise Stop(f"shot {sid} wrote nothing down")
        self.doc["shots"] = sorted([s for s in self.doc["shots"] if s["id"] != sid] + [self.cur], key=lambda s: s["n"])
        self.save()
        print(f"   {self.cur['dur']} s, {len(self.cur['events'])} moments", flush=True)

    def mark(self, kind: str, text: str) -> None:
        self.cur["events"].append({"t": round(time.time() - self.t0, 2), "kind": kind, "text": text})

    def say(self, text: str) -> None:
        self.mark("say", text)

    def fact(self, text: str) -> None:
        self.mark("fact", text)

    def office(self, argv: list[str], show: str = "", keep: int = 5, hide: bool = False, stdin: str | None = None,
               timeout: int = 240) -> tuple[str, float]:
        """A command on this office, as typed: on the panel when it starts, its answer when it comes."""
        self.mark("cmd", show or shlex.join(["dgo"] + argv))     # quoted as a shell takes it: a message is one word
        began = time.time()
        got = subprocess.run([DGO] + argv, input=stdin, capture_output=True, text=True, timeout=timeout)
        took = time.time() - began
        out = (got.stdout + got.stderr).strip()
        lines = [ln.rstrip()[:110] for ln in out.splitlines() if ln.strip()][-keep:]
        said = "(לא מוצג)" if hide else "\n".join(lines)
        self.mark("out", f"{said}\n{took:.1f} שניות" + ("" if got.returncode == 0 else f" · יציאה {got.returncode}"))
        if got.returncode != 0 and not hide:
            raise Stop(f"{shlex.join(argv)} answered {got.returncode}: {out[-300:]}")
        return out, took

    def pic(self, path: str) -> None:
        """A picture this office received, onto the panel."""
        name = f"pic-{self.cur['n']:02d}-{len(self.cur['events']):02d}.png"
        keep = os.path.join(self.work, name)
        with open(path, "rb") as src, open(keep, "wb") as dst:
            dst.write(src.read())
        self.host.carry(keep, STUDIO)
        self.mark("pic", name)

    def cover(self, box) -> None:
        """From now to the end of this shot's clip, the cut covers this box of the phone's screen. A cover is
        never taken off inside a shot: the two halves of the film are aligned to about a second, the recorder's
        own start is not measured, and a cover that ended a moment early would show what it was put there for."""
        self.cur.setdefault("masks", []).append({"from": round(time.time() - self.t0, 2), "box": list(box)})


# ---- the shots -----------------------------------------------------------------------------------------------
# Each is one thing a person does. The order is the film; `--only` shoots some again on a device that stands
# where the earlier ones left it.

def install(f: Film, a) -> None:
    with f.shot("install", "מתקינים: קובץ אחד", speed=a.wait_speed):
        f.say(f"{f.doc['apk']['name']} · {f.doc['apk']['size']} · בלי חנות ובלי חשבון")
        f.dev.sh("input keyevent KEYCODE_HOME")
        f.mark("cmd", f"adb install -r {f.doc['apk']['name']}")   # what the device's door runs for its install
        began = time.time()
        said = f.host.sh(f'door put "{a.apk}" >/dev/null && door install "{os.path.basename(a.apk)}"', 500)
        if "Success" not in said:
            raise Stop("the device did not install the file: " + said.strip()[-200:])
        f.doc["numbers"]["install_s"] = round(time.time() - began, 1)
        f.mark("out", f"Success\n{f.doc['numbers']['install_s']} שניות")
        f.say("הטלפון מסיים את ההתקנה")
        f.doc["numbers"]["rest_load"] = f.dev.rest(PKG)


def first(f: Film, a) -> None:
    with f.shot("first", "פותחים בפעם הראשונה", speed=a.setup_speed):
        f.say("פותחים את היישום")               # by Android's launch verb, not a finger on the icon: said as it is
        began = time.time()
        f.dev.open(PKG)
        f.dev.tap("Allow", 240)                 # Android's own question: may it show its notification
        f.dev.wait("ברוכים הבאים ללשכה", 300)    # the DGO is up: its first screen makes the owner
        f.doc["numbers"]["first_open_s"] = round(time.time() - began)
        f.doc["numbers"]["opened_again"] = f.dev.again
        f.fact(f"מהפתיחה ועד שהלשכה עומדת: {f.doc['numbers']['first_open_s']} שניות")


def owner(f: Film, a) -> None:
    with f.shot("owner", "בוחרים בעלים", speed=a.setup_speed):
        f.say("שם משתמש וסיסמה. הם נשארים בטלפון")
        f.dev.wait("ברוכים הבאים ללשכה", 300)
        with open(os.path.join(f.work, "owner.pw"), encoding="utf-8") as pw:
            secret = pw.read().strip()
        f.dev.fill("שם משתמש", "owner")
        f.dev.fill("סיסמה", secret)
        f.dev.fill("שוב הסיסמה", secret)
        f.dev.sh("input keyevent KEYCODE_ENTER")
        f.dev.wait("ברוכים הבאים ללשכה הדיגיטלית", 180)
        f.fact("יש בעלים. הסיסמה לא מוצגת בסרט ולא נשמרת בו")


def wizard(f: Film, a) -> None:
    with f.shot("wizard", "חמישה שלבים קצרים", speed=a.setup_speed):
        f.say("תנאי שימוש, שם וסימן ללשכה, ומה מותקן")
        f.dev.tap("הבא")
        f.dev.wait("קראתי ואני מקבל", 60, anywhere=True)        # step 2: the terms, their checkbox under the fold
        f.dev.press(f.dev.reach("קראתי ואני מקבל")[2])
        f.dev.tap("הבא")
        f.dev.wait("שם הלשכה", 60, anywhere=True)               # step 3: the DGO's name, animal and colour
        f.dev.tap("הבא")
        f.dev.tap("המשך בלי יישומים", 90)                       # step 4: nothing to choose — the core is in the file
        f.fact("אין מה להוריד: יישומי הליבה כבר בתוך הקובץ")
        f.dev.tap("אל הלשכה", 120)
        f.dev.wait("ניהול יישומים", 120)
        time.sleep(2)


def inside(f: Film, a) -> None:
    with f.shot("inside", "מה יש בפנים"):
        f.say("לשכה שלמה בתוך יישום אחד: בלי שרת, בלי מכונה וירטואלית")
        said = [re.search(r"(\d+) יישומים ·", s[0]) for s in f.dev.look()]
        count = next((m.group(1) for m in said if m), "")
        f.dev.tap("תפריט")
        f.dev.wait("שירותי ליבה", 40)
        if count:
            f.fact(f"{count} יישומים ב-{f.doc['apk']['size']}: המסוף, הרחבת הלשכה, הטלפון ושירותי הליבה")
        f.fact("n8n, INDOX ודואר אינם ליבה, ואינם בקובץ")
        time.sleep(4)
        f.dev.tap("התפריט: מלא, או פס של סמלים", 20)
        time.sleep(2)


def join(f: Film, a) -> None:
    with f.shot("join", "מצטרפים לעדר", speed=a.setup_speed):
        f.say("הלשכה המארחת יוצרת הזמנה: לטלפון הזה בלבד, לפעם אחת")
        out, _ = f.office(["via", a.hub, "link", "join", "invite", a.name], hide=True)
        invite = re.search(r"DGOJOIN1:[A-Za-z0-9+/=_.-]+", out)
        if not invite:
            raise Stop("the hub made no invite (its answer is not printed: it may hold one)")
        try:
            f.say("בטלפון: «הרחבת הלשכה». סורקים קוד, או מדביקים אותו")
            f.dev.press(f.dev.under("הרחבת הלשכה", "פתח")[2])
            # the phone's own screen (DGO-3799): a scan, an address, or a code pasted — the camera of a test device
            # sees no other screen, so this film pastes
            f.dev.wait("חיבור הטלפון לעדר", 90)
            f.dev.press(f.dev.reach("יש לי קוד להדבקה")[2])
            f.dev.wait("חיבור", 30)              # it opened; its field has no words of its own on the screen
            f.dev.focus("יש לי קוד להדבקה", low=0.85)
            # From here the cut covers the phone's WHOLE screen, to the end of this shot. The page moves under
            # the keyboard, under the thumb and when the join lays it out again; it prints what the invite
            # holds under the field; and it never empties the field. A box measured at one moment is not where
            # the invite is at the next, and no run on a device has yet shown where it travels.
            f.cover((0, 0) + tuple(f.dev.size))
            f.say("ההזמנה מודבקת. מכאן מסך הטלפון מכוסה: היא לא מוצגת בסרט")
            f.dev.type(invite.group(0))
            f.dev.down()                         # the keyboard lies over the page's button
            f.dev.press(f.dev.reach("חיבור")[2])
            f.dev.wait("להתחבר אל", 60)          # an invite of both ways is shown first: with whom, and what each sees
            f.dev.tap("חיבור", 30)
            f.dev.wait("הטלפון מחובר לעדר", 180)
            f.fact("הטלפון הוא לשכה בעדר. ההזמנה נוצלה: אין לה שימוש שני")
            f.dev.tap("ליישומים", 30)            # the page's own way on: the DGO's home, where the next shot begins
            f.dev.wait("ניהול הלשכה", 60)
            # The shot ends only once a reading of the screen shows no field on it: the next shot's first frame,
            # which no cover reaches, cannot then show the field that still holds the invite. A screen that
            # could not be read proves nothing, and is read again.
            for _ in range(6):
                seen = f.dev.look()
                if seen and not f.dev.fields:
                    break
                if seen:
                    f.dev.sh("input keyevent KEYCODE_BACK")
                time.sleep(2)
            else:
                raise Stop("the invite's field is still on the screen after stepping back")
        except Stop as e:
            # the take is removed with the shot; what may remain is the invite itself, on the hub
            raise Stop(f"{e} — the invite made for «{a.name}» may be unspent: `dgo via {a.hub} link join invites` "
                       f"lists it, `dgo via {a.hub} link join revoke <id>` ends it") from None


def allowed(dev: "Device", most: int = 4) -> int:
    """Android's own questions after a «לאשר»: each is answered «Allow», however many the row asks (messages
    ask one, calls ask for the calls and for their log). How many were answered — a question still on the
    screen while it closes is the same question, and is neither pressed nor counted twice."""
    answered, last = 0, None
    for _ in range(most * 2):
        end, hit, seen = time.time() + 12, None, []
        while not hit and time.time() < end:
            seen = dev.look()
            hit = dev.pick(seen, "Allow")
            if not hit:
                time.sleep(2)
        if not hit or answered >= most:
            break
        asks = tuple(s[0] for s in seen)
        if asks != last:
            dev.press(hit[2])
            answered, last = answered + 1, asks
        time.sleep(2)
    return answered


def give(f: Film, a) -> None:
    with f.shot("give", "נותנים ללשכה את הטלפון", speed=a.setup_speed):
        f.say("היישום «הטלפון»: מה מותר במכשיר, ומי שולט בו")
        f.dev.tap("ניהול הלשכה", 40)                             # the home screen's folder
        f.dev.tap("הטלפון", 30)
        f.dev.wait("המכשיר", 90)
        link = f.dev.reach("מסך «הטלפון» במכשיר")[2]            # the app's own screen: Android asks there, not a page
        # two lines of a sentence: the middle of its box is between them, and nobody's (measured); its last line
        # begins at the right, as Hebrew does
        f.dev.press((link[2] - 120, link[3] - 34, link[2] - 20, link[3] - 6))
        f.dev.wait("הודעות SMS", 60)
        f.say("אנדרואיד שואל בעצמו על כל רשות")
        asked, rows = 0, ("הודעות SMS", "שיחות", "שליטה בטלפון")
        for i, row in enumerate(rows[:2]):
            f.dev.press(f.dev.under(row, "לאשר", before=rows[i + 1:])[2])
            asked += allowed(f.dev)
            f.dev.under(row, "מאושר", 40, before=rows[i + 1:])
        f.dev.press(f.dev.under("שליטה בטלפון", "לאשר")[2])
        f.dev.wait("Accessibility", 60)                          # Android's own settings: the service, by its name
        f.dev.press(f.dev.reach("שליטה בטלפון")[2])
        f.dev.tap("Use שליטה בטלפון", 60)
        f.dev.tap("Allow", 60)
        time.sleep(2)
        f.dev.sh("input keyevent KEYCODE_BACK; sleep 2; input keyevent KEYCODE_BACK")
        f.dev.under("שליטה בטלפון", "מאושר", 60)
        f.doc["numbers"]["android_asked"] = asked + 1
        f.fact(f"אנדרואיד שאל {asked + 1} פעמים, ועל כל אחת ענה מי שמחזיק בטלפון")
        f.say("ועכשיו: איזו לשכה בעדר שולטת בו")
        f.dev.sh("input keyevent KEYCODE_BACK")
        f.dev.wait("מי שולט בטלפון", 90, anywhere=True)
        f.dev.press(f.dev.reach("לתת שליטה")[2])
        f.dev.tap("כן, לתת שליטה", 40)
        f.dev.wait("שולטת בטלפון", 90, anywhere=True)
        f.fact("«להפסיק את השליטה», באותו מסך, מחזיר אותה בנגיעה אחת")
        time.sleep(3)


def status(f: Film, a) -> None:
    with f.shot("status", "העדר רואה את הטלפון"):
        f.say("מהלשכה, פקודה אחת")
        f.dev.sh("input keyevent KEYCODE_HOME")
        f.office(["phone", "status"], keep=4)


def open_app(f: Film, a) -> None:
    with f.shot("open", "הלשכה פותחת יישום בטלפון"):
        f.say("כל יישום שמותקן בטלפון")
        f.office(["phone", "open", a.open], keep=2)
        time.sleep(5)
        f.office(["phone", "key", "home"], keep=1)
        time.sleep(2)


def call(f: Film, a) -> None:
    with f.shot("call", "הלשכה מחייגת"):
        f.say("שיחה יוצאת, וניתוק")
        f.office(["phone", "call", a.to], keep=2)
        time.sleep(8)
        f.office(["phone", "hangup"], keep=2)
        time.sleep(2)
        f.office(["phone", "calls", "1"], keep=2)


def sms(f: Film, a) -> None:
    with f.shot("sms", "הלשכה שולחת הודעה"):
        f.say("הודעה אמיתית, מהמספר של הטלפון")
        f.office(["phone", "sms", "send", a.to, "שלום מהלשכה. ההודעה הזאת יצאה מהטלפון."], keep=2)
        f.office(["phone", "sms", "show", a.to], keep=1)
        time.sleep(5)
        shot = os.path.join(f.work, "screen-sms.png")
        f.office(["phone", "screen", shot], keep=1)
        f.pic(shot)
        time.sleep(3)


def azaria(f: Film, a) -> None:
    ask = (f"תשלח סמס ל-{a.to}: שלום, כאן עזריה. ההודעה הזאת יצאה מהטלפון של הלשכה. "
           "ואחרי זה תראה לי צילום מסך מהטלפון של איך זה נראה שם.")
    brief = ("אתה עונה כאן כעזריה, העוזר של הלשכה, לבקשה של הבעלים. מצא את הפעולה המתאימה עם "
             "`./dgo operatives find --show \"<הבקשה>\"`, בצע אותה בדיוק לפי המתכון שלה (פעם אחת), וענה בעברית, "
             "קצר: מה נעשה, ואת הנתיב של צילום המסך. אל תשנה שום קובץ.\n\nהבקשה של הבעלים:\n" + ask)
    with f.shot("azaria", "אומרים לעזריה", speed=a.wait_speed):
        f.say("במילים, כמו שכותבים לו בקבוצה")
        f.dev.sh("input keyevent KEYCODE_HOME")
        f.mark("ask", ask)
        began = time.time()
        door = [DGO, "azaria"] + (["--app", a.agent_app] if a.agent_app else [])
        made = subprocess.run([*door, "--json", "new", "-t", "DGO-3686 — עזריה שולח SMS מהטלפון",
                               *(["--model", a.model] if a.model else []), "-"],
                              input=brief, capture_output=True, text=True, timeout=300)
        sid = re.search(r"(local_[0-9a-f-]{36}|session-[0-9a-f-]{36})", made.stdout + made.stderr)
        if made.returncode != 0 or not sid:
            raise Stop("Azaria's door opened no session: " + (made.stdout + made.stderr).strip()[-300:])
        waited = subprocess.run([*door, "wait", sid.group(1), "--timeout", "600"],
                                capture_output=True, text=True, timeout=700)
        if waited.returncode != 0:               # words said so far by a session still at work are not its answer
            raise Stop(f"Azaria's session {sid.group(1)} had not ended in 600 s")
        log = subprocess.run([*door, "--json", "log", sid.group(1), "-n", "200"],
                             capture_output=True, text=True, timeout=120).stdout
        took = time.time() - began
        answer = last_words(log)
        if not answer:
            raise Stop("Azaria's session ended without words: " + sid.group(1))
        f.doc["numbers"]["azaria_s"] = round(took)
        f.mark("answer", answer[:420])
        # the picture is the newest one the session names that was written since the request: an older picture
        # of the phone lying in the folder is not what happened in this shot
        named = [os.path.join(REPO, p) for p in re.findall(r"ci-artifacts/phone/[\w.-]+\.png", log)]
        fresh = [p for p in named if os.path.isfile(p) and os.path.getmtime(p) >= began]
        if not fresh:
            raise Stop("Azaria's answer names no picture of the phone written during this shot")
        f.pic(fresh[-1])
        f.fact(f"מהבקשה ועד הצילום: {round(took)} שניות")
        time.sleep(4)


def last_words(shown: str) -> str:
    """The session's last answer out of `dgo azaria --json log`: its newest assistant text, whatever it nests in (an
    event says so by its `type`, a turn by its `role`)."""
    try:
        doc = json.loads(shown[shown.find("{"):])
    except ValueError:
        return ""
    found: list[str] = []

    def walk(v) -> None:
        if isinstance(v, dict):
            if "assistant" in (v.get("role"), v.get("type")) and isinstance(v.get("text"), str) and v["text"].strip():
                found.append(v["text"].strip())
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    return found[-1] if found else str(doc.get("last") or doc.get("answer") or "").strip()


SHOTS = [("install", install), ("first", first), ("owner", owner), ("wizard", wizard), ("inside", inside),
         ("join", join), ("give", give), ("status", status), ("open", open_app), ("call", call), ("sms", sms),
         ("azaria", azaria)]


# ---- the verbs -----------------------------------------------------------------------------------------------

def show(seen: list) -> None:
    print("windows:", ", ".join(sorted({s[3] for s in seen})) or "(nothing read)")
    for words, click, box, _ in seen[:60]:
        print(f"  {(box[0] + box[2]) // 2:>4},{(box[1] + box[3]) // 2:<5} {'*' if click else ' '} {words[:96]}")


def begin(a) -> tuple[Host, Device]:
    host = Host(a.host)
    host.carry(os.path.join(REPO, "apps", "android-emulator", "device.py"))
    return host, Device(host)


def shoot(a) -> int:
    host, dev = begin(a)
    os.makedirs(a.work, exist_ok=True)
    path = os.path.join(a.work, "film.json")
    doc = None
    if a.only and os.path.isfile(path):
        with open(path, encoding="utf-8") as earlier:
            doc = json.load(earlier)
    installs = not a.only or "install" in a.only
    if doc is None or installs or a.apk:
        if not a.apk:
            raise Stop("--apk: the file to install, on the device's machine")
        there = host.sh(f'stat -c %s "{a.apk}" && sha256sum "{a.apk}" | cut -d" " -f1 && '
                        f"door shell 'pm list packages {PKG}; wm size'").split()
        apk = {"name": os.path.basename(a.apk), "size": f"{int(there[0]) / (1 << 20):.1f} MiB",
               "bytes": int(there[0]), "sha256": there[1]}
        # A film is of one APK. Shots added to the film.json that lies in the work folder are of that same
        # file, or the film shows one app under another's name and checksum.
        if doc is not None and doc["apk"]["sha256"] != apk["sha256"]:
            raise Stop(f"{path} is the film of another APK ({doc['apk']['name']}, sha256 "
                       f"{doc['apk']['sha256'][:12]}): shoot the whole film, or give this one its own --work")
        if installs:                             # whoever installs starts from a phone that has never seen the app
            if f"package:{PKG}" in there and not a.fresh:
                raise Stop("the device already holds the app: --fresh uninstalls it, and its DGO goes with it")
            if f"package:{PKG}" in there:
                dev.sh(f"pm uninstall {PKG}")
                time.sleep(20)                   # the device takes a moment over an app's removal: not on film
        if doc is None:
            # the last size `wm size` prints is the one in use: an override comes after the panel's own, and
            # it is the one the screen's boxes are measured in
            sizes = re.findall(r"\b(\d+)x(\d+)\b", " ".join(there))
            doc = {"title": "הלשכה הדיגיטלית בטלפון", "item": "DGO-3686", "shots": [], "numbers": {},
                   "screen": [int(sizes[-1][0]), int(sizes[-1][1])] if sizes else [720, 1600], "apk": apk}
    secret = os.path.join(a.work, "owner.pw")
    if not os.path.isfile(secret):
        with open(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write("Dg" + secrets.token_hex(6) + "9\n")
    dev.size = tuple(doc["screen"])
    film = Film(a.work, host, dev, doc)
    if not a.only:
        film.save()                              # a whole shoot starts its own film.json: one that stops in its
        #                                          first shot leaves no earlier run's for `--only` to add to
    for sid, fn in SHOTS:
        if not a.only or sid in a.only:
            fn(film, a)
    film.save()
    print(f"shot: {len(doc['shots'])} shots, {dev.stalls} stalls — next: film.py cut --host {a.host}")
    return 0


def cut(a) -> int:
    host, _ = begin(a)
    for path in (os.path.join(a.work, "film.json"), os.path.join(HERE, "panel.html"), os.path.join(HERE, "cut.py"),
                 os.path.join(REPO, "platform-base", "bina-ui", "theme-tokens.css")):
        host.carry(path, STUDIO)
    if a.font:                       # the film's face, when one is named: laid beside the panel under its one name
        host.carry(a.font, STUDIO, "film-font.ttf")
    # longer than one call may last: started detached there, its own lines read as they come — and its exit
    # written under them, so a cut that ended any other way than with a film is known at once, not in half an hour
    host.sh(f'[ -n "$studio" ] || {{ echo "no film studio runs on this machine (apps/kolnoa)" >&2; exit 4; }}\n'
            f'nohup sh -c \'docker exec -w {STUDIO} "$0" python3 cut.py --out film.mp4; echo "cut: exit $?"\' '
            f'"$studio" > "$W/cut.log" 2>&1 < /dev/null &')
    seen = ""
    for _ in range(120):
        time.sleep(15)
        log = host.sh('tail -n 8 "$W/cut.log"').strip()
        if log != seen:
            print(log.splitlines()[-1] if log else "…", flush=True)
            seen = log
        ended = re.search(r"^cut: exit (\d+)\s*$", log, re.M)
        if ended and ended.group(1) == "0" and "cut: film.mp4 —" in log:
            size = host.fetch(f"{STUDIO}/film.mp4", os.path.join(a.work, "film.mp4"))
            print(f"film: {os.path.join(a.work, 'film.mp4')} — {size} bytes")
            return 0
        if ended:
            raise Stop("the cut failed: " + " | ".join(log.splitlines()[-4:])[-400:])
    raise Stop("the cut did not end in 30 minutes; its log is ~/.cache/phone-film/cut.log on the device's machine")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("verb", choices=("shoot", "cut", "look", "tap"))
    ap.add_argument("words", nargs="?", default="")
    ap.add_argument("--host", default=os.environ.get("PHONE_FILM_HOST", ""), help="Computers id of the device's machine")
    ap.add_argument("--apk", default="", help="the APK, a path on that machine")
    ap.add_argument("--fresh", action="store_true", help="wipe the device's DGO app first")
    ap.add_argument("--name", default="phone-emu", help="the name the phone takes in the herd")
    ap.add_argument("--hub", default="vps1", help="the office of the herd that invites the phone")
    ap.add_argument("--to", default="5554", help="the number called and written to (a test device's own line)")
    ap.add_argument("--open", default="com.android.settings", help="the app the office opens on the phone")
    ap.add_argument("--agent-app", default="", help="whose session answers in the «azaria» shot (default: Azaria's own app)")
    ap.add_argument("--model", default="", help="…and on which model (default: the office's own)")
    ap.add_argument("--wait-speed", type=float, default=6, help="how much faster a long wait plays")
    ap.add_argument("--setup-speed", type=float, default=4, help="how much faster the first-run screens play")
    ap.add_argument("--only", nargs="*", default=[], help="shoot these shots again")
    ap.add_argument("--font", default="", help="cut: a .ttf for the panel's Hebrew (else the studio's own faces)")
    ap.add_argument("--work", default=os.path.join(REPO, "ci-artifacts", "phone-film"))
    a = ap.parse_args(argv)
    if not a.host:
        ap.error("--host (or PHONE_FILM_HOST): which machine runs the device — `dgo computers list`")
    try:
        if a.verb == "shoot":
            return shoot(a)
        if a.verb == "cut":
            return cut(a)
        _, dev = begin(a)
        if a.verb == "tap":
            dev.tap(a.words, 20)
            time.sleep(3)
        show(dev.look())
        return 0
    except Stop as e:
        print(f"film: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
