# «קולנוע» — what was downloaded, from where, pinned (msg 4507, BINA-33)

Approval: Shlomi, msg 4507 («מאשר הורדות», 2026-12-01 00:32Z), for **items 1–10 of data/x4435/report.md §5, path 1
only**. Items 11 (SDXL) and 12 (qwen3:8b) and every path 2/3 download are NOT approved and were not fetched.
Fetched 2026-12-01 01:10–01:20Z. Every model file is checked against the sha256 its host publishes (HF LFS); the one
tarball without a published hash (whisper.cpp) is pinned by the hash measured here, in the Dockerfile (`ADD --checksum`).

Where things live:
- images: `digital-office-kolnoa-audio:latest` (2.44 GB) and `digital-office-kolnoa-render:latest` (1.51 GB), built
  with `./scripts/dc build` from `images/audio` and `images/render` (profile `studio`; never started by an `up`).
- weights: `data/kolnoa/models/` (4.9 GB), mounted read-only at run time into the audio container (`--network none`).
- reference library: `data/kolnoa/vendor/OpenMontage-2e003e65/` (93 MB) — read only, never executed.

## The list (x4435 §5 path 1)

| # | item | version / pin | source | size | sha256 | licence (checked) |
|---|---|---|---|---|---|---|
| 1 | OpenMontage | commit `2e003e65fa99a0f329478a2c1cdcf26bc481933a` (2026-11-16, the last commit on 16.11) | codeload.github.com/OpenMontageInc/OpenMontage | 76.2 MB tar.gz → 93 MB | tar.gz `51babb68…a8ab1a16c8` | AGPL-3.0 (LICENSE) |
| 2 | HyperFrames | `hyperframes@0.10.4` (npm, `--ignore-scripts`) + 75 npm dependencies | registry.npmjs.org (repo github.com/heygen-com/hyperframes) | 124 MB installed | npm integrity `sha512-g8GQ7k/bzrSu…kXQsQ==` | Apache-2.0; deps: 55 MIT, 8 Apache-2.0, 6 ISC, 2 BSD-3, 1 0BSD, 1 CC0, 2 LGPL-3.0 (sharp/libvips, dynamically linked) |
| 3 | Node 22 LTS | `node:22-slim` v22.23.5, already on this machine (`sha256:be979e55…debd6eb`) | the official node image | 227 MB (not re-downloaded) | — | MIT |
| 4 | Chatterbox Multilingual | `chatterbox-tts==0.1.7` (wheel `83782500…a4eb113c`), `--no-deps`; weights HF `ResembleAI/chatterbox` rev `5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18` | pypi.org; huggingface.co/ResembleAI | 3.21 GB weights | see below | MIT (code and model card) |
| 5 | PyTorch CPU | `torch==2.6.0+cpu` (178.6 MB wheel), `torchaudio==2.6.0+cpu` | download.pytorch.org/whl/cpu | ≈ 0.75 GB installed | pip-verified | BSD-3-Clause |
| 6 | phonikud (niqqud only) | `phonikud==0.4.1`, `phonikud-onnx==1.0.6`; model HF `Phonikud/phonikud-onnx` rev `b806189f…a2` `phonikud-1.0.int8.onnx`; its tokenizer `tokenizer.json` from HF `dicta-il/dictabert-large-char-menaked` rev `4dfc20b9…a062` (the model phonikud is built on; phonikud-onnx loads it by name) | pypi.org; huggingface.co/Phonikud, huggingface.co/dicta-il | 308 MB + 18 KB | `113afb58…a400dd62`; tokenizer `8e62e3b4…69140ba` | phonikud code CC-BY-4.0 (github.com/phonikud/phonikud LICENSE: commercial use allowed, **attribution with a link to the Phonikud project required**); phonikud-onnx model MIT (model card); dicta tokenizer CC-BY-4.0. The phonikud TTS voices/datasets (non-commercial) are NOT used. |
| 7 | ACE-Step 1.5 | code pin `ACE-Music/ACE-Step-1.5` @ `ca1e85fe9430179831e6bc6be790c332190a3866`; weights HF `ACE-Music/Ace-Step1.5` rev `19671f40…` | — | **not downloaded** | — | MIT. **Does not fit memory on this machine's CPU:** the 2B turbo DiT alone is 4.79 GB (bf16), with the Qwen3-Embedding text encoder 1.19 GB and the VAE 0.34 GB ≈ 6.3 GB of weights before activations (10.1 GB with the 1.7B LM), above both the 6 GB audio cap and the ≈ 2–3 GB this machine has available. Its own docs list CPU as supported only with offload from a GPU tier. Music is FluidSynth (item 8) instead. |
| 8 | FluidSynth + soundfont | `fluidsynth 2.4.4+dfsg-1+deb13u3`; soundfont `fluid-soundfont-gm 3.1-5.3` (FluidR3_GM.sf2, 148 MB) | deb.debian.org (trixie) | ≈ 180 MB | Debian-signed | FluidSynth LGPL-2.1+; FluidR3_GM **MIT** («I hereby release Fluid under the MIT license», Debian copyright) — commercial OK |
| 9 | whisper.cpp + large-v3-turbo | tag `v1.9.6` = commit `96ec4d9823e9d0211944172da35f9f29134af990` (built here: `whisper-cli`, `whisper-quantize`, AVX2/F16C, static); model HF `ggerganov/whisper.cpp` rev `5359861c…58b1` `ggml-large-v3-turbo.bin` | github.com/ggml-org/whisper.cpp; huggingface.co/ggerganov | 10.1 MB source; 1.62 GB model | source tar.gz `7ab15dc8…780738e0b445`; model `1fc70f77…e2bc69` | MIT (code and weights) |
| 10 | melt | `melt 7.12.0-1+deb12u1` (MLT) | deb.debian.org (bookworm, in kolnoa-render) | ≈ 50 MB with libmlt | Debian-signed | LGPL-2.1+ |

