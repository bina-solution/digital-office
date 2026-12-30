"""cli — whoever runs the network of Sky City (`./dgo skycity-net …` runs this inside the container)."""
import json
import os
import sys
import urllib.error
import urllib.request

API = f"http://127.0.0.1:{os.environ.get('SKYCITY_NET_PORT', '8962')}/api/accounts"
USAGE = "usage: list [--json] · open <account> [<number>] · close <account> · remove <account>"


def call(path: str = "", body=None) -> dict:
    req = urllib.request.Request(API + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"skycity-net: {json.loads(e.read()).get('detail', e.code)}")
    except OSError as e:
        print(f"skycity-net: the network does not answer ({e})", file=sys.stderr)
        sys.exit(3)


def line(a: dict) -> str:
    state = "על הרחוב" if a["open"] and a["published"] else "ממתין לאישור" if a["published"] else "לא מפורסם"
    return f"{a['plot'] or '—':>4}  {a['id']:<20} {state:<13} {'' if 'up' not in a else 'עונה    ' if a['up'] else 'לא עונה '} {' · '.join(filter(None, (a['he'], a['en'], a['door'])))}"


def main(args: list[str]) -> None:
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if args == ["list"] or not args:
        rows = call()["accounts"]
        print(json.dumps(rows, ensure_ascii=False) if as_json else "\n".join(line(a) for a in sorted(rows, key=lambda a: a["plot"] or 9999)) if rows else "אין עדיין חשבונות")
    elif args[0] in ("open", "close", "remove") and len(args) in ((2, 3) if args[0] == "open" else (2,)) and (len(args) == 2 or args[2].isdigit()):
        got = call(f"/{args[1]}/{args[0]}", {"plot": int(args[2])} if len(args) == 3 else {})
        print(json.dumps(got, ensure_ascii=False) if as_json else f"{args[1]} הוסר מהרשת" if args[0] == "remove" else line(got))
    else:
        print(USAGE, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv[1:])
