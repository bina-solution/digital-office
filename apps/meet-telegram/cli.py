"""cli — the Telegram provider at the office's shell: ./dgo meet-telegram <verb>.

The hooks pipe THIS file into the app's own container and it asks the provider's meeting-provider.v1 ops on its
loopback (127.0.0.1:8973). Same answers as the tile and the API.

    status          is the group's stream read, who may say «פגישה», how many recordings wait for «פגישות»
    recordings      every recording said to be a meeting, and where each stands
    outbox          what «פגישות» is offered now (its puller's own words)

Exit status: 0 when the provider answered ok, 1 when it answered a refusal (printed), 2 when it could not be asked.
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = (os.environ.get("MEET_TELEGRAM_CLI_API") or "http://127.0.0.1:8973").rstrip("/")
STATES = {"ready": "מחכה ל«פגישות»", "taken": "ב«פגישות»", "too-big": "גדולה מ-20 MB", "gone": "הקובץ כבר לא בקבוצה"}
STREAM = {"reading": "מקשיב לקבוצה", "starting": "מתחיל", "stream-unreachable": "אין חיבור לזרם הקבוצה",
          "not-listening": "ההאזנה כבויה (MEET_TELEGRAM_LISTEN=0)",
          "nobody-named": "אף אחד לא רשאי לבקש «פגישה»: GROUP_OWNER_IDS ריק, ואין אנשים ב«עזריה בקבוצה» → גישה"}


def ask(path: str):
    try:
        with urllib.request.urlopen(API + path, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except ValueError:
            return {"ok": False, "state": "http-%s" % e.code}
    except (urllib.error.URLError, OSError, ValueError) as e:
        print("  אי אפשר לשאול את meet-telegram: %s" % str(getattr(e, "reason", e))[:160])
        sys.exit(2)


def main(argv: list) -> int:
    verb, rest = (argv[0] if argv else "status"), argv[1:]
    raw = "--json" in rest
    if verb == "status":
        j = ask("/v1/health")
        if raw:
            print(json.dumps(j, ensure_ascii=False))
            return 0
        st = j.get("stream") or {}
        print("  מצב: %s" % STREAM.get(j.get("state"), j.get("state")))
        if st.get("detail"):
            print("  הזרם: %s" % st["detail"])
        print("  הקבוצה נשמעת דרך: %s · נקרא לאחרונה: %s" % (j.get("heard_through") or "?", st.get("read_at") or "—"))
        counts = j.get("counts") or {}
        print("  הקלטות: %s" % (" · ".join("%s %d" % (STATES.get(k, k), v) for k, v in sorted(counts.items())) or "עוד אין"))
        if j.get("not_allowed_last"):
            n = j["not_allowed_last"]
            print("  «פגישה» אחרונה ממי שלא רשאי: %s (%s)" % (n.get("sender") or "?", n.get("at") or ""))
        return 0
    if verb == "recordings":
        j = ask("/v1/recordings")
        if raw:
            print(json.dumps(j, ensure_ascii=False))
            return 0
        for r in j.get("recordings") or []:
            print("  %s  %-14s  %s  %s" % ((r.get("start_time") or "")[:16].replace("T", " "), STATES.get(r["state"], r["state"]),
                                          r.get("title") or "", r.get("link") or r.get("why") or ""))
            if r.get("tell_why"):
                print("      התשובה בקבוצה: %s" % r["tell_why"])
        print("  (%d)" % len(j.get("recordings") or []))
        return 0
    if verb == "outbox":
        j = ask("/v1/outbox")
        print(json.dumps(j, ensure_ascii=False, indent=1))
        return 0 if j.get("ok") else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
