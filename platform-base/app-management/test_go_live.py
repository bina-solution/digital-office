"""The go-live step of an enable (DGO-3525, msg 5109): an app is not «enabled» until its public address answers
with a certificate a browser trusts and its tile is in the console the owner opens.

Run: python -m pytest platform-base/app-management/test_go_live.py -q
"""
import importlib.util
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("appmgmt_go_live", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_go_live"] = mod
    spec.loader.exec_module(mod)
    return mod


app = _load()
NOTES = {"id": "notes", "_root": "apps", "_dir": "/nowhere", "routing": [{"host": "notes", "port": 80, "auth": "sso"}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A repo whose .env declares a real domain, and no <APP>_BASE_URL anywhere."""
    (tmp_path / ".env").write_text("DEPLOYMENT_DOMAIN=office.test\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "GO_LIVE_S", 0.0)
    for k in ("NOTES_BASE_URL", "ATTENDANCE_BASE_URL", "DEPLOYMENT_DOMAIN"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


def test_the_public_origins_are_the_hosts_the_screens_open(env):
    assert app._go_live_urls(NOTES) == ["https://notes.office.test"]


def test_an_app_whose_entries_are_all_localhost_has_no_public_origin(env):
    local = {"id": "notes", "_root": "apps", "_dir": "/nowhere", "routing": [{"host": "notes", "port": 80}]}
    assert env is not None
    # an office with no domain: every name is a .localhost twin, so nothing public is demanded
    (env / ".env").write_text("", encoding="utf-8")
    assert app._go_live_urls(local) == []


def test_the_origin_follows_the_apps_own_base_url(env):
    (env / ".env").write_text("DEPLOYMENT_DOMAIN=office.test\nNOTES_BASE_URL=apps.office.test\n", encoding="utf-8")
    assert app._go_live_urls(NOTES) == ["https://apps.office.test"]


def test_a_tile_present_in_the_consoles_modules_is_live(monkeypatch):
    monkeypatch.setattr(app, "_call",
                        lambda method, url, body=None, timeout=60: (200, {"modules": [{"id": "notes"}, {"id": "x"}]}))
    assert app._tile_problem("notes") is None


def test_a_missing_tile_names_what_the_owner_would_not_see(monkeypatch):
    monkeypatch.setattr(app, "_call", lambda method, url, body=None, timeout=60: (200, {"modules": [{"id": "x"}]}))
    assert "tile" in app._tile_problem("notes")


def test_a_console_that_cannot_be_read_is_a_go_live_problem(monkeypatch):
    monkeypatch.setattr(app, "_call", lambda method, url, body=None, timeout=60: (0, {}))
    assert "console" in app._tile_problem("notes")


def test_a_certificate_that_is_not_trusted_fails_go_live(env, monkeypatch):
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: "the certificate at %s is not trusted" % url)
    monkeypatch.setattr(app, "_tile_problem", lambda aid, timeout=10.0: None)
    got = app._go_live("notes", NOTES)
    assert got and "not trusted" in got and "notes.office.test" in got


def test_a_live_app_has_no_go_live_problem(env, monkeypatch):
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: None)
    monkeypatch.setattr(app, "_tile_problem", lambda aid, timeout=10.0: None)
    assert app._go_live("notes", NOTES) is None


def test_an_app_with_a_module_asks_for_its_tile(env, monkeypatch):
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: None)
    seen = {}
    monkeypatch.setattr(app, "_tile_problem", lambda want, timeout=10.0: seen.setdefault("want", want) and None)
    m = dict(NOTES, routing=[{"host": "notes", "port": 80, "module": {"id": "notes-tile", "alias": "notes"}}])
    assert app._go_live("notes", m) is None
    assert seen["want"] == ["notes-tile"]


def test_an_app_with_no_module_is_not_asked_for_a_tile(env, monkeypatch):
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: None)

    def asked(want, timeout=10.0):
        raise AssertionError("no module declared, no tile may be demanded")

    monkeypatch.setattr(app, "_tile_problem", asked)
    assert app._go_live("notes", NOTES) is None


def test_a_module_with_tile_false_declares_no_tile(env):
    m = dict(NOTES, routing=[{"host": "notes", "port": 80, "module": {"alias": "notes", "tile": False}}])
    assert app._go_live_tiles("notes", m) == []


def test_a_module_without_an_id_is_the_apps_own_id(env):
    assert env is not None
    m = dict(NOTES, routing=[{"host": "notes", "port": 80, "module": {"alias": "notes"}}])
    assert app._go_live_tiles("notes", m) == ["notes"]


def test_an_external_module_on_its_host_is_a_tile(env):
    assert env is not None
    m = dict(NOTES, routing=[{"host": "notes", "port": 80, "module": {"external": True, "id": "ext"}}])
    assert app._go_live_tiles("notes", m) == ["ext"]


def test_a_module_with_neither_embed_nor_external_is_not_a_tile(env):
    assert env is not None
    m = dict(NOTES, routing=[{"host": "notes", "port": 80, "module": {"id": "x"}}])
    assert app._go_live_tiles("notes", m) == []


def test_the_missing_tile_is_named(monkeypatch):
    monkeypatch.setattr(app, "_call", lambda method, url, body=None, timeout=60: (200, {"modules": [{"id": "x"}]}))
    got = app._tile_problem(["notes-tile", "other"])
    assert "notes-tile" in got and "other" in got


def test_an_unreachable_origin_is_a_real_problem(env):
    # nothing listens on port 1: the check says HTTPS did not answer, it never raises
    got = app._cert_problem("https://127.0.0.1:1", timeout=1.0)
    assert got and "did not answer" in got


# ── the owner's main console is the herd's hub (DGO-3522, msg 5107): the tile must reach it too ──
HERD = """herd: Bina Solutions
hub: vps1
hub_console: console.example.test
offices:
  white-laptop: {aliases: [hp-laptop, hp]}
  vps1: {}
admin_apps: [machine, computers]
base: [console, notifications]
per_office:
  data-management: {}
"""
#: the app of DGO-3522: one tile, run on the HP only
ATT = dict(NOTES, id="attendance", routing=[{"host": "attendance", "port": 80, "module": {"alias": "attendance"}}])


@pytest.fixture
def herd(env, monkeypatch):
    """The HP of a herd whose hub is vps1: the .env names the office by its alias, as the HP's does."""
    (env / "apps" / "computers").mkdir(parents=True)
    (env / "apps" / "computers" / "herd.yaml").write_text(HERD, encoding="utf-8")
    (env / ".env").write_text("DEPLOYMENT_DOMAIN=office.test\nDGO_OFFICE_ID=hp-laptop\n", encoding="utf-8")
    monkeypatch.delenv("DGO_OFFICE_ID", raising=False)
    monkeypatch.delenv("DGO_HERD", raising=False)
    # the link app's contribution (apps/dgo-extend/app.json contributes.env.app-management)
    monkeypatch.setattr(app, "LINK_CATALOG_URL", "http://link.test:8984/api/link/catalog")
    return env


def _catalog(monkeypatch, apps=None, fail=None):
    """The link catalog dgo-extend answers the hub's door with; the office it was asked for is recorded."""
    asked = {}

    class Answer:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=10.0):
        asked["office"] = req.get_header("X-dgo-office")
        if fail:
            raise OSError(fail)
        return Answer(app.json.dumps({"apps": [{"app": a} for a in (apps or [])]}).encode())

    monkeypatch.setattr(app.urllib.request, "urlopen", urlopen)
    return asked


def test_an_app_the_hub_is_given_is_live_there(herd, monkeypatch):
    asked = _catalog(monkeypatch, apps=["attendance", "drive"])
    assert app._hub_problem("attendance", ATT) is None
    assert asked["office"] == "vps1"


def test_an_app_the_hub_is_not_given_names_the_line_that_gives_it(herd, monkeypatch):
    # DGO-3522 itself: «נוכחות» was in the HP's console and never on the hub the owner opens
    _catalog(monkeypatch, apps=["drive"])
    got = app._hub_problem("attendance", ATT)
    assert got and "console.example.test" in got and "give.hp-laptop.vps1" in got


def test_a_catalog_that_does_not_answer_says_nothing(herd, monkeypatch):
    # a link app mid-restart must not stop every enable of the office: no answer is no verdict
    _catalog(monkeypatch, fail="connection refused")
    assert app._hub_problem("attendance", ATT) is None


def test_an_office_that_gives_the_hub_nothing_is_narrowed_on_purpose(herd, monkeypatch):
    # the Dell gives the public hub nothing (serve.only.vps1 = []): its new apps are not a gap
    _catalog(monkeypatch, apps=[])
    assert app._hub_problem("attendance", ATT) is None


def test_an_app_every_office_runs_has_its_own_copy_on_the_hub(herd, monkeypatch):
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_problem("notifications", dict(ATT, id="notifications")) is None
    assert app._hub_problem("data-management", dict(ATT, id="data-management")) is None


def test_a_copy_of_an_admin_app_is_never_demanded_on_the_hub(herd, monkeypatch):
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_problem("computers-2", dict(ATT, id="computers-2", instance_of="computers")) is None


def test_an_office_of_another_herd_named_like_ours_asks_no_hub(herd, monkeypatch):
    # a client's machine may be called `hp`: its DGO_HERD says it is not ours
    (herd / ".env").write_text("DGO_OFFICE_ID=hp\nDGO_HERD=EXW\n", encoding="utf-8")
    monkeypatch.delenv("DGO_HERD", raising=False)
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_problem("attendance", ATT) is None


def test_a_catalog_of_another_shape_says_nothing_and_never_raises(herd, monkeypatch):
    # a list where an object belongs: no verdict, never an AttributeError
    class Answer:
        def read(self):
            return b"[1, 2]"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(app.urllib.request, "urlopen", lambda req, timeout=10.0: Answer())
    assert app._hub_problem("attendance", ATT) is None


def test_an_admin_app_is_never_demanded_on_the_hub(herd, monkeypatch):
    def urlopen(*a, **k):
        raise AssertionError("an admin app reaches the hub only by a line someone wrote: nothing is asked")

    monkeypatch.setattr(app.urllib.request, "urlopen", urlopen)
    assert app._hub_problem("machine", dict(ATT, id="machine")) is None


def test_the_hub_itself_asks_no_hub(herd, monkeypatch):
    (herd / ".env").write_text("DGO_OFFICE_ID=vps1\n", encoding="utf-8")
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_problem("attendance", ATT) is None


def test_an_office_with_no_link_app_asks_no_hub(herd, monkeypatch):
    # nobody contributed the catalog's address: there is no link here, so no hub to be shown on
    monkeypatch.setattr(app, "LINK_CATALOG_URL", "")
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_problem("attendance", ATT) is None


def test_a_clients_office_asks_no_hub(herd, monkeypatch):
    # a client's office runs this same checkout; its owner opens its own console
    (herd / ".env").write_text("DGO_OFFICE_ID=exampleu\n", encoding="utf-8")
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_problem("attendance", ATT) is None


def test_the_hub_gate_warns_by_default_and_says_the_line(herd, monkeypatch):
    _catalog(monkeypatch, apps=["drive"])
    monkeypatch.setattr(app, "HUB_GATE", "warn")
    got = app._hub_gate("attendance", ATT)
    assert got and "give.hp-laptop.vps1" in got


def test_the_hub_gate_off_asks_nothing(herd, monkeypatch):
    monkeypatch.setattr(app, "HUB_GATE", "off")
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_gate("attendance", ATT) is None


def test_an_app_with_no_tile_is_not_asked_about_the_hub(herd, monkeypatch):
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._hub_gate("notes", NOTES) is None


def test_go_live_itself_is_the_certificate_and_this_consoles_tile(herd, monkeypatch):
    # the hub is its own staged gate (APP_GO_LIVE_HUB): _go_live never asks it
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: None)
    monkeypatch.setattr(app, "_tile_problem", lambda want, timeout=10.0: None)
    monkeypatch.setattr(app.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert app._go_live("attendance", ATT) is None


# ── the enable GIVES a new app to the hub, and waits for it there (DGO-3525, msg 5109) ──
#: the herd of the fixture above, with the HP's `give:` line written as the real file writes it: under an alias
#: (`hp-laptop`, while its office key is `white-laptop`), a flow list over two lines, comments around it
GIVE = HERD + """
# what an office always gives another
give:
  hp-laptop:
    # the owner's apps on his phone (a comment that must stay)
    vps1: [bina-ds, drive,
           {door: esign-public, paths: [/s/], public: true}]
    macbook: [bina-ds]
  vps1:
    hp-laptop: [computers]

clients: {}
"""


def _given_line(path):
    return app.yaml.safe_load(path.read_text(encoding="utf-8"))["give"]["hp-laptop"]["vps1"]


def _catalog_of_file(herd, monkeypatch, extra=("calendar",)):
    """The link catalog as dgo-extend answers it: whatever the herd file's line gives the hub, read at each answer."""
    path = herd / "apps" / "computers" / "herd.yaml"

    class Answer:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=10.0):
        names = [x for x in _given_line(path) if isinstance(x, str)] + list(extra)
        return Answer(app.json.dumps({"apps": [{"app": a} for a in names]}).encode())

    monkeypatch.setattr(app.urllib.request, "urlopen", urlopen)
    return path


@pytest.fixture
def giving(herd, monkeypatch):
    path = herd / "apps" / "computers" / "herd.yaml"
    path.write_text(GIVE, encoding="utf-8")
    monkeypatch.setattr(app, "HUB_GATE", "give")
    monkeypatch.setattr(app, "HUB_LIVE_S", 0.0)
    monkeypatch.setattr(app, "HUB_GIVE_S", 0.0)
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    return path


LINE = "apps/computers/herd.yaml give.hp-laptop.vps1"


def test_a_new_app_is_named_in_the_offices_line_toward_the_hub_and_nothing_else_moves(giving):
    t = app._hub_target("attendance", ATT)
    assert app._give_hub(t, "attendance") == (None, LINE)
    text = giving.read_text(encoding="utf-8")
    assert text == GIVE.replace("vps1: [bina-ds, drive,", "vps1: [attendance, bina-ds, drive,")
    assert "# the owner's apps on his phone (a comment that must stay)" in text


def test_the_line_said_is_the_one_written_not_the_offices_own_id(giving):
    # the Dell declares portable-ubuntu and is `dell` in the file: what is said is the key that took the name
    giving.write_text(GIVE.replace("  hp-laptop:\n    # the owner", "  white-laptop:\n    # the owner"),
                      encoding="utf-8")
    assert app._give_hub(app._hub_target("attendance", ATT), "attendance") == (
        None, "apps/computers/herd.yaml give.white-laptop.vps1")


def test_the_written_file_keeps_its_mode(giving):
    giving.chmod(0o640)
    assert app._give_hub(app._hub_target("attendance", ATT), "attendance")[0] is None
    assert giving.stat().st_mode & 0o777 == 0o640
    assert not [p for p in giving.parent.iterdir() if p.name != "herd.yaml"]   # no file left beside it


def test_an_empty_line_takes_the_name_alone(giving):
    giving.write_text(GIVE.replace("macbook: [bina-ds]", "macbook: []").replace(
        "vps1: [bina-ds, drive,\n           {door: esign-public, paths: [/s/], public: true}]", "vps1: []"),
        encoding="utf-8")
    assert app._give_hub(app._hub_target("attendance", ATT), "attendance")[0] is None
    assert _given_line(giving) == ["attendance"]


def test_a_name_the_line_has_already_is_never_written_twice(giving):
    named = GIVE.replace("vps1: [bina-ds, drive,", "vps1: [attendance, bina-ds, drive,")
    giving.write_text(named, encoding="utf-8")
    why, line = app._give_hub(app._hub_target("attendance", ATT), "attendance")
    assert why and "names it already" in why and line is None
    assert giving.read_text(encoding="utf-8") == named


def test_a_line_that_is_not_a_flow_list_is_never_rewritten(giving):
    block = GIVE.replace("vps1: [bina-ds, drive,\n           {door: esign-public, paths: [/s/], public: true}]",
                         "vps1:\n      - bina-ds\n      - drive")
    giving.write_text(block, encoding="utf-8")
    why, _ = app._give_hub(app._hub_target("attendance", ATT), "attendance")
    assert why and "give.hp-laptop.vps1" in why
    assert giving.read_text(encoding="utf-8") == block


def test_a_herd_file_with_no_line_toward_the_hub_is_said_and_not_invented(giving):
    giving.write_text(GIVE.replace("    vps1: [bina-ds, drive,\n           {door: esign-public, paths: [/s/], "
                                   "public: true}]\n", ""), encoding="utf-8")
    before = giving.read_text(encoding="utf-8")
    why, _ = app._give_hub(app._hub_target("attendance", ATT), "attendance")
    assert why and "no lines" in why
    assert giving.read_text(encoding="utf-8") == before


def test_a_new_app_is_given_and_live_on_the_main_console(giving, monkeypatch):
    _catalog_of_file(giving.parent.parent.parent, monkeypatch)
    opened = []
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: opened.append(url))
    problem, live = app._hub_go_live("attendance", ATT, new=True)
    assert problem is None
    assert live == {"console": "console.example.test", "tiles": ["https://console.example.test/go/attendance.hp-laptop"],
                    "given": LINE}
    # the name the phone opens, under its own certificate
    assert opened == ["https://attendance.hp-laptop.console.example.test"]
    assert "attendance" in _given_line(giving)


