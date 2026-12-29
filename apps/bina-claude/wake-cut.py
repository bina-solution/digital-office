#!/usr/bin/env python3
"""wake-cut.py — a session the account's usage limit cut goes on by itself once the window has reset (DGO-2887).

  ./dgo bina-claude wake-cut [--apply] [--max N] [--within H] [--json]

Runs INSIDE the bina-claude container: hooks/wake-cut pipes it in, and the adapter runs it from the checkout every 5
minutes with --apply (server.mjs wakeCut). There the app's home is /data/desktop and its contract answers on :3091.

WHY. On 2026-12-04 at 18:26 the account's 5-hour window hit 100 %. Four sessions ended their turn with «You've hit your
session limit · resets 7:10pm (Asia/Jerusalem)» and stayed dead until the Shabbat manager woke each by hand at 00:12:
4½ hours of work lost. Nobody noticed, because an idle session and a cut one look the same. At 03:50 the manager itself
was cut. Nothing in the app resumes a cut turn; a message does.

A CUT is the session's last line, past the app's bookkeeping records (title, cost, bridge …): Claude Code's own error
line for the limit, an assistant record with `apiError: usage_limit_reached` (or `isApiErrorMessage` and the text
«You've hit your … limit»). Its reset is the record's `rate_limit_info.resetsAt`, epoch seconds from the API itself.
Only without it is the text read: «resets 7:10pm (Asia/Jerusalem)», «resets 5pm (…)», «resets 19:10 (…)», «resets
Dec 8, 5pm (…)», each the first such moment in the zone named at or after the cut. Words without a zone say nothing.

WHO IS WOKEN. Each cut once: <state>/wake-cut.log keeps one JSON line per step, keyed by the cut's own record id.
  * a session of the adapter's list (the signed-in account; never an archived one) that is idle: not in a turn, not
    waiting on the owner, nothing of it waiting in the adapter's line or in the app's own queue — asked again, with its
    last line, right before its wake;
  * not one the owner stopped (the app's record says `interruptedAwaitingPerson`): a stop is his;
  * not a run of a scheduled task (its record's `scheduledTaskId`): the schedule starts the next run, and a woken
    stand-in beside it is two managers;
  * not one its opener let go: Azaria Live (scripts/azaria-live.py `retired`, BINA_CLAUDE_LIVE) names each session it
    replaced or told to stand down, each it opened for a run that is over, and while it is off each it opened at all.
    A promise it names (`pending-…`) is asked of the adapter every round while the adapter still knows what it
    became, and kept in <state>/wake-cut-promises.json. On 2026-12-26 the week's reset woke 15 such sessions of a run
    the owner had switched off 33 hours before, each told to go on with a slot long over (DGO-4347). Left for good,
    and said once;
  * once now ≥ its reset + 60 s and the window has room. The app samples the account's use every 10–15 minutes
    (.config/Claude/plan-usage-history.json: `fh` the 5-hour %, `sd` the 7-day %, per org). A sample taken after the
    reset must read fh < 85 and sd < 98; with no sample since the reset, the reset itself is the rule. A cut of the
    whole account (5-hour, 7-day) whose reset is still ahead holds every wake: the account is out now. A limit of one
    model holds only its own sessions;
  * fresh: due at most --within hours ago (2), from when the account could take it — a week's cut made while it still
    waited carries it to the week's reset. A cut left longer was left by someone (at 00:12 the manager woke the cuts
    it chose and left the rest), or the office was down. It is never woken, and the log says so once, so the
    adapter's log shows it too;
  * at most --max (3) in any 10 minutes, the oldest cut first. A woken session re-reads its whole context at once, and
    a window spent in its first minutes cuts them all again. A wake the adapter pressed nothing for is tried again
    after 15 minutes, and the next cut takes its place meanwhile.
The wake is one message through the adapter (POST /v1/sessions/<id>/messages, what `dgo agent send` posts): the
adapter delivers it as it does any sender's, and at the turns' cap it waits in the app's line. Nothing here presses
anything itself or touches the app's permission mode.

Without --apply it is a dry run: what it would wake, and why each other cut is left. Nothing is sent or written.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

GRACE_S = 60                      # after the reset, before a wake
RATE_S = 600                      # --max wakes in any RATE_S seconds
RETRY_S = 900                     # a wake that pressed nothing waits this long before it is tried again
ROUND_S = 420                     # no wake starts after this much of a round: the adapter kills one at 10 minutes,
KILL_S = 570                      # and none may still be waiting for its answer by then (half a minute short of it)
FH_MAX, SD_MAX = 85, 98           # the window has room below these (the app's own percentages)
WIDE = {None, "five_hour", "seven_day"}   # limits of the whole account (None: a cut read from its words alone)
TAIL = (65536, 1048576, 8388608)  # bytes read from a transcript's end, wider while no line of the conversation is in it
TEXT = ("You were cut by the account's usage limit at {at}; the window has reset — continue your item from where "
        "you stopped. (the office's waker)")
# What the adapter answers when it pressed nothing (server.mjs UNSENT, test_wake_cut.py holds them together), and the
# adapter's own refusals before any drive: such a wake is tried again. Every other failure may have been delivered,
# and is never sent twice.
UNSENT = {"no-text", "not-sent", "dropped", "stale", "locked", "busy", "waiting", "no-window", "no-app", "no-app-session",
          "not-focused", "no-session", "no-exec", "view-crashed", "token", "no-route", "not-started",
          "mode-unconfirmed",  # the app's mode dialog waited for a person: nothing was pressed (e8107eee9)
          "account-refused",   # Anthropic refused the app's account a token: no session took the words (DGO-3572)
          "signin-stale"}      # claude.ai refuses the app's sign-in as too old: nothing was typed (DGO-3526)
WOKEN = {"sent", "queued", "maybe"}

LIMIT = re.compile(r"^You['’]ve hit your\b.*\blimit\b|usage limit reached", re.I)
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
RESETS = re.compile(r"resets\s+(?:(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s+(?:at\s+)?)?"
                    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?:(?P<ap>[ap])\.?m\.?)?\s*\((?P<tz>[^)]+)\)", re.I)
UTC = dt.timezone.utc


def parse_ts(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def epoch(v):
    """An epoch the API gave, in seconds or milliseconds, as an aware datetime — None when it is not one."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    try:
        return dt.datetime.fromtimestamp(v / 1000 if v > 1e12 else v, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def parse_reset(text, cut_at):
    """When the cut's own words say the window resets (aware, UTC), or None when they say no moment this can read.
    A time without a date is its first such moment, in the zone named, at or after the cut (cut_at, aware)."""
    m = re.search(r"usage limit reached\|(\d{9,})", text or "")
    if m:
        return epoch(int(m.group(1)))
    m = RESETS.search(text or "")
    if not m:
        return None
    try:
        zone = ZoneInfo(m.group("tz").strip())
    except (ZoneInfoNotFoundError, ValueError):
        return None
    h, mi, ap = int(m.group("h")), int(m.group("m") or 0), (m.group("ap") or "").lower()
    if ap:                                        # the 12-hour clock: 12am is midnight, 12pm noon
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ap == "p" else 0)
    elif h > 23 or not m.group("m"):              # the 24-hour clock has its minutes; a bare «5» is no clock
        return None
    if mi > 59:
        return None
    since = cut_at.astimezone(UTC).replace(second=0, microsecond=0)
    here = cut_at.astimezone(zone)
    if m.group("mon"):
        mon = MONTHS.get(m.group("mon")[:3].lower())
        if not mon:
            return None
        try:
            days = [dt.date(y, mon, int(m.group("day"))) for y in (here.year, here.year + 1)]
        except ValueError:
            return None
    else:
        days = [here.date(), here.date() + dt.timedelta(days=1)]
    # compared in UTC, each wall time at both its passes: an hour the clock goes back over is there twice, and a wall
    # clock comparison in the zone would take the first pass for a cut made in the second
    for day in days:
        for fold in (0, 1):
            at = dt.datetime.combine(day, dt.time(h, mi, fold=fold), tzinfo=zone).astimezone(UTC)
            if at >= since:
                return at
    return None


