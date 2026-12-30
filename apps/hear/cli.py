"""cli — «שמע» from a shell: each verb is one route of hear's own API (asr/app.py), the same routes the screen and
every caller use. The hooks run THIS file inside hear's container (cli.sh: `python -c <this file> <verb> …`), so it
needs no address, no key and no rebuild; the audio of `transcribe` arrives on stdin.

    transcribe [--model M] [--language L] [--format F] [--speakers N] [--prompt P] [--speaker ID] [--async] [--wait] [--name N]
    status <id>          result <id> [--format txt|json|verbose_json|vtt|srt|docx]          cancel <id>
    jobs                 models                 health                 busy
    catalog [--lang he|en]                      get <id>               remove <id>
    choose <he|en|live_he|live_en> <id|default>
    learn                learn-agree <id> [name]                       learn-forget <id>

Every read takes --json: one JSON object, nothing else on stdout. Exit codes (context/dgo/app-cli-api-standard.md):
0 done, 1 failed (the line before says why), 2 usage, 3 hear did not answer. `busy` is hooks/busy's question:
exit 0 and a line while hear is at work, 1 when it is idle.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = os.environ.get("HEAR_LOCAL", "http://127.0.0.1:8987")
FORMATS = ("txt", "text", "json", "verbose_json", "vtt", "srt", "docx")
STATUS_HE = {"queued": "בתור", "processing": "בעבודה", "completed": "הושלם", "error": "נכשל", "cancelled": "בוטל"}
STATE_HE = {"ready": "בזיכרון", "cached": "על הדיסק", "absent": "לא הורד", "downloading": "בהורדה",
            "loading": "נטען", "error": "שגיאה"}


def die(code: int, msg: str) -> None:
    print(f"hear: {msg}", file=sys.stderr)
    sys.exit(code)


POLL_S = 3                      # --wait asks this often
SILENT_S = 600                  # …and gives up only after this long with no answer at all


def call(method: str, path: str, body: list | None = None, ctype: str | None = None, timeout: float = 60,
         patient: bool = False):
    """(status, bytes, content-type) of one route; `body` is its parts in order, sent one after another. A route that
    answers 4xx/5xx is an answer, not an exception. No answer ends the command — `patient`: is None, the caller's to weigh."""
    req = urllib.request.Request(BASE + path, data=body, method=method)
    if body is not None:
        req.add_header("Content-Length", str(sum(len(part) for part in body)))   # else they would go out chunked
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("content-type", "")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        if patient:
            return None
        die(3, f"{BASE}{path} does not answer ({getattr(e, 'reason', e)})")


def as_json(status: int, raw: bytes, path: str) -> dict:
    try:
        doc = json.loads(raw or b"{}")
    except ValueError:
        doc = {"detail": raw.decode("utf-8", "replace")[:300]}
    if status >= 400:
        die(1, f"{path}: HTTP {status} — {doc.get('detail') if isinstance(doc, dict) else doc}")
    return doc


def flags(argv: list, known: dict) -> tuple:
    """(positional, options): --name value pairs and --switches; an unknown flag is refused by name (exit 2)."""
    pos, opt = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            key = a[2:]
            if key not in known:
                die(2, f"unknown flag {a} (this verb takes: {', '.join('--' + k for k in known) or 'none'})")
            if known[key]:                       # takes a value
                if i + 1 >= len(argv):
                    die(2, f"{a} needs a value")
                opt[key] = argv[i + 1]
                i += 2
                continue
            opt[key] = True
        else:
            pos.append(a)
        i += 1
    return pos, opt


def multipart(fields: dict, audio: bytes, name: str) -> tuple:
    """(the body's parts in order, its content type). The audio stays the one copy that was read: joined into one body it
    was held three times over, and the throwaway container of an office without hear has 512 MB (cli.sh)."""
    b = uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        if v not in (None, ""):
            out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    return [out, audio, f"\r\n--{b}--\r\n".encode()], f"multipart/form-data; boundary={b}"


def line_of(job: dict) -> str:
    prog = job.get("progress") or {}
    src = job.get("source") or {}
    opts = job.get("options") or {}
    dur = src.get("duration") or prog.get("audio_seconds")
    pct = prog.get("percent")
    parts = [job.get("id", "?"), STATUS_HE.get(job.get("status"), job.get("status") or "?")]
    if pct is not None and job.get("status") == "processing":
        parts.append(f"{pct:.0f}%")
    if dur:
        parts.append(f"{float(dur):.0f} ש׳ שמע")
    parts.append(f"{opts.get('model') or ''}/{opts.get('language') or ''}".strip("/"))
    if job.get("error"):
        e = job["error"]
        parts.append(f"{e.get('code')}: {e.get('message')}" if isinstance(e, dict) else str(e))
    return "  ".join(str(p) for p in parts if p)


