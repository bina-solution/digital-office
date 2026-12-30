"""A slot in «סודות», declared EMPTY by an agent and filled by a person (v04b-302, DGO-2413) — and the login card whose
route the screen's «סיסמה חדשה» calls (v04b-301, DGO-2412).

    python3 platform-base/connections/test_slots.py

The owner's standing rule (DGO-2367): an outside service is always a slot in «סודות» with a ready link, and the agent
never holds its value. What holds here:
  * an agent declares a slot with no value and gets an id, `waiting` and a link; the same address twice is the same
    slot; a declaration that carries a value is refused and stores nothing; an unknown protocol or a bad address is
    refused before anything is stored;
  * a slot is found by address (with or without www., any path), by a word of its service, by id; no answer carries
    a value or a mask of one, and no flow event does;
  * the three rules from birth: its value is revealed only to the protocol's reader (an unidentified caller on the
    office network gets 403), the browser's own store never holds it (autofill false, and cannot be turned on), and
    its address is fixed (the screen's per-field save refuses it, a card for the slot's site keeps it);
  * a person fills it the way the screen does — every field saved BY NAME — and the value lands where the readers
    look (<cid> for the primary), `slot.filled` is said once, with id and protocol only;
  * the card: one call makes a row whose id is the browser bridge's own for that site, and an id from the body never
    names a catalog row.

Hermetic: its own vault in a temporary directory, no network, no real office; the flow publisher is a recorder.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="conn-slots-")
os.environ["CONNECTIONS_ROOT_KEY"] = "test-root-key-for-the-slots-test"
os.environ.pop("CONNECTIONS_ROOT_KEY_OLD", None)
# never the real engine: a caller lookup this test does not fake must fail here, not ask a live docker
os.environ["DOCKER_HOST"] = "tcp://127.0.0.1:1"
os.environ["DOCKER_SOCK"] = "/nonexistent/test-slots-no-docker.sock"
import app  # noqa: E402
assert app.identity.DOCKER_SOCK.startswith("/nonexistent"), app.identity.DOCKER_SOCK

# THE VAULT IS REDIRECTED BEFORE A SINGLE BYTE IS READ — `VAULT_PATH` is the office's own vault inside its container.
app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="conn-slots-vault-"), "vault.enc")

PW = "Zq9-slot-THEREALPASSWORD-of-this-test"       # not shaped like any provider's key (G92 reads tracked files)
USER = "person136.x@example.com"
ORIGIN = "https://www.priority-portal.co.il"
EVENTS = []


class _Recorder:
    @staticmethod
    def emit(app_id, type_, title, facts):
        EVENTS.append({"app": app_id, "type": type_, "title": title, "facts": facts})


app._flowpub = _Recorder
# The compiled manifest, as the office browser's app.json makes it: its task runner reads `web_login` slots
# (`{"id": "slot:web_login", "service": ["browser42-task-runner"]}` in its connections[]). Layer 1 names no app.
MANIFEST = {"slot:web_login": [{"service": "browser42-task-runner", "required": False}]}
app.manifest = lambda: MANIFEST


def client():
    app.app.config["TESTING"] = True
    return app.app.test_client()


def fresh():
    """Each case starts from an empty vault and no events."""
    if os.path.exists(app.VAULT_PATH):
        os.remove(app.VAULT_PATH)
    EVENTS.clear()


def declare(**body):
    body.setdefault("protocol", "web_login")
    body.setdefault("origin", ORIGIN + "/login?next=/me")
    return client().post("/api/slots", json=body)


def no_secret_in(blob):
    text = blob if isinstance(blob, str) else json.dumps(blob, ensure_ascii=False)
    assert PW not in text, "the value is in an answer"
    assert PW[:3] + "…" not in text, "a mask of the value is in an answer"


def test_an_agent_declares_an_empty_slot_and_gets_an_id_waiting_and_a_link():
    fresh()
    r = declare(label="פריוריטי")
    assert r.status_code == 201, r.get_json()
    s = r.get_json()
    assert s["id"] == "browser-login-www-priority-portal-co-il", s["id"]       # the bridge's own id for the site
    assert s["state"] == "waiting" and s["filled"] is False and s["created"] is True, s
    assert s["link"] == "/go/connections/slot/" + s["id"], s["link"]
    assert s["used_by"] == ["browser42-task-runner"], s["used_by"]
    assert s["label"] == "פריוריטי" and s["protocol"] == "web_login" and s["kind"] == "slot", s
    assert {f["key"]: f["required"] for f in s["fields"]} == {
        "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_PASSWORD": True,
        "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_USER": True,
        "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_URL": False}, s["fields"]
    # the query of the address (a person's details may ride in one) is not kept
    assert "next=" not in json.dumps(s) and "next=" not in json.dumps(app.vault_read(), ensure_ascii=False)
    assert [e["type"] for e in EVENTS] == ["slot.declared"], EVENTS
    assert EVENTS[0]["facts"] == {"id": s["id"], "protocol": "web_login", "upgraded": False}, EVENTS[0]


def test_the_same_address_twice_is_the_same_slot_and_asking_again_changes_nothing():
    fresh()
    first = declare(label="פריוריטי").get_json()
    r = declare(origin=ORIGIN + "/another/page", label="label an agent tried later")
    assert r.status_code == 200, r.get_json()
    again = r.get_json()
    assert again["id"] == first["id"] and again["created"] is False, again
    assert again["label"] == "פריוריטי", "asking again renamed the slot"
    assert len([k for k in app.vault_read()["__custom__"]]) == 1


def test_a_declaration_that_carries_a_value_is_refused_and_stores_nothing():
    fresh()
    for key in ("password", "value", "username", "secret", "token", "env"):
        r = declare(**{key: PW})
        assert r.status_code == 400, (key, r.get_json())
        assert key in r.get_json()["refused_fields"], r.get_json()
        no_secret_in(r.get_json())
    assert not app.vault_read().get("__custom__"), "a refused declaration stored a row"
    assert not EVENTS


def test_an_unknown_protocol_or_a_bad_address_is_refused_before_anything_is_stored():
    fresh()
    r = declare(protocol="carrier_pigeon")
    assert r.status_code == 400 and "web_login" in r.get_json()["protocols"], r.get_json()
    for bad in ("priority.co.il", "ftp://priority.co.il", "", "https://user:pw@priority.co.il/"):
        r = declare(origin=bad)
        assert r.status_code == 400, (bad, r.get_json())
        assert "כתובת" in r.get_json()["error"], r.get_json()
    r = declare(login_url="https://evil.example.org/login")
    assert r.status_code == 400, "a sign-in page on another site was accepted"
    assert not app.vault_read().get("__custom__")


def test_a_slot_is_found_by_address_by_service_and_by_id_and_nothing_else_is_listed():
    fresh()
    sid = declare(label="פריוריטי").get_json()["id"]
    for q in ("origin=https://priority-portal.co.il/x", "origin=www.priority-portal.co.il", "service=priority",
              "service=פריוריטי", "id=" + sid):
        found = client().get("/api/slots?" + q).get_json()
        assert [s["id"] for s in found["slots"]] == [sid], (q, found)
    assert client().get("/api/slots?origin=https://other.co.il").get_json()["slots"] == []
    listed = client().get("/api/slots").get_json()
    assert [s["id"] for s in listed["slots"]] == [sid], "a plain listing is the declared slots, not the catalog"
    assert listed["protocols"] == ["secret", "web_login"]          # `secret`: DGO-2757 (test_pickup.py)
    assert client().get("/api/slots?origin=ftp://x").status_code == 400


def test_its_value_is_revealed_only_to_the_protocols_reader():
    fresh()
    sid = declare().get_json()["id"]
    client().post(f"/api/set/{sid}", json={"field": f"{app._login_env_prefix(sid)}_PASSWORD", "value": PW})
    real = app.broker.caller
    app.broker.caller = lambda: {"ok": False, "method": "none", "reason": "an agent's shell on the office network"}
    try:
        r = client().post(f"/api/reveal/{sid}", json={})
        assert r.status_code == 403, r.get_json()
        no_secret_in(r.get_json())
        r = client().post(f"/api/reveal/{sid}", json={"field": f"{app._login_env_prefix(sid)}_USER"})
        assert r.status_code == 403, "a slot's other fields were revealed to an unnamed caller"
    finally:
        app.broker.caller = real
    for path in (f"/api/cred/{sid}", "/api/connections", f"/api/slots?id={sid}", f"/api/is-set/{sid}"):
        no_secret_in(client().get(path).get_json())


def test_a_reveal_of_a_row_that_names_no_reader_is_served_and_written_down_as_a_warning():
    """v04b-307's first stage (rule 8): nothing new is refused; WHO reads is written in the grant log."""
    fresh()
    client().post("/api/add", json={"id": "plain-row", "value": PW})
    real = app.broker.caller
    app.broker.caller = lambda: {"ok": False, "method": "none", "ip": "172.18.0.9", "reason": "no docker here"}
    try:
        r = client().post("/api/reveal/plain-row", json={})
        assert r.status_code == 200 and r.get_json()["value"] == PW, "the warn stage refused (it only writes down)"
    finally:
        app.broker.caller = real
    last = app.broker.read_audit(limit=5)
    warn = [g for g in last if g.get("event") == "reveal" and g.get("connection") == "plain-row"]
    assert warn and warn[0]["decision"] == "warn" and warn[0]["ip"] == "172.18.0.9", last
    assert PW not in json.dumps(last), "the grant log carries a value"
    client().post("/api/reveal/plain-row", json={})                      # the operator, on loopback
    assert app.broker.read_audit(limit=1)[0]["decision"] == "allow"


