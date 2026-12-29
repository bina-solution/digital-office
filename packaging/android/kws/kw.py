"""«היי עזריה» in the DGO's own Hebrew voices, and look-alike phrases, as 16 kHz mono 16-bit clips (DGO-4180).

The voices are the DGO's (the ones the DGO speaks with: BlueTTS2.5's adam, daniel, lily, noa — on BlueTTS's main
branch since BlueV3 they are voices/v2, with the notmax123/BlueTTS2.5-onnx bundle and RenikudPlus for vowels).
Run inside python:3.12-slim with BlueTTS installed (pip install -e ./BlueTTS scipy soundfile) from its folder:

    RK=<renikud .onnx> OUT=<dir> python kw.py

pos-<voice>-<i>-<speed>.wav are the examples the APK learns (app/src/main/assets/kws); neg-*.wav are what it must
not take for the phrase (README.md). index.json lists every clip with its text.
"""
import gc, inspect, json, os, time
from math import gcd

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from blue_onnx import BlueTTS

OUT = os.environ.get("OUT", "out")
RK = os.environ["RK"]
os.makedirs(OUT, exist_ok=True)
POS = ["היי עזריה", "היי, עזריה", "הי עזריה", "היי עזריה!", "היי עזריה?"]
NEG = ["היי עזרה", "היי זהירה", "עזריאל", "היי עזרי", "הי ערירי", "עזריה", "היי", "אני צריך עזרה", "הי זה רק אני",
       "תעביר לי את הקובץ", "מה השעה עכשיו", "היי מה נשמע", "יהיה בסדר", "הזמנה חדשה", "עוזר דיגיטלי"]
speeds = [0.9, 1.0, 1.15] if "speed" in inspect.signature(BlueTTS.synthesize).parameters else [None]
VD = "voices/v2" if os.path.isdir("voices/v2") else "voices"
voices = sorted(f[:-5] for f in os.listdir(VD) if f.endswith(".json"))
rows = []
for v in voices:
    tts = None
    gc.collect()                      # one voice's model at a time: the whole set does not fit a small machine
    tts = BlueTTS(onnx_dir="onnx_models", style_json=f"{VD}/{v}.json", renikud_path=RK)
    for kind, lines in (("pos", POS), ("neg", NEG)):
        for i, text in enumerate(lines):
            for sp in (speeds if kind == "pos" else [None]):
                t0 = time.time()
                s, sr = tts.synthesize(text, lang="he", **({"speed": sp} if sp else {}))
                y = np.asarray(s, dtype=np.float32).reshape(-1)
                # the voice alone: trimmed where it is 35 dB under its loudest 10 ms
                fr = max(1, sr // 100)
                e = np.array([np.sqrt(np.mean(y[j:j + fr] ** 2) + 1e-12) for j in range(0, len(y), fr)])
                on = np.where(20 * np.log10(e / e.max()) > -35)[0]
                y = y[on[0] * fr:(on[-1] + 1) * fr] if len(on) else y
                g = gcd(16000, sr)
                y = resample_poly(y, 16000 // g, sr // g).astype(np.float32)
                y = y / max(1e-6, float(np.max(np.abs(y)))) * 0.7
                name = f"{kind}-{v}-{i}-{int((sp or 1) * 100)}.wav"
                sf.write(f"{OUT}/{name}", y, 16000, subtype="PCM_16")
                rows.append({"file": name, "kind": kind, "voice": v, "text": text, "speed": sp,
                             "sec": round(len(y) / 16000, 2), "took": round(time.time() - t0, 2)})
                print(name, rows[-1]["sec"], "s", flush=True)
json.dump(rows, open(f"{OUT}/index.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("done", len(rows))
