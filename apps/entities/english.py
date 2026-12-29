"""english — what this app's server says in Hebrew, in English, for a page whose language is English (DGO-3313).

A refusal and a line of an entity's history pass here on the way out, when the page asks in English (`accept-language`,
app.py). The names of kinds, roles and fields come from patterns.py's own pairs. The engine is said.py;
tests/test_english.py reads the sources and fails on a Hebrew sentence this table lacks.
"""
from __future__ import annotations

import re

import patterns
import said

_NAMES = {**{v["he"]: v["en"] for v in patterns.KINDS.values()}, **{v["he"]: v["en"] for v in patterns.ROLES.values()},
          **{f[1]: f[2] for f in patterns.ENTITY_FIELDS}, **{f[1]: f[2] for v in patterns.ROLES.values() for f in v["fields"]},
          "שם": "Name", "סוג": "Kind", "שום שדה לא השתנה": "no field changed"}

SAID = [
    ("השדות נשלחים כאובייקט: {\"שדה\": \"ערך\"}", "The fields are sent as an object: {\"field\": \"value\"}"),
    ("התפקידים נשלחים כאובייקט: {\"customer\": {…}}", "The roles are sent as an object: {\"customer\": {…}}"),
    ("שדה לא מוכר: {} (השדות: {})", "Unknown field: {} (the fields: {})"),
    ("{}: ארוך מדי (עד {} תווים)", "{}: too long (up to {} characters)"),
    ("{}: אחד מ-{}", "{}: one of {}"),
    ("תפקיד לא מוכר: {} (התפקידים: {})", "Unknown role: {} (the roles: {})"),
    ("חסר שם", "A name is missing"),
    ("השם ארוך מדי (עד {} תווים)", "The name is too long (up to {} characters)"),
    ("סוג לא מוכר: אדם (person) או ארגון (organization)", "Unknown kind: a person or an organization"),
    ("אי אפשר: הישות «עובדת ב» ארגון, וזה קשר של אדם — הסירו את הקשר קודם",
     "Not possible: the entity “works at” an organization, and that is a person's relation — remove it first"),
    ("אי אפשר: אנשים «עובדים ב» ישות זו, וזה קשר לארגון — הסירו את הקשרים קודם",
     "Not possible: people “work at” this entity, and that is a relation to an organization — remove those first"),
    ("קשר לא מוכר: {} (הקשרים: {})", "Unknown relation: {} (the relations: {})"),
    ("ישות לא מתקשרת לעצמה", "An entity is not related to itself"),
    ("«עובד/ת ב» הוא קשר של אדם לארגון", "“Works at” is a relation of a person to an organization"),
    # ── what changed ──
    ("הועבר לארכיון", "Moved to the archive"),
    ("הוחזר מהארכיון", "Brought back from the archive"),
    ("קשר הוסר", "Relation removed"),
    ("{} (המסך)", "{} (the screen)"),
]
# a role's name stands in quotes, where the engine keeps a person's words: each role has its own rows
for _he, _en in ((v["he"], v["en"]) for v in patterns.ROLES.values()):
    SAID += [(f"«{_he}» נוסף", f"“{_en}” added"), (f"«{_he}» הוסר", f"“{_en}” removed"),
             (f"התפקיד «{_he}» הוא של {{}} או {{}}", f"The role “{_en}” belongs to: {{}} or {{}}"),
             (f"התפקיד «{_he}» הוא של {{}}", f"The role “{_en}” belongs to: {{}}"),
             (f"אי אפשר: לישות יש התפקיד «{_he}», שהוא של {{}} או {{}} בלבד", f"Not possible: the entity has the role “{_en}”, which belongs only to: {{}} or {{}}"),
             (f"אי אפשר: לישות יש התפקיד «{_he}», שהוא של {{}} בלבד", f"Not possible: the entity has the role “{_en}”, which belongs only to: {{}}")]
SAID += list(_NAMES.items())
_table = said.table(SAID)
_UPDATED = re.compile("(?:«(.+?)» )?(?:עודכן|עודכנו): (.+)", re.S)
_CREATED = re.compile("(" + "|".join(v["he"] for v in patterns.KINDS.values()) + ") «(.*)»(?: · ([^«»]+))?", re.S)
_RELATED = re.compile("(" + "|".join(v["he"] for v in patterns.RELATIONS.values()) + ") «(.*)»", re.S)


def _names(line: str) -> str:
    return ", ".join(_NAMES.get(x, x) for x in line.split(", "))


def english(text: str) -> str:
    """A sentence in English; a person's own words in it (an entity's name) stay as they are."""
    if m := _UPDATED.fullmatch(text):
        return (f"“{_names(m[1])}” updated: " if m[1] else "Updated: ") + _names(m[2])
    if m := _CREATED.fullmatch(text):
        return f"{_NAMES[m[1]]} “{m[2]}”" + (f" · {_names(m[3])}" if m[3] else "")
    if m := _RELATED.fullmatch(text):
        en = next(v["en"] for v in patterns.RELATIONS.values() if v["he"] == m[1])
        return f"{en.capitalize()} “{m[2]}”"
    return _table(text)
