"""The camera of «אבטחת איכות» (DGO-4197): every app's main screen, on a phone and on a desktop, as a person opens it.

The runner (qa.py) starts it in the DGO's one browser image, capped, once for all the screens of a run. The standard
library and Playwright only.

    stdin   the one-time sign-in link of this DGO's own sign-in; it is never printed and never written
    argv    OUT (data/qa/screens), then the tiles as the console names them; «-» is the console's own home
    env     CONSOLE   the console's address: https://console.<domain>/
            EDGE      host[:port] of this DGO's own edge: its domain is reached there, whatever the DNS says outside

One line of JSON per tile, as it is done: {"tile", "ok", "why", "raw", "ms", "phone": {"pic", "diff"}, "desktop": {…}}. The pictures
are OUT/<tile>/<phone|desktop>.jpg, and beside each one the picture it is compared to, <phone|desktop>.base.jpg: the
first one, or the last one a person said is right. `diff` is the share of the picture that moved, 0 to 1, measured in the
browser itself. A screen that did not draw is shot all the same: it is what a person would have seen. `pic` says whether
there is a new picture, `raw` is the raw value a screen printed: a person may say it belongs there.

Exit: 0 every tile was tried; 3 the sign-in did not land on the console (nothing was shot); 4 the browser fell on the way.
"""
import base64
import contextlib
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

PROFILES = {"phone": {"width": 412, "height": 924, "dsf": 1.2, "mobile": True},
            "desktop": {"width": 1440, "height": 900, "dsf": 0.75, "mobile": False}}
DRAW_S = int(os.environ.get("QA_DRAW_S") or 45)
SETTLE_MS, QUIET_MS = 1500, 8000
#: the page says it has drawn: loaded, and something on it to read. The console's own card («היישום לא ענה», `data-card`) is
#: not the app's screen; it asks for the app again by itself, so it is waited out like any page on its way
DRAWN = ("() => document.readyState === 'complete' && document.body && !document.documentElement.hasAttribute('data-card')"
         " && (document.body.innerText || '').trim().length > 20")
CARD = "() => document.documentElement.hasAttribute('data-card') ? (document.querySelector('.xn-sub') || document.body).innerText.trim() : ''"
#: the console's own words for a tile it does not have (platform-base/console), and what a page prints when it broke
NO_SUCH = ("אין מסך בשם הזה", "There is no screen by that name")
RAW = re.compile(r"\[object Object\]|(?<![\w.'\"-])(?:undefined|NaN)(?![\w.'\"(-])")
#: how much of the picture moved: both drawn at the new one's size, a pixel counts when a channel moved by 32 of 255
DIFF = """async ([a, b]) => { const load = async (s) => { const i = new Image(); i.src = s; await i.decode(); return i; };
  const [x, y] = [await load(a), await load(b)]; if (x.width !== y.width || x.height !== y.height) return 1;
  const px = (i) => { const c = new OffscreenCanvas(i.width, i.height).getContext('2d'); c.drawImage(i, 0, 0); return c.getImageData(0, 0, i.width, i.height).data; };
  const p = px(x), q = px(y); let n = 0;
  for (let k = 0; k < p.length; k += 4) if (Math.max(Math.abs(p[k] - q[k]), Math.abs(p[k + 1] - q[k + 1]), Math.abs(p[k + 2] - q[k + 2])) > 32) n++;
  return n / (p.length / 4); }"""


def signed_in(page, host, seconds=120):
    """On the console, not on the sign-in page, with its tiles drawn."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if host == page.url.split("/")[2] and page.locator("a.lt[href^='#/m/']").count() >= 1:
            return True
        page.wait_for_timeout(500)          # never time.sleep: the sync API takes the browser's events in its own calls
    return False


def no_such(page):
    text = page.locator("body").inner_text(timeout=5000)
    return any(x in text for x in NO_SUCH)


def frame_of(page, tile, before):
    """The tile's own frame once it has drawn, or None: the one on its own host, or the one whose address the tile
    changed (the shell keeps one frame, and opening a tile navigates it)."""
    end = time.monotonic() + DRAW_S
    while time.monotonic() < end:
        for f in page.frames:
            if f == page.main_frame or not f.url.startswith("http"):
                continue
            if before.get(f) == f.url and not f.url.split("/")[2].startswith(tile + "."):
                continue
            try:
                if f.evaluate(DRAWN):
                    return f
            except Exception:               # noqa: BLE001 — a frame on its way elsewhere
                pass
        if no_such(page):
            return None
        page.wait_for_timeout(400)
    return None


def card_of(page):
    """What the console says in the app's place, when it does."""
    for f in page.frames:
        try:
            said = f.evaluate(CARD) if f != page.main_frame else ""
        except Exception:                   # noqa: BLE001 — a frame on its way elsewhere
            said = ""
        if said:
            return said.splitlines()[0][:120]
    return ""


def settle(page, frame):
    """Until what it fetched has come: grey boxes in the place of a list are not its screen. An app that never stops asking
    (a stream, a poll) is given QUIET_MS."""
    with contextlib.suppress(Exception):
        frame.wait_for_load_state("networkidle", timeout=QUIET_MS)
    page.wait_for_timeout(SETTLE_MS)


