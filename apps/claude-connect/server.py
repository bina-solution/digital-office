""": claude-connect — «the door to Claude»: the DGO's command line, for Claude, through the DGO's MCP door.

WHAT IS SERVED HERE (DGO-4062):

  POST /api/run     {argv: [...], person, timeout?} → runs `./dgo <argv>` in the DGO's checkout and answers
                    {ok, code, out, ms, timed_out, truncated}. The bearer token is CLAUDE_CONNECT_TOKEN — held
                    only by this app and by mcp, whose `dgo` tool is the one caller. NO SHELL: the argv goes to
                    exec as a list, so `;`, `|`, `$(…)` are words, never syntax. Stdin is empty (a verb that asks
                    a question gets end-of-file, not a hang), time is bounded (RUN_MAX_S), output is bounded
                    (OUT_MAX bytes), and the whole process group is killed on a timeout.
  GET  /api/state   what the screen shows: the MCP address Claude adds, the plugin's two lines, the last runs.
  GET  /            the screen (behind the DGO's sign-in, admins only — app.json `people: admins`).
  GET  /healthz     liveness.

WHY NOT AN MCP SERVER OF ITS OWN. The DGO already has one door for AI apps (apps/mcp): its own OAuth, tokens per
person, scopes, a call log. A second door would be a second token store to keep on 30+ DGOs. This app holds what
that door deliberately does not — the engine and the checkout — and nothing else.

WHY IT HOLDS THE ENGINE. `./dgo` operates the DGO (compose, docker exec, git). The same mounts azaria and
bina-claude hold, by the owner's decision of 2026-09-17 ("full access to the office"); the owner asked for exactly
this door (DGO-4062). Every run is written to /data/runs.jsonl with the person mcp says made it.

THE IDENTITY RULE (DGO-1304). `X-authentik-username` is believed only from the edge (traefik), the console or the
link door, by the raw peer address resolved from their names — the image runs no proxy-header parsing at all.
"""
import hmac
import json
import os
import re
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "static", "index.html")
DATA = os.environ.get("CLAUDE_CONNECT_DATA") or "/data"
RUNS = os.path.join(DATA, "runs.jsonl")
ROOT = os.environ.get("DGO_ROOT") or "/workspace/office"
CONNECTIONS = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
DEPLOYMENT = os.environ.get("DEPLOYMENT_NAME") or ""
DOMAIN = (os.environ.get("DEPLOYMENT_DOMAIN") or "localhost").strip()
MCP_BASE = (os.environ.get("MCP_BASE_URL") or "").strip()
RUN_DEFAULT_S = int(os.environ.get("CLAUDE_CONNECT_RUN_S") or 120)
RUN_MAX_S = int(os.environ.get("CLAUDE_CONNECT_RUN_MAX_S") or 600)
OUT_MAX = int(os.environ.get("CLAUDE_CONNECT_OUT_MAX") or 1_000_000)
TRUSTED_NAMES = [n.strip() for n in (os.environ.get("CLAUDE_CONNECT_TRUSTED_PROXIES")
                                     or f"traefik,console,dgo-link,traefik-{DEPLOYMENT},"
                                        f"console-{DEPLOYMENT},dgo-link-{DEPLOYMENT}").split(",") if n.strip()]

#: the first word is an app or a verb of the CLI — never a flag, a path or anything a shell would read
FIRST = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_LOG_LOCK = threading.Lock()


class Refused(Exception):
    """A request this door does not run, said in one sentence the caller (a model) can act on."""


def mcp_url() -> str:
    """The address Claude adds: mcp's own origin + /mcp. MCP_BASE_URL is a host in .env (the compiler's routers
    read it so); a laptop DGO answers on mcp.localhost through the edge's web port."""
    if MCP_BASE:
        base = MCP_BASE if "//" in MCP_BASE else f"https://{MCP_BASE}"
    elif DOMAIN and DOMAIN != "localhost":
        base = f"https://mcp.{DOMAIN}"
    else:
        base = "http://mcp.localhost:8080"
    return base.rstrip("/") + "/mcp"


