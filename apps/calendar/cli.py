"""calendar's CLI — `dgo calendar <verb> …` (hooks/cli runs this file inside the app's container, on its loopback).

  today · week · list [from] [to] [--calendar ID]
                                 what happens: today, the next seven days, or between two days
  show <id>                      one entry: when, its next times, and what each of its wakes came to
  add <title…> --at <time> [--until <time>] [--all-day] [--repeat <rule>] [--calendar ID] [--place …] [--link …]
      [--notes … | --notes-file -] [--azaria | --claude | --run | --remind] [--brief … | --brief-file -] [--before MIN]
      [--model provider/model[@effort]]
                                 a new entry. <time> is the wall clock: 2026-12-25T15:30, «15:30» (today, or tomorrow
                                 when it passed), «tomorrow 08:00»; --all-day takes a day.
                                 --azaria: at its time Azaria's session opens with --brief (else the notes, else the
                                 title) and what it answers is kept on the entry; --claude: the same, on Claude
                                 Desktop; --run: the DGO's own run (the Shabbat protocol) is asked for; --remind: a
                                 notice; --before 30: half an hour earlier; --model: the one the session opens on
                                 (`dgo azaria models` lists them), else the DGO's own
                                 <rule>: daily · weekly · weekdays (Sunday–Thursday) · monthly · yearly · shabbat
                                 (from candle lighting), or FREQ=WEEKLY;BYDAY=SU,WE;UNTIL=2027-03-01
  change <id> [the same options] [--title …] [--no-wake]
  cancel <id> [--on <occurrence>]  the entry — or, of one that repeats, that one time (`show` names them)
  wake <id>                      wake it now, beside its own times
  wakes [N]                      the last N wakes (20), of every entry
  calendars                      the calendars: the DGO's, Azaria's, and those the apps feed
  calendar <id> [--he …] [--en …] [--colour accent|olive|sky|lime|violet] [--drop]
  connect [name…] < address      a calendar of an account elsewhere (Google's «Secret address in iCal format», Outlook's
                                 or iCloud's published link), read every quarter of an hour; the address is read from
                                 stdin and kept in the vault. `calendar <id> --drop` disconnects it
  feed <calendar> < file.json    an app's whole calendar: {he, en, colour, events: [{key, title, start, end, …}]}
  state                          the clock: when it last looked, what waits, what is running

Every verb takes --json: the API's answer as it is, nothing else on stdout. Exit 0 done · 1 refused · 2 a wrong call.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("CALENDAR_API", "http://127.0.0.1:8968")
RULES = {"daily": "FREQ=DAILY", "weekly": "FREQ=WEEKLY", "weekdays": "FREQ=WEEKLY;BYDAY=SU,MO,TU,WE,TH",
         "monthly": "FREQ=MONTHLY", "yearly": "FREQ=YEARLY", "shabbat": "FREQ=SHABBAT"}
TAKES = ("--at", "--until", "--repeat", "--calendar", "--place", "--link", "--notes", "--notes-file", "--brief", "--brief-file",
         "--before", "--model", "--title", "--on", "--he", "--en", "--colour", "--by")
FLAGS = ("--all-day", "--azaria", "--claude", "--run", "--remind", "--no-wake", "--drop", "--json")
WHO = {"azaria": "Azaria", "claude": "Claude Desktop", "run": "the DGO's run", "remind": "a notice"}


class Usage(Exception):
    pass


def call(method: str, path: str, body=None):
    req = urllib.request.Request(API + path, method=method, headers={"content-type": "application/json",
                                                                     "x-calendar-by": os.environ.get("CALENDAR_BY", "cli")},
                                 data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=330) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read())
        except ValueError:
            said = {}
        raise ValueError(str(said.get("detail") or f"HTTP {e.code}")) from e


def split(argv: list[str]) -> tuple[list[str], dict]:
    words, opts, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        name, eq, v = a.partition("=")
        if name in TAKES:
            if not eq:
                i += 1
                if i >= len(argv):
                    raise Usage(f"{name} takes a value")
                v = argv[i]
            opts[name[2:]] = v
        elif a in FLAGS:
            opts[a[2:]] = True
        elif a.startswith("--"):
            raise Usage(f"no option {a}")
        else:
            words.append(a)
        i += 1
    return words, opts


def clock(text: str, all_day: bool, at: dt.datetime | None = None) -> str:
    """A time as a person writes it → the wall clock's `YYYY-MM-DDTHH:MM` (or the day)."""
    at = at or dt.datetime.now()
    s = " ".join(str(text).split()).replace(" T", "T")
    day, m = None, re.fullmatch(r"(?:(today|tomorrow|\d{4}-\d\d-\d\d)[ T]?)?(\d{1,2}:\d\d)?", s)
    if not m or not (m[1] or m[2]):
        raise Usage(f"«{text}» is not a time: 2026-12-25T15:30, 15:30, tomorrow 08:00")
    if m[1]:
        day = {"today": at.date(), "tomorrow": at.date() + dt.timedelta(days=1)}.get(m[1]) or dt.date.fromisoformat(m[1])
    if all_day:
        if m[2] or not day:
            raise Usage("an all-day entry takes a day")
        return day.isoformat()
    if not m[2]:
        raise Usage(f"«{text}» has no hour (or say --all-day)")
    t = dt.time.fromisoformat(m[2].zfill(5))
    if day is None:
        day = at.date() if dt.datetime.combine(at.date(), t) > at else at.date() + dt.timedelta(days=1)
    return dt.datetime.combine(day, t).isoformat(timespec="minutes")


