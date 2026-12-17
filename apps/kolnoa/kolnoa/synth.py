# kolnoa/synth.py — the office's own synthesizer, numpy/scipy only, no samples (from Examplex's build_sound.py, msg 3544).
# «קולנוע» imports its voices, Song, FX and render(); a film's own music is a SPEC (score.py). The five Examplex films'
# cues that were written here (SHORT, sfx_*, anim_music) are those films' own and stay with them (DGO-2629).
# EVERYTHING here is synthesized from scratch with numpy/scipy (oscillators, filtered noise, FM, additive):
# no samples, no downloaded audio.
import os
import sys
import wave

import numpy as np
import scipy.signal as ss

SR = 48000
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
R = np.random.default_rng(3544)


# ───────────────────────────────────────────── basics
def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def T(d):
    return np.arange(max(1, int(round(d * SR)))) / SR


def noise(d):
    return R.standard_normal(max(1, int(round(d * SR))))


def _sos(kind, f, o=2):
    return ss.butter(o, f, kind, fs=SR, output="sos")


def lp(x, f, o=2):
    return ss.sosfilt(_sos("low", min(f, SR * 0.45), o), x, axis=-1)


def hp(x, f, o=2):
    return ss.sosfilt(_sos("high", f, o), x, axis=-1)


def bp(x, lo, hi, o=2):
    return ss.sosfilt(_sos("band", [lo, min(hi, SR * 0.45)], o), x, axis=-1)


def norm(x, p=1.0):
    m = np.max(np.abs(x))
    return x * (p / m) if m > 0 else x


def ramp(x, a=0.002, r=0.01):
    x = x.copy()
    na, nr = int(a * SR), int(r * SR)
    if na:
        x[..., :na] *= np.linspace(0, 1, na)
    if nr:
        x[..., -nr:] *= np.linspace(1, 0, nr)
    return x


def rbj_bp(f, q):
    w = 2 * np.pi * f / SR
    al = np.sin(w) / (2 * q)
    a0 = 1 + al
    return np.array([al, 0, -al]) / a0, np.array([a0, -2 * np.cos(w), 1 - al]) / a0


def sweep_bp(x, fcs, q=1.0, blk=96):
    y = np.empty_like(x)
    z = np.zeros(2)
    for s in range(0, len(x), blk):
        b, a = rbj_bp(float(np.clip(fcs[s], 30, SR * 0.42)), q)
        y[s:s + blk], z = ss.lfilter(b, a, x[s:s + blk], zi=z)
    return y


def stereo(sig, pan=0.0):
    if sig.ndim == 2:
        return sig
    th = (np.clip(pan, -1, 1) + 1) * np.pi / 4
    return np.vstack([sig * np.cos(th), sig * np.sin(th)]) * np.sqrt(2)


class Bus:
    def __init__(s, n):
        s.n = n
        s.b = np.zeros((2, n))

    def add(s, sig, t, pan=0.0, g=1.0):
        sig = stereo(sig, pan)
        i = int(round(t * SR))
        k = sig.shape[1]
        a, b = max(i, 0), min(i + k, s.n)
        if b > a:
            s.b[:, a:b] += g * sig[:, a - i:b - i]


# ───────────────────────────────────────────── instruments (all mono unless stated)
def marimba(m, v=1.0, d=1.3):
    f, t = mtof(m), T(d)
    y = (np.sin(2 * np.pi * f * t) * np.exp(-t * 5.0)
         + 0.30 * np.sin(2 * np.pi * f * 3.93 * t) * np.exp(-t * 20)
         + 0.06 * np.sin(2 * np.pi * f * 9.2 * t) * np.exp(-t * 55))
    y *= np.minimum(1, t / 0.0025)
    mal = lp(noise(0.006), 2500) * 0.08
    y[:len(mal)] += mal * np.linspace(1, 0, len(mal))
    return 0.55 * v * y


def pluck(m, v=1.0, d=0.9, bright=1.0):
    f, t = mtof(m), T(d)
    K = int(max(2, min(28, 6500 / f)))
    k = np.arange(1, K + 1)[:, None]
    ph = R.uniform(0, 2 * np.pi, (K, 1))
    y = np.sum(np.sin(2 * np.pi * f * k * t + ph) / k * np.exp(-t * (2.8 + 1.5 * k / bright)), axis=0)
    y *= np.minimum(1, t / 0.003)
    return 0.30 * v * ramp(y, 0, 0.03)


