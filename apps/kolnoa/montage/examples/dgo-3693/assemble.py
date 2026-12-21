"""DGO-3693 — lay the rendered lines (line-<i>.wav, from voice.py) on one track with the film's pacing, and
write the bed whose hits land on the cuts. No synthesis here: seconds, not minutes.

  python assemble.py [GAP seconds between lines] [TAIL seconds]
"""
import json
import sys

import numpy as np
import soundfile as sf

sys.path.insert(0, "/work/dgo-3693")
import voice

HERE, SR = voice.HERE, voice.SR
GAP = float(sys.argv[1]) if len(sys.argv) > 1 else 0.9
TAIL = float(sys.argv[2]) if len(sys.argv) > 2 else 2.4
LEAD = 0.5

lines = json.load(open(HERE + "/lines.json", encoding="utf-8"))
track, timing, pos = [np.zeros(int(LEAD * SR), dtype=np.float32)], [], LEAD
for i, ln in enumerate(lines):
    y, sr = sf.read("%s/line-%d.wav" % (HERE, i), dtype="float32")
    assert sr == SR, sr
    dur = len(y) / SR
    timing.append({"i": i, "id": ln["id"], "say": ln["say"], "start": round(pos, 3), "end": round(pos + dur, 3)})
    last = i == len(lines) - 1
    track += [y, np.zeros(int((TAIL if last else GAP) * SR), dtype=np.float32)]
    pos += dur + (TAIL if last else GAP)
out = np.concatenate(track)
total = round(len(out) / SR, 3)
sf.write(HERE + "/narration.wav", out, SR)
json.dump({"sr": SR, "seconds": total, "gap": GAP, "lines": timing},
          open(HERE + "/timing.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
voice.bed(total, [ln["start"] for ln in timing])
print(json.dumps({"seconds": total, "lines": [[ln["id"], ln["start"], ln["end"]] for ln in timing]}))