def text_of(o: dict, name: str):
    if f"{name}-file" in o:
        if o[f"{name}-file"] != "-":
            raise Usage(f"--{name}-file reads stdin: --{name}-file - < file (the CLI runs inside the app's container)")
        return sys.stdin.read()
    return o.get(name)


def entry(o: dict, words: list[str], old: dict | None) -> dict:
    """The options → the entry's fields that were named."""
    b, all_day = {}, bool(o.get("all-day") or (old or {}).get("all_day"))
    if words or o.get("title"):
        b["title"] = o.get("title") or " ".join(words)
    if o.get("all-day"):
        b["all_day"] = True
    if "at" in o:
        b["start"] = clock(o["at"], all_day)
    if "until" in o:
        start = b.get("start") or (old or {}).get("start") or ""
        until = o["until"]
        if re.fullmatch(r"\d{1,2}:\d\d", until) and start:              # «--until 16:00» is that day's
            until = f"{start[:10]}T{until.zfill(5)}"
        b["end"] = clock(until, all_day)
    if "repeat" in o:
        b["repeat"] = RULES.get(o["repeat"].lower(), "" if o["repeat"].lower() in ("no", "none", "once") else o["repeat"])
    for k in ("calendar", "place", "link"):
        if k in o:
            b[k] = o[k]
    if "notes-file" in o and "brief-file" in o:
        raise Usage("one text from stdin: --notes-file or --brief-file")
    notes = text_of(o, "notes")
    if notes is not None:
        b["notes"] = notes
    who = [w for w in WHO if o.get(w)]
    if len(who) > 1:
        raise Usage("one of --azaria, --claude, --run, --remind")
    was = (old or {}).get("wake")
    if o.get("no-wake"):
        b["wake"] = None
    elif who or ((o.get("brief") is not None or "brief-file" in o or "before" in o or "model" in o) and was):
        if "before" in o and not o["before"].isdigit():
            raise Usage("--before is minutes")
        said, was_who = text_of(o, "brief"), (was or {}).get("who")
        brief = said if said is not None else (was or {}).get("brief", "")
        b["wake"] = {"who": who[0] if who else was["who"], "brief": brief,
                     "before": int(o["before"]) if "before" in o else (was or {}).get("before", 0),
                     "model": o["model"] if "model" in o else (was or {}).get("model", "") if not who or who[0] == was_who else ""}
    elif "brief" in o or "brief-file" in o or "before" in o or "model" in o:
        raise Usage("--brief, --before and --model go with --azaria, --claude, --run or --remind")
    return b


def line(e: dict) -> str:
    s, end = dt.datetime.fromisoformat(e["start"]), dt.datetime.fromisoformat(e["end"])
    when = "all day    " if e["all_day"] else f"{s:%H:%M}–{end:%H:%M}" + ("" if s.date() == end.date() else f" ({end:%d.%m})")
    w = e.get("wake")
    title = e["title"] or ("Shabbat" if e["calendar"] == "shabbat" else "")
    return "  ".join(x for x in (f"{s:%a %d.%m}", when, title, f"[{e['calendar']}]", "↻" if e["repeat"] else "",
                                 f"→ {WHO[w['who']]}" + (f" ({w['state']})" if w.get("state") else "") if w else "",
                                 e["id"] if e["id"] != "shabbat" else "") if x)


def wakes(rows: list[dict]) -> str:
    return "\n".join(f"  {w['due']}  {w['state']:<8} {WHO.get(w['who'], w['who'])}  {w['title']}"
                     + (f"  {w['session']}" if w["session"] else "")
                     + (f"\n      {' '.join(w['said'].split())[:300]}" if w["said"] else "") for w in rows) or "  none yet"


