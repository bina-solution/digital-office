"""israel — the accounting language of Israel, as DATA.

Nothing here is code that "knows" accounting: it is the vocabulary the engine reads. Every table has an
`as_of` and a `source`, because a rate that changed, a ceiling that is republished every January and a
form that was revised are facts with dates, not constants. Change a fact by editing a row; the engine
never hardcodes one.

Sources are primary and public: the VAT Law (חוק מס ערך מוסף, התשל"ו-1975) and its regulations, the
Income Tax Ordinance (פקודת מס הכנסה), the ITA's own published structures for the uniform structure
(מבנה אחיד) and periodic VAT report (דו"ח מפורט למע"מ / PCN874), and the Israeli Accounting Standards
Board / IFRS as adopted here. The curriculum chapters in `content/course/` are the office's own writing
over that ground — a text we may change, not a copy of anyone's book.
"""

from __future__ import annotations

# ── the periodic facts ────────────────────────────────────────────────────────────────────────────

VAT_RATES = [
    # (from, rate, note) — the rate that applies to a date is the last row at or before it.
    {"from": "1993-01-01", "rate": 0.17, "note": "17%"},
    {"from": "2013-06-02", "rate": 0.18, "note": "18% (העלאה זמנית)"},
    {"from": "2015-10-01", "rate": 0.17, "note": "17%"},
    {"from": "2025-01-01", "rate": 0.18, "note": "18% — בתוקף"},
]
VAT_AS_OF = "2026-12"

#: עסק שמחזורו מעל הסף מדווח דו-חודשי; מתחתיו — דו-חודשי כברירת מחדל גם כן, וחודשי לפי בחירה/חיוב.
VAT_REPORTING = {
    "monthly_threshold": 1_500_000,      # מחזור שנתי שמעליו דיווח חודשי (תקנה 4 לתקנות מע"מ)
    "as_of": "2026-01",
    "source": "תקנות מס ערך מוסף (רישום), התשל\"ו-1976",
}

#: עוסק פטור — תקרת מחזור שנתית. מתעדכן כל ינואר; משרד עוסק מורשה נדרש מעליו.
OSEK_PATUR_CEILING = [
    {"year": 2024, "amount": 120_000},
    {"year": 2025, "amount": 120_000},
    {"year": 2026, "amount": 122_833},
]

#: מספר הקצאה (חשבוניות ישראל) — הסף הוא לפני מע"מ, לפי מועד החשבונית.
ALLOCATION_THRESHOLD = [
    {"from": "2024-05-05", "amount": 25_000},
    {"from": "2025-01-01", "amount": 20_000},
    {"from": "2026-01-01", "amount": 10_000},
    {"from": "2026-06-01", "amount": 5_000},
]

#: הוצאות מוכרות — עמודות "מותר/אסור" שחוזרות בכל שיעור מס.
DEDUCTION_LIMITS = [
    {"what": "כיבודים", "he": "הוצאות כיבוד ואירוח", "rule": "2/3 מההוצאה מוכר, עד תקרה", "as_of": "2026-01"},
    {"what": "רכב", "he": "הוצאות רכב פרטי", "rule": "הוצאות שוטפות מוכרות לפי שיעור; פחת לפי שיעור מוגבל", "as_of": "2026-01"},
    {"what": "טלפון", "he": "טלפון וכיבולים", "rule": "מוכר לפי שימוש עסקי; חלק פרטי אינו מוכר", "as_of": "2026-01"},
]

# ── the chart of accounts ─────────────────────────────────────────────────────────────────────────
# `class` is the statement it lands on; `nature` is the side its balance normally sits on.
# Codes follow the Israeli convention the accountant and the software both read:
#   1xxx נכסים · 2xxx התחייבויות · 3xxx הון · 4xxx הכנסות · 5xxx עלות המכירות · 6xxx הוצאות תפעול · 7xxx מימון · 8xxx אחר