def ep(m, v=1.0, d=1.6):
    f, t = mtof(m), T(d)
    idx = 1.6 * np.exp(-t * 7) + 0.25
    y = np.sin(2 * np.pi * f * t + idx * np.sin(2 * np.pi * f * t)) * np.exp(-t * 1.9)
    y += 0.12 * np.sin(2 * np.pi * f * 4.0 * t) * np.exp(-t * 14)
    y *= np.minimum(1, t / 0.003)
    return 0.40 * v * ramp(y, 0, 0.05)


def bell(m, v=1.0, d=1.6):
    f, t = mtof(m), T(d)
    y = np.zeros_like(t)
    for r, a, dc in [(1, 1, 2.2), (2.0, 0.42, 3.6), (3.0, 0.2, 5.5), (4.17, 0.1, 8), (5.43, 0.05, 11)]:
        if f * r < 15000:
            y += a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * dc)
    y *= np.minimum(1, t / 0.0015)
    return 0.35 * v * ramp(y, 0, 0.05)


def pad(notes, dur, v=1.0, att=0.35, rel=0.9, cutoff=1100):
    t = T(dur + rel)
    out = np.zeros((2, len(t)))
    for m in notes:
        for cents, pan in [(-9, -0.65), (0, 0.0), (9, 0.65)]:
            f = mtof(m) * 2 ** (cents / 1200)
            K = int(max(1, min(24, 2600 / f)))
            k = np.arange(1, K + 1)[:, None]
            amp = 1 / k * 1 / (1 + (k * f / cutoff) ** 2)
            ph = R.uniform(0, 2 * np.pi, (K, 1))
            y = np.sum(amp * np.sin(2 * np.pi * f * k * t + ph), axis=0)
            out += stereo(y, pan)
    env = np.ones_like(t)
    na = int(att * SR)
    env[:na] = np.sin(np.linspace(0, np.pi / 2, na)) ** 2
    nr = int(rel * SR)
    env[-nr:] *= np.cos(np.linspace(0, np.pi / 2, nr)) ** 2
    return 0.05 * v * out * env


def bass(m, dur, v=1.0):
    f, t = mtof(m), T(dur + 0.08)
    y = np.sin(2 * np.pi * f * t) + 0.22 * np.sin(4 * np.pi * f * t) + 0.08 * np.sin(6 * np.pi * f * t)
    y += 0.12 * np.sin(8 * np.pi * f * t) * np.exp(-t * 30)
    env = 0.72 + 0.28 * np.exp(-t * 9)
    env *= np.minimum(1, t / 0.006)
    nr = int(0.08 * SR)
    env[-nr:] *= np.linspace(1, 0, nr)
    return 0.42 * v * lp(y * env, 1200)


def kick(v=1.0):
    t = T(0.42)
    f = 46 + 92 * np.exp(-t * 28)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7)
    c = lp(noise(0.004), 2500) * 0.15
    y[:len(c)] += c
    return 0.75 * v * lp(y, 3500)


def clap(v=1.0):
    t = T(0.28)
    n = bp(noise(0.28), 900, 2800)
    env = np.zeros_like(t)
    for ti in (0, 0.011, 0.022):
        env += np.where(t >= ti, np.exp(-(t - ti) / 0.006), 0)
    env += 0.55 * np.where(t > 0.026, np.exp(-(t - 0.026) / 0.075), 0)
    return 0.16 * v * n * env


def snap(v=1.0):
    t = T(0.12)
    y = bp(noise(0.12), 1700, 5200) * np.exp(-t / 0.013) + 1.4 * np.sin(2 * np.pi * 2050 * t) * np.exp(-t / 0.008)
    return 0.12 * v * y


def hat(v=1.0, op=False):
    t = T(0.4 if op else 0.12)
    y = lp(hp(noise(len(t) / SR), 6500), 11000) * np.exp(-t / (0.11 if op else 0.022))
    return 0.07 * v * y


def shaker(v=1.0):
    t = T(0.08)
    y = bp(noise(0.08), 4000, 9000) * np.sin(np.pi * t / 0.08) ** 2
    return 0.045 * v * y


def woodblock(f, v=1.0):
    t = T(0.08)
    y = (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(2 * np.pi * f * 2.7 * t)) * np.exp(-t / 0.014)
    return 0.12 * v * y


