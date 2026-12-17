"""test_custom_titles — a custom row has two titles, the English slot and the Hebrew one (DGO-3313).

    python3 platform-base/connections/test_custom_titles.py

EXW (an English office) read «כניסה ל-auth.localhost» fourteen times on its secrets screen (the phone crawl,
2026-12-16): browser42's harvested logins, and this app's own login card, wrote their Hebrew into `title`, the slot
an English office reads. What holds here:
  * a row stored that way reads as the Hebrew it is (`title_he`) with its English said for it — «Sign-in to <host>»,
    and «— kept before it was replaced» for a password kept aside — so the rows already stored are right too;
  * any other Hebrew in the English slot leaves it for the row's id, never for a Hebrew word;
  * a row with both titles, or an English one only, reads exactly as it was stored;
  * /api/add keeps the `title_he` it is given.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("CONN_DATA_DIR", tempfile.mkdtemp(prefix="titles-"))
import app  # noqa: E402

HEBREW = set(chr(c) for c in range(0x0590, 0x0600))


def test_a_login_stored_with_its_hebrew_in_the_english_slot_reads_as_two_titles():
    rows = app.custom_catalog({"__custom__": {
        "browser-login-auth-localhost": {"title": "כניסה ל-auth.localhost", "kind": "password"},
        "browser-login-x-com-kept-20261216": {"title": "כניסה ל-x.com — נשמרה מהכרום לפני החלפה", "kind": "password"},
    }})
    login, kept = rows["browser-login-auth-localhost"], rows["browser-login-x-com-kept-20261216"]
    assert (login["title"], login["title_he"]) == ("Sign-in to auth.localhost", "כניסה ל-auth.localhost"), login
    assert kept["title"] == "Sign-in to x.com — kept before it was replaced", kept
    assert kept["title_he"] == "כניסה ל-x.com — נשמרה מהכרום לפני החלפה", kept


def test_other_hebrew_in_the_english_slot_gives_way_to_the_id():
    row = app.custom_catalog({"__custom__": {"priority-login": {"title": "פריוריטי"}}})["priority-login"]
    assert (row["title"], row["title_he"]) == ("priority-login", "פריוריטי"), row
    assert not HEBREW & set(row["title"])


def test_a_row_with_both_titles_or_english_only_is_read_as_stored():
    rows = app.custom_catalog({"__custom__": {
        "both": {"title": "Sign-in to a.com", "title_he": "כניסה ל-a.com"},
        "plain": {"title": "Stripe key"},
        "bare": {},
    }})
    assert (rows["both"]["title"], rows["both"]["title_he"]) == ("Sign-in to a.com", "כניסה ל-a.com")
    assert rows["plain"]["title"] == "Stripe key" and "title_he" not in rows["plain"]
    assert rows["bare"]["title"] == "bare" and "title_he" not in rows["bare"]


def test_a_slot_keeps_the_label_it_was_asked_by():
    """A slot's title is the agent's label, and asking again with the same label finds it by that title (the second
    reader: a derived title made a repeat ask a new empty slot, or a 409)."""
    rows = app.custom_catalog({"__custom__": {
        "secret-internic": {"title": "קוד של אינטרניק", "kind": "text-secret", "protocol": "secret", "slot": {}},
        "browser-login-x-com": {"title": "כניסה ל-x.com", "kind": "login", "protocol": "web_login"},
    }})
    assert rows["secret-internic"]["title"] == "קוד של אינטרניק" and "title_he" not in rows["secret-internic"]
    assert rows["browser-login-x-com"]["title"] == "כניסה ל-x.com"


def test_a_title_that_is_not_text_does_not_break_the_list():
    rows = app.custom_catalog({"__custom__": {"odd": {"title": ["כניסה"]}, "fine": {"title": "Fine"}}})
    assert rows["fine"]["title"] == "Fine" and rows["odd"]["title"] == "odd"


def test_add_keeps_the_hebrew_title_it_is_given():
    store = {}
    app._add_custom(store, "x", "v", {"title": "Sign-in to x.com", "title_he": "כניסה ל-x.com"})
    assert store["__custom__"]["x"]["title_he"] == "כניסה ל-x.com"
    app._add_custom(store, "y", "v", {"title": "Plain"})
    assert store["__custom__"]["y"]["title_he"] is None
    assert app.custom_catalog(store)["x"]["title_he"] == "כניסה ל-x.com" and "title_he" not in app.custom_catalog(store)["y"]


if __name__ == "__main__":
    ran = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); ran += 1
            print("ok ", name)
    print(f"test_custom_titles: {ran} passed")
