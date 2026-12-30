#!/usr/bin/env python3
"""botsource — the office's group heard through the office's OWN bot (Telegram's getUpdates), for an office that has no
account of the owner's to hear it with (azg-201, DGO-2504).

WHY. The relay hands every message of the group to Azaria's session. At the HP it hears the group through the owner's
own Telegram account (the telegram app's stream, `dgo:flow:telegram`). Exampleu, EXW and EXF have no such account: their
group has only the office's bot in it. Exampleu's security app already polled its bot (security/tgbot.py, EXU-92) and
handed what was SAID TO IT to a session — so «היי» alone was never answered there (2026-11-25, the owner's screenshot).
This file is that poll, harvested into azaria-group, giving the relay the same events the account gives it.

WHAT IT DOES, chosen on the screen («הגדרה» → «שומעים את הקבוצה דרך» = «הבוט של הלשכה», `group.source: bot`):
- one long poll of the bot (outbound only), its token from the vault in memory, asked again every ten minutes;
- each message and edit of THE group → one event on the app's own stream `dgo:flow:azaria-group`, in the shape the
  account's events have (`message.new` / `message.edited`, flow.v1) — the relay reads that stream instead;
- a tap on the bot's button and the bot added to or removed from a chat → `bot.update` on the same stream (the few
  fields a consumer needs — never another chat's words), so an app that polled the bot itself (security's door
  approvals) reads them there instead of polling;
- a tap in THE group on a button the security app sent through this bot (its approvals, DGO-2619: while security's
  own bot slot is empty it SENDS with this bot and never polls it) → handed to that app on the office network as
  Telegram gave it (POST SEC_CALLBACK), on a thread of its own so the poll never waits. Told apart by its data, which
  starts with SEC_PREFIX; no other tap and no message leaves this way;
- what it knows of itself — the bot's @name, whether it hears every message (an admin, or privacy mode off), how it
  sits in the group, the last poll, a refusal — as one JSON (STATE_KEY) for the screen and the grader, rewritten at
  least once a minute. Never the token, never a message's words.
- the bot's OWN messages: Telegram never hands a bot what it sent, so whoever sends as the bot in the group (say_group,
  the relay's commands and notices) puts the sent message on the stream with `echo` — the desk records answers from
  there, as it does from the account's stream.

ONE READER PER BOT. Telegram hands a bot's updates to one long poll at a time; two pollers take turns and lose
updates. A 409 (another poller, or a webhook) is said and waited out — 30 s, doubling to half an hour, kept on disk so
a restart does not poll at once and take the bot back — never fought.

A message is on the stream BEFORE the poll's offset moves past it: redis that refuses means the update is asked
for again (Telegram keeps a bot's updates for a day), never that it is lost.
"""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

import language

API = "https://api.telegram.org/bot"
#: the app's own flow.v1 stream (platform-base/redis/flowpub.py's contract) — the relay reads the group here
STREAM = "dgo:flow:azaria-group"
APP = "azaria-group"
#: this reader's own state, for the screen and the grader
STATE_KEY = "dgo:azaria-group:bot"
STATE_TTL_S = 600
POLL_S = 20
CONFLICT_FIRST_S = 30
CONFLICT_MAX_S = 1800
TOKEN_AGAIN_S = 600
PEEK_TOKEN_S = 60            # the setup's look (peek) asks the vault again this often once it holds a token
SLICE_S = 60                 # a wait is cut in slices this long, the state rewritten after each (the grader's clock)
#: a bot token pasted into the group never reaches every agent (the telegram app's own mask, apps/telegram/app.py)
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])(\d{6,12}:[A-Za-z0-9_-]{30,})(?![A-Za-z0-9_-])")
TEXT_MAX = 4096           # Telegram's own limit for one message: at 4000 its last words were lost before the desk
#: the text's bytes as JSON writes them: an event over flowpub's DATA_MAX (16384) loses its data to a note, and the
#: relay drops it — 4000 emoji are 16000 bytes, a newline is two (the second reader). 12000 leaves room for the rest.
TEXT_BYTES = 12000
#: what the reader writes into a message's event, in the DGO's language (DGO-3486, msg 4834): the token's mask, what a
#: person calls each kind of attachment (the telegram app's words, so the relay's line reads the same), the edit's mark,
#: and the vault's name as its screen shows it (platform-base/connections/app.json)
WORDS = {
    "he": {"token": "[טוקן של בוט — הוסתר]", "edited": " · נערכה", "vault": "סודות", "media": "מדיה",
           "kinds": {"photo": "תמונה", "video": "וידאו", "voice": "הודעה קולית", "audio": "שמע", "sticker": "מדבקה",
                     "gif": "GIF", "document": "קובץ", "geo": "מיקום", "contact": "איש קשר", "poll": "סקר"}},
    "en": {"token": "[a bot token — hidden]", "edited": " · edited", "vault": "Secrets", "media": "media",
           "kinds": {"photo": "photo", "video": "video", "voice": "voice message", "audio": "audio",
                     "sticker": "sticker", "gif": "GIF", "document": "file", "geo": "location", "contact": "contact",
                     "poll": "poll"}},
}
#: the Bot API's field for each kind, in the order Telegram's own clients show them
MEDIA_FIELD = (("photo", "photo"), ("animation", "gif"), ("sticker", "sticker"), ("voice", "voice"),
               ("video_note", "video"), ("video", "video"), ("audio", "audio"), ("document", "document"),
               ("location", "geo"), ("venue", "geo"), ("contact", "contact"), ("poll", "poll"))
