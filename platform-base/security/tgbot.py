"""tgbot — the office's Telegram bot and its control group (EXU-92).

The owner, 2026-11-22: «חייב לחבר בוט טלגרם ... כדי שכל נסיון יופיע בקבוצת שליטה ובקרה ויוכלו לאשר שם».

    bot = Bot(store, token_source, chat_env, say)
    bot.refresh()                 # every minute: the token from «חיבורים ומפתחות», and who the bot is
    bot.send(text, buttons)       # to the control group — None while there is none
    bot.poll(on_tap)              # one long poll: taps, and the bot joining or leaving a group

The token: the slot `security-telegram-bot-token` in «חיבורים ומפתחות» (this app's connections[]),
leased from the credential plane under this container's own identity by `token_source`. It is asked
again every minute, so a token typed there takes effect with no restart; a plane that cannot be asked
keeps the token we have (`token_source` answers None).

The chat: the control group is a GROUP the bot is added to AND that then says the pairing code the
office shows (`pair_code()`: the security screen or `dgo security telegram pair`, 6 digits, 30
minutes, once). In Exampleu's office the first group to add the bot became the control group — but a
bot's @name is public, so whoever added it first (or in the gap after it was removed) received every
attempt and could approve addresses (the 0.4 harvest, v040-103: «first binder wins»). Now an added group
is only PENDING: the bot asks for the code there, and binds on the right one. Telegram tells the bot
who added it to which chat (`my_chat_member`, and the service message beside it), the binding is kept
in the store (`tg_group`), the bot says so in the group and the owner hears of it. While a group is
bound, any other group the bot is added to is told so and left. Removing the bot from the control
group unbinds it, so moving the control elsewhere is: remove the bot there, add it here, say the code.
SECURITY_TELEGRAM_CHAT, when set, IS the chat and nothing binds (a private chat with the owner).

Who may approve: anyone in the control group — the group is the boundary the owner drew («ויוכלו
לאשר שם»). A tap counts only on a message in that chat, and the message then says who tapped.

THE GROUP'S BOT, LENT (DGO-2619). While the slot is empty, `token_source` may answer the bot of the office's
own group instead (its group app's): (token, LENT, {"id", "title"}). This app then only SENDS with it,
into that group: the group already has the one reader Telegram allows a bot (the group's relay polls
getUpdates), and a second poll here would take the group's messages from it. So a lent bot never polls,
binds or pairs; its buttons carry `sec:` before their data, and the relay hands each tap whose data starts
so to this app (POST /callback → `tap`), which acts on it only once Telegram has taken its answer — a tap
id Telegram never issued is refused there. Its words keep the group's rules (the relay's one exit,
DGO-3340): no emoji, a right-to-left mark before a Hebrew line that opens in Latin, and silent (no ring)
while `quiet()` says so — the office's Shabbat clock. A group of this app's own bound before is kept: once
the slot is filled, it is the way again, unchanged.

The token is in every request's URL, so no URL and no request is ever logged or put in an error.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import time
import urllib.error
import urllib.request

API = "https://api.telegram.org/bot"
GROUPS = ("group", "supergroup")
WELCOME = ("✅ הקבוצה הזאת היא עכשיו קבוצת השליטה והבקרה של הלשכה.\n"
           "כל ניסיון להיכנס ללשכה כשהיא סגורה לזרים יגיע לכאן עם כפתור «אשר ל-24 שעות», וכל אחד בקבוצה יכול לאשר.\n"
           "פעם ביום יגיע לכאן גם הסיכום היומי של הכניסה.")
ASK_CODE = ("כדי שהקבוצה הזאת תהיה קבוצת השליטה והבקרה של הלשכה, כתבו כאן ‎/pair ואחריו הקוד שמופיע בלשכה "
            "(מסך האבטחה, או ‎dgo security telegram pair‎). עד אז הבוט לא שולח לכאן כלום.")
PAIR_TTL = 1800          # seconds a pairing code lives
PAIR_TRIES = 5           # wrong codes from one group before the bot leaves it
PAIR_RE = re.compile(r"^/pair(?:@\w+)?\s+(\d{6})\s*$")
PENDING_MAX = 5          # groups waiting for a code at once; a sixth add is left at once
#: where a token comes from when it is the group's bot, lent (the module's docstring), and the mark its buttons carry
LENT = "group"
SEC = "sec:"
#: the group's words rules, as the group relay's one exit keeps them (its EMOJI and rtl_lines)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬅-⭕↩↪️‍⃣]")
_EMOJI_AND_ITS_SPACE = re.compile("(?:[\U0001F000-\U0001FAFF☀-➿⬅-⭕↩↪️‍⃣])+[ \t]?")
_HEBREW = re.compile(r"[֐-׿]")
_STRONG = re.compile(r"[A-Za-z֐-׿]")
RLM = "‏"


def group_words(text: str) -> str:
    """`text` as the DGO's group takes words: each emoji gone with the space it leaves, and a right-to-left mark
    before a Hebrew line whose first letter is Latin («Plano · ארצות הברית» would read left to right)."""
    out = []
    for ln in str(text).split("\n"):
        if _EMOJI.search(ln):
            ln = _EMOJI_AND_ITS_SPACE.sub("", ln).rstrip(" \t")
        first = _STRONG.search(ln)
        if first and not _HEBREW.match(first.group(0)) and _HEBREW.search(ln) and not ln.startswith(RLM):
            ln = RLM + ln
        out.append(ln)
    return "\n".join(out)


def _title(chat: dict) -> str:
    """A group's title as the office writes it down: one line, 40 characters — someone else chose it."""
    t = " ".join(str(chat.get("title") or chat.get("id") or "?").split())
    return t[:40] + ("…" if len(t) > 40 else "")


