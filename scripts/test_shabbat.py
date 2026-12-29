"""The Shabbat clock's duty: a run that wakes by itself knows from the clock alone whether to prepare, run the
phase, write the report, or do nothing (DGO-2855). Times are Shabbat 2026-12-04 16:18 → 2026-12-05 17:15 (Tel Aviv)."""
import json
import os
import subprocess
import sys

CLOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shabbat.py")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("DGO_SHABBAT_")}
ENV["DGO_SHABBAT_EXTRA_FILE"] = os.devnull            # the office's own declared windows never move these answers
ENV["DGO_SHABBAT_ROOT"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests-no-such-root")
#                                                     # …nor its notes: a report.md the office wrote ends a run's report


def now_at(when: str, env: dict = ENV) -> dict:
    out = subprocess.run([sys.executable, CLOCK, "--date", when, "--now"], capture_output=True, text=True,
                         env=env, check=True).stdout
    return json.loads(out)


def test_window_is_this_week():
    r = now_at("2026-12-04T12:00")
    assert r["shabbat_start"] == "2026-12-04T16:18+02:00" and r["shabbat_end"] == "2026-12-05T17:15+02:00"
    assert r["notes"] == "context/private/daily/2026-12-04-fri/shabbat"


def test_duty_by_hour():
    assert now_at("2026-12-04T07:00")["duty"] == "none"       # more than 8 h before the start
    assert now_at("2026-12-04T09:00")["duty"] == "prep"
    assert now_at("2026-12-04T16:30")["duty"] == "shabbat"
    assert now_at("2026-12-05T17:00")["duty"] == "shabbat"


def test_report_concerns_the_shabbat_that_ended():
    r = now_at("2026-12-05T18:00")
    assert r["duty"] == "report" and r["in_shabbat"] is False
    assert r["notes"] == "context/private/daily/2026-12-04-fri/shabbat"
    assert now_at("2026-12-05T21:00")["duty"] == "none"       # past the 3 hours: next week's, far away


def test_a_date_alone_is_its_noon():
    assert now_at("2026-12-04")["now"] == "2026-12-04T12:00+02:00"


def test_a_moment_keeps_its_offset():
    assert now_at("2026-12-04T14:30Z")["duty"] == "shabbat"              # 16:30 in Israel
    assert now_at("2026-12-04T14:00+00:00")["duty"] == "prep"            # 16:00, before the candles
    assert now_at("2026-12-05 17:30")["duty"] == "report"


def test_duty_and_phase_agree_at_the_edges():
    at_start, at_end = now_at("2026-12-04T16:18"), now_at("2026-12-05T17:15")
    assert at_start["duty"] == "shabbat" and at_start["phase"]["n"] == 1
    assert at_end["duty"] == "report" and at_end["phase"] is None


def test_a_declared_window_runs_with_its_weights_and_window_stays_shabbat():
    """A declared 24 h on a Wednesday (the owner, 2026-12-09) is the run's window, its phases sized by its weights —
    while window() still answers this week's Shabbat as (start, end): the group relay on every office loads it from
    this file and unpacks two, and is quiet on Shabbat only."""
    import importlib.util
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        extra = os.path.join(d, "extra-windows.txt")
        with open(extra, "w", encoding="utf-8") as f:
            f.write("# a comment\n2026-12-09T15:00:00+02:00 24 2,2,2,3,3,3,3,2,2,2\nnot a line\n")
        env = {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra}
        r = now_at("2026-12-09T22:00", env)
        assert r["duty"] == "shabbat" and r["shabbat_start"] == "2026-12-09T15:00+02:00"
        assert r["phase"]["n"] == 4 and r["phase"]["starts"] == "2026-12-09T21:00+02:00"
        assert r["phase"]["ends"] == "2026-12-10T00:00+02:00" and r["phase"]["slice"]["n"] == "4.4"
        assert now_at("2026-12-10T16:00", env)["duty"] == "report"
        assert now_at("2026-12-11T17:00", env)["shabbat_start"] == "2026-12-11T16:18+02:00"   # Friday's, untouched
        old = os.environ.get("DGO_SHABBAT_EXTRA_FILE")
        os.environ["DGO_SHABBAT_EXTRA_FILE"] = extra
        try:
            spec = importlib.util.spec_from_file_location("shabbat_clock_t", CLOCK)
            clock = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(clock)
        finally:
            os.environ.pop("DGO_SHABBAT_EXTRA_FILE") if old is None else os.environ.__setitem__("DGO_SHABBAT_EXTRA_FILE", old)
        at = clock.dt.datetime(2026, 12, 9, 20, 0, tzinfo=clock.TZ)
        start, end = clock.window(at)                         # two, and Shabbat's
        assert (start.isoformat(), end.isoformat()) == ("2026-12-11T16:18:00+02:00", "2026-12-12T17:16:00+02:00")
        assert clock.run_window(at)[2] == (2, 2, 2, 3, 3, 3, 3, 2, 2, 2)


def declared_env(text: str, d: str) -> dict:
    """ENV with a declared-windows file of `text` in the directory `d`."""
    extra = os.path.join(d, "extra-windows.txt")
    with open(extra, "w", encoding="utf-8") as f:
        f.write(text)
    return {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra}


def test_before_a_declared_window_the_run_prepares_for_it():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        r = now_at("2026-12-09T13:00", declared_env("2026-12-09T15:00:00+02:00 24 2,2,2,3,3,3,3,2,2,2\n", d))
        assert r["duty"] == "prep" and r["shabbat_start"] == "2026-12-09T15:00+02:00"
        assert r["shabbat_end"] == "2026-12-10T15:00+02:00" and r["notes"] == "context/private/daily/2026-12-09-wed/shabbat"


def test_weights_that_do_not_fit_ten_phases_are_ten_equal_phases():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        r = now_at("2026-12-09T17:00", declared_env("2026-12-09T15:00:00+02:00 20 1,2,3\n", d))
        assert r["phase"]["n"] == 2 and r["phase"]["starts"] == "2026-12-09T17:00+02:00"   # 20 h / 10 = 2 h each


def test_a_declared_window_after_shabbat_waits_its_turn():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        r = now_at("2026-12-04T12:00", declared_env("2026-12-09T15:00:00+02:00 24\n", d))
        assert r["shabbat_start"] == "2026-12-04T16:18+02:00"


def test_a_daily_window_runs_every_day_and_gives_way_to_shabbat():
    # the owner, 2026-12-09 ~17:58 (DGO-3118): «every day has like a basic schedule of working like Sabbath»
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        env = declared_env("daily 15:00 24 2,2,2,3,3,3,3,2,2,2  # every day\n", d)
        r = now_at("2026-12-08T20:00", env)                       # a Tuesday evening
        assert r["duty"] == "shabbat" and r["shabbat_start"] == "2026-12-08T15:00+02:00", r
        assert r["phase"]["n"] == 3                                # 2 h + 2 h + 2 h: 19:00–21:00
        r = now_at("2026-12-09T15:30", env)                       # back to back: the new day runs, not yesterday's report
        assert r["duty"] == "shabbat" and r["shabbat_start"] == "2026-12-09T15:00+02:00", r
        assert r["notes"] == "context/private/daily/2026-12-09-wed/shabbat"
        r = now_at("2026-12-11T15:30", env)                       # Friday: the day's window would touch Shabbat
        assert r["duty"] == "report" and r["shabbat_start"] == "2026-12-10T15:00+02:00", r
        r = now_at("2026-12-11T16:30", env)
        assert r["duty"] == "shabbat" and r["shabbat_start"] == "2026-12-11T16:18+02:00", r   # Shabbat runs as itself
        assert now_at("2026-12-12T18:00", env)["duty"] in ("report", "shabbat")


def test_a_daily_window_is_a_work_clock_and_only_shabbat_is_quiet():
    # 2026-12-09: a daily 24 h window back to back read as silence by the group's say/desk hooks — the office mute for good
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        env = declared_env("daily 15:00 24 2,2,2,3,3,3,3,2,2,2  # every day\n", d)
        for when in ("2026-12-09T20:00", "2026-12-10T14:30", "2026-12-10T15:10", "2026-12-11T09:00"):
            r = now_at(when, env)
            assert r["in_shabbat"] is True and r["quiet"] is False, (when, r)     # a run is on; the group speaks
        r = now_at("2026-12-11T20:00", env)                                       # Friday night: Shabbat itself
        assert r["in_shabbat"] is True and r["quiet"] is True, r
    assert now_at("2026-11-28T10:00")["quiet"] is True                            # a Shabbat with no declared window


def test_a_cell_is_worked_only_across_its_window_and_with_real_work():
    # the owner, 2026-12-09 16:06 (DGO-3103): cells answered in minutes, the rest of the window waited out
    import datetime as dt
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("shabbat_mod", Path(__file__).resolve().parent / "shabbat.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    a = dt.datetime.fromisoformat("2026-12-09T16:12+02:00")
    b = dt.datetime.fromisoformat("2026-12-09T16:24+02:00")
    worked = ("- 16:12 measured `curl -w %{time_starttransfer}` → 0.36 s\n- 16:17 committed 8c0100bed\n"
              "- 16:23 DGO-3103 opened\n")
    got = m.check_cell(worked, a, b)
    assert got["worked"] and got["cover_pct"] >= 80 and got["real"] == 3, got
    rushed = "- 16:12 committed 8c0100bed\n- 16:14 DGO-3103\n- 16:15 `x` 1\n"      # all of it in the first three minutes
    assert not m.check_cell(rushed, a, b)["worked"]
    thin = "- 16:12 read the file\n- 16:18 thought about it\n- 16:23 wrote the answer\n"   # the whole window, no work
    assert not m.check_cell(thin, a, b)["worked"]
    late = "- 23:58 x\n- 00:07 committed 8c0100bed DGO-1 `y` 2\n"                  # a window across midnight
    got = m.check_cell(late, dt.datetime.fromisoformat("2026-12-09T23:55+02:00"),
                       dt.datetime.fromisoformat("2026-12-10T00:07+02:00"))
    assert got["cover_pct"] >= 70, got


NOTIMER = "nothing on this host: `dgo shabbat install` puts dgo-shabbat.timer here"


def verb(args: list, extra: str, root: str, when: str, **more) -> tuple:
    env = {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra, "DGO_SHABBAT_ROOT": root, "DGO_SHABBAT_UNIT_DIR": root, **more}
    r = subprocess.run([sys.executable, CLOCK] + args + ["--date", when], capture_output=True, text=True, env=env)
    return r.returncode, (json.loads(r.stdout) if r.returncode == 0 else r.stderr)


def test_start_runs_from_now_and_never_twice():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        rc, got = verb(["start"], extra, root, "2026-12-08T10:00")          # a Tuesday: no run on
        assert rc == 0 and got == {"started": True, "window": "2026-12-08 10:00 → 12-09 10:00", "kick": NOTIMER}, got
        r = now_at("2026-12-08T14:30", {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra})
        assert r["duty"] == "shabbat" and r["phase"]["n"] == 3, r            # 2,2,2,3…: phase 3 14:00–16:00 (equal: 2)
        rc, again = verb(["start", "12"], extra, root, "2026-12-08T14:00")
        assert rc == 0 and again == {"started": False, "running": "2026-12-08 10:00 → 12-09 10:00"}, again
        assert len(open(extra, encoding="utf-8").read().splitlines()) == 1
        assert verb(["start", "200"], extra, root, "2026-12-10T14:00")[0] == 2, "hours 1–72"
        assert verb(["start", "24", "nan,2,2,3,3,3,3,2,2,2"], extra, root, "2026-12-10T14:00")[0] == 2, "finite"


def test_a_start_before_shabbat_ends_as_shabbat_starts():
    import tempfile
    with tempfile.TemporaryDirectory() as root:                              # Shabbat 2026-12-11 16:18 (Tel Aviv)
        extra = os.path.join(root, "extra-windows.txt")
        rc, got = verb(["start"], extra, root, "2026-12-10T20:00")
        assert rc == 0 and got["window"] == "2026-12-10 20:00 → 12-11 16:18" and got["clipped"], got
        assert now_at("2026-12-11T17:00", {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra})["shabbat_start"] \
            == "2026-12-11T16:18+02:00", "Shabbat runs as itself"


def test_a_date_holds_one_run_so_no_run_reads_anothers_notes():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        rc, err = verb(["start"], os.path.join(root, "a.txt"), root, "2026-12-11T09:00")   # Friday: Shabbat's folder
        assert rc == 2 and "is the run of Fri 16:18: one run a date" in err, err
        extra = os.path.join(root, "b.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T06:00 2\n")                   # ended 08:00, same date
        rc, err = verb(["start"], extra, root, "2026-12-08T11:00")
        assert rc == 2 and "is the run of Tue 06:00" in err, err
        assert verb(["start"], extra, root, "2026-12-09T11:00")[0] == 0, "the next date is free"


def test_the_date_may_come_before_the_verb():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        env = {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra, "DGO_SHABBAT_ROOT": root, "DGO_SHABBAT_UNIT_DIR": root}
        r = subprocess.run([sys.executable, CLOCK, "--date", "2026-12-08T10:00", "start"], capture_output=True,
                           text=True, env=env)
        assert r.returncode == 0 and json.loads(r.stdout)["started"] is True, r
        r = subprocess.run([sys.executable, CLOCK, "start", "--date"], capture_output=True, text=True, env=env)
        assert r.returncode == 2 and "Traceback" not in r.stderr, r.stderr


def test_daily_is_one_line_and_off_removes_it_keeping_the_dated_ones():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-01T10:00 24\n")
        assert verb(["daily", "15:00"], extra, root, "2026-12-08T10:00") == (0, {"daily": "15:00 24 h", "kick": NOTIMER})
        open(os.path.join(root, "dgo-shabbat.timer"), "w").write("[Timer]\n")          # written, not enabled: nobody
        assert verb(["daily", "15:00"], extra, root, "2026-12-08T10:00")[1]["kick"] == NOTIMER
        os.makedirs(os.path.join(root, "timers.target.wants"))                        # enabled (a link there)
        open(os.path.join(root, "timers.target.wants", "dgo-shabbat.timer"), "w").write("[Timer]\n")
        assert verb(["daily", "16:30", "20"], extra, root, "2026-12-08T10:00") == (0, {"daily": "16:30 20 h",
                                                                                     "kick": "dgo-shabbat.timer"})
        rows = open(extra, encoding="utf-8").read().splitlines()
        assert rows[0] == "2026-12-01T10:00 24" and len(rows) == 2 and rows[1].startswith("daily 16:30 20 "), rows
        r = now_at("2026-12-08T17:00", {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra})
        assert r["duty"] == "shabbat" and r["shabbat_start"] == "2026-12-08T16:30+02:00", r
        assert verb(["daily", "off"], extra, root, "2026-12-08T10:00") == (0, {"daily": "off"})
        assert open(extra, encoding="utf-8").read().splitlines() == ["2026-12-01T10:00 24"]


def test_kick_starts_a_run_once_and_runs_its_start_hook():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w").write('echo "session up for $2"\n')
        assert verb(["kick"], extra, root, "2026-12-08T09:55")[1] == {"kicked": False, "duty": "prep"}
        rc, got = verb(["kick"], extra, root, "2026-12-08T10:05")
        assert rc == 0 and got["kicked"] and got["hook"] == ("scripts/shabbat-on-start.sh rc 0: session up for "
                                                             "2026-12-08T10:00+02:00"), got
        log = open(os.path.join(root, got["notes"], "log.md"), encoding="utf-8").read()
        assert log.startswith("- 10:05 the office started this run by itself: 2026-12-08 10:00 → 12-09 10:00"), log
        again = verb(["kick"], extra, root, "2026-12-08T10:10")[1]
        assert again["kicked"] is False and again["marked"].endswith("started by the office"), again


def test_a_run_whose_manager_went_silent_is_revived_through_the_next_app():
    import datetime as dt
    import tempfile
    with tempfile.TemporaryDirectory() as root:                  # the 12-10 run: its manager stopped, nobody came
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w", newline="\n").write(
            'echo "up via ${DGO_SHABBAT_VIA:-bina-claude}"\n')
        assert verb(["kick"], extra, root, "2026-12-08T10:05")[1]["kicked"] is True
        notes_dir = os.path.join(root, "context/private/daily/2026-12-08-tue/shabbat")
        at = lambda hm: (dt.datetime.fromisoformat(f"2026-12-08T{hm}+02:00").timestamp(),) * 2
        open(os.path.join(notes_dir, "heartbeat"), "w").write("10:20\n")
        os.utime(os.path.join(notes_dir, "heartbeat"), at("10:20"))
        os.utime(os.path.join(notes_dir, "log.md"), at("11:02"))  # the office's hourly line is no manager
        open(os.path.join(notes_dir, "queue.md"), "w").write("- **the run's manager** · 11:02 progress: closes 0\n")
        os.utime(os.path.join(notes_dir, "queue.md"), at("11:02"))  # nor its hourly correction (the 12-16 run)
        assert verb(["kick"], extra, root, "2026-12-08T11:10")[1]["marked"].endswith("started by the office")
        got = verb(["kick"], extra, root, "2026-12-08T11:25")[1]
        assert got == {"kicked": "revived", "via": "bina-claude", "silent_since": "2026-12-08T10:20",
                       "hook": "scripts/shabbat-on-start.sh rc 0: up via bina-claude"}, got
        assert verb(["kick"], extra, root, "2026-12-08T12:00")[1]["kicked"] is False      # one revive an hour
        got = verb(["kick"], extra, root, "2026-12-08T12:30")[1]
        assert got["via"] == "office" and got["hook"].endswith("up via office"), got   # the office's agent (DGO-3933)
        log = open(os.path.join(notes_dir, "log.md"), encoding="utf-8").read()
        assert "- 11:25 the run's manager was silent since 12-08 10:20: revived through bina-claude" in log, log
        os.utime(os.path.join(notes_dir, "heartbeat"), at("13:00"))                       # a manager is back
        assert verb(["kick"], extra, root, "2026-12-08T13:40")[1]["kicked"] is False


def test_a_reported_run_gives_its_report_hours_to_the_next_runs_prep():
    import tempfile
    with tempfile.TemporaryDirectory() as root:                  # 12-10 15:00 → 12-11 15:00, then Shabbat 16:18
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-10T15:00 24\n")
        env = {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra, "DGO_SHABBAT_ROOT": root}
        r = now_at("2026-12-11T15:53", env)
        assert r["duty"] == "report" and r["notes"].endswith("2026-12-10-thu/shabbat"), r
        os.makedirs(os.path.join(root, r["notes"]))
        open(os.path.join(root, r["notes"], "report.md"), "w").write("# report\n")
        r = now_at("2026-12-11T15:53", env)
        assert r["duty"] == "prep" and r["shabbat_start"] == "2026-12-11T16:18+02:00", r
        assert r["notes"].endswith("2026-12-11-fri/shabbat"), r


def test_two_runs_on_one_date_are_each_started():
    import datetime as dt
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T06:00 4\n2026-12-08T12:00 4\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w", newline="\n").write('echo "up $2"\n')
        assert verb(["kick"], extra, root, "2026-12-08T06:05")[1]["kicked"] is True
        notes_dir = os.path.join(root, "context/private/daily/2026-12-08-tue/shabbat")
        os.utime(os.path.join(notes_dir, "log.md"), (dt.datetime.fromisoformat("2026-12-08T06:05+02:00").timestamp(),) * 2)
        assert verb(["kick"], extra, root, "2026-12-08T12:05")[1]["hook"].endswith("up 2026-12-08T12:00+02:00")
        assert sorted(f for f in os.listdir(notes_dir) if f.startswith(".")) == [".started-0600", ".started-1200"]


def test_a_run_worked_by_hand_in_its_folder_is_marked_and_its_hook_never_run():
    import datetime as dt
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w", newline="\n").write('touch "$1/HOOK-RAN"\n')
        notes_dir = os.path.join(root, "context/private/daily/2026-12-08-tue/shabbat")
        os.makedirs(notes_dir)
        open(os.path.join(notes_dir, "prep.md"), "w").write("- 09:50 prep\n")             # a manager started in prep
        os.utime(os.path.join(notes_dir, "prep.md"), (dt.datetime.fromisoformat("2026-12-08T09:50+02:00").timestamp(),) * 2)
        got = verb(["kick"], extra, root, "2026-12-08T10:05")[1]
        assert got["kicked"] is False and got["marked"] == "already being worked (prep.md written 09:50)", got
        assert not os.path.exists(os.path.join(notes_dir, "HOOK-RAN"))
        assert verb(["kick"], extra, root, "2026-12-08T10:10")[1]["marked"].endswith("(prep.md written 09:50)")


def test_a_failed_hooks_own_files_never_pass_for_hand_work():
    import datetime as dt
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w", newline="\n").write(
            '[ -f "$1/manager.md" ] && { echo "manager up"; exit 0; }\necho "door said no" > "$1/manager.md"; exit 22\n')
        assert verb(["kick"], extra, root, "2026-12-08T10:05")[1]["failed"].startswith("scripts/shabbat-on-start.sh rc 22")
        notes_dir = os.path.join(root, "context/private/daily/2026-12-08-tue/shabbat")
        os.utime(os.path.join(notes_dir, "manager.md"), (dt.datetime.fromisoformat("2026-12-08T10:05+02:00").timestamp(),) * 2)
        got = verb(["kick"], extra, root, "2026-12-08T10:10")[1]
        assert got["kicked"] is True and got["hook"].endswith("manager up"), got


