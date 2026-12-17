"""A `secret` slot and its PICKUP: the one link a person opens anywhere, pastes a key into and saves (DGO-2757, msg 2609).

    python3 platform-base/connections/test_pickup.py

The owner, 2026-11-30: «whenever you need a new token … it will be few clicks away from link with a ready secret, I just
paste and save and you can continue». What holds here:
  * an agent asks for a secret in one call — a row that exists (the catalog's deepseek-key) or a new one by label —
    and gets the slot, `waiting` or `filled`, and a pickup: a link, its path, when it expires. The row of the catalog
    stays as it is; a new secret is an EMPTY slot revealed only to the apps that declare `slot:secret`;
  * the link is the hub's console through this office's console tile when the office's own console is `.localhost`;
  * the pickup page says what is asked and carries no value; a save writes the row (the row's own value, `edit` in the
    log), says `slot.filled` with ids only, and spends the link; a malformed, unknown, spent or expired link is the
    same «gone»; asking again retires the earlier link; only the token's hash is kept;
  * a row that is not one pasted value (a login with two fields, a derived row) has no pickup, and `for` narrows a new
    secret to one of its readers and never widens it.

Hermetic: its own vault in a temporary directory, no network; the flow publisher is a recorder.
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="conn-pickup-")
os.environ["CONNECTIONS_ROOT_KEY"] = "test-root-key-for-the-pickup-test"
os.environ.pop("CONNECTIONS_ROOT_KEY_OLD", None)
os.environ["DOCKER_HOST"] = "tcp://127.0.0.1:1"
os.environ["DOCKER_SOCK"] = "/nonexistent/test-pickup-no-docker.sock"
os.environ.pop("DEEPSEEK_API_KEY", None)
import app  # noqa: E402
assert app.identity.DOCKER_SOCK.startswith("/nonexistent"), app.identity.DOCKER_SOCK

app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="conn-pickup-vault-"), "vault.enc")

KEY = "Zq9-pickup-THEREALVALUE-of-this-test"        # not shaped like any provider's key (G92 reads tracked files)
EVENTS = []


class _Recorder:
    @staticmethod
    def emit(app_id, type_, title, facts):
        EVENTS.append({"app": app_id, "type": type_, "title": title, "facts": facts})


app._flowpub = _Recorder
MANIFEST = {"slot:web_login": [{"service": "browser42-task-runner", "required": False}],
            "slot:secret": [{"service": "browser42-task-runner", "required": False}]}
app.manifest = lambda: MANIFEST


def client():
    app.app.config["TESTING"] = True
    return app.app.test_client()


def fresh():
    if os.path.exists(app.VAULT_PATH):
        os.remove(app.VAULT_PATH)
    EVENTS.clear()


def ask(**body):
    body.setdefault("protocol", "secret")
    return client().post("/api/slots", json=body)


def token(answer):
    return answer["pickup"]["path"].rsplit("/", 1)[1]


def nothing_of(value, *blobs):
    for blob in blobs:
        text = blob if isinstance(blob, str) else json.dumps(blob, ensure_ascii=False)
        assert value not in text, "the value is in an answer"
        assert value[:3] + "…" not in text, "a mask of the value is in an answer"


def test_a_secret_for_a_catalog_row_mints_a_pickup_and_leaves_the_row_as_it_is():
    fresh()
    before = app.catalog()["deepseek-key"]
    r = ask(id="deepseek-key")
    assert r.status_code == 200, r.get_json()
    s = r.get_json()
    assert s["id"] == "deepseek-key" and s["created"] is False and s["state"] == "waiting", s
    assert s["pickup"]["path"].startswith("/pickup/") and len(token(s)) >= 40, s["pickup"]
    assert abs(s["pickup"]["expires_at"] - (time.time() + 24 * 3600)) < 60, s["pickup"]
    assert app.catalog()["deepseek-key"] == before, "asking for a pickup changed the catalog row"
    assert "deepseek-key" not in (app.vault_read().get("__custom__") or {}), "a catalog row was copied into a custom one"
    # only the token's hash is kept, and the flow says that a link was made — never the link
    kept = app.vault_read()["__pickups__"]
    assert token(s) not in json.dumps(kept) and list(kept) == [app._pickup_hash(token(s))], kept
    assert [e["type"] for e in EVENTS] == ["slot.pickup"], EVENTS
    assert EVENTS[0]["facts"] == {"id": "deepseek-key", "protocol": "secret"}, EVENTS[0]
    assert token(s) not in json.dumps(EVENTS) + json.dumps(app.vault_read().get("__audit__"))


def test_the_page_says_what_is_asked_and_a_save_writes_the_row_once_and_says_filled():
    fresh()
    s = ask(id="deepseek-key").get_json()
    page = client().get(s["pickup"]["path"])
    assert page.status_code == 200 and "text/html" in page.content_type, page.status_code
    body = page.get_data(as_text=True)
    assert "DeepSeek API key" in body and 'dir="rtl"' in body and "@bina-theme-tokens:start" in body
    assert page.headers["Cache-Control"] == "no-store" and page.headers["Referrer-Policy"] == "no-referrer"
    EVENTS.clear()
    r = client().post(s["pickup"]["path"], json={"value": "  " + KEY + "\n"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {"ok": True, "id": "deepseek-key", "state": "filled", "label": "DeepSeek API key"}, r.get_json()
    assert app.vault_read()["deepseek-key"] == KEY, "the pasted value is not the row's (trimmed) value"
    assert app.resolve("deepseek-key", app.catalog()["deepseek-key"], app.vault_read()) == ("db", KEY)
    assert [e["type"] for e in EVENTS] == ["connection.changed", "slot.filled"], EVENTS
    assert EVENTS[1]["facts"] == {"id": "deepseek-key", "protocol": "secret", "pickup": True}, EVENTS[1]
    nothing_of(KEY, EVENTS, app.vault_read().get("__audit__"), client().get("/api/slots?id=deepseek-key").get_json())
    # good once: the link is spent, and the page says so without saying why
    again = client().post(s["pickup"]["path"], json={"value": "another"})
    assert again.status_code == 410 and app.vault_read()["deepseek-key"] == KEY, again.get_json()
    assert client().get(s["pickup"]["path"]).status_code == 410
    assert client().get("/api/slots?id=deepseek-key").get_json()["slots"][0]["pickup"] is None


def test_an_empty_or_oversized_value_is_refused_and_the_link_stays_live():
    fresh()
    s = ask(id="deepseek-key").get_json()
    for bad in ({"value": "   "}, {"value": ""}, {}, {"value": 7}, {"value": "x" * 8193}):
        r = client().post(s["pickup"]["path"], json=bad)
        assert r.status_code == 400, (bad, r.get_json())
    assert "deepseek-key" not in app.vault_read()
    assert client().post(s["pickup"]["path"], json={"value": KEY}).status_code == 200


def test_a_malformed_unknown_or_expired_link_is_the_same_gone():
    fresh()
    s = ask(id="deepseek-key").get_json()
    for tok in ("short", "x" * 43, "a/b", token(s) + "x" * 30):
        r = client().get("/pickup/" + tok, headers={"Accept": "application/json"})
        assert r.status_code in (404, 410), (tok, r.status_code)
    store = app.vault_read()
    store["__pickups__"][app._pickup_hash(token(s))]["exp"] = int(time.time()) - 1
    app.vault_write(store)
    r = client().get(s["pickup"]["path"], headers={"Accept": "application/json"})
    assert r.status_code == 410 and r.get_json() == {"ok": False, "state": "gone"}, r.get_json()
    assert client().post(s["pickup"]["path"], json={"value": KEY}).status_code == 410
    assert "deepseek-key" not in app.vault_read()


def test_asking_again_gives_a_new_link_and_retires_the_old_one():
    fresh()
    first = ask(id="deepseek-key").get_json()
    second = ask(id="deepseek-key", ttl=600).get_json()
    assert token(first) != token(second)
    assert abs(second["pickup"]["expires_at"] - (time.time() + 600)) < 60
    assert client().get(first["pickup"]["path"]).status_code == 410
    assert client().get(second["pickup"]["path"]).status_code == 200
    assert len(app.vault_read()["__pickups__"]) == 1


def test_a_new_secret_by_label_is_an_empty_slot_its_readers_alone_read():
    fresh()
    r = ask(label="Claude connection code")
    assert r.status_code == 201, r.get_json()
    s = r.get_json()
    assert s["id"] == "secret-claude-connection-code" and s["created"] is True, s
    assert s["state"] == "waiting" and s["kind"] == "slot" and s["protocol"] == "secret", s
    assert s["used_by"] == ["browser42-task-runner"], s["used_by"]
    assert [f["key"] for f in s["fields"]] == ["CLAUDE_CONNECTION_CODE_SECRET"], s["fields"]
    assert [e["type"] for e in EVENTS] == ["slot.declared", "slot.pickup"], EVENTS
    # the same label is the same slot; a save fills it
    again = ask(label="Claude connection code").get_json()
    assert again["id"] == s["id"] and again["created"] is False
    assert client().post(again["pickup"]["path"], json={"value": KEY}).get_json()["state"] == "filled"
    view = client().get("/api/slots?id=" + s["id"]).get_json()["slots"][0]
    assert view["filled"] is True and view["state"] == "filled", view
    nothing_of(KEY, view)
    # an unidentified caller on the office network is not a reader
    reveal = client().post(f"/api/reveal/{s['id']}", environ_base={"REMOTE_ADDR": "172.18.0.99"})
    assert reveal.status_code in (403, 404), reveal.status_code
    nothing_of(KEY, reveal.get_data(as_text=True))
    # emptied like any slot: its value goes, its rules stay
    e = client().delete(f"/api/set/{s['id']}").get_json()
    assert e["emptied"] is True and s["id"] not in app.vault_read(), e
    assert client().get("/api/slots?id=" + s["id"]).get_json()["slots"][0]["state"] == "waiting"


def test_for_narrows_a_new_secret_to_one_reader_and_never_widens():
    fresh()
    r = ask(label="InterNIC code", **{"for": "indox"})
    assert r.status_code == 400 and r.get_json()["readers"] == ["browser42-task-runner"], r.get_json()
    assert not (app.vault_read().get("__custom__") or {})
    r = ask(label="InterNIC code", **{"for": "browser42-task-runner"})
    assert r.status_code == 201 and r.get_json()["used_by"] == ["browser42-task-runner"], r.get_json()


def test_a_new_secret_no_installed_app_reads_is_not_declared():
    fresh()
    real = app.manifest
    app.manifest = lambda: {k: v for k, v in MANIFEST.items() if k != "slot:secret"}
    try:
        r = ask(label="nobody reads this")
        assert r.status_code == 409 and "slot:secret" in r.get_json()["error"], r.get_json()
        assert not (app.vault_read().get("__custom__") or {})
    finally:
        app.manifest = real


def test_a_row_that_is_not_one_pasted_value_has_no_pickup():
    fresh()
    login = client().post("/api/slots", json={"protocol": "web_login", "origin": "https://portal.example.co.il"}).get_json()
    for cid in (login["id"], "supabase-service-key"):
        r = ask(id=cid)
        assert r.status_code == 409, (cid, r.get_json())
    assert ask(id="no-such-row").status_code == 404
    assert not app.vault_read().get("__pickups__")


def test_the_link_is_the_hubs_console_tile_for_an_office_whose_console_is_local():
    env = {"CONSOLE_BASE_URL": "console.localhost", "CONSOLE_PUBLIC_URL": "https://console.hub.example",
           "DGO_OFFICE_ID": "hp-laptop"}
    saved = {k: os.environ.get(k) for k in env}
    try:
        os.environ.update(env)
        # the tile is the app that owns the paste page: «console-home» is no tile, its /go/ link answered 404
        # (a677e8c44, DGO-2753 — that commit changed the code and left this expectation behind)
        assert app._pickup_links("T" * 43) == {
            "path": "/pickup/" + "T" * 43, "link": "https://console.hub.example/go/connections.hp-laptop/pickup/" + "T" * 43}
        os.environ["CONSOLE_BASE_URL"] = "console.office.example"          # an office with a public console of its own
        assert app._pickup_links("T" * 43)["link"] == "https://console.office.example/pickup/" + "T" * 43
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_a_label_can_never_close_the_pages_script():
    fresh()
    s = ask(label="</script><script>alert(1)</script>").get_json()
    body = client().get(s["pickup"]["path"]).get_data(as_text=True)
    assert "<script>alert(1)" not in body and "\\u003c/script\\u003e" in body


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("  ok  ", t.__name__)
    print(f"connections pickup: {len(tests)}/{len(tests)} ok")
