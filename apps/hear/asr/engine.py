"""The transcription engines: the models (ivrit, whisper, parakeet), each loaded on demand, one in memory at a time,
released when nobody is talking.

Why this file is shaped the way it is (all of it measured on the office host, 2 vCPU, no GPU —
see context/private/docs/local-asr-research.md):

  * A cold load of the model is 58 s and peaks at ~2.5 GB while CTranslate2 quantises fp16 -> int8
    in RAM, even though the resident set afterwards is ~1.0 GB. So the model is NEVER loaded at
    import time: the first job pays for it, and the office boots without it.
  * Reloading from page cache costs 10-16 s, which is cheap enough that dropping the model after
    `SPEECH_IDLE_UNLOAD_SECONDS` (default 300) of silence is strictly better than holding 1 GB on a
    7 GB box shared with n8n, postgres and the console.
  * One worker, and it is pinned to one CPU thread. Measured: 2 threads give ~20% over 1 thread for
    this model, and the whole point is that the office keeps a core.

The model is a PINNED artifact, not "whatever huggingface serves today": repo + revision live in
the environment, the downloaded tree carries a `.ready` marker naming the revision it was fetched
at, and a marker that does not match triggers a re-fetch. That is the same discipline as the Docker
pin, and it is what makes "the model changed" a decision rather than a drift.

TWO MODELS, ONE IN MEMORY (DGO-955, the owner 2026-10-22: «לתמלל בשתי השפות … בשפה שהדברים נאמרו»).
`ivrit` (the default) is ivrit.ai's Whisper, tuned on Hebrew: it is the Hebrew transcript, and it
writes English speech badly (the owner: «דיברתי רוב הזמן באנגלית וקיבלתי תמלול די גרוע»). `whisper` is the same Whisper
large-v3-turbo as OpenAI trained it: the English transcript, and any language as spoken. A job names
the one it wants. Only one is ever loaded: loading one releases the other first, because the box
that runs this has room for one (vps1: a 2.5 GB cap, ~1 GB free on the host).

ENGLISH HAS ITS OWN MODEL (DGO-3808, the owner's msg 6179: «המודלים המקומיים הכי טובים לעברית ואנגלית»).
`parakeet` is NVIDIA's Parakeet-TDT 0.6B v2, int8 for sherpa-onnx. Measured on the Dell, one core, 16 FLEURS
en_us clips (ci-artifacts/dgo-3807): WER 3.9% at 0.9x real time, 1.0 GB — Whisper turbo is ~13x slower there.
It hears English only, so a job that names no model and says `en` is heard by it; Hebrew stays ivrit's.
"""

from __future__ import annotations

import ctypes
import gc
import json
import logging
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Iterator

from . import card

LOG = logging.getLogger("asr.engine")

DEFAULT_REPO = "ivrit-ai/whisper-large-v3-turbo-ct2"
# Pinned 2026-10-07 (huggingface.co/api/models/ivrit-ai/whisper-large-v3-turbo-ct2 -> sha).
DEFAULT_REVISION = "72ad623a37947395efcc3933132353790e5a12f5"
# OpenAI's Whisper large-v3-turbo, converted to CTranslate2 (the format faster-whisper loads).
# Pinned 2026-10-22 (huggingface.co/api/models/deepdml/faster-whisper-large-v3-turbo-ct2 -> sha).
WHISPER_REPO = "deepdml/faster-whisper-large-v3-turbo-ct2"
WHISPER_REVISION = "4df90f75321148c3a29a9e2351b7ddf8f5b115a8"
# NVIDIA Parakeet-TDT 0.6B v2 (CC-BY-4.0), int8 for sherpa-onnx's NeMo transducer: four files, ~660 MB.
# Pinned 2026-12-19 for the measurement of DGO-3807 (huggingface.co/api/models/csukuangfj/… -> sha).
PARAKEET_REPO = "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
PARAKEET_REVISION = "84b478d541cdbf0c296a7ab5f1e20a6f8f998114"
#: the longest stretch handed to Parakeet at once: Silero cuts speech at a pause, and a stretch with none is cut here
PARAKEET_MAX_SPAN_SECONDS = 20.0
#: how long a word's last token lasts when the recogniser gives no durations (Parakeet TDT gives them)
WORD_TAIL = 0.6
SAMPLE_RATE = 16000


def _env(name: str, default: str) -> str:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


# glibc's own knobs (malloc.h); another C library has neither, and nothing is tuned there
_M_TRIM_THRESHOLD, _M_MMAP_THRESHOLD = -1, -3


def _glibc() -> Any:
    try:
        libc = ctypes.CDLL("libc.so.6")
    except OSError:
        return None
    if not (hasattr(libc, "mallopt") and hasattr(libc, "malloc_trim")):
        return None
    libc.mallopt.argtypes = [ctypes.c_int, ctypes.c_int]
    libc.malloc_trim.argtypes = [ctypes.c_size_t]
    return libc


