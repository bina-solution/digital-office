#!/usr/bin/env python3
"""test_terms — what ONE linked office gets, chosen for it alone; a pair changed without pairing again; and the
state of a link that only gives (DGO-4050).

The owner's phone joined the main office on 2026-12-23: the tunnel shook hands every two minutes, sixteen apps were
given, and his screen said «ממתינה לחיבור» and named none of them. Three facts were missing: a choice per office,
a way to ask for the phone's own apps once it was paired, and a state that reads the tunnel where there is no
catalog to read. DGO-3724 is the same choice made in an invite.

Real code, in memory: `pair_api.Pairing`, `join_api.Hub`/`Joiner` over `_MemoryPorts`, and `app.api_link` over
records in a temp directory with the tunnel's measurement stood in for.

Run: python3 apps/dgo-extend/tests/test_terms.py        exit 0 = every claim held
"""
from __future__ import annotations

import importlib.util
import json
import secrets
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
spec = importlib.util.spec_from_file_location("test_app_input", HERE / "test_app_input.py")
tai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tai)
app = tai.load()

import catalog                                                      # noqa: E402
import join_api                                                     # noqa: E402
import pair_api                                                     # noqa: E402
from pair_api import PairError                                      # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="terms-"))
FAIL: list[str] = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def refused(fn, *a, **k) -> str:
    try:
        fn(*a, **k)
        return ""
    except PairError as e:
        return str(e) or "refused"


def hub(serve=None):
    ports = pair_api._MemoryPorts("vps1", "הראשית", slot=1, listen={"endpoint": "console.example.org", "port": 51830})
    if serve is not None:
        ports.served = dict(serve)
    engine = pair_api.Pairing(ports)
    return ports, engine, join_api.Hub(engine, TMP / f"hub-{secrets.token_hex(3)}.json", host=lambda: "link.example.org")


def join(h, text, oid):
    """The other end: a phone's one line, joined through the counter's own two paths."""
    def http(method, url, body=None, headers=None):
        try:
            if method == "POST" and url.endswith("/join"):
                return 200, h.join(body or {}, "203.0.113.5")
            out = h.poll(url.rsplit("/", 1)[1], (headers or {}).get("X-Dgo-Poll", ""))
            return (404 if out.get("state") == "unknown" else 200), out
        except PairError as e:
            return e.status, {"error": str(e)}
    joiner = join_api.Joiner(pair_api.Pairing(pair_api._MemoryPorts(oid, "הטלפון", slot=1)),
                             TMP / f"joiner-{secrets.token_hex(3)}.json", http=http, env={"DGO_JOIN": text})
    for _ in range(4):
        joiner.step()
    return joiner.status()


def only(ports):
    return dict(ports.served.get("only") or {})


def the_invite_chooses() -> None:
    ports, engine, h = hub({"*": {}})
    made = h.invite_create("phone-ab12cd", "both", apps=["drive", "bina-ds"])
    check(made["invite"].get("apps") == ["drive", "bina"], f"the invite keeps its list, by the tiles' names: {made['invite']}")
    check("apps" not in h.invite_create("phone-000000", "both")["invite"], "an invite that chose nothing says nothing of it")
    check("phone-ab12cd" not in only(ports), "an invite nobody took narrows nothing")
    join(h, made["text"], "phone-ab12cd")
    check("phone-ab12cd" in ports.records, "the phone joined")
    check(only(ports).get("phone-ab12cd") == ["drive", "bina"], f"what was chosen is what it is given, got {only(ports)}")
    check("*" in ports.served, "the other offices are given what they were")
    # an app withdrawn between the invite and the join: the rest is given, and the join is not refused
    ports, engine, h = hub({"*": {}})
    text = h.invite_create("phone-ab12cd", "both", apps=["drive", "bina"])["text"]
    engine.give("some", ["bina"])
    join(h, text, "phone-ab12cd")
    check(only(ports).get("phone-ab12cd") == ["bina"], f"an app withdrawn since is not given, got {only(ports)}")
    ports, engine, h = hub({"*": {}})
    text = h.invite_create("phone-ab12cd", "both", apps=[])["text"]
    join(h, text, "phone-ab12cd")
    check(only(ports).get("phone-ab12cd") == [], "an empty list is «nothing», not «everything»")
    check(refused(h.invite_create, "", "both", apps=["drive"]), "a list for ANY office names nobody to narrow")
    check(refused(h.invite_create, "phone-ab12cd", "both", apps=["no-such"]), "an app this office does not have")
    # an office nobody ever asked gives everything from its first pairing, so its first invite can choose too
    ports, engine, h = hub()
    text = h.invite_create("phone-ab12cd", "both", apps=["drive"])["text"]
    join(h, text, "phone-ab12cd")
    check("*" in ports.served and only(ports) == {"phone-ab12cd": ["drive"]}, f"the first pairing, narrowed: {ports.served}")


