"""english — what the mail screen's own server says in Hebrew, in English, for an English office (DGO-3868).

The screen's words are in both languages already, and what the mail service says comes here in the office's language
(mailapi's english.py). Here are the sign-in windows and the refusals of this server. The engine is said.py;
test_english.py reads the sources and fails on a sentence it lacks.
"""
from __future__ import annotations

import os

import said

REGISTRY = os.environ.get("DGO_REGISTRY_DIR") or "/registry"
SAYS = ("error",)

SAID = [
    ("שם תיבה נדרש", "A mailbox name is needed"),
    ("סגירת החלון", "Close the window"),
    ("חסרה כתובת החזרה של המסך — ההתחברות ל־Google לא נפתחה.", "The screen's return address is missing — signing in to Google was not opened."),
    ("ההתחברות ל־Google לא נפתחה", "Signing in to Google was not opened"),
    ("שירות החשבונות של הלשכה אינו עונה — ההתחברות ל־Google לא נפתחה. נסו שוב בעוד רגע.",
     "The DGO's accounts service does not answer — signing in to Google was not opened. Try again in a moment."),
    ("שירות החשבונות של הלשכה אינו עונה", "The DGO's accounts service does not answer"),
    ("כתובת ההסכמה שהתקבלה אינה של הסכמה חתומה ומאובטחת — ההתחברות ל־Google לא נפתחה.",
     "The consent address that came is not of a signed, secure consent — signing in to Google was not opened."),
    ("מחבר את החשבון", "Connecting the account"),
    ("מחבר את החשבון…", "Connecting the account…"),
    ("החשבון נבדק ונשמר בלשכה.", "The account is being checked and saved in the DGO."),
    ("לא ידוע אם החשבון נשמר. אפשר לטעון את החלון מחדש, או לחזור למסך.",
     "It is not known whether the account was saved. You can reload this window, or go back to the screen."),
    ("ההתחברות בוטלה", "Signing in was cancelled"),
    ("לא נוסף חשבון. אפשר לנסות שוב מתי שרוצים.", "No account was added. You can try again whenever you like."),
    ("החשבון לא נשמר. נסו להתחבר שוב.", "The account was not saved. Try to sign in again."),
    ("החשבון לא חובר", "The account was not connected"),
    ("החשבון חובר", "The account is connected"),
    ("ה־Gmail וה־Drive של החשבון זמינים עכשיו בלשכה.", "The account's Gmail and Drive are now available in the DGO."),
    # office_identity.py
    ("הדואר שלך נפתח מהכתובת של הלשכה עצמה, אחרי התחברות אליה.", "Your mail opens from the DGO's own address, after signing in to it."),
    ("לא ניתן היה לברר מול הלשכה מי מחובר — הדואר לא נפתח. נסו שוב בעוד רגע.",
     "The DGO could not say who is signed in — the mail was not opened. Try again in a moment."),
    ("לחשבון הזה אין מזהה בלשכה, ולכן לא נוצרה לו תיבה משלו.", "This account has no id in the DGO, so no mailbox of its own was made for it."),
    ("ניהול הדואר של הלשכה שמור למנהליה. התיבה שלך היא {}.", "Managing the DGO's mail is kept for its administrators. Your mailbox is {}."),
    ("התיבה הזאת אינה שלך. התיבה שלך היא {}.", "This mailbox is not yours. Your mailbox is {}."),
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