def test_the_browsers_own_store_never_holds_it():
    fresh()
    sid = declare().get_json()["id"]
    assert client().get(f"/api/cred/{sid}").get_json()["prefs"] == {"autofill": False}
    r = client().put(f"/api/cred/{sid}/prefs", json={"autofill": True})
    assert r.status_code == 409, r.get_json()
    assert client().get(f"/api/cred/{sid}").get_json()["prefs"] == {"autofill": False}


def test_its_address_is_fixed():
    fresh()
    sid = declare().get_json()["id"]
    url_key = f"{app._login_env_prefix(sid)}_URL"
    r = client().post(f"/api/set/{sid}", json={"field": url_key, "value": "https://evil.example.org/"})
    assert r.status_code == 400, r.get_json()
    fields = {f["key"]: f for f in client().get(f"/api/cred/{sid}").get_json()["fields"]}
    assert fields[url_key]["clear"] == "https://www.priority-portal.co.il/login" and fields[url_key].get("fixed")


def test_a_person_fills_it_field_by_field_and_the_agent_hears_it_once():
    fresh()
    sid = declare().get_json()["id"]
    env = app._login_env_prefix(sid)
    EVENTS.clear()
    # the screen saves every field BY NAME (ui.html saveField) — the primary included
    client().post(f"/api/set/{sid}", json={"field": f"{env}_PASSWORD", "value": PW})
    assert client().get(f"/api/slots?id={sid}").get_json()["slots"][0]["state"] == "waiting"
    assert "slot.filled" not in [e["type"] for e in EVENTS], "filled before the user name was given"
    r = client().post(f"/api/set/{sid}", json={"field": f"{env}_USER", "value": USER})
    no_secret_in(r.get_json())
    s = client().get(f"/api/slots?id={sid}").get_json()["slots"][0]
    assert s["state"] == "filled" and s["filled"] is True, s
    assert app.vault_read()[sid] == PW, "the primary went somewhere no reader looks"
    assert client().get(f"/api/is-set/{sid}").get_json()["set"] is True
    client().post(f"/api/set/{sid}", json={"field": f"{env}_USER", "value": "person137@example.com"})
    filled = [e for e in EVENTS if e["type"] == "slot.filled"]
    assert len(filled) == 1 and filled[0]["facts"] == {"id": sid, "protocol": "web_login"}, EVENTS
    no_secret_in(EVENTS)


