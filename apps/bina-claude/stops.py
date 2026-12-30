#!/usr/bin/env python3
"""stops.py — a Claude session that stopped in the middle of its work says so on its item, is listed, and goes on in the
account signed in now, from its transcript (DGO-3646).

  ./dgo bina-claude stopped [--json]              the sessions that stopped mid-work («נעצרו»), newest first
  ./dgo bina-claude resume <id> [--json]          continue one in the account signed in now, from its transcript
  ./dgo bina-claude stopped --dismiss <id>        taken care of another way: never offered again
  stops.py round [--apply]                        what the adapter runs every 5 minutes: one line on each new stop's item

Runs INSIDE the bina-claude container, as wake-cut.py does: the hooks pipe it in, and the adapter runs it from the
checkout (server.mjs stopsRound). There the app's home is /data/desktop and its contract answers on :3091.

WHY. 2026-12-17, measured on the HP (DGO-3643): the app was restarted twice, at 21:56 and 23:07 (exit 137), and ten
sessions died mid-turn; at 23:26 the account hit its weekly limit («You've hit your weekly limit · resets Dec 23») and
four more stopped — the release, DGO-3630, DGO-3631 and lane-2. None of them wrote a line on its item, none was resumed,
and the desk went on showing their requests «working». After the account was switched, nothing in the product could
resume them: their records stay in the old account's folder, and the door lists the signed-in account's alone. wake-cut
(DGO-2887) wakes a cut of the 5-hour window that resets within two hours, in the signed-in account only.

A STOP is a session whose conversation ends in the middle of its work and that nobody runs:
  * limit — the account's usage limit cut it: wake-cut's cut (its transcript's last line), or the app's own record
    naming the limit (`error` «You've hit your weekly limit · resets Dec 23, 6am (UTC)», at or after its last line);
  * killed — its last line is a tool's call or a tool's answer, with nothing after it: the turn died between two steps
    (the app restarted, or its process died). Measured: 9deff16c, 871610bc and e01fc967 all end on a tool_result.
  * stopped — the office itself pressed the stop (DGO-3796): its last line is «[Request interrupted by user]», which the
    app writes whoever pressed, and the door's own list (cancels.jsonl) says the office did — a hung turn, a question
    nobody answered, a turn that yielded its place. An interruption with no such line stays a person's: of the three
    sessions that ended on one in the nine days to 2026-12-28, none was lost work.
Never a stop: a turn that ended (its last line Claude's words), a stop of the owner's («[Request interrupted by user]»,
or the record's `interruptedAwaitingPerson`), a scheduled task's run, an archived session, one the door says is in a
turn, waits on a person or has a message waiting in its line, and one whose transcript moved in the last QUIET_S — a
long tool call is not a death. A session of the signed-in account the door could not be asked about is said nothing of.

WHAT IS DONE WITH ONE (the log /data/bina-claude/stops.log, one JSON line per step, keyed by the stop: its transcript's id
and its last line's id):
  * one line on its item, once — the item its title names, else its person's first words (writes.mjs's rule) — with
    why and when, its transcript and the command that resumes it. A stop from before the office first watched (the
    log's first line) is listed and resumable, never written: items that were carried on by hand are not flooded.
    At most MAX_WRITES lines a round; the rest the next round.
  * `resume` opens a NEW session in the signed-in account (POST /v1/sessions, so the turns' cap holds) whose first
    message is built from the transcript: the item, its first message, its last words and steps, and the transcript's
    path to read. The app cannot resume another account's conversation itself, and the transcript stays on disk after a
    switch. Refused while the stop was a limit of the signed-in account that has not reset (it would be cut again).
    A resume is written on the item too, and the stop is never offered again.
  * the snapshot /data/bina-claude/stopped.json (round --apply), which the adapter reads: `stopped` on a session of
    `GET /v1/sessions`, so the desk ends the promise of a maker that stopped as it ends one that is gone.
"""
import argparse
import datetime as dt
import fcntl
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

QUIET_S = 600            # a transcript that moved in this long is not a stop (a long tool call, a slow answer)
DAYS = 7                 # a stop older than this is history: not listed
MAX_WRITES = 10          # lines on items in one round
WRITE_TRIES = 3          # a line its item refused this often is not tried again (a word that only looked like an item)
WRITE_S = 60             # one comment's limit
ROUND_S = 420            # no write starts after this much of a round (the adapter kills one at 600 s): 420 + 60 < 600
LOCK_S = 30              # a resume waits this long for a round or another resume to finish
POST_S = 150             # the new session's start; the adapter kills a resume at 300 s: 30 + gather + 150 + 60 < 300
BRIEF_MOST = 7000        # the resume's first message (the adapter types at most 8000 characters, 100 lines)
UTC = dt.timezone.utc
ITEM_REF = re.compile(r"(?<![\w/.])([A-Z][A-Z0-9]{0,9}-\d{1,6})(?![\w/-])")
NOT_ITEM = {"UTF", "SHA", "ISO", "RFC", "TLS", "SSL", "HTTP", "UTC", "GMT", "CVE", "MD", "AES", "X", "IPV"}
REMINDER = re.compile(r"<system-reminder>[\s\S]*?</system-reminder>")


