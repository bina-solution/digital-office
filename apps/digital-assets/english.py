"""english — what «זהות» (Identity) says in Hebrew, in English, for an office whose language is English (DGO-3868).

A slot's, a channel's and a field's own words are kept in both languages ({he, en}) and `name()` takes the office's.
Here are the refusals, the reasons, the events, the jobs and the checks of a site's search result: kept in Hebrew, put
in the office's language as they are read. Only keys that carry a sentence of ours go through the table; a value, an
asset's title and a post's text are the business's own. The engine is said.py; tests/test_english.py reads the sources
and fails on a sentence it lacks.
"""
from __future__ import annotations

import os

import said

REGISTRY = os.environ.get("DGO_REGISTRY_DIR") or "/registry"
SAYS = ("error", "reason", "detail", "why", "message", "summary", "instructions", "channel_label", "field_label")

SAID = [
    # app.py
    ("שירות הרשתות החברתיות אינו זמין ({})", "The social networks service is not available ({})"),
    ("לא נמצאה משבצת כזו", "There is no such slot"),
    ("מפתח משבצת לא תקין — למשל content.website.hero-title", "The slot's key is not valid — for example content.website.hero-title"),
    ("משבצת כזו כבר קיימת", "Such a slot already exists"),
    ("סוג לא מוכר", "Unknown kind"),
    ("תבנית לא מוכרת", "Unknown template"),
    ("נוספה משבצת {}", "The slot {} was added"),
    ("לא נמסר תוכן — טקסט או קובץ", "No content was given — text or a file"),
    ("נוסף נכס ל„{}” ({})", "An asset was added to “{}” ({})"),
    ("לא נמצא נכס כזה", "There is no such asset"),
    ("„{}” — נבחרה גרסה פעילה", "“{}” — an active version was chosen"),
    ("משבצת היעד אינה קיימת", "The slot to move to does not exist"),
    ("זו הגרסה הפעילה — בחרו גרסה אחרת לפני מחיקה", "This is the active version — choose another one before deleting"),
    ("נכס הועבר לארכיון", "An asset was moved to the archive"),
    ("אין גרסה פעילה לפרסם", "There is no active version to publish"),
    ("המוצרים של הלשכה", "The DGO's products"),
    ("לא נמצא", "Not found"),
    ("לא נבחרו ערוצים", "No channels were chosen"),
    ("לא נמצא ערוץ כזה", "There is no such channel"),
    ("ערוץ {} עודכן", "The channel {} was updated"),
    ("לא הצלחתי לקרוא את העמוד", "The page could not be read"),
    ("חסרה כתובת או HTML", "An address or HTML is missing"),
    ("קובץ", "File"),
    ("לא נמצא ערוץ", "No channel was found"),
    ("פעולה לא מוכרת", "Unknown action"),
    ("לא נמצא: {}", "Not found: {}"),
    # blueprints.py
    ("מעגל ב-extends: {}", "A circle in extends: {}"),
    ("תבנית לא מוכרת: {}", "Unknown template: {}"),
    ("טיוטה חדשה מהספרייה: {}", "A new draft from the library: {}"),
    ("התבנית אינה תקינה: {}", "The template is not valid: {}"),
    ("הוחלה התבנית {}: {} משבצות חדשות, {} עודכנו", "The template {} was applied: {} new slots, {} updated"),
    ("הוחלה התבנית {}: {} משבצות חדשות, {} עודכנו, {} טיוטות מהספרייה", "The template {} was applied: {} new slots, {} updated, {} drafts from the library"),
    # clients.py
    ("לא ענה", "did not answer"),
    ("לא ענה בזמן", "did not answer in time"),
    ("אינו רץ בלשכה הזאת", "does not run in this DGO"),
    ("ענה בשגיאה {}", "answered with the error {}"),
    # files.py, gallery.py
    ("קובץ ריק", "The file is empty"),
    ("הקובץ גדול מהמותר ({}MB)", "The file is larger than allowed ({}MB)"),
    ("«קבצים» החזיר שגיאה ({})", "Files returned an error ({})"),
    ("«קבצים» לא עונה — היישום לא מותקן בלשכה הזו או שהוא כבוי", "Files does not answer — the app is not installed in this DGO, or it is off"),
    ("«קבצים» לא יצר את {} ({})", "Files did not make {} ({})"),
    ("אין תיקייה כזו בגלריה", "The gallery has no such folder"),
    ("אין תמונה לקובץ הזה", "This file has no picture"),
    ("הקובץ לא נקרא מ«קבצים»", "The file could not be read from Files"),
    ("המודל לא נקרא", "The model could not be read"),
    ("אין במודל משולשים לציור (STL בלבד)", "The model has no triangles to draw (STL only)"),
    # posting.py
    ("פוסט ריק — אין טקסט ואין מדיה", "The post is empty — no text and no media"),
    ("ערוץ לא מוכר", "Unknown channel"),
    ("המדיה היא SVG ואין כאן המרה לתמונה — העלו PNG או JPEG לפרסום ברשתות", "The media is an SVG, which is not turned into a picture here — upload a PNG or a JPEG to publish on the networks"),
    ("שירות הרשתות אינו זמין ({})", "The networks service is not available ({})"),
    ("לא חובר חשבון לערוץ", "No account is connected to the channel"),
    ("פרסום ב־{}", "Publish on {}"),
    ("פרסמו ידנית עם הטקסט והקבצים — וסמנו „בוצע”.", "Publish by hand with the text and the files — and mark “Done”."),
    ("פרסום פוסט", "Publishing a post"),
    ("פוסט ל-{} ערוצים", "A post to {} channels"),
    ("{} מתוך {} ערוצים", "{} of {} channels"),
    # propagate.py
    ("שם תצוגה", "Display name"),
    ("תיאור קצר", "Short description"),
    ("תמונת פרופיל", "Profile picture"),
    ("תמונת נושא", "Cover picture"),
    ("קישור", "Link"),
    ("שם משתמש", "Username"),
    ("המוצרים של הלשכה, ובהם המסמכים, קוראים את הזהות מכאן — השינוי מגיע אליהם תוך חצי דקה",
     "The DGO's products, its documents among them, read the identity from here — a change reaches them within half a minute"),
    ("הערוץ כבוי", "The channel is off"),
    ("בשימוש בערוץ הזה — עדכון ידני אם צריך", "In use on this channel — update it by hand if needed"),
    ("הערוץ מוגדר בעברית", "The channel is set to Hebrew"),
    ("הערוץ מוגדר באנגלית", "The channel is set to English"),
    ("מכוסה על ידי „{}”", "Covered by “{}”"),
    ("חלקי: {}", "In part: {}"),
    ("הפלטפורמה לא מאפשרת", "The platform does not allow it"),
    ("הלוגו הוא SVG ואין כאן המרה לתמונה — העלו גם PNG", "The logo is an SVG, which is not turned into a picture here — upload a PNG too"),
    ("לא נבחר אתר לערוץ", "No site was chosen for the channel"),
    ("המפתח {} בעמודי האתר", "The key {} in the site's pages"),
    ("עדכון ידני — הלשכה עוקבת שבוצע", "An update by hand — the DGO checks that it was done"),
    ("השליחה נכשלה", "Sending failed"),
    ("פרסום „{}”", "Publishing “{}”"),
    ("הופעל פרסום ל-{} ערוצים", "Publishing to {} channels was started"),
    ("לנכס אין ערך לשדה הזה", "The asset has no value for this field"),
    ("יישום האתרים עוד לא תומך במשבצות (data-da)", "The Sites app does not support slots yet (data-da)"),
    ("לא אומת", "Not verified"),
    ("{} מתוך {} ערוצים הסתיימו", "{} of {} channels are finished"),
    ("סומן כבוצע ידנית", "Marked as done by hand"),
    ("נוספו {} משבצות של זהות העסק", "{} slots of the business's identity were added"),
    # search_result.py
    ("דף הבית לא ענה ({})", "The home page did not answer ({})"),
    ("אין תשובה", "no answer"),
    ("לבדוק שהאתר עולה", "Check that the site is up"),
    ("אין שם לאתר במשבצת — גוגל יציג את הכתובת", "The slot holds no name for the site — Google will show the address"),
    ("למלא «{}»", "Fill in «{}»"),
    ("בדף הבית אין WebSite עם שם — גוגל מציג את הכתובת במקום השם", "The home page has no WebSite with a name — Google shows the address in place of the name"),
    ("WebSite.name מהמשבצת «{}»: «{}»", "WebSite.name from the slot «{}»: «{}»"),
    ("שם האתר לא אחיד: {} — במשבצת «{}»", "The site's name is not the same everywhere: {} — in the slot «{}»"),
    ("שם אחד ממשבצת אחת, בכל מקום שגוגל קורא", "One name from one slot, everywhere Google reads"),
    ("שם האתר «{}» אחיד ב-WebSite וב-og:site_name", "The site's name «{}» is the same in WebSite and in og:site_name"),
    ("הכותרת של דף הבית לא במשבצת — האתר מציג «{}»", "The home page's title is not in a slot — the site shows «{}»"),
    ("התיאור של דף הבית לא במשבצת — האתר מציג «{}»", "The home page's description is not in a slot — the site shows «{}»"),
    ("להעתיק את הכותרת שבאתר ל«{}», ומשם לנהל", "Copy the site's title into «{}», and manage it from there"),
    ("להעתיק את התיאור שבאתר ל«{}», ומשם לנהל", "Copy the site's description into «{}», and manage it from there"),
    ("הכותרת ארוכה מ-{} תווים ({}) — גוגל יקצץ", "The title is longer than {} characters ({}) — Google will cut it"),
    ("התיאור ארוך מ-{} תווים ({}) — גוגל יקצץ", "The description is longer than {} characters ({}) — Google will cut it"),
    ("לקצר במשבצת", "Shorten it in the slot"),
    ("הכותרת באתר שונה מהמשבצת: «{}»", "The site's title differs from the slot: «{}»"),
    ("התיאור באתר שונה מהמשבצת: «{}»", "The site's description differs from the slot: «{}»"),
    ("האתר יקרא את המשבצת", "The site should read the slot"),
    ("הכותרת ({}/{}) — באתר כמו במשבצת", "The title ({}/{}) — the site shows what the slot holds"),
    ("התיאור ({}/{}) — באתר כמו במשבצת", "The description ({}/{}) — the site shows what the slot holds"),
    ("אין Organization בדף הבית — בלי לוגו, מייסד ופרופילים", "The home page has no Organization — no logo, founder or profiles"),
    ("Organization מהמשבצות", "Organization from the slots"),
    ("לוגו ב-Organization", "Organization has a logo"),
    ("ל-Organization אין לוגו", "Organization has no logo"),
    ("מ«{}»", "From «{}»"),
    ("פרופיל אחד ב-sameAs", "One profile in sameAs"),
    ("{} פרופילים ב-sameAs", "{} profiles in sameAs"),
    ("פרופיל אחד ב-sameAs, {} מהמשבצת חסרים", "One profile in sameAs, {} of the slot's are missing"),
    ("{} פרופילים ב-sameAs, {} מהמשבצת חסרים", "{} profiles in sameAs, {} of the slot's are missing"),
    ("«{}» — שורה לכל פרופיל", "«{}» — a line for each profile"),
    ("הכתובת הקנונית של דף הבית ({}) על שרת אחר מזה שעונה ({})", "The home page's canonical address ({}) is on another server than the one that answers ({})"),
    ("כתובת קנונית על השרת שמגיש את האתר", "A canonical address on the server that serves the site"),
    ("לדף הבית אין כתובת קנונית", "The home page has no canonical address"),
    ("rel=canonical לכתובת דף הבית", "rel=canonical with the home page's address"),
    ("כתובת קנונית {}", "The canonical address is {}"),
    ("דף הבית מסומן noindex — גוגל לא יציג אותו", "The home page is marked noindex — Google will not show it"),
    ("להסיר noindex", "Remove noindex"),
    ("עמודים בניווט שלא עונים: {}", "Pages in the navigation that do not answer: {}"),
    ("ניווט לעמודים אמיתיים בלבד", "Navigate only to pages that exist"),
    ("שני עמודים ראשיים באותה כותרת", "Two main pages with the same title"),
    ("כותרת משלו לכל עמוד", "A title of its own for every page"),
    ("{} עמודים ראשיים עונים, כל אחד בכותרת משלו — מועמדים לקישורי משנה", "{} main pages answer, each with its own title — candidates for sitelinks"),
    ("אין כתובת אתר במשבצת", "The slot holds no site address"),
    # webengine.py
    ("העבודה הופסקה (היישום הופעל מחדש)", "The job was stopped (the app was restarted)"),
    ("מתחיל", "Starting"),
    ("הושלם", "Done"),
]

english = said.table(SAID)


def on() -> bool:
    return said.office_language(REGISTRY) == "en"


def words(v):
    """Words of ours: all of `v`, in English on an English office."""
    return said.walk(v, english) if on() else v


def name(label, other=None):
    """A label kept in both languages ({he, en}), in the office's; the Hebrew when it has no English."""
    label = label or {}
    return (on() and label.get("en")) or label.get("he") or other


def answer(v):
    """A JSON answer: the values that are sentences of ours in English on an English office, everything else as it was
    written."""
    return _answer(v) if on() else v


def _answer(v):
    if isinstance(v, dict):
        ours = SAYS
        if "what" in v and "ok" in v:                               # a check (search_result.checks)
            ours += ("what", "fix")
        elif "instructions" in v or ("progress" in v and "params" in v):    # what to do by hand; a job (webengine)
            ours += ("title",)
        return {k: said.walk(x, english) if k in ours else _answer(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_answer(x) for x in v]
    return v
