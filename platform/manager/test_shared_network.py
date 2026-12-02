#!/usr/bin/env python3
"""An office beside another stack on one engine names its shared network — DGO-2368.

Every service of an office joins `traefik-network`. That is the network's KEY in every compose file and,
by default, its docker NAME. On a server that already runs somebody's older stack the name is taken: a
`traefik-network` is there, holding that stack's containers under the very aliases the office's own
services answer to (redis, n8n, portainer…). An office that joined it would resolve half its names to
the other stack, with no error anywhere. So the office is told another name — `.env`
`BBOX_SHARED_NETWORK` — and the compiler is the ONE place that name is read, checked and written:

  * the value is taken as written and is a plain docker network name or the render stops — and a line
    that means to name it but is not read as an assignment stops it too, never "no name";
  * `.generated/shared-network.override.yml` carries the name itself (never a reference compose would
    resolve again with a reader of its own) and, for every compiled service, the label that tells the
    edge which of the container's addresses to dial;
  * `compose_files()` WRITES that file each time it is asked, from .env and the services compiled at
    that moment, and lists it right after the compiled file — so a .env edited with no render after it,
    a rollback, or an app's service added or removed cannot leave an overlay that says something else;
  * where the name cannot be given, compose is handed a file that does not exist, named for the reason;
  * an office that is told nothing renders no such file and its -f list is what it always was;
  * ONE reader for a shell (scripts/shared-network; lib.sh's `shared_network` calls it) and one for Python on
    the host (scripts/shared_network.py) read the name from the written file, never from .env, and answer the
    same table — a file that is there with no name in it is a refusal, never the default;
  * NO compose file of the repo gives the network a name itself. Compose refuses an INCLUDED network
    whose definition differs from another included file's («networks.traefik-network conflicts with
    imported resource», measured on Compose 2.38.2, 2026-11-24), so one app file with its own `name:`
    would stop `dc` on every office — while a top-level overlay over uniform includes is accepted by
    that Compose and by 5.3.1 alike.

What no test here holds, because it takes compose itself: that a label given as a map in the overlay
wins over the same label in an app's list, and that a top-level `name:` is accepted over includes. Both
were measured on the real project with `docker compose config` (2026-11-25, Compose 5.3.1; the second
on 2.38.2 as well).

    python3 -m pytest platform/manager/test_shared_network.py -q
"""
import importlib
import importlib.util
import os
import pathlib
import re
import shutil
import subprocess

import pytest
import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("reconcile_shared_network", REPO / "platform/manager/reconcile.py")
rec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rec)

OVERLAY = ".generated/shared-network.override.yml"
BOM = chr(0xFEFF)


def _env(tmp_path, monkeypatch, text):
    """This test's own .env: the reader under test reads the file, as it does on an office."""
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8", newline="\n")
    monkeypatch.setattr(rec, "ENVFILE", env)


def _named(tmp_path, monkeypatch, name="office-net"):
    _env(tmp_path, monkeypatch, f"BUSINESS_NAME=x\nBBOX_SHARED_NETWORK={name}\n")


def _tree(tmp_path, monkeypatch, services=("alpha", "beta")):
    gen = tmp_path / ".generated"
    gen.mkdir()
    monkeypatch.setattr(rec, "REPO", tmp_path)
    monkeypatch.setattr(rec, "GEN", gen)
    monkeypatch.setattr(rec, "ENVFILE", tmp_path / ".env")          # none yet: an office told nothing
    (gen / "compose.yml").write_text("include:\n- compose.yml\n", encoding="utf-8")
    (gen / "routing.override.yml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.setattr(rec, "_compiled_services", lambda: set(services))
    return gen


def _overlay(gen):
    return yaml.safe_load((gen / "shared-network.override.yml").read_text(encoding="utf-8"))


# ── the name ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["", "BUSINESS_NAME=x\n", "BBOX_SHARED_NETWORK=\n", "BBOX_SHARED_NETWORK=traefik-network\n",
                                  "# BBOX_SHARED_NETWORK=office-net\n", "NOTE=see BBOX_SHARED_NETWORK = in the docs\n"])
def test_an_office_told_nothing_has_no_name(tmp_path, monkeypatch, text):
    _env(tmp_path, monkeypatch, text)
    assert rec.shared_network_name() == ""


