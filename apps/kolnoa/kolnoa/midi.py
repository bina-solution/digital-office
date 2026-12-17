"""kolnoa/midi.py — a music cue as a MIDI SCORE, played by FluidSynth with the FluidR3_GM soundfont (MIT licence, Debian's
fluid-soundfont-gm). The score is the film's own: the chords, arpeggio, bass, kit and hook of the project's animatic
spec (music/<animatic>.json, the same vocabulary as score.py and synth.CH), cut to a cue that ends on the resolving
D-major chord. Writing the .mid is standard library; rendering it runs INSIDE the kolnoa-audio image.

    python3 midi.py <spec.json> <out_dir> <seconds> <name>
        -> <out_dir>/<name>.mid and <out_dir>/<name>-raw.wav (48 kHz stereo, before loudness)
"""
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

PPQ = 480
# synth.CH / HOOK / ARP_PAT, copied here so the score needs no numpy (synth.py is the source; test_kolnoa checks they match)
CH = {
    "D": ([50, 57, 64, 66], 38, [62, 66, 69, 74]),
    "A": ([49, 57, 61, 64], 33, [61, 64, 69, 73]),
    "Bm": ([47, 54, 57, 62], 35, [59, 62, 66, 71]),
    "G": ([43, 50, 57, 59], 31, [59, 62, 67, 71]),
    "Em7": ([40, 50, 55, 59], 40, [59, 62, 64, 67]),
    "Asus": ([45, 52, 57, 62], 33, [62, 64, 69, 74]),
    "Dend": ([38, 50, 57, 62, 64, 66, 69], 38, [62, 66, 69, 74]),
    "cBm": ([47, 50, 54, 59], 35, [71, 74, 78, 74]),
    "cG": ([43, 50, 55, 59], 31, [71, 74, 79, 74]),
    "cEm": ([40, 52, 55, 59], 40, [71, 76, 79, 76]),
    "cF#7": ([42, 49, 52, 58], 42, [70, 73, 76, 78]),
}
HOOK = {
    "A": [(0, 69, .5), (.5, 71, .5), (1, 74, 1), (2, 73, .5), (2.5, 69, 1), (3.5, 66, .5), (4, 64, 1), (5, 73, .5), (5.5, 69, 2)],
    "B": [(0, 69, .5), (.5, 71, .5), (1, 74, 1), (2, 78, .5), (2.5, 76, 1), (3.5, 74, .5), (4, 71, 1), (5, 74, .5), (5.5, 71, .5), (6, 69, 2)],
    "C": [(0, 67, .5), (.5, 69, .5), (1, 71, 1), (2, 74, .5), (2.5, 71, 1.5), (4, 69, .5), (4.5, 71, .5), (5, 73, 1), (6, 76, 2)],
}
ARP_PAT = [0, 2, 1, 3, 2, 1, 3, 2]
# General MIDI programs (0-based) for the synthesizer's instrument names; channel 9 is the kit
GM = {"pad": 89, "marimba": 12, "pluck": 45, "ep": 4, "bell": 10, "bass": 33, "strings": 48}
CHAN = {"pad": 0, "arp": 1, "bass": 2, "lead": 3, "bell": 4, "strings": 5}
KIT = {"kick": 36, "clap": 39, "snap": 37, "hat": 42, "shaker": 70, "crash": 49}


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


class Score:
    def __init__(self, bpm):
        self.bpm = bpm
        self.ev = []  # (tick, order, bytes)

    def t(self, beat):
        return int(round(beat * PPQ))

    def program(self, ch, prog):
        self.ev.append((0, 0, bytes([0xC0 | ch, prog])))

    def cc(self, ch, num, val, beat=0):
        self.ev.append((self.t(beat), 0, bytes([0xB0 | ch, num, val])))

    def note(self, ch, beat, m, beats, v):
        v = max(1, min(127, int(round(v * 127))))
        self.ev.append((self.t(beat), 2, bytes([0x90 | ch, m, v])))
        self.ev.append((self.t(beat + beats), 1, bytes([0x80 | ch, m, 0])))

    def bytes(self):
        tempo = int(round(60_000_000 / self.bpm))
        head = [(0, 0, b"\xFF\x51\x03" + tempo.to_bytes(3, "big"))]
        data, last = b"", 0
        for tick, _, b in sorted(head + self.ev, key=lambda e: (e[0], e[1])):
            data += vlq(tick - last) + b
            last = tick
        data += vlq(0) + b"\xFF\x2F\x00"
        return b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ) + b"MTrk" + struct.pack(">I", len(data)) + data


