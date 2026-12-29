"""comfyui — the recipes screen, and ComfyUI behind it only while somebody uses it (DGO-3696, the owner's msgs 5984, 8673).

A phone gets a list, a short form and a result; a computer gets the same and ComfyUI's own node editor under graph/.
ComfyUI holds about half a gigabyte doing nothing, so this process starts it for a job or an open editor and ends it
after IDLE_S without either. One job at a time, a short line behind it. Nothing here reaches the internet: ComfyUI runs
--offline, with no custom nodes, and its models are in the image.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import secrets
import shutil
import sys
import time
import urllib.parse
from pathlib import Path

import aiohttp
import yarl
from aiohttp import web

import recipes

APP = Path(__file__).resolve().parent
DATA = Path(os.environ.get("COMFYUI_DATA", "/data"))
IMAGES, INPUT, THUMBS = DATA / "output", DATA / "input", DATA / "thumbs"
COMFY = os.environ.get("COMFYUI_HOME", "/opt/comfy")
ENGINE = os.environ.get("COMFYUI_ENGINE", "http://127.0.0.1:8188")
IDLE_S = int(os.environ.get("COMFYUI_IDLE_SECONDS", "300"))
JOB_S = int(os.environ.get("COMFYUI_JOB_SECONDS", "1200"))
START_S = 240
WAITING_JOBS = 4
MAX_BYTES = 25 * 2**20
DRIVE = os.environ.get("COMFYUI_DRIVE", "http://drive:8975").rstrip("/")
DRIVE_FOLDER = os.environ.get("COMFYUI_DRIVE_FOLDER", "/ציור")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,80}\.png$")
HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade", "te", "trailer", "proxy-authorization",
       "proxy-authenticate", "content-length", "host", "origin", "referer", "cookie", "authorization", "accept-encoding"}


def say(*words) -> None:
    print("comfyui:", *words, flush=True)


class Engine:
    """The ComfyUI process: started when asked for, ended when nobody has used it for IDLE_S."""

    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.lock = asyncio.Lock()
        self.used = 0.0
        self.open = 0              # what holds it now: a job, a request on its way
        self.editors = 0           # the editors' open lines: they hold nothing, a tab left open overnight is not work

    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def answers(self, http: aiohttp.ClientSession) -> bool:
        try:
            async with http.get(ENGINE + "/api/system_stats", timeout=aiohttp.ClientTimeout(total=3)) as r:
                return r.status == 200
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return False

    async def up(self, http: aiohttp.ClientSession) -> None:
        self.used = time.monotonic()
        async with self.lock:
            if self.alive() and await self.answers(http):
                return
            if not self.alive():
                for d in ("input", "output", "temp", "user", "models", "custom_nodes"):
                    (DATA / d).mkdir(parents=True, exist_ok=True)
                sample = DATA / "input" / "example.png"
                if not sample.exists() and (Path(COMFY) / "input" / "example.png").is_file():
                    shutil.copy(Path(COMFY) / "input" / "example.png", sample)
                self.proc = await asyncio.create_subprocess_exec(
                    sys.executable, "main.py", "--cpu", "--listen", "127.0.0.1", "--port", "8188", "--offline",
                    "--disable-all-custom-nodes", "--base-directory", str(DATA), "--cache-none",
                    "--extra-model-paths-config", str(APP / "extra_model_paths.yaml"),
                    "--database-url", "sqlite:///:memory:", cwd=COMFY)
                say("the engine starts")
            t0 = time.monotonic()
            while time.monotonic() - t0 < START_S:
                if not self.alive():
                    raise RuntimeError(f"the engine ended while it started (exit {self.proc.returncode})")
                if await self.answers(http):
                    say(f"the engine answers after {time.monotonic() - t0:.0f} s")
                    self.used = time.monotonic()
                    return
                await asyncio.sleep(0.5)
            await self.down("it did not answer in time")
            raise RuntimeError(f"the engine did not answer within {START_S} s")

    async def down(self, why: str) -> None:
        if not self.alive():
            return
        say("the engine ends:", why)
        self.proc.terminate()
        try:
            await asyncio.wait_for(self.proc.wait(), 10)
        except asyncio.TimeoutError:
            self.proc.kill()
            await self.proc.wait()

    async def works(self, http: aiohttp.ClientSession) -> bool:
        """A graph asked for in the editor still runs or waits, whoever has closed the tab since."""
        try:
            async with http.get(ENGINE + "/api/queue", timeout=aiohttp.ClientTimeout(total=5)) as r:
                q = await r.json()
                return bool(q.get("queue_running") or q.get("queue_pending"))
        except asyncio.TimeoutError:
            return True                       # too busy to say so
        except (aiohttp.ClientError, ValueError):
            return False

    def idle(self) -> bool:
        return self.alive() and not self.open and time.monotonic() - self.used > IDLE_S

    async def watch(self, http: aiohttp.ClientSession) -> None:
        swept = 0.0
        while True:
            await asyncio.sleep(min(15, max(1, IDLE_S / 4)))
            if self.idle():
                async with self.lock:         # never while a start waits on it, and never into one
                    if self.idle() and await self.works(http):
                        self.used = time.monotonic()
                    elif self.idle():
                        await self.down(f"nobody used it for {IDLE_S} s")
            if time.time() - swept > 86400:
                swept = time.time()
                await asyncio.to_thread(sweep)


def sweep() -> None:
    """The pictures an editor was given and the small copies of results go after a month; results stay."""
    for p in [*INPUT.glob("mine-*"), *THUMBS.glob("*")]:
        try:
            if time.time() - p.stat().st_mtime > 30 * 86400:
                p.unlink()
        except OSError:
            continue


class Hold:
    """While it is held, the engine is in use."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def __enter__(self):
        self.engine.open += 1

    def __exit__(self, *_):
        self.engine.open -= 1
        self.engine.used = time.monotonic()


