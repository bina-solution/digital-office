# security — what came from Exampleu's office (0.4, module v040-1)

AGENT.md is the operating brief. This page holds what 0.4 harvested from Exampleu's office (its commits on public
0.3: EXU-51, EXU-91, EXU-92, EXU-102), how it was changed on the way in, and why. The map of that harvest:
`context/private/notes/DGO-2236-harvest/exampleu-harvest-map.md` (DGO-2248).

## What it does

| piece | file | API | shell |
|---|---|---|---|
| Closed to strangers: the kernel fence | sensor.py `closed_lines`, app.py `closed_wish` | `GET/PUT /api/closed` | `dgo security closed` |
| A country's networks from the location database | mmdb.py `networks`, geo.py `country_nets` | (inside `/api/closed`) | |
| Certificates measured at the edge | certs.py, edge.py (`served`, `certresolver`) | `GET /api/certs` | `dgo security certs` |
| The day's account of the door | digest.py, app.py `digest_tick` | `GET /api/digest[?counted=1]` | `dgo security digest` |
| The control group's bot | tgbot.py, app.py `attempts`, `on_tap` | `GET /api/telegram`, `POST /api/telegram/pair` | `dgo security telegram [pair]` |
| The address gate's list (0.4, not from Exampleu) | access.py, app.py `write_access` | `GET/POST/PUT /api/access` | `dgo security access` |
| Use by person and app (0.4, v040-117) | store.py `use_min`, netparse `forward_auth_use` | `GET /api/usage?day=\|hours=` | `dgo security usage` |
| The day's account, kept (0.4, v040-118) | store.py `report`, app.py `digest_tick` | `GET /api/report[?day=&counted=1]` | `dgo security report [day]` |

**The account's chapters** (v040-118): who came in and who failed (Exampleu's), use by app and person, what the gate
said, the public apps — what answered without a sign-in, from the edge's raw lines: visits and addresses per app, a
published door said as one — and its own health (the sensor, the edge's and the sign-in's logs, the notices, the
access list, the gate's heartbeat: what failed, what is unknown). Each day's account is kept as made (whole and
counted) for 400 days; a day the office was down at the hour has none, and none is made up afterwards.

**Use** (v040-117): forward-auth writes `use: user="…" host="…"` once per calendar minute per person and host a
signed-in request reached (its usage.go); a row of `use_min` is that minute — a line read twice is still one, and a
window is counted to the minute; kept 35 days. It is minutes WITH A REQUEST: a screen that polls counts while it is
open, an agent working with a person's session counts as that person. `/api/usage?day=` is a day of the office's
clock. **Ready to enforce** (v040-109): `/api/access` `readiness` — 48 hours of observing since the first list was
written (or since observe was set again), forward-auth said it loaded the list in observe mode (its `access: mode
observe` line — zero refusals from a gate that never ran mean nothing), and no person the gate would have refused in
the last 48: an address it said «would refuse» that signed in within 48 hours (`would:<ip>` → `would_people`), a person
counted once. The hours are those the gate ran with no gap: one that was silent for 30 minutes starts them anew.
**Codes are not stored** (v040-108): the edge's paths and referers are kept with their one-time codes and tokens
blacked out (`netparse.redact_path`: `dgo_code`, `code`, `state`, `token`… and `/s/<token>`, `/file/d/<id>`,
`/share/<id>`), so `hit.path` and the address detail no longer hold a link that opens something; counts unchanged.
The account (v040-118) carries two more lines: use by app (and by person, in the full version only) and the gate's
counts by the hours whose start falls in its window (each hour in one account); a source never read says «לא
נמדד», never 0. (No jail for the gate's refusals yet: a 403 at the sign-in host can be caused by another site's
`<img>` or by a few wrong setup codes, and must not ban a real person — v040-108 keeps that part open.)

The access list is new in 0.4 (v040-105): `data/security/edge/access.json`, which forward-auth's address gate reads
(its README, «The address gate»). It is this machine, the linked offices, whoever signed in within 30 days, the
`allow` rules with their expiry and the countries; `mode` is `observe` until someone switches it
(`PUT /api/access {"mode":"enforce"}`, refused while the caller's own address would be refused). It carries its
end (`until`, renewed every 10 minutes) so a list this app stopped writing ends, and `devices_since`
(`{"forget_devices": true}`). The gate's own lines come back through forward-auth's log (netparse
`forward_auth_gate`): refused / would-refuse / asked are counted by day (`/api/access` `days`), and «בקש אישור»
is a notice with «אשר ל-24 שעות» (`security.allow`) and «חסום», and the bot's message when a group is paired —
once per address in 6 hours, at most 6 for the whole office in an hour, never for an address the group ignored.
`security.allow` is run by whoever runs the notices' answers in the group (today only `security.ban` is: the
Telegram lane's relay); until then the approval is the bot's button, `POST /api/access`, or the screen. An IPv6
address is approved as its /64. The per-address marks (`asked:`, `tried:`, `tg_no:`) are forgotten after 31 days.

**The screen's guards judge the caller as the gate does** (v040-113/119): the right-most X-Forwarded-For hop that is
not a trusted intermediary (`SECURITY_TRUSTED_PROXIES` = `EDGE_TRUSTED_PROXIES`, read like forward-auth's, a range
wider than /8 or IPv6 /16 dropped), and «not on the internet» as forward-auth's Go code says it (`netparse.client_of`,
`not_on_the_internet`) — not uvicorn's client, which with `--forwarded-allow-ips=*` is the LEFT-most hop. In enforce:
removing an approval that is the caller's only cover is refused (409; a cover ending within the hour does not
count), switching to enforce is refused without an access file or while the caller is off the list, and approving
an address again never shortens its approval (`POST /api/access`, `POST /api/rules`). The allow-list is changed one
request at a time. A gate line with `ip="unknown"` (forward-auth read no address) is counted, and a request with no
address becomes one notice with nothing to approve. «השער» says it reads the list only while its heartbeat (30 min) is
fresh. A cover must outlast what it replaces: an approval ending within the hour never counts, and removing one
needs another that lasts at least as long (reader 9).