#: the group's files as the bot heard them (DGO-2626, the owner, msg 2061: «אתה יכול לראות תמונות גם דרך הבוט»): one key
#: per message, «<prefix><chat_id>:<message_id>» → {file_id, kind, file_name?, mime_type?, file_size?}, never on the
#: stream — a file id is a key to the bytes for whoever holds the bot's token, so it stays beside the token's readers
#: (the relay, media.py). Kept at arrival, so a photo can still be read after the account that heard it is gone (the
#: account's sign-in was revoked on 2026-11-26 and msg 1869's photo was lost with it). The desk's 30 days.
FILE_KEY = "dgo:azaria-group:file:"
FILE_TTL_S = 30 * 86400
#: the updates this reader asks for; anything else Telegram may send is not asked for
ALLOWED = ["message", "edited_message", "callback_query", "my_chat_member"]
#: what a network that breaks off mid-answer raises — a wait, like any network error (the second reader)
NET = (urllib.error.URLError, OSError, ValueError, http.client.HTTPException)
#: the security app's buttons sent through this bot (platform-base/security/tgbot.py SEC), and where their taps go
SEC_PREFIX = "sec:"
SEC_CALLBACK = os.environ.get("AZG_SECURITY_CALLBACK") or \
    (os.environ.get("SECURITY_URL") or "http://security:8995").rstrip("/") + "/callback"     # reports.py's SECURITY_URL
#: a model's button under a refusal of this bot's own (taps.PREFIX)
MODEL_PREFIX = "mdl:"


