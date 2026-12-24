---
id: accounts.list
title: The DGO's accounts — who has one, with which permissions, how each signs in, and who still waits for an invitation
title_he: החשבונות של הלשכה
when:
  - מי יש לו חשבון בלשכה
  - אילו חשבונות יש בלשכה
  - מי עוד לא הוזמן ללשכה
  - מה ההרשאות של כל חשבון
  - accounts list
  - who has an account
inputs: {}
reaches_people: false
link: false
check: 'one line per account: active or not yet in the DGO, its permissions, its user name, the person it is, its ways in, and what it waits for; then the accounts set apart'
---
1. `./dgo accounts list` — read only. It answers in Hebrew, one account per line, the fields divided by `|`.
2. The fields, in order: the state («פעיל», «עוד לא בלשכה»), the permissions («הרשאות מלאות», «חבר/ה»), the user name, the person with the entity id (`ent_…`), the ways in, and what the account waits for.
3. «עוד לא בלשכה» is an account that was prepared and never signed in. The last field says what it waits for, as written: say that, never a guess.
4. The last line, `(apart: …)`, names accounts that cannot sign in (the DGO's agent among them). They are not people: do not count them.
5. One account whole: `./dgo accounts show <name>`.
6. This only reads. An invitation reaches a person: it is `accounts invite`, never sent from here. Never print a mail address or a code.