def text_of(r):
    c = (r.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    return "".join(x.get("text") or "" for x in c or [] if isinstance(x, dict) and x.get("type") == "text"
                   and isinstance(x.get("text") or "", str))


def last_line(records):
    """The conversation's last record (a person's or Claude's, not a subagent's), and the records after it."""
    for i in range(len(records) - 1, -1, -1):
        r = records[i]
        if isinstance(r, dict) and r.get("type") in ("user", "assistant") and not r.get("isSidechain"):
            return r, records[i + 1:]
    return None, records


def cut_of(records):
    """The cut that ends a transcript ({id, at, reset, kind, text, queued}), or None when its last line is anything
    else. `reset` is None when neither the record nor its words give one; `queued`, a message waits in the app."""
    r, after = last_line(records)
    if not r or r.get("type") != "assistant":
        return None
    text = text_of(r).strip()
    if r.get("apiError") != "usage_limit_reached" and not (r.get("isApiErrorMessage") and LIMIT.search(text)):
        return None
    at = parse_ts(r.get("timestamp"))
    if not at:
        return None
    params = r.get("apiErrorParams") if isinstance(r.get("apiErrorParams"), dict) else {}
    info = params.get("rate_limit_info") or r.get("quotaLimits") or {}
    info = info if isinstance(info, dict) else {}
    ops = [x.get("operation") for x in after if isinstance(x, dict) and x.get("type") == "queue-operation"]
    return {"id": r.get("uuid") or f"at-{r.get('timestamp')}", "at": at,
            "reset": epoch(info.get("resetsAt")) or parse_reset(text, at),
            "kind": info.get("rateLimitType"), "text": text, "queued": bool(ops) and ops[-1] == "enqueue"}


def tail_records(path):
    """The records at a transcript's end: enough of them to hold its last line of the conversation."""
    size, recs = os.path.getsize(path), []
    for n in TAIL:
        with open(path, "rb") as fh:
            fh.seek(max(0, size - n))
            lines = fh.read().split(b"\n")
        if size > n:
            lines = lines[1:]                     # the first is cut in the middle
        recs = []
        for line in lines:
            try:
                recs.append(json.loads(line))
            except ValueError:
                continue
        if size <= n or last_line(recs)[0]:
            break
    return recs


def cut_in(path):
    """The cut a transcript ends on, or None — also when it cannot be read: one odd file never stops a round."""
    try:
        return cut_of(tail_records(path)) if path else None
    except Exception as e:                        # a record of a shape no one foresaw: said, and not a cut
        print(f"wake-cut: {path} cannot be read ({type(e).__name__}: {e}) — taken as no cut", file=sys.stderr)
        return None


def usage_of(samples):
    """The app's samples of the account's use, by org: [(t seconds, fh, sd)], oldest first."""
    out = {}
    for s in samples or []:
        u = s.get("u") if isinstance(s, dict) else None
        if isinstance(u, dict) and isinstance(s.get("t"), (int, float)):
            out.setdefault(s.get("org"), []).append((s["t"] / 1000, u.get("fh"), u.get("sd")))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def ago(seconds):
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def choose(sessions, now, woken, recent, usage, within_s=7200, most=3, tried=None, retired=None):
    """Which cut sessions to wake now, oldest cut first, and why each other is left.

    sessions: [{id, title, running, waiting, queue, stopped, task, org, cut}], `cut` from cut_of (None: not cut);
    now: epoch s; woken: {cut id: when (s)} of the log; recent: how many wakes the log has in the last RATE_S;
    usage: usage_of(...); tried: {cut id: when (s)} of a wake that pressed nothing; retired: {session id: why} of the
    sessions their opener let go (retired_of). → (wake [session], left [(session, why)])"""
    tried, retired = tried or {}, retired or {}
    cuts = sorted((s for s in sessions if s.get("cut")), key=lambda s: s["cut"]["at"])
    ahead = [s["cut"]["reset"].timestamp() for s in cuts if s["cut"].get("kind") in WIDE and s["cut"]["reset"]
             and s["cut"]["reset"].timestamp() > now]
    out_until = max(ahead) if ahead else None
    wake, left = [], []
    for s in cuts:
        c = s["cut"]
        reset = c["reset"].timestamp() if c["reset"] else None
        sample = (usage.get(s.get("org")) or [None])[-1]
        # fresh from when the account could take it: an account-wide cut made while this one still waited (a week's
        # limit over a 5-hour one) carries it to that later reset. One made after its reset does not: a cut left then
        # was left by someone, as at 00:12 tonight.
        held = [o["cut"]["reset"].timestamp() for o in cuts if o is not s and o["cut"].get("kind") in WIDE
                and o["cut"]["reset"] and reset and o["cut"]["at"].timestamp() <= reset
                and o["cut"]["reset"].timestamp() > reset]
        due = max([reset] + held) + GRACE_S if reset else None
        if c["id"] in woken:
            why = f"woken already, {ago(now - woken[c['id']])} ago"
        elif s["id"] in retired:
            why = f"left: retired — {retired[s['id']]}"
        elif s.get("running"):
            why = "in a turn"
        elif s.get("waiting"):
            why = "waiting on the owner"
        elif s.get("queue"):
            why = "a message of it waits in the adapter's line"
        elif c.get("queued"):
            why = "a message waits for it in the app's own queue"
        elif s.get("stopped"):
            why = "the owner stopped it"
        elif s.get("task"):
            why = f"a run of the scheduled task «{s['task']}»: its schedule starts the next"
        elif reset is None:
            why = "its reset cannot be read"
        elif now < reset + GRACE_S:
            why = f"not reset yet: due in {ago(reset + GRACE_S - now)}"
        elif out_until and now < out_until + GRACE_S:
            why = f"the account is out for {ago(out_until - now)} more (another session's cut)"
        elif now - due > within_s:
            why = f"left: due {ago(now - due)} ago, longer than --within {within_s / 3600:g} h"
        elif sample and sample[0] >= reset and ((sample[1] or 0) >= FH_MAX or (sample[2] or 0) >= SD_MAX):
            why = f"no room: the app read 5-hour {sample[1]} %, 7-day {sample[2]} % {ago(now - sample[0])} ago"
        elif c["id"] in tried and now - tried[c["id"]] < RETRY_S:
            why = f"the adapter pressed nothing {ago(now - tried[c['id']])} ago: again after {RETRY_S // 60} min"
        elif recent + len(wake) >= most:
            why = f"waits its turn: at most {most} wakes in {RATE_S // 60} minutes"
        else:
            wake.append(s)
            continue
        left.append((s, why))
    return wake, left


# ── the office's side: the adapter's list, the app's files, the log ─────────────────────────────────────────────────
def where():
    state = os.environ.get("BINA_CLAUDE_STATE", "/data/bina-claude")
    return {"desk": os.environ.get("BINA_CLAUDE_DESKTOP_HOME", "/data/desktop"), "state": state,
            "token": os.environ.get("AGENT_TOKEN_FILE", f"{state}/api-token"),
            "adapter": f"http://127.0.0.1:{os.environ.get('BINA_CLAUDE_ADAPTER_PORT', '3091')}",
            "log": os.path.join(state, "wake-cut.log")}


def call(w, method, path, body=None, timeout=30):
    with open(w["token"], encoding="utf-8") as fh:
        token = fh.read().strip()
    req = urllib.request.Request(w["adapter"] + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"authorization": f"Bearer {token}", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read() or b"{}")


def index(root, pattern_dirs, suffix):
    """{file stem: (path, parent folder name)} for every <root>/<…dirs>/<stem><suffix>."""
    out, level = {}, [root]
    for _ in range(pattern_dirs):
        level = [os.path.join(d, e) for d in level for e in (os.listdir(d) if os.path.isdir(d) else [])]
    for d in level:
        if os.path.isdir(d):
            for e in os.listdir(d):
                if e.endswith(suffix):
                    out[e[:-len(suffix)]] = (os.path.join(d, e), os.path.basename(d))
    return out


def read_log(path, now):
    """What the log says, each cut by its LAST line: {cut id: when woken (s)} — a «sending» with nothing after it is a
    round that died mid-send, and may have gone —, how many of those fall in the last RATE_S, {cut id: when a wake
    pressed nothing (s)}, and the cuts already said to be left."""
    last = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if isinstance(j, dict) and j.get("cut"):
                    t = (parse_ts(j.get("at")) or dt.datetime.fromtimestamp(now, UTC)).timestamp()
                    last[j["cut"]] = (j.get("result"), t)
    except FileNotFoundError:
        pass
    woken = {cut: t for cut, (result, t) in last.items() if result in WOKEN or result == "sending"}
    tried = {cut: t for cut, (result, t) in last.items() if result == "unsent"}
    said = {cut for cut, (result, _) in last.items() if result == "left"}
    return woken, sum(now - t < RATE_S for t in woken.values()), tried, said


def note(w, s, result, code=None):
    c = s["cut"]
    with open(w["log"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": dt.datetime.fromtimestamp(time.time(), UTC).isoformat(timespec="seconds"),
                             "session": s["id"], "title": s["title"][:80], "cut": c["id"],
                             "cut_at": c["at"].isoformat(timespec="seconds"),
                             "reset": c["reset"].isoformat(timespec="seconds") if c["reset"] else None,
                             "result": result, **({"code": code} if code else {})}, ensure_ascii=False) + "\n")