def test_a_daily_day_on_shabbats_date_gives_way_to_it():
    import tempfile
    with tempfile.TemporaryDirectory() as root:                              # Shabbat 2026-12-11 16:18 (Tel Aviv)
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("daily 06:00 8\n")       # Friday 06:00–14:00 touches nothing
        env = {**ENV, "DGO_SHABBAT_EXTRA_FILE": extra}
        assert now_at("2026-12-10T07:00", env)["shabbat_start"] == "2026-12-10T06:00+02:00"
        r = now_at("2026-12-11T09:00", env)                                  # kept, it would be «shabbat 06:00»
        assert r["duty"] == "prep" and r["shabbat_start"] == "2026-12-11T16:18+02:00", r


def test_a_hook_that_does_not_answer_is_never_run_twice():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w", newline="\n").write("echo asked; sleep 4\n")
        got = verb(["kick"], extra, root, "2026-12-08T10:05", DGO_SHABBAT_HOOK_S="1")[1]
        assert got["kicked"] == "unknown" and got["hook"] == ("scripts/shabbat-on-start.sh did not answer in 1 s: "
                                                              "asked"), got
        again = verb(["kick"], extra, root, "2026-12-08T10:10", DGO_SHABBAT_HOOK_S="1")[1]
        assert again["kicked"] is False and "not tried again" in again["marked"], again


