"""intake — what meet-telegram hears in the office's group, what it offers «פגישות», and what it keeps (DGO-2118).

THE OWNER'S WORDS (his video, msg 825): «a recording the owner sends is always transcribed by the office's tools, and when he
says it is a meeting it becomes a meeting with a timeline». The transcription is azaria-group's (relay/voice.py).
This file is the second half: «פגישה».

WHAT IT HEARS. The group's own stream, `dgo:flow:azaria-group` (message.new / message.edited, written by the group's
bot reader, apps/azaria-group/relay/botsource.py) — read from a cursor kept on disk, never a second poll of the bot.
A recording is a voice message, a round video, a video, an audio file, or a file Telegram says is audio or video. It
becomes a meeting when
  - its own caption says «פגישה» (also «הפגישה», «בפגישה»… — the word with its one-letter prefixes), or
  - a message that REPLIES to it says just that: «פגישה», «זו פגישה», «זאת פגישה».
…and only when the one who said it may command the group: the owner (GROUP_OWNER_IDS, his own account's `out`) or a
person the office named (azaria-group's access → people, read from its /api/settings) — the group's own rule
(apps/azaria-group/relay/commands.py `may_command`). Anyone else is noted on the tile, never answered.

WHAT IT KEEPS (the ledger, data/meet-telegram/state/ledger.json): the stream's cursor, and one row per recording made a
meeting: where it stands (ready → taken; too-big; refused with «פגישות»' reason), never Telegram's file id — that
stays in azaria-group's own key beside the token's readers, and is read again when «פגישות» asks for the bytes.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

STREAM = "dgo:flow:azaria-group"
FILE_KEY = "dgo:azaria-group:file:"            # «<prefix><chat_id>:<message_id>» → {file_id, kind, file_name?, mime_type?, file_size?}
SOURCE = "telegram"                            # «פגישות» names the meeting «telegram-<yymmdd-hhmm>» (apps/meet/jibri/pull.py)
BOT_MAX = 20 * 1024 * 1024
#: an event a door did not answer for is asked again — 1, 2, 4 … 60 s apart, ten times (about four minutes: a vault or
#: a redis restart), the stream held before it; only then is it left, and said
LATER_TRIES = 10
#: the group's answer, when Telegram or the vault did not take it: asked again this long after each failure, then left
TELL_AGAIN_S = (30, 120, 600, 1800, 3600, 7200)
RECENT_MAX = 500                              # recordings remembered, so a later «פגישה» knows when and by whom
MEDIA = {"voice", "video", "audio", "document"}
HEB = "֐-׿"
#: the word in a caption, with the one-letter prefixes Hebrew writes on it (ה ו ב ל מ ש כ, up to three: «ובפגישה»)
WORD = re.compile(r"(?<![%sA-Za-z])[והבלמשכ]{0,3}פגישה(?![%sA-Za-z])" % (HEB, HEB))
#: a reply that says the recording IS a meeting — the whole reply, not a word inside a question («מתי הפגישה?»)
SAYING = {"פגישה", "זו פגישה", "זאת פגישה", "זה פגישה", "זוהי פגישה", "זאתי פגישה", "פגישה זו", "פגישה זאת", "זו הייתה פגישה"}
EXT_BY_MIME = {"audio/ogg": "ogg", "audio/opus": "opus", "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/mp4": "m4a",
               "audio/x-m4a": "m4a", "audio/m4a": "m4a", "audio/aac": "aac", "audio/wav": "wav", "audio/x-wav": "wav",
               "audio/webm": "webm", "audio/amr": "amr", "audio/flac": "flac", "video/mp4": "mp4",
               "video/quicktime": "mov", "video/webm": "webm", "video/x-matroska": "mkv", "video/3gpp": "3gp"}
EXT_BY_KIND = {"voice": "ogg", "video": "mp4", "audio": "mp3", "document": "bin"}


class Later(Exception):
    """Nothing is wrong with the event — a door did not answer, or its file key is not written yet: asked again."""


def says_meeting_in_caption(text: str) -> bool:
    return bool(WORD.search(text or ""))


def says_meeting_in_reply(text: str) -> bool:
    words = re.sub(r"[^%sA-Za-z0-9 ]+" % HEB, " ", text or "")
    return " ".join(words.split()) in SAYING


def is_recording(meta: dict | None) -> bool:
    if not isinstance(meta, dict) or not meta.get("file_id"):
        return False
    kind, mime = str(meta.get("kind") or ""), str(meta.get("mime_type") or "")
    return kind in ("voice", "video", "audio") or (kind == "document" and mime.startswith(("audio/", "video/")))


def rec_id(chat_id, message_id) -> str:
    """The outbox id «פגישות» names it by: [A-Za-z0-9_-] only (meet-start refuses anything else)."""
    return "tg%s-%s" % (str(chat_id).lstrip("-"), int(message_id))


def take_name(message_id, meta: dict) -> str:
    ext = os.path.splitext(str(meta.get("file_name") or ""))[1].lstrip(".").lower()
    if not re.fullmatch(r"[a-z0-9]{1,5}", ext):
        ext = EXT_BY_MIME.get(str(meta.get("mime_type") or "").split(";")[0].strip().lower()) \
            or EXT_BY_KIND.get(str(meta.get("kind") or ""), "bin")
    return "telegram-%d.%s" % (int(message_id), ext)


def iso_of(eid: str) -> str:
    """A stream id's time (its milliseconds) as UTC, the way «פגישות» reads `start_time`."""
    try:
        ms = int(str(eid).split("-", 1)[0])
    except ValueError:
        ms = int(time.time() * 1000)
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def message_link(chat_id, message_id) -> str:
    """t.me's address of a message in a supergroup (-100…): for a person of the group, to find the recording."""
    s = str(chat_id)
    return "https://t.me/c/%s/%d" % (s[4:], int(message_id)) if s.startswith("-100") and s[4:].isdigit() else ""


