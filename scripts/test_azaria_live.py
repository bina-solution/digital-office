#!/usr/bin/env python3
"""Azaria Live (scripts/azaria-live.py, DGO-4099): the switch writes the run clock's one daily line, and the guard reads
the session and the slot and acts on the first that fails — every door it calls is a stub here (DGO_LIVE_DGO).

    python3 scripts/test_azaria_live.py
"""
import contextlib
import datetime as dt
import importlib.util
import io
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
if "faces" in a:
    if not w.get("face"): print("error: the door does not answer", file=sys.stderr); sys.exit(6)
    print(json.dumps({{"live": w["face"]}})); sys.exit(0)
if "model" in a:
    sys.exit(3 if w.get("set_fails") else 0)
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


def test_a_promise_read_failed_once_that_starts_later_is_still_told_to_stand_down():
    # 12-24 04:10: the open queued at 03:40 was replaced, read failed once and released; it began at 04:14 beside the
    # manager and was never told (DGO-4147). Let go only on its third such read in a row
    mgr = {"app": "bina-claude", "id": "local_mgr", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}
    m.save({"on": True, "session": mgr,
            "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude", "id": "pending-late"}]})
    up = {"id": "local_mgr", "running": True, "title": "x"}
    world([up, {"id": "pending-late", "failed": "not-focused", "title": ""}])
    m.watch(WED(18, 40))
    entry = m.load()["opened"][0]
    assert not entry.get("released") and entry.get("lost") == 1, ("one failed read is not the end of a promise", entry)
    st = m.load()
    world([up])                                     # the promise came up: the door shows it by its session's own id
    w = json.loads(WORLD.read_text())
    w["sessions"]["pending-late"] = {"id": "local_late", "running": True, "title": "x"}
    WORLD.write_text(json.dumps(w))
    m.watch(WED(18, 45))
    down = [c for c in calls() if "send" in c and "local_late" in c]
    assert down and "another session (local_mgr) is this run's manager" in down[0][-1], calls()
    # three failed reads in a row let a promise go; a session's own id read failed is let go at once
    m.save({**st, "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude", "id": "pending-lost"}]})
    world([up, {"id": "pending-lost", "failed": "not-focused", "title": ""}])
    for mi, door in ((40, "failed"), (45, "unknown"), (50, "failed"), (55, "failed")):
        # a door that did not answer says nothing of the promise: it neither counts nor breaks the row
        assert not m.load()["opened"][0].get("released"), (mi, m.load()["opened"])
        world([up] + ([{"id": "pending-lost", "failed": "not-focused", "title": ""}] if door == "failed" else []))
        m.watch(WED(18, mi))
    assert m.load()["opened"][0].get("released"), m.load()["opened"]
    m.save({**st, "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude", "id": "local_gone"}]})
    world([up, {"id": "local_gone", "running": False, "turns": 1, "tokens": {"in": 0}, "title": ""}])
    m.watch(WED(19, 0))
    assert m.load()["opened"][0].get("released"), ("a session's own id read failed is let go at once", m.load()["opened"])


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


def test_a_session_set_by_hand_is_the_run_it_was_taken_in_and_not_the_next_runs():
    # 12-24 18:01: the session set at 04:39 for the 12-23 run was told the 12-24 run's slot 1.1 (DGO-4147)
    m.save({"on": True, "session": {"app": "bina-claude", "id": "local_x", "run": "", "how": "set",
                                     "since": WED(18, 25).isoformat()}})
    world([{"id": "local_x", "running": True, "title": "x"}])
    got = m.watch(WED(18, 30))
    assert got["session"] == "local_x" and m.load()["session"]["run"] == RUN, (got, m.load()["session"])
    world([{"id": "local_x", "running": True, "title": "x", "created_at": "2026-12-24T02:26:00Z"},
           # the run clock's manager as the Claude app named it, from its brief's first words (12-24 18:02)
           {"id": "local_run", "title": "The run 2026-12-24T18:00+02:00 → 2026-12-25T16:24+02:00 has opened",
            "running": True, "created_at": "2026-12-24T16:01:00Z"}])
    got = m.watch(THU(18, 30))
    told = [c for c in calls() if "send" in c]
    assert got["session"] == "local_run" and not [c for c in told if "local_x" in c], (got, told)
    assert not [c for c in calls() if "new" in c], "the run's own manager is taken, no second one opened"


