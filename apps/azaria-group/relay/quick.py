#!/usr/bin/env python3
"""quick — a «@<model>» message's reply opens with the model's own first words, asked through Azaria's app (DGO-2758,
DGO-3143).

WHY. The owner, msg 2651 (2026-11-30): «גם פה אני רוצה אות ראשונה בתוך פחות מ 1s»; msg 2670: «התכוונתי לאות ראשונה
מהמודל לא כל המעטפת הזאת»; msg 2697: «וגם תמיד להתחיל בכמה מילים הסבר … שירגיש טבעי ולא יתן לבן אדם לחכות יותר מידי».
Through Azaria's harness the model's first letter reached his phone 2.24 s after his message (the median, measured that
evening): a session was opened, its turn prepared (0.3–0.5 s on the HP at load 15–26), DeepSeek read Azaria's 17k-token
context (0.66–1.0 s to its first letter, measured 21:35Z) and the relay waited for 80 characters before it showed a step
that might still call a tool. Measured from the HP at 21:52Z with a short brief on an open connection: the model's first
letter 0.50–0.78 s after the request; a Bot API call on an open connection 0.08 s, on a fresh one 0.22–0.36 s; a
connection to either is still answered after 45 s idle.

WHAT IT DOES. The model is asked, streamed, for the OPENING of its reply: a few Hebrew words that answer him at once or
say what comes next. route.py sends them as his first reply the moment a sentence of them exists; then Azaria's session
— the same model, with the office's tools — does the work, and each answer is a message of its own below them (msg
3844: nothing in the group is rewritten). Anything that fails here is the route as it was.

ONLY THROUGH AZARIA'S APP (DGO-3143 — the owner, msg 3844: «שעזריה בקבוצה מדבר רק עם עזריה ולא עם הספק … יישום עזריה
כבר נותן (או צריך לתת) שכבה אחידה לכל הספקים שלו ושזה לא ישנה באיזה ספק ישתמשו»). Until then the relay asked DeepSeek
ITSELF here — a key it leased from the vault in its own name, its own line to api.deepseek.com — for the opening, for the
probe of a provider that refused (dropped.py) and for the balance (balance.py): a second way to one provider, beside the
app. All three are the agent door's now (azaria adapter opening.mjs: GET/POST /v1/opening, GET /v1/opening/balance),
on the routes' own door and token (relay_group.route_door): which providers open there, their keys, the lines to them
and their warmth are the app's. The relay holds no key and names no provider's host. A provider the door opens nothing
for (the Claude app, whose session's own words are its first) is asked nothing here: its route waits for its session's
words, the same way as every route after its opening.

The lines to the door and to Telegram are kept open and renewed before they go idle (`warm`, on a thread of its own);
the door's read in `warm` keeps its own lines to the providers warm, so neither a key nor a TLS handshake is on the way
to the first letter.

Environment: AGENT_URL (the door; without it there is no quick stage) · QUICK_FIRST_SECONDS (6: no first word by then
and the route goes on as before) · QUICK_MAX_TOKENS (160: an opening, not the answer) · TELEGRAM_BOT_API (another Bot
API than Telegram's own: the opening then goes the bot's own way)
"""
import base64
import http.client
import json
import os
import ssl
import threading
import time
import urllib.parse

try:                   # a provider that refuses the office leaves the group's route (dropped.py, DGO-3119); without the
    import dropped     # file a refusal is the route's failure, as before
except ImportError:
    dropped = None
try:
    import language    # the office's language, and the language a reply is written in (DGO-3486, msg 4834)
except ImportError:
    language = None


def _num(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:            # a typo in the environment never stops the relay
        return default


TELEGRAM = "api.telegram.org"
OPENING = "/v1/opening"          # the agent door's (azaria adapter opening.mjs, DGO-3143)
FIRST_S = _num("QUICK_FIRST_SECONDS", 6)
#: the machine's load for each of its cores past which no opening is asked. It was 15: at 95–116 on the HP's six cores 7 of
#: 7 openings came to no word in FIRST_S, asked of the app's own door. Asked of `claude-code-first` (a processor weight of its
#: own) 12 of 12 came in 1.4–2.5 s at 88–108, so 15 would refuse what now works (DGO-2907, 2026-12-29). 0 = always asked
MAX_LOAD = _num("QUICK_MAX_LOAD", 25)
READ_S = 30                      # once it writes, a pause this long ends the stream
MAX_TOKENS = int(_num("QUICK_MAX_TOKENS", 160))
IDLE_S = 40                      # a kept connection idle longer is never used (one survived 45 s, measured)
DOOR_IDLE_S = 4                  # … to the door: its server (Node) closes a kept-alive connection idle 5 s
REFRESH_S = 25                   # … and one idle this long is renewed by the next warm (route.Acker: every WARM_S)
STALE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError,
         http.client.RemoteDisconnected, http.client.CannotSendRequest)


