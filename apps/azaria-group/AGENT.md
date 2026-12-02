# Operating `azaria-group` — «עזריה בקבוצה»

The office's group (Telegram today; WhatsApp behind the same interface when its app exists): see it, keep Azaria in it
answering, decide who may speak and what reaches the door, and the scheduled reports. ONE app, the same in every office
(the owner, 2026-11-25, DGO-2504; plan `apps/project-pln/plans/azaria-group.yaml`).

Vocabulary: **the group** = the one chat this office's Azaria lives in (provider + chat id). **the relay** = what hands
each message of the group to Azaria's session and renews that session when it dies (DGO-2501). **the desk** = the
owner's requests in the group as records until he sees them done (👀 ✍ 👌 🏆). **settings** = the office's choices,
one file: `data/azaria-group/state/settings.json` — the screen, the CLI and the API write the same file.

## What you can do from here

```bash
./dgo azaria-group status            # the channel graded: 0 works · 1 something waits · 2 down (exit code too); --json
./dgo azaria-group feed 30           # the group's last messages, ✓ where the bot answered
./dgo azaria-group desk              # the owner's requests still open
./dgo azaria-group settings          # the office's choices
./dgo azaria-group set azaria.mode=addressed       # answer only «עזריה …», @bot, /ask, a reply to her
./dgo azaria-group set azaria.door=ds              # through Azaria's app (bina-ds), on its default engine
./dgo azaria-group set group.source=bot            # hear the group through the office's own bot (no owner account)
./dgo azaria-group set reports.door-daily.on=true reports.door-daily.at=07:30
./dgo azaria-group flow              # this app's events (`dgo:flow:azaria-group`)
curl -s http://azaria-group:8080/api/status         # the same, for a service on the office network
```

Settings: `provider` (telegram|whatsapp) · `group` {title, chat_id, source account|bot} · `azaria` {on, mode all|addressed, door
claude|ds, desk, renew} · `access` {door_requests, only_approved, people} · `reports` [{id door-daily|board-news|herd|
desk, on, at HH:MM}] · `rules` {errors, links, warnings}. A wrong value is refused in Hebrew, never half-saved.

Access (azg-401): `people` are «<telegram id> <name>» — the id is what counts, never a name. The group's commands
(«משימה», «מצב», «קדימה», «חסום») come from the owner's own account (`out`) or from those ids; `only_approved` keeps
everyone else from Azaria (their request is dropped from the desk, their edit untold; the sweep drops one still open
from before the switch). Read from the settings at each message (relay/commands.py access); a broken file keeps the last
good reading; a run by hand (hooks/relay) reads a copy of the office's. A bot-heard office has no `out`: «only approved»
with nobody named is refused.

## Where the live state comes from

Nothing here keeps a second copy of another app's state. The relay writes its own status to redis
(`dgo:telegram:relay:status`: the session, last in / delivered / the bot's reply, a lasting refusal, renewals, the
desk's counts, when it writes next); the desk keeps `dgo:desk:requests` and the group's messages `dgo:desk:msgs:<chat>`.
This app reads them. `status` grades with `server/grade.py`, the one grader of the channel.

## Being the group's answerer

The rules of the desk are `relay/DESK.md`: a request is done when the owner can see it working; answer as a reply
(`./dgo azaria-group say --for N "…"`, = `./dgo telegram say-group`); record every promise (`./dgo azaria-group desk
…`, = `./dgo telegram desk`); never an internal address in the group; never ask «shall I?». A session the relay
opened starts from `relay/BRIEF.md`.

## Traps

- **One reader per bot.** Telegram gives a bot's updates to ONE `getUpdates` reader (a second gets 409 or steals
  them). With `group.source=bot` the relay service polls the bot (relay/botsource.py) and puts the group on this app's
  stream; taps and joins go there as `bot.update`. Nothing else may poll that bot (Exampleu's security app does today —
  azg-602): a 409 is said in `status` and waited out, never fought.
- **«Every message» needs the bot to see every message**: Telegram's privacy mode hides an unaddressed message from a
  bot that is not an admin. Make the bot an admin of the group, or answer only when addressed.
- **The relay is this app's service** (`azaria-group-relay`, relay/run.py): a change of the group, the door or a
  switch ends its run and the restart starts it with the new choices; `status` says `enforced` once it does. Its
  cursor and session are in data/azaria-group/state/relay. Never raise a second relay by hand for the same group:
  two relays answer every message twice.
- **Never print a token.** The bot's token and the agent's action token live in the vault («חיבורים ומפתחות»); they are
  read in memory by the service that uses them, never by a person, a log or this app's API.
- **The owner's account is not the bot.** Writing as his account (`telegram /api/send`) is never how the group is answered.
