"""english — what the vault's server says in Hebrew, in English, for an office whose language is English (DGO-3868).

The screen's words are in both languages already (`L()`, `label_en`, `about_en`); here are the refusals, the reports and
the office's stream. Only the keys that carry a sentence of ours (SAYS) are put through the table: a row's title and its
values are a person's. The engine is said.py; test_english.py reads the sources and fails on a sentence it lacks.
"""
from __future__ import annotations

import os

import said

REGISTRY = os.environ.get("GENERATED_REGISTRY", "/app/generated")
SAYS = ("error", "sentences", "warning")

SAID = [
    ("החשבון של {} נושא יותר ממה שהוא מבקש: {} — שום דבר לא נשמר", "The account of {} carries more than it asks for: {} — nothing was saved"),
    ("הרשאה שלא פורטה", "a permission that was not named"),
    ("בלשכה הזו {} מחובר לקריאה בלבד (OAUTH_READONLY_PROTOCOLS), והסכמה של {} כולה הייתה נותנת גישה מלאה — מחברים את החשבון מתוך היישום שלו («קבצים»), או ב-/oauth/{}/start?as_instance=1",
     "In this DGO {} is connected read-only (OAUTH_READONLY_PROTOCOLS), and a consent for all of {} would give full access — "
     "connect the account from its own app (Files), or at /oauth/{}/start?as_instance=1"),
    ("ערך של «{}» הוצג", "The value of “{}” was shown"),
    ("החיבור «{}» נבדק", "The connection “{}” was checked"),
    ("החיבור «{}» שונה", "The connection “{}” was changed"),
    ("הסוד של «{}» הוחלף", "The secret of “{}” was replaced"),
    ("נוסף החיבור «{}»", "The connection “{}” was added"),
    ("החיבור «{}» חזר לברירת המחדל", "The connection “{}” is back to its default"),
    ("החיבור «{}» נותק", "The connection “{}” was disconnected"),
    ("נוסף המופע «{}»", "The instance “{}” was added"),
    ("המופע «{}» הוסר", "The instance “{}” was removed"),
    ("הפרטים של המופע «{}» עודכנו", "The details of the instance “{}” were updated"),
    ("הוכן מקום בסודות: «{}» — מחכה שאדם ימלא", "A place was made in Secrets: “{}” — it waits for a person to fill it"),
    ("המקום «{}» בסודות מולא", "The place “{}” in Secrets was filled"),
    ("נוצר קישור להדבקת הסוד «{}»", "A link was made for pasting the secret “{}”"),
    ("נעשה שימוש במקום «{}» שבסודות", "The place “{}” in Secrets was used"),
    ("ערך נגזר אוטומטית ממפתח אחר — אין ערך גולמי להצגה", "The value is derived from another key — there is no raw value to show"),
    ("כתובת צריכה להיות כתובת מלאה של דף הכניסה, כולל https:// — למשל https://internic.co.il/login",
     "The address must be the full address of the sign-in page, https:// included — for example https://internic.co.il/login"),
    ("כתובת שיש בתוכה שם משתמש או סיסמה לא נשמרת — רק כתובת הדף", "An address with a user name or a password in it is not saved — only the page's address"),
    ("סיסמה חסרה — הכניסה נשמרת בכספת רק כשהסיסמה מוזנת כאן", "The password is missing — the sign-in is kept in the vault only when the password is typed here"),
    ("התיבה «להציע בדפדפן הלשכה» מקבלת true או false", "The box “Offer in the DGO's browser” takes true or false"),
    ("המזהה של כרטיס כניסה נגזר מהכתובת שלו ({})", "A sign-in card's id is derived from its address ({})"),
    ("כבר יש בסודות כניסה לאתר אחר באותו מזהה — לא נדרסת", "Secrets already holds a sign-in to another site with the same id — it is not overwritten"),
    ("הכתובת של מקום בסודות קבועה — לכתובת אחרת פותחים מקום חדש", "The address of a place in Secrets is fixed — for another address, open a new place"),
    ("ערך של מקום בסודות מוקלד בזמן משימה ולא נשמר בדפדפן", "The value of a place in Secrets is typed during a task, and is not kept in the browser"),
    ("הכספת אינה נפתחת במפתח המוגדר — שום דבר לא נמחק, אבל צריך את המפתח הנכון", "The vault does not open with the configured key — nothing was deleted, but the right key is needed"),
    ("יומן ההרשאות קריא לכל משתמש במכונה — שמים עליו 0600", "The permissions log can be read by every user on the machine — set it to 0600"),
    ("הקובץ אינו נראה כטוקן Fernet — כדאי לבדוק לפני שמסתמכים עליו", "The file does not look like a Fernet token — check it before relying on it"),
    ("הכספת מוצפנת במפתח הציבורי שכתוב בקוד: כל מי שיש לו את הקובץ יכול לפתוח אותו. מחליפים: מפתח חדש ב-CONNECTIONS_ROOT_KEY, הישן ב-CONNECTIONS_ROOT_KEY_OLD, הרצה מחדש — הכספת נצפנת מחדש",
     "The vault is encrypted with the public key written in the code: anyone who has the file can open it. To replace it: a "
     "new key in CONNECTIONS_ROOT_KEY, the old one in CONNECTIONS_ROOT_KEY_OLD, and run again — the vault is encrypted anew"),
    ("מקום בסודות נפתח ריק: את הערכים מקליד אדם במסך הסודות, והם לא נשלחים לכאן", "A place in Secrets opens empty: a person types the values on the Secrets screen, and they are not sent here"),
    ("דף הכניסה צריך להיות באותה כתובת של המקום (אותו אתר)", "The sign-in page must be at the place's own address (the same site)"),
    ("מדביקים את הסוד עצמו (עד 8,192 תווים)", "Paste the secret itself (up to 8,192 characters)"),
    ("הקישור הזה כבר לא פעיל", "This link is no longer active"),
    ("מזהה: אותיות לטיניות, ספרות ו- . _ : - בלבד (למשל my-service-token)", "An id: Latin letters, digits and . _ : - only (for example my-service-token)"),
    ("{} is a slot in «סודות» — it is filled in the screen, not made again here", "{} is a slot in Secrets — it is filled in the screen, not made again here"),
    ("{} — יש לחבר את החשבון מחדש, לקריאה בלבד", "{} — connect the account again, read-only"),
    ("ההתחברות עם Google עוד לא פתוחה בלשכה הזו: אין לה עדיין מזהה התחברות של Google (OAuth client). מי שמנהל את Google Cloud של העסק יוצר אחד, עם כתובת החזרה {}",
     "Signing in with Google is not open in this DGO yet: it has no Google sign-in id (OAuth client). Whoever manages the "
     "business's Google Cloud creates one, with the return address {}"),
    ("ההתחברות עם Google עוד לא פתוחה בלשכה הזו: יש לה מזהה התחברות (OAuth client), אבל לא את הסוד שלו (client secret). מי שמנהל את Google Cloud של העסק מעתיק אותו ממסך המזהה ומוסיף אותו ב«חיבורים ומפתחות»",
     "Signing in with Google is not open in this DGO yet: it has a sign-in id (OAuth client), but not its secret (client "
     "secret). Whoever manages the business's Google Cloud copies it from the id's screen and adds it in “Connections & keys”"),
    ("ההתחברות עם Google עוד לא פתוחה בלשכה הזו: מזהה ההתחברות שלה (OAuth client) נמחק אצל Google. מי שמנהל את Google Cloud של העסק יוצר מזהה חדש, עם כתובת החזרה {}",
     "Signing in with Google is not open in this DGO yet: its sign-in id (OAuth client) was deleted at Google. Whoever "
     "manages the business's Google Cloud creates a new one, with the return address {}"),
    ("ההתחברות עם Google עוד לא פתוחה בלשכה הזו: Google לא מכיר את כתובת החזרה שלה. מי שמנהל את Google Cloud של העסק מוסיף אותה למזהה ההתחברות: {}",
     "Signing in with Google is not open in this DGO yet: Google does not know its return address. Whoever manages the "
     "business's Google Cloud adds it to the sign-in id: {}"),
    ("ההתחברות עם Google עוד לא פתוחה בלשכה הזו: מזהה ההתחברות שלה הושבת ב־Google Cloud",
     "Signing in with Google is not open in this DGO yet: its sign-in id was disabled in Google Cloud"),
    ("Google מסרב לפתוח את ההתחברות עם המזהה שמוגדר בלשכה", "Google refuses to open the sign-in with the id set in the DGO"),
    ("Google Cloud — מזהי התחברות", "Google Cloud — sign-in ids"),
    ("החיבור לא הושלם", "The connection was not completed"),
    # ── a linked office's request (link_identity.py) ──
    ("לבקשה אין חתימה של דלת הלשכה", "The request has no signature of the DGO's door"),
    ("החתימה של הדלת שעל הבקשה אינה במבנה המוכר, ולכן הבקשה אינה מגיעה מלשכה מקושרת",
     "The door's signature on the request is not in the known form, so the request does not come from a linked DGO"),
    ("הבקשה מצהירה על לשכה אחת וחתומה על אחרת — היא נדחתה", "The request names one DGO and is signed by another — it was refused"),
    ("אין ללשכה הזו מפתח לקישור עם {}, ולכן אי אפשר לאמת את הבקשה שלה", "This DGO has no key for the link with {}, so its request cannot be verified"),
    ("החתימה של {} אינה עדכנית (היא נחתמה לפני יותר מ־{} שניות) — בקשו ממנה לפתוח את המסך מחדש",
     "The signature of {} is out of date (it was made more than {} seconds ago) — ask them to open the screen again"),
    ("החתימה של {} אינה נכונה — הבקשה לא עברה בדלת שלה, או שהמפתח של הקישור השתנה",
     "The signature of {} is not right — the request did not pass its door, or the link's key changed"),
]

english = said.table(SAID)


def on() -> bool:
    return said.office_language(REGISTRY) == "en"


def words(v):
    """Words of ours: all of `v`, in English on an English office."""
    return said.walk(v, english) if on() else v


def answer(v):
    """A JSON answer: the values under SAYS in English on an English office, everything else as it was written."""
    return _answer(v) if on() else v


def _answer(v):
    if isinstance(v, dict):
        return {k: said.walk(x, english) if k in SAYS else _answer(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_answer(x) for x in v]
    return v
