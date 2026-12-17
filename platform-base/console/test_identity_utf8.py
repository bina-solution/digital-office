"""DGO-2833: the shell's «מחובר/ת בתור» showed gibberish for a Hebrew name on Examplex. forward-auth writes the sign-in
headers as UTF-8, and WSGI hands a header over decoded as latin-1. Runs the real app.py under Flask's test client.

    python3 -m pytest platform-base/console/test_identity_utf8.py -q      (or: python3 <this file>)
"""
import pathlib
import types

MODULE_PATH = pathlib.Path(__file__).with_name("app.py")
app = types.ModuleType("console_app_identity_under_test")
app.__file__ = str(MODULE_PATH)
exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), app.__dict__)


def wire(text: str) -> str:
    """What a WSGI server hands over for a header whose bytes are this text in UTF-8."""
    return text.encode("utf-8").decode("latin-1")


def me(headers: dict) -> dict:
    return app.app.test_client().get("/api/me", headers=headers).get_json()


def test_a_hebrew_name_reads_as_written():
    got = me({"X-authentik-username": "person08", "X-authentik-name": wire("איציק כהן")})
    assert got["name"] == "איציק כהן", got


def test_a_latin_name_is_unchanged():
    got = me({"X-authentik-username": "owner", "X-authentik-name": "Owner B"})
    assert got["name"] == "Owner B", got


def test_a_header_that_is_not_utf8_stays_as_it_came():
    got = me({"X-authentik-username": "x", "X-authentik-name": "caf\xe9"})   # latin-1 é, no valid UTF-8 behind it
    assert got["name"] == "caf\xe9", got


def test_members_reads_the_same_identity():
    r = app.app.test_client().get("/api/members", headers={"X-authentik-username": "person08",
                                                           "X-authentik-name": wire("איציק")})
    assert r.get_json()["me"]["name"] == "איציק", r.get_json().get("me")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS ", name)
    print("test_identity_utf8: all passed")
