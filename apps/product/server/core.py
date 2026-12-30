"""core — «מוצרים»: every product of the organization in one place, and in each everything there is to manage in it
(DGO-4345).

THE SHAPE. The organization (the business «זהות» names: `GET /api/brand`, never a copy of its name here) → its
products → each product's sections → each section's items.

- A PRODUCT is a declaration, `apps/product/products/<id>.json`: its name, one line about it, its mark, its sections.
- A SECTION is a declaration too: a kind of `products/sections.json` (base, pricing, brand, character, pages, posters,
  films, content) or a name of the product's own. A product gains one with no code.
- An ITEM of a section is a line of text, a file (a path in the repo or the drive), a link, or a work item (a Plane
  ref), with a state: `live` (olive, it is well) · `draft` (sky, in motion) · `plan` (quiet, only planned) ·
  `missing` (plum, a person has to act).

WHERE IT IS KEPT. The declarations are read-only defaults, read from the app's own folder on every request (they are
a few kilobytes). What a person adds or changes — a product, a section, an item, an item's state — is kept in ONE
file on the app's store (data/product/state/catalog.json), and laid over the declarations when they are read. So a
declaration changed in git reaches the screen at once, and a person's change survives a new container, an update
and a changed declaration. A change that names an item the declaration no longer has is kept and counted
(`orphans`), never applied to another item.

AN ITEM'S ID is `<product>/<section>/<id>`: a declared item's id is the first 8 hex of sha1 over its product,
section and text (stable while its text is), a person's item gets a random one. Nothing here writes into another
app: a file's path and a work item's ref are pointers, opened where they live.
"""
from __future__ import annotations

import contextlib
import glob
import hashlib
import http.client
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

STATES = ("live", "draft", "plan", "missing")
KINDS = ("text", "file", "link", "item")
STATE_HE = {"live": "חי", "draft": "טיוטה", "plan": "מתוכנן", "missing": "חסר"}
STATE_EN = {"live": "live", "draft": "draft", "plan": "planned", "missing": "missing"}
_ID = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
#: the app's own paths: a product of one of these names would be answered by the server before its screen
RESERVED = frozenset({"api", "static", "healthz"})
_REF = re.compile(r"^[A-Z][A-Z0-9]{0,15}(-[0-9]{1,7})?$")
_ITEM_REF = re.compile(r"-[0-9]+$")
TEXT_MAX = 300
NAME_MAX = 40
LINE_MAX = 200
#: a store a person fills by hand: far above any real catalog, low enough that a runaway caller cannot fill the disk
MAX_PRODUCTS, MAX_SECTIONS, MAX_ITEMS = 100, 400, 5000


class Bad(ValueError):
    """A request the catalog refuses, in words a person reads (400)."""


class Missing(LookupError):
    """A product, section or item that is not there (404)."""


class Forbidden(Exception):
    """A change the asker may not make (403) — the app's own refusal, never Python's PermissionError, which is a disk
    that refused a write (500)."""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def seed_id(product: str, kind: str, text: str) -> str:
    return hashlib.sha1(f"{product}/{kind}/{text}".encode("utf-8")).hexdigest()[:8]


def _name(v, fallback: str = "") -> dict:
    if isinstance(v, dict):
        he = str(v.get("he") or v.get("en") or fallback)
        return {"he": he, "en": str(v.get("en") or he)}
    s = str(v or fallback)
    return {"he": s, "en": s}


