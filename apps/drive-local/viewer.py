"""viewer — the page a PERSON opens at a share link: the document itself, drawn to fit a phone (DGO-2718).

The share link `/file/d/<id>/view` is opened two ways, and it stays ONE link for both (the owner, msg 2761:
«למה שתי קישורים ? תדווח באג»):
  * a SERVICE fetches it server-side (apitools, a workflow, curl) and gets the bytes, as it always has;
  * a PERSON opens it in a browser — where a PDF the browser shows by itself is a «view / Open» card in
    Telegram's Android browser (msg 2753), and a picture wider than the phone is cut on its right (msg 2764).

So the link answers a browser's NAVIGATION with this page and every other request with the bytes. A navigation
is told by its Accept (the one request header «קבצים» hands this engine that says it): a browser opening a page
or a frame lists `text/html` FIRST and names `application/xhtml+xml` (Chrome, Android's WebView, Firefox,
Safari, Edge), and the services do not — python-requests and curl send `*/*`, urllib none, axios
`application/json, text/plain, */*`, n8n's HTTP Request node `application/json,text/html,application/xhtml+xml,…`
(text/html at q=1 but not first: a q-value `best_match` would hand n8n this page instead of the PDF), and Java's
HttpURLConnection `text/html, image/gif, image/jpeg, *; q=.2, */*; q=.2` (first, but no xhtml). `?dl=1`
(download) and `?raw=1` (the bytes inline) are always the bytes.

This is the drive's own page, not a user's file (that is media.serve_headers): no script at all, and a CSP that
lets it show only its own pictures — and no `sandbox`, which a user's file gets: a sandboxed page asks for its
pictures from an opaque origin, without the sign-in, and the hub's gate refused them (403, lane-4, measured).
Every address in it is a bare query (`?page=2`), resolved against the link itself wherever it is mounted — on
drive.<office>, behind the console's /a/<tile>/, through a linked office's door. That holds because the page
carries its own `<base href="">` (the link itself): the console's proxy writes `<base href="/a/<tile>/">` into a
page that has none (console/app.py `_inject_base`), which would send `?page=2` to the drive's own screen.
"""
import json
import os
from html import escape

import media

#: What the viewer draws: a PDF as its pages, a picture a browser draws by itself. Anything else is the bytes.
_PICTURES = ("image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/bmp")

#: The page runs nothing and loads nothing but its own pictures; only its own <base> (the link itself) is allowed.
CSP = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'self'; form-action 'none'"

# Olive Grove's own values (platform-base/bina-ui/theme-tokens.css), light and dark: this page carries no
# stylesheet of the office, and a colour that is not the palette's is G82's failure.
_STYLE = """
:root{color-scheme:light dark;--bg:#f3f5f7;--surface:#fff;--ink:#1f2a17;--line:#dcdfde;--olive:#56693f;--olive-ink:#f3f5f7;
  --olive-d:#475734}
@media (prefers-color-scheme:dark){:root{--bg:#0f1915;--surface:#172620;--ink:#f3f5f7;--line:#2d4239;--olive-d:#a5ba8c}}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.4 "Segoe UI","Noto Sans Hebrew",system-ui,-apple-system,Arial,sans-serif}
header{position:sticky;top:0;z-index:1;display:flex;align-items:center;gap:12px;padding:10px 16px;
  background:var(--surface);border-bottom:1px solid var(--line)}
h1{flex:1;min-width:0;margin:0;font-size:15px;font-weight:600;overflow-wrap:anywhere}
a.dl{flex:none;padding:8px 14px;border-radius:8px;background:var(--olive);color:var(--olive-ink);
  font-weight:600;text-decoration:none}
main{max-width:960px;margin:0 auto;padding:12px 0 24px}
img{display:block;max-width:100%;height:auto;margin:0 auto 12px;background:var(--surface);
  box-shadow:0 0 0 1px var(--line)}
img.pg{width:100%}
p.more{margin:0;padding:0 16px;text-align:center}
p.more a{color:var(--olive-d);font-weight:600}
"""


