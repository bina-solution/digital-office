# Operating «הטלפון» (the `phone` app)

The phone a DGO runs on, given to that DGO (DGO-3686): the device itself as one of the office's things — its SMS,
calls, installed apps and screen. It exists only on a phone (`requires_host`: Android's /dev/binder), with no
container: the core answers `/a/phone/` in its own process (apps/phone/core) and asks the Android app over a socket
only the app can open (Phone.java, PhoneControl.java).

## What it does

The HTTP API (`/a/phone/api/…`: status, sms, calls, apps, screen, input, contacts, location, reminders, navigate,
log) is in `apps/phone/API.md`, with every body. `at` for a reminder is `+10m` · `+2h` · `+1d`, a full time with its zone, or a
time on the PHONE's clock (`18:30`, `2026-12-28T09:00`). A contact is asked by POST so its name is in no URL.

To use an app on the phone: `apps/open`, then `screen/text` to find what to press (its `at` bounds — tap their middle),
`input` to press or type, and `screen` to show the owner what happened. `key` is home, back, recents or
notifications; `type` sets the text of the field that holds the cursor: tap the field first.

## From another office of the herd

The phone has no shell. Every other office reaches it over the phone's link, by verb (`apps/phone/cli.py`, one
`dgo remote <office> phone <path>` per verb), and Azaria by the operatives `phone.*`:

```bash
./dgo phone status                       # --on <office> when more than one phone is linked · --json
./dgo phone sms send <to> <text…>        # or {"to","text"} on stdin · sms list [N] [inbox|sent] · sms show <to>
./dgo phone call <to> · hangup · calls [N] · apps · open <package>
./dgo phone screen [<file.png>] · read · tap <x> <y> · swipe … · type <text…> · key home|back|…
./dgo phone contacts <name…>             # or {"q"} on stdin (a name nobody should read in `ps`)
./dgo phone location
./dgo phone remind <when> <text…>        # or {"at","text"} on stdin · reminders · reminder cancel <id>
./dgo phone navigate <to…>               # or {"to"} on stdin
./dgo phone log [N]
```

Exit 0 done · 1 the phone refused (its sentence is printed) · 2 usage · 3 no phone answered. `phone` is one of the
herd's `admin_apps`: a link gives it only to an office that names it.

## What the owner gives, on the device

Six things, each by Android's own dialog or settings screen, on the phone's «הטלפון» screen (`dgo://phone`):

- **SMS** (`allowed.sms`): send and read messages.
- **Calls** (`allowed.calls`): dial, end a call, read the call log.
- **«שליטה בטלפון»** (`allowed.control`): Android's accessibility service — opening apps, the screen, input.
- **«אנשי קשר»** (`allowed.contacts`): find a contact's number by name.
- **«מיקום»** (`allowed.location`): where the phone is, asked while the app is NOT on its screen — given in two
  steps, the place and then «כל הזמן» (background location). With the first alone (`allowed.location_in_front`) it
  answers only while one of the app's screens is in front.
- **«תזכורות»** (`allowed.reminders`): the notification a reminder is shown with.

What he has not given answers 403 `{"code": "permission", "needs": "sms"|"calls"|"control"|"contacts"|"location"|
"reminders"}`. Say which is missing and that he gives it on the phone; never try another way. 503 `bridge` means
the app is not running on the phone now; 501 `unsupported` that this Android cannot do it (a screenshot needs
Android 11).

## Approval in place (Azaria's press sheet)

A call or a message asked while Azaria's press sheet is in front on the phone (DGO-4357) is confirmed THERE, by the
owner's tap on «אישור». «ביטול», back, or 30 seconds with no tap answer 403 `{"code": "declined"}` (match on the code) — «לא אושר
בטלפון: … והפעולה לא בוצעה» — and nothing was dialled or sent: do not try again unless he asks again. With the sheet
not in front nothing is asked on the phone. Full text: `API.md`.

## Rules

- **A message and a call reach a person.** Send exactly the text and the number you were given; never add, never
  guess a number. Ten messages and five calls a minute at most: the eleventh answers 429 `rate`.
- **Prove it with the phone's own screen.** After sending, open the phone's messages app and take `screen`: the
  owner asked to see it, not to be told.
- **A name is looked up, never guessed.** «תתקשר לאמא»: `contacts` first — one row is the number, several are a
  question to the owner, none is a request for the number.
- A reminder is set once: a second `remind` for one request rings twice. Its time comes back as the phone's own
  clock reads it — say it back.
- Thirty contact lookups, twenty locations, ten reminders and ten navigations a minute: the next answers 429 `rate`.
- Everything asked is in the log with who asked: numbers and package names, never a message's text, a contact's
  name, a place, a destination or a reminder's words.

## Traps

- A screen an app marks secure (a bank) cannot be captured: `screen` says so, and that is final. Its WORDS still
  come back from `screen/text` — all but a password field's, which is never read.
- `pending` (504) on a message is not a failure: the phone holds it and may still send it. Read
  `sms?box=sent` before any second send. `busy` (429): the phone did nothing; ask again.
- A number is digits and a leading `+`. `*` and `#` are refused: they are the network's own commands.
- Android takes one screenshot a second; a second ask inside it waits a second.
- A sideloaded app on Android 13+ may show «Restricted setting» when «שליטה בטלפון» is switched on: the owner
  opens the app's info screen → ⋮ → «Allow restricted settings», once.
- A tablet with no SIM installs the app: `status.telephony` is false, a call answers `unsupported`, a message
  `failed`. `call` answers ok only once the phone holds the call (3 s at most).
