#!/usr/bin/env python3
#: relay-group — every new message in ONE Telegram group, handed to ONE agent session as a «TG:» line
#:   ./dgo telegram relay-group --chat "<the group's title>" --session <session-id> [--bot-name NAME] [--from ID] [--once]
#
# WHY IT EXISTS (DGO-1339). The group's answerer was a Claude app session that watched the office's event
# stream by itself; when that app signed out (2026-11-04 07:45 UTC) nothing listened any more and the group went
# silent (`apps/project-pln/plans/tg-group.yaml`, tg-g-001). This is the interim listener: the app's own stream
# (`dgo:flow:telegram`, flow.v1 — the events `./dgo telegram flow --json` prints) is read for messages in ONE
# group, and each one is delivered to an agent session that answers there.
#
# WHY IT TALKS TO REDIS ITSELF. `./dgo telegram flow` reads redis by `docker exec` into the redis container,
# because the HOST cannot reach redis's port (platform-base/redis/flow.py). This runs in a container on the
# office's own `traefik-network`, where redis IS reachable — so it speaks RESP directly, with no CLI, no engine
# socket and no privilege: the password arrives in the environment (as it does for every app), the agent's
# action token from a read-only file, and nothing else. The filter is the stream's: type `message.new` in this
# chat, from anyone but the bot — so the bot's own answers cannot make a loop.
#
# WHAT IT DELIVERS. The session gets the message, its number, and what it answers:
#     TG: <sender> <HH:MM> UTC msg <n> <text>
#     ↩ msg <m> (<who>, <HH:MM>): «<the message he replied to>»            when he replied to one
#     [תמונה] <kind> <name> <size> chat_id=… message_id=… (file: ./dgo telegram media …)   when it carried a file
#     desk: ./dgo telegram desk take <n> DGO-… — …                        the record it opened (desk.py)
# The line carries the message, never a decision: the answerer decides. Every delivered line is in the log with
# the event id, the message number and the session, so "did it arrive, and when" is answered from the log.
#
# WHY THE NUMBER AND THE QUOTE (DGO-1352). Until 2026-11-05 the line was `TG: <sender> <HH:MM> UTC <text>`: no
# number, and nothing of the message he was replying to. Read in the thread, that one omission answered him on the
# wrong subject twice in an afternoon — «זה לא עובד לא פותח לי שום דפדפן», a reply to the Google sign-in message,
# was answered about the news app's browser; «הקישור לא עובד», a reply to the Claude sign-in link, was answered
# about the news app's link — and without a number the answerer could neither reply to his message nor mark it,
# so ✍ 👌 🏆 never appeared. Every message of the group (his and the bot's) is now remembered by number in
# redis (desk.py, `dgo:desk:msgs:<chat>`), because the stream keeps ~1000 events and the news channels the
# office also watches push the group's own messages out of it within hours.
#
# WHY IT SWEEPS. An answerer that wakes only on a new message stops when it replies; whatever it promised in the
# reply has nobody to do it (the thread: «שלושת התיקונים שאני עושה» — then nothing, until he wrote again). Every
# `--sweep` seconds (10 minutes) the relay reads the open requests (desk.py) and, when there are any and the session
# is idle, hands it ONE message with them, oldest first. It decides nothing and posts nothing in the group. Ten
# minutes, not thirty: a backlog of 43 open requests took a day just to be picked up at thirty (the owner,
# 2026-11-05: «מה לגבי כל העבודה שביקשתי הכל מושלם ?»); a request someone carries is held out by its promise, so a
# shorter window costs nothing when nothing is waiting.
#
# Environment: REDIS_HOST (redis) REDIS_PORT (6379) REDIS_PASSWORD · AGENT_URL (http://bina-ds:3081)
#              AGENT_TOKEN_FILE (/run/agent-token) or BBOX_AGENT_TOKEN · STATE_FILE (/state/last-id)
#              RELAY_BOT_NAMES (extra sender names to skip, comma separated) · RELAY_RESET (1 = ignore the cursor)
#              TELEGRAM_URL (http://telegram:8984, for a quote older than what redis remembers)
#              DESK_SWEEP_SECONDS (600; 0 = never) · DESK_STALE_SECONDS (1800)
#              SESSION_FILE (/state/session) · RELAY_ROTATE_SECONDS (600) · RELAY_ROTATE_GAP (1800)
#              RELAY_SILENT_SECONDS (3600; 0 = never)
#
# WHY IT RENEWS ITS SESSION (DGO-2501). One fixed session answered the group, and one fixed session ends: the app
# signed out (11-04), DeepSeek ran out of credit (11-17), and on 2026-11-23 11:25 the session's context window was
# full — «Compacting automatically didn't help» — with the sweep's text left in its composer. Every message after it
# was refused for two days («the composer is not empty»), the group was told twice, and nobody replaced the session
# (each earlier time a person did it by hand). Now the relay does: when the session refuses for a reason a new
# session cures (Answerer.DEAD) for RELAY_ROTATE_SECONDS — the same 10 minutes after which the group would be told it
# is stuck, and checked first, so a dead session costs the group one line («renewed»), not two — or a message of the
# owner was delivered and the bot has
# not replied to anything for RELAY_SILENT_SECONDS while the session sits idle, it starts a new session with
# BRIEF.md (beside this file), keeps its id in SESSION_FILE (which wins over --session from then on, restarts
# included), tells the group one line, and hands on the waiting message. The desk is in redis, so nothing open is
# lost with the old session. At most one renewal per RELAY_ROTATE_GAP.
#
# WHAT IT SAYS ABOUT ITSELF. Its state — the session, the last message in, the last one delivered, a refusal that
# lasts, the renewals, the desk's counts — is one JSON in redis (STATUS_KEY), rewritten as it changes and at least
# once a minute. `./dgo telegram channel status` reads it, so the office's health check sees the group (DGO-2501).
# Exit: 0 on a clean stop or a `--once` pass; 3 when redis or the agent door is out of reach.
import argparse
import calendar
import http.client
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

STREAM = "dgo:flow:telegram"
#: set by whoever started the loop (azaria-group's run.py, when a choice changed): the loop ends BETWEEN messages —
#: never in a door call, a renewal or a write — and returns 0, its cursor where it was (the second reader, DGO-2504)
STOP = threading.Event()
BLOCK_MS = 15000
#: The bot's own names, as the event stream spells them (`sender` is the display name in the group), so a row
#: written by anything else — a person, an automation with its own name — is the kind that gets forwarded.
#: «Azaria» is the bot's display name in the group since it was renamed: without it the office's notices and the
#: bot's own replies became requests on the desk (62 of 96 open records on 2026-11-13, DGO-1878).
DEFAULT_BOT_NAMES = ("Bina Agent", "BinaSolutionsAgentBot", "Azaria")
#: A file is named by the chat and the message number, never by an address: the answerer brings it in with the
#: app's own verb (`./dgo telegram media <chat_id> <message_id> <path>`), so the line it is handed carries no
#: internal hostname — these lines end up quoted in the group, and the group never gets an internal address.


