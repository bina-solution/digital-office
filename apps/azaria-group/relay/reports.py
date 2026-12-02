"""azaria-group's scheduled reports (azg-502…504, DGO-2504): each report the office switched on in its settings is posted
to the group once a day, at its hour, in the office's clock — one at a time, through the relay's own poster.

Who makes a report's words is its source's business; this file only knows WHEN and WHERE:
- desk        the requests still open on the desk (desk.py — this app's own ledger);
- door-daily  the door's account of the day, made by the security app (GET /api/digest?counted=1 — the counted
              version, nothing in it names a person or an address). Security MAKES it, the group gets it from here:
              one poster of one report (v040-118 — never built twice);
- herd        waits for azg-504 (the herd's own report);
- board-news  waits for azg-503 (Examplex's board news, harvested);
- search      the office's place on Google for each phrase it tracks, read in its own browser (browser42), against the
              goal — place 1 (DGO-1765).

The rules (security's digest_tick, measured there): the day is marked BEFORE the words are made, so a source that
fails is one line on the screen, not one every tick; a report switched on after its hour today goes out at once (the
office sees it work); the clock is AZARIA_GROUP_TZ, else the container's TZ, else UTC — and the screen prints the zone
beside every hour, so nobody guesses which clock «08:00» is.
"""
import datetime
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from zoneinfo import ZoneInfo
except ImportError:            # noqa — python < 3.9 has no zoneinfo: the office's clock is then UTC, said on the screen
    ZoneInfo = None

#: the screen's copy of what each report did last (the relay's store keeps the same in reports.json)
STATE_KEY = "dgo:azaria-group:reports"
STATE_TTL_S = 2 * 24 * 3600
#: the outbox's pace: one report a minute at most, whatever is due
GAP_S = 60
SECURITY_URL = os.environ.get("SECURITY_URL", "http://security:8995").rstrip("/")


class Waits(Exception):
    """A report whose source cannot say anything yet — said on the screen, never posted as an error in the group."""


def office_zone(env=None):
    """(tzinfo, its name): AZARIA_GROUP_TZ, else TZ, else UTC — the first one this machine knows."""
    env = os.environ if env is None else env
    for name in (env.get("AZARIA_GROUP_TZ", ""), env.get("TZ", "")):
        name = (name or "").strip().lstrip(":")          # «:Asia/Jerusalem» is glibc's spelling of the same zone
        if name and ZoneInfo is not None:
            try:
                return ZoneInfo(name), name
            except Exception:  # noqa: BLE001 — a zone this machine does not know: the next choice
                continue
    return datetime.timezone.utc, "UTC"


def local_day(now: float, zone) -> tuple:
    """(the day, «HH:MM») of `now` (epoch seconds) in the office's clock."""
    t = datetime.datetime.fromtimestamp(now, zone)
    return t.strftime("%Y-%m-%d"), t.strftime("%H:%M")


#: a report that failed or waited is tried again the same day — TRIES attempts in all, RETRY_S apart (a vault or a
#: network that blinked at 08:00 is not a day without the report). Never again the same day: one that went out, one
#: caught in the middle («בהכנה»), and one whose post may have reached Telegram with its answer lost («אולי נשלח») —
#: a second copy in the group is worse than a missing one (the second reader)
RETRY_S, TRIES = 900, 4
SENT = "נשלח"
MAKING = "בהכנה"
MAYBE = "אולי נשלח"
FINAL = (SENT, MAKING)


class MaybeSent(Exception):
    """The request reached Telegram and its answer did not come back (a timeout, a connection cut while reading) —
    it may be in the group already: never tried again today."""


#: the office's Shabbat clock (scripts/shabbat.py, mounted read-only here like flowpub.py): from candle lighting to three
#: stars nothing reaches the owner's phone (context/private/docs/shabbat-protocol.md), so a report due inside it waits and goes out
#: when it ends. No fixed daily hour avoids Shabbat — a morning hour falls on Saturday, an evening one on Friday — so
#: the scheduler asks the clock (the protocol's first Friday: the search report, ON for 07:00, had to be switched off).
SHABBAT_PY = os.environ.get("AZG_SHABBAT_PY", "/opt/dgo/shabbat.py")


