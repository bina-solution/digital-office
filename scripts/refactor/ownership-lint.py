#!/usr/bin/env python3
"""ownership-lint — gate G5: the "nothing lives outside an app" invariant.

    python3 scripts/refactor/ownership-lint.py [--strict]

A one-off cleanup decays. This makes app-ownership an ENFORCED invariant instead: it fails
when something that should be an app is defined anywhere else. Run it in CI so the platform
cannot silently regrow a second home for services.

It reports five debts, each of which must reach ZERO for the transformation to be complete:

  1. services defined outside an app dir   (every tracked compose file outside an app folder)
  2. capability bridges still open         (platform/legacy-capabilities.yaml)
  3. acknowledged external paths           (platform/external-paths.yaml)
  4. apps whose build source is outside    (an app that cannot be moved is not an app)
  5. compose files their manifest never names (the compiler leaves them out, yet renders the app's
     routing: enabling the app makes the office's whole compose project invalid)

--strict makes any non-zero debt an error (the end-state gate). Without it the debts are
printed as a progress scoreboard, which is what you want mid-migration.

And a sixth, the same rule for every FILE, not only for services (DGO-2692, the owner's group msg
2209, 2026-11-28: «ששום קוד לוגיקה קבצים ci וכו לא נשמר מחוץ לתקיית יישום»):

  6. tracked files outside an app folder   (an app folder is apps/<app>/ or platform-base/<app>/
     holding an app.json; the only other place a file may live is ROOT_LIST below — a closed list,
     each entry a file some tool reads at the office's root and nowhere else, with its reason)

It reads the git index (`git ls-files -z`, so a name git would quote is read as itself) and prints
the debt by top directory, the root list and its reasons. It is STAGED (AGENTS.md rule 8): printed on
every run, NOT counted by --strict while FILES_STRICT is False — 3,090 of 7,512 on the day it landed,
and issues/ and context/ grow every day from other sessions, so counting it at once turns the line
red for work nobody can do in one commit. The plan apps/project-pln/plans/app-folders.yaml moves it
to zero one directory at a time; its last item sets FILES_STRICT. A root entry that matches no file
is counted in the debt (a list that outlived what it excused is how a gate starts lying), and a read
of no file at all fails whatever the flags: a gate that read nothing has passed nothing.

Debt 1 reads the same index (apf-102). Until 2026-11-30 it globbed five patterns of July's tree —
production/, development/, legacy/ and the root's compose files — and never saw
ops/devops-vps/gha-runner/docker-compose.yml run `dind` and `runner` outside any app. Now every tracked
file with a compose NAME (compose.yml, compose.<x>.yml, docker-compose*.yml, or .yaml) is read, wherever
it sits, unless it is in an app folder; how many were named and how many read is printed, and one that
cannot be read is a finding, never a skip. By name, so an overlay handed to compose by `-f` under another
name is not read: today that is platform/profiles/ci-images.yml (scripts/dc's OVERLAYS), which only
re-images services the apps define. legacy/ is no longer excused: it was deleted (apf-201), and the archive
it is again (G34) keeps a retired compose file under a non-compose name (authentik's is docker-compose.yml.retired),
since one under a compose name would be a service outside an app.

    python3 scripts/refactor/ownership-lint.py --self-test    # 24 shapes, then exit
"""
import argparse, collections, fnmatch, json, os, pathlib, subprocess, sys, tempfile, re

try:
    import yaml
except ImportError:
    sys.exit("PyYAML required")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

REPO = pathlib.Path(__file__).resolve().parents[2]


#: a compose file's name: compose.yml, compose.override.yml, docker-compose.yml, docker-compose.ci.yml and the
#: docker-compose-<x>.yml people also write; `compose-prefixes-….yaml` (an issue file) is not one
COMPOSE_FILE = re.compile(r"(^|/)(docker-compose[^/]*|compose(\.[^/]+)?)\.ya?ml$")


