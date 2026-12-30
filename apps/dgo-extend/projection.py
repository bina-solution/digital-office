"""dgo-extend.projection — the CONSUMING side: pull each peer's catalog, write `remote:` HERE.

The shape of the problem
------------------------
A linked office's apps must appear on this office's console, and layer 0 (which renders the routes,
the tiles and the network aliases) may read exactly ONE file: `platform.state.yaml`. It cannot read
this app's volume — office declarations and catalogs live here, deliberately, because "which offices
am I linked to" is not a fact of the machine's desired state but of a relationship.

So the relationship is PROJECTED onto the one file layer 0 can see. Every 60 s, on `link up` and on
demand, this module:

  1. reads the link plane (`converge.home_office()` + the declarations) — which peers exist, and in
     which direction the link carries;
  2. pulls each SERVING peer's catalog over the tunnel (`GET http://10.79.<slot>.2:8983/api/link/catalog`
     — the office's own compiled registry, projected by `catalog.py`), and stores it under
     `/data/remote/<office>.json` for the screens and the delivery plan;
  3. writes the `remote:` block of `platform.state.yaml` — the generalisation of the older `serve:`
     block, which is still READ as an alias of it for one release.

Why the state file is written through the control plane
-------------------------------------------------------
This container has no copy of the checkout, no SSH client and no engine socket, on purpose (see the
app's compose), so it cannot edit `platform.state.yaml` — and it should not: that file has ONE
writer, the compiler. The block is DECLARED to the control plane (`GET` / `PUT /api/remote` on
app-management, `read_state` / `write_state` below), which hands it to the compiler's own writer:
only a declaration that changed is written, and one the compiler cannot plan is refused with its
reasons, so a peer's catalog can never leave this office unable to compile.

It used to go through `computers`' `/exec` — a shell on the machine. An office with no door to its
own machine (hp-laptop runs no SSH server, by its owner's ruling) could then show nothing a linked
office gave it. When the control plane does not take the block, the pass keeps what it WANTED
(`desired`) and the machine can still declare it itself: `./dgo link project` (hooks/project).

What this module refuses to do
------------------------------
* It never falls back to the peer's `serve:` list. A peer that does not answer keeps the tiles of the
  LAST catalog it gave (the one on disk) and is reported as not answering beside them: "the office
  is asleep" is a state the console draws ON the tile, in Hebrew (contract §4), and a tile that left
  would say "the app is gone" — a different state. Until 2026-10-08 the block was built from one
  pass's answers alone, so with two peers the one that slept lost its tiles and with one peer it
  kept them (measured on the MacBook: hp-laptop's 14 tiles left at 11:54, and the card built for
  that state had two tiles to stand on). A peer that never gave a catalog shows nothing.
* It never touches the machine when the block would not change: the state file is committed by the
  owner and rendered by the compiler, and a write every 60 s would make `git status` useless for
  everybody else in this office.
* It never publishes a catalog whose `office` is not the office the link names (`catalog.parse`).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

import catalog

log = logging.getLogger("dgo-extend.projection")

#: How long a live fetch may take before the peer counts as unavailable. Short: this runs on a timer.
FETCH_TIMEOUT = 8.0
#: The block in `platform.state.yaml` this module owns. Layer 0 reads it (`platform/manager/serve.py`).
BLOCK = catalog.BLOCK
#: Where the fetched catalogs live (this app's own volume).
DEFAULT_DIR = "/data"


def state_block(catalogs: dict, home: dict, exclude: dict | None = None,
                own_address: str = "", peer_addresses: dict | None = None,
                direct: set | None = None, names: dict | None = None) -> list[dict]:
    """Fetched catalogs → the `remote:` entries the compiler validates. Pure.

    `home` is this office's own record, and `own_address` this office's own end of the pair as the
    machine's link record states it: the peer's tunnel address is DERIVED from that fact and never
    published by the peer, because a peer that could name its own address could point this office's
    edge anywhere. Which end is `.1` belongs to the PAIR (whoever renders it dials), so deriving it
    from a constant was wrong on the first real pair — see `peer_side`.

    TWO different exclusions, and they are not the same act:
      · the peer's own `serve.exclude` — an app it never published, so it is not here at all and this
        side has no way to know it exists;
      · `exclude[office]` — THIS office's "hide this over there from MY console". The app keeps
        running on the peer and the peer keeps publishing it (the catalog on disk still lists it, with
        `hidden: true` for the screens); what disappears is the tile, the router and the alias.
        Declaring it here and not on the peer is deliberate: hiding an app from one office's rail must
        not take it away from every other office that is linked to the same peer.
    """
    hide = {str(o): {str(a) for a in (v or [])} for o, v in (exclude or {}).items()}
    slot = int((home.get("tunnel") or {}).get("slot") or 0)
    if not slot:
        return []
    # Which end of the pair the peer holds: PER PEER when the caller knows it (one /24 per pair, so
    # two peers do not share an address), and otherwise derived from THIS office's own address in the
    # single-pair case (a fact of the pair — see peer_side). `own_address` is empty only before the
    # link's first record exists.
    address = f"10.79.{slot}.{peer_side(own_address)}"
    addresses = {str(k): str(v) for k, v in (peer_addresses or {}).items() if v}
    out = []
    for office, doc in sorted((catalogs or {}).items()):
        entry = _entry(office, doc, hide.get(office, set()), addresses.get(office) or address)
        if entry:
            # `names`: a peer of the herd is called what the herd file calls it (herd_names), whatever its catalog
            # says — unless the catalog's name was chosen over that very herd name (`label_over`, a person's rename)
            herd = (names or {}).get(office)
            if herd and doc.get("label_over") != herd:
                entry["label"] = dict(herd)
            out.append(entry)
    # An office a peer HANDS ON (`catalog.shared_sections`) is an entry of its own, reached through
    # that peer: the peer's address and door (`via`), its own alias namespace. An office this one is
    # linked to directly is always reached directly — `direct`, this office's own peers, whether or
    # not their catalog has arrived — and one office is never two entries: the compiler refuses a
    # block that names an office twice.
    taken = {e["office"] for e in out} | {str(o) for o in (direct or ())}
    for office, doc in sorted((catalogs or {}).items()):
        sections, dropped = catalog.shared_sections(doc, str(home.get("id") or ""))
        for why in dropped:
            log.warning("serve.shared: %s", why)
        for sec in sections:
            if sec["office"] in taken or sec["office"] in (catalogs or {}):
                continue
            entry = _entry(sec["office"], {**sec, "link": doc.get("link")},
                           hide.get(sec["office"], set()), addresses.get(office) or address)
            if entry:
                entry.update(via=office, link=office)
                out.append(entry)
                taken.add(sec["office"])
    return out


def _entry(office: str, doc: dict, hidden: set, address: str) -> dict | None:
    """One office's `remote:` entry from the catalog rows it publishes — or None when nothing is left."""
    apps = []
    for app in (doc.get("apps") or []):
        if str(app.get("alias") or "").lower() in hidden:
            continue
        row = {
            "app": app.get("app") or app.get("alias"),
            "alias": app.get("alias"),
            "port": app.get("port"),
            "name": (app.get("title") or {}).get("he") or app.get("alias"),
            "name_en": (app.get("title") or {}).get("en") or "",
            "icon": app.get("icon") or "external",
            "group": app.get("group") or "מרוחק",
            "desc": app.get("desc") or "",
            "order": app.get("order", 900),
            "module": app.get("module") or {"kind": "embedded"},
            "health": app.get("health") or "/healthz",
        }
        # the peer's own English of it, beside the English name: without it the compiler gives an English DGO the Hebrew
        # twice (the store's card of a linked app on EXW, 2026-12-29, DGO-3868)
        if isinstance(app.get("desc_en"), str) and app["desc_en"]:
            row["desc_en"] = app["desc_en"][:512]
        if (app.get("api") or {}).get("port"):
            row["agent_api_port"] = app["api"]["port"]
        if app.get("host"):
            row["host"] = app["host"]
        if (app.get("identity") or {}).get("to"):
            row["identity"] = {"to": app["identity"]["to"]}
        apps.append(row)
    # The DOORS WITH NO TILE the office gives this one (DGO-945): an address here and nothing else —
    # the three facts the compiler reads (`serve.plan`), never a tile's presentation. Hidden like an
    # app: the owner's "not this one" holds for a door too.
    doors = []
    for d in (doc.get("services") or []):
        if not isinstance(d, dict) or str(d.get("alias") or "").lower() in hidden:
            continue
        door = {"app": d.get("app"), "alias": d.get("alias"), "port": d.get("port")}
        # …and the paths the serving office narrowed it to (DGO-2050): the only door this office may
        # PUBLISH is one narrowed by its own office, so the compiler must see them (serve.publish_plan).
        if isinstance(d.get("paths"), list) and d["paths"]:
            door["paths"] = [str(p) for p in d["paths"]]
            # …and its office's consent to the internet, which publishing requires (serve.publish_plan)
            if d.get("public") is True:
                door["public"] = True
        doors.append(door)
    if not apps and not doors:
        return None
    entry = {"office": office,
             "label": doc.get("label") or {"he": office, "en": office},
             "link": office,
             "address": address,
             "commit": doc.get("commit") or "",
             "fetched": int(doc.get("generated_at") or time.time()),
             "apps": apps}
    if doors:
        entry["services"] = doors
    # The port the PEER's link door answers on (DGO-32): published by the office that owns the door,
    # never computed here. One listener per link, and the Host header picks the app behind it — so
    # every UI route of that office targets this port, and the apps' own ports stay in the catalog
    # only for the agent API (a CLI addresses a port, not a name).
    if isinstance(doc.get("link"), dict) and doc["link"].get("port"):
        entry["link_port"] = int(doc["link"]["port"])
    return entry


