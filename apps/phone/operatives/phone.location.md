---
id: phone.location
title: Where the DGO's phone is now
title_he: המיקום של הטלפון עכשיו
when:
  - איפה אני עכשיו
  - איפה הטלפון
  - מה קרוב אליי
  - תמצא לי מוסך קרוב
  - איפה אני יכול לקנות משהו לשתות פה
  - where is the phone
  - what is near me
inputs: {}
reaches_people: false
herd: true
check: 'one line: «<lat>,<lon>  דיוק <n> מ׳  <date time>»'
---
1. `./dgo phone location` — one line: the latitude and longitude, how exact it is in metres, and when the phone measured it. It can take up to 20 seconds.
2. That point is «כאן», «פה», «קרוב אליי» and «מהמקום שאני נמצא בו»: use the two numbers themselves in whatever is asked next — a search for a place near them, a route that starts at them. To take the person there on the phone: the operative `phone.navigate`.
3. «(המיקום האחרון שהטלפון ידע, לא של עכשיו)» at the end of the line: the phone found no new fix (indoors, no reception) and gave its last one — say from when it is, and do not present it as now.
4. Any other line is the phone's word, given as printed. «לא אישר … המיקום»: the owner has not given «מיקום» with «כל הזמן» on the phone's own «הטלפון» screen — only he can, on the phone; never estimate where he is another way (an address of the network, an old message). «יש כמה טלפונים»: it names them — ask which, then put `--on <that one>` right after `phone`.
5. Where the owner is, is his own: say it to him, and to nobody else unless he asked for that.
