"""cli — «קול» from a shell: each verb is one route of voice's own API (voice/app.py). The hooks run THIS file inside its
container (cli.sh), so it needs no address, no key and no rebuild.

    say [--voice V] [--language he|en] [--first-steps N] [--steps N] [--speed N] [--json] [--file NAME] [--id ID]   text on stdin
    voices        jobs        health        warm        cancel <id>        busy

`say` writes the audio on stdout as it is made, one WAV of unknown length (hooks/say writes the length into a file), and
its report on stderr. It holds one piece at a time: it runs inside voice's own memory limit. Every other verb takes --json: one JSON object on
stdout. Exit codes: 0 done, 1 failed (the line says why), 2 usage, 3 voice did not answer. `busy`: 0 while it speaks, 1 idle.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("VOICE_LOCAL", "http://127.0.0.1:8080")
STATE_HE = {"ready": "בזיכרון", "released": "לא בזיכרון", "loading": "נטען", "error": "שגיאה"}
STATUS_HE = {"speaking": "מדבר", "done": "הושלם", "cancelled": "נעצר", "failed": "נכשל"}


def die(code: int, msg: str) -> None:
    print(f"voice: {msg}", file=sys.stderr)
    sys.exit(code)


def ask(method: str, path: str, doc=None, timeout: float = 60):
    """The open answer of one route; a refusal is said and ends the program."""
    body = None if doc is None and method == "GET" else json.dumps(doc or {}).encode()
    req = urllib.request.Request(BASE + path, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read()).get("detail")
        except (ValueError, AttributeError):
            why = e.reason
        die(1, f"HTTP {e.code} — {why}")
    except OSError as e:
        die(3, f"{BASE} does not answer ({getattr(e, 'reason', e)})")


def get(path: str, method: str = "GET") -> dict:
    with ask(method, path) as r:
        return json.loads(r.read())


def flags(argv: list, known: dict) -> tuple:
    pos, opt, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            key = a[2:]
            if key not in known:
                die(2, f"unknown flag {a} (this verb takes: {', '.join('--' + k for k in known) or 'none'})")
            if known[key]:
                i += 1
                if i >= len(argv):
                    die(2, f"{a} needs a value")
                opt[key] = argv[i]
            else:
                opt[key] = True
        else:
            pos.append(a)
        i += 1
    return pos, opt


def say(argv: list) -> None:
    pos, o = flags(argv, {"voice": 1, "language": 1, "first-steps": 1, "steps": 1, "speed": 1, "json": 0, "file": 1, "id": 1})
    if pos:
        die(2, f"the text comes on stdin, not as {pos[0]!r}")
    doc = {k: o[k] for k in ("voice", "language", "id") if k in o}
    for k in ("first-steps", "steps"):
        if k in o:
            if not o[k].isdigit():
                die(2, f"--{k} is a whole number, not {o[k]!r}")
            doc[k.replace("-", "_")] = int(o[k])
    try:
        doc["speed"] = float(o.get("speed", 1))
    except ValueError:
        die(2, f"--speed is a number, not {o['speed']!r}")
    doc |= {"text": sys.stdin.buffer.read().decode("utf-8", "replace"), "format": "events"}
    out, t0 = sys.stdout.buffer, time.monotonic()
    first, end = None, None
    try:
        with ask("POST", "/say", doc, timeout=300) as r:
            for line in r:
                ev = json.loads(line)
                if ev["type"] == "audio":
                    wav = base64.b64decode(ev["wav"])
                    if first is None:
                        first = round((time.monotonic() - t0) * 1000)
                        out.write(wav[:4] + b"\xff\xff\xff\xff" + wav[8:40] + b"\xff\xff\xff\xff")
                    out.write(wav[44:])
                    out.flush()
                elif ev["type"] == "end":
                    end = ev
                elif ev["type"] == "error":
                    die(1, f"the answer stopped in the middle ({ev['error']})")
    except BrokenPipeError:             # the player was closed
        os._exit(1)
    except (OSError, ValueError) as e:
        die(1, f"the answer broke off ({type(e).__name__})")
    if end is None:
        die(1, "the answer broke off before its end")
    report = {"file": o.get("file"), "id": end["id"], "audio_seconds": end["audio_seconds"], "pieces": end["pieces"],
              "first_sound_ms": first, "ms": round((time.monotonic() - t0) * 1000)}
    if o.get("json"):
        print(json.dumps(report, ensure_ascii=False), file=sys.stderr)
    else:
        print(f"{o.get('file') or 'stdout'}  {end['audio_seconds']:.1f} שנ׳ שמע · {end['pieces']} קטעים · צליל ראשון אחרי "
              f"{first / 1000:.2f} שנ׳ · הכול ב-{report['ms'] / 1000:.2f} שנ׳", file=sys.stderr)


def main() -> None:
    if len(sys.argv) < 2:
        die(2, "a verb: say, voices, jobs, health, warm, cancel, busy")
    verb, argv = sys.argv[1], sys.argv[2:]
    if verb == "say":
        return say(argv)
    pos, o = flags(argv, {"json": 0})
    if len(pos) != (1 if verb == "cancel" else 0):
        die(2, "usage: cancel <id>" if verb == "cancel" else f"{verb} takes no {pos[0]!r}")
    if verb == "busy":
        n = get("/health")["speaking"]
        if n:
            print(f"«קול» מדבר עכשיו: {n}")
        sys.exit(0 if n else 1)
    if verb == "cancel":
        doc = get("/cancel?" + urllib.parse.urlencode({"id": pos[0]}), "POST")
    elif verb == "warm":
        doc = get("/warm", "POST")
    elif verb in ("voices", "jobs", "health"):
        doc = get("/" + verb)
    else:
        die(2, f"unknown verb {verb!r}")
    if o.get("json"):
        print(json.dumps(doc, ensure_ascii=False))
    elif verb == "voices":
        for v in doc["voices"]:
            print(f"{v['id']:8} {v['name']['he']}{'  (ברירת המחדל)' if v['id'] == doc['default'] else ''}")
    elif verb == "jobs":
        for j in doc["jobs"]:
            first = f"{j['first_ms'] / 1000:.2f}" if j["first_ms"] is not None else "—"
            print(f"{j['id']}  {STATUS_HE.get(j['status'], j['status'])}  {j['spoken']}/{j['pieces']} קטעים  "
                  f"{j['audio_seconds']:.1f} שנ׳ שמע  צליל ראשון {first} שנ׳  {j['voice']}  צעדים {j['first_steps']}/{j['steps']}")
        if not doc["jobs"]:
            print("עוד לא נאמר כלום מאז שהשירות עלה")
    elif verb == "health":
        print(f"{doc['engine']}: {STATE_HE.get(doc['state'], doc['state'])}{' — ' + doc['error'] if doc['error'] else ''}"
              f" · מדברים עכשיו {doc['speaking']} מתוך {doc['most_speaking']}")
    else:
        print(json.dumps(doc, ensure_ascii=False))


main()
