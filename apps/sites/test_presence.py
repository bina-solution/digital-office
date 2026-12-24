"""sites — «חיפוש ושיתוף»: what Google, WhatsApp and Telegram show of a site and of every page (DGO-3589).

Drives the real app through ASGI (its own routing, no network) over a site whose pages sit in the cache AND on a
stand-in machine (files in memory), with a stand-in «זהות» (digital-assets: slots and their active words) and a
stand-in internet for the live read. It checks:

  1. a page's head is read as a crawler reads it: the first title / meta of each kind, the slot that maps each field,
     canonical, noindex, the language, WebSite.name and alternateName of the structured data — and an SVG's
     <title> in the body is not the page's title; a fragment and 404.html are not pages;
  2. the rules: a title wider than Google's 600px line (by width, not letters), a description out of 70–160, a
     description or share title shared with other pages (one other page is said as one), no share picture, a page
     folded into another (canonical elsewhere) or hidden (noindex) — and a canonical on the site's www/bare twin is
     the page itself;
  3. `POST /api/sites/<id>/presence` reaches the section, not the action route declared after it;
  4. a field with no slot: a slot is made in «זהות» (the page's language), its words activated, the mapping AND the
     words written into the page ON THE MACHINE, the cache synced, and exactly that address sent to IndexNow;
  5. a word for one page never changes another: a slot two pages read gets a new one for the page saved;
  6. «כמו בגוגל»: the card's title and description read the Google fields' slots;
  7. a site built from a repository refuses a field with no slot — nothing written anywhere — and saves a mapped
     field's words to «זהות» alone;
  8. the site's names: a mapped name is a new active version of its slot; a language with none gets a slot of its
     own, mapped on that language's home; a name is one per language (DGO-3973): the language's other pages are
     made to say it, a WebSite node that reads no slot says the domain's name, the other languages' names join the
     other names, a page that says another name (or a WebSite node another site name) is warned of, a name saved in
     one language never touches another's, and a built site's pages are never written;
  9. the live read stays on the site's own hosts: a page that is not the site's is refused, a redirect to another
     host is not followed, a share picture on another host is not fetched;
 10. IndexNow sends exactly the addresses it is given, even when no cached file changed.

    python3 apps/sites/test_presence.py
"""
import asyncio
import base64
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SITES_STATE_DIR"] = tempfile.mkdtemp()      # never the app's own state, even inside its image
os.environ["SITES_PUBLIC_DIR"] = tempfile.mkdtemp()
os.environ["SITES_SCHEDULER"] = "0"

import app as sites_app  # noqa: E402
import indexnow  # noqa: E402
import machines  # noqa: E402
import presence  # noqa: E402
import public  # noqa: E402
import store  # noqa: E402

HOST = "www.t.example.co.il"
SITE = {"id": "t", "label": "t", "kind": "static", "machine": "m1", "root": "/opt/bina-sites/t",
        "hosts": [HOST, "t.example.co.il"], "public": {"mode": "office"}, "edge": {"tls": True}}
BUILT = {**SITE, "id": "tb", "root": "/opt/bina-sites/tb", "content": {"type": "git", "repo": "https://x/y.git"}}
LONG = "תיאור ארוך מספיק כדי להיות בטווח שגוגל מציג בלי לחתוך, שבעים עד מאה ושישים תווים בערך."


def page(title, desc="", og_title="", lang="he", extra="", title_attr="", desc_attr="", og_site=""):
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
            f'<title{title_attr}>{title}</title>'
            + (f'<meta name="description"{desc_attr} content="{desc}">' if desc else "")
            + (f'<meta property="og:title" content="{og_title}">' if og_title else "")
            + (f'<meta property="og:site_name" content="{og_site}">' if og_site else "")
            + extra + "</head><body><h1>x</h1></body></html>")


