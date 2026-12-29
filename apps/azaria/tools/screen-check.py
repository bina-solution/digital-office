#!/usr/bin/env python3
"""screen-check — Azaria's screen as a person meets it when the DGO is slow, fails, or was open a moment ago (DGO-4534).

The owner, msg 8941, with two photos of his phone: a drawer that said «הכל 0» over an empty list while the list was still
on its way, and a conversation that stayed on «טוען את השיחה…» over an empty screen. This runs the real page (web/) in a
real Chromium against a stand-in door whose answers are held back, refused or cut on demand, and reads what is on the
screen meanwhile. No DGO, no network, no model.

    docker run --rm --network none --memory 900m --cpus 2 --shm-size 256m -v <checkout, its real path>:/r:ro \\
        -v <folder with markdown-it.min.js>:/vendor:ro [-v <folder>:/shots] --entrypoint python3 \\
        mydgo-browser42-browser:latest /r/apps/azaria/tools/screen-check.py [--shots /shots] [--only <word>]
"""
import argparse
import datetime
import http.server
import json
import os
import re
import sys
import threading
import time

from playwright.sync_api import sync_playwright

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web")
KIND = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
# what the stand-in door does now: seconds to hold an answer, or the status it refuses with
DOOR = {"list": 0, "thread": 0, "models": 0, "live": 0, "list_status": 200, "thread_status": 200, "who": "a" * 16, "extra": "", "kept": False, "many": 3, "asked": []}


def ago(minutes):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)).isoformat()


TITLES = ["תרוץ על זה בצורה מאוד יסודית", "דוח מע״מ לנובמבר", "למה האתר של דוגמה איטי", "Check the backup of the Dell", "סיכום הפגישה עם לקוח לדוגמה",
          "הצעת מחיר לדוגמה", "חיבור וואטסאפ ליומן", "תמלול ההקלטה מאתמול", "ניקוי התיקייה של החשבוניות", "עדכון הגרסה בשרת", "מה פתוח ומה הבא בתור", "כתבה על תשתית בעברית"]


def rows():
    out = []
    for i, t in enumerate(TITLES * DOOR["many"]):
        claude = i % 3 != 1
        out.append({"id": f"local_{i:03d}" if claude else f"az-{i:03d}", "engine": "claude" if claude else "azaria", "app": "claude-code" if claude else None,
                    "title": t if i < 12 else f"{t} · {i}", "running": i == 0, "waiting": None, "updated_at": ago(4 + min(i * i * 7, 400000 + i)),
                    "model": {"provider": "anthropic", "model": "claude-opus-5-6", "he": "אופוס 5.6"} if claude else {"provider": "deepseek", "model": "deepseek-v4-pro", "he": "דיפסיק V4 פרו"},
                    "turns": 3, "queue": 0, "queue_items": [], "questions": [], "todos": None, "cost": None})
    return out


# each line, and the side it is read from
LINES = [("EXW קיבל את הגרסה, והכול עובד.", "rtl"), ("`test_follow.sh` המלא עוד לא הורץ.", "rtl"), ("DGO-4520 נשארת פתוחה עד שהתוצאה תגיע.", "rtl"),
         ("**Dell** ו-MacBook מקושרים ללשכה.", "rtl"), ("https://example.com/browse/DGO-12/ הקישור לפריט.", "rtl"),
         ("The backup of the Dell ran at 02:00.", "ltr"), ("Send the report to לשכה before noon today.", "ltr"), ("רגיל בעברית, עם Docker באמצע.", "rtl")]


