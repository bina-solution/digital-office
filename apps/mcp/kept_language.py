# Lifted from apps/project-pln/kept_language.py — keep the copies in step (G110).
"""kept_language — what the DGO keeps is written in the DGO's language (DGO-3486, the owner's msg 4834).

`foreign(text, lang)` says whether a text a writer is about to KEEP — a work item's name or description, its comment,
a desk note — is written in another language than the DGO's own. One rule, the same both ways (he, en), read off the
text's PROSE alone:

- never counted: code (``` blocks, `spans`), HTML tags, URLs, quotes («…», "…", “…”, ‹…›, and `>` lines — a quote is
  kept as it was said), paths, file names, mails, flags, ids (DGO-12, 1c1fe3d98, kebab-ids, snake_ids, camelCase,
  ALL-CAPS acronyms), a comma list of three bare names or more («drive, mail, chat») amid the DGO's own words, and
  every token with a digit in it (numbers, times, versions, hashes);
- what is left is counted in words of each script: a run of Hebrew letters is one Hebrew word (the «ה» of «ה-API»
  too: Hebrew grammar around a Latin name is Hebrew), a run of two Latin letters or more is one English word;
- a text is FOREIGN when FOREIGN_MIN (5) words or more are of the other language and the DGO's own language is under
  OWN_SHARE (0.35) of the words counted. A short line («done», «Duplicate of DGO-3505») is never foreign.

Measured on the HP's Plane, the 330 comments of the 48 h before 2026-12-16 20:45Z, each verdict read by hand: 155
foreign, none of them Hebrew; 61 of them carry Hebrew that stage 1 (no Hebrew letter at all) let through — mostly the
desk's notes, a fixed Hebrew prefix «התקדמות · … (הודעה N)» around an English body a session wrote. The share has a
gap: the foreign texts are at most 0.17 Hebrew, the Hebrew ones at least 0.55, and one note between them (0.23: a
Hebrew summary line over 41 English words) is foreign too — so the line is drawn mid-gap, and every share from 0.25 to
0.5 gives the same 155. The two texts with no Hebrew it keeps are four words each («Duplicate of DGO-3505 (same msg
4991)»).

A file of its own, stdlib alone, so it is lifted as it is (G110: an app never reaches into another) into each app that
keeps text without passing project-pln's door: apps/azaria-group/relay/ (the desk's verbs), apps/mcp/ (the write
tools a model calls), apps/meet/start/ (a meeting's words — warned, never refused). This file is the original.

    python3 kept_language.py [--lang he] [--what "the comment"] [--warn] -- "<text>"|@<file>
        exit 0 when the text is in the DGO's language (or --warn), REFUSED (6) with the message on stderr when not;
        with no --lang, the language the DGO declares (`declared`)
    python3 kept_language.py --declared        prints that language
"""
import datetime
import json
import os
import re
import sys
import time

#: the exit of a write refused for its language — the door's (hooks/tasks), the desk's and this file's own
REFUSED = 6
#: this many words of the other language, at least, before a text can be foreign: «LGTM, merged» is a word, not a text
FOREIGN_MIN = 5
#: under this share of the words, the DGO's own language is a frame around another language's text (a title, a prefix)
OWN_SHARE = 0.35

#: a language's script, by its code; a language that is not here has no rule, and nothing is foreign to it
SCRIPTS = {"he": "hebrew", "en": "latin"}
NAMES = {"he": ("עברית", "Hebrew"), "en": ("אנגלית", "English")}
#: the DGO's language when nothing declares one: the platform's default, as the console and the relay's language.py
DEFAULT = "he"

_CODE_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.S)
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_TAG = re.compile(r"</?[A-Za-z][^<>]*>|&(?:[A-Za-z]+|#\d+);")
_URL = re.compile(r"(?:\b[A-Za-z][A-Za-z0-9+.-]*://|\bwww\.)\S+")
_QUOTES = (re.compile(r"«[^«»]*»"), re.compile(r"‹[^‹›]*›"), re.compile(r"“[^“”]*”"), re.compile(r"„[^„“”]*[“”]"))
#: A straight quote ("…", ״…״) opens at a word's start — or after a Hebrew prefix of one to three letters («ה"שרת"»,
#: «וה"דלת"») — and closes at a word's end. Any other mark between Hebrew letters is the word's own (gershayim:
#: «דו"ח», «דו"חות», «מנכ"לים», «ש"ח»): read as a quote, it paired with the next one and took the Hebrew between them
#: (the second reader, twice — a prefix taken for gershayim, then a plural)
_STRAIGHT_QUOTE = re.compile(r'(?:(?<![א-תA-Za-z])|(?<=(?<![א-ת])[ובהלמשכ])|(?<=(?<![א-ת])[ובהלמשכ]{2})'  # @i18n-ok
                             r'|(?<=(?<![א-ת])[ובהלמשכ]{3}))["״][^"״\n]*["״](?![א-תA-Za-z])')            # @i18n-ok
