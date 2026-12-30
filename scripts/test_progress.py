"""The office's hourly progress measure (DGO-3113): an hour is judged by counts, the first target missed is the ONE
correction, and the next hour says whether it was applied. No Plane, no git: the judgement only."""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import tempfile
import time
from pathlib import Path

os.environ.pop("DGO_PROGRESS_CLOSED", None)
os.environ.pop("DGO_PROGRESS_SHARE", None)
_spec = importlib.util.spec_from_file_location("progress_mod", Path(__file__).resolve().parent / "progress.py")
p = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)

GOOD = {"plane": True, "closed": 19, "proof": 19, "folded": 3, "opened": 0, "started": 286, "no_proof": [],
        "opened_ids": [], "git": True, "commits": 18, "naming": 16, "cells_ended": 5, "cells_worked": 5,
        "cells_short": [], "hours": 1.0, "at": "2026-12-09T18:30+02:00", "since": "2026-12-09T17:30+02:00"}
PREV = {**GOOD, "started": 300, "correction": "", "at": "2026-12-09T17:30+02:00", "since": "2026-12-09T16:30+02:00"}


def test_an_hour_that_meets_every_target_says_so():
    j = p.judge(GOOD, PREV, 19)
    assert j["missed"] == [] and j["correction"] == ""
    assert "every target checked was met" in p.line(GOOD, j, PREV, dt.datetime(2026, 12, 9, 17, 30))


def test_the_first_missed_target_in_order_is_the_one_correction():
    # 16:30–17:30 as measured by hand: 18 commits, 5 naming their item, 3 of 5 cells worked
    m = {**GOOD, "naming": 5, "cells_worked": 3, "cells_short": ["1.10 75%", "2.1 67%"]}
    j = p.judge(m, PREV, 19)
    assert j["missed"] == ["cells", "naming"] and j["correction"] == "cells"
    assert "2.1 67%" in p.correction("cells", m, PREV)


def test_closing_fewer_than_the_hour_before_is_a_fade():
    m = {**GOOD, "closed": 12, "proof": 12}
    j = p.judge(m, {**PREV, "closed": 28}, 28)
    assert "fade" in j["missed"] and j["correction"] == "fade"
    fix = p.correction("fade", {**m, "best": j["best"]}, {**PREV, "closed": 28})   # as main() calls it
    assert "28 → 12" in fix and "(28 closed)" in fix, fix


def test_the_hour_before_is_only_the_hour_just_before():
    assert p.adjacent(PREV, GOOD) is PREV
    assert p.adjacent({**PREV, "at": "2026-12-09T15:00+02:00"}, GOOD) is None      # a skipped tick, a sleeping host
    assert p.adjacent({**PREV, "hours": 3.0}, GOOD) is None                        # a manual `--hours 3 --record`
    assert p.adjacent({"closed": 1}, GOOD) is None
    j = p.judge({**GOOD, "started": 400}, None, 19)                               # no hour before: nothing of it judged
    assert "started" not in j["checked"] and "fade" not in j["checked"] and j["missed"] == []
    assert "no hour just before" in p.line(GOOD, j, None, dt.datetime(2026, 12, 9, 18, 30))


def test_a_close_with_no_comment_in_the_hour_is_named():
    m = {**GOOD, "proof": 17, "no_proof": ["DGO-1", "DGO-2"]}
    j = p.judge(m, PREV, 19)
    assert j["correction"] == "proof" and "DGO-1 DGO-2" in p.correction("proof", m, PREV)


def test_his_asks_with_a_live_check_in_their_words_are_counted_but_never_judged():
    # Words cannot judge it: DGO-3055's real close (17:34) carried a phone shot — of the conversation row's «⋯», while he
    # meant the group's streaming dots (DGO-3115) — and five honest closes at 18:27 had no number in their words.
    closes = [("DGO-3055", "באג: שלוש נקודות (msg 3631)",
               "Closed with proof (2.3 of DGO-3095, measured 17:34) against msgs 3631/3636. a99f522a5 fixes it."),
              ("DGO-1340", "Plane נתקע (msg 2210)", "tasks show answers in 0.7 s, measured on the HP"),
              ("DGO-1905", "og:image «נראית מעפן»", "https://digital-office.co.il/ answers 200"),
              ("DGO-2864", "internal: unclaimed volumes", "d42700bd4 is in hp-dgo")]
    got = p.seen_live(closes)
    assert got == {"his_closed": 3, "his_live": 2, "code_only": ["DGO-3055"]}, got
    m = {**GOOD, **got}
    j = p.judge(m, PREV, 19)
    assert "live" not in j["checked"] and "live" not in p.ORDER and j["missed"] == [], j
    assert "his asks closed 3 (seen working 2)" in p.line(m, j, PREV, dt.datetime(2026, 12, 9, 18, 30))


def test_opening_more_than_a_third_of_the_closes_and_started_not_falling():
    m = {**GOOD, "opened": 9, "opened_ids": ["DGO-3104"], "started": 300}
    j = p.judge(m, PREV, 19)
    assert j["missed"] == ["opened", "started"]


def test_the_next_hour_says_whether_the_correction_was_applied():
    prev = {**PREV, "correction": "naming"}
    assert "(naming): applied" in p.line(GOOD, p.judge(GOOD, prev, 19), prev, dt.datetime(2026, 12, 9, 18, 30))
    bad = {**GOOD, "naming": 2}
    assert "(naming): NOT applied" in p.line(bad, p.judge(bad, prev, 19), prev, dt.datetime(2026, 12, 9, 18, 30))


