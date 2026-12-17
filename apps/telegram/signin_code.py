"""signin_code — a sign-in code sent to a person's Telegram by the office's bot (DGO-2632, the owner's msg 1980).

WHY: «כמו הסטאנדארט בעולם … התחברות עם קוד במייל או בטלגרם». forward-auth (code_telegram.go) mints an account's six
digits and hands them here with the account's OWN chat — a Telegram user id kept in forward-auth's own store, linked
from the office's shell, never looked up in another app's records (the second reader: a chat read from «ישויות» would
let anyone who may write an entity receive the owner's code). It reaches this app at the URL this app contributes to
it (app.json `contributes.env`), and only where the office switched the road on (FORWARD_AUTH_CODE_TELEGRAM_ON).

WHAT A CALLER CAN MAKE IT SAY: one fixed sentence with six digits in it — never their own words. Only a caller inside
the office's network: a request that came through the edge (it carries X-Forwarded-*: the admins' screen at
telegram.<domain>) is refused. A chat gets at most one code a minute and six an hour (forward-auth's own limits are
per account; these hold for any caller).

NEVER: the code is not logged, not put on the stream (a watched chat's copy is masked: `masked`), not returned. A
refusal says why, without it.

A bot writes only to a person who has opened a chat with it (Telegram's own rule): the card names the bot
(GET /api/signin-code) and says to press Start once. THE BOT: the vault's one `telegram_bot`; with several, the one
TELEGRAM_SIGNIN_BOT names (an instance id), else none.
"""
from __future__ import annotations

import re
import time

TEXT = ("קוד הכניסה שלך ללשכה: {code}\n\nהוא תקף 10 דקות, לכניסה אחת.\n"
        "אם לא ביקשת קוד, אפשר להתעלם מההודעה — בלי הקוד אי אפשר להיכנס.")
CODE = re.compile(r"[0-9]{6}")
CHAT = re.compile(r"[1-9][0-9]{0,15}")
MAX_CHAT = 2 ** 52 - 1                                       # Telegram's bound for a user's id
MASK = re.compile(r"(קוד הכניסה שלך ללשכה: )[0-9]{6}")
FORWARDED = ("x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded")
PER_MINUTE, PER_HOUR = 1, 6


class Refused(Exception):
    """What this module will not carry out: an HTTP status and a sentence that never holds the code."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def masked(text: str) -> str:
    """A message's text with a sign-in code taken out — what a watched chat puts on the office's stream."""
    return MASK.sub(r"\1[קוד כניסה — הוסתר]", text or "")


def check(chat_id, code, headers) -> tuple[int, str]:
    """(chat id, code) as they are sent, or Refused — before anything is asked of the vault or of Telegram."""
    if any(h in headers for h in FORWARDED):
        raise Refused(403, "a sign-in code is sent for forward-auth, inside the office's network — not through the edge")
    code = code if isinstance(code, str) else ""
    if not CODE.fullmatch(code):
        raise Refused(400, "a sign-in code is six digits")
    raw = str(chat_id) if isinstance(chat_id, int) and not isinstance(chat_id, bool) else chat_id
    if not isinstance(raw, str) or not CHAT.fullmatch(raw) or int(raw) > MAX_CHAT:
        raise Refused(400, "chat_id is a Telegram user's id (a positive number)")
    return int(raw), code


class Pace:
    """At most PER_MINUTE codes a minute and PER_HOUR an hour to one chat, whoever asks."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.sent = clock, {}

    def take(self, chat: int) -> None:
        now = self.clock()
        recent = [t for t in self.sent.get(chat, []) if now - t < 3600]
        if len([t for t in recent if now - t < 60]) >= PER_MINUTE or len(recent) >= PER_HOUR:
            self.sent[chat] = recent
            raise Refused(429, "this chat was sent a sign-in code a moment ago")
        if chat not in self.sent and len(self.sent) >= 10_000:
            # a caller naming a new chat each time cannot grow it: the hour's old chats go, and a full hour refuses
            self.sent = {c: ts for c, ts in self.sent.items() if ts and now - ts[-1] < 3600}
            if len(self.sent) >= 10_000:
                raise Refused(429, "too many chats were sent a sign-in code this hour")
        self.sent[chat] = recent + [now]


def pick_bot(insts: list[dict], want: str) -> dict:
    """The bot that sends the codes: the one TELEGRAM_SIGNIN_BOT names, else the office's only one."""
    want = (want or "").strip()
    pick = [i for i in insts if i.get("id") == want] if want else list(insts)
    if len(pick) == 1:
        return pick[0]
    if want:
        raise Refused(503, f"TELEGRAM_SIGNIN_BOT names {want}, which the vault does not hold")
    if not pick:
        raise Refused(503, "the office has no bot (telegram_bot) in its vault")
    raise Refused(503, "the office has several bots and TELEGRAM_SIGNIN_BOT names none of them")


def send(chat: int, code: str, call) -> None:
    """One sendMessage of the fixed sentence; Refused(409) with Telegram's words (the code taken out) when it is not
    taken. call(method, payload) → (json, status) from the bot's API."""
    out, st = call("sendMessage", {"chat_id": chat, "text": TEXT.format(code=code), "protect_content": True})
    if st == 200 and (out or {}).get("ok"):
        return
    # a 403 is «bot can't initiate conversation with a user»: the person has not pressed Start
    why = str((out or {}).get("description") or f"HTTP {st}").replace(code, "······")[:200]   # out first, then cut
    raise Refused(409, f"Telegram did not take it: {why}")