def shabbat_window(path: str = SHABBAT_PY):
    """The clock's window(now) → (start, end); None where the file is not mounted or does not load (nothing waits)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("dgo_shabbat", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.window
    except Exception:  # noqa: BLE001 — an office without the clock posts as before
        return None


def in_shabbat(now: float, window) -> bool:
    if window is None:
        return False
    t = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    try:
        start, end = window(t)
        return start <= t < end
    except Exception:  # noqa: BLE001 — a clock that cannot say is not Shabbat
        return False


def due(reports: list, now: float, zone, sent: dict) -> list:
    """The ids of the reports switched on whose hour has come today and that did not go out today — in the screen's
    order. `sent` is {id: {"day", "result", "tries", "t"}} as Reports keeps it."""
    day, hm = local_day(now, zone)
    tomorrow = (datetime.datetime.fromtimestamp(now, zone) + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    out = []
    for r in reports or []:
        if not (r.get("on") and isinstance(r.get("at"), str) and r["at"] <= hm):
            continue
        s = sent.get(r.get("id")) or {}
        result = str(s.get("result") or "")
        last = str(s.get("day") or "")
        # a LATER day only: a clock stepped back never sends a day again — but a day beyond tomorrow was written by a
        # clock that ran ahead, and it would hold the report until that date (the second reader): stale, not «sent»
        if last < day or last > tomorrow:
            out.append(r["id"])
        elif (s.get("day") == day and result not in FINAL and not result.startswith(MAYBE)
              and int(s.get("tries") or 1) < TRIES and now - float(s.get("t") or 0) >= RETRY_S):
            out.append(r["id"])
    return out


# ── the sources ────────────────────────────────────────────────────────────────────────────────────────────────
#: a Hebrew line in Telegram takes its direction from its first strong letter: a Latin name first («ED») lays the whole
#: line out left to right and the quote reads jumbled — every line starts with a right-to-left mark (the second reader)
RLM = chr(0x200F)                   # RIGHT-TO-LEFT MARK, written by its number: invisible in the source otherwise


def age_he(seconds: float) -> str:
    hours = int(max(0, seconds) // 3600)
    if hours < 1:
        return "פחות משעה"
    if hours < 48:
        return {1: "לפני שעה", 2: "לפני שעתיים"}.get(hours, "לפני %d שעות" % hours)
    days = hours // 24
    return "לפני יומיים" if days == 2 else "לפני %d ימים" % days


def desk_report(records: list, t: float, chat_id="", open_states=("received", "working"), parse_at=None,
                limit: int = 8) -> str:
    """The requests still open in THIS group (`chat_id`), oldest first — what was asked that nobody finished. The desk's
    ledger is the office's, every chat's: another group's people and words never reach this one (the second reader)."""
    if parse_at is None:
        import desk
        parse_at = desk.parse_at
    recs = sorted((r for r in records if r.get("state") in open_states and str(r.get("chat_id")) == str(chat_id)),
                  key=lambda r: parse_at(r.get("at")) or t)
    if not recs:
        return RLM + "📋 השולחן: אין בקשות פתוחות."
    head = "בקשה פתוחה אחת" if len(recs) == 1 else "%d בקשות פתוחות (הוותיקה ראשונה)" % len(recs)
    lines = [RLM + "📋 השולחן: " + head]
    for r in recs[:limit]:
        text = " ".join((r.get("text") or "").split())
        text = text[:80] + "…" if len(text) > 80 else text
        at = parse_at(r.get("at"))
        age = (" — " + age_he(t - at)) if at else ""          # a time the record does not hold is not «20,000 days»
        lines.append(RLM + "· %s — «%s»%s%s" % (r.get("sender") or "?", text or "…", age,
                                                "" if r.get("answers") else ", לא נענתה"))
    if len(recs) > limit:
        lines.append(RLM + "· ועוד %d" % (len(recs) - limit))
    return "\n".join(lines)