def test_plane_silent_is_said_and_judges_nothing_of_plane():
    m = {"plane": False, "git": True, "commits": 4, "naming": 4, "hours": 1.0}
    prev = {**PREV, "correction": "closed"}
    j = p.judge(m, prev, 19)
    assert j["missed"] == [] and j["checked"] == ["naming"]
    text = p.line(m, j, prev, dt.datetime(2026, 12, 9, 18, 30))
    assert "Plane did not answer — its targets not judged" in text
    assert "(closed): not measurable this hour" in text          # never «applied» for a target nobody measured


def test_git_silent_is_said_not_counted_as_zero():
    m = {**GOOD, "git": False, "commits": 0, "naming": 0}
    j = p.judge(m, PREV, 19)
    assert "naming" not in j["checked"] and "git did not answer" in p.line(m, j, PREV, dt.datetime(2026, 12, 9, 18, 30))


def test_cells_are_the_ones_that_ended_in_the_hour_and_worked_by_the_clock():
    with tempfile.TemporaryDirectory() as d:
        notes = Path(d)
        (notes / "01-idea").mkdir()
        (notes / "01-idea" / "01-idea.md").write_text(
            "- 15:00 measured `x` 1\n- 15:05 committed 8c0100bed\n- 15:11 DGO-3095\n", encoding="utf-8")
        (notes / "01-idea" / "02-will.md").write_text("- 15:12 read it\n", encoding="utf-8")
        cells = [{"n": "1.1", "file": "01-idea/01-idea.md", "starts": "2026-12-09T15:00+02:00", "ends": "2026-12-09T15:12+02:00"},
                 {"n": "1.2", "file": "01-idea/02-will.md", "starts": "2026-12-09T15:12+02:00", "ends": "2026-12-09T15:24+02:00"},
                 {"n": "1.3", "file": "01-idea/03-x.md", "starts": "2026-12-09T15:24+02:00", "ends": "2026-12-09T15:36+02:00"}]
        got = p.cells(notes, cells, dt.datetime.fromisoformat("2026-12-09T14:30+02:00"),
                      dt.datetime.fromisoformat("2026-12-09T15:30+02:00"))
        assert got["cells_ended"] == 2 and got["cells_worked"] == 1 and got["cells_short"] == ["1.2 0%"], got


def test_the_runs_parent_items_do_not_count_as_naming_an_item():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "parent").write_text("DGO-3095 DGO-3111\n", encoding="utf-8")
        assert p.parents_of(Path(d)) == {"DGO-3095", "DGO-3111"}
    assert p.parents_of(None) == set()


def test_an_unwritable_file_is_named_not_a_crash():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "log.md"
        f.write_text("", encoding="utf-8")
        f.chmod(0o400)
        skipped = []
        if os.geteuid() != 0:                                     # root writes anything: the case is a non-root run
            p.keep(f, "- a line", skipped)
            assert skipped == [str(f)], skipped
        f.chmod(0o600)


def test_the_unit_quotes_a_path_with_a_space_and_doubles_percent():
    svc, tim = p.units(Path("/srv/My Office 100% "), "owner")     # the MacBook's checkout path ends in a space
    assert 'ExecStart=/usr/bin/env python3 "/srv/My Office 100%% /scripts/progress.py" --record' in svc.splitlines(), svc
    assert "User=owner" in svc.splitlines() and "OnCalendar=*-*-* *:02:00" in tim.splitlines()


MSG = ("progress: the hour measured (DGO-3113, DGO-3111)\n\nwhy …\n\nProof: 17 tests pass; the first reading 17:13–18:13 "
       "closed 21.\nlive since 18:05.\n\nCloses: DGO-3113\nCo-Authored-By: x <y>\n")


def test_a_commit_closes_only_with_its_trailer_and_its_proof():
    assert p.trailer(MSG) == (["DGO-3113"], "17 tests pass; the first reading 17:13–18:13 closed 21.\nlive since 18:05.")
    assert p.trailer("x (DGO-12)\n\nProof: seen 200 ms\n") == ([], ""), "naming in the subject is not closing"
    assert p.trailer("x\n\ncloses: DGO-1, DGO-2 MEET-3\n") == ([], ""), "a close with no proof is no close"
    assert p.trailer("x\n\nproof: HTTP 200\n\ncloses: dgo-2, DGO-1. MEET-3 (x)\n") == (["DGO-1", "DGO-2"], "HTTP 200"), \
        "any case, commas and a full stop; only this project's items"
    assert p.trailer("") == ([], "") and p.trailer(None) == ([], "")


def test_the_closing_comment_is_in_the_dgos_language_and_quotes_the_commits_english():
    he = p.close_text("DGO-7", "0123456789ab", "fix: a <tag> & more", "seen 200 OK", lang="he")
    assert he.startswith("נסגר בקומיט שלו, 012345678,"), "a Hebrew DGO keeps a Hebrew sentence (msg 4834, DGO-3486)"
    assert "«fix: a ‹tag› & more»" in he and "«seen 200 OK»" in he, "the commit's English is quoted, its brackets safe"
    assert "Closed by" not in he and "Closes: DGO-7" in he
    en = p.close_text("DGO-7", "0123456789ab", "fix", "seen", lang="en")
    assert en.startswith("Closed by its commit 012345678,") and "נסגר" not in en, "an English DGO keeps English"


def test_the_dgos_language_is_read_from_the_compiled_locale_and_is_hebrew_without_one():
    with tempfile.TemporaryDirectory() as d:
        old = p.ROOT
        try:
            p.ROOT = Path(d)
            assert p.dgo_language() == "he", "no locale.json: Hebrew, as relay/language.py"
            (Path(d) / ".generated" / "registry").mkdir(parents=True)
            (Path(d) / ".generated" / "registry" / "locale.json").write_text('{"active": "en"}', encoding="utf-8")
            assert p.dgo_language() == "en"
            (Path(d) / ".generated" / "registry" / "locale.json").write_text('{"active": "fr"}', encoding="utf-8")
            assert p.dgo_language() == "he", "a language the text has no words for falls back"
        finally:
            p.ROOT = old


