"""«שמע» on the machine's own graphics card (DGO-3808; the owner, msg 7127: «וישתמש אם אפשר בgpu של הדל הישן בכל מקרה»).

The same ivrit.ai model, run by whisper.cpp's Vulkan build instead of CTranslate2 (which has no Vulkan). Measured on the
Dell's AMD Radeon R7 M265 (4 GB, 2014), 2026-12-29, with the machine at load 15–45 from other work:

    5 s of speech      CPU, as it was: 283–298 s of inference      the card: 29 s, the same words
    60 s of speech     the card: 30 s (two windows of 12.3 s and 5.5 s of decoding)
    the model at q8_0 (874 MB) wrote what the full one (1.6 GB) wrote, word for word; q5_0 differed in three words

A card is shared («ציור» and ollama hold it for minutes) and an old one may fall over, so the CPU is never given up: no
card, no room on it, or a failure in the middle of a file, and the rest is heard by the model that always heard it.

whisper-server is a child of this process on a port of the container's own loopback; it lives while the model is held
and is killed when the model is released, which is what gives the card's memory back.
"""
from __future__ import annotations

import bisect
import collections
import http.client
import io
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

LOG = logging.getLogger("asr.card")

RATE = 16000
SERVER, QUANTIZE = "whisper-server", "whisper-quantize"
#: Whisper hears 30 s at a time and pays for 30 s however short the sound: a window is as long as it may be
WINDOW_SECONDS, SEARCH_SECONDS = 29.0, 9.0
#: a model that is being loaded from a busy disk: 23 s was measured, at load 20
START_SECONDS = float(os.environ.get("SPEECH_CARD_START_SECONDS") or 120)
#: one window: 15 s was measured. Past this the card is taken for stuck
WINDOW_TIMEOUT = float(os.environ.get("SPEECH_CARD_WINDOW_SECONDS") or 120)
#: after the card failed, how long the CPU hears before the card is tried again
REST_SECONDS = 600
#: after its model could not be fetched: 1.6 GB is not downloaded again for every job
FETCH_AGAIN_SECONDS = 6 * 3600
DEVICE = re.compile(r"ggml_vulkan:\s*(\d+)\s*=\s*(.*?)\s*\|\s*uma:\s*(\d)")
#: the direction marks ivrit's model writes before a line; they are not words and break a search
MARKS = re.compile("[\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]")


@dataclass(frozen=True)
class Weights:
    """A model as whisper.cpp reads it: one file at a pinned revision, made smaller here once."""
    repo: str
    revision: str
    file: str
    quant: str
    vram_mb: int              # what it takes on the card, its working memory included

    def path(self, root: str) -> Path:
        return Path(root) / f"{self.repo.split('/')[-1]}-{self.revision[:8]}-{self.quant}.bin"


# Pinned 2026-12-29 (huggingface.co/api/models/ivrit-ai/whisper-large-v3-turbo-ggml -> sha): the same weights as the CPU's
IVRIT = Weights("ivrit-ai/whisper-large-v3-turbo-ggml", "2130c78e4a9cb4914cc4df91a1c3031407789705", "ggml-model.bin",
                "q8_0", 1250)

_rest_until = _fetch_after = 0.0
_device: int | None = None
_fetching = threading.Lock()


def _on() -> bool:
    return (os.environ.get("SPEECH_CARD") or "1") != "0" and bool(shutil.which(SERVER))


def free_mb(drm: str = "/sys/class/drm") -> int | None:
    """The memory free on the card with the most of its own. None: this container was given no card with any."""
    if not any(Path(os.environ.get("SPEECH_DRI") or "/dev/dri").glob("renderD*")):
        return None
    best = None
    for card in Path(drm).glob("card*"):
        try:
            total, used = (int((card / "device" / f"mem_info_vram_{k}").read_text()) for k in ("total", "used"))
        except (OSError, ValueError):
            continue
        if total >= 1 << 30 and (best is None or total > best[0]):       # less is a share of the RAM set aside, not a card
            best = (total, total - used)
    return None if best is None else best[1] >> 20


