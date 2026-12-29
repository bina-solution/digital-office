"""Hebrew as the search compares it — the rule «מסמכים» already searches by (DGO-2029), on an FTS5 index (DGO-4127).

No search engine handles Hebrew's attached prefixes, its final letters or its marks, so the matching is ours, and it is
the same rule a person already knows from «מסמכים» (apps/documents/server/documents_core.py, `heb_fold`):

- text and query are both folded: niqqud and cantillation dropped, ך→כ ם→מ ן→נ ף→פ ץ→צ, ׳ ״ ' " ` dropped, Latin
  lowered; words are letters and digits only («חשבונית_כהן_2025.pdf» is four words);
- a row's word is kept as written AND without up to two of ו/ה/ב/כ/ל/מ/ש in front while three letters stay;
- a query word matches at the START of a row's word: as written, or without its own prefix letters while four letters
  or more stay. So «בחשבונית» finds «חשבונית», «חשבון» finds «חשבונות», «מעמ» finds «מע״מ», «לחברת» finds «חברת» — and
  «מחיר» does not find «בחירה»;
- a word of digits is found anywhere in a number, a number inside a word too: «00031» finds «2025000312» and
  «INV2025000312», «5» finds «2025».

«מסמכים» runs the rule as LIKE over a folded column, a scan of every row. Here the folded words are an FTS5 index and a
query word is a prefix query on it, so a search reads the words that start with it and nothing else (the measurement
is on DGO-4127). «Anywhere in a number» is kept by indexing each digit run's suffixes as words of their own: every part
of a number is then the start of one of them.
"""
import re

_NIQQUD = re.compile("[\u0591-\u05c7]")
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_MARKS = re.compile("[׳״'\"`]")
_PREFIXES = "והבכלמש"
_WORD = re.compile(r"[^\W_]+")
#: a word as WRITTEN, its marks inside it («מע״מ», «שָׁלוֹם» are one word each): for finding it in the original text
_RAW_WORD = re.compile("(?:[^\\W_]|[\u0591-\u05c7׳״'\"`])+")
#: the shortest tail of a number that is a word of its own: one digit, as «מסמכים»'s LIKE finds «5» in «2025»
DIGIT_TAIL = 1
#: a digit run longer than this is a blob, not a number a person types a part of: only its start is a word
DIGIT_MAX = 64
_DIGITS = re.compile(r"\d+")
#: the folding's version: an index folded by an older rule is folded again, whole, when it opens
FOLD_VERSION = 2


def norm(s) -> str:
    """Text as the search compares it. None is the empty text."""
    return _MARKS.sub("", _NIQQUD.sub("", str(s or "")).translate(_FINALS)).lower()


def words(s) -> list:
    """The words of a text, folded, in order (repeats kept)."""
    return _WORD.findall(norm(s))


def fold(*parts) -> str:
    """What the index keeps of a text: each word once, with its prefix-less forms and a number's tails, by spaces."""
    out = {}
    for word in words(" ".join(str(p or "") for p in parts)):
        out[word] = None
        # a number is found anywhere in it, a number inside a word too («000312» in «INV2025000312», «025» in «ב2025»)
        for run in (_DIGITS.findall(word) if not word.isdigit() else [word]):
            out[run] = None
            if len(run) <= DIGIT_MAX:
                for i in range(1, len(run) - DIGIT_TAIL + 1):
                    out[run[i:]] = None
        if word.isdigit():
            continue
        for _ in range(2):
            if len(word) > 3 and word[0] in _PREFIXES:
                word = word[1:]
                out[word] = None
            else:
                break
    return " ".join(out)


#: the words of a query that are searched: a word said twice is one, and past this many the rest are not (each word is
#: a prefix scan, and the counts run once per app — ten one-digit words took 3 s where one number took 2 ms, measured)
QUERY_WORDS = 8
#: …and of them, words of one character: each is a digit's ten prefixes over every number's tails (match_expr), so eight
#: of them still took 2.9 s on the HP's index of N rows; two of them, a fraction of a second (measured, DGO-4127)
QUERY_SINGLES = 2


def query_forms(q: str) -> list:
    """Each word of a query as the forms it is found by: itself, and itself without one or two prefix letters while
    four letters or more stay («לחברת» → «חברת»; «מחיר» stays «מחיר»). A word said twice is one; QUERY_WORDS at most,
    QUERY_SINGLES of them one character long."""
    out, kept, singles = [], [], 0
    for word in dict.fromkeys(words(q)):
        if len(word) == 1:
            singles += 1
            if singles > QUERY_SINGLES:
                continue
        kept.append(word)
    for word in kept[:QUERY_WORDS]:
        forms = [word]
        if not word.isdigit():
            for _ in range(2):
                if len(word) > 4 and word[0] in _PREFIXES:
                    word = word[1:]
                    forms.append(word)
                else:
                    break
        out.append(forms)
    return out


def match_expr(q: str) -> str:
    """The FTS5 MATCH expression of a query: every word (AND), each by any of its forms, as a prefix. Empty when the
    query has no letter or digit. A form is quoted, so a word of the person's is never FTS5 syntax («OR», «NEAR»).
    A form of ONE character is never a one-character prefix: the index keeps prefixes of two and three only
    (`prefix='2 3'`), so «5»* scans every word of the index (ten such words: 3 s, against 2 ms for one number). A digit
    is itself and its ten two-character prefixes — «5» finds «2025» (its tail «5»), «0» finds it too (the tail «025»),
    as «מסמכים»'s LIKE does; a letter alone is the word itself."""
    groups = []
    for forms in query_forms(q):
        terms = []
        for f in dict.fromkeys(f.replace('"', "") for f in forms):
            if len(f) > 1:
                terms.append(f'"{f}"*')
            elif f.isdigit():
                terms += [f'"{f}"'] + [f'"{f}{d}"*' for d in range(10)]
            else:
                terms.append(f'"{f}"')
        groups.append("(" + " OR ".join(terms) + ")")
    return " AND ".join(groups)


def hit(text: str, forms: list) -> int:
    """Where in `text` (as written) the first word that one of `forms` starts is, or -1 — for the snippet a person reads.
    The text is read as written, a word with its marks inside it, so the position is the original text's."""
    flat = [f for fs in forms for f in fs]
    for m in _RAW_WORD.finditer(str(text or "")):
        w = norm(m.group(0))
        variants = [w]
        for _ in range(2):
            if len(w) > 3 and w[0] in _PREFIXES:
                w = w[1:]
                variants.append(w)
        for v in variants:
            for f in flat:
                if (f.isdigit() and f in v) or v.startswith(f):
                    return m.start()
    return -1