def test_an_empty_proof_never_takes_the_next_paragraph_and_a_proof_stops_at_the_trailers():
    assert p.trailer("x\n\nProof:\n\nCloses: DGO-1\n") == ([], "")
    assert p.trailer("x\n\nProof: \n\nCloses: DGO-1\nCo-Authored-By: a <b>") == ([], "")
    assert p.trailer("x\r\n\r\nProof: 17 tests pass\r\nCloses: DGO-1\r\nCo-Authored-By: C <person159@example.com>\r\n") == \
        (["DGO-1"], "17 tests pass"), "CRLF, and the proof written inside the trailer block"


def test_a_closes_line_closes_only_its_leading_refs_and_a_proof_keeps_its_evidence_lines():
    assert p.trailer("x\n\nProof: 17 tests pass\n\nCloses: DGO-3116 (split from DGO-3113)\n")[0] == ["DGO-3116"]
    assert p.trailer("x\n\nProof: measured on the HP\nBefore: 4.2 s\nAfter: 0.7 s\n\nCloses: DGO-1") == \
        (["DGO-1"], "measured on the HP\nBefore: 4.2 s\nAfter: 0.7 s")
    assert p.trailer("x\n\nProof:\nHTTP: 200 on /healthz\n\nCloses: DGO-1") == (["DGO-1"], "HTTP: 200 on /healthz")


def fake_world(rows, states, rc=0, out="", raise_timeout=False):
    """closes() with git, Plane and `dgo` replaced: returns (calls, restore)."""
    calls, saved = [], (p.head_log, p.states_of, p.subprocess.run, p.CLOSES_DIR, p.deployment, p.OUTBOX,
                        p.dgo_language)
    tmp = Path(tempfile.mkdtemp())

    def run(argv, **kw):
        if str(argv[0]) == "git":                # DGO-3522: the commit's added files are not a Plane call
            return p.subprocess.CompletedProcess(argv, 0, "", "")
        calls.append(argv)
        if raise_timeout:
            raise p.subprocess.TimeoutExpired(argv, kw.get("timeout"))
        return p.subprocess.CompletedProcess(argv, rc, out, "")
    p.head_log, p.states_of, p.subprocess.run = (lambda d, f: rows), (lambda refs: states), run
    p.CLOSES_DIR, p.deployment, p.OUTBOX = tmp / "closes", (lambda: "hp"), tmp / "outbox"
    p.dgo_language = lambda: "he"                # the test's world, never this machine's locale.json

    def restore():
        p.head_log, p.states_of, p.subprocess.run, p.CLOSES_DIR, p.deployment, p.OUTBOX, p.dgo_language = saved
    return calls, tmp, restore


def waits_in_outbox(tmp, ref):
    """What apps/project-pln/outbox.py keeps for a queued `tasks done <ref>`."""
    d = tmp / "outbox" / "pending" / "000007"
    d.mkdir(parents=True)
    (d / "entry.json").write_text(json.dumps({"verb": "done", "args": ["done", ref, "--comment", "@x"]}))


def test_closes_calls_tasks_done_once_per_commit_and_a_refusal_is_tried_again():
    rows = [["a" * 40, "2026-12-09T18:24:00+02:00", "x <y> (DGO-3113)", MSG]]
    states = {"DGO-3113": ("backlog", p.utc("2026-12-09T15:00:00"))}
    calls, tmp, restore = fake_world(rows, states)
    try:
        got = p.closes(write=True)
        assert got["closed_by_commit"] == ["DGO-3113"] and len(calls) == 1, (got, calls)
        argv = calls[0]
        assert argv[1:6] == ["project-pln", "tasks", "done", "DGO-3113", "--comment"], argv
        text = Path(argv[6][1:]).read_text(encoding="utf-8")
        # the commit's proof reaches the item, quoted, in the DGO's language around it (DGO-3486)
        assert "aaaaaaaaa" in text and "«x ‹y› (DGO-3113)»" in text and "«17 tests pass" in text, text
        waits_in_outbox(tmp, "DGO-3113")        # tasks done only QUEUED it: never a second close while it waits
        again = p.closes(write=True)
        assert again["close_tried"] == ["DGO-3113"] and len(calls) == 1, again
        assert p.closes(write=False)["to_close"] == ["DGO-3113"]
        import shutil
        shutil.rmtree(tmp / "outbox")           # no longer waits, and the item still reads open: tried again
        p.closes(write=True)
        assert len(calls) == 2, calls
    finally:
        restore()
    calls, tmp, restore = fake_world(rows, states, rc=3, out="[project-pln] Plane refused\n")
    try:
        got = p.closes(write=True)
        assert got["close_failed"] == ["DGO-3113 ([project-pln] Plane refused)"] and not got["closed_by_commit"], got
        assert not list((tmp / "closes").glob("*.md")), "a refused close leaves no mark"
        p.closes(write=True)
        assert len(calls) == 2, "and is tried again the next hour"
    finally:
        restore()
    calls, tmp, restore = fake_world(rows, states, raise_timeout=True)
    try:
        got = p.closes(write=True)
        assert got["close_failed"] == ["DGO-3113 (no answer in time)"] and list((tmp / "closes").glob("*.md")), got
        waits_in_outbox(tmp, "DGO-3113")        # cut by the timeout, but its close was queued: it waits
        assert p.closes(write=True)["close_tried"] == ["DGO-3113"] and len(calls) == 1
    finally:
        restore()
    calls, tmp, restore = fake_world(rows, states, raise_timeout=True)
    try:
        p.closes(write=True)                    # cut while the outbox sent OLDER entries: never queued
        p.closes(write=True)
        assert len(calls) == 2, "a timed-out close that never reached the outbox is tried again, not forgotten"
    finally:
        restore()


