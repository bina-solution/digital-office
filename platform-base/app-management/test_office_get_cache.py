#!/usr/bin/env python3
"""`_office_get()` runs the compiler once per change of the state file — not once per console entry.

    python3 platform-base/app-management/test_office_get_cache.py        # or: python3 -m pytest …

Measured 2026-12-04 on the HP: /api/office took 1,348–1,803 ms for 31 bytes — `office-get` shells the whole
compiler to read one block of platform.state.yaml, and the console asked on every entry. The compiler is replaced by a
fake that counts its calls; the state file is a temporary one.
"""
import importlib.util
import pathlib
import sys
import tempfile
import types
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("appmgmt_office_get_cache", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_office_get_cache"] = mod
    spec.loader.exec_module(mod)
    return mod


app = _load()


def _with_state(text):
    d = pathlib.Path(tempfile.mkdtemp(prefix="office-get-"))
    state = d / "platform.state.yaml"
    state.write_text(text)
    app.STATE = str(state)
    app._OFFICE_GET.update(key=None, rec=None, installed=None)
    return state


def _compiler(calls, answer='{"office": "hp", "installed": true}'):
    def run(cmd, **kw):
        calls.append(cmd[2] if len(cmd) > 2 else cmd)
        return types.SimpleNamespace(returncode=0, stdout=answer if "office-get" in cmd else "", stderr="")
    return run


def test_the_compiler_runs_once_until_the_state_file_changes():
    state = _with_state("office: {}\n")
    calls = []
    with mock.patch.object(app.subprocess, "run", side_effect=_compiler(calls)):
        for _ in range(5):
            assert app._office_get()["installed"] is True
        assert calls.count("office-get") == 1, calls
        state.write_text("office: {name: changed}\n")      # another size: another answer
        app._office_get()
        assert calls.count("office-get") == 2, calls


def test_a_write_through_office_set_is_read_back_at_once():
    _with_state("office: {}\n")
    calls = []
    with mock.patch.object(app.subprocess, "run", side_effect=_compiler(calls)):
        app._office_get()
        ok, errs = app._office_set({"name": "x"})
        assert ok, errs
        app._office_get()                                  # even inside the same mtime tick
        assert calls.count("office-get") == 2, calls


def test_a_caller_cannot_change_the_kept_answer():
    _with_state("office: {}\n")
    with mock.patch.object(app.subprocess, "run", side_effect=_compiler([])):
        rec = app._office_get()
        rec["installed"] = False
        assert app._office_get()["installed"] is True


def test_a_failing_compiler_is_not_kept():
    _with_state("office: {}\n")
    bad = types.SimpleNamespace(returncode=1, stdout="", stderr="office-get failed")
    with mock.patch.object(app.subprocess, "run", return_value=bad):
        try:
            app._office_get()
            raise AssertionError("a failing compiler must raise")
        except RuntimeError:
            pass
    assert app._OFFICE_GET["key"] is None


def test_installed_is_worked_out_once_per_state_file():
    # msg 3059 (2026-12-05): an office with no wizard signature is «installed» by its enabled apps, and reading every
    # app.json for it cost 449–731 ms on every ask after the record itself was cached
    state = _with_state("office: {}\n")
    calls, asked = [], []
    with mock.patch.object(app.subprocess, "run", side_effect=_compiler(calls, '{"office": "hp"}')), \
            mock.patch.object(app, "_office_installed", side_effect=lambda rec: asked.append(1) or True):
        for _ in range(4):
            assert app._installed_kept(app._office_get()) is True
        assert len(asked) == 1, asked
        state.write_text("office: {name: changed}\napps: {}\n")      # an app switched on writes the state file
        app._installed_kept(app._office_get())
        assert len(asked) == 2, asked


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
