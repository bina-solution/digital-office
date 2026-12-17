"""cli — «ניהול יישומים», the control plane, for agents and for the person at the server's shell.

The hooks pipe THIS file into the app-management container (`dcx exec -T app-management python - <verb>
… < platform-base/app-management/cli.py`), so it runs from the checkout with no image rebuild, and
talks to the control plane's own API on 127.0.0.1.

    apps                     every app: declared state and running state
    room <id>                does this machine have room for the app (cpu, memory)
    brings <id>              what switching the app on brings in that does not run here yet, and the
                             capability each one is brought for (the compiler's resolve)
    job <id>                 the progress or result of the app's last enable or move — the calls that
                             run as a job (gone after a restart)
    catalog                  the signed local catalog index (`dgo catalog build`), when this office
                             has built one; the apps this office can switch on are in `apps`
    office                   this office's own record
    enable [--anyway] <id>   THE ONE STEP for an app the owner asked for (`dgo apps up <id>`, DGO-3525): the
                             apps screen's own enable, followed to its end — exit 0 only when it is live on
                             the console he opens, whose link it prints
    stop <id> --why <text> [--for 2h] [--by <who>]
                             stop an app BY HAND, for a reason and a while (`dgo apps stop`, DGO-3573): who,
                             why and until when are written first, its tile says them, and it starts again
                             when the while is over (1m to 7d; 2h when unsaid). It stays switched on.
    start <id> [--by <who>]  start it now (`dgo apps start`): ends a stop by hand, and starts an app whose
                             containers are stopped — exit 0 when it is starting or running

Disable, archive, uninstall, move and install stop services or can delete data: they stay on the apps
screen and the API, on the owner's words (AGENT.md).
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request

API = "http://127.0.0.1:8080"
APP_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


def get(path):
    try:
        with urllib.request.urlopen(API + path, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read() or b"{}")
        except ValueError:
            doc = {}
        doc = doc if isinstance(doc, dict) else {}
        said = doc.get("error") or doc.get("message")
        if doc and not said:
            # a failed bring-up answers 500 with its whole result (create_errors, hooks) and no `error`
            print(json.dumps(doc, ensure_ascii=False, indent=1))
        sys.exit(f"app-management: {said or e.reason} (HTTP {e.code})")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        sys.exit(f"app-management: the service does not answer on {API} ({getattr(e, 'reason', e)})")
    except ValueError:
        sys.exit("app-management: the answer was not JSON")


def call(method, path, body=None):
    """(status, answer) for a call whose every answer is a result — a running job's 202, a failed bring-up's 500."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        sys.exit(f"app-management: the service does not answer on {API} ({getattr(e, 'reason', e)})")
    try:
        doc = json.loads(raw or b"{}")
    except ValueError:
        sys.exit(f"app-management: the answer was not JSON (HTTP {status})")
    return status, (doc if isinstance(doc, dict) else {})


def enable(args):
    """The apps screen's enable — state, providers, prepare, containers, sign-in, onboard, automations, then go-live:
    the certificate, the tile, and the owner's main console (the herd's hub), which a NEW app is given by the enable
    itself and waited for (DGO-3525, msg 5109: «בשלב אחד שהכל קורה בו»). Every step is said as it starts; the exit
    is 0 only when nothing is left for him to see broken — and then the link he opens is the last line."""
    ids = [a for a in args if a != "--anyway"]
    if len(ids) != 1 or not APP_ID.fullmatch(ids[0]):
        return "usage: enable [--anyway] <app-id>"
    aid = ids[0]
    status, doc = call("POST", f"/api/apps/{aid}/enable", {"anyway": True} if "--anyway" in args else {})
    said, told = None, 0
    while status == 202:
        # each step as it starts, and a long one once a minute (the hub's wait can take its 10-minute window)
        if doc.get("step") != said or doc.get("seconds", 0) - told >= 60:
            said, told = doc.get("step"), doc.get("seconds", 0)
            print(f"{aid}: {said} … ({told} s)", file=sys.stderr, flush=True)
        time.sleep(3)
        status, doc = call("GET", f"/api/apps/{aid}/job")
    errs = list(doc.get("create_errors") or []) or ([doc["error"]] if doc.get("error") else [])
    live = doc.get("hub_live") or {}
    if live.get("given"):
        print(f"{aid}: given to the main console — {live['given']} (commit it with the app)")
    if status >= 300 or errs:
        print(f"{aid}: NOT live (HTTP {status})")
        for e in errs:
            print(f"  {e}")
        return 1
    if doc.get("hub"):
        print(f"{aid}: up here, NOT on the owner's main console: {doc['hub']}")
        return 1
    if live.get("unchecked"):
        print(f"{aid}: up here; whether the owner's main console shows it was not measured: {live['unchecked']}")
        return 1
    if not live:
        print(f"{aid}: live — its certificate and its tile; no main console of a herd shows it from this office")
        return 0
    print(f"{aid}: live — its certificate, its tile, and on the owner's main console {live.get('console')}:")
    for link in live.get("tiles") or []:
        print(link)
    return 0


