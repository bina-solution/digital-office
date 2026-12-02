"""cli — the Zoom provider at the office's shell: ./dgo meet-zoom <verb>.

The hooks pipe THIS file into the app's own container and it asks the provider's meeting-provider.v1 ops on its
loopback (127.0.0.1:8992). Same answers as the tile and the API.

    status                 is the key there, how did the last round go, how many recordings wait for «פגישות»
    meetings [days]        Zoom's own list of the user's recorded meetings, read now (default: 30 days)
    recordings             what this office has seen of them, and where each stands
    sync [--dry-run] [--uuid <zoom uuid>] [--days N]
                           one round now: fetch what is finished and not here yet (a dry run fetches nothing)

Exit status: 0 when the provider answered ok, 1 when it answered a refusal (printed), 2 when it could not be asked.
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = (os.environ.get("MEET_ZOOM_API") or "http://127.0.0.1:8992").rstrip("/")
STATES = {"seen": "Zoom עוד כותב", "ready": "מחכה ל«פגישות»", "taken": "ב«פגישות»", "failed": "נכשל"}
WHY = {"key-missing": "המפתח עוד לא מולא: השורה meet-zoom-s2s ב«חיבורים ומפתחות»",
       "key-refused": "Zoom סירב לערכי האפליקציה (לא הופעלה, או הוקלדו שגוי)",
       "scope-missing": "לאפליקציה ב-Zoom חסרה הרשאה",
       "rate-limited": "Zoom ביקש לחכות", "unreachable": "אין תשובה (Zoom, או «חיבורים ומפתחות»)",
       "busy": "סבב כבר רץ עכשיו", "never-polled": "עוד לא רץ סבב",
       "disk-low": "אין מספיק מקום בדיסק — ההקלטות מחכות בענן של Zoom לסבב הבא"}


def ask(method: str, path: str, body: dict | None = None, timeout: int = 900):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except ValueError:
            return {"ok": False, "state": "http-%s" % e.code}
    except (urllib.error.URLError, OSError, ValueError) as e:
        print("  אי אפשר לשאול את meet-zoom: %s" % str(getattr(e, "reason", e))[:160])
        sys.exit(2)


def refusal(j: dict) -> int:
    print("  %s%s" % (WHY.get(j.get("state"), j.get("state") or "לא ידוע"), (" — " + j["detail"]) if j.get("detail") else ""))
    return 1


def main(argv: list) -> int:
    verb, rest = (argv[0] if argv else "status"), argv[1:]
    raw = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if verb == "status":
        j = ask("GET", "/v1/health")
        if raw:
            print(json.dumps(j, ensure_ascii=False))
            return 0
        last, counts = j.get("last_round") or {}, j.get("counts") or {}
        print("  מצב: %s" % WHY.get(j.get("state"), "מחובר ל-Zoom" if j.get("state") == "ready" else j.get("state")))
        if last.get("detail"):
            print("  Zoom אמר: %s" % last["detail"])
        print("  הקלטות: %s" % (" · ".join("%s %d" % (STATES.get(k, k), v) for k, v in sorted(counts.items())) or "עוד אין"))
        print("  סבב לבד כל %s שניות" % j.get("every_seconds") if j.get("every_seconds") else "  סבבים לבד כבויים")
        return 0
    if verb == "meetings":
        days = rest[0] if rest and rest[0].isdigit() else "30"
        j = ask("GET", "/v1/meetings?days=%s" % days)
        if raw:
            print(json.dumps(j, ensure_ascii=False))
            return 0 if j.get("ok") else 1
        if not j.get("ok"):
            return refusal(j)
        for m in j["meetings"]:
            print("  %s  %-3s דק׳  %s  %s  [%s]" % ((m.get("start_time") or "")[:16].replace("T", " "), m.get("duration") or "?",
                                                    "גמור" if m.get("finished") else "נכתב", m.get("topic") or "", ",".join(m.get("files") or [])))
        print("  (%d פגישות מוקלטות ב-Zoom)" % len(j["meetings"]))
        return 0
    if verb == "recordings":
        j = ask("GET", "/v1/recordings")
        if raw:
            print(json.dumps(j, ensure_ascii=False))
            return 0
        for r in j["recordings"]:
            tail = r.get("session") or r.get("why") or ""
            print("  %s  %-14s  %s  %s" % ((r.get("start_time") or "")[:16].replace("T", " "), STATES.get(r["state"], r["state"]), r.get("topic") or "", tail))
            # Zoom's own id: by hand, `dgo meet import <file> … --source zoom --source-id <this>` is the same meeting
            print("      uuid %s" % r.get("uuid"))
        print("  (%d)" % len(j["recordings"]))
        return 0
    if verb == "sync":
        body = {"dry_run": "--dry-run" in rest, "wait": True}     # the shell waits for the round's own answer
        for flag, key in (("--uuid", "uuid"), ("--days", "days")):
            if flag in rest and rest.index(flag) + 1 < len(rest):
                body[key] = rest[rest.index(flag) + 1]
        j = ask("POST", "/v1/sync", body)
        if raw:
            print(json.dumps(j, ensure_ascii=False))
            return 0 if j.get("ok") else 1
        if not j.get("ok"):
            return refusal(j)
        if body["dry_run"]:
            print("  Zoom מונה %d פגישות מוקלטות; היו מובאות %d — לא הובא דבר (--dry-run)." % (j["listed"], len(j["would_fetch"])))
        else:
            print("  Zoom מונה %d פגישות מוקלטות · חדשות %d · הובאו %d · Zoom עוד כותב %d · נכשלו %d" % (
                j["listed"], j["new"], len(j["fetched"]), len(j["waiting"]), len(j["failed"])))
            for f in j["failed"]:
                print("    נכשל: %s" % f.get("why"))
            if j.get("held"):
                print("    %d נשארו בענן של Zoom: «פגישות» עוד לא לקחה את הקודמות (הסבב הבא יביא)" % j["held"])
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
