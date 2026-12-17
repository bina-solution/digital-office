"""kolnoa/score.py — a film's music bed and its sound effects from a SPEC, with the office's own synthesizer
(synth.py: numpy/scipy oscillators and filtered noise, no samples, nothing downloaded). Runs where numpy/scipy are.

    python3 score.py <spec.json> <out_dir>    ->  <out_dir>/stems/<name>-{music,sfx,premaster}.wav

spec = {"name", "dur", "bpm", "origin",                       # seconds; beat 0 is at `origin`
        "sections": [{"bar", "chords": [...], "pad", "arp", "arpv", "bass", "bass_pat", "kit": [...], "level", "fill"}],
        "phrases":  [{"name": "A"|"B"|"C", "beat", "inst", "v", "transpose"}],
        "notes":    [{"t", "inst", "midi", "v", "pan"}],     # single notes at absolute times (a motif, a sting)
        "end":      {"beat", "inst"},                         # the resolving end-card cadence
        "sfx":      [{"t", "kind", "g", "pan", "args": {...}, "label"}]}
A chord name is one of synth.CH (D major and its tense B-minor «chaos» colours).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import synth as bs  # noqa: E402

SFX = {k: getattr(bs, k) for k in ("whoosh", "pop", "tick", "tap", "coin", "ding", "chime", "sparkle", "thump", "ring", "blip",
                                   "paper", "slap", "droplet", "roll", "engine", "honk", "psst", "shimmer", "softcrash", "swell", "kick")}


def build(spec):
    beat = 60.0 / spec["bpm"]
    s = bs.Song(spec["dur"], beat, spec.get("origin", 0.0))
    for sec in spec.get("sections", []):
        b0 = sec["bar"] * 4
        for i, ch in enumerate(sec["chords"]):
            s.chord_bar(ch, b0 + i * 4, 4, padv=sec.get("pad", 1.0), arp=sec.get("arp"), arpv=sec.get("arpv", 1.0),
                        bassv=sec.get("bass", 1.0), bass_pat=sec.get("bass_pat", "groove"))
            if sec.get("kit"):
                s.drums_bar(b0 + i * 4, set(sec["kit"]), sec.get("level", 0.8))
        if sec.get("fill"):
            s.fill(b0 + len(sec["chords"]) * 4 - 1, sec.get("level", 0.8))
    for p in spec.get("phrases", []):
        s.phrase(p["name"], p["beat"], p.get("inst", "marimba"), p.get("v", 0.85), p.get("transpose", 0))
    for n in spec.get("notes", []):
        inst = getattr(bs, n.get("inst", "bell"))
        s.lead.add(inst(n["midi"], n.get("v", 0.6)), n["t"], n.get("pan", 0.0))
    if spec.get("end"):
        s.end_card(spec["end"]["beat"], spec["end"].get("inst", "marimba"))
    return s


def sfx_fn(spec):
    def fn(fx):
        for e in spec.get("sfx", []):
            sig = SFX[e["kind"]](**e.get("args", {}))
            fx(e["t"], sig, e.get("g", 0.08), e.get("pan", 0.0), label=e.get("label", e["kind"]))
    return fn


def main(argv):
    spec = json.load(open(argv[0], encoding="utf-8"))
    bs.OUT = argv[1]
    bs.render(spec["name"], build(spec), sfx_fn(spec))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
