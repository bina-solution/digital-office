"""kolnoa/studio.py — the two steps that need no download: the storyboard sheet and the animatic.

    storyboard(slug)  boards/board.py  -> boards/storyboard.html -> boards/storyboard.jpg  (one full-page shot)
    animatic(slug)    shots/animatic.py -> shots/<name>.html -> 25 fps frames -> + the synthesized bed (-16 LUFS)
                      -> master/<name>.mp4 (H.264 1080p, AAC) and master/<name>-sheet.jpg (6 frames, for a phone)

A project's code is plain Python run here (standard library only): `from kolnoa import paper, timeline` and its own
pipeline/scenes.py. The browser, numpy and ffmpeg steps go through tools.py.
"""
import importlib.util
import json
import math
import os
import re
import shutil
import sys
import time
from html import escape
from pathlib import Path

from . import layout, paper, tools

HERE = Path(__file__).resolve().parent


def load(slug, rel):
    p = layout.path(slug)
    f = p / rel
    if not f.exists():
        raise FileNotFoundError(f"{slug}: {rel} is missing — write it first (see AGENT.md, «A project's code»)")
    for extra in (str(p / "pipeline"), str(HERE.parent)):
        if extra not in sys.path:
            sys.path.insert(0, extra)
    sys.modules.pop("scenes", None)
    spec = importlib.util.spec_from_file_location(f"kolnoa_{slug.replace('-', '_')}_{f.stem}", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── the storyboard sheet ──────────────────────────────────────────────────────────────────────────
BOARD_CSS = """
*{box-sizing:border-box;margin:0}
body{background:var(--bg);font-family:Heebo;color:var(--ink);direction:rtl;width:%(W)dpx;padding:56px 60px 64px}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:4px solid var(--x-navy);padding-bottom:20px;margin-bottom:34px}
h1{font-size:64px;font-weight:900;color:var(--x-navy);line-height:1}
h1 small{font-size:30px;font-weight:600;color:var(--x-teal-d);margin-inline-start:18px}
.meta{font-size:24px;color:var(--muted);text-align:left;line-height:1.5;direction:rtl}
.grid{display:grid;grid-template-columns:repeat(%(cols)d,1fr);gap:34px 30px}
.p{background:var(--surface);border-radius:18px;overflow:hidden;box-shadow:0 6px 24px color-mix(in srgb,var(--x-navy) 10%%,transparent)}
.p svg{display:block;width:100%%;aspect-ratio:16/9}
.cap{padding:14px 20px 18px}
.row{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
.n{font-size:30px;font-weight:900;color:var(--x-navy)}
.tc{font-size:22px;font-weight:700;color:var(--x-teal-d);direction:ltr;unicode-bidi:isolate}
.act{font-size:23px;line-height:1.35;margin-top:6px;min-height:62px}
.cam{font-size:19px;color:var(--muted);margin-top:6px}
.cam b{color:var(--x-amber-d);font-weight:700}
footer{margin-top:36px;font-size:21px;color:var(--muted);display:flex;justify-content:space-between}
"""


def board_page(b, cols=4, width=2560):
    css = paper.root_css() + "\n" + BOARD_CSS % {"W": width, "cols": cols}
    cells = ""
    for i, pnl in enumerate(b["panels"], 1):
        cells += (f'<div class="p">{pnl["svg"]}<div class="cap"><div class="row"><span class="n">{i:02d} · {escape(pnl.get("name", ""))}</span>'
                  f'<span class="tc">{escape(pnl["tc"])}</span></div><div class="act">{escape(pnl["action"])}</div>'
                  f'<div class="cam"><b>מצלמה:</b> {escape(pnl.get("camera", ""))}'
                  + (f' · <b>סאונד:</b> {escape(pnl["sound"])}' if pnl.get("sound") else "") + "</div></div></div>")
    return (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><style>{css}</style></head><body>'
            f'<header><h1>{escape(b["title"])}<small>{escape(b.get("subtitle", ""))}</small></h1>'
            f'<div class="meta">{"<br>".join(escape(x) for x in b.get("meta", []))}</div></header>'
            f'<div class="grid">{cells}</div><footer><span>{escape(b.get("footer", ""))}</span>'
            f'<span>«קולנוע» · סטוריבורד · {len(b["panels"])} פריימים</span></footer></body></html>')


def storyboard(slug):
    tools.admit()
    p = layout.path(slug)
    mod = load(slug, "boards/board.py")
    b = mod.board()
    n = len(b["panels"])
    if not 1 <= n <= 24:
        raise ValueError(f"{slug}: a storyboard has 1–24 panels, this one {n}")
    cols = b.get("cols", 4)
    html = p / "boards/storyboard.html"
    html.write_text(board_page(b, cols), encoding="utf-8")
    out = p / "boards/storyboard.jpg"
    t0 = time.time()
    res = tools.python_in_render(HERE / "record.py", ["still", html, out, 2560, 1440, "--full"], p / "boards", "storyboard")
    doc = _last_json(res)
    if not out.exists() or not doc.get("ok", False):
        raise tools.Refused(f"{slug}: the storyboard did not render: {doc.get('errors')}")
    return {"slug": slug, "panels": n, "html": str(html), "jpg": str(out), "bytes": out.stat().st_size,
            "seconds": round(time.time() - t0, 1)}


# ── the animatic ──────────────────────────────────────────────────────────────────────────────────
STAGE_CSS = """
*{margin:0;box-sizing:border-box}
html,body{width:1920px;height:1080px;overflow:hidden;background:var(--x-navy)}
body{font-family:Heebo;direction:rtl}
#stage{position:absolute;inset:0;overflow:hidden}
#stage>svg{position:absolute;inset:0;width:1920px;height:1080px}
.cap{position:absolute;left:0;right:0;bottom:92px;text-align:center;pointer-events:none}
.cap span{display:inline-block;background:color-mix(in srgb,var(--x-navy) 82%,transparent);color:var(--x-navy-ink);
  font-weight:800;font-size:58px;line-height:1.25;padding:14px 40px 18px;border-radius:22px}
.title{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}
.title b{font-size:132px;font-weight:900;color:var(--x-navy-ink);line-height:1.05}
.title i{font-style:normal;font-size:52px;font-weight:600;color:var(--x-amber);margin-top:20px}
.tc{position:absolute;top:44px;right:60px;font-size:40px;font-weight:800;color:var(--x-amber);direction:ltr;
  background:color-mix(in srgb,var(--x-navy) 70%,transparent);padding:6px 22px;border-radius:14px}
"""


def animatic_page(a):
    return (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><style>{paper.root_css()}\n{STAGE_CSS}\n'
            f'{a.get("css", "")}</style></head><body><div id="stage">{a["body"]}</div></body></html>')


def _last_json(out):
    for ln in reversed((out or "").strip().splitlines()):
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except ValueError:
                pass
    return {}


def loudness(path, work):
    err = tools.ffmpeg_stderr(["-i", path, "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], work)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", err, re.S)
    return json.loads(m.group(0)) if m else {}


def score_master(p, spec):
    """the film's sound from its score spec: the bed and the effects synthesized (score.py), then -16 LUFS / -1.5 dBTP
    in two passes -> music/stems/<name>-master.wav. The spec is kept as music/<name>.json."""
    name = spec["name"]
    spec_f = p / "music" / f"{name}.json"
    spec_f.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    tools.python_in_render(HERE / "score.py", [spec_f, p / "music"], p, "score", needs=("numpy", "scipy"))
    pre = p / "music/stems" / f"{name}-premaster.wav"
    m = loudness(pre, p)
    ln = "I=-16:TP=-1.5:LRA=11"
    # the synthesizer's wav names no channel layout: when loudnorm cannot stay linear (dynamic mode) the resampler's
    # link to the encoder has none to pick («Cannot select channel layout», dgo-1947-before-after, DGO-2629) — so the
    # layout is named on both sides of it (measured on the Dell: before alone still failed, both pass)
    af = (f"aformat=channel_layouts=stereo,"
          f"loudnorm={ln}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
          f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000,"
          f"aformat=channel_layouts=stereo")
    master_wav = p / "music/stems" / f"{name}-master.wav"
    tools.ffmpeg(["-y", "-loglevel", "error", "-i", pre, "-af", af, "-ar", 48000, "-c:a", "pcm_s24le", master_wav], p)
    return master_wav


SCORE_S_PER_GB = 80   # seconds of film one GB of the score's container holds (~11.5 MB/s, with room)


def memory_mb(spec):
    """docker's --memory as MB: «2g», «2048m», «4G» (a bare number is GB, as KOLNOA_MEMORY is written)"""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([gGmM]?)\s*", str(spec))
    if not m:
        return 2048
    v = float(m.group(1))
    return int(v if m.group(2).lower() == "m" else v * 1024)


def picture_seconds(path, work):
    """a video's length, read from ffmpeg's own header line (no decode: the stream is copied to nothing)"""
    err = tools.ffmpeg_stderr(["-i", path, "-map", "0:v:0", "-c", "copy", "-f", "null", "-"], work)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if not m:
        raise tools.Refused(f"{Path(path).name}: ffmpeg gave no duration")
    return round(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)), 2)