def events(sid):
    if sid == "local_dir":
        return [{"seq": 1, "at": ago(9), "type": "turn.start"}, {"seq": 2, "at": ago(9), "type": "user", "text": "EXW עלה לגרסה החדשה?", "source": "user"},
                {"seq": 3, "at": ago(8), "type": "assistant", "text": "\n\n".join(t for t, _ in LINES) + "\n\n- DGO-1 ראשון ברשימה\n- שני\n\n| App | מצב |\n|---|---|\n| Drive | עובד מצוין עכשיו |"},
                {"seq": 4, "at": ago(8), "type": "turn.end", "reason": "stop"}]
    e, n = [], 0

    def add(**k):
        nonlocal n
        n += 1
        e.append({"seq": n, "at": ago(40 - n), **k})
    for i in range(4):
        add(type="turn.start")
        add(type="user", text=["תבדוק למה הדוח של נובמבר לא נסגר", "ומה עם החשבונית של חברת החשמל?", "תסדר את זה ותשלח לי סיכום", "מצוין. יש עוד משהו פתוח?"][i], source="user")
        add(type="reasoning", text="לבדוק את הדוח ואת הקבצים שלו")
        add(type="tool.call", id=f"c{i}", name="Read", input={"file_path": "/דוחות/נובמבר.xlsx"})
        add(type="tool.result", id=f"c{i}", output="ok")
        add(type="assistant", text=["הדוח לא נסגר כי **שתי חשבוניות** חסרות מספר הקצאה:\n\n- חברת החשמל, 412.50 ₪\n- ספק התקשורת, 189 ₪\n\nשתיהן נמצאות בתיקייה, ואפשר להשלים אותן עכשיו.",
                                    "היא הגיעה במייל ב-3 בדצמבר, ולא נקלטה כי הקובץ היה סרוק. קלטתי אותה שוב, והסכום נקרא נכון.",
                                    "סידרתי. הדוח סגור, והסיכום אצלך:\n\n| סעיף | סכום |\n|---|---|\n| עסקאות | 48,200 ₪ |\n| תשומות | 12,730 ₪ |",
                                    "לא. הכול סגור עד סוף נובמבר."][i])
        add(type="turn.end", reason="stop")
    return e


MODELS = {"azaria": {"default": {"provider": "deepseek", "model": "deepseek-v4-pro"}, "routableProviders": ["deepseek"], "refusingProviders": [],
                     "groups": [{"id": "deepseek", "name": "DeepSeek", "he": "דיפסיק", "pick": "deepseek-v4-pro", "models": [{"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"}, {"id": "deepseek-v4-flash", "name": "DeepSeek V4 Flash"}]}]},
          "claudes": [{"id": "claude-code", "kind": "code", "installed": True, "signed_in": True, "name": {"he": "קלוד קוד", "en": "Claude Code"},
                       "catalog": {"models": [{"id": "claude-opus-5-6", "name": "Opus 5.6"}, {"id": "claude-sonnet-5-6", "name": "Sonnet 5.6"}], "modes": None}, "composer": None}],
          "remote_claudes": [], "computers": {}, "faces": {k: {"engine": "claude", "app": "claude-code", "model": "claude-opus-5-6", **({} if k in ("default", "chat") else {"follow": True})} for k in ("default", "chat", "widget", "press", "group", "live")}}
MODELS["claude"] = MODELS["claudes"][0]
LIVE = {"live": False, "at": "18:00", "since": "", "now": None, "cells": [], "last": {}}


