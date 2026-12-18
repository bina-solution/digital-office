#!/usr/bin/env python3
#: say-group — post ONE message in the office's Telegram group as the BOT, and print its message_id
#:   ./dgo telegram say-group "<text>"            (or: … | ./dgo telegram say-group -   — text on stdin)
#:   ./dgo telegram say-group --chat "…" --chat-id -100… "<text>"
#:   ./dgo telegram say-group --attach <file> "<caption>"   — the file itself (.mp4 as a video, else a document)
#:   ./dgo telegram say-group --for <msg> "<text>"   — an ANSWER: a reply to his message number <msg>, recorded on
#:                                                       that request by the relay (apps/azaria-group/relay/desk.py)
#:   … --announce   — also put the posted message on azaria-group's stream (an office whose group is heard through its
#:                    own bot: the bot never hears itself; `./dgo azaria-group say` passes it there by itself)
#
# WHY IT EXISTS (DGO-1339). The group's answerer writes there AS THE BOT, never as the owner's account — and a
# bot token must never be typed, printed, put in a file or left on a command line. So the token is taken from
# the office's own vault into memory (`telegram_bot` instance, the one labelled «בוט טלגרם ראשי») and used in one
# HTTPS request. What comes back is the message number, which is the proof a person's reply landed.
#
# Environment: CONNECTIONS_URL (http://connections:8990) · TELEGRAM_URL (http://telegram:8984)
#              TELEGRAM_BOT_LABEL («בוט טלגרם ראשי»)
# Exit: 0 posted · 2 bad usage · 3 the vault or Telegram refused (its own words) · 4 no such chat in the office.
import argparse
import hashlib
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN = ""          # module-level only so an error cannot be formatted with it; never printed

#: THE SAME WORDS, SAID ONCE (DGO-2810). On 2026-12-03 at 14:12:04, 14:12:37 and 14:13:35 one reply went to the group
#: three times (msgs 2954–2956), twice under the same request: at load 40–56 the caller did not get its answer in time
#: and ran the verb again, and nothing here knew those words had gone out half a minute before. So a send is marked in
#: the office's redis by what it says and to which message: a second one within SAID_S answers with the first's
#: message id and sends nothing — `--again` sends all the same. It is marked «sent» only once Telegram took it (a send
#: that failed frees its mark, so it is free to be tried again at once), and one in flight holds its place for
#: SENDING_S at most. Only where the office's redis is declared (REDIS_HOST: the relay's container · REDIS_PASSWORD:
#: the hook, when it runs this beside the caller); anywhere else, and whenever redis does not answer within
#: ONCE_TIMEOUT_S, the verb speaks exactly as it always did. The chat in the mark is the chat's ID, so a run that was
#: given the group by its name and one given its id are the same words to the same place.
SAID = "dgo:desk:said:%s"
SAID_S = 600
SENDING_S = 120
ONCE_TIMEOUT_S = 3  # what the mark may cost a send, per question, where redis is declared and does not answer
SAY_REDIS = None    # a test's redis (a function → a connection); None = the office's own, when it is declared


class Once:
    """One send's mark: `begin` → ("go",) · ("said", its message id, seconds ago) · ("sending", seconds ago); then
    `sent(mid)` or `failed()`. Every step is best effort — a redis that does not answer never holds a message back.
    The mark of a send under way carries this run's own word, so a run never frees a mark another run took after
    its own ran out (a send that outlived SENDING_S)."""

    def __init__(self, chat, for_msg, text: str, attach: str = "", redis_fn=None, clock=time.time):
        self.redis_fn, self.clock, self.holding = redis_fn, clock, False
        self.mine = ""
        size = ""
        if attach:
            try:
                size = "%s:%d" % (os.path.basename(attach), os.path.getsize(attach))
            except OSError:
                size = os.path.basename(attach)
        what = "\x1f".join((str(chat or ""), str(for_msg or ""), text or "", size))
        self.key = SAID % hashlib.sha256(what.encode("utf-8")).hexdigest()[:40]

    def _do(self, *cmds):
        if self.redis_fn is None:
            return None
        r = None
        try:
            r = self.redis_fn()
            return [r.cmd(*c) for c in cmds]
        except Exception:                      # noqa: BLE001 — see the class: never the reason nothing is said
            return None
        finally:
            try:
                if r is not None:
                    r.close()
            except Exception:                  # noqa: BLE001
                pass

    def begin(self) -> tuple:
        now = self.clock()
        self.mine = "sending:%d:%s" % (now, os.urandom(4).hex())
        for _ in range(2):                     # a mark that ran out between the two questions is simply taken
            got = self._do(("SET", self.key, self.mine, "NX", "EX", SENDING_S))
            if got is None:
                return ("go",)
            if got[0] == "OK":
                self.holding = True
                return ("go",)
            was = (self._do(("GET", self.key)) or [None])[0]
            parts = str(was or "").split(":")
            if parts[0] == "sent" and len(parts) == 3 and parts[2].isdigit():
                return ("said", parts[1], max(0, int(now) - int(parts[2])))
            if parts[0] == "sending" and len(parts) in (2, 3) and parts[1].isdigit():
                return ("sending", max(0, int(now) - int(parts[1])))
        return ("go",)

    def sent(self, mid, res=None) -> None:
        """Telegram took it. `res` — Telegram's own result — is kept beside the mark for as long as the group's stream
        has not got this message (`told`): a run that ended between the two leaves it for the next one (`untold`)."""
        self.holding = False                   # whatever follows, these words are out: never freed for a second send
        cmds = [("SET", self.key, "sent:%s:%d" % (mid, self.clock()), "EX", SAID_S)]
        if res is not None:
            cmds.append(("SET", self.key + ":res", json.dumps(res, ensure_ascii=False), "EX", SAID_S))
        self._do(*cmds)

    def told(self) -> None:
        self._do(("DEL", self.key + ":res"))

    def untold(self):
        """Telegram's result of the send these words went out with, while the group's stream has not got it; else None."""
        raw = (self._do(("GET", self.key + ":res")) or [None])[0]
        try:
            res = json.loads(raw) if raw else None
        except ValueError:
            return None
        return res if isinstance(res, dict) else None

    def failed(self) -> None:
        if self.holding:
            self.holding = False
            if (self._do(("GET", self.key)) or [None])[0] == self.mine:        # still this run's own mark
                self._do(("DEL", self.key))


_ONCE = None        # the mark of the send under way (main frees it when that send did not go out)

