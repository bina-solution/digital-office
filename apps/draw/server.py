"""draw — «ציור»: images drawn and edited on the DGO's own machine.

Started on examplen (GEN-18, office/examplen f52eb9d8…986e71e8): stable-diffusion.cpp around FLUX.3 Image Klein in GGUF,
a 4-step distilled model. Taken onto the line for DGO-3811 with two additions the owner asked for (msg 7434):
the machine's GPU draws when it has one (engine.py says which device), and an image is EDITED from up to ten
reference images by an instruction — FLUX.3 Image Klein's own edit, the local counterpart of Nano Banana's
multi-reference editing. Azaria is the conversation around it: she plans the request and calls these routes
(AGENT.md); the app keeps no chat of its own.

One drawing at a time: the engine computes on every thread and all the GPU memory it is given, and two runs at
once would each be twice as slow and twice the memory, so the app answers 409 rather than start a second. It
never reaches the internet at run time; the weights are fetched once at start (fetch_models.py, models.yaml).
"""
from __future__ import annotations

import asyncio
import base64
import io
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import urllib.error
import urllib.parse
import urllib.request

import yaml
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import engine

SD = Path(os.environ.get("DRAW_SD", "/opt/sd/sd-cli"))
APP = Path(__file__).resolve().parent
MODELS = Path(os.environ.get("DRAW_MODELS", "/data/models"))
IMAGES = Path(os.environ.get("DRAW_IMAGES", "/data/images"))
THUMBS = IMAGES / ".thumbs"
THREADS = int(os.environ.get("DRAW_THREADS", "3"))
TIMEOUT = int(os.environ.get("DRAW_TIMEOUT", "3600"))
BACKEND_OVERRIDE = os.environ.get("DRAW_BACKEND", "")
MAX_VRAM = os.environ.get("DRAW_MAX_VRAM", "")
DRM = os.environ.get("DRAW_DRM", "/sys/class/drm")    # where the card says how much of it is in use
MAX_REF_BYTES = 20 * 2**20
EDIT_SIDE = int(os.environ.get("DRAW_EDIT_SIDE", "512"))

DRIVE = os.environ.get("DRAW_DRIVE", "http://drive:8975")
DRIVE_FOLDER = os.environ.get("DRAW_DRIVE_FOLDER", "/ציור")

MODELS_YAML = APP / "models.yaml"
BY_ROLE = {m["role"]: m for m in (yaml.safe_load(MODELS_YAML.read_text(encoding="utf-8"))["models"])}
FILES = {role: m["file"] for role, m in BY_ROLE.items()}

app = FastAPI(title="ציור", docs_url=None, redoc_url=None)

# the screen's own styles and script: a relative path, because the console serves the app under
# /a/draw/ and a leading slash would leave it
app.mount("/static", StaticFiles(directory=str(APP / "static")), name="static")

# One drawing at a time, and the status says what the one is.
LOCK = asyncio.Lock()
STATE: dict = {"started_at": 0, "mode": "", "prompt": "", "size": "", "steps": 0, "refs": 0, "order": "", "last": None}

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}\.png$")


def list_devices() -> list[dict]:
    """What the container can draw on, read once from the engine itself."""
    try:
        p = subprocess.run([str(SD), "--list-devices"], capture_output=True, text=True, timeout=60)
        return engine.parse_devices((p.stdout or "") + "\n" + (p.stderr or ""))
    except (OSError, subprocess.TimeoutExpired):
        return []


DEVICES = list_devices()
BACKEND, GPU = engine.choose_backend(DEVICES, BACKEND_OVERRIDE)
GPU_VENDOR = engine.vendor(GPU["description"]) if GPU else ""    # which card's /sys count is this app's


class Ask(BaseModel):
    """What a caller asks for. Everything has a default that produces an image."""

    prompt: str = Field(..., min_length=2, max_length=1200)
    width: int = Field(512, ge=256, le=1024)
    height: int = Field(512, ge=256, le=1024)
    steps: int = Field(4, ge=1, le=12)
    seed: int = Field(-1, ge=-1)
    # the caller's own mark, given back in /api/status: a drawing is minutes, so a door on the way may cut the answer,
    # and the one who asked must know its own drawing from another's (the screen does, static/app.js)
    order: str = Field("", max_length=64)


def weights() -> list[dict]:
    """Each declared file, whether it is here and its size — the honest answer, read off the disk."""
    out = []
    for m in BY_ROLE.values():
        p = MODELS / m["file"]
        size = p.stat().st_size if p.exists() else 0
        out.append({"file": m["file"], "role": m["role"], "bytes": size,
                    "expected": m["bytes"], "present": size == m["bytes"]})
    return out


def ready() -> bool:
    return all(w["present"] for w in weights())


