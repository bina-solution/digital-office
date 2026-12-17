"""test_office_identity.py — the rule office_identity.py asks of a linked office's id (DGO-615).

    cd apps/project-pln && python -m pytest test_office_identity.py -q        # or: python test_office_identity.py

office_identity.py is Plane's own middleware (COPYed to plane/middleware/ by the Dockerfile), so it
imports Django; what is asked here is its office-id rule, which needs nothing of Django. The module is
therefore loaded from its file with the two Django names it imports stood in for, and only for the
moment of loading. OFFICE_IDENTITY_UNDER_TEST names another copy of the file, to measure it.
"""
import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.environ.get("OFFICE_IDENTITY_UNDER_TEST") or os.path.join(HERE, "office_identity.py")
STAND_INS = ("django", "django.contrib", "django.contrib.auth")


def load():
    saved = {name: sys.modules.get(name) for name in STAND_INS}
    auth = types.ModuleType("django.contrib.auth")
    auth.get_user_model = lambda: None
    auth.login = lambda *args, **kwargs: None
    sys.modules.update({"django": types.ModuleType("django"),
                        "django.contrib": types.ModuleType("django.contrib"),
                        "django.contrib.auth": auth})
    try:
        spec = importlib.util.spec_from_file_location("office_identity_under_test", MODULE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, before in saved.items():
            if before is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = before
    return module


def test_an_office_id_is_a_name():
    rule = load().OFFICE_RE
    assert rule.match("vps1") and rule.match("hp-laptop") and rule.match("office-75ffe977")
    assert not rule.match("../vps1") and not rule.match("") and not rule.match("Vps1")


def test_an_office_id_that_ends_in_a_line_break_is_not_one():
    # Python's `$` also matches just BEFORE a final newline, so `^…$` read "vps1" + a line break as
    # an id. Both readers in the module strip or split before they ask; the rule may not rely on it.
    rule = load().OFFICE_RE
    assert rule.match("vps1\n") is None
    assert rule.match("hp-laptop\n") is None


def test_a_hyphenated_office_finds_its_link_and_nothing_else_does():
    # hos-005: `office in name.split("-")` never matched hp-laptop or portable-ubuntu, so their identity could not
    # be verified; and splitting let a fragment ("laptop") pass for an office. The signer (dgo-extend's link-proxy)
    # uses the same rule.
    f = load().names_office
    converged = {"id": "dgo_link-macbook-hp-laptop-use", "account_hint": "macbook->hp-laptop use"}
    assert f({"id": "dgo_link-hp-laptop"}, "hp-laptop") and f({"id": "dgo_link-vps1"}, "vps1")
    assert f(converged, "hp-laptop") and f(converged, "macbook")
    assert not f(converged, "laptop") and not f({"id": "dgo_link-hp-laptop"}, "hp")
    assert not f({"id": "dgo_link-portable-ubuntu"}, "ubuntu")
    assert not f({"id": "dgo_link-vps1-x", "account_hint": "something"}, "vps1")


def test_the_signer_and_the_checker_match_offices_by_one_rule():
    # The door that signs (apps/dgo-extend/link-proxy.py) and this checker each carry `names_office`; two copies
    # that drift apart sign what is not checked. Compared by their code, docstrings aside. Skipped where the
    # door's file is not beside this app (an app's own image).
    import ast
    door = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dgo-extend", "link-proxy.py")
    if not os.path.exists(door):
        return

    def body(path):
        fn = next(n for n in ast.parse(open(path, encoding="utf-8").read()).body
                  if isinstance(n, ast.FunctionDef) and n.name == "names_office")
        fn.body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
        return ast.dump(fn)
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "office_identity.py")
    assert body(door) == body(here), "names_office differs between link-proxy.py and office_identity.py"