def look(page, console, host, tile):
    """(ok, why, ms, raw) of one tile, left on the page for its picture."""
    page.goto(console, wait_until="load", timeout=120000)
    if not signed_in(page, host):
        return False, "the console did not open", None, ""
    if tile == "-":
        settle(page, page)
        return True, "", None, ""
    before, t0 = {f: f.url for f in page.frames}, time.monotonic()
    page.evaluate("h => { location.hash = h }", "#/m/" + tile)
    frame = frame_of(page, tile, before)
    ms = round((time.monotonic() - t0) * 1000)
    settle(page, frame or page)
    if no_such(page):
        return None, "this DGO's console has no such tile", None, ""
    if not frame:
        card = card_of(page)
        return False, f"the app gave no screen: «{card}»" if card else f"it did not draw in {DRAW_S} s", None, ""
    try:
        text = frame.evaluate("() => document.body.innerText")
    except Exception:                       # noqa: BLE001 — it moved on: what it says now is on the picture
        text = ""
    raw = RAW.search(text)
    said = " ".join(text[max(0, raw.start() - 40):raw.end() + 20].split()) if raw else ""
    return not raw, f"the screen prints a raw value: «{said}»" if raw else "", ms, said


def not_a_person(route):
    """A page the console frames is asked for as a probe asks: an app that is off is said to be off, never started (DGO-3749)."""
    r = route.request
    route.continue_(headers={**r.headers, "x-dgo-wake": "no"} if r.is_navigation_request() else None)


def keep(path, body):
    """Whole or not at all: a picture cut off in the middle would be what the next ones are held to."""
    with open(path + ".part", "wb") as f:
        f.write(body)
    os.replace(path + ".part", path)


def shoot(browser, state, console, tile, out, scale):
    """Both pictures of one tile, each in a context of its own: a desktop restores the windows it had."""
    host, folder = console.split("/")[2], os.path.join(out, tile)
    os.makedirs(folder, exist_ok=True)
    line, bad = {"tile": tile, "ok": True, "why": "", "raw": "", "ms": None}, []
    for name, p in PROFILES.items():
        agent = (f"Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{browser.version} "
                 "Mobile Safari/537.36") if p["mobile"] else None
        ctx, ok, why, ms, raw, shot = None, False, "", None, "", {"pic": False, "diff": None}
        try:
            ctx = browser.new_context(storage_state=state, viewport={"width": p["width"], "height": p["height"]}, locale="he-IL",
                                      device_scale_factor=p["dsf"], is_mobile=p["mobile"], has_touch=p["mobile"],
                                      user_agent=agent, ignore_https_errors=True, timezone_id=os.environ.get("TZ") or None)
            ctx.route(re.compile(rf"^https?://{re.escape(host)}/a/"), not_a_person)
            page = ctx.new_page()
            ok, why, ms, raw = look(page, console, host, tile)
            if ok is None:
                return {"tile": tile, "ok": None, "why": why, "ms": None}
            new, base = (os.path.join(folder, f"{name}{x}.jpg") for x in ("", ".base"))
            body = page.screenshot(type="jpeg", quality=80, animations="disabled")
            keep(new, body)
            shot["pic"] = True
            if not os.path.exists(base):
                if ok:                      # a screen that is broken the first time is not what the next is held to
                    keep(base, body)
                    shot["diff"] = 0
            else:
                with open(base, "rb") as f:
                    pair = ["data:image/jpeg;base64," + base64.b64encode(x).decode() for x in (f.read(), body)]
                shot["diff"] = round(scale.evaluate(DIFF, pair), 4)
        except Exception as e:              # noqa: BLE001 — said on the screen it happened to; the run goes on
            ok, why, raw = False, f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:150]}", ""
        finally:
            with contextlib.suppress(Exception):        # a browser that fell has no context left to close
                ctx.close()
        line[name] = shot
        line["ms"] = max(ms or 0, line["ms"] or 0) or None
        if not ok:
            bad.append((name, why, raw))
    if bad:                                 # a raw value may be let stand by a person; what broke beside it may not
        broke = [b for b in bad if not b[2]]
        name, why, _ = (broke or bad)[0]
        line.update(ok=False, why=f"{name}: {why}", raw="" if broke else " · ".join(sorted({b[2] for b in bad})))
    return line


def main():
    link, out, tiles = sys.stdin.readline().strip(), sys.argv[1], sys.argv[2:]
    console = os.environ["CONSOLE"].rstrip("/") + "/"
    host, edge = console.split("/")[2], os.environ.get("EDGE")
    domain = host.split(".", 1)[-1]
    args = ["--no-sandbox", "--disable-dev-shm-usage"]
    if edge:
        args.append(f"--host-resolver-rules=MAP *.{domain} {edge}")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("UI_CHROME_BIN") or "/usr/bin/chromium", args=args)
        first = browser.new_context(ignore_https_errors=True, locale="he-IL")
        page = first.new_page()
        try:                                # an error of the link's carries the link: said by its kind alone
            page.goto(link, wait_until="load", timeout=120000)
            page.goto(console, wait_until="load", timeout=120000)
            inside = signed_in(page, host)
        except Exception as e:              # noqa: BLE001
            print(f"the sign-in link did not open ({type(e).__name__})", file=sys.stderr)
            return 3
        if not inside:
            print(f"the sign-in landed on {page.url.split('/')[2]} and not on the console", file=sys.stderr)
            return 3
        state = first.storage_state()
        page.goto("about:blank")
        for tile in tiles:
            line = shoot(browser, state, console, tile, out, page)
            if not browser.is_connected():  # its own fall is no verdict on the screen it fell at, nor on the ones after it
                print("the browser fell", file=sys.stderr)
                return 4
            print(json.dumps(line, ensure_ascii=False), flush=True)
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
