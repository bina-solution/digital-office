# `kolnoa` — the sound room in detail

Moved here word for word from AGENT.md (DGO-1801, 2026-12-03): the compiler refuses a brief over 6000 bytes, and
these are read when the sound room is used, not in every agent session.

- **`all`** voices or hears every spoken line of the script. **voice/say.json** fixes how a mis-heard word is SAID
  without touching the script (hear still scores against the script): `{"lexicon": {word: pointed form},
  "lines": {id: {say, niqqud, seed, exaggeration, temperature, cfg_weight}}}`; a change re-voices only the lines it
  touches.
- **voiceover, the full mix:** timing.json may add `"music": "cue-200s"` (the `kolnoa music` cue is the bed instead of
  the animatic's synthesized one), `"sfx": true` (the animatic's effects stem under it), `music_db` / `sfx_db`, and
  `"out": NAME` (master/NAME.mp4). It always writes master/<out>.srt: the script's words at the voice's times.

- **Hebrew text:** the script's line → typography removed (`voice.speakable`) → phonikud-onnx niqqud, its extra phonetic
  marks and «|» removed (`voice.plain_niqqud`) → Chatterbox, language `he`. Phonikud is CC-BY-4.0: credit it, with a
  link to github.com/phonikud/phonikud, wherever the film's credits are.
- **Music:** `midi.py` writes the animatic's own harmony (synth.CH) as MIDI and FluidSynth plays it. ACE-Step 1.5 is NOT
  installed: its weights do not fit this machine's memory on CPU (DOWNLOADS.md).
- **OpenMontage** (AGPL-3.0): the copy in `data/kolnoa/vendor/` is read, never run; the studio runs upstream in its
  own image, at the same pinned commit (`montage/`, [MONTAGE.md](MONTAGE.md)).
- **Memory:** `KOLNOA_T3_DTYPE=bfloat16` builds Chatterbox's T3 in bfloat16 (≈ 1 GB less) for a machine short of it.
- **Not here yet:** melt timelines, hyperframes, the film CLI's verbs inside the service. The 3:20 film needs no
  further download.
- **Where the film CLI began:** msg 4435's research and msg 4504's v0.