def check_item(body: dict) -> dict:
    """An item as a person sends it → the item kept, or Bad with the reason."""
    t = str(body.get("t") or "").strip()
    if not t:
        raise Bad("לפריט צריך טקסט")
    if len(t) > TEXT_MAX:
        raise Bad(f"טקסט של פריט הוא עד {TEXT_MAX} תווים")
    k = str(body.get("k") or "text")
    if k not in KINDS:
        raise Bad(f"סוג פריט הוא אחד מ־{', '.join(KINDS)}")
    s = str(body.get("s") or "plan")
    if s not in STATES:
        raise Bad(f"מצב פריט הוא אחד מ־{', '.join(STATES)}")
    item = {"t": t, "k": k, "s": s}
    ref, u = str(body.get("ref") or "").strip(), str(body.get("u") or "").strip()
    if k == "link":
        if not re.match(r"^https?://[^\s<>\"']+$", u) or len(u) > 1000:
            raise Bad("קישור הוא כתובת http או https")
        item["u"] = u
    elif k == "item":
        if not _REF.match(ref):
            raise Bad("פריט עבודה הוא מזהה כמו DGO-4345 (או שם פרויקט כמו DGO)")
        item["ref"] = ref
    elif k == "file":
        if not ref or len(ref) > TEXT_MAX or any(c in ref for c in "\n\r\t\0") or ".." in ref.split("/"):
            raise Bad("קובץ הוא נתיב בריפו או בכונן, בלי ..")
        item["ref"] = ref
    elif ref or u:
        raise Bad("שורת טקסט לא מצביעה על כלום — לקובץ, לקישור או לפריט בוחרים את הסוג")
    return item


