"""text — a written answer becomes the pieces it is spoken in (no engine, no numpy: tested alone).

The first sound waits for the first piece only, so a piece is one sentence, and a long sentence near the start is cut at
a comma: a long piece takes longer to make than a short one before it takes to hear (1.4 s of silence after «בוקר טוב!»,
vps1, 2026-12-27). A piece's length also bounds the engine's memory: its arena grows with the longest piece it spoke.

Two things the engine does not do, measured on it 2026-12-27 (DGO-3809): a Latin word inside a Hebrew sentence reaches
the model as letters it cannot pronounce unless it is in `<en>…</en>`, and «₪» is dropped.
"""
from __future__ import annotations

import re
from typing import NamedTuple

LEAD = 120          # until this many characters are spoken there is little audio ahead of the listener, and…
LEAD_MAX = 60       # …a piece is this long at most, when its sentence has a comma to cut at
PIECE_MAX = 160     # characters of any piece

#: seconds of silence after a piece, by what ended it
GAPS = {"clause": 0.10, "sentence": 0.25, "paragraph": 0.45}


class Piece(NamedTuple):
    text: str       # ready for the engine: its languages marked
    gap: float      # silence after it
    shown: str      # the same words as a person reads them
    first: bool     # of the answer's first sentence, whole: a comma it was cut at does not end it


# a code block opens and closes on lines of its own; three backticks inside a sentence are only characters
_FENCE = re.compile(r"^[ \t]*```[^`\n]*\n.*?(?:^[ \t]*```[ \t]*$|\Z)", re.S | re.M)
_LINK = re.compile(r"!?\[([^\[\]\n]{0,300})\]\((?:[^()\s]|\([^()\s]{0,300}\)){0,2000}(?:\s+\"[^\"\n]{0,300}\")?\)")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\"']*[^\s<>()\"'.,;:!?]", re.I)
# HTML's own tags and the engine's language marks; «a<b», «List<String>» and «<person125@example.com>» are text
_TAG = re.compile(r"</?(?:p|br|hr|b|i|u|s|em|strong|a|div|span|ul|ol|li|h[1-6]|code|pre|table|thead|tbody|tr|td|th|img|"
                  r"blockquote|sup|sub|en|he|es|de|it)(?:\s+[a-z-]+=[^<>]{0,500})?\s*/?>", re.I)
_MONEY = re.compile(r"([₪$€])\s?(\d[\d,.]*\d|\d)(\s?[KMB](?![A-Za-z])|\s(?:אלף|אלפים|מיליון|מיליארד|thousand|million|billion)\b)?"
                    r"|(\d)\s?([₪$€])")
_COINS = {"he": {"₪": "שקלים", "$": "דולר", "€": "אירו"}, "en": {"₪": "shekels", "$": "dollars", "€": "euros"}}
_SCALES = {"he": {"K": "אלף", "M": "מיליון", "B": "מיליארד"}, "en": {"K": "thousand", "M": "million", "B": "billion"}}
_WORDS = {"he": ("קישור", "כפול", "בערך"), "en": ("link", "times", "about")}
_ABBREVIATION = re.compile(r"(?:^|\s)(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|e\.g|i\.e|[A-Z]|(?:[א-ת]\.)*[א-ת])\.$")
_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"”״')\]]*\s+")
_CLAUSE_END = re.compile(r"(?<=[,;:])\s+|\s+[–—-]\s+")
#: a run of Latin words; a token with a digit or a hyphen in it (DGO-3809, vps1) is left to the engine, which spells it
_LATIN = re.compile(r"(?<![\w@./])(?<![A-Za-z0-9]-)[A-Za-z][A-Za-z'’]*(?:[ ][A-Za-z][A-Za-z'’]*)*(?![\w@/-]|\.\w)")
_SPEAKABLE = re.compile(r"[^\W_]", re.U)