_LIBC = _glibc()


@contextmanager
def _heap_for_a_load() -> Iterator[None]:
    """While a model loads, every block from 128 KiB up is mapped on its own, so it goes back to the
    system whole when it is freed; after the load, the most glibc's own moving thresholds reach (32 MiB
    / 64 MiB), and what the load freed inside the heap (holes an earlier job left) goes back too.

    Measured 2026-10-22 (DGO-955; the pinned models, faster-whisper 1.2.1, ctranslate2 4.8.3): CTranslate2
    quantises fp16 to int8 in RAM, and glibc keeps the freed fp16 copy inside the process — 1.68 GB
    resident after a load — and a model loaded after the other one was released lands on that
    fragmented heap: 2.4 GB, and the worst over ivrit → Whisper → ivrit was 2.59 GB on three-minute
    pieces, over vps1's 2.5 GB cap (malloc_trim alone: 2.35 GB). Like this, every load is ~0.95 GB
    however many came before, and that worst is 1.66 GB, at the same speed (rtf 0.323 against 0.325).
    The same knobs for the whole process (MALLOC_MMAP_THRESHOLD_) made the transcription 18-30 %
    slower: the inference's own blocks are better kept in the heap."""
    if _LIBC is None:
        yield
        return
    _LIBC.mallopt(_M_MMAP_THRESHOLD, 128 * 1024)
    _LIBC.mallopt(_M_TRIM_THRESHOLD, 128 * 1024)
    try:
        yield
    finally:
        _LIBC.mallopt(_M_MMAP_THRESHOLD, 32 * 1024 * 1024)
        _LIBC.mallopt(_M_TRIM_THRESHOLD, 64 * 1024 * 1024)
        _LIBC.malloc_trim(0)


@dataclass
class EngineState:
    state: str = "absent"            # absent | cached | downloading | loading | ready | error
    repo: str = ""
    revision: str = ""
    bytes: int = 0
    load_seconds: float | None = None
    loads: int = 0
    last_used: float | None = None
    last_error: str | None = None
    busy: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self, *, idle_seconds: int) -> dict[str, Any]:
        age = None if self.last_used is None else round(time.time() - self.last_used, 1)
        return {
            "state": self.state,
            "repo": self.repo,
            "revision": self.revision,
            "bytes": self.bytes,
            "load_seconds": self.load_seconds,
            "loads": self.loads,
            "idle_seconds": age,
            "unload_after_seconds": idle_seconds,
            "busy": self.busy,
            "last_error": self.last_error,
            **self.detail,
        }