def refuse(status: int, words: str) -> web.HTTPException:
    """What a person reads when a request is not taken; the screen shows it as it is."""
    kind = {400: web.HTTPBadRequest, 404: web.HTTPNotFound, 413: web.HTTPRequestEntityTooLarge,
            429: web.HTTPTooManyRequests}[status]
    args = {"max_size": MAX_BYTES, "actual_size": MAX_BYTES + 1} if status == 413 else {}
    return kind(text=json.dumps({"error": words}, ensure_ascii=False), content_type="application/json", **args)


def prepare(data: bytes, recipe: dict, out: Path) -> tuple[int, int]:
    """The picture as the graph reads it: turned as it was held, no wider than the recipe takes. (width, height)"""
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 80_000_000:
                raise refuse(400, "התמונה גדולה מדי. אפשר עד 80 מגה־פיקסל.")
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):               # a see-through picture lies on white, not on black
                im = im.convert("RGBA")
                ground = Image.new("RGBA", im.size, "white")
                im = Image.alpha_composite(ground, im)
            im = im.convert("RGB")
    except web.HTTPException:
        raise
    except Exception:                                        # noqa: BLE001 — whatever Pillow says, it is no picture
        raise refuse(400, "הקובץ הזה לא נפתח כתמונה. אפשר JPG,‏ PNG או WebP.") from None
    side = recipe["max_side"]
    if min(im.size) < 16:
        raise refuse(400, "התמונה קטנה מדי.")
    if max(im.size) > side:
        if not recipe["shrink"]:
            raise refuse(400, f"התמונה כבר גדולה: {im.width}×{im.height}. ההגדלה מיועדת לתמונות עד {side} פיקסלים.")
        im.thumbnail((side, side), Image.LANCZOS)
    im.save(out)
    return im.size