class Door(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def say(self, status, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        try:
            self.send_response(status); self.send_header("content-type", kind); self.send_header("content-length", str(len(body))); self.send_header("cache-control", "no-store")
            self.end_headers(); self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def hold(self, name):
        until = time.time() + DOOR[name]
        while time.time() < until and DOOR[name]:                  # a check that lets go is answered at once
            time.sleep(0.02)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.say(200, {})

    def do_GET(self):
        p = self.path.split("?")[0]
        DOOR["asked"].append((time.time(), self.path))
        if p in ("/", "/index.html"):
            page = open(os.path.join(WEB, "index.html"), encoding="utf8").read().replace("<head>", f'<head><meta name="azaria-who" content="{DOOR["who"]}">', 1)
            return self.say(200, page.encode(), KIND[".html"])
        if p.startswith("/app/vendor/"):
            f = os.path.join(args.vendor, os.path.basename(p))
            return self.say(200, open(f, "rb").read(), KIND[".js"]) if os.path.exists(f) else self.say(404, {})
        if p.startswith("/app/"):
            f = os.path.join(WEB, os.path.basename(p))
            return self.say(200, open(f, "rb").read(), KIND[os.path.splitext(f)[1]]) if os.path.exists(f) else self.say(404, {})
        if p == "/ui/sessions":
            self.hold("list")
            if DOOR["list_status"] != 200:
                return self.say(DOOR["list_status"], {"error": "הרשימה לא ענתה"})
            more = [{**rows()[2], "id": DOOR["extra"], "title": "השיחה מהקישור"}] if DOOR["extra"] else []
            return self.say(200, {"sessions": more + rows(), "engines": {"azaria": {"ok": True, **({"kept": True} if DOOR["kept"] else {})}, "claude": {"ok": True}, "claudes": {"claude-code": {"ok": True}}}})
        if p == "/ui/models":
            self.hold("models"); return self.say(200, MODELS)
        if p == "/ui/live":
            self.hold("live"); return self.say(200, LIVE)
        if p == "/ui/providers":
            return self.say(200, {"cloud": [], "local": [], "claudes": MODELS["claudes"]})
        m = re.match(r"/ui/sessions/([^/]+)/(messages|stream)$", p)
        if m and m[2] == "messages":
            self.hold("thread")
            if DOOR["thread_status"] != 200:
                return self.say(DOOR["thread_status"], {"error": "יישום קלוד לא ענה בזמן."})
            return self.say(200, {"id": m[1], "engine": "claude" if m[1].startswith("local_") else "azaria", "events": events(m[1]), "more": False})
        if m:
            self.send_response(200); self.send_header("content-type", "text/event-stream"); self.send_header("cache-control", "no-store"); self.end_headers()
            try:
                while True:
                    self.wfile.write(b": .\n\n"); self.wfile.flush(); time.sleep(1)
            except OSError:
                self.close_connection = True
            return None
        return self.say(404, {"error": "no such path"})


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a):
        pass


fails, args = 0, None
PHONE, DESK = {"width": 412, "height": 870}, {"width": 1440, "height": 900}
# the drawn colour of an element over what stands behind it: a skeleton in the ground's own colour is no skeleton
SEEN = """(sel) => { const n = document.querySelector(sel); if (!n) return 'none';
  const r = n.getBoundingClientRect(); if (r.width < 8 || r.height < 4 || r.right <= 0 || r.left >= innerWidth) return 'no size';
  const bg = (e) => { const s = getComputedStyle(e); return s.backgroundImage !== 'none' ? s.backgroundImage : s.backgroundColor; };
  let o = 1; for (let e = n; e; e = e.parentElement) o *= Number(getComputedStyle(e).opacity); if (o < .5) return 'faint ' + o;
  const mine = bg(n); let p = n.parentElement; while (p && /rgba\\(0, 0, 0, 0\\)/.test(bg(p))) p = p.parentElement;
  return mine === (p ? bg(p) : '') ? 'same as its ground ' + mine : 'seen'; }"""


def check(ok, what, got=""):
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + what + ("" if ok else f"  — {got}"), flush=True)


def reset(**k):
    DOOR.update({"list": 0, "thread": 0, "models": 0, "live": 0, "list_status": 200, "thread_status": 200, "who": "a" * 16, "extra": "", "kept": False, "many": 3}); DOOR.update(k); DOOR["asked"].clear()


def shot(page, name):
    if args.shots:
        page.screenshot(path=os.path.join(args.shots, name + ".png"))


def new(browser, size, dark=False, **k):
    phone = size["width"] < 760
    c = browser.new_context(viewport=size, device_scale_factor=2 if phone else 1, has_touch=phone, is_mobile=phone, locale="he-IL", color_scheme="dark" if dark else "light", **k)
    p = c.new_page(); p.set_default_timeout(30000)
    p.on("pageerror", lambda e: check(False, "no error on the page", str(e)[:200]))
    return c, p


def text(p, sel="#body"):
    return p.evaluate("(s) => (document.querySelector(s) || {}).innerText || ''", sel)


def drawer(p):
    p.click("[data-act=drawer]"); p.wait_for_timeout(420)


# ── the checks, each from a page and a door of its own ────────────────────────────────────────────
def slow_list(b, url):
    reset(list=60, live=60)
    c, p = new(b, PHONE); p.goto(url); p.wait_for_selector("#cwrap textarea"); drawer(p)
    shot(p, "phone-list-loading")
    check(p.evaluate(SEEN, "#rows .skel") == "seen", "a list on its way is drawn as rows on their way", p.evaluate(SEEN, "#rows .skel"))
    check("0" not in text(p, "#chips"), "…and no count is said before there is one", text(p, "#chips"))
    DOOR["list"] = 0; p.wait_for_selector(".row"); p.wait_for_timeout(250); shot(p, "phone-list")
    check("36" in text(p, "#chips"), "the count comes with the list", text(p, "#chips")); c.close()


