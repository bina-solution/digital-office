#!/usr/bin/env python3
"""«הטלפון» from the shell — `dgo phone …` on any office of the herd (DGO-3686).

The phone's office has no shell of its own: its «הטלפון» runs inside the Android app, and the herd reaches it
over the phone's link, as it reaches any linked office's app — `dgo remote <office> phone <path>`. This file is
that call with a verb in front of it, so a person and Azaria type what they mean:

    dgo phone status                       the phone: model, battery, network, and what its owner allowed
    dgo phone sms send <to> <text…>        a message — it reaches a person   (or {"to","text"} on stdin)
    dgo phone sms list [N] [inbox|sent]    the last messages
    dgo phone sms show <to>                the conversation with a number, opened on the phone's screen
    dgo phone call <to> · hangup · calls [N]
    dgo phone apps · open <package>
    dgo phone screen [<file.png>]          the screen now, saved as a picture
    dgo phone read                         what is written on the screen
    dgo phone tap <x> <y> · swipe <x1> <y1> <x2> <y2> [ms] · type <text…> · key home|back|recents|notifications
    dgo phone contacts <name…>             the owner's contacts by name: five at most, each with its number
    dgo phone location                     where the phone is now
    dgo phone remind <when> <text…>        a reminder that rings on the phone: +10m · +2h · +1d · 18:30 · 2026-12-28T09:00
    dgo phone reminders                    the ones that have not rung yet   ·   reminder cancel <id>
    dgo phone navigate <to…>               the phone's navigation app, opened on a place (its name, or lat,lon)
    dgo phone use                          the apps that take an ask in one act, and which acts
    dgo phone use <app> <act> <what…>      music play <song> · waze go <place> · chrome go <address> · youtube search <words>
    dgo phone log [N]                      who asked what, and whether it was done
    dgo phone flow [N] [--once]            the same as it happens: the last N acts, then each new one

    --on <office>   which phone, when more than one linked office has one       --json   the door's own answer
    Both go BEFORE the verb (`dgo phone --on <office> sms send …`): what follows a verb is the verb's own.

A phone can only dial, so it is linked to the herd's hub — the one office with a public door — and not to an
office behind a home router. An office that has no link of its own to the phone asks it THROUGH the hub: the
same call, run on the hub (`dgo via <hub> remote <phone> phone <path>`, the hub being apps/computers/herd.yaml
`hub:`), the body piped all the way (`via --stdin`), in no command line on any machine. A phone linked to this
office directly is always asked directly.

Exit: 0 done · 1 the phone refused, failed or does not know yet (its sentence is printed) · 2 usage · 3 no phone
answered. After a 1 on a message, read `sms list 3 sent` before sending again: «pending» means the phone holds it.
Nothing is decided here: the number, the text, the per-minute brake and the log are the door's
(apps/phone/core). The text of a message never appears in a log, here or there — and neither does a contact's
name, a reminder's words or a destination: each goes to the phone in the call's body, on stdin. A time of day
with no zone («18:30») is the PHONE's clock: it is sent as written and the phone resolves it.
"""
from __future__ import annotations

import base64
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ALIAS = "phone"
KEYS = ("home", "back", "recents", "notifications")
BARE = ("pause", "resume", "next", "previous")  # a player's keys: `use music pause` takes no words (core/use.go)
ALLOWED = (("sms", "SMS"), ("calls", "שיחות"), ("control", "שליטה בטלפון"),
           ("contacts", "אנשי קשר"), ("location", "מיקום"), ("reminders", "תזכורות"))


class Usage(Exception):
    pass


class Away(Exception):
    pass


