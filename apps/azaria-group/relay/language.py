#!/usr/bin/env python3
"""language — the office's language, and the language a reply is written in (DGO-3486, msg 4834).

The office declares its language once (`language:` in platform.state.yaml); the compiler writes it into
`.generated/registry/locale.json`, and this reads that one file — the one the console (app.py `_locale`) and
forward-auth (lang.go) read — per call, re-read when it changes, the last good document while it is half-written,
Hebrew when there is none.

Two rules (the owner, msg 4834): everything the office KEEPS is written in the office's language; and a reply to a
person is in the office's language too — unless the person wrote in another language, and then a reply is in the
language they wrote in.
"""
import json
import os
import re

#: the compiled locale.json, mounted read-only into the relay (docker-compose.yml, `../../.generated/registry`)
LOCALE_FILE = os.environ.get("OFFICE_LOCALE_FILE") or "/registry/locale.json"
FALLBACK = {"active": "he", "default": "he", "dir": "rtl",
            "available": [{"code": "he", "label": "עברית", "label_en": "Hebrew", "dir": "rtl"},
                          {"code": "en", "label": "English", "label_en": "English", "dir": "ltr"}]}
_CODE = re.compile(r"[a-z]{2,3}(-[a-z0-9]{2,8})?")
_HEBREW = re.compile(r"[\u0590-\u05FF]")
_LATIN = re.compile(r"[A-Za-z]")
#: the «@<model>» that opens a routed message names a model, not the language the person wrote in (route.CALL)
_MENTION = re.compile(r"^\s*[@＠][A-Za-z0-9][A-Za-z0-9_.+/-]*(?::(?![A-Za-z]+://)[A-Za-z0-9_.+/-]*)?\s*")
_NAMES = {"he": "Hebrew", "en": "English"}
_SEEN = {"mtime": None, "doc": FALLBACK}


def doc():
    """The compiled language document, re-read when its file changes; the last good one while it is half-written."""
    path = os.environ.get("OFFICE_LOCALE_FILE") or LOCALE_FILE
    try:
        mtime = (path, os.stat(path).st_mtime)        # another file with the same time is another document
    except OSError:
        return _SEEN["doc"]
    if mtime != _SEEN["mtime"]:
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and _CODE.fullmatch(str(d.get("active") or "")):
                _SEEN.update(mtime=mtime, doc=d)
        except (OSError, ValueError):
            pass                     # half-written: keep the last good document, try next call
    return _SEEN["doc"]


def office() -> str:
    """The office's own language, as its locale.json says («he» when there is no file)."""
    return str(doc().get("active") or "he")


def words(table: dict, code: str = ""):
    """One language's entry of a language table ({"he": …, "en": …}, updates.py's WORDS): `code`'s, or the office's own
    when none is given — Hebrew where the table has no such language. What the relay says goes through one."""
    return table.get(code or office()) or table["he"]


def counted(n: int, said) -> str:
    """`said` for a count of `n`: a (one, many) pair where the language says one apart, one form where it does not —
    each with its «%d», or none («one open request»)."""
    s = (said[0] if n == 1 else said[1]) if isinstance(said, tuple) else said
    return s % n if "%d" in s else s


def name(code: str) -> str:
    """The language's English name — for an instruction to a model («Hebrew», «English»)."""
    for row in doc().get("available") or []:
        if isinstance(row, dict) and row.get("code") == code:
            return str(row.get("label_en") or _NAMES.get(code) or code)
    return _NAMES.get(code) or code


def reply_code(text: str, own: str = "") -> str:
    """The language a reply to `text` is written in: the language the person wrote in when it is not the office's;
    the office's own language otherwise (the owner, msg 4834). The «@<model>» that opens a routed message is not his
    words; a message of figures only leaves the office language."""
    own = own or office()
    t = _MENTION.sub("", str(text or ""), count=1)
    hebrew = latin = 0
    for word in t.split():
        h, l = len(_HEBREW.findall(word)), len(_LATIN.findall(word))
        if h > l:
            hebrew += 1
        elif l > h:
            latin += 1
    if hebrew > latin:
        told = "he"
    elif latin > hebrew:
        told = "en"
    else:
        return own
    return told


def reply_name(text: str, own: str = "") -> str:
    """The English name of the language `reply_code` named."""
    return name(reply_code(text, own))
