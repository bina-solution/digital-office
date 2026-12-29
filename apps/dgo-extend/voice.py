"""voice — the office that speaks in the owner's group went silent, and its hub says so there (DGO-4520).

ONE office posts to the group: the one the herd file runs it on (`apps: azaria-group`). Its own fall was the one thing
the group never heard. On 2026-12-28 vps1 knew within five minutes that the HP was down and wrote it on its own board,
where no phone is registered; the owner learned it eleven hours later, by himself. In the month before, the HP had been
silent for half an hour or more seven times, twice for over a day and a half.

So the herd's HUB says it, and only it, and only of that office: one line once the silence has lasted `AFTER`, and one
when it is over. Not on the clock of the board's own notice (five minutes): the falls of 6–8 minutes in that month ended
by themselves. What is down is read from the record app._alert_link_drops keeps, by the tier it holds — a client's
office is never `base`, whatever it is called.

The bot is this vault's copy of the group's own (`DGO_TAKE_SECRETS`, given by name by the office that holds it), the group
is `DGO_VOICE_CHAT`. Without both nothing is sent, and the log says which is missing. The token is never logged.

    python3 voice.py        does the bot here reach the group? Asks Telegram for the group's name; posts nothing.
"""
import json
import logging
import os
import sys
import time
from pathlib import Path

import requests

log = logging.getLogger("dgo-extend.voice")

SPEAKS = "azaria-group"                 # the app whose office is the group's voice
AFTER = 900                             # seconds of silence before it is said
BOT_LABEL = "בוט טלגרם ראשי"            # which bot, where the vault holds more than one
RECORD = "voice.json"
_said = {"why": ""}                     # what is missing, logged once and not every pass
_kept: dict = {"told": None, "saved": True}     # what the group was told, held here too: a disk that is full must not have
                                        # the same line posted at every pass


def _lang() -> str:
    try:
        doc = json.loads((Path(os.environ.get("DGO_REGISTRY_DIR", "/registry")) / "locale.json").read_text(encoding="utf-8"))
        return "en" if doc.get("active") == "en" else "he"
    except (OSError, ValueError, AttributeError):
        return "he"


def _local(at: float):
    """The time where the owner is: a server's own clock is UTC, and «since 22:30» was 00:30 for him."""
    from datetime import datetime, timezone
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(at, ZoneInfo("Asia/Jerusalem"))
    except Exception:                                   # noqa: BLE001 — no zone database: the server's hour, never no line
        return datetime.fromtimestamp(at, timezone.utc)


def _lasted(seconds: float, lang: str) -> str:
    minutes = max(1, round(seconds / 60))
    hours, rest = divmod(minutes, 60)
    if lang == "en":
        said = [f"{hours} hour{'s' if hours > 1 else ''}"] * bool(hours) + [f"{rest} minute{'s' if rest > 1 else ''}"] * bool(rest)
        return " and ".join(said)
    h = {1: "שעה", 2: "שעתיים"}.get(hours, f"{hours} שעות") if hours else ""
    m = {1: "דקה", 2: "שתי דקות"}.get(rest, f"{rest} דקות") if rest else ""
    return f"{h} ו{'-' if m[0].isdigit() else ''}{m}" if h and m else h or m


def words(kind: str, label: str, since: float, now: float, lang: str) -> str:
    lasted, at = _lasted(now - since, lang), _local(since).strftime("%H:%M")
    if kind == "down":
        return (f"{label} is not answering since {at}. Until it is back its apps are unavailable, and so am I here. "
                f"I will say when it is back." if lang == "en" else
                f"{label} לא עונה מאז {at}. עד שיחזור, היישומים שלו לא זמינים וגם אני לא עונה כאן. אודיע כשיחזור.")
    return f"{label} is back, after {lasted}." if lang == "en" else f"{label} חזר, אחרי {lasted}."


def quiet(now: float) -> bool:
    """On Shabbat the line waits in the group and rings no phone. This office has no Shabbat clock, so the hours are wide:
    Friday from 15:00 to Saturday 21:00, where the owner is."""
    t = _local(now)
    return (t.weekday() == 4 and t.hour >= 15) or (t.weekday() == 5 and t.hour < 21)


