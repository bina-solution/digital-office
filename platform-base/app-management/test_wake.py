"""The waker (DGO-1270; every app since DGO-3573): what app-management answers at a stopped app's address.

The compiler gives an app's routers to this service at priority 1, behind the same sign-in and a header
naming the app (reconcile.on_demand_labels). Held here, over a fake engine: a page request starts the
app's stopped container and gets a Hebrew page that reloads itself; any other request gets the same start
and a JSON 503; an app that is NOT on demand is started too (DGO-3573, msg 5440: «פותחים את זה, זה אמור
להידלק»); nothing is started for an app with no containers here, for one that is switched off here, for one
stopped by hand while its hold lasts, or for a caller that crossed a link; a one-shot job that finished is
not run again; a missing container is said, never built in a request; a running one that fails its probe is
said too; a start under way is not queued behind; a request without the header is the app's own; and an
on-demand app that ended as a stop does is ASLEEP on the apps screen, while one that crashed or was
OOM-killed is not. And the hand's side (DGO-3573): `POST /api/apps/<id>/stop` writes who, why and until when
BEFORE a container stops, and refuses without them, for a core app and across a link; `POST /api/apps/<id>/
wake` names an app by its id, a tile's alias or a service, answers a hold without starting, and ends it only
on `release` with a name; and an ended hold starts the app again.

Run: python -m pytest platform-base/app-management/test_wake.py -q   (or python3 …/test_wake.py)
"""
import importlib.util
import json
import pathlib
import sys
import tempfile
import time
import types

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("appmgmt_wake", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_wake"] = mod
    spec.loader.exec_module(mod)
    return mod


app = _load()
CAD = {"id": "cad", "title": {"he": "מודלים תלת־ממד", "en": "FreeCAD"}, "compose": "docker-compose.yml",
       "routing": [{"host": "cad", "port": 3000, "on_demand": {"idle": "2h"}}]}
PLAIN = {"id": "drive", "title": {"he": "כונן"}, "_root": "apps",
         "routing": [{"host": "drive", "port": 8975, "module": {"alias": "files"}}, {"host": "drive-migrate", "port": 1}]}
CORE = {"id": "console", "_root": "platform-base", "routing": [{"host": "console", "port": 8080}]}
WAKER = {"id": "app-management", "_root": "platform-base", "routing": [{"host": "app-management", "port": 8080}]}
MANIFESTS = (CAD, PLAIN, CORE, WAKER)
TMP = pathlib.Path(tempfile.mkdtemp())
HOLDS = TMP / "holds.json"
COMPILED = TMP / "compose.yml"


class Container:
    def __init__(self, svc, status, health=None, exit_code=None, policy="unless-stopped", up_for=None):
        self.labels, self.status, self.started = {"com.docker.compose.service": svc}, status, 0
        self.name, self.stopped = f"{svc}-1", 0
        began = time.strftime("%Y-%m-%dT%H:%M:%S.0Z", time.gmtime(time.time() - up_for)) if up_for is not None else ""
        self.attrs = {"State": {**({"Health": {"Status": health}} if health else {}), "ExitCode": exit_code,
                                "StartedAt": began},
                      "HostConfig": {"RestartPolicy": {"Name": policy}}}

    def start(self):
        self.started += 1
        self.status = "running"

    def stop(self, timeout=None):
        self.stopped += 1
        self.status = "exited"


def engine(containers, asked=None):
    """A fake docker client over `containers`, answering the service filters the waker asks."""
    return types.SimpleNamespace(containers=types.SimpleNamespace(
        list=lambda all=False, filters=None: ((asked if asked is not None else []).append(filters) or
                                              [c for c in containers if any(
                                                  f"com.docker.compose.service={c.labels['com.docker.compose.service']}" == l
                                                  for l in filters["label"])])))


def faked(containers, enabled=("cad", "drive", "console"), asked=None, made=None):
    """Put the fake engine and manifests in place; returns the function that takes them back."""
    real = (app._manifest, app._load_manifests, app._services_of, app.docker_sdk, app._compose_up, app._disposition,
            app._load_state, app._app_containers, app.HOLDS, app.COMPILED)
    app._WAKE_RECENT.clear()
    app._COMPILED.update(key=None, apps=frozenset())
    client = engine(containers, asked)
    app._manifest = lambda aid: next((m for m in MANIFESTS if m["id"] == aid), None)
    app._load_manifests = lambda: list(MANIFESTS)
    app._services_of = lambda m: [r["host"] for r in m.get("routing") or []]
    app.docker_sdk = types.SimpleNamespace(from_env=lambda timeout=None: client)
    app._compose_up = lambda services: (made if made is not None else []).extend(services)
    app._load_state = lambda: {a: {"state": "enabled"} for a in enabled}
    app._disposition = lambda entry: (entry or {}).get("state") or "disabled"
    app._app_containers = lambda services: [c for c in containers if c.labels["com.docker.compose.service"] in services]
    app.HOLDS, app.COMPILED = str(HOLDS), str(COMPILED)

    def back():
        (app._manifest, app._load_manifests, app._services_of, app.docker_sdk, app._compose_up, app._disposition,
         app._load_state, app._app_containers, app.HOLDS, app.COMPILED) = real
    return back


def wake(headers, containers, path="/", enabled=("cad", "drive")):
    """One request to the waker over a fake engine: (response, the containers, the filters asked, the
    services compose was asked to create)."""
    asked, made = [], []
    back = faked(containers, enabled, asked, made)
    try:
        return app.app.test_client().get(path, headers=headers), containers, asked, made
    finally:
        back()


def hold(aid, until, by="claude@hp-laptop", why="בודק את הזיכרון"):
    HOLDS.write_text(json.dumps({aid: {"by": by, "why": why, "at": int(time.time()) - 60, "until": until}}))


def call(path, body, containers, headers=None, enabled=("cad", "drive", "console")):
    back = faked(containers, enabled)
    try:
        return app.app.test_client().post(path, json=body, headers=headers or {})
    finally:
        back()


def test_a_page_request_starts_the_sleeping_app_and_gets_a_page_that_reloads():
    r, (cad,), asked, made = wake({"X-Dgo-Wake": "cad", "Accept": "text/html,*/*"}, [Container("cad", "exited")])
    page = r.get_data(as_text=True)
    assert r.status_code == 503 and r.headers["Retry-After"] == "4" and "no-store" in r.headers["Cache-Control"]
    assert 'dir="rtl"' in page and "מפעיל את מודלים תלת־ממד" in page and 'http-equiv="refresh" content="4"' in page
    assert cad.started == 1 and made == []
    assert asked and "com.docker.compose.service=cad" in asked[0]["label"]
    assert f"com.docker.compose.project={app.PROJECT}" in asked[0]["label"]   # this office's only


def test_any_other_request_gets_the_same_start_and_a_json_503():
    r, (cad,), _, _ = wake({"X-Dgo-Wake": "cad", "Accept": "application/json"}, [Container("cad", "exited")],
                           path="/websocket")
    assert r.status_code == 503 and r.get_json() == {"waking": "cad", "started": ["cad"], "state": "starting",
                                                     "error": None}
    assert cad.started == 1


def test_a_container_that_is_already_starting_is_not_started_again():
    r, (cad,), _, _ = wake({"X-Dgo-Wake": "cad", "Accept": "text/html"}, [Container("cad", "running", "starting")])
    assert r.status_code == 503 and cad.started == 0 and "ועולה עכשיו" in r.get_data(as_text=True)


def test_a_running_app_that_fails_its_probe_is_said_not_promised():
    r, (cad,), _, _ = wake({"X-Dgo-Wake": "cad", "Accept": "application/json"}, [Container("cad", "running", "unhealthy")])
    assert r.status_code == 503 and r.get_json()["state"] == "unhealthy" and r.headers["Retry-After"] == "30"
    assert cad.started == 0


def test_a_missing_container_is_said_and_never_built_in_a_request():
    r, _, _, made = wake({"X-Dgo-Wake": "cad", "Accept": "text/html"}, [])
    page = r.get_data(as_text=True)
    assert r.status_code == 503 and made == [] and "המכולה שלו חסרה" in page and 'content="30"' in page


def test_an_app_that_is_not_on_demand_is_started_too_and_a_finished_job_is_not_run_again():
    # DGO-3573: this test said the opposite until the owner's msg 5440 — a switched-on app that is stopped starts
    # when it is opened, on demand or not. Its one-shot job (exited 0, restart: no) ended as meant: left alone.
    r, (drive, job), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "text/html"},
                                 [Container("drive", "exited", exit_code=137),
                                  Container("drive-migrate", "exited", exit_code=0, policy="no")])
    page = r.get_data(as_text=True)
    assert r.status_code == 503 and drive.started == 1 and job.started == 0
    assert "מפעיל את כונן" in page and "היה כבוי, ועולה עכשיו" in page and "כשלא השתמשו בו" not in page
    r, _, _, _ = wake({"X-Dgo-Wake": "nope", "Accept": "text/html"}, [])
    assert r.status_code == 404


