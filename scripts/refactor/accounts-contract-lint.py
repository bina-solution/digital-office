#!/usr/bin/env python3
"""accounts-contract-lint — gate G135: every app that keeps its own users says whose accounts they are.

WHY (DGO-3333, the owner's msg 4696). On a new office (Willi's) «Projects» asked to create an account: Plane keeps its
own users, nothing gave the office's accounts one, and the same thing waited in n8n and wb-cpq — «זה עניין שחוזר על עצמו
בכל יישום שיש בו כמה פרופילים … כמעט כל יישום צריך להגיע תמיד עם כל החשבונות שקיימים בלשכה». Each was found by a
person on a phone, one app at a time, because nothing in the tree knew which apps keep users at all. The contract is
context/dgo/office-accounts.md; the declaration is app.json `accounts` (platform/schema/app.schema.json); this gate is
what keeps the next app with profiles from arriving without it.

WHAT IT CHECKS. Every tracked apps/*/app.json and platform-base/*/app.json (it says how many it read, and fails on
none). An app KEEPS ITS OWN USERS when, mechanically:
  * a bridge is on disk — `office-identity/` or `office_identity.py` in its directory (the contract's own shape); or
  * its compose runs a multi-user engine (ENGINES below: an image whose product has its own user table and sign-in),
    by its `image:` or by the FROM of the Dockerfile a `build:` names (Plane is built FROM plane-aio-community); or
  * its own source creates a sign-in-shaped table (USER_TABLE: a question, so a warning until stage 2).
Such an app must declare `accounts.users` as `bridge` (the office's accounts open it — `bridge` and `test` must exist,
and the test must be one G72 runs in CI), or `own` (they do not yet — a gap, with `why`, listed on every run).
Declaring nothing fails; `office` passes only with a `why` that says what it keeps is not a sign-in, for a person to
read in review — the gate cannot judge the sentence. A bridge on disk is always `bridge`.

    python3 scripts/refactor/accounts-contract-lint.py             # the check
    python3 scripts/refactor/accounts-contract-lint.py --self-test # the shapes it catches and spares
"""
import json
import pathlib
import re
import subprocess
import sys

import yaml

sys.stdout.reconfigure(encoding="utf-8")          # it prints Hebrew: a Windows console would die on it (G10)
REPO = pathlib.Path(__file__).resolve().parents[2]

