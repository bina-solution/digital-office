"""The agent's app index — `reconcile.render_agent_context()` and the apps a linked office runs (DGO-2822).

An app this office uses through a linked office of the company is in the index too: its state entry
names the office (`linked:`) and that office publishes it in the served plan. Its title says the
office and its endpoint is the link door — never the app's own in-network address, which does not
resolve here. Without it the HP's index had no mail (mail runs on vps1), and Azaria searched the
checkout before he sent one.

Every catalog here is synthetic; nothing is started, and no real app manifest is read.

Run: python -m pytest platform/manager/test_agent_context.py -q
"""
import importlib.util
import json
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("reconcile_mod_agent_context", HERE / "reconcile.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reconcile_mod_agent_context"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load()


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    """Rendered into a temp `.generated/` — never the office it runs on."""
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    yield tmp_path


def _app(tmp_path, aid, *, brief=True, order=100, endpoint=None):
    d = tmp_path / "apps" / aid
    d.mkdir(parents=True)
    if brief:
        (d / "AGENT.md").write_text(f"The {aid} app: ONE command, `./dgo {aid} send`.\n", encoding="utf-8")
    return {"id": aid, "_dir": d, "layer": 3, "title": {"he": f"אפליקציה {aid}"},
            "agent": {"context": "AGENT.md", "order": order} if brief else {},
            "capabilities": [{"name": aid, "type": "service", "interface": f"{aid}.v1",
                              "endpoint": endpoint or f"http://{aid}api:8970", "required_ops": ["send"]}],
            "routing": [{"host": aid, "module": {"alias": f"{aid}view"}}],
            "connections": [{"id": f"{aid}-account"}]}


def _office(office, apps=(), services=(), link_port=None):
    e = {"office": office, "apps": [{"app": a, "alias": al, "port": p} for a, al, p in apps]}
    if services:
        e["services"] = [{"app": a, "alias": al, "port": p} for a, al, p in services]
    if link_port:
        e["link_port"] = link_port
    return e


def _render(tmp_path, cat, order, served, entries):
    rc.render_agent_context(cat, order, served, entries)
    reg = tmp_path / ".generated" / "registry"
    return (reg / "agent-context.md").read_text(encoding="utf-8"), \
        json.loads((reg / "agent-context.json").read_text(encoding="utf-8"))["apps"]


def test_an_app_a_linked_office_runs_is_listed_with_its_office_and_door(tmp_path):
    cat = {"drive": _app(tmp_path, "drive", order=5), "mail": _app(tmp_path, "mail", order=16)}
    served = [_office("vps1", apps=[("mail", "mailview", 8976)], link_port=9003)]
    md, apps = _render(tmp_path, cat, ["drive"], served, {"mail": {"state": "disabled", "linked": "vps1"}})

    assert [a["id"] for a in apps] == ["drive", "mail"]
    mail = apps[1]
    assert mail["title"] == "אפליקציה mail (דרך vps1)"
    assert mail["endpoint"] == "http://mailview.vps1:9003"
    assert mail["linked"] == "vps1"
    assert mail["brief"].startswith("The mail app: ONE command")
    assert "linked" not in apps[0] and apps[0]["endpoint"] == "http://driveapi:8970"

    assert "## אפליקציה mail (דרך vps1) — `mail` (layer 3)" in md
    assert "- runs in the linked office `vps1`, not here: its door from this office → `http://mailview.vps1:9003`" in md
    assert "An app titled «(דרך <office>)» does NOT run here" in md
    assert "2 app(s) with a brief: `drive`, `mail`" in md
    # its own address, UI and secrets are vps1's — never printed as this office's
    section = md.split("## אפליקציה mail")[1]
    assert "http://mailapi:8970" not in section and "/a/mailview/" not in section and "mail-account" not in section
    assert "- capability `mail` · (service, mail.v1) · ops: `send`\n" in section


def test_the_named_office_alone_never_the_first_that_gives_it(tmp_path):
    cat = {"mail": _app(tmp_path, "mail")}
    served = [_office("examplef", apps=[("mail", "mailview", 8976)], link_port=9008),
              _office("vps1", apps=[("mail", "mailview", 8976)], link_port=9003)]
    _, apps = _render(tmp_path, cat, [], served, {"mail": {"linked": "vps1"}})
    assert [(a["id"], a["endpoint"]) for a in apps] == [("mail", "http://mailview.vps1:9003")]


def test_a_link_door_without_a_tile_and_no_link_port_is_the_apps_own_port(tmp_path):
    cat = {"apitools": _app(tmp_path, "apitools")}
    served = [_office("dell", services=[("apitools", "speech", 8987)])]
    _, apps = _render(tmp_path, cat, [], served, {"apitools": {"linked": "dell"}})
    assert apps[0]["endpoint"] == "http://speech.dell:8987"


@pytest.mark.parametrize("entries, served", [
    # the office named gives no door to it: nothing to use here, so nothing is listed
    ({"mail": {"linked": "vps1"}}, [_office("examplef", apps=[("mail", "mailview", 8976)])]),
    # no office named: an office that happens to give it is not this office's (DGO-2111)
    ({"mail": {"state": "disabled"}}, [_office("vps1", apps=[("mail", "mailview", 8976)])]),
    # a name linked_from refuses
    ({"mail": {"linked": "vps_1"}}, [_office("vps_1", apps=[("mail", "mailview", 8976)])]),
])
def test_no_door_from_the_named_office_lists_nothing(tmp_path, entries, served):
    cat = {"mail": _app(tmp_path, "mail")}
    md, apps = _render(tmp_path, cat, [], served, entries)
    assert apps == []
    assert "(דרך" not in md and "0 app(s) with a brief: (none)" in md


def test_an_app_that_runs_here_keeps_its_own_row(tmp_path):
    # apitools on the HP: enabled here, its speech on the Dell — one row, its own address
    cat = {"apitools": _app(tmp_path, "apitools")}
    served = [_office("dell", services=[("apitools", "speech", 8987)], link_port=9004)]
    md, apps = _render(tmp_path, cat, ["apitools"], served, {"apitools": {"state": "enabled", "linked": "dell"}})
    assert [(a["id"], a["endpoint"], a["title"]) for a in apps] == [("apitools", "http://apitoolsapi:8970", "אפליקציה apitools")]
    assert "(דרך" not in md


def test_a_brief_over_the_budget_is_cut_never_a_render_stopped(tmp_path, capsys):
    # DGO-3265: examplex's brief at 6,884 B and knesset-cloud's at 6,514 B froze every render of Examplex and of vps1
    cat = {"big": _app(tmp_path, "big")}
    (cat["big"]["_dir"] / "AGENT.md").write_text("ש" * 4000, encoding="utf-8")      # 8,000 bytes
    errs, _ = rc.validate(cat)
    assert not [e for e in errs if "agent.context" in e], errs
    assert "WARN big: agent.context 'AGENT.md' is 8000 bytes" in capsys.readouterr().err
    md, _ = _render(tmp_path, cat, ["big"], [], {"big": {"state": "enabled"}})
    assert "cut at the 6000-byte budget — the rest is in apps/big/AGENT.md" in md
    run = "ש" * (rc.MAX_BRIEF_BYTES // 2)                     # 2 bytes a letter: exactly the budget's worth
    assert run in md and run + "ש" not in md


def test_a_linked_app_without_a_brief_is_not_listed(tmp_path):
    cat = {"mail": _app(tmp_path, "mail", brief=False)}
    served = [_office("vps1", apps=[("mail", "mailview", 8976)], link_port=9003)]
    _, apps = _render(tmp_path, cat, [], served, {"mail": {"linked": "vps1"}})
    assert apps == []
