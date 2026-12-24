#!/usr/bin/env python3
"""Azaria Live (scripts/azaria-live.py, DGO-4099): the switch writes the run clock's one daily line, and the guard reads
the session and the slot and acts on the first that fails — every door it calls is a stub here (DGO_LIVE_DGO).

    python3 scripts/test_azaria_live.py
"""
import datetime as dt
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):                  # its asserts say Hebrew: Windows' ANSI stdout dies on it (G10)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="azaria-live-test."))
WORLD = TMP / "world.json"
CALLS = TMP / "calls.jsonl"
STUB = TMP / "dgo"
STUB.write_text(f"""#!{sys.executable}
import json, sys
a = sys.argv[1:]
open({str(CALLS)!r}, "a").write(json.dumps(a) + "\\n")
w = json.load(open({str(WORLD)!r}))
app = a[a.index("--app") + 1] if "--app" in a else "office"
if "list" in a:
    print(json.dumps([s for s in w["sessions"].values() if s.get("app", "bina-claude") == app])); sys.exit(0)
if "show" in a:
    s = w["sessions"].get(a[-1])
    if not s: print("no such session", file=sys.stderr); sys.exit(1)
    print(json.dumps(s)); sys.exit(0)
if "new" in a and w.get("new_fails"):
    print("[dgo] notice: the engine keeps its own copy of the docker-client) so pulls and builds do not die on it",
          file=sys.stderr)
    print("error: the Claude app's driver did not open the page (atspi timed out)", file=sys.stderr)
    print("[dgo] notice: one more line after it", file=sys.stderr); sys.exit(3)
if "new" in a:
    sid = w.pop("next_id", "local_new")
    q = bool(w.get("new_queued"))
    w["sessions"][sid] = {{"id": sid, "title": a[a.index("-t") + 1], "running": not q, "queued": q, "app": app,
                          "created_at": "2026-12-23T16:31:00Z"}}
    json.dump(w, open({str(WORLD)!r}, "w"))
    print(json.dumps({{"id": sid, **({{"queued": True, "queue": 3}} if q else {{}})}})); sys.exit(0)
if "send" in a and w.get("send_refused"):
    print("nothing was sent: the composer holds a draft that is not ours", file=sys.stderr); sys.exit(3)
if "send" in a and w.get("send_busy", 0) > 0:
    w["send_busy"] -= 1; json.dump(w, open({str(WORLD)!r}, "w"))
    print("agent: another call is driving the app right now; nothing was sent — send again when it ends",
          file=sys.stderr); sys.exit(6)
if "send" in a:
    print(f"queued for {{a[-2]}}")
    if w.get("send_note"): print(w["send_note"], file=sys.stderr)
    sys.exit(0)
sys.exit(2)
""")
STUB.chmod(0o755)
os.environ.update({"DGO_SHABBAT_ROOT": str(TMP), "DGO_SHABBAT_EXTRA_FILE": str(TMP / "extra-windows.txt"),
                   "DGO_LIVE_FILE": str(TMP / "azaria-live.json"), "DGO_LIVE_DGO": str(STUB),
                   "DGO_LIVE_RETRY_S": "0"})
