# forward-auth — the office's identity service, as one binary

Replaces **authentik** in layers 1–2. Design, the measurement it rests on, and the ordered migration
with a rollback per step: [`context/private/docs/core-go-forward-auth.md`](../../context/private/docs/core-go-forward-auth.md).
This file is only *how to run it*.

```bash
go test ./...        # 45 tests, no stack, no Docker, no network (auth_test.go +
                     # compatibility_test.go — the migration's own proof — + handoff_test.go,
                     # the review's F1–F4 with a host-scoped cookie jar walking two app hosts,
                     # login CSRF, sign-out on every host, the limiter; + setup_test.go, first run)
go build .           # one static binary; stdlib only, so there is no go.sum and nothing to fetch
```

## The two things that must survive a swap (`core-006`)

The owner's requirement is that replacing authentik is a **drop-in**: the passwords, the sessions and
the connections stay as they are, so an office that is updated stays connected with nothing to
re-enter. This service reads **authentik's own data** for the first two; the third is unchanged
because nothing here owns it (the vault and the blueprints are untouched).

* **Passwords** — an authentik row (`pbkdf2_sha256$720000$<22 chars>$<padded base64>`, Django's own
  `PBKDF2PasswordHasher`) verifies **as it stands**, and a `!<40 chars>` row means "no usable
  password" and never matches. Both families are read; ours (`pbkdf2-sha256$…`) is the one this
  service writes.
* **Sessions** — an `authentik_session` cookie is accepted while two values are configured
  (`FORWARD_AUTH_LEGACY_SECRET` + `FORWARD_AUTH_LEGACY_SESSIONS`), so a browser signed in before the
  swap is not asked again. With either missing the acceptance is **off**, which is the steady state
  after the migration — and a browser then meets the sign-in page, where **the same password works**.

Both are read-only and both are optional. `platform-base/forward-auth/legacy.go` and the family
comment in `users.go` carry the measurements; the window procedure is §"Migration" of the design note.

## Run it

```bash
# 1. The owner's line. The password is read from stdin, never from argv — argv is in `ps`.
printf '%s\n' 'a long passphrase' | ./forward-auth -hash
# → pbkdf2-sha256$210000$Wv8…$9aQ…

# 2. The users file: name email display uid groups hash. `-` means no groups.
mkdir -p /tmp/fa && cat > /tmp/fa/users <<'EOF'
owner owner@localhost הבעלים 1 admins,incoming-docs-admin pbkdf2-sha256$210000$Wv8…$9aQ…
EOF
chmod 600 /tmp/fa/users

# 3. Run.
FORWARD_AUTH_SECRET="$(openssl rand -hex 32)" \
FORWARD_AUTH_EXTERNAL_URL="http://auth.localhost" \
FORWARD_AUTH_ALLOWED_HOSTS=".localhost" \
FORWARD_AUTH_USERS_FILE=/tmp/fa/users \
./forward-auth
# forward-auth: listening on :9000 · 1 user(s) · http://auth.localhost · cookies plain (http edge) ·
#               return-to bounded to .localhost · authentik cookies NOT accepted
```

During a migration, add the pair below — and nothing else changes. The second value is a snapshot
of authentik's live sessions (one read-only `psql`, in the design note); without it a signature is
accepted but no *live session* can be, and a session authentik retired would keep working here.

```bash
  FORWARD_AUTH_LEGACY_SECRET="$AUTHENTIK_SECRET_KEY" \
  FORWARD_AUTH_LEGACY_SESSIONS=/etc/forward-auth/legacy-sessions \
  ./forward-auth
# … · accepting 1 live authentik session(s) until 2026-10-11T13:28:49Z
# forward-auth: 1 of 1 user(s) authenticate from an authentik pbkdf2_sha256 hash, verified as-is; …
```

Container, from this directory:

```bash
docker build -t forward-auth .
docker run --rm -p 9000:9000 \
  -e FORWARD_AUTH_SECRET="$(openssl rand -hex 32)" \
  -e FORWARD_AUTH_EXTERNAL_URL="http://auth.localhost" \
  -e FORWARD_AUTH_ALLOWED_HOSTS=".localhost" \
  -v /tmp/fa/users:/etc/forward-auth/users:ro \
  forward-auth
```

Cross-compile for any OS from one host — the property the owner asked for, and the reason the module
is stdlib-only and the build is `CGO_ENABLED=0`:

```bash
GOOS=darwin  GOARCH=arm64 CGO_ENABLED=0 go build -o dist/forward-auth-darwin-arm64 .
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -o dist/forward-auth-windows-amd64.exe .
```

| variable | required | default | what it is |
|---|---|---|---|
| `FORWARD_AUTH_SECRET` | **yes**, ≥ 32 bytes | — | the cookie signing key. There is no default: a service that starts without one signs every session with an empty key, and anyone on the office network can then mint a cookie naming the owner. |
| `FORWARD_AUTH_EXTERNAL_URL` | **yes** | — | where a browser reaches this service (`http://auth.localhost`). Never derived from a request — a redirect target built from a header is an open redirect. `https://` here is also what turns the cookie `Secure`. |
| `FORWARD_AUTH_ALLOWED_HOSTS` | **yes** | — | comma-separated. `.example.com` = every host **under** it; `example.com` = that exact host. It bounds every return-to URL. |
| `FORWARD_AUTH_USERS_FILE` | no | `/etc/forward-auth/users` | must load at boot; re-read when it changes (checked at most once a second), and a change that does not load leaves the last good file answering |
| `FORWARD_AUTH_SETUP_FILE` | no | `/etc/forward-auth/setup` | a FRESH office's first-run code, as the hex SHA-256 of the code (never the code). While there is no users file, `/setup?code=<code>` makes the owner once and deletes this file; with neither file the service refuses to start (`setup.go`) |
| `FORWARD_AUTH_CODE_SMTP`, `FORWARD_AUTH_CODE_FROM` | no | contributed by the mail app | signing in with a code mailed to the account's own address (`code.go`, DGO-2632): the office's mail relay and a sender the world can answer. Either empty, or a sender like `no-reply@localhost`, is the mail road off |
| `FORWARD_AUTH_CODE_TELEGRAM` | no | contributed by the telegram app | the telegram app's sender (`apps/telegram/signin_code.py`): forward-auth hands it `{chat_id, code}` — the account's own linked chat — and the office's bot writes one fixed sentence (`code_telegram.go`) |
| `FORWARD_AUTH_CODE_TELEGRAM_ON` | no | *(empty = off)* | `on` opens the Telegram road. Off by default: the sender alone, contributed wherever the telegram app runs, opens nothing |
| `FORWARD_AUTH_CODE_FILE` | no | `/etc/forward-auth/codes` | the live codes of both roads: one JSON line each — `sha256(account\|code)` (never the code), when it was made, when it ends, the tries left; a burned code stays an hour so the per-account caps cannot be stepped around. Beside it, `telegram`: each account's Telegram chat for the code, «name chat_id uid» a line, written ONLY from the office's shell (`dgo forward-auth telegram <user> <telegram-user-id>`, `--list`, `--remove`) — never from another app's records; a name invited again (a new uid) loses the old link |
| `FORWARD_AUTH_INVITES_FILE` | no | `/etc/forward-auth/invites` | the owner's pending invitations (`invite.go`, DGO-1751): one JSON line each — the code's hex SHA-256 (never the code), the person's name, email, display and expiry (7 days). Written by `forward-auth -invite` (`dgo forward-auth invite <user> <email> [display]` prints the link) and spent by `/invite`; both writers hold `<file>.lock` |
| `FORWARD_AUTH_LISTEN` | no | `:9000` | a TCP address, or `unix:<absolute path>`: a socket only its owner may open — the phone's native core, where loopback is shared by every app (DGO-1090). A socket a dead process left is replaced; one a live process answers on, and a file that is not a socket, are refused |
| `FORWARD_AUTH_EDGE_TOKEN` | no | — | only on a phone's machine, behind its native core (DGO-1090): ≥ 32 bytes, made at each boot and given to the machine outside its network. It never travels: the core's edge signs each request it sends the machine (`X-DGO-Edge-At`, `-Nonce`, `-Sig`: HMAC-SHA256 over when, the nonce, method, host, URI and identity), and a request signed for itself, within a minute, once, is the core's edge's, which has asked the core's own forward-auth already: its `X-authentik-*` are taken as they came. `/edge-proof?nonce=` proves to the core that this machine holds it. Without a good signature — another app that reached the forwarded port — nothing of a request's identity is taken. |
| `FORWARD_AUTH_SESSION_TTL` | no | `336h` | 14 days, authentik's own session length |
| `FORWARD_AUTH_COOKIE_DOMAIN` | no | — | set only if the session must span subdomains |
| `FORWARD_AUTH_SESSION_UNDER` | no | — | a host whose nested hosts share its session (`console.localhost` on a phone, whose console frames each app of a linked office on a host under it) |
| `FORWARD_AUTH_LEGACY_SECRET` | no | — | authentik's `AUTHENTIK_SECRET_KEY`, during a migration only. The HMAC key is derived from it exactly as authentik does (`sha512(secret).hexdigest()`), so the value that moves is the one `.env` already names. **Both-or-neither with the next row.** |
| `FORWARD_AUTH_LEGACY_SESSIONS` | no | — | path to the snapshot of authentik's live sessions: `<sid> <username> <expiry-unix>`, one per line. Read once, at boot; a session it does not name is refused, so a stale snapshot fails closed. |