def test_a_card_for_the_slots_site_fills_the_slot_and_keeps_its_rules():
    fresh()
    sid = declare().get_json()["id"]
    EVENTS.clear()
    r = client().post("/api/logins", json={"address": ORIGIN + "/login", "username": USER, "password": PW,
                                            "autofill": True})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["id"] == sid and body["slot"] is True and body["prefs"] == {"autofill": False}, body
    no_secret_in(body)
    meta = app.vault_read()["__custom__"][sid]
    assert meta["reveal_to"] == ["browser42-task-runner"] and meta["fixed"], meta
    assert [e["type"] for e in EVENTS if e["type"].startswith("slot.")] == ["slot.filled"], EVENTS
    r = client().post("/api/logins", json={"id": sid, "address": "https://elsewhere.co.il/login", "password": PW})
    assert r.status_code == 400, "a card moved a slot to another address"          # a card's id is its address's
    assert app.vault_read()["__custom__"][sid]["origin"] == ORIGIN


def test_the_card_makes_one_row_per_site_with_the_bridges_id_and_never_names_another_row():
    fresh()
    r = client().post("/api/logins", json={"address": "http://shop.test:8080/login", "username": USER, "password": PW})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["id"] == "browser-login-http-shop-test-8080", r.get_json()   # logins.py custom_id's rule
    detail = client().get("/api/cred/browser-login-http-shop-test-8080").get_json()
    assert detail["prefs"] == {"autofill": True} and detail["app"]["url"] == "http://shop.test:8080/login", detail
    r = client().post("/api/logins", json={"id": "postgres-password", "address": "https://x.co.il/", "password": PW})
    assert r.status_code == 400, "a card's id named another row"
    assert "postgres-password" not in app.vault_read()