_GERSHAYIM = re.compile(r"(?<=[א-ת])[\"״'׳](?=[א-ת])")   # @i18n-ok — a script's letters the rule compares
_QUOTE_LINE = re.compile(r"^[ \t]*>.*$", re.M)
#: «drive, mail, chat, console, redis»: three or more bare words in a comma list are names (apps, services), not prose —
#: amid NAMES_AMID words of the DGO's own language at least; alone, a list is the text («Reproduced, fixed, closed»)
_NAME_LIST = re.compile(r"\b[A-Za-z][\w.-]*(?:[ \t]*,[ \t]*[A-Za-z][\w.-]*){2,}\b")
NAMES_AMID = 3
_FLAG = re.compile(r"^-{1,2}[A-Za-z]")
_EDGE = "()[]{}<>,.;:!?'\"`«»‹›“”„‘’״׳—–-…•·*_~#|"
_NOT_WORD = re.compile(r"[0-9/\\@=$%^&+|~{}\[\]<>]")       # numbers, ids, paths, mails, assignments
_KEBAB = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)+")            # project-pln, forward-auth: an app's id
_CAMEL = re.compile(r"[a-z][A-Za-z]*[A-Z]")                 # camelCase, iPhone
_ACRONYM = re.compile(r"[A-Z]{2,}(?:'?s)?")                 # API, HP, DNS, DGO's
_HEBREW = re.compile(r"[א-ת]+")                           # @i18n-ok — a script's letters the rule compares
_LATIN = re.compile(r"[A-Za-z]{2,}")


def declared() -> str:
    """The DGO's language, as its compiler declared it (`language:` in platform.state.yaml → locale.json `active`):
    DGO_LANGUAGE when the caller already read it; else the first locale.json of OFFICE_LOCALE_FILE, /registry (the
    mount an app's container is given) and the checkout this file is in (`.generated/registry`, found upwards, so
    every lifted copy finds it at its own depth); else DEFAULT."""
    said = (os.environ.get("DGO_LANGUAGE") or "").strip()
    if said:
        return said
    places = [os.environ.get("OFFICE_LOCALE_FILE") or "", "/registry/locale.json"]
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        places.append(os.path.join(d, ".generated", "registry", "locale.json"))
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    for path in places:
        try:
            with open(path, encoding="utf-8") as f:
                active = str((json.load(f) or {}).get("active") or "")
        except (OSError, ValueError, AttributeError):
            continue
        if re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})?", active):
            return active
    return DEFAULT


def prose(text: str, names: bool = True) -> str:
    """The text with everything that is not prose taken out: code, tags, URLs, quotes, and — `names` — comma lists of
    names (the module's note)."""
    t = str(text or "")
    t = _CODE_BLOCK.sub(" ", t)
    t = _CODE_SPAN.sub(" ", t)
    t = _TAG.sub(" ", t)
    t = _URL.sub(" ", t)
    t = _QUOTE_LINE.sub(" ", t)
    for q in _QUOTES:
        # innermost first, until none is left: «a «b» c» is one quote. One pass took «b» alone and counted the rest —
        # scripts/progress.py's Hebrew close quotes a commit's English subject, «…» inside it, and 38 of 55 were refused
        n = 1
        while n:
            t, n = q.subn(" ", t)
    t = _STRAIGHT_QUOTE.sub(" ", t)
    t = _GERSHAYIM.sub("", t)
    return _NAME_LIST.sub(" ", t) if names else t


def words(text: str, names: bool = True) -> dict:
    """{"hebrew": n, "latin": n} — the prose words of each script (the module's note)."""
    n = {"hebrew": 0, "latin": 0}
    for raw in prose(text, names).split():
        if _FLAG.match(raw):
            continue
        tok = raw.strip(_EDGE)
        if not tok or _NOT_WORD.search(tok):
            continue
        # a Latin name joined to Hebrew grammar («ה-API», «ב־Dell») is two words; a Latin kebab id is none
        if _KEBAB.fullmatch(tok):
            continue
        for part in re.split(r"[-־]+", tok):
            part = part.strip(_EDGE)
            if not part or "_" in part or "." in part or _CAMEL.match(part) or _ACRONYM.fullmatch(part):
                continue
            n["hebrew"] += len(_HEBREW.findall(part))
            n["latin"] += len(_LATIN.findall(part))
    return n


