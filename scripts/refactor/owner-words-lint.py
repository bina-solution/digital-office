#!/usr/bin/env python3
"""owner-words-lint — gate G130: a screen says the owner's word, not the one he overruled.

    python3 scripts/refactor/owner-words-lint.py              # exit 1 on a finding (strict: it started at 0)
    python3 scripts/refactor/owner-words-lint.py --list       # every line
    python3 scripts/refactor/owner-words-lint.py --self-test

His rulings on words, each said as a ruling, never as taste:
  «יישום», not «אפליקציה» — the owner, msg 2827: «תשנה כל מקום שכתוב אפלקצייה ליישום». 5b2063ab1 changed it across
  the product (12-03); on 2026-12-10 (DGO-3095 cell 8.6) two screens still said it (meet's «לא נמצאה אפליקציה במכשיר
  הזה», my-docs' «…או לכל אפליקציה»), and no gate had ever looked.

It reads every tracked screen file of the office: apps/*/static, apps/*/web (under core/ too, DGO-4049) and platform-base/*/static (html, js, mjs,
css, json), with comments and tests left out (a comment that QUOTES his words is not the screen speaking), and says how
many files it read; reading none fails. A new ruling is one more line in RULINGS.

NOT the public website (digital-office/website): it said the word in 22 lines on 2026-12-10 (the pixel demo 11, seven
articles, where it mostly names OTHER companies' products), and its text is published, his to decide (DGO-3199).

The store's face (DGO-4103): every app.json's shown words — the "en"/"he" of a title or summary, and an untranslated
title/summary/description — are what the store, the console and the connections screen print. Two rulings hold there:
  a DGO is «לשכה», never «משרד» — DGO-3947 (12-22), filed as a bug when Claude wrote «המשרד של ווילי»;
  in English it is "DGO", never "office" alone — the owner, msg 4691 (12-13): «Never say office if you want to use one
  word use dgo».
On 2026-12-23 (the run's cell 1.8) five app.json still said «משרד» (3f5709a7a), and on 12-24 this gate's first run
found 68 English lines in 48 app.json saying "office" alone (and three «אפליקציות»): DGO-3947 had swept static/, web/
and the console, and no gate read app.json. Names keep the word: the product's full name («digital office», msg 4691),
another product's (LibreOffice, Microsoft Office …), a ministry («משרד האוצר», the names in MINISTRIES), and a
client's business whose name it is (EXW's llc-office). The shown keys are the ones a screen prints (SHOWN: the store's
title/summary/desc, the connections screen's about/purpose, each in en/he); a connection row's long "now"/"why" and
its "wizard" are not printed by any screen (2026-12-24) and are not read. Every string is read after its JSON escapes
are undone, and both languages' rulings are applied to every string, whatever its letters (an English line that
quotes «קבצים» is still English).

The screens' English (DGO-4208, 12-24): msg 4691 holds on the screens too, and there DGO-3947 had swept only Hebrew.
A screen's English is read two ways. In the code with its comments blanked: the English side of every
L("he", "en") / say(…) / t(…) pair and every label's `en:` / `label_en:`, one word included. And every string a screen
file holds: js_literals tokenises the JS (quotes and templates with their escapes, ${…} read as code, regex literals
and comments skipped), and an HTML page gives its scripts' strings, and — read over the whole page, so a text that
runs over lines is read whole — its text between tags and the attributes a person reads (TEXT_ATTR: title, alt,
placeholder, aria-label, label, content, data-en, data-lang-en, data-tooltip …). A script's string counts when it is a
phrase in English (a space, more Latin letters than Hebrew); a page's text counts as one word too, where it is never
an id (a button's `value` only as a phrase: an <option>'s is an id). In it, ${…}, escapes and the markup's own
attributes (class, id, href …, escaped quotes and all) are blanked first, so a field (${o.office}), a path
(/api/office-key, office-routes), a selector (#office) or a class="offices" is never the word. A string read both
ways is said once. Left out: CSS, vendor/ copies, the two clients' own screens (CLIENT_SCREENS), whose words are
theirs, and a word padded for joining (n + " offices"), which a class list shares. On HEAD's tree before the fix it
found 336 lines in 21 screen files (the pair rule alone 248 on the working tree): dgo-extend 158, computers 57, the
store 38, sites 24, azaria 18, drive 15 and six more; 0 after. A second reader's pass found the pair rule reading comments and the
clients' screens, a string said twice, escaped markup and selectors misread, and «i++ /» desyncing the tokenizer;
each is fixed, and each of 21 mutants (the reader's ten self-test gaps among them) fails the self-test.
"""
from __future__ import annotations

