"""The room an office says it has is its physical drive's, not its virtual disk's (DGO-4813).

An office under WSL read 801 GB free from inside its virtual disk while the C: that holds it had 4.8, and an app was
admitted by the first number. The drive's own figure is Windows' report in data/power/host.json.

Run: python -m pytest platform-base/app-management/test_room_disk.py -q
"""
import importlib.util
import json
import pathlib
import sys
import time

import pytest

HERE = pathlib.Path(__file__).resolve().parent
GB = 10 ** 9


@pytest.fixture()
def app(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("appmgmt_room", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_room"] = mod
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "REPO", str(tmp_path))
    monkeypatch.setattr(mod.shutil, "disk_usage", lambda p: type("U", (), {"free": 801 * GB})())
    (tmp_path / "data" / "power").mkdir(parents=True)
    return mod


def report(app, **over):
    doc = {"updated_at": time.time(), "c_free": 4.8 * GB, "c_total": 510 * GB, "vhdx_path": "C:\\x\\ext4.vhdx", **over}
    pathlib.Path(app.REPO, "data", "power", "host.json").write_text(json.dumps(doc), encoding="utf-8")
    return app._machine_here()["disk"]["available"]


def test_the_drive_below_is_the_room(app):
    assert report(app) == int(4.8 * GB)


def test_a_roomier_drive_changes_nothing(app):
    assert report(app, c_free=900 * GB) == 801 * GB


def test_no_report_an_old_one_or_another_drive_leaves_the_engine_disk(app):
    assert app._machine_here()["disk"]["available"] == 801 * GB
    assert report(app, updated_at=time.time() - 1000) == 801 * GB
    assert report(app, vhdx_path="D:\\x\\ext4.vhdx") == 801 * GB