def _load_yaml(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8")) or {}


def services_outside_apps(paths, load=_load_yaml):
    """Every tracked compose file outside an app folder that defines services. Returns (findings, named,
    read): a finding is (path, its services, None), or (path, None, why) for one that cannot be read — a
    file G5 cannot open is no proof it runs nothing; named = compose files in the index, read = those
    outside an app folder, each opened. An app folder is debt 6's: apps/<app>/ or platform-base/<app>/
    whose app.json is in the index."""
    apps = app_folders(paths)
    out, named, read = [], 0, 0
    for rel in paths:
        if not COMPOSE_FILE.search(rel):
            continue
        named += 1
        parts = rel.split("/")
        if len(parts) > 2 and "/".join(parts[:2]) in apps:
            continue
        read += 1
        try:
            doc = load(rel)
        except Exception as e:
            out.append((rel, None, f"cannot be read ({type(e).__name__}: {e})"[:160]))
            continue
        svcs = list((doc.get("services") or {}).keys()) if isinstance(doc, dict) else []
        if svcs:
            out.append((rel, svcs, None))
    return out, named, read


def apps_with_external_source():
    out = []
    for m in sorted(list(REPO.glob("apps/*/app.json")) + list(REPO.glob("platform-base/*/app.json"))):
        app = m.parent
        comp = json.loads(m.read_text(encoding="utf-8")).get("compose")
        if not comp:
            continue
        try:
            doc = yaml.safe_load((app / comp).read_text(encoding="utf-8")) or {}
        except Exception:
            continue
        for name, svc in (doc.get("services") or {}).items():
            b = svc.get("build")
            ctx = b.get("context") if isinstance(b, dict) else (b if isinstance(b, str) else None)
            if not ctx:
                continue
            resolved = (app / ctx).resolve()
            roots = (str((REPO / "apps").resolve()), str((REPO / "platform-base").resolve()))
            if not str(resolved).startswith(roots):
                out.append((m.parent.name, name, ctx))
    return out


def apps_with_unnamed_compose():
    """An app whose compose file its own manifest never names. The compiler includes an app's services
    only through `app.json` `compose` — yet still renders its routing and cpu-budget overrides — so the
    office's WHOLE compose project becomes invalid the moment the app is enabled («service X has neither
    an image nor a build context specified»), and every compose call on that office fails. Measured on
    examplef, 2026-10-22: examplech-services, enabled by rel10, stopped every `dc` there (EXF-35's run).
    A blueprint or a library runs no services (the compiler's validate refuses `compose` on them), so
    they are not asked. Returns (each finding as the line that fixes it, how many manifests were read)."""
    out, scanned = [], 0
    for m in sorted(list(REPO.glob("apps/*/app.json")) + list(REPO.glob("platform-base/*/app.json"))):
        scanned += 1
        app = json.loads(m.read_text(encoding="utf-8"))
        if app.get("compose") or app.get("kind") in ("blueprint", "library"):
            continue
        rel = m.parent.relative_to(REPO).as_posix()
        out += [f"{rel}/{f.name} — add \"compose\": \"{f.name}\" to {rel}/app.json"
                for f in sorted(m.parent.iterdir()) if f.name in COMPOSE_NAMES]
    return out, scanned


COMPOSE_NAMES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")


# Debt 6 is printed, not counted by --strict, until the plan's last item (app-folders.yaml) sets this.
FILES_STRICT = False

# The office's root: what may live outside an app folder, and why. CLOSED — an entry is a file that a
# tool reads at the checkout's root and nowhere else, so it cannot move into an app. A pattern is a
# path whose `*` stands for ONE segment; nothing here matches a whole directory, so a new file under
# .github/ or .claude/ is debt until someone writes down which tool reads it there.
ROOT_LIST = [
    (("AGENTS.md",),
     "the one entry file: every agent's harness loads it from the checkout's root"),
    (("README.md", "README.he.md"),
     "the repository's front page: the forge and a fresh clone show README.md, its Hebrew twin beside it"),
    (("LICENSE",),
     "AGPL-3.0 for the whole tree (C38): the forge and licence scanners read it at the root"),
    (("dgo", "dgo.cmd"),
     "the office's one command — `git clone` + `./dgo run` (dgo.cmd on Windows), its implementation since cli-102"),
    (("bbox", "bbox.cmd"),  # the alias's own files, until cli-108
     "the command's name before 0.4, an alias that runs dgo (DGO-2484 cli-102); it leaves with the alias (cli-108)"),
    (("compose.yml",),
     "the shared network only (debt 1 holds it to that): compose's project file at the root"),
    (("platform.state.yaml",),
     "this office's declaration of which apps it runs: the compiler and the follow read it there"),
    ((".env.ex",),
     "the template of .env, which compose and dgo read from the checkout's root"),
    ((".gitignore", ".gitattributes"),
     "git's rules for the whole tree"),
    ((".github/workflows/*.yml",),
     "the forge runs workflows only from .github/workflows/ (each becoming a caller of its app is wci-3)"),
    ((".github/ISSUE_TEMPLATE/*.yml", ".github/pull_request_template.md", ".github/SECURITY.md"),
     "the forge's issue and pull-request forms and its security policy: read under .github/, the root or docs/"),
    ((".github/CONTRIBUTING.md", ".github/CONTRIBUTING.he.md", ".github/CODE_OF_CONDUCT.md"),
     "the forge's contributing guide and code of conduct, read under .github/ as at the root (apf-205 moved them off "
     "the root); the Hebrew guide stands beside its twin, which links it"),
    ((".github/actionlint.yaml",),
     "actionlint reads its configuration only from .github/"),
    ((".github/agents/*.agent.md", ".github/skills/*/SKILL.md"),
     "the forge's coding agent reads its agents and skills only under .github/"),
    ((".claude/settings.json", ".claude/settings.local.json", ".claude/launch.json", ".claude/skills/*/SKILL.md"),
     "Claude Code reads its settings and skills only under .claude/ (G126 holds .claude/ to these)"),
    ((".claude-plugin/marketplace.json",),
     "Claude Code reads a repository's plugin marketplace only there"),
    ((".vscode/settings.json", ".vscode/mcp.json"),
     "VS Code reads a workspace's settings and MCP servers only under .vscode/"),
    ((".devcontainer/devcontainer.json",),
     "a dev container is read only from .devcontainer/"),
]

APP_ROOTS = ("apps", "platform-base")


def _matches(path, pattern):
    """`*` is one segment, never a slash: `.github/workflows/*.yml` does not reach a sub-directory."""
    p, q = path.split("/"), pattern.split("/")
    return len(p) == len(q) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(p, q))