def test_a_compose_run_left_behind_is_not_the_service_and_is_not_started():
    # measured on the HP 2026-12-17: mydgo-forward-auth-run-dfec20a968c1, `created`, labelled service=forward-auth
    left = Container("drive", "created")
    left.labels["com.docker.compose.oneoff"] = "True"
    r, (_, drive, job), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "application/json"},
                                    [left, Container("drive", "running", "healthy"), Container("drive-migrate", "running")])
    assert r.get_json()["state"] == "running" and left.started == 0 and drive.started == 0


def test_an_app_that_runs_is_said_running_and_nothing_is_started():
    r, (drive, job), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "application/json"},
                                 [Container("drive", "running", "healthy"), Container("drive-migrate", "running")])
    assert r.status_code == 503 and r.get_json()["state"] == "running" and r.headers["Retry-After"] == "2"
    assert drive.started == 0 and job.started == 0


def test_an_app_stopped_by_hand_stays_off_and_its_page_says_who_why_and_until():
    hold("drive", int(time.time()) + 3600)
    try:
        r, (drive, _), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "text/html"},
                                   [Container("drive", "exited", exit_code=143), Container("drive-migrate", "exited")])
    finally:
        HOLDS.unlink()
    page = r.get_data(as_text=True)
    assert r.status_code == 503 and drive.started == 0 and r.headers["Retry-After"] == "60"
    assert "כונן נעצר ביד" in page and "claude@hp-laptop" in page and "בודק את הזיכרון" in page
    assert "יחזור לפעול מעצמו" in page


