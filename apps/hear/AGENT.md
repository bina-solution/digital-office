# Operating `hear` — «שמע», the office's ears

Everything in the office that HEARS goes through here: a voice note in the group, a meeting's recording and
its live captions, dictation in the composer, a reel listened back. Never start a transcriber of your own and
never call an outside speech API directly — ask hear (the owner, msg 6179, DGO-3807).

Models (one in memory at a time, released after 5 idle minutes; `GET /speechModels` lists what this office has):
`ivrit` — ivrit.ai's Hebrew Whisper, the default; `whisper` — OpenAI's Whisper, for English and for
`language=auto` (each stretch in the language it was spoken). A job names one: `-F model=whisper`.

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
- **What it costs.** On one core a Hebrew voice note takes about 3–4× its length to transcribe (the Dell,
  2026-11-27: 0.25× real time), plus 10–60 s to load the model when it was released. A 30-second note is a
  minute or two of work: never put it in a chat reply's critical path without saying it is queued.
- **Who spoke.** Each segment of a recording carries a speaker (ECAPA voices, clustered); give
  `num_speakers` when the room is known (a meeting's roster) and the clustering is told instead of guessing.
- **The words you expect.** `prompt` (up to 600 characters) carries names and terms the audio holds — a
  meeting's vocabulary — so «DGO» is not written «DGOP».
- **Dictation.** `POST /voiceStart` → `{id}`; one job per segment `POST /voiceSegment?session=<id>` (multipart
  `file` + `index`); `GET /voiceStatus?session=` for the growing text; `POST /voiceFinish?session=` for the
  accurate pass over the whole recording; `POST /voiceCancel?session=`. The client cuts the segments; 30 s is the
  measured right size (Whisper pads every window to 30 s).
- **Jobs are records** in data/hear/state: a completed transcript survives a restart and can be rendered again
  in another format without the model; a job running at a restart ends `error: interrupted`. Records are kept
  30 days, uploads 7 days. hear is recreated only when idle (`./dgo hear busy`), so an update never cuts a meeting.
- **Traps.** One worker and a queue of 8: a full queue answers `429` with `Retry-After` — wait, do not loop.
  Duration is read from the header before queueing: too long is `413` with the number. There is NO URL input
  (no SSRF): send the bytes (multipart) or a `path` inside hear's own /data.
- **Where it runs.** Transcription runs on the Dell (the owner's rule). Another office reaches it through the
  link as `http://speech.<office>:<door>`; its workflows are rewritten to that door by the compiler. The name it
  had as apitools' part still answers for one release — write `hear:8987` (gate G142 names a caller that does not).