def tracked_files(repo):
    """Every path in the git index, NUL-separated — a Hebrew or quoted name read as itself, not as git's
    "\\327…" escape (on 2026-11-28 six paths under apps/ came out of a plain `git ls-files` as `"apps/…`).
    Returns (paths, error); an error is a read of nothing, which main() refuses."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return [], f"git ls-files: {e}"
    if r.returncode:
        return [], f"git ls-files exited {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[:200]}"
    return [p for p in r.stdout.decode("utf-8", "surrogateescape").split("\0") if p], None


def app_folders(paths):
    """apps/<app> and platform-base/<app> whose app.json is in the index — exactly that depth."""
    return {p.rsplit("/", 1)[0] for p in paths
            if p.count("/") == 2 and p.endswith("/app.json") and p.split("/")[0] in APP_ROOTS}


def files_outside_apps(paths):
    """Sort every tracked path into an app folder, the root list, or the debt. Returns a dict:
    read, apps (app folders found), in_apps, on_root, outside (the paths), by_top (Counter of the
    debt by top directory, "(root)" for a file at the root) and stale (root patterns no path matched)."""
    apps = app_folders(paths)
    patterns = [pat for pats, _ in ROOT_LIST for pat in pats]
    used, in_apps, on_root, outside = set(), 0, 0, []
    for p in paths:
        parts = p.split("/")
        if len(parts) > 2 and "/".join(parts[:2]) in apps:
            in_apps += 1
            continue
        hits = {pat for pat in patterns if _matches(p, pat)}   # every one: two that overlap are both used
        if hits:
            used |= hits
            on_root += 1
            continue
        outside.append(p)
    by_top = collections.Counter(p.split("/")[0] + "/" if "/" in p else "(root)" for p in outside)
    stale = [pat for pat in patterns if pat not in used]
    return {"read": len(paths), "apps": len(apps), "in_apps": in_apps, "on_root": on_root,
            "outside": outside, "by_top": by_top, "stale": stale}


def files_debt(f):
    return len(f["outside"]) + len(f["stale"])


def verdict(total, debt6, strict, files_strict):
    """The exit code: debts 1–5 under --strict, and debt 6 only once FILES_STRICT says so."""
    counted = total + (debt6 if files_strict else 0)
    return 1 if strict and counted else 0


def print_files(f):
    print(f"\nFILES OUTSIDE AN APP FOLDER (debt 6, DGO-2692) "
          f"{'— counted by --strict' if FILES_STRICT else '— printed, not yet counted by --strict'}")
    print(f"    read {f['read']} tracked files: {f['in_apps']} in {f['apps']} app folders, "
          f"{f['on_root']} on the root list, {len(f['outside'])} outside")
    print("    (the git index, not the disk: an app.json git does not track makes no app folder here)")
    for top, n in sorted(f["by_top"].items(), key=lambda kv: (-kv[1], kv[0])):
        shown = top.encode("utf-8", "surrogateescape").decode("utf-8", "replace")   # a non-UTF-8 name prints
        print(f"    {shown:24} {n:>6}")
    for pat in f["stale"]:
        print(f"    root entry {pat} matches no tracked file — take it off ROOT_LIST")
    print(f"{'files outside an app folder':38} {files_debt(f):>6}")
    print("\nTHE ROOT LIST (closed: what a tool reads at the office's root and nowhere else)")
    for pats, why in ROOT_LIST:
        print(f"    {', '.join(pats)}\n        {why}")


def self_test():
    """Each shape the debt must sort, and the two ways the gate must refuse to look green."""
    checks = []

    def check(name, ok):
        checks.append((name, bool(ok)))

    f = files_outside_apps([
        "apps/a/app.json", "apps/a/x.py", "apps/a/deep/er/y.md",
        "apps/b/x.py",                                   # no app.json: not an app
        "apps/NEXT.md",                                  # loose under apps/
        "platform-base/c/app.json", "platform-base/c/z.sh",
        "misc/d/app.json", "misc/d/z.py",                # an app.json outside apps/ makes no app
        "apps/e/sub/app.json", "apps/e/sub/w.py",        # nor does one a level too deep
        "AGENTS.md", "GO-LIVE.md",
        ".claude/skills/s/SKILL.md", ".claude/skills/s/scripts/t.py",
        ".github/workflows/ci.yml", ".github/workflows/sub/x.yml",
    ])
    out = set(f["outside"])
    check("a file in an app folder is the app's", "apps/a/x.py" not in out and "apps/a/deep/er/y.md" not in out)
    check("an app.json is the app's own", "apps/a/app.json" not in out)
    check("a folder under apps/ with no app.json is debt", "apps/b/x.py" in out)
    check("a loose file under apps/ is debt", "apps/NEXT.md" in out)
    check("platform-base/<app>/ is an app folder", "platform-base/c/z.sh" not in out)
    check("an app.json outside apps/ and platform-base/ makes no app", {"misc/d/app.json", "misc/d/z.py"} <= out)
    check("an app.json a level too deep makes no app", "apps/e/sub/w.py" in out)
    check("a root entry is not debt", "AGENTS.md" not in out and ".github/workflows/ci.yml" not in out)
    check("a root file off the list is debt, as (root)", "GO-LIVE.md" in out and f["by_top"]["(root)"] == 1)
    check("a skill's SKILL.md is on the list, its script is not",
          ".claude/skills/s/SKILL.md" not in out and ".claude/skills/s/scripts/t.py" in out)
    check("a pattern's * is one segment", ".github/workflows/sub/x.yml" in out)
    check("a root entry that matches nothing is stale, and stale is debt",
          "dgo" in f["stale"] and "AGENTS.md" not in f["stale"] and files_debt(f) == len(out) + len(f["stale"]))
    global ROOT_LIST
    kept, ROOT_LIST = ROOT_LIST, ROOT_LIST + [((".github/workflows/c*.yml",), "an overlap, for this test")]
    try:
        over = files_outside_apps([".github/workflows/ci.yml"])
    finally:
        ROOT_LIST = kept
    check("two entries that match one file are both used, neither stale",
          ".github/workflows/c*.yml" not in over["stale"] and ".github/workflows/*.yml" not in over["stale"])
    check("debt 6 is not counted by --strict until FILES_STRICT, then it is",
          verdict(0, 5, True, False) == 0 and verdict(0, 5, True, True) == 1
          and verdict(1, 0, True, False) == 1 and verdict(1, 5, False, True) == 0)
    # Debt 1 (apf-102): every compose file in the index, wherever it sits, read through `load`.
    docs = {
        "ops/devops-vps/gha-runner/docker-compose.yml": {"services": {"dind": {}, "runner": {}}},
        "apps/a/docker-compose.yml": {"services": {"a": {}}},
        "apps/b/compose.yml": {"services": {"b": {}}},                    # apps/b has no app.json
        "compose.yml": {"networks": {"dgo": {}}},
        "digital-office/x/compose.override.yaml": {"services": {"x": {}}},
        "issues/compose-prefixes-its-lines.yaml": {"services": {"not": {}}},
    }

    def load(rel):
        if rel == "scripts/broken/docker-compose.yml":
            raise ValueError("mapping values are not allowed here")
        return docs[rel]

    svc, named, read = services_outside_apps(["apps/a/app.json", *docs, "scripts/broken/docker-compose.yml"],
                                             load=load)
    found = {rel: (s, why) for rel, s, why in svc}
    check("a compose file outside any app is read wherever it sits, its services named",
          found.get("ops/devops-vps/gha-runner/docker-compose.yml") == (["dind", "runner"], None))
    check("a compose file in an app folder is the app's", "apps/a/docker-compose.yml" not in found)
    check("a compose file under apps/ with no app.json is outside", "apps/b/compose.yml" in found)
    check("a compose file with no services is no debt (the root's shared network)", "compose.yml" not in found)
    check("compose.<x>.yaml is a compose file too", "digital-office/x/compose.override.yaml" in found)
    check("a file whose name only starts with compose- is not one; named counts every compose file, read "
          "only those outside an app folder", "issues/compose-prefixes-its-lines.yaml" not in found
          and named == 6 and read == 5)
    check("a compose file outside an app that cannot be read is a finding, never a skip",
          found.get("scripts/broken/docker-compose.yml", (0, ""))[0] is None
          and "cannot be read" in found["scripts/broken/docker-compose.yml"][1])
    # The reader: a real index with a name git would quote, and an empty one. GIT_DIR, GIT_INDEX_FILE and
    # the rest are taken out for the whole test: run from a hook, they would aim `git add` at the OUTER index.
    inherited = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("GIT_")}
    try:
        reader_checks(check)
    finally:
        os.environ.update(inherited)
    for name, ok in checks:
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    passed = sum(ok for _, ok in checks)
    print(f"\nownership-lint self-test: {passed}/{len(checks)} passed")
    return 0 if passed == len(checks) else 1


def reader_checks(check):
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": tmp}
        run = lambda *a: subprocess.run(["git", "-C", tmp, *a], capture_output=True, env=env)
        run("init", "-q")
        empty, err_empty = tracked_files(tmp)
        name = 'apps/a/קבצים "x".txt'
        os.makedirs(os.path.join(tmp, "apps", "a"))
        pathlib.Path(tmp, name).write_text("x", encoding="utf-8")
        run("add", "--", name)
        got, err = tracked_files(tmp)
        check("the index is read whole, a quoted Hebrew name as itself", got == [name] and err is None)
        check("an index of nothing reads as nothing (main() refuses it)", empty == [] and err_empty is None)
        gone, err_gone = tracked_files(os.path.join(tmp, "no-such-checkout"))
        check("no repository is an error, never an empty pass", gone == [] and err_gone)


def yaml_keys(path):
    p = REPO / path
    if not p.exists():
        return []
    d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return list(d.keys()) if isinstance(d, dict) else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    paths, err = tracked_files(REPO)
    if err or not paths:
        print(f"G5 FAIL — read no tracked file ({err or 'the index is empty'}): debts 1 and 6 cannot be "
              "counted, and a gate that read nothing has passed nothing.")
        return 1
    outside, named, read = services_outside_apps(paths)
    bridges = yaml_keys("platform/legacy-capabilities.yaml")
    external = yaml_keys("platform/external-paths.yaml")
    ext_src = apps_with_external_source()
    unnamed, manifests = apps_with_unnamed_compose()

    n_out = sum(len(s) if s else 1 for _, s, _ in outside)
    debts = [
        ("services defined outside an app dir", n_out,
         [f"{f}: {', '.join(s)} — move it into the app that runs it" if s else
          f"{f}: {why} — G5 cannot tell what it runs" for f, s, why in outside]),
        ("capability bridges open", len(bridges), ", ".join(bridges)),
        ("acknowledged external paths", len(external), ", ".join(external)),
        ("apps with build source outside an app dir", len(ext_src),
         ", ".join(f"{a}->{c}" for a, _, c in ext_src)),
        # a list: each finding on its own line, whole — the fix it names must survive the report
        ("compose files their manifest never names", len(unnamed), unnamed),
    ]

    total = sum(n for _, n, _ in debts)
    print(f"{'OWNERSHIP DEBT':38} {'count':>6}")
    print("-" * 46)
    for label, n, detail in debts:
        print(f"{label:38} {n:>6}")
        if n and detail:
            for line in (detail if isinstance(detail, list) else [detail[:150]]):
                print(f"    {line}")
    print("-" * 46)
    print(f"{'TOTAL':38} {total:>6}")
    print(f"(read {manifests} app manifests under apps/ and platform-base/; {named} compose files in the git "
          f"index, the {read} outside an app folder each read)")

    files = files_outside_apps(paths)
    print_files(files)

    rc = verdict(total, files_debt(files), a.strict, FILES_STRICT)
    if rc:
        print("\nG5 FAIL (--strict) — the invariant is not yet met.")
    elif total == 0 and files_debt(files) == 0:
        print("\nG5 PASS — every service and every file lives in an app; nothing outside but the root list.")
    elif total == 0:
        print("\nG5 PASS — every service lives in an app. Debt 6 is printed above and not yet counted "
              "(FILES_STRICT; apps/project-pln/plans/app-folders.yaml).")
    else:
        print("\nG5 progress — run with --strict once the debts reach zero to lock the invariant in.")
    return rc


if __name__ == "__main__":
    sys.exit(main())
