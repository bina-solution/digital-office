"""bot_media — one message's file, of any size, read by the office's own BOT (DGO-4486):
    python - <chat_id> <message_id> < bot_media.py      the bytes on stdout, why on stderr

Telegram's Bot API hands a bot no file above 20 MB («file is too big»). The same bot, with the same token, may read it
over MTProto, which has no such ceiling. `hooks/media` pipes this into the telegram container (it has telethon and the
vault) only after that refusal: a small file still goes the short way. The sign-in is this run's own, kept nowhere and
signed out at the end; it asks for no updates, so the relay's reader goes on hearing the group.

Exit: 0 the whole file was written · 2 bad usage · 3 no such file, or Telegram or the vault refused."""
import asyncio
import fcntl
import os
import sys

import requests

PIECE = 512 * 1024
SAY_EVERY = 16 * 1024 * 1024
#: one read at a time (the container has 192 MB, and the app lives in it), and none that outlives its caller for long
LOCK = "/tmp/bot-media.lock"
MOST_S = 30 * 60


class Refused(Exception):
    pass


def pick_bot(rows: list, label: str) -> dict | None:
    """The office's bot, as the relay picks it (azaria-group relay_group.bot_token): by its label, or the only one."""
    bots = [r for r in rows if r.get("protocol") == "telegram_bot"]
    return next((r for r in bots if (r.get("label") or "").strip() == label), None) or (bots[0] if len(bots) == 1 else None)


def bot_token(get=requests.get) -> str:
    """Out of the vault; an office that declares its bot in its .env alone has it handed in by the hook (DGO-4492)."""
    vault = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
    rows = get(f"{vault}/api/instances", timeout=30).json().get("instances") or []
    # @i18n-ok: the vault row's label the token is looked up by, not words said
    bot = pick_bot(rows, os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי")
    if bot is None:
        return os.environ.get("AZARIA_GROUP_BOT_TOKEN", "").strip()
    out = get(f"{vault}/api/instances/{bot['id']}/secret", timeout=30).json()
    return ((out.get("secret") or {}).get("token") or "").strip()


def channel_id(chat: int) -> int | None:
    """A supergroup's own number out of the Bot API's «-100…» form; None for any other chat."""
    s = str(chat)
    return int(s[4:]) if s.startswith("-100") and len(s) > 4 else None


async def copy(client, media, size: int, out, say) -> int:
    """The file, piece by piece, so the container never holds it whole."""
    done, told = 0, 0
    async for piece in client.iter_download(media, request_size=PIECE, file_size=size):
        out.write(piece)
        done += len(piece)
        if done - told >= SAY_EVERY:
            told = done
            say(f"{done // 1048576} of {size // 1048576} MB")
    out.flush()
    if done != size:
        raise Refused(f"Telegram gave {done} of {size} bytes")
    return done


async def fetch(token: str, chat: int, message: int, out, say) -> int:
    from telethon import TelegramClient, types
    from telethon.sessions import StringSession
    number = channel_id(chat)
    peer = types.PeerChannel(number) if number else types.PeerChat(-chat) if chat < 0 else types.PeerUser(chat)
    client = TelegramClient(StringSession(), int(os.environ["TG_DEFAULT_API_ID"]), os.environ["TG_DEFAULT_API_HASH"],
                            receive_updates=False)
    await client.start(bot_token=token)
    try:
        msg = await client.get_messages(await client.get_entity(peer), ids=message)
        if not msg or not msg.file or not msg.file.size:
            raise Refused(f"message {message} in {chat} carries no file the bot can see")
        return await copy(client, msg.media, msg.file.size, out, say)
    finally:
        try:
            await client.log_out()
        except Exception as e:  # noqa: BLE001 — the file is whole (or its own failure is on its way): neither is lost here
            say(f"the bot's sign-in was not signed out ({type(e).__name__})")


def main(argv: list[str]) -> int:
    def say(words: str) -> None:
        print("media: " + words, file=sys.stderr, flush=True)
    try:
        chat, message = (int(a) for a in argv)
    except ValueError:
        say("usage: bot_media.py <chat_id> <message_id>")
        return 2
    token = ""
    try:
        token = bot_token()
        if not token:
            raise Refused("the vault holds no bot token for this office")
        with open(LOCK, "w") as turn:
            fcntl.flock(turn, fcntl.LOCK_EX)
            n = asyncio.run(asyncio.wait_for(fetch(token, chat, message, sys.stdout.buffer, say), MOST_S))
    except Exception as e:  # noqa: BLE001 — every failure said in words, with the token taken out
        said = str(e) if isinstance(e, Refused) else f"{type(e).__name__}: {e}"
        say(said.replace(token, "***") if token else said)
        return 3
    say(f"{n} bytes, read by the bot over MTProto (above the Bot API's 20 MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