class Jobs:
    def __init__(self, engine: Engine) -> None:
        self.engine, self.all, self.turn, self.coming = engine, {}, asyncio.Lock(), 0

    def active(self) -> list[dict]:
        return [j for j in self.all.values() if j["state"] in ("waiting", "starting", "running")]

    def add(self, rid: str, opts: dict, image: str, size: tuple[int, int]) -> dict:
        jid = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        job = {"id": jid, "recipe": rid, "options": opts, "state": "waiting", "at": time.time(), "from": list(size),
               "input": image, "file": None, "seconds": None, "error": None, "drive": None, "size": None}
        self.all[jid] = job
        for old in list(self.all)[:-60]:
            if self.all[old]["state"] in ("done", "failed"):
                del self.all[old]
        return job

    async def run(self, http: aiohttp.ClientSession, job: dict) -> None:
        async with self.turn:
            t0 = time.monotonic()
            with Hold(self.engine):
                try:
                    job["state"] = "starting"
                    await self.engine.up(http)
                    job["state"], t0 = "running", time.monotonic()
                    job["file"] = await asyncio.wait_for(self.ask(http, job), JOB_S)
                    job["seconds"] = round(time.monotonic() - t0, 1)
                    job["size"] = await asyncio.to_thread(size_of, IMAGES / job["file"])
                    job["drive"] = await publish(http, job["file"])
                    job["state"] = "done"
                except Exception as e:                       # noqa: BLE001 — a job's end is always said
                    if isinstance(e, asyncio.TimeoutError):
                        await self.engine.down("a job passed its time")
                    elif not self.engine.alive():
                        say("the engine ended under a job — its memory limit is the first thing to look at")
                    job.update(state="failed", seconds=round(time.monotonic() - t0, 1),
                               error=f"{type(e).__name__}: {e}"[:400])
                finally:
                    (INPUT / job["input"]).unlink(missing_ok=True)
                    say(job["id"], job["recipe"], job["state"], job["seconds"], job["error"] or "")

    async def ask(self, http: aiohttp.ClientSession, job: dict) -> str:
        g = recipes.graph(job["recipe"], job["input"], *job["from"], job["options"], job["id"])
        async with http.post(ENGINE + "/api/prompt", json={"prompt": g}) as r:
            doc = await r.json(content_type=None)
            if r.status != 200:
                raise RuntimeError("the graph was refused: " + json.dumps(doc)[:300])
        while True:
            if not self.engine.alive():
                raise RuntimeError("the engine ended in the middle")
            async with http.get(f"{ENGINE}/api/history/{doc['prompt_id']}") as r:
                h = (await r.json()).get(doc["prompt_id"])
            if h and h["status"].get("status_str") == "error":
                why = [m[1].get("exception_message", "") for m in h["status"].get("messages", []) if m[0] == "execution_error"]
                raise RuntimeError("; ".join(why)[:300] or "the graph failed")
            if h and h["status"].get("completed"):
                made = [i["filename"] for o in h["outputs"].values() for i in o.get("images", [])]
                name = f"{job['id']}.png"
                (IMAGES / made[0]).rename(IMAGES / name)
                return name
            await asyncio.sleep(0.5)


def free_mb() -> int:
    """What the machine itself has free (its own count, not this container's); no such count, no refusal."""
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(line.split()[1]) // 1024 for line in f if line.startswith("MemAvailable"))
    except (OSError, StopIteration, ValueError):
        return 1 << 30


def size_of(path: Path) -> list[int]:
    from PIL import Image
    with Image.open(path) as im:
        return list(im.size)


async def publish(http: aiohttp.ClientSession, name: str) -> dict:
    """The result as a file of the DGO, in «קבצים». A drive that is off never loses it: it stays here, and this says so."""
    path = f"{DRIVE_FOLDER.rstrip('/')}/{name}"
    try:
        async with http.put(f"{DRIVE}/api/fs/content?path={urllib.parse.quote(path)}&mode=replace",
                            data=(IMAGES / name).read_bytes(), headers={"Content-Type": "image/png"},
                            timeout=aiohttp.ClientTimeout(total=60)) as r:
            return {"path": path, "ok": r.status < 400}
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
        return {"path": path, "ok": False, "error": type(e).__name__}


def shown(job: dict) -> dict:
    out = {k: job[k] for k in ("id", "recipe", "options", "state", "at", "from", "size", "seconds", "error", "drive")}
    out["url"] = f"images/{job['file']}" if job["file"] else None
    return out


# ── the routes ──────────────────────────────────────────────────────────────────────────────────────────────────────
async def r_recipes(_):
    return web.json_response({"recipes": recipes.RECIPES, "waiting": recipes.WAITING})


