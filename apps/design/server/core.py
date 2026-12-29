"""core — a design is the live screen, and over it the list of what was changed (DGO-4451).

Two writers, two places, never one file between them:

    live/<project>/project.json                     the runner's (capture/run.py): the project, its sections
    live/<project>/<frame>/<profile>/               … a screen as it was last taken from the product:
         live.html · thumb.webp · meta.json
    assets/<sha>.<ext>                              … every file the pages need, each once
    edits/<project>.json                            this server's: the changes, the copies and the names a person gave
    want.json                                       this server's: what the runner is asked to take again

So a screen taken again takes nothing from anybody: the changes are laid over the NEW screen by whoever draws it
(static/draw.js), each finding its part by the path it was made on and by what the part looked like. A change is never
deleted: it is `open`, `undone`, `sent` (Azaria was asked to build it) or `done` (built: it is laid no more over a screen
taken after that).
"""
from __future__ import annotations

import html.parser
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from pathlib import Path

NAME = re.compile(r"[a-z0-9][a-z0-9._~-]{0,120}")
ASSET = re.compile(r"[0-9a-f]{20}\.[a-z0-9]{1,5}")
KINDS = {"style", "text", "hide", "css", "html", "attr", "order"}
#: what a change to an attribute may touch: a picture's address or a word a person reads, never what a part DOES
ATTRS = {"src", "alt", "title", "placeholder", "value", "aria-label", "d", "viewBox", "fill", "stroke"}
PROP = re.compile(r"-{0,2}[a-z][a-z0-9-]{0,60}")
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
MERGE_S = 90


class Bad(Exception):
    """What was asked for is not a thing one can ask for."""


class Missing(Exception):
    """There is no such thing here."""


class Broken(Exception):
    """What is kept cannot be read: said, and left as it is."""


class Forbidden(Exception):
    """Not theirs to do."""


