#!/usr/bin/env python3
"""cut.py — the film's second half: the phone's recording beside the office's panel, one file (DGO-3686).

Runs INSIDE the office's film studio (kolnoa's container: ffmpeg, a headless Chrome, Hebrew fonts), in the
film's folder, which `film.py cut` filled:

    film.json          what film.py wrote down while it ran: each shot, its clip, and every event with its second
    shot-NN.mp4        the phone's own screen during shot NN (`screenrecord` on the device)
    panel.html, theme-tokens.css, Heebo.ttf

    python3 cut.py [--out film.mp4]

For every shot it takes a picture of the panel at each of the shot's moments (panel.html?shot=n&upto=k), holds
each picture for as long as that moment lasted, lays the phone's clip to its left and writes the film's clock
under the panel. The shots are then joined without a second encode. A shot's `speed` plays its clip that many
times faster — a wait is a wait, and the panel says how long it really was. Nothing is drawn that film.json
does not hold: an empty shot is an error, not a title card.

Exit: 0 the film is written · 1 a tool failed (its last lines are printed), or a clip is not the take
film.json describes · 2 film.json is not a film.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys

W, H = 1920, 1080          # the film
PHONE_W = 486              # a 720×1600 screen at the film's height
PANEL_W = W - PHONE_W
FPS = 30


def run(argv: list[str], what: str) -> None:
    got = subprocess.run(argv, capture_output=True, text=True)
    if got.returncode != 0:
        tail = (got.stderr or got.stdout or "").strip().splitlines()[-6:]
        sys.exit(f"cut: {what} failed ({got.returncode}):\n  " + "\n  ".join(tail))


def browser() -> str:
    found = sorted(glob.glob("/opt/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
    path = os.environ.get("CUT_BROWSER") or (found[-1] if found else "")
    if not path or not os.path.isfile(path):
        sys.exit("cut: no headless Chrome here (CUT_BROWSER, or the studio's /opt/ms-playwright)")
    return path


def moments(shot: dict) -> list[tuple[int, float]]:
    """(event index, seconds it stays on screen) for one shot, in film time: real seconds over the shot's speed."""
    speed = float(shot.get("speed") or 1)
    events, total = shot["events"], float(shot["dur"])
    out = []
    for k, e in enumerate(events):
        until = float(events[k + 1]["t"]) if k + 1 < len(events) else total
        hold = max(until - float(e["t"]), 0.0) / speed
        if k == 0:
            hold += float(e["t"]) / speed          # the first moment also covers the seconds before it
        if hold > 0.04 or k + 1 == len(events):
            out.append((k, max(hold, 0.04)))
    return out


def covers(shot: dict, screen: list, speed: float) -> str:
    """The boxes film.py asked to cover (a screen that holds a one-time invite), as filters over the joined picture.
    They are drawn in the film's time, not on the clip's frames: a screen that stands still records no new frame,
    and a box bound to frames would start late. Each starts three seconds early and holds to the END of the shot:
    the two halves are aligned to about a second, the recorder's own start is not measured, and a cover that
    ended inside a shot could end before what it covers had left the screen.

    The clip is laid into the phone's band scaled by whichever side binds and centred both ways (the overlay
    below), so a box is scaled and moved the same way — a screen wider than the band's shape is scaled by its
    width, and a box placed by height alone landed beside its field. A cover of the whole screen is drawn as the
    whole band, whatever the clip's shape turned out to be."""
    w, h = float(screen[0]), float(screen[1])
    k = min(PHONE_W / w, H / h)
    left, top = (PHONE_W - w * k) / 2, (H - h * k) / 2
    out = ""
    for m in shot.get("masks") or []:
        x1, y1, x2, y2 = m["box"]
        a = max(float(m["from"]) - 3, 0) / speed
        if x1 <= 0 and y1 <= 0 and x2 >= w and y2 >= h:
            place = f"x=0:y=0:w={PHONE_W}:h={H}"
        else:
            place = (f"x={max(left + x1 * k - 2, 0):.0f}:y={max(top + y1 * k - 2, 0):.0f}:"
                     f"w={(x2 - x1) * k + 4:.0f}:h={(y2 - y1) * k + 4:.0f}")
        out += f"drawbox={place}:color=black:t=fill:enable='gte(t,{a:.2f})',"
    return out


