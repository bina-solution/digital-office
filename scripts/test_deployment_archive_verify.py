#!/usr/bin/env python3
"""test_deployment_archive_verify — `dgo export --verify DIR` compares the facts an archive recorded with the live
estate's, and what it did not compare is never a pass (scripts/deployment-archive.py cmd_verify; DGO-2623).

    python3 scripts/test_deployment_archive_verify.py

Found 2026-11-28 on vps1: an n8n archive (facts: workflows 90, active 78, credentials 25…) was verified, and verify
printed nothing and exited 0 — only project-pln and examplex had a `hooks/facts`, so nothing was compared. Held here:

  - nothing compared fails; an app whose facts the manifest records and no facts hook reads is NOT CHECKED, and
    fails; so does a recorded key the app's hook did not print;
  - n8n, postgres and supabase have a `hooks/facts`, which their backup hooks print through (one list): the REAL hooks,
    run with a stand-in `docker` on PATH, print the same keys from backup and from facts, and verify compares them —
    an equal estate passes, a changed fact is a DIFF and fails; a config archive is verified as a config one;
  - n8n's backup, told FILES IN PLACE (the nightly run), leaves its home to the archiver (no tar, no SKIPVOL), and
    tars and claims it as before when not told.

A temp checkout holds copies of the hooks and of scripts/lib.sh and archive-lib.sh. No engine, no database.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import stat
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = pathlib.Path(os.environ.get("ARCHIVER_PATH") or HERE / "deployment-archive.py")
FAIL: list[str] = []
PASSED: list[str] = []


def check(name, cond, detail=""):
    (PASSED if cond else FAIL).append(name if cond else f"{name}: {detail}")


def load():
    spec = importlib.util.spec_from_file_location("archiver_verify", SRC)
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    return A


# `docker` as the hooks ask it: the running containers, psql answers by the first matching piece of SQL, pg_dump
# bytes, printenv of the n8n key, a volume that is there, and a tar into a `-v <dir>:/out` mount. Every call logged.
FAKE_DOCKER = r'''#!/usr/bin/env python3
import json, os, sys
spec = json.load(open(os.environ["FAKE_DOCKER_SPEC"]))
argv = sys.argv[1:]
with open(os.environ["FAKE_DOCKER_LOG"], "a") as log:
    log.write(json.dumps(argv) + "\n")
if argv[:1] == ["-H"]:
    sys.exit(1)                                            # lib.sh's engine probe: no engine here
if argv[:1] == ["ps"]:
    if "-aq" in argv:
        sys.exit(0)                                        # no compose container by its labels: the ledger decides
    print("\n".join(spec["running"]))
    sys.exit(0)
if argv[:2] == ["volume", "inspect"]:
    sys.exit(0)
if argv[:1] == ["exec"]:
    rest = [a for a in argv[1:]]
    while rest and rest[0].startswith("-"):
        rest = rest[2:] if rest[0] == "-e" else rest[1:]
    container, cmd = rest[0], rest[1:]
    if container not in spec["running"]:
        sys.exit(1)
    if cmd[:1] == ["printenv"]:
        print(spec.get("env", {}).get(cmd[1], ""))
        sys.exit(0 if cmd[1] in spec.get("env", {}) else 1)
    if cmd[:1] == ["pg_dump"]:
        sys.stdout.write("PGDMP fake dump")
        sys.exit(0)
    if cmd[:1] == ["psql"]:
        sql = cmd[-1]
        for piece, answer in spec["sql"]:
            if piece in sql:
                print(answer)
                sys.exit(0)
        sys.exit(1)
if argv[:2] == ["run", "--rm"]:
    out = next(a.split(":")[0] for a in argv if a.endswith(":/out"))
    name = next(a[len("/out/"):] for a in argv if a.startswith("/out/"))
    open(os.path.join(out, name), "wb").write(b"tarball")
    sys.exit(0)
sys.exit(1)
'''

SQL = [
    # n8n
    ("where active", "78"), ("md5(string_agg(data", "c0ffee"), ("from workflow_entity", "90"),
    ("from credentials_entity", "25"), ("from webhook_entity", "4"), ("from tag_entity", "3"),
    ('from "user"', "1"), ("from settings;", "12"), ("from execution_entity", "1500"),
    # the application database (platform-base/postgres)
    ("pg_namespace", "indox_acme"), ("md5(", "d0d0"),
    ("information_schema", "40"), ("from public.", "7"), ("from indox_acme.", "5"),
    # supabase's service state
    ("auth.users", "2"), ("storage.objects", "9"), ("storage.buckets", "1"),
]
HOOKS = {("apps", "n8n"): ("backup", "facts", "restore"), ("platform-base", "postgres"): ("backup", "facts"),
         ("apps", "supabase"): ("backup", "facts")}


def checkout(src=ROOT):
    """A temp checkout with copies of the hooks (of `src`) and their libraries, and a fake `docker` first on PATH."""
    repo = pathlib.Path(tempfile.mkdtemp(prefix="verify-")).resolve()
    (repo / "scripts").mkdir()
    for f in ("lib.sh", "archive-lib.sh"):
        shutil.copy2(ROOT / "scripts" / f, repo / "scripts" / f)
    for (root, aid), names in HOOKS.items():
        (repo / root / aid / "hooks").mkdir(parents=True)
        (repo / root / aid / "app.json").write_text(json.dumps({"id": aid}), encoding="utf-8")
        for n in names:
            if (src / root / aid / "hooks" / n).is_file():
                shutil.copy2(src / root / aid / "hooks" / n, repo / root / aid / "hooks" / n)
    (repo / ".env").write_text("DEPLOYMENT_NAME=acme\nCOMPOSE_PROJECT_NAME=acme\nPOSTGRES_USER=n8n\n"
                               "POSTGRES_DB=n8n\nPOSTGRES_PASSWORD=pw\n", encoding="utf-8")
    bin_ = repo.parent / (repo.name + "-bin")
    bin_.mkdir()
    (bin_ / "docker").write_text(FAKE_DOCKER, encoding="utf-8")
    (bin_ / "docker").chmod(0o755)
    spec = repo.parent / (repo.name + "-docker.json")
    spec.write_text(json.dumps({"running": ["n8n-postgres-acme", "n8n-acme", "supabase-db-acme"],
                                "env": {"N8N_ENCRYPTION_KEY": "the-key"}, "sql": SQL}), encoding="utf-8")
    log = repo.parent / (repo.name + "-docker.log")
    os.environ.update({"PATH": f"{bin_}:{os.environ.get('PATH', '')}", "FAKE_DOCKER_SPEC": str(spec),
                       "FAKE_DOCKER_LOG": str(log), "BBOX_DOCKER_HOST": "unix:///nowhere"})
    for k in ("PG_CONTAINER", "N8N_CONTAINER", "DEPLOYMENT_NAME", "ARCHIVE_FILES_IN_PLACE", "TENANT_SCHEMAS"):
        os.environ.pop(k, None)
    return repo, log


def verify(A, man, apps, hook=None):
    """The REAL cmd_verify of a manifest: (exit, what it printed)."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="verify-archive-"))
    (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    A.enabled_apps = lambda: list(apps)
    if hook is not None:
        A.app_hook = hook
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = A.cmd_verify(argparse.Namespace(dir=str(d)))
    return rc, out.getvalue()


def test_nothing_compared_fails():
    A = load()
    vps1 = {"workflows": "90", "workflows_active": "78", "credentials": "25"}
    rc, said = verify(A, {"mode": "full", "facts": {"n8n": vps1}}, [("apps", "n8n")], hook=lambda r, a, v: None)
    check("an archive whose facts no hook reads fails verify (vps1's n8n archive)", rc == 1, said)
    check("…and says NOT CHECKED, with the facts it holds", "NOT CHECKED n8n: the manifest records 3 fact(s)" in said
          and "credentials" in said, said)
    check("…and that nothing was compared", "NOTHING COMPARED" in said, said)
    rc, said = verify(A, {"mode": "full", "facts": {}}, [], hook=lambda r, a, v: None)
    check("an archive with no facts at all is not a pass either", rc == 1 and "NOTHING COMPARED" in said, said)

    # one app compared and equal does not make another's unread facts a pass
    def only_plane(root, aid, verb):
        return pathlib.Path("/plane-facts") if aid == "project-pln" else None
    A._run_hook = lambda path, args: {"artifacts": [], "skipvols": [], "facts": {"plane_users": "3"}}
    rc, said = verify(A, {"mode": "full", "facts": {"project-pln": {"plane_users": "3"}, "n8n": vps1}},
                      [("apps", "project-pln"), ("apps", "n8n")], hook=only_plane)
    check("an app compared OK beside one NOT CHECKED still fails",
          rc == 1 and "OK  project-pln.plane_users" in said and "NOT CHECKED n8n" in said, said)
    # a recorded key the hook did not print
    A._run_hook = lambda path, args: {"artifacts": [], "skipvols": [], "facts": {"workflows": "90"}}
    rc, said = verify(A, {"mode": "full", "facts": {"n8n": vps1}}, [("apps", "n8n")],
                      hook=lambda r, a, v: pathlib.Path("/n8n-facts"))
    check("a recorded fact the live hook did not print is NOT CHECKED, and fails",
          rc == 1 and "OK  n8n.workflows" in said and "NOT CHECKED n8n.credentials: manifest=25" in said, said)
    # the archive's mode reaches the hook
    seen = []
    A._run_hook = lambda path, args: seen.append(args) or {"artifacts": [], "skipvols": [], "facts": {"a": "1"}}
    verify(A, {"mode": "config", "facts": {"x": {"a": "1"}}}, [("apps", "x")], hook=lambda r, a, v: pathlib.Path("/f"))
    check("the facts hook is told the archive's mode", seen == [["config"]], f"{seen}")


def run_hook(A, repo, root, aid, verb, args, **env):
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        return A._run_hook(repo / root / aid / "hooks" / verb, args)
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_the_real_hooks():
    repo, log = checkout()
    A = load()
    A.REPO = repo
    with contextlib.redirect_stdout(io.StringIO()):
        out = repo.parent / (repo.name + "-out-full")
        out.mkdir()
        full = run_hook(A, repo, "apps", "n8n", "backup", [str(out), "full"])
        out_ip = repo.parent / (repo.name + "-out-inplace")
        out_ip.mkdir()
        log.write_text("")
        inplace = run_hook(A, repo, "apps", "n8n", "backup", [str(out_ip), "full"], ARCHIVE_FILES_IN_PLACE="1")
        calls_ip = [json.loads(x) for x in log.read_text().splitlines()]
        out_c = repo.parent / (repo.name + "-out-config")
        out_c.mkdir()
        config = run_hook(A, repo, "apps", "n8n", "backup", [str(out_c), "config"])
        facts = run_hook(A, repo, "apps", "n8n", "facts", ["full"])
        pg_b = run_hook(A, repo, "platform-base", "postgres", "backup", [str(out), "full"])
        pg_f = run_hook(A, repo, "platform-base", "postgres", "facts", ["full"])
        sb_b = run_hook(A, repo, "apps", "supabase", "backup", [str(out), "full"])
        sb_f = run_hook(A, repo, "apps", "supabase", "facts", ["full"])
    want = {"workflows": "90", "workflows_active": "78", "credentials": "25", "webhooks": "4", "tags": "3",
            "users": "1", "settings": "12", "executions": "1500", "credential_blob_sha": "c0ffee"}
    check("n8n's backup prints its facts through hooks/facts", {k: full["facts"].get(k) for k in want} == want
          and "encryption_key_fp" in full["facts"], f"{full['facts']}")
    check("n8n's facts hook prints exactly the backup's facts", facts["facts"] == full["facts"],
          f"{facts['facts']} / {full['facts']}")
    check("…read-only: it dumps nothing and stages nothing", facts["artifacts"] == [] and facts["skipvols"] == [])
    check("a config backup records no executions", "executions" not in config["facts"], f"{config['facts']}")
    check("n8n's backup, not told: dumps, tars its home and claims it, as before",
          full["artifacts"] == ["n8n.dump", "n8n_storage.tar.gz"] and full["skipvols"] == ["postgres_storage", "n8n_storage"]
          and (out / "n8n_storage.tar.gz").is_file(), f"{full['artifacts']} {full['skipvols']}")
    check("n8n's backup, told FILES IN PLACE: dumps, and leaves its home to the archiver",
          inplace["artifacts"] == ["n8n.dump"] and inplace["skipvols"] == ["postgres_storage"]
          and not (out_ip / "n8n_storage.tar.gz").exists() and not any(c[:2] == ["run", "--rm"] for c in calls_ip)
          and inplace["facts"] == full["facts"], f"{inplace['artifacts']} {inplace['skipvols']}")
    check("postgres's facts hook prints exactly its backup's facts, tenant schemas included",
          pg_f["facts"] == pg_b["facts"] and pg_b["facts"].get("tenant_schemas") == "1"
          and pg_b["facts"].get("indox_acme_documents") == "5" and pg_b["skipvols"] == ["supabase_db_data"],
          f"{pg_f['facts']} / {pg_b['facts']}")
    check("supabase's facts hook prints exactly its backup's facts",
          sb_f["facts"] == sb_b["facts"] == {"auth_users": "2", "storage_objects": "9", "storage_buckets": "1",
                                             "storage_sha": "d0d0"}, f"{sb_f['facts']} / {sb_b['facts']}")

    # verify, with the real facts hooks: an equal estate passes, every fact compared
    apps = [("apps", "n8n"), ("platform-base", "postgres"), ("apps", "supabase")]
    recorded = {"n8n": full["facts"], "postgres": pg_b["facts"], "supabase": sb_b["facts"]}
    with contextlib.redirect_stderr(io.StringIO()):
        rc, said = verify(A, {"mode": "full", "facts": recorded}, apps)
    n = sum(len(f) for f in recorded.values())
    check("verify compares n8n's, postgres's and supabase's facts, and an equal estate passes",
          rc == 0 and said.count("OK ") == n and "OK  n8n.credentials: manifest=25 live=25" in said, said)
    changed = json.loads(json.dumps(recorded))
    changed["n8n"]["credentials"] = "24"
    with contextlib.redirect_stderr(io.StringIO()):
        rc, said = verify(A, {"mode": "full", "facts": changed}, apps)
    check("a changed n8n fact is a DIFF, and fails", rc == 1 and "DIFF n8n.credentials: manifest=24 live=25" in said,
          said)
    with contextlib.redirect_stderr(io.StringIO()):
        rc, said = verify(A, {"mode": "config", "facts": {"n8n": config["facts"]}}, [("apps", "n8n")])
    check("a config archive is verified as one (no executions asked)", rc == 0 and "executions" not in said, said)

    # HOOKS_BEFORE=<a checkout of the hooks before they had a facts hook>: their backups printed the same facts
    before = os.environ.get("HOOKS_BEFORE")
    if before:
        old, _log = checkout(pathlib.Path(before))
        B = load()
        B.REPO = old
        with contextlib.redirect_stdout(io.StringIO()):
            got = {}
            for (root, aid), mode in ((("apps", "n8n"), "full"), (("apps", "n8n"), "config"),
                                      (("platform-base", "postgres"), "full"), (("apps", "supabase"), "full")):
                o = pathlib.Path(tempfile.mkdtemp(prefix="verify-before-out-"))
                got[(aid, mode)] = (run_hook(B, old, root, aid, "backup", [str(o), mode])["facts"])
        check("the backups print the same facts as before their facts hook",
              got == {("n8n", "full"): full["facts"], ("n8n", "config"): config["facts"],
                      ("postgres", "full"): pg_b["facts"], ("supabase", "full"): sb_b["facts"]}, f"{got}")


def main() -> int:
    print(f"archiver: {SRC}")
    test_nothing_compared_fails()
    test_the_real_hooks()
    for p in PASSED:
        print("  ok  ", p)
    for f in FAIL:
        print("  FAIL", f)
    print(f"\narchive-verify: {len(PASSED)}/{len(PASSED) + len(FAIL)} passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