#: THE GROUP NEVER GETS AN INTERNAL ADDRESS. Measured 2026-11-04 (the Mac king's correction of #134, which carried
#: `http://console.localhost:8080/#/m/project-pln/…`): a `.localhost` name is meaningless to the owner's phone and
#: a private address is the office's own plumbing. What a person may be given is the console he can actually open —
#: https://console.bina-solutions.digital-office.co.il/#/m/plane.hp-laptop/bina/projects/<proj>/issues/<uuid> (herd.yaml's
#: hub_console; the staging name before DGO-2013 still answers 308 there) — or, plainly,
#: the item number (DGO-1339). Refused here rather than remembered, because "#134 was fine" is how it happened.
INTERNAL = (
    #: one label or several (`forge.console.localhost`), and at the end of a sentence too
    (re.compile(r"(?<![\w.-])[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.localhost(?![\w-])"), "a .localhost name"),
    (re.compile(r"(?<![\w.-])localhost(?::\d{1,5})?(?![\w-])", re.I), "the loopback"),
    (re.compile(r"https?://[A-Za-z0-9_-]+:\d+"), "an address with a bare service name"),
    #: an address never ends inside a number, but it may end a sentence — «… 10.9.8.7.» is refused too
    (re.compile(r"(?<![\d.])(?:127\.\d{1,3}\.\d{1,3}\.\d{1,3}|0\.0\.0\.0)(?!\.?\d)"), "the loopback"),
    (re.compile(r"(?<![\d.])10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?!\.?\d)"), "a private address"),
    (re.compile(r"(?<![\d.])192\.168\.\d{1,3}\.\d{1,3}(?!\.?\d)"), "a private address"),
    (re.compile(r"(?<![\d.])172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(?!\.?\d)"), "a private address"),
    (re.compile(r"(?<![\d.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?!\.?\d)"), "a private address"),
    (re.compile(r"(?<![\d.])169\.254\.\d{1,3}\.\d{1,3}(?!\.?\d)"), "a link-local address"),
    #: IPv6: the loopback, unique-local (fc00::/7) and link-local (fe80::/10)
    (re.compile(r"(?<![\w:])(?:::1|f[cd][0-9a-f]{2}:[0-9a-f:]*|fe[89ab][0-9a-f]:[0-9a-f:]*)(?![\w:])", re.I),
     "a private address"),
    #: a bot's token is never said — internal() names it without showing it, so the refusal cannot leak it either
    (re.compile(r"(?<![\w:-])\d{8,10}:[A-Za-z0-9_-]{35}(?![\w-])"), "a bot token"),
    #: an office's own name as a host part AND a port (the git door, a linked office's service):
    #: `git-accounts.macbook:9004`. No port, no match — the console link the owner may be sent carries
    #: `plane.hp-laptop` in its own path and is not an address.
    (re.compile(r"(?<![\w.-])[A-Za-z0-9_][\w-]*\.(?:macbook|hp-laptop|portable-ubuntu|vps1|dell)(?=:\d{2,5})"),
     "an office's own hostname"),
)

#: NO EMOJI IN ANYTHING THE GROUP IS SENT (the owner, msg 3903: «אסור להשתמש באימוגים בשום מקום»). An hour after it,
#: the relay's own outage line still opened with ⚠️ (msg 3974, 02:26). Removed where the line leaves — here for the
#: CLI's words, commands.clean for every reply, tell_group and the reports for the relay's own — whoever wrote the
#: line, a template or the model. A Telegram reaction (desk.MARKS) is no text and is not touched. The same pattern as
#: apps/dashboard/group.py's (2f4f80576). Only a line that HAD an emoji changes: a table's spacing is its own.
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬅-⭕↩↪️‍⃣]")
_EMOJI_AND_ITS_SPACE = re.compile("(?:[\U0001F000-\U0001FAFF☀-➿⬅-⭕↩↪️‍⃣])+[ \t]?")


def no_emoji(text: str) -> str:
    """The line without its emoji and the one space each leaves behind; a line without one is as it was."""
    return "\n".join(_EMOJI_AND_ITS_SPACE.sub("", ln).rstrip(" \t") if EMOJI.search(ln) else ln
                     for ln in text.split("\n"))


def internal(text: str) -> str:
    """The first internal address in a would-be reply, as one sentence — "" when the text is clean."""
    for pattern, what in INTERNAL:
        hit = pattern.search(text or "")
        if hit:
            if what.endswith("token"):
                return "the text holds %s (not shown)" % what
            return "«%s» is %s" % (hit.group(0), what)
    return ""


# His rule, msg 3671 (2026-12-07): «באג חמור מאוד — לעולם אל תשלח לי קישור שלא עובד». internal() keeps the office's own
# addresses out; a PUBLIC link that does not work got through twice (a host that does not exist, msg 3740; a route of
# another office, msg 3671) — DGO-3068. Every link is asked before the group gets it. A sign-in page is a link that works:
# he is signed in, and the office's door answers a stranger with a redirect to it.
LINK = re.compile(r"https?://[^\s<>«»\"'`)\]]+")
LINK_MAX = 6                      # links asked per message (a list of sources is not checked to its end)


def probe(url: str, timeout: float = 8) -> str:
    """"" when the link answers, else why not, in words."""
    host = urllib.parse.urlsplit(url).hostname or ""
    try:
        socket.getaddrinfo(host, None)
    except OSError:
        return "«%s» does not resolve — no such host" % host
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers={"user-agent": "dgo-say-group link check"})
            with urllib.request.urlopen(req, timeout=timeout):
                return ""
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):         # there, and closed to a stranger or busy — it exists
                return ""
            if e.code == 405 and method == "HEAD":
                continue                          # a server that answers only GET
            return "%s answers %d" % (url, e.code)
        except (OSError, ValueError) as e:
            return "%s does not answer (%s)" % (url, str(e)[:80])
    return ""


def dead_link(text: str, ask=probe) -> str:
    """The first link in a would-be message that does not work, as one sentence — "" when every link answers."""
    seen = []
    for m in LINK.finditer(text or ""):
        url = m.group(0).rstrip(".,;:!?")
        if url not in seen:
            seen.append(url)
    for url in seen[:LINK_MAX]:
        why = ask(url)
        if why:
            return why
    return ""