PAGES = {
    "index.html": page("הבית | השם", LONG + " בית", "הבית | השם", title_attr=' data-da="content.website.t.seo-title"',
                       extra='<meta property="og:site_name" data-da-content="identity.product.name" content="השם">'
                             '<meta property="og:image" content="https://www.t.example.co.il/og.png">'
                             '<script type="application/ld+json" data-da-json="WebSite.name=identity.product.name">'
                             '{"@context":"https://schema.org","@graph":[{"@type":"WebSite","name":"השם",'
                             '"alternateName":["A","B"]}]}</script>').replace(
                                 "</body>", '<svg><title>not the title</title></svg></body>'),
    "vision.html": page("חזון | השם", "קצר מדי", "סלוגן הבית"),
    "about.html": page("אודות | השם", "קצר מדי", "סלוגן הבית"),
    "en/index.html": page("Home | The Name", LONG.replace("ת", "t"), lang="en", og_site="The Name"),
    "old.html": page("ישן", LONG + " ישן", extra='<link rel="canonical" href="https://www.t.example.co.il/vision.html">'),
    "twin.html": page("תאום | השם", LONG + " תאום", extra='<link rel="canonical" href="https://t.example.co.il/twin.html">'),
    "hidden.html": page("מוסתר", LONG + " מוסתר", extra='<meta name="robots" content="noindex, follow">'),
    "wide.html": page("W" * 40, LONG + " רחב"),
    "s1.html": page("אחד | השם", LONG + " אחד", desc_attr=' data-da-content="content.website.t.shared-desc"'),
    "s2.html": page("שניים | השם", LONG + " שניים", desc_attr=' data-da-content="content.website.t.shared-desc"'),
    "partial.html": "<div>a fragment a page includes</div>",
    "404.html": page("לא נמצא"),
}

MACHINE: dict = {}                   # remote path → text
SLOTS: dict = {}                     # «זהות»: key → {kind, lang, text}
CALLS: list = []                     # what reached «זהות»
SENT: list = []                      # what reached IndexNow
WRITES: list = []
SLICES: dict = {}                    # a write's base64 slices on the machine, by its temporary file
RACE: list = []                      # run once just before a write's swap: another writer changing the page


def machine_exec(mid, cmd, timeout=None):
    """The machine's shell for presence._read («wc -c < P && cat P»: the file's size and text, else a failed code)
    and for _write's swap (the page moved only while its sha256 is the one read, else exit 3) and its cleanup — the
    shape machines.exec_on returns."""
    for p, t in MACHINE.items():
        if cmd == f"wc -c < {machines.q(p)} && cat {machines.q(p)}":
            return {"code": 0, "stdout": f"{len(t.encode('utf-8'))}\n{t}"}
    m = re.fullmatch(r"base64 -d (\S+)\.b64 > \S+ && h=\$\(sha256sum < (\S+) 2>/dev/null \|\| shasum -a 256 < \S+ "
                     r"2>/dev/null\); h=\$\{h%% \*\}; \[ -n \"\$h\" \] \|\| exit 4; \[ \"\$h\" = ([0-9a-f]{64}) \] \|\| exit 3; "
                     r"\{ chmod --reference=\S+ \S+ 2>/dev/null \|\| chmod 644 \S+; \}; "
                     r"chown --reference=\S+ \S+ 2>/dev/null; mv -f \S+ \S+ && rm -f \S+\.b64", cmd)
    if m:
        tmp, page = shlex.split(m.group(1))[0], shlex.split(m.group(2))[0]
        while RACE:
            RACE.pop()()
        if hashlib.sha256(MACHINE.get(page, "").encode("utf-8")).hexdigest() != m.group(3):
            return {"code": 3, "stdout": ""}
        WRITES.append(page)
        MACHINE[page] = base64.b64decode(SLICES.pop(tmp)).decode("utf-8")
        return {"code": 0, "stdout": ""}
    m = re.fullmatch(r"rm -f (\S+) \S+\.b64", cmd)
    if m:
        SLICES.pop(shlex.split(m.group(1))[0], None)
        return {"code": 0, "stdout": ""}
    return {"code": 1, "stdout": "", "reason": "no such file"}


def machine_run(mid, cmd, timeout=None, what=""):
    """The machine's shell for presence._write's slices: base64 into <dir>/.<P>.dgo-presence.b64. Any other command
    is the test's failure, not a silent success."""
    m = re.fullmatch(r"printf '%s' (\S+) (>>?) (\S+)\.b64", cmd)
    if m:
        tmp = shlex.split(m.group(3))[0]
        if not tmp.rpartition("/")[2].startswith("."):
            raise AssertionError(f"a temporary file the site would serve: {tmp}")
        SLICES[tmp] = (SLICES.get(tmp, "") if m.group(2) == ">>" else "") + shlex.split(m.group(1))[0]
        return {"code": 0, "stdout": ""}
    raise AssertionError(f"a command the machine was not meant to get: {cmd[:120]}")


