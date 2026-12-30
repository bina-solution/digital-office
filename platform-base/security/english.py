"""english — what this app says in Hebrew, in English, for an office whose language is English (DGO-3868).

The app writes its events, reasons and answers in Hebrew. An English office gets them through this table on the way
OUT: every JSON answer (`app.Said`), the event stream, a notice's twin and the bot's messages. On the way out and not
where each is written, so the rows an office already keeps are English too; a Hebrew office never enters here.

The engine is said.py, shared with the other servers. tests/test_english.py reads this app's sources and fails on a Hebrew
sentence the table does not know.
"""
from __future__ import annotations

import countries
import said

HEBREW = said.HEBREW

#: (Hebrew, English); `{}` holds the same words, in the same order, on both sides; `{1}` names one out of order
SAID = [
    # ── places and addresses (app.Trust.label) ──
    ("לשכה מקושרת · {}", "Linked DGO · {}"),
    ("יישום של הלשכה · {}", "An app of the DGO · {}"),
    ("המחשב הזה, דרך המנוע", "This machine, through the engine"),
    ("המחשב הזה", "This machine"),
    ("שידור ברשת המקומית", "Local network broadcast"),
    ("רשת הספק (CGNAT)", "The provider's network (CGNAT)"),
    ("הרשת הפנימית", "The internal network"),
    ("מקום לא ידוע", "unknown place"),
    ("הלשכה", "the DGO"),
    # ── the services this app asks ──
    ("{} ענה בשגיאה: {}", "{} answered with an error: {}"),
    ("{} ענה בשגיאה", "{} answered with an error"),
    ("אין תשובה מיומן הדלת", "No answer from the door's log"),
    ("אין תשובה משירות ההתראות", "No answer from the notifications service"),
    ("אין תשובה מדף הניהול", "No answer from the management page"),
    ("שירות הקישור", "The link service"),
    ("שירות ההתראות", "The notifications service"),
    ("יומן הדלת", "The door's log"),
    ("חיבורים ומפתחות סירב: HTTP {}", "Connections and keys refused: HTTP {}"),
    ("בוט טלגרם ראשי", "Main Telegram bot"),
    ("היישום לא ניתן לנו על ידי הלשכה הזאת", "This DGO does not give us the app"),
    ("היישום לא מותקן שם, או לא ניתן ללשכה הזאת", "The app is not installed there, or is not given to this DGO"),
    ("{}: המהדורה עוד לא פורסמה", "{}: the edition is not published yet"),
    ("{}: מקור המיקום ענה בשגיאה {} — {}", "{}: the location source answered with error {} — {}"),
    ("{}: מקור המיקום ענה בשגיאה {}", "{}: the location source answered with error {}"),
    ("{}: ההורדה לא הושלמה — {}", "{}: the download did not finish — {}"),
    # ── certificates ──
    ("אימות תעודה: {}", "Certificate validation: {}"),
    ("תעודה: {}", "Certificate: {}"),
    ("הקצה", "the edge"),
    ("תעודת HTTPS פגה בעוד {} ימים: {}", "HTTPS certificate expires in {} days: {}"),
    ("תעודת HTTPS פגה לפני {} ימים: {}", "HTTPS certificate expired {} days ago: {}"),
    ("אין תעודת HTTPS תקפה: {}", "No valid HTTPS certificate: {}"),
    ("{} הלשכה סגורה לזרים ופורט 80 סגור בה, ולכן Let's Encrypt לא מגיעים אליה: הוא נפתח מעצמו רק כשהוא מפנה "
     "ל-https ותו לא (נמדד: {}), או לפי SECURITY_CLOSED_OPEN_PORTS.",
     "{} The DGO is closed to strangers and port 80 is shut, so Let's Encrypt cannot reach it: it opens by itself "
     "only while it does nothing but redirect to https (measured: {}), or as SECURITY_CLOSED_OPEN_PORTS says."),
    ("החידוש האוטומטי לא מצליח כבר כמה ימים. ביום שהיא פגה הכתובת מפסיקה להיפתח.",
     "Automatic renewal has been failing for several days. On the day it expires the address stops opening."),
    ("הכתובת לא נפתחת בלי אזהרה ({}).", "The address does not open without a warning ({})."),
    # ── the address gate ──
    ("מישהו ביקש אישור, אבל הקצה לא העביר את הכתובת שלו",
     "Someone asked for approval, but the edge did not pass on their address"),
    ("שער הכתובות קיבל בקשה שבה הכתובת לא נקראה — מתווך לפני הקצה (EDGE_TRUSTED_PROXIES) לא כותב את הכתובת של מי "
     "שפנה אליו. אין כתובת לאשר; כל בקשה כזאת נדחית.",
     "The address gate got a request whose address could not be read — an intermediary in front of the edge "
     "(EDGE_TRUSTED_PROXIES) does not write the address of whoever reached it. There is no address to approve; every "
     "such request is refused."),
    ("מבקשים אישור להיכנס ללשכה: {}", "Asking for approval to enter the DGO: {}"),
    ("{}. מישהו לחץ «בקש אישור» בכרטיס של שער הכתובות. אם זה מישהו מהמשרד, אשר את הכתובת ל-24 שעות.",
     "{}. Someone pressed «Ask for approval» on the address gate's card. If it is someone of yours, approve the "
     "address for 24 hours."),
    ("לחצו «בקש אישור» בכרטיס של שער הכתובות", "Pressed «Ask for approval» on the address gate's card"),
    ("🔑 בקשת אישור לשער הכתובות · {}", "🔑 Approval request for the address gate · {}"),
    ("🔑 בקשת אישור לשער הכתובות", "🔑 Approval request for the address gate"),
    ("✅ אשר ל-24 שעות", "✅ Allow for 24 hours"),
    ("🚫 התעלם", "🚫 Ignore"),
    ("שליחה לטלגרם נכשלה", "Sending to Telegram failed"),
    ("רשימת הגישה לא נכתבה", "The access list was not written"),
    ("שער הכתובות שכח את כל המכשירים המאושרים", "The address gate forgot every approved device"),
    ("שער הכתובות אוכף: רק כתובת מאושרת רואה את דף הכניסה",
     "The address gate enforces: only an approved address sees the sign-in page"),
    ("שער הכתובות במצב צפייה: אף אחד לא נדחה, ונרשם מי היה נדחה",
     "The address gate only watches: nobody is refused, and who would have been is written down"),
    ("EDGE_TRUSTED_PROXIES: רשומה שהקצה סומך עליה והשער לא",
     "EDGE_TRUSTED_PROXIES: an entry the edge trusts and the gate does not"),
    ("{} רשומות ברשימת המתווכים נדחו כאן (רחבות מ-/8, או לא כתובת) — הקצה עדיין סומך עליהן. הסר אותן מ-.env והפעל את "
     "הקצה מחדש.",
     "{} entries in the intermediaries list were refused here (wider than /8, or not an address) — the edge still "
     "trusts them. Remove them from .env and start the edge again."),
    # ── who came in ──
    ("כניסה ממדינה חדשה: {}", "Sign-in from a new country: {}"),
    ("הכתובת {} התחברה ללשכה ({}) מ־{} ({}) — מדינה שלא נראתה קודם, וההתחברות הזו הצליחה.",
     "The address {} connected to the DGO ({}) from {} ({}) — a country not seen before, and this connection "
     "succeeded."),
    ("כתובת חדשה נכנסה ללשכה: {}", "A new address got into the DGO: {}"),
    ("נכנסו ל־{} מהכתובת {} ({}), כמשתמש {} — כתובת שלא נכנסה לכאן קודם.",
     "Got into {} from the address {} ({}), as the user {} — an address that has not come in here before."),
    ("נכנסו ללשכה מהכתובת {} ({}), כמשתמש {} — כתובת שלא נכנסה לכאן קודם.",
     "Got into the DGO from the address {} ({}), as the user {} — an address that has not come in here before."),
    ("נכנסו ל־{} מהכתובת {} ({}) — כתובת שלא נכנסה לכאן קודם.",
     "Got into {} from the address {} ({}) — an address that has not come in here before."),
    ("נכנסו ללשכה מהכתובת {} ({}) — כתובת שלא נכנסה לכאן קודם.",
     "Got into the DGO from the address {} ({}) — an address that has not come in here before."),
    # ── bans ──
    ("נחסם ידנית: {}", "Blocked by hand: {}"),
    ("נחסם {}", "Blocked {}"),
    ("היה נחסם: {}", "Would have been blocked: {}"),
    ("סריקות שנחסמו ביממה האחרונה: {}", "Scans blocked in the last day: {}"),
    ("האחרונה: {}. {}", "The last: {}. {}"),
    ("{}: {}. חסום ל־{} שעות (עבירה מס׳ {}). {}", "{}: {}. Blocked for {} hours (offence no. {}). {}"),
    ("{}: {}. חסום ל־{} שעות (עבירה מס׳ {}).", "{}: {}. Blocked for {} hours (offence no. {})."),
    ("{}: {}. מצב צפייה — לא נחסם בפועל.", "{}: {}. Watch mode — not actually blocked."),
    ("החסימה של {} הסתיימה", "The block of {} ended"),
    ("החסימה של {} הוסרה", "The block of {} was removed"),
    ("חסימה ידנית", "Blocked by hand"),
    ("ידני", "Manual"),
    ("סריקה", "Scan"),
    ("כניסות שנכשלו", "Failed sign-ins"),
    ("{} כשלונות, {} נתיבי בדיקה: {}", "{} failures, {} probe paths: {}"),
    ("{} כשלונות, {} נתיבי בדיקה", "{} failures, {} probe paths"),
    ("{} ניסיונות כניסה שנכשלו בשם {}", "{} failed sign-in attempts as {}"),
    ("{} ניסיונות כניסה שנכשלו", "{} failed sign-in attempts"),
    # ── rules ──
    ("הותרה {} עד {}", "Allowed {} until {}"),
    ("הותרה {}", "Allowed {}"),
    ("הותרה", "Allowed"),
    ("נחסמה יציאה ל {}", "Outbound blocked to {}"),
    ("אושרה {} · {}", "Approved {} · {}"),
    ("לא אושרה {} · {}", "Not approved {} · {}"),
    ("{} לא אושר", "{} was not approved"),
    ("על ידי {}; בלי אישור היא נפתחת שוב לבד", "By {}; without a confirmation it opens again by itself"),
    ("על ידי {}, ל-{} דקות", "By {}, for {} minutes"),
    ("על ידי {}", "By {}"),
    ("אושר על ידי {}; פורט 80 סגור — תעודות HTTPS לא יתחדשו בזמן שהלשכה סגורה",
     "Confirmed by {}; port 80 is shut — HTTPS certificates will not renew while the DGO is closed"),
    ("אושר על ידי {}", "Confirmed by {}"),
    ("אושר בקבוצת השליטה בטלגרם על ידי {}", "Approved in the Telegram control group by {}"),
    ("אושר בקבוצה של {} על ידי {}", "Approved in the group of {} by {}"),
    ("בקבוצת השליטה בטלגרם, על ידי {}", "In the Telegram control group, by {}"),
    ("בקבוצה של {}, על ידי {}", "In the group of {}, by {}"),
    ("בקבוצה, על ידי {}", "In the group, by {}"),
    # ── the closed office ──
    ("הלשכה נפתחה שוב: הבדיקה הסתיימה בלי אישור", "The DGO is open again: the trial ended without a confirmation"),
    ("הלשכה נפתחה מחדש", "The DGO was opened again"),
    ("הלשכה סגורה לזרים: כתובת שאינה ברשימה לא מקבלת שום תגובה",
     "The DGO is closed to strangers: an address that is not on the list gets no response at all"),
    ("הלשכה נסגרת לזרים לבדיקה של {} דקות", "The DGO closes to strangers for a trial of {} minutes"),
    ("הגדר של הלשכה הורד: אף אחד מבחוץ לא יכול היה לעבור אותו",
     "The DGO's fence was taken down: nobody from outside could have passed it"),
    ("אין כניסה מוצלחת ב-30 הימים האחרונים ואין לשכה מקושרת, ולכן הגדר בליבה ירדה והכניסה של הלשכה שומרת לבד. היא "
     "תעלה שוב מעצמה עם הכניסה הבאה.",
     "There was no successful sign-in in the last 30 days and no linked DGO, so the fence in the kernel came down and "
     "its own sign-in guards it alone. It will come up again by itself with the next sign-in."),
    ("אזור כבית הלשכה דורש את מסד המיקום המלא", "A region as the DGO's home needs the full location database"),
    ("{} לא יימצא כל עוד SECURITY_GEO={}; כתובות האזור לא ייחשבו מהבית. SECURITY_GEO=city פותר.",
     "{} will not be found while SECURITY_GEO={}; the region's addresses will not count as home. SECURITY_GEO=city "
     "solves it."),
    ("כל כתובת מ{} נכנסת ללשכה גם כשהיא סגורה לזרים",
     "Every address from {} gets into the DGO even while it is closed to strangers"),
    ("{} טווחים ממסד המיקום של הלשכה; חסימה עדיין חלה עליהן",
     "{} ranges from the DGO's location database; a block still applies to them"),
    ("מישהו מנסה להתחבר ללשכה: {}", "Someone is trying to connect to the DGO: {}"),
    ("{}. הלשכה סגורה לכתובות לא מוכרות ולא ענתה לו. אם זה אתה או מישהו מהמשרד, אשר. ({})",
     "{}. The DGO is closed to unknown addresses and did not answer. If it is you or someone of yours, "
     "approve. ({})"),
    ("{}. הלשכה סגורה לכתובות לא מוכרות ולא ענתה לו. אם זה אתה או מישהו מהמשרד, אשר.",
     "{}. The DGO is closed to unknown addresses and did not answer. If it is you or someone of yours, "
     "approve."),
    ("🔒 ניסיון כניסה ללשכה", "🔒 An attempt to enter the DGO"),
    ("{}; {} חבילות בלי תשובה.", "{}; {} packets with no answer."),
    ("ברשת של כתובת שכבר נכנסה ללשכה", "On the network of an address that already got into the DGO"),
    ("מנסה שוב ושוב כבר {} שניות — כך נראה אדם, לא סורק",
     "Trying again and again for {} seconds — that is a person, not a scanner"),
    ("מכירים? «אשר ל-24 שעות» פותח לו את הלשכה; כניסה ממנה מחזיקה אותו 30 יום.",
     "Someone you know? «Allow for 24 hours» opens the DGO to them; a sign-in from there keeps it open for 30 days."),
    ("✅ {} מותרת כבר ללא הגבלת זמן — לא שונה דבר", "✅ {} is already allowed with no time limit — nothing changed"),
    ("✅ אושר על ידי {} — {} יכול להיכנס עד {}", "✅ Approved by {} — {} can come in until {}"),
    ("✅ אושר על ידי {} — {} יוכל להיכנס בעוד דקה, ל-24 שעות · {}",
     "✅ Approved by {} — {} can come in within a minute, for 24 hours · {}"),
    ("🚫 {} לא אישר — לא נשאל עליו שוב החודש · {}", "🚫 {} did not approve — it will not be asked about again this month · {}"),
    ("🚫 {} לא אישר — לא נשאל עליו שוב החודש", "🚫 {} did not approve — it will not be asked about again this month"),
    ("בקשת אישור מ{} לא נשלחה לקבוצה: {}", "The approval request from {} was not sent to the group: {}"),
    ("בקשת אישור מ{} נשלחה לקבוצה: {}", "The approval request from {} was sent to the group: {}"),
    ("שם הלשכה והכתובת ארוכים מהמקום שטלגרם נותן לכפתור",
     "The DGO's name and the address are longer than the room Telegram gives a button"),
    # ── the app itself ──
    ("החיישן לא כותב", "The sensor is not writing"),
    ("החיישן של האבטחה הפסיק לעבוד", "The security sensor stopped working"),
    ("החיישן לא כתב כבר יותר משתי דקות: אין מעקב יציאות ואין אכיפת חסימות.",
     "The sensor has not written for more than two minutes: no tracking of outbound traffic and no enforcement of bans."),
    ("חומת האש לא מתעדכנת", "The firewall is not being updated"),
    ("חומת האש מתעדכנת שוב", "The firewall is being updated again"),
    ("החסימות והכתובות המאושרות מוחלות שוב בכל דקה.", "Bans and approved addresses are applied every minute again."),
    ("העדכון האחרון שהוחל: {}. חסימה חדשה או כתובת שאושרה מאז לא מוחלת; מה שהוחל קודם בתוקף עד שיפוג. {}",
     "The last update applied: {}. A ban or an approved address since then is not applied; what was applied before holds until it ends. {}"),
    ("העדכון האחרון שהוחל: {}. חסימה חדשה או כתובת שאושרה מאז לא מוחלת; מה שהוחל קודם בתוקף עד שיפוג.",
     "The last update applied: {}. A ban or an approved address since then is not applied; what was applied before holds until it ends."),
    ("המחשב הופעל מחדש אחרי העדכון האחרון ({}), ולכן כרגע שום חסימה לא בתוקף. {}", "The machine started again after the last update ({}), so no ban is in force now. {}"),
    ("המחשב הופעל מחדש אחרי העדכון האחרון ({}), ולכן כרגע שום חסימה לא בתוקף.", "The machine started again after the last update ({}), so no ban is in force now."),
    ("יומן הקצה", "The edge's log"),
    ("יומן הכניסה", "The sign-ins' log"),
    ("החיישן", "The sensor"),
    ("רשימת הגישה", "The access list"),
    ("שער הכתובות", "The address gate"),
    ("facts.json לא עודכן {} שניות", "facts.json was not updated for {} seconds"),
    ("האבטחה הופעלה במצב צפייה", "Security started in watch mode"),
    ("לומדת את התנועה הרגילה; חסימות נרשמות ולא נאכפות עד שהבעלים עובר לאכיפה.",
     "It learns the usual traffic; blocks are written down and not enforced until the owner turns enforcement on."),
    ("האבטחה עברה לאכיפה", "Security switched to enforcing"),
    ("האבטחה עברה לצפייה", "Security switched to watching"),
    ("סיכום הכניסה ללשכה · {}", "DGO entry summary · {}"),
    ("הדוח של {} נשלח שוב", "The report of {} was sent again"),
    ("נוצר קוד צימוד לקבוצת השליטה", "A pairing code for the control group was made"),
    ("לחיצה בקבוצה לא הושלמה", "A tap in the group did not finish"),
    ("לחיצה בקבוצה לא נלקחה", "A tap in the group was not taken"),
    ("חסימות", "Blocks"),
    ("קישור · {}", "Link · {}"),
    ("אירועי אבטחה", "Security events"),
    # ── why a sign-in failed (app.reason) ──
    ("משתמש לא קיים", "No such user"),
    ("סיסמה שגויה", "Wrong password"),
    ("מפתח לא מתאים", "The key does not match"),
    ("אימות אינטראקטיבי", "Interactive authentication"),
    ("אימות מהמארח", "Host-based authentication"),
    ("אימות GSSAPI", "GSSAPI authentication"),
    ("ניתוק לפני אימות", "Disconnected before authentication"),
    ("באנר לא תקין", "Invalid banner"),
    ("פרוטוקול לא נתמך", "Unsupported protocol"),
    ("בקשה חשודה", "Suspicious request"),
    ("בלי שיטה", "No method"),
    ("המשתמש חסום", "The user is blocked"),
    ("ההתחברות לא הוגדרה", "The sign-in is not set up"),
    ("כניסה שנכשלה", "Failed sign-in"),
    ("כניסה", "Sign-in"),
    # ── what the API refuses ──
    ("לשכה מקושרת יכולה לראות את האבטחה כאן ולא לשנות אותה. השינוי נעשה במסך של הלשכה הזאת.",
     "A linked DGO can see the security here, not change it. The change is made on this DGO's own screen."),
    ("כתובת לא תקינה", "Not a valid address"),
    ("כתובת או טווח לא תקינים", "Not a valid address or range"),
    ("זו כתובת של הלשכה עצמה או של הרשת הפרטית — לא חוסמים אותה.",
     "This is an address of the DGO itself or of the private network — it is not blocked."),
    ("סוג כלל לא מוכר", "Unknown kind of rule"),
    ("חוסמים יציאה רק ליעד ציבורי.", "Outbound is blocked only to a public destination."),
    ("התוקף הוא מספר דקות", "The validity is a number of minutes"),
    ("התוקף הוא מספר שעות", "The validity is a number of hours"),
    ("זו הכתובת שממנה אתה עובד עכשיו, והשער אוכף — הסרה הייתה נועלת אותך בחוץ. כדי להסיר אותה, החזר קודם את השער "
     "לצפייה.",
     "This is the address you are working from now, and the gate enforces — removing it would lock you out. To remove "
     "it, first set the gate back to watching."),
    ("מצב לא מוכר", "Unknown mode"),
    ("הכתובת שממנה אתה עובד עכשיו לא ברשימה — סגירה הייתה נועלת אותך בחוץ.",
     "The address you are working from now is not on the list — closing would lock you out."),
    ("אין דרך לאשר כתובת חדשה מבחוץ: לא מחוברת קבוצת שליטה בטלגרם ואין מדינה פתוחה. חברו קבוצה (dgo security telegram "
     "pair) או שלחו no_way_back: true אם זה מכוון.",
     "There is no way to approve a new address from outside: no Telegram control group is connected and no country is "
     "open. Connect a group (dgo security telegram pair), or send no_way_back: true if this is on purpose."),
    ("היום הוא YYYY-MM-DD", "The day is YYYY-MM-DD"),
    ("הכתובת שממנה אתה עובד עכשיו לא ברשימה, והשער אוכף — שכחת המכשירים הייתה נועלת אותך בחוץ. הוסף אותה קודם.",
     "The address you are working from now is not on the list, and the gate enforces — forgetting the devices would lock "
     "you out. Add it first."),
    ("המצב הוא observe או enforce", "The mode is observe or enforce"),
    ("בלשכה הזאת אין קובץ גישה לשער (SECURITY_ACCESS_FILE) — אכיפה לא הייתה סוגרת דבר.",
     "This DGO has no access file for the gate (SECURITY_ACCESS_FILE) — enforcing would close nothing."),
    ("הכתובת שממנה אתה עובד עכשיו לא ברשימה לזמן שמספיק — אכיפה הייתה נועלת אותך בחוץ. אשר אותה קודם לזמן ארוך יותר.",
     "The address you are working from now is not on the list for long enough — enforcing would lock you out. Approve it "
     "for longer first."),
    ("אין דוח שמור ל-{}: הלשכה לא הייתה למעלה בשעה {}, או שהיום עוד לא הגיע אליה.",
     "No report is kept for {}: the DGO was not up at {}, or the day has not reached it yet."),
    ("אין דוח שמור ל-{}", "No report is kept for {}"),
    ("הדוח המלא נשמר 35 יום; זה הדוח הסופר.", "The full report is kept 35 days; this is the counted one."),
    ("בקשות האישור יוצאות לקבוצה «{}» דרך הבוט של הקבוצה; אין מה לצמד. בוט משלה: ממלאים את המשבצת {} ומבקשים קוד שוב.",
     "Approval requests go to the group «{}» through the group's bot; there is nothing to pair. For a bot of its own: "
     "fill the slot {} and ask for a code again."),
    ("SECURITY_TELEGRAM_CHAT קובע את הקבוצה; אין מה לצמד.", "SECURITY_TELEGRAM_CHAT sets the group; there is nothing to pair."),
    ("גוף הבקשה הוא callback_query של טלגרם (JSON)", "The request's body is a Telegram callback_query (JSON)"),
    ("לא נמצא", "Not found"),
    # ── the Telegram bot (tgbot.py) ──
    ("✅ הקבוצה הזאת היא עכשיו קבוצת השליטה והבקרה של הלשכה.", "✅ This group is now the DGO's control group."),
    ("כל ניסיון להיכנס ללשכה כשהיא סגורה לזרים יגיע לכאן עם כפתור «אשר ל-24 שעות», וכל אחד בקבוצה יכול לאשר.",
     "Every attempt to enter the DGO while it is closed to strangers comes here with the button «Allow for 24 "
     "hours», and anyone in the group can approve."),
    ("פעם ביום יגיע לכאן גם הסיכום היומי של הכניסה.", "Once a day the sign-ins' daily summary comes here too."),
    ("כדי שהקבוצה הזאת תהיה קבוצת השליטה והבקרה של הלשכה, כתבו כאן ‎/pair ואחריו הקוד שמופיע בלשכה (מסך האבטחה, "
     "או ‎dgo security telegram pair‎). עד אז הבוט לא שולח לכאן כלום.",
     "To make this group the DGO's control group, write here /pair and then the code the DGO shows (the security "
     "screen, or dgo security telegram pair). Until then the bot sends nothing here."),
    ("בוט הטלגרם נותק", "The Telegram bot was disconnected"),
    ("אין טוקן במשבצת שלו בחיבורים ומפתחות.", "There is no token in its slot in Connections and Keys."),
    ("הטוקן לא תקין — טלגרם לא מכיר אותו", "The token is not valid — Telegram does not know it"),
    ("הטוקן לא תקין יותר — טלגרם לא מכיר אותו", "The token is no longer valid — Telegram does not know it"),
    ("טלגרם סירב: {}", "Telegram refused: {}"),
    ("בוט הטלגרם לא מתחבר", "The Telegram bot does not connect"),
    ("טלגרם לא ענה — אין חיבור ל-api.telegram.org", "Telegram did not answer — no connection to api.telegram.org"),
    ("בקשות האישור יוצאות לקבוצה «{}» דרך הבוט שלה @{}", "Approval requests go to the group «{}» through its bot @{}"),
    ("למשבצת של בוט האבטחה אין טוקן, אז הלשכה שולחת דרך הבוט של הקבוצה; כפתור «אשר» בקבוצה מאשר את הכתובת. בוט משלה: "
     "ממלאים את המשבצת security-telegram-bot-token.",
     "The security bot's slot has no token, so the DGO sends through the group's bot; «Approve» in the group "
     "approves the address. A bot of its own: fill the slot security-telegram-bot-token."),
    ("בוט טלגרם חדש: @{} — הקבוצה של הבוט הקודם שוחררה", "A new Telegram bot: @{} — the previous bot's group was released"),
    ("מוסיפים את הבוט החדש לקבוצת השליטה ומצמדים אותה בקוד חדש.",
     "Add the new bot to the control group and pair it with a new code."),
    ("בוט הטלגרם מחובר: @{}", "The Telegram bot is connected: @{}"),
    ("קבוצת השליטה: {}", "Control group: {}"),
    ("עכשיו מוסיפים את @{} לקבוצת השליטה והבקרה בטלגרם.", "Now add @{} to the control group in Telegram."),
    ("קוד הצימוד של הבוט בוטל: נוחש לא נכון 5 פעמים", "The bot's pairing code was cancelled: guessed wrong 5 times"),
    ("מישהו בקבוצה שהבוט צורף אליה ניחש קודים. אם זה לא אתם, אין מה לעשות; אם כן — מבקשים קוד חדש.",
     "Someone in a group the bot was added to guessed codes. If it was not you, there is nothing to do; if it was, ask "
     "for a new code."),
    ("הבוט חיכה כאן לקוד שלא הגיע, ויוצא.", "The bot waited here for a code that did not come, and is leaving."),
    ("בוט הטלגרם צורף לקבוצה «{}» ומחכה לקוד", "The Telegram bot was added to the group «{}» and waits for a code"),
    ("צירף אותו: {}. הקבוצה תהיה קבוצת השליטה רק אחרי ‎/pair עם הקוד שהלשכה מציגה.",
     "Added by: {}. The group becomes the control group only after /pair with the code the DGO shows."),
    ("{}, קוד מ-{}", "{}, code from {}"),
    ("יותר מדי קודים שגויים — הבוט יוצא מהקבוצה.", "Too many wrong codes — the bot is leaving the group."),
    ("בוט הטלגרם יצא מ«{}» אחרי {} קודים שגויים", "The Telegram bot left «{}» after {} wrong codes"),
    ("הקוד לא נכון או שפג תוקפו. מבקשים קוד חדש בלשכה.", "The code is wrong or has expired. Ask for a new one in the DGO."),
    ("הבוט הזה משרת כבר את קבוצת השליטה של הלשכה, ויוצא מכאן.",
     "This bot already serves the DGO's control group, and is leaving."),
    ("בוט הטלגרם צורף לקבוצה אחרת ויצא ממנה: «{}»", "The Telegram bot was added to another group and left it: «{}»"),
    ("צירף אותו: {}. קבוצת השליטה נשארה {}.", "Added by: {}. The control group stays {}."),
    ("צירף אותו: {}.", "Added by: {}."),
    ("קבוצת השליטה והבקרה בטלגרם: {}", "The control group in Telegram: {}"),
    ("הבוט צורף על ידי {}. מעכשיו כל ניסיון כניסה מגיע לשם עם כפתור אישור.",
     "The bot was added by {}. From now on every attempt to get in arrives there with an approve button."),
    ("בוט הטלגרם הוצא מקבוצת השליטה {}", "The Telegram bot was removed from the control group {}"),
    ("על ידי {}. ניסיונות כניסה חוזרים להתראה בטלפון עד שהבוט יצורף לקבוצה.",
     "By {}. Attempts to get in go back to phone notices until the bot is added to a group."),
    ("הבוט הזה מחובר כבר למקום אחר (webhook או לשכה אחרת) — צריך בוט משלה",
     "This bot is already connected somewhere else (a webhook or another DGO) — it needs a bot of its own"),
    ("בוט הטלגרם הפסיק לעבוד", "The Telegram bot stopped working"),
    ("שלום, אני הבוט של הלשכה. כדי שאעבוד מצרפים אותי לקבוצת השליטה והבקרה.",
     "Hello, I am the DGO's bot. To put me to work, add me to the control group."),
    ("האישור נרשם, אבל ההודעה בקבוצה לא עודכנה", "The approval was saved, but the message in the group was not updated"),
    ("{} — טלגרם: {}", "{} — Telegram: {}"),
    ("זה לא מקבוצת השליטה", "This is not from the control group"),
]


#: a country is known by the flag beside it, as countries.name writes it: «ירדן» and «ישראל» alone are people's names
_PLACES = {he: countries.EN[cc] for cc, he in countries.HE.items() if cc in countries.EN}
_PLACES.update({he: countries.REGIONS_EN[c] for c, he in countries.REGIONS_HE.items() if c in countries.REGIONS_EN})
english = said.table(SAID, _PLACES)


def walk(v):
    """A JSON answer in English (said.walk)."""
    return said.walk(v, english)