def office():
    """The checkout: the adapter's own (BBOX_REPO_HOST), else this file's, else the image's."""
    here = os.path.abspath(__file__) if os.path.isfile(__file__) else ""
    for d in (os.environ.get("BBOX_REPO_HOST"), os.path.dirname(os.path.dirname(os.path.dirname(here))) if here else "",
              "/workspace/office"):
        if d and os.path.isfile(os.path.join(d, "apps", "bina-claude", "wake-cut.py")):
            return d
    raise SystemExit("stops: the checkout is not found (BBOX_REPO_HOST)")


def language():
    """The DGO's language, as its compiler declared it (locale.json `active`) — «he» when nothing does, as project-pln's
    kept_language, which refuses an item's line in another one: on a client's English DGO every stop was «NOT written»,
    three times, and the item said nothing (DGO-4835)."""
    said = (os.environ.get("DGO_LANGUAGE") or "").strip()
    if said:
        return said
    try:
        with open(os.path.join(office(), ".generated", "registry", "locale.json"), encoding="utf-8") as fh:
            return str((json.load(fh) or {}).get("active") or "") or "he"
    except (OSError, ValueError, AttributeError):
        return "he"


def _wake_cut():
    spec = importlib.util.spec_from_file_location("wake_cut", os.path.join(office(), "apps", "bina-claude", "wake-cut.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wc = _wake_cut()


def item_of(text, least=1):
    """The item of the office its words name most (DGO-3646, EXF-12), the first of those named as often, when named at
    least `least` times; writes.mjs's shape, the app's reminders not read. A brief's first words take least=2: the group
    answerer's fixed brief cites «(DGO-2753, msg 4031)» once in every group session (measured: 21fdbe47, a24f3db0,
    78a89a36 — none of them about DGO-2753), while a worker's brief names its own item again and again."""
    refs = [m.group(1) for m in ITEM_REF.finditer(REMINDER.sub(" ", str(text or "")))
            if m.group(1).split("-")[0] not in NOT_ITEM]
    if not refs:
        return None
    best = max(refs, key=lambda r: (refs.count(r), -refs.index(r)))
    return best if refs.count(best) >= least else None


def ts(t):
    return t.astimezone(UTC).strftime("%Y-%m-%d %H:%MZ") if t else "?"


def _content(r):
    c = (r.get("message") or {}).get("content")
    return c if isinstance(c, list) else []


def tool_name(records, tool_id):
    for r in reversed(records):
        if isinstance(r, dict) and r.get("type") == "assistant":
            for c in _content(r):
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("id") == tool_id:
                    return c.get("name") or "a tool"
    return None


def stop_of(records, rec=None):
    """The stop a transcript ends on ({kind, at, key, step, text, reset, rate}), or None when it ends any other way.
    `rec`: the app's record of the session (its `error` names a limit the transcript may not have yet)."""
    rec = rec if isinstance(rec, dict) else {}
    r, _ = wc.last_line(records)
    if not r:
        return None
    key = r.get("uuid") or "at-%s" % r.get("timestamp")
    at = wc.parse_ts(r.get("timestamp"))
    cut = wc.cut_of(records)
    if cut:
        return {"kind": "limit", "at": cut["at"], "key": cut["id"], "step": None, "text": cut["text"],
                "reset": cut["reset"], "rate": cut.get("kind")}
    err = str(rec.get("error") or "")
    err_at = wc.epoch(rec.get("errorAt"))
    if err and wc.LIMIT.search(err) and err_at and (not at or err_at >= at):
        return {"kind": "limit", "at": err_at, "key": "%s|%s" % (key, rec.get("errorAt")), "step": None, "text": err,
                "reset": wc.parse_reset(err, err_at), "rate": None}
    if not at:
        return None
    if r.get("type") == "user":
        results = [c for c in _content(r) if isinstance(c, dict) and c.get("type") == "tool_result"]
        if not results:
            return None                           # a person's words: queued, answered later, or the owner's stop
        name = tool_name(records, results[-1].get("tool_use_id")) or "a tool"
        return {"kind": "killed", "at": at, "key": key, "step": "after the answer of %s" % name, "text": "",
                "reset": None, "rate": None}
    if r.get("type") == "assistant":
        calls = [c for c in _content(r) if isinstance(c, dict) and c.get("type") == "tool_use"]
        if calls and not r.get("isApiErrorMessage"):
            return {"kind": "killed", "at": at, "key": key, "step": "in its call to %s" % (calls[-1].get("name") or "a tool"),
                    "text": "", "reset": None, "rate": None}
    return None


EXITED = re.compile(r"process exited with code \d+", re.I)


INTERRUPTED = "[Request interrupted"
OFFICE_STOPS = {"hung": ("its turn had no step for too long", "התור שלו לא זז זמן רב מדי"),
                "question": ("it waited on a question nobody answered", "הוא חיכה לשאלה שאיש לא ענה עליה"),
                "yield": ("it gave its place to another turn", "הוא פינה את מקומו לתור אחר")}
PRESS_S = 5              # the app writes its line within this of the press (its clock is the door's: one machine)


def read_cancels(path):
    """{session: [(by, pressed, answered)]} — the office's own stops that were pressed, or may have been (cancels.jsonl,
    written by server.mjs pressStop); its older half too."""
    out = {}
    for p in (path + ".1", path):
        try:
            with open(p, encoding="utf-8") as fh:
                lines = fh.readlines()
        except OSError:
            continue
        for line in lines:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if not isinstance(j, dict) or j.get("by") not in OFFICE_STOPS or j.get("cancelled") is False:
                continue
            began, at = wc.parse_ts(j.get("began")), wc.parse_ts(j.get("at"))
            if began and at:
                out.setdefault(str(j.get("session")), []).append((j["by"], began, at))
    return out


def office_stop(records, cancels):
    """The stop of a transcript that ends on an interruption the office pressed, or None (a person's, or not known)."""
    r, _ = wc.last_line(records)
    if not r or r.get("type") != "user" or not wc.text_of(r).strip().startswith(INTERRUPTED):
        return None
    at = wc.parse_ts(r.get("timestamp"))
    slack = dt.timedelta(seconds=PRESS_S)
    for by, began, end in cancels or []:
        if at and began - slack <= at <= end + slack:
            return {"kind": "stopped", "at": at, "key": r.get("uuid") or "at-%s" % r.get("timestamp"), "step": by,
                    "text": "", "reset": None, "rate": None}
    return None


def exited(records, rec):
    """The app recorded its `claude` process's end («Claude Code process exited with code 137») after the transcript's
    last line: no turn runs, whatever the process's leftover «busy» file still says (DGO-3646)."""
    rec = rec if isinstance(rec, dict) else {}
    err_at = wc.epoch(rec.get("errorAt"))
    if not err_at or not EXITED.search(str(rec.get("error") or "")):
        return False
    r, _ = wc.last_line(records)
    at = wc.parse_ts(r.get("timestamp")) if r else None
    return not at or err_at >= at


def wakes(s):
    """A cut of the 5-hour window in the signed-in account: wake-cut wakes it by itself after its reset (DGO-2887)."""
    return (s["kind"] == "limit" and s.get("signed_in") and bool(s.get("reset"))
            and (s.get("rate") == "five_hour" or "session limit" in (s.get("text") or "").lower()))


def why_he(s):
    """Why it stopped, in the office's language (an item's line: DGO-3486)."""
    if s["kind"] == "limit":
        reset = " (מתאפסת ב-%s)" % ts(s["reset"]) if s.get("reset") else ""
        woke = "; ‏wake-cut יעיר אותו לבד אחרי האיפוס" if wakes(s) else ""
        return "מגבלת השימוש של חשבון Claude%s — «%s»%s" % (reset, (s.get("text") or "").strip()[:120], woke)
    if s["kind"] == "stopped":
        return "הלשכה עצרה אותו באמצע העבודה, כי %s" % OFFICE_STOPS[s["step"]][1]
    step = {"after": "אחרי התשובה של", "in": "באמצע הקריאה ל-"}
    w = s.get("step") or ""
    where_ = ("%s %s" % (step["after"], w.split()[-1])) if w.startswith("after") else ("%s%s" % (step["in"], w.split()[-1]))
    return "נהרג באמצע צעד, %s (היישום הופעל מחדש או שהתהליך שלו מת)" % where_


def why_en(s):
    if s["kind"] == "limit":
        return "the account's usage limit: «%s»%s" % ((s.get("text") or "").strip()[:120],
                                                     ", resets %s" % ts(s["reset"]) if s.get("reset") else "")
    if s["kind"] == "stopped":
        return "stopped by the office mid-work: %s" % OFFICE_STOPS[s["step"]][0]
    return "killed mid-turn, %s (the app restarted, or its process died)" % s.get("step")


# ── the office's side: the app's files, the adapter, the log ────────────────────────────────────────────────────────
def where():
    state = os.environ.get("BINA_CLAUDE_STATE", "/data/bina-claude")
    return {"desk": os.environ.get("BINA_CLAUDE_DESKTOP_HOME", "/data/desktop"), "state": state,
            "token": os.environ.get("AGENT_TOKEN_FILE", f"{state}/api-token"),
            "adapter": f"http://127.0.0.1:{os.environ.get('BINA_CLAUDE_ADAPTER_PORT', '3091')}",
            "log": os.path.join(state, "stops.log"), "snap": os.path.join(state, "stopped.json"),
            "cancels": os.path.join(state, "cancels.jsonl")}


def call(w, method, path, body=None, timeout=60):
    return wc.call(w, method, path, body, timeout)


def every_record(desk, since=0):
    """Every account's session records changed since `since` (epoch s): [(account, record)] — one being written is read
    next time. Measured on the HP 2026-12-18: 755 records, 59 MB; 349 of them (12 MB) changed in a week."""
    out = []
    for f in glob.glob(os.path.join(desk, ".config/Claude/claude-code-sessions/*/*/local_*.json")):
        try:
            if os.path.getmtime(f) < since:
                continue
            with open(f, encoding="utf-8") as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("sessionId"):
            out.append((f.split("claude-code-sessions/")[1].split("/")[0], rec))
    return out


def first_words(path, most=1 << 20):
    """Its person's first words (the brief), the app's reminders out — read from the transcript's head."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(most)
    except OSError:
        return ""
    for line in head.split(b"\n"):
        if b'"user"' not in line or b'"tool_result"' in line:    # a cheap look first; the parse decides
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("type") != "user" or r.get("isMeta") or r.get("isSidechain"):
            continue
        words = REMINDER.sub(" ", wc.text_of(r)).strip()
        if words:
            return words
    return ""


def quiet(path, now):
    """No write to the transcript, nor to its subagents', in QUIET_S."""
    try:
        latest = os.path.getmtime(path)
    except OSError:
        return False
    for f in glob.glob(os.path.join(path[:-len(".jsonl")], "subagents", "*.jsonl")):
        try:
            latest = max(latest, os.path.getmtime(f))
        except OSError:
            pass
    return now - latest >= QUIET_S


def door(w):
    """The door's sessions of the signed-in account, by id (archived ones too), or None when it cannot say."""
    try:
        _, listed = call(w, "GET", "/v1/sessions?all=1", timeout=30)
    except (OSError, ValueError):
        return None
    rows = listed.get("sessions") if isinstance(listed, dict) else None
    return {str(s.get("id")): s for s in rows or [] if isinstance(s, dict) and s.get("id")} if rows is not None else None


def gather(w, now):
    """The stops of every account's sessions, newest first. → (stops, door answered)"""
    listed = door(w)
    if listed is None:                            # which account is signed in, and what runs in it: nobody can say
        return [], False
    transcripts = {k: v[0] for k, v in wc.index(os.path.join(w["desk"], ".claude/projects"), 1, ".jsonl").items()}
    recs = every_record(w["desk"], now - DAYS * 86400)
    listing = {acct for acct, rec in recs if rec["sessionId"] in listed}
    # the account signed in is the one whose sessions the door lists; signed out, the door lists every account's
    # (home-folder.mjs reads them all), and then none is the signed-in one (the second reader)
    signed = listing if len(listing) == 1 else set()
    cancels = read_cancels(w["cancels"]) if w.get("cancels") else {}
    out = []
    for acct, rec in recs:
        try:
            pressed = cancels.get(rec["sessionId"])
            if rec.get("isArchived") or rec.get("scheduledTaskId") or (rec.get("interruptedAwaitingPerson") and not pressed):
                continue
            tr = transcripts.get(str(rec.get("cliSessionId") or ""))
            if not tr or now - os.path.getmtime(tr) > DAYS * 86400 or not quiet(tr, now):
                continue
            sid = rec["sessionId"]
            here = acct in signed
            row = listed.get(sid)
            if row is None and acct in listing:
                continue                          # the door could not say, or its list missed it: next round
            if row and (row.get("queue") or row.get("archived")):
                continue
            records = wc.tail_records(tr)
            # in a turn, unless its process is gone: a `claude` killed while the app ran on keeps its «busy» file, and the
            # door said running for minutes after the app recorded «exited with code 137» (2026-12-18). The door says so
            # (process_gone, from the desktop's /proc), or the app's own record does — read here every round, while a
            # door reads a fix only at its restart, which waits for a quiet cycle (DGO-3646)
            if row and (row.get("running") or row.get("waiting_for")) and not (row.get("process_gone") or
                                                                               exited(records, rec)):
                continue
            s = office_stop(records, pressed)
            if not s and not rec.get("interruptedAwaitingPerson"):
                s = stop_of(records, rec)
            if not s or now - s["at"].timestamp() > DAYS * 86400:
                continue
            title = str(rec.get("title") or "")
            first = first_words(tr)
            out.append(dict(s, session=sid, cli=rec.get("cliSessionId"), account=acct, signed_in=here, title=title,
                            item=item_of(title) or item_of(first, 2), transcript=tr, first=first,
                            id="%s:%s" % (rec.get("cliSessionId"), s["key"])))
        except Exception as e:                    # one odd record never stops a round: said, and skipped
            print("stops: %s cannot be read (%s: %s) — skipped" % (rec.get("sessionId"), type(e).__name__, e),
                  file=sys.stderr)
    out.sort(key=lambda s: s["at"], reverse=True)
    return out, listed is not None


def read_log(path):
    """{stop id: {op: line}} and when the office first watched (the first line's time, or None)."""
    ops, first = {}, None
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(j, dict):
                    continue
                first = first or wc.parse_ts(j.get("at"))
                if j.get("stop"):
                    o = ops.setdefault(j["stop"], {})
                    o[j.get("op")] = j
                    o["_last"] = j.get("op")
    except FileNotFoundError:
        pass
    return ops, first


def note(w, op, s=None, **kw):
    os.makedirs(w["state"], exist_ok=True)
    line = {"at": dt.datetime.now(UTC).isoformat(timespec="seconds"), "op": op}
    if s:
        line.update(stop=s["id"], session=s["session"], cli=s["cli"], item=s.get("item"), kind=s["kind"])
    line.update(kw)
    with open(w["log"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def status_of(s, ops, first):
    o = ops.get(s["id"]) or {}
    if "resumed" in o:
        return "resumed", o["resumed"].get("new")
    if o.get("_last") == "resuming":              # a resume that died mid-POST may have started: never a second one
        return "resumed", "?"
    if "dismissed" in o:
        return "dismissed", None
    if "wrote" in o or o.get("_last") == "writing":   # a round killed mid-comment may have written it: never twice
        return "written", None
    if (o.get("write-failed") or {}).get("n", 0) >= WRITE_TRIES:
        return "unwritable", None
    if first and s["at"] < first:
        return "before", None
    return "new", None


def short(sid):
    return str(sid or "")[:8]


def resume_cmd(s):
    return "./dgo bina-claude resume %s" % short(s["cli"])


def item_line(s):
    """The line on its item, in the DGO's language."""
    if language() != "he":
        acct = "" if s["signed_in"] else " (on the Claude account before this one, %s)" % short(s["account"])
        woke = "; wake-cut wakes it by itself after the reset" if wakes(s) else ""
        return ("The session %s «%s»%s stopped at %s: %s%s.\nIts transcript: %s (~/.claude/projects/…/%s.jsonl), which "
                "stays on the disk after a change of account too.\nTo go on in the account signed in now, from the "
                "transcript: %s\n(stops.py, DGO-3646)"
                % (s["session"], s["title"][:80], acct, ts(s["at"]), why_en(s), woke, s["cli"], s["cli"], resume_cmd(s)))
    acct = "" if s["signed_in"] else " (בחשבון Claude הקודם, %s)" % short(s["account"])
    return ("הסשן %s «%s»%s נעצר ב-%s: %s.\nהתמליל: %s (‎~/.claude/projects/…/%s.jsonl), והוא נשאר בדיסק גם אחרי החלפת "
            "חשבון.\nלהמשך בחשבון המחובר עכשיו, מתוך התמליל: %s\n(stops.py, ‏DGO-3646)"
            % (s["session"], s["title"][:80], acct, ts(s["at"]), why_he(s), s["cli"], s["cli"], resume_cmd(s)))


def resumed_line(s, sid, queued):
    """The line on its item once it was resumed, in the DGO's language."""
    if language() != "he":
        return ("The session %s, which stopped at %s, went on in the account signed in now as the session %s%s, from the "
                "transcript %s. (stops.py, DGO-3646)"
                % (s["session"], ts(s["at"]), sid, " (it waits in Claude's line)" if queued else "", s["cli"]))
    return ("הסשן %s שנעצר ב-%s הומשך בחשבון המחובר עכשיו כסשן %s%s, מתוך התמליל %s. (stops.py, ‏DGO-3646)"
            % (s["session"], ts(s["at"]), sid, " (ממתין בתור של Claude)" if queued else "", s["cli"]))


def comment(item, text, timeout=90):
    """One comment on an item through the office's own verb → (ok, what it said)."""
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(text)
        path = fh.name
    try:
        p = subprocess.run([os.path.join(office(), "dgo"), "project-pln", "tasks", "comment", item, "--comment",
                            "@" + path], cwd=office(), capture_output=True, text=True, timeout=timeout)
        said = (p.stdout + p.stderr).strip().splitlines()
        # 0 is taken: posted, or kept in the verb's outbox, which sends it once Plane answers — waiting for «commented»
        # would queue the same line once a round (the second reader)
        return p.returncode == 0, (said[-1] if said else "")[:200]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, type(e).__name__
    finally:
        os.unlink(path)


def snapshot(w, stops, now):
    """What the adapter reads: the stops of now, by app session id. A cut wake-cut wakes by itself is left out: its
    session still carries its work, and a promise of it ended at the hour would hand its request to a second worker
    before the waker's (the second reader)."""
    data = {"at": dt.datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds"),
            "stopped": {s["session"]: {"kind": s["kind"], "at": s["at"].isoformat(timespec="seconds"), "why": why_en(s),
                                       "cli": s["cli"], "item": s.get("item"), "signed_in": s["signed_in"]}
                        for s in stops if not wakes(s)}}
    tmp = w["snap"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, w["snap"])


def row(s, ops, first):
    st, new = status_of(s, ops, first)
    return {"id": s["id"], "session": s["session"], "cli": s["cli"], "title": s["title"], "item": s.get("item"),
            "account": s["account"], "signed_in": s["signed_in"], "kind": s["kind"], "at": s["at"].isoformat(timespec="seconds"),
            "why": why_en(s), "why_he": why_he(s), "reset": s["reset"].isoformat(timespec="seconds") if s.get("reset") else None,
            "transcript": s["transcript"], "status": st, "resumed_as": new, "resume": resume_cmd(s)}


def do_round(a, w):
    now = time.time()
    stops, answered = gather(w, now)
    ops, first = read_log(w["log"])
    if not answered:
        print("stops: the door could not be asked — the signed-in account's sessions are left for the next round",
              file=sys.stderr)
    wrote = failed = 0
    if a.apply and answered:                      # a door that did not answer leaves the last snapshot as it was
        if first is None:                         # the office starts watching now: what stopped before is not written
            note(w, "start")
            ops, first = read_log(w["log"])
        snapshot(w, stops, now)
        began = time.monotonic()
        for s in stops:
            if status_of(s, ops, first)[0] != "new" or not s.get("item"):
                continue
            # the adapter kills a round at 10 minutes: no write starts that could still be under way then
            if wrote + failed >= MAX_WRITES or time.monotonic() - began > ROUND_S:
                break
            note(w, "writing", s)                 # first: a round killed mid-comment never writes it again
            ok, said = comment(s["item"], item_line(s), timeout=WRITE_S)
            n = ((ops.get(s["id"]) or {}).get("write-failed") or {}).get("n", 0) + 1
            note(w, "wrote", s, said=said) if ok else note(w, "write-failed", s, said=said, n=n)
            wrote, failed = wrote + ok, failed + (not ok)
            print("stops: %s %s on %s — %s%s" % (short(s["session"][6:]), s["kind"], s["item"],
                                                "written" if ok else "NOT written", "" if ok else " (%s)" % said))
    if a.json:
        print(json.dumps({"stops": [row(s, ops, first) for s in stops], "wrote": wrote, "failed": failed,
                          "door": answered}, ensure_ascii=False, indent=1))
    elif not a.quiet:
        print("stops: %d stopped session(s); %d line(s) written%s" % (len(stops), wrote,
                                                                     "" if a.apply else " (a dry run: --apply writes)"))
    return 2 if failed else 0


def do_list(a, w):
    now = time.time()
    stops, answered = gather(w, now)
    ops, first = read_log(w["log"])
    rows = [row(s, ops, first) for s in stops]
    if not a.all:
        rows = [r for r in rows if r["status"] not in ("resumed", "dismissed")]
    if a.json:
        print(json.dumps({"stopped": rows, "door": answered}, ensure_ascii=False, indent=1))
        return 0
    if not rows:
        print("אין סשנים שנעצרו" if answered else "אין סשנים שנעצרו (הדלת לא ענתה: סשנים של החשבון המחובר לא נבדקו)")
        return 0
    print("נעצרו — %d סשנים (‎./dgo bina-claude resume <id>‎ ממשיך בחשבון המחובר עכשיו):" % len(rows))
    for r in rows:
        acct = "" if r["signed_in"] else "  [חשבון קודם %s]" % short(r["account"])
        st = {"resumed": "  → הומשך כ-%s" % r["resumed_as"], "dismissed": "  (סומן כמטופל)",
              "written": "  ✓ נכתב על הפריט", "unwritable": "  (הפריט סירב לשורה)", "before": "", "new": ""}[r["status"]]
        print("  %s  %s  %s  %s  «%s»%s%s\n      %s" % (short(r["cli"]), ts(wc.parse_ts(r["at"])), r["item"] or "—",
                                                    {"limit": "מגבלה", "stopped": "נעצר"}.get(r["kind"], "נהרג"), r["title"][:60], acct,
                                                    st, r["why"]))
    return 0


def find(stops, want):
    want = want.strip().lower()
    return [s for s in stops if want and any(str(x or "").lower().startswith(want) for x in (s["cli"], s["session"], s["id"]))]


def tail_words(records, n=3, most=700):
    """Its last words (Claude's text) and its last steps (tool calls), newest last."""
    words, steps = [], []
    for r in records:
        if not isinstance(r, dict) or r.get("type") != "assistant" or r.get("isSidechain"):
            continue
        for c in _content(r):
            if not isinstance(c, dict):
                continue
            if c.get("type") == "text" and (c.get("text") or "").strip():
                words.append(c["text"].strip()[:most])
            elif c.get("type") == "tool_use":
                inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                what = inp.get("command") or inp.get("file_path") or inp.get("description") or inp.get("pattern") or ""
                steps.append("%s %s" % (c.get("name"), " ".join(str(what).split())[:160]))
    return words[-n:], steps[-8:]


def brief(s):
    words, steps = tail_words(wc.tail_records(s["transcript"]))
    path = "~/.claude/projects/%s/%s.jsonl" % (os.path.basename(os.path.dirname(s["transcript"])), s["cli"])
    item = s.get("item")
    head = ("%s — resume of the Claude session «%s» (%s), which stopped %s: %s."
            % (item or "No item named", s["title"][:80], s["session"], ts(s["at"]), why_en(s)))
    lines = [head, "",
             "Its transcript is %s%s; it stays on disk after an account switch. Continue its work in this account:"
             % (path, "" if s["signed_in"] else " (the previous Claude account %s)" % short(s["account"]))]
    if item:
        lines.append("1. Read the item: ./dgo project-pln tasks show %s --body --comments — what was done since may be "
                     "there." % item)
    lines += ["%d. Read the end of the transcript and check what already landed (git log, the checkout, the item) before "
              "you redo anything." % (2 if item else 1),
              "%d. Carry the work on from where it stopped, by the office's rules (AGENTS.md), and write what you did on "
              "its item." % (3 if item else 2), ""]
    tail = []
    if steps:
        tail += ["Its last steps:"] + ["- " + x for x in steps]
    if words:
        tail += ["", "Its last words:"] + ["> " + " ".join(x.split()) for x in words]
    first = " ".join((s.get("first") or "").split())
    budget = BRIEF_MOST - len("\n".join(lines + tail)) - 40
    if first and budget > 200:
        lines += ["Its first message (its brief):", "> " + (first if len(first) <= budget else first[:budget] + " …"), ""]
    return "\n".join(lines + tail)[:BRIEF_MOST]


def out_until(stops, now):
    """When the signed-in account takes a turn again: the latest reset still ahead of its account-wide cuts (wake-cut's
    WIDE kinds, read as wake-cut reads them: a reset nobody can read holds nothing) — 0 when it is not out."""
    ahead = [s["reset"].timestamp() for s in stops if s["kind"] == "limit" and s["signed_in"]
             and s.get("rate") in wc.WIDE and s.get("reset") and s["reset"].timestamp() > now]
    return max(ahead) if ahead else 0


def do_resume(a, w):
    def out(rc, **kw):
        if a.json:
            print(json.dumps(kw, ensure_ascii=False))
        else:
            print(kw.get("said") or kw.get("why"))
        return rc
    os.makedirs(w["state"], exist_ok=True)
    with open(os.path.join(w["state"], "stops.lock"), "w") as lock:
        # one at a time, and never beside a round: a second click while the first still starts its session would start
        # another (the second reader)
        give_up = time.monotonic() + LOCK_S
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > give_up:
                    return out(1, ok=False, code="busy", why="stops: a round or another resume runs — try again shortly")
                time.sleep(1)
        return resume_locked(a, w, out)


def resume_locked(a, w, out):
    now = time.time()
    stops, answered = gather(w, now)
    ops, first = read_log(w["log"])
    got = find(stops, a.id)
    if not got:
        return out(4, ok=False, code="not-stopped", why="stops: %s is no session that stopped mid-work%s" %
                   (a.id, "" if answered else " (the door did not answer: the signed-in account's were not read)"))
    if len(got) > 1:
        return out(2, ok=False, code="ambiguous", why="stops: %s names %d stops — give more of its id" % (a.id, len(got)))
    s = got[0]
    st, new = status_of(s, ops, first)
    if st == "resumed" and not a.again:
        return out(3, ok=False, code="resumed", session=new, why="stops: already resumed as %s (--again to resume it "
                                                                "once more)" % new)
    # out: another session's account-wide cut still ahead, or this one's own — its reset ahead, or unreadable and the
    # cut less than a day old
    out_ = out_until(stops, now)
    own = s["kind"] == "limit" and s["signed_in"] and (
        s["reset"].timestamp() > now if s.get("reset") else now - s["at"].timestamp() < 86400)
    if out_ or own:
        when = ts(dt.datetime.fromtimestamp(max(out_, s["reset"].timestamp() if s.get("reset") else 0), UTC)) \
            if out_ or s.get("reset") else "at a time its words do not say"
        return out(3, ok=False, code="account-out", why="stops: the account signed in now is out — its limit resets "
                   "%s; a resume now would be cut at once" % when)
    text = brief(s)
    if a.dry_run:
        return out(0, ok=True, code="dry-run", said=text)
    note(w, "resuming", s)                        # first: a resume that dies mid-POST is never sent twice
    try:
        status, body = call(w, "POST", "/v1/sessions", {"text": text}, timeout=POST_S)
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read() or b"{}")
        except ValueError:
            j = {}
        code = str(j.get("code") or e.code)
        if code in wc.UNSENT:                     # the door took nothing: it may be resumed again
            note(w, "resume-refused", s, code=code)
        return out(1, ok=False, code=code, why="stops: the door refused the new session: %s" % (j.get("error") or e.code))
    except urllib.error.URLError as e:
        if isinstance(e.reason, ConnectionRefusedError):
            note(w, "resume-refused", s, code="refused")
            return out(1, ok=False, code="no-door", why="stops: the door refused the connection — nothing started")
        return out(1, ok=False, code="maybe", why="stops: no answer from the door (%s) — a session may have started; "
                   "`./dgo azaria --app bina-claude list` shows it, and --again resumes it once more" % type(e.reason).__name__)
    except (OSError, ValueError) as e:
        return out(1, ok=False, code="maybe", why="stops: no answer from the door (%s) — a session may have started; "
                   "`./dgo azaria --app bina-claude list` shows it, and --again resumes it once more" % type(e).__name__)
    sid = str((body or {}).get("id") or "")
    note(w, "resumed", s, new=sid, queued=bool((body or {}).get("queued")))
    if s.get("item"):
        comment(s["item"], resumed_line(s, sid, bool((body or {}).get("queued"))), timeout=WRITE_S)
    return out(0, ok=True, code="queued" if (body or {}).get("queued") else "started", session=sid, stop=s["id"],
               item=s.get("item"), said="stops: resumed %s as %s%s" % (short(s["cli"]), sid,
                                                                     " (waits in Claude's line)" if (body or {}).get("queued") else ""))


def do_dismiss(a, w):
    stops, _ = gather(w, time.time())
    got = find(stops, a.dismiss)
    if len(got) != 1:
        print("stops: %s names %d stops" % (a.dismiss, len(got)))
        return 4 if not got else 2
    note(w, "dismissed", got[0])
    print("stops: %s is not offered again" % short(got[0]["cli"]))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stops", description="the Claude sessions that stopped mid-work, and their resume")
    sub = ap.add_subparsers(dest="verb")
    ls = sub.add_parser("list", help="the stopped sessions («נעצרו»)")
    ls.add_argument("--all", action="store_true", help="the resumed and dismissed ones too")
    ls.add_argument("--json", action="store_true")
    ls.add_argument("--dismiss", metavar="ID", help="taken care of another way: never offered again")
    rs = sub.add_parser("resume", help="continue one in the account signed in now, from its transcript")
    rs.add_argument("id")
    rs.add_argument("--again", action="store_true", help="resume a stop that was resumed already")
    rs.add_argument("--dry-run", action="store_true", help="print the first message, start nothing")
    rs.add_argument("--json", action="store_true")
    rd = sub.add_parser("round", help="what the adapter runs: a line on each new stop's item")
    rd.add_argument("--apply", action="store_true")
    rd.add_argument("--json", action="store_true")
    rd.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv if argv is not None else (sys.argv[1:] or ["list"]))
    w = where()
    if a.verb == "resume":
        return do_resume(a, w)
    if a.verb == "list":
        return do_dismiss(a, w) if a.dismiss else do_list(a, w)
    if not a.apply:
        return do_round(a, w)
    os.makedirs(w["state"], exist_ok=True)
    with open(os.path.join(w["state"], "stops.lock"), "w") as lock:
        try:                                      # one round at a time: two would write the same line twice
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("stops: another round runs — nothing done")
            return 0
        return do_round(a, w)


if __name__ == "__main__":
    sys.exit(main())
