"""tg — the Bot API, as meet-telegram uses it: a file's address and bytes, and a reply in the group (DGO-2118).

THE TOKEN is the office's own bot, the vault's `telegram_bot` instance labelled TELEGRAM_BOT_LABEL (the one the
group's relay and `say-group` use — apps/azaria-group/relay/say_group.py `bot_token`, the same reading). It is read
for ONE call, held in a local, and never printed, returned, journalled or published: every error that leaves this
file has it cut out (`Bot.clean`). Nothing here polls the bot (getUpdates): Telegram gives a bot's updates to one
reader, and that reader is azaria-group's (apps/azaria-group/AGENT.md, «One reader per bot»).

A bot is handed a file of at most 20 MB (getFile); a bigger one is the owner's account's to fetch (DGO-1805).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

API = (os.environ.get("MEET_TELEGRAM_API") or "https://api.telegram.org").rstrip("/")
VAULT = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
LABEL = os.environ.get("TELEGRAM_BOT_LABEL", "בוט טלגרם ראשי").strip()
BOT_MAX = 20 * 1024 * 1024


class TgError(Exception):
    """A named state and the words for it — never the token."""

    def __init__(self, state: str, detail: str):
        super().__init__(detail)
        self.state, self.detail = state, detail


def _json(url: str, data: bytes | None = None, timeout: float = 30, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with opener(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def vault_token(opener=urllib.request.urlopen) -> str:
    """The bot's token, for one call. A direct in-network call to the vault (connections serves an instance's secret
    only to such a call, hos-001)."""
    try:
        rows = (_json(VAULT + "/api/instances", opener=opener) or {}).get("instances") or []
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise TgError("vault-unreachable", "the vault did not answer (%s)" % type(e).__name__)
    bots = [r for r in rows if isinstance(r, dict) and r.get("protocol") == "telegram_bot"]
    pick = next((r for r in bots if (r.get("label") or "").strip() == LABEL), None)
    if pick is None and len(bots) == 1:
        pick = bots[0]
    if pick is None and len(os.environ.get("AZARIA_GROUP_BOT_TOKEN", "").strip()) >= 20:
        return os.environ["AZARIA_GROUP_BOT_TOKEN"].strip()     # an office that declares its bot in .env (msg 2252)
    if pick is None:
        raise TgError("token-missing", "the vault holds no bot labelled «%s» (a «telegram_bot» row in «סודות»)" % LABEL)
    try:
        secret = (_json(VAULT + "/api/instances/%s/secret" % urllib.parse.quote(str(pick.get("id")), safe=""),
                        opener=opener) or {}).get("secret") or {}
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise TgError("token-missing", "the vault refused the bot's token (%s)" % type(e).__name__)
    tok = str(secret.get("token") or "").strip()
    if len(tok) < 20:
        raise TgError("token-missing", "the vault's «%s» holds no token" % LABEL)
    return tok


class Bot:
    """The few Bot API calls this app makes. `token_fn` and `opener` are the doors a test plays."""

    def __init__(self, token_fn=None, api: str = API, opener=urllib.request.urlopen):
        self.token_fn = token_fn or (lambda: vault_token(opener))
        self.api, self.opener = api.rstrip("/"), opener

    @staticmethod
    def clean(text: str, tok: str) -> str:
        return text.replace(tok, "<token>") if tok else text

    def call(self, method: str, payload: dict, tok: str = "") -> dict:
        tok = tok or self.token_fn()
        try:
            got = _json("%s/bot%s/%s" % (self.api, tok, method), json.dumps(payload).encode("utf-8"), opener=self.opener)
        except urllib.error.HTTPError as e:
            try:
                why = (json.loads(e.read(2000).decode("utf-8", "replace")) or {}).get("description") or ""
            except ValueError:
                why = ""
            raise TgError("telegram-refused", self.clean("Telegram answered %s to %s: %s" % (e.code, method, why), tok)[:300])
        except urllib.error.URLError as e:                     # the request did not go out (urllib wraps only that phase)
            raise TgError("telegram-unreachable", self.clean("Telegram did not answer %s (%s)" % (method, e), tok)[:300])
        except TimeoutError:                                   # it went out, and no answer came: it MAY have been done
            raise TgError("telegram-timeout", "Telegram did not answer %s in time after it was sent" % method)
        except (OSError, ValueError) as e:
            raise TgError("telegram-unreachable", self.clean("Telegram did not answer %s (%s)" % (method, e), tok)[:300])
        if not isinstance(got, dict) or not got.get("ok"):
            why = (got or {}).get("description") if isinstance(got, dict) else ""
            raise TgError("telegram-refused", self.clean("Telegram refused %s: %s" % (method, why or "?"), tok)[:300])
        return got.get("result") or {}

    def size(self, file_id: str) -> int:
        """The file's size as Telegram says it (getFile) — for a recording whose message did not say it."""
        info = self.call("getFile", {"file_id": file_id})
        return int(info.get("file_size") or 0)

    def open_file(self, file_id: str):
        """(the opened response, its size) — the caller reads it in pieces and closes it. One token for both calls."""
        tok = self.token_fn()
        info = self.call("getFile", {"file_id": file_id}, tok)
        path = str(info.get("file_path") or "")
        if not path:
            raise TgError("telegram-refused", "Telegram gave no file path (getFile)")
        try:
            r = self.opener(urllib.request.Request("%s/file/bot%s/%s" % (self.api, tok, urllib.parse.quote(path))), timeout=60)
        except urllib.error.HTTPError as e:
            raise TgError("telegram-refused", "Telegram answered %s to the file" % e.code)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise TgError("telegram-unreachable", self.clean("Telegram did not give the file (%s)" % e, tok)[:300])
        return r, int(info.get("file_size") or r.headers.get("Content-Length") or 0)

    def reply(self, chat_id, message_id: int, text: str) -> dict:
        """One message in the group as the bot, a reply to `message_id` (sent even if that message is gone)."""
        return self.call("sendMessage", {"chat_id": chat_id, "text": text[:4000],
                                         "reply_parameters": {"message_id": int(message_id), "allow_sending_without_reply": True},
                                         "link_preview_options": {"is_disabled": True}})