def fetch(weights: Weights, root: str) -> Path:
    """The file, downloaded at its pin and made smaller, once. Raises; nothing half-made is ever left under its name."""
    out = weights.path(root)
    if out.exists():
        return out
    from huggingface_hub import hf_hub_download

    work = Path(root) / (out.name + ".making")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        if shutil.disk_usage(root).free < 6e9:                            # 1.6 + 0.9 GB, and 3.5 left for the others
            raise OSError("no room on the models' disk for the card's model")
        whole = hf_hub_download(weights.repo, weights.file, revision=weights.revision, local_dir=work)
        small = work / "small.bin"
        subprocess.run([QUANTIZE, whole, str(small), weights.quant], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=3600)
        small.replace(out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


def fetch_soon(weights: Weights, root: str) -> None:
    """In the background, once: no job ever waits for this download, the CPU hears until it is here."""
    if weights.path(root).exists() or time.monotonic() < _fetch_after or not _fetching.acquire(blocking=False):
        return

    def work() -> None:
        global _fetch_after
        try:
            t0 = time.time()
            LOG.info("the card's model is ready: %s (%.0fs)", fetch(weights, root).name, time.time() - t0)
        except Exception as exc:  # noqa: BLE001 - the CPU goes on hearing
            _fetch_after = time.monotonic() + FETCH_AGAIN_SECONDS
            LOG.warning("the card's model was not fetched (%s: %s); the CPU hears", type(exc).__name__, exc)
        finally:
            _fetching.release()

    threading.Thread(target=work, name="asr-card-fetch", daemon=True).start()


class Server:
    """whisper-server, up and with the model on the card. Raises RuntimeError when it does not get there."""

    def __init__(self, model: Path, device: int) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.said: collections.deque[str] = collections.deque(maxlen=60)
        self.devices: dict[int, bool] = {}               # number → a card with memory of its own
        self.on_card = False
        self.listed = threading.Event()
        self.proc = subprocess.Popen(
            [SERVER, "-m", str(model), "-dev", str(device), "-t", "1", "--host", "127.0.0.1", "--port", str(self.port)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in iter(self.proc.stderr.readline, ""):
            self.said.append(line.strip())
            self.on_card = self.on_card or "using Vulkan" in line
            got = DEVICE.search(line)
            if got:
                self.devices[int(got.group(1))] = got.group(3) == "0"
            elif "model_load: loading model" in line:       # after the list; «loading model from …» comes before it
                self.listed.set()
        self.listed.set()
        self.proc.stderr.close()

    def ready(self) -> None:
        end = time.monotonic() + START_SECONDS
        while time.monotonic() < end and self.proc.poll() is None:
            try:
                if self.ask("GET", "/health", timeout=5)[0] == 200:
                    if self.on_card:
                        return
                    break           # it loaded on the CPU, where the CPU's own model is faster
            except OSError:
                pass
            time.sleep(0.25)
        self.close()
        raise RuntimeError("whisper-server did not start on the card: " + " | ".join(list(self.said)[-4:]))

    def ask(self, method: str, path: str, body: bytes | None = None, kind: str = "", timeout: float = WINDOW_TIMEOUT):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path, body, {"Content-Type": kind} if kind else {})
            r = c.getresponse()
            return r.status, r.read()
        except http.client.HTTPException as exc:
            raise OSError(f"the answer broke off ({type(exc).__name__})") from None
        finally:
            c.close()

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait()            # which ends _listen too: it closes the pipe


def _start(model: Path) -> Server:
    """The server on the card with memory of its own. Which number that is, is said only by a server that starts, so
    the first start on a machine with two (the Dell: 0 is Intel's, 1 the Radeon) is made twice, once."""
    global _device
    server = Server(model, _device or 0)
    if _device is None:
        server.listed.wait(30)
        own = sorted(n for n, its_own in server.devices.items() if its_own)
        if not own:
            server.close()
            raise RuntimeError("no card with memory of its own")
        _device = own[0]
        if _device != 0:
            server.close()
            server = Server(model, _device)
    server.ready()
    return server


def can(weights: Weights, root: str) -> bool:
    """Whether the model may go on the card now: a card is here, it has the room, it did not just fail, its model is here."""
    free = free_mb() if _on() else None
    if free is None:
        return False
    if not weights.path(root).exists():
        fetch_soon(weights, root)
        return False
    return time.monotonic() >= _rest_until and free >= weights.vram_mb


def open_on_card(weights: Weights, root: str, on_cpu: Callable[[], Any]) -> "OnCard | None":
    """The model on the card, or None: then the caller opens it on the CPU, as it always did."""
    if not can(weights, root):
        return None
    try:
        return OnCard(_start(weights.path(root)), on_cpu)
    except (OSError, RuntimeError) as exc:
        _rest()
        LOG.warning("the card was not used (%s); the CPU hears", exc)
        return None


def _rest() -> None:
    global _rest_until
    _rest_until = time.monotonic() + REST_SECONDS


def windows(audio: Any) -> list[tuple[int, int]]:
    """(start, end) samples, each at most WINDOW_SECONDS, cut at the quietest tenth of a second near its end."""
    import numpy as np

    most, search, step = int(WINDOW_SECONDS * RATE), int(SEARCH_SECONDS * RATE), RATE // 10
    out, at = [], 0
    while len(audio) - at > most:
        tail = np.abs(audio[at + most - search:at + most]).reshape(-1, step).mean(axis=1)
        cut = at + most - search + int(tail.argmin()) * step + step // 2
        out.append((at, cut))
        at = cut
    if len(audio) > at:
        out.append((at, len(audio)))
    return out


def words_of(pieces: list[dict], at: Callable[..., float]) -> list[Any]:
    """Whole words with their times, from the server's: it gives one for every token, and a word begins with a space."""
    out: list[Any] = []
    for p in pieces:
        text = MARKS.sub("", p.get("word") or "")
        if not text:
            continue
        t0, t1 = at(p.get("start")), at(p.get("end"), True)
        sure = float(p.get("probability") or 0)
        if text.startswith(" ") or not out:
            out.append(SimpleNamespace(word=" " + text.strip(), start=t0, end=max(t0, t1), probability=sure))
        else:
            last = out[-1]
            last.word += text
            last.end, last.probability = max(last.end, t1), min(last.probability, sure)
    return [w for w in out if w.word.strip()]


class Kept:
    """What the VAD called speech, put together without the quiet between — as faster-whisper does it, so hum and music
    are not made into words — and where in the sound each moment of it was. With no VAD, the sound as it is."""

    def __init__(self, audio: Any, speech: list[dict] | None) -> None:
        import numpy as np

        self.parts = [(0, len(audio))] if speech is None else [(s["start"], s["end"]) for s in speech]
        self.audio = audio if speech is None else np.concatenate([audio[a:b] for a, b in self.parts] or [audio[:0]])
        self.begins, n = [], 0
        for a, b in self.parts:
            self.begins.append(n)
            n += b - a

    def was(self, sample: int, end: bool = False) -> int:
        """A sample of `audio` → where it was in the sound. An `end` on a seam belongs to the part before it."""
        i = max(0, (bisect.bisect_left if end else bisect.bisect_right)(self.begins, sample) - 1)
        return min(self.parts[i][0] + sample - self.begins[i], self.parts[i][1])


class OnCard:
    """faster-whisper's own call — transcribe(source, **kw) → (lazy segments, info) — so the job runner, its pieces, its
    progress and its cancel take it unchanged."""

    def __init__(self, server: Server, on_cpu: Callable[[], Any]) -> None:
        self.server: Server | None = server
        self.on_cpu = on_cpu
        self.cpu: Any = None
        #: what heard the last sound: for the job's record (jobs.py joins its pieces')
        self.compute = "vulkan"

    def close(self) -> None:
        server, self.server = self.server, None
        if server:
            server.close()

    def _window(self, audio: Any, language: str, prompt: str | None) -> dict:
        import numpy as np

        if self.server is None:
            raise OSError("the card is not held")
        sound = io.BytesIO()
        with wave.open(sound, "wb") as w:
            w.setparams((1, 2, RATE, 0, "NONE", ""))
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        fields = {"language": language, "response_format": "verbose_json", "beam_size": "1", "best_of": "1",
                  "split_on_word": "true",          # a line is cut after 60 letters: between words, not inside one
                  # else the server hears the window a second time, only to say how sure it is of the language
                  "no_language_probabilities": "true", **({"prompt": prompt} if prompt else {})}
        mark = uuid.uuid4().hex
        body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
        body += (f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="w.wav"\r\n'
                 "Content-Type: audio/wav\r\n\r\n").encode() + sound.getvalue() + f"\r\n--{mark}--\r\n".encode()
        status, answer = self.server.ask("POST", "/inference", body, "multipart/form-data; boundary=" + mark)
        doc = json.loads(answer) if status == 200 else {}
        if not isinstance(doc.get("segments"), list):
            raise OSError(f"whisper-server answered {status}")
        return doc

    def transcribe(self, source: Any, *, language: str | None = None, word_timestamps: bool = False,
                   vad_filter: bool = False, vad_parameters: dict | None = None, initial_prompt: str | None = None, **kw: Any):
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.tokenizer import _LANGUAGE_CODES

        if language and language not in _LANGUAGE_CODES:        # the caller's fault, as on the CPU, and not the card's
            raise ValueError(f"'{language}' is not a valid language code")
        audio = np.asarray(source, dtype=np.float32) if isinstance(source, np.ndarray) else decode_audio(source, sampling_rate=RATE)
        speech = None
        if vad_filter:
            from faster_whisper.vad import VadOptions, get_speech_timestamps
            speech = get_speech_timestamps(audio, VadOptions(**(vad_parameters or {})))
        kept = Kept(audio, speech)
        # a language nobody named is the one the first window was heard in; how sure that is, nobody says here
        info = SimpleNamespace(language=language or "auto", language_probability=1.0 if language else 0.0,
                               duration=len(audio) / RATE, duration_after_vad=len(kept.audio) / RATE)
        self.compute = "vulkan" if self.cpu is None else "int8"

        def heard(n: int, a: int, b: int) -> dict | None:
            """One window's segments; None when the card failed, now or before: the CPU's model is open from then on."""
            if self.cpu is None:
                try:
                    # the prompt is seen before a piece's first words only, as faster-whisper does
                    return self._window(kept.audio[a:b], language or "auto", initial_prompt if n == 0 else None)
                except (OSError, ValueError) as exc:
                    LOG.warning("the card failed at %.0fs of %.0fs (%s); the CPU hears the rest", kept.was(a) / RATE, info.duration, exc)
                    _rest()
                    self.close()
                    self.cpu, self.compute = self.on_cpu(), "vulkan + int8" if n else "int8"
            return None

        def segments() -> Iterator[Any]:
            for n, (a, b) in enumerate(windows(kept.audio)):
                got = heard(n, a, b)
                if got is None:
                    rest, told = self.cpu.transcribe(audio[kept.was(a):], language=language, word_timestamps=word_timestamps,
                                                  vad_filter=vad_filter, vad_parameters=vad_parameters,
                                                  initial_prompt=initial_prompt if n == 0 else None, **kw)
                    if n == 0 and told is not None:
                        info.language, info.language_probability = told.language, told.language_probability
                    for seg in rest:
                        yield _moved(seg, kept.was(a) / RATE)
                    return
                if not language and n == 0:
                    info.language = got.get("language") or info.language

                def at(seconds: Any, end: bool = False) -> float:
                    return kept.was(min(b, a + int(float(seconds or 0) * RATE)), end) / RATE

                for seg in got["segments"]:
                    text = MARKS.sub("", seg.get("text") or "").strip()
                    if not text:
                        continue
                    t0 = at(seg.get("start"))
                    yield SimpleNamespace(start=t0, end=max(t0, at(seg.get("end"), True)), text=text,
                                          avg_logprob=float(seg.get("avg_logprob") or 0),
                                          words=(words_of(seg.get("words") or [], at) or None) if word_timestamps else None)

        return segments(), info


def _moved(seg: Any, by: float) -> Any:
    words = [SimpleNamespace(word=w.word, start=w.start + by, end=w.end + by, probability=w.probability) for w in seg.words or []]
    return SimpleNamespace(start=seg.start + by, end=seg.end + by, text=seg.text, avg_logprob=seg.avg_logprob, words=words or None)
