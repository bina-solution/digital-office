"""cli — morning at the DGO's shell: ./dgo morning <verb> (== ./dgo docs-morning-api-client <verb>).

The hooks pipe THIS file into the app's own container, where it calls the service on 127.0.0.1:8965 — the routes the
screen calls. `prepare` and `verify` are hook names the platform runs by itself, so the shell says draft and check. It never sees morning's key: the service leases it per call. Every verb takes --json.

    status [--check]                       which account, is the key right, who may approve, what waits
    documents [--type T] [--status S] [--from D] [--to D] [--name N] [--number N] [--q TEXT] [--page P] [-n N]
    document <id>                          one document, with its links
    clients [TEXT] [--page P] [-n N]       the customers
    client-add <name> [--tax-id T] [--email E] [--phone P] [--address A] [--city C] --approved-by WHO
    expenses | payments [--from D] [--to D] [--page P] [-n N]

    draft --type T (--client NAME [--tax-id N] | --client-id ID) --row "text | quantity | price [| included|exempt]"…
            [--pay "transfer | amount [| date]"]… [--date D] [--due D] [--remarks TEXT] [--link ID]… [--send-to MAIL]…
            [--ref R]                      NOTHING IS CREATED: the sums, what will be mailed, the PDF, and a CODE
    draft --cancels <document id>          the same, for the whole cancelling credit note of an invoice
    draft -                                the same, a JSON request on stdin
    drafts [<id>]                          what was prepared, and what became of it
    issue <id> --code CODE --approved-by WHO --words "what they said" [--again]
                                           creates the REAL document. OUTWARD: only on a person's yes to that code.
                                           --again: a second document like one already issued, on a yes to a second one
    check <id>                             a document that was sent and got no answer: did morning make it?
          [(--is <document id> | --none) --approved-by WHO]     what a person who looked in morning found
    withdraw <id>                          drop a prepared document

A payment is cash, cheque, card, transfer, paypal, app or withholding. Expenses are listed by the month they were reported
in: --from and --to are the first of a month. A document here is in shekels.
T is QUOTE, ORDER, SHIPMENT, RETURN_NOTE, PAYMENT_REQUEST, INVOICE, INVOICE_RECEIPT, CREDIT_NOTE, RECEIPT.
Exit status: 0 done, 1 refused (the line says why), 2 usage, 3 not reachable (the app or morning).
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = (os.environ.get("DOCS_MORNING_API") or "http://127.0.0.1:8965").rstrip("/")
STATE_HE = {"prepared": "ממתין לאישור", "issuing": "נשלח עכשיו", "issued": "הופק", "refused": "נדחה", "unverified": "אין תשובה, לבדוק", "not_created": "לא נוצר",
            "expired": "פג", "withdrawn": "בוטל", "open": "פתוח", "closed": "סגור", "cancels": "מבטל", "cancelled": "בוטל"}
#: verb -> the flags it takes: name -> (field, how many: 1 a value, 0 a switch, 2 repeated)
LIST = {"--from": ("from", 1), "--to": ("to", 1), "--page": ("page", 1), "-n": ("n", 1)}
FLAGS = {
    "status": {"--check": ("check", 0)}, "document": {}, "drafts": {"-n": ("n", 1), "--page": ("page", 1), "--state": ("state", 1)}, "check": {"--is": ("document", 1), "--none": ("none", 0), "--approved-by": ("approved_by", 1)}, "withdraw": {}, "expenses": LIST, "payments": LIST,
    "documents": {**LIST, "--type": ("type", 1), "--status": ("status", 1), "--name": ("name", 1), "--number": ("number", 1), "--q": ("q", 1), "--client": ("client", 1)},
    "clients": {"--page": ("page", 1), "-n": ("n", 1)},
    "client-add": {"--tax-id": ("tax_id", 1), "--email": ("emails", 2), "--phone": ("phone", 1), "--address": ("address", 1), "--city": ("city", 1), "--approved-by": ("approved_by", 1)},
    "draft": {"--type": ("type", 1), "--client": ("client", 1), "--client-id": ("client_id", 1), "--tax-id": ("tax_id", 1), "--row": ("rows", 2), "--pay": ("payments", 2),
                "--date": ("date", 1), "--due": ("due", 1), "--remarks": ("remarks", 1), "--link": ("links", 2), "--send-to": ("send_to", 2), "--ref": ("ref", 1), "--cancels": ("cancels", 1)},
    "issue": {"--code": ("code", 1), "--approved-by": ("approved_by", 1), "--words": ("words", 1), "--again": ("again", 0)},
}
#: how many plain words a verb takes: (least, most)
WORDS = {"document": (1, 1), "clients": (0, 1), "client-add": (1, 1), "draft": (0, 1), "drafts": (0, 1), "issue": (1, 1), "check": (1, 1), "withdraw": (1, 1)}


def stop(code, words):
    print("morning: " + words, file=sys.stderr)
    sys.exit(code)


def call(path, body=None):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(), headers={} if body is None else {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read())
        except ValueError:
            doc = {"error": f"HTTP {e.code}", "state": "error"}
        return {"ok": False, "http": e.code, **doc}
    except (urllib.error.URLError, OSError) as e:
        stop(3, f"the app did not answer at {API}: {e}")


def parse(verb, args):
    got, words = {}, []
    while args:
        a = args.pop(0)
        if a in FLAGS[verb]:
            name, many = FLAGS[verb][a]
            if many and not args:
                stop(2, f"{verb}: {a} needs a value")
            v = args.pop(0) if many else "1"
            got[name] = got.get(name, []) + [v] if many == 2 else v
        elif a.startswith("-") and a != "-":
            stop(2, f"{verb}: unknown flag {a}   (./dgo morning --help)")
        else:
            words.append(a)
    least, most = WORDS.get(verb, (0, 0))
    if not least <= len(words) <= most:
        stop(2, f"{verb}: {least if least == most else f'{least}–{most}'} plain argument(s), {len(words)} given   (./dgo morning --help)")
    return got, words


def cells(text, names):
    parts = [p.strip() for p in text.split("|")]
    if len(parts) < 2 or len(parts) > len(names):
        stop(2, f"«{text}»: {' | '.join(names)}")
    return {k: v for k, v in zip(names, parts) if v}


def request_of(got, words):
    """The prepare request, from the flags or from stdin. The service checks it; nothing is guessed here."""
    if words == ["-"]:
        if got:
            stop(2, "draft -: everything stands in the JSON on stdin, no flag beside it")
        try:
            return json.load(sys.stdin)
        except ValueError:
            stop(2, "draft: stdin is not JSON")
    if words:
        stop(2, "draft: its only plain argument is - (JSON on stdin)")
    ask = {k: v for k, v in got.items() if k in ("type", "date", "due", "remarks", "links", "send_to", "ref", "cancels")}
    who = {k: v for k, v in (("id", got.get("client_id")), ("name", got.get("client")), ("tax_id", got.get("tax_id"))) if v}
    if who:
        ask["client"] = who
    if got.get("rows"):
        ask["rows"] = [cells(r, ("description", "quantity", "price", "vat")) for r in got["rows"]]
    if got.get("payments"):
        ask["payments"] = [cells(p, ("by", "amount", "date")) for p in got["payments"]]
    return {**ask, "caller": "cli"}


def money(v, cur="ILS"):
    return f"{float(v or 0):,.2f} {'₪' if cur == 'ILS' else cur}"


def show_prepared(r):
    d = r["document"]
    print(f"{r['id']}  {d['type_he']}  {(d.get('client') or {}).get('name') or ''}  {money(d['total'], d['currency'])}  {STATE_HE.get(r['state'], r['state'])}" + (f"  {r['number']}" if r.get("number") else ""))


def show(verb, d):
    if verb == "status":
        c = d["check"]
        print(f"morning, {d['environment']}: " + (f"the key is right, {c['documents']} documents" if c["ok"] else f"{c['state']} — {c['error']}"))
        print("approvers: " + (", ".join(d["approvers"]) or ("anyone (sandbox)" if d["environment"] == "sandbox" else "nobody: nothing can be issued")))
        print(f"waiting for a yes: {d['waiting']['prepared']}   sent with no answer: {d['waiting']['unverified']}")
    elif verb == "documents":
        for x in d["rows"]:
            print(f"{x['date']}  {x['type_he']} {x['number']}  {(x.get('client') or {}).get('name') or ''}  {money(x['total'], x.get('currency') or 'ILS')}  {STATE_HE.get(x.get('status'), x.get('status'))}  {x['id']}")
        print(f"{len(d['rows'])} of {d['total']}")
    elif verb == "clients":
        for x in d["rows"]:
            print(f"{x['name']}  {x.get('tax_id') or '-'}  {', '.join(x['emails']) or '-'}  {x['id']}")
        print(f"{len(d['rows'])} of {d['total']}")
    elif verb == "drafts" and "rows" in d:
        for r in d["rows"]:
            show_prepared(r)
    elif verb in ("draft", "drafts", "issue", "check", "withdraw"):
        show_prepared(d)
        v = d["document"]
        if d["state"] == "prepared":
            who = v.get("client") or {}
            print(f"  dated {v['date']}" + (f", due {v['due']}" if v.get("due") else "") + f"   tax id {who.get('tax_id') or '-'}   in {'Hebrew' if v['lang'] == 'he' else 'English'}")
            if v.get("cancels"):
                print(f"  cancels number {v['cancels_number']}")
            for r in v["rows"]:
                print(f"  · {r['description']}   {r['quantity']:g} × {money(r['price'], v['currency'])}   VAT {r['vat']}")
            for p in v["payments"]:
                print(f"  paid: {p['by']}   {money(p['amount'], v['currency'])}   {p['date']}")
            for k in ("description", "remarks"):
                if v.get(k):
                    print(f"  {k}: {v[k]}")
            print(f"  before VAT {money(v['net'], v['currency'])}   without VAT {money(v['exempt'], v['currency'])}   VAT {money(v['vat'], v['currency'])}   TOTAL {money(v['total'], v['currency'])}")
            print(f"  mailed to: {', '.join(v['will_mail']) or 'nobody'}")
            print(f"  the PDF: /a/docs-morning{d['preview']}")
            for w in v["warnings"]:
                print("  ! " + w)
            print(f"  NOT created. Show it to a person; on their yes:\n  ./dgo morning issue {d['id']} --code {d['code']} --approved-by \"…\" --words \"…\"")
        for k, u in (d.get("links") or {}).items():
            print(f"  {k}: {u}")
    else:
        print(json.dumps(d, ensure_ascii=False, indent=1))


def main(argv):
    if not argv or argv[0] in ("-h", "--help") or "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0 if argv else 2
    as_json = "--json" in argv
    verb, args = argv[0], [a for a in argv[1:] if a != "--json"]
    if verb not in FLAGS:
        stop(2, f"unknown verb {verb}   (./dgo morning --help)")
    got, words = parse(verb, args)
    q = lambda v: urllib.parse.quote(v, safe="")
    if verb == "draft":
        out = call("/api/prepare", request_of(got, words))
    elif verb == "issue":
        out = call("/api/issue", {"prepared": words[0], **got})
    elif verb in ("check", "withdraw"):
        out = call("/api/" + {"check": "verify"}.get(verb, verb), {"prepared": words[0], **got})
    elif verb == "client-add":
        out = call("/api/clients", {"name": words[0], **got})
    else:
        base = {"document": "documents", "drafts": "prepared"}.get(verb, verb)
        if verb == "clients" and words:
            got["q"], words = words[0], []
        out = call(f"/api/{base}" + "".join("/" + q(w) for w in words) + ("?" + urllib.parse.urlencode(got) if got else ""))
    if as_json:
        print(json.dumps(out, ensure_ascii=False))
    elif out.get("ok"):
        show(verb, out["data"])
    if out.get("ok"):
        return 0
    if not as_json:
        print(f"morning: {out.get('error')}   [{out.get('state')}]", file=sys.stderr)
        for x in out.get("documents") or []:
            print(f"  number {x['number']}   {money(x['total'])}   {x['id']}", file=sys.stderr)
    return 2 if out.get("http") == 400 else 3 if out.get("state") in ("unreachable", "no_answer", "vault_unreachable") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
