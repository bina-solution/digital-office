#!/usr/bin/env python3
"""app-management — the platform control plane (layer 1).

Stage 1: the catalog + live status. Reads every app.json manifest and platform.state.yaml straight
from the mounted repo (the manifests ARE the source of truth — no need to re-run the compiler just
to list apps), and joins that with live container state from the docker socket.

Later stages add enable / disable / uninstall with real apply. The lifecycle LOGIC lives here — the
platform's app-management surface is one app, not scattered across dgo and the console.
"""
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # Hebrew titles; cp1255 default on Windows crashes

import glob
import importlib.util
import json
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import yaml
from flask import Flask, Response, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # its own modules, however it is loaded
import admission  # noqa: E402
import english  # noqa: E402
import signed_act  # noqa: E402

try:
    import docker as docker_sdk
except Exception:  # pragma: no cover - the SDK is always installed, but never crash the catalog
    docker_sdk = None

REPO = os.getenv("REPO_DIR", "/repo")


#: .env is read once, until it changes: one catalog asks for 193 values, and each read the whole file again — 0.6 s of
#: every answer on vps1, whose share of a core is 0.29 (DGO-2989). A file written in the last seconds is never kept:
#: a second write in the same tick of the clock, of the same length («give» → «warn»), would leave the same key.
_ENV = {"key": None, "values": {}}
_ENV_SETTLED_S = 2.0


def _env_file() -> dict:
    """{name: value} of the deployment's .env, the first line of a name being its value; {} when it cannot be read."""
    path = os.path.join(REPO, ".env")
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size, st.st_ino)
        if _ENV["key"] != key:
            values = {}
            with open(path, encoding="utf-8") as f:
                for line in f:
                    name, eq, v = line.strip().partition("=")
                    if eq:
                        values.setdefault(name, v.strip().strip('"').strip("'"))
            settled = time.time() - st.st_mtime > _ENV_SETTLED_S
            _ENV.update(key=key if settled else None, values=values)
            return values
        return _ENV["values"]
    except OSError:
        return {}


def _repo_env(name: str, _depth: int = 0) -> str:
    """One value out of the deployment's .env (the container mounts the repo; it has no copy of the
    env itself), with `${OTHER}` references expanded the way compose expands them — the production
    file spells DEPLOYMENT_DOMAIN as `${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN}`. Empty when absent or
    blank — never a guess."""
    v = (os.environ.get(name) or "").strip()
    if not v:
        v = _env_file().get(name, "")
    if "${" in v and _depth < 5:
        import re as _re
        v = _re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}",
                    lambda m: _repo_env(m.group(1), _depth + 1) or (m.group(2) or ""), v)
    return v.strip()


def _is_localhost(v: str) -> bool:
    """True for a bare host / URL whose HOSTNAME is localhost or a *.localhost twin. The hostname
    alone decides — a value may carry the edge's host port (`n8n.localhost:8080` on the macOS
    engine, where an unprivileged process cannot bind :80), and `.localhost:8080` does not end
    with `.localhost`."""
    h = re.sub(r"^https?://", "", v).split("/", 1)[0].rsplit(":", 1)[0].lower()
    return h == "localhost" or h.endswith(".localhost")


def _public_origin(app_id: str, host: str, base_url_env: str | None) -> str:
    """Where an app's UI is reachable from the operator's browser.

    One owner for the public host: the same `<APP>_BASE_URL` variable reconcile renders into every
    emitted `Host()` rule (reconcile.base_url_env) — so the tile opens exactly the host traefik
    routes. Order: the routing entry's own `sso.base_url_env` → `<APP>_BASE_URL` → `<host>.<DEPLOYMENT_DOMAIN>`
    → `<host>.localhost`. https for any real domain; http only for localhost twins.

    [2026-09-17] Apps > n8n opened `http://n8n.localhost` — refused. n8n declares no
    `sso.base_url_env` (auth: none), so this fell straight to the `.localhost` guess and dropped
    the :8080 the macOS engine's edge lives on, although `.env` said `N8N_BASE_URL=n8n.localhost:8080`
    all along. The apps that DID declare one fared no better: `.localhost:8080` failed the
    `.endswith('.localhost')` test and came back as https://."""
    v = ""
    for name in (base_url_env, _base_url_env(app_id)):
        v = _repo_env(name) if name else ""
        if v:
            break
    if v:
        if not v.startswith(("http://", "https://")):
            v = ("http://" if _is_localhost(v) else "https://") + v
        return v.rstrip("/")
    dom = _repo_env("DEPLOYMENT_DOMAIN") or _repo_env("COMPANY_BASE_DOMAIN")
    if dom and dom != "localhost":
        return f"https://{host}.{dom}"
    return f"http://{host}.localhost"
PROJECT = os.getenv("COMPOSE_PROJECT", "digital-office")
STATE = os.path.join(REPO, "platform.state.yaml")
RECONCILE = os.path.join(REPO, "platform", "manager", "reconcile.py")
# apps/ holds layer 3 (installable); platform-base/ holds layers 1-2 (core, protected); instances/ holds an
# app's further copies (DGO-1920), generated from platform.state.yaml `app_instances:` by instances.py.
ROOTS = {"apps": 3, "platform-base": 12, "instances": 3}
INSTANCES = os.path.join(REPO, "platform", "manager", "instances.py")
# One lifecycle op at a time: edits to platform.state.yaml + a reconcile render + the container
# apply must not interleave, or two clicks could corrupt the state file or race the compile.
_LIFECYCLE = threading.Lock()
# …and one bring-up of an app's containers at a time, per app (DGO-1496): a provider brought up for one
# enable runs outside _LIFECYCLE, so a second enable that needs it, or that provider's own enable, would
# otherwise run its hooks and its `up` at the same moment. Taken BEFORE _LIFECYCLE wherever both are taken,
# never the other way round.
_APP_LOCKS = {}
_APP_LOCKS_GUARD = threading.Lock()


def _app_lock(aid):
    with _APP_LOCKS_GUARD:
        return _APP_LOCKS.setdefault(aid, threading.Lock())

# The catalog/install machinery is layer-1 MECHANISM and lives with the compiler, so the CLI
# (`dgo app install`) and this control plane run the same code — not two implementations of
# "install an app" that drift.
sys.path.insert(0, os.path.join(REPO, "platform", "manager"))
# ONE parser of a disposition. This module used to carry THREE inline copies (_dispo_of, the
# _catalog loop, and reconcile_once), and they disagreed with the compiler's `disposition()` on the
# shapes that matter:
#
#   entry                     reconcile (what RUNS)   app.py (what the UI SHOWED)
#   app absent from state     disabled                 ENABLED
#   {} (present, empty)       disabled                 ENABLED
#
# enabled_ids() only iterates apps present in state, so an app the compiler will never start was
# displayed as enabled in the apps screen — the control plane disagreeing with the thing it controls.
# reconcile is authoritative because it is what brings containers up.
#
# Imported in the same guarded block as the rest: a broken import must degrade the store, never kill
# the catalog screen. There is deliberately NO local fallback parser — a fallback is how the second
# copy got here in the first place.
try:
    import appinstall
    import catalog as catalog_mod
    import reconcile as reconcile_mod
    from reconcile import disposition as _disposition
    from reconcile import base_url_env as _base_url_env
except Exception as _e:
    appinstall = catalog_mod = reconcile_mod = None
    _CATALOG_IMPORT_ERROR = str(_e)

    def _disposition(_entry):
        raise RuntimeError(f"reconcile.disposition unavailable: {_CATALOG_IMPORT_ERROR}")

    def _base_url_env(app_id):
        # the same one-line convention as reconcile.base_url_env; a launch URL must not die with
        # the catalog import
        return app_id.upper().replace("-", "_") + "_BASE_URL"
else:
    _CATALOG_IMPORT_ERROR = None

# «מכולות» (DGO-1723): an app an office runs unless its state says otherwise — reconcile's rule, read from it. On
# its own: this file comes from the image and reconcile.py from the office's checkout, and a checkout older than
# the image has no such name — which must cost this one rule, never the whole catalog above.
try:
    from reconcile import ON_UNLESS_SAID as _ON_UNLESS_SAID
except Exception:
    _ON_UNLESS_SAID = ()

class _InOfficeWords(DefaultJSONProvider):
    """Every JSON answer, its sentences in the office's language (english.py, DGO-3868)."""

    def response(self, *args, **kwargs):
        return super().response(english.answer(self._prepare_response_obj(args, kwargs)))


app = Flask(__name__, static_folder="static")
app.json = _InOfficeWords(app)

_SENTRY_DSN = os.getenv("SENTRY_DSN")
if _SENTRY_DSN:
    try:
        import sentry_sdk
        sentry_sdk.init(dsn=_SENTRY_DSN, traces_sample_rate=0.0)
    except Exception:
        pass


# ── manifests + state ─────────────────────────────────────────────────────────

def _load_manifests():
    """Every app.json under apps/ and platform-base/, tagged with its root + dir."""
    out = []
    for root in ROOTS:
        for path in sorted(glob.glob(os.path.join(REPO, root, "*", "app.json"))):
            try:
                m = json.load(open(path, encoding="utf-8"))
            except Exception as e:
                out.append({"id": os.path.basename(os.path.dirname(path)), "_broken": str(e),
                            "_root": root, "_dir": os.path.dirname(path)})
                continue
            m["_root"] = root
            m["_dir"] = os.path.dirname(path)
            out.append(m)
    return out


#: libyaml's loader, in the image already: the state file alone took 0.3-0.4 s of every /api/apps with the pure-Python
#: one, and the screen asks for the catalog twice as it opens (`apps`, `templates`) — 2.1-2.8 s on vps1 (DGO-2989)
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            st = yaml.load(f, Loader=_LOADER) or {}
    except Exception:
        st = {}
    return (st.get("apps") or {})


_INSTANCE_RULE = []   # [the rule] once read, [None] when it cannot be


def _instances_ok(m):
    """Whether the office may add a copy of this app (DGO-1920): instances.refusal, the ONE rule (the manifest's
    word and its compose file's), read from the compiler's folder once — never a second copy of it here. False
    when it cannot be read."""
    if not _INSTANCE_RULE:
        try:
            sys.path.insert(0, os.path.join(REPO, "platform", "manager"))
            import instances as _instances
            _INSTANCE_RULE.append(_instances.refusal)
        except Exception:
            _INSTANCE_RULE.append(None)
    rule = _INSTANCE_RULE[0]
    try:
        return bool(rule) and rule(m) == ""
    except Exception:
        return False


def _instances_why(m):
    """The rule's own sentence for an app that has no copies — '' when it cannot be read."""
    _instances_ok(m)
    rule = _INSTANCE_RULE[0] if _INSTANCE_RULE else None
    try:
        return rule(m) if rule else ""
    except Exception:
        return ""


#: What a compose file declares is read ONCE, until the file changes. One /api/apps answer asked for
#: every app's services twice (the dependency pass, then the listing) and each time parsed the whole
#: file with the pure-Python YAML loader: 38 files, 370 KB, 2.9 s of every answer on the HP office
#: (measured 2026-10-09) — for a list of names that changes when somebody edits a compose file. The
#: apps screen asks every 5 s and its answers took 5 to 13: the screen stood as six grey cards.
_SERVICES = {}     # compose path -> ((mtime_ns, size), [service names])


def _services_of(manifest):
    """Service names an app declares in its compose (so we can find its containers).

    A manifest may legitimately declare no compose (e.g. a UI-only pseudo app) — `compose` is then
    absent or null, and the app simply has no containers of its own.
    """
    fname = manifest.get("compose")
    if not fname:
        return []
    path = os.path.join(manifest.get("_dir") or REPO, fname)
    try:
        st = os.stat(path)
        seen = _SERVICES.get(path)
        if not seen or seen[0] != (st.st_mtime_ns, st.st_size):
            with open(path, encoding="utf-8") as f:
                doc = yaml.safe_load(f) or {}
            seen = _SERVICES[path] = ((st.st_mtime_ns, st.st_size), list((doc.get("services") or {}).keys()))
        # the caller's own list, and only what this office compiles: a service of a part it does not run is in no
        # compose project here, and `scripts/dc up` naming one refuses every service it is given (DGO-2542)
        off = _off_part_services(manifest)
        return [s for s in seen[1] if s not in off]
    except Exception:
        return []


_PARTS_OFF = {}    # .generated/parts.off -> ((mtime_ns, size), {part id})


def _off_part_services(manifest) -> set:
    """The services of the app's PARTS this office does not run (DGO-2542): the compiler lists those parts in
    .generated/parts.off; none listed (or no file) is every part running."""
    path = os.path.join(REPO, ".generated", "parts.off")
    try:
        st = os.stat(path)
        seen = _PARTS_OFF.get(path)
        if not seen or seen[0] != (st.st_mtime_ns, st.st_size):
            with open(path, encoding="utf-8") as f:
                seen = _PARTS_OFF[path] = ((st.st_mtime_ns, st.st_size), set(f.read().split()))
        off = seen[1]
    except OSError:
        return set()
    return {s for p in (manifest.get("parts") or []) if isinstance(p, dict) and p.get("id") in off
            for s in (p.get("services") or []) if isinstance(s, str)}


def _not_taken_over(part) -> str:
    """Why an off part's containers must not stop yet, or "". A part may say which service of its app does its work
    where it is off, and the env that tells it to (`when_off.answers`, DGO-4038: n8n, with its queue off). While that
    service still runs without the env — the choice compiled, not yet applied — it hands its work to the very
    containers this would stop, and n8n would take every automation and run none."""
    when = part.get("when_off")
    ans = when.get("answers") if isinstance(when, dict) else None
    if not isinstance(ans, dict) or docker_sdk is None:
        return ""
    want = {f"{k}={v}" for k, v in (ans.get("env") or {}).items() if isinstance(v, str) and "${" not in v}
    try:
        for c in _app_containers([ans.get("service")]):
            if c.status in ("running", "restarting") and not want <= set(c.attrs["Config"]["Env"] or []):
                return (f"{part.get('id')} is off and still runs: {c.name} has not taken its work over yet — "
                        f"`dgo apps disable {part.get('id')}` does it in order")
    except Exception as e:
        return f"{part.get('id')} keeps running: whether {ans.get('service')} took its work over could not be read: {e}"
    return ""


def _stop_off_parts(acted):
    """Stop the running containers of every PART this office does not run now (.generated/parts.off, DGO-2542). A part
    goes off with another app too — Meet switched off takes apitools' speech engine with it — and its services are in
    no compose project any more, so a container of one still running is an orphan. Each stopped one is added to
    `acted`; what could not be stopped is returned (a part's leftover never fails the change that made it one)."""
    path = os.path.join(REPO, ".generated", "parts.off")
    try:
        with open(path, encoding="utf-8") as f:
            off = set(f.read().split())
    except OSError:
        return []
    if not off:
        return []
    svcs, errs = [], []
    for m in _load_manifests():
        for p in (m.get("parts") or []):
            if not isinstance(p, dict) or p.get("id") not in off:
                continue
            late = _not_taken_over(p)
            if late:
                errs.append(late)
            else:
                svcs += [s for s in (p.get("services") or []) if isinstance(s, str)]
    try:
        found = _app_containers(svcs) if svcs and docker_sdk is not None else []
    except Exception as e:                     # the engine not answering is no reason to fail the change itself
        return [f"the containers of the parts this office does not run could not be listed: {e}"]
    for c in found:
        if c.status != "running":
            continue
        try:
            c.stop(timeout=20); acted.append(c.name)
        except Exception as e:
            errs.append(f"docker stop {c.name}: {e}")
    return errs


def _compiled_compose(m):
    """The compose file this office compiles for an app: the copy without the parts it does not run
    (.generated/parts/<app>.yml, DGO-2542) when there is one, else the app's own. What an app asks of the machine and
    of .env is read from it, so a part this office does not run is neither memory to find nor a key to make; an app
    not compiled yet is read whole, which asks for more, never less."""
    copy = os.path.join(REPO, ".generated", "parts", f"{m.get('id')}.yml")
    if m.get("parts") and os.path.isfile(copy):
        return copy
    return os.path.join(m.get("_dir") or REPO, m.get("compose") or "")


# ── live container state ────────────────────────────────────────────────────

#: The index is read by every /api/apps call (the screen polls every 5 s, several screens at once),
#: so it is cached briefly and fetched by ONE caller at a time. Measured 2026-09-29 on the 5 GiB
#: macOS engine under swap pressure: the old per-container read (docker-py `containers.list()`
#: without `sparse` = one inspect per container, ~45 of them, 60 s client timeout) took 62–67 s,
#: the console's 40 s proxy gave up with a 502, and the page read the error body as "no apps".
_CIDX_TTL = float(os.getenv("APP_MANAGEMENT_DOCKER_TTL", "4"))
_CIDX_TIMEOUT = int(os.getenv("APP_MANAGEMENT_DOCKER_TIMEOUT", "15"))
_CIDX = {"at": 0.0, "value": None}
_CIDX_LOCK = threading.Lock()
_HEALTH_RE = re.compile(r"\((healthy|unhealthy|health: starting)\)")


