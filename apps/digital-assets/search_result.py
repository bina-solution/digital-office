"""digital-assets.search_result — how Google shows each of the business's websites, from the slots (DGO-3314).

The owner, msg 4656: «צריך שהתוצאה חיפוש תהיה בסטאנדארט הכי גבוה … וזה צריך להיות מנוהל הכל מתוך יישום זהות».
A website blueprint says, in its `search:` block, which slot is the site's name, its other names, the home
page's title and description, its address, logo, founder and profiles, and which pages its navigation leads
to. This module reads those slots (the result as the slots would make it) and the site's live home page (the
result as Google reads it today), and names every place the two disagree, or a rule Google states fails:

  * the site name — Google takes it from the home page's WebSite structured data, then og:site_name and the
    title; a site that declares none, or three different ones, is shown by its bare domain;
  * the title and description, with the lengths Google shows (60 / 160);
  * the Organization: a logo, the founder, the profiles (sameAs);
  * the canonical address of the home page, on the host the site answers on;
  * the main pages: each answers 200 and has a title of its own — the candidates for sections under the result.

Read-only: it fetches the site's pages and writes nothing. Pure stdlib + requests, run in a worker thread.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import requests

import blueprints
import english
import store

ROLES = ("name", "alternate", "title", "description", "url", "logo", "founder", "profiles")
LIMITS = {"title": 60, "description": 160}
TIMEOUT = 10


def _value(key: str, actives: dict) -> dict:
    s = store.get_slot(key) if key else None
    a = actives.get(key) if key else None
    asset = store.get_asset(a["asset_id"]) if a else None
    out = {"key": key, "known": bool(s), "label": english.name((s or {}).get("label"), key),
           "kind": (s or {}).get("kind") or "", "text": None, "file": None,
           "max": ((s or {}).get("constraints") or {}).get("max_len")}
    if asset:
        if asset.get("file_sha"):
            out["file"] = f"files/{asset['file_sha']}.{asset['file_ext']}"
        if asset.get("text") is not None:
            out["text"] = asset["text"]
    return out


def _lines(text) -> list[str]:
    return [ln.strip() for ln in str(text or "").split("\n") if ln.strip()]


def short_title(title: str) -> str:
    """A page title as a section under the result reads it: the part before « — » or « | », and of a long one
    the part before its colon («הדגמה חיה בדפדפן: 11 יישומים של מערכת ניהול העסק» → «הדגמה חיה בדפדפן»)."""
    short = re.split(r"\s+[—|]\s+", title or "", maxsplit=1)[0].strip()
    if len(short) > 30 and ": " in short:
        short = short.split(": ", 1)[0].strip()
    return short


# ── the live page: what Google reads today ───────────────────────────────────────────────────────
def _jsonld(page: str) -> list[dict]:
    nodes = []
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            doc = json.loads(m.group(1))
        except ValueError:
            continue
        if not isinstance(doc, (dict, list)):          # a bare value ("x", 42) declares nothing
            continue
        for n in (doc if isinstance(doc, list) else [doc] + list(doc.get("@graph") or [])):
            if isinstance(n, dict) and n.get("@type"):
                nodes.append(n)
    return nodes


def _typed(nodes: list[dict], typ: str) -> dict:
    for n in nodes:
        t = n.get("@type")
        if t == typ or (isinstance(t, list) and typ in t):
            return n
    return {}


def _meta(page: str, attr: str, name: str) -> str:
    # `(?<![\w-])`: an attribute by its whole name — `data-da-content="<slot>"` stands before `content=` on every
    # page whose description is a slot, and `\b` matched it (the slot's key read as the description)
    for m in re.finditer(r"<meta\b[^>]*>", page, re.I):
        tag = m.group(0)
        if re.search(rf'(?<![\w-]){attr}\s*=\s*["\']{re.escape(name)}["\']', tag, re.I):
            c = re.search(r'(?<![\w-])content\s*=\s*"([^"]*)"|(?<![\w-])content\s*=\s*\'([^\']*)\'', tag, re.I)
            return htmllib.unescape((c.group(1) if c and c.group(1) is not None else (c.group(2) if c else "")) or "")
    return ""


def read_page(url: str) -> dict:
    """The head of one live page, as a search engine reads it."""
    try:
        r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": "digital-assets search-result"},
                         allow_redirects=True)
        # text/html with no charset is ISO-8859-1 to requests, and a Hebrew title read so differs from every slot
        if "charset" not in (r.headers.get("content-type") or "").lower():
            r.encoding = "utf-8"
        page = r.text if "html" in (r.headers.get("content-type") or "") else ""
        status, final = r.status_code, r.url
    except requests.RequestException as e:
        return {"url": url, "status": 0, "error": type(e).__name__}
    head = page[: page.lower().find("</head>")] if "</head>" in page.lower() else page[:20000]
    t = re.search(r"<title[^>]*>(.*?)</title>", head, re.S | re.I)
    can = re.search(r'<link\b[^>]*rel=["\']canonical["\'][^>]*href=["\']([^"\']+)', head, re.I)
    nodes = _jsonld(page)
    site, org = _typed(nodes, "WebSite"), _typed(nodes, "Organization")
    founder = org.get("founder")
    founder = founder[0] if isinstance(founder, list) and founder else founder
    return {"url": url, "final": final, "status": status,
            "title": htmllib.unescape(re.sub(r"\s+", " ", t.group(1)).strip()) if t else "",
            "description": _meta(head, "name", "description"),
            "site_name": _meta(head, "property", "og:site_name"),
            "robots": _meta(head, "name", "robots"),
            "canonical": can.group(1) if can else "",
            "website": {"name": site.get("name"), "alternateName": site.get("alternateName")} if site else None,
            "organization": {"name": org.get("name"), "logo": org.get("logo"),
                             "founder": (founder or {}).get("name") if isinstance(founder, dict) else founder,
                             "sameAs": org.get("sameAs") or []} if org else None}


# ── the checks: where the slots and the live site disagree, or a rule fails ──────────────────────
def checks(f: dict, live: dict, pages: list[dict]) -> list[dict]:
    out = []

    def add(ok: bool, what: str, fix: str = ""):
        out.append({"ok": bool(ok), "what": what, "fix": "" if ok else fix})

    name = (f["name"]["text"] or "").strip()
    if not live.get("status"):
        add(False, f"דף הבית לא ענה ({live.get('error') or 'אין תשובה'})", "לבדוק שהאתר עולה")
        return out
    site = live.get("website") or {}
    seen = [("WebSite.name", site.get("name")), ("og:site_name", live.get("site_name"))]
    differ = [f"{w} «{v}»" for w, v in seen if (v or "").strip() != name]
    if not name:
        add(False, "אין שם לאתר במשבצת — גוגל יציג את הכתובת", f"למלא «{f['name']['label']}»")
    elif not site.get("name"):
        add(False, "בדף הבית אין WebSite עם שם — גוגל מציג את הכתובת במקום השם",
            f"WebSite.name מהמשבצת «{f['name']['label']}»: «{name}»")
    elif differ:
        add(False, "שם האתר לא אחיד: " + ", ".join(differ) + f" — במשבצת «{name}»",
            "שם אחד ממשבצת אחת, בכל מקום שגוגל קורא")
    else:
        add(True, f"שם האתר «{name}» אחיד ב-WebSite וב-og:site_name")
    for role in ("title", "description"):
        val = (f[role]["text"] or "").strip()
        lim = f[role]["max"] or LIMITS[role]
        label, longer = ("הכותרת", "ארוכה") if role == "title" else ("התיאור", "ארוך")
        if not val:
            add(False, f"{label} של דף הבית לא במשבצת — האתר מציג «{(live.get(role) or '—')[:80]}»",
                f"להעתיק את {label} שבאתר ל«{f[role]['label']}», ומשם לנהל")
        elif len(val) > lim:
            add(False, f"{label} {longer} מ-{lim} תווים ({len(val)}) — גוגל יקצץ", "לקצר במשבצת")
        elif val != (live.get(role) or "").strip():
            add(False, f"{label} באתר שונה מהמשבצת: «{(live.get(role) or '—')[:80]}»", "האתר יקרא את המשבצת")
        else:
            add(True, f"{label} ({len(val)}/{lim}) — באתר כמו במשבצת")
    org = live.get("organization") or {}
    if not org:
        add(False, "אין Organization בדף הבית — בלי לוגו, מייסד ופרופילים", "Organization מהמשבצות")
    else:
        add(bool(org.get("logo")), "לוגו ב-Organization" if org.get("logo") else "ל-Organization אין לוגו",
            f"מ«{f['logo']['label']}»")
        want = _lines(f["profiles"]["text"])
        have = org.get("sameAs") if isinstance(org.get("sameAs"), list) else [org.get("sameAs")]
        missing = [u for u in want if u not in (have or [])]
        n = len(have or [])
        add(bool(want) and not missing, ("פרופיל אחד" if n == 1 else f"{n} פרופילים") + " ב-sameAs" + (
            f", {len(missing)} מהמשבצת חסרים" if missing else ""),
            f"«{f['profiles']['label']}» — שורה לכל פרופיל")
    home = (f["url"]["text"] or "").strip()
    can = live.get("canonical") or ""
    if can and home and urlparse(can).netloc != urlparse(live.get("final") or home).netloc:
        add(False, f"הכתובת הקנונית של דף הבית ({can}) על שרת אחר מזה שעונה ({urlparse(live.get('final') or home).netloc})",
            "כתובת קנונית על השרת שמגיש את האתר")
    elif not can:
        add(False, "לדף הבית אין כתובת קנונית", "rel=canonical לכתובת דף הבית")
    else:
        add(True, f"כתובת קנונית {can}")
    if "noindex" in (live.get("robots") or "").lower():
        add(False, "דף הבית מסומן noindex — גוגל לא יציג אותו", "להסיר noindex")
    bad = [p for p in pages if p["live"].get("status") != 200]
    titles = [p["live"].get("title") for p in pages if p["live"].get("status") == 200]
    if bad:
        add(False, "עמודים בניווט שלא עונים: " + ", ".join(f"{p['path']} ({p['live'].get('status')})" for p in bad),
            "ניווט לעמודים אמיתיים בלבד")
    if len(set(titles)) < len(titles):
        add(False, "שני עמודים ראשיים באותה כותרת", "כותרת משלו לכל עמוד")
    if pages and not bad and len(set(titles)) == len(titles):
        add(True, f"{len(pages)} עמודים ראשיים עונים, כל אחד בכותרת משלו — מועמדים לקישורי משנה")
    return out


def profile(bid: str, b: dict, live: bool = True) -> dict:
    s = b.get("search") or {}
    actives = store.active_map()
    f = {role: {**_value(s.get(role) or "", actives), "role": role} for role in ROLES}
    home = (f["url"]["text"] or "").strip()
    pages = [{"path": p.get("path") or "", **{"title_key": p.get("title") or ""},
              "title": (_value(p.get("title") or "", actives)["text"] or "")} for p in s.get("pages") or []]
    got = {"status": 0, "error": "אין כתובת אתר במשבצת"}
    if live and home:
        with ThreadPoolExecutor(max_workers=5) as pool:
            jobs = [pool.submit(read_page, home)] + [pool.submit(read_page, urljoin(home.rstrip("/") + "/", p["path"]))
                                                    for p in pages]
            got = jobs[0].result()
            for p, j in zip(pages, jobs[1:]):
                p["live"] = j.result()
    for p in pages:
        p.setdefault("live", {})
        # what the page shows when it answers (a site may not read its title slot yet); else the slot's
        shown = p["live"].get("title") if p["live"].get("status") == 200 else ""
        p["short"] = short_title(shown or p["title"] or p["path"])
        p["description"] = p["live"].get("description") or ""
    return {"id": bid, "label": english.name(b.get("name"), bid), "host": urlparse(home).netloc,
            "url": home, "fields": [f[r] for r in ROLES], "pages": pages, "live": got,
            "checks": checks(f, got, pages) if live else []}


def all_profiles(live: bool = True) -> list[dict]:
    applied = store.applied()
    return [profile(bid, b, live) for bid, b in sorted(blueprints.all_blueprints().items(),
                                                        key=lambda kv: kv[1].get("order") or 99)
            if bid in applied and b.get("search")]