async def r_run(req: web.Request):
    jobs: Jobs = req.app["jobs"]
    if len(jobs.active()) + jobs.coming >= WAITING_JOBS:
        raise refuse(429, "כבר יש כמה תמונות בתור. אפשר לנסות שוב בעוד דקה.")
    jobs.coming += 1                                # its place is taken before its picture is read
    try:
        return await take(req, jobs)
    finally:
        jobs.coming -= 1


async def take(req: web.Request, jobs: Jobs) -> web.Response:
    form = await req.post()
    recipe = recipes.BY_ID.get(str(form.get("recipe") or ""))
    if not recipe:
        raise refuse(404, "אין מתכון כזה.")
    try:
        opts = recipes.choices(recipe, form)
    except ValueError as e:
        raise refuse(400, f"אפשרות לא מוכרת: {e}") from None
    if free_mb() < recipe["needs_mb"]:             # the machine is the whole DGO's: a job that would push it into swap waits
        raise refuse(429, "המחשב עמוס כרגע ואין מספיק זיכרון פנוי. אפשר לנסות שוב בעוד כמה דקות.")
    f = form.get("image")
    if not hasattr(f, "file"):
        raise refuse(400, "חסרה תמונה.")
    INPUT.mkdir(parents=True, exist_ok=True)
    IMAGES.mkdir(parents=True, exist_ok=True)
    name = f"in-{secrets.token_hex(8)}.png"
    size = await asyncio.to_thread(prepare, f.file.read(), recipe, INPUT / name)
    job = jobs.add(recipe["id"], opts, name, size)
    req.app["tasks"].add(t := asyncio.create_task(jobs.run(req.app["http"], job)))
    t.add_done_callback(req.app["tasks"].discard)
    return web.json_response(shown(job), status=202)


async def r_job(req: web.Request):
    job = req.app["jobs"].all.get(req.match_info["id"])
    if not job:
        raise refuse(404, "העבודה הזאת כבר לא כאן.")
    return web.json_response(shown(job))


async def r_status(req: web.Request):
    e, jobs = req.app["engine"], req.app["jobs"]
    return web.json_response({"engine": "up" if e.alive() else "resting", "jobs": [shown(j) for j in jobs.all.values()][-20:],
                              "busy": bool(jobs.active()), "editors": e.editors if e.alive() else 0})


async def r_images(_):
    rows = sorted(IMAGES.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:40] if IMAGES.is_dir() else []
    return web.json_response({"images": [{"file": p.name, "url": f"images/{p.name}", "at": int(p.stat().st_mtime)}
                                         for p in rows if NAME_RE.match(p.name)]})


def thumb(src: Path, w: int) -> Path:
    from PIL import Image
    THUMBS.mkdir(parents=True, exist_ok=True)
    out = THUMBS / f"{src.stem}-{w}.png"
    if not out.exists():
        with Image.open(src) as im:
            im.thumbnail((w, w * 4), Image.LANCZOS)
            half = out.with_name(f"{secrets.token_hex(4)}.part")    # two may ask at once: neither sees half a picture
            im.save(half, "PNG")
            half.replace(out)
    return out


async def r_image(req: web.Request):
    name, w = req.match_info["name"], req.query.get("w", "")
    p = IMAGES / name
    if not NAME_RE.match(name) or not p.is_file():
        raise refuse(404, "אין תמונה כזאת.")
    if w in ("320", "900"):
        p = await asyncio.to_thread(thumb, p, int(w))
    return web.FileResponse(p, headers={"Cache-Control": "private, max-age=86400"})


async def r_graph_of(req: web.Request):
    """A recipe's graph for the node editor, over the picture named (or the sample): ComfyUI's own API format."""
    recipe = recipes.BY_ID.get(req.match_info["id"])
    if not recipe:
        raise refuse(404, "אין מתכון כזה.")
    try:
        opts = recipes.choices(recipe, req.query)
    except ValueError as e:
        raise refuse(400, f"אפשרות לא מוכרת: {e}") from None
    q = req.query
    try:                                                # the sample is ComfyUI's own example.png, 768×768
        size = [min(16384, max(1, int(q.get(k, 768)))) for k in ("width", "height")]
    except ValueError:
        raise refuse(400, "גודל התמונה אינו מספר.") from None
    return web.json_response(recipes.graph(recipe["id"], q.get("image", "example.png")[:200], *size, opts, recipe["id"]))


