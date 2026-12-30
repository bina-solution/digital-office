"""render — techglob's public site, written as finished files from the stored articles (DGO-2820).

Pure: `site(articles, base)` answers {path: bytes} and touches nothing. The pages are Hebrew, right to left, and
static, because the sites app on vps1 serves a folder (apps/sites/AGENT.md, «mode: office»). Every article page
carries NewsArticle structured data whose `isBasedOn` is the list of its sources, and that same list is printed
under the text: a reader and a search engine see the same sources.

The colours are the office palette's own values (platform-base/bina-ui/theme-tokens.css, «Olive Grove»), written
here as Python strings because a public page cannot read the console's tokens (scripts/refactor/palette-lint.py).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import pathlib
import struct
import urllib.parse
import zlib
from xml.sax.saxutils import escape as xesc

NAME = "טכנוגלוב"
NAME_EN = "techglob"
TAGLINE = "חדשות טכנולוגיה מבית בינה סולושנס"
DESCRIPTION = ("טכנוגלוב — חדשות טכנולוגיה בעברית מבית בינה סולושנס: בינה מלאכותית, חומרה, סייבר, ענן וסטארטאפים. "
               "כל כתבה נכתבת במילים שלנו ומקשרת לכל המקורות שעליהם היא מבוססת.")
PUBLISHER = "בינה סולושנס"
PUBLISHER_URL = "https://bina-solutions.co.il/"

#: the site's sections, in the order of the menu: id → (Hebrew name, one line about it)
SECTIONS = {
    "ai": ("בינה מלאכותית", "מודלים, כלים ומחקר בבינה מלאכותית"),
    "tech": ("טכנולוגיה", "מוצרים, פלטפורמות ותעשיית הטכנולוגיה"),
    "hardware": ("חומרה וגאדג'טים", "מעבדים, מאיצים, טלפונים ומכשירים"),
    "cyber": ("סייבר", "אבטחת מידע, פרצות ותקיפות"),
    "cloud": ("ענן וקוד פתוח", "ענן, תוכנה, פיתוח וקוד פתוח"),
    "startups": ("סטארטאפים והייטק", "חברות, גיוסים והייטק ישראלי"),
}

MONTHS_HE = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר",
             "נובמבר", "דצמבר"]

# the palette's values (theme-tokens.css): light ground, then dark
TILE, GLYPH, ACCENT = "#1b5e4a", "#fbfcfc", "#7ecfad"
LIGHT = {"bg": "#f3f5f7", "surface": "#ffffff", "surface2": "#f9fafb", "ink": "#1f2a17", "muted": "#6a7068",
         "line": "#dcdfde", "accent": "#1b5e4a", "accent_soft": "#e7eae4", "link": "#2a6fc4"}
DARK = {"bg": "#0f1915", "surface": "#172620", "surface2": "#13201b", "ink": "#f3f5f7", "muted": "#a9b6af",
        "line": "#2d4239", "accent": "#7ecfad", "accent_soft": "#384629", "link": "#7baae3"}


# --- time ---------------------------------------------------------------------------------------------------------

def _last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def israel(t: dt.datetime) -> dt.datetime:
    """A UTC time in Israel's clock. zoneinfo when the image has the zone; otherwise Israel's rule since 2013
    (summer from the Friday before March's last Sunday, 02:00, to October's last Sunday, 02:00)."""
    t = t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return t.astimezone(ZoneInfo("Asia/Jerusalem"))
    except Exception:  # noqa: BLE001 — no tz database in the image
        y = t.astimezone(dt.timezone.utc).year
        start = dt.datetime.combine(_last_sunday(y, 3) - dt.timedelta(days=2), dt.time(0), dt.timezone.utc)
        end = dt.datetime.combine(_last_sunday(y, 10) - dt.timedelta(days=1), dt.time(23), dt.timezone.utc)
        hours = 3 if start <= t < end else 2
        return t.astimezone(dt.timezone(dt.timedelta(hours=hours)))


def parse(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def iso(ts: str) -> str:
    return israel(parse(ts)).isoformat(timespec="seconds")


def he_date(ts: str, with_time: bool = True) -> str:
    t = israel(parse(ts))
    out = f"{t.day} ב{MONTHS_HE[t.month - 1]} {t.year}"
    return f"{out}, {t:%H:%M}" if with_time else out


# --- pieces -------------------------------------------------------------------------------------------------------

def e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def article_path(a: dict) -> str:
    return f"/news/{a['slug']}.html"


def web_url(u: str) -> str:
    """A source's address only when it is a web address: a `javascript:` or `data:` link from a third party's page
    must never become a link on ours ('' then, and the source is printed without one)."""
    u = (u or "").strip()
    return u if u.lower().startswith(("https://", "http://")) else ""


def site_name(s: dict) -> str:
    """The source as a reader knows it — its site (yourstory.com), not newsflow's slug for it (yourstory-ai)."""
    h = urllib.parse.urlsplit(web_url(s.get("url") or "")).netloc.lower()
    return (h[4:] if h.startswith("www.") else h) or (s.get("source") or "")