class Ledger:
    def __init__(self, folder: str):
        self.path = os.path.join(folder, "ledger.json")
        self.lock = threading.RLock()
        self.set_aside = ""
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)
            if not isinstance(self.data, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            self.data = {}
        except (OSError, ValueError) as e:            # kept beside, never overwritten silently
            self.set_aside = "%s.broken-%d" % (self.path, int(time.time()))
            try:
                os.replace(self.path, self.set_aside)
            except OSError:
                pass
            print("meet-telegram: the ledger was not readable (%s) — set aside as %s" % (e, self.set_aside), flush=True)
            self.data = {}
        self.data.setdefault("cursor", "")
        self.data.setdefault("recordings", {})
        self.data.setdefault("recent", {})

    def save(self) -> None:
        with self.lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

    def all(self) -> list:
        with self.lock:
            return sorted((dict(r) for r in self.data["recordings"].values()), key=lambda r: r.get("asked_at") or "", reverse=True)

    def by_id(self, rid: str) -> dict | None:
        with self.lock:
            r = self.data["recordings"].get(rid)
            return dict(r) if r else None

    def put(self, r: dict) -> None:
        with self.lock:
            self.data["recordings"][r["id"]] = r
            self.save()

    def update(self, rid: str, **fields) -> dict | None:
        with self.lock:
            r = self.data["recordings"].get(rid)
            if not r:
                return None
            r.update(fields)
            self.save()
            return dict(r)

    def outbox_items(self) -> list:
        """What waits for «פגישות», in the words apps/meet/jibri/pull.py reads."""
        out = []
        for r in self.all():
            if r.get("state") != "ready":
                continue
            out.append({"id": r["id"], "take": r["take"], "files": [{"name": r["take"], "bytes": r["bytes"]}],
                        "start_time": r["start_time"], "source": SOURCE, "source_id": "%s:%s" % (r["chat_id"], r["message_id"]),
                        "title": r.get("title") or "", "host": r.get("sender") or "", "who": r.get("sender") or "",
                        "url": r.get("url") or "", "why": r.get("why") or ""})
        return out

    def taken(self, rid: str, session: str, file: str, room: str, link: str) -> dict | None:
        with self.lock:
            r = self.data["recordings"].get(rid)
            if not r:
                return None
            if r.get("state") != "taken":
                r.update(state="taken", taken_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), why="")
            r.update(session=session[:120], file=file[:200], room=room[:80], link=link[:500])
            self.save()
            return dict(r)

    def refused(self, rid: str, why: str) -> dict | None:
        return self.update(rid, why=(why or "")[:300], why_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    def remember(self, key: str, row: dict) -> None:
        with self.lock:
            recent = self.data["recent"]
            recent.pop(key, None)
            recent[key] = row
            while len(recent) > RECENT_MAX:
                recent.pop(next(iter(recent)))


class Intake:
    """One reader of the group's stream. Every door is passed in, so a test plays each one."""

    def __init__(self, ledger: Ledger, redis_fn, bot, may, publish=lambda kind, data: None, echo=lambda sent, chat: None):
        self.ledger, self.redis_fn, self.bot, self.may = ledger, redis_fn, bot, may
        self.publish, self.echo = publish, echo
        self.status = {"state": "starting", "read_at": "", "events": 0, "detail": ""}
        self._r = None
        self._tries: dict = {}
        self.wait_s = 1
        self._tell_lock = threading.Lock()

    # ── the stream ──────────────────────────────────────────────────────────────────────────────────────────────
    def redis(self):
        if self._r is None:
            self._r = self.redis_fn()
        return self._r

    def step(self, block_ms: int = 20000) -> int:
        """One read of the stream and the events in it. Returns how many were handled."""
        r = self.redis()
        cursor = self.ledger.data.get("cursor") or ""
        if not cursor:                                  # a first start begins NOW: the group's past is not turned into meetings
            last = r.xrevrange(STREAM, count=1) or []
            cursor = last[0][0] if last else "0-0"
            with self.ledger.lock:
                self.ledger.data["cursor"] = cursor
                self.ledger.save()
        # BLOCK 0 is «forever» to redis: a step asked not to wait passes no BLOCK at all
        got = r.xread({STREAM: cursor}, count=50, block=block_ms if block_ms > 0 else None) or []
        n = 0
        for _stream, rows in got:
            for eid, fields in rows:
                try:
                    self.handle(eid, fields)
                except Later as e:
                    tries = self._tries.get(eid, 0) + 1
                    self._tries[eid] = tries
                    if tries < LATER_TRIES:
                        self.wait_s = min(60, 2 ** (tries - 1))
                        self.status.update(detail="event %s: %s — asked again in %d s" % (eid, e, self.wait_s))
                        return n                            # the cursor stays before it
                    print("meet-telegram: event %s left after %d tries: %s" % (eid, tries, e), flush=True)
                except Exception as e:                      # noqa: BLE001 — one event never ends the reading
                    print("meet-telegram: event %s: %s: %s" % (eid, type(e).__name__, str(e)[:200]), flush=True)
                self._tries.pop(eid, None)
                with self.ledger.lock:
                    self.ledger.data["cursor"] = eid
                    self.ledger.save()
                n += 1
        self.status.update(state="reading", read_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           events=self.status["events"] + n, detail="")
        return n

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.step()
            except Exception as e:                          # noqa: BLE001 — redis away: said, and asked again
                self._r = None
                self.status.update(state="stream-unreachable", detail="%s: %s" % (type(e).__name__, str(e)[:160]))
                stop.wait(5)
            try:
                self.tell_pending()
            except Exception as e:                          # noqa: BLE001
                print("meet-telegram: telling: %s" % e, flush=True)
            stop.wait(self.wait_s if self._tries else 0.2)

    # ── one event ───────────────────────────────────────────────────────────────────────────────────────────────
    def handle(self, eid: str, fields: dict) -> str:
        kind = fields.get("type") or ""
        if kind not in ("message.new", "message.edited"):
            return ""
        try:
            data = json.loads(fields.get("data") or "{}")
        except ValueError:
            return ""
        chat, mid = data.get("chat_id"), data.get("message_id")
        if chat is None or not str(mid or "").isdigit():
            return ""
        text, media = str(data.get("text") or ""), data.get("media") if isinstance(data.get("media"), dict) else {}
        at = iso_of(eid)
        if media.get("kind") in MEDIA:
            key = "%s:%s" % (chat, mid)
            if kind == "message.new":
                self.ledger.remember(key, {"at": at, "sender": data.get("sender") or "", "text": text[:300],
                                           "chat": data.get("chat") or ""})
            if says_meeting_in_caption(text):
                return self.ask(chat, int(mid), data, "caption", at, own=True)
            return ""
        rep = data.get("reply_to")
        if kind == "message.new" and str(rep or "").isdigit() and says_meeting_in_reply(text):
            return self.ask(chat, int(rep), data, "reply", at, own=False)
        return ""

    def ask(self, chat, mid: int, said: dict, how: str, at: str, own: bool) -> str:
        rid = rec_id(chat, mid)
        if self.ledger.by_id(rid):
            return "already"
        if not self.may(said):
            with self.ledger.lock:
                self.ledger.data["not_allowed"] = {"at": at, "sender": said.get("sender") or "", "sender_id": said.get("sender_id"),
                                                   "message_id": said.get("message_id")}
                self.ledger.save()
            self.publish("telegram.meeting.not-allowed", {"id": rid, "sender": said.get("sender") or ""})
            return "not-allowed"
        try:
            raw = self.redis().get(FILE_KEY + "%s:%s" % (chat, mid))
        except Exception as e:                              # noqa: BLE001
            self._r = None
            raise Later("the group's file key was not read (%s)" % type(e).__name__)
        meta = json.loads(raw) if raw else None
        if meta is None and own:
            raise Later("the recording's file key is not written yet")   # botsource keeps it a moment after the event
        if not is_recording(meta):
            return "not-a-recording"
        size = int(meta.get("file_size") or 0)
        if not size:
            from tg import TgError
            try:
                size = self.bot.size(meta["file_id"])
            except TgError as e:
                if "too big" not in e.detail.lower():
                    raise Later(e.detail)
                size = BOT_MAX + 1
        rec = self.ledger.data["recent"].get("%s:%s" % (chat, mid)) or {}
        caption = (said.get("text") if own else rec.get("text")) or ""
        r = {"id": rid, "chat_id": chat, "message_id": mid, "how": how, "asked_at": at,
             "asked_by": said.get("sender") or "", "asked_by_id": said.get("sender_id"),
             "sender": (said.get("sender") if own else rec.get("sender")) or "",
             "start_time": rec.get("at") or at,          # the recording's own message; an edit or a reply came later
             "title": " ".join(caption.split())[:200] or "הקלטה מהקבוצה «%s»" % (said.get("chat") or rec.get("chat") or "")[:80],
             "kind": meta.get("kind"), "mime": meta.get("mime_type") or "", "bytes": size, "take": take_name(mid, meta),
             "url": message_link(chat, mid), "state": "ready" if size <= BOT_MAX else "too-big", "why": "",
             "told": None, "tell_tries": 0}
        self.ledger.put(r)
        self.publish("telegram.recording.offered" if r["state"] == "ready" else "telegram.recording.too-big",
                     {"id": rid, "topic": r["title"], "bytes": size})
        return r["state"]

    # ── what the group is told ──────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def words_for(r: dict) -> str:
        if r.get("state") == "too-big":
            return ("ההקלטה %.0f MB — בוט טלגרם מוריד עד 20 MB, ולכן היא לא נכנסת ל«פגישות» מכאן. "
                    "הקלטה גדולה יותר עוברת דרך החשבון (DGO-1805)." % (r.get("bytes", 0) / 1048576))
        where = r.get("link") or ("«%s»" % r["room"] if r.get("room") else "")
        return "📅 ההקלטה נכנסה ל«פגישות» כפגישה — התמלול, ציר הזמן והמשימה נבנים שם מעצמם%s" % (
            (":\n" + where) if r.get("link") else (" (%s)." % where if where else "."))

    def tell(self, r: dict) -> bool:
        """One reply in the group for this row — once: `told` holds the message Telegram gave it. The doors' thread
        (on «taken») and the reading loop (a retry) may both reach here: one at a time, and the row read again under
        the lock, so the same words never go out twice (the group's three copies of one reply, DGO-2810)."""
        with self._tell_lock:
            r = self.ledger.by_id(r["id"]) or {}
            return self._tell(r) if r else False

    def _tell(self, r: dict) -> bool:
        tries = int(r.get("tell_tries") or 0)
        if (r.get("told") or r.get("state") not in ("taken", "too-big") or tries > len(TELL_AGAIN_S)
                or time.time() < float(r.get("tell_next") or 0)):
            return False
        try:
            sent = self.bot.reply(r["chat_id"], r["message_id"], self.words_for(r))
        except Exception as e:                              # noqa: BLE001 — said on the tile
            why = str(getattr(e, "detail", e))[:300]
            if getattr(e, "state", "") == "telegram-timeout":
                # it went out and no answer came: it may be in the group — never sent a second time (DGO-2810)
                self.ledger.update(r["id"], told="unknown", tell_why=why + " — it may be in the group; not sent again")
                return False
            self.ledger.update(r["id"], tell_tries=tries + 1, tell_why=why,
                               tell_next=time.time() + TELL_AGAIN_S[min(tries, len(TELL_AGAIN_S) - 1)])
            return False
        self.ledger.update(r["id"], told=sent.get("message_id"), told_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), tell_why="")
        try:
            self.echo(sent, r["chat_id"])
        except Exception as e:                              # noqa: BLE001 — the message is sent; the echo is the desk's
            print("meet-telegram: the reply to %s was not echoed: %s" % (r["id"], e), flush=True)
        self.publish("telegram.meeting.told", {"id": r["id"], "message_id": sent.get("message_id")})
        return True

    def tell_pending(self) -> int:
        return sum(1 for r in self.ledger.all() if self.tell(r))