def gather(w):
    """The adapter's sessions, each with what the app's files say of it."""
    _, listed = call(w, "GET", "/v1/sessions")
    records = index(os.path.join(w["desk"], ".config/Claude/claude-code-sessions"), 2, ".json")
    transcripts = index(os.path.join(w["desk"], ".claude/projects"), 1, ".jsonl")
    out = []
    for s in listed.get("sessions") or []:
        try:
            if s.get("archived"):
                continue
            rec_path, org = records.get(s["id"], (None, None))
            rec = {}
            if rec_path:
                try:
                    with open(rec_path, encoding="utf-8") as fh:
                        rec = json.load(fh)
                except (OSError, ValueError):
                    rec = {}
            rec = rec if isinstance(rec, dict) else {}
            busy = s.get("running") or s.get("waiting_for")
            tr = transcripts.get(str(s.get("claude_session") or rec.get("cliSessionId") or ""), (None, None))[0]
            out.append({"id": s["id"], "title": str(s.get("title") or rec.get("title") or ""),
                        "running": bool(s.get("running")), "waiting": bool(s.get("waiting_for")),
                        "queue": s.get("queue") or 0, "stopped": bool(rec.get("interruptedAwaitingPerson")),
                        "task": rec.get("scheduledTaskId"), "org": org, "transcript": tr,
                        "cut": None if busy else cut_in(tr)})
        except Exception as e:                    # a record of a shape no one foresaw: that session only, said
            print(f"wake-cut: session {s.get('id') if isinstance(s, dict) else s!r} cannot be read "
                  f"({type(e).__name__}: {e}) — skipped", file=sys.stderr)
    try:
        with open(os.path.join(w["desk"], ".config/Claude/plan-usage-history.json"), encoding="utf-8") as fh:
            usage = usage_of(json.load(fh).get("samples"))
    except (OSError, ValueError, AttributeError):
        usage = {}
    return out, usage