def wants_page(accept, args):
    """Whether this request is a browser OPENING the link (a page or a frame), and so gets the viewer."""
    if args.get("dl") or args.get("raw") or args.get("page"):
        return False
    ranges = [r.split(";", 1)[0].strip().lower() for r in str(accept or "").split(",")]
    return ranges[0] == "text/html" and "application/xhtml+xml" in ranges


def kind_of(name, mime):
    """`pdf`, `picture`, or '' — what the viewer draws of this file."""
    mime = media.mime_for(name, mime)
    if mime == "application/pdf":
        return "pdf"
    return "picture" if mime in _PICTURES else ""


def en():
    """Whether the office's language is English (the compiled registry's locale.json; drive-host's engine reads the
    same file). A page a person opens is drawn in it (DGO-3868)."""
    path = os.environ.get("OFFICE_LOCALE_FILE") or os.path.join(os.environ.get("DGO_REGISTRY_DIR") or "/registry", "locale.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("active") == "en"
    except (OSError, ValueError, AttributeError):
        return False


def said(he, english):
    return english if en() else he


def lang_dir():
    return said('lang="he" dir="rtl"', 'lang="en" dir="ltr"')


def page(name, kind, pages=None, md5=""):
    """The viewer's HTML. `pages` is a PDF's {"count", "sizes": [[w, h], …]} (media_jobs.pdf_pages) — the shape
    each page holds before its picture arrives. The document is named without its extension: in a Hebrew line
    `נובמבר 2026.pdf` is drawn `pdf.2026`, and the download keeps the whole name (Content-Disposition).
    A page's picture is kept by the browser for a day, so its address carries the content's mark: a file whose
    content was replaced shows its new pages at once (DGO-4184)."""
    mark = f"&amp;v={escape(str(md5)[:8])}" if md5 else ""
    name = str(name or said("קובץ", "File"))
    title = escape(name[:-len(media.ext_of(name)) - 1] if media.ext_of(name) else name)
    if kind == "pdf":
        sizes = (pages or {}).get("sizes") or []
        body = "".join(f'<img class="pg" src="?page={i}{mark}" width="{round(w)}" height="{round(h)}" alt="{said("עמוד", "Page")} {i}"'
                       f'{"" if i == 1 else " loading=lazy"}>'
                       for i, (w, h) in enumerate(sizes, 1))
        if (pages or {}).get("count", 0) > len(sizes):
            body += said('<p class="more">כאן מוצגת רק תחילת המסמך — <a href="?dl=1" download>המסמך המלא בהורדה</a></p>',
                         '<p class="more">Only the start of the document is shown — <a href="?dl=1" download>download all of it</a></p>')
    else:
        body = f'<img src="?raw=1" alt="{title}">'
    return (f'<!doctype html><html {lang_dir()}><head><meta charset="utf-8"><base href="">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="robots" content="noindex,nofollow">'
            f"<title>{title}</title><style>{_STYLE}</style></head><body>"
            f'<header><h1 dir="auto">{title}</h1>'
            + said(f'<a class="dl" href="?dl=1" download title="הורדת הקובץ «{title}» למכשיר">הורדה</a></header>',
                   f'<a class="dl" href="?dl=1" download title="Download “{title}” to this device">Download</a></header>') +
            f"<main>{body}</main></body></html>")


def unavailable():
    """What a person who opened a link reads when storage does not give the file right now (msg 4033): a page in
    Hebrew with the one thing to do — never the service's JSON, which a phone shows as escaped \\u05d4…"""
    title, head, body = said(("הקובץ לא נטען", "הקובץ לא נטען הפעם", 'האחסון לא ענה בזמן. <a href="">נסו שוב</a>'),
                             ("The file did not load", "The file did not load this time",
                              'The storage did not answer in time. <a href="">Try again</a>'))
    return (f'<!doctype html><html {lang_dir()}><head><meta charset="utf-8"><base href="">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="robots" content="noindex,nofollow">'
            f"<title>{title}</title><style>{_STYLE}</style></head><body>"
            f"<header><h1>{head}</h1></header>"
            f'<main><p class="more">{body}</p></main></body></html>')


def headers():
    """The viewer's own headers. `Vary: Accept`: the same address is this page to a browser and the bytes to a
    service, and no cache may hand one to the other."""
    return {"Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": CSP,
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Cache-Control": "private, max-age=0, must-revalidate", "Vary": "Accept"}
