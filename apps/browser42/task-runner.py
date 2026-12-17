#!/usr/bin/env python3
"""Internal JSON request runner for Browser42 task operations.

v2 (final-architecture slice):
- Work commands queue for a slot (bounded wait) instead of failing instantly; reads
  (status/heartbeat) never contend with work slots at all.
- Subprocesses are tracked and killed on request-budget timeout, so an interrupted client
  can no longer hold a slot for the whole budget.
- Every command is emitted as a span to any-concurrency (POST /ingest/span) by the manager it
  runs, so console.localhost > כל מקביל shows a live browser42 lane per task/command.
- Adds the platform-side `goal` command: goto -> settle -> extract -> screenshot ->
  verify -> finish in one request, no model turns.
"""

import hmac
import json
import os
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, "/opt/dgo")
try:
    import flowpub                                       # platform-base/redis/flowpub.py, mounted read-only
except ImportError:                                      # pragma: no cover — tests, or a container from an older compose
    flowpub = None


PROTOCOL_VERSION = 1
ALLOWED = {
    "start": (3, 4),
    "inspect": (2, 3),
    "act": (3, 3),
    "goto": (3, 3),
    "click": (3, 3),
    "fill": (4, 4),
    # type <slug> <text> [selector] — KEYBOARD into the page, with no handle required. `fill` needs an
    # element `inspect` found first, and the pages that matter do not expose one: a portal's table row
    # (portal.internic.co.il) and claude.ai's composer both answer `inspect` with zero controls, which
    # left the office unable to type a single character there and handed the work back to the owner
    # (DGO-1033). This verb focuses a selector, the element already focused, or the page's last EMPTY
    # visible field (a form's new row is added at the bottom), then types with real key events.
    "type": (3, 5),
    # js <slug> <expression> — the deliberate escape hatch for a page whose DOM `inspect` cannot
    # enumerate. It runs INSIDE the task's own lease (never the outside-the-protocol ui-driver, which
    # contends with the shared browser) and returns the expression's own value.
    "js": (3, 4),
    # login <slug> <site> — the SITE, never the credential: group-manager leases it from the
    # credential plane and types it into the page, so the value is not in argv, in the journal or in
    # the response. Keeping the arity at exactly 3 is the guard that stops a caller from passing one.
    "login": (3, 3),
    "press": (3, 4),
    "wait": (2, 3),
    "extract": (3, 3),
    "screenshot": (2, 4),
    # read <slug> [max-chars] — the WHOLE page as text in one answer: it walks the page's own scroll
    # container and stitches the steps by overlap, so the shared browser's small viewport stops
    # deciding how much context an agent can have.
    "read": (2, 3),
    # front <slug> — bring the task's tab to the front of the shared window, so keyboard input from
    # outside the protocol lands in the page the task is actually driving.
    "front": (2, 2),
    # captcha <slug> [detect | click <index>] — a human-verification challenge lives in a
    # cross-origin frame that `inspect` cannot see; this verb reads it (instruction, targets in page
    # coordinates, a picture) and presses ONE target with a human-like click. Never a solver service.
    "captcha": (3, 4),
    "verify": (2, 2),
    "finish": (2, 2),
    "status": (2, 2),
    "heartbeat": (2, 2),
    # await <slug> <conditions> [seconds] — the HUMAN HANDOFF, measured on the page: block until the
    # page says the person finished (a QR pairing leaves no cookie for `logins await` to see) and
    # report what proved it, or refuse with what the page last showed.
    "await": (3, 4),
    "goal": (4, 4),
    # tab <verb> [<id> [args…]] — one verb on ANY tab, named by the CDP id `tab list` prints (DGO-1251):
    # list, navigate, click, type, eval, text, snapshot, shot, close. A tab someone holds (an active task,
    # a hand-off) is only read here; group-manager.py refuses the rest by name.
    "tab": (2, 5),
}
# Read commands never take a work slot — monitoring must not starve owning agents.
READ_COMMANDS = {"status", "heartbeat"}
# Effective runner budget must stay aligned with Compose
# (BROWSER42_TASK_REQUEST_SECONDS:-300) and the client timeout (310s).
TIMEOUT_SECONDS = int(os.environ.get("BROWSER42_TASK_REQUEST_SECONDS", "300"))
# Cap concurrent manager subprocesses; excess work commands queue (bounded wait) instead
# of failing instantly, so parallel agents + retries never hit a hard runner_busy wall.
# ONE at a time by default: parallel lanes keep their tabs/lanes open concurrently, but
# two heavy ad-heavy evaluates against the single shared Chrome saturate it (0805g).
MAX_CONCURRENT = int(os.environ.get("BROWSER42_TASK_MAX_CONCURRENT", "1"))
QUEUE_WAIT_SECONDS = float(os.environ.get("BROWSER42_TASK_QUEUE_SECONDS", "300"))