import bisect
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# it prints the screens' Hebrew lines: UTF-8 out on every OS (G10 — a Windows console is not)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
#: (the overruled word as a pattern, the word he chose, where he said it)
RULINGS = [(re.compile(r"אפליקצי(?:ה|ות|ית|יות)"), "יישום / יישומים", "msg 2827 (5b2063ab1)")]
EXTS = (".html", ".js", ".mjs", ".css", ".json")
COMMENT = re.compile(r"^\s*(//|/?\*|<!--|#)")
SCREENS = re.compile(r"^(apps/[^/]+/(core/)?(static|web)/|platform-base/[^/]+/static/)")

#: the store's face (DGO-4103): an app's declaration, and the "key": "string" pairs of it that are shown
STORE = re.compile(r"^(apps|platform-base)/[^/]+/app\.json$")
SHOWN = re.compile(r'"((?:title|summary|description|about|purpose)(?:_he|_en)?|desc|en|he)"\s*:\s*"((?:[^"\\]|\\.)*)"')
#: a client's own business whose name is the word (EXW's LLC office forms Texas LLCs) — not the DGO speaking
CLIENT_BUSINESS = {"apps/llc-office/app.json"}
#: names that keep the English word: the product's full name (msg 4691) and other products' and places'
NAMES = re.compile(r"digital office|libreoffice|onlyoffice|openoffice|(?:microsoft|ms) office|office 365|post office",
                   re.I)
OFFICE_EN = re.compile(r"(?<![-\w])office(?:s|'s)?(?![-\w])", re.I)
#: «משרד» in any form: its prefixes (ו ה ב ל מ ש כ) and its endings (משרדים, משרדנו, משרדם …)
OFFICE_HE = re.compile(r"(?<![\u05d0-\u05ea])[ובלמשכה]{0,3}משרד[\u05d0-\u05ea]*")
#: what keeps «משרד»: a government ministry by its name (the bare construct form, a space or a hyphen, then the name),
#: and «ציוד משרדי» (office supplies). «המשרד הזה», «למשרד החדש» and «משרד הלקוח» are a DGO's office: not here.
MINISTRIES = re.compile(r"(?<![\u05d0-\u05ea])[ובלמשכ]{0,2}משרד[\s\u05be-]+(?:ה|ל)?(?:אוצר|פנים|חוץ|בריאות|חינוך|ביטחון"
                        r"|משפטים|תחבורה|כלכלה|עבודה|רווחה|תקשורת|תיירות|חקלאות|אנרגיה|הגנת הסביבה|ראש הממשלה|שיכון"
                        r"|בינוי|מדע|תרבות|ספורט|דתות|עלייה|קליטה|מודיעין|נגב|גליל|ביטחון פנים|ירושלים|שוויון חברתי)"
                        r"|ציוד משרדי")


def store_words(value: str):
    """→ [(the overruled word, his word, where)] that one shown string says (escapes already undone)."""
    out = []
    for pat, his, where in RULINGS:   # the screens' rulings hold on the store's face too
        m = pat.search(value)
        if m:
            out.append((m.group(0), his, where))
    kept = MINISTRIES.sub(lambda m: " " * len(m.group(0)), value)
    for m in OFFICE_HE.finditer(kept):
        out.append((m.group(0), "לשכה", "DGO-3947"))
    m = OFFICE_EN.search(NAMES.sub(" ", value))
    if m:
        out.append((m.group(0), "DGO", "msg 4691"))
    return out


