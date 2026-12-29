"""phone_flow — what this office asked of a phone it was given, on the office's stream `dgo:flow:phone` (DGO-4437).

A phone runs a DGO of its own with no redis, so its fourth channel is told here. The phone keeps a log of every act,
and answers an office over the link with that office's OWN acts only (apps/phone/core, tail); once a minute each phone
of the herd is asked for it, and the acts that are new become events. So an act is heard whoever asked for it: a
screen, the CLI, an agent, the press.

What goes out is what was done and how it ended. Never a number, a name, a place or words: every agent reads the
stream, and the log's `what` holds the number a message went to. Only the acts of SAY are events: a tap, a swipe and a
picture of the screen are the hand on the glass, dozens a minute, and stay in the phone's log.

The place in the log is kept in the app's state, so a restart tells nothing twice. A phone seen for the first time
starts from now: its history is not news. A phone that sleeps is asked again a minute later. This is a
window, as every stream is: the phone gives its last 200 rows, pictures of its screen among them, so an act that more
than 200 rows followed before the next answer is in the phone's log alone.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading

log = logging.getLogger("computers")

EVERY_S = 60
#: the most the phone gives in one answer (apps/phone/core/phone.go, limit)
ROWS = 200
#: the phone's act → what a person reads; the event's type is the act and how it ended (`sms.send.done|failed|pending`)
SAY = {
    "app.ask": "בקשה מיישום",
    "app.open": "פתיחת יישום",
    "navigate": "ניווט",
    "sms.send": "שליחת הודעה",
    "call": "שיחה",
    "call.end": "סיום שיחה",
    "remind": "תזכורת",
    "reminder.cancel": "ביטול תזכורת",
}
#: the only two acts whose `what` is no person's: «music play», a package's name
_NAMES = {"app.ask": re.compile(r"[a-z0-9]{1,20} [a-z]{1,20}"), "app.open": re.compile(r"[A-Za-z0-9_.]{1,255}")}


def event(row: dict, label: str) -> tuple[str, str, dict] | None:
    """(type, title, data) of one row of the log, or None: not an act that is told, or one that has not ended yet."""
    op, code = row.get("op"), row.get("code") or ""
    if op not in SAY or code == "asked":
        return None
    he, end = SAY[op], "done"
    ok = row.get("ok") is True
    data = {"op": op, "ok": ok, "at": row.get("at")}
    what = row.get("what")
    if op in _NAMES and isinstance(what, str) and _NAMES[op].fullmatch(what):
        data["what"] = what
        he = f"{he}: {what}"
    if not ok:
        data["code"] = code
        # pending: the phone took the message and the network has not confirmed it — not a failure
        end, he = ("pending", he + " (עוד לא אושר)") if code == "pending" else ("failed", he + " (לא בוצע)")
    return f"{op}.{end}", f"{label}: {he}", data


def fresh(rows: list, seen: dict | None) -> tuple[list, dict]:
    """The rows after the place kept, the oldest first, and the new place: the last second read and its rows — a
    second can hold several acts, and the next reading may find one more in it."""
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("at"), str)]
    rows.reverse()                                      # the phone answers the newest first
    at = (seen or {}).get("at") or ""
    was = list((seen or {}).get("rows") or [])
    if rows and max(r["at"] for r in rows) < at:
        seen, at, was = None, "", []                    # the phone's clock went back: from now again, not silence until it catches up
    key = lambda r: json.dumps(r, sort_keys=True, ensure_ascii=False)      # noqa: E731
    new, left = [], list(was)
    for r in rows:
        if r["at"] < at:
            continue
        if r["at"] == at and key(r) in left:
            left.remove(key(r))                         # one for one: the same act twice in a second is two
            continue
        new.append(r)
    top = max([at, *(r["at"] for r in new)])
    here = [key(r) for r in new if r["at"] == top] + (was if top == at else [])
    return ([] if seen is None else new), {"at": top, "rows": here}


class PhoneFlow:
    def __init__(self, herd, emit, path: str):
        self.herd, self.emit, self.path = herd, emit, path
        try:
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
            self.seen = got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            self.seen = {}

    def once(self) -> int:
        """One round over the herd's phones; how many events were told. One phone's bad answer is its own."""
        told, bad = 0, None
        for c in self.herd.computers():
            if c.get("kind") == "phone":
                try:
                    told += self._phone(c)
                except Exception as e:                  # noqa: BLE001 — raised below, once the others were read
                    bad = e
        if bad:
            raise bad
        return told

    def _phone(self, c: dict) -> int:
        url = self.herd.url(c["where"], "phone", "api/log")
        status, body, _ = self.herd._fetch(f"{url}?limit={ROWS}", 10.0) if url else (0, None, "")
        rows = body.get("log") if status == 200 and isinstance(body, dict) else None
        if not isinstance(rows, list):
            return 0                                    # asleep, or away: asked again in a minute
        was = self.seen.get(c["where"])
        new, place = fresh(rows, was)
        if place == was:
            return 0
        # the place is kept before its acts are told: a disk that refuses tells nothing, never the same act each minute
        self._keep({**self.seen, c["where"]: place})
        told = [e for e in (event(r, c.get("label") or c["where"]) for r in new) if e]
        for e in told:
            self.emit("phone", *e)
        return len(told)

    def _keep(self, seen: dict) -> None:
        tmp = self.path + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            os.chmod(tmp, 0o600)                        # its rows hold numbers
            json.dump(seen, f, ensure_ascii=False)
        os.replace(tmp, self.path)
        self.seen = seen

    def start(self) -> threading.Event:
        stop = threading.Event()

        def run():
            said = ""
            while True:
                try:
                    self.once()
                    said = ""
                except Exception as e:                  # noqa: BLE001 — one bad round never ends the watch
                    if str(e) != said:
                        said = str(e)
                        log.warning("the phones' acts were not read: %s", e)
                if stop.wait(EVERY_S):
                    return
        threading.Thread(target=run, name="phone-flow", daemon=True).start()
        return stop