ACCOUNTS = [
    # נכסים
    ("1010", "קופה", "asset", "debit", "cash"),
    ("1011", "קופה קטנה", "asset", "debit", "cash"),
    ("1020", "בנק — חשבון עו\"ש", "asset", "debit", "bank"),
    ("1021", "בנק — חשבון נוסף", "asset", "debit", "bank"),
    ("1030", "כרטיסי אשראי לסילוק", "asset", "debit", "cash"),
    ("1100", "לקוחות — חייבים", "asset", "debit", "receivable"),
    ("1101", "לקוחות — חשבוניות מס", "asset", "debit", "receivable"),
    ("1102", "לקוחות — ספקים וחברות קשורות", "asset", "debit", "receivable"),
    ("1109", "הפרשה לחובות מסופקים", "asset", "credit", "receivable"),
    ("1200", "מלאי — חומרי גלם", "asset", "debit", "inventory"),
    ("1210", "מלאי — מוצרים מוגמרים", "asset", "debit", "inventory"),
    ("1300", "הוצאות נדחות", "asset", "debit", "prepaid"),
    ("1310", "מקדמות לספקים", "asset", "debit", "prepaid"),
    ("1320", "מע\"מ תשומות — ניתן לקיזוז", "asset", "debit", "vat_input"),
    ("1321", "מע\"מ תשומות — לא ניתן לקיזוז", "asset", "debit", "vat_input"),
    ("1330", "מס הכנסה — מקדמות", "asset", "debit", "tax"),
    ("1340", "מס שכר — ניכויים", "asset", "debit", "tax"),
    ("1400", "רכוש קבוע — מחשבים וציוד", "asset", "debit", "fixed"),
    ("1410", "רכוש קבוע — ריהוט", "asset", "debit", "fixed"),
    ("1420", "רכוש קבוע — כלי רכב", "asset", "debit", "fixed"),
    ("1490", "פחת נצבר", "asset", "credit", "fixed"),
    # התחייבויות
    ("2010", "ספקים — זכאים", "liability", "credit", "payable"),
    ("2011", "ספקים — חשבוניות מס", "liability", "credit", "payable"),
    ("2020", "נושים אחרים", "liability", "credit", "payable"),
    ("2100", "מע\"מ עסקאות — לתשלום", "liability", "credit", "vat_output"),
    ("2110", "מע\"מ לתשלום/להחזר", "liability", "credit", "vat_output"),
    ("2120", "מס הכנסה — לתשלום", "liability", "credit", "tax"),
    ("2130", "ביטוח לאומי — לתשלום", "liability", "credit", "tax"),
    ("2140", "ניכוי מס במקור — לתשלום", "liability", "credit", "tax"),
    ("2150", "שכר — לתשלום", "liability", "credit", "payroll"),
    ("2200", "הלוואות לזמן ארוך", "liability", "credit", "loan"),
    ("2210", "הלוואות — חלק שוטף", "liability", "credit", "loan"),
    ("2300", "הכנסות מראש / הכנסות נדחות", "liability", "credit", "deferred"),
    # הון
    ("3010", "הון מניות", "equity", "credit", "capital"),
    ("3020", "חשבון בעלים/משיכות", "equity", "debit", "capital"),
    ("3030", "עודפים — יתרת פתיחה", "equity", "credit", "capital"),
    ("3040", "עודפים — שנה נוכחית", "equity", "credit", "capital"),
    ("3050", "דיבידנדים", "equity", "debit", "capital"),
    # הכנסות
    ("4010", "מכירות — סחורה", "income", "credit", "sales"),
    ("4020", "מכירות — שירותים", "income", "credit", "sales"),
    ("4030", "מכירות — פרויקטים", "income", "credit", "sales"),
    ("4040", "הכנסות — ריבית והצמדה", "income", "credit", "finance_income"),
    ("4090", "הנחות מכר / זיכויים", "income", "debit", "sales"),
    # עלות המכירות
    ("5010", "עלות סחורה שנמכרה", "expense", "debit", "cogs"),
    ("5020", "עלות שכר עבודה ישיר", "expense", "debit", "cogs"),
    ("5030", "קבלנות משנה", "expense", "debit", "cogs"),
    # הוצאות תפעול
    ("6010", "שכירות", "expense", "debit", "opex"),
    ("6020", "חשמל ומים", "expense", "debit", "opex"),
    ("6030", "תקשורת ואינטרנט", "expense", "debit", "opex"),
    ("6040", "שיווק ופרסום", "expense", "debit", "opex"),
    ("6050", "רכב והוצאות נסיעה", "expense", "debit", "opex"),
    ("6060", "משרד ורו\"ח", "expense", "debit", "opex"),
    ("6070", "ביטוח", "expense", "debit", "opex"),
    ("6080", "תוכנה ומחשוב", "expense", "debit", "opex"),
    ("6090", "הוצאות אחרות", "expense", "debit", "opex"),
    ("6100", "שכר עבודה ומשכורות", "expense", "debit", "payroll"),
    ("6110", "הוצאות סוציאליות", "expense", "debit", "payroll"),
    ("6120", "פחת", "expense", "debit", "depreciation"),
    # מימון ואחר
    ("7010", "הוצאות ריבית", "expense", "debit", "finance"),
    ("7020", "עמלות בנק", "expense", "debit", "finance"),
    ("7030", "הפרשי שער", "expense", "debit", "finance"),
    ("8010", "מס הכנסה — הוצאה", "expense", "debit", "tax"),
    ("8020", "הוצאות שאינן מוכרות", "expense", "debit", "tax"),
]

