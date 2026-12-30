"""hear — «שמע», the office's speech-to-text service (apitools' transcriber part until DGO-3808).

Three surfaces, one pipeline:

  * **The office capability** (`POST /transcribe`, `/transcriptionStatus`, `/transcriptionResult`,
    `/transcriptionCancel`, `/speechHealth`, `/speechModels`) — the names other apps and the office
    agent use. Declared in apps/hear/app.json as the `speech` capability.
  * **The screen** — `GET /` from a browser (Accept: text/html) is the tile «שמע» (static/), and `GET /j/<id>`
    is one transcription open over it; a program asking `GET /` still gets the JSON it always did.
  * **The standard surface** (`POST /v1/audio/transcriptions`, `GET /v1/models`) — the OpenAI audio
    shape, so an existing client or a later swap to a hosted model costs no code. `json` returns
    exactly `{"text": ...}`, as that API does; `verbose_json` returns the canonical object.

Long audio is a JOB: `POST` answers `202 {id, status, position, eta_seconds}` and the caller polls.
Short audio can be answered inline, which is what the shapes above are for. The decision is the
audio's own duration (probed from the header, `SPEECH_SYNC_MAX_SECONDS`, default 120) unless the
caller asks for `?async=1` / `Prefer: respond-async`.

The canonical object (segments + words + timings + revisions) is the store; VTT/SRT/TXT/DOCX are
rendered from it on demand (`formats.py`). Nothing here reaches outside the office network, and no input
is a URL the caller supplies. A person reaches it only through the office's doors: the console's `/a/hear/`
(which asks who may pass) and the SSO router of app.json; programs call it on the office network.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from . import catalog as CATALOG
from .engine import ENGINE, ENGINES, LIVE_NAMES, engine_for
from .live import LIVE, MAX_PIECE_BYTES as LIVE_MAX_PIECE_BYTES, LiveRefused
from .formats import to_docx_bytes, to_srt, to_txt, to_vtt
from .jobs import JOBS, QueueFull, TooLong
from .learn import Learn, Refused as LearnRefused
from .sessions import SESSIONS

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOG = logging.getLogger("asr")

SERVICE = "hear"
VERSION = "0.2.0"
OPS = [
    "transcribe",
    "transcriptionStatus",
    "transcriptionResult",
    "transcriptionCancel",
    "speechHealth",
    "speechModels",
]
# the live/dictation surface — same queue, same worker, the client just cuts the audio
LIVE_OPS = [
    "voiceExport",
    "voiceStart",
    "voiceSegment",
    "voiceStatus",
    "voiceFinish",
    "voiceCancel",
]
SERVICE_OPS = OPS + LIVE_OPS
FORMATS = ("json", "text", "txt", "srt", "vtt", "verbose_json", "docx")

app = FastAPI(title=SERVICE, version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


SYNC_MAX_SECONDS = _env_float("SPEECH_SYNC_MAX_SECONDS", 120.0)
SYNC_TIMEOUT_SECONDS = _env_float("SPEECH_SYNC_TIMEOUT_SECONDS", 1800.0)
DEFAULT_LANGUAGE = os.environ.get("SPEECH_DEFAULT_LANGUAGE") or "he"

# ── result rendering ────────────────────────────────────────────────────────────────────


def _render(job: Any, fmt: str) -> Response:
    segments = job.segments()
    name = (job.source.get("name") or job.id).rsplit(".", 1)[0]
    if fmt in ("json",):
        return JSONResponse({"text": job.text()})
    if fmt == "text":
        return PlainTextResponse(to_txt(segments))
    if fmt == "txt":
        return PlainTextResponse(to_txt(segments))
    if fmt == "vtt":
        return Response(to_vtt(segments), media_type="text/vtt; charset=utf-8",
                        headers={"content-disposition": f'inline; filename="{name}.vtt"'})
    if fmt == "srt":
        return Response(to_srt(segments), media_type="application/x-subrip; charset=utf-8",
                        headers={"content-disposition": f'inline; filename="{name}.srt"'})
    if fmt == "docx":
        return Response(
            to_docx_bytes(segments, title=job.source.get("name") or ""),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"content-disposition": f'attachment; filename="{name}.docx"'},
        )
    if fmt == "verbose_json":
        return JSONResponse(job.result or {})
    raise HTTPException(400, f"unsupported format '{fmt}' (use one of {', '.join(FORMATS)})")


def _job_or_404(job_id: str):
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, f"unknown job '{job_id}'")
    return job


def _async_requested(request: Request, async_flag: bool) -> bool:
    prefer = (request.headers.get("prefer") or "").lower()
    return async_flag or "respond-async" in prefer


def _enqueue(source: dict[str, Any], options: dict[str, Any]) -> Any:
    try:
        return JOBS.submit(source, options)
    except QueueFull as exc:
        raise HTTPException(429, str(exc), headers={"retry-after": "30"}) from None


def _model(name: str | None, *, strict: bool) -> str | None:
    """The engine a request names (`ivrit`, `whisper`, `parakeet`, or one's repo id); none = None, and _options
    gives the language's own (engine_for). The office's own op refuses a name it does not serve; the OpenAI surface
    takes its clients' names ("whisper-1") as naming none, as it always did."""
    name = (name or "").strip()
    for key, engine in list(ENGINES.items()):
        if name in (key, engine.repo):
            return key
    if name in LIVE_NAMES:      # the language's fast (live) model, the one chosen on the screen (DGO-4034)
        return name
    if name and strict:
        raise HTTPException(400, f"unknown model '{name}' (use one of {', '.join(ENGINES)})")
    return None


# The words the audio is likely to hold, given to the model as the text before the first words (faster-whisper's
# `initial_prompt`; OpenAI's audio API calls the field `prompt`). Without one the office's Hebrew model wrote «Office fee»
# as «DGOP» and «Zelle» as «Zelt» in a meeting's live captions (EXF-471, measured 2026-10-29); the caller that knows
# the meeting's words (meet-start, from its vocabulary file) sends them. None: as before, nothing is prepended.
# A prompt also conditions the style, so it is kept short (the window has 448 tokens) — at most PROMPT_MAX characters.
PROMPT_MAX = 600


def _prompt(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    return text[:PROMPT_MAX] or None


def _options(language: str | None, beam_size: int | None, vad: bool | None, words: bool | None,
             model: str | None = None, prompt: str | None = None,
             num_speakers: int | None = None) -> dict[str, Any]:
    # the model: the one named, else the language's own (English: parakeet, DGO-3808); a model that hears one
    # language only (parakeet) is that language's, and a request for another is refused rather than answered in it
    asked = (language or "").strip().lower()    # «EN» is English too (the second reader's finding)
    engine = engine_for(model, asked or DEFAULT_LANGUAGE)
    if engine.only_language:
        if asked and asked not in (engine.only_language, "auto"):
            raise HTTPException(400, f"model '{engine.name}' hears {engine.only_language} only, not '{asked}'")
        asked = engine.only_language
    return {
        # who spoke (DGO-1627): the caller may know how many people were in the room (a meeting's
        # roster); when it does, the clustering is told instead of guessing
        "num_speakers": int(num_speakers) if num_speakers else None,
        "prompt": _prompt(prompt),
        "model": engine.name,
        # `auto`: each stretch in the language it is spoken (meant for `whisper`; DGO-955)
        "language": asked or DEFAULT_LANGUAGE,
        "beam_size": beam_size or JOBS.beam_size,
        # DEFAULT OFF, and this is a measured decision, not a preference: on the office's own
        # voice note (WhatsApp, 31.8 s) vad=true removed 7.2 s of audio and with it the trailing
        # word ("בואו!"), while vad=false transcribed the whole utterance. Silero's silence
        # trimming is a throughput feature for long recordings — opt in with ?vad=true there.
        "vad": False if vad is None else bool(vad),
        "word_timestamps": True if words is None else bool(words),
    }


# ── health / manifest ───────────────────────────────────────────────────────────────────


# ── the screen: the tile «שמע» ───────────────────────────────────────────────────────────────
# Three files and one route. Asked by a browser, `/` is the page; asked by a program, it is the JSON it always was —
# the Accept header decides, so no caller of the old `GET /` changes. The files are read per request (a compose bind
# mount over the image's copy shows an edit at once), and never cached by the browser past a reload.
STATIC = Path(os.environ.get("HEAR_STATIC_DIR") or Path(__file__).resolve().parent.parent / "static")
SCREEN = {"app.css": "text/css; charset=utf-8", "app.js": "text/javascript; charset=utf-8"}
NO_CACHE = {"cache-control": "no-cache"}


def _page() -> Response:
    index = STATIC / "index.html"
    if not index.is_file():
        raise HTTPException(404, "this image carries no screen")
    return FileResponse(index, media_type="text/html; charset=utf-8", headers=NO_CACHE)


@app.get("/")
def root(request: Request) -> Response:
    if "text/html" in (request.headers.get("accept") or "").lower() and (STATIC / "index.html").is_file():
        return _page()
    return JSONResponse({"service": SERVICE, "version": VERSION, "ops": SERVICE_OPS, "formats": list(FORMATS)})


@app.get("/j/{job_id}")
def screen_job(job_id: str) -> Response:
    del job_id      # the page reads it off its own address
    return _page()


@app.get("/app.css")
@app.get("/app.js")
def screen_file(request: Request) -> Response:
    name = request.url.path.rsplit("/", 1)[-1]
    path = STATIC / name
    if name not in SCREEN or not path.is_file():
        raise HTTPException(404, "no such file")
    return FileResponse(path, media_type=SCREEN[name], headers=NO_CACHE)


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    """Always 200 while the process is alive — a released model is a healthy state, not a fault.

    (Same rule as sites-render: a probe that fails because an idle worker is idle puts the
    container into an unhealthy/autoheal restart loop for no reason.)
    """
    return {"status": "ok", "service": SERVICE, "model": ENGINE.state(),
            "models": {key: engine.state() for key, engine in list(ENGINES.items())}, "jobs": JOBS.stats()}


@app.get("/speechHealth")
def speech_health() -> dict[str, Any]:
    return healthz()


@app.get("/readyz")
def readyz() -> Response:
    state = ENGINE.state()
    if state["state"] == "error":
        return JSONResponse({"ready": False, "reason": state.get("last_error") or "model error"}, status_code=503)
    if state["state"] == "absent" and not ENGINE.model_present() and not os.environ.get("SPEECH_ALLOW_FETCH", "1") == "1":
        return JSONResponse({"ready": False, "reason": "model not present and fetching is disabled"}, status_code=503)
    return JSONResponse({"ready": True, "model": state})


@app.get("/manifest")
def manifest() -> dict[str, Any]:
    return {
        "service": SERVICE,
        "version": VERSION,
        "ops": SERVICE_OPS,
        "live_ops": LIVE_OPS,
        "formats": list(FORMATS),
        "capabilities": {"speech": {"ops": OPS, "optional_ops": LIVE_OPS}},
        "model": ENGINE.state(),
        "models": {key: engine.state() for key, engine in list(ENGINES.items())},
        "limits": JOBS.stats()["limits"],
    }


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [
            {
                "id": engine.repo,
                "name": key,
                "object": "model",
                "owned_by": engine.repo.split("/")[0],
                "revision": engine.revision,
                "compute_type": engine.compute_type,
                "language": engine.language,
                "default": engine is ENGINE,
            }
            for key, engine in list(ENGINES.items())
        ],
    }


@app.get("/speechModels")
def speech_models() -> dict[str, Any]:
    return models()


@app.get("/speechJobs")
def speech_jobs(limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    return {"jobs": JOBS.recent(limit), "queue": JOBS.stats()}


# ── the catalogue: every model, downloaded and chosen from the screen (DGO-4034) ──────────────────


def _catalog_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except CATALOG.Refused as exc:
        raise HTTPException(exc.status, str(exc)) from None


@app.get("/speechCatalog")
def speech_catalog() -> dict[str, Any]:
    """Every model researched for Hebrew and English: its size, WER, speed and licence; for one this office can
    run, its state on the disk and in memory; and the model chosen for each role (he, en, live_he, live_en)."""
    view = CATALOG.view()
    view["live_streams"] = LIVE.count()
    return view


@app.post("/speechModelDownload")
def speech_model_download(id: str = Query(...)) -> dict[str, Any]:
    """Fetch a catalogue model in the background (its pinned revision); /speechCatalog shows how far it got."""
    return _catalog_call(CATALOG.download, id)


@app.post("/speechModelChoose")
def speech_model_choose(role: str = Query(...), id: str | None = Query(None)) -> dict[str, Any]:
    """The model a role is heard by: `he`/`en` (a job in that language that names no model), `live_he`/`live_en`
    (the draft written while the person talks). A model not yet on disk is fetched first; no id = the default."""
    return _catalog_call(CATALOG.choose, role, id or None, by="screen")


@app.post("/speechModelRemove")
def speech_model_remove(id: str = Query(...)) -> dict[str, Any]:
    """Delete a downloaded catalogue model from the disk (never a built-in one, nor one chosen for a role)."""
    return _catalog_call(CATALOG.remove, id)


# ── the DGO teaches its small model the voices of its own people (DGO-4187, asr/learn.py) ─────────

LEARN = Learn(JOBS)
JOBS.learn = LEARN


@app.get("/speechLearn")
def speech_learn() -> dict[str, Any]:
    """Who agreed to be learned from, how much was kept, what the learning does now, every night's result, and the
    learned model that hears (with its errors before and after)."""
    return LEARN.status()


@app.post("/speechLearnAgree")
def speech_learn_agree(id: str = Query(...), name: str = Query("")) -> dict[str, Any]:
    """This person agrees: from now on their recordings (a job's `speaker` is this id) are kept and learned from."""
    try:
        return LEARN.agree(id.strip(), name, by="api")
    except LearnRefused as exc:
        raise HTTPException(exc.status, str(exc)) from None


@app.post("/speechLearnForget")
def speech_learn_forget(id: str = Query(...)) -> dict[str, Any]:
    """The agreement taken back: their kept sound, its clips and every model that learned from them are deleted."""
    return LEARN.forget(id.strip())


# ── live: the words while the person talks (DGO-4034) ──────────────────────────────────────────────


async def _live(fn: Any, *args: Any) -> dict[str, Any]:
    try:
        return await run_in_threadpool(fn, *args)
    except LiveRefused as exc:
        raise HTTPException(exc.status, str(exc)) from None


@app.post("/v1/live")
async def live_start(language: str | None = Query(None), model: str | None = Query(None)) -> dict[str, Any]:
    """Open a live stream in the language's live model (the streaming one chosen, e.g. ivrit.ai's zipformer). Then
    POST its sound to /v1/live/<id>/audio as raw 16 kHz mono int16 PCM, piece after piece; each answer is the lines
    heard so far and the partial one. /v1/live/<id>/end closes it with the whole draft."""
    await run_in_threadpool(LEARN.step_aside, {"model": model or "live", "language": language or DEFAULT_LANGUAGE})
    return await _live(LIVE.start, language or DEFAULT_LANGUAGE, model)


@app.post("/v1/live/{sid}/audio")
async def live_audio(sid: str, request: Request) -> dict[str, Any]:
    # read up to the piece's cap and no further: a body too big is refused before it is held whole
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > LIVE_MAX_PIECE_BYTES:
            raise HTTPException(413, "חתיכה ארוכה מדי — עד 10 שניות בכל שליחה")
    return await _live(LIVE.feed, sid, bytes(body))


@app.post("/v1/live/{sid}/end")
async def live_end(sid: str) -> dict[str, Any]:
    return await _live(LIVE.end, sid)


@app.post("/liveStart")
async def op_live_start(language: str | None = Query(None), model: str | None = Query(None)) -> dict[str, Any]:
    return await live_start(language, model)


@app.post("/liveAudio")
async def op_live_audio(request: Request, id: str = Query(...)) -> dict[str, Any]:
    return await live_audio(id, request)


@app.post("/liveEnd")
async def op_live_end(id: str = Query(...)) -> dict[str, Any]:
    return await live_end(id)


# ── the transcription surface ───────────────────────────────────────────────────────────


async def _handle_transcribe(
    request: Request,
    file: UploadFile | None,
    path: str | None,
    language: str | None,
    response_format: str,
    beam_size: int | None,
    vad: bool | None,
    words: bool | None,
    async_flag: bool,
    model: str | None = None,
    prompt: str | None = None,
    num_speakers: int | None = None,
    speaker: str | None = None,
    speaker_name: str | None = None,
) -> Response:
    options = _options(language, beam_size, vad, words, model, prompt, num_speakers)
    if speaker and speaker.strip():
        # who talks, when the caller knows it: what the learning keeps by (asr/learn.py)
        options["speaker"], options["speaker_name"] = speaker.strip()[:80], (speaker_name or "").strip()[:80]
        options["num_speakers"] = options["num_speakers"] or 1      # a clip that is one person's has one voice (DGO-4575)
    if file is not None and file.filename:
        try:
            source = await run_in_threadpool(JOBS.save_upload, file.file, file.filename)
        except TooLong as exc:
            raise HTTPException(413, f"audio is too long for this office: {exc}") from None
        except ValueError as exc:
            raise HTTPException(413, str(exc)) from None
    elif path:
        allowed_root = os.path.realpath(JOBS.data_dir)
        real = os.path.realpath(path)
        if not real.startswith(allowed_root + os.sep):
            raise HTTPException(400, f"path must be inside {allowed_root}")
        if not os.path.isfile(real):
            raise HTTPException(404, f"no such file: {path}")
        source = {"path": real, "name": os.path.basename(real), "bytes": os.path.getsize(real),
                  "duration": None, "kind": "path"}
    else:
        raise HTTPException(400, "send the audio as multipart 'file', or a 'path' inside the data dir")

    # nothing here waits ON the event loop: a short clip behind a long job held the whole server until its turn came —
    # health, status, cancel and everybody else's request (the Dell, 2026-12-29: ten minutes and more; DGO-3843)
    job = await run_in_threadpool(_enqueue, source, options)
    LOG.info("job %s accepted (%s, %.1fs)", job.id, source.get("name"), source.get("duration") or 0.0)

    duration = source.get("duration") or 0.0
    if _async_requested(request, async_flag) or duration > SYNC_MAX_SECONDS:
        return JSONResponse(
            {
                "id": job.id,
                "status": job.status,
                "position": JOBS.stats()["queue_depth"],
                "eta_seconds": round(duration * 3.0 + 15, 0) if duration else None,
                "status_url": f"/v1/audio/transcriptions/{job.id}",
                "result_url": f"/v1/audio/transcriptions/{job.id}/{response_format}",
            },
            status_code=202,
        )

    if not await run_in_threadpool(job.wait, SYNC_TIMEOUT_SECONDS):
        raise HTTPException(504, f"still running after {SYNC_TIMEOUT_SECONDS:.0f}s — poll /v1/audio/transcriptions/{job.id}")
    if job.status == "error":
        raise HTTPException(500, f"{job.error['code']}: {job.error['message']}" if job.error else "job failed")
    if job.status == "cancelled":
        raise HTTPException(409, "job was cancelled")
    LOG.info("job %s answered inline (rtf %s)", job.id, (job.usage or {}).get("rtf"))
    return _render(job, response_format)


@app.post("/v1/audio/transcriptions")
async def openai_transcriptions(
    request: Request,
    file: UploadFile | None = File(None),
    model: str | None = Form(None),
    language: str | None = Form(None),
    response_format: str = Form("json"),
    temperature: float | None = Form(None),
    prompt: str | None = Form(None),
    path: str | None = Form(None),
    speaker: str | None = Form(None),
    speaker_name: str | None = Form(None),
    beam_size: int | None = Query(None),
    vad: bool | None = Query(None),
    words: bool | None = Query(None),
    num_speakers: int | None = Query(None, ge=1, le=32),
    async_: bool = Query(False, alias="async"),
) -> Response:
    fmt = (response_format or "json").lower()
    if fmt not in FORMATS:
        raise HTTPException(400, f"unsupported response_format '{response_format}' (use one of {', '.join(FORMATS)})")
    del temperature  # a client's temperature is not used by this engine
    return await _handle_transcribe(request, file, path, language, fmt, beam_size, vad, words, async_,
                                    _model(model, strict=False), prompt, num_speakers, speaker, speaker_name)


@app.post("/transcribe")
async def op_transcribe(
    request: Request,
    file: UploadFile | None = File(None),
    path: str | None = Form(None),
    language: str | None = Form(None),
    response_format: str = Form("json"),
    model: str | None = Form(None),
    prompt: str | None = Form(None),
    speaker: str | None = Form(None),
    speaker_name: str | None = Form(None),
    beam_size: int | None = Query(None),
    vad: bool | None = Query(None),
    words: bool | None = Query(None),
    num_speakers: int | None = Query(None, ge=1, le=32),
    async_: bool = Query(False, alias="async"),
) -> Response:
    fmt = (response_format or "json").lower()
    if fmt not in FORMATS:
        raise HTTPException(400, f"unsupported response_format '{response_format}' (use one of {', '.join(FORMATS)})")
    return await _handle_transcribe(request, file, path, language, fmt, beam_size, vad, words, async_,
                                    _model(model, strict=True), prompt, num_speakers, speaker, speaker_name)


@app.get("/v1/audio/transcriptions/{job_id}")
def openai_status(job_id: str) -> Response:
    job = _job_or_404(job_id)
    if job.status in ("completed", "error", "cancelled"):
        return JSONResponse(job.as_dict())
    return JSONResponse(job.as_dict(), status_code=200 if job.status == "processing" else 202)


@app.get("/transcriptionStatus")
def op_status(id: str = Query(...)) -> Response:
    return openai_status(id)


@app.get("/v1/audio/transcriptions/{job_id}/{fmt}")
def openai_result(job_id: str, fmt: str) -> Response:
    job = _job_or_404(job_id)
    if job.status == "completed":
        return _render(job, fmt.lower())
    if job.status == "error":
        return JSONResponse(job.as_dict(), status_code=500)
    return JSONResponse(job.as_dict(), status_code=202)


@app.get("/transcriptionResult")
def op_result(id: str = Query(...), format: str = Query("json")) -> Response:
    return openai_result(id, format)


@app.post("/v1/audio/transcriptions/{job_id}/cancel")
def openai_cancel(job_id: str) -> dict[str, Any]:
    job = _job_or_404(job_id)
    JOBS.cancel(job.id)
    return {"id": job.id, "status": job.status, "cancel_requested": job.cancel_requested}


@app.post("/transcriptionCancel")
def op_cancel(id: str = Query(...)) -> dict[str, Any]:
    return openai_cancel(id)


# ── live sessions (dictation) ───────────────────────────────────────────────────────────


@app.post("/v1/voice/sessions")
async def voice_start(
    request: Request,
    language: str | None = Query(None),
    source: str = Query("mic"),
) -> dict[str, Any]:
    """Open a live session. The client then posts segments and polls the status."""
    rec = SESSIONS.create(language=(language or DEFAULT_LANGUAGE), source=source)
    return {"id": rec["id"], "created": rec["created"], "language": rec["language"], "status_url": f"/v1/voice/sessions/{rec['id']}"}


@app.post("/voiceStart")
async def op_voice_start(request: Request, language: str | None = Query(None), source: str = Query("mic")) -> dict[str, Any]:
    return await voice_start(request, language, source)


async def _voice_segment(sid: str, index: int, file: UploadFile | None, language: str | None,
                         beam_size: int | None, vad: bool | None, words: bool | None) -> Response:
    if file is None or not file.filename:
        raise HTTPException(400, "send the segment as multipart 'file'")
    try:
        upload = await run_in_threadpool(JOBS.save_upload, file.file, file.filename)
    except TooLong as exc:
        raise HTTPException(413, f"segment is too long: {exc}") from None
    except ValueError as exc:
        raise HTTPException(413, str(exc)) from None
    try:
        entry = await run_in_threadpool(SESSIONS.add_segment, sid, index, upload,
                                        _options(language, beam_size, vad, words))
    except KeyError:
        raise HTTPException(404, f"unknown live session '{sid}'") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except QueueFull as exc:
        raise HTTPException(429, str(exc), headers={"retry-after": "15"}) from None
    return JSONResponse({"session": sid, "index": entry["index"], "job_id": entry["job_id"],
                         "duration": entry.get("duration"), "status": "queued"}, status_code=202)


@app.post("/v1/voice/sessions/{sid}/segments")
async def voice_segment(
    sid: str,
    file: UploadFile | None = File(None),
    index: int = Form(0),
    language: str | None = Form(None),
    beam_size: int | None = Query(None),
    vad: bool | None = Query(None),
    words: bool | None = Query(None),
) -> Response:
    return await _voice_segment(sid, index, file, language, beam_size, vad, words)


@app.post("/voiceSegment")
async def op_voice_segment(
    file: UploadFile | None = File(None),
    session: str = Query(...),
    index: int = Form(0),
    language: str | None = Form(None),
    beam_size: int | None = Query(None),
    vad: bool | None = Query(None),
    words: bool | None = Query(None),
) -> Response:
    return await _voice_segment(session, index, file, language, beam_size, vad, words)


@app.get("/v1/voice/sessions/{sid}")
def voice_status(sid: str) -> Response:
    view = SESSIONS.status(sid)
    if view is None:
        raise HTTPException(404, f"unknown live session '{sid}'")
    return JSONResponse(view)


@app.get("/voiceStatus")
def op_voice_status(session: str = Query(...)) -> Response:
    return voice_status(session)


@app.post("/v1/voice/sessions/{sid}/finish")
def voice_finish(
    sid: str,
    language: str | None = Query(None),
    beam_size: int | None = Query(None),
) -> Response:
    """Join the segments and run the accurate second pass over the whole utterance."""
    try:
        # the final pass is deliberately the faithful configuration: VAD off (it drops short
        # trailing speech — measured), beam 5, word timestamps on.
        result = SESSIONS.finish(sid, _options(language, beam_size or 5, False, True))
    except KeyError:
        raise HTTPException(404, f"unknown live session '{sid}'") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except QueueFull as exc:
        raise HTTPException(429, str(exc), headers={"retry-after": "15"}) from None
    return JSONResponse({**result, "status": "queued"}, status_code=202)


@app.post("/voiceFinish")
def op_voice_finish(session: str = Query(...), language: str | None = Query(None), beam_size: int | None = Query(None)) -> Response:
    return voice_finish(session, language, beam_size)


@app.post("/v1/voice/sessions/{sid}/export")
def voice_export(sid: str) -> Response:
    """The whole recording as one playable WAV — what lets a caller send the voice note itself."""
    path = SESSIONS.export(sid)
    if path is None:
        raise HTTPException(404, f"live session '{sid}' has no audio")
    with open(path, "rb") as handle:
        body = handle.read()
    return Response(body, media_type="audio/wav",
                    headers={"content-disposition": f'attachment; filename="voice-{sid}.wav"'})


@app.post("/voiceExport")
def op_voice_export(session: str = Query(...)) -> Response:
    return voice_export(session)


@app.post("/v1/voice/sessions/{sid}/cancel")
def voice_cancel(sid: str) -> dict[str, Any]:
    result = SESSIONS.cancel(sid)
    if result is None:
        raise HTTPException(404, f"unknown live session '{sid}'")
    return result


@app.post("/voiceCancel")
def op_voice_cancel(session: str = Query(...)) -> dict[str, Any]:
    return voice_cancel(session)


def main() -> None:
    import threading

    import uvicorn

    port = int(os.environ.get("PORT", "8987"))
    LOG.info("starting %s on :%d (model %s@%s, idle unload %ss)", SERVICE, port, ENGINE.repo, ENGINE.revision,
             ENGINE.idle_unload_seconds)
    def _prune_loop() -> None:
        import time as _time

        while True:
            _time.sleep(900)
            try:
                removed = SESSIONS.prune()
                if removed:
                    LOG.info("pruned %d finished live session(s)", removed)
            except Exception:  # noqa: BLE001
                LOG.exception("live-session prune failed")

    threading.Thread(target=_prune_loop, name="asr-session-prune", daemon=True).start()
    threading.Thread(target=LEARN.loop, name="asr-learn", daemon=True).start()
    if os.environ.get("SPEECH_PREFETCH", "0") == "1":
        import threading

        # each model in turn, on one thread (two downloads at once only race for the same disk); one
        # that fails does not keep the next from being fetched
        def _prefetch() -> None:
            # the office's own models; a catalogue one is fetched only when someone asks (catalog.download)
            for engine in [e for e in ENGINES.values() if e.entry is None]:
                try:
                    engine.ensure_model()
                except Exception:  # noqa: BLE001 - ensure_model logged it; the first job tries again
                    pass

        threading.Thread(target=_prefetch, name="asr-prefetch", daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=port, log_level=os.environ.get("LOG_LEVEL", "info").lower(),
                timeout_keep_alive=75)


if __name__ == "__main__":
    main()