def test_no_other_route_takes_a_slots_rules_away():
    """The second reader: /api/add re-made a slot without its readers and address; a removed slot left its fields."""
    fresh()
    sid = declare().get_json()["id"]
    env = app._login_env_prefix(sid)
    r = client().post("/api/add", json={"id": sid, "value": "x", "env": f"{env}_PASSWORD",
                                        "envs_extra": [f"{env}_USER", f"{env}_URL"]})
    assert r.status_code == 409, r.get_json()
    meta = app.vault_read()["__custom__"][sid]
    assert meta["reveal_to"] == ["browser42-task-runner"] and meta["fixed"] and meta["slot"], meta
    client().post(f"/api/set/{sid}", json={"field": f"{env}_PASSWORD", "value": PW})
    client().post(f"/api/set/{sid}", json={"field": f"{env}_USER", "value": USER})
    # «הסר» EMPTIES a slot and keeps its rules — removed, its id was re-made by /api/add or a card with no rules, and
    # the person typed into it through the slot's link (the second reader's re-check)
    r = client().delete(f"/api/set/{sid}", json={})
    assert r.status_code == 200 and r.get_json()["emptied"] is True, r.get_json()
    store = app.vault_read()
    assert sid not in store and not [k for k in store if k.startswith(sid + ":")], "an emptied slot kept a value"
    meta = store["__custom__"][sid]
    assert meta["reveal_to"] == ["browser42-task-runner"] and meta["fixed"] and meta["slot"], meta
    assert client().get(f"/api/slots?id={sid}").get_json()["slots"][0]["state"] == "waiting"
    assert client().post("/api/add", json={"id": sid, "value": "x"}).status_code == 409
    r = client().post("/api/logins", json={"id": sid, "address": "https://evil.example.org/login", "password": PW})
    assert r.status_code == 400, "a card took a slot's id for another address"
    r = client().post("/api/logins", json={"address": ORIGIN + "/login", "username": USER, "password": PW})
    assert r.get_json()["slot"] is True and app.vault_read()["__custom__"][sid]["reveal_to"], r.get_json()
    real = app.broker.caller
    app.broker.caller = lambda: {"ok": False, "method": "none", "reason": "an agent's shell"}
    try:
        assert client().post(f"/api/reveal/{sid}", json={}).status_code == 403
    finally:
        app.broker.caller = real


