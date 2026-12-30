#!/usr/bin/env python3
"""qa — every quality check of this DGO, in one place: found by itself, kept beside what it checks (DGO-4197).

    ./dgo qa list [<app>] [--json]                 every check, by the core and by app, with its last result
    ./dgo qa list --kept [<app>] [--json]          …as last counted, with every result since: at once, nothing is counted
    ./dgo qa run <app> | <check> | --changed | --screens | --all   run them, one after another, and keep each result
    ./dgo qa ask <app> | <check> …                 ask the runner beside the screen for them, and do not wait for it
    ./dgo qa report [--json]                       write data/qa/report.json, everything the screen draws
    ./dgo qa passed [--json]                       did the commit that is checked out pass here: its whole sha, or why not

THE SPLIT, in the owner's words (msg 7990): the core holds the engine, and «every app sets its own protocols, so that
every app holds everything that belongs to it». So nothing here names an app. A check is found where it sits:

  code      the test files beside an app or a plane: gate G72's own list and its own way of running each one
            (scripts/refactor/plane-tests-lint.py: here, else in the image its app is built into);
  rule      the gates every app is held to: scripts/refactor/run-gates.py's list;
  screen    the main screen of every app that is on and has a tile: it opens on a phone and on a desktop, and its picture
            is held to the last one a person saw (shoot.py, one browser for all the screens of a run);
  screen, flow, and the WORDS of a code check: what the app declares in its own folder, <app>/qa/qa.json:

    {"also": ["scripts/shabbat.py"],                       what else a change of which makes its checks stale
     "checks": [{"id": "wake", "run": "tests/test_wake.py",   a file of the app's (a script, or one of its tests)
                 "kind": "code",                               code (unsaid) | screen | flow
                 "when": "change",                             change (unsaid) | night | release
                 "he": "…", "en": "…"}]}                       what must be true, one sentence a person reads

An app that declares nothing still shows its test files. Remove the app, and its checks left with it.

«CHANGED» is measured, not guessed: a result keeps a fingerprint of the app's files as they were when it ran (committed
or not); another fingerprint now, or no result yet, and the check is due. What a test reads outside its app is
covered by `also` and by the full set. Results: data/qa/results.json. Exit 0 when nothing failed, 1 when something
did, 2 when the question itself was wrong, 3 when a run is already going (`ask`: when the question was not left).
"""
from __future__ import annotations

import argparse
import bisect
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
import pathlib
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
REPO = pathlib.Path(os.environ.get("QA_REPO") or HERE.parent.parent)
DATA = pathlib.Path(os.environ.get("QA_DATA") or REPO / "data" / "qa")
# the same two folders as the host's engine names them: a container this one starts mounts by THOSE paths
HOST_REPO = pathlib.Path(os.environ.get("QA_HOST_REPO") or REPO.resolve())
HOST_DATA = pathlib.Path(os.environ.get("QA_HOST_DATA") or DATA.resolve())
KINDS, WHENS = ("code", "screen", "flow"), ("change", "night", "release")
RULE_LIMIT = int(os.environ.get("QA_RULE_LIMIT_S") or 1200)      # one rule over the whole checkout, on a slow disk
# the `checks` tier of platform/profiles/priority.yml, which weighs the runner and never saw the container a check runs in:
# at 128, on the HP at load 100, eleven checks a minute long ended at their 900 s with «the machine was too busy to tell»
WEIGHT = "1024"
MOVED = 0.005                     # the least of a picture that has to move for it to be shown as changed (shoot.py's diff, 0 to 1)
MINE = f"{socket.gethostname()}.{os.getpid()}"                 # two containers and the host write here, each with its own pids
HISTORY = 12                       # how many past verdicts a check keeps: one letter each
WAITING = 20                       # the questions the runner holds at once: more than that is a mistake, not a queue
BEAT_S = 120                       # the runner touches `beat` every half a minute: silent this long, it is not there
FRESH_S = 120                      # a count this old is made again by the runner when somebody looks at it
# the parts of the core that are folders and not apps, by where they sit
CORE = {"platform": {"he": "המהדר", "en": "The compiler", "icon": "layers"},
        "packaging": {"he": "ההתקנה", "en": "The installer", "icon": "box"},
        "ui-coverage": {"he": "מפת המסכים", "en": "The screen map", "icon": "compass"},
        "scripts": {"he": "כלי הלשכה", "en": "The DGO's tools", "icon": "settings"}}
RULES = {"he": "תקן הלשכה", "en": "The DGO's rules", "icon": "shield"}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _module(name: str):
    """A tool of scripts/refactor as a module (its file name has dashes), or None where the checkout has none."""
    path = REPO / "scripts" / "refactor" / f"{name}.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("qa_" + name.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def read(path: pathlib.Path, empty):
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    return doc if isinstance(doc, type(empty)) else empty


def write(path: pathlib.Path, doc) -> None:
    """Whole or not at all: the screen reads these while a run writes them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{MINE}")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def age(path: pathlib.Path) -> float:
    """The seconds since a file was last written, or forever when it is not there."""
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return float("inf")


# ── what there is to check ──────────────────────────────────────────────────────────────────────

def owner_of(rel: str) -> str:
    """The app, or the part of the core, a file belongs to: by where it sits, never by a list."""
    p = rel.split("/")
    if p[0] in ("apps", "platform-base") and len(p) > 2:
        return p[1]
    return "ui-coverage" if rel.startswith("scripts/ui-coverage/") else p[0]


def folder_of(owner: str) -> pathlib.Path | None:
    for base in ("apps", "platform-base"):
        if (REPO / base / owner / "app.json").is_file():
            return REPO / base / owner
    return None


def said_by(path: pathlib.Path) -> str:
    """The first sentence of a test's own docstring or comment: what it says it holds, in its own language."""
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:3000]
    except OSError:
        return ""
    m = re.search(r'^(?:[rbu]{0,2})"""(.+?)(?:"""|\n\s*\n)', head, re.S | re.M) if path.suffix == ".py" else None
    text = m.group(1) if m else " ".join(x.lstrip("/#* ") for x in head.splitlines()[:6]
                                         if re.match(r"\s*(//|#(?!!)|/?\*)", x))
    text = re.sub(r"\s+", " ", text).strip()
    own = re.match(r"[\w./-]+\.(?:py|sh|mjs)\s*[—:-]+\s*", text)              # its own name first: the file's, or its stem
    if not own and text.startswith(path.stem):                                # (no pattern of its own for each file)
        own = re.compile(r"\s*[—:-]+\s*").match(text, len(path.stem))
    text = text[own.end():] if own else text
    text = re.sub(r"^(?:DGO-\d+|msgs? \d+)[^:—]{0,60}[:—]\s*", "", text)      # …then the item it came from
    text = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return text if len(text) <= 180 else text[:180].rsplit(" ", 1)[0] + "…"


