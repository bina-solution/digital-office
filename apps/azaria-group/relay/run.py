#!/usr/bin/env python3
"""run.py — the group's relay as azaria-group's own service, driven by the office's choices (azg-301, DGO-2504).

The relay (relay_group.py, beside this file) hands every message of ONE group to ONE agent session and renews that
session when it dies (DGO-2501). Until now an office started it by hand with its group and session on the command
line (`tg-group-relay-hp`, DGO-1339). Here it is started from the settings the screen, the CLI and the API write
(/data/settings.json) — so «עזריה קבוע בקבוצה» is a switch, not a container someone raised:

- `azaria.on` false, or no group chosen → the relay does not run; this says why once, and looks again every minute.
- `azaria.model` → WHO ANSWERS, the one setting (DGO-3338, context/dgo/azaria.md §4.4): «הגדר מודל <שם>», «/model»,
  the screen and the CLI write it. The ENGINE the group's own session runs on is DERIVED from it (route.door_of), always
  through Azaria's app (azaria), the one door (DGO-3143, msg 3844: «שעזריה בקבוצה מדבר רק עם עזריה ולא עם הספק»): a
  Claude model → «claude», the office's Claude Desktop (bina-claude) opened through the app (`engine: "claude"`); any
  other, and «off» (Azaria herself) → «ds», the app's own harness (`engine: "azaria"`, never its default-engine.json).
  `azaria.door`, which chose the engine beside the model and erased it when changed (msg 4718), is gone. The door's
  action token comes from the vault, declared (the provider names this app in `token_readers`).
- `azaria.mode` → «all» hands on every message; «addressed» only «עזריה …», «/ask …», @the bot, or a reply to the bot.
- `group.source` → how the group is heard: «account» = the owner's Telegram account (the telegram app's stream); «bot»
  = the office's own bot, polled here (botsource.py, azg-201) — for an office whose group has only its bot in it.
- the cursor and the session are kept in /data/relay (the app's own store), so a restart, a deploy or a new door
  starts where the last one stopped.

A change of the group, the derived door, the mode or the switch ends the relay's run; the service's restart policy
starts it again with the new choices (the run reads them once — never two relays, never a half-changed one). A new
model on the same door changes nothing here: every message reads it (route.group_model).
"""
import calendar
import html
import json
import os
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("AZARIA_GROUP_DATA") or "/data"
#: the compiler's index of this office's enabled apps (`.generated/registry`, mounted at /registry)
AGENT_CONTEXT_FILE = os.getenv("AZARIA_GROUP_AGENT_CONTEXT") or "/registry/agent-context.json"


def office_door(path=AGENT_CONTEXT_FILE, fallback=("http://azaria:3081", "azaria")):
    """(url, app id) of the enabled app providing `office-agent`/agent.v1, as the compiler lists it — so the app that
    answers the group is the one the office declares (DGO-3933: azaria replaced bina-ds by taking the capability), never
    a name written here. No index, or no provider in it: azaria, the door it always was."""
    try:
        with open(path, encoding="utf-8") as f:
            apps = (json.load(f) or {}).get("apps") or []
    except (OSError, ValueError, AttributeError):
        return fallback
    for a in apps:
        for c in (a.get("capabilities") or []) if isinstance(a, dict) else []:
            if (isinstance(c, dict) and c.get("name") == "office-agent" and c.get("interface") == "agent.v1"
                    and str(c.get("endpoint") or "").startswith("http") and a.get("id")):
                return str(c["endpoint"]).rstrip("/"), str(a["id"])
    return fallback


#: the one door, whatever the choice (DGO-3143): (its url, its service)
DOOR = office_door()
DOORS = {"claude": DOOR, "ds": DOOR}
#: each door's engine at the one door (relay_group.engine: RELAY_ENGINE), always named: «ds» is the app's own harness,
#: never «whatever the app's default-engine.json says» (DGO-3338: no home of «who answers» but the model) — and the app
#: it runs in, said in the status and the log
ENGINES = {"claude": "claude", "ds": "azaria"}
APPS = {"claude": "bina-claude", "ds": DOOR[1]}
WATCHED = ("provider", "group", "azaria")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "server"))
import server  # noqa: E402 — the app's ONE reader of its settings (defaults, kinds, the old file's wrong values)


def log(msg):
    print("[azaria-group-relay] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def choices():
    st = server.load_settings()
    return {k: st[k] for k in WATCHED}


def door_for(c) -> str:
    """The door the group's own session runs through: derived from `azaria.model` (route.door_of), never chosen."""
    return route.door_of(c["azaria"].get("model"))


def run_view(c) -> dict:
    """The choices a run is made of: the model only as the door it derives — a new model on the same door is read at
    each message and needs no restart; one on another door does (its engine is the run's). The effort is read at each
    start and never the run's (DGO-3976)."""
    view = json.loads(json.dumps(c))
    view["azaria"].pop("model", None)
    view["azaria"].pop("effort", None)
    view["azaria"]["door"] = door_for(c)
    return view


NO_GROUP = "no group is chosen yet (the screen's «הגדרה», or `./dgo azaria-group set group.chat_id=…`)"
STARTING = "starting: the group's session is being opened"


def why_idle(c):
    if not c["azaria"].get("on"):
        return "Azaria is switched off for the group (azaria.on=false)"
    if c["provider"] != "telegram":
        return "the provider «%s» has no relay yet (azg-204)" % c["provider"]
    if not (c["group"].get("chat_id") or c["group"].get("title")):
        return NO_GROUP
    return ""


#: why the relay does not run, in the owner's words, by the reason's opening words — the screen said «הוא לא רץ כאן»
#: while this relay waited, healthy, for a group to be chosen (DGO-2790)
WHY_HE = (("Azaria is switched off", "עזריה כבוי בקבוצה (הלשונית «עזריה בקבוצה» → «עזריה עונה בקבוצה»)"),
          ("the provider", "לספק הזה עוד אין מאזין — רק לטלגרם"),
          ("no group is chosen", "עוד לא נבחרה קבוצה"),
          ("another relay", "מאזין אחר עוד עונה בקבוצה הזו — הוא צריך לעצור קודם"),
          ("no session for the group", "השיחה של עזריה בקבוצה עוד לא נפתחה — מנסים שוב כל דקה"),
          ("starting", "נפתחת עכשיו השיחה של עזריה בקבוצה"))
IDLE_KEY = "dgo:azaria-group:relay:idle"     # server.IDLE_KEY reads it
IDLE_TTL_S = 180
LOOKING_S = 60                               # the setup card was on a screen this lately (server.looking touches it)
PEEK_S = 20                                  # the idle loop's pass while no group is chosen (the card may be looking)


def why_he(why: str) -> str:
    return next((he for start, he in WHY_HE if why.startswith(start)), why)


def tell_idle(why: str, ttl: int = IDLE_TTL_S) -> None:
    """Why the relay does not run, for the screen and the grader (server.relay_idle): its own key — never the relay's
    status, whose `last_in` a switch to the bot starts from (last_heard) — rewritten every pass of the idle loop, gone
    by itself once the service stops, and removed when the relay runs. Whether .env declares the bot's token rides
    along, never the value: the setup card's first step counts it."""
    doc = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "why": why, "he": why_he(why),
           "token_env": bool(os.environ.get("AZARIA_GROUP_BOT_TOKEN", "").strip())}
    _idle_cmd("SET", IDLE_KEY, json.dumps(doc, ensure_ascii=False), "EX", str(ttl))


def forget_idle() -> None:
    _idle_cmd("DEL", IDLE_KEY)


def say_idle(why: str) -> None:
    """Another relay answering the group is not this one waiting: its word would grade the group «down» whenever it was
    newer than that relay's status, and say the switches are obeyed when they are not (the second reader) — so none."""
    if why.startswith("another relay"):
        forget_idle()
    else:
        tell_idle(why)


