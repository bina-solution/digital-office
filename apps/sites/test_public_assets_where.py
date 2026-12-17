"""Offline tests for public.assets_url(): the public pages read «זהות» wherever it runs.

    cd apps/sites && python3 test_public_assets_where.py        # or: python3 -m pytest test_public_assets_where.py

Measured on vps1, 2026-12-13 (DGO-3314; issues/vps1-sites-cannot-reach-digital-assets-…yaml, 2026-11-02): «זהות»
is one per herd and runs on the HP, and vps1's sites asked `http://digital-assets:8985`, which vps1 does not run —
`GET /api/public` said `"assets": false`, and no slot reached digital-office.co.il or bina-solutions.co.il. The
HP's «זהות» answered through the link's door (`http://digital-assets.hp-laptop:9003/api/bundle`, 83 slots in
2.8 s), named in the compiled registry as `remote.hp-laptop.digital-assets.json`. Each test pins one rule:

  * DIGITAL_ASSETS_URL, when set, is the address;
  * this office's own app comes first;
  * else the door of the ONE office of the herd that gives it — never a client office's;
  * two offices of the herd giving it are not guessed between (the local name, and a warning);
  * nothing in the registry: the local name, as before.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import public


_SAVED = (public.REGISTRY_DIR, public.ASSETS_URL, dict(public._assets_where))


def _restore():
    """Each test puts the module back as it found it — a test that ran after these in one process read our registry."""
    public.REGISTRY_DIR, public.ASSETS_URL = _SAVED[0], _SAVED[1]
    public._assets_where.clear()
    public._assets_where.update(_SAVED[2])


def _registry(files: dict) -> str:
    d = tempfile.mkdtemp(prefix="sites-registry-")
    for name, doc in files.items():
        Path(d, name).write_text(json.dumps(doc), encoding="utf-8")
    return d


def _remote(office: str, port: int = 9003, door: bool = True) -> dict:
    e = {"id": f"digital-assets.{office}", "app": "digital-assets", "port": 8985, "link_port": port,
         "module": {"kind": "external", "host": f"digital-assets.{office}", "path": "/a/digital-assets/"},
         "remote": {"office": office}}
    if door:
        e["door"] = {"base": f"http://digital-assets.{office}:{port}", "host": "digital-assets.localhost"}
    return e


#: the herd as the compiler writes it (`herd.offices.json`): the HP under its name and its aliases
HERD = {"herd.offices.json": {"offices": {"white-laptop": {"aliases": ["hp-laptop", "hp"]}, "macbook": {"aliases": []},
                                          "dell": {"aliases": ["portable-ubuntu"]}, "vps1": {"aliases": []}}}}


def _ask(files: dict, env: str = "") -> str:
    try:
        public.REGISTRY_DIR = _registry({**HERD, **files})
        public.ASSETS_URL = env
        public._assets_where.update(at=0.0, url="")
        return public.assets_url()
    finally:
        _restore()


OURS = {"office.apps.json": {"apps": [{"app": "sites", "port": 8979}, {"app": "digital-assets",
                                                                        "service": "digital-assets", "port": 8985}]}}
NOT_OURS = {"office.apps.json": {"apps": [{"app": "sites", "port": 8979}]}}


def test_the_environment_wins():
    assert _ask({**OURS, "remote.hp-laptop.digital-assets.json": _remote("hp-laptop")},
                "http://elsewhere:1") == "http://elsewhere:1"


def test_this_offices_own_comes_first():
    assert _ask({**OURS, "remote.hp-laptop.digital-assets.json": _remote("hp-laptop")}) == "http://digital-assets:8985"


def test_a_linked_offices_door():
    files = {**NOT_OURS, "remote.hp-laptop.digital-assets.json": _remote("hp-laptop", door=False),
             "remote.hp-laptop.drive.json": {**_remote("hp-laptop", 9010), "app": "drive"}}
    assert _ask(files) == "http://digital-assets.hp-laptop:9003"
    # the entry's own door, as the compiler wrote it, when it names one
    door = {**_remote("hp-laptop"), "door": {"base": "http://digital-assets.hp-laptop:9103/"}}
    assert _ask({**NOT_OURS, "remote.hp-laptop.digital-assets.json": door}) == "http://digital-assets.hp-laptop:9103"


def test_a_client_offices_door_is_never_chosen():
    """«זהות» is the business: a client office's identity never writes this office's pages — the HP's registry
    alone holds the doors of examplef, examplen, exampleu and examplex (2026-12-13)."""
    files = {**NOT_OURS, "remote.examplef.digital-assets.json": _remote("examplef", 9020),
             "remote.hp-laptop.digital-assets.json": _remote("hp-laptop")}
    assert _ask(files) == "http://digital-assets.hp-laptop:9003"
    assert _ask({**NOT_OURS, "remote.examplef.digital-assets.json": _remote("examplef", 9020)}) == public.ASSETS_DEFAULT


def test_two_offices_of_the_herd_are_not_guessed_between():
    files = {**NOT_OURS, "remote.hp-laptop.digital-assets.json": _remote("hp-laptop"),
             "remote.portable-ubuntu.digital-assets.json": _remote("portable-ubuntu", 9004)}
    assert _ask(files) == public.ASSETS_DEFAULT


def test_nothing_in_the_registry():
    assert _ask({}) == public.ASSETS_DEFAULT


def test_the_answer_is_kept_for_a_minute():
    try:
        public.REGISTRY_DIR = _registry({**HERD, **NOT_OURS, "remote.hp-laptop.digital-assets.json": _remote("hp-laptop")})
        public.ASSETS_URL = ""
        public._assets_where.update(at=0.0, url="")
        url = public.assets_url()
        public.REGISTRY_DIR = _registry({})                 # the link went away a second later
        assert public.assets_url() == url == "http://digital-assets.hp-laptop:9003"
        public._assets_where["at"] -= 61
        assert public.assets_url() == public.ASSETS_DEFAULT
    finally:
        _restore()


def test_a_page_takes_its_structured_data_from_the_bundle():
    """The serving path end to end: apply_assets hands site_kit the page's address, and the structured data gets
    the slot and a full URL. The first draft called site_kit.apply(base_url=…) on a copy that had no such
    parameter, and every page went out with no slot at all (`reason: TypeError`) — the second reader's finding."""
    import time
    page = ('<html lang="he"><script type="application/ld+json" data-da-json="WebSite.name=n; Organization.logo=l">'
            '{"@graph":[{"@type":"WebSite","name":"x"},{"@type":"Organization","logo":"old.png"}]}</script></html>')
    b = {"slots": {"n": {"kind": "text", "text": "הלשכה הדיגיטלית"},
                   "l": {"kind": "image", "url": "http://digital-assets:8985/files/ab12.png", "sha": "ab12"}}}
    saved = dict(public._bundle_cache)
    try:
        public._bundle_cache.update({"at": time.time(), "bundle": b, "busy": False, "tried": time.time()})
        out, rep = public.apply_assets(page, "apps/", "https://www.ex.co.il/apps/")
    finally:
        public._bundle_cache.clear()
        public._bundle_cache.update(saved)
    assert rep.get("assets") == 2, rep
    assert '"name":"הלשכה הדיגיטלית"' in out and '"logo":"https://www.ex.co.il/.assets/ab12.png"' in out, out


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    print("FAILED" if failed else "all passed")
    raise SystemExit(1 if failed else 0)
