"""sites.scheduler — what the office does on its own, and what it refuses to do twice.

Four loops, each with one job:

  * **uptime** (every `SITES_UPTIME_SECONDS`, default 60) — probe every monitored site, record the
    sample, and SPEAK only on a state CHANGE. A site that has been down for six hours produces one
    notification and 360 samples, not 360 notifications: an alert that repeats is an alert the owner
    swipes away, and then the real one goes with it.
  * **visits** (every `SITES_COLLECT_SECONDS`, default 300) — read each site's access log from the
    last byte consumed and fold it into hourly counts.
  * **scans** (daily, `SITES_SCAN_HOUR` local, default 03:00) — security, SEO and beauty, each on
    its own cadence (beauty renders a browser; doing that hourly to learn nothing would be a
    container spinning for a number that moves weekly).
  * **housekeeping** (daily) — drop samples older than the retention window.

Every loop is wrapped so that ONE bad site cannot stop the rest: an exception is logged, recorded as
an event on that site, and the loop moves on. A monitor that dies because the thing it monitors is
broken is worse than no monitor, because it looks like everything is fine.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

import checks
from checks.lang import office, pick
import indexnow
import machines
import public
import runtime
import store
from checks import sessions, uptime, visits

log = logging.getLogger("sites.scheduler")

UPTIME_SECONDS = int(os.environ.get("SITES_UPTIME_SECONDS", "60"))
COLLECT_SECONDS = int(os.environ.get("SITES_COLLECT_SECONDS", "300"))
DISPATCH_SECONDS = int(os.environ.get("SITES_DISPATCH_SECONDS", "300"))
#: How often the office refreshes its copy of a site it serves and re-publishes the edge file.
#: Five minutes: the content changes when a deploy or an asset push changes it (both of which sync
#: immediately), and a tighter loop would only re-read the same bytes through SSH.
PUBLIC_SECONDS = int(os.environ.get("SITES_PUBLIC_SYNC_SECONDS", "300"))
SCAN_HOUR = int(os.environ.get("SITES_SCAN_HOUR", "3"))
SAMPLE_RETENTION_DAYS = int(os.environ.get("SITES_SAMPLE_RETENTION_DAYS", "30"))
NOTIFY_URL = os.environ.get("NOTIFICATIONS_URL", "http://notifications:8977").rstrip("/")
NOTIFY_ENABLED = os.environ.get("SITES_NOTIFY", "1") != "0"
DISABLED = os.environ.get("SITES_SCHEDULER", "1") == "0"

_state = {"started": False, "last_uptime": None, "last_collect": None, "last_scan": None,
          "last_public": None, "errors": []}
_lock = threading.Lock()


def status() -> dict:
    return dict(_state)


def _notify(title: tuple[str, str], body: tuple[str, str], level: str = "info", site_id: str | None = None,
            link: str = "") -> None:
    """One sentence to the owner's notification centre, and never a reason to fail a check. `title` and `body` are
    (Hebrew, English): its own words are the office's language's, as before, and the other is their twin, so the board
    shows the one in the office's language whenever it is read, and a switch of language later does not leave the old
    notices in the old one (DGO-3678)."""
    if not NOTIFY_ENABLED:
        return
    try:
        words = {"he": (title[0], body[0]), "en": (title[1], body[1])}
        own = office()
        payload = {"source": "sites", "title": words[own][0], "body": words[own][1], "lang": own, "level": level,
                   "source_id": site_id or "", "link": link, "meta": {"app": "sites"}}
        for code, (t, b) in words.items():
            if code != own:
                payload[f"title_{code}"], payload[f"body_{code}"] = t, b
        import requests
        requests.post(f"{NOTIFY_URL}/api/notifications", json=payload, timeout=10)
    except Exception as e:                                   # noqa: BLE001
        log.warning("notification not delivered: %s", type(e).__name__)


# ── uptime ───────────────────────────────────────────────────────────────────────────────────────
def _checked(site: dict) -> dict:
    """The site as the checks read it: they know only `hosts`, and a site the office serves may be
    published through its public path alone (`public.public_hosts`)."""
    hosts = public.public_hosts(site)
    return site if hosts == [h for h in (site.get("hosts") or []) if h] else {**site, "hosts": hosts}


def check_uptime(site: dict, notify: bool = True) -> dict:
    sample = uptime.probe(_checked(site))
    store.add_sample(site["id"], bool(sample.get("ok")), sample.get("status"), sample.get("ms"),
                     uptime.reason(sample) or None, sample.get("url"))
    state = "up" if sample.get("ok") else "down"
    previous = site.get("last_state")
    store.set_state(site["id"], state, None if sample.get("ok") else uptime.reason(sample))
    if notify and previous and previous != state:
        name = site.get("label") or site["id"]
        url = runtime.site_url(site)
        if state == "down":
            store.event(site["id"], "down", pick(f"האתר לא ענה: {uptime.reason(sample)}",
                                                  f"The site did not answer: {uptime.reason(sample)}"),
                        {"url": sample.get("url")})
            _notify((f"האתר „{name}” לא עונה", f"The site “{name}” does not answer"),
                    (f"{uptime.reason(sample, 'he')} · {sample.get('url')}",
                     f"{uptime.reason(sample, 'en')} · {sample.get('url')}"),
                    "error", site["id"], url)
        else:
            store.event(site["id"], "up", pick("האתר חזר לענות", "The site is back"),
                        {"ms": sample.get("ms")})
            _notify((f"האתר „{name}” חזר לענות", f"The site “{name}” is back"),
                    (f"{sample.get('status')} תוך {sample.get('ms')}ms",
                     f"{sample.get('status')} in {sample.get('ms')}ms"),
                    "info", site["id"], url)
    return sample


def uptime_pass() -> dict:
    out = {"checked": 0, "up": 0, "down": 0}
    for site in store.list_sites(enabled_only=True):
        if not site.get("monitor"):
            continue
        try:
            s = check_uptime(site)
            out["checked"] += 1
            out["up" if s.get("ok") else "down"] += 1
        except Exception as e:                               # noqa: BLE001
            log.warning("uptime failed for %s: %s", site.get("id"), type(e).__name__)
            out.setdefault("errors", []).append(f"{site.get('id')}: {type(e).__name__}")
    _state["last_uptime"] = store.now()
    return out


# ── visits ───────────────────────────────────────────────────────────────────────────────────────
#: The stays of every site the office serves, open in this process. One tracker, not one per site:
#: `sessions.Tracker` has a single memory bound and a single sweep, and a stay belongs to exactly
#: one site by its key (`key_for` takes the site id in), so there is nothing to tell apart.
TRACKER = sessions.Tracker()


SECURITY_URL = (os.environ.get("SECURITY_URL") or "http://security:8995").rstrip("/")

_CC_CACHE: dict[str, str] = {}


def country_of(address: str) -> str:
    """The ISO country of a visitor's address, from the security app's own location database — asked once for each
    NEW visitor of the day and never stored beside the address. "" when nothing could place it: a visitor whose
    address is a local one, or a security app that did not answer, is not claimed to be anywhere."""
    addr = (address or "").strip()
    if not addr or addr.startswith(("127.", "10.", "192.168.", "172.16.")) or ":" in addr:
        return ""
    hit = _CC_CACHE.get(addr)
    if hit is not None:
        return hit
    try:
        import urllib.error
        import urllib.parse
        import urllib.request
        url = "%s/api/place?ip=%s" % (SECURITY_URL, urllib.parse.quote(addr))
        with urllib.request.urlopen(url, timeout=3) as r:
            cc = str((json.loads(r.read() or b"{}") or {}).get("cc") or "")[:2].upper()
    except urllib.error.HTTPError as e:
        # the security app's refusal, in its own words (G66): still no country, but the reason is in the log
        try:
            said = e.read(200).decode("utf-8", "replace").strip()
        except Exception:                   # noqa: BLE001 — a body that stalls or breaks off: the status alone
            said = ""
        log.warning("country_of: the security app answered %s: %s", e.code, said)
        cc = ""
    except Exception:                       # noqa: BLE001 — a country is a label, never a reason to fail a page
        cc = ""
    if len(_CC_CACHE) > 5000:
        _CC_CACHE.clear()
    _CC_CACHE[addr] = cc
    return cc

def track_visit(sid: str, address: str, ts: int | None = None) -> None:
    """One request on a site's own public domain → the stay it extends, and the visitor-day.

    Called from `public._count_visit` for a site the OFFICE serves (there is no log to read), and
    from `collect_visits` for a site with its own stack (the log IS the record). Never raises: the
    page is already being served, and a stay is a report line, not a reason to fail it."""
    try:
        now_ = int(ts or store.now())
        key = sessions.key_for(sid, address)
        if not key:
            return
        store.add_session(TRACKER.touch(sid, key, now_))
        if store.mark_visitor(sid, now_, key):
            # a NEW visitor of the day: where it came from is asked ONCE, and only the country is kept (msg 3412)
            store.mark_country(sid, now_, country_of(address))
    except Exception as e:                                   # noqa: BLE001
        log.debug("session tracking failed for %s: %s", sid, type(e).__name__)


def sweep_sessions() -> dict:
    """Close every stay quiet for longer than the session gap, so its bounce is counted without
    waiting for the same visitor to come back. The scheduler does this on its own clock."""
    closed = TRACKER.sweep(store.now())
    for s in closed:
        store.add_session(s)
    return {"closed": len(closed), "open": len(TRACKER)}


def collect_visits(site: dict) -> dict:
    """Read what is new in the site's log and fold it into hourly counts.

    The cursor is advanced ONLY by what was actually ingested, so a collection that fails halfway
    re-reads the same window next time instead of losing it — double counting is corrected for free
    because an hour's bucket is upserted by (site, hour), and losing visits is not correctable at all.
    """
    src = runtime.log_source(site)
    offset = int(store.cursor_get(site["id"], "log_offset", "0") or 0)
    since = int(store.cursor_get(site["id"], "log_since", "0") or 0)
    if src["kind"] == "docker" and not since:
        since = store.now() - COLLECT_SECONDS * 2
    res = runtime.read_logs(site, offset=offset, since=since)
    agg_ = visits.aggregate(res.get("lines") or [], host=(site.get("hosts") or [""])[0])
    for hour, h in (agg_.get("hours") or {}).items():
        store.add_visit_hour(site["id"], int(hour), h["hits"], h["uniques"], h["bots"],
                             h["errors"], h["bytes"], h["paths"], h["refs"])
    # The stays, from the same lines: each address's first and last request in the batch, folded by
    # `sessions.Tracker` against what is already open for it (DGO-2753).
    for span in agg_.get("spans") or []:
        key = sessions.key_for(site["id"], span["ip"])
        if not key:
            continue
        store.add_session(TRACKER.span(site["id"], key, span["first"], span["last"], span["hits"]))
        store.mark_visitor(site["id"], span["last"], key)
    if src["kind"] == "file":
        store.cursor_set(site["id"], "log_offset", str(res.get("offset") or 0))
    else:
        store.cursor_set(site["id"], "log_since", str(store.now()))
    return {"site": site["id"], "lines": len(res.get("lines") or []), "hits": agg_.get("hits", 0),
            "bots": agg_.get("bots", 0), "source": res.get("source")}


def collect_pass() -> dict:
    out = {"sites": 0, "hits": 0}
    for site in store.list_sites(enabled_only=True):
        # A site the OFFICE serves writes no access log on the machine — its visits are counted at
        # the moment they are served (public.serve). Reading a log that no longer grows would keep
        # publishing stale numbers as if they were today's.
        if public.mode_of(site) == "office":
            continue
        try:
            r = collect_visits(site)
            out["sites"] += 1
            out["hits"] += r.get("hits") or 0
        except Exception as e:                               # noqa: BLE001
            log.warning("visit collection failed for %s: %s", site.get("id"), type(e).__name__)
            out.setdefault("errors", []).append(f"{site.get('id')}: {type(e).__name__}")
    _state["last_collect"] = store.now()
    return out


# ── scans ────────────────────────────────────────────────────────────────────────────────────────
def _check_kwargs(name: str, cfg: dict) -> dict:
    """The site's own knobs → the check's parameters, EXPLICITLY.

    `cfg` also holds cadence keys (`beauty_hours`, `seo_pages`…) that are not parameters of any
    check, so passing it through wholesale would raise `unexpected keyword argument` on the first
    site that configured a cadence — and the scan would fail for a reason that has nothing to do
    with the site. The mapping is written out for that reason and not for elegance.
    """
    if name == "security":
        return {"deep": bool(cfg.get("deep", True))}
    if name == "seo":
        return {"max_pages": int(cfg.get("seo_pages") or 20),
                "deep": bool(cfg.get("deep", True))}
    if name == "beauty":
        return {"min_score": cfg.get("beauty_min"), "viewports": cfg.get("viewports"),
                "mode": cfg.get("beauty_mode") or "ui"}
    return {}


def not_published(name: str) -> dict:
    """The answer of a scan for a site the office serves and has not published: there is no public
    address to scan yet, and that is a state the site is in, not an error. Every scan said «לא הוגדר
    דומיין לאתר» as an ERROR, so Exampleu's clone — a draft by design — carried «3 שגיאות פתוחות» on its
    card (DGO-1591). Recording this finding resolves those: they are no longer seen."""
    return {"check": name, "state": "info", "summary": {"reason": pick("האתר עוד לא פורסם", "The site is not published yet")},
            "findings": [{"code": "not_published", "severity": "info",
                          "title": pick("האתר עוד לא באוויר — הבדיקה תרוץ אחרי הפרסום",
                                       "The site is not live yet — the check runs after it is published"),
                          "detail": pick("הלשכה מגישה את האתר בתוך עצמה, ועוד אין לו כתובת ציבורית לבדוק.",
                                         "The office serves the site inside itself, and it has no public address to check yet."),
                          "fix": "", "url": ""}]}


def run_scan(site_id: str, names: list[str] | None = None, trigger: str = "manual") -> dict:
    """Run checks against one site and record everything: the run, its findings, its events.

    A check that RAISES still produces a run row with `state=error` and the exception's name. The
    alternative — no row — makes a crashed scan indistinguishable from a scan that was never asked
    for, and "the SEO report stopped updating three weeks ago" is exactly the failure this app exists
    to catch in other people's systems.
    """
    site = store.get_site(site_id)
    if not site:
        raise KeyError(site_id)
    names = names or list(checks.SCAN_CHECKS)
    out: dict = {"site": site_id, "trigger": trigger, "checks": {}}
    for name in names:
        if name not in checks.SCAN_CHECKS:
            continue
        run_id = store.start_run(site_id, name)
        try:
            result = (not_published(name) if public.mode_of(site) == "office" and not public.entries_of(site)
                      else checks.run(name, _checked(site), **_check_kwargs(name, site.get("checks") or {})))
            counts = store.record_findings(site_id, name, result.get("findings") or [])
            store.finish_run(run_id, result.get("state") or "ok",
                             {**(result.get("summary") or {}), "counts": counts})
            out["checks"][name] = {"state": result.get("state"), **counts}
        except Exception as e:                               # noqa: BLE001
            log.exception("check %s failed on %s", name, site_id)
            store.finish_run(run_id, "error", {}, f"{type(e).__name__}: {e}")
            out["checks"][name] = {"state": "error", "error": f"{type(e).__name__}: {e}"}
    store.event(site_id, "scan", "סריקה הורצה", {"checks": out["checks"], "trigger": trigger})
    _state["last_scan"] = store.now()
    return out


def due_scans(site: dict) -> list[str]:
    """Which checks are DUE for this site — decided from the last run of each, never from a timer
    that resets on restart (an office redeployed twice a day would otherwise never scan anything)."""
    cfg = site.get("checks") or {}
    due = []
    for name in checks.SCAN_CHECKS:
        entry = checks.CATALOG[name]
        hours = float(cfg.get(f"{name}_hours") or entry["default_hours"])
        last = store.last_run(site["id"], name)
        if not last or not last.get("finished_at"):
            due.append(name)
            continue
        if store.now() - last["finished_at"] >= hours * 3600:
            due.append(name)
    return due


def scan_pass(force: bool = False) -> dict:
    out: dict = {"sites": {}}
    for site in store.list_sites(enabled_only=True):
        due = list(checks.SCAN_CHECKS) if force else due_scans(site)
        if not due:
            continue
        try:
            out["sites"][site["id"]] = run_scan(site["id"], due, trigger="schedule")["checks"]
        except Exception as e:                               # noqa: BLE001
            log.warning("scan failed for %s: %s", site["id"], type(e).__name__)
    return out


# ── loops ────────────────────────────────────────────────────────────────────────────────────────
def _sleep_until_next_hour(hour: int) -> None:
    now = time.localtime()
    seconds = ((hour - now.tm_hour) % 24) * 3600 - now.tm_min * 60 - now.tm_sec
    time.sleep(max(60, seconds))


def _loop(name: str, interval: int, fn) -> None:
    log.info("scheduler loop %s every %ss", name, interval)
    while True:
        started = time.time()
        try:
            res = fn()
            if res:
                log.info("%s: %s", name, res)
        except Exception as e:                               # noqa: BLE001
            log.exception("%s pass failed: %s", name, e)
            with _lock:
                _state["errors"] = (_state["errors"] + [f"{name}: {type(e).__name__}: {e}"])[-10:]
        time.sleep(max(5, interval - (time.time() - started)))


def _scan_loop() -> None:
    while True:
        _sleep_until_next_hour(SCAN_HOUR)
        try:
            scan_pass()
        except Exception as e:                               # noqa: BLE001
            log.exception("daily scan failed: %s", e)
        try:
            store.prune_samples(SAMPLE_RETENTION_DAYS)
        except Exception as e:                               # noqa: BLE001
            log.warning("prune failed: %s", type(e).__name__)
        time.sleep(3600)


def public_pass() -> dict:
    """Keep the public path true: a fresh copy of every office-served site, and the edge published.

    Only sites whose record says `mode: office` are touched. A site the machine still serves is
    skipped entirely — this loop must never be the reason a container-served site is interrupted.
    """
    out: dict = {"sites": 0, "synced": [], "errors": []}
    try:
        rows = public.office_sites()
    except Exception as e:                                   # noqa: BLE001
        return {**out, "errors": [f"office_sites: {type(e).__name__}"]}
    for site in rows:
        out["sites"] += 1
        try:
            m = public.meta(site["id"])
            if public.SYNC_SECONDS and (time.time() - float(m.get("at") or 0)) < PUBLIC_SECONDS:
                continue
            if not public.cached_file_count(site["id"]):
                res = public.sync(site)
                if res.get("ok"):
                    out["synced"].append(site["id"])
                else:
                    out["errors"].append(f"{site['id']}: {res.get('reason')}")
        except Exception as e:                               # noqa: BLE001
            out["errors"].append(f"{site['id']}: {type(e).__name__}")
    # Called even with no office-served site: the pass is also what REMOVES a stale edge file
    # after a site moved back to its own container (or was deleted) while this process was down.
    # Cheap when there is nothing to publish — one `test -f` on the machine.
    try:
        out["edge"] = public.publish()
    except Exception as e:                                   # noqa: BLE001
        out["errors"].append(f"publish: {type(e).__name__}")
    # After the publish: it is what says whether this office answers https, and only then is a site announced.
    for site in rows:
        try:
            res = indexnow.pass_site(site)
            if res.get("sent"):
                out.setdefault("indexnow", {})[site["id"]] = res["sent"]
        except Exception as e:                               # noqa: BLE001
            out["errors"].append(f"{site['id']}: indexnow {type(e).__name__}")
    _state["last_public"] = store.now()
    if out["errors"]:
        log.warning("public pass: %s", "; ".join(out["errors"])[:400])
    return out


def start() -> None:
    """Idempotent: a reload (uvicorn --reload, a second worker) must not double the probing."""
    with _lock:
        if _state["started"] or DISABLED:
            return
        _state["started"] = True
    for name, interval, fn in (("uptime", UPTIME_SECONDS, uptime_pass),
                               ("visits", COLLECT_SECONDS, collect_pass),
                               ("sessions", COLLECT_SECONDS, sweep_sessions),
                               ("dispatch", DISPATCH_SECONDS, _dispatch_pass),
                               ("public", PUBLIC_SECONDS, public_pass)):
        threading.Thread(target=_loop, args=(name, interval, fn), daemon=True,
                         name=f"sites-{name}").start()
    threading.Thread(target=_scan_loop, daemon=True, name="sites-scans").start()
    log.info("scheduler started (uptime %ss, visits %ss, public %ss, scans daily at %02d:00)",
             UPTIME_SECONDS, COLLECT_SECONDS, PUBLIC_SECONDS, SCAN_HOUR)


def _dispatch_pass() -> dict:
    """Ask the `computers` service for a fresh fleet reading so a machine that went away is noticed
    even when nothing else is looking at it. Cheap on purpose (no SSH probe) — it warms the failure
    so the UI shows it instead of a stale green."""
    machines_list, err = machines.list_machines(probe=False)
    if err:
        return {"machines": err}
    return {"machines": len(machines_list)}
