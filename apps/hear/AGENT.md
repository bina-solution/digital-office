# Operating `hear` — «שמע», the office's ears

Everything in the office that HEARS goes through here: a voice note in the group, a meeting's recording and
its live captions, dictation in the composer, a reel listened back. Never start a transcriber of your own and
never call an outside speech API directly — ask hear (the owner, msg 6179, DGO-3807).

Models (one in memory at a time, released after 5 idle minutes; `GET /speechModels` lists what this office has):
`ivrit`, Hebrew, the default; `parakeet`, English only, what `language=en` gets when the job names no model;
`whisper`, for `language=auto` (each stretch in the language it was spoken) and any other language. A job names one:
`-F model=whisper`; `parakeet` with another language is refused (400), never answered in English.

**The catalogue** (`asr/catalog.json`, DGO-4034): the downloadable Hebrew/English models with their size, licence,
source and published WER. Those that run here (faster-whisper, sherpa-onnx, Telegram's TinyASR) are downloaded, chosen
and removed on the screen or by `GET /speechCatalog`, `POST /speechModelDownload|speechModelChoose|speechModelRemove`;
`./dgo hear catalog`, `get`, `choose <he|en|live_he|live_en> <id|default>`, `remove`. A choice
(data/hear/state/models.json) is what a job naming only a language gets; `model=fast` (or `live`) is the chosen
streaming model: a first draft in seconds, less accurate than `ivrit`. A small model (≤ 400 MB on disk) loads beside
the big one; a big one evicts every model not held. One too big for the disk's reserve (3 GB) is refused (507).
- **Live draft.** `POST /v1/live?language=he` → `{id}`; `POST /v1/live/<id>/audio` with raw 16 kHz mono int16
  little-endian (≤ 10 s a piece) → `{lines, partial, heard_seconds, decode_ms}`; `POST /v1/live/<id>/end` → the
  whole draft. Three streams at most; one nobody feeds for 30 s is closed.

**It learns the DGO's own voices** (DGO-4187; how: `asr/learn.py`; the card «לומד מהלשכה»). A caller that knows who
talks sends `speaker` and `speaker_name`. `./dgo hear learn` says what came of it; `learn-agree <id>` keeps that
person's recordings and teaches the small model at night, `learn-forget <id>` deletes them and every model taught by
them. Never agree for a person who did not. `choose live_he ivrit-zipformer` returns the published model.

```bash
# a file — short audio is answered inline, long audio (> 120 s) becomes a job
curl -s -X POST http://hear:8987/transcribe -F file=@note.ogg -F language=he -F response_format=json
curl -s -X POST http://hear:8987/v1/audio/transcriptions -F file=@note.ogg      # the OpenAI shape
# long media: ask for the job, then poll
curl -s -X POST 'http://hear:8987/transcribe?async=1' -F file=@meeting.mp4 -F num_speakers=3
curl -s 'http://hear:8987/transcriptionStatus?id=tr_ab12cd34ef56'                # percent and audio seconds
curl -s 'http://hear:8987/v1/audio/transcriptions/tr_ab12cd34ef56/vtt'            # vtt|srt|txt|docx|json|verbose_json
```

The same from a shell: `./dgo hear transcribe note.ogg [--model whisper] [--language en] [--json]`,
`./dgo hear status <id>`, `./dgo hear result <id> [--format vtt]`, `jobs`, `models`, `health`, `cancel <id>`,
`flow` (every transcription is one bar on `dgo:flow:hear`, which «כל מקביל» draws). The screen is the tile «שמע».

- **Duration decides inline or job** (`SPEECH_SYNC_MAX_SECONDS`, 120 s) unless the caller passes `?async=1` or
  `Prefer: respond-async`. `json` is exactly `{"text": …}`; `verbose_json` is the canonical record — segments,
  per-word timings, the speaker of each segment, the model and its revision. VTT/SRT/TXT/DOCX are views of it.
- **What it costs.** On one core a Hebrew voice note takes about 3–4× its length to transcribe, plus 10–60 s to
  load the model when it was released: never put it in a chat reply's critical path without saying it is queued.
- **On a graphics card** (`asr/card.py`): where the machine has one with memory of its own, `ivrit` is heard on it. On
  the Dell's Radeon 60 s of Hebrew took 30 s, against 283–298 s on its CPU; any sound costs at least one 30-s window.
  The CPU hears when the card is held («ציור», ollama), failed (tried again after 10 minutes) or its model is not here
  yet (fetched in the background). A job's record says which: `model.compute` is `vulkan`, `int8`, or `vulkan + int8`
  when the card failed on the way. `SPEECH_CARD=0` turns it off.
- **Who spoke.** Each segment of a recording carries a speaker (ECAPA voices, clustered); give
  `num_speakers` when the room is known (a meeting's roster) and the clustering is told; `1`, or a `speaker`, skips it.
- **The words you expect.** `prompt` (up to 600 characters) carries the names and terms the audio holds.
- **Dictation.** `POST /voiceStart` → `{id}`; one job per segment `POST /voiceSegment?session=<id>` (multipart
  `file` + `index`); `GET /voiceStatus?session=` for the growing text; `POST /voiceFinish?session=` for the accurate
  pass over it all; `POST /voiceCancel?session=`. The client cuts the segments, 30 s each (Whisper's window).
- **Jobs are records** in data/hear/state: a completed transcript survives a restart and can be rendered again
  in another format without the model; a job running at a restart ends `error: interrupted`. Records are kept
  30 days, uploads 7 days. hear is recreated only when idle (`./dgo hear busy`), so an update never cuts a meeting.
- **Traps.** One worker and a queue of 8: a full queue answers `429` with `Retry-After` — wait, do not loop.
  Duration is read from the header before queueing: too long is `413` with the number. There is NO URL input
  (no SSRF): send the bytes (multipart) or a `path` inside hear's own /data.
- **Where it runs.** On the Dell (the owner's rule). Another office reaches it through the link as
  `http://speech.<office>:<door>`; the compiler rewrites its workflows to that door. Write `hear:8987` (gate G142).
