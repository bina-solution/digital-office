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
    """Rendered into a temp `.generated/`, from a temp REPO and `.env` — never the office it runs on: the index
    says which office it is (DGO-3636), so a test that read this machine's herd file would test the machine."""
    monkeypatch.setattr(rc, "REPO", tmp_path)
    monkeypatch.setattr(rc, "ENVFILE", tmp_path / ".env")
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    rc.guard_envfile()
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


# ── where the agent runs (DGO-3636, msg 5735: «המחשב הלבן זה המחשב שאתה רץ עליו») ──────────────────────────────
# Asked about «המחשב הלבן», Azaria did not know it is the machine it runs on: the index said what is installed and never
# where. It now says which office this is and every name people call it, from .env and apps/computers/herd.yaml.

HERD = """herd: Bina Solutions
offices:
  white-laptop:
    aliases: [hp-laptop, hp, white]
    label: {he: המחשב הלבן, en: HP}
    role: {he: x, en: x}
  vps1:
    label: vps1
clients:
  hp-laptop:
    label: a client of the same name, never this office
"""


def _where(tmp_path, env, herd=HERD):
    (tmp_path / "apps" / "computers").mkdir(parents=True, exist_ok=True)
    p = tmp_path / "apps" / "computers" / "herd.yaml"
    if isinstance(herd, bytes):
        p.write_bytes(herd)
    elif herd is not None:
        p.write_text(herd, encoding="utf-8")
    rc.envfile_write(env)
    rc.render_agent_context({}, [], [], {})
    reg = tmp_path / ".generated" / "registry"
    md = (reg / "agent-context.md").read_text(encoding="utf-8")
    return md, json.loads((reg / "agent-context.json").read_text(encoding="utf-8"))["where"]


def test_the_index_says_which_office_and_machine_it_runs_on(tmp_path):
    # the office still declares its old id, an alias of the herd's `white-laptop` — matched in any case
    md, where = _where(tmp_path, "DEPLOYMENT_NAME=bina\nDGO_OFFICE_ID= HP-Laptop \n")
    section = ("## איפה אתה רץ — where you run\n\n"
               "- This office's herd id is `HP-Laptop` (`DGO_OFFICE_ID` in .env): the herd's office `white-laptop`"
               " in apps/computers/herd.yaml, named «המחשב הלבן» (HP).\n"
               "- The names people call this machine: המחשב הלבן · HP · white-laptop · hp-laptop · hp · white —"
               " whoever says one of them means the machine you run on.\n")
    assert "0 app(s) with a brief: (none)\n\n" + section in md
    assert md.endswith(section)
    assert where == {"office": "HP-Laptop", "herd_office": "white-laptop",
                     "names": ["המחשב הלבן", "HP", "white-laptop", "hp-laptop", "hp", "white"],
                     "text": section.rstrip("\n")}


def test_a_label_that_is_one_word_is_its_one_name(tmp_path):
    _, where = _where(tmp_path, "DGO_OFFICE_ID=vps1\nDGO_HERD=bina solutions\n")   # its own herd, in another case
    assert where["herd_office"] == "vps1" and where["names"] == ["vps1"]
    assert "the herd's office `vps1` in apps/computers/herd.yaml, named «vps1».\n" in where["text"]


def test_an_office_of_another_herd_is_none_of_these_whatever_it_is_called(tmp_path):
    # herd_enable_guard's rule: the WireGuard key is in dgo-extend's volume, so an office that declares another herd
    # is someone else's even when its id is one of ours (the public release ships this file)
    md, where = _where(tmp_path, "DGO_OFFICE_ID=hp-laptop\nDGO_HERD=Someone Else\n")
    assert where["herd_office"] is None and where["names"] == []
    assert ("- This office's herd id is `hp-laptop` (`DGO_OFFICE_ID` in .env), and it declares the herd «Someone Else»"
            " (`DGO_HERD`), not apps/computers/herd.yaml's «Bina Solutions»: it is none of that file's offices, so no"
            " other name for this machine is known here.") in md
    assert "המחשב הלבן" not in md


def test_case_is_folded_for_ascii_letters_alone(tmp_path):
    # str.lower() makes a final Σ ς and Go's ToLower never does: only A–Z is folded, so both twins say the same
    herd = "herd: ΟΔΟΣ\noffices:\n  vps1: {label: vps1}\n"
    _, where = _where(tmp_path, "DGO_OFFICE_ID=VPS1\nDGO_HERD=οδοσ\n", herd=herd)
    assert where["herd_office"] is None and "declares the herd «οδοσ» (`DGO_HERD`), not" in where["text"]
    _, where = _where(tmp_path, "DGO_OFFICE_ID=VPS1\nDGO_HERD=ΟΔΟΣ\n", herd=herd)
    assert where["herd_office"] == "vps1"


def test_an_office_with_no_id_is_told_so_never_a_guess(tmp_path):
    md, where = _where(tmp_path, "DEPLOYMENT_NAME=bina\n")
    assert where == {"office": "", "herd_office": None, "names": [],
                     "text": "## איפה אתה רץ — where you run\n\n- This office declares no herd id (`DGO_OFFICE_ID` in"
                             " .env is empty), so which machine you run on is not known here — do not guess it."}
    assert md.endswith(where["text"] + "\n")


# each file names hp-laptop, and is refused or skipped for one fault elsewhere: a reader that let the fault pass
# would find the office (the control below finds it in the same file without the fault)
OURS = "offices:\n  white-laptop: {aliases: [hp-laptop]}\n"


@pytest.mark.parametrize("herd", [None, OURS + "clients: [x\n", (OURS + "# \xff\n").encode("latin-1"),
                                  "- " + OURS.replace("\n", "\n  "),
                                  "offices:\n  7: {aliases: [hp-laptop]}\n  Bad_Id: {aliases: [hp-laptop]}\n"
                                  "  listed: [hp-laptop]\n"])
def test_a_herd_file_that_names_no_such_office_names_nothing(tmp_path, herd):
    _, where = _where(tmp_path, "DGO_OFFICE_ID=hp-laptop\n", herd=herd)
    assert where["office"] == "hp-laptop" and where["herd_office"] is None and where["names"] == []
    assert "It is not one of the herd's offices" in where["text"]


def test_the_same_file_without_its_fault_names_the_office(tmp_path):
    _, where = _where(tmp_path, "DGO_OFFICE_ID=hp-laptop\n", herd=OURS + "clients: [x]\n")
    assert where["herd_office"] == "white-laptop" and where["names"] == ["white-laptop", "hp-laptop"]
    assert "the herd's office `white-laptop` in apps/computers/herd.yaml.\n" in where["text"]   # no label: no name