# ── the screen's reading (DGO-4128): what the status tells beside the grades ───────────────────────────────────────────
THU = lambda h, mi=0: dt.datetime(2026, 12, 24, h, mi, tzinfo=TZ)
RUN = "2026-12-23T18:00"
A = {"app": "bina-claude", "id": "local_a", "run": RUN, "since": WED(18, 1).isoformat()}
slot_file = lambda t: notes() / m.run_now(t)["now"]["file"]
by_n = lambda st: {x["n"]: x for x in st["cells"]}


def put(f, text):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return f


def test_the_status_tells_each_slots_question_its_last_line_and_who_wrote_it():
    m.save({"on": True, "since": WED(12).isoformat(), "session": A})
    world([{"id": "local_a", "running": True, "title": "x"}])
    cells = put(notes() / "cells.md", "- 1.2 what was asked\n- 1.3 what the context says\n")
    # slot 1.2, worked: lines of work over its whole time, so the account has something to count
    f2 = put(slot_file(WED(18, 20)), "".join(f"- 18:{mi} DGO-4128 read the owner's words, line {mi}\n" for mi in range(15, 28, 2)))
    f3 = put(slot_file(WED(18, 30)), "- 18:29 opened\n- 18:31 read the item\n")
    assert m.watch(WED(18, 33))["ok"] is True
    assert m.load()["held"] == {RUN: {"1.3": "local_a", "1.2": "local_a"}}, m.load().get("held")
    st = m.status(WED(18, 34))
    assert "reading_failed" not in st, st.get("reading_failed")
    c = by_n(st)
    assert c["1.3"]["question"] == "what the context says" and c["1.3"]["written_at"] == "18:31", c["1.3"]
    assert c["1.3"]["session"] == "local_a" and c["1.2"]["session"] == "local_a", (c["1.2"], c["1.3"])
    assert c["1.2"]["question"] == "what was asked" and c["1.2"]["written_at"] == "18:27", c["1.2"]
    assert c["1.1"]["written_at"] == "" and "session" not in c["1.1"], c["1.1"]
    assert c["1.4"]["question"] == "" and "written_at" not in c["1.4"] and "session" not in c["1.4"], c["1.4"]
    now = st["now"]
    assert now["n"] == "1.3" and now["nudges"] == 0 and now["nudges_failed"] == 0, now
    assert now["checked_at"] == WED(18, 33).isoformat() and now["next_tick"] == WED(18, 38).isoformat(), now
    assert "silent_since" not in now and "replace_at" not in now and "guard_late" not in now, now   # a line 3 min ago
    # the account is the closed slots', counted from their own grades
    assert c["1.2"]["real"] > 0 and c["1.2"]["cover"] > 0, c["1.2"]
    assert st["account"] == {"closed": 2, "real": c["1.1"]["real"] + c["1.2"]["real"],
                             "cover_avg": round((c["1.1"]["cover"] + c["1.2"]["cover"]) / 2)}, st["account"]
    # the slot after it, nothing written since: the slot that ended keeps who wrote in it; the new one is the run's
    # session's, silent since that last line; nobody was told yet, so no hour of another session
    st = m.status(WED(18, 50))
    c = by_n(st)
    assert c["1.3"]["session"] == "local_a" and c["1.3"]["written_at"] == "18:31" and c["1.3"]["state"] != "now", c["1.3"]
    assert c["1.4"]["session"] == "local_a" and c["1.4"]["written_at"] == "", c["1.4"]
    assert st["now"]["silent_since"] == WED(18, 31).isoformat() and "replace_at" not in st["now"], st["now"]
    assert st["now"]["guard_late"] is True and "next_tick" not in st["now"], "a look 17 minutes old promises no next one"
    # another session takes the run: what local_a wrote stays its own
    m.save({**m.load(), "session": {**A, "id": "local_b", "since": WED(18, 51).isoformat()}})
    c = by_n(m.status(WED(18, 52)))
    assert c["1.3"]["session"] == "local_a" and c["1.4"]["session"] == "local_b", (c["1.3"], c["1.4"])
    # one set by hand (`session <app> <id>`: no run named) is the run's as the guard takes it; another run's is not
    m.save({**m.load(), "session": {"app": "bina-claude", "id": "local_c", "run": "", "how": "set"}})
    assert by_n(m.status(WED(18, 52)))["1.4"]["session"] == "local_c"
    m.save({**m.load(), "session": {**A, "id": "local_d", "run": "2026-12-22T18:00"}})
    assert "session" not in by_n(m.status(WED(18, 52)))["1.4"]
    for f in (cells, f2, f3):
        f.unlink()