CLASS_HE = {
    "asset": "נכסים",
    "liability": "התחייבויות",
    "equity": "הון עצמי",
    "income": "הכנסות",
    "expense": "הוצאות",
}


def accounts():
    out = []
    for code, name, cls, nature, tag in ACCOUNTS:
        out.append({
            "code": code, "name": name, "class": cls, "class_he": CLASS_HE[cls],
            "nature": nature, "tag": tag,
            "statement": "balance" if cls in ("asset", "liability", "equity") else "pnl",
        })
    return out


def vat_rate(date_iso: str) -> float:
    """The rate in force on a date (ISO). Never a constant: the rate moved five times since 1993."""
    best = VAT_RATES[0]
    for row in VAT_RATES:
        if str(date_iso)[:10] >= row["from"]:
            best = row
    return best["rate"]


def allocation_threshold(date_iso: str) -> int:
    best = ALLOCATION_THRESHOLD[0]
    for row in ALLOCATION_THRESHOLD:
        if str(date_iso)[:10] >= row["from"]:
            best = row
    return best["amount"]


# ── how a document becomes an entry ───────────────────────────────────────────────────────────────
# A rule is (template, optional conditions). `{total}`/`{vat}`/`{net}` are filled from the document.
# The counterparty sits on a control account only when the caller names one; otherwise the cash/bank
# account — which is what a receipt means.