def show_result(job_id: str, fmt: str, as_json_out: bool) -> None:
    path = "/transcriptionResult?" + urllib.parse.urlencode({"id": job_id, "format": fmt})
    status, raw, ctype = call("GET", path, patient=True) or call("GET", path)      # asked twice before it is given up
    if status == 202:
        die(1, f"{job_id} has not finished — ./dgo hear status {job_id}")
    if status >= 400:
        as_json(status, raw, path)
    if fmt == "docx":
        sys.stdout.buffer.write(raw)
        return
    if fmt in ("json", "verbose_json"):
        doc = json.loads(raw or b"{}")
        print(json.dumps(doc, ensure_ascii=False, indent=None if as_json_out else 1) if as_json_out or fmt == "verbose_json"
              else (doc.get("text") or "").strip())
        return
    out = raw.decode("utf-8", "replace")
    print(json.dumps({"id": job_id, "format": fmt, "text": out}, ensure_ascii=False) if as_json_out else out.rstrip())


def transcribe(argv: list) -> None:
    pos, o = flags(argv, {"model": 1, "language": 1, "format": 1, "speakers": 1, "prompt": 1, "speaker": 1, "async": 0,
                          "wait": 0, "name": 1, "json": 0})
    if pos:
        die(2, "the audio comes on stdin (./dgo hear transcribe <file> passes it): no positional argument here")
    fmt = (o.get("format") or "txt").lower()
    if fmt not in FORMATS:
        die(2, f"--format {fmt}: one of {', '.join(FORMATS)}")
    audio = sys.stdin.buffer.read()
    if not audio:
        die(2, "no audio on stdin — usage: ./dgo hear transcribe <file> [--model ivrit|parakeet|whisper] [--language he|en|auto]")
    body, ctype = multipart({"model": o.get("model"), "language": o.get("language"),
                             "response_format": "verbose_json" if fmt in ("txt", "text") else fmt,
                             "prompt": o.get("prompt"), "speaker": o.get("speaker")}, audio, o.get("name") or "audio")
    q = {}
    if o.get("async") or o.get("wait"):
        q["async"] = "1"
    if o.get("speakers"):
        q["num_speakers"] = o["speakers"]
    path = "/transcribe" + ("?" + urllib.parse.urlencode(q) if q else "")
    status, raw, rtype = call("POST", path, body, ctype, timeout=1900)
    if status == 202:
        job = as_json(200, raw, path)
        if not o.get("wait"):
            if o.get("json"):
                print(json.dumps(job, ensure_ascii=False))
            else:
                print(f"{job.get('id')}  בתור (מקום {job.get('position')})  ./dgo hear status {job.get('id')}")
            return
        heard = time.monotonic()
        while True:                               # --wait: the progress on stderr, the transcript on stdout
            time.sleep(POLL_S)
            # one question a busy transcriber did not answer in time is not the job's end: it goes on there (DGO-3843)
            got = call("GET", f"/transcriptionStatus?id={job['id']}", timeout=30, patient=True)
            if got is None:
                if time.monotonic() - heard < SILENT_S:
                    continue
                die(3, f"{BASE} has not answered for {SILENT_S / 60:.0f} minutes; the job may still end there: "
                       f"./dgo hear status {job['id']}")
            heard = time.monotonic()
            st = as_json(*got[:2], "/transcriptionStatus")
            print("\r" + line_of(st), end="", file=sys.stderr, flush=True)
            if st.get("status") in ("completed", "error", "cancelled"):
                print(file=sys.stderr)
                if st["status"] != "completed":
                    die(1, line_of(st))
                break
        show_result(job["id"], "json" if fmt == "json" else fmt, bool(o.get("json")))
        return
    if status >= 400:
        as_json(status, raw, path)
    if fmt == "docx" or "json" not in rtype:
        if fmt == "docx":
            sys.stdout.buffer.write(raw)
        else:
            print(raw.decode("utf-8", "replace").rstrip())
        return
    doc = json.loads(raw or b"{}")
    if o.get("json") or fmt in ("json", "verbose_json"):
        print(json.dumps(doc, ensure_ascii=False))
    else:
        print((doc.get("text") or "").strip())