#: THE CONTROL PLANE — the one service that holds this office's checkout and its engine. What this
#: app wants declared (`remote:`) and applied is ASKED of it: the compiler there validates and
#: writes the block (`reconcile.set_remote`), and `apply` brings the link's sidecar in line.
#: Both used to be scripts this module carried and ran on "the machine that runs this office"
#: through `computers` — an SSH door. Two offices in a row had none (a Windows host has no sshd; a
#: MacBook's record of itself was stuck on a changed host key): the catalogs arrived, the screen
#: said "up, 9 apps", no tile ever appeared, and a person had to run `dgo link project`. The office
#: reaching its own state must not depend on a door to its own machine.
CONTROL_URL = os.environ.get("APPMGMT_URL", "http://app-management:8080").rstrip("/")
#: This app's id there — the app whose running services an apply brings in line.
SELF_APP = "dgo-extend"


def _fact(text: str, name: str) -> str:
    for line in (text or "").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    return ""


#: This office's OWN address in the pair, from the link's record on the machine — a FACT, in the order
#: the records are trusted: the addressing this office's tunnel applier reads, then the copy the link
#: step ships into the checkout for the machine that runs `wg-quick` there.
ADDRESS_READER = r'''
python3 - <<'PY'
import json, re
self_addr = ""
try:
    self_addr = (json.load(open("/tunnel/addressing.json", encoding="utf-8")) or {}).get("self") or ""
except Exception:
    self_addr = ""
if not self_addr:
    for p in (".dgo/addressing.json", ".dgo/wg0.conf"):
        try:
            text = open(p, encoding="utf-8").read()
        except OSError:
            continue
        if p.endswith(".json"):
            try:
                self_addr = (json.loads(text) or {}).get("self") or ""
            except ValueError:
                self_addr = ""
        else:
            m = re.search(r"^\s*Address\s*=\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})", text, re.M)
            self_addr = m.group(1) if m else ""
        if self_addr:
            break
print("SELF=" + self_addr)
PY
'''


#: The own-address read is one SSH round trip, and `sync` runs every 60 s: cached here, re-read
#: when it ages out (a link that is re-addressed converges, so ten minutes is generous).
_OWN = {"at": 0.0, "value": ""}


def own_address_cached(cv, ttl: float = 600.0) -> str:
    """This office's own end of the pair, from the machine's link record (cached briefly)."""
    now = time.time()
    if _OWN["value"] and now - float(_OWN["at"] or 0) < ttl:
        return str(_OWN["value"])
    value = read_own_address(cv, cv.LOCAL_MACHINE, cv.HOME_REPO)
    if value:
        _OWN.update({"at": now, "value": value})
    return value


def read_own_address(cv, machine: str, repo: str, timeout: int = 30) -> str:
    """This office's own tunnel address. Empty when there is no record yet.

    From the tunnel volume THIS container mounts — the addressing the tunnel's applier reads, which
    is the fact itself. The machine is asked only when that file names no address: the far end of a
    link whose tunnel runs on its host keeps its record in the checkout there."""
    try:
        local = json.loads((Path(os.environ.get("DGO_TUNNEL_DIR", "/tunnel")) / "addressing.json")
                           .read_text(encoding="utf-8")) or {}
        if local.get("self"):
            return str(local["self"])
    except (OSError, ValueError, AttributeError):
        pass
    if not repo:
        return ""
    r = cv.exec_on(machine, f"cd {cv.q(repo)} && {ADDRESS_READER}", timeout)
    if r.get("code") != 0:
        return ""
    return _fact(r.get("stdout") or "", "SELF")


def peer_side(own_address: str) -> int:
    """Which end of the pair the PEER holds, given the end THIS office holds.

    `net.py` gives a pair one /24 and two ends, and which one is `.1` is decided by whoever renders the
    pair (the office that can dial) — not by who consumes. Measured on the first real pair: the MacBook
    dials and holds `10.79.2.1`, while vps1, the office that SHOWS its apps, holds `10.79.2.2`. The
    constant `.2` that used to sit here therefore pointed vps1 at ITSELF: the catalog pull would have
    called vps1's own dgo-extend, and every remote tile would have proxied to a port on the wrong
    machine. An office with no record yet keeps the old default, and the caller reports that it guessed.
    """
    return 1 if str(own_address).strip().endswith(".2") else 2


def read_state(cv) -> list[dict]:
    """The `remote:` block as the FILE has it — the only honest answer to "what is declared"."""
    try:
        doc = cv._http("GET", f"{CONTROL_URL}/api/remote", timeout=40)
    except (OSError, ValueError):
        return []
    block = doc.get("remote") if isinstance(doc, dict) else None
    return block if isinstance(block, list) else []


def write_state(cv, block: list[dict]) -> dict:
    """Declare the block. Idempotent: the compiler writes only a declaration that changed, and
    refuses — with its reasons — one it could not plan, so a peer's catalog can never leave this
    office unable to compile."""
    apps = sum(len(e.get("apps") or []) for e in block)
    try:
        r = cv._http("PUT", f"{CONTROL_URL}/api/remote", {"remote": block}, timeout=60)
    except (OSError, ValueError) as e:
        return {"written": False, "apps": apps,
                "error": f"the control plane did not answer ({type(e).__name__})"}
    if r.get("_status"):
        return {"written": False, "apps": apps, "error": str(r.get("error") or r["_status"])[-400:],
                "refused": list(r.get("refused") or [])}
    return {"written": bool(r.get("written")), "apps": apps}


#: How often a projection-driven apply may run. A link that flaps (a laptop closing, a tunnel
#: re-dialing) must not become a loop that recreates the edge's containers every minute.
APPLY_MIN_SECONDS = int(os.environ.get("DGO_LINK_APPLY_SECONDS", "600"))
APPLY_STAMP = "link-apply.json"


def _rendered(block: list[dict]) -> dict[tuple[str, str], str]:
    """`(office, alias)` → everything the compiler renders for that app: its own row, and the two
    facts of its office's pair that every route of that office is built from."""
    out = {}
    for e in block or []:
        pair = [e.get("address"), e.get("link_port")]
        # …a door with no tile too (DGO-945): a new one is a new network alias, which only an apply
        # renders — the same step a new app's route and tile wait for.
        for a in list(e.get("apps") or []) + list(e.get("services") or []):
            out[(str(e.get("office") or ""), str(a.get("alias") or ""))] = \
                json.dumps([a, pair], sort_keys=True, ensure_ascii=False)
    return out


