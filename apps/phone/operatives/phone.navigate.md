---
id: phone.navigate
title: Open the phone's navigation app on a destination
title_he: פתיחת ניווט בטלפון אל יעד
when:
  - תנווט אותי ל
  - תפתח לי ניווט ל
  - קח אותי ל
  - תפתח וויז ל
  - navigate me to
  - open directions on the phone to
inputs: {to: "the destination: a place's name or an address as the person said it, or a point as two numbers — <lat>,<lon>"}
reaches_people: false
acts: true
herd: true
check: 'it prints «הניווט נפתח בטלפון: <to>»'
---
1. With ONE bash command, exactly these three lines (the destination is JSON between them; a double quote in it is `\"`):
```
./dgo phone navigate <<'TO'
{"to": "<to>"}
TO
```
2. «הניווט נפתח בטלפון: <to> (<app>)»: the phone's maps app is open on that place, on the phone's screen — the person presses «התחל» there; the DGO does not drive. When the line ends «הטלפון שואל באיזה יישום לנווט», the phone has several maps apps and its owner chooses one on its screen, once.
3. A place the person named by what it is («למוסך הקרוב»), not by its name: find the place first (`phone.location` gives where he is), then navigate to its name and address, or to its point.
4. Any other line is the phone's word, given as printed. «"שליטה בטלפון" כבויה» (the phone prints the name in «»): the phone opens a screen from behind only with «שליטה בטלפון», which the owner switches on on the phone's own «הטלפון» screen — from Azaria's press sheet, which is on the screen, it is not needed. «אין בטלפון יישום ניווט»: say so. «יש כמה טלפונים»: it names them — ask which, then put `--on <that one>` right after `phone`.
