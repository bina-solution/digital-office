#!/usr/bin/env python3
"""test_hand_on — the herd's `hand_on: herd`: every office of the herd hands on the herd's other offices (DGO-4050).

The case, as measured on vps1 on 2026-12-23: the owner's phone (`phone-0a0b0c`) links vps1 alone; vps1 links the HP,
the Dell (`portable-ubuntu`) and the MacBook, and its own `serve.shared` names `hp-laptop` alone. So the phone was
handed the HP's apps and never the Dell's. Asked here through what vps1 answers the phone with —
`build_catalog(office=…)` — and the door's route table built from that catalog:
  * without `hand_on`, the phone gets the HP's section only (the bug, replayed);
  * with `hand_on: herd`, it gets every herd office's that vps1 holds a door to — the Dell's too — and home.json
    still says what it said (nothing is written);
  * by key: a record that bears a herd name with another key, or this office with a key not the herd's, hands on
    nothing more; a value that is not `herd` hands on nothing more;
  * no admin app of another office, and no instance of one (`<app>-<key>`), by `*` — whatever the office in the
    middle names of its own for the asker (the second reader: the HP names its git for vps1, and would have handed
    vps1 the Dell's) — only by name in `only.<office>`;
  * what reshare always held still holds: nothing to an office `only` narrows to nothing (a client's), no office
    handed its own apps back, `"*"` names every origin already;
  * vps1's door routes `<alias>.portable-ubuntu` to its own door to the Dell, under the Dell's authority.

Run: python3 apps/dgo-extend/tests/test_hand_on.py   (needs PyYAML; app.py loaded as test_app_input loads it)
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Hermetic: nothing here may reach a live office's tunnel or identity (test_give's rule)
for _var in ("DGO_TUNNEL_DIR", "DGO_IDENTITY_DIR"):
    os.environ[_var] = tempfile.mkdtemp(prefix=f"dgo-hand-on-{_var.lower()}-")
spec = importlib.util.spec_from_file_location("test_app_input", HERE / "test_app_input.py")
tai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tai)
app = tai.load()
app.render_tunnel = lambda *a, **k: {}
cv = app.cv
catalog = app.catalog
import give  # noqa: E402 — app.py's directory is on the path once it is loaded
import identity as idmod  # noqa: E402

_door_spec = importlib.util.spec_from_file_location("dgo_door_hand_on", HERE.parent / "link-proxy.py")
door_mod = importlib.util.module_from_spec(_door_spec)
_door_spec.loader.exec_module(door_mod)

FAIL: list[str] = []
KEY = {"macbook": "+0B1Hc+7nYPESAjx/uu3JSDeuYQYadu7dvV0eb/C5B8=",
       "hp-laptop": "OUBWvxLVZJDWW19J9sZPePVPi3i1rickvdqcXagbbns=",
       "dell": "goMFvhsFv7EUbKsnI2PGwdBOnEFdhdIzMBBp8axs4Vg=",
       "vps1": "ka9qFHK11KwtSPR1MDftp9Kpd9yb8Y6rvmf2ESWLHgQ="}
OTHER = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="      # a valid key that is none of ours
PHONE = "phone-0a0b0c"
HERD = """\
offices:
  macbook: {label: MacBook, wg_public_key: '%(macbook)s'}
  white-laptop: {aliases: [hp-laptop, hp], label: HP, wg_public_key: '%(hp-laptop)s'}
  dell: {aliases: [portable-ubuntu, portable], wg_public_key: '%(dell)s'}
  vps1: {link_host: link.staging.digital-office.co.il, public: true, wg_public_key: '%(vps1)s'}
  phone: {label: Phone}
hub: vps1
admin_apps: [connections, computers, machine, git, bina-claude, dgo-extend]
admin_by_name: [macbook, hp-laptop, vps1, dell]
give:
  hp-laptop:
    vps1: [git]
