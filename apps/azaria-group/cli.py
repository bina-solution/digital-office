#!/usr/bin/env python3
"""azaria-group's CLI — piped into its own container by the hooks (`dcx exec -T azaria-group python - <verb> …`), so it
asks the service on its loopback: no address, no key, no rebuild (DGO-2504).

  status [--json]                 the channel graded: 0 works · 1 something waits · 2 down (the exit code says it too)
  settings [--json]               the office's choices for its group
  group | azaria | access | reports   one section of those choices, by its name (a change: `set <section>.<key>=…`)
  set <path>=<value> …            one choice, e.g. azaria.mode=addressed · azaria.on=false · group.chat_id=-100…
                                  · reports.door-daily.at=07:30 · reports.board-news.on=true
                                  · search.phrases=<a>|<b> · search.sites=<domain>,<domain> · reports.search=on
                                  · reports.search.every=14 (days between two of it: 1 every day, 14 every two weeks)
                                  · look.name=Azaria · look.on=off · look.group_photo=off
                                  · updates.on=off · updates.window=5 (minutes) · updates.photos=off
                                  · updates.kinds.comment=false (created, status, comment, files, edits)
                                  · azaria.model=opus · azaria.effort=xhigh (low, medium, high, xhigh, max: what every
                                  new session of the DGO starts on when none is named; empty is xhigh, «Extra»)
  apply [--json]                  the running sessions of the Claude app take the model and the effort set here, one after
                                  another — exit 0 all of them · 1 some did not
  look [--json]                   the group's look checked and set now: the bot's name and picture (the DGO mark), the
                                  group's picture (the office's logo in «זהות») — exit 0 right · 1 waits · 2 can't
  feed [N]                      the group's last N messages (40), with ✓ where the bot answered
  desk                            the owner's requests still open
  flow [N]                        this app's last N events
"""
import calendar
import http.client
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8080"
DOWN = 2            # the exit code of «down»: a service that does not answer is not «something waits» (exit 1)


def fail(msg, code=DOWN):
    print("azaria-group: " + msg, file=sys.stderr)
    sys.exit(code)


def call(method, path, body=None, timeout=30):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"content-type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            doc = {}
        fail((doc.get("detail") if isinstance(doc, dict) else "") or "HTTP %s" % e.code, 1 if e.code == 400 else DOWN)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        fail("the service did not answer (%s)" % (getattr(e, "reason", None) or e))


def value(s):
    low = s.lower()
    if low in ("true", "on", "yes"):
        return True
    if low in ("false", "off", "no"):
        return False
    return s


