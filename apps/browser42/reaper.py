#!/usr/bin/env python3
"""
browser42 tab reaper — keeps the one shared Chromium from piling up tabs.

WHY: the own-your-tab rule (window.name = b42:<session>) only governs CDP *scripts*.
Agents driving via the Playwright MCP open tabs that are NEVER tagged, and nothing runs
a trim on that path — so untagged duplicates accumulate (e.g. N identical /signin tabs).
This janitor enforces the cap no matter who opened the tab.

RULES (deliberately conservative — it must never disturb live work):
  1. Never touch page 0 (the human /view anchor) or any tab tagged `b42:*`/`b42g:*`
     (owned sessions / session groups).
  2. Dedupe untagged tabs by URL — keep the NEWEST, close older identical ones.
  3. Cap the browser at MAX_TABS — reap oldest untagged first (tagged sessions are spared).

Runs as a sidecar (loop) or one-shot:
  python3 reaper.py              # loop forever, sweep every INTERVAL seconds
  python3 reaper.py --once       # sweep once and exit (manual cleanup)

Env: CDP (default http://browser42-browser:9222), MAX_TABS (BROWSER42_MAX_TABS, default 6), INTERVAL (30).
Holds ONE long-lived connection and never calls browser.close()/context.close() — it only
closes the specific untagged tabs it decides to reap. If the browser restarts the connection
drops; the reaper waits for CDP and RECONNECTS (which re-wakes the headed Chrome), so the live
view self-heals after a `b42 dump`/`load`/recreate without a crash-restart loop.

SUPERVISED SINCE 2026-11-09 (measured: it is what failed). The playwright driver is a node process
in this container; it grew into the container's memory limit and was killed on 2026-11-06 13:03, and
the reaper — a blocking wait on that driver's pipe — never came back: no sweep, no tab reaped, no
sleep and no tab list for three days, while cloakserve kept counting a client and every other
playwright caller hung 30 s. So a sweep that passes SWEEP_TIMEOUT, and RECONNECT_GIVE_UP failed
connects while the browser is awake, now EXIT the process: Docker's restart policy (unless-stopped)
gives a fresh driver in seconds, and the first thing the new one does is reconnect and reopen the
tabs `save_tabs` wrote down. The tab list is written whenever the tab set CHANGES, not only when the
reaper itself decides to sleep, because it is the one thing a restart cannot rebuild.
"""
import json, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CDP      = os.environ.get("CDP", "http://browser42-browser:9222")
MAX_TABS = int(os.environ.get("MAX_TABS") or os.environ.get("BROWSER42_MAX_TABS") or "6")
INTERVAL = int(os.environ.get("INTERVAL", "30"))
ONCE     = "--once" in sys.argv
GRACE_SECONDS = int(os.environ.get("GRACE_SECONDS", "60"))
# SUPERVISION (measured 2026-11-06 → 11-09). The reaper's playwright driver — a node process in this
# container — grew into the container's own limit (256.3 MB of 256M, in the log) and was killed. The
# python half then hung on the next driver call and never came back: no sweep, no tab reaped, no sleep,
# no tab list saved, for three days, while cloakserve's client count sat at 1 and every other caller's
# playwright connect hung for 30 s. Neither half of that may be silent again:
#   * SWEEP_TIMEOUT — a sweep that does not finish is a dead driver too. A playwright call that is
#     blocked on a dead driver cannot be interrupted from the main thread (a signal is only handled
#     when the interpreter next runs bytecode, and this wait never returns), so a SECOND thread watches
#     the clock and ends the process when a sweep outstays it. Docker (restart: unless-stopped) gives
#     us a fresh driver within seconds.
#   * RECONNECT_GIVE_UP — connect attempts in a row before calling this driver gone. A browser that is
#     ASLEEP is excluded: there a connect is a launch, and waiting is the correct answer. Ten, not six:
#     every attempt is itself a launch, and a cold Chromium with a real profile has been measured at
#     52 s — six attempts span ~93 s, which is a slow browser, not a dead one. Ten span ~6.5 minutes.
SWEEP_TIMEOUT = int(os.environ.get("BROWSER42_REAPER_SWEEP_TIMEOUT", "120"))
RECONNECT_GIVE_UP = int(os.environ.get("BROWSER42_REAPER_RECONNECT_GIVE_UP", "10"))
TASKS_DIR = Path(os.environ.get("TASKS_DIR", "/data/tasks"))
TERMINAL_STATES = {"finished", "rejected", "stalled", "closed", "failed"}
# A task holds the browser awake only while it is being driven: the states group-manager.py calls
# ACTIVE_STATES and task-watchdog.py watches. «Not terminal» is not the same thing — `accepted` is
# neither, so one task verified and never finished (nf36-marketingweek, 2026-11-05) kept the browser
# from ever sleeping again (DGO-1921).
LIVE_STATES = {"allocated", "active", "verifying"}
# Lane reconciliation (R-lane): a tab lane on any-concurrency is closed by finish /
# watchdog, but a task that DIES before finish (crashed start, legacy run from before
# span_close_tab existed) leaves its lane span open forever — the UI shows a dead task
# as "live". The reaper is the one component that always runs and knows both the live
# tagged tabs and the task states, so it reconciles: terminal (or zombie-allocated)
# task + no live tagged tab => push the lane-closing span. Idempotent via upsert-by-id.
SPANS_URL = os.environ.get("ANY_CONCURRENCY_SPANS_URL", "http://any-concurrency:8080/ingest/span")
SPANS_ENABLED = os.environ.get("BROWSER42_SPANS_ENABLED", "1") not in {"0", "false", "no", ""}
ALLOC_LANE_TIMEOUT = int(os.environ.get("BROWSER42_LANE_ALLOC_TIMEOUT", "1800"))
LANE_CLOSED: set = set()  # once per process — upserts are idempotent, don't re-push
# ...and once per DATA VOLUME, not per process (msg 2975): every restart closed every finished task's lane again, one
# post at a time — on 2026-12-03 the first pass after 19:32Z posted 705 of them and took 65 minutes, and no sweep ran
# meanwhile (no duplicate tab reaped, no sleep). The set is kept here, and a pass stops after LANE_PASS_BUDGET_S: the
# rest waits for the next pass, the sweep never does.
LANES_CLOSED_FILE = Path(os.environ.get("BROWSER42_LANES_CLOSED_FILE", "/data/lanes-closed.json"))
LANE_PASS_BUDGET_S = float(os.environ.get("BROWSER42_LANE_PASS_BUDGET_S", "10"))
first_seen = {}