def phones(registry: str = "") -> list[str]:
    """The linked offices that publish «הטלפון», by the ids the compiled registry holds them under."""
    registry = registry or os.path.join(REPO, ".generated", "registry")
    out = []
    for path in sorted(glob.glob(os.path.join(registry, f"remote.*.{ALIAS}.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        office = str((doc.get("remote") or {}).get("office") or "")
        if doc.get("app") == ALIAS and office:
            out.append(office)
    return out


def hub(herd: str = "") -> str:
    """The herd's hub — the public office every office pairs with (apps/computers/herd.yaml `hub:`), or ""."""
    try:
        with open(herd or os.path.join(REPO, "apps", "computers", "herd.yaml"), encoding="utf-8") as f:
            m = re.search(r"^hub:[ \t]*([a-z][a-z0-9-]{1,30})[ \t]*(?:#.*)?$", f.read(), re.M)
    except OSError:
        return ""
    return m.group(1) if m else ""


def far(through: str, run=subprocess.run) -> list[str]:
    """The phones linked to the hub: the offices that publish «הטלפון» to IT, as its own `dgo remote` lists them."""
    if not through:
        return []
    try:
        got = run([sys.executable, os.path.join(REPO, "scripts", "via.py"), through, "--timeout", "60", "remote", "--json"],
                  capture_output=True, text=True, timeout=180)
        doc = json.loads(got.stdout[max(got.stdout.find("{"), 0):])
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return []
    out = []
    for office in (doc.get("offices") if isinstance(doc, dict) else None) or []:
        apps = office.get("apps") if isinstance(office, dict) else None
        if any(isinstance(a, dict) and a.get("app") == ALIAS and a.get("alias") == ALIAS for a in apps or []):
            out.append(str(office.get("office") or ""))
    return sorted(o for o in out if o)


def route(on: str, near: list[str], through: str, run=subprocess.run) -> tuple[list[str], str]:
    """Which phones to choose from, and the office to ask them through ("" — this office's own link).

    A phone linked here is asked here. Only when none is — or when `--on` names one this office has no link
    to — the hub's are looked at."""
    if near and (not on or on in near):
        return near, ""
    there = far(through, run)
    if there and (not on or on in there):
        return there, through
    return near, ""


def pick(on: str, found: list[str]) -> str:
    if on:
        # only an office that publishes «הטלפון» itself: another app holding the alias `phone` there must never
        # be handed a number and a message
        if on not in found:
            raise Away(f"{on} אינה לשכה מקושרת שמגישה את «הטלפון»" + (" — יש: " + ", ".join(found) if found else ""))
        return on
    if len(found) == 1:
        return found[0]
    if not found:
        raise Away("אין טלפון מקושר ללשכה הזאת: אף לשכה מקושרת אינה מגישה את «הטלפון» (`dgo remote` מראה מה מוגש)")
    raise Usage("יש כמה טלפונים מקושרים — לבחור אחד עם --on: " + ", ".join(found))


def ask(office: str, path: str, body: dict | None = None, timeout: int = 60, run=subprocess.run,
        through: str = "") -> tuple[int, dict]:
    """One call through the link — this office's, or the hub's (`through`): the HTTP status and the door's JSON answer."""
    call = [office, ALIAS, path, "--json", "--timeout", str(timeout)]
    sent = None
    if body is not None:
        # the body goes in on stdin, never in the arguments: a message, or what is typed into the phone, would
        # otherwise be readable in the machine's process list
        call += ["-X", "POST", "-d", "@-"]
        sent = json.dumps(body, ensure_ascii=False)
    if through:
        # the same call, run on the hub: `via --stdin` hands the body to it there as it was handed here
        argv = [sys.executable, os.path.join(REPO, "scripts", "via.py"), through, "--timeout", str(timeout + 30),
                *(["--stdin"] if body is not None else []), "remote", *call]
    else:
        argv = [sys.executable, os.path.join(REPO, "scripts", "remote.py"), *call]
    try:
        got = run(argv, input=sent, capture_output=True, text=True, timeout=timeout + (180 if through else 90))
    except subprocess.TimeoutExpired:
        raise Away(f"הטלפון של {office} לא ענה בתוך {timeout} שניות") from None
    try:
        outer = json.loads(got.stdout[max(got.stdout.find("{"), 0):] if through else got.stdout)
        status = int(outer["status"])
    except (ValueError, KeyError, TypeError):
        said = (got.stderr or got.stdout or "").strip().splitlines()
        raise Away(f"אין דרך אל הטלפון של {office}: " + (said[-1] if said else f"exit {got.returncode}")) from None
    return answered(office, status, outer.get("body") or "")


def answered(office: str, status: int, text: str) -> tuple[int, dict]:
    """The door's answer as (status, JSON); a gateway's 502-504 with no `code` is the link's word, not the phone's."""
    try:
        doc = json.loads(text or "{}")
    except ValueError:
        doc = {"error": text.strip()[:300]}
    doc = doc if isinstance(doc, dict) else {"data": doc}
    if status in (502, 503, 504) and not doc.get("code"):
        # The LINK's answer, not the phone's — the phone's door names a `code` in every refusal. A phone that is
        # off or out of the network was read «הטלפון סירב (502)» (Azaria's run, 2026-12-18 18:31Z: the emulator
        # had stopped). It did not refuse: it did not answer, which is the word the recipes check a sent list for.
        said = str(doc.get("error") or "").strip()
        raise Away(f"הטלפון של {office} לא ענה: הקישור אליו החזיר {status}" + (f" — {said[:160]}" if said else ""))
    return status, doc


#: What a container of the hub's own network runs for one call: the request comes on stdin. Exit 98: the phone's
#: address did not answer AT ALL, so nothing was sent and it is safe to ask again.
ASK_THERE = """
import json,socket,sys,urllib.error,urllib.request as u
q=json.load(sys.stdin)
b=None if q["body"] is None else json.dumps(q["body"],ensure_ascii=False).encode()
r=u.Request(q["url"],data=b,headers={"Content-Type":"application/json"} if b is not None else {})
try:
    a=u.build_opener(u.ProxyHandler({})).open(r,timeout=q["timeout"]); s=a.status
except urllib.error.HTTPError as e:
    a=e; s=e.code
except urllib.error.URLError as e:
    sys.exit(98 if isinstance(e.reason,(socket.gaierror,ConnectionRefusedError)) else 99)
print(json.dumps({"office":q["office"],"status":s,"body":a.read().decode("utf-8","replace")}))
"""
#: What the hub's machine runs, in its checkout: WHICH phone, and its address on the link, are read from the hub's
#: own compiled registry in the same hop — never remembered here, so a second phone linked a minute ago is seen.
#: Not exactly one: exit 98, nothing sent, and the long way says which phones there are.
ON_HUB = """
import glob,json,subprocess,sys
c,there=sys.argv[1:3]
q=json.load(sys.stdin)
found={}
for f in glob.glob(".generated/registry/remote.*.phone.json"):
    try:
        d=json.load(open(f,encoding="utf-8")); o=d["remote"]["office"]; base=d["door"]["base"]
    except (OSError,ValueError,KeyError,TypeError):
        continue
    if d.get("app")=="phone" and q["on"] in ("",o): found[o]=base
if len(found)!=1: sys.exit(98)
(o,base),=found.items()
q.update(office=o,url=base+q["path"])
sys.exit(subprocess.run(["docker","exec","-i",c,"python3","-c",there],input=json.dumps(q).encode()).returncode)
"""


def quick(on: str, path: str, body: dict | None, through: str, timeout: int = 60,
          run=subprocess.run) -> tuple[int, dict, str] | None:
    """One call to the phone linked to the hub, in ONE hop: finding the phone and asking it. The long way (`far`,
    then `ask` through `dgo via`) starts the whole `dgo` on the hub twice — 6-14 s a verb, of which the phone's own
    part is under half a second (DGO-4433).

    None: the request certainly never left the hub, so the caller may ask the long way. Anything less certain is
    Away — a message must not be sent twice."""
    sys.path.insert(0, os.path.join(REPO, "scripts"))
    import via                                              # its `pick` and WHERE: that office's container and checkout
    order = {"command": f"{via.pick(through)}{via.WHERE}exec python3 -c {shlex.quote(ON_HUB)} \"$C\" {shlex.quote(ASK_THERE)}",
             "timeout": timeout + 10,
             "stdin": json.dumps({"on": on, "path": path, "body": body, "timeout": timeout}, ensure_ascii=False)}
    try:
        got = run([sys.executable, os.path.join(REPO, "scripts", "remote.py"), through, "computers",
                   "/api/computers/computer_local-local/exec", "--json", "--timeout", str(timeout + 20),
                   "-X", "POST", "-d", "@-"],
                  input=json.dumps(order, ensure_ascii=False), capture_output=True, text=True, timeout=timeout + 60)
    except subprocess.TimeoutExpired:
        raise Away(f"הטלפון לא ענה בתוך {timeout} שניות") from None
    try:
        out = json.loads(json.loads(got.stdout)["body"])
    except (ValueError, KeyError, TypeError):
        out = {}
    if out.get("code") in (97, 98):                         # 97: via's own «no checkout there»
        return None
    try:
        inner = json.loads(out["stdout"])
        office, status, text = str(inner["office"]), int(inner["status"]), inner.get("body") or ""
    except (ValueError, KeyError, TypeError):
        raise Away(f"הקריאה לטלפון דרך {through} נקטעה — ייתכן שהגיעה אליו; לבדוק לפני ניסיון נוסף") from None
    return *answered(office, status, text), office


def when(ms) -> str:
    try:
        return time.strftime("%d/%m %H:%M", time.localtime(int(ms) / 1000))
    except (TypeError, ValueError, OverflowError, OSError):
        return "—"


def say(verb: str, d: dict, extra: str = "") -> list[str]:
    """What a person reads for one answer — a line per thing."""
    if verb == "status":
        allowed = d.get("allowed") or {}
        given = [name for key, name in ALLOWED if allowed.get(key)]
        missing = [name for key, name in ALLOWED if not allowed.get(key)]
        battery = f"סוללה {d.get('battery')}%" + (" · בטעינה" if d.get("charging") else "") if d.get("battery") is not None else ""
        lines = [" · ".join(x for x in (str(d.get("model") or "טלפון"), f"אנדרואיד {d.get('android')}",
                                         battery, f"רשת {d.get('network') or 'אין'}",
                                         str(d.get("operator") or "")) if x)]
        lines.append("מותר: " + (", ".join(given) or "כלום"))
        if missing:
            lines.append("לא אושר בטלפון: " + ", ".join(missing) + " — מאשרים במסך «הטלפון» שבמכשיר")
        box = d.get("containers")                       # an app from before phone.38 does not say it
        if isinstance(box, dict):
            engine = {"hardware": "בחומרה, מהיר", "emulated": "בהדמיה, איטי", "none": "אין מנוע"}.get(box.get("engine"), "לא ידוע")
            lines.append(f"מכולות על הטלפון: {engine} · " + ("המכונה מותקנת" if box.get("installed") else "המכונה לא מותקנת")
                         + f" · {box.get('free_gb')} GB פנויים" + (f" · {box.get('why')}" if box.get("why") else ""))
        return lines
    if verb == "sms.send":
        return [f"נשלח אל {d.get('to')}" + (f" ({d.get('parts')} חלקים)" if (d.get("parts") or 1) > 1 else "")]
    if verb == "sms.list":
        box = {"inbox": "התקבל", "sent": "נשלח", "failed": "נכשל", "out": "יוצא"}
        return [f"{when(m.get('at'))}  {box.get(m.get('box'), m.get('box') or '')}  {m.get('with')}  {m.get('text')}"
                for m in d.get("messages") or []] or ["אין הודעות"]
    if verb == "sms.show":
        return [f"השיחה עם {d.get('showing')} פתוחה על מסך הטלפון"]
    if verb == "call":
        return [f"מחייג אל {d.get('calling')}"]
    if verb == "hangup":
        return ["השיחה נותקה" if d.get("ended") else "לא הייתה שיחה לנתק"]
    if verb == "calls":
        kind = {"out": "יוצאת", "in": "נכנסת", "missed": "לא נענתה", "rejected": "נדחתה"}
        return [f"{when(c.get('at'))}  {kind.get(c.get('kind'), c.get('kind') or '')}  {c.get('with')}  {c.get('seconds')} שנ׳"
                for c in d.get("calls") or []] or ["אין שיחות ביומן"]
    if verb == "apps":
        return [f"{a.get('package')}  {a.get('name')}" for a in d.get("apps") or []] or ["אין יישומים"]
    if verb == "open":
        return [f"נפתח: {d.get('opened')}"]
    if verb == "screen":
        return [f"צילום המסך: {extra} ({d.get('width')}×{d.get('height')}, {d.get('bytes')} בתים)"]
    if verb == "read":
        lines = [f"על המסך: {d.get('package')}"]
        for it in d.get("items") or []:
            at = it.get("at") or [0, 0, 0, 0]
            mark = "לחיץ " if it.get("press") else ("שדה " if it.get("edit") else "")
            lines.append(f"  {mark}[{(at[0] + at[2]) // 2},{(at[1] + at[3]) // 2}]  {it.get('text') or it.get('label') or it.get('id') or ''}")
        return lines + (["  … (המסך ארוך: רק ההתחלה)"] if d.get("cut") else [])
    if verb == "contacts":
        found = ["  ".join(str(x) for x in (c.get("name"), c.get("label"), c.get("number")) if x)
                 for c in d.get("contacts") or []]
        if not found:
            return ["אין בטלפון איש קשר בשם הזה"]
        return found + (["… ויש עוד: שם מלא יותר מצמצם"] if d.get("more") else [])
    if verb == "location":
        try:
            where = f"{float(d.get('lat')):.5f},{float(d.get('lon')):.5f}"
        except (TypeError, ValueError):
            return ["הטלפון ענה, אבל בלי מיקום"]
        accuracy = f"  דיוק {round(float(d['accuracy_m']))} מ׳" if isinstance(d.get("accuracy_m"), (int, float)) else ""
        stale = "  (המיקום האחרון שהטלפון ידע, לא של עכשיו)" if d.get("stale") else ""
        return [f"{where}{accuracy}  {when(d.get('at'))}{stale}"]
    if verb == "remind":
        about = "" if d.get("exact", True) else " (בערך: הטלפון הזה לא מרשה ליישום שעה מדויקת)"
        return [f"תזכורת {d.get('id')} נקבעה ל-{d.get('when')}{about}"]
    if verb == "reminders":
        return [f"{r.get('id')}  {r.get('when')}  {r.get('text')}" for r in d.get("reminders") or []] or ["אין תזכורות ממתינות"]
    if verb == "reminder.cancel":
        return [f"תזכורת {d.get('id')} בוטלה"]
    if verb == "navigate":
        # several maps apps and none chosen: Android's own chooser is what opened, and the owner picks on the phone
        tail = (f" ({d.get('opened')})" if d.get("opened")
                else " — הטלפון שואל באיזה יישום לנווט: בוחרים על המסך שלו, פעם אחת" if d.get("choose") else "")
        return [f"הניווט נפתח בטלפון: {d.get('to')}{tail}"]
    if verb == "use":
        return [f"{a.get('id')}  {a.get('he')}  " + (" · ".join(f"{k} ({v.get('he')})" for k, v in (a.get("acts") or {}).items())
                                                     or "פתיחה, מסך והקשות בלבד") for a in d.get("apps") or []]
    if verb == "use.ask":
        return [f"התבקש בטלפון: {d.get('asked')}"]
    if verb == "log":
        return [f"{r.get('at')}  {'✓' if r.get('ok') else '✗'}  {r.get('who')}  {r.get('op')}  {r.get('what') or ''}  {r.get('code') or ''}".rstrip()
                for r in d.get("log") or []] or ["היומן ריק"]
    return ["בוצע"]


def whole(n: str, what: str) -> int:
    if not n.lstrip("-").isdigit():
        raise Usage(f"{what}: מספר שלם, לא «{n}»")
    return int(n)


def said(stdin, *keys: str) -> dict | None:
    """A verb's words from stdin — JSON holding each of these as a string that is not empty — or None.

    Never «None» as a message: a null, a number or a missing word is no body at all."""
    try:
        doc = json.loads((stdin or sys.stdin).read())
        got = {k: doc[k] for k in keys}
    except (ValueError, KeyError, TypeError):
        return None
    return got if all(isinstance(v, str) and v for v in got.values()) else None


def plan(args: list[str], stdin=None) -> tuple[str, str, dict | None, str]:
    """A verb's arguments as (name, path, body, file): the call it is, before anything is sent."""
    if not args:
        raise Usage("חסר פועל — `dgo phone --help`")
    verb, rest = args[0], args[1:]
    if verb == "sms" and rest and rest[0] in ("send", "list", "show"):
        verb, rest = "sms." + rest[0], rest[1:]
    elif verb == "messages":
        verb = "sms.list"
    elif verb == "sms":
        verb = "sms.send"
    if verb == "status" and not rest:
        return verb, "/api/status", None, ""
    if verb == "sms.send":
        if rest:
            if len(rest) < 2:
                raise Usage("dgo phone sms send <to> <text…>")
            return verb, "/api/sms/send", {"to": rest[0], "text": " ".join(rest[1:])}, ""
        body = said(stdin, "to", "text")
        if body is None:
            raise Usage('dgo phone sms send <to> <text…>   או {"to": "…", "text": "…"} ב-stdin')
        return verb, "/api/sms/send", body, ""
    if verb == "sms.list":
        n, box = 20, "all"
        for a in rest:
            if a in ("inbox", "sent", "all"):
                box = a
            else:
                n = whole(a, "dgo phone sms list [N] [inbox|sent]")
        return verb, f"/api/sms?limit={n}&box={box}", None, ""
    if verb == "sms.show" and len(rest) == 1:
        return verb, "/api/sms/show", {"to": rest[0]}, ""
    if verb == "call" and len(rest) == 1:
        return verb, "/api/call", {"to": rest[0]}, ""
    if verb == "hangup" and not rest:
        return verb, "/api/call/end", {}, ""
    if verb in ("calls", "log") and len(rest) <= 1:
        n = whole(rest[0], f"dgo phone {verb} [N]") if rest else 20
        return verb, f"/api/{verb}?limit={n}", None, ""
    if verb == "apps" and not rest:
        return verb, "/api/apps", None, ""
    if verb == "open" and len(rest) == 1:
        return verb, "/api/apps/open", {"package": rest[0]}, ""
    if verb == "use" and not rest:
        return verb, "/api/use", None, ""
    if verb == "use" and len(rest) >= 2:
        # what is asked for is the person's own words: as arguments, or as JSON on stdin like a message
        body = {"q": ""} if rest[1] in BARE else {"q": " ".join(rest[2:])} if rest[2:] else said(stdin, "q")
        if body is None:
            raise Usage('dgo phone use <app> <act> <what…>   או {"q": "…"} ב-stdin')
        return "use.ask", "/api/use", {"app": rest[0], "act": rest[1], **body}, ""
    if verb == "screen" and len(rest) <= 1:
        return verb, "/api/screen?as=json", None, rest[0] if rest else ""
    if verb == "read" and not rest:
        return verb, "/api/screen/text", None, ""
    if verb == "tap" and len(rest) == 2:
        return verb, "/api/input", {"action": "tap", "x": whole(rest[0], "x"), "y": whole(rest[1], "y")}, ""
    if verb == "swipe" and len(rest) in (4, 5):
        n = [whole(a, "dgo phone swipe <x1> <y1> <x2> <y2> [ms]") for a in rest]
        return verb, "/api/input", dict(zip(("x1", "y1", "x2", "y2", "ms"), n), action="swipe"), ""
    if verb == "type" and rest:
        return verb, "/api/input", {"action": "type", "text": " ".join(rest)}, ""
    if verb == "key" and len(rest) == 1 and rest[0] in KEYS:
        return verb, "/api/input", {"action": "key", "key": rest[0]}, ""
    # a name, a reminder's words and a place are a person's own words: as arguments, or — a name with a geresh
    # in it, words nobody else on the machine should read in the process list — as JSON on stdin, like a message
    if verb == "contacts":
        body = {"q": " ".join(rest)} if rest else said(stdin, "q")
        if body is None:
            raise Usage('dgo phone contacts <name…>   או {"q": "…"} ב-stdin')
        return verb, "/api/contacts/find", body, ""
    if verb == "location" and not rest:
        return verb, "/api/location", None, ""
    if verb in ("reminder", "reminders") and len(rest) == 2 and rest[0] == "cancel":
        return "reminder.cancel", "/api/reminders/cancel", {"id": whole(rest[1], "dgo phone reminder cancel <id>")}, ""
    if verb == "reminders" and not rest:
        return verb, "/api/reminders", None, ""
    if verb == "remind" and len(rest) != 1:
        if not rest:
            body = said(stdin, "at", "text")
            if body is None:
                raise Usage('dgo phone remind <when> <text…>   או {"at": "…", "text": "…"} ב-stdin')
            return verb, "/api/reminders", body, ""
        at, words = rest[0], rest[1:]
        # «2026-12-28 09:00» is one time written as two words
        if len(rest) >= 3 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", at) and re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", rest[1]):
            at, words = f"{at}T{'0' * (rest[1][1] == ':')}{rest[1]}", rest[2:]
        return verb, "/api/reminders", {"at": at, "text": " ".join(words)}, ""
    if verb == "navigate":
        body = {"to": " ".join(rest)} if rest else said(stdin, "to")
        if body is None:
            raise Usage('dgo phone navigate <to…>   או {"to": "…"} ב-stdin')
        return verb, "/api/navigate", body, ""
    raise Usage(f"dgo phone {' '.join(args)}: לא פועל של הטלפון, או שחסר לו משהו — `dgo phone --help`")


def save(office: str, d: dict, file: str) -> str:
    """The screenshot the answer carries, written as a PNG; the answer keeps its size and loses the base64."""
    png = base64.b64decode(d.pop("png", "") or "")
    if not png.startswith(b"\x89PNG"):
        raise Away("הטלפון ענה, אבל לא בתמונה")
    if not file:
        folder = os.path.join(REPO, "ci-artifacts", "phone")
        os.makedirs(folder, exist_ok=True)
        file = os.path.join(folder, f"{office}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}.png")
    with open(file, "wb") as f:
        f.write(png)
    d["file"] = file
    return file


def reach(on: str, path: str, body: dict | None) -> tuple[int, dict, str]:
    """One call to the phone by the shortest way there is: this office's own link, else the hub's in one hop, else
    — only when that hop sent nothing — the long way round."""
    near, through = phones(), hub()
    if through and not (near and on in ("", *near)):
        got = quick(on, path, body, through)
        if got:
            return got
    found, through = route(on, near, through)
    office = pick(on, found)
    return *ask(office, path, body, through=through), office


FLOW_EVERY = 5              # seconds between two looks at the phone's log


def fresh(rows: list[dict], seen: set[str]) -> list[dict]:
    """The log's rows not shown yet, the oldest first; `seen` learns them."""
    out = []
    for r in reversed(rows):
        mark = json.dumps(r, sort_keys=True, ensure_ascii=False)
        if mark not in seen:
            seen.add(mark)
            out.append(r)
    return out


def flow(on: str, n: int, once: bool, as_json: bool, sleep=time.sleep) -> int:
    """What is asked of the phone, as it happens. The phone's own log is the source — it names the act and who
    asked, never a text, a name or a place — so nothing more is told here than `log` tells."""
    seen: set[str] = set()
    first = True
    while True:
        try:
            status, d, _ = reach(on, f"/api/log?limit={n if first else 50}", None)
            if status >= 400:
                raise Away(str(d.get("error") or status))
            for r in fresh(d.get("log") or [], seen):
                print(json.dumps(r, ensure_ascii=False) if as_json else say("log", {"log": [r]})[0], flush=True)
            if first and not once:
                # what was there before the window is not news either
                _, d, _ = reach(on, "/api/log?limit=50", None)
                fresh(d.get("log") or [], seen)
            first = False
        except Away as e:
            if first or once:
                raise
            print(str(e), file=sys.stderr, flush=True)      # a phone out of reach comes back; the watch goes on
        if once:
            return 0
        sleep(FLOW_EVERY)


def main(argv: list[str]) -> int:
    # The flags come BEFORE the verb, and everything from the verb on is the verb's own: a message may hold the
    # words «--on» and «--json», and they are sent as written, never taken as where to send it.
    on, as_json, args, it = "", False, [], iter(argv)
    for a in it:
        if a in ("-h", "--help", "help"):
            print((__doc__ or "").strip())
            return 0
        if a == "--on":
            on = next(it, "")
            if not on:
                print("--on <office>", file=sys.stderr)
                return 2
        elif a == "--json":
            as_json = True
        elif a.startswith("--"):
            print(f"dgo phone: דגל לא מוכר {a}", file=sys.stderr)
            return 2
        else:
            args = [a, *it]
    try:
        if args[:1] == ["flow"]:
            rest = [a for a in args[1:] if a not in ("--once", "-n")]
            if len(rest) > 1:
                raise Usage("dgo phone flow [N] [--once]")
            n = whole(rest[0], "dgo phone flow [N] [--once]") if rest else 10
            return flow(on, max(1, min(n, 50)), "--once" in args, as_json)
        verb, path, body, file = plan(args)
        status, d, office = reach(on, path, body)
        if status < 400 and verb == "screen":
            file = save(office, d, file)
    except Usage as e:
        print(str(e), file=sys.stderr)
        return 2
    except Away as e:
        print(str(e), file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 0
    if as_json:
        print(json.dumps(d, ensure_ascii=False))
    if status >= 400:
        if verb in ("use", "use.ask") and status == 404:
            d["error"] = "גרסת היישום שבטלפון עוד לא מכירה בקשות ליישומים (DGO-4433) — צריך לעדכן אותה"
        if not as_json:
            print(f"{d.get('error') or 'הטלפון סירב'} ({d.get('code') or status})", file=sys.stderr)
        # 503 with «bridge»: nothing answered. Everything else — a refusal, «pending», «busy» — is the phone's word
        return 3 if status == 503 else 1
    if not as_json:
        print("\n".join(say(verb, d, file)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
