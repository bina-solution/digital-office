"""dgo-extend.clients — a company's office we set up, linked to ours ONE WAY, by the herd file (DGO-1636, DGO-964).

THE RULE (the owner, MEET-13, DGO-964). While we set up a company's office our herd is linked to it one way: we see
and manage it, it sees nothing of ours; at hand-over the link is cut and the company goes on alone. A client's office
runs DGO Extend of its own, so it is linked as a JOIN pair (DGO-1363), never an installed tunnel: our office asks the
client's link door to join, and the owner approves it once, on the client's screen.

THE DECLARATION. The herd file (apps/computers/herd.yaml, mounted read-only at /herd) names each client:

    clients:
      exampleu:
        herd: Exampleu                                   # the company's herd (a label)
        door: https://link.exampleu.digital-office.co.il # the client's link door
        pin: 0A0A-0000-0000-0001                       # its fingerprint (or Ed25519 key): no other office is taken
        by: [macbook]                                  # the offices of OURS that join it

An office of ours named in `by` — and holding the key the herd file gives that name, never by name alone (a client
runs this same checkout) — joins the client beside its own DGO_JOIN (join_api.ClientJoiner), asking `use`. A client
with no pin, or a door that is not https, is never joined: the approval on its screen is the only person in the loop,
and the pin is what makes the answer the client's.

ONE WAY, held on OUR side, twice: the client joiner accepts only the host's `serve` (join_api.ClientJoiner), and this
office's effective `serve:` narrows every client to nothing (`narrow`, applied in converge.with_give) — by its record's
id and by its pinned identity, whatever `serve:` says. Withholding needs no key: never giving a client is never wrong.
The narrowing covers what `serve:` gives (apps, shared apps, doors with no tile); the link's own control door and the
catalog listener are the direction's (`use` renders no serving half), not this map's.

HAND-OVER. The link is cut by unpairing it — from either office's screen, one action (DGO-964) — and only then is the
client's line removed from the herd file. Removing the line stops asking and lifts the narrowing; it does not unpair.

THE ONE EXCEPTION, BY NAME (EXR-5; the owner, msg 6169, 2026-12-19, verbatim: «ולתת את זה ללשכה של לקוח לדוגמה באמצעו
הרחבת לשכה חד כיוונית בין הדל הישן ללשכה של לקוח לדוגמה ליישום הזה בלבד»). A client line may say what an office of ours
GIVES it:

        give:
          dell: [{door: radar-monitor, paths: [/monitor, /api/monitor/], public: true}]   # the office that gives, and
                                                       # exactly these: an app's name (its one tile), or a door item

The office named there joins the client asking `serve` (`by` and `give` both: `both`) while its registry holds what it
gives, its joiner takes only the mirror of what it asked, and `narrow` keeps exactly the given app names for that
client, of what this office's `serve:` serves already (a give names nothing into the map: that would hand it to every
peer `only` does not narrow). A `{door, paths, public}` item is a door with no tile (`given_doors`, give.doors' rules):
merged into that one door's `to` after `narrow`, only where this office's own map leaves room (`fit_doors`). Never an
app or a door of the herd file's `admin_apps` (and nothing at all when that list cannot be read). It is given only by
key and by pin: this office must hold the key the herd file gives the giving name, and the record must hold the
client's pinned identity — a record that merely bears the client's name gets nothing. Every other client, and every
other office of ours toward this one, is still narrowed to nothing; the client gives the giving office nothing unless
`by` names it too.
"""
from __future__ import annotations

import logging
import re

import yaml

import give
import join_api

log = logging.getLogger("dgo-extend.clients")

KEY = "clients"
#: a client's id, as an office id is written (catalog.OFFICE_RE)
CLIENT_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}\Z")


def load_herd_text(text: str) -> dict:
    """The herd file's text as give.load_herd reads it (for the tests and `dgo` readers)."""
    doc = yaml.safe_load(text) or {}
    return doc if isinstance(doc, dict) else {}


def _by(spec: dict) -> list[str]:
    by = spec.get("by")
    by = [by] if isinstance(by, str) else by
    return [str(b).strip().lower() for b in by] if isinstance(by, list) else []


