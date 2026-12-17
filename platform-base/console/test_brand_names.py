"""Unit tests for /api/brand-names — the business's names the home line reads (DGO-3330, msg 4689).

BRAND_URL is compiled in from the app serving brand.v1 (reconcile.py); the console reads its `GET /api/brand` for every
member and answers the two names. `{}` when nothing serves it here, null when it was asked and did not answer (the
shell then keeps the names it last read), only text ever, remembered a minute.

Run: python -m pytest platform-base/console/test_brand_names.py -q
"""
import pathlib
import types

import requests

MODULE_PATH = pathlib.Path(__file__).with_name("app.py")
app = types.ModuleType("console_brand_names_under_test")
app.__file__ = str(MODULE_PATH)
exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), app.__dict__)


class _Answer:
    def __init__(self, status, body):
        self.status_code, self.ok, self._body = status, status < 400, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def _ask(monkeypatch, url, answer):
    asked = []

    def get(u, timeout=None, **kw):
        asked.append(u)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(app, "BRAND_URL", url)
    monkeypatch.setattr(app, "_BRAND", {"at": 0.0, "names": None})
    monkeypatch.setattr(app.requests, "get", get)
    return app.app.test_client().get("/api/brand-names").get_json(), asked


def test_nothing_serves_brand_here_is_empty_and_asks_no_one(monkeypatch):
    body, asked = _ask(monkeypatch, "", _Answer(200, {}))
    assert body == {"brand": {}} and asked == []


def test_the_two_names_trimmed_and_nothing_else(monkeypatch):
    brand = {"name": " בינה סולושנס ", "name_en": "Bina Solutions", "legal_name": "x", "logo": {"url": "/f"}}
    body, asked = _ask(monkeypatch, "http://brand:8985", _Answer(200, {"brand": brand, "missing": []}))
    assert body == {"brand": {"name": "בינה סולושנס", "name_en": "Bina Solutions"}}
    assert asked == ["http://brand:8985/api/brand"]


def test_a_name_that_is_not_text_or_is_blank_is_left_out(monkeypatch):
    body, _ = _ask(monkeypatch, "http://brand:8985", _Answer(200, {"brand": {"name": {"file": "a.png"}, "name_en": "  "}}))
    assert body == {"brand": {}}


def test_asked_and_silent_is_null(monkeypatch):
    assert _ask(monkeypatch, "http://brand:8985", requests.ConnectionError("down"))[0] == {"brand": None}
    assert _ask(monkeypatch, "http://brand:8985", _Answer(502, {"brand": {"name": "x"}}))[0] == {"brand": None}
    assert _ask(monkeypatch, "http://brand:8985", _Answer(200, ValueError("html")))[0] == {"brand": None}


def test_the_answer_is_remembered_a_minute(monkeypatch):
    calls = []
    monkeypatch.setattr(app, "BRAND_URL", "http://brand:8985")
    monkeypatch.setattr(app, "_BRAND", {"at": 0.0, "names": None})
    monkeypatch.setattr(app.requests, "get", lambda u, timeout=None: calls.append(u) or _Answer(200, {"brand": {"name": "א"}}))
    c = app.app.test_client()
    assert c.get("/api/brand-names").get_json() == c.get("/api/brand-names").get_json() == {"brand": {"name": "א"}}
    assert len(calls) == 1