def check_argv(argv) -> list:
    """The argv as a list of strings, or Refused. Bounded so a model cannot hand in a megabyte of words."""
    if not isinstance(argv, list) or not argv:
        raise Refused("argv must be a non-empty list of words, e.g. [\"apps\", \"list\"]")
    if len(argv) > 64:
        raise Refused("argv has more than 64 words")
    out = []
    for w in argv:
        if not isinstance(w, str):
            raise Refused("every word of argv must be a string")
        if "\x00" in w or len(w) > 4096:
            raise Refused("a word of argv holds a NUL byte or is longer than 4096 characters")
        out.append(w)
    if not FIRST.match(out[0]):
        raise Refused(f"«{out[0][:40]}» is not a DGO verb: the first word is an app or a verb (try [\"help\"])")
    return out


def run(argv: list, timeout: int) -> dict:
    """`./dgo <argv>` in the checkout, as its own process group; the answer a model reads."""
    timeout = max(1, min(int(timeout or RUN_DEFAULT_S), RUN_MAX_S))
    started = time.time()
    env = dict(os.environ)
    env.pop("CLAUDE_CONNECT_TOKEN", None)          # the door's own key is not the command's
    env["DGO_CALLER"] = "claude-connect"
    try:
        p = subprocess.Popen([os.path.join(ROOT, "dgo"), *argv], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        raise Refused(f"the DGO's command line could not start here: {e.strerror or e}") from e
    buf, lock, state = bytearray(), threading.Lock(), {"truncated": False}

    def reader():
        # The reader owns the pipe and closes it at end-of-file. A verb that leaves a process behind (setsid,
        # nohup, a daemon it starts) keeps the pipe's write end open past the command's own exit: then this thread
        # waits on THAT process, never the request — run() answers at its deadline and leaves the thread here.
        # os.read answers with what is there; the buffered read(n) waits for n bytes or end-of-file, which a
        # process left behind may never send — and the output already written would never be seen
        fd = p.stdout.fileno()
        try:
            for chunk in iter(lambda: os.read(fd, 65536), b""):
                with lock:
                    room = OUT_MAX - len(buf)
                    if room > 0:
                        buf.extend(chunk[:room])
                    if len(chunk) > room:
                        state["truncated"] = True    # keep draining, so the command is never blocked on a pipe
        finally:
            p.stdout.close()

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    deadline = started + timeout
    timed_out = False
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
    t.join(timeout=max(0.5, min(5.0, deadline + 5 - time.time())))
    left_behind = t.is_alive()                       # something the command started still holds its output
    with lock:
        out = buf.decode("utf-8", "replace")
    if left_behind:
        out += "\n[a process this command started is still running and holding its output — not waited for]"
    return {"ok": p.returncode == 0 and not timed_out, "code": p.returncode, "timed_out": timed_out,
            "truncated": state["truncated"], "left_behind": left_behind,
            "ms": int((time.time() - started) * 1000), "out": out}


def log_run(entry: dict) -> None:
    os.makedirs(DATA, exist_ok=True)
    with _LOG_LOCK, open(RUNS, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def last_runs(n: int = 30) -> list:
    try:
        with open(RUNS, encoding="utf-8") as f:
            lines = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("phase") != "started":            # its "ended" or "refused" line says the same and more
            out.append(row)
    return out


_LEASE = {"at": 0.0, "token": ""}


def _self_container_id() -> str:
    """Our own container id, the broker's second factor (platform-base/connections/identity.py)."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    i = line.find(marker)
                    while i != -1:
                        c = line[i + len(marker):i + len(marker) + 64]
                        if len(c) == 64 and all(ch in "0123456789abcdef" for ch in c):
                            return c
                        i = line.find(marker, i + 1)
        except OSError:
            continue
    return ""


def token() -> str:
    """The token mcp sends: .env's when an office set one, else leased from the credential plane (the connection
    claude-connect-token this app contributes and declares), kept 60 s. Leased at the call, as sms-019 does, so
    this app's start never waits on the vault. '' = the runner refuses everything."""
    if os.environ.get("CLAUDE_CONNECT_TOKEN"):
        return os.environ["CLAUDE_CONNECT_TOKEN"]
    if _LEASE["token"] and time.time() - _LEASE["at"] < 60:
        return _LEASE["token"]
    ident = _self_container_id()
    req = urllib.request.Request(CONNECTIONS + "/api/broker/lease", method="POST",
                                 data=json.dumps({"service": "claude-connect",
                                                  "connections": ["claude-connect-token"]}).encode(),
                                 headers={"Content-Type": "application/json",
                                          **({"X-Conn-Container": ident} if ident else {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            got = (json.loads(r.read() or b"{}").get("env") or {}).get("CLAUDE_CONNECT_TOKEN") or ""
    except (urllib.error.URLError, OSError, ValueError):
        got = ""
    _LEASE.update(at=time.time(), token=got)
    return got


def trusted_peers() -> set:
    """The edge's addresses, resolved now from their names (a recreated container gets a new one)."""
    found = set()
    for name in TRUSTED_NAMES:
        try:
            found.update(a[4][0] for a in socket.getaddrinfo(name, None))
        except OSError:
            continue
    return found


def person(handler) -> str:
    who = (handler.headers.get("X-authentik-username") or "").strip()
    if who and handler.client_address[0] in trusted_peers():
        return who
    return ""


def bearer_ok(handler) -> bool:
    got = handler.headers.get("Authorization") or ""
    want = token()
    return bool(want) and got.startswith("Bearer ") and hmac.compare_digest(got[7:].strip().encode("utf-8", "replace"),
                                                                            want.encode())


def state(who: str) -> dict:
    url = mcp_url()
    return {"ok": True, "op": "state", "data": {
        "person": who, "mcp_url": url, "runner": bool(token()) and os.path.exists(os.path.join(ROOT, "dgo")),
        "plugin": {"marketplace": "/plugin marketplace add bina-solution/digital-office",
                   "install": "/plugin install dgo@digital-office", "office_url": url},
        "runs": last_runs()}}


class Handler(BaseHTTPRequestHandler):
    server_version = "claude-connect"

    def log_message(self, fmt, *args):            # one line per request, no query strings
        print(f"{self.address_string()} {self.command} {self.path.split('?', 1)[0]}", flush=True)

    def answer(self, code: int, body, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith(("text", "application/json"))
                                                 else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if kind.startswith("text/html"):
            # the shell frames it on its own origin (/a/claude-connect/), so 'self' is the console wherever it answers
            self.send_header("Content-Security-Policy", f"frame-ancestors 'self' https://console.{DOMAIN}")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self.answer(200, {"ok": True})
        if path == "/api/state":
            return self.answer(200, state(person(self)))
        if path in ("/", "/index.html"):
            with open(INDEX, "rb") as f:
                return self.answer(200, f.read(), "text/html")
        return self.answer(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/run":
            return self.answer(404, {"ok": False, "error": "not found"})
        if not bearer_ok(self):
            return self.answer(401, {"ok": False, "op": "run", "error": "a bearer token is required (mcp's)"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 262144:
                raise Refused("the request is larger than 256 kB")
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise Refused("the body must be a JSON object")
            argv = check_argv(body.get("argv"))
            who = str(body.get("person") or "")[:120]
            timeout = body.get("timeout") or RUN_DEFAULT_S
            if isinstance(timeout, bool) or not isinstance(timeout, int):
                raise Refused("timeout is a whole number of seconds")
        except Refused as e:
            return self.answer(400, {"ok": False, "op": "run", "error": str(e)})
        except ValueError:
            return self.answer(400, {"ok": False, "op": "run", "error": "the body is not JSON"})
        at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        # written BEFORE the command: a verb that ends this very container (an `apps up` of everything) still
        # leaves the line that says who ran it
        log_run({"at": at, "person": who, "argv": argv, "phase": "started"})
        try:
            result = run(argv, timeout)
        except Refused as e:
            log_run({"at": at, "person": who, "argv": argv, "phase": "refused", "note": str(e)[:200]})
            return self.answer(400, {"ok": False, "op": "run", "error": str(e)})
        log_run({"at": at, "person": who, "argv": argv, "phase": "ended",
                 "code": result["code"], "ms": result["ms"], "timed_out": result["timed_out"],
                 "left_behind": result["left_behind"], "bytes": len(result["out"])})
        return self.answer(200, {"ok": result["ok"], "op": "run", "data": result})


def main() -> None:
    port = int(os.environ.get("PORT") or 8080)
    print(f"claude-connect on :{port} — root {ROOT}; the token is leased from {CONNECTIONS} at the first call",
          flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
