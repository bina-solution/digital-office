"""sites — how long a visitor's browser keeps a file of a site the office serves (msg 3071).

Measured on 2026-12-04 01:32 IL: PageSpeed (mobile) on https://www.digital-office.co.il/ listed «Use efficient cache
lifetimes, est. savings 115 KiB» — every file the sites app served answered `Cache-Control: public, max-age=300`, the
fonts and the versioned stylesheet and script (`?v=…`) included, so a returning visitor fetched them all again. This
drives the real `public.serve` over a site in a scratch directory and checks the policy of `public.cache_control`:

  1. a page keeps five minutes — it changes under its one address;
  2. a file asked for with its version in the address (`?v=`) is kept a year, `immutable` — a font too;
  3. WordPress's `?ver=` is no version of the file (it names the theme or core), and a font without `?v=` may be
     replaced in place: both keep five minutes (the second reader);
  4. any other file keeps five minutes; so does an answer that is not 200, asked for with a version or not;
  5. a page seen through a console mount stays `private, no-cache` (DGO-1591), as before.

On the code as it was (every answer `public, max-age=300`) the cases of 2 FAIL: measured by running this file against
public.py of 75a28b4ce, the commit before the change.

    python3 apps/sites/test_public_cache.py
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SITES_STATE_DIR"] = tempfile.mkdtemp()      # never the app's own state, even inside its image
os.environ["SITES_PUBLIC_DIR"] = tempfile.mkdtemp()
os.environ["SITES_SCHEDULER"] = "0"

import public  # noqa: E402

DOMAIN = "cache.example.co.il"
SITE = {"id": "cachesite", "label": "cache", "kind": "static", "machine": "computer_local-local",
        "public": {"mode": "office", "entries": [{"domain": DOMAIN, "path": "/"}]}}
SHORT, FOREVER = "public, max-age=300", "public, max-age=31536000, immutable"


def seed() -> None:
    root = public.cache_dir(SITE["id"])
    (root / "assets" / "fonts").mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<!doctype html><title>home</title>", encoding="utf-8")
    (root / "404.html").write_text("<!doctype html><title>missing</title>", encoding="utf-8")
    (root / "assets" / "site.css").write_text("body{margin:0}", encoding="utf-8")
    (root / "assets" / "site.js").write_text("void 0", encoding="utf-8")
    (root / "assets" / "shot.webp").write_bytes(b"RIFF\0\0\0\0WEBP")
    (root / "assets" / "fonts" / "heebo.woff2").write_bytes(b"wOF2")


def cache_of(path: str, query: str = "", prefix: str = "", host: str = DOMAIN) -> tuple[int, str]:
    asked = "/" + path + (f"?{query}" if query else "")
    out = public.serve(SITE, path, host=host, count=False, prefix=prefix, scheme="https", asked=asked)
    return out["status"], out["headers"].get("Cache-Control", "")


if __name__ == "__main__":
    seed()
    cases = [
        ("", "", "", 200, SHORT, "the home page"),
        ("index.html", "v=3", "", 200, SHORT, "a page asked with a version is still a page"),
        ("assets/site.css", "v=20261129", "", 200, FOREVER, "a versioned stylesheet"),
        ("assets/site.js", "v=14", "", 200, FOREVER, "a versioned script"),
        ("assets/shot.webp", "v=20261204", "", 200, FOREVER, "a versioned picture"),
        ("assets/fonts/heebo.woff2", "v=20261204", "", 200, FOREVER, "a versioned font"),
        ("assets/site.css", "ver=6.4.2", "", 200, SHORT, "WordPress's ?ver= (the theme's, not the file's)"),
        ("assets/fonts/heebo.woff2", "", "", 200, SHORT, "a font without a version"),
        ("assets/site.css", "", "", 200, SHORT, "a stylesheet without a version"),
        ("assets/shot.webp", "", "", 200, SHORT, "a picture without a version"),
        ("assets/shot.webp", "x=1", "", 200, SHORT, "a query that is not a version"),
        ("assets/shot.webp", "v=", "", 200, SHORT, "an empty version"),
        ("assets/missing.css", "v=1", "", 404, SHORT, "a missing file asked with a version"),
    ]
    failed = 0
    for path, query, prefix, status, want, what in cases:
        got_status, got = cache_of(path, query, prefix)
        ok = got_status == status and got == want
        failed += not ok
        print(("ok   " if ok else "FAIL ") + f"{what}: /{path}{'?' + query if query else ''} → {got_status} {got!r}"
              + ("" if ok else f" (want {status} {want!r})"))
    # 5: a page through the console's mount (`/a/<alias>`, on the console's host) keeps the mount's own answer
    got_status, got = cache_of("", "", "/a/sites", host="console.example.co.il")
    mount_ok = got == "private, no-cache"
    failed += not mount_ok
    print(("ok   " if mount_ok else "FAIL ") + f"a page under a console mount → {got!r}")
    # 4, the rule itself: `serve` answers a missing file with the site's 404.html (a page), so a non-200 answer that is
    # not a page reaches the rule only from `cache_control`'s own callers — held here directly
    direct = [("text/css", "/x.css?v=1", 404), ("image/webp", "/x.webp?v=1", 503), ("font/woff2", "/f.woff2?v=1", 500)]
    for ctype, asked, status in direct:
        got = public.cache_control(ctype, asked, status)
        ok = got == SHORT
        failed += not ok
        print(("ok   " if ok else "FAIL ") + f"cache_control({ctype}, {asked}, {status}) → {got!r}")
    total = len(cases) + 1 + len(direct)
    print(f"{total - failed}/{total} passed")
    sys.exit(1 if failed else 0)
