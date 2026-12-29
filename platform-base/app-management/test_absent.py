"""An app that is on and of which nothing exists here is said, once, and the notice ends when it is back (DGO-4253).

Run: python -m pytest platform-base/app-management/test_absent.py -q
"""
import importlib.util
import json
import pathlib
import sys
import threading

import pytest

pytest.importorskip("docker")                 # app.py's own; without it the gates run this file in the app's image (G72)

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("appmgmt_absent", HERE / "app.py")
app = importlib.util.module_from_spec(_spec)
sys.modules["appmgmt_absent"] = app
_spec.loader.exec_module(app)

GONE = {"id": "an-app", "name": "קבצים", "name_en": "Files", "enabled": True, "archived": False, "total": 1, "present": 0}


class Centre:
    """The notice centre: what was posted to it, and what it answers."""
    def __init__(self):
        self.code, self.posted = 201, []

    def call(self, method, url, body=None, timeout=60):
        self.posted.append(body)
        return self.code, {}


@pytest.fixture
def centre(tmp_path, monkeypatch):
    c = Centre()
    monkeypatch.setattr(app, "ABSENT", str(tmp_path / "absent.json"))
    monkeypatch.setattr(app, "_JOBS", {})
    monkeypatch.setattr(app, "_call", c.call)
    return c


@pytest.mark.parametrize("what,change,named", [
    ("on, and nothing of it here", {}, True),
    ("its container is stopped: autoheal's to say", {"present": 1}, False),
    ("asleep, or running", {"present": 1, "running": 1}, False),
    ("off", {"enabled": False}, False),
    ("archived", {"archived": True}, False),
    ("stopped by hand", {"hold": {"by": "a person"}}, False),
    ("it owns no container", {"total": 0}, False),
    ("the engine did not answer", {"present": None}, False),
])
def test_which_app_is_absent(centre, what, change, named):
    assert bool(app._absent_rows([{**GONE, **change}])) is named, what


def test_one_that_is_being_brought_up_is_not_absent(centre):
    job = {"finished": threading.Event()}
    app._JOBS["an-app"] = job
    assert not app._absent_rows([GONE])
    job["finished"].set()
    assert app._absent_rows([GONE])


def test_it_is_said_once_after_half_an_hour_and_ended_when_it_is_back(centre):
    look = lambda rows, at: app._absent_due(rows, now=at)
    assert look([GONE], 1000) == [] and look([GONE], 1000 + app.ABSENT_AFTER - 1) == [], "an update takes it away for a moment"
    assert look([GONE], 1000 + app.ABSENT_AFTER) == [("an-app", "absent")]
    assert look([GONE], 9000) == [], "once"
    assert look([{**GONE, "present": 1}], 9600) == [("an-app", "back")]
    first, last = centre.posted
    assert first["level"] == "error" and "קבצים" in first["title"] and "Files" in first["title_en"]
    assert first["source_id"] == last["source_id"] and last["meta"]["state"] == "resolved"
    assert json.loads(pathlib.Path(app.ABSENT).read_text()) == {}, "the next time is an episode of its own"
    look([GONE], 20000)
    look([GONE], 30000)
    assert centre.posted[-1]["source_id"] != first["source_id"]


def test_what_the_notice_centre_did_not_take_is_said_the_next_time(centre):
    look = lambda rows, at: app._absent_due(rows, now=at)
    look([GONE], 0)
    centre.code = 0
    assert look([GONE], 5000) == []
    centre.code = 201
    assert look([GONE], 5600) == [("an-app", "absent")]
    centre.code = 0
    assert look([], 6000) == []
    centre.code = 201
    assert look([], 6600) == [("an-app", "back")]


def test_one_that_came_back_before_it_was_said_leaves_nothing(centre):
    app._absent_due([GONE], now=0)
    assert app._absent_due([], now=600) == [] and centre.posted == []


def test_an_unreadable_file_is_a_fresh_start(centre):
    pathlib.Path(app.ABSENT).write_text("[")
    assert app._absent_due([GONE], now=0) == []
    assert json.loads(pathlib.Path(app.ABSENT).read_text())["an-app"]["since"] == 0
