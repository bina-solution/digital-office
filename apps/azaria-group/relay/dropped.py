#!/usr/bin/env python3
"""dropped — a model provider that refuses the office leaves the group's route by itself, and comes back the moment it
answers again (DGO-3119).

WHY. On 2026-12-09 at 14:42:50Z DeepSeek's balance ran out. Every Azaria turn then ended «QUOTA 402: Insufficient
Balance», and the owner's group heard nothing for more than an hour
(issues/azaria-goes-silent-when-deepseeks-balance-runs-out-and-nothing-says-so.yaml):
- the answerer's door (azaria) runs on DeepSeek;
- the group's «/model ds» sent every plain message to DeepSeek as well;
- nothing in the relay read the 402 as «this provider cannot answer now».
The Claude door (bina-claude) answered all along: measured at 15:5xZ, a session's first words came 33 s after its start,
which is the desktop app's own pace. The local models did not: the Dell's gave no word in 90 s, and Exampleu's server was
killed. The run's manager, for the owner: «a provider that answers 402 or 401 is dropped from the route by itself, with
one line in the status saying so, and comes back once it answers 200».

WHAT. One record, in the relay's own store (/data/relay/dropped.json), read by every thread of the relay, by run.py and
by the screen's server:
{provider id: {"status": 402, "since": epoch, "words": "…", "model": "…", "probed": epoch}, "_back": {provider: epoch}}.
- A refusal drops the provider (`drop`), kept once with the time it began. A refusal is seen in three places:
  - quick.py's first words, on a 402 only: a 401 there may be the relay's own lease gone stale after a rotation in
    the vault, so quick leases again and leaves the 401 to the door's own word;
  - a routed turn that ended with one (route.conclude);
  - the group's own session, whose last turn the door logged as refused (`from_turn`, run.py's watch, every 30 s,
    from the door's own log, so it costs nothing). Only a turn that ended after the provider last came back counts,
    so an old refusal never drops it again.
- While a provider is dropped it stays wherever he chose it (DGO-3158 — the owner, msg 3979: «תפסיק לעשות ספקים
  דינמיים, מודל הוא קבוע ומשתנה על ידי»; until then the group fell to the Claude door, run.door_of, and its «/model»
  messages to the answerer, route.usable): a routed message says its refusal in his reply (route.error_line), the
  group's own session's first refusal is noted on DGO-2750 only and never said in the group (run.tell_refused, msg 4714), and the status and «/model»'s line
  say it; he changes the model.
- It comes back (`back`) the moment it answers: a routed answer, quick.py's words, or run.py's probe (`tick`, also
  while the relay idles). The probe asks each dropped provider that quick.py can ask for one token every PROBE_S,
  through Azaria's app (DGO-3143). A probe that gets no answer, or any other status (a 429, a 500), moves nothing.
  A provider with no refusal for RETRY_S is put back, asked or not, and the next message asks it. One dropped again
  soon after it came back is asked half as often each time (`drop`). A provider that is up is never probed.
"""
import calendar
import json
import os
import re
import threading
import time

import language

#: the statuses that drop a provider: its balance is spent (402), it refuses the office's key (401)
REFUSED = (401, 402)
PROBE_S = 300                    # a dropped provider the relay can ask itself is asked again this often…
FLAP_S = 900                     # …and one dropped again this soon after it came back is asked half as often each time
WAIT_MAX = 3600                  # …down to once an hour
RETRY_S = 1800                   # a provider with no refusal for this long is put back, asked or not: the next message asks it
BACK = "_back"                   # the record's own keys: when each provider last came back,
WAIT = "_wait"                   # and how long it waited between asks when it was last dropped
_LOCK = threading.Lock()


def path() -> str:
    """The record's file: DROPPED_FILE, which the two processes that keep it set from their data directory (`where`):
    the relay (run.main) and the screen's server (server.main). Unset, there is no record: nothing is read and nothing
    is written. So a test, or a tool run by hand in the relay's container, never drops a provider of the live office
    and never reads its record (the second reader: a test that met a 401 wrote /data/relay/dropped.json)."""
    return os.environ.get("DROPPED_FILE") or ""


