---
id: phone.open
title: Open an app on the phone, and act on its screen
title_he: פתיחת יישום בטלפון
when:
  - תפתח בטלפון את
  - פתח את היישום בטלפון
  - אילו יישומים מותקנים בטלפון
  - תלחץ בטלפון על
  - open an app on the phone
  - which apps are on the phone
inputs: {app: "the app's name as the person said it — step 1 finds its package"}
reaches_people: false
acts: true
herd: true
check: 'it prints «נפתח: <package>», and `read` names that package as the app in front'
---
1. `./dgo phone apps` — one line per app: its package, then its name. Find the line of the app the person named. No such line: say the phone has no such app, and stop. («יש כמה טלפונים» names them: ask the person which, then put `--on <that one>` right after `phone` in every command here.)
2. `./dgo phone open '<package>'` — it prints «נפתח: <package>».
3. See it: `./dgo phone read` (the app in front and the texts on its screen, each with its `[x,y]`) or `./dgo phone screen` (a picture).
4. To act on what is there, one step at a time, reading the screen again after each: `tap <x> <y>` on a point `read` gave · `type '<text>'` into the field in focus · `key back` · `key home` · `swipe <x1> <y1> <x2> <y2>`. A tap is a person's tap: tap only what the person asked for, and never a button that pays, sends or deletes unless they named it.