def screen_looks() -> bool:
    try:
        return time.time() - os.path.getmtime(server.LOOKING_FILE) < LOOKING_S
    except OSError:
        return False


def _idle_cmd(*args):
    try:
        r = redis()
    except Exception:  # noqa: BLE001 — the screen's word; the loop goes on without it (a SET expires by itself)
        return None
    try:
        return r.cmd(*args)
    except Exception:  # noqa: BLE001
        return None
    finally:
        r.close()


def look_at_bot(c, why, looker):
    """No group chosen yet, and the setup card on a screen (server.looking — only where the card is shown, so never in
    an office whose owner's account hears the group): the setup's look at the bot (botsource.BotSource.peek) — who it
    is, the groups it was added to — for the card to offer (DGO-2790). The relay is the bot's one reader (botsource's
    rule), so this loop looks, never the screen's server; and only while someone looks, because a token pasted by
    mistake may be another reader's, whose long poll each look cuts (the second reader). → the looker to keep, or
    None once a group is chosen."""
    if why != NO_GROUP:
        return None
    if not screen_looks():
        return looker
    if looker is None:
        label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"
        looker = botsource.BotSource("", "", lambda: relay_group.bot_token(label), redis,
                                     os.path.join(DATA, "relay", "bot-offset"))
    try:
        looker.peek()
    except Exception as e:  # noqa: BLE001 — a look that broke is said on the screen, never the loop's end
        looker.say_error("the bot was not looked at (%s)" % looker.clean(e)[:160])
    looker.write_state()
    choose_the_only_group(looker)
    return looker


def choose_the_only_group(looker) -> bool:
    """The bot is in exactly ONE group and none is chosen: that group is the office's — the owner added the bot and the
    page still waited for a «בחר» (msg 2959). Two groups or more wait for his choice; «הגדרה» changes this one. The
    relay's next pass starts with it. Only on a FIRST setup — an office that heard a group before and cleared it is
    choosing another, and the one group the bot's held updates show may be the old one — and only while still none
    is chosen: a group typed in «הגדרה» during the look wins (the second reader). True when it chose."""
    chats = [c for c in looker.state.get("chats") or [] if c.get("status") not in ("left", "kicked") and c.get("id")]
    if len(chats) != 1:
        return False
    rdir = os.path.join(DATA, "relay")
    if any(relay_group.read_state(os.path.join(rdir, f)) for f in ("heard-chat", "heard-through")):
        return False
    now = server.load_settings()["group"]
    if now.get("chat_id") or now.get("title"):
        return False
    c = chats[0]
    try:
        server.save_settings({"group": {"chat_id": str(c["id"]), "title": str(c.get("title") or ""), "source": "bot"}})
    except ValueError as e:                          # the settings refuse it (their own rule): said, the card waits
        log("the only group was not chosen: %s" % e)
        return False
    log("the bot is in one group, «%s» (%s): chosen" % (c.get("title") or "?", c["id"]))
    return True


def lanes_env(spec) -> str:
    """The settings' lanes as `DESK_LANES`: a COUNT («4»), or one model per lane («deepseek-chat,opus»). «» is no lanes.
    A count is what a desk that names no provider looks like (lanes.py plan, msg 3429)."""
    if isinstance(spec, bool) or spec is None:
        return ""
    if isinstance(spec, int):
        return str(spec)
    return ",".join(str(w).strip() for w in spec if str(w).strip())


def env_for(c, door: str = ""):
    """The relay's settings from the office's choices. `door`: the one it runs through when it is not the model's own
    (door_for) — no door is fallen to any more (DGO-3158), so only a test names one. Every door keeps a session of its
    own (relay/session.<door>). Through a door that is not the model's it runs no desk lanes: the lanes run on the
    model he chose, and they never take the turns the group's answers need (bina-claude runs at most 4 at once)."""
    door = door or door_for(c)
    fell = door != door_for(c)
    url, service = DOORS[door]
    return {"AGENT_URL": url,
            "RELAY_AGENT_SERVICE": service,
            "RELAY_ENGINE": ENGINES[door],                  # the group's sessions on it, at the one door (DGO-3143)
            # the office's Claude Desktop, whose enabled instances a provider's limit moves the group to (DGO-3217)
            "RELAY_CLAUDE_APP": APPS["claude"],
            "RELAY_MODE": c["azaria"].get("mode") or "all",
            "RELAY_SETTINGS_FROM": "azaria-group",         # the screen then says its switches are obeyed
            "AGENT_TOKEN_FILE": "",                         # declared: the vault, never another app's volume
            "STATE_FILE": os.path.join(DATA, "relay", "last-id"),
            # keyed by the door, chosen or fallen to — never by the role: a change of choice continues the session that
            # door's engine already has (DGO-3159; the old `session` is read once, keyed_session)
            "SESSION_FILE": os.path.join(DATA, "relay", "session." + door),
            # the «@<model>» routes that left the list, where a restart finds them whatever redis came back with
            # (route.landed_keep, DGO-3095: redis keeps snapshots only, and a hard stop brought back answered routes)
            "ROUTE_LANDED_FILE": os.path.join(DATA, "relay", "route-landed.json"),
            # «שולחן הבקשות» off: no sweeps; «שיחה חדשה כשהשיחה מתה» off: a dead session is said, never replaced
            **({} if c["azaria"].get("desk", True) else {"DESK_SWEEP_SECONDS": "0"}),
            # the desk's lanes (relay/lanes.py, DGO-2620): «» runs none
            "DESK_LANES": "" if fell else lanes_env(c["azaria"].get("lanes")),
            **({} if c["azaria"].get("renew", True) else {"RELAY_ROTATE_SECONDS": "1e12", "RELAY_SILENT_SECONDS": "0"}),
            # heard through the office's bot: the relay reads the app's own stream, where botsource.py puts the group
            **({"RELAY_STREAM": botsource.STREAM, "RELAY_SOURCE": "bot"} if c["group"].get("source") == "bot" else
               {"RELAY_STREAM": "", "RELAY_SOURCE": "account"})}


sys.path.insert(0, HERE)
import relay_group  # noqa: E402 — the relay, beside this file
import botsource  # noqa: E402 — the group heard through the office's own bot (azg-201)
import reports  # noqa: E402 — the office's scheduled reports (azg-502…504)
import updates  # noqa: E402 — the items' events in short batched lines (DGO-3317)
import release_news  # noqa: E402 — a new public release told in the group, once (DGO-3510)
import route  # noqa: E402 — «@<model>» / «/<model>» and the group's «/» menu (DGO-2861)
try:
    import language  # noqa: E402 — the office's language: the lines it keeps on its items are in it (DGO-3486)
except ImportError:  # no language file: Hebrew, as route.py falls back
    language = None
try:                                   # a recording in the group, transcribed (voice.py, DGO-2118); without the file the
    import voice  # noqa: E402         # bot hears the group as before
except ImportError:
    voice = None
try:                                   # a provider that refuses the office leaves the route (dropped.py, DGO-3119);
    import dropped  # noqa: E402       # without the files the chosen door is the door, as before
    import quick  # noqa: E402
except ImportError:
    dropped = quick = None
try:                                   # a provider's balance said days before it runs out (balance.py, DGO-3139)
    import balance  # noqa: E402
except ImportError:
    balance = None

#: NO DOOR THE GROUP FALLS TO (DGO-3158 — the owner, msg 3979: «הכיוון הזה זה באג תפסיק לעשות ספקים דינמיים, מודל הוא
#: קבוע ומשתנה על ידי מתוך השיחה או מהיישום עזריה בקבוצה»). Until then a refusal of the chosen door's provider (402,
#: 401) moved the group to the Claude engine until it answered again (DGO-3119). The relay runs on the office's choice,
#: always; a refusal is recorded (dropped.py: the status, «/model»'s line, his reply's words) and asked again, and he
#: changes the choice — on the azaria-group screen, or «/model» in the group.


