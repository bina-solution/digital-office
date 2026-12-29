#!/usr/bin/env python3
"""voice — a recording sent to the office's group is transcribed by itself, and the transcript comes back as a reply
to it (DGO-2118, the owner's msg 825 of 2026-11-10: «כשאני שולח הקלטות כאלה תמיד להתמלל אותן עם הכלים שיש לנו»).

WHY. The office has its own transcriber (hear «שמע», the ivrit model) and its own bot in the group, but a recording
in the group reached Azaria as «[הודעה קולית]» and nothing more: the one recording that was transcribed (825, 97 MB)
was carried by hand — saved through the account, cut to audio, copied to the Dell, a job submitted, the text attached
to an item nine days later (data/dgo1785-notes.md). Nobody should carry it: the bot hears the recording, so the bot
can hand it on.

WHAT IT DOES, for each message of the group the bot hears (botsource.py → `offer`):
- a voice message, an audio file, a round video, a video, or a file that is audio or video → a job, queued here;
- one worker: the file from Telegram (getFile, then its bytes) streamed straight into the transcriber
  (`/v1/audio/transcriptions?async=true`, Hebrew) — never held in memory or on disk, the relay has 64 MB;
- the job is asked about every POLL_S until it ends; its text comes back as a reply to the recording (in parts of
  PART_MAX when it is long), through the bot's own voice (commands.Bot: echoed to the group's stream, so the desk
  and Azaria have it too);
- a recording over BOT_MAX is Telegram's limit for a bot, not ours: said once as the reply, with the way it is
  carried (through the account, DGO-1805) — never silence.

What it does not do yet (DGO-2118, said on the item): «פגישה» turning a recording into a meeting with its timeline,
and a recording heard through the owner's account (`group.source: account`) — that path has no bot to read it.
"""
import http.client
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import language

API = "https://api.telegram.org"
#: the office's transcriber, on the relay's own network (traefik-network); another office's through its link door
ASR = (os.environ.get("AZG_ASR_URL") or "http://hear:8987").rstrip("/")
#: the Bot API hands a bot a file of at most 20 MB (getFile); a bigger one is the account's to fetch (DGO-1805)
BOT_MAX = 20 * 1024 * 1024
#: the Bot API's fields that carry a recording, in the order botsource.MEDIA_FIELD reads them
FIELDS = ("voice", "video_note", "video", "audio", "document")
#: a name for a recording that came without one: the transcriber decodes by content, the name is for its log
EXT = {"voice": "ogg", "video_note": "mp4", "video": "mp4", "audio": "mp3", "document": "bin"}
#: what a person says into the phone and waits for is heard by the DGO's fast model (DGO-3843, DGO-4034): the big one took
#: 65 s of the Dell for 5 s of speech and 44 minutes for a message of 2:21, the fast one 2 s for 12 (2026-12-26), at 8.8%
#: word errors on voice notes beside 7.1%. A file he sends keeps the accurate one. A transcriber with no fast model on its
#: disk answers with its own
FAST = ("voice", "video_note")
CHUNK = 64 * 1024
POLL_S = 10
#: a job not ended in this long is given up and said (the transcriber's own limit is 6 h; a group's recording is not)
JOB_MAX_S = 3 * 3600
QUEUE_MAX = 16
#: a Telegram message is 4096 characters; the heading line and Bot.reply's own cut (4000) take the rest
PART_MAX = 3800
#: between the parts of a long transcript, and before a part is sent again (Telegram's 429 is said as None)
PART_GAP_S = 3
PART_AGAIN_S = 30
#: what a transcript's reply says, in the DGO's language (DGO-3486, msg 4834): a recording has no words to tell which
#: language its sender writes in, so the DGO's own
WORDS = {
    "he": {"head": "תמלול ההקלטה",
           "big": "%s: הקובץ %.0f MB, ובוט טלגרם יכול להוריד עד 20 MB — הקלטה גדולה יותר עוברת דרך החשבון (DGO-1805)",
           "failed": "%s: לא הצלחתי לתמלל אותה (%s)", "silent": "%s: לא נשמע בה דיבור"},
    "en": {"head": "The recording's transcript",
           "big": "%s: the file is %.0f MB, and a Telegram bot can download up to 20 MB — a bigger recording goes "
                  "through the account (DGO-1805)",
           "failed": "%s: I could not transcribe it (%s)", "silent": "%s: no speech was heard in it"},
}
#: a job the transcriber took, kept until its reply is out — in the relay's own store, beside its cursor — so a relay
#: that stops while it waits (a restart, a deploy, a worker that died) delivers it when it starts again. DGO-3043: msg
#: 3556's job completed on the transcriber at 23:11:59 on 12-06 and its transcript never reached the group.
PENDING = os.path.join(os.getenv("AZARIA_GROUP_DATA") or "/data", "relay", "voice-pending.json")