def _give(spec) -> dict:
    """{giving office's name, lower-cased: {app names}} of a client line's `give:` (EXR-5) — names only (give._names:
    anything that is not one is dropped, never guessed); a line with none gives nothing."""
    table = spec.get("give") if isinstance(spec, dict) else None
    if not isinstance(table, dict):
        return {}
    out = {}
    for office, names in table.items():
        got = give._names(names)
        if got:
            out[str(office).strip().lower()] = got
    return out


def _give_doors(spec) -> dict:
    """{giving office's name, lower-cased: [door items]} of a client line's `give:` — its `{door, paths, public}`
    items, the herd's own door shape (give.DOOR_KEYS, DGO-2125): a capability the client's office calls, gated to its
    paths, with no tile (radar-monitor's /monitor and /api/monitor/, EXR-5). Read as written; `_givable_doors` judges."""
    table = spec.get("give") if isinstance(spec, dict) else None
    if not isinstance(table, dict):
        return {}
    out = {}
    for office, items in table.items():
        got = [it for it in (items if isinstance(items, list) else [items]) if isinstance(it, dict)]
        if got:
            out[str(office).strip().lower()] = got
    return out


def _valid(doc: dict, cid: str, spec) -> dict | None:
    """{door, pin, herd} of one client entry, or None (said once) when it cannot be joined safely."""
    if not CLIENT_RE.match(str(cid)) or not isinstance(spec, dict):
        give._once("the herd file's client %r is not an office id with a mapping — not joined", cid)
        return None
    if give.entry_of(doc, str(cid)):
        give._once("the herd file's client %s is the name of an office of OURS — never joined as a client", cid)
        return None
    door, pin = str(spec.get("door") or "").strip(), str(spec.get("pin") or "").strip()
    if not pin:
        give._once("the herd file's client %s has no pin — a join any office could answer is never made", cid)
        return None
    try:
        cfg = join_api.parse_declaration({"DGO_JOIN": door, "DGO_JOIN_PIN": pin, "DGO_JOIN_DIRECTION": "use"})
    except join_api.PairError as e:
        give._once("the herd file's client %s cannot be joined: %s", cid, e)
        return None
    if not cfg or cfg.get("invite") or not door.startswith("https://"):
        give._once("the herd file's client %s names no https door — not joined", cid)
        return None
    return {"door": cfg["hub"], "pin": pin, "herd": str(spec.get("herd") or cid)}


def mine(doc: dict, home: dict, registry: dict | None = None) -> dict:
    """{client id: {door, pin, herd, direction}} — the clients THIS office joins: named in their `by` (it asks `use`)
    or as the giver of their `give:` (it asks `serve`; both: `both`), and this office holding the key the herd file
    gives that name. {} for anything else.

    With this office's `registry` (rows in it, `_rows_in`), a `give:` asks `serve` only when its registry holds one of
    its names as `given` / `given_doors` would give it (`_givable`, `_givable_doors`): an app with no tile here is a
    join the client approves with nothing behind it (the second reader of c087e05c5: radar-monitor had no tile, so the
    Dell would have asked and given nothing). Its `serve:` map is not read here: `narrow` keeps only the tiles the map
    serves, and `fit_doors` only the doors it leaves room for. Without rows (None, or a registry half-built or
    mid-rewrite), the names as written, less the admin apps: the caller keeps what runs then and starts no new
    `serve` (app._clients_tick)."""
    table = (doc or {}).get(KEY)
    if not isinstance(table, dict) or not table:
        return {}
    me = give.entry_of(doc, str((home or {}).get("id") or ""))
    if not me:
        return {}
    want, have = give._herd_key(doc, me), give._key((home or {}).get("identity"))
    if not want or have != want:
        give._once("this office is called %s, but its key is not the one the herd file gives %s — it joins no "
                   "client", (home or {}).get("id"), me)
        return {}
    out, admin, reg = {}, _admin(doc), registry if _rows_in(registry) else None
    for cid, spec in table.items():
        if not isinstance(spec, dict):
            continue
        uses = any(give.entry_of(doc, b) == me for b in _by(spec))
        # a give that can give nothing (no admin_apps to read, admin apps alone, or — by the registry — no tile here
        # that `given` would give) asks no `serve`
        gives = admin is not None and (
            any(give.entry_of(doc, g) == me and (_givable(str(cid), names, reg, admin) if reg else names - admin)
                for g, names in _give(spec).items())
            # …or a door with no tile it would give (`given_doors`): without registry rows, a door as written
            or any(give.entry_of(doc, g) == me and _givable_doors(str(cid), items, reg, admin)
                   for g, items in _give_doors(spec).items()))
        if uses or gives:
            ok = _valid(doc, str(cid), spec)
            if ok:
                out[str(cid)] = {**ok, "direction": "both" if uses and gives else ("use" if uses else "serve")}
    return out


