---
title: Hear
description: "hear «שמע»: Hebrew and English transcription on the office's computer, live dictation and who spoke — its screen, its commands, and the measured speed."
---

## What it is

«Hear» (`hear`, «שמע») is the office's ears: it turns speech into text. Every other app of the office hears through it: [Video meetings](/en/apps/meet) sends it each recording, the office's group sends it each voice note, and «Azaria»'s microphone sends it what you dictate. It was part of [API Tools](/en/apps/apitools) until December 2026, and is an app of its own since.

It is not on in a new install. It comes on with [Video meetings](/en/apps/meet), which needs it, or when you turn it on.

## The screen

The tile «שמע» opens its screen. Send a file or record from the microphone, choose the language (Hebrew, English, or detect it), and the transcript appears in the list below when it is ready. Open a transcript to read it by speaker, copy it, or download it as text, Word, SRT or VTT. The top of the screen shows what is waiting, what is being transcribed, and which model is in memory.

## Transcription

Transcription runs on the office's computer, with no account and no key. The first transcription downloads the model once from Hugging Face, so it needs the internet. After that the voice does not leave the computer. The model takes about 1 GB of memory.

| Model | When |
|---|---|
| `ivrit` (the default) | Hebrew: ivrit.ai's Hebrew Whisper model |
| `parakeet` | English: NVIDIA's Parakeet model. A request in English that names no model gets it |
| `whisper` | When the language is not known, or another language |

- **A short recording** (up to 120 seconds) gets its transcript in the same request, once it finishes. **A long recording** becomes a job, and the transcript arrives when it finishes.
- **Who said what:** in a recording of two minutes or more, each segment gets a speaker label, by voice. A person gives the speakers names. A shorter recording gets no labels. The model for this is already inside the app, and needs no internet.
- **The result is kept,** and you can get it as VTT, SRT, TXT or DOCX without transcribing again. Jobs are deleted after 30 days. Uploaded files are deleted after 7 days.
- **The measured speed** on a computer with 2 cores and no graphics card: dense speech took about a third of its length (0.29 to 0.35). A 30-second voice note took 20 to 40 seconds. The measurement was taken before the service was limited to one core, so today it may be slower.
- **One job at a time,** and a queue of 8. When the queue is full, the answer is «try again later».
- **The model leaves memory** after 5 minutes with no work. The next job waits 10 to 16 seconds while it loads.
- **Dictation:** the microphone button in «Azaria» sends 30-second segments. The text grows every 30 to 60 seconds, not at once.

## From the command line

| Command | What it does |
|---|---|
| `./dgo hear transcribe <file>` | Transcribes a file (`--language he\|en\|auto`, `--format`, `--speakers N`) |
| `./dgo hear jobs` | The latest transcription jobs, and the queue |
| `./dgo hear status <id>` | One job: waiting, working (how far), done or failed |
| `./dgo hear result <id>` | The transcript of a finished job (`--format txt\|vtt\|srt\|json\|docx`) |
| `./dgo hear cancel <id>` | Stops a job that has not finished |
| `./dgo hear health` | The model in memory, the queue, failures and completions |
| `./dgo hear models` | The models this office hears with |
| `./dgo hear flow` | What it heard: the last 10 transcriptions, then live |

## For programs

Programs on the office network call `http://hear:8987` (the office's `speech` capability: `transcribe`, `transcriptionStatus`, `transcriptionResult`, `speechJobs`, `speechHealth`, `speechModels`). An office that transcribes on another computer of the business reaches it through the link, and the office rewrites the address for it. Each transcription is also published on the office's flow, `dgo:flow:hear`.

## What does not work yet today

- **There is no transcription from an address.** You send a file, not a link, and that is on purpose.

## Going further

- [Video meetings](/en/apps/meet)
- [API Tools](/en/apps/apitools)
- [The apps](/en/apps)