def master(slug, picture, name=None):
    """a finished picture (a studio render, a capture, any video) with the film's OWN sound: its score spec
    music/<name>.json (score.py's vocabulary; `name` and `dur` are set here from the picture) synthesized and mastered
    to -16 LUFS / -1.5 dBTP, the video stream copied untouched -> master/<name>.mp4 + master/<name>.json. When the
    studio's store is on this machine (KOLNOA_WORK_DIR/renders), the master is put beside its renders too, so the
    «קולנוע» screen plays it and the herd's other offices reach it through the link."""
    tools.admit()
    p = layout.path(slug).resolve()   # docker sees the real path, never a symlink to it
    src = Path(picture)
    if not src.is_file():
        raise FileNotFoundError(f"{slug}: the picture {picture} is not a file on this machine")
    name = name or f"{src.stem}-master"   # never the picture's own name: beside the studio's renders it would replace it
    if not re.match(r"^[A-Za-z0-9-]+$", name):
        raise ValueError(f"{slug}: a master's name «{name}» must be latin letters, digits and «-»")
    spec_f = p / "music" / f"{name}.json"
    if not spec_f.exists():
        raise FileNotFoundError(f"{slug}: music/{name}.json is missing — the film's score spec (kolnoa/score.py's "
                                "vocabulary: bpm, sections, phrases, notes, end, sfx at the picture's cuts)")
    t0 = time.time()
    pic = p / "shots" / f"{name}-picture{src.suffix or '.mp4'}"   # the containers see only the project
    if src.resolve() != pic.resolve():
        shutil.copyfile(src, pic)
    dur = picture_seconds(pic, p)
    # the synthesizer holds the whole film in memory: seven stereo float64 buses at 48 kHz, ~15 such arrays alive while
    # it mixes (synth.Song.mix) — ~11.5 MB a second of film (second reader). Measured: 155.6 s passed in 2 GB. So the
    # container's memory (KOLNOA_MEMORY) sets the longest film, 80 s a GB, and the machine must have it free now
    mem = memory_mb(tools.MEMORY)
    top = min(600, int(mem / 1024 * SCORE_S_PER_GB))
    if not 3 <= dur <= top:
        raise ValueError(f"{slug}: a master is 3–{top} s with KOLNOA_MEMORY={tools.MEMORY}, this picture {dur} — "
                         f"a longer film: KOLNOA_MEMORY={math.ceil(dur / SCORE_S_PER_GB)}g for this call (up to 600 s)")
    if not tools.have_module("numpy", "scipy"):   # the score runs in a container of that size
        have = tools.mem_available_mb()
        if have and have < mem + tools.AUDIO_MARGIN_MB:
            raise tools.Refused(f"{slug}: the score of {dur} s needs a {tools.MEMORY} container + "
                                f"{tools.AUDIO_MARGIN_MB} MB margin; {have} MB is available now — try again when "
                                "memory frees (the office's other apps come first)")
    own = json.loads(spec_f.read_text(encoding="utf-8"))
    if not isinstance(own, dict):
        raise ValueError(f"{slug}: music/{name}.json is a score spec — one JSON object, not {type(own).__name__}")
    spec = dict(own, name=name, dur=dur)
    master_wav = score_master(p, spec)
    mp4 = p / "master" / f"{name}.mp4"
    tools.ffmpeg(["-y", "-loglevel", "error", "-i", pic, "-i", master_wav, "-map", "0:v:0", "-map", "1:a:0",
                  "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", 48000, "-ac", 2, "-shortest",
                  "-movflags", "+faststart", mp4], p)
    final = loudness(mp4, p)
    doc = {"slug": slug, "name": name, "mp4": str(mp4), "bytes": mp4.stat().st_size, "seconds_long": dur,
           "picture": str(src), "loudness_lufs": float(final.get("input_i", "nan")),
           "true_peak_db": float(final.get("input_tp", "nan")), "took_s": round(time.time() - t0, 1)}
    title = json.loads((p / "project.json").read_text(encoding="utf-8")).get("title", "") \
        if (p / "project.json").exists() else ""
    rec = {"title": title or name, "ref": slug, "kind": "master", "render_s": doc["took_s"],
           "loudness_lufs": doc["loudness_lufs"], "true_peak_db": doc["true_peak_db"], "paid_calls": 0}
    (p / "master" / f"{name}.json").write_text(json.dumps(dict(doc, **rec), ensure_ascii=False, indent=1),
                                                encoding="utf-8")
    store = Path(os.environ.get("KOLNOA_WORK_DIR") or "") / "renders"
    if os.environ.get("KOLNOA_WORK_DIR") and store.is_dir():
        dst, side = store / f"{name}.mp4", store / f"{name}.json"
        try:
            was = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
        except ValueError:
            was = {}
        if dst.exists() and was.get("kind") != "master":
            # a render of the studio's own (its record says what made it): never replaced by a master
            doc["studio_error"] = f"{dst.name} is the studio's own render — give the master another --name"
            return doc
        try:   # the record first, then the video in by a rename: never a master beside a stale record
            side.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            tmp = store / f".{name}.mp4.part"
            shutil.copyfile(mp4, tmp)
            os.replace(tmp, dst)
            doc["studio"] = str(dst)
        except OSError as e:   # the master is made: a store that cannot take it (read-only, full) is said, not fatal
            doc["studio_error"] = f"{store}: {e.strerror or e}"
    return doc


