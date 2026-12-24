"""sites.presence — what Google, WhatsApp and Telegram show of a site and of every page, and where each of those
words comes from: the section «חיפוש ושיתוף» (DGO-3589).

The owner, msg 5526 (2026-12-17): Google showed «digital-office.co.il» as the site's name and the old mark, and he
asked for one screen in «אתרים» that manages all of it — the search result, the share card and the mark of the site
and of every page. The design is the simulation he drove (digital-office/sim/site-presence-mock.src.html); what Wix,
Squarespace, Webflow, Framer, Yoast and Shopify do and what was taken from each is ci-artifacts/dgo-3589/research/.

Four facts, one owner each
--------------------------
* **what a page says** — its head as the office SERVES it: the cached file (`public.cache_dir`) with the active
  «זהות» values applied by `site_kit.apply`, the call `public.serve` makes for every visitor. Read, never stored.
* **where a word comes from** — the `data-da*` attribute on the element names a slot of «זהות» (digital-assets);
  a field without one is the page's own text.
* **a new word** — goes to «זהות», the one source the site is built from: a new ACTIVE version of the field's slot.
  Activated, never published: a publish runs every channel of the slot, and `identity.product.name` also feeds
  GitHub, the app store and the brand. A field with no slot gets one, and its mapping (with the value, so the file
  reads right even when «זהות» naps) is written into the page ON THE MACHINE — the source of truth, as
  `public.slots_apply` writes it — then the cache is synced and the address goes to IndexNow. A site whose served
  files are BUILT (a repository, a build step) refuses a new mapping: the next build would drop it, and with it the
  word the owner just saved.
* **what the world gets** — `live()`: the page read from the site's own public address now, as a crawler reads it.
  A server-side fetch an admin can aim, so it is held to the site's own hosts: the page must be one of the site's
  own pages, and a redirect anywhere else is reported, not followed.

The checks are the simulation's, one rule per field, each said as what Google or the card will DO: the title's
WIDTH against Google's ~600px line (measured, `title_px`), the description's 70–160 characters, a description or a
share title shared by several pages, no share picture, and a page folded into another (canonical elsewhere) or
hidden (noindex) — those are not counted as pages in Google.
"""
from __future__ import annotations

import base64
import hashlib
import html as htmllib
import json
import logging
import re
import struct
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import requests
from requests import Request
from urllib3.util import parse_url

import indexnow
import machines
import public
import runtime
import store

log = logging.getLogger("sites.presence")

# ── the rules ────────────────────────────────────────────────────────────────────────────────────────────────────
TITLE_PX = 600              # Google's desktop title line at 20px Arial: past it the end is cut with «…»
DESC_MIN, DESC_MAX = 70, 160
OG_MIN_W, OG_RATIO, OG_MAX_KB = 1200, 1.91, 600     # WhatsApp shows no picture above ~600 KB (research/wix.md)
MAX_PAGES = 2000            # a site's pages read per answer: a WordPress copy can hold tens of thousands of files
LIVE_MAX_BYTES = 1_500_000  # a page read from the live site; the head is all that is read of it
IMAGE_MAX_BYTES = 8_000_000

#: 20px advance widths, measured once in Chromium (canvas measureText) with Liberation Sans — Arial's metrics for
#: Latin, and its own Hebrew (ci-artifacts/dgo-3589/build/widths.py, 2026-12-17). A count of letters says nothing
#: about where Google cuts: the same 60 letters run 560px in Hebrew and 720px in capitals.
_WIDTHS = {
    3.82: "'", 4.44: "ijl‘’", 5.2: "|וין", 5.56: " !,./:;I[\\]ftÌÍÎÏìíîï", 6.46: "ז", 6.66: "()-`r·“”",
    6.68: "{}", 7.0: "•", 7.1: '"', 7.66: "־", 7.7: "׳", 7.78: "*נ", 8.0: "°", 8.46: "ג", 9.38: "^",
    10.0: "Jcksvxyzçýÿ", 10.08: "ץ", 10.5: "כ", 10.6: "ל", 10.68: "ךר", 10.9: "צ", 10.98: "÷", 11.08: "ד",
    11.12: "0123456789#$?L_abdeghnopqu–«»€àáâãäåèéêëðñòóôõöùúûüþ", 11.64: "ע", 11.68: "+<=>~×", 11.8: "ק",
    11.96: "ב", 12.06: "״", 12.2: "פ", 12.22: "FTZßø", 12.46: "ף", 12.56: "א", 12.68: "ה", 13.06: "ט",
    13.12: "ס", 13.16: "ח", 13.34: "&ABEKPSVXYÀÁÂÃÄÅÈÉÊËÝÞ", 13.56: "ם", 13.74: "מ", 13.82: "ת",
    14.44: "CDHNRUwÇÐÑÙÚÛÜ", 14.6: "ש", 14.74: "©®", 15.56: "GOQÒÓÔÕÖØ", 16.66: "Mm", 16.98: "₪",
    17.78: "%æ", 18.88: "W", 20.0: "—…™Æ", 20.3: "@",
}
WIDTH = {ch: w for w, chars in _WIDTHS.items() for ch in chars}
WIDTH_OTHER = 11.04         # the table's mean: a letter it does not hold


def title_px(text: str) -> int:
    """How wide `text` runs in Google's title line (20px Arial), in pixels."""
    return round(sum(WIDTH.get(c, WIDTH_OTHER) for c in text or ""))


class PresenceError(Exception):
    """A refusal said in the office's words, with the HTTP status it answers."""

    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra

    def body(self) -> dict:
        return {"error": self.message, **self.extra}


# ── what a crawler reads in a page's head ───────────────────────────────────────────────────────────────────────
#: field → (how the head names it, the attribute that maps it to a slot)
META = {"description": "desc", "og:title": "og_title", "og:description": "og_desc", "og:image": "og_image",
        "og:site_name": "og_site", "og:url": "og_url"}
FIELDS = ("title", "desc", "og_title", "og_desc")        # the words a page edit may change
_HEAD_END = re.compile(r"</head\s*>|<body[\s>]", re.I)


def head_part(text: str) -> str:
    """The document up to the end of its head — all a crawler's card or result is made of. An inline SVG's
    `<title>` in the body is not the page's title."""
    m = _HEAD_END.search(text, 0, 600_000)
    return text[:m.start()] if m else text[:200_000]


