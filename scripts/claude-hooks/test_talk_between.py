#!/usr/bin/env python3
"""test_talk_between — a session silent past three commands is told to speak, and nothing else ever comes of it (DGO-4537).

    python3 scripts/claude-hooks/test_talk_between.py

It runs the hook with the CLI's own input on stdin, against transcripts of the CLI's own rows, and reads what it answers.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HOOK = Path(__file__).resolve().with_name("talk-between")


def row(block, **more):
    return json.dumps({"isSidechain": False, "type": "assistant", "message": {"role": "assistant", "content": [block]}, **more},
                      separators=(",", ":"), ensure_ascii=False)


def said(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}}, separators=(",", ":"))


CALL = row({"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": 'echo "type":"text","text":"x"'}})
DONE = json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "y" * 3000}]}}, separators=(",", ":"))
WORD = row({"type": "thinking", "thinking": "מצאתי", "signature": "s"}, thinkingDisplay="updates")
EMPTY = row({"type": "thinking", "thinking": "", "signature": "s"}, thinkingDisplay="updates")
THOUGHT = row({"type": "thinking", "thinking": "private", "signature": "s"}, thinkingDisplay="summarized")
TEXT = row({"type": "text", "text": "words"})
SHOT = DONE.replace("y" * 3000, "y" * 700000)
HELPER = row({"type": "tool_use", "id": "h", "name": "Bash", "input": {}}, isSidechain=True).replace('"isSidechain":false', '"isSidechain":true')

CASES = [
    ("three commands are his «2-3»: nothing", [said("go"), CALL, DONE, CALL, DONE, CALL], 0),
    ("the fourth with no word is told", [said("go"), CALL, DONE, CALL, CALL, CALL, DONE], 4),
    ("an update is a word", [said("go"), CALL, CALL, CALL, CALL, WORD, CALL, CALL], 0),
    ("a text is a word", [said("go"), CALL, CALL, CALL, CALL, TEXT, CALL], 0),
    ("empty reasoning is none", [said("go"), CALL, CALL, EMPTY, CALL, CALL, CALL], 5),
    ("reasoning shown with its text is none", [said("go"), CALL, CALL, THOUGHT, CALL, CALL], 4),
    ("his own message starts again", [CALL, CALL, CALL, CALL, CALL, said("and this"), CALL], 0),
    ("screenshots between them hide none of them", [said("go")] + [CALL, SHOT] * 5, 5),
    ("a sub-agent's commands are not the session's", [said("go"), CALL, HELPER, HELPER, HELPER, HELPER], 0),
]


def ask(payload: str):
    p = subprocess.Popen(["bash", str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:                                         # written by hand: subprocess.run says nothing of a reader that left early
        p.stdin.write(payload)
        p.stdin.close()
    except BrokenPipeError:
        p.kill()
        return "the input was not read to its end", ""
    out = p.stdout.read()
    return p.wait(timeout=30), out.strip()


def main() -> int:
    bad = []
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "s.jsonl"
        head = {"session_id": "s", "transcript_path": str(f), "cwd": d, "hook_event_name": "PostToolBatch"}
        calls = {"tool_calls": [{"tool_input": {"command": '"agent_id":"in a call"'}, "tool_response": "z" * 200000}]}
        one = lambda **k: json.dumps({**head, **k, **calls}, separators=(",", ":"))  # noqa: E731
        for name, rows, want in CASES:
            f.write_text("\n".join(rows) + "\n", encoding="utf-8")
            code, out = ask(one())
            told = json.loads(out)["hookSpecificOutput"] if out else {}
            text = told.get("additionalContext", "")
            ok = code == 0 and (f"for {want} commands" in text and "do not stop" in text and told["hookEventName"] == "PostToolBatch" if want else not out)
            print("ok  " if ok else "FAIL", name)
            bad += [] if ok else [(name, code, out)]
        f.write_text("\n".join([CALL] * 9) + "\n", encoding="utf-8")
        for name, payload in [("a sub-agent's own batch", one(agent_id="a1")), ("no transcript", one(transcript_path=d + "/none")),
                              ("no input", ""), ("not JSON", "x" * 9000)]:
            code, out = ask(payload)
            ok = (code, out) == (0, "")
            print("ok  " if ok else "FAIL", name + ": silent, exit 0")
            bad += [] if ok else [(name, code, out)]
    for b in bad:
        print("  ", b)
    print(f"{len(CASES) + 4 - len(bad)} passed, {len(bad)} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
