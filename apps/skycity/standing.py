"""standing.py — what is so NOW with the things of an app: a computer that does not answer, a meeting that is held (DGO-4674).

What an app gives (giving.py) is asked once in some hours; how its things stand changes by the minute. So an app that has such a word says
where it is, `"now": "/.well-known/world-now.json"` in its world.json, and there it answers

    {"now": {"<the id of a thing it gives>": {"s": "ok | look | off | quiet", "he": "…", "en": "…"}}}

The address is under /.well-known/, as every question ABOUT an app: another DGO's door starts no app that sleeps for one (link-proxy.py).

It is asked only while somebody stands on its floor (the page asks this server, twice a minute), for all who stand there at once, and nobody
waits for it: who asks gets the last word, and a round goes on behind him. An app that stopped answering has no word: an old one is a lie.
"""
from __future__ import annotations

import http.client
import json
import re
import threading
import time
import urllib.request

FRESH, OLD, MOST, SAYS = 20.0, 120.0, 120, ("ok", "look", "off", "quiet")      # seconds a word stands · until it is no word · things · what a light may say


def words(raw: bytes, ids: re.Pattern) -> dict:
    """The app's words as far as they are such: for a thing with an id, one of the lights, and a line."""
    try:
        rows = list(json.loads(raw)["now"].items())[:MOST]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}
    out = {}
    for k, v in rows:
        if ids.fullmatch(k) and isinstance(v, dict) and v.get("s") in SAYS and isinstance(v.get("he"), str) and v["he"].strip():
            he, en = " ".join(v["he"].split())[:90], v.get("en")
            out[k] = {"s": v["s"], "he": he, "en": " ".join(en.split())[:90] if isinstance(en, str) and en.strip() else he}
    return out


class Standing:
    def __init__(self, giving, open_, ids: re.Pattern):
        self.giving, self.open, self.ids, self.lock = giving, open_, ids, threading.Lock()
        self.known: dict = {}                              # an app → (when it last answered, its words)
        self.asked: dict = {}                              # an app → when it was last asked, whether it answered or not
        self.busy: set = set()

    def ask(self, app: str, base: str, path: str) -> None:
        try:
            with self.open(urllib.request.Request(base + path, headers={"Accept": "application/json"}), timeout=15) as r:
                self.known[app] = (time.monotonic(), words(r.read(100_000), self.ids))
        except (OSError, http.client.HTTPException, ValueError):
            pass                                           # its last word stands for OLD seconds, and then it has none
        finally:
            self.busy.discard(app)

    def of(self, app: str) -> dict | None:
        """The app's words; None for an app that has no such word, so that the page stops asking. An app that was not heard yet (this server
        has just risen, or it did not answer) is not one of those: nothing is said of it, and it is asked again."""
        has = self.giving.known.get(app)
        path, base = has[0].get("now") if has else None, self.giving.base.get(app)
        if not path or not base:
            return None if has and has[0] else {}
        now = time.monotonic()
        with self.lock:
            due = app not in self.busy and now - self.asked.get(app, -1e9) > FRESH
            if due:
                self.busy.add(app)
                self.asked[app] = now
        if due:
            try:
                threading.Thread(target=self.ask, args=(app, base, path), name="standing", daemon=True).start()
            except RuntimeError:                           # no thread to be had this moment: asked with the next question
                self.busy.discard(app)
        at, got = self.known.get(app, (-1e9, {}))
        return got if now - at < OLD else {}
