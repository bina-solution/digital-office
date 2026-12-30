"""talk.py — what a person says to Azaria at the reception, and what he answers there (DGO-4572).

It is a real conversation at Azaria's own door: the first words open one, the next go on in it, and it sits at a desk of the
world like every other. The world writes to nothing else: a conversation it opened is handed to the page with a pass (its id
under the door's own key), and an id without its pass is refused — so no page can speak into somebody's running work.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import urllib.parse

MOST = 2000                                                # letters of one saying
FIRST = ("\n\n(השיחה הזאת נפתחה ב«סקיי סיטי»: אתה עזריה, עומד בקבלה ועונה בעל פה למי שעומד מולך. ענה במשפט או שניים, בלי כותרות, "
         "רשימות או קישורים ארוכים, ובשפה שבה פנו אליך. ביקשו עבודה: עשה אותה כרגיל, ואמור בקצרה מה יצא.)")


def plain(text: str) -> str:
    """An answer as it is said, not as it is written: no marks of a page in it."""
    text = re.sub(r"```.*?```", " ", str(text or ""), flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", re.sub(r"(?m)^\s*(?:[-*•]|#+|\d+\.)\s+|[*_`>]+", "", text)).strip()


def answer(events: list) -> str:
    """The last whole thing he said since he was last spoken to; "" while there is none."""
    said = ""
    for e in events:
        t = str(e.get("type") or "")
        if t.startswith("user") or t == "inbox":
            said = ""
        elif t in ("assistant", "text") and not e.get("update") and isinstance(e.get("text"), str) and e["text"].strip():
            said = plain(e["text"])
    return said if len(said) <= 1200 else said[:1200].rsplit(" ", 1)[0] + "…"


class Refused(ValueError):
    """What was asked is not something the world may do."""


class Talk:
    def __init__(self, door, doing):
        self.door, self.doing = door, doing

    def _pass(self, sid: str) -> str:
        return hmac.new(self.door.key().encode(), b"skycity:" + sid.encode(), hashlib.sha256).hexdigest()[:32]

    def _mine(self, sid: str, given: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", sid) or not hmac.compare_digest(self._pass(sid), str(given)):
            raise Refused("not a conversation of this reception")
        return urllib.parse.quote(sid)

    def say(self, text: str, sid: str = "", given: str = "") -> dict:
        text = str(text or "").strip()[:MOST]
        if not text:
            raise Refused("nothing was said")
        if sid:
            at = self._mine(sid, given)
            try:
                self.door.post(f"/v1/sessions/{at}/messages", {"text": text})
            except RuntimeError as e:                     # only a door that says «there is none»: a silent one may have heard, and is not asked twice
                if getattr(e, "code", 0) in (404, 410):
                    raise Refused("this conversation is no more") from e
                raise
        else:
            sid = str((self.door.post("/v1/sessions", {"text": text + FIRST, "title": "סקיי סיטי: " + text[:60]}) or {}).get("id") or "")
            if not sid:
                raise Refused("Azaria's door opened no conversation")
        return {"ok": True, "id": sid, "pass": self._pass(sid)}

    def said(self, sid: str, given: str) -> dict:
        at = self._mine(sid, given)
        running = bool((self.door.get(f"/v1/sessions/{at}") or {}).get("running"))
        got = self.door.get(f"/v1/sessions/{at}/messages?limit=20")
        events = [e for e in (got.get("events") if isinstance(got, dict) else None) or [] if isinstance(e, dict)]
        return {"ok": True, "running": running, "answer": answer(events), **{k: v for k, v in self.doing(events).items() if k != "said"}}