**Behind trusted intermediaries** (`EDGE_TRUSTED_PROXIES` set): traefik writes, for such a peer, the FIRST
X-Forwarded-For line it sent as the access log's client — `netparse.edge_client` reads it with the same walk (a
list's parts never contain a comma, so a crafted chain cannot make the pattern backtrack). The kernel fence lets the
intermediaries in (it judges the socket's peer). The edge's lines then feed no jail: the first line may be the
visitor's own, and a ban on the kernel's peer would be the intermediary's; failed sign-ins still feed the jails.
An entry the gate refuses (wider than /8, a netmask form) while the edge trusts it is said once per start.

- **Closed** (`PUT /api/closed {"on": true, "minutes": 10}` → a trial with a dead-man; `{"on": true, "confirm": true}`
  → kept; `{"on": false}` → open). A public address not on the list gets no answer: not a refusal, not a closed
  port. Who passes: this machine, linked offices, whoever signed in within 30 days, the `allow` rules, and the
  networks of `SECURITY_CLOSED_COUNTRIES`. Off on every office until someone closes it.
- **The account** is made once a day at `SECURITY_DIGEST_AT` (07:30) in `SECURITY_DIGEST_TZ`: who came in, who
  failed, who got no answer, bans, changes, the certificates, and «דורש אותך». It goes to the events (whole), and
  to the notices and the control group **counted** — numbers and countries, no account name, no address.
- **The bot**: its token is the slot `security-telegram-bot-token` in «חיבורים ומפתחות». A knock on the closed
  office that looks like a person (near an address that signed in, or retrying for 40 s) reaches the group with
  «אשר ל-24 שעות» / «התעלם».
- **No bot of its own — the group's, lent (DGO-2619).** With the slot and `SECURITY_TELEGRAM_TOKEN` both empty, the
  approvals and alerts go into the office's own group through that group's bot, where the group app hears its group
  through it (`group.source: bot`). The group app declares where it is (`contributes.env`: `SECURITY_GROUP_APP_URL`,
  `SECURITY_GROUP_BOT_TOKEN`), so this base app names none. A bot has one `getUpdates` reader, and that is the
  group's relay: this app only sends, its buttons carry `sec:`, and the relay hands each such tap to `POST /callback`,
  which acts only once Telegram took its answer. The group's words rules hold (no emoji, right-to-left lines, silent
  in Shabbat by `scripts/shabbat.py`, mounted read-only). The day's account is not posted again (the group's
  «door-daily» brings it); pairing is refused while lent. Filling the slot makes this app's own bot the way again,
  with the group it had bound.

## What was changed on the way in, and why

Exampleu's code runs there as written; the line took it by applying its diff, then changed these (the research's
«unsafe» list, `context/private/research/DGO 0.4.0 research 2026-11-24/exampleu-harvest-map.md` §3):