def door_report(fetch=None, group_title: str = "") -> str:
    """The security app's account of the day, the counted version (nothing in it names a person or an address). Where
    security's own bot already sends it to THIS group (its control group is the office's group — Exampleu's pattern), it
    waits: one copy a day, never two (the second reader), until security leaves the group's reports to this app."""
    get = fetch or _get
    try:
        tg = get(SECURITY_URL + "/api/telegram") or {}
        if tg.get("ready") and tg.get("group"):
            # security's own bot sends the account to its control group. It names that group by title only (none
            # when the group is pinned by id), and this office may know its own group by id only: unless the two
            # titles show two DIFFERENT groups, it may be this one — one copy a day, never two (the second reader)
            theirs = (tg.get("group") or {}).get("title") or ""
            if not (theirs and group_title and theirs != group_title):
                raise Waits("בוט האבטחה כבר שולח את החשבון לקבוצת השליטה שלו%s" % (" («%s»)" % theirs if theirs else ""))
    except Waits:
        raise
    except Exception:  # noqa: BLE001 — an older security without the bot: the account itself says whether it is there
        pass
    try:
        doc = get(SECURITY_URL + "/api/digest?hours=24&counted=1")
    except Exception as e:  # noqa: BLE001 — no security app here, or it is down: the screen says so
        raise Waits("האבטחה לא ענתה") from e
    title, body = (doc or {}).get("title") or "", (doc or {}).get("body") or ""
    if not (title or body):
        raise Waits("האבטחה ענתה בלי חשבון")
    return RLM + ("🛡️ %s\n%s" % (title, body) if title else "🛡️ " + body)


def _get(url: str, timeout: float = 20):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


COMPUTERS_URL = os.environ.get("COMPUTERS_URL", "http://computers:8977").rstrip("/")
#: a figure at or above this is marked ⚠️ in the herd's report; a computer's last minute older than STALE_S is «not fresh»
HOT, STALE_S = 90, 900


def herd_report(fetch=None, now=None) -> str:
    """Every computer of the herd (the computers app's /api/herd: this office's and every linked office's) with its
    processor, memory and disk from its machine's last minute — the herd as the computers screen shows it."""
    get = fetch or _get
    now = time.time() if now is None else now
    try:
        herd = get(COMPUTERS_URL + "/api/herd") or {}
    except Exception as e:  # noqa: BLE001 — no computers app here, or it is down: the screen says so
        raise Waits("יישום המחשבים לא ענה") from e
    rows = [c for c in herd.get("computers") or [] if isinstance(c, dict)]
    if not rows:
        raise Waits("אין מחשבים בעדר")
    lines = [RLM + "🖥️ העדר: " + ("מחשב אחד" if len(rows) == 1 else "%d מחשבים" % len(rows))]
    for c in rows:
        name = c.get("label") or c.get("office") or "?"
        if c.get("local") and herd.get("office"):
            name = "%s (%s)" % (name, herd["office"])
        if not (c.get("gives") or {}).get("machine"):
            lines.append(RLM + "· %s — בלי שירות המכונה" % name)
            continue
        try:
            ov = get(COMPUTERS_URL + "/api/hosts/%s/machine/api/overview?brief=1"
                     % urllib.parse.quote(str(c.get("where") or ""), safe="")) or {}
            last = (ov.get("history") or [{}])[-1]
            figs = [float(last[k]) for k in ("cpu", "mem", "disk")]
        except Exception:  # noqa: BLE001 — one computer that does not answer is one line, never the report
            lines.append(RLM + "· %s — לא ענה" % name)
            continue
        hot = "⚠️ " if any(v >= HOT for v in figs) else ""
        old = " (לא עדכני)" if now - float(last.get("t") or 0) > STALE_S else ""
        lines.append(RLM + "· %s%s — מעבד %d%% · זיכרון %d%% · דיסק %d%%%s" % ((hot, name) + tuple(figs) + (old,)))
    return "\n".join(lines)


