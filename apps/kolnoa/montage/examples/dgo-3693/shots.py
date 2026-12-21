"""DGO-3693's film stills: the office's real screens at the phone size, from the owner's public console.

stdin: the console's one-time sign-in link (`dgo forward-auth enter-link <console>`; never printed).
env FILM_CONSOLE: the console the owner opens. argv: OUT, then tile ids, each `<id>` or `<id>:<seconds to wait>`
(none = only list the tiles into OUT/tiles.json — its length is the film's «N tiles»).
Each still is the console as a phone shows it (390×844 at 2×). `home` is the console's own first screen.
Runs in the office's proof browser image (chromium + playwright), capped: --memory 900m --cpus 1.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

LINK = sys.stdin.readline().strip()
OUT, TILES = sys.argv[1], sys.argv[2:]
CONSOLE = os.environ["FILM_CONSOLE"].rstrip("/")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox", "--disable-dev-shm-usage"])
    c0 = b.new_context()
    g = c0.new_page()
    g.goto(LINK, wait_until="load", timeout=90000)
    g.wait_for_timeout(3000)
    state = c0.storage_state()
    c0.close()
    ctx = b.new_context(storage_state=state, viewport={"width": 390, "height": 844}, device_scale_factor=2,
                        is_mobile=True, has_touch=True, color_scheme="light", locale="he-IL")
    page = ctx.new_page()
    page.goto(CONSOLE + "/", wait_until="load", timeout=90000)
    page.wait_for_timeout(5000)
    mods = page.evaluate("fetch('/api/modules').then(r => r.json()).catch(e => ({error: String(e)}))")
    rows = mods if isinstance(mods, list) else (mods.get("modules") or mods.get("items") or [])
    listing = [{"id": m.get("id"), "name": m.get("name"), "group": m.get("group"), "office": m.get("office")}
               for m in rows if isinstance(m, dict)]
    with open(OUT + "/tiles.json", "w", encoding="utf-8") as fh:
        json.dump(listing, fh, ensure_ascii=False, indent=1)
    print(json.dumps({"tiles": len(listing)}))
    for tile in TILES:
        wait = 9000
        if ":" in tile:
            tile, secs = tile.rsplit(":", 1)
            wait = int(secs) * 1000
        page.goto(CONSOLE + ("/" if tile == "home" else "/#/m/" + tile), wait_until="load", timeout=90000)
        if tile == "home":
            page.reload(wait_until="load")
        page.wait_for_timeout(wait)
        name = tile.replace("/", "_").replace(".", "-")
        page.screenshot(path="%s/%s.png" % (OUT, name))
        print(json.dumps({"shot": name, "frames": [f.url.split("?")[0][:90] for f in page.frames][1:3]}))
    ctx.close()
    b.close()