## One person, for some hours (`guest.go`, DGO-4591)

```bash
./dgo forward-auth guest-link --as akadmin אליעזר    # a link: once, and 6 hours from now everything it opened is closed
./dgo forward-auth guest-link --list                  # who is a guest now
./dgo forward-auth guest-link --revoke <id>           # end it now
```

The card names the person, the hour it ends and that it opens once; only its button spends the link. The apps are told
the account the guest acts as (`--as`), so what they do there is written under that account; this service's log names the
guest. Every request asks the guests file again, so the hour and a revocation hold on every host at once. `/account` and
`/members` are closed to a guest. A terminal or another open websocket is asked about only when it opens: it lives until
it is closed. Run it on the office whose address the person opens (the hub, never an office served at `.localhost`).

## Endpoints

| path | what it answers |
|---|---|
| `GET /auth/traefik` | **traefik's forwardAuth contract.** `200` + the five `X-authentik-*` identity headers for a signed-in caller; `302` to `/login?rd=…` for an anonymous one; `400` when the return-to is a host this office does not serve. A caller's session may come from this service's cookie or, during a migration, from authentik's — the answer is identical either way. A request with no session but a good `dgo_code` for its host gets `302` to the same URL without the code, **with this host's own cookie** (the per-host hand-off, `handoff.go`: a `.localhost` browser never shares one cookie across hosts). |
| `GET`/`POST /login` | the sign-in form. A right password, or a `GET` from a browser already signed in here, answers `303` to `rd` with a one-time `dgo_code` for `rd`'s host (60 s, single use, bound to the app host's `dgo_state` cookie by its hash `st`, so a code planted in another browser is refused). Five failures per address, or per name at an address, block that key for 60 s, doubling up to an hour, attempts counted while they run: `429` + `Retry-After`, the right password included (`limit.go`). A stranger's failures do not lock the owner out at his own address. Each sign-in, failure, block, hand-off and sign-out is one log line — the name and the address, never a password. |
| `GET`/`POST /setup` | a fresh office only: with the first-run code, the form that makes the owner (a name, a password of 12+ characters), writes the users file atomically, spends the code and signs the browser in. Without the code, a page that says to open the device's link; once a user exists, `404`. |
| `GET`/`POST /invite` | a person the owner invited: with a live code, THE card with their name and two password fields (12+ characters); the press adds their line to the users file (whole-file rewrite that must load first, every byte the file had kept), spends the invitation and signs the browser in. The person's group is `people`: the office's work apps open, the admins' apps (`people: admins`) answer 403 (DGO-1755). An invitation minted with `invite --admin` (`-invite-admin`) writes `admins` instead (msg 1980, DGO-2632); on a file that names no admin yet, the same write names `admins` on every line that was an admin only by the fallback, and the rename is refused if anyone who was an admin would not be one after. Without a live code, a page that says the link is not valid. Wrong codes are limited per address like `/setup`'s; a right code always goes through. The invitation names the person — a `user` sent in the form is ignored. |
| `GET /access/request` | «בקש אישור» on the address gate's card: one log line `access request: ip="…"` per address in 10 minutes (the security app turns it into a notice the owner answers), and a card that says it was sent. An address the gate passes is sent to `/login`. |
| `GET`/`POST /code` | signing in with a six-digit code (`code.go`, msg 1980, DGO-2632), served only while a road is on — the mail road, the Telegram road, or both; else `404` and no link on the sign-in card. The first press takes a user name or an email and answers the same card whether or not an account matched; the code is minted and sent after the answer, to the account's OWN address or the person's OWN Telegram (never one typed here). The second press spends a live code: the session exactly as the password form sets it — or, for an account with a second step, the step's card, as after a password (only once the step is set up: a code and a first enrolment would be one factor, so an account not yet enrolled is told to sign in with its password first). Ten minutes a code, five wrong tries, three live per account; per account one code a minute and six an hour, none for the hour after three burned; per address five asks before a growing block; the sign-in's own limiter in front. The code is never logged. |
| `GET /door?code=…` | a door code (`-door-code`, `dgo forward-auth door-code`): once, it marks this browser an approved device and sends it to `/login` (device.go). A wrong code meets the gate's card; wrong codes are limited per address. |
| `GET /logout` | clears this browser's session cookie, and refuses every session of this person minted before now on every host (each app host holds its own cookie) — in memory, so a restart forgets it |
| `GET /whoami` | the caller's own identity as JSON, or `401 {"signed_in":false}`. **The whole admin surface** — see the design note for why there is no user-management API. |
| `GET /healthz` | `ok`. Used by the image's `HEALTHCHECK` through the binary's own `-health` flag, because a `scratch` image has no `wget`. |

