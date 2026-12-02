"""cli — the office's security picture, for agents and for the person at the server's shell. Reads only.

The hooks pipe THIS file into the security container (`dcx exec -T security python - <verb> … <
platform-base/security/cli.py`), so it runs from the checkout with no image rebuild, and talks to the
service's own API on 127.0.0.1 with no address and no key on a line.

    summary [hours]          requests, addresses, bans, outbound — the numbers (default 24 h)
    inbound [hours]          who reached the office, by address: place, network, apps, users
    ip <address>             one address: its hits, sign-ins and bans
    outbound [hours]         where the office reached out to, and who called
    bans                     the mode, the jails, the active bans
    herd                     every linked office's summary
    digest [hours] [--counted]  the day's account of the door, as the owner reads it (default 24 h);
                             --counted is the version that leaves the office (no names, no addresses)
    report [YYYY-MM-DD] [--counted]  the account of that day as it was made and sent (kept 400 days); no day: the days
    closed                   the closed posture: on, its dead-man, how many pass, the countries let in
    access                   the address gate's list (forward-auth): its mode, the addresses allowed by hand,
                             what it said by day, and whether the office is ready to enforce
    usage [YYYY-MM-DD|hours] the office's use by person and app: minutes, from forward-auth's use lines
    certs                    the HTTPS certificate each public address presents, and the first to end
    telegram [pair]          the control group's bot and group; `pair` prints a pairing code to say in
                             the group as /pair <code> (the one write here: it binds nothing by itself)

Banning, rules, closing and the enforce mode stay on the screen and the API (AGENT.md).
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "http://127.0.0.1:8995"


def get(path, params=None):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read() or b"{}")
        except ValueError:
            doc = {}
        sys.exit(f"security: {doc.get('message') or doc.get('detail') or doc.get('error') or e.reason} (HTTP {e.code})")
    except (urllib.error.URLError, TimeoutError, OSError) as e:      # a read timeout too, not a traceback
        sys.exit(f"security: the service does not answer on {API} ({getattr(e, 'reason', e)})")
    except ValueError:
        sys.exit("security: the answer was not JSON")


def post(path):
    req = urllib.request.Request(API + path, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read() or b"{}")
        except ValueError:
            doc = {}
        detail = doc.get("detail") if isinstance(doc.get("detail"), dict) else doc
        sys.exit(f"security: {detail.get('message') or detail.get('error') or e.reason} (HTTP {e.code})")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        sys.exit(f"security: the service does not answer on {API} ({getattr(e, 'reason', e)})")


def hours(args, default=24):
    return {"hours": args[0] if args else default}


def main(argv):
    verb, args = (argv[0] if argv else ""), argv[1:]
    if verb == "summary":
        data = get("/api/summary", hours(args))
    elif verb == "inbound":
        data = get("/api/inbound", hours(args))
    elif verb == "ip" and args:
        data = get("/api/inbound/" + urllib.parse.quote(args[0], safe=""))
    elif verb == "outbound":
        data = get("/api/outbound", hours(args))
    elif verb == "bans":
        data = get("/api/bans")
    elif verb == "herd":
        data = get("/api/herd")
    elif verb == "digest":
        nums = [a for a in args if a != "--counted"]
        d = get("/api/digest", {**hours(nums), "counted": 1 if "--counted" in args else 0})
        print(d.get("title", ""))
        print(d.get("body", ""))
        print(f"\n(נשלח כל יום ב-{d.get('at')} {d.get('tz')}; האחרון: {d.get('sent') or 'עוד לא'})")
        return
    elif verb == "report":
        days = [a for a in args if a != "--counted"]
        if not days:
            print(json.dumps(get("/api/report"), ensure_ascii=False, indent=1))
            return
        d = get("/api/report", {"day": days[0], "counted": 1 if "--counted" in args else 0})
        print(d.get("title", ""))
        print(d.get("body", ""))
        if d.get("note"):
            print(f"\n({d['note']})")
        return
    elif verb == "closed":
        data = get("/api/closed")
    elif verb == "access":
        data = get("/api/access")
    elif verb == "usage":
        data = get("/api/usage", {"day": args[0]} if args and "-" in args[0] else hours(args))
    elif verb == "certs":
        data = get("/api/certs")
    elif verb == "telegram" and args[:1] == ["pair"]:
        data = post("/api/telegram/pair")
    elif verb == "telegram":
        data = get("/api/telegram")
    else:
        sys.exit(__doc__)
    print(json.dumps(data, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
