#!/usr/bin/env python3
"""G138 — an app switched on is never left stopped with nobody named, and opening it starts it (DGO-3573).

Examplex's «קלוד דסקטופ» was stopped with a bare `docker stop` from another office's shell on 15.12 21:41Z and
stayed off for two days: its tile said «האפליקציה לא ענתה» and opening it started nothing (the owner, msg
5440: «פותחים את זה, זה אמור להידלק, להיפתח»). The office now starts an app switched on here when it is
opened — the console asks its control plane for a tile it proxies, the link's door for an app it gives, and
the edge hands a stopped app's address to the waker — and a stop by hand is `dgo apps stop <id> --why …`,
which writes who, why and until when. This gate holds both halves:

STATIC (every run, office-free): the compiler gives every address an app answers a twin on the waker. Every
host a router of the compiled routing names (`Host(...)` in its rule) — of every app, every one switched on
— is named by a router on the waker (app-management) at priority 1 and service `dgo-wake`; a router that
sets its own priority at 1 or below is not asked (its twin would tie with it). Read by compiling the
checkout's routing in-process (reconcile.render_routing over every app, ~1 s). Not read: an app whose routes
carry their own labels (`emit_labels: false`) — the compiler writes nothing for it.

--live (the live lane, `dgo baseline` P3): the office's containers. A container of an app switched on here
that is not running — not a one-shot job that finished (exited 0, `restart: no`), not an on-demand app asleep
(every container of it ended as a stop does: 0, 137, 143, not OOM-killed), not stopped by hand while its hold
lasts (data/app-management/holds.json) — for more than --minutes (10) is named, with its exit code and since
when. A container that does not exist is not this gate's (the apps screen says «missing»). No engine is NO
VERDICT (exit 2), never a pass.

    python3 scripts/refactor/stopped-app-lint.py [--self-test] [--live [--minutes N]]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# it prints Hebrew: in the host's default encoding (cp1252 on Windows) it would die on its own output (G10, DGO-3581)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[2]
WAKE_SERVICE = "dgo-wake"
STOPPED_CODES = (0, 137, 143)
HOST = re.compile(r"Host\(`([^`]+)`\)")


# ── static: every address has a waker ────────────────────────────────────────────────────────────
def routers(labels):
    """{router: {field: value}} from a service's traefik labels (http routers only)."""
    out = {}
    for label in labels or []:
        key, _, value = str(label).partition("=")
        if key.startswith("traefik.http.routers."):
            name, _, field = key[len("traefik.http.routers."):].partition(".")
            out.setdefault(name, {})[field] = value
    return out


def low(fields):
    p = (fields.get("priority") or "").strip()
    return bool(re.fullmatch(r"-?[0-9]{1,9}", p)) and int(p) <= 1


def unwoken(services, waker, proxied=frozenset()):
    """[(service, router, host)] — every host an app's router answers that no twin on the waker names.
    `proxied`: the console's passthrough routers (`/a/<alias>/` on the console's address, straight to the app):
    once the app stops they are gone and the console's own router answers the path — its proxy asks the
    control plane to start the app (DGO-3573) — so they need no twin."""
    labels = (services.get(waker) or {}).get("labels") or []
    defined = {str(l).split("=", 1)[0].split(".")[3] for l in labels
               if str(l).startswith("traefik.http.middlewares.")}

    def lasts(mw):
        """A middleware still there while the app is down: a provider's (`@file`), or one the waker declares —
        never one only the app's own container does (traefik drops a router naming a middleware it cannot find)."""
        mw = mw.strip()
        if "@" in mw and not mw.endswith("@docker"):
            return True                                          # a provider's: @file, @internal
        return mw.split("@")[0] in defined                       # a docker one: only if the waker declares it

    woken = set()
    for name, f in routers(labels).items():
        if (f.get("service") == WAKE_SERVICE and f.get("priority") == "1"
                and all(lasts(m) for m in (f.get("middlewares") or "").split(",") if m.strip())):
            woken.update(HOST.findall(f.get("rule") or ""))
    missing = []
    for svc, body in sorted(services.items()):
        if svc == waker:
            continue
        for name, f in sorted(routers((body or {}).get("labels")).items()):
            if low(f) or name in proxied:
                continue
            for host in HOST.findall(f.get("rule") or ""):
                if host not in woken:
                    missing.append((svc, name, host))
    return missing


