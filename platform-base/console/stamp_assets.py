"""stamp_assets.py — at the console image's build, each asset the shell's pages name carries its content's version.

    python3 stamp_assets.py static      # rewrites static/*.html in place; prints what it stamped

Each `src="/x.js"` and `href="/x.css"` (js, css, svg, png, woff, woff2) in a page of static/ that names a file of static/
becomes `/x.js?v=<sha256[:12]>` — the version app.py's spa() and the Go twin (static.go) answer with a year's immutable
cache. The page itself stays no-cache: a deploy is seen at once, and pulls only the files whose content changed. Before
this, each warm load revalidated every asset through the door, 13 round trips (DGO-3095 cell 5.8).

It runs on the image's copy (Dockerfile), never on the checkout: the checkout's pages keep plain paths, which are
revalidated as before. A reference that already carries a query, or names no file of static/, is left as it is.
"""
import hashlib
import os
import re
import sys

REF = re.compile(r'(\b(?:src|href)=")/([A-Za-z0-9._/-]+\.(?:js|css|svg|png|woff2?))(")')


def version(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:12]


def stamp(root):
    stamped = 0
    for name in sorted(os.listdir(root)):
        page = os.path.join(root, name)
        if not (name.endswith(".html") and os.path.isfile(page)):
            continue
        with open(page, encoding="utf-8") as fh:
            html = fh.read()
        n = 0

        def one(m):
            nonlocal n
            f = os.path.join(root, m.group(2))
            if ".." in m.group(2).split("/") or not os.path.isfile(f):
                return m.group(0)
            n += 1
            return f"{m.group(1)}/{m.group(2)}?v={version(f)}{m.group(3)}"
        out = REF.sub(one, html)
        if out != html:
            with open(page, "w", encoding="utf-8") as fh:
                fh.write(out)
        print(f"stamp_assets: {name}: {n} asset(s)")
        stamped += n
    return stamped


if __name__ == "__main__":
    stamp(sys.argv[1] if len(sys.argv) > 1 else "static")