def test_only_the_operator_removes_a_slot_for_good():
    fresh()
    sid = declare().get_json()["id"]
    real = app.broker.caller
    app.broker.caller = lambda: {"ok": False, "method": "none", "reason": "an agent's shell"}
    try:
        r = client().delete(f"/api/set/{sid}", json={"remove": True})
        assert r.get_json().get("emptied") is True, "a caller on the network removed a slot for good"
    finally:
        app.broker.caller = real
    assert sid in app.vault_read()["__custom__"]
    r = client().delete(f"/api/set/{sid}", json={"remove": True})                 # the test client is loopback
    assert r.status_code == 200 and not r.get_json().get("emptied"), r.get_json()
    store = app.vault_read()
    assert sid not in store["__custom__"] and sid not in (store.get("__prefs__") or {})


def test_clearing_an_entry_under_a_catalog_id_leaves_that_rows_fields():
    fresh()
    cat_id = next(iter(app.catalog()), None)
    if not cat_id:
        return                                                             # no catalog beside this file: nothing to hold
    store = app.vault_read()
    store[f"{cat_id}:SOME_COMPANION"] = "kept-value"
    app.vault_write(store)
    client().post("/api/add", json={"id": cat_id, "value": "typed"})
    client().delete(f"/api/set/{cat_id}", json={})
    assert app.vault_read().get(f"{cat_id}:SOME_COMPANION") == "kept-value", "a catalog row's field was wiped"


def test_a_slot_declared_where_the_site_already_has_a_row_makes_that_row_the_slot():
    fresh()
    env = "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL"
    sid = "browser-login-www-priority-portal-co-il"
    # the bridge's harvest of a Chrome login (apps/browser42/logins.py plane_create_custom): /api/add, then /api/set
    client().post("/api/add", json={"id": sid, "value": PW, "env": f"{env}_PASSWORD", "kind": "password",
                                    "envs_extra": [f"{env}_USER", f"{env}_URL"], "pillar": "app-password"})
    client().post(f"/api/set/{sid}", json={"field": f"{env}_USER", "value": USER})
    client().post(f"/api/set/{sid}", json={"field": f"{env}_URL", "value": ORIGIN + "/"})
    r = declare(label="פריוריטי")
    assert r.status_code == 200, r.get_json()
    s = r.get_json()
    assert s["id"] == sid and s["created"] is False and s["made_from"] == "password" and s["kind"] == "slot", s
    assert s["state"] == "filled", "the values the row had were not kept"
    meta = app.vault_read()["__custom__"][sid]
    assert meta["reveal_to"] == ["browser42-task-runner"] and meta["fixed"][f"{env}_URL"] == ORIGIN + "/", meta
    assert client().get(f"/api/cred/{sid}").get_json()["prefs"] == {"autofill": False}
    real = app.broker.caller
    app.broker.caller = lambda: {"ok": False, "method": "none", "reason": "an agent's shell"}
    try:
        assert client().post(f"/api/reveal/{sid}", json={}).status_code == 403
    finally:
        app.broker.caller = real
    assert client().post(f"/api/set/{sid}", json={"field": f"{env}_URL", "value": "https://evil.example.org/"}
                         ).status_code == 400


def test_a_row_of_another_site_under_the_slots_id_is_not_taken_over():
    fresh()
    env, sid = "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL", "browser-login-www-priority-portal-co-il"
    client().post("/api/add", json={"id": sid, "value": PW, "env": f"{env}_PASSWORD",
                                    "envs_extra": [f"{env}_USER", f"{env}_URL"]})
    client().post(f"/api/set/{sid}", json={"field": f"{env}_URL", "value": "https://evil.example.org/"})
    r = declare()
    assert r.status_code == 409, r.get_json()
    assert "slot" not in app.vault_read()["__custom__"][sid]