# Idle sleep (start-browser.sh §4k). The reaper is the idle DECIDER — it is the one process that sees
# every tab, every task journal and the activity markers — and the browser container executes:
# after IDLE_SLEEP_S with no tab change, no marker touched (agent verbs, a /view session) and no
# live task, it releases its persistent CDP connection (which is what keeps Chrome launched) and
# writes /data/.sleep-request; start-browser.sh's sleeper ends Chrome gracefully and writes
# /data/.sleeping; this loop then waits — reconnecting earlier would relaunch Chrome ourselves,
# because cloakserve launches on connect — until the browser container clears the marker on the
# next use. 0 = never sleep. /data/settings.json {"idle_sleep_s": N} (dgo b42 sleep after N) wins
# over the environment.
ACTIVITY_DIR = Path("/data/.activity")
SLEEPING = Path("/data/.sleeping")
SLEEP_REQUEST = Path("/data/.sleep-request")
#: Written when a reaper gives up connecting (and exits for a fresh driver); removed by the next connect that holds.
GAVE_UP = Path("/data/.reaper-gave-up")
GAVE_UP_WINDOW_S = int(os.environ.get("BROWSER42_REAPER_GAVE_UP_WINDOW_S", "3600"))


def gave_up_before() -> bool:
    """Did the reaper before this one give up connecting within the last hour? Then a fresh driver failing again means
    the fault is Chrome's, not the driver's."""
    try:
        return time.time() - int(GAVE_UP.read_text().strip() or 0) <= GAVE_UP_WINDOW_S
    except (OSError, ValueError):
        return False
SETTINGS = Path("/data/settings.json")
IDLE_SLEEP_DEFAULT = int(os.environ.get("BROWSER42_IDLE_SLEEP_S", "120"))


def idle_sleep_s() -> int:
    try:
        return int(json.loads(SETTINGS.read_text()).get("idle_sleep_s", IDLE_SLEEP_DEFAULT))
    except Exception:
        return IDLE_SLEEP_DEFAULT


def markers_epoch() -> float:
    t = 0.0
    try:
        for f in ACTIVITY_DIR.iterdir():
            t = max(t, f.stat().st_mtime)
    except OSError:
        pass
    return t


def newest_marker() -> tuple:
    """The activity marker touched last and when: what keeps the browser awake (viewer, agent, handoff, launch, boot)."""
    name, at = "", 0.0
    try:
        for f in ACTIVITY_DIR.iterdir():
            m = f.stat().st_mtime
            if m > at:
                name, at = f.name, m
    except OSError:
        pass
    return name, at


def pick(he: str, en: str) -> str:
    """A sentence in the office's language, as the compiled registry declares it (locale.json, mounted at /registry): Hebrew
    when it is not there (DGO-3868)."""
    try:
        with open(os.environ.get("OFFICE_LOCALE_FILE") or "/registry/locale.json", encoding="utf-8") as f:
            return en if json.load(f).get("active") == "en" else he
    except (OSError, ValueError, AttributeError):
        return he


#: Why the browser is awake, in «כל מקביל»'s words (C25 — «אני לא משתמש בדפדפן בכלל ועם זה מופעל», 2026-11-27): the
#: HP's browser was awake 15 h while a /view session held it, and the app listed only «browser42-browser (running)».
AWAKE_WHY = {
    "viewer": ("מישהו מחזיק את התצוגה החיה שלו (/view) פתוחה", "someone keeps its live view (/view) open"),
    "agent": ("סוכן הפעיל אותו", "an agent started it"),
    "handoff": ("כניסה הועברה לאדם", "a sign-in was handed to a person"),
    "launch": ("לקוח הפעיל אותו", "a client started it"),
    "boot": ("הוא עלה עכשיו", "it has just started"),
}


def awake_reason(idle: float, limit: int, task: bool, now: float | None = None) -> str:
    now = time.time() if now is None else now
    marker, at = newest_marker()
    if task:
        return pick("משימה מפעילה אותו", "a task is using it")
    if limit <= 0:
        return pick("השינה שלו כבויה (BROWSER42_IDLE_SLEEP_S=0)", "its sleep is off (BROWSER42_IDLE_SLEEP_S=0)")
    if marker and now - at < limit:
        return pick(*AWAKE_WHY.get(marker, (f"פעילות: {marker}", f"activity: {marker}")))
    return pick(f"השימוש האחרון לפני {int(idle)} שניות — נרדם אחרי {limit} שניות בלי שימוש",
                f"last used {int(idle)} seconds ago — it sleeps after {limit} seconds without use")


def span_awake(since: float, idle: float, limit: int, task: bool) -> None:
    """One span the whole time the browser is awake, updated each sweep (the ingest upserts by id): its reason."""
    now = time.time()
    why = awake_reason(idle, limit, task, now)
    span_push({
        "id": "b42:awake", "src": "browser42", "svc": "browser42-awake", "svcid": "browser42-awake",
        "label": pick(f"🌐 הדפדפן של הלשכה ער — {why}", f"🌐 The DGO's browser is awake — {why}"), "status": "running",
        "s": int(since * 1000), "d": int(max(0, now - since) * 1000),
        "meta": {"kind": "awake", "reason": why, "idle_s": int(idle), "sleep_after_s": limit, "task": task},
    })


