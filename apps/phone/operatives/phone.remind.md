---
id: phone.remind
title: A reminder that rings on the DGO's phone
title_he: תזכורת שמצלצלת בטלפון
when:
  - תזכיר לי
  - תזכיר לי לקנות חלב
  - תשים לי תזכורת
  - אילו תזכורות יש לי בטלפון
  - תבטל את התזכורת
  - remind me to
  - set a reminder on the phone
inputs: {when: "the time the person said, written as ONE of: +15m · +2h · +1d (from now) · 18:30 (the phone's clock: today, or tomorrow once it has passed) · 2026-12-28T09:00 (a date and a time on the phone's clock). No time said: ask «מתי?» once", text: "what to remind of, in the person's own words (up to 500 characters)"}
reaches_people: false
acts: true
herd: true
check: 'it prints «תזכורת <n> נקבעה ל-<date time>» — once'
---
1. Set it with ONE bash command, exactly these three lines (the reminder is JSON between them; a line break in the text is `\n`, a double quote is `\"`):
```
./dgo phone remind <<'REMIND'
{"at": "<when>", "text": "<text>"}
REMIND
```
2. «תזכורת <n> נקבעה ל-<date time>»: it is set, on the phone itself — it comes up there at that time as a notification with the phone's notification sound (a silenced phone shows it without the sound), with no network too, and after the phone restarts. The date and time printed are the phone's own clock: say them back, so a misheard hour is caught now. NEVER run step 1 a second time for one request: two reminders would ring.
3. What waits: `./dgo phone reminders` — a line each: its number, its time, its words. To take one back: `./dgo phone reminder cancel <n>` — it prints «תזכורת <n> בוטלה».
4. Any other line is the phone's word, given as printed. «לא אישר … תזכורות»: the owner has not given «תזכורות» (the notification) on the phone's own «הטלפון» screen — only he can, on the phone. «כבר עברה»: the time said is in the past — ask for the time again. «יש כמה טלפונים»: it names them — ask which, then put `--on <that one>` right after `phone`.
