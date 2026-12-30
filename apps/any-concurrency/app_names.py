"""app_names.py — every app's own name, for the screen's lanes and rows (DGO-1885).

«כל מקביל» names a lane or a row by a hand list in the screen (HE_SRC, the words the owner uses), and any id
the list does not hold was drawn raw: `plane`, `project-pln`, `bina_claude`. The owner, 2026-11-25: «תדאג
שיראו שם את כל האפליקציות». The office already writes every app's name ONCE, where the console reads it: the
compiled registry (`.generated/registry/office.apps.json`, mounted read-only at /registry), each app under its
id, its alias and its service. This reads that file — nothing here keeps a list of apps — so an app installed
tomorrow is named by itself, and the screen's own words stay first.

A lane's id is an app's id with `-` or `_` (`bina_claude` is the SPAN_SOURCE_BINA_CLAUDE lane of bina-claude),
so both spellings are answered. No file, or one that does not parse: no names, and the screen draws ids as it
did. The file is read again only when it changed (a render), never per request.
"""
from __future__ import annotations

import glob
import json
import os
from typing import Any

REGISTRY_APPS = os.getenv("ANY_CONCURRENCY_APP_NAMES", "/registry/office.apps.json")
_cache: dict[str, Any] = {"key": None, "names": {}}


def _english(path: str) -> bool:
    """The DGO's language, from the locale.json compiled beside the registry (DGO-3313)."""
    try:
        with open(os.path.join(os.path.dirname(path), "locale.json"), encoding="utf-8") as f:
            return (json.load(f) or {}).get("active") == "en"
    except (OSError, ValueError, AttributeError):
        return False


def names_of(doc: Any, en: bool = False) -> dict[str, str]:
    """{id: name} from office.apps.json — its app id, alias and service, each in both spellings (`-`, `_`). The
    first app to claim a key keeps it (drive's two screens, «קבצים» and «הקלטות», are one app: the first is its
    name)."""
    out: dict[str, str] = {}
    apps = doc.get("apps") if isinstance(doc, dict) else None
    for a in apps if isinstance(apps, list) else []:
        if not isinstance(a, dict):
            continue
        name = " ".join(str((en and a.get("name_en")) or a.get("name") or "").split())[:60]
        if not name:
            continue
        for key in (a.get("app"), a.get("alias"), a.get("service")):
            if isinstance(key, str) and key:
                for k in (key, key.replace("-", "_"), key.replace("_", "-")):
                    out.setdefault(k, name)
    return out


def linked_names_of(docs: list, en: bool = False) -> dict[str, str]:
    """{id: name} from a linked office's entries (`remote.<office>.<app>.json`, beside office.apps.json): its apps
    by id and alias, and its event-stream lane `flow.<office>` by the office's own Hebrew label (DGO-1885: sites,
    meetings and mail run on vps1, and «כל מקביל» draws them as that office's lane). First claim keeps a key."""
    out: dict[str, str] = {}
    for d in docs:
        if not isinstance(d, dict):
            continue
        name = " ".join(str((en and d.get("name_en")) or d.get("name") or "").split())[:60]
        for key in (d.get("app"), d.get("alias")) if name else ():
            if isinstance(key, str) and key:
                for k in (key, key.replace("-", "_"), key.replace("_", "-")):
                    out.setdefault(k, name)
        remote = d.get("remote") if isinstance(d.get("remote"), dict) else {}
        office, label = remote.get("office"), remote.get("label")
        office_name = " ".join(str((en and label.get("en")) or label.get("he") or "").split())[:60] if isinstance(label, dict) else ""
        if isinstance(office, str) and office and office_name:
            out.setdefault(f"flow.{office}", office_name)
    return out


def app_names(path: str = "") -> dict[str, str]:
    """The names now: read again when a file changed, the last good answer when office.apps.json cannot be read.
    This office's own names come first; a linked office's only fill what this office does not name."""
    path = path or REGISTRY_APPS
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return {}
    linked = sorted(glob.glob(os.path.join(os.path.dirname(path), "remote.*.json")))
    stamps = []
    for p in linked:
        try:
            stamps.append((p, os.stat(p).st_mtime))
        except OSError:
            pass
    en = _english(path)
    key = (path, mtime, en, tuple(stamps))
    if key != _cache["key"]:
        try:
            with open(path, encoding="utf-8") as f:
                names = names_of(json.load(f), en)
        except (OSError, ValueError):
            return _cache["names"]
        docs = []
        for p, _ in stamps:
            try:
                with open(p, encoding="utf-8") as f:
                    docs.append(json.load(f))
            except (OSError, ValueError):
                continue
        for k, v in linked_names_of(docs, en).items():
            names.setdefault(k, v)
        _cache.update(key=key, names=names)
    return _cache["names"]