def retired_of(timeout=30):
    """({session id: why} of the sessions their opener let go, [the ids it keeps]): Azaria Live's own answer
    (scripts/azaria-live.py retired, DGO-4347), from the checkout this runs from — beside this file when the adapter
    runs it, BBOX_REPO_HOST when `dgo bina-claude wake-cut` pipes it in (its __file__ is then «<stdin>»: the second
    reader); BINA_CLAUDE_LIVE names another script, or none when empty. One that cannot be found or asked leaves
    nothing out, and says so: a cut is woken as before rather than lost."""
    live = os.environ.get("BINA_CLAUDE_LIVE")
    if live is None:
        here = os.path.abspath(__file__) if os.path.isfile(__file__) else ""
        roots = ([os.path.dirname(os.path.dirname(os.path.dirname(here)))] if here else []) + \
            [os.environ.get("BBOX_REPO_HOST") or ""]
        live = next((p for p in (os.path.join(r, "scripts", "azaria-live.py") for r in roots if r)
                     if os.path.isfile(p)), None)
        if live is None:
            print("wake-cut: Azaria Live (scripts/azaria-live.py) is not found beside this file nor in BBOX_REPO_HOST — "
                  "none left out", file=sys.stderr)
            return {}, []
    if not live or not os.path.isfile(live):
        return {}, []
    try:
        p = subprocess.run([sys.executable, "-I", live, "retired"], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        got = json.loads((p.stdout.strip().splitlines() or ["{}"])[-1]) if p.returncode == 0 else None
        if not isinstance(got, dict) or not isinstance(got.get("retired"), dict):
            raise ValueError(f"exit {p.returncode}: {(p.stderr or p.stdout).strip()[-160:]}")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"wake-cut: Azaria Live's let-go sessions cannot be read ({type(e).__name__}: {e}) — none left out",
              file=sys.stderr)
        return {}, []
    kept = got.get("kept") if isinstance(got.get("kept"), list) else []
    return {str(k): str(v) for k, v in got["retired"].items()}, [str(k) for k in kept]