#: a screen's word pair, `L(he, en)` / `say(he, en)` / `t(he, en)`, both literals on one line: group 2 is the English
PAIR = re.compile(r"""(?<![\w$.])(?:L|say|t)\(\s*(`[^`]*`|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\s*,\s*"""
                  r"""(`[^`]*`|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")
#: …and a label's English by its key, `{he: "לשכה", en: "Office"}` / `label_en: …` (one word is a label there too)
EN_KEY = re.compile(r"""(?<![\w$.])["']?(?:en|label_en|title_en|name_en)["']?\s*:\s*"""
                    r"""(`[^`]*`|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")


#: "office" as a word on a screen — not part of a path, a field, a placeholder or a selector: `/office/enter`,
#: `office.${name}` (the code's ${…} reads as \x00), `<office>`, `o.office`, `office-routes`, `#office`, `[tab=office]`
OFFICE_SCREEN = re.compile(r"(?<![-\w./<$@#=\[])office(?:s|'s)?(?![-\w/>]|\.[\w\x00])", re.I)
#: screens that are a client's own business, where "the office" is the client's office: not the DGO's word to keep
CLIENT_SCREENS = ("apps/examplech-services/", "apps/llc-office/")
LATIN, HEBREW = re.compile(r"[A-Za-z]"), re.compile(r"[\u05d0-\u05ea]")
#: an attribute in markup, and the ones whose value is words a person reads (the rest — class, id, href, data-* —
#: are names: `<div class="offices">` says nothing to anyone). A button's `value` is read too, but only as a phrase:
#: an <option>'s one-word value is an id.
ATTR = re.compile(r"""(?<![\w-])([A-Za-z][\w:-]*)\s*=\s*(?:"[^"]*"|'[^']*')""")
TEXT_ATTR = re.compile(r"title|alt|placeholder|aria-label|aria-description|data-(?:lang-)?en|data-title|data-tooltip"
                       r"|data-label|label|content", re.I)
VALUE_ATTR = re.compile(r"value", re.I)
#: a «/» after one of these words opens a regex, not a division (`return /`[^`]+`/.test(s)`)
AFTER_WORD = re.compile(r"(?<![\w$.])(?:return|typeof|case|do|else|in|of|new|delete|void|throw|instanceof|yield|await)"
                        r"\s*$")


def english_office(literal: str, quoted: bool = True) -> str:
    """An English literal → the overruled word it says, or "". A template's ${…} is code, not words
    (`${o.office}` names a field), and an escape is not a letter («\\noffice» is "office" after a new line)."""
    s = re.sub(r"\$\{[^}]*\}", "\x00", literal[1:-1] if quoted else literal)
    s = s.replace('\\"', '"').replace("\\'", "'")   # markup's quotes, escaped: `class=\"card office\"` is still a name
    s = ATTR.sub(lambda m: m.group(0) if TEXT_ATTR.fullmatch(m.group(1)) else " ", s)   # markup: its words, not its ids
    s = re.sub(r"\\.", " ", s)
    m = OFFICE_SCREEN.search(NAMES.sub(" ", s))
    return m.group(0) if m else ""


def js_literals(text: str, line0: int = 1, comments: list | None = None) -> list:
    """Every string literal of a script → [(line, its text)]. Comments and regex literals are skipped, so a quote in
    `// the office's key` opens nothing; a template's ${…} is code: it reads as \\x00, and its own literals are read.
    `comments`, when given, gets every comment's (start, end) offsets."""
    out, n = [], len(text)

    def code(i, line, inside):                     # until the «}» that closes a template's ${…}, or the end
        depth, prev = 0, ""
        while i < n:
            c, two = text[i], text[i:i + 2]
            if c == "\n":
                line, i = line + 1, i + 1
            elif c in " \t\r":
                i += 1
            elif two == "//":
                j = text.find("\n", i)
                end = n if j < 0 else j
                if comments is not None:
                    comments.append((i, end))
                i = end
            elif two == "/*":
                j = text.find("*/", i + 2)
                end = n if j < 0 else j + 2
                if comments is not None:
                    comments.append((i, end))
                line, i = line + text.count("\n", i, end), end
            elif two in ("++", "--"):                  # `i++ / 2` divides: the «/» after it opens no regex
                i, prev = i + 2, "a"
            elif c in "\"'":
                j, buf = i + 1, []
                while j < n and text[j] not in (c, "\n"):
                    step = 2 if text[j] == "\\" else 1
                    buf.append(text[j:j + step])
                    j += step
                out.append((line, "".join(buf)))
                i, prev = j + 1, "a"
            elif c == "`":
                i, line = template(i + 1, line)
                prev = "a"
            elif c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^"
                               or (prev == "a" and AFTER_WORD.search(text, max(0, i - 12), i))):   # a regex literal
                j, klass = i + 1, False
                while j < n and text[j] != "\n":
                    if text[j] == "\\":
                        j += 2
                        continue
                    if text[j] == "[":
                        klass = True
                    elif text[j] == "]":
                        klass = False
                    elif text[j] == "/" and not klass:
                        break
                    j += 1
                i, prev = j + 1, "a"
            else:
                if c == "{":
                    depth += 1
                elif c == "}":
                    if depth == 0 and inside:
                        return i + 1, line
                    depth -= 1
                prev = "a" if (c.isalnum() or c in "_$") else c
                i += 1
        return i, line

    def template(i, line):                         # after the opening backtick → after the closing one
        start, buf = line, []
        while i < n and text[i] != "`":
            if text[i] == "\\":
                buf.append(text[i:i + 2])
                i += 2
            elif text[i:i + 2] == "${":
                buf.append("\x00")
                i, line = code(i + 2, line, True)
            else:
                line += text[i] == "\n"
                buf.append(text[i])
                i += 1
        out.append((start, "".join(buf)))
        return i + 1, line

    code(0, line0, False)
    return out


