# Operating `music` — «מוזיקה», the DGO's music (DGO-3696)

An instrumental piece from a description, for a reel or a film. The engine is ACE-Step 1.5 (turbo, Q4) through
acestep.cpp, on the processor: no graphics card. Code and models are in the image, pinned and checked.

```bash
./dgo music make "warm upbeat, clean guitar, soft drums, optimistic" --seconds 20 --bpm 104 --out reel.wav   # waits
./dgo music make "…"          # joins the line, prints mu_…      ./dgo music audio mu_… --out reel.wav
./dgo music jobs|health|cancel <id>|flow
```

From a program on the network: `POST http://music:8080/make` `{caption, seconds?, bpm?, seed?}` → 202 and the job;
`GET /jobs/<id>` until `done`; `GET /jobs/<id>/audio` is the WAV. The same seed and words make the same piece.

- **Write the description in English**, instruments and mood: that is what the model was trained on. No singing here: the
  request always says `[Instrumental]`. A model goes to the engine by its whole file name, WITH `.gguf` (its ARCHITECTURE.md says both; its code compares the file name).
- One piece at a time; eight wait; `429` means the line is full. A piece past `MUSIC_JOB_SECONDS` (an hour) is stopped.
- The last forty finished pieces stay in `data/music`, also after an update: keep the file you want.
- **License:** MIT, engine and model; the model's page allows commercial use of what it makes. For a published film, a
  description never asks for a named artist's or song's sound.

**What it costs:** the first piece made from end to end (the HP, 2026-12-29, 20 s asked, a machine at load 55-167) took
10,785 s: the eight steps 2,972 s, most of the rest the sound, in three tiles. It was about 35 minutes of ONE processor
core, so a quiet machine makes it in about that or less; memory peaked at 1.9 GB. On the Dell (two processors, load 40)
the eight steps took 699 s. The screen's estimate is the last finished piece's own time.

**How long it really is:** the model may end a piece before the length it was asked for (that one played 13.3 of its 20
seconds). The silent end is cut off, and the job says the real `length` beside the `seconds` that were asked.

**The screen** (`static/`): a few presses in Hebrew become the English description.

**Not here yet:** singing, and reels asking for their own music.