def declaration(folder: pathlib.Path) -> tuple[dict, list[str]]:
    """The app's own qa/qa.json, and what is wrong with it: a check nobody can run is said, never dropped."""
    path = folder / "qa" / "qa.json"
    if not path.is_file():
        return {}, []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        checks = doc.get("checks", [])
        assert isinstance(checks, list) and all(isinstance(c, dict) for c in checks), "«checks» is not a list of objects"
        assert isinstance(doc.get("also", []), list), "«also» is not a list"
    except (OSError, ValueError, AttributeError, AssertionError) as e:
        return {}, [f"qa.json: {e}"]
    wrong, seen, good = [], set(), []
    for c in checks:
        run = str(c.get("run") or "")
        name = str(c.get("id") or run or "?")     # with no id of its own a check goes by its file
        target = (folder / run).resolve() if run else None
        why = ("an id is small letters, digits and -" if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(c.get("id") or "x")) else
               "it is there twice" if name in seen else
               "no «he»" if not str(c.get("he") or "").strip() else
               f"kind is one of {', '.join(KINDS)}" if c.get("kind", "code") not in KINDS else
               f"when is one of {', '.join(WHENS)}" if c.get("when", "change") not in WHENS else
               "no «run»" if not run else
               "«run» leaves the app's folder" if folder.resolve() not in target.parents else
               f"no such file: {run}" if not target.is_file() else
               "«run» is a .py, .sh or .mjs file" if target.suffix not in (".py", ".sh", ".mjs") else "")
        seen.add(name)
        if why:
            wrong.append(f"{name}: {why}")
        else:
            good.append(c)
    return {"also": [str(a) for a in doc.get("also", [])], "checks": good}, wrong


def switched_on() -> set[str]:
    """The apps this DGO runs, in the compiler's own reading; none where the checkout has no compiler."""
    try:
        gate = _module("memory-budget-lint")
        return gate.enabled_apps(gate.reconcile.load_state()) if gate else set()
    except (Exception, SystemExit):                # noqa: BLE001 — with no answer there are no screens, and the rest goes on
        return set()


def screens_of(folder: pathlib.Path, owner: str) -> list[dict]:
    """A check for each tile of an app that opens inside the console; the console itself is its own home. None for an app
    whose screen is a live desktop: a stream takes the size of whoever looks at it, so the camera's phone made the one
    Claude's window is on 482 wide, and every new conversation of the owner stopped there (msgs 8183 to 8191)."""
    out = []
    compose = folder / "docker-compose.yml"
    if compose.is_file() and re.search("selkies|vnc|kasm", compose.read_text(encoding="utf-8", errors="replace"), re.I):
        return out
    for r in read(folder / "app.json", {}).get("routing") or []:
        mod = (r.get("module") if isinstance(r, dict) else None) or {}
        tile = "-" if owner == "console" else mod.get("id") if mod.get("embed") is True and not mod.get("external") and mod.get("tile") is not False else None
        if not tile or any(c["tile"] == tile for c in out):
            continue
        what = f"«{mod.get('name')}»" if out else ""
        out.append({"id": f"{owner}/screen" + (f"-{tile}" if out else ""), "kind": "screen", "when": "change", "tile": tile,
                    "file": "apps/qa/shoot.py", "he": f"המסך {what} נפתח, בטלפון ובמחשב".replace("  ", " "),
                    "en": f"The screen {what} opens, on a phone and on a desktop".replace("  ", " ")})
    return out


def manifest(folder: pathlib.Path) -> dict:
    m = read(folder / "app.json", {})
    route = next((r.get("module") or {} for r in m.get("routing") or [] if isinstance(r, dict)), {})
    title = m.get("title") if isinstance(m.get("title"), dict) else {}
    return {"he": title.get("he") or folder.name, "en": title.get("en") or folder.name,
            "icon": route.get("icon") or "app", "layer": m.get("layer") or 3}


def catalog(g72=None, gates=None, on=None) -> list[dict]:
    """[{id, he, en, icon, core, folder, also, wrong, checks: [{id, kind, when, file, he, en}]}], the core first."""
    g72 = g72 or _module("plane-tests-lint")
    gates = gates or _module("run-gates")
    tests: dict[str, list[str]] = {}
    for t in g72.discover(REPO) if g72 else []:
        rel = t.relative_to(REPO).as_posix()
        tests.setdefault(owner_of(rel), []).append(rel)
    out = []
    if gates:
        doc, wrong = declaration(REPO / "scripts" / "refactor")
        said = {pathlib.Path(c["run"]).stem: c for c in doc.get("checks", [])}
        out.append({"id": "rules", **RULES, "core": True, "folder": "scripts/refactor", "also": [], "wrong": wrong,
                    "checks": [{"id": f"rules/{s}", "kind": "rule", "when": "night", "file": f"scripts/refactor/{s}.py",
                                "he": said.get(s, {}).get("he", "").strip(), "en": said_by(REPO / "scripts" / "refactor" / f"{s}.py")}
                               for s in sorted(gates.discover_all())]})
    on = switched_on() if on is None else on
    folders = {p.parent.name: p.parent for base in ("platform-base", "apps") for p in sorted((REPO / base).glob("*/app.json"))}
    for owner in [*CORE, *sorted(set(folders) | set(tests) - set(CORE))]:
        folder = folders.get(owner)
        if not folder and owner not in tests:
            continue
        head = manifest(folder) if folder else {**CORE.get(owner, {"he": owner, "en": owner, "icon": "box"}), "layer": 1}
        base = folder.relative_to(REPO).as_posix() if folder else {"ui-coverage": "scripts/ui-coverage"}.get(owner, owner)
        folder = folder or REPO / base            # a part of the core that is no app keeps its list the same way
        doc, wrong = declaration(folder)
        checks, named = [], set()
        for c in doc.get("checks", []):
            rel = (folder / c["run"]).resolve().relative_to(REPO.resolve()).as_posix()
            named.add(rel)
            checks.append({"id": f"{owner}/{c.get('id') or c['run']}", "kind": c.get("kind", "code"), "when": c.get("when", "change"),
                           "file": rel, "he": c["he"].strip(), "en": str(c.get("en") or "").strip() or said_by(REPO / rel),
                           **({"tree": True} if doc.get("also") else {})})
        checks += [{"id": f"{owner}/{rel[len(base) + 1:]}", "kind": "code", "when": "change", "file": rel, "he": "",
                    "en": said_by(REPO / rel)} for rel in tests.get(owner, []) if rel not in named]
        checks += screens_of(folder, owner) if owner in on else []
        out.append({"id": owner, "he": head["he"], "en": head["en"], "icon": head["icon"], "core": head["layer"] < 3,
                    "folder": base, "also": doc.get("also", []), "wrong": wrong, "checks": checks})
    return out


