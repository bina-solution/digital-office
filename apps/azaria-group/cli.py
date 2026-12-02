#!/usr/bin/env python3
"""azaria-group's CLI — piped into its own container by the hooks (`dcx exec -T azaria-group python - <verb> …`), so it
asks the service on its loopback: no address, no key, no rebuild (DGO-2504).

  status [--json]                 the channel graded: 0 works · 1 something waits · 2 down (the exit code says it too)
  settings [--json]               the office's choices for its group
  set <path>=<value> …            one choice, e.g. azaria.mode=addressed · azaria.on=false · group.chat_id=-100…
                                  · reports.door-daily.at=07:30 · reports.board-news.on=true
                                  · search.phrases=<a>|<b> · search.sites=<domain>,<domain> · reports.search=on
  feed [N]                        the group's last N messages (40), with ✓ where the bot answered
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


def call(method, path, body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"content-type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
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
            "rules.errors", "rules.links", "rules.warnings"}


def change_of(pairs):
    """`a.b=c` words → the settings change the API takes; reports are addressed by their id
    (`reports.herd=on` is its switch, `reports.herd.at=09:00` its hour, both in one entry)."""
    change, reps = {}, {}
    for p in pairs:
        if "=" not in p:
            fail("set takes <path>=<value>, not %r" % p, 1)
        path, v = p.split("=", 1)
        keys = path.split(".")
        if keys[0] == "reports" and len(keys) in (2, 3):
            field = keys[2] if len(keys) == 3 else "on"
            reps.setdefault(keys[1], {"id": keys[1]})[field] = value(v) if field == "on" else v
            continue
        if len(keys) == 1:
            change[keys[0]] = v
        elif len(keys) == 2:
            change.setdefault(keys[0], {})[keys[1]] = value(v) if path in SWITCHES else v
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
            print("  azaria: %s · answers %s · door %s" % ("on" if az["on"] else "OFF",
                  "every message" if az["mode"] == "all" else "only when addressed", az["door"]))
        return st["code"]
    if verb == "settings":
        print(json.dumps(call("GET", "/api/settings"), ensure_ascii=False, indent=1))
        return 0
    if verb == "set":
        if not args:
            fail("set takes <path>=<value> …, e.g. azaria.mode=addressed", 1)
        doc = call("POST", "/api/settings", change_of(args))
        print(json.dumps(doc, ensure_ascii=False, indent=1) if as_json else "saved")
        return 0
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