def write(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def kept(path: Path) -> dict:
    """What people changed: absent is empty, and unreadable is an error — an empty answer here would be written over it."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Broken(f"הקובץ {path.name} של השינויים לא נקרא, ולכן שום שינוי לא נשמר עליו ({e})") from e
    if not isinstance(doc, dict):
        raise Broken(f"הקובץ {path.name} של השינויים אינו מה שהוא צריך להיות")
    return doc


def opens(path: str = "") -> str:
    """The one link a person is given for a place here (/go/<app>.<DGO>/…); "" where no console has a public name."""
    hub, own = ((os.environ.get(k) or "").strip().rstrip("/") for k in ("CONSOLE_PUBLIC_URL", "CONSOLE_BASE_URL"))
    office = (os.environ.get("DGO_OFFICE_ID") or "").strip()
    if own and not own.endswith("localhost"):
        at, name = own, "design"
    elif hub and office:
        at, name = hub, f"design.{office}"
    else:
        return ""
    return f"{at if '://' in at else 'https://' + at}/go/{name}" + ("/" + urllib.parse.quote(path, safe="/~") if path else "")


def named(s, what="name") -> str:
    if not isinstance(s, str) or not NAME.fullmatch(s) or ".." in s:
        raise Bad(f"{what}: small Latin letters, digits and . _ ~ -")
    return s


def words(v, most: int, what: str, need=True) -> str:
    if v is None and not need:
        return ""
    if not isinstance(v, str) or (need and not v.strip()):
        raise Bad(f"{what} is missing")
    if len(v) > most:
        raise Bad(f"{what}: at most {most} characters")
    return v


class Store:
    def __init__(self, root: str, publish=None):
        self.root, self.publish, self.lock = Path(root), publish, threading.RLock()
        self.seen: dict[str, tuple] = {}

    # ── what the runner took ─────────────────────────────────────────────────────────────────────
    def projects(self) -> list[dict]:
        out = []
        for p in sorted((self.root / "live").glob("*/project.json")):
            doc = read(p, None)
            if doc and doc.get("id") == p.parent.name:
                out.append(doc)
        return sorted(out, key=lambda d: (d.get("order", 500), d["id"]))

    def project(self, pid: str) -> dict:
        doc = read(self.root / "live" / named(pid, "project") / "project.json", None)
        if not doc:
            raise Missing(f"there is no project «{pid}»")
        return doc

    def frames(self, pid: str) -> list[dict]:
        """Every frame of a project: the taken ones, and the copies a person made of them."""
        base, edits = self.root / "live" / named(pid, "project"), self.edits(pid)
        out = []
        for meta in sorted(base.glob("*/*/meta.json")):
            stamp = meta.stat().st_mtime_ns
            kept = self.seen.get(str(meta))
            doc = kept[1] if kept and kept[0] == stamp else read(meta, None)
            if not doc:
                continue
            self.seen[str(meta)] = (stamp, doc)
            key = f"{meta.parent.parent.name}/{meta.parent.name}"
            out.append({**doc, "key": key, **edits["frames"].get(key, {})})
        have = {f["key"]: f for f in out}
        for key, made in edits["made"].items():
            of = have.get(made["of"])
            if of and not made.get("gone"):
                out.append({**of, "key": key, "of": made["of"], "name": made["name"], "made": True, "by": made["by"], "made_at": made["at"],
                            "section": made.get("section") or of["section"], "order": of.get("order", 0) + .5, **edits["frames"].get(key, {})})
        return [f for f in out if not f.get("hidden")]

    def frame(self, pid: str, key: str) -> dict:
        f = next((x for x in self.frames(pid) if x["key"] == key), None)
        if not f:
            raise Missing(f"there is no screen «{key}» in «{pid}»")
        return f

    def place(self, pid: str, key: str) -> Path:
        made = self.edits(pid)["made"].get(key)
        frame, _, profile = (made["of"] if made else key).partition("/")
        return self.root / "live" / named(pid, "project") / named(frame, "screen") / named(profile, "profile")

    def page(self, pid: str, key: str) -> str:
        try:
            return (self.place(pid, key) / "live.html").read_text(encoding="utf-8")
        except OSError:
            raise Missing(f"there is no page of «{key}»") from None

    def asset(self, name: str) -> Path:
        path = self.root / "assets" / name
        if not ASSET.fullmatch(name) or not path.is_file():
            raise Missing("there is no such file")
        return path

    # ── what a person, or Azaria, changed ─────────────────────────────────────────────────────────
    def edits(self, pid: str) -> dict:
        doc = kept(self.root / "edits" / f"{named(pid, 'project')}.json")
        return {"rev": doc.get("rev", 0), "ops": doc.get("ops", []), "made": doc.get("made", {}), "frames": doc.get("frames", {}), "asks": doc.get("asks", [])}

    def _keep(self, pid: str, doc: dict) -> dict:
        doc["rev"] = doc.get("rev", 0) + 1
        write(self.root / "edits" / f"{pid}.json", doc)
        return doc

    def _said(self, kind: str, title: str, pid: str, **data):
        if self.publish:
            self.publish(kind, title, {"project": pid, **data}, pid)

    def rev(self, pid: str) -> dict:
        base = self.root / "live" / named(pid, "project")
        try:
            at = (base / "project.json").stat().st_mtime
        except OSError:
            raise Missing(f"there is no project «{pid}»") from None
        return {"rev": self.edits(pid)["rev"], "live": round(at, 1)}

    def laid(self, pid: str, key: str | None = None, frame: dict | None = None) -> list[dict]:
        """The changes that are laid over a screen: its own and the project's, but not the built ones it already shows."""
        out = []
        for op in self.edits(pid)["ops"]:
            if op["state"] == "undone" or (key and op["key"] not in (key, "*")):
                continue
            if op["state"] == "done" and (not frame or frame.get("at", "") >= op.get("done_at", "")):
                continue
            out.append(op)
        return out

    def listed(self) -> list[dict]:
        out = []
        for p in self.projects():
            frames = [f for f in self.frames(p["id"])]
            if not frames:                       # an app whose screens did not come yet is no card
                continue
            waits = [o for o in self.edits(p["id"])["ops"] if o["state"] in ("open", "sent")]
            live = sorted((f for f in frames if f.get("kind") == "live" and not f.get("stale")), key=lambda f: f.get("order", 0))
            cover = [next((f["key"] for f in (live or frames) if f["profile"] == prof), None) for prof in ("phone", "desktop")]
            out.append({**{k: p.get(k) for k in ("id", "name", "group", "icon", "order", "kind")}, "frames": len(frames), "live": len(live),
                        "changes": len(waits), "cover": cover, "at": max((f.get("at", "") for f in live), default="")})
        return out

    def shown(self, pid: str) -> dict:
        p, e = self.project(pid), self.edits(pid)
        return {**p, "frames": self.frames(pid), "ops": e["ops"][-600:], "asks": e["asks"][-20:], **self.rev(pid), "wanted": self.wanted(pid)}

    def change(self, pid: str, body: dict, by: str) -> dict:
        self.project(pid)
        kind = body.get("kind")
        if kind not in KINDS:
            raise Bad("kind: " + " | ".join(sorted(KINDS)))
        key = body.get("key") or ""
        if key == "*":
            if kind != "css":
                raise Bad("a change to the whole project is css")
        else:
            self.frame(pid, key)
        sel = words(body.get("sel"), 2000, "sel", need=kind != "css")
        prop = words(body.get("prop"), 64, "prop", need=kind in ("style", "attr"))
        if kind == "style" and not PROP.fullmatch(prop):
            raise Bad("prop: the name of a CSS property")
        if kind == "attr" and prop not in ATTRS:
            raise Bad("attr: " + " | ".join(sorted(ATTRS)))
        to = words(body.get("to"), 200_000 if kind in ("html", "attr") else 20_000, "to", need=kind in ("css", "html"))
        hint = body.get("hint") if isinstance(body.get("hint"), dict) else {}
        op = {"id": secrets.token_hex(5), "key": key, "kind": kind, "sel": sel, "prop": prop, "to": to,
              "from": words(body.get("from"), 20_000, "from", need=False), "hint": {k: str(v)[:160] for k, v in hint.items() if k in ("tag", "cls", "text", "label")},
              "note": words(body.get("note"), 300, "note", need=False), "by": by, "at": stamp(), "state": "open"}
        with self.lock:
            doc = self.edits(pid)
            last = next((o for o in reversed(doc["ops"]) if o["state"] == "open"), None)
            same = last and kind in ("style", "text", "attr") and all(last[k] == op[k] for k in ("key", "kind", "sel", "prop", "by"))
            if same and age(last["at"]) < MERGE_S:      # one slide of a thumb is one change, not forty
                last.update(to=op["to"], at=op["at"], note=op["note"] or last["note"])
                op = last
            else:
                doc["ops"].append(op)
            self._keep(pid, doc)
        self._said("design.changed", f"{hint.get('label') or key}: {prop or kind}", pid, key=key, op=op["id"])
        return op

    def turn(self, pid: str, ids: list[str], state: str, by: str, **more) -> list[dict]:
        """Changes to another state; the ids that are not there are said."""
        if state not in ("open", "undone", "sent", "done"):
            raise Bad("state: open | undone | sent | done")
        self.project(pid)
        with self.lock:
            doc = self.edits(pid)
            have = {o["id"]: o for o in doc["ops"]}
            lost = [i for i in ids if i not in have]
            if lost or not ids:
                raise Missing("no such change: " + ", ".join(lost or ["—"]))
            for i in ids:
                have[i].update(state=state, turned_by=by, turned_at=stamp(), **more)
                if state == "done":
                    have[i]["done_at"] = stamp()
            self._keep(pid, doc)
        self._said("design." + state, f"{len(ids)} × {state}", pid)
        return [have[i] for i in ids]

    def copy(self, pid: str, of: str, name: str, by: str) -> dict:
        """Another version of a screen beside it: the same page and its changes, and from here on its own."""
        src = self.frame(pid, named(of.partition("/")[0]) + "/" + named(of.partition("/")[2]))
        with self.lock:
            doc = self.edits(pid)
            root = doc["made"].get(of, {}).get("of") or of
            frame, _, profile = root.partition("/")
            key = f"{frame[:80]}~v{secrets.token_hex(3)}/{profile}"
            doc["made"][key] = {"of": root, "name": words(name or f"{src['name']} · 2", 120, "name"), "by": by, "at": stamp(), "section": src["section"]}
            again: dict[str, str] = {}           # a part that was added carries its change's id in its name
            for o in [o for o in doc["ops"] if o["key"] == of and o["state"] in ("open", "sent")]:
                again[o["id"]] = secrets.token_hex(5)
                sel = re.sub(r'(data-dnew=")([0-9a-f]+)-', lambda m: m[1] + again.get(m[2], m[2]) + "-", o["sel"])
                doc["ops"].append({**o, "id": again[o["id"]], "key": key, "sel": sel, "state": "open"})
            self._keep(pid, doc)
        self._said("design.copied", doc["made"][key]["name"], pid, key=key)
        return self.frame(pid, key)

    def rename(self, pid: str, key: str, body: dict) -> dict:
        f = self.frame(pid, key)
        with self.lock:
            doc = self.edits(pid)
            if body.get("gone"):
                if not f.get("made"):
                    raise Bad("a screen of the product is not removed here: it is gone when the product no longer shows it")
                doc["made"][key]["gone"] = True
                for o in doc["ops"]:             # nothing waits on a screen that is not there
                    if o["key"] == key and o["state"] == "open":
                        o.update(state="undone", turned_at=stamp())
            else:
                doc["frames"].setdefault(key, {})["name"] = words(body.get("name"), 120, "name")
            self._keep(pid, doc)
        return {"key": key, "gone": bool(body.get("gone"))}

    def ask(self, pid: str, row: dict) -> dict:
        with self.lock:
            doc = self.edits(pid)
            doc["asks"] = (doc["asks"] + [row])[-60:]
            self._keep(pid, doc)
        return row

    # ── what the runner is asked for ───────────────────────────────────────────────────────────────
    def want(self, pid: str, by: str) -> dict:
        self.project(pid)
        write(self.root / "want" / f"{pid}.json", {"by": by, "at": stamp()})
        return self.wanted(pid)

    def wanted(self, pid: str) -> dict | None:
        run = read(self.root / "run.json", {})
        if run.get("project") == pid and not run.get("ended"):
            return {"state": "running", "done": run.get("done", 0), "of": run.get("of", 0)}
        asked = read(self.root / "want" / f"{named(pid, 'project')}.json", None)
        if asked:
            return {"state": "waiting", "why": asked.get("why", "")}
        if run.get("project") == pid and run.get("why") and age(run.get("ended", "")) < 1800:
            return {"state": "failed", "why": run["why"]}
        return None

    # ── a page, read without a browser: what `find` answers Azaria ─────────────────────────────────
    def find(self, pid: str, key: str, text: str, most: int = 20) -> list[dict]:
        self.frame(pid, key)
        t = Tree()
        t.feed(self.page(pid, key))
        want, out = " ".join(text.split()).lower(), []
        for n in t.nodes:
            hay = " ".join((n.own + " " + n.attrs.get("aria-label", "") + " " + n.attrs.get("placeholder", "")).split()).lower()
            mark = f"{n.tag}#{n.attrs.get('id', '')}.{'.'.join(n.attrs.get('class', '').split())}".lower()
            if want in hay or (want.startswith((".", "#")) and re.search(re.escape(want) + r"(?![\w-])", mark)):
                out.append({"sel": n.path(), "tag": n.tag, "cls": n.attrs.get("class", ""), "text": " ".join(n.own.split())[:120]})
                if len(out) >= most:
                    break
        return out


class Node:
    __slots__ = ("tag", "attrs", "up", "kids", "own", "shadow", "nth")

    def __init__(self, tag, attrs, up):
        self.tag, self.attrs, self.up, self.kids, self.own, self.shadow, self.nth = tag, attrs, up, {}, "", False, 1

    def path(self) -> str:
        """The same path static/draw.js makes: a name of its own, else its place among its kind."""
        out, n = [], self
        while n and n.tag != "#":
            if n.shadow:
                out.append(">>>")
                n = n.up
                continue
            if re.fullmatch(r"[A-Za-z][\w-]*", n.attrs.get("id", "")):
                out.append("#" + n.attrs["id"])
                while n and n.tag != "#" and not n.shadow:
                    n = n.up
                continue
            out.append(n.tag if n.tag in ("html", "body", "head") else f"{n.tag}:nth-of-type({n.nth})")
            n = n.up
        return " > ".join(reversed(out)).replace(" > >>> > ", " >>> ").replace(">>> > ", ">>> ")


class Tree(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.at, self.nodes = Node("#", {}, None), []

    def handle_starttag(self, tag, attrs):
        d = {k: v or "" for k, v in attrs}
        n = Node(tag, d, self.at)
        n.shadow = tag == "template" and "shadowrootmode" in d
        self.at.kids[tag] = self.at.kids.get(tag, 0) + 1
        n.nth = self.at.kids[tag]
        if tag not in ("html", "head", "style", "link", "meta", "title") and not n.shadow:
            self.nodes.append(n)
        if tag not in VOID:
            self.at = n

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        n = self.at
        while n and n.tag not in (tag, "#"):
            n = n.up
        if n and n.tag == tag:
            self.at = n.up

    def handle_data(self, data):
        if self.at.tag not in ("style", "script"):
            self.at.own += data


def stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def age(at: str) -> float:
    try:
        import calendar
        return time.time() - calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return 1e9