def test_a_silent_slot_tells_the_hour_another_session_is_opened_and_the_guard_keeps_it():
    m.save({"on": True, "since": WED(12).isoformat(), "session": A})
    world([{"id": "local_a", "running": True, "title": "x"}], next_id="local_b")
    m.watch(WED(18, 30))
    m.watch(WED(18, 35))                              # told twice, nothing written
    now = m.status(WED(18, 37))["now"]
    assert now["nudges"] == 2 and now["nudges_failed"] == 0 and now["unheard"] == 2, now
    assert now["checked_at"] == WED(18, 35).isoformat() and now["next_tick"] == WED(18, 40).isoformat(), now
    assert now["silent_since"] == WED(18).isoformat(), "no line in the run yet: silent since it began"
    assert now["replace_at"] == WED(18, 45).isoformat(), now
    # …and the guard does what the status said: 18:40 tells a third time, 18:45 opens another
    m.watch(WED(18, 40))
    assert not [c for c in calls() if "new" in c], "18:40: told again, nobody opened"
    assert m.status(WED(18, 41))["now"]["replace_at"] == WED(18, 45).isoformat()
    got = m.watch(WED(18, 45))
    assert [c for c in calls() if "new" in c] and got["session"] == "local_b", got
    # a nudge the door did not deliver is counted apart; the run before's nudge of the same slot is not this run's
    told = [{"run": RUN, "slot": "1.3", "at": WED(18, 30).isoformat(), "ok": True},
            {"run": RUN, "slot": "1.3", "at": WED(18, 35).isoformat(), "ok": False},
            {"run": "2026-12-22T18:00", "slot": "1.3", "at": "2026-12-22T18:30:00+02:00", "ok": True}]
    base = {"on": True, "since": WED(18, 20).isoformat(), "nudges": told, "session": A,
            "last": {"at": WED(18, 35).isoformat(), "slot": "1.3"}}
    m.save({**base, "unheard": {"id": "local_a", "n": 2}})
    now = m.status(WED(18, 37))["now"]
    assert now["nudges"] == 1 and now["nudges_failed"] == 1, now
    assert now["silent_since"] == WED(18, 20).isoformat(), "switched on after the run began: silent since the switch"
    # …and a quiet that is younger than the guard's stale time is no silence yet: a run two minutes old with no line,
    # a switch turned on four minutes ago (the screen reads `silent_since` as «stalled»)
    m.save({**base, "since": WED(18, 33).isoformat()})
    assert "silent_since" not in m.status(WED(18, 37))["now"], "switched on 4 minutes ago: not silent"
    m.save({"on": True, "since": WED(12).isoformat(), "session": A})
    assert "silent_since" not in m.status(WED(18, 2))["now"], "a run two minutes old: not silent"
    assert m.status(WED(18, 7))["now"]["silent_since"] == WED(18).isoformat(), "…and seven minutes old with no line: silent since it began"
    # the hour goes by the guard's own count, which also counts a look that found its word still in the door's line
    m.save({**base, "nudges": [], "unheard": {"id": "local_a", "n": 2}})
    now = m.status(WED(18, 37))["now"]
    assert now["nudges"] == 0 and now["unheard"] == 2 and now["replace_at"] == WED(18, 45).isoformat(), now
    m.save({**base, "unheard": {"id": "local_other", "n": 2}})
    assert "replace_at" not in m.status(WED(18, 37))["now"], "a count kept for another session is not this one's"
    m.save({**base, "last": {"at": "2026-12-23T17:55:00+02:00", "slot": "10.10"}, "unheard": {"id": "local_a", "n": 2}})
    now = m.status(WED(18, 37))["now"]
    assert "checked_at" not in now and "replace_at" not in now, "a look of the run before is not a look at this one"
    # a guard whose look is overdue promises no hour: a stopped timer, a look held in a door
    m.save({**base, "unheard": {"id": "local_a", "n": 2}})
    now = m.status(WED(18, 42))["now"]
    assert now["guard_late"] is True and "next_tick" not in now and "replace_at" not in now, now
    # a start still in the door's line is a promise, not a session the screen can open
    m.save({**base, "session": {**A, "id": "pending-abc", "since": WED(18, 20).isoformat(), "queued": True}})
    assert "session" not in by_n(m.status(WED(18, 37)))["1.3"]


