#!/usr/bin/env python3
"""
hebrew-screen.py — what Plane DRAWS in English, drawn in the Hebrew its own catalogue gives it.  RUN at build time.

    RUN python3 /app/patches/hebrew-screen.py        (Dockerfile, after hebrew-strings.py, before bundle-version.py)

WHY. The owner, 2026-11-29 (group msg 2242, a shot of a project's list on his phone): «All work items עדיין באנגלית
תחפש איפה עוד פספסת». Measured the same day on the served bundle, AFTER hebrew-strings' 787 replacements: 249 English
literals still sat in a display position, and more where no position rule can see them — the far side of a ternary
(`children:f?…:`Add parent``), an option list's label beside one that is already Hebrew (`{value:…TARGET_DATE,
label:`Due date`}` next to `label:`תאריך השלמה``), the first words of a sentence built from parts. The reason most of
them were never in hebrew-strings.tsv is written in its own header: the table was derived by DROPPING every literal
whose text is a value of the English catalogue, as «already translated». But a literal does not go through `t()`
because its words are in the catalogue — `Due date`, `Created by`, `Copy link`, `Clear filters` and the `Success!`
over 32 toasts stayed English for exactly that reason.

WHAT IT DOES. It builds a dictionary, English → Hebrew, and appends to the page's first script (the router's manifest,
which the HTML imports before the app) a small observer that rewrites a TEXT NODE — or a `placeholder`, `title`,
`aria-label` or `alt` — whose whole trimmed text is a key. It acts on the screen only: no value the code holds,
compares or sends is touched, which is the line hebrew-strings guards with its position rule. Here the position is
the screen itself, so the shape of the code in front of a string no longer matters. A date Plane formats `MMM dd` or
`MMM dd, yyyy` («Nov 29, 2026», on the home page and a work item's dates) reads «29 בנוב׳ 2026» the same way.

The dictionary has three sources, later ones winning:
  1. every literal of the app chunks whose text is a value of the English catalogue that has a Hebrew one — the
     catalogue's own words, the same a `t()` call would show (read with node from the locale chunks i18n imports);
  2. hebrew-strings.tsv, for the occurrences its position rule left alone;
  3. hebrew-screen.tsv (beside this file), copy written by hand for what neither has — each entry must still be in
     the app chunks, or the build stops: a table that silently stops matching is an office that silently goes back
     to English.
A key starts with a capital or holds a space: a lone lowercase word (`high`, `none`) is an identity as often as copy.

WHAT IT LEAVES ALONE. The editor — descriptions, comments, pages (`.ProseMirror`, anything contenteditable): what a
person wrote is never translated. Inputs keep their values. A work item, a label or a project whose whole name is a
key (a project called «Settings») would read in Hebrew — the price of matching by text, and none of the office's do.

WHAT IT REFUSES. No catalogue found, a dictionary under 500 entries, a stale hand-written entry, a manifest that is
not where the HTML says: each one exits 1. Re-running replaces the observer it appended before, so it is idempotent.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web")
HERE = pathlib.Path(__file__).parent
STRINGS = HERE / "hebrew-strings.tsv"
SCREEN = HERE / "hebrew-screen.tsv"
MARK_START, MARK_END = "\n/* office: hebrew-screen */", "/* office: hebrew-screen end */\n"

LOCALE = re.compile(r'"\.\./locales/([\w\-]+)/([\w\-]+)\.json":\(\)=>\w+\(\(\)=>import\(`\./([\w.\-]+\.js)`\)')
# a literal read from EVERY quote mark, overlapping: a reader that walks the chunk literal by literal loses its place at
# the first regex holding a quote (issue.service's `title:`High`` was never seen that way), and a false «literal» made
# of the code between two quotes is harmless — it is never a value of the catalogue
LITERALS = [re.compile(rf"(?={q}((?:[^{q}\\\n{x}]|\\.){{2,300}}){q})") for q, x in (('"', ""), ("'", ""), ("`", "$"))]
ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|u\{[0-9A-Fa-f]+\}|.)", re.S)
HEBREW = re.compile(r"[\u0590-\u05FF]")
KEY = re.compile(r"^(?=.*[A-Za-z]{2})(?:[A-Z0-9@+(🚧]|.*\s)")

# node flattens one en and one he catalogue chunk per namespace into {"ns.key": text}
FLATTEN = r"""
const [lang, ...files] = process.argv.slice(1), out = {};
const flat = (o, p) => { for (const [k, v] of Object.entries(o)) {
  if (v && typeof v === "object") flat(v, p + k + "."); else if (typeof v === "string") out[p + k] = v; } };
