#!/usr/bin/env python3
"""azaria_tools.py — the office's ONE door for AI apps (the `mcp` app), spoken over stdio (DGO-3062).

    python3 -I azaria_tools.py                          the stdio server an MCP client starts
    python3 -I azaria_tools.py --list                   which door, and the tools it gives THIS office (JSON)
    python3 -I azaria_tools.py --store-token FILE       a token on stdin → FILE, mode 600; prints only its id
    python3 -I azaria_tools.py --desktop-config FILE    add/replace ONLY mcpServers.azaria-tools in Claude Desktop's config

Why a bridge at all. Two clients must see the same list of the DGO's tools (azaria.md §6, the measure): the Claude app
(chat and Code-tab sessions) and Azaria's own harness (dsh). Claude Desktop's `claude_desktop_config.json` takes ONLY
servers it starts with a command — an entry with a URL is skipped, and any skipped entry raises a modal at every launch
(read in the app itself, app.asar). dsh-mcp-client takes stdio too. So both start THIS file, under the same server name
`azaria-tools`, and both ask the same door: the lists cannot drift, because there is no second list.

Which door, in this order (the rule apps/project-pln/where.sh keeps for Plane):
  1. AZARIA_TOOLS_URL, when set — an address given in the environment wins over discovery;
  2. this office's own mcp, by its container's name `mcp-<DEPLOYMENT_NAME>` (compose's default `bina-deployment`
     when none is set; never the bare `mcp`: a DNS search domain could answer that name with a host that is not the
     office's) — and when this office runs mcp (platform.state.yaml), its own door or none: its token never goes to
     another office's door because its own was restarting;
  3. the herd's copy, `scripts/herd_home.py mcp` (on the Dell today: http://mcp.hp-laptop:9004, through the link).
The /mcp path is open by declaration (app.json auth_exclude); the token is what admits a call. A failed lookup is kept
5 seconds; after a refused token the door is looked up again at most once a minute.

ANOTHER OFFICE'S DOOR GIVES NO APP CHANGES (the conductor, DGO-3062): from a session on this office, app_enable,
app_disable and app_install on a linked door would change THAT office's apps — a change to another office's apps goes
through that office. So when the door is not this office's own, those three are left out of tools/list and a call to
one is refused in one line, here, before it leaves the machine. «Own» is exactly `mcp-<DEPLOYMENT_NAME>`; everything
else — the bare `mcp`, a dotted name, loopback (it may be a tunnel), another deployment's container — is another
office's.
The token's own scope on the server (`no-app-changes`) says the same thing where the door is.

The token: read from AZARIA_TOOLS_TOKEN_FILE (default ~/.config/dgo/azaria-tools.token) at EVERY request, so a new one
needs no restart. It goes to the door only: no proxy from the environment, no redirect followed. This file never
prints it, a header, or the file's contents — stderr goes to the client's own log. Every request gets an answer:
an unexpected failure is answered with its kind, never left for the client to wait on.

Python standard library only: it runs in the Claude app's container (3.13) and in Azaria's (3.11).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SERVER_NAME = "azaria-tools"
# `dgo` is that office's command line (claude-connect, DGO-4062) — every change at once, so it is left out the same way
APP_CHANGES = ("app_enable", "app_disable", "app_install", "dgo")
LINKED_REFUSAL = ("a change to another office's apps goes through that office — this session reaches {door}, "
                  "which is not this office's own door, so {tool} is not offered here")
TOKEN_RE = re.compile(r"dgo_mcp_[A-Za-z0-9]{16,64}")
CALL_TIMEOUT = float(os.environ.get("AZARIA_TOOLS_TIMEOUT") or 120)
RETRY_AFTER = 5.0            # seconds a failed lookup of the door is not asked again (a storm of herd_home calls)
RECHECK_AFTER = 60.0         # after a refused token, the door is looked up again at most this often
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
#: the image's own name for the checkout — the same path in the Claude app's container and in Azaria's
CHECKOUT = "/workspace/office"


def log(msg: str) -> None:
    """One line to stderr: the client's own log for this server. Never a token, a header or a file's contents."""
    try:
        sys.stderr.write(f"{SERVER_NAME}: {msg}\n")
        sys.stderr.flush()
    except (OSError, ValueError):
        pass


def token_file() -> str:
    return os.environ.get("AZARIA_TOOLS_TOKEN_FILE") or os.path.join(
        os.path.expanduser("~"), ".config", "dgo", "azaria-tools.token")


def token_id(token: str) -> str:
    """The id `./dgo mcp status` shows for a token (store.py: the first 12 of its sha256) — public, never the token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]