def mark_svg(size: int = 40) -> str:
    """The mark: a globe on the office's green tile."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}" '
            f'aria-hidden="true"><rect width="64" height="64" rx="14" fill="{TILE}"/>'
            f'<circle cx="32" cy="32" r="19" fill="none" stroke="{GLYPH}" stroke-width="4"/>'
            f'<ellipse cx="32" cy="32" rx="8" ry="19" fill="none" stroke="{ACCENT}" stroke-width="3"/>'
            f'<path d="M13 32h38M16 22h32M16 42h32" stroke="{ACCENT}" stroke-width="3" fill="none"/></svg>')


def css() -> str:
    def vars_(p: dict) -> str:
        return ";".join(f"--{k.replace('_', '-')}:{v}" for k, v in p.items())
    return f""":root{{{vars_(LIGHT)};color-scheme:light dark}}
@media (prefers-color-scheme: dark){{:root{{{vars_(DARK)}}}}}
*{{box-sizing:border-box}}
html{{-webkit-text-size-adjust:100%}}
body{{margin:0;background:var(--bg);color:var(--ink);font:17px/1.75 "Assistant","Rubik","Segoe UI","Noto Sans Hebrew",Arial,sans-serif}}
a{{color:var(--link);text-decoration:none}} a:hover{{text-decoration:underline}}
.wrap{{max-width:1080px;margin:0 auto;padding:0 16px}}
header.top{{background:var(--surface);border-bottom:1px solid var(--line)}}
header.top .wrap{{display:flex;align-items:center;gap:12px;padding-top:12px;padding-bottom:8px;flex-wrap:wrap}}
.brand{{display:flex;align-items:center;gap:10px;color:var(--ink)}} .brand:hover{{text-decoration:none}}
.brand b{{font-size:26px;line-height:1.1;letter-spacing:-.01em}} .brand small{{display:block;color:var(--muted);font-size:13px}}
nav.sections{{display:flex;gap:4px 14px;flex-wrap:wrap;width:100%;padding:6px 0 4px;font-size:15px}}
nav.sections a{{color:var(--ink);white-space:nowrap}} nav.sections a.on{{color:var(--accent);font-weight:700}}
main{{padding:20px 0 40px}}
h1.visually-plain{{font-size:18px;color:var(--muted);font-weight:600;margin:0 0 12px}}
h1{{font-size:30px;line-height:1.3;margin:6px 0 10px}} h2{{font-size:21px;line-height:1.4;margin:0 0 6px}}
.lead{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:20px;margin-bottom:22px}}
.lead h2{{font-size:27px}}
.list{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px}}
.card{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:16px}}
.card h2 a,.lead h2 a{{color:var(--ink)}}
.meta{{color:var(--muted);font-size:14px}} .meta a{{color:var(--muted)}}
.tag{{display:inline-block;background:var(--accent-soft);color:var(--ink);border-radius:999px;padding:0 10px;font-size:13px;margin-inline-end:6px}}
.dek{{font-size:19px;color:var(--ink);margin:0 0 6px}}
article.story{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:22px 22px 8px;max-width:760px}}
article.story p{{margin:0 0 16px}}
.crumbs{{font-size:14px;color:var(--muted)}} .crumbs a{{color:var(--muted)}}
.sources{{border-top:1px solid var(--line);margin-top:20px;padding-top:12px}}
.sources h2{{font-size:18px}} .sources ol{{padding-inline-start:22px;margin:0 0 14px}} .sources li{{margin:0 0 6px}}
.sources .from{{color:var(--muted);font-size:14px}}
.more{{max-width:760px;margin-top:22px}} .more ul{{padding-inline-start:20px}}
.pagehead p{{color:var(--muted);margin-top:0}}
footer.bottom{{border-top:1px solid var(--line);background:var(--surface);color:var(--muted);font-size:14px}}
footer.bottom .wrap{{padding-top:16px;padding-bottom:22px}} footer.bottom a{{color:var(--muted);text-decoration:underline}}
.prose{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:22px;max-width:760px}}
@media (max-width:600px){{h1{{font-size:25px}} .lead h2{{font-size:23px}} body{{font-size:16.5px}} article.story,.prose{{padding:16px 16px 4px}}}}
"""


def _jsonld(obj) -> str:
    # every <, > and & as its \u escape: `</` alone left `<!--<script` open, which swallows the rest of the page
    return ('<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("&", "\\u0026")
            + "</script>")


def page(base: str, path: str, title: str, desc: str, body: str, *, section: str = "", ld: list | None = None,
         og_type: str = "website", verify: str = "", extra_head: str = "", asset_v: str = "") -> bytes:
    url = base + path
    nav = "".join(f'<a href="/section/{sid}.html"{" class=on" if sid == section else ""}>{e(n)}</a>'
                  for sid, (n, _) in SECTIONS.items())
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{e(title)}</title>",
        f'<meta name="description" content="{e(desc)}">',
        f'<link rel="canonical" href="{e(url)}">',
        '<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1">',
        f'<meta property="og:site_name" content="{e(NAME)}">',
        f'<meta property="og:locale" content="he_IL">',
        f'<meta property="og:type" content="{og_type}">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(desc)}">',
        f'<meta property="og:url" content="{e(url)}">',
        f'<meta property="og:image" content="{e(base)}/assets/og.png">',
        '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="theme-color" content="{TILE}">',
        '<link rel="icon" href="/favicon.ico" sizes="48x48">',
        '<link rel="icon" href="/favicon.svg" type="image/svg+xml">',
        f'<link rel="alternate" type="application/rss+xml" title="{e(NAME)}" href="{e(base)}/rss.xml">',
        f'<link rel="stylesheet" href="/assets/style.css?v={asset_v}">',
    ]
    if verify:
        head.append(f'<meta name="google-site-verification" content="{e(verify)}">')
    head.append(extra_head)
    head += [_jsonld(x) for x in (ld or [])]
    year = dt.date.today().year
    doc = f"""<!doctype html>