def softcrash(v=1.0):
    t = T(2.2)
    y = np.vstack([noise(2.2), noise(2.2)])
    y = lp(hp(y, 3500), 8500) * np.exp(-t / 0.8) * np.minimum(1, t / 0.004)
    return 0.05 * v * y


def swell(d, v=1.0, lo=300, hi=5000):
    """reverse-cymbal-like rise into a downbeat (stereo)"""
    t = T(d)
    out = []
    for _ in range(2):
        out.append(sweep_bp(noise(d), lo * (hi / lo) ** (t / d), 0.9))
    return 0.08 * v * np.vstack(out) * (t / d) ** 2.5


def make_ir(d=2.2, decay=3.0):
    t = T(d)
    ir = np.vstack([noise(d), noise(d)]) * np.exp(-t * decay)
    ir = lp(ir, 5000)
    ir[:, :int(0.014 * SR)] = 0
    return ir / np.sqrt((ir ** 2).sum() / 2)


IR = make_ir()


def reverb(x, amt=0.22):
    y = np.vstack([ss.fftconvolve(x[c], IR[c])[:x.shape[1]] for c in range(2)])
    return amt * hp(y, 180)


def pingpong(x, dt, fb=0.33, n=5):
    m = x.sum(axis=0) * 0.5
    y = np.zeros_like(x)
    d = int(dt * SR)
    for k in range(1, n + 1):
        if k * d >= x.shape[1]:
            break
        y[(k + 1) % 2, k * d:] += fb ** k * m[:-k * d]
    return lp(y, 3200)


def duck(n, times, depth, rel=0.17):
    g = np.ones(n)
    L = int(0.5 * SR)
    tt = np.arange(L) / SR
    shape = 1 - depth * np.minimum(1, tt / 0.006) * np.exp(-np.maximum(0, tt - 0.006) / rel)
    for kt in times:
        i = int(round(kt * SR))
        a, b = max(i, 0), min(i + L, n)
        if b > a:
            g[a:b] = np.minimum(g[a:b], shape[a - i:b - i])
    return g


# ───────────────────────────────────────────── the theme (D major)
CH = {  # pad voicing, bass root, arp tones
    "D": ([50, 57, 64, 66], 38, [62, 66, 69, 74]),
    "A": ([49, 57, 61, 64], 33, [61, 64, 69, 73]),
    "Bm": ([47, 54, 57, 62], 35, [59, 62, 66, 71]),
    "G": ([43, 50, 57, 59], 31, [59, 62, 67, 71]),
    "Em7": ([40, 50, 55, 59], 40, [59, 62, 64, 67]),
    "Asus": ([45, 52, 57, 62], 33, [62, 64, 69, 74]),
    "Dend": ([38, 50, 57, 62, 64, 66, 69], 38, [62, 66, 69, 74]),
    # chaos (B minor, tense)
    "cBm": ([47, 50, 54, 59], 35, [71, 74, 78, 74]),
    "cG": ([43, 50, 55, 59], 31, [71, 74, 79, 74]),
    "cEm": ([40, 52, 55, 59], 40, [71, 76, 79, 76]),
    "cF#7": ([42, 49, 52, 58], 42, [70, 73, 76, 78]),
}
# the hook: (beat, midi, beats)
HOOK = {
    "A": [(0, 69, .5), (.5, 71, .5), (1, 74, 1), (2, 73, .5), (2.5, 69, 1), (3.5, 66, .5), (4, 64, 1), (5, 73, .5), (5.5, 69, 2)],
    "B": [(0, 69, .5), (.5, 71, .5), (1, 74, 1), (2, 78, .5), (2.5, 76, 1), (3.5, 74, .5), (4, 71, 1), (5, 74, .5), (5.5, 71, .5), (6, 69, 2)],
    "C": [(0, 67, .5), (.5, 69, .5), (1, 71, 1), (2, 74, .5), (2.5, 71, 1.5), (4, 69, .5), (4.5, 71, .5), (5, 73, 1), (6, 76, 2)],
}
ARP_PAT = [0, 2, 1, 3, 2, 1, 3, 2]


