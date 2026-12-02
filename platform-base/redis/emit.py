"""emit.py — tell the office's event stream one event from the HOST: an app's CLI hook (flow.v1, DGO-1885).

    ./dgo redis emit <app> <type> <title> [--data JSON] [--link URL]
    bash platform-base/redis/hooks/emit <app> <type> <title> …       what a hook of another app calls

WHY THIS EXISTS. flowpub.py is the one publisher, and it reaches redis by its name on the office network
(`redis:6379`) — which is where an app's CONTAINER runs. An app's CLI channel runs on the host (`hooks/<verb>`),
where that name means nothing and redis's port is not published: a write the office's own verb made (`./dgo
project-pln tasks done DGO-12`) had no way to be told. This sends it the way the reader beside it already talks
to redis from the host — redis-cli inside the redis container, the password on its stdin (flow.cli) — and builds
the event with flowpub's own `publish_now`, so the contract (fields, cap, TTL, what is refused) stays in flowpub.py
and is written once.

It prints the stream id and exits 0 when redis took the event; 1 when it did not (redis away, refused); 2 for an
event the contract refuses or a command line that is none. A hook ends its call with `|| true`: the stream never
fails the work it tells about. The rule of the contract stands: never a secret in `--data`.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flow     # noqa: E402 — the host's redis-cli transport (FLOW_CONTAINER, FLOW_PW from hooks/emit)
import flowpub  # noqa: E402 — the contract

#: a hook waits this long at most: a redis that does not answer costs the event, never the work
TIMEOUT_S = 8.0
#: the event and its TTL in ONE round trip. publish_now sends the write and the EXPIRE as two commands, and from the
#: host each would be a `docker exec` of its own: a process killed between them leaves a NEW stream with no TTL,
#: which fails the deployment export (hooks/backup) until the next event (the second reader, DGO-1885). This runs
#: the command flowpub built, then renews its key's TTL with flowpub's own number; the EXPIRE publish_now sends
#: next is answered here, not sent again.
LUA_WITH_TTL = 'local r = redis.call(unpack(ARGV, 2)); redis.call("EXPIRE", KEYS[1], ARGV[1]); return cjson.encode(r)'


def host_cmd(timeout: float = TIMEOUT_S):
    """publish_now's `cmd` from the host: redis-cli inside the redis container (flow.cli, the password on stdin)."""
    def cmd(*args: str):
        if args and str(args[0]).upper() == "EXPIRE":
            return 1                                             # set with the event, above
        raw = flow.cli("EVAL", LUA_WITH_TTL, "1", args[1], str(flowpub.TTL_S), *args, timeout=timeout)
        if not raw:
            return ""                                            # redis-cli timed out
        try:
            return json.loads(raw)
        except ValueError:                                       # redis said something else (`OOM …`): not sent
            raise flow.FlowError(f"redis answered: {raw[:200]}") from None
    return cmd


def main(argv: list[str], cmd=None) -> int:
    pos, data, link = [], None, ""
    it = iter(argv)
    for a in it:
        if a == "--data":
            try:
                data = json.loads(next(it, ""))
            except ValueError as e:
                print(f"emit: --data is not JSON: {e}", file=sys.stderr)
                return 2
            if not isinstance(data, dict):
                print("emit: --data must be a JSON object", file=sys.stderr)
                return 2
        elif a == "--link":
            link = next(it, "")
        elif a in ("-h", "--help"):
            print(__doc__.split("\n\n")[0])
            return 0
        elif a == "--":
            pos += list(it)
        else:
            pos.append(a)
    if len(pos) != 3:
        print("emit: <app> <type> <title> [--data JSON] [--link URL]", file=sys.stderr)
        return 2
    if cmd is None:
        if not flow.CONTAINER:
            print("emit: no redis container named (run it as `./dgo redis emit`, not directly)", file=sys.stderr)
            return 1
        cmd = host_cmd()
    try:
        eid = flowpub.publish_now(cmd, pos[0], pos[1], pos[2], data, link)
    except ValueError as e:
        print(f"emit: {e}", file=sys.stderr)
        return 2
    except Exception as e:                                       # noqa: BLE001 — redis away or refusing
        print(f"emit: not sent — {e}", file=sys.stderr)
        return 1
    if not eid:                                                  # flow.cli answers "" when redis-cli timed out
        print("emit: not sent — redis did not answer", file=sys.stderr)
        return 1
    print(eid)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