BROWSER42_URL = os.environ.get("BROWSER42_URL", "http://browser42:8766").rstrip("/")
#: Google's pages read for a phrase, ten results each: Google ignores `num=` since 2025, so the depth is pages
SEARCH_PAGES = 3
#: the whole report's time: past it the phrases left are «not measured». The service waits only 60 s at its end for a
#: report being made, so a reading that ran on for many minutes would be cut there and its day lost (the second reader).
#: 600, not 240: a phrase not on page 1 reads three pages, about a minute and a half at the HP's load — six phrases in
#: 240 s cut the last three every day (DGO-2146 added three, 2026-11-27)
SEARCH_BUDGET_S, DOOR_TIMEOUT_S = 600, 150
#: a tab's opening waits as long as the runner may take for it (its budget is 300 s): a caller that gave up sooner left
#: the tab open behind it, measured 2026-11-27 19:52Z on an HP at load 25 (the runner's BrokenPipe, one orphan tab)
START_TIMEOUT_S = 330
#: one Google page's results as a person sees them, in order: the host each result shows (its <cite>, since the link
#: itself is Google's own /goto), "" when a result shows none — it still holds its place. Never the ads (#tads).
#: `signed`: the page is signed in to a Google account (its results are then that account's, said in the report).
GOOGLE_HOSTS_JS = r"""() => {
  const sorry = /\/sorry\//.test(location.pathname) || location.hostname.startsWith('consent.')
    || !!document.querySelector('form#captcha-form, iframe[src*="recaptcha"]');
  const signed = !!document.querySelector('a[href*="SignOutOptions"]');
  const ready = !!document.querySelector('#rso');
  const hosts = [...document.querySelectorAll('#rso a h3')].map(h => {
    const a = h.closest('a');
    const c = a && a.querySelector('cite');
    const shown = ((c && c.innerText) || '').trim().split(/[\s›]/)[0];
    if (!shown) return '';
    try { return new URL(/^https?:/.test(shown) ? shown : 'https://' + shown).hostname; } catch (e) { return ''; }
  });
  return {sorry, signed, ready, hosts};
}"""


class GoogleChallenge(RuntimeError):
    """Google asked whether this is a robot: never answered, and Google is not asked again that day."""


class BrowserBusy(RuntimeError):
    """The office's browser opened no tab (full, or not reached): the phrases after it are not tried this time."""


def b42_door(argv: list, timeout: float = DOOR_TIMEOUT_S) -> dict:
    """One step of a browser42 task through its agent door (browser42/AGENT.md), the same words as `dgo b42 task`.
    Always an answer: a refusal over HTTP carries the door's own body, and a door not reached is {"ok": False}."""
    req = urllib.request.Request(BROWSER42_URL + "/v1/task", data=json.dumps({"argv": argv}).encode("utf-8"),
                                 method="POST", headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read().decode("utf-8", "replace") or "{}")
        except ValueError:
            doc = {}
        doc = doc if isinstance(doc, dict) else {}
        return dict(doc, ok=False, error=doc.get("error") or {"code": "http_%s" % e.code})
    except (OSError, http.client.HTTPException, ValueError):
        # not reached, or its answer lost on the way (a timeout): the step may have happened all the same
        return {"ok": False, "error": {"code": "unreachable"}}


def _door_why(doc: dict) -> str:
    err = (doc or {}).get("error") or {}
    code = err.get("code") or ""
    if code == "browser_tab_pressure":
        return "הדפדפן של הלשכה מלא (%s לשוניות פתוחות)" % (((doc.get("tabs") or {}).get("openTabs")) or "יותר מדי")
    if code == "unreachable":
        return "הדפדפן של הלשכה לא הושג"
    return "הדפדפן של הלשכה לא ענה (%s)" % (code or "בלי תשובה")


def _read_results(door, slug: str) -> dict:
    """One page's results; a page whose list is not there yet is given two seconds, once."""
    for attempt in (0, 1):
        read = door(["js", slug, GOOGLE_HOSTS_JS])
        res = read.get("result") if read.get("ok") else None
        if not isinstance(res, dict):
            raise RuntimeError(_door_why(read))
        if res.get("sorry") or res.get("ready") or attempt:
            return res
        door(["wait", slug, "2000"])
    return res


def _close(door, slug: str, log=None) -> bool:
    """browser42 closes a task's tab only at `finish`, it finishes only a task `verify` accepted, and `verify` asks for a
    picture: the three steps, in order (the second reader). One refused leaves the tab to the watchdog — said in the log."""
    for step in (["screenshot", slug], ["verify", slug], ["finish", slug]):
        got = door(step, 60)
        if not got.get("ok"):
            (log or print)("search: %s of %s refused (%s) — the watchdog closes its tab"
                           % (step[0], slug, (got.get("error") or {}).get("code") or "no answer"))
            return False
    return True


def host_is(host: str, site: str) -> bool:
    host, site = host.lower().rstrip("."), site.lower()
    return host == site or host.endswith("." + site)