def ask(method, path, body=None, query=""):
    raw = json.dumps(body).encode() if body is not None else b""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
             "headers": [(b"host", b"sites:8979"), (b"content-type", b"application/json"),
                         (b"x-authentik-username", b"owner-test")],
             "client": ("127.0.0.1", 1), "server": ("sites", 8979)}
    got = {"status": 0, "body": b""}
    sent_body = {"done": False}

    async def receive():
        if sent_body["done"]:
            return {"type": "http.disconnect"}
        sent_body["done"] = True
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            got["status"] = message["status"]
        elif message["type"] == "http.response.body":
            got["body"] += message.get("body", b"")

    asyncio.run(sites_app.app(scope, receive, send))
    try:
        return got["status"], json.loads(got["body"] or b"{}")
    except ValueError:
        return got["status"], {"raw": got["body"][:200]}


class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data


def fake_assets(method, path, **kw):
    CALLS.append((method, path, kw.get("json")))
    body = kw.get("json") or {}
    if method == "GET" and path.startswith("/api/slots/"):
        return Resp(200, {}) if path[len("/api/slots/"):] in SLOTS else Resp(404, {"error": "no"})
    if method == "POST" and path == "/api/slots":
        SLOTS[body["key"]] = {"kind": body.get("kind"), "lang": body.get("lang") or ""}
        return Resp(200, {"key": body["key"]})
    if method == "POST" and path.endswith("/assets"):
        key = path[len("/api/slots/"):-len("/assets")]
        SLOTS.setdefault(key, {"kind": "text", "lang": ""})["text"] = body["text"]
        return Resp(200, {"asset": {"id": f"a-{len(CALLS)}"}})
    return Resp(404)


def the_bundle(force=False):
    return {"generated_at": time.time(), "slots": {k: dict(v) for k, v in SLOTS.items() if "text" in v}}


def remote(site, rel):
    return f"{site['root']}/site/{rel}"


