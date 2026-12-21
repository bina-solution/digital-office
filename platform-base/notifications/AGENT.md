# Operating «התראות» (the `notifications` app)

The office's notice board: errors and events from any app, kept in one list, and rung on the
owner's phone when they matter. Other apps post here: security, autoheal, the browser's stalled
tasks, meet's watch. It polls GlitchTip's unresolved issues every minute, and a notice turns read
when its issue resolves.

## From inside the office network (`http://notifications:8977`)

```bash
GET    /api/notifications?unread=1&source=&level=&limit=50   # the list (limit ≤ 500)
GET    /api/notifications/<id>                               # one notice
GET    /api/notifications/unread-count | /stats
POST   /api/notifications   {"source": "…", "title": "…", "source_id": "…", "body": "…",
                             "level": "info|warning|error", "link": "…", "meta": {"to": "…"}}
POST   /api/notifications/<id>/read · /read-all
DELETE /api/notifications/<id>          ·   POST /api/notifications/clear-read
```

The same `source` + `source_id` updates one notice instead of adding another: give a recurring
problem a stable `source_id`.

**Languages (DGO-3313, DGO-3678).** Write a notice in every language at once, never in the office's language
of the moment. Send `title`/`body` and their twin `title_<code>`/`body_<code>` (or `meta.<code>`) for each
language of `push.LANGS`; today that is `title_en` beside the Hebrew. `lang` says what language `title`/`body`
are in, and without it the board reads their letters. A read (GET) carries `shown`, the words in the
`?lang=` asked for, else in the office's language. A notice with no words in that language is `folded`: its
line names the language it was written in, and its own words open with the row. Nothing is rewritten or deleted.
On EXW, 36 strings stayed Hebrew after the office went English because each poster chose one language when it
wrote.

**The stream.** A notice that is news is also an event on `dgo:flow:notifications` (flow.v1, through the
ONE publisher flowpub): `notice.<level>`, `data.new` true when it is created; a notice that surfaces again
is told at most every 15 minutes. A refresh with nothing new is not an event. The relay to the owner's group
reads it (DGO-1329). `meta.actions` are a notice's answers, which travel with its event (`flow.py` checks
them): `[{"id": "block", "label": "חסום", "op": "security.ban", "args": {"ip": "…"}}]`, at most 4, each
with an `<app>.<op>`. Args are at most 512 bytes: an address or an id, never a secret, because every
agent reads the stream. The app that owns the op executes it. A malformed list is refused (400), never
trimmed. The body travels cut and scrubbed; a GlitchTip notice is named, never quoted. `/healthz` reports
the stream's state (`flow`) without judging it. From the shell: `./dgo notifications list|show <id>|unread|stats`
(reads), and `./dgo notifications verify` (healthy: the database, the GlitchTip poller and its token). The screen is `/a/alerts/`, and a phone subscribes to push from
it.

## Rules

- **A notice at level `error` rings every subscribed device of every person in the office**
  (`PUSH_LEVELS`, default `error`). With `meta.to` it rings only the people named. Post `error` only
  when someone must act now. `info` and `warning` stay on the board.
- Ringing is guarded: a recurring notice rings again at most every 240 minutes, and past 30 in an
  hour one summary replaces the rest. Don't rely on the guard; post less.
- `POST /api/push/test` pushes to the caller's own phones, and only on request. The `/api/push/*`
  routes need the edge's sign-in header (`X-authentik-username`); without it they answer 401.
- Mark read what you handled. **Delete and `clear-read` remove notices for good**, so leave that to
  the owner.

## Traps

- `/healthz` is 503 when GlitchTip answers but `GLITCHTIP_API_TOKEN` is empty, and 200 "idle" when
  GlitchTip is not there at all.
- A deleted notice of an unresolved GlitchTip issue comes back on the next poll: resolve the issue.
- The push key (`/data/vapid.pem`) is made once. A new key silences every subscribed phone until
  each subscribes again.

Gates: G27 (the shared screen blocks); its own tests (`test_push.py`).