<html lang="he" dir="rtl">
<head>
{chr(10).join(h for h in head if h)}
</head>
<body>
<header class="top"><div class="wrap">
<a class="brand" href="/" aria-label="{e(NAME)} — דף הבית">{mark_svg(42)}<span><b>{e(NAME)}</b><small>{e(TAGLINE)}</small></span></a>
<nav class="sections" aria-label="מדורים"><a href="/"{" class=on" if path == "/" else ""}>ראשי</a>{nav}</nav>
</div></header>
<main><div class="wrap">
{body}
</div></main>
<footer class="bottom"><div class="wrap">
<p>{e(NAME)} ({NAME_EN}) — {e(TAGLINE)}. כל כתבה נכתבת במילים שלנו ומקשרת לכל המקורות שעליהם היא מבוססת.</p>
<p><a href="/about.html">אודות ומדיניות מערכת</a> · <a href="/archive.html">ארכיון</a> · <a href="/rss.xml">RSS</a> · © {year} <a href="{PUBLISHER_URL}">{e(PUBLISHER)}</a></p>
</div></footer>
</body>
</html>
"""
    return doc.encode("utf-8")


def _org(base: str) -> dict:
    return {"@type": "NewsMediaOrganization", "@id": base + "/#org", "name": NAME, "alternateName": NAME_EN,
            "url": base + "/", "logo": {"@type": "ImageObject", "url": base + "/assets/logo.svg"},
            "publishingPrinciples": base + "/about.html",
            "parentOrganization": {"@type": "Organization", "name": PUBLISHER, "url": PUBLISHER_URL}}


def _card(a: dict, lead: bool = False) -> str:
    sec = SECTIONS.get(a["section"], ("", ""))[0]
    n = len(a["sources"])
    return (f'<{"div class=lead" if lead else "div class=card"}><h2><a href="{article_path(a)}">{e(a["headline"])}</a></h2>'
            f'<p class="{"dek" if lead else ""}">{e(a["dek"])}</p>'
            f'<p class="meta"><span class="tag">{e(sec)}</span><time datetime="{iso(a["published_at"])}">'
            f'{he_date(a["published_at"])}</time> · {n} {"מקור" if n == 1 else "מקורות"}</p></div>')


# --- pages --------------------------------------------------------------------------------------------------------

def article_page(base: str, a: dict, same_section: list[dict], asset_v: str) -> bytes:
    url = base + article_path(a)
    sec_name = SECTIONS.get(a["section"], ("טכנולוגיה", ""))[0]
    paras = "".join(f"<p>{e(p)}</p>" for p in a["body"])
    srcs = "".join(
        # dir=auto: an English title keeps its own order inside the right-to-left list
        (f'<li><a dir="auto" href="{e(web_url(s["url"]))}" rel="noopener" target="_blank">'
         f'{e(s.get("title") or s["url"])}</a> ' if web_url(s["url"]) else f'<li><bdi>{e(s.get("title") or "")}</bdi> ')
        + f'<span class="from">— {e(site_name(s))}</span></li>' for s in a["sources"])
    more = "".join(f'<li><a href="{article_path(x)}">{e(x["headline"])}</a></li>' for x in same_section[:6])
    ld = [{
        "@context": "https://schema.org", "@type": "NewsArticle", "@id": url + "#article",
        "headline": a["headline"][:110], "description": a["dek"], "inLanguage": "he",
        "datePublished": iso(a["published_at"]), "dateModified": iso(a.get("modified_at") or a["published_at"]),
        "mainEntityOfPage": {"@type": "WebPage", "@id": url}, "url": url,
        "image": [base + "/assets/og.png"], "articleSection": sec_name, "keywords": a.get("tags") or [],
        "author": {"@type": "Organization", "name": f"מערכת {NAME}", "url": base + "/about.html"},
        "publisher": _org(base),
        "isBasedOn": [{"@type": "NewsArticle", "url": web_url(s["url"]), "headline": s.get("title") or "",
                       "publisher": {"@type": "Organization", "name": site_name(s)}}
                      for s in a["sources"] if web_url(s["url"])],
        "isAccessibleForFree": True,
    }, {
        "@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "ראשי", "item": base + "/"},
            {"@type": "ListItem", "position": 2, "name": sec_name, "item": f"{base}/section/{a['section']}.html"},
            {"@type": "ListItem", "position": 3, "name": a["headline"], "item": url}]}]
    tags = "".join(f'<span class="tag">{e(t)}</span>' for t in (a.get("tags") or []))
    body = f"""<p class="crumbs"><a href="/">ראשי</a> › <a href="/section/{a['section']}.html">{e(sec_name)}</a></p>
