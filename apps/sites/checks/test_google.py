"""Offline tests for sites.checks.google:  python3 apps/sites/checks/test_google.py

A site that is right has nothing to say; a second name, no icon, a cut mark and a smear are each named; a site with no
renderer says nothing about pixels it did not see.
"""
from __future__ import annotations

import json
import os
import sys
from unittest import mock

# Run as a file, as the gate runs it (G72): from apps/sites, and not from this folder, whose http.py hides Python's own.
sys.path[0] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from checks import CATALOG, SCAN_CHECKS, google, run  # noqa: E402
from checks import http as H  # noqa: E402

BASE = "https://www.example.test/"
GOOD = {"ok": True, "w": 96, "h": 96, "reach": 0.7, "short": 0.5}


def page(name="", og="", lang="he", icon="", crumbs=False):
    ld = {"@graph": [{"@type": "WebSite", "name": name}] * bool(name) + [{"@type": ["BreadcrumbList"]}] * crumbs}
    return (f'<html lang="{lang}"><head><script type="application/ld+json">{json.dumps(ld)}</script>'
            + (f'<meta property="og:site_name" content="{og}">' if og else "")
            + (f'<link rel="icon" href="{icon}">' if icon else "") + "</head></html>")


def scan(pages, files, face=GOOD):
    sm = "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in pages) + "</urlset>"
    texts = {**pages, BASE + "robots.txt": "", BASE + "sitemap.xml": sm}

    def fetch(url, **_):
        return {"ok": True, "status": 200 if url in texts else 404, "text": texts.get(url, ""), "final_url": url}
    with mock.patch.object(H, "fetch", fetch), mock.patch.object(google, "face", lambda *_: face), \
            mock.patch.object(google, "_bytes", lambda u: (files.get(u, b""), "image/png")):
        r = google.run({"hosts": ["www.example.test"]})
    return r, {f["code"] for f in r["findings"]}


ICO = {BASE + "favicon.ico": b"ico"}


def test_right():
    r, codes = scan({BASE: page("שם", "שם"), BASE + "en/": page("שם", "Name", "en", crumbs=True)}, ICO)
    assert (r["state"], codes) == ("ok", set()), r


def test_every_scan_runs_by_its_name():
    for name in SCAN_CHECKS:
        with mock.patch.object(CATALOG[name]["module"], "run", lambda *_, **__: {"state": "ok"}):
            assert run(name, {}) == {"state": "ok"}, name


def test_names():
    assert "name_missing" in scan({BASE: page()}, ICO)[1]
    assert "name_is_domain" in scan({BASE: page("example.test")}, ICO)[1]
    assert "website_missing" in scan({BASE: page(og="שם")}, ICO)[1]
    codes = scan({BASE: page("שם", "שם"), BASE + "en/": page("Name", "Name", "en", crumbs=True)}, ICO)[1]
    assert codes == {"name_split:Name"}, codes
    assert "og_split:he" in scan({BASE: page("שם", "שם"), BASE + "a": page("שם", "אחר")}, ICO)[1]


def test_icons():
    home = {BASE: page("שם", icon="/i.png")}
    assert scan(home, {})[1] == {"icon_missing", "icon_broken:/i.png"}
    assert scan(home, {BASE + "i.png": b"i"})[1] == {"ico_missing"}
    assert scan({BASE: page("שם")}, ICO, {**GOOD, "reach": 1.2})[1] == {"icon_edge:/favicon.ico"}
    assert scan({BASE: page("שם")}, ICO, {**GOOD, "short": 0.2})[1] == {"icon_tiny:/favicon.ico"}
    r, codes = scan({BASE: page("שם")}, ICO, {})
    assert codes == set() and r["summary"]["measured"] is False


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
