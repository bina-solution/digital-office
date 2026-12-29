---
id: phone.call
title: Place a call from the DGO's phone, and end it
title_he: חיוג מהטלפון של הלשכה
when:
  - תתקשר מהטלפון ל
  - חייג מהטלפון ל
  - תחייג ל
  - תתקשר לאמא
  - תנתק את השיחה בטלפון
  - call this number from the phone
  - hang up the phone
inputs: {to: "the phone number the person wrote (digits, with an optional +), or the NAME they said — step 1 finds a name's number in the phone's contacts; never guess a number"}
reaches_people: true
acts: true
herd: true
check: 'it prints «מחייג אל <to>» — once; the picture of the phone shows the call'
---
1. A name and no number («תתקשר לאמא»): look it up first, with ONE bash command, exactly these three lines (the name is JSON between them; a double quote in it is `\"`):
```
./dgo phone contacts <<'WHO'
{"q": "<name>"}
WHO
```
   It prints a line per contact: the name, its label, its number. ONE line: that is the number. SEVERAL lines: say them (name and label) and ask the person which — call only the one they choose. «אין בטלפון איש קשר בשם הזה», or «לא אישר … אנשי הקשר» (the owner has not given «אנשי קשר» on the phone's own «הטלפון» screen): say so and ask for the number. Never pick «the likely one», never dial a number nobody chose.
2. To call: `./dgo phone call '<to>'` — it prints «מחייג אל <to>» only once the phone holds the call. A person's phone rings: call only a number the person asked for, and NEVER run this a second time for one request.
3. Prove it while the call is up: `./dgo phone screen` — a picture of the call on the phone's screen. The call log (`./dgo phone calls 1`) gets its line only when the call ENDS: no line there during a call is normal, not a failure.
4. To end the call that is up: `./dgo phone hangup`.
5. Any other line is the phone's word: give it as printed and do not dial again. «לא אושר בטלפון: הבעלים בחר שלא» or «לא אושר בטלפון: «אישור» לא נלחץ בתוך 30 שניות» (ending «והפעולה לא בוצעה»): the owner was asked on the phone's own screen — he spoke from Azaria's press sheet — and chose no, or did not tap «אישור» in time; nothing was dialled, and it is dialled again only when he asks again. It is not the line of `./dgo phone status` that lists what the owner has not given yet («לא אושר בטלפון: <rows> — מאשרים במסך «הטלפון»»). «לא אישר» means the owner has not allowed calls on the phone's own «הטלפון» screen. «יש כמה טלפונים»: it names them — ask the person which, then put `--on <that one>` right after `phone`. The phone places the call; the DGO does not speak on it.
