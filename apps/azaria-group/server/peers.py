"""Who writes to this service (DGO-4354): who may command the group, the bot's token, a message into the group.

The port is on the office's shared network, where every app's container reaches it, and the office's sign-in runs at the
edge, not here. The screens beside this one answer only the edge, the console and `dgo-net`
(apps/claude-code/adapter/peers.mjs); here one app also writes by its work: Azaria, whose settings choose the group's
model (apps/azaria/adapter/faces.mjs). The app's own CLI comes over the loopback.

A write of anyone else is refused (403) and said in the log. It was only said from 2026-12-29 08:22Z: the log named no
caller of the office's own, and every other app that names this service (security, bina-claude, meet-telegram) only
reads it. Reads are not asked about.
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
    said = env.get("AZARIA_GROUP_WRITE_PEERS") or "traefik-%s,console-%s,dgo-net,azaria" % (dn, dn)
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
    """One line for a write of a peer the office does not know. True when it was one: the caller refuses it."""
    if (gate or GATE).allowed(address):
        return False
    (out or sys.stderr).write("[azaria-group] write-peer unknown %s %s (refused; DGO-4354)\n" % (address, path))
    return True
