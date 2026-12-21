---
id: phone.call
title: Place a call from the DGO's phone, and end it
title_he: חיוג מהטלפון של הלשכה
when:
  - תתקשר מהטלפון ל
  - חייג מהטלפון ל
  - תחייג ל
  - תנתק את השיחה בטלפון
  - call this number from the phone
  - hang up the phone
inputs: {to: "the phone number the person wrote: digits, with an optional + — for a name with no number, ask for the number; never guess one"}
reaches_people: true
acts: true
herd: true
check: 'it prints «מחייג אל <to>» — once; the picture of the phone shows the call'
---
1. To call: `./dgo phone call '<to>'` — it prints «מחייג אל <to>» only once the phone holds the call. A person's phone rings: call only a number the person asked for, and NEVER run this a second time for one request.
2. Prove it while the call is up: `./dgo phone screen` — a picture of the call on the phone's screen. The call log (`./dgo phone calls 1`) gets its line only when the call ENDS: no line there during a call is normal, not a failure.
3. To end the call that is up: `./dgo phone hangup`.
4. Any other line is the phone's word: give it as printed and do not dial again. «לא אישר» means the owner has not allowed calls on the phone's own «הטלפון» screen. «יש כמה טלפונים»: it names them — ask the person which, then put `--on <that one>` right after `phone`. The phone places the call; the DGO does not speak on it.