# ── what changed since a check last ran ─────────────────────────────────────────────────────────

def tree() -> dict[str, str]:
    """{file: a mark of its content now}: git's own hash of it, computed here for a file that is not in the index as it
    stands, so a commit of the same bytes changes nothing."""
    git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, timeout=300)
    marks: dict[str, str] = {}
    listed = git("ls-files", "-s", "-z")
    if listed.returncode != 0:
        raise SystemExit("qa: git could not list the checkout: " + listed.stderr.decode("utf-8", "replace")[:200])
    for row in listed.stdout.split(b"\0"):
        if row:
            meta, name = row.split(b"\t", 1)
            marks[name.decode("utf-8", "replace")] = meta.split()[1].decode()
    for cmd in (("ls-files", "-m", "-d", "-z"), ("ls-files", "-o", "--exclude-standard", "-z", "--", "apps", "platform-base",
                                                 "platform", "scripts", "packaging")):
        for name in {n.decode("utf-8", "replace") for n in git(*cmd).stdout.split(b"\0") if n}:
            try:
                body = (REPO / name).read_bytes()
                marks[name] = hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
            except OSError:
                marks.pop(name, None)
    return marks


def fingerprint(app: dict, marks: dict[str, str]) -> str:
    # in the sorted list what is under a folder stands together, from «r/» to «r0» («0» follows «/»): found, not looked
    # for in every name. 128 apps over N files were 1.1 million looks a question, minutes on a loaded machine (DGO-3360)
    names, mine, h = sorted(marks), set(), hashlib.sha1()
    for r in (r.rstrip("/") for r in [app["folder"], *app["also"]]):
        mine.update(names[bisect.bisect_left(names, r + "/"):bisect.bisect_left(names, r + "0")])
        mine.update([r] if r in marks else [])
    for name in sorted(mine):
        h.update(f"{name}\0{marks[name]}\n".encode("utf-8", "replace"))
    return h.hexdigest()[:16]


def drawn_by(app: dict, marks: dict[str, str]) -> str:
    """What draws this app's screen now: its files, and what of them runs. The files alone are not it: an app is edited,
    and is rebuilt an hour later; a picture between the two shows the old one. Each of its containers is its image, and
    where the code is mounted into it, the time it started."""
    rows = []
    try:
        import yaml
        services = (yaml.safe_load((REPO / app["folder"] / "docker-compose.yml").read_text(encoding="utf-8")) or {}).get("services") or {}
        ps = subprocess.run(["docker", "ps", "--format", '{{.ID}}\t{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project"}}'],
                            capture_output=True, text=True, timeout=60).stdout
        ran = [x.split("\t") for x in ps.splitlines() if x.count("\t") == 2]
        ours = project_of([x[2] for x in ran])
        ids = [x[0] for x in ran if x[1] in services and x[2] == ours]
        if ids:
            seen = subprocess.run(["docker", "inspect", "-f", '{{index .Config.Labels "com.docker.compose.service"}}\t{{.Image}}\t{{.State.StartedAt}}\t'
                                   "{{range .Mounts}}{{.Source}}\t{{end}}", *ids], capture_output=True, text=True, timeout=60).stdout
            code = str(HOST_REPO / app["folder"])
            for name, image, start, *mounts in (x.split("\t") for x in seen.splitlines() if x.count("\t") > 2):
                rows.append(f"{name} {image} {start if any(m == code or m.startswith(code + '/') or m == str(HOST_REPO) for m in mounts) else ''}")
    except (ImportError, OSError, AttributeError, ValueError, subprocess.SubprocessError):
        pass                                       # no engine to ask: its files are what is known
    return hashlib.sha1("\n".join([fingerprint(app, marks), *sorted(rows)]).encode()).hexdigest()[:16]


def first_seen(apps: list[dict], marks: dict[str, str]) -> dict[str, str]:
    """{app: its mark the first time this DGO measured}: what «changed» means for a check that never ran here. Without it
    the first press of «what changed» was everything — 848 checks, hours, on a loaded HP (2026-12-24)."""
    seen = read(DATA / "first.json", {})
    if not seen:
        seen = {a["id"]: fingerprint(a, marks) for a in apps}
        write(DATA / "first.json", seen)
    return seen


def project_of(names: list[str]) -> str:
    """This DGO's compose project: the one that is said, else the one most of the containers belong to. A throwaway
    project beside it is never the DGO's."""
    said = os.environ.get("COMPOSE_PROJECT") or os.environ.get("COMPOSE_PROJECT_NAME")
    names = [x for x in names if x]
    return said or (max(set(names), key=names.count) if names else "")