def test_the_owner_of_a_forward_auth_office_is_found_by_the_admins_group():
    # DGO-1982: a forward-auth office's owner is named at /setup («person08» on Examplex's office), after onboard wrote the
    # map, so the map names the owner by the group /setup gives them. A person the owner invited is in `people`.
    m = load()
    m.OUTPOST = m.PROVIDERS["forward-auth"]
    pairs = [{"plane": "owner@example.com", "authentik": ["akadmin", "ci@example.com"], "groups": ["admins"]}]
    who = m._declared_plane_email
    assert who(pairs, {"username": "person08", "email": "", "uid": "u1", "groups": "admins"}) == "owner@example.com"
    assert who(pairs, {"username": "galit", "email": "g@example.com", "uid": "u2", "groups": "people"}) == ""
    assert who(pairs, {"username": "person08", "email": "", "uid": "u1", "groups": ""}) == ""
    assert who(pairs, {"username": "x", "email": "", "uid": "", "groups": "admins-old|incoming-docs-admin"}) == ""
    assert who(pairs, {"username": "x", "email": "", "uid": "", "groups": "Admins"}) == ""      # exact, as the gates
    # an invited person is never the owner: not by group, and not by a name that happens to be free (`akadmin`)
    assert who(pairs, {"username": "y", "email": "", "uid": "", "groups": "people|admins"}) == ""
    assert who(pairs, {"username": "akadmin", "email": "", "uid": "", "groups": "people"}) == ""
    # the link's door names a person and no group; a name still matches as before
    assert who(pairs, {"username": "akadmin", "email": "", "uid": ""}) == "owner@example.com"
    # a declared name is exact: a person who renames themselves `Akadmin` at the provider is not the owner (DGO-3333)
    assert who(pairs, {"username": "AKADMIN", "email": "", "uid": ""}) == ""
    assert who(pairs, {"username": "x", "email": "CI@example.com", "uid": ""}) == ""


def test_names_come_before_groups_and_groups_count_only_on_forward_auth():
    m = load()
    pairs = [{"plane": "owner@example.com", "authentik": [], "groups": ["admins"]},
             {"plane": "person08@example.com", "authentik": ["person08"], "groups": []}]
    m.OUTPOST = m.PROVIDERS["forward-auth"]
    assert m._declared_plane_email(pairs, {"username": "person08", "groups": "admins"}) == "person08@example.com"
    assert m._declared_plane_email(pairs, {"username": "dana", "groups": "admins"}) == "owner@example.com"
    # on an authentik office `admins` is just a group its admin made: no one is the owner by it
    m.OUTPOST = m.PROVIDERS["authentik"]
    assert m._declared_plane_email(pairs, {"username": "dana", "groups": "admins"}) == ""
    assert m._declared_plane_email(pairs, {"username": "person08", "groups": "admins"}) == "person08@example.com"


def test_a_map_entry_may_name_only_a_group_and_an_old_map_still_loads():
    import json
    import tempfile
    m = load()
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"users": [{"plane": "owner@example.com", "groups": "admins"},
                             {"plane": "", "groups": ["admins"]},
                             {"plane": "nobody@example.com"},
                             {"plane": "old@example.com", "authentik": ["akadmin"]}]}, f)
    try:
        m.MAP_FILE = f.name
        assert m._mapping() == [{"plane": "owner@example.com", "authentik": [], "groups": ["admins"]},
                                {"plane": "old@example.com", "authentik": ["akadmin"], "groups": []}]
    finally:
        os.unlink(f.name)


def test_everyone_names_the_workspace_only_when_the_map_says_true():
    # DGO-3333: `sso.everyone` → the map carries `everyone: true` and the workspace; anything else is off.
    import json
    import tempfile
    m = load()
    for doc, want in (({"everyone": True, "workspace": "bina"}, "bina"), ({"everyone": "yes", "workspace": "bina"}, ""),
                      ({"workspace": "bina"}, ""), ({"everyone": True}, "")):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"users": [{"plane": "owner@example.com", "groups": ["admins"]}], **doc}, f)
        try:
            m.MAP_FILE = f.name
            m._mapping.cache = None
            m._mapping()
            assert m._mapping.everyone == want, (doc, m._mapping.everyone)
        finally:
            os.unlink(f.name)