def test_no_env_file_is_no_name(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "ENVFILE", tmp_path / "no-such-env")
    assert rec.shared_network_name() == ""


@pytest.mark.parametrize("name", ["office-net", "Office_b.net-1", "9lives", "123"])
def test_a_name_docker_takes_is_the_name(tmp_path, monkeypatch, name):
    _named(tmp_path, monkeypatch, name)
    assert rec.shared_network_name() == name


def test_the_last_line_wins_and_quotes_and_line_ends_are_dropped(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_bytes(b'A=1\nBBOX_SHARED_NETWORK=first\nBBOX_SHARED_NETWORK="office-net"   \r\n')
    monkeypatch.setattr(rec, "ENVFILE", env)
    assert rec.shared_network_name() == "office-net"


@pytest.mark.parametrize("bad", [
    "-leading", ".leading", "two words", '" padded "', "a/b", "a:b", "$(id)",
    "${OFFICE_NET}", "${NOT_SET:-traefik-network}",     # a reference: compose would resolve it its own way
    "office-net # beside the old stack",                # a comment after it
    "bridge", "host", "none",                           # docker's own
])
def test_a_value_that_is_no_name_stops_the_render(tmp_path, monkeypatch, bad):
    _env(tmp_path, monkeypatch, f"OFFICE_NET=office-net\nBBOX_SHARED_NETWORK={bad}\n")
    with pytest.raises(SystemExit) as stop:
        rec.shared_network_name()
    assert "BBOX_SHARED_NETWORK=" in str(stop.value) and "is not a docker network name" in str(stop.value)


@pytest.mark.parametrize("line", [
    "export BBOX_SHARED_NETWORK=office-net",      # compose's reader takes these three; this one does not,
    " BBOX_SHARED_NETWORK=office-net",            # and "no name" would be the other stack's network
    "BBOX_SHARED_NETWORK = office-net",
    BOM + "BBOX_SHARED_NETWORK=office-net",       # a byte-order mark before the first line
])
def test_a_line_that_means_to_name_it_and_is_not_read_stops_the_render(tmp_path, monkeypatch, line):
    _env(tmp_path, monkeypatch, line + "\nBUSINESS_NAME=x\n")
    with pytest.raises(SystemExit) as stop:
        rec.shared_network_name()
    assert "is not read as an assignment" in str(stop.value) and repr(line) in str(stop.value)


# ── the overlay ─────────────────────────────────────────────────────────────────────────────────

def test_no_name_is_no_overlay():
    assert rec.shared_network_overlay("", {"a", "b"}) == ""


def test_the_overlay_names_the_network_and_labels_every_service():
    text = rec.shared_network_overlay("office-net", {"zeta", "alpha", "traefik-deployment"})
    doc = yaml.safe_load(text)
    assert list(doc) == ["networks", "services"]
    assert doc["networks"] == {"traefik-network": {"external": True, "name": "office-net"}}
    assert list(doc["services"]) == ["alpha", "traefik-deployment", "zeta"]
    for body in doc["services"].values():
        # the label and the name, and nothing else: an overlay that set more would have to keep step with the apps
        assert body == {"labels": {"traefik.docker.network": "office-net"},
                        "environment": {"BBOX_SHARED_NETWORK": "office-net"}}
    # the name itself, never a reference compose would resolve again with its own reader
    assert "$" not in text
    assert text.startswith("# GENERATED by platform/manager/reconcile.py")


def test_a_name_of_digits_stays_a_string():
    doc = yaml.safe_load(rec.shared_network_overlay("123", {"a"}))
    assert doc["networks"]["traefik-network"]["name"] == "123"
    assert doc["services"]["a"]["labels"]["traefik.docker.network"] == "123"
    assert doc["services"]["a"]["environment"]["BBOX_SHARED_NETWORK"] == "123"


def test_the_render_writes_it_for_a_named_office_and_removes_it_after(tmp_path, monkeypatch):
    gen = _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)
    assert rec.render_shared_network() is True
    assert _overlay(gen)["services"].keys() == {"alpha", "beta"}

    def unread():
        raise AssertionError("an office with no name must not read the compiled set for this")
    monkeypatch.setattr(rec, "_compiled_services", unread)
    _env(tmp_path, monkeypatch, "BUSINESS_NAME=x\n")
    assert rec.render_shared_network() is False
    assert not (gen / "shared-network.override.yml").exists()
    assert rec._shared_network_listed() is None                 # …nor does the -f list read it