def api(url: str, data=None, timeout: float = 40):
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"content-type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def bot_token(label: str) -> str:
    """One bot's token out of the vault, by the label the owner gave it. In memory, for one request."""
    vault = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
    try:
        rows = (api(vault + "/api/instances") or {}).get("instances") or []
    except (urllib.error.URLError, OSError, ValueError) as e:
        sys.exit("say-group: the vault did not answer (%s)" % e)
    cands = [r for r in rows if r.get("protocol") == "telegram_bot"]
    pick = next((r for r in cands if (r.get("label") or "").strip() == label), None)
    if pick is None and len(cands) == 1:
        pick = cands[0]
    # an office whose bot is declared in .env, not kept in its vault (relay_group.bot_token, msg 2252)
    if pick is None and len(os.environ.get("AZARIA_GROUP_BOT_TOKEN", "").strip()) >= 20:
        return os.environ["AZARIA_GROUP_BOT_TOKEN"].strip()
    if pick is None:
        sys.exit("say-group: no bot token labelled «%s» in the vault (have: %s)"
                 % (label, ", ".join((r.get("label") or r.get("id")) for r in cands) or "none"))
    try:
        secret = (api(vault + "/api/instances/%s/secret" % pick["id"]) or {}).get("secret") or {}
    except (urllib.error.URLError, OSError, ValueError) as e:
        sys.exit("say-group: the vault refused the token of «%s» (%s)" % (label, e))
    tok = (secret.get("token") or "").strip()
    if len(tok) < 20:
        sys.exit("say-group: the vault's «%s» holds no token" % label)
    return tok


def chat_id_of(title: str, explicit: str) -> str:
    if explicit:
        return explicit
    url = os.environ.get("TELEGRAM_URL", "http://telegram:8984").rstrip("/") + "/api/status"
    try:
        status = api(url)
    except (urllib.error.URLError, OSError, ValueError) as e:
        sys.exit("say-group: the telegram app did not answer (%s); pass --chat-id" % e)
    watched = [w for w in (status.get("watched") or []) if (w.get("title") or "") == title]
    if not watched:
        sys.exit("say-group: the office watches no chat called «%s»" % title)
    # A group that became a supergroup keeps BOTH ids watched for their history; the live one is the supergroup.
    # The supergroup's id is the NEGATIVE of the old one with -100 in front (`-1234567890` -> `-1001234567890`),
    # so a numeric max picks the DEAD id and Telegram answers «group chat was upgraded» (measured 2026-11-06).
    # The prefix is the signal, not the magnitude.
    supers = [w for w in watched if str(w.get("id", "")).startswith("-100")]
    chosen = (supers or watched)[-1]
    # A title can stay on the DEAD id alone: the supergroup was renamed after the move («Bina Solutions Main» →
    # «בינה פתרונות ראשי», measured 2026-11-20), so no -100 id carries it. The app records where it went.
    return str(chosen.get("migrated_to") or chosen["id"])


#: Telegram's own limit for a bot upload: 50 MB, and nothing here may pretend otherwise — a bigger file is
#: refused with the number instead of failing halfway through the upload.
BOT_UPLOAD_LIMIT = 50 * 1024 * 1024
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
#: An image is sent as a PHOTO, seen in place on his phone (the owner, msg 79 in «דוגמה פיתוח», 2026-11-26:
#: «תמונות כן תשלח פה רק מסמכים תשלח קישור») — inside Telegram's own photo limits (10 MB; width + height ≤ 10000;
#: one side at most 20 times the other). Outside them, or a PNG whose size cannot be read, it goes as a file.
#: Only PNG — what every office screenshot is, and the one format whose size is read here; a JPEG or WebP is not
#: measured, and a tall one sent as a photo would be refused where a file goes through (second reader, 2026-11-28).
PHOTO_EXT = {".png"}
PHOTO_LIMIT = 10 * 1024 * 1024


def upload_kind(name: str, size: int, head: bytes = b"") -> str:
    """«video», «photo» or «document» — what one file is sent as. `head` is the file's first bytes (a PNG's
    width and height are in its first 24)."""
    ext = os.path.splitext(name)[1].lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext not in PHOTO_EXT or size > PHOTO_LIMIT:
        return "document"
    if ext == ".png":
        if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
            return "document"
        w, h = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
        if not w or not h or w + h > 10000 or max(w, h) > 20 * min(w, h):
            return "document"
    return "photo"


#: The request's cost under its answer (DGO-3507, msg 5002: «אני רוצה לדעת בדיוק איך זה התבזבז… ברמת ההודעות»): what
#: the relay keeps on the request's record (relay_group.attach_costs → rec["cost"], costs.py) — «$0.14», or that it
#: ran through Claude's subscription. Nothing when the record has no cost yet, and never a second time in one text.
COST_WORDS = {"he": "עלות עד כה: ", "en": "Cost so far: "}
#: …and, when the item that holds the request holds others too, what all of them cost together — the cumulative cost
#: of the task he asked for (msg 5002: «העלות המצטברת למשימה»)
ITEM_WORDS = {"he": "בכל {item}: ", "en": "all of {item}: "}


def item_total(records, item: str) -> str:
    """What every request the item holds has cost, said as the cost line says it (costs.words: $, on Claude the work
    at API list prices and its share of the subscription, or «through Claude»); "" unless two or more of them have
    spent something (one alone: the line already says it)."""
    import costs                           # beside this file: the one place the cost line is worded
    via = costs.via_words()["claude"]
    spent = [c for c in ((x.get("cost") or {}) for x in records if item and x.get("holder") == item)
             if isinstance(c, dict) and (c.get("usd") or c.get("api_usd") or c.get("via")
                                         or via in str(c.get("text") or ""))]
    if len(spent) < 2:
        return ""
    whole = {"usd": sum(float(c.get("usd") or 0) for c in spent)}
    api = [c for c in spent if c.get("api_usd")]
    if api:                                # on Claude (DGO-3630): the share only when every one of them has its own
        whole["api_usd"] = sum(float(c["api_usd"]) for c in api)
        if all(c.get("sub_usd") is not None for c in api):
            whole["sub_usd"] = sum(float(c["sub_usd"]) for c in api)
        whole["plan"] = next((c["plan"] for c in reversed(api) if isinstance(c.get("plan"), dict)), None)
    elif any(c.get("via") or via in str(c.get("text") or "") for c in spent):
        whole["via"] = "claude"
    return costs.words(whole)


