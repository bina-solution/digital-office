"""kolnoa/record.py — what runs INSIDE the render image (Playwright + Chromium): a page in, pictures out.

    python3 record.py still  <page.html> <out.jpg> <width> <height> [--full]
    python3 record.py frames <page.html> <out_dir> <width> <height> <seconds> [<fps>]
    python3 record.py shots  <page.html> <out_dir> <width> <height> <t1,t2,...>

`frames` pauses every CSS animation at each 1/fps and takes the frame (the method of data/x4198/rec.mjs), so a
film's timing never depends on how fast the machine is. It prints one JSON line: frames, seconds, errors.
"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

SEEK = """(ms) => { document.getAnimations().forEach(a => { a.pause(); a.currentTime = ms; });
  return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); }"""


def open_page(p, page, w, h):
    b = p.chromium.launch(args=["--disable-gpu", "--allow-file-access-from-files"])
    pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(Path(page).resolve().as_uri())
    pg.evaluate("document.fonts.ready.then(() => document.fonts.size)")
    pg.wait_for_timeout(300)
    return b, pg, errs


def main(argv):
    mode, page, out, w, h = argv[0], argv[1], argv[2], int(argv[3]), int(argv[4])
    t0 = time.time()
    with sync_playwright() as p:
        b, pg, errs = open_page(p, page, w, h)
        n = 0
        if mode == "still":
            pg.evaluate(SEEK, 0) if "--still-at" not in argv else pg.evaluate(SEEK, float(argv[argv.index("--still-at") + 1]))
            pg.screenshot(path=out, type="jpeg", quality=90, full_page="--full" in argv)
            n = 1
        elif mode == "frames":
            secs, fps = float(argv[5]), int(argv[6]) if len(argv) > 6 else 25
            Path(out).mkdir(parents=True, exist_ok=True)
            total = int(round(secs * fps))
            for n in range(total):
                pg.evaluate(SEEK, n * 1000 / fps)
                pg.screenshot(path=f"{out}/f{n:05d}.jpg", type="jpeg", quality=92)
                if n % 125 == 0:
                    print(f"frame {n}/{total}", file=sys.stderr, flush=True)
            n = total
        elif mode == "shots":
            Path(out).mkdir(parents=True, exist_ok=True)
            for t in [float(x) for x in argv[5].split(",")]:
                pg.evaluate(SEEK, t * 1000)
                pg.screenshot(path=f"{out}/s{int(round(t * 1000)):06d}.jpg", type="jpeg", quality=90)
                n += 1
        else:
            raise SystemExit(f"record.py: unknown mode {mode}")
        b.close()
    print(json.dumps({"ok": not errs, "frames": n, "seconds": round(time.time() - t0, 1), "errors": errs[:5]}))
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
