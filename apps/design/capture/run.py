"""run — what «עיצוב» holds is what the product shows: every project's screens, taken from the live DGO (DGO-4451).

    run.py plan [<project>]                 the projects and what is in each, as they are declared
    run.py capture [<project>…] [--screens | --files] [--only <screen>[,<screen>…]] [--wake]
                                            take them again; with no name, every project. An app that is asleep is
                                            left so (its last screens stay) unless --wake
    run.py put <project> <name> <file> [--section <id>]
                                            a page, a picture, an animation or a film of one's own, into a project
    run.py wait                             the runner's life: what the screen asked for (want/<project>.json), and all of it at night

WHAT IS DECLARED: projects/<id>.json — a product with its sections, screens and files; projects/apps.json — what the
projects that make themselves need said. Every app that is on and has a screen is a project with no line here, out of
the registry (.generated/registry/office.apps.json); `apps/<app>/design.json` beside its code adds to it:
{"sections": […], "screens": […], "files": […]}, in the same words. The tests of a declaration: test_design.py.

A screen of the product that was not found this time is marked `stale`, never removed: a change may lean on it.
Standard library only; the browser is the DGO's one browser image, started here for each project and gone with it.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(os.environ.get("DESIGN_REPO") or Path(__file__).resolve().parents[3])
DATA = Path(os.environ.get("DESIGN_DATA") or REPO / "data" / "design")
APP = REPO / "apps" / "design"
REGISTRY = REPO / ".generated" / "registry"
NEEDS_MB = 1300
SLICE = 14                                       # screens to one browser: a long life makes it heavy
LIVE = {"id": "screens", "name": {"he": "המסכים", "en": "The screens"}}
GUIDES = {"id": "guides", "name": {"he": "מדריכים", "en": "Guides"}}
MOCKS = {"id": "mocks", "name": {"he": "הדמיות", "en": "Simulations"}}
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif"}
FILMS = {".mp4", ".webm"}


def say(s: str) -> None:
    print(s, flush=True)


def read(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def ours(path: Path) -> None:
    """The runner is root and the camera is the folder's owner: what one makes, the other writes in."""
    if os.geteuid() == 0:
        own = DATA.stat()
        while DATA in path.parents and path.stat().st_uid != own.st_uid:
            os.chown(path, own.st_uid, own.st_gid)
            path = path.parent


def write(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    ours(path)


def docker(*args) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)
    return r.stdout.strip() if r.returncode == 0 else ""


def stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ── what is declared ──────────────────────────────────────────────────────────────────────────────

def streams(folder: Path) -> bool:
    """An app whose screen is a live desktop takes the size of whoever looks at it: it is never opened by a camera."""
    with contextlib.suppress(OSError):
        return bool(re.search("selkies|vnc|kasm", (folder / "docker-compose.yml").read_text(encoding="utf-8", errors="replace"), re.I))
    return False