def static():
    sys.path.insert(0, str(REPO / "platform" / "manager"))
    os.chdir(REPO)
    import reconcile
    import yaml
    cat = reconcile.load_catalog()
    order = sorted(cat)
    waker = reconcile.on_demand_waker(cat, order)
    if not waker:
        print("G138 FAIL: no waker in the compiled set — app-management declares no route")
        return 1
    doc = yaml.safe_load(reconcile.render_routing(cat, order)) or {}
    services = doc.get("services") or {}
    # the console's passthrough routers, as render_routing makes them (its own loop, the compiler's own function)
    proxied = set()
    console_r = ((cat.get("console") or {}).get("routing") or [None])[0]
    for aid in order:
        compiled = 0
        for r in (cat[aid].get("routing") or []) if console_r else []:
            passthroughs = (r.get("module") or {}).get("passthrough") or []
            if not passthroughs:
                continue
            for label in reconcile.console_passthrough_labels(aid, r, console_r, cat.get("console"), compiled,
                                                              admins=reconcile.app_admins(cat[aid])):
                key = label.partition("=")[0]
                if key.startswith("traefik.http.routers."):
                    proxied.add(key.split(".")[3])
            compiled += len(passthroughs)
    named = sum(len(HOST.findall(f.get("rule") or "")) for s, b in services.items() if s != waker[0]
                for n, f in routers((b or {}).get("labels")).items() if not low(f) and n not in proxied)
    if not named or not proxied:
        print(f"G138 FAIL: the compiled routing names {named} host(s) and {len(proxied)} passthrough router(s) — "
              f"nothing was read")
        return 1
    missing = unwoken(services, waker[0], proxied)
    for svc, name, host in missing:
        print(f"G138 FAIL: {svc}: router {name} answers {host}, and nothing on the waker does — stopped, its "
              f"address answers a bare 404 and opening it starts nothing")
    print(f"G138 {'FAIL' if missing else 'PASS'}: {len(cat)} apps compiled, {named} router hosts read, "
          f"{len(proxied)} passthrough routers left to the console's proxy, {len(missing)} without a waker")
    return 1 if missing else 0


# ── live: what the office runs ───────────────────────────────────────────────────────────────────
def project():
    for line in (REPO / ".env").read_text(encoding="utf-8", errors="replace").splitlines() \
            if (REPO / ".env").exists() else []:
        if line.startswith("COMPOSE_PROJECT_NAME="):
            return line.split("=", 1)[1].strip().strip('"\'')
    return REPO.resolve().name.lower()