_DOOR_CATALOG = {}      # door -> (when read, its catalog): this file's own read of the door's catalog
_DOOR_SAID = set()      # the doors whose catalog read failed, said once an outage


def door_provider(door: str, model: str = "", clock=time.time) -> tuple:
    """(provider, model) the group's session answers on: the group's `model` where the door's catalog has it (the
    session is opened on it, relay_group.start_session), else the catalog's default (azaria:
    deepseek-official/deepseek-flash), read every route.CATALOG_S — the provider whose refusal of the group's session
    is recorded (answerer_refused);
    ("", "") on the Claude app's door (its own provider names none), or when its catalog was never read. Read here,
    never through route.catalog: that is ONE catalog in this process, the one the group's routes read (the second
    reader). A read that fails keeps the last one, said once an outage."""
    if ENGINES.get(door) == route.CLAUDE:
        return "", ""
    got = _DOOR_CATALOG.get(door)
    if not (got and clock() - got[0] < route.CATALOG_S):
        url, service = DOORS[door]
        try:
            doc = relay_group.door_json("GET", "/v1/models", None, os.environ.get("AGENT_TOKEN_FILE", ""),
                                        timeout=30, door=(url, service))
        except Exception as e:  # noqa: BLE001
            if door not in _DOOR_SAID:
                _DOOR_SAID.add(door)
                log("the provider %s answers on was not read (%s)" % (service, str(e)[:160]))
            return answers_on(got[1], model) if got else ("", "")
        _DOOR_SAID.discard(door)
        got = _DOOR_CATALOG[door] = (clock(), doc if isinstance(doc, dict) else {})
    return answers_on(got[1], model)


def answers_on(doc: dict, model: str = "") -> tuple:
    """(provider, model) of a harness session opened for the group's `model` in this catalog: the model's own when it
    has it (route.session_pick), else the catalog's default — what such a session runs on when nothing is selected."""
    pick = route.session_pick(model, doc, ENGINES["ds"])[0] if model else {}
    d = pick if pick.get("provider") else route.default_of(doc)
    return str(d.get("provider") or ""), str(d.get("model") or "")


TURN_TAIL = 12          # the group's session's last events, enough to hold its last turn's end


def answerer_refused(provider: str, model: str) -> str:
    """The group's session's last turn, from its door's own log (free: no model is asked): when the door refused it 401
    or 402 after the provider last came back, the provider is dropped (dropped.from_turn). The answerer's door runs on
    its own provider, so nothing else here sees that refusal: on 2026-12-09 every turn of the group's session ended
    «Insufficient Balance» for over an hour, and the relay handed it message after message. → the provider dropped,
    or ""."""
    tp = os.environ.get("AGENT_TOKEN_FILE", "")
    sid = ((relay_group.read_state(os.environ.get("SESSION_FILE") or "") or "").splitlines() or [""])[0].strip()
    if not sid or sid.startswith("pending-"):
        return ""
    q = urllib.parse.quote(sid)
    row = relay_group.door_json("GET", "/v1/sessions/%s" % q, None, tp, timeout=20)
    evs = (relay_group.door_json("GET", "/v1/sessions/%s/messages?limit=%d" % (q, TURN_TAIL), None, tp, timeout=20)
           or {}).get("events")
    return dropped.from_turn(row, evs, provider, model, log=log)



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


#: the bot's last getMe answer: a getMe that fails (three times on 2026-12-11, URLError) still names the bot, so the
#: code needs no office's bot name as a default (DGO-2276)
BOT_ME = os.path.join(DATA, "relay", "bot-me.json")


def bot_identity(env):
    """The bot as Telegram knows it (getMe, with the vault's bot token): its @username — «addressed» — and its display
    name — so its own answers are never handed on as requests, whatever this office named it. Best effort: when
    Telegram does not answer, the last answer it gave (BOT_ME) names it."""
    import json
    me = _get_me()
    if me:
        try:
            os.makedirs(os.path.dirname(BOT_ME), exist_ok=True)
            with open(BOT_ME + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"username": me.get("username") or "", "first_name": me.get("first_name") or ""}, f)
            os.replace(BOT_ME + ".tmp", BOT_ME)
        except OSError as e:
            log("the bot's name was not kept (%s)" % type(e).__name__)
    else:
        try:
            with open(BOT_ME, encoding="utf-8") as f:
                me = json.load(f)
            me = me if isinstance(me, dict) else {}
            if me:
                log("the bot's last known name is used (%s)" % (me.get("username") or me.get("first_name")))
        except (OSError, ValueError):
            me = {}
    if me.get("username"):
        env["RELAY_BOT_USERNAME"] = me["username"]
    names = [n for n in (me.get("first_name"), me.get("username")) if n]
    if names:                      # added to the office's own (.env RELAY_BOT_NAMES), never in place of them
        have = [n.strip() for n in os.environ.get("RELAY_BOT_NAMES", "").split(",") if n.strip()]
        env["RELAY_BOT_NAMES"] = ",".join(dict.fromkeys(have + names))


