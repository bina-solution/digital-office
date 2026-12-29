# «נוכחות» — the office's time clock (`attendance`)

The owner, msg 4979 (2026-12-15): an official office app for work hours — a start/stop button, a day
journal, a month calendar, reports, a paid/unpaid mark on every entry, the office's people from «ישויות»
/ «חשבונות» (every person an account, switchable), and hours per project (a client's project, Bina
Solutions' own work, the digital office) — DGO-3503.

## What it holds
- One SQLite file: `$ATTENDANCE_DATA/attendance.db` (volume `data/attendance/state`): `entries`
  (person, project, date `YYYY-MM-DD`, minutes, note, paid, started_at/ended_at for the timer),
  `projects` (the office's own rows, DGO-4149), `people` (a cache of «חשבונות»).
- People come live from «חשבונות»: `GET http://accounts:8974/api/accounts` with `ACCOUNTS_API_TOKEN`
  (refreshed every 10 minutes, cache in the people table). An account is `admin` (הרשאות מלאות) or
  `member`; only an admin may look at or write for another person.
- Who is looking: `X-authentik-username` (the console's `/a/` proxy writes it). Without the header the
  app falls back to `ATTENDANCE_OWNER` (default `akadmin`) — for local checks only.

## The screen (`http://attendance:9020`, the console's tile «נוכחות», alias `attendance`)
`#/m/attendance/<tab>/<month>/<who>` — the browser gives the app the same tail as its path
(`/a/attendance/<tab>/<month>/<who>`); the screen follows it and writes it back (G83):
- `today` — the timer (start/save by project), today's entries (paid toggle, delete) and the add form.
- `journal` — every entry of the month, editable (date, project, hours+minutes, note, paid), delete.
- `calendar` — the month grid with the day's total hours; click a day for its entries.
- `reports` — total / paid / unpaid by person and by project; «סמן את כל החודש כשולם» (admin).
- `projects` — the office's projects; an admin adds one and renames one.
- `people` — the office's accounts and entities: name, account, role, state; «השעות» opens that person.

## API (JSON, same origin)
`GET /api/state?view=all|me|<account>&month=YYYY-MM` → `me`, `people`, `projects`, `month`, `today`,
`now`, `entries`, `running` (list of open timers). `POST /api/timer {action: start|stop, project}`.
`POST /api/entries {id?, person?, project, date, minutes, note?, paid?}`. `DELETE /api/entries/<id>`.
`POST /api/projects {id?, name}` (admin: adds, or with an id renames). `POST /api/paid {month, person?}` (all as admin, own as member). `GET /api/people` (forces a refresh).

## Traps
- No name of a person, a client or a project is written in the code (DGO-4149): a new office opens with one
  project, «הלשכה», and no hours. An office that was opened before 2026-12-24 has its projects in its database.
- An admin is an account «חשבונות» calls `admin`, or one the sign-in puts in the admins' group — the only word
  an office with no «חשבונות» (a phone) has.
- `start` on a person who already has an open timer returns the open timer, never a second one.
- A manual entry has `started_at` NULL; `running` = `ended_at IS NULL AND started_at IS NOT NULL`.
- A project's name is what is shown; its id is the stable key stored on entries, so a new name reaches every hour.