def declaration(spec: dict) -> dict:
    """The join declaration a client joiner reads — DGO_JOIN's own words, asking what `mine` says (`use` by default)."""
    return {"DGO_JOIN": spec["door"], "DGO_JOIN_PIN": spec["pin"],
            "DGO_JOIN_DIRECTION": spec.get("direction") or "use"}


def _pinned(identity, pin: str) -> bool:
    ident = identity if isinstance(identity, dict) else {}
    if not pin:
        return False
    if str(ident.get("fingerprint") or "").upper() == pin.upper() or str(ident.get("ed25519") or "") == pin:
        return True
    try:
        return join_api.pin_holds(pin, ident) and bool(ident.get("ed25519"))
    except Exception:                                   # noqa: BLE001 — an identity it cannot read is not the client
        return False


def withheld(doc: dict, home: dict, records: list) -> set:
    """The ids of this office's records that are a client of ours — by the record's id, or by the client's pinned
    identity (a client not yet named as the herd names it). Only on an office of OURS (by name, as the admin
    withholding: our rule is not a client herd's own rule between its offices; no key is asked, since never giving a
    client is never wrong), and never one of our own offices (a client entry that names or pins one is a mistake)."""
    table = (doc or {}).get(KEY)
    if not isinstance(table, dict) or not table or not give.entry_of(doc, str((home or {}).get("id") or "")):
        return set()
    out = set()
    for cid, spec in table.items():
        if give.entry_of(doc, str(cid)):
            give._once("the herd file's client %s is the name of an office of OURS — nothing is withheld for it", cid)
            continue
        pin = str((spec or {}).get("pin") or "").strip() if isinstance(spec, dict) else ""
        for rec in records or []:
            if not isinstance(rec, dict) or not rec.get("id"):
                continue
            rid = str(rec["id"]).strip().lower()
            if give.entry_of(doc, rid):
                continue                                 # one of ours is never a client, whatever a pin matches
            if rid == str(cid).strip().lower() or _pinned(rec.get("identity"), pin):
                out.add(rid)
    return out


def _admin(doc: dict) -> set | None:
    """The herd file's `admin_apps`, lower-cased — None when it is not a list with something in it."""
    admin = (doc or {}).get("admin_apps")
    if not isinstance(admin, list) or not admin:
        return None
    return {str(a).strip().lower() for a in admin}


def given(doc: dict, home: dict, records: list, registry) -> dict:
    """{record id: {names}} — what the herd file says THIS office gives a client (the `give:` of its line, EXR-5), in
    the words of this office's `serve:` map (give.names_of: the one tile each name designates, by `registry`).

    Only when this office is the herd's by KEY (the key the herd file gives the name it gives under), only to a record
    that holds the client's PINNED identity (a record that bears the client's name alone gets nothing), never one of
    our own offices; and of each name only the ONE tile of an app with one tile — `only` passes an app's every tile by
    its id, so a tile of an app with several is never given (drive's `recorder` rides on `drive`) — whose app id and
    alias are both outside the herd file's `admin_apps` (`bina` is bina-ds's tile: never given). When `admin_apps`
    cannot be read, nothing at all (fails closed); a name that is no tile here is given nothing. {} for anything
    else."""
    table = (doc or {}).get(KEY)
    me = give.entry_of(doc, str((home or {}).get("id") or "")) if isinstance(table, dict) and table else ""
    if not me:
        return {}
    lines = {}
    for cid, spec in table.items():
        if not isinstance(spec, dict) or give.entry_of(doc, str(cid)):
            continue
        names = set()
        for office, apps in _give(spec).items():
            if give.entry_of(doc, office) == me:
                names |= apps
        if names:
            lines[str(cid)] = (str(spec.get("pin") or "").strip(), names)
    if not lines:
        return {}
    want, have = give._herd_key(doc, me), give._key((home or {}).get("identity"))
    if not want or have != want:
        give._once("this office is called %s, but its key is not the one the herd file gives %s — it gives no client "
                   "anything", (home or {}).get("id"), me)
        return {}
    admin = _admin(doc)
    if admin is None:
        give._once("the herd file names no admin_apps — no client is given anything")
        return {}
    out: dict = {}
    for cid, (pin, asked) in lines.items():
        names = _givable(cid, asked, registry, admin)
        if not names:
            continue
        for rec in records or []:
            if not isinstance(rec, dict) or not rec.get("id"):
                continue
            rid = str(rec["id"]).strip().lower()
            if give.entry_of(doc, rid) or not _pinned(rec.get("identity"), pin):
                continue
            out.setdefault(rid, set()).update(names)
    return out


