"""DGO-3693 — film.js: the film's data, from what was measured. Nothing here is typed by hand but the words.

  python3 build_film.py voice/timing.json voice/asr.json > project/film.js

timing.json (voice/assemble.py) says where each rendered line sits on the track; asr.json is the office's Hebrew
speech engine's reading of that track, with a start and an end per word. A line whose word count is not the
script's falls back to an even spread by letters, and is named on stderr.
"""
import json
import sys

timing = json.load(open(sys.argv[1], encoding="utf-8"))
asr = json.load(open(sys.argv[2], encoding="utf-8"))
heard = [w for s in asr.get("segments", []) for w in s.get("words", [])] or asr.get("words", [])

#: per line: the caption's phrases (words in each), and the words drawn in the italic serif
SHAPE = {
    "hook": ([2, 2, 3], [0, 3, 6]),
    "azaria": ([1, 3, 2, 2], [0, 7]),
    "drive": ([1, 3, 2, 2], [0, 6, 7]),
    "mail": ([1, 4, 2], [0, 6]),
    "chat": ([3, 2, 4], [0, 1, 2, 8]),
    "kolnoa": ([1, 3, 4], [0, 7]),
    "computers": ([1, 4, 2], [0, 5, 6]),
    "console": ([1, 2, 3, 2], [0, 7]),
    "close": ([2, 2, 3, 2], [0, 5, 6]),
}

lines = []
for ln in timing["lines"]:
    words = ln["say"].split()
    got = [w for w in heard if ln["start"] - 0.45 <= (w["start"] + w["end"]) / 2 <= ln["end"] + 0.2]
    if len(got) == len(words):
        spans = [[max(ln["start"], w["start"]), min(ln["end"] + 0.05, max(w["end"], w["start"] + 0.08))] for w in got]
        spans[0][0] = ln["start"]
    else:
        sys.stderr.write("line %s: heard %d words for %d written — spread by letters\n" % (ln["id"], len(got), len(words)))
        total, at, spans = sum(len(w) for w in words), ln["start"], []
        for w in words:
            d = (ln["end"] - ln["start"]) * len(w) / total
            spans.append([at, at + d])
            at += d
    phrases, hi = SHAPE[ln["id"]]
    assert sum(phrases) == len(words), (ln["id"], phrases, len(words))
    out, k = [], 0
    for n in phrases:
        out.append([{"w": words[i].strip(".,:"), "s": round(spans[i][0], 3), "e": round(spans[i][1], 3),
                     "hi": i in hi} for i in range(k, k + n)])
        k += n
    lines.append({"id": ln["id"], "start": ln["start"], "end": ln["end"], "phrases": out})

film = {"seconds": timing["seconds"], "lines": lines}
print("window.FILM = " + json.dumps(film, ensure_ascii=False, indent=1) + ";")
