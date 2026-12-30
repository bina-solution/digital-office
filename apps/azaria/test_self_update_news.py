#!/usr/bin/env python3
"""After an update the owner is told what is new, and a part that did not come up is named (DGO-4613, r23).

Runs the REAL `tell_new` of apps/azaria/self-update.sh in bash with `docker` and `notify` stubbed, and the real
tools/whats-new.py on a scripted git and item list.

    python3 apps/azaria/test_self_update_news.py
"""
import importlib.util
import pathlib
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
TEXT = (HERE / "self-update.sh").read_text(encoding="utf-8")
spec = importlib.util.spec_from_file_location("whats_new", HERE / "tools" / "whats-new.py")
news = importlib.util.module_from_spec(spec)
spec.loader.exec_module(news)

UP = "dsh: ready\n"
DOWN = ("dsh: warning: 1 entry did not activate\nold-part (@x/old): pending (waiting for service: a)\n"
        "dsh: warning: 2 entries did not activate\nui-x (@x/ui-x): pending (waiting for service: y)\nturn-undo (/opt/t.js): failed (boom)\noffice-context: hello\n")


def scripted(cmd, _seconds):
    if cmd[0] == "git":
        return "azaria: a (DGO-7)\nazaria: b (DGO-9, DGO-7)\ntidy (DGO-3)\n" + "".join(f"x (DGO-{n})\n" for n in range(20, 40))
    return {"DGO-7": "DGO-7  עזריה: שיחה נמחקת לתמיד\n  state: x\n", "DGO-9": "DGO-9  באג: עזריה: שורה נחתכה\n", "DGO-3": "DGO-3  msg 4751 · עזריה: כל התוכנית\n"}.get(cmd[-1], "")


def told(log, listed="", exists=True, keys=False):
    """The notices `tell_new` sent: [(level, title, body)]."""
    start = TEXT.index("tell_new() {")
    piece = TEXT[start:TEXT.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory() as d:
        tools = pathlib.Path(d, "apps/azaria/tools")
        tools.mkdir(parents=True)
        if exists:
            # `parts` is the real one; `list` says what this case gives it
            tools.joinpath("whats-new.py").write_text(
                f"import runpy, sys\nif sys.argv[1] == 'list':\n    print({listed!r}) if sys.argv[2] == 'BUILT' else sys.exit('no date')\nelse:\n    runpy.run_path({str(HERE / 'tools' / 'whats-new.py')!r}, run_name='__main__')\n")
        pathlib.Path(d, "log").write_text(log)
        script = f"""set -euo pipefail
REPO={d}; APP=azaria
log() {{ :; }}
current_container() {{ echo c1; }}
docker() {{ case "$1" in image) echo BUILT ;; logs) cat {d}/log >&2 ;; esac; }}
notify() {{ printf '%s\\x1f%s\\x1f%s\\x1f%s\\x1e' "$1" "$2" "$3" "$4"; }}
{piece}tell_new sha256:old
"""
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return [tuple(n.split("\x1f"))[:4 if keys else 3] for n in r.stdout.split("\x1e") if n]


class News(unittest.TestCase):
    def test_the_items_titles_without_the_apps_name_each_once(self):
        self.assertEqual(news.listed("then", run=scripted), ["שיחה נמחקת לתמיד", "שורה נחתכה", "ועוד 13"])
        self.assertEqual(news.listed("then", run=lambda *_: ""), [])

    def test_a_program_that_hangs_or_is_missing_gives_no_words(self):
        self.assertEqual([news.out(["sleep", "5"], 0.1), news.out(["no-such-program"], 1), news.out(["false"], 5)], ["", "", ""])

    def test_the_parts_that_did_not_start_are_of_the_last_start(self):
        self.assertEqual(news.parts(UP), [])
        self.assertEqual([p.split(" ")[0] for p in news.parts(DOWN)], ["ui-x", "turn-undo"])

    def test_what_is_new_is_told(self):
        (level, title, body), = told(UP, "שיחה נמחקת לתמיד\nשורה נחתכה")
        self.assertEqual((level, title), ("info", "עזריה עודכן"))
        self.assertIn("שיחה נמחקת לתמיד\nשורה נחתכה", body)

    def test_a_part_that_is_down_is_told_at_once_and_the_list_does_not_replace_it(self):
        (level, _, body, key), (later, _, words, other) = told(DOWN, "שורה נחתכה", keys=True)
        self.assertEqual((level, later), ("warning", "info"))
        self.assertTrue(body.startswith("ui-x "), body)
        self.assertIn("turn-undo", body)
        self.assertIn("שורה נחתכה", words)
        self.assertNotEqual(key, other)

    def test_nothing_new_and_an_older_office_say_nothing(self):
        self.assertEqual(told(UP), [])
        self.assertEqual(told(DOWN, exists=False), [])

    def test_an_update_that_went_well_tells_it_and_a_restart_does_not(self):
        self.assertIn('[ "${verb}" = restart ] || tell_new "${prev}" || true', TEXT)


if __name__ == "__main__":
    unittest.main()