def long_list(b, url):
    # the owner's own list is 1,415 conversations: it opens with what the screen holds, and the rest comes as he goes
    reset(many=118)
    c, p = new(b, PHONE); p.goto(url); p.wait_for_selector("#cwrap textarea"); p.wait_for_timeout(900)
    t = time.time(); p.click("[data-act=drawer]"); p.wait_for_selector(".row"); took = int((time.time() - t) * 1000); p.wait_for_timeout(420)
    n = lambda: p.locator("#rows .row").count()
    check(n() <= 120 and "1416" in text(p, "#chips"), f"1,416 conversations are counted, and only the near ones are drawn ({took} ms)", (n(), text(p, "#chips")))
    first = n()
    for _ in range(4): p.evaluate("document.getElementById('rows').scrollTop = 1e9"); p.wait_for_timeout(200)
    check(n() > first + 150, "…the rest comes as he scrolls", (first, n())); shot(p, "phone-list-scrolled")
    p.fill("#q", "· 1400"); p.wait_for_timeout(300)
    check(n() == 1 and "1400" in text(p, "#rows"), "…and the search finds one that was never drawn", text(p, "#rows")[:120]); p.fill("#q", ""); p.wait_for_timeout(300)
    check(n() == first and p.evaluate("document.getElementById('rows').scrollTop") == 0, "…and after it the list is at its top again", (n(), first)); c.close()


def directions(b, url):
    reset()
    c, p = new(b, PHONE); p.goto(url + "?s=local_dir"); p.wait_for_selector(".msg-a"); p.wait_for_timeout(500); shot(p, "phone-directions")
    got = p.evaluate("[...document.querySelectorAll('.msg-a .md > p')].map((e) => getComputedStyle(e).direction)")
    wrong = [t for (t, want), g in zip(LINES, got) if g != want]
    check(len(got) == len(LINES) and not wrong, "a line is read by its words, not by the name or the code it opens with", wrong or got)
    side = lambda sel: p.evaluate("(s) => { const e = document.querySelector(s); return e && getComputedStyle(e).direction; }", sel)
    check((side(".msg-u"), side(".msg-a ul"), side(".msg-a table")) == ("rtl", "rtl", "rtl"), "…and so are his own words, a list and a table", (side(".msg-u"), side(".msg-a ul"), side(".msg-a table")))
    p.evaluate("document.querySelectorAll('.msg-a .md > p').forEach((e) => { e.style.width = '3.2em'; })")
    check(p.evaluate("[...document.querySelectorAll('.msg-a .ref')].length > 0 && [...document.querySelectorAll('.msg-a .ref')].every((e) => e.getClientRects().length === 1)"), "a reference is never broken at its hyphen")
    check(p.evaluate("!document.querySelector('.msg-a a .ref') && document.querySelector('.msg-a a').textContent.endsWith('/DGO-12/')") and side(".msg-a a") == "ltr", "…and an address stays one address, read from the left"); c.close()


# how much of the screen a thumb has for each control: the points above and below its middle that still press it
# (a sheet's handle is not counted: its whole head is dragged)
THUMB = """(root) => { const out = {}; for (const e of document.querySelectorAll(root + ' button, ' + root + ' summary, ' + root + ' a.btn')) {
  if (e.disabled || e.matches(".bs-grab") || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
  const b = e.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
  if (!b.width || x < 0 || x > innerWidth || y < 24 || y > innerHeight - 24) continue;
  const mine = (d) => { const at = document.elementFromPoint(x, y + d); return !!at && (at === e || e.contains(at)); };
  if (!mine(0)) continue;
  let up = 0, down = 0; while (up < 40 && mine(-up - 1)) up++; while (down < 40 && mine(down + 1)) down++;
  if (up + down + 1 < 43) out[(e.className || e.dataset.act || e.tagName) + ' «' + (e.innerText || e.title || '').trim().slice(0, 18) + '»'] = up + down + 1; }
  return out; }"""


