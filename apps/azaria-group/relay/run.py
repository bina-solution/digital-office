#!/usr/bin/env python3
"""run.py — the group's relay as azaria-group's own service, driven by the office's choices (azg-301, DGO-2504).

The relay (relay_group.py, beside this file) hands every message of ONE group to ONE agent session and renews that
session when it dies (DGO-2501). Until now an office started it by hand with its group and session on the command
line (`tg-group-relay-hp`, DGO-1339). Here it is started from the settings the screen, the CLI and the API write
(/data/settings.json) — so «עזריה קבועה בקבוצה» is a switch, not a container someone raised:

- `azaria.on` false, or no group chosen → the relay does not run; this says why once, and looks again every minute.
- `azaria.door` → which door answers: «claude» = the office's Claude Desktop (bina-claude) directly, «ds» = Azaria's
  app (bina-ds), on the engine chosen there as its default (adapter/engine.mjs: its own DeepSeek, or the Claude app). The door's action token comes from the vault, declared (the provider names this app in `token_readers`).
- `azaria.mode` → «all» hands on every message; «addressed» only «עזריה …», «/ask …», @the bot, or a reply to the bot.
- `group.source` → how the group is heard: «account» = the owner's Telegram account (the telegram app's stream); «bot»
  = the office's own bot, polled here (botsource.py, azg-201) — for an office whose group has only its bot in it.
- the cursor and the session are kept in /data/relay (the app's own store), so a restart, a deploy or a new door
  starts where the last one stopped.

A change of the group, the door, the mode or the switch ends the relay's run; the service's restart policy starts it
again with the new choices (the run reads them once — never two relays, never a half-changed one).
"""
import calendar
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("AZARIA_GROUP_DATA") or "/data"
DOORS = {"claude": ("http://bina-claude:3091", "bina-claude"), "ds": ("http://bina-ds:3081", "bina-ds")}
WATCHED = ("provider", "group", "azaria")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "server"))
import server  # noqa: E402 — the app's ONE reader of its settings (defaults, kinds, the old file's wrong values)


