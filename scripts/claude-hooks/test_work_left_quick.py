#!/usr/bin/env python3
"""test_work_left_quick.py — a short question, answered, ends at once (DGO-2907).

Run beside work-left.py: `python3 test_work_left_quick.py`.

WHY. The owner asked «היי מה השעה» from his phone. The answer was whole at 6.2 s; the Stop hook sent the model back with
the stupid-stop checklist, and the turn ended at 8.5 s with «no open work is left in this conversation» under the answer.
A conversation that did work, waits, hands back a question or was asked for much is held as before.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "work-left.py")
spec = importlib.util.spec_from_file_location("work_left", HOOK)
wl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wl)
FAILED = []
AZARIA = "\n\n(השיחה הזאת נפתחה אצל עזריה, בלשכה: אתה עזריה, בלשון זכר, ועונה בשמו. אם שואלים איזה מודל עונה, אומרים את שמו האמיתי.)"


def check(name, got, want):
    print(("PASS  " if got == want else "FAIL  ") + name + ("" if got == want else "   got %r" % (got,)))
    if got != want:
        FAILED.append(name)


def person(text, **more):
    return dict({"type": "user", "message": {"role": "user", "content": text}}, **more)


def words(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def call(command="date", name="Bash", **inp):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t", "name": name, "input": dict({"command": command}, **inp)}]}}


def result(text="13:36"):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": text}]}}


# what the CLI keeps of a request it sent: a row whose `user` is no person (seen in 2.1.355's transcripts)
BLOB = {"type": "api-request-blob", "message": {"role": "user", "content": [{"type": "text", "text": "<system-reminder>\n" + "brief " * 400}]}}
ASKED = person("היי מה השעה" + AZARIA)
CASES = [
    ("the owner's «what time is it», one command", [ASKED, BLOB, call(), result(), words("השעה 13:36.")], True),
    ("«hi», answered with an offer of help", [person("היי" + AZARIA), BLOB, words("היי! במה אפשר לעזור?")], True),
    ("a second short question in the same conversation", [ASKED, words("13:36."), person("ומה התאריך"), words("28 בדצמבר.")], True),
    ("three commands are work", [ASKED, call(), result(), call(), result(), call(), result(), words("זהו.")], False),
    ("the disk, read in one line", [person("כמה מקום פנוי יש בדיסק?"), call("df -h / 2>&1 | tail -1; free -m"), result(), words("25GB.")], True),
    ("«what's the time», in English", [person("hey, what time is it"), words("13:36.")], True),
    ("an order that was not done", [person("תעלה את האתר"), words("תגיד לי אם לעלות.")], False),
    ("«go on», stopped early", [person("תמשיך"), call("git status"), result(), words("נשארו שלושה דברים.")], False),
    ("a question answered with a question", [person("מה מצב האתר"), words("איזה אתר?")], False),
    ("a file written by a command", [person("מה השעה"), call("date > /tmp/x"), result(), words("נשמר.")], False),
    ("…or changed in place", [person("מה השעה"), call("ls; sed -i s/a/b/ f"), result(), words("תוקן.")], False),
    ("work handed to another agent", [person("מה השעה"), call("./dgo azaria new -F x"), result(), words("נשלח.")], False),
    ("a brief whose second paragraph opens with (", [person("מה צריך לעשות:\n\n(א) להעלות\n(ב) לבדוק " + "עוד " * 30), words("בסדר.")], False),
    ("a file was written", [ASKED, call(name="Edit", file_path="a"), result(), words("תוקן.")], False),
    ("…in an earlier turn of it", [person("תקן"), call(name="Write", file_path="a"), result(), words("תוקן."), person("תודה"), words("בשמחה.")], False),
    ("a commit was made", [ASKED, call("git commit -m x"), result(), words("נשמר.")], False),
    ("an item was opened", [ASKED, call("./dgo project-pln tasks new DGO \"x\""), result(), words("נפתח.")], False),
    ("a job was left running", [ASKED, call("make", run_in_background=True), result(), words("רץ.")], False),
    ("it hands the decision back", [person("תעלה את האתר"), words("לעלות עכשיו?")], False),
    ("it ends on a wait", [person("תעלה את האתר"), words("אני ממתין לאישור שלך.")], False),
    ("much was asked", [person("תעשה " + "עוד דבר " * 20), words("בסדר.")], False),
    ("no words were written", [ASKED, call(), result()], False),
]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "t.jsonl")
        for name, rows, want in CASES:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            check(name, wl.quick_answer({"transcript_path": path}), want)
        check("a transcript that is not there is not quick", wl.quick_answer({"transcript_path": path + ".none"}), False)

        # the hook itself, in a checkout: the quick one ends, the same conversation after a third command is held
        repo = os.path.join(tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "hp-dgo", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
                        "--allow-empty", "-m", "first"], check=True)
        for name, rows, want in (("the hook lets it end", CASES[0][1], 0), ("the hook holds one that worked", CASES[3][1], 2)):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            r = subprocess.run([sys.executable, HOOK], cwd=repo, env=dict(os.environ, CLAUDE_PROJECT_DIR=repo), stderr=subprocess.PIPE,
                               input=json.dumps({"session_id": "s", "transcript_path": path, "stop_hook_active": False}).encode("utf-8"))
            check(name, r.returncode, want)
    print("%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