def plan() -> list[dict]:
    """Every project: {id, name, kind, group, icon, order, sections, screens, files}."""
    out, apps = [], read(APP / "projects" / "apps.json", {})
    for p in sorted((APP / "projects").glob("*.json")):
        if p.stem != "apps":
            out.append({"group": {"he": "מוצרים", "en": "Products"}, **read(p, {}), "from": f"apps/design/projects/{p.name}"})
    seen, told = {p["id"] for p in out}, set()
    reg = [a for a in (read(REGISTRY / "office.apps.json", {}) or {}).get("apps", []) if (a.get("module") or {}).get("path")]
    for tile in apps.get("linked", []):
        office = tile.partition(".")[2]
        a = read(REGISTRY / f"remote.{office}.{tile.partition('.')[0]}.json")
        if a:
            reg.append({**a, "alias": tile, "module": {"id": tile, "path": f"/a/{tile}/"}, "linked": office, "else": f"{a['module']['host']}.console" if (a.get("module") or {}).get("host") else ""})
    for n, a in enumerate(reg):
        alias, app = a.get("alias") or a["app"], a["app"]
        pid = re.sub(r"[^a-z0-9-]", "-", alias.partition(".")[0].lower())
        if alias in apps.get("skip", []) or pid in seen or (not a.get("linked") and any(streams(REPO / d / app) for d in ("apps", "platform-base"))):
            continue
        seen.add(pid)
        extra = read(REPO / "apps" / app / "design.json") or read(REPO / "platform-base" / app / "design.json") or {}
        drawn = [{"section": "mocks", **f} for f in apps.get("files", {}).get(pid, [])]
        guide = [{"id": "guide", "section": "guides", "name": f"המדריך: {a.get('name') or app}", "tile": "sites.vps1", "path": f"public/dgo-docs/he/apps/{app}/"}
                 ] if app not in told and (REPO / "docs/src/content/docs/he/apps" / f"{app}.md").is_file() else []
        told.add(app)                            # an app of two tiles has one guide
        out.append({"id": pid, "kind": "app", "order": 100 + n, "icon": a.get("icon") or "app",
                    "name": {"he": a.get("name") or app, "en": a.get("name_en") or app}, "group": {"he": a.get("group") or "", "en": a.get("group") or ""},
                    "sections": [LIVE, *extra.get("sections", []), GUIDES, MOCKS],
                    "screens": [{"id": "main", "section": "screens", "name": a.get("name") or app, "tile": (a.get("module") or {}).get("id") or alias,
                                 "embed": f"/a/{alias}/", "own": a["host"].partition(".")[0] if a["module"].get("kind") == "external" and a.get("host") else "", "else": a.get("else", ""), "crawl": apps.get("crawl", 6)}, *extra.get("screens", []), *guide],
                    "files": [*extra.get("files", []), *drawn], "from": f"apps/{app}/app.json"})
    return out


def alias_embed(s: dict) -> str:
    return s.get("embed") or f"/a/{s['tile']}/"


# ── files that were drawn before ──────────────────────────────────────────────────────────────────

def drive(*args, timeout=90) -> bytes:
    """The DGO's «קבצים», by its own CLI; empty where it cannot be reached (the runner has none)."""
    dgo = REPO / "dgo"
    try:
        r = subprocess.run([str(dgo), "drive", *args], capture_output=True, timeout=timeout, cwd=REPO)
        return r.stdout if r.returncode == 0 else b""
    except (OSError, subprocess.SubprocessError):
        return b""


def near_by(at: Path, into: Path) -> None:
    """The sheets, scripts and pictures a page names beside itself go into it: it is one file, wherever it is opened."""
    def beside(name):
        src = (at.parent / name).resolve()
        return src if REPO.resolve() in src.parents and src.is_file() else None

    def sheet(m):
        src = beside(m[1])
        return f"<style>{src.read_text(encoding='utf-8')}</style>" if src else m[0]

    def script(m):
        src = beside(m[1])
        return "<script>" + src.read_text(encoding="utf-8").replace("</script", "<\\/script") + "</script>" if src else m[0]

    def picture(m):
        src = beside(m[2])
        kind = {".svg": "svg+xml", ".jpg": "jpeg"}.get(src.suffix, src.suffix[1:]) if src else ""
        return f'{m[1]}"data:image/{kind};base64,{base64.b64encode(src.read_bytes()).decode()}"' if src else m[0]
    text = into.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r'<link\b[^>]*\bhref="([^":#{?]+\.css)"[^>]*>', sheet, text)
    text = re.sub(r'<script\b[^>]*\bsrc="([^":#{?]+\.js)"[^>]*></script>', script, text)
    into.write_text(re.sub(r'\b(src=)"([^":#{?]+\.(?:svg|png|jpe?g|webp|gif))"', picture, text), encoding="utf-8")


def brought(f: dict) -> Path | None:
    """The file of one line, inside data/design/inbox where the camera reads it; None when it is not on this DGO."""
    src = f.get("path") or f.get("drive") or ""
    name = hashlib.sha256(src.encode()).hexdigest()[:16] + Path(src).suffix.lower()
    into = DATA / "inbox" / name
    into.parent.mkdir(parents=True, exist_ok=True)
    if f.get("path"):
        at = Path(f["path"]) if Path(f["path"]).is_absolute() else REPO / f["path"]
        with contextlib.suppress(OSError):
            shutil.copyfile(at, into)
            if at.suffix == ".html":
                near_by(at, into)
            return into
        return None
    if not into.exists():
        body = drive("get", f["drive"])
        if not body:
            return None
        into.write_bytes(body)
    return into


