"""cli.py — `./dgo ci-runner <verb>`: the app's own API on loopback, inside its container (hooks/<verb> runs it).

    status | jobs [n] | queue | pause | resume        [--json]
    pause [--why "<reason>"] [--until 90m|3h|<UTC time>] [--by <who>]
                             who, why and until are written with the pause; it ends by itself at until (two hours
                             when none is given) — a pause whose author died stood 6 h 46 m before (DGO-4148).
                             --by defaults to CI_RUNNER_BY, which the hook fills with the calling session
    door                     the job door's named verbs (what a linked office may ask this office to run)
    door <dgo verb…>        ask the door for one, as the app's own CLI: its log as it runs, its result as the exit

One line per thing for a person, one JSON object with --json. Exit codes as the office's standard says: 0 answered,
1 failed, 2 usage, 3 the app did not answer.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8988"
VERBS = {"status": ("GET", "/api/status"), "jobs": ("GET", "/api/jobs"), "queue": ("GET", "/api/queue"),
         "pause": ("POST", "/api/pause"), "resume": ("POST", "/api/resume")}
USAGE = ("usage: ci-runner status | jobs [n] | queue | pause [--why \"…\"] [--until 90m|3h|<UTC time>] [--by <who>]"
         " | resume | door [<dgo verb…>]  [--json]")
PAUSE_FLAGS = ("--why", "--until", "--by")
DOOR_DONE = ("done", "failed", "timeout", "cancelled")


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = (json.dumps(body).encode() if body else b"") if method == "POST" else None
    req = urllib.request.Request(BASE + path, method=method, data=data,
                                 headers={"Content-Type": "application/json"} if body else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {"ok": False, "error": f"HTTP {e.code}"}
    except ValueError:                                  # a 200 that is not JSON: the server is not this app's
        return {"ok": False, "error": "the answer was not JSON"}


def show_job(rec: dict) -> str:
    return (f"{rec.get('at', '')}  {rec.get('kind', ''):8} {rec.get('workflow', '')} · {(rec.get('sha') or '')[:7]} · "
            f"{rec.get('event_name', '')} של {rec.get('actor', '')}  (המתין {rec.get('waited_s', 0)} ש׳)")


def human(verb: str, data) -> str:
    if verb == "status":
        now = data.get("now")
        labels = ", ".join(data["labels"]) if data.get("labels") else "לא ידוע (אין אסימון GitHub בכספת)"
        lines = [f"המריץ: {data.get('agent')} (דופק אחרון {data.get('heartbeat') or '—'})"]
        if data.get("paused"):
            lines.append(show_pause(data.get("pause")))
        return "\n".join(lines + [f"התוויות שלו ב־GitHub: {labels}",
                                  "רץ עכשיו: " + (show_job(now) if now else "אין")])
    if verb == "jobs":
        return "\n".join(show_job(r) for r in data) or "אין עבודות ברשומה עדיין"
    if verb == "queue":
        if not data.get("available"):
            return f"התור לא זמין: {data.get('why')}"
        return "\n".join(f"{r['queued_at']}  {r['workflow']} · {r['sha']} · {r['branch']} · {r['actor']}"
                         for r in data.get("runs") or []) or "התור ריק"
    if data.get("paused"):
        how = "" if data.get("changed") else (" (כבר היה מושהה — הסוף המאוחר מבין השניים נשאר)" if data.get("extended")
                                               else " (כבר היה כך)")
        return "הושהה — נעצר בין עבודות, והבאות נשארות בתור" + how + "\n" + show_pause(data.get("pause"))
    return "חזר לקבל עבודות" + ("" if data.get("changed") else " (כבר היה כך)")


def show_pause(p: dict | None) -> str:
    """One line: since when, by whom, why, until when — or that the pause (from before DGO-4148) says none of it."""
    p = p or {}
    if not (p.get("by") or p.get("why") or p.get("until")):
        return f"מושהה מאז {p.get('at') or '—'} — לא נרשם מי, למה ועד מתי, ולכן ההשהיה לא נגמרת לבד: ./dgo ci-runner resume"
    return (f"מושהה מאז {p.get('at') or '—'}, על ידי {p.get('by') or 'לא ידוע'}: {p.get('why') or 'לא נכתבה סיבה'}"
            f" — חוזר לבד ב־{p.get('until') or '—'}")


def door(words: list[str], as_json: bool) -> int:
    """`door` lists the named verbs; `door <words…>` asks for one and follows its log to the end."""
    if not words:
        got = call("GET", "/api/door/names")
        if as_json or not got.get("ok"):
            print(json.dumps(got, ensure_ascii=False) if as_json else got.get("error", "failed"),
                  file=sys.stdout if as_json else sys.stderr)
            return 0 if got.get("ok") else 1
        for name, job in sorted((got.get("data") or {}).items()):
            print(f"{name} ({job.get('class')}, עד {job.get('timeout_s')} ש׳): {job.get('what', '')}")
            for tpl in job.get("verbs") or []:
                print("   " + " ".join(tpl))
        return 0
    req = urllib.request.Request(BASE + "/api/door/jobs", method="POST",
                                 data=json.dumps({"name": "bbox", "args": {"verb": words}}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            got = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            got = json.load(e)
        except ValueError:
            got = {"ok": False, "error": f"HTTP {e.code}"}
    if not got.get("ok"):
        print(got.get("error") or "failed", file=sys.stderr)
        return 1
    jid, offset, end = got["data"]["id"], 0, time.time() + 700
    while time.time() < end:
        with urllib.request.urlopen(f"{BASE}/api/door/jobs/{jid}/log?offset={offset}", timeout=20) as r:
            page, state, code = r.read(), r.headers.get("X-Door-State", ""), r.headers.get("X-Door-Exit", "")
            offset = int(r.headers.get("X-Door-Next") or offset + len(page))
        if page and not as_json:
            sys.stdout.write(page.decode("utf-8", "replace"))
            sys.stdout.flush()
        if state in DOOR_DONE and not page:
            if as_json:
                print(json.dumps({"ok": state == "done", "id": jid, "state": state, "exit": code}))
            elif state != "done":
                print(f"door: the job ended {state} (exit {code or '—'})", file=sys.stderr)
            return 0 if state == "done" else 1
        time.sleep(0 if page else 1)
    print(f"door: job {jid} had not ended when the CLI stopped waiting — it goes on; its log stays at "
          f"/api/door/jobs/{jid}/log", file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--json"]
    as_json = len(args) != len(argv)
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if args else 2
    verb, rest = args[0], args[1:]
    if verb == "door":
        try:
            return door(rest, as_json)
        except OSError as e:
            print(f"ci-runner did not answer: {e}", file=sys.stderr)
            return 3
    body = None
    if verb == "pause":
        body = {"by": os.environ.get("CI_RUNNER_BY", "")}
        while rest:
            if rest[0] not in PAUSE_FLAGS or len(rest) < 2:
                print(USAGE, file=sys.stderr)
                return 2
            body[rest[0][2:]] = rest[1]
            rest = rest[2:]
    if verb not in VERBS or (rest and verb != "jobs") or len(rest) > 1 or (rest and not rest[0].isdigit()):
        print(USAGE, file=sys.stderr)
        return 2
    method, path = VERBS[verb]
    if verb == "jobs" and rest:
        path += f"?n={rest[0]}"
    try:
        got = call(method, path, body)
    except OSError as e:
        print(f"ci-runner did not answer: {e}", file=sys.stderr)
        return 3
    if as_json:
        print(json.dumps(got, ensure_ascii=False))
    elif got.get("ok"):
        print(human(verb, got.get("data")))
    else:
        print(got.get("error") or "failed", file=sys.stderr)
    return 0 if got.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