def _container_index():
    """{service_name: {status, health, exit_code, restart}} for every container in this project.

    ONE list call (`sparse=True` = the /containers/json answer, no per-container inspect), with the
    health read from the status line ("Up 2 hours (healthy)"). Only containers that are NOT running
    are inspected — they are the few whose exit code and restart policy matter (a finished one-shot
    job is not a dead service, see _app_runtime). A failed read keeps the last good index instead of
    replacing it with nothing: "docker did not answer this time" is not "no containers exist".
    """
    if docker_sdk is None:
        return None
    now = time.time()
    if _CIDX["value"] is not None and now - _CIDX["at"] < _CIDX_TTL:
        return _CIDX["value"]
    if not _CIDX_LOCK.acquire(timeout=_CIDX_TIMEOUT + 5):
        return _CIDX["value"]                       # somebody else is reading; answer with the last
    try:
        if _CIDX["value"] is not None and time.time() - _CIDX["at"] < _CIDX_TTL:
            return _CIDX["value"]
        client = docker_sdk.from_env(timeout=_CIDX_TIMEOUT)
        idx = {}
        for c in client.containers.list(all=True, sparse=True,
                                        filters={"label": f"com.docker.compose.project={PROJECT}"}):
            a = c.attrs or {}
            labels = a.get("Labels") or {}
            svc = labels.get("com.docker.compose.service")
            if not svc:
                continue
            status = a.get("State") or ""                # running | exited | created | restarting …
            m = _HEALTH_RE.search(a.get("Status") or "")
            health = {"healthy": "healthy", "unhealthy": "unhealthy",
                      "health: starting": "starting"}.get(m.group(1)) if m else None
            exit_code, policy, oom = None, "", False
            if status != "running":
                try:
                    full = client.api.inspect_container(a.get("Id"))
                    exit_code = (full.get("State") or {}).get("ExitCode")
                    oom = bool((full.get("State") or {}).get("OOMKilled"))
                    policy = ((full.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name", "")
                except Exception:
                    pass
            idx[svc] = {"status": status, "health": health, "exit_code": exit_code,
                        "restart": policy, "oom": oom}
        _CIDX.update(at=time.time(), value=idx)
        return idx
    except Exception:
        return _CIDX["value"]
    finally:
        _CIDX_LOCK.release()


# ── conditions: health as a set of claims, not one boolean ─────────────────────
# `health` collapsed everything into one word, so "the probe has not run yet", "a dependency is
# down" and "this app is broken" were indistinguishable — and a caller could not tell whether what
# it was reading reflected its own last edit.
#
# Kubernetes' shape solves all three and is worth copying exactly:
#   type    an open set, so a new condition is additive and old readers ignore it
#   status  True / False / **Unknown** — "not yet determined" is expressible, and the API
#           convention is explicit that a missing condition means Unknown, never False
#   reason  a machine-readable CamelCase token; message is for humans
#   observedGeneration  answers "has my change been applied yet" without polling heuristics
#
# The taxonomy on top is Home Assistant's, and it is the part that matters operationally: most
# systems collapse failure into "error", then either retry forever on an expired credential or
# page someone about a transient blip.
#   NotReady   — transient. Retry quietly. Show it, do not alarm.
#   AuthFailed — a human must re-authorise. Retrying is pointless and hides the problem.
#   Error      — permanent. Stop.
# Six apps here hold OAuth grants that expire; without AuthFailed they would retry forever and
# report healthy-ish while doing nothing.
COND_NOT_READY = "NotReady"
COND_AUTH_FAILED = "AuthFailed"
COND_ERROR = "Error"

# A probe answering 401/403 is not "unhealthy", it is "nobody can fix this by waiting".
_AUTH_STATUSES = (401, 403)


# The credential plane already knows which grants have lapsed; asking it is the only honest way to
# emit AuthFailed. Deriving it from container health would be a guess — a container whose token
# expired is perfectly healthy by every probe it runs.
CONNECTIONS_URL = os.getenv("CONNECTIONS_INTERNAL_URL", "http://connections:8990")
_AUTH_CACHE = {"at": 0.0, "by_service": {}}
_AUTH_TTL = 20.0        # the catalog polls every 5s; re-asking that often would be rude and useless


def _auth_blockers():
    """{service: [connection titles]} for required credentials that a human must go re-authorise.

    Only `missing`/`needs_action` on a REQUIRED connection counts. An optional one that is unset is
    a choice, not a fault, and reporting it would train the operator to ignore the badge.
    """
    now = time.time()
    if now - _AUTH_CACHE["at"] < _AUTH_TTL:
        return _AUTH_CACHE["by_service"]
    out = {}
    try:
        import urllib.request
        with urllib.request.urlopen(CONNECTIONS_URL + "/api/connections", timeout=3) as r:
            if r.status in _AUTH_STATUSES:
                raise RuntimeError("connections refused us")   # our own creds, not the app's
            rows = (json.loads(r.read().decode("utf-8")) or {}).get("connections") or []
        for row in rows:
            if not row.get("required") or row.get("status") not in ("missing", "needs_action"):
                continue
            label = row.get("title_he") or row.get("title") or row.get("id")
            for svc in (row.get("consumers") or []):
                out.setdefault(svc, [])
                if label not in out[svc]:
                    out[svc].append(label)
    except Exception:
        # connections being down is ITS problem, surfaced on ITS card. It must not turn every other
        # app's Ready condition into a lie, so we simply report no auth blockers.
        out = {}
    _AUTH_CACHE.update(at=now, by_service=out)
    return out


# lastTransitionTime is only meaningful if it marks the moment the STATUS changed — restamping it
# on every poll would make every condition look one second old forever and destroy the one thing it
# is for: knowing how long something has been stuck.
_TRANSITIONS = {}                      # (app_id, cond_type) -> (status, iso_ts, monotonic_ts)

# How long an app may sit not-Ready before we stop calling it "still starting". Deployments that
# never converge are the norm, not the exception, and without a deadline they look like progress
# forever. Same idea as a Deployment's progressDeadlineSeconds; n8n's own migrations take minutes,
# so the default is generous and an app can raise it in its manifest.
DEFAULT_PROGRESS_DEADLINE = 600


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _stamp(aid, cond):
    """Attach lastTransitionTime, holding the previous stamp while the status is unchanged."""
    key = (aid, cond["type"])
    prev = _TRANSITIONS.get(key)
    if prev and prev[0] == cond["status"]:
        cond["lastTransitionTime"], mono = prev[1], prev[2]
    else:
        now = time.time()
        cond["lastTransitionTime"], mono = _iso(now), time.monotonic()
        _TRANSITIONS[key] = (cond["status"], cond["lastTransitionTime"], mono)
    cond["_since"] = time.monotonic() - mono          # seconds in this status; stripped before JSON
    return cond


def _generation():
    """The rendered-config generation these conditions were observed against.

    The compiler archives .generated/generations/NNNN on every render, so the highest number IS the
    current config. Reporting it lets a caller answer "has my edit been applied yet" by comparing,
    instead of polling and guessing — which is the whole point of observedGeneration.
    """
    d = os.path.join(REPO, ".generated", "generations")
    try:
        # ASCII digits only, as the compiler names a generation (reconcile.py _numbered, DGO-632): isdigit() took
        # «²» — int() refused it and every app reported generation 0 — and read «٣» as 3
        ns = [int(x) for x in os.listdir(d) if x.isascii() and x.isdigit()]
        return max(ns) if ns else 0
    except Exception:
        return 0


def _conditions(*a, **kw):
    """The condition list for one app. Order is Resolved -> Installed -> Started -> Ready."""
    out = _build_conditions(*a, **kw)
    for cond in out:
        cond.pop('_since', None)      # bookkeeping for the deadline check, not API
    return out


def _build_conditions(aid, rt, dispo, gen, deps_unmet, auth_missing=(), deadline=None):
    def c(t, status, reason, message=""):
        return _stamp(aid, {"type": t, "status": status, "reason": reason, "message": message,
                            "observedGeneration": gen})

    out = []
    unknown = rt.get("running") is None          # no docker view at all

    # Resolved: the compiler placed this app in the rendered config.
    out.append(c("Resolved", "True", "InCatalog"))

    if dispo == "archived":
        out.append(c("Installed", "True", "Archived", "images removed, data kept"))
        out.append(c("Started", "False", "Archived"))
        out.append(c("Ready", "False", "Archived", "unarchive to run"))
        return out

    installed = bool(rt.get("present")) or dispo == "enabled"
    out.append(c("Installed", "True" if installed else "False",
                 "ContainersPresent" if installed else "NotInstalled"))

    if unknown:
        # Deliberately Unknown rather than False: we could not look, which is not the same as
        # having looked and found nothing.
        out.append(c("Started", "Unknown", "DockerUnavailable"))
        out.append(c("Ready", "Unknown", "DockerUnavailable"))
        return out

    total, running = rt.get("total") or 0, rt.get("running") or 0
    if dispo != "enabled":
        out.append(c("Started", "False", "Disabled", "switched off by the operator"))
        out.append(c("Ready", "False", "Disabled"))
        return out
    if rt.get("state") == "asleep":
        # An on-demand app autoheal stopped after its idle window (DGO-1270): nothing is wrong with it,
        # and opening it starts it — so it is not the amber "0/1 running" of an app that fell.
        out.append(c("Started", "False", "Asleep", "נעצרה כשלא השתמשו בה"))
        out.append(c("Ready", "True", "Asleep", "פתיחה שלה מפעילה אותה"))
        return out

    if total and running == total:
        out.append(c("Started", "True", "AllContainersRunning", f"{running}/{total}"))
    elif running:
        out.append(c("Started", "False", "SomeContainersDown", f"{running}/{total}"))
    else:
        out.append(c("Started", "False", "NoContainersRunning", f"0/{total}"))

    h = rt.get("health")
    # Checked first and unconditionally: an expired grant outranks every other Ready reason,
    # because it is the only one waiting will never resolve. Reporting "starting" over it would
    # send the operator to wait for something that is never coming.
    if auth_missing:
        out.append(c("Ready", "False", COND_AUTH_FAILED,
                     "נדרש חיבור מחדש: " + ", ".join(sorted(auth_missing))))
    elif deps_unmet:
        out.append(c("Ready", "False", COND_NOT_READY,
                     "waiting on " + ", ".join(sorted(deps_unmet))))
    elif h == "starting":
        out.append(c("Ready", "False", COND_NOT_READY, "containers still starting"))
    elif h == "unhealthy":
        out.append(c("Ready", "False", COND_ERROR, "a container reports unhealthy"))
    elif running == total and h in ("healthy", "none"):
        # `total == 0` is included deliberately: an app that owns no container (kind: ui or
        # blueprint) is Ready once it is enabled — its installation IS its content, and there is
        # nothing left that could still be coming up.
        out.append(c("Ready", "True", "AllChecksPassed" if total else "NoServicesToRun"))
    else:
        out.append(c("Ready", "False", COND_NOT_READY, f"{running}/{total} running"))

    # A NotReady that has outlived its deadline is not still starting — it is stuck, and saying
    # otherwise is how a stack sits broken for an hour while the UI shows a hopeful spinner.
    ready = out[-1]
    limit = deadline or DEFAULT_PROGRESS_DEADLINE
    if ready["reason"] == COND_NOT_READY and ready.pop("_since", 0) > limit:
        ready.update(reason="ProgressDeadlineExceeded",
                     message=f"{ready['message']} — לא הגיעה למצב תקין תוך {limit}s")
    return out


def _unmet_deps(m, by_id, runtime_of):
    """Hard-used capabilities whose provider is not Ready — the reason an app is NotReady."""
    unmet = set()
    HARD = {"requires", "requisite", "binds_to"}
    for u in (m.get("use") or []):
        if not isinstance(u, dict) or u.get("strength", "requires") not in HARD:
            continue
        cap = u.get("capability")
        for other, om in by_id.items():
            caps = {(c if isinstance(c, str) else c.get("name"))
                    for c in (om.get("capabilities") or [])}
            if cap in caps:
                r = runtime_of(other)
                if r and r.get("total") and (r.get("running") or 0) < r["total"]:
                    unmet.add(f"{cap} ({other})")
    return unmet


def _app_runtime(services, cidx, enabled=True):
    """Aggregate an app's services into a single (state, running, total, health).

    `enabled` matters only for compose-less apps: with no containers to observe, the DISPOSITION
    is the only truth about whether the app is doing anything."""""
    total = len(services)
    if cidx is None:
        return {"state": "unknown", "running": None, "total": total, "health": "unknown",
                "present": None}
    present = [cidx[s] for s in services if s in cidx]

    # A migration/bootstrap container that exited 0 has SUCCEEDED. Counting only `status ==
    # running` made glitchtip permanently 4/5 — its `glitchtip-migrate` job runs once, exits 0 and
    # stays exited by design — so the app reported NotReady forever and the operator had a
    # never-clearing amber dot with nothing to fix. The exit code alone is not enough to tell a
    # finished job from a dead service; `restart: no` is what says the author meant it to end.
    def satisfied(c):
        return c["status"] == "running" or (
            c["status"] == "exited" and c.get("exit_code") == 0
            and (c.get("restart") or "no") == "no")

    running = sum(1 for c in present if satisfied(c))
    healths = [c["health"] for c in present if c["status"] == "running"]
    if total == 0:
        # An app with no compose (kind: ui / blueprint) has nothing that can be down. Falling
        # through here reported bina-ui as NotReady "0/0 running" — permanently, and for an app
        # whose installation IS its content.
        #
        # But "nothing can be down" is not the same as "running". A DISABLED blueprint app
        # (google-workspace-agent, whose content is n8n workflows that are removed on disable)
        # reported installed=False enabled=False state=running — three fields, one of them a lie.
        # With no containers to observe, the disposition IS the state.
        return {"state": "running" if enabled else "stopped",
                "running": 0, "total": 0, "health": "none", "present": len(present)}
    if running == 0:
        state, health = "stopped", "none"
    elif running < total:
        state, health = "partial", "degraded"
    else:
        state = "running"
        if any(h == "unhealthy" for h in healths):
            health = "unhealthy"
        elif any(h == "starting" for h in healths):
            health = "starting"
        else:
            health = "healthy"
    # `present` (containers that EXIST, running or not) is what distinguishes a DISABLED app from
    # an UNINSTALLED one — see the catalog's `installed`.
    return {"state": state, "running": running, "total": total, "health": health,
            "present": len(present)}


def opens_inside(module):
    """Does «פתיחה» open this app INSIDE the console (#/m/<module>) rather than in a new tab?

    Exactly when the console has a tile for it (DGO-1502, the owner: «כל האפליקציות יפתחו גם בתוך
    הלשכה»), by the compiler's own rule (reconcile.py render_registries): `tile: false` is a door with
    no tile (machine — `#/m/machine` was the console's «אין מסך בשם הזה»); an app on its OWN host
    (`external`) gets a tile that frames that host — while its `embed` is false (n8n, the forge), so
    this screen sent it to a new tab although the rail opened the same app inside; any other module is
    a tile when it has an alias and is not `embed: false`. Called only for a routing entry with a host."""
    if module.get("tile") is False:
        return False
    if module.get("external"):
        return True
    return bool(module.get("alias")) and module.get("embed", True) is not False


_GUARD = {}


def _env_value(name):
    """_repo_env's value as the shell's read_env_value takes it: a trailing ` # comment` off, then its quotes."""
    return re.sub(r"\s+#.*$", "", _repo_env(name)).strip().strip('"').strip("'").strip()


def _herd_away():
    """{app: (office key, label)} for every app the herd runs on another office than this one (DGO-579) — read
    through scripts/herd_enable_guard.py, the same reader `dgo apps enable` asks, from the repo this container
    mounts. {} when this office is not one of the herd's, when it says another herd (DGO_HERD), or when the checkout
    has no guard: nothing is then refused, and the catalog says nothing.

    An office with no container engine (the phone's core, platform-base/app-management/core) is never one of the herd's
    offices, so the native twin carries none of this; an office of the herd that ran without an engine would need it."""
    path = os.path.join(REPO, "scripts", "herd_enable_guard.py")
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return {}
    try:
        # loaded once per version of the file (the catalog is asked every few seconds by every open screen)
        if _GUARD.get("key") != (path, mtime):
            spec = importlib.util.spec_from_file_location("herd_enable_guard_" + str(abs(hash(path))), path)
            guard = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(guard)
            _GUARD.update(key=(path, mtime), mod=guard)
        office, herd = _env_value("DGO_OFFICE_ID"), _env_value("DGO_HERD")
        # the herd file of THIS repo, by name: the guard's own default follows whichever herd_home was imported first
        return _GUARD["mod"].homes(office, herd, herd_file=os.path.join(REPO, "apps", "computers", "herd.yaml"))
    except Exception as e:                              # noqa: BLE001 — a herd file it cannot read refuses nothing
        app.logger.warning("the herd file was not read (%s) — no app is held to one office", type(e).__name__)
        return {}


def _catalog():
    state = _load_state()
    cidx = _container_index()
    _away = _herd_away()
    _gen = _generation()
    _auth = _auth_blockers()
    _held = _holds()                             # stopped by hand: who, why, until when (DGO-3573)
    _mans = _load_manifests()
    _by_id = {x.get("id"): x for x in _mans if x.get("id")}
    # runtime is computed once per app and reused when resolving other apps' dependencies, so a
    # catalog call stays one docker query rather than N-squared lookups.
    # …and an app the office runs unless its state says otherwise («מכולות», reconcile.ON_UNLESS_SAID)
    _enabled_ids = {aid for aid in _by_id
                    if _disposition(state.get(aid)) == "enabled" or (aid in _ON_UNLESS_SAID and aid not in state)}
    _rt_cache = {aid: _app_runtime(_services_of(x), cidx, aid in _enabled_ids)
                 for aid, x in _by_id.items()}
    apps = []
    for m in _mans:
        aid = m.get("id")
        root = m.get("_root")
        core = root == "platform-base"          # layer 1-2 = core platform, protected
        # DISPOSITION, not a boolean. `archived` means images/containers dropped to reclaim disk
        # while volumes and the catalog tile are KEPT — Android 15's app archiving, which exists
        # precisely because "uninstall to free space" throws away the data people care about.
        entry = state.get(aid) or {}
        dispo = "enabled" if aid in _ON_UNLESS_SAID and aid not in state else _disposition(entry)
        enabled = dispo == "enabled"
        if m.get("_broken"):
            apps.append({"id": aid, "broken": m["_broken"], "core": core,
                         "enabled": enabled, "layer": None})
            continue
        routing = m.get("routing") or [{}]
        # the UI lives on the routing entry that declares a module (mail's UI is mailview, not the
        # inbox API on routing[0]); fall back to the first entry for apps with no module.
        # The UI route is the one that declares a `module` — an app's console tile. Requiring
        # module.id was wrong: the id is OPTIONAL and defaults to the app id three lines below
        # (`module.get("id") or aid`), so any app whose module omits it fell through to
        # routing[0]. For supabase that is KONG, the API gateway, which has no page at "/" — so
        # Apps > Supabase > Open landed on "no Route matched with those values".
        # Presence of a module is the declaration; its id is a detail.
        r_ui = next((r for r in routing if r.get("module")), routing[0])
        module = r_ui.get("module") or {}
        # launch target: an embedded app opens inside the console shell (#/m/<tile-id>); anything
        # else opens its own host in a new tab. This is what lets the apps screen also be a launcher,
        # so the console's separate #/m/apps grid is redundant.
        host = r_ui.get("host")
        # …and nothing, when that screen is a PART this office does not run (DGO-2542): supabase's tile is its
        # Studio's, which a new office runs without — Open went to a host no router answers
        if r_ui.get("service") in _off_part_services(m):
            host = None
        launch = None
        if host:
            # `module.url` lets an app declare its own landing path. The schema always allowed it;
            # the console ignored it and always sent people to "/". That is wrong for any app whose
            # UI does not live at the root — browser42 serves noVNC at /view/ and only redirects
            # from "/", which is exactly the redirect a browser can cache. Honouring the declaration
            # keeps the knowledge in the app, where it belongs, and means the console never has to
            # know what browser42 is.
            _path = (module.get("url") or "").strip()
            # [2026-09-02] THE PUBLIC HOST IS THE DEPLOYMENT'S, NOT `.localhost`. This built
            # `http://<host>.localhost` unconditionally, so on a real domain Apps > Supabase > Open
            # sent the browser to a host that only exists on a laptop. The routing entry already
            # declares where its UI lives (`sso.base_url_env`, resolved by reconcile from
            # DEPLOYMENT_DOMAIN into .env); this container mounts the repo, so it reads the same
            # answer. Order: the entry's own base-url env → DEPLOYMENT_DOMAIN → .localhost.
            _origin = _public_origin(aid, host, (r_ui.get("sso") or {}).get("base_url_env"))
            if _path and not _path.startswith(("http://", "https://")):
                _url = f"{_origin}/{_path.lstrip('/')}"
            elif _path:
                _url = _path
            else:
                _url = _origin
            # `screen`: the app DECLARED a screen of its own (a routing entry with a module) — not a service
            # whose host routing[0] happens to give (forward-auth's sign-in, traefik's dashboard), and not a
            # door whose screen lives in another app (`tile: false`: machine's is in «מחשבים», DGO-890). The
            # console's screen search offers only these (DGO-1760, the owner: «למה יש שתי אפלקציות כניסה ?
            # כפל זה חמור»); the url stays, so nothing that opens an app by it changes.
            launch = {"url": _url,
                      "embed": opens_inside(module),
                      "module": module.get("id") or aid,
                      "screen": bool(r_ui.get("module")) and module.get("tile") is not False}
        services = _services_of(m)
        rt = _app_runtime(services, cidx, enabled)
        if rt["state"] == "stopped" and enabled and rt.get("present") and _asleep(services, cidx, m):
            rt = {**rt, "state": "asleep"}         # stopped by autoheal after its idle window (DGO-1270)
        _rt_cache[aid] = rt
        title = m.get("title") or {}
        summary = m.get("summary") or {}
        apps.append({
            "id": aid,
            "name": title.get("he") or title.get("en") or aid,
            "name_en": title.get("en") or aid,
            "summary": summary.get("he") or summary.get("en") or "",
            # the manifest's English summary beside the Hebrew one, as `name_en` is beside `name`: the screen says
            # the one in the office's language (DGO-3313)
            "summary_en": summary.get("en") or "",
            "layer": m.get("layer"),
            "kind": m.get("kind"),
            "version": m.get("version"),
            "icon": module.get("icon") or "app",
            "core": core,
            "launch": launch,
            "enabled": enabled,
            # INSTALLED and ENABLED are different questions, and conflating them made "disable"
            # look like "uninstall": the app vanished from My apps into the store even though its
            # containers were still there, stopped. An app is installed if its containers exist
            # (whatever their state) or it is enabled — the latter covers kind: blueprint apps,
            # which own no container and whose installation IS their imported workflows.
            "conditions": _conditions(
                aid, rt, dispo, _gen,
                _unmet_deps(m, _by_id, lambda o: _rt_cache.get(o)),
                sorted({t for sv in services for t in _auth.get(sv, [])}),
                m.get("progress_deadline_seconds")),
            "state_desired": dispo,
            # where the herd runs it, when that is another office and it is not running here (DGO-579): the card
            # says so, and switching it on here — or bringing an archived copy back («שחזר», DGO-1743) — asks first
            **({"herd_home": _away[aid][0], "herd_home_label": _away[aid][1]}
               if aid in _away and not enabled else {}),
            "archived": dispo == "archived",
            "state_by": entry.get("by"),
            # stopped by hand, while the hold lasts (`api_stop`): its tile and gate G138 read who, why, until when
            **({"hold": _hold_of(aid, _held)} if _hold_of(aid, _held) else {}),
            # An archived app is still INSTALLED — that is the whole point: its data and its tile
            # survive, only the images and containers are gone.
            "installed": bool(enabled) or bool(rt.get("present")) or dispo == "archived",
            "services": services,
            "on_uninstall": (m.get("data") or {}).get("on_uninstall", "keep"),
            "volumes": (m.get("data") or {}).get("volumes") or [],
            **rt,
        })
    apps.sort(key=lambda a: (a["core"], not a["enabled"], a["id"]))
    return apps


# ── lifecycle (enable / disable + real apply) ───────────────────────────────
#
# One change is, in order (`_apply`):
#   1) the desired state (platform.state.yaml) — written by the compiler, the file's one writer,
#   2) the compile (`reconcile.py render`) — so a later `dgo run` agrees with what was done here,
#   3) the containers — started or stopped over the socket when they exist; CREATED through
#      scripts/dc when they do not (the repo is mounted at its host path so compose resolves the
#      same build contexts and bind sources the CLI does),
#   4) on enable, the rest of the bring-up `dgo run` gives an app: its `prepare` hook before (3),
#      a wait until its containers answer, sign-in for a host it gates, then its `onboard` hook,
#   5) its automations (n8n blueprints) in or out.
# Nothing here needs a shell on the machine — which is what lets a linked office place an app on
# this one through this API alone.


def _manifest(aid):
    for m in _load_manifests():
        if m.get("id") == aid:
            return m
    return None


def _set_disposition(aid, dispo, by="user"):
    """Write apps.<id> — delegated to reconcile.set_disposition(), the one writer.

    This used to carry its own regex copy. The compiler owns the format of platform.state.yaml: it
    is the file's only reader (`disposition()`), and a second writer here is how the two shapes
    `{ enabled: bool }` and `{ state: ..., by: ... }` came to be written by different surfaces.
    Shelled rather than imported because reconcile.py lives at /repo in this container while the
    service runs from /app — the same reason _render() shells out.

    Returns True when the file says it now (written, or already there), False when it could not be
    written. Callers MUST check: a failed desired-state write that still performs the container
    action leaves the two out of step.
    """
    # `--create`: an app that has a manifest and no line in the state file yet — every app the day
    # its folder arrives — gets its line here. Without it the first "install" of such an app wrote
    # nothing, compiled nothing, and then failed at compose with "no such service" (found
    # 2026-10-05 installing a new app from this API). Every caller has already resolved `aid` to a
    # manifest, so this can never invent an app.
    r = subprocess.run(["python3", RECONCILE, "set-state", "--app", aid, "--state", dispo,
                        "--by", by, "--create"], cwd=REPO, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        app.logger.warning("set-state %s -> %s failed: %s", aid, dispo,
                           (r.stderr or r.stdout or "").strip()[:200])
        return False
    return True


def _render():
    """Recompile .generated/* from the manifests + state. Pure python; raises on failure."""
    r = subprocess.run(["python3", RECONCILE, "render"], cwd=REPO,
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "reconcile render failed").strip()[:400])
    return (r.stdout or "").strip().splitlines()[-1:]


def _app_containers(services):
    """docker-py containers for an app's services (running or stopped)."""
    client = docker_sdk.from_env()
    out = []
    for c in client.containers.list(all=True,
                                    filters={"label": f"com.docker.compose.project={PROJECT}"}):
        if c.labels.get("com.docker.compose.service") in services:
            out.append(c)
    return out


# The compose interpreter that lived here is gone: _host_repo, _env_map, _interp,
# _routing_labels and _create_service — ~155 lines re-deriving docker-compose semantics in
# docker-py, necessarily a subset of the schema, silently dropping any field it did not
# translate. _install now shells to scripts/dc, the one canonical invocation, which also puts
# the control plane under gate G7. _host_repo went with them: the repo is mounted at its host
# path now (BBOX_REPO_HOST), so there is no container-vs-daemon path to translate.


def _install(aid):
    """Create the app's containers — through scripts/dc, the ONE compose invocation.

    This used to translate compose semantics into docker-py calls by hand: container_name, image,
    environment (list and mapping forms), volumes (bind vs named, relative-path resolution, modes),
    labels, routing labels, ports, command, entrypoint, user, cap_add. A second implementation of
    what compose already does, and necessarily a SUBSET — a field it did not translate was dropped
    silently rather than refused. Its own comment recorded the cost: dropping `command:` cost
    portainer its `--admin-password-file`, so a gallery-installed portainer booted into the
    unauthenticated "create initial admin" wizard.

    appinstall.start_services() had it right and said why — "the same one `dgo run` uses, so an
    installed app is started exactly like every other app". Doing the same here also brings the
    control plane under gate G7; the docker-py path was outside it entirely.

    Two things make this correct rather than merely shorter, and both were learned by breaking it:

    COMPOSE_PROJECT_NAME is mandatory. compose derives the project from --project-directory's
    basename; from here that would be the mount point, not the clone dir, so compose would find
    none of the running containers and build a PARALLEL project (repo_* networks and volumes,
    container_name collisions) — the "forks a second project" failure in running-on-wsl.md.
    PROJECT comes from COMPOSE_PROJECT, which compose itself interpolated in, so this propagates
    the one authority rather than guessing at it.

    Same-path mounting is what makes bind sources resolvable at all: see BBOX_REPO_HOST in
    scripts/lib.sh and the note in this app's own docker-compose.yml.

    Returns (created, errors) ALWAYS. It used to return a jsonify() tuple on the platform-base
    guard and a 2-tuple otherwise, while its only caller unpacks two values — so that guard would
    have raised ValueError instead of refusing. The guard belongs to the caller and now lives there.
    """
    services = _services_of(_manifest(aid) or {})
    if not services:
        return [], []
    have = {c.labels.get("com.docker.compose.service") for c in _app_containers(services)}
    want = [s for s in services if s not in have]
    if not want:
        return [], []
    failed = _compose_up(want)
    return ([], [failed]) if failed else (want, [])


def _compose_up_limit():
    """(the work, the wait before it), in seconds. `scripts/dc up` stands in the heavy-job line first, and for the host's
    memory under WSL (lib.sh heavy_admit), each by its own limit. That wait is not the work's: «קול» stood 28 minutes
    behind another app's build on 2026-12-29, was given the slot, and was ended 3 minutes into its own (DGO-3809)."""
    def seconds(name, default):
        v = os.environ.get(name, "")
        return int(v) if v.isdigit() else default
    return 1800, seconds("DGO_HEAVY_WAIT", 10800) + seconds("DGO_HEAVY_HOST_WAIT", 1800)


def _compose_up(services):
    """`scripts/dc up -d <services>` — the one compose invocation. None, or what went wrong.

    Compose creates what is missing and recreates what was compiled differently since it started,
    and leaves the rest alone — so the same call installs an app and brings a running one in line."""
    limit = sum(_compose_up_limit())
    try:
        r = subprocess.run(["bash", "scripts/dc", "up", "-d", *services],
                           cwd=REPO, capture_output=True, text=True, timeout=limit,
                           encoding="utf-8", errors="replace",
                           env={**os.environ, "COMPOSE_PROJECT_NAME": PROJECT})
    except subprocess.TimeoutExpired:
        return f"compose up of {', '.join(services)} did not finish within {limit}s, the wait in line included"
    if r.returncode == 0:
        return None
    if r.returncode == HELD_EXIT:
        # «when-idle» (DGO-2129): the recreate waits for a quiet cycle, noted in data/.held/<service> — not a failure
        why = _held_reason(services)
        if not why:
            # dc held it but could not write its note (data/.held not writable, DGO-3144): follow will never bring it
            # up, so this is a failure, said as one — never a calm «held» (the second reader)
            return ("compose up held the recreate until idle, but no data/.held note was written: nothing will bring "
                    "it up by itself")
        return HELD_PREFIX + why
    return (f"compose up failed ({r.returncode}): "
            + ((r.stderr or r.stdout or "").strip()[-400:] or "no output"))


#: scripts/dc's exit for a «when-idle» recreate held for a quiet cycle (EX_TEMPFAIL, lib.sh when_idle_held)
HELD_EXIT = 75
HELD_PREFIX = "held: "


def _held_reason(services) -> str:
    """Why the update waits, as dc noted it (data/.held/<service>: since, app, why, …) — "" when no note is there."""
    for s in services or []:
        try:
            with open(os.path.join(REPO, "data", ".held", s), encoding="utf-8") as fh:
                f = fh.readline().rstrip("\n").split("\t")
        except OSError:
            continue
        if len(f) >= 3:
            return f"{f[2]} — waits for a quiet cycle (since {f[0]})"
    return ""


def _capability_provider(cap):
    """The ONE running app that provides `cap`, as the compiler answers it: enabled, or pulled in by an
    app that is (DGO-993). None when no app runs it, when two do (the compiler calls that ambiguous and
    answers nothing), or when the plan is refused. Asking the compiler is the point: a list of this
    plane's own, of the ENABLED apps only, missed every provider that is only pulled in — the agent's
    workflows on a clean install (DGO-993), the sign-in refresh (DGO-999)."""
    try:
        r = subprocess.run(["python3", RECONCILE, "capability-provider", "--capability", cap],
                           cwd=REPO, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None   # a compiler that cannot be asked answers nothing, as one that refuses does
    out = (r.stdout or "").strip()
    return out.splitlines()[-1].strip() if r.returncode == 0 and out else None


def _signin_refresh():
    """Make sign-in serve every host that was just compiled — the sign-in app's own verb.

    A host that is declared and compiled is not yet a host a person can open: the sign-in layer
    keeps the set it loaded, and a new one answers 404 there until that app's `refresh` hook has
    run (its header tells the whole story). `dgo run` runs it; this plane has to as well, or an app
    switched on from the apps screen — or by a linked office — is up, healthy, and unreachable.
    Reached by the ROLE the app plays (`forward-auth`), never by its name, among the apps that RUN:
    an identity app pulled in only through the product's binding is as much the sign-in as an enabled
    one, and a host switched on there went unserved until the next `dgo run` (DGO-999)."""
    pid = _capability_provider("forward-auth")
    m = _manifest(pid) if pid else None
    if not m:
        return None
    # Longer than the sum of the hook's own bounds, which it states: three minutes for a server that
    # has only just started, fifteen for a sentinel asked to apply every blueprint again, a minute and a
    # half for the outpost to learn after that, four for the server it may then restart (1410 s) — its
    # slow path; the usual one is a few seconds. A shorter bound here killed it mid-wait on the first
    # real install (hp-laptop, 2026-10-05: 420 s) and left the new host unserved while the job said it
    # had finished.
    return _run_hook(m, "refresh", 1560)


def _hook_said(r):
    """One line for what a hook did: where it got to, or — when it failed — WHY.

    A hook writes its progress on stdout and its reason on stderr. Reporting the last stdout line
    of a FAILED hook named the last thing that had worked: drive's automations were refused on
    hp-laptop for a mismatched N8N_ENCRYPTION_KEY, and every converge reported the error as
    "PostgREST default privileges present" (2026-10-05). So a failure is its stderr: the line that
    says FATAL or ERROR with the line that finishes its sentence, else the last one."""
    out = [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]
    if r.returncode == 0:
        return out[-1] if out else ""
    err = [l.strip() for l in (r.stderr or "").splitlines() if l.strip()]
    loud = next((i for i, l in enumerate(err) if "FATAL" in l or "ERROR" in l), None)
    if loud is not None:
        more = err[loud + 1] if loud + 1 < len(err) and not err[loud + 1].startswith("[") else ""
        return f"{err[loud]} {more}".strip()[:400]
    return (err[-1] if err else out[-1] if out else f"exit {r.returncode}")[:400]


def _workflow_hooks():
    """The hooks directory of the app that PROVIDES `workflow` — resolved through the compiler, never
    named. The automation engine is an installable app since core-001 (apps/n8n), and this control
    plane is layer 1: naming it would be the inversion G9 forbids, and would also be wrong on an
    office that runs no engine at all (agents and control only). The compiler answers with the ONE
    running provider — enabled, or pulled in by an app that is (DGO-993) — and refuses an ambiguous
    answer or a refused plan; its directory is wherever the catalog found the manifest. None when no
    engine runs — the callers say so rather than guess."""
    pid = _capability_provider("workflow")
    if not pid:
        return None
    for root in ("apps", "platform-base"):
        d = os.path.join(REPO, root, pid, "hooks")
        if os.path.isdir(d):
            return d
    return None


def _workflow_apps():
    """The apps whose n8n workflows THIS office holds, as the compiler lists them (`reconcile.py
    blueprints`, the list `dgo n8n push` pushes): an app that runs here — enabled, or pulled in as a
    provider (DGO-1001) — unless its state row gives another office (`workflows: vps1`), and an app whose
    row says `workflows: here` although it runs in a linked office (DGO-945). (ids, None), or (None, why)
    when the compiler cannot answer — why is its ERROR line, as _hook_said reads a hook's."""
    try:
        r = subprocess.run(["python3", RECONCILE, "blueprints"], cwd=REPO, capture_output=True, text=True,
                           timeout=60, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)[:400]
    if r.returncode != 0:
        return None, _hook_said(r)
    return [line.split("\t", 1)[0] for line in (r.stdout or "").splitlines() if "\t" in line], None


def _blueprint_apply(aid, install):
    """Import (or remove) an app's n8n workflows when it is enabled (or disabled).

    The manifest contract is `blueprints.n8n`: "imported on enable and removed on disable". Without
    this, enabling an automation-only app (kind: blueprint, no containers) flipped
    platform.state.yaml and did nothing observable — the app read as installed while n8n held none
    of its workflows. Delegates to the same hooks the CLI uses so there is exactly one
    implementation of import/remove — the hooks of whichever app provides `workflow` here.

    Best-effort by design: a failure here must not strand the lifecycle call that already
    succeeded, so it is reported, not raised. No engine running is reported the same way: an app
    that REQUIRES workflow never reaches this point without one (the compiler pulls the provider in
    first), so the case is an app that only wants automations, on an office that runs none.
    """
    m = _manifest(aid) or {}
    if not ((m.get("blueprints") or {}).get("n8n") or "").strip():
        return None
    hook = "push" if install else "unpush"
    hooks = _workflow_hooks()
    if not hooks:
        return {"hook": hook, "ok": False,
                "detail": "no running app provides `workflow` — the automations have nowhere to go"}
    try:
        r = subprocess.run(
            # REPO, never a literal "/repo": the repo is mounted at its HOST path now (so compose
            # can resolve bind sources — see this app's docker-compose.yml), and a baked-in /repo
            # simply does not exist any more. It failed silently too: the hook is best-effort, so
            # the caller recorded a blueprint "applied" that had never run.
            ["bash", os.path.join(hooks, hook), "--app", aid],
            cwd=REPO, capture_output=True, text=True, timeout=600,
            encoding="utf-8", errors="replace")
        return {"hook": hook, "ok": r.returncode == 0, "detail": _hook_said(r)}
    except Exception as e:
        return {"hook": hook, "ok": False, "detail": str(e)}


def _blueprint_present(aid):
    """Does the n8n INSTANCE hold this app's declared workflows? True / False / None (cannot tell).

    None is not False, and conflating them would be the bug this is here to fix: "n8n is down" must
    never be read as "the workflows are missing", because the repair for missing is to import, and
    importing against a half-started instance is how you get a partial set.
    """
    hooks = _workflow_hooks()
    if not hooks:
        return None                                       # no engine runs: nobody can tell
    r = subprocess.run(["bash", os.path.join(hooks, "present"), "--app", aid],
                       cwd=REPO, capture_output=True, text=True, timeout=120,
                       encoding="utf-8", errors="replace")
    return {0: True, 1: False}.get(r.returncode)          # 2 (or anything else) -> None


def reconcile_once():
    """Converge ACTUAL state to DESIRED state for every enabled app. Returns a report.

    The control plane was entirely transition-driven: every mutation hung off an HTTP POST, so
    `_blueprint_apply` fired on enable/disable and never again. That is fine until actual state
    changes underneath desired state — and it does. `dgo reset` wipes the volumes while
    platform.state.yaml still says `enabled`, so n8n comes back EMPTY, every app reads as installed,
    and nothing anywhere notices: no transition happened, so no handler ran. Measured: 82 workflows
    to 0, with `dgo status` still printing "blueprint clean" because that check only ever compared
    git to git.

    A control plane converges desired to actual. This is that loop, made explicit and callable
    rather than left implicit in whoever last clicked something.

    Deliberately conservative — it only ADDS what desired state says should exist:
      * containers declared but absent  -> compose up (via _install)
      * blueprint declared but missing from the instance -> import (via _blueprint_apply)
    It never removes or deactivates. Convergence that deletes needs a much stronger definition of
    "should not exist" than "I did not see it", and n8n's own push has the same rule.

    Containers are an enabled app's. Automations are the apps' whose workflows THIS office holds, the
    list the compiler gives (_workflow_apps) — not the enabled apps: an app whose state row gives another
    office keeps its workflows there (DGO-998), and a provider the plan pulls in holds workflows of its
    own here (n8n's four, DGO-1001).
    """
    report = {"checked": [], "converged": [], "skipped": [], "errors": []}
    state = _load_state()
    manifests = _load_manifests()
    for m in manifests:
        aid = m.get("id")
        if not aid or m.get("_broken"):
            continue
        entry = state.get(aid)
        # Only enabled apps. A disabled or archived app being "missing" is the desired state.
        dispo = _disposition(entry)   # third copy — same one parser
        if dispo != "enabled":
            # …BUT A DISABLED APP THAT IS STILL RUNNING IS NOT "MISSING", and this loop used to walk
            # past it in silence: `dgo apps disable` writes the disposition and tells the operator to
            # run `dgo run`, and the converge then said nothing about the containers that stayed up.
            # Measured 2026-10-10 on hp-laptop: `supabase: {state: disabled, by: user}` with five
            # containers running for 26 hours, and the apps screen showing enabled=false, state=running.
            #
            # IT REPORTS AND DOES NOT ACT, deliberately. This loop's own doctrine is that it never
            # removes or deactivates — and the same measurement is the reason: this office's state
            # file also declares `n8n: disabled` while its twelve n8n containers run, so a converge
            # that STOPPED what a disabled entry names would take the office's automations down on
            # the next `dgo run`. Which of the two is the intent is a decision about this office's
            # own state (the owner's, and the subject of DGO-408), not something a sweep may decide.
            services = _services_of(m)
            up = [c for c in _app_containers(services) if c.status == "running"] if services else []
            report["skipped"].append({
                "app": aid, "why": dispo,
                **({"drift": f"{len(up)} container(s) still running while the state file says "
                             f"{dispo}: `dgo apps enable {aid}` (or the apps screen) is what "
                             f"settles it"} if up else {})})
            continue
        report["checked"].append(aid)

        services = _services_of(m)
        if services:
            # its own enable, or another's bring-up of it as a provider, may be making its containers right now, in
            # the order a bring-up has (prepare before them); creating them here would come first (DGO-1496). The
            # app's lock is TAKEN, not looked at, and held for its `_install`: a bring-up that starts meanwhile then
            # waits for it. Without waiting — this runs under _LIFECYCLE, and the app lock is the one taken first.
            job = _JOBS.get(aid)
            mine = _app_lock(aid)
            if (job and not job["finished"].is_set()) or not mine.acquire(blocking=False):
                report["skipped"].append({"app": aid, "why": "being brought up"})
                continue
            try:
                have = {c.labels.get("com.docker.compose.service") for c in _app_containers(services)}
                if have != set(services) and m.get("_root") != "platform-base":
                    created, errs = _install(aid)
                    if created:
                        report["converged"].append({"app": aid, "action": "containers", "created": created})
                    report["errors"] += [{"app": aid, "error": e} for e in errs]
            finally:
                mine.release()

    wf_apps, why = _workflow_apps()
    if wf_apps is None:
        # SAID as an error, and the enabled apps that declare automations are still checked, as they were
        # before the compiler was asked: one app the compiler refuses (a blueprint directory that is not
        # there) does not stop every other app's (the second reader of DGO-998).
        report["errors"].append({"app": "*", "action": "blueprint",
                                 "error": "the compiler could not list the automations this office holds: " + why})
        wf_apps = [m["id"] for m in manifests if m.get("id") and not m.get("_broken")
                   and _disposition(state.get(m["id"])) == "enabled"
                   and ((m.get("blueprints") or {}).get("n8n") or "").strip()]
    for aid in wf_apps:
        present = _blueprint_present(aid)
        if present is False:
            r = _blueprint_apply(aid, True) or {}
            # VERIFY, do not assume. Reporting "converged" off the fact that we called
            # something is how a control plane starts lying: the first version of this recorded
            # a successful blueprint apply while the hook had failed on a stale path and
            # imported nothing. Re-ask the same question that found the drift.
            if r.get("ok") and _blueprint_present(aid) is True:
                report["converged"].append({"app": aid, "action": "blueprint", "detail": r.get("detail")})
            else:
                report["errors"].append({"app": aid, "action": "blueprint",
                                         "error": r.get("detail") or "apply did not restore the blueprint"})
        elif present is None:
            report["skipped"].append({"app": aid, "why": "blueprint presence undeterminable"})
    return report


@app.post("/api/reconcile")
def api_reconcile():
    """Converge the estate. Safe to call repeatedly; a converged estate reports nothing done."""
    if request.headers.get(OFFICE_HEADER):
        # A request that crossed a link cannot write this office's own state (§9 of the pairing
        # contract), and converging IS writing it: every enabled app is brought in line and its
        # containers recreated. The refusal `api_apply` and `api_remote_put` already answer with.
        return jsonify(error="a linked office does not converge this office"), 403
    with _LIFECYCLE:
        try:
            rep = reconcile_once()
        except Exception as e:                       # never let a converge attempt kill the plane
            return jsonify(ok=False, error=str(e)), 500
    return jsonify(ok=not rep["errors"], **rep), (200 if not rep["errors"] else 500)


# ── the office's language (DGO-971, context/dgo/platform-language.md) ──────────────────────────────
# ONE variable for the whole office, and this is its write path for a screen: the console's /api/language
# hands a POST here (the console is a layer-2 base app with no mount of the repo), and `dgo lang` does the
# same from a terminal. The write is reconcile.py's (`lang`, set_language(): gate G33's one writer), then the
# render, which rewrites .generated/registry/locale.json. No container is restarted: a language is a property
# of the office, and every screen reads the file on its next request.
@app.post("/api/language")
def api_language_set():
    """Switch the office's language. An unknown code is refused BY NAME before anything is written."""
    if request.headers.get(OFFICE_HEADER):
        # a request that crossed a link cannot write this office's own state (§9 of the pairing contract)
        return jsonify(error="a linked office does not switch this office's language"), 403
    # Everything a caller sends is checked before a process is started (the second reader of slice 4): a body
    # that is not an object answered 500 (DGO-607's _json_object), a code like `-x` became an argv word that
    # argparse read as a flag, a NUL byte or a 3 MB code raised in subprocess.run. Both values now ride as
    # `--opt=value`, one argv word each, so `-x` is a value reconcile.py refuses by name like any unknown code;
    # what cannot reach it at all (a NUL, more than a code's length) is refused here; `by` is a short label.
    body, refused = _json_object()
    if refused:
        return refused
    code = str(body.get("lang") or "").strip().lower()
    by = "".join(ch for ch in str(body.get("by") or "") if ch.isprintable()).strip()[:40] or "control-plane"
    # printable: a NUL, a lone surrogate (`"\ud800"`, which subprocess.run cannot encode), a control character
    # or a newline is no code (an empty one is, and reconcile.py refuses it by name)
    if not code.isprintable() or len(code) > 40:
        return jsonify(ok=False, error="unknown_language",
                       lang="".join(ch for ch in code[:40] if ch.isprintable()).encode("utf-8", "replace").decode(),
                       detail="not a language code"), 400
    # the same patience as a bring-up's: a lifecycle under way answers 409, never a request held for 90 s
    if not _LIFECYCLE.acquire(timeout=BRINGUP_WAIT_S):
        return jsonify(ok=False, error="another change to the office is under way — try again when it is done"), 409
    try:
        try:
            r = subprocess.run(["python3", RECONCILE, "lang", f"--lang={code}", f"--by={by}"], cwd=REPO,
                               capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return jsonify(ok=False, error="state_write_failed", lang=code, detail="the write did not end in 60 s"), 504
        if r.returncode != 0:
            said = (r.stderr or r.stdout or "").strip()[:300]
            if "unknown language" in said:
                return jsonify(ok=False, error="unknown_language", lang=code, detail=said), 400
            return jsonify(ok=False, error="state_write_failed", lang=code, detail=said), 500
        try:
            _render()
        except Exception as e:
            return jsonify(ok=False, error=f"recompile failed: {e}"), 500
    finally:
        _LIFECYCLE.release()
    try:
        with open(os.path.join(REPO, ".generated", "registry", "locale.json"), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {}
    return jsonify(ok=True, changed=not r.stdout.startswith("language is already"), **doc)


def _run_hook(m, verb, timeout):
    """Run `<app dir>/hooks/<verb>` when the app ships one. None when it does not.

    The same files `dgo run` and `dgo <app> <verb>` run — an app's bring-up is the app's own
    business (`prepare` before its containers start, `onboard` once they answer), and this plane
    only decides WHEN. Best-effort like every caller of these hooks: a failed bootstrap is reported
    with its last words, never swallowed and never fatal to the lifecycle that called it."""
    # An instance (DGO-1920) runs its TEMPLATE's hooks as itself, told who it is as dgo tells it — only when the
    # template says its code reads that (`multi_instance: true`): another's `uninstall` would clear the FIRST copy.
    of = m.get("instance_of")
    home = _manifest(of) if of else None
    if of and (home or {}).get("multi_instance") is not True:
        return None
    hook = os.path.join((home or m).get("_dir", ""), "hooks", verb)
    if not os.path.exists(hook):
        return None
    if not os.access(hook, os.X_OK):                 # the rule `run_app_hooks` has: said, not skipped
        return {"ran": False, "rc": 126, "out": f"hooks/{verb} is there and is not executable — not run"}
    who = ({"DGO_INSTANCE_ID": m.get("id", ""), "DGO_INSTANCE_OF": of, "DGO_INSTANCE_KEY": m.get("instance_key", "")}
           if of else {})
    try:
        r = subprocess.run(["bash", hook], cwd=REPO, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace",
                           env={**os.environ, "APP_ID": m.get("id", ""), "COMPOSE_PROJECT_NAME": PROJECT, **who})
        return {"ran": True, "rc": r.returncode, "out": (r.stdout or r.stderr or "").strip()[-400:]}
    except Exception as e:
        return {"ran": True, "rc": -1, "out": str(e)[:200]}


# ── the two other planes a lifecycle change may need ──────────────────────────────────────────
#
# An app's DATA is data-management's (the one owner of export / import and of the archives), and a
# LINKED OFFICE is reached through the console's door (`/a/<alias>.<office>/` — the one place that
# knows how this office reaches another and as whom). This plane drives both and restates neither:
# placing an app on another office, or bringing one here with its data, is a sequence of calls any
# operator could make by hand, in the one order that never leaves an app half moved.
DATA_URL = os.getenv("DATA_MANAGEMENT_URL", "http://data-management:8080").rstrip("/")
CONSOLE_URL = os.getenv("CONSOLE_INTERNAL_URL", "http://console:8000").rstrip("/")
OFFICE_HEADER = "X-DGO-Office"      # written by the link's door: the office a request came from
_OFFICE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_ARCHIVE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,150}$")


def _manages():
    """Did an office the herd lets manage apps (`manages_apps:` in apps/computers/herd.yaml — the owner's phone,
    DGO-4811) sign THIS request? What a linked office may never do here it may, for the apps' own verbs alone: the
    link's header names whoever handed the request on, so the signature is what is believed (signed_act.py)."""
    if request.headers.get(signed_act.HEADER) is None:
        return False
    try:
        with open(os.path.join(REPO, "apps", "computers", "herd.yaml"), encoding="utf-8") as f:
            doc = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        doc = {}
    herd = _env_value("DGO_HERD")
    if not isinstance(doc, dict) or (herd and herd.lower() != str(doc.get("herd") or "").strip().lower()):
        return False
    if request.query_string or request.mimetype != "application/json":
        # neither is signed: a query could add to the act, and a body of another type is read here as an empty one
        who, why = "", "it came with a query, or its body is not JSON"
    else:
        who, why = signed_act.check(
            request.headers.get(signed_act.HEADER), request.method, request.path, request.get_data(cache=True), doc,
            _env_value("DGO_OFFICE_ID"), os.path.join(REPO, "data", "app-management", "acts.json"))
    app.logger.warning("%s %s asked by %s over the link with %s: %s", request.method, request.path, who or "?",
                       request.headers.get(OFFICE_HEADER), "done, signed" if who else why)
    return bool(who)


def _call(method, url, body=None, timeout=60):
    """One JSON call to another plane. (status, payload); status 0 means nobody answered."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"error": str(e)}


def _peer(office, path=""):
    """A linked office's app-management, through this office's console door."""
    return f"{CONSOLE_URL}/a/app-management.{office}/api/apps{path}"


def _data_job(verb, **query):
    """Run one data-management job (export / pull / import) to its end. (ok, job) — the job's `log`
    is the tail of what it said, and on a failure that tail IS the reason."""
    status, started = _call("POST", f"{DATA_URL}/api/{verb}?{urllib.parse.urlencode(query)}")
    if status != 200 or not started.get("job"):
        why = started.get("detail") or started.get("error") or f"HTTP {status}"
        if status == 0:
            why = ("this office's data-management did not answer — it carries an app's data in and "
                   f"out, and has to be switched on ({why})")
        return False, {"log": [str(why)]}
    deadline = time.time() + 6 * 3600
    while time.time() < deadline:
        time.sleep(2)
        status, job = _call("GET", f"{DATA_URL}/api/jobs/{started['job']}?tail=12")
        if status == 404:
            return False, {"log": ["data-management restarted and no longer knows the job"]}
        if status == 200 and job.get("state") in ("done", "failed"):
            return job["state"] == "done", job
    return False, {"log": [f"the {verb} did not finish in six hours"]}


def _said(job):
    return " · ".join(str(x) for x in (job.get("log") or [])[-4:])[:600]


def _home_of(aid):
    """data/<aid> — an app's own home in the DGO folder (an instance's id is <app>-<key>: its home data/<app>-<key>)."""
    return f"data/{aid}"


def _in_home(aid, p):
    """`p` (a data.paths / data.moved_from key), normalised, when it is inside the app's own home — else None. Never a
    path that normalises to something else (`data/x/.`, `data/x/../y`, a doubled `/`), never the home's neighbour
    (data/bina-claude-2 is not data/bina-claude's)."""
    p = str(p or "")
    q = os.path.normpath(p)
    if q != p.rstrip("/") or any(part in ("", ".", "..") for part in p.rstrip("/").split("/")):
        return None
    home = _home_of(aid)
    return q if (q == home or q.startswith(home + "/")) else None


def _stores(aid, m):
    """The app's stores in its home, each with the exact docker volume it was or waits in (DGO-2019):
    [(rel, volume)] — `data.moved_from`'s old volume (compose's `<project>_<key>`; `external:<name>` by its own name),
    or, for a store with none, the volume datahome makes it wait in where the folder cannot hold it
    (`<project>_dh_<app>_<store>`). A store that was a folder of the DGO folder (`path:<folder>`) has no volume: its
    second half is that `path:<folder>`, normalised, where it waits. The stores are data.paths and the moved_from keys
    together, so a manifest whose paths lag its moves still has every store."""
    data = m.get("data") or {}
    moved = data.get("moved_from") or {}
    out = {}
    for rel in list(data.get("paths") or []) + list(moved):
        q = _in_home(aid, rel)
        if not q or q in out:
            continue
        old = moved.get(rel) or moved.get(q)
        if old and str(old).startswith("external:"):
            vol = str(old)[len("external:"):]
        elif old and str(old).startswith("path:"):
            vol = "path:" + os.path.normpath(str(old)[len("path:"):])
        else:
            vol = f"{PROJECT}_{old}" if old else f"{PROJECT}_" + re.sub(r"[^a-z0-9_]", "_", "dh_" + q[len("data/"):].lower())
        out[q] = vol
    return sorted(out.items())


def _store_volumes(m, aid=None):
    """Every docker volume an app's data is in, by its EXACT name: `data.volumes` (compose's `<project>_<key>`) and the
    volume of each store in its home (_stores). Never a bare name guessed for a compose key: a volume of another
    project, or one made by hand, that happens to share it is not this app's."""
    aid = aid or m.get("id") or ""
    names = [f"{PROJECT}_{v if isinstance(v, str) else (v or {}).get('name')}"
             for v in (m.get("data") or {}).get("volumes") or [] if v]
    names += [vol for _rel, vol in _stores(aid, m) if not vol.startswith("path:")]
    return list(dict.fromkeys(names))


def _store_folders(m, held_only=False, aid=None):
    """The app's stores in its home in the DGO folder (DGO-2019) — with held_only, those that hold anything (one that
    cannot be read counts as held: never assumed empty), and the folder a `path:` store came from when it still holds
    anything (where the store waits, or the copy its move left)."""
    aid = aid or m.get("id") or ""
    out = []
    for rel, vol in _stores(aid, m):
        if not held_only:
            out.append(rel)
            continue
        out += [p for p in [rel] + ([vol[len("path:"):]] if vol.startswith("path:") else [])
                if _folder_holds(os.path.join(REPO, p))]
    return out


def _folder_holds(path):
    """Whether a folder holds anything — one that cannot be read does (never assumed empty); one that is not there
    does not."""
    try:
        with os.scandir(path) as it:
            return any(True for _ in it)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _held_volumes(m):
    """The app's data that already EXISTS here — its volumes (exact names) and its stores in data/ that hold anything:
    data this office holds for the app."""
    client = docker_sdk.from_env()
    held = []
    for name in _store_volumes(m):
        try:
            client.volumes.get(name)
            held.append(name)
        except docker_sdk.errors.NotFound:
            pass
    return held + _store_folders(m, held_only=True)


def _remove_exact_volumes(names):
    """Remove docker volumes by their exact names; ([removed], [failures]). A missing one is nothing to remove."""
    client = docker_sdk.from_env()
    removed, failed = [], []
    for n in names:
        try:
            client.volumes.get(n).remove(force=False)
            removed.append(n)
        except docker_sdk.errors.NotFound:
            continue
        except Exception as e:                                  # noqa: BLE001 — in use by a reader, said
            failed.append(f"{n}: {e}")
    return removed, failed


def _readers_of(path_or_volume):
    """The running containers that still mount this store — its folder (a host path) or its volume — after the app's
    own are gone: another app's read of it (lan-console of forward-auth), or a hand-made container."""
    client = docker_sdk.from_env()
    out = []
    for c in client.containers.list():
        for mnt in (c.attrs.get("Mounts") or []):
            if mnt.get("Type") == "volume":
                hit = mnt.get("Name") == path_or_volume
            else:
                # the store itself, a part of it (a reader of a subfolder, datahome's subpath), or a folder above it
                # INSIDE data/ (another app's whole home over it) — never the checkout or the machine's root, which
                # the office's own hands mount (app-management, data-management, ci-runner, machine) and read no store
                src = (mnt.get("Source") or "").rstrip("/")
                data_root = os.path.join(REPO, "data")
                above = (src == data_root or src.startswith(data_root + "/")) and path_or_volume.startswith(src + "/")
                hit = bool(src) and (src == path_or_volume or src.startswith(path_or_volume + "/") or above)
            if hit:
                out.append(c.name)
                break
    return out


def _remove_store_folders(aid, m):
    """`uninstall --purge` of an app whose stores live in data/ (DGO-2019), store by store: a store another running
    container still reads is refused and named; otherwise its volume goes, and only once that is gone (or never was)
    its folder — so a purge that half-fails never leaves a volume full of data beside an empty folder, which the next
    `dgo run` would move straight back. Only inside the app's own home, never through a symlinked home. When every
    store went, the data move's record of the app goes too (data/.moves/<app>/, its wait file, the copies set aside):
    a record left behind would read «moved» over an empty folder at the next install."""
    removed, failed, kept = [], [], []                 # kept: a store that did not go (its record stays with it)
    home = _home_of(aid)
    home_full = os.path.join(REPO, home)
    real_home = os.path.realpath(home_full)
    data = m.get("data") or {}
    for rel in list(data.get("paths") or []) + list(data.get("moved_from") or {}):
        if str(rel).startswith("data/") and not _in_home(aid, rel):
            failed.append(f"{rel}: not in {home}/ — never purged from here")   # said; no store of this app
    if os.path.islink(home_full):
        return removed, failed + [f"{home}: a link, not the app's own folder — never purged through it"]
    stores = _stores(aid, m)
    for rel, vol in stores:
        full = os.path.join(REPO, rel)
        # where it really is, before anything of it goes: the home itself, or inside the home — never past a link
        parent = os.path.realpath(os.path.dirname(full))
        inside = (rel == home and parent == os.path.realpath(os.path.join(REPO, "data"))) \
            or parent == real_home or parent.startswith(real_home + os.sep)
        if not inside:
            failed.append(f"{rel}: resolves outside {home}/ — not purged")
            kept.append(rel)
            continue
        if vol.startswith("path:") and _folder_holds(os.path.join(REPO, vol[len("path:"):])):
            # moved from a folder of the source tree that still holds something (the copy its move left, or the store
            # itself while it waits): a purge never deletes there, and without that folder emptied the store and its
            # record stay — no record over a full old folder would move it straight back at the next install. An old
            # folder that is empty or gone holds nothing: the store is purged as any other
            failed.append(f"{rel}: moved from {vol[len('path:'):]}/, which still holds data in the source tree a purge "
                          f"never deletes — not purged")
            kept.append(rel)
            continue
        no_volume = vol.startswith("path:")                # a store that was a folder: no docker volume of it
        readers = sorted(set(_readers_of(full) + ([] if no_volume else _readers_of(vol))))
        if readers:
            failed.append(f"{rel}: still read by {', '.join(readers)} — not purged")
            kept.append(rel)
            continue
        gone, errs = _remove_exact_volumes([] if no_volume else [vol])
        removed += gone
        if errs:
            failed += errs
            kept.append(rel)
            continue
        try:
            if os.path.isdir(full) and not os.path.islink(full):
                shutil.rmtree(full)
            elif os.path.lexists(full):
                os.remove(full)                        # a link, or a store that is one file
        except OSError as e:
            failed.append(f"{rel}: {e}")
        if os.path.lexists(full):
            kept.append(rel)
            if not failed or not failed[-1].startswith(rel + ":"):
                failed.append(f"{rel}: still there after the purge")
            continue
        removed.append(rel)
        # this store's own record goes with it (datamoves' name for it): a record left would read «moved» over an
        # empty folder at the next install
        sub = rel.split("/", 2)[2] if rel.count("/") >= 2 else "_"
        led = os.path.join(REPO, "data", ".moves", aid, sub.replace("/", "__") + ".json")
        if os.path.lexists(led):
            try:
                os.remove(led)
                removed.append(os.path.relpath(led, REPO))
            except OSError as e:
                failed.append(f"{led}: {e}")
    # the app's wait file always goes: it is no longer compiled, it may name a volume just removed, and the next run
    # writes it again from the records of whatever was kept; its record folder and the copies set aside go when
    # every store went
    if stores:
        tail = (f"data/.moves/{aid}", f"data/.moves/aside/{aid}") if not kept else ()
        for p in (f"data/.moves/wait/{aid}.yml",) + tail:
            full = os.path.join(REPO, p)
            try:
                if os.path.isdir(full) and not os.path.islink(full):
                    shutil.rmtree(full)
                elif os.path.lexists(full):
                    os.remove(full)
                else:
                    continue
                removed.append(p)
            except OSError as e:
                failed.append(f"{p}: {e}")
    return removed, failed


def _carry_in(aid, src):
    """The app's data, from the office that exported it: fetched over the link, then restored into
    the instance that has just come up here. None when it arrived whole, else the reason."""
    ok, pulled = _data_job("pull", office=src["office"], name=src["archive"])
    if not ok:
        return f"the app's data could not be fetched from {src['office']}: {_said(pulled)}"
    ok, restored = _data_job("import", path=pulled["out"], app=aid)
    if not ok:
        return f"the app's data arrived and could not be restored: {_said(restored)}"
    return None


def _wait_ready(services, seconds):
    """Wait until the app's own containers answer — by the ONE definition of that (`_app_runtime`)."""
    deadline = time.time() + seconds
    _CIDX["at"] = 0.0                # an index read before this change began says nothing about it
    while True:
        rt = _app_runtime(services, _container_index(), True)
        if not services or (rt["state"] == "running" and rt["health"] == "healthy"):
            return True
        if time.time() >= deadline:
            return False
        time.sleep(3)


def _was_enabled(aid):
    """Whether the state file called this app enabled BEFORE a change — True when that cannot be told, so
    the frame gate never switches off an app it cannot prove was off (#63)."""
    try:
        return _disposition(_load_state().get(aid)) == "enabled"
    except Exception:                                    # noqa: BLE001
        return True


def _core_waits(aid):
    """Whether this part of a new office was left for the setup wizard and never decided here (DGO-3804): a new office starts
    from platform.state.core.yaml, whose rows are `{ enabled: false }`, and the product's own default has it on. A row a
    person or the office wrote carries `state` or `by`, and stays what it says. False when it cannot be told."""
    try:
        entry = _load_state().get(aid)
        if not isinstance(entry, dict) or entry.get("enabled") is not False or "state" in entry or "by" in entry:
            return False
        return _disposition(_product_default().get(aid)) == "enabled"
    except Exception:                                    # noqa: BLE001
        return False


def _product_default():
    """The rows a new office is given by the product: platform.state.default.yaml's apps."""
    with open(os.path.join(REPO, "platform.state.default.yaml"), encoding="utf-8") as f:
        return (yaml.load(f, Loader=_LOADER) or {}).get("apps") or {}


def _setup_asked():
    """What the setup wizard opens with already ticked (DGO-3804): what was asked for this office when it was installed
    (DGO_SETUP_APPS in .env — app ids, or a business template's), and, where the office started from the core
    (`first_setup: default`, lib.sh start_from_core), the rest of the base; with nothing asked, the rest of what the
    product gives a new office. A phone starts from the core without that word: what it leaves out stays out."""
    asked = [w for w in re.split(r"[\s,]+", _env_value("DGO_SETUP_APPS").lower())
             if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", w)]
    waits = []
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            if (yaml.load(f, Loader=_LOADER) or {}).get("first_setup") == "default":
                waits = [aid for aid in _product_default() if _core_waits(aid)]  # any app's row, not only the base's
    if asked:
        base = {m.get("id") for m in _load_manifests() if m.get("_root") == "platform-base"}
        waits = [aid for aid in waits if aid in base]
    return list(dict.fromkeys(waits + asked))


def _was_named(aid):
    """Whether the state file named this app BEFORE a change (or the compiler runs it unless told otherwise) — True
    when that cannot be told: a switch-on is a first one only when it is proved so."""
    try:
        with open(STATE, encoding="utf-8") as f:
            apps = (yaml.safe_load(f) or {}).get("apps") or {}
        return aid in apps or aid in _ON_UNLESS_SAID
    except Exception:                                    # noqa: BLE001
        return True


def _frame_gate(aid, m, was_on, step):
    """#63: may the console show this app inside itself? Asked once it answers (platform/manager/framecheck.py,
    read from the mounted checkout). FRAME_GATE (.env): warn (default) records the verdict and says so; refuse
    marks a NEW app's refusal for `_apply` to switch it off again; off asks nothing. None when there is
    nothing to ask or the checker cannot run — a check that cannot run never stops an enable."""
    try:
        import framecheck
    except Exception:                                    # noqa: BLE001
        return None
    try:
        if framecheck.mode() == "off" or not framecheck.targets(aid, m):
            return None
        step("frame")
        return framecheck.gate(aid, m, "enable", was_enabled=was_on)
    except Exception as e:                               # noqa: BLE001
        print(f"frame-check {aid}: could not run ({type(e).__name__}: {e})", flush=True)
        return None


# ── go-live: an enable is not finished until the app is usable from outside and shows in the console the owner
#    opens (DGO-3525, msg 5109). He asked for an app and it was enabled, its certificate was self-signed and its
#    tile was absent from his main office: he had to report it. The bring-up therefore ends in a CHECK, not in
#    «the containers answered»: every public origin of the app must answer HTTPS with a certificate a browser
#    trusts for the name (one wildcard per office, DGO-2614/3523), and the app's tile must be in the console's
#    /api/modules. A failure is the enable's failure and names what he would have seen.
GO_LIVE_S = float(os.getenv("APP_GO_LIVE_S", "45"))     # an order on a fresh name may still be on its way
GO_LIVE_EVERY = 5.0


def _go_live_urls(m):
    """The app's public origins — one per routing entry that is not a .localhost twin (the same host
    `_public_origin` gives the screens): an app that is only local needs no public certificate."""
    aid = str(m.get("id") or "")
    out = []
    for r in m.get("routing") or []:
        if not isinstance(r, dict):
            continue
        host = str(r.get("host") or "").strip()
        if not host:
            continue
        sso = r.get("sso") if isinstance(r.get("sso"), dict) else {}
        url = _public_origin(aid, host, sso.get("base_url_env"))
        if not _is_localhost(url) and url not in out:
            out.append(url)
    return out


def _cert_problem(url, timeout=8.0):
    """None when HTTPS at this origin answers with a certificate a browser trusts for the name; else why."""
    p = urllib.parse.urlsplit(url)
    host, port = p.hostname or "", p.port or 443
    if not host:
        return "no host in %s" % url
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            with ctx.wrap_socket(s, server_hostname=host) as t:
                t.getpeercert()
    except ssl.SSLCertVerificationError as e:
        return "the certificate at %s is not trusted (%s)" % (url, getattr(e, "verify_message", "") or str(e)[:120])
    except (OSError, ssl.SSLError) as e:
        return "HTTPS at %s did not answer (%s)" % (url, str(e)[:120])
    return None


def _tile_problem(want, timeout=10.0):
    """None when the console the owner opens lists this app's tile(s) — its routing's module ids, as
    /api/modules names them; else why."""
    want = [want] if isinstance(want, str) else [w for w in want if w]
    if not want:
        return None
    st, data = _call("GET", f"{CONSOLE_URL}/api/modules", timeout=timeout)
    if st != 200:
        return "the console did not list its modules (HTTP %s)" % st
    ids = {str(x.get("id")) for x in (data.get("modules") or []) if isinstance(x, dict)}
    missing = [w for w in want if w not in ids]
    return None if not missing else "its tile is not in the console's modules (/api/modules): " + ", ".join(missing)


# …and the console the owner opens is often not this office's own: an office of the herd shows its apps on the herd's
#    hub (apps/computers/herd.yaml `hub:`/`hub_console:` — his phone's console), through the link, only as far as this
#    office gives the hub. «נוכחות» was enabled on the HP and its tile was in the HP's console, and the hub never had
#    it: `give.hp-laptop.vps1` did not name it (DGO-3522, msg 5107). So an enable also asks this office's link
#    catalog what the hub is given, as the hub's own door asks it (`x-dgo-office`). The address is the link app's to
#    give (its app.json `contributes.env`, as it gives security its own): an office with no link app has no hub.
#    STAGED (AGENTS.md rule 8): an office may narrow the hub on purpose (the Dell gives the public hub nothing; the HP
#    a list), so a gap is never the enable's failure until every office's map has been read against it — it is in
#    the enable's answer (`hub`) and its log; `refuse` makes it the failure; `off` asks nothing.
#    GIVEN, NOT ONLY SAID (DGO-3525, msg 5109: «מישהו מבקש יישום וזה פשוט עובד לו»): on an office whose .env says
#    APP_GO_LIVE_HUB=give (the HP, where the owner's apps are made; `warn` is the default, so the MacBook's and the
#    Dell's narrow lines never grow by themselves), an app switched on here FOR THE FIRST TIME — this office's state
#    never named it — that the hub is not given is named in this office's `give:` line toward the hub by the enable
#    itself: the line a person wrote by hand for «נוכחות», «ארכיטקטורה», «מחשבון» and «קדימה». The enable then waits
#    until the hub frames each of its tiles under a certificate a browser trusts (the hub reads this office's catalog
#    every 60 s, then orders that name's certificate; before it the phone meets «TRAEFIK DEFAULT CERT»): `hub_live`
#    carries the tile's link on the main console. An app this office named before stays only said — held from the
#    hub on purpose (accounting, DGO-3545) or by a decision someone made. `refuse` gives as `give` does, then fails.
#    The mode is read from .env at each enable (the container has no env_file); anything else is `warn`.
LINK_CATALOG_URL = os.getenv("APP_GO_LIVE_HUB_CATALOG", "").strip()
HUB_GATE = (os.getenv("APP_GO_LIVE_HUB") or "").strip().lower()      # the container's own word wins, when it has one
HUB_MODES = ("off", "warn", "give", "refuse")
# the hub applies new remote apps at most once per 10 minutes (apps/dgo-extend/projection.py APPLY_MIN_SECONDS, 600):
# a second new app inside that window waits it out, then the 60 s pass, then the certificate order (measured: a give
# at 05:38 was «pending» on vps1 until its 05:42 pass)
HUB_LIVE_S = float(os.getenv("APP_GO_LIVE_HUB_S", "780"))
HUB_GIVE_S = 15.0                   # the link app reads the herd file again at its next answer
_HERD_WRITE = threading.Lock()      # two enables naming two apps in one line must not lose one


def _hub_mode():
    """APP_GO_LIVE_HUB as this office says it now — `warn` when it says nothing, or nothing it knows."""
    mode = HUB_GATE or _env_value("APP_GO_LIVE_HUB").lower()
    return mode if mode in HUB_MODES else "warn"


def _herd_names(entries, who):
    """The keys of `entries` (herd.yaml `offices:`) whose key or `aliases` is `who`, lower-cased."""
    out = set()
    for k, o in (entries.items() if isinstance(entries, dict) else ()):
        aliases = o.get("aliases") if isinstance(o, dict) else None
        names = {str(k).lower()} | ({str(a).lower() for a in aliases} if isinstance(aliases, list) else set())
        if who and who in names:
            out.add(str(k).lower())
    return out


def _hub_target(aid, m):
    """The herd's hub this app must reach — {doc, me, mine, hub, hubs, console} — or None when it need not, or nothing
    can be said: no link app here, this office is not one of the herd's own (a client's owner opens its own console; a
    client named like one of ours says another DGO_HERD), it IS the hub, the app is one every office runs (`base`,
    `per_office`: the hub has its own), or an admin app or a copy of one (`admin_apps`: on the hub only by a line
    someone wrote)."""
    if not LINK_CATALOG_URL:
        return None
    try:
        with open(os.path.join(REPO, "apps", "computers", "herd.yaml"), encoding="utf-8") as f:
            doc = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(doc, dict):
        return None
    herd = _env_value("DGO_HERD")
    if herd and herd.lower() != str(doc.get("herd") or "").strip().lower():
        return None
    me = _env_value("DGO_OFFICE_ID").lower()
    mine = _herd_names(doc.get("offices"), me)
    hubs = _herd_names(doc.get("offices"), str(doc.get("hub") or "").strip().lower())
    if not mine or not hubs or mine & hubs:
        return None
    everywhere = set(doc.get("base") if isinstance(doc.get("base"), list) else []) | \
        set(doc.get("per_office") if isinstance(doc.get("per_office"), dict) else {})
    admin = set(doc.get("admin_apps") if isinstance(doc.get("admin_apps"), list) else [])
    if aid in everywhere or aid in admin or str((m or {}).get("instance_of") or "") in admin:
        return None
    hub = sorted(hubs)[0]
    return {"doc": doc, "me": me, "mine": mine, "hub": hub, "hubs": hubs,
            "console": str(doc.get("hub_console") or "").strip().lower()}


def _hub_given(t, timeout=10.0):
    """The app ids this office's link catalog gives the hub `t` names, as the hub's own door asks it — or None when the
    catalog did not answer (no verdict)."""
    hub = t["hub"]
    try:
        req = urllib.request.Request(LINK_CATALOG_URL, headers={"x-dgo-office": hub})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        app.logger.warning("go-live: the link catalog answered %s for the hub %s: %s", e.code, hub,
                           (e.read() or b"")[:300].decode("utf-8", "replace"))
        return None
    except Exception as e:                               # noqa: BLE001 — a link app mid-restart says nothing
        app.logger.warning("go-live: the link catalog did not say what the hub %s is given (%s)", hub, e)
        return None
    rows = data.get("apps") if isinstance(data, dict) else None
    return {str(a.get("app") or "") for a in (rows if isinstance(rows, list) else []) if isinstance(a, dict)}


def _hub_line(t):
    return "apps/computers/herd.yaml give.%s.%s" % (t["me"], t["hub"])


def _hub_problem(aid, m, timeout=10.0):
    """None when the herd's hub is given this app by this office, or need not be (`_hub_target`), or this office
    gives the hub nothing at all (narrowed so on purpose), or the catalog did not answer. Else why, and the line."""
    t = _hub_target(aid, m)
    given = _hub_given(t, timeout) if t else None
    if not given or aid in given:
        return None
    return ("its tile is not in the owner's main console %s: this office does not give it to the hub %s — name it "
            "in %s" % (t["console"] or t["hub"], t["hub"], _hub_line(t)))


def _give_hub(t, aid):
    """Name `aid` in this office's line toward the hub — herd.yaml `give.<this office>.<hub>`, either side by its name
    or an alias, as apps/dgo-extend/give.py reads it. (None, the line as written) — or (why it was not, None).

    Text, never a re-dump: the file is the herd's commented declaration, so the name goes in right after that list's
    `[` and every other byte stays; the result is parsed again and written only when exactly that list grew by exactly
    that name. Written beside and renamed over, with the file's owner and mode — the checkout's user edits it next, and
    commits it with the app. The link app sees it at its next answer (it mounts the folder: a new inode is seen)."""
    path = os.path.join(REPO, "apps", "computers", "herd.yaml")
    with _HERD_WRITE:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            st = os.stat(path)
            before = yaml.safe_load(text) or {}
        except (OSError, yaml.YAMLError) as e:
            return "the herd file could not be read (%s)" % e, None
        table = before.get("give") if isinstance(before, dict) else None
        offices = before.get("offices") if isinstance(before, dict) else None
        lines = [(g, p) for g, peers in (table.items() if isinstance(table, dict) else ())
                 if _herd_names(offices, str(g).lower()) & t["mine"] and isinstance(peers, dict)
                 for p, items in peers.items()
                 if _herd_names(offices, str(p).lower()) & t["hubs"] and isinstance(items, list)]
        if len(lines) != 1:
            return "%s lines in the herd file give this office's apps to the hub as a list" % (len(lines) or "no"), None
        giver, peer = lines[0]
        line = "apps/computers/herd.yaml give.%s.%s" % (giver, peer)
        if aid in before["give"][giver][peer]:
            # named, and still not given (a key the link app refuses, an exclusion): a second name changes nothing
            return "%s names it already, and the link catalog does not give it" % line, None
        rows = text.split("\n")
        top = next((i for i, r in enumerate(rows) if re.match(r"give:\s*(#.*)?$", r)), None)
        at = None
        if top is not None:
            g_at = g_ind = None
            for i in range(top + 1, len(rows)):
                r = rows[i]
                if not r.strip() or r.lstrip().startswith("#"):
                    continue
                ind = len(r) - len(r.lstrip())
                if ind == 0:
                    break                                # the next top-level key: `give:` ended
                if g_at is None:
                    if re.match(r"\s+%s:\s*(#.*)?$" % re.escape(str(giver)), r):
                        g_at, g_ind = i, ind
                    continue
                if ind <= g_ind:
                    break                                # the giver's block ended
                hit = re.match(r"(\s+%s:\s*\[)" % re.escape(str(peer)), r)
                if hit:
                    at = (i, hit.end())
                    break
        if at is None:
            return "%s is not a [list] the enable can add to" % line, None
        i, col = at
        rest = rows[i][col:]
        rows[i] = rows[i][:col] + aid + ("" if rest.lstrip().startswith("]") else ", ") + rest
        new = "\n".join(rows)
        try:
            after = yaml.safe_load(new)
        except yaml.YAMLError as e:
            return "adding the name would break the herd file (%s)" % e, None
        grown = after.get("give", {}).get(giver, {}).get(peer) if isinstance(after, dict) else None
        if grown != [aid] + before["give"][giver][peer]:
            return "%s did not take the name cleanly" % line, None
        after["give"][giver][peer] = before["give"][giver][peer]
        if after != before:
            return "adding the name would change more than %s" % line, None
        tmp = path + ".give.%d" % os.getpid()
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(new)
            try:
                os.chown(tmp, st.st_uid, st.st_gid)
            except OSError:
                pass                                     # not root here: the file is ours already
            os.chmod(tmp, st.st_mode & 0o7777)
            os.replace(tmp, path)
        except OSError as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return "the herd file could not be written (%s)" % e, None
    app.logger.warning("go-live %s: named in %s — the owner's main console", aid, line)
    return None, line


def _hub_aliases(m):
    """The aliases the hub frames this app's tiles under — embedded tiles only (an external one opens its own host):
    the hub's tile is `<alias>.<office>` (apps/dgo-extend/catalog.py shared_host)."""
    out = []
    for r in m.get("routing") or []:
        mod = r.get("module") if isinstance(r, dict) and isinstance(r.get("module"), dict) else None
        if not mod or mod.get("tile") is False or not mod.get("alias") or mod.get("embed", True) is False:
            continue
        if str(mod["alias"]) not in out:
            out.append(str(mod["alias"]))
    return out


def _hub_go_live(aid, m, new=False):
    """(problem, live) on the owner's main console when that is the herd's hub: `problem` a sentence or None; `live`
    {console, tiles: [the tile's link there], given?} once the hub frames every tile of the app under a certificate a
    browser trusts — what he opens, which is what «done» is measured on — or {unchecked: why} when this office is the
    herd's and nothing could be said (never the enable's failure; `dgo apps up` does not call that live). A NEW app
    (`new`: this office's state never named it) the hub is not given is given here under `give`/`refuse`; see the
    note above HUB_GATE. (None, None): there is no main console to reach for this app from here."""
    mode = _hub_mode()
    if mode == "off" or not _go_live_tiles(aid, m):
        return None, None
    wrote = None
    try:
        t = _hub_target(aid, m)
        if not t:
            return None, None
        given = _hub_given(t)
        if given is None:
            return None, {"unchecked": "this office's link catalog did not say what the hub %s is given" % t["hub"]}
        if not given:
            return None, None                            # this office gives the hub nothing: narrowed so on purpose
        if aid not in given:
            said = ("its tile is not in the owner's main console %s: this office does not give it to the hub %s — "
                    "name it in %s" % (t["console"] or t["hub"], t["hub"], _hub_line(t)))
            if not new or mode == "warn":
                app.logger.warning("go-live %s (%s): %s", aid, mode, said)
                return said, None
            why, wrote = _give_hub(t, aid)
            if why:
                return "%s — the enable could not: %s" % (said, why), None
            end = time.time() + HUB_GIVE_S
            while aid not in (_hub_given(t) or ()):
                if time.time() >= end:
                    return ("named in %s, and this office's link catalog does not give it to the hub %s yet"
                            % (wrote, t["hub"]), {"given": wrote})
                time.sleep(1.0)
        aliases = _hub_aliases(m) if t["console"] else []
        # what he opens: the console's own link, `/go/<alias>.<office>` (console/links.py, G95) — the shell's route
        # for the tile, past the sign-in
        live = {"console": t["console"], "tiles": ["https://%s/go/%s.%s" % (t["console"], a, t["me"]) for a in aliases],
                **({"given": wrote} if wrote else {})}
        hosts = ["https://%s.%s.%s" % (a, t["me"], t["console"]) for a in aliases]
        # only a name given just now waits for the hub's pass and its certificate order; one given before is read once
        end = time.time() + (HUB_LIVE_S if wrote else 0.0)
        while True:
            problems = [p for p in (_cert_problem(u) for u in hosts) if p]
            if not problems:
                return None, live
            if time.time() >= end:
                return ("not live on the owner's main console %s%s: %s"
                        % (t["console"], " after %ds" % int(HUB_LIVE_S) if wrote else "", "; ".join(problems)), live)
            time.sleep(min(GO_LIVE_EVERY * 2, max(0.0, end - time.time())))
    except Exception as e:                               # noqa: BLE001 — a check that cannot run never stops an enable
        app.logger.warning("go-live: the hub check could not run for %s (%s)", aid, e)
        return None, {"unchecked": "the hub check could not run (%s)" % e, **({"given": wrote} if wrote else {})}


def _hub_gate(aid, m):
    """The hub's verdict for an app that has a tile and was on already — a sentence or None — unless APP_GO_LIVE_HUB
    is `off`: `_hub_go_live`'s, which never writes for such an app."""
    return _hub_go_live(aid, m)[0]


def _go_live(aid, m):
    """None when the app is LIVE — every public origin answers with a trusted certificate and its tile is in
    the console — else one sentence saying what the owner would see wrong. A certificate order still on its
    way is waited for, up to GO_LIVE_S; an app that declares no module has no tile to ask for."""
    urls = _go_live_urls(m)
    deadline = time.time() + GO_LIVE_S
    while True:
        problems = [p for p in (_cert_problem(u) for u in urls) if p]
        if not problems:
            break
        if time.time() >= deadline:
            return "; ".join(problems)
        time.sleep(min(GO_LIVE_EVERY, max(0.0, deadline - time.time())))
    tiles = _go_live_tiles(aid, m)
    return _tile_problem(tiles) if tiles else None


def _go_live_tiles(aid, m):
    """The tile ids this app's manifest declares, by the compiler's own rules (reconcile's console.modules):
    a routing entry with a module that is not `tile: false`, is embedded (`alias`, `embed` not False) or is
    external on a host; its id is `module.id`, else the app's own id."""
    out = []
    for r in m.get("routing") or []:
        if not isinstance(r, dict):
            continue
        mod = r.get("module") if isinstance(r.get("module"), dict) else None
        if not mod or mod.get("tile") is False:
            continue
        alias = mod.get("alias")
        embedded = bool(alias) and mod.get("embed", True) is not False
        external = bool(mod.get("external")) and bool(r.get("host"))
        if not embedded and not external:
            continue
        tid = str(mod.get("id") or aid)
        if tid not in out:
            out.append(tid)
    return out


def _apply(aid, m, enable, step=lambda _name: None, patience=-1, restore=None):
    """One lifecycle change, start to finish. Returns (payload, http status).

    ENABLING IS THE WHOLE BRING-UP of that app, in the order `dgo run` gives every app: the
    providers it cannot run without (started, or brought up when they have no container — DGO-1496), its
    `prepare` hook, its containers (created through scripts/dc when they do not exist), a wait until
    they answer, sign-in for its host, its `onboard` hook, its automations. It used to stop at
    "containers created", so an
    app installed from this screen — or by a linked office, through this API — was running and not
    usable until somebody ran `dgo run` on the machine (measured 2026-10-05: the MacBook's agent
    could enable project-pln on hp-laptop over the link and could not bootstrap it, and asked the
    owner for SSH). A machine nobody can type on is exactly where this plane is the only hand.

    The lock covers what two changes could corrupt between them — the state file, the compile, the
    compose project. The wait and the app's own bootstrap run after it: they concern one app, and
    `_JOBS` already keeps a second change away from that app. An enable takes it twice: for the state
    and the compile, and — after its providers came up, outside it — for its own prepare and
    containers. `patience` is how long a caller that answers a person may wait for the lock (-1: a
    job, which waits its turn; every enable is one).

    `restore` ({office, archive}) makes it a bring-up WITH THE APP'S DATA, which is what arriving
    from another office means: once the fresh instance answers, its data is fetched and restored
    (`_carry_in`), the instance is waited for again, and only then is `onboard` run — on the data
    that arrived, so an app's first-run bootstrap never mints an owner or a key for an instance
    that is about to be replaced by one that already has them.
    """
    services = _services_of(m)
    # the app's OWN allowance for a first start (the number its Progressing condition is judged by)
    allowance = int(m.get("progress_deadline_seconds") or DEFAULT_PROGRESS_DEADLINE)
    hooks, acted, created, errs, needed, providers_down = {}, [], [], [], [], []
    providers_up, prov_blueprints = [], {}
    def busy():
        return ({"error": "another app is being brought up — try again when it is done", "id": aid,
                 "busy": sorted(a for a, j in list(_JOBS.items()) if not j["finished"].is_set())}, 409)
    if not _LIFECYCLE.acquire(timeout=patience):
        return busy()
    try:
        step("state")
        # whether it was ON before this change: the frame gate never takes down an app that was running
        was_on = _was_enabled(aid) if enable else True
        # …and whether this office ever named it: only a FIRST switch-on is given to the herd's hub (DGO-3525)
        was_named = _was_named(aid) if enable else True
        # writes either form, so an entry already migrated to `{ state: ... }` is updated too
        if not _set_disposition(aid, "enabled" if enable else "disabled"):
            # the desired state did not change hands, so nothing after this may: containers started for an app
            # the state file still calls disabled run until it is switched off (here or `dgo apps disable`) —
            # `dgo run` starts what is on and stops nothing (`dgo status` names them as drift)
            return {"error": "the desired state could not be written (see this service's log)", "id": aid}, 500
        try:
            _render()
        except Exception as e:
            return {"error": f"recompile failed: {e}", "id": aid}, 500
        # the app's services as THIS compile has them: the parts it does not run are known only once it is compiled
        # (.generated/parts.off names the parts of compiled apps alone), and an enable that waited on the list taken
        # before waited its whole allowance for services no compose project has (DGO-2542, the second reader). A
        # switch-off finds every service of it: an app this compile left out has no part in parts.off any more.
        services = _services_of(m)
        # …and a part this compile switched off along with it (Meet's going takes apitools' speech engine) is stopped
        # now: its container is in no compose project any more (DGO-2542, the third reader)
        for e in _stop_off_parts(acted):
            app.logger.warning("%s: %s", aid, e)
        if not enable:
            step("containers")
            # SWITCHED OFF IS NOT STOPPED when an enabled app requires this one. The compiler keeps a
            # required provider's services in the compiled office whatever its own line says (drive
            # requires supabase's object store), and the next `dgo run` starts them again — so
            # stopping them here only broke the app that needs them until somebody ran it. The line is
            # written, the containers stay, and the answer says who keeps them.
            needed = _required_by(aid)
            for c in _app_containers(services):
                if needed or c.status != "running":
                    continue
                try:
                    c.stop(timeout=20); acted.append(c.name)
                except Exception as e:
                    return {"error": f"docker stop {c.name}: {e}", "id": aid}, 500
    finally:
        _LIFECYCLE.release()
    # THE PROVIDERS FIRST, as `dgo run` and `dgo update` order them: an app whose provider is down
    # cannot answer, and its own `prepare` may need it. A stopped one is started; one that has no
    # container is brought up by the bring-up `dgo update` runs (DGO-1496, `_bring_up_providers`).
    # OUTSIDE the lock: a provider's bring-up is as long as its first start (its images, its wait, its
    # hooks), and holding the lock that long kept every other change out — a switch-off answered 409,
    # `dgo run`'s converge timed out. `dgo update` brings a provider up with no lock at all. Before
    # c49b19fb this step came after a healthy wait, so it never ran for exactly the app that needed it
    # (Exampleu, 2026-11-08: the wizard enabled drive, supabase had never been created, drive waited its
    # 600 s, and the job named nothing).
    if enable:
        prov = _bring_up_providers(aid, services, step)
        acted += prov["acted"]; providers_down = prov["down"]; errs += prov["errs"]
        hooks.update(prov["hooks"])
        providers_up = prov["up"]
        if prov["signin"]:
            # a provider brought up gates a host: sign-in learns it now, whatever becomes of the app itself
            step("signin")
            hooks["signin"] = _signin_refresh()
        # its automations come with it, as the app's own come with the app below (`reconcile_once` imports
        # what is missing only when `dgo run` asks it to) — the workflows THIS office holds, by the rule the
        # converge follows (`_workflow_apps`: a provider whose row gives them to another office keeps them there)
        # …not while the app is held: a provider's workflows may call the one that did not come up
        held_here = _workflow_apps()[0] if providers_up and not errs else None
        for pid in (providers_up if not errs else []):
            if held_here is not None and pid not in held_here:
                continue
            r = _blueprint_apply(pid, True)
            if r:
                prov_blueprints[pid] = r
    # a provider it needs did not come up: nothing of its own is started, since it could not answer
    # (its line stays `enabled`, as for a failed install, and enabling it again tries again)
    held = enable and bool(errs)
    if enable and not held:
        # its own lock first (a bring-up of THIS app as another enable's provider is not run beside its own
        # prepare and containers), then the lifecycle's — always in that order
        mine = _app_lock(aid)
        mine.acquire()
        if not _LIFECYCLE.acquire(timeout=patience):
            mine.release()
            return busy()
        try:
            step("prepare")
            hooks["prepare"] = _run_hook(m, "prepare", 600)
            step("containers")
            containers = _app_containers(services)
            have = {c.labels.get("com.docker.compose.service") for c in containers}
            for c in containers:
                if c.status == "running":
                    continue
                try:
                    c.start(); acted.append(c.name)
                except Exception as e:
                    return {"error": f"docker start {c.name}: {e}", "id": aid}, 500
            # enabling an app whose containers don't exist (a gallery install or a previously-uninstalled
            # app) CREATES them — that is what makes "install" work, not just "start". Core apps never
            # reach this: `_lifecycle` refuses them before anything is written.
            if have != set(services):
                created, errs = _install(aid)
        finally:
            _LIFECYCLE.release()
            mine.release()
    late = f"the app's containers did not all answer within {allowance}s"
    if enable and not errs:
        step("health")
        if not _wait_ready(services, allowance):
            errs.append(late + (f" — the providers it needs are not up: {', '.join(providers_down)}"
                                if providers_down else ""))
    if enable and restore and not errs:
        step("restore")
        problem = _carry_in(aid, restore)
        if problem:
            errs.append(problem)
        elif not _wait_ready(services, allowance):
            errs.append(late + " after its data was restored")
    frame = None
    if enable and not errs:
        # may the console show it inside itself? (#63) — before its bootstrap, so a refused NEW app is
        # switched off again through this same plane (state, compile, containers, automations)
        frame = _frame_gate(aid, m, was_on, step)
        if frame and frame.get("refuse"):
            off, _code = _apply(aid, m, False, step)
            return ({"ok": False, "id": aid, "enabled": False, "error": frame["sentence"], "frame": frame,
                     "switched_off": bool(off.get("ok"))}, 409)
    if enable and not errs:
        # one refresh serves every compiled host: when a provider's already ran AND succeeded, it served this
        # one too; one that failed is tried again now, for this app's host
        early = hooks.get("signin")
        if not (early and early.get("rc") == 0) and any((r or {}).get("auth", "sso") == "sso" for r in m.get("routing") or []):
            step("signin")
            hooks["signin"] = _signin_refresh()
        step("onboard")
        hooks["onboard"] = _run_hook(m, "onboard", allowance + 600)
    # automations follow the app: imported on enable, removed on disable — but a provider switched
    # off while an enabled app still needs it KEEPS its workflows too, for the same reason its
    # containers stay (see `needed`, computed above): unpushing them would strand the dependent
    # (disabling INDOX while chat needs indox-api would delete the 69 workflows chat's flows call).
    if not enable and needed:
        blueprint = {"kept": f"required by {', '.join(needed)}"}
    elif held:
        # not imported for an app that was not started: an active schedule would fire at nothing (Exampleu's
        # first run: INDOX's scheduler failed 46 times against an app that was not there)
        blueprint = {"held": "the app was not started"}
    else:
        step("automations")
        blueprint = _blueprint_apply(aid, enable)
    if enable and not errs:
        # the app is up and bootstrapped — is it LIVE? A bad certificate or a missing tile is the enable's own
        # failure, said here and not by the owner (DGO-3525, msg 5109)
        step("go-live")
        live = _go_live(aid, m)
        if live:
            errs.append("go-live: " + live)
    # …and on the owner's main console, when that is the herd's hub (DGO-3522): a new app is given it and waited for
    # (DGO-3525) — `hub_live` is its link there; a gap is said in `hub`, the enable's failure only under
    # APP_GO_LIVE_HUB=refuse
    hub, hub_live = _hub_go_live(aid, m, new=not was_named) if enable and not errs else (None, None)
    if hub and _hub_mode() == "refuse":
        errs.append("go-live: " + hub)
    rt = _app_runtime(services, _container_index(), enable)
    # ok reflects what happened. It was hardcoded True, so a wholly failed install returned HTTP
    # 200 with ok=True and the UI reported success, while create_errors was read by nobody.
    return ({"ok": not errs, "id": aid, "enabled": enable, "acted": acted, "created": created,
             "create_errors": errs, "blueprint": blueprint, "required_by": needed,
             "providers_down": providers_down, "providers_up": providers_up,
             **({"provider_blueprints": prov_blueprints} if prov_blueprints else {}),
             "restored": restore if (restore and not errs) else None,
             "hooks": {k: v for k, v in hooks.items() if v},
             **({"frame": frame} if frame else {}), **({"hub": hub} if hub else {}),
             **({"hub_live": hub_live} if hub_live else {}), **rt}, 200 if not errs else 500)


# A bring-up — and a move, which contains one — is a JOB: it is as long as its slowest part, an image nobody has built yet (ten
# minutes and more on a laptop), a database's first start, an app's own bootstrap. The call used to be
# synchronous behind a 120 s worker timeout and a 40 s console proxy, so the one install that mattered
# most ended as a gateway error while the work went on unseen. Now the call answers as soon as the
# work is DONE or after `BRINGUP_WAIT_S`, whichever is first: 202 with the step it is at means "still
# going", and `GET /api/apps/<id>/job` then answers exactly what the call would have — 202 again, or
# the result with its status. One table, in ONE process (see the Dockerfile's `-w 1`).
BRINGUP_WAIT_S = 20
_JOBS = {}          # app id -> its latest job: {step, started, finished, result, code}


def _job_answer(aid, job, wait=0):
    if job["finished"].wait(wait):
        return jsonify(**job["result"]), job["code"]
    return jsonify(ok=True, id=aid, state="running", step=job["step"],
                   seconds=int(time.time() - job["started"])), 202


def _being_brought_up(aid):
    """The 409 for a change to an app whose bring-up is still running, or None."""
    job = _JOBS.get(aid)
    if not job or job["finished"].is_set():
        return None
    return jsonify(error="the app is being brought up — wait for it to finish", id=aid,
                   state="running", step=job["step"]), 409


def _start_job(aid, work):
    """Run `work(step)` -> (payload, status) as this app's job, and return the job."""
    job = _JOBS[aid] = {"step": "queued", "started": time.time(),
                        "finished": threading.Event(), "result": None, "code": None}

    def run():
        try:
            job["result"], job["code"] = work(lambda name: job.update(step=name))
        except Exception as e:                       # never leave a job that says "running" forever
            job["result"], job["code"] = {"error": f"{type(e).__name__}: {e}", "id": aid}, 500
        job["finished"].set()

    threading.Thread(target=run, daemon=True, name=f"job-{aid}").start()
    return job


def _lifecycle(aid, enable, restore=None):
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    if m.get("_root") == "platform-base":
        # layer 1-2 = core platform. Disabling traefik/redis/authentik/... breaks the stack (and
        # the control plane itself). The catalog marks these `core`; the UI hides the controls, and
        # the API refuses them as defence in depth. One thing is a repair and no change: a part of the core this
        # office declares on and that has nothing running is brought up. The staging office had `machine` on and no
        # container of it, so nobody watched its disk, and the one verb for it was refused (DGO-4253). The other is a
        # part this office has never been given yet: the setup wizard brings it (DGO-3804).
        if not (enable and restore is None and (_core_waits(aid) or (_was_enabled(aid)
                and _app_runtime(_services_of(m), _container_index(), True)["state"] == "stopped"))):
            return jsonify(error="core platform app — protected from lifecycle changes", id=aid), 403
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    if not enable:
        busy = _being_brought_up(aid)
        if busy:
            return busy
        payload, code = _apply(aid, m, False, patience=BRINGUP_WAIT_S)
        return jsonify(**payload), code
    job = _JOBS.get(aid)
    if not job or job["finished"].is_set():          # a second "enable" joins the one in flight
        if restore:
            # ARRIVING WITH DATA REPLACES WHAT IS HERE, so it is refused when there is anything here
            # to replace: the archiver empties each of the app's volumes before it fills them. An
            # office that holds this app's data says so and is left alone; removing that data is a
            # separate decision with its own verb (uninstall with purge).
            held = _held_volumes(m)
            if held:
                return jsonify(error="this office already holds data of this app — bringing it from "
                                     "another office would replace it. Remove it here with its data "
                                     "first (uninstall, purge), or choose another office.",
                               id=aid, volumes=held), 409
        job = _start_job(aid, lambda step: _apply(aid, m, True, step, restore=restore))
    return _job_answer(aid, job, BRINGUP_WAIT_S)


def _move(aid, m, to, step, wake=False):
    """This app, with its data, to a linked office — and switched off here only once it is THERE.

    Three steps, each one a verb that already exists: this office's data-management exports the app;
    that office's app-management brings it up from that archive (it fetches it over the link —
    `_carry_in` on its side — and the archiver there compares what arrived with what left, fact by
    fact); this office switches its own copy off. Nothing is deleted anywhere: the app's volumes
    stay here until somebody uninstalls it, so every failure before the last step leaves the app
    running here exactly as it was, and the last step is undone by switching it on again.

    The export is taken from the RUNNING app (its stores have to answer to be read), so what is
    written to it between the export and the switch-off stays on this side. That window is the
    length of the move, and it is the mover's to keep quiet.

    `wake`: an app that is switched off here is switched on for the read — the ordinary bring-up,
    not a second way to start containers — and a move that then fails switches it off again, so
    every failure still leaves the app as it was found. It is asked for, never assumed: starting an
    app is exactly what an office that is moving it away for its weight may not want to do unasked.
    """
    woke = False

    def as_found(answer, code):
        if woke:
            _apply(aid, m, False)
            answer["error"] += " (it was switched on here for the read, and is switched off again)"
        return answer, code

    if wake and _app_runtime(_services_of(m), _container_index(), True)["state"] != "running":
        step("wake")
        here, code = _apply(aid, m, True)
        woke = True
        if code != 200:
            why = here.get("error") or (here.get("create_errors") or [f"HTTP {code}"])[0]
            return as_found({"error": f"the app could not be switched on here to be read: {why}",
                             "id": aid, "here": here}, 500)
    step("export")
    ok, exported = _data_job("export", app=aid)
    if not ok:
        return as_found({"error": f"the app could not be exported here: {_said(exported)}", "id": aid}, 500)
    archive = os.path.basename(exported["out"])
    step("place")
    status, there = _call("POST", _peer(to, f"/{aid}/enable"), {"restore": {"archive": archive}})
    silent = 0
    while status in (202, 0) and silent < 60:        # three minutes of no answer at all ends it
        silent = silent + 1 if status == 0 else 0
        time.sleep(3)
        status, there = _call("GET", _peer(to, f"/{aid}/job"))
    if status != 200:
        why = there.get("error") or (there.get("create_errors") or [f"HTTP {status}"])[0]
        return as_found({"error": f"{to} did not bring the app up with its data — here it is "
                                  f"untouched: {why}", "id": aid, "archive": archive, "there": there}, 502)
    step("off")
    here, code = _apply(aid, m, False)
    return {"ok": code == 200, "id": aid, "moved_to": to, "archive": archive,
            "there": there, "here": here}, code


# ── room: does THIS office have space for an app? ───────────────────────────────────────────────
#
# Asked before an app is placed anywhere — by the apps screen for every office it offers, and by a
# move of the office it is moving to. The office answers about ITSELF: the rule is `admission.py`
# and the facts are read here, from inside this container, which sees the machine's memory and load
# and the engine's disk without any door to the machine.

def _machine_here():
    """This machine as the admission rule reads one, or {} when it cannot be read (the rule then
    refuses, saying the machine was not looked at — never an approval by default)."""
    mem = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    mem[key] = int(rest.split()[0]) * 1024
        load = os.getloadavg()[0]
        free = shutil.disk_usage("/").free      # this container's root is on the engine's own disk
        below = _drive_below_free()
        free = free if below is None else min(free, below)
    except (OSError, ValueError, IndexError):
        return {}
    return {"ncpu": os.cpu_count() or 0, "load": load,
            "memory": {"total": mem.get("MemTotal", 0), "available": mem.get("MemAvailable", 0)},
            "disk": {"available": free}, "host": _host_here()}


def _drive_below_free():
    """Free bytes on the Windows drive that holds this office's virtual disk, or None where there is none or the report
    is older than fifteen minutes. The virtual disk claims room its drive does not have: 801 GB free while C: had 4.8
    (DGO-4813), and an app was admitted by the first number."""
    try:
        doc = json.load(open(os.path.join(REPO, "data", "power", "host.json"), encoding="utf-8"))
        if time.time() - float(doc["updated_at"]) > 900 or not str(doc["vhdx_path"]).lower().startswith("c:"):
            return None
        return int(doc["c_free"]) if int(doc["c_total"]) > 0 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _host_here():
    """The machine UNDER this office's VM, as the office's host-side pass last wrote it
    (`data/power/host.json` — the file the machine screen reads too), or {}: no host-side part
    here, or a report older than fifteen minutes, which is not a measurement any more."""
    try:
        doc = json.load(open(os.path.join(REPO, "data", "power", "host.json"), encoding="utf-8"))
        if time.time() - float(doc["updated_at"]) > 900:
            return {}
        return {"mem_total": int(doc["mem_total"]), "mem_free": int(doc["mem_free"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _app_need(m):
    """What an app asks for, in its own words: `resources` in its manifest, else the limits its own
    compose file gives its services, summed. None when it says neither — an app that declares
    nothing is not an app that needs nothing, and the answer has to say which it is."""
    res = m.get("resources") or {}
    if res.get("memory"):
        return {"memory": res["memory"], "cpus": res.get("cpus") or 0}
    mem = cpus = 0.0
    try:
        doc = yaml.safe_load(open(_compiled_compose(m), encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    for svc in (doc.get("services") or {}).values():
        lim = (((svc or {}).get("deploy") or {}).get("resources") or {}).get("limits") or {}
        mem += admission.mib(lim.get("memory"))
        try:
            cpus += float(lim.get("cpus") or 0)
        except (TypeError, ValueError):
            pass
    return {"memory": f"{mem:.0f}M", "cpus": round(cpus, 2)} if mem else None


@app.get("/api/apps/<aid>/room")
def api_room(aid):
    """Would this app fit on this office right now? `{ok, need, have, problems[], summary}` — the
    refusals are Hebrew sentences with the numbers in them (`admission.check`)."""
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    need = _app_need(m)
    verdict = admission.check(_machine_here(), [{"id": aid, "resources": need or {}}])
    if need is None:
        # disk and load were still judged; memory could not be, and saying "0MB fits" would be a lie
        verdict["undeclared"] = True
        if verdict["ok"]:
            verdict["summary"] = "היישום לא מצהיר כמה זיכרון הוא צריך — נבדקו הדיסק והעומס בלבד"
    return jsonify(id=aid, **verdict)


# The compiler's line for a provider an app's closure pulls in: «<provider>: pulled in as provider of '<cap>' for <app>»
# (reconcile.resolve). Read here until reconcile.pulled_in() — the same reading, on dell-dgo since 5d6f17579 — reaches
# this line through dgo-stable; then this reads that instead.
_PULLED = re.compile(r"^([a-z0-9][a-z0-9-]*): pulled in as provider of '([^']+)' for ([a-z0-9][a-z0-9-]*)$")


@app.get("/api/apps/<aid>/brings")
def api_brings(aid):
    """What switching this app on brings in that this office does not run yet (DGO-3057; the owner, msg 3566: «אם
    מתקינים משהו שצריך אותם אז זה יציע את זה בהתקנה»): `{id, brings: [{id, name, name_en, capability, for, for_name,
    for_name_en}]}`, a provider before the app that needs it — the screen says it before «התקן» goes on.

    The answer is the compiler's own: resolve() rooted at the app, less what resolve() of the office's state runs now.
    An app that requires a capability brings in its provider (chat → indox for `indox-api`, and indox → mail for
    `mail`) — until this only a package's preview said so, and a store card's «התקן» brought them in unsaid. A provider
    whose line this file cannot read (a compiler that words it otherwise than _PULLED) is still said, with capability
    "" — never dropped, which would bring it in unsaid again. 409 `{error, refused}` when the compiler refuses the
    closure (the enable would fail on the same words); 503 when it cannot answer at all (a broken manifest): the
    screen then asks nothing more, as before."""
    if _manifest(aid) is None:
        return jsonify(error="unknown app", id=aid), 404
    if reconcile_mod is None:
        return jsonify(error=f"the compiler is unavailable: {_CATALOG_IMPORT_ERROR}", id=aid), 503
    try:
        cat, state = reconcile_mod.load_catalog(), reconcile_mod.load_state()
        runs, _ = reconcile_mod.resolve(cat, state)
        order, diags = reconcile_mod.resolve(cat, state, roots=[aid]) if aid in cat else ([], [])
    except (Exception, SystemExit) as e:                 # noqa: BLE001 — reconcile exits on a broken catalog
        app.logger.warning("brings %s: %s", aid, e)
        return jsonify(error=f"the compiler could not say: {e}", id=aid), 503
    refused = [line for level, line in diags if level == "error"]
    if refused:
        return jsonify(error="the compiler refuses what this app needs", refused=refused, id=aid), 409
    why = {}
    for level, line in diags:
        m = _PULLED.match(line) if level == "info" else None
        if m:
            why.setdefault(m.group(1), (m.group(2), m.group(3)))

    def names(x):
        t = cat[x].get("title") or {}
        return t.get("he") or t.get("en") or x, t.get("en") or x

    runs, brings = set(runs), []
    for pid in order:
        if pid == aid or pid in runs:
            continue
        if pid not in why:
            app.logger.warning("brings %s: %s is in its closure and no line of the compiler said why", aid, pid)
        cap, user = why.get(pid, ("", aid))
        (he, en), (user_he, user_en) = names(pid), names(user)
        brings.append({"id": pid, "name": he, "name_en": en, "capability": cap,
                       "for": user, "for_name": user_he, "for_name_en": user_en})
    return jsonify(id=aid, brings=brings)


@app.get("/api/apps/<aid>/job")
def api_job(aid):
    job = _JOBS.get(aid)
    if not job:
        return jsonify(error="no bring-up of this app since this service started", id=aid), 404
    return _job_answer(aid, job)


# ── routes ────────────────────────────────────────────────────────────────

@app.post("/api/apps/<aid>/archive")
def api_archive(aid):
    """Reclaim disk WITHOUT losing anything the user cares about.

    Removes the app's containers and its images; keeps every named volume, keeps the manifest in
    the catalog, keeps the tile. This is Android 15's app archiving, and on a single-VPS business
    box disk is the scarce resource — "uninstall it to free space" is the wrong trade because it
    throws away the data. Unarchive re-pulls and starts again.
    """
    if request.headers.get(OFFICE_HEADER) and not _manages():
        # §9: a request that crossed a link cannot write this office's own state — and what to take
        # off this office's disk is this office's decision. `enable` WITH `restore` is the one
        # lifecycle verb a peer has business in (it is how a move places an app here).
        return jsonify(error="a linked office does not archive this office's apps"), 403
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    if m.get("_root") == "platform-base":
        return jsonify(error="core platform app — protected", id=aid), 403
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    busy = _being_brought_up(aid)
    if busy:
        return busy
    needed = _still_needed(aid)
    if needed:
        return needed

    client = docker_sdk.from_env()
    # a removal finds a container a part switched off earlier left behind too (DGO-2542)
    services = _services_of(m) + sorted(_off_part_services(m))
    removed_c, removed_i, errs = [], [], []
    with _LIFECYCLE:
        _blueprint_apply(aid, False)          # automations follow the app out
        for c in _app_containers(services):
            img = None
            try:
                img = c.image.id
            except Exception:
                pass
            try:
                c.remove(force=True); removed_c.append(c.name)
            except Exception as e:
                errs.append(f"{c.name}: {e}")
            if img:
                try:
                    client.images.remove(img, force=False); removed_i.append(img[:19])
                except Exception:
                    pass                       # shared base layers are legitimately still in use
        _set_disposition(aid, "archived")
        try:
            _render()
        except Exception as e:
            errs.append(f"recompile: {e}")
    return jsonify(ok=True, id=aid, archived=True, containers_removed=removed_c,
                   images_removed=removed_i, errors=errs,
                   volumes_kept=_store_volumes(m) + _store_folders(m))


@app.post("/api/apps/<aid>/unarchive")
def api_unarchive(aid):
    """Bring an archived app back: re-create from its compose and start it. Data was never gone."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        return jsonify(error="a linked office does not bring this office's apps back"), 403
    asked, bad = _json_object()
    if bad:
        return bad
    # What this route starts is a second running copy when the herd runs the app on another office — archived here
    # or never here: data kept here does not make two copies one (DGO-1743; its second reader: archive, then
    # «שחזר», started the app the herd had moved to the HP with no question). It asks what enable asks.
    held = _herd_held(aid, asked)
    if held:
        return held
    return _lifecycle(aid, True)


_JSON_KIND = {"list": "an array", "str": "a string", "int": "a number", "float": "a number", "bool": "true"}


def _json_object():
    """(the request's JSON body, None) — or ({}, a refusal) when it is not an object.

    No body, or a falsy one (`[]`, `0`, `""`, `false`), is `{}`, as `get_json(silent=True) or {}` always made it —
    and as the native twin reads a plain switch-on (platform-base/app-management/core `plainSwitchOn`). Any OTHER value
    that is not an object is refused BY NAME, 400: a list, a number or a string reached `.get` and the route
    answered 500 with a traceback in the log (DGO-607 — enable, move, uninstall, catalog preview and install)."""
    body = request.get_json(silent=True) or {}
    if isinstance(body, dict):
        return body, None
    kind = _JSON_KIND.get(type(body).__name__, type(body).__name__)
    return {}, (jsonify(error=f"the body is a JSON object of named fields, not {kind}"), 400)


@app.post("/api/apps/<aid>/enable")
def api_enable(aid):
    """Bring the app up. `{"restore": {"archive": <name>, "office": <office>}}` brings it up WITH ITS
    DATA from the linked office that exported that archive.

    WHICH office is the link's answer when there is one: a request that crossed a link carries the
    office it came from, written by the door (`OFFICE_HEADER`), and that wins over the body — so a
    linked office can have its OWN export fetched and nobody else's."""
    asked, bad = _json_object()
    if bad:
        return bad
    restore = asked.get("restore")
    if request.headers.get(OFFICE_HEADER) and not isinstance(restore, dict) and not _manages():
        # A linked office reaches this route for ONE thing: a move placing an app HERE with its data
        # (`_move` on the other side POSTs `{"restore": {archive, …}}`). Everything else this route
        # does is a plain switch-on of this office's own app — writing this office's own state, which
        # §9 refuses a request that crossed a link. Measured 2026-10-09 (DGO-49): the header was only
        # READ here (to pick whose export to fetch) and never a refusal.
        return jsonify(error="a linked office brings an app here only with its data — a plain "
                             "switch-on of this office's apps is this office's own decision"), 403
    if restore is not None:
        if not isinstance(restore, dict):
            return jsonify(error="restore must be {archive, office}", id=aid), 400
        office = str(request.headers.get(OFFICE_HEADER) or restore.get("office") or "").strip().lower()
        archive = str(restore.get("archive") or "").strip()
        if not _OFFICE_RE.match(office) or not _ARCHIVE_RE.match(archive):
            return jsonify(error="restore needs the archive's name and the office that holds it",
                           id=aid), 400
        restore = {"office": office, "archive": archive}
    # ONE PER HERD (DGO-579): a plain switch-on of an app the herd runs on another office is refused unless the
    # request says a second one is meant (`anyway` — the apps screen sends it after asking the person). A move
    # (`restore`: the app arriving with its data) is never asked, and switching on what already runs changes nothing.
    if restore is None:
        held = _herd_held(aid, asked)
        if held:
            return held
    return _lifecycle(aid, True, restore)


def _herd_held(aid, asked):
    """The 409 for a switch-on of an app the herd runs on another office (DGO-579), or None. Asked by every route that
    starts an app without its data — enable, unarchive and the catalog's install (DGO-1743: those two started it with
    no question) — unless the request says a second one is meant (`anyway`, what the apps screen sends after asking
    the person). Switching on what already runs here changes nothing, and is not asked."""
    if asked.get("anyway") is True:
        return None
    away = _herd_away()
    if aid not in away:
        return None
    state = _load_state()
    if _disposition(state.get(aid)) == "enabled" or (aid in _ON_UNLESS_SAID and aid not in state):
        return None
    home, label = away[aid]
    return jsonify(error=f"the herd runs {aid} on {home} (apps/computers/herd.yaml, apps:) — this office "
                         f"reaches it through the link; to start a second one here on purpose, ask with "
                         f"{{\"anyway\": true}}", id=aid, herd={"home": home, "label": label}), 409


@app.post("/api/apps/<aid>/apply")
def api_apply(aid):
    """Bring ONE running app in line with what is compiled now: recompile, let compose recreate
    whichever of its services changed, and make sign-in serve any host that appeared.

    For an app whose compiled shape changes while it runs without its disposition changing — the
    link plane's sidecar gains a network alias for every app a linked office starts to give. That
    used to be a shell line the app ran on "the machine" over SSH."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        # A request that crossed a link cannot write this office's own state: applying recompiles
        # and lets compose RECREATE containers here — the route §9 names beside `PUT /api/remote`,
        # which refuses the same caller. Measured 2026-10-09 by the §9 tests
        # (`apps/dgo-extend/tests/test_link_security.py`), which found it reachable unguarded.
        return jsonify(error="a linked office does not apply this office's apps"), 403
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    if m.get("_root") == "platform-base":
        return jsonify(error="core platform app — it is applied by `dgo run`", id=aid), 403
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    if _disposition(_load_state().get(aid)) != "enabled":
        return jsonify(error="the app is switched off — nothing of it is running to bring in line",
                       id=aid), 409
    busy = _being_brought_up(aid)
    if busy:
        return busy
    if not _LIFECYCLE.acquire(timeout=BRINGUP_WAIT_S):
        return jsonify(error="another app is being brought up — try again when it is done", id=aid), 409
    try:
        try:
            _render()
        except Exception as e:
            return jsonify(error=f"recompile failed: {e}", id=aid), 500
        # read after the compile: a service of a part it no longer runs is in no compose project, and `scripts/dc up`
        # naming one refuses every service it is given (DGO-2542) — and such a part's container is stopped
        services = _services_of(m)
        for e in _stop_off_parts([]):
            app.logger.warning("%s: %s", aid, e)
        failed = _compose_up(services) if services else None
    finally:
        _LIFECYCLE.release()
    signin = _signin_refresh()
    if failed and failed.startswith(HELD_PREFIX):
        # held until idle (DGO-2142): an answer, not an error — the screen said «HTTP 500 compose up failed (75)». Not
        # ok either: nothing was applied yet, and a caller that reads `ok` (dgo-extend's apply_now) must keep the change
        # pending and ask again (the second reader)
        return (jsonify(ok=False, id=aid, applied=[], held=failed[len(HELD_PREFIX):], signin=signin, error=None),
                202)
    return (jsonify(ok=not failed, id=aid, applied=services, signin=signin, error=failed),
            200 if not failed else 500)


# ── what linked offices give this one: the `remote:` block ───────────────────────────────────
#
# The link plane (dgo-extend) builds the block from the catalogs its peers publish; the compiler
# owns the file and validates the block (`reconcile.set_remote`); this plane is the way between
# them, because it is the one service that holds the checkout. The link plane used to reach the
# file by running a script on "the machine that runs this office" over SSH — which an office with
# no such door never could (hp-laptop has none, by its owner's decision), so there every app a
# linked office added waited for a person to run a command.
#
# For THIS office's own link plane only. A request that crossed a link is refused: what this
# office shows of other offices is not something one of those offices declares.

def _closure_services(aid):
    """Every compose service this app's HARD closure needs — itself and the providers it pulls in,
    in dependency order (the compiler's `services --for`). [] when it could not be asked, so a
    failure here never strands the app's own bring-up (the caller falls back to the app's own)."""
    try:
        code, out, err = _compiler("services", "--for", aid)
    except (subprocess.SubprocessError, OSError) as e:   # a compiler that hangs or cannot start
        app.logger.warning("services --for %s: %s", aid, e)
        return []
    if code != 0:
        app.logger.warning("services --for %s: %s", aid, (err or out)[-200:])
        return []
    return [s for s in re.split(r"[,\s]+", (out or "").strip()) if s]


def _providers_of(aid):
    """The providers this app pulls in, grouped as `dgo update` reads them (scripts/app-update-plan.py, the
    compiler's own resolution): [(root, app id, seconds its first start may take, [its services])], in dependency
    order. [] when the plan cannot be had — then nothing is brought up, and what has no container is only named."""
    try:
        r = subprocess.run(["python3", os.path.join(REPO, "scripts", "app-update-plan.py"), aid], cwd=REPO,
                           capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except (OSError, subprocess.SubprocessError) as e:          # a plan that hangs or cannot start
        app.logger.warning("app-update-plan %s: %s", aid, e)
        return []
    if r.returncode != 0:
        app.logger.warning("app-update-plan %s: %s", aid, (r.stderr or r.stdout or "")[-200:])
        return []
    rows = []
    for line in (r.stdout or "").splitlines():
        f = line.split()
        if len(f) >= 5 and f[0] == "provider" and f[3].isdigit():
            rows.append((f[1], f[2], int(f[3]), f[4:]))
    return rows


def _compiled_services():
    """The services compose runs on THIS office (`scripts/dc config --services`), the question `dgo update` asks
    before it brings a provider up: a provider the plan names that runs on a linked office, or not at all, is not
    compiled here. None when compose cannot say — then no provider is brought up."""
    try:
        r = subprocess.run(["bash", "scripts/dc", "config", "--services"], cwd=REPO, capture_output=True,
                           text=True, timeout=120, encoding="utf-8", errors="replace",
                           env={**os.environ, "COMPOSE_PROJECT_NAME": PROJECT})
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return {s.strip() for s in (r.stdout or "").splitlines() if s.strip()}


# its images (a build may take as long as _compose_up allows one), then its prepare and its onboard hooks
PROVIDER_UP_SLACK = 3600


def _provider_up(root, pid, seconds, services):
    """Bring ONE provider up with scripts/provider-up.sh — the bring-up `dgo update` sources for a provider the
    checkout newly requires (DGO-1583): its prepare hook, these services alone (`--no-deps`), a wait as long as its
    first start may take, its onboard hook. What comes BEFORE differs by door: the update also builds its images
    from the checkout it applies and runs env-secrets first, which makes an empty key of an app that keeps no
    data yet; an enable starts what is there (an image is built only when it is missing, as `_install` does) and
    does not write .env — this plane runs as root, and the owner's .env is the owner's file — so a provider with
    an empty key of its own is refused before this, with the keys named (`_empty_keys_of`).
    {"ran", "rc": 0 up | 1 not up | 3 up with a hook that failed | None not run, "out"}.

    The file is read from the mounted checkout while this code is the image's: an image newer than the checkout
    finds no such file, and that is «not run» (the provider is named, as before), never a failed enable."""
    if not os.path.exists(os.path.join(REPO, "scripts", "provider-up.sh")):
        return {"ran": False, "rc": None, "out": "scripts/provider-up.sh is not in this office's checkout"}
    limit = seconds + PROVIDER_UP_SLACK
    try:
        # its own process group: a bring-up that outlives its bound is ended WHOLE (compose, a hook), not only
        # the shell that started them — which would leave them running after this enable gave up on them
        p = subprocess.Popen(["bash", "scripts/provider-up.sh", root, pid, str(seconds), *services], cwd=REPO,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", start_new_session=True,
                             env={**os.environ, "COMPOSE_PROJECT_NAME": PROJECT, "PROVIDER_UP_BUILD": "missing"})
    except OSError as e:
        return {"ran": False, "rc": 1, "out": str(e)[:200]}
    try:
        out, _ = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            p.communicate(timeout=30)        # a child that left the group and holds the pipe does not hold the job
        except subprocess.TimeoutExpired:
            pass
        return {"ran": True, "rc": 1, "out": f"its bring-up did not finish within {limit}s"}
    return {"ran": True, "rc": p.returncode, "out": (out or "").rstrip()[-400:]}


def _bring_up_providers(aid, own, step):
    """Make the providers `aid` pulls in run, before anything of its own starts (DGO-1496).

    Every service of its hard closure that is not its own (the compiler's `services --for`), provider by provider in
    the plan's dependency order: a provider whose services all EXIST has its stopped ones STARTED — fast and safe
    (c49b19fb); one with a service that has NO container is brought up with its own bring-up, the one `dgo update`
    runs (`_provider_up`), for its services that do not run (compose starts them in their own order; a sibling that
    runs is never recreated). The enable brings up MORE than the update does, and that is the point: the update
    applies a checkout and brings up only what the checkout added (a provider taken down with `dgo stop` stays down
    there); switching an app on is the owner's ask that it RUN, which a provider it cannot answer without
    overrides — Exampleu's wizard enabled drive while supabase had never been created, and the enable could only
    name it. Not brought up, and named in `down`: a service the plan claims for no app (or no plan could be had),
    one this office does not compile (it runs on a linked office), and every absent one after a provider that did
    not come up or that could not be brought up here (no scripts/provider-up.sh in this checkout). Without a plan,
    what is stopped is still started, as before.

    {"acted": started containers, "up": provider ids brought up, "down": services still not up, "errs": [the
    sentence of a provider that did not come up], "hooks": {"provider:<id>": its bring-up}, "signin": whether one
    brought up gates a host}."""
    res = {"acted": [], "up": [], "down": [], "errs": [], "hooks": {}, "signin": False}
    own = set(own)
    extra = [s for s in (_closure_services(aid) or []) if s not in own]
    if not extra:
        return res
    step("providers")
    present = {c.labels.get("com.docker.compose.service"): c for c in _app_containers(extra)}
    absent = {s for s in extra if s not in present}

    def start(svcs):
        for s in svcs:
            c = present.get(s)
            if c is not None and c.status != "running":
                try:
                    c.start(); res["acted"].append(c.name)
                except Exception as e:                   # noqa: BLE001
                    res["down"].append(f"{s} ({type(e).__name__})")

    def not_up(svcs):
        return [s for s in svcs if s in absent or (s in present and present[s].status != "running")]

    rows = _providers_of(aid) if absent else []
    compiled = _compiled_services() if rows else None
    done = set()
    for root, pid, seconds, svcs in (rows if compiled else []):
        mine = [s for s in svcs if s in extra and s not in done]
        gone = [s for s in mine if s in absent and s in compiled]
        if not gone:                                     # every service of it exists (or is not compiled here)
            start(mine); done.update(mine)
            res["down"] += [s for s in mine if s in absent]
            continue
        # its own keys first: `dgo run` and `dgo update` make an empty one (scripts/env-secrets.py) before they
        # bring an app up; this plane runs as root and does not write the owner's .env, so it names them
        lacking = _empty_keys_of(_manifest(pid) or {})
        if lacking:
            done.update(mine)
            res["errs"].append(f"{pid}, which {aid} needs, has no value yet in this office's .env for "
                               f"{', '.join(lacking)} — `dgo run` makes them (scripts/env-secrets.py, which "
                               f"names any it cannot); switch {aid} on again after it")
            res["down"] += not_up(mine)
            break
        with _app_lock(pid):
            # another enable may have brought it up while this one waited for it: what is missing, asked again
            now = {c.labels.get("com.docker.compose.service"): c for c in _app_containers(mine)}
            present.update(now)
            absent.difference_update(now)
            gone = [s for s in gone if s not in now]
            if not gone:
                start(mine); done.update(mine)
                continue
            want = [s for s in mine if s in gone or (s in present and present[s].status != "running")]
            r = res["hooks"][f"provider:{pid}"] = _provider_up(root, pid, seconds, want)
        if r.get("rc") is None:                          # it cannot be brought up here: as if no plan, below
            break
        done.update(mine)
        if r.get("rc") not in (0, 3):                    # 3: up, and one of its hooks failed (said in its words)
            words = next((ln.strip() for ln in reversed((r.get("out") or "").splitlines()) if ln.strip()),
                         f"exit {r.get('rc')}")
            res["errs"].append(f"{pid}, which {aid} needs, did not come up: {words}")
            res["down"] += want + [s for s in mine if s in absent and s not in gone]
            break
        res["up"].append(pid)
        res["down"] += [s for s in mine if s in absent and s not in gone]
        if any((x or {}).get("auth", "sso") == "sso" for x in (_manifest(pid) or {}).get("routing") or []):  # no auth is sso (DGO-630)
            res["signin"] = True
    rest = [s for s in extra if s not in done]
    if not res["errs"]:
        start(rest)                                      # what no provider row took: started as before
        res["down"] += [s for s in rest if s in absent]
    else:
        res["down"] += not_up(rest)                      # nothing is started after a failure: all of it named
    return res


_SECRET_NAMES = None


def _secret_names():
    """The keys an office makes for itself (scripts/env-secrets.py's TABLE), read from the mounted checkout once;
    an empty set when it cannot be read (then nothing is refused for a key)."""
    global _SECRET_NAMES
    if _SECRET_NAMES is None:
        try:
            spec = importlib.util.spec_from_file_location("env_secrets", os.path.join(REPO, "scripts", "env-secrets.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _SECRET_NAMES = set(getattr(mod, "TABLE", {}))
        except (Exception, SystemExit):                  # noqa: BLE001 — never the job thread's end
            return set()
    return _SECRET_NAMES


def _empty_keys_of(m):
    """The office's own secrets an app's compose reads with no fallback (`${KEY}`, `${KEY:?…}` — not `${KEY:-…}`)
    that .env holds an EMPTY value for, or none — what scripts/env-secrets.py would make before a bring-up. Read as
    compose reads .env (its last line for a key wins). [] when it cannot be told: no compose, or a .env this
    container cannot read (a packaged office's .env links to /etc/binaos, which is not mounted here)."""
    fname = m.get("compose")
    if not fname:
        return []
    try:
        with open(_compiled_compose(m), encoding="utf-8") as f:
            names = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)(?![A-Z0-9_]|:?-)", f.read()))
        with open(os.path.join(REPO, ".env"), encoding="utf-8") as f:
            env = {}
            for line in f:
                k, eq, v = line.strip().partition("=")
                if eq and not k.startswith("#"):
                    env[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        return []
    return sorted(k for k in names & _secret_names() if not env.get(k))


def _required_by(aid):
    """The enabled apps that cannot run without this one — the compiler's answer, [] when nobody
    (or when it could not be asked: a guard that refuses on its own failure would lock every app).
    """
    code, out, err = _compiler("required-by", "--app", aid)
    if code != 0:
        app.logger.warning("required-by %s: %s", aid, (err or out)[-200:])
        return []
    try:
        return [str(x) for x in json.loads(out or "[]")]
    except ValueError:
        return []


def _still_needed(aid):
    """The refusal for a verb that would take this app's containers or data away while an enabled
    app requires it, or None. One sentence, with the names."""
    needed = _required_by(aid)
    if not needed:
        return None
    return jsonify(error=f"{aid} is required by {', '.join(needed)} on this office — it runs because "
                         f"they need it. Switch those off (or move them) first.",
                   id=aid, required_by=needed), 409


def _compiler(*args, stdin=None):
    r = subprocess.run(["python3", RECONCILE, *args], cwd=REPO, capture_output=True, text=True,
                       input=stdin, timeout=120, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def _network_facts():
    """The last compile's answer for the office's own routes (`.generated/network.json`), or None.

    The screen shows what the FILE declares and what the COMPILE made of it, side by side, because
    those two are the whole feature: a route that is declared and not yet compiled is an instruction
    waiting for a converge, and a door nobody declared can never be open. Rendered output is read
    through this plane (the app itself has no business reading `.generated/`), never written."""
    try:
        with open(os.path.join(REPO, ".generated", "network.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


@app.get("/api/network")
def api_network_get():
    """The office's own routes: what `platform.state.yaml` declares, plus the compiled facts, plus
    the one address THIS MACHINE is already declared to hold.

    That last one is `DGO_WG_ENDPOINT` — written by a host-side step that measured the machine
    (`apps/dgo-extend/hooks/prepare`), which is the only place any part of this office can honestly
    learn a machine's own address: a container's `/proc` is its own network namespace. It is handed
    to the screen as a HINT for the picker and nothing else — the route is checked by knocking and
    enforced where the machine is (the firewall converge)."""
    code, out, err = _compiler("network-get")
    if code != 0:
        return jsonify(error=err[-300:] or "the state file could not be read"), 500
    known = _repo_env("DGO_WG_ENDPOINT").strip()
    return jsonify(routes=(json.loads(out or "{}") or {}).get("routes", []),
                   rendered=_network_facts(),
                   known_addresses=[known] if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", known) else [])


@app.put("/api/network")
def api_network_put():
    """THE writer for `network:` — the office's own routes, declared.

    Same shape as `PUT /api/remote` and for the same reasons: the compiler owns the file's format
    and validates BEFORE writing (a refused block changes nothing and says why), the lifecycle lock
    keeps two writers from racing, and a request that crossed a LINK can never touch this — the
    office's doors are its owner's, and a linked office that could open one would be opening a way
    into this machine (§9 of the pairing contract: a peer does not write this office's state)."""
    if request.headers.get(OFFICE_HEADER):
        return jsonify(error="a linked office does not open this office's doors"), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("routes"), list):
        return jsonify(error='send {"routes": [...]} — the whole block'), 400
    if not _LIFECYCLE.acquire(timeout=BRINGUP_WAIT_S):
        return jsonify(error="another change is being applied — try again when it is done"), 409
    rendered, compile_error = False, ""
    try:
        code, out, err = _compiler("network-set", "--json", stdin=json.dumps({"routes": body["routes"]}))
        if code == 0 and json.loads(out or "{}").get("written"):
            # THE WRITE IS NOT THE DOOR: what the edge serves and what the machine side reads are
            # COMPILED from this block, so the compile is part of the same act — exactly as
            # `PUT /api/remote` renders when a withdrawal has to take a tile away. Without it the
            # screen would report "applied" over a door that is still shut until somebody runs
            # `dgo run`, which is the kind of lie this platform spends its comments on.
            try:
                _render()
                rendered = True
            except Exception as e:                      # noqa: BLE001 — said in the answer
                compile_error = str(e)[-300:]
    finally:
        _LIFECYCLE.release()
    if code == 1:
        return jsonify(error="the compiler refuses this block — nothing written",
                       refused=[ln.strip(" -") for ln in err.splitlines() if ln.strip()]), 422
    if code != 0:
        return jsonify(error=err[-300:] or "the block could not be written"), 500
    return jsonify(ok=True, rendered=rendered, **json.loads(out or "{}"),
                   **({"compile_error": compile_error} if compile_error else {}))


@app.get("/api/remote")
def api_remote_get():
    code, out, err = _compiler("remote-get")
    if code != 0:
        return jsonify(error=err[-300:] or "the state file could not be read"), 500
    return jsonify(remote=json.loads(out or "[]"))


def withdrawn_tiles(block, tiles):
    """Tiles of linked offices that are still COMPILED although their office no longer gives the app.

    Declaring the block writes the state file; it is the compile that takes a tile and its route
    away, and nothing asked for one when an app was only withdrawn (the link plane applies what was
    GAINED). Measured 2026-10-06 on hp-laptop: the MacBook had stopped giving two apps, the block
    said so, and both tiles stood in the rail for days, each opening onto "the office answered, the
    app is not there (404)".

    Only for an office that IS in the block. One that did not answer is absent from it: its apps are
    unconfirmed, not withdrawn, and they keep their tiles — the link marks them unreachable. It is
    what is compiled that is read, not what changed, so a compile that was missed is made up for."""
    gives = {str(e.get("office") or ""): {str(a.get("alias") or "") for a in (e.get("apps") or [])}
             for e in block if isinstance(e, dict)}
    return [str(t.get("id")) for t in tiles or []
            if isinstance(t, dict) and isinstance(t.get("remote"), dict)
            and str(t["remote"].get("office")) in gives
            and str(t["remote"].get("alias") or "") not in gives[str(t["remote"].get("office"))]]


def _compiled_tiles():
    try:
        with open(os.path.join(REPO, ".generated", "registry", "console.modules.yaml"), encoding="utf-8") as f:
            return yaml.safe_load(f) or []
    except (OSError, yaml.YAMLError):
        return []


@app.put("/api/remote")
def api_remote_put():
    if request.headers.get(OFFICE_HEADER):
        return jsonify(error="a linked office does not declare what this office shows of others"), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("remote"), list):
        return jsonify(error='send {"remote": [...]} — the whole block'), 400
    if not _LIFECYCLE.acquire(timeout=BRINGUP_WAIT_S):
        return jsonify(error="another change is being applied — try again when it is done"), 409
    gone, compile_error = [], ""
    try:
        code, out, err = _compiler("remote-set", "--json", stdin=json.dumps(body["remote"]))
        if code == 0:
            gone = withdrawn_tiles(body["remote"], _compiled_tiles())
            if gone:
                try:
                    _render()
                except Exception as e:                      # noqa: BLE001 — said in the answer
                    compile_error = str(e)[-300:]
    finally:
        _LIFECYCLE.release()
    if code == 1:
        return jsonify(error="the compiler refuses this block — nothing written",
                       refused=[ln.strip(" -") for ln in err.splitlines() if ln.strip()]), 422
    if code != 0:
        return jsonify(error=err[-300:] or "the block could not be written"), 500
    return jsonify(ok=True, **json.loads(out), withdrawn=gone,
                   **({"compile_error": compile_error} if compile_error else {}))


@app.post("/api/apps/<aid>/move")
def api_move(aid):
    """Move this app, with its data, to a linked office: `{"to": <office>}` — plus `"wake": true`
    for an app that is switched off here (it is switched on for the read), and `"force": true` to
    move although the destination says it has no room. A job, followed at
    `<app>/job` like a bring-up. See `_move` for what it does and what it never does."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        # §9's own sentence: "a move is never handed on from a request that itself arrived over a
        # link" — a move ends by switching this office's copy OFF (that is state), and it asks a peer
        # to act; a linked office naming what this one owns is a second office moving another's app.
        return jsonify(error="a move is never handed on from a request that itself arrived over a "
                             "link"), 403
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    if m.get("_root") == "platform-base":
        return jsonify(error="core platform app — it is part of every office and does not move",
                       id=aid), 403
    if m.get("instance_of"):
        # a copy is a row of THIS office's state (DGO-1920); the office on the other side has no row for it
        return jsonify(error="מופע של יישום לא עובר ללשכה אחרת (עדיין): הוסף שם מופע משלה, והעבר את הנתונים",
                       id=aid), 409
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    asked, bad = _json_object()
    if bad:
        return bad
    to, wake = str(asked.get("to") or "").strip().lower(), asked.get("wake") is True
    anyway = asked.get("force") is True
    if not _OFFICE_RE.match(to):
        return jsonify(error="name the linked office to move to: {\"to\": <office>}", id=aid), 400
    busy = _being_brought_up(aid)
    if busy:
        return busy
    needed = _still_needed(aid)
    if needed:
        return needed
    # Refusals that need nothing to have happened yet — said before a byte is exported.
    rt = _app_runtime(_services_of(m), _container_index(), True)
    if rt["state"] != "running" and not wake:
        return jsonify(error="the app is not running here — its data is read from its running "
                             "stores. Switch it on first, or have the move do it for the read: "
                             "{\"to\": <office>, \"wake\": true}", id=aid, **rt), 409
    status, far = _call("GET", _peer(to))
    theirs = next((a for a in far.get("apps") or [] if a.get("id") == aid), None)
    if status != 200:
        return jsonify(error=f"{to} is not an office this one can place apps on — it is not "
                             f"linked, does not give its app-management, or did not answer",
                       id=aid, to=to, status=status), 502
    if not theirs:
        return jsonify(error=f"{to} has no app '{aid}' in its catalog", id=aid, to=to), 409
    if theirs.get("installed") or theirs.get("enabled"):
        return jsonify(error=f"{aid} is already installed on {to}", id=aid, to=to), 409
    # ROOM, in the destination's own words — before a byte is exported. An office that does not
    # answer the question (it predates it) is not refused for that; one that answers "no" is, with
    # its sentence, unless the caller says `"force": true`: the rule is deliberately cautious (an
    # app's limit plus headroom against what is free NOW), and the owner may know better.
    status, room = _call("GET", _peer(to, f"/{aid}/room"))
    if status == 200 and room.get("ok") is False and not anyway:
        return jsonify(error=f"{to} says it has no room for {aid}: {room.get('summary') or ''} "
                             f"— to move it anyway: {{\"to\": <office>, \"force\": true}}",
                       id=aid, to=to, room=room), 409
    job = _start_job(aid, lambda step: _move(aid, m, to, step, wake))
    return _job_answer(aid, job, BRINGUP_WAIT_S)


@app.post("/api/apps/<aid>/disable")
def api_disable(aid):
    """Switch the app off here. Refused for a request that crossed a link: what runs on this office
    is this office's own state (§9), and a peer that wants it gone says so over its own link plane."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        return jsonify(error="a linked office does not switch this office's apps off"), 403
    return _lifecycle(aid, False)


def _remove_volumes(vols):
    """Remove an app's named volumes. Compose prefixes them with the project name."""
    client = docker_sdk.from_env()
    removed, failed = [], []
    for v in vols:
        for name in (f"{PROJECT}_{v}", v):  # try the prefixed name first, then a literal external one
            try:
                client.volumes.get(name).remove(force=True)
                removed.append(name)
                break
            except docker_sdk.errors.NotFound:
                continue
            except Exception as e:
                failed.append(f"{name}: {e}")
                break
    return removed, failed


@app.post("/api/apps/<aid>/uninstall")
def api_uninstall(aid):
    if request.headers.get(OFFICE_HEADER) and not _manages():
        # The heaviest verb here: containers AND — with `purge` — the app's volumes. §9 refuses a
        # request that crossed a link this office's own state, and data is the part of it nobody
        # can bring back.
        return jsonify(error="a linked office does not uninstall this office's apps"), 403
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    if m.get("_root") == "platform-base":
        return jsonify(error="core platform app — cannot be uninstalled", id=aid), 403
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    busy = _being_brought_up(aid)
    if busy:
        return busy
    needed = _still_needed(aid)
    if needed:
        return needed

    # data policy: request body wins (the UI resolves a "prompt" app by asking the user); otherwise
    # the app's declared on_uninstall decides. This is the on_uninstall contract every app.json has
    # carried but nothing implemented until now.
    policy = (m.get("data") or {}).get("on_uninstall", "keep")
    body, bad = _json_object()
    if bad:
        return bad
    purge = bool(body["purge"]) if "purge" in body else (policy == "purge")

    with _LIFECYCLE:
        _set_disposition(aid, "disabled")
        try:
            _render()   # drops the app from the compiled compose, SSO providers, tiles, DSNs
        except Exception as e:
            return jsonify(error=f"recompile failed: {e}"), 500
        # stop + REMOVE the containers (uninstall, not just disable) — every service's, a part's switched off too
        removed_containers = []
        for c in _app_containers(_services_of(m) + sorted(_off_part_services(m))):
            try:
                c.remove(force=True); removed_containers.append(c.name)
            except Exception as e:
                return jsonify(error=f"docker remove {c.name}: {e}"), 500
        # the app's own cleanup (DB rows, n8n blueprints, SSO...) — reported, never blocking
        hook = _run_hook(m, "uninstall", 120)
        removed_vols, vol_errs = ([], [])
        if purge:
            removed_vols, vol_errs = _remove_volumes((m.get("data") or {}).get("volumes") or [])
            # …and each store in the app's home, store by store (its volume, then its folder, then the move's record)
            dirs, dir_errs = _remove_store_folders(aid, m)
            removed_vols, vol_errs = removed_vols + dirs, vol_errs + dir_errs

        # An instance (DGO-1920) is not kept in the catalog: its row and its folder go, and so does its tile.
        # Its data stays unless purged above — the same promise every app's uninstall makes.
        undeclared = None
        if m.get("instance_of"):
            r = subprocess.run(["python3", INSTANCES, "remove", aid, "--by", "user"], cwd=REPO,
                               capture_output=True, text=True, timeout=60)
            undeclared = r.returncode == 0
            if not undeclared:
                why = (r.stderr or r.stdout or "").strip().splitlines()
                return jsonify(error="המופע כובה והמכולות שלו הוסרו, אבל הרשומה שלו לא נמחקה: "
                                     + (why[-1] if why else "no reason given"), id=aid,
                               removed_containers=removed_containers), 500
            try:
                _render()
            except Exception as e:
                return jsonify(error=f"the instance is removed, but the recompile failed: {e}", id=aid), 500

    return jsonify(ok=True, id=aid, purged=purge, policy=policy,
                   removed_containers=removed_containers, removed_volumes=removed_vols,
                   volume_errors=vol_errs, hook=hook,
                   **({"instance_removed": undeclared} if undeclared is not None else {}),
                   note=("the instance is removed" + ("" if purge else "; its data (volumes) is kept")
                         if undeclared else "uninstalled; the app stays in the catalog as available to install"))


# ── app instances («מופעים», DGO-1920) ────────────────────────────────────────
# A further copy of an app: its own containers, data, address, tile and sign-in (three Claude Desktops, each its own
# account). The row is written in platform.state.yaml by instances.py — the one writer, as reconcile.py is of
# `apps:` — which also generates instances/<id>/; then the copy is brought up exactly as an app is enabled here.
_INSTANCE_KEY_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,14}[a-z0-9])?$")


@app.get("/api/instances")
def api_instances():
    """The copies facts the apps screen draws (DGO-1920), apart from /api/apps — whose answer the native core's twin
    gives byte for byte, and which has no Python to make a copy with: there this route is not, and the screen
    shows no «מופע נוסף». `can`: the apps a copy can be added of; `of`: each copy's app and key."""
    try:
        mans = _load_manifests()
    except Exception as e:
        return jsonify(error=str(e)), 500
    of = {m["id"]: {"of": m["instance_of"], "key": m.get("instance_key")} for m in mans
          if m.get("id") and m.get("instance_of")}
    can, at = _copyable()
    return jsonify(can=can, of=of, measured_at=at)


# The rule reads every eligible app's files (refusal: its hooks, its mounts, what its files address) — 30 to 70 s on
# the HP's checkout, measured by the second reader of DGO-1920. So it is never computed while a screen waits: one
# thread measures the whole catalog, at most every 15 minutes, and the route answers with the last measure (none,
# for the first minute after a start: the screen then offers no copy until it is in).
_COPYABLE = {"can": [], "at": 0.0, "busy": False}
_COPYABLE_LOCK = threading.Lock()
COPYABLE_EVERY_S = 900


def _copyable():
    with _COPYABLE_LOCK:
        due = not _COPYABLE["busy"] and time.time() - _COPYABLE["at"] > COPYABLE_EVERY_S
        if due:
            _COPYABLE["busy"] = True
    if due:
        threading.Thread(target=_measure_copyable, daemon=True, name="copyable").start()
    return list(_COPYABLE["can"]), _COPYABLE["at"] or None


def _measure_copyable():
    try:
        can = sorted(m["id"] for m in _load_manifests() if m.get("id") and not m.get("_broken")
                     and m.get("_root") != "platform-base" and _instances_ok(m))
        with _COPYABLE_LOCK:
            _COPYABLE.update(can=can, at=time.time())
    except Exception:                                   # noqa: BLE001 — the next request measures again
        pass
    finally:
        with _COPYABLE_LOCK:
            _COPYABLE["busy"] = False


@app.post("/api/apps/<aid>/instances")
def api_add_instance(aid):
    """Add a copy of `aid` and bring it up. Body (all optional): {key, title_he, title_en}. The key defaults
    to the next free number (bina-claude-2, -3…). 201 with the new id and the bring-up's own answer."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        return jsonify(error="a linked office does not add apps to this office"), 403
    m = _manifest(aid)
    if not m:
        return jsonify(error="unknown app", id=aid), 404
    if m.get("_root") == "platform-base" or not _instances_ok(m):
        why = _instances_why(m)
        return jsonify(error="ליישום הזה אין מופע נוסף בלשכה" + (f" — {why}" if why else ""), id=aid), 409
    body, bad = _json_object()
    if bad:
        return bad
    argv = ["python3", INSTANCES, "add", aid, "--by", "user"]
    key = str(body.get("key") or "").strip().lower()
    if key:
        if not _INSTANCE_KEY_RE.match(key):
            return jsonify(error="the key is a-z, 0-9 and '-', at most 16", id=aid), 400
        argv += ["--key", key]
    for f in ("title_he", "title_en"):
        if body.get(f):
            argv.append(f"--{f.replace('_', '-')}={body[f]}")   # one word: a title that starts with '-' is a title
    with _LIFECYCLE:
        r = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        why = (r.stderr or r.stdout or "").strip().splitlines()
        return jsonify(error=(why[-1] if why else "the instance was not added").removeprefix("instances: "),
                       id=aid), 409 if r.returncode == 2 else 500
    m2 = re.search(r"^\s*(\S+)\s+added", r.stdout or "", re.M)
    iid = m2.group(1) if m2 else None
    if not iid or not _manifest(iid):
        return jsonify(error="the instance was declared but its folder is missing", id=aid), 500
    started = _lifecycle(iid, True)
    payload, code = (started if isinstance(started, tuple) else (started, 200))
    out = payload.get_json(silent=True) if hasattr(payload, "get_json") else None
    return jsonify(ok=code < 400, id=iid, of=aid, bringup=out), (201 if code < 400 else code)


# ── install-by-reference (the signed catalog) ────────────────────────────────
#
# TWO CALLS, ON PURPOSE. `preview` fetches + verifies + validates and STAGES the bytes; `install`
# completes from that same staged copy. A single call that re-fetched after the user consented
# would be a time-of-check/time-of-use hole: the user would approve a disclosure computed from one
# download and install a different one. So the disclosure and the installed bytes are the same
# bytes, by construction.
_STAGED = {}                 # token -> {dir, id, prov, disclosure, created}
_STAGE_TTL = 20 * 60
_STAGE_MAX = 8


def _stage_gc():
    now = time.time()
    for tok in [t for t, s in _STAGED.items() if now - s["created"] > _STAGE_TTL]:
        shutil.rmtree(_STAGED.pop(tok)["work"], ignore_errors=True)
    while len(_STAGED) > _STAGE_MAX:
        tok = min(_STAGED, key=lambda t: _STAGED[t]["created"])
        shutil.rmtree(_STAGED.pop(tok)["work"], ignore_errors=True)


@app.get("/api/catalog")
def api_catalog_index():
    """The local signed index, if this deployment has built one. Refused if it does not verify.

    `?ref=` is NOT read (DGO-604, cyc-204). It was handed to `catalog.fetch`, which pulls any http(s)
    address from inside the office network and reads any local path, and the error came back with the
    ref in it: a probe of the network and the disk for anyone who reached this route, a linked office
    through the door included. No screen sends it (the apps screen asks `api/catalog` bare), so the
    route serves this office's own signed index and nothing else."""
    if catalog_mod is None:
        return jsonify(error=f"catalog unavailable: {_CATALOG_IMPORT_ERROR}"), 503
    try:
        index, meta = catalog_mod.load_index(str(catalog_mod.DEFAULT_OUT / catalog_mod.INDEX_NAME),
                                             require_signature=True)
    except Exception as e:
        return jsonify(error=str(e), entries=[]), 200
    return jsonify(meta=meta, repo=index.get("repo"), entries=index.get("entries") or [])


#: What a preview may take an app from (DGO-604, cyc-204). An id in this office's own signed index, and a
#: file the operator uploaded, always. An https address is the one other thing the apps screen offers
#: («הדביקו כתובת לחבילת יישום»), so it goes in two stages (AGENTS.md rule 8): `warn` (the default)
#: fetches it only from a public address, never through a redirect, and logs that it will be refused;
#: `refuse` answers 400. A local path, file:// and http:// are refused in both: no screen sends one, and
#: they are exactly what read this office's disk and network.
CATALOG_URL_REFS = (os.environ.get("CATALOG_URL_REFS") or "warn").strip().lower()
_FETCH_MAX = 256 * 1024 * 1024


def _public_https(url):
    """'' if `url` is https to a host whose every address is public; otherwise why not."""
    import ipaddress
    import socket
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not u.hostname:
        return "only an https address is fetched"
    if u.username or u.password:
        return "an address with credentials in it is not fetched"
    if u.port not in (None, 443):
        return "only the https port (443) is fetched"
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return f"{u.hostname} does not resolve"
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            return f"{u.hostname} is not a public address — this office's own network is never fetched"
    return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is refused, not followed: it could point anywhere the address check never saw."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirects to {newurl} — not followed", headers, fp)


def _fetch_public(url, dest):
    # no proxy from the environment either: the address checked must be the address connected to
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": "bina-platform-catalog/1"})
    with opener.open(req, timeout=120) as r, open(dest, "wb") as out:   # noqa: S310 - checked above
        got = 0
        while chunk := r.read(1 << 20):
            got += len(chunk)
            if got > _FETCH_MAX:
                raise ValueError(f"the package is larger than {_FETCH_MAX >> 20} MB")
            out.write(chunk)


@app.post("/api/catalog/preview")
def api_catalog_preview():
    """Fetch + verify + validate a candidate and return the PRE-INSTALL DISCLOSURE. Writes nothing
    into apps/ or platform.state.yaml. Accepts a JSON {ref} (an id in the signed index, or — while
    CATALOG_URL_REFS is `warn` — a public https address) or an uploaded file."""
    if request.headers.get(OFFICE_HEADER):
        # It fetches from the network and reads what it fetched (DGO-604): a linked office installs an app
        # on itself, so it has nothing to preview here, and `catalog/install` refuses it anyway.
        return jsonify(error="a linked office does not preview installs in this office"), 403
    if appinstall is None:
        return jsonify(error=f"catalog unavailable: {_CATALOG_IMPORT_ERROR}"), 503
    _stage_gc()
    work = tempfile.mkdtemp(prefix="dgo-install-")
    url = ""
    try:
        up = request.files.get("file")
        if up and up.filename:
            blob_path = os.path.join(work, os.path.basename(up.filename) or "artifact.zip")
            up.save(blob_path)
            ref, body = blob_path, {}
        else:
            body, bad = _json_object()
            if bad:
                shutil.rmtree(work, ignore_errors=True)
                return bad
            ref = (body.get("ref") or "").strip()
            if not ref:
                shutil.rmtree(work, ignore_errors=True)
                return jsonify(error="no ref and no file"), 400
            if not appinstall._looks_like_id(ref):
                why = ("not a catalog source: give an app id from the signed catalog, or upload the file"
                       if not ref.lower().startswith("https://") or CATALOG_URL_REFS == "refuse"
                       else _public_https(ref))
                if why:
                    shutil.rmtree(work, ignore_errors=True)
                    return jsonify(error=why), 400
                print(f"[app-management] catalog/preview: fetched an https address that is not a catalog "
                      f"source ({urllib.parse.urlsplit(ref).hostname}); with CATALOG_URL_REFS=refuse it is "
                      f"refused (DGO-604)", file=sys.stderr, flush=True)
                url = ref
                name = os.path.basename(urllib.parse.urlsplit(ref).path) or "artifact.zip"
                ref = os.path.join(work, re.sub(r"[^A-Za-z0-9._-]", "_", name))
                _fetch_public(url, ref)
        app_dir, prov = appinstall.stage(
            # the index is always this office's own: a caller-named index is a caller-named fetch
            ref, index_ref=None,
            expect_sha=(body.get("sha256") or None),
            # An UPLOAD is an operator handing the platform a file it chose. There is no signature
            # to demand, so it is accepted and reported as unverified — unless its hash happens to
            # match an entry in the signed index, which stage() checks and upgrades.
            allow_unverified=bool(body.get("allow_unverified") or (up and up.filename)),
            workdir=os.path.join(work, "stage"))
        if url:
            prov["ref"] = url        # say where it came from, not the temp file it was saved to
            if "artifact_url" in prov:
                prov["artifact_url"] = url
        manifest, cat, state, dis, refusals = appinstall.inspect(app_dir, prov)
    except SystemExit as e:          # reconcile.py exits on a broken catalog; do not take us with it
        shutil.rmtree(work, ignore_errors=True)
        return jsonify(error=f"catalog is not loadable: {e}"), 500
    except Exception as e:
        shutil.rmtree(work, ignore_errors=True)
        return jsonify(error=str(e)), 400
    token = secrets.token_urlsafe(18)
    _STAGED[token] = {"work": work, "dir": str(app_dir), "id": manifest.get("id"),
                      "prov": prov, "disclosure": dis, "refusals": refusals,
                      "created": time.time()}
    return jsonify(token=token, id=manifest.get("id"), version=manifest.get("version"),
                   provenance={k: v for k, v in prov.items() if k != "entry"},
                   disclosure=dis, refusals=refusals, installable=not refusals)


@app.post("/api/catalog/install")
def api_catalog_install():
    """Complete a previewed install: place the STAGED bytes, then hand over to the SAME lifecycle
    every other install uses (`_lifecycle`) so there is one code path that starts an app."""
    if request.headers.get(OFFICE_HEADER):
        # It writes apps/<id> AND enables it — this office's own state twice over. A peer installs an
        # app on itself; a move places one HERE through `enable` with `restore`, from THIS office's
        # own screen (the mover's request is not one that arrived over a link).
        return jsonify(error="a linked office does not install into this office"), 403
    if appinstall is None:
        return jsonify(error=f"catalog unavailable: {_CATALOG_IMPORT_ERROR}"), 503
    body, bad = _json_object()
    if bad:
        return bad
    st = _STAGED.get((body.get("token") or "").strip())
    if not st:
        return jsonify(error="unknown or expired staging token — preview again"), 410
    if st["refusals"]:
        return jsonify(error="refused: " + "; ".join(st["refusals"])), 409
    aid = st["id"]
    # An app the herd runs on another office, installed here from a catalog, is a second one (DGO-1743): asked before
    # a byte is placed, and the staged bytes kept, so the screen can ask the person and send the same token again.
    held = _herd_held(aid, body)
    if held:
        return held
    with _LIFECYCLE:
        try:
            # placed DISABLED, then enabled through the normal lifecycle below — so an install
            # goes through exactly the transitions an operator's enable click does.
            appinstall.place(st["dir"], aid, enable=False)
        except Exception as e:
            return jsonify(error=f"place failed: {e}"), 500
    shutil.rmtree(_STAGED.pop(body["token"])["work"], ignore_errors=True)
    resp, code = _lifecycle(aid, True)    # the one bring-up; 202 while it is still going
    data = resp.get_json()
    data["installed_from"] = st["prov"].get("how")
    data["verified"] = bool(st["prov"].get("verified"))
    return jsonify(**data), code


# ── business templates: the cases the store offers, as a template one installs (DGO-1689) ─────
#
# A template is the BUSINESS DOMAIN a client lives in, and what this office already answers it
# with: `templates/<id>.yaml` names the needs and the app that already does each one, plus the app
# set to install. It is DATA — a new case is one file, read on every request, so nothing is
# compiled, registered or restarted to add one.
#
# Why here and not in the compiler: this IS the store. The apps screen is this app's surface and an
# install is this app's lifecycle, so a second writer of the same store would be exactly the drift
# the catalog module exists to prevent. What a template is NOT is a new install mechanism —
# installing one runs the same `_apply` a person's "install" click runs, app after app, and an app
# that is already on is skipped, so installing twice is not an event.
#
# What it refuses, loudly, is a template that cannot be installed as written: an app that is not in
# this repo, a core platform app (the base is nobody's vertical, and "installing" it is a lie), an
# empty app set, or a `needs` row whose app is not in `apps`. Such a template is still LISTED — with
# the sentence that says why — and the install route answers 409 instead of doing half of it.
TEMPLATES = os.path.join(REPO, "platform-base", "app-management", "templates")
_TEMPLATE_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")


def _template_problems(t, stem, by_id):
    """Every complaint one template earns, as sentences a person can act on (empty = installable)."""
    p = []
    if t.get("id") != stem:
        p.append(f"ה-id '{t.get('id')}' אינו שם הקובץ '{stem}' — השניים חייבים להיות זהים")
    if not _TEMPLATE_ID.match(str(t.get("id") or "")):
        p.append("ה-id חייב להיות lowercase-kebab (a-z, 0-9 ומקפים)")
    if not (t.get("title") or {}).get("he"):
        p.append("אין `title.he` — לתבנית בלי שם אין כרטיס במסך")
    apps = t.get("apps") or []
    if not apps:
        p.append("`apps` ריק — תבנית שאינה מתקינה דבר אינה תבנית")
    for aid in apps:
        a = by_id.get(aid)
        if a is None:
            p.append(f"היישום '{aid}' אינו במאגר הזה")
        elif a.get("core"):
            p.append(f"'{aid}' הוא יישום ליבה — אף תחום עסקי אינו מתקין את התשתית")
    # EVERY need names who answers it, and that answer is part of what gets installed. A row that
    # points outside `apps` is the half-installed template this validation exists to prevent.
    for row in t.get("needs") or []:
        if row.get("app") not in apps:
            p.append(f"הצורך «{row.get('need') or '—'}» מפנה ל-'{row.get('app')}', שאינו ב-`apps`")
    return p


def _template_read(path, by_id):
    """One template, normalised and validated. A file that will not parse is a template with problems."""
    stem = os.path.basename(path)[:-5]
    try:
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    except Exception as e:                                   # noqa: BLE001 — reported, never raised
        return {"id": stem, "title": {}, "who": "", "promise": "", "needs": [], "apps": [],
                "problems": [f"הקובץ אינו YAML קריא — {e}"]}
    if not isinstance(raw, dict):
        return {"id": stem, "title": {}, "who": "", "promise": "", "needs": [], "apps": [],
                "problems": ["הקובץ אינו מקרה עסקי: הוא לא מפה"]}
    title = raw.get("title") if isinstance(raw.get("title"), dict) else {}
    needs = [{"need": str(n.get("need") or "").strip(), "app": str(n.get("app") or "").strip(),
              "how": str(n.get("how") or "").strip()}
             for n in (raw.get("needs") or []) if isinstance(n, dict)]
    t = {"id": str(raw.get("id") or "").strip(),
         "title": {"he": str(title.get("he") or "").strip(), "en": str(title.get("en") or "").strip()},
         "who": str(raw.get("who") or "").strip(),
         "promise": str(raw.get("promise") or "").strip(),
         "needs": needs,
         "apps": [str(a).strip() for a in (raw.get("apps") or []) if str(a).strip()]}
    t["problems"] = _template_problems(t, stem, by_id)
    return t


def _templates(cat=None):
    """Every case in the store, read from disk now — a new file needs no restart and no compile."""
    cat = _catalog() if cat is None else cat
    by_id = {a["id"]: a for a in cat}
    return [_template_read(path, by_id)
            for path in sorted(glob.glob(os.path.join(TEMPLATES, "*.yaml")))]


def _template_row(aid, cat_by_id):
    """One app of a template, as the plan reads it: what is here, and what pressing install does."""
    a = cat_by_id.get(aid) or {}
    enabled = bool(a.get("enabled"))
    installed = bool(a.get("installed")) or enabled
    # "installed" = on and left alone; "enable" = already here, containers exist, switched off;
    # "install" = comes up from nothing (created, then the same bring-up every install gets).
    action = "installed" if enabled else ("enable" if installed else "install")
    return {"id": aid, "name": a.get("name") or aid, "installed": installed, "enabled": enabled,
            "state": a.get("state") or "", "action": action}


def _template_json(t, cat=None):
    cat = _catalog() if cat is None else cat
    by_id = {a["id"]: a for a in cat}
    rows = [_template_row(aid, by_id) for aid in t["apps"]]
    return {**t,
            "ready": not t["problems"],
            "name": t["title"].get("he") or t["id"],
            "assets": [{**n, **(by_id.get(n["app"]) or {})} for n in t["needs"]],
            "plan": rows,
            "counts": {k: sum(1 for r in rows if r["action"] == k)
                       for k in ("installed", "enable", "install")}}


def _template_install(t):
    """The job a template install runs: this app's own bring-up, app after app, in the order the
    case declares. An app already on is skipped; a failure stops nothing that comes after it — the
    answer says which one failed, and the rest of the case is still brought up."""
    def work(step):
        done, skipped, failed = [], [], []
        for aid in t["apps"]:
            step(aid)
            if _disposition(_load_state().get(aid)) == "enabled":
                skipped.append(aid)
                continue
            m = _manifest(aid)
            if not m:
                failed.append({"id": aid, "error": "unknown app"})
                continue
            payload, code = _apply(aid, m, True, lambda name, _a=aid: step(f"{_a} · {name}"))
            if code == 200 and payload.get("ok"):
                done.append(aid)
            else:
                why = payload.get("error") or "; ".join(payload.get("create_errors") or []) or f"HTTP {code}"
                failed.append({"id": aid, "error": why})
        return ({"ok": not failed, "template": t["id"], "installed": done,
                 "skipped": skipped, "failed": failed}, 200 if not failed else 500)
    return work


@app.get("/api/templates")
def api_templates():
    """The business cases, each with every app's live state — the reading the screen draws."""
    cat = _catalog()
    return jsonify(templates=[_template_json(t, cat) for t in _templates(cat)], at=time.time())


@app.get("/api/templates/<tid>")
def api_template(tid):
    cat = _catalog()
    t = next((x for x in _templates(cat) if x["id"] == tid), None)
    if not t:
        return jsonify(error="unknown template", id=tid), 404
    return jsonify(**_template_json(t, cat))


@app.get("/api/templates/<tid>/job")
def api_template_job(tid):
    job = _JOBS.get(f"template:{tid}")
    if not job:
        return jsonify(error="no install of this template was run here", id=tid), 404
    return _job_answer(f"template:{tid}", job, 0)


@app.post("/api/templates/<tid>/install")
def api_template_install(tid):
    """Install a business case: the app set it declares, through the one lifecycle there is.

    Installing a template ENABLES APPS, which is the owner's decision (not this API's), so the
    request must NAME the template it confirms — a call that does not is refused. `dry_run` says
    what would happen and writes nothing. A request that crossed a link is refused outright (§9):
    an office's app set is its own.
    """
    if request.headers.get(OFFICE_HEADER):
        return jsonify(error="a linked office does not install into this office"), 403
    body = request.get_json(silent=True) or {}
    cat = _catalog()
    t = next((x for x in _templates(cat) if x["id"] == tid), None)
    if not t:
        return jsonify(error="unknown template", id=tid), 404
    view = _template_json(t, cat)
    if not view["ready"]:
        return jsonify(error="the template cannot be installed as written — nothing was changed",
                       id=tid, refused=view["problems"]), 409
    if body.get("dry_run"):
        return jsonify(ok=True, id=tid, dry_run=True, plan=view["plan"], counts=view["counts"],
                       install=[r["id"] for r in view["plan"] if r["action"] != "installed"]), 200
    if str(body.get("confirm") or "") != tid:
        return jsonify(error="installing a template turns apps on — the owner's decision: send "
                             f"confirm={tid} to install it", id=tid), 400
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    key = f"template:{tid}"
    job = _JOBS.get(key)
    if not job or job["finished"].is_set():          # a second install joins the one in flight
        job = _start_job(key, _template_install(t))
    return _job_answer(key, job, BRINGUP_WAIT_S)


# ── this office's own record — the install wizard's ONE write ─────────────────────────────────
#
# Who this office is: its name, the animal and hue that mark its apps on every linked office, the
# terms it accepted and when its wizard finished. It is the `office:` block of platform.state.yaml,
# written by the compiler (`reconcile.set_office`, the file's one writer — shelled like
# `_set_disposition`, and for the same reason) and read by the console to decide whether a visitor
# meets the install wizard or the shell. The wizard (platform-base/console/static/install.*) is the
# only writer; `installed_at` is its last step's signature.

# `office-get` shells the whole compiler to read one block of the state file — 1.35–1.8 s on the HP
# (2026-12-04), and the console asks on every entry, so the home's first byte waited on it. The answer
# is kept until the file itself changes (its mtime and size), and a write here drops it at once.
_OFFICE_GET = {"key": None, "rec": None, "installed": None}
_OFFICE_GET_LOCK = threading.Lock()


def _state_key():
    try:
        st = os.stat(STATE)
        return (st.st_ino, st.st_mtime_ns, st.st_size)     # the compiler writes by rename: a new inode
    except OSError:
        return None


def _office_get():
    key = _state_key()
    with _OFFICE_GET_LOCK:
        if key is not None and _OFFICE_GET["key"] == key:
            rec = _OFFICE_GET["rec"]
            return dict(rec) if isinstance(rec, dict) else rec
    r = subprocess.run(["python3", RECONCILE, "office-get"], cwd=REPO,
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "office-get failed").strip()[:300])
    rec = json.loads(r.stdout or "{}")
    with _OFFICE_GET_LOCK:
        _OFFICE_GET.update(key=key, rec=rec, installed=None)
    return dict(rec) if isinstance(rec, dict) else rec


def _installed_kept(rec):
    """`_office_installed(rec)`, kept with the record under the same key of the state file. An office with no wizard
    signature (the HP) is «installed» by its enabled apps, and reading every app.json for that cost ~0.5 s on EVERY
    ask after the record itself was cached (measured 2026-12-05: 449–731 ms warm, msg 3059). Enabling an app writes
    the state file, so the key changes and the answer is worked out again."""
    key = _state_key()
    with _OFFICE_GET_LOCK:
        if key is not None and _OFFICE_GET["key"] == key and _OFFICE_GET["installed"] is not None:
            return _OFFICE_GET["installed"]
    known = _office_installed(rec)
    with _OFFICE_GET_LOCK:
        if key is not None and _OFFICE_GET["key"] == key:
            _OFFICE_GET["installed"] = known
    return known


def _office_set(fields, by="wizard"):
    """(written, errors) — the compiler validates before it writes; its sentences come back as-is."""
    r = subprocess.run(["python3", RECONCILE, "office-set", "--by", by], cwd=REPO,
                       input=json.dumps(fields), capture_output=True, text=True, timeout=30)
    with _OFFICE_GET_LOCK:
        _OFFICE_GET["key"] = None       # a write inside the same mtime tick must not be read back stale
        _OFFICE_GET["installed"] = None
    if r.returncode != 0:
        said = [ln.strip().lstrip("- ").strip() for ln in (r.stderr or r.stdout or "").splitlines()]
        return False, [s for s in said if s] or ["office record refused"]
    return True, []


def _office_installed(rec):
    """Installed = the wizard's own signature (`installed_at`) — OR any layer-3 app switched on.

    The second half is for the offices that existed before the wizard did: measured 2026-10-09 on
    hp-laptop, the first console image carrying the wizard served it at `/` to an office running
    twenty apps, because no record had ever been written there. An office with an installable app
    enabled was set up — by this wizard or by a person before it — and must never be handed the
    wizard again. An office whose owner chose zero apps still counts as installed through its record.
    """
    if rec.get("installed_at"):
        return True
    try:
        state = _load_state()
        manifests = _load_manifests()
        roots = {m.get("id"): m.get("_root") for m in manifests}
        # an app the product ships as part of the core office (`"core": true` — the extensions, which a
        # fresh core office runs before anybody chose an app, DGO-1090) is not a sign the wizard has run
        core = {m.get("id") for m in manifests if m.get("core") is True}
    except Exception:
        return False
    return any(_disposition(entry) == "enabled" and roots.get(aid) == "apps" and aid not in core
               for aid, entry in state.items())


@app.get("/api/office")
def api_office_get():
    """`{office: {…}, installed: bool}` — see `_office_installed` for what "installed" means; until it is, `asked` too."""
    try:
        rec = _office_get()
    except Exception as e:
        return jsonify(error=str(e)), 500
    installed = _installed_kept(rec)
    if installed:
        return jsonify(office=rec, installed=installed)
    try:
        asked = _setup_asked()
    except Exception:                                    # noqa: BLE001 — the wizard opens without its ticks, never not at all
        app.logger.exception("setup: what was asked for this office could not be read")
        asked = []
    return jsonify(office=rec, installed=installed, **({"asked": asked} if asked else {}))


@app.put("/api/office")
def api_office_put():
    if request.headers.get(OFFICE_HEADER):
        # Who THIS office is — its name, its animal, its colour — is its own to say. A linked office
        # reads the record through the catalog; it does not write it (§9 of the pairing contract).
        return jsonify(error="a linked office does not write this office's identity"), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="the office record is a JSON object of its fields"), 400
    ok, errs = _office_set(body)
    if not ok:
        return jsonify(error="; ".join(errs), errors=errs), 400
    try:
        rec = _office_get()
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(ok=True, office=rec, installed=_office_installed(rec))


# ── the waker (DGO-1270; every app since DGO-3573) ───────────────────────────────────────────────
# The compiler gives an app's routes a copy of their routers on THIS service, at priority 1, behind the
# same sign-in and then a header naming the app (reconcile.on_demand_labels) — every route of every app
# since DGO-3573, not only `routing.on_demand` ones (a router at priority 1 of its own has no copy). While
# the app runs, its own routers win; once its containers stop — autoheal's idle window, or a hand — its
# address lands here. The answer starts its containers — `docker start`, the same container as compiled —
# and is a page that reloads itself until the app's own routers take the address back (traefik routes to a
# container only once it is healthy, so the page keeps answering while it boots). The console asks the same
# start for a tile it proxies, and the link's door for an app it gives a linked office (`api_wake`): an app
# switched on here that is not running starts when someone opens it (the owner, msg 5440: «פותחים את זה, זה
# אמור להידלק, להיפתח»). What stays off: an app switched off here, and one stopped by hand (`api_stop`) while
# its hold lasts — who stopped it and why is what its tile says instead.
WAKE_HEADER = "X-Dgo-Wake"
_WAKE_LOCK = threading.Lock()

# ── stopped by hand (DGO-3573) ───────────────────────────────────────────────────────────────────
# Examplex's «קלוד דסקטופ» was stopped with a bare `docker stop` from another office's shell (15.12 21:41Z) and
# stayed off for two days: nothing said who stopped it or why, and opening its tile did not start it. A stop
# by hand is `dgo apps stop <id> --why …` now: the hold — who, why, until when — is written BEFORE the
# containers stop, the waker leaves the app off while it holds and says so, and when it ends the app is
# started again (`_holds_pass`). A container stopped any other way holds nothing: opening it starts it, and
# gate G138 names it. The holds live with this app's state, data/app-management/ (never in git).
HOLDS = os.path.join(REPO, "data", "app-management", "holds.json")
ABSENT = os.path.join(REPO, "data", "app-management", "absent.json")     # the apps that are on and are not here (_absent_due)
ABSENT_AFTER = 1800
NOTIFY_URL = os.getenv("NOTIFICATIONS_URL", "http://notifications:8977").rstrip("/")
COMPILED = os.path.join(REPO, ".generated", "compose.yml")     # the apps this office compiles (reconcile render)
SELF = "app-management"                                         # the one app no hand stops: it ends the holds
BOOT_GRACE = 120          # a container started this recently and not answering yet is starting, not hung
HOLD_DEFAULT = 2 * 3600
HOLD_MAX = 7 * 86400
_HOLD_FOR = re.compile(r"([1-9][0-9]{0,4})([mhd])")
_HOLDS_LOCK = threading.Lock()
_HOLDS_PASS = threading.Event()


def _holds():
    """{app id: {by, why, at, until}} — every hold written, ended or not (`_hold_of` reads one that holds)."""
    try:
        with open(HOLDS, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in doc.items() if isinstance(v, dict)} if isinstance(doc, dict) else {}


def _holds_write(doc):
    os.makedirs(os.path.dirname(HOLDS), exist_ok=True)
    try:                                       # a file that is not JSON is kept aside, never written over
        with open(HOLDS, encoding="utf-8") as f:
            json.load(f)
    except ValueError:
        os.replace(HOLDS, f"{HOLDS}.unreadable-{int(time.time())}")
    except OSError:
        pass
    tmp = HOLDS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, HOLDS)


def _clock(t):
    """An instant as the office reads it: day.month hour:minute, in the host's zone (BBOX_HOST_TZ)."""
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(int(t), ZoneInfo(os.getenv("BBOX_HOST_TZ") or "UTC")).strftime("%d.%m %H:%M")
    except Exception:                                          # noqa: BLE001 — no zone data in the image
        return time.strftime("%d.%m %H:%M UTC", time.gmtime(int(t)))


def _hold_of(aid, doc=None, now=None):
    """The hold on an app stopped by hand while it lasts, with its two instants said — else None."""
    h = (_holds() if doc is None else doc).get(aid)
    now = time.time() if now is None else now
    if not h or not isinstance(h.get("until"), (int, float)) or h["until"] <= now:
        return None
    return {**h, "at_text": _clock(h.get("at") or 0), "until_text": _clock(h["until"])}


def _hold_seconds(raw):
    """How long a stop by hand holds: `for` as "30m", "2h", "1d" — 1 minute to 7 days, 2 hours when unsaid;
    None for anything else."""
    if raw in (None, ""):
        return HOLD_DEFAULT
    m = _HOLD_FOR.fullmatch(str(raw).strip())
    secs = int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)] if m else 0
    return secs if 60 <= secs <= HOLD_MAX else None


def _holds_due(now=None):
    """Ends every hold whose time is up: the hold is dropped, and the app — still switched on here — is started
    again. The ids it started."""
    now = time.time() if now is None else now
    with _HOLDS_LOCK:
        doc = _holds()
        due = [a for a, h in doc.items() if not isinstance(h.get("until"), (int, float)) or h["until"] <= now]
        if not due:
            return []
        for a in due:
            doc.pop(a, None)
        _holds_write(doc)
    state, done = _load_state(), []
    for a in due:
        m = _manifest(a)
        if (not m or m.get("_broken") or docker_sdk is None
                or (_disposition(state.get(a)) != "enabled" and a not in _compiled_apps())):
            print(f"[hold] {a}: the hold ended; it is not switched on here, so nothing was started", flush=True)
            continue
        woke, st = _wake(_services_of(m), wait=True, aid=a)      # a new hold written meanwhile is asked again
        print(f"[hold] {a}: the hold ended — started {woke or '-'} ({st})", flush=True)
        done.append(a)
    return done


def _absent_rows(rows):
    """The apps that are on here and of which there is NOTHING: no container, running or stopped. An app whose
    containers fell is autoheal's to say, and it has a container to say it of; one whose bring-up broke before its
    first container was only a row of this catalog. One stopped by hand, archived, or being brought up now is none."""
    busy = {a for a, j in list(_JOBS.items()) if not j["finished"].is_set()}
    return [a for a in rows if a["enabled"] and not a["archived"] and not a.get("hold") and a["id"] not in busy
            and a.get("total") and a.get("present") == 0]


def _absent_due(rows, now=None):
    """Says each such app ONCE, after it has been so for ABSENT_AFTER (an update removes a container for a moment),
    and ends that notice when it is here again (DGO-4253). The three apps of the staging office that this was written
    on had been «on» for hours, and the report said that all of its apps run. Returns what was said, for the log."""
    now = time.time() if now is None else now
    try:
        with open(ABSENT, encoding="utf-8") as f:
            was = json.load(f)
    except (OSError, ValueError):
        was = {}
    was, said = {k: v for k, v in was.items() if isinstance(v, dict)} if isinstance(was, dict) else {}, []

    def tell(aid, one, back):
        """Whether the notice centre took it; it is kept as unsaid until it did."""
        he, en = one["he"], one["en"]
        t_he, b_he, t_en, b_en = (
            (f"«{he}» פועל שוב", "", f"{en} is running again", "") if back else
            (f"«{he}» דלוק ואינו פועל", "היישום דלוק בלשכה, אבל שום חלק שלו לא קיים כאן: כנראה ההתקנה נקטעה. "
             "אפשר להפעיל אותו ממסך היישומים.", f"{en} is on and does not run",
             "The app is on in this DGO, and no part of it exists here: its installation was probably cut off. "
             "It can be started from the apps screen."))
        code, _ = _call("POST", f"{NOTIFY_URL}/api/notifications", {
            "source": SELF, "source_id": f"{aid}:absent:{int(one['since'])}", "title": t_he, "body": b_he,
            "title_en": t_en, "body_en": b_en, "level": "info" if back else "error",
            "meta": {"app": aid, **({"state": "resolved"} if back else {})}}, timeout=5)
        if code in (200, 201):
            said.append((aid, "back" if back else "absent"))
        return code in (200, 201)

    here, new = {a["id"]: a for a in _absent_rows(rows)}, {}
    for aid, a in here.items():
        one = new[aid] = {"since": now, "told": False, **was.get(aid, {}), "he": a["name"], "en": a["name_en"]}
        if not one["told"] and now - one["since"] >= ABSENT_AFTER:
            one["told"] = tell(aid, one, back=False)
    for aid, one in was.items():
        if aid not in here and one.get("told") and not tell(aid, one, back=True):
            new[aid] = one                                     # the notice centre did not answer: said the next time
    if new != was:
        os.makedirs(os.path.dirname(ABSENT), exist_ok=True)
        with open(ABSENT + ".tmp", "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(ABSENT + ".tmp", ABSENT)
    return said


def _holds_pass(every=60):
    """One pass a minute over the holds, in this one worker (gunicorn -w 1), from the first request on; and every
    tenth, over the apps that are on and are not here."""
    n = 0
    while True:
        time.sleep(every)
        n += 1
        try:
            _holds_due()
        except Exception as e:                                 # noqa: BLE001 — the next minute tries again
            print(f"[hold] the pass failed: {type(e).__name__}: {e}", flush=True)
        if n % 10:
            continue
        try:
            for aid, what in _absent_due(_catalog()):
                print(f"[absent] {aid}: {what}", flush=True)
        except Exception as e:                                 # noqa: BLE001 — the next look tries again
            print(f"[absent] the look failed: {type(e).__name__}: {e}", flush=True)


def _app_named(name):
    """The manifest a caller names: an app's id, a tile's alias or id (the console proxies a tile by its alias),
    or one of its compose services (the link's door connects to a service) — None when no app here is that."""
    m = _manifest(name)
    if m:
        return m
    mans = [m for m in _load_manifests() if not m.get("_broken")]
    for m in mans:
        if any(isinstance(r, dict) and name in ((r.get("module") or {}).get("alias"), (r.get("module") or {}).get("id"))
               for r in m.get("routing") or []):
            return m
    return next((m for m in mans if name in _services_of(m)), None)


def _on_demand(m):
    return any(isinstance(r, dict) and r.get("on_demand") for r in (m or {}).get("routing") or [])


# How a container ends when it is STOPPED: 0 or 143 (it took the SIGTERM), 137 (killed at the end of
# the grace) — and not by the kernel's OOM killer, which ends it with 137 too.
_STOPPED_CODES = (0, 137, 143)


def _asleep(services, cidx, m):
    """An on-demand app whose every container ended as a stop does, not as a crash: asleep, not fallen."""
    if not _on_demand(m) or cidx is None:
        return False
    rows = [cidx[s] for s in services if s in cidx]
    return bool(rows) and all(r["status"] == "exited" and r.get("exit_code") in _STOPPED_CODES
                              and not r.get("oom") for r in rows)


def _started_since(st):
    """Seconds since a container last started (its State.StartedAt), or None."""
    import calendar
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", str((st or {}).get("StartedAt") or ""))
    if not m or m.group(1).startswith("0001"):
        return None
    return time.time() - calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S"))


def _wake(services, wait=False, aid=None):
    """Start an app's stopped containers: (started, state). One start at a time — a request that finds a
    start under way only answers, it never queues behind it (`wait`: the holds' pass does) — and `api_stop`
    takes the same lock, so a stop by hand and a start never cross: the hold on `aid` is asked again under
    it. Nothing is CREATED here: a missing container is the lifecycle's to make (enable/apply, under its
    locks), so it is said, not built in a request thread. A one-shot job that finished (exited 0, `restart:
    no` — the rule `_app_runtime` counts it by) is done, not stopped, and is not run again; a `compose run`
    left behind carries the service's label too, and is not the service. state: "starting" (started now,
    probing, or started less than BOOT_GRACE ago), "running" (every container up a while and none failing
    its probe — so not answering is not «starting»), "missing", "unhealthy" (running, its probe fails), or
    "held" (stopped by hand meanwhile)."""
    if not (_WAKE_LOCK.acquire(timeout=30) if wait else _WAKE_LOCK.acquire(blocking=False)):
        return [], "starting"
    try:
        if aid and _hold_of(aid):
            return [], "held"
        client = docker_sdk.from_env(timeout=_CIDX_TIMEOUT)
        started, have, sick, booting = [], set(), False, False
        for svc in services:
            for c in client.containers.list(all=True, filters={"label": [
                    f"com.docker.compose.project={PROJECT}", f"com.docker.compose.service={svc}"]}):
                if (c.labels or {}).get("com.docker.compose.oneoff") == "True":
                    continue                               # a `compose run` of the service: never its container
                have.add(svc)
                st = c.attrs.get("State") or {}
                health = (st.get("Health") or {}).get("Status")
                policy = ((c.attrs.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name") or "no"
                if c.status == "exited" and st.get("ExitCode") == 0 and policy == "no":
                    continue                               # a job that ran and ended, as its author meant
                if c.status != "running":
                    c.start()
                    started.append(svc)
                elif health == "unhealthy":
                    sick = True
                elif health == "starting" or (_started_since(st) or BOOT_GRACE) < BOOT_GRACE:
                    booting = True
        _CIDX["at"] = 0.0                                  # the next catalog read sees it starting
        if any(s not in have for s in services):
            return started, "missing"
        if started or booting:
            return started, "starting"
        return started, "unhealthy" if sick else "running"
    finally:
        _WAKE_LOCK.release()


_WAKE_SAID = {
    "starting": (4, "הוא היה כבוי, ועולה עכשיו. הדף יתרענן לבד ויפתח אותו כשיהיה מוכן."),
    "running": (2, "הוא פועל, והדף יפתח אותו עוד רגע."),
    "unhealthy": (30, "הוא פועל, אבל בדיקת התקינות שלו נכשלת. הדף ינסה שוב בעוד חצי דקה."),
    "missing": (30, "המכולה שלו חסרה בלשכה. אפשר להפעיל אותו שוב ממסך היישומים."),
    "failed": (30, "ההפעלה נכשלה. הדף ינסה שוב בעוד חצי דקה."),
    "held": (60, ""),
    "off": (60, "הוא כבוי בלשכה הזו. אפשר להפעיל אותו ממסך היישומים."),
}
_WAKE_RECENT = {}     # name asked → (monotonic, status, answer, manifest): one evaluation per name per WAKE_REUSE s
WAKE_REUSE = 3.0
_COMPILED = {"key": None, "apps": frozenset()}


def _compiled_apps():
    """The app folders this office compiles (`.generated/compose.yml`'s include list, by folder name): an app the
    plan brings in as a provider runs here though its own state says disabled (n8n on the HP), and opening it
    starts it like any other. Empty when the file cannot be read — then the state alone decides."""
    try:
        st = os.stat(COMPILED)
        if _COMPILED["key"] != (st.st_mtime_ns, st.st_size):
            with open(COMPILED, encoding="utf-8") as f:
                inc = (yaml.safe_load(f) or {}).get("include") or []
            dirs = [(i.get("project_directory") or os.path.dirname(str(i.get("path") or ""))) if isinstance(i, dict)
                    else os.path.dirname(str(i)) for i in inc]
            _COMPILED.update(key=(st.st_mtime_ns, st.st_size),
                             apps=frozenset(os.path.basename(d.rstrip("/")) for d in dirs if d))
    except (OSError, ValueError, AttributeError, yaml.YAMLError):
        return frozenset()
    return _COMPILED["apps"]


def _wake_named(name, find, by):
    """`_wake_app` for the app `find(name)` gives, its answer reused for WAKE_REUSE s: when traefik drops a loaded
    app, every call of its open screens lands here at once, and each would read every manifest again."""
    hit = _WAKE_RECENT.get(name)
    if hit and time.monotonic() - hit[0] < WAKE_REUSE:
        return hit[1], hit[2], hit[3]
    m = find(name)
    status, said = _wake_app(m, by)
    _WAKE_RECENT[name] = (time.monotonic(), status, said, m)
    return status, said, m


def _wake_said(state, m=None, hold=None):
    """(how often the page asks again, its sentence) — an on-demand app's start and a hold say their own."""
    every, said = _WAKE_SAID[state]
    if state == "starting" and _on_demand(m):
        said = "הוא נכבה כשלא השתמשו בו, ועולה עכשיו. הדף יתרענן לבד ויפתח אותו כשיהיה מוכן."
    elif state == "held" and hold:
        said = (f"{hold.get('by')} עצר אותו ביד ב־{hold.get('at_text')}: {hold.get('why')}. "
                f"הוא יחזור לפעול מעצמו ב־{hold.get('until_text')}.")
    return every, said


def _wake_page(title, state, failed="", m=None, hold=None):
    from html import escape
    every, said = _wake_said(state, m, hold)
    said, details = escape(english.words(said)), english.words("פרטים")
    raw = f"<details><summary>{details}</summary><pre>{escape(failed)}</pre></details>" if failed else ""
    head = english.words(f"{escape(title)} נעצר ביד" if state == "held" else f"{escape(title)} כבוי" if state == "off"
                         else f"מפעיל את {escape(title)}…")
    lang = 'lang="en" dir="ltr"' if english.on() else 'lang="he" dir="rtl"'
    return (f'<!doctype html><html {lang}><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="refresh" content="{every}">'
            f"<title>{head}</title>"
            f"<style>:root{{color-scheme:light dark}}body{{font:16px/1.6 system-ui,sans-serif;margin:0;"
            f"display:grid;place-items:center;min-height:100vh;text-align:center}}main{{padding:24px;max-width:28em}}"
            f"</style></head><body><main><h1>{head}</h1><p>{said}</p>{raw}</main></body></html>")


def _wake_app(m, by="", release=False):
    """The one start of the waker, for the edge's routes and for `api_wake`: (status, answer). An app with
    no containers, or none here, is 404; one switched off here and not compiled here 409 (it stays off,
    whatever routes are still up); one stopped by hand answers its hold and is left off — unless `release`,
    a person's start, which ends the hold first."""
    if not m or m.get("_broken") or not _services_of(m):
        return 404, {"error": f"{(m or {}).get('id') or 'that'} is not an app with containers here"}
    aid = m["id"]
    try:
        dispo = _disposition(_load_state().get(aid))
    except Exception:                                          # noqa: BLE001 — unknown is not "on"
        dispo = None
    if dispo != "enabled" and aid not in _compiled_apps():
        return 409, {"app": aid, "state": "off", "error": f"{aid} is switched off in this office"}
    if release:
        try:
            with _HOLDS_LOCK:
                doc = _holds()
                if doc.pop(aid, None) is not None:
                    _holds_write(doc)
                    print(f"[hold] {aid}: released by {by}", flush=True)
        except OSError as e:
            return 500, {"app": aid, "error": f"the hold could not be ended: {e}"}
        _WAKE_RECENT.clear()
    else:
        hold = _hold_of(aid)
        if hold:
            return 200, {"app": aid, "state": "held", "hold": hold, "started": [], "error": None}
    if docker_sdk is None:
        return 503, {"app": aid, "error": "docker socket unavailable"}
    failed = ""
    try:
        woke, state = _wake(_services_of(m), aid=aid)
    except Exception as e:                                     # noqa: BLE001 — said on the page, not a 500
        woke, state, failed = [], "failed", f"{type(e).__name__}: {e}"[:300]
    if woke or state not in ("starting", "running"):
        print(f"[wake] {aid} ({by or 'asked'}): started {woke or '-'} ({state}{': ' + failed if failed else ''})",
              flush=True)
    said = {"app": aid, "state": state, "started": woke, "error": failed or None}
    if state == "held":                                        # a hand stopped it while this asked
        said["hold"] = _hold_of(aid)
    return 200, said


@app.before_request
def _wake_on_demand():
    """Only a request the edge tagged with WAKE_HEADER; everything else goes on to its route. It starts
    only an app switched on here and not stopped by hand (`_wake_app`), and never for a caller that
    crossed a link: starting this office's containers is the lifecycle's to decide, and the §9 boundary
    gate G85 holds for the routes holds here too (the gate reads routes, so this hook is named in its
    place by this line). A linked office's open reaches an app through its door, which asks `api_wake`
    itself."""
    if not _HOLDS_PASS.is_set():
        _HOLDS_PASS.set()
        threading.Thread(target=_holds_pass, daemon=True, name="holds").start()
    aid = (request.headers.get(WAKE_HEADER) or "").strip()
    if not aid:
        return None
    if request.headers.get(OFFICE_HEADER):
        return jsonify(error="a linked office does not start this office's apps"), 403
    status, said, m = _wake_named(aid, _manifest, "edge")
    page = "text/html" in (request.headers.get("Accept") or "")
    # a disabled app's routes outlive it until the waker is recreated: a person gets a page that says so
    if status != 200 and not (status == 409 and page):
        return jsonify(said), status
    state = said["state"]
    every = _wake_said(state)[0]
    headers = {"Retry-After": str(every), "Cache-Control": "no-store"}
    if not page:
        return jsonify(waking=aid, started=said["started"], state=state, error=said["error"]), 503, headers
    names = m.get("title") or {}
    title = (names.get("en") if english.on() else "") or names.get("he") or names.get("en") or aid
    return Response(_wake_page(title, state, said.get("error") or "", m, said.get("hold")),
                    409 if status == 409 else 503, headers, content_type="text/html; charset=utf-8")


@app.post("/api/apps/<aid>/wake")
def api_wake(aid):
    """Start an app of this office that is switched on and not running (DGO-3573): what the console asks
    when a tile it proxies does not answer, what the link's door asks when an app it gives a linked office
    does not, and `dgo apps start <id>`. `aid` is the app's id, a tile's alias, or one of its compose
    services (`_app_named`). 200 with `state`: running · starting · held (stopped by hand: `hold` says who,
    why and until when) · missing · unhealthy · failed; 409 for an app switched off here. Body: `by`, who
    asks (for the log); `release: true` — a person's start of what a person stopped — ends the hold first.
    Refused for a request that crossed a link (the door asks from this office, for what it gives)."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        return jsonify(error="a linked office does not start this office's apps"), 403
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    by = _one_line(body.get("by"))[:80]
    release = body.get("release") is True
    if release and not by:
        return jsonify(error="a release says who ends the hold (by)"), 400
    if release:
        status, said = _wake_app(_app_named(aid), by, True)
    else:
        status, said, _m = _wake_named(aid, _app_named, by)
    return jsonify(said), status


def _one_line(s):
    """Words a person typed (`by`, `why`) as one line: a newline in them would write a line of its own into the log."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(s or "")).strip()


@app.post("/api/apps/<aid>/stop")
def api_stop(aid):
    """Stop an app BY HAND, for a reason and a while (DGO-3573) — `dgo apps stop <id> --why … [--for 2h]`.
    Body: `by` and `why` (both said, or 400), `for` ("30m", "2h", "1d"; 2 hours when unsaid, at most 7
    days). The hold is written before a container stops, so an open in between does not start it again;
    while it lasts the waker leaves the app off and its tile says who, why and until when; when it ends the
    app starts again (`_holds_pass`). The app stays switched on — off for good is `disable`. A core app may
    be held too (data-management for a restore, security for maintenance — each has a tile that would start
    it again); not this one, which is what ends a hold. Refused for a request that crossed a link. It takes
    the waker's lock, so a start under way and this stop never cross."""
    if request.headers.get(OFFICE_HEADER) and not _manages():
        return jsonify(error="a linked office does not stop this office's apps"), 403
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    why, by = _one_line(body.get("why")), _one_line(body.get("by"))
    if not why or not by or len(why) > 300 or len(by) > 80:
        return jsonify(error="a stop by hand says who stops it (by, ≤80) and why (why, ≤300)"), 400
    secs = _hold_seconds(body.get("for"))
    if secs is None:
        return jsonify(error='for: a while from 1 minute to 7 days ("30m", "2h", "1d")'), 400
    m = _manifest(aid)
    if not m or m.get("_broken"):
        return jsonify(error=f"{aid} is not an app here"), 404
    if aid == SELF:
        return jsonify(error=f"{aid} ends the holds and starts what they held — it is not stopped by hand; "
                             f"`dgo stop` brings the office down"), 409
    services = _services_of(m)
    if not services:
        return jsonify(error=f"{aid} has no containers to stop"), 409
    if docker_sdk is None:
        return jsonify(error="docker socket unavailable"), 503
    now = int(time.time())
    hold = {"by": by, "why": why, "at": now, "until": now + secs}
    stopped, errs = [], []
    if not _WAKE_LOCK.acquire(timeout=30):
        return jsonify(app=aid, error="a start is under way and did not end within 30 s — ask again"), 503
    try:
        with _app_lock(aid):
            try:
                with _HOLDS_LOCK:
                    doc = _holds()
                    doc[aid] = hold
                    _holds_write(doc)
            except OSError as e:
                return jsonify(app=aid, error=f"the hold could not be written, so nothing was stopped: {e}"), 500
            _WAKE_RECENT.clear()
            try:
                found = _app_containers(services)
            except Exception as e:                             # noqa: BLE001
                return jsonify(app=aid, error=f"the containers could not be listed: {e}", hold=_hold_of(aid)), 500
            for c in found:
                if c.status in ("running", "restarting"):
                    try:
                        c.stop(timeout=20)
                        stopped.append(c.name)
                    except Exception as e:                     # noqa: BLE001
                        errs.append(f"docker stop {c.name}: {e}")
    finally:
        _WAKE_LOCK.release()
    _CIDX["at"] = 0.0
    print(f"[stop] {aid}: stopped by hand by {by} until {_clock(hold['until'])} — {why} "
          f"({', '.join(stopped) or 'nothing was running'})", flush=True)
    return jsonify(app=aid, stopped=stopped, errors=errs, hold=_hold_of(aid)), (500 if errs else 200)


@app.get("/healthz")
def healthz():
    return jsonify(ok=True)


@app.get("/readyz")
def readyz():
    cidx = _container_index()
    return jsonify(ok=True, docker=cidx is not None, repo=os.path.isfile(STATE))


@app.get("/api/apps")
def api_apps():
    try:
        apps = _catalog()
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(
        project=PROJECT,
        counts={
            "total": len(apps),
            "installable": sum(1 for a in apps if not a["core"]),
            "running": sum(1 for a in apps if a.get("state") == "running"),
            "core": sum(1 for a in apps if a["core"]),
        },
        apps=apps,
    )


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/<path:path>")
def static_files(path):
    return send_from_directory(app.static_folder, path)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