def promised(w, retired, kept=(), save=False, most=10, timeout=3, now=None):
    """`retired` and the sessions its promises (`pending-…`, a start still in the line when it was let go) became —
    never one Live keeps (its manager: a promise released because it became the manager, the second reader). The
    adapter knows what a promise became for a day only (turns.keptOf) and a week's reset comes later, so each one read
    is kept in <state>/wake-cut-promises.json for as long as Live still names it: the session it became, None for one
    the adapter does not know, or when it was last asked while still a promise. At most `most` are asked a round,
    the never asked first, then the longest unasked."""
    now = time.time() if now is None else now
    path = os.path.join(w["state"], "wake-cut-promises.json")
    try:
        with open(path, encoding="utf-8") as fh:
            known = json.load(fh)
    except (OSError, ValueError):
        known = {}
    known = {k: v for k, v in (known if isinstance(known, dict) else {}).items() if k in retired}
    due = [p for p in retired if p.startswith("pending-") and (p not in known or isinstance(known[p], (int, float)))]
    for pid in sorted(due, key=lambda p: known.get(p, 0))[:most]:
        try:
            _, s = call(w, "GET", f"/v1/sessions/{pid}", timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 404:                         # one the adapter no longer knows: not asked again
                known[pid] = None
            continue
        except (OSError, ValueError):
            continue
        real = s.get("id") if isinstance(s, dict) else None
        known[pid] = str(real) if real and not str(real).startswith("pending-") else now   # still a promise
    if save:
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(known, fh)
            os.replace(tmp, path)
        except OSError as e:
            print(f"wake-cut: {path} cannot be written ({type(e).__name__}: {e})", file=sys.stderr)
    out = dict(retired)
    for pid, real in known.items():
        if isinstance(real, str) and real not in kept:
            out.setdefault(real, f"{retired[pid]} (it began as {pid})")
    return out


def still_cut(w, s):
    """Right before its wake (the round's sends take a while): None while the session is still idle on the same cut,
    else why not — the owner may have written to it since the round began."""
    try:
        _, now = call(w, "GET", f"/v1/sessions/{s['id']}")
    except (OSError, ValueError) as e:
        return f"cannot be asked again ({type(e).__name__})"
    if now.get("archived") or now.get("running") or now.get("waiting_for") or now.get("queue"):
        return "no longer idle since the round began"
    c = cut_in(s.get("transcript"))
    return None if c and c["id"] == s["cut"]["id"] else "its last line changed since the round began"


def zone_of(cut):
    m = re.search(r"\(([A-Za-z_]+/[A-Za-z_/+\-0-9]+)\)", cut.get("text") or "")
    try:
        return ZoneInfo(m.group(1)) if m else UTC
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def when(t, zone):
    local = t.astimezone(zone)
    return local.strftime("%Y-%m-%d %H:%M ") + (str(zone) if zone is not UTC else "UTC")


def wake_one(w, s, timeout=180):
    """One wake through the adapter → (result, code): sent | queued | unsent (nothing pressed: again later) | maybe (it
    may have gone: never again)."""
    c = s["cut"]
    text = TEXT.format(at=when(c["at"], zone_of(c)))
    try:
        # `keep`: a wake waits in the adapter's line as long as the cap is full — the line's age limit (DGO-3159) is for
        # messages that go stale, and a wake never does: dropped, the cut session would stay asleep (it counts as woken)
        status, body = call(w, "POST", f"/v1/sessions/{s['id']}/messages", {"text": text, "keep": True}, timeout=timeout)
        return ("queued" if isinstance(body, dict) and body.get("queued") else "sent"), str(status)
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read() or b"{}")
            code = str((j.get("code") if isinstance(j, dict) else None) or e.code)
        except ValueError:
            code = str(e.code)
        return ("unsent" if code in UNSENT else "maybe"), code
    except urllib.error.URLError as e:            # refused: the adapter took nothing, so nothing was typed
        refused = isinstance(e.reason, ConnectionRefusedError)
        return ("unsent" if refused else "maybe"), type(e.reason).__name__
    except ConnectionRefusedError:
        return "unsent", "ConnectionRefusedError"
    except Exception as e:                        # no answer, or one it cannot read: it may have been typed
        return "maybe", type(e).__name__


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wake-cut", description="wake the sessions the account's usage limit cut")
    ap.add_argument("--apply", action="store_true", help="send the wakes (without it: what it would wake)")
    ap.add_argument("--max", type=int, default=int(os.environ.get("BINA_CLAUDE_WAKE_MAX") or 3),
                    help=f"at most N wakes in any {RATE_S // 60} minutes (3)")
    ap.add_argument("--within", type=float, default=2.0, help="leave a cut due longer than H hours ago (2)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="say something only when a wake was sent or failed, or a "
                                                         "cut was left for good")
    a = ap.parse_args(argv)
    w = where()
    if not a.apply:
        return round_(a, w)
    os.makedirs(w["state"], exist_ok=True)
    with open(os.path.join(w["state"], "wake-cut.lock"), "w") as lock:
        try:                                      # one round at a time: two would wake the same cut twice
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("wake-cut: another round runs — nothing done")
            return 0
        return round_(a, w)