def test_an_item_made_after_the_commit_is_not_the_commits_to_close():
    rows = [("s", "2026-12-09T18:24:00+02:00", "x", "y\n\nProof: z\n\nCloses: DGO-3125\n")]
    assert p.to_close(rows, {"DGO-3125": ("backlog", p.utc("2026-12-09T17:24:00"))}) == []   # made an hour after
    assert p.to_close(rows, {"DGO-3125": ("backlog", p.utc("2026-12-09T15:24:00"))}) != []


def test_a_trailer_closes_an_open_item_nobody_moved_since_and_the_newest_commit_speaks():
    at = "2026-12-09T18:24:00+02:00"                                  # 16:24 UTC
    rows = [("bbb", "2026-12-09T19:00:00+02:00", "newer", "s\n\nProof: B\n\nCloses: DGO-1\n"),
            ("aaa", at, "older", "s\n\nProof: A\n\nCloses: DGO-1 DGO-2 DGO-3 DGO-4 DGO-5\n")]
    states = {"DGO-1": ("started", p.utc("2026-12-09T10:00:00")),     # made (or moved) before both commits
              "DGO-2": ("completed", None),                           # already closed
              "DGO-3": ("started", p.utc("2026-12-09T17:00:00")),     # moved after the commit: a person decided
              "DGO-4": ("backlog", p.utc("2026-12-09T16:00:00"))}     # moved before it: closes
    got = p.to_close(rows, states)                                    # DGO-5: Plane has no such item
    assert got == [("DGO-1", "bbb", "newer", "B"), ("DGO-4", "aaa", "older", "A")], got


def test_likely_done_is_a_started_item_whose_newest_commit_is_newer_than_its_last_word():
    words = {"DGO-1": p.utc("2026-12-01T10:00:00"), "DGO-2": p.utc("2026-12-09T10:00:00"),
             "DGO-3": p.utc("2026-11-01T10:00:00"), "DGO-3095": p.utc("2026-12-09T12:00:00")}
    rows = [("2026-12-09T18:00:00+02:00", "a1", "x (DGO-1, DGO-3095)"),     # DGO-3095: the run's own parent
            ("2026-12-09T11:00:00+02:00", "a2", "y (DGO-2)"),               # 09:00 UTC: before DGO-2's last word
            ("2026-11-20T11:00:00+02:00", "a3", "z (DGO-3) and DGO-9")]     # DGO-9 is not «started»
    assert p.likely_done(words, rows, {"DGO-3095"}) == ["DGO-3", "DGO-1"]


def test_unclosed_is_a_target_only_when_it_could_be_read_and_comes_after_started():
    assert "unclosed" not in p.judge(dict(GOOD), PREV, 30)["checked"]
    j = p.judge({**GOOD, "likely": ["DGO-7", "DGO-8"]}, PREV, 30)
    assert "unclosed" in j["checked"] and j["missed"] == ["unclosed"] and j["correction"] == "unclosed", j
    assert p.judge({**GOOD, "likely": []}, PREV, 30)["missed"] == []
    assert p.ORDER.index("started") < p.ORDER.index("unclosed") < p.ORDER.index("cells")
    fix = p.correction("unclosed", {**GOOD, "likely": ["DGO-7", "DGO-8"]}, PREV)
    assert fix.startswith("2 «started» items") and "DGO-7 DGO-8" in fix and "Closes: DGO-N" in fix, fix
    text = p.line({**GOOD, "likely": ["DGO-7"]}, j, PREV, dt.datetime.fromisoformat("2026-12-09T18:30+02:00"))
    assert "likely done, not closed 1 (DGO-7)" in text, text


def test_the_engine_sockets_come_from_lib_sh_the_project_one_first():
    s = p.socks()
    assert len(s) == 2 and all(x.startswith("/run/") and x.endswith(".sock") for x in s), s
    assert s[0].endswith("dgo-docker.sock"), s


def test_the_reports_table_has_each_hour_of_the_run_and_its_sum():
    past = [{**PREV, "missed": ["naming"], "his_closed": 3, "his_live": 1},
            {**GOOD, "closed": 28, "missed": []},
            {**GOOD, "hours": 3.0, "at": "2026-12-09T18:31+02:00"},                    # a manual window: not an hour
            {**GOOD, "at": "2026-12-09T14:00+02:00", "since": "2026-12-09T13:00+02:00"}]  # before the run
    t = p.table(past, dt.datetime.fromisoformat("2026-12-09T15:00+02:00"))
    lines = t.splitlines()
    assert lines[2].startswith("| 16:30–17:30 | 19 | 19 | 3 (1) |") and lines[2].endswith("| naming |"), lines[2]
    assert lines[3].startswith("| 17:30–18:30 | 28 |") and lines[3].endswith("| — |"), lines[3]
    assert "2 hours · 47 closed · best hour 28 · last hour 28" in t and "13:00" not in t


def test_the_history_reads_back_what_was_appended():
    with tempfile.TemporaryDirectory() as d:
        h = Path(d) / "sub" / "progress.jsonl"
        p.append(h, json.dumps({"closed": 3}))
        p.append(h, json.dumps({"closed": 5}))
        assert [r["closed"] for r in p.history(h)] == [3, 5]
        assert p.history(Path(d) / "none.jsonl") == []


def test_a_failed_disk_trim_is_said_and_a_good_one_is_not():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "fstrim.json"
        f.write_text(json.dumps({"exit": -1, "running": False, "last_started": 1797222019,
                                 "output": "A connection attempt failed\nbecause the connected party " + "x" * 200}))
        said = p.trim_failed(f)
        assert said.startswith("the disk trim FAILED at ") and "exit -1" in said and "\n" not in said
        for ok in ({"exit": 0, "last_started": 1797222019}, {"exit": -1, "running": True},
                   {"exit": -1, "last_started": "soon"}, {"exit": -1, "last_started": 10 ** 30}, [1, 2]):
            f.write_text(json.dumps(ok))
            assert p.trim_failed(f) == "", ok
        f.write_text("{not json")
        assert p.trim_failed(f) == "" and p.trim_failed(Path(d) / "none.json") == ""
        assert said in p.line({**GOOD, "trim": said}, p.judge(GOOD, None, 19), None, dt.datetime(2026, 12, 14, 6, 30))