def test_no_own_account_when_everyone_is_off_or_there_is_no_uid_or_username():
    # All answer before Plane's models are asked: a door identity (a name, no uid) never makes an account.
    m = load()
    m._mapping.everyone = ""
    assert m._own_account({"username": "galit", "email": "g@example.com", "uid": "u2"}) is None
    m._mapping.everyone = "bina"
    assert m._own_account({"username": "galit", "email": "g@example.com", "uid": ""}) is None
    assert m._own_account({"username": "", "email": "g@example.com", "uid": "u2"}) is None
    assert m._own_account({"username": "..", "email": "g@example.com", "uid": "u2"}) is None
    assert m._own_account({"username": "galit", "uid": ""}) is None


def test_an_own_accounts_address_is_never_the_providers_email():
    # forward-auth lets a person set their own e-mail with no proof: the address is built from Plane's own host.
    m = load()
    assert m.HOST and "@" not in m.HOST


def test_an_own_account_is_named_by_the_uid_and_never_by_the_email():
    # forward-auth lets a person set their own e-mail with no proof: the account follows the uid, whatever the e-mail.
    m = load()
    name = m.own_username("x1Y2-z3")
    assert name == m.own_username("x1Y2-z3") and name != m.own_username("x1Y2-z4")
    assert name.startswith(m.OWN_PREFIX) and len(name) == len(m.OWN_PREFIX) + 40
    int(name[len(m.OWN_PREFIX):][:15], 16)                       # the advisory lock's key fits a bigint


class _Vault:
    """The credential plane as `_link_secret` asks it: the dgo_link list (with `updated_at`, when the secret last
    changed — DGO-3549), then one instance's secret. Counts the secret reads — the grant log's entries, what stbl-306
    counts — apart from the list reads, which are no grant."""

    def __init__(self, token):
        self.token, self.reads, self.lists, self.stamp = token, 0, 0, 100

    def repair(self, token):
        self.token, self.stamp = token, self.stamp + 1

    def urlopen(self, url, timeout=None):
        import io
        import json
        if "/secret" in url:
            self.reads += 1
            body = {"secret": {"token": self.token}}
        else:
            self.lists += 1
            body = {"instances": [{"id": "dgo_link-vps1", "updated_at": self.stamp}]}
        return io.BytesIO(json.dumps(body).encode())


def _with_vault(token):
    """The module, its vault a _Vault and its clock one the test moves; nothing outside the module is touched."""
    import urllib.error
    import urllib.parse
    m, vault, clock = load(), _Vault(token), [1_000_000.0]
    m.urllib = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=vault.urlopen),
                                     parse=urllib.parse, error=urllib.error)
    m.time = types.SimpleNamespace(time=lambda: clock[0])
    m.log = lambda *a: None
    return m, vault, clock


def _signed(m, secret, at, office="vps1", user="azaria"):
    import hashlib
    import hmac
    mac = hmac.new(secret.encode(), f"v1\n{office}\n{user}\n{int(at)}".encode(), hashlib.sha256).hexdigest()
    return types.SimpleNamespace(META={m.DOOR_HEADER: f"v1 {office} {user} {int(at)} {mac}"})


def test_a_link_secret_is_held_until_the_vault_says_it_changed():
    # DGO-3549: at 60 s this app read the vault 58 times an hour for vps1 alone, nothing having changed (stbl-306: the
    # vault ≤ 1 read a minute at rest). The list (no grant) is asked at most once a minute and says when the secret
    # last changed; the secret is read only then — so a re-paired link is checked against its new secret within a
    # minute, and forged headers cost no grant at all.
    m, vault, clock = _with_vault("old")
    door = lambda secret: m._door_identity(_signed(m, secret, clock[0]))
    assert door("old") == ("vps1", "azaria") and vault.reads == 1
    for _ in range(60):                                           # an hour of calls, a minute apart: no read
        clock[0] += m.SIG_RECHECK
        assert door("old") == ("vps1", "azaria")
    assert vault.reads == 1 and vault.lists <= 61
    for _ in range(5):                                            # forged: refused, and no grant
        assert door("forged") is None
    clock[0] += m.SIG_RECHECK
    assert door("forged") is None and vault.reads == 1
    vault.repair("new")                                           # the pair re-paired
    assert door("new") is None and vault.reads == 1               # the minute since the last look is not up
    clock[0] += m.SIG_RECHECK
    assert door("new") == ("vps1", "azaria") and vault.reads == 2
    assert door("old") is None                                    # the replaced secret verifies no more


