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
