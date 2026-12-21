"""DGO-3693 — the film's sound, made on vps1 by the office's own engines (BlueTTS «noa», numpy for the bed).

Runs inside python:3.12-slim with /root/.content-aeo/voice mounted at /work (its venv, BlueTTS, RenikudPlus):
  1. one render per line of lines.json → line-<i>.wav, edges trimmed;
  2. narration.wav (48 kHz mono): the lines laid on one track with a breath between them; timing.json says where;
  3. bed.wav: a quiet bed at BPM whose hits are written AT the cuts (each line's start), so the music lands on them.
The mix (ducking, loudness) is ffmpeg's, where the picture is rendered.
"""
import json
import os
import time

import librosa
import numpy as np
import soundfile as sf

HERE = "/work/dgo-3693"
SR = 48000
LEAD, GAP, TAIL = 0.45, 0.34, 1.6
BPM = 100.0


def voice():
    from blue_onnx import BlueTTS
    lines = json.load(open(HERE + "/lines.json", encoding="utf-8"))
    tts = BlueTTS(onnx_dir="onnx_models", style_json="voices/noa.json", renikud_path=os.environ["RK"])
    track, timing, pos = [np.zeros(int(LEAD * SR), dtype=np.float32)], [], LEAD
    for i, ln in enumerate(lines):
        t0 = time.time()
        s, sr = tts.synthesize(ln["say"], lang="he")
        y = np.asarray(s, dtype=np.float32).reshape(-1)
        y, _ = librosa.effects.trim(y, top_db=38)
        if sr != SR:
            y = librosa.resample(y, orig_sr=sr, target_sr=SR)
        y = y / max(1e-6, np.max(np.abs(y))) * 0.89
        fade = int(0.012 * SR)
        y[:fade] *= np.linspace(0, 1, fade)
        y[-fade:] *= np.linspace(1, 0, fade)
        sf.write("%s/line-%d.wav" % (HERE, i), y, SR)
        dur = len(y) / SR
        timing.append({"i": i, "id": ln["id"], "say": ln["say"], "start": round(pos, 3), "end": round(pos + dur, 3)})
        print(i, ln["id"], "%.2f s audio in %.1f s" % (dur, time.time() - t0), flush=True)
        track += [y, np.zeros(int(GAP * SR), dtype=np.float32)]
        pos += dur + GAP
    track.append(np.zeros(int(TAIL * SR), dtype=np.float32))
    out = np.concatenate(track)
    sf.write(HERE + "/narration.wav", out, SR)
    total = round(len(out) / SR, 3)
    json.dump({"sr": SR, "seconds": total, "lines": timing}, open(HERE + "/timing.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return total, timing


def tone(freq, dur, kind="sine"):
    t = np.arange(int(dur * SR)) / SR
    if kind == "pad":                     # three soft partials, slightly detuned
        return (np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(2 * np.pi * freq * 1.003 * t)
                + 0.25 * np.sin(2 * np.pi * freq * 2 * t) + 0.12 * np.sin(2 * np.pi * freq * 3 * t)) / 1.87
    return np.sin(2 * np.pi * freq * t)


def env(n, a, r):
    e = np.ones(n)
    a, r = min(int(a * SR), n // 2), min(int(r * SR), n // 2)
    e[:a] = np.linspace(0, 1, a)
    e[n - r:] = np.linspace(1, 0, r)
    return e


def put(buf, at, y, gain=1.0):
    i = int(at * SR)
    if i >= len(buf) or i + len(y) <= 0:
        return
    y = y[: len(buf) - i]
    buf[i:i + len(y)] += y * gain


def bed(total, cuts):
    rng = np.random.default_rng(3693)
    buf = np.zeros(int(total * SR))
    beat = 60.0 / BPM
    bar = 4 * beat
    note = lambda n: 440.0 * 2 ** ((n - 69) / 12.0)
    chords = [(60, 64, 67, 72), (55, 59, 62, 71), (57, 60, 64, 72), (53, 57, 60, 69)]   # C  G  Am  F
    k = 0
    t = 0.0
    while t < total:
        ch = chords[k % 4]
        for n in ch:
            y = tone(note(n), bar + 0.4, "pad")
            put(buf, t, y * env(len(y), 0.5, 0.6), 0.055)
        root = note(ch[0] - 24)
        for b in (0, 2):
            y = tone(root, beat * 1.6)
            put(buf, t + b * beat, y * env(len(y), 0.01, 0.5), 0.16)
        for b in range(4):                # a soft kick on every beat
            n = int(0.16 * SR)
            sweep = np.sin(2 * np.pi * np.cumsum(np.linspace(118, 46, n)) / SR)
            put(buf, t + b * beat, sweep * np.linspace(1, 0, n) ** 2, 0.20)
        for e in range(8):                # a shaker on the eighths
            n = int(0.05 * SR)
            hiss = rng.standard_normal(n) * np.linspace(1, 0, n) ** 3
            hiss = np.diff(hiss, prepend=0.0)             # high-pass
            put(buf, t + e * beat / 2, hiss, 0.030 if e % 2 else 0.016)
        t += bar
        k += 1
    for c in cuts:                        # the cut: a rise into it, a bell on it
        n = int(0.28 * SR)
        rise = rng.standard_normal(n) * np.linspace(0, 1, n) ** 3
        rise = np.diff(rise, prepend=0.0)
        put(buf, c - 0.28, rise, 0.05)
        for f, g in ((1318.5, 0.11), (1975.5, 0.06), (2637.0, 0.035)):
            y = tone(f, 0.7)
            put(buf, c, y * np.exp(-np.arange(len(y)) / SR * 7.0), g)
    fade = int(1.2 * SR)
    buf[:int(0.25 * SR)] *= np.linspace(0, 1, int(0.25 * SR))
    buf[-fade:] *= np.linspace(1, 0, fade)
    buf = buf / max(1e-6, np.max(np.abs(buf))) * 0.7
    sf.write(HERE + "/bed.wav", buf.astype(np.float32), SR)


if __name__ == "__main__":
    total, timing = voice()
    bed(total, [ln["start"] for ln in timing])
    print("narration %.2f s, %d lines; bed at %d bpm" % (total, len(timing), BPM), flush=True)