for k in ("DGO_SHABBAT_LAT", "DGO_SHABBAT_LON", "DGO_SHABBAT_TZ"):
    os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("azaria_live", HERE / "azaria-live.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
TZ = m.TZ
WED = lambda h, mi=0: dt.datetime(2026, 12, 23, h, mi, tzinfo=TZ)   # a Wednesday: no Shabbat in the way


def world(sessions=(), next_id="local_new", new_fails=False, send_busy=0, send_note="", send_refused=False):
    WORLD.write_text(json.dumps({"sessions": {s["id"]: s for s in sessions}, "next_id": next_id,
                                 "new_fails": new_fails, "send_busy": send_busy, "send_note": send_note,
                                 "send_refused": send_refused}))
    CALLS.write_text("")


def calls():
    return [json.loads(x) for x in CALLS.read_text().splitlines() if x.strip()]


def notes():
    return TMP / "context/private/daily/2026-12-23-wed/shabbat"


def test_on_writes_the_daily_line_and_off_removes_it():
    m.turn_on(WED(12))
    assert "daily 18:00 24 1,1,1,1,1,1,1,1,1,1" in (TMP / "extra-windows.txt").read_text(), "ten equal phases from 18:00"
    assert m.load()["on"] is True
    st = m.status(WED(18, 30))
    assert st["duty"] == "shabbat" and st["now"]["n"] == "1.3", st.get("now")
    assert len(st["cells"]) == 100 and st["count"]["future"] == 97, st["count"]
    m.turn_off(WED(12))
    assert "daily" not in (TMP / "extra-windows.txt").read_text() and m.load()["on"] is False
    assert m.watch(WED(18, 30)) == {"live": "off"}, "off: the guard does nothing"
    m.turn_on(WED(12))


def test_no_session_opens_one_with_the_slots_brief():
    m.save({"on": True, "at": "18:00"})
    world()
    got = m.watch(WED(18, 30))
    new = [c for c in calls() if "new" in c]
    assert len(new) == 1 and "--lane" in new[0], new
    assert "slot 1.3" in new[0][-1] and "01-idea/03-context.md" in new[0][-1], new[0][-1][:300]
    assert got["session"] == "local_new" and "opened a session through bina-claude" in got["did"], got
    assert "opened a session" in (notes() / "live.md").read_text()


def test_an_idle_session_off_the_slot_is_sent_it_and_a_running_one_is_steered():
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": False, "title": "x"}])
    got = m.watch(WED(18, 30))
    send = [c for c in calls() if "send" in c]
    assert len(send) == 1 and "--steer" not in send[0] and "local_a" in send[0], send
    assert "sent to" in got["did"], got
    world([{"id": "local_a", "running": True, "title": "x"}])
    got = m.watch(WED(18, 35))
    send = [c for c in calls() if "send" in c]
    assert len(send) == 1 and "--steer" in send[0], send


def test_a_slot_being_written_is_left_alone():
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}])
    f = notes() / "01-idea/03-context.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("- 18:29 opened\n")
    t = WED(18, 31).timestamp()
    os.utime(f, (t, t))
    got = m.watch(WED(18, 33))
    assert not [c for c in calls() if "send" in c or "new" in c], calls()
    assert got["ok"] is True and got["did"] == "", got
    f.unlink()


def test_three_nudges_unheard_open_another_through_the_office():
    # three in a row, counted across slots (a 14.4-minute slot has three ticks at most: per slot it never reached 3)
    m.save({"on": True, "unheard": {"id": "local_a", "n": 3}, "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude"}],
            "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}], next_id="local_b")
    got = m.watch(WED(18, 40))
    new = [c for c in calls() if "new" in c]
    assert len(new) == 1 and "--app" not in new[0] and "--model" in new[0], new
    assert got["session"] == "local_b" and "wrote nothing" in got["did"], got


def test_the_run_clocks_own_start_is_given_time():
    m.save({"on": True})
    world()
    notes().mkdir(parents=True, exist_ok=True)
    (notes() / ".started-1800").write_text("started by the office\n")
    t = WED(18, 1).timestamp()
    os.utime(notes() / ".started-1800", (t, t))
    got = m.watch(WED(18, 5))
    assert not [c for c in calls() if "new" in c], "a second manager while the first is starting"
    assert got["session_state"] == "starting", got
    got = m.watch(WED(18, 30))
    assert [c for c in calls() if "new" in c], "after the grace, nobody showed: one is opened"


def test_a_session_whose_turns_die_at_once_is_replaced_and_its_door_not_tried_again():
    m.save({"on": True, "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude"}],
            "session": {"app": "office", "id": "session-x", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    zero = {"uncachedInputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0, "cacheWriteTokens": 0}
    world([{"id": "session-x", "running": False, "turns": 1, "tokens": zero, "app": "office"}], next_id="local_c")
    got = m.watch(WED(18, 30))
    new = [c for c in calls() if "new" in c]
    assert len(new) == 1 and "--lane" in new[0], ("refused through the office: the next goes through bina-claude", new)
    assert got["session"] == "local_c" and "is failed" in got["did"], got
    assert m.load()["refused"] == {"2026-12-23T18:00": ["office"]}


def test_a_session_at_rest_whose_door_counts_no_tokens_is_not_a_refusal():
    # 12-23 20:05: the Claude app's manager, at rest after its turn, read «failed: its route refuses» — that door
    # gives `tokens: {}` (it counts none), and an empty count was taken for a count of zeros
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_rest", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_rest", "running": False, "turns": 1, "tokens": {}, "app": "bina-claude"}])
    got = m.watch(WED(18, 30))
    assert got["session"] == "local_rest" and got["session_state"] == "idle", got
    assert not [c for c in calls() if "new" in c] and [c for c in calls() if "send" in c], calls()
    assert not (m.load().get("refused") or {}).get("2026-12-23T18:00"), m.load().get("refused")