def span_asleep(since: float) -> None:
    end = int(time.time() * 1000)
    span_push({
        "id": "b42:awake", "src": "browser42", "svc": "browser42-awake", "svcid": "browser42-awake",
        "label": pick("🌐 הדפדפן של הלשכה נרדם", "🌐 The DGO's browser went to sleep"), "status": "done",
        "s": int(since * 1000), "e": end, "d": max(0, end - int(since * 1000)), "meta": {"kind": "awake", "asleep": True},
    })


def live_task_exists() -> bool:
    """A task being driven owns the browser, however quiet its tab looks right now."""
    try:
        for d in TASKS_DIR.iterdir():
            rec = task_record(d.name)
            if rec and rec.get("state") in LIVE_STATES:
                return True
    except OSError:
        pass
    return False


def page_fingerprint(b) -> tuple:
    out = []
    for ctx in b.contexts:
        for pg in ctx.pages:
            try:
                out.append(pg.url)
            except Exception:
                out.append("?")
    return tuple(out)


# "Continue where it was" is done HERE, not left to Chromium. Measured 2026-09-30 (runs 6-8):
# --restore-last-session plus session.restore_on_startup=1 plus a graceful CDP Browser.close still
# brought back an empty new-tab page — this Chrome writes Tabs_* files but no Session_* window
# record for its CDP-driven session, so Chromium has nothing to restore from. The reaper is the one
# process that sees every tab at the moment of sleep, so it writes their URLs down and reopens them
# after the wake; agents' own tabs are re-created by group-manager by tag anyway, this covers the
# human's. Nothing is lost either way: the profile (cookies, logins) never leaves the volume.
LAST_TABS = Path("/data/last-tabs.json")
#: The list as it was before a restore that left some of it closed.
BEFORE_TABS = Path("/data/last-tabs.before.json")
_SKIP = ("about:blank", "chrome://new-tab-page/", "chrome://newtab/", "")
#: A sign-in's address — its state on the way out, its one-time code on the way back (DGO-1336) — is
#: not written to the data volume: such a tab is saved by its host and path alone, which is also all a
#: wake can usefully reopen (a spent code or a stale state is no page to go back to).
_SECRET_QUERY = re.compile(r"[?&#](?:code|state|hop_nonce|access_token|id_token)=", re.IGNORECASE)


def keepable(url: str) -> str:
    if not _SECRET_QUERY.search(url or ""):
        return url
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def _write_last_tabs(urls: list) -> None:
    """Write the list in one move, never in place: this process may be ended by the watchdog or by
    Docker mid-write, and a half-written list is a restart that reopens nothing (or nonsense)."""
    tmp = LAST_TABS.with_suffix(".tmp")
    tmp.write_text(json.dumps({"saved_at": int(time.time()), "urls": urls}))
    os.replace(tmp, LAST_TABS)


def note_tabs() -> None:
    """While no connect holds, no sweep writes the list, so what is open and not in it is added over HTTP: a Chrome that
    its watchdog ends for choking comes up without its tabs (start-browser.sh tabs_aside), and they return from here."""
    try:
        urls = json.loads(LAST_TABS.read_text()).get("urls") or []
    except (OSError, ValueError, AttributeError):
        urls = []
    with urlopen(CDP.rstrip("/") + "/json/list", timeout=20) as response:
        pages = [keepable(t.get("url", "")) for t in json.loads(response.read().decode("utf-8")) if t.get("type") == "page"]
    new = [u for u in dict.fromkeys(reversed(pages)) if u not in _SKIP and u not in urls]    # Chrome lists the newest first
    if new:
        _write_last_tabs(urls + new)


def forget_tab(url: str) -> None:
    """Take one address off the list a restart reopens: a page closed because it hung would hang the next Chrome too."""
    try:
        urls = json.loads(LAST_TABS.read_text()).get("urls") or []
        if url in urls:
            _write_last_tabs([u for u in urls if u != url])
    except (OSError, ValueError, AttributeError):
        pass


def save_tabs(b) -> int:
    urls = []
    for ctx in b.contexts:
        for pg in ctx.pages:
            try:
                u = keepable(pg.url)
            except Exception:
                continue
            if u not in _SKIP and u not in urls:
                urls.append(u)
    # An EMPTY set is not a set worth keeping: a browser that has just started holds nothing but its
    # own new tab, and writing that over the list would destroy the very thing a restore is made of
    # (measured 2026-11-09: after a browser restart the reaper wrote `urls: []` at 06:01:48 and the
    # six tabs it had been holding were gone from the file before anyone could reopen them).
    if not urls:
        return 0
    try:
        _write_last_tabs(urls)
    except OSError:
        pass
    return len(urls)