class _Head(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.f = {"lang": "", "title": None, "desc": None, "og_title": None, "og_desc": None, "og_image": None,
                  "og_site": None, "og_url": None, "canonical": "", "robots": "", "hreflang": [], "icons": [],
                  "slots": {}, "ld": []}
        self._title: list | None = None
        self._ld: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        f = self.f
        if tag == "html" and not f["lang"]:
            # a language code or nothing: the page's own attribute reaches the screen, and a `lang` that is markup
            # would run there (the second reader)
            lang = re.split(r"[-_]", a.get("lang") or "")[0].lower()
            f["lang"] = lang if re.fullmatch(r"[a-z]{2,8}", lang) else ""
        elif tag == "title" and f["title"] is None and self._title is None:
            self._title = []
            if a.get("data-da"):
                f["slots"]["title"] = a["data-da"]
        elif tag == "meta":
            name = (a.get("property") or a.get("name") or "").strip().lower()
            if name == "robots":
                f["robots"] = a.get("content", "")
            field = META.get(name)
            if field and f[field] is None:          # the first one counts, as it does for the crawlers
                f[field] = " ".join(a.get("content", "").split())
                if a.get("data-da-content"):
                    f["slots"][field] = a["data-da-content"]
        elif tag == "link":
            rel = (a.get("rel") or "").lower().split()
            if "canonical" in rel and not f["canonical"]:
                f["canonical"] = a.get("href", "").strip()
            elif "alternate" in rel and a.get("hreflang"):
                f["hreflang"].append({"lang": a["hreflang"], "href": a.get("href", "")})
            elif {"icon", "apple-touch-icon"} & set(rel):
                f["icons"].append({"rel": " ".join(rel), "href": a.get("href", ""), "sizes": a.get("sizes", ""),
                                   "type": a.get("type", "")})
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._ld = {"spec": a.get("data-da-json", ""), "text": []}

    def handle_data(self, data):
        if self._title is not None:
            self._title.append(data)
        if self._ld is not None:
            self._ld["text"].append(data)

    def handle_endtag(self, tag):
        if tag == "title" and self._title is not None:
            self.f["title"] = " ".join("".join(self._title).split())
            self._title = None
        elif tag == "script" and self._ld is not None:
            self.f["ld"].append({"spec": self._ld["spec"], "text": "".join(self._ld["text"])})
            self._ld = None


def _nodes(doc, typ: str) -> list[dict]:
    """Every node of a JSON-LD document whose @type is `typ`: the top object, a top-level list, or `@graph`."""
    out = []
    for n in (doc if isinstance(doc, list) else [doc] + list((doc or {}).get("@graph") or [])
              if isinstance(doc, dict) else []):
        t = n.get("@type") if isinstance(n, dict) else None
        if t == typ or (isinstance(t, list) and typ in t):
            out.append(n)
    return out


def _spec(spec: str) -> dict:
    """`WebSite.name=identity.product.name; …` → {"WebSite.name": "identity.product.name", …}."""
    out = {}
    for part in (spec or "").split(";"):
        path, eq, key = part.partition("=")
        if eq and path.strip() and key.strip():
            out[path.strip()] = key.strip()
    return out


def head_of(text: str) -> dict:
    """The fields of a page's head: the words, where they come from (`slots`), and the site's name as its
    structured data says it (`site_name`, `alternate` — Google reads the site name from WebSite.name)."""
    p = _Head()
    try:
        p.feed(head_part(text))
        p.close()
    except Exception as e:                                      # noqa: BLE001 — a broken page is still a row
        log.info("presence: a head did not parse: %s", type(e).__name__)
    f = p.f
    f["noindex"] = "noindex" in f["robots"].lower()
    f["site_name"], f["alternate"], f["ld_slots"], f["has_website"] = "", [], {}, False
    for ld in f.pop("ld"):
        try:
            doc = json.loads(ld["text"])
        except ValueError:
            continue
        sites = _nodes(doc, "WebSite")
        if sites and not f["has_website"]:
            f["has_website"] = True
            node = sites[0]
            f["site_name"] = str(node.get("name") or "")
            alt = node.get("alternateName") or []
            f["alternate"] = [str(x) for x in (alt if isinstance(alt, list) else [alt]) if x]
            sp = _spec(ld["spec"])
            for field, path in (("site_name", "WebSite.name"), ("alternate", "WebSite.alternateName")):
                if sp.get(path):
                    f["ld_slots"][field] = sp[path]
    for k in ("title", "desc", "og_title", "og_desc", "og_image", "og_site", "og_url"):
        f[k] = f[k] or ""
    return f


# ── the site's pages, as served ─────────────────────────────────────────────────────────────────────────────────
def _scheme(site: dict) -> str:
    return "https" if (site.get("edge") or {}).get("tls", True) else "http"


def base_url(site: dict) -> str:
    """The site's own public address, its entry path included, without a trailing slash."""
    serving = [e for e in public.entries_of(site) if not e["redirect"]]
    host = public.canonical_domain(site)
    path = next((e["path"] for e in serving if e["domain"] == host), "/")
    return f"{_scheme(site)}://{host}{'' if path == '/' else path}"


def hosts(site: dict) -> set:
    """Every host the site answers on: its declared hosts and its public path's domains, redirect twins included."""
    return {h.lower() for h in (site.get("hosts") or []) if h} | {e["domain"] for e in public.entries_of(site)}


def url_of(site: dict, rel: str) -> str:
    """The public address of a page in the cache: a directory's index is the directory."""
    rel = rel[:-len("index.html")] if rel == "index.html" or rel.endswith("/index.html") else rel
    return f"{base_url(site)}/{rel}"


def _norm(url: str) -> tuple[str, str]:
    """(host without www., the path as one page) — the spellings of one page compare equal: `about.html` and
    `/about`, `team/index.html` and `/team/`, a Hebrew name and its percent-encoding."""
    u = urlsplit(url)
    path = re.sub(r"(^|/)index\.html?$", r"\1", unquote(u.path or "/"))
    return (u.hostname or "").lower().removeprefix("www."), re.sub(r"\.html?$", "", path).rstrip("/")


def built(site: dict) -> bool:
    """The served files are made by a build (a repository, a build step) or copied again from a source kept elsewhere
    (a declared `tracked` copy — digital-office.co.il's is in git, G125): a mapping written into them alone is gone
    at the next build or copy (the second reader). `seed_from` is not that: a migration's one-time source."""
    c = runtime.content_of(site)
    return bool(c.get("build")) or c.get("type") == "git" or bool(c.get("tracked"))


_BUNDLE_FORCED = [0.0]


def _bundle() -> dict:
    """The active «זהות» values — the cache first; a forced read (up to 12 s with no asset app) at most once per
    BUNDLE_TTL, so a screen that polls never waits on it call after call (the second reader)."""
    got = public.bundle()
    if got or time.time() - _BUNDLE_FORCED[0] < public.BUNDLE_TTL:
        return got or {}
    _BUNDLE_FORCED[0] = time.time()
    return public.bundle(force=True) or {}


def served_at_once(site: dict) -> bool:
    """A word saved in «זהות» is what the site serves at once only where the office applies «זהות» as it serves
    (office mode), with its values at hand. A container's stack takes them at the next «זהות» publish
    (public.slots_apply); an office with no values serves its files as they are (the second reader)."""
    return public.mode_of(site) == "office" and bool(_bundle().get("slots"))


def _served_head(site: dict, rel: str, text: str, bundle: dict) -> str:
    """The page's head as `public.serve` sends it: the «זהות» values applied, as the visitor's crawler gets them —
    in office mode only, the one place the office applies them as it serves."""
    head = head_part(text)
    if public.mode_of(site) != "office" or not (bundle or {}).get("slots"):
        return head
    try:
        import site_kit
        out, _ = site_kit.apply(head, bundle, file_url=lambda entry: public._asset_url(entry, rel),
                                base_url=url_of(site, rel))
        return out
    except Exception as e:                                      # noqa: BLE001 — served as the file has it
        log.info("presence: applying «זהות» to %s failed: %s", rel, type(e).__name__)
        return head


def _preview(site: dict, url: str) -> str:
    """Where the screen shows a picture of the site: the office's own copy (`public/<id>/…`, relative to this app)
    for a site it serves itself, so the console never waits on the public address; the address itself otherwise."""
    if not url:
        return ""
    u = urlsplit(url)
    base = urlsplit(base_url(site))
    if public.mode_of(site) == "office" and (u.hostname or "").lower() in hosts(site):
        path = u.path
        prefix = base.path.rstrip("/")
        if prefix and path.startswith(prefix + "/"):
            path = path[len(prefix):]
        return public.preview_path(site) + path.lstrip("/")
    return url


_memo: dict = {}
_memo_lock = threading.Lock()


def _sig(site: dict, bundle: dict) -> tuple:
    # the bundle's own words, not its `generated_at` (digital-assets stamps every answer «now»: the pages were read
    # again at every refresh of the bundle, once a minute)
    words = hashlib.sha1(json.dumps((bundle or {}).get("slots") or {}, sort_keys=True).encode()).hexdigest()
    return (public.meta(site["id"]).get("at"), words, base_url(site), json.dumps(site.get("content") or {}, sort_keys=True))


def forget(sid: str) -> None:
    with _memo_lock:
        _memo.pop(sid, None)


def rows(site: dict) -> dict:
    """{pages, truncated}: every page of the site's cache with its head as served, read once per sync and bundle."""
    sid = site["id"]
    bundle = _bundle()
    sig = _sig(site, bundle)
    with _memo_lock:
        hit = _memo.get(sid)
        if hit and hit[0] == sig:
            return hit[1]
    root = public.cache_dir(sid)
    out, truncated = [], False
    for p in sorted(root.rglob("*.html")) if root.exists() else []:
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in rel.split("/")) or rel == "404.html":
            continue
        if len(out) >= MAX_PAGES:
            truncated = True
            break
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not re.search(r"<(html|head|title)[\s>]", text[:20_000], re.I):
            continue                                            # a fragment a page includes, not a page
        h = head_of(_served_head(site, rel, text, bundle))
        url = url_of(site, rel)
        out.append({"path": rel, "url": url, **h, "title_px": title_px(h["title"]),
                    "og_image_src": _preview(site, urljoin(url, h["og_image"])) if h["og_image"] else ""})
    _mark_own(site, out)
    res = {"pages": out, "truncated": truncated}
    with _memo_lock:
        _memo[sid] = (sig, res)
    return res


def _mark_own(site: dict, pages: list[dict]) -> None:
    """`own`: the page is its own result in Google — no canonical elsewhere and not hidden."""
    mine = hosts(site)
    for r in pages:
        r["own"] = not r["noindex"]
        r["folded"] = ""
        if r["noindex"]:
            r["folded"] = "noindex"
        elif r["canonical"]:
            target = urljoin(r["url"], r["canonical"])
            host = (urlsplit(target).hostname or "").lower()
            if host not in mine or _norm(target)[1] != _norm(r["url"])[1]:
                r["own"], r["folded"] = False, "canonical"


# ── the checks ───────────────────────────────────────────────────────────────────────────────────────────────────
def _item(code: str, sev: str, he: str, en: str, **extra) -> dict:
    return {"code": code, "sev": sev, "he": he, "en": en, **extra}


def _others(n: int, he_one: str, he_many: str, en_one: str, en_many: str) -> tuple[str, str]:
    """One is said as one (G86): «כמו בעמוד אחד נוסף», never «ב־1 עמודים»."""
    return (he_one, en_one) if n == 1 else (he_many.format(n=n), en_many.format(n=n))


def shared(pages: list[dict]) -> dict:
    """{field: {value: {paths}}} over the site's own pages — who shares a description or a share title."""
    out = {"desc": {}, "og_title": {}}
    for r in pages:
        if r["own"]:
            for k in out:
                if r[k]:
                    out[k].setdefault(r[k], set()).add(r["path"])
    _, names, site = site_names(pages)
    out["names"], out["site"] = {lang: v for lang, (_, v) in names.items()}, site
    return out