def test_without_its_hook_kick_marks_nothing_so_the_hook_can_start_it_later():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        got = verb(["kick"], extra, root, "2026-12-08T10:05")[1]
        assert got["kicked"] is False and got["waiting"].startswith("no scripts/shabbat-on-start.sh"), got
        assert not os.path.exists(os.path.join(root, "context")), "nothing written while it waits"
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w").write("true\n")
        assert verb(["kick"], extra, root, "2026-12-08T10:10")[1]["kicked"] is True


def test_a_failing_hook_is_tried_three_times_and_said_once():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        open(os.path.join(root, "scripts", "shabbat-on-start.sh"), "w").write('echo "door closed"; exit 3\n')
        runs = [verb(["kick"], extra, root, f"2026-12-08T10:{m:02d}")[1] for m in (5, 10, 15, 20)]
        assert [r.get("failed") for r in runs[:3]] == ["scripts/shabbat-on-start.sh rc 3: door closed"] * 3, runs
        assert runs[3]["gave_up"] == "scripts/shabbat-on-start.sh failed 3 times", runs[3]
        notes_dir = os.path.join(root, "context/private/daily/2026-12-08-tue/shabbat")
        assert not os.path.exists(os.path.join(notes_dir, ".started-1000"))
        log = open(os.path.join(notes_dir, "log.md"), encoding="utf-8").read().splitlines()
        assert len(log) == 1 and "could NOT start this run: scripts/shabbat-on-start.sh rc 3" in log[0], log