class RunnerState:
    def __init__(self, max_concurrent: int) -> None:
        self._semaphore = threading.Semaphore(max_concurrent)
        self._active: set[str] = set()
        self._queued = 0
        self._lock = threading.Lock()

    def acquire(self, request_id: str, wait: float) -> tuple[bool, int]:
        """Blocking acquire with a bounded wait. Returns (acquired, queue_depth_seen)."""
        with self._lock:
            depth = self._queued
        acquired = self._semaphore.acquire(timeout=max(0.0, wait))
        if acquired:
            with self._lock:
                self._active.add(request_id)
        return acquired, depth

    def queue_enter(self) -> int:
        with self._lock:
            self._queued += 1
            return self._queued

    def queue_exit(self) -> None:
        with self._lock:
            self._queued = max(0, self._queued - 1)

    def release(self, request_id: str) -> None:
        with self._lock:
            self._active.discard(request_id)
        self._semaphore.release()

    def snapshot(self) -> dict:
        with self._lock:
            return {"active": len(self._active), "queued": self._queued, "requests": sorted(self._active)}


def validate_arguments(arguments: object) -> list[str]:
    if not isinstance(arguments, list) or not arguments or not all(isinstance(value, str) and value for value in arguments):
        raise ValueError("argv must be a nonempty string list")
    command = arguments[0]
    bounds = ALLOWED.get(command)
    if bounds is None:
        raise ValueError("unsupported task command")
    if not bounds[0] <= len(arguments) <= bounds[1]:
        raise ValueError("invalid argument count for task command")
    return arguments


#: The task command (a test puts a stand-in here).
TASK_COMMAND = [sys.executable, "/group-manager.py", "task"]
#: How often a running task asks whether its client is still there.
GONE_POLL_SECONDS = 2.0


class ClientGone(Exception):
    """The client hung up while its task ran; the task was killed, nobody is left to answer."""


def client_gone(connection: socket.socket) -> bool:
    """True once the client closed its side: readable with nothing to read. Never consumes a byte.

    poll(), not select(): select refuses a descriptor ≥ 1024, and a failure to ASK must never read as «gone»."""
    try:
        poller = select.poll()
        poller.register(connection, select.POLLIN | select.POLLHUP)
        events = poller.poll(0)
    except (OSError, ValueError):
        return False
    if not events:
        return False
    try:
        return connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
    except BlockingIOError:
        return False
    except OSError:
        return True                                       # reset by the peer


