"""test_home_api — the phone's home as a person arranged it, kept at the DGO (msg 9475).

    python -m pytest platform-base/console/test_home_api.py -q      (in the console's image: it needs Flask)

What is held here: an arrangement is the person's own and comes back as it was kept; nobody signed in keeps nothing;
`null` is the default again; and what is not an arrangement, or is too large to be one, is refused and changes nothing.
What the arrangement MEANS is static/home-layout.js's (test_home_layout.mjs).
"""
import os
import pathlib
import tempfile
import types

MODULE_PATH = pathlib.Path(__file__).with_name("app.py")
app = types.ModuleType("console_app_home_under_test")
app.__file__ = str(MODULE_PATH)
exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), app.__dict__)
MINE = {"v": 1, "home": ["bina", {"f": "org", "n": "שלי", "a": ["drive", "plane"]}, "meet"], "gone": ["hear"]}


def _client(user=None):
    app.HOME_DIR = app.HOME_DIR if app.HOME_DIR != "/app/home" else tempfile.mkdtemp()
    c = app.app.test_client()
    if user:
        c.environ_base.update({"HTTP_X_AUTHENTIK_USERNAME": user})
    return c


def test_each_person_has_their_own():
    dana, noa = _client("dana"), _client("noa")
    assert dana.get("/api/home").get_json() == {"layout": None, "signed_in": True}
    assert dana.put("/api/home", json={"layout": MINE}).get_json() == {"ok": True}
    assert dana.get("/api/home").get_json()["layout"] == MINE
    assert noa.get("/api/home").get_json()["layout"] is None
    assert not [f for f in os.listdir(app.HOME_DIR) if "dana" in f or f.endswith(".tmp")]     # no name on the disk, nothing half-written


def test_null_is_the_default_again():
    c = _client("dana2")
    c.put("/api/home", json={"layout": MINE})
    for _ in range(2):
        assert c.put("/api/home", json={"layout": None}).status_code == 200
        assert c.get("/api/home").get_json()["layout"] is None


def test_nobody_signed_in_keeps_nothing():
    c = _client()
    assert c.get("/api/home").get_json() == {"layout": None, "signed_in": False}
    assert c.put("/api/home", json={"layout": MINE}).status_code == 401


def test_what_is_not_an_arrangement_is_refused_and_changes_nothing():
    c = _client("dana3")
    c.put("/api/home", json={"layout": MINE})
    for bad in ({}, [], {"v": 2, "home": []}, {"v": 1, "home": "x"}, {"v": 1, "home": [1]}, {"v": 1, "home": [{"f": "x"}]}, {"v": 1, "home": [[]]},
                {"v": 1, "home": [{"f": "x", "a": [3]}]}, {"v": 1, "home": [], "gone": {}}, {"v": 1, "home": ["x" * 121]}, {"v": 1, "home": ["x"] * 501}):
        assert c.put("/api/home", json={"layout": bad}).status_code == 400, bad
    assert c.put("/api/home", json=[1]).status_code == 400
    assert c.put("/api/home", data="layout=1").status_code == 400
    assert c.get("/api/home").get_json()["layout"] == MINE


def test_a_field_nobody_knows_is_not_kept():
    c = _client("dana4")
    c.put("/api/home", json={"layout": {"v": 1, "home": [{"f": "org", "a": ["x"], "html": "<b>"}], "gone": [], "more": 1}})
    assert c.get("/api/home").get_json()["layout"] == {"v": 1, "home": [{"f": "org", "a": ["x"]}], "gone": []}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok   ", name)
