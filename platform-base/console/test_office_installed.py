"""The console asks the control plane whether the office is installed once — not on every entry.

    python3 platform-base/console/test_office_installed.py        # or: python3 -m pytest …

Measured 2026-12-04 on the HP: the home's first byte took 1,538 ms. `_first_run()` asked app-management's
/api/office again whenever its 10 s memory had passed, and app-management answers by shelling the whole compiler
(1.35–1.8 s). An office the plane once called installed is installed for good in this process.
"""
import pathlib
import types
from unittest import mock

MODULE_PATH = pathlib.Path(__file__).with_name("app.py")
app = types.ModuleType("console_app_office_installed")
app.__file__ = str(MODULE_PATH)
exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), app.__dict__)


class _R:
    def __init__(self, rec):
        self.ok = True
        self._rec = rec

    def json(self):
        return self._rec


def _reset():
    app._OFFICE.update(at=0.0, asked=False, rec=None, installed=False)


def test_an_installed_office_is_asked_once():
    _reset()
    with mock.patch.object(app.requests, "get", return_value=_R({"office": "hp", "installed": True})) as get:
        assert app._first_run() is False
        for _ in range(5):
            app._OFFICE["at"] = 0.0                 # the 10 s memory long gone
            assert app._first_run() is False
    assert get.call_count == 1, f"the plane was asked {get.call_count} times"


def test_a_fresh_office_is_asked_every_time():
    _reset()
    with mock.patch.object(app.requests, "get", return_value=_R({"office": "x", "installed": False})) as get:
        assert app._first_run() is True
        assert app._first_run() is True
    assert get.call_count >= 2                      # the wizard's own visitor always reads the plane


def test_the_wizards_last_step_is_seen_at_once_and_then_kept():
    _reset()
    answers = [_R({"installed": False}), _R({"installed": False}), _R({"installed": True})]
    with mock.patch.object(app.requests, "get", side_effect=answers + [_R({"installed": True})] * 5) as get:
        assert app._first_run() is True
        assert app._first_run() is False            # the record the last step just wrote
        n = get.call_count
        app._OFFICE["at"] = 0.0
        assert app._first_run() is False
        assert get.call_count == n


def test_a_plane_that_cannot_be_asked_is_not_a_fresh_office_and_teaches_nothing():
    _reset()
    with mock.patch.object(app.requests, "get", side_effect=app.requests.ConnectionError("restarting")):
        assert app._first_run() is False
    assert app._OFFICE["installed"] is False        # asked again on the next entry


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    raise SystemExit(1 if failed else 0)
