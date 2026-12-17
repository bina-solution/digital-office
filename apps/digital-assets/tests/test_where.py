"""Where each field of the business is FILLED (msg 2929: «תן לי קישור מוכן למקום שצריך למלא») — /api/where
names, for every field of the brand contract, the slot that fills it first, whether it is set, and the ready
deep link into the screen (`#/s/<section>?slot=<key>`), which is the link the app's own drawer routes on.

    python3 apps/digital-assets/tests/test_where.py       (in the app's image: it needs fastapi + requests)
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
os.environ["APP_STATE_DIR"] = tempfile.mkdtemp(prefix="da-where-")
os.environ["DIGITAL_ASSETS_PUBLIC_URL"] = "http://digital-assets.localhost"
sys.path.insert(0, str(HERE))
from fastapi.testclient import TestClient  # noqa: E402

import app as appmod  # noqa: E402
import brand_fields  # noqa: E402
import propagate  # noqa: E402
import store  # noqa: E402

FAIL: list = []


def check(ok, msg):
    if not ok:
        FAIL.append(msg)


propagate.ensure_identity()
c = TestClient(appmod.app)
r = c.get("/api/where")
check(r.status_code == 200, f"status {r.status_code}")
body = r.json() or {}
rows = {f["field"]: f for f in body.get("fields") or []}

# 1. every field of the contract is named once, with the slot that fills it first
check(set(rows) == set(brand_fields.FIELDS), f"fields {set(rows) ^ set(brand_fields.FIELDS)}")
for f in brand_fields.CORE:
    row = rows.get(f["field"]) or {}
    check(row.get("slot") == f["slots"][0], f"{f['field']}: slot {row.get('slot')}")
    check(row.get("label") == f["label"], f"{f['field']}: label {row.get('label')}")

# 2. the link is the screen's own deep link, absolute, and carries the slot
for field in ("bank_name", "bank_branch", "bank_account", "phone"):
    row = rows.get(field) or {}
    want = f"http://digital-assets.localhost/#/s/identity?slot={row.get('slot')}"
    check(row.get("link") == want, f"{field}: link {row.get('link')} != {want}")

# 3. the bank is a field the office OWNS: filling it makes it set, and no longer missing
for key, text in (("identity.bank.name", "בנק הפועלים"), ("identity.bank.branch", "690"),
                  ("identity.bank.account", "52532")):
    a = store.add_asset(key, "text", text=text)
    store.set_active(key, a["id"])
r = c.get("/api/where").json()
rows = {f["field"]: f for f in r["fields"]}
check(rows["bank_account"]["set"] is True, "a filled bank account is set")
check("bank_account" not in r["missing"], "a filled bank account is not missing")
check(rows["logo_mono"]["set"] is False, "an empty field is not set")

# 4. no public base → a relative link still routes (the app is served from any host)
os.environ.pop("DIGITAL_ASSETS_PUBLIC_URL", None)
import importlib  # noqa: E402
importlib.reload(appmod)
r = appmod.api_where()
check(all(f["link"].startswith("/#/s/") for f in r["fields"]), f"relative links: {r['fields'][0]['link']}")

if FAIL:
    print("FAIL", *FAIL, sep="\n  ")
    sys.exit(1)
print("ok — test_where: every contract field, its slot, its set/missing state and its ready link")