<article class="story">
<h1>{e(a['headline'])}</h1>
<p class="dek">{e(a['dek'])}</p>
<p class="meta">מערכת {e(NAME)} · <time datetime="{iso(a['published_at'])}">{he_date(a['published_at'])}</time></p>
{paras}
<p>{tags}</p>
<section class="sources" aria-labelledby="src-h"><h2 id="src-h">המקורות לכתבה</h2>
<ol>{srcs}</ol></section>
</article>
{f'<section class="more"><h2>עוד ב{e(sec_name)}</h2><ul>{more}</ul></section>' if more else ''}"""
    extra = (f'<meta property="article:published_time" content="{iso(a["published_at"])}">'
             f'<meta property="article:section" content="{e(sec_name)}">')
    return page(base, article_path(a), f"{a['headline']} | {NAME}", a["dek"], body, section=a["section"], ld=ld,
                og_type="article", extra_head=extra, asset_v=asset_v)


def home_page(base: str, arts: list[dict], verify: str, asset_v: str) -> bytes:
    if arts:
        lead, rest = arts[0], arts[1:40]
        body = (f'<h1 class="visually-plain">{e(NAME)} — חדשות טכנולוגיה</h1>' + _card(lead, lead=True)
                + '<div class="list">' + "".join(_card(a) for a in rest) + "</div>")
    else:
        body = f"<h1>{e(NAME)} — חדשות טכנולוגיה</h1><p>הכתבות הראשונות בדרך.</p>"
    ld = [{"@context": "https://schema.org", "@type": "WebSite", "@id": base + "/#site", "name": NAME,
           "alternateName": NAME_EN, "url": base + "/", "inLanguage": "he", "publisher": {"@id": base + "/#org"}},
          {"@context": "https://schema.org", **_org(base)}]
    return page(base, "/", f"{NAME} — {TAGLINE}", DESCRIPTION, body, ld=ld, verify=verify, asset_v=asset_v)


def section_page(base: str, sid: str, arts: list[dict], asset_v: str) -> bytes:
    name, about = SECTIONS[sid]
    cards = "".join(_card(a) for a in arts[:100]) or "<p>אין עדיין כתבות במדור הזה.</p>"
    body = (f'<div class="pagehead"><h1>{e(name)}</h1><p>{e(about)} — כל הכתבות במדור, מהחדשה לישנה.</p></div>'
            f'<div class="list">{cards}</div>')
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{name} | {NAME}",
           "url": f"{base}/section/{sid}.html", "inLanguage": "he", "isPartOf": {"@id": base + "/#site"}}]
    return page(base, f"/section/{sid}.html", f"{name} — חדשות | {NAME}", f"{about}. חדשות {name} בעברית ב{NAME}.",
                body, section=sid, ld=ld, asset_v=asset_v)


def archive_page(base: str, arts: list[dict], asset_v: str) -> bytes:
    days: dict[str, list] = {}
    for a in arts:
        days.setdefault(he_date(a["published_at"], with_time=False), []).append(a)
    body = "<h1>ארכיון הכתבות</h1>" + "".join(
        f"<h2>{e(d)}</h2><ul>" + "".join(f'<li><a href="{article_path(a)}">{e(a["headline"])}</a></li>' for a in xs)
        + "</ul>" for d, xs in days.items())
    return page(base, "/archive.html", f"ארכיון | {NAME}", f"כל הכתבות של {NAME}, לפי יום.", body, asset_v=asset_v)


def about_page(base: str, asset_v: str) -> bytes:
    body = f"""<div class="prose">