def where(data: str) -> str:
    """The record's file in a data directory (the relay's and the server's /data are the same one)."""
    return os.path.join(data, "relay", "dropped.json")


def _read(p: str = "") -> dict:
    p = p or path()
    if not p:
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def down(p: str = "") -> dict:
    """{provider: its record}: the providers dropped now. {} when none, or when the file cannot be read."""
    return {str(k): v for k, v in _read(p).items() if not str(k).startswith("_") and isinstance(v, dict)}


def is_down(pid: str, p: str = "") -> bool:
    return bool(pid) and pid in down(p)


def _num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _kept(doc: dict, key: str, pid: str) -> float:
    """One of the record's own numbers for a provider (BACK, WAIT); 0 when it has none."""
    got = doc.get(key)
    return _num((got if isinstance(got, dict) else {}).get(pid), 0.0)


def back_at(pid: str, p: str = "") -> float:
    """When the provider last came back (0: never, as far as the record knows)."""
    return _kept(_read(p), BACK, pid)


def _write(doc: dict, p: str = "") -> None:
    p = p or path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%d.tmp" % (p, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False)
    os.replace(tmp, p)


def _since(d, default: float) -> float:
    """When the record says the refusal began; `default` when it has no number there."""
    try:
        return float((d or {})["since"])
    except (KeyError, TypeError, ValueError):
        return default


def _epoch(at) -> float:
    """An event's ISO time («2026-12-09T15:50:17.980Z», azaria's log) as epoch seconds; None when it has none."""
    try:
        return float(calendar.timegm(time.strptime(str(at)[:19], "%Y-%m-%dT%H:%M:%S")))
    except (TypeError, ValueError):
        return None


def refusal(status) -> int:
    """The status as a number when it is one that drops a provider (401, 402), else 0."""
    m = re.match(r"\s*(\d{3})\b", str(status if status is not None else ""))
    s = int(m.group(1)) if m else 0
    return s if s in REFUSED else 0


#: a provider's words that its balance is spent, whatever status it puts them under: Z.ai answers an empty account
#: 429 {"code":"1113","message":"Insufficient balance or no resource package. Please recharge."}; Anthropic answers one
#: 400 {"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API. …"} (2026-12-23)
SPENT = re.compile(r"insufficient[ _]balance|no resource package|please recharge|\"1113\"|credit balance is too low", re.I)


#: the status an error's words open with: «429: {…», «400 {…», «API Error: 400 {…» (the Claude app's), «status: 400»
STATUS = re.compile(r"\s*(?:API Error:\s*|(?:HTTP |status:?)\s*)?(\d{3})\b", re.I)


def spent(status, words="") -> object:
    """The status a refusal amounts to: 402 for a 429 or a 400, or an error that names no status, whose words say the balance is spent (a rate limit is a 429
    too, a malformed request a 400, and both pass — only the provider's own «recharge» drops it), else `status` as it came. On 2026-12-15 from 17:30Z
    every GLM lane turn ended «429: … 1113 … Please recharge», read as a try: twelve of the owner's requests rested
    six hours each while no model could answer them, instead of «not tried, it does not rest»."""
    m = STATUS.match(str(status if status is not None else ""))
    return 402 if (not m or int(m.group(1)) in (400, 429)) and SPENT.search(str(words or "")) else status


def turn_status(err) -> object:
    """A turn's error (its `reason.error`) → the status it amounts to: its own `status`, else the «NNN:» its message
    opens with (the door passes Z.ai's 429 only in the message), through spent(). Azaria's own MISSING_CREDENTIAL is a
    401: the office holds no key for that provider, so nothing answers there. It has no status, and Exampleu's group stood
    on it for a week (1,073 turns, none answered) with nothing said on any screen (DGO-3524)."""
    if not isinstance(err, dict):
        return None
    if err.get("code") == "MISSING_CREDENTIAL":
        return 401
    words = err.get("message") or ""
    st = err.get("status")
    return spent(st if st not in (None, "") else words, words)