def _rows_in(registry) -> bool:
    """Does this office's compiled registry hold any row — a tile (`apps`) or a door (`services`)? A document with
    none (half-built, or read mid-rewrite: catalog.load_registry answers `{}` then) says nothing about what is here."""
    doors = registry.get("services") if isinstance(registry, dict) else None
    return bool(give._rows(registry)) or any(isinstance(r, dict) for r in (doors if isinstance(doors, list) else []))


def _givable(cid: str, asked, registry, admin: set) -> set:
    """Of the names a client's `give:` asks of this office, what `given` gives, in the `serve:` map's words: each
    name's ONE tile here (give.tile), of an app with that one tile, whose app id and alias are both off `admin_apps`.
    One rule for `given` and for `mine`, so an office never asks `serve` for a tile its registry does not hold as
    `given` gives it (whether its `serve:` map serves that tile is `given`'s alone)."""
    names: set = set()
    for name in sorted(asked):
        t = give.tile(name, registry)
        if t is None:
            give._once("the herd file gives client %s %s, which is no tile of this office — nothing given", cid, name)
            continue
        app_id, alias, single, _port = t
        if not single:
            give._once("the herd file gives client %s %s, a tile of %s, an app with several tiles — `only` cannot "
                       "give one of them alone: never given", cid, name, app_id)
            continue
        if {app_id, alias} & admin:
            give._once("the herd file gives client %s %s, an admin app (%s) — never given", cid, name, app_id)
            continue
        names |= give.names_of(t)
    return names


def _givable_doors(cid: str, items, registry, admin: set) -> dict:
    """{alias: (paths, public)} — of a client line's door items for this office, the ones `given_doors` gives: each a
    door by give.doors' own rules (give._door: an alias, plain paths never empty, `/` never beside consent; listed among
    this office's registry doors, by ONE row; no app goes by its name — a name that is an app's would re-open the app),
    neither it nor the app or service of any row by that alias on `admin_apps` (catalog.publishable_services
    publishes every row of an alias: the third reader). With no registry (None: `mine` on one with no rows), the
    items as written, by the same admin rule."""
    rows = registry.get("services") if isinstance(registry, dict) else None
    known: dict = {}                                    # alias → the apps and services of every row by that alias
    count: dict = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and give._low(r.get("alias")):
            a = give._low(r.get("alias"))
            known.setdefault(a, set()).update({give._low(r.get("app")), give._low(r.get("service"))} - {""})
            count[a] = count.get(a, 0) + 1
    apps = {give._low(r.get(k)) for r in give._rows(registry) for k in ("app", "alias")}
    out: dict = {}
    for it in items or []:
        spec = give._door(it) if isinstance(it, dict) else None
        if spec is None:
            give._once("the herd file's door %r toward client %s is not one (door, paths, public) — it gives nothing",
                       it, cid)
            continue
        alias, paths, public = spec
        if alias in admin or known.get(alias, set()) & admin:
            give._once("the herd file gives client %s the door %s of an admin app — never given", cid, alias)
            continue
        if registry is not None and (alias not in known or alias in apps or count.get(alias) != 1):
            give._once("the herd file gives client %s the door %s, which is no door of this office's registry, is "
                       "one of several by that name, or an app goes by it — nothing given", cid, alias)
            continue
        if alias in out and out[alias] != (paths, public):
            give._once("the herd file gives client %s the door %s twice, with other paths or consent — given none",
                       cid, alias)
            out[alias] = None
            continue
        out[alias] = (paths, public)
    return {a: v for a, v in out.items() if v is not None}


