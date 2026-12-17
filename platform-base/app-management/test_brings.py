"""Unit tests for what switching an app on brings in with it (app.py `api_brings`, DGO-3057).

The owner, msg 3566: «אם מתקינים משהו שצריך אותם אז זה יציע את זה בהתקנה». A store card's «התקן» asks
`/api/apps/<id>/brings` before it installs, and says what comes along. What these hold: the answer is the
compiler's — each provider the app's closure pulls in that the office does not run yet, with the capability that
pulls it in and the app that needs it, a provider before the app that needs it — and nothing when nothing comes.
The last test runs the REAL reconcile.resolve, so the day its sentence changes this fails instead of the screen
quietly saying nothing.

Run: python -m pytest platform-base/app-management/test_brings.py -q
"""
import importlib.util
import pathlib
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]


def _load():
    """Import app.py without its Flask app touching a real repo or docker socket."""
    spec = importlib.util.spec_from_file_location("appmgmt_brings", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_brings"] = mod
    spec.loader.exec_module(mod)
    return mod


app = _load()

# chat needs indox's `indox-api`, indox needs mail's `mail`; postgres runs already and gives `sql` to both
CAT = {
    "chat": {"title": {"he": "צ׳אט", "en": "Chat"}},
    "indox": {"title": {"he": "מסמכים נכנסים", "en": "INDOX"}},
    "mail": {"title": {"he": "מייל", "en": "Mail"}},
    "postgres": {"title": {"he": "בסיס נתונים", "en": "Postgres"}},
    "sites": {"title": {"he": "אתרים", "en": "Sites"}},
}
RUNS = ["postgres"]
CHAT = (["postgres", "mail", "indox", "chat"],
        [("info", "mail: pulled in as provider of 'mail' for indox"),
         ("info", "indox: pulled in as provider of 'indox-api' for chat"),
         ("info", "postgres: pulled in as provider of 'sql' for chat")])


STATE = {"apps": {"postgres": {"state": "enabled"}}}


def _compiler(monkeypatch, closures, runs=RUNS, fail=None):
    def resolve(cat, state, roots=None):
        if fail:
            raise fail
        assert cat is CAT and state is STATE        # both questions are asked of the same catalog and state
        return (list(runs), []) if roots is None else closures[roots[0]]
    fake = types.SimpleNamespace(load_catalog=lambda: CAT, load_state=lambda: STATE, resolve=resolve)
    monkeypatch.setattr(app, "reconcile_mod", fake)
    monkeypatch.setattr(app, "_manifest", lambda aid: {"id": aid} if aid in CAT else None)


def _ask(aid):
    r = app.app.test_client().get(f"/api/apps/{aid}/brings")
    return r.status_code, r.get_json()


def test_what_the_app_brings_is_each_provider_not_running_yet_with_its_capability_and_who_needs_it(monkeypatch):
    _compiler(monkeypatch, {"chat": CHAT})
    code, doc = _ask("chat")
    assert code == 200 and doc["id"] == "chat"
    assert [(b["id"], b["capability"], b["for"]) for b in doc["brings"]] == [
        ("mail", "mail", "indox"), ("indox", "indox-api", "chat")]   # the compiler's order: mail before indox
    assert doc["brings"][1]["name"] == "מסמכים נכנסים" and doc["brings"][1]["name_en"] == "INDOX"
    assert doc["brings"][0]["for_name"] == "מסמכים נכנסים" and doc["brings"][1]["for_name_en"] == "Chat"


def test_a_provider_the_office_runs_already_is_not_said(monkeypatch):
    _compiler(monkeypatch, {"chat": CHAT}, runs=["postgres", "mail"])
    assert [b["id"] for b in _ask("chat")[1]["brings"]] == ["indox"]


def test_an_app_that_brings_nothing_answers_an_empty_list(monkeypatch):
    _compiler(monkeypatch, {"sites": (["postgres", "sites"],
                                      [("info", "postgres: pulled in as provider of 'sql' for sites")])})
    assert _ask("sites") == (200, {"id": "sites", "brings": []})


def test_a_provider_whose_line_could_not_be_read_is_still_said_never_dropped(monkeypatch):
    # a compiler that words its line otherwise: the provider comes anyway, so it is said, with no capability
    _compiler(monkeypatch, {"chat": (["postgres", "indox", "chat"],
                                     [("info", "indox: brought in for 'indox-api' by chat")])})
    assert [(b["id"], b["capability"], b["for"]) for b in _ask("chat")[1]["brings"]] == [("indox", "", "chat")]


def test_a_closure_the_compiler_refuses_is_409_with_its_words(monkeypatch):
    _compiler(monkeypatch, {"chat": (["chat"], [("error", "chat: capability 'sql' has 2 eligible providers")])})
    code, doc = _ask("chat")
    assert code == 409 and doc["refused"] == ["chat: capability 'sql' has 2 eligible providers"]


def test_an_app_the_office_does_not_know_is_404(monkeypatch):
    _compiler(monkeypatch, {})
    assert _ask("nothing-here")[0] == 404


def test_a_compiler_that_cannot_answer_is_503_never_a_guess(monkeypatch):
    _compiler(monkeypatch, {}, fail=SystemExit("FATAL apps/x/app.json: invalid JSON"))
    code, doc = _ask("chat")
    assert code == 503 and "invalid JSON" in doc["error"]
    monkeypatch.setattr(app, "reconcile_mod", None)
    assert _ask("chat")[0] == 503


def test_the_line_read_is_the_one_the_real_compiler_writes():
    sys.path.insert(0, str(REPO / "platform" / "manager"))
    import reconcile
    cat = {"needs": {"id": "needs", "use": [{"capability": "thing", "strength": "requires"}]},
           "gives": {"id": "gives", "capabilities": [{"name": "thing"}]}}
    order, diags = reconcile.resolve(cat, {"apps": {}}, roots=["needs"])
    read = [app._PULLED.match(m).groups() for level, m in diags if level == "info" and app._PULLED.match(m)]
    assert order.index("gives") < order.index("needs")
    assert read == [("gives", "thing", "needs")]