def test_a_failed_start_says_the_drivers_reason_and_tries_the_next_app():
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as root:      # the 12-25 Shabbat: three tries at one blocked driver (DGO-4334)
        extra = os.path.join(root, "extra-windows.txt")
        open(extra, "w", encoding="utf-8").write("2026-12-08T10:00 24\n")
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy(os.path.join(os.path.dirname(CLOCK), "shabbat-on-start.sh"), os.path.join(root, "scripts"))
        dgo = os.path.join(root, "dgo")                  # the real start script, before a driver that refuses
        open(dgo, "w", newline="\n").write('#!/bin/sh\necho "$*" >> "$(dirname "$0")/asked"\n'
                                           'echo "[agent] a dialog is up over the app: nothing clicked" >&2\nexit 2\n')
        os.chmod(dgo, 0o755)
        runs = [verb(["kick"], extra, root, f"2026-12-08T10:{m:02d}")[1] for m in (5, 10, 15)]
        why = "nothing started — [agent] a dialog is up over the app: nothing clicked"
        assert [r.get("failed") for r in runs] == [f"scripts/shabbat-on-start.sh rc 1: {v} did not start the manager: "
                                                   f"{why}" for v in ("bina-claude", "office", "bina-claude")], runs
        asked = open(os.path.join(root, "asked"), encoding="utf-8").read().splitlines()
        assert len(asked) == 3 and "--app bina-claude" in asked[0] and "--app bina-claude" in asked[2], asked
        assert "--app" not in asked[1] and "--model" in asked[1], asked   # the office's own agent, its model pinned
        log = open(os.path.join(root, "context/private/daily/2026-12-08-tue/shabbat/log.md"), encoding="utf-8").read()
        assert why in log, log


