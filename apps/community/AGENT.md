# Operating `community` («קהילה»)

The office's public community chat (DGO-2591, the owner's msg 1733): a Discord-like place where anyone talks
with the office and with each other. It is Matrix: **Tuwunel** (the homeserver, `community-server`) behind
**Element Web** (the client, `community`), in Hebrew, right to left, in the office's palette. It runs on vps1,
the herd's public door, at `https://community.bina-solutions.digital-office.co.il` (the office's own domain there,
`DEPLOYMENT_DOMAIN`; nothing in vps1's `.env` names the app).

Vocabulary: a **member** is anyone who signed up (a name and a password, no e-mail); the **space**
«הלשכה הדיגיטלית» (`#community:<server>`) holds the **rooms** «כללי» (`#lobby`), «עזרה ושאלות» (`#help`) and
«עדכונים» (`#news`, only the staff writes). Every new member joins all four by itself. The server's name is
`COMMUNITY_SERVER_NAME` in `.env`, written once by hooks/prepare from the routed host (`community.<domain>`) and
permanent: user ids are `@name:<server name>`.

## The door

- The public address serves Element at `/` and passes the Matrix client API (`/_matrix/…`) to the server.
  `/_synapse/admin` answers 404 from outside: the server's admin API is reached only inside, at
  `http://community-server:8008`.
- The office's admin is **`akadmin`** on the server, its password `COMMUNITY_ADMIN_PASSWORD` («חיבורים ומפתחות»,
  «Community server admin password»). Sign in at the public address with it to moderate.
- Admin commands: in Element, the admin room «Admin Room» (`#admins:<server>`) takes `!admin …` lines, e.g.
  `!admin users list-users`, `!admin users deactivate @spam:<server>`, `!admin rooms list-rooms`.

```bash
./dgo community state            # admin.signin yes|no · rooms.public N · members.lobby N
./scripts/dc logs --tail 50 community-server community   # the server's and the door's log
```

## Traps

- **Sign-up is CLOSED at the root** (the owner, msg 3284, DGO-2914: «כל הנרשים יכולים להעלות קבצים לשרת שלנו … ולפתור
  מהשורש»). It was open on purpose by his earlier decision (msg 1733), and an open sign-up is what made a stranger an
  ACCOUNT on our server — the door could only refuse each action afterwards. `allow_registration = false`: the office
  makes an account through `community-seed`'s register key and hands the person the details; nobody self-signs-up.
  Federation is off, so abuse stays local. An account that should not exist: `!admin users deactivate`. Names that
  would pass for the office (`admin…`, `bina…`, `office…`, `support`) stay refused (`forbidden_usernames`,
  `server/tuwunel.toml`), and the door keeps its rate limits (6 sign-up calls and 12 uploads a minute per address,
  then 429 — `web/default.conf.template`) as the second line, not the first.
- **`grant_admin_to_first_user` is false**: the first person who signs up is NOT an admin. The admin is made
  only by `community-seed` through the register key. A seed that says «refused COMMUNITY_ADMIN_PASSWORD» means
  the password in `.env` is not the account's — never re-mint it to «fix» that: hooks/prepare keeps a value.
- **The server name never changes.** A new `COMMUNITY_SERVER_NAME` is a new, empty server; the old members
  cannot sign in to it. When the office's domain moves, Element follows the routed host and the name stays.
- The palette follows the device, as Element does by default. A member who picks Element's light or dark theme
  against the device sees Element's colours mixed with the palette's (known; office.css keys on the device).
- **What a phone shows is shaped in `web/`** (for Element v1.12.36; DGO-2591). `office/stay.js` keeps a phone in the
  page, accepts a phone's browser (Element calls every phone browser unsupported) and, before Element's first
  signed-in request, writes each member's `io.element.recovery` and `m.key_backup` off when the member has none: no
  «גיבוי השיחות» pop-up. `office/office.css` gives the timeline a phone's gutters below 600px; `office/translations.json`
  holds the Hebrew Element lacks; `config.json` marks Element's release announcements seen and hides joins, leaves,
  name and avatar changes and deleted messages (a member can show them again). A new Element version is proven with
  `qa/phone_signup.py`, which fails on anything over the room or a message narrower than 200px.
- **The QA leaves no trace**: its member redacts its own message and deactivates itself once the shots are taken
  (`--keep` to look at them). Members of runs before that: `./dgo community tidy` lists them, `--apply` redacts
  their messages and deactivates them — only names of the QA's shape, `qa_` and 8–10 digits.
- **A member on a second device** meets «אישור הזהות שלכם»: Element made the member's identity keys at sign-up and
  asks each new device to prove it — from the other device, or «אין לכם דרך לאשר?» (a reset: the community's rooms
  are not encrypted and lose nothing, but a direct chat between two members is, by Element's default, and with no
  recovery key its history stays on the old device). Element v1.12.36 has no switch for the screen; turning the
  server's encryption off (`io.element.e2ee` `force_disable` in the well-known) trades it for a «אשרו את ההתחברות
  הזאת» toast on every device.
- `community-seed` exits 0 when all is in place; a stopped seed is done, not down.
- The database is `data/community/server` (RocksDB): everything the community wrote. Back it up with the
  office; deleting it deletes every member and message.