DOC_RULES = [
    {
        "id": "invoice-out",
        "when": {"direction": "out", "type": ["INVOICE"]},
        "he": "חשבונית מס שיצאה: לקוחות חובה, מע\"מ עסקאות זכות, הכנסות זכות",
        "lines": [
            {"side": "debit", "account": "1100", "amount": "total"},
            {"side": "credit", "account": "4010", "amount": "net"},
            {"side": "credit", "account": "2100", "amount": "vat"},
        ],
    },
    {
        "id": "invoice-in",
        "when": {"direction": "in", "type": ["INVOICE"]},
        "he": "חשבונית מס שנכנסה: הוצאה חובה, מע\"מ תשומות חובה, ספקים זכות",
        "lines": [
            {"side": "debit", "account": "6090", "amount": "net"},
            {"side": "debit", "account": "1320", "amount": "vat"},
            {"side": "credit", "account": "2010", "amount": "total"},
        ],
    },
    {   # an invoice and its receipt in one document: the sale, and the money that came with it. The customer owes nothing
        "id": "invoice-receipt-out",
        "when": {"direction": "out", "type": ["INVOICE_RECEIPT"]},
        "he": "חשבונית מס קבלה שיצאה: גם המכירה וגם התשלום — הלקוח מחויב ומזוכה, והכסף בבנק",
        "lines": [
            {"side": "debit", "account": "1100", "amount": "total"},
            {"side": "credit", "account": "4010", "amount": "net"},
            {"side": "credit", "account": "2100", "amount": "vat"},
            {"side": "debit", "account": "1020", "amount": "total"},
            {"side": "credit", "account": "1100", "amount": "total"},
        ],
    },
    {
        "id": "invoice-receipt-in",
        "when": {"direction": "in", "type": ["INVOICE_RECEIPT"]},
        "he": "חשבונית מס קבלה שנכנסה: גם ההוצאה וגם התשלום — הספק מזוכה ומחויב, והכסף יצא מהבנק",
        "lines": [
            {"side": "debit", "account": "6090", "amount": "net"},
            {"side": "debit", "account": "1320", "amount": "vat"},
            {"side": "credit", "account": "2010", "amount": "total"},
            {"side": "debit", "account": "2010", "amount": "total"},
            {"side": "credit", "account": "1020", "amount": "total"},
        ],
    },
    {
        "id": "receipt-out",
        "when": {"direction": "out", "type": ["RECEIPT"]},
        "he": "קבלה: בנק חובה, לקוחות זכות",
        "lines": [
            {"side": "debit", "account": "1020", "amount": "total"},
            {"side": "credit", "account": "1100", "amount": "total"},
        ],
    },
    {
        "id": "receipt-in",
        "when": {"direction": "in", "type": ["RECEIPT"]},
        "he": "קבלה ששילמנו: ספקים חובה, בנק זכות",
        "lines": [
            {"side": "debit", "account": "2010", "amount": "total"},
            {"side": "credit", "account": "1020", "amount": "total"},
        ],
    },
    {
        "id": "credit-note-out",
        "when": {"direction": "out", "type": ["CREDIT_NOTE"]},
        "he": "חשבונית זיכוי: הכנסות חובה, מע\"מ עסקאות חובה, לקוחות זכות",
        "lines": [
            {"side": "debit", "account": "4090", "amount": "net"},
            {"side": "debit", "account": "2100", "amount": "vat"},
            {"side": "credit", "account": "1100", "amount": "total"},
        ],
    },
    {
        "id": "credit-note-in",
        "when": {"direction": "in", "type": ["CREDIT_NOTE"]},
        "he": "זיכוי מספק: ספקים חובה, מע\"מ תשומות זכות, הוצאה זכות",
        "lines": [
            {"side": "debit", "account": "2010", "amount": "total"},
            {"side": "credit", "account": "1320", "amount": "vat"},
            {"side": "credit", "account": "6090", "amount": "net"},
        ],
    },
    {
        "id": "no-entry",
        "when": {"direction": "any", "type": ["QUOTE", "ORDER", "PROPOSAL", "NDA", "SERVICE_AGREEMENT",
                                             "WORK_ORDER", "PAYMENT_REQUEST", "STATEMENT", "REPORT",
                                             "LETTER", "UNKNOWN"]},
        "he": "מסמך שאינו אירוע חשבונאי — אינו נרשם בספרים, רק נשמר",
        "lines": [],
    },
]

# ── the reports a business files, and what each one is ────────────────────────────────────────────
# Each name and what it is for are the Tax Authority's own (gov.il, read 2026-12): the page is the row's `source`.

FORMS = {
    "1301": {
        "he": "הדוח השנתי למס הכנסה של יחיד או של בעל עסק שאינו חברה",
        "when": "פעם בשנה, על השנה שחלפה",
        "source": "https://www.gov.il/he/service/reporting-and-payment-2025-annual-tax-report-for-individuals",
    },
    "1214": {
        "he": "הדוח השנתי למס הכנסה של חברה",
        "when": "פעם בשנה, על השנה שחלפה",
        "source": "https://www.gov.il/he/service/reporting-and-payment-annual-tax-report-2025-companies",
    },
    "6111": {
        "he": "הנספח לדוח השנתי: המאזן, הרווח וההפסד וההתאמה למס, כל סעיף בקוד שלו",
        "when": "יחד עם הדוח השנתי, לעסק שמחזורו מעל 300,000 ש״ח בשנה",
        "source": "https://www.gov.il/he/service/itc6111",
    },
    "874": {
        "he": "הדוח המפורט למע״מ (PCN874): כל עסקה בתקופה, שורה אחת לכל אחת",
        "when": "עד 23 בחודש, למי שחייב בדיווח מפורט",
        "source": "https://www.gov.il/he/service/reporting-or-payment-of-vat-reports",
    },
    "126": {
        "he": "הדוח השנתי של מעסיק: השכר ששולם לכל עובד והמס שנוכה ממנו",
        "when": "פעם בשנה, רק למי שיש לו עובדים",
        "source": "https://www.gov.il/he/service/report126",
    },
    "856": {
        "he": "הדוח השנתי על מס שנוכה מתשלומים שאינם שכר, כמו ספקים וקבלנים",
        "when": "פעם בשנה, רק למי שמנכה מס במקור",
        "source": "https://www.gov.il/he/service/report126",
    },
}

