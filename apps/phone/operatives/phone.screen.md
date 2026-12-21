---
id: phone.screen
title: A picture of the phone's screen, and what is written on it
title_he: צילום המסך של הטלפון
when:
  - תצלם את המסך של הטלפון
  - צילום מסך מהטלפון
  - מה רואים עכשיו בטלפון
  - מה כתוב על המסך של הטלפון
  - screenshot of the phone
  - what is on the phone's screen
inputs: {}
reaches_people: false
herd: true
check: 'it prints «צילום המסך:» and a path that ends in .png'
---
1. The picture: `./dgo phone screen` — it prints the path of a PNG of the phone's screen as it is now. Give that file.
2. The words: `./dgo phone read` — the app in front and every text on the screen, each with the point `[x,y]` of its middle.
3. A screen an app marked as secret (a bank) is refused as a picture, or comes out black: say so; it is Android's rule, not a fault. `read` still returns that screen's words — a password field is never read, but a balance or a code on it is. Read such a screen only when the person asked for exactly that, and repeat nothing from it they did not ask for.
4. «שליטה בטלפון כבויה» means the owner has not turned it on (the phone's «הטלפון» screen → הגדרות → נגישות). Only he can. «יש כמה טלפונים»: it names them — ask the person which, then put `--on <that one>` right after `phone`.