def restore_tabs(b) -> int:
    """Reopen what the last sweep wrote down. What it could NOT open stays in the file — a restore
    that fails on one address must not lose it (the second reader, and the live log: two ynet tabs
    timed out on `goto` and the whole list was deleted anyway).

    Never more than the cap leaves room for, the newest kept: `reap` would close the others a minute later, and 19 pages
    loading at once are what choked the Chrome that had them (DGO-4212). The whole list stays beside, one generation."""
    try:
        urls = json.loads(LAST_TABS.read_text()).get("urls") or []
    except Exception:
        return 0
    have = set(page_fingerprint(b))
    ctx = b.contexts[0] if b.contexts else b.new_context()
    n = 0
    unopened = []
    missing = [u for u in urls if u not in have]
    room = max(0, MAX_TABS - sum(len(c.pages) for c in b.contexts))
    if len(missing) > room:
        print(f"restore: {len(missing) - room} tab(s) over the cap of {MAX_TABS} stay closed; {BEFORE_TABS} has them", flush=True)
        try:
            os.replace(LAST_TABS, BEFORE_TABS)
        except OSError:
            pass
    chosen = missing[len(missing) - min(room, len(missing)):]
    for u in chosen:
        page = None
        try:
            page = ctx.new_page()
            page.goto(u, wait_until="domcontentloaded", timeout=20000)
            n += 1
        except Exception as e:
            if page is not None:
                n += 1      # the tab IS open; the address was merely slow to finish loading
            else:
                unopened.append(u)   # no tab at all — keep it for the next sweep or the next restart
            print(f"restore: {u[:60]}: {repr(e)[:80]}", flush=True)
    try:
        _write_last_tabs(unopened or [u for u in urls if u in have] + chosen)    # until the next sweep writes it: never no list
    except OSError:
        pass
    return n


def is_terminal_slug(slug: str) -> bool:
    """True when the task journal says the slug is done — its tabs are garbage.
    Re-read right before closing so a same-slug restart can't lose a fresh tab."""
    if not slug:
        return False
    try:
        return json.loads((TASKS_DIR / slug / "task.json").read_text()).get("state") in TERMINAL_STATES
    except Exception:
        return False


def task_record(slug: str) -> dict | None:
    try:
        return json.loads((TASKS_DIR / slug / "task.json").read_text())
    except Exception:
        return None


def span_push(payload: dict) -> bool:
    """→ whether the span service took it (a lane is closed only once it did: reconcile_lanes)."""
    if not SPANS_ENABLED:
        return False
    try:
        request = Request(SPANS_URL, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=1.5) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def span_close_tab(slug: str, opened_at: int, status: str = "reaped") -> bool:
    end_ms = int(time.time() * 1000)
    started_ms = opened_at * 1000
    return span_push({
        "id": f"b42tab:{slug}", "src": "browser42", "svc": f"tab:{slug}", "svcid": f"tab:{slug}",
        "label": f"🖥️ {slug}", "status": status, "s": started_ms, "e": end_ms, "d": max(0, end_ms - started_ms),
        "meta": {"kind": "tab", "slug": slug, "closed_by": "reaper"},
    })


def reconcile_lanes(live_tagged_slugs: set, now: int | None = None, clock=time.monotonic) -> None:
    """Close stale tab lanes: task terminal (or allocated past the queue timeout) and no
    live tagged tab for it. Best-effort — monitoring must never break the sweep."""
    if not SPANS_ENABLED:
        return
    try:
        dirs = [d for d in TASKS_DIR.iterdir() if d.is_dir()]
    except Exception:
        return
    now = int(time.time()) if now is None else now
    deadline = clock() + max(1.0, LANE_PASS_BUDGET_S)
    for directory in dirs:
        if clock() > deadline:
            return
        slug = directory.name
        if slug in LANE_CLOSED or slug in live_tagged_slugs:
            continue
        task = task_record(slug)
        if not task:
            continue  # unknown slug — conservative, leave the lane alone
        state = task.get("state")
        created = int(task.get("created_at", 0))
        age = now - created
        doomed = state in TERMINAL_STATES or (state == "allocated" and age > ALLOC_LANE_TIMEOUT)
        if not doomed:
            continue
        try:
            if span_close_tab(slug, created, "reaped") is False:
                continue          # the span service did not take it: not closed, and the next pass asks again
            LANE_CLOSED.add(slug)
            print(f"reaper closed stale lane: {slug} (task state={state})", flush=True)
        except Exception:
            pass


def load_lanes_closed() -> int:
    """The lanes closed before this process (LANES_CLOSED_FILE) → how many were read."""
    try:
        got = json.loads(LANES_CLOSED_FILE.read_text()).get("slugs") or []
        got = [str(s) for s in got if isinstance(s, str)]
    except Exception:                      # unreadable, half-written or not a list: every lane is asked again
        return 0
    LANE_CLOSED.update(got)
    return len(got)


def save_lanes_closed() -> None:
    """Write LANE_CLOSED down in one move, keeping only slugs that still have a task: retention (DGO-1921) removes
    old task directories, and the file must not grow past them."""
    try:
        have = {d.name for d in TASKS_DIR.iterdir() if d.is_dir()}
        tmp = LANES_CLOSED_FILE.with_suffix(f".tmp.{os.getpid()}")   # a manual --once beside the live reaper
        tmp.write_text(json.dumps({"saved_at": int(time.time()), "slugs": sorted(LANE_CLOSED & have)}))
        os.replace(tmp, LANES_CLOSED_FILE)
    except OSError:
        pass


def _name(pg):
    # Bounded read — see group-manager._name: an unbounded evaluate here lets one
    # saturated ad-heavy tab wedge the reaper's scan (and every reap cycle) for the
    # full default timeout. 2s cap; unreadable tags are re-checked next cycle.
    # NOTE: Page.evaluate() has NO `timeout` kwarg — the old call raised TypeError on
    # EVERY tab (silently -> ''), so the reaper saw ZERO tagged tabs and never reaped
    # terminal-task tabs: that is why groups piled up ("nobody cleaned"), 2026-08-05.
    # Read window.name via a CDP session like group-manager._name (ms-fast).
    try:
        session = pg.context.new_cdp_session(pg)
        try:
            result = session.send("Runtime.evaluate", {"expression": "window.name", "returnByValue": True})
        finally:
            try: session.detach()
            except Exception: pass
        value = (result or {}).get("result", {}).get("value")
        return value if isinstance(value, str) else ""
    except Exception:
        return ""