def clean(text: str, language: str = "he") -> str:
    """What is for the eye goes: code blocks, markdown, addresses, tags. Lines stay lines (a paragraph is a pause)."""
    link, times, about = _WORDS[language]

    def money(m: re.Match) -> str:
        coins = _COINS[language]
        if m.group(4):
            return f"{m.group(4)} {coins[m.group(5)]}"
        scale = (m.group(3) or "").strip()
        return " ".join(x for x in (m.group(2), _SCALES[language].get(scale, scale), coins[m.group(1)]) if x)

    text = _FENCE.sub("\n", text)
    text = _LINK.sub(r"\1", text)
    text = _URL.sub(f" {link}", text)
    text = _TAG.sub(" ", text)
    text = re.sub(r"[<>]", " ", text)                               # the engine reads them as its own marks
    text = re.sub(r"^\s{0,3}(?:#{1,6}|[-*+•])\s+", "", text, flags=re.M)
    text = re.sub(r"^[\s|:-]*$", "", text, flags=re.M)              # a table's ruler, a horizontal line
    text = re.sub(r"(?<=\d)[ \t]?[*×][ \t]?(?=\d)", f" {times} ", text)
    text = re.sub(r"~(?=\d)", f"{about} ", text)
    text = re.sub(r"[*`|~]+|(?<!\w)_+|_+(?!\w)", " ", text)
    text = _MONEY.sub(money, text)
    return re.sub(r"[ \t\xa0]+", " ", text)


def mark_latin(text: str) -> str:
    """Latin words of a Hebrew sentence, marked for the English phonemizer; capitals up to five letters are spelled."""
    def one(m: re.Match) -> str:
        words = [" ".join(w) if re.fullmatch(r"[A-Z]{2,5}", w) else w for w in m.group(0).split(" ")]
        return f"<en>{' '.join(words)}</en>"
    return _LATIN.sub(one, text)


def _sentences(line: str) -> list[str]:
    out, start = [], 0
    for m in _SENTENCE_END.finditer(line):
        # «Dr. Cohen», «א.ב. יהושע», and a list's «1. …», do not end a sentence
        tail = line[max(start, m.end() - 16):m.end()].strip()
        if _ABBREVIATION.search(tail) or (m.end() - start < 8 and re.fullmatch(r"\d{1,3}\.", tail)):
            continue
        out.append(line[start:m.end()].strip())
        start = m.end()
    out.append(line[start:].strip())
    return [s for s in out if s]


def _cut(sentence: str, limit: int) -> tuple[str, str]:
    """(the first part, up to `limit`, the rest) — at the last comma that fits, else (over PIECE_MAX) at a space."""
    if len(sentence) <= limit:
        return sentence, ""
    at = [m for m in _CLAUSE_END.finditer(sentence) if 8 <= m.start() <= limit]
    if at:
        return sentence[:at[-1].start()].strip(), sentence[at[-1].end():].strip()
    if len(sentence) <= PIECE_MAX:
        return sentence, ""
    space = sentence.rfind(" ", 1, PIECE_MAX + 1)
    space = space if space > 0 else PIECE_MAX
    return sentence[:space].strip(), sentence[space:].strip()


def pieces(text: str, language: str = "he") -> list[Piece]:
    out: list[Piece] = []
    ahead, opening = 0, True
    for line in clean(text, language).splitlines():
        found = _sentences(line)
        for n, sentence in enumerate(found):
            rest = sentence
            while rest:
                part, rest = _cut(rest, LEAD_MAX if ahead < LEAD else PIECE_MAX)
                if not _SPEAKABLE.search(part):
                    continue
                ahead += len(part)
                end = "clause" if rest else "sentence" if n < len(found) - 1 else "paragraph"
                out.append(Piece(mark_latin(part) if language == "he" else part, GAPS[end], part, opening))
                opening = opening and bool(rest)
    if out:
        out[-1] = out[-1]._replace(gap=0.0)
    return out