Also from Debian, as the brief's deliverable 1 names them: `ffmpeg 7:5.1.9-0+deb12u1` (render), `ffmpeg 7:7.1.5-0+deb13u1`
(audio), `chromium 156.0.8078.114-1~deb12u1` (HyperFrames' browser: puppeteer is never allowed to fetch its own; a test
render ran offline with it), build-essential + cmake (whisper build stage only, not in the final image). Base images
already on the machine, not pulled: `node:22-slim`, `python:3.12-slim` (`sha256:5e2bdb1b…4fa5b`).

### Chatterbox weight files (only what `ChatterboxMultilingualTTS` loads)

| file | bytes | sha256 |
|---|---|---|
| t3_mtl23ls_v2.safetensors | 2,143,989,752 | b1237586127ce98e7800a68e49938eb5092846862aabcb6e17b2fda7889a6c75 |
| s3gen.pt | 1,057,165,844 | 9b9ff07e60b20c136e2b1b3d7563a24604e8d2c4c267888d1ee929dd0151d2a3 |
| ve.pt | 5,698,626 | 4b16d836bc598509860f6fa068165a8bb5e9ac84f05582dfcf278a5a372879f1 |
| conds.pt (the built-in voice — the only voice used) | 107,374 | 6552d70568833628ba019c6b03459e77fe71ca197d5c560cef9411bee9d87f4e |
| grapheme_mtl_merged_expanded_v1.json | 69,989 | 69632f47220a788a52ce2661d096453c5655e9bf25289d89a8d832c46ee07dbf (measured) |
| Cangjie5_TC.json | 1,920,163 | 7073fd9de919443ae88e0bd2449917a65fe54898a4413ed1edcc4b67f28bce8c (measured) |

### pip, exactly as installed in kolnoa-audio (`/usr/share/doc/kolnoa-audio-freeze.txt` in the image)

chatterbox-tts's own requirements minus `gradio` (UI), `pykakasi` (Japanese) and `spacy-pkuseg` (Chinese), at the
versions it pins: `images/audio/requirements.txt`. Resolved set (pypi.org): numpy 1.26.4, librosa 0.11.0, s3tokenizer
0.3.0, transformers 5.2.0, tokenizers 0.22.2, huggingface_hub 1.33.0, diffusers 0.29.0, resemble-perth 1.0.1, conformer
0.3.2, safetensors 0.5.3, pyloudnorm 0.2.0, omegaconf 2.4.0, soundfile 0.13.1, einops 0.8.2, onnxruntime 1.32.0, onnx
1.23.2, scipy 1.17.1, numba 0.68.1, scikit-learn 1.9.1 and their small dependencies. Licences: MIT/BSD/Apache/ISC/PSF,
plus LGPL (num2words, soxr — Python libraries, used unmodified). No non-commercial licence among them.

## Not downloaded (and why)

- ACE-Step 1.5 weights — memory (above). The code pin is recorded so it can be fetched on a machine that fits it.
- OpenMontage's own components (0.5–1 GB: Remotion, providers) — it is a reference library here, not executed.
- `dicta-onnx` (Chatterbox's own optional Hebrew diacritizer) — phonikud-onnx does that job (approved item 6); with
  dicta-onnx absent Chatterbox logs a warning and uses the niqqud already in the text.
- Items 11–12 and paths 2/3 — not approved.
