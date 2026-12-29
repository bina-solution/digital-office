"""cli — «מוצרים» for agents and for the person at the server's shell (DGO-4345).

`hooks/cli` runs THIS file inside the product container (`dcx exec -T product python /app/cli.py <verb> …`), so it
talks to the service on 127.0.0.1 with no address and no key: the DGO's operator.

    list [--json]
    show <product> [<section>] [--json]
    add <id> <name> [--en <name>] [--line <text>] [--json]
    section add <product> <name | kind> [--kind <id>] [--what <text>] [--json]
    item add <product> <section> <text> [--file <path> | --link <url> | --item <REF>] [--state <s>] [--json]
    item state <product> <section> <item id | words of its text> <live|draft|plan|missing> [--json]
    items [--json]
    state
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import core

API = "http://127.0.0.1:8080"
USAGE = ("usage: list · show <product> [<section>] · add <id> <name> [--en N] [--line T] · "
         "section add <product> <name|kind> [--kind K] [--what T] · "
         "item add <product> <section> <text> [--file P | --link U | --item REF] [--state S] · "
         "item state <product> <section> <item> <live|draft|plan|missing> · items · state   (--json on each)")
STATE_HE = {"live": "חי", "draft": "טיוטה", "plan": "מתוכנן", "missing": "חסר"}
KIND_HE = {"file": "קובץ", "link": "קישור", "item": "פריט", "text": ""}


def call(method, path, body=None, timeout=60):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))["data"]
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read().decode("utf-8")).get("detail", f"HTTP {e.code}")
        except ValueError:
            why = f"HTTP {e.code}"
        print(f"product: {why}", file=sys.stderr)
        sys.exit(1)
    except (urllib.error.URLError, OSError) as e:
        print(f"product: the service does not answer ({e})", file=sys.stderr)
        sys.exit(3)


def take(args, flag, default=None):
    if flag not in args:
        return default
    i = args.index(flag)
    if i + 1 >= len(args):
        print(f"product: {flag} needs a value — {USAGE}", file=sys.stderr)
        sys.exit(2)
    value = args[i + 1]
    del args[i:i + 2]
    return value


def usage(why: str) -> int:
    print(f"product: {why} — {USAGE}", file=sys.stderr)
    return 2


def q(s: str) -> str:
    return urllib.parse.quote(s, safe="")


def counts(n: dict) -> str:
    return " · ".join(f"{n[k]} {STATE_HE[k]}" for k in ("live", "draft", "plan", "missing") if n.get(k))


def show_section(s: dict) -> None:
    print(f"  [{s['kind']}] {s['name']['he']}" + (f" — {counts(s['counts'])}" if s["items"] else " — ריק"))
    for i in s["items"]:
        where = i.get("u") or i.get("ref") or ""
        kind = KIND_HE.get(i.get("k", "text"), "")
        print(f"    {i['id']}  {STATE_HE[i['s']]:7} {i['t']}" + (f"  ({kind + ' · ' if kind else ''}{where})"
                                                                     if where else ""))


def main(argv):
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(USAGE)
        return 0
    args = list(argv)
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if not args:
        return usage("a verb is needed")
    verb = args.pop(0)
    noun = ""
    if verb in ("section", "item"):
        if not args:
            return usage(f"{verb} needs a verb")
        noun, verb = verb, args.pop(0)

    if (noun, verb) == ("", "list"):
        if args:
            return usage("list takes no arguments")
        got = call("GET", "/api/products")
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
            return 0
        org = (got["organization"].get("name") or {}).get("he") or "(«זהות» לא ענתה)"
        n = len(got["products"])
        print(f"{org}: " + ("מוצר אחד" if n == 1 else f"{n} מוצרים"))
        for p in got["products"]:
            print(f"· {p['id']:10} {p['name']['he']} — {p['full']} מתוך {len(p['sections'])} מדורים מלאים"
                  + (f"; {counts(p['counts'])}" if counts(p["counts"]) else ""))
        for pr in got["problems"]:
            print(f"! {pr}")
        return 0

    if (noun, verb) == ("", "show"):
        if not 1 <= len(args) <= 2 or any(a.startswith("--") for a in args):
            return usage("show takes a product, and maybe a section")
        got = call("GET", "/api/products/" + q(args[0]))
        secs = got["sections"]
        if len(args) == 2:
            secs = [s for s in secs if s["kind"] == args[1]]
            if not secs:
                print(f"product: אין במוצר «{got['name']['he']}» מדור «{args[1]}» — "
                      + ", ".join(s["kind"] for s in got["sections"]), file=sys.stderr)
                return 1
        if as_json:
            print(json.dumps({**got, "sections": secs}, ensure_ascii=False))
            return 0
        print(f"{got['name']['he']}" + (f" · {got['short']}" if got["short"] and got["short"] != got["name"]["he"]
                                        else "") + (f" — {got['line']}" if got["line"] else ""))
        for s in secs:
            show_section(s)
        return 0

    if (noun, verb) == ("", "add"):
        en, line = take(args, "--en", ""), take(args, "--line", "")
        if len(args) != 2 or any(a.startswith("--") for a in args):
            return usage("add takes an id and a name")
        got = call("POST", "/api/products", {"id": args[0], "name": {"he": args[1], "en": en or args[1]}, "line": line})
        print(json.dumps(got, ensure_ascii=False) if as_json else f"נוסף המוצר «{got['name']['he']}» ({got['id']})")
        return 0

    if (noun, verb) == ("section", "add"):
        kind, what = take(args, "--kind", ""), take(args, "--what", "")
        if len(args) > 2 or (len(args) < 2 and not kind) or not args or any(a.startswith("--") for a in args):
            return usage("section add takes a product and a name (or --kind)")
        got = call("POST", f"/api/products/{q(args[0])}/sections",
                   {"name": args[1] if len(args) > 1 else "", "kind": kind, "what": what})
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
            return 0
        print(f"ל«{got['name']['he']}» יש עכשיו {len(got['sections'])} מדורים: "
              + ", ".join(f"{s['name']['he']} ({s['kind']})" for s in got["sections"]))
        return 0

    if (noun, verb) == ("item", "add"):
        f, link, ref, s = take(args, "--file"), take(args, "--link"), take(args, "--item"), take(args, "--state", "plan")
        if len([x for x in (f, link, ref) if x]) > 1:
            return usage("an item is one of --file, --link, --item (or a line of text)")
        if len(args) != 3 or any(a.startswith("--") for a in args):
            return usage("item add takes a product, a section and a text")
        body = {"t": args[2], "s": s, "k": "file" if f else "link" if link else "item" if ref else "text"}
        if f or ref:
            body["ref"] = f or ref
        if link:
            body["u"] = link
        got = call("POST", f"/api/products/{q(args[0])}/sections/{q(args[1])}/items", body)
        print(json.dumps(got, ensure_ascii=False) if as_json
              else f"נוסף {got['item']['id']} ל{got['product']}/{got['section']}: {got['item']['t']} "
                   f"({STATE_HE[got['item']['s']]})")
        return 0

    if (noun, verb) == ("item", "state"):
        if len(args) != 4 or any(a.startswith("--") for a in args):
            return usage("item state takes a product, a section, an item and a state")
        got = call("PATCH", f"/api/products/{q(args[0])}/sections/{q(args[1])}/items/{q(args[2])}", {"s": args[3]})
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
            return 0
        it = got["item"]
        print(f"«{it['t']}»: " + (f"{STATE_HE[got['was']]} ← {STATE_HE[it['s']]}" if got["changed"]
                                  else f"כבר {STATE_HE[it['s']]}, לא שונה"))
        return 0

    if (noun, verb) == ("", "items"):
        if args:
            return usage("items takes no arguments")
        got = call("GET", "/api/items")["items"]
        if as_json:
            print(json.dumps({"items": got}, ensure_ascii=False))
            return 0
        for i in got:
            print(f"{i['key']:34} {STATE_HE[i['s']]:7} {i['t']}")
        return 0

    if (noun, verb) == ("", "state"):
        # counts only, for a data move's before/after (hooks/state): read here, from the files, not over HTTP —
        # it must answer for a store whose server is starting
        cat = core.Catalog(os.environ.get("PRODUCT_SEEDS", "/products"),
                           core.Store(os.environ.get("PRODUCT_STORE", "/data/catalog.json")))
        print("\n".join(cat.state_lines()))
        return 0

    return usage(f"unknown verb «{' '.join(x for x in (noun, verb) if x)}»")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