def foreign(text: str, lang: str) -> bool:
    """True when `text` is written in another language than `lang` (the module's rule); never for a language
    without a rule, nor for an empty `lang`."""
    own = SCRIPTS.get(str(lang or ""))
    if not own:
        return False
    n = words(text)
    if n[own] < NAMES_AMID:                 # a list of names is names amid the DGO's own words; alone, it is the text
        n = words(text, names=False)
    mine = n[own]
    other = sum(v for k, v in n.items() if k != own)
    return other >= FOREIGN_MIN and mine < OWN_SHARE * (mine + other)


#: the refusal, by language — a table keyed "he" and "en", as the relay's own (G136); each says where, the language's
#: name, and what to do: (where, the name, [the counts,] the name)
REFUSAL = {
    "he": ("נדחה%s: הטקסט אינו בשפת הלשכה (%s). מה שהלשכה שומרת — פריטים, הערות, עדכונים — נכתב בשפתה (הודעה 4834, "
           "DGO-3486). כתוב אותו מחדש ב%s ושלח שוב; קוד, נתיבים, מזהים, קישורים וציטוטים («…», `…`) נשארים כמו שהם."),
    "en": ("Refused%s: this text is not in the DGO's language (%s)%s. What the DGO keeps — items, comments, updates — "
           "is written in its language (msg 4834, DGO-3486). Write it again in %s and send it again; code, paths, "
           "ids, links and quotes («…», `…`) stay as they are."),
}


def refusal(lang: str, what: str = "", text: str = "") -> str:
    """The words a refused writer reads, what was found and what to do — in the DGO's language, and in English too
    when that is another (the writer is often a model, and English is the one it surely reads)."""
    he, en = NAMES.get(lang, (lang, lang))
    n = words(text) if text else None
    counted = " (%d English words, %d Hebrew)" % (n["latin"], n["hebrew"]) if n else ""
    where = (" (" + what + ")") if what else ""
    said = [REFUSAL["he"] % (where, he, he)] if lang == "he" else []
    return "\n".join(said + [REFUSAL["en"] % (where, en, counted, en)])


#: A COMMENT OR NOTE WHOSE HEAD SAYS IT WAS WRITTEN LATER THAN THE CLOCK (DGO-3829, the owner's msg 6227): a head
#: «…, 20.12 01:0xZ:» was written at 19.12 22:5xZ — Israel time marked Z, two hours ahead — on ten items, and the group's
#: task updates read it so. Measured over the 7 days to 2026-12-20: 48 of 3,046 Plane comments and 37 of 600 desk notes
#: had such a head, every one of them wrong (no due time among them). Judged: the HEAD only (the words before the first
#: «: » of the first line, or a first line of at most 80 characters — never a sentence), its FIRST stamp (when it says
#: it was written: a due time after it stays), more than STAMP_AHEAD_S after the clock; a time with no date only 15 min
#: to 4 h ahead (further, it is the last one, not tomorrow's), and never beside another date («19.12.2026», «19/12»,
#: «אתמול», «Dec 19»…). Refused with REFUSED at the desk's note, and at the comment's door (tasks.py `check`) for a
#: dated stamp only: a time alone read there a day later — a replay through the hub, which cannot tell one from a
#: write — would be ahead again, and a correct comment would never land (`bare=False`, the second reader).
STAMP_AHEAD_S, STAMP_TIME_ONLY_S = 15 * 60, 4 * 3600
_ISO_Z = re.compile(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::\d\d(?:\.\d+)?)?Z")
_DATED_Z = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\s+(\d{1,2}):([0-5][\dxX])(?::\d\d)?Z(?![0-9A-Za-z])")
_TIME_Z = re.compile(r"(?<![\d:.])(\d{1,2}):([0-5][\dxX])(?::\d\d)?Z(?![0-9A-Za-z])")
_A_DATE = re.compile(r"\d{4}-\d\d-\d\d|(?<![\d.])\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?(?![\d.])|אתמול|אמש|שלשום"  # @i18n-ok
                     r"|\byesterday\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b", re.I)
