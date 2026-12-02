"""test_row_copy — a catalog row's value another office gave this one, kept as that row's value (C21, DGO-1330).

    python3 platform-base/connections/test_row_copy.py

A linked office's dgo-extend keeps a row its holder names for it (`DGO_SERVE_SECRETS=<office>=row:<id>`) through the
row's own route, `POST /api/set/<id>` with `copy_of`, as it keeps an instance copy. What holds:
  * the copy is the row's value (it wins over the .env seed, as any saved value does), and says whose it is: in
    `/api/copies` (id, office, env, rotate_warn — never a value) and in `/api/reveal` (`copy_of`, which a holder reads
    so it never passes a copy on);
  * a value this office set itself — saved by a person, minted — or another office's copy is never replaced (409),
    and a person who saves the row after a copy makes the value this office's own;
  * a copy is removed only with the office it came from (`DELETE /api/set/<id>` with `copy_of`), and the row falls
    back to its .env seed;
  * only a direct in-network call writes or removes a copy (a relayed one is refused), and only a catalog row with an
    env of its own that may be revealed: never a companion field, a custom row, a totp seed, a `reveal_to` row or the
    link plane's own token.

Hermetic: its own vault in a temporary directory, no network, no real office; the flow publisher is a recorder.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="conn-rowcopy-")
os.environ["CONNECTIONS_ROOT_KEY"] = "test-root-key-for-the-row-copy-test"
os.environ.pop("CONNECTIONS_ROOT_KEY_OLD", None)
# never the real engine: a caller lookup this test does not fake must fail here, not ask a live docker
os.environ["DOCKER_HOST"] = "tcp://127.0.0.1:1"
os.environ["DOCKER_SOCK"] = "/nonexistent/test-row-copy-no-docker.sock"
import app  # noqa: E402

# THE VAULT IS REDIRECTED BEFORE A SINGLE BYTE IS READ — `VAULT_PATH` is the office's own vault inside its container.
app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="conn-rowcopy-vault-"), "vault.enc")

GIVEN = "Zq9-given-THEVPS1VALUE-of-this-test"        # not shaped like any provider's key (G92 reads tracked files)
SEED = "Zq9-seed-THEHPVALUE-of-this-test"
OWN = "Zq9-own-SAVEDBYAPERSON-of-this-test"
WARN = "החלפת מפתח ההצפנה תנתק את כל אישורי ה-OAuth"
CAT = {
    "n8n-encryption-key": {"id": "n8n-encryption-key", "group": "n8n", "kind": "text-secret",
                           "env": "N8N_ENCRYPTION_KEY", "automint": {"type": "hex", "bytes": 32},
                           "rotate_warn": WARN, "probe": {"type": "present"}},
    "office-totp": {"id": "office-totp", "group": "x", "kind": "totp", "env": "OFFICE_TOTP"},
    "google-password": {"id": "google-password", "group": "x", "kind": "text-secret", "env": "GOOGLE_PW",
                        "reveal_to": ["browser42"]},
    "dgo-link": {"id": "dgo-link", "group": "x", "kind": "secret", "env": "DGO_LINK_TOKEN"},
}
EVENTS = []


class _Recorder:
    @staticmethod
    def emit(app_id, type_, title, facts):
        EVENTS.append(facts)


app._flowpub = _Recorder
app.catalog = lambda: CAT
app.manifest = lambda: {}
ROW = "n8n-encryption-key"


def client():
    app.app.config["TESTING"] = True
    return app.app.test_client()


def fresh(seed=SEED):
    if os.path.exists(app.VAULT_PATH):
        os.remove(app.VAULT_PATH)
    EVENTS.clear()
    if seed is None:
        os.environ.pop("N8N_ENCRYPTION_KEY", None)
    else:
        os.environ["N8N_ENCRYPTION_KEY"] = seed


def copy(value=GIVEN, office="vps1", row=ROW, **headers):
    return client().post(f"/api/set/{row}", json={"value": value, "copy_of": office}, headers=headers)


def reveal(row=ROW):
    return client().post(f"/api/reveal/{row}", json={}).get_json()


def copies():
    r = client().get("/api/copies")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["copies"]


def test_a_copy_is_the_rows_value_and_says_whose_it_is():
    fresh()
    assert "copy_of" not in reveal() and reveal()["source"] == "env", "a seed is this office's own"
    r = copy()
    assert r.status_code == 200 and r.get_json()["changed"] is True, r.get_json()
    assert GIVEN not in r.get_data(as_text=True), "the write answered with the value"
    got = reveal()
    assert (got["value"], got["source"], got["copy_of"]) == (GIVEN, "db", "vps1"), got
    listed = copies()
    assert [{k: c[k] for k in ("id", "office", "env", "rotate_warn")} for c in listed] == [
        {"id": ROW, "office": "vps1", "env": "N8N_ENCRYPTION_KEY", "rotate_warn": WARN}], listed
    assert GIVEN not in json.dumps(listed) and GIVEN[:3] + "…" not in json.dumps(listed)
    assert GIVEN not in json.dumps(EVENTS, ensure_ascii=False), "a flow event carried the value"
    # the same value again changes nothing; a new value from the same office replaces it
    assert copy().get_json()["changed"] is False
    assert copy(GIVEN + "-2").get_json()["changed"] is True and reveal()["value"] == GIVEN + "-2"


def test_a_value_this_office_set_itself_or_another_offices_copy_is_never_replaced():
    fresh()
    assert client().post(f"/api/set/{ROW}", json={"value": OWN}).status_code == 200      # a person saved it
    r = copy()
    assert r.status_code == 409 and r.get_json()["code"] == "not_a_copy", r.get_json()
    assert reveal()["value"] == OWN and "copy_of" not in reveal() and copies() == []
    # a minted value is this office's own too
    fresh(seed=None)
    app.mint_pass(app.catalog(), app.vault_read())                     # what every /api/connections runs first
    minted = reveal()["value"]
    assert minted and copy().status_code == 409 and reveal()["value"] == minted
    # another office's copy is that office's
    fresh()
    copy(office="macbook")
    assert copy(office="vps1").status_code == 409 and reveal()["copy_of"] == "macbook"


def test_a_person_who_saves_the_row_after_a_copy_makes_it_this_offices_own():
    fresh()
    copy()
    assert client().post(f"/api/set/{ROW}", json={"value": OWN}).status_code == 200
    assert copies() == [] and "copy_of" not in reveal()
    assert copy().status_code == 409 and reveal()["value"] == OWN


def test_a_copy_is_removed_only_with_the_office_it_came_from_and_the_seed_returns():
    fresh()
    copy()
    r = client().delete(f"/api/set/{ROW}", json={"copy_of": "macbook"})
    assert r.status_code == 200 and r.get_json()["dropped"] is False and reveal()["value"] == GIVEN, r.get_json()
    r = client().delete(f"/api/set/{ROW}", json={"copy_of": "vps1"})
    assert r.status_code == 200 and r.get_json()["dropped"] is True, r.get_json()
    got = reveal()
    assert (got["value"], got["source"]) == (SEED, "env") and copies() == [], got
    # a value this office saved is never removed by a copy's removal
    client().post(f"/api/set/{ROW}", json={"value": OWN})
    assert client().delete(f"/api/set/{ROW}", json={"copy_of": "vps1"}).get_json()["dropped"] is False
    assert reveal()["value"] == OWN


def test_a_relayed_request_writes_or_removes_no_copy():
    fresh()
    for h in ({"X-DGO-Office": "vps1"}, {"X-Forwarded-For": "93.184.216.3"}, {"X-authentik-username": "akadmin"}):
        r = copy(**h)
        assert r.status_code == 403, (h, r.get_json())
    assert reveal()["source"] == "env" and copies() == []
    copy()
    r = client().delete(f"/api/set/{ROW}", json={"copy_of": "vps1"}, headers={"X-DGO-Office": "vps1"})
    assert r.status_code == 403 and reveal()["value"] == GIVEN, r.get_json()


def test_only_a_revealable_catalog_rows_primary_value_is_kept_as_a_copy():
    fresh()
    for row in ("office-totp", "google-password", "dgo-link", "not-in-the-catalog"):
        r = copy(row=row)
        assert r.status_code == 404, (row, r.get_json())
    r = client().post(f"/api/set/{ROW}", json={"value": GIVEN, "copy_of": "vps1", "field": "N8N_OTHER"})
    assert r.status_code == 400, r.get_json()
    for office in ("VPS1", "vps1/../x", "a b"):
        assert copy(office=office).status_code == 400, office
    store = app.vault_read()
    assert not store.get("__copies__") and ROW not in store and "N8N_OTHER" not in json.dumps(store)


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok", name)
            except Exception as e:                            # noqa: BLE001 — report every test
                bad += 1
                print("FAIL", name, type(e).__name__, e)
    print(json.dumps({"passed": not bad}))
    raise SystemExit(1 if bad else 0)