def test_an_apps_request_file_starts_a_run_once_by_its_time():
    import datetime as dt
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        ask = os.path.join(root, "data", "azaria-group", "state", "shabbat-start")
        os.makedirs(os.path.dirname(ask))
        open(ask, "w", encoding="utf-8").write("12  # the group: «פרוטוקול שבת»\n")
        at = lambda when: dt.datetime.fromisoformat(when).timestamp()
        os.utime(ask, (at("2026-12-08T09:58+02:00"),) * 2)
        got = verb(["kick"], extra, root, "2026-12-08T10:00")[1]
        assert got["asked"] == [{"from": "data/azaria-group/state/shabbat-start", "started": True,
                                 "window": "2026-12-08 10:00 → 12-08 22:00", "kick": NOTIMER}], got
        assert got["duty"] == "shabbat" and "waiting" in got, got
        assert "asked" not in verb(["kick"], extra, root, "2026-12-08T10:05")[1], "a request is taken once"
        os.utime(ask, (at("2026-12-08T10:08+02:00"),) * 2)            # asked again: a new time
        again = verb(["kick"], extra, root, "2026-12-08T10:10")[1]["asked"]
        assert again == [{"from": "data/azaria-group/state/shabbat-start", "started": False,
                          "running": "2026-12-08 10:00 → 12-08 22:00"}], again
        assert len(open(extra, encoding="utf-8").read().splitlines()) == 1


