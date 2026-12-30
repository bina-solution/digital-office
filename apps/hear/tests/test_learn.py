#!/usr/bin/env python3
"""test_learn — the DGO teaches its small model the voices of its own people (DGO-4187).

What is tested is everything around the two models and the language model, with those stood in for (the training itself
is measured on real recordings, apps/hear/AGENT.md):

- only a person who agreed is kept; another's recording leaves a name to ask, never a sound; the same sound once;
- about every fifth recording is the test's, and never the training's;
- a recording is cut at silences, 2-18 s; two hearings that agree are taken, the rest are settled by a language model,
  whose answer counts only when it stays near what was heard; no key: only hearings that nearly agree;
- a better model is registered and hears live Hebrew; one that is no better, by chance only, or worse in ordinary
  Hebrew changes nothing; an unfinished training or export is never installed; the learned model survives a restart;
- a person's job cancels the night's hearing, holds the training, and ends it when it needs a big model;
- a recording counted as several speakers is learned from only when every clip is its person's voice;
- the agreement taken back deletes the sound, the clips and the model that learned from them, in the middle of a
  training too; a process that was cut leaves no sound behind;
- nothing here can lose a transcript: a failure of the learning leaves the job completed.

Run in hear's image, from apps/hear:  python3 tests/test_learn.py
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
DATA = tempfile.mkdtemp(prefix="asr-learn-test-")
os.environ.update(SPEECH_DATA_DIR=DATA, SPEECH_MODEL_DIR=os.path.join(DATA, "models"), SPEECH_DIARIZE="0",
                  SPEECH_IDLE_UNLOAD_SECONDS="0", SPEECH_LEARN_MIN_MINUTES="0.1", SPEECH_LEARN_MIN_NEW_MINUTES="0.1",
                  SPEECH_LEARN_MIN_TEST_WORDS="2", DEEPSEEK_API_KEY="", HF_HUB_OFFLINE="1")

from asr import app as service  # noqa: E402
from asr import engine as eng  # noqa: E402
from asr import learn as learnmod  # noqa: E402
from asr import learn_text as text  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


L = service.LEARN
JOBS = service.JOBS
WORDS = [{"w": f" מילה{i}", "start": i * 0.6, "end": i * 0.6 + 0.4} for i in range(20)]


def job(n: int, person: str | None = "tg:1", model: str = "ivrit", name: str = "דוד"):
    src = os.path.join(DATA, f"{n:032x}.ogg")
    Path(src).write_bytes(b"sound %d" % n)
    options = {"language": "he", "speaker": person, "speaker_name": name} if person else {"language": "he"}
    return SimpleNamespace(id=f"tr_{n:012x}", created=f"2026-12-27T00:{n:02d}:00Z", source={"path": src}, options=options,
                           result={"duration": 12.0, "model": {"id": model}, "segments": [{"words": WORDS}], "speakers": []})


def files(folder):
    return sorted(os.listdir(folder))


# ── who is kept ──────────────────────────────────────────────────────────────────────────────────
L.finished(job(1))
check(files(L.kept) == [], "a person nobody asked: no sound is kept")
check(L.status()["not_asked"] == [{"id": "tg:1", "name": "דוד", "recordings": 1}], "…only a name to ask")
L.agree("tg:1", "")
check(L.status()["people"][0]["name"] == "דוד" and not L.status()["not_asked"], "agreed: called by the name the caller gave")
for i in range(1, 11):
    L.finished(job(i))
L.finished(job(3))
L.finished(job(40, person=None))
L.finished(job(41, person="tg:2"))
recs = L._records()
check(len(recs) == 10, "ten recordings kept: the same sound once, nobody else's")
check({r["split"] for r in recs} == {"test", "train"} and 1 <= [r["split"] for r in recs].count("test") <= 4, "about a fifth is the test's, by the id: a full bank changes nothing in it")
check(all(r.get("big") for r in recs), "the big model's words are kept with it")
L.finished(job(11, model="fast-one"))
check("big" not in L._records()[-1] and L.status()["waiting"] == 1, "heard by the small one only: waits for the big one")
told, rec = job(13), {}
told.result["speakers_told"] = True
L._hearing(rec, told)
check(rec == {}, "one voice only because it was said so: nothing is taken, and the night hears it and counts (DGO-4575)")
try:
    L.agree("../x y", "")
    check(False, "an id that is not one is refused")
except learnmod.Refused:
    check(True, "an id that is not one is refused")
broken = job(12)
broken.result = None
L.finished(broken)
check(True, "a job the learning cannot read raises nothing")

# ── the words ────────────────────────────────────────────────────────────────────────────────────
runs = text.cuts([{"w": "א", "start": i * 0.5, "end": i * 0.5 + 0.45} for i in range(120)])
check(all(r[-1]["end"] - r[0]["start"] <= text.MAX_S for r in runs) and sum(map(len, runs)) == 120, "a run without a pause is cut under 18 s, no word lost")
check(text.words("קָפֶה, ״בינה״!") == ["קפה", "בינה"] and text.words('צה"ל') == ["צהל"], "niqqud and marks are not words")
check(text.edits("א ב ג".split(), "א ג ד".split()) == 2, "edits counts words")
clips = [{"id": "a", "big": "שלום לך", "small": "שלום לך"}, {"id": "b", "big": "אני הזריה מהלשכה", "small": "אני עזריה מהלשכה"},
         {"id": "c", "big": "מה שלומך היום", "small": "מה שלומך היום הזה"}]
got = text.settle(clips, [], "")
check(set(got) == {"a"}, "no key: two hearings apart are not learned from")
sent = []


def llm(messages, key):
    sent.append(messages[1]["content"])
    return json.dumps({"clips": [{"id": "b", "text": "אני עזריה מהלשכה", "sure": True},
                                 {"id": "c", "text": "סיכום של השיחה: הדובר שאל לשלומו של חבר ותיק שלו", "sure": True},
                                 {"id": "zz", "text": "לא קיים"}]})


got = text.settle(clips, [], "k", ask=llm)
check(got["b"] == {"text": "אני עזריה מהלשכה", "sure": True, "by": "llm"}, "a language model settles two hearings")
check("c" not in got and "zz" not in got, "an answer far from what was heard, or of no clip, is dropped")
check('"a"' not in sent[0], "what both heard alike is not sent out")
check(text.settle(clips, [], "k", ask=lambda m, k: "not json").keys() == {"a"}, "an answer that is not JSON settles nothing")
rows = learnmod.pick_general([[str(i // 3), f"{i}.wav", "x", "טקסט", "y", "16000"] for i in range(90)], test=10, train=30)
tests = {int(r["id"][:-4]) // 3 for r in rows if r["split"] == "general"}
learns = {int(r["id"][:-4]) // 3 for r in rows if r["split"] == "general-train"}
check(len(rows) == 40 and not tests & learns, "ordinary Hebrew: no sentence both tests and teaches")

# ── the night: train and decide ──────────────────────────────────────────────────────────────────
def make_ready():
    for r in L._records():
        if r.get("big"):
            learnmod._write(os.path.join(L.clips, r["id"] + ".json"),
                            {"clips": [{"id": r["id"] + "-000", "start": 0.0, "end": 12.0, "text": "אחת שתיים שלוש"}]})
            learnmod._write(os.path.join(L.kept, r["id"] + ".json"), dict(r, ready={"minutes": 0.2, "words": 3, "voice": True}))


make_ready()
n_test = [r["split"] for r in L._records() if r.get("ready")].count("test")
check(L.minutes() == {"train": round((10 - n_test) * 0.2, 1), "test": round(n_test * 0.2, 1), "test_words": n_test * 3}, "what is ready is counted from the records")
L._window = lambda: 300.0
L._base = lambda: "base.pt"
L._files = lambda name: "/published/" + name
L._rows = lambda work, gen: [{"id": "x", "wav": "x", "ref": "y", "split": "train"}]
script: list = []
outcome: dict = {}


def scores(now=124, new=90, general=27.0, published=27.5):
    return [{"model": m, "split": sp, "words": 1660, "errors": e, "wer": w} for m, sp, e, w in (
        ("new", "test", new, round(new / 16.6, 2)), ("now", "test", now, round(now / 16.6, 2)), ("published", "test", 124, 7.47),
        ("new", "general", 1, general), ("now", "general", 1, 27.5), ("published", "general", 1, published))]


def fake(args, gen):
    L._alive(gen)
    script.append(args[0])
    if args[0] == "train":
        if outcome.get("kept"):
            Path(args[2]).write_bytes(b"weights")
        if outcome.get("then"):
            outcome.pop("then")()
        L._alive(gen)
        return outcome["lines"]
    if args[0] == "export":
        os.makedirs(args[2])
        for f in outcome.get("files", learnmod.FILES):
            Path(args[2], f).write_bytes(b"onnx")
        if outcome.get("cut", 0) > 0:
            outcome["cut"] -= 1
            raise learnmod.Stopped()
        return []
    return outcome["check"]


L._run = fake


def train(**what):
    outcome.clear()
    outcome.update({"lines": [{"score": "test", "wer": 7.4}, {"done": True, "left": what.get("left", 0)}], "check": scores()}, **what)
    script.clear()
    try:
        L._train(L._gen)
    except (RuntimeError, learnmod.Gone) as exc:
        return type(exc).__name__
    return L.history()[-1]["result"] if script else "none"


def hearing():
    return eng.CHOICES.get("live_he")


PUBLISHED = "ivrit-zipformer"
check(train(lines=[{"score": "test", "wer": 7.4}]) == "stopped" and hearing() == PUBLISHED, "a training cut before a result counts for nothing")
check(train(kept=1, files=("encoder.int8.onnx",)) == "RuntimeError" and hearing() == PUBLISHED and files(L.models) == [], "an export that is not whole is never installed")
check(train(kept=1) == "none", "…and that night does not try again")
L._note(failed="")
check(train(kept=1, cut=3) == "stopped" and hearing() == PUBLISHED, "an export ended three times for people's jobs: nothing is installed")
check(os.path.isfile(os.path.join(L.progress, "best.pt")), "…and the next night compares it")
check(train(check=scores(new=117), left=2) == "goes on" and script == ["train", "export", "check"] and hearing() == PUBLISHED, "epochs to go: not better yet, and not over")
check(train(left=1) == "goes on" and script == ["train"], "the next night goes on, though nothing new was recorded")
check(train(kept=1, check=scores(new=117)) == "no better" and hearing() == PUBLISHED, "seven errors fewer is chance: the model stays")
check(train(kept=1) == "none", "nothing new was recorded: no training")
L._note(learned=[])
check(train(kept=1, check=scores(general=28.6)) == "no better" and hearing() == PUBLISHED, "ordinary Hebrew got worse than the published model's: the model stays")
check(not os.path.exists(L.progress), "all its epochs done: nothing of it is left")
check(not L.status()["goes_on"], "…and the screen says so")
L._note(learned=[])
L._rows = lambda work, gen: 1 / 0
os.makedirs(L.progress)
L._note(going={"from": PUBLISHED, "ids": []})
try:
    L._train(L._gen)
except ZeroDivisionError:
    pass
check(os.path.isdir(L.progress), "a night that failed before it trained loses no earlier night's work")
L._rows = lambda work, gen: [{"id": "x", "wav": "x", "ref": "y", "split": "train"}]
L._note(failed="")

# whoever the weights learned from on an earlier night can still be forgotten, with no recording left in the bank
learnmod.shutil.rmtree(L.progress)
os.makedirs(L.progress)
L._note(going={"from": PUBLISHED, "ids": [], "people": ["tg:earlier"]})


def killed():
    raise learnmod.Killed("ended -9")


check(train(then=killed) == "Killed" and os.path.isdir(L.progress), "taken by the kernel: the earlier nights' work is kept")
L._note(failed="")
check(train(kept=1, cut=1, left=3) == "better" and script == ["train", "export", "export", "check"], "ended once for a person's job, the export is made again")
name = hearing()
check({"tg:1", "tg:earlier"} <= set(learnmod._read(os.path.join(L.models, name, "card.json"), {})["people"]), "the model's card names everyone it ever learned from")
check(L.history()[-1]["from"] == PUBLISHED and learnmod._read(os.path.join(L.root, "state.json"), {})["going"]["from"] == name and os.path.isdir(L.progress) and L.status()["goes_on"], "better with epochs to go: it hears, and goes on")
check(name.startswith("learned-") and eng.engine_for("fast", "he").name == name, "better: it hears live Hebrew and the fast voice notes")
card = L.status()["hearing"]["learned"]
check(card["after"] == 5.42 and card["before"] == 7.47 and card["people"] == ["tg:1", "tg:earlier"], "its card: before, after, whose")
check(files(os.path.join(L.models, name)) == sorted((*learnmod.FILES, "card.json", "model.pt")), "its files are whole")
check(not os.path.exists(os.path.join(L.root, "work")), "the training's folder is gone")
eng.CHOICES.set("live_he", "telegram-tinyasr-he")
check(train(kept=1) == "none" and hearing() == "telegram-tinyasr-he" and os.path.isdir(L.progress),
      "a person chose an engine nothing is taught for: no training takes its place, and the nights so far are kept")
eng.CHOICES.set("live_he", name)

# ── what a restart finds ─────────────────────────────────────────────────────────────────────────
eng.ENGINES.pop(name)
os.makedirs(os.path.join(L.root, "work"))
Path(L.root, "work", "a.wav").write_bytes(b"sound")
Path(L.kept, "tr_orphan.ogg").write_bytes(b"sound")
learnmod.Learn(JOBS)
check(eng.engine_for("fast", "he").name == name, "a learned model survives a restart")
check(not os.path.exists(os.path.join(L.root, "work")) and "tr_orphan.ogg" not in files(L.kept), "sound that a cut process left is deleted")
check(len([f for f in files(L.kept) if f.endswith(".ogg")]) == 11, "…and the kept recordings stay")
service.CATALOG.choose("live_he", PUBLISHED)
check(hearing() == PUBLISHED, "one choice on the screen returns the published one")
service.CATALOG.choose("live_he", name)

# ── a person's job comes first ───────────────────────────────────────────────────────────────────
real = learnmod.Learn(JOBS)
cancelled = []
state = {"queue_depth": 0, "current": None}
real.jobs = SimpleNamespace(cancel=cancelled.append, stats=lambda: state)
real._window = lambda: 300.0
real._night_job = "tr_night"
real._proc = subprocess.Popen(["sleep", "60"], start_new_session=True)
real.step_aside({"learn": "x"})
check(not cancelled, "the night's own job stops nothing")
real.step_aside({"model": "fast", "language": "he"})
check(cancelled == ["tr_night"] and real._proc.poll() is None, "a small job: the night's hearing goes, the training only waits")
os.killpg(real._proc.pid, signal.SIGSTOP)
real.step_aside({"model": None, "language": "he"})
check(real._proc.poll() == -signal.SIGTERM and real._stopped, "a job for the big model ends the training, a held one too")


def held(change):
    proc = real._proc = subprocess.Popen(["sleep", "60"], start_new_session=True)
    t = threading.Thread(target=real._hold, args=(proc,), daemon=True)
    change()
    t.start()
    time.sleep(1.5)
    status = Path(f"/proc/{proc.pid}/stat").read_text().rsplit(")", 1)[1].split()[0] if proc.poll() is None else "ended"
    if proc.poll() is None:
        real.stop("test")
    t.join(5)
    return status


check(held(lambda: state.update(current="tr_x")) == "T", "while a small job runs the training stands still")
check(held(lambda: state.update(current=None)) == "S", "…and goes on when it is done")
big = eng.ENGINES["ivrit"]
check(held(lambda: setattr(big, "_model", object())) == "ended", "a big model in memory ends it, however it came there")
big._model = None
check(held(lambda: setattr(real, "_window", lambda: 0.0)) == "ended", "the night's end ends it")
real._window = lambda: 300.0
big._model = object()
threading.Thread(target=real._room, args=(real._gen,), daemon=True).start()
time.sleep(0.5)
check(big._model is None, "before it starts, an idle big model leaves the memory")

# ── the real process: its lines, its end ─────────────────────────────────────────────────────────
script_file = Path(DATA, "trainer.py")
script_file.write_text("import os,sys,time\nprint('{\"score\": \"test\", \"wer\": 7}', flush=True)\nprint('{broken', flush=True)\n"
                       "open(sys.argv[0] + '.' + str(os.getpid()), 'w').close()\n"
                       "time.sleep(60 if sys.argv[1] == 'slow' or sys.argv[1] == 'train' else 0)\nsys.exit(3 if sys.argv[1] == 'bad' else 0)\n")
real.trainer = [sys.executable, str(script_file)]
state.update(current=None)
check(real._run(["quick"], real._gen) == [{"score": "test", "wer": 7}], "its lines are read, a broken one is not one")


def ends(args, act):
    def later():
        while real._proc is None or real._proc.poll() is not None:
            time.sleep(0.05)
        proc = real._proc                                  # it has said its lines: a busy machine is slow to start one
        while proc and proc.poll() is None and not os.path.exists(f"{script_file}.{proc.pid}"):
            time.sleep(0.05)
        time.sleep(0.2)
        act()
    threading.Thread(target=later, daemon=True).start()
    try:
        return real._run(args, real._gen)
    except Exception as exc:  # noqa: BLE001
        return type(exc).__name__


check(ends(["bad"], lambda: None) == "RuntimeError", "a process that fails says so")
check(ends(["slow"], lambda: os.kill(real._proc.pid, signal.SIGKILL)) == "Killed", "…and one the kernel took says that")
check(ends(["slow"], lambda: real.step_aside({"language": "he"})) == "Stopped", "an export ended for a person's job is not a success")
check(ends(["train"], lambda: real.step_aside({"language": "he"})) == [{"score": "test", "wer": 7}], "…a training gives what it had")


def left():
    real._gen += 1
    real.stop("forgotten")


check(ends(["train"], left) == "Gone", "forgotten from another thread in the middle of it: nothing goes on")

# ── the voice, and a whole night ─────────────────────────────────────────────────────────────────
import numpy as np  # noqa: E402

from asr import diarize  # noqa: E402
import faster_whisper.audio as fwa  # noqa: E402

sounds: dict[str, np.ndarray] = {}
released: list[int] = []
RATE = eng.SAMPLE_RATE
diarize._load_encoder = lambda *a: object()
diarize.release = lambda: released.append(1)
diarize.embed = lambda enc, x: np.array([float(x[0]), (1 - float(x[0]) ** 2) ** 0.5])
fwa.decode_audio = lambda path, sampling_rate: sounds.get(os.path.basename(path).split(".")[0], np.ones(12 * RATE, dtype=np.float32))
small = SimpleNamespace(_decode=lambda x: "מילה")


class Held:
    def __enter__(self):
        return SimpleNamespace(_model=small)

    def __exit__(self, *a):
        return False


eng.ENGINES[name].session = lambda: Held()
said_yes: list = []
text._ask = lambda messages, key: said_yes.append(1) or "{}"
queue: list = []


def fake_job(source, options):
    j = SimpleNamespace(id=f"tr_n{len(queue)}", status="queued", options=options, source=source,
                        result={"model": {"id": "ivrit"}, "segments": [{"words": WORDS}], "speakers": []})
    j.wait = lambda t: j.status != "queued" or setattr(j, "status", "completed") or True
    queue.append(j)
    return j


dropped: list = []
L.jobs = SimpleNamespace(submit=fake_job, stats=lambda: state, cancel=lambda i: None, waiting_besides=lambda i: False,
                         drop=dropped.append, job_timeout=60, data_dir=DATA)
L._train = lambda gen: None
long = 39 * 5
guest = np.ones(long * RATE, dtype=np.float32)
guest[30 * 5 * RATE:] = 0.05                               # someone else, after clip 30 of 39
speech = [{"w": f" מילה{i}", "start": i * 5 + 0.1, "end": i * 5 + 4.6} for i in range(39)]
for rid, sound in (("tr_guest", guest), ("tr_alone", np.ones(long * RATE, dtype=np.float32))):
    sounds[rid] = sound
    Path(L.kept, rid + ".ogg").write_bytes(b"x")
    learnmod._write(os.path.join(L.kept, rid + ".json"), {"id": rid, "file": rid + ".ogg", "sound": rid, "person": "tg:1", "at": "2026-12-28",
                    "seconds": 195.0, "bytes": 1, "kept": time.time(), "split": "train", "speakers": 2, "big": speech})
L.night()
now = {r["id"]: r for r in L._records()}
check(len(queue) == 1 and dropped == ["tr_n0"] and now["tr_00000000000b"].get("ready"), "a night: the big model hears what only the small one heard, and its job leaves the list")
check("tr_guest" not in now and not os.path.exists(os.path.join(L.kept, "tr_guest.ogg")), "a guest at the end of a long recording: the recording is deleted")
check(now["tr_alone"].get("ready"), "counted as two, one voice in truth: learned from")
check(released, "the voices' model leaves the memory")
state.update(current="tr_person")
learnmod._write(os.path.join(L.kept, "tr_alone.json"), {k: v for k, v in now["tr_alone"].items() if k != "ready"})
released.clear()
try:
    L._cut(dict(now["tr_alone"]), L._gen)
    check(False, "a person's job in the middle ends the night's own work")
except learnmod.Stopped:
    check(True, "a person's job in the middle ends the night's own work")
state.update(current=None)
L._save({"id": "tr_gone"}, L._gen)
check("tr_gone.json" not in files(L.kept), "a record deleted meanwhile is not written back")
learnmod._write(os.path.join(L.kept, "tr_old.json"), dict(now["tr_alone"], id="tr_old", file="tr_old.ogg", ready=None, tries=3, kept=time.time() - 8 * 86400))
Path(L.kept, "tr_old.ogg").write_bytes(b"x")
L._expire()
check("tr_old" not in {r["id"] for r in L._records()} and "tr_alone" in {r["id"] for r in L._records()}, "several voices, a week, nobody could say whose: deleted")
os.makedirs(os.path.join(L.kept, "a folder"), exist_ok=True)
learnmod.Learn(JOBS)
check(True, "a stray folder does not stop the service from starting")
os.rmdir(os.path.join(L.kept, "a folder"))
L.jobs = JOBS
del L._train

# ── a live stream opens through the same door ────────────────────────────────────────────────────
from fastapi.testclient import TestClient  # noqa: E402

aside: list = []
step, service.LEARN.step_aside = service.LEARN.step_aside, aside.append
started, service.LIVE.start = service.LIVE.start, lambda language, model: {"id": "s1"}
got = TestClient(service.app).post("/v1/live?language=he")
check(got.status_code == 200 and aside == [{"model": "live", "language": "he"}], "a live stream opens, and the night steps aside for it")
service.LEARN.step_aside, service.LIVE.start = step, started

# ── forgotten ────────────────────────────────────────────────────────────────────────────────────
gen = L._gen
L._note(learned=[])
check(train(kept=1, then=lambda: L.forget("tg:1")) == "Gone" and hearing() == PUBLISHED, "forgotten during a training: nothing of it is installed")
check(files(L.kept) == [] and files(L.clips) == [] and files(L.models) == [], "forgotten: sound, clips and model are gone")
check(name not in eng.ENGINES and not os.path.exists(os.path.join(L.root, "work")), "…the engine and the training's folder too")
check(not os.path.exists(L.progress) and not learnmod._read(os.path.join(L.root, "state.json"), {}).get("going"), "…and a training that had nights to go")
try:
    L._save({"id": "tr_late", "split": "train"}, gen)
    check(False, "a hearing that ends after that writes nothing")
except learnmod.Gone:
    check(files(L.kept) == [], "a hearing that ends after that writes nothing")
L.finished(job(2))
check(files(L.kept) == [], "…and the next recording is not kept")

print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
