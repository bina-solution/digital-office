#!/usr/bin/env python3
"""test_english — a page in English reads this app's server in English (DGO-3313).

    python3 apps/entities/tests/test_english.py      # stdlib only: exit 0 = it holds
"""
import os
import sys

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)
import english  # noqa: E402
import patterns  # noqa: E402

CASES = {
    "חסר שם": "A name is missing",
    "«לקוח» נוסף": "“Customer” added",
    "«ספק» עודכן: בנק, סניף": "“Supplier” updated: Bank, Branch",
    "עודכנו: שם, טלפון": "Updated: Name, Phone",
    "עודכנו: שום שדה לא השתנה": "Updated: no field changed",
    "ארגון «גינות» · לקוח, ספק": "Organization “גינות” · Customer, Supplier",
    "עובד/ת ב «גינות»": "Works at “גינות”",
    "התפקיד «איש קשר» הוא של אדם": "The role “Contact person” belongs to: Person",
    "אי אפשר: לישות יש התפקיד «חברה», שהוא של ארגון או אדם בלבד":
        "Not possible: the entity has the role “Company”, which belongs only to: Organization or Person",
    "email: ארוך מדי (עד 400 תווים)": "email: too long (up to 400 characters)",
    "dana (המסך)": "dana (the screen)",
    "דנה כהן": "דנה כהן",
}
bad = [f"{he} → {english.english(he)!r}, not {en!r}" for he, en in CASES.items() if english.english(he) != en]
# every refusal and every history line of the store has English: its fixed words are read off the source
import said  # noqa: E402
seen, missing = said.unknown([os.path.join(APP, "store.py")], english.SAID, own=("_labels", "_name_key", "create", "relate"))
bad += [f"no English for {m}" for m in missing if not any(w in m for w in ("עודכן", "עודכנו", "עוסק", "שותפות", "חברה בע"))]
bad += [f"{k} has no English" for k, v in {**patterns.KINDS, **patterns.ROLES, **patterns.RELATIONS}.items() if not v.get("en")]
if seen < 20:
    bad.append(f"only {seen} sentences found: the source was not read")
print("\n".join("  ✗ " + b for b in bad) if bad else f"PASS  test_english: {len(CASES)} cases, {seen} sentences of the store")
sys.exit(1 if bad else 0)