def test_the_count_of_unheard_nudges_goes_on_across_slots_and_a_write_clears_it():
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}])
    for t in (WED(18, 30), WED(18, 35), WED(18, 50)):      # slots 1.3, 1.3, 1.4
        m.watch(t)
    assert {k: m.load()["unheard"].get(k) for k in ("id", "n")} == {"id": "local_a", "n": 3}, m.load().get("unheard")
    got = m.watch(WED(18, 55))
    assert "told its slot 3 times in a row" in got["did"], got
    m.save({"on": True, "unheard": {"id": "local_a", "n": 2},
            "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}])
    f = notes() / "01-idea/03-context.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("- 18:30 x\n")
    os.utime(f, (WED(18, 31).timestamp(),) * 2)
    m.watch(WED(18, 33))
    assert m.load()["unheard"]["n"] == 0, "a write is the session heard"
    f.unlink()


def test_a_slot_that_just_began_is_not_nudged_while_the_one_before_is_being_written():
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}])
    prev = notes() / "01-idea/03-context.md"                # slot 1.3 ends 18:43; 1.4 begins
    prev.parent.mkdir(parents=True, exist_ok=True)
    prev.write_text("- 18:42 x\n")
    os.utime(prev, (WED(18, 42).timestamp(),) * 2)
    got = m.watch(WED(18, 45))
    assert got["slot"] == "1.4" and not [c for c in calls() if "send" in c], (got, calls())
    prev.unlink()


def test_a_file_touched_lately_whose_last_stamp_is_old_is_not_a_slot_being_worked():
    # 12-23 21:21–21:36 slot 2.5 was edited till 21:31 while its stamps ran 21:27–21:30: the guard read «written» by the
    # file's time, the grade (stamps, shabbat.check_cell) read 20 % — thin
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}])
    f = notes() / "01-idea/03-context.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("- 18:29 opened\n- 24:00 a time that is none\n\nnotes added later, with no stamp\n")
    os.utime(f, (WED(18, 35).timestamp(),) * 2)
    got = m.watch(WED(18, 36))
    assert [c for c in calls() if "send" in c] and got["written"] == "", (got, calls())
    f.unlink()


def test_the_slot_before_covers_a_new_slots_first_three_minutes_not_six():
    # 12-23 slot 2.5 began 21:21 and was opened at 21:27: the six minutes the slot before covered were a third of it
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}])
    prev = notes() / "01-idea/03-context.md"                # slot 1.3 ends 18:43:12; 1.4 begins
    prev.parent.mkdir(parents=True, exist_ok=True)
    prev.write_text("- 18:42 x\n")
    got = m.watch(WED(18, 47))
    assert got["slot"] == "1.4" and [c for c in calls() if "send" in c], (got, calls())
    prev.unlink()