def test_an_app_the_office_named_before_is_said_and_never_written(giving, monkeypatch):
    # accounting is held from the hub on purpose (DGO-3545): switching it off and on must not put it back
    _catalog_of_file(giving.parent.parent.parent, monkeypatch)
    before = giving.read_text(encoding="utf-8")
    problem, live = app._hub_go_live("attendance", ATT, new=False)
    assert problem and "give.hp-laptop.vps1" in problem and live is None
    assert giving.read_text(encoding="utf-8") == before


def test_warn_only_says_even_for_a_new_app(giving, monkeypatch):
    _catalog_of_file(giving.parent.parent.parent, monkeypatch)
    monkeypatch.setattr(app, "HUB_GATE", "warn")
    before = giving.read_text(encoding="utf-8")
    problem, _ = app._hub_go_live("attendance", ATT, new=True)
    assert problem and "give.hp-laptop.vps1" in problem
    assert giving.read_text(encoding="utf-8") == before


def test_the_mode_is_the_offices_env_now_and_warn_when_it_says_nothing(giving, monkeypatch):
    monkeypatch.setattr(app, "HUB_GATE", "")
    env = giving.parent.parent.parent / ".env"
    assert app._hub_mode() == "warn"                      # the MacBook's, the Dell's: their lines never grow alone
    env.write_text(env.read_text(encoding="utf-8") + "APP_GO_LIVE_HUB=give  # the HP\n", encoding="utf-8")
    assert app._hub_mode() == "give"
    env.write_text(env.read_text(encoding="utf-8").replace("=give", "=gvie"), encoding="utf-8")
    assert app._hub_mode() == "warn"                      # a word it does not know writes nothing