def cue(spec, seconds):
    """the animatic's harmony, bar by bar, cut to `seconds` and closed on Dend; returns (Score, beats)"""
    bpm = float(spec["bpm"])
    beat_s = 60.0 / bpm
    total_beats = seconds / beat_s
    bars = []
    for sec in spec.get("sections", []):
        for ch in sec["chords"]:
            bars.append((ch, sec))
    # whole bars before the final chord, which rings for the last ≥ 2.5 s
    n = max(1, int((total_beats - max(4, 2.5 / beat_s)) // 4))
    bars = bars[:n]
    s = Score(bpm)
    for name, ch in CHAN.items():
        s.program(ch, GM["pad" if name == "pad" else "bass" if name == "bass" else "marimba" if name in ("arp", "lead") else name])
        s.cc(ch, 91, 70)                      # reverb send
        s.cc(ch, 10, 64 + (-28 if name == "arp" else 20 if name == "bell" else 0))
    s.cc(CHAN["pad"], 7, 78)
    s.cc(CHAN["bass"], 7, 100)
    s.cc(CHAN["arp"], 7, 92)
    s.cc(CHAN["lead"], 7, 112)
    arp_prog = None
    for i, (chname, sec) in enumerate(bars):
        b0 = i * 4
        pv, root, tones = CH[chname]
        for m in pv:
            s.note(CHAN["pad"], b0, m, 3.95, 0.42 * sec.get("pad", 1.0))
        arp = sec.get("arp")
        if arp:
            if arp != arp_prog:
                s.ev.append((s.t(b0) - 1 if b0 else 0, 0, bytes([0xC0 | CHAN["arp"], GM[arp]])))
                arp_prog = arp
            for k in range(8):
                s.note(CHAN["arp"], b0 + k / 2, tones[ARP_PAT[k]], 0.45, 0.55 * sec.get("arpv", 1.0))
        bv = sec.get("bass", 1.0)
        if bv:
            pat = sec.get("bass_pat", "groove")
            if pat == "long":
                notes = [(0, 3.9, 0)]
            elif pat == "eighths":
                notes = [(k / 2, .4, 12 if k % 4 == 3 else 0) for k in range(8)]
            else:
                notes = [(0, 1.25, 0), (1.5, .4, 0), (2, .9, 0), (3, .4, 0), (3.5, .4, 12)]
            for b, L, oc in notes:
                s.note(CHAN["bass"], b0 + b, root + oc, L, 0.75 * bv)
        kit = set(sec.get("kit", []))
        lv = sec.get("level", 0.8)
        for q in range(4):
            if "kick" in kit and q % 2 == 0:
                s.note(9, b0 + q, KIT["kick"], .2, lv)
            if q % 2 == 1:
                for k in ("clap", "snap"):
                    if k in kit:
                        s.note(9, b0 + q, KIT[k], .2, .8 * lv)
            if "hat" in kit:
                s.note(9, b0 + q + .5, KIT["hat"], .1, .55 * lv)
            if "shaker" in kit:
                for x in range(4):
                    s.note(9, b0 + q + x / 4, KIT["shaker"], .1, (.5 if x % 2 else .3) * lv)
    # the hook once, in the second half, where the harmony is major (or bar 2 if it never is)
    hb = next((i * 4 for i, (c, _) in enumerate(bars) if i >= 2 and not c.startswith("c")), 8)
    if hb + 8 <= len(bars) * 4:
        for b, m, L in HOOK["A"]:
            s.note(CHAN["lead"], hb + b, m, L * .95, 0.85 if b % 1 == 0 else 0.72)
    # the end: Dend, a run up into D, the bell on top, a soft crash
    e0 = len(bars) * 4
    rest = total_beats - e0
    for m in CH["Dend"][0]:
        s.note(CHAN["pad"], e0, m, rest - .3, 0.5)
    for m in (50, 57, 62, 66):
        s.note(CHAN["strings"], e0, m + 12, rest - .3, 0.38)
    s.note(CHAN["bass"], e0, 38, rest - .3, .8)
    for k, m in enumerate([62, 66, 69, 74, 78]):
        s.note(CHAN["lead"], e0 + k / 4, m, 1.5, .62 - k * .04)
    s.note(CHAN["bell"], e0 + 1.5, 78, 2.5, .5)
    s.note(9, e0, KIT["kick"], .3, .8)
    s.note(9, e0, KIT["crash"], 2, .55)
    return s, total_beats


def main(argv):
    spec = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    out, seconds, name = Path(argv[1]), float(argv[2]), argv[3]
    out.mkdir(parents=True, exist_ok=True)
    s, beats = cue(spec, seconds)
    mid = out / f"{name}.mid"
    mid.write_bytes(s.bytes())
    raw = out / f"{name}-raw.wav"
    sf2 = os.environ.get("KOLNOA_SOUNDFONT", "/usr/share/sounds/sf2/FluidR3_GM.sf2")
    r = subprocess.run(["fluidsynth", "-ni", "-q", "-g", "0.5", "-r", "48000", "-o", "synth.reverb.room-size=0.6",
                        "-o", "synth.reverb.level=0.5", "-F", str(raw), sf2, str(mid)], capture_output=True, text=True)
    if r.returncode != 0 or not raw.exists():
        print(json.dumps({"ok": False, "error": (r.stderr or r.stdout)[-400:]}))
        return 1
    print(json.dumps({"ok": True, "mid": str(mid), "raw": str(raw), "beats": round(beats, 2), "bpm": spec["bpm"],
                      "soundfont": Path(sf2).name, "notes": sum(1 for e in s.ev if e[2][0] & 0xF0 == 0x90)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
