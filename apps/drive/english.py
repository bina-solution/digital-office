"""english — what «קבצים» and its engines say in Hebrew, in English, for an office whose language is English (DGO-3868).

A person hears the engines (drive-local, drive-google, drive-host) only through this app, so one table holds all four.
A drive's answers are full of people's own names (files, folders, accounts), so only the keys that carry a SENTENCE
(SAYS) are put through it, and whole a provider's or an engine's card. The engine is said.py; test_english.py reads the
sources of the four and fails on a Hebrew sentence this table lacks.
"""
from __future__ import annotations

import os

import said

#: the keys of an answer that carry a sentence of ours, and the ones whose value is all ours (a card of a provider)
SAYS = ("error", "reason", "warning", "message")
CARDS = ("providers", "engines")

SAID = [
    # ── drive ──
    ("העלאת קובץ {} ({} KB)", "File upload {} ({} KB)"),
    ("נתיב לא תקין", "Not a valid path"),
    ("הבקשה גדולה מדי", "The request is too large"),
    ("{} — לא ניתן למצוא את הפרופיל {}", "{} — the profile {} cannot be found"),
    ("מפתח הפרופיל אינו תקף", "The profile's key is not valid"),
    ("החיבור הזה אינו תומך ב{}", "This connection does not support {}"),
    ("הקובץ גדול מהמותר ({} MB)", "The file is larger than allowed ({} MB)"),
    ("שגיאה פנימית בדרייב — הפעולה לא בוצעה", "An internal error in the drive — nothing was done"),
    ("פרטי קובץ", "file details"),
    ("הקובץ אינו קיים", "The file does not exist"),
    ("תצוגות מדיה", "media views"),
    ("תמונות ממוזערות", "thumbnails"),
    ("אין תמונה לקובץ הזה", "This file has no picture"),
    ("אין גל קול לקובץ הזה", "This file has no sound wave"),
    ("גל הקול עוד לא נמדד", "The sound wave has not been measured yet"),
    ("נתיבים", "paths"),
    ("החיבור הזה אינו תומך בסימון בכוכב", "This connection does not support stars"),
    ("החיבור הזה אינו מדווח על נפח", "This connection does not report its size"),
    ("נוצרה תיקייה", "Folder created"),
    ("נוצרה תיקייה {}", "Folder created {}"),
    ("החיבור הזה מקבל קבצים עד 64 MB", "This connection takes files of up to 64 MB"),
    ("האחסון דחה את הקובץ", "The storage refused the file"),
    ("הקובץ גדול מהמותר באחסון — הקובץ לא נשמר", "The file is larger than the storage allows — it was not saved"),
    ("האחסון לא קיבל את הקובץ (שגיאה {}) — הקובץ לא נשמר", "The storage did not take the file (error {}) — it was not saved"),
    ("שירות האחסון אינו עונה כרגע — הקובץ לא נשמר. נסו שוב בעוד רגע",
     "The storage service does not answer now — the file was not saved. Try again in a moment"),
    ("קובץ ריק", "An empty file"),
    ("שמירת הקובץ נכשלה", "Saving the file failed"),
    ("Upload-Offset חסר", "Upload-Offset is missing"),
    ("שוחזרו מהאשפה {} פריטים", "{} items restored from the trash"),
    ("הועברו לאשפה {} פריטים", "{} items moved to the trash"),
    ("מחיקה לצמיתות", "deleting for good"),
    ("נמחקו לצמיתות {} פריטים", "{} items deleted for good"),
    ("אין כלום בנתיב {}", "There is nothing at the path {}"),
    ("אין קובץ בנתיב הזה", "There is no file at this path"),
    ("PUT שומר את הקובץ עצמו, ומה שהגיע הוא טופס. שלחו את הבתים של הקובץ (או POST /api/upload לטופס). לא נשמר כלום ושום קובץ לא הוחלף.",
     "PUT saves the file itself, and what came is a form. Send the file's bytes (or POST /api/upload for a form). Nothing "
     "was saved and no file was replaced."),
    ("הקובץ גדול מהמותר", "The file is larger than allowed"),
    ("לא התקבל תוכן לקובץ {}, ולכן לא נשמר כלום ושום קובץ לא הוחלף. קובץ ריק בכוונה: empty=1 בכתובת (ב-dgo drive put: \u200e--empty)",
     "No content came for the file {}, so nothing was saved and no file was replaced. An empty file on purpose: empty=1 "
     "in the address (in dgo drive put: --empty)"),
    ("כבר יש פריט בנתיב {}", "There is already an item at the path {}"),
    ("הקובץ החדש לא קיבל את השם {}; הקובץ הקודם נשאר במקומו", "The new file did not get the name {}; the previous file stays in its place"),
    ("החשבון שנבחר אינו זמין", "The chosen account is not available"),
    ("אין מנוע קבצים פעיל לחשבון מסוג {} — המנוע אינו מותקן או אינו עונה", "No file engine runs for an account of the kind {} — it is not installed, or does not answer"),
    ("אין מנוע קבצים פעיל לחשבון מסוג {}", "No file engine runs for an account of the kind {}"),
    ("מנוע הקבצים {} אינו עונה — החשבון לא חובר", "The file engine {} does not answer — the account was not connected"),
    ("מנוע הקבצים {} אינו עונה — החשבון לא נותק", "The file engine {} does not answer — the account was not disconnected"),
    ("מנוע קבצים של הלשכה אינו עונה כרגע — החשבון לא נותק. נסו שוב בעוד רגע.",
     "A file engine of the DGO does not answer now — the account was not disconnected. Try again in a moment."),
    ("אין מנוע קבצים פעיל שמתחבר דרך {}", "No file engine that connects through {} is running"),
    ("ההתחברות לא נפתחה", "The sign-in did not open"),
    ("ההתחברות ל־{} לא נפתחה", "The sign-in to {} did not open"),
    ("חסרה כתובת החזרה של המסך — ההתחברות ל־{} לא נפתחה.", "The screen's return address is missing — the sign-in to {} did not open."),
    ("שירות החשבונות של הלשכה אינו עונה — ההתחברות ל־{} לא נפתחה. נסו שוב בעוד רגע.",
     "The DGO's accounts service does not answer — the sign-in to {} did not open. Try again in a moment."),
    ("שירות החשבונות של הלשכה אינו עונה", "The DGO's accounts service does not answer"),
    ("כתובת ההסכמה שהתקבלה אינה של הסכמה חתומה ומאובטחת — ההתחברות ל־{} לא נפתחה.",
     "The consent address that came is not of a signed, secure consent — the sign-in to {} did not open."),
    ("מחבר את החשבון", "Connecting the account"),
    ("מחבר את החשבון…", "Connecting the account…"),
    ("החשבון נבדק ונשמר בלשכה.", "The account is being checked and saved in the DGO."),
    ("לא ידוע אם החשבון נשמר. אפשר לטעון את החלון מחדש, או לחזור למסך.",
     "It is not known whether the account was saved. You can reload this window, or go back to the screen."),
    ("סגירת החלון", "Close the window"),
    ("ההתחברות בוטלה", "The sign-in was cancelled"),
    ("לא נוסף חשבון. אפשר לנסות שוב מתי שרוצים.", "No account was added. You can try again whenever you like."),
    ("החשבון לא נשמר. נסו להתחבר שוב.", "The account was not saved. Try to sign in again."),
    ("החשבון לא חובר", "The account was not connected"),
    ("החשבון זמין עכשיו בלשכה.", "The account is now available in the DGO."),
    ("החשבון חובר", "The account is connected"),
    ("שירות החשבונות אינו זמין", "The accounts service is not available"),
    ("חיבור שאינו זמין", "A connection that is not available"),
    ("{} — לא ניתן לאמת את הכונן {}", "{} — the drive {} cannot be verified"),
    ("לא ניתן לקבוע את חשבון ברירת המחדל: {}", "The default account cannot be set: {}"),
    ("הדרייב עדיין מאתחל — לא נוצר עדיין אף פרופיל. נסה שוב בעוד רגע.", "The drive is still starting — no profile has been made yet. Try again in a moment."),
    ("לא ניתן לאמת את החשבון שנבחר ({}): {}", "The chosen account cannot be verified ({}): {}"),
    ("החשבון שנבחר ({}) אינו קיים יותר. בחר חשבון אחר או חבר אותו מחדש.",
     "The chosen account ({}) no longer exists. Choose another account, or connect it again."),
    ("מנוע הקבצים {} ענה HTTP {} בלי תשובה", "The file engine {} answered HTTP {} with no answer in it"),
    ("מנוע הקבצים {} ענה HTTP {}", "The file engine {} answered HTTP {}"),
    ("מנוע הקבצים {} אינו פועל בלשכה הזו", "The file engine {} does not run in this DGO"),
    ("מנוע הקבצים {} אינו עונה — נסו שוב בעוד רגע", "The file engine {} does not answer — try again in a moment"),
    ("מנוע הקבצים {} לא קיבל את הקובץ — נסו שוב בעוד רגע", "The file engine {} did not take the file — try again in a moment"),
    ("מנוע הקבצים {} אינו עונה כרגע", "The file engine {} does not answer now"),
    ("מנוע הקבצים {} {} — נסו שוב בעוד רגע", "The file engine {} {} — try again in a moment"),
    ("מנוע הקבצים של החשבון הזה אינו פועל בלשכה", "This account's file engine does not run in the DGO"),
    ("החיבור של הלשכה לדרייב הזה מאפשר קריאה בלבד — הקובץ לא נשמר בדרייב. כדי לשמור בו קבצים, מחברים את הדרייב מחדש עם הרשאת כתיבה (במסך החיבורים)",
     "The DGO's connection to this drive is read-only — the file was not saved in it. To save files in it, connect the "
     "drive again with write permission (on the Connections screen)"),
    ("הדרייב לא קיבל את הקובץ — הקובץ לא נשמר. נסו שוב, ואם זה חוזר: לחבר את הדרייב מחדש",
     "The drive did not take the file — it was not saved. Try again, and if it happens again: connect the drive again"),
    ("מזהה העלאה לא תקין", "Not a valid upload id"),
    ("ההעלאה אינה קיימת (אולי פג תוקפה)", "The upload does not exist (it may have expired)"),
    ("אין מספיק מקום פנוי בשרת לקובץ הזה", "The server has not enough free space for this file"),
    ("ההעלאה כבר הושלמה", "The upload is already complete"),
    ("Content-Length חסר", "Content-Length is missing"),
    ("חתיכה גדולה מדי", "A piece that is too large"),
    ("ההיסט אינו תואם", "The offset does not match"),
    ("החתיכה חורגת מגודל הקובץ שהוצהר", "The piece goes past the declared size of the file"),
    ("ההעלאה עוד לא הסתיימה", "The upload has not ended yet"),
    # ── every engine ──
    ("{} — לא ניתן לאמת את החשבון {}", "{} — the account {} cannot be verified"),
    ("האחסון לא קיבל את הבקשה (שגיאה {})", "The storage did not take the request (error {})"),
    ("האחסון אינו מוכן כרגע — נסו שוב בעוד רגע", "The storage is not ready now — try again in a moment"),
    ("הפריט אינו קיים באחסון", "The item is not in the storage"),
    ("שירות האחסון אינו עונה כרגע — נסו שוב בעוד רגע", "The storage service does not answer now — try again in a moment"),
    ("האחסון דחה את הבקשה", "The storage refused the request"),
    ("שגיאה פנימית במנוע הקבצים — הפעולה לא בוצעה", "An internal error in the file engine — nothing was done"),
    ("החיבור הזה אינו תומך בפעולה הזו", "This connection does not support this action"),
    # ── drive-google ──
    ("שירות החשבונות לא מסר את ההרשאה — יש לחבר את החשבון מחדש", "The accounts service did not hand over the permission — connect the account again"),
    ("שירות החשבונות סירב להרשאה — יש לחבר את החשבון מחדש", "The accounts service refused the permission — connect the account again"),
    ("Google Drive ו־Gmail של החשבון זמינים עכשיו בלשכה.", "The account's Google Drive and Gmail are now available in the DGO."),
    ("Google Drive של החשבון זמין עכשיו בלשכה, לקריאה בלבד.", "The account's Google Drive is now available in the DGO, for reading only."),
    ("החשבון שלך ב־Google. הקבצים נשארים ב־Drive; המערכת עובדת עליהם ישירות.", "Your Google account. The files stay in Drive; the system works on them directly."),
    ("Google Drive — חשבון שירות", "Google Drive — service account"),
    ("גישה דרך Service Account — ללא צורך בהתחברות של משתמש.", "Access through a service account — no user sign-in is needed."),
    ("התחברות עם Google", "Sign in with Google"),
    ("צפייה, העלאה, העברה, שינוי שם ומחיקה בקבצים של החשבון שתאשר.", "View, upload, move, rename and delete the files of the account you approve."),
    ("נפתח חלון של Google. אחרי האישור החשבון נבדק ונפתח כאן — גם ה־Drive וגם ה־Gmail שלו. אפשר לסגור את החלון בכל שלב: לא ייווצר חיבור.",
     "A Google window opens. After you approve, the account is checked and opens here — both its Drive and its Gmail. You "
     "can close the window at any step: no connection is made."),
    ("שיתוף תיקייה עם הלשכה (חשבון שירות)", "Share a folder with the DGO (service account)"),
    ("תוכן קובץ ה־JSON של חשבון השירות", "The content of the service account's JSON file"),
    ("רואה ועובד על התיקיות ששיתפו עם הכתובת שלו: צפייה, הורדה, העברה, שינוי שם ומחיקה. העלאת קבצים אינה אפשרית בחשבון שירות.",
     "Sees and works on the folders shared with its address: view, download, move, rename and delete. A service account "
     "cannot upload files."),
    ("חשבון שירות הוא כתובת של הלשכה ב־Google. משתפים איתה ב־Google Drive את התיקיות שהלשכה צריכה (שיתוף › עורך), והן מופיעות כאן. את קובץ ה־JSON שלו מורידים פעם אחת ב־Google Cloud Console, במסך Service Accounts › Keys.",
     "A service account is an address of the DGO at Google. Share with it in Google Drive the folders the DGO needs "
     "(Share › Editor), and they show here. Its JSON file is downloaded once in the Google Cloud Console, on the screen "
     "Service Accounts › Keys."),
    ("ה־JSON של חשבון השירות אינו תקין", "The service account's JSON is not valid"),
    ("קובץ JSON אינו חשבון שירות תקין — חסרים שדות type / client_email / private_key",
     "The JSON file is not a valid service account — the fields type / client_email / private_key are missing"),
    ("שירות החשבונות אינו זמין — לא ניתן לקרוא את ההרשאה", "The accounts service is not available — the permission cannot be read"),
    ("החיבור אינו מכיל הרשאת Google — יש לחבר מחדש", "The connection holds no Google permission — connect it again"),
    ("ההרשאה פגה ואין refresh token — יש לחבר את החשבון מחדש", "The permission expired and there is no refresh token — connect the account again"),
    ("חסר מזהה OAuth של Google בהגדרות השירות", "Google's OAuth id is missing from the service's settings"),
    ("חידוש ההרשאה נכשל: {}", "Renewing the permission failed: {}"),
    ("חידוש ההרשאה נדחה על ידי Google ({}) — יש לחבר מחדש", "Google refused to renew the permission ({}) — connect again"),
    ("Google Drive אינו זמין: {}", "Google Drive is not available: {}"),
    ("הקובץ הגיע ל־Google Drive שונה ממה שנשלח — הוא הועבר לאשפה ולא נשמר", "The file reached Google Drive different from what was sent — it was moved to the trash and not saved"),
    ("חבילת cryptography אינה מותקנת — {}", "The cryptography package is not installed — {}"),
    ("המפתח הפרטי של חשבון השירות אינו תקין: {}", "The service account's private key is not valid: {}"),
    ("שירות החשבונות אינו זמין — לא ניתן לקרוא את מפתח חשבון השירות", "The accounts service is not available — the service account's key cannot be read"),
    ("חשבון השירות חסר client_email או private_key — חבר מחדש", "The service account lacks client_email or private_key — connect it again"),
    ("בקשת האסימון של חשבון השירות נכשלה: {}", "Asking for the service account's token failed: {}"),
    ("Google דחה את JWT של חשבון השירות ({}): {}", "Google refused the service account's JWT ({}): {}"),
    ("חשבון שירות אינו תומך בהעלאת/יצירת קבצים ב־Google Drive (אין לו אחסון אישי ולא הוקצה לו Shared Drive). פעולות נתמכות: רשימה, הורדה, העברה, שינוי שם ומחיקה של פריטים קיימים. להעלאת מסמכים יש להשתמש במנוע ה־Drive המקומי (פרופיל admin) או בחיבור OAuth של משתמש.",
     "A service account cannot upload or make files in Google Drive (it has no storage of its own and was given no Shared "
     "Drive). What it can do: list, download, move, rename and delete existing items. To upload documents, use the DGO's "
     "own drive (the admin profile) or a user's OAuth connection."),
    # ── drive-host ──
    ("קבצי המחשב נפתחים רק מתוך הלשכה עצמה", "The computer's files open only from inside the DGO itself"),
    ("לא ניתן לוודא כרגע שהפונה הוא מנהל הלשכה — נסו שוב בעוד רגע", "It cannot be checked now that the person asking is the DGO's administrator — try again in a moment"),
    ("כונני המחשב פתוחים למנהל הלשכה בלבד", "The computer's drives are open to the DGO's administrator only"),
    ("הכונן הזה אינו מוכרז יותר בלשכה", "This drive is no longer declared in the DGO"),
    ("קבצי המחשב", "The computer's files"),
    ("התיקיות האמיתיות של המחשב — תיקיית DGO והתיקייה הראשית שמחזיקה אותה. מוכרזות בלשכה ונפתחות למנהל בלבד.",
     "The computer's real folders — the DGO folder and the main folder that holds it. Declared in the DGO, and open to the "
     "administrator only."),
    ("אין הרשאה לפריט הזה במחשב", "No permission for this item on the computer"),
    ("הפריט אינו קיים", "The item does not exist"),
    ("כבר יש פריט בשם הזה", "There is already an item of this name"),
    ("הפעולה לא הצליחה במחשב (שגיאת מערכת קבצים)", "The action did not work on the computer (a file system error)"),
    ("כונני המחשב מוכרזים בלשכה ונוצרים מעצמם — אין מה לחבר כאן", "The computer's drives are declared in the DGO and made by themselves — there is nothing to connect here"),
    ("כונן של המחשב מוכרז בלשכה (apps/drive-host/app.json) — הוא אינו מנותק מכאן", "A drive of the computer is declared in the DGO (apps/drive-host/app.json) — it is not disconnected from here"),
    ("מזהה לא מוכר בכונן הזה", "Unknown id in this drive"),
    ("נתיב אינו יכול להכיל ..", "A path cannot hold .."),
    ("שם ריק אינו שם", "An empty name is not a name"),
    ("שם אינו יכול להכיל / או \\", "A name cannot hold / or \\"),
    ("השם ארוך מדי", "The name is too long"),
    ("הנתיב מוביל אל מחוץ לכונן — הגישה נחסמה", "The path leads outside the drive — access was blocked"),
    ("האשפה של הכונן נכתבת רק בהעברה לאשפה ובשחזור ממנה", "The drive's trash is written only by moving to it and restoring from it"),
    ("זהו אזור לקריאה בלבד (מצב חי של שירותים פועלים) — אי אפשר {} כאן", "This area is read-only (the live state of running services) — not possible here: {}"),
    ("זהו קובץ סודי — אי אפשר {} אותו מכאן", "This is a secret file — not possible from here: {}"),
    ("התיקייה הזו מחזיקה את תיקיית DGO של הלשכה הפועלת — אי אפשר {} אותה", "This folder holds the running DGO's own folder — not possible: {}"),
    ("זהו אזור לקריאה בלבד — אי אפשר {} כאן", "This area is read-only — not possible here: {}"),
    ("לשנות", "change"),
    ("לכתוב", "write"),
    ("ליצור תיקייה", "make a folder"),
    ("ליצור", "make"),
    ("לשנות את שמו של", "rename"),
    ("לתת את השם", "give the name"),
    ("להעביר", "move"),
    ("להעביר לאשפה", "move to the trash"),
    ("לשחזר", "restore"),
    ("להעלות קבצים", "upload files"),
    ("תיקיית היעד אינה קיימת", "The target folder does not exist"),
    ("התיקייה אינה קיימת", "The folder does not exist"),
    ("אין הרשאה לקרוא את התיקייה הזו", "No permission to read this folder"),
    ("התיקייה אינה זמינה", "The folder is not available"),
    ("התיקייה של הכונן «{}» אינה מחוברת לשירות", "The folder of the drive “{}” is not mounted in the service"),
    ("אין הרשאה לקרוא את התיקייה של «{}»", "No permission to read the folder of “{}”"),
    ("כבר יש פריט בשם «{}» בתיקייה הזו", "There is already an item named “{}” in this folder"),
    ("«{}» הוא קובץ, לא תיקייה", "“{}” is a file, not a folder"),
    ("אי אפשר לשנות את שם הכונן עצמו", "The drive itself cannot be renamed"),
    ("אי אפשר להעביר את הכונן עצמו לאשפה", "The drive itself cannot be moved to the trash"),
    ("אי אפשר להעביר את הכונן עצמו", "The drive itself cannot be moved"),
    ("אי אפשר להעביר תיקייה לתוך עצמה", "A folder cannot be moved into itself"),
    ("אפשר לשחזר רק פריט שבאשפה", "Only an item in the trash can be restored"),
    ("הקובץ לא הגיע בשלמותו — לא נשמר", "The file did not arrive whole — it was not saved"),
    ("זו תיקייה, לא קובץ", "This is a folder, not a file"),
    ("זהו קובץ סודי — תוכנו אינו מוצג", "This is a secret file — its content is not shown"),
    ("אין הרשאה לקרוא את הקובץ", "No permission to read the file"),
    ("הקובץ אינו זמין", "The file is not available"),
    # ── drive-local ──
    ("שירות החשבונות אינו זמין — לא ניתן לקרוא את מפתח הפרופיל", "The accounts service is not available — the profile's key cannot be read"),
    ("אין פרופיל פעיל לבקשה הזו", "This request has no active profile"),
    ("הפרופיל מושעה", "The profile is suspended"),
    ("נדרשות הרשאות מנהל", "Administrator permission is needed"),
    ("אפשר לשנות רק את הפרופיל שלך", "You can change only your own profile"),
    ("אחסון הלשכה", "The DGO's storage"),
    ("האחסון שמובנה בלשכה. כל פרופיל מקבל דרייב משלו, והקבצים נשארים אצלכם.", "The storage built into the DGO. Each profile gets a drive of its own, and the files stay with you."),
    ("האחסון שמובנה בלשכה. עובד מיד, בלי חשבון חיצוני, והקבצים נשארים אצלכם.", "The storage built into the DGO. It works at once, with no outside account, and the files stay with you."),
    ("פרופיל באחסון הלשכה", "A profile in the DGO's storage"),
    ("ניהול תיקיות וקבצים, העלאה, אשפה, חיפוש וקישורים ציבוריים — בנפרד לכל פרופיל.", "Folders and files, upload, trash, search and public links — separately for each profile."),
    ("פרופילים נוצרים במסך ניהול הפרופילים; כאן בוחרים באיזה פרופיל הדרייב פועל.", "Profiles are made on the profiles screen; here you choose which one the drive works as."),
    ("המפתח שייך לפרופיל «{}» ואינו יכול לפעול בשם «{}»", "The key belongs to the profile “{}” and cannot act as “{}”"),
    ("הפרופיל שהחיבור הזה מייצג אינו קיים יותר", "The profile this connection stands for no longer exists"),
    ("מפתח הפרופיל אינו תקף. ליצירת פרופיל חדש יש להשתמש במסך ניהול הפרופילים.", "The profile's key is not valid. To make a new profile, use the profiles screen."),
    ("account_hint אינו תואם למפתח", "account_hint does not match the key"),
    ("זהו פרופיל של המנוע המקומי — הסרה נעשית במסך ניהול הפרופילים", "This is a profile of the DGO's own storage — it is removed on the profiles screen"),
    ("מזהה פרופיל חייב להיות אותיות קטנות/ספרות/מקף", "A profile's id must be small letters, digits or a hyphen"),
    ("הפרופיל {} כבר קיים", "The profile {} already exists"),
    ("הפרופיל נוצר אך החיבור לא נוצר עדיין ({})", "The profile was made, but its connection was not made yet ({})"),
    ("רק מנהל יכול לשנות הרשאות או להשעות פרופיל", "Only an administrator can change permissions or suspend a profile"),
    ("המפתח הוחלף אך לא נשמר בכספת — יש לנסות שוב", "The key was replaced but not saved in the vault — try again"),
    ("אין עמוד כזה בקובץ", "The file has no such page"),
    ("הקובץ אינו קיים או שהועבר לאשפה", "The file does not exist, or was moved to the trash"),
    ("הקובץ אינו זמין באחסון", "The file is not available in the storage"),
    ("הקובץ אינו זמין באחסון (HTTP {})", "The file is not available in the storage (HTTP {})"),
    ("השם ארוך מדי (עד 255 תווים)", "The name is too long (up to 255 characters)"),
    ("החיבור אינו מכיל מפתח פרופיל — יש ליצור אותו מחדש", "The connection holds no profile key — make it again"),
    ("מפתח הפרופיל אינו תקף או שהפרופיל הושעה", "The profile's key is not valid, or the profile was suspended"),
    ("החיבור מצביע על פרופיל אחר מזה שהמפתח שייך לו", "The connection points to another profile than the one its key belongs to"),
    ("תיקיית היעד אינה קיימת או שהיא באשפה", "The target folder does not exist, or is in the trash"),
    ("«{}» היא תיקייה שיישום כותב אליה ({}) — אי אפשר {} אותה", "“{}” is a folder an app writes to ({}) — not possible: {}"),
    ("לשנות את שמה של", "rename"),
    ("למחוק", "delete"),
    ("הקובץ מוחלף עכשיו ממקום אחר, ולכן לא הוחלף שוב", "The file is being replaced from somewhere else now, so it was not replaced again"),
    ("הקובץ שהוחלף כבר אינו במקומו, ולכן לא הוחלף", "The file to replace is no longer in its place, so it was not replaced"),
    ("הקובץ נמחק בזמן שהוחלף", "The file was deleted while it was being replaced"),
    ("הקובץ אינו קיים בדרייב של הפרופיל הזה", "The file is not in this profile's drive"),
    ("זהו המנהל האחרון — לא ניתן להסיר, לשנות או להשעות אותו", "This is the last administrator — they cannot be removed, changed or suspended"),
]

english = said.table(SAID)


def on() -> bool:
    return said.office_language(os.environ.get("DRIVE_REGISTRY_DIR", "/registry")) == "en"


def words(v):
    """Words of ours: all of `v`, in English on an English office."""
    return said.walk(v, english) if on() else v


def answer(v):
    """A JSON answer: the sentences of ours in it, and every name in it as a person wrote it."""
    return _answer(v) if on() else v


def _answer(v):
    if isinstance(v, dict):
        return {k: said.walk(x, english) if k in SAYS or k in CARDS else english(x) if x == "חיבור שאינו זמין" else _answer(x)
                for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_answer(x) for x in v]
    return v
