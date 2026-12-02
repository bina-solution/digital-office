"""The login card — what the owner asked for in «חיבורים ומפתחות», and what it must never reveal.

    python3 platform-base/connections/test_login_rows.py        (inside the app's container)

The owner (2026-11-09): «צריך שיהיה לי … הקישור, באיזה דף זה מופעל (accounts.google.com) … השם משתמש …
הסיסמה … ואז כל פעם שאני נכנס בדפדפן … זה פשוט אמור להציע לי את זה». The form he had asked for a
name, a title, a category and a value, and none of the three things he named — so this file pins the
card as a first-class row:

  * ONE CALL makes a login: address, user name, password, and «להציע בדפדפן» (DGO-1640);
  * the ADDRESS and the USER NAME are clear (the screen and the browser bridge must read them without
    a reveal — neither is a secret), the PASSWORD is the only secret, masked on every read;
  * the same address twice updates the row instead of creating a second one, because two rows for one
    site is how a sync starts fighting itself;
  * the checkbox is METADATA (`prefs`), not a secret and not a fake companion field, and every change
    is in the audit trail;
  * a bad address is refused in one Hebrew sentence, before anything is stored.

Hermetic: its own vault directory in a temp dir, no network, no real office.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="conn-login-rows-")
os.environ["CONNECTIONS_ROOT_KEY"] = "test-root-key-not-the-public-one"
os.environ.pop("CONNECTIONS_ROOT_KEY_OLD", None)
import app  # noqa: E402

# THE VAULT IS REDIRECTED BEFORE A SINGLE BYTE IS READ. `VAULT_PATH` is `<app.py's dir>/data/vault.enc`
# — the OFFICE's vault when the app runs in its container — and a test that wrote there would seed a
# real office with `browser-login-*` rows. Same redirection as test_vault_keys.py, same reason.
app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="conn-login-vault-"), "vault.enc")

ADDRESS = "https://internic.co.il/login"


def client():
    app.app.config["TESTING"] = True
    return app.app.test_client()


def add(**body):
    body.setdefault("address", ADDRESS)
    body.setdefault("username", "owner@example.com")
    body.setdefault("password", "s3cret-value")
    return client().post("/api/logins", json=body)


def test_one_call_makes_a_login_card():
    r = add()
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["ok"] and body["id"] == "browser-login-internic-co-il", body
    assert "s3cret-value" not in json.dumps(body), "the answer echoed the password"

    detail = client().get(f"/api/cred/{body['id']}").get_json()
    assert detail["app"]["url"] == ADDRESS
    assert detail["app"]["user"] == "owner@example.com"
    assert detail["prefs"]["autofill"] is True                  # the owner asked for a suggestion


def test_the_password_is_secret_and_the_address_and_user_are_not():
    cid = add().get_json()["id"]
    detail = client().get(f"/api/cred/{cid}").get_json()
    by_key = {f["key"]: f for f in detail["fields"]}

    password = [f for f in detail["fields"] if f.get("secret")]
    assert len(password) == 1, f"exactly one secret field, got {[f['key'] for f in password]}"
    assert password[0]["clear"] in (None, ""), "a secret field carried a clear value"
    assert by_key["BROWSER_LOGIN_INTERNIC_CO_IL_URL"]["clear"] == ADDRESS
    assert by_key["BROWSER_LOGIN_INTERNIC_CO_IL_USER"]["clear"] == "owner@example.com"


def test_the_checkbox_is_metadata_with_its_own_route_and_an_audit_line():
    cid = add().get_json()["id"]

    r = client().put(f"/api/cred/{cid}/prefs", json={"autofill": False})
    assert r.status_code == 200, r.get_json()
    assert client().get(f"/api/cred/{cid}").get_json()["prefs"]["autofill"] is False

    audit = client().get("/api/audit").get_json()["audit"]
    assert any(e.get("event") == "prefs" and e.get("id") == cid for e in audit), audit[:5]


def test_a_junk_prefs_value_is_refused_rather_than_coerced():
    cid = add().get_json()["id"]
    r = client().put(f"/api/cred/{cid}/prefs", json={"autofill": "sometimes"})
    assert r.status_code == 400
    assert client().get(f"/api/cred/{cid}").get_json()["prefs"]["autofill"] is True   # unchanged


def test_the_same_address_twice_updates_the_same_row():
    first = add().get_json()["id"]
    second = add(password="a-new-password").get_json()["id"]
    assert first == second, "two rows for one site is how a sync starts fighting itself"
    store = app.vault_read()
    assert store[first] == "a-new-password"
    # the primary key only: a companion field is stored as `<cid>:<ENV>` and is not a second row
    assert len([k for k in store if k.startswith("browser-login-") and ":" not in k]) == 1


def test_a_bad_address_is_refused_in_one_sentence_and_stores_nothing():
    for bad in ("internic.co.il", "ftp://internic.co.il", "", "   "):
        r = add(address=bad)
        assert r.status_code == 400, (bad, r.get_json())
        assert "כתובת" in r.get_json()["error"], r.get_json()
    assert not [k for k in app.vault_read() if k.startswith("browser-login-") and ":" not in k]


def test_a_login_with_no_password_is_refused():
    r = add(password="")
    assert r.status_code == 400
    assert "סיסמה" in r.get_json()["error"]


def test_the_vault_report_says_what_protects_the_file_and_never_prints_a_key():
    report = app.vault_report()
    assert report["fernet"] is True
    assert report["key_is_public"] is False
    assert report["mode"] & 0o077 == 0, f"the vault is not private (mode {oct(report['mode'])})"
    blob = json.dumps(report)
    assert "test-root-key-not-the-public-one" not in blob
    assert "s3cret-value" not in blob


def test_the_report_names_a_public_key_as_a_finding():
    """The office that never set CONNECTIONS_ROOT_KEY runs on a key printed in the source. That is the
    one state this report exists to make visible — in words, not as a boolean nobody reads."""
    os.environ.pop("CONNECTIONS_ROOT_KEY", None)
    try:
        report = app.vault_report()
        assert report["key_is_public"] is True
        assert "public" in json.dumps(report).lower()
    finally:
        os.environ["CONNECTIONS_ROOT_KEY"] = "test-root-key-not-the-public-one"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("  ok  ", t.__name__)
    print(f"connections login rows: {len(tests)}/{len(tests)} ok")