for (const f of files) { const [ns, path] = f.split("=", 2); const m = await import("file://" + path);
  flat(m.default ?? Object.fromEntries(Object.entries(m)), ns + "."); }
process.stdout.write(JSON.stringify(out));
"""

# the observer, appended to the manifest script; __DICT__ is the dictionary. It watches the DOCUMENT, not its <html>:
# Plane's hydration fails on every load (React #418, then #423) and React renders the root again from scratch — a NEW
# <html> — so an observer on the first one went deaf whenever the manifest ran before that (measured 2026-11-29 in the
# owner's kind of browser: «Cycles», «Layout» left English, a probe «Due date» appended after load stayed English)
SCREEN_JS = r"""(()=>{const D=new Map(Object.entries(__DICT__)),A=["placeholder","title","aria-label","alt"],
S='.ProseMirror,[contenteditable="true"],script,style,code,pre,textarea',L=/[A-Za-z]/,
M={Jan:"ינו׳",Feb:"פבר׳",Mar:"מרץ",Apr:"אפר׳",May:"מאי",Jun:"יוני",Jul:"יולי",Aug:"אוג׳",Sep:"ספט׳",Oct:"אוק׳",Nov:"נוב׳",
Dec:"דצמ׳"},R=/^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2})(?:, (\d{4}))?$/;
const tr=s=>{if(!s||!L.test(s))return null;const t=s.trim();let h=D.get(t);if(h===undefined){const m=R.exec(t);if(!m)return null;
h=+m[2]+" ב"+M[m[1]]+(m[3]?" "+m[3]:"")}return s.replace(t,h)};
const txt=n=>{const p=n.parentElement;if(!p||p.closest(S))return;const v=tr(n.nodeValue);if(v!==null)n.nodeValue=v};
const att=e=>{if(e.closest(S))return;for(const a of A){const v=e.getAttribute(a),h=v&&tr(v);if(h)e.setAttribute(a,h)}};
const walk=r=>{if(r.nodeType===3)return txt(r);if(r.nodeType!==1||r.closest(S))return;att(r);
const w=document.createTreeWalker(r,5,{acceptNode:n=>n.nodeType===1&&n.matches(S)?2:1});let n;
while(n=w.nextNode())n.nodeType===3?txt(n):att(n)};
new MutationObserver(ms=>{for(const m of ms)m.type==="childList"?m.addedNodes.forEach(walk):m.type==="characterData"?
txt(m.target):att(m.target)}).observe(document,{subtree:!0,childList:!0,characterData:!0,
attributes:!0,attributeFilter:A});document.body&&walk(document.body)})();
"""


def unescape(s: str) -> str:
    def one(m: re.Match) -> str:
        e = m.group(1)
        if e[0] == "x" and len(e) == 3:
            return chr(int(e[1:], 16))
        if e[0] == "u" and len(e) > 1:
            return chr(int(e.strip("u{}"), 16))
        return {"n": "\n", "t": "\t", "r": "\r"}.get(e, e)
    return ESCAPE.sub(one, s)


def load_tsv(path: pathlib.Path) -> dict[str, tuple[str, str]]:
    """English → (Hebrew, the code that builds the English at run time, or "" when it is a literal)."""
    out: dict[str, tuple[str, str]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            english, hebrew, built_by = (line.split("\t") + ["", ""])[:3]
            if english.strip() and hebrew.strip():
                out[english.strip()] = (hebrew.strip(), built_by.strip())
    return out


def catalogue(assets: pathlib.Path, chunks: list[pathlib.Path]) -> dict[str, str]:
    """English catalogue value → its Hebrew, by key; the first Hebrew seen for a value wins."""
    found: dict[str, dict[str, str]] = {"en": {}, "he": {}}
    for path in chunks:
        text = path.read_text(encoding="utf-8", errors="replace")
        if '"../locales/' in text:
            for lang, ns, file in LOCALE.findall(text):
                if lang in found:
                    found[lang][ns] = str(assets / file)
    flat = {}
    for lang, files in found.items():
        if not files:
            return {}
        run = subprocess.run(["node", "--input-type=module", "-e", FLATTEN, lang,
                              *[f"{ns}={path}" for ns, path in sorted(files.items())]],
                             capture_output=True, text=True, check=True)
        flat[lang] = json.loads(run.stdout)
    out: dict[str, str] = {}
    for key, english in flat["en"].items():
        hebrew = flat["he"].get(key, "")
        if HEBREW.search(hebrew) and english.strip() and english.strip() not in out:
            out[english.strip()] = hebrew.strip()
    return out


def worth_looking_up(raw: str) -> bool:
    """A literal worth looking up: Latin letters, no Hebrew yet, no code."""
    return bool(re.search(r"[A-Za-z]{2}", raw)) and not HEBREW.search(raw) and not re.search(r"[{};<>=]", raw)


def main() -> int:
    assets = next((p for p in sorted(WEB.glob("assets*")) if p.is_dir()), None)
    index = WEB / "index.html"
    if assets is None or not index.is_file():
        print(f"hebrew-screen: no assets directory or index.html under {WEB} — the layout is not what this expects")
        return 1
    manifest_ref = re.search(r'import "/[\w\-]+/(manifest-[\w\-]+\.js)"', index.read_text(encoding="utf-8"))
    manifest = assets / manifest_ref.group(1) if manifest_ref else None
    if manifest is None or not manifest.is_file():
        print("hebrew-screen: index.html imports no manifest script that exists — refusing to guess where to append")
        return 1

    chunks = sorted(assets.glob("*.js"))
    en2he = catalogue(assets, chunks)
    if not en2he:
        print("hebrew-screen: no English and Hebrew catalogue in this bundle — upstream's English build, nothing to do")
        return 0
    locale_files = set()
    for path in chunks:
        text = path.read_text(encoding="utf-8", errors="replace")
        if '"../locales/' in text:
            locale_files.update(f for _, _, f in LOCALE.findall(text))

    literals: set[str] = set()
    app = []
    for path in chunks:
        if path.name in locale_files or path == manifest:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        app.append(text)
        for literal in LITERALS:
            literals.update(unescape(raw).strip() for raw in literal.findall(text) if worth_looking_up(raw))
    corpus = "\n".join(app)

    words = {k: en2he[k] for k in literals if k in en2he and KEY.match(k)}
    from_catalogue = len(words)
    words.update({k: he for k, (he, _) in load_tsv(STRINGS).items() if KEY.match(k)})
    hand = load_tsv(SCREEN)
    stale = [k for k, (_, built_by) in hand.items() if (built_by not in corpus if built_by else k not in literals)]
    if stale:
        print(f"hebrew-screen: {len(stale)} entries of {SCREEN.name} are in no literal of this bundle — a newer "
              f"frontend than the table was written for; refusing:")
        for k in stale[:20]:
            print(f"    · {k}")
        return 1
    words.update({k: he for k, (he, _) in hand.items()})
    if len(words) < 500:
        print(f"hebrew-screen: {len(words)} words — that is not the dictionary, refusing")
        return 1

    script = SCREEN_JS.replace("__DICT__", json.dumps(words, ensure_ascii=False, sort_keys=True))
    text = manifest.read_text(encoding="utf-8")
    if MARK_START in text:
        text = text[:text.index(MARK_START)] + text[text.index(MARK_END) + len(MARK_END):]
    manifest.write_text(text + MARK_START + "\n" + script + MARK_END, encoding="utf-8")
    print(f"hebrew-screen: {len(words)} words ({from_catalogue} from the catalogue, {len(hand)} by hand) drawn in "
          f"Hebrew on the screen, appended to {assets.name}/{manifest.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