def test_a_request_older_than_half_an_hour_is_remembered_never_run():
    import datetime as dt
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        extra = os.path.join(root, "extra-windows.txt")
        ask = os.path.join(root, "data", "azaria-group", "state", "shabbat-start")
        os.makedirs(os.path.dirname(ask))
        open(ask, "w").write("\n")
        os.utime(ask, (dt.datetime.fromisoformat("2026-12-08T08:00+02:00").timestamp(),) * 2)
        got = verb(["kick"], extra, root, "2026-12-08T10:00")[1]
        assert got["asked"][0]["started"] is False and got["asked"][0]["stale"].startswith("asked 2026-12-08 08:00"), got
        assert got["duty"] == "none" and not os.path.exists(extra), got
        assert "asked" not in verb(["kick"], extra, root, "2026-12-08T10:05")[1]


def test_the_timer_unit_quotes_its_path_and_runs_kick():
    import importlib.util
    spec = importlib.util.spec_from_file_location("clock_units", CLOCK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from pathlib import Path
    svc, tim = m.units(Path("/Users/x/My DGO 100%$"), "x")
    assert 'ExecStart=/usr/bin/env python3 "/Users/x/My DGO 100%%$$/scripts/shabbat.py" kick' in svc, svc
    assert "WorkingDirectory=-/Users/x/My DGO 100%%$\n" in svc, svc                     # $ is a command line's only
    assert "User=x" in svc and "KillMode=process" in svc and "OnCalendar=*:0/5" in tim


def test_the_hours_likely_sweep_is_owed_until_a_line_says_it_was_done():
    # the audit, 2026-12-10 00:28: «corrections that travel by message fade — put this one in the protocol»
    import importlib.util
    import tempfile
    spec = importlib.util.spec_from_file_location("shabbat_under_test", CLOCK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    progress = ("- 01:02 progress (office, 1.0 h): closed 3 (with proof 3) · folded 0 / likely done, not closed 2 "
                "(DGO-1084 DGO-3118) / cells worked 1 of 3\n")
    with tempfile.TemporaryDirectory() as d:
        log = os.path.join(d, "log.md")
        assert m.sweep_due(log) is None, "no log, nothing owed"
        with open(log, "w", encoding="utf-8") as f:
            f.write("- 00:50 king: a line\n" + progress)
        got = m.sweep_due(log)
        assert got["since"] == "01:02" and got["likely"] == ["DGO-1084", "DGO-3118"], got
        with open(log, "a", encoding="utf-8") as f:
            f.write("- 01:04 THE :05 SWEEP of «likely»: DGO-1084 … DGO-3118 …\n")
        assert m.sweep_due(log) is None, "a sweep line after it: done"
        with open(log, "a", encoding="utf-8") as f:
            f.write(progress.replace("01:02", "02:02"))
        assert m.sweep_due(log)["since"] == "02:02", "the next hour's line owes its own"
        with open(log, "a", encoding="utf-8") as f:
            f.write("- 03:02 progress (office, 1.0 h): closed 4 (with proof 4) / cells worked 3 of 3\n")
        assert m.sweep_due(log)["since"] == "02:02", "an hour with no «likely» owes nothing new"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