async def r_wake(req: web.Request):
    """The editor is about to open: the engine up first, so a person waits on a line that says so and not on a blank."""
    try:
        await req.app["engine"].up(req.app["http"])
    except RuntimeError as e:
        return web.json_response({"ok": False, "error": str(e)}, status=503)
    return web.json_response({"ok": True})


async def r_editor(req: web.Request):
    """graph/…: ComfyUI's own screen and API, as they are — a socket is joined, everything else is passed on."""
    engine, http = req.app["engine"], req.app["http"]
    if not engine.alive():
        raise web.HTTPServiceUnavailable(text="the engine rests")
    # as the browser wrote it: ComfyUI saves a graph at userdata/workflows%2F<name>, one segment
    url = yarl.URL(ENGINE + req.raw_path[len("/graph"):], encoded=True)
    if req.headers.get("Upgrade", "").lower() == "websocket":
        engine.editors += 1
        try:
            ws = web.WebSocketResponse(max_msg_size=0, heartbeat=30)
            await ws.prepare(req)
            async with http.ws_connect(url, max_msg_size=0) as far:
                async def pump(a, b):
                    async for m in a:
                        if m.type == aiohttp.WSMsgType.TEXT:
                            await b.send_str(m.data)
                        elif m.type == aiohttp.WSMsgType.BINARY:
                            await b.send_bytes(m.data)
                    await b.close()
                await asyncio.gather(pump(ws, far), pump(far, ws), return_exceptions=True)
            return ws
        finally:
            engine.editors -= 1
    with Hold(engine):
        headers = {k: v for k, v in req.headers.items() if k.lower() not in HOP}
        body = await req.read() if req.can_read_body else None
        async with http.request(req.method, url, headers=headers, data=body, allow_redirects=False) as far:
            out = web.StreamResponse(status=far.status, headers={
                k: v for k, v in far.headers.items() if k.lower() not in HOP | {"content-encoding"}})
            await out.prepare(req)
            async for chunk in far.content.iter_chunked(65536):
                await out.write(chunk)
            await out.write_eof()
            return out


async def r_health(_):
    return web.json_response({"ok": True})             # a resting engine is a healthy one


async def r_index(_):
    return web.FileResponse(APP / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@web.middleware
async def own_pages_only(req: web.Request, handler):
    """Another site's page may not press buttons here with a signed-in person's cookie. ComfyUI's own check compares
    addresses that a proxy changes, so the browser's word is read at this door instead."""
    if req.headers.get("Sec-Fetch-Site") == "cross-site" and (req.method != "GET" or "Upgrade" in req.headers):
        raise web.HTTPForbidden(text="another site's page")
    return await handler(req)


async def life(app: web.Application):
    app["http"] = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10))
    watch = asyncio.create_task(app["engine"].watch(app["http"]))
    yield
    watch.cancel()
    await app["engine"].down("the app ends")
    await app["http"].close()


def make() -> web.Application:
    app = web.Application(client_max_size=MAX_BYTES, middlewares=[own_pages_only])
    app["engine"] = Engine()
    app["jobs"] = Jobs(app["engine"])
    app["tasks"] = set()
    app.cleanup_ctx.append(life)
    app.add_routes([
        web.get("/", r_index), web.get("/healthz", r_health), web.get("/api/recipes", r_recipes),
        web.get("/api/recipes/{id}/graph", r_graph_of), web.post("/api/run", r_run), web.get("/api/jobs/{id}", r_job),
        web.get("/api/status", r_status), web.get("/api/images", r_images), web.post("/api/wake", r_wake),
        web.get("/images/{name}", r_image), web.static("/static", APP / "static"),
        web.route("*", "/graph/{tail:.*}", r_editor)])
    return app


if __name__ == "__main__":
    web.run_app(make(), port=8080, access_log=None)
