#!/usr/bin/env python3
"""test_start_from_core.py — a new DGO's first `dgo run` starts from the core, and only a new one (DGO-3804).

scripts/lib.sh's start_from_core, read out of its file and run in bash in a throwaway folder with office_holds_data
stubbed; and scripts/ready-images.py, which says what a first run fetches instead of building. Needs bash and git.
"""
import importlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


def function(path: str, name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", (ROOT / path).read_text(encoding="utf-8"), re.S | re.M)
    if not m:
        raise SystemExit(f"FAIL  {name} is not in {path}")
    return m.group(0)


def bash(root: pathlib.Path, script: str, env: dict | None = None) -> str:
    r = subprocess.run(["bash", "-c", "set -euo pipefail\n" + script], cwd=root, capture_output=True, text=True,
                       timeout=60, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "REPO_ROOT": str(root), **(env or {})})
    return r.stdout.strip() + (f" [exit {r.returncode}: {r.stderr.strip()}]" if r.returncode else "")


def core(state: bool = False, has_core: bool = True, holds: int = 1, env: dict | None = None) -> str:
    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        if has_core:
            (root / "platform.state.core.yaml").write_text("core\n")
        if state:
            (root / "platform.state.yaml").write_text("mine\n")
        return bash(root, f"office_holds_data() {{ return {holds}; }}\n" + function("scripts/lib.sh", "start_from_core")
                    + 'if start_from_core; then echo started; else echo left; fi\n'
                      'cat platform.state.yaml 2>/dev/null || echo none', env).replace("\n", " ")


def ready(have_not: str, services: dict, edit: bool = False) -> str:
    """scripts/ready-images.py over a small checkout of its own: two apps, committed"""
    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        for a in ("platform-base/connections", "platform-base/console", "apps/mail/api", "apps/dgo-extend/carrier", "platform-base/traefik/socket-proxy"):
            (root / a).mkdir(parents=True)
            (root / a / "Dockerfile").write_text("ARG COMPOSE_VERSION=2.40.3\nFROM x\n")
        git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t.invalid"]
        for c in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
            subprocess.run(git + c, check=True, capture_output=True)
        if edit:
            (root / "platform-base/connections/new.py").write_text("x")
        head = subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        for v in services.values():
            v["build"]["context"] = str(root / v["build"]["context"])
        # the runner's Python is a shared build: it starts only where its own library is found (LD_LIBRARY_PATH)
        lib = {k: os.environ[k] for k in ("LD_LIBRARY_PATH",) if k in os.environ}
        r = subprocess.run([sys.executable, str(ROOT / "scripts/ready-images.py")], input=json.dumps({"services": services}),
                           capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "ROOT": d, "HAVE_NOT": have_not, **lib})
        return (r.stdout.strip() or r.stderr).replace(head, "HEAD").replace("\n", " | ")