def test_a_line_before_and_after_midnight_is_read_on_its_own_day():
    m.save({"on": True, "since": WED(12).isoformat(), "session": A})
    late, early = slot_file(WED(23, 50)), slot_file(THU(0, 5))
    put(late, "- 23:58 closing the slot\n")
    st = m.status(THU(0, 10))
    assert by_n(st)[m.run_now(WED(23, 50))["now"]["n"]]["written_at"] == "23:58"
    assert st["now"]["silent_since"] == WED(23, 58).isoformat(), st["now"]
    put(early, "- 00:07 opened\n")
    st = m.status(THU(0, 10))
    assert st["now"]["written"] == "00:07" and "silent_since" not in st["now"], st["now"]
    late.unlink()
    early.unlink()


def test_who_wrote_in_a_slot_is_the_session_the_look_began_with():
    f3 = put(slot_file(WED(18, 30)), "- 18:35 read the item\n")
    # the session the look began with cannot work (its route refuses) and the run's manager is adopted on this very
    # look: the line the look found is not the adopted one's — nor on the look after it, which finds that same line
    # (a look reaches six minutes back, a tick is five); what it writes itself is its own
    m.save({"on": True, "session": A})
    world([{"id": "local_a", "title": "x", "running": False, "turns": 2, "tokens": {"input": 0, "output": 0}},
           {"id": "local_run", "title": "Run 2026-12-23 — manager", "running": True, "created_at": "2026-12-23T16:01:00Z"}])
    got = m.watch(WED(18, 36))
    assert got["session"] == "local_run" and got["ok"] is True, got
    assert "held" not in m.load(), m.load().get("held")
    got = m.watch(WED(18, 41))
    assert got["session"] == "local_run" and got["ok"] is True and "held" not in m.load(), (got, m.load().get("held"))
    f3.write_text("- 18:35 read the item\n- 18:42 wrote the answer\n")
    assert m.watch(WED(18, 42))["ok"] is True
    assert m.load()["held"] == {RUN: {"1.3": "local_run"}}, m.load().get("held")
    # a session set by hand after a line was written does not take the name kept for that line
    f3.write_text("- 18:34 read the item\n")
    m.save({"on": True, "held": {RUN: {"1.3": "local_a"}},
            "session": {"app": "bina-claude", "id": "local_x", "run": "", "how": "set", "since": WED(18, 35).isoformat()}})
    world([{"id": "local_x", "running": True, "title": "x"}])
    assert m.watch(WED(18, 36))["ok"] is True
    assert m.load()["held"] == {RUN: {"1.3": "local_a"}}, m.load().get("held")
    # a promise of the door's line that became a session is that session
    m.save({"on": True, "session": {**A, "id": "pending-p", "since": WED(18, 25).isoformat(), "queued": True}})
    world([{"id": "local_y", "title": "x", "running": True}])
    w = json.loads(WORLD.read_text())
    w["sessions"]["pending-p"] = w["sessions"]["local_y"]
    WORLD.write_text(json.dumps(w))
    got = m.watch(WED(18, 36))
    assert got["session"] == "local_y" and got["ok"] is True, got
    assert m.load()["held"] == {RUN: {"1.3": "local_y"}}, m.load().get("held")
    # one run's map: the run before's goes; a state whose map is no map costs the look nothing
    for bad in ({"2026-12-22T18:00": {"9.9": "local_old"}}, "not a map", {RUN: ["not a map"]}):
        m.save({"on": True, "session": A, "held": bad})
        world([{"id": "local_a", "running": True, "title": "x"}])
        assert m.watch(WED(18, 36))["ok"] is True
        assert m.load()["held"] == {RUN: {"1.3": "local_a"}} and m.load()["last"]["ok"] is True, m.load().get("held")
    f3.unlink()
    # the slot before: its only line came after its last look, and the look of the next slot's first minutes finds it;
    # a name already kept for it is not replaced
    f2 = put(slot_file(WED(18, 20)), "- 18:27 the last line\n")
    m.save({"on": True, "session": A})
    assert m.watch(WED(18, 30))["ok"] is True
    assert m.load()["held"] == {RUN: {"1.2": "local_a"}}, m.load().get("held")
    m.save({"on": True, "session": A, "held": {RUN: {"1.2": "local_z"}}})
    assert m.watch(WED(18, 30))["ok"] is True
    assert m.load()["held"] == {RUN: {"1.2": "local_z"}}, m.load().get("held")
    # …and a session that took the run after that slot ended, or after that line, wrote nothing in it
    for since in (WED(18, 29), WED(18, 28)):
        m.save({"on": True, "session": {**A, "since": since.isoformat()}})
        assert m.watch(WED(18, 30))["ok"] is True
        assert "held" not in m.load(), (since, m.load().get("held"))
    f2.unlink()