class Engine:
    #: the files of the repository a download takes (None: all of it)
    allow_patterns: list[str] | None = None
    #: the one language the model hears, when it hears one only (a request for another is refused)
    only_language: str | None = None
    #: a small model (the catalogue's, DGO-4034): it loads beside the big one and evicts only small ones (acquire)
    small: bool = False
    #: the catalogue entry the engine was made from (catalog.json); None for the three built in
    entry: dict[str, Any] | None = None
    #: what the catalogue says of a built-in one (its size, its WER) — the screen's, never its engine's
    entry_info: dict[str, Any] | None = None
    #: the same model for the machine's graphics card, when there is one to run it on (card.py)
    on_card: card.Weights | None = None

    def __init__(self, name: str = "ivrit", env: str = "SPEECH_MODEL", repo: str = DEFAULT_REPO,
                 revision: str = DEFAULT_REVISION, language: str = "auto") -> None:
        self.name = name
        #: what the model is for, as /v1/models says it: `he` (ivrit), `auto` (Whisper, any language), `en`
        self.language = language
        self.repo = _env(env + "_REPO", repo)
        self.revision = _env(env + "_REVISION", revision)
        self.model_root = _env("SPEECH_MODEL_DIR", "/data/models")
        self.compute_type = _env("SPEECH_COMPUTE_TYPE", "int8")
        self.cpu_threads = int(_env("SPEECH_CPU_THREADS", "1"))
        self.idle_unload_seconds = int(_env("SPEECH_IDLE_UNLOAD_SECONDS", "300"))
        self._state = EngineState(repo=self.repo, revision=self.revision, detail={"name": name})
        # set once we have looked at the volume, so a health probe never walks 1.6 GB of files
        self._disk_checked = False
        self._model: Any = None
        # True when the LAST session() call had to load the model — the caller reports the load
        # time as its own number instead of hiding it inside "how long the transcription took".
        self.loaded_just_now = False
        self._lock = threading.RLock()
        self._in_use = 0
        self._last_used = 0.0
        self._stop = threading.Event()
        threading.Thread(target=self._idle_loop, name="asr-idle", daemon=True).start()

    # ── the model on disk ────────────────────────────────────────────────────────────────
    @property
    def model_dir(self) -> str:
        # a catalogue model's folder carries its owner too (two owners publish a «whisper-small»); the three built
        # in keep the folder the office already holds them in. One repository that holds a model per language (`pack`:
        # TinyASR) is a folder for each: with one folder, the second was «on disk» without its file
        name = self.repo.replace("/", "--") if self.entry else self.repo.split("/")[-1]
        pack = ((self.entry or {}).get("runtime") or {}).get("pack")
        return os.path.join(self.model_root, f"{name}--{pack}" if pack else name)

    def _marker(self) -> str:
        return os.path.join(self.model_dir, ".ready")

    def refresh_disk(self) -> None:
        """One look at the volume, then remember it — a restart must not report 'absent' for a
        model that is sitting right there, and health must not cost a directory walk per probe."""
        if self._disk_checked or self._model is not None:
            return
        self._disk_checked = True
        if self.model_present():
            self._state.bytes = self._dir_bytes()
            self._state.state = "cached"

    def model_present(self) -> bool:
        try:
            with open(self._marker(), "r", encoding="utf-8") as f:
                return f.read().strip() == self.revision
        except OSError:
            return False

    def _dir_bytes(self) -> int:
        total = 0
        for root, _dirs, files in os.walk(self.model_dir):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
        return total

    def ensure_model(self) -> str:
        """Fetch the pinned revision once, into the volume. Safe to call repeatedly, and from several threads: one
        fetches, the others wait for it OUTSIDE the lock — the fetcher takes the lock to say it is done, so a wait
        inside it was a hang for good (a download from the screen and a job for the same model: DGO-4034's second
        reader). A catalogue model is fetched only when the disk keeps its reserve after it (room_for)."""
        while True:
            with self._lock:
                if self.model_present():
                    self._state.bytes = self._dir_bytes()
                    return self.model_dir
                if self._state.state != "downloading":
                    if self.entry is not None:
                        room_for(self, hold=True)
                    self._state.state = "downloading"
                    self._state.last_error = None
                    break
            time.sleep(0.5)
        try:
            from huggingface_hub import snapshot_download

            os.makedirs(self.model_root, exist_ok=True)
            LOG.info("fetching model %s@%s", self.repo, self.revision)
            t0 = time.time()
            snapshot_download(repo_id=self.repo, revision=self.revision, local_dir=self.model_dir,
                              allow_patterns=self.allow_patterns)
            with open(self._marker(), "w", encoding="utf-8") as f:
                f.write(self.revision)
            with self._lock:
                self._state.detail["download_seconds"] = round(time.time() - t0, 1)
                self._state.bytes = self._dir_bytes()
                self._state.state = "cached"
                self._disk_checked = True
            LOG.info("model ready (%d bytes)", self._state.bytes)
        except Exception as exc:  # noqa: BLE001 - the caller decides what a failure means
            with self._lock:
                self._state.state = "error"
                self._state.last_error = f"{type(exc).__name__}: {exc}"
            LOG.exception("model fetch failed")
            raise
        finally:
            with _FETCH_LOCK:
                _FETCHING.pop(self.name, None)
        return self.model_dir

    def discard_model(self) -> None:
        """Throw away a partial/broken download so the next call fetches cleanly."""
        with self._lock:
            self._model = None
            shutil.rmtree(self.model_dir, ignore_errors=True)
            self._state.state = "absent"
            self._state.bytes = 0
            self._disk_checked = True

    # ── the model in RAM ─────────────────────────────────────────────────────────────────
    def _open(self, path: str) -> Any:
        """The model in RAM: anything with faster-whisper's transcribe(path, **kw) -> (segments, info)."""
        from faster_whisper import WhisperModel

        return WhisperModel(
            path,
            device="cpu",
            compute_type=self.compute_type,
            cpu_threads=self.cpu_threads,
            num_workers=1,
        )

    @property
    def compute(self) -> str:
        """What the model runs on now: `vulkan` on the card, else the CPU's own type."""
        return getattr(self._model, "compute", None) or self.compute_type

    def _card_is_free_again(self) -> bool:
        """The CPU hears because the card was held, had failed or had no model yet — and now it would take it. Without
        this a busy service, whose model is never idle, stayed on the CPU for good."""
        return bool(self.on_card and self._model is not None and not self._in_use
                    and self.compute != "vulkan" and card.can(self.on_card, self.model_root))

    def _load(self) -> None:
        path = self.ensure_model()
        # a repository that keeps its CTranslate2 model in a folder of its own (catalog `runtime.subdir`)
        sub = ((self.entry or {}).get("runtime") or {}).get("subdir")
        if sub:
            path = os.path.join(path, sub)
        t0 = time.time()

        def on_cpu() -> Any:
            with _heap_for_a_load():
                return self._open(path)

        self._model = (self.on_card and card.open_on_card(self.on_card, self.model_root, on_cpu)) or on_cpu()
        self._state.detail["compute"] = self.compute
        self._state.load_seconds = round(time.time() - t0, 1)
        self._state.loads += 1
        LOG.info("model loaded in %.1fs (compute=%s threads=%d)", self._state.load_seconds, self.compute, self.cpu_threads)

    def unload(self, *, reason: str) -> None:
        with self._lock:
            if self._model is None or self._in_use:
                return
            if hasattr(self._model, "close"):
                self._model.close()     # the card's memory goes back with its process
            self._model = None
            gc.collect()
            if _LIBC is not None:
                _LIBC.malloc_trim(0)   # what the transcription left in the heap goes back too
            self._state.state = "cached" if self.model_present() else "absent"
            LOG.info("model released (%s), now %s", reason, self._state.state)

    def _idle_loop(self) -> None:
        while not self._stop.wait(30):
            if self.idle_unload_seconds <= 0 or self._in_use:
                continue
            if self._model is not None and (time.time() - self._last_used) > self.idle_unload_seconds:
                self.unload(reason=f"idle {self.idle_unload_seconds}s")

    @contextmanager
    def session(self) -> Iterator["Engine"]:
        """Hold the model for the duration of one job; it cannot be unloaded meanwhile."""
        self.acquire()
        try:
            yield self
        finally:
            self.release()

    def acquire(self) -> "Engine":
        """session()'s first half, for a hold that outlives one call (a live stream, live.py): the model is loaded
        and cannot be unloaded until release().

        One model in memory: every other one goes first (outside this lock: no two locks held), except one held —
        unload() never takes a model in use, so a live stream's model stays while the big model writes the accurate
        text. A SMALL model (the catalogue's, under SMALL_MODEL_MB on disk — a streaming Hebrew zipformer is 72 MB
        and ~200 MB resident) loads beside the big one: it evicts only the other small ones. Idle small ones never
        pile up beside the big one: ivrit + an idle omniASR (365 MB) was an OOM at the 2.5 GB cap (DGO-4034)."""
        if self._card_is_free_again():
            self.unload(reason="the card can hear it")
        if self._model is None:
            for other in list(ENGINES.values()):
                if other is not self and (other.small or not self.small):
                    other.unload(reason=f"{self.name} is needed")
            # the fetch, before the lock: a download another thread runs is waited for here, where its end can be told
            try:
                self.ensure_model()
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._state.state = "error"
                    self._state.last_error = str(exc) if isinstance(exc, NoRoom) else f"{type(exc).__name__}: {exc}"
                raise
        with self._lock:
            self.loaded_just_now = self._model is None
            if self._model is None:
                self._state.state = "loading"
                self._state.last_error = None
                try:
                    self._load()
                except Exception as exc:  # noqa: BLE001
                    self._state.state = "error"
                    self._state.last_error = f"{type(exc).__name__}: {exc}"
                    raise
            self._state.state = "ready"
            self._state.busy = True
            self._in_use += 1
        return self

    def release(self) -> None:
        with self._lock:
            self._in_use = max(0, self._in_use - 1)
            self._last_used = time.time()
            self._state.last_used = self._last_used
            self._state.busy = self._in_use > 0

    def transcribe(self, path: str, **kwargs: Any):
        """(generator of Segment, TranscriptionInfo) — the generator is lazy: work happens on
        iteration, which is what lets the worker report progress and honour a cancel."""
        if self._model is None:
            raise RuntimeError("model not loaded — use engine.session()")
        return self._model.transcribe(path, **kwargs)

    def state(self) -> dict[str, Any]:
        self.refresh_disk()
        return self._state.as_dict(idle_seconds=self.idle_unload_seconds)