def show(e: dict) -> str:
    out = [f"{e['title']}  ({e['id']}, {e['calendar']})", f"  {e['start']} → {e['end']}  {e['tz']}"
           + (f"  {e['repeat']}" if e["repeat"] else "")]
    out += [f"  {k}: {e[k]}" for k in ("place", "link", "notes") if e[k]]
    if e["wake"]:
        out.append(f"  wakes {WHO[e['wake']['who']]}" + (f", {e['wake']['before']} min before" if e["wake"]["before"] else "")
                   + (f", on {e['wake']['model']}" if e["wake"].get("model") else "")
                   + (f": {e['wake']['brief']}" if e["wake"]["brief"] else ""))
        out.append(f"  wakes next at: {e['wakes_at']}" if e["wakes_at"] else "  WAKES NOBODY: that moment has passed")
    out.append("  next: " + (", ".join(n["occ"] for n in e["next"]) or "never again"))
    return "\n".join(out + (["  wakes:", wakes(e["wakes"])] if e["wakes"] else []))


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(__doc__.strip())
        return 0
    words, o = split(argv)
    verb, args = (words[0] if words else ""), words[1:]
    q = urllib.parse.quote
    today = dt.date.today()

    def one(what="an entry's id"):
        if len(args) != 1:
            raise Usage(f"{verb} takes {what}")
        return q(args[0], safe="")

    if verb in ("today", "week", "list"):
        a = (args + ["", ""])[:2] if verb == "list" else ["", ""]
        lo = a[0] or today.isoformat()
        days = 1 if verb == "today" else 7
        hi = (dt.date.fromisoformat(a[1]) + dt.timedelta(days=1) if a[1] else dt.date.fromisoformat(lo[:10]) + dt.timedelta(days=days)).isoformat()
        got = call("GET", "/api/events?" + urllib.parse.urlencode({"from": lo, "to": hi, "calendar": o.get("calendar", "")}))
        say = "\n".join(line(e) for e in got["data"]) or "nothing"
    elif verb == "show":
        got = call("GET", f"/api/event/{one()}")
        say = show(got["data"])
    elif verb == "add":
        if not args and not o.get("title"):
            raise Usage("add takes a title")
        if "at" not in o:
            raise Usage("add takes --at <time>")
        got = call("POST", "/api/event", entry(o, args, None))
        say = show(got["data"])
    elif verb == "change":
        eid = one()
        got = call("PATCH", f"/api/event/{eid}", entry(o, [], call("GET", f"/api/event/{eid}")["data"]))
        say = show(got["data"])
    elif verb in ("cancel", "drop", "rm"):
        got = call("DELETE", f"/api/event/{one()}" + (f"?occ={q(o['on'], safe='')}" if o.get("on") else ""))
        say = f"cancelled: {got['data']['title']}" + (f" on {o['on']}" if o.get("on") else "")
    elif verb == "wake":
        got = call("POST", f"/api/event/{one()}/wake", {})
        say = wakes([got["data"]])
    elif verb == "wakes":
        got = call("GET", "/api/wakes?most=" + (args[0] if args and args[0].isdigit() else "20"))
        say = wakes(got["data"])
    elif verb == "calendars":
        got = call("GET", "/api/calendars")
        say = "\n".join(f"  {c['id']:<14} {c['he']} · {c['en']}  {c['colour']}  ({c['source']})"
                        + (f"  {c['account']['host']}, read {c['account']['read'] or 'not yet'}"
                           + (f" — {c['account']['trouble']}" if c["account"]["trouble"] else "")
                           + "".join(f"; left out {n}: {w}" for w, n in c["account"]["left"].items()) if c.get("account") else "")
                        for c in got["data"])
    elif verb == "calendar":
        cid = one("a calendar's id")
        got = call("DELETE", f"/api/calendars/{cid}") if o.get("drop") else call(
            "PUT", f"/api/calendars/{cid}", {k: o[k] for k in ("he", "en", "colour") if k in o})
        say = json.dumps(got["data"], ensure_ascii=False)
    elif verb == "connect":
        got = call("POST", "/api/accounts", {"url": sys.stdin.read().strip(), "name": o.get("he") or " ".join(args)})
        say = f"{got['data']['he']} ({got['data']['id']}): {got['data']['events']} entries"
    elif verb == "feed":
        got = call("PUT", f"/api/feed/{one('a calendar’s id')}", json.loads(sys.stdin.read()))
        say = "{calendar}: {events} entries, {gone} gone".format(**got["data"])
    elif verb == "state":
        got = call("GET", "/api/state")
        s = got["data"]
        say = (f"{s['entries']} entries, {s['waking']} of them wake somebody · {s['running']} running now\n"
               f"the clock last looked at {s['beat'] or 'not yet'}" + (f" — {s['trouble']}" if s["trouble"] else ""))
    else:
        raise Usage(f"no verb «{verb}»")
    print(json.dumps(got, ensure_ascii=False) if o.get("json") else say)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Usage as e:
        print(f"dgo calendar: {e}\n(dgo calendar help)", file=sys.stderr)
        sys.exit(2)
    except (ValueError, OSError) as e:
        print(f"dgo calendar: {e}", file=sys.stderr)
        sys.exit(1)