def test_live_on_with_no_slot_running_is_armed_and_off_is_not():
    # with its 24-hour line Live always has a slot; a state that says on while the clock has no such line has none
    m.turn_off(WED(12))
    m.save({"on": True, "at": "18:00"})
    st = m.status(WED(12, 30))
    assert "now" not in st and st["armed"] is True and st["starts_at"] > WED(12, 30).isoformat(), st
    m.save({"on": False})
    assert "armed" not in m.status(WED(12, 30))
    # no slot and a start already behind (a run's report hours): armed, and no hour is promised
    got = m.reading({"on": True}, {"key": "k", "cells": [], "now": None, "start": WED(10), "notes": TMP}, WED(12), [], {})
    assert got["armed"] is True and "starts_at" not in got, got
    m.turn_on(WED(12))
    st = m.status(WED(12, 30))
    assert st["now"]["n"] == "8.8" and "armed" not in st, "switched on mid-cycle: the slot running now, at once"


def test_a_fault_in_the_reading_never_costs_the_status():
    # a map damaged by hand costs the names only
    m.save({"on": True, "session": A, "held": "not a map", "unheard": {"id": "local_a", "n": 1},
            "last": {"at": WED(18, 30).isoformat(), "slot": "1.3"}})
    st = m.status(WED(18, 31))
    assert "reading_failed" not in st and st["now"]["replace_at"] == WED(18, 45).isoformat(), st["now"]
    m.save({"on": True, "session": A, "held": {RUN: {"1.1": 7}}})
    assert "reading_failed" not in m.status(WED(18, 31)) and "session" not in by_n(m.status(WED(18, 31)))["1.1"]
    # …and any other fault costs the reading, never the status
    real, m.reading = m.reading, lambda *a: 1 / 0
    try:
        st = m.status(WED(18, 30))
    finally:
        m.reading = real
    assert st["now"]["n"] == "1.3" and len(st["cells"]) == 100 and "ZeroDivisionError" in st["reading_failed"], st
    assert "account" not in st
    m.save({"on": True})


