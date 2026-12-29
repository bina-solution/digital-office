#!/usr/bin/env python3
"""media — a file the office's group was sent, read through the office's OWN bot (DGO-2626):
    python3 media.py <chat_id> <message_id> [--forward]     the bytes on stdout, why on stderr

WHY. The owner, msg 2061: «אתה יכול לראות תמונות גם דרך הבוט תדווח באג על הטעות». A photo he sent was read only through
his Telegram account (apps/telegram, GET /api/media); when that account's sign-in was revoked (2026-11-26) every photo
went dark — msg 1869's could never be opened — although the office's bot is in the group and hears every message.

HOW. The bot's reader keeps each attachment's file id when the message arrives (botsource.FILE_KEY); this reads it,
asks Telegram where the file is (getFile) and streams it to stdout in pieces (the relay's container has 64 MB, and a
bot may fetch up to 20 MB), with the bot's token from the vault, in memory — never printed: every error is said with the
token taken out. A message from before that (or one the bot did not hear) has no kept id: `--forward` is the way that
was proven by hand on 2026-11-27 (msg 2073) — the bot forwards the message into the same group without a sound, reads the
file id from Telegram's answer, keeps it, and deletes its copy at once (three tries, as long as Telegram asks to wait).
It is asked for by name, never done by itself: for a second the copy is in the group, and a copy that could not be
deleted fails the run with its number (the id is kept first, so the next run needs no copy at all).

Environment: CONNECTIONS_URL (the vault) · TELEGRAM_BOT_LABEL («בוט טלגרם ראשי») · REDIS_HOST/PORT/PASSWORD
Exit: 0 the bytes were written · 2 bad usage · 3 no file, or Telegram, the vault or redis refused (its words on
stderr) · 4 the file was read but the forwarded copy is still in the group (its number on stderr)."""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import botsource  # noqa: E402
import relay_group  # noqa: E402

API = "https://api.telegram.org/"
CHUNK = 256 * 1024
DELETE_TRIES = 3


class Refused(Exception):
    """Telegram refused, or did not answer: its words, and how long it asked to wait (retry_after), if it did."""

    def __init__(self, text: str, retry_after: float = 0.0, unknown: bool = False):
        super().__init__(text)
        self.retry_after, self.unknown = retry_after, unknown   # unknown: the request may or may not have been done