def round_(a, w):
    now, began = time.time(), time.monotonic()
    try:
        sessions, usage = gather(w)
    except (OSError, ValueError) as e:
        print(f"wake-cut: the adapter's sessions cannot be read ({type(e).__name__}: {e}) — nothing done",
              file=sys.stderr)
        return 1
    woken, recent, tried, said = read_log(w["log"], now)
    # every round, cut or not: a promise Live let go is read while the adapter still knows what it became
    retired, kept = retired_of()
    retired = promised(w, retired, kept=kept, save=a.apply, now=now) if retired else {}
    wake, left = choose(sessions, now, woken, recent, usage, within_s=a.within * 3600, most=a.max, tried=tried,
                        retired=retired)
    sent, given_up = [], []
    late = "the round ran long: the next round"
    if a.apply:
        for s in list(wake):
            # the clock asked before AND after the session is asked again, which can take its own half minute
            why = late if time.monotonic() - began > ROUND_S else (still_cut(w, s) or
                                                                  (late if time.monotonic() - began > ROUND_S else None))
            if why:
                wake.remove(s)
                left.append((s, why))
                continue
            note(w, s, "sending")                 # first: a round killed mid-send never sends it again
            result, code = wake_one(w, s, timeout=min(180, KILL_S - (time.monotonic() - began)))
            note(w, s, result, code)
            sent.append((s, result, code))
        for s, why in left:                       # a cut left for good is said once, so somebody sees it
            if why.startswith("left:") and s["cut"]["id"] not in said:
                note(w, s, "left", why)
                given_up.append((s, why))

    def row(s, why):
        c = s["cut"]
        z = zone_of(c)
        return {"session": s["id"], "title": s["title"], "cut": c["id"], "cut_at": when(c["at"], z),
                "reset": when(c["reset"], z) if c["reset"] else None, "kind": c.get("kind"), "why": why}
    if a.json:
        print(json.dumps({"now": dt.datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds"),
                          "apply": a.apply, "wake": [row(s, "wake") for s in wake],
                          "sent": [dict(row(s, r), result=r, code=k) for s, r, k in sent],
                          "left": [row(s, why) for s, why in left]}, ensure_ascii=False, indent=1))
    elif not a.quiet or sent or given_up:
        cuts = len(wake) + len(left)
        if a.apply:
            done = sum(r in ("sent", "queued") for _, r, _ in sent)
            print(f"wake-cut: {cuts} cut session(s), woke {done} of the {len(wake)} due")
        else:
            print(f"wake-cut: {cuts} cut session(s), would wake {len(wake)} (a dry run: --apply sends)")
        for s in wake:
            r = row(s, "")
            got = next((f" → {res} ({k})" for x, res, k in sent if x is s), "")
            print(f"  wake  {s['id']}  «{s['title'][:60]}»  cut {r['cut_at']}, reset {r['reset']}{got}")
        for s, why in (given_up if a.quiet else left):
            r = row(s, why)
            print(f"  left  {s['id']}  «{s['title'][:60]}»  cut {r['cut_at']} — {why}")
    return 2 if any(r not in ("sent", "queued") for _, r, _ in sent) else 0


if __name__ == "__main__":
    sys.exit(main())