<h1>אודות {e(NAME)} ומדיניות המערכת</h1>
<p>{e(NAME)} ({NAME_EN}) הוא אתר חדשות טכנולוגיה בעברית, שירות של <a href="{PUBLISHER_URL}">{e(PUBLISHER)}</a>. בכל יום אנחנו עוברים על חדשות הטכנולוגיה מאתרי חדשות בישראל ובעולם ומפרסמים לפחות עשר כתבות.</p>
<h2>איך נכתבת כתבה</h2>
<p>הכתבות נכתבות במערכת כתיבה אוטומטית של בינה סולושנס, שמבוססת על מודל שפה. המערכת קוראת את הכתבות המקוריות ומחברת מהן כתבה חדשה בעברית, במילים שלנו. היא מאחדת כמה מקורות כשיש, ומוסיפה הסבר על המשמעות.</p>
<ul>
<li><b>מקורות:</b> כל כתבה מקשרת לכל המקורות שעליהם היא מבוססת, ברשימה «המקורות לכתבה» שבסופה. הרשימה נכתבת על ידי המערכת עצמה, לפי מה שנקרא בפועל.</li>
<li><b>לא מעתיקים:</b> לפני פרסום, כל כתבה נבדקת מול המקורות שלה. כתבה שיש בה רצף של שמונה מילים זהות לאחד המקורות לא מתפרסמת.</li>
<li><b>לא ממציאים:</b> המערכת כותבת רק עובדות שמופיעות במקורות, עם ייחוס. כתבה שמופיע בה מספר שלא נמצא באף מקור לא מתפרסמת. סיפור שאת המקורות שלו לא הצלחנו לקרוא לא נכתב בכלל.</li>
<li><b>תיקונים:</b> מצאתם טעות? כתבו לנו דרך <a href="{PUBLISHER_URL}">אתר בינה סולושנס</a> ונתקן.</li>
</ul>
<p>זכויות היוצרים בכתבות המקור שמורות לבעליהן. {e(NAME)} מקשר אליהן, ולא מעתיק מהן טקסט או תמונות.</p>
</div>"""
    return page(base, "/about.html", f"אודות ומדיניות מערכת | {NAME}", f"מי אנחנו ואיך נכתבות הכתבות ב{NAME}.", body,
                asset_v=asset_v)


def not_found_page(base: str, asset_v: str) -> bytes:
    body = '<div class="prose"><h1>הדף לא נמצא</h1><p>אולי הכתבה עברה מקום. <a href="/">לדף הבית</a> · <a href="/archive.html">לארכיון</a></p></div>'
    return page(base, "/404.html", f"הדף לא נמצא | {NAME}", "הדף לא נמצא", body, asset_v=asset_v)


# --- feeds --------------------------------------------------------------------------------------------------------

def sitemap(base: str, arts: list[dict], built: str) -> bytes:
    rows = [(base + "/", built), (base + "/about.html", built), (base + "/archive.html", built)]
    rows += [(f"{base}/section/{sid}.html", built) for sid in SECTIONS]
    rows += [(base + article_path(a), iso(a.get("modified_at") or a["published_at"])) for a in arts]
    body = "".join(f"<url><loc>{xesc(u)}</loc><lastmod>{t}</lastmod></url>" for u, t in rows)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + body + "</urlset>\n").encode("utf-8")


def news_sitemap(base: str, arts: list[dict], now: dt.datetime) -> bytes:
    """Google News: only what was published in the last two days (its rule), at most 1,000."""
    fresh = [a for a in arts if now - parse(a["published_at"]) <= dt.timedelta(hours=48)][:1000]
    body = "".join(
        f"<url><loc>{xesc(base + article_path(a))}</loc><news:news><news:publication><news:name>{xesc(NAME)}"
        f"</news:name><news:language>he</news:language></news:publication><news:publication_date>{iso(a['published_at'])}"
        f"</news:publication_date><news:title>{xesc(a['headline'])}</news:title></news:news></url>" for a in fresh)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">' + body + "</urlset>\n").encode("utf-8")


def rss(base: str, arts: list[dict]) -> bytes:
    def rfc822(ts: str) -> str:
        return parse(ts).astimezone(dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    items = "".join(
        f"<item><title>{xesc(a['headline'])}</title><link>{xesc(base + article_path(a))}</link>"
        f"<guid isPermaLink=\"true\">{xesc(base + article_path(a))}</guid><pubDate>{rfc822(a['published_at'])}</pubDate>"
        f"<category>{xesc(SECTIONS.get(a['section'], ('',))[0])}</category><description>{xesc(a['dek'])}</description></item>"
        for a in arts[:50])
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
            f"<title>{xesc(NAME)}</title><link>{xesc(base)}/</link><description>{xesc(TAGLINE)}</description>"
            f'<language>he</language><atom:link href="{xesc(base)}/rss.xml" rel="self" type="application/rss+xml"/>'
            + items + "</channel></rss>\n").encode("utf-8")


def robots(base: str) -> bytes:
    return (f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\nSitemap: {base}/news-sitemap.xml\n").encode()


# --- the image ----------------------------------------------------------------------------------------------------

def _hex(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def og_png(w: int = 1200, h: int = 630) -> bytes:
    """The share image: the mark's globe, large, on the green tile — drawn here, so no image library is needed."""
    bg, ring, acc = bytes(_hex(TILE)), bytes(_hex(GLYPH)), bytes(_hex(ACCENT))
    cx, cy, r, t = w // 2, h // 2, 210, 20
    rows = []
    for y in range(h):
        dy = y - cy
        row = bytearray(bg * w)
        for x in range(cx - r - t, cx + r + t):
            dx = x - cx
            d2 = dx * dx + dy * dy
            px = None
            if (r - t) ** 2 <= d2 <= r * r:
                px = ring
            elif d2 < (r - t) ** 2:
                # the meridian: an ellipse of half-width r*0.42; the parallels: three bands
                ex = (dx / (r * 0.42)) ** 2 + (dy / r) ** 2
                if 0.86 <= ex <= 1.0 or abs(dy) < 7 or abs(abs(dy) - r * 0.52) < 6:
                    px = acc
            if px:
                row[x * 3:x * 3 + 3] = px
        rows.append(b"\x00" + bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


# --- the whole site -----------------------------------------------------------------------------------------------

def site(articles: list[dict], base: str, verify: str = "", now: dt.datetime | None = None,
         og: bytes | None = None) -> dict[str, bytes]:
    """Every file of the site, newest article first. `og` is the share image when it was already drawn."""
    now = now or dt.datetime.now(dt.timezone.utc)
    base = base.rstrip("/")
    arts = sorted(articles, key=lambda a: a["published_at"], reverse=True)
    style = css().encode()
    v = hashlib.sha256(style).hexdigest()[:10]
    built = israel(now).isoformat(timespec="seconds")
    files: dict[str, bytes] = {
        "assets/style.css": style,
        "assets/logo.svg": mark_svg(512).replace(' aria-hidden="true"', "").encode(),
        "favicon.svg": mark_svg(64).replace(' aria-hidden="true"', "").encode(),
        "favicon.ico": pathlib.Path(__file__).with_name("favicon.ico").read_bytes(),   # mark_svg at 16, 32 and 48
        "assets/og.png": og or og_png(),
        "index.html": home_page(base, arts, verify, v),
        "about.html": about_page(base, v),
        "archive.html": archive_page(base, arts, v),
        "404.html": not_found_page(base, v),
        "sitemap.xml": sitemap(base, arts, built),
        "news-sitemap.xml": news_sitemap(base, arts, now),
        "rss.xml": rss(base, arts),
        "robots.txt": robots(base),
    }
    by_section: dict[str, list] = {sid: [] for sid in SECTIONS}
    for a in arts:
        by_section.setdefault(a["section"], []).append(a)
    for sid in SECTIONS:
        files[f"section/{sid}.html"] = section_page(base, sid, by_section[sid], v)
    for a in arts:
        # only the ones before it: a new article then changes no older page, and a push carries what is new
        # (the second reader measured 17 of 49 files changed by one article while every page listed the newest)
        same = [x for x in by_section.get(a["section"], []) if x["published_at"] < a["published_at"]]
        files[article_path(a).lstrip("/")] = article_page(base, a, same, v)
    return files