def reap(b):
    live_slugs = set()
    for ctx in b.contexts:
        pages = ctx.pages
        if not pages:
            continue
        anchor = pages[0]                         # rule 1: page 0 is the /view anchor — never close
        rest = pages[1:]
        # ONE name read per page per sweep. `_name` opens a CDP session, evaluates and detaches, and
        # this loop used to call it up to FOUR times for a tagged page (the tag test, twice for the
        # slug, once for live_slugs) — ~36 sessions every 30 s on a browser of nine tabs. The
        # reaper's playwright driver grew into its container's ceiling and was OOM-killed on
        # 2026-11-06 13:03 (measured: 256.3 MB of a 256M limit), and then reaped nothing for three
        # days while the office's tabs piled up to 17. The names are read once here and reused.
        names = {id(p): _name(p) for p in rest}
        tagged   = [p for p in rest if names[id(p)].startswith(("b42:", "b42g:"))]  # owned sessions/groups
        untagged = [p for p in rest if p not in tagged]
        # rule 1b: a tagged tab whose task is TERMINAL is a leak (finish's close can
        # fail against a busy browser) — it holds ad-heavy renderers forever and is
        # exactly what saturates Chrome. Sweep it; live sessions stay spared.
        doomed_tagged = []
        for pg in tagged:
            nm = names[id(pg)]
            slug = nm.split(":", 1)[1] if ":" in nm else ""
            if is_terminal_slug(slug):
                doomed_tagged.append((pg, slug))
        tagged = [p for p in tagged if p not in [d for d, _ in doomed_tagged]]
        for pg in tagged:
            nm = names[id(pg)]
            if ":" in nm:
                live_slugs.add(nm.split(":", 1)[1])
        for pg, slug in doomed_tagged:
            try:
                u = pg.url
                pg.close()
                print(f"reaped terminal-task tab: {slug} {u[:60]}", flush=True)
            except Exception:
                pass
        now = time.monotonic()
        live_ids = {id(page) for page in pages}
        for page in pages:
            first_seen.setdefault(id(page), now)
        for page_id in list(first_seen):
            if page_id not in live_ids:
                first_seen.pop(page_id, None)
        untagged = [p for p in untagged if now - first_seen[id(p)] >= GRACE_SECONDS]

        doomed = []
        # rule 2: dedupe untagged by URL, keeping the newest (last) occurrence
        seen = set()
        for pg in reversed(untagged):
            try: url = pg.url
            except Exception: url = ""
            if url in seen:
                doomed.append(pg)
            else:
                seen.add(url)
        survivors = [p for p in untagged if p not in doomed]

        # rule 3: cap total — reap oldest surviving untagged first (anchor + tagged are kept)
        keep_untagged = max(0, MAX_TABS - 1 - len(tagged))
        if len(survivors) > keep_untagged:
            doomed += survivors[:len(survivors) - keep_untagged]

        for pg in doomed:
            try:
                u = pg.url
                pg.close()
                print(f"reaped untagged tab: {u[:80]}", flush=True)
            except Exception:
                pass
    # The lane reconciliation is NOT driver work (it posts spans over HTTP), so it is returned to the
    # caller instead of run here: the sweep deadline covers only the part that can hang on a dead
    # driver. A browser with many tabs and a task directory of hundreds must never look like one.
    return live_slugs


#: How long every page together gets to answer one word after a connect that failed. A live page answered in 2-8 s at load 50.
PAGE_ANSWER_S = int(os.environ.get("BROWSER42_PAGE_ANSWER_S", "25"))
#: Failed connects in a row after which a page that answered none of them is closed.
SILENT_ROUNDS = 2
#: Only a connect that WAITED this long says a page held it: a 502, or a dead driver, fails at once and says nothing of pages.
SLOW_CONNECT_S = 60
HANDOFFS_DIR = Path("/data/handoffs")
HANDOFF_OPEN_S = float(os.environ.get("BROWSER42_HANDOFF_NEEDED_SECONDS", "1800"))   # handoff.py's NEEDED_TTL_S
_silent: dict = {}


def handoff_open(now: float | None = None) -> bool:
    """Is a person expected at a page right now (a sign-in handed to them, handoff.py)? Then no page is judged."""
    now = time.time() if now is None else now
    try:
        for f in HANDOFFS_DIR.glob("*.json"):
            try:
                if now - f.stat().st_mtime <= HANDOFF_OPEN_S and json.loads(f.read_text()).get("state") == "needed":
                    return True
            except (OSError, ValueError, AttributeError):
                continue
    except OSError:
        pass
    return False


def somebody_is_there() -> bool:
    """A driven task, a sign-in handed to a person, or a live /view (it touches its marker every 10 s): then a page that
    is silent may be the one they are at — a challenge being passed, a dialog waiting for its button."""
    try:
        viewed = time.time() - (ACTIVITY_DIR / "viewer").stat().st_mtime <= 120
    except OSError:
        viewed = False
    return viewed or live_task_exists() or handoff_open()


def _pages_that_answer(ws, seconds: float) -> tuple[dict, set]:
    """Ask every page for one word on ONE websocket → ({target id: address}, the ids that answered)."""
    def send(n, method, params=None, session=None):
        ws.send(json.dumps({"id": n, "method": method, "params": params or {}, **({"sessionId": session} if session else {})}))

    pages, order, answered = {}, [], set()
    end = time.monotonic() + seconds
    send(1, "Target.getTargets")
    while (left := end - time.monotonic()) > 0:
        try:
            said = json.loads(ws.recv(timeout=left))
        except TimeoutError:
            break
        n, result = said.get("id"), said.get("result") or {}
        if n == 1:
            pages = {t["targetId"]: t.get("url", "") for t in result.get("targetInfos", []) if t.get("type") == "page"}
            order = list(pages)
            for i, target in enumerate(order):
                send(1000 + i, "Target.attachToTarget", {"targetId": target, "flatten": True})
        elif n and 1000 <= n < 5000 and result.get("sessionId"):
            send(n + 4000, "Runtime.evaluate", {"expression": "1"}, result["sessionId"])
        elif n and n >= 5000:
            answered.add(order[n - 5000])
        if n and len(answered) == len(order):
            break
    return pages, answered


