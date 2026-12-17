"""cli — «קולנוע» at the office's shell: ./dgo kolnoa <verb>. Every verb answers one JSON document with --json:
{"ok": true, "op": <verb>, "data": …} or {"ok": false, "op": <verb>, "error": <why>}.

    status [--json]                       the projects root, the tools this machine has, the load and the disk
    projects [--json]                     every project and what it has (bible, script, storyboard, masters)
    project new <slug> [--title T] [--idea TEXT] [--json]
                                          a new film folder: brief, bible, script, boards, voice, music, sfx,
                                          shots, edit, master, pipeline
    project show <slug> [--json]          one project
    storyboard <slug> [--json]            boards/board.py -> boards/storyboard.jpg (vector, rendered by the browser)
    animatic <slug> [--keep-frames] [--json]
                                          shots/animatic.py -> master/<name>.mp4 (1080p, 25 fps, synthesized bed at
                                          -16 LUFS) and master/<name>-sheet.jpg (6 frames)
    master <slug> <picture> [--name N] [--json]
                                          any finished picture (a studio render: /work/… is the studio's store) with
                                          the film's own score, music/<N>.json -> master/<N>.mp4 (video copied
                                          untouched, -16 LUFS / -1.5 dBTP); beside the studio's renders too, where
                                          its store is on this machine
    voice <slug> <line-id> [<line-id>…] [--join NAME] [--json]
                                          the script's spoken lines (script/script.md, «4b» = a row's 2nd line) in
                                          Hebrew: phonikud niqqud -> Chatterbox Multilingual, its BUILT-IN voice (never
                                          a clone) -> voice/line-<id>.wav; --join also writes voice/NAME.wav + .mp3;
                                          «all» = every spoken line; voice/say.json fixes how a word is SAID
                                          ({"lexicon": {word: pointed}, "lines": {id: {say|niqqud|seed…}}})
    hear <slug> <line-id> [<line-id>…] [--model FILE] [--json]
                                          whisper.cpp (large-v3-turbo) listens to the voiced lines; the word error
                                          against the script -> voice/hear.json
    music <slug> [--seconds 20] [--json]  a cue from the animatic's score: MIDI -> FluidSynth (FluidR3_GM)
                                          -> music/cue-<n>s.{mid,wav,mp3} at -16 LUFS
    voiceover <slug> [--json]             master/<animatic>.mp4 + the voiced lines at voice/timing.json
                                          -> master/<animatic>-voice.mp4 + .srt (music ducked, -16 LUFS); timing.json
                                          may name a `music` cue as the bed (+ `sfx`: the animatic's effects stem)
                                          and an `out` name

The projects live under KOLNOA_HOME (default /data/kolnoa/projects). Nothing here downloads anything: a step whose
tool is not on this machine is refused with the tool's name. The sound steps (voice, hear, music) run in the
kolnoa-audio image, offline, and are refused while the machine lacks the memory they need (tools.AUDIO_MB).
Exit status: 0 done, 1 refused or failed (the line says why), 2 usage.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kolnoa import layout, tools  # noqa: E402

VERBS = ("status", "projects", "project", "storyboard", "animatic", "master", "voice", "hear", "music", "voiceover")


def usage(msg):
    print(f"kolnoa: {msg}", file=sys.stderr)
    return 2


def take(args, name, has_value=True):
    if name not in args:
        return None if has_value else False
    i = args.index(name)
    if not has_value:
        del args[i]
        return True
    if i + 1 >= len(args):
        raise SystemExit(usage(f"{name} needs a value"))
    v = args[i + 1]
    del args[i:i + 2]
    return v


def answer(op, as_json, fn, human):
    try:
        data = fn()
        doc = {"ok": True, "op": op, "data": data}
    except (ValueError, OSError, tools.Refused) as e:   # OSError: FileExistsError, FileNotFoundError, a disk that refuses
        doc = {"ok": False, "op": op, "error": str(e)}
    if as_json:
        print(json.dumps(doc, ensure_ascii=False))
    elif doc["ok"]:
        human(doc["data"])
    else:
        print(f"kolnoa: {doc['error']}", file=sys.stderr)
    return 0 if doc["ok"] else 1


def status():
    return {"home": str(layout.home()), "projects": len(layout.projects()), "capacity": tools.capacity(),
            "tools": {"browser_here": tools.have_module("playwright"), "numpy_here": tools.have_module("numpy", "scipy"),
                      "render_image": tools.RENDER_IMAGE, "render_image_present": tools.have_image(tools.RENDER_IMAGE),
                      "ffmpeg_image": tools.FFMPEG_IMAGE, "ffmpeg_image_present": tools.have_image(tools.FFMPEG_IMAGE),
            "audio_image": tools.AUDIO_IMAGE, "audio_image_present": tools.have_image(tools.AUDIO_IMAGE),
            "render2_image": tools.RENDER2_IMAGE, "render2_image_present": tools.have_image(tools.RENDER2_IMAGE),
            "models": str(tools.MODELS), "memory_available_mb": tools.mem_available_mb(), "audio_caps_mb": tools.AUDIO_MB},
            "engines": {"hyperframes": "kolnoa-render image (HyperFrames 0.10.4, Debian chromium)",
                        "chatterbox": "kolnoa-audio image (Chatterbox Multilingual 0.1.7 + phonikud niqqud, built-in voice)",
                        "fluidsynth": "kolnoa-audio image (FluidR3_GM)", "whisper": "kolnoa-audio image (whisper.cpp large-v3-turbo)",
                        "html-vector": "ready (this app's own renderer)", "blender": "the blender app (render.v1)"}}


def line(p):
    h = p["has"]
    marks = " ".join(k for k in ("bible", "script", "storyboard") if h.get(k))
    return f"{p['slug']:<22} {p['title']}  [{marks}]  {', '.join(p['master']) or '—'}"


def main(argv):
    args = list(argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    verb, args = args[0], args[1:]
    as_json = take(args, "--json", has_value=False)
    if verb not in VERBS:
        return usage(f"unknown verb {verb!r} (./dgo kolnoa --help)")

    if verb == "status":
        if args:
            return usage("status takes no arguments")
        return answer(verb, as_json, status, lambda d: print(
            f"projects {d['projects']} under {d['home']} · load {d['capacity']['load']} · disk {d['capacity']['disk_pct']}%\n"
            + "\n".join(f"  {k}: {v}" for k, v in d["engines"].items())))

    if verb == "projects":
        if args:
            return usage("projects takes no arguments")
        return answer(verb, as_json, layout.projects, lambda d: [print(line(p)) for p in d] or (not d and print("no projects yet")))

    if verb == "project":
        title, idea = take(args, "--title"), take(args, "--idea")
        if len(args) != 2 or args[0] not in ("new", "show"):
            return usage("project new <slug> [--title T] [--idea TEXT] | project show <slug>")
        if args[0] == "new":
            return answer("project.new", as_json, lambda: layout.new(args[1], title, idea),
                          lambda d: print(f"made {d['slug']} at {d['path']}"))
        return answer("project.show", as_json, lambda: layout.describe(args[1]), lambda d: print(line(d)))

    if verb == "storyboard":
        if len(args) != 1:
            return usage("storyboard <slug>")
        from kolnoa import studio
        return answer(verb, as_json, lambda: studio.storyboard(args[0]),
                      lambda d: print(f"{d['panels']} panels -> {d['jpg']} ({d['seconds']}s)"))

    if verb == "animatic":
        keep = take(args, "--keep-frames", has_value=False)
        if len(args) != 1:
            return usage("animatic <slug> [--keep-frames]")
        from kolnoa import studio
        return answer(verb, as_json, lambda: studio.animatic(args[0], keep_frames=keep),
                      lambda d: print(f"{d['mp4']}  {d['seconds_long']}s  {d['loudness_lufs']} LUFS  sheet {d['sheet']}  ({d['took_s']}s)"))

    if verb == "master":
        name = take(args, "--name")
        if len(args) != 2:
            return usage("master <slug> <picture> [--name N]")
        pic, work = args[1], os.environ.get("KOLNOA_WORK_DIR")
        if work and (pic == "/work" or pic.startswith("/work/")) and not Path(pic).exists():
            pic = str(Path(work) / pic[len("/work/"):])      # the studio's own path for its store, as its verbs speak
            if not Path(pic).exists():
                def elsewhere():
                    raise FileNotFoundError(f"{args[1]} is not in this office's studio store ({work}) — the studio "
                                            "may run on another office: ./dgo kolnoa status says where")
                return answer(verb, as_json, elsewhere, print)
        from kolnoa import studio
        return answer(verb, as_json, lambda: studio.master(args[0], pic, name),
                      lambda d: print(f"{d['mp4']}  {d['seconds_long']}s  {d['loudness_lufs']} LUFS  ({d['took_s']}s)"))

    if verb in ("voice", "hear"):
        join, model = take(args, "--join"), take(args, "--model")
        if len(args) < 2:
            return usage(f"{verb} <slug> <line-id> [<line-id>…]")
        from kolnoa import sound
        if verb == "voice":
            if model:
                return usage("voice takes no --model")
            return answer(verb, as_json, lambda: sound.voice(args[0], args[1:], join),
                          lambda d: [print(f"{x['id']}  {x['seconds']}s  {x['wav']}") for x in d["lines"]])
        if join:
            return usage("hear takes no --join")
        return answer(verb, as_json, lambda: sound.hear(args[0], args[1:], model),
                      lambda d: [print(f"{x['wer_pct']}%  {x['heard']}") for x in d["items"]] and None or print(f"word error {d['wer_pct']}%"))

    if verb == "music":
        secs = take(args, "--seconds")
        if len(args) != 1:
            return usage("music <slug> [--seconds 20]")
        try:
            secs = float(secs or 20)
        except ValueError:
            return usage("--seconds is a number")
        from kolnoa import sound
        return answer(verb, as_json, lambda: sound.music(args[0], secs),
                      lambda d: print(f"{d['wav']}  {d['seconds']}s  {d['loudness_lufs']} LUFS"))

    if verb == "voiceover":
        if len(args) != 1:
            return usage("voiceover <slug>")
        from kolnoa import sound
        return answer(verb, as_json, lambda: sound.voiceover(args[0]),
                      lambda d: print(f"{d['mp4']}  {d['loudness_lufs']} LUFS"))
    return 2


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    sys.exit(main(sys.argv[1:]))