1. **No country in the code.** Exampleu defaulted `SECURITY_CLOSED_COUNTRIES` to `IL`, so every office would let all
   of Israel through its fence; `_plausible` and the account tested `"IL"`; the account found «Israel opened» by
   matching an event's Hebrew title. Now: empty by default; «plausible» is a country this office's own sign-ins came
   from; when each country was opened is stored (`countries_open_at`). Exampleu keeps its behaviour with
   `SECURITY_CLOSED_COUNTRIES=IL` and `SECURITY_DIGEST_HOUR=20` in its `.env`. A home may be a region of a
   country by its ISO 3166-2 code (`IL,US-TX` for exf and exw, msg 1978 / DGO-2619): DB-IP lite names the region
   in English only, so `countries.REGIONS` turns the code into that name, and the walk, the address gate's list,
   the knock alerts, the jails' «home» and the day's account (`app.home_of`) all read it. It needs the city
   database (`SECURITY_GEO=city`, the default); with the country one a region matches nothing, and the office says
   so once (an event). The walk is a minute on a free core; at the container's
   0.5 CPU on vps1 it took 9 (2026-11-27), once per edition and set of homes.
2. **First binder no longer wins.** A bot's @name is public; the first group to add it became the control group.
   Now a group waits for `/pair <code>` (6 digits, 30 minutes, once; only its hash is kept). Five wrong guesses —
   from any group, across re-adds — spend the code; five in one group and the bot leaves it; at most 5 groups wait.
   An add is an event only, never the owner's notices (a stranger must not write into them by naming a group).
   A new bot (another id) lets the old bot's group go. A group bound before the change stays bound.
3. **An approval is for 24 hours and only for an address the bot asked about** (Exampleu's: for ever, any address a
   modified client sent), and never shortens a longer one. A sign-in from it keeps it in for 30 days, as any does.
   «Looks like a person» is 3 minutes, 4 passes and 20 packets (one scanner's SYN retries crossed Exampleu's 40 s),
   or the provider range of an address that signed in — no longer «any address of a country someone came from».
4. **No lock-out.** Keeping the office closed (`confirm`) is refused from an address the fence would drop, and
   without a way back in for a new address (a paired control group, or a country let through; `no_way_back: true`
   says it is meant). A confirmed closing **lapses** — the fence comes down and the sign-in stands alone, with a
   notice — when nobody could pass it any more. A trial that ended opens the office in the store too, so nothing
   speaks of a closed office that is open. Port 80 opens **by measure** (DGO-3523): every 5 minutes while closed,
   the edge is asked `console.<domain>` on port 80, and only https-redirect's 308 to the same host opens it — for
   IPv4 only (docker hands an IPv6 client to traefik as a private address, which the `.localhost` routers trust).
   So a closed office's new app gets its certificate and the old ones renew; anywhere else port 80 serves the apps
   and stays shut (the closing's event and the certificate warning say why, as measured). `SECURITY_CLOSED_OPEN_PORTS`
   set wins (both families); `none` keeps everything shut. IPv6 neighbour discovery passes.
5. **Personal data stays in**: what leaves the office of the account is counted (above): no account name, no
   address, no city. Its clock is `SECURITY_DIGEST_TZ`, else the office's `TZ` when it names a place, else
   Asia/Jerusalem (the HP's TZ is UTC). With no bot, the slot is asked every 30 minutes, not every minute.
6. **Azaria in the group is not here.** What the group says to the bot is not read: that is v040-203 (the agent
   lane), which also moves receiving to the Telegram app — one `getUpdates` reader per bot.
7. Dropped: Exampleu's `egress.py` (the line's DGO-1561 design is another module of that name), its outbound hunks and
   the «new country» hunk (the line's DGO-2111 root 9 is newer), its palette.

Known limits: a stranger who opened port 80 (when it is open) got an answer, so `attempts()` does not ask about
them; the country-network walk is pure Python over the whole city database (about a minute, once per edition, kept
beside the database) and its IPv6 path has no fixture test yet.

The fence holds for visitors who reach THIS machine's edge. One who comes through another office's published door
arrives as a private address and passes: closing such an office is the gate in forward-auth (v040-106).

Tests: `python3 platform-base/security/tests/selftest.py` — `test_closed_posture`, `test_mmdb_networks`,
`test_digest`, `test_tgbot`, `test_certs` are Exampleu's, adapted to the changes above.