def check(row: dict, share: dict, values: dict | None = None) -> dict:
    """The rules for one page — with `values`, for the words being typed in its editor before they are saved."""
    if not row["own"]:
        if row["folded"] == "noindex":
            return {"state": "folded", "items": [_item("noindex", "info", "מוסתר מגוגל בכוונה (noindex)",
                                                       "Hidden from Google on purpose (noindex)")]}
        return {"state": "folded", "items": [_item("folded", "info", "מאוחד לעמוד אחר — גוגל מציג את העמוד המקורי בלבד",
                                                   "Folded into another page — Google shows the original only")]}
    v = {k: row[k] for k in FIELDS}
    v.update({k: " ".join(str(x or "").split()) for k, x in (values or {}).items() if k in FIELDS})
    out = []
    t, d = v["title"], v["desc"]
    px = title_px(t)
    if not t:
        out.append(_item("no_title", "bad", "אין כותרת — גוגל ימציא אחת מהעמוד", "No title — Google will make one up from the page"))
    elif px > TITLE_PX:
        out.append(_item("wide_title", "warn", f"הכותרת רחבה מהשורה של גוגל ({px} מתוך {TITLE_PX}px) — הסוף ייחתך",
                         f"The title is wider than Google's line ({px} of {TITLE_PX}px) — its end is cut", px=px))
    if not d:
        out.append(_item("no_desc", "bad", "אין תיאור — גוגל ייקח משפט מהעמוד",
                         "No description — Google will take a sentence from the page"))
    elif len(d) > DESC_MAX:
        out.append(_item("long_desc", "warn", f"התיאור {len(d)} תווים — גוגל חותך אחרי כ־{DESC_MAX}",
                         f"The description is {len(d)} characters — Google cuts after about {DESC_MAX}", n=len(d)))
    elif len(d) < DESC_MIN:
        out.append(_item("short_desc", "warn", f"התיאור קצר ({len(d)} תווים) — יש מקום ל־{DESC_MIN} עד {DESC_MAX}",
                         f"The description is short ({len(d)} characters) — there is room for {DESC_MIN} to {DESC_MAX}",
                         n=len(d)))
    if d:
        n = len(share["desc"].get(d, set()) - {row["path"]})
        if n:
            he, en = _others(n, "אותו תיאור כמו בעמוד אחד נוסף", "אותו תיאור כמו בעוד {n} עמודים",
                             "The same description as one other page", "The same description as {n} other pages")
            out.append(_item("shared_desc", "warn", he, en, n=n))
    og = v["og_title"]
    if og and og != t:
        n = len(share["og_title"].get(og, set()) - {row["path"]})
        if n:
            he, en = _others(n, "כותרת השיתוף זהה לזו של עמוד אחד נוסף", "כותרת השיתוף זהה בעוד {n} עמודים",
                             "The share title is the same as one other page's", "The share title is the same on {n} other pages")
            out.append(_item("shared_og_title", "warn", he, en, n=n))
    if not row["og_image"]:
        out.append(_item("no_og_image", "warn", "אין תמונת שיתוף — וואטסאפ וטלגרם יציגו את הכרטיס בלי תמונה",
                         "No share picture — WhatsApp and Telegram show the card without one"))
    # the site's name: a page that SAYS another than its language's (DGO-3973) — one with none is not a second name
    want, said = (share.get("names") or {}).get(row["lang"], ""), row["og_site"]
    if want and said and said != want:
        out.append(_item("other_site_name", "warn", f"שם האתר בכרטיס השיתוף הוא «{said}» — בעמודים בשפה הזו הוא «{want}»",
                         f"The share card names the site «{said}» — pages in this language say «{want}»",
                         said=said, want=want))
    site = share.get("site") or ""
    if site and row["has_website"] and row["site_name"] != site:
        n = row["site_name"]
        out.append(_item("other_website_name", "warn",
                         "בנתונים המובנים (WebSite) " + (f"שם האתר «{n}»" if n else "אין שם לאתר") +
                         f" — האתר כולו נקרא «{site}»",
                         "The structured data (WebSite) " + (f"names the site «{n}»" if n else "gives no site name") +
                         f" — the whole site is «{site}»", said=n, want=site))
    state = "bad" if any(x["sev"] == "bad" for x in out) else "warn" if out else "ok"
    return {"state": state, "items": out, "title_px": px}


# ── the site's identity: its name, its other names, its mark and its share picture ─────────────────────────────
def _home(pages: list[dict], lang: str = "") -> dict | None:
    """The home of the site, or of its pages in `lang`: `index.html` / `<lang>/index.html`, else the shallowest."""
    pool = [r for r in pages if not lang or r["lang"] == lang]
    for want in ("index.html", f"{lang}/index.html"):
        for r in pool:
            if r["path"] == want:
                return r
    return min(pool, key=lambda r: (r["path"].count("/"), len(r["path"])), default=None)


def site_names(pages: list[dict]) -> tuple[dict | None, dict, str]:
    """(the site's home, {lang: (that language's home, its name)}, the domain's name). A site's name is one per
    language: every page in a language says its home's in og:site_name (the site's home may say it in WebSite.name
    alone). The WebSite node is the domain itself, so every page's says the site home's name, and the other
    languages' names are its alternateName (DGO-3973, msg 7206)."""
    own = [r for r in pages if r["own"]]
    home = _home(own) or _home(pages)
    if not home:
        return None, {}, ""
    names = {}
    for lang in dict.fromkeys([home["lang"]] + [r["lang"] for r in own if r["lang"]]):
        h = home if lang == home["lang"] else _home(own, lang)
        if h:
            names[lang] = (h, h["og_site"] or (h["site_name"] if h is home else ""))
    return home, names, home["site_name"] or names.get(home["lang"], (None, ""))[1]


def _most(values: list[str]) -> str:
    return max(dict.fromkeys(values), key=values.count) if values else ""


