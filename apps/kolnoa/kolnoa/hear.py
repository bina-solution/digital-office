"""kolnoa/hear.py — listen back: «שמע» (apps/hear) transcribes a voice file, wherever the DGO runs it, and the words are
compared with the script. Standard library; the audio goes through `./dgo hear transcribe`, never to a transcriber of
kolnoa's own (the owner, msg 6179; DGO-3808).

Word error = (substitutions + deletions + insertions) / words in the script, on normalised words: niqqud, punctuation
and quote marks removed, final letters kept.
"""
import json
import re
import subprocess
import unicodedata

from . import tools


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


def listen(wav, model=None):
    """(the words «שמע» heard, the model that heard them)"""
    cmd = ["bash", str(tools.REPO / "dgo"), "hear", "transcribe", str(wav), "--language", "he", "--speakers", "1",
           "--format", "verbose_json", "--json", "--wait"] + (["--model", model] if model else [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=2000)
    except subprocess.TimeoutExpired:
        raise tools.Refused("hear: «שמע» did not answer in 2000 seconds") from None
    try:
        doc = json.loads(r.stdout) if r.returncode == 0 else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or "text" not in doc:
        raise tools.Refused(f"hear: «שמע» did not transcribe (exit {r.returncode}): "
                            + " | ".join((r.stderr or r.stdout).strip().splitlines()[-4:]))
    return doc["text"].strip(), (doc.get("model") or {}).get("name")


def score(items, model=None):
    """the report of {"wav", "text": <the script's words>} items: what was heard, and the word error of each and of all"""
    res, err_all, n_all, by = [], 0, 0, None
    for it in items:
        heard, by = listen(it["wav"], model)
        e, n, ops = wer(it["text"], heard)
        err_all, n_all = err_all + e, n_all + n
        res.append({"wav": it["wav"], "script": it["text"], "heard": heard, "errors": e, "words": n,
                    "wer_pct": round(100 * e / max(n, 1), 1), "diff": ops})
    return {"ok": True, "model": by, "items": res, "wer_pct": round(100 * err_all / max(n_all, 1), 1)}
