#!/usr/bin/env python3
"""test_deployment_archive_in_place — the nightly backup's export leaves the files where they lie, and a restore of
its snapshot reads them there (FILES IN PLACE, scripts/deployment-archive.py; C14, DGO-2623).

    python3 scripts/test_deployment_archive_in_place.py
    ARCHIVER_BEFORE=<the archiver before the change> python3 …   # also: without the option, byte for byte as before

Measured on vps1 2026-11-28: the nightly run staged the whole office as `tar czf` tarballs — about 15 GB against
9.7 GB free (data/meet/recordings 7.4 GB of mp4, n8n's .n8n/storage 3.6 GB, the apitools_asr_data cache 3.4 GB) —
and a gzip stream is uploaded whole every night. Held here, with the REAL cmd_export and cmd_import on a temp
checkout, docker faked (no engine, nothing of the office read):

  - an in-place volume and folder are recorded (source, fixed place), never tarred;
  - a cache volume (data.cache) is left out, and named as left out;
  - a hook's dump is staged, its SKIPVOL honoured (its volume, and its folder inside a bind above, are not read), its
    FACTs kept, and the hook is told (ARCHIVE_FILES_IN_PLACE);
  - the option refuses what it cannot be (one app, a quiesce, a resume of the other kind);
  - a restore of the snapshot — the archive at backup/office, the stores at backup/files — reads each in-place
    directory where it would unpack a tarball, a volume emptied first, and the FACTs diff decides;
  - without the option, the export is what it was: the same tars, the same manifest, nothing told to a hook.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SRC = pathlib.Path(os.environ.get("ARCHIVER_PATH") or HERE / "deployment-archive.py")
BEFORE = os.environ.get("ARCHIVER_BEFORE") or ""
FAIL: list[str] = []
PASSED: list[str] = []


def check(name, cond, detail=""):
    (PASSED if cond else FAIL).append(name if cond else f"{name}: {detail}")


def load(path=SRC):
    spec = importlib.util.spec_from_file_location(f"archiver_{abs(hash(str(path)))}", path)
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    return A


APPS = {
    # files at rest, no hook: a volume and a folder
    "rec": {"volumes": ["rec_vol"], "paths": ["data/rec/files"]},
    # a cache and a store
    "asr": {"volumes": ["asr_cache", "asr_keep"], "cache": ["asr_cache"]},
    # a live database: its hook dumps it and claims its volume
    "db": {"volumes": ["db_data"]},
    # a home beside its database folder (data/home/db, moved from home_db): the hook claims home_db
    "home": {"paths": ["data/home", "data/home/db"], "moved_from": {"data/home/db": "home_db"}},
    # installed, not enabled: its data is kept
    "old": {"volumes": ["old_vol"]},
}
HOOKED = {"db": {"artifacts": ["db.dump"], "facts": {"rows": "3"}, "skipvols": ["db_data"]},
          "home": {"artifacts": [], "facts": {"homes": "1"}, "skipvols": ["home_db"]}}


def checkout(prefix):
    repo = pathlib.Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    for aid, data in APPS.items():
        d = repo / "apps" / aid
        (d / "hooks").mkdir(parents=True)
        (d / "app.json").write_text(json.dumps({"id": aid, "compose": "docker-compose.yml", "data": data}),
                                    encoding="utf-8")
        if aid in HOOKED:
            (d / "hooks" / "backup").write_text("#!/bin/sh\n", encoding="utf-8")
            (d / "hooks" / "restore").write_text("#!/bin/sh\n", encoding="utf-8")
    for rel, body in (("data/rec/files/meeting.mp4", b"mp4" * 100), ("data/home/config", b"cfg"),
                      ("data/home/db/PG_VERSION", b"17")):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_bytes(body)
    return repo


def office_cfg(repo):
    binds = ["data/rec/files", "data/home", "data/home/db"]
    return {"services": {f"s{i}": {"volumes": [{"type": "bind", "source": str(repo / b)}]} for i, b in enumerate(binds)}}


def export(A, repo, out, **opts):
    """The REAL cmd_export of the whole office: (exit, manifest, volumes tarred, folders tarred, what each hook saw of
    ARCHIVE_FILES_IN_PLACE, what it said)."""
    A.REPO = repo
    A.read_env = lambda key, default="": "acme" if key == "DEPLOYMENT_NAME" else default
    A.project_name = lambda: "acme"
    A.engine_id = lambda: "engine"
    A._assert_gitignored = lambda p: None
    A.tracked_paths = lambda: set()                     # the temp checkout is no git repository: nothing is tracked
    A.enabled_apps = lambda: [("apps", a) for a in ("rec", "asr", "db", "home")]
    A.installed_apps = lambda: [("apps", a) for a in APPS]
    A.compose_config = lambda: office_cfg(repo)
    A._volume_exists = lambda v: True
    A.engine_volumes = lambda: []
    A.sh = lambda argv, env=None: (_ for _ in ()).throw(AssertionError(f"docker was asked: {argv}"))
    vols, folders, told, said = [], {}, {}, []

    def hook(path, args):
        aid = path.parent.parent.name
        told[aid] = A.docker_env().get("ARCHIVE_FILES_IN_PLACE")
        for rel in HOOKED[aid]["artifacts"]:
            (pathlib.Path(args[0]) / rel).write_bytes(b"PGDMP" + aid.encode())
        return json.loads(json.dumps(HOOKED[aid]))

    def tar_volume(vol, part, exclude=()):
        vols.append(vol)
        pathlib.Path(part).write_bytes(vol.encode())

    def tar_dir(src, part, exclude=()):
        folders[pathlib.Path(src).relative_to(repo).as_posix()] = list(exclude)
        pathlib.Path(part).write_bytes(b"x")
    A._run_hook, A._tar_volume, A._tar_dir_as_root = hook, tar_volume, tar_dir
    A.say = said.append
    ns = argparse.Namespace(out=str(out), mode="full", force=False, quiesce=False, app=None, **opts)
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            rc = A.cmd_export(ns)
        except SystemExit as e:
            rc = f"SystemExit: {e}"
    mp = out / "manifest.json"
    man = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    return rc, man, vols, folders, told, said


def test_in_place_export():
    A = load()
    repo = checkout("inplace-")
    out = repo.parent / (repo.name + "-staging")
    os.environ.pop("ARCHIVE_FILES_IN_PLACE", None)
    rc, man, vols, folders, told, said = export(A, repo, out, files_in_place=True)
    arts = man.get("artifacts") or {}
    check("the in-place export runs to its end", rc == 0, f"{rc} {said[-4:]}")
    check("no volume and no folder is tarred", vols == [] and folders == {}, f"{vols} {folders}")
    v = arts.get("volumes/rec_vol.in-place") or {}
    check("an in-place volume: its source and its fixed place",
          (v.get("kind"), v.get("of"), v.get("source"), v.get("place"), v.get("app"))
          == ("in-place", "volume", "acme_rec_vol", "files/volumes/rec_vol", "rec"), f"{v}")
    b = arts.get("binds/data__rec__files.in-place") or {}
    check("an in-place folder: its host path and its fixed place",
          (b.get("kind"), b.get("of"), b.get("source"), b.get("place"), b.get("note"), b.get("exclude"))
          == ("in-place", "bind", str(repo / "data/rec/files"), "files/paths/data/rec/files", "data/rec/files", []),
          f"{b}")
    check("nothing in place is a file of the archive", not any((out / r).exists() for r in arts if r.endswith(".in-place")))
    c = arts.get("volumes/asr_cache.CACHE") or {}
    check("a cache volume is left out, and named as left out",
          c.get("kind") == "skipped" and c.get("app") == "asr" and "data.cache" in c.get("note", "")
          and "volumes/asr_cache.in-place" not in arts and "volumes/asr_cache.tar.gz" not in arts, f"{sorted(arts)}")
    check("…while the same app's other volume is in place", "volumes/asr_keep.in-place" in arts, f"{sorted(arts)}")
    d = arts.get("apps/db/db.dump") or {}
    check("a hook's dump is staged as always", d.get("kind") == "app-backup" and (out / "apps/db/db.dump").is_file()
          and d.get("sha256") == hashlib.sha256(b"PGDMPdb").hexdigest(), f"{d}")
    check("its SKIPVOL is honoured: the volume it dumped is neither in place nor tarred",
          (arts.get("volumes/db_data.HANDLED") or {}).get("kind") == "skipped" and "volumes/db_data.in-place" not in arts,
          f"{sorted(arts)}")
    check("its FACTs are kept", (man.get("facts") or {}).get("db") == {"rows": "3"}, f"{man.get('facts')}")
    check("a claimed store's own folder is not read in place",
          "binds/data__home__db.HANDLED" in arts and "binds/data__home__db.in-place" not in arts, f"{sorted(arts)}")
    h = arts.get("binds/data__home.in-place") or {}
    check("…and inside the folder above it, it is excluded (restic's --exclude)", h.get("exclude") == ["db"], f"{h}")
    o = arts.get("volumes/old_vol.in-place") or {}
    check("a disabled app's volume is carried in place too", o.get("of") == "volume-dormant", f"{o}")
    check("each hook is told FILES IN PLACE", told == {"db": "1", "home": "1"}, f"{told}")
    check("the manifest says so", man.get("files_in_place") is True)
    check("only what is staged is counted", man.get("total_bytes") == sum(
        (out / r).stat().st_size for r, e in arts.items() if e["kind"] not in ("skipped", "in-place")),
        f"{man.get('total_bytes')}")
    os.environ.pop("ARCHIVE_FILES_IN_PLACE", None)
    return A, repo, out, man


def test_refusals():
    A = load()
    repo = checkout("inplace-refuse-")
    for opts, why in (({"app": "rec"}, "never of one app"), ({"quiesce": True}, "quiesce")):
        out = pathlib.Path(tempfile.mkdtemp(prefix="inplace-out-"))
        A.REPO = repo
        ns = argparse.Namespace(out=str(out), mode="full", force=False, quiesce=False, app=None, files_in_place=True)
        for k, v in opts.items():
            setattr(ns, k, v)
        A._assert_gitignored = lambda p: None
        A.read_env = lambda key, default="": ""
        try:
            A.cmd_export(ns)
            check(f"--files-in-place with {opts} is refused", False, "it ran")
        except SystemExit as e:
            check(f"--files-in-place with {opts} is refused", why in str(e), str(e))
    # a resume of the other kind: tarballs and in-place entries of one store would restore it twice
    _, _, _, _, _, _ = export(A, repo, repo.parent / (repo.name + "-mix"), files_in_place=True)
    rc, _, vols, _, _, _ = export(load(), repo, repo.parent / (repo.name + "-mix"))
    check("an in-place archive is never resumed without the option", "SystemExit" in str(rc) and vols == [], f"{rc}")
    # argparse: `export --verify DIR --files-in-place` is not an export
    saved = sys.argv
    sys.argv = ["deployment-archive.py", "export", "--verify", "/tmp/x", "--files-in-place"]
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            A.main()
        check("export --verify takes no --files-in-place", False, "it ran")
    except SystemExit as e:
        check("export --verify takes no --files-in-place", e.code == 2, f"{e.code}")
    finally:
        sys.argv = saved


def test_without_the_option_as_before():
    A = load()
    repo = checkout("inplace-before-")
    os.environ["ARCHIVE_FILES_IN_PLACE"] = "1"          # even set by a caller: a person's export tells no hook
    try:
        runs = {}
        for label, opts in (("no attribute", {}), ("False", {"files_in_place": False})):
            out = repo.parent / f"{repo.name}-{label.replace(' ', '-')}"
            runs[label] = export(A, repo, out, **opts)
    finally:
        os.environ.pop("ARCHIVE_FILES_IN_PLACE", None)
    for label, (rc, man, vols, folders, told, said) in runs.items():
        arts = man.get("artifacts") or {}
        check(f"without the option ({label}): it runs", rc == 0, f"{rc} {said[-3:]}")
        check(f"without the option ({label}): every volume is tarred, the cache too",
              sorted(vols) == ["asr_cache", "asr_keep", "old_vol", "rec_vol"], f"{vols}")
        check(f"without the option ({label}): the folders are tarred, the claimed store excluded",
              folders == {"data/rec/files": [], "data/home": ["db"]}, f"{folders}")
        check(f"without the option ({label}): no entry in place, none left out as a cache, no new key",
              not any(r.endswith((".in-place", ".CACHE")) for r in arts) and "files_in_place" not in man,
              f"{sorted(arts)}")
        check(f"without the option ({label}): the hooks are told nothing", told == {"db": None, "home": None}, f"{told}")
    if BEFORE:
        B = load(pathlib.Path(BEFORE))
        repo_b = checkout("inplace-old-")
        rc, man_b, vols_b, folders_b, _told, said_b = export(B, repo_b, repo_b.parent / f"{repo_b.name}-no-attribute")
        rc, man, vols, folders, _told, said = runs["no attribute"]
        norm = lambda m: {r: {k: v for k, v in e.items() if k != "note" or not str(v).startswith("/")}  # noqa: E731
                          for r, e in (m.get("artifacts") or {}).items()}
        check("without the option: the same tars as the archiver before", (sorted(vols), folders) ==
              (sorted(vols_b), folders_b), f"{vols} {folders} / {vols_b} {folders_b}")
        check("without the option: the same manifest as the archiver before",
              norm(man) == norm(man_b) and sorted(man) == sorted(man_b), f"{sorted(man)} / {sorted(man_b)}")
        check("without the option: the same words as the archiver before",
              [s.replace(str(repo), "R").replace(repo.name, "N") for s in said]
              == [s.replace(str(repo_b), "R").replace(repo_b.name, "N") for s in said_b],
              f"{set(said) ^ set(said_b)}")


def snapshot_restored(staging, repo, root=None):
    """What `restic restore <snapshot> --target <dir>` leaves: <dir>/backup/office (the staged archive) and
    <dir>/backup/files/… (each in-place store at its place) — here copied from the export and the checkout."""
    root = pathlib.Path(root or tempfile.mkdtemp(prefix="inplace-restored-"))
    office = root / "backup" / "office"
    shutil.copytree(staging, office)
    files = root / "backup" / "files"
    vols = {"rec_vol": {"a.txt": b"volume a", "sub/b.bin": b"\x00\x01"}, "asr_keep": {"k": b"keep"},
            "old_vol": {"o": b"old"}}
    for vol, tree in vols.items():
        for rel, body in tree.items():
            (files / "volumes" / vol / rel).parent.mkdir(parents=True, exist_ok=True)
            (files / "volumes" / vol / rel).write_bytes(body)
    shutil.copytree(repo / "data/rec/files", files / "paths/data/rec/files")
    shutil.copytree(repo / "data/home", files / "paths/data/home", ignore=shutil.ignore_patterns("db"))  # excluded
    return office, vols


def import_into(A, office, facts, app=None):
    """The REAL cmd_import of `office` into another checkout, docker faked by a stand-in that does what the container
    would (`cp -a /in/. /v/` into a volume or a folder): (exit, its words, the docker calls, the volumes it filled, the
    target checkout)."""
    target = checkout("inplace-target-")
    shutil.rmtree(target / "data")
    vroot = target.parent / (target.name + "-volumes")
    calls = []

    def sh(argv, env=None):
        argv = [str(x) for x in argv]
        if argv[1:2] == ["platform/manager/reconcile.py"]:      # an --app restore asks the compiler for its services
            return ""
        calls.append(argv)
        if argv[:3] == ["docker", "volume", "create"]:
            (vroot / argv[3]).mkdir(parents=True, exist_ok=True)
            return ""
        if argv[:3] == ["docker", "run", "--rm"]:
            mounts = {argv[i + 1].rsplit(":", 2)[1] if argv[i + 1].endswith(":ro") else argv[i + 1].rsplit(":", 1)[1]:
                      argv[i + 1].split(":", 1)[0] for i, x in enumerate(argv) if x == "-v"}
            dest = pathlib.Path(mounts["/v"]) if mounts["/v"].startswith("/") else vroot / mounts["/v"]
            script = argv[-1]
            if "rm -rf /v/*" in script:
                for p in list(dest.iterdir()) if dest.exists() else []:
                    shutil.rmtree(p) if p.is_dir() else p.unlink()
            if "cp -a /in/. /v/" in script:
                shutil.copytree(mounts["/in"], dest, dirs_exist_ok=True)
            return ""
        raise AssertionError(f"an unexpected docker call: {argv}")
    A.REPO = target
    A.sh = sh
    A.compose_config = lambda: office_cfg(target)
    A.assert_network_isolation = lambda *a, **k: None
    A.engine_id, A.project_name, A.read_env = (lambda: "other-engine"), (lambda: "here"), (lambda k, d="": "")
    A.enabled_apps = lambda: [("apps", a) for a in ("rec", "asr", "db", "home")]
    A.installed_apps = lambda: [("apps", a) for a in APPS]
    A.pg_instances = lambda: []
    hooks = []
    A._run_hook = lambda path, args: hooks.append((path.parent.parent.name, args[0])) or {
        "artifacts": [], "facts": dict(facts.get(path.parent.parent.name, {})), "skipvols": []}
    said = []
    A.say = said.append
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            rc = A.cmd_import(argparse.Namespace(dir=str(office), app=app, force=False, allow_shared_network=False))
        except SystemExit as e:
            rc = f"SystemExit: {e}"
    return rc, said + out.getvalue().splitlines(), calls, vroot, target, hooks


def tree(p):
    p = pathlib.Path(p)
    return {f.relative_to(p).as_posix(): f.read_bytes() for f in sorted(p.rglob("*")) if f.is_file()} if p.exists() else {}


def test_restore(A, repo, staging):
    office, vols = snapshot_restored(staging, repo)
    man = json.loads((office / "manifest.json").read_text())
    man["compose_project"] = "far"                       # not this checkout's: no --force needed
    (office / "manifest.json").write_text(json.dumps(man))
    recorded = man["facts"]
    rc, said, calls, vroot, target, hooks = import_into(load(), office, recorded)
    joined = "\n".join(said)
    check("a restore of an in-place snapshot runs, and the facts decide it", rc == 0, f"{rc} {said[-6:]}")
    check("…every recorded fact matches", "every recorded fact matches" in joined, said[-3:])
    for vol, files in vols.items():
        check(f"the volume {vol} is read from its place", tree(vroot / f"here_{vol}") == files,
              f"{tree(vroot / f'here_{vol}')}")
    check("the folder is read from its place", tree(target / "data/rec/files") == tree(repo / "data/rec/files"))
    check("…and what the backup excluded is not there", tree(target / "data/home") == {"config": b"cfg"},
          f"{tree(target / 'data/home')}")
    vcopies = [c for c in calls if c[:3] == ["docker", "run", "--rm"] and not c[c.index("-v") + 1].startswith("/")]
    bcopies = [c for c in calls if c[:3] == ["docker", "run", "--rm"] and c[c.index("-v") + 1].startswith("/")]
    check("a volume is emptied first, as its tarball's restore empties it",
          vcopies and all("rm -rf /v/*" in c[-1] for c in vcopies), f"{vcopies}")
    check("a folder is not emptied, as its tarball is unpacked over it",
          bcopies and not any("rm -rf" in c[-1] for c in bcopies), f"{bcopies}")
    check("each is read where the snapshot put it, read-only",
          all(any(x.startswith(str(office.parent / "files")) and x.endswith(":/in:ro") for x in c) for c in vcopies + bcopies))
    check("a cache left out and a claimed store are not made", not (vroot / "here_asr_cache").exists()
          and not (vroot / "here_db_data").exists() and not (target / "data/home/db").exists())
    check("the hook's dump goes to its restore", ("db", str(office / "apps" / "db")) in hooks, f"{hooks}")

    # the facts DIFF: a restore that is not the archive's says so, and fails
    rc, said, *_ = import_into(load(), office, {**recorded, "db": {"rows": "4"}})
    check("a restored fact that differs fails the restore", rc == 1 and any("FACT MISMATCH" in s for s in said),
          f"{rc} {said[-4:]}")

    # a snapshot restored without its /backup/files: refused before anything is written
    bare = pathlib.Path(tempfile.mkdtemp(prefix="inplace-bare-")) / "backup" / "office"
    shutil.copytree(office, bare)
    rc, said, calls, *_ = import_into(load(), bare, recorded)
    check("an in-place store whose directory is not there stops the restore before it writes",
          "missing artifact" in str(rc) and not calls, f"{rc} {calls[:2]}")

    # a place the archive names that is not the store's own: never read
    evil = pathlib.Path(tempfile.mkdtemp(prefix="inplace-evil-"))
    office2, _ = snapshot_restored(staging, repo, evil)
    (evil / "elsewhere").mkdir()
    (evil / "elsewhere" / "secret").write_bytes(b"not the store")
    m2 = json.loads((office2 / "manifest.json").read_text())
    m2["compose_project"] = "far"
    m2["artifacts"]["volumes/rec_vol.in-place"]["place"] = "../elsewhere"
    (office2 / "manifest.json").write_text(json.dumps(m2))
    rc, said, calls, vroot, *_ = import_into(load(), office2, recorded)
    check("a place other than the store's own is skipped by name, never read",
          any("rec_vol.in-place NOT restored" in s and "only at files/volumes/rec_vol" in s for s in said)
          and not any("elsewhere" in " ".join(c) for c in calls) and not (vroot / "here_rec_vol").exists(),
          f"{[s for s in said if 'NOT' in s]}")

    # one app out of the whole office's snapshot
    rc, said, calls, vroot, target, _ = import_into(load(), office, recorded, app="rec")
    check("--app rec restores rec's stores alone, from their places",
          rc == 0 and tree(vroot / "here_rec_vol") == vols["rec_vol"] and not (vroot / "here_asr_keep").exists()
          and tree(target / "data/rec/files") == tree(repo / "data/rec/files"), f"{rc} {said[-4:]}")


def main() -> int:
    print(f"archiver: {SRC}" + (f"  (before: {BEFORE})" if BEFORE else ""))
    A, repo, staging, _man = test_in_place_export()
    test_refusals()
    test_without_the_option_as_before()
    test_restore(A, repo, staging)
    for p in PASSED:
        print("  ok  ", p)
    for f in FAIL:
        print("  FAIL", f)
    print(f"\narchive-in-place: {len(PASSED)}/{len(PASSED) + len(FAIL)} passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