def drop_silent_pages() -> int:
    """After a connect that failed: close the page that answers nobody, because it is what every connect is waiting for.

    Playwright attaches to ALL open pages before it hands over the first one, so one page whose renderer never answers
    keeps every client out — this reaper, the office's MCP, every app that drives the browser. Measured on the HP,
    2026-12-24: four pages stood on a Cloudflare challenge for an hour, every connect ended at its 120 s, and a domain's
    record could not be changed. Asking for Chrome's restart does not help: Chrome brings the same pages back (DGO-4212).
    Never while somebody is there, never when fewer than half the pages answer (then it is Chrome, or the machine, or a
    start that still loads), and only a page that was silent after SILENT_ROUNDS such connects in a row.
    """
    if somebody_is_there():
        _silent.clear()
        return 0
    from websockets.sync.client import connect   # lazy, as playwright: the module stays importable for unit tests
    with urlopen(CDP.rstrip("/") + "/json/version", timeout=10) as response:
        address = json.loads(response.read().decode("utf-8"))["webSocketDebuggerUrl"]
    closed = 0
    with connect(address, open_timeout=20, close_timeout=5, max_size=None) as ws:
        pages, answered = _pages_that_answer(ws, PAGE_ANSWER_S)
        rounds = {t: _silent.get(t, 0) + 1 for t in pages if t not in answered}
        if 2 * len(answered) < len(pages) or somebody_is_there():      # asked again: the pages took their time
            rounds = {}
        _silent.clear()
        _silent.update(rounds)
        for target in [t for t, n in rounds.items() if n >= SILENT_ROUNDS]:
            ws.send(json.dumps({"id": 9000 + closed, "method": "Target.closeTarget", "params": {"targetId": target}}))
            _silent.pop(target)
            closed += 1
            print(f"reaper: closed a page that answered nobody, {SILENT_ROUNDS} connects in a row: "
                  f"{keepable(pages[target])[:120]}", flush=True)
            forget_tab(keepable(pages[target]))
        end = time.monotonic() + 10
        while closed and (left := end - time.monotonic()) > 0:       # the last close is on its way before we hang up
            try:
                if json.loads(ws.recv(timeout=left)).get("id") == 9000 + closed - 1:
                    break
            except TimeoutError:
                break
    return closed


def _connect(p):
    # Hold ONE persistent connection. cloakserve answers 502 until Chrome's CDP endpoint is up
    # (it launches Chrome ON this connect), so retry until ready — the browser may be (re)starting.
    # This connect is also what RE-WAKES the headed Chrome after a browser-container restart, so
    # keeping the reaper resilient (vs. crash-and-let-Docker-restart) is what makes the live view
    # come back on its own after `b42 dump`/`load`/recreate — no per-caller CDP ping needed.
    # BACKOFF, because every connect is a LAUNCH: cloakserve starts Chrome on connect and answers 502
    # when Chrome has not bound CDP within its launch wait — on a loaded box a cold Chromium with a
    # real profile needs longer than that — after which it quarantines the profile and the next
    # connect launches again. Measured 2026-09-30 17:50 at load 50: this loop at a fixed 3 s was
    # the relaunch engine (a 502 every few seconds, a `.corrupt-*` directory each). 3 s → 6 → 12 →
    # … → 60 s gives a launch in progress the time it needs and turns a storm into one attempt a
    # minute; the first connect after a wake is still immediate.
    # timeout=120 s: cloakserve launches Chrome INSIDE this connect, and a cold Chromium with a real
    # profile took 52 s on 2026-09-30 18:51 at load 20. Playwright's default 30 s gave up mid-launch,
    # the websocket closed, cloakserve counted zero clients, and the sleeper put the freshly ready
    # Chrome to sleep ten seconds later — the reaper never got to hold it.
    delay = 3
    attempts = 0
    while True:
        # Never the one to wake it: this connect is a launch, and a reaper that started, or retried, beside a browser just
        # put to sleep brought all its tabs back within a minute (the HP, 2026-12-24: put to sleep 20:03, up 20:04).
        while (SLEEPING.exists() or SLEEP_REQUEST.exists()) and not ONCE:
            time.sleep(5)
        began = time.monotonic()
        try:
            b = p.chromium.connect_over_cdp(CDP, timeout=120000)
            print(f"reaper connected: cap={MAX_TABS} interval={INTERVAL}s once={ONCE}", flush=True)
            GAVE_UP.unlink(missing_ok=True)              # a connect that holds: whatever gave up before is over
            _silent.clear()
            return b
        except Exception as e:
            attempts += 1
            print(f"reaper waiting for browser CDP (retry in {delay}s):", repr(e)[:100], flush=True)
            # A browser that is ASLEEP is not failing: a connect is a launch, and the wake comes from
            # whoever uses it next — waiting is right there, however long it takes. Anything else that
            # keeps refusing is THIS process's own playwright driver being gone (it cannot be
            # respawned in-process: measured 2026-11-06 → 11-09, the reaper sat for three days with
            # no driver, no sweep, no tab saved and no sleep). Exit, so the container's restart policy
            # gives the reaper a fresh driver — a few seconds, instead of a silent fortnight.
            # …unless a FRESH driver gives up too: then it is Chrome. Measured 2026-11-28 on the HP: Chrome had run 15 h
            # with its CDP websocket wedged — /json/version answered in 0.2 s, every connect_over_cdp timed out at 120 s,
            # reaper after reaper exited, no tab was trimmed (11 against a cap of 6) and Chrome held 52-167 % of a CPU.
            # The browser's own graceful restart (the idle sleep: Chrome exits, profile, logins and tabs kept, the next
            # client relaunches it) cleared it at once. So the second give-up in a row asks for it.
            if attempts >= RECONNECT_GIVE_UP and not (SLEEPING.exists() or SLEEP_REQUEST.exists()):
                if gave_up_before():
                    SLEEP_REQUEST.write_text(str(int(time.time())))
                    print("reaper: a fresh driver could not connect either — Chrome itself is wedged; asked its "
                          "graceful restart (the idle sleep's request)", flush=True)
                GAVE_UP.write_text(str(int(time.time())))
                print(f"reaper: {attempts} connects in a row failed and the browser is not asleep — "
                      "this driver is gone; exiting so the container restarts with a fresh one", flush=True)
                os._exit(1)
            # asking a page is a launch too, so never of a browser that sleeps
            if time.monotonic() - began >= SLOW_CONNECT_S and not (SLEEPING.exists() or SLEEP_REQUEST.exists()):
                for ask in (note_tabs, drop_silent_pages):
                    try:
                        ask()
                    except Exception as e2:                          # no answer at all: the next attempt says so itself
                        print(f"reaper: {ask.__name__}:", repr(e2)[:100], flush=True)
            time.sleep(delay)
            delay = min(60, delay * 2)