## The address gate — closed by default (`access.go`, 0.4 v040-106)

Only an approved address, an approved device, a person signed in already, or a live first-run / invitation /
door code sees the sign-in page. Everyone else on the internet meets a `403` card («הכתובת הזו אינה מאושרת
ללשכה») with one link, «בקש אישור» — no form, no cookie. Where it stands: the sign-in host's `/login` (both
methods; a session there hands its person back to the app first) and `/invite` without a live code. An app's
host does not judge by address — it holds no cookie of the sign-in host, so a person signed in there on a new
address would be shut out of every app not yet opened (the second reader); it sends every anonymous request to
`/login` as before, where a stranger meets the card. `/setup` is open while the office has no owner.

* **The list is the security app's** (`platform-base/security/access.py`, v040-105):
  `data/security/edge/access.json`, `{"v":1,"mode":"observe"|"enforce","nets":[…],"until":…,"devices_since":…}` —
  this office's own addresses, the linked offices, every address that signed in (or accepted an invitation) within
  30 days, the `allow` rules with their expiry, the countries of `SECURITY_CLOSED_COUNTRIES`. This service reads it
  (`FORWARD_AUTH_ACCESS_FILE`, mounted read-only) again when it is replaced, looked at every 2 s.
* **No file, a file that is gone, or one past its `until`: no gate** (an office as before 0.4), said once in the
  log. The security app renews `until` every 10 minutes, an hour ahead: a list it stopped writing ends rather than
  holding 24-hour approvals for ever. A file that does not parse leaves the last good list in force.
* **An approved device** (`device.go`, v040-107): a successful sign-in, the first-run setup and an accepted
  invitation mark the browser (`dgo_device`, HttpOnly, 400 days, an HMAC under a key derived from the secret —
  never a session). It sees the sign-in page from any address. `PUT /api/access {"forget_devices": true}` on the
  security app forgets every device issued before now (`devices_since`).
* **The door code**, for someone locked out anyway: `./dgo forward-auth door-code` prints
  `<signin>/door?code=XXXXXXXX` (15 minutes, once, at most 5 live; only its SHA-256 is kept in
  `data/forward-auth/state/door`). Opening it spends nothing — a chat's link preview fetches it too — it shows a
  card with one press, «אשר את הדפדפן הזה» (`go=1`), which marks that browser and leads to `/login`: it is not a
  sign-in. Wrong codes are limited per address (before the check: 40 bits need it), meet the card, and are
  counted by the security app's jails like failed sign-ins.
* **observe** refuses nobody and logs `access would-refuse: ip="…" host="…"` once per address (an IPv6 /48) in
  10 minutes; **enforce** refuses (`access refused: …`). The host is logged, never the path (a path can carry a
  code or a token). The security app reads these lines back: counts by day (`/api/access` `days`), and «בקש
  אישור» (`access request: ip="…"`) becomes the owner's notice with «אשר ל-24 שעות» / «חסום». A request another
  site made (`Sec-Fetch-Site: cross-site`, an `<img>`) is written nowhere.
* **Always passes**: an address not on the internet (private, loopback, link-local, 100.64/10) — the office's
  own network, a laptop's VM, the link between offices. So the gate does not yet close an office whose edge sees
  clients as a private address: through ANOTHER office's published door, through docker's userland proxy (IPv6
  to an IPv4-only bridge), on a laptop behind its VM's NAT. On such an office `enforce` changes nothing, and
  trusted intermediaries do not change that: none of those three writes the client's hop (the link proxy passes
  the header on as it came), so trusting their address would let a client name its own. The real address has to
  reach the edge — no userland proxy, a link that appends its peer.
