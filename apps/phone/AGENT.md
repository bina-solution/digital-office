# Operating «הטלפון» (the `phone` app)

The phone a DGO runs on, given to that DGO (DGO-3686). The Android app is a whole office in one binary; this is
the part of it that makes the device itself one of the office's things: its SMS, its calls, the apps installed on
it, and its screen. It exists only on a phone (app.json `requires_host`: Android's /dev/binder) and has no
container: the office's core answers `/a/phone/` in its own process (packaging/dgo/internal/phone) and asks the
Android app over a socket only the app can open (Phone.java, PhoneControl.java).

## What it does

```bash
GET  /api/status                 # model, Android, battery, network, and `allowed` — what the owner gave
GET  /api/sms?limit=20&box=all   # the last messages (all · inbox · sent)
POST /api/sms/send {"to","text"} # an SMS from the phone's own number — it reaches a person
POST /api/sms/show {"to"}        # the conversation with a number, opened in the phone's messages app
GET  /api/calls?limit=20         # the call log
POST /api/call {"to"}            # a call through the phone's dialer — it reaches a person
POST /api/call/end
GET  /api/apps                   # every app a person can open: name and package
POST /api/apps/open {"package"}  # one of them, opened on the phone
GET  /api/screen                 # the screen now, a PNG (?as=json: the same picture, base64, in the answer)
GET  /api/screen/text            # what is written on it: each item's text, bounds [l,t,r,b], press / edit
POST /api/input {"action":"tap","x","y"} | swipe {x1,y1,x2,y2,ms} | type {text} | key {key}
GET  /api/log?limit=50           # who asked what, and how it ended (never a message's text)
```

To use an app on the phone: `apps/open`, then `screen/text` to find what to press (its `at` bounds — tap their
middle), `input` to press or type, and `screen` to show the owner what happened. `key` is home, back, recents or
notifications. `type` sets the text of the field that holds the cursor: tap the field first.

## From another office of the herd

The phone has no shell. Every other office reaches it over the phone's link, by verb (`apps/phone/cli.py`, one
`dgo remote <office> phone <path>` per verb), and Azaria by the operatives `phone.status`, `phone.sms`,
`phone.call`, `phone.open`, `phone.screen`:

```bash
./dgo phone status                       # --on <office> when more than one phone is linked · --json
./dgo phone sms send <to> <text…>        # or {"to","text"} on stdin · sms list [N] [inbox|sent] · sms show <to>
./dgo phone call <to> · hangup · calls [N] · apps · open <package>
./dgo phone screen [<file.png>] · read · tap <x> <y> · swipe … · type <text…> · key home|back|…
./dgo phone log [N]
```

Exit 0 done · 1 the phone refused (its sentence is printed) · 2 usage · 3 no phone answered. `phone` is one of
the herd's `admin_apps`: a link gives it only to an office that names it.

## What the owner gives, on the device

Three things, each by Android's own dialog or settings screen, on the phone's «הטלפון» screen (`dgo://phone`):

- **SMS** (`allowed.sms`): send and read messages.
- **Calls** (`allowed.calls`): dial, end a call, read the call log.
- **«שליטה בטלפון»** (`allowed.control`): Android's accessibility service — opening apps, the screen, input.

What he has not given answers 403 `{"code": "permission", "needs": "sms"|"calls"|"control"}`. Say which is
missing and that he gives it on the phone; never try another way. 503 `bridge` means the app is not running on
the phone now; 501 `unsupported` that this Android cannot do it (a screenshot needs Android 11).

## Rules

- **A message and a call reach a person.** Send exactly the text and the number you were given; never add, never
  guess a number. Ten messages and five calls a minute at most: the eleventh answers 429 `rate`.
- **Prove it with the phone's own screen.** After sending, open the phone's messages app and take `screen`: the
  owner asked to see how it happened, not to be told.
- Everything asked is in the log with who asked. The log holds numbers and package names, never message text.

## Traps

- A screen an app marks secure (a bank) cannot be captured: `screen` says so, and that is final. Its WORDS still
  come back from `screen/text` (Android protects pixels only) — all but a password field's, which is never read.
- `pending` (504) on a message is not a failure: the phone holds it and may still send it. Read
  `sms?box=sent` before any second send. `busy` (429): the phone did nothing; ask again in a moment.
- A number is digits and a leading `+`. `*` and `#` are refused: dialled, they are the network's own commands.
- Android takes one screenshot a second; a second ask inside it waits and is answered a second later.
- A sideloaded app on Android 13+ may show «Restricted setting» when «שליטה בטלפון» is switched on: the owner
  opens the app's info screen → ⋮ → «Allow restricted settings», once.
- A tablet with no SIM installs the app; `status.telephony` is false, a call answers `unsupported` and a
  message `failed`. `call` answers ok only once the phone holds the call (3 s at most).
