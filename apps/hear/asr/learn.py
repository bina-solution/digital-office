"""«שמע» learns the voices of its own DGO (DGO-4187, the owner's msg 7975 and his words of 2026-12-27: «שכל לשכה תשפר את
השמיעה שלה לאורך זמן במודל הקטן ע״י אימון על התוצאות של המודל הגדול אחרי השלמה וניקוי של בינה מלאכותית»).

THE LOOP, every night (SPEECH_LEARN_HOURS), each step only when hear has nothing else to do:

  keep     a recording whose caller said who speaks (`speaker`), when that person agreed, is kept — its sound and its
           words. Everyone else's sound is deleted as always. Every fifth one is kept for the test and is never learned
           from.
  hear     the big model hears it too, when only the small one did.
  voice    every clip is compared with the person's other recordings, once there are three; a recording with another
           voice in it is deleted. One in which several speakers were counted waits for that, a week at most. (The count
           alone is not enough: it said 4 of the owner by himself, DGO-4188.)
  settle   it is cut into clips of 2-18 s; where the two hearings differ a language model decides (learn_text.settle).
  train    once enough new sound came, the small model goes on from where it is (learn_model.train), in a process of
           its own at the lowest priority. A night is not enough for it: it keeps its place, and the next goes on.
  decide   the new model's own int8 files, the ones hearing now and the published ones hear the same clips. The new one
           hears for the DGO only when, over recordings it never learned from, it makes at least GAIN fewer errors than
           the one hearing now, and ordinary Hebrew is within LOSE points of the published model — of that one always,
           so many small losses never add up. Otherwise nothing changes, and the run says so.

A person's job never waits for the learning: it cancels a night's hearing at once, and a job for a big model ends the
training (the two do not fit in hear's memory together); both are taken up again the next night.

A person who takes the agreement back is forgotten: their sound, their clips. A model that learned from them goes too,
and the hearing returns to the model as it was published. Whatever the night was doing with them ends unsaved: every
write of the night asks, under the lock, whether someone was forgotten since it began (`_alive`).

Files, in <data>/learn: people.json · kept/<id>.<ext> + <id>.json · clips/<id>.json · runs/<stamp>.json · models/<id>/ ·
state.json (what was learned from) · work/ (one night's, deleted with it) · progress/ (a training that has nights to go).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import http.client
import json
import logging
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
from typing import Any
from zoneinfo import ZoneInfo

from . import learn_text as text
from .engine import CHOICES, ENGINES, SAMPLE_RATE, SherpaEngine, TinyEngine, _env, _text_of, engine_for
from .live import LIVE

LOG = logging.getLogger("asr.learn")
ROLE = "live_he"
BASE = "ivrit-zipformer"
BASE_REPO = "ivrit-ai/zipformer2-66m-streaming-he"
BASE_REVISION = "ee769a2a13b887f91572eec349458bfb0fe79e7a"
BASE_SHA = "45f9f6181d1fe4674750e62ac0cf346ce56c6584952f90120ad4ac91c3f20492"     # model.pt, the one that can be trained
# ordinary Hebrew, so that learning one person does not cost everyone else: Google's FLEURS (CC-BY-4.0), its Hebrew
# `dev` part. 40 clips are the test of that, 150 others are mixed into the learning; no sentence is in both.
FLEURS = "google/fleurs"
FLEURS_REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
FLEURS_SHA = "3752e56b764bd0ed531afa805aa589cf4153d9585a3c034faafbf6c852663652"
ID_RE = re.compile(r"[A-Za-z0-9:_.@-]{1,80}")
TEST_EVERY = 5
#: fewer errors than this, over the test's clips, is chance; and what ordinary Hebrew may lose against the published one
GAIN, LOSE = 8, 1.0
#: what one training takes of a big bank: its sound is written out, and the test is heard again after every epoch
TRAIN_CLIPS, TEST_CLIPS = 1500, 150
#: under this likeness (ECAPA, cosine) a clip of VOICE_S or more is another voice. Measured 2026-12-27: 24 clips of
#: FLEURS' speakers against the owner's voice 0.01-0.28, 24 of the owner's own 0.56-0.81; the lowest ever seen of them was
#: 0.36. One between the two, or a shorter one, proves nothing: it is left out
SAME_VOICE, SURE_VOICE, VOICE_S = 0.30, 0.45, 4.0
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")


class Gone(Exception):
    """Someone took their agreement back while the night worked with recordings: what it was making is not kept."""


class Stopped(Exception):
    """learn_model was ended for a person's job, or by the night's end."""


class Killed(RuntimeError):
    """The kernel took learn_model's memory (it offers itself first): the place it kept is whole, and good for tomorrow."""


class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def pick_general(lines: list[list[str]], test: int = 40, train: int = 150) -> list[dict[str, Any]]:
    """FLEURS' table (sentence id, file, raw text, text, …, samples) → 40 clips to test by and 150 to learn from. The
    set has the same sentence read by several people: one that tests is never learned from."""
    rows: list[dict[str, Any]] = []
    split_of: dict[str, str] = {}
    left = {"general": test, "general-train": train}
    for t in lines:
        if len(t) < 6 or not re.fullmatch(r"[\w.-]+\.wav", t[1]) or int(t[5]) > 15 * SAMPLE_RATE:
            continue
        split = split_of.setdefault(t[0], "general" if left["general"] else "general-train")
        if left[split]:
            left[split] -= 1
            rows.append({"id": t[1], "ref": t[3], "split": split})
    return rows