def with_cost(text: str, chat, for_msg, limit: int) -> str:
    if not for_msg or not chat:
        return text
    dial = _once_redis()                   # the guard's own way in: none where no redis is declared, 3 s at most —
    if dial is None:                       # never a longer wait than the guard's, which would let a resend through
        return text
    r = None
    try:
        import desk                        # beside this file, as said_on_stream imports it
        import language
        r = dial()
        rec = desk.load(r, chat, for_msg) or {}
        said = str((rec.get("cost") or {}).get("text") or "").strip()
        if not said or said in text:
            return text
        out = text.rstrip() + "\n\n" + language.words(COST_WORDS) + said
        try:                               # the item's total is extra: it never costs the request its own line
            whole = item_total(desk.all_records(r), str(rec.get("holder") or ""))
            longer = out + " · " + language.words(ITEM_WORDS).format(item=rec.get("holder")) + whole
            if whole and whole != said and len(longer) <= limit:
                out = longer
        except Exception:                  # noqa: BLE001
            pass
        return out if len(out) <= limit else text
    except Exception:                      # noqa: BLE001 — a cost line never stops an answer
        return text
    finally:
        try:
            if r is not None and hasattr(r, "close"):
                r.close()
        except Exception:                  # noqa: BLE001
            pass


def reply_to(message_id: str) -> dict:
    """An answer is a REPLY to the message it answers (DGO-1352): in the group he sees which message of his it
    answers, and the relay, seeing the bot's reply on the stream, records it on that request. Sent even if the
    message is gone, so an answer is never lost to a deleted question."""
    return {"message_id": int(message_id), "allow_sending_without_reply": True}


def post_file(tok: str, chat: str, path: str, caption: str, for_msg: str = "") -> dict:
    """ONE upload as the bot: `sendVideo` for a video, `sendPhoto` for an image (upload_kind), `sendDocument`
    for anything else.

    Why it is here (DGO-1338): the owner was promised the office's tutorial videos and the only way to hand
    him one was this file sitting in drive — the bot could write text, and the app's own `/api/send` writes
    as HIS account, which is not what the group's answerer does. One request, the token in memory only.
    """
    size = os.path.getsize(path)
    if size > BOT_UPLOAD_LIMIT:
        sys.exit("say-group: %s is %.1f MB — a bot uploads up to 50 MB (put it in drive and send the link)"
                 % (os.path.basename(path), size / 1048576.0))
    name = os.path.basename(path)
    edge = "dgo" + os.urandom(12).hex()
    with open(path, "rb") as f:
        blob = f.read()
    kind = upload_kind(name, size, blob[:24])
    parts = [(f'--{edge}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n').encode("utf-8")]
    if caption:
        parts.append((f'--{edge}\r\nContent-Disposition: form-data; name="caption"\r\n\r\n'
                      f"{caption[:1024]}\r\n").encode("utf-8"))
    if for_msg:
        parts.append((f'--{edge}\r\nContent-Disposition: form-data; name="reply_parameters"\r\n\r\n'
                      f"{json.dumps(reply_to(for_msg))}\r\n").encode("utf-8"))
    parts.append((f'--{edge}\r\nContent-Disposition: form-data; name="{kind}"; filename="{name}"\r\n'
                  f"Content-Type: application/octet-stream\r\n\r\n").encode("utf-8"))
    parts.append(blob)
    parts.append(f"\r\n--{edge}--\r\n".encode("utf-8"))
    method = {"video": "sendVideo", "photo": "sendPhoto"}.get(kind, "sendDocument")
    url = "https://api.telegram.org/bot%s/%s" % (tok, method)
    req = urllib.request.Request(url, data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % edge})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            answer = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        why = payload.get("description") or ""
        # same migration as the text path: a supergroup's live id arrives in the refusal, and the multipart
        # body carries the chat id, so it is rebuilt — never re-sent to the dead chat (2026-11-06).
        migrate = (payload.get("parameters") or {}).get("migrate_to_chat_id")
        if migrate:
            moved = b"".join(parts).replace(
                ('name="chat_id"\r\n\r\n%s\r\n' % chat).encode("utf-8"),
                ('name="chat_id"\r\n\r\n%s\r\n' % migrate).encode("utf-8"))
            try:
                with urllib.request.urlopen(urllib.request.Request(
                        url, data=moved, method="POST",
                        headers={"Content-Type": "multipart/form-data; boundary=%s" % edge}), timeout=300) as resp:
                    answer = json.loads(resp.read().decode("utf-8", "replace"))
                chat = str(migrate)
            except (urllib.error.URLError, OSError, ValueError) as again:
                sys.exit("say-group: Telegram moved this chat to %s and would not take the file there (%s)"
                         % (migrate, str(again).replace(tok, "***")))
        else:
            sys.exit("say-group: Telegram refused (%s) %s" % (e.code, why.replace(tok, "***")))
    except (urllib.error.URLError, OSError) as e:
        sys.exit("say-group: Telegram did not answer (%s)" % str(e).replace(tok, "***"))
    if not answer.get("ok"):
        sys.exit("say-group: Telegram refused (%s)" % (answer.get("description") or "").replace(tok, "***"))
    return answer.get("result") or {}


def announce(res: dict) -> str:
    """Where the group is heard through the office's own bot (azaria-group's `group.source: bot`, azg-201), Telegram never
    hands the bot its own messages: the relay would never see this answer, and the request it answers would stay open
    on the desk. So the message Telegram took is put on the app's stream here, as the account would have shown it
    (botsource.echo) — only when it went to the office's group (group_id): a post to
    another chat is nobody's business on that stream. "" when it is there or need not be, else why not — the message
    itself was posted either way."""
    try:
        import botsource                   # beside this file
        import desk                        # …and the desk's redis (REDIS_HOST / REDIS_PASSWORD), as `desk` uses it
        return botsource.echo(res, group_id(), redis_fn=desk._redis)
    except Exception as e:  # noqa: BLE001 — said by the caller; never a failed post
        return (str(e) or type(e).__name__)[:160]


def group_id() -> str:
    """The office's group, for announce: the hook's AZARIA_GROUP_CHAT_ID, else the app's own settings where this runs
    beside them (the relay's container, /app/server). A session with no checkout of the office posts with `docker exec
    azaria-group-relay … say_group.py --announce`, past the hook: on Examplen every answer it gave (msgs 9–31, 2026-12-03) was
    posted and never put on the stream, so the relay and the page never saw one (msg 2960, DGO-2790)."""
    gid = os.environ.get("AZARIA_GROUP_CHAT_ID", "").strip()
    if gid:
        return gid
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
        import server                      # the app's ONE reader of its settings (run.py reads them so too)
        return str((server.load_settings().get("group") or {}).get("chat_id") or "")
    except Exception:  # noqa: BLE001 — no settings here: announce says why (botsource.echo)
        return ""