def log(msg: str) -> None:
    print("[voice] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def recording_of(msg: dict):
    """The recording a message carries — {field, file_id, size, name} — or None. A file counts when Telegram says
    it is audio or video; a photo, a sticker, a GIF never do."""
    if msg.get("animation"):                       # a GIF comes as a video/mp4 document too (the second reader)
        return None
    for field in FIELDS:
        m = msg.get(field)
        if not isinstance(m, dict) or not m.get("file_id"):
            continue
        mime = str(m.get("mime_type") or "")
        if field == "document" and not mime.startswith(("audio/", "video/")):
            return None
        name = str(m.get("file_name") or "") or "%s-%s.%s" % (field, msg.get("message_id"), EXT[field])
        return {"field": field, "file_id": str(m["file_id"]), "size": int(m.get("file_size") or 0), "name": name}
    return None


def parts(text: str, limit: int = PART_MAX) -> list:
    """The transcript cut for Telegram: at a line, else at a space, else hard — each part at most `limit`."""
    text, out = text.strip(), []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        out.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        out.append(text)
    return out


def speaker_of(msg: dict) -> str:
    """Whose voice a voice note is: its sender's, as the transcriber names a person ("tg:<id>") — it keeps, and learns
    from, only a person who agreed to that on its screen (DGO-4187). A forwarded note, and a file, may be anyone's."""
    if not (msg.get("voice") or msg.get("video_note")) or any(k.startswith("forward_") for k in msg):
        return ""
    sender = (msg.get("from") or {}).get("id")
    return "tg:%s" % sender if sender else ""


class Transcriber:
    def __init__(self, token_fn, reply_fn, asr: str = ASR, api: str = API, clock=time.time, sleep=time.sleep,
                 pending_path: str = PENDING):
        self.token_fn = token_fn                  # () -> the bot's token ("" = none)
        self.reply_fn = reply_fn                  # (chat_id, message_id, text) -> the reply's message id, or None
        self.asr, self.api, self.clock, self.sleep = asr.rstrip("/"), api.rstrip("/"), clock, sleep
        self.pending_path = pending_path
        self.q = queue.Queue(QUEUE_MAX)
        self.tok = ""

    def pending(self) -> dict:
        """job -> {chat_id, mid, at}: the jobs taken whose reply is not out yet."""
        try:
            with open(self.pending_path, encoding="utf-8") as f:
                return json.load(f) or {}
        except (OSError, ValueError):
            return {}

    def _pending(self, job: str, entry) -> None:
        """Keep a job (entry) or let it go (None). A store that cannot be written costs the resume, never the reply."""
        try:
            got = self.pending()
            if entry is None:
                got.pop(job, None)
            else:
                got[job] = entry
            os.makedirs(os.path.dirname(self.pending_path), exist_ok=True)
            tmp = self.pending_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(got, f)
            os.replace(tmp, self.pending_path)
        except OSError as e:
            log("job %s: the pending store was not written (%s)" % (job, e))

    def resume(self, stop=None) -> int:
        """Every job a stopped relay left waiting, delivered now, oldest first. How many."""
        n = 0
        for job, e in sorted(self.pending().items(), key=lambda kv: (kv[1] or {}).get("at") or 0):
            if stop is not None and stop.is_set():
                break
            log("msg %s: job %s resumed — the relay stopped while it waited" % ((e or {}).get("mid"), job))
            try:
                self.deliver((e or {}).get("chat_id"), (e or {}).get("mid"), job, self.clock())
            except Exception as ex:                # noqa: BLE001 — one job never ends the resume
                log("msg %s: resume broke (%s)" % ((e or {}).get("mid"), self.secret_out(str(ex))[:200]))
            n += 1
        return n

    def offer(self, msg: dict) -> str:
        """A message of the group → "queued" when it is a recording, "full" when the queue is, else "". Never waits:
        it runs on the bot's poll."""
        if (msg.get("from") or {}).get("is_bot"):
            return ""
        rec = recording_of(msg)
        if rec is None:
            return ""
        who = speaker_of(msg)
        if who:
            rec["speaker"], rec["speaker_name"] = who, str((msg.get("from") or {}).get("first_name") or "")
        try:
            self.q.put_nowait(((msg.get("chat") or {}).get("id"), msg.get("message_id"), rec))
        except queue.Full:
            log("msg %s: not transcribed — %d recordings are waiting already" % (msg.get("message_id"), QUEUE_MAX))
            return "full"
        return "queued"

    def run(self, stop: threading.Event) -> None:
        self.resume(stop)
        while not stop.is_set():
            try:
                chat_id, mid, rec = self.q.get(timeout=5)
            except queue.Empty:
                continue
            try:
                self.one(chat_id, mid, rec)
            except Exception as e:                 # noqa: BLE001 — one recording never ends the worker (ALIVE)
                log("msg %s: broke (%s)" % (mid, self.secret_out(str(e))[:200]))

    def one(self, chat_id, mid, rec: dict) -> str:
        """One recording, to its end: the transcript replied, or why not. The text said, for the log and the tests."""
        if rec["size"] > BOT_MAX:
            w = language.words(WORDS)
            said = w["big"] % (w["head"], rec["size"] / 1048576.0)
            self.reply_fn(chat_id, mid, said)
            log("msg %s: %d bytes, over the bot's 20 MB — said" % (mid, rec["size"]))
            return said
        started = self.clock()
        try:
            job = self.submit(rec)
        except Exception as e:                     # noqa: BLE001 — said in the group, without the token
            return self.failed(chat_id, mid, e)
        log("msg %s: job %s (%s, %d bytes)" % (mid, job, rec["field"], rec["size"]))
        self._pending(job, {"chat_id": chat_id, "mid": mid, "at": started})
        return self.deliver(chat_id, mid, job, started)

    def failed(self, chat_id, mid, e) -> str:
        why = self.secret_out(str(e))[:200]
        log("msg %s: not transcribed (%s)" % (mid, why))
        w = language.words(WORDS)
        said = w["failed"] % (w["head"], why)
        self.reply_fn(chat_id, mid, said)
        return said

    def deliver(self, chat_id, mid, job: str, started) -> str:
        """A taken job, to its end: the transcript replied, or why not — and then it is let go from the pending store."""
        try:
            text = self.wait(job)
        except Exception as e:                     # noqa: BLE001 — said in the group, without the token
            said = self.failed(chat_id, mid, e)
            self._pending(job, None)
            return said
        got, w = parts(text), language.words(WORDS)
        if not got:
            said = w["silent"] % w["head"]
            self.reply_fn(chat_id, mid, said)
            self._pending(job, None)
            return said
        lost = 0
        for i, part in enumerate(got):
            head = w["head"] if len(got) == 1 else "%s (%d/%d)" % (w["head"], i + 1, len(got))
            if i:
                self.sleep(PART_GAP_S)             # a bot may say ~20 messages a minute in a group
            if self.reply_fn(chat_id, mid, "%s:\n%s" % (head, part)) is None:
                self.sleep(PART_AGAIN_S)
                if self.reply_fn(chat_id, mid, "%s:\n%s" % (head, part)) is None:
                    lost += 1
        log("msg %s: transcribed in %.0f s, %d characters, %d part(s)%s" % (
            mid, self.clock() - started, len(text), len(got), ", %d NOT sent" % lost if lost else ""))
        self._pending(job, None)
        return "\n".join(got)

    def secret_out(self, text: str) -> str:
        return text.replace(self.tok, "***") if self.tok else text

    def submit(self, rec: dict) -> str:
        """The recording's bytes from Telegram straight into the transcriber; the job's id."""
        self.tok = self.token_fn() or ""
        if not self.tok:
            raise RuntimeError("the bot has no token in the vault")
        q = urllib.parse.urlencode({"file_id": rec["file_id"]})
        got = json.load(urllib.request.urlopen("%s/bot%s/getFile?%s" % (self.api, self.tok, q), timeout=30))
        f = (got or {}).get("result") or {}
        if not f.get("file_path"):
            raise RuntimeError("Telegram gave no file (%s)" % ((got or {}).get("description") or "getFile"))
        src = urllib.request.urlopen("%s/file/bot%s/%s" % (self.api, self.tok, f["file_path"]), timeout=60)
        try:
            length = int(src.headers.get("Content-Length") or f.get("file_size") or 0)
            if length <= 0:
                raise RuntimeError("Telegram did not say the file's size")
            b = uuid.uuid4().hex
            field = lambda k, v: ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (b, k, v))
            # the recording is heard in the DGO's language (DGO-3486): an English DGO's was transcribed as Hebrew
            head = (field("language", language.office()) + field("response_format", "json")
                    + (field("model", "fast") if rec["field"] in FAST else "")
                    + (field("speaker", rec["speaker"]) + field("speaker_name", rec["speaker_name"].replace("\r", " ")
                                                                .replace("\n", " ")) if rec.get("speaker") else "")
                    + '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
                      'Content-Type: application/octet-stream\r\n\r\n'
                    % (b, rec["name"].replace('"', "").replace("\r", "").replace("\n", ""))).encode("utf-8")
            tail = ("\r\n--%s--\r\n" % b).encode("ascii")
            u = urllib.parse.urlsplit(self.asr)
            conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(
                u.hostname, u.port, timeout=300)
            try:
                conn.putrequest("POST", (u.path or "") + "/v1/audio/transcriptions?async=true")
                conn.putheader("Content-Type", "multipart/form-data; boundary=" + b)
                conn.putheader("Content-Length", str(len(head) + length + len(tail)))
                conn.endheaders()
                conn.send(head)
                sent = 0
                while True:
                    chunk = src.read(CHUNK)
                    if not chunk:
                        break
                    sent += len(chunk)
                    if sent > length:
                        raise RuntimeError("Telegram sent more than it said (%d > %d bytes)" % (sent, length))
                    conn.send(chunk)
                if sent != length:
                    raise RuntimeError("Telegram sent %d of %d bytes" % (sent, length))
                conn.send(tail)
                resp = conn.getresponse()
                body = resp.read().decode("utf-8", "replace")
            finally:
                conn.close()
        finally:
            src.close()
        if resp.status not in (200, 202):
            raise RuntimeError("the transcriber answered %d: %s" % (resp.status, body[:120]))
        job = (json.loads(body) or {}).get("id")
        if not job:
            raise RuntimeError("the transcriber gave no job id")
        return str(job)

    def wait(self, job: str) -> str:
        """The job's text once it ended; raised when it failed or ran past JOB_MAX_S."""
        end = self.clock() + JOB_MAX_S
        while True:
            try:
                st = json.load(urllib.request.urlopen("%s/v1/audio/transcriptions/%s" % (self.asr, job), timeout=30))
                status = (st or {}).get("status")
                if status == "completed":
                    got = json.load(urllib.request.urlopen("%s/v1/audio/transcriptions/%s/json" % (self.asr, job),
                                                           timeout=60))
                    return str((got or {}).get("text") or "")
            except urllib.error.HTTPError as e:
                if e.code < 500:                   # 404: the transcriber no longer knows the job — asking again won't help
                    raise
                st, status = {}, "unanswered"
            except (OSError, ValueError, http.client.HTTPException):
                st, status = {}, "unanswered"      # a busy or restarting transcriber: asked again until the deadline
            if status in ("error", "cancelled"):
                err = (st or {}).get("error") or {}
                raise RuntimeError("the transcriber's job %s: %s" % (status, err.get("message") or err.get("code") or ""))
            if self.clock() >= end:
                raise RuntimeError("the job ran past %d hours" % (JOB_MAX_S // 3600))
            self.sleep(POLL_S)
