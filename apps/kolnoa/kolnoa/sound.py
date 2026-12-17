"""kolnoa/sound.py — the sound room, driven from the host: voice, music, listening back, and the voiced animatic.

    voice(slug, ids, join)   script/script.md's lines -> voice/line-<id>.wav (Chatterbox, built-in voice) [+ join .wav/.mp3]
    music(slug, seconds)     the animatic's score spec -> music/cue-<n>s.{mid,wav,mp3} (FluidSynth, FluidR3_GM, -16 LUFS)
    hear(slug, ids)          whisper.cpp large-v3-turbo on each voiced line, word error against the script -> voice/hear.json
    voiceover(slug)          master/<animatic>.mp4 + the voiced lines at voice/timing.json -> master/<animatic>-voice.mp4
                             (the video copied, the music ducked under the voice, -16 LUFS / -1.5 dBTP in two passes)

Chatterbox, phonikud, FluidSynth and whisper.cpp run in the kolnoa-audio image (tools.python_in_audio: offline, capped,
admitted only when the memory is free); ffmpeg runs as in studio.py (tools.ffmpeg).
"""
import json
import re
import time
from pathlib import Path

from . import layout, tools
from .studio import _last_json, loudness

HERE = Path(__file__).resolve().parent
ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*([0-9:–\-]+)\s*\|(.*)\|\s*$")
SAY = re.compile(r"([^:«»·|]+?)\s*:\s*«([^»]+)»")
NARRATOR = ("מספר", "מספרת", "מספר/ת")


def script_lines(slug):
    """every spoken line of the script's shot table: id (the row; «4b» for a row's second line), timecode, speaker, text"""
    f = layout.path(slug) / "script/script.md"
    if not f.exists():
        raise FileNotFoundError(f"{slug}: script/script.md is missing")
    out = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        m = ROW.match(ln.strip())
        if not m:
            continue
        cells = [c.strip() for c in m.group(3).split("|")]
        said = SAY.findall(cells[-1]) if cells else []
        for k, (who, text) in enumerate(said):
            who = re.sub(r"\s*\(.*?\)\s*", "", who).strip()
            out.append({"id": m.group(1) + ("" if k == 0 else chr(ord("a") + k)), "tc": m.group(2),
                        "speaker": who, "narrator": who in NARRATOR, "text": text.strip()})
    return out


def pick(slug, ids):
    lines = {x["id"]: x for x in script_lines(slug)}
    if list(ids) == ["all"]:
        return list(lines.values())
    missing = [i for i in ids if i not in lines]
    if missing:
        raise ValueError(f"{slug}: no spoken line {', '.join(missing)} in script/script.md (it has {', '.join(lines) or 'none'})")
    return [lines[i] for i in ids]


def _mp3(wav, mp3, p, lufs=-16.0):
    """a listening copy: two-pass loudness to `lufs`, 48 kHz, MP3 192k"""
    m = loudness(wav, p)
    af = (f"loudnorm=I={lufs}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000")
    tools.ffmpeg(["-y", "-loglevel", "error", "-i", wav, "-af", af, "-ar", 48000, "-c:a", "libmp3lame", "-b:a", "192k", mp3], p)
    return float(loudness(mp3, p).get("input_i", "nan"))


def prepare():
    """once per machine: T3's weights in bfloat16 (models/derived), so a voice run never reads the float32 file"""
    d = tools.MODELS / "derived"
    want = [d / "t3_mtl23ls_v2.bf16.safetensors", d / "s3gen.f32.safetensors"]
    if all(f.exists() for f in want):
        return {"ok": True, "files": {f.name: f.stat().st_size for f in want}, "existed": True}
    work = (tools.MODELS / "derived")
    work.mkdir(parents=True, exist_ok=True)
    out, mem = tools.python_in_audio(HERE / "voice.py", ["convert", work], work, "convert", rw_models=True)
    doc = _last_json(out)
    if not doc.get("ok"):
        raise tools.Refused(f"the bfloat16 conversion failed: {out[-300:]}")
    return doc | {"memory": mem}


SAY_KEYS = ("say", "niqqud", "seed", "exaggeration", "temperature", "cfg_weight")


def says(p, line_id, text=""):
    """voice/say.json: how a line is SAID when the model mis-says the script's words. {"lexicon": {word: pointed},
    "lines": {id: {say, niqqud, seed, exaggeration, temperature, cfg_weight}}}; the script's text is never changed
    (hear still scores against it)"""
    f = p / "voice" / "say.json"
    if not f.exists():
        return {}
    doc = json.loads(f.read_text(encoding="utf-8"))
    own = doc.get("lines", {}).get(line_id, {})
    out = {k: own[k] for k in SAY_KEYS if k in own}
    words = set(re.findall(r"[\u05D0-\u05EA]+", out.get("say") or text))
    lex = {k: v for k, v in doc.get("lexicon", {}).items() if k in words}   # only this line's words: a new entry
    if lex and "niqqud" not in out:                                          # re-voices only the lines that have it
        out["lexicon"] = lex
    return out