def test_the_guests_own_trim_counts_over_windows_and_its_own_failure_is_said():
    """DGO-3991: wsl.exe cannot get in when memory is short, so Windows' trim fails while the guest's own works."""
    with tempfile.TemporaryDirectory() as d:
        f, own, now = Path(d) / "fstrim.json", Path(d) / "guest-trim.json", int(dt.datetime.now().timestamp())
        f.write_text(json.dumps({"exit": -1, "last_started": now - 60, "output": "A connection attempt failed"}))
        own.write_text(json.dumps({"at": now - 4000, "why": "low", "exit": 0}))
        assert p.trim_failed(f) == ""
        own.write_text(json.dumps({"at": now - 4000, "why": "low", "exit": 1, "output": "fstrim: /: not permitted"}))
        assert p.trim_failed(f).startswith("the guest's own disk trim FAILED at ") and "not permitted" in p.trim_failed(f)
        for stale in (json.dumps({"at": now - 100000, "exit": 0}), json.dumps({"at": now + 9000, "exit": 0}), "[1]", "{not json"):      # it stopped: Windows' word again
            own.write_text(stale)
            assert p.trim_failed(f).startswith("the disk trim FAILED at "), stale


def test_a_group_that_is_not_ok_is_named_and_an_ok_one_is_not():
    herd = {"offices": {
        "white-laptop": {"group": {"ok": False, "line": "GROUP DOWN       Main — the answering session\nis a promise"}},
        "examplen": {"group": {"ok": True, "line": "group            ok — דוגמה"}},
        "dell": {"group": None}, "vps1": {"error": "not read"}}}
    said = p.groups_down(lambda: json.dumps(herd))
    assert said == "groups not ok 1: white-laptop GROUP DOWN Main — the answering session is a promise", said
    herd["offices"]["white-laptop"]["group"]["ok"] = True
    assert p.groups_down(lambda: json.dumps(herd)) == ""
    for broken in ("", "{not json", "[1, 2]", '{"offices": [1, 2]}', '{"offices": "x"}'):
        assert p.groups_down(lambda: broken) == "", broken
    assert said in p.line({**GOOD, "groups": said}, p.judge(GOOD, None, 19), None, dt.datetime(2026, 12, 14, 13, 0))


def test_a_plan_changed_since_its_apply_is_named_and_an_unrecorded_one_only_counted():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "plans-applied.json"
        rows = p.subprocess.run(["git", "-C", str(p.ROOT), "ls-files", "-s", "apps/project-pln/plans/"],
                                capture_output=True, text=True).stdout.splitlines()
        blobs = {r.split("\t", 1)[1]: r.split()[1] for r in rows if r.endswith(".yaml")}
        a, b = sorted(blobs)[:2]
        f.write_text(json.dumps({a: {"blob": blobs[a]}, b: {"blob": "0" * 40}}))
        got = p.plans_unapplied(f)
        assert got["plans_changed"] == [Path(b).stem] and got["plans_unrecorded"] == len(blobs) - 2, got
        assert p.plans_unapplied(Path(d) / "none.json") == {}
        said = p.line({**GOOD, **got}, p.judge(GOOD, None, 19), None, dt.datetime(2026, 12, 14, 7, 0))
        assert f"plans changed since their last apply 1 ({Path(b).stem};" in said
        assert "plans changed" not in p.line(GOOD, p.judge(GOOD, None, 19), None, dt.datetime(2026, 12, 14, 7, 0))


def test_a_new_app_closes_only_on_a_console_tile_proof():
    # DGO-3522 (msg 5095): the proof «health + /a/<alias>/ 200» closed «נוכחות» while the owner did not see its tile
    old = p.subprocess.run
    p.subprocess.run = lambda argv, **kw: p.subprocess.CompletedProcess(
        argv, 0, "A\tapps/attendance/app.json\nA\tapps/attendance/server.py\n", "")
    try:
        assert p.needs_tile_proof("a" * 40, "the app runs at http://attendance:9020 (healthy), /a/attendance/ 200")
        assert not p.needs_tile_proof("a" * 40, "the tile opens: https://console.example/#/m/attendance.hp-laptop")
        assert not p.needs_tile_proof("a" * 40, "צילום הכרטיס בקונסול")
    finally:
        p.subprocess.run = old
    p.subprocess.run = lambda argv, **kw: p.subprocess.CompletedProcess(argv, 0, "M\tapps/attendance/server.py\n", "")
    try:
        assert not p.needs_tile_proof("a" * 40, "a change to an existing app — no tile rule")
    finally:
        p.subprocess.run = old


def test_closes_holds_back_an_app_without_a_tile_proof():
    body = MSG.replace("Proof: 17 tests pass", "Proof: health 200 and /a/attendance/ 200")
    rows = [["a" * 40, "2026-12-09T18:24:00+02:00", "x (DGO-3113)", body]]
    states = {"DGO-3113": ("backlog", p.utc("2026-12-09T15:00:00"))}
    calls, tmp, restore = fake_world(rows, states)
    old = p.subprocess.run
    p.subprocess.run = lambda argv, **kw: (p.subprocess.CompletedProcess(argv, 0, "A\tapps/attendance/app.json\n", "")
                                            if str(argv[0]) == "git" else old(argv, **kw))
    try:
        got = p.closes(write=True)
        assert got["no_tile_proof"] == ["DGO-3113"] and got["to_close"] == [] and not calls, (got, calls)
    finally:
        restore()                                # puts p.subprocess.run (and the rest) back as they were