* The address judged is the last `X-Forwarded-For` hop, as for the sign-in limit (`clientIP`): a forged first
  hop changes nothing. With trusted intermediaries (`EDGE_TRUSTED_PROXIES`, v040-113 — an HTTP proxy or a CDN in
  front of the edge that APPENDS its peer) it is the right-most hop that is not one of them; none by default, and
  a range wider than /8 (IPv6 /16) is refused. Every header line is read; a hop with a port, brackets or a zone
  is read as its address, and a hop that is no address is `unknown` — refused in enforce, one shared limit —
  never the edge's own private address. Tests: `access_gate_test.go`, `proxies_test.go`.

## A second step for the accounts that open everything (`second.go`, EXU-46 harvested from Exampleu's office)

`FORWARD_AUTH_SECOND_STEP` (comma-separated sign-in names; empty — the default — is off) names the accounts that
sign in with a code from an authenticator app after the password: RFC 6238 (HMAC-SHA1, 30 s, ±1 step, a code never
accepted twice) or one of ten single-use backup codes. A named account with none yet enrols at its next sign-in —
an `otpauth://` link, the key as text, one code to confirm, the ten backup codes shown once — so turning it on locks
nobody out. Between the password and the code the browser holds a signed five-minute `dgo_step` cookie, never a
session; three wrong codes close a step, an account takes 20 wrong codes a day per address. The address gate answers
`/login` and `/second` first, and a sign-in that ends at the step marks the browser as a device, as the password
alone does. An invitation for a named account is accepted without signing in (the person signs in and enrols), and
ends another account's session in that browser only. The keys and the backup codes' SHA-256 are kept in
`/etc/forward-auth/second` (`FORWARD_AUTH_SECOND_FILE`, 0600); a file that exists and does not read refuses the
step, never «nobody enrolled». A lost phone without its backup codes: `dgo forward-auth second-reset <name>`.
Tests: `second_test.go`.

Said once (the line's second reader, 2026-11-28): enrolment is first-come — a named account with no entry (none
yet, a reset, or a `second` file lost with its volume) is enrolled by whoever next signs in with its password, so
name an account when its person signs in at once, and after a restore see that the file came back. Naming an
account does not end the sessions it already has: sign it out once (`/logout` ends every session of the person).
The wrong-code counts and the last accepted code live in the process, so a restart forgets them.

## The local key — the app on the office's own computer, no password (`localkey.go`, DGO-2793)

Whoever holds the computer an office runs on already holds the office (its CLI runs as root on its store), so the
office's own app on that computer is not asked for a password. Nothing of the sign-in above changes; this is a door
beside it:

- **The key** is a signing pair (Ed25519). The app makes it and keeps the private half in the OS user's own store;
  this service keeps the **public** half only, in `/etc/forward-auth/local-keys` (`FORWARD_AUTH_LOCAL_KEYS_FILE`,
  0600) — one JSON line per key: its id, the account it signs in, a name, the day. A name is one app on one
  computer: a new key under a name the account already has replaces that one, and `add` says which
  (`replaced <id>, which <account> had under the same name`). At most 8 names; a ninth is refused.