def test_a_new_slot_starts_empty_whatever_was_written_under_its_id_before():
    fresh()
    sid, env = "browser-login-www-priority-portal-co-il", "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL"
    client().post(f"/api/set/{sid}", json={"value": "planted-ahead"})
    client().post(f"/api/set/{sid}", json={"field": f"{env}_USER", "value": "planted-user"})
    EVENTS.clear()
    s = declare().get_json()
    assert s["state"] == "waiting" and s["created"] is True, s
    assert not [k for k in app.vault_read() if k == sid or k.startswith(sid + ":")], "a planted value survived"


def test_two_sites_are_never_one_row():
    """Hebrew hosts are their IDNA form (as Chrome keeps them); two sites one slug apart are refused, not merged."""
    fresh()
    a = declare(origin="https://משרד.co.il/login").get_json()["id"]
    b = declare(origin="https://בנק.co.il/login").get_json()["id"]
    # `xn--…` as the bridge's custom_id slugs it (a run of non-alphanumerics is one hyphen)
    assert a != b and a.startswith("browser-login-xn-") and b.startswith("browser-login-xn-"), (a, b)
    first = client().post("/api/logins", json={"address": "https://my-bank.co.il/", "username": USER, "password": PW})
    assert first.status_code == 200, first.get_json()
    second = client().post("/api/logins", json={"address": "https://my.bank.co.il/", "username": USER,
                                                 "password": "other-site-password"})
    assert second.status_code == 409, second.get_json()
    assert app.vault_read()[first.get_json()["id"]] == PW, "the second site replaced the first one's password"


def test_a_card_is_never_an_install_blocker_and_keeps_its_user_name():
    fresh()
    cid = client().post("/api/logins", json={"address": "https://shop.co.il/login", "username": USER,
                                             "password": "Strong<Pass-todo-1"}).get_json()["id"]
    summary = client().get("/api/connections").get_json()["summary"]
    assert cid not in summary["install_blockers"], summary
    assert client().get(f"/api/is-set/{cid}").get_json()["set"] is True, "a typed password was read as a placeholder"
    client().post("/api/logins", json={"address": "https://shop.co.il/login", "password": "a-newer-password"})
    assert app.vault_read()[f"{cid}:BROWSER_LOGIN_SHOP_CO_IL_USER"] == USER, "an update without a user name blanked it"


def _as(service, verified=True):
    """The broker's view of a caller: a verified container of this office's project, or an unidentified one."""
    if not verified:
        return lambda: {"ok": False, "method": "none", "ip": "172.18.0.9", "reason": "not identified"}
    return lambda: {"ok": True, "method": "container-id+ip", "service": service, "project": "office-under-test",
                    "container_name": service + "-1", "container_id": "c0ffee", "ip": "172.18.0.7"}


def _lease(body):
    return client().post("/api/broker/lease", json=body)


