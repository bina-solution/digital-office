#!/usr/bin/env python3
"""draw/fetch_models.py — the weights, once, from models.yaml.

A weight file is gigabytes, so this is the app's only network access and it runs at start: each file
whose size on disk is not the declared size is downloaded, written to `<file>.part` and renamed into
place (a half file never looks like a good one). A download that fails is reported and left for the
next start — the screen still answers and /api/status names what is missing.
"""
from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

import engine

MODELS = Path(os.environ.get("DRAW_MODELS", "/data/models"))
DECL = Path(__file__).resolve().parent / "models.yaml"


def log(msg: str) -> None:
    print(f"[draw] {msg}", flush=True)


def fetch(url: str, dest: Path, expected: int) -> bool:
    part = dest.with_suffix(dest.suffix + ".part")
    log(f"{dest.name}: {expected / 2**30:.2f} GiB from {url}")
    started, done, mark = time.time(), 0, time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "dgo-draw/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if time.time() - mark > 20:
                    rate = done / max(1e-6, time.time() - started) / 2**20
                    log(f"{dest.name}: {done / 2**30:.2f}/{expected / 2**30:.2f} GiB ({rate:.0f} MiB/s)")
                    mark = time.time()
    except Exception as e:                                   # noqa: BLE001 — a fetch is never fatal
        # the server's own words: a licence to accept, a file that moved
        said = engine.refusal(e.code, e.reason, e.read) if isinstance(e, urllib.error.HTTPError) else e
        log(f"{dest.name}: download failed ({said}) — the next start tries again")
        try:
            part.unlink()
        except OSError:
            pass
        return False
    if done != expected:
        log(f"{dest.name}: got {done} bytes, the declaration says {expected} — not kept")
        part.unlink(missing_ok=True)
        return False
    os.replace(part, dest)
    log(f"{dest.name}: {done / 2**30:.2f} GiB, done in {time.time() - started:.0f}s")
    return True


def main() -> int:
    MODELS.mkdir(parents=True, exist_ok=True)
    models = yaml.safe_load(DECL.read_text(encoding="utf-8"))["models"]
    missing = [m for m in models if (MODELS / m["file"]).exists() is False
               or (MODELS / m["file"]).stat().st_size != m["bytes"]]
    if not missing:
        log(f"all {len(models)} weight files are here — nothing to fetch")
        return 0
    ok = all([fetch(m["url"], MODELS / m["file"], m["bytes"]) for m in missing])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
