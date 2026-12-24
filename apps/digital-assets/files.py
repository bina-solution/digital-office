"""digital-assets.files — every file the business owns, stored once, by what it IS.

Content-addressed: a file's name is the SHA-256 of its bytes (`/data/files/ab/abcd….png`). The same
logo uploaded twice is one file; an asset row points at a hash; a URL to a file never changes
meaning (which is also what makes platform caches refresh — a NEW logo is a NEW url).

Two derived forms, made on demand and cached next to the original:
  * `raster(sha, px)` — a PNG of an SVG master, because no social platform accepts SVG avatars
    (cairosvg in the container; without it, an SVG is served as-is and the plan says a PNG is needed);
  * `thumb(sha, w)`  — a small preview for the gallery.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import threading
from pathlib import Path

STATE_DIR = Path(os.environ.get("APP_STATE_DIR", "/data"))
ROOT = STATE_DIR / "files"
MAX_BYTES = int(os.environ.get("DIGITAL_ASSETS_MAX_MB", "200")) * 1024 * 1024

try:
    from PIL import Image, UnidentifiedImageError
except ImportError:                                      # pragma: no cover
    Image = None
try:                                                    # needs libcairo (installed in the image)
    import cairosvg
except Exception:                                       # noqa: BLE001 — ImportError or OSError
    cairosvg = None

EXT_BY_MIME = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp",
               "image/svg+xml": "svg", "video/mp4": "mp4", "video/webm": "webm",
               "video/quicktime": "mov", "application/pdf": "pdf", "application/json": "json",
               "text/plain": "txt", "text/markdown": "md", "font/woff2": "woff2",
               "application/zip": "zip"}
MIME_BY_EXT = {v: k for k, v in EXT_BY_MIME.items()}
MIME_BY_EXT.update({"jpeg": "image/jpeg", "lottie": "application/json", "ttf": "font/ttf",
                    "otf": "font/otf", "woff": "font/woff", "ico": "image/x-icon"})


class FileError(Exception):
    pass


def kind_of(mime: str) -> str:
    m = (mime or "").lower()
    if m == "image/gif":
        return "animation"
    if m.startswith("image/"):
        return "image"
    if m.startswith("video/"):
        return "video"
    if m == "application/pdf":
        return "document"
    return "file"


def _path(sha: str, ext: str) -> Path:
    return ROOT / sha[:2] / f"{sha}.{ext}"


def _sniff(data: bytes, name: str, mime: str) -> tuple[str, str]:
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "image/svg+xml", "svg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif", "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    if data[:4] == b"%PDF":
        return "application/pdf", "pdf"
    if data[4:8] == b"ftyp":
        return "video/mp4", "mp4"
    ext = (name.rsplit(".", 1)[-1].lower() if "." in (name or "") else "") or EXT_BY_MIME.get(mime, "bin")
    return (mime or MIME_BY_EXT.get(ext, "application/octet-stream")), ext


def _svg_size(data: bytes) -> tuple[int | None, int | None]:
    txt = data[:4000].decode("utf-8", "ignore")
    w = re.search(r'\bwidth="([\d.]+)(px)?"', txt)
    h = re.search(r'\bheight="([\d.]+)(px)?"', txt)
    if w and h:
        return int(float(w.group(1))), int(float(h.group(1)))
    vb = re.search(r'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)"', txt)
    if vb:
        return int(float(vb.group(1))), int(float(vb.group(2)))
    return None, None


def put(data: bytes, name: str = "", mime: str = "") -> dict:
    """Store bytes; return {sha, ext, mime, size, width, height, kind}."""
    if not data:
        raise FileError("קובץ ריק")
    if len(data) > MAX_BYTES:
        raise FileError(f"הקובץ גדול מהמותר ({MAX_BYTES // 1024 // 1024}MB)")
    mime, ext = _sniff(data, name, mime)
    sha = hashlib.sha256(data).hexdigest()
    p = _path(sha, ext)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    w = h = None
    if ext == "svg":
        w, h = _svg_size(data)
    elif Image is not None and mime.startswith("image/"):
        try:
            with Image.open(io.BytesIO(data)) as im:
                w, h = im.size
        except Exception:                                # noqa: BLE001
            pass
    return {"sha": sha, "ext": ext, "mime": mime, "size": len(data), "width": w, "height": h,
            "kind": kind_of(mime)}


def path_of(sha: str, ext: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{64}", sha or "") or not re.fullmatch(r"[a-z0-9]{1,6}", ext or ""):
        return None
    p = _path(sha, ext)
    return p if p.exists() else None


def can_raster() -> bool:
    return cairosvg is not None


def raster(sha: str, ext: str, px: int = 1024) -> tuple[bytes, str] | None:
    """A PNG of this file at `px` on its long side. SVG → cairosvg; raster → Pillow resize."""
    src = path_of(sha, ext)
    if not src:
        return None
    px = max(16, min(int(px or 1024), 4096))
    cache = ROOT / "derived" / f"{sha}-{px}.png"
    if cache.exists() and cache.stat().st_size:     # an empty one is a write a full disk cut, from before _keep
        return cache.read_bytes(), "image/png"
    data = src.read_bytes()
    out = None
    if ext == "svg":
        if cairosvg is None:
            return None
        w, h = _svg_size(data)
        if w and h and h > w:
            out = cairosvg.svg2png(bytestring=data, output_height=px)
        else:
            out = cairosvg.svg2png(bytestring=data, output_width=px)
    elif Image is not None:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            im.thumbnail((px, px), Image.LANCZOS)
            buf = io.BytesIO()
            (im if im.mode in ("RGB", "RGBA") else im.convert("RGBA")).save(buf, "PNG", optimize=True)
            out = buf.getvalue()
    if out is None:
        return None
    _keep(cache, out)
    return out, "image/png"


def _keep(cache: Path, data: bytes) -> None:
    """Write a derived file whole or not at all: a half or an empty one, left by a full disk or read while it was being
    written, would be believed for good. One that could not be kept is made again the next time."""
    part = cache.with_name(f"{cache.name}.{os.getpid()}-{threading.get_ident()}")
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(data)
        part.replace(cache)
    except OSError:
        try:
            part.unlink()
        except OSError:
            pass


#: the two grounds a logo is laid on: white, and the dark one the pages draw behind media (theme-tokens.css --media)
GROUND_LIGHT, GROUND_DARK = (255, 255, 255), (15, 22, 19)
SEEN = 1.6            # the contrast from which a part of a logo is seen at all on its ground (3 is WCAG's, for reading)
READS = .85           # …and the share of the logo that must be, for it to read there


def _light(rgb) -> float:
    r, g, b = ((c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4) for c in (v / 255 for v in rgb))
    return .2126 * r + .7152 * g + .0722 * b


def ground(sha: str, ext: str) -> str:
    """The ground this logo reads on: "dark", "light", or "" when either will do (an opaque picture brings its own) or it
    could not be measured. Exampleu's logo is white with one red corner: on white 22% of it is seen (the owner's msg
    7122, DGO-3977). Measured once per file, from its own pixels."""
    if Image is None or not path_of(sha, ext):
        return ""
    cache = ROOT / "derived" / f"{sha}.ground"
    if cache.exists():
        return cache.read_text(encoding="utf-8").strip()
    try:
        pic = raster(sha, ext, 256)
        if not pic:
            return ""
        with Image.open(io.BytesIO(pic[0])) as im:
            seen = [(n, px[:3]) for n, px in im.convert("RGBA").getcolors(1 << 24) if px[3] >= 128]
            whole = im.width * im.height
    except UnidentifiedImageError:      # not a picture (the animated logo's MP4 or Lottie, a broken file): said once
        _keep(cache, b"")
        return ""
    except Exception:  # noqa: BLE001 — a picture that does not open has no ground to say; the page draws it as before
        return ""
    total = sum(n for n, _ in seen)
    said = ""
    if total and total < whole * .98:

        def share(bg) -> float:
            b = _light(bg) + .05
            return sum(n for n, px in seen if max(b, _light(px) + .05) / min(b, _light(px) + .05) >= SEEN) / total

        on_light, on_dark = share(GROUND_LIGHT), share(GROUND_DARK)
        if min(on_light, on_dark) < READS:
            said = "dark" if on_dark > on_light else "light"
    _keep(cache, said.encode())
    return said


def thumb(sha: str, ext: str, w: int = 320) -> tuple[bytes, str] | None:
    if ext in ("svg",):
        p = path_of(sha, ext)
        return (p.read_bytes(), "image/svg+xml") if p else None
    return raster(sha, ext, w)