""" % KEY
HANDING = HERD + "hand_on: herd\n"
#: the owner's phone as the herd file writes it once it joined (msg 7990): its key, the id it joined by, and a line for
#: it in the HP's block and in the Dell's
PHONE_KEY = "BAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
PHONE_HERD = HANDING.replace(
    "  phone: {label: Phone}", "  phone: {label: Phone, aliases: [%s], wg_public_key: '%s'}" % (PHONE, PHONE_KEY)
).replace("    vps1: [git]\n", "    vps1: [git]\n    phone: [computers, git]\n  dell:\n    phone: [machine, bina-claude-third]\n")
#: vps1's records of its peers, as `link status` showed them (the phone has no key in the herd file) — and the HP's
#: record of vps1, for the HP in the middle; an office's record of itself is never written (`setup`)
RECORDS = {"hp-laptop": KEY["hp-laptop"], "portable-ubuntu": KEY["dell"], "macbook": KEY["macbook"], PHONE: OTHER,
           "vps1": KEY["vps1"]}
#: an office's own registry: one app of its own (the HP's runs git, which the herd's `give:` names for vps1)
REGISTRY = {"apps": [{"app": "meet", "alias": "meet", "name": "פגישות", "port": 8443, "host": "meet.localhost"},
                     {"app": "git", "alias": "git", "name": "git", "port": 8978, "host": "git.localhost"}]}
#: what each origin GAVE the office in the middle (its stored catalog), each app under its own authority — the Dell's
#: as vps1 holds it, a Claude Desktop of another account (`bina-claude-third`, its own app id) and git among them
FETCHED = {
    "hp-laptop": [("project-pln", "plane"), ("drive", "drive"), ("computers", "computers")],
    "portable-ubuntu": [("draw", "draw"), ("hear", "hear"), ("machine", "machine"), ("bina-claude", "bina-claude"),
                        ("bina-claude-third", "bina-claude-third"), ("git", "git")],
    "macbook": [("calendar", "calendar")],
    "vps1": [("meet", "meet")],
    PHONE: [],
}
#: the middle office's own door to each origin (its plan): every pair has one
DOORS = {"hp-laptop": 9003, "portable-ubuntu": 9002, "macbook": 9007, "vps1": 9001, PHONE: 9005}


def check(cond, what):
    if not cond:
        FAIL.append(what)


def setup(serve: dict, herd: str = HANDING, me: str = "vps1", my_key: str | None = None,
          records: dict = RECORDS):
    """The office `me` in a scratch volume: home.json with `serve`, the herd file, its registry, its records, its
    peers' stored catalogs and its plan's doors."""
    key = my_key if my_key is not None else KEY[me]
    state = Path(os.environ["DGO_STATE_DIR"])
    (state / cv.HOME_FILE).write_text(json.dumps({"id": me, "serve": serve, "tunnel": {"slot": 1}}), encoding="utf-8")
    d = Path(tempfile.mkdtemp(prefix="dgo-hand-on-herd-"))
    (d / "herd.yaml").write_text(herd, encoding="utf-8")
    give.HERD_FILE = d / "herd.yaml"
    app.HERD_FILE = d / "herd.yaml"
    reg = Path(tempfile.mkdtemp(prefix="dgo-hand-on-reg-"))
    (reg / "office.apps.json").write_text(json.dumps(REGISTRY), encoding="utf-8")
    os.environ["DGO_REGISTRY_DIR"] = str(reg)
    app.REGISTRY_DIR = str(reg)
    idmod.public = lambda *a, **k: {"office": me, "wg": key, "mark": idmod.mark_for(me)}
    app.DECL_DIR.mkdir(parents=True, exist_ok=True)
    for f in app.DECL_DIR.glob("*.yaml"):
        f.unlink()
    for rid, rkey in records.items():
        if rid != me:
            (app.DECL_DIR / f"{rid}.yaml").write_text(f"id: {rid}\nkind: paired\nidentity:\n  wg: '{rkey}'\n")
    remote = state / "remote"
    remote.mkdir(exist_ok=True)
    for f in remote.glob("*.json"):
        f.unlink()
    for oid, apps in FETCHED.items():
        if oid == me:
            continue
        doc = catalog.build({"apps": [{"app": a, "alias": al, "name": al, "port": 8000 + i, "host": f"{al}.localhost"}
                                      for i, (a, al) in enumerate(apps)]}, oid, {"he": oid})
        (remote / f"{oid}.json").write_text(json.dumps(doc), encoding="utf-8")
    app.projection.own_plan = lambda home, base="": {o: {"office": o, "door": p} for o, p in DOORS.items() if o != me}


def handed(office: str) -> dict:
    """{origin: [aliases]} of the `shared` sections the office in the middle publishes to `office`."""
    return {s["office"]: sorted(a["alias"] for a in s["apps"])
            for s in app.build_catalog(office=office).get("shared") or []}


def on_disk() -> dict:
    return json.loads((Path(os.environ["DGO_STATE_DIR"]) / cv.HOME_FILE).read_text(encoding="utf-8"))["serve"]


def main() -> int:
    measured = {"*": {}, "shared": ["hp-laptop"]}

    # ── the bug, replayed: no `hand_on`, vps1 hands the phone the HP alone ────────────────────────────────────────
    setup(measured, herd=HERD)
    got = handed(PHONE)
    check(sorted(got) == ["hp-laptop"], f"without hand_on the phone gets the HP's section only: {got}")
    before = got

    # ── the fix: every herd office vps1 links, the Dell's too ─────────────────────────────────────────────────────
    setup(measured)
    got = handed(PHONE)
    check(got.get("portable-ubuntu") == ["draw", "hear"], f"the phone is handed the Dell's apps, none of its admin "
          f"apps, nor an instance of one: {got}")
    check(got.get("hp-laptop") == before["hp-laptop"], f"…and the HP's exactly as before: {got} / {before}")
    check(got.get("macbook") == ["calendar"], f"…and the MacBook's: {got}")
    check(PHONE not in got and list(got) == sorted(got), f"…never itself, one section per origin, in order: {got}")
    check(on_disk() == measured, f"home.json still says what it said: {on_disk()}")
    check(app._handing_on(cv.home_office()) == {"macbook", "portable-ubuntu"},
          f"the herd adds the offices `shared` does not name: {app._handing_on(cv.home_office())}")
    check(cv.home_office()["serve"] == measured, "the effective map every other reader takes is not changed")

    # …and vps1's door routes the Dell's apps by the one name a handed-on app answers under
    table = door_mod.Door._table(app.build_catalog(office=PHONE))
    route = table.get("draw.portable-ubuntu")
    check(route is not None and route[0] == "draw.portable-ubuntu" and route[1] == DOORS["portable-ubuntu"]
          and route[3] == "draw.localhost",
          f"vps1's door hands draw.portable-ubuntu to its own door to the Dell, under the Dell's authority: {route}")
    check("draw" not in table and not {"machine.portable-ubuntu", "bina-claude-third.portable-ubuntu"} & set(table),
          f"never by its first label, never an admin app or its instance: {sorted(table)}")

    # an admin app, or an instance of one, reaches the phone only by name
    setup({"*": {}, "only": {PHONE: ["meet", "draw.portable-ubuntu", "bina-claude-third.portable-ubuntu"]}})
    check(handed(PHONE) == {"portable-ubuntu": ["bina-claude-third", "draw"]},
          f"`only.<office>` narrows by <alias>.<origin>, and names an instance in: {handed(PHONE)}")

    # ── the second reader's case: the middle office's own `give:` names never let another office's app through ──
    # the HP gives vps1 its own git by the herd's line; the Dell gave the HP its git; the HP hands vps1 the Dell's draw
    # and hear, and never the Dell's git — nor through the door's table
    setup({"*": {}}, me="hp-laptop")
    got = handed("vps1")
    check(got.get("portable-ubuntu") == ["draw", "hear"],
          f"the HP hands vps1 the Dell's apps, and not its git, which the HP names only of its own: {got}")
    table = door_mod.Door._table(app.build_catalog(office="vps1"))
    check("git.portable-ubuntu" not in table, f"…nor does its door route it: {sorted(table)}")
    check("vps1" not in got, f"vps1 is never handed its own apps back: {got}")
    check(not app._admin_withheld("vps1") >= {"git"},
          "…while the HP's own git still reaches vps1 by the herd's name (its own rule, unchanged)")

    # ── by key, and nothing more than was written ─────────────────────────────────────────────────────────────────
    setup(measured, records=dict(RECORDS, **{"portable-ubuntu": OTHER}))
    got = handed(PHONE)
    check("portable-ubuntu" not in got, f"a record that bears the Dell's name with another key: not handed on: {got}")
    setup(measured, my_key=OTHER)
    got = handed(PHONE)
    check(sorted(got) == ["hp-laptop"], f"an office whose key is not the herd's hands on what its map says: {got}")
    setup(measured, herd=HANDING.replace("hand_on: herd", "hand_on: everything"))
    got = handed(PHONE)
    check(sorted(got) == ["hp-laptop"], f"a value that is not `herd` hands on nothing more: {got}")

    # ── what reshare always held ──────────────────────────────────────────────────────────────────────────────────
    setup({"*": {}, "only": {"exr": []}})
    check(handed("exr") == {}, f"an office `only` narrows to nothing (a client's) is handed nothing: {handed('exr')}")
    check(sorted(handed(PHONE)) == ["hp-laptop", "macbook", "portable-ubuntu"],
          f"an office with no `shared` of its own hands on the herd's: {handed(PHONE)}")
    setup({"*": {}, "shared": "*"})
    check(app._handing_on(cv.home_office()) == set(), "`*` names every origin already: the herd adds none")
    setup({"*": {}, "shared": "*"}, herd=HERD)
    star = handed(PHONE)
    setup({"*": {}, "shared": "*"})
    check(handed(PHONE) == star, f"…and hands on what `*` always did: {handed(PHONE)} / {star}")

    # ── the owner's phone, the herd's by its key: each ORIGIN's own `give:` line lets its admin apps through (7990) ──
    # the HP names computers and git for the phone, the Dell names machine and one Claude Desktop instance; the phone
    # links vps1 alone, which hands the HP on by `serve.shared` and the Dell by the herd
    keyed = dict(RECORDS, **{PHONE: PHONE_KEY})
    setup(measured, records=keyed)                      # no line for the phone yet: what the hand-on alone gives
    plain = {o: handed(o) for o in (PHONE, "macbook")}
    setup(measured, herd=PHONE_HERD, records=keyed)
    got = handed(PHONE)
    check(got.get("hp-laptop") == sorted(before["hp-laptop"] + ["computers"]),
          f"the HP's computers reaches the phone by the HP's own line, through vps1's `shared`: {got} / {before}")
    check(got.get("portable-ubuntu") == ["bina-claude-third", "draw", "hear", "machine"],
          f"…the Dell's machine and its named instance by the Dell's line, through the herd's hand-on; its git, which "
          f"only the HP's line names, and its bina-claude, which no line names, stay back: {got}")
    table = door_mod.Door._table(app.build_catalog(office=PHONE))
    check({"computers.hp-laptop", "machine.portable-ubuntu"} <= set(table) and "git.portable-ubuntu" not in table,
          f"…and vps1's door routes exactly those: {sorted(table)}")
    setup(measured, herd=PHONE_HERD.replace("give:\n", "give:\n  vps1:\n    phone: [git]\n"), records=keyed)
    check("git" not in (handed(PHONE).get("portable-ubuntu") or []),
          f"vps1's own line for the phone names its own git, never the Dell's (the herd's route): {handed(PHONE)}")
    setup(measured, herd=PHONE_HERD.replace("    phone: [machine, bina-claude-third]\n",
                                            "    phone: [machine, bina-claude-third]\n    macbook: [machine]\n"),
          records=keyed)
    check("machine" not in (handed("macbook").get("portable-ubuntu") or []),
          f"a computer is carried no admin app through the hub, whatever its origin's line names: {handed('macbook')}")
    setup(measured, herd=PHONE_HERD, records=keyed)
    check(handed("macbook") == plain["macbook"], f"another office gets nothing new by the phone's lines: "
          f"{handed('macbook')} / {plain['macbook']}")
    home, recs = cv.home_office(), cv.declarations()
    check(give.given_between(give.load_herd(), home, recs, "hp-laptop", PHONE) == {"computers", "git"}
          and give.given_between(give.load_herd(), home, recs, "portable-ubuntu", PHONE) == {"machine", "bina-claude-third"}
          and give.given_between(give.load_herd(), home, recs, PHONE, PHONE) == set(),
          "given_between reads each origin's line for the phone, by the names the records carry")
    setup(measured, herd=PHONE_HERD)                    # the phone's record holds a key that is not the herd file's
    check(handed(PHONE) == plain[PHONE], f"a phone by another key is named nothing: {handed(PHONE)} / {plain[PHONE]}")
    setup(measured, herd=PHONE_HERD, records=keyed, my_key=OTHER)
    check("computers" not in (handed(PHONE).get("hp-laptop") or []),
          f"…and an office in the middle whose key is not the herd's names nothing: {handed(PHONE)}")

    # ── the real herd file says it ────────────────────────────────────────────────────────────────────────────────
    real = give.load_herd(HERE.parents[1] / "computers" / "herd.yaml")
    check(str(real.get("hand_on")) == "herd", f"apps/computers/herd.yaml hands on the herd: {real.get('hand_on')!r}")
    phone = (real.get("offices") or {}).get("phone") or {}
    check(PHONE in (phone.get("aliases") or []) and phone.get("wg_public_key"),
          f"the owner's phone is the herd's by its key, under the id it joined by: {phone}")
    every = {a for a in real.get("admin_apps") or []} - set(real.get("retired") or [])
    short = {o: sorted(every - give._names((real["give"].get(o) or {}).get("phone"))) for o in
             ("hp-laptop", "vps1", "dell", "macbook")}
    check(not any(short.values()), f"each office gives the phone every admin app, by name (msg 7990): missing {short}")

    for f in FAIL:
        print("FAIL:", f)
    print("test_hand_on:", "FAIL" if FAIL else "OK", f"({len(FAIL)} failed)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