#: What the law asks of a business once a year, by what it is («זהות», entity_type). The day is the law's; the Authority
#: often gives more time for a year and says so on the page, so an entry says «by law» and carries the page.
DUES_AS_OF = "2026-12"
DUES = [
    {"id": "osek-patur", "who": ("עוסק פטור",), "month": 1, "day": 31,
     "he": "הצהרת עוסק פטור למע״מ על {year}",
     "notes": "מצהירים פעם בשנה על מחזור העסקאות של {year}. מי שלא מצהיר עלול להתחייב במע״מ.",
     "source": "https://www.gov.il/he/service/vat-declarationisexempt"},
    {"id": "micro", "who": ("עוסק פטור",), "month": 3, "day": 31,
     "he": "דיווח מקוצר לעסק זעיר על {year}",
     "notes": "רק למי שרשום ברשות המסים כעסק זעיר, במקום הדוח השנתי של מאי.",
     "source": "https://www.gov.il/he/service/report-and-payment-for-micro-business-owner"},
    {"id": "1301", "who": ("עוסק פטור", "עוסק מורשה"), "month": 5, "day": 31,
     "he": "דוח שנתי למס הכנסה על {year}",
     "notes": "טופס 1301. זה המועד לפי החוק להגשה באינטרנט, ורשות המסים מאריכה אותו לעתים. "
              "מי שהגיש דיווח מקוצר לעסק זעיר לא מגיש אותו.",
     "source": "https://www.gov.il/he/service/reporting-and-payment-2025-annual-tax-report-for-individuals"},
    {"id": "1214", "who": ("חברה", "בע״מ", 'בע"מ'), "month": 5, "day": 31,
     "he": "דוח שנתי של החברה למס הכנסה על {year}",
     "notes": "טופס 1214 עם הדוחות הכספיים. זה המועד לפי החוק, ורשות המסים מאריכה אותו לעתים.",
     "source": "https://www.gov.il/he/service/reporting-and-payment-annual-tax-report-2025-companies"},
]


def dues(entity_type: str, years) -> list:
    """What a business of this kind files in those years: [{key, title, start, all_day, notes, path}] (calendar.v1).
    A kind nobody wrote down (a partnership, an association) files nothing here: a wrong date is worse than none."""
    kind, out = str(entity_type or ""), []
    for y in years:
        for d in DUES:
            if any(w in kind for w in d["who"]):
                out.append({"key": f"{d['id']}-{y}", "title": d["he"].format(year=y - 1), "all_day": True, "path": "reports",
                            "start": f"{y}-{d['month']:02d}-{d['day']:02d}",
                            "notes": d["notes"].format(year=y - 1) + "\n" + d["source"]})
    return sorted(out, key=lambda e: e["start"])


# ── the vocabulary: terms a person starting in accounting must be able to say ─────────────────────