def google_place(phrase: str, sites: list, door=None, pages: int = SEARCH_PAGES, slug: str = "", log=None) -> dict:
    """Where the first of `sites` stands on Google for `phrase` — Israel, Hebrew, in the office's own browser (browser42,
    signed in to no Google account as measured 2026-11-27: what a stranger in Israel sees). Returns {"place": n or
    None, "site", "first" (place 1's host), "depth", "signed"}: None is «not in the first `depth`». A challenge from
    Google ends the reading and is never answered (GoogleChallenge); a browser that cannot read is a RuntimeError."""
    door = door or b42_door
    slug = slug or "search-rank-%s" % time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    base = "https://www.google.com/search?" + urllib.parse.urlencode({"q": phrase, "hl": "iw", "gl": "il", "pws": "0"})
    opened = True
    try:
        got = door(["start", slug, base, json.dumps({"minimum_extractions": 0, "minimum_records": 0})], START_TIMEOUT_S)
        if not got.get("ok"):
            # a refusal opened no tab; an answer lost on the way may have opened one — that one is closed below
            opened = (got.get("error") or {}).get("code") == "unreachable"
            raise BrowserBusy(_door_why(got))
        seen, first, signed = 0, "", False
        for page in range(pages):
            if page:
                went = door(["goto", slug, base + "&start=%d" % (10 * page)])
                if not went.get("ok"):          # never page 1 read again and counted as places 11–20 (the second reader)
                    raise RuntimeError(_door_why(went))
            res = _read_results(door, slug)
            if res.get("sorry"):
                raise GoogleChallenge("גוגל ביקש אימות שאני לא רובוט — לא נענה, ולא נשאל שוב היום")
            signed = signed or bool(res.get("signed"))
            hosts = [str(h or "") for h in res.get("hosts") or []]
            if not hosts:
                if not page:                    # no list at all is a page not read, never «not in the first 0»
                    raise RuntimeError("לא נקראו תוצאות מגוגל")
                break                           # fewer results than the pages asked for: the list ended
            if not page:
                first = hosts[0]
            for i, h in enumerate(hosts, seen + 1):
                mine = next((s for s in sites if h and host_is(h, s)), "")
                if mine:
                    return {"place": i, "site": mine, "first": first, "depth": seen + len(hosts), "signed": signed}
            seen += len(hosts)
        return {"place": None, "site": "", "first": first, "depth": seen, "signed": signed}
    finally:
        if opened:
            _close(door, slug, log)


def _place_he(m: dict) -> str:
    if not m:
        return "לא נמדד"
    if m.get("place"):
        return "מקום %d" % m["place"]
    return "לא ב-%d הראשונים" % m["depth"] if m.get("depth") else "לא נמדד"


