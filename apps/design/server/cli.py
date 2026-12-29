"""cli — `dgo design …` inside the app's container, over its own API on loopback (hooks/cli prints the usage)."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import core

API = f"http://127.0.0.1:{os.environ.get('DESIGN_PORT', '8080')}"
STATES = {"open": "פתוח", "sent": "נשלח למימוש", "done": "מומש", "undone": "בוטל"}


def where(pid, key=""):
    """The screen's link, said after a change: it is what the person is sent."""
    link = core.opens(f"{pid}/{key}" if key and key != "*" else pid)
    if link:
        print(f"  {link}")


class Usage(Exception):
    pass


def call(method, path, body=None, raw=False):
    req = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json", "X-Design-By": urllib.parse.quote(os.environ.get("DESIGN_BY", ""))})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            text = r.read().decode("utf-8")
            return text if raw else json.loads(text)["data"]
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read()).get("detail")
        except ValueError:
            said = str(e)
        print(f"design: {said}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as e:
        print(f"design: «עיצוב» does not answer ({e})", file=sys.stderr)
        sys.exit(3)


def p_(pid, *rest):
    return "/api/projects/" + "/".join(urllib.parse.quote(x, safe="") for x in (pid, *rest))


def take(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            raise Usage(f"{name} takes a value")
        v = args[i + 1]
        del args[i:i + 2]
        return v
    return default


def need(args, n, what):
    if len(args) != n:
        raise Usage(what)
    return args


def show_op(o):
    print(f"  {o['id']}  {STATES[o['state']]}  {o['key']}  {o['hint'].get('label') or o['sel'][-60:] or '—'}  {o['prop'] or o['kind']}: {(o['from'] or '—')[:60]} -> {o['to'][:100]}"
          + (f"  «{o['note']}»" if o.get("note") else ""))


def main(argv):
    args = list(argv)
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    note, key, state = take(args, "--note", ""), take(args, "--key"), take(args, "--state")
    verb, args = (args[0], args[1:]) if args else ("list", [])
    out = None
    if verb == "list":
        out = call("GET", "/api/projects")
        if not as_json:
            for p in out["projects"]:
                print(f"{p['id']:<22} {p['name'].get('he', p['id'])} — {p['frames']} מסכים" + (f" · {p['changes']} שינויים ממתינים" if p["changes"] else "") + (f" · מהמוצר ב־{p['at']}" if p["at"] else ""))
    elif verb == "show":
        out = call("GET", p_(*need(args, 1, "show <project>")))
        if not as_json:
            for s in out["sections"]:
                rows = [f for f in out["frames"] if f["section"] == s["id"]]
                print(f"{s['name'].get('he', s['id'])} ({len(rows)})")
                for f in rows:
                    print(f"  {f['key']:<46} {f['name']}  {f['w']}×{f['h']}")
    elif verb == "page":
        print(call("GET", p_(need(args, 2, "page <project> <screen>")[0], "page") + "?key=" + urllib.parse.quote(args[1]), raw=True))
        return 0
    elif verb == "find":
        need(args, 3, "find <project> <screen> <words | .class | #id>")
        out = call("GET", p_(args[0], "find") + "?" + urllib.parse.urlencode({"key": args[1], "q": args[2]}))
        if not as_json:
            for n in out["parts"]:
                print(f"{n['sel']}\n    <{n['tag']} class=\"{n['cls']}\"> {n['text']}")
            if not out["parts"]:
                print("לא נמצא חלק כזה במסך")
    elif verb == "changes":
        if len(args) == 2:
            key = args.pop()
        need(args, 1, "changes <project> [<screen>] [--state open|sent|done|undone]")
        out = call("GET", p_(args[0], "changes") + "?" + urllib.parse.urlencode({k: v for k, v in (("key", key), ("state", state)) if v}))
        if not as_json:
            for o in out["changes"]:
                show_op(o)
            if not out["changes"]:
                print("אין שינויים")
    elif verb in ("set", "text", "hide", "css", "html"):
        shape = {"set": (5, "set <project> <screen> <sel> <css property> <value>"), "text": (4, "text <project> <screen> <sel> <words>"), "hide": (3, "hide <project> <screen> <sel>"),
                 "css": (3, "css <project> <screen | *> <rules>"), "html": (5, "html <project> <screen> <sel> <after|before|in|replace> <HTML>")}[verb]
        need(args, *shape)
        body = {"key": args[1], "note": note, "kind": {"set": "style"}.get(verb, verb)}
        if verb == "css":
            body["to"] = args[2]
        else:
            body["sel"] = args[2]
            if verb == "set":
                body.update(prop=args[3], to=args[4])
            elif verb == "text":
                body["to"] = args[3]
            elif verb == "html":
                if args[3] not in ("after", "before", "in", "replace"):
                    raise Usage(shape[1])
                body.update(prop=args[3], to=args[4])
        out = call("POST", p_(args[0], "changes"), body)
        if not as_json:
            show_op(out)
            where(args[0], args[1])
    elif verb in ("undo", "redo", "done"):
        if len(args) < 2:
            raise Usage(f"{verb} <project> <change id>…")
        out = call("POST", p_(args[0], "turn"), {"ids": args[1:], "state": {"undo": "undone", "redo": "open", "done": "done"}[verb]})
        if not as_json:
            for o in out["changes"]:
                show_op(o)
    elif verb == "copy":
        if len(args) not in (2, 3):
            raise Usage("copy <project> <screen> [<name>]")
        out = call("POST", p_(args[0], "copy"), {"of": args[1], "name": args[2] if len(args) == 3 else ""})
        if not as_json:
            print(f"{out['key']}  {out['name']}")
            where(args[0], out["key"])
    elif verb == "rename":
        need(args, 3, "rename <project> <screen> <name>")
        out = call("POST", p_(args[0], "screen"), {"key": args[1], "name": args[2]})
    elif verb == "remove":
        need(args, 2, "remove <project> <a copied screen>")
        out = call("POST", p_(args[0], "screen"), {"key": args[1], "gone": True})
    elif verb == "refresh":
        out = call("POST", p_(need(args, 1, "refresh <project>")[0], "refresh"), {})
        if not as_json:
            print("הבקשה נרשמה: המסכים יילקחו שוב מהמוצר")
    elif verb == "link":
        if len(args) not in (1, 2):
            raise Usage("link <project> [<screen>]")
        call("GET", p_(args[0], "rev"))
        where(*args)
        return 0
    elif verb == "state":
        got = call("GET", "/api/projects")["projects"]
        print(f"projects {len(got)}\nscreens {sum(p['frames'] for p in got)}\nchanges {sum(p['changes'] for p in got)}")
        return 0
    else:
        raise Usage(f"no such verb: {verb}")
    if as_json:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Usage as e:
        print(f"usage: dgo design {e}", file=sys.stderr)
        sys.exit(2)