def test_an_item_waits_while_its_app_runs_what_stood_before_the_commit():
    # DGO-4630: DGO-4397 was closed by its commit, and its app went on saying the old sentence for two days
    root = Path(tempfile.mkdtemp())

    def git(*a):
        return p.subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                                capture_output=True, text=True).stdout.strip()

    def commit(text):
        (root / "apps/a/static").mkdir(parents=True, exist_ok=True)
        (root / "apps/a/static/x.js").write_text(text, encoding="utf-8")
        git("add", "."), git("commit", "-q", "-m", text)
        return git("rev-parse", "HEAD")
    git("init", "-q")
    first, fix = commit("oldest"), None
    commit("wrong"), (fix := commit("right")), commit("later")
    saved = p.ROOT, p._running, p._files_in
    has, asked = {}, []
    p.ROOT = root
    p._running = lambda app: [("a-hp", "/app")] if app == "a" else []
    p._files_in = lambda c, paths: asked.append((c, *paths)) or ({paths[0]: has["x"]} if has["x"] is not None else {})
    try:
        for runs, held in ((b"wrong", ["a"]), (b"oldest", ["a"]), (b"right", []), (b"later", []),
                           (b"built from a tree nobody committed", []), (None, [])):
            has["x"] = runs
            assert p.not_live(fix) == held, (runs, p.not_live(fix))
        assert set(asked) == {("a-hp", "/app/static/x.js")}, asked
        has["x"] = b"wrong"
        back = commit("wrong")                  # a commit that puts the older text back: that text is the new one
        assert p.not_live(back) == [] and p.not_live(fix) == [], "an old text that is right again holds nothing"
        assert p.not_live(first) == [], "the first version has nothing before it"
        p._running = lambda app: []
        has["x"] = b"oldest"
        assert p.not_live(fix) == [], "an app that does not run here says nothing"
        p._running, has["x"] = (lambda app: [("a-hp", "/app")]), b"wrong"
        (root / "apps/a/static/test_x.py").write_text("t")
        (root / "apps/a/README.md").write_text("r")
        git("add", "."), git("commit", "-q", "-m", "its test and its page only")
        asked.clear()
        assert p.not_live(git("rev-parse", "HEAD")) == [] and not asked, "a test and a page change nothing that runs"
    finally:
        p.ROOT, p._running, p._files_in = saved


def test_the_files_of_a_container_are_read_in_one_call_whatever_they_hold():
    d = Path(tempfile.mkdtemp())
    (d / "a").write_bytes(b"1\n-\n\x00\xff")
    (d / "empty").write_bytes(b"")
    (d / "z z").write_bytes("שלום".encode())
    real = p.subprocess.run
    p.subprocess.run = lambda argv, **kw: real(argv[3:], **kw)      # the same shell line, on this machine's files
    try:
        got = p._files_in("c", [str(d / n) for n in ("a", "none", "empty", "z z")])
    finally:
        p.subprocess.run = real
    assert got == {str(d / "a"): b"1\n-\n\x00\xff", str(d / "empty"): b"", str(d / "z z"): "שלום".encode()}, got


def test_closes_holds_an_item_back_until_its_app_is_updated_and_the_hour_says_so():
    rows = [["a" * 40, "2026-12-09T18:24:00+02:00", "x (DGO-3113)", MSG]]
    calls, tmp, restore = fake_world(rows, {"DGO-3113": ("backlog", p.utc("2026-12-09T15:00:00"))})
    old = p.not_live
    try:
        p.not_live = lambda sha: ["domain-internic"]
        got = p.closes(write=True)
        assert got["not_live"] == ["DGO-3113 (domain-internic)"] and got["to_close"] == [] and not calls, (got, calls)
        said = p.closed_line(got, dt.datetime(2026, 12, 9, 18, 30))     # what main() prints and keeps
        assert "dgo update" in said and "DGO-3113 (domain-internic)" in said, said
        assert p.closed_line({"closed_by_commit": [], "close_failed": [], "not_live": []}, dt.datetime.now()) == ""
        p.not_live = lambda sha: []             # updated, days later: the commit is past the window, its mark is not
        p.head_log, git = (lambda d, f: []), p._git
        p._git = lambda *a: "\x1f".join(rows[0]).encode() if a[0] == "log" and a[-1] == "a" * 9 else b""
        try:
            assert p.closes(write=True)["closed_by_commit"] == ["DGO-3113"] and len(calls) == 1, calls
            assert not list((tmp / "closes").glob("*.waits")), "and waits no more"
        finally:
            p._git = git
    finally:
        p.not_live = old
        restore()


def test_a_commit_is_read_when_it_arrived_on_the_branch_not_by_its_own_date():
    """A Dell commit dated 5 days ago, taken by today's merge, is in the window; one this branch had 5 days ago is not."""
    import subprocess
    saved = p.ROOT
    with tempfile.TemporaryDirectory() as d:
        def git(*a, when=None):
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@t"}
            if when:
                env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
            subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, env=env)
        old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=5)).isoformat()
        git("init", "-q", "-b", "hp")
        git("commit", "-q", "--allow-empty", "-m", "here before the window", when=old)
        git("checkout", "-q", "-b", "dell")
        git("commit", "-q", "--allow-empty", "-m", "made on the dell\n\nCloses: DGO-1\nProof: seen.", when=old)
        git("checkout", "-q", "hp")
        git("merge", "-q", "--no-ff", "-m", "take the dell's line", "dell")   # today: the take
        try:
            p.ROOT = Path(d)
            got = [r[0] for r in p.head_log(2, "%s")]
        finally:
            p.ROOT = saved
    assert got == ["made on the dell"], got