class Song:
    def __init__(s, dur, beat, origin):
        s.n = int(round(dur * SR))
        s.dur, s.beat, s.o = dur, beat, origin
        s.pad, s.bass, s.arp, s.lead, s.drum, s.fx, s.chaos = (Bus(s.n) for _ in range(7))
        s.kicks = []

    def tb(s, b):
        return s.o + b * s.beat

    def lead_note(s, inst, b, m, beats, v=1.0, pan=0.0, bus=None):
        bus = bus or s.lead
        if inst == "marimba":
            bus.add(marimba(m, v), s.tb(b), pan)
        elif inst == "pluck":
            bus.add(pluck(m, v * 1.1, d=max(0.5, beats * s.beat + 0.4), bright=1.3), s.tb(b), pan)
        elif inst == "ep":
            bus.add(ep(m, v * 0.9, d=max(0.6, beats * s.beat + 0.6)), s.tb(b), pan)
        elif inst == "bell":
            bus.add(bell(m, v * 0.8), s.tb(b), pan)

    def phrase(s, name, b0, inst, v=1.0, transpose=0, pan=0.0):
        for (b, m, L) in HOOK[name]:
            s.lead_note(inst, b0 + b, m + transpose, L, v * (1.0 if b % 1 == 0 else 0.85), pan)

    def chord_bar(s, ch, b0, beats=4, padv=1.0, arp=None, arpv=1.0, bassv=1.0, bass_pat="groove"):
        pv, root, tones = CH[ch]
        if padv:
            s.pad.add(pad(pv, beats * s.beat, padv), s.tb(b0))
        if arp:
            for i in range(int(beats * 2)):
                m = tones[ARP_PAT[i % 8]]
                pan = -0.45 if i % 2 == 0 else 0.45
                if arp == "pluck":
                    s.arp.add(pluck(m, 0.55 * arpv, 0.5, 0.8), s.tb(b0 + i / 2), pan)
                elif arp == "marimba":
                    s.arp.add(marimba(m, 0.45 * arpv, 0.8), s.tb(b0 + i / 2), pan)
                elif arp == "ep":
                    s.arp.add(ep(m, 0.4 * arpv, 0.7), s.tb(b0 + i / 2), pan)
        if bassv:
            if bass_pat == "groove":
                pat = [(0, 1.25, 0), (1.5, .4, 0), (2, .9, 0), (3, .4, 0), (3.5, .4, 12)]
            elif bass_pat == "long":
                pat = [(0, beats - 0.1, 0)]
            else:  # "eighths" (chaos)
                pat = [(i / 2, .22, 12 if i % 4 == 3 else 0) for i in range(int(beats * 2))]
            for (b, L, oc) in pat:
                if b < beats:
                    s.bass.add(bass(root + oc, min(L, beats - b) * s.beat, bassv), s.tb(b0 + b))

    def drums_bar(s, b0, kit, level=1.0, beats=4):
        """kit: set of 'kick','clap','snap','hat','shaker','kick4'"""
        for i in range(int(beats)):
            b = b0 + i
            if ("kick" in kit and i % 2 == 0) or "kick4" in kit:
                s.drum.add(kick(level * (1 if i % 2 == 0 else 0.8)), s.tb(b))
                s.kicks.append(s.tb(b))
            if "kick" in kit and i == 2 and "kick4" not in kit:
                pass
            if i % 2 == 1:
                if "clap" in kit:
                    s.drum.add(clap(level), s.tb(b), 0.05)
                if "snap" in kit:
                    s.drum.add(snap(level), s.tb(b), -0.1)
            if "hat" in kit:
                s.drum.add(hat(level), s.tb(b + 0.5), 0.3)
            if "shaker" in kit:
                for q in range(4):
                    s.drum.add(shaker(level * (1 if q % 2 == 1 else 0.6)), s.tb(b + q / 4), -0.35)
        if "kick" in kit and "kick4" not in kit:  # little syncopation: kick on the 'and' of 3
            s.drum.add(kick(level * 0.55), s.tb(b0 + 2.5))
            s.kicks.append(s.tb(b0 + 2.5))

    def fill(s, b0, level=1.0):
        for q in range(4):
            s.drum.add(snap(level * (0.5 + q * 0.17)), s.tb(b0 + q / 4), 0.2 * (q % 2 * 2 - 1))
        s.drum.add(swell(s.beat * 1.6, 0.9), s.tb(b0 - 0.6))

    def end_card(s, b0, lead_inst):
        t0 = s.tb(b0)
        rest = s.dur - t0
        s.drum.add(kick(1.0), t0)
        s.kicks.append(t0)
        s.drum.add(softcrash(1.0), t0)
        pv, root, tones = CH["Dend"]
        s.pad.add(pad(pv, max(0.5, rest - 0.6), 1.1, att=0.08, rel=0.9), t0)
        s.bass.add(bass(38, 3.6 * s.beat, 1.0), t0)
        s.bass.add(bass(26, min(rest - 0.2, 6 * s.beat), 0.55), t0 + 3.5 * s.beat)
        for i, m in enumerate([62, 66, 69, 74, 78]):  # resolving run up into D
            s.arp.add(marimba(m, 0.55 - i * 0.04, 1.4), t0 + i * s.beat / 4, -0.4 + i * 0.2)
        s.lead_note(lead_inst, b0, 74, 2.5, 1.0)
        s.lead_note("bell", b0, 78, 2, 0.35, pan=0.3)
        # the tag: the hook's head, once more, quietly, landing on D
        for (b, m, L, v) in [(2.5, 69, .5, .55), (3, 71, .5, .55), (3.5, 74, 3, .7)]:
            s.lead_note("bell", b0 + b, m, L, v, pan=-0.15)
        s.fx.add(swell(s.beat * 0.9, 0.5, 2000, 9000), t0 + 3.5 * s.beat - s.beat * 0.9)

    def mix(s, fade_in=0.6):
        n = s.n
        kd = duck(n, s.kicks, 0.45)
        pad_ = lp(s.pad.b, 1600) * duck(n, s.kicks, 0.55)
        bass_ = s.bass.b * kd
        arp_ = s.arp.b * duck(n, s.kicks, 0.25)
        lead_ = s.lead.b
        dry = pad_ + bass_ + arp_ + lead_ + s.drum.b + s.fx.b + s.chaos.b
        send = 0.9 * pad_ + 0.8 * arp_ + 1.0 * lead_ + 0.35 * s.drum.b + 0.6 * s.chaos.b + 0.5 * s.fx.b
        wet = reverb(send, 0.2) + pingpong(lead_ + 0.5 * arp_, 0.75 * s.beat, 0.3) * 0.35
        y = hp(dry + wet, 32)
        y = lp(y, 13000)
        fi = int(fade_in * SR)
        y[:, :fi] *= np.linspace(0, 1, fi) ** 1.5
        return y


