#!/usr/bin/env python3
"""test_deployment_archive_merge — `import --app postgres --merge` writes ONLY what the app's own hook merges (C21).

    python3 scripts/test_deployment_archive_merge.py

An archive of postgres (`export --app postgres`) carries, beside the hook's dump, the per-app SQL (supabase_functions
and net, restored with pg_restore --clean) and the bind data/postgres/config (the pgsodium root key). A plain import
writes all three; onto an office with its own supabase that is the source's key over the target's. Held here, on the
REAL cmd_import, with docker and the hook replaced:
  - --merge reaches the hook with DGO_RESTORE_MERGE=absent and the named tables, and writes no bind, volume or SQL —
    each said NOT restored;
  - the diff is of the facts the hook printed, and says which of the archive's it did not judge;
  - --dry-run asks the hook for a plan and says nothing was written;
  - an app whose hooks/restore does not read DGO_RESTORE_MERGE is refused before anything runs;
  - --merge without --app, and --tables / --dry-run without --merge, are refused by the parser;
  - without --merge the import is what it was: the hook gets no merge variable.
"""
import argparse
import hashlib
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
SRC = HERE / "deployment-archive.py"
FAIL: list[str] = []


def check(name, cond, detail=""):
    if not cond:
        FAIL.append(f"{name}: {detail}")


def archiver():
    spec = importlib.util.spec_from_file_location("archiver_merge", SRC)
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    A.REPO = REPO
    A.read_env = lambda key, default="": "here" if key == "DEPLOYMENT_NAME" else default
    A.project_name = lambda: "the-target"
    A.engine_id = lambda: "engine-here"
    A._assert_gitignored = lambda p: None
    A.datamoves.read = lambda repo, app, rel: {}
    A.compose_config = lambda: {}
    A.assert_network_isolation = lambda *a, **k: None
    A.enabled_apps = lambda: [("platform-base", "postgres")]
    return A


def archive(facts):
    """An archive of postgres as `export --app postgres` writes one: the hook's dump, the per-app SQL, the bind."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="merge-import-"))
    arts = {"apps/postgres/supabase-public.dump": ("app-backup", "postgres", {}),
            "sql/postgres.postgres.dump": ("sql", "postgres: supabase-db-staging/postgres",
                                           {"instance": "supabase-db-staging", "database": "postgres"}),
            "binds/data__postgres__config.tar.gz": ("bind", "data/postgres/config", {})}
    man = {"format_version": None, "deployment_name": "staging", "compose_project": "digital-office",
           "engine": "engine-there", "mode": "config", "quiesced": False, "scope": {"app": "postgres"},
           "artifacts": {}, "facts": {"postgres": facts}}
    for rel, (kind, note, extra) in arts.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(rel.encode())
        man["artifacts"][rel] = {"kind": kind, "note": note, "app": "postgres", "bytes": p.stat().st_size,
                                 "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), **extra}
    return d, man


def run_import(facts_printed, merge=True, tables="drive_files", dry_run=False, hook_text=None):
    A = archiver()
    d, man = archive({"incoming_documents": "125", "drive_files": "176", "public_tables": "33"})
    man["format_version"] = A.FORMAT_VERSION
    (d / "manifest.json").write_text(json.dumps(man))
    said, calls, written = [], [], []
    A.say = lambda s: said.append(s)
    A.sh = lambda argv, env=None: (written.append(argv) if argv[:1] == ["docker"] else None) or ""
    A.pg_instances = lambda: written.append("pg_instances") or []
    A._untar_volume = lambda *a: written.append(("volume", a))
    if hook_text is not None:
        fake = d / "fake-restore"
        fake.write_text(hook_text)
        A.app_hook = lambda root, aid, verb: fake if verb == "restore" else None

    def hook(path, args, env=None):
        calls.append({"path": path, "args": args, "env": env})
        return {"artifacts": [], "skipvols": [], "facts": dict(facts_printed)}
    A._run_hook = hook
    ns = argparse.Namespace(dir=str(d), app="postgres", force=False, allow_shared_network=False)
    if merge is not None:
        ns.merge, ns.tables, ns.dry_run = merge, tables, dry_run
    try:
        rc = A.cmd_import(ns)
    except SystemExit as e:
        rc = f"SystemExit: {e}"
    return rc, said, calls, written


def main() -> int:
    rc, said, calls, written = run_import({"incoming_documents": "125", "drive_files": "176"})
    check("merge: rc 0", rc == 0, f"{rc} {said[-3:]}")
    check("merge: the hook ran once, with the merge's variables", len(calls) == 1 and calls[0]["env"] == {
        "DGO_RESTORE_MERGE": "absent", "DGO_RESTORE_MERGE_TABLES": "drive_files"}, f"{calls}")
    check("merge: the hook is postgres's own", calls and calls[0]["path"] == REPO / "platform-base" / "postgres" /
          "hooks" / "restore", f"{calls}")
    check("merge: no bind unpacked, no SQL restored, no volume", written == [], f"{written}")
    for rel in ("binds/data__postgres__config.tar.gz", "sql/postgres.postgres.dump"):
        check(f"merge: {rel} said NOT restored", any(rel in s and "NOT restored: a merge" in s for s in said), f"{said}")
    check("merge: the facts not judged are named", any("not judged (1, not brought): public_tables" in s
                                                        for s in said), f"{said}")
    check("merge: done", said and said[-1] == "DONE — every fact of the merged tables matches", f"{said[-2:]}")

    rc, said, calls, written = run_import({"incoming_documents": "124"})
    check("merge: a merged table's fact that differs fails the import", rc == 1, f"{rc} {said[-3:]}")

    rc, said, calls, written = run_import({}, dry_run=True, tables=None)
    check("dry run: rc 0", rc == 0, f"{rc}")
    check("dry run: the hook is asked for a plan", calls and calls[0]["env"] == {
        "DGO_RESTORE_MERGE": "plan", "DGO_RESTORE_MERGE_TABLES": ""}, f"{calls}")
    check("dry run: says nothing was written", "nothing was written" in said[-1], f"{said[-1:]}")

    rc, said, calls, written = run_import({}, hook_text="#!/usr/bin/env bash\npg_restore --clean ...\n")
    check("a hook that takes no merge is refused", isinstance(rc, str) and "does not take a merge" in rc, f"{rc}")
    check("…before anything ran", calls == [] and written == [], f"{calls} {written}")

    # without --merge (an older caller's Namespace, no merge attribute at all): the bind is unpacked and the SQL
    # restore is reached, as before — here it stops there, for want of a postgres instance in this fake
    rc, said, calls, written = run_import({"incoming_documents": "125"}, merge=None)
    check("no --merge: the bind and the SQL are restored as before", "pg_instances" in written and any(
        isinstance(w, list) and w[:2] == ["docker", "run"] for w in written), f"{written}")
    check("no --merge: no merge variable reached any hook", all(c["env"] is None for c in calls), f"{calls}")

    for argv, want in ((["import", "x", "--merge"], "--merge needs --app"),
                       (["import", "x", "--tables", "a"], "add --merge"),
                       (["import", "x", "--app", "postgres", "--dry-run"], "add --merge")):
        r = subprocess.run([sys.executable, str(SRC), *argv], capture_output=True, text=True)
        check(f"parser refuses {' '.join(argv[2:])}", r.returncode == 2 and want in r.stderr, f"{r.returncode} {r.stderr}")

    for f in FAIL:
        print(f"FAIL {f}")
    print("test_deployment_archive_merge: " + ("all passed" if not FAIL else f"{len(FAIL)} failed"))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