def said_on_stream(args, res: dict) -> None:
    """--announce: the posted message goes on the group's stream; once it is there the mark holds nothing more to
    tell (Once.told), and until then a later run with the same words tells it (Once.untold)."""
    if not args.announce:
        return
    why = announce(res)
    if why:
        print("say-group: posted, but not put on the group's stream (%s) — the desk will not see this answer"
              % why, file=sys.stderr)
    elif _ONCE is not None:
        _ONCE.told()


RLM = chr(0x200F)                   # RIGHT-TO-LEFT MARK, written by its number: invisible in the source otherwise
LRM = chr(0x200E)                   # …and its left-to-right twin: an English DGO's own lines open with it (DGO-3486)
HEBREW = re.compile(r"[֐-׿]")
LATIN = re.compile(r"[A-Za-z]")
BOLD_LINE = re.compile(r"^\*\*(.+?)\*\*$")
FENCE = re.compile(r"^\s*```")
#: an item's console address, as the office writes it — the Plane tile's browse route or the console's /go/ door — and
#: the bare ref of an item (DGO-3588, EXF-12): the owner, msg 5535, «תפסיק לשלוח קישורים בצורה הזאת … שיראו רק DGO-3588
#: והקישור מוטמע בפנים» (DGO-3591)
ITEM_URL = re.compile(r"(https?://[^\s/]+)/(?:#/m/[^\s/]+/[^\s/]+/browse/|go/)([A-Z][A-Z0-9]{0,9}-\d{1,6})/?"
                      r"(?:\?[\w=&%.-]*[\w=&%-])?(?![\w/-]|\.\w)")        # a full stop after it ends the sentence
ITEM_REF = re.compile(r"(?<![\w/.])([A-Z][A-Z0-9]{0,9}-\d{1,6})(?![\w/-])")   # «ו-DGO-3520» links too
#: `[label](address)` as a model writes it: the label is said, the address goes inside it — never «[DGO-7](DGO-7)»
MD_LINK = re.compile(r"\[([^\]\n]{1,80})\]\((https?://[^\s)]+)\)")


def utf16(s: str) -> int:
    """Telegram counts an entity's offset and length in UTF-16 code units (an emoji is two)."""
    return len(s.encode("utf-16-le")) // 2



#: `![alt](/path/to/shot.png)` written into a message — the owner's msg 3400 («הבאג שלא צירף באמת תמונה»): the markdown
#: went out as literal text, so his phone showed `![log4n4.png](/tmp//login4.png)` and no picture. A message that carries
#: an image FILE carries the image.
MD_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(([^)\n]+)\)")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def take_images(text: str) -> tuple:
    """(text without the image syntax, [(path, alt), …]) — every `![alt](path)` whose path is a readable image file.

    A path that is not one is left IN the text: `phone_text` and the group are not the place to decide that a file the
    agent meant to show does not exist — but the message is then said with a path the person cannot open, so the caller
    refuses it in its own words (never a silent rewrite).
    """
    found = []

    def one(m):
        alt, path = m.group(1).strip(), m.group(2).strip()
        candidate = path[7:] if path.startswith("file://") else path
        if candidate.lower().endswith(IMAGE_EXT) and os.path.isfile(candidate):
            found.append((candidate, alt))
            return ""
        return m.group(0)
    return MD_IMAGE.sub(one, text), found



def item_links(body: str, base: str, keys=()):
    """(the line with every item address said as its ref, [(offset, length, url)] in UTF-16 units). A console address
    of an item becomes «DGO-3588», linked to that same address (a `[label](address)` keeps its label); a bare ref links
    to `base`/go/<ref> when the message named a console (base) and its project key is one of the message's own
    addresses (`keys`) — so «UTF-8» or «SHA-256» stay words."""
    out, links, pos = [], [], 0
    hits = []
    for m in MD_LINK.finditer(body):
        if ITEM_URL.fullmatch(m.group(2)):
            hits.append((m.start(), m.end(), m.group(1), m.group(2)))
    for m in ITEM_URL.finditer(body):
        if not any(s <= m.start() < e for s, e, _, _ in hits):
            hits.append((m.start(), m.end(), m.group(2), m.group(0)))
    for start, end, label, url in sorted(hits):
        out.append(body[pos:start])
        at = utf16("".join(out))
        out.append(label)
        links.append((at, utf16(label), url))
        pos = end
    out.append(body[pos:])
    said = "".join(out)
    if not base:
        return said, links
    for m in ITEM_REF.finditer(said):
        if m.group(1).rsplit("-", 1)[0] not in keys:
            continue                               # not one of this office's project keys: a word, not an item
        a, n = utf16(said[:m.start()]), utf16(m.group(1))
        if any(a < s + ln and s < a + n for s, ln, _ in links):
            continue                               # the ref an address became is linked already
        links.append((a, n, "%s/go/%s" % (base, m.group(1))))
    return said, sorted(links)


def phone_text(text: str):
    """The message as a phone shows it right → (text, entities). The owner, msg 1943, on a list sent as plain text:
    «זה לא נראה טוב ולא ברור» — Telegram lays out each line by its FIRST strong character, so a Hebrew line that
    starts with «EXU-25», a number or an emoji ran left-to-right: the item number jumped to the left, the arrows
    pointed the wrong way. In a Hebrew message every line now starts with a right-to-left mark, as the office's own
    reports already write (reports.py). A line written `**כותרת**` is sent bold, as an entity (no parse mode, so a «<»
    or «&» in a message is never markup). A block between two ``` lines is sent as ONE `pre` (monospace) entity, with
    no right-to-left mark and without the fences themselves — the owner, msg 3375: a calculation block written that
    way arrived as literal backticks with its numbers scrambled in the RTL line, «הפירמוט לא יצא טוב». An item's
    console address is said as its ref with the address inside it (a `text_link`), and the message's other refs link
    to the same console (item_links; msg 5535, DGO-3591). Anything else is sent as it was written."""
    shown = ITEM_URL.sub(lambda m: m.group(2), text)          # the language of what is SHOWN: an address is a ref now
    hebrew = len(HEBREW.findall(shown)) >= max(1, len(LATIN.findall(shown)))
    first = ITEM_URL.search(text)
    base = first.group(1) if first else ""
    keys = {m.group(2).rsplit("-", 1)[0] for m in ITEM_URL.finditer(text)}
    out, entities, at = [], [], 0
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if FENCE.match(line):
            block = []
            i += 1
            while i < len(lines) and not FENCE.match(lines[i]):
                block.append(lines[i].rstrip())
                i += 1
            i += 1                                 # the closing fence (an unclosed one simply runs to the end)
            while block and not block[-1].strip():
                block.pop()
            while block and not block[0].strip():
                block.pop(0)
            if not block:
                continue                           # an empty block says nothing: no line, no entity
            body = "\n".join(block)
            entities.append({"type": "pre", "offset": at, "length": utf16(body)})
            out.append(body)
            at += utf16(body) + 1                  # the newline
            continue
        stripped = line.strip()
        # a direction mark before «**…**» (route.opening puts one before every message) is no reason to send the stars:
        # the mark stays in front, the bold is the words (DGO-3544)
        mark = stripped[:1] if stripped[:1] in (RLM, LRM) else ""
        bold = BOLD_LINE.match(stripped[len(mark):])
        body = mark + bold.group(1).strip() if bold else line.rstrip()
        body, links = item_links(body, base, keys)
        lead = RLM if hebrew and body and not body.startswith((RLM, LRM)) else ""    # a marked line keeps its own
        for off, n, url in links:
            entities.append({"type": "text_link", "offset": at + utf16(lead) + off, "length": n, "url": url})
        if bold:
            entities.append({"type": "bold", "offset": at + utf16(lead) + utf16(mark), "length": utf16(body) - utf16(mark)})
        piece = lead + body
        out.append(piece)
        at += utf16(piece) + 1                     # the newline
        i += 1
    return "\n".join(out), entities