def run_task(arguments: list[str], request_id: str, gone=None) -> tuple[int, dict]:
    """Run one task command, and make sure its WHOLE process tree dies with it.

    ⚠ The child is not one process. group-manager.py drives Playwright, which spawns a node driver
    and a Chromium helper; killing only the direct child on the request budget (`process.kill()`)
    orphans that tree, and an orphan does not go quiet — it keeps burning CPU against a browser that
    is no longer answering. Measured 2026-09-27 and again 2026-09-28: 33–39 orphaned Playwright
    processes piled up in this container, the guest went to load ~90–200 on 4 vCPUs, and the memory
    pressure that followed is what OOM-killed Chrome (and, before the profile fixes, cost a login).
    That is a self-amplifying loop: the busier the host, the more tasks time out, the more orphans.

    So the child gets its OWN process group (`start_new_session=True`) and the timeout path kills
    the GROUP, not the leader. Nothing else about the protocol changes.

    ⚠ A client that hung up is the same case, earlier (2026-12-13, the HP on a full swap): newsflow's calls timed
    out and it moved on, while the runner went on driving each dead request for its whole budget — so under pressure
    a timeout ADDED load instead of shedding it. `gone` (asked every GONE_POLL_SECONDS) ends that: the tree is
    killed and ClientGone raised.
    """
    environment = os.environ.copy()
    environment["BROWSER42_REQUEST_ID"] = request_id
    process = subprocess.Popen(
        [*TASK_COMMAND, *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        text=True,
        start_new_session=True,
    )
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while True:
        left = deadline - time.monotonic()
        try:   # a retried communicate() loses no output
            stdout, _stderr = process.communicate(timeout=max(0.0, min(left, GONE_POLL_SECONDS if gone else left)))
            break
        except subprocess.TimeoutExpired:
            hung_up = gone is not None and gone()
            if time.monotonic() < deadline and not hung_up:
                continue
            kill_tree(process)
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            if hung_up:
                raise ClientGone(request_id)
            raise
    try:
        payload = json.loads(stdout)
        payload.setdefault("requestId", request_id)
    except json.JSONDecodeError:
        payload = {"ok": False, "requestId": request_id, "error": {"code": "runner_protocol_error", "message": "task command emitted invalid JSON"}}
    return process.returncode, payload


def kill_tree(process: subprocess.Popen) -> None:
    """SIGKILL the child's whole process group; never let a wedged task leave CPU behind.

    The group is the child's OWN (`start_new_session=True` above), so this cannot reach this runner
    or its siblings. If the group is already gone, fall back to the direct child — the one case
    where `killpg` raises is the case where there is nothing left to kill.
    """
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        process.kill()


# A PROCESS THAT IS NOT THE RUNNER'S IS STOPPED AFTER TWO MINUTES (REP-HP-261203-162956, the owner's msg 2975:
# «כל דבר כזה חייב להפתר ברמת המוצר»). Measured on the HP, 2026-12-03: a `grep -r /` that nothing of browser42
# runs had been inside this container since 11:52Z. With the runner's one CPU and its /data on the Windows drive
# it held both, and the office's tab list/text calls timed out after 300-600 s. Who started it was no longer
# measurable, so the product stops it, whoever it is, and says what it was.
#
# What is the runner's, measured the same day (every `docker exec` in the tree, and docker's own exec events):
#   * PID 1 (docker-init), this runner, and everything under it — the group-manager tree its request budget
#     already kills at 300 s;
#   * `python3 /task-client.py …`, the ONE exec the office makes into this container (`dgo b42 task`, bina-ds's
#     claude-keeper.sh). The runner has no healthcheck, and every other `dgo b42` verb execs into
#     browser42-browser. It lives up to its own budget (BROWSER42_TASK_CLIENT_SECONDS, 340 s) and a minute more.
# Anything else is a `docker exec` (its parent is outside the container: ppid 0) or an orphan an exec left to
# PID 1 — a shell that backgrounded a grep and exited — so "under PID 1" alone would let exactly that one live.
# Past BROWSER42_FOREIGN_SECONDS it gets SIGTERM, SIGKILL five seconds later, a line in this runner's log and a
# `runner.foreign_stopped` event on dgo:flow:browser42 naming its command line. 0 turns the guard off.
FOREIGN_SECONDS = int(os.environ.get("BROWSER42_FOREIGN_SECONDS", "120"))
FOREIGN_SWEEP_SECONDS = 5.0
CLIENT_SECONDS = 340.0                                   # task-client.py's default, when its environment names none
CLIENT_GRACE_SECONDS = 60.0
#: the value after a password, a token or a key on a stopped command line (flow.v1: never a secret on the stream)
SECRET_RE = re.compile(r"(?i)(bearer\s+|(?:password|passwd|token|secret|api[_-]?key|authorization)\s*[=:]\s*)\S+")


def read_processes(proc: str = "/proc") -> dict[int, dict]:
    """Every process this container sees: pid → {ppid, state, start (seconds after boot), argv}."""
    tick = os.sysconf("SC_CLK_TCK")
    table = {}
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            with open(f"{proc}/{name}/stat", encoding="utf-8", errors="replace") as fh:
                stat = fh.read()
            with open(f"{proc}/{name}/cmdline", "rb") as fh:
                argv = [part.decode("utf-8", "replace") for part in fh.read().split(b"\0") if part]
        except OSError:
            continue                                     # it ended between the listing and the read
        fields = stat[stat.rfind(")") + 2:].split()      # the name in parentheses may hold spaces
        table[int(name)] = {"ppid": int(fields[1]), "state": fields[0], "start": int(fields[19]) / tick, "argv": argv}
    return table


def client_budget(pid: int, proc: str = "/proc") -> float:
    """The task client's own budget, read from ITS environment (a caller may give it a longer one)."""
    try:
        with open(f"{proc}/{pid}/environ", "rb") as fh:
            for item in fh.read().split(b"\0"):
                if item.startswith(b"BROWSER42_TASK_CLIENT_SECONDS="):
                    return float(item.split(b"=", 1)[1])
    except (OSError, ValueError):
        pass
    return CLIENT_SECONDS


def build_health() -> dict:
    return {
        "ok": True,
        "service": "browser42-task-runner",
        "version": PROTOCOL_VERSION,
        "maxConcurrent": MAX_CONCURRENT,
        "queueWaitSeconds": QUEUE_WAIT_SECONDS,
        "requestBudgetSeconds": TIMEOUT_SECONDS,
        **STATE.snapshot(),
    }


def build_response(request: object, gone=None) -> tuple[int, dict]:
    try:
        arguments = validate_arguments(request.get("argv"))
    except ValueError as error:
        return 400, {"ok": False, "error": {"code": "invalid_request", "message": str(error)}}
    request_id = request.get("requestId") or uuid.uuid4().hex
    slug = arguments[1] if len(arguments) > 1 else ""
    is_read = arguments[0] in READ_COMMANDS
    if not is_read:
        STATE.queue_enter()
        try:
            acquired, _depth = STATE.acquire(request_id, QUEUE_WAIT_SECONDS)
        finally:
            STATE.queue_exit()
        if not acquired:
            return 429, {
                "ok": False,
                "requestId": request_id,
                "error": {"code": "runner_busy", "message": f"runner queue wait ({QUEUE_WAIT_SECONDS:.0f}s) exhausted at cap {MAX_CONCURRENT}"},
            }
    try:
        if gone is not None and gone():                   # left while it queued: never start its browser act
            raise ClientGone(request_id)
        returncode, payload = run_task(arguments, request_id, gone)
    except ClientGone:
        print(f"[task-runner] {request_id} ({arguments[0]} {slug}): the client hung up — its task was killed",
              file=sys.stderr, flush=True)
        return 499, {"ok": False, "requestId": request_id,
                     "error": {"code": "client_gone", "message": "the client hung up; its task was killed"}}
    except subprocess.TimeoutExpired:
        return 504, {
            "ok": False,
            "requestId": request_id,
            "error": {"code": "runner_timeout", "message": f"task request exceeded {TIMEOUT_SECONDS}s budget"},
        }
    finally:
        if not is_read:
            STATE.release(request_id)
    return 200, {**payload}


# WHO MAY DRIVE THE BROWSER (DGO-1152, hos-003). The runner listens on 0.0.0.0:8766 for the office
# network and for a linked office's agent door, and it drives the Chromium the owner is signed into, so
# a caller must present this runner's own token: `Authorization: Bearer <token>`. It is the agent.v1 model
# bina-ds uses. The token is minted once into AGENT_TOKEN_FILE (on the app's data volume), the vault reads
# it from there (connections `agent_token`), dgo-extend hands it to the offices that are given this app
# (7cd6e82f), and `dgo remote` presents it. The local `dgo b42 task` reads the file itself (task-client.py).
# Rule 8, two stages: BROWSER42_TASK_AUTH=warn (the default now) serves a caller without the token and logs
# who it was; =refuse answers 401. `/healthz` stays open: it says nothing but the runner's state.
AGENT_TOKEN_FILE = os.environ.get("AGENT_TOKEN_FILE", "")
TASK_AUTH = (os.environ.get("BROWSER42_TASK_AUTH") or "warn").strip().lower()
TOKEN = ""


def load_or_mint_token(path: str) -> str:
    """The runner's token: read from `path`, minted there (0600, written whole) when it is absent or short."""
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            token = fh.read().strip()
        if len(token) >= 32:
            return token
    except OSError:
        pass
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    token = secrets.token_urlsafe(32)
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    os.replace(tmp, path)
    return token


def authorized(header: str, token: str) -> bool:
    """True when `header` is `Bearer <token>` for a real token, compared in constant time."""
    scheme, _, given = header.partition(" ")
    if not token or scheme.lower() != "bearer":          # the scheme is case-insensitive (RFC 7235)
        return False
    return hmac.compare_digest(given.strip().encode(), token.encode())


def handoffs_answer() -> dict:
    """GET /v1/handoffs (DGO-1336): the hand-offs that are news — which app waits for a person in this
    browser, and how the last one ended (handoff.read_records: slug, app, state, a sentence, an episode
    id; never an address, a tab or a code). A console that shows this browser asks it every few seconds,
    this office's own and a linked office's through the agent door (`<alias>.<office>:<port>`), to bring
    the browser to whoever is looking while an app waits. Open like /healthz: it says that a person is
    needed, never where, and nothing in it acts on the browser — the hand-off route itself stays behind
    Caddy's gate."""
    try:
        import handoff                                   # mounted beside this file (docker-compose.yml)
    except ImportError:                                  # pragma: no cover — a container recreated from an older compose
        return {"ok": False, "error": {"code": "no_handoff_module",
                                       "message": "/handoff.py is not mounted in the task runner — recreate it"}}
    return {"ok": True, "handoffs": handoff.read_records()}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - HTTP handler API
        if self.path.split("?", 1)[0] == "/v1/handoffs":
            answer = handoffs_answer()
            self.respond(200 if answer.get("ok") else 503, answer)
            return
        if self.path != "/healthz":
            self.respond(404, {"ok": False, "error": {"code": "not_found", "message": "unknown endpoint"}})
            return
        self.respond(200, build_health())

    def do_POST(self) -> None:  # noqa: N802 - HTTP handler API
        if self.path != "/v1/task":
            self.respond(404, {"ok": False, "error": {"code": "not_found", "message": "unknown endpoint"}})
            return
        if not authorized(self.headers.get("Authorization", ""), TOKEN):
            who = (f"{self.client_address[0]} office={self.headers.get('X-DGO-Office') or '-'} "
                   f"forwarded={self.headers.get('X-Forwarded-For') or '-'}")
            if TASK_AUTH == "refuse":
                print(f"[task-runner] refused a caller without the runner's token: {who}", file=sys.stderr, flush=True)
                self.respond(401, {"ok": False, "error": {"code": "unauthorized", "message":
                                   "this runner needs its token: Authorization: Bearer <AGENT_TOKEN_FILE>"}})
                return
            print(f"[task-runner] served a caller WITHOUT the runner's token (refused once "
                  f"BROWSER42_TASK_AUTH=refuse, DGO-1152): {who}", file=sys.stderr, flush=True)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            request = json.loads(self.rfile.read(length))
        except json.JSONDecodeError as error:
            self.respond(400, {"ok": False, "error": {"code": "invalid_request", "message": str(error)}})
            return
        status, payload = build_response(request, lambda: client_gone(self.connection))
        if status == 499:
            self.close_connection = True                  # nobody to answer
            return
        self.respond(status, payload)

    def respond(self, status: int, payload: dict) -> None:
        body = (json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # its caller hung up before the answer: nothing to say to anyone. On the HP the console drops its own
            # /v1/handoffs poll (answered in 0.07 s) — 41 tracebacks a day in this log, none of them a fault here
            self.close_connection = True
            return

    def log_message(self, _format: str, *_args: object) -> None:
        return


STATE = RunnerState(MAX_CONCURRENT)


if __name__ == "__main__":
    TOKEN = load_or_mint_token(AGENT_TOKEN_FILE)
    if not TOKEN:
        print("[task-runner] no AGENT_TOKEN_FILE: every caller is one without a token "
              f"({'refused' if TASK_AUTH == 'refuse' else 'served and logged'})", file=sys.stderr, flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8766), Handler).serve_forever()