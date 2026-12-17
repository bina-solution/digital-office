# «חשבונות» — the office's accounts (accounts)

The owner (msg 1980): an account is **only** the office's user name, its link to an entity, and its permissions.
Everything about the person — mail, phone, Telegram, later Google — is the entity's, in «ישויות». So this app holds
one thing of its own: which entity each account is (and the role an invitation is to carry). The user names, the
roles in force and the ways in are the office's sign-in's (forward-auth), read live — never copied here.

## States of an account
- **פעיל** — a line in the sign-in's users file: it signs in. Its role is the sign-in's (`admins` = «הרשאות מלאות»,
  every app; `people` = the work apps).
- **הוזמן** — a live invitation (7 days): the person chooses a password from the link.
- **עוד לא בלשכה** — only this app's link: a person who is to have an account. `needs` says what is missing
  («מייל בישות» — no mail, no invitation).
- The office's agent and accounts that cannot sign in (a migrated service account) are counted apart.

## The door
```bash
./dgo accounts list                     # state | role | user name | entity | ways in | missing
./dgo accounts show examplen --json
./dgo accounts link examplen ent_ad84a28d406a --role admin    # the account is that person; a new name → planned
./dgo accounts unlink examplen              # the link only
./dgo accounts invite examplen person6@example.com   # → dgo forward-auth invite [--admin] examplen <mail> <first name>
./dgo accounts telegram akadmin 249080408           # → dgo forward-auth telegram akadmin <id>
```
API: `GET /api/accounts` (`accounts`, `apart`, `roads`, `signin.ok`), `GET|PUT|DELETE /api/accounts/{name}`
(`{"entity": "ent_…", "role": "admin|member"}`), `GET /api/people?q=`, `GET /api/events`.

## Traps
- **The recipient is named twice.** `invite`/`telegram` refuse unless the mail / id on the command line is what the
  entity holds: an entity is written by more hands than the sign-in (a document import, a flow), so whoever sends
  says to whom — a changed entity never silently redirects an admin's invitation.
- **Ways in are never this app's.** `invite` and `telegram` hand the entity's details to `dgo forward-auth …`, the
  one hand that writes the sign-in. The Telegram chat a code goes to is forward-auth's own link, written from the
  shell — never read from the entity at sign-in time: anyone who may edit an entity would otherwise receive the
  owner's code (DGO-2632's second reader). The entity's «טלגרם» field is where the id is written for people.
- **An invitation's link must be one the person can open.** On the HP it is `auth.localhost` — nobody outside opens
  it (issues/the-admin-link-the-office-builds-points-at-an-internal-host-…). Invite where the person's sign-in is
  served: the public door (vps1). Sending the link is a message to a person: with the owner's yes on the recipient.
- **Full permissions = `--admin`.** forward-auth refuses an acceptance that would leave the office without a working
  admin (invite.go); an office whose file names no admin makes its fallback admins named in the same write.
- `signin.ok: false` — the sign-in did not answer, or its `FORWARD_AUTH_ACCOUNTS_TOKEN` is unset (it is this app's
  `ACCOUNTS_API_TOKEN`, contributed by app.json; forward-auth must be re-created to take it). The links still show.
- Removing a link removes no account and signs no one out. Removing a person is `/members` on the sign-in host.
- Per-app permissions are the two roles today; a grant per app or feature is the next step, in the sign-in.
