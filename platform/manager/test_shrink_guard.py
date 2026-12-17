"""`render` refuses a state that lost MOST of the office's apps (DGO-3095).

Measured on hp, 2026-12-07 05:20Z: platform.state.yaml carried platform.state.default.yaml's apps block
and the compiler rendered `23 app(s)` where the office runs 50 — with nothing refused and nothing said.
The registry of agent-token readers compiled to `{}` and the vault refused the group's relay; the office
lost a night. issues/the-offices-state-was-replaced-by-the-product-default-and-nothing-refused-it.yaml

What is held here, on a synthetic .generated/ only:
  * a render that drops MORE THAN A THIRD of the previous generation's apps STOPS, naming every app it
    would drop, before it writes anything;
  * `--allow-shrink "<reason>"` (or DGO_ALLOW_SHRINK) says it on purpose: the reason is printed once and
    the render goes on;
  * a first render (no previous generation) is never refused;
  * the third is the boundary: 16 of 50 may leave, 17 may not;
  * load_state() names the default file when the apps block is the product's own.

Plain functions, no pytest fixtures: the office this was written on carries no pytest, so it is run both
ways — `python -m pytest platform/manager/test_shrink_guard.py -q` and `python3 platform/manager/test_shrink_guard.py`.
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("reconcile_shrink_mod", HERE / "reconcile.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reconcile_shrink_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load()

ALL = [f"app-{i:02d}" for i in range(1, 51)]          # the 50 the office runs
KEPT = ALL[:23]                                      # the 23 the default file carried that night
DROPPED = ALL[23:]                                   # the 27 that went missing in silence


@contextlib.contextmanager
def _patched(**attrs):
    saved = {k: getattr(rc, k, None) for k in attrs}
    try:
        for k, v in attrs.items():
            setattr(rc, k, v)
        yield
    finally:
        for k, v in saved.items():
            setattr(rc, k, v)


@contextlib.contextmanager
def _gen_with_previous(tmp=None):
    """A .generated/ that already compiled the 50-app generation (nothing else on disk)."""
    tmp = pathlib.Path(tmp or tempfile.mkdtemp(prefix="dgo3095-"))
    g = tmp / ".generated"
    g.mkdir(parents=True)
    (g / "resolved.json").write_text(json.dumps({"order": ALL, "migrated": ALL, "instances": {}}),
                                     encoding="utf-8")
    with _patched(GEN=g):
        yield g


def _refusal(order):
    """Run the real render() over `order`; it must stop before writing a file."""
    try:
        rc.render({}, list(order), {})
    except SystemExit as exc:
        assert exc.code not in (0, None), "a refusal has to leave a non-zero exit status"
        return str(exc.code)
    raise AssertionError("render() did NOT refuse a render that loses a third of the office")


def test_a_render_that_loses_27_of_50_is_refused():
    with _gen_with_previous() as gen:
        before = {p.name for p in gen.iterdir()}
        msg = _refusal(KEPT)
        for a in DROPPED:
            assert a in msg, f"the refusal must name the app it would drop: {a}"
        assert f"{len(DROPPED)}" in msg and f"{len(ALL)}" in msg
        assert "--allow-shrink" in msg, "the refusal has to say how a person says yes"
        assert {p.name for p in gen.iterdir()} == before, "nothing may be written before the refusal"


def test_allow_shrink_lets_it_through_and_says_the_reason_once():
    reason = "the demo office keeps 23 apps now"
    with _gen_with_previous():
        out = io.StringIO()
        buf_err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(buf_err):
            assert rc.refuse_shrink(KEPT, allow=reason) is None
        said = out.getvalue() + buf_err.getvalue()
        assert reason in said and said.count(reason) == 1


def test_a_trim_of_5_of_50_is_not_refused():
    with _gen_with_previous():
        assert rc.refuse_shrink(ALL[:45]) is None


def test_a_trim_of_exactly_a_third_is_not_refused():
    with _gen_with_previous():
        assert rc.refuse_shrink(ALL[:34]) is None       # 16 lost of 50: a third, not more


def test_one_more_than_a_third_is_refused():
    with _gen_with_previous():
        msg = _refusal(ALL[:33])                        # 17 lost of 50
        assert "app-34" in msg


def test_a_first_render_is_never_refused():
    g = pathlib.Path(tempfile.mkdtemp(prefix="dgo3095-fresh-")) / ".generated"   # no previous generation
    g.mkdir()
    with _patched(GEN=g):
        assert rc.refuse_shrink(["app-01"]) is None


def test_the_reason_comes_from_the_flag_or_the_env():
    had = rc.os.environ.pop(rc.SHRINK_ENV, None)
    try:
        assert rc.shrink_reason(None) is None
        assert rc.shrink_reason("trimmed for the demo") == "trimmed for the demo"
        rc.os.environ[rc.SHRINK_ENV] = "said in .env"
        assert rc.shrink_reason(None) == "said in .env"
        assert rc.shrink_reason("") == "said in .env"     # blank flag never masks the env's reason
    finally:
        rc.os.environ.pop(rc.SHRINK_ENV, None)
        if had is not None:
            rc.os.environ[rc.SHRINK_ENV] = had


def test_render_receives_the_reason_from_the_command_line():
    """`reconcile.py render --allow-shrink "<why>"` hands the reason to render()."""
    seen = {}

    def fake_render(cat, order, state, allow_shrink=None):
        seen["allow"] = allow_shrink
        return []

    argv = sys.argv
    had = rc.os.environ.pop(rc.SHRINK_ENV, None)
    try:
        with _patched(render=fake_render, load_catalog=lambda: {},
                      load_state=lambda: {"schema_version": 1, "apps": {}},
                      validate=lambda cat: ([], set()), language_errors=lambda state: [],
                      sync_instances=lambda: None, compose_files=lambda: []):
            sys.argv = ["reconcile.py", "render", "--allow-shrink", "trimmed on purpose"]
            assert rc.main() == 0
        assert seen["allow"] == "trimmed on purpose"
    finally:
        sys.argv = argv
        if had is not None:
            rc.os.environ[rc.SHRINK_ENV] = had


def test_load_state_names_the_default_file_when_apps_are_the_product_default():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dgo3095-state-"))
    apps = {"traefik": {"enabled": True}, "console": {"enabled": True}}
    block = "apps:\n" + "".join(f"  {k}: {{ enabled: {str(v['enabled']).lower()} }}\n" for k, v in apps.items())
    state = tmp / "platform.state.yaml"
    state.write_text("schema_version: 1\n" + block, encoding="utf-8")
    default = tmp / "platform.state.default.yaml"
    default.write_text("schema_version: 1\n" + block, encoding="utf-8")
    with _patched(STATE=state, DEFAULT_STATE=default):
        assert rc.load_state().get("apps")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc.load_state()
        assert "platform.state.default.yaml" in err.getvalue()
        state.write_text("schema_version: 1\n" + block + "  group: { enabled: true }\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc.load_state()
        assert "platform.state.default.yaml's apps block" not in err.getvalue()


def _run_all():
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as exc:          # noqa: BLE001 — a runner reports, it does not raise
                failed += 1
                print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"{'FAILED' if failed else 'OK'} — {failed} failure(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run_all())
