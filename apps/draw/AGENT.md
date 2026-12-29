# Operating «ציור» (the `draw` app)

Images drawn and edited on the DGO's own machine — **no external API**. The engine is stable-diffusion.cpp's
Vulkan build (pinned), and the model is **FLUX.3 Image Klein Q4_K** with the **Qwen3-VL 4B**
text encoder and the FLUX.2 VAE: a 4-step distilled model that draws from words and **edits an image by an
instruction from up to 10 reference images**. It runs on the
machine's GPU when it has one, on its CPU when not. It answers at `http://draw:8080` on the DGO network, behind the
DGO's SSO at `draw.<domain>` / `/a/draw/`.

Taken onto the line for DGO-3811 (msg 7434): on the Dell, the herd's GPU machine.

## What it can do (`image.v1`, capability `image`)

```bash
POST /api/generate   {"prompt": "...", "width": 512, "height": 512, "steps": 4, "seed": -1}
POST /api/edit       multipart: prompt=<instruction>, images=<1–10 files> (the FIRST is the one that changes;
                     the rest lend a face, a product, a style), width/height, steps, seed
                     — or JSON {"prompt", "images": [base64…], …} (what `dgo draw edit` sends). Unless both sides
                     are asked, the size is the first image's own shape, long side DRAW_EDIT_SIDE (512); EXIF turn applied
                     → both: {"file": "...png", "url": "/images/...", "seconds": …, "mode", "refs", "device", "drive"}
GET  /api/images     the images drawn here, newest first, each with its prompt
GET  /api/status     ready?, weights, the device that draws (backend, gpu, devices), what is drawing now, the last one
GET  /images/<f>?w=320   a bounded copy for a chat message or a list
```

CLI: `./dgo draw generate <words…>`, `./dgo draw edit <img> [<ref2>…] -- <instruction…>`, `./dgo draw status`,
`./dgo draw images`. Every image is also filed into «קבצים» under `/ציור`.

## Azaria is the conversation

The app keeps no chat of its own. When a person asks Azaria for an image:

1. Turn the request into ONE precise English prompt (the encoder reads English best): subject, setting, light,
   style, what must stay. Hebrew text inside the image comes out poorly — say so, and offer to add it later.
2. A new image → `generate`. A change to an image they sent or one drawn before → `edit`, with that image FIRST,
   and the instruction saying what changes AND what stays («keep the face, the desk and the composition»).
   Up to 10 references: a person's photo + a product + a style sample.
3. Say the time before starting (below), and send the image back with `?w=` sized for the chat.
4. A miss: change the words or the seed and run again — the second try is the normal path.

## The device (engine.py)

`sd-cli --list-devices` names what the container can open. A discrete GPU (Vulkan `uma: 0`) takes the diffusion
model and the VAE, the text encoder stays on the CPU; an integrated GPU is never picked by itself; with no GPU it
is all CPU (`DRAW_BACKEND` overrides). `prepare` gives the container `/dev/dri` (`DRAW_DRI`) and a VRAM budget
(`DRAW_MAX_VRAM`, the card's size less 0.4 GiB) when the machine has a GPU.

On the GPU the weights stay on disk until the device takes them (`--mmap --params-backend disk`), so the RAM holds
only the text encoder: every placement that read the weights into RAM first was killed by its memory cap.

## Measured

| where | what | wall | notes |
|---|---|---|---|
| Dell, AMD Radeon R7 M265 (4 GiB, RADV), 2026-12-23 | generate 512×512, 4 steps | **6 min 10 s** cold | encoder ~2.5 min on the CPU, GPU load 74 s, sampling 4 × 30.6 s, VAE 41 s; peak 4.49 GiB |
| Dell, same | edit 512×512, 1 reference | **7 min 54 s** cold | the encoder also sees the image (129 s), sampling 4 × ~68 s (the reference doubles the tokens); peak 5.31 GiB — a 5.0 GiB cap killed it |
| examplen, CPU only, 2026-12-10 | generate 512×512, 4 steps | 169 s | sampling 120 s of it |

Most of a cold run is the 2.4 GB text encoder on the Dell's 2-core CPU — the next gain is keeping the engine loaded
between drawings (sd-server), not a faster card.

## Rules

- **A drawing is minutes.** Say the expected time before starting one, and never promise seconds.
  **One drawing at a time** — a second request gets `409`.
- **The card is shared.** On the Dell its ollama is given the same card (`OLLAMA_GPU_DEVICE`) and keeps a model
  on it for 10 minutes after a question. Before each run the app reads the card's own count of what is in use; when
  less than the budget is free it answers `409`, "the GPU is held by another app", and runs nothing — say so and try
  again in a few minutes (`/api/status` → `card.held_by_another`).
- **The weights are data, not code**: `models.yaml` names each file, URL and size; `fetch_models.py` fetches a
  missing one at start into `data/draw/models`; `/api/status` names what is missing.
- **Images live in `data/draw/images`**, each beside a `.txt` with its prompt; they are kept on uninstall.
- **Memory**: the cap is 6g, sized for the Dell's GPU path (an edit peaked at 5.38 GiB through the app). A machine
  with no GPU holds every weight in RAM and needs ~10g: there `prepare` writes `DRAW_MEMORY=10g` (from 12 GiB of RAM; an operator's value is kept), and a drawing at 6g is killed and answers 500. On the Dell that means `prepare` never ran (no `DRAW_DRI`):
  `/api/status` saying `"backend": "cpu"` there is the thing to fix, not the cap.

## Traps

- **`--cfg-scale 1.0` is not a typo.** A distilled model carries its guidance in the weights.
- The VAE is FLUX.2's, 32-channel: a FLUX.1 VAE (16-channel) loads and then produces noise-soup.
- On the Dell the host's own user cannot open `/dev/dri` (root:render 660): `ggml_vulkan: No devices found` from a
  shell there is the permission, not the card. The container runs as root.
- The first start downloads 5.8GB, so the container's health grace is 30 minutes on purpose.
- A run that dies leaves no image; the app answers `500` with the engine log's tail rather than a silent success.
