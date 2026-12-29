---
id: phone.contacts
title: Find a contact's number on the DGO's phone
title_he: מציאת מספר של איש קשר בטלפון
when:
  - מה המספר של
  - תמצא לי את המספר של
  - יש לי באנשי הקשר את
  - מי זה באנשי הקשר
  - what is the number of
  - find a contact on the phone
inputs: {name: "the name as the person said it, or a part of it"}
reaches_people: false
herd: true
check: 'a line per contact — its name, its label, its number — or «אין בטלפון איש קשר בשם הזה»'
---
1. With ONE bash command, exactly these three lines (the name is JSON between them; a double quote in it is `\"`):
```
./dgo phone contacts <<'WHO'
{"q": "<name>"}
WHO
```
2. It prints at most five lines, the nearest name first: the name, its label («נייד», «בית»), its number. Give them as printed. «… ויש עוד»: more contacts hold these letters — ask for a fuller name. One contact with two numbers is two lines.
3. «אין בטלפון איש קשר בשם הזה»: say so; never make a number up, and never answer from memory of an earlier conversation. «לא אישר … אנשי הקשר»: the owner has not given «אנשי קשר» on the phone's own «הטלפון» screen — only he can, on the phone. «יש כמה טלפונים»: it names them — ask which, then put `--on <that one>` right after `phone`.
4. A contact's name and number are the owner's own: give them to him, and to nobody else unless he asked for that.
