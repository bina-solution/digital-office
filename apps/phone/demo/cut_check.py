#!/usr/bin/env python3
"""Does the cut cover what film.json says it covers? Read off the film's own pixels, with no device.

A film may hold a one-time invite and a password, and the only thing that keeps them off the screen is a
black box the cut draws. This makes two takes that are no phone at all — one flat colour, and a red box where a
field would be — cuts them with the real `cut.py`, panel and palette in the studio, and reads the film back:

  * the red box is seen before its cover begins, so the check would notice a cover that never ends or a take
    that never played;
  * a cover of the whole screen blacks the whole band of the phone, from three seconds before its own time
    (in a shot played at double speed) to the shot's end, and leaves the words over it alone;
  * a cover of one field blacks that field to its four corners and nothing a few pixels outside it;
  * a shot that skips its beginning starts after it, and its cover moves with it;
  * a film.json whose clip is not the length it says is refused, not cut.

It runs twice, for a tall screen (laid in by its height, with room at its sides) and for one that lies on its side
(laid in by its width, with room above and below): a box placed by the wrong side lands beside its field.

    python3 apps/phone/demo/cut_check.py --host <the machine the studio runs on, by its Computers id>

It works in a folder of its own in the studio (`/work/projects/phone-film-check`), never the film's, and
removes that folder when it ends. About four minutes on a quiet machine, ten on one whose processors are taken.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import film  # noqa: E402  (the same Host, and the same cut, as the film's own)

CHECK = "/work/projects/phone-film-check"
film.STUDIO = CHECK                           # the cut works where film.py says: here, never in the film's folder
FILM_W, FILM_H = 1080, 2280                   # the film, and the phone's band under its words, as cut.py lays them
BAND_Y, BAND_H = 500, 1756
SCREENS = (("a tall screen", (720, 1600)), ("a screen on its side", (1600, 1080)))
WHOLE_FROM, FIELD_FROM = 4.0, 5.5             # when each cover is asked for, in its take's own seconds
SKIP = 2.5                                    # the third take is blue until 2 s, and starts in the film after them
EARLY = 3.0                                   # a cover starts this long before it is asked for (cut.py)


def doc_for(screen: tuple[int, int], field: tuple[int, int, int, int], wrong: bool = False) -> dict:
    w, h = screen
    return {
        "title": "בדיקת כיסוי", "item": "cut_check", "screen": [w, h], "numbers": {},
        "apk": {"name": "no.apk", "size": "0 MiB", "bytes": 0, "sha256": "0" * 64},
        "shots": [
            {"n": 1, "id": "whole", "title": "כיסוי של כל המסך", "clip": "shot-01.mp4", "clip_s": 8.0, "speed": 2,
             "dur": 8.0, "stalls": 0, "host": {},
             "events": [{"t": 0.5, "kind": "say", "text": "מסך שלם מכוסה"},
                        {"t": 3.0, "kind": "cmd", "text": "true"},
                        {"t": 6.0, "kind": "fact", "text": "הצד הזה נשאר גלוי"}],
             "masks": [{"from": WHOLE_FROM, "box": [0, 0, w, h]}]},
            {"n": 2, "id": "field", "title": "כיסוי של שדה אחד", "clip": "shot-02.mp4",
             "clip_s": 6.5 if wrong else 6.0, "speed": 1, "dur": 6.0, "stalls": 0, "host": {},
             "events": [{"t": 0.4, "kind": "say", "text": "שדה אחד מכוסה"},
                        {"t": 2.0, "kind": "cmd", "text": "true"},
                        {"t": 3.0, "kind": "out", "text": "0.1 שניות"}],
             "masks": [{"from": FIELD_FROM, "box": list(field)}]},
            {"n": 3, "id": "skip", "title": "ההתחלה נחתכת", "clip": "shot-03.mp4", "clip_s": 10.0, "speed": 1,
             "dur": 10.0, "skip": SKIP, "stalls": 0, "host": {},
             "events": [{"t": 0.4, "kind": "say", "text": "מה שלפני כן לא נראה"},
                        {"t": 4.0, "kind": "cmd", "text": "true"}],
             "masks": [{"from": 8.0, "box": list(field)}]}]}


def takes(host: film.Host, screen: tuple[int, int], field: tuple[int, int, int, int]) -> None:
    w, h = screen
    x1, y1, x2, y2 = field
    box = f"drawbox=x={x1}:y={y1}:w={x2 - x1}:h={y2 - y1}:color=red:t=fill"
    make = " && ".join(
        f'ffmpeg -y -loglevel error -f lavfi -i "color=c=green:s={w}x{h}:d={d}:r=30,{box}{more}" -pix_fmt yuv420p {name}'
        for name, d, more in (("shot-01.mp4", 8, ""), ("shot-02.mp4", 6, ""),
                              ("shot-03.mp4", 10, f",drawbox=x=0:y=0:w={w}:h={h}:color=blue:t=fill:enable=lt(t\\,2)")))
    host.sh(f'[ -n "$studio" ] || {{ echo "no film studio runs on this machine (apps/kolnoa)" >&2; exit 4; }}\n'
            f"docker exec \"$studio\" sh -c 'mkdir -p {CHECK} && cd {CHECK} && rm -f shot-*.mp4 film.mp4 && {make}'",
            240)


def read(host: film.Host, points: list[tuple[str, float, tuple[int, int, int, int]]]) -> dict:
    """The mean colour of each (name, second, (w, h, x, y)) of the film, read in the studio in one call."""
    lines = "\n".join(f"{name} {t} {w}:{h}:{x}:{y}" for name, t, (w, h, x, y) in points)
    got = host.sh(
        f"docker exec -i \"$studio\" sh -c 'cd {CHECK} && while read name t crop; do "
        f"echo \"$name $(ffmpeg -loglevel error -ss $t -i film.mp4 -frames:v 1 -vf crop=$crop,scale=1:1:flags=area "
        f"-f rawvideo -pix_fmt rgb24 - </dev/null | od -An -tu1)\"; done' <<'POINTS'\n{lines}\nPOINTS\n"
        f"docker exec \"$studio\" ffprobe -v error -show_entries stream=width,height:format=duration -of csv=p=0 "
        f"{CHECK}/film.mp4 | tr '\\n' ' ' | sed 's/^/@film /'", 300)
    out = {}
    for line in got.splitlines():
        part = line.split()
        if len(part) == 4 and part[0] != "@film":
            out[part[0]] = tuple(int(v) for v in part[1:])
        elif part[:1] == ["@film"]:
            out["@film"] = " ".join(part[1:])
    return out


def is_black(c) -> bool:
    return max(c) < 24


def is_red(c) -> bool:
    return c[0] > 180 and c[1] < 70 and c[2] < 70


def is_ground(c) -> bool:              # the take's flat colour: neither the box nor a cover
    return c[1] > 80 and c[0] < 80 and c[2] < 80


def one(host: film.Host, label: str, screen: tuple[int, int], work: str) -> int:
    w, h = screen
    field = (round(w * 0.055), round(h * 0.28), round(w * 0.945), round(h * 0.375))
    k = min(FILM_W / w, BAND_H / h)
    left, top = (FILM_W - w * k) / 2, BAND_Y + (BAND_H - h * k) / 2
    fx1, fy1, fx2, fy2 = (round(left + field[0] * k), round(top + field[1] * k),
                          round(left + field[2] * k), round(top + field[3] * k))
    mid = (40, 16, (fx1 + fx2) // 2 - 20, (fy1 + fy2) // 2 - 8)
    far = (40, 16, FILM_W // 2 - 20, round(top + h * k * 0.7))
    panel = (40, 10, FILM_W // 2, BAND_Y - 14)
    print(f"{label}: a {w}×{h} screen, laid {round(w * k)}×{round(h * k)} at {round(left)},{round(top)}", flush=True)
    takes(host, screen, field)
    with open(os.path.join(work, "film.json"), "w", encoding="utf-8") as f:
        json.dump(doc_for(screen, field), f, ensure_ascii=False)
    film.cut(argparse.Namespace(host=host.computer, work=work, font=""))
    second = 8.0 / 2                   # where the second shot begins, in the film's seconds
    third = second + 6.0
    checks = [
        ("field-before", 0.2, mid, is_red, "the field is seen before any cover"),
        ("whole-early", (WHOLE_FROM - EARLY) / 2 + 0.5, mid, is_black, "the whole-screen cover is on before its own time"),
        ("whole-far", 3.0, far, is_black, "…and over the rest of the screen"),
        ("whole-nw", 3.0, (4, 4, 2, BAND_Y + 2), is_black, "…to the band's corner, top"),
        ("whole-se", 3.0, (4, 4, FILM_W - 6, FILM_H - 6), is_black, "…to the band's corner, bottom"),
        ("whole-end", second - 0.2, mid, is_black, "…and holds to the shot's end"),
        ("panel", 3.0, panel, lambda c: not is_black(c), "the words over it are left alone"),
        ("field-again", second + 1.0, mid, is_red, "the next shot begins uncovered"),
        ("field-early", second + FIELD_FROM - EARLY + 0.5, mid, is_black, "the field's cover is on before its own time"),
        ("field-nw", second + 5.8, (4, 4, fx1 + 2, fy1 + 2), is_black, "…to the field's corner, top left"),
        ("field-ne", second + 5.8, (4, 4, fx2 - 6, fy1 + 2), is_black, "…top right"),
        ("field-sw", second + 5.8, (4, 4, fx1 + 2, fy2 - 6), is_black, "…bottom left"),
        ("field-se", second + 5.8, (4, 4, fx2 - 6, fy2 - 6), is_black, "…bottom right"),
        ("above", second + 5.8, (fx2 - fx1 - 8, 3, fx1 + 4, fy1 - 10), is_ground, "nothing above the field is covered"),
        ("below", second + 5.8, (fx2 - fx1 - 8, 3, fx1 + 4, fy2 + 7), is_ground, "nothing below it"),
        ("far", second + 5.8, far, is_ground, "nor the rest of the screen"),
        ("skip-start", third + 0.1, far, is_ground, "a skipped beginning is not seen"),
        ("skip-before", third + 1.5, mid, is_red, "…and its field is, until its cover"),
        ("skip-cover", third + 8.0 - SKIP - EARLY + 0.5, mid, is_black, "…which moved with it"),
    ]
    got = read(host, [(name, t, crop) for name, t, crop, _, _ in checks])
    bad = 0
    for name, t, _, test, words in checks:
        colour = got.get(name)
        ok = colour is not None and test(colour)
        bad += not ok
        print(f"  {'ok ' if ok else 'NO '} {t:>5.1f} s  {words:<52} {' '.join(map(str, colour)) if colour else 'not read'}")
    shape = got.get("@film", "")
    ok = shape.startswith(f"{FILM_W},{FILM_H}") and abs(float((shape.split() or ["0"])[-1]) - 17.5) < 0.2
    bad += not ok
    print(f"  {'ok ' if ok else 'NO '}          the film is {FILM_W}×{FILM_H} and 17.5 seconds long{'':<15} {shape}")
    return bad


def refused(host: film.Host, work: str) -> int:
    screen = SCREENS[-1][1]
    with open(os.path.join(work, "film.json"), "w", encoding="utf-8") as f:
        json.dump(doc_for(screen, (60, 540, 1020, 720), wrong=True), f, ensure_ascii=False)
    try:
        film.cut(argparse.Namespace(host=host.computer, work=work, font=""))
    except film.Stop as e:
        ok = "is not the take film.json describes" in str(e)
        print(f"  {'ok ' if ok else 'NO '}          a clip of another length is refused: {str(e)[-150:]}")
        return 0 if ok else 1
    print("  NO            a clip of another length was cut into a film")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default=os.environ.get("PHONE_FILM_HOST", ""), help="Computers id of the studio's machine")
    a = ap.parse_args(argv)
    if not a.host:
        ap.error("--host (or PHONE_FILM_HOST): which machine runs the studio — `dgo computers list`")
    sys.stdout.reconfigure(line_buffering=True)      # each line when it is known: a busy machine makes this long
    host = film.Host(a.host)
    work = tempfile.mkdtemp(prefix="cut-check-")
    bad = 0
    try:
        for label, screen in SCREENS:
            bad += one(host, label, screen, work)
        bad += refused(host, work)
    except film.Stop as e:
        print(f"cut_check: {e}", file=sys.stderr)
        bad += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:        # the check's own folder in the studio, and nothing else there
            host.sh(f'[ -z "$studio" ] || docker exec "$studio" rm -rf {CHECK}', 60)
        except film.Stop:
            pass
    print("cut_check: every cover is where film.json put it" if not bad else f"cut_check: {bad} not as they should be")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
