#!/usr/bin/env python3
"""lang-crawl — every screen of an office, read at the phone profile in the office's language: what a
person sees in the OTHER script, per app and screen (DGO-3313, step 6 of its plan).

    python3 scripts/ui-coverage/lang-crawl.py --console https://console.<domain> --enter '<link>' --out DIR
    python3 scripts/ui-coverage/lang-crawl.py --console … --state DIR/state.json --out DIR      # signed in already
    python3 scripts/ui-coverage/lang-crawl.py … --only drive,mail                              # some tiles only

WHY THIS EXISTS

The owner (msg 4658, 2026-12-13): an American client must never see Hebrew, an Israeli client never English.
The office has one fact for it (`language:` → `/api/language`, context/dgo/platform-language.md), and
`scripts/refactor/lang-coverage.py` counts source lines no `L()` covers — but a source count is not the screen:
it misses what a server writes, a page an app builds from data, and a third-party engine, and it counts lines
nobody sees. So an English office shipped Hebrew and nobody was told until a client saw it. This reads the
screen itself, the way the owner does: signed in, at the phone profile (view-profiles.yaml `mobile`), every tile
the office lists in `/api/modules`, the home, and the sign-in page.

WHAT IT COUNTS

The other script is Hebrew letters in an `en` office and Latin letters in a `he` office. For each frame of a
screen (the shell, and the app framed in it — a hidden frame is not the screen), every text node and the
attributes a person reads (`placeholder`, `alt`, a button's `value`, the tab's title) are classified:

  · visible — rendered, in the viewport's width (an off-canvas drawer is not), below the fold included;
  · option  — an `<option>` of a visible `<select>`: one tap away, so it counts as visible;
  · hidden  — in the page but not shown now (a closed drawer, a tooltip `title`, an `aria-label`): what the
              next tap shows. Reported, not failed on.

A string is allowed when nothing of the other script is left after removing the tokens of
`lang-crawl.yaml` (a language's own name in a switcher, brand names, addresses).

Exit: 0 when no screen shows a visible letter of the other script, 1 when one does, 2 when the crawl itself
could not run (no sign-in, no tiles) — a crawl that read nothing is never green.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import Error as PWError, sync_playwright

HERE = Path(__file__).resolve().parent
SCREEN_S = float(os.getenv("DGO_LANG_CRAWL_SCREEN_S") or 180)      # one screen's time, its two tries at opening included
SCRIPT = {"en": r"[֐-׿]", "he": r"[A-Za-z]"}
# it prints the other script's letters: UTF-8 out, whatever the console's own code page (G10)
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

#: Read inside every frame: each run of text that carries the other script, with where it is and whether a
#: person sees it now. Open shadow roots are walked too (a web component's text is on the screen like any other).
COLLECT_JS = r"""
(args) => {
  const HAS = new RegExp(args.rx), ALL = new RegExp(args.rx, 'g');
  const W = window.innerWidth, out = [], seen = new Set();
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
  const up = e => e.parentElement || (e.parentNode && e.parentNode.host) || null;
  const where = el => {
    const parts = [];
    for (let e = el, i = 0; e && e.nodeType === 1 && i < 3; e = up(e), i++) {
      let s = e.tagName.toLowerCase();
      if (e.id) s += '#' + e.id;
      else if (e.classList && e.classList.length) s += '.' + [...e.classList].slice(0, 2).join('.');
      parts.unshift(s);
    }
    return parts.join('>');
  };
  // why a person does not see it now ('' = they do): the reason rides on the row, so a wrong verdict is visible
  let why = '';
  const box = (el, node) => {
    if (el.checkVisibility && !el.checkVisibility({checkVisibilityCSS: true})) { why = 'css'; return false; }
    if (el.checkVisibility && !el.checkVisibility({checkOpacity: true})) { why = 'opacity'; return false; }
    let r;
    if (node) { const g = document.createRange(); g.selectNodeContents(node); r = g.getBoundingClientRect(); }
    else r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) { why = 'size'; return false; }
    if (r.right <= 0 || r.left >= W) { why = 'offcanvas'; return false; }
    why = '';
    return true;
  };
  const add = (text, el, kind, how) => {
    text = (text || '').replace(/\s+/g, ' ').trim();
    if (!text || !HAS.test(text)) return;
    const w = where(el), key = how + '|' + kind + '|' + text + '|' + w;
    if (seen.has(key)) return;
    seen.add(key);
    const never = kind === 'alt' || kind === 'title-attr' || kind === 'aria-label' || el.tagName.toLowerCase() === 'title';
    out.push({text: text.slice(0, 200), where: w, kind, how, why: how !== 'hidden' ? '' : never ? kind : (why || kind),
              letters: (text.match(ALL) || []).length});
  };
  const walk = root => {
    const tw = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
      {acceptNode: n => (n.nodeType === 1 && SKIP.has(n.tagName)) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      if (n.nodeType === 3) {
        const el = up(n);
        if (!el || !HAS.test(n.data)) continue;
        const sel = el.closest && el.closest('select');
        if (el.tagName.toLowerCase() === 'title' && el.closest('svg')) add(n.data, el, 'text', 'hidden');
        else if (sel) add(n.data, el, 'option', box(sel) ? 'option' : 'hidden');
        else add(n.data, el, 'text', box(el, n) ? 'visible' : 'hidden');
        continue;
      }
      if (n.shadowRoot) walk(n.shadowRoot);
      const tag = n.tagName;
      if (n.hasAttribute('placeholder')) add(n.getAttribute('placeholder'), n, 'placeholder', box(n) ? 'visible' : 'hidden');
      if (tag === 'IMG' && n.hasAttribute('alt')) add(n.getAttribute('alt'), n, 'alt', 'hidden');
      if (tag === 'INPUT' && /^(button|submit|reset)$/i.test(n.type)) add(n.value, n, 'value', box(n) ? 'visible' : 'hidden');
      if (n.hasAttribute('title')) add(n.getAttribute('title'), n, 'title-attr', 'hidden');
      if (n.hasAttribute('aria-label')) add(n.getAttribute('aria-label'), n, 'aria-label', 'hidden');
    }
  };
  if (document.body) walk(document.body);
  if (args.top) add(document.title, document.documentElement, 'tab-title', 'visible');
  return {url: location.href, lang: document.documentElement.lang || '', dir: document.documentElement.dir || '',
          meta: (document.querySelector('meta[name="bina-lang"]') || {}).content || '', items: out,
          chars: (document.body && document.body.innerText || '').length};
}
"""


def profile(name):
    doc = yaml.safe_load((HERE / "view-profiles.yaml").read_text(encoding="utf-8"))
    p = doc["profiles"][name]
    kw = {"viewport": {"width": p["width"], "height": p["height"]}, "device_scale_factor": p.get("dsf", 1),
          "is_mobile": bool(p.get("is_mobile")), "has_touch": bool(p.get("has_touch")),
          "ignore_https_errors": True}
    if p.get("user_agent"):
        kw["user_agent"] = p["user_agent"]
    return kw


def allowlist(lang):
    path = HERE / "lang-crawl.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return [re.compile(x) for x in ((doc or {}).get("allow") or {}).get(lang, [])]


def left_after_allow(text, rx, allow):
    for a in allow:
        text = a.sub(" ", text)
    return len(re.findall(rx, text))


def settle(page, budget=35.0):
    """Wait until every frame's text stops growing: an SPA paints its list a moment after `load`, and a page
    that fetches its data from a slow server paints it seconds later. The first version waited for 2 s of
    quiet and read digital-assets at 143 characters, its screenshot a moment later a screen full of words
    (EXW, 2026-12-13). So: 4 s of quiet, never before 3 s, and a frame still at 0 characters (an engine's
    bundle still loading — n8n, Plane) is not quiet yet."""
    try:
        page.wait_for_load_state("load", timeout=budget * 1000)
    except PWError:
        pass
    start = time.time()
    end, last, same = start + budget, None, 0
    while time.time() < end:
        sizes = []
        for f in page.frames:
            if not frame_shown(f):
                continue
            try:
                sizes.append(f.evaluate("() => (document.body && document.body.innerText || '').length"))
            except PWError:
                pass
        same = same + 1 if sizes == last else 0
        last = sizes
        if same >= 6 and time.time() - start >= 3 and all(sizes):
            return
        page.wait_for_timeout(700)


def frame_shown(frame):
    if frame.parent_frame is None:
        return True
    try:
        el = frame.frame_element()
        return el.is_visible() and el.bounding_box() is not None
    except PWError:
        return False


def note(out, **said):
    """One line of what this crawl has done so far (done.jsonl): a crawl that is started again goes on from it."""
    with (out / "done.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(said, ensure_ascii=False) + "\n")


def noted(out):
    path = out / "done.jsonl"
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def supervise(argv, out):
    """Run the crawl as a child, and end it when one screen takes longer than SCREEN_S: a page that holds its thread
    (Sky City drawn in software on the Dell, 476 s and 2,417 s, 2026-12-29) answers no timeout of Playwright's. The
    child goes, not the browser's own processes (AppArmor refuses that on the Dell): a browser whose driver is gone
    ends by itself. The next child is signed in by the saved state and goes on from done.jsonl."""
    (out / "done.jsonl").unlink(missing_ok=True)
    while True:
        child = subprocess.Popen([sys.executable, __file__, *argv, "--child"], start_new_session=True)
        try:
            began, on = time.time(), None
            while child.poll() is None:
                time.sleep(1)
                last = (noted(out) or [{}])[-1]
                if last.get("now") != on:
                    on, began = last.get("now"), time.time()
                if on and time.time() - began > SCREEN_S:
                    break
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        if child.returncode != -signal.SIGKILL or not on:
            return child.returncode
        why = f"over its {SCREEN_S:.0f} s"
        note(out, line={"screen": on, "app": on, "frames": [], "url": "", "seconds": round(time.time() - began, 1), "unread": why}, rows=[])
        print(f"[lang-crawl] {on:<18} NOT READ: {why}", flush=True)
        if (out / "state.json").exists() and "--enter" in argv:       # the link was good once
            k = argv.index("--enter")
            argv = argv[:k] + argv[k + 2:] + ["--state", str(out / "state.json")]


def unread(frames, app, card):
    """Why an app's screen was NOT read, or "": 37 of 86 screens of a Hebrew office stood behind the console's «not
    connected» card on 2026-12-29 and were counted as clean (DGO-4766)."""
    if card:
        return "the console's card stands in its place: " + card
    own = [f for f in frames if f.get("app") == app]
    if own:
        return "" if any(f.get("chars") for f in own) else "its frame stayed empty"
    if not any(f.get("chars", 0) >= 60 for f in frames):      # a screen of the console's own (settings) has its words there
        return "no frame of it, and nothing written in its place"
    return ""


CARD_JS = """() => { const c = [...document.querySelectorAll('.xn .xn-card')].find(e => e.checkVisibility
  ? e.checkVisibility() : e.offsetParent); const s = c && (c.querySelector('.xn-sub') || c);
  return s ? s.innerText.trim().replace(/\\s+/g, ' ').slice(0, 120) || 'a card' : ''; }"""


def read_screen(page, screen, app, rx, allow, shots):
    rows, frames = [], []
    for f in page.frames:
        if not frame_shown(f) or f.url in ("", "about:blank"):
            continue
        try:
            got = f.evaluate(COLLECT_JS, {"rx": rx, "top": f.parent_frame is None})
        except PWError as e:
            frames.append({"url": f.url, "error": str(e).splitlines()[0][:200]})
            continue
        owner = "console" if f.parent_frame is None and app != "forward-auth" else app
        frames.append({"url": got["url"], "lang": got["lang"], "dir": got["dir"], "meta": got["meta"],
                       "chars": got["chars"], "app": owner})
        for it in got["items"]:
            if left_after_allow(it["text"], rx, allow) == 0:
                continue
            rows.append(dict(it, app=owner, screen=screen, frame=urlsplit(got["url"]).netloc + urlsplit(got["url"]).path))
    if shots:
        name = re.sub(r"[^a-z0-9.-]+", "_", f"{app}__{screen}".lower())
        try:
            page.screenshot(path=str(shots / f"{name}.png"), scale="css")
        except PWError:
            pass
    return rows, frames


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--console", required=True, help="https://console.<domain>")
    ap.add_argument("--enter", help="a one-time sign-in link (dgo forward-auth enter-link, on the office)")
    ap.add_argument("--state", help="a Playwright storage state of a signed-in browser (written after --enter)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default="mobile")
    ap.add_argument("--lang", help="the office's language (default: its own /api/language)")
    ap.add_argument("--only", help="comma-separated tile ids")
    ap.add_argument("--no-shots", action="store_true")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)      # supervise()'s own
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if not a.child:
        return supervise(sys.argv[1:], out)
    shots = None if a.no_shots else out / "shots"
    if shots:
        shots.mkdir(exist_ok=True)
    console = a.console.rstrip("/")
    kw = profile(a.profile)
    exe = os.getenv("UI_CHROME_BIN") or None
    report = {"console": console, "profile": a.profile, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "screens": [], "rows": []}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe,
                                    args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        # the sign-in page first, in a browser that has no session: what a person sees before anything else
        anon = browser.new_context(**kw)
        page = anon.new_page()
        lang = a.lang
        try:
            page.goto(console + "/", wait_until="domcontentloaded", timeout=30000)
            settle(page, 12)
            if not lang:
                lang = (page.evaluate("() => document.documentElement.lang") or "").split("-")[0]
        except PWError as e:
            print(f"[lang-crawl] the sign-in page did not open: {e}", file=sys.stderr)
        signin_page = page
        ctx_kw = dict(kw, storage_state=a.state) if a.state and Path(a.state).exists() else kw
        ctx = browser.new_context(**ctx_kw)
        main_page = ctx.new_page()
        if a.enter:
            main_page.goto(a.enter, wait_until="domcontentloaded", timeout=30000)
            settle(main_page, 10)
            ctx.storage_state(path=str(out / "state.json"))
        try:
            api = json.loads(main_page.evaluate(
                "async (u) => { const r = await fetch(u + '/api/language', {credentials: 'include'}); return await r.text(); }",
                console) or "{}") if main_page.url.startswith(console) else {}
        except (PWError, ValueError):
            api = {}
        if not main_page.url.startswith(console):
            main_page.goto(console + "/", wait_until="domcontentloaded", timeout=30000)
            settle(main_page, 10)
            try:
                api = json.loads(main_page.evaluate(
                    "async () => { const r = await fetch('/api/language'); return await r.text(); }") or "{}")
            except (PWError, ValueError):
                api = {}
        lang = a.lang or api.get("active") or lang or "he"
        rx = SCRIPT.get(lang)
        if not rx:
            print(f"[lang-crawl] no script known for language «{lang}»", file=sys.stderr)
            return 2
        allow = allowlist(lang)
        report.update(lang=lang, api_language=api)
        print(f"[lang-crawl] {console} · language {lang} · profile {a.profile} · other script {rx}")

        rows, frames = read_screen(signin_page, "sign-in", "forward-auth", rx, allow, shots)
        report["screens"].append({"screen": "sign-in", "app": "forward-auth", "frames": frames, "url": signin_page.url})
        report["rows"] += rows
        anon.close()

        try:
            mods = main_page.evaluate("async () => { const r = await fetch('/api/modules'); return (await r.json()).modules; }")
        except PWError as e:
            print(f"[lang-crawl] /api/modules did not answer (signed in?): {e}", file=sys.stderr)
            return 2
        if not mods:
            print("[lang-crawl] the office lists no tiles — signed in?", file=sys.stderr)
            return 2
        only = set((a.only or "").split(",")) - {""}
        screens = [("home", "console", "/")] + [
            (m["id"], m["id"], "/#/m/" + m["id"]) for m in mods if not only or m["id"] in only]

        def visit(screen, app, path):
            """One screen → (rows, the report's line of it)."""
            t0, rows, frames, card = time.time(), [], [], ""
            page = ctx.new_page()
            try:
                rows, frames, card = look(page, screen, app, path)
            except PWError as e:
                print(f"[lang-crawl] {screen}: {str(e).splitlines()[0][:160]}", file=sys.stderr)
            line = {"screen": screen, "app": app, "frames": frames, "url": page.url, "seconds": round(time.time() - t0, 1)}
            why = unread(frames, app, card) if app != "console" else ""
            if why:
                line["unread"] = why
            page.close()
            return rows, line

        def look(page, screen, app, path):
            # a slow moment of the server is not a clean screen: one more try, longer, before reading what is there
            for wait in (30000, 60000):
                try:
                    page.goto(console + path, wait_until="domcontentloaded", timeout=wait)
                    break
                except PWError as e:
                    print(f"[lang-crawl] {screen}: {str(e).splitlines()[0]}", file=sys.stderr)
            settle(page)
            try:
                card = page.evaluate(CARD_JS) or ""
            except PWError:
                card = ""
            rows, frames = read_screen(page, screen, app, rx, allow, shots)
            return rows, frames, card

        # a screen that did not open is asked once more, after all the others: a linked office is often back by then
        past = noted(out)
        done, once = {n["line"]["screen"] for n in past if "line" in n}, {n["once"] for n in past if "once" in n}
        for n in past:
            if "line" in n:
                report["screens"].append(n["line"])
                report["rows"] += n["rows"]
        again = [one for one in screens if one[0] in once - done]
        for turn, todo in ((1, [one for one in screens if one[0] not in done | once]), (2, again)):
            for one in todo:
                note(out, now=one[0])
                rows, line = visit(*one)
                if turn == 1 and "unread" in line:
                    again.append(one)
                    note(out, once=one[0])
                    print(f"[lang-crawl] {one[0]:<18} not read yet ({line['unread']}) · asked again at the end", flush=True)
                    continue
                report["screens"].append(line)
                report["rows"] += rows
                note(out, line=line, rows=rows)
                vis = sum(1 for r in rows if r["how"] != "hidden")
                print(f"[lang-crawl] {one[0]:<18} {vis:>4} shown · {len(rows) - vis:>4} hidden · {len(line['frames'])} frame(s)"
                      f" · {line['seconds']:.0f}s" + (f" · NOT READ: {line['unread']}" if "unread" in line else ""), flush=True)
        note(out, now=None)
        ctx.close()
        browser.close()

    # the console's shell repeats on every screen: count each string of an app once, on the first screen it shows
    per_app, seen = {}, set()
    for r in report["rows"]:
        key = (r["app"], r["how"] != "hidden", r["text"], r["where"])
        if key in seen:
            continue
        seen.add(key)
        s = per_app.setdefault(r["app"], {"shown": 0, "hidden": 0, "letters": 0, "screens": set()})
        if r["how"] == "hidden":
            s["hidden"] += 1
        else:
            s["shown"] += 1
            s["letters"] += r["letters"]
            s["screens"].add(r["screen"])
    report["apps"] = {k: dict(v, screens=sorted(v["screens"])) for k, v in sorted(per_app.items())}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    shown_total = sum(v["shown"] for v in per_app.values())
    print(f"\n[lang-crawl] {'app':<18} {'shown':>6} {'letters':>8} {'hidden':>7}  screens")
    for k, v in report["apps"].items():
        print(f"[lang-crawl] {k:<18} {v['shown']:>6} {v['letters']:>8} {v['hidden']:>7}  {','.join(v['screens'])}")
    lost = [s["screen"] for s in report["screens"] if "unread" in s]
    print(f"[lang-crawl] {len(report['screens']) - len(lost)} screens read · {shown_total} distinct strings of the other"
          f" script shown · {len(lost)} NOT read{': ' + ', '.join(lost) if lost else ''} · report {out / 'report.json'}")
    return 1 if shown_total else 3 if lost else 0      # 3: nothing found, and not everything was read — not clean


if __name__ == "__main__":
    sys.exit(main())
