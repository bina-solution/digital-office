"""search_result: the live head is read as Google reads it, and every disagreement with the slots is named.

    python3 apps/digital-assets/tests/test_search_result.py

The pages below are the two sites as measured on 2026-12-13 (DGO-3314): digital-office.co.il's home declared
WebSite.name «הלשכה הדיגיטלית DGO» and og:site_name «הלשכה הדיגיטלית»; bina-solutions.co.il's WebSite had no
name at all — Google showed both by their bare domains.
"""
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import search_result as sr  # noqa: E402

DGO_HOME = """<!doctype html><html lang="he"><head><title>הלשכה הדיגיטלית DGO | מערכת ההפעלה של העידן המודרני</title>
<meta name="description" data-da-content="content.website.startup.seo-meta" content="מרחב קוד פתוח לניהול העסק">
<meta property="og:site_name" content="הלשכה הדיגיטלית"><link rel="canonical" href="https://www.digital-office.co.il/">
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"הלשכה הדיגיטלית",
"logo":"https://www.digital-office.co.il/assets/logo-512-square.png","founder":{"@type":"Person","name":"Owner Owner"},
"sameAs":["https://github.com/bina-solution/digital-office"]},{"@type":"WebSite","name":"הלשכה הדיגיטלית DGO"}]}</script>
</head><body></body></html>"""
BINA_HOME = """<html lang="he"><head><title>בינה סולושנס | חברת אוטומציה</title><meta name="description" content="חברת אוטומציה" />
<meta property="og:site_name" content="Bina Solutions" /><link rel="canonical" href="https://bina-solutions.co.il/" />
<script type="application/ld+json">{"@context":"https://schema.org","@type":["Organization","LocalBusiness"],"name":"Bina Solutions",
"logo":"https://bina-solutions.co.il/l.png","sameAs":["https://twitter.com/Examplebina"]}</script>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"WebSite","url":"https://bina-solutions.co.il/"}</script>
</head></html>"""


class _Resp:
    def __init__(self, text, status=200, url=""):
        self.text, self.status_code, self.url = text, status, url
        self.headers = {"content-type": "text/html; charset=utf-8"}
        self.encoding = "utf-8"


def _fields(**vals):
    out = {}
    for role in sr.ROLES:
        out[role] = {"role": role, "key": f"k.{role}", "known": True, "label": role, "kind": "text",
                     "text": vals.get(role), "file": None, "max": None}
    return out


def test_read_page():
    with mock.patch.object(sr.requests, "get", return_value=_Resp(DGO_HOME, url="https://www.digital-office.co.il/")):
        got = sr.read_page("https://www.digital-office.co.il/")
    assert got["title"].startswith("הלשכה הדיגיטלית DGO |") and got["site_name"] == "הלשכה הדיגיטלית", got
    assert got["website"]["name"] == "הלשכה הדיגיטלית DGO" and got["organization"]["founder"] == "Owner Owner", got
    assert got["description"] == "מרחב קוד פתוח לניהול העסק" and got["canonical"] == "https://www.digital-office.co.il/"
    with mock.patch.object(sr.requests, "get", return_value=_Resp(BINA_HOME, url="https://bina-solutions.co.il/")):
        got = sr.read_page("https://bina-solutions.co.il/")
    assert got["website"] == {"name": None, "alternateName": None} and got["organization"]["name"] == "Bina Solutions", got
    with mock.patch.object(sr.requests, "get", side_effect=sr.requests.ConnectionError("down")):
        assert sr.read_page("https://x.invalid/") == {"url": "https://x.invalid/", "status": 0, "error": "ConnectionError"}
    # a JSON-LD body that is a bare value is skipped (it raised, and the whole answer was a 500); a page served with
    # no charset is read as UTF-8, not requests' ISO-8859-1
    odd = _Resp(BINA_HOME.replace('{"@context":"https://schema.org","@type":"WebSite"', '42 , {"x":1'), url="u")
    odd.headers = {"content-type": "text/html"}
    with mock.patch.object(sr.requests, "get", return_value=odd):
        got = sr.read_page("https://bina-solutions.co.il/")
    assert got["organization"]["name"] == "Bina Solutions" and odd.encoding == "utf-8", (got, odd.encoding)


def _checks(page, url, **vals):
    with mock.patch.object(sr.requests, "get", return_value=_Resp(page, url=url)):
        live = sr.read_page(url)
    return sr.checks(_fields(url=url, **vals), live, [])


def test_the_two_sites_as_measured():
    out = _checks(DGO_HOME, "https://www.digital-office.co.il/", name="הלשכה הדיגיטלית",
                  title="הלשכה הדיגיטלית DGO | מערכת ההפעלה של העידן המודרני", description="מרחב קוד פתוח לניהול העסק",
                  profiles="https://github.com/bina-solution/digital-office")
    bad = [c["what"] for c in out if not c["ok"]]
    assert len(bad) == 1 and "WebSite.name «הלשכה הדיגיטלית DGO»" in bad[0], bad
    out = _checks(BINA_HOME, "https://bina-solutions.co.il/", name="בינה סולושנס", description="אחר",
                  profiles="https://twitter.com/Examplebina\nhttps://www.facebook.com/x")
    bad = " | ".join(c["what"] for c in out if not c["ok"])
    assert "אין WebSite עם שם" in bad and "הכותרת של דף הבית לא במשבצת" in bad, bad
    assert "התיאור באתר שונה מהמשבצת" in bad and "1 מהמשבצת חסרים" in bad, bad


def test_a_site_that_agrees():
    page = DGO_HOME.replace('"name":"הלשכה הדיגיטלית DGO"', '"name":"הלשכה הדיגיטלית"')
    out = _checks(page, "https://www.digital-office.co.il/", name="הלשכה הדיגיטלית",
                  title="הלשכה הדיגיטלית DGO | מערכת ההפעלה של העידן המודרני", description="מרחב קוד פתוח לניהול העסק",
                  profiles="https://github.com/bina-solution/digital-office")
    assert all(c["ok"] for c in out), [c for c in out if not c["ok"]]
    long_title = _checks(page, "https://www.digital-office.co.il/", name="הלשכה הדיגיטלית", title="א" * 61)
    assert any("ארוכה מ-60 תווים (61)" in c["what"] for c in long_title), long_title


def test_short_title():
    assert sr.short_title("הדגמה חיה בדפדפן: 11 יישומים — הלשכה הדיגיטלית") == "הדגמה חיה בדפדפן: 11 יישומים"
    assert sr.short_title("סיפורי לקוח | בינה סולושנס") == "סיפורי לקוח" and sr.short_title("תמחור") == "תמחור"
    assert sr.short_title("הדגמה חיה בדפדפן: 11 יישומים של מערכת ניהול העסק — הלשכה הדיגיטלית") == "הדגמה חיה בדפדפן"


if __name__ == "__main__":
    test_read_page()
    test_the_two_sites_as_measured()
    test_a_site_that_agrees()
    test_short_title()
    print("search_result: 4/4 ok")