def test_a_vault_that_does_not_answer_a_forged_headers_reread_keeps_the_secret():
    # the second reader (DGO-3520): a forged header picks the moment of the re-read; a slow vault then must not
    # blank the real link's secret for a minute
    m, vault, clock = _with_vault("real")
    door = lambda secret: m._door_identity(_signed(m, secret, clock[0]))
    assert door("real") == ("vps1", "azaria")
    clock[0] += m.SIG_RECHECK

    def down(url, timeout=None):
        raise OSError("timed out")
    m.urllib.request.urlopen = down
    assert door("forged") is None
    m.urllib.request.urlopen = vault.urlopen
    assert door("real") == ("vps1", "azaria") and vault.reads == 1


def test_a_vault_that_failed_keeps_a_replaced_secret_no_longer_than_a_minute_after_it_answers():
    # the second reader's second pass (DGO-3520): a vault error must not give a REPLACED secret a new lease of life
    m, vault, clock = _with_vault("old")
    door = lambda secret: m._door_identity(_signed(m, secret, clock[0]))
    assert door("old") == ("vps1", "azaria") and vault.reads == 1
    vault.repair("new")                                           # re-paired
    clock[0] += m.SIG_RECHECK

    def down(url, timeout=None):
        raise OSError("timed out")
    m.urllib.request.urlopen = down
    assert door("forged") is None                                 # a look at the list, on a slow vault
    m.urllib.request.urlopen = vault.urlopen
    clock[0] += m.SIG_RECHECK                                     # a minute since the failure: the list again
    assert door("old") is None and vault.reads == 2               # the replaced secret is read anew and refused
    assert door("new") == ("vps1", "azaria") and vault.reads == 2


def test_a_vault_whose_list_has_no_updated_at_is_read_at_each_check():
    # a vault from before DGO-3549 lists no `updated_at`: the secret is read at each check, a minute apart, as before
    m, vault, clock = _with_vault("t")
    plain = vault.urlopen

    def unstamped(url, timeout=None):
        import io
        import json
        if "/secret" in url:
            return plain(url, timeout)
        return io.BytesIO(json.dumps({"instances": [{"id": "dgo_link-vps1"}]}).encode())
    m.urllib.request.urlopen = unstamped
    for _ in range(3):
        assert m._link_secret("vps1") == "t"
        clock[0] += m.SIG_RECHECK
    assert vault.reads == 3


def test_an_office_with_no_link_secret_is_asked_again_after_a_minute():
    # a link paired a minute after a first request is not refused for the hour a found token is kept
    m, vault, clock = _with_vault("")
    assert m._link_secret("vps1") == "" and m._link_secret("vps1") == "" and vault.reads == 1
    vault.token = "paired"
    clock[0] += m.SIG_RECHECK
    assert m._link_secret("vps1") == "paired" and vault.reads == 2


def test_a_hebrew_display_name_survives_the_header():
    # http.client reads header bytes as Latin-1; forward-auth writes UTF-8 — «שלום» came back as «×©×...».
    m = load()
    assert m._utf8("שלום".encode("utf-8").decode("latin-1")) == "שלום"
    assert m._utf8("Willy") == "Willy" and m._utf8("") == ""


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {name}")
            except Exception as e:                                         # noqa: BLE001
                failed += 1
                print(f"FAIL  {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