TERMS = [
    ("פקודת יומן", "journal entry", "רישום דו-צדדי: חיוב בצד אחד, זכות בצד אחר, באותו סכום"),
    ("חובה / זכות", "debit / credit", "שני צדי החשבון; כל רישום שומר על שוויון ביניהם"),
    ("כרטסת", "ledger account", "כל התנועות של חשבון אחד, בסדר תאריכים, עם יתרה מצטברת"),
    ("מאזן בוחן", "trial balance", "כל החשבונות ויתרותיהם; סכום החיובים שווה לסכום הזכויות"),
    ("מאזן", "balance sheet", "תמונת מצב בתאריך: נכסים = התחייבויות + הון"),
    ("דו\"ח רווח והפסד", "profit & loss", "הכנסות פחות הוצאות בתקופה"),
    ("מע\"מ עסקאות", "output VAT", "מס על מכירות — התחייבות לרשות המסים"),
    ("מע\"מ תשומות", "input VAT", "מס על קניות — נכס שאפשר לקזז"),
    ("מע\"מ לתשלום", "VAT payable", "עסקאות פחות תשומות; שלילי = להחזר"),
    ("מקדמות מס הכנסה", "income tax advances", "תשלומים חודשיים/דו-חודשיים על חשבון המס השנתי"),
    ("ניכוי מס במקור", "withholding tax", "מס שמנכים ללקוח/ספק ומעבירים לרשות"),
    ("הפרשה", "accrual", "הוצאה שנרשמה לפני ששולמה"),
    ("פחת", "depreciation", "הוצאת רכוש קבוע על פני שנות השימוש"),
    ("מלאי", "inventory", "סחורה שנשארה בסוף התקופה, בעלות"),
    ("הכנסה מראש", "deferred income", "כסף שהתקבל לפני שהשירות ניתן"),
    ("עוסק פטור", "exempt dealer", "עסק מתחת לתקרת מחזור: אינו גובה מע\"מ"),
    ("עוסק מורשה", "licensed dealer", "עסק רשום במע\"מ: גובה ומקזז"),
    ("חברה בע\"מ", "limited company", "ישות משפטית נפרדת; מדווחת מס חברות ודו\"ח שנתי"),
    ("מבנה אחיד", "uniform structure", "קובץ מובנה שמעבירים לרשות המסים ולתוכנת הנהלת חשבונות"),
    ("מספר הקצאה", "allocation number", "מספר מחשבוניות ישראל לחשבונית מעל הסף"),
    ("קיזוז", "offsetting", "ניכוי מע\"מ תשומות מִמע\"מ עסקאות"),
    ("יתרת פתיחה", "opening balance", "היתרה שאיתה נפתחת תקופה"),
    ("התאמת בנק", "bank reconciliation", "השוואת תנועות הבנק לספרים"),
    ("חייב בספק", "supplier debit", "ספק שחייב לנו — מקדמה או זיכוי שלא נוצל"),
]

CURRICULUM_INDEX = [
    ("01", "מהי הנהלת חשבונות", "basic", "התמונה הגדולה: מי מדווח למי, ולמה הספרים קיימים"),
    ("02", "המשוואה החשבונאית והרישום הכפול", "basic", "נכסים = התחייבויות + הון, ומכאן כל פקודה"),
    ("03", "לוח החשבונות הישראלי", "basic", "המבנה 1–8, מה כל מחלקה מספרת"),
    ("04", "מחזור החשבונאות", "basic", "מהמסמך ליומן לכרטסת למאזן בוחן ולדוחות"),
    ("05", "מע\"מ — עסקאות, תשומות ודיווח", "vat", "המס הישראלי: שיעורים, קיזוז, דו\"ח 874"),
    ("06", "חשבוניות ישראל ומספר הקצאה", "vat", "הספים, מי חייב, ומה קורה כשאין מספר"),
    ("07", "מס הכנסה — מקדמות, ניכויים ומס חברות", "tax", "התשלום השוטף וההתחשבנות השנתית"),
    ("08", "שכר וביטוח לאומי", "payroll", "מברוטו לנטו, ותפקיד המעסיק כנאמן"),
    ("09", "נכסים קבועים, פחת ומלאי", "advanced", "הקצאת עלות על פני זמן"),
    ("10", "התאמות, הפרשות וסגירת תקופה", "advanced", "מה שנדרש כדי שהדוחות יאמרו אמת"),
    ("11", "הדוחות הכספיים", "advanced", "מאזן, רווח והפסד, תזרים, ונספחי החובה"),
    ("12", "מסלולי החשבונאי בישראל", "career", "ספר, רו\"ח, יועץ מס, חשב שכר, פקיד שומה — מה לומדים ומה נדרש"),
]