def animatic(slug, keep_frames=False):
    tools.admit()
    p = layout.path(slug)
    mod = load(slug, "shots/animatic.py")
    a = mod.animatic()
    name, dur = a["name"], float(a["dur"])
    if not re.match(r"^[A-Za-z0-9-]+$", name):
        raise ValueError(f"{slug}: the animatic's name «{name}» must be latin letters, digits and «-»")
    if not 5 <= dur <= 240:
        raise ValueError(f"{slug}: an animatic is 5–240 s, this one {dur}")
    t0 = time.time()
    html = p / "shots" / f"{name}.html"
    html.write_text(animatic_page(a), encoding="utf-8")
    frames = p / "edit" / f"frames-{name}"
    if frames.exists():
        shutil.rmtree(frames)
    rec = _last_json(tools.python_in_render(HERE / "record.py", ["frames", html, frames, 1920, 1080, dur, 25], p, "frames"))
    if not rec.get("ok", False):
        raise tools.Refused(f"{slug}: the page threw while recording: {rec.get('errors')}")
    # the sound: the bed and the effects, synthesized, then -16 LUFS / -1.5 dBTP in two passes
    master_wav = score_master(p, dict(a["score"], name=name, dur=dur))
    mp4 = p / "master" / f"{name}.mp4"
    tools.ffmpeg(["-y", "-loglevel", "error", "-framerate", 25, "-i", frames / "f%05d.jpg", "-i", master_wav,
                  "-map", "0:v:0", "-map", "1:a:0", "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p",
                  "-c:v", "libx264", "-preset", "slow", "-crf", 19, "-pix_fmt", "yuv420p", "-color_range", "tv",
                  "-c:a", "aac", "-b:a", "192k", "-ar", 48000, "-ac", 2, "-shortest", "-movflags", "+faststart", mp4], p)
    final = loudness(mp4, p)
    sheet = contact_sheet(slug, a, html, p)
    if not keep_frames:
        shutil.rmtree(frames, ignore_errors=True)
    return {"slug": slug, "name": name, "mp4": str(mp4), "bytes": mp4.stat().st_size, "seconds_long": dur,
            "frames": rec.get("frames"), "loudness_lufs": float(final.get("input_i", "nan")),
            "true_peak_db": float(final.get("input_tp", "nan")), "sheet": str(sheet), "took_s": round(time.time() - t0, 1)}