def one_job(verb: str, argv: list) -> None:
    pos, o = flags(argv, {"json": 0, "format": 1} if verb == "result" else {"json": 0})
    if len(pos) != 1:
        die(2, f"usage: ./dgo hear {verb} <job id>{' [--format txt|vtt|srt|json|verbose_json|docx]' if verb == 'result' else ''}")
    jid = pos[0]
    if verb == "result":
        fmt = (o.get("format") or "txt").lower()
        if fmt not in FORMATS:
            die(2, f"--format {fmt}: one of {', '.join(FORMATS)}")
        show_result(jid, fmt, bool(o.get("json")))
        return
    if verb == "status":
        path = f"/transcriptionStatus?id={urllib.parse.quote(jid)}"
        st, raw, _ = call("GET", path)
        doc = as_json(st if st != 202 else 200, raw, path)
    else:
        path = f"/transcriptionCancel?id={urllib.parse.quote(jid)}"
        doc = as_json(*call("POST", path)[:2], path)
    if o.get("json"):
        print(json.dumps(doc, ensure_ascii=False))
    elif verb == "status":
        print(line_of(doc))
    else:
        print(f"{doc.get('id')}  {STATUS_HE.get(doc.get('status'), doc.get('status'))}  "
              f"{'ביטול התבקש' if doc.get('cancel_requested') else ''}".rstrip())


def reads(verb: str, argv: list) -> None:
    pos, o = flags(argv, {"json": 0})
    if pos:
        die(2, f"./dgo hear {verb} takes no argument")
    path = {"jobs": "/speechJobs", "models": "/speechModels", "health": "/speechHealth", "busy": "/speechHealth"}[verb]
    doc = as_json(*call("GET", path, timeout=20)[:2], path)
    if verb == "busy":
        js = doc.get("jobs") or {}
        counts = js.get("counts") or {}
        work = int(js.get("queue_depth") or 0) + int(counts.get("processing") or 0) + (1 if js.get("current") else 0)
        if work:
            print(f"hear is at work: {js.get('current') or 'a job'} running, {js.get('queue_depth') or 0} waiting")
            sys.exit(0)
        sys.exit(1)
    if o.get("json"):
        print(json.dumps(doc, ensure_ascii=False))
        return
    if verb == "jobs":
        q = doc.get("queue") or {}
        print(f"בתור {q.get('queue_depth', 0)}/{q.get('queue_limit', '?')}, בעבודה: {q.get('current') or 'אין'}")
        for j in doc.get("jobs") or []:
            print(line_of(j))
    elif verb == "models":
        for m in doc.get("data") or []:
            print(f"{m.get('name'):<10} {m.get('id')}@{(m.get('revision') or '')[:8]}  {m.get('compute_type') or ''}"
                  f"{'  ברירת המחדל' if m.get('default') else ''}")
    else:
        for name, m in (doc.get("models") or {}).items():
            st = m.get("state")
            if st == "absent" and name not in ("ivrit", "whisper", "parakeet"):
                continue        # a catalogue model nobody downloaded (DGO-4034): `catalog` lists those

            print(f"{name:<10} {STATE_HE.get(st, st)}{'  עסוק' if m.get('busy') else ''}"
                  f"{'  — ' + str(m.get('last_error')) if st == 'error' and m.get('last_error') else ''}")
        js = doc.get("jobs") or {}
        print(f"תור {js.get('queue_depth', 0)}/{js.get('queue_limit', '?')}, בעבודה: {js.get('current') or 'אין'}, "
              f"נכשלו {(js.get('counts') or {}).get('error', 0)}, הושלמו {(js.get('counts') or {}).get('completed', 0)}")


ROLE_HE = {"he": "עברית", "en": "אנגלית", "live_he": "זמן אמת בעברית", "live_en": "זמן אמת באנגלית"}