def _words(tokens: list[str], times: list[float], start: float, end: float,
           durations: list[float] | None = None) -> list[Any]:
    """Words with their times, from Parakeet's tokens: a SentencePiece piece that starts with ▁ (sherpa-onnx 2.0.4
    hands it on as a space) begins a word. A word ends where its last token ends — the token's duration, TDT's own
    (sherpa-onnx gives one per token); without durations, WORD_TAIL after that token begins — and never after the next
    word begins or the stretch ends: a pause is not part of the word before it (the second reader of DGO-3808 saw the
    last word of a window held to the window's end). Times are the stretch's own, moved to the file's by `start`.
    Tokens without a time each: no words."""
    if not tokens or len(tokens) != len(times):
        return []
    durs = list(durations) if durations is not None and len(durations) == len(tokens) else None
    spans: list[list[Any]] = []          # [word, its start, where its last token ends]
    for i, (tok, t) in enumerate(zip(tokens, times)):
        piece = tok.replace("▁", " ")
        t0 = start + float(t)
        t1 = t0 + (float(durs[i]) if durs else WORD_TAIL)
        if piece.startswith(" ") or not spans:
            spans.append([piece.strip(), t0, t1])
        else:
            spans[-1][0] += piece
            spans[-1][2] = t1
    out = []
    for i, (word, t0, t1) in enumerate(spans):
        if not word:
            continue
        nxt = spans[i + 1][1] if i + 1 < len(spans) else end
        out.append(SimpleNamespace(word=" " + word, start=t0, end=max(t0, min(t1, nxt, end)), probability=1.0))
    return out


