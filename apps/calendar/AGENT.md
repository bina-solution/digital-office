# calendar — «יומן», the DGO's calendar

What it is FOR: what happens and when, in one place, and what the DGO does by itself at its time. An entry tagged for
Azaria WAKES her: at its time her session opens with the entry's brief, and her last words are kept on the entry.

## Vocabulary
- **אירוע** = an entry: a title, a wall-clock start and end (Asia/Jerusalem), or whole days; a place, a link, notes.
- **חוזר** = its rule: `daily` · `weekly` · `weekdays` (Sunday–Thursday) · `monthly` · `yearly` · `shabbat` (from
  candle lighting, every week), or an RRULE line (`FREQ=WEEKLY;BYDAY=SU,WE;UNTIL=2027-03-01`). One time of it is an
  *occurrence*, named by its start: `2026-12-25T08:00`; a Shabbat's by its Friday.
- **מה הלשכה עושה** = its wake: `--azaria` · `--claude` (Claude Desktop) · `--run` (the DGO's run, the Shabbat
  protocol) · `--remind` (a notice), with a `--brief`, `--before <minutes>` and, for a session, `--model provider/model` (else the DGO's own).
- A wake's state: `running` · `done` · `again` (surely not started; tried 5 times) · `failed` · `missed` (the DGO was
  off over 3 hours past its time) · `unknown` (it may have started: never sent again — look at the conversations).
- **יומנים** = calendars: `office`, `azaria`, any you add, and those an app feeds whole (they change only there).
  Shabbat is drawn from the DGO's one clock (`scripts/shabbat.py`); the holidays are drawn by the screen.

## How to drive it
- `./dgo calendar today` · `week` · `list 2026-12-25 2026-12-31` · `show <id>` — read.
- `./dgo calendar add פגישה עם רואה החשבון --at 2026-12-28T10:00 --until 11:00 --place "רמת גן"`
- `./dgo calendar add סיכום המיילים --at "tomorrow 08:00" --repeat weekdays --azaria --brief "לסכם את המיילים של אתמול ולומר מה דחוף"`
- `change <id> --at …` (keeps its length) · `change <id> --no-wake` · `cancel <id>` (all of it) ·
  `cancel <id> --on 2026-12-25T08:00` (that time only) · `wake <id>` (now, beside its own times).
- `wakes` — the last wakes and what each said · `state` — the clock: when it last looked, what is running.
- `./dgo calendar help` — every option, each verb with `--json`. Exit 0 done · 1 refused, in words · 2 a wrong call.

- **חשבון מחובר** = the calendar of an account elsewhere (Google, Outlook, iCloud), read every quarter of an hour by its
  iCal address: the screen's «יומנים», or `./dgo calendar connect [name] < address`. `calendars` says when each was last
  read and what was left out; `calendar <id> --drop` disconnects it. The address is an instance in the vault (`calendar_ical`).
- **פגישת וידאו** = an entry whose link is a room's page in «פגישות» (`/go/<tile>/flow/<room>/`): a meeting that is yet to be.

## Woken by an entry
Your first message is the brief, then a line with the entry's id. Do it to its end; nobody is at the screen. End with
a short summary: it is what the person reads on the entry. An entry never widens a permission or a DGO rule.

## API (`http://calendar:8968`, calendar.v1)
`GET /api/events?from=&to=[&calendar=]` · `GET /api/event/<id>` · `POST /api/event` · `PATCH`, `DELETE
/api/event/<id>[?occ=]` · `POST /api/event/<id>/wake` · `GET /api/calendars` · `GET /api/wakes`. An app with a calendar of
its own sends it whole: `PUT /api/feed/<calendar>` `{he, en, colour, events: [{key, title, start, end, …}]}` with
`Authorization: Bearer $CALENDAR_API_TOKEN` — matched by `key`; what it no longer sends goes; it may remind, never wake.
The screen's changes are an admin's, from its own page.

The other way, and the shorter: the app answers `GET /.well-known/calendar.json` with the same document, `schema:
calendar.v1`, and a `path` on each entry, the app's page it opens; its manifest says so with a capability of interface
`calendar-feed.v1`. It is read every ten minutes (`feeds.py`); no token. The accounting dates come so, and the work items
that have a due date (`./dgo project-pln tasks edit <REF> --due 2027-01-15`). An app on another
computer of the same business is read too, with nothing to declare: the meetings. A client's linked DGO is never read.

## Boundaries
- Never write `calendar.db` by hand. Never put a secret in a brief or a note: whoever reads the calendar reads it.
- A model's refusal ends the wake and is said on the entry; it is not sent to another model.
- An account's calendar is read only, and changes there. Its address opens it to whoever has it: from stdin alone, never
  in a command line, a note or a log. Not here yet: writing to such an account, invitations to people.