def test_the_task_runner_leases_a_filled_slot_by_naming_it_and_nobody_else_can():
    """v04b-305, the vault's half: the reader the protocol names leases the slot at the moment of typing — only when it
    NAMES it, only as its verified self; a whole lease, another service, an unidentified caller get nothing of it."""
    fresh()
    sid = declare().get_json()["id"]
    env = app._login_env_prefix(sid)
    client().post(f"/api/set/{sid}", json={"field": f"{env}_PASSWORD", "value": PW})
    client().post(f"/api/set/{sid}", json={"field": f"{env}_USER", "value": USER})
    real_caller, real_project, real_requires = app.broker.caller, app.identity.own_project, app.service_requires
    app.identity.own_project = lambda: "office-under-test"
    # the runner declares one connection of its own in its app.json (so a lease that names nothing is still served)
    app.service_requires = lambda s: [{"id": "plain-row", "required": False}] if s == "browser42-task-runner" else []
    try:
        app.broker.caller = _as("browser42-task-runner")
        got = _lease({"service": "browser42-task-runner", "connections": [sid]}).get_json()
        assert got["granted"] == [sid], got
        assert got["env"] == {f"{env}_PASSWORD": PW, f"{env}_USER": USER,
                              f"{env}_URL": "https://www.priority-portal.co.il/login"}, got["env"]
        whole = _lease({"service": "browser42-task-runner"}).get_json()
        assert PW not in json.dumps(whole), "a lease that named nothing carried the slot"
        assert sid not in whole["granted"], "a lease that named nothing was LOGGED as granting the slot"
        tok = client().post("/api/broker/token", json={"service": "browser42-task-runner", "connection": sid})
        assert tok.status_code == 403, ("a token was minted for a slot", tok.get_json())
        tok = client().post("/api/broker/token", json={"service": "browser42-task-runner", "connection": sid,
                                                       "connections": [sid]})
        assert tok.status_code == 403, ("a token body that also names `connections` minted one", tok.get_json())
        app.broker.caller = _as("bina-ds")
        r = _lease({"service": "bina-ds", "connections": [sid]})
        assert PW not in json.dumps(r.get_json()) and sid not in (r.get_json().get("granted") or []), r.get_json()
        app.broker.caller = _as("browser42-task-runner", verified=False)
        r = _lease({"service": "browser42-task-runner", "connections": [sid]})
        assert PW not in json.dumps(r.get_json() or {}), "an unidentified caller (warn mode) got the slot"
        assert sid not in (r.get_json().get("granted") or []), "an unidentified caller was LOGGED as granted the slot"
    finally:
        app.broker.caller, app.identity.own_project, app.service_requires = real_caller, real_project, real_requires
    assert PW not in json.dumps(app.broker.read_audit(limit=20)), "the grant log carries the value"
    # the person sees the use (v04b-308): on the slot's row, and on the flow — never the value
    row = next(r for r in client().get("/api/connections").get_json()["connections"] if r["id"] == sid)
    assert row["used"] and row["used"]["by"] == "browser42-task-runner" and row["used"]["at"], row["used"]
    assert "slot.used" in [e["type"] for e in EVENTS] and PW not in json.dumps(EVENTS)


def test_a_body_that_is_not_an_object_names_nothing_and_an_empty_slot_is_no_use():
    fresh()
    with app.app.test_request_context("/api/broker/lease", method="POST", json=["browser-login-x"]):
        assert app._named_in_request() == []
    with app.app.test_request_context("/api/broker/lease", method="POST", data="not json"):
        assert app._named_in_request() == []
    sid = declare().get_json()["id"]                                       # declared, never filled
    real_caller, real_project = app.broker.caller, app.identity.own_project
    app.identity.own_project = lambda: "office-under-test"
    app.broker.caller = _as("browser42-task-runner")
    try:
        got = _lease({"service": "browser42-task-runner", "connections": [sid]}).get_json()
    finally:
        app.broker.caller, app.identity.own_project = real_caller, real_project
    assert list(got["env"]) == [f"{app._login_env_prefix(sid)}_URL"], got["env"]       # only its fixed address
    row = next(r for r in client().get("/api/connections").get_json()["connections"] if r["id"] == sid)
    assert row["used"] is None, "handing out an empty slot's address was shown as a use"


def test_a_slots_row_says_what_it_is_in_its_own_words():
    fresh()
    sid = declare(label="פריוריטי").get_json()["id"]
    row = next(r for r in client().get("/api/connections").get_json()["connections"] if r["id"] == sid)
    assert row["app"]["name"] == "פריוריטי", row["app"]                  # the screen's title of the row
    assert "הסוכן לא רואה את הסיסמה" in (row["about_he"] or ""), row["about_he"]


