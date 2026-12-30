"""The camera of «עיצוב» (DGO-4451): a live screen comes in as a page that can be edited, with its picture beside it.

`dgo design capture` starts it in the DGO's one browser image, capped. The standard library and Playwright only.

    stdin   line 1: the one-time sign-in link of this DGO's own sign-in («-» when no screen of the run needs it); it is
            never printed and never written. The rest: one JSON of the run, {"screens": [{id, tile | url | file, steps,
            profile, w, h, crawl, …}]}
    argv    OUT   what is taken is written here: assets/<sha>.<ext> once for all, and <screen>/<profile>/…
    env     CONSOLE, EDGE   as apps/qa/shoot.py takes them

It READS. Once a screen is up and the camera starts to press on it (steps, crawl), every request that is not a GET is
refused, so a press can open a tab and can never change anything.

One line of JSON per screen: {"id", "profile", "ok", "why", "dir", "w", "h", "diff", "gone"}. `diff` is how much of the
picture of the taken page differs from the live one, 0 to 1: the proof that the design IS the screen.
Exit: 0 every screen was tried; 3 the sign-in did not land; 4 the browser fell.
"""
import base64
import contextlib
import hashlib
import json
import mimetypes
import os
import pathlib
import re
import shutil
import sys
import time

from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
TAKE = (HERE / "serialize.js").read_text(encoding="utf-8")
PROFILES = {"phone": {"width": 412, "height": 870, "dsf": 2, "mobile": True},
            "desktop": {"width": 1440, "height": 900, "dsf": 1, "mobile": False}}
DRAW_S = int(os.environ.get("DESIGN_DRAW_S") or (90 if os.environ.get("WAKE") else 40))      # an app that is asleep comes up first
DRAWN = ("() => document.readyState === 'complete' && document.body && !document.documentElement.hasAttribute('data-card')"
         " && (document.body.innerText || '').trim().length > 20")
CARD = "() => document.documentElement.hasAttribute('data-card') ? (document.querySelector('.xn-sub') || document.body).innerText.trim() : ''"
NO_SUCH = ("אין מסך בשם הזה", "There is no screen by that name")
DIFF = """async ([a, b]) => { const load = async (s) => { const i = new Image(); i.src = s; await i.decode(); return i; };
  const x = await load(a), y = await load(b), w = Math.min(x.width, y.width), h = Math.min(x.height, y.height);
  const px = (i) => { const c = new OffscreenCanvas(w, h).getContext('2d'); c.drawImage(i, 0, 0); return c.getImageData(0, 0, w, h).data; };
  const p = px(x), q = px(y); let n = 0;
  for (let k = 0; k < p.length; k += 4) if (Math.max(Math.abs(p[k] - q[k]), Math.abs(p[k + 1] - q[k + 1]), Math.abs(p[k + 2] - q[k + 2])) > 40) n++;
  return n / (p.length / 4); }"""
#: what leads to another part of the same screen, by its meaning: a tab, or a link of the screen's own navigation.
#: Never a plain button: what it does is not known.
# the places a screen offers to go to, as they stand on the glass now: a drawer that is closed offers none
WAYS = """() => { const seen = new Set(), out = []; document.querySelectorAll('[data-cap-way]').forEach((n) => n.removeAttribute('data-cap-way'));
  const vis = (n) => { const r = n.getBoundingClientRect(), c = getComputedStyle(n); return r.width > 8 && r.height > 8 && r.right > 6 && r.left < innerWidth - 6 && c.visibility !== 'hidden' && (!n.checkVisibility || n.checkVisibility({ opacityProperty: true })); };
  for (const n of document.querySelectorAll('[role=tab],[role=tablist] button,nav a[href],aside a[href],header a[href^="#"],.tabs button,.tabs a')) {
    const t = (n.getAttribute('aria-label') || n.innerText || '').trim().split('\\n')[0].slice(0, 40);
    if (!t || seen.has(t) || !vis(n) || n.target === '_blank' || n.hasAttribute('download') || n.getAttribute('aria-selected') === 'true' || n.getAttribute('aria-current')) continue;
    const h = n.getAttribute('href'); if (h && /^https?:/.test(h) && new URL(h).origin !== location.origin) continue;
    if (/מחיק|הסר|יציאה|התנתק|delete|remove|sign.?out|log.?out/i.test(t)) continue;
    seen.add(t); n.setAttribute('data-cap-way', out.length); out.push(t); }
  const m = [...document.querySelectorAll('button')].find((n) => /^(ה?תפריט|פתיחת ה?תפריט|לתפריט|menu|open menu)$/i.test((n.getAttribute('aria-label') || n.title || '').trim()) && vis(n));
  if (m) m.setAttribute('data-cap-menu', ''); return { ways: out, menu: !!m }; }"""
