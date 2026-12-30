#!/usr/bin/env python3
"""selkies-words.py — the desktop's waiting screen speaks the office's language (DGO-4763, msg 4658).

A Hebrew office read «Waiting for stream...» on every Claude Desktop (the crawl of 2026-12-29). Selkies 2.1.0 writes
its status line in one place, `wa()`, and a few sentences straight onto the page («Connecting...», «Play Stream»).
All of them now pass through one function, put at the head of the bundle. The language is the console's
<meta name="bina-lang">, then this browser's last choice (bina-lang.js's), and for a page that is told neither — a
linked office's — the browser's own: an English reader is never answered in Hebrew by a guess. A sentence it does not
know is left as it is.

Run by Dockerfile.desktop after selkies-assist-guard.py, whose pin stops a new base image before this is reached.

    python3 selkies-words.py [/usr/share/selkies]
"""
import json
import pathlib
import re
import sys

HE = {
    "Connecting...": "מתחבר…",
    "Play Stream": "הצגת המסך",
    "Waiting for stream...": "ממתין לתמונה מהמסך…",
    "Initializing WebSocket mode...": "פותח את החיבור…",
    "Connection established. Waiting for server mode...": "מחובר. ממתין לתשובת השרת…",
    "WebSocket connection error.": "שגיאה בחיבור.",
    "Connection Failed: Invalid Token": "החיבור נכשל: ההרשאה לא תקפה.",
    "Session opened elsewhere. Reload this page to take over.": "המסך נפתח במקום אחר. טעינה מחדש של הדף תחזיר אותו לכאן.",
    "WebSocket disconnected. Attempting to reconnect...": "החיבור נותק. מתחבר מחדש…",
    "This browser cannot decode the shared stream (no WebCodecs).":
        "הדפדפן הזה לא יכול להציג את המסך המשותף (אין בו WebCodecs).",
    "Error: A second display is not available on this server.":
        "שגיאה: אי אפשר לפתוח מסך שני בשרת הזה.",
    "A video error occurred. Reloading to re-sync with the stream...":
        "הייתה שגיאה בתמונה. הדף נטען מחדש כדי להסתנכרן…",
    "A critical video error occurred. Resetting to default settings and reloading...":
        "הייתה שגיאה חמורה בתמונה. ההגדרות חוזרות לברירת המחדל והדף נטען מחדש.",
    "Error: This application requires a secure connection (HTTPS). Please check the URL.":
        "שגיאה: צריך חיבור מאובטח (HTTPS). יש לבדוק את כתובת הדף.",
}
HEAD = ("/* office words */var __officeWord=(()=>{const he=" + json.dumps(HE, ensure_ascii=False, separators=(",", ":")) + ";"
        "const lang=()=>{let v='';try{v=document.querySelector('meta[name=\"bina-lang\"]').content}catch(e){}"
        "try{v=v||localStorage.getItem('bina.lang')}catch(e){}"
        "return /^(he|en)$/.test(v||'')?v:/^(he|iw)\\b/i.test(navigator.language||'')?'he':'en'};"
        "return t=>lang()==='he'&&he[t]||t})();\n")
STATUS = "Y.textContent=e&&e.charAt(0).toUpperCase()+e.slice(1)"        # wa(): the status line's one writer
LITERAL = re.compile(r"(\w\.textContent=)(`[A-Z][^`$\n{]{3,}`)")          # …and the sentences written straight onto the page


def words(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    if text.startswith(HEAD):
        return "already"
    unknown = sorted({m[2][1:-1] for m in LITERAL.finditer(text)} - HE.keys())
    if text.count(STATUS) != 1 or unknown:
        raise SystemExit(f"[selkies-words] {path}: another bundle (its status line, or words with no Hebrew: {unknown}): read it again")
    text = text.replace(STATUS, STATUS.replace("=", "=__officeWord(", 1) + ")")
    text = LITERAL.sub(r"\1__officeWord(\2)", text)
    path.write_text(HEAD + text, encoding="utf-8")      # in place: the file keeps its owner and mode
    return "worded"


def main(root: str) -> int:
    copies = sorted(pathlib.Path(root).rglob("selkies-core*.js"))
    if not copies:
        raise SystemExit(f"[selkies-words] no selkies-core under {root}")
    for path in copies:
        print(f"[selkies-words] {words(path)}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/usr/share/selkies"))
