"""The agent client's former package name (cli-107: scripts/dgo_agent): a caller that still imports it gets dgo_agent.

Kept for one release, until cli-108 — a script or a session written before the rename keeps working, the same module,
the same objects (`from bbox_agent import client` is dgo_agent.client, until cli-108).
"""
import importlib as _importlib
import sys as _sys

_pkg = _importlib.import_module("dgo_agent")
for _name in ("client", "cli", "over_computer", "render"):
    _sys.modules[f"{__name__}.{_name}"] = _importlib.import_module(f"dgo_agent.{_name}")  # bbox_agent.*, until cli-108
_sys.modules[__name__] = _pkg  # bbox_agent itself, until cli-108
