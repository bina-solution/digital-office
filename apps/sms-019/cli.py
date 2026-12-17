"""cli — «019sms» at the office's shell: ./dgo 019sms <verb> (== ./dgo sms-019 <verb>).

The hooks pipe THIS file into the app's own container, where it calls the service on 127.0.0.1:8019 — the
same routes the screen calls. It never sees the 019 token: the service leases it per call.

    status [--check] [--json]              the key (set? checked?), the balance, what was sent
    send <phone> "<text>" [--ref R] [--test] [--json]
                                           ONE SMS to ONE number. --test asks 019's /api/test: nothing is sent
    history [-n N] [--phone P] [--json]    what was sent, newest first
    flow                                   see hooks/flow (the event stream, live)

    balance                                SMS, international, WhatsApp credits
    campaign list [--state S] | preview … | send … | cancel <id> --confirm --reason R
                                           to several / scheduled / bulk: --phones "05…,05…" or --lists 1,2 with
                                           --text "…", or --bulk - (JSON [{"phone","text"}] on stdin);
                                           [--at YYYY-MM-DDTHH:MM] [--name N] [--unsubscribe link|reply] [--test];
                                           send also takes --confirm <count> (the number preview said) and --key K
    report dlr|incoming [--from D] [--to D]
    contacts list | show <id> | new <name> --phones P | add <id> --phones P
             | rm <id> --phones P --confirm --reason R | delete <id> --confirm --reason R
    blacklist list [--from D] [--to D] | add --phones P --confirm | rm --phones P --reason R --confirm
    sender list [--subs] | verify --phones P --confirm
    birthday list | edit <id> "<text>" --confirm
    subaccounts                            the sub-accounts' balances (read only)
    whatsapp status | templates <whatsapp number>
             | text <from> <to> "<text>" --confirm 1 | template <from> <to> <id> [--var V]… --confirm 1
    otp send <phone> [--channel sms|whatsapp] --confirm 1 [--test] | validate <phone> (the code on stdin)
    email                                  what is missing for e-mail

    Every changing verb but a WhatsApp one takes --test, and every send takes --key (made where none is given).

Exit status: 0 done, 1 refused (the line says why), 2 usage, 3 not reachable (the app or 019).
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = (os.environ.get("SMS019_API") or "http://127.0.0.1:8019").rstrip("/")

STATES_HE = {"sent": "נשלח", "delivered": "הגיע ליעד", "undelivered": "לא הגיע ליעד", "failed": "נכשל",
             "test": "בדיקה (לא נשלח)", "sent_no_receipt": "נשלח, ללא אישור מסירה", "sending": "בשליחה",
             "pending": "ממתין לאישור", "scheduled": "מתוזמן", "cancelled": "בוטל", "unknown": "לא ידוע אם נשלח"}


def call(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {"ok": False, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError) as e:
        print(f"019sms: the app did not answer at {API}: {e}", file=sys.stderr)
        sys.exit(3)


def take(args, name, has_value=True):
    if name not in args:
        return None
    i = args.index(name)
    if not has_value:
        del args[i]
        return True
    if i + 1 >= len(args):
        print(f"019sms: {name} needs a value", file=sys.stderr)
        sys.exit(2)
    v = args[i + 1]
    del args[i:i + 2]
    return v


def refuse_unknown(args, verb):
    for a in args:
        if a.startswith("-"):
            print(f"019sms {verb}: unknown flag {a}", file=sys.stderr)
            sys.exit(2)


def line(m):
    when = (m.get("at") or "").replace("T", " ")[:16]
    st = STATES_HE.get(m.get("state"), m.get("state"))
    extra = f"  ({m['error']})" if m.get("error") else (f"  ({m['dlr_text']})" if m.get("dlr_text") else "")
    ref = f"  [{m['ref']}]" if m.get("ref") else ""
    return f"{when}  {m.get('phone')}  {st}{extra}{ref}  {m.get('id')}"


#: verb -> its nouns; a verb with "" takes none
AREA = {"balance": [""], "campaign": ["list", "preview", "send", "cancel"], "report": ["dlr", "incoming"],
        "contacts": ["list", "show", "new", "add", "rm", "delete"], "blacklist": ["list", "add", "rm"],
        "sender": ["list", "verify"], "birthday": ["list", "edit"], "subaccounts": [""],
        "whatsapp": ["status", "templates", "text", "template"], "otp": ["send", "validate"], "email": [""]}
#: the flags a call may carry: name -> has a value
FLAGS = {"--phones": 1, "--lists": 1, "--text": 1, "--bulk": 1, "--at": 1, "--name": 1, "--unsubscribe": 1, "--key": 1,
         "--from": 1, "--to": 1, "--state": 1, "--reason": 1, "--channel": 1, "--ref": 1, "--test": 0, "--subs": 0}
TAKES = {("campaign", "list"): "--state", ("campaign", "preview"): "--phones --lists --text --bulk --at --name --unsubscribe",
         ("campaign", "send"): "--phones --lists --text --bulk --at --name --unsubscribe --key --test --ref",
         ("campaign", "cancel"): "--reason --test", ("report", "dlr"): "--from --to", ("report", "incoming"): "--from --to",
         ("contacts", "new"): "--phones --test", ("contacts", "add"): "--phones --test",
         ("contacts", "rm"): "--phones --reason --test", ("contacts", "delete"): "--reason --test",
         ("blacklist", "list"): "--from --to", ("blacklist", "add"): "--phones --test",
         ("blacklist", "rm"): "--phones --reason --test", ("sender", "list"): "--subs",
         ("sender", "verify"): "--phones --test", ("birthday", "edit"): "--test", ("whatsapp", "text"): "--key --ref",
         ("whatsapp", "template"): "--key --ref", ("otp", "send"): "--channel --key --test",
         ("otp", "validate"): "--channel --test"}
#: how many plain words the call takes, and which ones must say --confirm
PLAIN = {("campaign", "cancel"): 1, ("contacts", "show"): 1, ("contacts", "new"): 1, ("contacts", "add"): 1,
         ("contacts", "rm"): 1, ("contacts", "delete"): 1, ("birthday", "edit"): 2, ("whatsapp", "templates"): 1,
         ("whatsapp", "text"): 3, ("whatsapp", "template"): 3, ("otp", "send"): 1, ("otp", "validate"): 1}
COUNTED = {("campaign", "send"), ("whatsapp", "text"), ("whatsapp", "template"), ("otp", "send")}
CONFIRMED = {("campaign", "cancel"), ("contacts", "rm"), ("contacts", "delete"), ("blacklist", "add"),
             ("blacklist", "rm"), ("sender", "verify"), ("birthday", "edit")}
REASONED = {("campaign", "cancel"), ("contacts", "rm"), ("contacts", "delete"), ("blacklist", "rm")}


def usage(words):
    print(words, file=sys.stderr)
    sys.exit(2)


def area(verb, args, as_json):
    """The personal area: one route per call (area.py ROUTES)."""
    nouns = AREA[verb]
    noun = "" if nouns == [""] else (args.pop(0) if args else "")
    if noun not in nouns:
        usage(f"usage: ./dgo 019sms {verb} " + "|".join(nouns) + "   (./dgo 019sms --help)")
    at, opt, body = (verb, noun), {}, {}
    if at in COUNTED or at in CONFIRMED:
        sure = take(args, "--confirm", has_value=at in COUNTED)
        if at in COUNTED:
            if sure is None or not sure.isdigit():
                usage(f"019sms {verb} {noun}: --confirm <count> is needed, the number of recipients")
            body["confirm"] = int(sure)
        elif not sure:
            usage(f"019sms {verb} {noun}: --confirm is needed")
        else:
            body["confirm"] = True
    variables = []
    while at == ("whatsapp", "template") and "--var" in args:
        variables.append(take(args, "--var"))
    for f in TAKES.get(at, "").split():
        opt[f[2:]] = take(args, f, has_value=bool(FLAGS[f]))
    refuse_unknown(args, f"{verb} {noun}".strip())
    if len(args) != PLAIN.get(at, 0):
        usage(f"019sms {verb} {noun}: {PLAIN.get(at, 0)} argument(s) are needed, {len(args)} given   (./dgo 019sms --help)")
    if at in REASONED and not opt.get("reason"):
        usage(f"019sms {verb} {noun}: --reason is needed")
    phones = [p.strip() for p in (opt.get("phones") or "").replace("\n", ",").split(",") if p.strip()]
    if opt.get("test"):
        body["test"] = True
    if opt.get("reason"):
        body["reason"] = opt["reason"]
    if at in COUNTED:
        body.update(idempotency_key=opt.get("key") or "cli-" + uuid.uuid4().hex, caller="cli")
        if opt.get("ref"):
            body["ref"] = opt["ref"]
    dates = {k: opt[k] for k in ("from", "to", "state") if opt.get(k)}
    get = None
    if verb == "campaign" and noun in ("preview", "send"):
        body.update({k: opt[k] for k in ("at", "name", "unsubscribe") if opt.get(k)})
        if opt.get("bulk"):
            if opt["bulk"] != "-":
                usage("019sms campaign: --bulk - reads JSON from stdin")
            try:
                body["messages"] = json.load(sys.stdin)
            except ValueError:
                usage("019sms campaign: stdin is not JSON")
        else:
            body["text"] = opt.get("text") or ""
            body["phones"] = phones
            if opt.get("lists"):
                body["lists"] = [x.strip() for x in opt["lists"].split(",") if x.strip()]
        path = f"/api/sms/{noun}"
    elif at == ("campaign", "cancel"):
        path = "/api/campaigns/cancel"
        body["campaign_id" if args[0].isdigit() else "id"] = args[0]
    elif verb == "contacts" and noun in ("new", "add", "rm", "delete"):
        if noun == "new":
            path, body["name"] = "/api/lists", args[0]
        else:
            path = f"/api/lists/{urllib.parse.quote(args[0], safe='')}/" + {"rm": "remove"}.get(noun, noun)
        if noun in ("new", "add"):
            body["contacts"] = phones
        elif noun == "rm":
            body["phones"] = phones
    elif verb == "blacklist" and noun != "list":
        path, body["phones"] = "/api/blacklist/" + {"rm": "remove"}.get(noun, noun), phones
    elif at == ("sender", "verify"):
        path, body["phones"] = "/api/senders/verify", phones
    elif at == ("birthday", "edit"):
        path = "/api/birthday/edit"
        body.update(id=args[0], message=args[1])
    elif at == ("whatsapp", "text"):
        path = "/api/whatsapp/text"
        body.update(source=args[0], phone=args[1], text=args[2])
    elif at == ("whatsapp", "template"):
        path = "/api/whatsapp/template"
        body.update(source=args[0], phone=args[1], template_id=args[2], variables=variables)
    elif verb == "otp":
        path = f"/api/otp/{noun}"
        body["phone"] = args[0]
        if opt.get("channel"):
            body["channel"] = opt["channel"]
        if noun == "validate":                               # a code never crosses a command line
            body["code"] = sys.stdin.readline().strip()
    else:
        get = {"balance": "/api/balance", "campaign": "/api/campaigns", "report": f"/api/reports/{noun}",
               "contacts": "/api/lists", "blacklist": "/api/blacklist", "sender": "/api/senders",
               "birthday": "/api/birthday", "subaccounts": "/api/subaccounts", "email": "/api/email",
               "whatsapp": "/api/whatsapp"}[verb]
        if at == ("contacts", "show"):
            get += "/" + urllib.parse.quote(args[0], safe="")
        if at == ("whatsapp", "templates"):
            get, dates = get + "/templates", {"phone": args[0]}
        if opt.get("subs"):
            dates["subs"] = "1"
        path = get + ("?" + urllib.parse.urlencode(dates) if dates else "")
    code, doc = call("GET", path) if get else call("POST", path, body)
    if as_json:
        print(json.dumps(doc, ensure_ascii=False))
    elif doc.get("ok"):
        show(doc.get("data"), doc.get("duplicate"))
    else:
        print(f"not done — {doc.get('state')}: {doc.get('error')}", file=sys.stderr)
    if doc.get("ok"):
        return 0
    return 3 if doc.get("state") in ("unreachable", "vault_unreachable") else (2 if code in (400, 404) else 1)


def show(data, duplicate=False):
    """A line per thing: «name value» of what the answer holds."""
    def flat(r):
        return "  ".join(f"{k} {STATES_HE.get(v, v) if k == 'state' else (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)}"
                         for k, v in r.items() if v not in (None, "", [], {}))
    if duplicate:
        print("(this key was already used: nothing was sent again)", file=sys.stderr)
    if isinstance(data, list):
        print("\n".join(flat(r) for r in data) if data else "none")
    elif isinstance(data, dict):
        members = data.get("members")
        print("\n".join(m["phone"] for m in members) if members is not None else flat(data))
    else:
        print(data)


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    verb, args = argv[0], list(argv[1:])
    as_json = bool(take(args, "--json", has_value=False))

    if verb == "status":
        force = bool(take(args, "--check", has_value=False))
        refuse_unknown(args, verb)
        code, doc = call("GET", "/api/status" + ("?check=1" if force else ""))
        if as_json:
            print(json.dumps(doc, ensure_ascii=False))
            return 0 if doc.get("ok") else 1
        d = doc.get("data") or {}
        cred, chk = d.get("credential") or {}, d.get("check") or {}
        if cred.get("set"):
            print(f"key        set — user {cred.get('username')}, sender «{cred.get('sender')}»")
        else:
            why = ", ".join(cred.get("missing") or []) or cred.get("error") or cred.get("state")
            print(f"key        NOT SET ({why}) — fill «{cred.get('connection')}» once in חיבורים ומפתחות")
        if chk.get("ok"):
            bal = chk.get("balance") or {}
            print(f"checked    yes, {chk.get('at')} — balance {bal.get('sms')} SMS, international {bal.get('international')}")
        else:
            print(f"checked    no — {chk.get('state')}: {chk.get('error')}")
        counts = d.get("counts") or {}
        print("messages   " + (", ".join(f"{STATES_HE.get(k, k)} {v}" for k, v in sorted(counts.items())) or "none yet"))
        dlr = d.get("dlr") or {}
        if dlr.get("at"):
            print(f"receipts   last asked {dlr.get('at')}: {dlr.get('updated')} of {dlr.get('asked')} updated"
                  + (f" — {dlr['error']}" if dlr.get("error") else ""))
        return 0 if chk.get("ok") else 1

    if verb == "send":
        ref = take(args, "--ref")
        source = take(args, "--source")
        test = bool(take(args, "--test", has_value=False))
        refuse_unknown(args, verb)
        if len(args) != 2:
            print('usage: ./dgo 019sms send <phone> "<text>" [--source VERIFIED] [--ref R] [--test] [--json]', file=sys.stderr)
            return 2
        code, doc = call("POST", "/api/send", {"phone": args[0], "text": args[1], "ref": ref or "",
                                               "caller": "cli", "test": test, "source": source or ""})
        if as_json:
            print(json.dumps(doc, ensure_ascii=False))
        elif doc.get("ok"):
            m = doc.get("data") or {}
            print(("019 answered the TEST (nothing was sent): " if test else "sent: ") + line(m)
                  + (f"  shipment {m['shipment_id']}" if m.get("shipment_id") else ""))
        else:
            print(f"not sent — {doc.get('state')}: {doc.get('error')}", file=sys.stderr)
        if doc.get("ok"):
            return 0
        return 3 if doc.get("state") in ("unreachable", "vault_unreachable") else (2 if code == 400 else 1)

    if verb == "history":
        n = take(args, "-n") or "20"
        phone = take(args, "--phone")
        refuse_unknown(args, verb)
        if args or not n.isdigit():
            print("usage: ./dgo 019sms history [-n N] [--phone P] [--json]", file=sys.stderr)
            return 2
        q = f"?n={n}" + (f"&phone={urllib.request.quote(phone)}" if phone else "")
        code, doc = call("GET", "/api/history" + q)
        if as_json:
            print(json.dumps(doc, ensure_ascii=False))
        elif doc.get("ok"):
            rows = doc.get("data") or []
            print("\n".join(line(m) for m in rows) if rows else "nothing sent yet")
        else:
            print(f"history: {doc.get('error')}", file=sys.stderr)
        return 0 if doc.get("ok") else (2 if code == 400 else 1)

    if verb in AREA:
        return area(verb, args, as_json)

    print(f"019sms: unknown verb {verb!r} ({', '.join(['status', 'send', 'history', 'flow', *AREA])})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