def test_retired_names_the_sessions_it_let_go_never_its_manager_nor_one_it_only_adopted():
    # DGO-4347: the Claude app's waker leaves these; 12-26 it woke 15 of a run switched off 33 hours before
    now = WED(18, 40)
    cur, old = m.run_now(now)["key"], "2026-12-22T18:00"
    st = {"on": True, "session": {"app": "bina-claude", "id": "local_mgr", "run": cur},   # adopted: no `from`
          "dropped": {cur: ["local_deaf"]},
          "opened": [{"run": cur, "slot": "1.1", "id": "pending-m", "released": "2026-12-23T18:10:00+02:00"},
                     {"run": cur, "slot": "1.2", "id": "local_late", "dropped_at": "2026-12-23T18:20:00+02:00"},
                     {"run": cur, "slot": "1.2", "id": "local_down", "released": "2026-12-23T18:25:00+02:00"},
                     {"run": cur, "slot": "1.3", "id": "pending-q"},
                     {"run": cur, "slot": "1.3", "failed": "exit 1"}],
          "ran": {"local_old": {"run": old, "at": "2026-12-22T19:00:00+02:00"},
                  "local_now": {"run": cur, "at": "2026-12-23T18:30:00+02:00"}},
          "let_go": {"local_gone": {"run": old, "slot": "9.9", "why": "told to stand down: another session is the "
                                    "run's manager", "at": "2026-12-23T03:00:00+02:00"}}}
    got = m.retired(st, now)
    # this run's own starts are kept: the manager's (released when it became the manager — the second reader) among
    # them, and one released alone says no more than that
    assert set(got) == {"local_deaf", "local_late", "local_old", "local_gone"}, got
    assert "which is over" in got["local_old"] and "stand down" in got["local_gone"], got
    assert m.kept(st) == ["local_mgr"] and m.kept({**st, "on": False}) == []
    assert "local_deaf" not in m.retired({**st, "session": {"app": "bina-claude", "id": "local_deaf", "run": cur}}, now)
    # off: the daily line is gone, so every run it opened for is over; never the Shabbat's own manager it only
    # adopted, nor one it opened for a Shabbat, which goes on without Live (the second reader)
    sat = dt.datetime(2026, 12, 26, 12, 0, tzinfo=TZ)
    shabbat = m.run_now(sat)
    assert shabbat["duty"] == "shabbat", shabbat["duty"]
    m.turn_off(now)
    st.update(on=False, off_since="2026-12-23T19:00:00+02:00", by="akadmin",
              session={"app": "bina-claude", "id": "local_shabbat", "how": "adopted", "run": cur})
    st["ran"]["local_sh_mgr"] = {"run": shabbat["key"], "at": "2026-12-26T11:00:00+02:00"}
    got = m.retired(st, now)
    assert set(got) == {"local_deaf", "local_late", "local_down", "local_old", "local_gone", "pending-m", "pending-q",
                        "local_now", "local_sh_mgr"}, got                 # a Wednesday: no Shabbat goes on
    assert all(v.endswith("switched off at 2026-12-23T19:00:00+02:00 by akadmin") for v in got.values()), got
    assert "local_sh_mgr" not in m.retired(st, sat) and "local_now" in m.retired(st, sat)
    assert m.retired({}, now) == {} and m.retired({"on": False}, now) == {}
    kept = {}                                         # remembered KEEP_DAYS, then gone
    m.remember(kept, "let_go", "local_x", WED(18), why="w")
    m.remember(kept, "let_go", "local_y", WED(18) + dt.timedelta(days=m.KEEP_DAYS, minutes=1), why="w")
    assert set(kept["let_go"]) == {"local_y"}, kept
    m.save(st)                                        # the verb the waker asks: one JSON line
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert m.main(["retired"]) == 0
    line = json.loads(out.getvalue().strip().splitlines()[-1])
    assert line["live"] is False and line["kept"] == [] and set(line["retired"]) >= set(got) - {"local_sh_mgr"}, line
    live_file = Path(os.environ["DGO_LIVE_FILE"])     # an answer of «none» would wake them all: an error instead
    live_file.write_text("{not json", encoding="utf-8")
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        assert m.main(["retired"]) == 2
    assert "cannot be read" in err.getvalue(), err.getvalue()
    m.turn_on(WED(12))
    m.save({"on": True})