def files_of(p: dict) -> list[dict]:
    """The files of a project, a folder's opened to its own."""
    out = []
    for f in p.get("files", []):
        if "folder" not in f:
            out.append(f)
            continue
        rows = []
        with contextlib.suppress(ValueError):
            rows = json.loads(drive("files", "list", f["folder"], "--json") or b"[]")
        rows = rows.get("files", []) if isinstance(rows, dict) else rows
        names = sorted(r["name"] if isinstance(r, dict) else str(r) for r in rows)
        names = [n for n in names if Path(n).suffix.lower() in PICTURES | {".html"}]
        most = f.get("most")
        if most and len(names) > most:           # the first, the last, and what stands evenly between them
            names = [names[round(i * (len(names) - 1) / (most - 1))] for i in range(most)]
        for n in names:
            word = re.sub(r"^[\d_ :-]+(_\d+_)?", "", Path(n).stem).replace("-", " ").replace("_", " ").strip()
            out.append({"id": f"{f['id']}-{hashlib.sha256(n.encode()).hexdigest()[:6]}", "section": f["section"], "name": f"{f['name']} · {word or Path(n).stem}", "drive": f"{f['folder']}/{n}"})
    return out


# ── the browser ───────────────────────────────────────────────────────────────────────────────────

class Browser:
    def __init__(self, wake: bool = False, waited: bool = False):
        self.shares = "1024" if waited else "128"      # a run of the clock gives way to every app; one a person waits for is an app like them
        self.wake = wake                         # an app that is asleep is started, as when a person opens it
        rows = [x.split("\t") for x in docker("ps", "--format", '{{.Label "com.docker.compose.service"}}\t{{.Names}}\t{{.Image}}').splitlines()]
        self.by = {x[0]: x for x in rows if len(x) == 3 and x[0]}

    def link(self) -> str:
        door = (self.by.get("forward-auth") or ["", ""])[1]
        got = re.search(r"(https?)://auth\.([^/\s]+)/enter\?\S+", docker("exec", door, "/forward-auth", "-enter-link") if door else "")
        if not got:
            raise SystemExit("this DGO's sign-in gives no one-time link (./dgo forward-auth enter-link)")
        self.scheme, self.domain = got[1], got[2]
        return got[0]

    def take(self, screens: list[dict], each) -> str:
        """The screens, one after another; `each(line)` as each is done → why it ended early, or ''."""
        free = free_mb()
        if free < NEEDS_MB:
            return f"a browser needs {NEEDS_MB} MB, and the machine has {free} MB free"
        image = "ui-capture:latest" if docker("image", "inspect", "-f", "{{.Id}}", "ui-capture:latest") else (self.by.get("browser42-browser") or ["", "", ""])[2]
        if not image:
            return "no browser on this machine: `./dgo ui-map` builds it once"
        signed = any(s.get("tile") or s.get("entry") for s in screens)
        link = self.link() if signed else "-"
        for s in screens:
            if s.pop("entry", None):
                s["url"] = f"{self.scheme}://auth.{self.domain}/"
        edge = (docker("ps", "--filter=publish=443", "--filter=network=traefik-network", "--format", "{{.Names}}").splitlines() or [""])[0]
        own, box = DATA.stat(), f"design-camera-{os.getpid()}"
        host = Path(os.environ.get("BBOX_REPO_HOST") or REPO)
        env = ["-e", f"CONSOLE={self.scheme}://console.{self.domain}/", "-e", f"EDGE={edge}", *(["-e", "WAKE=1"] if self.wake else [])] if signed else []
        proc = subprocess.Popen(
            ["docker", "run", "--rm", "-i", "--init", "--name", box, "--label", "binaos.max-age=10800", "--log-driver", "none", "--user", f"{own.st_uid}:{own.st_gid}",
             "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", f"TZ={os.environ.get('TZ') or 'Asia/Jerusalem'}", *env,
             "--memory", "1200m", "--cpus", "2", "--cpu-shares", self.shares, "--network", "traefik-network",
             "-v", f"{host}/apps/design/capture:/cam:ro", "-v", f"{host}/data/design:/out", "-v", f"{host}/data/design/inbox:/src:ro",
             "--entrypoint", "python3", image, "-u", "/cam/camera.py", "/out"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        said: list[str] = []
        threading.Thread(target=lambda: said.extend(re.sub(r"https?://\S+", "<link>", x.strip()) for x in proc.stderr), daemon=True).start()
        try:
            proc.stdin.write(link + "\n" + json.dumps({"screens": screens}, ensure_ascii=False))
            proc.stdin.close()
            for line in proc.stdout:
                with contextlib.suppress(ValueError):
                    each(json.loads(line))
            code = proc.wait(30)
        finally:
            docker("rm", "-f", box)
        return "" if code == 0 else f"the camera ended ({code}): {why_of(said)}"


def why_of(said: list[str]) -> str:
    """The line of a fallen run that says why: the error's own, and not what stands after it (a browser's error ends with
    a call log and an empty line, and nine runs of one picture said «ended (1):» and nothing, 2026-12-29)."""
    lines = [x for x in said if x]
    named = [x for x in lines if re.match(r"[\w.]*(Error|Exception|Exit|Interrupt)\b", x)]
    return (named or lines or ["it said nothing"])[-1][:200]


def spec(p: dict, s: dict) -> dict:
    """A declared screen as the camera takes it, with what is written beside its picture."""
    base = {"project": p["id"], "section": s["section"], "kind": "live" if s.get("tile") or s.get("entry") else "site"}
    out = {**s, "id": f"{p['id']}/{s['id']}", "meta": {**base, "name": s["name"], "frame": s["id"]}}
    if s.get("tile") and s["tile"] != "-":
        out["embed"] = alias_embed(s)
    out["states"] = [{**x, "id": f"{p['id']}/{s['id']}~{x['id']}", "meta": {**base, "name": x["name"], "frame": f"{s['id']}~{x['id']}"}} for x in s.get("states", [])]
    return out


def file_spec(p: dict, f: dict, at: Path) -> dict:
    ext = at.suffix.lower()
    kind = "picture" if ext in PICTURES else "film" if ext in FILMS else "mock"
    # a page that says how wide a phone is was drawn for one; one that does not is a desktop's
    phone = kind == "mock" and re.search(rb'name=["\']?viewport', at.read_bytes()[:20000])
    prof = f.get("profiles") or (["phone"] if phone else ["desktop"])
    return {"id": f"{p['id']}/f-{f['id']}", "file": at.name, "as": kind, "profiles": prof,
            "meta": {"project": p["id"], "section": f["section"], "kind": kind, "name": f["name"], "frame": f"f-{f['id']}", "source": f.get("path") or f.get("drive")}}


@contextlib.contextmanager
def held():
    """One camera at a time on this DGO: it is a browser."""
    DATA.mkdir(parents=True, exist_ok=True)
    f = os.open(DATA / ".lock", os.O_CREAT | os.O_RDONLY, 0o644)
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # a silent wait looks stuck, and is started again (DGO-4602)
            now = docker("ps", "--filter=name=design-camera-", "--format", "{{.Names}}, {{.Status}}").strip()
            print(f"the camera is busy ({now or 'another capture'}); this one is in line and goes in by itself — do not run it again", file=sys.stderr, flush=True)
            fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        os.close(f)


def capture(names: list[str], what: set[str], only: str | None = None, wake: bool = False) -> int:
    """→ how many screens did not come. A project that could not be taken at all says why in run.json."""
    every = plan()
    lost = [n for n in names if n not in {p["id"] for p in every}]
    if lost:
        raise SystemExit(f"no such project: {', '.join(lost)} — `./dgo design plan` lists them")
    bad, unmet = 0, set(only.split(",")) if only else set()
    with contextlib.suppress(OSError):           # what a manager sees is in it: the checkout's owner and root alone
        DATA.mkdir(parents=True, exist_ok=True)
        DATA.chmod(0o700)
    (DATA / "inbox").mkdir(exist_ok=True)
    ours(DATA / "inbox")
    browser = Browser(wake)
    for p in [p for p in every if not names or p["id"] in names]:
        with held():
            started, order, seen, came = stamp(), {}, set(), set()
            screens = [spec(p, s) for s in p.get("screens", [])] if "screens" in what else []
            if "files" in what:
                for f in files_of(p):
                    at = brought(f)
                    if at:
                        screens.append(file_spec(p, f, at))
                    else:
                        say(f"  – {p['id']}: «{f['name']}» is not on this DGO")
            for n, s in enumerate(screens):
                for m, x in enumerate([s, *s.get("states", [])]):
                    order.setdefault(x["id"], n * 100 + m)
            if only:
                screens = [s for s in screens if s["id"].partition("/")[2] in only.split(",")]
                unmet -= {s["id"].partition("/")[2] for s in screens}
            if not screens:
                continue
            # the project first: its screens show as they come
            write(DATA / "live" / p["id"] / "project.json", {**{k: p.get(k) for k in ("id", "name", "kind", "group", "icon", "order", "sections", "from", "app")}, "at": started})
            state = {"project": p["id"], "at": started, "done": 0, "of": sum(len(s.get("profiles") or ["", ""]) * (1 + len(s.get("states", [])) + int(s.get("crawl") or 0) // 2) for s in screens)}
            write(DATA / "run.json", state)
            tally, last = {"ok": 0, "bad": 0, "worst": 0.0}, {"why": ""}
            meta_of = {x["id"]: x["meta"] for s in screens for x in [s, *s.get("states", [])]}

            def each(line):
                state["done"] += 1
                write(DATA / "run.json", state)
                (DATA / "beat").touch()
                key = f"{line['id'].partition('/')[2]}/{line['profile']}"
                if not line.get("ok"):
                    tally["bad"] += 1
                    last["why"] = str(line.get("why") or "")[:200]
                    say(f"  ✗ {p['id']} {key}: {line.get('why')}")
                    return
                tally["ok"] += 1
                tally["worst"] = max(tally["worst"], line.get("diff") or 0)
                seen.add(key)
                came.add(key.replace("/", "~").split("~")[0] + "/" + line["profile"])
                meta = meta_of.get(line["id"]) or {**meta_of[line["of"]], "name": line["name"], "frame": line["id"].partition("/")[2]}
                write(DATA / "live" / line["id"] / line["profile"] / "meta.json",
                      {**meta, "profile": line["profile"], "w": line["w"], "h": line["h"], "at": stamp(), "diff": line.get("diff"), "play": line.get("play"),
                       "order": order.get(line["id"], order.get(line.get("of") or "", 0) + 50 + line.get("n", 0)), "title": line.get("title", "")})

            why = ""
            for n in range(0, len(screens), SLICE):
                why = browser.take(screens[n:n + SLICE], each) or why
            if not only and "screens" in what and not why and tally["ok"]:
                for meta in (DATA / "live" / p["id"]).glob("*/*/meta.json"):
                    doc, key = read(meta, {}), f"{meta.parent.parent.name}/{meta.parent.name}"
                    # gone from the product = the screen it is a part of came, and it did not: an app that is asleep says nothing
                    if key not in seen and key.replace("/", "~").split("~")[0] + "/" + meta.parent.name not in came:
                        continue
                    if doc.get("kind") in ("live", "site") and bool(doc.get("stale")) == (key in seen):
                        write(meta, {**doc, "stale": key not in seen})
            write(DATA / "run.json", {**state, "ended": stamp(), "ok": tally["ok"], "bad": tally["bad"], "why": why or ("" if tally["ok"] else last["why"])})
            os.utime(DATA / "live" / p["id"] / "project.json")
            bad += tally["bad"] + (1 if why else 0)
            say(f"{p['id']}: {tally['ok']} screens" + (f", {tally['bad']} did not come" if tally["bad"] else "") + (f" — {why}" if why else "") + f" · furthest from the live one: {tally['worst'] * 100:.1f}%")
    # a name that is no screen took nothing and ended 0, which read as «taken» (2026-12-30)
    for n in sorted(unmet):
        say(f"  ✗ no such screen: {n}" + (f" — a state is taken with its screen: --only {n.partition('~')[0]}" if "~" in n else ""))
    return bad + len(unmet)


def put(pid: str, name: str, file: str, section: str | None) -> int:
    doc = read(DATA / "live" / pid / "project.json")
    if not doc:
        raise SystemExit(f"there is no project «{pid}» yet — `./dgo design list`")
    ids = [s["id"] for s in doc["sections"]]
    section = section or ("mocks" if "mocks" in ids else ids[-1])
    if section not in ids:
        raise SystemExit(f"no section «{section}» in «{pid}»: {', '.join(ids)}")
    at = Path(file).resolve()
    if not at.is_file():
        raise SystemExit(f"no such file: {file}")
    f = {"id": "p" + hashlib.sha256((pid + name).encode()).hexdigest()[:9], "section": section, "name": name, "path": str(at)}
    browser, got = Browser(waited=True), []
    with held():
        s = file_spec({"id": pid}, f, brought(f))
        why = browser.take([s], got.append)
    for line in got:
        if line.get("ok"):
            write(DATA / "live" / line["id"] / line["profile"] / "meta.json", {**s["meta"], "source": at.name, "profile": line["profile"], "w": line["w"], "h": line["h"], "at": stamp(),
                                                                                "diff": line.get("diff"), "play": line.get("play"), "order": 9000, "title": line.get("title", "")})
            os.utime(DATA / "live" / pid / "project.json")
            say(f"{line['id'].partition('/')[2]}/{line['profile']}")
    if why or not got or not all(x.get("ok") for x in got):
        raise SystemExit(why or (got[0].get("why") if got else "the camera said nothing"))
    return 0


def free_mb() -> int:
    return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(encoding="ascii"))[1]) // 1024


def answer(req: Path) -> None:
    """One request of the screen's: taken, or it says why not — and either way it does not stand before the next one."""
    if free_mb() < NEEDS_MB:                     # it waits its turn, and says for what
        write(req, {**read(req, {}), "why": "אין כרגע מספיק זיכרון פנוי במחשב"})
        return
    at, why = req.stat().st_mtime_ns, ""
    try:
        capture([req.stem], {"screens"}, wake=True)
    except (Exception, SystemExit) as e:         # noqa: BLE001 — said on the screen that asked
        why = str(e)[:300] or type(e).__name__
        say(f"! {req.stem}: {why}")
        write(DATA / "run.json", {"project": req.stem, "at": stamp(), "ended": stamp(), "why": why})
    with contextlib.suppress(OSError):
        if req.stat().st_mtime_ns == at:         # asked again meanwhile: once more
            req.unlink()


def wait() -> int:
    """What the screen asked for, within half a minute; and between 03:00 and 05:00 every project's screens, once."""
    night = read(DATA / "night.json", {}).get("day", "")
    while True:
        try:
            (DATA / "beat").touch()
            for req in sorted((DATA / "want").glob("[!.]*.json"), key=lambda p: p.stat().st_mtime):
                answer(req)
            t = time.localtime()
            day = time.strftime("%Y-%m-%d", t)
            if 3 <= t.tm_hour < 5 and night != day:
                night = day
                write(DATA / "night.json", {"day": day})
                for p in plan():                 # one that fails takes nobody with it
                    try:
                        capture([p["id"]], {"screens"})
                    except (Exception, SystemExit) as e:      # noqa: BLE001
                        say(f"! {p['id']}: {str(e)[:300]}")
        except (Exception, SystemExit) as e:     # noqa: BLE001 — a bad declaration is said, and the runner stays
            say(f"! {type(e).__name__}: {str(e)[:300]}")
        time.sleep(20)


def main(argv: list[str]) -> int:
    verb, args = (argv[0], argv[1:]) if argv else ("plan", [])

    def opt(name):
        if name in args:
            i = args.index(name)
            v = args[i + 1]
            del args[i:i + 2]
            return v
        return None
    if verb == "plan":
        for p in plan():
            if not args or p["id"] in args:
                say(f"{p['id']:<20} {p['name']['he']} — {len(p.get('screens', []))} screens, {len(p.get('files', []))} files ({p['from']})")
        return 0
    if verb == "capture":
        what = {w for w in ("screens", "files") if f"--{w}" in args} or {"screens", "files"}
        only = opt("--only")
        return 1 if capture([a for a in args if not a.startswith("--")], what, only, "--wake" in args) else 0
    if verb == "put":
        section = opt("--section")
        if len(args) != 3:
            raise SystemExit("usage: dgo design put <project> <name> <file> [--section <id>]")
        return put(args[0], args[1], args[2], section)
    if verb == "wait":
        return wait()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