# ───────────────────────────────────────────── sound effects (each normalized to peak 1)
def whoosh(d=0.45, f0=500, f1=3500, peak=0.6, p0=-0.5, p1=0.5, q=1.1):
    t = T(d)
    fc = f0 * (f1 / f0) ** (t / d)
    y = sweep_bp(noise(d), fc, q)
    pk = peak * d
    env = np.where(t < pk, (t / pk) ** 2, ((d - t) / (d - pk)) ** 1.6)
    y = norm(lp(y * env, 9000))
    pan = p0 + (p1 - p0) * t / d
    th = (pan + 1) * np.pi / 4
    return np.vstack([y * np.cos(th), y * np.sin(th)]) * np.sqrt(2) / np.sqrt(2)


def pop(f=700):
    t = T(0.09)
    fr = f * (1 + 0.7 * np.exp(-t / 0.012))
    y = np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t / 0.028)
    y += 0.2 * np.sin(4 * np.pi * np.cumsum(fr) / SR) * np.exp(-t / 0.015)
    return norm(ramp(y, 0.0015, 0.01))


def tick(f=2600):
    t = T(0.05)
    y = np.sin(2 * np.pi * f * t) * np.exp(-t / 0.009) + 0.3 * lp(noise(0.05), 6000) * np.exp(-t / 0.003)
    return norm(ramp(y, 0.0008, 0.005))


def tap():
    t = T(0.06)
    y = lp(noise(0.06), 3000) * np.exp(-t / 0.004) + 0.6 * np.sin(2 * np.pi * 1150 * t) * np.exp(-t / 0.012)
    return norm(ramp(y, 0.0005, 0.005))


def coin(m=93):
    f = mtof(m)
    t = T(0.22)
    y = np.zeros_like(t)
    for (dt, ff) in [(0, f), (0.045, f * 1.335)]:
        tt = np.maximum(0, t - dt)
        on = t >= dt
        y += on * (np.sin(2 * np.pi * ff * tt) + 0.35 * np.sin(2 * np.pi * ff * 2.76 * tt)) * np.exp(-tt / 0.06)
    return norm(lp(ramp(y, 0.001, 0.02), 9000))


