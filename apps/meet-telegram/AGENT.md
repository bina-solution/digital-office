# Operating `meet-telegram` — «פגישות מהקבוצה»

The Telegram provider of the generic `meet` app («פגישות»): an **external** provider app (context/dgo/provider-apps.md).
The owner (his video, msg 825, DGO-2118): «a recording the owner sends is always transcribed by the office's tools, and when he
says it is a meeting it becomes a meeting with a timeline». The transcription is azaria-group's (`relay/voice.py`);
this app is «פגישה»: it offers the recording to «פגישות», which places it, transcribes both passes and makes its MEET
item and its page by itself — and when «פגישות» holds it, the bot answers the recording in the group with the link.

## When a recording becomes a meeting

- its caption says «פגישה» (also «הפגישה», «בפגישה»…; «פגישות» is not it), or
- a reply to it says just «פגישה» / «זו פגישה» / «זאת פגישה» (a question like «מתי הפגישה?» is not it);
- said by the owner (`GROUP_OWNER_IDS`) or a person the office named (azaria-group → access → people). Anyone else
  is noted on the tile (`not_allowed_last`), never answered.

A recording = a voice message, a round video, a video, an audio file, or a file Telegram says is audio or video.

## The four channels

```bash
./dgo meet-telegram status        # the stream read, who may say «פגישה», how many wait for «פגישות»
./dgo meet-telegram recordings    # every recording said to be a meeting, where it stands, its link once taken
./dgo meet-telegram outbox        # what «פגישות» is offered now, in its puller's words
./dgo meet-telegram flow          # offered / taken / told / too-big / refused — the last 10, then live
```

- **ui** — the tile `/a/meet-telegram/`.
- **api** — `meeting-provider.v1`, the same doors as meet-zoom: `GET /ops`, `/v1/health`, `/v1/recordings`, `/v1/flow`;
  for «פגישות» alone: `GET /v1/outbox`, `GET /v1/outbox/<id>/file/<name>`, `POST /v1/outbox/<id>/taken|refused`.
- **flow** — `dgo:flow:meet-telegram`: `telegram.recording.offered|too-big|taken|refused`, `telegram.meeting.told|not-allowed`.

## How a recording travels

The group's bot reader (azaria-group-relay, `relay/botsource.py`) puts each message on `dgo:flow:azaria-group` and
keeps its file id under `dgo:azaria-group:file:<chat>:<message>` (30 days) → this app reads that stream from its
cursor (`data/meet-telegram/state/ledger.json`; a first start begins NOW, the group's past is not turned into
meetings) → «פגישה» → a row `ready` in the outbox → «פגישות»' recorder asks every five minutes (`apps/meet/jibri/pull.py`
through meet-start's recorder door) → the bytes stream from Telegram (getFile) straight to it, never onto this disk →
`taken` with the meeting's link (meet-start says it) → the bot replies to the recording in the group, ONCE (`told`,
under a lock), and echoes that reply on the group's stream as every bot sender does, so the desk sees it.

States: `ready` (waits for «פגישות»; with a reason beside it when «פגישות» said why not yet), `taken`, `too-big`
(over the Bot API's 20 MB: said once in the group — the account's path is DGO-1805), `gone` (the group's file key
expired before «פגישות» took it).

## Where it runs — and «פגישות» on another office

It runs where the group's BOT is: the vault's `telegram_bot` token, the group's stream and file keys — the HP
(apps/computers/herd.yaml). «פגישות» is vps1's: the HP gives this app to vps1, and meet-start finds a `meet-*` app a
linked office gives (`providers()`, ours first) and asks it at its link door. Let in: «פגישות» of this office
(meet-start by its container's name, `MEET_TELEGRAM_PEERS`), or a request the link's door SIGNED for an office named in
`MEET_TELEGRAM_MEET_OFFICES` (vps1) — verified with the platform's `link_identity.py`, as ci-runner does.

What a linked office can do here: the signature proves the OFFICE, not which of its containers asked, so a linked
office is one principal (the herd's model). It can read a recording's bytes only while that one waits for «פגישות»
(`ready`), and say `taken` / `refused`. It can never make the bot post an address of its own: the group's answer to a
meeting taken across the link is built from `MEET_TELEGRAM_MEET_LINK` (the hub's console) and the room alone.

Every «not now» of one recording's file is answered 409, never 502/503: «פגישות»' puller ends its WHOLE round on
those, which would stop meet-zoom's meetings too. On 409 it leaves that recording for an hour and goes on.

## Traps

- **Never poll the bot.** Telegram gives a bot's updates to ONE reader — azaria-group's. This app reads the stream.
- **The group must be heard through the bot** (azaria-group `group.source=bot`): through the owner's account there is
  no file key and nothing is offered (`heard_through` in `status`).
- **Nobody named, nothing happens**: `GROUP_OWNER_IDS` (the owner's Telegram id, `.env`, the same azaria-group reads),
  or people in azaria-group's access. `status` says `nobody-named`.
- **Never print the token or a file id.** The token is read from the vault for one call; errors have it cut out.
- **Tests post nothing**: `test_intake.py` (stdlib), `test_app.py` (in the app's image). The first real post in the
  group is the owner's own recording.