def test_a_busy_driver_is_told_again_and_what_it_never_sent_is_not_counted_unheard():
    # 12-23 21:10, 21:15, 21:40, 21:55: «another call is driving the app right now; nothing was sent» — three of those
    # in a row would have opened a second manager beside one that was working
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}], send_busy=2)
    got = m.watch(WED(18, 36))
    assert len([c for c in calls() if "send" in c]) == 3 and got["kind"] == "nudged", (got, calls())
    m.save({"on": True, "unheard": {"id": "local_a", "n": 2},
            "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}], send_busy=9)
    got = m.watch(WED(18, 36))
    assert got["kind"] == "nudge_failed" and m.load()["unheard"] == {"id": "local_a", "n": 2, "busy": 1}, \
        (got, m.load().get("unheard"))
    assert not [c for c in calls() if "new" in c], calls()
    world([{"id": "local_a", "running": True, "title": "x"}], send_busy=9)
    m.watch(WED(18, 41))
    assert m.load()["unheard"] == {"id": "local_a", "n": 3, "busy": 0}, "two busy ticks are one nudge unheard"


def test_a_door_that_refuses_to_send_for_good_counts_as_unheard_and_is_not_told_again_in_the_tick():
    # the second reader: «nothing was sent» is also the account refused, a draft in the composer, a prompt only its
    # person answers — none passes by itself, and a dead session must still be replaced after NUDGES ticks
    m.save({"on": True, "unheard": {"id": "local_a", "n": 1},
            "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}], send_refused=True)
    got = m.watch(WED(18, 36))
    assert len([c for c in calls() if "send" in c]) == 1 and got["kind"] == "nudge_failed", (got, calls())
    assert m.load()["unheard"]["n"] == 2, m.load().get("unheard")


def test_a_word_still_waiting_in_the_doors_line_is_not_piled_on_and_a_queued_one_is_said_so():
    # 12-23 22:25 and 22:30 the log read «sent to local_2bd53c9b (idle): its context, question and file» while the door
    # held both in the session's line (line_places [2]) and failed to deliver them, «not-focused»
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": False, "turns": 2, "title": "x", "line": ["q1"],
            "line_failed": [{"qid": "q0", "code": "not-focused", "maybe": False}]}])
    got = m.watch(WED(18, 36))
    assert not [c for c in calls() if "send" in c], calls()
    assert "1 message(s) still wait in the door's line" in got["did"] and "not-focused" in got["did"], got["did"]
    assert got["kind"] == "nudge_failed" and m.load()["unheard"]["n"] == 1, (got, m.load().get("unheard"))
    world([{"id": "local_a", "running": False, "turns": 2, "title": "x"}], send_note="queued: #2 in line")
    got = m.watch(WED(18, 41))
    assert [c for c in calls() if "send" in c] and "the door: queued: #2 in line" in got["did"], got["did"]


def test_a_session_dropped_for_never_hearing_is_not_taken_back_and_a_start_in_line_is_given_time():
    # 12-23 22:35 local_2bd53c9b was replaced (told 3 times, wrote nothing) by a start the door queued at #3; 22:50 that
    # start was called dead (10 min) and the dropped session was adopted back, idle, its brief still stuck in the line
    run = "2026-12-23T18:00"
    m.save({"on": True, "unheard": {"id": "local_a", "n": 3}, "refused": {run: ["office"]},   # as that night
            "session": {"app": "bina-claude", "id": "local_a", "run": run, "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": False, "turns": 2, "title": "עזריה לייב — you are this",
            "created_at": "2026-12-23T16:31:00Z", "line": ["q1"]}], next_id="pending-q")
    w = json.loads(WORLD.read_text()); w["new_queued"] = True; WORLD.write_text(json.dumps(w))
    got = m.watch(WED(18, 35))
    assert got["session"] == "pending-q" and "wrote nothing" in got["did"], got
    st = m.load()
    assert st["dropped"] == {run: ["local_a"]} and st["session"].get("queued") is True, st
    down = next(t for t in st["opened"] if t.get("id") == "local_a")
    assert down.get("dropped") and not down.get("released"), ("its words still wait in the line: not told yet", down)
    assert not [c for c in calls() if "send" in c and "local_a" in c], calls()
    w = json.loads(WORLD.read_text())
    w["sessions"]["pending-q"] = {"id": "pending-q", "starting": True, "title": ""}   # out of the line, being typed
    WORLD.write_text(json.dumps(w))
    got = m.watch(WED(18, 55))              # 20 min: past GRACE_MIN, inside QUEUED_MIN + GRACE_MIN for a queued start
    assert got["session"] == "pending-q" and got["did"] == "", got
    assert "adopted local_a" not in (notes() / "live.md").read_text()
    w = json.loads(WORLD.read_text()); w.update(next_id="local_c", new_queued=False); WORLD.write_text(json.dumps(w))
    got = m.watch(WED(19, 20))                              # 45 minutes: a start that will not come
    assert got["session"] == "local_c" and "adopted" not in got["did"], got
    w = json.loads(WORLD.read_text())
    w["sessions"]["local_a"].update(running=True, line=[])  # its stuck words delivered at last: it wakes
    WORLD.write_text(json.dumps(w))
    m.watch(WED(19, 25))
    down = [c for c in calls() if "send" in c and "local_a" in c]
    assert down and "another session (local_c) is this run's manager" in down[0][-1], calls()


def test_a_dropped_session_held_by_the_line_never_keeps_a_late_duplicate_from_its_stand_down():
    # the second reader: B opened and dropped had two unreleased entries, both of step 3's two places, both skipped
    # while B waited — C, started late beside the next manager D, was never told
    run = "2026-12-23T18:00"
    m.save({"on": True, "refused": {run: ["office"]}, "unheard": {"id": "local_b", "n": 3},
            "opened": [{"run": run, "via": "bina-claude", "id": "local_b"}],
            "session": {"app": "bina-claude", "id": "local_b", "run": run, "since": WED(18, 1).isoformat()}})
    world([{"id": "local_b", "running": False, "turns": 1, "title": "x", "line": ["q"]}], next_id="pending-c")
    w = json.loads(WORLD.read_text()); w["new_queued"] = True; WORLD.write_text(json.dumps(w))
    m.watch(WED(18, 35))
    mine = [t for t in m.load()["opened"] if t.get("id") == "local_b"]
    assert len(mine) == 1 and mine[0].get("dropped_at") and not mine[0].get("released"), mine
    w = json.loads(WORLD.read_text()); w.update(next_id="local_d", new_queued=False); WORLD.write_text(json.dumps(w))
    assert m.watch(WED(19, 10))["session"] == "local_d"
    w = json.loads(WORLD.read_text())
    w["sessions"]["pending-c"] = {"id": "local_c", "running": True, "title": ""}   # C began after all
    WORLD.write_text(json.dumps(w))
    m.watch(WED(19, 15))
    down = [c for c in calls() if "send" in c and "local_c" in c]
    assert down and "another session (local_d) is this run's manager" in down[0][-1], calls()


def test_a_start_in_line_waits_only_when_the_next_open_would_queue_behind_it():
    # the second reader: through the other door (the office's agent has no line) a queued start gets GRACE_MIN only
    run = "2026-12-23T18:00"
    m.save({"on": True, "opened": [{"run": run, "via": "bina-claude", "id": "pending-z"}],
            "session": {"app": "bina-claude", "id": "pending-z", "run": run, "since": WED(18, 30).isoformat(),
                        "queued": True}})
    world([{"id": "pending-z", "queued": True, "title": ""}], next_id="session-o")
    got = m.watch(WED(18, 45))
    new = [c for c in calls() if "new" in c]
    assert len(new) == 1 and "--model" in new[0] and got["session"] == "session-o", (got, new)


def test_a_switch_turned_off_during_a_tick_stays_off():
    m.save({"on": True})
    world()
    real = m.open_session
    def off_meanwhile(*a, **k):                             # the owner presses «off» while the guard is in a door
        m.turn_off(WED(18, 30))
        return real(*a, **k)
    m.open_session = off_meanwhile
    try:
        m.watch(WED(18, 30))
    finally:
        m.open_session = real
    assert m.load()["on"] is False, "the guard wrote «on» back"
    m.turn_on(WED(12))


def test_a_door_that_does_not_answer_is_not_a_session_gone():
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_gone_maybe", "run": "2026-12-23T18:00",
                                     "since": WED(18, 1).isoformat()}})
    world()                                                 # the stub exits 1 for a session it does not hold
    got = m.watch(WED(18, 30))
    assert got["session_state"] == "unknown" and not [c for c in calls() if "new" in c], got