class _Parakeet:
    """sherpa-onnx's NeMo transducer behind faster-whisper's own call, so the job runner, its pieces, progress,
    cancel and the speakers' pass take it unchanged: transcribe(path, **kw) -> (lazy segments, info).

    Parakeet decodes a stretch whole, so the audio is cut first, by Silero's VAD (faster-whisper's, already in the
    image), its stretches of speech at most PARAKEET_MAX_SPAN_SECONDS. With the job's vad ON only those stretches
    are decoded, as Whisper's vad_filter does. With it OFF — the API's default, because Silero once dropped a voice
    note's last word — every sample is still heard: the VAD only says WHERE to cut, always in quiet (windows()).
    Each window is one segment, timed by its tokens when they carry times. The language, the beam, the prompt and
    Whisper's other knobs mean nothing to it."""

    def __init__(self, recognizer: Any, language: str = "en") -> None:
        self.recognizer = recognizer
        #: what info.language says: the one language the model hears, else what the job asked for (set per call)
        self.language = language

    def _decode(self, samples: Any) -> Any:
        """One window's samples → the recogniser's result (text, tokens, timestamps, durations)."""
        stream = self.recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples)
        self.recognizer.decode_stream(stream)
        return stream.result

    @staticmethod
    def windows(n: int, speech: list[tuple[int, int]], vad_filter: bool) -> list[tuple[int, int]]:
        """The (start, end) samples decoded one at a time; `speech` is the VAD's stretches, in order (each at most the
        span: the VAD splits a longer one). With vad off each stretch owns the samples from the middle of the pause
        before it to the middle of the pause after it; when that is longer than twice the span, the stretch keeps
        half a span of quiet on each side and the rest of the quiet is cut by itself, every span — a cut never
        falls inside speech the VAD heard (the second reader's finding, DGO-3808)."""
        if vad_filter:
            return list(speech)
        step = int(PARAKEET_MAX_SPAN_SECONDS * SAMPLE_RATE)
        out: list[tuple[int, int]] = []

        def quiet(a: int, b: int) -> None:
            while b - a > step:
                out.append((a, a + step))
                a += step
            if b > a:
                out.append((a, b))

        if not speech:
            quiet(0, n)
            return out
        cuts = [0] + [(a_end + b_start) // 2 for (_, a_end), (b_start, _) in zip(speech, speech[1:])] + [n]
        for (a, b), (s, e) in zip(zip(cuts, cuts[1:]), speech):
            if b - a <= 2 * step:
                out.append((a, b))
                continue
            lo, hi = max(a, s - step // 2), min(b, e + step // 2)
            quiet(a, lo)
            out.append((lo, hi))
            quiet(hi, b)
        return out

    def transcribe(self, source: Any, *, vad_filter: bool = True, word_timestamps: bool = False, **_whisper: Any):
        """`source`: a file, or — a long recording's piece (jobs._pieces) — its sound already, float32 mono at
        16 kHz, as faster-whisper's own transcribe takes either."""
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        audio = (np.asarray(source, dtype=np.float32) if isinstance(source, np.ndarray)
                 else decode_audio(source, sampling_rate=SAMPLE_RATE))
        speech = [(s["start"], s["end"]) for s in get_speech_timestamps(audio, VadOptions(
            min_silence_duration_ms=500, max_speech_duration_s=PARAKEET_MAX_SPAN_SECONDS, speech_pad_ms=200))]
        spans = self.windows(len(audio), speech, vad_filter)
        # a model of one language says it; a model of many says what the job asked for
        language = self.language if self.language != "auto" else (_whisper.get("language") or "auto")
        info = SimpleNamespace(language=language, language_probability=1.0, duration=len(audio) / SAMPLE_RATE,
                               duration_after_vad=sum(e - s for s, e in spans) / SAMPLE_RATE)

        def segments() -> Iterator[Any]:
            for s, e in spans:
                result = self._decode(audio[s:e])
                text = (getattr(result, "text", None) or "").strip()
                if not text:
                    continue
                t0, t1 = s / SAMPLE_RATE, e / SAMPLE_RATE
                words = _words(list(getattr(result, "tokens", []) or []),
                               list(getattr(result, "timestamps", []) or []), t0, t1,
                               list(getattr(result, "durations", []) or []))
                # the segment runs from its first word to the end of its last
                start = words[0].start if words else t0
                end = words[-1].end if words else t1
                yield SimpleNamespace(start=start, end=max(start, end), text=text, avg_logprob=0.0,
                                      words=words if word_timestamps and words else None)

        return segments(), info


class ParakeetEngine(Engine):
    """`parakeet`: English, by NVIDIA's Parakeet-TDT 0.6B v2 on sherpa-onnx (DGO-3808)."""
    allow_patterns = ["*.onnx", "*.txt"]
    only_language = "en"

    def _open(self, path: str) -> Any:
        import sherpa_onnx

        def at(name: str) -> str:
            return os.path.join(path, name)

        return _Parakeet(sherpa_onnx.OfflineRecognizer.from_transducer(
            tokens=at("tokens.txt"), encoder=at("encoder.int8.onnx"), decoder=at("decoder.int8.onnx"),
            joiner=at("joiner.int8.onnx"), model_type="nemo_transducer", num_threads=self.cpu_threads,
            decoding_method="greedy_search"))


class _SherpaOnline(_Parakeet):
    """A STREAMING recogniser (sherpa-onnx's OnlineRecognizer — ivrit.ai's Hebrew zipformer2, DGO-4034). A file is
    heard the way Parakeet hears one (Silero's windows, a segment each); a live stream (live.py) is fed as the words
    come, and says what it has heard so far after every piece."""

    #: quiet fed after a window, so the model's look-ahead lets the last word out (measured, DGO-3807's bench: 1.5 s)
    TAIL_SECONDS = 1.5

    def _decode(self, samples: Any) -> Any:
        import numpy as np

        rec = self.recognizer
        stream = rec.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples)
        stream.accept_waveform(SAMPLE_RATE, np.zeros(int(self.TAIL_SECONDS * SAMPLE_RATE), dtype=np.float32))
        stream.input_finished()
        while rec.is_ready(stream):
            rec.decode_stream(stream)
        return rec.get_result_all(stream)

    def open_live(self, language: str | None = None) -> "LiveStream":
        return LiveStream(self.recognizer, self.TAIL_SECONDS)


def _text_of(result: Any) -> str:
    """sherpa's get_result: a str in 2.x, an object with .text in older wheels."""
    return (result if isinstance(result, str) else getattr(result, "text", "") or "").strip()


class LiveStream:
    """One person talking, heard while they talk: pieces of sound in, the words so far out. A pause the recogniser
    calls the end of an utterance (its endpoint rules) closes a line; what follows is the next line's partial."""

    def __init__(self, recognizer: Any, tail_seconds: float = 1.5) -> None:
        self.rec = recognizer
        self.stream = recognizer.create_stream()
        self.tail_seconds = tail_seconds
        self.lines: list[str] = []
        self.heard_seconds = 0.0

    def _run(self) -> str:
        while self.rec.is_ready(self.stream):
            self.rec.decode_stream(self.stream)
        return _text_of(self.rec.get_result(self.stream))

    def feed(self, samples: Any) -> dict[str, Any]:
        self.stream.accept_waveform(SAMPLE_RATE, samples)
        self.heard_seconds += len(samples) / SAMPLE_RATE
        partial = self._run()
        if self.rec.is_endpoint(self.stream):
            # any endpoint resets — a long quiet one too, else the first word after it is a line of its own
            if partial:
                self.lines.append(partial)
            self.rec.reset(self.stream)
            partial = ""
        return {"lines": list(self.lines), "partial": partial, "heard_seconds": round(self.heard_seconds, 2)}

    def finish(self) -> dict[str, Any]:
        import numpy as np

        self.stream.accept_waveform(SAMPLE_RATE, np.zeros(int(self.tail_seconds * SAMPLE_RATE), dtype=np.float32))
        self.stream.input_finished()
        last = self._run()
        if last:
            self.lines.append(last)
        return {"lines": list(self.lines), "partial": "", "heard_seconds": round(self.heard_seconds, 2),
                "text": " ".join(self.lines)}


class SherpaEngine(Engine):
    """A catalogue model (catalog.json, DGO-4034) that runs on sherpa-onnx. Its entry's `runtime` says which of
    sherpa's recognisers builds it — `kind` sherpa-offline | sherpa-online, `ctor` the from_… constructor — the files
    it takes (`files`: argument → path inside the download) and any other argument (`args`)."""

    def _open(self, path: str) -> Any:
        import sherpa_onnx

        rt = (self.entry or {}).get("runtime") or {}
        online = rt.get("kind") == "sherpa-online"
        kw: dict[str, Any] = {arg: os.path.join(path, rel) for arg, rel in (rt.get("files") or {}).items()}
        kw.update(rt.get("args") or {})
        kw["num_threads"] = self.cpu_threads
        if online:
            # a live stream closes a line at a pause (LiveStream.feed); a file never asks
            kw.setdefault("enable_endpoint_detection", True)
        cls = sherpa_onnx.OnlineRecognizer if online else sherpa_onnx.OfflineRecognizer
        recognizer = getattr(cls, rt["ctor"])(**kw)
        return (_SherpaOnline if online else _Parakeet)(recognizer, self.only_language or "auto")


class TinyEngine(Engine):
    """A catalogue model that runs on Telegram's own engine, TinyASR (tiny.py): its entry's `runtime.files` names the
    language pack (`model`) and the VAD beside it (`vad`), `pack` the pack's own folder."""

    def _open(self, path: str) -> Any:
        from .tiny import Tiny

        files = self.entry["runtime"]["files"]
        return Tiny(os.path.join(path, files["model"]), os.path.join(path, files["vad"]),
                    self.only_language or "auto", self.cpu_threads)


ENGINES = {
    "ivrit": Engine("ivrit", "SPEECH_MODEL", DEFAULT_REPO, DEFAULT_REVISION, language="he"),
    "whisper": Engine("whisper", "SPEECH_WHISPER_MODEL", WHISPER_REPO, WHISPER_REVISION, language="auto"),
    "parakeet": ParakeetEngine("parakeet", "SPEECH_PARAKEET_MODEL", PARAKEET_REPO, PARAKEET_REVISION, language="en"),
}
ENGINES["ivrit"].on_card = card.IVRIT
ENGINE = ENGINES["ivrit"]   # the default: a job that names no model is transcribed as Hebrew always was

# ── the catalogue (DGO-4034, the owner's msg 7404) ───────────────────────────────────────────────────────────────
# «שיהיה בשמע מאגר עדכני של כל המודלים שיש בעולם היום (להורדה) לתמלול בשפות שלנו … ושאוכל מהתצוגה לבחור». Every
# model researched is an entry of catalog.json; one this engine can run (`runtime.kind` faster-whisper,
# sherpa-offline, sherpa-online or tinyasr) is an engine here, downloaded only when someone asks (catalog.download), and the
# one chosen for a language on the screen hears that language (engine_for). The three above stay as they were.

#: a catalogue model this size or smaller on disk may stay in memory beside a big one (Engine.acquire): the streaming
#: ones (~70 MB) and the tiny ones — not omniASR (365 MB), which beside ivrit was an OOM at the 2.5 GB cap
SMALL_MODEL_MB = float(_env("SPEECH_SMALL_MODEL_MB", "200"))
#: what a catalogue model's download must leave free on the models' disk (the office's other apps live there too)
DISK_RESERVE_MB = float(_env("SPEECH_DISK_RESERVE_MB", "3000"))
#: the catalogue downloads running now, name → MB: each one's room counts the others' (room_for)
_FETCHING: dict[str, float] = {}
_FETCH_LOCK = threading.Lock()


class NoRoom(Exception):
    """A catalogue model the disk has no room for: its download would leave less than DISK_RESERVE_MB."""


def room_for(engine: "Engine", *, hold: bool = False) -> None:
    """Refuse (NoRoom) a catalogue model's download that would leave the disk under its reserve, counting the
    downloads already running. Every download goes through here — the screen's, a job's or a live stream's that names
    a model not on disk (ensure_model), not only the screen's (DGO-4034's second reader). hold: count this one too,
    until its fetch ends."""
    size_mb = float(((engine.entry or engine.entry_info or {}).get("size_mb")) or 0)
    os.makedirs(engine.model_root, exist_ok=True)
    free_mb = shutil.disk_usage(engine.model_root).free / 1e6
    with _FETCH_LOCK:
        running = sum(mb for name, mb in _FETCHING.items() if name != engine.name)
        if size_mb and free_mb - running - size_mb < DISK_RESERVE_MB:
            raise NoRoom(f"אין מספיק מקום בדיסק: המודל {size_mb:.0f}MB, פנוי {free_mb - running:.0f}MB, "
                         f"וצריך להשאיר {DISK_RESERVE_MB:.0f}MB לשאר הלשכה")
        if hold:
            _FETCHING[engine.name] = size_mb


def hears(engine: "Engine", lang: str) -> bool:
    """Whether a model hears a language: its catalogue entry's languages (the three built in have one too —
    `only_language` alone let ivrit be chosen for English: DGO-4034's second reader)."""
    langs = (engine.entry or engine.entry_info or {}).get("languages")
    if langs:
        return lang in langs
    return not engine.only_language or engine.only_language == lang
RUNNABLE = ("faster-whisper", "sherpa-offline", "sherpa-online", "tinyasr")
#: …and the ones of them that hear a person while they talk (live.py): their model has open_live()
LIVE_KINDS = ("sherpa-online", "tinyasr")
#: what the screen may choose: the model for each language, and each language's live (fast, first-draft) model
ROLES = ("he", "en", "live_he", "live_en")


def catalog_entries() -> list[dict[str, Any]]:
    path = _env("SPEECH_CATALOG", os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog.json"))
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        english = doc.get("en") or {}
        # each entry with its own words in English beside it: the screen picks by the office's language (DGO-3313)
        return [{**entry, "en": english.get(entry.get("id")) or {}} for entry in doc.get("models") or []]
    except (OSError, ValueError) as exc:
        LOG.warning("no model catalogue at %s: %s", path, exc)
        return []


def _from_entry(entry: dict[str, Any]) -> Engine | None:
    rt = entry.get("runtime") or {}
    if rt.get("kind") not in RUNNABLE or not entry.get("repo") or not entry.get("revision"):
        return None
    langs = [lang for lang in entry.get("languages") or [] if lang]
    cls = {"faster-whisper": Engine, "tinyasr": TinyEngine}.get(rt["kind"], SherpaEngine)
    engine = cls(entry["id"], "SPEECH_CATALOG_" + re.sub(r"\W", "_", entry["id"]).upper(), entry["repo"],
                 entry["revision"], language=langs[0] if len(langs) == 1 else "auto")
    engine.entry = entry
    engine.allow_patterns = rt.get("allow_patterns")
    engine.only_language = langs[0] if len(langs) == 1 else None
    engine.small = 0 < float(entry.get("size_mb") or 0) <= SMALL_MODEL_MB
    return engine


def _load_catalog() -> None:
    for entry in catalog_entries():
        key = entry.get("id") or ""
        if entry.get("builtin") in ENGINES:
            ENGINES[entry["builtin"]].entry_info = entry     # what the screen says of it; its engine is unchanged
            continue
        if not key or key in ENGINES:
            continue
        engine = _from_entry(entry)
        if engine is not None:
            ENGINES[key] = engine


class Choices:
    """The model chosen on the screen for each role (ROLES), kept in the data folder (models.json) so a restart
    keeps it. A role nobody chose is the catalogue's `default_for`, else the built-in rule (engine_for)."""

    def __init__(self) -> None:
        self.path = os.path.join(_env("SPEECH_DATA_DIR", "/data"), "models.json")
        self._lock = threading.Lock()

    def _read(self) -> dict[str, str]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return {k: v for k, v in (data.get("chosen") or {}).items() if k in ROLES and isinstance(v, str)}
        except (OSError, ValueError):
            return {}

    def all(self) -> dict[str, str | None]:
        chosen = self._read()
        out: dict[str, str | None] = {}
        for role in ROLES:
            out[role] = chosen.get(role) or next(
                (e.name for e in list(ENGINES.values()) if e.entry and role in (e.entry.get("default_for") or [])), None)
        return out

    def get(self, role: str) -> str | None:
        return self.all().get(role)

    def set(self, role: str, model: str | None, *, by: str = "") -> dict[str, str | None]:
        if role not in ROLES:
            raise ValueError(f"unknown role '{role}' (use one of {', '.join(ROLES)})")
        with self._lock:
            chosen = self._read()
            if model:
                chosen[role] = model
            else:
                chosen.pop(role, None)
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"chosen": chosen, "by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                          f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        LOG.info("model for %s is now %s (%s)", role, model or "the default", by or "-")
        return self.all()


CHOICES = Choices()
_load_catalog()


def _chosen(role: str) -> Engine | None:
    """The engine chosen for a role, once it can hear: a catalogue model only when it is on disk (a job never waits
    for a download); a built-in one always (it fetches itself, as it always did)."""
    engine = ENGINES.get(CHOICES.get(role) or "")
    if engine is None or (engine.entry is not None and not engine.model_present()):
        return None
    return engine


#: the names a caller gives for «the fast one» — the language's live model (DGO-4034: «תמלול ראשוני מהיר»)
LIVE_NAMES = ("live", "fast")


def engine_for(model: str | None, language: str | None) -> Engine:
    """The engine that hears a job: the one it names; `live`/`fast` = the language's live model; else the model
    chosen for its language on the screen; else its language's own — English by parakeet (Whisper on an office
    without it), any other language by the default, as it always was."""
    lang = (language or "").strip().lower()
    if model and model in ENGINES:
        return ENGINES[model]
    if model in LIVE_NAMES:
        engine = _chosen("live_" + lang)
        if engine is not None:
            return engine
    if lang in ("he", "en"):
        engine = _chosen(lang)
        if engine is not None:
            return engine
    if lang == "en":
        return ENGINES.get("parakeet") or ENGINES.get("whisper") or ENGINE
    return ENGINE
