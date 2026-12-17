#!/usr/bin/env python3
"""test_live_pill.py — a screen's status line, on a phone, is a whole line under its heading (DGO-2693).

The owner's phone (msg 2803): the sites screen's header showed «4» — its status line («4 אתרים · הכל עונה») sat in
the row of buttons, which scrolls in a short narrow frame, and was ellipsised to its first letter. The desk's answer
(msg 2804): under the title, whole, not gone. bina-page.css takes the line out of the row by position (the heading is
its containing block) and gives it the heading's width.

Measured here as a phone draws it: each screen's own page (its stylesheets, its header; its scripts left out, the line
given what it says live) in a 384 × 600 frame — the size the rule is for — in headless Chromium. Two screens: sites
(`span.live`) and computers (`.pg-live`). Each: the whole text fits, the line is below the row of buttons and inside
the heading.

    python3 platform-base/bina-ui/test_live_pill.py      (NOT RUN where there is no chromium)
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
SCREENS = (("sites", r'(<span id="state" class="live">)[^<]*(</span>)', "4 אתרים · הכל עונה"),
           ("computers", r'(<span id="liveText">)[^<]*(</span>)', "חי · עודכן לפני 2 שניות · 3 מחשבים"))
PROBE = """<script>addEventListener('load',()=>{const l=document.querySelector('.pg-actions .live,.pg-actions .pg-live');
const h=document.querySelector('.pg-head').getBoundingClientRect(),a=document.querySelector('.pg-actions').getBoundingClientRect(),
r=l.getBoundingClientRect();parent.postMessage(JSON.stringify({w:innerWidth,fits:l.scrollWidth<=l.clientWidth+1,
text:l.textContent.trim(),below:r.top>=a.bottom-1,inside:r.bottom<=h.bottom+1,width:Math.round(r.width)}),'*');});</script></body>"""
WRAP = """<!doctype html><html><body style="margin:0"><iframe src="{page}" style="width:384px;height:600px;border:0"></iframe>
<pre id="out"></pre><script>addEventListener('message',e=>{{document.getElementById('out').textContent=e.data;}});</script>
</body></html>"""


def main() -> int:
    chromium = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
    if not chromium:
        print("NOT RUN no chromium on this machine — the bina-claude image has one")
        return 2
    fails = 0
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        for app, live, text in SCREENS:
            static = REPO / "apps" / app / "static"
            s = (static / "index.html").read_text(encoding="utf-8")
            s = re.sub(r"<script\b[^>]*>.*?</script>", "", s, flags=re.S)
            s, n = re.subn(live, lambda m: m.group(1) + text + m.group(2), s)
            s = s.replace("<head>", f'<head><base href="{static.as_uri()}/">', 1).replace("</body>", PROBE, 1)
            (tmp / f"{app}.html").write_text(s, encoding="utf-8")
            (tmp / f"{app}.wrap.html").write_text(WRAP.format(page=f"{app}.html"), encoding="utf-8")
            out = subprocess.run([chromium, "--headless", "--no-sandbox", "--disable-gpu", "--allow-file-access-from-files",
                                  "--window-size=500,700", "--virtual-time-budget=4000", "--dump-dom",
                                  (tmp / f"{app}.wrap.html").as_uri()], capture_output=True, text=True, timeout=90).stdout
            m = re.search(r'<pre id="out">([^<]*)', out)
            got = json.loads(m.group(1)) if m and m.group(1) else {}
            ok = n == 1 and got.get("w") == 384 and got.get("fits") and got.get("text") == text and got.get("below") \
                and got.get("inside") and got.get("width", 0) > 300
            print(("PASS  " if ok else "FAIL  ") + f"{app} at 384×600: «{text}» whole, under the buttons, in the heading — {got}")
            fails += not ok
    print(f"{fails} failing")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