def log(msg):
    print("[azaria-group-relay] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def choices():
    st = server.load_settings()
    return {k: st[k] for k in WATCHED}


def why_idle(c):
    if not c["azaria"].get("on"):
        return "Azaria is switched off for the group (azaria.on=false)"
    if c["provider"] != "telegram":
        return "the provider «%s» has no relay yet (azg-204)" % c["provider"]
    if not (c["group"].get("chat_id") or c["group"].get("title")):
        return "no group is chosen yet (the screen's «הגדרה», or `./dgo azaria-group set group.chat_id=…`)"
    if c["azaria"].get("door") not in DOORS:
        return "unknown door «%s»" % c["azaria"].get("door")
    return ""


def env_for(c):
    url, service = DOORS[c["azaria"]["door"]]
    return {"AGENT_URL": url,
            "RELAY_AGENT_SERVICE": service,
            "RELAY_MODE": c["azaria"].get("mode") or "all",
            "RELAY_SETTINGS_FROM": "azaria-group",         # the screen then says its switches are obeyed
            "AGENT_TOKEN_FILE": "",                         # declared: the vault, never another app's volume
            "STATE_FILE": os.path.join(DATA, "relay", "last-id"),
            "SESSION_FILE": os.path.join(DATA, "relay", "session"),
            # «שולחן הבקשות» off: no sweeps; «שיחה חדשה כשהשיחה מתה» off: a dead session is said, never replaced
            **({} if c["azaria"].get("desk", True) else {"DESK_SWEEP_SECONDS": "0"}),
            # the desk's lanes (relay/lanes.py, DGO-2620): «» runs none
            "DESK_LANES": ",".join(c["azaria"].get("lanes") or []),
            **({} if c["azaria"].get("renew", True) else {"RELAY_ROTATE_SECONDS": "1e12", "RELAY_SILENT_SECONDS": "0"}),
            # heard through the office's bot: the relay reads the app's own stream, where botsource.py puts the group
            **({"RELAY_STREAM": botsource.STREAM, "RELAY_SOURCE": "bot"} if c["group"].get("source") == "bot" else
               {"RELAY_STREAM": "", "RELAY_SOURCE": "account"})}


sys.path.insert(0, HERE)
import relay_group  # noqa: E402 — the relay, beside this file
import botsource  # noqa: E402 — the group heard through the office's own bot (azg-201)
import reports  # noqa: E402 — the office's scheduled reports (azg-502…504)
try:                                   # a recording in the group, transcribed (voice.py, DGO-2118); without the file the
    import voice  # noqa: E402         # bot hears the group as before
except ImportError:
    voice = None


def another_relay(now=None):
    """A relay that is NOT this app's still writes this group's status (a container raised by hand): two relays would
    hand every message on twice — this one waits until that one stops (the second reader, DGO-2504)."""
    relay, _ = server.relay_status()
    if not relay or relay.get("settings_from") == "azaria-group":
        return ""
    now = now or time.time()
    age = now - server.grade.parse(relay.get("at"))
    # alive by the grader's own rule: written lately, OR said it would write later (a door call, a renewal, a pause —
    # exactly when a stuck group needs it most; the second reader)
    if age < 180 or now < server.grade.parse(relay.get("next_write_by")) + 60:
        return "another relay still answers this group (its status is %ds old) — it must stop first" % age
    return ""


def bot_identity(env):
    """The bot as Telegram knows it (getMe, with the vault's bot token): its @username — «addressed» — and its display
    name — so its own answers are never handed on as requests, whatever this office named it. Best effort."""
    try:
        tok = relay_group.bot_token(os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי")   # the relay's own default
    except Exception as e:  # noqa: BLE001 — the vault's answer; without it the relay still runs; it says so
        log("the bot's own name was not read (%s)" % type(e).__name__)
        return
    if not tok:
        return
    import http.client
    import json
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen("https://api.telegram.org/bot%s/getMe" % tok, timeout=20) as r:
            got = json.loads(r.read().decode("utf-8", "replace"))
        me = got.get("result") if isinstance(got, dict) else None   # an answer that is not an object is no name
        me = me if isinstance(me, dict) else {}
    except urllib.error.HTTPError as e:   # Telegram answered and refused: its own words (they hold no token) (G66)
        try:
            said = e.read().decode("utf-8", "replace")[:160]
        except (OSError, http.client.HTTPException, ValueError):
            said = ""
        log("the bot's own name was not read (HTTP %s: %s)" % (e.code, said))
        return
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:   # no answer, a broken one, or
        # an answer that is not JSON — the relay still runs (never fatal, as the broad except was)
        log("the bot's own name was not read (%s)" % type(e).__name__)
        return
    if me.get("username"):
        env["RELAY_BOT_USERNAME"] = me["username"]
    names = [n for n in (me.get("first_name"), me.get("username")) if n]
    if names:
        env["RELAY_BOT_NAMES"] = ",".join(names)


def first_session(c):
    """A new office has no session yet: open one with the brief, keep it, and only then run. "" when the door did not
    start one (the run waits a minute and asks again — never a restart loop)."""
    path = os.environ["SESSION_FILE"]
    if relay_group.read_state(path):
        return "ok"
    import uuid
    tried = os.path.join(os.path.dirname(path), "first-start")     # «<marker> <when>» of a start that may have opened one
    last = (relay_group.read_state(tried) or "").split()
    if len(last) == 2:
        marker, at = last[0], float(last[1])
        found = relay_group.session_started_since(at, "", tries=1, marker=marker)
        if found:
            relay_group.write_state(path, "%s\n\n0" % found)
            log("the group's first session, started earlier and not confirmed then, is %s (kept)" % found)
            return "ok"
        if time.time() - at < 1800:     # it may still appear: never a second first session within the gap
            return ""
    title = c["group"].get("title") or str(c["group"].get("chat_id") or "")
    # a marker only this brief carries: a start the door cannot confirm is then found by its content (brief_marker)
    marker = "session-" + uuid.uuid4().hex[:16]
    brief = relay_group.brief_text(os.path.join(HERE, "BRIEF.md"), "none (the group's first session)",
                                   "azaria-group starts the group's Azaria in this office (%s)" % marker, title)
    t0 = time.time()
    try:
        sid = relay_group.start_session(brief, "")
    except Exception as e:  # noqa: BLE001 — said, and asked again in a minute
        if not any(u in str(e) for u in relay_group.Answerer.UNSENT):
            relay_group.write_state(tried, "%s %d" % (marker, t0))   # it may have opened one: looked for next time
        log("the group's first session was not opened: %s" % str(e)[:200])
        return ""
    # a promise (a door at its cap) keeps its brief's marker: a start of it the door cannot confirm is found by it
    relay_group.write_state(path, "%s\n\n0%s" % (sid, "\n" + marker if sid.startswith("pending-") else ""))
    log("the group's first session is %s (kept)" % sid)
    return "ok"


def redis():
    r = relay_group.Redis(os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379")),
                          os.environ.get("REDIS_PASSWORD", ""), timeout=30)
    r.connect()
    return r


def cursor_time(cursor: str) -> float:
    """A redis stream id's own clock (its milliseconds part) as epoch seconds; 0 for none."""
    try:
        return int(str(cursor).split("-", 1)[0]) / 1000.0
    except ValueError:
        return 0.0


def last_heard(r) -> float:
    """When the group's last message reached the relay, by the status the ending run wrote (last_in.at) — 0 unknown.
    The cursor is NOT that: the account's stream carries the telegram app's own events too, so it moves on while the
    account hears nothing. The HP, 2026-11-26/27 (DGO-2620): the account was revoked at 18:56Z, its last group message
    was at 18:37Z, the cursor kept moving to 08:08Z — and a switch to the bot from the cursor's time skipped every
    message he wrote in those 13 hours as «heard already»."""
    try:
        doc = json.loads(r.cmd("GET", relay_group.STATUS_KEY) or "{}") or {}
        at = str(((doc.get("last_in") or {}).get("at")) or "")
        return calendar.timegm(time.strptime(at[:19], "%Y-%m-%dT%H:%M:%S")) if at else 0.0
    except (ValueError, TypeError, AttributeError, OSError, ConnectionError):
        return 0.0


def switched_to_bot(state: str) -> float:
    """Where the bot's reader starts, decided ONCE per switch and kept (relay/heard-through, relay/bot-since):
    - the relay's first run: from the bot's held day (Telegram keeps a day of a bot's updates) — the group's backlog,
      the relay's cursor set to the bot stream's end so nothing of it is skipped as «before now»;
    - a relay that heard the group another way until now (the account, or the bot before an account period): from
      where that relay STOPPED — its cursor's own time, less a second — so the switch's window is neither lost nor
      replayed, and a day the bot held while it was not the reader is not handed on again (the second reader, twice);
    - the bot already the reader: what was decided at its switch."""
    rdir = os.path.dirname(state)
    was = relay_group.read_state(os.path.join(rdir, "heard-through")) or ""
    kept = os.path.join(rdir, "bot-since")
    if not relay_group.read_state(state):
        relay_group.write_state(state, botsource.last_id(redis()))
        relay_group.write_state(kept, "0")
    elif was != "bot":
        # a minute's margin: the cursor is the office's clock when the account's event was written, a message's date is
        # Telegram's — an account catching up after a reconnect writes old dates late (the third round). A message
        # heard twice is the lesser harm than one lost
        since = max(0.0, cursor_time(relay_group.read_state(state)) - 60)
        heard = last_heard(redis())
        if heard:                     # from the last message the account really heard, never from a cursor that moved on
            since = min(since, heard - 60)
        relay_group.write_state(kept, "%.3f" % since)
        relay_group.write_state(os.path.join(rdir, "bot-offset"), "0")     # the bot's held day is filtered by `since`
    relay_group.write_state(os.path.join(rdir, "heard-through"), "bot")
    try:
        return float(relay_group.read_state(kept) or 0)
    except ValueError:
        return 0.0


def another_group_chosen(state: str, chosen: str) -> bool:
    """Another group CHOSEN (not the same group under a new id, which the reader writes as relay/moved-to): the old
    group's lines still unread on the bot stream are not the new group's — the relay starts at the stream's end (in bot
    mode it takes any id there; the third round). True when it did."""
    rdir = os.path.dirname(state)
    heard = relay_group.read_state(os.path.join(rdir, "heard-chat"))
    other = bool(heard and chosen and heard != chosen
                 and relay_group.read_state(os.path.join(rdir, "moved-to")) != chosen)
    if other:
        relay_group.write_state(state, botsource.last_id(redis()))
    relay_group.write_state(os.path.join(rdir, "heard-chat"), chosen)
    return other


def start_bot(c):
    """«bot»: the office's own bot is polled here, beside the relay, and the group's messages go on the app's stream
    (botsource.py) — the relay reads them there. None where the group is heard through the account."""
    if c["group"].get("source") != "bot":
        # heard through the account: said, so a later switch to the bot starts from this relay's cursor
        state = os.environ.get("STATE_FILE") or os.path.join(DATA, "relay", "last-id")
        relay_group.write_state(os.path.join(os.path.dirname(state), "heard-through"), "account")
        return None
    state = os.environ["STATE_FILE"]
    since = switched_to_bot(state)
    rdir = os.path.dirname(state)
    offset = os.path.join(rdir, "bot-offset")
    label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"
    another_group_chosen(state, str(c["group"].get("chat_id") or ""))

    def moved(new):
        # a group that became a supergroup (or one chosen by its name, now known by its id): the office's choice takes
        # the id, and the relay's run ends now (not at the watch's next look). A failure here is raised: the reader then
        # keeps its offset before that update and tries again (the second reader's second round)
        relay_group.write_state(os.path.join(rdir, "moved-to"), str(new))
        server.save_settings({"group": {"chat_id": str(new)}})
        relay_group.STOP.set()
    heard = start_voice(label)
    src = botsource.BotSource(c["group"].get("chat_id"), c["group"].get("title"),
                              lambda: relay_group.bot_token(label), redis, offset, on_moved=moved, since=since,
                              on_message=heard)
    t = threading.Thread(target=src.run, args=(relay_group.STOP,), daemon=True, name="bot")
    t.start()
    relay_group.ALIVE.append(t.is_alive)            # a dead reader is an unhealthy service, whatever the loop does
    return src


def start_voice(label: str):
    """A recording in the group is transcribed by itself and replied to (voice.py, DGO-2118) — on its own thread, so a
    long job never holds the bot's poll. `offer` for the bot's reader; None when it is off (AZG_TRANSCRIBE=0) or the
    files are missing."""
    if os.environ.get("AZG_TRANSCRIBE", "1") == "0" or voice is None or relay_group.commands is None:
        return None
    bot = relay_group.commands.Bot(lambda: relay_group.bot_token(label))
    tr = voice.Transcriber(bot.token, bot.reply)
    t = threading.Thread(target=tr.run, args=(relay_group.STOP,), daemon=True, name="voice")
    t.start()
    relay_group.ALIVE.append(t.is_alive)            # a dead transcriber is an unhealthy service
    log("voice: a recording in the group is transcribed by %s" % voice.ASR)
    return tr.offer


REPORTS_BUSY = threading.Event()


def start_reports():
    """The office's scheduled reports (reports.py), on their own thread from the service's start: they need the group
    and the bot, never Azaria's answering — an office with Azaria off still gets the reports it switched on. Each tick
    reads the settings again, so a report switched on the screen counts at once."""
    label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"

    def group():
        return server.load_settings().get("group") or {}

    def chat():
        # the office's choice by id; a group chosen by its title alone has the id the relay learned — only when that
        # status is THIS app's relay for THIS title (it is the office's one status, kept with no expiry: an earlier
        # group's, or a by-hand relay's, would send the reports elsewhere — the second reader's second look)
        g = group()
        if g.get("chat_id"):
            return g["chat_id"]
        st = server.relay_status()[0] or {}
        if g.get("title") and st.get("settings_from") == server.APP and st.get("chat") == g["title"]:
            return st.get("chat_id") or ""
        return ""

    def loop():
        # built HERE, not on the service's thread: its first look at redis may wait, the service's start must not
        rep = reports.Reports(
            server.load_settings,
            {"desk": lambda: reports.desk_report(relay_group.desk.all_records(redis()), time.time(), chat_id=chat()),
             "door-daily": lambda: reports.door_report(group_title=group().get("title") or ""),
             "herd": reports.herd_report,
             "search": lambda: reports.search_report(server.load_settings().get("search") or {},
                                                     os.path.join(DATA, "relay", "search.json"), log=log)},
            reports.telegram_post(lambda: relay_group.bot_token(label), chat),
            os.path.join(DATA, "relay", "reports.json"), redis_fn=redis, log=log)
        log("reports: the office's clock is %s" % rep.zone_name)
        while True:
            REPORTS_BUSY.set()              # the service's end waits for a report being made (never cut at «בהכנה»)
            try:
                rep.tick()
            except Exception as e:  # noqa: BLE001 — a tick that broke (the settings, the disk): the next one tries
                log("reports: the tick broke (%s)" % str(e)[:200])
            finally:
                REPORTS_BUSY.clear()
            time.sleep(20)
    t = threading.Thread(target=loop, daemon=True, name="reports")
    t.start()
    relay_group.ALIVE.append(t.is_alive)            # a dead scheduler is an unhealthy service
    return t


def watch(first):
    """Ask the relay to stop when a choice it was started with changes: it stops BETWEEN messages, never mid-step; the
    restart starts it with the new choice."""
    while not relay_group.STOP.wait(30):
        now = choices()
        if any(now.get(k) != first.get(k) for k in WATCHED):
            log("the group's choices changed — the relay stops between messages, and starts again with them")
            relay_group.STOP.set()


def main():
    # the service's heartbeat is ON here only: a by-hand run in the same container never beats for it (the reader)
    os.environ["RELAY_HEARTBEAT"] = os.environ.get("AZG_RELAY_HEARTBEAT") or ""
    start_reports()
    said = ""
    while True:
        # idle with its reason is healthy: the service does what the office chose (off, no group yet)
        relay_group.beat(time.time() + relay_group.BEAT_S)
        c = choices()
        why = why_idle(c) or another_relay()
        if not why:
            os.makedirs(os.path.join(DATA, "relay"), exist_ok=True)
            env = env_for(c)
            os.environ.update(env)
            relay_group.beat(time.time() + 300 + relay_group.BEAT_S)   # a first session's start may take the door 240 s
            if first_session(c):
                break
            why = "no session for the group yet (above)"
        if why != said:
            log("not running: " + why)
            said = why
        time.sleep(60)
    relay_group.beat(time.time() + relay_group.BEAT_S)
    env = {}
    bot_identity(env)
    os.environ.update(env)
    # the group as the office chose it — never another office's name as a default (`--chat ""` with only an id)
    argv = ["relay_group.py", "--chat", c["group"].get("title") or ""]
    if c["group"].get("chat_id"):
        argv += ["--chat-id", str(c["group"]["chat_id"])]
    log("running for «%s» (%s) through %s, answering %s, heard through %s"
        % (c["group"].get("title") or "?", c["group"].get("chat_id") or "?", os.environ["RELAY_AGENT_SERVICE"],
           "every message" if os.environ["RELAY_MODE"] == "all" else "only when addressed",
           "the office's bot" if c["group"].get("source") == "bot" else "the account"))
    threading.Thread(target=watch, args=(c,), daemon=True, name="watch").start()
    try:
        start_bot(c)
    except Exception as e:  # noqa: BLE001 — redis away at the start: the run ends and the restart asks again
        log("the bot's reader did not start (%s)" % str(e)[:200])
        return 3
    rc = relay_group.main(argv)
    deadline = time.time() + 60                 # a command's thread finishing its reply (the second reader)
    while time.time() < deadline and (REPORTS_BUSY.is_set() or any(
            t.is_alive() and t is not threading.main_thread() and t.name not in ("watch", "bot", "reports")
            for t in threading.enumerate())):
        time.sleep(1)
    return rc


if __name__ == "__main__":
    sys.exit(main())