def test_the_guard_remembers_what_it_opened_and_let_go_past_its_short_lists():
    # the three-nudges replacement: local_a dropped, local_b opened — `opened` keeps 40 and `dropped` one run, too
    # short for a week's reset; the records say it after both are gone (DGO-4347, the second reader)
    m.save({"on": True, "unheard": {"id": "local_a", "n": 3}, "opened": [{"run": "2026-12-23T18:00", "via": "bina-claude"}],
            "session": {"app": "bina-claude", "id": "local_a", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "local_a", "running": True, "title": "x"}], next_id="local_b")
    assert m.watch(WED(18, 40))["session"] == "local_b"
    st = m.load()
    assert st["let_go"]["local_a"]["why"] == "replaced for never hearing its slot", st.get("let_go")
    assert st["ran"]["local_b"]["run"] == "2026-12-23T18:00", st.get("ran")
    got = m.retired(st, WED(18, 41))
    assert "local_a" in got and "local_b" not in got, got     # the new manager is kept
    st["opened"], st["dropped"] = [], {}
    assert "local_a" in m.retired(st, WED(18, 41))
    # the next run's first drop replaces `dropped`, and `opened` keeps 40: what leaves either is still remembered
    m.save({"on": True, "unheard": {"id": "local_c", "n": 3}, "dropped": {"2026-12-22T18:00": ["local_z"]},
            "opened": [{"run": "2026-12-22T18:00", "id": f"local_o{i}", "via": "bina-claude"} for i in range(40)],
            "session": {"app": "bina-claude", "id": "local_c", "run": "2026-12-23T18:00", "since": WED(18, 1).isoformat()}})
    world([{"id": "local_c", "running": True, "title": "x"}], next_id="local_d")
    m.watch(WED(18, 45))
    st = m.load()
    assert list(st["dropped"]) == ["2026-12-23T18:00"] and st["let_go"]["local_z"]["run"] == "2026-12-22T18:00", st
    assert st["ran"]["local_o0"]["run"] == "2026-12-22T18:00" and len(st["opened"]) == 40, st.get("ran")
    assert {"local_z", "local_o0", "local_c"} <= set(m.retired(st, WED(18, 46))), m.retired(st, WED(18, 46))
    m.save({"on": True})


RUN = "2026-12-23T18:00"
CODE = {"engine": "claude", "app": "claude-code", "model": "claude-opus-5-6", "effort": "xhigh"}
FLASH = {"engine": "azaria", "provider": "deepseek", "model": "deepseek-flash", "effort": "high"}


def face(f, **more):
    w = json.loads(WORLD.read_text(encoding="utf-8"))
    WORLD.write_text(json.dumps({**w, "face": f, **more}), encoding="utf-8")


def test_live_opens_on_the_model_chosen_in_the_settings():
    for f, want in ((CODE, ["--app", "claude-code", "--lane", "owner", "--model", "anthropic/claude-opus-5-6@xhigh"]),
                    (FLASH, ["--engine", "azaria", "--model", "deepseek/deepseek-flash@high"]),
                    ({"engine": "claude", "app": "bina-claude", "follow": True}, ["--app", "bina-claude", "--lane", "owner"])):
        m.save({"on": True})
        world()
        face(f)
        got = m.watch(WED(18, 30))
        new = [c for c in calls() if "new" in c]
        assert len(new) == 1 and all(x in new[0] for x in want), (want, new)
        assert ("--app" in new[0]) == ("--app" in want) and ("--model" in new[0]) == ("--model" in want), new
        assert "not on the model" not in got["did"], got
        assert m.load()["choice"] == {k: v for k, v in f.items() if k != "follow"}


def test_a_door_that_does_not_open_gives_way_and_it_is_said():
    m.save({"on": True})
    world(new_fails=True)
    face(CODE)
    m.watch(WED(18, 30))
    world(next_id="local_fb")
    face(CODE)
    got = m.watch(WED(18, 35))
    new = [c for c in calls() if "new" in c]
    assert "bina-claude" in new[-1] and "--model" not in new[-1], new
    assert "not on the model chosen for Live (claude-code anthropic/claude-opus-5-6@xhigh)" in got["did"], got
    # it worked there: the next one needed is tried on the chosen door again, not on the next in turn
    st = m.load()
    st["opened"][-1]["worked"] = True
    assert m.next_door(st, {"key": RUN}, CODE) == "claude-code"