def bot_call(tok: str, method: str, payload: dict) -> dict:
    """One Bot API call; Telegram's own words on a refusal, with the token stripped (it is in the URL)."""
    req = urllib.request.Request("https://api.telegram.org/bot%s/%s" % (tok, method),
                                 data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
                                 headers={"content-type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8", "replace"))
        except ValueError:
            return {"ok": False, "description": "HTTP %s" % e.code}
    except (urllib.error.URLError, OSError) as e:
        return {"ok": False, "description": str(e).replace(tok, "***")}


def pin(tok: str, chat: str, mid) -> None:
    """Pin message `mid`, silently. A refusal is said and the post stands: the bot may lack «pin» in the group."""
    got = bot_call(tok, "pinChatMessage", {"chat_id": chat, "message_id": int(mid), "disable_notification": True})
    if not got.get("ok"):
        print("say-group: posted, but not pinned — Telegram: %s" % (got.get("description") or "").replace(tok, "***"),
              file=sys.stderr)


def edit(tok: str, chat: str, which: str, text: str, also_pin: bool, quiet: bool) -> int:
    """Rewrite the group's pinned message in place — the board of msg 2348, and the one message ever rewritten (msg
    3844). It is read from Telegram itself (getChat), so no file here can point at a message no longer pinned."""
    if which != "pinned":
        sys.exit("say-group: only the pinned board is rewritten (msg 3844) — `--edit pinned`")
    got = bot_call(tok, "getChat", {"chat_id": chat})
    which = str(((got.get("result") or {}).get("pinned_message") or {}).get("message_id") or "")
    if not which:
        sys.exit("say-group: the group has no pinned message to edit — send it with --pin first")
    if len(text) > 4000:
        sys.exit("say-group: %d chars — Telegram's limit is 4000" % len(text))
    text, entities = phone_text(text)
    msg = {"chat_id": chat, "message_id": int(which), "text": text, "link_preview_options": {"is_disabled": True}}
    if entities:
        msg["entities"] = entities
    got = bot_call(tok, "editMessageText", msg)
    # the same text again is no failure: the message already says it
    if not got.get("ok") and "not modified" not in (got.get("description") or ""):
        sys.exit("say-group: Telegram refused the edit (%s)" % (got.get("description") or "").replace(tok, "***"))
    if also_pin:
        pin(tok, chat, which)
    print(which if quiet else "edited message_id %s in %s (%d chars)" % (which, chat, len(text)))
    gone = board_left_off(text, chat)
    if gone:
        print("say-group: %d request(s) wait on him (desk block) and have no point on the board — neither the link "
              "their block names nor an item they hold is in it. Add the point, or know it is left off (the board "
              "holds five or six, msg 2348):\n%s" % (len(gone), "\n".join(
                  "  msg %s: «%s»" % (rec.get("message_id"), str((rec.get("blocked") or {}).get("needs") or "")[:120])
                  for rec in gone)), file=sys.stderr)
    return 0


BOARD_URL = re.compile(r"https?://[^\s«»()<>\"']+")


def left_off(board: str, records: list, chat, t: float = None) -> list:
    """The requests of this chat that wait on him (desk.waits_on_him) with no point on the board: neither a link their
    block names nor an item they carry appears in its text. The board is free text rewritten by hand, and nothing
    compared it with the desk: on 2026-12-17 00:2x it lost EXW's sign-in while msg 4675 still waited on it, and a
    lane was opened on that request three days later (DGO-3556)."""
    import desk                        # beside this file (as announce)
    out = []
    for rec in records:
        if str(rec.get("chat_id")) != str(chat) or not desk.waits_on_him(rec, t):
            continue
        needs = str((rec.get("blocked") or {}).get("needs") or "")
        if any(u.rstrip(".,;:") in board for u in BOARD_URL.findall(needs)):
            continue
        # «ב-DGO-2868» and «dgo-2868» are its point; «XDGO-286» and «DGO-2868» are not DGO-286's
        if any(re.search(r"(?<![A-Za-z0-9_])%s(?!\d)" % re.escape(ref), board, re.IGNORECASE)
               for ref in desk.refs(rec.get("items"))):
            continue
        out.append(rec)
    return out


def board_left_off(board: str, chat) -> list:
    """left_off against the office's desk, where its redis is declared — best effort: a desk that does not answer is
    no warning and never a failed edit."""
    dial = _once_redis()
    if dial is None:
        return []
    r = None
    try:
        import desk
        r = dial()
        return left_off(board, desk.all_records(r), chat)
    except Exception:                  # noqa: BLE001 — the board was edited; this only reads beside it
        return []
    finally:
        try:
            if r is not None:
                r.close()
        except Exception:              # noqa: BLE001
            pass


def main(argv) -> int:
    """The verb (_main) — and when its send did not go out, the mark it took is freed, so the same words can be sent
    again at once (Once)."""
    global _ONCE
    _ONCE = None
    try:
        return _main(argv)
    except BaseException:                      # SystemExit too: every refusal here leaves by sys.exit
        if _ONCE is not None:
            _ONCE.failed()
        raise


