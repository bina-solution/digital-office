"""cli — the books at the DGO's shell: ./dgo accounting <verb>. The hooks pipe THIS file into the app's own container, where
it calls the service on 127.0.0.1:8982, the routes the screen calls. Every verb takes --json.

    books                                       what the books hold: entries, closed months, the last read of «מסמכים»
    journal [--from D] [--to D] [--account CODE] [-n N]     the entries
    trial-balance | profit-loss [--from D] [--to D]
    vat [YYYY-MM]                               the VAT of a month (this month when none is said)
    sync [--dry]                                read «מסמכים» and book what is new; --dry only says which belong in the books

Exit status: 0 done, 1 refused, 2 usage, 3 not reachable (the app, or «מסמכים»).
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "http://127.0.0.1:8982"
SPAN = {"--from": "from", "--to": "to"}
#: verb -> (method, path, its flags: name -> field; a field of None is a switch)
VERBS = {"books": ("GET", "/api/state", {}), "journal": ("GET", "/api/journal", {**SPAN, "--account": "account", "-n": "limit"}),
         "trial-balance": ("GET", "/api/trial-balance", SPAN), "profit-loss": ("GET", "/api/profit-loss", SPAN),
         "vat": ("GET", "/api/vat", {}), "sync": ("POST", "/api/documents/sync", {"--dry": None})}


def stop(code, words):
    print("accounting: " + words, file=sys.stderr)
    sys.exit(code)


def call(method, path, q, api=API):
    url = api + path + ("?" + urllib.parse.urlencode(q) if q else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method, data=b"{}" if method == "POST" else None), timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except ValueError:
            return e.code, {"ok": False, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError) as e:
        stop(3, f"the books did not answer: {e}")


def parse(verb, args):
    q = {}
    while args:
        a = args.pop(0)
        if a in VERBS[verb][2]:
            field = VERBS[verb][2][a]
            if field is None:
                q[a.lstrip("-")] = "1"
            elif not args:
                stop(2, f"{verb}: {a} needs a value")
            else:
                q[field] = args.pop(0)
        elif verb == "vat" and "period" not in q and len(a) == 7 and a[4] == "-" and (a[:4] + a[5:]).isdigit():
            q["period"] = a
        else:
            stop(2, f"{verb}: unknown {a}   (./dgo accounting {verb} --help)")
    if verb == "vat":
        q.setdefault("period", time.strftime("%Y-%m"))
    return q


def money(v):
    return f"{float(v or 0):,.2f} ₪"


def show(verb, d):
    if verb == "books":
        s, docs = d["sync"], d["documents"]
        print(f"{d['entries']} entries in {d['accounts']} accounts; closed months: {', '.join(d['closed_periods']) or 'none'}")
        print("«מסמכים»: " + ("answers" if docs.get("ok") else f"does not answer — {docs.get('error') or ''}") + f"; last read: {time.strftime('%d.%m %H:%M', time.localtime(s['last'])) if s.get('last') else 'not since it started'}")
        if s.get("attention"):
            print(f"{len(s['attention'])} entries wait for a person: they no longer say what their document says")
    elif verb == "journal":
        for e in d["rows"]:
            print(f"{e['date']}  {e.get('memo') or ''}")
            for x in e["lines"]:
                print(f"    {x['account']}  {x['side']:<6} {money(x['amount'] / 100)}")
        print(f"{d['count']} entries")
    elif verb == "trial-balance":
        for r in d["rows"]:
            print(f"{r['code']}  {r['name']}  debit {money(r['debit'] / 100)}  credit {money(r['credit'] / 100)}")
        print(f"debit {money(d['debit_total_he'])}  credit {money(d['credit_total_he'])}  {'balanced' if d['balanced'] else 'NOT BALANCED'}")
    elif verb == "profit-loss":
        for k in ("income", "expense"):
            for r in d[k]:
                print(f"{k:<8} {r['code']}  {r['name']}  {money(r['balance_he'])}")
        print(f"income {money(d['income_total'])}  expense {money(d['expense_total'])}  result {money(d['net'])}")
    elif verb == "sync":
        plans = [p for p in d["plans"] if not p.get("skip")]
        print(f"read {d['read']} documents: " + (f"{len(plans)} of them belong in the books, booked already or not (nothing was booked now)" if d["dry"] else f"{len(d['posted'])} booked, {len(d['skipped'])} left, {len(d['attention'])} for a person"))
    else:
        for k, v in d.items():
            print(f"{k}: {v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)}")


def main(argv, api=API):
    if not argv or argv[0] not in VERBS:
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    as_json, verb = "--json" in argv, argv[0]
    q = parse(verb, [a for a in argv[1:] if a != "--json"])
    code, out = call(VERBS[verb][0], VERBS[verb][1], q, api)
    if as_json:
        print(json.dumps(out, ensure_ascii=False))
    elif out.get("ok"):
        show(verb, out["data"])
    if out.get("ok"):
        return 0
    if not as_json:
        print(f"accounting: {out.get('error')}", file=sys.stderr)
    return 3 if code == 503 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