def test_a_choice_changed_while_live_runs_moves_it():
    ses = {"app": "claude-code", "id": "local_a", "run": RUN, "since": WED(18, 1).isoformat(), "pick": m.key_of(CODE)}
    m.save({"on": True, "session": ses})
    world([{"id": "local_a", "running": True, "title": "x", "app": "claude-code"}], next_id="session-n")
    face(CODE)
    m.watch(WED(18, 30))
    assert not [c for c in calls() if "model" in c or "new" in c], "nothing was changed: nothing moves"
    # the same door: the session itself goes over; one that could not is asked again on the next tick
    face({**CODE, "model": "claude-sonnet-5-6"}, set_fails=True)
    m.watch(WED(18, 35))
    assert m.load()["session"]["pick"] == m.key_of(CODE)
    face({**CODE, "model": "claude-sonnet-5-6"}, set_fails=False)
    m.watch(WED(18, 40))
    sets = [c for c in calls() if "model" in c]
    assert sets[-1] == ["azaria", "--app", "claude-code", "model", "local_a", "--set", "anthropic/claude-sonnet-5-6@xhigh"], sets
    assert m.load()["session"]["id"] == "local_a" and not [c for c in calls() if "new" in c]
    # another door: the slot goes on in a new session there, and the one before is let go and told to stand down
    face(FLASH)
    got = m.watch(WED(18, 45))
    st = m.load()
    assert st["session"]["id"] == "session-n" and st["session"]["app"] == "office", st["session"]
    assert "model was changed to office deepseek/deepseek-flash@high" in got["did"], got
    assert "model was changed" in st["let_go"]["local_a"]["why"] and [c for c in calls() if "send" in c and "local_a" in c], calls()
    m.save({"on": True})


def test_a_move_whose_open_was_called_failed_and_began_is_taken_not_opened_twice():
    m.save({"on": True, "session": {"app": "claude-code", "id": "local_a", "run": RUN, "since": WED(18, 1).isoformat(), "pick": m.key_of(CODE)}})
    old = {"id": "local_a", "running": True, "title": "x", "app": "claude-code"}
    world([old], new_fails=True)
    face(FLASH)
    m.watch(WED(18, 30))
    world([old, {"id": "session-late", "running": True, "title": "עזריה לייב 2026-12-23 — 1.3", "app": "office", "created_at": "2026-12-23T16:31:00Z"}])
    face(FLASH)
    m.watch(WED(18, 35))
    st = m.load()
    assert st["session"]["id"] == "session-late" and not [c for c in calls() if "new" in c], (st["session"], calls())
    assert "local_a" in st["let_go"] and [c for c in calls() if "send" in c and "local_a" in c], calls()
    # a door whose catalog was not read names no model: the last choice stays, and nothing moves
    face({"engine": "azaria", "follow": True})
    m.watch(WED(18, 40))
    assert m.load()["choice"] == FLASH and m.load()["session"]["id"] == "session-late"
    m.save({"on": True})


def test_session_release_lets_go_of_the_finished_manager_and_only_of_the_id_it_names():
    # 12-27 18:03: the 12-26 manager wrote its report and stayed Live's session for the next run (DGO-4448)
    held = {"app": "bina-claude", "id": "local_old", "run": RUN, "how": "set", "since": WED(18, 1).isoformat()}
    m.save({"on": True, "session": held})
    got = m.release_session("local_other", WED(18, 20))
    assert got["released"] is False and m.load()["session"]["id"] == "local_old", "never a successor's id"
    got = m.release_session("local_old", WED(18, 20))
    assert got["released"] is True and got["was"]["id"] == "local_old" and "session" not in m.load(), got
    assert m.release_session("", WED(18, 20)) == {"released": False, "session": {}}, "nothing held: nothing released"
    m.save({"on": True, "session": held})
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert m.main(["session", "release"]) == 0
    assert json.loads(out.getvalue())["released"] is True and "session" not in m.load(), out.getvalue()
    # the run's own manager, still titled for this run and listed by its door, is not adopted back at the next tick
    m.save({"on": True, "session": held})
    assert m.release_session("local_old", WED(18, 20))["released"] is True
    world([{"id": "local_old", "title": "Run 2026-12-23 — manager", "running": True, "created_at": "2026-12-23T16:01:00Z"}])
    m.watch(WED(18, 30))
    assert [c for c in calls() if "new" in c] and not [c for c in calls() if "local_old" in c and "send" in c], calls()
    assert m.load()["session"]["id"] != "local_old", m.load()["session"]
    m.save({"on": True})


def test_a_door_that_does_not_say_leaves_the_last_choice():
    m.save({"on": True, "choice": CODE})
    world()
    m.watch(WED(18, 30))
    assert "claude-code" in [c for c in calls() if "new" in c][-1], calls()
    m.save({"on": True})


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("ok")