def test_an_ended_hold_holds_nothing():
    hold("drive", int(time.time()) - 1)
    try:
        r, (drive, _), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "application/json"},
                                   [Container("drive", "exited", exit_code=137), Container("drive-migrate", "running")])
    finally:
        HOLDS.unlink()
    assert r.get_json()["state"] == "starting" and drive.started == 1


def test_api_wake_names_the_app_by_its_id_a_tiles_alias_or_a_service():
    for name in ("drive", "files", "drive-migrate"):
        drive = Container("drive", "exited", exit_code=137)
        r = call(f"/api/apps/{name}/wake", {"by": "console"}, [drive, Container("drive-migrate", "running")])
        assert r.status_code == 200 and r.get_json()["app"] == "drive" and r.get_json()["state"] == "starting", name
        assert drive.started == 1, name
    r = call("/api/apps/nope/wake", {}, [])
    assert r.status_code == 404
    r = call("/api/apps/drive/wake", {}, [Container("drive", "exited")], enabled=("cad",))
    assert r.status_code == 409 and r.get_json()["state"] == "off"
    r = call("/api/apps/drive/wake", {}, [Container("drive", "exited")], headers={"X-DGO-Office": "macbook"})
    assert r.status_code == 403


def test_api_wake_answers_a_hold_and_ends_it_only_on_a_named_release():
    hold("drive", int(time.time()) + 3600)
    try:
        drive = Container("drive", "exited", exit_code=143)
        r = call("/api/apps/files/wake", {"by": "console"}, [drive, Container("drive-migrate", "running")])
        said = r.get_json()
        assert r.status_code == 200 and said["state"] == "held" and drive.started == 0
        assert said["hold"]["by"] == "claude@hp-laptop" and said["hold"]["why"] == "בודק את הזיכרון"
        assert said["hold"]["until_text"] and said["hold"]["at_text"]
        assert call("/api/apps/drive/wake", {"release": True}, [drive]).status_code == 400   # nobody's release
        r = call("/api/apps/drive/wake", {"release": True, "by": "owner"}, [drive, Container("drive-migrate", "running")])
        assert r.get_json()["state"] == "starting" and drive.started == 1
        assert "drive" not in json.loads(HOLDS.read_text())
    finally:
        HOLDS.unlink(missing_ok=True)


