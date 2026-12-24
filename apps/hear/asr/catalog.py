"""The model catalogue on the screen (DGO-4034, the owner's msg 7404): every model researched, the state of the ones
this office can run, a download that runs in the background, and the choice of the model for each language.

«שיהיה בשמע מאגר עדכני של כל המודלים שיש בעולם היום (להורדה) לתמלול בשפות שלנו (עברית/אנגלית) … ושאוכל מהתצוגה
לבחור איזה שאני רוצה». The entries are catalog.json (engine.catalog_entries); an entry this engine runs is an engine
(engine.ENGINES), fetched here only when someone asks — a download is the office's disk and network, so it is
refused when the disk would be left under DISK_RESERVE_MB, and a model chosen for a language is never removed.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from typing import Any

from .engine import CHOICES, DISK_RESERVE_MB, ENGINES, ROLES, NoRoom, catalog_entries, hears, room_for

LOG = logging.getLogger("asr.catalog")


class Refused(Exception):
    """A request the catalogue says no to, with the reason in the office's words; `status` is the HTTP answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _engine(model_id: str) -> Any:
    engine = ENGINES.get(model_id)
    if engine is None:
        known = {e.get("id") for e in catalog_entries()}
        if model_id in known:
            raise Refused(409, "המודל הזה עוד לא רץ במנוע של שמע — אפשר רק לקרוא עליו")
        raise Refused(404, f"אין מודל בשם '{model_id}' במאגר")
    return engine


def _on_disk(engine: Any) -> bool:
    return engine.model_present()


def _progress(engine: Any, size_mb: float | None) -> dict[str, Any] | None:
    """While a download runs: how much of it is on the disk (its folder, partial files included)."""
    state = engine.state()
    if state.get("state") != "downloading":
        return None
    done = engine._dir_bytes()
    total = (size_mb or 0) * 1e6
    return {"bytes": done, "percent": round(min(99.0, 100.0 * done / total), 1) if total else None}


def view() -> dict[str, Any]:
    """The whole catalogue for the screen: each entry, whether it runs here, its state and its roles."""
    chosen = CHOICES.all()
    roles_of: dict[str, list[str]] = {}
    for role, model in chosen.items():
        if model:
            roles_of.setdefault(model, []).append(role)
    out = []
    for entry in catalog_entries():
        key = entry.get("id")
        engine = ENGINES.get(entry.get("builtin") or key or "")
        row = {k: v for k, v in entry.items() if k not in ("runtime",)}
        row["runnable"] = engine is not None
        if engine is not None:
            name = engine.name
            st = engine.state()
            row.update(
                id=name,
                state=st.get("state"),
                on_disk=_on_disk(engine) or st.get("state") in ("ready", "loading"),
                bytes=st.get("bytes") or 0,
                error=st.get("last_error"),
                loaded=st.get("state") == "ready",
                roles=roles_of.get(name, []),
                progress=_progress(engine, entry.get("size_mb")),
            )
        out.append(row)
    try:
        root = next(iter(ENGINES.values())).model_root
        free_mb = round(shutil.disk_usage(root if os.path.isdir(root) else "/").free / 1e6)
    except OSError:
        free_mb = None
    return {"models": out, "chosen": chosen, "roles": list(ROLES), "disk_free_mb": free_mb,
            "disk_reserve_mb": DISK_RESERVE_MB}


def download(model_id: str) -> dict[str, Any]:
    """Fetch a model in the background; the screen follows it in view(). Answers at once."""
    engine = _engine(model_id)
    if _on_disk(engine):
        return {"id": engine.name, "state": "cached"}
    if engine.state().get("state") == "downloading":
        return {"id": engine.name, "state": "downloading"}
    try:
        room_for(engine)   # answered now; the fetch itself asks again, counting the downloads running then
    except NoRoom as exc:
        raise Refused(507, str(exc)) from None

    def fetch() -> None:
        try:
            engine.ensure_model()
        except NoRoom as exc:
            with engine._lock:
                engine._state.state = "error"
                engine._state.last_error = str(exc)
        except Exception:  # noqa: BLE001 - ensure_model kept the error in the engine's state, which view() shows
            with engine._lock:   # an RLock: discard_model takes it again
                if engine._state.state == "downloading":
                    return       # another caller is fetching it again now, into the same folder: not thrown away
                error = engine._state.last_error
                engine.discard_model()
                engine._state.state = "error"
                engine._state.last_error = error

    # the thread marks the engine `downloading` itself (ensure_model): marked here first, ensure_model would wait for
    # a download nobody runs. Two asks at once start two threads; ensure_model lets one fetch and the other wait.
    threading.Thread(target=fetch, name=f"fetch-{engine.name}", daemon=True).start()
    LOG.info("download of %s asked", engine.name)
    return {"id": engine.name, "state": "downloading"}


def choose(role: str, model_id: str | None, *, by: str = "") -> dict[str, Any]:
    """The model for a role (ROLES): a language's, or its live model. Choosing a model not on disk starts its
    download; until it is there, the language keeps the model it had (engine._chosen). None = back to the default."""
    if role not in ROLES:
        raise Refused(400, f"אין תפקיד '{role}' (יש: {', '.join(ROLES)})")
    if model_id:
        engine = _engine(model_id)
        lang = role.split("_")[-1]
        if not hears(engine, lang):
            raise Refused(400, f"{engine.name} לא שומע {lang}")
        if role.startswith("live_") and not (engine.entry or engine.entry_info or {}).get("streaming"):
            raise Refused(400, "לזמן אמת צריך מודל זורם")
        if not _on_disk(engine) and engine.entry is not None:
            download(engine.name)
    chosen = CHOICES.set(role, model_id or None, by=by)
    return {"chosen": chosen}


def remove(model_id: str) -> dict[str, Any]:
    """Delete a downloaded catalogue model from the disk. Never one of the three built in, one chosen for a role,
    or one that is working."""
    engine = _engine(model_id)
    if engine.entry is None:
        raise Refused(409, "זה אחד המודלים הבסיסיים של שמע — הוא נשאר")
    if engine.name in CHOICES.all().values():
        raise Refused(409, "המודל בחור לאחת השפות — בחרו אחר קודם")
    with engine._lock:   # an RLock: no job or live stream takes the model between the look and the removal
        if engine._in_use or engine._state.state in ("loading", "downloading"):
            raise Refused(409, "המודל עובד עכשיו — אפשר להסיר אחרי שיסיים")
        engine.unload(reason="removed")
        engine.discard_model()
    LOG.info("model %s removed from the disk", engine.name)
    return {"id": engine.name, "state": "absent"}