def step(doc: dict, me: str, state: dict, offices: set, told: dict, send, now: float, lang: str = "he") -> dict:
    """One pass: what the group has been told, after it. `state` is link-alerts.json, `offices` the ids linked now (a link
    that was removed leaves its record behind); `send(text, silent) -> bool`."""
    import give
    apps = doc.get("apps") if isinstance(doc.get("apps"), dict) else {}
    speaker = give.entry_of(doc, str(apps.get(SPEAKS) or ""))
    if not me or not speaker or speaker == me or give.entry_of(doc, str(doc.get("hub") or "")) != me:
        return told
    down = {str(oid): r for oid, r in state.items() if oid in offices and isinstance(r, dict) and r.get("down_since")}
    if told.get("office") in offices:
        # «back» is that office answering, and nothing else: not a tier that changed, nor the group's app moved elsewhere
        if told["office"] in down:
            return told
        since = float(told.get("since") or now)
        return {} if send(words("up", str(told.get("label") or speaker), since, now, lang), quiet(now)) else told
    oid = next((o for o, r in down.items() if r.get("tier") == "base" and give.entry_of(doc, o) == speaker), "")
    rec = down.get(oid) or {}
    # `down` is what the board told as a fall: a tunnel that carries nothing, or half an hour with no answer behind it
    if not rec.get("alerted") or rec.get("kind") != "down" or now - float(rec["down_since"]) < AFTER:
        return told
    label = (doc["offices"].get(speaker) or {}).get("label") or speaker
    label = str((label.get(lang) or label.get("he") or speaker) if isinstance(label, dict) else label)
    since = float(rec["down_since"])
    return {"office": oid, "label": label, "since": since} if send(words("down", label, since, now, lang), quiet(now)) else told


def _bot() -> str:
    import links
    rows = [r for r in links._call("GET", "/api/instances?protocol=telegram_bot").get("instances") or []
            if r.get("protocol") == "telegram_bot"]
    pick = [r for r in rows if str(r.get("label") or "").strip() == BOT_LABEL] or (rows if len(rows) == 1 else [])
    if not pick:
        return ""
    return str((links._call("GET", f"/api/instances/{pick[0]['id']}/secret").get("secret") or {}).get("token") or "").strip()


def _ask(method: str, **form) -> dict:
    """One call to Telegram as the bot, about the group. Raises with words that hold no token: the address holds it, and a
    failed request's own text holds the address."""
    chat = os.environ.get("DGO_VOICE_CHAT", "").strip()
    token = _bot() if chat else ""
    if not token:
        raise RuntimeError("DGO_VOICE_CHAT names no group" if not chat else "this vault holds no copy of the group's bot")
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json={"chat_id": chat, **form}, timeout=15)
        got = r.json()
    except (requests.RequestException, ValueError) as e:
        raise RuntimeError(f"Telegram did not answer ({type(e).__name__})") from None
    if not got.get("ok"):
        raise RuntimeError(f"Telegram refused: {str(got.get('description') or r.status_code)[:120]}")
    return got.get("result") or {}


def _send(text: str, silent: bool) -> bool:
    try:
        _ask("sendMessage", text=text, disable_notification=silent)
    except Exception as e:                              # noqa: BLE001 — not told; the next pass tries again
        why = str(e) if isinstance(e, RuntimeError) else type(e).__name__
        if why != _said["why"]:
            log.warning("the group was not told: %s", why)
        _said["why"] = why
        return False
    _said["why"] = ""
    log.info("the group was told: %s", text)
    return True


def run(ctx: tuple, state_dir, alerts_file: str, offices, now: float | None = None, send=_send) -> None:
    """After every pass of the links (app._project_once). `ctx` is app._herd_ctx(): this office's name in the herd by key;
    `offices` are the ids of the links that pass measured."""
    doc, me, _home = ctx
    if not doc or not me:
        return

    def read(name: str) -> dict:
        try:
            got = json.loads((Path(state_dir) / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return got if isinstance(got, dict) else {}

    state = read(alerts_file)                           # a file that cannot be read raises: no pass, never a false «back»
    told = read(RECORD) if _kept["told"] is None else _kept["told"]
    after = step(doc, me, state, set(offices), told, send, time.time() if now is None else now, _lang())
    _kept["told"] = after
    if after != told or not _kept["saved"]:
        path = Path(state_dir) / RECORD
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(after, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
            _kept["saved"] = True
        except OSError as e:
            if _kept["saved"]:
                log.warning("what the group was told is not on the disk (%s): held in memory", type(e).__name__)
            _kept["saved"] = False


if __name__ == "__main__":
    try:
        print("the bot here reaches the group «%s»" % _ask("getChat").get("title"))
    except Exception as e:                              # noqa: BLE001 — said, and the exit code with it
        sys.exit("the bot here does not reach the group: " + (str(e) if isinstance(e, RuntimeError) else type(e).__name__))
