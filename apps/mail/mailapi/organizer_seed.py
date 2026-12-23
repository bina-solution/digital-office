"""Idempotent boot seed for the organiser rules (RELEASE-DECISIONS N1: one rule store).

The tag rules used to live in indox's supabase table ``tag_rules``. They live here now — this
module seeds ``/data/organizer-defaults.json`` from the shipped fixture the first time the service
starts with an empty volume, so a fresh machine gets a working label engine without a manual
import. Existing volumes are NEVER touched: the seed is create-only, not update.

The seed goes through the SAME validation every PUT does (options.put_defaults), so the fixture
cannot drift into a shape the editor would refuse; ``test_organizer_rules.py`` proves the shipped
fixture passes. The fixture file is copied into the image by the Dockerfile.
"""
import json
import os

FIXTURE_PATH = os.environ.get(
    "ORGANIZER_SEED_FIXTURE", "/app/fixtures/tag_rules.json")

# The rules that belong to INDOX's own pipelines: the «to sync» labels its flows read (DOC_TO_SYNC, BS_TO_SYNC,
# DOC_LINK_TO_SYNC) and the «sync state» labels they stamp (IN_PROGRESS … ACTION_FAILED). An office WITHOUT INDOX
# has no use for them, and seeding them left EXW's English mailbox with twenty Hebrew automation folders
# (the owner, msg 4663: «Indox לא רלוונטי בכלל ל exw»; DGO-3868). PROCESSED stays: it is the mail organizer's own
# cursor (mailapi/service.py).
INDOX_KEYS = frozenset({
    "BS_TO_SYNC", "DOC_TO_SYNC", "DOC_LINK_TO_SYNC", "IN_PROGRESS", "SAVED_INVOICE", "SYNCED_DOC", "SYNCED_BS",
    "FAILED_BS", "SAVED_SHIPMENT", "FOUND_UNKNOWN", "ACTION_DONE", "ACTION_FAILED",
})

# The English names of the fixture's labels (DGO-3868). An English office seeds its organizer with these; the
# Hebrew office keeps the fixture's own. The trailing space of SUPPLIER_MAIL is kept, because the Hebrew label has
# it and the fixture's own rule refers to the name without it — the twin keeps the same behaviour, defect and all.
LABEL_EN = {
    "SEND_FAILED": "send-failed",
    "DOMAIN_RELATED": "domain-related",
    "AUTOMATION_INFRA": "automation-infrastructure",
    "INVOICE_RELATED": "invoice-related",
    "SUPPLIER_MAIL": "supplier-mail ",
    "CORRESPONDENCE_STARTED": "correspondence-started",
    "PROMOTIONAL": "promotional-mail",
    "BS_REPORT_REQUEST": "aging-report-request",
    "SUPPLIER_CORRESPONDENCE": "supplier-correspondence",
    "BS_TO_SYNC": "automation-save-aging-reports",
    "DOC_TO_SYNC": "automation-save-documents",
    "ARCHIVE_PROMO": "-INBOX",
    "DOC_LINK_TO_SYNC": "automation-document-link",
    "IN_PROGRESS": "automation-in-progress",
    "SAVED_INVOICE": "automation-tax-invoice-saved",
    "SYNCED_DOC": "automation-documents-saved",
    "SYNCED_BS": "automation-aging-report-saved",
    "FAILED_BS": "automation-aging-report-failed",
    "PROCESSED": "labels-processed",
    "SAVED_SHIPMENT": "automation-delivery-note-saved",
    "FOUND_UNKNOWN": "automation-unknown-document-found",
    "ACTION_DONE": "indox - action done",
    "ACTION_FAILED": "indox - action failed",
}

