"""Imported FIRST by every relay test (test_desk.py imports it for the files that share it; test_guard_is_first checks
it): no test ever reaches a real door, a real vault, a real bot or the office's real settings (DGO-3338).

Measured 2026-12-14 02:31–02:53Z on the Dell: the relay's tests, run inside the relay's own container — where the vault
gives a real token and `bina-ds` resolves — opened eight REAL Claude Desktop sessions on production, in bypass mode,
with fixture words («TG: ED 12:20 UTC msg 2960 לא ברור למה מחכה …», «צריך להזמין תז חדש»). A plain message in a test
was routed to «opus», the one setting's default, through relay_group's real door; they passed while it happened. So
here the vault and every door are a closed local port (a call fails at once, before anything is sent), and the group's
settings are a folder of the run's own holding «off» — the answerer, what a test saw before the one setting. A test
that wants a model chooses it in a folder of its own (test_desk.own_settings).
"""
import json
import os
import tempfile

#: nothing listens on the discard port of the test's own machine: a connection is refused at once
CLOSED = "http://127.0.0.1:9"
for _name in ("CONNECTIONS_URL", "AGENT_URL", "DRIVE_URL"):
    os.environ[_name] = CLOSED
# …and no office's files: a test that names one gives its own (say_group.FILES, DGO-3660), never the checkout's index
os.environ["AZG_GIT_DIR"] = os.path.join(tempfile.gettempdir(), "no-git-dir-in-a-test")
os.environ.pop("ROUTE_AGENT_URL", None)      # unset, a route's door is AGENT_URL's: closed, or the test's own fake
# …and no herd owner: the relay's container declares the one the office that set it up wrote (GROUP_HERD_OWNER_IDS,
# commands.herd_owners, DGO-3869), who commands every group — a test that wants one sets its own
os.environ.pop("GROUP_HERD_OWNER_IDS", None)
# …and no real bot or group: the relay's container declares the office's bot token (AZARIA_GROUP_BOT_TOKEN), so a send a
# test did not fake would reach Telegram — a post, which no count of the door's sessions would ever show (the reader)
for _name in ("AZARIA_GROUP_BOT_TOKEN", "TELEGRAM_GROUP", "AZARIA_GROUP_CHAT_ID"):
    os.environ.pop(_name, None)
# one already in the temp folder (test_run.py's, chosen when IT is loaded) is kept: run.py reads it at its import
if not os.environ.get("AZARIA_GROUP_DATA", "").startswith(tempfile.gettempdir()):
    os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
_settings = os.path.join(os.environ["AZARIA_GROUP_DATA"], "settings.json")
if not os.path.exists(_settings):
    with open(_settings, "w", encoding="utf-8") as _fh:
        json.dump({"azaria": {"model": "off"}}, _fh)
# …and the DGO's language is Hebrew, not the one the office running the tests declares (relay/language.py reads
# /registry/locale.json; Examplef's says «en»): a test that wants another says so, `speak(self, "en")` (DGO-3486)
_locale = os.path.join(os.environ["AZARIA_GROUP_DATA"], "locale.json")
with open(_locale, "w", encoding="utf-8") as _fh:
    json.dump({"active": "he"}, _fh)
os.environ["OFFICE_LOCALE_FILE"] = _locale


def speak(test, code: str) -> None:
    """The DGO's language is `code` for this one test — a locale.json of its own, as the relay reads it — and Hebrew
    again after it."""
    import language
    import shutil
    d = tempfile.mkdtemp()
    path = os.path.join(d, "locale.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"active": code}, fh)
    old = os.environ.get("OFFICE_LOCALE_FILE")
    os.environ["OFFICE_LOCALE_FILE"] = path
    language._SEEN.update(mtime=None, doc=language.FALLBACK)

    def back():
        if old is None:
            os.environ.pop("OFFICE_LOCALE_FILE", None)
        else:
            os.environ["OFFICE_LOCALE_FILE"] = old
        language._SEEN.update(mtime=None, doc=language.FALLBACK)
        shutil.rmtree(d, ignore_errors=True)
    test.addCleanup(back)
