"""Who writes to this door (DGO-4722): the choice of a version, and how this DGO updates.

The port is on the office's shared network, where every app's container reaches it, and the console's sign-in and its
`people: admins` stand in front of the screen alone. Two write here by their work: the console, which carries the
screen, and azaria-group, which hands over the choice it kept (apps/azaria-group/server/release.py). The link proxy is
the console of a linked DGO.

FIRST STAGE: a write of anyone else is said in the log and served. AGENTS.md, «Tightening a contract»: warn, read the
log, and refuse only when it names no caller of the office's own. The same rule as apps/azaria-group/server/peers.py,
kept here because an app does not reach into another.
"""
import os
import socket
import sys
import threading
import time

TTL = 10.0       # a recreated edge has a new address: the names are asked again at most this often
MISS = 3.0       # a stranger forces a fresh lookup at most this often
LOOPBACK = {"127.0.0.1", "::1"}


def names(env=os.environ) -> list:
    dn = env.get("DEPLOYMENT_NAME") or "bina-deployment"
    said = env.get("UPDATES_WRITE_PEERS") or "console-%s,dgo-net,azaria-group" % dn
    return [n.strip() for n in said.split(",") if n.strip()]


def _lookup(name) -> set:
    return {row[4][0] for row in socket.getaddrinfo(name, None)}


class Gate:
    def __init__(self, who, lookup=_lookup, clock=time.monotonic):
        self.who, self.lookup, self.clock = who, lookup, clock
        self.known, self.at, self.lock = {}, None, threading.Lock()

    def _refresh(self):
        for name in self.who:
            try:
                self.known[name] = set(self.lookup(name))
            except socket.gaierror as e:
                if e.errno == socket.EAI_NONAME:       # DNS says it is gone; a moment's failure keeps the last answer
                    self.known.pop(name, None)
            except OSError:
                pass
        self.at = self.clock()

    def allowed(self, address) -> bool:
        ip = str(address or "")
        ip = ip[7:] if ip.startswith("::ffff:") else ip
        if ip in LOOPBACK:
            return True
        with self.lock:
            here = any(ip in a for a in self.known.values())
            age = None if self.at is None else self.clock() - self.at
            if age is None or age > (TTL if here else MISS):
                self._refresh()
                here = any(ip in a for a in self.known.values())
            return here


GATE = Gate(names())


def note(address, path, gate=None, out=None) -> bool:
    """One line for a write of a peer the office does not know. True when it was one."""
    if (gate or GATE).allowed(address):
        return False
    (out or sys.stderr).write("write-peer unknown %s %s (served; DGO-4722)\n" % (address, path))
    return True