def _once_redis():
    """How the mark reaches the office's redis, or None where none is declared (a run by hand on a host with neither
    name nor password: no mark). The relay's container declares REDIS_HOST; the hook, running this beside its caller,
    passes REDIS_PASSWORD and the host is `redis` (as `announce` reaches it there)."""
    if SAY_REDIS is not None:
        return SAY_REDIS
    if not (os.environ.get("REDIS_HOST") or os.environ.get("REDIS_PASSWORD")):
        return None

    def dial():                                # called inside Once._do: whatever it raises is «no mark», never an error
        from relay_group import Redis          # beside this file: this app's one RESP reader (as desk._redis)
        r = Redis(os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379")),
                  os.environ.get("REDIS_PASSWORD", ""), timeout=ONCE_TIMEOUT_S)
        r.connect()
        return r
    return dial


ROUTE_SESSION = "dgo:desk:route-session"     # route.SESSION: which session answered a message of the group
ROUTE_SESSION_TTL = 7 * 86400                # route.SESSION_TTL


def remember_session(chat, mid, sid=None) -> None:
    """A message the agent posted to the group itself (say-group) is its session's: a reply to it continues that
    session, as a reply to an answer the relay posted does (DGO-3498). The harness names the calling session to every
    shell it runs (DSH_SESSION_ID, the same variable `dgo agent report --said` reads); a run by hand has none and
    records nothing. Only the session's id is kept — its model is read from the door when the reply comes
    (route.session_of), so no token or model list is needed here. Best effort: a lost mark costs the continuation,
    never the send (Once's rule)."""
    sid = (sid or os.environ.get("DSH_SESSION_ID") or "").strip()
    if not sid or not chat or not mid:
        return
    dial = _once_redis()
    if dial is None:
        return
    r = None
    try:
        r = dial()
        r.cmd("HSET", ROUTE_SESSION, "%s:%s" % (chat, mid), json.dumps({"sid": sid}))
        r.cmd("EXPIRE", ROUTE_SESSION, ROUTE_SESSION_TTL)
    except Exception:                           # noqa: BLE001 — never the reason a message was not sent
        pass
    finally:
        try:
            if r is not None:
                r.close()
        except Exception:                       # noqa: BLE001
            pass


