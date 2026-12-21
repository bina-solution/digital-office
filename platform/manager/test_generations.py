"""`reconcile.py rollback` restores a generation IN PLACE (EXF-497).

A running container bind-mounts folders of .generated/ (connections, the console, security, dgo-extend and computers
mount .generated/registry), and a bind mount follows the folder it was given. The old rollback deleted every folder of
.generated/ and copied the generation back — new folders, so each of those containers went on reading a deleted one,
empty, while it reported healthy; the credential broker then refused every lease (2026-10-29, 08:45Z). These cases
pin the folders: same inode before and after, contents exactly the generation's.

Run: python -m pytest platform/manager/test_generations.py -q
"""
import importlib.util
import os
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("reconcile_gen_mod", HERE / "reconcile.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reconcile_gen_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load()


@pytest.fixture()
def gen(tmp_path, monkeypatch):
    g = tmp_path / ".generated"
    (g / "registry").mkdir(parents=True)
    (g / "registry" / "office.apps.json").write_text('{"apps": ["a"]}\n')
    (g / "registry" / "console.modules.yaml").write_text("- id: recorder\n  icon: mic\n")
    (g / "compose.yml").write_text("include:\n- compose.yml\n")
    monkeypatch.setattr(rc, "REPO", tmp_path)
    monkeypatch.setattr(rc, "GEN", g)
    monkeypatch.setattr(rc, "GENS", g / "generations")
    return g


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and "generations" not in p.relative_to(root).parts}


def test_rollback_keeps_the_mounted_folder(gen):
    before = snapshot(gen)
    gid = rc.archive_generation()
    reg_inode = os.stat(gen / "registry").st_ino
    # what a render does next: a file changes, one appears, one goes, a new folder appears
    (gen / "registry" / "office.apps.json").write_text('{"apps": ["a", "b"]}\n')
    (gen / "registry" / "new.json").write_text("{}\n")
    (gen / "registry" / "console.modules.yaml").unlink()
    (gen / "overlays").mkdir()
    (gen / "overlays" / "x.yml").write_text("x: 1\n")
    rc.restore_generation(gid)
    assert os.stat(gen / "registry").st_ino == reg_inode, "the registry folder was replaced: mounts would go blind"
    assert snapshot(gen) == before, "the restore is not exactly the generation"
    assert not (gen / "overlays").exists()


def test_rollback_writes_files_in_place(gen):
    gid = rc.archive_generation()
    f = gen / "registry" / "office.apps.json"
    ino = os.stat(f).st_ino
    f.write_text('{"apps": []}\n')
    rc.restore_generation(gid)
    assert os.stat(f).st_ino == ino and f.read_text() == '{"apps": ["a"]}\n'


def test_rollback_leaves_an_unchanged_file_alone(gen):
    gid = rc.archive_generation()
    f = gen / "compose.yml"
    os.utime(f, (1_000_000_000, 1_000_000_000))
    rc.restore_generation(gid)
    assert os.stat(f).st_mtime == 1_000_000_000, "an identical file was rewritten (watchers would fire)"


def test_rollback_keeps_the_generations_and_archives_the_state_it_leaves(gen):
    gid = rc.archive_generation()
    (gen / "registry" / "office.apps.json").write_text('{"apps": ["z"]}\n')
    rc.restore_generation(gid)
    gens = sorted(p.name for p in (gen / "generations").iterdir())
    assert gens == [gid, f"{int(gid) + 1:04d}"], gens
    assert (gen / "generations" / gens[-1] / "registry" / "office.apps.json").read_text() == '{"apps": ["z"]}\n'


def test_a_copy_that_dies_leaves_no_generation(gen, monkeypatch):
    """DGO-2617: the copy into a generation died part way (C: returned EIO) and left a numbered folder holding part of
    .generated/, which rollback and the undo hint took as whole. Now nothing numbered is left, nor the staging copy,
    the error still ends the render, and the next archive takes the same number."""
    first = rc.archive_generation()
    real = rc.shutil.copy2

    def dies(src, dst, *a, **kw):
        if pathlib.Path(src).name == "compose.yml":      # a top-level file: copytree binds its own copy2
            raise OSError(5, "Input/output error")
        return real(src, dst, *a, **kw)

    monkeypatch.setattr(rc.shutil, "copy2", dies)
    with pytest.raises(OSError):
        rc.archive_generation()
    assert sorted(p.name for p in (gen / "generations").iterdir()) == [first], "a partial copy was left behind"
    assert [d.name for d in rc._gen_dirs()] == [first]
    monkeypatch.setattr(rc.shutil, "copy2", real)
    nxt = rc.archive_generation()
    assert nxt == f"{int(first) + 1:04d}"
    assert snapshot(gen / "generations" / nxt) == snapshot(gen)


def test_a_staging_copy_a_killed_render_left_is_not_a_generation(gen):
    first = rc.archive_generation()
    left = gen / "generations" / f".{int(first) + 1:04d}.999999.partial"
    (left / "registry").mkdir(parents=True)
    os.utime(left, (1_000_000_000, 1_000_000_000))          # an hour old and more: a killed render's
    assert [d.name for d in rc._gen_dirs()] == [first], "a staging copy was counted as a generation"
    nxt = rc.archive_generation()
    assert nxt == f"{int(first) + 1:04d}" and not left.exists()
    assert sorted(p.name for p in (gen / "generations").iterdir()) == [first, nxt]


def test_a_dead_render_on_this_pid_does_not_stop_the_archive(gen):
    """A container restarts on the same pid: a fresh staging copy under this pid and number is a dead render's."""
    first = rc.archive_generation()
    mine = gen / "generations" / f".{int(first) + 1:04d}.{os.getpid()}.partial"
    (mine / "registry").mkdir(parents=True)
    assert rc.archive_generation() == f"{int(first) + 1:04d}" and not mine.exists()


def test_a_render_beside_this_one_keeps_its_copy_and_its_number(gen, monkeypatch):
    """Renders take no lock: a fresh staging copy is another render's, left alone; a number it took meanwhile makes
    this archive take the next free one instead of copying into the same folder."""
    first = rc.archive_generation()
    other = gen / "generations" / f".{int(first) + 1:04d}.999998.partial"
    (other / "registry").mkdir(parents=True)
    real = rc.shutil.copy2

    def beside(src, dst, *a, **kw):           # the other render finishes its rename while this one copies
        taken = gen / "generations" / f"{int(first) + 1:04d}"
        if not taken.exists():
            (taken / "registry").mkdir(parents=True)
        return real(src, dst, *a, **kw)

    monkeypatch.setattr(rc.shutil, "copy2", beside)
    nxt = rc.archive_generation()
    assert nxt == f"{int(first) + 2:04d}", nxt
    assert other.exists(), "another render's fresh staging copy was swept"
    assert snapshot(gen / "generations" / nxt) == snapshot(gen)


def test_a_file_and_a_folder_may_swap(gen):
    gid = rc.archive_generation()
    (gen / "compose.yml").unlink()
    (gen / "compose.yml").mkdir()
    (gen / "registry" / "office.apps.json").unlink()
    (gen / "registry" / "office.apps.json").mkdir()
    rc.restore_generation(gid)
    assert (gen / "compose.yml").is_file() and (gen / "registry" / "office.apps.json").is_file()
