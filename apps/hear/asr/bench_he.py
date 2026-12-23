#!/usr/bin/env python3
"""Hebrew speech-to-text check (msg 1986, rep-hp-261126-164654): one OpenAI-compatible
/v1/audio/transcriptions endpoint against the office's known Hebrew clip (apps/meet/qa/known, FLEURS he_il,
CC BY 4.0) — WER and CER against its reference text, and the speed. The same request serves the office's
hear (models `ivrit`, `whisper`) and Yoob (base https://tts-api.yoob.com/v1, models
`yoob-asr-pro-v1`, `yoob-asr-turbo-v1`), so the numbers are comparable.

Run: python3 bench_he.py <base-url> <model> <known.json> <short-audio> [<long-audio>]
A key, when the endpoint needs one, comes from the environment (STT_KEY), never the command line.
Stdlib only: it runs inside hear's container. One model at a time on an idle engine: a job queued
behind another waits out the client's timeout.

Measured 2026-11-27 on the Dell (the transcriber's container, then apitools' part; one core), the 14.2 s clip, language he:
ivrit WER 0.19 / CER 0.041, whisper WER 0.24 / CER 0.052; 265.5 s in 1062 s (0.25x real time) for ivrit.
A clip looped to a long file measures speed only: its WER is the loop's, not the model's.
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
import uuid


def words(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))   # niqqud, if a model writes it
    return re.sub(r"[^\w\s]", " ", s).split()


def edits(a: list, b: list) -> int:
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[len(b)]


def transcribe(base: str, model: str, path: str) -> tuple[dict, float]:
    boundary = uuid.uuid4().hex
    body = b""
    for k, v in (("model", model), ("language", "he"), ("response_format", "verbose_json")):
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    with open(path, "rb") as f:
        audio = f.read()
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{os.path.basename(path)}"\r\n'
             f"Content-Type: application/octet-stream\r\n\r\n").encode() + audio + f"\r\n--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if os.environ.get("STT_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["STT_KEY"]
    req = urllib.request.Request(base.rstrip("/") + "/audio/transcriptions", data=body, headers=headers)
    t = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:   # SPEECH_SYNC_TIMEOUT_SECONDS
        doc = json.load(r)
    # hear answers audio over SPEECH_SYNC_MAX_SECONDS (120 s) with a 202 and a job: wait for it, then read
    # the result; the job's own usage (inference seconds, rtf) is the engine's measure, without the queue
    if doc.get("status_url"):
        root = base.rstrip("/").rsplit("/v1", 1)[0]
        while True:
            time.sleep(3)
            req = urllib.request.Request(root + doc["status_url"], headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r:
                job = json.load(r)
            if job.get("status") in ("completed", "error", "cancelled"):
                break
        req = urllib.request.Request(root + doc["result_url"], headers=headers)
        with urllib.request.urlopen(req, timeout=60) as r:
            doc = json.load(r)
        doc.setdefault("usage", job.get("usage"))
    return doc, time.time() - t


def main() -> None:
    base, model, known, short = sys.argv[1:5]
    long_ = sys.argv[5] if len(sys.argv) > 5 else None
    with open(known, encoding="utf-8") as f:
        ref_text = " ".join(json.load(f)["hebrew"]["text"])
    ref = words(ref_text)
    doc, wall = transcribe(base, model, short)           # also the warm-up: a cold model loads here
    hyp = words(doc.get("text") or "")
    ref_c, hyp_c = list("".join(ref)), list("".join(hyp))
    out = {"base": base, "model": model, "text": doc.get("text"), "reference": ref_text,
           "wer": round(edits(ref, hyp) / len(ref), 4), "cer": round(edits(ref_c, hyp_c) / len(ref_c), 4),
           "short": {"audio_seconds": doc.get("duration"), "wall_seconds": round(wall, 2)}}
    if long_:
        doc, wall = transcribe(base, model, long_)
        dur = float(doc.get("duration") or 0)
        out["long"] = {"audio_seconds": dur, "wall_seconds": round(wall, 2),
                       "x_realtime": round(dur / wall, 2) if wall else None, "engine_usage": doc.get("usage")}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