def log(msg: str) -> None:
    print("[relay] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


try:                                   # the request ledger (desk.py, beside this file); without it the relay
    import desk                        # still delivers — a container started with this file alone must not die
except ImportError:                    # on a missing neighbour, it says so once and goes on
    desk = None
try:                                   # the owner's commands — «משימה:», «מצב», «קדימה», «חסום» — done here, before
    import commands                    # the answerer (commands.py, DGO-1329); without the file every message is
except ImportError:                    # the answerer's, as before
    commands = None
try:                                   # the desk's parallel workers (lanes.py, DGO-2620); without the file the answerer
    import lanes                       # carries the desk alone, as before
except ImportError:
    lanes = None


class Redis:
    """The one reply shape this reader needs: arrays of arrays of bulk strings (XREAD / XRANGE)."""

    def __init__(self, host: str, port: int, password: str, timeout: float = BLOCK_MS / 1000 + 30):
        self.host, self.port, self.password = host, port, password
        self.timeout = timeout
        self.sock = None
        self.rf = None

    def connect(self) -> None:
        self.close()
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self.rf = self.sock.makefile("rb")
        if self.password:
            self.cmd("AUTH", self.password)

    def close(self) -> None:
        for obj in (self.rf, self.sock):
            try:
                if obj:
                    obj.close()
            except OSError:
                pass
        self.sock = self.rf = None

    def _reply(self):
        line = self.rf.readline()
        if not line:
            raise ConnectionError("redis closed the connection")
        head = line.rstrip(b"\r\n")
        kind, rest = head[:1], head[1:]
        if kind == b"+":
            return rest.decode("utf-8", "replace")
        if kind == b"-":
            raise ConnectionError("redis refused: " + rest.decode("utf-8", "replace")[:300])
        if kind == b":":
            return int(rest)
        if kind == b"$":
            n = int(rest)
            if n < 0:
                return None
            return self.rf.read(n + 2)[:-2].decode("utf-8", "replace")
        if kind == b"*":
            n = int(rest)
            return None if n < 0 else [self._reply() for _ in range(n)]
        raise ConnectionError("redis sent an unknown reply: %r" % head[:60])

    def cmd(self, *args):
        out = [b"*%d\r\n" % len(args)]
        for a in args:
            a = a if isinstance(a, (bytes, bytearray)) else str(a).encode("utf-8")
            out.append(b"$%d\r\n%s\r\n" % (len(a), a))
        self.sock.sendall(b"".join(out))
        return self._reply()


_TOKEN = {"value": "", "at": 0.0, "missed_at": 0.0, "why": ""}


def own_container_id() -> str:
    """This container's id — the second factor the vault asks of a reader (platform-base/connections/identity.py):
    without it the vault knows the caller by its address alone and refuses every agent token (the second reader).
    The same reading as apps/newsflow/main.py own_container_id (an app imports no other app's code)."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    i = line.find(marker)
                    while i != -1:
                        cand = line[i + len(marker):i + len(marker) + 64]
                        if len(cand) == 64 and all(c in "0123456789abcdef" for c in cand):
                            return cand
                        i = line.find(marker, i + 1)
        except OSError:
            continue
    return ""


def agent_token(path: str) -> str:
    """The agent door's action token: the environment, a file (a relay raised by hand), or — declared, never mounted from
    another app — the vault («חיבורים ומפתחות», GET /api/agent-token/<service>; the door's app names azaria-group in
    `token_readers`, the compiler lists its services, DGO-2504). Kept five minutes in memory; a door that refuses it
    (401) makes the next call ask again (forget_token)."""
    tok = os.environ.get("BBOX_AGENT_TOKEN", "").strip()
    if tok:
        return tok
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    if _TOKEN["value"] and time.time() - _TOKEN["at"] < 300:
        return _TOKEN["value"]
    service = os.environ.get("RELAY_AGENT_SERVICE") or \
        (urllib.parse.urlparse(os.environ.get("AGENT_URL", "http://bina-ds:3081")).hostname or "bina-ds")
    if time.time() - _TOKEN["missed_at"] < 60:          # refused a moment ago: asked again in a minute, not per call
        raise ConnectionError("the vault did not give %s's token (%s; asked again within a minute)"
                              % (service, _TOKEN["why"]))
    vault = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
    req = urllib.request.Request(vault + "/api/agent-token/" + service,
                                 headers={"X-Conn-Container": own_container_id()})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            tok = str((json.loads(r.read().decode("utf-8", "replace")) or {}).get("token") or "").strip()
    except urllib.error.HTTPError as e:
        try:                                            # the vault's own sentence (it never holds a token)
            said = str((json.loads(e.read().decode("utf-8", "replace") or "{}") or {}).get("error") or "")[:160]
        except ValueError:
            said = ""
        _TOKEN.update(missed_at=time.time(), why="HTTP %s %s" % (e.code, said or (
            "this app is not a declared reader" if e.code == 403 else "no token kept")))
        raise ConnectionError("the vault did not give %s's token (%s)" % (service, _TOKEN["why"]))
    if not tok:
        _TOKEN.update(missed_at=time.time(), why="an empty answer")
        raise ConnectionError("the vault has no token for %s" % service)
    _TOKEN.update(value=tok, at=time.time(), missed_at=0.0, why="")
    return tok


def forget_token() -> None:
    _TOKEN.update(value="", at=0.0, missed_at=0.0, why="")


def bot_token(label: str) -> str:
    """The bot's token out of the vault, in memory — the relay marks a message it has received (DGO-1346),
    which is the bot's own act and needs the bot, not the owner's account.

    An office whose bot is not in its vault but declared in its .env — Example shop' (msg 2252): its own apps
    take it by the variable's name in compose, as examplech-services does — hands it to the relay the same way
    (AZARIA_GROUP_BOT_TOKEN). The vault's row wins when there is one; no session reads or carries the value."""
    vault = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
    rows = json.load(urllib.request.urlopen(vault + "/api/instances", timeout=30)).get("instances") or []
    cands = [r for r in rows if r.get("protocol") == "telegram_bot"]
    pick = next((r for r in cands if (r.get("label") or "").strip() == label), None) or (cands[0] if len(cands) == 1 else None)
    if pick is None:
        return os.environ.get("AZARIA_GROUP_BOT_TOKEN", "").strip()
    secret = json.load(urllib.request.urlopen(vault + "/api/instances/%s/secret" % pick["id"], timeout=30))
    return ((secret or {}).get("secret") or {}).get("token", "").strip()


class Stuck:
    """One message the agent's door keeps refusing (DGO-2049). This is the third time the group went deaf that way:
    - 11-13: msg 986;
    - 11-14/15: 23 hours;
    - 11-18/19: 31 hours, 1,541 tries, each one driving the HP's Claude app to another page.

    Each round of retries waits longer than the one before: 5 s, doubling up to 10 min. While the session is only
    busy, a round waits at most 1 min, because a turn ends by itself. A refusal that says nothing was sent is said
    to the group ONCE — so its people know their messages wait — when such refusals (not «busy» ones) have lasted
    `tell_after` seconds. «Once» means once it was SENT: a notice that failed is due again on the next round. It is
    said again only for another message."""

    # «at-cap»: a message of the same promise already waits in the door's line (bina-claude, DGO-2126) — it goes when
    # that one is in, so it is the session working, not stuck
    BUSY = ("mid-turn", "(busy)", "at-cap")

    def __init__(self, tell_after: float = 600, clock=time.time):
        self.tell_after, self.clock = tell_after, clock
        self._reset(None, 0.0)

    def _reset(self, eid, now):
        self.eid, self.since, self.rounds, self.told = eid, now, 0, False
        self.refused_since = None                    # the first refusal that was not «busy» (the notice's «since»)
        self.refused_for = 0.0                       # time that ended in a refusal that was not «busy»
        self.last = None                             # when the previous round ended

    def failed(self, eid: str, why: str) -> tuple:
        """One more refused round for `eid` → (seconds to wait before the next, whether the group should be told now).
        The caller says `told_now()` once the notice really went out. Only time that ends in a refusal that is not
        «busy» counts toward the notice: a long turn between two «locked» answers is the session working, not stuck."""
        now = self.clock()
        if eid != self.eid:
            self._reset(eid, now)
        self.rounds += 1
        busy = any(b in why for b in self.BUSY)
        if not busy:
            if self.refused_since is None:
                self.refused_since = now
            self.refused_for += now - (self.last if self.last is not None else now)
        self.last = now
        wait = min(60 if busy else 600, 5 * 2 ** min(self.rounds - 1, 10))
        due = not busy and not self.told and self.refused_for >= self.tell_after
        return wait, due

    def told_now(self) -> None:
        self.told = True

    def delivered(self, eid: str) -> None:
        if eid == self.eid:
            self._reset(None, 0.0)


def stuck_text(since: float) -> str:
    """What the group reads (Stuck): Hebrew, the time as the group lives it, no internal address, no error text, and
    no promise the relay cannot keep — the stream is capped, so a long stall may lose its oldest lines."""
    try:
        from zoneinfo import ZoneInfo
        import datetime
        when = datetime.datetime.fromtimestamp(since, ZoneInfo("Asia/Jerusalem")).strftime("%H:%M")
    except Exception:                         # noqa: BLE001 — no tz data in the image: the hour is still said
        when = time.strftime("%H:%M UTC", time.gmtime(since))
    return "⚠️ סוכן הקבוצה לא מצליח לקבל הודעות מאז %s. אנחנו מטפלים בזה." % when


def tell_stuck(token: str, chat_id, since: float) -> bool:
    """The one line the group gets when its agent cannot take messages: a message of its own, NOT a reply — a reply
    of the bot is recorded as that request's answer (desk.add_answer), and the waiting request would leave the
    sweep's «not answered». True only when Telegram took it."""
    return tell_group(token, chat_id, stuck_text(since))


def renewed_text() -> str:
    """What the group reads when its agent's session was renewed (Answerer): Hebrew, no address, no error text."""
    return ("♻️ סוכן הקבוצה עבר לשיחה חדשה — הקודמת הפסיקה לקבל הודעות. "
            "כל הבקשות הפתוחות עברו אליה, וההודעות שחיכו נמסרות עכשיו.")


def notify(source_id: str, title: str, body: str, level: str = "warning") -> bool:
    """One notice on the office's board («התראות», notifications:8977) — the office knows, not only this log (v040-211).
    Upserted by (source, source_id), so a repeat refreshes one row. What reaches the group from there is the dashboard's
    rule (apps/dashboard/group-events.json): a warning stays on the board, an error is posted. Never fatal."""
    url = os.environ.get("NOTIFICATIONS_URL", "http://notifications:8977/api/notifications")
    doc = {"source": "telegram", "source_id": source_id, "title": title, "body": body[:600], "level": level,
           "link": "/#/m/telegram"}
    try:
        req = urllib.request.Request(url, data=json.dumps(doc, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"content-type": "application/json; charset=utf-8"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as e:    # the board answered and refused: what it said is the reason (G66)
        try:
            said = e.read().decode("utf-8", "replace")[:200]
        except (OSError, http.client.HTTPException, ValueError):
            said = ""
        log("the office's board refused the notice %s (HTTP %s: %s)" % (source_id, e.code, said))
        return False
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:   # no answer, a broken one, or
        # a malformed address — the board is a courtesy; the loop goes on (never fatal, as the broad except was)
        log("the office's board did not take the notice %s (%s)" % (source_id, str(e)[:120]))
        return False


def tell_group(token: str, chat_id, text: str) -> bool:
    """One line of the bot's own in the group — never a reply (see tell_stuck). True only when Telegram took it."""
    if not token or not chat_id:
        return False
    msg = {"chat_id": chat_id, "text": text}
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % token,
                                 data=json.dumps(msg, ensure_ascii=False).encode("utf-8"), method="POST",
                                 headers={"content-type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        ok = resp.status == 200
        body = b""
        if ok and os.environ.get("RELAY_SOURCE") == "bot":
            try:                           # Telegram took the line: an answer that breaks off now is its echo's loss,
                body = resp.read()         # never «not told» — the caller would tell the group twice (the second reader)
            except Exception as e:         # noqa: BLE001
                log("the bot's line was sent; its answer broke off (%s), so it is not on the group's stream"
                    % type(e).__name__)
    if body:
        # heard through the bot, which never hears itself: the line goes on the stream, remembered as the bot's
        try:
            import botsource
            why = botsource.echo((json.loads(body.decode("utf-8", "replace")) or {}).get("result") or {}, chat_id)
        except Exception as e:             # noqa: BLE001 — the line was sent; only its echo is missing
            why = str(e)[:160]
        if why:
            log("the bot's line was sent, not put on the group's stream (%s)" % why)
    return ok


def mark_received(token: str, chat_id, message_id, emoji: str = "👀") -> None:
    """Say «seen» on the message itself. The owner's message 144: «נראה שאתה לא מחובר בכלל» — a listener that
    delivers without a mark looks dead, even when the answer comes a minute later. The bot IS an admin
    (measured 2026-11-04: getChatMember → administrator), so this is one call, and a failure here must
    never cost the delivery."""
    if not token:
        return
    body = json.dumps({"chat_id": chat_id, "message_id": int(message_id),
                       "reaction": [{"type": "emoji", "emoji": emoji}]}).encode("utf-8")
    req = urllib.request.Request("https://api.telegram.org/bot%s/setMessageReaction" % token,
                                 data=body, method="POST",
                                 headers={"content-type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 200:
            raise ConnectionError("mark: HTTP %s" % resp.status)


def tell_agent(session: str, text: str, token_path: str) -> None:
    """POST the line to the session — the door `./dgo agent send <id> <text>` uses."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    url = base + "/v1/sessions/" + session + "/messages"
    # `queue: false`: a door with a cap of running turns (bina-claude, DGO-2126) never holds this message in a line —
    # this loop takes any 202 as delivered and could never hear what a line did with it later. It goes to the app at
    # once, as before the cap, and a busy or waiting session refuses it as it always did (handled below and by Stuck)
    body = json.dumps({"text": text, "queue": False}, ensure_ascii=False).encode("utf-8")
    last = ""
    for attempt, delay in enumerate((0, 5, 20), start=1):
        if delay:
            time.sleep(delay)
        try:
            req = urllib.request.Request(
                url, data=body, method="POST",
                headers={"content-type": "application/json; charset=utf-8",
                         "authorization": "Bearer " + agent_token(token_path)})
            # 240 s: bina-claude's driver can take up to 200 s to hand a message to the desktop app, and a send
            # cut short there is a send that may have happened (apps/bina-claude/adapter/server.mjs:259,268)
            with urllib.request.urlopen(req, timeout=240) as resp:
                if resp.status in (200, 201, 202):
                    return
                last = "HTTP %s" % resp.status
        except urllib.error.HTTPError as e:
            answer = e.read()[:2000].decode("utf-8", "replace")
            try:                              # the door's own code, said last so no cut of its message can lose it:
                code = str((json.loads(answer) or {}).get("code") or "")   # «no-session» is what renews (DGO-2613)
            except (ValueError, AttributeError):
                code = ""
            last = "HTTP %s %s%s" % (e.code, answer[:200], ' "code":"%s"' % code if code else "")
            if e.code == 504:
                log("the door timed out on its own side (504): taken as delivered, never sent twice")
                return
            if e.code == 502 and ("not-confirmed" in answer or "Return pressed" in answer):
                # typed and Return pressed; only the door's look at the transcript came too early (a busy session
                # shows the text later). Sending again put msg 986 in front of the session for hours, and the
                # cursor never passed it, so nothing after it arrived (DGO-1878)
                log("the door typed the text and has not seen it yet (502 not-confirmed): taken as delivered, "
                    "never sent twice")
                return
            if e.code == 401:
                forget_token()                # a replaced token: the vault is asked again on the next try
            if e.code in (401, 409, 429, 502, 503):
                continue                      # a replaced token, a send in flight, a door restarting: try again
            break                             # anything else is the door's answer: no retry will change it
        except (TimeoutError, socket.timeout) as e:
            # the request went out and the answer did not come back: it may have been delivered, and a second
            # send would put the same message in front of the session twice
            log("no answer from the door in time (%s): taken as delivered, never sent twice" % e)
            return
        except (urllib.error.URLError, OSError) as e:
            last = str(e)[:200]
    raise ConnectionError("the agent door did not take the message: " + last)


def agent_busy(session: str, token_path: str) -> bool:
    """Is the session in a turn right now? The sweep waits for an idle session rather than queueing a nudge
    behind work in progress. A door that cannot say counts as busy: a missed sweep costs one window."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    try:
        req = urllib.request.Request(base + "/v1/sessions/" + session,
                                     headers={"authorization": "Bearer " + agent_token(token_path)})
        with urllib.request.urlopen(req, timeout=30) as resp:
            s = json.loads(resp.read().decode("utf-8", "replace")) or {}
    except urllib.error.HTTPError as e:
        answer = e.read()[:300].decode("utf-8", "replace")
        if e.code == 401:
            forget_token()
        if any(d in answer for d in Answerer.DEAD):
            # a session the door no longer has is not «busy»: read as busy, the sweep waited for it forever and the
            # relay never renewed it (the second reader, DGO-2501) — said as the refusal it is
            raise ConnectionError("the agent door: HTTP %s %s" % (e.code, answer[:200]))
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return True
    return busy_of(s)


def agent_waiting(session: str, token_path: str) -> str:
    """What the session waits for from a person — agent.v1's `waiting_for` («permission prompt» while an approval is open
    on its screen), "" when nothing or when the door cannot say: an unanswered read never cancels a turn."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    try:
        req = urllib.request.Request(base + "/v1/sessions/" + session,
                                     headers={"authorization": "Bearer " + agent_token(token_path)})
        with urllib.request.urlopen(req, timeout=30) as resp:
            s = json.loads(resp.read().decode("utf-8", "replace")) or {}
    except (urllib.error.URLError, OSError, ValueError):
        return ""
    return str(s.get("waiting_for") or "") if isinstance(s, dict) else ""


def agent_cancel(session: str, token_path: str) -> None:
    """agent.v1 `POST /v1/sessions/{id}/cancel` — interrupts the running turn (Esc): an open approval is NOT granted."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    req = urllib.request.Request(base + "/v1/sessions/" + session + "/cancel", data=b"{}", method="POST",
                                 headers={"authorization": "Bearer " + agent_token(token_path),
                                          "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        resp.read()


def session_id_of(session: str, token_path: str) -> str:
    """What the door calls this session now — a promise (`pending-…`) answers with the session it became."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    try:
        req = urllib.request.Request(base + "/v1/sessions/" + session,
                                     headers={"authorization": "Bearer " + agent_token(token_path)})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return str((json.loads(resp.read().decode("utf-8", "replace")) or {}).get("id") or "")
    except (urllib.error.URLError, OSError, ValueError):
        return ""


def promise_lost(session: str, token_path: str) -> str:
    """Why a promise (`pending-…`) will never become a session by itself: the door's `failed` for a start that may have
    been delivered (bina-claude says it on a read of the promise) — "" while it waits, starts, became one, or the door
    cannot say. Its start may still have opened a session: session_started_since finds it by the brief's marker."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    try:
        req = urllib.request.Request(base + "/v1/sessions/" + session,
                                     headers={"authorization": "Bearer " + agent_token(token_path)})
        with urllib.request.urlopen(req, timeout=30) as resp:
            s = json.loads(resp.read().decode("utf-8", "replace")) or {}
    except (urllib.error.URLError, OSError, ValueError):
        return ""
    return str(s.get("failed") or "") if s.get("maybe") and str(s.get("id") or "") == session else ""


def start_session(text: str, token_path: str, settings: dict = None, marker: str = "") -> str:
    """A new session at the agent door (agent.v1 POST /v1/sessions) with `text` as its first message → its id. A door
    at its cap answers with a promise id (`pending-…`) that becomes the session when its turn comes; messages sent
    to it wait for that start (bina-claude), so the promise is kept as the session. `settings` ({model, mode}) are the
    new session's own (a desk lane, lanes.py); `marker` is what finds an unconfirmed start (else the brief's)."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    req = urllib.request.Request(base + "/v1/sessions", method="POST",
                                 data=json.dumps({"text": text, **(settings or {})}, ensure_ascii=False).encode("utf-8"),
                                 headers={"content-type": "application/json; charset=utf-8",
                                          "authorization": "Bearer " + agent_token(token_path)})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            sid = str((json.loads(resp.read().decode("utf-8", "replace")) or {}).get("id") or "").strip()
    except urllib.error.HTTPError as e:
        answer = e.read()[:300].decode("utf-8", "replace")
        if e.code == 401:
            forget_token()                    # a door that rotated its token: the vault is asked again (it sent nothing)
        if e.code in (502, 504) and ("not-confirmed" in answer or "Return pressed" in answer or e.code == 504):
            # the door pressed Return and had not yet seen the session — measured 2026-11-25 09:02Z: it HAD started
            # (local_d3efeb46, 21 s after the call), the relay did not know it, and would have opened a second one.
            # A 504 («may or may not have been delivered») is looked for the same way.
            found = session_started_since(t0, token_path, marker=marker or brief_marker(text))
            if found:
                log("the door did not confirm the start; the session that began after it with this brief is %s — kept"
                    % found)
                return found
        try:                                  # the door's own code, said last so no cut of the message can lose it
            code = str((json.loads(answer) or {}).get("code") or "")
        except ValueError:
            code = ""
        raise ConnectionError("the agent door did not start a session: HTTP %s %s%s"
                              % (e.code, answer[:200], ' "code":"%s"' % code if code else ""))
    if not sid:
        raise ConnectionError("the agent door started no session (no id in its answer)")
    return sid


def brief_marker(text: str) -> str:
    """What only THIS relay's brief carries: the id of the session it replaces (BRIEF.md names it as {old}). A session
    the owner or a worker opened in the same minute does not carry it."""
    m = re.search(r"\b(local_[0-9a-f-]{8,}|session-[0-9a-f-]{8,}|pending-[0-9a-f-]{8,})\b", text or "")
    return m.group(1) if m else ""


def _carries(base: str, sid: str, marker: str, token_path: str) -> bool:
    """Does the session's own transcript start with the brief that names `marker`? (its first events: the brief is its
    first message, and the session is a minute old)"""
    req = urllib.request.Request(base + "/v1/sessions/" + urllib.parse.quote(sid) + "/messages?limit=500",
                                 headers={"authorization": "Bearer " + agent_token(token_path)})
    with urllib.request.urlopen(req, timeout=30) as resp:
        evs = (json.loads(resp.read().decode("utf-8", "replace")) or {}).get("events") or []
    return any(marker in json.dumps(e, ensure_ascii=False) for e in evs[:12])


def session_started_since(t0: float, token_path: str, tries: int = 6, every: float = 10.0, marker: str = "") -> str:
    """The session the door lists as created after `t0` (a start it could not confirm) WHOSE FIRST MESSAGE IS THIS
    BRIEF — identified by its content, never by counting (the third reader: the office's Claude is shared with the owner
    and with workers; «the one new session» could be his). "" when none carries it within a minute; never a guess."""
    if not marker:
        return ""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    for i in range(tries):
        if i:
            time.sleep(every)
        try:
            req = urllib.request.Request(base + "/v1/sessions",
                                         headers={"authorization": "Bearer " + agent_token(token_path)})
            with urllib.request.urlopen(req, timeout=30) as resp:
                rows = (json.loads(resp.read().decode("utf-8", "replace")) or {}).get("sessions") or []
        except (urllib.error.URLError, OSError, ValueError):
            continue
        mine = []
        for s in rows:
            at = str(s.get("created_at") or s.get("created") or "")[:19]
            try:
                created = calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                continue
            if created >= t0 - 5 and s.get("id") and str(s["id"]) != marker:
                try:
                    if _carries(base, str(s["id"]), marker, token_path):
                        mine.append(str(s["id"]))
                except (urllib.error.URLError, OSError, ValueError):
                    continue
        if len(mine) == 1:
            return mine[0]
    return ""


def brief_text(path: str, old: str, why: str, chat: str = "") -> str:
    """The new session's first message: BRIEF.md, with the group, the session it replaces and why."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        text = ("You answer the owner's Telegram group «{chat}». Read apps/azaria-group/relay/DESK.md and "
                "apps/telegram/AGENT.md now, then `./dgo telegram desk list`, and work the oldest open request first.")
    # str(): a group known only by its id hands a NUMBER here (the stream's chat_id) — a renewal then died on replace()
    # (measured when the code stopped defaulting to one office's group title, azg-203)
    return (text.replace("{chat}", str(chat or "?")).replace("{old}", str(old or "?"))
            .replace("{why}", " ".join(str(why).split())[:300]))


class Answerer:
    """Which session answers the group, and a new one when that session can no longer take a message (DGO-2501).

    `DEAD` are the door's refusals a NEW session cures: the session's composer holds text it will never send (the
    context window was full, 2026-11-23), or the app has no such session. Refusals a new session does not cure —
    busy, a door restarting, a token, another page up on the owner's screen — never renew it. `silent` is the other
    death: the door took the owner's message, but the session is idle and the bot replied to nothing since.

    Bounded (the second reader, DGO-2501): a renewal whose session has not yet taken one message is «unproven», and
    each unproven renewal in a row doubles the gap before the next (to 8×) — a door that refuses EVERY session must not
    open one every half hour. A start that failed after it may have opened a session counts toward the gap too.
    SESSION_FILE holds the session in force and, on its second line, the --session it replaced: an operator who gives
    a NEW --session (the old manual fix) is obeyed, the kept one is dropped."""

    # what the doors say when the session is beyond help: bina-claude «the composer is not empty» / «no-session» («the
    # app has no session …»); bina-ds «no session <id>» / «session/not-found». Not a bare 404: «no-route» (a wrong
    # AGENT_URL) is not cured by a new session.
    DEAD = ("composer is not empty", "no-session", "no session ", "session/not-found")
    #: a start that failed with one of these sent nothing: it may be tried again at the next due round — the door's own
    #: codes for «nothing was pressed» (bina-claude's UNSENT, apps/bina-claude/adapter/server.mjs:162; a momentary
    #: «the Claude window is not on the display» was measured 2026-11-25 08:56Z), and a door that was not reached
    UNSENT = tuple('"code":"%s"' % c for c in ("no-text", "not-sent", "dropped", "locked", "busy", "waiting",
                                               "no-window", "no-app", "no-app-session", "not-focused", "no-session",
                                               "no-exec", "at-cap", "view-crashed")) + (
        "nothing was sent", "Connection refused", "Name or service not known", "Temporary failure in name resolution",
        "No route to host", "Network is unreachable", "No such file", "(busy)", "the vault did not give",
        "the vault has no token", "HTTP 401")

    def __init__(self, given: str, path: str, start_fn, rotate_after: float = 600, gap: float = 1800,
                 silent_after: float = 3600, clock=time.time):
        self.path, self.start_fn, self.clock = path, start_fn, clock
        self.rotate_after, self.gap, self.silent_after = rotate_after, gap, silent_after
        lines = (read_state(path) if path else "").splitlines()
        kept = lines[0].strip() if lines else ""
        replaced = lines[1].strip() if len(lines) > 1 else ""
        try:                                   # how many renewals in a row took nothing — kept across a restart
            unproven = int(lines[2]) if len(lines) > 2 else 0
        except ValueError:
            unproven = 0
        if kept and given and replaced and given != replaced and given != kept:
            kept, unproven = "", 0             # a NEW --session was given since the renewal: the operator's word wins
        self.given = given
        self.session = kept or given
        self.kept = bool(kept)
        try:                                   # a renewal before a restart still counts toward the gap
            self.renewed_at = os.path.getmtime(path) if kept else 0.0
        except OSError:
            self.renewed_at = 0.0
        self.dead_since = None                 # the first refusal in DEAD since the last thing delivered
        self.renewals = []                     # the last few: {at, old, new, why}
        self.unproven = unproven if kept else 0   # renewals in a row whose session has not taken a message yet
        # a kept promise's brief marker (brief_marker): the session its start may have opened is found by it
        self.marker = lines[3].strip() if kept.startswith("pending-") and len(lines) > 3 else ""

    def gap_now(self) -> float:
        return self.gap * min(8, 2 ** max(0, self.unproven - 1))

    def refused(self, why: str) -> bool:
        """One refusal → is a new session due now? Only a DEAD refusal starts or keeps the clock; others leave it."""
        if not any(d in str(why) for d in self.DEAD):
            return False
        now = self.clock()
        if self.dead_since is None:
            self.dead_since = now
        return self.due(now)

    def silent(self, delivered_at: float, replied_at: float, idle: bool) -> bool:
        """The owner's message went in at `delivered_at` and the bot's last reply is older: a new session is due when
        that lasted `silent_after` and the session is idle (a turn in progress is the session working)."""
        if not self.silent_after or not delivered_at or replied_at >= delivered_at or not idle:
            return False
        now = self.clock()
        return now - delivered_at >= self.silent_after and now - self.renewed_at >= self.gap_now()

    def due(self, now: float) -> bool:
        return (self.dead_since is not None and now - self.dead_since >= self.rotate_after
                and now - self.renewed_at >= self.gap_now())

    def ok(self) -> None:
        """The session took a message: the clock stops, and a renewal before it is proven."""
        self.dead_since = None
        if self.unproven:
            self.unproven = 0
            self.keep()

    def keep(self) -> None:
        """SESSION_FILE: the session in force · the --session it replaced · renewals in a row that took nothing · and,
        for a promise, its brief's marker."""
        if self.path and self.kept:
            write_state(self.path, "%s\n%s\n%d%s" % (self.session, self.given or "", self.unproven,
                                                     "\n" + self.marker if self.marker else ""))

    def renew(self, brief: str, why: str) -> str:
        """Start the new session and keep it (file first: a restart right after must not start a third). → old id."""
        try:
            new = self.start_fn(brief)
        except Exception as e:
            if not any(u in str(e) for u in self.UNSENT):
                self.renewed_at = self.clock()     # it may have opened one: the next try waits the gap
            raise
        old, now = self.session, self.clock()
        self.session, self.kept, self.renewed_at, self.dead_since = new, True, now, None
        self.marker = brief_marker(brief) if new.startswith("pending-") else ""
        self.unproven += 1
        self.keep()
        self.renewals = (self.renewals + [{"at": iso(now), "old": old, "new": new, "why": str(why)[:200]}])[-5:]
        return old

    def adopt(self, real: str) -> bool:
        """A promise id (`pending-…`, a door at its cap) became a session: keep the session's own id — the door
        remembers what a promise became for a day only (bina-claude), and then it is «no-session»."""
        real = str(real or "").strip()
        if not self.session.startswith("pending-") or not real or real.startswith("pending-") or real == self.session:
            return False
        self.session, self.kept, self.marker = real, True, ""
        self.dead_since = None                 # the promise's refusals are not the session's
        self.keep()
        return True


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else ""


STATUS_KEY = "dgo:telegram:relay:status"


#: the loop passes at least every BLOCK_MS (15 s) plus a step; three minutes without a pass is a relay that stopped
BEAT_S = 180
#: an outage the relay waits out stays «healthy» this long; longer, the container says unhealthy and is reported
OUTAGE_BEAT_S = 900


#: what else must be alive for the service to be healthy — the bot's reader thread, where the group is heard through the
#: bot (run.py adds it): a main loop that passes while nobody reads the bot is a group nobody hears (the reader)
ALIVE: list = []


def beat(until: float) -> None:
    """«The next beat is due by `until`» (epoch seconds) in RELAY_HEARTBEAT — the container's healthcheck reads it (the
    compose file), so `docker ps` says healthy only while the loop passes (azg-101: «two healthy services»). Only the
    service's launcher sets the variable (run.py, from AZG_RELAY_HEARTBEAT), so a run by hand in the same container
    never beats for the service. Nothing without it; a write that fails is the healthcheck's to notice, never the loop's
    end."""
    path = os.environ.get("RELAY_HEARTBEAT") or ""
    if not path or not all(alive() for alive in ALIVE):
        return
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            fh.write("%.0f" % until)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


class Status:
    """The relay's own state as one JSON in redis (STATUS_KEY), for `./dgo telegram channel status` and the office's
    health check (DGO-2501). Written when something changes and at least once a minute; a stale `at` is a dead relay.
    It never holds a message's words — numbers, times, ids and the door's refusal, cut short.
    Before a wait that writes nothing (the growing pause between refused rounds, a door that may take minutes) it says
    when it will write next (`next_write_by`, `expect`): a relay waiting out an outage is not a relay that stopped."""

    def __init__(self, chat: str, chat_id: str, clock=time.time, enabled: bool = True):
        self.clock, self.enabled = clock, enabled
        self.doc = {"chat": chat, "chat_id": chat_id, "since": iso(clock()), "session": "", "kept": False,
                    "last_in": None, "last_delivered": None, "last_reply": None, "refusing": None,
                    "renewals": [], "unproven": 0, "desk": None, "next_write_by": "", "awaiting": None,
                    # «account»: it hears the group through the telegram app's account stream (dgo:flow:telegram) —
                    # that account is part of the channel, and a grader asks for it; «bot»: through the office's own
                    # bot (botsource.py, azg-201) — the grader asks for the bot instead (azaria-group, DGO-2504)
                    "source": os.environ.get("RELAY_SOURCE") or "account"}
        self.written = 0.0
        self.changed = True

    def set(self, **kw) -> None:
        self.doc.update(kw)
        self.changed = True

    def expect(self, r, seconds: float) -> None:
        """Nothing will be written for up to `seconds`: say so now."""
        self.next_by = self.clock() + seconds
        self.doc["next_write_by"] = iso(self.next_by)
        self.changed = True
        self.write(r, force=True)

    def back(self) -> None:
        """The awaited call returned: the minute's heartbeat is the rule again — a relay that stops from here on is
        seen at once (the second reader: a promise left standing hid a stopped relay for up to 15 minutes)."""
        self.next_by = 0.0
        if self.enabled:
            beat(self.clock() + BEAT_S)        # the wait is over: a loop that wedges from here is seen in three minutes
        if self.doc.get("next_write_by"):
            self.doc["next_write_by"] = ""
            self.changed = True

    def write(self, r, force: bool = False) -> None:
        if not self.enabled:
            return
        now = self.clock()
        # the container's heartbeat (its healthcheck reads it): every pass of the loop, and the wait it announced
        beat(max(now + BEAT_S, getattr(self, "next_by", 0.0) + 60))
        if not (force or self.changed or now - self.written >= 60):
            return
        self.doc["at"] = iso(now)
        try:
            r.cmd("SET", STATUS_KEY, json.dumps(self.doc, ensure_ascii=False))
            self.written, self.changed = now, False
        except ConnectionError as e:            # a refusal of redis's is not the loop's end; a lost socket is
            if _lost_socket(e):
                raise


def desk_counts(r, t: float, stale_s: float) -> dict:
    """The desk in numbers, for the status: open records, the ones nobody answered, overdue promises, the oldest."""
    if desk is None:
        return None
    every = desk.all_records(r)
    recs = [x for x in every if (x.get("state") or "") in desk.OPEN]
    opened = desk.open_requests(recs, t, stale_s)
    ages = [t - desk.parse_at(x.get("at")) for x in recs if x.get("at")]
    return {"open": len(recs), "due_now": len(opened),
            "done_unconfirmed": sum(1 for x in every if x.get("state") == "done"),
            "unanswered": sum(1 for x in recs if not x.get("answers")),
            "overdue": sum(1 for x in recs if desk.overdue(x, t)),
            "oldest_days": round(max(ages) / 86400, 1) if ages else 0, "at": iso(t)}


def door_models(token_path: str) -> list:
    """The door's model catalog (agent.v1 GET /v1/models → models), newest first — a lane's family is chosen from it."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    req = urllib.request.Request(base + "/v1/models", headers={"authorization": "Bearer " + agent_token(token_path)})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return (json.loads(resp.read().decode("utf-8", "replace")) or {}).get("models") or []


PRESSURE = "dgo:desk:pressure"          # kind → when the group was last told (once per PRESSURE_EVERY_S each)
PRESSURE_EVERY_S = 6 * 3600


def pressure(meminfo: str = "/proc/meminfo", disk: str = "/data", routine_gb: float = 6.0, disk_pct: float = 90.0):
    """The office's resources against the owner's budget (2026-11-27): «ברגע שמשהו משתבש נגמר המקום או השוטף לוקח
    יותר מ6 … אתה צריך לעדכן בקבוצה ועדיין לא להפסיק את ההתקדמות». → {kind: one Hebrew line}. Said, never a stop: the
    lanes go on whatever this finds."""
    found = {}
    try:
        with open(meminfo) as f:
            kv = {ln.split(":")[0]: int(ln.split()[1]) for ln in f if ln.split()[1:2] and ln.split()[1].isdigit()}
        used = (kv["MemTotal"] - kv["MemAvailable"]) / 1048576.0
        if used > routine_gb:
            found["memory"] = ("⚠️ לחץ על המשאבים: הלשכה משתמשת ב-%.1f GB זיכרון מתוך %.1f — מעל תקציב השוטף (%g GB). "
                               "ההתקדמות ממשיכה." % (used, kv["MemTotal"] / 1048576.0, routine_gb))
        if kv.get("SwapTotal") and kv["SwapTotal"] - kv.get("SwapFree", 0) > 0.9 * kv["SwapTotal"]:
            found["swap"] = "⚠️ לחץ על המשאבים: ה-swap של הלשכה מלא (%.1f GB). ההתקדמות ממשיכה." % (kv["SwapTotal"] / 1048576.0)
    except (OSError, KeyError, ValueError, IndexError):
        pass
    try:
        st = os.statvfs(disk)
        pct = 100.0 * (1 - st.f_bavail / float(st.f_blocks)) if st.f_blocks else 0.0
        if pct > disk_pct:
            found["disk"] = "⚠️ לחץ על המשאבים: הדיסק של הלשכה מלא ב-%d%%. ההתקדמות ממשיכה." % pct
    except OSError:
        pass
    return found


def shabbat_quiet():
    """now → in Shabbat, from the office's clock as the scheduled reports read it (reports.py; it imports nothing of this
    file). An office without the clock is never quiet."""
    import reports  # noqa: E402 — late: only the sweep asks
    window = reports.shabbat_window()
    return lambda t: reports.in_shabbat(t, window)


def tell_pressure(r, found: dict, say, now: float, quiet=None) -> list:
    """Each kind of pressure said in the group once per PRESSURE_EVERY_S (`say(text) -> bool`); what was said.

    NOT IN SHABBAT (`quiet(now)`, the scheduled reports' clock): from candle lighting to three stars nothing reaches the
    owner's phone (context/private/docs/shabbat-protocol.md) — on the first Shabbat this said «לחץ על המשאבים» in the group four
    times (02:00, 04:59, 11:03, 11:33 local, msgs 2147-2150) while every lane's line was held. A kind not said is not
    recorded as told, so pressure that still holds when Shabbat ends is said once, then."""
    if quiet is not None and quiet(now):
        return []
    told = []
    for kind, text in sorted(found.items()):
        last = float(r.cmd("HGET", PRESSURE, kind) or 0)
        if now - last < PRESSURE_EVERY_S:
            continue
        if say(text):
            r.cmd("HSET", PRESSURE, kind, str(now))
            r.cmd("EXPIRE", PRESSURE, 30 * 86400)
            told.append(kind)
    return told


def env_number(name: str, default: float) -> float:
    """A number from the environment; a word there is the default, never the relay's crash at start (the second reader)."""
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        log("%s=%r is not a number: %s is used" % (name, os.environ.get(name), default))
        return float(default)


def door_room() -> int:
    """The door's free turns with one kept for the group's answerer (agent.v1 GET /v1/health: max_turns, active — the
    bina-claude door's cap, DGO-2126); None when the door has no cap or does not say."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    try:
        with urllib.request.urlopen(base + "/v1/health", timeout=15) as resp:
            h = json.loads(resp.read().decode("utf-8", "replace")) or {}
        cap = int(h.get("max_turns") or 0)
        return None if cap <= 0 else cap - int(h.get("active") or 0) - int(h.get("queued") or 0) - 1
    except (urllib.error.URLError, OSError, ValueError, TypeError):
        return None


def desk_lanes(token_path: str, clock=time.time):
    """The desk's lanes for this run (lanes.py): `DESK_LANES` from the office's settings (run.py passes them; the
    settings' default is the owner's four). None when the file is missing or no lane is declared — a relay run by hand
    never opens sessions of its own."""
    spec = os.environ.get("DESK_LANES") or ""
    if lanes is None or desk is None or not spec:
        return None
    ln = lanes.Lanes(spec,
                     start=lambda text, settings, marker: start_session(text, token_path, settings, marker),
                     send=lambda sid, text: tell_agent(sid, text, token_path),   # a lane's next request, same session
                     busy=lambda sid: agent_busy(sid, token_path),
                     # the app runs a lane on «auto» unless a person opted the app into bypass, and auto still asks a
                     # person when its check cannot answer: a lane stopped at that prompt is cancelled (msg 2352)
                     waiting=lambda sid: agent_waiting(sid, token_path),
                     cancel=lambda sid: agent_cancel(sid, token_path),
                     adopt=lambda sid: session_id_of(sid, token_path),
                     catalog=lambda: door_models(token_path),
                     room=door_room,
                     # the owner, msg 1854 (2026-11-26): Azaria in the group runs on bypassPermissions by default — a
                     # worker that stops at an approval prompt holds its lane until the lane's time is up
                     mode=os.environ.get("DESK_LANE_MODE", "bypassPermissions"),
                     min_mb=int(env_number("DESK_LANE_MIN_MB", lanes.MIN_MB)), clock=clock,
                     log=log)
    return ln if ln.plan else None


def door_json(method: str, path: str, body, token_path: str, timeout: float = 60):
    """One call of the agent door → its JSON answer — for a «@provider» route (route.py), which opens a session of its
    own, puts it on a model and reads its turn. A refusal raises ConnectionError with the door's words."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"content-type": "application/json; charset=utf-8",
                                          "authorization": "Bearer " + agent_token(token_path)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        answer = e.read()[:300].decode("utf-8", "replace")
        if e.code == 401:
            forget_token()
        raise ConnectionError("the agent door: HTTP %s %s" % (e.code, answer[:200]))
    return json.loads(raw) if raw.strip() else {}


def agent_sessions(token_path: str) -> list:
    """The agent door's sessions (agent.v1 GET /v1/sessions) — for the table of «מצב» and «קדימה»."""
    base = os.environ.get("AGENT_URL", "http://bina-ds:3081").rstrip("/")
    req = urllib.request.Request(base + "/v1/sessions", headers={"authorization": "Bearer " + agent_token(token_path)})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return (json.loads(resp.read().decode("utf-8", "replace")) or {}).get("sessions") or []


def command_context(args, token_path: str, ans=None):
    """What a command needs from the relay (commands.Context): its OWN redis connection for a thread — the loop's
    socket is the loop's alone — the door to the answerer (whichever session answers NOW: `ans`), the bot, the
    agents' sessions, and the agent door itself, where a «@provider» route opens its session (route.py)."""
    if commands is None:
        return None

    def fresh_redis():
        r = Redis(os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379")),
                  os.environ.get("REDIS_PASSWORD", ""), timeout=30)
        r.connect()
        return r
    return commands.Context(redis_fn=fresh_redis,
                            deliver=lambda text: tell_agent(ans.session if ans else args.session, text, token_path),
                            bot=commands.Bot(lambda: bot_token(args.bot)),
                            sessions_fn=lambda: agent_sessions(token_path),
                            # a start can take the door 240 s, as a delivery may (start_session)
                            door=lambda method, path, body=None: door_json(method, path, body, token_path, timeout=240),
                            notify=notify)


def busy_of(s: dict) -> bool:
    """agent.v1 says it as `running` (a turn in progress) and `queue` (messages waiting) — both adapters, bina-ds
    and bina-claude. A `state` word is read too, for a door that speaks one."""
    if not isinstance(s, dict):
        return True
    if s.get("running") or s.get("queue"):
        return True
    return str(s.get("state") or s.get("status") or "").lower() in ("running", "busy", "working")


_QUOTE_MISSES = set()      # (chat, msg) the history did not have: asked once, not on every reply to it


def quote_of(r, data: dict) -> dict:
    """The message he replied to, by its number: from redis first (desk.py remembers the group's messages),
    then from the app's own history — the same reader `./dgo telegram history` uses — once per number, short
    and bounded, because the owner's message waits for it. {} when neither has it."""
    ref = data.get("reply_to")
    if not ref:
        return {}
    if desk is not None:
        try:
            got = desk.recall(r, data.get("chat_id"), ref)
            if got:
                return dict(got, message_id=ref)
        except (ConnectionError, OSError, ValueError, TypeError):
            pass
    miss = (str(data.get("chat_id")), str(ref))
    if miss in _QUOTE_MISSES:
        return {}
    base = os.environ.get("TELEGRAM_URL", "http://telegram:8984").rstrip("/")
    try:
        url = "%s/api/history?chat_id=%s&limit=200" % (base, int(data.get("chat_id")))
        with urllib.request.urlopen(url, timeout=10) as resp:
            rows = (json.loads(resp.read().decode("utf-8", "replace")) or {}).get("messages") or []
    except urllib.error.HTTPError as e:       # the history refused: what it said is logged, the quote is just absent
        try:
            said = e.read(200).decode("utf-8", "replace")
        except Exception:                     # noqa: BLE001 — a body that breaks off is no body; still not a crash
            said = ""
        log("quote %s: the history answered %s %s" % (ref, e.code, said))
        rows = []
    except Exception:                         # noqa: BLE001 — IncompleteRead, BadStatusLine…: a quote, not a crash
        rows = []
    for m in rows:
        if str(m.get("message_id")) == str(ref):
            return {"message_id": ref, "sender": m.get("sender") or "", "at": m.get("at") or "",
                    "text": (m.get("text") or "").strip()[:600], "media": bool(m.get("media"))}
    _QUOTE_MISSES.add(miss)
    return {}


def media_line(data: dict) -> str:
    media = data.get("media") or {}
    if not media:
        return ""
    kind = (media.get("kind") or "").strip() or "file"
    label = "תמונה" if kind == "photo" else (media.get("label") or "קובץ")
    bits = ["[%s]" % label, kind]
    if media.get("name"):
        bits.append(str(media["name"]))
    if media.get("size"):
        bits.append(str(media["size"]) + "B")
    chat, msg = data.get("chat_id"), data.get("message_id")
    bits.append("chat_id=%s message_id=%s" % (chat, msg))
    bits.append("(file: ./dgo telegram media %s %s)" % (chat, msg))
    return " ".join(bits)


def is_from_bot(ev: dict, bot_names) -> bool:
    return (str((ev.get("data") or {}).get("sender") or "").strip()) in bot_names


def in_chat(ev: dict, chat: str, chat_id: str) -> bool:
    data = ev.get("data") or {}
    if chat_id:
        return str(data.get("chat_id")) == str(chat_id)
    return not chat or (data.get("chat") or "") == chat


def wanted(ev: dict, chat: str, chat_id: str, bot_names) -> bool:
    """A message of a PERSON in this group — the kind that is delivered, and that becomes a request."""
    if ev.get("type") != "message.new" or not in_chat(ev, chat, chat_id):
        return False
    sender = ((ev.get("data") or {}).get("sender") or "").strip()
    return bool(sender) and sender not in bot_names


#: the words that call her by name at the start of a message (Exampleu's tgbot.addressed, harvested — DGO-2504)
CALLS = ("עזריה", "/ask")


def addressed(r, ev: dict, bot_names, username: str = "") -> bool:
    """«רק כשפונים אליה» (azg-302): the message names her first («עזריה …», «/ask …»), names the bot (@username anywhere),
    or replies to one of the bot's messages (its sender, as the desk remembered it). Everything else in the group is
    remembered, never handed on — the switch the screen sets, `azaria.mode`."""
    data = ev.get("data") or {}
    text = str(data.get("text") or "").strip()
    first = text.split(None, 1)[0].rstrip(",:!?.") if text else ""
    if first in CALLS:
        return True
    if username and re.search(r"@" + re.escape(username) + r"(?![A-Za-z0-9_])", text, re.I):
        return True
    to = data.get("reply_to")
    if to and desk is not None:
        try:
            q = desk.recall(r, data.get("chat_id"), to) or {}
        except Exception as e:     # noqa: BLE001 — a ledger that does not answer: not addressed, unless redis is gone
            if _lost_socket(e):
                raise
            q = {}
        return (q.get("sender") or "") in bot_names
    return False


def note_saved_file(r, ev: dict) -> bool:
    """A message's file reached the drive (`media.saved`): its request's record, if it has one, carries the path —
    written to the relay's own hash (desk.FILES), never by rewriting the record the answerer may be editing at the
    same second (the second reader). Like the ledger's other writes, never the reason the relay stops: a refused
    write costs the path, not the run."""
    data = ev.get("data") or {}
    if desk is None or data.get("chat_id") is None or data.get("message_id") is None or not data.get("path"):
        return False
    try:
        if r.cmd("HGET", desk.REQUESTS, desk.field(data["chat_id"], data["message_id"])) is None:
            return False                                     # no request: the bot's own message, or one from before
        desk.add_file(r, data["chat_id"], data["message_id"], data["path"])
        return True
    except Exception as e:                                   # noqa: BLE001 — see the docstring
        if _lost_socket(e):
            raise
        log(f"the record of {data.get('message_id')} did not take its drive path ({e})")
        return False


def note_edit(r, ev: dict) -> dict:
    """The sender edited a message (`message.edited`, DGO-1995): its quote shows the words as they are now (MSGS,
    keeping the time it was sent), and a REQUEST's record does too (desk.EDITS, the relay's own hash). Returns the
    request's record when its words changed, so the answerer is told; {} otherwise. Like the ledger's other writes,
    never the reason the relay stops: a refused write costs the edit, not the run."""
    data = ev.get("data") or {}
    if desk is None or data.get("chat_id") is None or data.get("message_id") is None:
        return {}
    try:
        was = desk.recall(r, data["chat_id"], data["message_id"]) or {}
        before = (desk.load(r, data["chat_id"], data["message_id"]) or {}).get("text") or ""
        desk.remember(r, data, was.get("at") or ev.get("at") or "")
        if desk.add_edit(r, data["chat_id"], data["message_id"], data.get("text") or "", ev.get("at") or ""):
            rec = desk.load(r, data["chat_id"], data["message_id"]) or {}
            return {**rec, "was": before} if rec else {}
    except Exception as e:                                   # noqa: BLE001 — see the docstring
        if _lost_socket(e):
            raise
        log("msg %s: its edit was not recorded (%s)" % (data.get("message_id"), str(e)[:200]))
    return {}


def note_group_message(r, ev: dict, bot_names) -> tuple:
    """The ledger's part of one group message, and NEVER the reason a message is not delivered: redis that
    refuses writes (it is shared, and full is `noeviction`) costs the record, not his message. Returns
    (recorded, mark): whether his message is a request record now, and the mark it should carry — 👀 when new,
    the record's own when a replay or a re-read meets one that has already moved on."""
    if desk is None:
        return False, "👀"
    data = ev.get("data") or {}
    recorded, mark = False, "👀"
    try:
        if is_from_bot(ev, bot_names):
            if data.get("reply_to"):
                desk.add_answer(r, data.get("chat_id"), data.get("reply_to"), data.get("message_id"))
            recorded, mark = False, ""
        elif (data.get("sender") or "").strip():           # a message with no sender is never a request
            if desk.create(r, desk.new_record(data, ev.get("at") or "")):
                recorded, mark = True, "👀"
            else:
                rec = desk.load(r, data.get("chat_id"), data.get("message_id")) or {}
                recorded, mark = True, desk.MARKS.get(rec.get("state"), "👀")
    except Exception as e:                       # noqa: BLE001 — see the docstring: the delivery comes first
        if _lost_socket(e):
            raise                                # the connection itself is gone: reconnect and read this again
        log("msg %s: the ledger did not take it (%s) — delivered without a record"
            % (data.get("message_id"), str(e)[:200]))
    try:
        desk.remember(r, data, ev.get("at") or "")
    except Exception as e:                       # noqa: BLE001 — a quote that will be missing later, nothing more
        if _lost_socket(e):
            raise
        log("msg %s: not remembered for quoting (%s)" % (data.get("message_id"), str(e)[:200]))
    return recorded, mark


def _lost_socket(e: Exception) -> bool:
    """A redis that ANSWERED with a refusal (full, read-only) is the ledger's problem; a connection that is gone
    is everyone's — the loop must reconnect before it hands on anything, or the cursor walks past messages."""
    if isinstance(e, ConnectionError) and str(e).startswith("redis refused"):
        return False
    return isinstance(e, (ConnectionError, OSError))


def sweep(r, session: str, token_path: str, stale_s: float, held=frozenset()) -> tuple:
    """Hand the answerer what is still open — once, when it is idle and there is something. Returns (what it did, for
    the log; whether the session TOOK something — only that proves it alive, DGO-2501). It reads the ledger — and drops
    from it only what «only approved» keeps out; it never writes in the group. A request a desk lane carries (`held`,
    lanes.py) is the lane's: the answerer is not handed it again."""
    if desk is None:
        return "no ledger", False
    t = time.time()
    pruned = desk.prune(r, t)
    recs = [x for x in desk.open_requests(desk.all_records(r), t, stale_s)
            if "%s:%s" % (x.get("chat_id"), x.get("message_id")) not in held]
    if recs and commands is not None:
        # «only approved» (azg-401): a request still open from before the switch was turned on is kept out like a new
        # one — dropped with the reason, never handed over (the second reader). A record made before the desk kept the
        # sender's id has no `sender_id` at all: nobody can say whose it is, so it stays as it was.
        recs = [x for x in recs if "sender_id" not in x
                or not commands.kept_out(r, {"chat_id": x.get("chat_id"), "message_id": x.get("message_id"),
                                             "sender_id": x.get("sender_id"), "out": x.get("out")})]
    if not recs:
        return "nothing open" + (" (%d closed record(s) pruned)" % pruned if pruned else ""), False
    if agent_busy(session, token_path):
        return "%d open, the session is busy" % len(recs), False
    tell_agent(session, desk.sweep_text(recs, t), token_path)
    return "%d open, handed to %s" % (len(recs), session), True


def line_for(ev: dict, quote: dict = None, ledger: bool = False) -> str:
    """The message as the answerer reads it: who, when, its NUMBER, its words, the message it replies to (quoted),
    its file, and — when the ledger holds it — the one desk verb that turns the answer into a record."""
    data = ev.get("data") or {}
    at = str(ev.get("at") or "")
    stamp = at[11:16] if len(at) >= 16 else at              # 2026-11-04T08:22:44Z -> 08:22
    text = (data.get("text") or "").strip().replace("\r", "")
    head = "TG: %s %s UTC" % (data.get("sender"), stamp)
    if data.get("message_id") is not None:
        head += " msg %s" % data.get("message_id")
    body = " ".join(x for x in (text, media_line(data)) if x) or "[הודעה בלי טקסט]"
    lines = [head + " " + body]
    if data.get("reply_to"):
        if quote:
            q_at = str(quote.get("at") or "")
            q_text = " ".join((quote.get("text") or "").split())
            if len(q_text) > 400:
                q_text = q_text[:399] + "…"
            lines.append("↩ msg %s (%s, %s): «%s»%s" % (
                data.get("reply_to"), quote.get("sender") or "?", q_at[11:16] if len(q_at) >= 16 else q_at,
                q_text or "[בלי טקסט]", " [עם קובץ]" if quote.get("media") else ""))
        else:
            lines.append("↩ msg %s (not found: `./dgo telegram chat <group> history all` has it) — "
                         "answer THAT message's subject" % data.get("reply_to"))
    if ledger:
        lines.append("desk: ./dgo telegram desk take %s DGO-… (the item it is carried under), `desk promise` for "
                     "every promise in your answer, `desk done %s --proof …` only when he can see it live — a "
                     "reply is not progress (apps/azaria-group/relay/DESK.md)"
                     % (data.get("message_id"), data.get("message_id")))
    return "\n".join(lines)


def read_state(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def write_state(path: str, eid: str) -> None:
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            fh.write(eid)
        os.replace(path + ".tmp", path)
    except OSError:                        # a read-only state file must not end the listener
        pass


def main(argv) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    # no office's group is written here (azg-203): the office chooses it (azaria-group's screen → run.py passes it)
    ap.add_argument("--chat", default=os.environ.get("TELEGRAM_GROUP") or "", help="the group's title, as the stream spells it")
    ap.add_argument("--chat-id", default="", help="…or its id, when two chats share a title")
    ap.add_argument("--session", default="", help="the agent.v1 session that answers there (SESSION_FILE, once the "
                    "relay renewed it, wins over this)")
    ap.add_argument("--bot-name", action="append", default=[], help="a sender name to skip (repeatable)")
    ap.add_argument("--from", dest="start", default="", help="the stream id to start after (default: now)")
    ap.add_argument("--once", action="store_true", help="one bounded pass over what is already there, then exit")
    ap.add_argument("--no-mark", action="store_true", help="do not put 👀 on a message as it is delivered")
    ap.add_argument("--bot", default=os.environ.get("TELEGRAM_BOT_LABEL", "בוט טלגרם ראשי"),
                    help="the vault's bot whose mark is «seen»")
    ap.add_argument("--sweep", type=float, default=float(os.environ.get("DESK_SWEEP_SECONDS") or "600"),
                    help="seconds between two hand-overs of the open requests (0 = never)")
    ap.add_argument("--stale", type=float, default=float(os.environ.get("DESK_STALE_SECONDS") or "1800"),
                    help="a request untouched this long is handed over again")
    args = ap.parse_args(argv[1:])
    if not (args.chat or args.chat_id):
        # with neither, every chat of the account would be «the group» (in_chat): refused, with what to pass
        log("no group: give --chat <title> or --chat-id <id> — the office chooses its group on azaria-group's screen "
            "(«הגדרה») or `./dgo azaria-group set group.chat_id=…`")
        return 2
    if desk is None:
        log("desk.py is not beside this file: messages are delivered, but no request is recorded and nothing "
            "is swept — run the relay from its whole directory (apps/azaria-group/relay)")
    elif desk._flowpub is None:
        # the relay writes nearly every desk record, so without the publisher the control centre, «כל מקביל» and
        # `dgo telegram flow` hear no request at all — said once here, not per record (DGO-1732)
        log("flowpub.py is not mounted: requests are recorded, but no `desk.request` reaches the office's stream — "
            "mount platform-base/redis/flowpub.py at /opt/dgo/flowpub.py:ro")

    bot_names = set(DEFAULT_BOT_NAMES) | {n.strip() for n in args.bot_name if n.strip()}
    bot_names |= {n.strip() for n in os.environ.get("RELAY_BOT_NAMES", "").split(",") if n.strip()}
    state_file = os.environ.get("STATE_FILE", "/state/last-id")
    token_path = os.environ.get("AGENT_TOKEN_FILE", "/run/agent-token")

    # the stream the group is heard on: the account's (the default), or azaria-group's own where its bot hears the group
    # (run.py sets RELAY_STREAM with `group.source: bot`, azg-201) — the events have the same shape on both
    stream = os.environ.get("RELAY_STREAM") or STREAM
    # heard through the bot, the stream carries the group alone (botsource publishes nothing else, the bot's own echo
    # only the group's): a message is the group's whatever id it carries — one a group that became a supergroup sent
    # under its old id, still unread at the restart, is not skipped (the second reader's second round)
    want_chat, want_id = ("", "") if os.environ.get("RELAY_SOURCE") == "bot" else (args.chat, args.chat_id)
    resume = "" if os.environ.get("RELAY_RESET", "") not in ("", "0", "false") else read_state(state_file)
    cursor = resume or args.start
    if not cursor and not args.once:
        cursor = "$"                       # from now on: the group's past is not replayed into the session

    def env_s(name, default):
        try:
            return float(os.environ.get(name) or default)
        except ValueError:
            return float(default)
    # a replay by hand (--once) never renews the session and never writes the live relay's status
    ans = Answerer(args.session, "" if args.once else os.environ.get("SESSION_FILE", "/state/session"),
                   start_fn=lambda text: start_session(text, token_path),
                   rotate_after=env_s("RELAY_ROTATE_SECONDS", 600), gap=env_s("RELAY_ROTATE_GAP", 1800),
                   silent_after=env_s("RELAY_SILENT_SECONDS", 3600))
    if not ans.session:
        log("no session: give --session, or keep one in SESSION_FILE")
        return 2
    brief_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "BRIEF.md")
    log("watching «%s» on %s from %s -> session %s%s"
        % (args.chat or args.chat_id, stream, cursor or "the stream's start", ans.session,
           " (kept from a renewal; --session %s is not used)" % args.session if ans.kept and args.session
           and args.session != ans.session else ""))

    redis_host, redis_port = os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379"))
    if desk is not None:
        desk.follow_redis(redis_host, redis_port)   # the request's event goes where its record is written
    r = Redis(redis_host, redis_port, os.environ.get("REDIS_PASSWORD", ""))
    forwarded = 0
    ctx = None if args.once else command_context(args, token_path, ans)    # a replay by hand runs no command
    bot_tok = ""                       # read from the vault on the first delivery, kept in memory only
    last_sweep = time.time()           # the first hand-over waits one window: a restart is not a reason to nudge
    # the desk's lanes fill in the same window, before the answerer's sweep; a replay by hand or a desk switched off runs
    # none (DGO-2620)
    workers = desk_lanes(token_path) if args.sweep > 0 and not args.once else None
    if workers is not None:
        log("desk lanes: %s" % ", ".join("%s %s" % p for p in workers.plan))
    stuck = Stuck()                    # a message the door keeps refusing: waits that grow, the group told once
    status = Status(args.chat, args.chat_id, enabled=not args.once)
    mode = os.environ.get("RELAY_MODE") or "all"          # «all» or «addressed» — the screen's switch (run.py)
    bot_username = os.environ.get("RELAY_BOT_USERNAME") or ""
    # `settings_from`: the office's choices drive this run (azaria-group's run.py) — the screen then says they are obeyed
    status.set(session=ans.session, kept=ans.kept, mode=mode, settings_from=os.environ.get("RELAY_SETTINGS_FROM") or "")
    delivered_at = 0.0                 # the last owner's message the door took (Answerer.silent)
    delivered_rec = None               # …and its desk record's key (chat_id, message_id), when it is a request
    replied_at = 0.0                   # the bot's last reply in the group, as the stream shows it
    silent_checked = 0.0
    pending_checked = 0.0
    board_stuck_for = None             # the message the office's board was told is stuck (once per message)
    last_chat_id = args.chat_id        # the group's id as the stream spells it (a relay started with --chat only)
    DOOR_WAIT = 3 * 240 + 30           # the longest tell_agent may hold the loop (three tries of the door's 240 s)
    down_since = 0.0                   # when redis (or the door) stopped answering, for the heartbeat's patience

    def renew(why: str, chat_id) -> bool:
        """A new session for the group (Answerer.renew), the status, and one line to the group. False when the door
        did not start one: the next round tries again."""
        nonlocal bot_tok, delivered_at, delivered_rec, replied_at
        # the door may take its 240 s to start the session, the vault 20 s, and an unconfirmed start a minute more to be
        # found by its brief (session_started_since) — 270 s was short of that (the reader: an unhealthy relay that was fine)
        status.expect(r, 420)
        try:
            old = ans.renew(brief_text(brief_path, ans.session, why, args.chat or chat_id or last_chat_id), why)
        except Exception as e:             # noqa: BLE001 — a renewal that failed waits for the next refusal
            status.back()
            log("the session could not be renewed (%s)" % str(e)[:200])
            # an error reaches the owner's group (apps/dashboard/group-events.json «errors»): plain words only — the
            # door's raw answer and the ids stay in this log and in `./dgo telegram channel status`
            notify("relay-renew-failed", "טלגרם: לא הצלחתי לפתוח שיחה חדשה לסוכן הקבוצה",
                   "סוכן הקבוצה לא מקבל הודעות, והלשכה לא הצליחה לפתוח לו שיחה חדשה. ההודעות מחכות ולא אבדו. "
                   "הפרטים: ./dgo telegram channel status", level="error")
            return False
        status.back()
        log("RENEWED the group's session: %s -> %s (%s)%s" % (old, ans.session, str(why)[:200],
            "" if ans.unproven < 2 else " — the %d-th in a row whose session took nothing" % ans.unproven))
        status.set(session=ans.session, kept=True, renewals=ans.renewals, refusing=None, unproven=ans.unproven,
                   awaiting=None)
        delivered_at = replied_at = 0.0
        delivered_rec = None
        if ans.unproven > 1:
            # the session before this one never took a message either: the door itself refuses — a person must look.
            # The group heard «renewed» once; it is not told again for every new try (each gap doubles)
            notify("relay-renewed", "טלגרם: סוכן הקבוצה מתחלף שוב ושוב בלי שהשיחה החדשה מקבלת הודעות",
                   "%d החלפות ברצף, ואף שיחה חדשה לא קיבלה הודעה — התקלה בדלת עצמה, לא בשיחה. ההודעות מחכות ולא אבדו. "
                   "הפרטים: ./dgo telegram channel status" % ans.unproven, level="error")
            return True
        notify("relay-renewed", "טלגרם: סוכן הקבוצה עבר לשיחה חדשה",
               "%s -> %s. הסיבה: %s" % (old, ans.session, str(why)[:300]), level="info")
        if not args.no_mark:
            try:
                if not bot_tok:
                    bot_tok = bot_token(args.bot)
                if not tell_group(bot_tok, chat_id or last_chat_id, renewed_text()):
                    log("the group was not told of the renewal (no bot token, no group id, or Telegram refused)")
            except Exception as e2:        # noqa: BLE001 — the line is a courtesy
                why2 = str(e2).replace(bot_tok, "***") if bot_tok else str(e2)
                log("the group was not told of the renewal (%s)" % why2[:160])
        return True

    def silent_now() -> bool:
        """The last request delivered is still open and nobody answered it (desk) — a «תודה», members talking, or an
        answer without --for are not a silent session (the second reader, DGO-2501)."""
        if desk is None or delivered_rec is None:
            return False
        try:
            rec = desk.load(r, delivered_rec[0], delivered_rec[1])
        except Exception as e:             # noqa: BLE001 — a ledger that does not answer decides nothing
            if _lost_socket(e):
                raise
            return False
        return bool(rec) and (rec.get("state") or "") in desk.OPEN and not rec.get("answers")

    while True:
        if STOP.is_set():
            log("stopping between messages (asked to); the cursor stays at %s" % cursor)
            return 0
        try:
            if not r.sock:
                r.connect()
            if not args.once:
                status.write(r)
            down_since = 0.0                     # redis answered: an outage, if there was one, is over
            if cursor == "$":
                # «from now on» as an id: a first delivery that fails must be read again after the reconnect,
                # and XREAD from "$" would skip it and everything sent during the outage
                last = r.cmd("XREVRANGE", stream, "+", "-", "COUNT", 1) or []
                cursor = last[0][0] if last else "0-0"
                log("from now on = after %s" % cursor)
            if args.sweep > 0 and not args.once and time.time() - last_sweep >= args.sweep:
                last_sweep = time.time()
                try:
                    status.set(desk=desk_counts(r, last_sweep, args.stale))
                except Exception as e:           # noqa: BLE001 — the counts are the status's, never the loop's end
                    if _lost_socket(e):
                        raise
                held = frozenset()
                if workers is not None:
                    try:                         # pressure is said in the group, and the lanes go on (the owner)
                        told = tell_pressure(r, pressure(), lambda text: tell_group(
                            bot_token(args.bot), args.chat_id or last_chat_id, text), time.time(),
                            quiet=shabbat_quiet())
                        if told:
                            log("pressure said in the group: " + ", ".join(told))
                    except Exception as e:       # noqa: BLE001 — a report that failed never stops the window
                        if _lost_socket(e):
                            raise
                        log("pressure: not said (%s)" % str(e)[:160])
                    try:                         # the lanes first: the work, not a nudge to decide about it (DGO-2620)
                        status.expect(r, DOOR_WAIT)
                        # only what the sweep would hand on: «only approved» keeps a stranger's request from a lane
                        # as from the answerer (the second reader) — a finished record is simply absent (lane freed)
                        mine = [x for x in desk.all_records(r) if x.get("state") in desk.OPEN]
                        if commands is not None:
                            mine = [x for x in mine if "sender_id" not in x or not commands.kept_out(
                                r, {"chat_id": x.get("chat_id"), "message_id": x.get("message_id"),
                                    "sender_id": x.get("sender_id"), "out": x.get("out")})]
                        said = workers.tick(r, mine, args.chat or args.chat_id or "the group", desk.OPEN,
                                            desk.parse_at)
                        status.back()
                        if said:
                            log(said)
                        held = workers.keys_held(r)
                        status.set(lanes=workers.last)
                    except Exception as e:       # noqa: BLE001 — a lane that failed waits for the next window
                        status.back()
                        if _lost_socket(e):
                            raise
                        log("lanes: not filled (%s)" % str(e)[:200])
                try:
                    status.expect(r, DOOR_WAIT)
                    said, handed = sweep(r, ans.session, token_path, args.stale, held)
                    status.back()
                    log("sweep: " + said)
                    if handed:
                        ans.ok()                 # only a session that TOOK something is alive (the second reader)
                        if ans.session.startswith("pending-") and ans.adopt(session_id_of(ans.session, token_path)):
                            log("the promised session started: it is %s (kept)" % ans.session)
                        status.set(unproven=0, session=ans.session)
                except Exception as e:           # noqa: BLE001 — a failed sweep waits for the next window
                    status.back()
                    if _lost_socket(e) and not str(e).startswith("the agent door"):
                        raise
                    log("sweep: not handed over (%s)" % str(e)[:200])
                    # a session that refuses the sweep the way a new one cures is renewed here too: with nothing
                    # new in the group, the sweep is the only thing that would ever notice it
                    if ans.refused(str(e)):
                        renew("the sweep was refused for %d min: %s"
                              % ((time.time() - (ans.dead_since or time.time())) // 60, str(e)[:160]), last_chat_id)
            # silent: a session that took the owner's request and went idle without a word is renewed (Answerer). The
            # door is asked only when that has lasted, and at most every 5 minutes.
            now = time.time()
            if not args.once and ans.session.startswith("pending-") and now - pending_checked >= 300:
                pending_checked = now            # a promise kept from a renewal: learn the session it became
                if ans.adopt(session_id_of(ans.session, token_path)):
                    log("the promised session started: it is %s (kept)" % ans.session)
                    status.set(session=ans.session)
                else:
                    # one whose start ended «may have been delivered» never becomes a session by itself (DGO-2613: kept
                    # four hours, every message to it lost): the session its start opened carries its brief — that is
                    # it; with none, it is a dead session like any other, and renewed by the same rule
                    lost = promise_lost(ans.session, token_path)
                    found = session_started_since(ans.renewed_at, token_path, tries=1, marker=ans.marker) if lost else ""
                    promised = ans.session
                    if ans.adopt(found):
                        log("the promised session %s did not confirm its start («%s»); the session that carries its "
                            "brief is %s (kept)" % (promised, lost, ans.session))
                        status.set(session=ans.session)
                    elif lost and ans.refused("no-session: the promise's start ended «%s» and no session carries "
                                              "its brief" % lost):
                        renew("the promised session %s never started: its start ended «%s» and no session carries "
                              "its brief" % (promised, lost), last_chat_id)
            if (not args.once and ans.silent_after and delivered_at > replied_at
                    and now - delivered_at >= ans.silent_after and now - silent_checked >= 300):
                silent_checked = now
                waits = silent_now()
                if not waits:
                    status.set(awaiting=None)    # answered, closed or not a request: nothing waits on the session
                try:
                    idle = waits and not agent_busy(ans.session, token_path)
                except ConnectionError as e:     # the door no longer has the session: a refusal like any other
                    if _lost_socket(e) and not str(e).startswith("the agent door"):
                        raise
                    idle = False
                    if ans.refused(str(e)):
                        renew("the session is gone: %s" % str(e)[:160], last_chat_id)
                if idle and ans.silent(delivered_at, replied_at, idle=True):
                    renew("the owner's request went in %d min ago, it is still open and unanswered, the session is "
                          "idle" % ((now - delivered_at) // 60), last_chat_id)
            if args.once and not cursor:
                page = r.cmd("XREVRANGE", stream, "+", "-", "COUNT", 20) or []
                if not page:
                    log("nothing on the stream yet")
                    return 0
                cursor = page[-1][0]        # the oldest of the page; read forward from it
                got = [[stream, r.cmd("XRANGE", stream, cursor, "+", "COUNT", 200) or []]]
            else:
                got = r.cmd("XREAD", "BLOCK", BLOCK_MS, "STREAMS", stream, cursor)
            if not got:
                if args.once:
                    log("once: nothing new")
                    return 0
                continue
            for _stream, entries in got:
                for eid, flat in entries:
                    if STOP.is_set():
                        break                   # the next message waits for the next run (the cursor is before it)
                    fields = dict(zip(flat[0::2], flat[1::2]))
                    raw = fields.get("data") or ""
                    try:
                        data = json.loads(raw) if raw else {}
                    except ValueError:
                        data = {}
                    if not isinstance(data, dict):
                        data = {}
                    ev = {"id": eid, "type": fields.get("type") or "", "at": fields.get("at") or "",
                          "app": fields.get("app") or "telegram", "data": data}
                    if ev["type"] == "media.saved" and in_chat(ev, want_chat, want_id):
                        note_saved_file(r, ev)                  # the record carries the drive path (DGO-1805)
                        cursor = eid
                        write_state(state_file, eid)
                        continue
                    if ev["type"] == "message.edited" and in_chat(ev, want_chat, want_id):
                        rec = note_edit(r, ev)                  # the record shows his words as they are now (DGO-1995)
                        if rec.get("routed"):
                            # its own session carries it (route.py): the answerer never had it, so it is not told
                            log("msg %s: an edit of a routed message (%s) — recorded, not handed on"
                                % (rec.get("message_id"), rec.get("routed")))
                        elif rec:
                            line = ("✏ msg %s: %s edited a request (%s) — now: «%s» · it was: «%s»"
                                    % (rec.get("message_id"), rec.get("sender") or "", rec.get("state") or "",
                                       (rec.get("text") or "")[:400], (rec.get("was") or "")[:200]))
                            try:
                                # the door may hold the loop as long as a delivery does: said beforehand, as a delivery
                                # says it (the heartbeat would call a relay waiting on the door a stopped one — the
                                # reader); inside the try, so a lost socket here still ends in back()
                                status.expect(r, DOOR_WAIT)
                                tell_agent(ans.session, line, token_path)
                            except Exception as e:      # noqa: BLE001 — the record already shows the edit
                                log("msg %s: its edit was recorded, not delivered (%s)"
                                    % (rec.get("message_id"), str(e)[:200]))
                            finally:
                                status.back()
                        cursor = eid
                        write_state(state_file, eid)
                        continue
                    if ev["type"] == "message.new" and in_chat(ev, want_chat, want_id) and data.get("chat_id"):
                        if str(data.get("chat_id")) != str(status.doc.get("chat_id") or ""):
                            status.set(chat_id=str(data.get("chat_id")))    # a relay started with --chat learns it
                        last_chat_id = data.get("chat_id")
                    if not wanted(ev, want_chat, want_id, bot_names):
                        if ev["type"] == "message.new" and in_chat(ev, want_chat, want_id):
                            note_group_message(r, ev, bot_names)        # the bot's own: remembered, never delivered
                            if is_from_bot(ev, bot_names) and data.get("reply_to"):
                                replied_at = time.time()                # the answerer spoke (say-group --for N)
                                status.set(last_reply={"msg": data.get("message_id"), "to": data.get("reply_to"),
                                                       "at": ev["at"]})
                                if str((status.doc.get("awaiting") or {}).get("msg")) == str(data.get("reply_to")):
                                    status.set(awaiting=None)           # the request that waited got its answer
                        cursor = eid
                        write_state(state_file, eid)
                        continue
                    is_command = commands is not None and bool(commands.parse(data))   # his «משימה», «מצב», «קדימה»…
                    # …and «@<provider> …», said to a model the office has connected (route.py) — asked only here: it
                    # may read the door's catalog, and a replay by hand (no ctx) runs no route
                    if (mode == "addressed" and not is_command and not (ctx is not None and commands.routed(data, ctx))
                            and not addressed(r, ev, bot_names, bot_username)):
                        # not said to her: remembered for the feed and for quotes — never a request on the desk (the
                        # sweep would hand it on after all), never handed on
                        if desk is not None:
                            try:
                                desk.remember(r, data, ev.get("at") or "")
                            except Exception as e:      # noqa: BLE001 — a quote missing later, nothing more
                                if _lost_socket(e):
                                    raise
                        cursor = eid
                        write_state(state_file, eid)
                        continue
                    status.set(last_in={"id": eid, "msg": data.get("message_id"), "at": ev["at"]})
                    recorded, mark = note_group_message(r, ev, bot_names)
                    line = line_for(ev, quote_of(r, data), ledger=recorded and mark in ("👀", "✍"))
                    cmd = None
                    if ctx is not None:
                        try:
                            cmd = commands.take(r, ev, line, ctx)
                        except Exception as e:     # noqa: BLE001 — a command that breaks is the answerer's message
                            if _lost_socket(e):
                                raise
                            log("msg %s: the command failed (%s) — handed to the answerer as it is"
                                % (data.get("message_id"), str(e)[:200]))
                    elif commands is not None:
                        # a replay by hand runs no command — «only approved» holds in it all the same (kept_out raises
                        # only a lost socket: the loop reconnects and reads this message again — the second reader)
                        cmd = commands.kept_out(r, data)
                    kept = bool(cmd and cmd.get("kept_out"))      # «only approved» kept it from the answerer
                    if cmd:
                        # a kept-out message never keeps the 👀 «taken» — with no ledger it gets no mark at all (the reader)
                        mark = cmd.get("mark", "") if kept else (cmd.get("mark") or mark)
                        if cmd.get("note"):
                            line += "\n" + cmd["note"]
                    delivers = not cmd or cmd.get("deliver", True)
                    try:
                        if delivers:
                            status.expect(r, DOOR_WAIT)     # the door may hold this call for minutes
                            tell_agent(ans.session, line, token_path)
                            status.back()
                    except ConnectionError as e:
                        # the cursor stays BEFORE this message: the retry after the reconnect reads it again —
                        # after a wait that grows, and the group is told once when it lasts (Stuck, DGO-2049)
                        wait, due = stuck.failed(eid, str(e))
                        log("%s NOT delivered (%s); it is read again in %ds" % (eid, e, wait))
                        status.set(refusing={"id": eid, "msg": data.get("message_id"), "rounds": stuck.rounds,
                                             "since": iso(stuck.since), "why": " ".join(str(e).split())[:200]})
                        if not args.once and ans.refused(str(e)):
                            # a refusal a new session cures, for long enough: renew it and hand this message on now
                            if renew("msg %s refused for %d min: %s"
                                     % (data.get("message_id"), (time.time() - (ans.dead_since or time.time())) // 60,
                                        str(e)[:160]), data.get("chat_id")):
                                stuck.delivered(eid)
                                status.expect(r, 30)
                                e.wait = 1
                                raise
                        if due and not args.once and board_stuck_for != eid:
                            # the office's board knows whatever the group could be told — with --no-mark, without
                            # a bot token, or when Telegram refuses, it is the only one that does (the second reader)
                            board_stuck_for = eid
                            notify("relay-stuck", "טלגרם: סוכן הקבוצה לא מקבל הודעות",
                                   "הודעה %s מחכה מאז %s; הדלת עונה: %s"
                                   % (data.get("message_id"), iso(stuck.refused_since or 0),
                                      " ".join(str(e).split())[:300]))
                        if due and ans.unproven and not args.once:
                            # the group already heard «renewed» for this outage; a session that took nothing since is
                            # the door's fault, said on the board (renew, error) — not a new line every 10 minutes
                            stuck.told_now()
                        elif due and not args.once and not args.no_mark:
                            try:
                                if not bot_tok:
                                    bot_tok = bot_token(args.bot)
                                if tell_stuck(bot_tok, data.get("chat_id"), stuck.refused_since):
                                    stuck.told_now()
                                    log("%s: the group was told once that its agent cannot take messages" % eid)
                                else:
                                    log("%s: the group could not be told (no bot token, or Telegram refused); "
                                        "the next round tries again" % eid)
                            except Exception as e2:     # noqa: BLE001 — the line is a courtesy; the retry goes on
                                why = str(e2)
                                if bot_tok:
                                    why = why.replace(bot_tok, "***")
                                log("%s: the group could not be told (%s); the next round tries again" % (eid, why[:160]))
                        status.expect(r, wait + 30)             # the pause below writes nothing: said first
                        e.wait = wait
                        raise
                    stuck.delivered(eid)
                    if delivers:
                        ans.ok()                    # the session TOOK it: alive, and a renewal before it is proven
                        delivered_at = time.time()
                        delivered_rec = (data.get("chat_id"), data.get("message_id")) if recorded else None
                        if recorded:            # a request now waits on the session (channel status grades it)
                            status.set(awaiting={"msg": data.get("message_id"), "since": iso(delivered_at)})
                        if ans.session.startswith("pending-") and ans.adopt(session_id_of(ans.session, token_path)):
                            log("the promised session started: it is %s (kept)" % ans.session)
                    # a message kept out is not «the last delivered» — the status says what reached the session
                    status.set(**({} if kept else {"last_delivered": {"id": eid, "msg": data.get("message_id"),
                                                                      "at": iso(time.time())}}),
                               refusing=None, session=ans.session, unproven=ans.unproven)
                    cursor = eid
                    forwarded += 0 if kept else 1
                    write_state(state_file, eid)
                    log("%s %s msg %s «%s»%s (%d chars) -> %s"
                        % (eid, "delivered" if delivers else
                           "kept out (not one of the people the office approved):" if kept else
                           "a command, handed over by its own thread:", data.get("message_id"), data.get("sender"),
                           " ↩ msg %s" % data.get("reply_to") if data.get("reply_to") else "", len(line), ans.session))
                    if not args.no_mark and mark:
                        try:
                            if not bot_tok:
                                bot_tok = bot_token(args.bot)
                            mark_received(bot_tok, data.get("chat_id"), data.get("message_id"), mark)
                        except Exception as e:          # a mark is a courtesy; the delivery already happened
                            why = str(e)
                            if bot_tok:                 # an empty token would put *** between every character
                                why = why.replace(bot_tok, "***")
                            log("msg %s not marked (%s)" % (data.get("message_id"), why[:160]))
                    if args.once:
                        log("once: %d forwarded" % forwarded)
                        return 0
        except (ConnectionError, OSError) as e:
            wait = getattr(e, "wait", 5)
            log("redis or the door went away (%s); retrying in %ds" % (e, wait))
            r.close()
            down_since = down_since or time.time()
            if not args.once and time.time() - down_since < OUTAGE_BEAT_S:
                # a relay waiting out an outage is not a relay that stopped (Status's own rule) — for a while: one that
                # can never reach redis (a wrong password, a name that does not resolve) turns unhealthy and is
                # reported, never healthy forever (the reader's second look)
                beat(time.time() + wait + BEAT_S)
            time.sleep(wait)
            if args.once:
                return 3


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except KeyboardInterrupt:
        sys.exit(0)