def _blank(s: str, spans) -> str:
    """`s` with every (start, end) span turned to spaces, its new lines kept (line numbers stay the file's)."""
    out, last = [], 0
    for a, b in spans:
        out += [s[last:a], re.sub(r"[^\n]", " ", s[a:b])]
        last = b
    return "".join(out + [s[last:]])


def screen_parts(rel: str, text: str):
    """A screen file → (its strings [(line, text, kind)], its code with the comments blanked).

    A script gives its literals (kind "code": only a phrase counts there, one word is as likely an id). A page gives
    its scripts' literals, and its text between tags and its text attributes (kind "page": one word counts too, it is
    never an id), read over the whole page so a text or a value that runs over lines is read whole; a button's
    `value` is a phrase. Its styles and comments are not read. The code — a script, or a page's scripts — is where
    the pairs are read, with its comments blanked: `go(); // was L("…", "the office")` is not the screen speaking."""
    if not rel.endswith(".html"):
        spans = []
        out = [(i, s, "code") for i, s in js_literals(text, 1, spans)]
        return out, _blank(text, spans)
    out, code = [], list(re.sub(r"[^\n]", " ", text))
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", text, re.S | re.I):
        spans = []
        out += [(i, s, "code") for i, s in js_literals(m.group(1), text.count("\n", 0, m.start(1)) + 1, spans)]
        code[m.start(1):m.end(1)] = _blank(m.group(1), spans)
    rest = re.sub(r"<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>|<!--.*?-->",
                  lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S | re.I)
    starts = [0] + [k + 1 for k, c in enumerate(rest) if c == "\n"]

    def line_at(pos):
        return bisect.bisect_right(starts, pos)
    for m in re.finditer(r"""(?<![\w-])([A-Za-z][\w:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""", rest):
        kind = "page" if TEXT_ATTR.fullmatch(m.group(1)) else "code" if VALUE_ATTR.fullmatch(m.group(1)) else ""
        if kind:
            g = 2 if m.group(2) is not None else 3
            out.append((line_at(m.start(g)), m.group(g), kind))
    for m in re.finditer(r">([^<>]+)<", rest):
        t = m.group(1)
        out.append((line_at(m.start(1) + len(t) - len(t.lstrip())), t, "page"))
    return out, "".join(code)


def english_phrase(s: str) -> bool:
    """Words in English: a space between them, and more Latin letters than Hebrew ones (an English line may quote
    «קבצים»). One word alone is not read in code: on its own it is as likely an id as a label (a pair reads its
    labels). A word padded for joining (`n + " offices"`) is not read either: a class list is joined the same way."""
    return " " in s.strip() and english_word(s)


def english_word(s: str) -> bool:
    """More Latin letters than Hebrew ones — what a page's own text needs, where one word is a label too."""
    return len(LATIN.findall(s)) > len(HEBREW.findall(s))


def unescape(raw: str) -> str:
    """A JSON string's raw text → its value: «\\noffice» must read "office" after a new line, not "noffice"."""
    try:
        return json.loads(f'"{raw}"')
    except ValueError:
        return raw


def is_test(rel: str) -> bool:
    name = Path(rel).name
    return (name.startswith("test_") or ".test." in name or ".spec." in name
            or "/test/" in f"/{rel}" or "/tests/" in f"/{rel}")


