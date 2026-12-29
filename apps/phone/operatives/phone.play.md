---
id: phone.play
title: Play a song on the phone
title_he: ניגון שיר בטלפון
when:
  - תנגן את השיר
  - תשים לי שיר של
  - תפעיל מוזיקה
  - play the song
  - put on some music by
inputs: {song: "the song and who sings it, as the person said it"}
reaches_people: false
acts: true
herd: true
check: 'it prints «התבקש בטלפון: » and the title and the singer of the song'
---
1. At once, with no search and no question first — ONE bash command, exactly these three lines, the song as it was said:
```
./dgo knesset-cloud play - <<'Q'
<song>
Q
```
2. «התבקש בטלפון: <title> — <singer>»: the song was found by its id and the phone was asked to play it. Say that title and singer, in one line. «לא בטוח שזה השיר שביקשת» before it: say it is the nearest found, and ask for the singer or a line of it. Never claim it is heard: the volume is not known here. «החיפוש החי לא ענה» or «לא נמצא שיר כזה»: ask the phone's own search instead — `./dgo phone use music play`, with `{"q": "<song>"}` on stdin the same way; it may stop at a list of results, so say it was only asked.
3. «גרסת היישום שבטלפון עוד לא מכירה»: the phone's app is older than this act. Do it by the screen, reading with `./dgo phone read` after each step: `open com.google.android.apps.youtube.music`, tap «Search» («חיפוש») and then its field, type the song with `./dgo phone type "$(cat <<'Q'` , the song on its own line, `Q` , `)"` (a quote in its name then breaks nothing), and tap the first row under which «Song •» («שיר •») is written. Then say the phone's app waits for an update.
4. Another line is the phone's word, given as printed. «יש כמה טלפונים»: ask which, then `./dgo phone --on <that one> use music play`, the song on stdin as above.