def fake_sync(site, force=False, wait=False):
    root = public.cache_dir(site["id"])
    for path, text in MACHINE.items():
        prefix = f"{site['root']}/site/"
        if path.startswith(prefix):
            target = root / path[len(prefix):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
    public._write_meta(site["id"], {"at": time.time(), "files": len(MACHINE)})
    return {"ok": True}


def seed(site):
    root = public.cache_dir(site["id"])
    for rel, text in PAGES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
        MACHINE[remote(site, rel)] = text
    public._write_meta(site["id"], {"at": time.time()})


def wait_after(sid):
    for _ in range(100):
        if (presence._jobs.get(sid) or {}).get("done"):
            return
        time.sleep(0.05)


def main() -> int:
    store.init()
    for s in (SITE, BUILT):
        store.upsert_site(s)
        seed(s)
    SLOTS.update({"content.website.t.seo-title": {"kind": "text", "lang": "", "text": "הבית | השם"},
                  "identity.product.name": {"kind": "text", "lang": "", "text": "השם"},
                  "content.website.t.shared-desc": {"kind": "text", "lang": "", "text": LONG + " משותף"}})
    public.bundle = the_bundle
    presence._assets = fake_assets
    machines.exec_on = machine_exec
    machines.run = machine_run
    public.sync = fake_sync
    presence.indexnow = types.SimpleNamespace(submit=lambda site, urls=None, **kw: SENT.append(list(urls or [])) or
                                              {"ok": True, "sent": len(urls or [])},
                                              record=lambda site, res: None, status=lambda site: {"enabled": False})
    bad = []

    # 1 — the head as a crawler reads it
    st, d = ask("GET", "/api/sites/t/presence")
    pages = {p["path"]: p for p in d.get("pages") or []}
    if st != 200 or "partial.html" in pages or "404.html" in pages or "index.html" not in pages:
        bad.append(f"1: the pages are the site's documents (no fragment, no 404.html) — {st}, {sorted(pages)}")
    home = pages.get("index.html") or {}
    if home.get("title") != "הבית | השם" or home.get("slots", {}).get("title") != "content.website.t.seo-title":
        bad.append(f"1: the home's title and its slot, not an SVG's <title> — {home.get('title')!r} {home.get('slots')}")
    if home.get("site_name") != "השם" or home.get("alternate") != ["A", "B"] or \
            home.get("ld_slots", {}).get("site_name") != "identity.product.name":
        bad.append(f"1: WebSite.name / alternateName and their slot — {home.get('site_name')} {home.get('alternate')} "
                   f"{home.get('ld_slots')}")
    if pages.get("en/index.html", {}).get("lang") != "en" or pages.get("en/index.html", {}).get("url") != \
            f"https://{HOST}/en/":
        bad.append(f"1: a directory's index is the directory, in its language — {pages.get('en/index.html')}")
    # the attribute reaches the screen's innerHTML: markup in it is no language (the second reader)
    for raw, want in (('x"><img src=x onerror=alert(1)>', ""), ("he-IL", "he"), ("he_IL", "he"), ("EN", "en")):
        got = presence.head_of(f"<html lang='{raw}'><head><title>t</title></head></html>").get("lang")
        if got != want:
            bad.append(f"1: <html lang={raw!r}> is read as {want!r}, not {got!r}")
    if presence.title_px("aaa") != 33 or presence.title_px("W" * 40) <= presence.TITLE_PX:
        bad.append("1: a title's width is measured, not counted (aaa = 33px at 20px Arial)")

    # 2 — the rules
    def codes(p):
        return [i["code"] for i in (pages.get(p) or {}).get("checks", {}).get("items", [])]
    v = pages.get("vision.html", {}).get("checks", {})
    if set(codes("vision.html")) != {"short_desc", "shared_desc", "shared_og_title", "no_og_image"}:
        bad.append(f"2: vision.html: short, shared description and share title, no picture — {codes('vision.html')}")
    shared = next((i for i in v.get("items", []) if i["code"] == "shared_desc"), {})
    if shared.get("he") != "אותו תיאור כמו בעמוד אחד נוסף":
        bad.append(f"2: one other page is said as one (G86) — {shared.get('he')!r}")
    if "wide_title" not in codes("wide.html"):
        bad.append(f"2: a title wider than 600px is cut — {codes('wide.html')}")
    if pages.get("old.html", {}).get("checks", {}).get("state") != "folded" or \
            pages.get("hidden.html", {}).get("checks", {}).get("state") != "folded":
        bad.append("2: canonical elsewhere and noindex are folded, not pages in Google")
    if pages.get("twin.html", {}).get("checks", {}).get("state") == "folded":
        bad.append("2: a canonical on the site's www/bare twin is the page itself")
    if d.get("counts", {}).get("in_google") != len(pages) - 2:
        bad.append(f"2: pages in Google leave out the folded ones — {d.get('counts')}")
    st, c = ask("POST", "/api/sites/t/presence/check", {"path": "vision.html", "fields": {"desc": LONG + " חזון"}})
    if st != 200 or {"short_desc", "shared_desc"} & {i["code"] for i in c.get("items", [])}:
        bad.append(f"2: the rules answer for words being typed — {st} {c}")

    # 3 + 4 — a field with no slot, on a static site
    st, r = ask("POST", "/api/sites/t/presence", {"path": "vision.html", "fields": {"title": "חזון חדש | השם"}})
    wait_after("t")
    key = "content.website.t.vision.seo-title"
    if st != 200 or r.get("error") == "פעולה לא מוכרת":
        bad.append(f"3: POST /presence reaches the section, not the action route — {st} {r}")
    if SLOTS.get(key, {}).get("text") != "חזון חדש | השם" or SLOTS.get(key, {}).get("lang") != "he":
        bad.append(f"4: a slot of the page's language, its words active — {SLOTS.get(key)}")
    if f'<title data-da="{key}">חזון חדש | השם</title>' not in MACHINE[remote(SITE, "vision.html")]:
        bad.append("4: the mapping and the words are written into the page on the machine")
    if SENT[-1:] != [[f"https://{HOST}/vision.html"]]:
        bad.append(f"4: exactly that address to IndexNow — {SENT[-1:]}")
    st, d = ask("GET", "/api/sites/t/presence")
    after = next((p for p in d.get("pages", []) if p["path"] == "vision.html"), {})
    if after.get("title") != "חזון חדש | השם" or after.get("slots", {}).get("title") != key:
        bad.append(f"4: the office serves the new words from «זהות» — {after.get('title')} {after.get('slots')}")

    # 5 — a slot two pages read
    st, r = ask("POST", "/api/sites/t/presence", {"path": "s1.html", "fields": {"desc": LONG + " רק אחד"}})
    wait_after("t")
    if SLOTS["content.website.t.shared-desc"]["text"] != LONG + " משותף" or \
            'data-da-content="content.website.t.shared-desc"' not in MACHINE[remote(SITE, "s2.html")] or \
            SLOTS.get("content.website.t.s1.seo-meta", {}).get("text") != LONG + " רק אחד":
        bad.append("5: a word for one page gets that page its own slot; the other page reads the shared one as before")

    # 6 — the card says what Google says
    st, r = ask("POST", "/api/sites/t/presence", {"path": "about.html", "fields": {"og_same": True}})
    wait_after("t")
    text = MACHINE[remote(SITE, "about.html")]
    tk, dk = "content.website.t.about.seo-title", "content.website.t.about.seo-meta"
    if st != 200 or f'data-da-content="{tk}"' not in text.split('og:title')[1][:120] or \
            f'content="אודות | השם"' not in text.split('og:title')[1][:200] or SLOTS.get(dk, {}).get("text") != "קצר מדי":
        bad.append(f"6: og:title and og:description read the Google fields' slots — {st} {r}")

    # 7 — a built site
    WRITES.clear()
    before = len(CALLS)
    st, r = ask("POST", "/api/sites/tb/presence", {"path": "vision.html", "fields": {"title": "לא כאן"}})
    if st != 409 or len(CALLS) != before or WRITES:
        bad.append(f"7: a built site refuses a field with no slot, nothing written — {st} {r} {CALLS[before:]} {WRITES}")
    st, r = ask("POST", "/api/sites/tb/presence", {"path": "index.html", "fields": {"title": "בית חדש"}})
    wait_after("tb")
    if st != 200 or WRITES or SLOTS["content.website.t.seo-title"]["text"] != "בית חדש":
        bad.append(f"7: a mapped field on a built site goes to «זהות» alone — {st} {r} {WRITES}")

    # 7b — where «זהות» is not applied as the site is served (no values at hand), a saved word must still be served
    public.bundle = lambda force=False: {}
    WRITES.clear()
    st, r = ask("POST", "/api/sites/t/presence", {"path": "index.html", "fields": {"title": "בית בלי זהות"}})
    wait_after("t")
    if st != 200 or r.get("live") != "sync" or "בית בלי זהות" not in MACHINE[remote(SITE, "index.html")]:
        bad.append(f"7b: a mapped field with no «זהות» at hand is written into the page too — {st} {r.get('live')} {WRITES}")
    st, r = ask("POST", "/api/sites/t/presence", {"path": "about.html", "fields": {"title": "אודות בלי זהות"}})
    wait_after("t")
    card = re.search(r"<meta[^>]*og:title[^>]*>", MACHINE[remote(SITE, "about.html")]) or None
    if st != 200 or not card or "אודות בלי זהות" not in card.group(0):
        bad.append(f"7b: the share title reading the title's slot («כמו בגוגל») gets the same words in the file — "
                   f"{st} {card and card.group(0)}")
    WRITES.clear()
    st, r = ask("POST", "/api/sites/tb/presence", {"path": "index.html", "fields": {"title": "בית בנוי"}})
    wait_after("tb")
    if st != 200 or r.get("live") != "publish" or WRITES:
        bad.append(f"7b: a built site with no «זהות» at hand says the words go up at the next publish — {st} {r} {WRITES}")
    public.bundle = the_bundle
    # 7c — another writer changed the page between the read and the swap: nothing written, the other change kept
    page = remote(SITE, "about.html")
    RACE.append(lambda: MACHINE.__setitem__(page, MACHINE[page].replace("</head>", "<!-- publish --></head>")))
    st, r = ask("POST", "/api/sites/t/presence", {"path": "about.html", "fields": {"og_title": "כרטיס משלו"}})
    wait_after("t")
    if st != 409 or "<!-- publish -->" not in MACHINE[page] or "כרטיס משלו" in MACHINE[page] or SLICES:
        bad.append(f"7c: a page changed meanwhile is not overwritten, and no temporary file stays — {st} {r} {list(SLICES)}")
    RACE.clear()

    # 8 — the site's names
    st, r = ask("POST", "/api/sites/t/presence", {"identity": {"names": {"he": "שם חדש", "en": "New Name"},
                                                               "alternate": ["A", "C"]}})
    wait_after("t")
    en_key = "content.website.t.site-name-en"
    if st != 200 or SLOTS["identity.product.name"]["text"] != "שם חדש":
        bad.append(f"8: a mapped name is a new version of its slot — {st} {r}")
    en_meta = MACHINE[remote(SITE, "en/index.html")].split('og:site_name')[1].split(">")[0]
    if SLOTS.get(en_key, {}).get("lang") != "en" or SLOTS[en_key].get("text") != "New Name" or \
            f'data-da-content="{en_key}"' not in en_meta or 'content="New Name"' not in en_meta:
        bad.append(f"8: a language with no name slot gets one, mapped on its home — {SLOTS.get(en_key)}")
    alt_key = "content.website.t.alternate-names"
    if SLOTS.get(alt_key, {}).get("text") != "A\nC\nNew Name" or \
            f"WebSite.alternateName={alt_key}" not in MACHINE[remote(SITE, "index.html")]:
        bad.append(f"8: other names go to a list slot mapped in WebSite.alternateName, the other language's name "
                   f"among them — {SLOTS.get(alt_key)}")

    # 8b — a name is one per language (DGO-3973, msg 7206): every page of the language says it, the WebSite node says
    # the domain's, a page that says another is warned of, and a name saved in one language never touches another
    he_pages = ("vision.html", "about.html", "wide.html", "s1.html", "s2.html", "twin.html")
    heads = {p: presence.head_of(MACHINE[remote(SITE, p)]) for p in he_pages}
    if any(h["og_site"] != "שם חדש" or h["slots"].get("og_site") != "identity.product.name" for h in heads.values()):
        bad.append(f"8b: every Hebrew page says the Hebrew name, from its slot — "
                   f"{ {p: (h['og_site'], h['slots'].get('og_site')) for p, h in heads.items()} }")
    job = presence._jobs.get("t") or {}
    if job.get("what") != "connect" or job.get("count") != 6 or job.get("total") != 6 or job.get("failed") \
            or not any(f"https://{HOST}/vision.html" in s for s in SENT):
        bad.append(f"8b: the language's other pages are written in the background, then sent to IndexNow — {job}")
    en_about = remote(SITE, "en/about.html")
    MACHINE[en_about] = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>About | New Name</title>'
                         '<meta property="og:site_name" content="Old Name"><script type="application/ld+json">'
                         '{"@context":"https://schema.org","@graph":[{"@type":"WebSite","name":"Other Site",'
                         '"alternateName":["X"]}]}</script></head><body><h1>x</h1></body></html>')
    fake_sync(SITE)
    st, d = ask("GET", "/api/sites/t/presence")
    pages = {p["path"]: p for p in d.get("pages") or []}
    names = {n["lang"]: n for n in (d.get("identity") or {}).get("names") or []}
    if {"other_site_name", "other_website_name"} - set(codes("en/about.html")) or \
            (names.get("en") or {}).get("other") != 1 or (names.get("en") or {}).get("other_name") != "Old Name" or \
            (names.get("he") or {}).get("website", {}).get("other") != 1 or (names.get("he") or {}).get("other"):
        bad.append(f"8b: a page that says another name, and a WebSite node that names the site otherwise, are warned of "
                   f"— {codes('en/about.html')} {names}")
    if {"other_site_name", "other_website_name"} & set(codes("vision.html")):
        bad.append(f"8b: a page that says its language's name is not warned of — {codes('vision.html')}")
    he_before = {p: MACHINE[remote(SITE, p)] for p in he_pages}
    he_slot = SLOTS["identity.product.name"]["text"]
    st, r = ask("POST", "/api/sites/t/presence", {"identity": {"names": {"en": "Newer Name"}}})
    wait_after("t")
    h = presence.head_of(MACHINE[en_about])
    if st != 200 or r.get("pages") != 1 or h["og_site"] != "Newer Name" or h["slots"].get("og_site") != en_key \
            or h["site_name"] != "שם חדש" or h["alternate"] != ["A", "C", "New Name", "Newer Name"]:
        bad.append(f"8b: an English save writes its pages' name, and their WebSite node says the domain's name and the "
                   f"other names — {st} {r} {h['og_site']} {h['slots']} {h['site_name']} {h['alternate']}")
    if SLOTS["identity.product.name"]["text"] != he_slot or any(MACHINE[remote(SITE, p)] != t for p, t in he_before.items()):
        bad.append("8b: a name saved in one language never changes another's — no Hebrew slot or page touched")
    st, d = ask("GET", "/api/sites/t/presence")
    pages = {p["path"]: p for p in d.get("pages") or []}
    if {"other_site_name", "other_website_name"} & set(codes("en/about.html")):
        bad.append(f"8b: after the save the page is not warned of — {codes('en/about.html')}")
    tb_before = {k: v for k, v in MACHINE.items() if "/tb/" in k}
    st, r = ask("POST", "/api/sites/tb/presence", {"identity": {"names": {"he": he_slot}}})
    wait_after("tb")
    if st != 200 or r.get("pages") != 0 or {k: v for k, v in MACHINE.items() if "/tb/" in k} != tb_before:
        bad.append(f"8b: a built site's names go to «זהות» alone, no page written — {st} {r}")

    # 9 — the live read stays on the site's own hosts
    gets: list = []
    answers: dict = {}

    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            gets.append(url)
            status, headers, body = answers.get(url, (404, {}, b""))
            return types.SimpleNamespace(status_code=status, headers=headers, encoding=None, close=lambda: None,
                                         is_redirect=status in (301, 302, 307, 308) and "location" in headers,
                                         iter_content=lambda n: iter([body]))

    presence.requests = types.SimpleNamespace(Session=Session, RequestException=Exception)
    st, r = ask("GET", "/api/sites/t/presence/live", query="path=../../etc/passwd")
    if st != 404 or gets:
        bad.append(f"9: a path that is not one of the site's pages is refused before any request — {st} {gets}")
    answers[f"https://{HOST}/vision.html"] = (301, {"location": "https://evil.example/x"}, b"")
    st, r = ask("GET", "/api/sites/t/presence/live", query="path=vision.html")
    if r.get("error") != "outside" or any("evil" in g for g in gets):
        bad.append(f"9: a redirect to another host is reported, not followed — {r.get('error')} {gets}")
    gets.clear()
    # urlsplit reads own host here, requests asks 127.0.0.1:6379 (the second reader): judged as requests will send it
    answers[f"https://{HOST}/vision.html"] = (301, {"location": f"http://127.0.0.1:6379\\@{HOST}/"}, b"")
    st, r = ask("GET", "/api/sites/t/presence/live", query="path=vision.html")
    if r.get("error") != "outside" or any("6379" in g for g in gets):
        bad.append(f"9: an address another parser reads as another host is not asked — {r.get('error')} {gets}")
    gets.clear()
    head = PAGES["about.html"].replace("</head>", '<meta property="og:image" content="https://cdn.other.example/og.png"></head>')
    answers[f"https://{HOST}/about.html"] = (200, {"content-type": "text/html"}, head.encode())
    st, r = ask("GET", "/api/sites/t/presence/live", query="path=about.html")
    if r.get("status") != 200 or (r.get("image") or {}).get("error") != "outside" or any("cdn.other" in g for g in gets):
        bad.append(f"9: a share picture on another host is not fetched — {r.get('image')} {gets}")
    if r.get("live", {}).get("title") != "אודות | השם":
        bad.append(f"9: a head without a charset is read as UTF-8, not Latin-1 — {r.get('live', {}).get('title')!r}")

    # 10 — IndexNow sends exactly the addresses it is given
    sent: list = []
    indexnow.why_not = lambda site: ""
    indexnow._send = lambda site, urls: sent.append(list(urls)) or [{"host": HOST, "count": len(urls), "status": 200,
                                                                     "rows": list(urls)}]
    (public.cache_dir("t") / "sitemap.xml").write_text(
        f'<urlset><url><loc>https://{HOST}/vision.html</loc></url></urlset>', encoding="utf-8")
    res = indexnow.submit(SITE, urls=[f"https://{HOST}/vision.html", "https://evil.example/x"])
    if sent != [[f"https://{HOST}/vision.html"]] or res.get("sent") != 1:
        bad.append(f"10: exactly the site's own addresses given, now — {sent} {res}")

    if bad:
        print("FAIL\n  " + "\n  ".join(bad))
        return 1
    print("presence: ok — heads read as crawlers read them, the rules, saves to «זהות» (static and built), the names, "
          "the live read held to the site's hosts, IndexNow by address")
    return 0


if __name__ == "__main__":
    sys.exit(main())
