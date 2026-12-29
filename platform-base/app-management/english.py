"""english — what the apps' server says in Hebrew, in English, for an office whose language is English (DGO-3868).

The page an app that is off opens on, the reasons an app or a move is refused, and an app's conditions. Only the keys
that carry a sentence of ours (SAYS) are put through the table; an app's own names have their `en` beside them. The
engine is said.py; test_english.py reads the sources and fails on a Hebrew sentence it lacks.
"""
from __future__ import annotations

import os

import said

REGISTRY = os.path.join(os.environ.get("REPO_DIR", "/repo"), ".generated", "registry")
SAYS = ("error", "message", "summary", "problems", "detail", "reason")

SAID = [
    # ── is there room on the target (admission.py) ──
    ("אין מידע על המכונה ביעד — לא נבדקה קבלה", "Nothing is known about the target machine — whether it has room was not checked"),
    ("המכונה ביעד לא נבדקה בפועל — רענן את הבדיקה ונסה שוב", "The target machine was not really checked — refresh the check and try again"),
    ("אין מקום בזיכרון ביעד: נדרש {} ({} + {}% מרווח), ויש {} פנויים מתוך {}", "The target has no room in memory: {} needed ({} + {}% spare), {} free of {}"),
    ("המחשב שמריץ את הלשכה כמעט בלי זיכרון פנוי: נשארו {} מתוך {}. הלשכה רצה בתוך מכונה וירטואלית, והזיכרון שהיא רואה אצלה אינו כל התמונה",
     "The computer that runs the DGO has almost no free memory: {} left of {}. The DGO runs inside a virtual machine, and the "
     "memory it sees there is not the whole picture"),
    ("אין מקום בדיסק ביעד: נדרש להשאיר {} פנויים אחרי ההצבה, ויש {}", "The target has no room on its disk: {} must stay free after the app is placed, and there is {}"),
    ("לא נבחר יישום להצבה", "No app was chosen to place"),
    ("אפשר להציב {} יישומים ב{} זיכרון", "{} apps can be placed, in {} of memory"),
    # ── an app's conditions ──
    ("נעצרה כשלא השתמשו בה", "Stopped when it was not in use"),
    ("פתיחה שלה מפעילה אותה", "Opening it starts it"),
    ("נדרש חיבור מחדש: {}", "Must be connected again: {}"),
    ("{} — לא הגיעה למצב תקין תוך {}s", "{} — did not become healthy within {}s"),
    ("היישום לא מצהיר כמה זיכרון הוא צריך — נבדקו הדיסק והעומס בלבד", "The app does not declare how much memory it needs — only the disk and the load were checked"),
    ("מופע של יישום לא עובר ללשכה אחרת (עדיין): הוסף שם מופע משלה, והעבר את הנתונים", "An instance of an app does not move to another DGO (yet): add an instance there, and move the data"),
    ("המופע כובה והמכולות שלו הוסרו, אבל הרשומה שלו לא נמחקה: {}", "The instance was turned off and its containers removed, but its record was not deleted: {}"),
    ("ליישום הזה אין מופע נוסף בלשכה — {}", "This app has no second instance in the DGO — {}"),
    ("ליישום הזה אין מופע נוסף בלשכה", "This app has no second instance in the DGO"),
    # ── a business template that is not right ──
    ("ה-id '{}' אינו שם הקובץ '{}' — השניים חייבים להיות זהים", "The id '{}' is not the file's name '{}' — the two must be the same"),
    ("ה-id חייב להיות lowercase-kebab (a-z, 0-9 ומקפים)", "The id must be lowercase-kebab (a-z, 0-9 and hyphens)"),
    ("אין `title.he` — לתבנית בלי שם אין כרטיס במסך", "There is no `title.he` — a template with no name has no card on the screen"),
    ("`apps` ריק — תבנית שאינה מתקינה דבר אינה תבנית", "`apps` is empty — a template that installs nothing is not a template"),
    ("היישום '{}' אינו במאגר הזה", "The app '{}' is not in this repository"),
    ("'{}' הוא יישום ליבה — אף תחום עסקי אינו מתקין את התשתית", "'{}' is a core app — no line of business installs the infrastructure"),
    ("הצורך «{}» מפנה ל-'{}', שאינו ב-`apps`", "The need “{}” points to '{}', which is not in `apps`"),
    ("הקובץ אינו YAML קריא — {}", "The file is not readable YAML — {}"),
    ("הקובץ אינו מקרה עסקי: הוא לא מפה", "The file is not a business case: it is not a map"),
    # ── the page an app that is off opens on ──
    ("הוא היה כבוי, ועולה עכשיו. הדף יתרענן לבד ויפתח אותו כשיהיה מוכן.", "It was off, and is starting now. This page refreshes by itself and opens it when it is ready."),
    ("הוא נכבה כשלא השתמשו בו, ועולה עכשיו. הדף יתרענן לבד ויפתח אותו כשיהיה מוכן.",
     "It was turned off while not in use, and is starting now. This page refreshes by itself and opens it when it is ready."),
    ("הוא פועל, והדף יפתח אותו עוד רגע.", "It is running, and this page opens it in a moment."),
    ("הוא פועל, אבל בדיקת התקינות שלו נכשלת. הדף ינסה שוב בעוד חצי דקה.", "It is running, but its health check fails. This page tries again in half a minute."),
    ("המכולה שלו חסרה בלשכה. אפשר להפעיל אותו שוב ממסך היישומים.", "Its container is missing from the DGO. It can be started again from the apps screen."),
    ("ההפעלה נכשלה. הדף ינסה שוב בעוד חצי דקה.", "Starting it failed. This page tries again in half a minute."),
    ("הוא כבוי בלשכה הזו. אפשר להפעיל אותו ממסך היישומים.", "It is off in this DGO. It can be started from the apps screen."),
    ("{} עצר אותו ביד ב־{}: {}. הוא יחזור לפעול מעצמו ב־{}.", "{} stopped it by hand at {}: {}. It will run again by itself at {}."),
    ("פרטים", "Details"),
    ("{} נעצר ביד", "{} was stopped by hand"),
    ("{} כבוי", "{} is off"),
    ("מפעיל את {}…", "Starting {}…"),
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