def images_here() -> dict[str, str]:
    """{the folder an image is built from: that image}, of the containers this DGO has: each compose file says what it
    builds, and the engine says which image runs it. Asking compose for the whole project takes most of a minute."""
    try:
        import yaml
        r = subprocess.run(["docker", "ps", "-a", "--format", '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.service"}}\t{{.Image}}'],
                           capture_output=True, text=True, timeout=300)      # at load 90 the engine takes minutes to list
    except (ImportError, OSError, subprocess.TimeoutExpired):
        return {}
    rows =[x.split("\t") for x in r.stdout.splitlines() if x.count("\t") == 2]
    ours = project_of([x[0] for x in rows])
    if not ours:
        return {}
    image = {svc: img for project, svc, img in rows if project == ours}
    built = {}
    for f in sorted([*REPO.glob("apps/*/docker-compose.yml"), *REPO.glob("platform-base/*/docker-compose.yml")]):
        try:
            services = (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("services") or {}
        except (OSError, yaml.YAMLError, AttributeError):
            continue
        for svc, d in services.items():
            b = d.get("build") if isinstance(d, dict) else None
            ctx = b.get("context", ".") if isinstance(b, dict) else b
            if svc in image and isinstance(ctx, str) and "$" not in ctx:
                try:
                    built.setdefault((f.parent / ctx).resolve().relative_to(REPO.resolve()).as_posix(), image[svc])
                except ValueError:
                    pass
    return built


# ── the camera ──────────────────────────────────────────────────

class Camera:
    """One browser for all the screens of a run (shoot.py): in through this DGO's own one-time link, capped, and gone with
    the run. What it cannot do here is said on every screen it was asked for, and is never a pass."""
    NEEDS_MB = 900

    def __init__(self, tiles: list[str]):
        self.lines, self.why, self.proc, self.box, self.running = queue.Queue(), "", None, "", None
        try:
            self.why = self.start(tiles) or ""
        except (OSError, subprocess.SubprocessError, StopIteration, ValueError) as e:
            self.why = f"the camera did not start ({type(e).__name__})"      # by its kind alone: its words may hold the link

    @staticmethod
    def docker(*args) -> str:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)
        return r.stdout.strip() if r.returncode == 0 else ""

    def service(self, name: str, what: str) -> str:
        """The `name`, `image` or `nets` of the first running container of one of this DGO's services."""
        if self.running is None:
            rows = [x.split("\t") for x in self.docker("ps", "--format", '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.service"}}'
                                                       '\t{{.Names}}\t{{.Image}}\t{{.Networks}}').splitlines() if x.count("\t") == 4]
            self.ours = project_of([x[0] for x in rows])
            self.running = [x for x in rows if x[0] == self.ours]
        return next((dict(zip(("name", "image", "nets"), x[2:]))[what] for x in self.running if x[1] == name), "")

    def start(self, tiles: list[str]) -> str | None:
        with open("/proc/meminfo", encoding="ascii") as f:
            free = int(next(x for x in f if x.startswith("MemAvailable")).split()[1]) // 1024
        if free < self.NEEDS_MB:
            return f"a browser needs {self.NEEDS_MB} MB, and the machine has {free} MB free"
        image = "ui-capture:latest" if self.docker("image", "inspect", "-f", "{{.Id}}", "ui-capture:latest") else self.service("browser42-browser", "image")
        if not image:
            return "no browser on this machine: `./dgo ui-map` builds it once"
        door = self.service("forward-auth", "name")
        link = re.search(r"(https?)://auth\.([^/\s]+)/enter\?\S+", self.docker("exec", door, "/forward-auth", "-enter-link") if door else "")
        if not link:
            return "this DGO's sign-in gives no one-time link (./dgo forward-auth enter-link)"
        nets = self.service("qa", "nets").split(",")
        net = next((x for x in nets if x), "traefik-network")
        edge = (self.docker("ps", "--filter=publish=443", f"--filter=network={net}", "--format", "{{.Names}}").splitlines() or [""])[0]
        into = DATA / "screens"
        into.mkdir(parents=True, exist_ok=True)
        own = REPO.stat()
        with contextlib.suppress(OSError):          # what an administrator sees is on them: the checkout's owner and root alone
            os.chown(into, own.st_uid, own.st_gid)
            into.chmod(0o700)
        self.box = f"qa-camera-{self.ours or 'dgo'}"
        self.docker("rm", "-f", self.box)           # what a killed run left: one run at a time holds the lock, so it is nobody's
        self.proc = subprocess.Popen(
            ["docker", "run", "--rm", "-i", "--init", "--name", self.box, "--label", "binaos.max-age=10800", "--log-driver", "none",
             "--user", f"{own.st_uid}:{own.st_gid}", "-e", "HOME=/tmp", "-e", f"TZ={os.environ.get('TZ') or 'Asia/Jerusalem'}", "-e", f"CONSOLE={link[1]}://console.{link[2]}/", "-e", f"EDGE={edge}",
             "--memory", "900m", "--cpus", str(min(1, os.cpu_count() or 1)), "--cpu-shares", WEIGHT, "--network", net,
             "-v", f"{HOST_REPO / 'apps' / 'qa'}:/cam:ro", "-v", f"{HOST_DATA / 'screens'}:/out", "--entrypoint", "python3", image,
             "-u", "/cam/shoot.py", "/out", *tiles],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        self.proc.stdin.write(link[0] + "\n")
        self.proc.stdin.close()
        threading.Thread(target=self.read, daemon=True).start()
        return None

    def read(self) -> None:
        for line in self.proc.stdout:
            with contextlib.suppress(ValueError):
                self.lines.put(json.loads(line))
        said = [re.sub(r"https?://\S+", "<link>", x.strip()) for x in self.proc.stderr if x.strip()]
        first = next((x for x in said if "rror" in x), said[-1] if said else "")      # the engine ends with a line about its own help
        self.why = self.why or "the camera ended" + (f": {first[:200]}" if first else "")
        self.lines.put(None)

    def shot(self, tile: str, wait: float = 600) -> dict:
        """What the camera saw of one tile. They come in the order they were asked for."""
        while not (self.why and self.lines.empty()):
            try:
                got = self.lines.get(timeout=wait)
            except queue.Empty:
                self.why = f"the camera said nothing for {wait:g} s"
                break
            if got and got["tile"] == tile:
                return got
        return {"tile": tile, "ok": None, "why": self.why}

    def close(self) -> None:
        if self.proc:
            with contextlib.suppress(OSError, subprocess.SubprocessError):      # a slow engine never costs the run its report
                self.docker("rm", "-f", self.box)  # ours alone: it outlives its client


# ── running ─────────────────────────────────────────────────────────────────────────────────────

@contextlib.contextmanager
def shots_held():
    """One hand at a time on screens.json: a person says «this is right» while a run writes its next picture."""
    import fcntl
    DATA.mkdir(parents=True, exist_ok=True)
    f = os.open(DATA / "screens.lock", os.O_CREAT | os.O_RDONLY, 0o644)      # made by one user and held by another: read is enough
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        os.close(f)


def as_seen(tile: str, size: str) -> bool:
    """The new picture of a screen becomes the one the next are held to."""
    new = DATA / "screens" / tile / f"{size}.jpg"
    if not new.is_file():
        return False
    tmp = new.with_name(f".{size}.{MINE}")
    tmp.write_bytes(new.read_bytes())
    os.replace(tmp, new.with_name(f"{size}.base.jpg"))
    return True


class Runner:
    tiles, camera = [], None           # the screens of this run, in its order, and the one browser that shoots them
    fp = ""                            # what draws the screen that is shot now (drawn_by)

    def __init__(self):
        self.g72, self.gates = _module("plane-tests-lint"), _module("run-gates")
        self.built = self.kit = None

    def images(self):
        """The office's images and pytest to lend them, asked once and only when a test needs one."""
        if self.built is None:
            self.built = images_here() or self.g72.built_images(REPO) or {}
            into = DATA / "kit"
            self.kit = into if (into / "pytest").is_dir() or (into.mkdir(parents=True, exist_ok=True) or
                                                               self.g72.pytest_kit(into)) else None
        return self.built, self.kit

    def one(self, check: dict) -> tuple[str, str]:
        """("ok" | "bad" | "none", what it said): none is «could not run here», and is never called a pass."""
        if "tile" in check:
            return self.screen(check)
        if check["kind"] == "rule":
            stem = pathlib.Path(check["file"]).stem
            args = self.gates.GATE_ARGS.get(stem, [])
            try:
                r = subprocess.run([sys.executable, str(REPO / check["file"]), *args], capture_output=True, text=True, cwd=REPO,
                                   encoding="utf-8", errors="replace", timeout=RULE_LIMIT)
            except subprocess.TimeoutExpired:
                return "bad", f"still running after {RULE_LIMIT} s"
            said = [x.strip() for x in ((r.stdout or "") + "\n" + (r.stderr or "")).splitlines() if re.search(r"\w", x)]
            text = self.g72.mask("\n".join(said[-12:]))[-900:] or f"exit {r.returncode}"
            if r.returncode == 0 and "--warn" in args:
                return "none", "it only warns for now, so its exit proves nothing. " + text
            return ("ok" if r.returncode == 0 else "bad"), text
        test = REPO / check["file"]
        verdict, said = self.g72.run(test, REPO)
        if verdict == "NOT RUN":
            built, kit = self.images()
            found = self.g72.image_for(check["file"], built) if built else None
            if not built and "its own image has it" in said:      # it has an image, and nobody could say which
                self.built = None                                 # …asked again for the next check that needs one
                return "none", f"the engine did not list this DGO's images in time; {said}"[:900]
            if found and check.get("tree"):
                verdict, said = self.over_the_tree(test, found[1], kit)
            elif found:
                verdict, said = self.g72.run_in_image(test, REPO, built, kit)
                if verdict == "FAIL" and "still running after" not in said:      # alone in its image it may only have missed what sits beside it in the checkout
                    verdict, said = self.over_the_tree(test, found[1], kit)
        if verdict == "FAIL" and "still running after" in said and os.getloadavg()[0] > 2 * (os.cpu_count() or 1):
            return "none", "the machine was too busy to tell. " + said[:800]
        if verdict == "FAIL" and "Read-only file system" in said:
            return "none", "it writes beside the code, and the checkout is read-only here"
        if verdict == "PASS" and re.search(r"\b\d+ skipped\b", said) and "passed" not in said:
            return "none", said[:900]              # every case of it was skipped: nothing was checked
        if verdict == "PASS" and re.match(r"\s*not run\b", said):      # it ended well because it did nothing: its own words
            return "none", said[:900]
        return {"PASS": "ok", "FAIL": "bad"}.get(verdict, "none"), said[:900]

    def screen(self, check: dict) -> tuple[str, str]:
        self.camera = self.camera or Camera(self.tiles or [check["tile"]])
        got = self.camera.shot(check["tile"])
        if got["ok"] is None:
            return "none", got["why"]
        with shots_held():
            return self.kept(check, got)

    def kept(self, check: dict, got: dict) -> tuple[str, str]:
        """The row of a screen after a new picture of it, and its verdict."""
        shots = read(DATA / "screens.json", {})
        was, at = shots.get(check["id"]) or {}, now()
        one = {"tile": check["tile"], "ms": got.get("ms"), "raw": got.get("raw") or "", "fine": was.get("fine") or "", "at": was.get("at"),
               "when": dict(was.get("when") or {}), "own": dict(was.get("own") or {}), "over": dict(was.get("over") or {}),
               "fp": was.get("fp") or self.fp, "of": was.get("of")}
        ok = got["ok"] or bool(one["raw"]) and one["raw"] == one["fine"] and "raw value" in got["why"]      # …a person said it belongs there
        fresh, same = [], one["fp"] == self.fp
        for k in ("phone", "desktop"):
            new = got.get(k) or {}
            one[k] = new.get("diff") if new.get("pic") else was.get(k)      # with no new picture the one before it stands, and its time
            if new.get("pic"):
                fresh.append(k)
                one["at"], one["when"][k], one["of"] = at, at, self.fp
                one["over"][k] = not same and (one[k] or 0) >= max(MOVED, 1.5 * one["own"].get(k, 0))
        if ok and not any(one["over"].values()):   # the same code, or new code that looks the same: what moved is what the screen shows
            for k in fresh:
                if same:                           # learned from the same code alone, and never so much that nothing would be marked
                    one["own"][k] = round(min(0.3, max(one[k] or 0, 0.7 * one["own"].get(k, 0))), 4)
                one[k] = 0 if as_seen(check["tile"], k) else one[k]
            one["fp"] = self.fp
        shots[check["id"]] = one
        write(DATA / "screens.json", shots)
        if ok:
            return "ok", ""
        if re.search(r"did not (draw|open)|Timeout", got["why"]) and os.getloadavg()[0] > 2 * (os.cpu_count() or 1):
            return "none", "the machine was too busy to tell. " + got["why"]
        return "bad", got["why"]

    def over_the_tree(self, test: pathlib.Path, image: str, kit) -> tuple[str, str]:
        """In its app's image with the whole checkout beside it, read-only: for a test that reads another part's own
        code (its app says which: `also`). No network, and what it writes goes to the container's own /tmp."""
        cmd, missing = self.g72.runner(test)
        if cmd is None:
            return "NOT RUN", f"needs {missing}"
        cmd = ["python3", *cmd[1:]] if test.suffix == ".py" else cmd
        lend = ["-v", f"{HOST_DATA / 'kit'}:/zz-pytest:ro", "-e", "PYTHONPATH=/zz-pytest"] if kit is not None else []
        limit, box = self.g72.budget(test), f"qa-check-{os.getpid()}-{time.monotonic_ns()}"
        try:
            r = subprocess.run(["docker", "run", "--rm", "--init", "--name", box, "--network", "none", "--user", "0:0", "--memory", "600m", "--cpu-shares", WEIGHT, *lend,
                                "-v", f"{HOST_REPO}:/repo:ro", "-w", "/repo", "-e", "PYTHONDONTWRITEBYTECODE=1",
                                "-e", "PYTHONIOENCODING=utf-8", "-e", "COLUMNS=400", "--entrypoint", cmd[0], image,
                                *cmd[1:], test.relative_to(REPO).as_posix()], timeout=limit, capture_output=True)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", box], capture_output=True, timeout=60)      # ours alone: it outlives its client
            return "FAIL", f"in its image ({image}): still running after {limit} s"
        said = b"".join(x or b"" for x in (r.stdout, r.stderr)).decode("utf-8", "replace")
        return self.g72.verdict_in_image(r.returncode, said, image)


def pick(apps: list[dict], what: str | None, which: str | None, results: dict, marks: dict[str, str]) -> list[tuple[dict, dict]]:
    """[(app, check)] for a question: an app, one check, what changed, or all. `code` checks first: the quick ones."""
    pairs = [(a, c) for a in apps for c in a["checks"]]
    if what:
        got = [p for p in pairs if p[1]["id"] == what] or [p for p in pairs if p[0]["id"] == what]
        if not got:
            raise SystemExit(f"qa: nothing here is called «{what}» — ./dgo qa list says what there is")
        return got
    if which == "screens":
        return [p for p in pairs if "tile" in p[1]]
    if which == "changed":
        now_fp, first = {a["id"]: fingerprint(a, marks) for a in apps}, first_seen(apps, marks)
        return [(a, c) for a, c in pairs if c["when"] == "change"
                and ((results.get(c["id"]) or {}).get("fp") or first.get(a["id"])) != now_fp[a["id"]]]
    return pairs


def run(pairs, marks, results: dict, runner=None, say=print, name="") -> dict:
    """Run them one after another; each result is written as it comes, so a stop or a crash loses one."""
    runner = runner or Runner()
    pairs = sorted(pairs, key=lambda p: "tile" in p[1])          # the screens together, last: one browser, and only while it is needed
    runner.tiles = [c["tile"] for _, c in pairs if "tile" in c]
    counts = {"ok": 0, "bad": 0, "none": 0}
    try:
        shoot_or_run(pairs, marks, results, runner, say, name, counts)
    finally:
        if runner.camera:                          # also when the run is cut off: a browser never outlives it
            runner.camera.close()
    return counts


def shoot_or_run(pairs, marks, results, runner, say, name, counts) -> None:
    prints: dict[str, str] = {}
    began, stop, late = now(), DATA / "stop", None
    for i, (app, check) in enumerate(pairs):
        if stop.exists():
            stop.unlink(missing_ok=True)
            say(f"qa: stopped, {len(pairs) - i} left")
            break
        write(DATA / "run.json", {"name": name, "began": began, "total": len(pairs), "done": i, "now": check["id"], "pid": os.getpid()})
        t0, fp = time.monotonic(), prints.setdefault(app["id"], fingerprint(app, marks))
        try:
            if "tile" in check:
                late = late or tree()              # the files as they are when the screens begin: the rest of a run may take hours
                runner.fp = drawn_by(app, late)
            v, said = runner.one(check)
        except Exception as e:                    # the engine's own fault is said with its name, never a silence
            v, said = "none", f"the check could not be run: {type(e).__name__}: {e}"[:300]
        took = round(time.monotonic() - t0, 1)
        counts[v] += 1
        was = results.get(check["id"]) or {}
        results[check["id"]] = {"v": v, "s": took, "at": now(), "said": said, "fp": fp,
                                "h": ((was.get("h") or "") + {"ok": "1", "bad": "0", "none": "-"}[v])[-HISTORY:]}
        write(DATA / "results.json", results)
        say(f"  {({'ok': 'ok  ', 'bad': 'FAIL', 'none': 'not run'})[v]} {check['id']} ({took} s){'' if v == 'ok' else ' — ' + said}")


def report(apps: list[dict], results: dict, marks: dict[str, str], seen: str = "") -> dict:
    """Everything the screen draws, in one file: each check with its last result, and whether it is due again. `seen`
    is when the apps were looked for: a long run reports the list it began with, and a file written since is in none."""
    out, total = [], {"ok": 0, "bad": 0, "none": 0, "new": 0, "due": 0}
    ids, first = {c["id"] for a in apps for c in a["checks"]}, first_seen(apps, marks)
    for a in apps:
        fp = fingerprint(a, marks)
        rows = []
        for c in a["checks"]:
            r = results.get(c["id"]) or {}
            moved = (r.get("fp") or first.get(a["id"])) != fp
            due = c["when"] == "change" and moved
            total[r.get("v") or "new"] += 1
            total["due"] += due
            rows.append({**c, "v": r.get("v") or "new", "s": r.get("s"), "at": r.get("at"), "said": r.get("said") or "",
                         "h": r.get("h") or "", "due": due,
                         "old": bool(r) and moved and c["kind"] != "rule"})
        out.append({k: a[k] for k in ("id", "he", "en", "icon", "core", "folder", "wrong")} | {"checks": rows})
    head = subprocess.run(["git", "-C", str(REPO), "log", "-1", "--format=%h"], capture_output=True, text=True).stdout.strip()
    at = now()
    doc = {"at": at, "seen": seen or at, "head": head, "total": total, "apps": out,
           "last": max((r.get("at") or "" for k, r in results.items() if k in ids), default="")}
    write(DATA / "report.json", doc)
    return doc


def count() -> dict:
    """Look for every check again, measure what changed, and keep it (report.json)."""
    seen = now()
    return report(catalog(), read(DATA / "results.json", {}), tree(), seen)


def kept() -> dict:
    """The last count (report.json), each check with the result that came after it: a run is seen as it goes. Nothing
    is counted here, so it answers at once, and which checks there are is as old as its `seen`. Somebody looks: when
    the count is older than FRESH_S and nothing runs, the runner is asked for a new one, in the folder it opened."""
    doc, results, shots = read(DATA / "report.json", {}), read(DATA / "results.json", {}), read(DATA / "screens.json", {})
    total = {"ok": 0, "bad": 0, "none": 0, "new": 0, "due": 0}
    for app in doc.get("apps") or []:
        for c in app["checks"]:
            r = results.get(c["id"])
            if "tile" in c:                        # its pictures are no longer the ones a person said are right
                c["moved"] = any(((shots.get(c["id"]) or {}).get("over") or {}).values())
            if r and r.get("at") and r["at"] != c.get("at"):
                c.update(v=r["v"], s=r["s"], at=r["at"], said=r["said"], h=r["h"], due=False, old=False)
            total[c["v"]] += 1
            total["due"] += bool(c.get("due"))
    again = DATA / "ask" / "measure.json"
    if (age(DATA / "report.json") > FRESH_S and not read(DATA / "run.json", {})
            and again.parent.is_dir() and not again.exists()):
        with contextlib.suppress(OSError):         # a folder closed to this user: the look is answered all the same
            write(again, {"measure": True})
    return {**doc, "total": total, "last": max((r.get("at") or "" for r in results.values()), default="")}


def passed(apps: list[dict], results: dict, marks: dict[str, str]) -> dict:
    """Whether the commit this DGO stands on passed its checks here: for the station that says so to a repository
    (scripts/release). Every check of what changes ran on these very files, nothing failed, and the files are the
    commit's own. A check that could not run here holds nothing up and is no pass: it is counted beside the answer."""
    git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=300).stdout
    bad, waits, none, ran = [], [], [], 0
    for a in apps:
        fp = fingerprint(a, marks)
        for c in a["checks"]:
            r = results.get(c["id"]) or {}
            if r.get("v") == "bad":
                bad.append(c["id"])
            elif c["when"] == "change" and r.get("fp") != fp:
                waits.append(c["id"])
            elif r.get("v") == "none":
                none.append(c["id"])
            ran += r.get("v") == "ok"
    edited = [x for x in git("status", "--porcelain", "-uno").splitlines() if x]
    some = lambda ids: ", ".join(ids[:3]) + (f" and {len(ids) - 3} more" if len(ids) > 3 else "")
    why = [w for w in (f"{len(edited)} file(s) here are not the commit's" if edited else "",
                       "a run is going" if (DATA / "run.json").exists() else "",
                       f"{len(bad)} failed: {some(bad)}" if bad else "",
                       f"{len(waits)} did not run on these files: {some(waits)}" if waits else "",
                       "nothing ran here" if not ran else "") if w]
    return {"commit": git("rev-parse", "HEAD").strip(), "passed": not why, "why": why, "ok": ran, "none": len(none)}


