"""sites.checks.google — the site's line in a Google result: its name, its icon, its pages (DGO-3973, msg 7112).

Google shows one name per DOMAIN, and the domain itself when the site gives none or two; it cuts the icon to a circle;
and it draws a page's path from its BreadcrumbList. Each was fixed once by hand on one site, and the next site came out
the same, so every site the office knows is asked, daily, from the day it is added. It reads the live site only.
The icon's pixels are measured where the browser is (render_server.py /icon-face).
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

from . import http as H

RENDER_URL = os.environ.get("SITES_RENDER_URL", "http://sites-render:8981").rstrip("/")
SAMPLE = 40                   # pages read, spread over the sitemap: a split name is a language's, never one page's
PAGES_S = 90                  # a slow site is judged by the pages it gave in this time, and does not hold the others
ICON_BYTES = 2_000_000
ICON_MIN = 48                 # Google's own floor for a raster icon
EDGE = 0.94                   # the mark's farthest pixel, of the circle's radius: past it the circle cuts it
TINY = 0.34                   # the mark's shorter side, of the icon's: under it a wide logo is a smear at 16px


class Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang, self.og, self.icons, self.ld, self._ld = "", "", [], [], None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "").split("-")[0].lower()
        elif tag == "meta" and (a.get("property") or a.get("name") or "").lower() == "og:site_name":
            self.og = " ".join(a.get("content", "").split())
        elif tag == "link" and {"icon", "apple-touch-icon"} & set(a.get("rel", "").lower().split()) and a.get("href"):
            self.icons.append({"href": a["href"], "touch": "apple-touch-icon" in a["rel"].lower()})
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._ld = []

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._ld is not None:
            try:
                self.ld.append(json.loads("".join(self._ld)))
            except ValueError:
                pass
            self._ld = None


def nodes(doc, typ: str) -> list[dict]:
    """Every node of a type, at any depth: a `@graph`, a list, a node inside a node."""
    out, todo = [], [doc]
    while todo:
        x = todo.pop()
        if isinstance(x, list):
            todo += x
        elif isinstance(x, dict):
            t = x.get("@type")
            if typ == t or isinstance(t, list) and typ in t:
                out.append(x)
            todo += [v for v in x.values() if isinstance(v, (dict, list))]
    return out


def read(text: str) -> dict:
    h = Head()
    try:
        h.feed(text)
    except Exception:                                        # noqa: BLE001 — a broken page is data
        pass
    names = [" ".join(str(n["name"]).split()) for n in nodes(h.ld, "WebSite") if n.get("name")]
    return {"lang": h.lang, "og": h.og, "icons": h.icons, "name": names[0] if names else "",
            "crumbs": bool(nodes(h.ld, "BreadcrumbList"))}


def _bytes(url: str) -> tuple[bytes, str]:
    try:
        r = H.session().get(url, timeout=15, stream=True)
        data = r.raw.read(ICON_BYTES + 1, decode_content=True) if r.status_code == 200 else b""
        kind = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
        r.close()
    except (requests.RequestException, OSError):
        return b"", ""
    return (data, kind) if data and len(data) <= ICON_BYTES and "html" not in kind and "json" not in kind else (b"", "")


def face(data: bytes, kind: str) -> dict:
    """What the browser saw of an icon: {w, h, reach, short}, or {} when nothing could draw it."""
    if b"<svg" in data[:1000]:
        kind = "image/svg+xml"
    try:
        r = requests.post(f"{RENDER_URL}/icon-face", timeout=60,
                          json={"data": base64.b64encode(data).decode("ascii"), "type": kind or "image/png"})
        got = r.json() if r.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return {}
    return got if isinstance(got, dict) and got.get("ok") else {}


def _sample(urls: list[str]) -> list[str]:
    step = max(1, -(-len(urls) // SAMPLE))
    return urls[::step]


def run(site: dict) -> dict:
    from . import seo
    hosts = [h for h in (site.get("hosts") or []) if h]
    if not hosts:
        return {"check": "google", "state": "error", "summary": {"reason": "לא הוגדר שם אתר"},
                "findings": [H.finding("no_host", "error", "לא הוגדר דומיין לאתר", "", "")]}
    base = f"https://{hosts[0]}/"
    got = H.fetch(base)
    if not got.get("ok") or got.get("status") != 200:
        return {"check": "google", "state": "error", "summary": {"host": hosts[0], "error": got.get("error")},
                "findings": [H.finding("home_unread", "error", "דף הבית לא נקרא", "", "", base)]}
    base = got.get("final_url") or base
    host = urlparse(base).netloc.lower()
    bare = host[4:] if host.startswith("www.") else host
    own = (bare, f"www.{bare}")
    home, out = read(got["text"]), []
    name = home["name"] or home["og"]

    # ── the name ─────────────────────────────────────────────────────────────────────────────────
    if not name:
        out.append(H.finding("name_missing", "error", "האתר לא אומר לגוגל איך קוראים לו",
                             "אין שם ב-WebSite ואין og:site_name, ולכן גוגל מציג את הדומיין במקום השם.",
                             "הוסף לדף הבית WebSite עם name, ו-og:site_name זהה.", base))
    elif name.lower() in own:
        out.append(H.finding("name_is_domain", "error", "שם האתר הוא הדומיין עצמו", "",
                             "כתוב ב-WebSite.name את שם העסק.", base))
    elif not home["name"]:
        out.append(H.finding("website_missing", "warn", "שם האתר לא רשום ב-WebSite",
                             "גוגל לוקח את השם קודם כול מ-WebSite שבדף הבית.",
                             "הוסף לדף הבית WebSite עם name ו-url.", base))
    text = ""
    robots = H.fetch(urljoin(base, "/robots.txt"), timeout=15)
    named = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots.get("text", "")) if robots.get("status") == 200 else []
    for u in dict.fromkeys([u for u in named if urlparse(u).netloc.lower() in own][:1] + [urljoin(base, "/sitemap.xml")]):
        sm = H.fetch(u, timeout=15)
        if sm.get("status") == 200 and re.search(r"<(?:urlset|sitemapindex)\b", sm.get("text", "")):
            text = sm["text"]
            break
    urls = [u for u in (seo._read_sitemap(text, own)[0] if text else []) if urlparse(u).netloc.lower() in own
            and urlparse(u).path not in ("", "/")]
    until = time.monotonic() + PAGES_S
    pages, other, by_lang, flat = 0, {}, {home["lang"]: {home["og"]}}, []
    for u in _sample(urls):
        if time.monotonic() > until:
            break
        r = H.fetch(u, timeout=15)
        if not r.get("ok") or r.get("status") != 200:
            continue
        p, pages = read(r["text"]), pages + 1
        if name and p["name"] and p["name"] != name:
            other.setdefault(p["name"], []).append(u)
        by_lang.setdefault(p["lang"], set()).add(p["og"])
        if not p["crumbs"]:
            flat.append(u)
    for said, where in other.items():
        out.append(H.finding(f"name_split:{said}", "warn", f"לאתר יש שם שני: „{said}“",
                             f"דף הבית אומר „{name}“. כשיש שני שמות גוגל עלול להציג את הדומיין.",
                             "ב-WebSite.name כתוב את השם של דף הבית בכל העמודים, ואת השם השני ב-alternateName.", where[0]))
    for lang, names in by_lang.items():
        names = sorted(n for n in names if n)
        if len(names) > 1:
            out.append(H.finding(f"og_split:{lang}", "warn", "כמה שמות לאתר בכרטיס השיתוף, באותה שפה",
                                 " · ".join(names[:4]), "כתוב og:site_name אחד לכל העמודים באותה שפה.", base))

    # ── the icon ─────────────────────────────────────────────────────────────────────────────────
    ico, kind = _bytes(urljoin(base, "/favicon.ico"))
    found, drawn = ([("/favicon.ico", ico, kind)] if ico else []), []
    for i in home["icons"]:
        data, kind = _bytes(urljoin(base, i["href"]))
        if not data:
            out.append(H.finding(f"icon_broken:{urlparse(i['href']).path}", "error", "אייקון שהאתר מצהיר עליו לא נטען", "",
                                 "העלה את הקובץ, או הסר את השורה.", urljoin(base, i["href"])))
        elif not i["touch"] and data not in [f[1] for f in found]:
            found.append((i["href"], data, kind))
    if not found:
        out.append(H.finding("icon_missing", "error", "לאתר אין אייקון", "גוגל מציג גלובוס אפור במקומו.",
                             "הוסף favicon.ico ו-link rel=icon.", base))
    elif not ico:
        out.append(H.finding("ico_missing", "warn", "אין favicon.ico",
                             "גוגל, דפדפנים ויישומי הודעות מבקשים אותו גם כשהאתר מצהיר על אייקון אחר.",
                             "הוסף favicon.ico עם 16, 32 ו-48 פיקסלים.", urljoin(base, "/favicon.ico")))
    for href, data, kind in found[:4]:
        f, where = face(data, kind), urljoin(base, href)
        if not f:
            continue
        drawn.append({"href": href, **{k: f.get(k) for k in ("w", "h", "reach", "short")}})
        if not f.get("vector") and max(f["w"], f["h"]) < ICON_MIN and href != "/favicon.ico" and len(found) == 1:
            out.append(H.finding("icon_small", "warn", f"האייקון קטן מ-{ICON_MIN} פיקסלים", f"{f['w']}×{f['h']}",
                                 f"העלה אייקון של {ICON_MIN} פיקסלים לפחות.", where))
        if f["reach"] > EDGE:
            out.append(H.finding(f"icon_edge:{urlparse(where).path}", "warn", "הסימן באייקון נוגע בקצה העיגול",
                                 "גוגל חותך את האייקון לעיגול, והקצוות של הסימן נחתכים.",
                                 "הקטן את הסימן בתוך הרקע, עם שוליים מכל צד.", where))
        elif f["short"] < TINY:
            out.append(H.finding(f"icon_tiny:{urlparse(where).path}", "warn", "הסימן באייקון זעיר ולא נקרא",
                                 "לוגו רחב בתוך ריבוע נעלם בגודל שגוגל מציג.",
                                 "השתמש בסימן קצר, אות או סמל, במקום בלוגו המלא.", where))

    # ── the pages ────────────────────────────────────────────────────────────────────────────────
    if pages and len(flat) * 2 > pages:
        out.append(H.finding("no_breadcrumbs", "info", "רוב העמודים בלי פירורי לחם",
                             "עם BreadcrumbList גוגל מציג את מקום העמוד באתר, במקום כתובת.",
                             "הוסף BreadcrumbList לכל עמוד פנימי.", flat[0]))
    state = ("error" if any(f["severity"] == "error" for f in out) else
             "warn" if any(f["severity"] == "warn" for f in out) else "ok")
    return {"check": "google", "state": state, "findings": out,
            "summary": {"host": host, "name": name, "pages": pages, "icons": drawn, "measured": len(drawn) == len(found[:4])}}
