---
id: group.status
title: Is the office's group working — Azaria answering in it, what waits, and why not
title_he: מצב הקבוצה של הלשכה
when:
  - הקבוצה עובדת
  - עזריה עונה בקבוצה
  - מה מצב הקבוצה בטלגרם
  - למה לא ענו לי בקבוצה
  - group status
inputs: {}
reaches_people: false
check: 'one line: works / something waits / down, with the first reason as it is; then the open requests count'
---
1. The channel, graded: here `./dgo azaria-group status --json`; linked: `./dgo remote <office> azaria-group /api/status --timeout 60`.
2. `grade` is ok, waits or down. Say it in one line with the first entry of `problems` as it is written — never a guess of your own. Down with «no relay status» means nothing hands the group's messages on in that office.
3. Then the desk: `relay.desk.open` requests open, `relay.desk.unanswered` nobody answered, `relay.desk.overdue` promises past due — numbers as they are.
4. Settings explain a quiet group ONLY when `enforced` is true (the relay runs as this app's service and reads them, azg-301): then `settings.azaria.on` false means Azaria is switched off there, and `settings.azaria.mode` «addressed» means she answers only «עזריה …», @bot, /ask or a reply to her. While `enforced` is false the switches are saved but not yet obeyed — never give them as the cause.
5. Never send anything into the group from here, and never print a token.