def tracked(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "apps", "platform-base"],
                             capture_output=True, text=True, timeout=60).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        out = []
    if not any(out):   # not a git tree (the self-test's): every file under the folders
        out = [str(p.relative_to(root)) for base in ("apps", "platform-base")
               for p in (root / base).rglob("*") if p.is_file()]
    return [f for f in out if f]


def scan_store(root: Path, listed: list[str]):
    """The store's face → (app.json files read, findings in scan()'s shape)."""
    read, findings = 0, []
    for rel in listed:
        if not STORE.match(rel) or rel in CLIENT_BUSINESS:
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        read += 1
        for i, line in enumerate(text.split("\n"), 1):
            for m in SHOWN.finditer(line):
                for word, his, where in store_words(unescape(m.group(2))):
                    findings.append((rel, i, word, his, where, f'"{m.group(1)}": {m.group(2)[:100]}'))
    return read, findings


def scan(root: Path, listed: list[str]):
    """→ (files read, findings [(path, line no, the word, his word, where, text)])."""
    read, findings = 0, []
    for rel in listed:
        if not SCREENS.match(rel) or not rel.endswith(EXTS) or is_test(rel):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        read += 1
        for i, line in enumerate(text.split("\n"), 1):
            if COMMENT.match(line):
                continue
            for pat, his, where in RULINGS:
                m = pat.search(line)
                if m:
                    findings.append((rel, i, m.group(0), his, where, line.strip()[:110]))
        # The screens' English (DGO-4208). Not a vendored library, a style sheet, or a client's own business.
        if rel.endswith(".css") or "/vendor/" in rel or rel.startswith(CLIENT_SCREENS):
            continue
        strings, code = screen_parts(rel, text)
        said = set()                                          # (line, word): a string read both ways is said once
        for i, line in enumerate(code.split("\n"), 1):        # a pair's English, a label's `en:`, one word included
            for m in [*PAIR.finditer(line), *EN_KEY.finditer(line)]:
                lit = m.group(m.lastindex)
                w = english_office(lit)
                if w and (i, w) not in said:
                    said.add((i, w))
                    findings.append((rel, i, w, "DGO", "msg 4691", lit[:110]))
        for i, s, kind in strings:     # every other English string: a pair over lines or joined, a page's own text
            if english_phrase(s) or (kind == "page" and english_word(s)):
                w = english_office(s, quoted=False)
                if w and (i, w) not in said:
                    said.add((i, w))
                    findings.append((rel, i, w, "DGO", "msg 4691", " ".join(s.split()).replace("\x00", "${…}")[:110]))
    return read, findings


def report(root: Path, listing: bool) -> int:
    out = tracked(root)
    # the listed files themselves are tested for emptiness, under the name the glob in tracked() is bound to:
    # unread-error-lint's rule C follows a glob only to that name (G66; `listed` here failed it, DGO-3095 cell 9.3)
    if not out:
        print("owner-words-lint: no file listed — a gate that reads nothing proves nothing")
        return 1
    n, findings = scan(root, out)
    ns, store = scan_store(root, out)
    findings += store
    for f, i, word, his, where, t in findings:
        print(f"FAIL G130 {f}:{i}  «{word}» → «{his}» ({where})" + (f"   {t}" if listing else ""))
    print(f"owner-words-lint — G130: {n} screen files and {ns} app.json read; "
          f"{len(findings)} line(s) say a word he overruled")
    if n == 0 or ns == 0:
        print("owner-words-lint: no " + ("screen file" if n == 0 else "app.json") +
              " read — a gate that reads nothing proves nothing")
        return 1
    return 1 if findings else 0