def given_doors(doc: dict, home: dict, records: list, registry) -> dict:
    """{alias: {"to": {record ids}, "paths": [...], "public": bool}} — the DOORS WITH NO TILE the herd file says this
    office gives a client (a `{door, paths, public}` item in the `give:` of its line, EXR-5), in give.doors' shape, so
    give.merge_doors puts the client in that one door's `to` after `narrow` has taken it out of every other.

    The same fence as `given`: this office by KEY, a record holding the client's PINNED identity, never one of our
    own offices, never a door of an admin app; `admin_apps` unread → nothing; and give.doors' own door rules
    (`_givable_doors`). One alias given to two clients with other paths or consent gives it to neither — judged over
    the herd file's lines, whatever records there are and in whatever order (the third reader)."""
    table = (doc or {}).get(KEY)
    me = give.entry_of(doc, str((home or {}).get("id") or "")) if isinstance(table, dict) and table else ""
    if not me:
        return {}
    lines = {}
    for cid, spec in table.items():
        if not isinstance(spec, dict) or give.entry_of(doc, str(cid)):
            continue
        items = [it for office, got in _give_doors(spec).items() if give.entry_of(doc, office) == me for it in got]
        if items:
            lines[str(cid)] = (str(spec.get("pin") or "").strip(), items)
    if not lines:
        return {}
    want, have = give._herd_key(doc, me), give._key((home or {}).get("identity"))
    if not want or have != want:
        give._once("this office is called %s, but its key is not the one the herd file gives %s — it gives no client "
                   "a door", (home or {}).get("id"), me)
        return {}
    admin = _admin(doc)
    if admin is None:
        give._once("the herd file's admin_apps cannot be read — no client is given a door")
        return {}
    if not registry:
        return {}
    givable = {cid: _givable_doors(cid, items, registry, admin) for cid, (_pin, items) in lines.items()}
    specs: dict = {}
    for got in givable.values():
        for alias, (paths, public) in got.items():
            specs.setdefault(alias, set()).add((tuple(paths), bool(public)))
    bad = {alias for alias, s in specs.items() if len(s) > 1}
    for alias in sorted(bad):
        give._once("the herd file gives the door %s to two clients with other paths or consent — given to none", alias)
    out: dict = {}
    for cid, (pin, _items) in lines.items():
        for alias, (paths, public) in givable[cid].items():
            if alias in bad:
                continue
            for rec in records or []:
                if not isinstance(rec, dict) or not rec.get("id"):
                    continue
                rid = str(rec["id"]).strip().lower()
                if give.entry_of(doc, rid) or not _pinned(rec.get("identity"), pin):
                    continue
                out.setdefault(alias, {"to": set(), "paths": list(paths), "public": bool(public)})["to"].add(rid)
    return out


def fit_doors(serve_map, doors: dict) -> dict:
    """Of the client doors `given_doors` gives, the ones this office's own map leaves room for: a door the map names
    nowhere, or names with exactly the same paths and consent. give.merge_doors makes the herd's spec win (DGO-2125):
    for a client that would narrow or drop an office of ours the map gives the door to otherwise, or re-open a door
    its `exclude` gave to nobody. For a client, giving nothing is never wrong (the third reader, EXR-5)."""
    if not doors:
        return {}
    m = serve_map if isinstance(serve_map, dict) else {}
    table = {give._low(k): v for k, v in (m.get("services") or {}).items()} if isinstance(m.get("services"), dict) else {}
    ex = m.get("exclude")
    excluded = {give._low(x) for x in ([ex] if isinstance(ex, str) else ex if isinstance(ex, list) else [])}
    out: dict = {}
    for alias, d in doors.items():
        if alias in excluded:
            give._once("this office's serve map gives the door %s to nobody (exclude): no client is given it", alias)
            continue
        if alias in table:
            mine = give._map_door(table[alias])
            if (mine is None or mine[1] is None or sorted(mine[1]) != sorted(d["paths"])
                    or mine[2] != bool(d["public"])):
                give._once("this office's serve map gives the door %s otherwise than the herd file's client line: no "
                           "client is given it, and the map's offices keep it as it is", alias)
                continue
        out[alias] = d
    return out