class Store:
    """The person's changes, ONE JSON file written whole (a temp file and a rename: never half a file)."""

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.RLock()
        self.data = self._read()

    @staticmethod
    def empty() -> dict:
        return {"version": 1, "products": [], "sections": [], "items": [], "states": {}}

    def _read(self) -> dict:
        if self.path == ":memory:" or not os.path.exists(self.path):
            return self.empty()
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)                         # a store that does not parse stops the app: never overwritten
        if not isinstance(data, dict) or data.get("version") != 1:
            raise RuntimeError(f"{self.path} is not a catalog of version 1 — read it before anything writes it")
        base = self.empty()
        base.update({k: data.get(k, base[k]) for k in base})
        return base

    def draft(self) -> dict:
        """A copy to change: what is kept changes only once the copy is on disk (`save`)."""
        return json.loads(json.dumps(self.data))

    def save(self, data: dict) -> None:
        """Write the changed copy whole, THEN keep it: a write that fails leaves both the file and what is served as
        they were, and the caller's error says why (a 500, never a change that is gone at the next start)."""
        if self.path != ":memory:":
            folder = os.path.dirname(self.path) or "."
            os.makedirs(folder, exist_ok=True)
            tmp = os.path.join(folder, f".{os.path.basename(self.path)}.{os.getpid()}.tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self.path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.remove(tmp)
                raise
        self.data = data


class Brand:
    """Who the organization is, asked of «זהות» (`GET /api/brand`), kept 5 minutes. Only its name is taken."""

    TTL = 300

    def __init__(self, url: str, fetch=None):
        self.url = url
        self.fetch = fetch or self._get
        self.seen = (0.0, None)

    @staticmethod
    def _get(url: str) -> dict:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.loads(r.read(1 << 20).decode("utf-8"))

    def organization(self) -> dict:
        at, got = self.seen
        if got is not None and time.monotonic() - at < self.TTL:
            return got
        try:
            doc = self.fetch(self.url) if self.url else {}
            brand = doc.get("brand") if isinstance(doc, dict) else None
            if not isinstance(brand, dict) or not (brand.get("name") or brand.get("name_en")):
                raise ValueError("no name")
            got = {"name": _name({"he": brand.get("name"), "en": brand.get("name_en")}), "from": "brand"}
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
            # «זהות» away or empty: no name, said — never a name of our own (one place per thing)
            got = {"name": None, "from": "brand", "why": "«זהות» לא ענתה — שם הארגון נקרא משם"}
            self.seen = (time.monotonic() - self.TTL + 30, got)   # ask again in 30 s, not 5 minutes
            return got
        self.seen = (time.monotonic(), got)
        return got


class Catalog:
    def __init__(self, seeds: str, store: Store, brand: Brand | None = None, publish=None):
        self.seeds = seeds
        self.store = store
        self.brand = brand
        self.publish = publish or (lambda *a, **k: None)

    # ── the declarations ─────────────────────────────────────────────────────────────────────────────────────────
    def declared(self) -> tuple[dict, list, list]:
        """(sections.json, [product declarations], [problems]) — a file that does not parse is named, never fatal."""
        problems, products = [], []
        try:
            with open(os.path.join(self.seeds, "sections.json"), encoding="utf-8") as f:
                kinds = json.load(f)
        except (OSError, ValueError) as e:
            kinds = {"kinds": [], "links": {}}
            problems.append(f"sections.json: {e}")
        seen = set()
        for path in sorted(glob.glob(os.path.join(self.seeds, "*.json"))):
            if os.path.basename(path) == "sections.json":
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    p = json.load(f)
                if not isinstance(p, dict) or not _ID.match(str(p.get("id") or "")):
                    raise ValueError("`id` is missing or not lower-case letters, digits and '-'")
                if os.path.basename(path) != p["id"] + ".json":
                    raise ValueError(f"the file of `{p['id']}` is {p['id']}.json")
                if p["id"] in RESERVED:
                    raise ValueError(f"`{p['id']}` is a path of the app itself, never a product's id")
                if p["id"] in seen:
                    raise ValueError("declared twice")
                seen.add(p["id"])
                products.append(p)
            except (OSError, ValueError) as e:
                problems.append(f"{os.path.basename(path)}: {e}")
        return kinds, products, problems

    # ── the catalog as a person sees it: the declarations with the person's changes over them ────────────────────
    def build(self) -> dict:
        kinds_doc, declared, problems = self.declared()
        kinds = [k for k in kinds_doc.get("kinds") or [] if isinstance(k, dict) and k.get("id")]
        by_kind = {k["id"]: k for k in kinds}
        order = {k["id"]: i for i, k in enumerate(kinds)}
        item_link = str((kinds_doc.get("links") or {}).get("item") or "")
        with self.store.lock:
            st = json.loads(json.dumps(self.store.data))
        products, ids = [], set()
        for p in declared + [dict(q, added=True) for q in st["products"]]:
            if p["id"] in ids:
                continue
            ids.add(p["id"])
            secs = []
            for s in p.get("sections") or []:
                if isinstance(s, dict) and s.get("kind"):
                    secs.append({"kind": str(s["kind"]), "he": s.get("he"), "en": s.get("en"), "what": s.get("what"),
                                 "cast": s.get("cast") or [], "items": [], "_seed": list(s.get("items") or [])})
            for s in st["sections"]:
                if s["product"] == p["id"] and not any(x["kind"] == s["kind"] for x in secs):
                    secs.append({"kind": s["kind"], "he": s.get("he"), "en": s.get("en"), "what": s.get("what"),
                                 "cast": [], "items": [], "_seed": [], "added": True})
            for sec in secs:
                k = by_kind.get(sec["kind"]) or {}
                sec["name"] = _name({"he": sec.get("he") or k.get("he"), "en": sec.get("en") or k.get("en")},
                                    sec["kind"])
                sec["what"] = sec.get("what") or k.get("what") or ""
                used = set()
                for it in sec.pop("_seed"):
                    if not isinstance(it, dict) or not it.get("t"):
                        continue
                    iid = seed_id(p["id"], sec["kind"], str(it["t"]))
                    while iid in used:                   # the same text twice in one section: a second id
                        iid = hashlib.sha1(iid.encode()).hexdigest()[:8]
                    used.add(iid)
                    sec["items"].append(dict(it, id=iid))
                for it in st["items"]:
                    if it["product"] == p["id"] and it["section"] == sec["kind"]:
                        sec["items"].append({k2: v for k2, v in it.items() if k2 not in ("product", "section")})
                for it in sec["items"]:
                    over = st["states"].get(f"{p['id']}/{sec['kind']}/{it['id']}")
                    if over:
                        it["s"] = over["s"]
                        it["changed"] = {"by": over.get("by", ""), "at": over.get("at", "")}
                    if it.get("s") not in STATES:
                        it["s"] = "plan"
                    if it.get("k") == "item" and item_link and _ITEM_REF.search(str(it.get("ref") or "")):
                        it["link"] = item_link.replace("{ref}", str(it["ref"]))
                sec.update(self.sum(sec))
            # the declared kinds first, in sections.json's order, then the product's own in the order they came
            secs.sort(key=lambda s: (order.get(s["kind"], len(order)), 0))
            products.append({"id": p["id"], "name": _name(p.get("name"), p["id"]), "short": str(p.get("short") or ""),
                             "line": str(p.get("line") or ""), "state": str(p.get("state") or "live"),
                             "mark": p.get("mark") if isinstance(p.get("mark"), dict) else {},
                             # the apps it is made of, by their names in this DGO: what lies on its tables (showroom.py)
                             "show": [a for a in p.get("show") or [] if isinstance(a, str)],
                             "added": bool(p.get("added")), "sections": secs})
        # a change that names what the declarations no longer have is kept (the declaration may come back) and counted,
        # never moved to something else: a state of a gone item, a person's item or section of a gone section or product
        known = {(p["id"], s["kind"], i["id"]) for p in products for s in p["sections"] for i in s["items"]}
        secs_known = {(p["id"], s["kind"]) for p in products for s in p["sections"]}
        orphans = [key for key in st["states"] if tuple(key.split("/", 2)) not in known]
        orphans += [f"item {r['product']}/{r['section']}/{r['id']}" for r in st["items"]
                    if (r["product"], r["section"]) not in secs_known]
        orphans += [f"section {r['product']}/{r['kind']}" for r in st["sections"] if r["product"] not in ids]
        return {"kinds": kinds, "products": products, "problems": problems, "orphans": orphans}

    @staticmethod
    def sum(sec: dict) -> dict:
        """What a section amounts to: something missing calls a person; else a draft is in motion; else live; else
        only planned — the simulation's rule, the same on the screen."""
        n = {s: 0 for s in STATES}
        for it in sec["items"]:
            n[it["s"]] = n.get(it["s"], 0) + 1
        as_ = "missing" if n["missing"] else "draft" if n["draft"] else "live" if n["live"] else \
            "plan" if sec["items"] else ""
        return {"counts": n, "as": as_}

    def organization(self) -> dict:
        return self.brand.organization() if self.brand else {"name": None}

    # ── the reads ────────────────────────────────────────────────────────────────────────────────────────────────
    def list(self) -> dict:
        got = self.build()
        out = []
        for p in got["products"]:
            tot = {s: 0 for s in STATES}
            for s in p["sections"]:
                for k in STATES:
                    tot[k] += s["counts"][k]
            out.append({**{k: p[k] for k in ("id", "name", "short", "line", "state", "mark", "added")},
                        "counts": tot, "full": sum(1 for s in p["sections"] if s["as"] == "live"),
                        "sections": [{"kind": s["kind"], "name": s["name"], "as": s["as"], "n": len(s["items"])}
                                     for s in p["sections"]]})
        return {"organization": self.organization(), "kinds": got["kinds"], "products": out,
                "problems": got["problems"], "orphans": len(got["orphans"])}

    def product(self, pid: str) -> dict:
        got = self.build()
        for p in got["products"]:
            if p["id"] == pid:
                return {**p, "organization": self.organization(), "kinds": got["kinds"]}
        raise Missing(f"אין מוצר «{pid}»")

    def items(self) -> list:
        """Every item of every product, flat — what «חיפוש» reads (search.json)."""
        out = []
        for p in self.build()["products"]:
            for s in p["sections"]:
                for it in s["items"]:
                    out.append({"key": f"{p['id']}/{s['kind']}/{it['id']}", "product": p["id"], "section": s["kind"],
                                "product_name": p["name"]["he"], "section_name": s["name"]["he"], "t": it["t"],
                                "k": it.get("k", "text"), "s": it["s"], "state_he": STATE_HE[it["s"]],
                                "ref": it.get("ref", ""), "u": it.get("u", ""),
                                "at": (it.get("changed") or {}).get("at") or it.get("at", "")})
        return out

    # ── the writes: each one change, kept, then told on the stream ──────────────────────────────────────────────
    def _section(self, got: dict, pid: str, kind: str) -> tuple[dict, dict]:
        for p in got["products"]:
            if p["id"] == pid:
                for s in p["sections"]:
                    if s["kind"] == kind:
                        return p, s
                raise Missing(f"אין במוצר «{p['name']['he']}» מדור «{kind}»")
        raise Missing(f"אין מוצר «{pid}»")

    def add_product(self, body: dict, by: str) -> dict:
        pid = str(body.get("id") or "").strip().lower()
        if not _ID.match(pid):
            raise Bad("מזהה מוצר הוא אותיות לטיניות קטנות, ספרות ו־-, עד 32 (לדוגמה: kolnoa)")
        if pid in RESERVED:
            raise Bad(f"«{pid}» הוא נתיב של היישום עצמו — בוחרים מזהה אחר")
        name = _name(body.get("name") or {"he": body.get("he"), "en": body.get("en")})
        if not name["he"].strip() or len(name["he"]) > NAME_MAX or len(name["en"]) > NAME_MAX:
            raise Bad(f"שם מוצר הוא 1 עד {NAME_MAX} תווים")
        line = str(body.get("line") or "").strip()
        if len(line) > LINE_MAX:
            raise Bad(f"שורת המוצר היא עד {LINE_MAX} תווים")
        with self.store.lock:
            got = self.build()
            if any(p["id"] == pid for p in got["products"]):
                raise Bad(f"כבר יש מוצר «{pid}»")
            if any(p["name"]["he"] == name["he"].strip() for p in got["products"]):
                raise Bad(f"כבר יש מוצר בשם «{name['he'].strip()}»")
            if len(self.store.data["products"]) >= MAX_PRODUCTS:
                raise Bad(f"עד {MAX_PRODUCTS} מוצרים נוספים")
            # a new product opens with the base section: the one every product has
            row = {"id": pid, "name": {"he": name["he"].strip(), "en": name["en"].strip()}, "line": line,
                   "state": "draft", "mark": {}, "sections": [{"kind": "base", "items": []}], "by": by,
                   "at": now_iso()}
            data = self.store.draft()
            data["products"].append(row)
            self.store.save(data)
        self.publish("product.added", f"מוצר חדש: {row['name']['he']}", {"product": pid, "by": by}, f"{pid}/base")
        return self.product(pid)

    def add_section(self, pid: str, body: dict, by: str) -> dict:
        name = str(body.get("name") or body.get("he") or "").strip()
        kind = str(body.get("kind") or "").strip().lower()
        what = str(body.get("what") or "").strip()
        if len(name) > NAME_MAX or len(what) > LINE_MAX:
            raise Bad(f"שם מדור הוא עד {NAME_MAX} תווים, והתיאור עד {LINE_MAX}")
        with self.store.lock:
            got = self.build()
            p = next((q for q in got["products"] if q["id"] == pid), None)
            if p is None:
                raise Missing(f"אין מוצר «{pid}»")
            declared = {k["id"]: k for k in got["kinds"]}
            if not kind and name:
                # a name that IS a declared kind's name is that kind («תמחור» → pricing): one section, one word
                kind = next((k["id"] for k in got["kinds"] if name in (k.get("he"), k.get("en"))), "")
            if not kind and not name:
                raise Bad("למדור צריך שם, או סוג מוצהר (sections.json)")
            if not kind:
                n = len(p["sections"]) + 1
                while any(s["kind"] == f"s{n}" for s in p["sections"]):
                    n += 1
                kind = f"s{n}"
            if not _ID.match(kind):
                raise Bad("סוג מדור הוא אותיות לטיניות קטנות, ספרות ו־-")
            if kind not in declared and not name:
                raise Bad(f"«{kind}» אינו סוג מוצהר (sections.json) — למדור משלו צריך שם")
            if any(s["kind"] == kind for s in p["sections"]):
                raise Bad(f"כבר יש במוצר מדור «{(declared.get(kind) or {}).get('he') or kind}»")
            if name and any(name in (s["name"]["he"], s["name"]["en"]) for s in p["sections"]):
                raise Bad(f"כבר יש במוצר מדור בשם «{name}»")
            if len(self.store.data["sections"]) >= MAX_SECTIONS:
                raise Bad(f"עד {MAX_SECTIONS} מדורים נוספים")
            row = {"product": pid, "kind": kind, "by": by, "at": now_iso()}
            if kind not in declared:
                row.update({"he": name, "what": what})
            elif what:
                row["what"] = what
            data = self.store.draft()
            data["sections"].append(row)
            self.store.save(data)
        title = name if kind not in declared else declared[kind].get("he") or kind
        self.publish("product.section.added", f"מדור חדש ב{p['name']['he']}: {title}",
                     {"product": pid, "section": kind, "by": by}, f"{pid}/{kind}")
        return self.product(pid)

    def add_item(self, pid: str, kind: str, body: dict, by: str) -> dict:
        item = check_item(body)
        with self.store.lock:
            got = self.build()
            p, s = self._section(got, pid, kind)
            if any(i["t"] == item["t"] for i in s["items"]):
                raise Bad(f"כבר יש במדור פריט «{item['t']}»")
            if len(self.store.data["items"]) >= MAX_ITEMS:
                raise Bad(f"עד {MAX_ITEMS} פריטים נוספים")
            iid = "p" + secrets.token_hex(4)
            row = {"product": pid, "section": kind, "id": iid, **item, "by": by, "at": now_iso()}
            data = self.store.draft()
            data["items"].append(row)
            self.store.save(data)
        self.publish("product.item.added", f"{p['name']['he']} · {s['name']['he']}: {item['t']}",
                     {"product": pid, "section": kind, "item": iid, "k": item["k"], "s": item["s"], "by": by},
                     f"{pid}/{kind}")
        return {"product": pid, "section": kind, "item": dict(item, id=iid)}

    def find_item(self, sec: dict, which: str) -> dict:
        """An item by its id, or by words of its text when they name exactly one (the CLI's way: `item state dgo
        pricing מסלולים live`)."""
        hit = [i for i in sec["items"] if i["id"] == which]
        if not hit and which:
            hit = [i for i in sec["items"] if which in i["t"]]
        if len(hit) == 1:
            return hit[0]
        if not hit:
            raise Missing(f"אין במדור «{sec['name']['he']}» פריט «{which}»")
        raise Bad(f"«{which}» מתאים ל־{len(hit)} פריטים במדור — נותנים את המזהה: "
                  + ", ".join(f"{i['id']} ({i['t'][:30]})" for i in hit[:5]))

    def set_state(self, pid: str, kind: str, which: str, body: dict, by: str) -> dict:
        s_new = str(body.get("s") or "")
        if s_new not in STATES:
            raise Bad(f"מצב פריט הוא אחד מ־{', '.join(STATES)}")
        with self.store.lock:
            got = self.build()
            p, sec = self._section(got, pid, kind)
            it = self.find_item(sec, which)
            was = it["s"]
            if was == s_new:
                return {"product": pid, "section": kind, "item": it, "was": was, "changed": False}
            key = f"{pid}/{kind}/{it['id']}"
            data = self.store.draft()
            own = next((r for r in data["items"] if f"{r['product']}/{r['section']}/{r['id']}" == key), None)
            if own is not None:
                own["s"] = s_new
            # the override is kept for a person's item too: who changed it and when, the same for every item
            data["states"][key] = {"s": s_new, "was": was, "by": by, "at": now_iso()}
            self.store.save(data)
        self.publish("product.item.state", f"{p['name']['he']} · {sec['name']['he']}: «{it['t']}» "
                                           f"{STATE_HE[was]} ← {STATE_HE[s_new]}",
                     {"product": pid, "section": kind, "item": it["id"], "s": s_new, "was": was, "by": by},
                     f"{pid}/{kind}")
        return {"product": pid, "section": kind, "item": dict(it, s=s_new), "was": was, "changed": True}

    def state_lines(self) -> list:
        """`<name> <value>` lines for a data move's before/after (hooks/state): counts only, no text."""
        got = self.build()
        st = self.store.data
        return [f"products {len(got['products'])}",
                f"sections {sum(len(p['sections']) for p in got['products'])}",
                f"items {sum(len(s['items']) for p in got['products'] for s in p['sections'])}",
                f"store.products {len(st['products'])}", f"store.sections {len(st['sections'])}",
                f"store.items {len(st['items'])}", f"store.states {len(st['states'])}",
                f"orphans {len(got['orphans'])}"]
