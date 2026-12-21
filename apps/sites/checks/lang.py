"""Which language this office speaks — the compiled registry's locale.json, as the console and every app read it.

The office declares its language once (`language:` in platform.state.yaml); the compiler writes
`.generated/registry/locale.json`, mounted read-only at `/registry` in this app (SITES_REGISTRY_DIR). An
English office gets the English words of the catalogue; a Hebrew office, or an office whose file cannot be
read, gets Hebrew — the office's own default (DGO-3313).
"""
from __future__ import annotations

import json
import os

_FALLBACK = "he"


def _locale() -> str:
    """The compiled locale.json: OFFICE_LOCALE_FILE, else this app's registry dir (/registry/locale.json)."""
    return os.environ.get("OFFICE_LOCALE_FILE") or os.path.join(
        os.environ.get("SITES_REGISTRY_DIR") or "/registry", "locale.json")


def office() -> str:
    """«he» or «en» — the office's language, «he» when the file is absent or half-written."""
    try:
        with open(_locale(), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return _FALLBACK
    code = str(doc.get("active") or "") if isinstance(doc, dict) else ""
    return code if code in ("he", "en") else _FALLBACK


def pick(he: str, en: str, lang: str | None = None) -> str:
    """The office's word: the English in an English office, the Hebrew in every other. `lang` names the language
    instead, for words written in each language at once (a notice, DGO-3678)."""
    return en if (lang or office()) == "en" else he