class Bot:
    def __init__(self, token: str, api: str = API, sleep=time.sleep):
        self.token, self.api, self.sleep = token, api, sleep

    def call(self, method: str, payload: dict, timeout: float = 30):
        req = urllib.request.Request(self.api + "bot" + self.token + "/" + method, data=json.dumps(payload).encode(),
                                     method="POST", headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:      # noqa: S310 — a fixed https host
                d = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code >= 500:                     # Telegram's own failure: the request may have been done
                raise Refused("Telegram failed %s (HTTP %s)" % (method, e.code), unknown=True)
            try:
                d = json.loads(e.read().decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001 — an unreadable refusal is still a refusal
                d = {"ok": False, "description": "HTTP %s" % e.code}
        except Exception as e:  # noqa: BLE001 — no answer, a broken one, an unreadable one: it may have been done
            raise Refused("Telegram did not answer %s (%s)" % (method, type(e).__name__), unknown=True)
        if not isinstance(d, dict):
            raise Refused("Telegram's answer to %s was not an object" % method, unknown=True)
        if not d.get("ok"):
            try:
                wait = float(((d.get("parameters") or {}).get("retry_after")) or 0)
            except (TypeError, ValueError, AttributeError):
                wait = 0.0
            raise Refused("Telegram refused %s: %s" % (method, str(d.get("description") or "")[:200]), wait)
        return d.get("result")

    def fetch(self, file_id: str, out, timeout: float = 120) -> int:
        """The file, streamed to `out` in pieces → the bytes written. Whole or refused: a piece-wise read does not raise
        when the connection ends early (it returns b"", the second reader's round 2), so the count is checked against
        what the server declared and what Telegram said the file is."""
        info = self.call("getFile", {"file_id": file_id}) or {}
        path = info.get("file_path")
        if not path:
            raise Refused("Telegram gave no path for the file (over the bots' 20 MB?)")
        url = self.api + "file/bot" + self.token + "/" + urllib.parse.quote(path)
        n, declared = 0, None
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:      # noqa: S310 — a fixed https host
                declared = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
                while True:
                    piece = resp.read(CHUNK)
                    if not piece:
                        break
                    out.write(piece)
                    n += len(piece)
        except Exception as e:  # noqa: BLE001 — said by its kind only: its words may carry the URL, and the URL the token
            raise Refused("the file did not come whole (%s after %d bytes)" % (type(e).__name__, n))
        for what, size in (("the server declared", declared), ("Telegram said", info.get("file_size"))):
            if size is not None and str(size).isdigit() and int(size) != n:
                raise Refused("the file did not come whole (%d bytes, %s %s)" % (n, what, size))
        return n

    def delete(self, chat: str, message_id) -> str:
        """The copy deleted → "" — or why not. Tried again only when another try can change it: a wait Telegram asked
        for (honoured, up to 30 s), or an answer that never came (it may have been done: «not found» then means it was)."""
        why = ""
        for i in range(DELETE_TRIES):
            try:
                self.call("deleteMessage", {"chat_id": chat, "message_id": message_id})
                return ""
            except Refused as e:
                if i and "message to delete not found" in str(e):
                    return ""                     # an earlier try was done; its answer was what got lost
                why = str(e)
                if not (e.retry_after or e.unknown) or i + 1 == DELETE_TRIES:
                    return why
                self.sleep(min(30.0, e.retry_after or 1.0))
        return why


def kept(r, chat: str, msg: str):
    raw = r.cmd("GET", "%s%s:%s" % (botsource.FILE_KEY, chat, msg))
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def by_forward(bot: Bot, r, chat: str, msg: str):
    """(the file of an older message or None, why its copy is still in the group or ""): forwarded without a sound into
    the same group, read, kept, and the copy deleted at once."""
    try:
        copy = bot.call("forwardMessage", {"chat_id": chat, "from_chat_id": chat, "message_id": int(msg),
                                           "disable_notification": True}) or {}
    except Refused as e:
        if e.unknown:
            raise Refused("%s — a copy may be in the group without its number: look for a forward of msg %s" % (e, msg))
        raise
    num = copy.get("message_id")
    if num:
        print("media: forwarded copy %s made in the group; deleting it" % num, file=sys.stderr)   # said before anything else
    f, left = None, ""
    try:
        f = botsource.file_of(copy)
        if f:
            try:
                botsource.keep(r, chat, msg, f)             # first: whatever happens to the copy, the next run needs none
            except Exception as e:  # noqa: BLE001 — the read goes on; only the next run's shortcut is lost
                print("media: the file id was not kept (%s)" % type(e).__name__, file=sys.stderr)
    finally:                                                # even when this run is stopped here
        if num:
            why = bot.delete(chat, num)
            if why:
                left = "the forwarded copy %s is STILL in the group (%s) — delete it" % (num, why)
                print("media: " + left, file=sys.stderr)    # said now: a later failure of the read never hides it
    return f, left


def main(argv, out=None, token_fn=None, redis_fn=None, bot_fn=None) -> int:
    out = out or sys.stdout.buffer
    args = [a for a in argv if not a.startswith("--")]
    forward = "--forward" in argv
    try:
        chat, msg = (str(int(a)) for a in args) if len(args) == 2 else (None, None)
    except ValueError:
        chat = None
    if not chat or int(msg) <= 0:
        print("media: usage: media.py <chat_id> <message_id> [--forward]", file=sys.stderr)
        return 2
    tok = ""
    try:
        r = (redis_fn or botsource.redis_from_env)()
        f = kept(r, chat, msg)
        # @i18n-ok: the vault row's label the token is looked up by (server.py BOT_LABEL), not words said
        tok = (token_fn or (lambda: relay_group.bot_token(os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי")))()
        if not tok:
            raise Refused("the vault holds no bot token for this office")
        bot = (bot_fn or Bot)(tok)
        how, left = "kept at arrival", ""
        if not f and forward:
            f, left = by_forward(bot, r, chat, msg)
            how = "read through a forwarded copy" + (" that is STILL in the group" if left else "")
            if not f:
                raise Refused("message %s in %s carries no file (read through a forwarded copy)" % (msg, chat))
        if not f:
            raise Refused("no file kept for message %s in %s (heard before the bot kept files, or not a file) — "
                          "`--forward` reads an older one through a copy the bot deletes at once: "
                          "./dgo azaria-group media %s %s --forward" % (msg, chat, chat, msg))
        n = bot.fetch(f["file_id"], out)
        out.flush()
        if not n:
            raise Refused("Telegram sent an empty file")
    except Exception as e:  # noqa: BLE001 — every failure said in words, with the token taken out
        said = str(e) if isinstance(e, Refused) else "%s: %s" % (type(e).__name__, e)
        print("media: " + (said.replace(tok, "***") if tok else said), file=sys.stderr)
        return 3
    print("media: %s, %d bytes (%s)" % (f.get("kind"), n, how), file=sys.stderr)
    return 4 if left else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