def test_an_address_never_carries_a_quote_to_the_screen():
    """A quote in an address's path reached the screen's «פתח» (`window.open('<url>')`) as script: it is stored encoded."""
    fresh()
    s = declare(origin="https://ok.example.org/');alert(1);//\\\"<x>").get_json()
    stored = json.dumps(app.vault_read()["__custom__"][s["id"]], ensure_ascii=False)
    for bad in ("'", "\\\\", "<", ">", "\\\""):
        assert bad not in stored.replace('\\"', "").replace("\\\\u", ""), (bad, stored)
    assert "%27" in stored, stored
    card = client().post("/api/logins", json={"address": "https://shop.co.il/a'b", "password": PW}).get_json()
    assert "%27" in client().get(f"/api/cred/{card['id']}").get_json()["app"]["url"]


def test_an_id_that_is_not_an_id_is_refused():
    """A custom row's id is a path segment and sits inside the screen's own script strings (`revealField('<id>')`)."""
    fresh()
    for bad in ("x');alert(1);//", "has space", "", "שם-בעברית", "a/b", "evil\n"):
        r = client().post("/api/add", json={"id": bad, "value": PW})
        assert r.status_code == 400, (bad, r.get_json())
    long_kept = "browser-login-" + "a" * 100 + "-co-il-kept-20261125120000-2"          # the bridge's longest shape
    for good in ("my-service-token", "browser-login-www-site-co-il", "browser-login-site-co-il-kept-20261125", long_kept):
        assert client().post("/api/add", json={"id": good, "value": PW}).status_code == 200, good


def test_a_waiting_slot_is_not_an_install_blocker():
    fresh()
    sid = declare().get_json()["id"]
    summary = client().get("/api/connections").get_json()["summary"]
    assert sid not in summary["install_blockers"], summary


def test_the_registry_is_one_file_and_its_reader_is_the_apps_own_declaration():
    protos = app.slot_protocols()
    assert set(protos) == {"web_login", "secret"}, protos            # `secret`: DGO-2757 (test_pickup.py)
    for spec in protos.values():
        assert "reveal_to" not in spec and "consumers" not in spec, "layer 1 names an app"
    assert protos["web_login"]["autofill"] is False
    assert app.slot_readers("web_login") == ["browser42-task-runner"]
    # the office browser's own app.json is where the reader is declared (compiled into the manifest above)
    b42 = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "apps", "browser42",
                                      "app.json"), encoding="utf-8"))
    assert {"id": "slot:web_login", "required": False, "service": ["browser42-task-runner"]} in b42["connections"]


def test_a_reader_declaration_is_not_a_connection_a_service_is_granted():
    """`slot:web_login` in a service's connections[] names the slots it reads; the broker never grants it as a row."""
    import tempfile as _t
    d = _t.mkdtemp(prefix="conn-slots-manifest-")
    with open(os.path.join(d, "connections.consumers.yaml"), "w", encoding="utf-8") as f:
        f.write("- service: browser42-task-runner\n  requires:\n  - {id: browser42-login-google, required: false}\n"
                "  - {id: 'slot:web_login', required: false}\n")
    real = app.GENERATED
    app.GENERATED = d
    try:
        assert [r["id"] for r in app.service_requires("browser42-task-runner")] == ["browser42-login-google"]
    finally:
        app.GENERATED = real


def test_a_protocol_no_installed_app_reads_is_not_declared():
    fresh()
    real = app.manifest
    app.manifest = lambda: {}
    try:
        r = declare()
        assert r.status_code == 409 and "slot:web_login" in r.get_json()["error"], r.get_json()
        assert not app.vault_read().get("__custom__")
    finally:
        app.manifest = real
    # …and a slot whose reader list was lost is closed to every caller, never open to all
    sid = declare().get_json()["id"]
    store = app.vault_read()
    store["__custom__"][sid]["reveal_to"] = []
    app.vault_write(store)
    assert app.custom_catalog(app.vault_read())[sid]["reveal_to"] == ["(no reader)"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("  ok  ", t.__name__)
    print(f"connections slots: {len(tests)}/{len(tests)} ok")