def _board(script: str) -> tuple:
    """`board()` with a stand-in `dgo` that runs <script> → (what it answered, what it passed to this unit's log)."""
    saved, said = p.ROOT, io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        dgo = Path(d) / "dgo"
        dgo.write_text(f"#!/bin/sh\n{script}\n")
        dgo.chmod(0o755)
        try:
            p.ROOT = Path(d)
            with contextlib.redirect_stderr(said):
                why = p.board()
        finally:
            p.ROOT = saved
    return why, said.getvalue()


def test_the_board_of_azaria_kept_its_reading_or_the_hour_says_why_not():
    assert _board('test "$*" = "azaria board --record"') == ("", "")
    assert _board("echo 'board: a: KeyError' >&2") == ("", "board: a: KeyError\n")      # said aside, and still kept
    assert _board("echo one >&2; echo 'board: no rows' >&2; exit 2") == ("board: no rows", "one\nboard: no rows\n")
    assert _board("exit 3") == ("exit 3", "")


def test_a_board_that_does_not_answer_is_ended_with_everything_it_started():
    saved = p.BOARD_S
    with tempfile.TemporaryDirectory() as d:
        kept = Path(d) / "kept"
        try:
            p.BOARD_S = 1
            why, _ = _board(f"(sleep 3; touch {kept}) & wait")
        finally:
            p.BOARD_S = saved
        time.sleep(3.5)
        assert why == "no answer in 1 s", why
        assert not kept.exists(), "a reader the hour gave up on went on, and kept its reading"


def pace_world(branch="hp-dgo", floor_env="", hashes=(), rc=0, posts_ok=(True, True)):
    """pace()/tell_pace() with git, docker and the office's .env replaced: returns (calls, posted, restore)."""
    calls, posted = [], []
    saved = (p.subprocess.run, p.env_file, p.deployment, os.environ.get("DGO_BRANCH"),
             os.environ.get("DGO_PROGRESS_PACE_FLOOR"))
    os.environ["DGO_BRANCH"] = branch
    os.environ.pop("DGO_PROGRESS_PACE_FLOOR", None)

    def run(argv, **kw):
        calls.append(argv)
        if argv[0] == "git":
            return p.subprocess.CompletedProcess(argv, rc, "\n".join(hashes) + "\n", "")
        posted.append((argv[3], json.loads(kw["input"])))       # docker exec -i <container> …
        ok = posts_ok[0] if argv[3].startswith("notifications-") else posts_ok[1]
        return p.subprocess.CompletedProcess(argv, 0 if ok else 1, "", "")
    p.subprocess.run = run
    p.env_file = lambda key, default=None: floor_env if key == "DGO_PROGRESS_PACE_FLOOR" else default
    p.deployment = lambda: "hp"

    def restore():
        p.subprocess.run, p.env_file, p.deployment = saved[:3]
        for k, v in (("DGO_BRANCH", saved[3]), ("DGO_PROGRESS_PACE_FLOOR", saved[4])):
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return calls, posted, restore


NOW = dt.datetime(2026, 12, 17, 19, 2, tzinfo=dt.timezone.utc)


def test_the_pace_is_the_offices_own_line_against_its_floor():
    # 12-17 16:00–19:00Z on hp-dgo, as the item measured it: 0 + 6 + 0 = 6 commits in three hours
    calls, _, restore = pace_world(hashes=[f"{i:040x}" for i in range(6)])
    try:
        m = p.pace(NOW)
    finally:
        restore()
    git = calls[0]
    assert "--first-parent" in git and "--no-merges" in git and "refs/heads/hp-dgo" in git, git
    assert m == {"pace_branch": "hp-dgo", "pace_hours": 3.0, "pace_floor": 5.0, "pace_git": True, "pace_commits": 6,
                 "pace_rate": 2.0, "pace_low": True, "pace_back": False}, m
    line = p.line({**GOOD, **m}, p.judge(GOOD, PREV, 19), PREV, NOW)
    assert "pace on hp-dgo 6 in 3 h (2/h, floor 5/h) BELOW THE FLOOR" in line, line
    calls, _, restore = pace_world(hashes=[f"{i:040x}" for i in range(15)])     # 13:00–16:00Z had 49; 15 is the floor
    try:
        m = p.pace(NOW)
        assert m["pace_low"] is False and m["pace_back"] is False                 # at the floor: not low, not yet back
    finally:
        restore()


def test_an_office_with_no_floor_is_never_judged_and_its_env_sets_one():
    calls, _, restore = pace_world(branch="vps1-dgo")
    try:
        m = p.pace(NOW)
    finally:
        restore()
    assert calls == [] and "pace_git" not in m and m["pace_floor"] == 0.0
    assert "pace" not in p.line({**GOOD, **m}, p.judge(GOOD, PREV, 19), PREV, NOW)
    _, _, restore = pace_world(branch="vps1-dgo", floor_env="1", hashes=["a" * 40])
    try:
        assert p.pace(NOW)["pace_low"] is True                                    # 1 commit < 1/h × 3 h
    finally:
        restore()
    calls, _, restore = pace_world(floor_env="0")                                 # 0 turns the HP's off
    try:
        assert "pace_git" not in p.pace(NOW) and calls == []
    finally:
        restore()


def test_a_silent_git_is_said_and_leaves_the_boards_row_as_it_was():
    _, posted, restore = pace_world(rc=128)
    try:
        m = p.pace(NOW)
        assert m["pace_git"] is False and "pace_low" not in m
        assert p.tell_pace(m, True) == {"pace_open": True} and p.tell_pace(m, False) == {"pace_open": False}
    finally:
        restore()
    assert posted == []
    assert "git did not answer — not judged" in p.line({**GOOD, **m}, p.judge(GOOD, PREV, 19), PREV, NOW)


