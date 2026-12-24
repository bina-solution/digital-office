"""An off part's containers stop only once the app's own service does its work (DGO-4038).

A part may name that service and the env that tells it to (app.json parts[].when_off.answers: n8n, with its queue off).
The apps screen stops the containers of every off part after any change; stopped while n8n still ran in queue mode, its
workers would leave an n8n that takes every automation and runs none.

Run: python -m pytest platform-base/app-management/test_off_parts.py -q
"""
import importlib.util
import pathlib
import sys
import types

import pytest

pytest.importorskip("docker")                 # app.py's own; without it the gates run this file in the app's image (G72)

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("appmgmt_off_parts", HERE / "app.py")
app = importlib.util.module_from_spec(_spec)
sys.modules["appmgmt_off_parts"] = app
_spec.loader.exec_module(app)

N8N = {"id": "n8n", "parts": [
    {"id": "n8n-queue", "services": ["hook", "w1"],
     "when_off": {"answers": {"service": "n8n", "for": "hook", "env": {"MODE": "regular", "LIMIT": "${L:-8}"}}}},
    {"id": "n8n-worker-2", "services": ["w2"]}]}


def _office(monkeypatch, tmp_path, main_env, main_status="running"):
    stopped = []

    def c(name, env=(), status="running"):
        return types.SimpleNamespace(name=name, status=status, attrs={"Config": {"Env": list(env)}},
                                     stop=lambda timeout: stopped.append(name))
    run = {"n8n": c("n8n", main_env, main_status), "hook": c("hook"), "w1": c("w1"), "w2": c("w2")}
    (tmp_path / ".generated").mkdir()
    (tmp_path / ".generated" / "parts.off").write_text("n8n-queue\nn8n-worker-2\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    monkeypatch.setattr(app, "_load_manifests", lambda: [N8N])
    monkeypatch.setattr(app, "_app_containers", lambda svcs: [run[s] for s in svcs])
    return stopped


def test_a_part_waits_for_the_service_that_takes_its_work(monkeypatch, tmp_path):
    stopped = _office(monkeypatch, tmp_path, ["MODE=queue"])
    errs = app._stop_off_parts([])
    assert stopped == ["w2"]
    assert len(errs) == 1 and "n8n-queue is off and still runs" in errs[0] and "dgo apps disable n8n-queue" in errs[0]


@pytest.mark.parametrize("env,status", [(["MODE=regular", "LIMIT=8"], "running"), (["MODE=queue"], "exited")])
def test_it_stops_once_that_service_works_in_its_new_mode_or_is_down(monkeypatch, tmp_path, env, status):
    stopped = _office(monkeypatch, tmp_path, env, status)
    assert app._stop_off_parts([]) == [] and stopped == ["hook", "w1", "w2"]
