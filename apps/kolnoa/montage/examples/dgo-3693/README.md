# dgo-3693 — «שבעה יישומים, לשכה אחת»: a 9:16 short about the office, in HyperFrames

The owner sent a short that walks through seven tools and asked for one «in that style» about the digital office
(msg 5984, DGO-3693). This folder is how it was made, so the next one is a change of words and screens.

**The style**: a strip of seven slots at the top that fill one by one · a phone card in the middle with the app's
real screen · one caption line under it, each word when it is said, the app's name in an italic serif · a light grid
whose ground changes with the slot · a close on the office's green: the number of tiles, the mark, one call.

## What is here

| file | what it does | where it ran |
|---|---|---|
| `lines.json` | the nine lines of the narration (a hook, seven apps, a close) | — |
| `shots.py` | the real screens at 390×844 @2× from the owner's console, signed in by a one-time link on stdin | the HP's proof browser image, `--memory 900m --cpus 1` |
| `voice.py` | BlueTTS «noa», one render per line → `line-<i>.wav`; the bed (numpy) with a rise and a bell on every cut | vps1, `python:3.12-slim` over `/root/.content-aeo/voice` |
| `assemble.py` | the lines on one track with the film's pacing (0.9 s between, 2.4 s tail) → `narration.wav`, `timing.json`, `bed.wav` | vps1, seconds |
| `build_film.py` | `timing.json` + the speech engine's word times → `film.js`: phrases, word starts, the highlighted words | anywhere |
| `prep_shots.sh` | blurs regions INTO a still (client names, messages) — kolnoa never films business data | the studio (ffmpeg) |
| `index.html` | the composition: 1080×1920, one paused GSAP timeline read from `film.js`; every colour a token of `theme-tokens.css` | the studio |
| `studio.sh` | `shots · setup · check · snap · render · mix · sheet · clean` inside the studio | the Dell, `kolnoa-portable` |

## The film's folder in the studio (`/work/projects/<slug>/`)

```
prep_shots.sh  studio.sh
raw/<name>.png                      the stills as shot
audio/narration.flac  audio/bed.flac
project/index.html  film.js  theme-tokens.css (a copy of platform-base/bina-ui/theme-tokens.css)
project/fonts/Heebo.ttf (apps/apitools/src/doc_gen/fonts/)   FrankRuehlCLM-BoldOblique.ttf (setup copies the studio's)
project/shots/<name>.png            written by `studio.sh shots`
out/                                picture.mp4, mix.wav, reel.mp4, sheet.png
```

## The order

1. `shots.py` → the stills; **look at every one** and list what must be blurred in `studio.sh shots`.
2. `voice.py` on the voice engine, then `assemble.py <gap> <tail>`; the narration to the speech engine
   (`POST /transcribe?words=true`, the office's Hebrew model) → `asr.json`.
3. `build_film.py timing.json asr.json > project/film.js`. A line whose heard word count is not the script's is named
   on stderr and spread by letters — read stderr.
4. In the studio: `studio.sh shots`, `setup`, `check` (lint + validate: 0 errors), `snap <seconds…>` and **look at the
   sheet**, `render high 2`, `mix`, `sheet`, then `clean`.

## What was measured (2026-12-18)

- 39.08 s, nine lines, 71 words; the speech engine returned 71 word times in 59 s.
- `check`: 0 errors; one warning that is the palette file's own (`@font-face 'segoe ui'` names an installed font the
  film never uses); every text passes WCAG AA.
- The numbers on screen are read, not written: 50 tiles is the length of `tiles.json` from the public console that
  day, and the slots are seven tiles of that list.
- Sound: the bed 15 LU under the voice, ducked by it, two passes to −14 LUFS; `mix` prints the `ebur128` summary:
  «I: -14.0 LUFS», «LRA: 3.1 LU», «Peak: -1.3 dBFS» (voice −17.2 LUFS and bed −19.9 LUFS going in).
- The render: 1,173 frames, 2 workers, 28 minutes (16:17 → 16:45Z) on the Dell with other work running; the reel is
  h264 1080×1920 at 30 fps + AAC 48 kHz, 39.1 s, 20.2 MB.

## Known limits

- HyperFrames is not in kolnoa's image: `setup` installs it into the film's own folder and points it at the studio's
  headless Chrome; `clean` removes it. DGO-3704 owns making this a verb.
- The studio has no `ps`: a render in `docker exec -d` is followed by its log (`out/render.log`, `@hf-progress`).
- On the Dell under load the render ran at about 0.7 frames a second: 28 minutes for this film.
- A phone's notification is not the film's business, but its send is: in Shabbat it goes `--silent` (DGO-3707).