# ── the -f list ─────────────────────────────────────────────────────────────────────────────────

def test_an_office_told_nothing_keeps_its_list(tmp_path, monkeypatch, capsys):
    _tree(tmp_path, monkeypatch)
    assert rec.compose_files() == [".generated/compose.yml", ".generated/routing.override.yml"]
    assert capsys.readouterr().err == ""


def test_the_list_writes_the_overlay_itself_and_lists_it_right_after_the_compiled_file(tmp_path, monkeypatch, capsys):
    """.env edited and no render after it, or a rollback to a generation from before the name: there is
    no overlay on disk — and the office must still not come up on the other stack's network."""
    gen = _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)
    assert not (gen / "shared-network.override.yml").exists()
    assert rec.compose_files() == [".generated/compose.yml", OVERLAY, ".generated/routing.override.yml"]
    doc = _overlay(gen)
    assert doc["networks"]["traefik-network"]["name"] == "office-net"
    assert doc["services"].keys() == {"alpha", "beta"}
    assert capsys.readouterr().err == ""


def test_the_overlay_follows_env_and_the_compiled_services_at_every_call(tmp_path, monkeypatch):
    gen = _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)
    rec.compose_files()
    # an app's service removed by a pull, another added, and no render: an overlay written at render
    # would name a service that is not there — compose then refuses the WHOLE project — and miss the new one
    monkeypatch.setattr(rec, "_compiled_services", lambda: {"alpha", "gamma"})
    rec.compose_files()
    assert _overlay(gen)["services"].keys() == {"alpha", "gamma"}
    _named(tmp_path, monkeypatch, "other-net")                 # the name changed in .env, no render
    rec.compose_files()
    doc = _overlay(gen)
    assert doc["networks"]["traefik-network"]["name"] == "other-net"
    assert {b["labels"]["traefik.docker.network"] for b in doc["services"].values()} == {"other-net"}


def test_unchanged_bytes_are_not_rewritten(tmp_path, monkeypatch):
    gen = _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)
    rec.compose_files()
    before = (gen / "shared-network.override.yml").stat().st_mtime_ns
    os.utime(gen / "shared-network.override.yml", (1_000_000_000, 1_000_000_000))     # a day in 2001
    stamped = (gen / "shared-network.override.yml").stat().st_mtime_ns
    rec.compose_files()
    assert (gen / "shared-network.override.yml").stat().st_mtime_ns == stamped != before


def test_a_value_that_is_no_name_hands_compose_a_file_that_is_not_there(tmp_path, monkeypatch, capsys):
    """Not an exit: scripts/lib.sh compose_args reads this verb's stdout alone, and an exit there is a
    compose with no -f at all — zero services, exit 0. The refusal is IN the list."""
    gen = _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)
    rec.compose_files()                                         # an overlay from when the name was good
    _named(tmp_path, monkeypatch, "${OFFICE_NET}")
    files = rec.compose_files()
    assert files[0] == ".generated/compose.yml" and files[2] == ".generated/routing.override.yml"
    assert files[1] == ".generated/REFUSED-BBOX_SHARED_NETWORK-in-env-is-no-docker-network-name.yml"
    assert not (tmp_path / files[1]).exists() and OVERLAY not in files
    assert "is not a docker network name" in capsys.readouterr().err


def test_compiled_services_that_cannot_be_read_fail_closed(tmp_path, monkeypatch, capsys):
    """The CPU plan and the sign-in overlay fail OPEN on this (no overlay rather than a broken project).
    Here no overlay is the other stack's network, so it is a file that is not there."""
    _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)

    def broken():
        raise yaml.YAMLError("a compose another session is writing")
    monkeypatch.setattr(rec, "_compiled_services", broken)
    assert rec._shared_network_listed() == rec.GEN / "REFUSED-shared-network-services-cannot-be-read-run-reconcile-render.yml"
    err = capsys.readouterr().err
    assert "'office-net'" in err and "cannot be read" in err and "reconcile.py render" in err


