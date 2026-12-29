# The phone app's HTTP API

Moved here from `AGENT.md` (DGO-4463, 6000-byte budget): every verb with its body. AGENT.md keeps what an agent needs
to act (the CLI, the rules, the traps); this is the reference for code that talks to `/a/phone/` directly.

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
POST /api/contacts/find {"q"}    # the owner's contacts whose name holds q: five at most — name, number, label
GET  /api/location               # where the phone is now: lat, lon, accuracy_m, at (`stale` when it is its last one)
POST /api/reminders {"at","text"}  # a reminder that rings ON the phone at its time, offline and after a restart
GET  /api/reminders              # the ones that have not rung · POST /api/reminders/cancel {"id"}
POST /api/navigate {"to"}        # the phone's navigation app opened on a place: its name, or "lat,lon"
POST /api/do {"run","new","steps"} · /api/do/stop   # a few steps at once, by what is written on things (below)
GET  /api/log?limit=50           # who asked what, and how it ended (never a message's text, a name or a place)
```

`at` is `+10m` · `+2h` · `+1d`, a full time with its zone, or a time on the PHONE's clock (`18:30` — today, or
tomorrow once it has passed — and `2026-12-28T09:00`): the app resolves those, since the core has no time zone
on Android. A contact is asked by POST so its name is in no URL.

## Azaria on the screen (DGO-4493)

`do` is one group, 12 steps at most, and Azaria is seen on the screen doing them: `{"do": "tap", "to": "<what is written on it>"}`,
and `open`, `use`, `hold`, `type`, `enter`, `scroll`, `key`, `wait`, `ask`, `say`, `done`, `stuck` (core/do.go names each
one's fields). `say` is the line on the screen while the step is done, `next` what comes after it. The answer has each
step's `state` — `done`, or why not: `not_found`, `several`, `moved`, `covered`, `unexpected`, `unconfirmed`, `declined`,
`yours`, `permission`, `stopped` — the `screen` after them, and `over` once the run ended (`done`, `stuck`, `touch`, `stop`,
`pay`, `declined`, `writing`, `locked`, `silent`, `failed`, `gone`). A press that sends or deletes is asked on the phone;
one that pays is never made; nothing is pressed in the DGO's own app, in Settings or where a permission is given. Without
a next group within a minute he lets go.

## Approval in place (Azaria's press sheet)

A call or a message asked while Azaria's press sheet is in front on the phone (the assistant button, DGO-4357) is
confirmed THERE: a confirm over the sheet says what, to whom (the contact's name) and the number, and the owner
taps «אישור». «ביטול», back, or 30 seconds with no tap answer 403 `{"code": "declined"}` — «לא אושר בטלפון: … והפעולה
לא בוצעה» — and nothing was dialled or sent: do not try again unless he asks again. (The code tells it from
`status`'s list of rows not given yet, which opens with the same three words.) With the sheet not in front nothing is
asked on the phone, and an act from the group or from another DGO is done as before. Navigation needs no «שליטה
בטלפון» from the sheet either: the app is on the screen, and Android lets it open the maps app.