def ding(m1=81, m2=86):
    y = bell(m1, 1, 1.2)
    y2 = bell(m2, 1.1, 1.3)
    out = np.zeros(len(y2) + int(0.11 * SR))
    out[:len(y)] += y
    out[int(0.11 * SR):] += y2
    return norm(out)


def chime():
    """short cash/confirm chime: a soft 'ch' + D-F#-A-D up arpeggio of bells"""
    out = np.zeros(int(1.6 * SR))
    for i, m in enumerate([86, 90, 93, 98]):
        y = bell(m, 1.0 - i * 0.1, 1.3)
        a = int(i * 0.055 * SR)
        out[a:a + len(y)] += y[:len(out) - a]
    t = T(0.09)
    ch = bp(noise(0.09), 3000, 7000) * np.exp(-t / 0.025)
    out[:len(ch)] += norm(ch) * 0.35
    return norm(out)


def sparkle(d=0.7, n=11, seed=1):
    r = np.random.default_rng(seed)
    out = np.zeros((2, int((d + 0.8) * SR)))
    for _ in range(n):
        m = r.choice([86, 88, 90, 93, 95, 98, 100, 102])
        y = stereo(bell(m, r.uniform(0.4, 1.0), 0.7), r.uniform(-0.8, 0.8))
        a = int(r.uniform(0, d) * SR)
        out[:, a:a + y.shape[1]] += y[:, :out.shape[1] - a]
    return norm(out)


def thump():
    t = T(0.3)
    f = 52 + 40 * np.exp(-t / 0.03)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.08) + 0.2 * lp(noise(0.3), 600) * np.exp(-t / 0.02)
    return norm(ramp(y, 0.001, 0.02))


def ring(f1, f2, bursts=2):
    d = 0.32 * bursts + 0.12 * (bursts - 1)
    t = T(d)
    sel = lp((np.sin(2 * np.pi * 17 * t) > 0).astype(float), 150)
    fr = f1 + (f2 - f1) * sel
    ph = 2 * np.pi * np.cumsum(fr) / SR
    y = np.sin(ph) + 0.3 * np.sin(2 * ph) + 0.12 * np.sin(3 * ph)
    env = np.zeros_like(t)
    for k in range(bursts):
        a = k * 0.44
        env += ((t >= a) & (t < a + 0.32)).astype(float)
    env = lp(env, 60)
    return norm(lp(y * env, 4500))


def blip(m1=78, m2=85):
    out = np.zeros(int(0.2 * SR))
    for i, m in enumerate([m1, m2]):
        f = mtof(m)
        t = T(0.09)
        y = (np.sin(2 * np.pi * f * t) + 0.15 * np.sin(4 * np.pi * f * t)) * np.sin(np.pi * np.minimum(1, t / 0.09)) ** 0.6 * np.exp(-t / 0.05)
        a = int(i * 0.065 * SR)
        out[a:a + len(y)] += y
    return norm(out)


def paper(d=0.3):
    t = T(d)
    y = sweep_bp(noise(d), 6000 * (0.4) ** (t / d), 1.5) * np.sin(np.pi * t / d) ** 1.5
    return norm(y)


def slap():
    t = T(0.05)
    return norm(bp(noise(0.05), 900, 4000) * np.exp(-t / 0.008))


def droplet():
    t = T(0.1)
    f = 700 + 1900 * (t / 0.1) ** 1.3
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.sin(np.pi * t / 0.1)
    return norm(y)


def boing(d=0.5):
    t = T(d)
    f = 260 + 380 * np.minimum(1, t / 0.12) * (1 + 0.12 * np.sin(2 * np.pi * 14 * t) * np.exp(-t / 0.2))
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.18) * np.minimum(1, t / 0.005)
    return norm(y)


def roll(d=0.8):
    t = T(d)
    y = lp(noise(d), 500) * (1 + 0.6 * np.sin(2 * np.pi * 22 * t * (1 - 0.5 * t / d)))
    y += 0.3 * bp(noise(d), 1500, 4000) * (np.sin(2 * np.pi * 11 * t) > 0.6)
    env = np.sin(np.pi * np.minimum(1, t / d)) ** 0.7
    return norm(y * env)