MENU = "תפריט"
EXT = {"image/svg+xml": ".svg", "font/woff2": ".woff2", "font/woff": ".woff", "image/webp": ".webp", "image/avif": ".avif",
       "application/font-woff2": ".woff2", "application/x-font-ttf": ".ttf", "font/ttf": ".ttf"}


def whole(path: pathlib.Path, body: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(body)
    os.replace(tmp, path)


class Out:
    def __init__(self, root: str):
        self.root = pathlib.Path(root)
        (self.root / "assets").mkdir(parents=True, exist_ok=True)

    def asset(self, body: bytes, ext: str) -> str:
        name = hashlib.sha256(body).hexdigest()[:20] + ext
        path = self.root / "assets" / name
        if not path.exists():
            tmp = path.with_name(name + ".part")
            tmp.write_bytes(body)
            os.replace(tmp, path)
        return name


STATUS = "() => (performance.getEntriesByType('navigation')[0] || {}).responseStatus || 0"


def ext_of(f: dict) -> str:
    kind = (f.get("type") or "").split(";")[0].strip()
    named = pathlib.PurePosixPath(f.get("name") or "").suffix.lower()
    return EXT.get(kind) or (named if re.fullmatch(r"\.[a-z0-9]{1,5}", named) and named not in (".html", ".php") else "") or mimetypes.guess_extension(kind) or ".bin"


def taken(frame, out: Out, deep: int = 0, film: bool = False) -> tuple[str, dict]:
    """One document as one HTML text whose files are «../assets/<sha>» — the frames inside it are pages of their own there."""
    got = frame.evaluate(TAKE, {"film": film})
    names = {f["key"]: out.asset(base64.b64decode(f["data"]), ext_of(f)) for f in got["files"]}

    def placed(text: str, prefix: str) -> str:
        return re.sub(r"cap-file-\d+-", lambda m: prefix + names[m[0]] if m[0] in names else "data:,", text)
    html = placed(got["html"], "../assets/")
    for n, text in enumerate(got["styles"]):
        sheet = out.asset(placed(text, "").encode("utf-8"), ".css")
        html = re.sub(rf'<style((?: media="[^"]*")?) data-sheet="{n}"></style>',
                      lambda m, s=sheet: f'<link rel="stylesheet"{m[1]} href="../assets/{s}">', html, count=1)
    for n in range(got["frames"]):
        inner = ""
        if deep < 3:
            with contextlib.suppress(Exception):
                child = frame.query_selector(f'[data-cap-frame="{n}"]').content_frame()
                if child and child.url != "about:blank":
                    text, _ = taken(child, out, deep + 1)
                    inner = "../assets/" + out.asset(text.replace("../assets/", "").encode("utf-8"), ".html")
        html = html.replace(f"cap-frame-{n}-", inner or "about:blank")
    return html, got


def not_a_person(route):
    """An app that is off is said to be off, never started (DGO-3749)."""
    r = route.request
    route.continue_(headers={**r.headers, "x-dgo-wake": "no"} if r.is_navigation_request() else None)


def reads_only(route):
    if route.request.method in ("GET", "HEAD", "OPTIONS"):
        route.fallback()
    else:
        route.abort()


def signed_in(page, host, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if host == page.url.split("/")[2] and page.locator("a.lt[href^='#/m/']").count() >= 1:
            return True
        page.wait_for_timeout(400)
    return False


def frame_of(page, tile, before):
    end = time.monotonic() + DRAW_S
    while time.monotonic() < end:
        for f in page.frames:
            if f == page.main_frame or not f.url.startswith("http"):
                continue
            if before.get(f) == f.url and not f.url.split("/")[2].startswith(tile + "."):
                continue
            with contextlib.suppress(Exception):
                if f.evaluate(DRAWN):
                    return f
        with contextlib.suppress(Exception):
            if any(x in page.locator("body").inner_text(timeout=3000) for x in NO_SUCH):
                return None
        page.wait_for_timeout(350)
    return None


def settle(page, frame, ms=1200):
    with contextlib.suppress(Exception):
        frame.wait_for_load_state("networkidle", timeout=7000)
        # the pictures on the glass have come
        frame.wait_for_function("() => [...document.images].every((i) => { const r = i.getBoundingClientRect(); return i.complete || r.top > innerHeight || r.bottom < 0 || !r.width; })", timeout=6000)
    page.wait_for_timeout(ms)


PATIENCE = 120000     # ms: a picture on a loaded machine takes longer than the browser's own 30 s (load 80 on 6 cores)


class Camera:
    def __init__(self, browser, state, console, out):
        self.browser, self.state, self.console, self.out = browser, state, console, out
        self.host = console.split("/")[2] if console else ""
        plain = browser.new_context(device_scale_factor=1)
        plain.set_default_timeout(PATIENCE)
        self.scale = plain.new_page()

    def context(self, name, spec, signed):
        p = PROFILES[name]
        agent = (f"Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{self.browser.version} "
                 "Mobile Safari/537.36") if p["mobile"] else None
        ctx = self.browser.new_context(storage_state=self.state if signed else None, locale="he-IL",
                                       viewport={"width": spec.get("w") or p["width"], "height": spec.get("h") or p["height"]},
                                       device_scale_factor=p["dsf"], is_mobile=p["mobile"], has_touch=p["mobile"], user_agent=agent,
                                       ignore_https_errors=True, color_scheme=spec.get("theme") or "light",
                                       timezone_id=os.environ.get("TZ") or None)
        ctx.set_default_timeout(PATIENCE)
        if signed:
            if not os.environ.get("WAKE"):
                ctx.route(re.compile(rf"^https?://{re.escape(self.host)}/a/"), not_a_person)
        return ctx

    def open(self, page, s):
        frame, why = self.opened(page, s)
        if not frame and s.get("else"):            # a linked DGO's app that lives at an address of its own
            frame, why = self.opened(page, {**s, "own": s["else"]})
        return frame, why

    def opened(self, page, s):
        """(the frame that IS the screen, why not)"""
        if s.get("file"):
            if s.get("as") in ("picture", "film"):
                tag = "video controls muted loop playsinline" if s["as"] == "film" else "img"
                page.goto("file:///src/", wait_until="commit")
                page.set_content(f'<!doctype html><meta name="viewport" content="width=device-width"><style>html,body{{margin:0}}img,video{{display:block;max-width:none}}</style>'
                                 f'<{tag} id="it" src="file:///src/{s["file"]}">' + ("</video>" if s["as"] == "film" else ""))
                w, h = page.evaluate("""async () => { const n = document.getElementById('it'); if (n.decode) await n.decode().catch(() => 0);
                    else await new Promise((r) => { if (n.readyState > 1) r(); else n.onloadeddata = r; setTimeout(r, 8000); });
                    return [n.naturalWidth || n.videoWidth || 800, n.naturalHeight || n.videoHeight || 600]; }""")
                k = min(1, 1440 / w)
                w, h = max(160, round(w * k)), max(120, round(h * k))
                page.evaluate("([w, h]) => { const n = document.getElementById('it'); n.style.width = w + 'px'; n.style.height = h + 'px'; }", [w, h])
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(300)
                return page.main_frame, ""
            page.goto("file:///src/" + s["file"], wait_until="load", timeout=60000)
            settle(page, page.main_frame, 1500)
            return page.main_frame, ""
        if s.get("url"):
            page.goto(s["url"], wait_until="load", timeout=60000)
            if (code := page.evaluate(STATUS)) >= 400:
                return None, f"the page answers {code}"
            settle(page, page.main_frame)
            return page.main_frame, ""
        tile = s["tile"]
        if s.get("own"):                           # an app at an address of its own: the sign-in goes with the browser
            at = f"{self.console.partition('://')[0]}://{s['own']}.{self.host.partition('.')[2]}/{(s.get('path') or '').lstrip('/')}"
            page.goto(at, wait_until="load", timeout=90000)
            end = time.monotonic() + DRAW_S
            while os.environ.get("WAKE") and page.evaluate(STATUS) in (502, 503, 504) and time.monotonic() < end:
                page.wait_for_timeout(4000)        # the edge starts it, and says so until it is up
                page.goto(at, wait_until="load", timeout=90000)
            while time.monotonic() < end and not page.evaluate(DRAWN):
                page.wait_for_timeout(300)
            if (code := page.evaluate(STATUS)) >= 400 or not page.evaluate(DRAWN):
                return None, f"the page answers {code}" if code >= 400 else f"it did not draw in {DRAW_S} s"
            if "/login" in page.url and page.url.split("/")[2].startswith("auth."):
                return None, "it asks to sign in"
            settle(page, page.main_frame)
            return page.main_frame, ""
        if tile == "-" or s.get("whole"):          # the console itself, with nothing or with this tile open in it
            page.goto(self.console + (s.get("query") or ""), wait_until="load", timeout=90000)
            if not s.get("query") and not signed_in(page, self.host):
                return None, "the console did not open"
            if tile != "-":
                before = {f: f.url for f in page.frames}
                page.evaluate("h => { location.hash = h }", "#/m/" + tile)
                if not frame_of(page, tile, before):
                    return None, f"it did not draw in {DRAW_S} s"
            settle(page, page.main_frame, 2500)
            return page.main_frame, ""
        # the app as the console frames it, on the console's own address and over the whole screen: a window of the
        # desktop is as wide as the desktop left it, and a design is drawn at the screen's own size
        shell = self.console + "__design__"
        page.route(shell, lambda r: r.fulfill(content_type="text/html", body='<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><style>html,body{margin:0;height:100%}iframe{border:0;'
                   f'display:block;width:100%;height:100vh}}</style><iframe id="app" allow="clipboard-read; clipboard-write" src="{s["embed"]}{(s.get("path") or "").lstrip("/")}"></iframe>'))
        page.goto(shell, wait_until="commit", timeout=60000)
        frame, end = None, time.monotonic() + DRAW_S
        while time.monotonic() < end and not frame:
            page.wait_for_timeout(300)
            with contextlib.suppress(Exception):
                f = page.query_selector("#app").content_frame()
                frame = f if f and f.url.startswith("http") and f.evaluate(DRAWN) else None
        if not frame:
            said = ""
            with contextlib.suppress(Exception):
                said = page.query_selector("#app").content_frame().evaluate(CARD)
            return None, f"the app gave no screen: «{said.splitlines()[0][:100]}»" if said else f"it did not draw in {DRAW_S} s"
        with contextlib.suppress(Exception):
            body = frame.evaluate("() => (document.contentType || '') + '|' + document.body.innerText.slice(0, 120)")
            if not body.startswith("text/html"):
                return None, f"the app answered no page: {body.split('|', 1)[1]}"
            if (code := frame.evaluate(STATUS)) >= 400:
                return None, f"the page answers {code}"
        settle(page, frame)
        return frame, ""

    def press(self, page, frame, steps):
        for step in steps or []:
            if "eval" in step:
                frame.evaluate(step["eval"])
            elif "press" in step:
                page.keyboard.press(step["press"])
            elif "fill" in step:
                frame.locator(step["fill"]).first.fill(step["with"], timeout=6000)
            else:
                at = frame.locator(step["click"]).filter(visible=True) if "click" in step else frame.get_by_text(step["text"], exact=True).filter(visible=True)
                at.first.click(timeout=6000)
            page.wait_for_timeout(step.get("wait", 900))
        if steps:
            settle(page, frame, 700)

    def shot(self, page, frame, box):
        page.evaluate("() => document.fonts && document.fonts.ready")
        clip = None
        if frame != page.main_frame:
            with contextlib.suppress(Exception):
                clip = frame.frame_element().bounding_box()
        clip = clip or {"x": 0, "y": 0, "width": box[0], "height": box[1]}
        return page.screenshot(type="png", animations="disabled", clip=clip)

    def keep(self, page, frame, s, name, line):
        """The screen as it stands → its page, its picture, and how far one is from the other."""
        size = frame.evaluate("() => [innerWidth, innerHeight]")
        size = [min(size[0], 1600), min(size[1], 2400)]
        live = self.shot(page, frame, size)
        html, got = taken(frame, self.out, film=s.get("as") == "film")
        where = self.out.root / "live" / line["id"] / name
        where.mkdir(parents=True, exist_ok=True)
        whole(where / "live.html", html.encode("utf-8"))
        p = PROFILES[name]
        ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=p["dsf"], is_mobile=p["mobile"], has_touch=p["mobile"],
                                       java_script_enabled=True, color_scheme=s.get("theme") or "light", locale="he-IL")
        ctx.set_default_timeout(PATIENCE)
        try:
            ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file:", "data:")) else r.abort())
            again = ctx.new_page()
            # beside the assets, as the app serves it: <root>/<x>/live.html → ../assets
            flat = self.out.root / ".look"
            flat.mkdir(exist_ok=True)
            look = flat / "live.html"
            look.write_text(html, encoding="utf-8")
            again.goto(look.as_uri(), wait_until="load")
            again.evaluate("""() => { const all = (r) => { for (const n of r.querySelectorAll('*')) { if (n.shadowRoot) all(n.shadowRoot);
                if (n.dataset && n.dataset.st) n.scrollTop = +n.dataset.st; if (n.dataset && n.dataset.sl) n.scrollLeft = +n.dataset.sl; } }; all(document);
                const d = document.documentElement; if (d.dataset.st) document.scrollingElement.scrollTop = +d.dataset.st; }""")
            again.wait_for_timeout(500)
            mine = again.screenshot(type="png", animations="disabled")
            pair = ["data:image/png;base64," + base64.b64encode(x).decode() for x in (live, mine)]
            line["diff"] = round(self.scale.evaluate(DIFF, pair), 4)
            thumb = self.scale.evaluate("""async ([src, w]) => { const i = new Image(); i.src = src; await i.decode(); const k = Math.min(1, w / i.width);
                const c = new OffscreenCanvas(Math.round(i.width * k), Math.round(i.height * k)), x = c.getContext('2d'); x.imageSmoothingQuality = 'high';
                x.drawImage(i, 0, 0, c.width, c.height); const b = await c.convertToBlob({ type: 'image/webp', quality: .82 });
                const u = new Uint8Array(await b.arrayBuffer()); let s = ''; for (let k = 0; k < u.length; k += 32768) s += String.fromCharCode(...u.subarray(k, k + 32768)); return btoa(s); }""",
                                        [pair[0], 824 if p["mobile"] else 1200])
            whole(where / "thumb.webp", base64.b64decode(thumb))
        finally:
            ctx.close()
        if s.get("as") == "mock":                  # as it was drawn, with its scripts: what «הפעלה» opens
            line["play"] = self.out.asset(pathlib.Path("/src", s["file"]).read_bytes(), ".html")
        line.update(ok=True, pic=hashlib.sha256(live).hexdigest(), w=size[0], h=size[1], gone=sorted(set(got["gone"]))[:6], title=got["title"][:120])

    def screen(self, s):
        """Every picture asked of one screen, on each of its profiles; a line for each."""
        for name in s.get("profiles") or ["phone", "desktop"]:
            ctx, line = None, {"id": s["id"], "profile": name, "ok": False, "why": ""}
            try:
                signed = bool(s.get("tile"))
                ctx = self.context(name, s, signed)
                page = ctx.new_page()
                page.on("dialog", lambda d: d.dismiss())
                frame, why = self.open(page, s)
                if not frame:
                    yield {**line, "why": why}
                    continue
                if signed and (s.get("steps") or s.get("states") or s.get("crawl")):
                    ctx.route("**/*", reads_only)
                self.press(page, frame, s.get("steps"))
                self.keep(page, frame, s, name, line)
                yield line
                for st in s.get("states") or []:           # each from where the last one left, or from the start
                    more = {"id": st["id"], "profile": name, "ok": False, "why": ""}
                    if name not in (st.get("profiles") or [name]):
                        continue
                    try:
                        if st.get("fresh", True):
                            frame, why = self.open(page, s)
                            if not frame:
                                yield {**more, "why": why}
                                continue
                        self.press(page, frame, st["steps"])
                        self.keep(page, frame, s, name, more)
                    except Exception as e:                  # noqa: BLE001
                        more["why"] = f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:160]}"
                    yield more
                if s.get("crawl"):
                    been, pics = set(), {line["pic"]}
                    for n in range(int(s["crawl"])):
                        there = frame.evaluate(WAYS)
                        words = next((w for w in there["ways"] if w not in been), None)
                        if words is None and there["menu"]:
                            with contextlib.suppress(Exception):      # what is left stands in the drawer
                                frame.locator("[data-cap-menu]").first.click(timeout=4000)
                                settle(page, frame, 500)
                                if MENU not in been:
                                    words = MENU
                                else:
                                    there = frame.evaluate(WAYS)
                                    words = next((w for w in there["ways"] if w not in been), None)
                        if words is None:
                            break
                        been.add(words)
                        slug = hashlib.sha256(words.encode()).hexdigest()[:8]
                        more = {"id": f"{s['id']}~{slug}", "profile": name, "ok": False, "why": "", "name": words, "of": s["id"], "n": n}
                        try:
                            if words != MENU:
                                frame.locator(f'[data-cap-way="{there["ways"].index(words)}"]').first.click(timeout=4000)
                                settle(page, frame, 800)
                            self.keep(page, frame, s, name, more)
                            if more["pic"] in pics:         # the tab it already stood on
                                shutil.rmtree(self.out.root / "live" / more["id"] / name, ignore_errors=True)
                                continue
                            pics.add(more["pic"])
                        except Exception as e:              # noqa: BLE001
                            more["why"] = f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:160]}"
                        yield more
            except Exception as e:                          # noqa: BLE001 — said on the screen it happened to; the run goes on
                yield {**line, "why": f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:160]}"}
            finally:
                with contextlib.suppress(Exception):
                    ctx.close()


