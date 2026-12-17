---
id: mail.send
title: Send an e-mail
title_he: שליחת מייל
when:
  - שלח מייל ל
  - תשלח מייל ל
  - תכתוב מייל ל
  - תשלח לו במייל
  - send an email to
inputs: {to: "a full e-mail address the person wrote — for a name with no address, ask for the address; never guess one", subject: "a short subject", body: "the text, in the person's language"}
reaches_people: true
acts: true
check: 'the answer carries "id" or "ok": true'
---
1. Send it with ONE bash command, exactly these three lines, each starting at the line's start — the message is JSON between the two MAIL lines (a line break in the body is `\n`, a double quote is `\"`):
```
./dgo mail send <<'MAIL'
{"to": "<to>", "subject": "<subject>", "body": "<body>"}
MAIL
```
The command itself finds the office of the company whose mail sends it: never look for it, never read code first.
2. Say it was sent, with the id it returned — or the answer exactly as it came. A line that says nothing was sent means nothing was sent.
