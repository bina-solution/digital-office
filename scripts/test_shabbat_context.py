"""The Shabbat context builder's three judgments (DGO-2855): a group relay is read back as the owner's numbered
message, the office's own turns (briefs, notices, ticks) are never counted as his words, and a meeting's time marks
are kept once a minute."""
import importlib.util
import os

spec = importlib.util.spec_from_file_location(
    "shabbat_context", os.path.join(os.path.dirname(os.path.abspath(__file__)), "shabbat-context.py"))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)


def test_a_relay_is_his_numbered_group_message():
    m = sc.RELAY.match("TG: ED 17:49 UTC msg 2633 זה ממש איטי בכללי\ndesk: ./dgo telegram desk take 2633")
    assert m and m["who"] == "ED" and m["msg"] == "2633" and m["text"] == "זה ממש איטי בכללי"
    assert sc.RELAY.match("TG: N N 16:06 UTC msg 2619 מה עם הלשכה")["who"] == "N N"


def test_the_office_talking_is_not_his():
    for t in ("Shabbat manager tick (DGO-2855) …", "Stop hook feedback: …", "Desk change: the relay moved …",
              "DGO-1298 CLI proof (dgo agent new --json): reply OK", "DGO-1393 — a read-only fact", "/loop 5m",
              "<task-notification>…", "Background subagent agent-3 finished", "You are the office's Shabbat …",
              "You carry Exampleu's open work " + "x" * 400):
        assert sc.not_his(t), t
    for t in ("קדימה תעבור על הפגישה האחרונה", "Move everything out from the .claude directory",
              "Yes", "מה מצב הלשכה, הכל עובד?"):
        assert not sc.not_his(t), t


def test_a_secret_he_pasted_never_reaches_the_file():
    # shapes only — built here, never real (DGO-2906: a token, an API key and SSH keys reached hp-dgo from context-src)
    key = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----"
    for secret in ("github_pat_" + "A1" * 30, "ghp_" + "b" * 36, "sk-" + "c" * 32, "sk-ant-api03-Ab_Cd" + "d" * 40,
                   "sk-proj-" + "f_" * 20, "sk-svcacct-" + "g" * 30, "1234567890:AA" + "e" * 33, key):
        out = sc.redact("קח את זה: " + secret + " ותמשיך")
        assert out == "קח את זה: [REDACTED] ותמשיך", (secret[:12], out)
    # a key cut off before its END: its body goes, and the text after it stays (the built doc's next parts)
    cut = sc.redact("before\n" + key.split("\n-----END")[0] + "\n\n# 2. Every meeting")
    assert cut.startswith("before\n[REDACTED]") and cut.endswith("# 2. Every meeting") and "b3Blbn" not in cut, cut
    assert sc.redact('"text": "the key:\\nsk-' + "h" * 30 + '"') == '"text": "the key:\\n[REDACTED]"'
    for plain in ("תשנה את השמות של המחשבים", "sk-short", "the task-a-b-c is done", "ghp_short",
                  "the task-abcdefghijklmnopqrstuvwxyz is done"):
        assert sc.redact(plain) == plain, plain


def test_a_slash_commands_own_text_is_not_his_but_what_he_typed_after_it_is():
    text = ("# Every directive\n\n### 1 — 2026-07-28 10:00:00\n\nתעשה את זה\n\n"
            "### 2 — 2026-07-28 10:44:28\n\n<command-message>loop</command-message>\n<command-name>/loop</command-name>\n"
            "<command-args>do all work until done</command-args>\n\n"
            "### 3 — 2026-07-28 10:44:28\n\n# /loop — schedule a recurring or self-paced prompt\n\nParse the input…\n\n"
            "### 4 — 2026-07-28 11:00:00\n\nועכשיו זה\n")
    got = sc.his_entries(text)
    assert "תעשה את זה" in got and "ועכשיו זה" in got, got
    assert "do all work until done" in got and "<command-name>" not in got, got
    assert "schedule a recurring" not in got and "### 3 " not in got, got


def test_tokens_weigh_hebrew_heavier():
    assert sc.tokens("א" * 100) == 50 and sc.tokens("a" * 100) == 25


def test_every_file_after_lines_is_read_not_only_the_first():
    # `--lines <N>/context-src/*.jsonl` (the protocol's own call) kept one file of three — his words 423k → 162k
    seen = {}
    real, sc.build = sc.build, lambda notes, lines, budget: seen.update(notes=notes, lines=lines, budget=budget)
    try:
        sc.main(["build", "--notes", "N", "--lines", "a.jsonl", "b.jsonl", "c.jsonl", "--budget", "9"])
        assert seen == {"notes": "N", "lines": ["a.jsonl", "b.jsonl", "c.jsonl"], "budget": 9}, seen
        sc.main(["build", "--lines", "a.jsonl", "--notes", "N", "--lines", "b.jsonl"])
        assert seen["lines"] == ["a.jsonl", "b.jsonl"] and seen["notes"] == "N", seen
    finally:
        sc.build = real


def _items_through_the_link(*answers):
    """items() on an office with no Plane of its own (psql → None), one project, against stand-in answers of the
    CLI: (returncode, stdout, stderr) each. Returns (the argv of each call, the rows' lines)."""
    import subprocess
    calls, left = [], list(answers)

    def run(cmd, **kw):
        calls.append(list(cmd))
        rc, out, err = left.pop(0)
        return subprocess.CompletedProcess(cmd, rc, out, err)
    real = sc.psql, sc.PROJECTS, sc.subprocess.run
    sc.psql, sc.PROJECTS, sc.subprocess.run = (lambda q: None), ["DGO"], run
    try:
        text, n, open_n = sc.items(0)
    finally:
        sc.psql, sc.PROJECTS, sc.subprocess.run = real
    return calls, text


ROWS = '{"tasks": [{"ref": "DGO-7", "group": "started", "priority": "high", "name": "an open one"}]}'


def test_the_link_list_asks_for_no_module():
    # DGO-3095: `module` is not read here, and filling it reads each of the project's ~205 modules
    calls, text = _items_through_the_link((0, ROWS, ""))
    assert len(calls) == 1 and calls[0][-1] == "--no-modules" and "--json" in calls[0], calls
    assert "DGO-7" in text, text


def test_a_cli_before_the_flag_is_asked_again_without_it():
    calls, text = _items_through_the_link((1, "", "  tasks: unknown flag --no-modules — …"), (0, ROWS, ""))
    assert len(calls) == 2 and "--no-modules" not in calls[1] and calls[1][-1] == "--json", calls
    assert "DGO-7" in text, text
    calls, text = _items_through_the_link((1, "", "[project-pln] Plane is away"))     # any other failure: once
    assert len(calls) == 1 and text == "", (calls, text)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