- **Enrolment** is an act on the office's machine: `dgo forward-auth local-key add <public key> [account]
  [--name …]` (`-local-key-add`). With no account named, the office's one admin who is a person; several admins,
  an account with no password, or one that signs in with a second step: refused, in words. `local-key list`,
  `local-key revoke <id>` (in force at the key's next use), `local-key door` (the address below).
- **The door** is a second listener, `FORWARD_AUTH_LOCAL_LISTEN` (`:9079` in the compose; declared empty in `.env`
  = no door), published on this machine's loopback only and never routed by the edge. **No fixed host port:**
  Docker picks a free one (`127.0.0.1:${FORWARD_AUTH_LOCAL_PORT:-}:9079`), so this service never fails to start
  over a taken port and two offices on one machine never meet; `local-key door` asks the engine which (by the
  container's name, else through compose) and then asks the door itself, its health question: a published port
  with nobody behind it — the service down, or an office that declared no door, since the compose maps the port
  all the same — is no door, the verb says so, and `add` then enrols nothing.

  | path | what it answers |
  |---|---|
  | `POST /local/hello` `{"id"}` | `{"nonce","until"}` — 60 seconds. Any id gets one the same way: nothing is looked up, nothing is kept. |
  | `POST /local/enter` `{"id","nonce","sig"}` | `sig` = Ed25519 over `dgo-local-key v1\n<origin of the external URL>\n<id>\n<nonce>` → `{"user","cookie":{name,value,url,domain,secure,expires}}`: this service's ordinary session for the key's account, for the app to put in its own cookie store. Anything else: `403 {"error":"refused"}`, one answer for every reason, after the same work. |

  POST + `application/json` only; a request carrying `Origin`, `Referer` or `Sec-Fetch-Site`, or a `Host` that is
  not this machine's loopback, is refused before anything is read — a page open on the same computer can reach
  127.0.0.1, and cannot make that request.
- **No attempt limit, on purpose.** A signature cannot be guessed, so counting wrong answers protects nothing — and
  it would let any program on the machine lock the real key out (an id is no secret, and behind the published port
  every local program has one address). A right answer always opens.
- **A nonce is held nowhere.** It is 32 bytes — its end, random, and an HMAC under a key of this service's own over
  the id it was made for — so the service checks one it is handed back without having kept it: a hello costs no
  memory, and nobody's knocking (not even with the key's own id) pushes the app's nonce out before its answer. Once
  only is kept the other way round: a nonce that carried a RIGHT answer is remembered until it ends, so the answer
  cannot be played again — only the key's holder can add to that list, and only to its own share of it (128 at
  once for one key). A nonce has one spelling: 43 letters, no spare bits.
- **The log** says every use (`signed in by the local key: user= key=`), and a refusal with its reason once a
  minute per address (`local key refused: reason=`, through refusal.go's limit); the caller hears no reason.

Said once: the office's other containers reach the door on the office network; they hold no key. A second step is
not passed (the owner's open decision, DGO-2793). Revoking a key does not end a session it already opened: that
ends at the person's sign-out or its 14 days. The list of spent nonces lives in the process: within the minute a
nonce lives, a restart forgets that its answer was used. An external URL written with a non-ASCII host is signed
for as written, and the app's origin is its punycode: write the host in ASCII. Tests: `localkey_test.go`,
`localkey_hook_test.go` (the verb, with stand-ins for compose and the engine; skipped where there is no bash); the
app's half: `packaging/desktop/src/localkey.js`.

## Use by person (`usage.go`, 0.4 v040-117)

Each request let through for a signed-in person writes, at most once per calendar minute per person and host,
`forward-auth: use: user="…" host="…"` — the host without its port; never the path, never the address. The security
app reads it back as minutes of use (`/api/usage`, the daily account). Before 0.4 the office could not say who used
which app: the edge's log names no user, and this service logged sign-ins only. Volume: one ~90-byte line a minute
per active person and app — with 40 such pairs about 5 MB a day of this container's log (json-file, 3 × 10 MB here).

## Known limits, said once

* **An edge that forwards every client from one address** (a VM's or Docker's userland port-forward —
  the phone's and the Mac's :8080) makes the per-address limit one limit for everybody behind it: a
  stranger on the same network can block a name at that address for a while. The phone has one person
  on it; on a shared network, prefer an edge that sees real client addresses.
* **traefik's access log** records request URLs, so a `dgo_code`, the first-run `code` and an invitation's
  `code` appear in it (an invitation's until it is spent, at most 7 days).
  A `dgo_code` is single-use and good only in the browser that started its round trip; the first-run
  code is printed to the same machine's console anyway. Whoever reads that log is root on the office.
* **Sign-out is kept** (0.4 v040-122): one time per person in `data/forward-auth/state/signouts`
  (`FORWARD_AUTH_SIGNOUT_FILE`, `{"ttl":…,"signouts":{name: unix}}`), read at start, so a restart no longer brings
  back the sessions it ended. Written outside the lock requests read, under the file's own lock, merged with what is
  there; never overwritten when it cannot be read; an entry dated more than 5 minutes ahead is not loaded; one older
  than the longer session life (now or when written) is dropped. It still ends only that person's sessions minted
  before it, and an authentik (migration) cookie is not checked against it — rotating `FORWARD_AUTH_SECRET` ends every
  session for good.
* **A service on the office's network** can call `forward-auth:9078` directly with any `X-Forwarded-For`.

## Wiring it into the edge

Not this file's job, and **not done**: the middleware in `platform-base/traefik/config/` still points
at authentik. The swap and its rollback are steps 6–7 of the design note; nothing in this directory
changes the running office on its own.