def voice(slug, ids, join=None, as_narrator=True, redo=False):
    """one container run PER LINE (the models load, speak one line and leave); --join is assembled here by ffmpeg"""
    p = layout.path(slug).resolve()   # docker sees the real path, never a symlink to it
    lines = pick(slug, ids)
    prep = prepare()
    t0 = time.time()
    done = []
    for x in lines:
        rep = p / "voice" / f"line-{x['id']}.json"
        how = says(p, x["id"], x["text"])
        if not redo and rep.exists() and (p / "voice" / f"line-{x['id']}.wav").exists():
            d = json.loads(rep.read_text(encoding="utf-8"))
            if d.get("text") == x["text"] and d.get("says", {}) == how:   # voiced already, the same words, said the same way
                done.append(d | {"reused": True})
                continue
        job = {"line": {"id": x["id"], "speaker": "מספר" if as_narrator else x["speaker"], "text": x["text"],
                        "exaggeration": 0.5} | how}
        jf = p / "voice" / f"job-{x['id']}.json"
        jf.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
        out, mem = tools.python_in_audio(HERE / "voice.py", ["line", jf, p / "voice"], p, "voice")
        d = _last_json(out)
        if not d.get("ok"):
            raise tools.Refused(f"{slug}: line {x['id']} did not render: {out[-400:]}")
        d.update(source_speaker=x["speaker"], admitted=mem, says=how)
        rep.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        done.append(d)
    doc = {"ok": True, "slug": slug, "engine": "chatterbox-multilingual 0.1.7 (built-in voice, no cloning)",
           "prepare": prep, "lines": done, "took_s": round(time.time() - t0, 1),
           "peak_mb": max((d.get("cgroup_peak_mb") or 0) for d in done)}
    if join:
        wavs = [Path(d["wav"]) for d in done]
        j = p / "voice" / f"{join}.wav"
        ins, parts = [], []
        for k, w in enumerate(wavs):
            ins += ["-i", w]
            parts.append(f"[{k}:a]" + ("apad=pad_dur=0.45" if k < len(wavs) - 1 else "anull") + f"[a{k}]")
        graph = ";".join(parts) + ";" + "".join(f"[a{k}]" for k in range(len(wavs))) + f"concat=n={len(wavs)}:v=0:a=1[o]"
        tools.ffmpeg(["-y", "-loglevel", "error"] + ins + ["-filter_complex", graph, "-map", "[o]", "-c:a", "pcm_s16le", j], p)
        doc["joined"] = str(j)
        doc["joined_mp3"] = str(j.with_suffix(".mp3"))
        doc["joined_mp3_lufs"] = _mp3(j, j.with_suffix(".mp3"), p)
    (p / "voice" / "voice.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def hear(slug, ids, model=None):
    p = layout.path(slug).resolve()   # docker sees the real path, never a symlink to it
    items = []
    for x in pick(slug, ids):
        w = p / "voice" / f"line-{x['id']}.wav"
        if not w.exists():
            raise FileNotFoundError(f"{slug}: {w.name} is not voiced yet (./dgo kolnoa voice {slug} {x['id']})")
        items.append({"wav": str(w), "text": x["text"]})
    job = {"items": items}
    if model:
        job["model"] = str(tools.MODELS / "whisper" / model)
    jf = p / "voice" / "hear-job.json"
    jf.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
    t0 = time.time()
    out, mem = tools.python_in_audio(HERE / "hear.py", [jf], p, "hear")
    doc = _last_json(out)
    if not doc.get("ok"):
        raise tools.Refused(f"{slug}: whisper did not run: {out[-400:]}")
    doc.update(slug=slug, memory=mem, took_s=round(time.time() - t0, 1))
    (p / "voice" / "hear.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def _score_spec(p):
    tf = p / "voice" / "timing.json"            # the film voice/timing.json names, when its score spec is there
    if tf.exists():
        own = p / "music" / f"{json.loads(tf.read_text(encoding='utf-8')).get('animatic', '')}.json"
        if own.exists() and own.stem:
            return own
    specs = sorted((p / "music").glob("animatic*.json"))
    if not specs:
        raise FileNotFoundError(f"{p.name}: no score spec music/animatic*.json (run the animatic first)")
    return specs[-1]


def music(slug, seconds=20.0):
    if not 5 <= seconds <= 240:
        raise ValueError(f"a cue is 5–240 s, not {seconds}")
    p = layout.path(slug).resolve()   # docker sees the real path, never a symlink to it
    spec = _score_spec(p)
    name = f"cue-{int(seconds)}s"
    t0 = time.time()
    out, mem = tools.python_in_audio(HERE / "midi.py", [spec, p / "music", seconds, name], p, "music")
    doc = _last_json(out)
    if not doc.get("ok"):
        raise tools.Refused(f"{slug}: FluidSynth did not render: {doc.get('error') or out[-300:]}")
    raw = Path(doc["raw"])
    wav = p / "music" / f"{name}.wav"
    m = loudness(raw, p)
    af = (f"atrim=0:{seconds},afade=t=out:st={seconds - 1.2}:d=1.2,loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={m['input_i']}:"
          f"measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
          f"offset={m['target_offset']}:linear=true,aresample=48000")
    tools.ffmpeg(["-y", "-loglevel", "error", "-i", raw, "-af", af, "-ar", 48000, "-c:a", "pcm_s24le", wav], p)
    mp3 = wav.with_suffix(".mp3")
    tools.ffmpeg(["-y", "-loglevel", "error", "-i", wav, "-c:a", "libmp3lame", "-b:a", "192k", mp3], p)
    raw.unlink(missing_ok=True)
    fin = loudness(wav, p)
    doc.update(slug=slug, spec=str(spec), wav=str(wav), mp3=str(mp3), seconds=seconds,
               loudness_lufs=float(fin.get("input_i", "nan")), true_peak_db=float(fin.get("input_tp", "nan")),
               memory=mem, took_s=round(time.time() - t0, 1))
    doc.pop("raw", None)
    return doc


def _srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _srt_rows(text, width=42):
    """a subtitle's text in at most two rows, broken at a space near the middle"""
    t = re.sub(r"\s+", " ", text).strip()
    if len(t) <= width:
        return t
    mid, best = len(t) / 2, None
    for i, ch in enumerate(t):
        if ch == " " and (best is None or abs(i - mid) < abs(best - mid)):
            best = i
    return t if best is None else t[:best] + "\n" + t[best + 1:]


def srt(placed, texts):
    """SubRip from the placed lines: each subtitle on screen from its line's start to its end (+0.4 s), Hebrew
    wrapped in RLE…PDF so a player keeps it right-to-left"""
    out = []
    for k, x in enumerate(placed, 1):
        end = x["until"] + 0.4
        if k < len(placed):
            end = min(end, placed[k]["t"] - 0.05)
        body = "\n".join("\u202b" + r + "\u202c" for r in _srt_rows(texts[x["id"]]).split("\n"))
        out.append(f"{k}\n{_srt_time(x['t'])} --> {_srt_time(end)}\n{body}\n")
    return "\n".join(out)


def line_seconds(p, line_id):
    """a voiced line's length: its own report (voice/line-<id>.json), else the last voice.json"""
    rep = p / "voice" / f"line-{line_id}.json"
    if rep.exists():
        return float(json.loads(rep.read_text(encoding="utf-8")).get("seconds", 0.0))
    vj = p / "voice" / "voice.json"
    if vj.exists():
        for x in json.loads(vj.read_text(encoding="utf-8")).get("lines", []):
            if x["id"] == line_id:
                return float(x["seconds"])
    return 0.0


def voiceover(slug, music_db=-3.0, duck_db=10.0):
    """the animatic with its voiced lines laid in at voice/timing.json; the video stream is copied untouched.

    timing.json = {"animatic": NAME, "dur": SECONDS, "lines": [{"id", "t"}],
                   "music": CUE (optional: music/<CUE>.wav, `kolnoa music`, is the bed instead of the animatic's own),
                   "sfx": true (with "music": the animatic's effects stem, music/stems/<NAME>-sfx.wav, under it too),
                   "music_db", "sfx_db" (optional levels), "out": OUT (optional, default <NAME>-voice)}
    -> master/<OUT>.mp4 and master/<OUT>.srt (the script's words at the voice's times)"""
    p = layout.path(slug).resolve()   # docker sees the real path, never a symlink to it
    tf = p / "voice" / "timing.json"
    if not tf.exists():
        raise FileNotFoundError(f"{slug}: voice/timing.json is missing ({{\"animatic\": NAME, \"dur\": SECONDS, \"lines\": [{{\"id\", \"t\"}}]}})")
    timing = json.loads(tf.read_text(encoding="utf-8"))
    name = timing["animatic"]
    out_name = timing.get("out") or f"{name}-voice"
    if not re.match(r"^[A-Za-z0-9-]+$", out_name):
        raise ValueError(f"{slug}: timing.json's out «{out_name}» must be latin letters, digits and «-»")
    music_db = float(timing.get("music_db", music_db))
    src = p / "master" / f"{name}.mp4"
    if not src.exists():
        raise FileNotFoundError(f"{slug}: master/{name}.mp4 is missing (./dgo kolnoa animatic {slug})")
    texts = {x["id"]: x["text"] for x in script_lines(slug)}
    ins, chains, labels, placed, end = ["-i", src], [], [], [], 0.0
    beds = []                                       # the inputs under the voice: the animatic's sound, or a cue (+ effects)
    if timing.get("music"):
        cue = p / "music" / f"{timing['music']}.wav"
        if not cue.exists():
            raise FileNotFoundError(f"{slug}: music/{cue.name} is missing (./dgo kolnoa music {slug} --seconds N)")
        ins += ["-i", cue]
        beds.append((len(ins) // 2 - 1, music_db))
        if timing.get("sfx"):
            fx = p / "music/stems" / f"{name}-sfx.wav"
            if not fx.exists():
                raise FileNotFoundError(f"{slug}: music/stems/{fx.name} is missing (./dgo kolnoa animatic {slug})")
            ins += ["-i", fx]
            beds.append((len(ins) // 2 - 1, float(timing.get("sfx_db", 0.0))))
    else:
        beds.append((0, music_db))
    first = len(ins) // 2
    for k, ln in enumerate(timing["lines"], first):
        w = p / "voice" / f"line-{ln['id']}.wav"
        if not w.exists():
            raise FileNotFoundError(f"{slug}: {w.name} is not voiced yet")
        if ln["id"] not in texts:
            raise ValueError(f"{slug}: timing.json names line {ln['id']}, which the script does not have")
        ins += ["-i", w]
        t = max(float(ln["t"]), end + 0.25 if end else 0.0)   # a line never starts over the one before it
        end = t + line_seconds(p, ln["id"])
        placed.append({"id": ln["id"], "t": round(t, 2), "until": round(end, 2)})
        ms = int(round(t * 1000))
        # each line: 48 kHz stereo, a gentle presence lift, placed at its time
        chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,highpass=f=80,"
                      f"equalizer=f=3000:t=q:w=1.2:g=2,adelay={ms}|{ms}[v{k}]")
        labels.append(f"[v{k}]")
    n = len(labels)
    dur = float(timing["dur"])
    bed = "".join(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,volume={db}dB,apad=whole_dur={dur}[b{i}];" for i, db in beds)
    if len(beds) > 1:
        bed += "".join(f"[b{i}]" for i, _ in beds) + f"amix=inputs={len(beds)}:normalize=0:duration=longest[mus];"
    else:
        bed += f"[b{beds[0][0]}]anull[mus];"
    graph = ";".join(chains) + ";" + "".join(labels) + f"amix=inputs={n}:normalize=0:duration=longest,apad=whole_dur={dur}[vox];" \
        + "[vox]asplit=2[vox1][key];" + bed \
        + f"[mus][key]sidechaincompress=threshold=0.02:ratio={duck_db}:attack=40:release=450:makeup=1[duck];" \
        + f"[duck][vox1]amix=inputs=2:normalize=0:duration=first,atrim=0:{dur}[mix]"
    pre = p / "music/stems" / f"{out_name}-premaster.wav"
    pre.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tools.ffmpeg(["-y", "-loglevel", "error"] + ins + ["-filter_complex", graph, "-map", "[mix]", "-ar", 48000,
                                                       "-c:a", "pcm_s24le", pre], p)
    m = loudness(pre, p)
    af = (f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
          f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000")
    out = p / "master" / f"{out_name}.mp4"
    tools.ffmpeg(["-y", "-loglevel", "error", "-i", src, "-i", pre, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                  "-af", af, "-c:a", "aac", "-b:a", "192k", "-ar", 48000, "-ac", 2, "-shortest", "-movflags", "+faststart", out], p)
    sub = p / "master" / f"{out_name}.srt"
    sub.write_text(srt(placed, texts), encoding="utf-8")
    fin = loudness(out, p)
    return {"slug": slug, "mp4": str(out), "srt": str(sub), "bytes": out.stat().st_size, "lines": placed,
            "bed": timing.get("music") or "the animatic's own", "loudness_lufs": float(fin.get("input_i", "nan")),
            "true_peak_db": float(fin.get("input_tp", "nan")), "took_s": round(time.time() - t0, 1)}
