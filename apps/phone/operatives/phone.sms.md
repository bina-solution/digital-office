---
id: phone.sms
title: Send an SMS from the DGO's phone
title_he: שליחת SMS מהטלפון של הלשכה
when:
  - שלח סמס ל
  - תשלח סמס ל
  - תשלח הודעת SMS ל
  - שלח הודעה מהטלפון ל
  - תשלח לו סמס מהטלפון
  - send an sms to
  - text this number from the phone
inputs: {to: "the phone number the person wrote: digits, with an optional + — for a name with no number, ask for the number; never guess one", text: "the message, in the person's own words (up to 1000 characters)"}
reaches_people: true
acts: true
herd: true
check: 'the first command prints «נשלח אל <to>» — once. The picture of the conversation is the proof to show; `sms list 1 sent` is the proof when the picture is refused'
---
1. Send it with ONE bash command, exactly these three lines, each starting at the line's start — the message is JSON between the two SMS lines (a line break in the text is `\n`, a double quote is `\"`):
```
./dgo phone sms send <<'SMS'
{"to": "<to>", "text": "<text>"}
SMS
```
2. «נשלח אל <to>» is printed only after the phone's own radio took the message: it is sent. NEVER run step 1 a second time for one request, whatever came back. Any other line is the phone's word — give it as printed:
   - «לא אישר»: the owner has not allowed SMS on the phone's own «הטלפון» screen. Only he can, on the phone.
   - «ממתין לאישור הרשת» (pending), «לא ענה», or no answer at all: the phone may still hold the message and send it. Run `./dgo phone sms list 3 sent`: the message is there → it went; not there → say it was not sent, and ask before trying again.
   - «יש כמה טלפונים»: it names them. Ask the person which phone, then put `--on <that one>` right after `phone` in every command here.
3. Show how it happened, from the phone itself: `./dgo phone sms show '<to>'`, then `./dgo phone screen` — it prints the path of a picture of the phone's screen, the message in its conversation. When these two answer «שליטה בטלפון כבויה», the message was still sent: show the line of `./dgo phone sms list 1 sent` instead.
4. Say it was sent and to whom, and give the picture (or that line).