def _stamp(base: str) -> dict:
    try:
        d = json.loads((Path(base) / APPLY_STAMP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _last_apply(base: str) -> int:
    try:
        return int(_stamp(base).get("at") or 0)
    except (TypeError, ValueError):
        return 0


def pending_apply(base: str) -> list[str]:
    """The apps (`office/alias`) a pass found new while the window held the apply back — or whose apply did
    not succeed. They wait in the stamp and the first pass after the window applies them, though nothing in
    the block has changed by then (DGO-1314: a second new app five minutes after the first was dropped, and
    its tile waited for some later change or a hand-run converge)."""
    p = _stamp(base).get("pending")
    return sorted({str(x) for x in p}) if isinstance(p, list) else []


#: Applies that failed in a row before what waits on them is held for the next change or a converge.
APPLY_MAX_FAILED = 3


def _failed_applies(base: str) -> int:
    try:
        return int(_stamp(base).get("failed") or 0)
    except (TypeError, ValueError):
        return 0


def _keep_pending(base: str, apps: list[str]) -> None:
    stamp = _stamp(base)
    stamp["pending"] = sorted(set(apps))
    try:
        (Path(base) / APPLY_STAMP).write_text(json.dumps(stamp, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def apply_new_remote_apps(cv, home: dict, before: list[dict], after: list[dict],
                          base: str = DEFAULT_DIR, timeout: int = 420) -> dict:
    """Turn a NEW remote app into a route and a tile, instead of waiting for someone to run `dgo run`.

    Measured twice on 2026-10-02, from both ends: a peer published an app, the projection wrote it
    into `platform.state.yaml`, its catalog grew — and the console showed nothing at all until a
    converge was run by hand. The block is the compiler's INPUT; the compiler, the edge's file and
    the link's network aliases are what make it visible, and this is that step.

    It is one request to the control plane (`POST /api/apps/<this app>/apply`): recompile, let
    compose recreate the link's sidecar with its new aliases, and make sign-in serve the new host —
    so a brand-new remote host is served by the identity layer rather than answering 404 from it.

    Runs when the block GAINED an app or CHANGED one it had — a port that moved, a door, an address
    (measured 2026-10-05 on the MacBook: the plan moved its listener for vps1's agent to another
    port, the block said so, nothing rendered, and the CLI went on dialling the old port from a
    stale registry record). Never because an app went AWAY: that is a tile that lingers until the
    next converge, a far better failure than an unattended loop restarting the office's edge every
    time a laptop sleeps. And at most once per `APPLY_MIN_SECONDS` — what the window holds back is KEPT
    (`pending_apply`) and applied by the first pass after it.
    """
    was, now = _rendered(before), _rendered(after)
    changed = {f"{o}/{a}" for (o, a), row in now.items() if was.get((o, a)) != row}
    waiting = set(pending_apply(base))
    gained = sorted(changed | waiting)
    if not gained:
        return {"ran": False, "reason": "no new or changed remote app"}
    failed = _failed_applies(base)
    if not changed and failed >= APPLY_MAX_FAILED:
        # what waits only because the apply FAILED is not asked again for ever: every try recompiles and recreates
        # the link's sidecar, and a failure that does not clear by itself became a restart of the link every ten
        # minutes (the second reader, DGO-1314). The next change, or a converge, applies it.
        return {"ran": False, "reason": f"held: the last {failed} applies failed — the next change or a converge "
                                        f"applies it", "pending": gained}
    since = int(time.time()) - _last_apply(base)
    if since < APPLY_MIN_SECONDS:
        _keep_pending(base, gained)
        return {"ran": False, "reason": f"applied {since}s ago", "pending": gained}
    return apply_now(cv, gained, base, timeout)


def apply_now(cv, new: list[str], base: str = DEFAULT_DIR, timeout: int = 420) -> dict:
    """The compile itself — that one request to the control plane — and its stamp.

    For the pass above, and for the ONE act that compiles an app going away: an unpairing. That is
    a person's act, not a laptop asleep — and without it the office's tiles and routes stayed on the
    console until the next `dgo run` (2026-10-08, hp-laptop: sixteen tiles of vps1 and 249 lines of
    the edge's file, half an hour after the pair was removed)."""
    try:
        r = cv._http("POST", f"{CONTROL_URL}/api/apps/{SELF_APP}/apply", {}, timeout=timeout)
    except (OSError, ValueError) as e:
        r = {"error": f"the control plane did not answer ({type(e).__name__})"}
    report = {"ran": True, "at": int(time.time()), "new": new,
              "ok": bool(r.get("ok")), "tail": str(r.get("error") or "")[-400:]}
    if not report["ok"]:
        # an apply that failed is tried again after the window, not dropped — with whatever was already
        # waiting (an unpairing's apply names no app) — up to APPLY_MAX_FAILED times in a row. One that succeeded
        # compiled the whole block: nothing waits, and the count starts again.
        report["pending"] = sorted(set(new) | set(pending_apply(base)))
        report["failed"] = _failed_applies(base) + 1
    try:
        (Path(base) / APPLY_STAMP).write_text(json.dumps(report, ensure_ascii=False),
                                              encoding="utf-8")
    except OSError:
        pass
    return report


# ── the pull ─────────────────────────────────────────────────────────────────────────────────────
def plan_peers(home: dict, base: str = "") -> list[dict]:
    """The peers this office's own LINK PLAN names — the links shipped to it, not declarations.

    A declaration is how the office that DRIVES a link describes it, and it lives there; the office
    that only CONSUMES has none — it does not manage the other office, and it may not even be able to
    reach it over SSH (the home office behind NAT, which dials out). Yet the plan the link step
    rendered for it names every peer and every door: `use` rules carry the peer's own tunnel address.
    Reading that file is what makes the consuming side of a one-way link exist.

    Measured 2026-10-02: vps1's plan held `use` rules for `macbook` while its console showed no tile
    for that office's apps — the tunnel, the door and the delivery were all fine, and `peers()` only
    ever looked at declarations, so nothing was ever pulled.

    Returns `[{office, address, slot, control, door}]`: the peer's end of the pair (empty when the plan
    does not state one), the pair's slot, the port OUR OWN listener for that peer's catalog answers on
    (`linkproxy.control_port(slot)` — one per pair, which is why it is read from the plan instead of
    assumed), and `door` — the port OUR OWN door for that pair listens on (`linkproxy.door_port`),
    which is what every UI route of that office has to target here (see `apply_plan`).
    """
    import linkproxy
    directory = base or os.environ.get("DGO_TUNNEL_DIR", "/tunnel")
    try:
        doc = json.loads((Path(directory) / "link-proxy.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    mine = str(home.get("id") or "")
    out: dict[str, dict] = {}
    for rule in doc.get("rules") or []:
        if not isinstance(rule, dict) or str(rule.get("direction") or "") != "use":
            continue
        oid = str(rule.get("office") or "").strip()
        if not oid or oid == mine:
            continue
        entry = out.setdefault(oid, {"office": oid, "address": "", "agents": {},
                                     "slot": int(rule.get("slot") or 0), "control": 0, "door": 0})
        if not entry["slot"]:
            entry["slot"] = int(rule.get("slot") or 0)
        if str(rule.get("app") or "") == linkproxy.SELF_APP and rule.get("port"):
            entry["control"] = int(rule["port"])
        if str(rule.get("kind") or "") == "door" and rule.get("port"):
            entry["door"] = int(rule["port"])
        if str(rule.get("kind") or "") == "agent" and rule.get("port"):
            entry["agents"][str(rule.get("app") or "")] = int(rule["port"])
        target = str(rule.get("target") or "")
        host = target.split(":", 1)[0] if target else ""
        if host and not entry["address"]:
            entry["address"] = host
    return [out[k] for k in sorted(out)]


def own_plan(home: dict, base: str = "") -> dict:
    """This office's own link plan, by peer — from the TUNNEL volume, where the plan is rendered.

    `sync` used to read it from `base`, which is this app's STATE directory (`/data`): the file is not
    there, so the plan was always empty and both facts it carries fell back to guesses — the peer's
    address derived from the HOME slot, and the door port taken from what the peer published. Both
    guesses are right for an office with ONE pair whose slot is its own, and wrong for a second pair
    (measured 2026-10-05 on hp-laptop, home slot 1, paired with the MacBook on slot 4: the block said
    `address: 10.79.1.2, link_port: 9002` while the pair is `10.79.4.2` and its door here is 9004).
    `base` is still tried second, for a rig that renders a plan beside its state.
    """
    rows = plan_peers(home) or (plan_peers(home, base) if base else [])
    return {p["office"]: p for p in rows}


def apply_plan(block: list[dict], plan: dict) -> list[dict]:
    """Write into each entry the two facts only THIS office's own plan knows about that pair.

    * `address` — the peer's end of the pair's /24.
    * `link_port` — OUR door for that pair. Every UI route of that office targets
      `http://<alias>.<office>:<link_port>` on the link proxy, so the port has to be one the proxy
      listens on HERE. The peer publishes ITS door (`catalog.link.port`), and with one pair per office
      that is the same number — the door is `9000 + slot` on both ends. With several pairs a peer
      publishes a single number (the pair it considers primary), and for every other pair that number
      is a port nothing listens on here: a tile that answers 502 over a healthy tunnel.
    * `agent_api_port` — OUR listener for that app's agent API. It is the port the peer published
      unless another peer published the same number, in which case the plan moved this one
      (`linkproxy.AGENT_BASE`) — and `http://<alias>.<office>:<the published port>` would then be
      answered by the OTHER office's agent, since every alias here is one address.
    A peer the plan does not name (an older plan, a link this office was only given) keeps what the
    catalog said. An office reached THROUGH a peer (`via`) is reached on that peer's pair — its address
    and its door are the via pair's.
    """
    for entry in block:
        mine = (plan or {}).get(entry.get("via") or entry.get("office")) or {}
        if mine.get("address"):
            entry["address"] = str(mine["address"])
        if mine.get("door"):
            entry["link_port"] = int(mine["door"])
        for app in entry.get("apps") or []:
            ours = (mine.get("agents") or {}).get(str(app.get("app") or ""))
            if ours and app.get("agent_api_port"):
                app["agent_api_port"] = int(ours)
            # A screen and its agent on one port (C39, `catalog.ONE_PORT`): the plan gives that door a
            # listener of its own (`linkproxy.build_multi`). One it did not place is no door HERE — and a
            # block naming the tile's port twice is refused by the compiler, the whole block with it.
            if app.get("agent_api_port") and str(app.get("agent_api_port")) == str(app.get("port")):
                app.pop("agent_api_port", None)
    return block


def peers(home: dict, offices: list[dict], plan_base: str = "") -> list[dict]:
    """The offices this one CONSUMES from: a declared link whose direction is `use` here.

    Direction, not intent: `links: [{office: vps1, direction: use}]` on the PEER's record means the
    peer uses THIS office's apps, so this office's link to it is the reverse (`linkproxy.mirror`).
    Only the peer whose apps we consume has a catalog we need, and asking a peer that consumes US
    would collect a list this office has no door to reach.

    Two sources, and the second is what closes the one-way case: the declarations this office holds
    (it drives those links) and the peers its own plan names (`plan_peers` — the links it was given).
    A peer in both is one, not two.
    """
    import linkproxy
    out = []
    for office in offices:
        oid = str(office.get("id") or "")
        if not oid or oid == home.get("id"):
            continue
        link = linkproxy._link_of(office, str(home.get("id") or "local"))
        if not link:
            continue
        # `both` consumes too — a bidirectional link is one whose peer's apps this office shows.
        if linkproxy.mirror(link.get("direction")) not in ("use", "both"):
            continue
        out.append({"office": oid, "machine": office.get("machine"),
                    "domain": office.get("domain")})
    seen = {p["office"] for p in out}
    for p in plan_peers(home, plan_base):
        if p["office"] not in seen:
            out.append({"office": p["office"], "machine": "", "domain": "",
                        "address": p.get("address") or ""})
            seen.add(p["office"])
    return out


def catalog_url(home: dict = None, host: str = "", port: int = catalog.CATALOG_PORT) -> str:
    """Where a peer's catalog answers FROM HERE: the link proxy, on this app's own port.

    NOT the peer's tunnel address, and that is the correction rather than a preference: the tunnel
    address exists only inside the tunnel container's namespace, and this app runs beside it on the
    office network with no route to it. The proxy is the one process that listens here and forwards
    into the tunnel, and this office's `use` rule for the peer's catalog (`linkproxy.build`) is what
    puts a listener there — before either office knows anything about the other's apps.

    Never the peer's public domain either: the catalog is part of the LINK (`catalog.with_control`),
    and a peer that must be reachable over the internet for this office to list its apps is not a
    link, it is a second front door.
    """
    host = host or os.environ.get("DGO_LINK_PROXY_HOST", "dgo-net")
    return f"http://{host}:{int(port)}/api/link/catalog"


#: How long a peer's agent credential is trusted before it is asked for again, and how long a pull
#: that failed waits: a token the peer's agent re-mints is picked up within the first, and a peer that
#: predates the route (a 404) is not asked every pass.
AGENT_PULL_SECONDS = 3600
AGENT_RETRY_SECONDS = 600
_agent_pulls: dict = {}


def pull_agents(cv, home: dict, oid: str, cat: dict, url: str, address: str = "",
                now: float | None = None) -> dict:
    """Take, over the link, the credential of every agent `oid` gives this office (DGO-1127).

    The serving office's converge used to push it over ssh (`converge._handoff_agents`), so a pairing
    and an office with no sshd never handed one over, and `dgo agent --office <oid>` was a 401. It is
    asked here, through the pair's control listener (`url` is the catalog's), with the secret both
    ends of the pair hold, and kept where `dgo agent` and `dgo remote` look for it:
    `converge.agent_instance(oid, app)`. Per app `{instance, ok, changed | reason}`; never raises."""
    import links
    now = time.time() if now is None else now
    # Only the apps that are due ask anything — the vault included: each secret read is a line in
    # its grant log, and a pass runs every minute.
    due = [a for a in (cat.get("apps") or []) if isinstance(a, dict) and isinstance(a.get("api"), dict)
           and a["api"].get("port") and now >= _agent_pulls.get((oid, str(a.get("app") or "")), 0)]
    if not due:
        return {}
    me = str(home.get("id") or "local")
    try:
        pair = links.pair_tokens(me, oid)
        why = "" if pair else f"no secret for the pair with {oid} in this vault"
    except links.LinkError as e:
        pair, why = [], str(e)
    if not pair:
        for a in due:
            _agent_pulls[(oid, str(a.get("app") or ""))] = now + AGENT_RETRY_SECONDS
        return {"*": {"ok": False, "reason": why}}
    base = url.rsplit("/api/link/catalog", 1)[0]
    out = {}
    for a in due:
        app = str(a.get("app") or "")
        iid = cv.agent_instance(oid, app)
        try:
            out[app] = _pull_one(cv, links, base, a, app, iid, me, oid, pair, address, now)
        except Exception as e:                                # noqa: BLE001 — one peer's answer is not the pass
            out[app] = {"instance": iid, "ok": False, "reason": f"{type(e).__name__}: {e}"}
        _agent_pulls[(oid, app)] = now + (AGENT_PULL_SECONDS if out[app].get("ok") else AGENT_RETRY_SECONDS)
    return out


def _pull_one(cv, links, base: str, a: dict, app: str, iid: str, me: str, oid: str, pair: list,
              address: str, now: float) -> dict:
    """One app's credential: every secret this office holds for the pair is offered in turn (a stale
    one is refused with 403 and the next is tried), then written — if the pair is still there."""
    doc, status = {}, 0
    for _name, secret in pair:
        doc = cv._http_auth("GET", f"{base}/api/link/agent/{a.get('alias') or app}", secret,
                            timeout=FETCH_TIMEOUT * 3)
        doc = doc if isinstance(doc, dict) else {}
        status = int(doc.get("_status", 200) or 0)
        if status != 403 or doc.get("code") == "not_named":
            break
    if status == 403 and doc.get("code") == "not_named":
        # The serving office no longer NAMES this agent (DGO-1127): a copy taken before is dropped here,
        # so a token it stopped giving is not one this office keeps offering.
        dropped = links.forget(iid, oid)
        return {"instance": iid, "ok": False, "dropped": dropped,
                "reason": f"{oid} does not name {app} for its agent token" + (" — the copy here was removed" if dropped else "")}
    token = str(doc.get("token") or "") if status == 200 else ""
    if len(token) < 32:
        return {"instance": iid, "ok": False, "reason": f"HTTP {status}: {doc.get('error') or 'no token'}"}
    # An unpair that ran while this pass was asking has removed the pair's secret: writing now would
    # leave a credential with no pair behind it. Asked of the vault now, never a held token (DGO-3549).
    if not links.pair_tokens(me, oid, fresh=True):
        return {"instance": iid, "ok": False, "reason": f"the pair with {oid} is gone"}
    label = doc.get("label") if isinstance(doc.get("label"), str) else ""
    changed = links.put({
        "id": iid, "protocol": links.PROTOCOL,
        "label": f"הסוכן של {label or oid} — {app}",
        "account_hint": f"{me}->{oid} agent:{app}",
        "secret": {"token": token, "office": oid, "label": label, "peer": me,
                   "app": app, "alias": str(doc.get("alias") or app), "address": address,
                   "port": int(doc.get("port") or a["api"]["port"]), "direction": "use",
                   "created_at": int(now)}})
    if changed:
        log.info("the agent credential of %s/%s is in this vault (%s)", oid, app, iid)
    return {"instance": iid, "ok": True, "changed": changed}


SECRET_PULL_SECONDS = 600
_secret_pulls: dict = {}
#: a vault instance id, `<protocol>-<suffix>` — the holder's app.py checks the same shape
_SECRET_ID_RE = re.compile(r"[a-z][a-z0-9_]{1,40}-[a-z0-9][a-z0-9_.\-]{0,62}")
#: a catalog row, `row:<connection id>` (C21) — the holder's app.py checks the same shape
_ROW_REF_RE = re.compile(r"row:[a-z0-9][a-z0-9_.\-]{0,80}")


def taken_secrets(oid: str) -> list[str]:
    """What THIS office takes from `oid` — named one by one in its own .env, `DGO_TAKE_SECRETS=<office>=<instance>`,
    or `<office>=row:<connection id>` for a catalog row's value (C21).

    BOTH ends decide (the second reader, DGO-1330): the holder names what it gives (DGO_SERVE_SECRETS), and the
    puller names what it lets into its vault. A holder alone must never choose what lands here — not an id, not
    a protocol, not how many: a compromised peer could otherwise plant a link row or replace an agent's address."""
    out = []
    for word in re.split(r"[,\s]+", os.environ.get("DGO_TAKE_SECRETS") or ""):
        who, _, iid = word.strip().partition("=")
        iid = iid.strip()
        if who.strip().lower() == oid.lower() and (_SECRET_ID_RE.fullmatch(iid) or _ROW_REF_RE.fullmatch(iid)) \
                and iid not in out:
            out.append(iid)
    return out


def _is_copy_of(row: dict, oid: str) -> bool:
    """A row this office holds AS A COPY from `oid`: its hint says so; never a link's own row."""
    import links
    return f"from:{oid}" in str(row.get("account_hint") or "") and row.get("protocol") != links.PROTOCOL \
        and not str(row.get("id") or "").startswith(links.PROTOCOL)


def pull_secrets(cv, home: dict, oid: str, url: str, now: float | None = None) -> dict:
    """Take, over the link, every secret `oid` gives this office (its DGO_SERVE_SECRETS), into THIS vault
    (DGO-1330, «סודות תמיד במק»). The holder answers through the pair's control listener with the same three
    checks as an agent's credential (app.api_link_secret). A copy keeps its id, protocol and label — what an app
    here looks it up by — and carries `office` in its secret, which is what marks it a copy: a row of this
    office's own by that id is never replaced, and a copy the holder no longer gives is removed. `{id: {ok,
    changed|reason}}`; never raises."""
    import links
    now = time.time() if now is None else now
    if now < _secret_pulls.get(oid, 0):
        return {}
    _secret_pulls[oid] = now + SECRET_PULL_SECONDS
    me = str(home.get("id") or "local")
    try:
        pair = links.pair_tokens(me, oid)
    except links.LinkError as e:
        return {"*": {"ok": False, "reason": str(e)}}
    if not pair:
        return {"*": {"ok": False, "reason": f"no secret for the pair with {oid} in this vault"}}
    base = url.rsplit("/api/link/catalog", 1)[0]

    def ask(path: str) -> dict:
        doc = {}
        for _name, secret in pair:                           # a stale pair secret is refused; try the next
            doc = cv._http_auth("GET", f"{base}{path}", secret, timeout=FETCH_TIMEOUT * 3)
            doc = doc if isinstance(doc, dict) else {}
            if int(doc.get("_status", 200) or 0) != 403 or doc.get("code"):
                break
        return doc

    try:
        listed = ask("/api/link/secrets")
    except Exception as e:                                   # noqa: BLE001 — a peer's failure is a state, never the pass
        return {"*": {"ok": False, "reason": f"{type(e).__name__}: {e}"}}
    if int(listed.get("_status", 200) or 0) != 200:
        return {"*": {"ok": False, "reason": f"HTTP {listed.get('_status')}: {listed.get('error') or 'no list'}"}}
    offered = {str(i) for i in (listed.get("secrets") or []) if isinstance(i, str)}
    # only what BOTH ends name: the holder's list is an offer, this office's DGO_TAKE_SECRETS the acceptance
    given = [iid for iid in taken_secrets(oid) if iid in offered]
    out = {}
    for iid in given:
        try:
            out[iid] = _take_row(links, ask, iid, oid, me) if iid.startswith("row:") \
                else _take_secret(links, ask, iid, oid, me)
        except Exception as e:                               # noqa: BLE001 — one secret is not the pass
            out[iid] = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
    # what `oid` no longer gives (or this office no longer takes) goes: a copy marked as ITS, never a row of this office
    try:
        rows = links._call("GET", "/api/instances").get("instances") or []
    except links.LinkError:
        rows = []
    for r in rows:
        rid = str(r.get("id") or "")
        if rid and rid not in given and _is_copy_of(r, oid):
            try:
                if links.forget(rid, oid):
                    out[rid] = {"ok": True, "dropped": True}
                    log.info("%s no longer gives %s: the copy here was removed", oid, rid)
            except links.LinkError as e:
                out[rid] = {"ok": False, "reason": str(e)}
    for ref in _drop_row_copies(links, oid, keep=given):
        out[ref] = {"ok": True, "dropped": True}
        log.info("%s no longer gives %s: the copy here was removed", oid, ref)
    return out


def _row_copies(links) -> list[dict] | None:
    """[{id, office, …}] — the catalog rows THIS vault holds as copies (connections' /api/copies, C21), or None from a
    connections that predates row copies: it would store a copy as this office's own value, so nothing is written."""
    try:
        return [c for c in links._call("GET", "/api/copies").get("copies") or [] if isinstance(c, dict)]
    except links.LinkError as e:
        if e.status in (404, 405):
            return None
        raise


def _drop_row_copies(links, oid: str, keep: list[str] = ()) -> list[str]:
    """Remove every row copy `oid` gave that is not in `keep` — through the row's own route, which removes only a value
    still marked as `oid`'s (never one this office saved since). The `row:<id>` refs that went."""
    gone = []
    try:
        copies = _row_copies(links) or []
    except links.LinkError as e:
        log.warning("the row copies of %s were not listed: %s", oid, e)
        return gone
    for c in copies:
        ref = f"row:{c.get('id')}"
        if c.get("office") == oid and ref not in keep:
            try:
                if links._call("DELETE", f"/api/set/{c['id']}", {"copy_of": oid}).get("dropped"):
                    gone.append(ref)
            except links.LinkError as e:
                log.warning("the copy %s of %s was not removed: %s", ref, oid, e)
    return gone


def _take_row(links, ask, ref: str, oid: str, me: str) -> dict:
    """A catalog row `oid` gives (C21): kept in THIS vault as that row's value, marked as `oid`'s, through the row's
    own route (/api/set with `copy_of`) — which refuses, under the vault's lock, to replace a value this office set
    itself or another office gave. The row is the one this office NAMED: the holder's answer must say that row."""
    cid = ref[len("row:"):]
    if not _ROW_REF_RE.fullmatch(ref) or cid.startswith(("dgo-link", links.PROTOCOL)):
        return {"ok": False, "reason": f"{ref} is not a row this office keeps a copy of"}
    doc = ask(f"/api/link/secret/{ref}")
    status = int(doc.get("_status", 200) or 0)
    value = doc.get("value") if status == 200 else None
    if not isinstance(value, str) or not value or doc.get("row") != cid:
        return {"ok": False, "reason": f"HTTP {status}: {doc.get('error') or 'no value'}"}
    if _row_copies(links) is None:
        return {"ok": False, "reason": "this office's connections keeps no row copies yet (it predates C21) — "
                                       "update it; nothing written"}
    if not links.pair_tokens(me, oid, fresh=True):           # unpaired while asking: keep nothing of it
        return {"ok": False, "reason": f"the pair with {oid} is gone"}
    try:
        got = links._call("POST", f"/api/set/{cid}", {"value": value, "copy_of": oid})
    except links.LinkError as e:
        if e.status in (404, 409):
            return {"ok": False, "reason": f"{cid} here: {e} — kept as it is"}
        raise
    if got.get("changed"):
        log.info("%s's row %s is in this vault (a copy)", oid, cid)
    return {"ok": True, "changed": bool(got.get("changed"))}


def _take_secret(links, ask, iid: str, oid: str, me: str) -> dict:
    doc = ask(f"/api/link/secret/{iid}")
    status = int(doc.get("_status", 200) or 0)
    secret = doc.get("secret") if status == 200 else None
    protocol = str(doc.get("protocol") or "")
    if not isinstance(secret, dict) or not secret or not protocol:
        return {"ok": False, "reason": f"HTTP {status}: {doc.get('error') or 'no secret'}"}
    # the holder does not choose what kind of row lands here: the id is the vault's shape and of its own protocol,
    # and nothing link-shaped — a planted `dgo_link` row would steer this office's agents (the second reader, F1)
    if not _SECRET_ID_RE.fullmatch(iid) or not iid.startswith(protocol + "-") \
            or protocol == links.PROTOCOL or iid.startswith(links.PROTOCOL):
        return {"ok": False, "reason": f"{iid} ({protocol}) is not a secret this office keeps a copy of"}
    try:
        rows = links._call("GET", "/api/instances").get("instances") or []
        row = next((r for r in rows if r.get("id") == iid), None)
        have = links._call("GET", f"/api/instances/{iid}/secret").get("secret") or {} if row else None
    except links.LinkError as e:
        if e.status != 404:
            raise
        row, have = None, None
    if row is not None and (not _is_copy_of(row, oid) or str((have or {}).get("office") or "") != oid
                            or row.get("protocol") != protocol):
        # this office's OWN row by that id — its master, an agent credential, another office's copy: never
        # replaced by a pull, whatever its secret says (the second reader, F2)
        return {"ok": False, "reason": f"{iid} here is not a copy from {oid} — kept as it is"}
    if not links.pair_tokens(me, oid, fresh=True):           # unpaired while asking: keep nothing of it
        return {"ok": False, "reason": f"the pair with {oid} is gone"}
    copy = {**secret, "office": oid}
    hint = f"{str(doc.get('account_hint') or '').strip()} · from:{oid}".strip(" ·")
    if row is None:
        links._call("POST", "/api/instances", {"id": iid, "protocol": protocol,
                                               "label": doc.get("label") or iid, "account_hint": hint,
                                               "secret": copy})
        log.info("%s's secret %s is in this vault (a copy)", oid, iid)
        return {"ok": True, "changed": True}
    if {k: v for k, v in have.items()} == copy:
        return {"ok": True, "changed": False}
    links._call("PUT", f"/api/instances/{iid}/secret", {"secret": copy, "replace": True})
    return {"ok": True, "changed": True}


def forget_secrets(oid: str) -> list[str]:
    """An unpaired office's copies go, and its pull is asked again at once on a new pair (the second reader, F3):
    after an unpair `pull_secrets` is never called for it again, so its own sweep would never run."""
    import links
    _secret_pulls.pop(oid, None)
    gone = []
    try:
        rows = links._call("GET", "/api/instances").get("instances") or []
    except links.LinkError as e:
        log.warning("the secret copies of %s were not listed: %s", oid, e)
        return gone
    for r in rows:
        rid = str(r.get("id") or "")
        if rid and _is_copy_of(r, oid):
            try:
                if links.forget(rid, oid):
                    gone.append(rid)
            except links.LinkError as e:
                log.warning("the copy %s of %s was not removed: %s", rid, oid, e)
    return gone + _drop_row_copies(links, oid)


def forget_agents(oid: str) -> None:
    """An unpaired office's pulls are forgotten, so a pair made again is asked on the next pass."""
    for key in [k for k in list(_agent_pulls) if k[0] == oid]:   # the projection thread may add keys meanwhile
        _agent_pulls.pop(key, None)


def fetch(cv, url: str, expect_office: str = "", timeout: float = FETCH_TIMEOUT) -> dict:
    """One peer's catalog, validated. Failures are states with a sentence, never exceptions."""
    try:
        doc = cv._http("GET", url, timeout=timeout)
    except Exception as e:                                   # noqa: BLE001 — a sleeping peer
        return {"error": f"{type(e).__name__}", "url": url}
    # THE DOOR'S OWN ANSWER IS NOT A CATALOG. `cv._http` hands an HTTP error back as its body plus
    # `_status`, and this office's link proxy answers a peer it cannot reach with an empty 502. Run
    # through the catalog's validator, that read „catalog.office None אינו מזהה לשכה תקין” — a sentence
    # about the SHAPE of a document, for a peer that never spoke (measured 2026-10-12, lnk-032, and
    # 2026-10-15, DGO-541). Any non-2xx is "she did not answer"; a 502 says it through the link.
    status = doc.get("_status") if isinstance(doc, dict) else None
    if status is not None and not 200 <= int(status) < 300:
        why = "הלשכה לא ענתה דרך הקישור" if int(status) == 502 else "הקישור לא החזיר קטלוג"
        return {"error": f"{why} (HTTP {int(status)})", "url": url, "status": int(status)}
    try:
        cat = catalog.parse(doc, expect_office)
    except catalog.CatalogError as e:
        return {"error": str(e), "url": url}
    return {"catalog": cat}


def herd_names(home: dict, offices: list) -> dict:
    """{peer: the herd file's {he, en}} for every peer that is the herd's by KEY (give.herd_peer: both ends' keys as
    the file writes them) — the name this console draws for it (state_block `names`). From THIS office's own copy of
    herd.yaml, so a rename there reaches this console with this office's own update: a peer that sleeps, or whose
    link is down, is drawn by its new name from its last catalog (the owner, msg 2808). A client's office is not
    the herd's and keeps the name it publishes."""
    import give
    doc = give.load_herd()
    out = {}
    for rec in offices or []:
        if isinstance(rec, dict) and give.herd_peer(doc, home, rec):
            pair = give.herd_label(doc, give.entry_of(doc, str(rec.get("id") or "")))
            if pair:
                out[str(rec.get("id"))] = pair
    return out


def projected(pulled: dict, stored: dict, failed) -> dict:
    """The catalogs one pass projects: what each peer answered NOW, and for a peer that did not
    answer, the catalog it gave LAST. Pure.

    Its tiles stay; the status written beside the block is what says the office is not answering,
    and the console draws that on the tile. A stored catalog with no failure of this pass behind it
    adds nothing — an office that answered is taken at its word, app that left included."""
    return {**{o: stored[o] for o in failed if o in stored}, **pulled}


#: An office that has only just gone silent is asked again within seconds, for this many passes;
#: until they are spent its silence is not yet a verdict (`retried`).
QUICK_RETRIES = 5


def silent_passes(before: dict, errors) -> dict:
    """Per office, the passes in a row it has not answered: one more for each office silent in this
    pass, and no entry for one that answered. Pure."""
    return {o: before.get(o, 0) + 1 for o in errors or ()}


def retried(silent: dict, office: str) -> bool:
    """Is this office inside its quick retries — silent, and not for long enough to say so?"""
    return 0 < silent.get(office, 0) <= QUICK_RETRIES


def sync(cv, base: str = DEFAULT_DIR, replan=None) -> dict:
    """One full pass: pull every peer, store, project onto `platform.state.yaml`. Never raises.

    `replan` renders the delivery plan (the app's `render_link_proxy`). It is called HERE, between
    storing the catalogs and writing the block, because the block states ports only the plan decides
    — and a block written from the plan of the pass before is a minute of a tile pointing at a
    listener that has moved.

    The order matters and is the point: the catalogs are stored FIRST, so the screens and the
    delivery plan can answer with what was last seen even when the state file cannot be written
    (a read-only checkout, a machine that is not answering), and the projection is what the compiler
    reads. A peer that fails is reported per office — never as a silent absence, because "no apps"
    and "the peer did not answer" are different states and the console says which.
    """
    import linkproxy
    home = cv.home_office()
    offices = [o for o in cv.declarations() if o.get("id") != home.get("id")]
    plan = own_plan(home, base)
    hidden = load_exclude(base)
    pulled, errors, agents, secrets = {}, {}, {}, {}
    for peer in peers(home, offices):
        oid = peer["office"]
        # ONE LISTENER PER PAIR, so the URL is per PEER: `catalog_url` with the pair's own control port
        # (`plan_peers` read it off the plan). Two consuming pairs on one port is the collision that
        # used to refuse the whole delivery plan.
        rec = next((o for o in offices if o.get("id") == oid), None)
        slot = int(((rec or {}).get("tunnel") or {}).get("slot")
                   or (plan.get(oid) or {}).get("slot") or 0)
        control = int((plan.get(oid) or {}).get("control") or 0) \
            or (linkproxy.control_port(slot) if slot else 0)
        url = catalog_url(home, port=control) if control else ""
        if not url:
            errors[oid] = "אין slot מוצהר לזוג הזה — אין כתובת מנהרה לפנות אליה"
            continue
        got = fetch(cv, url, oid)
        if got.get("catalog"):
            pulled[peer["office"]] = got["catalog"]
            catalog.store(base, got["catalog"])
            agents[oid] = pull_agents(cv, home, oid, got["catalog"], url,
                                      address=str((plan.get(oid) or {}).get("address") or ""))
            secrets[oid] = pull_secrets(cv, home, oid, url)
        else:
            errors[peer["office"]] = got.get("error") or "לא התקבל קטלוג"
    proxy = None
    if replan is not None:
        try:
            proxy = replan()
        except Exception as e:                               # noqa: BLE001 — a refused plan is a state
            proxy = {"refused": f"{type(e).__name__}: {e}"}
        plan = own_plan(home, base)
    # The peer's end of the pair comes from THIS office's own record (see peer_side): the pair's
    # sides are decided by whoever renders it, and a constant here pointed vps1 at itself.
    # The peer's address, per peer: the plan's own answer for that pair, then this office's record of
    # it. One /24 per pair means one address per peer — a single derived address pointed every remote
    # tile at the same office.
    peer_addresses = {oid: p.get("address") or "" for oid, p in plan.items()}
    for p in peers(home, offices):
        peer_addresses.setdefault(p["office"], p.get("address") or "")
    # A peer that did not answer is projected from the LAST catalog it gave (`projected`); the status
    # below is what says it is not answering. Only this office's peers count: a file left on disk by
    # an office that is no longer one is not a reason for a tile.
    mine = peers(home, offices)
    stored = {o: d for o, d in catalog.load_all(base).items() if o in {p["office"] for p in mine}}
    block = state_block(projected(pulled, stored, errors), home, hidden,
                        own_address=own_address_cached(cv), peer_addresses=peer_addresses,
                        direct={p["office"] for p in mine}, names=herd_names(home, offices))
    # The peer's tunnel address comes from the PLAN when the plan states it: `state_block` derives it
    # from THIS office's pair slot, and on the consuming side of a one-way link that slot is the
    # peer's (vps1 holds `slot: 1` as its own name while the pair is `10.79.2.0/24`), so the derived
    # address was `10.79.1.x` — a wrong value nothing routes by (the alias is what routes) and every
    # screen would print.
    for entry in block:
        pair = entry.get("via") or entry.get("office")       # a handed-on office rides its peer's pair
        if peer_addresses.get(pair):
            entry["address"] = peer_addresses[pair]
    # ...and OUR door for each pair, for the same reason (see apply_plan): the plan is the one place
    # that knows which port this office's proxy listens on for that peer.
    apply_plan(block, plan)
    status = {p["office"]: {"ok": p["office"] in pulled,
                            "at": int(time.time()),
                            "error": errors.get(p["office"], "")} for p in mine}
    save_status(base, status)
    have = read_state(cv)
    written = {"written": False}
    applied = {"ran": False, "reason": "nothing changed"}
    if not block and not errors:
        written = write_state(cv, [])
    elif block:
        written = write_state(cv, block)
    if written.get("written") or pending_apply(base):
        # …or an app an earlier pass found while the window held the apply back: the block is unchanged
        # by now, so nothing else would ever apply it (DGO-1314)
        applied = apply_new_remote_apps(cv, home, have, block, base)
    return {"at": int(time.time()), "home": home.get("id"),
            "url": catalog_url(home, port=int((plan.get(mine[0]["office"]) or {}).get("control") or 0))
                   if mine else "",
            "applied": applied,
            "peers": [p["office"] for p in mine],
            "pulled": sorted(pulled), "stored": sorted(stored), "errors": errors,
            "agents": {o: a for o, a in agents.items() if a},
            "secrets": {o: s for o, s in secrets.items() if s},
            "hidden": hidden,
            "block": [{"office": e["office"], "apps": [a["alias"] for a in e["apps"]]} for e in block],
            # The block this pass WANTS declared, whole — beside what it managed to write. When the
            # control plane did not take it (`state.error`), the machine itself still can:
            # `dgo link project` (hooks/project) hands this to the compiler's own writer.
            "desired": block,
            "proxy": proxy,
            "state": written}


# ── this office's own "hide it here" ─────────────────────────────────────────────────────────────
# The app manager's show/hide switch writes HERE, in this office's own volume, and not on the peer:
# hiding an app from one office's rail must not take it away from every other office linked to the
# same peer, and the peer's own `serve.exclude` is a different act (it never publishes the app).
# The catalog on disk is untouched, so the screens can still list the app as `hidden` — a switch whose
# effect nobody can see is a switch nobody trusts.
EXCLUDE_FILE = "exclude.json"
STATUS_FILE = "remote-status.json"


def _state_path(base: str | Path, name: str) -> Path:
    return Path(base) / name


def load_exclude(base: str | Path = DEFAULT_DIR) -> dict:
    """`{office: [alias…]}` — what this office does not show. An unreadable file hides nothing."""
    try:
        doc = json.loads(_state_path(base, EXCLUDE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(doc, dict):
        return {}
    return {str(o): sorted({str(a) for a in (v or [])}) for o, v in doc.items() if v}


def set_exclude(base: str | Path, office: str, alias: str, hidden: bool) -> dict:
    """Turn one app of one office on/off on THIS console. Returns the whole map, written."""
    office, alias = str(office).strip().lower(), str(alias).strip().lower()
    if not catalog.OFFICE_RE.match(office):
        raise catalog.CatalogError(f"office {office!r} אינו מזהה לשכה תקין")
    if not catalog.ALIAS_RE.match(alias):
        raise catalog.CatalogError(f"alias {alias!r} אינו כינוי תקין")
    doc = load_exclude(base)
    current = set(doc.get(office) or [])
    current.add(alias) if hidden else current.discard(alias)
    if current:
        doc[office] = sorted(current)
    else:
        doc.pop(office, None)
    path = _state_path(base, EXCLUDE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def load_status(base: str | Path = DEFAULT_DIR) -> dict:
    """`{office: {ok, at, error}}` from the last pass — what the console reads for "up/down".

    A file and not this process's memory: a restarted container must be able to say "vps1 answered
    four minutes ago" instead of "unknown", and an office that never answered must not look like one
    that answered with nothing.
    """
    try:
        doc = json.loads(_state_path(base, STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def save_status(base: str | Path, status: dict) -> None:
    path = _state_path(base, STATUS_FILE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def selftest() -> list[str]:
    """Pure checks of the projection's own decisions: addresses, exclusions, and what a failure
    means. No tunnel, no machine, no peer."""
    problems: list[str] = []
    home = {"id": "vps1", "tunnel": {"slot": 4}, "serve": {}}
    mac = {"office": "macbook", "label": {"he": "המקבוק", "en": "MacBook"}, "commit": "abc",
           "generated_at": 111,
           "apps": [{"alias": "bina", "app": "bina-ds", "title": {"he": "עזריה", "en": "Azaria"},
                     "port": 3080, "api": {"port": 3081, "auth": "bearer:vault:bina-ds"},
                     "module": {"kind": "embedded", "path": "/a/bina/"}, "host": "bina.localhost",
                     "identity": {"to": "owner@local"}, "order": 1, "icon": "bot", "group": "ראשי",
                     "desc": "הסוכן", "health": "/healthz"}]}
    block = state_block({"macbook": mac}, home)
    if len(block) != 1:
        problems.append(f"one peer with one app is one entry, got {block}")
    entry = block[0]
    if entry["address"] != "10.79.4.2":
        problems.append(f"the peer's address is DERIVED from the pair's slot, got {entry['address']}")
    if entry["label"]["en"] != "MacBook" or entry["link"] != "macbook":
        problems.append(f"the entry carries the peer's label and link: {entry}")
    app = entry["apps"][0]
    if app["agent_api_port"] != 3081 or app["host"] != "bina.localhost":
        problems.append(f"both doors and the authority must be projected, got {app}")
    if app.get("identity") != {"to": "owner@local"}:
        problems.append(f"the identity mapping crosses the link with the app, got {app}")
    if state_block({}, home) or state_block({"macbook": mac}, {"id": "vps1"}):
        problems.append("no peer, or no slot, must project NOTHING rather than guess an address")
    # Hiding is THIS office's act, and it is not the peer's: the app disappears from the block (no
    # tile, no router, no alias) while the catalog on disk still lists it, so the switch's effect is
    # visible both ways — the screens can say `hidden`, and the peer keeps running it.
    if state_block({"macbook": mac}, home, {"macbook": ["bina"]}):
        problems.append("a hidden app must not be projected")
    if len(state_block({"macbook": mac}, home, {"vps9": ["bina"]})) != 1:
        problems.append("hiding an app on ANOTHER office must not hide this one")
    # A PEER THAT DID NOT ANSWER keeps what it gave last; one that answered is taken at its word; a
    # catalog on disk with no failure of this pass behind it adds nothing.
    old = dict(mac, generated_at=1)
    if projected({}, {"macbook": old}, {"macbook": "timeout"}) != {"macbook": old}:
        problems.append("a peer that did not answer must keep the catalog it gave last")
    if projected({"vps9": mac}, {"macbook": old, "vps9": old}, {"macbook": "timeout"}) != {"macbook": old, "vps9": mac}:
        problems.append("with two peers, the one that answered is new and the one that did not keeps its last")
    if projected({"macbook": mac}, {"macbook": old, "vps9": old}, {}) != {"macbook": mac}:
        problems.append("an answer replaces the stored catalog, and a stored one with no failure adds nothing")
    if projected({}, {}, {"macbook": "timeout"}):
        problems.append("a peer that never gave a catalog shows nothing")
    # AN OFFICE THAT HAS ONLY JUST GONE SILENT is counted by itself, is being retried for
    # QUICK_RETRIES passes and no longer, and starts over when it answers — whoever else is silent.
    n: dict = {}
    for _ in range(QUICK_RETRIES):
        n = silent_passes(n, {"macbook": "timeout"})
    if n != {"macbook": QUICK_RETRIES} or not retried(n, "macbook") or retried(n, "vps9"):
        problems.append("an office silent for QUICK_RETRIES passes is still being retried, and only it")
    if retried(silent_passes(n, {"macbook": "timeout"}), "macbook"):
        problems.append("one silent pass more and the silence is a verdict")
    if silent_passes(n, {"vps9": "refused"}) != {"vps9": 1} or silent_passes(n, {}):
        problems.append("an office that answered starts over, whoever else is silent")
    # A SECOND PAIR: this office's own plan names the peer's address and OUR door for that pair, and
    # both replace what a single-pair office could get away with guessing.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "link-proxy.json").write_text(json.dumps({"rules": [
            {"office": "macbook", "direction": "use", "app": "door", "kind": "door", "slot": 4,
             "port": 9004, "target": "10.79.4.2:9004"},
            {"office": "macbook", "direction": "use", "app": "dgo-extend", "kind": "control", "slot": 4,
             "port": 9404, "target": "10.79.4.2:8983"},
            {"office": "vps9", "direction": "serve", "app": "door", "kind": "door", "slot": 2,
             "port": 9002, "target": "10.79.2.1:9002"}]}), encoding="utf-8")
        plan = {p["office"]: p for p in plan_peers({"id": "hp-laptop"}, tmp)}
    mine = plan.get("macbook") or {}
    if mine.get("door") != 9004 or mine.get("control") != 9404 or mine.get("address") != "10.79.4.2" \
            or "vps9" in plan:
        problems.append(f"the plan answers, per consumed peer, its address, our catalog port and OUR door: {plan}")
    second = state_block({"macbook": dict(mac, link={"port": 9002})}, {"id": "hp-laptop", "tunnel": {"slot": 1}})
    if second[0]["address"] != "10.79.1.2" or second[0].get("link_port") != 9002:
        problems.append(f"without a plan the entry holds the single-pair guesses: {second[0]}")
    apply_plan(second, plan)
    if second[0]["address"] != "10.79.4.2" or second[0]["link_port"] != 9004:
        problems.append(f"the plan's own address and door replace the guesses: {second[0]['address']} {second[0].get('link_port')}")
    untouched = apply_plan(state_block({"macbook": dict(mac, link={"port": 9002})}, home), {})
    if untouched[0].get("link_port") != 9002:
        problems.append("a peer the plan does not name keeps the door its catalog published")
    # OUR listener for a peer's agent API is the plan's fact too: it is the peer's own port until a
    # second peer publishes the same number, and then the plan moves it — the block must say where,
    # because `<alias>.<office>:<published port>` is by then answered by the OTHER office's agent.
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "link-proxy.json").write_text(json.dumps({"rules": [
            {"office": "macbook", "direction": "use", "app": "bina-ds", "kind": "agent", "slot": 4,
             "port": 10064, "published": 3081, "target": "10.79.4.2:3081"},
            {"office": "vps1", "direction": "use", "app": "bina-ds", "kind": "agent", "slot": 2,
             "port": 3081, "published": 3081, "target": "10.79.2.2:3081"}]}), encoding="utf-8")
        moved = {p["office"]: p for p in plan_peers({"id": "hp-laptop"}, tmp)}
    both = apply_plan(state_block({"macbook": mac, "vps1": dict(mac, office="vps1")}, home), moved)
    dial = {e["office"]: e["apps"][0]["agent_api_port"] for e in both}
    if dial != {"macbook": 10064, "vps1": 3081}:
        problems.append(f"the block names OUR listener for each office's agent API, got {dial}")
    if apply_plan(state_block({"macbook": mac}, home), plan)[0]["apps"][0]["agent_api_port"] != 3081:
        problems.append("a plan that names no agent listener leaves the published port alone")
    # THE CONTROL PLANE IS HOW THIS OFFICE REACHES ITS OWN STATE — never a door to its machine. A
    # stand-in for it records what it was asked, so the three calls are checked for what they send.
    class Plane:
        def __init__(self, answers):
            self.answers, self.asked = dict(answers), []

        def _http(self, method, url, body=None, timeout=30):
            self.asked.append((method, url.replace(CONTROL_URL, ""), body))
            return self.answers.get((method, url.replace(CONTROL_URL, "")), {})

        def exec_on(self, *_a, **_k):
            raise AssertionError("the projection asked for a shell on the machine")

    one = state_block({"macbook": mac}, home)
    plane = Plane({("GET", "/api/remote"): {"remote": one},
                   ("PUT", "/api/remote"): {"ok": True, "written": True, "apps": 1, "offices": 1}})
    if read_state(plane) != one or write_state(plane, one) != {"written": True, "apps": 1}:
        problems.append(f"the block is read from and written through the control plane: {plane.asked}")
    if plane.asked[-1] != ("PUT", "/api/remote", {"remote": one}):
        problems.append(f"the WHOLE block is what is sent, got {plane.asked[-1]}")
    refused = Plane({("PUT", "/api/remote"): {"_status": 422, "error": "the compiler refuses this block",
                                              "refused": ["remote[0].office is not an office id"]}})
    got = write_state(refused, one)
    if got.get("written") or not got.get("refused"):
        problems.append(f"a refused block is reported with its reasons, never as written: {got}")
    # A peer the link cannot reach: its door answers an empty 502, which `_http` hands back as
    # {"_status": 502}. That is the peer not answering — never a malformed catalog (DGO-541).
    door_url = "http://dgo-net:9003/api/link/catalog"
    for status, word in ((502, "לא ענתה"), (404, "לא החזיר קטלוג")):
        got = fetch(Plane({("GET", door_url): {"_status": status}}), door_url, "vps1")
        if "catalog" in got or word not in str(got.get("error")) or "catalog.office" in str(got.get("error")):
            problems.append(f"a door that answers {status} is said as the door's answer, got {got}")
    # ...and WHEN the office is brought in line: an app that is new, or one whose row changed (a
    # port that moved) — never because one went away, and never when nothing changed.
    moved_port = [dict(one[0], apps=[dict(one[0]["apps"][0], agent_api_port=10064)])]
    with tempfile.TemporaryDirectory() as tmp:
        for label, before, after, runs in (("a new app", [], one, True), ("a port that moved", one, moved_port, True),
                                           ("an app that went away", one, [], False), ("nothing", one, one, False)):
            (Path(tmp) / APPLY_STAMP).unlink(missing_ok=True)
            plane = Plane({("POST", f"/api/apps/{SELF_APP}/apply"): {"ok": True}})
            ran = apply_new_remote_apps(plane, home, before, after, tmp).get("ran")
            if bool(ran) != runs or (runs and plane.asked != [("POST", f"/api/apps/{SELF_APP}/apply", {})]):
                problems.append(f"{label}: apply ran={ran}, asked {plane.asked}")
    # The compiler's own reader is the second half of this contract: what we write must validate.
    # Checked where the compiler IS — the checkout. The app's image carries only this directory, and
    # there this check used to end the whole selftest with `IndexError: 2` instead of a result.
    manager = _compiler_dir()
    if manager:
        import sys
        sys.path.insert(0, manager)
        import serve
        cat = {"console": {"routing": [{"host": "console"}]}}
        entries, errs = serve.plan({"remote": block}, cat)
        if errs or len(entries) != 1 or not serve.render(entries, cat):
            problems.append(f"what the projection writes must compile: {errs}")

    # `serve.shared` (2026-10-19): claude-cloud consumes vps1, and vps1 hands on hp-laptop's Plane.
    cc = {"id": "claude-cloud", "tunnel": {"slot": 1}, "serve": {}}
    plane = {"alias": "plane", "app": "project-pln", "title": {"he": "Plane"}, "port": 9003,
             "host": "plane.hp-laptop", "service": "plane.hp-laptop", "origin_host": "plane.localhost"}
    vps1 = {"office": "vps1", "label": {"he": "שרת"}, "link": {"port": 9004}, "generated_at": 5,
            "apps": [{"alias": "drive", "app": "drive", "port": 8975}],
            "shared": [{"office": "hp-laptop", "label": {"he": "HP"}, "apps": [plane]},
                       {"office": "claude-cloud", "apps": [{"alias": "x", "port": 1, "host": "x.claude-cloud"}]}]}
    # OUR door for the vps1 pair is the plan's (9104), not the number vps1 publishes (9004) — the case
    # of an office with several pairs, where only the plan knows.
    got = apply_plan(state_block({"vps1": vps1}, cc, peer_addresses={"vps1": "10.79.4.1"}),
                     {"vps1": {"address": "10.79.4.1", "door": 9104}})
    by = {e["office"]: e for e in got}
    hp = by.get("hp-laptop") or {}
    if sorted(by) != ["hp-laptop", "vps1"]:
        problems.append(f"an office a peer hands on is an entry of its own — and this office never one, got {sorted(by)}")
    if (hp.get("via"), hp.get("link"), hp.get("address"), hp.get("link_port")) != ("vps1", "vps1", "10.79.4.1", 9104):
        problems.append(f"an office reached through a peer rides that peer's pair: its address and door, got {hp}")
    if [(a["alias"], a.get("host")) for a in hp.get("apps") or []] != [("plane", "plane.hp-laptop")]:
        problems.append(f"the handed-on app keeps the one name the peer's door answers it under, got {hp.get('apps')}")
    direct = state_block({"vps1": vps1, "hp-laptop": {"office": "hp-laptop", "apps": [{"alias": "plane", "port": 8080}]}},
                         cc, peer_addresses={"vps1": "10.79.4.1", "hp-laptop": "10.79.2.1"})
    if [e.get("via") for e in direct if e["office"] == "hp-laptop"] != [None]:
        problems.append("an office this one is linked to directly is reached directly, and is one entry")
    # …and before its catalog has arrived: a direct peer that has not answered yet is not projected
    # through another one, under the direct link's verdict (second reader, 2026-10-19).
    if "hp-laptop" in {e["office"] for e in state_block({"vps1": vps1}, cc, direct={"vps1", "hp-laptop"})}:
        problems.append("a direct peer whose catalog has not arrived is never reached through another office")
    withapi = dict(vps1, shared=[{"office": "hp-laptop", "apps": [dict(plane, api={"port": 3081},
                                                                        identity={"to": "owner"})]}])
    leaked = [a for e in state_block({"vps1": withapi}, cc) if e.get("via") for a in e["apps"]]
    if not leaked or any("agent_api_port" in a or "identity" in a for a in leaked):
        problems.append(f"a handed-on app gets no agent port and no identity on this side, got {leaked}")
    if state_block({"vps1": vps1}, cc, {"hp-laptop": ["plane"]}) and \
            "hp-laptop" in {e["office"] for e in state_block({"vps1": vps1}, cc, {"hp-laptop": ["plane"]})}:
        problems.append("what this office hides of an office it reaches through a peer is not projected")
    if manager:
        entries, errs = serve.plan({"remote": got}, cat)
        if errs or sorted(e["office"] for e in entries) != ["hp-laptop", "vps1"]:
            problems.append(f"a block with an office reached through a peer must compile: {errs}")
    return problems


def _compiler_dir() -> str:
    """`platform/manager` of the checkout this file is in, or "" inside the app's image."""
    up = Path(__file__).resolve().parents
    manager = up[2] / "platform/manager" if len(up) > 2 else None
    return str(manager) if manager is not None and (manager / "serve.py").is_file() else ""


if __name__ == "__main__":
    bad = selftest()
    for b in bad:
        print("FAIL", b)
    print("projection.py selftest:", "PASS" if not bad else f"{len(bad)} problem(s)",
          "" if _compiler_dir() else "(without the compiler's half: it is not in this image)")
    raise SystemExit(1 if bad else 0)
