# «היי עזריה» — the phone's keyword detector, and how it was measured (DGO-4180)

The detector is [`app/.../Kws.java`](../app/src/main/java/il/co/digitaloffice/app/Kws.java): plain Java, no library, no
key, no cloud. [`WakeService`](../app/src/main/java/il/co/digitaloffice/app/WakeService.java) runs it over the
microphone while the owner keeps «היי עזריה» on (the «הטלפון» screen), and opens Azaria listening when it hears
the phrase. This folder is everything needed to rebuild its examples and measure it again. None of it goes into the
APK.

## What it learns from

`app/src/main/assets/kws/pos-<voice>-<i>-<speed>.wav` holds 60 clips: the DGO's four Hebrew voices (adam, daniel,
lily, noa, BlueTTS2.5) × five phrasings («היי עזריה», «היי, עזריה», «הי עזריה», «!», «?») × three speeds (0.9, 1.0,
1.15). Together they are 1.5 MB. [`kw.py`](kw.py) makes them, and 60 look-alikes (`neg-*`) besides. To these the phone
adds the owner's own takes, once he records them (the row «הקול שלך», three is enough).

## How it was measured

[`KwsEval.java`](KwsEval.java) runs the APK's own `Kws.java` on a computer's JVM. Each test clip is padded with
0.5 s of hiss and, optionally, mixed with white noise at an SNR. For every clip it records the lowest score and every
dip under a ceiling. [`score.py`](score.py) turns those into detections and false accepts. A detection is a phrase
whose score fell under the threshold. A false accept is a dip under it in anything else; dips within the 1.5 s
refractory count once. Negatives:

- the 60 look-alikes, every voice;
- **FLEURS Hebrew** (`google/fleurs`, he_il test split, 400 read sentences, **1.04 h**), converted with
  [`pcm16.py`](pcm16.py).

Two setups, each **leave one voice out** (four folds, so 4 × 1.04 = 4.16 h of speech heard):

- **a stranger**: the detector learns the other three voices (45 examples) and hears the fourth;
- **the owner**: the same, plus three takes of the fourth voice («היי עזריה» at three speeds). It is then tested on
  its other phrasings. This is the phone after «הקול שלך» — with a DGO voice standing in for him: no person's
  voice was measured.

Each clip is heard by a fresh detector. `KwsEval … stream` instead feeds one detector every clip in a row, in a
shuffled order, with 0.3–2.0 s of hiss between them, as the phone's hears all day: what the detector keeps from one
phrase to the next (the room's level and noise, the cepstral mean, a half-match) is then measured too.

Measured 2026-12-24 on the Dell (i7-5500U), threshold 4.4 (`WakeService.THRESHOLD`: the highest with no false
accept in the 4.16 h — picked on the same speech it is reported on, so the 0 is not a held-out figure):

| setup | quiet room: heard | false accepts / hour of speech | look-alikes taken |
|---|---|---|---|
| the owner (3 takes) | **87.5 %** (42/48) | **0** | 10.4 % |
| a stranger | 38.3 % (23/60) | 0 | 10.8 % |
| the owner, one detector all along (`stream`) | **81.2 %** (39/48) | **0.72** (3 in 4.16 h) | 7.5 % |
| a stranger, one detector all along | 26.7 % (16/60) | 0.24 (1) | 8.8 % |

- **One detector all along is the phone's case, and it is worse.** What it keeps between phrases costs six points
  for the owner and brings false accepts back: under one an hour of speech that never stops, at the same 4.4 (at
  4.3: 77.1 % and 0.24). A phone in a room hears far less speech than that; and a wake by the phrase waits three
  seconds, with «ביטול», before anything it heard is sent.

- **Look-alikes the owner's setup took for the phrase** (of 16 each): «עזריה» alone 11; «היי עזרי» 5; «הי ערירי» 5;
  «היי עזרה» 3; «הי זה רק אני» 1. The ten others: 0.
- **Men's and women's voices.** The men's voices are heard from each other's examples. The women's voices, as
  strangers, are not heard even from each other's. The examples match a voice, not a language model: this is why
  the owner's takes matter.
- **Noise.** With white noise at 20 dB SNR, almost nothing is heard at 4.4. The owner, at threshold 5.6, is heard
  10.4 % (0 false accepts); a stranger, at 5.8, 8.3 % (0.5 an hour). Before the per-band noise subtraction a
  stranger was 0 % at any threshold that kept false accepts under one an hour. The detector is for a room where one
  speaks to the phone, not for the street: there, a long press of the side key opens Azaria the same way.
- **Processor.** 2.5 % of one i7-5500U core (the thread's own CPU time) with 48 examples while speech never stops
  (FLEURS: the matching ran on 76 % of frames). In a quiet room the matching sleeps: only each 10 ms's loudness is
  measured, and one frame in eight updates the noise. On the phone the «היי עזריה» row shows the share measured
  there, over every hour it listened.
- **What is not measured here:** a real phone's battery. The microphone and the processor stay awake while it
  listens, and that costs more than the arithmetic. Android keeps its low-power hotword chip for the phone's own
  system apps (MANAGE_HOTWORD_DETECTION, CAPTURE_AUDIO_HOTWORD), so an app listens the ordinary way.

## Again, from scratch

1. **The clips.** In BlueTTS's folder (`codeload.github.com/maxmelichov/BlueTTS`, main), with
   `hf download notmax123/BlueTTS2.5-onnx --local-dir onnx_models` and RenikudPlus (`notmax123/RenikudPlus`), in
   `python:3.12-slim` (about 3 GB of memory): `RK=… OUT=out python kw.py`. That is ~1 s a clip on a laptop.
2. **The negatives.** FLEURS he_il test WAVs → `python3 pcm16.py <in> <out>`.
3. **One fold.** `javac -d cls ../app/src/main/java/il/co/digitaloffice/app/Kws.java KwsEval.java`, then
   `java -cp cls il.co.digitaloffice.app.KwsEval <examples.txt> <tests.txt> runs/<voice>-<snr>.tsv <snr|none> 12`.
   `examples.txt` and `tests.txt` hold one WAV path a line.
4. **Score.** `python3 score.py runs out/index.json`. It prints detection, false accepts an hour and look-alikes at
   each threshold, the pick, and the phrases missed.
