# Operating `kolnoa` («קולנוע»)

The office's film studio. Asked for a video («סרטון», «קליפ», «רילס», «הדגמה») → make it here, not with ad-hoc
ffmpeg. Two halves; `./dgo kolnoa status` shows both:

- **The studio**, the service, on the Dell (the herd's heavy work): OpenMontage (AGPL-3.0, one pinned commit) and the
  office's screen (every render, on a phone). `./dgo kolnoa capture|render|stitch <spec> <name>`, `renders`,
  `pipelines`, `run -- <cmd>`; one render at a time. Every paid engine is OFF (DGO-1407): never a key in a file;
  ask the owner for one. How to make a video, and its traps: [MONTAGE.md](MONTAGE.md).
- **The film CLI**: one folder per film; every step a command that answers JSON; nothing downloaded or sent to a
  cloud. It runs on the host with python3 (standard library), its heavy steps in local images (the sound steps: below):

| step | tool | image (.env; defaults in kolnoa/tools.py) |
|---|---|---|
| storyboard sheet, animatic frames, contact sheet | Playwright + Chromium | `KOLNOA_RENDER_IMAGE` |
| music bed and sound effects | numpy/scipy, `kolnoa/synth.py` (the office's own synthesizer) | the same image |
| encode, loudness (-16 LUFS / -1.5 dBTP, two passes) | ffmpeg (libx264, AAC) | `KOLNOA_FFMPEG_IMAGE` |

Each container: `--cpus 2 --memory 2g`, sees only `apps/kolnoa/kolnoa`, the brand's font folder and the
project. A missing image is a refusal, never a pull.
Its floor in Sky City (the newest film on the big screen, three sets, the library) and the studio things it gives there
are `montage/floor.py`: a film appears by itself when its record says `kind: master`; one film's page is `/film/<name>`.
A render is refused when the load is ≥ `KOLNOA_MAX_LOAD` (8) or the disk ≥ `KOLNOA_MAX_DISK` (95 %).

## The vocabulary

- **Project** `projects/<slug>/` under `KOLNOA_HOME`: `project.json`, `brief.md`, `bible/`, `script/`, `boards/`,
  `voice/` (`cast.yaml`: every voice and the consent behind a cloned one), `music/`, `sfx/`, `shots/`, `edit/`
  (working frames, removed after an encode), `master/`, `pipeline/` (the film's own drawings, `scenes.py`).
- **A project's code** is plain Python: `from kolnoa import paper, timeline` and `import scenes`.
  - `boards/board.py` defines `board()` → `{title, subtitle, meta, footer, cols, panels: [{name, tc, svg, action, camera, sound}]}`.
  - `shots/animatic.py` defines `animatic()` → `{name, title, dur, body, css, score, sheet: [(t, label)] × 6}`;
    `body` is the stage (1920x1080 SVG + caption divs), `css` the timeline's keyframes, `score` the spec of
    `kolnoa/score.py` (bpm, sections of chords from `synth.CH`, phrases, notes, end cadence, timed effects).
- **paper.py**: the 2.5D cut-paper look — layered cut-outs with growing drop shadows (`layer(…, depth)`), paper grain,
  a vignette, the people, props and interiors. Colours are ROLES (`C["teal"]`, `shade()`, `tint()`), never a hex
  (the test fails on one): by default the office's palette; a brand of its own is `KOLNOA_BRAND_CSS` + `KOLNOA_BRAND_FONT`
  in `.env`. A client's screens and logo are its film's drawings (`pipeline/scenes.py`). Faces: dots, a line.
- **timeline.py**: one CSS timeline in absolute seconds (`K()`, `window()`, `pop()`, `rise()`, `move()`, `wobble()`);
  `record.py` takes each 1/25 s with every animation paused, so timing never depends on the machine.
  Anything that moves is an INNER group (`paper.anim`): the outer one places it, the inner one moves.

## Commands (`--json` on every one; exit 0 done, 1 refused or failed, 2 usage)

```
./dgo kolnoa status | projects | project show <slug>
./dgo kolnoa project new <slug> [--title T] [--idea TEXT]
./dgo kolnoa storyboard <slug>          boards/storyboard.jpg (one full-page shot, 2560 wide)
./dgo kolnoa animatic <slug>            master/<name>.mp4 (1080p 25 fps, AAC, -16 LUFS) + its 6-frame sheet
./dgo kolnoa master <slug> /work/renders/<pic>.mp4 --name N   + the score music/<N>.json → master/<N>.mp4, -16 LUFS
python3 apps/kolnoa/test_kolnoa.py       the tests
```

## The sound room and the editing room (msg 4507: the approved downloads, apps/kolnoa/DOWNLOADS.md)

Two images (images/compose.build.yml, never an `up`), run ON DEMAND by the CLI, `--network none`, 2 CPUs:

| image | what | memory |
|---|---|---|
| `digital-office-kolnoa-audio` (images/audio) | Chatterbox Multilingual 0.1.7 on CPU torch 2.6, phonikud niqqud, FluidSynth + FluidR3_GM (MIT), ffmpeg; no transcriber (`hear` asks «שמע») | per step, `tools.AUDIO_MB`: voice 5120, music 1024 MB |
| `digital-office-kolnoa-render` (images/render) | Node 22, HyperFrames 0.10.4 (Debian chromium, offline), ffmpeg, melt | 2 GB |

The weights are in `data/kolnoa/models` (read-only mount, `KOLNOA_MODELS_DIR`). An audio step is **refused, not
squeezed**, while `MemAvailable` is below its cap + 512 MB: the office's other apps come first.

```
./dgo kolnoa voice <slug> 1 2 --join sample-narrator-1-2   voice/line-1.wav, line-2.wav, sample-narrator-1-2.{wav,mp3}
./dgo kolnoa hear <slug> 1 2                               voice/hear.json: what «שמע» heard vs the script, word error %
./dgo kolnoa music <slug> [--seconds 20]                   music/cue-20s.{mid,wav,mp3}, -16 LUFS
./dgo kolnoa voiceover <slug>                              master/<animatic>-voice.mp4 (voice/timing.json places the lines)
```

- **Voices:** Chatterbox's BUILT-IN voice only; no audio prompt, no cloning. A cloned voice needs the person's written
  consent in `voice/cast.yaml` first (x4435 §2.5).
- **`all`, the full mix, niqqud** (credit Phonikud, CC-BY-4.0), **music**: [STUDIO.md](STUDIO.md).

## Traps

- Ids are page-global: each scene its own `k`, each clip path its own `cid`.
- A CSS transform replaces a group's `transform` attribute: move the inner group.
- `filter: blur()` and full-frame filters are slow (≈1.5 fps at 1080p); keep them to stills.
- Hebrew in SVG: `paper.text()` sets `direction="rtl"`; captions are HTML.
