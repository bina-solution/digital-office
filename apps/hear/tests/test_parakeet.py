#!/usr/bin/env python3
"""test_parakeet — English has its own model in «שמע» (DGO-3808): Parakeet, and the way a job reaches it.

The owner, msg 6179: everything that hears goes into hear, with the best local models for Hebrew AND English. Hebrew
is ivrit's; English was Whisper's, a multilingual model doing one language. Parakeet TDT 0.6B v2 (NVIDIA, on
sherpa-onnx) is English's own. What is tested here is everything around the recogniser, with the recogniser stood in
for (the image's real one is proven on the Dell, a real FLEURS clip):

- which engine hears a job: the one it names; else English → parakeet; anything else → ivrit, as it always was;
- a request that names parakeet in another language is refused (400), never answered in English;
- the stand-in for faster-whisper's call: every sample is heard when the VAD is off (the API's default, a voice
  note's last word, DGO-955), only speech when it is on; a window is never cut inside speech the VAD heard, and a
  word ends where its last token ends, not at its window's end (both found by the change's second reader); segments
  and words carry the file's times; an empty stretch says nothing;
- a long recording's pieces (jobs._pieces, sound not a path) reach it whole, and their times are the file's;
- the pins agree: the compose's model revision is the engine's, the image pins sherpa-onnx, the screen names it.

On the tree before this change every case fails: there was no parakeet, and English with no model went to ivrit.

Run in hear's image (it has numpy and faster-whisper), from apps/hear:  python3 tests/test_parakeet.py
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
DATA = tempfile.mkdtemp(prefix="asr-parakeet-test-")
os.environ.update(SPEECH_DATA_DIR=DATA, SPEECH_MODEL_DIR=os.path.join(DATA, "models"), SPEECH_DIARIZE="0",
                  SPEECH_IDLE_UNLOAD_SECONDS="0")

import numpy as np  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from asr import app as service  # noqa: E402
from asr import engine as eng  # noqa: E402
from asr import jobs  # noqa: E402

FAIL: list[str] = []
RATE = eng.SAMPLE_RATE
SPAN = int(eng.PARAKEET_MAX_SPAN_SECONDS * RATE)


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def wav(seconds: float, name: str) -> str:
    """A quiet hiss of this length, 16 kHz mono: what the recogniser is told it heard is the stand-in's."""
    path = os.path.join(DATA, name)
    rng = np.random.default_rng(7)
    samples = (rng.standard_normal(int(seconds * RATE)) * 30).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    return path


# ── the recogniser, stood in for: sherpa-onnx's OfflineRecognizer as _Parakeet calls it
class Stream:
    def __init__(self, rec):
        self.rec, self.n, self.result = rec, 0, None

    def accept_waveform(self, rate, samples):
        self.rec.rates.add(rate)
        self.rec.dtypes.add(str(samples.dtype))
        self.n += len(samples)


class Recogniser:
    """Every stretch says «hello number k» (tokens as SentencePiece pieces, times from the stretch's start); the
    stretch numbered `silent` says nothing."""

    def __init__(self, silent: int | None = None):
        self.heard: list[int] = []
        self.rates: set = set()
        self.dtypes: set = set()
        self.silent = silent

    def create_stream(self):
        return Stream(self)

    def decode_stream(self, s):
        k = len(self.heard)
        self.heard.append(s.n)
        if k == self.silent:
            s.result = SimpleNamespace(text="  ", tokens=[], timestamps=[])
            return
        last = max(0.0, min(s.n / RATE - 0.5, 2.0))
        # as sherpa-onnx 2.0.4 gives them (read on the Dell, 2026-12-20): tokens, their starts and their durations
        s.result = SimpleNamespace(text=f" hello number {k}", tokens=["▁hello", "▁num", "ber", f"▁{k}"],
                                   timestamps=[0.5, 1.0, 1.2, last], durations=[0.3, 0.2, 0.2, 0.3])


class Wrong:
    """The model a job must not reach."""

    def transcribe(self, *a, **kw):
        raise RuntimeError("the wrong engine heard it")


