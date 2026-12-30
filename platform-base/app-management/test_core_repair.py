"""A part of the core that is declared on and has nothing running is brought up by `dgo apps up`; every other lifecycle
change of the core stays refused (DGO-4253).

Run: python -m pytest platform-base/app-management/test_core_repair.py -q
"""
import importlib.util
import pathlib
import sys

import pytest

pytest.importorskip("docker")                 # app.py's own; without it the gates run this file in the app's image (G72)

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("appmgmt_core_repair", HERE / "app.py")
app = importlib.util.module_from_spec(_spec)
sys.modules["appmgmt_core_repair"] = app
_spec.loader.exec_module(app)

UP = {"status": "running", "health": "healthy"}
DOWN = {"status": "exited", "health": "none", "exit_code": 137, "restart": "unless-stopped"}


@pytest.mark.parametrize("what,enable,restore,on,containers,code", [
    ("on, and no container of it", True, None, True, {}, 200),
    ("on, and its container is stopped", True, None, True, {"machine": DOWN}, 200),
    ("on, and running", True, None, True, {"machine": UP}, 403),
    ("switched off here", True, None, False, {}, 403),
    ("a switch-off", False, None, True, {}, 403),
    ("arriving with data", True, {"office": "x", "archive": "y"}, True, {}, 403),
    ("the engine does not answer", True, None, True, None, 403),
])
def test_only_a_missing_part_of_the_core_is_brought_up(monkeypatch, what, enable, restore, on, containers, code):
    asked = []
    monkeypatch.setattr(app, "_manifest", lambda aid: {"id": aid, "_root": "platform-base"})
    monkeypatch.setattr(app, "_services_of", lambda m: ["machine"])
    monkeypatch.setattr(app, "_container_index", lambda: containers)
    monkeypatch.setattr(app, "_was_enabled", lambda aid: on)
    monkeypatch.setattr(app, "_apply", lambda aid, m, enable, step=None, patience=-1, restore=None: (asked.append(aid), ({"ok": True}, 200))[1])
    with app.app.test_request_context():
        said, got = app._lifecycle("machine", enable, restore)
    assert (got, asked) == (code, ["machine"] if code == 200 else []), what
    assert code == 200 or "protected" in said.get_json()["error"]


@pytest.mark.parametrize("what,row,default,waits", [
    ("left for the wizard", "{ enabled: false }", "{ enabled: true }", True),
    ("switched off by a person", "{ state: disabled, by: owner }", "{ enabled: true }", False),
    ("switched off, the old way of writing it", "{ enabled: false, by: owner }", "{ enabled: true }", False),
    ("on already", "{ enabled: true }", "{ enabled: true }", False),
    ("off in the product's default too", "{ enabled: false }", "{ enabled: false }", False),
    ("no row of its own", None, "{ enabled: true }", False),
])
def test_a_part_of_the_core_nobody_decided_on_is_the_wizards_to_bring(monkeypatch, tmp_path, what, row, default, waits):
    """DGO-3804: an office that started from the core is given the rest of the base by its setup wizard."""
    import yaml
    (tmp_path / "platform.state.default.yaml").write_text(f"apps:\n  machine: {default}\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "_load_state", lambda: {"machine": yaml.safe_load(row)} if row else {})
    assert app._core_waits("machine") is waits, what
    monkeypatch.setattr(app, "_manifest", lambda aid: {"id": aid, "_root": "platform-base"})
    monkeypatch.setattr(app, "_services_of", lambda m: ["machine"])
    monkeypatch.setattr(app, "_container_index", lambda: {"machine": UP})
    monkeypatch.setattr(app, "_apply", lambda aid, m, enable, step=None, patience=-1, restore=None: ({"ok": True}, 200))
    with app.app.test_request_context():
        assert app._lifecycle("machine", True)[1] == (200 if waits else 403), what
        assert app._lifecycle("machine", False)[1] == 403, what          # never a way to switch the core off


@pytest.mark.parametrize("what,word,asked,opens_with", [
    ("started from the core, nothing asked", "default", "", ["machine", "drive"]),
    ("started from the core, one app asked", "default", "mail", ["machine", "mail"]),
    ("a phone: the core and nothing said", None, "", []),
    ("an office with the whole default, one app asked", None, "real-estate, mail", ["real-estate", "mail"]),
    ("words that are no id", None, "<img src=x>,mail", ["mail"]),
])
def test_what_the_wizard_opens_with(monkeypatch, tmp_path, what, word, asked, opens_with):
    """DGO-3804: the rest of a new office's default waits in its wizard, ticked; what was asked replaces its apps."""
    off = "apps:\n  machine: { enabled: false }\n  drive: { enabled: false }\n  notes: { state: disabled, by: owner }\n"
    (tmp_path / "platform.state.yaml").write_text((f"first_setup: {word}\n" if word else "") + off, encoding="utf-8")
    (tmp_path / "platform.state.default.yaml").write_text(
        "apps:\n  machine: { enabled: true }\n  drive: { enabled: true }\n  notes: { enabled: true }\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "STATE", str(tmp_path / "platform.state.yaml"))
    monkeypatch.setattr(app, "_env_value", lambda name: asked if name == "DGO_SETUP_APPS" else "")
    monkeypatch.setattr(app, "_load_manifests", lambda: [{"id": "machine", "_root": "platform-base"}, {"id": "drive", "_root": "apps"}])
    assert app._setup_asked() == opens_with, what
    monkeypatch.setattr(app, "_office_get", lambda: {})
    for installed in (False, True):
        monkeypatch.setattr(app, "_installed_kept", lambda rec: installed)
        with app.app.test_request_context():
            assert app.api_office_get().get_json().get("asked") == (None if installed else opens_with or None)