def length_of(clip: str) -> float:
    got = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", clip],
                         capture_output=True, text=True)
    try:
        return float(got.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        sys.exit(f"cut: {clip} could not be measured: " + (got.stderr or "").strip()[-200:])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default="film.mp4")
    args = ap.parse_args()
    try:
        film = json.load(open("film.json", encoding="utf-8"))
        shots = film["shots"]
        assert shots and all(s["events"] and float(s["dur"]) > 0 for s in shots)
    except (OSError, ValueError, KeyError, AssertionError, TypeError) as e:
        print(f"cut: film.json is not a film ({e!r}): every shot needs its events and its length", file=sys.stderr)
        return 2
    for need in ("panel.html", "theme-tokens.css"):
        if not os.path.isfile(need):
            print(f"cut: {need} is not beside film.json", file=sys.stderr)
            return 2
    with open("film.js", "w", encoding="utf-8") as f:    # the panel reads the film as a script: a page opened
        f.write("window.FILM = " + json.dumps(film, ensure_ascii=False) + ";\n")   # from a file may fetch nothing
    chrome, here = browser(), os.getcwd()
    os.makedirs("cut", exist_ok=True)
    parts, at = [], 0.0
    for n, shot in enumerate(shots, 1):
        clip = shot.get("clip")
        if not clip or not os.path.isfile(clip):
            sys.exit(f"cut: shot {n} ({shot.get('id')}) has no recording of the phone ({clip})")
        # The clip must be the very take film.json describes: its times and its covers are that take's. A clip
        # of another take under the same name would be cut under covers that are not where its secrets are.
        if abs(length_of(clip) - float(shot.get("clip_s") or -1)) > 0.001:
            sys.exit(f"cut: {clip} is not the take film.json describes for shot {n} ({shot.get('id')}): "
                     f"shoot it again")
        speed = float(shot.get("speed") or 1)
        length = float(shot["dur"]) / speed
        lines = []
        for k, hold in moments(shot):
            png = f"cut/panel-{n:02d}-{k:02d}.png"
            run([chrome, "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                 f"--window-size={PANEL_W},{H}", "--virtual-time-budget=1500", f"--screenshot={here}/{png}",
                 f"file://{here}/panel.html?shot={n}&upto={k}"], f"the panel's picture, shot {n} moment {k}")
            lines += [f"file '{here}/{png}'", f"duration {hold:.3f}"]
        lines.append(lines[-2])                       # the concat demuxer holds the last picture only if named again
        listing = f"cut/panel-{n:02d}.txt"
        with open(listing, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        part = f"cut/shot-{n:02d}.mp4"
        clock = (f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf:fontsize=30:"
                 f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=10:x=w-tw-28:y=h-th-24:"
                 f"text='%{{pts\\:hms\\:{at:.3f}}}'")
        # The panel is the film's time: its pictures are held for exactly as long as each moment lasted. The
        # phone's clip is laid over the black band to its left and its last frame stays — a screen that does
        # not change records as one frame, and a filter that waits for a second frame gives none (measured).
        graph = (f"[1:v]fps={FPS},scale={PANEL_W}:{H},pad={W}:{H}:{PHONE_W}:0:color=black[bg];"
                 f"[0:v]setpts=PTS/{speed},scale={PHONE_W}:{H}:force_original_aspect_ratio=decrease[l];"
                 f"[bg][l]overlay=x=({PHONE_W}-w)/2:y=({H}-h)/2:eof_action=repeat,"
                 f"{covers(shot, film.get('screen') or [720, 1600], speed)}"
                 f"trim=duration={length:.3f},setpts=PTS-STARTPTS,{clock}[v]")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", clip, "-f", "concat", "-safe", "0", "-i", listing,
             "-filter_complex", graph, "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
             "-pix_fmt", "yuv420p", "-r", str(FPS), part], f"shot {n}")
        parts.append(part)
        at += length
        print(f"cut: shot {n:02d} {shot.get('id', '')}: {length:.1f} s (×{speed:g})", flush=True)
    with open("cut/film.txt", "w", encoding="utf-8") as f:
        f.write("".join(f"file '{here}/{p}'\n" for p in parts))
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "cut/film.txt", "-c", "copy",
         "-movflags", "+faststart", args.out], "joining the shots")
    print(f"cut: {args.out} — {len(parts)} shots, {at:.1f} s, {os.path.getsize(args.out)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