def main() -> int:
    reg = "ghcr.io/x/digital-office"
    conn = {"image": f"{reg}/connections:latest", "build": {"context": "platform-base/connections", "dockerfile": "Dockerfile"}}
    cons = {"image": "me-console", "build": {"context": "platform-base/console", "args": {"COMPOSE_VERSION": "2.40.3"}}}
    api = {"image": f"{reg}/mail:latest", "build": {"context": "apps/mail/api"}}
    carry = {"image": f"{reg}/dgo-carry:latest", "build": {"context": "apps/dgo-extend/carrier"}}
    sock = {"image": "me-socket-proxy:latest", "build": {"context": "platform-base/traefik/socket-proxy"}}
    args = {"image": f"{reg}/connections:latest", "build": {"context": "platform-base/connections", "args": {"COMPOSE_VERSION": "9"}}}
    def c(**kw): return json.loads(json.dumps(kw))
    cases = [
        ("a new DGO starts from the core", core(), "started first_setup: default core"),
        ("a state already there is never touched", core(state=True), "left mine"),
        ("a checkout with data keeps the default", core(holds=0), "left none"),
        ("an engine that cannot tell: the default", core(holds=2), "left none"),
        ("a checkout with no core file: the default", core(has_core=False), "left none"),
        ("DGO_FULL=1: the default", core(env={"DGO_FULL": "1"}), "left none"),
        ("what is not here is fetched at this commit, under the name its service runs; the rest is built",
         ready(f"{reg}/connections:latest me-console {reg}/mail:latest", c(conn=conn, console=cons, api=api)),
         f"PULL {reg}/connections:HEAD {reg}/connections:latest conn | PULL {reg}/console:HEAD me-console console | BUILD api"),
        ("an image this machine has is never fetched over", ready("me-console", c(conn=conn, console=cons)),
         f"PULL {reg}/console:HEAD me-console console | BUILD conn"),
        ("the core's one image from below its app's root is fetched too", ready(f"{reg}/dgo-carry:latest", c(carry=carry)),
         f"PULL {reg}/dgo-carry:HEAD {reg}/dgo-carry:latest carry | BUILD"),
        ("…and the edge's door to the engine, beside an image that names the registry",
         ready("me-socket-proxy:latest", c(conn=conn, sock=sock)),
         f"PULL {reg}/socket-proxy:HEAD me-socket-proxy:latest sock | BUILD conn"),
        ("a directory with an edit of its own is built", ready(f"{reg}/connections:latest", c(conn=conn), edit=True), "BUILD conn"),
        ("other build args make another image", ready(f"{reg}/connections:latest", c(conn=args)), "BUILD conn"),
    ]
    # every image the core builds has a published name: one that has none is built on every new machine, unseen
    flow = (ROOT / ".github/workflows/images.yml").read_text(encoding="utf-8")
    import yaml
    sys.path.insert(0, str(ROOT / "scripts"))
    os.environ.setdefault("ROOT", str(ROOT))
    below = importlib.import_module("ready-images").BELOW
    unpublished, slow = set(), set()
    for app in re.findall(r"^  ([a-z0-9-]+): +\{ enabled: true", (ROOT / "platform.state.core.yaml").read_text(encoding="utf-8"), re.M):
        home = next(ROOT / b / app for b in ("platform-base", "apps") if (ROOT / b / app).is_dir())
        if not (home / "docker-compose.yml").is_file():
            continue
        for s in (yaml.safe_load((home / "docker-compose.yml").read_text(encoding="utf-8")).get("services") or {}).values():
            b = (s or {}).get("build")
            check = (s or {}).get("healthcheck")
            if check and not check.get("disable") and int(re.sub(r"\D", "", str(check.get("start_period", "0")))) < 60:
                slow.add(f"{app}: {check.get('start_period')}")
            if b:
                d = os.path.relpath((home / (b if isinstance(b, str) else b.get("context", "."))).resolve(), ROOT)
                if d.count("/") != 1 and not (d in below and f'dir="{d}"' in flow):
                    unpublished.add(d)
    cases.append(("every image the core builds is one a version publishes", unpublished, set()))
    # inside its start window the engine asks a service every 5 s, after it once in `interval` (30 s): with windows of
    # 5-15 s one door of the core was 100 s «starting» on a loaded machine, and the run waited for it
    cases.append(("a service of the core that is ready is seen within seconds, on a slow machine too", slow, set()))
    # what the product gives a new DGO and the core leaves out has a row in the core, off: the wizard ticks what a row
    # leaves undecided (app-management's _setup_asked), so one with no row would never reach a new DGO
    def rows(name: str, word: str) -> set:
        return set(re.findall(rf"^  ([a-z0-9-]+): +\{{ enabled: {word}", (ROOT / name).read_text(encoding="utf-8"), re.M))
    core_on, core_off = rows("platform.state.core.yaml", "true"), rows("platform.state.core.yaml", "false")
    cases.append(("every app of the product's default is on in the core, or waits in it",
                  rows("platform.state.default.yaml", "true") - core_on - core_off, set()))
    bad = [(n, got, want) for n, got, want in cases if got != want]
    for n, got, want in bad:
        print(f"FAIL  {n}\n      got  {got}\n      want {want}")
    print(f"test_start_from_core: {len(cases) - len(bad)}/{len(cases)} hold")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