def lock():
    """One run at a time in this DGO; the lock goes with the process, so a killed run leaves nothing behind."""
    import fcntl
    DATA.mkdir(parents=True, exist_ok=True)
    f = open(DATA / "run.lock", "w", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def leave(what: str, which: str) -> bool:
    """Leave a question for the runner beside the screen (`qa wait`): it takes them one at a time, and nobody waits for
    it here. → False while too many wait."""
    if len(list((DATA / "ask").glob("*.json"))) >= WAITING:
        return False
    write(DATA / "ask" / f"{time.time_ns()}.json", {"what": what, "which": which, "name": what or which})
    return True


def ask_runner(names: list[str]) -> int:
    """`qa ask`: leave each name for the runner, and say what was left. A name is one `qa list` last measured
    (report.json), the runner is one whose beat is fresh, and a question that waits there already, or runs now, is not
    left again. A question nobody would answer is refused, never said to be asked."""
    apps = read(DATA / "report.json", {}).get("apps", [])
    known = {x for app in apps for x in (app["id"], *(c["id"] for c in app["checks"]))}
    names = list(dict.fromkeys(names))             # a name said twice is one question
    unknown = [n for n in names if n not in known]
    if unknown:
        print(f"qa: nothing here is called «{unknown[0]}» — ./dgo qa list says what there is", file=sys.stderr)
        return 2
    if age(DATA / "beat") >= BEAT_S:
        print("qa: no runner waits here (`qa wait`, beside the screen): nobody would take the question", file=sys.stderr)
        return 3
    there = {read(f, {}).get("name") for f in (DATA / "ask").glob("*.json")}
    new, full = [n for n in names if n not in there], []
    for n in new:
        try:
            if not leave(n, ""):
                full.append(n)
        except OSError as e:
            print(f"qa: the question for {n} could not be left: {e}", file=sys.stderr)
            return 3
    if full:
        print(f"qa: too many questions already wait, so these were not asked: {', '.join(full)}", file=sys.stderr)
        return 3
    print("qa: " + " · ".join(said for said in (
        f"asked for {', '.join(new)}: the runner beside the screen takes them in its turn" if new else "",
        f"already asked for {', '.join(n for n in names if n in there)}" if len(new) < len(names) else "") if said))
    return 0


def ask(what: str | None, which: str | None, say=print, name="") -> int:
    held = lock()
    if held is None:
        doing = read(DATA / "run.json", {})
        say(f"qa: a run is already going ({doing.get('done', '?')} of {doing.get('total', '?')}); ./dgo qa stop ends it")
        return 3
    with held:
        (DATA / "stop").unlink(missing_ok=True)
        try:
            seen, apps, results, marks = now(), catalog(), read(DATA / "results.json", {}), tree()
            pairs = pick(apps, what, which, results, marks)
            if not pairs:
                say("qa: nothing changed since the last run")
            counts = run(pairs, marks, results, say=say, name=name or what or which or "")
            report(apps, results, tree(), seen)    # measured again: files change while a long run goes
        finally:
            (DATA / "run.json").unlink(missing_ok=True)
        if pairs:
            say(f"qa: {counts['ok']} passed, {counts['bad']} failed, {counts['none']} could not run here")
        return 1 if counts["bad"] else 0


def main(argv: list[str]) -> int:
    with contextlib.suppress(ValueError):          # stopped by its container, it ends as by Ctrl-C: it closes what it opened
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    ap = argparse.ArgumentParser(prog="dgo qa", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("list"); p.add_argument("app", nargs="?"); p.add_argument("--json", action="store_true")
    p.add_argument("--kept", action="store_true")
    p = sub.add_parser("run"); p.add_argument("what", nargs="?"); p.add_argument("--changed", action="store_true")
    p.add_argument("--all", action="store_true"); p.add_argument("--screens", action="store_true"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("ask"); p.add_argument("what", nargs="+")
    p = sub.add_parser("report"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("passed"); p.add_argument("--json", action="store_true")
    sub.add_parser("stop"); sub.add_parser("wait")
    a = ap.parse_args(argv)
    if a.verb == "ask":
        return ask_runner(a.what)
    if a.verb == "stop":
        if not (DATA / "run.json").exists():
            print("qa: nothing is running")
            return 0
        write(DATA / "stop", {"at": now()})
        print("qa: it stops after the check it is on")
        return 0
    if a.verb == "wait":
        return serve()
    if a.verb == "run":
        if sum(map(bool, (a.what, a.changed, a.screens, a.all))) != 1:
            print("qa: say one of: an app or a check · --changed · --screens · --all", file=sys.stderr)
            return 2
        code = ask(a.what, "changed" if a.changed else "screens" if a.screens else "all" if a.all else None, say=(lambda *_: None) if a.json else print)
        if a.json:
            print(json.dumps({"ok": code in (0, 1), "op": "run", "data": read(DATA / "report.json", {}).get("total")}, ensure_ascii=False))
        return code
    if a.verb == "passed":
        got = passed(catalog(), read(DATA / "results.json", {}), tree())
        if a.json:
            print(json.dumps({"ok": got["passed"], "op": "passed", "data": got}, ensure_ascii=False))
        elif got["passed"]:
            print(f"{got['commit']} passed here: {got['ok']} checks" + (f", and {got['none']} could not run here" if got["none"] else ""))
        else:
            print(f"qa: {got['commit'][:12]} did not pass here: " + " · ".join(got["why"]))
        return 0 if got["passed"] else 1
    doc = kept() if getattr(a, "kept", False) else count()
    if "apps" not in doc:
        print("qa: nothing was counted here yet — `./dgo qa list` counts, and so does the runner beside the screen", file=sys.stderr)
        return 1
    if a.json:
        apps = [x for x in doc["apps"] if a.verb == "report" or not a.app or x["id"] == a.app]
        print(json.dumps({"ok": True, "op": a.verb, "data": {**doc, "apps": apps}}, ensure_ascii=False))
        return 0
    if a.verb == "report":
        print(f"qa: {DATA / 'report.json'} — {sum(len(x['checks']) for x in doc['apps'])} checks of {len(doc['apps'])}, {doc['total']}")
        return 0
    for x in doc["apps"]:
        if a.app and x["id"] != a.app:
            continue
        bad = sum(c["v"] == "bad" for c in x["checks"])
        print(f"{x['id']:<22} {len(x['checks']):>4} checks{f', {bad} failed' if bad else ''}   {x['he']}")
        for why in x["wrong"]:
            print(f"    qa.json is wrong: {why}")
        for c in x["checks"] if a.app else []:
            print(f"    {c['v']:<5} {'due ' if c['due'] else '    '}{c['id']}  {c['he'] or c['en']}")
    return 0


# ── the runner beside the screen: it does what the screen asks, and what the DGO set to run by itself ────────────

def shared() -> pathlib.Path:
    """data/qa and its `ask` folder, open to the three users that write there: the CLI, the screen and the runner. From
    here on this process makes nothing closed (umask 0), and both folders are the checkout's owner's: compose makes
    data/qa as root, and a folder the runner made before it opened its umask would refuse the CLI's question."""
    os.umask(0)
    asks = DATA / "ask"
    asks.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        own = REPO.stat()
        for folder in (DATA, asks):
            os.chown(folder, own.st_uid, own.st_gid)
    return asks


def serve() -> int:
    """Take the questions left in data/qa/ask/ (by the screen's server, and by `qa ask`), one at a time, and keep what
    this DGO asked to run by itself (auto.json: each — what changed, looked at every five minutes; night — the full set,
    once, after two at night). Both are off until somebody turns them on: a run costs a machine its breath. While nobody
    looks and nothing is on, it measures nothing: a look at what is kept (the screen, `qa list --kept`) asks for a fresh
    count (`measure`)."""
    asks = shared()
    say = lambda *x: print(*x, flush=True)

    def beat():
        while True:
            (DATA / "beat").touch()
            time.sleep(30)
    threading.Thread(target=beat, daemon=True).start()
    looked = 0.0
    say("qa: waiting for a question")
    while True:
        for f in sorted(asks.glob("*.json")):
            q = read(f, {})
            try:
                if q.get("measure"):
                    count()
                elif ask(q.get("what") or None, q.get("which") or None, say=say, name=str(q.get("name") or "")) == 3:
                    break                          # another run holds the DGO: the question waits its turn
            except (SystemExit, OSError, subprocess.SubprocessError) as e:
                say(f"qa: {e}")
            f.unlink(missing_ok=True)
        auto, t = read(DATA / "auto.json", {}), time.time()
        try:
            if auto.get("each") and t - looked > 300:
                looked = t
                ask(None, "changed", say=say, name="changed")
            night = time.localtime(t)
            day = time.strftime("%Y-%m-%d", night)
            if auto.get("night") and 2 <= night.tm_hour < 5 and auto.get("night_done") != day:
                if ask(None, "all", say=say, name="all") != 3:
                    write(DATA / "auto.json", {**read(DATA / "auto.json", {}), "night_done": day})
            if (DATA / "run.json").exists() and (free := lock()):
                (DATA / "run.json").unlink(missing_ok=True)      # what a killed run left
                free.close()
        except (SystemExit, OSError, subprocess.SubprocessError) as e:
            say(f"qa: {e}")
        time.sleep(1.5)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
