#!/usr/bin/env python3
"""measure-first-words — the office's first words, measured where the owner asked for them (DGO-2907).

    python3 scripts/measure-first-words.py            # the two doors, three runs each, as a table
    python3 scripts/measure-first-words.py --quick    # only the relay's quick path (the group / app door)
    python3 scripts/measure-first-words.py --api      # only the agent.v1 API door
    python3 scripts/measure-first-words.py --json

WHY. The owner, msg 3216: «זמן תגובה מהמודל אמור להיות פחות מ0.3 בapi וגג 0.7 דרך יישום לשכה כמו קלוד דסקטופ» — and
«לא צריך לשלוח קיבלתי». Two numbers, two doors, and until now neither was measured the same way twice:

  app   the relay's quick path (apps/azaria-group/relay/quick.py, DGO-2758): the model is asked with a SHORT brief
        and its own first letter is the reply — what a person reading the group (or an app that uses the same door)
        sees first.
  api   a real session on the agent.v1 door: POST /v1/sessions, then POST …/messages, and the stream's first
        `assistant` event — the whole turn the caller waits for: the harness's turn start, the model's first word.

WHAT IT COSTS. Each API run opens a session and asks the model one word (a few hundred tokens). Each quick run is one
short stream. Nothing is written to the office, and the sessions it opens are named here so they can be archived.

WHERE THE FLOOR IS. Measured 2026-12-07 00:0xZ on the HP with the office's one configured provider (DeepSeek):
quick 0.41 s, API cold 1.34 s / warm 0.94 s, and the very first session of the process 2.2 s. A 0.3 s API target is
BELOW what the provider itself delivers on a minimal prompt (0.41 s) — the office can reach it only with a provider
whose first letter is that fast; the script prints that line rather than pretending otherwise.
"""
from __future__ import annotations

import json
import statistics
import subprocess
import sys
import threading
import time
import urllib.request

# G10: this file prints Hebrew (its two doors, named on the owner's own words); python on Windows would
# write it in the console's codepage and die on its own output.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

API = "http://bina-ds:3081"
RELAY = "azaria-group-relay-hp"
RUNS = 3


def _tok() -> str:
    out = subprocess.run(["docker", "exec", "bina-ds-hp", "sh", "-c",
                          'for f in /data/api-token /state/api-token $AGENT_TOKEN_FILE; do [ -r "$f" ] && cat "$f" && break; done'],
                         capture_output=True, text=True, timeout=30)
    t = out.stdout.strip()
    if not t:
        raise SystemExit("measure-first-words: no action token in bina-ds-hp (is the app up?)")
    return t


def _api_run(tok: str, sid: str | None) -> dict:
    """one turn on the agent.v1 door: the first `assistant` event after the message is posted"""
    base = {"authorization": "Bearer " + tok, "content-type": "application/json"}

    def post(path, body):
        req = urllib.request.Request(API + path, data=json.dumps(body).encode(), headers=base, method="POST")
        return json.loads(urllib.request.urlopen(req, timeout=20).read())

    cold = sid is None
    if cold:
        sid = post("/v1/sessions", {})["id"]
    got = {"first": None, "turn": None}

    def reader():
        req = urllib.request.Request(f"{API}/v1/sessions/{sid}/events?since=-1",
                                     headers={"authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=90) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    d = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if d.get("type") == "step.start" and got["turn"] is None:
                    got["turn"] = time.perf_counter()
                if d.get("type") == "assistant" and got["first"] is None:
                    got["first"] = time.perf_counter()
                    got["text"] = (d.get("text") or "")[:40]
                    return

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    time.sleep(0.8)
    t0 = time.perf_counter()
    post(f"/v1/sessions/{sid}/messages", {"text": "ענה במילה אחת בלבד: שלום"})
    th.join(timeout=60)
    now = time.perf_counter()
    return {"session": sid, "cold": cold, "turn_start_s": round((got["turn"] or now) - t0, 3),
            "first_word_s": round((got["first"] or now) - t0, 3), "words": got.get("text", "")}


QUICK = r"""
import sys, time, json
sys.path.insert(0, '/repo/apps/azaria-group/relay')
import quick
c = quick.Quick(); c.warm()
t0 = time.time(); first = None; text = ""
for piece in c.stream({'provider': 'deepseek-official', 'model': 'deepseek-chat'},
                      'Answer in Hebrew, one short sentence.', 'שלום, מה שלומך?'):
    if first is None:
        first = time.time() - t0; text = (piece or '')[:40]; break
print(json.dumps({'first_word_s': round(first, 3) if first else None, 'words': text}))
"""


def _quick_run() -> dict:
    out = subprocess.run(["docker", "exec", RELAY, "python3", "-c", QUICK], capture_output=True, text=True, timeout=180)
    for line in reversed(out.stdout.strip().split("\n")):
        if line.startswith("{"):
            return json.loads(line)
    raise SystemExit("measure-first-words: the quick path answered nothing — " + (out.stderr.strip()[-300:] or "no output"))


def main(argv: list[str]) -> int:
    want_api = "--quick" not in argv
    want_quick = "--api" not in argv
    as_json = "--json" in argv
    runs = {"quick": [], "api_cold": [], "api_warm": []}
    sid = None
    if want_quick:
        for _ in range(RUNS):
            runs["quick"].append(_quick_run()["first_word_s"])
    if want_api:
        tok = _tok()
        for i in range(RUNS):
            r = _api_run(tok, sid if i else None)
            sid = r["session"]
            runs["api_cold" if i == 0 else "api_warm"].append(r["first_word_s"])
    table = {k: {"runs": v, "median_s": round(statistics.median([x for x in v if x]), 3) if any(v) else None}
             for k, v in runs.items() if v}
    if as_json:
        print(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()), "table": table}, ensure_ascii=False))
        return 0
    print("first words — the office, measured %s" % time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()))
    print("  the owner's targets (msg 3216): app ≤ 0.7 s · API < 0.3 s")
    for k, v in table.items():
        print("  %-10s median %.3f s   runs %s" % (k, v["median_s"] or 0, v["runs"]))
    med = table.get("quick", {}).get("median_s")
    if med and med > 0.3:
        print("  the 0.3 s API target is below the provider's own first letter (%.2f s on a MINIMAL prompt):"
              " it is met by a faster provider, not by a smaller prompt" % med)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