def engine(d, speed):
    """speed: array 0..1 (len = d*SR). firing frequency follows the truck's speed"""
    t = T(d)
    fr = 24 + 30 * speed + 1.2 * np.sin(2 * np.pi * 0.7 * t)
    ph = 2 * np.pi * np.cumsum(fr) / SR
    y = np.zeros_like(t)
    for k in range(1, 11):
        y += np.sin(k * ph + k * 0.7) / k ** 1.05
    y *= 1 + 0.25 * lp(noise(d), 30) / 0.2
    y += 0.8 * lp(noise(d), 160) * (1 + 0.5 * np.sin(ph))
    y = lp(y, 700 + 500 * speed.mean())
    env = np.minimum(1, t / 0.35) * np.minimum(1, (d - t) / 0.6)
    return norm(y * env)


def honk(d=0.2):
    t = T(d)
    y = np.zeros_like(t)
    for f in (370.0, 466.2):
        for k in range(1, 13):
            y += np.sin(2 * np.pi * f * k * t) / k
    y = lp(y, 2200) * np.minimum(1, t / 0.012) * np.minimum(1, (d - t) / 0.03)
    return norm(y)


def psst(d=0.4):
    t = T(d)
    return norm(hp(noise(d), 2500) * np.exp(-t / 0.12) * np.minimum(1, t / 0.01))


def shimmer(d=1.0):
    """logo reveal: a soft rising swell of D-major bells + a breath of noise"""
    out = np.zeros((2, int((d + 1.2) * SR)))
    for i, m in enumerate([74, 78, 81, 86, 90]):
        y = stereo(bell(m, 0.6 + 0.1 * i, 1.2), -0.6 + 0.3 * i)
        a = int(i * d / 6 * SR)
        out[:, a:a + y.shape[1]] += y
    sw = swell(d * 0.7, 1, 1500, 9000)
    out[:, :sw.shape[1]] += norm(sw) * 0.3
    return norm(out)


class FX:
    """a list of synced sound effects -> one stereo stem"""

    def __init__(s, n):
        s.bus = Bus(n)
        s.log = []

    def __call__(s, t, sig, g, pan=0.0, label=""):
        s.bus.add(sig, t, pan, g)
        s.log.append((round(t, 3), label))


L_WH, L_POP, L_TICK, L_TAP, L_COIN, L_DING, L_CHIME = 0.10, 0.10, 0.05, 0.07, 0.07, 0.10, 0.12


# ───────────────────────────────────────────── output
def wav24(path, x):
    x = np.clip(x, -1, 1)
    i = np.round(x.T * 8388607).astype("<i4").reshape(-1)
    b = i.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(SR)
        w.writeframes(b)


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


def limiter(x, ceil=0.89):
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    a = np.max(np.abs(x), axis=0)
    env = maximum_filter1d(a, 481, origin=0)
    env = uniform_filter1d(maximum_filter1d(env, 481), 241)
    g = np.minimum(1, ceil / np.maximum(env, 1e-9))
    return x * g


def render(name, song, sfx_fn):
    n = song.n
    music = song.mix()
    music *= 10 ** ((-20 - rms_db(music)) / 20)       # music bus at -20 dBFS RMS
    music = np.tanh(music * 1.3) / 1.3                 # gentle glue, no clipping
    fx = FX(n)
    sfx_fn(fx)
    sfx = fx.bus.b
    sfx = lp(hp(sfx, 120), 11000) + reverb(sfx, 0.12)
    # a soft end fade so the resolve rings out exactly at the film's last frame
    fo = int(1.0 * SR)
    for x in (music, sfx):
        x[:, -fo:] *= np.cos(np.linspace(0, np.pi / 2, fo)) ** 2
    pre = limiter(music + sfx, 0.85)
    os.makedirs(os.path.join(OUT, "stems"), exist_ok=True)
    wav24(os.path.join(OUT, "stems", f"{name}-music.wav"), music)
    wav24(os.path.join(OUT, "stems", f"{name}-sfx.wav"), sfx)
    wav24(os.path.join(OUT, "stems", f"{name}-premaster.wav"), pre)
    with open(os.path.join(OUT, "stems", f"{name}-sfx-cues.txt"), "w") as f:
        for (t, lab) in sorted(fx.log):
            if lab:
                f.write(f"{t:7.3f}  {lab}\n")
    print(f"{name}: {n / SR:.3f}s  music {rms_db(music):.1f} dBFS rms  sfx {rms_db(sfx):.1f}  peak {20 * np.log10(np.abs(pre).max()):.1f} dBFS", flush=True)