def catalog_verbs(verb: str, argv: list) -> None:
    """The catalogue (DGO-4034): `catalog [--lang he|en] [--json]` lists every model; `get <id>` downloads one;
    `choose <he|en|live_he|live_en> <id|default>` makes it a role's; `remove <id>` deletes a downloaded one."""
    pos, o = flags(argv, {"json": 0, "lang": 1})
    q = urllib.parse.quote
    if verb == "catalog":
        if pos:
            die(2, "./dgo hear catalog takes no argument (--lang he|en, --json)")
        doc = as_json(*call("GET", "/speechCatalog", timeout=20)[:2], "/speechCatalog")
        if o.get("json"):
            print(json.dumps(doc, ensure_ascii=False))
            return
        chosen = doc.get("chosen") or {}
        print("  ".join(f"{ROLE_HE[r]}: {chosen.get(r) or 'ברירת המחדל'}" for r in ROLE_HE))
        for m in doc.get("models") or []:
            if o.get("lang") and o["lang"] not in (m.get("languages") or []):
                continue
            wer = " ".join(f"{w['set']}={w['value']}" for w in m.get("wer") or [] if not o.get("lang") or w["lang"] == o["lang"])
            state = (STATE_HE.get(m.get("state"), m.get("state")) if m.get("runnable") else "לא רץ כאן")
            print(f"{m['id']:<22} {'/'.join(m.get('languages') or []):<6} {str(m.get('size_mb') or '?'):>6}MB "
                  f"{'זורם ' if m.get('streaming') else ''}{state}{'  [' + ','.join(m.get('roles')) + ']' if m.get('roles') else ''}"
                  f"  {wer}")
        return
    if verb == "get" and len(pos) == 1:
        path = f"/speechModelDownload?id={q(pos[0])}"
    elif verb == "choose" and len(pos) == 2:
        path = f"/speechModelChoose?role={q(pos[0])}" + ("" if pos[1] == "default" else f"&id={q(pos[1])}")
    elif verb == "remove" and len(pos) == 1:
        path = f"/speechModelRemove?id={q(pos[0])}"
    else:
        die(2, {"get": "./dgo hear get <id>", "choose": "./dgo hear choose <he|en|live_he|live_en> <id|default>",
                "remove": "./dgo hear remove <id>"}[verb])
    status, raw = call("POST", path, timeout=30)[:2]
    doc = as_json(status, raw, path) if status < 400 else {}
    if status >= 400:
        try:
            detail = json.loads(raw or b"{}").get("detail")
        except ValueError:
            detail = raw[:200]
        die(1, f"{detail or status}")
    if o.get("json"):
        print(json.dumps(doc, ensure_ascii=False))
    elif verb == "choose":
        print("  ".join(f"{ROLE_HE[r]}: {(doc.get('chosen') or {}).get(r) or 'ברירת המחדל'}" for r in ROLE_HE))
    else:
        print(f"{doc.get('id')}: {STATE_HE.get(doc.get('state'), doc.get('state'))}")


RESULT_HE = {"better": "השתפר ונבחר", "no better": "לא השתפר, לא הוחלף", "stopped": "נעצר לטובת עבודה",
             "goes on": "ממשיך בלילה הבא",
             "forgotten": "נעצר, אדם ביקש למחוק"}


def learn(verb: str, argv: list) -> None:
    """What hear learns from the DGO's own voices (DGO-4187): `learn`, `learn-agree <id> [name]`, `learn-forget <id>`."""
    pos, o = flags(argv, {"json": 0})
    q = urllib.parse.quote
    if verb == "learn" and not pos:
        path, method = "/speechLearn", "GET"
    elif verb == "learn-agree" and pos:
        path, method = f"/speechLearnAgree?id={q(pos[0])}&name={q(' '.join(pos[1:]))}", "POST"
    elif verb == "learn-forget" and len(pos) == 1:
        path, method = f"/speechLearnForget?id={q(pos[0])}", "POST"
    else:
        die(2, "./dgo hear learn | learn-agree <id> [name] | learn-forget <id>")
    doc = as_json(*call(method, path, timeout=60)[:2], path.split("?")[0])
    if o.get("json"):
        print(json.dumps(doc, ensure_ascii=False))
        return
    card, ready = (doc.get("hearing") or {}).get("learned"), doc.get("ready") or {}
    print(card["verdict"] if card else "שומע המודל המקורי: עדיין אין מודל שלמד מהלשכה הזאת")
    for p in doc.get("people") or []:
        print(f"{p['name']} ({p['id']}): {p['recordings']} הקלטות, {p['minutes']} דקות")
    print(f"מוכן ללימוד: {ready.get('train', 0)} דקות, למבחן: {ready.get('test_words', 0)} מילים, "
          f"ממתינות לשמיעה: {doc.get('waiting', 0)}{'; עכשיו: ' + doc['doing'] if doc.get('doing') else ''}")
    for r in doc.get("runs") or []:
        was = r.get("before")
        print(f"{r['at'][:10]}  {RESULT_HE.get(r.get('result'), 'נכשל')}"
              f"{(': %s%% → %s%%' % (was, r.get('after'))) if was is not None else ''}")
    if doc.get("error"):
        print("שגיאה אחרונה: " + doc["error"])


def main(argv: list) -> None:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0 if argv else 2)
    verb, rest = argv[0], argv[1:]
    if verb == "transcribe":
        transcribe(rest)
    elif verb in ("status", "result", "cancel"):
        one_job(verb, rest)
    elif verb in ("jobs", "models", "health", "busy"):
        reads(verb, rest)
    elif verb in ("catalog", "get", "choose", "remove"):
        catalog_verbs(verb, rest)
    elif verb in ("learn", "learn-agree", "learn-forget"):
        learn(verb, rest)
    else:
        die(2, f"unknown verb {verb!r} (transcribe, status, result, cancel, jobs, models, health, busy, "
               "catalog, get, choose, remove, learn, learn-agree, learn-forget)")


if __name__ == "__main__":
    main(sys.argv[1:])