def _card_en(card: dict[str, Any]) -> dict[str, str]:
    """A taught model's words in English, from its card's numbers: a card written before DGO-3313 has them too."""
    out = {"by": "This DGO", "name": "This DGO's own model"}
    made = str(card.get("made") or "")
    if re.match(r"\d{8}", made):
        out["name"] += f" · {made[:4]}-{made[4:6]}-{made[6:8]}"
    if None not in (card.get("train_minutes"), card.get("before"), card.get("after")):
        out["verdict"] = (f"Learned from {card['train_minutes']:.0f} minutes of this DGO. On recordings it did not learn "
                          f"from: {card['after']}% of the words wrong, instead of {card['before']}%.")
    return out


class LearnedEngine(SherpaEngine):
    """A model this DGO taught itself: the published one's files under another weight, in <data>/learn/models/<id>."""

    def __init__(self, model_id: str, folder: str, card: dict[str, Any]) -> None:
        self._folder = folder
        base = (ENGINES[BASE].entry or {}) if BASE in ENGINES else {}
        rt = dict(base.get("runtime") or {}, files={k: f"{k}.int8.onnx" for k in ("encoder", "decoder", "joiner")})
        rt["files"]["tokens"] = "tokens.txt"
        super().__init__(model_id, "SPEECH_LEARNED", BASE_REPO, card.get("made") or model_id, language="he")
        self.entry = {"id": model_id, "name": card.get("name") or model_id, "by": "הלשכה", "family": base.get("family"),
                      "languages": ["he"], "params_m": 66, "size_mb": 72, "streaming": True, "learned": card,
                      "licence": base.get("licence"), "runtime": rt, "wer": [], "tags": ["small", "live"],
                      "verdict": card.get("verdict") or "", "en": _card_en(card)}
        self.only_language = "he"
        self.small = True

    @property
    def model_dir(self) -> str:
        return self._folder

    def model_present(self) -> bool:
        return os.path.isfile(os.path.join(self._folder, "encoder.int8.onnx"))

    def ensure_model(self) -> str:
        if not self.model_present():
            raise FileNotFoundError(f"the learned model {self.name} is not on the disk")
        return self._folder