def rejoin(p, b):
    """A Chrome that restarted behind our websocket (chrome_identity) is another browser: connect to it, then let the old
    connection go. Playwright learns of pages from the browser it attached to, so on the old connection every sweep read
    the dead Chrome's pages: on the HP, 2026-12-24, seven restarts in five hours, not one tab reopened or closed, and 19
    tabs against a cap of six (DGO-4212). The new one first: with no client at all the browser is put to sleep."""
    fresh = _connect(p)
    try:
        _under_deadline(b.close)      # disconnects only: connect_over_cdp never closes the browser
    except Exception:
        pass
    return fresh


#: When the sweep in flight started; 0 while none is. Read by the watchdog thread only.
_SWEEPING = {"since": 0.0}


def _watchdog():
    """End this process when a sweep stops making progress.

    A playwright call blocked on a driver that died holding the connection never returns, and a
    signal handler cannot run inside it: three days of silence on 2026-11-06 is what that costs. A
    second thread does not have to interrupt anything — it only has to notice the clock, and then
    exit, which is the one thing Docker's restart policy listens to.
    """
    while True:
        time.sleep(5)
        started = _SWEEPING["since"]
        if started and time.time() - started > SWEEP_TIMEOUT:
            print(f"reaper: the sweep has been in flight for over {SWEEP_TIMEOUT}s — the driver is not "
                  "answering; exiting so the container restarts with a fresh one", flush=True)
            sys.stdout.flush()
            os._exit(1)


def chrome_identity() -> str:
    """The browser's OWN id (…/devtools/browser/<uuid>) from its CDP endpoint, or '' if it is not up.

    A reconnect is not the only way a browser restarts under us: cloakserve re-attaches Chrome behind
    a client's existing websocket, so a container restart can happen with no dropped connection and no
    reconnect path to run `restore_tabs` from (measured 2026-11-09 06:01 — the reaper swept on,
    happily, a fresh Chrome holding one new tab). The id changes with the Chrome, and asking for it
    costs one HTTP GET.
    """
    try:
        with urlopen(CDP.rstrip("/") + "/json/version", timeout=5) as response:
            return (json.loads(response.read().decode("utf-8")).get("webSocketDebuggerUrl") or "").rsplit("/", 1)[-1]
    except HTTPError as e:   # what Chrome's endpoint said goes to the log; the answer is still «no id»
        try:
            said = e.read(200)
        except Exception:    # a body that breaks off while read is no body
            said = b""
        print(f"[reaper] /json/version answered HTTP {e.code}: {said!r}", file=sys.stderr, flush=True)
        return ""
    except Exception:
        return ""


def _under_deadline(fn, *args):
    """Run driver work under the sweep clock. EVERY driver call goes through here — a restore's
    `new_page()`/`goto()` is driver work too, and the second reader caught it running outside the
    clock (a dead driver would have hung exactly where this item's three days were spent)."""
    _SWEEPING["since"] = time.time()
    try:
        return fn(*args)
    finally:
        _SWEEPING["since"] = 0.0


def remove_dead_artifacts() -> int:
    """Remove the Playwright directories an earlier reaper process left in /tmp. Playwright makes one per
    connection and removes it when the connection is closed; a process that died (the sweep watchdog's
    exit, a crash) never did. This container runs nothing else that uses Playwright, and the new
    process has not connected yet, so every one of them is dead (DGO-1921)."""
    removed = 0
    for leftover in Path(tempfile.gettempdir()).glob("playwright-artifacts-*"):
        shutil.rmtree(leftover, ignore_errors=True)
        removed += 1
    return removed