def thumbs(b, url):
    reset()
    c, p = new(b, PHONE); p.goto(url); p.wait_for_timeout(600)
    small = lambda name, root="#app": (lambda got: check(not got, f"{name}: a thumb finds every control (44 px)", got))(p.evaluate(THUMB, root))
    small("home"); drawer(p); p.wait_for_selector(".row"); small("the list", "#side")
    p.click(".row >> nth=0"); p.wait_for_selector(".msg-u"); p.wait_for_timeout(500); small("a conversation"); shot(p, "phone-thumbs")
    p.click(".pill.cl"); p.wait_for_timeout(500); small("the models", "body"); p.keyboard.press("Escape"); p.wait_for_timeout(300)
    drawer(p); p.click("[data-cfg=open]"); p.wait_for_timeout(500); small("the settings"); c.close()


def slow_thread(b, url):
    reset(thread=60)
    c, p = new(b, PHONE); p.goto(url); drawer(p); p.wait_for_selector(".row"); p.click(".row >> nth=0"); p.wait_for_timeout(700)
    shot(p, "phone-thread-loading")
    check(p.evaluate(SEEN, "#body .skel") == "seen", "a conversation on its way is drawn as one", p.evaluate(SEEN, "#body .skel"))
    p.wait_for_timeout(6500); shot(p, "phone-thread-slow")
    check(bool(p.query_selector("#body .slow")), "…and when it takes long, the screen says so", text(p))
    DOOR["thread"] = 0; p.wait_for_selector(".msg-u"); p.wait_for_timeout(300); shot(p, "phone-thread")
    check(not p.query_selector("#body .skel"), "the conversation takes the skeleton's place"); c.close()


def failed_thread(b, url):
    reset(thread_status=502)
    c, p = new(b, PHONE); p.goto(url); drawer(p); p.wait_for_selector(".row"); p.click(".row >> nth=3"); p.wait_for_timeout(700)
    shot(p, "phone-thread-failed")
    again = p.query_selector("#body [data-act=reopen]")
    check(bool(again), "a conversation that did not come says why, with a way to ask again", text(p) or "(an empty screen)")
    DOOR["thread_status"] = 200
    if again:
        again.click(); p.wait_for_selector(".msg-u")
        check(True, "…and asking again opens it")
    c.close()


def failed_list(b, url):
    reset(list_status=502)
    c, p = new(b, PHONE); p.goto(url); drawer(p); p.wait_for_timeout(500); shot(p, "phone-list-failed")
    check("עדיין אין שיחות" not in text(p, "#rows"), "a list that did not come is not called «no conversations»", text(p, "#rows"))
    check(bool(p.query_selector("#rows [data-act=relist]")), "…and can be asked for again", text(p, "#rows"))
    DOOR["list_status"] = 200
    if p.query_selector("#rows [data-act=relist]"):
        p.click("#rows [data-act=relist]"); p.wait_for_selector(".row"); check(True, "…and comes")
    c.close()


def seen_before(b, url):
    reset()
    c, p = new(b, PHONE); p.goto(url); drawer(p); p.wait_for_selector(".row"); p.click(".row >> nth=0"); p.wait_for_selector(".msg-u"); p.wait_for_timeout(900)
    reset(list=60, thread=60, models=60, live=60)
    t = time.time(); p.goto(url)
    p.click("[data-act=drawer]")
    try: p.wait_for_selector(".row", timeout=2500)
    except Exception: pass
    took = int((time.time() - t) * 1000)
    check(bool(p.query_selector(".row")), f"opened again, the list is there before the DGO answers ({took} ms)", text(p, "#rows") or "(empty)")
    p.wait_for_timeout(350); shot(p, "phone-list-kept")
    if p.query_selector(".row"):
        p.click(".row >> nth=0")
        try: p.wait_for_selector(".msg-u", timeout=1500)
        except Exception: pass
        shot(p, "phone-thread-kept")
        check(bool(p.query_selector(".msg-u")), "…and so is a conversation that was open", text(p))
        check(not p.query_selector("#rows .dot.run"), "…and a list from before says of nobody that they work now")
    # by its own address, with nothing answering
    p.goto(url + "?s=local_000")
    try: p.wait_for_selector(".msg-u", timeout=2500)
    except Exception: pass
    check(bool(p.query_selector(".msg-u")), "a link to a conversation opens it the same way", text(p))
    # signed out: nothing of it stays on the device
    reset(list_status=401); p.goto(url); p.wait_for_timeout(600)
    reset(list=60, thread=60); p.goto(url); p.wait_for_timeout(700); drawer(p)
    check(not p.query_selector(".row"), "signed out, nothing of it stays on the device"); c.close()


