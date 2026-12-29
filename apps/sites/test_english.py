#!/usr/bin/env python3
"""test_english — an English office reads the sites app in English (DGO-3868).

    python3 apps/sites/test_english.py     # exit 0 = it holds (the routes are asked where fastapi is)

Every Hebrew sentence of the sources is known to english.py's table (read off them, so a new one fails here before an
English office shows it), each row comes out whole, a scan of a bad site and the events are English from the store on,
and a page's own title and a site's own name are handed on as they came.
"""
import json
import os
import re
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.TemporaryDirectory()
os.environ.update({"SITES_STATE_DIR": TMP.name, "SITES_DB": os.path.join(TMP.name, "s.db"), "SITES_REGISTRY_DIR": TMP.name,
                   "SITES_RENDER_DIR": TMP.name})
os.environ.pop("OFFICE_LOCALE_FILE", None)
import english  # noqa: E402
import said  # noqa: E402

LEFT = ("english.py", "said.py", "words.py", "cli.py", "site_kit.py")     # site_kit: a pattern that finds Hebrew
FILES = [os.path.join(d, f) for d in (HERE, os.path.join(HERE, "checks")) for f in sorted(os.listdir(d))
         if f.endswith(".py") and not f.startswith("test_") and f not in LEFT]
# their Hebrew has its twin beside it (presence's marks), is a file's or a log's, or is this app's word TO «זהות»
OWN = ("check", "picture_checks", "render_compose", "render_readme", "_served_head", "_put", "save_identity_puts", "selftest")
seen, missing = said.unknown(FILES, english.SAID, own=OWN)
# the letters' widths of presence.py; the comments of store.py's schema; a slot's own label, twinned beside it
missing = [m for m in missing if len(m.split("«", 1)[1]) > 5 and not re.match(r"store.py:\d+ «.*(--|CREATE)", m)
           and "«שם האתר (" not in m and "שמות נוספים של האתר" not in m and "עמוד" + " " + "אחד נוסף" not in m]
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 250:
    fails.append(f"only {seen} sentences found: the sources were not read")


def language(code):
    with open(os.path.join(TMP.name, "locale.json"), "w", encoding="utf-8") as f:
        json.dump({"active": code}, f)


HE = {"error": "לא נמצא אתר כזה", "pages": [{"title": "שם האתר", "path": "/"}], "label": "ביקורים",
      "findings": [{"code": "duplicate_title", "severity": "warn", "title": "כותרת כפולה בכמה עמודים: „שם האתר“", "fix": "תקן או הסר את הקישור."},
                   {"code": "multi_h1", "severity": "info", "title": "2 כותרות h1 ב-/", "detail": "ביקורים · משלוח תוך 3 ימים"}]}
EN = {"error": "There is no such site", "pages": [{"title": "שם האתר", "path": "/"}], "label": "ביקורים",
      "findings": [{"code": "duplicate_title", "severity": "warn", "title": "The same title on several pages: “שם האתר”", "fix": "Fix or remove the link."},
                   {"code": "multi_h1", "severity": "info", "title": "2 h1 headings on /", "detail": "ביקורים · משלוח תוך 3 ימים"}]}
for lang, want in (("he", HE), ("en", EN)):
    language(lang)
    if english.answer(HE) != want:
        fails.append(f"{lang}: {english.answer(HE)}")

try:
    from fastapi.testclient import TestClient
    import app
    import store
    from checks import beauty, http, security, seo
except ImportError as e:
    if (e.name or "").split(".")[0] not in ("fastapi", "requests", "starlette", "httpx", "httpx2", "nacl", "bs4", "redis"):
        raise
    app, asked = None, 0
if app:
    # a site that fails every check it can: scanned while the office was Hebrew, read by both
    language("he")
    PAGE = "<html><head></head><body><h1>x</h1><h1>y</h1><img src=http://cdn.x/a.png><a href=/gone>g</a></body></html>"

    def fetch(url, **k):
        status = 404 if "/gone" in url or "robots" in url or "sitemap" in url else 200
        return {"ok": True, "url": url, "status": status, "ms": 5, "bytes": len(PAGE), "text": PAGE, "chain": [], "error": None,
                "headers": {"server": "nginx/1.2", "x-powered-by": "PHP", "content-type": "text/html"},
                "raw_headers": {"Set-Cookie": ["a=1", "b=2; Secure"]}}

    store.init()
    store.upsert_site({"id": "bad", "label": "ביקורים", "machine": "m", "hosts": ["bad.example"], "kind": "static"})
    cert = {"ok": True, "verified": True, "days_left": 3, "protocol": "TLSv1", "cert": {"issuer_cn": "CA", "not_after": "x"}}
    with mock.patch.object(http, "fetch", fetch), mock.patch.object(http, "tls_info", lambda *a, **k: cert), \
            mock.patch.object(http, "session", side_effect=RuntimeError):
        scans = [security.run({"hosts": ["bad.example"]}), seo.run({"hosts": ["bad.example"]}), seo.run({"hosts": []})]
    scans.append(beauty._unavailable("שירות הרינדור אינו זמין"))
    found = 0
    for s in scans:
        found += len(s["findings"])
        store.record_findings("bad", s["check"], s["findings"])
    store.event("bad", "created", "האתר נוצר (static) במחשב m")
    language("en")
    if "לא נמצא" not in app._err("לא נמצא אתר כזה", 404).body.decode():
        fails.append("a refusal read inside the process (and kept as an event) is not the source's own words")
    client = TestClient(app.app)
    asked = 0
    for lang in ("he", "en"):
        language(lang)
        for path in ("/api/sites/bad/findings", "/api/sites/bad", "/api/overview", "/ops", "/connections", "/api/sites/none"):
            r = client.get(path)
            if "json" not in r.headers.get("content-type", ""):
                continue
            asked += 1
            text = json.dumps(r.json(), ensure_ascii=False).replace("ביקורים", "") if lang == "en" else r.text
            if r.status_code == 404 and "Not Found" in text:
                fails.append(f"{path}: no such route")
            elif bool(said.HEBREW.search(text)) != (lang == "he"):
                fails.append(f"{path} in {lang}: {re.findall('[^,{]*[א-ת][^,}]*', text)[:4] or text[:200]}")
    if found < 20:
        fails.append(f"only {found} findings: the scans did not run")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole, "
      f"{asked} answers {'in both languages' if app else '(no fastapi here: not asked)'}")