def _history(path: str) -> dict:
    """{phrase: [measure…]} and «_challenge» (the day Google last asked for a check) — what is not that shape is
    dropped on reading, so one bad line in the file never stops the report every day after (the second reader)."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {}
    doc = doc if isinstance(doc, dict) else {}
    out = {k: [h for h in v if isinstance(h, dict)] for k, v in doc.items() if isinstance(v, list)}
    if isinstance(doc.get("_challenge"), str):
        out["_challenge"] = doc["_challenge"]
    return out


def search_report(conf: dict, history_path: str, measure=None, now=None, clock=time.time, log=print) -> str:
    """The office's place on Google for each phrase it tracks (settings → search: phrases, sites), against the goal,
    place 1 — with the place the last measure on an earlier day found. Each measure is kept in `history_path`."""
    phrases = [p for p in (conf or {}).get("phrases") or [] if p]
    sites = [s for s in (conf or {}).get("sites") or [] if s]
    if not (phrases and sites):
        raise Waits("אין ביטויים או אתרים למעקב (הגדרות: search.phrases, search.sites)")
    measure = measure or (lambda p, s: google_place(p, s, log=log))
    now = time.time() if now is None else now
    day = local_day(now, office_zone()[0])[0]
    hist = _history(history_path)
    if hist.get("_challenge") == day:
        raise Waits("גוגל ביקש היום אימות שאני לא רובוט — לא נשאל שוב עד מחר")
    lines, why, signed, end, busy = [], [], False, clock() + SEARCH_BUDGET_S, ""
    for p in phrases:
        if hist.get("_challenge") == day or busy or clock() > end:
            why.append("גוגל ביקש אימות" if hist.get("_challenge") == day else busy or "נגמר הזמן של הדוח")
            lines.append(RLM + "· «%s»: לא נמדד — %s" % (p, why[-1]))
            continue
        try:
            m = measure(p, sites)
        except Exception as e:  # noqa: BLE001 — one phrase that was not measured is one line, never the report
            if isinstance(e, GoogleChallenge):
                hist["_challenge"] = day            # nothing more is asked of Google today, retries included
            why.append(" ".join(str(e).split())[:120] or "לא נמדד")
            if isinstance(e, BrowserBusy):
                busy = why[-1]                      # a browser that opened no tab is not asked for the next phrase
            lines.append(RLM + "· «%s»: לא נמדד — %s" % (p, why[-1]))
            log("search: «%s» not measured — %s" % (p, why[-1]))
            continue
        log("search: «%s» → %s" % (p, _place_he(m)))
        signed = signed or bool(m.get("signed"))
        before = next((h for h in reversed(hist.get(p) or []) if h.get("day") != day), None)
        was = " (בפעם הקודמת, %s: %s)" % (before.get("day"), _place_he(before)) if before else ""
        if m.get("place") == 1:
            lines.append(RLM + "· «%s»: 🏆 מקום 1 — %s%s" % (p, m["site"], was))
        else:
            where = "%s — %s" % (_place_he(m), m["site"]) if m.get("place") else _place_he(m)
            lines.append(RLM + "· «%s»: %s%s · במקום 1: %s" % (p, where, was, m.get("first") or "?"))
        hist[p] = ((hist.get(p) or []) + [dict(m, day=day, t=int(now))])[-90:]
    if len(why) < len(phrases) or "_challenge" in hist:
        tmp = history_path + ".tmp"
        os.makedirs(os.path.dirname(history_path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(hist, fh, ensure_ascii=False)
        os.replace(tmp, history_path)
    if len(why) == len(phrases):
        raise Waits(why[0])                             # nothing was measured: nothing posted, tried again later
    who = "מחובר לחשבון גוגל (תוצאות מותאמות לחשבון)" if signed else "בלי חשבון"
    return "\n".join([RLM + "🔎 מעקב חיפוש — גוגל בישראל, %s · היעד: מקום 1" % who] + lines)


WAITING = {"board-news": "מחכה לחדשות הלוח (azg-503)"}


def telegram_post(token_fn, chat_fn, send=None):
    """The poster: the office's bot (token_fn — the vault's, through the relay) into the group the office chose by ID
    (chat_fn). Never say_group.main: it ends the process on a refusal, which in a thread is a scheduler that stops
    without a word. Errors carry Telegram's own words, never the token."""
    def post(text: str) -> None:
        chat = str(chat_fn() or "")
        if not chat:
            raise Waits("לא נבחרה קבוצה עם מזהה (במסך: הקבוצה)")
        tok = token_fn() or ""
        if not tok:
            raise Waits("אין טוקן לבוט (סודות)")
        body = json.dumps({"chat_id": chat, "text": text[:4000], "link_preview_options": {"is_disabled": True}},
                          ensure_ascii=False).encode("utf-8")
        try:
            (send or _send)("https://api.telegram.org/bot%s/sendMessage" % tok, body)
        except MaybeSent as e:
            raise MaybeSent(str(e).replace(tok, "***")[:200]) from None
        except Exception as e:  # noqa: BLE001 — said with Telegram's words; the token never leaves
            why = getattr(e, "description", "") or str(e)
            raise RuntimeError(why.replace(tok, "***")[:200]) from None
    return post


def _send(url: str, body: bytes) -> None:
    """One sendMessage. urllib wraps in URLError only what happens while the request is being SENT (the connect, the
    handshake, the write): the request never reached Telegram — a plain error, tried again later. Telegram's refusal
    (an HTTP answer) is one too. What breaks while its ANSWER is read comes out raw — a timeout, a cut, a TLS error:
    the message may be in the group already — MaybeSent (the second reader's second look)."""
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"content-type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            resp.read()
    except urllib.error.HTTPError as e:
        raise _refusal(e) from None
    except urllib.error.URLError as e:
        # the screen shows these words: plain ones, never an engine's class name (G76)
        raise RuntimeError("טלגרם לא הושג — ננסה שוב") from None
    except (OSError, http.client.HTTPException):
        raise MaybeSent("טלגרם לא ענה אחרי השליחה") from None


def _refusal(e) -> RuntimeError:
    """Telegram's own words for an HTTP refusal («chat not found», «bot was kicked») — the message did not go out.
    (A connect that times out is counted as MaybeSent above: from here it cannot be told from a lost answer, and a
    missing report is better than two.)"""
    try:
        why = json.loads(e.read().decode("utf-8", "replace")).get("description") or ""
    except (ValueError, OSError):
        why = ""
    err = RuntimeError("Telegram: %s" % (why or e.code))
    err.description = "Telegram: %s" % (why or e.code)
    return err