def a_pair_is_changed_in_place() -> None:
    ports, engine, h = hub({"*": {}, "only": {"exw": ["bina"]}})
    join(h, h.invite_create("phone-0a0b0c", "serve")["text"], "phone-0a0b0c")
    rec = ports.records["phone-0a0b0c"]
    check(rec["links"][0]["direction"] == "use", f"it uses ours, we do not use its: {rec['links']}")
    key = json.dumps(rec["identity"], sort_keys=True), rec["pair_id"], json.dumps(rec["tunnel"], sort_keys=True)
    out = engine.terms("phone-0a0b0c", take=True)
    rec = ports.records["phone-0a0b0c"]
    check(out["direction"] == "both" and rec["links"][0]["direction"] == "both", f"now both ways: {rec['links']}")
    check(rec["links"][0].get("asked_at"), "…and when its apps were asked for is kept")
    check(key == (json.dumps(rec["identity"], sort_keys=True), rec["pair_id"], json.dumps(rec["tunnel"], sort_keys=True)),
          "the pair itself — its keys, its id, its tunnel — is not touched")
    check(ports.compiles == 0 and ports.renders >= 1, "asking for its apps re-renders the tunnel; its tiles come with its catalog")
    engine.terms("phone-0a0b0c", give="some", apps=["drive"])
    check(only(ports) == {"exw": ["bina"], "phone-0a0b0c": ["drive"]}, f"one office is narrowed, the other's list stays: {only(ports)}")
    check(engine.giving()["count"] == 3, "what is given to everybody did not change")
    engine.terms("phone-0a0b0c", give="same")
    check(only(ports) == {"exw": ["bina"]}, f"«like everybody» takes the narrowing off: {only(ports)}")
    engine.terms("phone-0a0b0c", take=False)
    check(ports.compiles == 1, "its tiles leave with the choice")
    check(ports.records["phone-0a0b0c"]["links"][0]["direction"] == "use", "…and it goes on using ours")
    check("asked_at" not in ports.records["phone-0a0b0c"]["links"][0], "…with nothing asked of it")
    engine.terms("phone-0a0b0c", give="none")
    check(only(ports)["phone-0a0b0c"] == [], "nothing is a list with nothing in it")
    # refusals: said before anything is written
    was = json.dumps([ports.served, ports.records], sort_keys=True, default=str)
    check(refused(engine.terms, "nobody", take=True), "an office that is not paired")
    check(refused(engine.terms, "phone-0a0b0c", give="some", apps=[]), "«some» with none ticked")
    check(refused(engine.terms, "phone-0a0b0c", give="some", apps=["no-such"]), "an app this office does not have")
    check(refused(engine.terms, "phone-0a0b0c", give="maybe"), "a mode that is none of the three")
    check(was == json.dumps([ports.served, ports.records], sort_keys=True, default=str), "a refusal writes nothing")
    # a link this office only uses: giving to it is what makes it two-way; leaving both off is refused
    ports, engine, h = hub({"*": {}})
    join(h, h.invite_create("hp", "use")["text"], "hp")
    check(ports.records["hp"]["links"][0]["direction"] == "serve", "we use its apps, it does not use ours")
    was = json.dumps([ports.served, ports.records], sort_keys=True, default=str)
    check(refused(engine.terms, "hp", give="none", take=False), "a link nobody uses is an unpair")
    check(was == json.dumps([ports.served, ports.records], sort_keys=True, default=str), "…and that refusal wrote nothing")
    engine.terms("hp", give="some", apps=["bina"])
    check(ports.records["hp"]["links"][0]["direction"] == "both" and only(ports) == {"hp": ["bina"]}, "giving opens its half")
    # an app this office gives to nobody is refused, not ticked and never arriving
    engine.give("some", ["drive"])
    check("נותנת" in refused(engine.terms, "hp", give="some", apps=["bina"]), "an app withheld from everybody")
    # a door and a handed-on app in the old list are not this choice's to drop
    ports.served["only"] = {"hp": ["bina", "esign-public", "plane.hp-laptop"]}
    engine.terms("hp", give="some", apps=["drive"])
    check(only(ports)["hp"] == ["drive", "esign-public", "plane.hp-laptop"], f"what no box shows stays: {only(ports)}")