def main():
    from playwright.sync_api import sync_playwright  # lazy: keeps the module importable for unit tests
    if not ONCE:                                     # a manual --once may run beside the live reaper
        print(f"reaper: removed {remove_dead_artifacts()} playwright-artifacts dir(s) a dead reaper left", flush=True)
    print(f"reaper: {load_lanes_closed()} lane(s) closed before this start", flush=True)
    p = sync_playwright().start()
    # The watchdog starts FIRST: everything below it — the first connect and the restore that follows
    # it — is driver work that can hang.
    threading.Thread(target=_watchdog, name="sweep-watchdog", daemon=True).start()
    b = _connect(p)
    # The FIRST connect reopens what the last one wrote down, exactly like a wake does: this
    # container restarting is one of the ways the reaper's own recovery lands here (the watchdog
    # exits on a dead driver), and if Chrome came up fresh in the meantime the tabs must come back.
    # restore_tabs skips what is already open and keeps what it could not open.
    restored = _under_deadline(restore_tabs, b)
    if restored:
        print(f"reaper: reopened {restored} tab(s) from before", flush=True)
    last_activity = awake_since = time.time()
    last_fp = None
    last_chrome = chrome_identity()
    pending_chrome = ""      # a changed id seen once: acted on only when the next sweep agrees
    while True:
        try:
            # A dropped connection is no exception by itself: playwright empties its pages, and a sweep of nothing succeeds.
            if not b.is_connected():
                raise ConnectionError("the browser's connection dropped")
            # BEFORE the sweep: is this still the Chrome we wrote the tabs down from? A restart that
            # cloakserve hid behind our own websocket leaves no exception to catch. A browser that is
            # being launched answers from two ends for a moment, so a difference is acted on only when
            # the NEXT sweep sees the same new id (measured 2026-11-09: the check fired twice in 101 s
            # with one launch, and each firing ran a restore that consumed the list).
            chrome = chrome_identity()
            if chrome:
                if last_chrome and chrome != last_chrome and chrome == pending_chrome:
                    print(f"reaper: a different Chrome ({last_chrome[:8]} → {chrome[:8]}) — it restarted; "
                          "connecting to it, and reopening the tabs it had", flush=True)
                    b = rejoin(p, b)
                    reopened = _under_deadline(restore_tabs, b)
                    if reopened:
                        print(f"reaper: reopened {reopened} tab(s) from before the restart", flush=True)
                    last_chrome, pending_chrome = chrome, ""       # not asked again: a newer one must be seen as newer
                    last_fp = None                                 # …and its tabs written down anew
                elif last_chrome and chrome != last_chrome:
                    pending_chrome = chrome
                else:
                    last_chrome, pending_chrome = chrome, ""
            live_slugs = _under_deadline(reap, b)
            fp = _under_deadline(page_fingerprint, b)
            closed_before = len(LANE_CLOSED)
            reconcile_lanes(live_slugs)
            if len(LANE_CLOSED) != closed_before:
                save_lanes_closed()
            # Idle accounting: a changed tab set/URL, a touched marker or a live task is "use".
            if fp != last_fp:
                last_fp = fp
                last_activity = time.time()
                # WRITE THE TABS DOWN AS THEY CHANGE, not only when the reaper itself decides to sleep
                # (DGO-1588): the list is what a restart of the browser container, a
                # crash of Chrome or a wake reopens from (restore_tabs), and the only writer used to be
                # the idle-sleep branch — so on 2026-11-09 a restart found a list from 11-05 and the
                # owner's 17 tabs were gone. A sweep's own fingerprint is exactly the moment the set
                # changed, and it is a few hundred bytes.
                try:
                    save_tabs(b)
                except Exception:
                    pass
            last_activity = max(last_activity, markers_epoch())
            limit = idle_sleep_s()
            idle = time.time() - last_activity
            task = live_task_exists()
            span_awake(awake_since, idle, limit, task)
            if limit > 0 and idle >= limit and not SLEEPING.exists() and not task:
                span_asleep(awake_since)
                saved = save_tabs(b)
                print(f"idle {int(idle)}s >= {limit}s, no live task — {saved} tab(s) noted; releasing CDP; the browser goes to sleep", flush=True)
                try:
                    b.close()          # disconnect only: connect_over_cdp never closes the browser, and cloakserve blocks Browser.close anyway
                except Exception:
                    pass
                SLEEP_REQUEST.write_text(str(int(time.time())))
                while (SLEEP_REQUEST.exists() or SLEEPING.exists()) and not ONCE:
                    time.sleep(5)
                print("reaper: browser awake — reconnecting", flush=True)
                b = _connect(p)
                restored = _under_deadline(restore_tabs, b)
                if restored:
                    print(f"reaper: reopened {restored} tab(s) from before the sleep", flush=True)
                last_activity = awake_since = time.time()
                last_fp, last_chrome = None, ""                    # the Chrome just connected to is the one to compare with
        except Exception as e:
            # A dropped connection (browser restarted) lands here. Reconnect instead of exiting —
            # the reconnect re-wakes Chrome, so the view self-heals without a Docker restart loop.
            try: alive = b.is_connected()
            except Exception: alive = False
            if not alive:
                # …unless the browser is ASLEEP: a connect is a launch, and relaunching a browser
                # that was just put to sleep by the sleeper's own decision (idle, no client — e.g.
                # this reaper still mid-connect on a loaded box) is the ping-pong measured 2026-09-30
                # 20:45-20:50 (three sleep/launch cycles in five minutes). Wait for the wake instead.
                if SLEEPING.exists() or SLEEP_REQUEST.exists():
                    print("reaper: browser connection lost while it sleeps — waiting for the wake", flush=True)
                    while (SLEEPING.exists() or SLEEP_REQUEST.exists()) and not ONCE:
                        time.sleep(5)
                print("reaper: browser connection lost — reconnecting…", flush=True)
                b = _connect(p)
                restored = _under_deadline(restore_tabs, b)
                if restored:
                    print(f"reaper: reopened {restored} tab(s) from before the sleep", flush=True)
                last_activity = awake_since = time.time()
                last_fp, last_chrome = None, ""                    # the Chrome just connected to is the one to compare with
            else:
                print("reaper sweep error:", repr(e)[:120], flush=True)
        if ONCE:
            break
        time.sleep(INTERVAL)
    sys.stdout.flush()
    os._exit(0)                                   # never tear down shared state on exit


if __name__ == "__main__":
    main()
