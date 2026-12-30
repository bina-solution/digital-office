"""cli — «מוזיקה» from a shell: each verb is one route of music's own API (music/app.py). The hooks run THIS file inside
its container (cli.sh), so it needs no address, no key and no rebuild.

    make "<description>" [--seconds N] [--bpm N] [--seed N] [--json]     the job; with --wait its WAV on stdout when ready
    audio <id>    jobs    health    cancel <id>    busy

The report goes to stderr where the audio goes to stdout. Every other verb takes --json: one JSON object on stdout.
Exit codes: 0 done, 1 failed (the line says why), 2 usage, 3 music did not answer. `busy`: 0 while it makes, 1 idle.
"""
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("MUSIC_LOCAL", "http://127.0.0.1:8080")
STATUS_HE = {"waiting": "ממתין", "making": "נוצר עכשיו", "done": "מוכן", "failed": "נכשל", "cancelled": "נעצר"}


def die(code: int, msg: str) -> None:
    print(f"music: {msg}", file=sys.stderr)
    sys.exit(code)


def ask(method: str, path: str, doc=None):
    """The open answer of one route; a refusal is said and ends the program."""
    body = None if method == "GET" else json.dumps(doc or {}).encode()
    req = urllib.request.Request(BASE + path, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read()).get("detail")
        except (ValueError, AttributeError):
            why = e.reason
        die(1, f"HTTP {e.code} — {why}")
    except OSError as e:
        die(3, f"{BASE} does not answer ({getattr(e, 'reason', e)})")


def get(path: str, method: str = "GET", doc=None) -> dict:
    with ask(method, path, doc) as r:
        return json.loads(r.read())


def line(j: dict) -> str:
    took = f" · {j['made_seconds']:.0f} שנ׳ יצירה" if j["made_seconds"] is not None else ""
    return f"{j['id']}  {STATUS_HE.get(j['status'], j['status'])}  {j.get('length') or j['seconds']} שנ׳{took}{' — ' + j['error'] if j['error'] else ''}"


def audio(job_id: str) -> None:
    with ask("GET", f"/jobs/{urllib.parse.quote(job_id, safe='')}/audio") as r:
        shutil.copyfileobj(r, sys.stdout.buffer)
        # `length` is what is left of the Content-Length: a service that went away in the middle ends the copy quietly
        if r.length:
            die(3, f"the piece stopped {r.length} bytes before its end")


def make(pos: list, o: dict) -> None:
    doc = {"caption": pos[0]}
    for k in ("seconds", "bpm", "seed"):
        if k in o:
            if not o[k].isdigit():
                die(2, f"--{k} is a whole number, not {o[k]!r}")
            doc[k] = int(o[k])
    job = get("/make", "POST", doc)
    if not o.get("wait"):
        return print(json.dumps(job, ensure_ascii=False) if o.get("json") else line(job))
    print(line(job), file=sys.stderr, flush=True)
    while job["status"] in ("waiting", "making"):
        time.sleep(3)
        job = get("/jobs/" + job["id"])
    print(json.dumps(job, ensure_ascii=False) if o.get("json") else line(job), file=sys.stderr, flush=True)
    if job["status"] != "done":
        sys.exit(1)
    audio(job["id"])


VERBS = {"make": 1, "audio": 1, "cancel": 1, "jobs": 0, "health": 0, "busy": 0}


def main() -> None:
    verb, argv = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if verb not in VERBS:
        die(2, f"a verb: {', '.join(VERBS)}")
    pos, o, takes = [], {}, {"json": 0} | ({"seconds": 1, "bpm": 1, "seed": 1, "wait": 0} if verb == "make" else {})
    while argv:
        a = argv.pop(0)
        if not a.startswith("--"):
            pos.append(a)
        elif a[2:] not in takes:
            die(2, f"unknown flag {a} (this verb takes: {', '.join('--' + k for k in takes)})")
        elif takes[a[2:]] and not argv:
            die(2, f"{a} needs a value")
        else:
            o[a[2:]] = argv.pop(0) if takes[a[2:]] else True
    if len(pos) != VERBS[verb]:
        die(2, f"{verb} takes {'one argument, in quotes' if VERBS[verb] else 'no argument'}")
    if verb == "make":
        return make(pos, o)
    if verb == "audio":
        return audio(pos[0])
    if verb == "busy":
        h = get("/health")
        if h["making"] or h["waiting"]:
            print(f"«מוזיקה» יוצרת עכשיו; ממתינים: {h['waiting']}")
            sys.exit(0)
        sys.exit(1)
    doc = get("/cancel?" + urllib.parse.urlencode({"id": pos[0]}), "POST") if verb == "cancel" else get("/" + verb)
    if o.get("json"):
        print(json.dumps(doc, ensure_ascii=False))
    elif verb == "jobs":
        print("\n".join(line(j) for j in doc["jobs"]) or "עוד לא נוצר כלום")
    elif verb == "health":
        print(f"{doc['engine']}: {'נוצר קטע עכשיו' if doc['making'] else 'פנוי'} · ממתינים {doc['waiting']} · עד {doc['most_seconds']} שניות לקטע")
    else:
        print(line(doc))


main()
