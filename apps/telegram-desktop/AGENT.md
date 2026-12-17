# Operating «טלגרם דסקטופ» (the `telegram-desktop` app)

Telegram Desktop, the official client, inside the office (msg 2184, DGO-2690; context/dgo/wrapped-official-app.md):
its screen is the console's tile (Telegram Desktop under Selkies, behind the front door), signed in to the owner's
account. Its sign-in (tdata) lives in the volume `telegram_desktop_home`. amd64 only: the image takes Telegram's
x64 Linux build.

THE SCREEN. Its headless side is the office's `telegram` app (app.json `wraps.headless_app`): Telethon over MTProto
with the user account and the bots of the vault, behind `telegram.v1`. Agents and automations call THAT app —
`./dgo telegram …`, its /api, the stream `dgo:flow:telegram` — never this screen. Which accounts and bots are
connected, and whether Telegram answers for each, is «מה מחובר» on the telegram app's screen (GET /api/connections).

## What you can do from here

```bash
./dgo telegram-desktop status [--json]   # the screen is up, Telegram runs under it, a sign-in is kept
```

`status` asks the image's own `telegram-desktop-health` (desktop/health), which is also the container's
healthcheck. The front door admits only the edge and the console, so a probe by URL from anywhere else reads 403.

## Rules

- Signing in is the owner's, on the screen: his phone number and the code Telegram sends to his app (or a QR he
  scans from another screen). Never end the session, and never type a code for him.
- Never read tdata from outside the client: it is the account's key.

## Traps

- The image is the version: Telegram's updater is told not to fetch and cannot write /opt/Telegram. A new
  Telegram is an edit of TG_VERSION and TG_SHA256 in Dockerfile.desktop and a rebuild.
- A new volume is a new device: the owner signs in again.
