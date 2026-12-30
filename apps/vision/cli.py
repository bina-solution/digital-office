"""cli — «ראייה» from a shell: each verb is one route of vision's own API (vision/app.py). The hooks run THIS file inside
its container (cli.sh), so it needs no address, no key and no rebuild.

    read [--engine local|google] [--again] [--json]   the file's bytes on stdin
    find <file-id> <label> [--json]        jobs        health        cancel <id>        busy

Exit codes: 0 done, 1 failed (the line says why), 2 usage, 3 vision did not answer. `busy`: 0 while it reads, 1 idle.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("VISION_LOCAL", "http://127.0.0.1:8080")
STATUS_HE = {"reading": "נקרא עכשיו", "done": "נקרא", "cancelled": "נעצר", "failed": "נכשל"}


def die(code: int, msg: str) -> None:
    print(f"vision: {msg}", file=sys.stderr)
    sys.exit(code)


def ask(method: str, path: str, body=None, timeout: float = 60) -> dict:
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=body, method=method), timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read()).get("detail")
        except (ValueError, AttributeError):
            why = e.reason
        die(1, f"HTTP {e.code} — {why}")
    except OSError as e:
        die(3, f"{BASE} does not answer ({getattr(e, 'reason', e)})")


def flags(argv: list, known: dict) -> tuple:
    pos, opt, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            if a[2:] not in known:
                die(2, f"unknown flag {a} (this verb takes: {', '.join('--' + k for k in known) or 'none'})")
            if known[a[2:]]:
                i += 1
                if i >= len(argv):
                    die(2, f"{a} needs a value")
                opt[a[2:]] = argv[i]
            else:
                opt[a[2:]] = True
        else:
            pos.append(a)
        i += 1
    return pos, opt


def read(argv: list) -> None:
    pos, o = flags(argv, {"engine": 1, "again": 0, "json": 0})
    if pos:
        die(2, "the file comes on stdin")
    q = {k: v for k, v in (("engine", o.get("engine")), ("again", "1" if o.get("again") else None)) if v}
    job = ask("POST", "/read?" + urllib.parse.urlencode(q), sys.stdin.buffer.read())
    said = time.monotonic()
    while job["status"] == "reading":
        time.sleep(1)
        job = ask("GET", "/job?id=" + job["id"])
        if time.monotonic() - said > 15 and job["status"] == "reading":
            said = time.monotonic()
            print(f"עוד נקרא, {job['ms'] / 1000:.0f} שניות עד עכשיו", file=sys.stderr)
    if job["status"] != "done":
        die(1, f"{STATUS_HE[job['status']]}: {job['error']}")
    if o.get("json"):
        return print(json.dumps(job, ensure_ascii=False))
    print(job["text"])
    print(f"{job['words']} מילים · {job['ms'] / 1000:.1f} שניות · {job['engine']} · file_id {job['file_id']}", file=sys.stderr)


def main() -> None:
    if len(sys.argv) < 2:
        die(2, "a verb: read, find, jobs, health, cancel, busy")
    verb, argv = sys.argv[1], sys.argv[2:]
    if verb == "read":
        return read(argv)
    pos, o = flags(argv, {"json": 0})
    need = {"find": 2, "cancel": 1}.get(verb, 0)
    if len(pos) != need:
        die(2, {"find": "usage: find <file-id> <label>", "cancel": "usage: cancel <id>"}.get(verb, f"{verb} takes nothing"))
    if verb == "busy":
        n = ask("GET", "/health")["reading"]
        if n:
            print(f"«ראייה» קוראת עכשיו: {n}")
        sys.exit(0 if n else 1)
    if verb == "find":
        doc = ask("POST", "/find", json.dumps({"file_id": pos[0], "after": pos[1]}).encode(), 300)
    elif verb == "cancel":
        doc = ask("POST", "/cancel?" + urllib.parse.urlencode({"id": pos[0]}), b"")
    elif verb in ("jobs", "health"):
        doc = ask("GET", "/" + verb)
    else:
        die(2, f"unknown verb {verb!r}")
    if o.get("json") or verb == "cancel":
        print(json.dumps(doc, ensure_ascii=False))
    elif verb == "find":
        got = doc["value"]
        if got is None:
            die(1, f"לא נמצא ערך אחרי «{pos[1]}»")
        print(got if isinstance(got, str) else json.dumps(got, ensure_ascii=False))
    elif verb == "jobs":
        for j in doc["jobs"]:
            print(f"{j['id']}  {STATUS_HE.get(j['status'], j['status'])}  {'מסמך' if j['kind'] == 'pdf' else 'תמונה'}  "
                  f"{j['words'] if j['words'] is not None else '—'} מילים  {(j['ms'] or 0) / 1000:.1f} שניות  {j['engine'] or j['error'] or ''}")
        if not doc["jobs"]:
            print("עוד לא נקרא כלום מאז שהשירות עלה")
    else:
        print(f"מנוע המסמכים: {'עונה' if doc['engine'] == 'up' else 'לא עונה'} · נקראים עכשיו {doc['reading']} מתוך {doc['most_reading']}")


main()