def test_api_stop_writes_who_why_and_until_before_a_container_stops():
    seen = []

    class Watched(Container):
        def stop(self, timeout=None):
            seen.append(json.loads(HOLDS.read_text()).get("drive"))
            super().stop(timeout)
    drive, job = Watched("drive", "running"), Container("drive-migrate", "exited", exit_code=0, policy="no")
    try:
        r = call("/api/apps/drive/stop", {"by": "claude@hp-laptop", "why": "בודק את הזיכרון", "for": "30m"}, [drive, job])
        said = r.get_json()
        assert r.status_code == 200 and drive.stopped == 1 and job.stopped == 0 and said["stopped"] == ["drive-1"]
        assert seen and seen[0]["by"] == "claude@hp-laptop" and seen[0]["why"] == "בודק את הזיכרון"
        assert 1790 <= seen[0]["until"] - seen[0]["at"] <= 1800 and said["hold"]["until_text"]
        # …and the next open of its tile leaves it off
        r = call("/api/apps/drive/wake", {"by": "console"}, [drive, job])
        assert r.get_json()["state"] == "held" and drive.started == 0
    finally:
        HOLDS.unlink(missing_ok=True)


def test_api_stop_needs_who_and_why_and_a_while_and_refuses_the_waker_itself_and_a_link():
    drive = Container("drive", "running")
    for body in ({"why": "x"}, {"by": "x"}, {"by": "x", "why": " "}, {"by": "x", "why": "y", "for": "9d"},
                 {"by": "x", "why": "y", "for": "soon"}, {"by": "x", "why": "\n\t"}):
        assert call("/api/apps/drive/stop", body, [drive]).status_code == 400, body
    am = Container("app-management", "running")
    assert call("/api/apps/app-management/stop", {"by": "x", "why": "y"}, [am]).status_code == 409 and am.stopped == 0
    assert call("/api/apps/drive/stop", {"by": "x", "why": "y"}, [drive],
                headers={"X-DGO-Office": "macbook"}).status_code == 403
    assert call("/api/apps/nope/stop", {"by": "x", "why": "y"}, []).status_code == 404
    assert drive.stopped == 0 and not HOLDS.exists()


def test_a_core_app_may_be_held_and_who_and_why_are_one_line():
    # the second reader: data-management for a restore, security for maintenance — each has a tile that would
    # start it again; a hold is what keeps it off. And a newline in who/why would forge a line of the log.
    console = Container("console", "running")
    try:
        r = call("/api/apps/console/stop", {"by": "willy\nFAKE [stop] x", "why": "שחזור\r\nגיבוי"}, [console])
        hold = r.get_json()["hold"]
        assert r.status_code == 200 and console.stopped == 1
        assert hold["by"] == "willy FAKE [stop] x" and hold["why"] == "שחזור גיבוי"
    finally:
        HOLDS.unlink(missing_ok=True)


def test_a_hold_written_while_a_start_waits_is_asked_again_under_the_lock():
    hold("drive", int(time.time()) + 600)
    drive = Container("drive", "exited", exit_code=137)
    back = faked([drive, Container("drive-migrate", "running")])
    try:
        assert app._wake(["drive", "drive-migrate"], aid="drive") == ([], "held") and drive.started == 0
    finally:
        back()
        HOLDS.unlink(missing_ok=True)


def test_starting_means_started_or_still_booting_never_a_running_app_that_does_not_answer():
    # the second reader: a hung app that runs was «מדליק…» for ever. Started a moment ago, it is starting; up for
    # an hour and not answering, it is running — the console says «לא ענה» for that.
    def state(up_for):
        r, _, _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "application/json"},
                          [Container("drive", "running", up_for=up_for), Container("drive-migrate", "running")])
        return r.get_json()["state"]
    assert state(10) == "starting" and state(3600) == "running"


def test_an_app_the_office_compiles_though_its_state_says_off_is_started():
    # n8n on the HP: `disabled` in platform.state.yaml, compiled and run because a plan needs it
    COMPILED.write_text("include:\n- compose.yml\n- apps/drive/docker-compose.yml\n"
                        "- path: .generated/parts/cad.yml\n  project_directory: apps/cad\n")
    try:
        r, (drive, _), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "application/json"},
                                   [Container("drive", "exited", exit_code=137), Container("drive-migrate", "running")],
                                   enabled=())
        assert r.get_json()["state"] == "starting" and drive.started == 1
    finally:
        COMPILED.unlink()


def test_a_disabled_apps_route_answers_a_page_that_says_it_is_off_and_a_call_json():
    r, (drive, _), _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "text/html"},
                               [Container("drive", "exited"), Container("drive-migrate", "exited")], enabled=())
    assert r.status_code == 409 and "כונן כבוי" in r.get_data(as_text=True) and drive.started == 0
    r, _, _, _ = wake({"X-Dgo-Wake": "drive", "Accept": "application/json"}, [Container("drive", "exited")], enabled=())
    assert r.status_code == 409 and r.get_json()["state"] == "off"


