# Operating `voice` — «קול», the DGO's voice (DGO-3809)

Everything in the DGO that SPEAKS goes through here, as everything that hears goes through `hear`: an answer read aloud,
a narration, a reel's voice. Never start a speech engine of your own and never call an outside one directly (the owner,
msg 6179, DGO-3807). The engine is BlueTTS 2.5 (MIT) with the Hebrew phonemizer RenikudPlus (Apache-2.0), on the CPU;
Hebrew and English. Code, models and voices are in the image, pinned and checked: a start downloads nothing.

```bash
./dgo voice say "בוקר טוב, יש לך שתי פגישות היום." --out morning.wav     # [--voice noa] [--json]
echo "$ANSWER" | ./dgo voice say - --out - | ffplay -nodisp -autoexit -   # plays from the first sentence
./dgo voice warm|voices|jobs|health|cancel <id>|flow
```

From a program on the network — `POST http://voice:8080/say`, JSON `{text, voice?, language?, first_steps?, steps?,
continues?, speed?, format?, id?}`; the audio is sent sentence by sentence, as it is made:
- `format: "wav"` (default) one WAV with no known length; `"pcm"` the bare samples (44.1 kHz, 16-bit, mono);
  `"events"` one JSON object a line, `start`, then `audio` (a whole small WAV in base64, and the words it says), then
  `end` or `error` — for a player that queues pieces and marks the text.
- **To talk in real time:** `POST /warm` when the conversation opens, and send each sentence of an answer as it is
  written rather than waiting for all of it, `continues: true` on every one after the first. To interrupt, close the connection (or `POST /cancel?id=`,
  the id is the
  header `X-Voice-Job`, or your own `id`, `sp_` and twelve hex digits): what was not said yet is not made.
- Send the answer as written. Markdown, code and addresses are not read out; numbers, dates, times and «₪» become words;
  English words are read as English, and capitals of up to five letters are spelled (`voice/text.py`).
- A refusal is a plain 4xx with what is allowed; `429` means four answers speak already — wait and ask again. A failure
  in the middle breaks the stream, so a cut answer never looks whole.

**The voices** are the four BlueTTS publishes: `daniel` (default), `adam`, `noa`, `lily`. There is no way to add one. A
voice made from a person's recording needs that person's written consent first, and an item of its own.

**What it costs** (2026-12-27, two threads, 1.5 cores):
| | 5 steps | 2 steps |
|---|---|---|
| vps1, a short sentence, inside the container | 0.6–0.7 s | 0.4–0.6 s |
| vps1, first sound of a 13 s answer, inside the container | 0.6 s | 0.5–0.7 s |
| the HP at load 14, a short sentence | 1.1–1.2 s | 0.8 s |
| written on the HP → first sound back from vps1 (round trip 87 ms) | 0.8 s | 0.6 s |
| **words «שמע» heard wrong, 12 sentences of 97 words, `ivrit`** | **3** | **16** |
| the same, by its small model `ivrit-zipformer` | 2 | 21 |

- **Every sentence is made in 5 steps, the first too.** Two for the first sentence was the plan, if it was as clear; it
  was not («לחתום» heard as «לחסום», «שש וחצי בבוקר» lost). The settings stay: `VOICE_FIRST_STEPS`, `VOICE_STEPS` (1–16),
  or `first_steps`/`steps` in one request. Before lowering one, transcribe the same sentences at both and count.
- At 5 steps a listener waited 0.7–1.3 s in all between the sentences of a 13 s answer; at 2, not at all.
- Memory: 0.9–1.0 GB held, 1.17 GB at the peak (cap 1536M, no swap). It is released after ten idle minutes
  (`VOICE_IDLE_UNLOAD_SECONDS`, 0 = never) and loads again in 4–10 s: that is what `warm` is for.
- The full phonemizer (`model.onnx`, 1.23 GB) was killed at a 1.6 GB cap on its first sentence; the image has the int8
  one, 0.3 points less accurate by its authors' own table.

**Traps.** Threads above the container's cores only wait for each other: with six on one core the first sound took 15 s
(`VOICE_THREADS`, 2). ONNX Runtime reports to Microsoft unless `ORT_DISABLE_TELEMETRY=1` is set before it loads; the image
sets it. `docker run` of the image by hand gets both from the image, not from the compose.

**Private.** The flow (`dgo:flow:voice`), `jobs` and the log carry lengths, voices and times — never the words. Nothing is
stored: the audio goes to who asked for it.

**The screen** (`static/`, the tile «קול», group «בינה מלאכותית»): write, choose who speaks, hear it from the first
sentence, take the file. It asks `/say` with `format: events`, plays through Web Audio two pieces ahead, and holds the
audio in the page alone: the file and «השמע שוב» are made there, so nothing is asked for twice and nothing is kept here.
Writing warms the model. The files are mounted and read per request: an edit is live with no rebuild.

**Not here yet:** Azaria's own talking (through «עיצוב» first), ElevenLabs as an outside provider (paid: the
owner's word first), kolnoa's batch voice (`apps/kolnoa/kolnoa/voice.py`). Its place in the herd is the Dell
(`apps/computers/herd.yaml`); an office that does not run it names one that does in `VOICE_URL`.
