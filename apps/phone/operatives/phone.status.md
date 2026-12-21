---
id: phone.status
title: The DGO's phone — what it is, and what its owner allowed
title_he: מצב הטלפון של הלשכה
when:
  - מה מצב הטלפון
  - הטלפון מחובר
  - כמה סוללה יש בטלפון
  - מה מותר ללשכה בטלפון
  - phone status
  - is the phone connected
inputs: {}
reaches_people: false
herd: true
check: 'a line with the model and the battery, then a line that starts «מותר:»'
---
1. `./dgo phone status` — «יש כמה טלפונים» names them: ask the person which, then `./dgo phone --on <that one> status`.
2. Answer with its lines as they are: the model, Android, battery and network; what is allowed (SMS, calls, «שליטה בטלפון»); and what the owner has not allowed yet.
3. Exit 3 with «אין דרך אל הטלפון» means the phone is off, asleep with no network, or its link is down: say that, and that it comes back by itself when the phone is on a network. Nothing here turns a permission on — the owner does, on the phone's own «הטלפון» screen.