def run(ask: Ask, out: Path, refs: list[Path]) -> tuple[bool, str, float]:
    """One drawing, synchronously (the caller runs it in a thread). Returns (ok, log tail, seconds)."""
    seed = ask.seed if ask.seed >= 0 else int(time.time()) % 2_147_483_647
    cmd = engine.command(SD, MODELS, FILES, prompt=ask.prompt, width=ask.width, height=ask.height,
                         steps=ask.steps, seed=seed, threads=THREADS, backend=BACKEND, out=out,
                         refs=refs, max_vram=MAX_VRAM)
    started = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, f"sd-cli did not finish inside {TIMEOUT}s", time.time() - started
    tail = "\n".join((p.stdout or "").strip().splitlines()[-12:] + (p.stderr or "").strip().splitlines()[-6:])
    return out.exists() and p.returncode == 0, tail, time.time() - started


def publish(name: str, prompt: str) -> dict:
    """Put the drawing into «קבצים» under DRAW_DRIVE_FOLDER, so it is a file of the office and not only
    pixels inside this app's folder. Best effort by design: a drive that is off (or that this office
    does not run) must not lose the drawing — it stays on disk here, and the answer says so."""
    path = f"{DRIVE_FOLDER.rstrip('/')}/{name}"
    url = f"{DRIVE}/api/fs/content?path={urllib.parse.quote(path)}&mode=replace"
    try:
        with open(IMAGES / name, "rb") as f:
            req = urllib.request.Request(url, data=f.read(), method="PUT",
                                         headers={"Content-Type": "image/png"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return {"path": path, "ok": r.status < 400}
    except urllib.error.HTTPError as e:                      # the drive's own words: no connection, no such folder
        return {"path": path, "ok": False, "error": engine.refusal(e.code, e.reason, e.read)}
    except Exception as e:                                   # noqa: BLE001 — a drive is never fatal
        return {"path": path, "ok": False, "error": str(e)[:200]}


def busy() -> None:
    """409 while this app draws, or while another app holds the card this one draws on (engine.card_held)."""
    if LOCK.locked():
        raise HTTPException(409, "another drawing is running — a drawing is minutes, not seconds")
    held = engine.card_held(engine.card_memory(DRM, GPU_VENDOR), MAX_VRAM) if GPU else None
    if held is not None:
        raise HTTPException(409, f"the GPU is held by another app ({held} GiB of it; a language model keeps it "
                                 "for minutes after a question) — try again in a few minutes")


async def draw(ask: Ask, mode: str, refs: list[Path]) -> dict:
    if not ready():
        raise HTTPException(503, "the weights are not all here yet — /api/status names the missing file")
    busy()
    IMAGES.mkdir(parents=True, exist_ok=True)
    out = IMAGES / f"{time.strftime('%Y%m%d-%H%M%S')}-{abs(hash(ask.prompt)) % 10_000:04d}.png"
    async with LOCK:
        STATE.update(started_at=time.time(), mode=mode, prompt=ask.prompt[:200], refs=len(refs), order=ask.order,
                     size=f"{engine.grid(ask.width)}x{engine.grid(ask.height)}", steps=ask.steps)
        ok, log, seconds = await asyncio.to_thread(run, ask, out, refs)
        STATE["last"] = {"file": out.name if ok else None, "seconds": round(seconds, 1), "mode": mode, "order": ask.order,
                         "at": int(time.time()), "ok": ok, "device": GPU["description"] if GPU else "CPU"}
        if not ok:
            raise HTTPException(500, {"error": "the engine did not write an image", "log": log[-1500:]})
    out.with_suffix(".txt").write_text(ask.prompt, encoding="utf-8")
    filed = publish(out.name, ask.prompt)
    return {"file": out.name, "url": f"/images/{out.name}", "seconds": round(seconds, 1), "mode": mode,
            "width": engine.grid(ask.width), "height": engine.grid(ask.height), "steps": ask.steps,
            "refs": len(refs), "device": GPU["description"] if GPU else "CPU", "drive": filed}


@app.get("/healthz")
@app.get("/health")    # examplen's address, kept for one release: a DGO that renders the new probe before it rebuilds
def health():
    # healthy when it answers: a missing weight is said in /api/status, and an office without a
    # 6GB download yet is not a broken app (the screen says what it is waiting for)
    return {"status": "ok", "ready": ready()}


@app.get("/api/status")
def status():
    card = engine.card_memory(DRM, GPU_VENDOR) if GPU else None
    return {"ready": ready(), "weights": weights(), "threads": THREADS,
            "backend": BACKEND, "gpu": GPU, "devices": DEVICES, "max_refs": engine.MAX_REFS,
            # while this app draws, the card is full of its own run, not held by another
            "card": {"total_gib": round(card[0] / engine.GIB, 2), "used_gib": round(card[1] / engine.GIB, 2),
                     "held_by_another": None if LOCK.locked() else engine.card_held(card, MAX_VRAM)}
                    if card else None,
            "busy": LOCK.locked(), "drawing": dict(STATE) if LOCK.locked() else None,
            "last": STATE["last"], "count": len(list(IMAGES.glob("*.png"))) if IMAGES.is_dir() else 0}


@app.get("/api/images")
def images():
    if not IMAGES.is_dir():
        return {"images": []}
    rows = []
    for p in sorted(IMAGES.glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True)[:50]:
        rows.append({"file": p.name, "url": f"/images/{p.name}", "bytes": p.stat().st_size,
                     "at": int(p.stat().st_mtime),
                     "prompt": (p.with_suffix(".txt").read_text(encoding="utf-8")
                                if p.with_suffix(".txt").exists() else "")})
    return {"images": rows}


@app.post("/api/generate")
async def generate(ask: Ask):
    return await draw(ask, "generate", [])


def _int(v, name: str, lo: int, hi: int, default: int) -> int:
    if v in (None, ""):
        return default
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{name} is not a whole number") from None
    if not lo <= n <= hi:
        raise HTTPException(422, f"{name} must be {lo}–{hi}")
    return n


@app.post("/api/edit")
async def edit(request: Request):
    """An image edited by an instruction, from 1–10 reference images (the first is the one being changed;
    the rest lend a face, a product, a style).

    Two bodies, one route: multipart (`prompt`, `images` files — the screen, any HTTP caller) or JSON
    (`{"prompt", "images": [base64…]}` — what `dgo draw edit` sends, because the DGO's reader, scripts/remote.py,
    carries a body as text). Unless both sides are asked, the size is the first image's own shape scaled so its
    long side is DRAW_EDIT_SIDE (512: the size an edit was measured at on the Dell, 5.31 GiB of the 6g cap)."""
    busy()                             # before anything is read: a second edit must not decode beside the first
    if request.headers.get("content-type", "").lower().startswith("application/json"):
        try:
            body = await request.json()
            blobs = [base64.b64decode(b, validate=True) for b in (body.get("images") or [])]
        except Exception as e:                               # noqa: BLE001 — a bad body is the caller's
            raise HTTPException(422, f"not a JSON body with base64 images ({e})") from e
        get = body.get
    else:
        form = await request.form()
        blobs = [await f.read() for f in form.getlist("images") if hasattr(f, "read")]
        get = form.get
    prompt = str(get("prompt") or "").strip()
    if not 2 <= len(prompt) <= 1200:
        raise HTTPException(422, "say what to change (2–1200 characters)")
    if not 1 <= len(blobs) <= engine.MAX_REFS:
        raise HTTPException(422, f"between 1 and {engine.MAX_REFS} reference images")
    width, height = _int(get("width"), "width", 0, 1024, 0), _int(get("height"), "height", 0, 1024, 0)
    steps, seed = _int(get("steps"), "steps", 1, 12, 4), _int(get("seed"), "seed", -1, 2**31 - 1, -1)
    from PIL import Image, ImageOps
    tmp = Path(tempfile.mkdtemp(prefix="draw-refs-"))
    try:
        refs = []
        for i, data in enumerate(blobs):
            if not data or len(data) > MAX_REF_BYTES:
                raise HTTPException(422, f"reference {i + 1} is empty or over {MAX_REF_BYTES // 2**20} MB")
            p = tmp / f"ref-{i:02d}.png"
            try:
                with Image.open(io.BytesIO(data)) as im:
                    # a phone's portrait photo is stored on its side with an EXIF turn: apply it first
                    im = ImageOps.exif_transpose(im)
                    im.convert("RGB").save(p)
                    if i == 0 and not (width and height):
                        width, height = engine.fit(im.width, im.height, EDIT_SIDE)
            except HTTPException:
                raise
            except Exception as e:                           # noqa: BLE001 — a bad upload is the caller's
                raise HTTPException(422, f"reference {i + 1} is not an image ({e})") from e
            refs.append(p)
        ask = Ask(prompt=prompt, width=max(256, width), height=max(256, height), steps=steps, seed=seed,
                  order=str(get("order") or "")[:64])
        return await draw(ask, "edit", refs)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.get("/images/{name}")
def image(name: str, w: int = Query(0, ge=0, le=2048)):
    """The drawing. `?w=320` answers a bounded copy — what a chat message or a list wants, instead of
    a 512px (or 1024px) square that a phone then has to shrink or crop. Cached beside the original.
    """
    if not NAME_RE.match(name):
        raise HTTPException(404, "no such image")
    p = IMAGES / name
    if not p.exists():
        raise HTTPException(404, "no such image")
    if not w:
        return FileResponse(p, media_type="image/png")
    from PIL import Image
    THUMBS.mkdir(parents=True, exist_ok=True)
    thumb = THUMBS / f"{p.stem}-w{w}.png"
    if not thumb.exists():
        with Image.open(p) as im:
            ratio = w / im.width
            im.resize((w, max(1, round(im.height * ratio))), Image.LANCZOS).save(thumb, optimize=True)
    return FileResponse(thumb, media_type="image/png")


@app.get("/manifest")
def manifest():
    return {"app": "draw", "interface": "image.v1",
            "ops": ["generate", "edit", "images", "status"], "endpoint": "http://draw:8080"}


@app.get("/", response_class=HTMLResponse)
def index():
    return (APP / "static" / "index.html").read_text(encoding="utf-8")