def main() -> int:
    E = eng.ENGINES

    # ── which engine hears a job
    check(eng.engine_for(None, "en") is E["parakeet"], "English with no model → parakeet")
    check(eng.engine_for(None, "EN ") is E["parakeet"], "…whatever its case and spaces")
    check(eng.engine_for("whisper", "en") is E["whisper"], "a named model wins over the language (whisper, en)")
    check(eng.engine_for("ivrit", "en") is E["ivrit"], "…and ivrit, en, is ivrit")
    for lang in ("he", "auto", None, ""):
        check(eng.engine_for(None, lang) is eng.ENGINE is E["ivrit"], f"language {lang!r} with no model → ivrit, as always")
    check(E["parakeet"].only_language == "en" and E["parakeet"].language == "en", "parakeet hears English only")
    check(E["ivrit"].only_language is None and E["whisper"].only_language is None, "the Whisper engines hear any")
    check(E["parakeet"].allow_patterns == ["*.onnx", "*.txt"], "its download takes the model's files, not the README's")

    # ── the request: the model it names, the language it gets
    def opts(language=None, model=None):
        return service._options(language, None, None, None, model=model)
    o = opts("en")
    check(o["model"] == "parakeet" and o["language"] == "en", f"POST ?language=en → parakeet, en (got {o['model']}, {o['language']})")
    try:
        o = opts(" EN ")
    except HTTPException as exc:
        o = {"model": f"HTTP {exc.status_code}", "language": exc.detail}
    check(o["model"] == "parakeet" and o["language"] == "en", f"«EN» is English too, not a 400 (got {o['model']}, {o['language']})")
    o = opts(None, "parakeet")
    check(o["model"] == "parakeet" and o["language"] == "en",
          f"model=parakeet with no language → en, not the office's default he (got {o['language']})")
    o = opts("auto", "parakeet")
    check(o["language"] == "en", "model=parakeet, language=auto → en (it hears one)")
    o = opts("he")
    check(o["model"] == "ivrit" and o["language"] == "he", "language=he → ivrit, he")
    o = opts(None)
    check(o["model"] == "ivrit" and o["language"] == service.DEFAULT_LANGUAGE, "nothing named → ivrit, the default language")
    o = opts("en", "whisper")
    check(o["model"] == "whisper" and o["language"] == "en", "model=whisper, en → whisper, as meet asks it")
    try:
        opts("he", "parakeet")
        check(False, "model=parakeet, language=he is refused")
    except HTTPException as exc:
        check(exc.status_code == 400 and "en only" in str(exc.detail), f"model=parakeet, language=he → 400 ({exc.detail})")
    check(service._model("parakeet", strict=True) == "parakeet", "the op knows the name parakeet")
    check(service._model(E["parakeet"].repo, strict=True) == "parakeet", "…and its repository's")
    check(service._model("whisper-1", strict=False) is None, "OpenAI's whisper-1 names none (the language decides)")

    # ── the windows a file is decoded in
    W = eng._Parakeet.windows
    n = 60 * RATE
    speech = [(1 * RATE, 5 * RATE), (7 * RATE, 9 * RATE), (50 * RATE, 55 * RATE)]
    check(W(n, speech, True) == speech, "vad on: the speech stretches, as they are")
    got = W(n, speech, False)
    check(got == [(0, 6 * RATE), (6 * RATE, int(29.5 * RATE)), (int(29.5 * RATE), n)],
          f"vad off: cut in the middle of each pause, first sample to last ({[(a / RATE, b / RATE) for a, b in got]})")
    for label, nn, sp in (("one stretch in 100 s", 100 * RATE, [(RATE, 3 * RATE)]), ("no speech at all", 95 * RATE, []),
                          ("speech then 70 s quiet", 90 * RATE, [(0, 10 * RATE), (80 * RATE, 85 * RATE)]),
                          # the second reader's case: a 20-s sentence at 5–25 s of a 50-s note was cut at 20 s
                          ("a 20-s sentence in a 50-s note", 50 * RATE, [(5 * RATE, 25 * RATE)]),
                          ("a sentence, then a long quiet to the end", 120 * RATE, [(2 * RATE, 8 * RATE),
                                                                                   (12 * RATE, 30 * RATE)])):
        got = W(nn, sp, False)
        contiguous = all(a[1] == b[0] for a, b in zip(got, got[1:]))
        check(got and got[0][0] == 0 and got[-1][1] == nn and contiguous, f"vad off, {label}: every sample, in order")
        check(all(b - a <= 2 * SPAN for a, b in got), f"vad off, {label}: no window over twice the span")
        inside = [a / RATE for a, _ in got[1:] if any(s < a < e for s, e in sp)]
        check(not inside, f"vad off, {label}: no cut inside speech the VAD heard ({inside})")
    check(W(50 * RATE, [(5 * RATE, 25 * RATE)], False) == [(0, 35 * RATE), (35 * RATE, 50 * RATE)],
          "…the sentence keeps half a span of quiet on each side, the rest of the quiet is its own window")
    check(W(0, [], False) == [], "an empty file: no window")

    # ── words from tokens
    def spans(ws):
        return [(w.word, round(w.start, 3), round(w.end, 3)) for w in ws]
    words = eng._words(["▁Hello", ",", "▁wor", "ld", "."], [0.0, 0.4, 0.6, 0.8, 1.0], 10.0, 12.0)
    check([w.word for w in words] == [" Hello,", " world."], f"pieces → words ({[w.word for w in words]})")
    check(spans(words) == [(" Hello,", 10.0, 10.6), (" world.", 10.6, 11.6)],
          f"no durations: a word ends WORD_TAIL after its last token, never after the next begins ({spans(words)})")
    # the second reader's case: the last word of a 30-s window ended at 30.0
    words = eng._words([" hi", " there"], [0.2, 0.6], 0.0, 30.0, [0.24, 0.32])
    check(spans(words) == [(" hi", 0.2, 0.44), (" there", 0.6, 0.92)],
          f"with durations (TDT's own): a word ends where its last token ends, not at the window's end ({spans(words)})")
    words = eng._words([" end", ".", " next"], [1.0, 1.2, 5.0], 0.0, 9.0, [0.2, 0.1, 0.3])
    check(spans(words) == [(" end.", 1.0, 1.3), (" next", 5.0, 5.3)], f"a pause is not part of the word before it ({spans(words)})")
    words = eng._words([" a", " b"], [0.0, 0.5], 0.0, 9.0, [0.1])
    check(spans(words) == [(" a", 0.0, 0.5), (" b", 0.5, 1.1)], "durations that do not match the tokens are not used")
    words = eng._words([" Hello", " world"], [0.1, 0.5], 0.0, 1.0)
    check([w.word for w in words] == [" Hello", " world"], "a piece handed on with a space begins a word too")
    check(spans(words)[-1][2] == 1.0, "…and no word ends after its stretch")
    check(eng._words(["▁a", "▁b"], [0.1], 0.0, 1.0) == [], "tokens without a time each: no words")
    check(eng._words([], [], 0.0, 1.0) == [], "no tokens: no words")

    # ── the stand-in for faster-whisper's call, on a real file
    path = wav(50.0, "fifty.wav")
    rec = Recogniser(silent=1)
    p = eng._Parakeet(rec)
    segs, info = p.transcribe(path, vad_filter=False, word_timestamps=True, language="en", beam_size=5,
                              initial_prompt="DGO", condition_on_previous_text=False, vad_parameters=None)
    check(info.language == "en" and abs(info.duration - 50.0) < 0.01, f"info: en, 50 s (got {info.language}, {info.duration})")
    check(rec.heard == [], "lazy: nothing is decoded before the segments are read (progress, cancel)")
    segs = list(segs)
    check(sum(rec.heard) == 50 * RATE, f"vad off: every sample was heard ({sum(rec.heard)} of {50 * RATE})")
    check(rec.rates == {RATE} and rec.dtypes == {"float32"}, f"16 kHz float32 to the recogniser ({rec.rates}, {rec.dtypes})")
    check(all(h <= 2 * SPAN for h in rec.heard), "no stretch over twice the span")
    check(len(segs) == len(rec.heard) - 1, f"the stretch that said nothing gave no segment ({len(segs)} of {len(rec.heard)})")
    check(all(s.text.startswith("hello number ") for s in segs), "the text, stripped")
    starts = [s.start for s in segs]
    check(starts == sorted(starts) and all(s.end >= s.start for s in segs), "segments in order, each forward")
    first = segs[0]
    check(abs(first.start - 0.5) < 1e-9 and [w.word for w in first.words] == [" hello", " number", " 0"],
          f"the first segment starts at its first word, with its words ({first.start}, {[w.word for w in first.words]})")
    check(first.words[1].start == 1.0 and abs(first.words[0].end - 0.8) < 1e-9,
          f"a word's times are the file's, its end its last token's ({first.words[0].end})")
    check(abs(first.end - 2.3) < 1e-9 and first.end == first.words[-1].end,
          f"a segment ends where its last word ends, not at its window's 20 s ({first.end})")
    segs2, _ = eng._Parakeet(Recogniser()).transcribe(path, vad_filter=False, word_timestamps=False)
    check(all(s.words is None for s in segs2), "word_timestamps off: no words")

    rec = Recogniser()
    segs, info = eng._Parakeet(rec).transcribe(path, vad_filter=True)
    list(segs)
    check(info.duration_after_vad <= info.duration and sum(rec.heard) == round(info.duration_after_vad * RATE),
          f"vad on: only speech is heard ({sum(rec.heard) / RATE:.1f} s of {info.duration:.0f})")

    rec = Recogniser()
    segs, info = eng._Parakeet(rec).transcribe(np.zeros(5 * RATE, dtype=np.float32), vad_filter=False)
    check(len(list(segs)) == 1 and sum(rec.heard) == 5 * RATE and abs(info.duration - 5.0) < 1e-9,
          "a piece that is sound already (jobs._pieces) is heard as it is")

    # ── a job in English, through the real queue and worker, in pieces
    jobs.JOBS.chunk_seconds = 60.0              # a recording over 90 s goes in pieces
    for name, engine in E.items():
        engine._model = Wrong()
    rec = Recogniser()
    E["parakeet"]._model = eng._Parakeet(rec)
    long = wav(100.0, "hundred.wav")
    job = jobs.JOBS.submit({"path": long, "name": "hundred.wav", "bytes": os.path.getsize(long), "duration": 100.0,
                            "kind": "upload"}, service._options("en", None, None, None))
    job.wait(60)
    end = time.time() + 10
    while time.time() < end and job.status not in ("completed", "failed", "cancelled"):
        time.sleep(0.05)
    check(job.status == "completed", f"an English job of 100 s completes (got {job.status}: {getattr(job, 'error', None)})")
    r = job.result or {}
    check((r.get("model") or {}).get("id") == "parakeet" and r.get("language") == "en",
          f"…heard by parakeet, in en ({(r.get('model') or {}).get('id')}, {r.get('language')})")
    check(len(rec.heard) >= 2 and abs(sum(rec.heard) - 100 * RATE) <= RATE // 10,
          f"…in more than one piece, every sample heard ({len(rec.heard)} stretches, {sum(rec.heard) / RATE:.2f} s)")
    segs = r.get("segments") or []
    times = [s["start"] for s in segs]
    check(segs and times == sorted(times) and segs[-1]["start"] > 60.0,
          f"…its times are the file's, past the first piece ({times[-1] if times else None})")
    check(all(s.get("words") for s in segs), "…with words (the API's default)")

    # ── the pins agree
    compose = (HERE / "docker-compose.yml").read_text(encoding="utf-8")
    for key, want in (("REPO", eng.PARAKEET_REPO), ("REVISION", eng.PARAKEET_REVISION)):
        m = re.search(r"SPEECH_PARAKEET_MODEL_%s=\$\{SPEECH_PARAKEET_MODEL_%s:-([^}]+)\}" % (key, key), compose)
        check(m and m.group(1) == want, f"the compose's parakeet {key.lower()} is the engine's ({m and m.group(1)})")
    check(re.search(r'pip install[^\n]*"sherpa-onnx==\d+\.\d+\.\d+"', (HERE / "Dockerfile").read_text(encoding="utf-8")),
          "the image pins sherpa-onnx")
    screen = (HERE / "static" / "app.js").read_text(encoding="utf-8")
    model_he = re.search(r"const MODEL_HE = \{(.*?)\};", screen, re.S)
    # the three built in are named by the screen; a catalogue model by its catalogue entry (DGO-4034, test_catalog)
    check(model_he and all(re.search(r"\b%s:" % k, model_he.group(1)) for k in E if E[k].entry is None),
          "the screen names every built-in model (MODEL_HE)")
    check(re.search(r"const LANG_MODEL = \{[^}]*\ben: 'parakeet'", screen), "the screen sends English to parakeet")
    check(re.search(r"^\s*fd\.append\('language', lang\);", screen, re.M) and "lang !== 'auto'" not in screen,
          "the screen sends «זיהוי אוטומטי» as auto, not as nothing (which the service heard as he)")

    print(f"\n{'ALL PASS' if not FAIL else f'{len(FAIL)} FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