def _get_me() -> dict:
    """getMe's `result`, {} when it was not read (each reason logged)."""
    try:
        tok = relay_group.bot_token(os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי")   # the relay's own default
    except Exception as e:  # noqa: BLE001 — the vault's answer; without it the relay still runs; it says so
        log("the bot's own name was not read (%s)" % type(e).__name__)
        return {}
    if not tok:
        return {}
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
        return {}
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:   # no answer, a broken one, or
        # an answer that is not JSON — the relay still runs (never fatal, as the broad except was)
        log("the bot's own name was not read (%s)" % type(e).__name__)
        return {}
    return me


def door_engine() -> str:
    """The engine Azaria's app runs a session on by default (GET /v1/engine: «azaria» or «claude»), "" when not read."""
    try:
        return str((relay_group.door_json("GET", "/v1/engine", None, os.environ.get("AGENT_TOKEN_FILE", ""),
                                          timeout=15, door=DOOR) or {}).get("engine") or "")
    except Exception as e:  # noqa: BLE001 — the file's id alone then says its door
        log("the door's default engine was not read (%s)" % str(e)[:120])
        return ""


def keyed_session(data: str = "", chosen: str = "", engine_of=None) -> str:
    """The old `relay/session` — the CHOSEN door's, whichever door that was — becomes the file of the door that opened
    it, once (DGO-3159, issue a3cc15d8c). On 2026-12-10 at 01:17Z the office's choice turned from DeepSeek to Claude:
    the relay read `session` — still DeepSeek's session-9d451b3a… — and sent it on the Claude engine, every message was
    refused «no-session», and the Claude conversation the fallback had open (session.claude) was dropped. Its id says
    its door: one the Claude app gave is «claude»'s, any other the app's own engine's («ds») — but «ds» runs on the
    app's DEFAULT engine, and when that is the Claude app (`engine_of`, door_engine) a Claude id kept while «ds» is the
    choice is «ds»'s (the second reader). When that door's file is newer, it is the one in use and the old one is kept
    aside; otherwise the old one takes its place and the older file is kept aside — never deleted. → what was done, ""
    when there was nothing to do."""
    folder = os.path.join(data or DATA, "relay")
    old = os.path.join(folder, "session")
    if not os.path.isfile(old):
        return ""
    sid = ((relay_group.read_state(old) or "").splitlines() or [""])[0].strip()
    door = "claude" if relay_group.CLAUDE_ID.match(sid) else "ds"
    if door == "claude" and chosen == "ds" and engine_of is not None and engine_of() == "claude":
        door = "ds"
    new, stamp = os.path.join(folder, "session." + door), "bak-%d-dgo3159" % int(time.time())
    if os.path.isfile(new) and os.path.getmtime(new) >= os.path.getmtime(old):
        os.replace(old, "%s.%s" % (old, stamp))
        return "the old session file (%s) is kept aside: session.%s is newer" % (sid or "empty", door)
    if os.path.isfile(new):
        os.replace(new, "%s.%s" % (new, stamp))
    os.replace(old, new)
    return "the old session file (%s) is now session.%s" % (sid or "empty", door)


#: A CHOICE WHOSE DOOR CANNOT OPEN IS NOT KEPT (DGO-3822). On Examplen's office, 2026-12-19 at 23:32:52Z, `azaria.model` moved
#: to Opus, whose door is the Claude app. Follow had held that app two weeks old there, and for 22 minutes every pass's
#: first session was refused «HTTP 502 … the app's tree is not here». The group had no session, and every plain message,
#: routed by the same model to the same door, broke too. So the model and door the group's session last OPENED on are
#: kept (relay/worked.json). A NEW choice whose door has refused for CHOICE_TRY_S goes back to that model, and the group
#: is told. A door that once opened the group's session and refuses now is an outage, never a choice: the group stays on
#: it (msg 4613: nothing moves when a provider falls). The bound outlasts a first start: a refusal that may still have
#: opened one (a timeout) is followed by passes that only wait for it, and a door may take 240 s to start the group's
#: session (main's beat, below) — a choice is never put back while its session may still appear.
CHOICE_TRY_S = 300
WORKED = "worked.json"
_REFUSED = {}            # this process: {"model": the choice, "since": its door's first refusal, "why": its words}
_FIRST_REFUSED = [""]    # the last first_session's refusal, "" when it opened one or only waited for an earlier start
CHOICE_BACK = {"he": "«%s» לא הוגדר: %s לא פתח לקבוצה שיחה במשך %d דקות. עזריה ממשיכה לענות מ«%s», כמו לפני הבחירה; "
                     "כשהוא יעלה אפשר להגדיר אותו שוב.",
               "en": "«%s» was not set: %s did not open the group's session for %d minutes. Azaria keeps answering from "
                     "«%s», as before the choice; once it is up it can be set again."}
AZARIA_SAID = {"he": "עזריה עצמה", "en": "Azaria herself"}


def worked(c, door: str, data: str = "") -> None:
    """The group's session is open on `door` for `c`'s model: the last that worked (relay/worked.json)."""
    _REFUSED.clear()
    relay_group.write_state(os.path.join(data or DATA, "relay", WORKED),
                            json.dumps({"model": str(c["azaria"].get("model") or ""), "door": door,
                                        "at": int(time.time())}))


def keep_last_worked(c, door: str, why: str, data: str = "", now: float = None) -> str:
    """The chosen `door` did not open the group's session (`why`: its refusal; "" for a pass that only waited for an
    earlier start). A choice its door has refused for CHOICE_TRY_S, and that never opened one there, goes back to the
    model of the last door that did. That is said in the group in the DGO's language, with no provider's words in it
    (msg 4714). → the log's line for what was done, "" for nothing."""
    now = time.time() if now is None else now
    model = str(c["azaria"].get("model") or "")
    if _REFUSED.get("model") != model:
        _REFUSED.clear()
    if why and not _REFUSED:
        _REFUSED.update(model=model, since=now, why=" ".join(str(why).split())[:200])
    if not _REFUSED or now - _REFUSED["since"] < CHOICE_TRY_S:
        return ""
    try:
        with open(os.path.join(data or DATA, "relay", WORKED), encoding="utf-8") as f:
            last = json.load(f)
        back, was = str(last.get("model") or ""), str(last.get("door") or "")
    except (OSError, ValueError, AttributeError):
        return ""                            # no session ever opened here: there is nothing to go back to
    if was == door or back == model or route.door_of(back) != was:
        return ""                            # this door opened it before (an outage: msg 4613), or the model moved since
    try:
        route.set_group_model(back)
    except (ValueError, OSError) as e:
        log("the group's model was not put back to «%s» (%s) — %s still refuses its session"
            % (back, str(e)[:120], APPS[door]))
        return ""
    since, first_why = _REFUSED["since"], _REFUSED["why"]
    _REFUSED.clear()
    shown = (language.words(AZARIA_SAID) if language is not None else AZARIA_SAID["he"]) if back in route.OFF else (
        back or route.DEFAULT_MODEL)
    said = (language.words(CHOICE_BACK) if language is not None else CHOICE_BACK["he"]) % (
        model or route.DEFAULT_MODEL, APPS[door], max(1, int(CHOICE_TRY_S // 60)), shown)
    try:
        told = say_group(said)
    except Exception as e:  # noqa: BLE001 — the move stands; the log says the group was not told
        log("the group was not told its model went back (%s)" % str(e)[:120])
        told = False
    return "the group's model went back to «%s» (%s): «%s»'s door, %s, refused its session for %d s (%s)%s" % (
        back, was, model or route.DEFAULT_MODEL, APPS[door], int(now - since), first_why,
        "" if told else " — the group was not told")


def first_session(c):
    """A new office has no session yet: open one with the brief, keep it, and only then run. "" when the door did not
    start one (the run waits a minute and asks again — never a restart loop)."""
    _FIRST_REFUSED[0] = ""
    path = os.environ["SESSION_FILE"]
    kept = relay_group.read_state(path)
    sid = (kept.splitlines() or [""])[0].strip() if kept else ""
    fell = kept.splitlines()[4].strip() if kept and len(kept.splitlines()) > 4 else ""
    if sid and fell:
        # on another door since a provider's limit (DGO-3217, Answerer.door): neither this run's engine nor its default
        # app holds it, and the chosen door may still refuse — kept; the relay asks the chosen door back by itself
        log("the kept session %s is on %s since a provider's limit — kept" % (sid, fell))
        return "ok"
    gone = "" if not kept or not relay_group.engine_holds(sid) else session_gone(sid)
    if kept and relay_group.engine_holds(sid) and not gone:
        return "ok"
    if kept:
        # another engine's session (DGO-3159), or one its door no longer has (DGO-3338): every message would go to a
        # session that is not there — it is kept aside, never deleted, and the group's session is opened anew here
        aside = "%s.bak-%d-dgo3159" % (path, int(time.time()))
        os.replace(path, aside)
        log("the kept session %s is %s — set aside (%s); the group's session is opened anew"
            % (sid, gone or "not the %s engine's own" % (relay_group.engine() or "door's"), os.path.basename(aside)))
    import uuid
    # «<marker> <when>» of a start that may have opened one — the door's own: «session.ds» keeps «first-start.ds», and
    # «session.claude» has «first-start.claude», so a start on one never holds the other (DGO-3119, DGO-3159)
    base = os.path.basename(path)
    tried = os.path.join(os.path.dirname(path), "first-start" + (base[len("session"):] if base.startswith("session.")
                                                                 else ""))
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
    brief = relay_group.brief_text(os.path.join(HERE, "BRIEF.{lang}.md"), "none (the group's first session)",
                                   "azaria-group starts the group's Azaria in this office (%s)" % marker, title)
    t0 = time.time()
    try:
        sid = relay_group.start_session(brief, "", group=True)   # the group's own session: ahead of the workers
    except Exception as e:  # noqa: BLE001 — said, and asked again in a minute
        if not any(u in str(e) for u in relay_group.Answerer.UNSENT):
            relay_group.write_state(tried, "%s %d" % (marker, t0))   # it may have opened one: looked for next time
        log("the group's first session was not opened: %s" % str(e)[:200])
        _FIRST_REFUSED[0] = str(e) or type(e).__name__
        return ""
    # a promise (a door at its cap) keeps its brief's marker: a start of it the door cannot confirm is found by it
    relay_group.write_state(path, "%s\n\n0%s" % (sid, "\n" + marker if sid.startswith("pending-") else ""))
    log("the group's first session is %s (kept)" % sid)
    return "ok"


def session_gone(sid: str) -> str:
    """Why the kept session is not there any more — its door answers 404 for it — or "" (there, a promise not started
    yet, or a door that did not answer: no verdict, kept as before). A change of door wakes the session that door held
    LAST time (DGO-3338, 12-13 21:20Z): `session.claude`, from the day before, was sent every message and refused
    «no-session» for ten minutes, until the relay's own renewal (Answerer.rotate_after) opened a new one."""
    if not sid or sid.startswith("pending-") or relay_group.engine() != "claude":
        # the Claude app's sessions only — the case that broke. The harness answers a session's row from its live
        # list, partial for minutes after azaria starts: a 404 there would set a live session aside (the reader)
        return ""
    try:
        relay_group.door_json("GET", "/v1/sessions/%s%s" % (urllib.parse.quote(sid), relay_group.engine_query()), None,
                              os.environ.get("AGENT_TOKEN_FILE", ""), timeout=20)
    except ConnectionError as e:
        if "HTTP 404" in str(e):
            return "gone from its door (HTTP 404)"
    except Exception:  # noqa: BLE001 — a door away: no verdict
        pass
    return ""


def group_settings() -> dict:
    """The group's own session's model (relay_group.GROUP_SETTINGS): `azaria.model` on this run's engine
    (route.session_pick) — {} for «off» (Azaria's own default) or a model the door's catalog lacks, said."""
    name, pick, why = relay_group.group_pick(os.environ.get("AGENT_TOKEN_FILE", ""))
    if why.startswith("not checked"):
        # the door's list did not come (a Claude app slower than its 5 s): no session on another model meanwhile —
        # the start raises, and the run asks again in a minute (first_session), the renewal at its next time
        raise ConnectionError("the group's model «%s» is %s — its session is not opened on another" % (name, why))
    if why:
        log("the group's session opens on the door's default: «%s» is %s" % (name, why))
    return pick


def redis():
    r = relay_group.Redis(os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379")),
                          os.environ.get("REDIS_PASSWORD", ""), timeout=30)
    r.connect()
    return r


def take_kept(c, redis_fn=None) -> str:
    """THE REDIS KEY MOVES INTO THE ONE SETTING, ONCE (DGO-3338, §4.4: «read once into azaria.model, then deleted»). Until
    now «/model <name>» kept his choice in redis (route.LEGACY_KEY, a year), beside `azaria.door` — and a change of the
    door erased it (msg 4718: his «opus» was gone at 21:18:41Z on 12-13). The group's own chat's value becomes
    `azaria.model` unless the settings FILE already holds a choice written there (newer than any key: only the setting
    is written now) — the file as written, never load_settings' reading of an old `door=ds` as «off» (the second
    reader: that read the old choice as made, and deleted his «opus»). «off» kept on the Claude door was the answerer
    on Claude Desktop: it moves as «opus», his provider kept (msg 4613: no switch), said. Every such key is then
    deleted — another chat's too, a group this relay no longer serves, said with its value. A group chosen by title
    alone has no id to tell its key by: its one key is its own; with more than one, nothing is moved or deleted.
    Every failure raises, and the key stays for the next start: never a choice lost to a redis that did not answer, and
    never «nothing chosen» read from a read that failed. → what was done, "" when nothing."""
    chat = str(c["group"].get("chat_id") or "")
    raw = server._json(server._read(server.SETTINGS), {})
    old = raw.get("azaria") if isinstance(raw, dict) and isinstance(raw.get("azaria"), dict) else {}
    written = str(old.get("model") or "").strip()
    r = (redis_fn or redis)()
    try:
        keys, cursor = set(), "0"
        while True:                                  # SCAN, never KEYS: the office's redis is shared and large
            cursor, found = r.cmd("SCAN", cursor, "MATCH", route.LEGACY_KEY % "*", "COUNT", "1000")
            keys.update(k.decode() if isinstance(k, bytes) else str(k) for k in found or [])
            cursor = cursor.decode() if isinstance(cursor, bytes) else str(cursor)
            if cursor == "0":
                break
        if not chat and len(keys) > 1:
            return "the group's model is left in redis: the group has no chat id here to tell which of %d keys is its " \
                   "own (%s) — nothing moved, nothing deleted" % (len(keys), ", ".join(sorted(keys)))
        said = []
        for key in sorted(keys):
            got = r.cmd("GET", key)
            name = (got.decode() if isinstance(got, bytes) else str(got or "")).strip()
            if (key == route.LEGACY_KEY % chat or not chat) and name:
                if written:
                    said.append("«%s» (%s) left: azaria.model already holds «%s»" % (name, key, written))
                else:
                    moved = name
                    if route.word(name) in route.OFF and old.get("door") == "claude":
                        moved = route.DEFAULT_MODEL
                    route.set_group_model(moved)
                    said.append("«%s» (%s) is now azaria.model%s" % (name, key, "" if moved == name else (
                        " as «%s»: the answerer ran on Claude Desktop, and stays on it" % moved)))
            else:
                said.append("«%s» (%s) dropped: not this group's chat" % (name, key))
            r.cmd("DEL", key)
        return ("the group's model moved out of redis (DGO-3338): " + "; ".join(said) + " — the key is deleted") \
            if said else ""
    finally:
        if hasattr(r, "close"):
            r.close()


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
    offers = [f for f in (start_voice(label), start_route_ack(label)) if f]

    def heard(msg):
        for offer in offers:                         # each only queues: the poll never waits on what it hands on
            offer(msg)

    def tapped(body):                                # on a thread of its own: the route it starts runs for minutes
        go = relay_group.TAP_NOW
        if go:
            threading.Thread(target=go, args=(body,), daemon=True, name="model-tap").start()
    src = botsource.BotSource(c["group"].get("chat_id"), c["group"].get("title"),
                              lambda: relay_group.bot_token(label), redis, offset, on_moved=moved, since=since,
                              on_message=heard if offers else None, on_tap=tapped)
    t =threading.Thread(target=src.run, args=(relay_group.STOP,), daemon=True, name="bot")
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


def start_route_ack(label: str):
    """A «@<model> …» in the group is answered in its thread the moment the bot hears it (route.Acker, DGO-2758: the
    owner, msg 2651, «אות ראשונה בתוך פחות מ 1s») — on its own thread, never behind the relay's loop, which may be
    holding a hand-over for minutes. `offer` for the bot's reader; None without the route's files."""
    commands = relay_group.commands
    route = getattr(commands, "route", None) if commands is not None else None
    if route is None or not hasattr(route, "Acker"):
        return None
    token_path = os.environ.get("AGENT_TOKEN_FILE", "/run/agent-token")

    def may(data):                                   # «only approved» (azg-401), as the relay's commands ask it
        ids, only = commands.access()
        return not only or commands.may_command(data, ids)
    def start(ev):                                  # the route itself, ahead of the loop, once the loop's context exists
        go = relay_group.ROUTE_NOW
        return bool(go and go(ev))
    acker = route.Acker(commands.Bot(lambda: relay_group.bot_token(label)),
                        lambda method, path, body=None: relay_group.door_json(method, path, body, token_path, timeout=30,
                                                                              door=relay_group.route_door()),
                        redis, may, botsource.event_of, start=start)
    t = threading.Thread(target=acker.run, args=(relay_group.STOP,), daemon=True, name="route-ack")
    t.start()
    relay_group.ALIVE.append(t.is_alive)            # a dead acker is an unhealthy service
    return acker.offer


REPORTS_BUSY = threading.Event()
UPDATES_BUSY = threading.Event()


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


def group_echo(message) -> str:
    """A message the bot itself posted (the reports, the item updates), put on the group's stream where the group is
    heard through the bot (the say hook's --announce): a bot never hears itself, so without it the group's own record —
    the feed, `telegram history`, the desk — misses it. Heard through the owner's account, the account hears it itself."""
    if (server.load_settings().get("group") or {}).get("source") != "bot":
        return ""
    return botsource.echo(message, chat(), redis_fn=redis)


def set_commands(tok: str, chat_id, cmds: list) -> None:
    """The bot's command list for ONE chat (Bot API setMyCommands, scope «chat»): Telegram shows «/» with autocompletion
    there. Nothing is posted — the menu changes silently, so it may be set in Shabbat too."""
    import urllib.error
    import urllib.request
    body = json.dumps({"commands": cmds, "scope": {"type": "chat", "chat_id": int(chat_id)}}).encode("utf-8")
    req = urllib.request.Request("https://api.telegram.org/bot%s/setMyCommands" % tok, data=body, method="POST",
                                 headers={"content-type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            ok = json.loads(r.read() or b"{}").get("ok")
    except urllib.error.HTTPError as e:
        raise ConnectionError("setMyCommands: HTTP %s %s" % (e.code, e.read()[:200].decode("utf-8", "replace")))
    except OSError as e:
        raise ConnectionError("setMyCommands: %s" % str(e).replace(tok, "***")[:160])
    if not ok:
        raise ConnectionError("setMyCommands: Telegram said no")


MODELS_TTL_S = 86400


def publish_choices(cmds) -> None:
    """The screen's «מי עונה בקבוצה» list (msg 5050, 2026-12-15: «בחירה מתוך רשימה ולהופיע מה שמוגדר עכשיו»): the
    relay's own «/» menu rows (route.menu — the names that route now, with what they run on), less its own words
    (/dgo, /model), in redis for server.models_state. Best effort: a list not written leaves the screen's current
    value alone, and the next pass tries again.

    The list is a projection the relay rewrites every pass (start_menu, 600 s), not the office's state: it carries a
    TTL (MODELS_TTL_S, 144 passes), so a door down for hours never empties the screen, a relay gone for a day takes its
    list with it, and the redis backup hook's «no durable state in redis» check does not meet it (DGO-1512: measured on
    the HP 2026-12-19, the one key of db0 without a TTL that no declaration names)."""
    rows = [{"v": c["command"], "d": c["description"]} for c in cmds if c["command"] not in dict(route.OWN_MENU)]
    try:
        redis().cmd("SET", server.MODELS_KEY, json.dumps(rows, ensure_ascii=False), "EX", str(MODELS_TTL_S))
    except Exception as e:  # noqa: BLE001 — redis not answering: the next pass writes it
        log("the model choices were not published (%s)" % str(e)[:160])


def start_menu():
    """The group's «/» menu (DGO-2861, msg 3158: «שהבוט בקבוצה יתן תפריט והשלמה»): the bot's commands for THIS chat, from
    the names that route now (route.menu — /ds, /dsp, each connected provider, /dgo, /model), set from the service's start and
    again whenever the catalog changes (read every 10 minutes). Best effort: a menu not set leaves «/ds …» working as
    typed."""
    label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"
    tp = os.environ.get("AGENT_TOKEN_FILE", "/run/agent-token")

    def door(method, path, body=None):
        return relay_group.door_json(method, path, body, tp, timeout=60, door=relay_group.route_door())

    def loop():
        last = None
        while True:
            try:
                cid = chat()
                cmds = route.menu(route.catalog(door, fresh=True)) if cid else []
                if cmds:
                    publish_choices(cmds)                     # the screen's list, even when the bot's menu is unchanged
                if cmds and (cid, cmds) != last:
                    set_commands(relay_group.bot_token(label), cid, cmds)
                    last = (cid, cmds)
                    log("menu: «/» in the group — %s" % " ".join("/" + c["command"] for c in cmds))
            except Exception as e:  # noqa: BLE001 — the door, the vault or Telegram not answering: the next look tries
                log("menu: not set (%s)" % str(e)[:200])
            time.sleep(600)
    t = threading.Thread(target=loop, daemon=True, name="menu")
    t.start()
    return t


APPLIED_TTL_S = 86400


def apply_once(r, door, bot=None, clock=time.time) -> bool:
    """The first ask in line (efforts.APPLY_KEY, DGO-3976) — the group's «… לכל השיחות», the screen's «החל על כולן», `dgo
    azaria-group apply`: every running session of the Claude app takes what it names, else the effort set here and the
    model when it is that app's (route.apply_running). What became of it is written for the screen, and said below his
    message when it came from the group. The ask is taken away only after it was done, so one a restart cut is done
    again: it changes nothing twice. → was there one."""
    key, applied = route.efforts.APPLY_KEY, route.efforts.APPLIED_KEY
    raw = r.cmd("LINDEX", key, "0")
    if not raw:
        return False
    r.cmd("EXPIRE", key, str(route.efforts.APPLY_TTL_S))      # the ones behind it outlive minutes of work on this one
    try:
        ask = json.loads(raw)
    except ValueError:
        ask = {}
    out = {}
    try:
        want = ask.get("want")
        if not want:
            az = server.load_settings()["azaria"]
            want = {"effort": az.get("effort") or route.efforts.DEFAULT}
            pick = route.resolve(route.word(az.get("model") or route.DEFAULT_MODEL), route.catalog(door)) or {}
            if pick.get("provider") == route.CLAUDE:
                want["model"] = pick["model"]
        out = dict(route.apply_running(door, want), want=want)
        log("apply: %s — %d changed, %d were on it, %d not changed" % (want, len(out["changed"]), out["same"], len(out["failed"])))
    except Exception as e:  # noqa: BLE001 — said on the screen; the ask is not kept for a door that is down
        out = {"error": " ".join(str(e).split())[:200]}
        log("apply: not done (%s)" % out["error"])
    out["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(clock()))
    r.cmd("SET", applied, json.dumps(out, ensure_ascii=False), "EX", str(APPLIED_TTL_S))
    r.cmd("LREM", key, "1", raw)
    if bot is not None and ask.get("chat") and ask.get("msg"):
        relay_group.commands.tell_running(bot, ask["chat"], ask["msg"], out)
    return True


def start_apply():
    """apply_once every few seconds, on a thread and a connection of its own."""
    tp = os.environ.get("AGENT_TOKEN_FILE", "/run/agent-token")
    label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"  # @i18n-ok: the vault row's name, looked up, never said
    bot = relay_group.commands.Bot(lambda: relay_group.bot_token(label))

    def door(method, path, body=None):
        return relay_group.door_json(method, path, body, tp, timeout=240, door=relay_group.route_door())

    def loop():
        r = None
        while True:
            try:
                r = r or redis()
                apply_once(r, door, bot)
            except Exception as e:  # noqa: BLE001 — redis went: a new connection at the next look
                r = None
                log("apply: the ask was not read (%s)" % str(e)[:160])
                time.sleep(55)
            time.sleep(5)
    t = threading.Thread(target=loop, daemon=True, name="apply")
    t.start()
    return t


def start_reports():
    """The office's scheduled reports (reports.py), on their own thread from the service's start: they need the group
    and the bot, never Azaria's answering — an office with Azaria off still gets the reports it switched on. Each tick
    reads the settings again, so a report switched on the screen counts at once."""
    label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"

    def loop():
        def shabbat():
            """The end-of-Shabbat report (reports.shabbat_report, DGO-2960): the Shabbat that just ended, its group,
            its desk and the relay's own status. It waits for Shabbat's end by itself — `Reports.tick` posts nothing
            inside it — so the group reads it at havdalah and never before, and a Saturday nobody was awake for is
            still answered on Sunday."""
            w = reports.week_end(time.time(), rep.window)
            if not w:
                raise reports.Waits("אין שעון שבת בלשכה הזו (scripts/shabbat.py)")
            return reports.shabbat_report(w, rep.zone, relay_group.desk.all_records(redis()), r=redis(),
                                          now=time.time())

        # built HERE, not on the service's thread: its first look at redis may wait, the service's start must not
        rep = reports.Reports(
            server.load_settings,
            {"desk": lambda: reports.desk_report(relay_group.desk.all_records(redis()), time.time(), chat_id=chat()),
             "door-daily": lambda: reports.door_report(group_title=group().get("title") or ""),
             "herd": reports.herd_report,
             "work": lambda: reports.work_report(os.path.join(DATA, "relay", "work.json"), sessions=lambda: relay_group.agent_sessions(
                 os.environ.get("AGENT_TOKEN_FILE", "/run/agent-token"))),
             "shabbat": shabbat,
             "search": lambda: reports.search_report(server.load_settings().get("search") or {},
                                                     os.path.join(DATA, "relay", "search.json"), log=log)},
            reports.telegram_post(lambda: relay_group.bot_token(label), chat, echo=group_echo, log=log),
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


def start_updates():
    """The items' events told in the group (updates.py, DGO-3317), on their own thread from the service's start, as the
    reports: they need the group, the bot and Plane, never a model — so they go on while the door is down. Each tick
    reads the settings again: a switch on the screen counts at once. A new public release is told by the same thread
    and poster (release_teller)."""
    label = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"

    def loop():
        send = updates.telegram_send(lambda: relay_group.bot_token(label), chat)
        up = updates.Updates(server.load_settings, redis, relay_group.commands.Plane, send,
                             os.path.join(DATA, "relay", "updates.json"),
                             link_base=relay_group.commands.CONSOLE + "/go/", log=log, echo=group_echo)
        try:
            news = release_teller(send)
        except Exception as e:  # noqa: BLE001 — the updates go on without it, and the log says why
            news = None
            log("release news: not started (%s)" % str(e)[:200])
        while True:
            UPDATES_BUSY.set()              # the service's end waits for a message being sent (never cut in the middle)
            try:
                try:
                    up.tick()
                except Exception as e:  # noqa: BLE001 — a tick that broke (redis, the disk): the next one tries
                    log("updates: the tick broke (%s)" % str(e)[:200])
                try:
                    if news is not None:
                        news.tick()         # a look every minute inside (release_news.EVERY_S)
                except Exception as e:  # noqa: BLE001 — a look that broke (the disk): the next one tries
                    log("release news: the look broke (%s)" % str(e)[:200])
            finally:
                UPDATES_BUSY.clear()
            time.sleep(15)
    t = threading.Thread(target=loop, daemon=True, name="updates")
    t.start()
    relay_group.ALIVE.append(t.is_alive)            # a dead poster is an unhealthy service
    return t


def release_teller(send):
    """A new version told in the group and followed there (release_news.py, DGO-3510), by the updates' thread and poster:
    it needs the group and the bot, never a model. What it tells is the Updates app's own offer (server/release.py,
    DGO-4559), and its button opens that app — this office's own tile, `updates.<office>`, on this office's own console
    (commands.own_console), which the hub's console and the office's own open alike (console/links.py, find_all)."""
    import release                     # server/release.py: on the path since `import server` above
    office = (os.environ.get("DGO_OFFICE_ID") or "").strip().lower()
    card = "%s/go/updates%s" % (relay_group.commands.CONSOLE, "." + office if office else "")
    return release_news.ReleaseNews(release.state, send, os.path.join(DATA, "relay", "release-news.json"), card=card,
                                    log=log, echo=group_echo)


def say_group(text: str) -> bool:
    """One line of the office's own in the owner's group (balance.py's warning): the bot's line, never a reply."""
    cid = chat()
    if not cid:
        return False
    return relay_group.tell_group(relay_group.bot_token(os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"),
                                  cid, text)


def note_item(ref: str, text: str) -> bool:
    """One comment on a Plane item with the office's own key (commands.Plane): its id and project read first."""
    plane = relay_group.commands.Plane()
    it = plane.call("/work-items/%s/" % ref, timeout=10)
    proj = it.get("project") if isinstance(it.get("project"), str) else (it.get("project") or {}).get("id")
    if not it.get("id") or not proj:
        return False
    got = plane.call("/projects/%s/issues/%s/comments/" % (proj, it["id"]),
                     {"comment_html": "".join("<p>%s</p>" % html.escape(ln) for ln in text.split("\n"))}, timeout=10)
    return isinstance(got, dict) and bool(got.get("id"))     # the comment Plane made, not only a call that returned


_BALANCE = [None]


def line():
    """The relay's one line to the door's opening (quick.shared), its list of what the door opens and reads the balance
    of kept warm: the probe (dropped.tick) and the balance ask by that list, and while the relay idles no reader warms
    it (DGO-3143: the list is the door's, not a table here). None without quick."""
    q = quick.shared() if quick is not None else None
    if q is not None and getattr(q, "opens", ()) is None:
        try:                     # never read: read now, so this very tick asks by it (its own thread may wait)
            q.opened()
        except Exception as e:  # noqa: BLE001 — warm() below says an unreached door, once an outage
            log("the door's openings were not read (%s)" % str(e)[:120])
    if q is not None:
        q.warm_soon()
    return q


def check_balance() -> None:
    """balance.tick (DGO-3139) on a thread of its own, one at a time (the second reader): the vault, Telegram and Plane
    may each take tens of seconds, and the watch's own duties — a choice that changed, the door's switch, dropped.tick
    — never wait for a warning. Called from the watch every 30 s and from the idle loop every minute: the balance that
    runs out is said on DGO-2750 only, never in the group (the owner, msg 4714, 2026-12-14: «תפסיק לציין שהייתרה
    בדיפסיק נגמרה או בכל ספק אחר … ולא צריך לציין את זה שוב ושוב»)."""
    if balance is None or (_BALANCE[0] is not None and _BALANCE[0].is_alive()):
        return

    def run_once():
        try:
            balance.tick(line(), say=None, note=note_item, log=log,
                         is_down=dropped.is_down if dropped is not None else None)
        except Exception as e:  # noqa: BLE001 — a check that broke: the next pass asks again
            log("the balance was not read (%s)" % str(e)[:160])

    _BALANCE[0] = threading.Thread(target=run_once, daemon=True, name="balance")
    _BALANCE[0].start()


#: the line DGO-2750 keeps for a provider that refuses the office — in the DGO's language, as all it keeps (DGO-3486,
#: msg 4834); its reason is dropped's, which names no balance in either language (msg 4714)
REFUSED_LINE = {"he": "%s מסרב ללשכה: HTTP %s (%s). לא נאמר בקבוצה (הודעה 4714).",
                "en": "%s refuses the DGO: HTTP %s (%s). Not said in the group (msg 4714)."}


def refused_line(pid: str, status) -> str:
    said = language.words(REFUSED_LINE) if language is not None else REFUSED_LINE["he"]
    return said % (pid, status or "?", dropped.why_said(status))


def tell_refused(pid: str) -> bool:
    """The provider the group's OWN session runs on starts refusing (402, 401): recorded for the office only — the log
    and DGO-2750 — and NEVER said in the group. The owner, msg 4714 (2026-12-14): «תפסיק לציין שהייתרה בדיפסיק נגמרה
    או בכל ספק אחר … ולא צריך לציין את זה שוב ושוב» — he works with Azaria; the provider's balance is not his notice
    and must not hang anything on him. The relay keeps his model's choice (DGO-3158); a provider back is dropped.back's
    own job."""
    d = dropped.down().get(pid) or {}
    log("%s refuses the office (%s) — recorded, not said in the group (msg 4714)" % (pid, d.get("status") or "?"))
    try:
        noted = note_item("DGO-2750", refused_line(pid, d.get("status")))
    except Exception as e:  # noqa: BLE001 — a note that failed is not the outage
        log("the refusal of %s was not noted on DGO-2750 (%s)" % (pid, str(e)[:160]))
        noted = False
    return bool(noted)


def watch(first, door: str = ""):
    """Ask the relay to stop when a choice it was started with changes: it stops BETWEEN messages, never mid-step; the
    restart starts it with the new choice. And the providers (dropped.py, DGO-3119): the group's session's last turn is
    read from the door's log every pass (a refusal there is recorded), and each refusing provider is asked again
    (dropped.tick) — recorded, never a move of the group to another engine (DGO-3158, msg 3979). And the Claude app
    the group's sessions open in is heard every pass (hear_app, DGO-4759)."""
    door, unread = door or door_for(first), False
    while not relay_group.STOP.wait(30):
        now = choices()
        if run_view(now) != run_view(first):
            log("the group's choices changed (its door is %s now) — the relay stops between messages, and starts again "
                "with them" % door_for(now))
            relay_group.STOP.set()
            continue
        if dropped is None:
            continue
        pid, model = door_provider(door_for(now), route.group_model())
        try:
            if pid and door == door_for(now):
                was_down = dropped.is_down(pid)
                if answerer_refused(pid, model) and not was_down:
                    tell_refused(pid)
            unread = False
        except Exception as e:  # noqa: BLE001 — a door that did not answer: the next pass reads again (said once)
            if not unread:
                log("the group's session was not read (%s)" % str(e)[:160])
            unread = True
        try:
            dropped.tick(line(), log=log)
        except Exception as e:  # noqa: BLE001 — a check that broke: the next pass asks again
            log("the providers were not checked (%s)" % str(e)[:160])
        hear_app()
        check_balance()      # asked once an hour inside; said in the group and on its item under 3 days (DGO-3139)


def hear_app() -> None:
    """What the Claude app the group's sessions open in says of itself while it is not ok, kept for the status
    (dropped.say_app, DGO-4759): by the watch every pass, and by the idle loop after a first session that did not open,
    where the app's own word is the reason. Not heard this time: what was kept stays, and ages by itself. Never fatal."""
    if dropped is None:
        return
    try:
        said = relay_group.door_app()
        if said is not None:
            dropped.say_app(said)
    except Exception as e:  # noqa: BLE001 — a door that broke off mid-answer: the next pass asks again
        log("the answering app's word was not read (%s)" % str(e)[:160])


def main():
    # the service's heartbeat is ON here only: a by-hand run in the same container never beats for it (the reader)
    os.environ["RELAY_HEARTBEAT"] = os.environ.get("AZG_RELAY_HEARTBEAT") or ""
    if dropped is not None:      # the providers' record is kept by the relay itself, never by a test (dropped.path)
        os.environ.setdefault("DROPPED_FILE", dropped.where(DATA))
    if balance is not None:      # … and so are the balance's samples (balance.path)
        os.environ.setdefault("BALANCE_FILE", balance.where(DATA))
    # the one door from the start: the providers' probe and balance are asked through it (quick.shared) while the relay
    # idles too, before any run's settings name it (DGO-3143)
    os.environ.setdefault("AGENT_URL", DOOR[0])
    start_reports()
    start_updates()
    start_menu()
    start_apply()
    said, looker = "", None
    while True:
        # idle with its reason is healthy: the service does what the office chose (off, no group yet)
        relay_group.beat(time.time() + relay_group.BEAT_S)
        c = choices()
        why = why_idle(c) or another_relay()
        if not why:
            os.makedirs(os.path.join(DATA, "relay"), exist_ok=True)
            try:
                took = take_kept(c)
                if took:
                    log(took)
                    c = choices()                     # the model it took may run through another door
            except Exception as e:  # noqa: BLE001 — redis away, or a name the settings refuse: the key stays
                log("the group's model was not moved out of redis (%s) — the key stays; asked again at the next start"
                    % str(e)[:160])
            door, fell = door_for(c), ""               # derived from his model, always (DGO-3338, DGO-3158)
            moved = keyed_session(chosen=door, engine_of=door_engine)
            if moved:
                log(moved + " (DGO-3159: a session file is the door's, not the chosen door's)")
            if dropped is not None:
                dropped.say_door(door, door)              # no door in force other than the choice: none to say
            env = env_for(c, door)
            os.environ.update(env)
            relay_group.GROUP_SETTINGS = group_settings   # the group's session on his model, at start and renewal
            relay_group.beat(time.time() + 300 + relay_group.BEAT_S)   # a first session's start may take the door 240 s
            tell_idle(STARTING, 300 + IDLE_TTL_S)
            if first_session(c):
                worked(c, door)
                break
            back = keep_last_worked(c, door, _FIRST_REFUSED[0])
            if back:
                log(back)
                continue                          # the model that worked is the choice again: opened on its door now
            why = "no session for the group yet (above)"
            hear_app()                            # …and the status says why, when it is the Claude app's own word
        if why != said:
            log("not running: " + why)
            said = why
        if dropped is not None:      # not running: no door answers for the group, the status says none (DGO-3119)
            dropped.say_door("", "")
            try:                     # …and a dropped provider is still asked again: the Claude door may be the one that
                # cannot open a session, and only the provider's return then lets the group be answered (the reader)
                dropped.tick(line(), log=log)
            except Exception as e:  # noqa: BLE001 — a check that broke: the next minute asks again
                log("the providers were not checked (%s)" % str(e)[:160])
        check_balance()              # …and the balance, off or on (DGO-3139)
        say_idle(why)
        looker = look_at_bot(c, why, looker)
        time.sleep(PEEK_S if why == NO_GROUP else 60)
    forget_idle()
    relay_group.beat(time.time() + relay_group.BEAT_S)
    env = {}
    bot_identity(env)
    os.environ.update(env)
    # the group as the office chose it — never another office's name as a default (`--chat ""` with only an id)
    argv = ["relay_group.py", "--chat", c["group"].get("title") or ""]
    if c["group"].get("chat_id"):
        argv += ["--chat-id", str(c["group"]["chat_id"])]
    log("running for «%s» (%s) through %s%s, answering %s, heard through %s"
        % (c["group"].get("title") or "?", c["group"].get("chat_id") or "?", os.environ["RELAY_AGENT_SERVICE"] + (
               " → " + APPS[door] if ENGINES[door] else ""),
           " — not %s, the model's own: %s; until it answers 200" % (APPS[door_for(c)], fell)
           if fell else "", "every message" if os.environ["RELAY_MODE"] == "all" else "only when addressed",
           "the office's bot" if c["group"].get("source") == "bot" else "the account"))
    threading.Thread(target=watch, args=(c, door), daemon=True, name="watch").start()
    try:
        start_bot(c)
    except Exception as e:  # noqa: BLE001 — redis away at the start: the run ends and the restart asks again
        log("the bot's reader did not start (%s)" % str(e)[:200])
        return 3
    rc = relay_group.main(argv)
    deadline = time.time() + 60                 # a command's thread finishing its reply (the second reader)
    while time.time() < deadline and (REPORTS_BUSY.is_set() or UPDATES_BUSY.is_set() or any(
            t.is_alive() and t is not threading.main_thread()
            and t.name not in ("watch", "bot", "reports", "updates", "route-ack")
            for t in threading.enumerate())):
        time.sleep(1)
    # the run is over: said NOW, newer than its last status, so the grade reads a relay that stopped — never «works» off a
    # status a minute or two old (Examplen's group, 2026-12-19: «✅ works» at 23:34Z, its relay stopped at 23:32:52Z, DGO-3822)
    tell_idle("starting: the relay's run ended (exit %s), and the group's session is opened again as it starts" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