def _flags(args, names):
    """(the one app id, {flag: value}) from `<id> --flag value …`; (None, why) when it is not that."""
    ids, vals, it = [], {}, iter(args)
    for a in it:
        if a in names:
            vals[a] = next(it, "")
        elif a.startswith("--"):
            return None, f"unknown flag {a}"
        else:
            ids.append(a)
    if len(ids) != 1 or not APP_ID.fullmatch(ids[0]):
        return None, "one app id"
    return ids[0], vals


def stop(args):
    """A stop by hand (DGO-3573): the control plane writes who, why and until when, then stops the app's
    containers; its tile says so, and it starts again when the while is over."""
    aid, vals = _flags(args, ("--why", "--for", "--by"))
    if aid is None or not (vals.get("--why") or "").strip():
        return "usage: stop <app-id> --why <text> [--for 2h] [--by <who>]"
    body = {"why": vals["--why"], "by": vals.get("--by") or "cli"}
    if vals.get("--for"):
        body["for"] = vals["--for"]
    status, doc = call("POST", f"/api/apps/{aid}/stop", body)
    hold = doc.get("hold") or {}
    if status != 200:
        print(f"{aid}: NOT stopped (HTTP {status}): {doc.get('error') or '; '.join(doc.get('errors') or [])}")
        return 1
    print(f"{aid}: stopped by hand by {hold.get('by')} — {hold.get('why')}; "
          f"{', '.join(doc.get('stopped') or []) or 'nothing was running'}")
    print(f"{aid}: its tile says so until {hold.get('until_text')}, and then it starts again by itself "
          f"(dgo apps start {aid} starts it sooner)")
    return 0


def start(args):
    """A person's start (DGO-3573): ends a stop by hand and starts what is stopped. 0 when it starts or runs."""
    aid, vals = _flags(args, ("--by",))
    if aid is None:
        return "usage: start <app-id> [--by <who>]"
    status, doc = call("POST", f"/api/apps/{aid}/wake", {"by": vals.get("--by") or "cli", "release": True})
    state = doc.get("state") or ""
    print(f"{aid}: {state or 'not started'}"
          + (f" — started {', '.join(doc.get('started') or [])}" if doc.get("started") else "")
          + (f" ({doc.get('error')})" if doc.get("error") else ""))
    return 0 if status == 200 and state in ("starting", "running") else 1


def main(argv):
    verb, args = (argv[0] if argv else ""), argv[1:]
    if verb == "enable":
        sys.exit(enable(args))
    if verb in ("stop", "start"):
        sys.exit((stop if verb == "stop" else start)(args))
    if verb == "apps":
        data = get("/api/apps")
    elif verb in ("room", "brings", "job") and args:
        if not APP_ID.fullmatch(args[0]):
            sys.exit(f"app-management: {args[0]!r} is not an app id")
        data = get(f"/api/apps/{args[0]}/{verb}")
    elif verb == "catalog":
        data = get("/api/catalog")
        if isinstance(data, dict) and data.get("error"):      # answered 200, with no index behind it
            sys.exit(f"app-management: no signed catalog index here ({data['error']})")
    elif verb == "office":
        data = get("/api/office")
    else:
        sys.exit(__doc__)
    print(json.dumps(data, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