class TgError(Exception):
    """Telegram answered, with a refusal: its own description, code and parameters (never the URL)."""

    def __init__(self, description: str, code=None, params=None):
        super().__init__(description)
        self.code = code
        self.params = params or {}


def who(u: dict) -> str:
    """A Telegram user as people in the group know them: the name, and the @handle when there is one."""
    name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x).strip()
    if u.get("username"):
        name = f"{name} (@{u['username']})" if name else "@" + u["username"]
    return name or str(u.get("id") or "?")


class Bot:
    def __init__(self, store, token_source, chat_env: str = "", say=None, api: str = API, quiet=None):
        self.store = store
        # () -> (token, where) | (token, LENT, {"id", "title"}) for the group's bot | None when it cannot be asked
        self.token_source = token_source
        self.chat_env = (chat_env or "").strip()
        self.say = say or (lambda level, title, body="", en=None: None)   # en: the English twin (DGO-3313)
        self.api = api
        self.quiet = quiet or (lambda: False)     # () -> True while the group's words go out silent (Shabbat)
        self.words = lambda text: text            # the office's language (app.py: english.py in an English office)
        self.lock = threading.Lock()
        self.lent: dict = {}                      # the group a lent bot speaks in: {} = the token is this app's own
        self.token, self.token_from = "", ""
        self.me: dict = {}                        # getMe for the current token: {} = not known to work
        self.error = ""
        self.polled_at = 0.0
        self.offset = int(store.get("tg_offset", 0) or 0)

    # ── the wire ──────────────────────────────────────────────────────────────────────────────────
    def call(self, method: str, payload: dict, timeout: float = 15, token: str | None = None):
        tok = self.token if token is None else token
        if not tok:
            raise TgError("no token")
        if isinstance(payload.get("text"), str):
            payload = {**payload, "text": self.words(payload["text"])}
        rows = (payload.get("reply_markup") or {}).get("inline_keyboard")
        if rows:
            payload = {**payload, "reply_markup": {"inline_keyboard": [
                [{**b, "text": self.words(b.get("text") or "")} for b in row] for row in rows]}}
        req = urllib.request.Request(f"{self.api}{tok}/{method}", data=json.dumps(payload).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 — a fixed https host
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read())
            except ValueError:
                d = {"ok": False, "description": f"HTTP {e.code}", "error_code": e.code}
        if not d.get("ok"):
            raise TgError(str(d.get("description") or "refused")[:200], d.get("error_code"), d.get("parameters"))
        return d.get("result")

    # ── the token, and who the bot is ─────────────────────────────────────────────────────────────
    def refresh(self) -> None:
        got = self.token_source()
        if got is None:                           # the plane did not answer: keep what we have
            return
        tok, where = got[0], got[1]
        tok = (tok or "").strip()
        lent = got[2] if len(got) > 2 and where == LENT and isinstance(got[2], dict) and got[2].get("id") else {}
        if where == LENT and not lent:
            tok = ""                              # the group's bot with no group chosen: nowhere to say anything
        with self.lock:
            changed = tok != self.token or bool(lent) != bool(self.lent)
            self.lent = {"id": lent["id"], "title": str(lent.get("title") or ""), "by": LENT} if lent else {}
            if changed:
                self.token, self.token_from, self.me, self.error = tok, where, {}, ""
                self.offset = 0
                self.store.put("tg_offset", 0)
        if not tok:
            if changed:
                self.say("info", "בוט הטלגרם נותק", "אין טוקן במשבצת שלו בחיבורים ומפתחות.",
                         en=("The Telegram bot was disconnected", "There is no token in its slot in Connections and Keys."))
            return
        if changed or not self.me:
            self._hello()

    def _hello(self) -> None:
        tok = self.token
        try:
            me = self.call("getMe", {}, token=tok) or {}
        except TgError as e:
            bad = e.code in (401, 404)
            self.error = "הטוקן לא תקין — טלגרם לא מכיר אותו" if bad else f"טלגרם סירב: {e}"
            mark = "bad:" + hashlib.sha256(tok.encode()).hexdigest()[:12]      # said once per token, never kept
            if self.store.get("tg_said") != mark:
                self.store.put("tg_said", mark)
                self.say("error", "בוט הטלגרם לא מתחבר", self.error,
                         en=("The Telegram bot does not connect",                   # the English twin (DGO-3313)
                             "The token is not valid — Telegram does not know it" if bad else f"Telegram refused: {e}"))
            return
        except (urllib.error.URLError, OSError, ValueError):
            self.error = "טלגרם לא ענה — אין חיבור ל-api.telegram.org"
            return
        if tok != self.token:
            return
        self.me, self.error = me, ""
        if self.lent:
            # the group's bot: its group is the group's own choice, and this app's own (tg_group) is kept untouched for
            # the day its slot is filled — a lent bot's other id must never release it (the rebinding below)
            g = self.lent
            if self.store.get("tg_said") != f"lent:{me.get('id')}:{g['id']}":
                self.store.put("tg_said", f"lent:{me.get('id')}:{g['id']}")
                self.say("info", f"בקשות האישור יוצאות לקבוצה «{_title(g)}» דרך הבוט שלה @{me.get('username')}",
                         "למשבצת של בוט האבטחה אין טוקן, אז הלשכה שולחת דרך הבוט של הקבוצה; כפתור «אשר» בקבוצה "
                         "מאשר את הכתובת. בוט משלה: ממלאים את המשבצת security-telegram-bot-token.",
                         en=(f"Approval requests go to the group «{_title(g)}» through its bot @{me.get('username')}",
                             "The security bot's slot has no token, so the DGO sends through the group's bot; "
                             "«Approve» in the group approves the address. A bot of its own: fill the slot "
                             "security-telegram-bot-token."))
            return
        # A group bound by ANOTHER bot is not this one's: a new bot (a new token from @BotFather) would find
        # every group it joins «already served» and could never be paired (the second reader of v040-103).
        # A group bound before the bot's id was kept (Exampleu's) is taken as this bot's.
        g = self.store.get("tg_group") or {}
        if g.get("id") and not self.chat_env:
            if not g.get("bot"):
                self.store.put("tg_group", {**g, "bot": me.get("id")})
            elif g["bot"] != me.get("id"):
                self.store.put("tg_group", {})
                self.store.put("tg_pending", {})
                self.say("info", f"בוט טלגרם חדש: @{me.get('username')} — הקבוצה של הבוט הקודם שוחררה",
                         "מוסיפים את הבוט החדש לקבוצת השליטה ומצמדים אותה בקוד חדש.",
                         en=(f"A new Telegram bot: @{me.get('username')} — the previous bot's group was released",
                             "Add the new bot to the control group and pair it with a new code."))
        if self.store.get("tg_said") != f"ok:{me.get('id')}":
            self.store.put("tg_said", f"ok:{me.get('id')}")
            g = self.chat()
            self.say("info", f"בוט הטלגרם מחובר: @{me.get('username')}",
                     f"קבוצת השליטה: {g.get('title') or g.get('id')}" if g else
                     f"עכשיו מוסיפים את @{me.get('username')} לקבוצת השליטה והבקרה בטלגרם.",
                     en=(f"The Telegram bot is connected: @{me.get('username')}",
                         f"Control group: {g.get('title') or g.get('id')}" if g else
                         f"Now add @{me.get('username')} to the control group in Telegram."))

    # ── the control group ─────────────────────────────────────────────────────────────────────────
    def chat(self) -> dict:
        if self.lent:
            return self.lent                      # the group's bot speaks in the group's own chat, and nowhere else
        if self.chat_env:
            return {"id": self.chat_env, "title": "", "by": "SECURITY_TELEGRAM_CHAT"}
        g = self.store.get("tg_group") or {}
        return g if g.get("id") else {}

    def ready(self) -> bool:
        return bool(self.token and self.me and self.chat())

    def send(self, text: str, buttons=None):
        """To the control group; the message id, or None when there is no group (or no working bot)."""
        g = self.chat()
        if not (self.token and self.me and g):
            return None
        if self.lent:
            # the group's bot: the group's words rules, and the buttons marked for the relay to hand back (SEC). The
            # DGO's language first: a sentence is known by its emoji too
            text = group_words(self.words(text))
            buttons = [[{**b, "text": group_words(self.words(b.get("text") or "")),
                         **({"callback_data": SEC + str(b["callback_data"])} if b.get("callback_data") else {})}
                        for b in row] for row in buttons or []] or None
        p = {"chat_id": g["id"], "text": text[:4000], "disable_web_page_preview": True}
        if buttons:
            p["reply_markup"] = {"inline_keyboard": buttons}
        if self.lent and self._quiet():
            p["disable_notification"] = True      # inside Shabbat nothing rings unasked (the group's rule)
        try:
            m = self.call("sendMessage", p)
        except TgError as e:
            new = e.params.get("migrate_to_chat_id")
            if not new:
                raise
            self._moved(g, new)                   # the group became a supergroup: a new id
            p["chat_id"] = new
            m = self.call("sendMessage", p)
        return (m or {}).get("message_id")

    def pair_code(self) -> str:
        """A fresh pairing code: 6 digits, PAIR_TTL seconds, one use. Only its hash is kept."""
        import secrets
        code = f"{secrets.randbelow(10 ** 6):06d}"
        self.store.put("tg_pair", {"h": hashlib.sha256(code.encode()).hexdigest(), "until": time.time() + PAIR_TTL})
        return code

    def _code_ok(self, code: str) -> bool:
        """The live code, once. Every wrong guess counts against the CODE, from any group: PAIR_TRIES of them
        and it is spent — removing the bot and adding it again buys no more guesses (the second reader)."""
        p = self.store.get("tg_pair") or {}
        if not p.get("h") or float(p.get("until") or 0) < time.time():
            return False
        if hmac.compare_digest(p["h"], hashlib.sha256(code.encode()).hexdigest()):
            self.store.put("tg_pair", {})            # one use
            return True
        wrong = int(p.get("wrong") or 0) + 1
        if wrong >= PAIR_TRIES:
            self.store.put("tg_pair", {})
            self.say("warn", "קוד הצימוד של הבוט בוטל: נוחש לא נכון 5 פעמים",
                     "מישהו בקבוצה שהבוט צורף אליה ניחש קודים. אם זה לא אתם, אין מה לעשות; אם כן — מבקשים קוד חדש.",
                     en=("The bot's pairing code was cancelled: guessed wrong 5 times",
                         "Someone in a group the bot was added to guessed codes. If it was not you, there is nothing to "
                         "do; if it was, ask for a new code."))
        else:
            self.store.put("tg_pair", {**p, "wrong": wrong})
        return False

    def _bind(self, chat: dict, by: str) -> None:
        """The bot was added to a group. With no control group yet, the group waits for the pairing code
        (`_pair`); with one, the newcomer is told so and left. Telegram says an add twice (my_chat_member and
        the service message): a group already waiting is not asked again, and its wrong guesses stand. Who
        adds the bot is anyone who knows its @name, so this is only written to the events (`note`), never
        sent to the owner's notices — a stranger must not be able to write into them by naming a group."""
        g = self.chat()
        if g and str(g["id"]) == str(chat.get("id")):
            return
        if not g:
            now = time.time()
            pend = {k: v for k, v in (self.store.get("tg_pending") or {}).items()
                    if now - float(v.get("at") or 0) < PAIR_TTL}       # a group waits as long as a code lives
            if str(chat["id"]) in pend:
                self.store.put("tg_pending", pend)
                return
            while len(pend) >= PENDING_MAX:
                # the oldest gives way: five silent groups of a stranger must not keep the owner's own out
                old = min(pend, key=lambda k: float(pend[k].get("at") or 0))
                pend.pop(old)
                self._leave({"id": int(old) if old.lstrip("-").isdigit() else old},
                            "הבוט חיכה כאן לקוד שלא הגיע, ויוצא.")
            pend[str(chat["id"])] = {"title": _title(chat), "by": by[:60], "at": now, "tries": 0}
            self.store.put("tg_pending", pend)
            try:
                self.call("sendMessage", {"chat_id": chat["id"], "text": ASK_CODE})
            except (TgError, urllib.error.URLError, OSError, ValueError):
                pass
            self.say("note", f"בוט הטלגרם צורף לקבוצה «{_title(chat)}» ומחכה לקוד",
                     f"צירף אותו: {by[:60]}. הקבוצה תהיה קבוצת השליטה רק אחרי ‎/pair עם הקוד שהלשכה מציגה.",
                     en=(f"The Telegram bot was added to the group «{_title(chat)}» and is waiting for the code",
                         f"Added by: {by[:60]}. The group becomes the control group only after /pair with the code the "
                         "office shows."))
            return
        self._bind_now(chat, by)

    def _leave(self, chat: dict, text: str) -> None:
        try:
            self.call("sendMessage", {"chat_id": chat["id"], "text": text})
            self.call("leaveChat", {"chat_id": chat["id"]})
        except (TgError, urllib.error.URLError, OSError, ValueError):
            pass

    def _pair(self, chat: dict, code: str, by: str) -> None:
        """A pending group said `/pair <code>`: the right code binds it; PAIR_TRIES wrong ones and it is left."""
        pend = self.store.get("tg_pending") or {}
        p = pend.get(str(chat.get("id")))
        if p is None or self.chat():
            return
        if self._code_ok(code):
            pend.pop(str(chat["id"]), None)
            self.store.put("tg_pending", pend)
            self._bind_now(chat, f"{p.get('by') or by}, קוד מ-{by}", f"{p.get('by') or by}, code from {by}")
            return
        p["tries"] = int(p.get("tries") or 0) + 1
        self.store.put("tg_pending", pend)
        if p["tries"] >= PAIR_TRIES:
            pend.pop(str(chat["id"]), None)
            self.store.put("tg_pending", pend)
            self._leave(chat, "יותר מדי קודים שגויים — הבוט יוצא מהקבוצה.")
            self.say("note", f"בוט הטלגרם יצא מ«{_title(chat)}» אחרי {PAIR_TRIES} קודים שגויים",
                     f"צירף אותו: {p.get('by') or '?'}.",
                     en=(f"The Telegram bot left «{_title(chat)}» after {PAIR_TRIES} wrong codes",
                         f"Added by: {p.get('by') or '?'}."))
            return
        self.call("sendMessage", {"chat_id": chat["id"], "text": "הקוד לא נכון או שפג תוקפו. מבקשים קוד חדש בלשכה."})

    def _bind_now(self, chat: dict, by: str, by_en: str = "") -> None:
        """`by_en`: who bound it, in the English twin's words (DGO-3313); `by` when not given."""
        by_en = by_en or by
        g = self.chat()
        if g and str(g["id"]) == str(chat.get("id")):
            return
        if g:
            self._leave(chat, "הבוט הזה משרת כבר את קבוצת השליטה של הלשכה, ויוצא מכאן.")
            self.say("note", f"בוט הטלגרם צורף לקבוצה אחרת ויצא ממנה: «{_title(chat)}»",
                     f"צירף אותו: {by[:60]}. קבוצת השליטה נשארה {g.get('title') or g.get('id')}.",
                     en=(f"The Telegram bot was added to another group and left it: «{_title(chat)}»",
                         f"Added by: {by_en[:60]}. The control group stays {g.get('title') or g.get('id')}."))
            return
        self.store.put("tg_group", {"id": chat["id"], "title": _title(chat), "by": by[:120], "at": time.time(),
                                    "bot": self.me.get("id")})
        try:
            self.call("sendMessage", {"chat_id": chat["id"], "text": WELCOME})
        except (TgError, urllib.error.URLError, OSError, ValueError):
            pass
        self.say("info", f"קבוצת השליטה והבקרה בטלגרם: {chat.get('title') or chat.get('id')}",
                 f"הבוט צורף על ידי {by}. מעכשיו כל ניסיון כניסה מגיע לשם עם כפתור אישור.",
                 en=(f"The control group in Telegram: {chat.get('title') or chat.get('id')}",
                     f"The bot was added by {by_en}. From now on every attempt to get in arrives there with an approve "
                     "button."))

    def _unbind(self, chat: dict, by: str) -> None:
        pend = self.store.get("tg_pending") or {}
        if pend.pop(str(chat.get("id")), None) is not None:
            self.store.put("tg_pending", pend)       # a pending group the bot was taken out of
        g = self.chat()
        if self.chat_env or not g or str(g["id"]) != str(chat.get("id")):
            return
        self.store.put("tg_group", {})
        self.say("warn", f"בוט הטלגרם הוצא מקבוצת השליטה {g.get('title') or g.get('id')}",
                 f"על ידי {by}. ניסיונות כניסה חוזרים להתראה בטלפון עד שהבוט יצורף לקבוצה.",
                 en=(f"The Telegram bot was removed from the control group {g.get('title') or g.get('id')}",
                     f"By {by}. Attempts to get in go back to phone notices until the bot is added to a group."))

    def _quiet(self) -> bool:
        try:
            return bool(self.quiet())
        except Exception:                         # noqa: BLE001 — a clock that cannot say is not Shabbat
            return False

    def _moved(self, g: dict, new_id) -> None:
        if self.lent:
            self.lent = {**self.lent, "id": new_id}    # the group's own choice follows by itself (the relay's reader)
            return
        if self.chat_env:
            return
        self.store.put("tg_group", {**g, "id": new_id})

    # ── what comes back ───────────────────────────────────────────────────────────────────────────
    def reply(self, text: str, to=None):
        """A message in the control group, as a reply to the message `to` when given (Telegram's 4096
        characters: a longer one goes in parts, the first replying)."""
        g = self.chat()
        if not (self.token and self.me and g):
            return None
        text = text.strip() or "…"
        parts = [text[i:i + 3900] for i in range(0, len(text), 3900)]
        last = None
        for n, part in enumerate(parts):
            p = {"chat_id": self.chat()["id"], "text": part, "disable_web_page_preview": True}
            if to and n == 0:
                p["reply_parameters"] = {"message_id": to, "allow_sending_without_reply": True}
            try:
                m = self.call("sendMessage", p)
            except TgError as e:
                new = e.params.get("migrate_to_chat_id")
                if not new:
                    raise
                self._moved(self.chat(), new)     # the group became a supergroup: a new id (as send())
                p["chat_id"] = new
                m = self.call("sendMessage", p)
            last = (m or {}).get("message_id")
        return last

    def typing(self) -> None:
        """«…מקליד» in the control group, for the next five seconds."""
        g = self.chat()
        if self.token and self.me and g:
            self.call("sendChatAction", {"chat_id": g["id"], "action": "typing"})

    def addressed(self, msg: dict) -> str:
        """The text of a control-group message that speaks to the bot — it names the bot (@its name as a
        word, or «עזריה» / «/ask» as its first word), or replies to one of its messages — without the name;
        "" for any other message. With Telegram's privacy mode on (the default for a bot that is not an
        admin) a bot is DELIVERED only mentions, replies and commands, so «עזריה …» alone reaches it only
        once privacy mode is off (@BotFather → /setprivacy) or the bot is an admin; either way it answers
        only what was said to it."""
        g, me = self.chat(), self.me
        text = str(msg.get("text") or "").strip()
        if not (g and me and text) or str((msg.get("chat") or {}).get("id")) != str(g["id"]):
            return ""
        if (msg.get("from") or {}).get("is_bot"):
            return ""
        to_me = ((msg.get("reply_to_message") or {}).get("from") or {}).get("id") == me.get("id")
        if me.get("username"):
            m = re.search(r"@" + re.escape(str(me["username"])) + r"(?![A-Za-z0-9_])", text, re.I)
            if m:
                return (text[:m.start()] + text[m.end():]).strip(" ,:") or text
        m = re.match(r"(עזריה|/ask)(?=$|[\s,:!?.])", text)
        if m:
            return text[m.end():].strip(" ,:") or text
        return text if to_me else ""

    def poll(self, on_tap, on_text=None) -> bool:
        """One long poll (outbound only, so it works while the office is closed to everyone). False when
        there is nothing to poll with — the caller waits. `on_text(text, who, message_id)` hears what
        the control group says to the bot (`addressed`). Never a lent bot: its one reader is the group's relay,
        and its taps come from there (`tap`)."""
        if not (self.token and self.me) or self.lent:
            return False
        tok = self.token
        try:
            upd = self.call("getUpdates", {"offset": self.offset, "timeout": 20,
                                           "allowed_updates": ["callback_query", "my_chat_member", "message"]},
                            timeout=30, token=tok)
        except TgError as e:
            if e.code == 409:                     # a webhook, or another poller, holds this bot
                self.error = "הבוט הזה מחובר כבר למקום אחר (webhook או לשכה אחרת) — צריך בוט משלה"
            elif e.code in (401, 404):            # the token was revoked at @BotFather: the bot is not working
                self.me, self.error = {}, "הטוקן לא תקין יותר — טלגרם לא מכיר אותו"
                mark = "bad:" + hashlib.sha256(tok.encode()).hexdigest()[:12]
                if self.store.get("tg_said") != mark:
                    self.store.put("tg_said", mark)
                    self.say("error", "בוט הטלגרם הפסיק לעבוד", self.error,
                             en=("The Telegram bot stopped working",              # the English twin (DGO-3313)
                                 "The token is no longer valid — Telegram does not know it"))
            return False
        if tok != self.token:
            return False                          # the token changed during the long poll: not this bot's updates
        self.polled_at, self.error = time.time(), ""
        for u in upd or []:
            self.offset = max(self.offset, int(u.get("update_id", 0)) + 1)
            try:
                if u.get("callback_query"):
                    self._tap(u["callback_query"], on_tap)
                elif u.get("my_chat_member"):
                    self._member(u["my_chat_member"])
                elif u.get("message"):
                    self._message(u["message"])
                    said = self.addressed(u["message"]) if on_text else ""
                    if said:
                        on_text(said, who(u["message"].get("from") or {}), u["message"].get("message_id"))
            except (TgError, urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
                continue
        if upd:
            self.store.put("tg_offset", self.offset)
        return True

    def _member(self, m: dict) -> None:
        chat = m.get("chat") or {}
        if chat.get("type") not in GROUPS:
            return
        status = (m.get("new_chat_member") or {}).get("status")
        by = who(m.get("from") or {})
        if status in ("member", "administrator"):
            self._bind(chat, by)
        elif status in ("left", "kicked"):
            self._unbind(chat, by)

    def _message(self, msg: dict) -> None:
        chat = msg.get("chat") or {}
        me = self.me.get("id")
        g = self.chat()
        pend = self.store.get("tg_pending") or {}
        if msg.get("migrate_to_chat_id") and g and str(chat.get("id")) == str(g["id"]):
            self._moved(g, msg["migrate_to_chat_id"])
        elif msg.get("migrate_to_chat_id") and str(chat.get("id")) in pend:
            # a waiting group became a supergroup (a new id) before its /pair: it keeps waiting under the new id
            pend[str(msg["migrate_to_chat_id"])] = pend.pop(str(chat.get("id")))
            self.store.put("tg_pending", pend)
        elif chat.get("type") in GROUPS and (msg.get("group_chat_created") or msg.get("supergroup_chat_created")
                                              or any(u.get("id") == me for u in msg.get("new_chat_members") or [])):
            self._bind(chat, who(msg.get("from") or {}))      # the service message, beside my_chat_member
        elif chat.get("type") in GROUPS and (msg.get("left_chat_member") or {}).get("id") == me:
            self._unbind(chat, who(msg.get("from") or {}))
        elif chat.get("type") in GROUPS and PAIR_RE.match(str(msg.get("text") or "").strip()):
            self._pair(chat, PAIR_RE.match(str(msg.get("text") or "").strip()).group(1), who(msg.get("from") or {}))
        elif chat.get("type") == "private" and str(msg.get("text") or "").startswith("/start"):
            self.call("sendMessage", {"chat_id": chat["id"],
                                      "text": "שלום, אני הבוט של הלשכה. כדי שאעבוד מצרפים אותי לקבוצת השליטה והבקרה."})

    def tap(self, cq: dict, on_tap) -> str:
        """A tap on one of this app's buttons in the group, handed on by the group's relay — the lent bot's one
        reader (botsource.py: data starting with SEC). → "" when it was acted on, else why not, in a word: «not-lent»
        (the bot is this app's own now: its taps reach `poll`), «not-ours» (no SEC), «elsewhere» (not the group's
        chat), «unconfirmed» (Telegram refused its answer: an id it never issued, or a tap too old), «unknown» (a
        button this app never sent, or an address not asked about). Telegram is answered FIRST, so what the network
        hands here is acted on only once Telegram says the tap is real — with no words: what was decided is said on
        the message itself, and a tap that decided nothing leaves it as it was (never a «received» that did not)."""
        data = str((cq or {}).get("data") or "")
        if not (self.lent and self.token and self.me):
            return "not-lent"
        if not data.startswith(SEC):
            return "not-ours"
        msg = cq.get("message") or {}
        g = self.chat()
        if str((msg.get("chat") or {}).get("id")) != str(g.get("id")):
            return "elsewhere"
        try:
            self.call("answerCallbackQuery", {"callback_query_id": str(cq.get("id") or "")})
        except TgError:
            return "unconfirmed"
        verb, _, arg = data[len(SEC):].partition(":")
        said = on_tap(verb, arg, who(cq.get("from") or {}))
        if not said:
            return "unknown"
        try:
            self._decided(g, msg, said)
        except (TgError, urllib.error.URLError, OSError, ValueError) as e:
            # decided already (the address is approved): only the message's words did not change — said, never a failure
            self.say("note", "האישור נרשם, אבל ההודעה בקבוצה לא עודכנה", f"{said[:120]} — טלגרם: {str(e)[:120]}")
        return ""

    def _tap(self, cq: dict, on_tap) -> None:
        msg = cq.get("message") or {}
        g = self.chat()
        if not g or str((msg.get("chat") or {}).get("id")) != str(g["id"]):
            self.call("answerCallbackQuery", {"callback_query_id": cq.get("id"), "text": "זה לא מקבוצת השליטה"})
            return
        verb, _, arg = str(cq.get("data") or "").partition(":")
        said = on_tap(verb, arg, who(cq.get("from") or {}))
        if not said:
            self.call("answerCallbackQuery", {"callback_query_id": cq.get("id"), "text": "?"})
            return
        self.call("answerCallbackQuery", {"callback_query_id": cq.get("id"), "text": said[:190]})
        self._decided(g, msg, said)

    def _decided(self, g: dict, msg: dict, said: str) -> None:
        # the buttons go and the answer stays on the message, so the group sees who decided
        text = self.words(f"{msg.get('text') or ''}\n\n{said}")
        self.call("editMessageText", {"chat_id": g["id"], "message_id": msg.get("message_id"),
                                      "text": (group_words(text) if self.lent else text)[:4000],
                                      "disable_web_page_preview": True})

    def health(self) -> dict:
        g = self.chat()
        return {"token": bool(self.token), "from": self.token_from, "lent": bool(self.lent),
                "bot": self.me.get("username") or "",
                "group": {"title": g.get("title") or "", "by": g.get("by") or "", "at": g.get("at")} if g else None,
                "ready": self.ready(), "error": self.error, "polled_at": self.polled_at,
                "pending": [{"title": p.get("title") or "", "by": p.get("by") or "", "at": p.get("at")}
                            for p in (self.store.get("tg_pending") or {}).values()]}
