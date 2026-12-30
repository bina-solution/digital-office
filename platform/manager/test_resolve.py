"""Unit tests for the compiler's resolver — `reconcile.resolve()` and the disposition rules.

Thirteen lints guard the *apps*. `reconcile.py` itself has been guarded only by "does the stack come
up", which is a slow, expensive test that cannot distinguish "it resolved correctly" from "it
resolved wrongly and the wrong thing happened to boot". The resolver decides which apps run, in what
order, and which provider satisfies each capability — the three decisions everything downstream
inherits — so it gets tested directly.

The cases that matter most are the REFUSALS. A resolver that silently picks a provider, silently
drops one side of a conflict, or silently ignores a cycle produces a stack that boots and is wrong,
which is far more expensive than one that refuses to compile.

Every catalog here is synthetic: no manifests are read, no files are rendered, nothing is started.

Run: python -m pytest platform/manager/test_resolve.py -q
"""
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("reconcile_mod", HERE / "reconcile.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reconcile_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load()


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    """Point REPO at an empty dir so platform/legacy-capabilities.yaml cannot leak into a case.

    Without this, a test asserting "no provider is an error" would quietly pass or fail depending on
    whether the real repo happens to list that capability as legacy — the test would be measuring
    the repo, not the resolver.

    And the MACHINE's `.env` with it: ENVFILE is its own constant, so a case that renders a host read
    the office it ran on. Measured 2026-10-06: 54 passed on hp-laptop and 53 on the MacBook, whose
    `.env` carries a port (`console.localhost:8080`) — the same commit, one verdict per office.
    """
    monkeypatch.setattr(rc, "REPO", tmp_path)
    monkeypatch.setattr(rc, "ENVFILE", tmp_path / ".env")
    # ...and the product default: resolve() reads its `product_bindings:` (default_bindings), and the
    # real one binds `identity` — a case must measure the resolver, not the checkout it runs in
    monkeypatch.setattr(rc, "DEFAULT_STATE", tmp_path / "platform.state.default.yaml")
    # The module's own guard (reconcile.guard_envfile) refuses the repo's `.env` as a write target
    # until a temp REPO is named — the fixture's first line is exactly that, so every case below is
    # allowed to write, and a runner that skips this fixture is not.
    rc.guard_envfile()


def app(aid, layer=3, caps=(), use=()):
    """A manifest with only the fields resolve() reads."""
    return {"id": aid, "layer": layer, "capabilities": list(caps), "use": list(use)}


def cap(name, required_ops=(), optional_ops=()):
    return {"name": name, "required_ops": list(required_ops), "optional_ops": list(optional_ops)}


def use(capability, **kw):
    return {"capability": capability, **kw}


def catalog(*apps):
    return {a["id"]: a for a in apps}


def state(*enabled, **kw):
    st = {"apps": {aid: {"state": "enabled"} for aid in enabled}}
    st.update(kw)
    return st


def errors(diags):
    return [m for lvl, m in diags if lvl == "error"]


def test_console_websocket_passthrough_keeps_console_host_sso_and_strips_mount():
    route = {
        "service": "browser42-caddy",
        "port": 80,
        "auth": "sso",
        "emit_labels": False,
        "module": {
            "embed": True,
            "alias": "browser42",
            "passthrough": [{"path": "/websockify", "transport": "websocket"}],
        },
    }
    labels = rc.console_passthrough_labels("browser42", route, {"host": "console"})

    assert any("Host(`console.localhost`) && Path(`/a/browser42/websockify`)" in label
               for label in labels)
    assert any("Host(`${CONSOLE_BASE_URL:-console.${DEPLOYMENT_DOMAIN:-localhost}}`)" in label
               for label in labels)
    assert any(label.endswith("middlewares=browser42-console-websocket-0-strip,authentik@file")
               for label in labels)
    assert "traefik.http.middlewares.browser42-console-websocket-0-strip.stripprefix.prefixes=/a/browser42" in labels
    assert "traefik.http.services.browser42-caddy.loadbalancer.server.port=80" in labels

    # an office on a PORT: traefik matches Host() without the port, so the host is a literal there
    rc.envfile_write("CONSOLE_BASE_URL=console.example.test:8080\n")
    ported = rc.console_passthrough_labels("browser42", route, {"host": "console"})
    assert any("Host(`console.example.test`) && Path(`/a/browser42/websockify`)" in label for label in ported)
    assert not any("CONSOLE_BASE_URL" in label or ":8080" in label for label in ported)


def test_two_tiles_of_one_app_never_share_a_router_or_middleware_name():
    """Traefik DROPS a router or middleware that two containers define differently ("defined multiple
    times with different configurations"), on both of them, and the request falls through to the next
    match. bina-claude's desktop (`/a/bina-claude/api`) and its second tile of the time (`/a/claude-terminal/ws`,
    deleted since, DGO-1684) each compiled `bina-claude-console-websocket-0`, so on Exampleu, 2026-11-09, the
    owner's `GET /a/bina-claude/api/websockets` reached the console's HTTP proxy and got 400, every few
    seconds: «websocket disconnected» (DGO-1626). An app with two tiles of that shape is rendered here."""
    import yaml
    desk = {"host": "claude", "port": 3000, "auth": "sso", "service": "bina-claude-desktop", "emit_labels": True,
            "module": {"alias": "bina-claude", "id": "bina-claude", "embed": True, "url": "http://bina-claude-desktop:3000/",
                       "passthrough": [{"path": "/api", "transport": "websocket", "match": "prefix", "strip_mount_prefix": True}]}}
    second = {"host": "claude-second", "name": "claude-second", "port": 7681, "auth": "sso", "service": "bina-claude",
              "emit_labels": True,
              "module": {"alias": "claude-second", "id": "claude-second", "embed": True, "url": "http://bina-claude:7681",
                         "passthrough": [{"path": "/ws", "transport": "websocket", "strip_mount_prefix": True},
                                         {"path": "/token", "transport": "http", "strip_mount_prefix": True}]}}
    cat = {"console": {"id": "console", "routing": [{"host": "console", "port": 8000}]},
           "bina-claude": {"id": "bina-claude", "routing": [desk, second]}}
    services = yaml.safe_load(rc.render_routing(cat, ["console", "bina-claude"]))["services"]
    owner = {}
    for svc, body in services.items():
        for label in body.get("labels", []):
            key, _, value = label.partition("=")
            parts = key.split(".")
            if parts[:2] == ["traefik", "http"] and parts[2] in ("routers", "middlewares"):
                for other, seen in owner.get((parts[2], parts[3]), {}).items():
                    assert other == svc, f"{parts[2]} {parts[3]} is defined on {other} and on {svc}"
                owner.setdefault((parts[2], parts[3]), {})[svc] = value
    desktop = "\n".join(services["bina-claude-desktop"]["labels"])
    other = "\n".join(services["bina-claude"]["labels"])
    assert "bina-claude-console-websocket-0-https.rule=Host(`${CONSOLE_BASE_URL:-console.${DEPLOYMENT_DOMAIN:-localhost}}`) && PathPrefix(`/a/bina-claude/api`)" in desktop
    assert "bina-claude-console-websocket-1-https.rule=Host(`${CONSOLE_BASE_URL:-console.${DEPLOYMENT_DOMAIN:-localhost}}`) && Path(`/a/claude-second/ws`)" in other
    assert "bina-claude-console-http-2-https.rule=Host(`${CONSOLE_BASE_URL:-console.${DEPLOYMENT_DOMAIN:-localhost}}`) && Path(`/a/claude-second/token`)" in other


def test_console_registry_contains_only_enabled_embedded_modules(tmp_path, monkeypatch):
    manifest = {
        "id": "cloud-tool",
        "routing": [{"module": {
            "name": "Cloud tool",
            "icon": "monitor",
            "group": "עסק",
            "alias": "cloud-tool",
            "embed": True,
            "url": "http://cloud-tool:8080/",
        }}],
    }
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")

    rc.render_registries({"cloud-tool": manifest}, ["cloud-tool"])
    enabled = (tmp_path / ".generated" / "registry" / "console.modules.yaml").read_text(
        encoding="utf-8"
    )
    assert "id: cloud-tool" in enabled
    assert "group: עסק" in enabled
    assert "embed: /a/cloud-tool/" in enabled

    rc.render_registries({"cloud-tool": manifest}, [])
    disabled = (tmp_path / ".generated" / "registry" / "console.modules.yaml").read_text(
        encoding="utf-8"
    )
    assert "id: cloud-tool" not in disabled


def test_an_app_whose_edge_owns_a_path_of_the_console_origin_is_published_as_its_own_host(tmp_path, monkeypatch):
    """The catalog is what a PEER reads, and `embedded` there means "frame me under a path of YOUR
    console" — true only where this office's own console could.

    A passthrough is a route of THIS office's edge on the console's own host (browser42's
    `/websockify`), and a peer has no such route and no declaration to write one from: on the
    MacBook's console, hp-laptop's browser tile arrived as an unstyled `vnc.html` with every
    `/a/browser42.hp-laptop/app/…` asset empty and its websocket unanswered (measured 2026-10-09).
    On a host of its own, that page, its assets and its websocket are one origin — so this is how the
    app is published, and an app with no passthrough is unaffected.
    """
    cat = {
        "browser42": {"id": "browser42", "routing": [{"port": 80, "module": {
            "name": "דפדפן הלשכה", "icon": "monitor", "group": "עסק", "alias": "browser42",
            "embed": True, "url": "http://browser42-caddy:80/view/",
            "passthrough": [{"path": "/websockify", "transport": "websocket",
                             "strip_mount_prefix": True}]}}]},
        "drive": {"id": "drive", "routing": [{"port": 8975, "module": {
            "name": "דרייב", "icon": "folder", "group": "עסק", "alias": "drive", "embed": True}}]},
    }
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    rc.render_registries(cat, ["browser42", "drive"])
    rows = json.loads((tmp_path / ".generated/registry/office.apps.json").read_text(encoding="utf-8"))
    kind = {r["alias"]: r["module"]["kind"] for r in rows["apps"]}
    assert kind == {"browser42": "external", "drive": "embedded"}


def test_an_app_framed_on_its_own_host_is_asked_before_it_is_framed(tmp_path, monkeypatch):
    """The tile names the sign-in question and the edge answers it on that host — where the host is
    a nested one, whose sign-in a frame cannot show. hp-laptop, 2026-10-06: the Plane window of an
    owner whose sign-in had run out was the browser's "refused to connect" page."""
    cat = {"console": {"id": "console", "routing": [{"host": "console", "port": 8000}]},
           "plane": {"id": "plane", "layer": 3, "routing": [{"host": "plane", "port": 80, "auth": "sso", "module": {
               "name": "Plane", "icon": "check", "group": "עסק", "alias": "plane", "embed": True, "external": True}}]}}
    order = ["console", "plane"]
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    edge = tmp_path / "platform-base/traefik/config/zz-serve.yaml"
    edge.parent.mkdir(parents=True)

    def office(env_text):
        rc.envfile_write(env_text)
        rc.render_serve(cat, [], rc.framed_hosts(cat, order))
        rc.render_registries(cat, order)
        return ((tmp_path / ".generated/registry/console.modules.yaml").read_text(encoding="utf-8"),
                edge.read_text(encoding="utf-8") if edge.exists() else "")

    tile, routes = office("DEPLOYMENT_DOMAIN=localhost\n")
    assert "signed_in: /.dgo/signed-in" in tile and "enter: /.dgo/enter" in tile
    assert "Host(`plane.console.localhost`) && Path(`/.dgo/signed-in`)" in routes
    assert "Host(`plane.console.localhost`) && PathPrefix(`/.dgo/enter`)" in routes
    tile, routes = office("DEPLOYMENT_DOMAIN=example.co.il\n")      # beside the console: one site
    assert "signed_in" not in tile and "enter" not in tile and routes == ""


def test_on_a_real_domain_a_framed_tile_carries_the_origin_its_routers_serve(tmp_path, monkeypatch):
    """DGO-1274, staging 2026-11-03: the Meet tile framed `meet-start.console.<domain>` — the nested host
    the shell derives — which no router serves (traefik's default certificate, a broken frame), while
    the app's own routers serve `meet-start.<domain>`. On a real domain the tile names that origin: the
    declared host variable when there is one, else the router's own default; on `.localhost` it names
    none, and the shell keeps deriving (the frame port differs per browser there)."""
    cat = {"console": {"id": "console", "routing": [{"host": "console", "port": 8000}]},
           "meet": {"id": "meet", "layer": 3, "routing": [{"host": "meet-start", "port": 8080, "auth": "sso",
               "url_env": "MEET_START_BASE_URL", "sso": {"slug": "meet-start", "base_url_env": "MEET_START_BASE_URL"},
               "module": {"name": "פגישות וידאו", "icon": "monitor", "group": "עסק", "alias": "meet", "id": "meet",
                          "embed": True, "external": True, "url_env": "MEET_START_URL"}}]}}
    order = ["console", "meet"]
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")

    def tile(env_text):
        rc.envfile_write(env_text)
        rc.render_registries(cat, order)
        mods = rc.yaml.safe_load((tmp_path / ".generated/registry/console.modules.yaml").read_text(encoding="utf-8"))
        return next(m for m in mods if m["id"] == "meet")

    assert tile("DEPLOYMENT_DOMAIN=staging.example.co.il\n")["url"] == "https://meet-start.staging.example.co.il"
    assert tile("DEPLOYMENT_DOMAIN=staging.example.co.il\nMEET_START_BASE_URL=meet.office.example\n")["url"] \
        == "https://meet.office.example"                                   # the declared host wins
    assert "url" not in tile("DEPLOYMENT_DOMAIN=localhost\n")              # derived by the shell there


def test_meet_is_framed_through_the_console_on_every_kind_of_office(tmp_path, monkeypatch):
    """DGO-1502 («כל האפלקציות יפתחו גם בתוך הלשכה ולא רק בחוץ כמו שפגישות»): Meet's REAL manifest compiles to
    a same-origin tile, `/a/meet/`, with no own host — on a real domain and on `.localhost` alike. Its tile was
    made `external` (2026-10-27) while it was a redirect into Jitsi; it is «פגישות» now, meet-start's own page,
    which reads its root off its address. On its own host the desktop's frame check judged the office sign-in
    page (refused). It is also PUBLISHED as embedded to a linked office (office.apps.json → serve.through_console),
    so a `*.localhost` console gets a proxy for it instead of a nested host it can never frame; that the far
    meet-start believes the door's identity is a separate step (MEET_TRUSTED_PEERS names traefik and console)."""
    root = pathlib.Path(__file__).resolve().parents[2]
    cat = {"console": {"id": "console", "routing": [{"host": "console", "port": 8000}]},
           "meet": json.loads((root / "apps/meet/app.json").read_text(encoding="utf-8"))}
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    for env in ("DEPLOYMENT_DOMAIN=exampleu.example.co.il\n", "DEPLOYMENT_DOMAIN=localhost\n"):
        rc.envfile_write(env)
        rc.render_registries(cat, ["console", "meet"])
        mods = rc.yaml.safe_load((tmp_path / ".generated/registry/console.modules.yaml").read_text(encoding="utf-8"))
        meet = next(m for m in mods if m["id"] == "meet")
        assert meet["embed"] == "/a/meet/" and not meet.get("external") and "url" not in meet, (env, meet)
        bases = json.loads((tmp_path / ".generated/registry/console.app_bases.json").read_text(encoding="utf-8"))
        assert bases["meet"]["default"] == "http://meet-start:8080"         # the proxy's own target
        published = json.loads((tmp_path / ".generated/registry/office.apps.json").read_text(encoding="utf-8"))
        rows = published.get("apps", published) if isinstance(published, dict) else published
        row = next(a for a in rows if a.get("app") == "meet" or a.get("id") == "meet")
        assert row["module"]["kind"] == "embedded", row                       # a peer gets a proxy for it


def test_a_tile_that_names_no_url_has_its_door_at_its_own_service_and_port(monkeypatch, tmp_path):
    """«מוצרים» and «חיפוש» stood on the desk and answered `unknown_app`: the tile was written, its door was not (DGO-4480)."""
    tile = {"alias": "shop", "name": "חנות", "icon": "x", "group": "עסק"}
    def bases(**route):
        cat = {"shop": {"id": "shop", "routing": [{"host": "shop", "port": 8080, "module": dict(tile), **route}]}}
        monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
        rc.render_registries(cat, ["shop"])
        return json.loads((tmp_path / ".generated/registry/console.app_bases.json").read_text(encoding="utf-8"))
    assert bases()["shop"] == {"env": None, "default": "http://shop:8080"}
    assert bases(service="shop-web")["shop"]["default"] == "http://shop-web:8080"
    assert bases(module={**tile, "url": "http://shop:80/in/", "url_env": "SHOP"})["shop"] == {"env": "SHOP", "default": "http://shop:80/in/"}
    assert bases(module={**tile, "tile": False})["shop"]["default"] == "http://shop:8080"       # a door without a tile
    assert "shop" not in bases(module={**tile, "embed": False})                                 # it opens on its own host


def test_no_tile_of_the_catalog_is_without_its_door(monkeypatch, tmp_path):
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    cat = rc.load_catalog()
    rc.render_registries(cat, sorted(cat))
    reg = tmp_path / ".generated/registry"
    tiles = [m for m in rc.yaml.safe_load((reg / "console.modules.yaml").read_text(encoding="utf-8")) if m.get("embed")]
    doors = json.loads((reg / "console.app_bases.json").read_text(encoding="utf-8"))
    assert len(tiles) > 50 and not [m["id"] for m in tiles if m["alias"] not in doors]


# ── ordering ──────────────────────────────────────────────────────────────────

def test_provider_is_ordered_before_its_consumer():
    cat = catalog(app("db", caps=[cap("sql")]), app("web", use=[use("sql")]))
    order, diags = rc.resolve(cat, state("db", "web"))
    assert errors(diags) == []
    assert order.index("db") < order.index("web")


def test_hard_use_pulls_the_provider_in_even_when_not_enabled():
    """`requires` is a statement about the graph. An operator who enables `web` has, by saying so,
    asked for whatever `web` cannot run without."""
    cat = catalog(app("db", caps=[cap("sql")]), app("web", use=[use("sql")]))
    order, diags = rc.resolve(cat, state("web"))
    assert set(order) == {"db", "web"}
    assert any("pulled in as provider" in m for lvl, m in diags if lvl == "info")


def test_a_provider_used_from_a_linked_office_is_not_pulled_in():
    """DGO-4754: an app that moved to another computer keeps the engine that stayed behind — only where the office says so,
    and only while that provider does not run here."""
    cat = catalog(app("db", caps=[cap("sql")]), app("web", use=[use("sql")]))
    on = {"state": "enabled"}
    order, diags = rc.resolve(cat, {"apps": {"web": on, "db": {"state": "disabled", "linked": "hp-laptop"}}})
    assert errors(diags) == [] and order == ["web"]
    assert ("info", "db: 'sql' for web is used from the linked office 'hp-laptop'") in diags
    # off and nothing said: pulled in, as ever; on here and linked: it runs here
    assert set(rc.resolve(cat, {"apps": {"web": on, "db": {"state": "disabled"}}})[0]) == {"db", "web"}
    assert set(rc.resolve(cat, {"apps": {"web": on, "db": {**on, "linked": "hp-laptop"}}})[0]) == {"db", "web"}
    # an `apps:` that is no mapping names no app: `services --for` answers, as the Go twin does (DGO-4545)
    for shape in (["db"], "db", 5, None):
        assert set(rc.resolve(cat, {"apps": shape}, roots=["web"])[0]) == {"db", "web"}, shape


def test_an_app_that_runs_in_containers_pulls_in_the_container_runtime():
    """DGO-1723 (native-plan.md D2): «one app runs containers, and every app that needs one uses it as a
    dependency». No manifest says so — a `compose` is the saying — and the provider is pulled in and
    ordered first, as any provider is."""
    cat = catalog(app("containers", layer=1, caps=[cap("container-runtime")]),
                  {**app("web"), "compose": "docker-compose.yml"}, app("lib"))
    # an office that named it off (a phone before its owner installs it) has it pulled in by a container app
    order, diags = rc.resolve(cat, {"apps": {"web": {"state": "enabled"}, "lib": {"state": "enabled"},
                                             "containers": {"state": "disabled"}}})
    assert errors(diags) == []
    assert set(order) == {"containers", "web", "lib"}
    assert order.index("containers") < order.index("web")
    assert ("info", "containers: pulled in as provider of 'container-runtime' for web") in diags
    # …and one that does not name it runs it anyway (ON_UNLESS_SAID): nothing to pull in
    order, diags = rc.resolve(cat, state("web", "lib"))
    assert errors(diags) == [] and set(order) == {"containers", "web", "lib"}
    assert not [m for _, m in diags if "pulled in" in m]


def test_the_runtime_itself_and_an_app_that_declares_its_use_are_read_as_written():
    """A provider of the runtime does not require it — with two runtimes on, each with a compose of its own,
    a requirement would leave each with two eligible providers and no rule to choose — and an app that
    declares its own use of the runtime keeps its own words: a `wants`, here, pulls nothing in."""
    rt = [cap("container-runtime")]
    cat = catalog({**app("containers", layer=1, caps=rt), "compose": "c.yml"},
                  {**app("containers2", layer=1, caps=rt), "compose": "c.yml"},
                  {**app("web", use=[use("container-runtime", strength="wants")]), "compose": "w.yml"})
    assert rc.uses_of(cat["containers"]) == []
    assert rc.uses_of(cat["web"]) == [use("container-runtime", strength="wants")]
    order, diags = rc.resolve(cat, state("web", "containers", "containers2"))
    assert errors(diags) == []
    assert set(order) == {"web", "containers", "containers2"}
    order, diags = rc.resolve(cat, {"apps": {"web": {"state": "enabled"},
                                             "containers": {"state": "disabled"}, "containers2": {"state": "disabled"}}})
    assert errors(diags) == [] and order == ["web"]


def test_an_office_runs_the_runtime_unless_its_state_says_otherwise():
    """ON_UNLESS_SAID: every office's own containers run on «מכולות» already, so a state that does not name
    it has it on; a state that names it is read as written (a phone, before its owner installs it)."""
    cat = catalog(app("containers", layer=1, caps=[cap("container-runtime")]), app("lib"))
    assert rc.enabled_ids(state("lib"), cat) == {"lib", "containers"}
    assert rc.enabled_ids({"apps": {"lib": {"state": "enabled"}, "containers": {"state": "disabled"}}}, cat) == {"lib"}
    assert rc.enabled_ids(state("lib"), catalog(app("lib"))) == {"lib"}


def test_every_office_runs_its_updates_unless_its_state_says_otherwise():
    """DGO-3844: «עדכונים» is how every office updates — the door to its facts and its one choice — so a state
    that never learnt its name runs it, and one that names it off is read as written."""
    cat = catalog(app("updates", layer=1), app("lib"))
    assert rc.enabled_ids(state("lib"), cat) == {"lib", "updates"}
    assert rc.enabled_ids({"apps": {"lib": {"state": "enabled"}, "updates": {"state": "disabled"}}}, cat) == {"lib"}
    assert rc.enabled_ids({"apps": {"lib": {"state": "enabled"}, "updates": {"state": "archived"}}}, cat) == {"lib"}


def test_a_container_app_with_no_runtime_in_the_catalog_is_an_error():
    cat = catalog({**app("web"), "compose": "docker-compose.yml"})
    _, diags = rc.resolve(cat, state("web"))
    assert errors(diags) == ["web: requires capability 'container-runtime' — no provider in catalog "
                             "and not declared in platform/legacy-capabilities.yaml"]


def test_a_server_office_pulls_the_port_80_answer_in(tmp_path, monkeypatch):
    """DGO-1595, the twin of compiler_test.go TestResolvePullsThePort80AnswerInOnAServerOffice. A server
    office's port 80 is answered by https-redirect whether or not its state names it; the rule was
    lost from this resolver in a take (cb33a827e, 2026-11-11) while the Go twin kept it, and offices
    installed by `dgo run` (Examplex, Exampleu) answered port 80 with no redirect (DGO-1984)."""
    said = "https-redirect: pulled in as the port-80 answer of a server office"
    cat = catalog(app("a"), app("https-redirect", layer=2))

    def run(env, st, roots=None):
        (tmp_path / ".env").write_text(env, encoding="utf-8")
        monkeypatch.setattr(rc, "_SERVER_OFFICE", None)   # read once per process: once per case here
        return rc.resolve(cat, st, roots)

    server = "DEPLOYMENT_DOMAIN=office.example.com\n"
    order, diags = run(server, state("a"))
    assert "https-redirect" in order
    assert ("info", said) in diags, "the pull-in must be in the plan, not silent"
    assert "https-redirect" not in run(server + "HTTPS_REDIRECT=off\n", state("a"))[0]
    assert "https-redirect" not in run("DEPLOYMENT_DOMAIN=localhost\n", state("a"))[0]
    assert "https-redirect" not in run(server + "TRAEFIK_CERTRESOLVER=\n", state("a"))[0]
    assert "https-redirect" not in run(server, state("a"), roots=["a"])[0]
    order, diags = run(server, state("a", "https-redirect"))
    assert order.count("https-redirect") == 1
    assert ("info", said) not in diags, "a state line the office wrote is not a pull-in"


def test_wants_does_not_pull_anything_in():
    """`wants` is the difference between "I need this" and "I'd use this if it were here". If it
    pulled providers in, nothing could ever express an optional integration."""
    cat = catalog(app("metrics", caps=[cap("host-metrics")]),
                  app("web", use=[use("host-metrics", strength="wants")]))
    order, diags = rc.resolve(cat, state("web"))
    assert order == ["web"]
    assert errors(diags) == []


def test_roots_seeds_the_closure_without_touching_state():
    """A CI lane wants "indox and whatever indox needs" — a question about the graph, which must not
    be answered by editing the persisted disposition."""
    cat = catalog(app("db", caps=[cap("sql")]), app("web", use=[use("sql")]), app("other"))
    order, _ = rc.resolve(cat, state("other"), roots=["web"])
    assert set(order) == {"db", "web"}


def test_unknown_root_is_fatal_not_a_diagnostic():
    cat = catalog(app("web"))
    with pytest.raises(SystemExit):
        rc.resolve(cat, state(), roots=["nope"])


def test_a_retired_app_still_running_is_refused_and_one_switched_off_is_a_note():
    """authentik left the product (DGO-3309). forward-auth is then the ONE provider of `identity`, so a state that
    still runs authentik would be moved onto it without a word — and its people would arrive without accounts."""
    cat = catalog(app("forward-auth", layer=1, caps=[cap("identity")]), app("site", use=[use("identity")]))
    on = state("site", "authentik")
    _, diags = rc.resolve(cat, on)
    assert errors(diags) == [f"authentik: platform.state.yaml enables it — {rc.RETIRED_APP_IDS['authentik']}"]
    bound = state("site", bindings={"identity": {"provider": "authentik"}})
    _, diags = rc.resolve(cat, bound)
    assert errors(diags) == [f"identity: platform.state.yaml binds 'authentik' — {rc.RETIRED_APP_IDS['authentik']}"]
    off = state("site", "forward-auth", bindings={"identity": "forward-auth"})
    off["apps"]["authentik"] = {"state": "disabled", "by": "cli"}
    order, diags = rc.resolve(cat, off)
    assert errors(diags) == [] and "forward-auth" in order
    assert ("info", f"authentik: {rc.RETIRED_APP_IDS['authentik']} — switched off here, its line can go") in diags


# ── missing providers ─────────────────────────────────────────────────────────

def test_missing_provider_for_a_hard_use_is_an_error():
    cat = catalog(app("web", use=[use("sql")]))
    _, diags = rc.resolve(cat, state("web"))
    assert any("requires capability 'sql'" in e for e in errors(diags))


def test_legacy_capability_is_information_not_an_error(tmp_path, monkeypatch):
    """The bridge for un-migrated services. It must not fail the plan, and it must not add a node —
    the legacy lane already starts those."""
    (tmp_path / "platform").mkdir()
    (tmp_path / "platform" / "legacy-capabilities.yaml").write_text("sql: old-postgres\n",
                                                                   encoding="utf-8")
    monkeypatch.setattr(rc, "REPO", tmp_path)
    cat = catalog(app("web", use=[use("sql")]))
    order, diags = rc.resolve(cat, state("web"))
    assert errors(diags) == []
    assert order == ["web"]


# ── ops negotiation ───────────────────────────────────────────────────────────

def test_provider_missing_a_required_op_is_refused_by_name():
    """"It provides `mail`" is not enough. A consumer that calls `sendDocument` against a provider
    that has no such op fails at runtime, in production, on someone's real mail."""
    cat = catalog(app("thin", caps=[cap("mail", required_ops=["send"])]),
                  app("web", use=[use("mail", ops=["send", "sendDocument"])]))
    _, diags = rc.resolve(cat, state("web"))
    errs = errors(diags)
    assert any("lacks ops ['sendDocument']" in e for e in errs)


def test_optional_ops_count_toward_satisfying_a_consumer():
    cat = catalog(app("full", caps=[cap("mail", required_ops=["send"], optional_ops=["sendDocument"])]),
                  app("web", use=[use("mail", ops=["send", "sendDocument"])]))
    order, diags = rc.resolve(cat, state("web"))
    assert errors(diags) == []
    assert set(order) == {"full", "web"}


# ── provider selection: the ambiguity must never be guessed ───────────────────

def test_two_eligible_providers_with_no_rule_fails_and_names_both():
    """This is the case the old `ok[:1]` answered by picking whichever the dict yielded first —
    silent, non-deterministic, and unauditable."""
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    order, diags = rc.resolve(cat, state("web"))
    errs = errors(diags)
    assert any("2 eligible providers" in e and "a, b" in e for e in errs)
    assert "a" not in order and "b" not in order      # nothing is guessed in


def test_state_binding_selects_the_provider():
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    st = state("web"); st["bindings"] = {"llm-local": {"provider": "b"}}
    order, diags = rc.resolve(cat, st)
    assert errors(diags) == []
    assert "b" in order and "a" not in order


def test_a_binding_naming_an_ineligible_provider_is_an_error_not_a_fallback():
    """Falling back to "some other provider" would apply a configuration the operator never chose,
    which is worse than refusing: they would never learn their binding was wrong."""
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    st = state("web"); st["bindings"] = {"llm-local": "ollama-typo"}
    order, diags = rc.resolve(cat, st)
    assert any("which is not " in e for e in errors(diags))
    assert "a" not in order and "b" not in order


def test_default_provider_breaks_the_tie_when_there_is_no_binding():
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local", default_provider="a")]))
    order, diags = rc.resolve(cat, state("web"))
    assert errors(diags) == []
    assert "a" in order and "b" not in order


def test_binding_outranks_default_provider():
    """The admin's recorded choice is the durable half of the decision; the app author's preference
    is a default. A default that could override the admin would not be a default."""
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local", default_provider="a")]))
    st = state("web"); st["bindings"] = {"llm-local": {"provider": "b"}}
    order, _ = rc.resolve(cat, st)
    assert "b" in order and "a" not in order


def _product_binds(tmp_path, provider):
    (tmp_path / "platform.state.default.yaml").write_text(
        f"schema_version: 1\nproduct_bindings:\n  llm-local: {provider}\napps: {{}}\n", encoding="utf-8")


def test_the_products_binding_decides_when_the_office_state_names_none(tmp_path):
    """An office upgraded from before a capability had a second provider binds nothing for it. The
    product's choice (platform.state.default.yaml `product_bindings:`) decides, and the plan says which
    rule chose — measured 2026-10-22: every upgrading office refused to plan until its state was edited."""
    _product_binds(tmp_path, "b")
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    order, diags = rc.resolve(cat, state("web"))
    assert errors(diags) == []
    assert "b" in order and "a" not in order
    assert ("info", "llm-local: bound to 'b' by platform.state.default.yaml "
                    "(this office's platform.state.yaml binds none)") in diags


def test_the_office_binding_and_the_consumers_default_outrank_the_product(tmp_path):
    _product_binds(tmp_path, "b")
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    st = state("web"); st["bindings"] = {"llm-local": "a"}
    order, _ = rc.resolve(cat, st)
    assert "a" in order and "b" not in order
    cat["web"] = app("web", use=[use("llm-local", default_provider="a")])
    order, _ = rc.resolve(cat, state("web"))
    assert "a" in order and "b" not in order


def test_a_product_binding_to_no_eligible_provider_decides_nothing(tmp_path):
    _product_binds(tmp_path, "zz")
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    order, diags = rc.resolve(cat, state("web"))
    assert any("2 eligible providers" in e for e in errors(diags))
    assert "a" not in order and "b" not in order


def test_the_one_provider_the_office_runs_decides_before_the_product(tmp_path):
    """An office that enabled one provider chose it — a pre-release office running forward-auth alone
    keeps it, whatever the product binds."""
    _product_binds(tmp_path, "b")
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    order, diags = rc.resolve(cat, state("web", "a"))
    assert errors(diags) == []
    assert "a" in order and "b" not in order
    assert ("info", "llm-local: 'a' is the one eligible provider this office runs") in diags
    # running both, the product's choice decides between them
    order, diags = rc.resolve(cat, state("web", "a", "b"))
    assert errors(diags) == []
    assert ("info", "llm-local: bound to 'b' by platform.state.default.yaml "
                    "(this office's platform.state.yaml binds none)") in diags


def test_a_provider_that_names_the_capability_twice_is_one_provider_it_runs(tmp_path):
    """Nothing refuses a manifest that lists one capability twice; counted twice, the one provider an
    office runs fell through to the product's binding (the second reader of b030bb32)."""
    _product_binds(tmp_path, "b")
    cat = catalog(app("a", caps=[cap("llm-local"), cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    order, diags = rc.resolve(cat, state("web", "a"))
    assert errors(diags) == []
    assert "a" in order and "b" not in order
    assert ("info", "llm-local: 'a' is the one eligible provider this office runs") in diags


def test_the_product_never_starts_a_provider_the_office_switched_off(tmp_path):
    """The second reader's case (2026-10-22): an office that runs neither, having switched the product's
    choice off, is refused as before — the product's binding never undoes the office's `enabled: false`."""
    _product_binds(tmp_path, "b")
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    st = state("web"); st["apps"]["b"] = {"enabled": False}
    order, diags = rc.resolve(cat, st)
    assert any("2 eligible providers" in e for e in errors(diags))
    assert "a" not in order and "b" not in order
    # ...and running the other one, that one decides; the switched-off one stays off
    st["apps"]["a"] = {"state": "enabled"}
    order, diags = rc.resolve(cat, st)
    assert errors(diags) == []
    assert "a" in order and "b" not in order


def test_an_unmeetable_office_binding_is_refused_whatever_the_product_binds(tmp_path):
    """The office's own choice, when wrong, is reported — never quietly replaced by the product's."""
    _product_binds(tmp_path, "b")
    cat = catalog(app("a", caps=[cap("llm-local")]), app("b", caps=[cap("llm-local")]),
                  app("web", use=[use("llm-local")]))
    st = state("web"); st["bindings"] = {"llm-local": "zz"}
    order, diags = rc.resolve(cat, st)
    assert any("binds 'zz', which is not " in e for e in errors(diags))
    assert "a" not in order and "b" not in order


def test_ops_filtering_can_collapse_ambiguity_to_one_candidate():
    """Two providers, one of which cannot do the job, is not ambiguous."""
    cat = catalog(app("thin", caps=[cap("mail", required_ops=["send"])]),
                  app("full", caps=[cap("mail", required_ops=["send", "sendDocument"])]),
                  app("web", use=[use("mail", ops=["sendDocument"])]))
    order, diags = rc.resolve(cat, state("web"))
    # the thin provider is reported as unsuitable, but the plan still resolves to the full one
    assert "full" in order and "thin" not in order
    assert not any("eligible providers" in e for e in errors(diags))


# ── conflicts ─────────────────────────────────────────────────────────────────

def test_conflict_fails_the_plan_and_names_both_apps():
    """Gateway API is explicit that an implementation MUST NOT pick a winner. Dropping one side
    silently produces a stack the operator did not ask for and cannot see."""
    cat = catalog(app("edge-a", caps=[cap("edge")], use=[use("edge-b", strength="conflicts")]),
                  app("edge-b", caps=[cap("edge")]))
    order, diags = rc.resolve(cat, state("edge-a", "edge-b"))
    errs = errors(diags)
    assert any("edge-a" in e and "edge-b" in e and "conflict" in e for e in errs)
    assert "edge-a" in order and "edge-b" in order     # neither is silently dropped


def test_conflict_against_a_capability_catches_every_provider_of_it():
    cat = catalog(app("mine", use=[use("edge", strength="conflicts")]),
                  app("theirs", caps=[cap("edge")]))
    _, diags = rc.resolve(cat, state("mine", "theirs"))
    assert any("'mine' and 'theirs'" in e for e in errors(diags))


def test_a_conflict_with_an_absent_app_is_silent():
    cat = catalog(app("mine", use=[use("edge", strength="conflicts")]))
    _, diags = rc.resolve(cat, state("mine"))
    assert errors(diags) == []


# ── cycles ────────────────────────────────────────────────────────────────────

def test_cycle_is_reported_with_the_path_and_the_way_out():
    cat = catalog(app("a", caps=[cap("ca")], use=[use("cb")]),
                  app("b", caps=[cap("cb")], use=[use("ca")]))
    _, diags = rc.resolve(cat, state("a", "b"))
    errs = errors(diags)
    assert any("dependency CYCLE" in e and "weak" in e for e in errs)


def test_weak_dependency_breaks_the_cycle_without_removing_the_app():
    """The escape hatch has to actually work, or `dependency:'weak'` is advice the error message
    gives that the resolver ignores."""
    cat = catalog(app("a", caps=[cap("ca")], use=[use("cb")]),
                  app("b", caps=[cap("cb")], use=[use("ca", dependency="weak")]))
    order, diags = rc.resolve(cat, state("a", "b"))
    assert errors(diags) == []
    assert set(order) == {"a", "b"}


def test_after_false_drops_the_ordering_edge_but_keeps_the_dependency():
    cat = catalog(app("db", caps=[cap("sql")]), app("web", use=[use("sql", after=False)]))
    order, diags = rc.resolve(cat, state("web"))
    assert errors(diags) == []
    assert set(order) == {"db", "web"}        # still pulled in — `after` is about ORDER only


# ── dispositions ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("entry,expected", [
    (None, "disabled"),
    ({}, "disabled"),
    ({"state": "enabled"}, "enabled"),
    ({"state": "ENABLED"}, "enabled"),          # case is not a disposition
    ({"state": " archived "}, "archived"),
    ({"state": "nonsense"}, "disabled"),        # an unknown word must never mean "run it"
    ({"enabled": True}, "enabled"),             # the legacy form still parses
    ({"enabled": False}, "disabled"),
    ({"state": "archived", "enabled": True}, "archived"),   # explicit state wins
])
def test_disposition(entry, expected):
    assert rc.disposition(entry) == expected


def test_archived_apps_do_not_run():
    """Archived keeps the data and the tile; it must not keep the container. If archived resolved as
    enabled, "reclaim the disk" would silently do nothing."""
    cat = catalog(app("a"), app("b"))
    st = {"apps": {"a": {"state": "enabled"}, "b": {"state": "archived"}}}
    assert rc.enabled_ids(st, cat) == {"a"}


def test_state_entries_with_no_manifest_are_reported_not_resolved():
    cat = catalog(app("a"))
    order, diags = rc.resolve(cat, state("a", "ghost"))
    assert order == ["a"]
    assert any("not yet migrated" in m for lvl, m in diags if lvl == "info")


# ── determinism ───────────────────────────────────────────────────────────────

def test_order_is_deterministic_across_catalog_insertion_order():
    """A render that reorders services between runs makes every diff unreadable and every rollback
    a guess. The resolver sorts at both the seed and the edge level; this proves it."""
    a = app("db", caps=[cap("sql")])
    b = app("cache", caps=[cap("kv")])
    c = app("web", use=[use("sql"), use("kv")])
    first, _ = rc.resolve({x["id"]: x for x in (a, b, c)}, state("web"))
    second, _ = rc.resolve({x["id"]: x for x in (c, b, a)}, state("web"))
    assert first == second


def test_the_diagnostics_come_in_the_twins_order_whatever_order_the_enabled_set_yields(monkeypatch):
    """The closure is walked from a SORTED seed, as the Go twin walks it (`sort.Strings(frontier)`, then
    pop from the end). Seeded from the set `enabled_ids` returns, the order of the `info` lines followed
    the order that set happened to yield, which is the process's string hashing (PYTHONHASHSEED): on the
    HP's state Python printed three `identity: bound to …` lines, the `n8n: pulled in …` line, then the
    fourth, while Go always printed its own, and `TestReadVerbsMatchPythonOnThisCheckout` failed on
    `services` (DGO-1000). The set is made to yield three different orders here, in-process, and every
    one must give the twin's order exactly — not merely one order (the second reader of DGO-1000)."""
    consumers = ["agent", "board", "chat", "drive", "mail", "site"]
    cat = catalog(app("authentik", caps=[cap("identity")]), app("forward-auth", caps=[cap("identity")]),
                  app("n8n", caps=[cap("workflow")]),
                  *[app(c, use=[use("identity")] + ([use("workflow")] if c == "chat" else []))
                    for c in consumers])
    st = state(*consumers, bindings={"identity": {"provider": "authentik"}})
    bound = "identity: bound to 'authentik' by platform.state.yaml"
    # sorted, popped from the end: site (pulls authentik in), mail, drive, chat (pulls n8n in), board, agent
    twin = [bound, "authentik: pulled in as provider of 'identity' for site", bound, bound, bound,
            "n8n: pulled in as provider of 'workflow' for chat", bound, bound]

    class Yields(set):
        """A set that yields its members in a chosen order — what a hash seed does to a real one."""
        def __init__(self, members, order):
            super().__init__(members)
            self.order = order

        def __iter__(self):
            return iter(self.order)

    for order in (consumers, consumers[::-1], consumers[3:] + consumers[:3]):
        monkeypatch.setattr(rc, "enabled_ids", lambda state, cat, _o=order: Yields(consumers, _o))
        plan, diags = rc.resolve(cat, st)
        assert [m for lvl, m in diags if lvl == "info"] == twin, order
        assert [m for lvl, m in diags if lvl == "error"] == []
        assert "authentik" in plan and "n8n" in plan and "forward-auth" not in plan


# ── the `remote:` block: what linked offices give this one ─────────────────────
#
# It arrives from ANOTHER office (dgo-extend's projection builds it from a peer's catalog), it is
# written into the file every render reads, and a block the planner refuses stops the whole office
# from compiling. So the writer is tested for the three things that keep that safe: nothing else in
# the file moves, a refused block is never written, and an unchanged one is not a write.

STATE_TEXT = """# the office's desired state — these comments ARE the documentation
apps:
  console:          { enabled: true }   # the shell

# what linked offices give this one (written by the control plane, never by hand)
remote:
- office: an-older-link
  apps: []
"""


def _block(office="macbook", alias="drive"):
    return [{"office": office, "label": {"he": "מקבוק", "en": "MacBook"}, "link": office,
             "address": "10.79.4.2", "commit": "", "fetched": 1, "link_port": 9004,
             "apps": [{"app": alias, "alias": alias, "port": 8975, "name": "קבצים", "name_en": "Drive",
                       "icon": "folder", "group": "כלים", "desc": "", "order": 5,
                       "module": {"kind": "embedded"}, "health": "/healthz"}]}]


@pytest.fixture
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "platform.state.yaml"
    path.write_text(STATE_TEXT, encoding="utf-8", newline="\n")
    monkeypatch.setattr(rc, "STATE", path)
    monkeypatch.setattr(rc, "load_catalog", lambda: {"console": {"routing": [{"host": "console"}]}})
    return path


def test_the_remote_block_is_replaced_and_every_other_byte_is_left_alone(state_file):
    changed, errs = rc.set_remote(_block())
    text = state_file.read_text(encoding="utf-8")
    assert (changed, errs) == (True, [])
    assert rc.remote_block() == _block()
    assert "an-older-link" not in text and text.count("remote:") == 1
    head = STATE_TEXT.split("remote:")[0]
    assert text.startswith(head)                       # the apps block and BOTH comments, untouched


def test_writing_the_block_that_is_already_there_is_not_a_write(state_file):
    rc.set_remote(_block())
    before = state_file.read_bytes()
    assert rc.set_remote(_block()) == (False, [])
    # ...and neither is the same declaration read a minute later: `fetched` is when a catalog was
    # read, not something this office declares, and it is new on every pass.
    later = _block()
    later[0]["fetched"] = 2
    assert rc.set_remote(later) == (False, [])
    assert state_file.read_bytes() == before
    moved = _block()
    moved[0]["link_port"] = 9002
    assert rc.set_remote(moved) == (True, [])              # a door that moved IS a change


@pytest.mark.parametrize("bad", [
    [{"office": "MAC BOOK", "apps": []}],                                   # not an office id
    [{"office": "macbook", "apps": "drive"}],                               # apps is not a list
    _block() + _block(),                                                    # one office twice
    {"office": "macbook"},                                                  # not a list at all
])
def test_a_block_the_planner_would_refuse_is_never_written(state_file, bad):
    changed, errs = rc.set_remote(bad)
    assert changed is False and errs, "a refusal names its reason"
    assert state_file.read_text(encoding="utf-8") == STATE_TEXT             # byte for byte


def test_an_empty_block_takes_the_declaration_away_and_keeps_the_rest(state_file):
    assert rc.set_remote([]) == (True, [])
    text = state_file.read_text(encoding="utf-8")
    assert "remote:" not in text.replace("# what linked", "") and "console:" in text
    assert rc.remote_block() == []


def test_a_legacy_serve_block_goes_with_the_block_it_was_replaced_by(state_file):
    state_file.write_text(STATE_TEXT + "\nserve:\n- office: vps1\n  apps: []\n", encoding="utf-8", newline="\n")
    assert rc.set_remote(_block()) == (True, [])
    assert "\nserve:" not in state_file.read_text(encoding="utf-8")


def test_nothing_on_stdin_is_an_error_and_never_an_empty_block(state_file, monkeypatch):
    """`remote-get | remote-set` with the reader dead erased a whole office's block once
    (2026-10-05). Empty input is a failed upstream; taking the declaration away is the JSON `[]`."""
    import io
    monkeypatch.setattr(sys, "argv", ["reconcile.py", "remote-set"])
    for nothing in ("", "   \n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(nothing))
        assert rc.main() == 2
        assert state_file.read_text(encoding="utf-8") == STATE_TEXT
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert rc.main() == 2 and state_file.read_text(encoding="utf-8") == STATE_TEXT
    monkeypatch.setattr(sys, "stdin", io.StringIO("[]"))
    assert rc.main() == 0 and rc.remote_block() == []


# ── this machine's .env, as the compiler reads it ──────────────────────────────

def test_an_env_value_is_read_with_its_references_resolved(tmp_path, monkeypatch):
    """The template spells hosts as `<name>.${DEPLOYMENT_DOMAIN}`, and every reader of .env resolves
    that — compose, lib.sh, the archiver. This one handed the raw text on, and a host derived from it
    reached authentik as `http://plane.console.${DEPLOYMENT_DOMAIN}` (hp-laptop, 2026-10-05)."""
    env = tmp_path / ".env"
    env.write_text("DEPLOYMENT_DOMAIN=example.test\n"
                   "CONSOLE_BASE_URL=console.${DEPLOYMENT_DOMAIN}\n"
                   "WITH_DEFAULT=${NOT_SET:-fallback}.x\n"
                   "NO_SUCH=a${NOT_SET}b\n"
                   "ITSELF=${ITSELF}\n"
                   "PLAIN='quoted value'\n", encoding="utf-8")
    monkeypatch.setattr(rc, "ENVFILE", env)
    assert rc._envfile_value("CONSOLE_BASE_URL") == "console.example.test"
    assert rc._envfile_value("WITH_DEFAULT") == "fallback.x"
    assert rc._envfile_value("NO_SUCH") == "ab"
    assert rc._envfile_value("PLAIN") == "quoted value"
    assert rc._envfile_value("ABSENT") is None
    assert "$" not in (rc._envfile_value("ITSELF") or "")        # ends, and leaves no reference behind
    cat = {"console": {"routing": [{"host": "console"}]}}
    assert rc.console_framed_host(cat, "plane") == "plane.console.example.test"


# ── the one writer of compiled files ───────────────────────────────────────────

def test_a_render_that_changes_nothing_writes_nothing(tmp_path):
    """Whatever watches a compiled file cannot tell a rewrite from a change: the sign-in worker
    re-applied its whole generated blueprint, twice, on every render (hp-laptop, 2026-10-05)."""
    import os
    out = tmp_path / "compiled.yaml"
    rc.write(out, "a: 1\nb: 2\n")
    assert out.read_bytes() == b"a: 1\nb: 2\n"                    # LF, whatever the platform
    os.utime(out, ns=(1_000, 1_000))                              # a time no write leaves behind
    rc.write(out, "a: 1\nb: 2\n")
    assert out.stat().st_mtime_ns == 1_000
    rc.write(out, "a: 1\n")
    assert out.read_bytes() == b"a: 1\n" and out.stat().st_mtime_ns != 1_000


def test_a_compiled_file_another_user_left_is_replaced(tmp_path):
    """The control plane compiles as root inside its container, and the owner's `dgo run` then met
    `remote.macbook.security.json` it could not open for writing (the Dell, 2026-11-01, DGO-1080).
    A file this user may not write, in a directory it owns, is replaced rather than refused."""
    import os
    import pytest
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("root writes a 0444 file anyway, and Windows refuses to remove a read-only one")
    out = tmp_path / "remote.macbook.security.json"
    out.write_bytes(b"{}\n")
    out.chmod(0o444)                                              # as a root-owned 644 file is to its owner
    try:
        rc.write(out, '{"id": "security.macbook"}\n')
        assert out.read_bytes() == b'{"id": "security.macbook"}\n'
        assert os.access(out, os.W_OK)                            # the next render writes it in place
    finally:
        if out.exists():
            out.chmod(0o644)


# ── who cannot run without an app ──────────────────────────────────────────────

def test_an_app_is_required_by_the_enabled_apps_that_cannot_run_without_it():
    """drive requires supabase's object store; the office keeps supabase's services compiled while
    its own line says disabled — and the control plane has to be able to ask who that is for."""
    cat = catalog(app("store", caps=[cap("object-storage")]),
                  app("files", caps=[cap("drive")], use=[use("object-storage")]),
                  app("inbox", use=[use("drive")]),
                  app("notes", use=[use("object-storage", strength="wants")]),
                  app("alone"))
    assert rc.required_by("store", cat, state("files", "inbox", "notes", "alone")) == ["files", "inbox"]
    # through a provider that is itself switched off: inbox still pulls files, and files pulls store
    assert rc.required_by("store", cat, state("inbox")) == ["inbox"]
    # a soft use does not hold an app up, and nobody requires an app nobody uses
    assert rc.required_by("store", cat, state("notes", "alone")) == []
    assert rc.required_by("alone", cat, state("files", "inbox")) == []
    # an app does not require itself, and a line for an app that has no manifest is not a requirer
    assert rc.required_by("files", cat, {"apps": {"files": {"state": "enabled"}, "ghost": {"state": "enabled"}}}) == []


def test_the_required_by_verb_answers_one_json_list_and_refuses_an_app_it_does_not_know(monkeypatch, capsys):
    """The verb is what the control plane calls. Its first version read the catalog before it was
    loaded and crashed on every call — which the function's own test could not see."""
    cat = catalog(app("store", caps=[cap("object-storage")]), app("files", use=[use("object-storage")]))
    monkeypatch.setattr(rc, "load_catalog", lambda: cat)
    monkeypatch.setattr(rc, "load_state", lambda: state("files"))
    monkeypatch.setattr(sys, "argv", ["reconcile.py", "required-by", "--app", "store"])
    assert rc.main() == 0 and capsys.readouterr().out.strip() == '["files"]'
    monkeypatch.setattr(sys, "argv", ["reconcile.py", "required-by", "--app", "files"])
    assert rc.main() == 0 and capsys.readouterr().out.strip() == "[]"
    for argv in (["reconcile.py", "required-by", "--app", "ghost"], ["reconcile.py", "required-by"]):
        monkeypatch.setattr(sys, "argv", argv)
        assert rc.main() == 2 and capsys.readouterr().out == ""


def test_a_manifest_that_states_its_own_agent_door_is_believed():
    """The one door the derivation cannot find, stated by the app that has it (lnk-037/DGO-570).

    A linked office's `b42 task` is answered by browser42's task runner on 8766 (`/v1/task`), while
    the app's ONLY capability is its MCP on 8931 — so the derived door was 8931, a port that does not
    answer `/v1/task`, and every office that derived it opened a door onto nothing. The manifest is
    read from the real file on purpose: this is a claim about what `apps/browser42/app.json` says,
    and a copy of it here would go on passing after the field was deleted from the real one."""
    man = json.loads((HERE.parent.parent / "apps/browser42/app.json").read_text(encoding="utf-8"))
    assert ":8931" in man["capabilities"][0]["endpoint"]      # the browser MCP — not the door
    assert rc._agent_door(man, 80) == 8766                    # the task runner


def test_mails_agent_door_is_its_api_never_the_mailbox_behind_it():
    """Mail's `mail` capability became a link (c1d521ffe, 2026-11-28), and a link is never the agent door, so the
    derivation fell to the next one with a port: `mail-backend-local`, the mail server's IMAP on 143. Every office on
    that version published 143 as mail's agent door (EXF's record, 2026-12-04). The manifest now states 8970, its API."""
    man = json.loads((HERE.parent.parent / "apps/mail/app.json").read_text(encoding="utf-8"))
    assert any(":143" in str(c.get("endpoint")) for c in man["capabilities"])   # the mailbox — not the door
    assert rc._agent_door(man, 8976) == 8970


def test_an_app_that_lists_its_hand_offs_is_asked_from_its_tile_here_and_on_a_linked_office(tmp_path, monkeypatch):
    """DGO-1336: the owner pressed «Continue with Google» in the HP's Claude tile on his phone, Google's
    chooser opened in the office browser's own display, and nothing told the screen in front of him.
    browser42 lists its hand-offs (`handoffs` in its manifest, on its agent door) and the console asks
    the address on the tile — it must never name browser42 itself (G9). Here the agent door is the task
    runner (`agent_api_service`); on a linked office it is `<alias>.<office>:<agent_api_port>`, which
    the link delivers to the same runner. Read from the real manifest: a copy here would go on passing
    after the declaration was deleted from the real one."""
    man = json.loads((HERE.parent.parent / "apps/browser42/app.json").read_text(encoding="utf-8"))
    assert man["handoffs"] == "/v1/handoffs"
    cat = {"browser42": man,
           "drive": {"id": "drive", "routing": [{"port": 8975, "module": {
               "name": "דרייב", "icon": "folder", "group": "עסק", "alias": "drive", "embed": True}}]}}
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    rc.render_registries(cat, ["browser42", "drive"])
    mods = rc.yaml.safe_load((tmp_path / ".generated/registry/console.modules.yaml").read_text(encoding="utf-8"))
    tiles = {m["id"]: m for m in mods}
    assert tiles["browser42"]["handoffs"] == "http://browser42-task-runner:8766/v1/handoffs"
    assert "handoffs" not in tiles["drive"]
    linked = [{"office": "hp-laptop", "address": "10.79.3.1", "label": {"he": "HP", "en": "HP"}, "apps": [
        {"app": "browser42", "alias": "browser42", "port": 80, "agent_api_port": 8766, "name": "דפדפן הלשכה",
         "icon": "monitor", "group": "עסק", "desc": "", "order": 260, "host": "browser42.localhost",
         "module": {"kind": "external"}, "module_id": "browser42"},
        {"app": "drive", "alias": "drive", "port": 8975, "agent_api_port": None, "name": "דרייב", "icon": "folder",
         "group": "עסק", "desc": "", "order": 10, "host": "drive.localhost", "module": {"kind": "external"},
         "module_id": "drive"}]}]
    far = {t["id"]: t for t in rc.serve.module_entries(linked, cat)}
    assert far["browser42.hp-laptop"]["handoffs"] == "http://browser42.hp-laptop:8766/v1/handoffs"
    assert "handoffs" not in far["drive.hp-laptop"]
    # a declaration this office's copy of the manifest does not make is never invented
    assert "handoffs" not in rc.serve.module_entries(linked, {**cat, "browser42": {**man, "handoffs": None}})[0]
    for broken in ("v1/handoffs", "/v1/hand offs", "http://x/v1", 7, ["/v1"]):
        assert rc.serve.handoffs_path({"a": {"handoffs": broken}}, "a") == ""
    assert rc.handoffs_address("x", {"handoffs": "/v1/handoffs"}, {"port": 80}) == "", "no agent door, no address"


def test_a_linked_tile_takes_its_place_in_the_phone_bar_from_this_offices_manifest():
    """DGO-2122: on the MacBook, where «מסמכים שלי» and the files are the HP's and vps1's copies, the phone's bar
    was «בית · עזריה · פתוחים»: a linked tile carried no `tab`, though its app asks for a place (measured on the
    live registry, 2026-11-20). The flag is read from THIS office's copy of the manifest, as `tile: false` and
    `handoffs` are — from the real manifests: a copy here would go on passing after the declaration went."""
    root = HERE.parent.parent
    cat = {a: json.loads((root / f"apps/{a}/app.json").read_text(encoding="utf-8"))
           for a in ("my-docs", "indox", "browser42")}

    def asks(aid):
        return [m.get("id") or aid for m in (r.get("module") or {} for r in cat[aid].get("routing") or [])
                if m.get("tab") is True]
    assert asks("my-docs") == ["my-docs"] and asks("indox") == ["incoming"] and asks("browser42") == []

    def app(aid, alias, module_id):
        return {"app": aid, "alias": alias, "port": 80, "agent_api_port": None, "name": alias, "icon": "x",
                "group": "ניהול העסק", "desc": "", "order": 1, "host": "", "module": {"kind": "external"},
                "module_id": module_id}
    linked = [{"office": "hp-laptop", "address": "10.79.3.1", "label": {"he": "HP", "en": "HP"}, "apps": [
        app("my-docs", "my-docs", "my-docs"),
        app("indox", "incoming", "incoming"),             # the app's id is not its module's: the module's counts
        app("browser42", "browser42", "browser42"),       # an app that asks for no place
        app("indox", "other", "elsewhere"),               # a module the app does not ask a place for
        app("bina-claude-2", "bina-claude-2", "bina-claude-2"),   # an instance this office does not carry
    ]}]
    far = {t["id"]: t for t in rc.serve.module_entries(linked, cat)}
    assert far["my-docs.hp-laptop"]["tab"] is True
    assert far["incoming.hp-laptop"]["tab"] is True
    for tile in ("browser42.hp-laptop", "other.hp-laptop", "bina-claude-2.hp-laptop"):
        assert "tab" not in far[tile], tile
    assert rc.serve.module_tab(cat, "my-docs", None) is True, "no module id: the app's own"
    # only `true` counts, as for a tile of this office
    for odd in ("yes", 1, None, False):
        man = json.loads(json.dumps(cat["my-docs"]))
        for r in man["routing"]:
            if r.get("module"):
                r["module"]["tab"] = odd
        assert rc.serve.module_tab({"my-docs": man}, "my-docs", "my-docs") is False, odd
    # a routing that is no list of mappings asks for nothing (the Go twin refuses it the same way)
    for broken in ({"x": 1}, ["x"], "routing", 7):
        assert rc.serve.module_tab({"a": {"routing": broken}}, "a", "a") is False, broken


def test_an_app_that_states_no_door_keeps_the_capability_derivation_exactly():
    """Every other app: the stated door is additive, so the derivation must not move at all."""
    bina_ds = app("bina-ds", caps=[{"name": "office-agent", "type": "protocol",
                                    "endpoint": "http://bina-ds:3081"}])
    assert rc._agent_door(bina_ds, 3080) == 3081
    assert rc._agent_door(bina_ds, 3081) == 0    # a capability on the UI's own port is no second door
    assert rc._agent_door(app("plain"), 80) == 0  # no capability at all, no door
    # A door that is not a port publishes NO door rather than the derived one: a linked office that
    # dials the wrong port is the failure this field exists to end.
    for broken in ("8766", 8766.0, True, 0, 65536, []):
        assert rc._agent_door({**app("x", caps=[{"name": "c", "endpoint": "http://x:8931"}]),
                               "agent_api_port": broken}, 80) == 0


def test_the_registry_names_who_answers_an_agent_door_when_the_app_states_it():
    """Sharing an app shares its screen, its API and its CLI out of the box (the owner, DGO-1018). The
    link delivers the agent port to a SERVICE, and the registry gave it only the UI's: browser42's
    API is its task runner, so a far `dgo b42 task` reached nothing (502). The app STATES who answers
    (the real browser42 manifest does), and it is never inferred: an endpoint's host would have named
    mail's mailapi, an API with no authentication of its own, and handed it to every office given mail
    (the second reader of DGO-1018). A row names it only when it is not the UI's own service."""
    man = json.loads((HERE.parent.parent / "apps/browser42/app.json").read_text(encoding="utf-8"))
    assert rc._agent_service(man) == "browser42-task-runner"
    bina_ds = app("bina-ds", caps=[{"name": "office-agent", "type": "protocol", "endpoint": "http://bina-ds:3081"}])
    assert rc._agent_service(bina_ds) == ""
    mail = app("mail", caps=[{"name": "mail", "endpoint": "http://mailapi:8970"}])
    assert rc._agent_service(mail) == ""                      # never inferred from the endpoint
    assert rc._agent_service(app("plain")) == ""
    stated = {**app("x", caps=[{"name": "c", "endpoint": "http://x-mcp:8931"}]), "agent_api_port": 8766}
    assert rc._agent_service(stated) == ""
    assert rc._agent_service({**stated, "agent_api_service": "x-runner"}) == "x-runner"
    # a name the link would refuse, and the link's own namespace, are never a delivery target
    for bad in ("1runner", "run_ner", "-runner", "run ner", "r", "localhost", 7, ["x"]):
        assert rc._agent_service({**stated, "agent_api_service": bad}) == "", bad
    # …and in the registry: the row carries it only where it differs from `service`
    routed = lambda m, svc, port: {**m, "routing": [{"host": m["id"], "port": port, "auth": "sso", "service": svc,
                                                     "module": {"alias": m["id"]}}]}
    rows = {r["app"]: r for r in rc._office_apps({"browser42": routed(man, "browser42-caddy", 80),
                                                    "bina-ds": routed(bina_ds, "bina-ds", 3080)},
                                                   ["browser42", "bina-ds"])["apps"]}
    assert (rows["browser42"]["agent_api_port"], rows["browser42"]["agent_api_service"]) == (8766, "browser42-task-runner")
    assert rows["bina-ds"]["agent_api_port"] == 3081 and "agent_api_service" not in rows["bina-ds"]


# ── DGO-945: an app's doors for linked offices, and where its workflows run ───────────────────────

def test_a_linked_capability_is_a_door_with_no_tile_and_never_the_agent_api():
    """The Dell's transcriber is offered to the HP as `speech`, a row with no tile; and a capability
    offered that way is not ALSO derived as the app's agent API (meet's recordings door would have
    become Meet's second door)."""
    asr = {"name": "speech", "type": "protocol", "endpoint": "http://apitools-asr:8987", "link": True}
    man = app("apitools", caps=[asr])
    rows = rc._link_rows("apitools", man)
    assert rows == [{"app": "apitools", "alias": "speech", "port": 8987, "service": "apitools-asr",
                     "health": "/healthz"}]
    assert rc._agent_door(man, 8080) == 0
    # …and in the registry the doors are a list of their own: `apps`, which everything that draws a
    # tile reads, is exactly what it was
    cat = {"apitools": {**man, "routing": [{"host": "apitools", "port": 8080, "auth": "sso"}]}}
    doc = rc._office_apps(cat, ["apitools"])
    assert doc["apps"] == [] and doc["services"] == rows
    assert "services" not in rc._office_apps({"x": app("x")}, ["x"])
    assert rc._link_rows("x", app("x", caps=[{**asr, "link": False}])) == []
    assert rc._link_rows("x", app("x", caps=[{**asr, "endpoint": "not a url"}])) == []


def test_a_workflow_reaches_an_app_of_a_linked_office_by_its_door_and_a_local_one_by_its_name():
    """The HP runs Plane and n8n; Meet runs on vps1 and the transcriber on the Dell. The Meet workflow
    imported into the HP's n8n reaches the Dell's `speech` and vps1's `recordings` through their link
    doors, and the HP's own Plane by its own name."""
    cat = {
        "apitools": app("apitools", caps=[{"name": "speech", "endpoint": "http://apitools-asr:8987", "link": True}]),
        "meet": app("meet", caps=[{"name": "recordings", "endpoint": "http://meet-start:8001", "link": True}]),
        "project-pln": {**app("project-pln"), "routing": [{"host": "plane", "port": 80,
                        "module": {"alias": "plane", "url": "http://project-pln:80"}}]},
    }
    served = [{"office": "dell", "link_port": 9005, "apps": [{"app": "ollama", "alias": "ollama", "port": 11434}],
               "services": [{"app": "apitools", "alias": "speech", "port": 8987}]},
              {"office": "vps1", "link_port": 9003, "apps": [{"app": "project-pln", "alias": "plane", "port": 80}],
               "services": [{"app": "meet", "alias": "recordings", "port": 8001}]}]
    assert rc.link_endpoints(cat, {"project-pln"}, served) == {
        "http://apitools-asr:8987": "http://speech.dell:9005",
        "http://meet-start:8001": "http://recordings.vps1:9003",
    }
    # …a capability not offered to links is never rewritten, and nothing is invented without a door
    assert rc.link_endpoints(cat, set(), []) == {}
    # An app that runs HERE keeps its own name — unless its entry names the office its link
    # capabilities are used from (`linked`): then those go there, and only to that office's door.
    assert "http://apitools-asr:8987" not in rc.link_endpoints(cat, {"apitools"}, served)
    assert rc.link_endpoints(cat, {"apitools", "meet", "project-pln"}, served,
                             {"apitools": {"state": "enabled", "linked": "dell"}}) == {
        "http://apitools-asr:8987": "http://speech.dell:9005"}
    assert rc.link_endpoints(cat, {"apitools"}, served, {"apitools": {"linked": "vps1"}}).get(
        "http://apitools-asr:8987") is None
    # An implicit choice among SEVERAL offices is said (the warning stage, DGO-2111): the map is unchanged, the note
    # names every candidate and the way to choose. One office alone is no choice and says nothing.
    two = served + [{"office": "client", "link_port": 9007, "apps": [{"app": "project-pln", "alias": "plane", "port": 80}]}]
    notes = []
    m = rc.link_endpoints(cat, set(), two, notes=notes)
    assert m["http://project-pln:80"] == "http://plane.vps1:9003"
    assert any("2 linked offices give `plane` (vps1, client)" in n and "linked:" in n for n in notes), notes
    alone = []
    rc.link_endpoints(cat, set(), served, notes=alone)
    assert not any("linked offices give" in n for n in alone), alone
    # …and `linked:` names the office for an app that does not run here too: that one, and no other
    assert rc.link_endpoints(cat, set(), two, {"project-pln": {"linked": "client"}})[
        "http://project-pln:80"] == "http://plane.client:9007"
    named = []
    m = rc.link_endpoints(cat, set(), two, {"project-pln": {"linked": "nowhere"}}, notes=named)
    assert "http://project-pln:80" not in m, "a named office that gives no door: the address stays as it is"
    assert any("`linked: nowhere`" in n for n in named), named
    assert rc.linked_from({"linked": "Dell"}) == "dell" and rc.linked_from({"linked": "a b"}) == ""
    # …and with the app NOT running here, two offices giving the same door: the named one, not the first
    both = [{"office": "macbook", "link_port": 9002, "apps": [],
             "services": [{"app": "apitools", "alias": "speech", "port": 8987}]}] + served
    assert rc.link_endpoints(cat, set(), both)["http://apitools-asr:8987"] == "http://speech.macbook:9002"
    assert rc.link_endpoints(cat, set(), both, {"apitools": {"state": "disabled", "linked": "dell"}})[
        "http://apitools-asr:8987"] == "http://speech.dell:9005"
    # …and a named office that stops giving it is not replaced by another: the address stays, said once
    notes = []
    gone = [e for e in both if e["office"] != "dell"]
    got = rc.link_endpoints(cat, set(), gone, {"apitools": {"state": "disabled", "linked": "dell"}}, notes)
    assert "http://apitools-asr:8987" not in got and len(notes) == 1 and "dell gives no `speech`" in notes[0]


def test_a_provider_pulled_in_here_is_never_pointed_at_a_linked_office(monkeypatch):
    """Second reader, DGO-945: n8n declared disabled, INDOX enabled — INDOX pulls n8n in, so it runs
    here, and INDOX's calls to `n8n-webhook` must stay here although a linked office publishes its
    own `workflow-hooks`."""
    cat = {
        "n8n": app("n8n", caps=[{"name": "workflow", "type": "protocol", "endpoint": "http://n8n:5678"},
                                {"name": "workflow-hooks", "type": "protocol",
                                 "endpoint": "http://n8n-webhook:5678", "link": True}]),
        "indox": app("indox", use=[{"capability": "workflow", "strength": "requires"}]),
    }
    state = {"apps": {"n8n": {"state": "disabled"}, "indox": {"state": "enabled"}}}
    served = [{"office": "vps1", "link_port": 9003, "apps": [{"app": "bina-ds", "alias": "bina", "port": 3080}],
               "services": [{"app": "n8n", "alias": "workflow-hooks", "port": 5678}]}]
    monkeypatch.setattr(rc.serve, "plan", lambda st, c: (served, []))
    assert rc.link_endpoint_map(cat, state) == ({}, [])
    # …and once n8n really does not run here, the door is used
    state = {"apps": {"n8n": {"state": "disabled"}}}
    assert rc.link_endpoint_map(cat, state) == ({"http://n8n-webhook:5678": "http://workflow-hooks.vps1:9003"}, [])
    # a refused remote plan is an error, never an empty map that pushes the local names
    monkeypatch.setattr(rc.serve, "plan", lambda st, c: ([], ["remote[0]: refused"]))
    assert rc.link_endpoint_map(cat, state) == ({}, ["remote[0]: refused"])


def test_where_an_apps_workflows_run_is_each_offices_own_half():
    """Absent: where the app runs (the refusal that kept 69 INDOX workflows off an office without
    INDOX). `here`: an app of a linked office. Another office's name: not here although it runs here."""
    assert rc.workflows_here({"state": "enabled"}) is True
    assert rc.workflows_here({"state": "disabled"}) is False
    assert rc.workflows_here(None) is False
    assert rc.workflows_here({"state": "disabled", "workflows": "here"}) is True
    assert rc.workflows_here({"state": "enabled", "workflows": "hp-laptop"}) is False
    assert rc.workflows_here({"enabled": True}) is True


def test_the_state_writer_keeps_the_keys_it_does_not_own(tmp_path, monkeypatch):
    """Second reader, DGO-945: `dgo apps enable meet` rewrote `{…}` as `{ state, by }` and dropped
    `workflows: hp-laptop` — vps1 would then import Meet's workflows again beside the HP's."""
    path = tmp_path / "platform.state.yaml"
    path.write_text("apps:\n  meet:             { state: disabled, by: user, workflows: hp-laptop }   # note\n"
                    "  drive:            { enabled: true }\n", encoding="utf-8")
    monkeypatch.setattr(rc, "STATE", path)
    assert rc.set_disposition("meet", "enabled", by="cli") is True
    assert rc.set_disposition("drive", "disabled") is True
    assert path.read_text(encoding="utf-8") == (
        "apps:\n  meet:             { state: enabled, by: cli, workflows: hp-laptop }   # note\n"
        "  drive:            { state: disabled, by: user }\n")
    assert rc.workflows_here({"state": "enabled", "workflows": "hp-laptop"}) is False


def test_capability_provider_answers_with_a_provider_that_is_only_pulled_in(tmp_path):
    """DGO-993: the clean install of the public copy (2026-10-22) ran n8n only because bina-ds pulls it
    in (disabled in the state). `capability-provider --capability workflow` asked the enabled set, found
    no provider, and app-management never imported the agent's workflows. The verb answers from the
    resolved closure; an app that is disabled and pulled in by nobody still answers nothing. Asked of
    the real main(), as a process, in an office of its own (the compiler finds it from its own path)."""
    repo = tmp_path / "office"
    (repo / "platform" / "manager").mkdir(parents=True)
    (repo / "platform" / "schema").mkdir(parents=True)
    for f in ("reconcile.py", "serve.py"):
        shutil.copy(HERE / f, repo / "platform" / "manager" / f)
    shutil.copy(HERE.parent / "schema" / "app.schema.json", repo / "platform" / "schema" / "app.schema.json")
    for aid, extra in (("agent", {"use": [{"capability": "workflow"}]}),
                       ("engine", {"capabilities": [{"name": "workflow", "type": "service"}]}),
                       ("spare", {"capabilities": [{"name": "spare-cap", "type": "service"}]})):
        (repo / "apps" / aid).mkdir(parents=True)
        (repo / "apps" / aid / "app.json").write_text(json.dumps(
            {"id": aid, "layer": 3, "title": {"he": "x"}, "kind": "service", **extra}), encoding="utf-8")
    (repo / "platform.state.yaml").write_text(
        "schema_version: 1\napps:\n  agent: { enabled: true }\n  engine: { state: disabled, by: user }\n"
        "  spare: { state: disabled }\n", encoding="utf-8")

    def ask(capability):
        return subprocess.run([sys.executable, str(repo / "platform" / "manager" / "reconcile.py"),
                               "capability-provider", "--capability", capability],
                              cwd=repo, capture_output=True, text=True, env={**os.environ, "PYTHONUTF8": "1"})

    r = ask("workflow")
    assert (r.returncode, r.stdout) == (0, "engine\n")
    r = ask("spare-cap")
    assert (r.returncode, r.stdout) == (1, "")
    # ...and a REFUSED plan answers nothing, as enabled-apps refuses it (the second reader): the agent also
    # requires what nothing provides, and the closure would still name the engine
    (repo / "apps" / "agent" / "app.json").write_text(json.dumps(
        {"id": "agent", "layer": 3, "title": {"he": "x"}, "kind": "service",
         "use": [{"capability": "workflow"}, {"capability": "nothing-provides-this"}]}), encoding="utf-8")
    r = ask("workflow")
    assert (r.returncode, r.stdout) == (1, "") and "  ERROR " in r.stderr


def test_blueprints_lists_the_workflows_of_the_engine_where_it_is_only_pulled_in(tmp_path):
    """DGO-1001: `blueprints` asked whether an app is ENABLED, so n8n — pulled in by bina-ds, off in the
    state — was left out, and its own workflows never reached a fresh install (the clean install of the
    public copy measured 0 of 4). The workflow engine's own workflows follow it where the plan runs it.
    Another app the plan only pulls in (a library here; INDOX for chat on the HP) keeps its automations
    off, as does a disabled app nobody pulls in and an app whose state row names another office; a refused
    plan pulls nothing in. Asked of the real main(), as a process, in an office of its own."""
    repo = tmp_path / "office"
    (repo / "platform" / "manager").mkdir(parents=True)
    (repo / "platform" / "schema").mkdir(parents=True)
    for f in ("reconcile.py", "serve.py"):
        shutil.copy(HERE / f, repo / "platform" / "manager" / f)
    shutil.copy(HERE.parent / "schema" / "app.schema.json", repo / "platform" / "schema" / "app.schema.json")

    def app(aid, **extra):
        (repo / "apps" / aid / "flows").mkdir(parents=True, exist_ok=True)
        (repo / "apps" / aid / "app.json").write_text(json.dumps(
            {"id": aid, "layer": 3, "title": {"he": "x"}, "kind": "service", "blueprints": {"n8n": "flows"},
             **extra}), encoding="utf-8")
    app("agent", use=[{"capability": "workflow"}, {"capability": "lib-api"}])
    app("engine", capabilities=[{"name": "workflow", "type": "service"}])
    app("lib", capabilities=[{"name": "lib-api", "type": "service"}])
    app("spare")
    app("remote")
    (repo / "platform.state.yaml").write_text(
        "schema_version: 1\napps:\n  agent: { enabled: true }\n  engine: { state: disabled, by: user }\n"
        "  lib: { state: disabled, by: cli }\n  spare: { state: disabled }\n"
        "  remote: { state: enabled, workflows: vps1 }\n", encoding="utf-8")

    def ask():
        return subprocess.run([sys.executable, str(repo / "platform" / "manager" / "reconcile.py"), "blueprints"],
                              cwd=repo, capture_output=True, text=True, env={**os.environ, "PYTHONUTF8": "1"})

    r = ask()
    assert (r.returncode, r.stdout) == (0, "agent\tapps/agent/flows\nengine\tapps/engine/flows\n"), r.stderr
    # ...and a REFUSED plan keeps the enabled apps: its closure would name the engine, which only the
    # refused plan pulls in
    app("agent", use=[{"capability": "workflow"}, {"capability": "lib-api"}, {"capability": "nothing-provides-this"}])
    r = ask()
    assert (r.returncode, r.stdout) == (0, "agent\tapps/agent/flows\n"), r.stderr


# ── an app's PARTS (DGO-2542): what a new office does not run, and a running office keeps ─────────────────
PARTS_COMPOSE = """# the engine's own file
services:
  main:
    image: engine:1
    depends_on:
      db: { condition: service_healthy }
  # the second worker, and why
  worker-2:
    image: engine:1
    depends_on:
      main: { condition: service_healthy }
  worker-2-runner:
    image: runner:1
    depends_on: [worker-2]

  db:   # its own database
    image: postgres:17
networks:
  traefik-network:
    external: true
"""


def parts_app(tmp_path, compose=PARTS_COMPOSE, **extra):
    d = tmp_path / "apps" / "engine"
    d.mkdir(parents=True, exist_ok=True)
    (d / "docker-compose.yml").write_text(compose, encoding="utf-8")
    a = {"id": "engine", "layer": 3, "compose": "docker-compose.yml", "_dir": d,
         "capabilities": [{"name": "workflow"}, {"name": "speech"}], "use": [{"capability": "sql"}],
         "parts": [{"id": "engine-worker-2", "services": ["worker-2", "worker-2-runner"], "title": {"he": "x", "en": "x"}},
                   {"id": "engine-speech", "services": ["db"], "title": {"he": "x", "en": "x"}, "serves": ["speech"]}]}
    a.update(extra)
    return a


@pytest.fixture
def gen(tmp_path, monkeypatch):
    """The office's .generated/ in the case's own folder: running_parts reads the previous compile there."""
    monkeypatch.setattr(rc, "GEN", tmp_path / ".generated")
    return tmp_path / ".generated"


def test_a_part_the_state_does_not_name_runs_so_a_running_office_keeps_what_it_ran(tmp_path, gen):
    cat = catalog(parts_app(tmp_path))
    assert rc.running_parts(cat, {"apps": {"engine": {"enabled": True}}}, ["engine"]) == \
        (["engine-worker-2", "engine-speech"], [], [])


def test_a_part_the_state_names_off_does_not_run_and_one_named_on_does(tmp_path, gen):
    cat = catalog(parts_app(tmp_path))
    st = {"apps": {"engine": {"enabled": True}, "engine-worker-2": {"enabled": False},
                   "engine-speech": {"state": "enabled", "by": "cli"}}}
    assert rc.running_parts(cat, st, ["engine"]) == (["engine-speech"], ["engine-worker-2"], [])
    # archived is not running, as for an app
    st["apps"]["engine-speech"] = {"state": "archived"}
    assert rc.running_parts(cat, st, ["engine"]) == ([], ["engine-worker-2", "engine-speech"], [])


def test_an_app_that_uses_what_a_part_serves_brings_it_on_whatever_the_state_says(tmp_path, gen):
    cat = catalog(parts_app(tmp_path), app("meet", use=[use("speech", strength="wants")]))
    st = {"apps": {"engine-speech": {"enabled": False}}}
    assert rc.running_parts(cat, st, ["engine"])[1] == ["engine-speech"]
    # on for what it serves, and said so: the next compile does not keep it by rule 4
    assert rc.running_parts(cat, st, ["engine", "meet"]) == (["engine-worker-2", "engine-speech"], [], ["engine-speech"])
    # ...but never a conflict: that is no use of it
    cat["meet"]["use"] = [use("speech", strength="conflicts")]
    assert "engine-speech" in rc.running_parts(cat, st, ["engine", "meet"])[1]


def test_the_parts_of_an_app_the_plan_does_not_run_are_nobodys(tmp_path, gen):
    cat = catalog(parts_app(tmp_path), app("other"))
    assert rc.running_parts(cat, {"apps": {}}, ["other"]) == ([], [], [])


def test_a_part_the_office_ran_stays_on_against_the_product_defaults_line(tmp_path, gen):
    cat = catalog(parts_app(tmp_path), app("meet", use=[use("speech")]))
    default = {"apps": {"engine-worker-2": {"enabled": False}, "engine-speech": {"enabled": False}}}
    # a new office: no previous compile, so the line decides
    assert rc.running_parts(cat, default, ["engine"]) == ([], ["engine-worker-2", "engine-speech"], [])
    # an office whose previous compile ran the engine and every part of it keeps them (its state made again from
    # the product default — dgo-extend's converge — says off, and nobody chose that)
    gen.mkdir()
    (gen / "resolved.json").write_text('{"order": ["engine"], "migrated": ["engine", 7]}', encoding="utf-8")
    assert rc.running_parts(cat, default, ["engine"]) == (["engine-worker-2", "engine-speech"], [], [])
    # ...not a part it did not run, nor one it ran only for what it serves: that one follows Meet
    (gen / "parts.off").write_text("engine-worker-2\n", encoding="utf-8")
    (gen / "parts.served").write_text("engine-speech\n", encoding="utf-8")
    assert rc.running_parts(cat, default, ["engine"]) == ([], ["engine-worker-2", "engine-speech"], [])
    assert rc.running_parts(cat, default, ["engine", "meet"]) == (["engine-speech"], ["engine-worker-2"], ["engine-speech"])
    # a part the office CHOSE off goes, whatever it ran (what `dgo apps disable` writes)
    (gen / "parts.off").unlink()
    (gen / "parts.served").unlink()
    chose = {"apps": {"engine-worker-2": {"state": "disabled", "by": "cli"}, "engine-speech": {"enabled": False}}}
    assert rc.running_parts(cat, chose, ["engine"]) == (["engine-speech"], ["engine-worker-2"], [])
    # a previous compile that cannot be read is none
    (gen / "resolved.json").write_text('{"migrated": "engine"}', encoding="utf-8")
    assert rc.previous_compile()[0] is None
    (gen / "resolved.json").write_text("not json", encoding="utf-8")
    assert rc.running_parts(cat, default, ["engine"])[1] == ["engine-worker-2", "engine-speech"]


def test_a_part_whose_store_holds_data_runs_whatever_the_state_says(tmp_path, gen):
    a = parts_app(tmp_path)
    a["parts"][1]["stores"] = ["data/engine/db"]
    cat = catalog(a)
    st = {"apps": {"engine-speech": {"state": "disabled", "by": "cli"}}}
    assert rc.running_parts(cat, st, ["engine"])[1] == ["engine-speech"]             # no folder: nothing held
    store = tmp_path / "data" / "engine" / "db"
    store.mkdir(parents=True)
    assert rc.running_parts(cat, st, ["engine"])[1] == ["engine-speech"]             # an empty one holds nothing
    (store / "PG_VERSION").write_text("17\n", encoding="utf-8")
    assert rc.running_parts(cat, st, ["engine"]) == (["engine-worker-2", "engine-speech"], [], [])
    (store / "PG_VERSION").unlink()
    if os.name == "posix" and os.getuid() != 0:          # a folder this user may not list is a database server's own
        store.chmod(0)
        try:
            assert rc.store_holds_data("data/engine/db")
        finally:
            store.chmod(0o755)
    (tmp_path / "data" / "engine" / "file").write_text("x", encoding="utf-8")
    assert not rc.store_holds_data("data/engine/file") and not rc.store_holds_data("data/engine/file/db")
    # a store still on its old volume: the app's data-move wait file names a service of the part
    wait = tmp_path / "data" / ".moves" / "wait"
    wait.mkdir(parents=True)
    (wait / "engine.yml").write_text("# GENERATED\nservices:\n  db:\n    volumes:\n    - db_data:/var/lib/postgresql/data\n"
                                     "volumes:\n  worker-2:\n    external: true\n", encoding="utf-8")
    assert rc.running_parts(cat, st, ["engine"])[0] == ["engine-worker-2", "engine-speech"]
    assert rc.waits_on_volume("engine", ["db"]) and not rc.waits_on_volume("engine", ["worker-2"])  # a volume is no service
    assert not rc.waits_on_volume("other", ["db"])
    # a part that names no store is not kept by anything under data/
    assert rc.running_parts(catalog(parts_app(tmp_path)), st, ["engine"])[1] == ["engine-speech"]


def test_the_cut_leaves_out_whole_blocks_and_keeps_every_other_byte(tmp_path):
    text, cut = rc.cut_services(PARTS_COMPOSE, {"worker-2", "worker-2-runner"})
    assert cut == ["worker-2", "worker-2-runner"]
    assert "worker-2" not in text
    # what is kept is the file's own text, comments included — not a YAML round trip
    assert text.startswith("# the engine's own file\nservices:\n  main:\n")
    assert "  db:   # its own database\n    image: postgres:17\nnetworks:\n" in text
    assert text.endswith("    external: true\n")
    # nothing named: the file as it was; CRLF lines are cut the same way and keep their ends
    assert rc.cut_services(PARTS_COMPOSE, set()) == (PARTS_COMPOSE, [])
    crlf, cut = rc.cut_services(PARTS_COMPOSE.replace("\n", "\r\n"), {"db"})
    assert cut == ["db"] and crlf == rc.cut_services(PARTS_COMPOSE, {"db"})[0].replace("\n", "\r\n")


def test_a_service_written_any_other_way_is_not_cut_and_the_render_refuses(tmp_path):
    flow = PARTS_COMPOSE.replace("  worker-2-runner:\n    image: runner:1\n    depends_on: [worker-2]\n",
                                 "  worker-2-runner: {image: 'runner:1'}\n")
    a = parts_app(tmp_path, compose=flow)
    text, errs = rc.parts_compose(a, ["worker-2", "worker-2-runner"])
    assert len(errs) == 1 and "cannot leave out: worker-2-runner" in errs[0]
    # ...and a KEPT service written that way after a cut block would go with it: refused, never lost in silence
    kept = PARTS_COMPOSE.replace("\n  db:   # its own database\n    image: postgres:17\n", "\n  db: {image: 'postgres:17'}\n")
    _text, errs = rc.parts_compose(parts_app(tmp_path, compose=kept), ["worker-2", "worker-2-runner"])
    assert any("would take db with it" in e for e in errs), errs


def test_a_kept_service_that_needs_a_cut_one_refuses_the_render(tmp_path):
    a = parts_app(tmp_path)
    _text, errs = rc.parts_compose(a, ["db"])
    assert errs == ["engine: main needs db, which a part this office does not run — switch the part on, "
                    "or let main do without it"]
    a2 = parts_app(tmp_path, compose=PARTS_COMPOSE.replace("    image: runner:1\n",
                                                            "    image: runner:1\n    network_mode: service:main\n"))
    assert rc.parts_compose(a2, ["worker-2", "worker-2-runner"])[1] == []
    assert any("worker-2-runner needs main" in e for e in rc.parts_compose(a2, ["main", "db"])[1])


def test_the_render_reads_no_route_of_an_off_part_and_no_overlay_gives_it_a_mount(tmp_path):
    a = parts_app(tmp_path, routing=[{"host": "engine", "service": "main", "port": 5678},
                                     {"host": "studio", "service": "db", "port": 3000}])
    cat = catalog(a)
    view = rc.without_off_parts(cat, {"engine": ["db"]})
    assert [r["host"] for r in view["engine"]["routing"]] == ["engine"]
    assert view["engine"]["_parts_off"] == ["db"]
    assert cat["engine"]["routing"][1]["host"] == "studio"            # the catalog itself is not touched
    assert rc.without_off_parts(cat, {}) is cat
    # a contribution aimed at a service of an off part is skipped, as one aimed at a switched-off app is
    cat["engine"]["routing"] = []
    cat["indox"] = {"id": "indox", "contributes": {"volumes": {
        "engine:worker-2": ["./docs:/docs:ro"], "engine:main": ["./docs:/docs:ro"]}}}
    view = rc.without_off_parts(cat, {"engine": ["worker-2", "worker-2-runner"]})
    out = rc.render_routing(view, ["engine", "indox"]) or ""
    assert "  main:\n    volumes:\n    - ./docs:/docs:ro" in out and "worker-2" not in out


def test_a_lane_leaves_out_the_services_of_the_parts_the_office_does_not_run(tmp_path):
    cat = catalog(parts_app(tmp_path))
    assert rc.lane_services(cat, ["engine"], off=["worker-2", "worker-2-runner"]) == ["main", "db"]
    assert rc.parts_off_services(cat, ["engine"], ["engine-worker-2"]) == {"engine": ["worker-2", "worker-2-runner"]}


def test_an_off_parts_name_is_answered_by_the_provider_of_the_capability_it_leaves_it_to(tmp_path):
    a = parts_app(tmp_path)
    a["parts"][0]["when_off"] = {"alias": {"host": "engine-db", "capability": "sql"}}
    pd = tmp_path / "platform-base" / "postgres"
    pd.mkdir(parents=True)
    (pd / "docker-compose.yml").write_text(
        "services:\n  db:\n    hostname: supabase-db\n    networks:\n      traefik-network: { aliases: [supabase-db] }\n",
        encoding="utf-8")
    pg = {"id": "postgres", "layer": 1, "compose": "docker-compose.yml", "_dir": pd,
          "capabilities": [{"name": "sql", "endpoint": "postgres://supabase-db:5432"}]}
    cat = catalog(a, pg)
    text, errs = rc.parts_overlay(cat, ["postgres", "engine"], ["engine-worker-2"])
    assert errs == []
    import yaml
    assert yaml.safe_load(text) == {"services": {"db": {"networks": {"traefik-network": {
        "aliases": ["engine-db", "supabase-db"]}}}}}
    # the part on: no overlay at all, so every other office keeps a byte-identical -f list
    assert rc.parts_overlay(cat, ["postgres", "engine"], []) == ("", [])
    # no provider runs: refused by name, never an alias nobody answers
    assert "this office runs 0 (none)" in rc.parts_overlay(cat, ["engine"], ["engine-worker-2"])[1][0]


ANSWERS = {"answers": {"service": "main", "for": "hooks", "env": {"MODE": "regular", "LIMIT": "${N:-8}"}}}
ANSWERS_COMPOSE = PARTS_COMPOSE.replace("  db:   # its own database\n", """  hooks:
    image: engine:1
    labels:
    - traefik.enable=true
    - traefik.http.services.hooks.loadbalancer.server.port=5678
    - traefik.http.routers.hooks.rule=Host(`${H}`) && (PathPrefix(`/webhook/`) || PathPrefix(`/webhook-waiting/`) || PathPrefix(`/form/`))
    - traefik.http.routers.hooks.tls=true
  db:   # its own database
""")


def test_a_kept_service_answers_for_the_part_it_does_the_work_of(tmp_path):
    """DGO-4038: n8n's queue off, n8n runs the executions itself — with the env that says so, under the receiver's name
    and with the receiver's own routes, so INDOX, Meet and a webhook from outside keep the address they call."""
    import yaml
    a = parts_app(tmp_path, compose=ANSWERS_COMPOSE)
    a["parts"].append({"id": "engine-queue", "services": ["hooks"], "title": {"he": "x", "en": "x"}, "when_off": ANSWERS})
    text, errs = rc.parts_overlay(catalog(a), ["engine"], ["engine-queue"])
    assert errs == []
    main = yaml.safe_load(text)["services"]["main"]
    assert main["environment"] == {"MODE": "regular", "LIMIT": "${N:-8}"}
    assert main["networks"] == {"traefik-network": {"aliases": ["hooks"]}}
    # its routes, whole and as text; never the label that says whether the container is served at all
    assert main["labels"] == {
        "traefik.http.services.hooks.loadbalancer.server.port": "5678", "traefik.http.routers.hooks.tls": "true",
        "traefik.http.routers.hooks.rule":
            "Host(`${H}`) && (PathPrefix(`/webhook/`) || PathPrefix(`/webhook-waiting/`) || PathPrefix(`/form/`))"}
    # the part on: nothing is written, the kept service is as its own file has it
    assert rc.parts_overlay(catalog(a), ["engine"], []) == ("", [])


def test_validate_says_what_answers_gets_wrong(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "SCHEMA", HERE.parent / "schema" / "app.schema.json")

    def said(when):
        a = parts_app(tmp_path, compose=ANSWERS_COMPOSE, title={"he": "x", "en": "x"}, kind="service")
        a["parts"].append({"id": "engine-queue", "services": ["hooks"], "title": {"he": "x", "en": "x"},
                           "when_off": {"answers": when}})
        return [e for e in rc.validate(catalog(a))[0] if "answers" in e]

    assert said(ANSWERS["answers"]) == []
    assert "engine: parts[%d] when_off.answers names 'worker-2' — not a service engine runs whatever its parts are" \
        % (len(parts_app(tmp_path)["parts"])) in said({"service": "worker-2", "for": "hooks"})
    assert any("is for 'main', which is not a service of the part" in e for e in said({"service": "main", "for": "main"}))
    assert any("when_off.answers env MODE is not text" in e
               for e in said({"service": "main", "for": "hooks", "env": {"MODE": 1}}))


def test_an_app_added_later_starts_at_its_smallest(tmp_path, gen, monkeypatch):
    """DGO-4038: an office whose state has no line for n8n's parts, adding n8n today, starts it as a new office does;
    one whose previous compile ran them keeps them, and so does one with no previous compile to ask."""
    cat = catalog(parts_app(tmp_path))
    ids = ["engine-worker-2", "engine-speech"]
    default = tmp_path / "default.yaml"
    default.write_text("apps:\n" + "".join(f"  {i}: {{ enabled: false }}\n" for i in ids), encoding="utf-8")
    monkeypatch.setattr(rc, "DEFAULT_STATE", default)
    st = {"apps": {"engine": {"state": "enabled", "by": "user"}}}

    def off(ran):
        gen.mkdir(exist_ok=True)
        (gen / "resolved.json").write_text(json.dumps({"order": ran, "migrated": ran}), encoding="utf-8")
        return rc.running_parts(cat, st, ["engine"])[1]

    assert rc.running_parts(cat, st, ["engine"])[1] == []     # nothing was compiled here before
    assert off(["other"]) == ids                              # the engine is new here
    assert off(["engine"]) == []                              # it ran them: kept
    (gen / "parts.off").write_text("\n".join(ids) + "\n", encoding="utf-8")
    assert off(["engine"]) == ids                             # new here one compile ago: the next one agrees
    st["apps"]["engine-worker-2"] = {"state": "enabled", "by": "cli"}
    assert off(["engine"]) == ["engine-speech"]               # the office's own word wins
    default.unlink()
    assert off(["engine"]) == []                              # no product default to read: as before


def test_n8n_starts_as_one_process_and_the_queue_is_a_setting(monkeypatch):
    """The product's own declaration (DGO-4038): a new office runs neither the queue nor a second worker, n8n runs in
    regular mode there under the receiver's name — and a second worker without the queue is refused, not idle."""
    import yaml
    monkeypatch.setattr(rc, "REPO", HERE.parents[1])          # the product's files, not the case's empty folder
    for f in ("platform.state.default.yaml", "platform.state.core.yaml"):
        apps = yaml.safe_load((rc.REPO / f).read_text(encoding="utf-8"))["apps"]
        assert [apps[k]["enabled"] for k in ("n8n-queue", "n8n-worker-2")] == [False, False], f
    cat = rc.load_catalog()
    kept = "n8n n8n-task-runners".split()
    off = rc.parts_off_services(cat, ["n8n"], ["n8n-queue", "n8n-worker-2", "n8n-postgres"])["n8n"]
    assert [s for s in rc.compose_services(cat["n8n"]) if s not in off] == kept
    assert rc.parts_compose(cat["n8n"], off)[1] == []
    main = yaml.safe_load(rc.parts_overlay(cat, ["n8n"], ["n8n-queue"])[0])["services"]["n8n"]
    assert main["environment"]["EXECUTIONS_MODE"] == "regular"
    assert main["networks"]["traefik-network"]["aliases"] == ["n8n-webhook"]
    assert {k for k in main["labels"] if k.endswith(".rule")} == {
        f"traefik.http.routers.n8n-hooks-{k}.rule" for k in ("local", "http", "https")}
    alone = rc.parts_off_services(cat, ["n8n"], ["n8n-queue"])["n8n"]
    assert any("n8n-worker-2 needs n8n-worker-1" in e for e in rc.parts_compose(cat["n8n"], alone)[1])


def test_validate_says_what_a_part_gets_wrong(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "SCHEMA", HERE.parent / "schema" / "app.schema.json")
    good = parts_app(tmp_path, title={"he": "x", "en": "x"}, kind="service")
    errs, _ = rc.validate(catalog(good))
    assert not [e for e in errs if "part" in e], errs
    bad = parts_app(tmp_path, title={"he": "x", "en": "x"}, kind="service")
    bad["parts"] = [
        {"id": "engine", "services": ["nope", "main"], "title": {"he": "x", "en": "x"}, "extra": 1},
        {"id": "Off", "services": [], "title": {"he": "x", "en": "x"}, "serves": ["nothing"],
         "when_off": {"alias": {"host": "x", "capability": "kv"}}},
        {"id": "engine-x", "services": ["main"], "title": {"he": "x", "en": "x"}, "stores": ["data/engine/db"]},
    ]
    errs, _ = rc.validate(catalog(bad))
    want = ["engine: parts[0] has the key 'extra', which a part does not have",
            "engine: parts[0] names the service 'nope', which engine's compose does not declare",
            "engine: parts[1] id 'Off' is not an id the state can name (a-z, 0-9, -)",
            "engine: parts[1] names no service — a part is the services it leaves out",
            "engine: parts[1] serves 'nothing', which engine does not provide",
            "engine: parts[1] when_off.alias leaves its name to 'kv', which engine does not require",
            "engine: the service 'main' is in two parts (parts[0] and parts[2])",
            "engine: parts[2] stores 'data/engine/db', which engine's data.paths does not list — a part's store is "
            "one of its app's own",
            "part conflict: 'engine' is a part of engine and an app's id — platform.state.yaml names both the same way"]
    for w in want:
        assert w in errs, (w, errs)


def test_a_retired_app_id_reads_as_the_app_it_folded_into(tmp_path, monkeypatch, capsys):
    """DGO-2629: `openmontage` folded into kolnoa, and the public 0.3.x shipped it. A state that still names it is
    read as kolnoa, with its disposition, and says which hook writes the file so; once kolnoa's migrate has written
    both lines (kolnoa enabled, the old one archived) each is read as written."""
    path = tmp_path / "platform.state.yaml"
    monkeypatch.setattr(rc, "STATE", path)
    path.write_text("schema_version: 1\napps:\n  openmontage: { state: enabled, by: cli }\n", encoding="utf-8")
    apps = rc.load_state()["apps"]
    assert "openmontage" not in apps and apps["kolnoa"] == {"state": "enabled", "by": "cli"}
    assert "legacy app id 'openmontage' is 'kolnoa' now — run apps/kolnoa/hooks/migrate" in capsys.readouterr().err
    path.write_text("schema_version: 1\napps:\n  openmontage: { state: archived, by: migration }\n"
                    "  kolnoa: { state: enabled, by: migration }\n", encoding="utf-8")
    apps = rc.load_state()["apps"]
    assert (apps["kolnoa"]["state"], apps["openmontage"]["state"]) == ("enabled", "archived")


def test_an_office_whose_agent_was_bina_ds_runs_azaria(tmp_path, monkeypatch, capsys):
    """DGO-4070: the agent's names moved to azaria (611b4e50b) and v0.4.5 took that to offices whose state says bina-ds
    alone: both ran, on one host port. Such a state is read as azaria, on or off as it was; one that names both is read
    as written; and the product's own default names azaria."""
    path = tmp_path / "platform.state.yaml"
    monkeypatch.setattr(rc, "STATE", path)

    def on(body):
        path.write_text("schema_version: 1\napps:\n" + body, encoding="utf-8")
        apps = rc.load_state()["apps"]
        return sorted(a for a, e in apps.items() if rc.disposition(e) == "enabled"), capsys.readouterr().err

    apps, said = on("  bina-ds: { state: enabled, by: cli }\n")
    assert apps == ["azaria"] and "run apps/azaria/hooks/migrate" in said
    assert on("  bina-ds: { enabled: true }\n")[0] == ["azaria"]
    assert on("  bina-ds: { enabled: false }\n")[0] == []
    assert on("  bina-ds: { state: disabled, by: cli }\n  azaria: { state: enabled, by: user }\n") == (["azaria"], "")
    assert on("  bina-ds: { state: enabled }\n  azaria: { state: enabled }\n") == (["azaria", "bina-ds"], "")
    default = rc.yaml.safe_load((HERE.parents[1] / "platform.state.default.yaml").read_text(encoding="utf-8"))["apps"]
    assert rc.disposition(default["azaria"]) == "enabled" and "bina-ds" not in default


def test_a_rename_waits_for_the_new_app(tmp_path, monkeypatch):
    """DGO-4070: a take of chosen apps lands the core first and each app after it. In between, the checkout has bina-ds
    and no azaria: the office runs the one it has."""
    state = tmp_path / "platform.state.yaml"
    state.write_text("schema_version: 1\napps:\n  bina-ds: { state: enabled }\n", encoding="utf-8")
    monkeypatch.setattr(rc, "STATE", state)
    monkeypatch.setattr(rc, "CATALOG_ROOTS", {tmp_path / "apps": (3,)})
    for aid, want in (("bina-ds", ["bina-ds"]), ("azaria", ["azaria"])):
        (tmp_path / "apps" / aid).mkdir(parents=True)
        (tmp_path / "apps" / aid / "app.json").write_text("{}", encoding="utf-8")
        assert list(rc.load_state()["apps"]) == want


def test_a_switch_of_a_renamed_app_moves_its_line(tmp_path, monkeypatch):
    """DGO-4070: the state names the app by the id it had. A switch — the console's, or the migration's — is ONE write:
    the app under its own id, with the entry's other keys, and the old id off. A second line beside the first left both
    named, and both on."""
    path = tmp_path / "platform.state.yaml"
    monkeypatch.setattr(rc, "STATE", path)
    monkeypatch.setattr(rc, "missing_host_devices", lambda aid: [])
    path.write_text("schema_version: 1\napps:\n  drive: { state: enabled, by: user }\n"
                    "  bina-ds:          { state: enabled, by: cli, workflows: here }   # added by cli\n"
                    "  mail: { enabled: true }\n", encoding="utf-8")
    assert rc.set_disposition("azaria", "enabled", by="migration") is True
    assert path.read_text(encoding="utf-8") == (
        "schema_version: 1\napps:\n  drive: { state: enabled, by: user }\n"
        "  azaria:           { state: enabled, by: migration, workflows: here }   # added by cli\n"
        "  bina-ds:          { state: disabled, by: migration }   # azaria now\n"
        "  mail: { enabled: true }\n")
    assert rc.set_disposition("azaria", "disabled", by="user") is True
    apps = rc.load_state()["apps"]
    assert (apps["azaria"]["state"], apps["bina-ds"]["state"], apps["drive"]["state"]) == ("disabled", "disabled", "enabled")
    path.write_text("schema_version: 1\napps:\n\n    bina-ds: { enabled: true }\n    mail: { enabled: true }\n", encoding="utf-8")
    rc.set_disposition("azaria", "enabled", by="user")                       # the file's own indent
    assert sorted(a for a, e in rc.load_state()["apps"].items() if rc.disposition(e) == "enabled") == ["azaria", "mail"]
    path.write_text("schema_version: 1\napps:\n  bina-ds:\n    state: enabled\n", encoding="utf-8")
    with pytest.raises(ValueError, match="by its old id bina-ds"):
        rc.set_disposition("azaria", "enabled", by="user", create=True)      # a form this writer does not edit: refused, never both on
    path.write_text("schema_version: 1\napps:\n  bina-ds: { enabled: true }", encoding="utf-8")          # the file's last line, with no end
    rc.set_disposition("azaria", "disabled", by="user")
    assert {a: rc.disposition(e) for a, e in rc.load_state()["apps"].items()} == {"azaria": "disabled", "bina-ds": "disabled"}


def test_the_go_twin_renames_the_same_app_ids():
    """packaging/dgo's compiler reads a state file as reconcile.py does: its table of renamed ids is the same one, in
    the same order (the order of the notes, and of the renamed apps in the state it hands on)."""
    src = (HERE.parents[1] / "platform/golib/compiler/state.go").read_text(encoding="utf-8")
    table = re.search(r"var legacyAppIDs = \[\]struct\{ old, now string \}\{(.*)\}\n", src)
    assert table and re.findall(r'\{"([^"]+)", "([^"]+)"\}', table.group(1)) == list(rc.LEGACY_APP_IDS.items())
    parts = re.search(r"var partsBecameApps = \[\]struct\{ part, parent, now string \}\{(.*)\}\n", src)
    assert parts and [(a, (b, c)) for a, b, c in re.findall(r'\{"([^"]+)", "([^"]+)", "([^"]+)"\}', parts.group(1))] \
        == list(rc.PARTS_BECAME_APPS.items())


def test_a_part_that_became_an_app_runs_where_the_part_ran(tmp_path, monkeypatch, capsys):
    """DGO-3808: apitools' part `apitools-asr` is the app hear. An office whose apitools is on and whose state names
    neither ran the transcriber (an unnamed part runs), so it reads as running hear — with apitools' `linked:`, which
    pointed the transcriber's calls at the office that hears. A state that named the part keeps its word; one that
    names hear is read as written; an apitools that is off, or a line nobody can read, brings nothing."""
    path = tmp_path / "platform.state.yaml"
    monkeypatch.setattr(rc, "STATE", path)

    def read(body):
        path.write_text("schema_version: 1\napps:\n" + body, encoding="utf-8")
        return rc.load_state()["apps"]

    apps = read("  apitools: { state: enabled, linked: dell }\n")
    assert apps["hear"] == {"state": "enabled", "by": "migration", "linked": "dell"}
    assert "apitools ran its part 'apitools-asr', which is the app 'hear' now" in capsys.readouterr().err
    apps = read("  apitools: { state: enabled }\n  apitools-asr: { state: disabled, by: cli }\n")
    assert "apitools-asr" not in apps and apps["hear"] == {"state": "disabled", "by": "cli"}
    assert "'apitools-asr' was a part of apitools and is the app 'hear' now" in capsys.readouterr().err
    apps = read("  apitools: { state: enabled }\n  hear: { state: disabled, linked: dell }\n")
    assert apps["hear"] == {"state": "disabled", "linked": "dell"} and not capsys.readouterr().err
    assert "hear" not in read("  apitools: { state: disabled }\n")
    assert "hear" not in read("  apitools: { state: 5 }\n")


def test_resolve_pulls_in_a_part_that_became_an_app_where_the_part_ran():
    """DGO-3808, resolve()'s half (load_state's is above): a part ran wherever its app ran unless the office named it,
    and a part the office named off still ran while an app of the plan used what it serves. So apitools pulled in by
    INDOX brings hear on an office whose state names no hear, and a hear line that is off stays on while Meet uses
    `speech`. Archived stays out, an off line with no user of `speech` stays off, and an office with no apitools never
    ran the part. The Go twin is TestResolvePullsInAPartThatBecameAnApp, with the same cases and sentences."""
    cat = catalog(app("apitools", caps=[cap("ocr")]), app("hear", caps=[cap("speech")]),
                  app("indox", use=[use("ocr")]), app("meet", use=[use("speech", strength="wants")]))
    assert rc.PARTS_BECAME_APPS == {"apitools-asr": ("apitools", "hear")}

    order, diags = rc.resolve(cat, state("indox"))
    assert {"apitools", "hear"} <= set(order)
    assert ("info", "hear: pulled in — its part 'apitools-asr' ran wherever apitools runs, and this office names no "
                    "'hear'") in diags

    order, diags = rc.resolve(cat, {"apps": {"apitools": {"state": "enabled"}, "meet": {"state": "enabled"},
                                             "hear": {"state": "disabled", "by": "cli"}}})
    assert "hear" in order
    assert ("info", "hear: pulled in — meet uses what it serves, as it did as apitools's part 'apitools-asr'") in diags

    order, _ = rc.resolve(cat, {"apps": {"apitools": {"state": "enabled"}, "hear": {"state": "disabled"}}})
    assert "hear" not in order                      # off, and nothing of the plan uses speech
    order, _ = rc.resolve(cat, {"apps": {"apitools": {"state": "enabled"}, "meet": {"state": "enabled"},
                                         "hear": {"state": "archived"}}})
    assert "hear" not in order                      # archived is the office's last word
    order, _ = rc.resolve(cat, state("meet"))
    assert "apitools" not in order and "hear" not in order   # no apitools here: its part never ran


def test_a_capability_door_is_found_by_its_name_while_two_offices_disagree_on_its_app():
    """DGO-3808: `speech` moved from apitools to hear. The HP on the new line calls http://hear:8987; the Dell, still on
    the old one, offers `speech` as apitools'. The call still reaches the Dell's door — by the capability's name, and
    only for a capability: a tile is matched by its app, and a named office is never swapped for another."""
    cat = {"hear": app("hear", caps=[{"name": "speech", "endpoint": "http://hear:8987", "link": True}]),
           "wiki": {**app("wiki"), "routing": [{"host": "wiki", "port": 80,
                    "module": {"alias": "speech", "url": "http://wiki:80"}}]}}
    old_dell = [{"office": "dell", "link_port": 9005, "apps": [],
                 "services": [{"app": "apitools", "alias": "speech", "port": 8987}]}]
    assert rc.link_endpoints(cat, set(), old_dell)["http://hear:8987"] == "http://speech.dell:9005"
    assert rc.link_endpoints(cat, {"hear"}, old_dell, {"hear": {"state": "enabled", "linked": "dell"}}) == {
        "http://hear:8987": "http://speech.dell:9005"}
    assert rc.link_endpoints(cat, set(), old_dell, {"hear": {"state": "disabled", "linked": "dell"}})[
        "http://hear:8987"] == "http://speech.dell:9005"
    # a tile whose alias is a capability's name is not that capability's door
    assert "http://wiki:80" not in rc.link_endpoints(cat, set(), old_dell)
    # the office the line names, and no other
    notes = []
    other = [{**old_dell[0], "office": "macbook"}]
    got = rc.link_endpoints(cat, set(), other, {"hear": {"state": "disabled", "linked": "dell"}}, notes)
    assert "http://hear:8987" not in got and any("dell gives no `speech`" in n for n in notes), notes