def test_an_overlay_that_cannot_be_written_fails_closed(tmp_path, monkeypatch, capsys):
    """.generated/ rendered as root, this verb asked as the office's user, and .env changed since: the
    overlay on disk is not what the office is told now, and it must not be handed to compose either."""
    _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)

    def refused(path, text):
        raise PermissionError(13, "Permission denied", str(path))
    monkeypatch.setattr(rec, "write", refused)
    files = rec.compose_files()
    assert files[1] == ".generated/REFUSED-shared-network-overlay-cannot-be-written-render-again.yml" and OVERLAY not in files
    assert "cannot be written" in capsys.readouterr().err


def test_an_overlay_left_after_the_name_is_gone_is_removed_and_not_listed(tmp_path, monkeypatch, capsys):
    gen = _tree(tmp_path, monkeypatch)
    _named(tmp_path, monkeypatch)
    rec.compose_files()
    _env(tmp_path, monkeypatch, "BUSINESS_NAME=x\n")
    assert rec.compose_files() == [".generated/compose.yml", ".generated/routing.override.yml"]
    assert not (gen / "shared-network.override.yml").exists()    # scripts/lib.sh reads the name from it
    assert capsys.readouterr().err == ""


# ── the shell reads what the compiler wrote ─────────────────────────────────────────────────────

def _shell_function(name):
    text = (REPO / "scripts/lib.sh").read_text(encoding="utf-8")
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.M | re.S)
    assert m, f"scripts/lib.sh defines no {name}()"
    return m.group(0)


def test_the_network_is_made_under_the_name_the_shell_read():
    body = _shell_function("ensure_network")
    assert 'net="$(shared_network)" || return 1' in body          # a refusal stops it; no default of its own
    assert 'docker network inspect "${net}"' in body and 'docker network create "${net}"' in body
    assert "traefik-network" not in body


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash on this machine")
def test_a_refusal_comes_through_lib_sh(tmp_path):
    """lib.sh's `shared_network` is a call of the reader, and passes its refusal on — a wrapper that ended in
    `|| true`, or printed a default, would pass the substring check below and fail here."""
    env = {"PATH": os.environ.get("PATH", ""), "REPO_ROOT": tmp_path.as_posix()}
    if subprocess.run(["bash", "-c", '[ -d "${REPO_ROOT}" ]'], env=env).returncode != 0:
        pytest.skip("this machine's bash does not see this machine's paths (a Windows python beside a WSL bash)")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "shared-network").write_bytes((REPO / "scripts/shared-network").read_bytes())
    _write_case(tmp_path, 'networks:\n  traefik-network:\n    name: "two words"\n')
    fn = _shell_function("shared_network")
    out = subprocess.run(["bash", "-c", "set -euo pipefail\n" + fn + "\nx=\"$(shared_network)\"; echo \"got:$x\""],
                         capture_output=True, text=True, env=env)
    assert out.returncode != 0 and "got:" not in out.stdout, (out.returncode, out.stdout)
    (tmp_path / ".generated" / "shared-network.override.yml").write_text(
        rec.shared_network_overlay("office-net", {"a"}), encoding="utf-8", newline="\n")
    out = subprocess.run(["bash", "-c", "set -euo pipefail\n" + fn + "\nshared_network"], capture_output=True, text=True, env=env)
    assert (out.returncode, out.stdout) == (0, "office-net"), (out.returncode, out.stdout, out.stderr)


def test_lib_sh_has_no_reader_of_its_own():
    """One reader for the shell: lib.sh's `shared_network` calls scripts/shared-network and holds no name itself."""
    body = _shell_function("shared_network")
    assert 'scripts/shared-network' in body and "traefik-network" not in body and "sed" not in body


#: A case of the table that writes `.generated` as a regular FILE (a broken checkout): no overlay can be there.
FILE_NOT_DIR = object()


def _write_case(root, written):
    if written is FILE_NOT_DIR:
        (root / ".generated").write_text("not a directory", encoding="utf-8")
    elif written is not None:
        (root / ".generated").mkdir()
        (root / ".generated" / "shared-network.override.yml").write_bytes(written.encode("utf-8"))