def clean(words) -> str:
    """The provider's own words, kept short and without a key's masked end or an address (route.error_line's rule)."""
    w = re.sub(r"\s*\(request_id:[^)]*\)", "", str(words or ""))
    w = re.sub(r"\*{2,}\S*", "***", w)
    return "" if re.search(r"://|\b[\w.-]+:\d{2,5}\b", w) else " ".join(w.split())[:160]


def drop(pid: str, status, words="", model: str = "", clock=time.time, log=None, p: str = "") -> bool:
    """The provider refused the office with `status`. True when this dropped it; False when it was dropped already (its
    record then takes the latest word, and the time it last refused and was asked), or when the status is not a
    refusal that drops one.

    A provider dropped again within FLAP_S of coming back flapped: the relay's own ask said 200 while the door's own
    key, or its account, is refused (the second reader). It is then asked half as often each time, down to WAIT_MAX,
    so a door that keeps refusing costs one message an hour at most, never one every few minutes."""
    s = refusal(status)
    if not pid or not s or not (p or path()):
        return False
    with _LOCK:
        doc = _read(p)
        had = doc.get(pid) if isinstance(doc.get(pid), dict) else None
        now = clock()
        came = _kept(doc, BACK, pid)
        if had is not None:
            wait = _num(had.get("wait"), PROBE_S)
        elif came and now - came < FLAP_S:
            wait = min(WAIT_MAX, 2 * max(_kept(doc, WAIT, pid), PROBE_S))
        else:
            wait = PROBE_S
        doc[pid] = {"status": s, "since": _since(had, now), "words": clean(words),
                    "model": model or (had or {}).get("model") or "", "probed": now, "refused": now, "wait": wait}
        kept = doc.get(WAIT) if isinstance(doc.get(WAIT), dict) else {}
        doc[WAIT] = dict(kept, **{pid: wait})
        try:
            _write(doc, p)
        except OSError as e:     # the store refused: said, and the provider is asked again at the next message
            if log:
                log("%s refused the office (HTTP %d) and was not recorded as dropped (%s)" % (pid, s, e))
            return False
    if had is None and log:
        log("%s refused the office (HTTP %d: %s): it leaves the group's route until it answers again%s"
            % (pid, s, why(s), "" if wait <= PROBE_S else
               " (dropped again within %d min of coming back: asked every %d min)" % (FLAP_S // 60, wait // 60)))
    return had is None


def back(pid: str, clock=time.time, log=None, p: str = "", how: str = "answers again") -> bool:
    """The provider answered: it is on the route again, and the time is kept (`from_turn` counts only later refusals).
    True when it was dropped. Cheap when it was not: one read, no write."""
    if not is_down(pid, p):
        return False
    with _LOCK:
        doc = _read(p)
        had = doc.pop(pid, None)
        if not isinstance(had, dict):
            return False
        now = clock()
        kept = doc.get(BACK) if isinstance(doc.get(BACK), dict) else {}
        doc[BACK] = dict(kept, **{pid: now})
        try:
            _write(doc, p)
        except OSError as e:
            if log:
                log("%s %s but was not taken off the dropped list (%s)" % (pid, how, e))
            return False
    if log:
        log("%s %s: it is back on the group's route (it was dropped %d min)"
            % (pid, how, max(0, int((now - _since(had, now)) // 60))))
    return True


def probed(pid: str, clock=time.time, p: str = "") -> None:
    """A probe that did not settle anything: its time is kept, so the next one waits PROBE_S again."""
    with _LOCK:
        doc = _read(p)
        if isinstance(doc.get(pid), dict):
            doc[pid]["probed"] = clock()
            try:
                _write(doc, p)
            except OSError:
                pass


def why(status) -> str:
    return {402: "its balance is spent", 401: "it refuses the office's key"}.get(refusal(status), "it refused")


#: the screen's words for a refusal, in the DGO's language (DGO-3486, msg 4834) — never its balance, in either: no
#: «נגמרה היתרה» / «היתרה» (the owner, msg 4714: «תפסיק לציין שהייתרה בדיפסיק נגמרה או בכל ספק אחר»)
WORDS = {
    "he": {402: "הספק לא עונה כרגע", 401: "הספק לא מקבל את המפתח של הלשכה", "else": "הספק סירב",
           "line": "%s לא עונה כבר %d דק׳: %s — %s. הוא נשאר המודל של הקבוצה עד שתחליף (%s, או במסך עזריה בקבוצה).",
           "model": "⁦/model⁩"},
    "en": {402: "the provider is not answering right now", 401: "the provider does not accept the DGO's key",
           "else": "the provider refused",
           "line": "%s has not answered for %d min: %s — %s. It stays the group's model until you change it (%s, or "
                   "on the Azaria group screen).",
           "model": "/model"},
}


def why_said(status, code: str = "") -> str:
    """The screen's words for `status`, in the DGO's language (`code`'s when given)."""
    w = language.words(WORDS, code)
    return w.get(refusal(status)) or w["else"]


def why_he(status) -> str:
    return why_said(status, "he")


def lines(doc=None, via: str = "", via_pid: str = "", clock=time.time) -> tuple:
    """(the CLI's lines, the screen's lines): one for each refusing provider, saying since when and why — and that it
    stays the group's model: nothing answers in its place (DGO-3158), he changes it. `via`, `via_pid`: kept for
    callers; no door is fallen to any more."""
    doc = down() if doc is None else doc
    en, said = [], []
    w = language.words(WORDS)
    for pid, d in sorted(doc.items()):
        mins = max(0, int((clock() - _since(d, clock())) // 60))
        s = d.get("status")
        en.append("%s refuses the office for %d min: HTTP %s, %s; it stays the group's model until he changes it "
                  "(/model, or the azaria-group screen)" % (pid, mins, s, why(s)))
        said.append(w["line"] % (pid, mins, s, why_said(s), w["model"]))
    return en, said


def door_path() -> str:
    return os.path.join(os.path.dirname(path()), "door-now.json") if path() else ""


def say_door(door: str, chosen: str, why_: str = "", service: str = "", provider: str = "") -> None:
    """run.py: the door the relay runs through now, when it is not the one the office chose (`why_`: the `provider`
    that refused), for the screen's status. The file is removed when the relay runs on the chosen door again, or does
    not run. Never fatal."""
    if not door_path():
        return
    try:
        if door == chosen:
            os.remove(door_path())
        else:
            _write({"door": door, "chosen": chosen, "why": why_, "service": service, "provider": provider,
                    "at": time.time()}, door_path())
    except OSError:
        pass


def door_now() -> dict:
    """{door, chosen, why, service, provider} while the relay runs through a door the office did not choose; {}
    otherwise."""
    doc = _read(door_path()) if door_path() else {}
    return doc if doc.get("door") else {}


#: a word of the app that nobody said again for this long is nobody's: the relay that kept it runs no more, or has not
#: heard the app since. run.py asks every pass of its watch (30 s) or of its idle loop (a minute), and one pass can
#: itself take minutes behind a slow door.
APP_STALE_S = 300


def app_path() -> str:
    return os.path.join(os.path.dirname(path()), "app-now.json") if path() else ""


def say_app(app=None, clock=time.time) -> None:
    """run.py's hear_app: what the Claude app the group's sessions open in says of itself while it is NOT ok — {id,
    code, error}, its own code and words (relay_group.door_app, DGO-4759) — kept with when that code was first heard
    (`since`) and last heard (`at`). An app heard ok has no record. A pass that did not hear it calls nothing: the
    record stays and ages (app_now). Never fatal."""
    if not app_path():
        return
    try:
        if not app:
            os.remove(app_path())
            return
        was = app_now(clock)
        same = (was.get("id"), was.get("code")) == (str(app.get("id") or ""), str(app.get("code") or ""))
        _write({"id": str(app.get("id") or ""), "code": str(app.get("code") or ""),
                "error": str(app.get("error") or "")[:500],
                "since": _num(was.get("since"), clock()) if same else clock(), "at": clock()}, app_path())
    except OSError:
        pass


def app_now(clock=time.time) -> dict:
    """{id, code, error, since, at} while the group's Claude app says it is not ok; {} otherwise — and once its word is
    APP_STALE_S old, or dated ahead of the clock."""
    doc = _read(app_path()) if app_path() else {}
    return doc if doc.get("at") and 0 <= clock() - _num(doc.get("at")) <= APP_STALE_S else {}


def from_turn(row, events, pid: str = "", model: str = "", clock=time.time, log=None, p: str = "") -> str:
    """The group's session as its door logs it: `row` (GET /v1/sessions/<id>: its `model`, {provider, model}) and the
    tail of its `events`. When its last ended turn was refused 401 or 402, and ended after the provider last came back,
    the provider is dropped. `pid`/`model` stand in when the row names none. → the provider this dropped, or ""."""
    ends = [e for e in events or [] if isinstance(e, dict) and e.get("type") == "turn.end"]
    reason = ends[-1].get("reason") if ends else None
    err = reason.get("error") if isinstance(reason, dict) and reason.get("kind") == "error" else None
    if not isinstance(err, dict) or not refusal(turn_status(err)):
        return ""
    m = (row or {}).get("model") if isinstance((row or {}).get("model"), dict) else {}
    pid, model = str(m.get("provider") or pid or ""), str(m.get("model") or model or "")
    at = _epoch(ends[-1].get("at"))
    if not pid or at is None or at <= back_at(pid, p):
        return ""                # an old refusal, from before it came back (or a log with no time to tell)
    if is_down(pid, p):
        return ""                # the same turn read again: it is no new refusal (its time would hold the probe off)
    return pid if drop(pid, turn_status(err), err.get("message") or "", model, clock, log, p) else ""


def tick(q, clock=time.time, log=None, p: str = "") -> list:
    """One pass of run.py's watch over the dropped providers (every 30 s; nothing is asked before it is due). `q` is
    quick.py's Quick, which asks a provider for one token through Azaria's app. → [(provider, "back")]."""
    changed = []
    for pid, d in down(p).items():
        now, wait = clock(), _num(d.get("wait"), PROBE_S)
        quiet = max(RETRY_S, wait)
        if now - _num(d.get("refused"), _since(d, now)) >= quiet:
            # no refusal for that long, whether it could not be asked (exampleu, no vault here), or its asks got no
            # answer (a timeout, a 500): it goes back, and the next message asks it (the second reader: such a
            # provider stayed off the route for good)
            if back(pid, clock, log, p, "had no refusal for %d min: it is put back" % (quiet // 60)):
                changed.append((pid, "back"))
            continue
        if q is None or not q.can(pid) or not d.get("model") or now - _num(d.get("probed")) < wait:
            continue
        try:
            status, words = q.probe(pid, d["model"])
        except Exception as e:  # noqa: BLE001 — no answer is no word from the provider: nothing moves
            probed(pid, clock, p)
            if log:
                log("%s was not asked (%s): it stays off the route" % (pid, type(e).__name__))
            continue
        if status == 200:
            if back(pid, clock, log, p, "answers 200 again"):
                changed.append((pid, "back"))
        elif refusal(spent(status, words)):   # its latest word (402 may turn 401) and the time it was asked
            drop(pid, spent(status, words), words, d["model"], clock, log, p)
        else:
            probed(pid, clock, p)
    return changed
