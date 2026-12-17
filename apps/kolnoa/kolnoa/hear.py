"""kolnoa/hear.py — listen back: whisper.cpp (large-v3-turbo) transcribes a voice file and the words are compared with
the script. Runs INSIDE the kolnoa-audio image (whisper-cli, ffmpeg); the comparison itself is standard library.

    python3 hear.py <job.json>      job = {"items": [{"wav": …, "text": <the script's words>}], "model": <ggml file>}

Word error = (substitutions + deletions + insertions) / words in the script, on normalised words: niqqud, punctuation
and quote marks removed, final letters kept. The last stdout line is a JSON report.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

MODELS = Path(os.environ.get("KOLNOA_MODELS", "/models"))


def words(text):
    t = unicodedata.normalize("NFD", text)
    t = "".join(ch for ch in t if not (0x0591 <= ord(ch) <= 0x05C7 and ch not in "־׀׃׆"))
    t = t.replace("־", " ")
    t = re.sub(r"[^\w\s']", " ", t)
    t = t.replace("'", "").replace("׳", "")
    return [w for w in t.split() if w]


def wer(ref, hyp):
    """(errors, ref_words, alignment ops) by Levenshtein over words"""
    r, h = words(ref), words(hyp)
    d = [[0] * (len(h) + 1) for _ in range(len(r) + 1)]
    for i in range(len(r) + 1):
        d[i][0] = i
    for j in range(len(h) + 1):
        d[0][j] = j
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (r[i - 1] != h[j - 1]))
    ops, i, j = [], len(r), len(h)
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (r[i - 1] != h[j - 1]):
            if r[i - 1] != h[j - 1]:
                ops.append(f"{r[i - 1]}→{h[j - 1]}")
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            ops.append(f"-{r[i - 1]}")
            i -= 1
        else:
            ops.append(f"+{h[j - 1]}")
            j -= 1
    return d[len(r)][len(h)], len(r), list(reversed(ops))


def transcribe(wav, model, threads="2"):
    with tempfile.TemporaryDirectory() as td:
        w16 = Path(td) / "a.wav"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav), "-ar", "16000", "-ac", "1",
                        "-c:a", "pcm_s16le", str(w16)], check=True)
        base = Path(td) / "out"
        subprocess.run(["whisper-cli", "-m", str(model), "-l", "he", "-t", threads, "-nt", "-otxt", "-of", str(base),
                        "-f", str(w16)], check=True, capture_output=True, text=True)
        return (base.with_suffix(".txt")).read_text(encoding="utf-8").strip()


def main(argv):
    job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    model = Path(job.get("model") or MODELS / "whisper/ggml-large-v3-turbo.bin")
    res, err_all, n_all = [], 0, 0
    for it in job["items"]:
        heard = transcribe(it["wav"], model, os.environ.get("OMP_NUM_THREADS", "2"))
        e, n, ops = wer(it["text"], heard)
        err_all, n_all = err_all + e, n_all + n
        res.append({"wav": it["wav"], "script": it["text"], "heard": heard, "errors": e, "words": n,
                    "wer_pct": round(100 * e / max(n, 1), 1), "diff": ops})
    print(json.dumps({"ok": True, "model": model.name, "items": res,
                      "wer_pct": round(100 * err_all / max(n_all, 1), 1)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