def _overlay_cases(gen):
    """(what is written, what a reader must answer: a name, or None for «refused») — every reader, the same table."""
    good = rec.shared_network_overlay("Office_b.net-1", {"a"})
    return [
        (None, "traefik-network"),                                     # nothing written: the default
        (good, "Office_b.net-1"),                                      # exactly what the compiler wrote
        (good.replace("\n", "\r\n"), "Office_b.net-1"),               # CRLF line ends
        ('networks:\n  traefik-network:\n    name: "two words"\n', None),   # not the compiler's line
        ("services: {}\n", None),                                     # no name at all
        (FILE_NOT_DIR, "traefik-network"),                             # .generated is a file: nothing rendered
    ]


@pytest.mark.parametrize("case", range(len(_overlay_cases(None))))
def test_the_python_reader_answers_the_table(tmp_path, monkeypatch, case):
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    shared_network = importlib.import_module("shared_network")
    written, want = _overlay_cases(None)[case]
    _write_case(tmp_path, written)
    if want is None:
        with pytest.raises(ValueError):
            shared_network.office_network(tmp_path)
    else:
        assert shared_network.office_network(tmp_path) == want


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash on this machine")
def test_the_shell_reader_answers_the_same_table(tmp_path):
    env = {"PATH": os.environ.get("PATH", "")}
    if subprocess.run(["bash", "-c", f'[ -d "{tmp_path.as_posix()}" ] && [ -f "{(REPO / "scripts/shared-network").as_posix()}" ]'],
                      env=env).returncode != 0:
        pytest.skip("this machine's bash does not see this machine's paths (a Windows python beside a WSL bash)")
    for n, (written, want) in enumerate(_overlay_cases(None)):
        root = tmp_path / f"office{n}"
        root.mkdir()
        _write_case(root, written)
        out = subprocess.run(["bash", (REPO / "scripts/shared-network").as_posix(), root.as_posix()],
                             capture_output=True, text=True, env=env)
        if want is None:   # refused: never the default
            assert out.returncode == 1 and out.stdout == "" and "gives the shared network no name" in out.stderr, written
        else:
            assert (out.returncode, out.stdout) == (0, want), written


# ── every file declares the network the same way ────────────────────────────────────────────────

#: Folders that hold no compose file of the stack: other checkouts, rendered output, retired code, data.
_NOT_THE_STACK = {".git", ".generated", ".github", ".claude", "legacy", "node_modules", "data", "ci-artifacts"}


def _compose_candidates():
    """Every YAML file of the checkout that could be a compose file: the tracked ones, or — where this
    tree is not a git checkout (an unpacked copy) — the ones on disk outside the folders above."""
    try:
        out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--", "*.yml", "*.yaml"],
                             capture_output=True, check=True).stdout.decode("utf-8")
        found = [p for p in out.split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        found = []
    if not found:
        found = [p.relative_to(REPO).as_posix() for ext in ("*.yml", "*.yaml") for p in REPO.rglob(ext)]
    return [p for p in found if not _NOT_THE_STACK.intersection(p.split("/")[:-1])]


def test_no_compose_file_names_the_shared_network_itself():
    """The overlay works BECAUSE every file declares the network the same way. A file that adds its own
    `name:` (or anything else) is a different definition, and an older Compose then refuses the project.
    And a network under ANOTHER key that is given the docker name `traefik-network` puts its services on
    the other stack's network whatever the office is told."""
    declaring, differing = 0, []
    for rel in _compose_candidates():
        try:
            doc = yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError, OSError):
            continue                      # not a document this rule can read: not a compose file of the stack
        nets = doc.get("networks") if isinstance(doc, dict) else None
        if not isinstance(nets, dict):
            continue
        if rec.SHARED_NETWORK in nets:
            declaring += 1
            if nets[rec.SHARED_NETWORK] != {"external": True}:
                differing.append(f"{rel}: {nets[rec.SHARED_NETWORK]!r}")
        for key, body in nets.items():
            if key != rec.SHARED_NETWORK and isinstance(body, dict) and body.get("name") == rec.SHARED_NETWORK:
                differing.append(f"{rel}: the network {key!r} is given the docker name {rec.SHARED_NETWORK!r}")
    # the scan saw the stack (the root file and the apps'), not an empty listing
    assert declaring >= 40, f"only {declaring} files declare {rec.SHARED_NETWORK}: the listing is blind"
    assert not differing, ("these files declare the shared network differently from the rest — give the "
                           "name in .env (BBOX_SHARED_NETWORK), never in a file:\n  " + "\n  ".join(differing))