#: its refusal, by language as REFUSAL: (where, the stamp, minutes ahead, the clock)
STAMP_REFUSAL = {
    "he": ("נדחה%s: בראש הטקסט כתוב «%s», %d דקות אחרי השעון עכשיו (%s לפי `date -u`). אולי זה שעון ישראל שסומן Z? "
           "כתוב את החותמת מ-`date -u`, או בלי חותמת: לתגובה ולהערה יש שעה משלהן (הודעה 6227, DGO-3829)."),
    "en": ("Refused%s: its head says «%s», %d minutes after the clock now (%s by `date -u`). Israel time marked Z? "
           "Write the stamp from `date -u`, or none: a comment and a note carry their own time (msg 6227, DGO-3829)."),
}


def stamp_ahead(text: str, now=None, bare=True):
    """(the stamp, seconds ahead) when the head of `text` says it was written later than the clock (`now`, epoch
    seconds) — the rule above — else None. `bare=False` judges a dated stamp only: for a door a replay reaches."""
    line = str(text or "").strip().split("\n", 1)[0]
    cut = re.search(r":(?:\s|$)", line[:100])
    head = line[:cut.start()] if cut else line if len(line) <= 80 else ""
    found = sorted(((s.start(), kind, s) for kind, rx in enumerate((_ISO_Z, _DATED_Z, _TIME_Z))
                    for s in rx.finditer(head)), key=lambda f: (f[0], f[1]))
    if not found:
        return None
    _, kind, s = found[0]
    g = s.groups()
    at = datetime.datetime.fromtimestamp(time.time() if now is None else now, datetime.timezone.utc)

    def minute(v: str) -> int:                       # «4x» is 40: the earliest minute it can say
        return int(v[0]) * 10 + (0 if v[1] in "xX" else int(v[1]))
    try:
        if kind == 2:
            if not bare or int(g[0]) > 23 or _A_DATE.search(_DATED_Z.sub(" ", _ISO_Z.sub(" ", head))):
                return None
            t = at.replace(hour=int(g[0]), minute=minute(g[1]), second=0, microsecond=0)
            ahead = (t - at).total_seconds() % 86400
            return (s.group(0), ahead) if STAMP_AHEAD_S < ahead <= STAMP_TIME_ONLY_S else None
        if kind == 0:
            t = datetime.datetime(*map(int, g), tzinfo=datetime.timezone.utc)
        else:                                        # «20.12»: the year that puts it nearest the clock
            t = min((datetime.datetime(y, int(g[1]), int(g[0]), int(g[2]), minute(g[3]), tzinfo=datetime.timezone.utc)
                     for y in (at.year - 1, at.year, at.year + 1)), key=lambda d: abs((d - at).total_seconds()))
    except ValueError:
        return None
    ahead = (t - at).total_seconds()
    return (s.group(0), ahead) if ahead > STAMP_AHEAD_S else None


def stamp_refusal(lang: str, what: str, got: tuple, now=None) -> str:
    """The words a writer reads whose head stamp is ahead of the clock (`got`, stamp_ahead's) — in the DGO's language,
    and in English too when that is another, as refusal()."""
    where = (" (" + what + ")") if what else ""
    said = (where, got[0], int(got[1] // 60), time.strftime("%d.%m %H:%MZ", time.gmtime(now)))
    return "\n".join(([STAMP_REFUSAL["he"] % said] if lang == "he" else []) + [STAMP_REFUSAL["en"] % said])


def main(argv: list) -> int:
    lang, what, warn, text = "", "", False, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--lang", "--what") and i + 1 < len(argv):
            if a == "--lang":
                lang = argv[i + 1]
            else:
                what = argv[i + 1]
            i += 2
            continue
        if a == "--declared":            # the DGO's language, for a hook that hands it to a container with no /registry
            print(declared())
            return 0
        if a == "--warn":
            warn = True
        elif a == "--":
            text = " ".join(argv[i + 1:])
            break
        elif a in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            text = " ".join(argv[i:])
            break
        i += 1
    if text is None:
        print("kept_language.py --lang he [--what …] [--warn] -- \"<text>\"|@<file>", file=sys.stderr)
        return 2
    if text.startswith("@") and " " not in text:
        with open(text[1:], encoding="utf-8") as f:
            text = f.read()
    lang = lang or declared()
    if not foreign(text, lang):
        return 0
    print(("WARNING (kept, not refused): " if warn else "") + refusal(lang, what, text), file=sys.stderr)
    return 0 if warn else REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