# ── the scheduler ──────────────────────────────────────────────────────────────────────────────────────────────
class Reports:
    """tick() is called by the relay's service every few seconds; it posts at most one report per GAP_S."""

    def __init__(self, settings_fn, produce: dict, post, state_path: str, redis_fn=None, clock=time.time,
                 zone=None, log=print, quiet=None):
        self.settings_fn, self.produce, self.post = settings_fn, produce, post
        self.state_path, self.redis_fn, self.clock, self.log = state_path, redis_fn, clock, log
        if quiet is None:
            window = shabbat_window()
            quiet = lambda t: in_shabbat(t, window)          # noqa: E731
        self.quiet = quiet
        self.zone, self.zone_name = zone if zone is not None else office_zone()
        self.sent = self._load()
        self.last_post = 0.0
        self._mirror()                     # the screen shows the clock before any report was ever due

    def _mirror(self) -> None:
        if self.redis_fn is None:
            return
        try:
            self.redis_fn().cmd("SET", STATE_KEY, json.dumps(dict(self.sent, zone=self.zone_name), ensure_ascii=False),
                                "EX", str(STATE_TTL_S))
        except Exception:  # noqa: BLE001 — the screen's copy; the file is the record
            pass

    def _load(self) -> dict:
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                doc = json.load(fh)
            return doc if isinstance(doc, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        tmp = self.state_path + ".tmp"
        os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.sent, fh, ensure_ascii=False)
        os.replace(tmp, self.state_path)
        self._mirror()

    def tick(self) -> str:
        """One report at most: the first one due. Returns its id and result, or "" when nothing was due."""
        now = self.clock()
        if 0 <= now - self.last_post < GAP_S:      # a clock stepped back never holds the outbox until it catches up
            return ""
        if self.quiet(now):                         # Shabbat: nothing is marked, so it is due again the moment it ends
            return ""
        reports = (self.settings_fn() or {}).get("reports") or []
        ids = due(reports, now, self.zone, self.sent)
        if not ids:
            return ""
        rid = ids[0]
        day, hm = local_day(now, self.zone)
        prev = self.sent.get(rid) or {}
        tries = int(prev.get("tries") or 1) + 1 if prev.get("day") == day else 1
        # marked FIRST: a crash while it is made never sends it twice, and a failure is a few lines a day, not a stream
        self.sent[rid] = {"day": day, "at": hm, "result": MAKING, "tries": tries, "t": now}
        try:
            self._save()
        except OSError as e:
            # the mark is not on disk (a full disk): nothing is made — and the day is NOT lost, the next try comes in
            # RETRY_S (in memory «בהכנה» would have held it all day, the screen showing yesterday — the second reader)
            self.sent[rid]["result"] = result = "נכשל: הרישום לא נשמר בדיסק"
            self.log("report %s: the mark was not saved (%r)" % (rid, e))          # the engine's word: the log
            self._mirror()
            self.log("report %s: %s" % (rid, result))
            return "%s: %s" % (rid, result)
        try:
            if rid in WAITING:
                raise Waits(WAITING[rid])
            if rid not in self.produce:
                raise Waits("אין לו מקור עדיין")
            self.post(self.produce[rid]())
            self.last_post = now
            result = SENT
        except Waits as w:
            result = "לא נשלח: %s" % w
        except MaybeSent as e:
            self.last_post = now
            result = "%s: %s — לא נשלח שוב היום, שלא יהיה פעמיים" % (MAYBE, " ".join(str(e).split())[:120])
        except Exception as e:  # noqa: BLE001 — a post or a source that broke: said on the screen, tried again later
            result = "נכשל: %s" % (" ".join(str(e).split())[:160] or "תקלה בלי הסבר")
            self.log("report %s: %r" % (rid, e))                                   # the engine's word: the log
        self.sent[rid]["result"] = result
        try:
            self._save()
        except OSError as e:     # what happened is said on the screen and in the log; the file catches up next time
            self._mirror()
            self.log("report %s: its result was not saved (%s)" % (rid, type(e).__name__))
        self.log("report %s: %s" % (rid, result))
        return "%s: %s" % (rid, result)