class Learn:
    def __init__(self, jobs: Any) -> None:
        self.jobs = jobs
        self.root = os.path.join(jobs.data_dir, "learn")
        self.kept, self.clips, self.runs, self.models = (os.path.join(self.root, d)
                                                         for d in ("kept", "clips", "runs", "models"))
        self.progress = os.path.join(self.root, "progress")
        self.on = _env("SPEECH_LEARN", "1").strip().lower() not in ("0", "false", "no", "off")
        self.hours = _env("SPEECH_LEARN_HOURS", "1-6")
        self.tz = ZoneInfo(_env("SPEECH_LEARN_TZ", "Asia/Jerusalem"))
        self.min_new = float(_env("SPEECH_LEARN_MIN_NEW_MINUTES", "15"))
        self.min_all = float(_env("SPEECH_LEARN_MIN_MINUTES", "30"))
        self.min_test_words = int(_env("SPEECH_LEARN_MIN_TEST_WORDS", "400"))
        self.max_kept_mb = float(_env("SPEECH_LEARN_MAX_MB", "2000"))
        self.names = [n.strip() for n in _env("SPEECH_LEARN_WORDS", "").split(",") if n.strip()]
        self.key = os.environ.get("DEEPSEEK_API_KEY") or ""
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._stopped = False
        self.trainer = [sys.executable, "-m", "asr.learn_model"]
        self._refused = ""                                 # the day the language model did not answer
        self._gen = 0                                      # how many times someone was forgotten (_alive)
        self._cache: dict[str, tuple[int, dict[str, Any]]] = {}
        self._night_job: str | None = None
        self.doing = ""
        self.last_error = ""
        for d in (self.kept, self.clips, self.runs, self.models):
            os.makedirs(d, exist_ok=True)
        os.chmod(self.root, 0o700)                         # people's voices: the service's own eyes only
        self._sweep()
        self._load_models()

    def _sweep(self) -> None:
        """What a process that ended in the middle left: a training's folder, a sound or clips without their record, a
        record without its sound. Never raises: the service starts, whatever is in the folder."""
        shutil.rmtree(os.path.join(self.root, "work"), ignore_errors=True)
        try:
            for rec in self._records():
                if not os.path.isfile(os.path.join(self.kept, rec["file"])):
                    self._drop(rec)
            ids = {r["id"] for r in self._records()}
            for folder in (self.kept, self.clips):
                for name in os.listdir(folder):
                    path = os.path.join(folder, name)
                    if name.split(".")[0] not in ids and os.path.isfile(path):
                        os.unlink(path)
        except Exception:  # noqa: BLE001
            LOG.exception("learn: what a cut process left was not cleared")

    def _expire(self) -> None:
        """A recording in which several spoke, and nothing said within a week that they are all its person: deleted."""
        with self._lock:
            for rec in self._records():
                path = os.path.join(self.kept, rec["file"])
                if int(rec.get("speakers") or 0) > 1 and not rec.get("ready") and os.path.isfile(path) \
                        and time.time() - float(rec.get("kept") or 0) > 7 * 86400:
                    self._drop(rec)

    def _alive(self, gen: int) -> None:
        if gen != self._gen:
            raise Gone()

    def _save(self, rec: dict[str, Any], gen: int, clips: Any = None) -> None:
        """A record, and its clips, written only while it is still in the bank: one deleted meanwhile stays deleted."""
        path = os.path.join(self.kept, rec["id"] + ".json")
        with self._lock:
            self._alive(gen)
            if os.path.isfile(path):
                if clips is not None:
                    _write(os.path.join(self.clips, rec["id"] + ".json"), clips)
                _write(path, rec)

    # ── who agreed ───────────────────────────────────────────────────────────────────────
    def people(self) -> dict[str, dict[str, Any]]:
        return _read(os.path.join(self.root, "people.json"), {}).get("people") or {}

    def agree(self, person: str, name: str, *, by: str = "") -> dict[str, Any]:
        """From now on this person's recordings are kept and learned from — here, on this DGO's own disk only."""
        if not ID_RE.fullmatch(person or ""):
            raise Refused(400, "מזהה הדובר: אותיות לועזיות, ספרות, ו־: _ . @ - (למשל tg:12345)")
        with self._lock:
            people = self.people()
            seen = _read(os.path.join(self.root, "seen.json"), {}).get(person) or {}
            people[person] = {"name": (name or "").strip()[:80] or seen.get("name") or person, "since": _now(), "by": by}
            _write(os.path.join(self.root, "people.json"), {"people": people})
        LOG.info("%s agreed to be learned from", person)
        return self.status()

    def forget(self, person: str) -> dict[str, Any]:
        """The agreement taken back: the person's sound and clips are deleted, and every model that learned from them."""
        with self._lock:
            self._gen += 1
            self.stop("a person took the agreement back")
            for name, key in (("people.json", "people"), ("seen.json", None)):
                path = os.path.join(self.root, name)
                data = _read(path, {})
                (data.get(key) or {} if key else data).pop(person, None)
                _write(path, data)
            for rec in self._records():
                if rec["person"] == person:
                    self._drop(rec)
            for name in list(os.listdir(self.models)):
                card = _read(os.path.join(self.models, name, "card.json"), {})
                if person in (card.get("people") or [person]):
                    self._drop_model(name)
            for run in self.history():
                if person in (run.get("people") or []):
                    run["people"].remove(person)
                    _write(os.path.join(self.runs, run["id"] + ".json"), run)
            shutil.rmtree(self.progress, ignore_errors=True)       # a training on its way learned from them too
            self._note(learned=[], going=None)             # the others' recordings are learned from again
        LOG.info("%s was forgotten", person)
        return self.status()

    def _note(self, **what: Any) -> None:
        path = os.path.join(self.root, "state.json")
        with self._lock:
            _write(path, {**_read(path, {}), **what})

    def _drop(self, rec: dict[str, Any]) -> None:
        self._cache.pop(rec["id"] + ".json", None)
        for path in (os.path.join(self.kept, rec["file"]), os.path.join(self.clips, rec["id"] + ".json"),
                     os.path.join(self.kept, rec["id"] + ".json")):
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

    def _drop_model(self, name: str) -> None:
        if CHOICES.get(ROLE) == name:
            CHOICES.set(ROLE, None, by="learn")
        engine = ENGINES.pop(name, None)
        if engine is not None:
            engine._stop.set()
            engine.unload(reason="forgotten")
        shutil.rmtree(os.path.join(self.models, name), ignore_errors=True)

    # ── keep: a finished job of a person who agreed ───────────────────────────────────────
    def _records(self) -> list[dict[str, Any]]:
        out = []
        for name in os.listdir(self.kept):
            if not name.endswith(".json"):
                continue
            path = os.path.join(self.kept, name)
            try:
                at = os.stat(path).st_mtime_ns
            except FileNotFoundError:
                continue
            if self._cache.get(name, (0,))[0] != at:
                rec = _read(path, None)
                if not rec:
                    continue
                self._cache[name] = (at, rec)
            out.append(dict(self._cache[name][1]))
        return sorted(out, key=lambda r: (r["at"], r["id"]))

    def finished(self, job: Any) -> None:
        """Called by the worker for every job that ended well. Never raises: a transcript is not lost to learning."""
        try:
            person = job.options.get("speaker")
            src = job.source.get("path") or ""
            if not self.on or not person or not ID_RE.fullmatch(person) or job.options.get("learn"):
                return
            if person not in self.people():
                self._saw(person, job.options.get("speaker_name") or "")
                return
            if job.options.get("language") != "he" or not (2 <= float(job.result.get("duration") or 0) <= 3600):
                return
            with self._lock:
                recs = self._records()
                digest = os.path.splitext(os.path.basename(src))[0]
                if person not in self.people() or any(r["sound"] == digest for r in recs):
                    return                                 # forgotten this moment; or the same sound, heard again
                name = job.id + os.path.splitext(src)[1]
                rec = {"id": job.id, "file": name, "sound": digest, "person": person, "at": job.created,
                       "seconds": round(float(job.result["duration"]), 1), "bytes": os.path.getsize(src),
                       "kept": time.time(),
                       "split": "test" if int(hashlib.sha256(job.id.encode()).hexdigest(), 16) % TEST_EVERY == 0 else "train"}
                old = [r for r in recs if r["split"] == "train"]
                while old and (sum(r["bytes"] for r in recs) + rec["bytes"]) / 1e6 > self.max_kept_mb:
                    recs.remove(old[0])
                    self._drop(old.pop(0))                 # the bank is full: the oldest makes room
                self._hearing(rec, job)
                _write(os.path.join(self.kept, rec["id"] + ".json"), rec)     # first: a sound without one is swept
                try:
                    shutil.copy2(src, os.path.join(self.kept, name))
                except OSError:
                    self._drop(rec)
                    raise
        except Exception:  # noqa: BLE001
            LOG.exception("learn: job %s was not kept", getattr(job, "id", "?"))

    def _saw(self, person: str, name: str) -> None:
        """Someone who talks here and was not asked yet: a name for the screen's question. Of the sound, nothing."""
        path = os.path.join(self.root, "seen.json")
        with self._lock:
            seen = _read(path, {})
            seen[person] = {"name": name or person, "at": _now(), "count": int((seen.get(person) or {}).get("count") or 0) + 1}
            _write(path, dict(sorted(seen.items(), key=lambda kv: kv[1]["at"])[-20:]))

    @staticmethod
    def _hearing(rec: dict[str, Any], job: Any) -> None:
        """How many spoke, and the big model's words with their times when it is the one that heard. A job that was told
        «one voice» did not look for another (DGO-4575), and nothing is learned on somebody's word: nothing is taken from
        it, so the night hears the recording again, and counts."""
        if job.result.get("speakers_told"):
            return
        rec["speakers"] = max(int(rec.get("speakers") or 0), len(job.result.get("speakers") or []))
        if (job.result.get("model") or {}).get("id") == "ivrit":
            big = [{"w": w["w"], "start": w["start"], "end": w["end"]}
                   for s in job.result.get("segments") or [] for w in s.get("words") or [] if w["w"].strip()]
            if big:
                rec["big"] = big

    # ── a person's job comes first ───────────────────────────────────────────────────────
    def step_aside(self, options: dict[str, Any]) -> None:
        """Called as a job is accepted. A hearing of the night is cancelled; a training is ended when the job's model is
        a big one (the two together are over hear's memory) — the small one hears beside it."""
        if options.get("learn"):
            return
        if self._night_job:
            self.jobs.cancel(self._night_job)
        if self._proc is not None and not engine_for(options.get("model"), options.get("language")).small:
            self.stop("a person's job needs the big model")

    def stop(self, why: str) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        LOG.info("learn: training ended — %s", why)
        self._stopped = True
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            os.killpg(proc.pid, signal.SIGCONT)            # one held (_hold) takes the signal only when it runs again
            proc.wait(timeout=10)
        except (ProcessLookupError, PermissionError):
            pass
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()                                    # its memory is back before the big model loads

    def _hold(self, proc: subprocess.Popen) -> None:
        """While a small job runs, or someone talks live, the training stands still: hear's one core is theirs. A big
        model in memory, however it came there, or the night's end, ends it."""
        held = False
        while proc.poll() is None:
            if _big_loaded():
                return self.stop("a big model is in memory")
            if self._window() <= 0:
                return self.stop("the night is over")
            busy = not self._idle()
            if busy != held:
                try:
                    os.killpg(proc.pid, signal.SIGSTOP if busy else signal.SIGCONT)
                except ProcessLookupError:
                    return None
                held = busy
            time.sleep(1)
        return None

    def _go_on(self, gen: int) -> None:
        """Between two pieces of the service's own work at night: a person who needs hear ends it — what it holds in
        memory goes back, and the next pass starts it again."""
        self._alive(gen)
        if not self._idle():
            raise Stopped()

    def _room(self, gen: int, *, wait: bool = True) -> None:
        """hear idle, and no big model in memory: what learn_model, and the voices' own model, need before they start.
        wait=False: a caller that holds memory itself is ended by a person's job, rather than waiting beside it."""
        while True:
            self._alive(gen)
            if self._window() <= 0:
                raise Stopped()
            if self._idle():
                for engine in list(ENGINES.values()):
                    engine.unload(reason="the learning needs the memory")
                if not _big_loaded():
                    return
            elif not wait:
                raise Stopped()
            time.sleep(5)

    # ── the night ────────────────────────────────────────────────────────────────────────
    def _window(self) -> float:
        """Minutes left of the night's hours; 0 outside them."""
        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", self.hours.strip())
        if not m:
            return 0.0
        now = dt.datetime.now(self.tz)
        a, b = int(m[1]) % 24, int(m[2]) % 24
        end = now.replace(hour=b, minute=0, second=0, microsecond=0)
        if end <= now:
            end += dt.timedelta(days=1)
        inside = a <= now.hour < b if a < b else (now.hour >= a or now.hour < b)
        return (end - now).total_seconds() / 60 if inside else 0.0

    def _today(self) -> str:
        return dt.datetime.now(self.tz).strftime("%Y-%m-%d")

    def loop(self) -> None:
        while True:
            time.sleep(300)
            try:
                self._expire()
            except Exception:  # noqa: BLE001
                LOG.exception("learn: expiry failed")
            if not self.on or not self.people() or self._window() < 10 or not self._idle():
                continue
            try:
                self.night()
            except Exception as exc:  # noqa: BLE001 - the next night tries again; the screen says what happened
                self.last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                LOG.exception("learn: the night ended early")
            finally:
                self.doing = ""

    def _idle(self) -> bool:
        s = self.jobs.stats()
        return not s["queue_depth"] and not s["current"] and not LIVE.count()

    def night(self) -> None:
        """One pass of the loop: every step that has something to do, in order, until the window or the work ends.
        A recording that cannot be read or heard three times is left alone; it never stops the others."""
        gen = self._gen
        try:
            for rec in self._records():
                if "big" in rec or int(rec.get("tries") or 0) >= 3:
                    continue
                if self._window() < 10 or not self._idle():
                    return
                if not self._hear(rec, gen):
                    return
            for rec in sorted(self._records(), key=lambda r: int(r.get("speakers") or 0) > 1):    # their one voice first
                if not rec.get("big") or rec.get("ready") or int(rec.get("tries") or 0) >= 3 or self._refused == self._today():
                    continue
                if int(rec.get("speakers") or 0) > 1 and not self._one_voice(rec):
                    continue                               # nothing yet to say whose voices these are (_expire)
                if self._window() < 10 or not self._idle():
                    return
                self.doing = "שתי השמיעות מוכרעות לטקסט אחד"
                try:
                    self._cut(rec, gen)
                except urllib.error.HTTPError as exc:
                    self.last_error, self._refused = f"ניקוי הטקסט נדחה ({exc.code})", self._today()
                    break                                  # the key, or its service: tomorrow; what is ready is learned
                except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as exc:
                    self.last_error, self._refused = "ניקוי הטקסט לא ענה", self._today()
                    LOG.warning("learn: the settling did not answer: %s", exc)
                    break
                except Stopped:
                    return
                except Gone:
                    raise
                except Exception:  # noqa: BLE001
                    LOG.exception("learn: %s was not cut", rec["id"])
                    self._tried(rec, gen)
            self._train(gen)
        except Gone:
            LOG.info("learn: someone was forgotten; the night starts again without them")

    def _tried(self, rec: dict[str, Any], gen: int) -> None:
        rec["tries"] = int(rec.get("tries") or 0) + 1
        self._save(rec, gen)

    def _hear(self, rec: dict[str, Any], gen: int) -> bool:
        """The big model hears a recording only the small one heard. False: a person's job came, the rest waits."""
        self.doing = "המודל הגדול שומע הקלטה"
        job = self.jobs.submit({"path": os.path.join(self.kept, rec["file"]), "name": "למידה: שמיעה חוזרת", "kind": "learn",
                                "duration": rec["seconds"]},
                               {"model": "ivrit", "language": "he", "vad": False, "word_timestamps": True, "learn": rec["id"]})
        self._night_job = job.id
        try:
            until = time.time() + self.jobs.job_timeout
            while not job.wait(1) and time.time() < until:
                if self.jobs.waiting_besides(job.id) or LIVE.count():
                    self.jobs.cancel(job.id)               # someone came, however they came
        finally:
            self._night_job = None
        while self.jobs.stats()["current"] == job.id:
            time.sleep(0.2)
        self.jobs.drop(job.id)                             # its words are the bank's, not the list's
        if job.status == "cancelled":
            return False
        if job.status == "completed":
            self._hearing(rec, job)
            self._save(rec, gen)
        if "big" not in rec:
            self._tried(rec, gen)
        return True

    def _cut(self, rec: dict[str, Any], gen: int) -> None:
        """The recording's clips, heard by the small model that hears now, and settled."""
        import numpy as np
        from faster_whisper.audio import decode_audio

        pcm = decode_audio(os.path.join(self.kept, rec["file"]), sampling_rate=SAMPLE_RATE)
        spans = []
        for run in text.cuts(rec["big"]):
            a, b = max(0.0, run[0]["start"] - text.PAD_S), run[-1]["end"] + text.PAD_S
            spans.append((round(a, 2), round(b, 2), "".join(w["w"] for w in run).strip()))
        own = self._one_voice(rec)
        if int(rec.get("speakers") or 0) > 1 or len(own) >= 3:
            like = self._likeness(own, pcm, spans, gen)
            if any(x < SAME_VOICE and b - a >= VOICE_S for x, (a, b, _) in zip(like, spans)):
                with self._lock:
                    self._drop(rec)
                LOG.info("learn: %s has another voice in it — deleted", rec["id"])
                return
            spans = [span for x, span in zip(like, spans) if x >= SURE_VOICE]
        engine = ENGINES.get(CHOICES.get(ROLE) or BASE) or ENGINES[BASE]
        rows = []
        with engine.session() as held:
            for k, (a, b, big) in enumerate(spans):
                self._go_on(gen)
                x = pcm[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)]
                if len(x) < SAMPLE_RATE:
                    continue
                small = held._model._decode(np.ascontiguousarray(x, dtype=np.float32))
                rows.append({"id": f"{rec['id']}-{k:03d}", "start": a, "end": b, "big": big, "small": _text_of(small)})

        def ask(messages: list[dict[str, str]], key: str) -> str:
            self._alive(gen)                               # nothing of a person who left goes out
            return text._ask(messages, key)
        settled = text.settle(rows, self.names, self.key, ask=ask)
        for r in rows:
            r.update(settled.get(r["id"]) or {"text": None})
        good = [r for r in rows if r["text"]]
        rec["ready"] = {"minutes": round(sum(r["end"] - r["start"] for r in good) / 60, 2),
                        "words": sum(len(text.words(r["text"])) for r in good),
                        "voice": any(r["end"] - r["start"] >= VOICE_S for r in rows)}
        self._save(rec, gen, {"clips": rows, "heard_by": engine.name, "at": _now()})

    def _one_voice(self, rec: dict[str, Any]) -> list[dict[str, Any]]:
        """The person's other recordings that can say how they sound: one voice counted, a clip long enough."""
        return [r for r in self._records() if r["person"] == rec["person"] and r["id"] != rec["id"]
                and (r.get("ready") or {}).get("voice") and int(r.get("speakers") or 0) <= 1][-6:]

    def _likeness(self, own: list[dict[str, Any]], pcm: Any, spans: list[tuple[float, float, str]], gen: int) -> list[float]:
        """How like its person's voice each clip is, against their recordings in which one voice was counted. A voice's
        print is made here and thrown away, never written."""
        import numpy as np
        from faster_whisper.audio import decode_audio

        from . import diarize

        def voice(sound: Any, a: float, b: float) -> Any:
            self._go_on(gen)
            x = sound[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)]
            return diarize.embed(encoder, np.ascontiguousarray(x, dtype=np.float32))

        self._room(gen, wait=False)
        encoder = diarize._load_encoder()
        try:
            prints = []
            for r in own:
                clips = _read(os.path.join(self.clips, r["id"] + ".json"), {}).get("clips") or []
                at = [(c["start"], c["end"]) for c in clips if c["end"] - c["start"] >= VOICE_S][:3]
                sound = decode_audio(os.path.join(self.kept, r["file"]), sampling_rate=SAMPLE_RATE) if at else None
                prints += [voice(sound, a, b) for a, b in at]
            mean = np.mean(prints, 0)
            mean /= np.linalg.norm(mean)
            return [float(voice(pcm, a, b) @ mean) for a, b, _ in spans]
        finally:
            encoder = None
            diarize.release()

    # ── train and decide ─────────────────────────────────────────────────────────────────
    def _rows(self, work: str, gen: int) -> list[dict[str, Any]]:
        """The clips one training takes — the latest for the test, a part of a big bank to learn from — as files."""
        import soundfile
        from faster_whisper.audio import decode_audio

        recs = {r["id"]: r for r in self._records() if r.get("ready")}
        clips = [(rid, c) for rid in recs for c in _read(os.path.join(self.clips, rid + ".json"), {}).get("clips") or []
                 if c.get("text")]
        learn = [x for x in clips if recs[x[0]]["split"] == "train"]
        chosen = random.sample(learn, min(len(learn), TRAIN_CLIPS)) \
            + [x for x in clips if recs[x[0]]["split"] == "test"][-TEST_CLIPS:]
        need = sum(c["end"] - c["start"] for _, c in chosen) * SAMPLE_RATE * 2
        if shutil.disk_usage(work).free < need + 3e9:
            raise RuntimeError("אין מספיק מקום בדיסק לאימון")
        rows = []
        for rid in recs:
            mine = [c for r, c in chosen if r == rid]
            if not mine:
                continue
            self._go_on(gen)
            pcm = decode_audio(os.path.join(self.kept, recs[rid]["file"]), sampling_rate=SAMPLE_RATE)
            for c in mine:
                wav = os.path.join(work, c["id"] + ".wav")
                soundfile.write(wav, pcm[int(c["start"] * SAMPLE_RATE):int(c["end"] * SAMPLE_RATE)], SAMPLE_RATE, subtype="PCM_16")
                rows.append({"id": c["id"], "wav": wav, "ref": c["text"], "split": recs[rid]["split"]})
        return rows + self._general()

    def _train(self, gen: int) -> None:
        ready = self.minutes()
        state = _read(os.path.join(self.root, "state.json"), {})
        today = self._today()
        now = CHOICES.get(ROLE) or BASE
        if isinstance(ENGINES.get(now), TinyEngine):
            return                                         # a person chose an engine nothing is taught for: it stays theirs
        going = state.get("going") or {}
        if going.get("from") != now or not os.path.isdir(self.progress):
            shutil.rmtree(self.progress, ignore_errors=True)       # another model hears now: from it, from the start
            going = {}
        learned = set(state.get("learned") or [])
        taught = [r for r in self._records() if r.get("ready") and r["split"] == "train"]
        new = sum(r["ready"]["minutes"] for r in taught if r["id"] not in learned)
        if ready["train"] < self.min_all or (new < self.min_new and not going):
            return
        if ready["test_words"] < self.min_test_words or state.get("failed") == today:
            return                                         # too little to judge a model by; or it failed tonight
        left = self._window() - 40                         # the export and the comparison are in the night too
        if left < 45 or not self._idle():
            return
        stamp = dt.datetime.now(self.tz).strftime("%Y%m%d-%H%M%S")
        work = os.path.join(self.root, "work")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        run: dict[str, Any] = {"at": _now(), "id": stamp, "train_minutes": ready["train"], "result": "failed",
                               "people": sorted({r["person"] for r in self._records()})}
        begun = False
        try:
            self.doing = "המודל הקטן לומד"
            table = os.path.join(work, "rows.jsonl")
            rows = self._rows(work, gen)
            with open(table, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            base = os.path.join(self.models, now, "model.pt")
            if not os.path.isfile(base):
                now, base = BASE, self._base()
            run["from"] = now
            going = going or {"from": now, "ids": [r["id"] for r in taught]}
            # everyone these weights ever learned from: an earlier night's, and those of the model it starts from, may have
            # no recording left in the bank, and must still be able to be forgotten
            run["people"] = going["people"] = sorted({*run["people"], *(going.get("people") or []),
                                                      *(_read(os.path.join(self.models, now, "card.json"), {}).get("people") or [])})
            with self._lock:
                self._alive(gen)
                os.makedirs(self.progress, exist_ok=True)
                self._note(going=going)
            out = os.path.join(self.progress, "best.pt")   # one a night had no time to compare is compared the next
            begun = True
            lines = self._run(["train", table, out, "--base", base, "--minutes", f"{left:.0f}",
                               "--progress", os.path.join(self.progress, "place.pt")], gen)
            run["epochs"] = [x["wer"] for x in lines if x.get("score") == "test"]
            done = next((x for x in lines if x.get("done")), None)

            def not_better() -> None:
                if done and not done.get("left"):
                    run["result"] = "no better"
                    self._over(going)
                else:
                    run["result"] = "goes on" if done else "stopped"
            if not os.path.isfile(out):
                not_better()
                return
            onnx = os.path.join(work, "onnx")
            for _ in range(3):                             # a person's job may end it: once more, from the start
                try:
                    self._run(["export", out, onnx], gen)
                    scores = self._run(["check", table, f"new={onnx}", f"now={self._files(now)}",
                                        f"published={self._files(BASE)}"], gen)
                    break
                except Stopped:
                    shutil.rmtree(onnx, ignore_errors=True)
            else:
                run["result"] = "stopped"
                return
            by = {(x["model"], x["split"]): x for x in scores if x.get("model")}
            new, was = by["new", "test"], by["now", "test"]
            run.update(words=new["words"], before=was["wer"], after=new["wer"],
                       general={"after": by["new", "general"]["wer"], "published": by["published", "general"]["wer"]})
            better = new["errors"] <= was["errors"] - GAIN and run["general"]["after"] <= run["general"]["published"] + LOSE
            if not better:
                os.unlink(out)
                not_better()
                return
            missing = [f for f in FILES if not os.path.isfile(os.path.join(onnx, f))]
            if missing:
                raise RuntimeError(f"the export left no {missing}")
            shutil.move(out, os.path.join(onnx, "model.pt"))
            with self._lock:
                self._alive(gen)
                self._promote(f"learned-{stamp}", onnx, run)
                if done and not done.get("left"):
                    self._over(going)
                else:                                      # it has epochs to go, and may become better still
                    self._note(going={**going, "from": f"learned-{stamp}"})
            run["result"] = "better"
        except Stopped:
            run["result"] = "stopped"
        except Gone:
            run["result"] = "forgotten"
            raise
        except Exception as exc:
            self._note(failed=today)
            if begun and not isinstance(exc, Killed):                                      # what failed is not where the next night starts
                shutil.rmtree(self.progress, ignore_errors=True)
            raise
        finally:
            _write(os.path.join(self.runs, stamp + ".json"), run)
            shutil.rmtree(work, ignore_errors=True)

    def _over(self, going: dict[str, Any]) -> None:
        """All its epochs were done: these recordings were learned from, and the next training waits for new ones."""
        shutil.rmtree(self.progress, ignore_errors=True)
        self._note(learned=going["ids"], going=None)

    def _promote(self, name: str, onnx: str, run: dict[str, Any]) -> None:
        """The taught model takes the hearing (the lock is held)."""
        stamp = name.split("-", 1)[1]
        card = {"made": stamp, "name": f"המודל של הלשכה · {stamp[6:8]}.{stamp[4:6]}",
                **{k: run[k] for k in ("people", "from", "before", "after", "words", "general", "train_minutes")},
                "verdict": f"למד מ־{run['train_minutes']:.0f} דקות של הלשכה. על הקלטות שלא למד מהן: {run['after']}% "
                           f"שגיאות במילים, במקום {run['before']}%."}
        _write(os.path.join(onnx, "card.json"), card)
        os.replace(onnx, os.path.join(self.models, name))
        self._register(name, card)
        before = CHOICES.get(ROLE)
        CHOICES.set(ROLE, name, by="learn")
        run["model"] = name
        self._trim(name, before or "")
        LOG.info("learn: %s hears from now on — %s%% errors, was %s%%", name, run["after"], run["before"])

    def _files(self, name: str) -> str:
        """The folder of a streaming model's four files (the published one keeps them in a folder of its own)."""
        engine = ENGINES[name]
        engine.ensure_model()
        return os.path.dirname(os.path.join(engine.model_dir, engine.entry["runtime"]["files"]["encoder"]))

    def _run(self, args: list[str], gen: int) -> list[dict[str, Any]]:
        """learn_model in a process of its own, in a group of its own, at the lowest priority; its JSON lines. Ended for
        a person: a training's lines so far, anything else raises Stopped."""
        self._room(gen)
        env = dict(os.environ, OMP_NUM_THREADS=_env("SPEECH_CPU_THREADS", "1"), PYTHONWARNINGS="ignore")
        env.pop("DEEPSEEK_API_KEY", None)
        lines: list[dict[str, Any]] = []
        with self._lock:
            self._alive(gen)
            self._stopped = False
            proc = self._proc = subprocess.Popen(
                ["nice", "-n", "19", *self.trainer, *args], env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, start_new_session=True,
                cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        threading.Thread(target=self._hold, args=(proc,), name="asr-learn-hold", daemon=True).start()
        tail = ""
        try:
            for line in proc.stdout or ():
                try:
                    said = json.loads(line) if line.startswith("{") else None
                except ValueError:
                    said = None
                if said:
                    lines.append(said)
                    LOG.info("learn: %s", line.strip()[:300])
                elif line.strip():
                    tail = line.strip()[:300]
            code = proc.wait()
        finally:
            if proc.poll() is None:
                self.stop("the service stopped reading it")
            self._proc = None
        self._alive(gen)
        if self._stopped:
            if args[0] == "train":
                return lines
            raise Stopped()
        if code:
            raise (Killed if code == -signal.SIGKILL else RuntimeError)(f"learn_model {args[0]} ended {code}: {tail}")
        return lines

    def _fetch(self, repo: str, name: str, revision: str, sha: str, **kind: str) -> str:
        """One pinned file into the models' cache, its bytes checked each time it is used."""
        from huggingface_hub import hf_hub_download

        folder = os.path.join(ENGINES[BASE].model_root, "learn-base")
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            os.makedirs(folder, exist_ok=True)
            if shutil.disk_usage(folder).free < 4e9:
                raise RuntimeError("אין 4GB פנויים בדיסק למה שהלמידה צריכה")
            path = hf_hub_download(repo, name, revision=revision, local_dir=folder, **kind)
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
        if digest.hexdigest() != sha:
            os.unlink(path)
            raise RuntimeError(f"{repo}/{name}: its bytes are not the pinned ones")
        return path

    def _base(self) -> str:
        """The published checkpoint that can be trained (273 MB)."""
        return self._fetch(BASE_REPO, "model.pt", BASE_REVISION, BASE_SHA)

    def _general(self) -> list[dict[str, Any]]:
        """Ordinary Hebrew's clips; the first call takes them out of FLEURS' archive (153 MB) and drops it."""
        folder = os.path.join(ENGINES[BASE].model_root, "learn-general")
        index = os.path.join(folder, "rows.json")
        if os.path.isfile(index):
            return _read(index, [])
        from huggingface_hub import hf_hub_download

        archive = self._fetch(FLEURS, "data/he_il/audio/dev.tar.gz", FLEURS_REVISION, FLEURS_SHA, repo_type="dataset")
        table = hf_hub_download(FLEURS, "data/he_il/dev.tsv", revision=FLEURS_REVISION, repo_type="dataset",
                                local_dir=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(archive)))))
        with open(table, encoding="utf-8") as f:
            lines = [x.rstrip("\n").split("\t") for x in f]
        rows = pick_general(lines)
        want = {r["id"]: r for r in rows}
        os.makedirs(folder, exist_ok=True)
        with tarfile.open(archive, "r|gz") as tar:         # read in order, clip by clip; a name is never a path here
            for member in tar:
                r = want.get(os.path.basename(member.name))
                if r and member.isfile():
                    r["wav"] = os.path.join(folder, r["id"])
                    with open(r["wav"], "wb") as f:
                        shutil.copyfileobj(tar.extractfile(member), f)
        _write(index, [r for r in rows if r.get("wav")])
        os.unlink(archive)
        return _read(index, [])

    # ── the learned models ───────────────────────────────────────────────────────────────
    def _register(self, name: str, card: dict[str, Any]) -> None:
        ENGINES[name] = LearnedEngine(name, os.path.join(self.models, name), card)

    def _load_models(self) -> None:
        for name in sorted(os.listdir(self.models)):
            card = _read(os.path.join(self.models, name, "card.json"), None)
            if card and name not in ENGINES:
                self._register(name, card)

    def _trim(self, *keep: str) -> None:
        """The one hearing now and the one before it (the way back); an older one is only disk."""
        for name in os.listdir(self.models):
            if name not in keep:
                self._drop_model(name)

    # ── what the screen and the shell say ────────────────────────────────────────────────
    def history(self) -> list[dict[str, Any]]:
        return [r for r in (_read(os.path.join(self.runs, n), None) for n in sorted(os.listdir(self.runs))) if r]

    def minutes(self) -> dict[str, float]:
        out = {"train": 0.0, "test": 0.0, "test_words": 0}
        for rec in self._records():
            ready = rec.get("ready") or {"minutes": 0, "words": 0}
            out[rec["split"]] += ready["minutes"]
            if rec["split"] == "test":
                out["test_words"] += ready["words"]
        return {k: round(v, 1) for k, v in out.items()}

    def status(self) -> dict[str, Any]:
        recs = self._records()
        people = []
        for pid, p in self.people().items():
            mine = [r for r in recs if r["person"] == pid]
            people.append({"id": pid, "name": p["name"], "since": p["since"], "recordings": len(mine),
                           "minutes": round(sum(r["seconds"] for r in mine) / 60, 1)})
        model = CHOICES.get(ROLE)
        card = _read(os.path.join(self.models, model or "", "card.json"), None) if model else None
        ready = self.minutes()
        asked = [{"id": k, "name": v["name"], "recordings": v["count"]}
                 for k, v in _read(os.path.join(self.root, "seen.json"), {}).items() if k not in self.people()]
        return {"on": self.on or bool(people), "hours": self.hours, "people": people, "not_asked": asked, "waiting": sum("big" not in r for r in recs),
                "ready": ready, "needs": {"train": self.min_all, "test_words": self.min_test_words},
                "settles": bool(self.key), "doing": self.doing, "error": self.last_error,
                "hearing": {"model": model, "learned": card}, "runs": self.history()[-12:],
                "goes_on": bool(_read(os.path.join(self.root, "state.json"), {}).get("going"))}



def _big_loaded() -> bool:
    return any(not e.small and (e._model is not None or e._state.state == "loading") for e in list(ENGINES.values()))