def since(stamp):
    """Seconds since a docker FinishedAt ("2026-12-15T21:41:30.123456789Z"), or None."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", stamp or "")
    if not m or m.group(1).startswith("0001"):
        return None
    t = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    return time.time() - t


def judge(apps, containers, holds, minutes, now=None):
    """The findings: [(app, container, exit code, seconds stopped)].

    apps: {app id: {"services": [...], "on_demand": bool}} for the apps switched on; containers: docker inspect
    rows ({Name, Config.Labels, State{Status, ExitCode, OOMKilled, FinishedAt}, HostConfig.RestartPolicy.Name});
    holds: {app id: {"until": epoch}}."""
    now = time.time() if now is None else now
    of = {s: a for a, d in apps.items() for s in d["services"]}
    by_app = {}
    for c in containers:
        labels = (c.get("Config") or {}).get("Labels") or {}
        svc = labels.get("com.docker.compose.service")
        if labels.get("com.docker.compose.oneoff") == "True":
            continue                                             # a `compose run` left behind, not the service
        if svc in of:
            by_app.setdefault(of[svc], []).append(c)
    found = []
    for aid, rows in sorted(by_app.items()):
        h = holds.get(aid) or {}
        if isinstance(h.get("until"), (int, float)) and h["until"] > now:
            continue
        down = [c for c in rows if (c.get("State") or {}).get("Status") != "running"]
        if not down:
            continue
        st = lambda c: c.get("State") or {}  # noqa: E731
        if apps[aid].get("on_demand") and len(down) == len(rows) and all(
                st(c).get("ExitCode") in STOPPED_CODES and not st(c).get("OOMKilled") for c in rows):
            continue                                             # asleep: autoheal's stop after its idle window
        for c in down:
            policy = ((c.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name") or "no"
            if st(c).get("ExitCode") == 0 and policy == "no" and st(c).get("Status") == "exited":
                continue                                         # a one-shot job that finished, as meant
            gone = since(st(c).get("FinishedAt"))
            if gone is None or gone >= minutes * 60:
                found.append((aid, str(c.get("Name") or "").lstrip("/"), st(c).get("ExitCode"), gone))
    return found


def live(minutes):
    sys.path.insert(0, str(REPO / "platform" / "manager"))
    os.chdir(REPO)
    import reconcile
    try:
        ids = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project()}"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"G138 NO VERDICT: the engine did not answer ({e})")
        return 2
    if ids.returncode != 0:
        print(f"G138 NO VERDICT: the engine did not answer ({ids.stderr.strip()[:200]})")
        return 2
    rows = []
    if ids.stdout.split():
        got = subprocess.run(["docker", "inspect", *ids.stdout.split()], capture_output=True, text=True, timeout=120)
        rows = json.loads(got.stdout or "[]") if got.returncode == 0 else []
    if not rows:
        print(f"G138 NO VERDICT: no container of project {project()} — this is not an office that runs")
        return 2
    cat, state = reconcile.load_catalog(), reconcile.load_state()
    # the services of a part this office does not run (DGO-2542) are in no compose project here: a container of
    # one is a leftover, not a stopped app (supabase-studio on the HP, measured 2026-12-17)
    try:
        off = set((REPO / ".generated" / "parts.off").read_text(encoding="utf-8").split())
    except OSError:
        off = set()
    parted = {s for a in cat.values() for p in (a.get("parts") or []) if isinstance(p, dict) and p.get("id") in off
              for s in (p.get("services") or []) if isinstance(s, str)}
    apps = {}
    for aid in reconcile.enabled_ids(state, cat):
        a = cat.get(aid) or {}
        try:
            svcs = reconcile.compose_services(a) if a.get("compose") else []
        except Exception:                                       # noqa: BLE001 — an unreadable compose is G1's
            svcs = []
        apps[aid] = {"services": [s for s in svcs if s not in parted],
                     "on_demand": any(isinstance(r, dict) and r.get("on_demand") for r in a.get("routing") or [])}
    try:
        holds = json.loads((REPO / "data" / "app-management" / "holds.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        holds = {}
    found = judge(apps, rows, holds if isinstance(holds, dict) else {}, minutes)
    for aid, name, code, gone in found:
        when = f"{int(gone // 3600)} h {int(gone % 3600 // 60)} min" if gone is not None else "never started"
        print(f"G138 FAIL: {aid} is switched on and {name} is stopped (exit {code}) for {when}, with nobody "
              f"named — open its tile to start it, or `dgo apps stop {aid} --why …` if it is meant")
    print(f"G138 {'FAIL' if found else 'PASS'}: {len(apps)} apps switched on, {len(rows)} containers read, "
          f"{len(found)} stopped with nobody named for more than {minutes} min")
    return 1 if found else 0


# ── self-test ────────────────────────────────────────────────────────────────────────────────────
def self_test():
    fails = []

    def check(cond, what):
        print(("ok   " if cond else "FAIL ") + what)
        if not cond:
            fails.append(what)

    r = lambda name, svc, rule, prio=None: ([f"traefik.http.routers.{name}.rule={rule}",  # noqa: E731
                                             f"traefik.http.routers.{name}.service={svc}"]
                                            + ([f"traefik.http.routers.{name}.priority={prio}"] if prio else []))
    services = {
        "app-management": {"labels": r("drive-wake-https", "dgo-wake", "Host(`drive.x`)", "1")
                           + r("app-management-https", "am", "Host(`apps.x`)")},
        "drive": {"labels": r("drive-https", "drive", "Host(`drive.x`)")},
        "notes": {"labels": r("notes-https", "notes", "Host(`notes.x`) && PathPrefix(`/`)")},
        "esign": {"labels": r("esign-ui", "esign", "Host(`esign.x`)", "1")},
    }
    miss = unwoken(services, "app-management")
    check(miss == [("notes", "notes-https", "notes.x")], "an app's host with no twin on the waker is named")
    check(all(s != "esign" for s, _, _ in miss), "a router at priority 1 of its own is not asked for a twin")
    check(all(s != "app-management" for s, _, _ in miss), "the waker's own routes are not asked")
    services["app-management"]["labels"] += r("notes-wake-https", "dgo-wake", "Host(`notes.x`)", "1")
    check(unwoken(services, "app-management") == [], "…and once it has one, nothing is named")
    services["app-management"]["labels"] += r("x-wake", "notes", "Host(`other.x`)", "1")
    services["other"] = {"labels": r("other-https", "other", "Host(`other.x`)")}
    check(("other", "other-https", "other.x") in unwoken(services, "app-management"),
          "a router on the waker that is not the waker's service is no twin")
    services["calc"] = {"labels": r("calc-console-http-0-https", "calc", "Host(`console.x`) && PathPrefix(`/a/calc/`)",
                                    "100")}
    check(("calc", "calc-console-http-0-https", "console.x") in unwoken(services, "app-management"),
          "a passthrough router not known as one is asked for a twin")
    check(all(s != "calc" for s, _, _ in unwoken(services, "app-management", {"calc-console-http-0-https"})),
          "…and the console's passthrough router is left to the console's proxy")
    # n8n's shape (DGO-3573's second reader): a twin naming a middleware only the app's own container declares is
    # dropped by traefik when the app is down — it is no twin
    services["n8n"] = {"labels": r("n8n-https", "n8n", "Host(`n8n.x`)")}
    services["app-management"]["labels"] += (r("n8n-wake-https", "dgo-wake", "Host(`n8n.x`)", "1")
                                             + ["traefik.http.routers.n8n-wake-https.middlewares="
                                                "authentik@file,n8n-embed@docker,n8n-wake",
                                                "traefik.http.middlewares.n8n-wake.headers.customrequestheaders.X=n8n"])
    check(("n8n", "n8n-https", "n8n.x") in unwoken(services, "app-management"),
          "a twin naming the app's own @docker middleware is no twin")
    services["app-management"]["labels"] = [l for l in services["app-management"]["labels"]
                                            if "n8n-wake-https.middlewares" not in l] + [
        "traefik.http.routers.n8n-wake-https.middlewares=authentik@file,n8n-wake"]
    check(all(s != "n8n" for s, _, _ in unwoken(services, "app-management")),
          "…and one naming only a provider's and its own is")

    now = time.time()
    ago = lambda s: datetime.fromtimestamp(now - s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0Z")  # noqa: E731

    def c(name, svc, status, code=None, secs=3600, policy="unless-stopped", oom=False):
        return {"Name": "/" + name, "Config": {"Labels": {"com.docker.compose.service": svc}},
                "State": {"Status": status, "ExitCode": code, "OOMKilled": oom, "FinishedAt": ago(secs)},
                "HostConfig": {"RestartPolicy": {"Name": policy}}}
    apps = {"claude": {"services": ["claude-desktop"]}, "drive": {"services": ["drive", "drive-migrate"]},
            "cad": {"services": ["cad"], "on_demand": True}}
    got = judge(apps, [c("claude-desktop-examplex", "claude-desktop", "exited", 137, 2 * 86400)], {}, 10, now)
    check([g[:3] for g in got] == [("claude", "claude-desktop-examplex", 137)],
          "Examplex's case: switched on, stopped by a bare docker stop two days ago — named")
    check(judge(apps, [c("claude-1", "claude-desktop", "exited", 137, 120)], {}, 10, now) == [],
          "stopped for 2 minutes is not yet named (10)")
    check(judge(apps, [c("claude-1", "claude-desktop", "exited", 137)], {"claude": {"until": now + 600}}, 10, now)
          == [], "stopped by hand while its hold lasts — not named")
    check(len(judge(apps, [c("claude-1", "claude-desktop", "exited", 137)], {"claude": {"until": now - 1}}, 10,
                    now)) == 1, "…and once the hold has ended, named")
    check(judge(apps, [c("drive-1", "drive", "running"), c("drive-migrate-1", "drive-migrate", "exited", 0,
                                                            policy="no")], {}, 10, now) == [],
          "a one-shot job that finished is not stopped")
    check(len(judge(apps, [c("drive-1", "drive", "exited", 1), c("drive-migrate-1", "drive-migrate", "exited", 0,
                                                                 policy="no")], {}, 10, now)) == 1,
          "…but the app's own service that crashed beside it is")
    check(judge(apps, [c("cad-1", "cad", "exited", 143)], {}, 10, now) == [], "an on-demand app asleep is not named")
    check(len(judge(apps, [c("cad-1", "cad", "exited", 137, oom=True)], {}, 10, now)) == 1,
          "…one the kernel killed is")
    check(judge(apps, [c("x-1", "something-off", "exited", 137)], {}, 10, now) == [],
          "a container of an app not switched on here is not this gate's")
    created = c("claude-1", "claude-desktop", "created")
    created["State"]["FinishedAt"] = "0001-01-01T00:00:00Z"
    check(len(judge(apps, [created], {}, 10, now)) == 1, "a container created and never started is named")
    run = c("mydgo-claude-run-dfec20a968c1", "claude-desktop", "created")
    run["Config"]["Labels"]["com.docker.compose.oneoff"] = "True"
    check(judge(apps, [run, c("claude-1", "claude-desktop", "running")], {}, 10, now) == [],
          "a `compose run` left behind is not the service (the HP's forward-auth run, 2026-12-17)")
    print(f"\n{'FAILED: ' + str(len(fails)) if fails else 'all passed'}")
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--minutes", type=int, default=10)
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    return live(a.minutes) if a.live else static()


if __name__ == "__main__":
    sys.exit(main())
