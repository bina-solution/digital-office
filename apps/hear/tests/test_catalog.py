#!/usr/bin/env python3
"""test_catalog — the model catalogue of «שמע» and its live draft (DGO-4034, the owner's msg 7404).

«שיהיה בשמע מאגר עדכני של כל המודלים … להורדה … ושאוכל מהתצוגה לבחור», and «אפשרות לזמן אמת ותמלול ראשוני מהיר».
What is tested here is everything around the recognisers, with them stood in for (the real ones are proven on the
Dell with FLEURS clips):

- catalog.json: every entry has its id, name, languages and verdict; a runnable one is pinned (repo + 40-hex
  revision) and is an engine; a research one is not, and says why it does not run here; the three built in are
  described, never rebuilt;
- the choice: a model chosen for a language hears that language only once it is on disk (a job never waits for a
  download); `live`/`fast` name the language's live model; nothing chosen = the rule as it was; a choice survives a
  restart (models.json);
- the screen's acts: choosing a model not on disk starts its download; a model is never chosen for a language it
  does not hear, nor a non-streaming one for live; a download is refused when it would leave the disk under the
  reserve; a built-in model, or one chosen, is never removed;
- every download keeps the disk reserve (a job's too); two callers of one download: one fetch, no hang;
- one model in memory, except a small one beside the big one: a small one evicts only the other small ones; a big
  one evicts every model not held (a live stream's stays);
- the live stream: sound in, the partial line out; a pause (the recogniser's endpoint) closes a line; the end gives
  the whole draft; a stream nobody feeds is closed and its hold on the model released.

On the tree before this change every case fails: there was no catalogue, no choice and no live stream.

Run in hear's image (numpy, fastapi, faster-whisper), from apps/hear:  python3 tests/test_catalog.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
DATA = tempfile.mkdtemp(prefix="asr-catalog-test-")
os.environ.update(SPEECH_DATA_DIR=DATA, SPEECH_MODEL_DIR=os.path.join(DATA, "models"), SPEECH_DIARIZE="0",
                  SPEECH_IDLE_UNLOAD_SECONDS="0", SPEECH_LIVE_IDLE_SECONDS="1")

import numpy as np  # noqa: E402

from asr import app as service  # noqa: E402,F401  (the app imports the catalogue and live as it runs)
from asr import catalog  # noqa: E402
from asr import engine as eng  # noqa: E402
from asr import live as livemod  # noqa: E402

FAIL: list[str] = []
RATE = eng.SAMPLE_RATE


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def on_disk(engine, yes=True):
    """A model as the volume holds it: its folder and the marker with its revision."""
    os.makedirs(engine.model_dir, exist_ok=True)
    marker = os.path.join(engine.model_dir, ".ready")
    if yes:
        with open(marker, "w", encoding="utf-8") as f:
            f.write(engine.revision)
    elif os.path.exists(marker):
        os.remove(marker)
    engine._disk_checked = False


# ── a streaming recogniser, stood in for: sherpa-onnx's OnlineRecognizer as LiveStream calls it
class OnStream:
    def __init__(self):
        self.samples = 0
        self.decoded = 0
        self.finished = False

    def accept_waveform(self, rate, samples):
        assert rate == RATE
        self.samples += len(samples)

    def input_finished(self):
        self.finished = True


class OnRec:
    """One word per half second heard; a stretch of exact silence (zeros) after words is an endpoint."""

    def __init__(self):
        self.silent_tail = {}

    def create_stream(self):
        return OnStream()

    def is_ready(self, s):
        return s.decoded < s.samples

    def decode_stream(self, s):
        s.decoded = s.samples

    def get_result(self, s):
        return " ".join(f"מילה{i}" for i in range(s.decoded // (RATE // 2)))

    def is_endpoint(self, s):
        return getattr(s, "pause", False)

    def reset(self, s):
        s.samples = s.decoded = 0
        s.pause = False


def main() -> int:
    data = json.load(open(HERE / "asr" / "catalog.json", encoding="utf-8"))
    models = data["models"]
    E = eng.ENGINES

    # ── the catalogue itself
    ids = [m["id"] for m in models]
    check(len(ids) == len(set(ids)) and len(ids) >= 30, f"{len(ids)} entries, each id once")
    for m in models:
        need = ("id", "name", "languages", "verdict")
        if not all(m.get(k) for k in need):
            check(False, f"{m.get('id')}: has {need}")
        if not set(m["languages"]) <= {"he", "en"}:
            check(False, f"{m['id']}: languages are he/en")
        for w in m.get("wer") or []:
            if w.get("src") not in data["sources"] and w.get("src") != "card" or w.get("set") not in data["sets"]:
                check(False, f"{m['id']}: a WER names its set and its source ({w})")
        rt = m.get("runtime")
        if rt and rt.get("kind") in eng.RUNNABLE:
            if not re.fullmatch(r"[0-9a-f]{40}", m.get("revision") or ""):
                check(False, f"{m['id']}: a runnable model is pinned to a revision")
            if m["id"] not in E and m.get("builtin") not in E:
                check(False, f"{m['id']}: a runnable entry is an engine")
            if rt["kind"].startswith("sherpa") and not m.get("builtin") and not (rt.get("ctor") and rt.get("files")):
                check(False, f"{m['id']}: a sherpa model names its constructor and files")
            if rt["kind"] == "tinyasr" and not (rt.get("pack") and set(rt.get("files") or {}) == {"model", "vad"}
                                                and set(rt["files"].values()) == set(rt.get("allow_patterns") or [])):
                check(False, f"{m['id']}: a TinyASR pack names its folder and its two files, and fetches only them")
        else:
            if m["id"] in E:
                check(False, f"{m['id']}: a research entry is not an engine")
            if not m.get("not_here"):
                check(False, f"{m['id']}: a research entry says why it does not run here")
    check(not [f for f in FAIL], "every entry has its fields, pins and reasons")

    # ── the same words in English: an English DGO shows no Hebrew (DGO-3313)
    heb = re.compile(r"[\u0590-\u05FF]")
    served = {m["id"]: m for m in eng.catalog_entries()}
    missing = [f"{m['id']}.{k}" for m in models for k in ("name", "by", "licence", "verdict", "not_here")
               if heb.search(m.get(k) or "") and not served[m["id"]]["en"].get(k)]
    check(not missing, f"every Hebrew word of an entry has its English beside it {missing}")
    left = [i for i in data["en"] if i != "about" and (i not in served or heb.search(json.dumps(data["en"][i], ensure_ascii=False)))]
    check(not left, f"the English is of entries that exist, and holds no Hebrew {left}")
    best = next(m for m in models if m["id"] == "ivrit-zipformer")
    check(best["size_mb"] < 100 and best["streaming"] and "live_he" in best["default_for"],
          "the small Hebrew model (ivrit.ai's zipformer): under 100 MB, streaming, the default live Hebrew model")
    check(E["ivrit"].entry is None and (E["ivrit"].entry_info or {}).get("size_mb") == 1622,
          "a built-in engine is described by the catalogue, not rebuilt (its folder stays where the office holds it)")
    check(E["ivrit"].model_dir.endswith("/whisper-large-v3-turbo-ct2"), "…ivrit's folder unchanged")
    z = E["ivrit-zipformer"]
    check(isinstance(z, eng.SherpaEngine) and z.small and z.only_language == "he",
          "the zipformer is a sherpa engine, small, Hebrew only")
    check(z.model_dir.endswith("/ivrit-ai--zipformer2-66m-streaming-he"), "a catalogue model's folder carries its owner")
    check(not E["ivrit-large-v3"].small and type(E["ivrit-large-v3"]) is eng.Engine, "large-v3 is faster-whisper, big")
    check(not E["omniasr-300m"].small, "omniASR (365 MB) is not small: beside ivrit it was an OOM at 2.5 GB")
    check(E["whisper-small-he"].entry["runtime"].get("subdir") == "ct2", "a model kept in a subfolder says so")

    # ── the choice
    check(eng.engine_for(None, "he") is E["ivrit"] and eng.engine_for(None, "en") is E["parakeet"],
          "nothing chosen: Hebrew → ivrit, English → parakeet, as before")
    check(eng.CHOICES.get("live_he") == "ivrit-zipformer", "the live Hebrew role defaults to the catalogue's default_for")
    check(eng.engine_for("live", "he") is E["ivrit"], "`live` with its model not on disk → the language's model, never a wait")
    on_disk(z)
    check(eng.engine_for("live", "he") is z and eng.engine_for("fast", "he") is z, "…on disk: `live`/`fast` → the zipformer")
    eng.CHOICES.set("he", "ivrit-large-v3", by="test")
    check(eng.engine_for(None, "he") is E["ivrit"], "Hebrew chosen as large-v3, not yet on disk → ivrit hears it meanwhile")
    on_disk(E["ivrit-large-v3"])
    check(eng.engine_for(None, "he") is E["ivrit-large-v3"], "…once on disk, Hebrew with no model → large-v3")
    check(eng.engine_for("ivrit", "he") is E["ivrit"], "a named model still wins over the choice")
    check(eng.Choices().get("he") == "ivrit-large-v3", "the choice survives a restart (models.json)")
    o = service._options("he", None, None, None, model=None)
    check(o["model"] == "ivrit-large-v3", f"a job records the model that heard it (got {o['model']})")
    o = service._options("he", None, None, None, model=service._model("fast", strict=True))
    check(o["model"] == "ivrit-zipformer", f"the API's model=fast is the live model (got {o['model']})")
    eng.CHOICES.set("he", None)
    check(eng.engine_for(None, "he") is E["ivrit"], "choosing nothing goes back to the default")

    # ── the screen's acts
    fetched = []
    orig_ensure = eng.Engine.ensure_model

    def fake_ensure(self):
        fetched.append(self.name)
        on_disk(self)
        return self.model_dir

    eng.Engine.ensure_model = fake_ensure
    try:
        r = catalog.choose("en", "parakeet-ultra", by="test")
        time.sleep(0.3)
        check("parakeet-ultra" in fetched and r["chosen"]["en"] == "parakeet-ultra",
              "choosing a model not on disk starts its download, and the choice is kept")
        check(eng.engine_for(None, "en") is E["parakeet-ultra"], "…English then goes to it")
        for role, mid, why in (("he", "parakeet-ultra", "a model for a language it does not hear"),
                               ("en", "ivrit", "a built-in Hebrew model for English"),
                               ("live_he", "ivrit-large-v3", "a non-streaming model for live"),
                               ("he", "kroko-he", "a research entry"),
                               ("he", "no-such-model", "an unknown model"),
                               ("xx", "ivrit", "an unknown role")):
            try:
                catalog.choose(role, mid)
                check(False, f"refused: {why}")
            except catalog.Refused as exc:
                check(exc.status in (400, 404, 409), f"refused: {why} ({exc.status}: {exc})")
        for mid, why in (("ivrit", "a built-in model"), ("parakeet-ultra", "a model chosen for a language")):
            try:
                catalog.remove(mid)
                check(False, f"never removed: {why}")
            except catalog.Refused as exc:
                check(exc.status == 409, f"never removed: {why}")
        on_disk(E["whisper-tiny"])
        catalog.remove("whisper-tiny")
        check(not E["whisper-tiny"].model_present() and not os.path.exists(E["whisper-tiny"].model_dir),
              "a downloaded catalogue model, chosen for nothing, is removed from the disk")
        real_usage = catalog.shutil.disk_usage
        catalog.shutil.disk_usage = lambda p: SimpleNamespace(total=0, used=0, free=4000e6)
        try:
            catalog.download("ivrit-v2-d4")
            check(False, "a download that leaves the disk under the reserve is refused")
        except catalog.Refused as exc:
            check(exc.status == 507 and "מקום" in str(exc), f"a download that leaves the disk under the reserve is refused ({exc})")
        finally:
            catalog.shutil.disk_usage = real_usage
        v = catalog.view()
        row = {m["id"]: m for m in v["models"]}
        check(row["parakeet-ultra"]["roles"] == ["en"] and row["parakeet-ultra"]["on_disk"], "the screen sees the choice")
        check(row["kroko-he"]["runnable"] is False and "runtime" not in row["kroko-he"],
              "the screen sees a research entry as not runnable")
    finally:
        eng.Engine.ensure_model = orig_ensure
        eng.CHOICES.set("en", None)

    # ── every download keeps the disk's reserve — a job's too, not only the screen's; and a model two callers want
    #    is fetched once, the second waiting WITHOUT the lock the first needs to finish (both: the second reader)
    class Stub:
        pass

    real_usage = eng.shutil.disk_usage
    real_hub = sys.modules.get("huggingface_hub")
    try:
        eng.shutil.disk_usage = lambda p: SimpleNamespace(total=0, used=0, free=4000e6)
        big = E["ivrit-v2-d4"]
        try:
            big.acquire()
            big.release()
            check(False, "a job naming a catalogue model the disk has no room for is refused")
        except eng.NoRoom:
            check(big._model is None and big.state()["state"] == "error" and "מקום" in (big.state()["last_error"] or ""),
                  "a job naming a catalogue model the disk has no room for is refused, and says why")
        eng.shutil.disk_usage = lambda p: SimpleNamespace(total=0, used=0, free=100000e6)
        calls = []

        def slow_snapshot(repo_id, revision, local_dir, allow_patterns=None):
            calls.append(repo_id)
            time.sleep(1.0)
            os.makedirs(local_dir, exist_ok=True)

        sys.modules["huggingface_hub"] = SimpleNamespace(snapshot_download=slow_snapshot)
        wb = E["whisper-base"]
        wb._open = lambda path: Stub()
        on_disk(wb, yes=False)
        catalog.download("whisper-base")          # the screen's download, on its own thread
        time.sleep(0.2)
        done = []

        def job():
            wb.acquire()
            done.append(wb.state()["state"])
            wb.release()

        t = threading.Thread(target=job, daemon=True)
        t.start()
        t.join(10)
        check(done == ["ready"] and calls == [wb.repo] and wb.model_present(),
              f"a job for a model the screen is downloading waits for it and runs: one fetch, no hang ({done}, {calls})")
    finally:
        eng.shutil.disk_usage = real_usage
        if real_hub is not None:
            sys.modules["huggingface_hub"] = real_hub
        else:
            sys.modules.pop("huggingface_hub", None)

    # ── one model in memory, except a small one
    class Model:
        pass

    k = E["kroko-en"]
    check(k.small, "kroko-en is small too")
    for e in (E["ivrit"], E["whisper"], z, k):
        e._open = lambda path, e=e: Model()
        on_disk(e)
    with E["ivrit"].session():
        pass
    with z.session():
        pass
    check(z._model is not None and E["ivrit"]._model is not None, "a small model loads beside the big one, evicting nothing big")
    with k.session():
        pass
    check(k._model is not None and z._model is None and E["ivrit"]._model is not None,
          "…a second small one evicts the first, so idle small ones never pile up beside the big one")
    z.acquire()                       # a live stream holds the small model
    with E["whisper"].session():
        pass
    check(E["ivrit"]._model is None and k._model is None and z._model is not None,
          "a big model evicts the other big one and every idle small one, never a small one held by a live stream")
    z.release()

    # ── the live stream
    rec = OnRec()
    z._model = eng._SherpaOnline(rec, "he")
    st = livemod.LIVE.start("he")
    check(st["model"] == "ivrit-zipformer" and st["sample_rate"] == RATE, "a live stream opens on the live Hebrew model")
    pcm = (np.zeros(RATE, dtype="<i2") + 100).tobytes()          # one second
    a = livemod.LIVE.feed(st["id"], pcm)
    check(a["partial"] == "מילה0 מילה1" and a["lines"] == [], f"a second of sound → the partial line ({a})")
    livemod.LIVE._streams[st["id"]].stream.stream.pause = True
    b = livemod.LIVE.feed(st["id"], pcm)
    check(b["lines"] == ["מילה0 מילה1 מילה2 מילה3"] and b["partial"] == "", f"a pause closes the line ({b})")
    c = livemod.LIVE.end(st["id"])
    check(c["text"].startswith("מילה0 מילה1 מילה2 מילה3") and len(c["lines"]) == 2, f"the end gives the whole draft ({c['lines']})")
    check(z.state()["busy"] is False, "the end releases its hold on the model")
    try:
        livemod.LIVE.feed(st["id"], pcm)
        check(False, "a closed stream is not fed")
    except livemod.LiveRefused as exc:
        check(exc.status == 404, "a closed stream is not fed (404)")
    st2 = livemod.LIVE.start("he")
    time.sleep(7)
    check(livemod.LIVE.count() == 0 and z.state()["busy"] is False, "a stream nobody feeds is closed, its hold released")
    try:
        livemod.LIVE.start("he", "ivrit")
        check(False, "live in a model that does not stream is refused")
    except livemod.LiveRefused as exc:
        check(exc.status == 409, "live in a model that does not stream is refused (409)")
    try:
        livemod.LIVE.start("he", "kroko-en")
        check(False, "live in a model that does not hear the language is refused")
    except livemod.LiveRefused as exc:
        check(exc.status == 400, f"live in a model that does not hear the language is refused (400: {exc})")
    st3 = livemod.LIVE.start("he")
    quiet = (np.zeros(int(RATE * 0.4), dtype="<i2") + 100).tobytes()   # 0.4 s: no word yet
    livemod.LIVE._streams[st3["id"]].stream.stream.pause = True
    livemod.LIVE.feed(st3["id"], quiet)
    d = livemod.LIVE.feed(st3["id"], quiet)
    check(d["lines"] == [] and d["partial"] == "",
          f"an endpoint with no words resets too, so the next word is not a line of its own ({d})")
    livemod.LIVE.end(st3["id"])
    try:
        livemod.LIVE.feed(st2["id"], b"\0" * (livemod.MAX_PIECE_BYTES + 2))
        check(False, "a piece over 10 s is refused")
    except livemod.LiveRefused as exc:
        check(exc.status in (404, 413), "a piece over 10 s is refused")

    print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
