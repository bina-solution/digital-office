"""cli — the InterNIC provider at the office's shell: ./dgo domain-internic <verb>.

The hooks pipe THIS file into a container and it talks to the provider's domain-provider.v1 ops: into
domain-internic's own container (127.0.0.1:8981) on the office that runs it, or — on an office that does
not — into the credential plane's container, with DOMAIN_INTERNIC_API set to the linked office's door
(scripts/herd_home.py names it, as it does for Plane). Same verbs, same answers, either way.

    status                       signed in? credential there? which writes are the office's? what the registry flags
    login                        sign the office browser in by itself (one attempt, never a retry)
    domains                      the account's domains, read off the portal, each beside its REGISTRY's record (RDAP,
                                 DGO-4364): a hold, a nameserver set that is not the panel's, an e-mail to verify.
                                 The JSON on stdout; what the registry flags, in a line each, on stderr.
    registry [--fresh]           the last registry round (once a day, and at every `domains`); --fresh runs one now
    registrant-verified <domain> --by "<who>: <how>"
                                 the registrant's e-mail of <domain> was verified: its reminder stops (a hold the
                                 registry shows later is flagged all the same)
    zone <domain>                one zone, read off the portal's own editor
    add-record <domain> <type> <name> <value> [--ttl N] [--consent "<who>: <why>"]
                                 one record, created through the portal and READ BACK. Without --consent
                                 it runs only if the office has already seen this action succeed once.
    add-records <domain> '<type> <name> <value>' '<type> <name> <value>' … [--ttl N] [--consent "<who>: <why>"]
                                 2 to 12 records in ONE save, all or nothing (DGO-2614): under a `*`, a deep name is safe
                                 only together with the names above it. Its own action: a consent the first time.
    set-record <domain> <type> <name> <new value> --from <value now> --consent "<who>: <why>"
                                 one EXISTING record (A, AAAA, CNAME) given a new value, its TTL kept, READ BACK
                                 with every other record as it was (EXX-29). --from (the value it has now) and a
                                 consent are required EVERY time: an update rewrites what already serves traffic.
    verified [create|create_set|update]   has the office seen this action succeed (its own from now on)?
    flow                         see hooks/flow (the event stream, live)

Exit status: 0 when the provider answered ok, 1 when it answered a refusal (printed), 2 when it could
not be asked.
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = (os.environ.get("DOMAIN_INTERNIC_API") or "http://127.0.0.1:8981").rstrip("/")


def call(method, path, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            return {"ok": False, "state": "http_error", "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError) as e:
        print(f"domain-internic: the provider did not answer at {API}: {e}", file=sys.stderr)
        sys.exit(2)


def show(doc):
    print(json.dumps(doc, ensure_ascii=False, indent=1))
    return 0 if doc.get("ok") else 1


def flag(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            print(f"domain-internic: {name} needs a value", file=sys.stderr)
            sys.exit(2)
        value = args[i + 1]
        del args[i:i + 2]
        return value
    return default


MARK = {"bad": "✗", "warn": "!"}


def registry(reg: dict, out) -> None:
    """What the registry flags, a line each, and every verification window still open (DGO-4364)."""
    if reg.get("ok") is False:
        print(f"registry   not read: {reg.get('error') or reg.get('state')}", file=out)
        return
    alerts, windows = reg.get("alerts") or [], reg.get("verification") or []
    print(f"registry   {'checked ' + reg['checked_at'] if reg.get('checked_at') else 'never checked (run: domains)'}"
          f"  — {len(alerts) or 'nothing'} flagged", file=out)
    for a in alerts:
        print(f"  {MARK.get(a.get('level'), '·')} {a.get('domain')} {a.get('kind')}{' (stale)' if a.get('stale') else ''}:"
              f" {a.get('says')}", file=out)
        if a.get("step"):
            print(f"      → {a['step']}", file=out)
    for w in windows:
        print(f"  · {w.get('domain')}: registrant e-mail to verify by {str(w.get('due') or '')[:10]}"
              f" (reminder from {str(w.get('remind_from') or '')[:10]}, {w.get('state')})", file=out)


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    verb, args = argv[0], list(argv[1:])
    if verb == "status":
        st = call("GET", "/api/state")
        sess = st.get("session") or {}
        write = st.get("write") or {}
        print(f"session    {'signed in' if sess.get('authenticated') else sess.get('state')}  {sess.get('url') or ''}")
        cred = st.get("credential") or {}
        print(f"credential domain-internic-login: {cred.get('status') or ('not declared' if cred.get('known') else 'unknown')}"
              + (f"  — the login is held as {', '.join(cred['rows'])}" if cred.get("rows")
                 and cred["rows"] != ["domain-internic-login"] else "")
              + ("" if cred.get("rows") else "  (fill it once in סודות)"))
        print(f"mailbox    {'named' if st.get('mail_connection') else 'not named (DOMAIN_INTERNIC_MAIL_CONNECTION)'}")
        print(f"writes     {'the office may write' if write.get('enabled') else write.get('state')}  {json.dumps(write.get('watched') or {})}")
        registry(st.get("registry") or {}, sys.stdout)
        return 0 if st.get("ok") else 1
    if verb == "login":
        return show(call("POST", "/api/login", {}))
    if verb == "domains":
        doc = call("GET", "/api/domains")
        rc = show(doc)
        if doc.get("ok"):
            reg = doc.get("registry") or {}
            registry({**reg, "verification": [{"domain": d.get("name"), **(d.get("verification") or {})}
                                              for d in doc.get("domains") or []
                                              if (d.get("verification") or {}).get("state") in ("window", "remind")]},
                     sys.stderr)
        return rc
    if verb == "registry":
        return show(call("GET", "/api/registry" + ("?fresh=1" if "--fresh" in args else ""), timeout=120))
    if verb == "registrant-verified":
        by = flag(args, "--by")
        if len(args) != 1 or not (by or "").strip():
            print('usage: registrant-verified <domain> --by "<who>: <how>"', file=sys.stderr)
            return 2
        return show(call("POST", "/api/registry/verified", {"domain": args[0], "by": by}))
    if verb == "zone":
        if not args:
            print("usage: zone <domain>", file=sys.stderr)
            return 2
        return show(call("GET", f"/api/zones/{args[0]}"))
    if verb == "add-record":
        ttl = flag(args, "--ttl", "3600")
        consent = flag(args, "--consent")
        if len(args) != 4:
            print('usage: add-record <domain> <type> <name> <value> [--ttl N] [--consent "<who>: <why>"]',
                  file=sys.stderr)
            return 2
        domain, rtype, name, value = args
        body = {"action": "create", "domain": domain, "type": rtype, "name": name, "value": value, "ttl": ttl}
        if consent:
            body["consented_by"] = consent
        return show(call("POST", "/api/records", body, timeout=600))
    if verb == "add-records":
        ttl = flag(args, "--ttl", "3600")
        consent = flag(args, "--consent")
        rows = [r.split(None, 2) for r in args[1:]]
        if len(rows) < 2 or any(len(r) != 3 for r in rows):
            print("usage: add-records <domain> '<type> <name> <value>' '<type> <name> <value>' … [--ttl N] "
                  '[--consent "<who>: <why>"]', file=sys.stderr)
            return 2
        body = {"action": "create_set", "domain": args[0],
                "records": [{"type": t, "name": n, "value": v, "ttl": ttl} for t, n, v in rows]}
        if consent:
            body["consented_by"] = consent
        return show(call("POST", "/api/records", body, timeout=600))
    if verb == "set-record":
        old = flag(args, "--from")
        consent = flag(args, "--consent")
        if len(args) != 4:
            print('usage: set-record <domain> <type> <name> <new value> [--from <value now>] [--consent "<who>: <why>"]',
                  file=sys.stderr)
            return 2
        domain, rtype, name, value = args
        if not (old or "").strip():
            print("set-record: --from <the value now> is required — an update never rewrites a value it did not read",
                  file=sys.stderr)
            return 2
        body = {"action": "update", "domain": domain, "type": rtype, "name": name, "value": value, "from": old}
        if consent:
            body["consented_by"] = consent
        return show(call("POST", "/api/records", body, timeout=600))
    if verb == "verified":
        return show(call("GET", f"/api/verified?action={(args or ['create'])[0]}"))
    print(f"domain-internic: unknown verb {verb!r} (status, login, domains, registry, registrant-verified, zone, "
          f"add-record, add-records, set-record, verified, flow)",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
