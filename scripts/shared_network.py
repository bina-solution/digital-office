"""The docker NAME of this office's shared network, for Python on the host (DGO-2368).

`traefik-network` is the network's KEY in every compose file and, by default, its docker NAME. An office installed
BESIDE another stack on the same engine gives it another name (.env BBOX_SHARED_NETWORK); the compiler checks it and
writes it into .generated/shared-network.override.yml — the one place it is written — and this reads it from there,
by the same line scripts/shared-network reads, never from .env.

    from shared_network import office_network        # with <checkout>/scripts on sys.path
    office_network(REPO)  # -> the default (DEFAULT below), or the office's own name; ValueError when the overlay names none

Code INSIDE a container reads the variable the compiler handed it instead:
    os.environ.get("BBOX_SHARED_NETWORK") or "traefik-network"
"""
from __future__ import annotations

import pathlib
import re

#: The network's default docker name: what an office that names nothing calls it.
DEFAULT = "traefik-network"
OVERLAY = pathlib.Path(".generated") / "shared-network.override.yml"
#: The one line of the overlay that says the name (the compiler writes it; scripts/shared-network reads the same).
NAME_LINE = re.compile(r'^    name: "([A-Za-z0-9][A-Za-z0-9_.-]*)"\s*$', re.M)


def office_network(repo) -> str:
    """The office's network by its docker name. No overlay: the default. An overlay that is there and gives no name,
    or cannot be read, raises ValueError: beside another stack the default is THAT stack's network."""
    path = pathlib.Path(repo) / OVERLAY
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):      # nothing rendered: as scripts/shared-network reads it
        return DEFAULT
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{path} cannot be read ({type(e).__name__}) — render again") from e
    m = NAME_LINE.search(text)
    if not m:
        raise ValueError(f"{path} gives the shared network no name — render again "
                         f"(python3 platform/manager/reconcile.py render)")
    return m.group(1)