def test_an_answer_is_reused_for_a_moment_and_a_stop_forgets_it():
    drive, job = Container("drive", "exited", exit_code=137), Container("drive-migrate", "running")
    back = faked([drive, job])
    try:
        client = app.app.test_client()
        asked = [client.post("/api/apps/files/wake", json={"by": "console"}).get_json()["state"] for _ in range(3)]
        assert asked == ["starting"] * 3 and drive.started == 1            # one evaluation, not three
        client.post("/api/apps/drive/stop", json={"by": "x", "why": "y"})
        assert client.post("/api/apps/files/wake", json={"by": "console"}).get_json()["state"] == "held"
    finally:
        back()
        HOLDS.unlink(missing_ok=True)


def test_a_holds_file_that_is_not_json_is_kept_aside_not_written_over():
    HOLDS.write_text("{not json")
    try:
        r = call("/api/apps/drive/stop", {"by": "x", "why": "y"}, [Container("drive", "running")])
        assert r.status_code == 200 and json.loads(HOLDS.read_text())["drive"]["by"] == "x"
        kept = list(TMP.glob("holds.json.unreadable-*"))
        assert kept and kept[0].read_text() == "{not json"
    finally:
        HOLDS.unlink(missing_ok=True)
        for k in TMP.glob("holds.json.unreadable-*"):
            k.unlink()


def test_an_ended_hold_is_dropped_and_its_app_started_again():
    hold("drive", int(time.time()) - 5)
    drive = Container("drive", "exited", exit_code=143)
    back = faked([drive, Container("drive-migrate", "running")])
    try:
        assert app._holds_due() == ["drive"] and drive.started == 1
        assert json.loads(HOLDS.read_text()) == {}
        assert app._holds_due() == []
    finally:
        back()
        HOLDS.unlink(missing_ok=True)


def test_an_app_switched_off_here_stays_off_whatever_routes_are_still_up():
    r, (cad,), asked, _ = wake({"X-Dgo-Wake": "cad", "Accept": "text/html"}, [Container("cad", "exited")],
                               enabled=("drive",))
    assert r.status_code == 409 and cad.started == 0 and asked == []


def test_a_caller_that_crossed_a_link_starts_nothing_here():
    r, (cad,), asked, _ = wake({"X-Dgo-Wake": "cad", "X-DGO-Office": "macbook", "Accept": "text/html"},
                               [Container("cad", "exited")])
    assert r.status_code == 403 and cad.started == 0 and asked == []


def test_a_start_under_way_is_answered_not_queued_behind():
    app._WAKE_LOCK.acquire()
    try:
        r, (cad,), _, _ = wake({"X-Dgo-Wake": "cad", "Accept": "text/html"}, [Container("cad", "exited")])
    finally:
        app._WAKE_LOCK.release()
    assert r.status_code == 503 and cad.started == 0


def test_a_request_without_the_header_is_the_apps_own():
    r, _, asked, _ = wake({}, [Container("cad", "exited")], path="/healthz")
    assert r.status_code == 200 and asked == []


def test_an_on_demand_app_that_ended_as_a_stop_does_is_asleep_and_one_that_crashed_is_not():
    row = lambda code, oom=False: {"cad": {"status": "exited", "exit_code": code, "oom": oom}}  # noqa: E731
    for code in (0, 137, 143):
        assert app._asleep(["cad"], row(code), CAD), code
    assert not app._asleep(["cad"], row(1), CAD)                       # it crashed
    assert not app._asleep(["cad"], row(137, oom=True), CAD)           # the kernel killed it
    assert not app._asleep(["cad"], row(0), PLAIN)                     # not on demand: stopped is stopped
    assert not app._asleep(["cad"], {}, CAD)                           # no container at all
    asleep = {"state": "asleep", "running": 0, "total": 1, "health": "none", "present": 1}
    conds = {c["type"]: c for c in app._conditions("cad", asleep, "enabled", 1, [], [], None)}
    assert conds["Started"]["reason"] == "Asleep" and conds["Ready"]["status"] == "True"
    fell = {"state": "stopped", "running": 0, "total": 1, "health": "none", "present": 1}
    conds = {c["type"]: c for c in app._conditions("drive", fell, "enabled", 1, [], [], None)}
    assert conds["Ready"]["status"] == "False" and conds["Started"]["reason"] == "NoContainersRunning"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:                            # noqa: BLE001 — report every test
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
