"""Unit tests for what the catalog READS on every answer (app.py `_services_of`).

`/api/apps` is asked every 5 seconds by every open apps screen. One answer used to parse each app's
compose file twice with the pure-Python YAML loader — 2.9 s of every answer on an office whose
checkout is a Windows folder (2026-10-09) — and the screen stood as placeholders for 5 to 13
seconds. What these hold: a compose file is parsed when it CHANGES, not when it is asked about; the
answer is still the file's, the moment it changes; and nobody can spoil what is remembered.

Run: python -m pytest platform-base/app-management/test_catalog_reads.py -q
"""
import builtins
import importlib.util
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    """Import app.py without its Flask app touching a real repo or docker socket."""
    spec = importlib.util.spec_from_file_location("appmgmt_reads", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_reads"] = mod
    spec.loader.exec_module(mod)
    return mod


app = _load()


def _counting(monkeypatch):
    """The YAML parses app.py asks for, each by the name of the file it was given."""
    real, calls = app.yaml.safe_load, []

    def counted(stream):
        calls.append(os.path.basename(getattr(stream, "name", "") or ""))
        return real(stream)
    monkeypatch.setattr(app.yaml, "safe_load", counted)
    return calls


def _compose(tmp_path, *names):
    f = tmp_path / "docker-compose.yml"
    f.write_text("services:\n" + "".join(f"  {n}:\n    image: x\n" for n in names), encoding="utf-8")
    return {"compose": f.name, "_dir": str(tmp_path)}, f


def test_a_compose_file_is_parsed_once_however_often_it_is_asked_about(tmp_path, monkeypatch):
    m, _ = _compose(tmp_path, "web", "worker")
    calls = _counting(monkeypatch)
    assert [app._services_of(m) for _ in range(5)] == [["web", "worker"]] * 5
    assert len(calls) == 1


def test_a_changed_file_is_read_again_and_the_answer_is_the_new_one(tmp_path, monkeypatch):
    m, f = _compose(tmp_path, "web")
    calls = _counting(monkeypatch)
    assert app._services_of(m) == ["web"]
    _compose(tmp_path, "web", "worker", "db")
    assert app._services_of(m) == ["web", "worker", "db"]
    assert len(calls) == 2


def test_a_change_that_keeps_the_size_is_still_seen_by_its_time(tmp_path, monkeypatch):
    m, f = _compose(tmp_path, "aaa")
    assert app._services_of(m) == ["aaa"]
    st = f.stat()
    _compose(tmp_path, "bbb")                                   # the same number of bytes
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert f.stat().st_size == st.st_size
    assert app._services_of(m) == ["bbb"]


def test_the_list_handed_out_is_the_callers_own(tmp_path):
    m, _ = _compose(tmp_path, "web", "worker")
    got = app._services_of(m)
    got.append("something-a-caller-added")
    assert app._services_of(m) == ["web", "worker"]


def test_no_compose_and_a_missing_or_broken_file_are_no_services_and_are_not_remembered(tmp_path, monkeypatch):
    calls = _counting(monkeypatch)
    assert app._services_of({}) == [] and app._services_of({"compose": None, "_dir": str(tmp_path)}) == []
    assert len(calls) == 0
    m = {"compose": "docker-compose.yml", "_dir": str(tmp_path)}
    assert app._services_of(m) == []                            # not there yet
    (tmp_path / "docker-compose.yml").write_text("services: [unclosed", encoding="utf-8")
    assert app._services_of(m) == []                            # there, and not YAML
    _compose(tmp_path, "web")                                   # put right: the next question sees it
    assert app._services_of(m) == ["web"]


def test_one_catalog_answer_parses_no_compose_file_it_has_already_read(tmp_path, monkeypatch):
    """The whole answer, over a small office: `_catalog()` asks for every app's services twice."""
    apps = tmp_path / "apps"
    for n in ("one", "two", "three"):
        d = apps / n
        d.mkdir(parents=True)
        (d / "app.json").write_text('{"id": "%s", "compose": "docker-compose.yml", "layer": 3}' % n, encoding="utf-8")
        (d / "docker-compose.yml").write_text(f"services:\n  {n}:\n    image: x\n", encoding="utf-8")
    (tmp_path / "platform-base").mkdir()
    (tmp_path / "platform.state.yaml").write_text("apps: {}\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "STATE", str(tmp_path / "platform.state.yaml"))
    monkeypatch.setattr(app, "_container_index", lambda: {})
    monkeypatch.setattr(app, "_auth_blockers", lambda: {})
    # the compiler's own parser is not importable from a bare copy of this file; its rule is tested there
    monkeypatch.setattr(app, "_disposition", lambda entry: (entry or {}).get("state", "disabled"))
    first = app._catalog()
    assert sorted(a["id"] for a in first) == ["one", "three", "two"]
    assert {a["id"]: a["services"] for a in first} == {"one": ["one"], "two": ["two"], "three": ["three"]}
    calls = _counting(monkeypatch)
    again = app._catalog()
    assert [a["services"] for a in again] == [a["services"] for a in first]
    assert "docker-compose.yml" not in calls, f"a second answer parsed a compose file again: {calls}"


def test_open_goes_inside_exactly_when_the_console_has_a_tile(tmp_path, monkeypatch):
    """DGO-1502: «פתיחה» on the apps screen sent n8n (its own host, `embed: false`) to a new tab while the
    console's rail framed it; and machine (`tile: false`) went to `#/m/machine`, a screen nobody has."""
    shapes = {
        "own-host": {"host": "n8n", "module": {"id": "own-host", "external": True, "embed": False}},
        "framed": {"host": "fr", "module": {"id": "framed", "alias": "framed", "embed": True}},
        "door": {"host": "machine", "module": {"id": "door", "alias": "door", "embed": True, "tile": False}},
        "no-tile": {"host": "svc", "module": {"id": "no-tile", "embed": False}},
    }
    import json
    for n, r in shapes.items():
        d = tmp_path / "apps" / n
        d.mkdir(parents=True)
        (d / "app.json").write_text(json.dumps({"id": n, "layer": 3, "routing": [r]}), encoding="utf-8")
    (tmp_path / "platform-base").mkdir()
    (tmp_path / "platform.state.yaml").write_text("apps: {}\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "STATE", str(tmp_path / "platform.state.yaml"))
    monkeypatch.setattr(app, "_container_index", lambda: {})
    monkeypatch.setattr(app, "_auth_blockers", lambda: {})
    monkeypatch.setattr(app, "_disposition", lambda entry: (entry or {}).get("state", "disabled"))
    got = {a["id"]: a["launch"]["embed"] for a in app._catalog() if a.get("launch")}
    assert got == {"own-host": True, "framed": True, "door": False, "no-tile": False}


def test_screen_is_said_only_for_an_app_that_declared_one(tmp_path, monkeypatch):
    """DGO-1760, the owner: «למה יש שתי אפלקציות כניסה ? כפל זה חמור» — the console's screen search listed
    forward-auth («זהות וכניסה») and traefik as screens: each has a host on routing[0] and declares none. Its
    launch keeps the url (the apps screen opens by it) and says `screen: false`; a declared module, on any
    routing entry and with `embed: false` too (authentik's shape), is a screen."""
    import json
    shapes = {
        "service": [{"host": "signin"}],                                              # forward-auth, traefik
        "declared": [{"host": "auth", "module": {"name": "Auth", "embed": False}}],   # authentik
        "later": [{"host": "api"}, {"host": "ui", "module": {"id": "later"}}],        # mail: mailview
        "door": [{"host": "machine", "module": {"alias": "door", "tile": False}}],   # machine: its screen is «מחשבים»
    }
    for n, r in shapes.items():
        d = tmp_path / "apps" / n
        d.mkdir(parents=True)
        (d / "app.json").write_text(json.dumps({"id": n, "layer": 3, "routing": r}), encoding="utf-8")
    (tmp_path / "platform-base").mkdir()
    (tmp_path / "platform.state.yaml").write_text("apps: {}\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "STATE", str(tmp_path / "platform.state.yaml"))
    monkeypatch.setattr(app, "_container_index", lambda: {})
    monkeypatch.setattr(app, "_auth_blockers", lambda: {})
    monkeypatch.setattr(app, "_disposition", lambda entry: (entry or {}).get("state", "disabled"))
    got = {a["id"]: (a["launch"]["screen"], bool(a["launch"]["url"])) for a in app._catalog() if a.get("launch")}
    assert got == {"service": (False, True), "declared": (True, True), "later": (True, True),
                   "door": (False, True)}, got


def test_the_env_file_is_read_once_until_it_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    f, opened, real = tmp_path / ".env", [], open
    f.write_text("# A=no\nAA=2\n  A = 'spaced'\nA=\"one\"\nA=again\nURL=https://${A}.x/?q=1\nB=${NONE:-dflt}\n", encoding="utf-8")
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: (opened.append(str(p)), real(p, *a, **k))[1])
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns - 60 * 10**9))
    want = {"A": "one", "AA": "2", "URL": "https://one.x/?q=1", "B": "dflt", "NONE": "", "# A": "no"}
    for _ in range(3):
        assert {n: app._repo_env(n) for n in want} == want          # the first line of a name, and only the name itself
    assert opened.count(str(f)) == 1
    for word in ("two", "six", "ten"):                               # the same size, and all in one tick of the clock
        f.write_text(re.sub('"(one|two|six)"', f'"{word}"', f.read_text(encoding="utf-8")), encoding="utf-8")
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
        assert app._repo_env("URL") == f"https://{word}.x/?q=1"
    f.unlink()
    assert app._repo_env("A") == ""                                  # gone is gone, not the last one read


def test_the_state_file_is_read_as_the_plain_loader_reads_it(tmp_path, monkeypatch):
    f = tmp_path / "state.yaml"
    f.write_text("apps:\n  a: {enabled: true}\n  b: {enabled: no, note: \"לא\"}\n  c:\n", encoding="utf-8")
    monkeypatch.setattr(app, "STATE", str(f))
    assert app._load_state() == app.yaml.safe_load(f.read_text(encoding="utf-8"))["apps"]
    f.write_text("apps: [", encoding="utf-8")
    assert app._load_state() == {}                                   # a file cut in the middle: no state, never a throw