def test_a_certificate_the_hub_never_got_is_the_problem_and_the_link_is_still_said(giving, monkeypatch):
    _catalog_of_file(giving.parent.parent.parent, monkeypatch)
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: "the certificate at %s is not trusted" % url)
    problem, live = app._hub_go_live("attendance", ATT, new=True)
    assert problem and "not live on the owner's main console console.example.test after 0s" in problem
    assert "attendance.hp-laptop.console.example.test" in problem
    assert live["tiles"] == ["https://console.example.test/go/attendance.hp-laptop"]


def test_an_app_already_given_is_read_once_on_the_hub_and_never_waited_for(giving, monkeypatch):
    _catalog_of_file(giving.parent.parent.parent, monkeypatch, extra=("attendance",))
    monkeypatch.setattr(app, "HUB_LIVE_S", 3600.0)       # a wait here would hang the test
    before = giving.read_text(encoding="utf-8")
    monkeypatch.setattr(app, "_cert_problem", lambda url, timeout=8.0: "the certificate at %s is not trusted" % url)
    problem, live = app._hub_go_live("attendance", ATT, new=True)
    assert problem and "after" not in problem and "given" not in live
    assert giving.read_text(encoding="utf-8") == before


def test_a_catalog_that_never_takes_the_line_is_said(giving, monkeypatch):
    _catalog(monkeypatch, apps=["drive"])                 # a link app that does not read the file again
    problem, live = app._hub_go_live("attendance", ATT, new=True)
    assert problem and "does not give it to the hub vps1 yet" in problem
    assert live == {"given": LINE}


