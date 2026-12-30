"""A slow or silent Docker costs the callers who wait together one try and one more, not two each (identity._fresh, DGO-4719).

Run: python3 platform-base/connections/test_identity_slow_docker.py

Each caller used to ask Docker again in its turn on the lock, up to its whole timeout, whenever the try before it had
failed. So ten callers of a daemon that does not answer waited ten timeouts, /healthz among them.
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import identity as I  # noqa: E402

fails = []
SLOW = 0.3
CALLERS = 10


def check(name, ok, detail=""):
    if not ok:
        fails.append(name)
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def together(call, answer):
    """CALLERS threads run `call` at once against a Docker that takes SLOW to give `answer`: (tries, seconds, results)."""
    tries, out, gate = [], [], threading.Barrier(CALLERS)
    I._cache.update({"at": 0.0, "by_ip": {}, "by_id": {}, "available": False})

    def snap():
        tries.append(1)
        time.sleep(SLOW)
        return answer

    def one():
        gate.wait()
        out.append(call())

    I._snapshot = snap
    threads = [threading.Thread(target=one) for _ in range(CALLERS)]
    began = time.time()
    [t.start() for t in threads]
    [t.join() for t in threads]
    return len(tries), time.time() - began, out


rec = {"container_id": "a" * 64, "container_name": "azaria", "service": "azaria", "project": "p", "app": "azaria",
       "ips": ["10.0.0.2"]}
up = {"by_ip": {"10.0.0.2": [rec]}, "by_id": {rec["container_id"]: rec}}

tries, took, out = together(I.docker_available, None)
check("ten callers of a silent Docker share one try and one more", tries == 2, f"{tries} tries in {took:.1f}s")
check("…and all are told it is not available", out == [False] * CALLERS, str(out))

tries, took, out = together(lambda: I.identify("10.0.0.2"), None)
check("…and identify's callers share them as well", tries == 2, f"{tries} tries in {took:.1f}s")
check("…and names nobody while Docker is silent", not any(o["ok"] for o in out))

tries, took, out = together(lambda: I.identify("10.0.0.2"), up)
check("a slow Docker that answers is asked once, and everyone is named", tries == 1 and all(o["ok"] for o in out),
      f"{tries} tries")

I._snapshot = lambda: None
I._cache["at"] = 0.0
check("a failed try does not leave the rows of before in use", not I.identify("10.0.0.2")["ok"])
I._snapshot = lambda: up
check("a caller who comes after a failed try asks again, and is named", I.identify("10.0.0.2")["ok"])

answers = [None, up]
I._snapshot = lambda: answers.pop(0)
I._cache.update({"at": 0.0, "available": False})
check("a Docker that failed once is asked once more in the same call", I.identify("10.0.0.2")["ok"])

print(f"{len(fails)} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
