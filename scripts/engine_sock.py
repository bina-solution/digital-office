"""engine_sock.py — this office's engine socket, as scripts/lib.sh names it and chooses it (DGO-2484), for Python.

The two paths are read from lib.sh's one definition (DGO_PROJECT_SOCK / DGO_FORMER_SOCK), and the choice is its
dgo_default_sock's: the former path while it is a socket (or while the project's is not one either), else the
project's — so the CLI rename (cli-108) changes lib.sh and every caller of this at once. scripts/engine-sock.sh is the
same for shell.

    from engine_sock import host, docker_cmd     # sys.path: this folder (scripts/)
    host()        → "unix:///run/…sock", or "" when lib.sh cannot be read
    docker_cmd()  → "docker -H unix:///run/…sock", or "docker" when there is no socket to name
"""
import os
import re
import stat
from pathlib import Path

LIB = Path(__file__).resolve().parent / "lib.sh"


def socks() -> dict:
    """{"DGO_PROJECT_SOCK": path, "DGO_FORMER_SOCK": path} as lib.sh defines them (missing keys when it cannot be read)."""
    found = {}
    try:
        for row in LIB.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"(DGO_PROJECT_SOCK|DGO_FORMER_SOCK)=(/\S+)", row)
            if m:
                found.setdefault(m.group(1), m.group(2))
    except OSError:
        pass
    return found


def _is_sock(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def chosen() -> str:
    """The path dgo_default_sock prints; "" when lib.sh names neither."""
    s = socks()
    former, project = s.get("DGO_FORMER_SOCK", ""), s.get("DGO_PROJECT_SOCK", "")
    if former and (_is_sock(former) or not project or not _is_sock(project)):
        return former
    return project


def host() -> str:
    path = chosen()
    return "unix://" + path if path else ""


def docker_cmd() -> str:
    h = host()
    return "docker -H " + h if h and _is_sock(chosen()) else "docker"