# ── which door ───────────────────────────────────────────────────────────────────────────────────

def _env_value(name: str) -> str:
    """One setting of the office's .env (the checkout this file is in), or ''."""
    try:
        with open(os.path.join(REPO, ".env"), encoding="utf-8") as f:
            for line in f:
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].split(" #", 1)[0].strip().strip("'\"")
    except OSError:
        pass
    return ""


def deployment() -> str:
    """This office's DEPLOYMENT_NAME as compose names its containers: the environment, then .env, then compose's own
    default (`mcp-${DEPLOYMENT_NAME:-bina-deployment}`, apps/mcp/docker-compose.yml)."""
    return (os.environ.get("DEPLOYMENT_NAME") or _env_value("DEPLOYMENT_NAME") or "bina-deployment").lower()


def is_own(url: str, dn: str | None = None) -> bool:
    """This office's own mcp: exactly this deployment's container, `mcp-<DEPLOYMENT_NAME>`. Anything else is another
    office's — the bare `mcp` (a DNS search domain may answer it), a dotted name, loopback (a tunnel looks like
    loopback), another deployment's container on a shared network, a name this rule does not know."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    dn = deployment() if dn is None else dn.lower()
    return bool(dn) and host == f"mcp-{dn}"


def runs_mcp_here() -> bool:
    """Does THIS office run mcp (platform.state.yaml's own row)? Then its sessions use its own door or none: a token
    of this office never goes to another office's door because its own was restarting."""
    try:
        with open(os.path.join(REPO, "platform.state.yaml"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^\s{2}mcp:\s*\{([^}]*)\}", line)
                if m:
                    row = m.group(1)
                    return ("state: enabled" in row) or bool(re.search(r"enabled:\s*true", row))
    except OSError:
        pass
    return False


def resolve() -> dict:
    """{url, own, how} or {error}."""
    env = (os.environ.get("AZARIA_TOOLS_URL") or "").strip().rstrip("/")
    if env:
        if env.endswith("/mcp"):
            env = env[:-4]
        if urllib.parse.urlsplit(env).scheme not in ("http", "https"):
            return {"error": f"AZARIA_TOOLS_URL is not an http(s) address: {env[:80]}"}
        return {"url": env, "own": is_own(env), "how": "AZARIA_TOOLS_URL"}
    dn = deployment()
    try:
        socket.getaddrinfo(f"mcp-{dn}", 8080)
        return {"url": f"http://mcp-{dn}:8080", "own": True, "how": "this office runs mcp"}
    except OSError:
        if runs_mcp_here():
            return {"error": f"this office runs mcp, and mcp-{dn} does not answer right now — its own door or none"}
    args = [sys.executable, "-I", os.path.join(REPO, "scripts", "herd_home.py"), "mcp"]
    office = os.environ.get("DGO_OFFICE_ID") or _env_value("DGO_OFFICE_ID")
    if office:
        args.append(office)
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        url = (out.stdout.strip().split(" ", 1) + [""])[1].strip().rstrip("/")
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": f"the herd's copy of mcp could not be asked: {type(e).__name__}"}
    if not url:
        why = (out.stderr or "").strip().splitlines()[-1:] or ["no linked office publishes mcp"]
        return {"error": f"no door: this office does not run mcp, and {why[0]}"}
    return {"url": url, "own": is_own(url, dn), "how": "the herd's copy (scripts/herd_home.py)"}


# ── one request to the door ──────────────────────────────────────────────────────────────────────

class DoorError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: urllib would carry the Authorization header to wherever it points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


#: no proxy from the environment (http_proxy would receive the bearer token), no redirect followed
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class Bridge:
    def __init__(self, out=None):
        self.out = out or sys.stdout.buffer
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.door: dict | None = None
        self.found_at = 0.0
        self.refused = False
        self.failed_at = 0.0
        self.failed: dict | None = None
        self.session = ""
        self.version = ""
        self.init_params: dict | None = None

    def where(self) -> dict:
        """The door: kept once found — after a refused token it is looked up again at most every RECHECK_AFTER seconds
        (a door that moved); a failed lookup is kept only RETRY_AFTER seconds."""
        with self.state_lock:
            if self.door is not None and not (self.refused and time.time() - self.found_at >= RECHECK_AFTER):
                return self.door
            if self.door is None and self.failed is not None and time.time() - self.failed_at < RETRY_AFTER:
                return self.failed
            found = resolve()
            if "url" in found:
                if self.door is not None and found["url"] != self.door["url"]:
                    self.session = ""
                self.door, self.failed, self.found_at, self.refused = found, None, time.time(), False
                log(f"door {found['url']} ({found['how']})"
                    + ("" if found["own"] else " — another office's: app changes are left out"))
            else:
                self.failed, self.failed_at = found, time.time()
                log(found["error"])
            return found

    def forget_door(self) -> None:
        with self.state_lock:
            self.door = None
            self.session = ""

    def _token(self) -> str:
        path = token_file()
        try:
            with open(path, encoding="utf-8") as f:
                tok = f.read().strip()
        except OSError:
            raise DoorError(f"no token at {path} — `./dgo mcp take-token` writes it (DGO-3062)")
        if not TOKEN_RE.fullmatch(tok):
            raise DoorError(f"the file {path} does not hold a token of the office's door")
        return tok

    def post(self, door: dict, msg: dict, session: str = "") -> tuple[int, dict, list]:
        """(status, headers, json messages) from THIS door. Raises DoorError with one plain sentence."""
        if "url" not in door:
            raise DoorError(door.get("error") or "no door")
        try:
            headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                       "Authorization": "Bearer " + self._token()}
            if session:
                headers["Mcp-Session-Id"] = session
            if self.version:
                headers["MCP-Protocol-Version"] = self.version
            req = urllib.request.Request(door["url"] + "/mcp", data=json.dumps(msg).encode("utf-8"),
                                         headers=headers, method="POST")
            with _OPENER.open(req, timeout=CALL_TIMEOUT) as r:
                return r.status, dict(r.headers), _messages(r.read(), r.headers.get("Content-Type") or "")
        except urllib.error.HTTPError as e:
            body = e.read() if hasattr(e, "read") else b""
            if e.code == 401:
                with self.state_lock:   # the door is kept, and looked up again within RECHECK_AFTER (a door that moved)
                    self.refused = True
                raise DoorError(f"the door ({door['url']}) refused this office's token: expired or revoked — "
                                f"`./dgo mcp status` on the office that runs mcp, then `./dgo mcp take-token`")
            if 300 <= e.code < 400:
                raise DoorError(f"the door ({door['url']}) answered a redirect (HTTP {e.code}) — not followed: the "
                                f"token goes to the door only")
            if e.code == 404 and session:
                return 404, dict(e.headers or {}), []
            msgs = _messages(body, (e.headers or {}).get("Content-Type") or "")
            if msgs:
                return e.code, dict(e.headers or {}), msgs
            raise DoorError(f"the door ({door['url']}) answered HTTP {e.code}")
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            self.forget_door()
            raise DoorError(f"the office's door did not answer ({door['url']}): "
                            f"{getattr(e, 'reason', None) or type(e).__name__}")
        except ValueError as e:
            raise DoorError(f"the door's address ({door['url']}) cannot be asked: {type(e).__name__}")

    def _initialize(self, door: dict, params: dict) -> tuple[int, dict, list]:
        status, hdrs, msgs = self.post(door, {"jsonrpc": "2.0", "id": "azaria-tools-init", "method": "initialize",
                                              "params": params})
        sess = _header(hdrs, "mcp-session-id")
        res = (msgs[0].get("result") if msgs and isinstance(msgs[0].get("result"), dict) else None) or {}
        with self.state_lock:
            self.session = sess or ""
            self.version = str(res.get("protocolVersion") or self.version)
        if sess:
            self.post(door, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session=sess)
        return status, hdrs, msgs

    def handle(self, msg: dict) -> list:
        """The answers to write for one message from the client (none for a notification). ONE door per message:
        the one whose own-or-linked was judged is the one the message goes to."""
        mid, method = msg.get("id"), msg.get("method") or ""
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        door = self.where()
        linked = "url" in door and not door["own"]
        if method == "tools/call" and linked and params.get("name") in APP_CHANGES:
            text = LINKED_REFUSAL.format(door=door["url"], tool=params["name"])
            return [{"jsonrpc": "2.0", "id": mid,
                     "result": {"content": [{"type": "text", "text": text}], "isError": True}}]
        try:
            if method == "initialize":
                with self.state_lock:
                    self.init_params = params
                    self.version = ""
                _, _, msgs = self._initialize(door, params)
                answers = [dict(m, id=mid) if m.get("id") == "azaria-tools-init" else m for m in msgs]
            elif method == "notifications/initialized":
                return []                       # sent by the bridge itself, right after its initialize
            else:
                status, _, answers = self.post(door, msg, session=self.session)
                if status == 404 and self.init_params is not None:
                    # the door restarted and forgot the session (mcp keeps them in memory): start a new one, once
                    log("the door forgot this session — initializing again")
                    self._initialize(door, self.init_params)
                    status, _, answers = self.post(door, msg, session=self.session)
                if status == 404:
                    raise DoorError("the door does not know this session, and a new one could not be started")
            if mid is not None and not any(a.get("id") == mid for a in answers):
                raise DoorError(f"the door gave no answer to {method or 'this request'}")
        except DoorError as e:
            log(str(e))
            if mid is None:
                return []
            return [{"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": str(e)}}]
        if linked:
            answers = [_without_app_changes(a) for a in answers]
        return answers if mid is not None else [a for a in answers if a.get("id") is not None]

    def answer(self, msg: dict) -> list:
        """handle(), and EVERY failure answered: a request is never left for the client to wait on, and the bridge
        never dies of one message. The kind of failure only — its text may carry what the door sent."""
        try:
            return self.handle(msg)
        except Exception as e:  # noqa: BLE001 — the one place that turns any failure into an answer
            log(f"failed inside the bridge: {type(e).__name__}")
            if msg.get("id") is None:
                return []
            return [{"jsonrpc": "2.0", "id": msg.get("id"),
                     "error": {"code": -32603, "message": f"the bridge failed: {type(e).__name__}"}}]

    def emit(self, answers: list) -> None:
        """Each answer as one ASCII line (a lone surrogate from a door cannot fail the write); an answer that still
        cannot be written is replaced by an error for its id, so the client never waits on it."""
        with self.write_lock:
            for a in answers:
                try:
                    line = json.dumps(a, ensure_ascii=True)
                except (TypeError, ValueError) as e:
                    if a.get("id") is None:
                        continue
                    line = json.dumps({"jsonrpc": "2.0", "id": a.get("id"),
                                       "error": {"code": -32603, "message": f"the bridge failed: {type(e).__name__}"}})
                self.out.write(line.encode("ascii") + b"\n")
            self.out.flush()

    def serve(self, inp=None) -> int:
        inp = inp or sys.stdin.buffer
        workers = []
        for raw in iter(inp.readline, b""):
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError as e:
                self.emit([{"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"parse error: {e}"}}])
                continue
            if not isinstance(msg, dict):
                self.emit([{"jsonrpc": "2.0", "id": None,
                            "error": {"code": -32600, "message": "one JSON-RPC message per line"}}])
                continue
            if msg.get("method") == "initialize":
                self.emit(self.answer(msg))     # nothing else may run before the session exists
                continue
            t = threading.Thread(target=lambda m=msg: self.emit(self.answer(m)), daemon=True)
            t.start()
            workers.append(t)
            workers = [w for w in workers if w.is_alive()]
        end = time.time() + CALL_TIMEOUT + 5    # a client that closed its input may still read the answers
        for w in workers:
            w.join(timeout=max(0.0, end - time.time()))
        return 0


def _header(hdrs: dict, name: str) -> str:
    for k, v in hdrs.items():
        if k.lower() == name:
            return v
    return ""


def _messages(body: bytes, ctype: str) -> list:
    """The JSON-RPC messages in an answer: a JSON body, or the `data:` lines of an event stream (LF or CRLF)."""
    text = body.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    if "text/event-stream" in ctype:
        out = []
        for chunk in text.split("\n\n"):
            data = "\n".join(ln[5:].lstrip() for ln in chunk.splitlines() if ln.startswith("data:"))
            if data:
                try:
                    got = json.loads(data)
                except ValueError:
                    continue
                if isinstance(got, dict):
                    out.append(got)
        return out
    try:
        got = json.loads(text)
    except ValueError:
        return []
    if isinstance(got, dict):
        return [got]
    if isinstance(got, list):
        return [m for m in got if isinstance(m, dict)]
    return []


def _without_app_changes(answer: dict) -> dict:
    res = answer.get("result")
    if isinstance(res, dict) and isinstance(res.get("tools"), list):
        res = dict(res, tools=[t for t in res["tools"] if isinstance(t, dict) and t.get("name") not in APP_CHANGES])
        return dict(answer, result=res)
    return answer


# ── the verbs around the server ──────────────────────────────────────────────────────────────────

def list_tools() -> int:
    """`--list`: the door and the tool names THIS office's sessions get — the measure's own reading."""
    b = Bridge(out=_Sink())
    init = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azaria-tools --list"}}
    answers = b.answer({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": init})
    door = b.where()
    out = {"door": door.get("url"), "own": door.get("own"), "how": door.get("how") or door.get("error")}
    if not answers or "error" in answers[0]:
        out["error"] = answers[0]["error"]["message"] if answers else "no answer to initialize"
        print(json.dumps(out, ensure_ascii=False))
        return 1
    answers = b.answer({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    if not answers or "error" in answers[0]:
        out["error"] = (answers[0]["error"]["message"] if answers else "no answer to tools/list")
        print(json.dumps(out, ensure_ascii=False))
        return 1
    out["tools"] = [t.get("name") for t in answers[0]["result"]["tools"]]
    print(json.dumps(out, ensure_ascii=False))
    return 0


class _Sink:
    def write(self, _b):
        return 0

    def flush(self):
        pass


def _owner_of(path: str) -> tuple[int, int] | None:
    """(uid, gid) a file written here should keep, when this process is root and the place is not root's — a root
    `docker exec` must not leave the app's user a file it cannot read. None: keep whoever writes it."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return None if st.st_uid == 0 else (st.st_uid, st.st_gid)


def _write_atomic(path: str, text: str, mode: int, owner: tuple[int, int] | None) -> None:
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=folder)
    try:
        os.fchmod(fd, mode)
        if owner:
            os.fchown(fd, *owner)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def store_token(path: str, data: str) -> int:
    """stdin → FILE, mode 600 in a 700 folder, atomically, owned like the place it is in. Takes a bare token, the
    vault's reveal answer ({"value": …}), the mint's JSON ({"token": …}) or the token hook's prose — exactly ONE
    token. Prints its id."""
    found = sorted(set(TOKEN_RE.findall(data)))
    if len(found) != 1:
        print(f"no single token of the office's door in the input ({len(found)} found) — nothing written",
              file=sys.stderr)
        return 1
    tok = found[0]
    path = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    folder = os.path.dirname(path)
    anchor = folder
    while not os.path.isdir(anchor) and os.path.dirname(anchor) != anchor:
        anchor = os.path.dirname(anchor)
    owner = _owner_of(anchor)
    made = []
    probe = folder
    while not os.path.isdir(probe):
        made.append(probe)
        probe = os.path.dirname(probe)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    for d in made:
        if owner:
            os.chown(d, *owner)
    _write_atomic(path, tok + "\n", 0o600, owner)
    print(f"token {token_id(tok)} written to {path} (mode 600) — never printed")
    return 0


def desktop_entry(bridge: str, token_path: str) -> dict:
    return {"command": "python3", "args": ["-I", bridge], "env": {"AZARIA_TOOLS_TOKEN_FILE": token_path}}


def desktop_config(path: str, bridge: str, token_path: str) -> int:
    """Add or replace ONLY mcpServers.azaria-tools; every other key — `preferences` included — is kept as the file
    has it now. Atomic, through a symlink to the file it names, the file's own mode and owner kept. A file that is
    not a JSON object, or a folder that is not there, is refused, untouched."""
    path = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        print(f"{folder} is not there — Claude Desktop has not made its config folder; nothing written",
              file=sys.stderr)
        return 1
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        st = os.stat(path)
        mode, owner = stat.S_IMODE(st.st_mode), (st.st_uid, st.st_gid)
    except FileNotFoundError:
        data, mode, owner = {}, 0o600, None
    except ValueError as e:
        print(f"{path} is not JSON ({e}) — not touched", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print(f"{path} is not a JSON object — not touched", file=sys.stderr)
        return 1
    servers = data.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        print(f"{path}: mcpServers is not an object — not touched", file=sys.stderr)
        return 1
    want = desktop_entry(bridge, token_path)
    servers = dict(servers or {})
    was = servers.get(SERVER_NAME)
    if was == want:
        print(f"unchanged: {path} already has mcpServers.{SERVER_NAME}")
        return 0
    servers[SERVER_NAME] = want
    data["mcpServers"] = servers
    if owner is None:
        owner = _owner_of(folder)
    elif not (hasattr(os, "geteuid") and os.geteuid() == 0) or owner[0] == 0:
        owner = None                            # not root: the file stays the writer's, who owns it already
    _write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mode, owner)
    print(f"{'replaced' if was else 'added'}: mcpServers.{SERVER_NAME} in {path} "
          f"(mode {oct(mode)}, {len(servers)} server(s), other keys kept)")
    return 0


def main(argv: list) -> int:
    if not argv:
        return Bridge().serve()
    verb = argv[0]
    if verb == "--list":
        return list_tools()
    if verb == "--store-token" and len(argv) == 2:
        return store_token(argv[1], sys.stdin.read())
    if verb == "--desktop-config" and len(argv) >= 2:
        opts = dict(zip(argv[2::2], argv[3::2]))
        bridge = opts.get("--bridge", os.path.join(CHECKOUT, "apps", "mcp", "bridge", "azaria_tools.py"))
        tpath = opts.get("--token-file", token_file())
        return desktop_config(argv[1], bridge, tpath)
    print(__doc__.split("\n\n")[0], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