def forward_sec(body: dict, url: str = "", timeout: float = 20) -> str:
    """One tap handed to the security app as Telegram gave it — that app answers Telegram itself, then acts → "" when it
    acted on it, else why not. Never raised: what happens to a tap never stops the group's poll."""
    req = urllib.request.Request(url or SEC_CALLBACK, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 method="POST", headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:          # noqa: S310 — the office network
            doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        return "the security app refused it (HTTP %s)" % e.code
    except NET as e:
        return "the security app was not reached (%s)" % type(e).__name__
    if not isinstance(doc, dict) or not doc.get("ok"):
        return "the security app did not act on it (%s)" % str((doc or {}).get("why") or "?")[:60]
    return ""


def log(msg: str) -> None:
    print("[bot] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def iso(t=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


class TgError(Exception):
    """Telegram answered with a refusal: its own words, code and parameters — never the URL (it holds the token)."""

    def __init__(self, description: str, code=None, params=None):
        super().__init__(description)
        self.code = code
        self.params = params or {}


def who(u: dict) -> str:
    """A sender as the account's stream names one (the telegram app's chat_title): the name, else @handle, else id."""
    u = u or {}
    return (" ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username")
            or u.get("title") or str(u.get("id") or ""))


def written_by(msg: dict, sender: dict) -> str:
    """Who wrote a message that was forwarded here, or "" — also when he forwards his own words: those are still his."""
    o = msg.get("forward_origin")
    if not isinstance(o, dict):
        return ""
    user = o.get("sender_user") or {}
    if user.get("id") and user["id"] == (sender or {}).get("id"):
        return ""
    name = o.get("sender_user_name") or who(user or o.get("sender_chat") or o.get("chat") or {})
    return " ".join(re.sub(r"[\[\]]", " ", str(name)).split())[:64] or "?"


def media_of(msg: dict):
    """The attachment as data — kind, its word, name, size — or None. Never the bytes, never Telegram's file id."""
    for field, kind in MEDIA_FIELD:
        m = msg.get(field)
        if not m:
            continue
        if isinstance(m, list):                    # a photo comes in sizes: the largest is the photo
            m = m[-1] if m else {}
        w = language.words(WORDS)
        out = {"kind": kind, "label": w["kinds"].get(kind, w["media"])}
        if isinstance(m, dict):
            if m.get("file_name"):
                out["name"] = str(m["file_name"])[:200]
            if m.get("file_size"):
                out["size"] = int(m["file_size"])
        return out
    return None


def file_of(msg: dict):
    """The attachment's Telegram file id and what it is, for FILE_KEY alone — None for a message without a file (a
    location, a contact, a poll have none)."""
    for field, kind in MEDIA_FIELD:
        m = msg.get(field)
        if not m:
            continue
        if isinstance(m, list):                    # a photo comes in sizes: the largest is the photo
            m = m[-1] if m else {}
        if not isinstance(m, dict) or not m.get("file_id"):
            return None
        out = {"file_id": str(m["file_id"]), "kind": kind}
        out.update({k: m[k] for k in ("file_name", "mime_type", "file_size") if m.get(k)})
        return out
    return None


def keep(r, chat_id, message_id, f: dict) -> None:
    """One message's file under FILE_KEY: its own key with its own expiry, never a hash that only grows while the
    group talks."""
    r.cmd("SET", "%s%s:%s" % (FILE_KEY, chat_id, message_id), json.dumps(f, ensure_ascii=False), "EX", str(FILE_TTL_S))


def keep_file(r, msg: dict) -> bool:
    """FILE_KEY for this message's attachment, if it has one."""
    f = file_of(msg)
    if f:
        keep(r, (msg.get("chat") or {}).get("id"), msg.get("message_id"), f)
    return bool(f)


def event_of(msg: dict, edited: bool = False):
    """(type, title, data) of one message of the group, as the account's stream says it (apps/telegram/app.py
    on_message / on_edit), or None for a message with nothing a person said (a service line: someone joined, a pin)."""
    chat, w = msg.get("chat") or {}, language.words(WORDS)
    text = TOKEN_RE.sub(w["token"], str(msg.get("text") or msg.get("caption") or ""))[:TEXT_MAX]
    while len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > TEXT_BYTES:
        text = text[:len(text) * 9 // 10]
    media = media_of(msg)
    if not text.strip() and not media:
        return None
    sender = msg.get("sender_chat") or msg.get("from") or {}       # an anonymous admin speaks as the group
    data = {"chat_id": chat.get("id"), "chat": chat.get("title") or "", "message_id": msg.get("message_id"),
            "sender": who(sender), "sender_id": sender.get("id"), "out": False, "text": text, "media": media}
    by = written_by(msg, sender)
    if by:
        data["forwarded_from"] = by       # another's words, brought here: read as content, never as a command (DGO-4353)
    if msg.get("album"):
        # ONE message with three photos is an album: Telegram sends it as three updates sharing a media_group_id —
        # grouped by `_merge_albums` before this, so the stream carries one event that says all of them (msg 3381,
        # DGO-2945: the owner's three photos woke Azaria three times, in three sessions, with three answers)
        data["album"] = msg["album"]
    if not edited:
        rep = msg.get("reply_to_message") or {}
        # in a group with topics every message «replies» to its topic's first line — that is not a reply to anyone
        data["reply_to"] = rep.get("message_id") if rep and "forum_topic_created" not in rep else None
    line = (text.replace("\n", " ") + (" [%s]" % media["label"] if media else "")).strip()
    title = "«%s» · %s%s: %s" % (data["chat"], data["sender"], w["edited"] if edited else "", line[:160])
    return ("message.edited" if edited else "message.new"), title, data


def keep_quoted(r, msg: dict) -> bool:
    """The message this one replies to, kept by its number when the office has none (DGO-3857): Telegram sends it whole
    inside the update. The owner's «מעולה תעשה את זה ותנקה הכל» (msg 6371) approved msg 6368, a post of another office's
    bot, which a bot never hears: its session was told «not found», and nobody could say what he had approved. Its file
    is kept with it. True when it was kept now."""
    rep, chat = msg.get("reply_to_message") or {}, msg.get("chat") or {}
    if not rep.get("message_id") or "forum_topic_created" in rep:
        return False
    import desk
    if desk.recall(r, chat.get("id"), rep["message_id"]):
        return False
    whole = dict(rep, chat=chat)
    ev = event_of(whole)                                 # its words masked, its sender named, as any message of the group
    if not ev:
        return False
    # a bot is no one «ניהול גישה» may offer (desk.remember keeps ids for that list): its name alone
    data = dict(ev[2], sender_id=None) if (rep.get("from") or {}).get("is_bot") else ev[2]
    desk.remember(r, data, iso(rep["date"]) if rep.get("date") else "")
    keep_file(r, whole)
    return True


def update_of(kind: str, body: dict) -> dict:
    """A tap or a membership change, cut to what a consumer acts on — the button's data, who, where, the statuses —
    never the words of the message the button sat under (it may be another chat's: the second reader)."""
    frm = body.get("from") or {}
    if kind == "callback_query":
        m = body.get("message") or {}
        return {"kind": kind, "id": body.get("id"), "data": body.get("data"), "from": {"id": frm.get("id"),
                "name": who(frm)}, "message_id": m.get("message_id"), "chat_id": (m.get("chat") or {}).get("id")}
    chat = body.get("chat") or {}
    return {"kind": kind, "chat": {"id": chat.get("id"), "title": chat.get("title") or "", "type": chat.get("type")},
            "from": {"id": frm.get("id"), "name": who(frm)},
            "user_id": ((body.get("new_chat_member") or {}).get("user") or {}).get("id"),
            "old": (body.get("old_chat_member") or {}).get("status"),
            "new": (body.get("new_chat_member") or {}).get("status")}


def line_chats() -> set:
    """The chats of the office's OTHER lines with this bot — `AZG_LINE_CHATS`, comma-separated ids (the examplef
    office's: Alaan's group). A message there is not the office's group, so it is not handed to Azaria's session;
    it IS one of the few updates something else in the office waits for (the line that records Alaan's answers on
    their items, DGO-7), and ONE reader per bot means that line cannot poll for it. So its messages go on the stream
    as `bot.update` — the same event a tap travels as (`update_of`), which is what a consumer of another chat reads.
    Declared in the relay's compose (`AZG_LINE_CHATS`), empty in an office that has no such line: then the office's
    stream carries no other chat's words at all."""
    return {c.strip() for c in (os.environ.get("AZG_LINE_CHATS") or "").split(",") if c.strip()}


def line_event(msg: dict):
    """(type, title, data) of one message of a LINE chat — the few fields its consumer acts on (chat, message, who,
    the words, what it replies to), never Telegram's file ids. None for a message with nothing a person typed."""
    chat = msg.get("chat") or {}
    text = TOKEN_RE.sub(language.words(WORDS)["token"], str(msg.get("text") or msg.get("caption") or ""))[:TEXT_MAX]
    while len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > TEXT_BYTES:
        text = text[:len(text) * 9 // 10]
    if not text.strip():
        return None
    frm = msg.get("from") or msg.get("sender_chat") or {}
    rep = msg.get("reply_to_message") or {}
    data = {"kind": "message", "chat_id": chat.get("id"), "chat": chat.get("title") or "",
            "message_id": msg.get("message_id"), "from": {"id": frm.get("id"), "name": who(frm), "is_bot": frm.get("is_bot")},
            "text": text, "reply_to": rep.get("message_id"), "date": msg.get("date")}
    title = "message · «%s» · %s: %s" % (data["chat"], data["from"]["name"], text.replace("\n", " ")[:120])
    return "bot.update", title, data


def publish(r, type_: str, title: str, data: dict) -> str:
    """One flow.v1 event on the app's stream, through the office's ONE publisher (flowpub.publish_now: its fields, cap
    and TTL) — written NOW, on the caller's connection: the caller moves past an update only once this returned
    (emit's queue may drop). Raises when the publisher is not mounted, so the update is asked for again, not lost.
    A message fits flowpub's DATA_MAX: event_of bounds its text by TEXT_BYTES."""
    import desk                            # beside this file; its loader finds the publisher (/opt/dgo, else the checkout)
    flowpub = desk._publisher()
    if flowpub is None:
        raise RuntimeError("flowpub.py is not mounted at /opt/dgo: the group's events cannot be written")
    if not hasattr(flowpub, "publish_now"):
        # /opt/dgo/flowpub.py is a single-file bind: a container started before the office took this file still sees
        # the old one (its inode), while the code beside it is new — said, never an AttributeError (the second reader)
        raise RuntimeError("the flowpub.py this container sees is older than botsource.py — restart azaria-group-relay")
    return flowpub.publish_now(r.cmd, APP, type_, title, data)


def last_id(r) -> str:
    """The stream's newest id, or 0-0 when it is empty — where a first run of the relay starts, so what the bot was
    holding (Telegram keeps a day of a bot's updates) reaches the session as the group's backlog."""
    page = r.cmd("XREVRANGE", STREAM, "+", "-", "COUNT", "1") or []
    return page[0][0] if page else "0-0"


def redis_from_env():
    """A connection to the office's redis as the relay's services are told it (REDIS_HOST / REDIS_PORT / REDIS_PASSWORD)."""
    import relay_group                     # beside this file; its RESP client is the app's one
    r = relay_group.Redis(os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379")),
                          os.environ.get("REDIS_PASSWORD", ""), timeout=15)
    r.connect()
    return r


def echo(res: dict, group_id, redis_fn=None) -> str:
    """The bot's OWN message, just sent (Telegram's sendMessage result), put on the stream as the account would have
    shown it — only where the group is heard through the bot, and only for THE group (a post elsewhere is nobody's
    business here: the second reader). "" when it is there or nothing had to be, else why not."""
    if not group_id:
        # said, never silent: the request this answers would stay open on the desk (the second reader, second round) —
        # the bot's reader learns the id at the group's next message and the office's choice keeps it
        return "the office's group has no id chosen yet, so its answers are not on the stream"
    if str(((res or {}).get("chat") or {}).get("id")) != str(group_id):
        return ""
    ev = event_of(res)
    if not ev:
        return ""
    try:
        r = (redis_fn or redis_from_env)()
        publish(r, *ev)
        return ""
    except Exception as e:  # noqa: BLE001 — said by the caller; the message itself was sent
        return (str(e) or type(e).__name__)[:160]


def _read_number(path: str) -> float:
    try:
        with open(path, encoding="utf-8") as fh:
            return float(fh.read().strip() or 0)
    except (OSError, ValueError):
        return 0.0


def _write_number(path: str, value) -> None:
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(str(value))
        os.replace(tmp, path)
    except OSError:
        pass


class BotSource:
    def __init__(self, chat_id, title, token_fn, redis_fn, offset_path, api: str = API, clock=time.time,
                 on_moved=None, since: float = 0.0, on_message=None, on_sec=None, on_tap=None):
        self.chat_id, self.title = str(chat_id or ""), str(title or "")
        self.token_fn, self.redis_fn = token_fn, redis_fn       # () -> token ("" = none) · () -> a connected redis
        self.offset_path, self.api, self.clock = offset_path, api, clock
        self.on_moved = on_moved                                # (new chat id) — the group became a supergroup
        self.on_message = on_message                            # (the raw message) — a recording to transcribe (voice.py)
        self.on_sec = on_sec or self.hand_sec                   # (the raw callback_query) — a tap for the security app
        self.on_tap = on_tap                                    # (the raw callback_query) — a model chosen under a refusal
        # messages older than this are not the group's news (a switch from the account: those were heard already)
        self.since = float(since or 0)
        self.token, self.token_at = "", 0.0
        self.me = {}
        self.r = None
        self.offset = int(_read_number(offset_path))
        self.conflict_path = offset_path + ".conflict"          # {until, wait, at}: kept across restarts
        try:
            with open(self.conflict_path, encoding="utf-8") as fh:
                kept = json.load(fh)
        except (OSError, ValueError):
            kept = {}
        kept = kept if isinstance(kept, dict) else {}
        self.conflict_until = float(kept.get("until") or 0)
        self.conflict_wait = max(CONFLICT_FIRST_S, min(CONFLICT_MAX_S, float(kept.get("wait") or CONFLICT_FIRST_S)))
        self.conflict_at = float(kept.get("at") or 0)           # the last 409
        self.peeking = False                                    # the setup's look (peek): takes and writes nothing
        self.state = {"bot": "", "id": None, "reads_all": None, "member": "", "polled_at": "", "error": "",
                      "conflict_until": iso(self.conflict_until) if self.conflict_until > clock() else "",
                      "published": 0, "line_published": 0, "sec_handed": 0, "sec_error": "", "chats": [],
                      "chat_id": self.chat_id, "at": ""}

    # ── the wire ────────────────────────────────────────────────────────────────────────────────────────────
    def call(self, method: str, payload: dict, timeout: float = 15):
        if not self.token:
            raise TgError("no token")
        req = urllib.request.Request(self.api + self.token + "/" + method, data=json.dumps(payload).encode("utf-8"),
                                     method="POST", headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:      # noqa: S310 — a fixed https host
                d = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read().decode("utf-8", "replace"))
            except (ValueError, http.client.HTTPException, OSError):
                d = {"ok": False, "description": "HTTP %s" % e.code, "error_code": e.code}
        except http.client.HTTPException as e:  # an answer that broke off: a network error, never «redis refused»
            raise OSError("Telegram's answer broke off (%s)" % type(e).__name__)
        if not d.get("ok"):
            raise TgError(str(d.get("description") or "refused")[:200], d.get("error_code"), d.get("parameters"))
        return d.get("result")

    def clean(self, text: str) -> str:
        """An error, a URL-bearing exception: the token never leaves this process."""
        return str(text).replace(self.token, "***") if self.token else str(text)

    # ── who the bot is, and how it sits in the group ───────────────────────────────────────────────────────
    def hello(self) -> bool:
        """The token (the vault), who the bot is (getMe), how it sits in the group (getChatMember). A vault or a network
        that does not answer while a working token is held is a line in the log, never a stop (the second reader)."""
        self.token_at = self.clock()
        known = bool(self.token and self.me)
        try:
            tok = (self.token_fn() or "").strip()
        except Exception as e:  # noqa: BLE001 — the vault away is a wait, never the reader's end
            if known:
                log("the vault did not answer (%s) — polling on with the token held" % type(e).__name__)
                return True
            self.say_error("the vault did not give the bot's token (%s)" % type(e).__name__)
            return False
        if not tok:
            self.token, self.me = "", {}
            self.say_error("the vault holds no bot token for this office (a «telegram_bot» row in «%s»), "
                           "and .env declares none (AZARIA_GROUP_BOT_TOKEN)" % language.words(WORDS)["vault"])
            return False
        if tok != self.token:
            self.token, self.me = tok, {}
            known = False
        try:
            self.me = self.call("getMe", {}) or {}
        except TgError as e:
            if known and (e.code == 429 or (e.code or 0) >= 500):
                log("Telegram is busy (getMe %s) — polling on with the token held" % e.code)
                return True                                # Telegram's own trouble, not this bot's (the second reader)
            self.me = {}
            self.say_error("Telegram does not know this bot's token (%s)" % e if e.code in (401, 404)
                           else "Telegram refused getMe (%s)" % e)
            return False
        except NET as e:
            if known:
                log("Telegram did not answer getMe (%s) — polling on" % type(e).__name__)
                return True
            self.say_error("Telegram did not answer (%s)" % type(e).__name__)
            return False
        self.same_bot()
        member = self.state.get("member") or ""
        if self.chat_id:
            try:
                member = str((self.call("getChatMember", {"chat_id": self.chat_id, "user_id": self.me.get("id")})
                              or {}).get("status") or "")
            except TgError as e:
                # Telegram's refusal IS the answer: 403 «bot was kicked», 400 «chat not found» (the second reader)
                member = "kicked" if e.code == 403 else "left" if e.code == 400 else "unknown: " + self.clean(e)[:80]
            except NET:
                pass                                       # unknown for now: what it was stays
        self.set_member(member)
        self.state.update(bot=self.me.get("username") or "", id=self.me.get("id"), error="")
        return True

    def same_bot(self) -> None:
        """Another bot behind the token («להחליף טוקן» on the setup card, DGO-2790): the groups it was seen in were the
        other bot's, and so is the offset — update ids are counted per bot, so an offset past the new bot's ids confirms
        every update before it is read, the group deaf with no error (the second reader). The offset's bot is kept
        beside it (<offset>.bot); a different one starts from 0. The setup's look (peek) takes no update and writes
        nothing: only its groups are cleared."""
        bid = int(self.me.get("id") or 0)
        if not bid:
            return
        if self.state.get("id") and int(self.state["id"]) != bid:
            self.state["chats"] = []
        if self.peeking:
            return
        was = int(_read_number(self.offset_path + ".bot"))
        if was and was != bid:
            log("another bot behind the token (%s, was %s): its updates from its own start" % (bid, was))
            self.offset = 0
            _write_number(self.offset_path, 0)
            self.state["chats"] = []
        if was != bid:
            _write_number(self.offset_path + ".bot", bid)

    def set_member(self, member: str) -> None:
        """How the bot sits in the group — and so whether it hears every message: an admin is handed all of them; a
        member with privacy mode on only mentions, replies and commands («היי» never comes)."""
        self.state["member"] = member
        self.state["reads_all"] = (bool(self.me.get("can_read_all_group_messages"))
                                   or member in ("administrator", "creator")) if self.me else None

    def say_error(self, text: str) -> None:
        text = self.clean(text)
        if text != self.state.get("error"):
            log(text)
        self.state["error"] = text

    # ── one update ──────────────────────────────────────────────────────────────────────────────────────────
    def ours(self, chat: dict) -> bool:
        if self.chat_id:
            return str(chat.get("id")) == self.chat_id
        return bool(self.title) and (chat.get("title") or "") == self.title

    def seen(self, chat: dict) -> None:
        """The chats the bot is in, as it meets them — the screen offers them when the group is chosen."""
        if (chat.get("type") or "") not in ("group", "supergroup"):
            return
        rows = [c for c in self.state["chats"] if str(c.get("id")) != str(chat.get("id"))]
        rows.insert(0, {"id": chat.get("id"), "title": chat.get("title") or "", "at": iso(self.clock())})
        self.state["chats"] = rows[:20]

    def handle(self, r, u: dict) -> str:
        """One update → "moved" when the group moved to a new id (the caller stops the batch there), else ""."""
        for key, edited in (("message", False), ("edited_message", True)):
            msg = u.get(key)
            if not msg:
                continue
            chat = msg.get("chat") or {}
            self.seen(chat)
            if self.ours(chat) and msg.get("migrate_to_chat_id"):
                self.moved(msg["migrate_to_chat_id"])
                return "moved"
            if self.chat_id and str(msg.get("migrate_from_chat_id") or "") == self.chat_id:
                self.moved(chat.get("id"))
                return "moved"
            if not self.ours(chat):
                # another chat this office keeps a LINE with (AZG_LINE_CHATS, line_chats): its words are that line's,
                # never the group's — published for the line's own consumer, and nothing else here acts on them
                if str(chat.get("id")) in line_chats():
                    ev = line_event(msg)
                    if ev:
                        publish(r, *ev)
                        self.state["line_published"] = self.state.get("line_published", 0) + 1
                return ""                                # another chat's words never go on the office's stream
            learned = False
            if not self.chat_id and chat.get("id"):
                # a group chosen by its name: now its id is known — the office's choice takes it (raised on failure,
                # before anything moves), and every later step (the sender's echo, the relay) works by the id
                self.moved(chat["id"], why="known by its id")
                learned = True
            if self.since and float(msg.get("edit_date") or msg.get("date") or 0) < self.since:
                return "moved" if learned else ""        # heard already, before a switch from the account
            ev = event_of(msg, edited=edited)
            if ev:
                if not edited:
                    # before it is on the stream: the relay may read it the next moment, and asks for the quote by number
                    try:
                        keep_quoted(r, msg)
                    except Exception as e:  # noqa: BLE001 — a record that is refused never stops the message
                        if isinstance(e, OSError) and not str(e).startswith("redis refused"):
                            raise            # the connection is gone: nothing was published, the update is asked for again
                        log("msg %s: the message it replies to was not kept (%s)" % (msg.get("message_id"), str(e)[:160]))
                publish(r, *ev)
                self.state["published"] += 1
                try:
                    # every member of an album: only the first one's was kept, and the line that names three files gave
                    # two commands that found nothing (DGO-4518: a client was asked to send his sheets again)
                    for m in [msg] + (msg.get("album_rest") or []):
                        keep_file(r, m)
                except Exception as e:  # noqa: BLE001 — the message is on the stream; a refusal here never replays it
                    log("msg %s: its file id was not kept (%s)" % (msg.get("message_id"), str(e)[:160]))
                    self.r = None    # a write that timed out leaves its reply unread: the next update gets a fresh connection
                if not edited and self.on_message:
                    # after it is on the stream: a hand-on that breaks never loses the message (it only queues — DGO-2118)
                    try:
                        self.on_message(msg)
                    except Exception as e:  # noqa: BLE001
                        log("msg %s: not handed on (%s)" % (msg.get("message_id"), str(e)[:160]))
            # learned: the batch stops here and the rest is asked for again under the id — a basic group that became a
            # supergroup corrects itself by its own migration line, which comes after its last messages (the third round)
            return "moved" if learned else ""
        for key in ("callback_query", "my_chat_member"):
            if u.get(key):
                body = u[key]
                chat = body.get("chat") or (body.get("message") or {}).get("chat") or {}
                self.seen(chat)
                doc = update_of(key, body)
                if (key == "my_chat_member" and self.ours(chat) and doc.get("user_id")
                        and doc.get("user_id") == self.me.get("id")):
                    self.set_member(str(doc.get("new") or ""))     # added, made admin, removed — as it happens
                publish(r, "bot.update", "%s · %s" % (key, chat.get("title") or chat.get("id") or ""), doc)
                if key == "callback_query" and self.ours(chat) and str(body.get("data") or "").startswith(SEC_PREFIX):
                    # after it is on the stream (a redis that refused replays it, once); a hand-on that breaks is a line
                    # in the log, never a replay of what is published already
                    try:
                        self.on_sec(body)
                    except Exception as e:  # noqa: BLE001
                        log("a tap for the security app was not handed on (%s)" % str(e)[:160])
                if (key == "callback_query" and self.on_tap and self.ours(chat)
                        and str(body.get("data") or "").startswith(MODEL_PREFIX)):
                    try:
                        self.on_tap(body)
                    except Exception as e:  # noqa: BLE001
                        log("a tap under a refusal was not handed on (%s)" % str(e)[:160])
                return ""
        return ""

    def hand_sec(self, body: dict) -> None:
        """A tap on the security app's button, handed to it on a thread of its own (forward_sec): the poll goes on at
        once, and the state says how many were handed and the last refusal."""
        def go():
            why = forward_sec(body)
            if why:
                log("a tap for the security app was not taken: %s" % why)
            else:
                self.state["sec_handed"] = self.state.get("sec_handed", 0) + 1
            self.state["sec_error"] = why
        threading.Thread(target=go, daemon=True, name="sec-tap").start()

    def moved(self, new_id, why: str = "moved") -> None:
        """The group has a new id (it became a supergroup), or its id is now known (it was chosen by its name). The
        office's choice is written FIRST (on_moved: the settings, and the relay's run ends to start again with the id):
        a failure there is raised, so the poll keeps its offset before this update and the move is tried again — never
        a reader on the new id while the settings still say the old one (the second reader's second round)."""
        if self.on_moved:
            self.on_moved(new_id)
        log("the group %s: %s → %s" % (why, self.chat_id or self.title, new_id))
        self.chat_id = str(new_id)
        self.state["chat_id"] = self.chat_id

    # ── the poll ────────────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _merge_albums(ups: list) -> list:
        """The batch with each album's members folded into its first update (`message.album`), the rest dropped.

        Telegram has no «message with three photos»: an album (media group) is separate updates that share one
        `media_group_id`. The door was handed three and opened three sessions (msg 3381, DGO-2945). The album's own
        first message stays the event — its `message_id`, its `media` — and `album` lists every member's, so the line
        sent to the agent names each file and its own `./dgo telegram media` command."""
        out, by_group = [], {}
        for u in ups:
            msg = u.get("message") or {}
            gid = msg.get("media_group_id")
            if not gid:
                out.append(u)
                continue
            first = by_group.get(gid)
            if first is None:
                msg["album"] = [{"message_id": msg.get("message_id"), "media": media_of(msg)}]
                by_group[gid] = u
                out.append(u)
            else:
                first["message"]["album"].append({"message_id": msg.get("message_id"), "media": media_of(msg)})
                # the member itself, for `handle` to keep its file: `album` goes on the stream and holds no file id
                first["message"].setdefault("album_rest", []).append(msg)
        return out

    def poll_once(self) -> str:
        """One long poll → "ok", "moved" (the batch stopped at the group's new id), "idle" (nothing to poll with),
        "conflict" (another reader: waited out), "error"."""
        now = self.clock()
        if now < self.conflict_until:
            return "conflict"
        if not self.token or not self.me or now - self.token_at > TOKEN_AGAIN_S:
            if not self.hello():
                return "idle"
        try:
            ups = self.call("getUpdates", {"offset": self.offset, "timeout": POLL_S, "allowed_updates": ALLOWED},
                            timeout=POLL_S + 15) or []
        except TgError as e:
            if e.code == 409:
                self.say_error("another reader holds this bot (a webhook, or another app's poll) — one reader per "
                               "bot: %s" % e)
                self.conflict_at = self.clock()
                self.conflict_until = self.conflict_at + self.conflict_wait
                self.conflict_wait = min(self.conflict_wait * 2, CONFLICT_MAX_S)
                self.keep_conflict()
                self.state["conflict_until"] = iso(self.conflict_until)
                return "conflict"
            if e.code in (401, 404):
                self.me = {}                              # the token was changed or revoked: asked for again
            self.say_error("Telegram refused getUpdates (%s)" % e)
            return "error"
        except NET as e:
            self.say_error("Telegram did not answer the poll (%s)" % type(e).__name__)
            return "error"
        self.state.update(polled_at=iso(self.clock()), error="", conflict_until="")
        # the wait DECAYS — halved after each ten minutes without a 409 — never reset by one good poll: another reader
        # that waits longer than our 20 s poll would otherwise be fought every minute (the second reader, second round)
        if self.conflict_wait > CONFLICT_FIRST_S and self.clock() - self.conflict_at >= 600:
            self.conflict_wait = max(CONFLICT_FIRST_S, self.conflict_wait / 2)
            self.conflict_at = self.clock()
            self.keep_conflict()
        self.conflict_until = 0.0
        # an album's members ride on its first update, so the offset must pass every update of the batch — the ones
        # folded away included — or they are asked for again and published twice
        last_id = max((int(u.get("update_id", 0)) for u in ups), default=0)
        for u in self._merge_albums(ups):
            if self.r is None:
                self.r = self.redis_fn()
            said = self.handle(self.r, u)                 # raises when redis refuses: the offset stays before it
            self.offset = max(self.offset, last_id + 1) if self._folded_album(u, ups) else \
                max(self.offset, int(u.get("update_id", 0)) + 1)
            _write_number(self.offset_path, self.offset)
            if said == "moved":
                return "moved"                            # the rest is asked for again under the new id
        return "ok"

    @staticmethod
    def _folded_album(u: dict, ups: list) -> bool:
        """Whether this update stood for an album whose later members were dropped (their ids must be passed too)."""
        gid = (u.get("message") or {}).get("media_group_id")
        return bool(gid) and sum(1 for x in ups if (x.get("message") or {}).get("media_group_id") == gid) > 1

    def peek(self) -> str:
        """While the office has chosen no group yet (run.py, DGO-2790): who the bot is, and the groups it was added to —
        the setup card offers them — WITHOUT taking an update. No offset is sent, so Telegram keeps every update for the
        reader that starts once the group is chosen (the first «שלום» said in the group during the setup is answered,
        never swallowed by it), and nothing goes on the stream (a look repeated every few seconds would publish the
        same addition each time). The token is asked again every look while there is none — the card's «שמור» is
        seen within one look — and every PEEK_TOKEN_S while there is one. A 409 this bot's reader waits out is waited
        out here too. → "ok", "idle" (no token, or one Telegram refuses), "conflict", "error"."""
        self.peeking = True
        now = self.clock()
        if now < self.conflict_until:
            return "conflict"
        if not self.token or not self.me or now - self.token_at > PEEK_TOKEN_S:
            if not self.hello():
                return "idle"
        try:
            ups = self.call("getUpdates", {"timeout": 0, "allowed_updates": ALLOWED}) or []
        except TgError as e:
            if e.code in (401, 404):
                self.me = {}                              # revoked meanwhile: asked for again at the next look
            # 409 here is a webhook (a new poll always wins over an older one): the bot is used somewhere else
            self.say_error("another reader holds this bot (a webhook, or another office's poll) — one reader per bot: "
                           "%s" % e if e.code == 409 else "Telegram refused getUpdates (%s)" % e)
            return "error"
        except NET as e:
            self.say_error("Telegram did not answer the poll (%s)" % type(e).__name__)
            return "error"
        # each look sees the same held updates again: the groups are rebuilt from them, in order (an addition, then a
        # removal, is a group the bot is no longer in), on top of what earlier looks saw (a day's updates expire)
        groups = {str(c.get("id")): c for c in reversed(self.state["chats"])}
        for u in ups:
            body = u.get("my_chat_member") or u.get("message") or u.get("edited_message") or {}
            chat = body.get("chat") or {}
            if (chat.get("type") or "") not in ("group", "supergroup"):
                continue
            status = str(((u.get("my_chat_member") or {}).get("new_chat_member") or {}).get("status") or "")
            key = str(chat.get("id"))
            if status in ("left", "kicked"):
                groups.pop(key, None)
                continue
            was = groups.pop(key, {})
            groups[key] = {"id": chat.get("id"), "title": chat.get("title") or "",
                           "status": status or was.get("status") or "", "at": iso(self.clock())}
        self.state["chats"] = list(reversed(list(groups.values())))[:20]
        self.state.update(polled_at=iso(self.clock()), error="", peek=True)
        return "ok"

    def keep_conflict(self) -> None:
        tmp = self.conflict_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"until": self.conflict_until, "wait": self.conflict_wait, "at": self.conflict_at}, fh)
            os.replace(tmp, self.conflict_path)
        except OSError:
            pass

    def write_state(self) -> None:
        self.state["at"] = iso(self.clock())
        try:
            if self.r is None:
                self.r = self.redis_fn()
            self.r.cmd("SET", STATE_KEY, json.dumps(self.state, ensure_ascii=False), "EX", str(STATE_TTL_S))
        except Exception:  # noqa: BLE001 — the state is the screen's; the poll goes on
            self.r = None

    def run(self, stop: threading.Event) -> None:
        log("hearing %s through the office's bot" % (self.chat_id or "«%s»" % self.title))
        while not stop.is_set():
            try:
                said = self.poll_once()
            except Exception as e:  # noqa: BLE001 — redis gone, a refusal: the same updates are asked for again
                self.r = None
                self.say_error("the group's messages could not be put on the stream (%s) — asked again"
                               % self.clean(e)[:160])
                said = "error"
            self.write_state()
            if said == "conflict":
                wait = max(1.0, self.conflict_until - self.clock())
            else:
                wait = {"ok": 0, "moved": 0, "idle": 60, "error": 10}[said]
            # in slices, the state rewritten after each: a long wait is a reader that waits, never one that stopped
            while wait > 0 and not stop.is_set():
                if stop.wait(min(wait, SLICE_S)):
                    break
                wait -= SLICE_S
                self.write_state()
        self.write_state()