def self_test() -> int:
    bad = []
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)

        def put(rel, body):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        put("apps/meet/web/plugin.head.html", "<p>לא נמצאה אפליקציה במכשיר</p>\n<!-- a comment: אפליקציה -->\n")
        put("apps/docs/static/app.js", "const t = 'לכל יישום';\n// the owner said «כל האפליקציות»\n")
        put("platform-base/console/static/app.js", "x = 'רשימת האפליקציות';\n")
        put("apps/docs/static/test_app.js", "assert('אפליקציה')\n")
        put("apps/docs/server.py", "MSG = 'אפליקציה'\n")          # not a screen folder: not this gate's
        put("apps/docs/app.json", '{"summary": {"he": "מסמכים", "en": "Documents"}}\n')   # a clean store: only screens fail
        n, findings = scan(root, tracked(root))
        got = sorted(f"{f}:{i}" for f, i, *_ in findings)
        if got != ["apps/meet/web/plugin.head.html:1", "platform-base/console/static/app.js:1"]:
            bad.append(f"findings {got} (want meet's text and the console's; not a comment, a test, a non-screen file)")
        if scan_store(root, tracked(root)) != (1, []):
            bad.append("the clean app.json must be read and say nothing")
        if report(root, False) != 1:
            bad.append("a screen finding must fail (strict), with the store clean")
    with tempfile.TemporaryDirectory() as d:
        if report(Path(d), False) != 1:
            bad.append("a tree with no screen file must fail: reading nothing proves nothing")
    with tempfile.TemporaryDirectory() as d:   # app.json, and no screen file: still nothing read on the screens' side
        root = Path(d)
        (root / "apps/docs").mkdir(parents=True)
        (root / "apps/docs/app.json").write_text('{"summary": {"en": "Documents"}}\n', encoding="utf-8")
        if report(root, False) != 1:
            bad.append("a tree with app.json and no screen file must fail: the screens' side read nothing")
    with tempfile.TemporaryDirectory() as d:   # the store's face (DGO-4103)
        root = Path(d)

        def put(rel, body):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        put("apps/docs/static/app.js", "const t = 'לכל יישום';\n")
        put("apps/demo/app.json", "\n".join([
            '{"title": {"he": "הכלי", "en": "The office\'s tool"},',             # 1: English "office" alone
            ' "summary": {"he": "המשרד של ווילי", "en": "Willy\'s DGO"},',        # 2: «המשרד»
            ' "ops": [{"summary": {"he": "דיווח למשרד האוצר", "en": "LibreOffice inside the DGO"}}],',  # 3: a ministry, a product
            ' "parts": [{"summary": "EXW\'s digital office, and every Office 365 file"}],',  # 4: the full name, a product
            ' "routes": [{"title": "the office-routes app"}],',                   # 5: an identifier
            ' "now": "the office signs in", "description": "for this office",',   # 6: "now" is not shown; description is
            ' "store": {"desc": "חיבור אפליקציות ללשכה"},',                        # 7: the screens' ruling, on the store's face
            ' "c": [{"about_en": "kept in the office vault", "purpose_he": "במשרד הזה"},',  # 8: about/purpose; «במשרד הזה»
            '  {"en": "lands in «קבצים» — and opens nothing else in the office"},',  # 9: English that quotes Hebrew
            '  {"he": "דיווח למשרד הבריאות ולמשרד-הפנים, וציוד משרדי"},',            # 10: ministries (space, hyphen), supplies
            '  {"he": "למשרדים הקטנים, משרדם, ומשרד הלקוח"},',                       # 11: plural, possessive, a client's office
            '  {"en": "Line one.\\noffice files", "wizard": "the office key"},',    # 12: after an escape; "wizard" is not shown
            '  {"en": "MS Office and the post office"}]}',                         # 13: a product, a place
        ]))
        put("platform-base/sec/app.json", '{"summary": {"he": "מי מגיע ללשכה", "en": "Who reaches the offices"}}\n')
        put("apps/llc-office/app.json", '{"title": {"en": "EXW LLC Office", "he": "משרד ה-LLC"}}\n')
        ns, findings = scan_store(root, tracked(root))
        got = sorted(f"{f}:{i}:{w}" for f, i, w, *_ in findings)
        want = sorted(["apps/demo/app.json:1:office's", "apps/demo/app.json:2:המשרד", "apps/demo/app.json:6:office",
                       "apps/demo/app.json:7:אפליקציות", "apps/demo/app.json:8:office", "apps/demo/app.json:8:במשרד",
                       "apps/demo/app.json:9:office", "apps/demo/app.json:11:למשרדים", "apps/demo/app.json:11:משרדם",
                       "apps/demo/app.json:11:ומשרד", "apps/demo/app.json:12:office",
                       "platform-base/sec/app.json:1:offices"])
        if got != want:
            bad.append(f"store findings {got}, want {want} (not a ministry, supplies, a product, a place, the full name, "
                       "an identifier, a \"now\"/\"wizard\", or the client's llc-office)")
        if ns != 2:
            bad.append(f"store files read {ns}, want 2 (llc-office is a client's business, not read)")
        if report(root, False) != 1:
            bad.append("a store finding must fail (strict)")
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "apps/docs/static").mkdir(parents=True)
        (root / "apps/docs/static/app.js").write_text("const t = 'יישום';\n", encoding="utf-8")
        if report(root, False) != 1:
            bad.append("a tree with screens and no app.json must fail: the store's face read nothing")
    with tempfile.TemporaryDirectory() as d:   # the English side of the screens' pairs (DGO-4208)
        root = Path(d)

        def put(rel, body):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        put("apps/demo/app.json", '{"summary": {"he": "הדגמה", "en": "A demo"}}\n')
        put("apps/demo/static/app.js", "\n".join([
            'h(L("הדפדפן של הלשכה", "The office\'s browser"));',                 # 1: office's
            "row(say('לשכות מקושרות', 'Linked offices'), L(\"לשכה\", \"Office\"));",  # 2: offices; a lone label
            'h(t(`${o.office} פועלת`, `${o.office} is up`));',                    # 3: a field in ${…} is code
            'h(L("הקהילה", "The Digital Office\'s community"), L("פתח", "Open LibreOffice"));',  # 4: the full name, a product
            'fetch(L("מפתח", "/api/office-key"));',                               # 5: an identifier
            'h(L("שורה", "Line one.\\noffice files"));',                          # 6: after an escape
            '// h(L("הלשכה", "the office"));',                                    # 7: a comment
            'h(setTitle("the office"), dom.L("x", "Office"));',                   # 8: a phrase anywhere; a lone word only in a pair
        ]) + "\n")
        n, findings = scan(root, tracked(root))
        got = sorted(f"{f}:{i}:{w}" for f, i, w, *_ in findings)
        want = sorted(["apps/demo/static/app.js:1:office's", "apps/demo/static/app.js:2:offices",
                       "apps/demo/static/app.js:2:Office", "apps/demo/static/app.js:6:office",
                       "apps/demo/static/app.js:8:office"])
        if got != want:
            bad.append(f"screen-pair findings {got}, want {want} (not a ${{…}} field, the full name, a product, an "
                       "identifier, a comment, or one word outside a pair)")
        if report(root, False) != 1:
            bad.append("an English \"office\" in a screen's pair must fail (strict)")
    with tempfile.TemporaryDirectory() as d:   # every other English string of a screen (DGO-4208)
        root = Path(d)

        def put(rel, body):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        put("apps/demo/app.json", '{"summary": {"he": "הדגמה", "en": "A demo"}}\n')
        put("apps/demo/static/app.js", "\n".join([
            'h(L("הלשכה נותנת " + n + " יישומים", "This office gives " + n + " apps"));',  # 1: a pair joined with «+»
            'h(L("הקישור נכתב בשתי הלשכות",',                                     # 2: a pair over two lines…
            '    "The link is written in both offices"));',                       # 3: …its English on the next
            "// the computer's own machine, by the office's key — 'quoted' here",  # 4: a comment, apostrophes and all
            "x = s.replace(/'office's/g, 'y'); y = a / b / 'z';",                 # 5: a regex; a division
            'function f(s) { return /`[^`]+`/.test(s) ? "go to the office" : s; }',  # 6: «return /…/» is a regex
            "h(`${n} linked office${n === 1 ? '' : 's'}`);",                      # 7: a plural built in a template
            'h(`<option value="office.${id}">`, "/office/enter", `<base href="/a/x.<office>/">`);',  # 8: a field, a path, a placeholder
            "label_en: 'Linked offices', id: 'office',",                          # 9: a phrase anywhere; an id
            'h(L("שלום", "lands in «קבצים» of the office"));',                    # 10: English that quotes Hebrew (a pair)
            "h('it\\'s the office');",                                           # 11: an escaped quote ends no string
            "h(`a \\` b, the office`);",                                          # 12: …nor an escaped backtick a template
            "y = a / b; h('the office');",                                        # 13: a division opens no regex
            "x = /[/'] the office/;",                                             # 14: a «/» in a regex's class ends nothing
            '/* a/b */ h("the office");',                                         # 15: a block comment is skipped whole
            "h(`${({ k: 1 }) ? head + office : tail}`);",                         # 16: a «}» inside ${…} closes nothing
            "i++ / 2; h('the office one');",                                      # 17: «++» then «/» divides
            'h("הלשכה הזאת office שלנו");',                                       # 18: Hebrew that holds a Latin word
            'h("see office/home first");',                                        # 19: a path's piece
            "go(); // was L('הלשכה', 'the office')",                              # 20: a pair in a trailing comment
            "h(L('x', `${n} linked offices`));",                                  # 21: one string read both ways: once
            'h("<div class=\\"card office\\">Hello there</div>");',               # 22: markup's escaped quotes: a class
            "$('#office input'); q('[data-tab=office] .x');",                     # 23: selectors
            "const K = {he: 'לשכה', en: 'Office'};",                              # 24: a label's English by its key
            "h(L('x', `${office} is up`));",                                      # 25: ${…} in a pair is code
        ]) + "\n")
        put("apps/demo/static/index.html", "\n".join([
            '<button title="Open the office\'s browser" data-en="Pair an office">צימוד</button>',  # 1: two attributes
            "<p>Every computer of the offices</p><!-- the office's own note -->",  # 2: text; a comment
            "<style>.office-x::after { content: 'the office'; }</style>",          # 3: a style is not read
            '<script>const T = L("לשכה", "The office");</script>',               # 4: a page's script
            '<div class="card offices" id="the office">שלום</div>',              # 5: a class and an id are names
            '<h1 data-lang-he="לשכות" data-lang-en="Linked offices">לשכות</h1>',  # 6: the page's English attribute
            '<input type="submit" value="Join the office">',                      # 7: a button's value, a phrase
            '<img alt="the office logo">',                                        # 8-13: each text attribute
            '<input placeholder="the office name">',
            '<b aria-label="the office menu">x</b>',
            '<optgroup label="the office"></optgroup>',
            '<meta name="description" content="the office page">',
            '<i data-title="the office card"></i>',
            '<button>Offices</button>',                                           # 14: one word, a page's text
            '<span data-lang-en="Office">לשכה</span>',                            # 15: one word, a text attribute
            '<p>',                                                                # 16-18: text over lines, said where
            '  Every computer of the office',                                     #        it starts
            '</p>',
            '<option value="office">לשכה</option>',                               # 19: one word in a value is an id
            '<i data-tooltip="the office tip"></i>',                              # 20-21: more text attributes
            '<i data-label="the office label"></i>',
        ]) + "\n")
        put("apps/demo/static/more.js", 'h(`<div class="card offices"><b title="the office">x</b></div>`);\n')  # 1: title, not class
        put("apps/demo/static/site.css", ".a::after { content: 'the office'; }\n")
        put("apps/demo/static/vendor/lib.min.js", "x=\"the office\"; t('a', 'the office');\n")
        put("apps/examplech-services/static/app.js", "h(\"Approved by the office\"); h(L('המשרד', 'the office'));\n")
        n, findings = scan(root, tracked(root))
        got = sorted(f"{f}:{i}:{w}" for f, i, w, *_ in findings)
        want = sorted([f"apps/demo/static/app.js:{i}:{w}" for i, w in
                       [(1, "office"), (3, "offices"), (6, "office"), (7, "office"), (9, "offices"), (10, "office"),
                        (11, "office"), (12, "office"), (13, "office"), (15, "office"), (17, "office"),
                        (21, "offices"), (24, "Office")]] +
                      [f"apps/demo/static/index.html:{i}:{w}" for i, w in
                       [(1, "office's"), (1, "office"), (2, "offices"), (4, "office"), (6, "offices"), (7, "office"),
                        (8, "office"), (9, "office"), (10, "office"), (11, "office"), (12, "office"), (13, "office"),
                        (14, "Offices"), (15, "Office"), (17, "office"), (20, "office"), (21, "office")]] +
                      ["apps/demo/static/more.js:1:office"])
        if got != want:
            bad.append(f"screen-string findings {sorted(set(got) ^ set(want))} differ (got {len(got)}, want "
                       f"{len(want)}): a joined pair, a split pair, a regex after return, a template's plural, a "
                       "label_en and an en:, a page's attributes, text and script, escapes, a division; not a comment, "
                       "a regex, a field, a path, a placeholder, an id, a selector, a style, a vendored file or a "
                       "client's screens")
    for b in bad:
        print("SELF-TEST FAIL:", b)
    print("owner-words-lint self-test:", "FAILED" if bad else "OK")
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--self-test" in a:
        sys.exit(self_test())
    sys.exit(report(ROOT, listing="--list" in a))
