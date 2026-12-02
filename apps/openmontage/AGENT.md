# Operating «סטודיו וידאו» (the `openmontage` app)

The office makes its videos here: OpenMontage (github.com/OpenMontageInc/OpenMontage, AGPL-3.0), taken whole at
one pinned commit, plus a small screen of the office's own. It runs on the Dell (the herd's heavy work). Asked for a
video («סרטון», «קליפ», «רילס», «הדגמה») → make it here, not with ad-hoc ffmpeg elsewhere.

**Install:** the app store tile, `./dgo apps enable openmontage`, or asking Azaria. The first enable builds a
~4 GB image: check the disk first (`df -h /`; a build stops at 95%).

## Free path, and the owner's switches

Everything works with no key: Remotion (titles, charts, captions, transitions, video and image cuts), ffmpeg,
Playwright screen capture, Piper (English narration only). Every paid engine (fal.ai, ElevenLabs, Google, OpenAI,
Kling, MiniMax, Runway, HeyGen, Replicate, Suno, stock libraries) is OFF (DGO-1407). Never put a key in a file or a
command. Need one? Ask the owner, naming the engine, what it adds and what it costs. `./dgo openmontage status`
shows each one and its state.

## Make a video

Paths below are the studio's own. `/work` is `data/openmontage/work`, or `OPENMONTAGE_WORK_DIR` on the Dell:
`/mnt/dgo-data/dgo/openmontage/work`.

1. **A project folder:** `/work/projects/<id>/`, one per request (`<id>` = its item, e.g. `dgo-2593`).
2. **Footage.** For a real UI, record it:
   `./dgo openmontage capture /work/projects/<id>/capture.json <name>` → `/work/captures/<name>.mp4`.
   The script's format is at the top of `capture.mjs`. The phone recipe (`examples/dgo-2593/`: capture, the two
   cards, the stitch — the README clip, copy the folder into `/work/projects/` and change it):
   - 540×960 at `scale` 2, `"device": "Pixel 7"` (its user agent: the Pixel demo draws a desktop frame without
     it), `"slow": 5` (the page's own clock runs 5× slower, so the frames come smooth), `"touches": true`.
   - The steps: `swipe`, `clickAt`, and `shot`/`log` to look before you film.
   - The product on a phone, with no sign-in and simulated data: `https://digital-office.co.il/demo/pixel.html`.
   - The live console needs a sign-in: a one-time link in a file, named in `signin_file`. A link minted on the HP
     opens the HP's own auth host only, not the public console's door.
   - The mic and camera are fake.
3. **Cards:** a props file for upstream's `Explainer` (`cuts`: `hero_title`, `text_card`, `callout`, the charts;
   the list is `remotion-composer/SCENE_TYPES.md`).
   - Render it at the size the film will be shown at, halved (`--size 540x960` for a phone film): its components
     are sized for 1920×1080.
4. **Render** a card: `./dgo openmontage render /work/projects/<id>/props.json <name> [--size WxH] [--gif 360]`.
5. **Join** cards and footage: `./dgo openmontage stitch /work/projects/<id>/stitch.json <name>`. The spec is in
   `om.py`'s `stitch()`. It trims, scales to `size`, fades, draws label pills and makes a GIF.
   - Footage goes through `stitch`, not an `Explainer` video cut: that cut lays a vignette over every clip, which
     greys a light UI.
   - Each render writes `/work/renders/<name>.mp4` plus `<name>.json`: render seconds and ffprobe measures. Quote
     those, never a guess. A `"dgo": {"title", "ref"}` block in the props or spec goes into that record.
6. **Look before you send.** A contact sheet, then read it:
   `./dgo openmontage run -- ffmpeg -i /work/renders/<name>.mp4 -vf fps=1.5,scale=200:-1,tile=8x2 -frames:v 1 /work/projects/<id>/sheet.png`
7. **The studio's screen** (`/a/openmontage/renders`) plays every render on a phone. `renders` lists them.

Upstream's own method (its pipelines, directors and review loops) is `AGENT_GUIDE.md` in `/opt/openmontage`: read
it for a longer production (`./dgo openmontage pipelines`, then `run -- python3 …` for its tools). Its paid tools
stay unavailable: no key is in the container.

## Traps

- A render that exits 0 with no `<name>.json` did not finish. Check that the file exists and read its measures.
- Never film business data: client names, amounts, messages. Film the app tiles, or an empty list.
- `hero_title` springs its text in letter by letter, left to right, and wraps anywhere: it breaks Hebrew and a
  long word (an address). Keep its text to short words; put a Hebrew line or an address in the subtitle, a
  `text_card` or a `callout`. Check a frame before sending.
- One render at a time (`REMOTION_CONCURRENCY` 2, 6 GB cap). The Dell runs the herd's other heavy work too.
