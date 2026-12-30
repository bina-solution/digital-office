#!/usr/bin/env python3
"""lib.sh netns_rejoin: a container in another's network namespace is recreated when that one was replaced, and the engine is
asked for all the containers at once — it runs after every `up`, with the heavy-job slot held (DGO-4590).

    python3 scripts/test_netns_rejoin.py
"""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parent / "lib.sh"
FUNC = re.search(r"^netns_rejoin\(\) \{\n.*?^\}\n", LIB.read_text(encoding="utf-8"), re.M | re.S).group(0)
# an engine of its own: `docker inspect -f <format> <id…>` over a table, each call noted
DOCKER = r'''#!/usr/bin/env python3
import json, os, re, sys
with open(os.environ["CALLS"], "a") as f: f.write("x\n")
rows = json.load(open(os.environ["TABLE"])); fmt, ids, rc = sys.argv[3], sys.argv[4:], 0
for i in ids:
    r = next((r for r in rows if r["Id"].startswith(i)), None)
    if not r: rc = 1; continue
    out = re.sub(r"\{\{if \.State\.Running\}\}(.*?)\{\{end\}\}", lambda m: m[1] if r["Running"] else "", fmt)
    for k, v in {".Id": r["Id"], ".State.Running": str(r["Running"]).lower(), ".State.StartedAt": r["At"], ".HostConfig.NetworkMode": r["Net"],
                 'index .Config.Labels "com.docker.compose.service"': r["Svc"]}.items(): out = out.replace("{{%s}}" % k, v)
    print(out)
sys.exit(rc)
'''


def box(svc, n, at, net="bridge", running=True, project=True):
    return {"Id": f"{n:x}" * 32 + "0" * 32, "Svc": svc, "At": f"2026-12-29T{at}Z", "Net": net, "Running": running, "project": project}


def rejoin(rows):
    with tempfile.TemporaryDirectory() as t:
        t = Path(t); (t / "docker").write_text(DOCKER); (t / "docker").chmod(0o755); (t / "table").write_text(json.dumps(rows)); (t / "calls").touch()
        ps = "\n".join(f'{r["Id"][:12]} {r["Svc"]}' for r in rows if r["project"])
        sh = f'{FUNC}\nsay() {{ :; }}; _dcx_run() {{ if [ "$1" = ps ]; then printf "%s\\n" "$PS"; else echo "$*"; fi; }}; netns_rejoin; echo "rc $?"'
        p = subprocess.run(["bash", "-c", sh], env={**os.environ, "PATH": f'{t}:{os.environ["PATH"]}', "TABLE": str(t / "table"), "CALLS": str(t / "calls"), "PS": ps},
                           capture_output=True, text=True, timeout=120)
        return p.stdout.split("\n")[:-1], len((t / "calls").read_text().split())


NET = box("net", 1, "10:00:00.5")


class Rejoin(unittest.TestCase):
    def test_in_place(self):
        self.assertEqual(rejoin([NET, box("link", 2, "10:00:01.1", "container:" + NET["Id"]), box("web", 3, "09:00:00")])[0], ["rc 0"])

    def test_the_same_second_is_in_place(self):
        self.assertEqual(rejoin([NET, box("link", 2, "10:00:00", "container:" + NET["Id"])])[0], ["rc 0"])

    def test_owner_started_after_it(self):
        self.assertEqual(rejoin([NET, box("link", 2, "09:59:59.9", "container:" + NET["Id"])])[0], ["up -d --no-deps --force-recreate link", "rc 0"])

    def test_owner_gone_stopped_and_one_well(self):
        off = box("off", 4, "08:00:00", running=False)
        rows = [NET, off, box("a", 2, "10:00:01", "container:" + "f" * 64), box("b", 3, "10:00:01", "container:" + off["Id"]), box("c", 5, "10:00:01", "container:" + NET["Id"])]
        self.assertEqual(rejoin(rows)[0], ["up -d --no-deps --force-recreate a b", "rc 0"])

    def test_owner_of_another_project(self):
        out = box("other", 6, "10:00:00", project=False)
        self.assertEqual(rejoin([out, box("link", 2, "10:00:01", "container:" + out["Id"])])[0], ["rc 0"])
        self.assertEqual(rejoin([out, box("link", 2, "09:00:00", "container:" + out["Id"])])[0], ["up -d --no-deps --force-recreate link", "rc 0"])

    def test_no_containers(self):
        self.assertEqual(rejoin([]), (["rc 0"], 0))

    def test_the_engine_is_asked_once_for_them_all(self):
        rows = [NET, box("link", 2, "10:00:01", "container:" + NET["Id"])] + [box(f"s{i}", i, "09:00:00") for i in range(16, 76)]
        out, calls = rejoin(rows)
        self.assertEqual(out, ["rc 0"]); self.assertEqual(calls, 1)


if __name__ == "__main__":
    unittest.main()