#: image (its repository, without registry, tag or digest) → the product, for engines that keep their own users and
#: their own sign-in form. Measured 2026-12-16 on hp-dgo (DGO-3333): every image: line of the tracked compose files.
#: A new multi-user engine is one more line here, and its app then has to declare.
ENGINES = {
    "n8nio/n8n": "n8n",
    "binaos/n8n": "n8n",
    "makeplane/plane-backend": "Plane",
    "makeplane/plane-frontend": "Plane",
    "makeplane/plane-aio-community": "Plane",
    "matrixdotorg/synapse": "Synapse (Matrix)",
    "jevolk/tuwunel": "tuwunel (Matrix)",
    "gitea/gitea": "Gitea",
    "forgejo/forgejo": "Forgejo",
    "mattermost/mattermost-team-edition": "Mattermost",
    "rocket.chat": "Rocket.Chat",
    "nextcloud": "Nextcloud",
    "grafana/grafana": "Grafana",
    "metabase/metabase": "Metabase",
    "outlinewiki/outline": "Outline",
    "stalwartlabs/mail-server": "Stalwart",
    "stalwartlabs/stalwart": "Stalwart",
    "roundcube/roundcubemail": "Roundcube",
    "mailserver/docker-mailserver": "docker-mailserver",
    "glitchtip/glitchtip": "GlitchTip",
    "portainer/portainer-ce": "Portainer",
    "open-webui/open-webui": "Open WebUI",
    "odoo": "Odoo",
}
BRIDGE_SHAPES = ("office-identity", "office_identity.py")
#: a table of sign-in users in an app's own source — `CREATE TABLE [IF NOT EXISTS] [schema.]…users|accounts|profiles|
#: clients (`. A question, not a proof (examplem-io's billing_account is a customer's bill): until every app it finds
#: has answered, it warns (stage 1); `--strict` makes it a failure (stage 2).
USER_TABLE = re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?([\w.\"`${}]*?(?:users?|accounts?|profiles?|clients?))"
                        r"[\"`]?\s*\(", re.I)
SOURCE = re.compile(r"\.(py|js|mjs|ts|go|sql)$")
NOT_SOURCE = re.compile(r"(^|/)(test_[^/]*|tests?/.*|__tests__/.*|fixtures?/.*|node_modules/.*|vendor/.*)$"
                        r"|\.(test|spec)\.|_test\.go$|\.min\.js$")
FROM = re.compile(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)", re.I | re.M)


def image_repo(image):
    """`ghcr.io/foo/bar:1.2@sha256:…` → `foo/bar`; `docker.io/library/odoo:17` → `odoo`; `${IMG:-n8nio/n8n:2}` → its
    default; a variable inside the tag (`:${V:?see docs/x.md}`) is no part of the name."""
    name = str(image or "").strip()
    whole = re.fullmatch(r"\$\{\w+:?-(.*)\}", name)
    if whole:
        name = whole.group(1)
    name = re.sub(r"\$\{[^}]*\}", "", name).split("@")[0]
    last = name.rsplit("/", 1)
    if ":" in last[-1]:
        name = name[: len(name) - len(last[-1])] + last[-1].split(":")[0]
    parts = name.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        parts = parts[1:]                         # a registry host
    if parts[:1] == ["library"]:
        parts = parts[1:]
    return "/".join(parts).lower()


def engines_in(compose_text, dockerfile=lambda build: ""):
    """The multi-user engines a compose file runs: {product: image}. `dockerfile(build)` gives the text of the
    Dockerfile a service's `build:` names, whose FROM images count as the service's own."""
    try:
        doc = yaml.safe_load(compose_text) or {}
    except yaml.YAMLError:
        return {}
    found = {}
    for svc in ((doc.get("services") or {}) if isinstance(doc, dict) else {}).values():
        if not isinstance(svc, dict):
            continue
        images = [svc["image"]] if svc.get("image") else []
        if svc.get("build"):
            images += FROM.findall(dockerfile(svc["build"]) or "")
        for image in images:
            repo = image_repo(image)
            if repo in ENGINES:
                found[ENGINES[repo]] = str(image)
    return found


def user_tables(sources):
    """{table name: file} for the sign-in-shaped tables an app's own source creates. `sources`: {rel path: text}."""
    found = {}
    for rel, text in sorted(sources.items()):
        for m in USER_TABLE.finditer(text):
            found.setdefault(re.sub(r"[\"`]", "", m.group(1)).split(".")[-1], rel)
    return found


def keeps_users(rel_dir, tracked, compose_text, sources=None, dockerfile=lambda build: ""):
    """Why this app keeps its own users: {"bridge": […], "engine": […], "table": […]} — all empty when nothing says so."""
    return {
        "bridge": [f"a bridge on disk ({rel_dir}/{shape})" for shape in BRIDGE_SHAPES
                   if any(t == f"{rel_dir}/{shape}" or t.startswith(f"{rel_dir}/{shape}/") for t in tracked)],
        "engine": [f"it runs {product} ({image})"
                   for product, image in sorted(engines_in(compose_text, dockerfile).items())],
        "table": [f"its source makes a table `{name}` ({rel})" for name, rel in user_tables(sources or {}).items()],
    }


def judge(rel_dir, manifest, reasons, exists, strict=False, ci_runs=None):
    """(failures, gap, warnings) for one app. `exists(path)` answers for a path relative to the repo; `ci_runs` is the
    set of tests G72 runs (None: not asked)."""
    acc = manifest.get("accounts") if isinstance(manifest.get("accounts"), dict) else None
    users = (acc or {}).get("users")
    why = str((acc or {}).get("why") or "").strip()
    fails, gap, warns = [], None, []
    said = "declares no `accounts`" if acc is None else f"declares accounts.users: {users!r}"
    ask = ("Declare `bridge` (the office's accounts open it: context/dgo/office-accounts.md), `own` with `why`, "
           "or `office` with `why` (what it keeps is not a sign-in)")
    if reasons["bridge"] and users != "bridge":
        fails.append(f"{rel_dir}: has a bridge — {'; '.join(reasons['bridge'])} — and {said}: declare `bridge`")
    elif users is None and reasons["engine"]:
        fails.append(f"{rel_dir}: keeps its own users — {'; '.join(reasons['engine'] + reasons['table'])} — and {said}. "
                     + ask)
    elif users is None and reasons["table"]:
        (fails if strict else warns).append(f"{rel_dir}: may keep its own users — {'; '.join(reasons['table'])} — and "
                                            f"{said}. " + ask)
    if users == "office" and (reasons["engine"] or reasons["table"]) and len(why) < 20:
        fails.append(f"{rel_dir}: declares accounts.users office but keeps what looks like users — "
                     f"{'; '.join(reasons['engine'] + reasons['table'])} — say `why` it is not a sign-in")
    if users == "bridge":
        for key in ("bridge", "test"):
            path = (acc or {}).get(key)
            if not path:
                fails.append(f"{rel_dir}: accounts.users is bridge and names no `{key}`")
            elif not exists(f"{rel_dir}/{path}"):
                fails.append(f"{rel_dir}: accounts.{key} {path} does not exist — a declaration is not an implementation")
            elif key == "test" and ci_runs is not None and f"{rel_dir}/{path}" not in ci_runs:
                fails.append(f"{rel_dir}: accounts.test {path} is not a test G72 (plane-tests-lint) runs in CI — "
                             "a proof nobody runs rots unseen; put it where G72 finds it")
    if users == "own":
        if len(why) < 20:
            fails.append(f"{rel_dir}: accounts.users is own and says no `why` (one sentence: what would bridge it)")
        gap = f"{rel_dir}: the office's accounts do not reach it yet — {why}"
    return fails, gap, warns


def scan():
    # tracked files only: what another writer has not committed is not the office's yet, and CI sees git
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "apps", "platform-base"],
                             capture_output=True, text=True).stdout.split()
    manifests = sorted(t for t in tracked if re.fullmatch(r"(apps|platform-base)/[^/]+/app\.json", t))
    rows, read = [], 0
    for rel in manifests:
        rel_dir = rel.rsplit("/", 1)[0]
        try:
            manifest = json.loads((REPO / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue                              # an unreadable manifest is the compiler's finding, not this one
        compose = REPO / rel_dir / str(manifest.get("compose") or "docker-compose.yml")
        text = compose.read_text(encoding="utf-8", errors="replace") if compose.is_file() else ""

        def dockerfile(build, base=compose.parent):
            ctx, name = (build, "Dockerfile") if isinstance(build, str) else (
                str(build.get("context") or "."), str(build.get("dockerfile") or "Dockerfile"))
            path = base / ctx / name
            return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        sources = {}
        for t in tracked:
            if t.startswith(rel_dir + "/") and SOURCE.search(t) and not NOT_SOURCE.search(t[len(rel_dir) + 1:]):
                try:
                    sources[t] = (REPO / t).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        read += len(sources)
        rows.append((rel_dir, manifest, keeps_users(rel_dir, tracked, text, sources, dockerfile)))
    return manifests, rows, read


def g72_runs():
    """The tests G72 (plane-tests-lint, ci) runs, as repo-relative paths — asked of its own discover()."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("plane_tests_lint", REPO / "scripts/refactor/plane-tests-lint.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {p.resolve().relative_to(REPO).as_posix() for p in module.discover(REPO)}


def main(strict=False):
    manifests, rows, read = scan()
    if not manifests:
        print("G135 FAIL — no app manifest read")
        return 1
    ci_runs = g72_runs()
    fails, gaps, warns, keeping = [], [], [], []
    for rel_dir, manifest, reasons in rows:
        f, gap, w = judge(rel_dir, manifest, reasons, lambda p: (REPO / p).exists(), strict, ci_runs)
        fails += f
        warns += w
        if gap:
            gaps.append(gap)
        users = (manifest.get("accounts") or {}).get("users") if isinstance(manifest.get("accounts"), dict) else None
        if users in ("bridge", "own"):
            keeping.append((rel_dir, users))
    bridged = sum(1 for _, u in keeping if u == "bridge")
    print(f"G135 — {len(manifests)} app manifest(s) and {read} source file(s) read; {len(keeping)} declare users of "
          f"their own: {bridged} bridged to the office's accounts, {len(gaps)} not yet")
    for g in gaps:
        print(f"  GAP   {g}")
    for w in warns:
        print(f"  WARN  {w}")
    for f in fails:
        print(f"  FAIL  {f}")
    print("G135 " + ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def self_test():
    n8n = "services:\n  n8n:\n    image: docker.n8n.io/n8nio/n8n:2.17.4\n"
    pinned = "services:\n  web:\n    image: ghcr.io/matrixdotorg/synapse:v1.120@sha256:abc\n"
    plain = "services:\n  web:\n    build: .\n  db:\n    image: postgres:16\n"
    files = {"apps/b/office-identity/x.js", "apps/b/test_x.mjs"}
    ok = {"users": "bridge", "bridge": "office-identity/x.js", "test": "test_x.mjs"}
    exists = lambda p: p in files                 # noqa: E731
    tracked = ["apps/b/office-identity/x.js", "apps/c/office_identity.py", "apps/d/office-identity-notes.md"]
    none = {"bridge": [], "engine": [], "table": []}
    bridge, engine, table = dict(none, bridge=["x"]), dict(none, engine=["x"]), dict(none, table=["x"])
    gap = {"accounts": {"users": "own", "why": "Synapse has no reverse-proxy auth yet here"}}
    office = {"accounts": {"users": "office", "why": "a mailbox is a shared profile, opened through the office"}}
    cases = [
        (engines_in(n8n), {"n8n": "docker.n8n.io/n8nio/n8n:2.17.4"}, "an engine behind a registry and a tag"),
        (list(engines_in(pinned)), ["Synapse (Matrix)"], "an engine pinned by digest"),
        (engines_in(plain), {}, "a built service and a database are no engine"),
        (image_repo("odoo:17"), "odoo", "an official image"),
        (image_repo("binaos/n8n:${V:?see docs/x.md}"), "binaos/n8n", "a variable with a slash in the tag"),
        (image_repo("${IMG:-n8nio/n8n:2}"), "n8nio/n8n", "an image that is a variable with a default"),
        (list(engines_in("services:\n  p:\n    image: ghcr.io/x/p:1\n    build: .\n",
                         lambda b: "ARG X\nFROM makeplane/plane-aio-community:v1.4.2@sha256:ab AS base\n")), ["Plane"],
         "an engine the Dockerfile is built FROM"),
        (list(user_tables({"s.sql": 'CREATE TABLE "public"."users" (\n id'})), ["users"], "a quoted schema"),
        (bool(NOT_SOURCE.search("web/__tests__/a.js") and NOT_SOURCE.search("a.spec.ts")), True, "test files are not read"),
        (len(judge("apps/b", {"accounts": ok}, bridge, exists, ci_runs={"apps/b/other.py"})[0]), 1,
         "a declared test G72 does not run fails"),
        (judge("apps/b", {"accounts": ok}, bridge, exists, ci_runs={"apps/b/test_x.mjs"})[0], [], "…and one it runs passes"),
        (len(keeps_users("apps/b", tracked, "")["bridge"]), 1, "a bridge directory on disk"),
        (len(keeps_users("apps/c", tracked, "")["bridge"]), 1, "a bridge file on disk"),
        (keeps_users("apps/d", tracked, ""), none, "a file that only starts like a bridge is not one"),
        (list(user_tables({"s.sql": "CREATE TABLE IF NOT EXISTS __SCHEMA__.chat_profiles (\n id"})), ["chat_profiles"],
         "a schema-qualified table"),
        (list(user_tables({"s.py": 'db.execute("create table users(id int)")'})), ["users"], "a table in code"),
        (user_tables({"s.py": "CREATE TABLE orders (\n id"}), {}, "a table that is not users"),
        (len(judge("apps/a", {}, engine, exists)[0]), 1, "runs an engine and declares nothing: fails"),
        (len(judge("apps/a", {"accounts": {"users": "office"}}, engine, exists)[0]), 1, "says office with no why: fails"),
        (judge("apps/a", office, engine, exists), ([], None, []), "office with a why answers an engine"),
        (len(judge("apps/b", office, bridge, exists)[0]), 1, "a bridge on disk must be declared bridge"),
        (judge("apps/b", {"accounts": ok}, bridge, exists), ([], None, []), "a bridge whose files exist passes"),
        (len(judge("apps/b", {"accounts": dict(ok, test="gone.mjs")}, bridge, exists)[0]), 1, "a missing test fails"),
        (len(judge("apps/b", {"accounts": {"users": "bridge"}}, bridge, exists)[0]), 2, "a bridge naming no files fails"),
        (judge("apps/e", gap, engine, exists)[0], [], "a declared gap passes"),
        (judge("apps/e", gap, engine, exists)[1] is not None, True, "…and is listed"),
        (len(judge("apps/e", {"accounts": {"users": "own"}}, engine, exists)[0]), 1, "a gap with no why fails"),
        ([len(x) for x in judge("apps/t", {}, table, exists)[::2]], [0, 1], "an undeclared user table warns (stage 1)"),
        (len(judge("apps/t", {}, table, exists, strict=True)[0]), 1, "…and fails under --strict (stage 2)"),
        (judge("apps/f", {}, none, exists), ([], None, []), "an app with no users of its own needs nothing"),
    ]
    bad = 0
    for got, want, what in cases:
        if got != want:
            bad += 1
            print(f"  self-test FAIL: {what}: got {got!r}")
    print(f"G135 self-test: {len(cases) - bad} of {len(cases)} as intended")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(strict="--strict" in sys.argv))