def narrow(serve_map, cut: set, keep: dict | None = None) -> dict:
    """A COPY of `serve_map` that gives each office in `cut` nothing — `only.<office>: []`, and no door with no tile
    (`services.<alias>.to`) names it — but the names `keep` holds for it (`given`, in the map's words): `only.<office>`
    is exactly those, less any name of a door with no tile (a door with no `to` is published by `only` alone,
    catalog.py: a kept name that is a door's would hand the client that door). The map given is never changed;
    nothing to cut returns it as it is."""
    if not cut:
        return serve_map
    keep = keep or {}
    out = dict(serve_map or {})
    only = dict(out.get("only") or {}) if isinstance(out.get("only"), dict) else {}
    doors = {str(a).strip().lower() for a in out["services"]} if isinstance(out.get("services"), dict) else set()
    for office in sorted(cut):
        only[office] = sorted(n for n in (keep.get(office) or ()) if str(n).strip().lower() not in doors)
    out["only"] = only
    if isinstance(out.get("services"), dict):
        services = {}
        for alias, spec in out["services"].items():
            if isinstance(spec, dict) and "to" in spec:
                raw = spec["to"]
                # a `to` that is not a name or a list of names is given to nobody here: never guessed open
                to = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, (list, tuple)) else []
                spec = {**spec, "to": [o for o in to if str(o).strip().lower() not in cut]}
            services[alias] = spec
        out["services"] = services
    return out


def _text(value) -> str:
    """One line of at most 60 characters a person reads (a herd's name, an office's, a server's address), or ""."""
    text = " ".join(str(value or "").split()) if isinstance(value, (str, int, float)) else ""
    return text if len(text) <= 60 else ""


def label_text(value) -> str:
    """An office's `label` in the herd file as a person reads it: the string, or a {he, en} pair's Hebrew (its English
    when it has none) — the owner names the home offices in Hebrew (msg 2808: «המחשב הלבן, הדל הישן, המקבוק»)."""
    if isinstance(value, dict):
        value = value.get("he") or value.get("en")
    return _text(value)


def declared(doc: dict) -> dict:
    """{client id: {herd, label, host, pin, by}} — EVERY client office the herd file names, linked or not (DGO-2026).

    The owner, 2026-11-19: «I want to see all of our clients, every herd of theirs organised». The map draws a
    client's herd from the moment its line is written here: an office of it that no link reaches yet is drawn as one
    («not linked yet»), with the server it runs on (`host`). Several lines may share one `herd` — a company with two
    offices (a server and a tablet). Nothing here joins anything: that is `mine`, with its door and pin.
    One of OUR offices' names is never a client's."""
    table = (doc or {}).get(KEY)
    if not isinstance(table, dict):
        return {}
    out = {}
    for cid, spec in table.items():
        cid = str(cid)
        if not CLIENT_RE.match(cid) or not isinstance(spec, dict) or give.entry_of(doc, cid):
            continue
        out[cid] = {"herd": _text(spec.get("herd")) or cid, "label": _text(spec.get("label")),
                    "host": _text(spec.get("host")), "pin": _text(spec.get("pin")), "by": _by(spec)}
    return out


def entry_for(doc: dict, rec: dict) -> str:
    """The client id the herd file gives the office this record describes, or "". A line with a pin is that client
    only by the pinned identity — under its own id or under a name of its own (Examplex's office joined by its hostname
    first) — so a stranger that pairs under the id `exampleu` is not drawn as Exampleu; a line with no pin, by its id. One
    of OUR offices is never a client, whatever an entry names or pins. (Display only: `withheld` matches by id OR pin,
    since withholding more is never wrong.)"""
    if not isinstance(rec, dict) or not rec.get("id"):
        return ""
    rid = str(rec["id"]).strip().lower()
    if give.entry_of(doc, rid):
        return ""
    table = declared(doc)
    own = table.get(rid)
    if own is not None and (not own["pin"] or _pinned(rec.get("identity"), own["pin"])):
        return rid
    return next((cid for cid, c in table.items() if c["pin"] and _pinned(rec.get("identity"), c["pin"])), "")