# The label NAMES that appear inside a RULE expression (in `email.labels`), as the fixture writes them — including
# the spellings that already match no label — and their English twins. Only label names are translated; the Hebrew
# CONTENT the rules search for in the mail itself («פרסומת», «דוח גיול», «כרטסת») is text, not a label, and stays.
# The spellings that match no label today («שליחה-נשלחה», «בקשת-ממספכם», «קשור-לתשתיות-אוטומציה», «התכתבות-שהתחלתי»,
# «התכתבות שהתחלתי») get English twins that also match none, so the twin behaves exactly as the Hebrew seed does.
RULE_LABEL_EN = {
    "בקשת-דוח-גיול": "aging-report-request",
    "בקשת-ממספכם": "request-from-your-supplier",
    "התכתבות שהתחלתי": "correspondence started by me",
    "התכתבות-שהתחלנו": "correspondence-started",
    "התכתבות-שהתחלתי": "correspondence-started-by-me",
    "לטיפול-אוטומציה-שמירת-דוחות-גיול": "automation-save-aging-reports",
    "מייל-מספק": "supplier-mail",
    "מייל-פרסומת": "promotional-mail",
    "קשור-לדומיין": "domain-related",
    "קשור-לחשבונית": "invoice-related",
    "קשור-לתשתיות-אוטומציה": "automation-infrastructures",
    "שליחה-נשלחה": "send-succeeded",
}


def office_lang():
    """«he» or «en» — the office's language from the compiled registry's locale.json (the file the console and
    every app read); «he» when it is absent or half-written (DGO-3868)."""
    path = os.environ.get("OFFICE_LOCALE_FILE") or os.path.join(
        os.environ.get("DGO_REGISTRY_DIR") or "/registry", "locale.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return "he"
    code = str(doc.get("active") or "") if isinstance(doc, dict) else ""
    return code if code in ("he", "en") else "he"


def _registry_apps():
    """The ids of the apps installed in this office, from the compiled registry; None when it cannot be read —
    and then nothing is assumed about INDOX (the seed keeps every rule, as before)."""
    path = os.path.join(os.environ.get("DGO_REGISTRY_DIR") or "/registry", "office.apps.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    apps = doc.get("apps") if isinstance(doc, dict) else None
    if not isinstance(apps, list):
        return None
    return {str(a.get("app")) for a in apps if isinstance(a, dict)}


def _english(rows):
    """The English twin of the fixture's rows: LABEL from LABEL_EN, and every label NAME inside RULE from
    RULE_LABEL_EN — the quoted name only, never the content words the rules search for."""
    out = []
    for r in rows:
        r = dict(r)
        r["LABEL"] = LABEL_EN.get(r.get("KEY"), r.get("LABEL"))
        rule = r.get("RULE") or ""
        for he, en in RULE_LABEL_EN.items():
            rule = rule.replace('"' + he + '"', '"' + en + '"')
        r["RULE"] = rule
        out.append(r)
    return out


def _rows_from_fixture():
    try:
        with open(FIXTURE_PATH, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(rows, list):
        return []
    # keep only the rule columns the engine + UI consume
    keep = ("EVENT", "KEY", "LABEL", "RULE", "TYPE", "label_id", "row_number")
    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("KEY"):
            continue
        out.append({k: r[k] for k in keep if k in r})
    out.sort(key=lambda r: r.get("row_number") or 0)
    return out


def seed_if_missing():
    """Create the defaults singleton from the fixture when absent. Returns a
    short status string for the startup log."""
    import options
    if os.path.exists(options.DEFAULTS_PATH):
        return "organizer defaults already present — not seeding"
    rules = _rows_from_fixture()
    if not rules:
        return f"organizer seed skipped: no fixture rows at {FIXTURE_PATH}"
    lang = office_lang()
    if lang == "en":
        rules = _english(rules)
    apps = _registry_apps()
    indox = apps is None or "indox" in apps
    if apps is not None and not indox:
        rules = [r for r in rules if r.get("KEY") not in INDOX_KEYS]
    doc = {"mail": {"organizer": {"mode": "default", "rules": rules}}}
    try:
        options.put_defaults(doc)
    except options.ValidationError as e:
        return "organizer seed REFUSED by validation: %s" % json.dumps(e.problems, ensure_ascii=False)[:800]
    return f"organizer defaults seeded from fixture ({len(rules)} rules, {lang}{', no indox' if not indox else ''})"