def published(ports, oid) -> set[str]:
    """What the door of that office publishes — not what is written down (catalog.publishable, the door's own rule)."""
    rows = [{**r} for r in ports.registry]
    return {r["alias"] for r in catalog.publishable({"apps": rows}, ports.served, oid, ports.withheld(oid))["apps"]}


def what_the_door_opens() -> None:
    """The second reader's five, each measured at the door."""
    def office():
        ports, engine, h = hub({"*": {}})
        # one app, two tiles; and an administration app, which `*` never gives this office
        ports.registry = [{"alias": "drive", "app": "drive", "name": "קבצים", "port": 8975},
                          {"alias": "recorder", "app": "drive", "name": "הקלטות", "port": 8975},
                          {"alias": "calc", "app": "calc", "name": "מחשבון", "port": 8080},
                          {"alias": "connections", "app": "connections", "name": "סודות", "port": 8081}]
        ports.held = frozenset({"connections"})
        return ports, engine, h
    ports, engine, h = office()
    join(h, h.invite_create("phone-ab12cd", "both")["text"], "phone-ab12cd")
    check(published(ports, "phone-ab12cd") == {"drive", "recorder", "calc"}, "like everybody: no administration app")
    said = {a["alias"]: a for a in engine.giving("phone-ab12cd")["apps"]}
    check(said["connections"].get("by_name") is True and "by_name" not in said["drive"],
          f"the screen is told which app reaches it only by name, got {said}")
    check(all("by_name" not in a for a in engine.giving()["apps"]), "…and only when it asks for one office")
    # what a screen that starts from that answer saves, with one app taken off
    engine.terms("phone-ab12cd", give="some", apps=[a["alias"] for a in said.values() if not a.get("by_name") and a["alias"] != "calc"])
    check(published(ports, "phone-ab12cd") == {"drive", "recorder"}, f"one app less opens nothing new: {published(ports, 'phone-ab12cd')}")
    for name in ("drive", "recorder"):
        engine.terms("phone-ab12cd", give="some", apps=[name])
        check(only(ports)["phone-ab12cd"] == ["drive", "recorder"], f"an app's tiles go together, named by «{name}»: {only(ports)}")
    engine.terms("phone-ab12cd", give="some", apps=["connections"])
    check(published(ports, "phone-ab12cd") == {"connections"}, "ticked by a person, an administration app is given")
    # an office that joins again by itself keeps what a person narrowed since
    ports, engine, h = office()
    text = h.invite_create("sandbox", "both", reusable=True, apps=["drive", "calc"])["text"]
    join(h, text, "sandbox")
    engine.terms("sandbox", give="some", apps=["calc"])
    back = join(h, text, "sandbox")
    check(h.invites()[0]["uses"] == 2, f"it did join again: {h.invites()[0]} {back}")
    check(published(ports, "sandbox") == {"calc"}, f"the invite's list is written once: {published(ports, 'sandbox')}")
    # a join that is refused changes nothing for the office that holds the name
    ports, engine, h = office()
    join(h, h.invite_create("hp", "both", apps=["calc"])["text"], "hp")
    ports.records["hp"] = {**ports.records["hp"], "pair_id": "a-person-paired-it"}
    out = join(h, h.invite_create("hp", "both", apps=["connections", "drive"])["text"], "hp")
    check(ports.records["hp"]["pair_id"] == "a-person-paired-it", f"the join was refused, got {out}")
    check(published(ports, "hp") == {"calc"}, f"…and hp is given what it was: {published(ports, 'hp')}")
    # the same by the REAL writer (converge.set_home_serve), and from an office nobody was narrowed in: it reads a
    # map without `only` as «keep the lists there are», so putting the map back alone left the refused list in place
    for start, before in (({"*": {}}, {"drive", "recorder", "calc"}), ({}, set())):
        ports, engine, h = office()
        app.cv.set_home_serve({**start, "only": {}})
        ports.set_serve = app.cv.set_home_serve
        type(ports).served = property(lambda _: app.cv._read_home().get("serve") or {}, lambda *_: None)
        try:
            if start:
                join(h, h.invite_create("hp", "both")["text"], "hp")
                ports.records["hp"] = {**ports.records["hp"], "pair_id": "a-person-paired-it"}
                join(h, h.invite_create("hp", "both", apps=["connections", "calc"])["text"], "hp")
            else:
                def no():
                    raise PairError("refused", 409)
                refused(engine.narrowed, "hp", ["calc"], no)
            check(published(ports, "hp") == before, f"the real writer, from {start}: hp is given {published(ports, 'hp')}")
            check("only" not in ports.served, f"…and no list was left behind: {ports.served}")
        finally:
            del type(ports).served
    # …while a join that wrote the pair and failed after it leaves the list it was let in with
    ports, engine, h = office()
    try:
        def then():
            ports.records["late"] = {"id": "late"}
            raise RuntimeError("the store's disk is full")
        engine.narrowed("late", ["calc"], then)
    except RuntimeError:
        pass
    check(only(ports).get("late") == ["calc"], f"a pair that was written is not widened: {only(ports)}")
    check("רשימה" in refused(h.invite_create, "phone-ab12cd", "both", apps="drive"), "apps that is no list is refused, not «everything»")


