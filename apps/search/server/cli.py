"""cli — «חיפוש» for agents and for the person at the server's shell (DGO-4127).

`hooks/cli` runs THIS file inside the search container (`dcx exec -T search python /app/cli.py <verb> …`), so it talks
to the service on 127.0.0.1 with no address and no key: the DGO's operator, who sees every source.

    find <words…> [--app <app>] [-n N] [--json]
    sources [--json]
    reindex [<app>[/<source>]] [--accept-shrink] [--json]
    state
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "http://127.0.0.1:8080"
USAGE = ("usage: find <words…> [--app <app>] [-n N] [--json] · sources [--json] · "
         "reindex [<app>[/<source>]] [--accept-shrink] [--json] · state")


def call(method, path, params=None, timeout=300):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, data=b"" if method == "POST" else None, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))["data"]
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read().decode("utf-8")).get("detail", f"HTTP {e.code}")
        except ValueError:
            why = f"HTTP {e.code}"
        print(f"search: {why}", file=sys.stderr)
        sys.exit(1)
    except (urllib.error.URLError, OSError) as e:
        print(f"search: the service does not answer ({e})", file=sys.stderr)
        sys.exit(3)


def take(args, flag, default=None, has_value=True):
    if flag not in args:
        return default
    i = args.index(flag)
    if not has_value:
        del args[i]
        return True
    if i + 1 >= len(args):
        print(f"search: {flag} needs a value — {USAGE}", file=sys.stderr)
        sys.exit(2)
    value = args[i + 1]
    del args[i:i + 2]
    return value


def name(t):
    return (t or {}).get("he") or (t or {}).get("en") or ""


def one(n, single: str, many: str) -> str:
    """ONE IS SAID AS ONE (G89's rule, as the screen says it): «רשומה אחת», any other «N רשומות»."""
    return single if n == 1 else f"{n:,} {many}"


def found(n, more: bool) -> str:
    """«נמצאה אחת» for one found, «313 נמצאו» (or «200+ נמצאו», counted no further) for any other."""
    return "נמצאה אחת" if n == 1 and not more else f"{n}{'+' if more else ''} נמצאו"


def main(argv):
    if not argv:
        print(USAGE)
        return 0
    verb, args = argv[0], list(argv[1:])
    as_json = bool(take(args, "--json", False, has_value=False))
    if verb == "find":
        app = take(args, "--app", "")
        n = take(args, "-n", "20")
        unknown = [a for a in args if a.startswith("--")]
        if unknown or not args:
            print(f"search: {'unknown ' + unknown[0] if unknown else 'no words'} — {USAGE}", file=sys.stderr)
            return 2
        got = call("GET", "/api/search", {"q": " ".join(args), "app": app, "limit": n})
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
            return 0
        cut = set(got.get("capped") or [])
        every = ", ".join(f"{name(got['apps'].get(a))} {c}{'+' if a in cut else ''}" for a, c in got["by_app"].items())
        if app:
            # the counts are every app's (the screen's chips); the lines are this app's only — the header says both, or
            # «308 נמצאו» over the lines of one app reads as "--app did not narrow" (DGO-4231, found by Azaria)
            print(f"«{got['q']}» ב{name(got['apps'].get(app)) or app}: "
                  + found(got["by_app"].get(app, 0), app in cut) + f" ({got['took_ms']} ms) — מתוך {got['total']}"
                  f"{'+' if cut else ''} בכל היישומים" + (f": {every}" if every else ""))
        else:
            print(f"«{got['q']}»: " + found(got["total"], bool(cut)) + f" ({got['took_ms']} ms) — " + every)
        for r in got["results"]:
            print(f"· [{name(r.get('source_title')) or r['app']}] {r['title']}"
                  + (f"  {r['at'][:10]}" if r.get("at") else "") + (f"  {r['link']}" if r.get("link") else ""))
            if r.get("snippet"):
                print(f"    {r['snippet'][:160]}")
        return 0
    if verb == "sources":
        if args:
            print(f"search: sources takes no arguments — {USAGE}", file=sys.stderr)
            return 2
        got = call("GET", "/api/sources")
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
            return 0
        n = len(got["sources"])
        print(one(got["rows"], "רשומה אחת", "רשומות") + " באינדקס, "
              + ("ממקור אחד" if n == 1 else f"מ־{n} מקורות"))
        for s in got["sources"]:
            state = (f"שגיאה: {s['error']}" if s["error"] else "נקרא" if s["last_ok"] else "עוד לא נקרא")
            print(f"· {s['source']:28} {name(s['title']):14} {s['rows'] if s['rows'] is not None else '—':>6}  "
                  f"{s['audience']:7} כל {s['every'] // 60} דק׳  {state}")
        for p in got["problems"]:
            print(f"! {p}")
        return 0
    if verb == "reindex":
        accept = bool(take(args, "--accept-shrink", False, has_value=False))
        if len(args) > 1 or any(a.startswith("--") for a in args):
            print(f"search: reindex takes one source — {USAGE}", file=sys.stderr)
            return 2
        got = call("POST", "/api/reindex", {"source": args[0] if args else "", **({"accept_shrink": "1"} if accept else {})},
                   timeout=1800)
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
        else:
            for r in got:
                print(f"· {r['source']}: " + (one(r["rows"], "רשומה אחת", "רשומות")
                                              + f" ({r['added']} חדשות, {r['changed']} השתנו, "
                                              f"{r['removed']} הוסרו) ב־{r['took_s']} שנ׳" if r["ok"]
                                              else f"לא נקרא — {r['error']}"))
        return 0 if all(r["ok"] for r in got) else 1
    if verb == "state":
        got = call("GET", "/api/sources", timeout=30)
        print(f"rows {got['rows']}")
        print(f"sources {len(got['sources'])}")
        return 0
    print(f"search: no verb «{verb}» — {USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