SHEET_CSS = """
*{margin:0;box-sizing:border-box}
body{background:var(--x-navy);font-family:Heebo;direction:rtl;width:1440px;padding:40px 40px 34px;color:var(--x-navy-ink)}
h1{font-size:46px;font-weight:900}h1 small{font-size:26px;font-weight:600;color:var(--x-amber);margin-inline-start:14px}
.g{display:grid;grid-template-columns:repeat(2,1fr);gap:22px;margin-top:26px}
figure{background:var(--x-navy-2);border-radius:16px;overflow:hidden}
img{display:block;width:100%;aspect-ratio:16/9}
figcaption{padding:10px 16px 14px;font-size:24px;line-height:1.3}
figcaption b{color:var(--x-amber);direction:ltr;unicode-bidi:isolate;margin-inline-end:10px}
"""


def contact_sheet(slug, a, html, p):
    """six frames of the animatic on one tall page, for a phone"""
    times = a.get("sheet") or [(round(float(a["dur"]) * (k + .5) / 6, 2), "") for k in range(6)]
    if len(times) != 6:
        raise ValueError(f"{slug}: the contact sheet has exactly 6 frames, the animatic names {len(times)}")
    shots = p / "edit" / f"sheet-{a['name']}"
    shutil.rmtree(shots, ignore_errors=True)
    tools.python_in_render(HERE / "record.py", ["shots", html, shots, 1920, 1080, ",".join(f"{t[0]:.2f}" for t in times)], p, "sheet")
    figs = ""
    for t, label in times:
        img = shots / f"s{int(round(round(t, 2) * 1000)):06d}.jpg"
        figs += f'<figure><img src="{img.as_uri()}"><figcaption><b>{int(t) // 60}:{int(t) % 60:02d}</b> · {escape(label)}</figcaption></figure>'
    page = shots / "sheet.html"
    page.write_text(f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><style>{paper.root_css()}\n{SHEET_CSS}'
                    f'</style></head><body><h1>{escape(a.get("title", a["name"]))}<small>{escape(a["name"])} · {float(a["dur"]):.0f} שניות</small></h1>'
                    f'<div class="g">{figs}</div></body></html>', encoding="utf-8")
    out = p / "master" / f"{a['name']}-sheet.jpg"
    tools.python_in_render(HERE / "record.py", ["still", page, out, 1440, 1600, "--full"], p, "sheet")
    shutil.rmtree(shots, ignore_errors=True)
    return out