def test_a_start_called_failed_that_came_up_is_adopted_and_a_late_duplicate_stands_down():
    # 12-23 19:35: the open «did not answer», the session began at 19:37 titled from its first words
    m.save({"on": True, "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude", "id": "pending-dup"}],
            "session": {"app": "bina-claude", "id": "pending-old", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "pending-old", "failed": "left-in-composer", "title": ""},
           {"id": "local_up", "title": "עזריה לייב — you are this run's manager", "running": True,
            "created_at": "2026-12-23T16:37:00Z"},
           {"id": "pending-dup", "running": True, "title": "x"}])
    got = m.watch(WED(18, 40))
    assert got["session"] == "local_up" and not [c for c in calls() if "new" in c], (got, calls())
    down = [c for c in calls() if "send" in c and "pending-dup" in c]
    assert down and "another session (local_up) is this run's manager" in down[0][-1], calls()
    assert "adopted local_up" in (notes() / "live.md").read_text()


def test_a_door_that_refuses_an_open_is_logged_by_its_error_line_not_a_cut_of_its_notices():
    # 12-23 19:30 the log read «could NOT open a session through bina-claude: docker-client) so pulls and builds do
    # not die on it» — the last 200 characters of the door's notices, cut mid-line; its error was never said
    m.save({"on": True})
    world(new_fails=True)
    got = m.watch(WED(18, 30))
    assert "exit 3: error: the Claude app's driver did not open the page" in got["did"], got["did"]
    assert "docker-client" not in got["did"] and "one more line" not in got["did"], got["did"]


def test_the_run_managers_session_is_adopted_by_its_title():
    m.save({"on": True})
    world([{"id": "local_run", "title": "Run 2026-12-23 — manager", "running": True,
            "created_at": "2026-12-23T16:01:00Z"}])
    got = m.watch(WED(18, 30))
    assert got["session"] == "local_run" and not [c for c in calls() if "new" in c], got


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("ok")