def link_and_choice(b, url):
    # the device's list does not name the link's conversation yet; he taps another one, and then the DGO's list comes
    reset()
    c, p = new(b, PHONE); p.goto(url); drawer(p); p.wait_for_selector(".row"); p.wait_for_timeout(1000)
    reset(list=60, extra="local_900"); p.goto(url + "?s=local_900"); drawer(p); p.wait_for_selector(".row"); p.click(".row >> nth=2"); p.wait_for_selector(".msg-u")
    DOOR["list"] = 0; p.wait_for_timeout(1200)
    check("s=local_002" in p.url and TITLES[2] in text(p, "#top"), "he chose another conversation: the list that comes does not take him from it", (p.url, text(p, "#top")))
    # a conversation newer than the list the DGO kept: it answered, and stays
    reset(kept=True); p.goto(url + "?s=local_901"); p.wait_for_selector(".msg-u"); p.wait_for_timeout(900)
    check(bool(p.query_selector(".msg-u")) and "local_901" in p.url, "a list that does not name it yet does not close it", p.url)
    # what he sends while it is still on its way is on the screen
    reset(thread=60); p.goto(url + "?s=local_902"); p.wait_for_selector("#body .skel"); p.fill("#box", "שלחתי בזמן שזה נטען"); p.click("#send"); p.wait_for_timeout(500)
    check("שלחתי בזמן שזה נטען" in text(p), "a message sent over a conversation on its way is seen", text(p)); c.close()


def someone_else(b, url):
    reset()
    c, p = new(b, PHONE); p.goto(url + "?s=local_000"); p.wait_for_selector(".msg-u"); p.wait_for_timeout(1000)
    reset(list=60, thread=60, who="b" * 16); p.goto(url + "?s=local_000"); p.wait_for_timeout(900)
    check(not p.query_selector(".msg-u"), "another person on this device sees nothing of the first", text(p)[:80])
    drawer(p); check(not p.query_selector(".row"), "…and none of the list"); c.close()


def link_alone(b, url):
    reset(list=3)
    c, p = new(b, PHONE); t = time.time(); p.goto(url + "?s=local_000")
    try: p.wait_for_selector(".msg-u", timeout=2500)
    except Exception: pass
    check(bool(p.query_selector(".msg-u")), f"a link to a conversation does not wait for the list ({int((time.time() - t) * 1000)} ms)", text(p)); c.close()


def screens(b, url):
    reset()
    for size, name in ((PHONE, "phone"), (DESK, "desk")):
        for dark in (False, True):
            c, p = new(b, size, dark); tag = f"{name}{'-dark' if dark else ''}"; p.goto(url); p.wait_for_timeout(500); shot(p, f"{tag}-home")
            p.click(".pill.cl"); p.wait_for_timeout(500); shot(p, f"{tag}-models"); p.keyboard.press("Escape"); p.wait_for_timeout(300)
            if name == "phone": drawer(p); shot(p, f"{tag}-drawer")
            p.wait_for_selector(".row"); p.click(".row >> nth=1"); p.wait_for_selector(".msg-u"); p.wait_for_timeout(300); shot(p, f"{tag}-talk")
            wide = p.evaluate("document.documentElement.scrollWidth - innerWidth"); check(wide <= 0, f"{tag}: nothing slides sideways", wide)
            if name == "phone": drawer(p)
            p.click("[data-cfg=open]"); p.wait_for_timeout(400); shot(p, f"{tag}-settings"); c.close()


def main():
    global args
    a = argparse.ArgumentParser(); a.add_argument("--shots", default=""); a.add_argument("--only", default=""); a.add_argument("--vendor", default="/vendor"); args = a.parse_args()
    s = Server(("127.0.0.1", 0), Door); threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_port}/"
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path="/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None, args=["--no-sandbox", "--disable-dev-shm-usage"])
        for f in (slow_list, long_list, directions, thumbs, slow_thread, failed_thread, failed_list, seen_before, link_alone, link_and_choice, someone_else, screens):
            if args.only and args.only not in f.__name__: continue
            try: f(b, url)
            except Exception as e: check(False, f"{f.__name__} ran to its end", str(e).split("\n")[0][:200])
        b.close()
    print("all well" if not fails else f"{fails} failed", flush=True)
    sys.exit(1 if fails else 0)


main()