def the_state_is_the_tunnels() -> None:
    app.DECL_DIR.mkdir(parents=True, exist_ok=True)
    home = "vps1"
    app.cv.home_office = lambda *_, **__: {"id": home, "domain": "example.org", "tunnel": {"slot": 1}, "serve": {}, "identity": {"wg": "k"}}
    rec = "id: {id}\nkind: paired\ntunnel: {{slot: {slot}, side: 1, role: host, dial: joiner, transport: tcp, port: 4280{slot}}}\n" \
          "links: [{{office: %s, direction: {d}}}]\n" % home
    for oid, slot, d in (("phone-0a0b0c", 5, "use"), ("phone-222222", 6, "both"), ("exw", 7, "use"), ("hp", 8, "both"),
                         ("phone-333333", 9, "use")):
        (app.DECL_DIR / f"{oid}.yaml").write_text(rec.format(id=oid, slot=slot, d=d))
    now = int(time.time())
    for oid, slot, more in (("phone-444444", 2, ""), ("asked", 3, f", asked_at: {now - 60}"), ("fell", 4, ""), ("never", 1, "")):
        (app.DECL_DIR / f"{oid}.yaml").write_text(f"paired_at: {now - 9000}\n" + rec.format(id=oid, slot=slot, d="both" + more))
    shook = {"wg5": 40, "wg6": 9000, "wg7": 40, "wg8": 9000, "wg2": 30, "wg3": 30, "wg4": 30, "wg1": 30}
    old = {"apps": [{"alias": "drive", "app": "drive", "port": 8975}], "generated_at": now - 600}
    app.catalog.load_all = lambda *_: {"fell": old, "asked": old}       # `asked` gave once, before it was asked again
    app._tunnel_measured = lambda: {k: {"handshake_age_s": v, "alive": v < 180, "endpoint": ""} for k, v in shook.items()}
    app._carry_measured = lambda: {}
    app._pair_delivery = lambda slot, state: {"door": {"checked": False}}
    app.projection.load_status = lambda *_: {"phone-222222": {"ok": False, "error": "timed out"},
                                             "hp": {"ok": False, "error": "timed out"},
                                             "phone-444444": {"ok": False, "error": "timed out"},
                                             "asked": {"ok": False, "error": "timed out"},
                                             "fell": {"ok": False, "error": "timed out"},
                                             "never": {"ok": False, "error": "timed out"},
                                             # what a pass from before the link was one-way left behind
                                             "exw": {"ok": False, "error": "old"}}
    said = {i["office"]: i for i in app.api_link()["items"]}

    def word(oid):
        return said[oid]["state"], said[oid]["verdict"]["ok"]
    check(word("phone-0a0b0c") == ("up", True), f"a handshake 40 s ago is «linked», got {word('phone-0a0b0c')}")
    check(word("exw") == ("up", True), f"…for an office too, whatever an old pass said, got {word('exw')}")
    check(word("phone-222222") == ("away", None), f"a phone that sleeps is away, and rings no alert: {word('phone-222222')}")
    check(word("hp") == ("down", False), f"an office that stopped answering is down: {word('hp')}")
    # asked for its apps here, and nobody there gave any yet: the tunnel is up and no list of its ever came
    for oid in ("phone-444444", "asked"):
        check(word(oid) == ("up", None) and said[oid]["not_given"] is True, f"{oid}: linked, gave nothing yet: {word(oid)}")
    check(word("fell") == ("down", False) and said["fell"]["not_given"] is False, f"one that did give and stopped is down: {word('fell')}")
    check(word("never") == ("down", False), f"an office paired both ways that never answered does not answer: {word('never')}")
    check(word("phone-333333") == ("unknown", None), f"never measured is said as that: {word('phone-333333')}")
    check(said["phone-0a0b0c"]["device"] == "phone" and said["hp"]["device"] == "office", "a phone is drawn as one")
    check(said["hp"]["takes"] is True and said["exw"]["takes"] is False, "whether its apps are shown here")
    told = []
    app._alert_link_drops([{"office": o, "label": o, "verdict": said[o]["verdict"]} for o in said],
                          now=int(time.time()) + 10 ** 6, notify=lambda *a, **k: told.append(a[0]) or True)
    app._alert_link_drops([{"office": o, "label": o, "verdict": said[o]["verdict"]} for o in said],
                          now=int(time.time()) + 2 * 10 ** 6, notify=lambda *a, **k: told.append(a[0]) or True)
    check(told and all("phone" not in t and "asked" not in t for t in told), f"only an office's fall is told, got {told}")
    check(not pair_api.is_phone("phone") and not pair_api.is_phone("phone-emu\n") and pair_api.is_phone("phone-0a0b0c"),
          "a phone is the name this office minted")


def main() -> int:
    the_invite_chooses()
    a_pair_is_changed_in_place()
    what_the_door_opens()
    the_state_is_the_tunnels()
    for f in FAIL:
        print("  ✗", f)
    print("terms:", "FAIL" if FAIL else "PASS")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
