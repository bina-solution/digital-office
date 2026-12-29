# Operating `telegram` — «טלגרם»

The office's Telegram, whatever is connected: the chats it listens to, each new message an event on the office's
stream. Agents listen through that stream; they do not poll this app.

**«Connected» is what is connected — most offices connect only a bot's token** (msg 2981, DGO-2790). Never judge it
by the account alone: say what works, measured — the bot (`./dgo azaria-group status`), the account, or both. A 409
«ההרשאה בוטלה» is the ACCOUNT's answer, never «the office cannot see the group»: the group, its messages and its files
are read through the bot (`telegram group`, `media`, `history`; the owner, msg 3144: «אין שום בעיית התחברות זה באג
במוצר שלנו», DGO-2854, DGO-2859).

Vocabulary: **bot** = a `telegram_bot` row in the vault (its token). **account** = a `telegram_user` instance in the
vault (a user client; telegram-tv shares its login). **watched chat** = a chat a person switched on; only those reach
the stream. **event** = one entry of `dgo:flow:telegram` (flow.v1): `type`, `title`, `at`, `data`.

## What you can do from here

```bash
./dgo telegram group                # the office's group: its number, title, and who hears it (bot or account)
./dgo telegram media <chat_id|"group name"> <msg_id> [path]   # a message's file, any size: the office's BOT first (above 20 MB over MTProto, minutes), the account only after
./dgo telegram flow                 # the last 10 events, then live; --json for machines
./dgo telegram status               # the ACCOUNT: connected? as whom? which chats? is the stream written? (the bot: `./dgo azaria-group status`)
./dgo telegram chats [query] [N]    # the account's chats, each with `watched` (the account off: the group the bot hears)
./dgo telegram history <chat_id|"group name"> [N]  # last N messages (200), oldest first; the office's group through its bot when the account is off
./dgo telegram chat "<title|id>" history all          # the whole thread — a group and the supergroup it became, merged
./dgo telegram chat <id> message <msg_id> mark 👀      # a reaction from the ACCOUNT ("" takes it off); refusals in Telegram's words
curl -s "http://telegram:8984/api/media?chat_id=-100…&message_id=…" -o f  # the ACCOUNT's copy (≤20 MiB; 409 without one: `dgo telegram media`)
curl -s -X POST http://telegram:8984/api/send  -H 'content-type: application/json' -d '{"chat_id":-100…,"text":"…"}'
curl -s -X POST http://telegram:8984/api/watch -H 'content-type: application/json' -d '{"chat_id":-100…,"on":true}'
```

Event types: `message.new` (data: chat_id, chat, message_id, sender, sender_id, out, text, media, reply_to —
`media` is `{kind, label, name, size, mime}` or null, beside a caption, never instead of it), `message.edited`
(the same data but `reply_to`: the sender changed its words; the desk shows them as they are now, DGO-1995),
`account.connected`, `account.lost`, `watch.on` (also when a watched group becomes a supergroup: data
`migrated_from`; the old id stays watched for its history), `watch.off`, `bot.token.stored`.
The owner's marks (DGO-1320): 👀 ✍ 👌 🏆 — each a `message.mark` event.
Canonical ops (`status`, `listChats`, `watch`, `send`, `flow`, `history`, `mark`) answer `{"ok":true,"op":…,"data":…}`;
a refusal is 4xx with a Hebrew `detail` (409 = no account connected).

## The group desk (DGO-1352)

The answerer of «Bina Solutions Main» works by `relay/DESK.md` (read it first). Each message of his arrives as
`TG: … msg N …` (`↩ msg M` = what he replied to) and is a request RECORD (`relay/desk.py`, redis
`dgo:desk:requests`, a `desk.request` event per change); his marks follow it:

```bash
./dgo telegram say-group --for N "<answer>"     # an answer is a reply to msg N
./dgo telegram desk take N DGO-123              # ✍ worked on, under that item
./dgo telegram desk promise N "<as said>" --hours 4
./dgo telegram desk done N --proof "<what he opens or sees>"   # 👌 only when he can see it live
./dgo telegram desk close N                      # 🏆 · desk reopen N · desk drop N "<why>" · desk list
```

Every 10 min when idle the relay hands the answerer «DESK SWEEP» (what is open); a session that can no longer take a
message is replaced by itself (relay/BRIEF.<lang>.md, DGO-2501). `./dgo telegram channel status` grades the whole channel (exit 0/1/2) — a health round reads it.

## Traps

- **Connecting the account happens in the screen** (`/a/telegram/`): QR or phone + code. Never ask for a
  code or a token in chat, never handle the session string.
- **Switching a chat on publishes its messages to every agent of the office**, including its earlier history
  through `history` (DGO-1300). A private chat is switched on only when the owner asks for it. The group in `TELEGRAM_WATCH_DEFAULT` is suggested on the first connection.
- **`/api/send-file` {chat_id, name, caption, reply_to}** sends one file from `/data/outbox` (≤ 2000 MB) as the OWNER, under `/api/send`'s rule — only on his word for that file.
- **`/api/send` writes as the OWNER**, under his name, and only into a watched chat (403 otherwise; never BotFather). Write only what he asked, in that chat.
- **A bot token goes from BotFather straight into the vault**: `POST /api/bots/token {"bot","label"}` — `/mybots` →
  the bot → «API Token» (the CURRENT one; never `/token`, which may mint a new one). It lands as a `telegram_bot` in
  THIS office's vault (another office's refuses writes over the link, hos-001); the answer never shows it. BotFather's
  chat is never watched; a token pasted in a watched chat is masked.
- **The API has no login of its own**: only the office's services reach `telegram:8984`; a person comes through the
  console's sign-in.
- **`/healthz` green does not mean Telegram works**; `/readyz` and `status.connected` + `status.reason` do.
- **One process per account per office**: never telegram-tv on the same account.