def image_facts(data: bytes) -> dict:
    """Width and height from a PNG, GIF, WebP or JPEG header — no image library in this container."""
    w = h = 0
    kind = ""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        kind, (w, h) = "png", struct.unpack(">II", data[16:24])
    elif data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        kind, (w, h) = "gif", struct.unpack("<HH", data[6:10])
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        kind = "webp"
        chunk = data[12:16]
        if chunk == b"VP8X":
            w, h = 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
        elif chunk == b"VP8 ":
            w, h = struct.unpack("<HH", data[26:30])
            w, h = w & 0x3FFF, h & 0x3FFF
        elif chunk == b"VP8L":
            b = int.from_bytes(data[21:25], "little")
            w, h = (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
    elif data[:2] == b"\xff\xd8":
        kind = "jpeg"
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            size = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                break
            i += 2 + size
    elif data.lstrip()[:5] in (b"<?xml", b"<svg ") or b"<svg" in data[:400]:
        kind = "svg"
    return {"type": kind, "w": w, "h": h, "bytes": len(data)}


def picture_checks(f: dict) -> list[dict]:
    """A share picture against what the cards need: 1200 wide, 1.91:1 (or it is cropped), small enough for WhatsApp."""
    out = []
    w, h, kb = f.get("w") or 0, f.get("h") or 0, round((f.get("bytes") or 0) / 1024)
    if w and h:
        if abs(w / h - OG_RATIO) <= 0.03:
            out.append(_item("ratio", "ok", "יחס 1.91:1 — לא נחתכת", "1.91:1 — not cropped"))
        else:
            out.append(_item("ratio", "warn", f"יחס {w / h:.2f}:1 — הכרטיס יחתוך אותה", f"{w / h:.2f}:1 — the card crops it"))
        if w < OG_MIN_W:
            out.append(_item("small", "warn", f"רוחב {w}px — פחות מ־{OG_MIN_W}, מטושטשת במסך גדול",
                             f"{w}px wide — under {OG_MIN_W}, blurry on a large screen"))
    if kb > OG_MAX_KB:
        out.append(_item("heavy", "bad", f"{kb}KB — כבדה מ־{OG_MAX_KB}KB, וואטסאפ לא יציג אותה",
                         f"{kb}KB — over {OG_MAX_KB}KB, WhatsApp will not show it"))
    elif f.get("bytes"):
        out.append(_item("weight", "ok", f"עד {OG_MAX_KB}KB — וואטסאפ מציג", f"Under {OG_MAX_KB}KB — WhatsApp shows it"))
    return out


def _cached_file(site: dict, url: str) -> Path | None:
    """The cache's file behind one of the site's own addresses, or None (another host, or not in the cache)."""
    u = urlsplit(url)
    if (u.hostname or "").lower() not in hosts(site):
        return None
    path = u.path
    prefix = urlsplit(base_url(site)).path.rstrip("/")
    if prefix and path.startswith(prefix + "/"):
        path = path[len(prefix):]
    return public.resolve(public.cache_dir(site["id"]), path.lstrip("/"))


def _file_facts(site: dict, url: str) -> dict:
    p = _cached_file(site, url)
    if p is None or not p.is_file():
        return {"url": url, "found": False}
    try:
        data = p.read_bytes()
    except OSError:
        return {"url": url, "found": False}
    return {"url": url, "found": True, "src": _preview(site, url), **image_facts(data),
            "sha": hashlib.sha256(data).hexdigest()[:16]}


#: the separators a title pattern is made of, «כותרת העמוד | שם האתר»
SEPARATORS = (" | ", " — ", " – ", " - ", " · ", ": ")


def identity(site: dict, pages: list[dict], bundle: dict) -> dict:
    """The card above every result: the site's name in each of its languages and where it comes from, its other
    names, its mark, its share picture and the pattern its titles follow."""
    own = [r for r in pages if r["own"]]
    home, by_lang, domain = site_names(pages)
    if not home:
        return {}
    slots = (bundle or {}).get("slots") or {}
    names = []
    for lang, (h, value) in by_lang.items():
        key = h["slots"].get("og_site") or (h["ld_slots"].get("site_name") if h is home else "") or ""
        mine = [r for r in own if r["lang"] == lang]
        others = [r["og_site"] for r in mine if value and r["og_site"] and r["og_site"] != value]
        names.append({"lang": lang, "value": value, "key": key,
                      "in_assets": key in slots, "page": h["path"], "pages": len(mine),
                      "mapped": sum(1 for r in mine if key and r["slots"].get("og_site") == key),
                      "ld_name": h["site_name"] if h is home else "",
                      "ld_key": h["ld_slots"].get("site_name", "") if h is home else "",
                      # the pages in this language that SAY another name (DGO-3973): the card's warning
                      "other": len(others), "other_name": _most(others)})
    if names and domain:                    # the domain's name, on the home's row: every WebSite node says it
        nodes = [r for r in own if r["has_website"]]
        wrong = [r["site_name"] for r in nodes if r["site_name"] != domain]
        names[0]["website"] = {"name": domain, "pages": len(nodes), "other": len(wrong), "other_name": _most(wrong)}
    og = urljoin(home["url"], home["og_image"]) if home["og_image"] else ""
    picture = _file_facts(site, og) if og else {}
    if picture:
        same = urlsplit(og).path
        picture["used_by"] = sum(1 for r in own if r["og_image"] and urlsplit(urljoin(r["url"], r["og_image"])).path == same)
        picture["checks"] = picture_checks(picture)
    icons = [{**i, **_file_facts(site, urljoin(home["url"], i["href"]))} for i in home["icons"] if i["href"]]
    ico = _file_facts(site, urljoin(home["url"], "/favicon.ico"))
    counts: dict = {}
    for r in own:
        for sep in SEPARATORS:
            if sep in r["title"]:
                counts[sep] = counts.get(sep, 0) + 1
                break
    sep = max(counts, key=counts.get) if counts else ""
    return {"home": home["path"], "names": names,
            "alternate": {"value": home["alternate"], "key": home["ld_slots"].get("alternate", ""),
                          "website": home["has_website"]},
            "picture": picture, "icons": icons, "favicon": ico,
            "pattern": {"sep": sep, "pages": counts.get(sep, 0), "of": len(own)}}


# ── Google: the steps, and what the other engines were told ─────────────────────────────────────────────────────
def handoff() -> str:
    """The console's address of the office browser's Google sign-in — this office's browser42, else the ONE office
    of the herd that gives it over a link (the same rule as `public.assets_url`); "" when there is none."""
    for entry in public._registry("office.apps.json").get("apps") or []:
        if entry.get("app") == "browser42":
            return "/go/browser42/handoff/google-account"
    herd, offices = public._herd(), []
    for p in sorted(Path(public.REGISTRY_DIR).glob("remote.*.browser42.json")):
        office = ((public._registry(p.name).get("remote") or {}).get("office") or "")
        if office in herd:
            offices.append(office)
    return f"/go/browser42.{offices[0]}/handoff/google-account" if len(offices) == 1 else ""


def overview(site: dict) -> dict:
    """GET /api/sites/<id>/presence — every page with its checks, the identity card, Google's steps."""
    bundle = _bundle()
    got = rows(site)
    pages = got["pages"]
    share = shared(pages)
    counts = {"ok": 0, "warn": 0, "bad": 0, "folded": 0}
    out = []
    for r in pages:
        c = check(r, share)
        counts[c["state"]] += 1
        out.append({**{k: v for k, v in r.items() if k != "icons"}, "checks": c})     # the home's are the card's
    try:
        ix = indexnow.status(site)
    except Exception as e:                                      # noqa: BLE001 — the screen still draws
        ix = {"enabled": False, "reason": type(e).__name__}
    meta = public.meta(site["id"])
    return {"site": site["id"], "label": site.get("label") or site["id"], "base": base_url(site),
            "host": public.canonical_domain(site), "mode": public.mode_of(site), "built": built(site),
            "at_once": served_at_once(site),
            "synced_at": meta.get("at"), "assets": bool((bundle or {}).get("slots")), "pages": out,
            "truncated": got["truncated"], "counts": {**counts, "in_google": len(out) - counts["folded"]},
            "identity": identity(site, pages, bundle),
            "google": {"handoff": handoff(), "sitemap": sum(1 for r in pages if r["own"]),
                       "indexnow": {k: ix.get(k) for k in ("enabled", "reason", "last", "waiting")}},
            "live": {p: {"at": v["at"], "same": v["same_all"], "status": v["status"]}
                     for (sid, p), v in list(_live.items()) if sid == site["id"]},
            "job": _jobs.get(site["id"]) or {},
            "rules": {"title_px": TITLE_PX, "desc": [DESC_MIN, DESC_MAX], "og": [OG_MIN_W, OG_RATIO, OG_MAX_KB]},
            "widths": {"px": 20, "other": WIDTH_OTHER, "table": {str(w): c for w, c in _WIDTHS.items()}}}


def _row(site: dict, path: str) -> tuple[dict, list[dict]]:
    pages = rows(site)["pages"]
    path = (path or "").lstrip("/")
    row = next((r for r in pages if r["path"] == path), None) if path else (_home(pages) if pages else None)
    if row is None:
        raise PresenceError("אין עמוד כזה באתר", 404)
    return row, pages


def check_page(site: dict, path: str, values: dict) -> dict:
    """POST /api/sites/<id>/presence/check — the rules for words being typed, before they are saved."""
    row, pages = _row(site, path)
    return check(row, shared(pages), values or {})


# ── what the world gets: the page read from the site's own address now ──────────────────────────────────────────
_live: dict = {}                      # (site, path) → the last live read, for the list's «באוויר» column
LIVE_FIELDS = ("title", "desc", "canonical", "og_title", "og_desc", "og_site", "og_image", "noindex")


def _target(url: str) -> tuple:
    """(scheme, host, port) of the address requests will REALLY ask — read off the prepared request, as urllib3
    reads it. urlsplit is not that reading: `http://127.0.0.1:CHANGE_ME@own.example/` is own.example to urlsplit and
    127.0.0.1:6379 to requests (the second reader). An address the two read differently is nobody's, so it is
    refused as well."""
    pu = parse_url(Request("GET", url).prepare().url)
    host = (pu.host or "").lower()
    if host != (urlsplit(url).hostname or "").lower():
        return "", "", None
    return pu.scheme or "", host, pu.port


def _get(sess: requests.Session, url: str, allowed: set, cap: int) -> dict:
    """GET inside the site's own hosts, redirects walked by hand: one to another host is reported, not followed."""
    chain = []
    for _ in range(6):
        scheme, host, port = _target(url)
        # the site's own host on the web's own ports only: `Location: http://<own host>:6379/` is not the site
        if scheme not in ("http", "https") or host not in allowed or port not in (None, 80, 443):
            return {"error": "outside", "url": url, "chain": chain}
        r = sess.get(url, timeout=15, allow_redirects=False, stream=True)
        chain.append({"url": url, "status": r.status_code})
        if r.is_redirect and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            r.close()
            continue
        body = b""
        for chunk in r.iter_content(65536):
            body += chunk
            if len(body) >= cap:
                break
        r.close()
        ctype = r.headers.get("content-type") or ""
        # requests reads a text/* answer without a charset as Latin-1: a Hebrew head would arrive as mojibake
        return {"status": r.status_code, "url": url, "body": body[:cap], "chain": chain, "type": ctype.split(";")[0],
                "encoding": r.encoding if "charset=" in ctype.lower() else "utf-8"}
    return {"error": "redirects", "url": url, "chain": chain}


def live(site: dict, path: str) -> dict:
    """GET /api/sites/<id>/presence/live?path= — the page as a crawler gets it now, beside what the office serves."""
    row, _ = _row(site, path)
    allowed = hosts(site)
    sess = requests.Session()
    sess.headers.update({"User-Agent": "BinaOfficeSites/1.0 (+digital office presence check)",
                         "Accept-Language": "he-IL,he;q=0.9,en;q=0.8"})
    t0 = time.time()
    out = {"path": row["path"], "url": row["url"], "at": int(t0)}
    try:
        got = _get(sess, row["url"], allowed, LIVE_MAX_BYTES)
    except (requests.RequestException, ValueError) as e:    # ValueError: a Location no URL parser takes
        got = {"error": type(e).__name__, "chain": []}
    out["ms"] = int((time.time() - t0) * 1000)
    out["chain"] = got.get("chain") or []
    if got.get("error"):
        out.update(status=0, error=got["error"],
                   reason={"outside": "הכתובת מפנה אל מחוץ לאתר — לא נקרא",
                           "redirects": "יותר מדי הפניות"}.get(got["error"], "האתר לא ענה"),
                   same={}, same_all=False)
        _live[(site["id"], row["path"])] = out
        return out
    try:
        text = got["body"].decode(got.get("encoding") or "utf-8", "replace")
    except LookupError:                                 # a charset Python does not know: read as UTF-8, not a 500
        text = got["body"].decode("utf-8", "replace")
    h = head_of(text) if got["status"] < 400 else {}
    out.update(status=got["status"], final_url=got["url"],
               live={k: h.get(k, "") for k in LIVE_FIELDS}, saved={k: row.get(k, "") for k in LIVE_FIELDS})
    out["same"] = {k: out["live"][k] == out["saved"][k] for k in LIVE_FIELDS}
    out["same_all"] = got["status"] == 200 and all(out["same"].values())
    img = h.get("og_image") or ""
    if img:
        try:
            img = urljoin(got["url"], img)
            gi = _get(sess, img, allowed, IMAGE_MAX_BYTES)
        except (requests.RequestException, ValueError) as e:
            gi = {"error": type(e).__name__}
        out["image"] = ({"url": img, "error": gi["error"],
                         "reason": "התמונה בכתובת של אתר אחר — לא נקראה" if gi["error"] == "outside"
                         else f"התמונה לא נקראה מהאתר ({gi['error']})"}
                        if gi.get("error") else
                        {"url": img, "status": gi["status"], "type": gi.get("type"), **image_facts(gi["body"])})
        if not gi.get("error"):
            out["image"]["checks"] = picture_checks(out["image"])
    try:
        fav = _get(sess, urljoin(got["url"], "/favicon.ico"), allowed, IMAGE_MAX_BYTES)
        cached = _file_facts(site, urljoin(got["url"], "/favicon.ico"))
        out["favicon"] = {"status": fav.get("status") or 0, "bytes": len(fav.get("body") or b""),
                          "same": bool(fav.get("body")) and cached.get("sha") == hashlib.sha256(fav["body"]).hexdigest()[:16]}
    except (requests.RequestException, ValueError) as e:
        out["favicon"] = {"status": 0, "error": type(e).__name__}
    _live[(site["id"], row["path"])] = out
    return out


# ── a new word → «זהות» ──────────────────────────────────────────────────────────────────────────────────────────
FIELD_SLOT = {"title": "seo-title", "desc": "seo-meta", "og_title": "share-title", "og_desc": "share-meta"}
FIELD_HE = {"title": "הכותרת בגוגל", "desc": "התיאור בגוגל", "og_title": "הכותרת בכרטיס השיתוף",
            "og_desc": "התיאור בכרטיס השיתוף", "og_site": "שם האתר", "site_name": "שם האתר", "alternate": "שמות נוספים"}
FIELD_EN = {"title": "Google title", "desc": "Google description", "og_title": "Share card title",
            "og_desc": "Share card description", "og_site": "Site name", "site_name": "Site name",
            "alternate": "Other names"}
MAX_LEN = {"title": 200, "desc": 400, "og_title": 200, "og_desc": 400, "name": 120}


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return re.sub(r"-{2,}", "-", s)[:48].strip("-")


def page_key(site: dict, rel: str, field: str) -> str:
    """The slot a page's field gets in «זהות»: content.website.<site>.<dir>.<page>.<field>, a directory a segment of
    the key (`en/pricing.html` → `en.pricing`, the home `home`). A name the key's letters cannot hold as it is
    (Hebrew, capitals, `_`) gets the path's hash, so two pages never read one slot."""
    stem = rel[:-len("index.html")] + "home" if rel == "index.html" or rel.endswith("/index.html") else re.sub(r"\.html?$", "", rel)
    parts = [_slug(p) for p in stem.split("/")]
    page = ".".join(p for p in parts if p) or "page"
    if any(p != q for p, q in zip(parts, stem.split("/"))):
        page = f"{page}-{hashlib.sha1(rel.encode()).hexdigest()[:6]}"
    return f"content.website.{_slug(site['id']) or 'site'}.{page}.{FIELD_SLOT[field]}"


def _assets(method: str, path: str, **kw) -> requests.Response:
    headers = {"Host": public.ASSETS_HOST} if public.ASSETS_HOST else {}
    try:
        return requests.request(method, f"{public.assets_url()}{path}", timeout=20, headers=headers, **kw)
    except requests.RequestException as e:
        raise PresenceError("«זהות» (הנכסים הדיגיטליים) לא עונה — לא נשמר דבר", 503, detail=type(e).__name__)


def _put(key: str, value: str, actor: str, *, kind: str = "text", lang: str = "", label: tuple = ("", "")) -> dict:
    """A new ACTIVE version of `key` in «זהות» — the slot is made first when it is not there. Never a publish."""
    r = _assets("GET", f"/api/slots/{key}")
    if r.status_code == 404:
        made = _assets("POST", "/api/slots", json={
            "key": key, "kind": kind, "lang": lang, "label": label[0] or key, "label_en": label[1] or key,
            "targets": [{"channel": "website"}, {"channel": "google-search"}], "actor": actor,
            "brief": {"made_by": "sites «חיפוש ושיתוף» (DGO-3589)"}})
        if made.status_code >= 400:
            raise PresenceError(f"«זהות» לא יצר את המשבצת {key}: {_said(made)}", 502)
    elif r.status_code >= 400:
        raise PresenceError(f"«זהות» לא ענה על המשבצת {key}: {_said(r)}", 502)
    r = _assets("POST", f"/api/slots/{key}/assets", json={
        "text": value, "activate": True, "actor": actor, "title": "«חיפוש ושיתוף» ביישום אתרים"})
    if r.status_code >= 400:
        raise PresenceError(f"«זהות» לא שמר את {key}: {_said(r)}", 502)
    return {"key": key, "asset": ((r.json() or {}).get("asset") or {}).get("id", "")}


def _said(r: requests.Response) -> str:
    try:
        return str((r.json() or {}).get("error") or r.status_code)
    except ValueError:
        return str(r.status_code)


# ── the mapping, written into the page on the machine ───────────────────────────────────────────────────────────
# Elements are found by the HTML parser's own offsets (`site_kit._elements`, the finder `site_kit.apply` writes
# with), never by a pattern over the markup: a `>` inside a quoted value (`content="Home > Examplefs"`) or a title
# inside a comment made a pattern rewrite the wrong bytes of a live page (the second reader, measured).
def with_attr(tag: str, name: str, value: str) -> str:
    """A start tag with `name="value"` — replaced where it is, else added before the tag closes; the attributes are
    walked in order (`site_kit._set_attr`), so a name inside another attribute's value is never the one set."""
    import site_kit
    return site_kit._set_attr(tag, name, value)


def _head_elements(text: str) -> list[dict]:
    import site_kit
    return site_kit._elements(head_part(text))


#: field → (the head's name for it, the attribute that maps it, the tag a page without one gets)
WHERE = {"title": ("title", "data-da", "<title></title>"),
         "desc": ("description", "data-da-content", '<meta name="description" content="">'),
         "og_title": ("og:title", "data-da-content", '<meta property="og:title" content="">'),
         "og_desc": ("og:description", "data-da-content", '<meta property="og:description" content="">'),
         "og_site": ("og:site_name", "data-da-content", '<meta property="og:site_name" content="">')}


def map_field(text: str, field: str, key: str, value: str | None) -> str:
    """The page with `field` mapped to `key` in its head — and, given, `value` as the element's own words, so the
    file reads right even when «זהות» is not there. A page without the element gets one at the end of its head."""
    name, attr, blank = WHERE[field]
    for el in _head_elements(text):
        if field == "title" and el["tag"] == "title" and el["inner_end"] is not None:
            tag = with_attr(el["raw"], attr, key)
            inner = htmllib.escape(value, quote=False) if value is not None else text[el["inner_start"]:el["inner_end"]]
            return text[:el["start"]] + tag + inner + text[el["inner_end"]:]
        if field != "title" and el["tag"] == "meta" and \
                (el["attrs"].get("property") or el["attrs"].get("name") or "").strip().lower() == name:
            tag = with_attr(el["raw"], attr, key)
            if value is not None:
                tag = with_attr(tag, "content", value)
            return text[:el["start"]] + tag + text[el["start"] + len(el["raw"]):]
    new = (f'<title data-da="{htmllib.escape(key)}">{htmllib.escape(value or "", quote=False)}</title>'
           if field == "title" else with_attr(with_attr(blank, attr, key), "content", value or ""))
    cut = len(head_part(text))
    if not re.match(r"</head\s*>", text[cut:cut + 16], re.I):
        raise PresenceError("לעמוד אין </head> שאפשר להוסיף לפניו שדה", 409)
    return text[:cut] + new + "\n" + text[cut:]


def map_json(text: str, path: str, key: str) -> str:
    """The page with `path` (`WebSite.name`) of its structured data mapped to `key` (`data-da-json`)."""
    for el in _head_elements(text):
        if el["tag"] != "script" or (el["attrs"].get("type") or "").strip().lower() != "application/ld+json" \
                or el["inner_end"] is None:
            continue
        try:
            if not _nodes(json.loads(el["text"]), path.split(".")[0]):
                continue
        except ValueError:
            continue
        spec = _spec(el["attrs"].get("data-da-json") or "")
        spec[path] = key
        tag = with_attr(el["raw"], "data-da-json", "; ".join(f"{k}={v}" for k, v in spec.items()))
        return text[:el["start"]] + tag + text[el["start"] + len(el["raw"]):]
    raise PresenceError(f"בנתונים המובנים של העמוד אין {path.split('.')[0]}", 409)


def set_json(text: str, path: str, value) -> str:
    """The page with `path` (`WebSite.name`) of its structured data set to `value` in the file itself — for a field
    that reads no slot. Mapping it is not the way: a slot in the home's language is never applied to a page in
    another (site_kit.fits), and the WebSite node says the home's name on every page (DGO-3973). Written as
    site_kit writes a node: indented when it was, `</` escaped."""
    import site_kit
    for el in _head_elements(text):
        if el["tag"] != "script" or (el["attrs"].get("type") or "").strip().lower() != "application/ld+json" \
                or el["inner_end"] is None:
            continue
        try:
            doc = json.loads(el["text"])
        except ValueError:
            continue
        if not _nodes(doc, path.split(".")[0]):
            continue
        if not site_kit._json_set(doc, path, value):
            return text
        pretty = "\n" in el["text"].strip()
        out = json.dumps(doc, ensure_ascii=False, indent=2 if pretty else None,
                         separators=None if pretty else (",", ":")).replace("</", "<\\/")
        return text[:el["inner_start"]] + out + text[el["inner_end"]:]
    return text


def _remote(site: dict, rel: str) -> str:
    src = public._served_dir(site)
    if not src:
        raise PresenceError("לאתר הזה אין תיקיית תוכן", 409)
    return f"{src}/{rel}"


MAX_FILE = 2_000_000        # a page this screen rewrites: past it the site's own source is the place
CHUNK = 60_000              # base64 characters per call: one ssh argument stays far under Linux's 128 KiB


def _read(site: dict, rel: str) -> str:
    """The page as the MACHINE holds it — whole, or refused. Its size is read in the same command, so a read the door
    cut short (a timeout, an output cap) is never taken for the page and written back."""
    cached = public.resolve(public.cache_dir(site["id"]), rel)
    if cached is not None and cached.stat().st_size > MAX_FILE:
        raise PresenceError(f"העמוד {rel} גדול מ־{MAX_FILE // 1_000_000}MB — הוא נערך במקור של האתר", 409)
    q = machines.q(_remote(site, rel))
    res = machines.exec_on(site["machine"], f"wc -c < {q} && cat {q}", timeout=90)
    size, _, text = (res.get("stdout") or "").partition("\n")
    if res.get("code") != 0 or not size.strip().isdigit():
        raise PresenceError(f"הקובץ {rel} לא נקרא מהמחשב של האתר", 502, reason=res.get("reason") or "")
    if len(text.encode("utf-8")) != int(size):
        raise PresenceError(f"הקובץ {rel} נקרא חלקית — לא נכתב דבר", 502)
    if "�" in text:
        raise PresenceError(f"הקובץ {rel} אינו UTF-8 — לא נכתב דבר, כדי לא לשבש אותו", 409)
    return text


def _write(site: dict, rel: str, text: str, base: str) -> None:
    """The page onto the MACHINE: in base64 slices to a temporary file beside it, decoded, then moved over it — a
    write cut in the middle leaves the page as it was. (`machines.write_file` puts the whole file in one argument,
    which Linux caps at 128 KiB: a page of ~95 KB could not be written that way.)

    Compare-and-swap: the move happens only while the page is still `base`, the text `_read` gave — a «זהות» publish
    (public.slots_apply) writes these files without this app's lock, and this write never silently drops what it
    wrote (the second reader). The reverse holds only when slots_apply checks as well. The temporary files are dot-files (the app serves none), take the page's own owner and
    mode, and are removed when the write does not end."""
    remote = _remote(site, rel)
    folder, _, name = remote.rpartition("/")
    tmp = machines.q(f"{folder}/.{name}.dgo-presence")
    page = machines.q(remote)
    expect = hashlib.sha256(base.encode("utf-8")).hexdigest()
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    try:
        for i in range(0, max(len(b64), 1), CHUNK):
            machines.run(site["machine"], f"printf '%s' {machines.q(b64[i:i + CHUNK])} {'>' if i == 0 else '>>'} "
                                          f"{tmp}.b64", 60, what=f"כתיבת {rel}")
        # the page's hash as public._sync reads it (sha256sum, else shasum): none at all is its own answer (4), never
        # «changed meanwhile»; a mode --reference cannot copy (busybox, BSD) is the old 644, never the umask's 600
        res = machines.exec_on(site["machine"],
                               f"base64 -d {tmp}.b64 > {tmp} && h=$(sha256sum < {page} 2>/dev/null || shasum -a 256 < "
                               f"{page} 2>/dev/null); h=${{h%% *}}; [ -n \"$h\" ] || exit 4; [ \"$h\" = {expect} ] || exit 3; "
                               f"{{ chmod --reference={page} {tmp} 2>/dev/null || chmod 644 {tmp}; }}; "
                               f"chown --reference={page} {tmp} 2>/dev/null; mv -f {tmp} {page} && rm -f {tmp}.b64",
                               timeout=60)
    except machines.MachineError:
        machines.exec_on(site["machine"], f"rm -f {tmp} {tmp}.b64", timeout=30)
        raise
    if res.get("code") == 0:
        return
    machines.exec_on(site["machine"], f"rm -f {tmp} {tmp}.b64", timeout=30)
    if res.get("code") == 3:
        raise PresenceError(f"העמוד {rel} השתנה בזמן השמירה — לא נכתב דבר, כדי לא למחוק את השינוי האחר; נסו שוב", 409)
    if res.get("code") == 4:
        raise PresenceError(f"במחשב של האתר אין sha256sum או shasum — {rel} לא נכתב, כי אי אפשר לבדוק שלא השתנה", 502)
    raise machines.MachineError(res.get("reason") or f"כתיבת {rel} הסתיימה בקוד {res.get('code')}",
                                machine=site["machine"], detail=(res.get("stderr") or "")[-1500:])


def _rewrite(site: dict, rel: str, change) -> bool:
    """Read the page from the MACHINE, change it, write it back. True when the office's copy must be synced: the
    file changed now — or it had changed before and the copy never took it (a save that stopped half way)."""
    cur = _read(site, rel)
    new = change(cur)
    if new != cur:
        _write(site, rel, new, cur)
        return True
    cached = public.resolve(public.cache_dir(site["id"]), rel)
    try:
        return cached is None or cached.read_text(encoding="utf-8", errors="replace") != cur
    except OSError:
        return True


_jobs: dict = {}                      # site → what the last save is doing in the background (sync, IndexNow)
_jobs_lock = threading.Lock()
_site_locks: dict = {}                # site → the lock its saves take: one site's save never waits on another's


def _lock(sid: str) -> threading.Lock:
    with _jobs_lock:
        return _site_locks.setdefault(sid, threading.Lock())


def _start(sid: str, what: str, **extra) -> dict:
    """The site's background job, recorded before anything is written. «חבר את כולם» runs alone — beside a save it
    would rewrite the same files — and is checked and set under one lock (a double click must not start two). A save
    after another save is fine: `public.sync` takes one site's syncs one at a time."""
    with _jobs_lock:
        cur = _jobs.get(sid) or {}
        if cur.get("done") is False and "connect" in (cur.get("what"), what):
            raise PresenceError("שמירה קודמת של האתר עוד רצה — רגע" if cur.get("what") != "connect"
                                else "חיבור העמודים לשם האתר עוד רץ — רגע", 409, job=cur)
        _JOB_SEQ[0] += 1
        _jobs[sid] = {"id": _JOB_SEQ[0], "what": what, "done": False, "started": int(time.time()), **extra}
        return _jobs[sid]


_JOB_SEQ = [0]


def _set(sid: str, job: int | None = None, **kw) -> None:
    """The site's job, updated — with `job`, only while it is still that job: a save's background work that ends
    after the next save started never marks the next one done (the second reader)."""
    with _jobs_lock:
        if job is not None and (_jobs.get(sid) or {}).get("id") != job:
            return
        _jobs[sid] = {**_jobs.get(sid, {}), **kw}


def _after(site: dict, urls: list[str], synced: bool, first=None) -> None:
    """In the background: `first(job)` when given (the rest of a save's pages, one at a time: True when a file
    changed), the cache takes the changed files (only when a file changed — a whole-site sync), then the
    engines hear of the addresses. The job was started by the save (`_start`), before it wrote anything."""
    sid = site["id"]
    job = (_jobs.get(sid) or {}).get("id")            # this save's job: what follows updates it and no other

    def work():
        nonlocal synced
        try:
            if first and first(job):
                synced = True
            if synced:
                res = public.sync(site, force=True, wait=True)
                _set(sid, job, sync=bool(res.get("ok")), at=int(time.time()))
                if not res.get("ok"):           # the screen reads `error`: a sync that failed is not a saved page
                    _set(sid, job, error=res.get("reason") or res.get("error") or "הסנכרון לא הצליח")
            forget(sid)
            res = indexnow.submit(site, urls=urls)
            indexnow.record(site, res)
            _set(sid, job, indexnow=res.get("sent", 0), skipped=res.get("skipped", ""), done=True, at=int(time.time()))
        except Exception as e:                                  # noqa: BLE001 — said on the screen, not raised
            log.warning("presence: after a save on %s: %s", sid, e)
            _set(sid, job, error=getattr(e, "message", type(e).__name__), done=True, at=int(time.time()))

    _set(sid, job, urls=len(urls), sync=None if synced else False)
    threading.Thread(target=work, name=f"presence-{sid}", daemon=True).start()


def _clean(value, field: str) -> str:
    v = " ".join(str(value or "").split())
    if len(v) > MAX_LEN.get(field, 200):
        raise PresenceError(f"{FIELD_HE.get(field, field)}: עד {MAX_LEN.get(field, 200)} תווים", 400)
    return v


def _read_elsewhere(pages: list[dict], key: str, path: str) -> bool:
    """Another page reads `key` — a word saved for this page alone must not change it there too."""
    return any(r["path"] != path and key in r["slots"].values() for r in pages)


def save_page(site: dict, path: str, fields: dict, actor: str = "owner") -> dict:
    """POST /api/sites/<id>/presence {path, fields} — a page's words to «זהות», and their mapping into the page.

    `fields`: any of title, desc, og_title, og_desc, and `og_same` — true: the share card says what Google says (its
    title and description read the SAME slots as the Google fields; one word, two places), false: its own words.

    Order: the refusals, then the page on the machine (only for a NEW mapping, with its words, so the file reads
    right while «זהות» naps), then «זהות». A word of a field already mapped changes the slot alone — the office serves
    it at once, and no file and no sync is touched. A save that stops after the file was written still syncs it."""
    if not isinstance(fields, dict) or not (set(fields) & (set(FIELDS) | {"og_same"})):
        raise PresenceError("לא נשלח שדה לשמירה (title, desc, og_title, og_desc, og_same)", 400)
    sid = site["id"]
    with _lock(sid):
        forget(sid)
        row, pages = _row(site, path)
        values = {f: _clean(fields[f], f) for f in FIELDS if f in fields and fields[f] is not None}
        for f in FIELDS:
            if f in values and not values[f]:
                raise PresenceError(f"{FIELD_HE[f]} ריקה" + (" — גוגל ימציא משהו משלו" if f in ("title", "desc") else
                                    " — כדי שהכרטיס יגיד מה שגוגל אומר, סמנו «כמו בגוגל»"), 400)
        same = fields.get("og_same")
        slots = row["slots"]
        plan: dict = {}                     # field → (key, the slot's new words or None, the file's words or None)
        for f in ("title", "desc"):
            if f not in values and same is not True:
                continue
            k = slots.get(f, "")
            # a slot other pages read stays theirs — but only the page's OWN new words leave it; «כמו בגוגל» alone
            # maps the card to the slot the page reads, shared or not
            fresh = not k or (f in values and _read_elsewhere(pages, k, row["path"]))
            k = page_key(site, row["path"], f) if fresh else k
            words = values.get(f, row[f])
            if not words:
                continue                    # a page with no description: nothing to say, no empty slot
            plan[f] = (k, words if (f in values or fresh) else None, words if k != slots.get(f) else None)
        for f, base in (("og_title", "title"), ("og_desc", "desc")):
            if same is True:
                if base in plan and plan[base][0] != slots.get(f):
                    plan[f] = (plan[base][0], None, values.get(base, row[base]))
            elif f in values:
                k = slots.get(f, "")
                fresh = not k or k == slots.get(base) or _read_elsewhere(pages, k, row["path"])
                k = page_key(site, row["path"], f) if fresh else k
                plan[f] = (k, values[f], values[f] if fresh else None)
            elif same is False and slots.get(f) and slots.get(f) == slots.get(base) and (row[f] or row[base]):
                w = row[f] or row[base]     # the card leaves Google's slot for its own, from the words it shows now
                plan[f] = (page_key(site, row["path"], f), w, w)
        if not plan:
            return {"ok": True, "page": row["path"], "url": row["url"], "slots": [], "mapped": [], "file": False,
                    "sync": "none", "said": "אין מה לשמור — הכל כבר כך"}
        maps = [f for f, (k, _, _) in plan.items() if k != slots.get(f)]
        if maps and built(site):
            raise PresenceError("האתר נבנה מקוד המקור שלו — שדה שעוד לא מחובר ל«זהות» מתחברים במקור, לא כאן: "
                                "הבנייה הבאה הייתה מוחקת אותו", 409, fields=maps)
        # where «זהות» is not applied as the site is served, a slot's new words would reach nobody: a site no build
        # owns gets them in its file too; a built one keeps them in «זהות» until its next publish, and says so
        at_once = served_at_once(site)
        if not at_once and not built(site):
            plan = {f: (k, v, w if w is not None else v) for f, (k, v, w) in plan.items()}
            for f in FIELDS:        # a field reading the same slot (og:title under «כמו בגוגל») shows the same words
                k = slots.get(f)
                said = next((w for g, (kk, _, w) in plan.items() if kk == k and w is not None), None) if k else None
                if f not in plan and said is not None:
                    plan[f] = (k, None, said)
        files = [f for f, (_, _, w) in plan.items() if f in maps or (w is not None and not at_once and not built(site))]
        _start(sid, "page", path=row["path"])
        synced = False
        try:
            if files:
                def change(text: str) -> str:
                    for f in files:
                        text = map_field(text, f, plan[f][0], plan[f][2])
                    return text
                synced = _rewrite(site, row["path"], change)
            wrote = [_put(k, v, actor, lang=row["lang"], label=(f"{FIELD_HE[f]} · /{row['path']}",
                                                                  f"{FIELD_EN[f]} · /{row['path']}"))
                     for f, (k, v, _) in plan.items() if v is not None]
        except Exception as e:
            _settle_failed(site, synced, e)
            if synced and isinstance(e, PresenceError):     # the page is already written: «nothing saved» is not so
                raise PresenceError(f"העמוד נכתב, אבל «זהות» לא קיבלה את המילים ({e.message}) — נסו שוב", e.status,
                                    **e.extra) from e
            raise
        public.bundle(force=True)
        forget(sid)
        store.event(sid, "presence", f"«חיפוש ושיתוף»: {row['path']} נשמר ב«זהות»",
                    {"actor": actor, "slots": [w["key"] for w in wrote], "mapped": maps, "file": synced})
        live = "now" if at_once else ("sync" if synced else "publish")
        _after(site, [] if live == "publish" else [row["url"]], synced)     # the engines hear of words served, not kept
        return {"ok": True, "page": row["path"], "url": row["url"], "slots": wrote, "mapped": maps, "file": synced,
                "sync": "running" if synced else "none", "live": live}


def _settle_failed(site: dict, synced: bool, e: Exception) -> None:
    """A save stopped half way: what already reached the machine still reaches the office's copy; the job says why."""
    if synced:
        _after(site, [], True)
        _set(site["id"], error=getattr(e, "message", type(e).__name__))
    else:
        _set(site["id"], done=True, error=getattr(e, "message", type(e).__name__), at=int(time.time()))


def save_identity(site: dict, body: dict, actor: str = "owner") -> dict:
    """POST /api/sites/<id>/presence {identity: {names: {<lang>: <name>}, alternate: [..]}} — the site's name and its
    other names to «זהות». A name is one per language (DGO-3973, msg 7206): the slot the language's home reads for
    og:site_name (and, on the home, WebSite.name, which is where Google takes the site name from); a site with none
    gets one, mapped on that home. Every other page of the language is made to say it too, in the background, and
    every WebSite node that reads no slot says the domain's name, the home's; the other languages' names join the
    site's other names (WebSite.alternateName). Never one name for all languages."""
    ident = body if isinstance(body, dict) else {}
    sid = site["id"]
    with _lock(sid):
        forget(sid)
        pages = rows(site)["pages"]
        card = identity(site, pages, _bundle())
        if not card:
            raise PresenceError("לאתר אין עמודים בעותק של הלשכה", 409)
        by_path = {r["path"]: r for r in pages}
        puts, edits, urls = [], {}, set()       # puts: (key, words, kind, lang of a new slot, label)
        chosen = {}                             # lang → (its slot, its name): what its pages are made to say
        for lang, value in (ident.get("names") or {}).items():
            entry = next((n for n in card["names"] if n["lang"] == lang), None)
            if not entry:
                raise PresenceError(f"לאתר אין עמודים בשפה {lang}", 400)
            value = _clean(value, "name")
            if not value:
                raise PresenceError("שם האתר ריק", 400)
            key = entry["key"] or entry["ld_key"]
            if not key:
                key = f"content.website.{_slug(site['id']) or 'site'}.site-name" + \
                      ("" if lang == card["names"][0]["lang"] else f"-{_slug(lang)}")
            home = entry["page"]
            if entry["key"] != key:
                edits.setdefault(home, []).append(("og_site", key, value))
            if home == card["home"] and not entry["ld_key"] and by_path[home]["has_website"]:
                edits.setdefault(home, []).append(("json:WebSite.name", key, None))
            puts.append((key, value, "text", lang, (f"שם האתר ({lang})", f"Site name ({lang})")))
            if entry["ld_key"] and entry["ld_key"] != key:          # the home's structured data reads its own slot
                puts.append((entry["ld_key"], value, "text", lang, ("", "")))
            urls |= {r["url"] for r in pages if r["own"] and r["slots"].get("og_site") in (key, entry["ld_key"])}
            urls.add(by_path[home]["url"])
            chosen[lang] = (key, value)
        # the domain has one name, its home language's; each other language's name is one of its other names
        final = {**{n["lang"]: n["value"] for n in card["names"]}, **{k: v for k, (_, v) in chosen.items()}}
        domain = final.get(card["names"][0]["lang"], "") if card["names"] else ""
        lines = None
        if "alternate" in ident:
            alt = ident["alternate"]
            lines = [_clean(x, "name") for x in (alt if isinstance(alt, list) else str(alt).splitlines())]
            lines = [x for x in dict.fromkeys(lines) if x]
            if not lines:                   # «זהות» keeps no empty version of a slot (it answers 400)
                raise PresenceError("השאירו לפחות שם נוסף אחד — «זהות» לא שומרת רשימה ריקה", 400)
        can_alt = card["alternate"]["key"] or (card["alternate"]["website"] and not built(site))
        base = lines if lines is not None else list(card["alternate"]["value"])
        more = [v for v in dict.fromkeys(final.values()) if v and v != domain and v not in base] if can_alt else []
        if lines is not None or (chosen and more):
            lines = base + more
            key = card["alternate"]["key"]
            if not key:
                if not card["alternate"]["website"]:
                    raise PresenceError("בדף הבית אין WebSite בנתונים המובנים — אין לאן לכתוב שמות נוספים", 409)
                key = f"content.website.{_slug(site['id']) or 'site'}.alternate-names"
                edits.setdefault(card["home"], []).append(("json:WebSite.alternateName", key, None))
            puts.append((key, "\n".join(lines), "list", "", ("שמות נוספים של האתר", "The site's other names")))
            urls.add(by_path[card["home"]]["url"])
        if not puts:
            raise PresenceError("לא נשלח שם לשמירה (names, alternate)", 400)
        if edits and built(site):
            raise PresenceError("האתר נבנה מקוד המקור שלו — המיפוי לשם האתר מתחבר במקור, לא כאן", 409,
                                fields=sorted({e[0] for v in edits.values() for e in v}))
        # the rest of the pages, in the background as «חבר את כולם» is (one at a time, alone): a built site's pages
        # change in its source, and the card's warning counts the ones that say another name
        rest = [] if built(site) else _name_todo(site, pages, chosen, domain, lines, edits)
        urls |= {r["url"] for r, _ in rest}
        if rest:
            _start(sid, "connect", total=len(rest), count=0, failed=[])
        else:
            _start(sid, "identity")
        changed = asked = False
        try:
            for rel, todo in edits.items():
                def change(text: str, todo=todo) -> str:
                    for field, key, value in todo:
                        text = (map_json(text, field[5:], key) if field.startswith("json:")
                                else map_field(text, field, key, value))
                    return text
                changed = _rewrite(site, rel, change) or changed
            asked = True                    # from here an error is «זהות»'s; before, a page's own (read, swap, map)
            wrote = [_put(k, v, actor, kind=kind, lang=lang, label=label) for k, v, kind, lang, label in puts]
        except Exception as e:
            _settle_failed(site, changed, e)
            if changed and asked and isinstance(e, PresenceError):    # the pages are written: «nothing saved» is not so
                raise PresenceError(f"העמודים נכתבו, אבל «זהות» לא קיבלה את השם ({e.message}) — נסו שוב", e.status,
                                    **e.extra) from e
            raise
        public.bundle(force=True)
        forget(sid)
        store.event(sid, "presence", "«חיפוש ושיתוף»: זהות האתר נשמרה ב«זהות»",
                    {"actor": actor, "slots": [w["key"] for w in wrote], "file": changed})
        _after(site, sorted(urls), changed, (lambda job: _name_pass(site, rest, job)) if rest else None)
        # a name already mapped changes its slot alone: live at once only where the office applies «זהות» as it serves
        writes = changed or bool(rest)
        return {"ok": True, "slots": wrote, "file": changed, "sync": "running" if writes else "none",
                "urls": len(urls), "pages": len(rest),
                "live": "now" if served_at_once(site) else ("sync" if writes else "publish")}


def _name_todo(site: dict, pages: list[dict], chosen: dict, domain: str, alternate: list | None,
               edits: dict) -> list[tuple[dict, list]]:
    """The pages a name save must still write, each with what it is missing (DGO-3973): a page in a saved language
    reads its language's name for og:site_name (mapped, and its words written in the file too); a WebSite node that
    reads no slot says the domain's name and, when they are saved now, its other names. A field a slot carries, or
    one the save maps on the home itself, is the slot's — except where «זהות» is not applied as the site is served,
    and the file must say the words."""
    at_once = served_at_once(site)
    out = []
    for r in pages:
        if not r["own"]:
            continue
        planned = {e[0] for e in edits.get(r["path"], [])}
        ops = []
        got = chosen.get(r["lang"])
        if got and "og_site" not in planned and (r["slots"].get("og_site") != got[0] or
                                                 (not at_once and r["og_site"] != got[1])):
            ops.append(("og_site", got[0], got[1]))
        if r["has_website"]:
            if domain and r["site_name"] != domain and not r["ld_slots"].get("site_name") \
                    and "json:WebSite.name" not in planned:
                ops.append(("json", "WebSite.name", domain))
            if alternate is not None and r["alternate"] != alternate and not r["ld_slots"].get("alternate") \
                    and "json:WebSite.alternateName" not in planned:
                ops.append(("json", "WebSite.alternateName", alternate))
        if ops:
            out.append((r, ops))
    return out


def _name_pass(site: dict, todo: list[tuple[dict, list]], job) -> bool:
    """`_name_todo`'s pages, one at a time through the machine's door: one that cannot be read or written is said
    and skipped, never the end of the ones already written. True when a file changed (the sync then takes them)."""
    sid = site["id"]
    n, failed = 0, []
    for i, (r, ops) in enumerate(todo, 1):
        def change(text: str, ops=ops) -> str:
            for kind, a, b in ops:
                text = set_json(text, a, b) if kind == "json" else map_field(text, kind, a, b)
            return text
        try:
            with _lock(sid):
                if _rewrite(site, r["path"], change):
                    n += 1
        except (PresenceError, machines.MachineError) as e:
            failed.append({"page": r["path"], "why": getattr(e, "message", "") or str(e)})
        _set(sid, job, count=i, failed=failed[:20])
    _set(sid, job, changed=n)
    return bool(n)


def connect_name(site: dict, lang: str, actor: str = "owner") -> dict:
    """POST /api/sites/<id>/presence {connect: {lang}} — every page in `lang` reads the site's name from its slot
    (og:site_name), so a new name reaches every share card, not the home alone. In the background: one page at a
    time through the machine's door, then one sync."""
    pages = rows(site)["pages"]
    card = identity(site, pages, _bundle())
    entry = next((n for n in card.get("names") or [] if n["lang"] == lang), None)
    if not entry or not entry["key"]:
        raise PresenceError("לשם האתר בשפה הזו אין עדיין משבצת — שמרו אותו קודם", 409)
    if built(site):
        raise PresenceError("האתר נבנה מקוד המקור שלו — העמודים מתחברים במקור, לא כאן", 409)
    todo = [r for r in pages if r["own"] and r["lang"] == lang and r["slots"].get("og_site") != entry["key"]]
    sid = site["id"]
    job = _start(sid, "connect", total=len(todo), count=0, failed=[])

    def work():
        n, failed = 0, []
        try:
            for r in todo:
                # one page that cannot be read or written (no </head>, not UTF-8) is said and skipped — never the end of
                # the pages already written, which the sync below still takes
                try:
                    with _lock(sid):
                        if _rewrite(site, r["path"], lambda t, k=entry["key"], v=entry["value"]:
                                    map_field(t, "og_site", k, v)):
                            n += 1
                except (PresenceError, machines.MachineError) as e:
                    failed.append({"page": r["path"], "why": getattr(e, "message", "") or str(e)})
                _set(sid, count=(_jobs.get(sid) or {}).get("count", 0) + 1, failed=failed[:20])
            if n:
                got = public.sync(site, force=True, wait=True)
                if not got.get("ok"):           # the pages are written on the machine, not yet what the office serves
                    _set(sid, error=got.get("reason") or got.get("error") or "הסנכרון לא הצליח")
            forget(sid)
            res = indexnow.submit(site, urls=[r["url"] for r in todo if r["path"] not in {f["page"] for f in failed}])
            indexnow.record(site, res)
            store.event(sid, "presence", f"«חיפוש ושיתוף»: עמודים שחוברו לשם האתר: {n}",
                        {"actor": actor, "lang": lang, "failed": failed[:20]})
            _set(sid, done=True, changed=n, indexnow=res.get("sent", 0), skipped=res.get("skipped", ""),
                 at=int(time.time()))
        except Exception as e:                                  # noqa: BLE001 — said on the screen
            log.warning("presence: connect %s: %s", sid, e)
            _set(sid, done=True, changed=n, error=getattr(e, "message", type(e).__name__), at=int(time.time()))

    threading.Thread(target=work, name=f"presence-connect-{sid}", daemon=True).start()
    return {"ok": True, "job": job}