def test_a_low_hour_rings_one_row_and_the_first_hour_above_closes_it():
    low = {"pace_branch": "hp-dgo", "pace_hours": 3.0, "pace_floor": 5.0, "pace_git": True, "pace_commits": 6,
           "pace_rate": 2.0, "pace_low": True}
    up = {**low, "pace_commits": 20, "pace_rate": 6.67, "pace_low": False, "pace_back": True}
    between = {**low, "pace_commits": 16, "pace_rate": 5.33, "pace_low": False, "pace_back": False}
    _, posted, restore = pace_world()
    try:
        assert p.tell_pace(low, False) == {"pace_open": True, "pace_told": True}
        assert p.tell_pace(low, True) == {"pace_open": True, "pace_told": True}   # refreshed, the same row
        assert p.tell_pace(between, True) == {"pace_open": True}                  # 16 → 14 → 16 is one fall, not two
        assert p.tell_pace(up, True) == {"pace_open": False, "pace_told": True}
        assert p.tell_pace(up, False) == {"pace_open": False}                     # nothing open: nothing said
    finally:
        restore()
    assert [c for c, _ in posted] == ["notifications-hp"] * 3
    down, again, back = (n for _, n in posted)
    assert down["level"] == "error" and down["source"] == "progress" and down["source_id"] == "pace:hp-dgo"
    assert "6 קומיטים ב-hp-dgo" in down["body"] and "6 commits on hp-dgo" in down["body_en"], down
    assert "count" not in down["meta"]                     # the board's recurrence key: a refresh never re-rings it
    assert again["source_id"] == back["source_id"] == "pace:hp-dgo"
    assert back["level"] == "info" and back["meta"]["state"] == "resolved"


def test_no_board_here_goes_through_the_relay_and_a_close_nobody_took_stays_open():
    low = {"pace_branch": "dell-dgo", "pace_hours": 3.0, "pace_floor": 5.0, "pace_git": True, "pace_commits": 0,
           "pace_rate": 0.0, "pace_low": True}
    _, posted, restore = pace_world(posts_ok=(False, True))
    try:
        assert p.tell_pace(low, False)["pace_open"] is True
    finally:
        restore()
    assert [c for c, _ in posted] == ["notifications-hp", "notify-relay-hp"]
    _, posted, restore = pace_world(posts_ok=(False, False))
    try:
        assert p.tell_pace(low, False) == {"pace_open": False, "pace_told": False}   # never told: nothing to close
        assert p.tell_pace({**low, "pace_low": False, "pace_back": True}, True) == {"pace_open": True, "pace_told": False}
    finally:
        restore()


def test_a_floor_turned_off_while_its_row_is_open_closes_the_row():
    off = {"pace_branch": "hp-dgo", "pace_hours": 3.0, "pace_floor": 0.0}
    _, posted, restore = pace_world()
    try:
        assert p.tell_pace(off, False) == {"pace_open": False}
        assert p.tell_pace(off, True) == {"pace_open": False, "pace_told": True}
    finally:
        restore()
    assert len(posted) == 1 and posted[0][1]["source_id"] == "pace:hp-dgo"
    assert posted[0][1]["meta"]["state"] == "resolved" and posted[0][1]["level"] == "info"


def test_inside_shabbat_nothing_rings_and_the_first_hour_after_it_rings_once():
    # this week's Shabbat by the office's own clock (12-18 → 12-19): the hourly :02 ticks inside it, and the first after
    start, end = p.clock.window(dt.datetime(2026, 12, 18, 10, 0, tzinfo=dt.timezone.utc))[:2]
    before = start - dt.timedelta(minutes=1)
    inside = [start + dt.timedelta(hours=k) for k in range(0, 25) if start + dt.timedelta(hours=k) < end]
    after = (end + dt.timedelta(hours=1)).replace(minute=2)
    assert len(inside) >= 24 and not p.shabbat_quiet(before) and not p.shabbat_quiet(end) and not p.shabbat_quiet(after)
    assert all(p.shabbat_quiet(t) for t in inside)
    low = {"pace_branch": "hp-dgo", "pace_hours": 3.0, "pace_floor": 5.0, "pace_git": True, "pace_commits": 6,
           "pace_rate": 2.0, "pace_low": True}
    up = {**low, "pace_commits": 20, "pace_rate": 6.67, "pace_low": False, "pace_back": True}
    _, posted, restore = pace_world()
    try:
        # a fall that starts inside Shabbat: every hour of it held, nothing on the board, nothing open
        past = []
        for t in inside:
            m = dict(low)
            assert "held for Shabbat" in p.record_pace(m, past, t)
            past.append(m)
        assert posted == [] and m == {**low, "pace_open": False, "pace_held": True}
        # a row rung before Shabbat stays open and is neither refreshed (it would ring again) nor closed (a silent
        # replace still reaches the phone) inside it
        assert p.tell_pace(low, True, quiet=True) == {"pace_open": True, "pace_held": True}
        assert p.tell_pace(up, True, quiet=True) == {"pace_open": True, "pace_held": True}
        assert p.tell_pace({"pace_branch": "hp-dgo", "pace_floor": 0.0}, True, quiet=True) == \
            {"pace_open": True, "pace_held": True}
        assert posted == []
        # the first hour after Shabbat, still low: ONE row at `error`, which rings; the next hour is its refresh
        m = dict(low)
        assert p.record_pace(m, past, after) == " / the board was told"
        assert m["pace_open"] is True and "pace_held" not in m
        assert [(c, n["level"], n["source_id"]) for c, n in posted] == [("notifications-hp", "error", "pace:hp-dgo")]
        m2 = dict(up)
        p.record_pace(m2, past + [m], after + dt.timedelta(hours=1))
        assert m2["pace_open"] is False and posted[-1][1]["meta"]["state"] == "resolved"
    finally:
        restore()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