class NotSent(ConnectionError):
    """Nothing reached the host: another way may send it without sending it twice."""


def log(msg: str) -> None:
    print("[quick] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def brief(name: str, pick: dict, sender: str, attached: str = "", said: str = "") -> str:
    """The model's system prompt for the opening: who chose it, where its words go, and what comes after them. Nothing
    in it that the opening could take for his words (the owner, msg 3130: «הקונטקסט שם על זה יותר מידי דגש», DGO-2856):
      * no group's name: in «הלשכה של דוגמה» the opening greeted ED «היי דוגמה» (msgs 42, 44; DGO-2845), and «never call
        him by it» still did in 2 of 12 (DeepSeek, 2026-12-05) — the opening needs no group to say one sentence;
      * a picture only when one is given with the words (`attached`): told of files on every message, even «never
        mention one» opened a plain «היי» with «אם צירפת קובץ» in 1 of 6.
    The opening is in the office's language, or in the language the person wrote in when that is another (DGO-3486,
    msg 4834) — `said` is his own words; without them the office's own language stands."""
    in_lang = language.reply_name(said) if language is not None else "Hebrew"
    return (
        "You are %s/%s. %s chose you for this one message by starting it with «@%s» in the Telegram group of the "
        "business's digital office. Your words appear in the group as his reply while you write them.\n"
        "Write only the OPENING of your reply, in %s: one or two short, natural sentences — the answer itself when "
        "it is that short, else what you are about to do or check. No greeting line, no preamble, no promise of a time. "
        "They stand by themselves, and he may see nothing under them for a while: whole sentences, never one that ends "
        "in a colon, and never a verdict on what you have not checked yet. "
        "Then stop: right after these words you carry on in the same reply as the office's agent, with its tools, and "
        "do the work." % (pick["provider"], pick["model"], sender or "The sender", name, in_lang)
        + (" The picture he sent is in his message and you see it: answer HIM from what it shows — never that a picture "
           "came, or that you will open, read or look at it." if attached else ""))


#: the providers whose opening is given the picture itself («קלוד קוד»'s opening.mjs takes `image`). DeepSeek's sees none:
#: a photo sent to it gets no opening, as before (the owner, msg 3479)
SEES = ("claude",)
PICTURE_MAX = 3 << 20            # bytes; a photo of Telegram's is under 0.5 MB
PICTURE_S = 5.0                  # not here by then: no opening, and the session sees it as it always did


def picture(chat, msg, token):
    """His photo as the opening takes it ({type, data}), or None. `token()`: the bot's, the one already held. The session
    is given the same bytes, never fetched twice (relay_group.recent_picture)."""
    import relay_group
    got = []

    def read() -> None:
        until = time.monotonic() + PICTURE_S
        try:
            while True:                  # the message is on the stream a moment before its file is kept (botsource)
                pic = relay_group.recent_picture(str(chat), str(msg), lambda c, m: relay_group.fetch_picture(c, m, token()))
                if pic or time.monotonic() > until:
                    break
                time.sleep(0.2)
            got.append(pic)
        except Exception as e:  # noqa: BLE001 — the session still gets it, or its command
            log("msg %s: its picture did not come for its opening (%s)" % (msg, type(e).__name__))
    try:
        t = threading.Thread(target=read, daemon=True, name="opening-picture")
        t.start()
    except RuntimeError:                 # no thread to be had: the route goes on without an opening
        return None
    t.join(PICTURE_S)
    if not got or not got[0] or len(got[0][0]) > PICTURE_MAX:
        return None
    return {"type": got[0][1], "data": base64.b64encode(got[0][0]).decode("ascii")}


def door_of() -> tuple:
    """(base url, token(), forget()) of the door the group's routes ask (relay_group.route_door), with its own token."""
    import relay_group
    url, service = relay_group.route_door()
    tp = os.environ.get("AGENT_TOKEN_FILE", "")
    return url, (lambda: relay_group.agent_token(tp, service)), (lambda: relay_group.forget_token(service))


def saturated() -> bool:
    """The machine is too loaded for an opening to come in time: the session opens itself, at once."""
    try:
        return 0 < MAX_LOAD < os.getloadavg()[0] / (os.cpu_count() or 1)
    except (OSError, AttributeError):    # a system that does not say its load
        return False


class Pool:
    """Open connections to one host, kept for the next call: one per call at a time, returned when its answer was read
    to the end, never used once idle `idle` seconds, renewed by `warm` once idle REFRESH_S."""

    def __init__(self, host: str, connect=None, clock=time.time, tls: bool = True, idle: float = IDLE_S):
        self.host, self.clock, self.idle = host, clock, idle
        kind = http.client.HTTPSConnection if tls else http.client.HTTPConnection
        self.connect = connect or (lambda: kind(host, timeout=FIRST_S))
        self.free, self.lock = [], threading.Lock()

    def take(self):
        with self.lock:
            while self.free:
                conn, at = self.free.pop()
                if self.clock() - at < self.idle:
                    return conn
                conn.close()
        return self.connect()

    def give(self, conn) -> None:
        with self.lock:
            self.free.append((conn, self.clock()))

    def warm(self) -> None:
        """A connection with its handshake done, ready for the next call (the ones idle REFRESH_S closed)."""
        with self.lock:
            keep = [(c, at) for c, at in self.free if self.clock() - at < min(REFRESH_S, self.idle)]
            for c, at in self.free:
                if all(c is not k for k, _ in keep):
                    c.close()
            self.free = keep
            if keep:
                return
        conn = self.connect()
        conn.connect()
        self.give(conn)

    def request(self, method: str, path: str, body: bytes, headers: dict, resend: bool = True):
        """(the connection, its response). A connection the host had closed is replaced once — after the request was
        written only when `resend` (a model's question may be asked twice; a message must never be sent twice). Raises
        NotSent when nothing reached the host; the request's own words (a token) are never in what it raises."""
        for attempt in (1, 2):
            conn = self.take()
            try:
                conn.request(method, path, body=body, headers=headers)
            except STALE:
                conn.close()
                if attempt == 2:
                    raise NotSent("the connection to %s was closed" % self.host)
                continue
            except (ValueError, http.client.InvalidURL) as e:
                conn.close()
                raise NotSent("the request to %s could not be written (%s)" % (self.host, type(e).__name__))
            except OSError as e:
                conn.close()
                raise NotSent("%s did not answer (%s)" % (self.host, type(e).__name__))
            try:
                return conn, conn.getresponse()
            except STALE:
                conn.close()
                if attempt == 2 or not resend:
                    raise
            except Exception:
                conn.close()
                raise


class Quick:
    """The relay's open lines: to the agent door's opening (opening.mjs) and to Telegram."""

    def __init__(self, door=None, pool=None, clock=time.time):
        self.door, self.clock = door or door_of(), clock
        u = urllib.parse.urlsplit(self.door[0])
        self.host, self.root, tls = u.netloc, u.path.rstrip("/"), u.scheme == "https"
        made = pool or (lambda h: Pool(h, tls=tls, idle=DOOR_IDLE_S) if h == self.host else Pool(h))
        self.pools = {h: made(h) for h in (self.host, TELEGRAM)}
        self.opens, self.balances = None, set()      # what the door opens, and reads the balance of (warm); None: unread
        self.warming = None
        self.unreached = {}            # host -> its last error while it is not reached: said once an outage
        api = (os.environ.get("TELEGRAM_BOT_API") or "https://api.telegram.org").rstrip("/")
        self.own_telegram = api == "https://" + TELEGRAM     # another Bot API: the first words go the bot's own way

    def can(self, provider: str) -> bool:
        """The door opens this provider's first words, as it last said (warm): never a call on the way to them."""
        return provider in (self.opens or ())

    def can_balance(self, provider: str) -> bool:
        return provider in self.balances

    def _ask(self, method: str, path: str, body=None, accept: str = "application/json", resend: bool = True):
        """(the connection, its response) of one call of the door, with its token; a 401 renews that token for the next
        call (relay_group.forget_token) — what the status means is the caller's to say."""
        headers = {"authorization": "Bearer " + self.door[1](), "accept": accept}
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        if data is not None:
            headers["content-type"] = "application/json; charset=utf-8"
        conn, resp = self.pools[self.host].request(method, self.root + path, data, headers, resend=resend)
        if resp.status == 401:
            self.door[2]()
        return conn, resp

    def _json(self, method: str, path: str, body=None) -> tuple:
        """One call of the door, read whole → (its HTTP status, its JSON answer; {} when it is not JSON); a line read to
        its end goes back to the pool."""
        conn, resp = self._ask(method, path, body)
        read = False
        try:
            raw = resp.read().decode("utf-8", "replace")
            read = True
        finally:
            if read and resp.isclosed() and not resp.will_close:
                self.pools[self.host].give(conn)
            else:
                conn.close()
        try:
            doc = json.loads(raw or "{}")
        except ValueError:
            doc = {}
        return resp.status, (doc if isinstance(doc, dict) else {})

    def opened(self) -> None:
        """What the door opens and reads the balance of, read again — its read keeps its lines to them warm."""
        status, doc = self._json("GET", OPENING)
        if status != 200:
            raise ConnectionError("HTTP %s %s" % (status, " ".join(str(doc.get("error") or "").split())[:120]))
        self.opens = {str(p) for p in doc.get("providers") or []}
        self.balances = {str(p) for p in doc.get("balances") or []}

    def warm(self) -> None:
        """The door's list read again and the line to Telegram opened ahead, while nothing waits on them."""
        for host, step in ((self.host, self.opened), (TELEGRAM, self.pools[TELEGRAM].warm)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                # once an outage (DGO-3095 step 9): every quiet moment said it again — 7,700 lines a host in the 32
                # hours the office had no outside DNS (2026-12-08/09), the relay's own lines lost among them; an error
                # whose kind alternates is the same outage (the second reader)
                if host not in self.unreached:
                    log("%s was not reached ahead (%s)" % (host, type(e).__name__))
                self.unreached[host] = type(e).__name__
            else:
                if self.unreached.pop(host, None) is not None:
                    log("%s is reached again" % host)

    def warm_soon(self) -> None:
        """warm() on a thread of its own, one at a time: the reader that calls it never waits on the door or a host."""
        if self.warming is not None and self.warming.is_alive():
            return
        # Not a daemon: the interpreter waits for a warm in progress before it tears itself down — each of its I/O is
        # bounded (FIRST_S a socket operation, the vault's token 20 s, DNS by the resolver). A daemon thread still
        # inside the TLS line to Telegram when the process ended crashed the interpreter at shutdown («Segmentation
        # fault» after «OK») — test_route_ack.py did 15 runs of 48 on the loaded Dell, and v0.4.3's sixth candidate
        # went red on it (G72, DGO-3520).
        self.warming = threading.Thread(target=self.warm, daemon=False, name="quick-warm")
        self.warming.start()

    def stream(self, pick: dict, system: str, text: str, image: dict = None):
        """The model's words as it writes them (each a piece of text), through the door; `image` (picture()) is what it
        sees beside the words. Raises on a refusal, on no word
        in FIRST_S, and on a pause of READ_S once it writes."""
        began = self.clock()
        conn, resp = self._ask("POST", OPENING, {"provider": pick["provider"], "model": pick["model"], "system": system,
                                                 "text": text, "max_tokens": MAX_TOKENS,
                                                 **({"image": image} if image else {})}, accept="text/event-stream")
        ended, wrote = False, False
        try:
            if resp.status != 200:
                try:
                    got = json.loads(resp.read().decode("utf-8", "replace") or "{}")
                except ValueError:
                    got = {}
                got = got if isinstance(got, dict) else {}
                said = " ".join(str(got.get("error") or "").split())[:200]
                if got.get("code") == "no-opening" and self.opens is not None:
                    self.opens.discard(pick["provider"])      # the door said so: its next list (warm) says it again
                elif got.get("code") == "provider" and got.get("status") == 402 and dropped is not None:
                    # 402: the provider leaves the group's route (DGO-3119); a 401 is the door's key to lease afresh
                    dropped.drop(pick["provider"], 402, said, pick.get("model") or "", log=log)
                raise ConnectionError("HTTP %s %s" % (got.get("status") or resp.status, said))
            if dropped is not None:              # it answers: back on the route if it was off (DGO-3119)
                dropped.back(pick["provider"], log=log, how="answered its first words")
            for kind, ev in sse(resp):
                if kind == "error":
                    raise ConnectionError("the model stopped: %s" % str(ev.get("message") or "")[:200])
                if kind == "delta" and ev.get("text"):
                    if not wrote:
                        wrote = True
                        if getattr(conn, "sock", None) is not None:
                            conn.sock.settimeout(READ_S)
                    yield ev["text"]
                elif not wrote and self.clock() - began > FIRST_S:     # pings while it waits in a queue
                    raise TimeoutError("no word in %g s" % FIRST_S)
            ended = True
        finally:
            if ended and resp.isclosed() and not resp.will_close:
                if getattr(conn, "sock", None) is not None:
                    conn.sock.settimeout(FIRST_S)
                self.pools[self.host].give(conn)           # read to its end: open for the next one
            else:
                conn.close()

    def probe(self, provider: str, model: str) -> tuple:
        """One token asked of the provider through the door (dropped.tick, DGO-3119) → (its HTTP status, its words when
        it refused). A 401 is asked once more: the door leases its key afresh after one, and a key rotated in the vault
        since its lease is not the provider refusing the office. Raises when the door could not ask (no key, no line, no
        answer in time): that is no word from the provider."""
        for attempt in (1, 2):
            conn, resp = self._ask("POST", OPENING, {"provider": provider, "model": model, "text": ".", "max_tokens": 1},
                                   accept="text/event-stream")
            try:
                # 200 is the provider answering: its token is not waited for (a slow one would time the read out, and
                # the provider would stay off the route though it answered — the second reader)
                raw = "" if resp.status == 200 else resp.read().decode("utf-8", "replace")
            finally:
                conn.close()                                     # a probe's line is never kept for a message
            if resp.status == 200:
                return 200, ""
            try:
                got = json.loads(raw or "{}")
            except ValueError:
                got = {}
            got = got if isinstance(got, dict) else {}
            if got.get("code") != "provider" or not str(got.get("status") or "").isdigit():
                raise ConnectionError("the door did not ask %s: HTTP %s %s" % (
                    provider, resp.status, " ".join(str(got.get("error") or "").split())[:160]))
            status = int(got["status"])
            if status != 401 or attempt == 2:
                break
        return status, " ".join(str(got.get("error") or "").split())[:200]

    def balance(self, provider: str) -> tuple:
        """The provider's own balance, through the door (balance.py, DGO-3139) → (its HTTP status, its JSON answer; {}
        when it is not JSON). The key is the door's: the relay never holds it. A 401 is asked once more, as probe() does.
        Raises when the door could not ask."""
        for attempt in (1, 2):
            status, doc = self._json("GET", "%s/balance?provider=%s" % (OPENING, urllib.parse.quote(provider)))
            if status != 200:
                raise ConnectionError("the door did not ask %s for its balance: HTTP %s %s" % (
                    provider, status, " ".join(str(doc.get("error") or "").split())[:160]))
            got = int(doc.get("status") or 0)
            if got != 401 or attempt == 2:
                break
        bal = doc.get("balance")
        return got, (bal if isinstance(bal, dict) else {})

    def telegram(self, token: str, method: str, payload: dict) -> dict:
        """One Bot API call on the open connection → its `result`; never sent twice. Raises NotSent when nothing reached
        Telegram. The token never leaves this call."""
        if not self.own_telegram:
            raise NotSent("another Bot API is set (TELEGRAM_BOT_API)")
        conn, resp = self.pools[TELEGRAM].request("POST", "/bot%s/%s" % (token, method), json.dumps(payload).encode(),
                                                  {"content-type": "application/json"}, resend=False)
        kept = False
        try:
            try:
                got = json.loads(resp.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                got = {}
            if resp.isclosed() and not resp.will_close:
                self.pools[TELEGRAM].give(conn)
                kept = True
        finally:
            if not kept:
                conn.close()
        if not got.get("ok"):
            raise TelegramRefused(resp.status, got)
        return got.get("result") or {}


class TelegramRefused(ConnectionError):
    """Telegram answered, and not ok: its status, its description, and how long it asks to wait (429)."""

    def __init__(self, status, got: dict):
        self.status, self.description = status, str((got or {}).get("description") or "")[:160]
        self.retry_after = float(((got or {}).get("parameters") or {}).get("retry_after") or 0)
        super().__init__("Telegram: HTTP %s %s" % (status, self.description))


def sse(resp):
    """(event, data) pairs of a server-sent stream as they come, and ("", {}) for a comment line (a keep-alive), so the
    reader can look at its clock while the model waits."""
    kind, lines = "", []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith(":"):
            yield "", {}
        elif line.startswith("event:"):
            kind = line[6:].strip()
        elif line.startswith("data:"):
            lines.append(line[5:].lstrip())
        elif not line and (lines or kind):
            try:
                ev = json.loads("\n".join(lines)) if lines else {}
            except ValueError:
                ev = {}
            yield kind, ev if isinstance(ev, dict) else {}
            kind, lines = "", []


_SHARED = {"quick": None, "lock": threading.Lock()}


def shared():
    """The relay's one Quick, or None where no agent door is set (a test, a tool run by hand)."""
    if not os.environ.get("AGENT_URL"):
        return None
    with _SHARED["lock"]:
        if _SHARED["quick"] is None:
            _SHARED["quick"] = Quick()
        return _SHARED["quick"]