def local(iso):
    """A UTC stamp («…Z») as this machine's local time, MM-DD HH:MM (the container's TZ)."""
    try:
        t = calendar.timegm(time.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return str(iso)[5:16].replace("T", " ")
    return time.strftime("%m-%d %H:%M", time.localtime(t))


#: the leaves that are switches: only these turn «on»/«off»/«true» into a boolean — a group named «yes» stays a name
SWITCHES = {"azaria.on", "azaria.desk", "azaria.renew", "access.door_requests", "access.only_approved",
            "rules.errors", "rules.links", "rules.warnings", "look.on", "look.bot_photo", "look.group_photo",
            "updates.on", "updates.photos"}
MARKS = "✓⚠✗"          # a look line's level: 0 right · 1 waits · 2 can't


def look_lines(lk):
    for x in (lk or {}).get("lines") or []:
        print("  look: %s %s" % (MARKS[x.get("level") or 0], x.get("en") or ""))


def change_of(pairs):
    """`a.b=c` words → the settings change the API takes; reports are addressed by their id
    (`reports.herd=on` is its switch, `reports.herd.at=09:00` its hour, `reports.herd.every=14` its cadence in days,
    all in one entry)."""
    change, reps = {}, {}
    for p in pairs:
        if "=" not in p:
            fail("set takes <path>=<value>, not %r" % p, 1)
        path, v = p.split("=", 1)
        keys = path.split(".")
        if keys[0] == "reports" and len(keys) in (2, 3):
            field = keys[2] if len(keys) == 3 else "on"
            # every: a number of days — anything else travels as typed, and the service says why it is refused
            reps.setdefault(keys[1], {"id": keys[1]})[field] = (value(v) if field == "on" else
                                                                int(v) if field == "every" and v.isascii() and v.isdigit() else v)
            continue
        if len(keys) == 1:
            change[keys[0]] = v
        elif len(keys) == 2:
            change.setdefault(keys[0], {})[keys[1]] = value(v) if path in SWITCHES else v
        elif keys[:2] == ["updates", "kinds"] and len(keys) == 3:
            # a kind of item event, its switch: updates.kinds.comment=false (DGO-3317)
            change.setdefault("updates", {}).setdefault("kinds", {})[keys[2]] = value(v)
        else:
            fail("no setting %r" % path, 1)
    if reps:
        change["reports"] = list(reps.values())
    return change


def main(argv):
    verb, args = (argv[0] if argv else "status"), argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if verb == "status":
        st = call("GET", "/api/status")
        if as_json:
            print(json.dumps(st, ensure_ascii=False, indent=1))
        else:
            print("azaria-group · «%s» — %s" % (st.get("title") or (st.get("group") or {}).get("title") or "?",
                                                 ["✅ works", "⚠️ works, something waits", "❌ down"][st["code"]]))
            for line in st.get("lines") or []:
                print("  " + line)
            az = st["settings"]["azaria"]
            now = st.get("door_now") or {}     # the chosen door's provider refused the office (DGO-3119)
            # who answers is ONE setting, the model (DGO-3338): «הגדר מודל <שם>» in the group, or set azaria.model=…
            # …and the effort every new session of the DGO starts on (DGO-3976): azaria.effort
            print("  azaria: %s · answers %s · model %s%s · new sessions start at effort %s" % ("on" if az["on"] else "OFF",
                  "every message" if az["mode"] == "all" else "only when addressed", az.get("model") or "opus (default)",
                  " (answering through %s meanwhile)" % (now.get("service") or now.get("door")) if now else "",
                  az.get("effort") or "xhigh (Extra, the default)"))
            look_lines(st.get("look"))
        return st["code"]
    if verb == "look":
        # a new group picture is framed in pure Python under the service's CPU cap: up to a minute, never cut at 30 s
        lk = call("POST", "/api/look", {}, timeout=300)
        if as_json:
            print(json.dumps(lk, ensure_ascii=False, indent=1))
        else:
            look_lines(lk)
        return lk.get("worst") or 0
    if verb == "settings":
        print(json.dumps(call("GET", "/api/settings"), ensure_ascii=False, indent=1))
        return 0
    if verb in ("group", "azaria", "access", "reports"):
        # one section of the settings by its own name (azg-103, DGO-2547); a change is `set <section>.<key>=<value>`
        print(json.dumps((call("GET", "/api/settings") or {}).get(verb), ensure_ascii=False, indent=1))
        return 0
    if verb == "set":
        if not args:
            fail("set takes <path>=<value> …, e.g. azaria.mode=addressed", 1)
        doc = call("POST", "/api/settings", change_of(args))
        print(json.dumps(doc, ensure_ascii=False, indent=1) if as_json else "saved")
        return 0
    if verb == "apply":
        # the relay does it, one session after another (seconds each): the ask, then its result as it is written
        ask = (call("POST", "/api/apply", {}) or {}).get("ask") or {}
        end, last = time.time() + 600, None
        while time.time() < end:
            time.sleep(3)
            st = call("GET", "/api/status").get("apply") or {}
            last = st.get("last") or {}
            if not st.get("asked") and str(last.get("at") or "") >= str(ask.get("at") or ""):
                break
        else:
            fail("asked; the relay has not answered within 10 minutes — `dgo azaria-group status --json` says it later", 1)
        if as_json:
            print(json.dumps(last, ensure_ascii=False, indent=1))
        elif last.get("error"):
            fail("not done: %s" % last["error"], 1)
        else:
            want = last.get("want") or {}
            print("%s: %d running session(s) changed, %d were on it already" % (
                " · ".join(str(v) for v in (want.get("model"), want.get("effort")) if v),
                len(last.get("changed") or []), last.get("same") or 0))
            for t in last.get("failed") or []:
                print("  not changed: %s" % t)
        return 1 if last.get("failed") or last.get("error") else 0
    if verb == "feed":
        n = int(args[0]) if args and args[0].isdigit() and int(args[0]) > 0 else 40
        for m in call("GET", "/api/feed?n=%d" % n).get("messages") or []:
            print("%s %-6s %-14s %s%s" % (local(m.get("at")), m.get("msg"),
                                          (m.get("sender") or "")[:14], " ".join((m.get("text") or "").split())[:110],
                                          "  ✓" if m.get("answered") else ""))
        return 0
    if verb == "desk":
        for d in call("GET", "/api/desk").get("open") or []:
            print("msg %-6s %-8s %s  %s" % (d.get("msg"), d.get("state"), ",".join(d.get("items") or []),
                                            (d.get("text") or "")[:90]))
        return 0
    if verb == "flow":
        n = int(args[0]) if args and args[0].isdigit() else 20
        for e in call("POST", "/flow", {"n": n}).get("data") or []:
            print("%s %-22s %s" % (local(e.get("at", "")), e.get("type", ""), e.get("title", "")))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