def test_a_catalog_that_does_not_answer_is_unchecked_never_live(giving, monkeypatch):
    # no verdict is never the enable's failure — and never «live» to `dgo apps up` either
    _catalog(monkeypatch, fail="connection refused")
    problem, live = app._hub_go_live("attendance", ATT, new=True)
    assert problem is None and "did not say" in live["unchecked"]


def test_a_check_that_breaks_after_the_give_still_says_the_line(giving, monkeypatch):
    _catalog_of_file(giving.parent.parent.parent, monkeypatch)
    monkeypatch.setattr(app, "_hub_aliases", lambda m: (_ for _ in ()).throw(RuntimeError("boom")))
    problem, live = app._hub_go_live("attendance", ATT, new=True)
    assert problem is None and live["given"] == LINE and "boom" in live["unchecked"]


def test_a_first_switch_on_is_one_the_state_never_named(env, monkeypatch):
    state = env / "platform.state.yaml"
    monkeypatch.setattr(app, "STATE", str(state))
    monkeypatch.setattr(app, "_ON_UNLESS_SAID", ("console",))
    state.write_text("apps:\n  accounting: { state: disabled }\n", encoding="utf-8")
    assert app._was_named("accounting") is True           # switched off and on again: not new
    assert app._was_named("new-app") is False
    assert app._was_named("console") is True              # on unless said: the office runs it already
    state.write_text("apps: [", encoding="utf-8")
    assert app._was_named("new-app") is True              # unreadable: never proved new