def _main(argv) -> int:
    global _ONCE
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("text", nargs="*", help="the message; `-` reads it from stdin")
    ap.add_argument("--again", action="store_true",
                    help="send these words although the same ones went to the same message minutes ago (DGO-2810)")
    # no office's group is written here (azg-203): the hook passes the one the office chose (azaria-group's settings)
    ap.add_argument("--chat", default=os.environ.get("TELEGRAM_GROUP") or "")
    ap.add_argument("--chat-id", default="")
    ap.add_argument("--bot", default=os.environ.get("TELEGRAM_BOT_LABEL", "בוט טלגרם ראשי"))  # @i18n-ok: the vault label
    ap.add_argument("--attach", default="", help="a file to send: .mp4 as a video, anything else as a document")
    ap.add_argument("--for", dest="for_msg", default="",
                    help="the owner's message this answers (its number, «msg N» in the TG: line): the answer is "
                         "sent as a reply to it, and the relay records it as that request's answer (desk.py)")
    ap.add_argument("--quiet", action="store_true", help="print nothing but the message id")
    ap.add_argument("--announce", action="store_true",
                    help="also put the posted message on azaria-group's stream — where the group is heard through the "
                         "office's bot, which never hears itself (the hook passes it; azg-201)")
    # The owner, msg 2348 (2026-11-29): what needs him is ONE pinned message of 5–6 points, each with its link, edited
    # in place — never a new message each time («עדיף שתערוך את אותה הודעה ולא כל הזמן לשלוח אחת חדשה»). That board is
    # the one message ever rewritten: a reply never is (msg 3844, DGO-3143 — what follows it is a new message).
    ap.add_argument("--edit", default="",
                    help="`pinned`: rewrite the group's pinned message (the board of what waits on him) instead of "
                         "sending; no other message is ever rewritten (msg 3844)")
    ap.add_argument("--pin", action="store_true", help="pin the message, silently (the bot must be allowed to pin)")
    ap.add_argument("--silent", action="store_true",
                    help="no notification: it waits in the group and never rings his phone — the one way a message "
                         "goes out in Shabbat unasked (the owner, 2026-12-11: an hourly summary, DGO-3244)")
    ap.add_argument("--links-unchecked", action="store_true",
                    help="send without asking each link first (a link that answers only on his own network)")
    args = ap.parse_args(argv[1:])
    if args.edit and args.edit != "pinned":
        # @i18n-ok: an agent's English error; the owner's words in it are quoted as he said them
        sys.exit("say-group: not edited — a message in the group is never rewritten (the owner, msg 3844: «תבטל לגמרי "
                 "את כל העניין של עריכת ההודעה בקבוצה»). Send what is new as a new message (--for N); only the "
                 "pinned board is rewritten: --edit pinned")
    if args.edit and (args.attach or args.for_msg):
        sys.exit("say-group: --edit rewrites a message's text — no --attach, no --for")
    if args.for_msg and not args.for_msg.isdigit():
        sys.exit("say-group: --for takes the message's number (msg N in the TG: line)")
    if not (args.chat or args.chat_id):
        # @i18n-ok: an agent's English error; «הגדרה» is the screen's tab as it reads (static/index.html)
        sys.exit("say-group: which group? The office chooses it on azaria-group's screen («הגדרה»), and "
                 "`./dgo azaria-group say` passes it; by hand: --chat-id <id>")

    text = sys.stdin.read() if args.text[:1] == ["-"] else " ".join(args.text)
    text = (text or "").strip()
    if args.attach and not os.path.isfile(args.attach):
        sys.exit("say-group: --attach %s is not a file here" % args.attach)
    if not text and not args.attach:
        sys.exit("say-group: nothing to say")
    bad = internal(text)
    if bad:
        sys.exit("say-group: not sent — the group never gets an internal address: %s.\n"
                 "  Use the item number (DGO-1234), or the console the owner can open:\n"
                 "  https://console.bina-solutions.digital-office.co.il/#/m/plane.hp-laptop/bina/projects/<proj>/issues/<uuid>"
                 % bad)
    dead = "" if args.links_unchecked else dead_link(text)
    if dead:
        # @i18n-ok: an agent's English error; the owner's rule in it is quoted as he said it
        sys.exit("say-group: not sent — a link in it does not work: %s.\n"
                 "  His rule (msg 3671): «לעולם אל תשלח לי קישור שלא עובד». Fix the link, or send without it.\n"
                 "  A link that works only where he is (his own network): --links-unchecked, said in the message."
                 % dead)
    if not args.edit and not args.again:
        # the same words to the same message, minutes ago or right now: not a second time (Once). An edit says the
        # same thing twice by design, and is not marked. The mark names the chat by its ID (a group given by its
        # name is looked up first — the same lookup the send itself makes).
        once_redis = _once_redis()
        if once_redis is not None:
            args.chat_id = chat_id_of(args.chat, args.chat_id)
        _ONCE = Once(args.chat_id or args.chat, args.for_msg, text, args.attach, once_redis)
        state = _ONCE.begin()
        if state[0] == "said":
            late = _ONCE.untold() if args.announce else None
            if late is not None:               # the first run sent it and ended before the group's stream had it
                said_on_stream(args, late)
            print(state[1] if args.quiet else
                  "already said as message_id %s, %d s ago — not sent a second time (--again sends it all the same)"
                  % (state[1], state[2]))
            if args.quiet:
                print("say-group: already said as message_id %s, %d s ago — not sent a second time" % (
                    state[1], state[2]), file=sys.stderr)
            return 0
        if state[0] == "sending":
            sys.exit("say-group: another run began sending these very words to the group %d s ago — nothing was sent "
                     "a second time. Run it again: it answers with that send's message id, or, had that run died, "
                     "sends them (the way is free %d s from now at most; --again sends now all the same)"
                     % (state[1], max(1, SENDING_S - state[1])))
    if args.attach:
        tok = bot_token(args.bot)
        chat = chat_id_of(args.chat, args.chat_id)
        text = with_cost(text, chat, args.for_msg, 1024)      # a caption's limit
        res = post_file(tok, chat, args.attach, text, args.for_msg)
        remember_session((res.get("chat") or {}).get("id") or chat, res.get("message_id"))
        if _ONCE is not None:
            _ONCE.sent(res.get("message_id"), res if args.announce else None)
        said_on_stream(args, res)
        if args.quiet:
            print(res.get("message_id"))
        else:
            print("posted %s to %s as @%s — message_id %s"
                  % (os.path.basename(args.attach), (res.get("chat") or {}).get("id") or chat,
                     (res.get("chat") or {}).get("username")
                     or os.environ.get("TELEGRAM_BOT_USERNAME", "the bot"), res.get("message_id")))
        return 0
    text = no_emoji(text)
    if len(text) > 4000:
        sys.exit("say-group: %d chars — Telegram's limit is 4000" % len(text))

    tok = bot_token(args.bot)
    chat = chat_id_of(args.chat, args.chat_id)
    if args.edit:
        return edit(tok, chat, args.edit, text, args.pin, args.quiet)
    url = "https://api.telegram.org/bot%s/sendMessage" % tok
    # an image written as `![alt](path)` is a picture, not four characters and a path (msg 3400, DGO-2949)
    text, _pictures = take_images(text)
    if _pictures and text.strip() and internal(text):
        sys.exit("say-group: %s — nothing was sent" % internal(text))
    for _path, _alt in _pictures:
        try:
            got = post_file(tok, chat, _path, _alt[:1024], args.for_msg or "")
        except SystemExit as e:            # Telegram refused the picture: the words still go, with the path said
            print("say-group: %s was not sent as a picture (%s) — left in the text" % (os.path.basename(_path), e))
            text = (text.rstrip() + "\n![%s](%s)" % (_alt, _path)).strip()
            continue
        print("posted %s to %s as @the bot — message_id %s"
              % (os.path.basename(_path), chat, got.get("message_id")))
        remember_session((got.get("chat") or {}).get("id") or chat, got.get("message_id"))
    if _pictures and not text.strip():
        return 0
    text = with_cost(text, chat, args.for_msg, 4000)       # after the pictures: an answer of pictures only gets none
    text, entities = phone_text(text)
    msg = {"chat_id": chat, "text": text, "link_preview_options": {"is_disabled": True}}
    if entities:
        msg["entities"] = entities
    if args.for_msg:
        msg["reply_parameters"] = reply_to(args.for_msg)
    if args.silent:
        msg["disable_notification"] = True
    body = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    try:
        with urllib.request.urlopen(urllib.request.Request(
                url, data=body, method="POST",
                headers={"content-type": "application/json; charset=utf-8"}), timeout=40) as resp:
            answer = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        why = payload.get("description") or ""
        # A group that became a supergroup answers 400 and NAMES the live chat in its parameters. Following
        # it is the difference between a message that lands and one that is refused forever (2026-11-06: the
        # watched list carried both ids and the title resolved to the dead one).
        migrate = (payload.get("parameters") or {}).get("migrate_to_chat_id")
        if migrate:
            try:
                moved = json.loads(body.decode("utf-8"))
                moved["chat_id"] = str(migrate)                      # the id travels in the BODY, not the URL
                with urllib.request.urlopen(urllib.request.Request(
                        url, data=json.dumps(moved).encode("utf-8"), method="POST",
                        headers={"content-type": "application/json; charset=utf-8"}), timeout=40) as resp:
                    answer = json.loads(resp.read().decode("utf-8", "replace"))
                chat = str(migrate)
            except (urllib.error.URLError, OSError, ValueError) as again:
                sys.exit("say-group: Telegram moved this chat to %s and would not take it there (%s)"
                         % (migrate, str(again).replace(tok, "***")))
        # Telegram's own words, with the token stripped: it is in the URL, and an error is a place it could leak.
        else:
            sys.exit("say-group: Telegram refused (%s) %s" % (e.code, why.replace(tok, "***")))
    except (urllib.error.URLError, OSError) as e:
        sys.exit("say-group: Telegram did not answer (%s)" % str(e).replace(tok, "***"))

    if not answer.get("ok"):
        sys.exit("say-group: Telegram refused (%s)" % (answer.get("description") or "").replace(tok, "***"))
    mid = (answer.get("result") or {}).get("message_id")
    remember_session((answer.get("result") or {}).get("chat", {}).get("id") or chat, mid)
    if _ONCE is not None:
        _ONCE.sent(mid, (answer.get("result") or {}) if args.announce else None)
    said_on_stream(args, answer.get("result") or {})
    if args.pin:
        pin(tok, chat, mid)
    if args.quiet:
        print(mid)
    else:
        print("posted to %s as @%s — message_id %s (%d chars)"
              % (chat, (answer.get("result") or {}).get("chat", {}).get("username")
                 or os.environ.get("TELEGRAM_BOT_USERNAME", "the bot"), mid, len(text)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
