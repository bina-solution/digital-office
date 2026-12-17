#!/usr/bin/env python3
"""test_cheap_stats.py — a collection asks the engine once, not ~160 times, and shows the same numbers (DGO-2818).

On the HP (80 running, 2026-12-04) every collection inspected every container and asked the engine for each running
one's stats: ~0.5 s of this service's CPU and ~0.3 s of the engine's, every 10 s while anything polled. Now the list
is one call, a container is inspected again only when its line changes, and the stats are read from the cgroup files
the engine itself reads — measured equal for all 80, the CPU share within a percent. A fake host and a fake engine.

    python3 platform-base/machine/test_cheap_stats.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402
import docker  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


class C:
    """A container as docker-py gives it: an id and its inspect."""
    def __init__(self, cid, pid=7, mode="bridge"):
        self.id, self.short_id, self.name, self.status = cid, cid[:12], cid, "running"
        self.attrs = {"State": {"Pid": pid, "Status": "running"}, "HostConfig": {"NetworkMode": mode}}


def host(root: Path, cid: str, limit: int, pid: int = 7):
    cg = root / "sys/fs/cgroup"
    for rel, text in ((f"cpuacct/docker/{cid}/cpuacct.usage", "5000000000\n"),
                      (f"memory/docker/{cid}/memory.usage_in_bytes", "300000000\n"),
                      (f"memory/docker/{cid}/memory.limit_in_bytes", f"{limit}\n"),
                      (f"memory/docker/{cid}/memory.stat", "cache 100000000\nrss 200000000\ntotal_cache 1\n"),
                      (f"pids/docker/{cid}/pids.current", "12\n")):
        (cg / rel).parent.mkdir(parents=True, exist_ok=True)
        (cg / rel).write_text(text)
    (root / f"proc/{pid}/net").mkdir(parents=True, exist_ok=True)
    (root / f"proc/{pid}/net/dev").write_text(
        "Inter-|   Receive |  Transmit\n face |bytes packets|bytes packets\n"
        "    lo: 999 1 0 0 0 0 0 0 999 1 0 0 0 0 0 0\n"
        "  eth0: 1000 2 0 0 0 0 0 0 2000 3 0 0 0 0 0 0\n"
        "  eth1: 10 1 0 0 0 0 0 0 20 1 0 0 0 0 0 0\n"
        "   wg0: 500000 9 0 0 0 0 0 0 600000 9 0 0 0 0 0 0\n")


with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    (root / "proc").mkdir()
    (root / "proc/stat").write_text("cpu  100 0 50 1000 5 0 5 7 0 0\ncpu0 50 0 25 500 2 0 2 3 0 0\n"
                                    "cpu1 50 0 25 500 3 0 3 4 0 0\nintr 1\n")
    (root / "proc/meminfo").write_text("MemTotal:       1000 kB\nMemAvailable:    500 kB\n")
    app.HOST_ROOT = root
    host(root, "unlimited", 9223372036854771712)
    s = app._cgroup_stats(C("unlimited"))
    check(s is not None and s["cpu_stats"]["cpu_usage"]["total_usage"] == 5_000_000_000, "CPU time from cpuacct.usage")
    tick = 1_000_000_000 // app.os.sysconf("SC_CLK_TCK")
    check(s["cpu_stats"]["system_cpu_usage"] == (100 + 50 + 1000 + 5 + 5) * tick and s["cpu_stats"]["online_cpus"] == 2,
          "the host's time as the engine sums it (user … softirq, not steal) and its online CPUs")
    check(s["memory_stats"] == {"usage": 300000000, "limit": 1024000, "stats": {"cache": 100000000}},
          "memory: usage and cache as read; no limit set → the host's memory, as the engine says it")
    check(s["pids_stats"] == {"current": 12}, "pids")
    check(s["networks"] == {"eth0": {"rx_bytes": 1000, "tx_bytes": 2000}, "eth1": {"rx_bytes": 10, "tx_bytes": 20}},
          "the network: the container's eth* only — not lo, not a WireGuard interface inside it")
    app._host_mem[:] = [0.0, 0]
    host(root, "capped", 268435456, pid=8)
    (root / "proc/meminfo").write_text("MemTotal:       10000000 kB\n")
    app._host_mem[:] = [0.0, 0]
    check(app._cgroup_stats(C("capped", pid=8))["memory_stats"]["limit"] == 268435456,
          "a set limit under the host's memory is the container's own")
    check(app._cgroup_stats(C("capped", pid=8, mode="host"))["networks"] == {}, "a host-network container: no networks")
    check(app._cgroup_stats(C("absent")) is None, "no cgroup files (v2, another layout) → None: the engine is asked")
    acct = root / "sys/fs/cgroup/cpuacct/docker/capped/cpuacct.usage"
    joined = root / "sys/fs/cgroup/cpu,cpuacct/docker/capped/cpuacct.usage"
    joined.parent.mkdir(parents=True, exist_ok=True)
    acct.rename(joined)
    check((app._cgroup_stats(C("capped", pid=8)) or {}).get("cpu_stats", {}).get("cpu_usage", {}).get("total_usage")
          == 5_000_000_000, "a host that mounts cpu,cpuacct as one: read there, as history.py does")
    (root / "proc/stat").write_text("cpu  200 0 50 1000 5 0 5 7 0 0\ncpu0 1\ncpu1 1\n")
    check(app._cgroup_stats(C("capped", pid=8))["cpu_stats"]["system_cpu_usage"] == (200 + 50 + 1000 + 5 + 5) * tick,
          "the host's CPU time read with each container, not from a moment before")
    check(app._cgroup_stats(C("capped", pid=0)) is None, "no process to read the network of → None")
    check(app._cgroup_stats(C("capped", pid=99)) is None, "a process not readable here → None")


class Api:
    def __init__(self):
        self.rows = []

    def containers(self, all=False):
        return list(self.rows)


class Containers:
    def __init__(self):
        self.gets, self.gone = [], set()

    def get(self, cid):
        self.gets.append(cid)
        if cid in self.gone:
            raise docker.errors.NotFound("gone")
        return C(cid)


class Client:
    def __init__(self):
        self.api, self.containers = Api(), Containers()


cl = Client()
app._docker_client = cl
app._inspected.clear()
line = lambda cid, status="Up 2 hours (healthy)": {"Id": cid, "State": "running", "Status": status, "Created": 1}
cl.api.rows = [line("a"), line("b")]
check([c.id for c in app._listed_containers()] == ["a", "b"] and cl.containers.gets == ["a", "b"],
      "the first collection inspects each, in the list's order")
cl.containers.gets.clear()
app._listed_containers()
check(cl.containers.gets == [], "the next: nothing changed, no inspect — one list call")
cl.api.rows = [line("a", "Up 2 hours (unhealthy)"), line("b")]
app._listed_containers()
check(cl.containers.gets == ["a"], "a line that changed (its health) is inspected again, the other not")
cl.containers.gets.clear()
renamed = dict(line("b"), Names=["/dcf4331f74a4_b"])
cl.api.rows = [line("a", "Up 2 hours (unhealthy)"), renamed]
app._listed_containers()
check(cl.containers.gets == ["b"], "a renamed container (compose names a new one, then renames it) is inspected again")
cl.containers.gets.clear()
cid, (key, at, obj) = "a", app._inspected["a"]
app._inspected["a"] = (key, at - app.INSPECT_KEEP_S - 1, obj)
app._listed_containers()
check(cl.containers.gets == ["a"], "an entry older than INSPECT_KEEP_S is inspected again, its line the same or not")
cl.containers.gets.clear()
app._prev_cpu_at = 0.0
app.asyncio.run(app._containers(include_stats=False))
check(sorted(cl.containers.gets) == ["a", "b"], "a cold collection forgets what was kept: a restart nobody watched can "
                                                "leave the line as it was («Up 5 hours» before and after)")
cl.containers.gets.clear()
cl.api.rows = [line("b"), line("c")]
cl.containers.gone = {"c"}
out = app._listed_containers()
check([c.id for c in out] == ["b"] and "a" not in app._inspected, "a container gone from the list is forgotten; one "
                                                                    "gone between the list and its inspect is left out")

print(f"\n{'FAIL' if FAIL else 'PASS'} — {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