def main() -> int:
    link, run = sys.stdin.readline().strip(), json.loads(sys.stdin.read())
    console = (os.environ.get("CONSOLE") or "").rstrip("/") + "/"
    host, edge = (console.split("/") + ["", "", ""])[2], os.environ.get("EDGE")
    args = ["--no-sandbox", "--disable-dev-shm-usage", "--allow-file-access-from-files"]
    if edge and host:
        args.append(f"--host-resolver-rules=MAP *.{host.split('.', 1)[-1]} {edge}")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("UI_CHROME_BIN") or "/usr/bin/chromium", args=args, timeout=600000)
        state = None
        if link != "-":
            first = browser.new_context(ignore_https_errors=True, locale="he-IL")
            page = first.new_page()
            try:                                # an error of the link's carries the link: said by its kind alone
                page.goto(link, wait_until="load", timeout=90000)
                page.goto(console, wait_until="load", timeout=90000)
                inside = signed_in(page, host)
            except Exception as e:              # noqa: BLE001
                print(f"the sign-in link did not open ({type(e).__name__})", file=sys.stderr)
                return 3
            if not inside:
                print("the sign-in did not land on the console", file=sys.stderr)
                return 3
            state = first.storage_state()
            first.close()
        cam = Camera(browser, state, console if link != "-" else "", Out(sys.argv[1]))
        for s in run["screens"]:
            for line in cam.screen(s):
                print(json.dumps(line, ensure_ascii=False), flush=True)
            if not browser.is_connected():
                print("the browser fell", file=sys.stderr)
                return 4
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
