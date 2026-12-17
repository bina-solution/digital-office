"""test_tasks_delta.py — `tasks list` reads only what changed between whole reads (DGO-3095), against a FAKE Plane.

    python3 apps/project-pln/test_tasks_delta.py

Plane builds the whole project for every page of `issues/` it serves, and DGO is ~N items: a whole `list` was 16
pages of 8–15 s on the loaded HP, past the CLI's READ_DEADLINE. The fake here sits under the REAL pager
(`Plane.page`): it pages by cursor, honours `order_by=-updated_at`, and counts every request, so these check
- a first `list` reads every page, and a second reads one page (ordered by `-updated_at`) with the same rows;
- an item changed since shows at once, and more changes than a page reads on until the older ones;
- `--whole`, a dropped cache file (what the other tests do) and TASKS_DELTA=0 read whole;
- an item deleted stays listed until the next whole read (the rule written in tasks.py), then is gone;
- a whole read that is due is done when it fits; a call that has its answer gives it a slice (WALK_SLICE) and the
  next call goes on from the cursor; one that gives up keeps the answer (and, in a list of every project, the other
  projects: `DOWN` is cleared), and the next call goes on; one that would not fit is not begun;
- the first `list` that gives up keeps the pages it read; one walker at a time (the lease); an item a whole read
  did not see is asked by itself (kept when Plane still has it), and past VERIFY_MAX only a bulk removal takes the
  rest; the mark moves to the newest item read;
- two `list`s at once keep the newer whole read and every change; the list of every project reads the same way;
- writers of the shared cache at once keep every key.
On the code before it, the second `list` reads every page again: those checks fail.
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ.update(TASKS_CACHE=os.path.join(TMP, "cache.json"), PLANE_API_URL="http://127.0.0.1",
                  PLANE_LOCAL_API_TOKEN="fake", PLANE_WORKSPACE="bina", PLANE_PER_PAGE="3")
os.environ.pop("TASKS_DELTA", None)
os.environ.pop("TASKS_ITEMS_DIR", None)
SPEC = importlib.util.spec_from_file_location("tasks_delta_mod", os.path.join(HERE, "tasks.py"))
t = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(t)

T0 = 1_765_000_000.0          # a fixed «now» for the items' updated_at


def iso(s: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(s)) + ".000000Z"


class Store:
    def __init__(self, n=7):
        # item k was made k hours after T0 and last saved then too (hours: far apart, past DELTA_SLACK)
        self.items = {f"i{k}": {"id": f"i{k}", "sequence_id": k, "name": f"item {k}", "state": "s_back",
                                "label_ids": [], "assignees": [], "priority": "none",
                                "created_at": iso(T0 + 3600 * k), "updated_at": iso(T0 + 3600 * k),
                                "description_html": "<p>" + "x" * 50 + "</p>"} for k in range(1, n + 1)}
        self.asked = []                                    # every request's path, in order
        self.saves = 0
        self.die_whole = False                             # a whole read gives up on its second page
        self.on_changes = []                               # run at the next reads of what changed
        self.clock = None                                  # a Clock: every request takes its `step` seconds
        self.hidden = set()                                # alive, but no page shows them (a page skipped them)
        self.items_asked = []                              # the items asked one by one

    def save(self, iid, **kw):
        self.saves += 1
        self.items[iid].update(kw)
        self.items[iid]["updated_at"] = iso(T0 + 86400 + 60 * self.saves)   # «now», later than every save before


class Clock:
    """A stand-in for tasks.py's `time`: monotonic() is this clock (moved by the fake Plane), the rest is real."""
    def __init__(self, step: float):
        self.now, self.step = 1000.0, step

    def monotonic(self) -> float:
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


S = Store()


def fake_call(self, method, path, body=None, timeout=None):
    if t.DOWN:                                                 # http() answers -1 at once, and call() exits
        raise SystemExit(f"[project-pln] {method} {path} → HTTP -1: Plane is not answering ({t.DOWN})")
    S.asked.append(path)
    if S.clock:
        S.clock.now += S.clock.step
    if path.startswith("/projects/?") or path == "/projects/":
        return [{"id": "p1", "identifier": "DGO", "name": "DGO"}, {"id": "p2", "identifier": "OTH", "name": "o"}]
    if "/states/" in path:
        return [{"id": "s_back", "group": "backlog", "name": "מלאי"},
                {"id": "s_go", "group": "started", "name": "בעבודה"}]
    if "/labels/" in path or "/modules/" in path:
        return []
    if "/issues/" in path:
        if "/projects/p2/" in path:
            return {"results": [], "next_page_results": False, "next_cursor": None}
        if "order_by=-updated_at" in path and S.on_changes:
            S.on_changes.pop(0)()                              # another `list`, in another process, meanwhile
        if S.die_whole and "order_by" not in path and "cursor=" in path:
            # what http() + READ.expired() do with a page that runs into the ceiling: Plane marked as not answering
            # for the rest of this process, and the read given up
            t.DOWN = "TimeoutError: The read operation timed out"
            raise SystemExit("[project-pln] gave up after 120s (PLANE_READ_DEADLINE=120): DGO items")
        order = "updated_at" if "order_by=-updated_at" in path else "created_at"
        rows = sorted([it for it in S.items.values() if it["id"] not in S.hidden], key=lambda it: it[order],
                      reverse=True)
        per = int(path.split("per_page=")[1].split("&")[0])
        at = int(path.split("cursor=")[1].split("&")[0]) if "cursor=" in path else 0
        return {"results": [dict(r) for r in rows[at:at + per]], "next_page_results": at + per < len(rows),
                "next_cursor": str(at + per)}
    return []


t.Plane.call = fake_call
ITEMS_DIR = getattr(t, "ITEMS_DIR", os.environ["TASKS_CACHE"] + ".items")   # the code before it has none
def fake_http(method, url, body=None, headers=None, tries=6, timeout=None):
    """One item, asked by itself: Plane answers it while it is there (a page may have skipped it), else 404."""
    iid = url.rstrip("/").rsplit("/", 1)[-1]
    S.items_asked.append(iid)
    if "/issues/" in url and iid in S.items:
        return dict(S.items[iid]), 200
    return {"error": "Issue does not exist"}, 404


t.http = fake_http
LISTS = ("list", "--project", "DGO", "--json", "--no-modules")


def pages(since: int) -> list:
    return [a for a in S.asked[since:] if "/issues/" in a and "/projects/p1/" in a]


def run(*argv):
    t._ISSUES.clear()
    since = len(S.asked)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = t.main(list(argv))
        except SystemExit as e:
            code = e.code
    out = buf.getvalue()
    rows = json.loads(out[out.index("{"):out.rindex("}") + 1])["tasks"] if "{" in out else []
    return code, rows, pages(since)


def drop_cache():
    with contextlib.suppress(OSError):
        os.remove(os.environ["TASKS_CACHE"])


def kept() -> dict:
    with open(os.path.join(ITEMS_DIR, "p1.json")) as f:
        return json.load(f)


def keep(held: dict) -> None:
    with open(os.path.join(ITEMS_DIR, "p1.json"), "w") as f:
        json.dump(held, f)


class Delta(unittest.TestCase):
    def setUp(self):
        global S
        S = Store()
        drop_cache()
        shutil.rmtree(ITEMS_DIR, ignore_errors=True)
        t.DELTA = True
        t.DOWN = ""
        t.READ.__init__()                                      # unarmed, as every new CLI process starts
        self.ttl = getattr(t, "WHOLE_TTL", None)

    def tearDown(self):
        if self.ttl is not None:
            t.WHOLE_TTL = self.ttl
        t.time = time

    def test_a_second_list_reads_one_page_with_the_same_rows(self):
        code, first, asked = run(*LISTS)
        self.assertEqual(code, 0)
        self.assertEqual(len(first), 7)
        self.assertEqual(len(asked), 3, asked)                            # 7 items, pages of 3: whole
        code, again, asked = run(*LISTS)
        self.assertEqual(len(asked), 1, f"one page, not the whole project again: {asked}")
        self.assertIn("order_by=-updated_at", asked[0])
        self.assertEqual(again, first)

    def test_a_change_shows_at_once(self):
        run(*LISTS)
        S.save("i2", state="s_go", name="item 2, started")
        code, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 1, asked)
        two = next(r for r in rows if r["ref"] == "DGO-2")
        self.assertEqual((two["group"], two["name"]), ("started", "item 2, started"))
        self.assertEqual(len(rows), 7)

    def test_more_changes_than_a_page_read_on_until_the_older_ones(self):
        run(*LISTS)
        for k in (1, 2, 3, 4):
            S.save(f"i{k}", name=f"item {k} renamed")
        code, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 2, f"4 changes, pages of 3: two pages, not three: {asked}")
        self.assertEqual(sorted(r["name"] for r in rows if "renamed" in r["name"]),
                         [f"item {k} renamed" for k in (1, 2, 3, 4)])

    def test_whole_a_dropped_cache_file_and_the_switch_read_everything(self):
        run(*LISTS)
        _, _, asked = run(*LISTS, "--whole")
        self.assertEqual(len(asked), 3, f"--whole: {asked}")
        self.assertNotIn("order_by", asked[0])
        drop_cache()                                                      # what every other test of the CLI does
        _, _, asked = run(*LISTS)
        self.assertEqual(len(asked), 3, f"a dropped cache file: {asked}")
        t.DELTA = False
        _, _, asked = run(*LISTS)
        _, _, asked2 = run(*LISTS)
        self.assertEqual((len(asked), len(asked2)), (3, 3), "TASKS_DELTA=0: whole every time")

    def test_a_deleted_item_waits_for_the_next_whole_read(self):
        run(*LISTS)
        del S.items["i5"]
        _, rows, _ = run(*LISTS)
        self.assertIn("DGO-5", [r["ref"] for r in rows], "between whole reads a deletion does not show (the rule)")
        _, rows, _ = run(*LISTS, "--whole")
        self.assertNotIn("DGO-5", [r["ref"] for r in rows])

    def test_a_due_whole_read_that_fits_is_done(self):
        run(*LISTS)
        del S.items["i5"]
        t.WHOLE_TTL = 0                                                   # due at once
        _, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 3, f"the changes (1 page), then the whole read (6 items: 2): {asked}")
        self.assertIn("order_by=-updated_at", asked[0])
        self.assertFalse([a for a in asked[1:] if "order_by" in a], asked)
        self.assertNotIn("DGO-5", [r["ref"] for r in rows])

    def test_a_due_whole_read_that_gives_up_keeps_the_answer_and_the_next_call_goes_on(self):
        run(*LISTS)
        S.save("i3", name="item 3 renamed")
        t.WHOLE_TTL = 0
        S.die_whole = True
        code, rows, asked = run(*LISTS)
        self.assertEqual(code, 0, "a whole read that gave up does not cost the list its answer")
        self.assertEqual(len(rows), 7)
        self.assertIn("item 3 renamed", [r["name"] for r in rows])
        self.assertEqual(len(asked), 3, f"changes (1), whole page 1 (1), page 2 gave up (1): {asked}")
        S.die_whole, t.WHOLE_TTL = False, 3600
        del S.items["i1"]
        _, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 2, f"changes (1), the whole read's page 2 (6 items now: the last): {asked}")
        self.assertIn("cursor=3", asked[1], "it goes on from where it stopped, not from page 1")
        self.assertNotIn("DGO-1", [r["ref"] for r in rows], "and when it ends, what it did not see and is gone, goes")
        self.assertIn("item 3 renamed", [r["name"] for r in rows])

    def test_a_due_whole_read_that_would_not_fit_is_not_begun(self):
        run(*LISTS)
        held = kept()
        held["page_secs"] = t.READ_DEADLINE                               # a page of it takes the whole ceiling
        keep(held)
        t.WHOLE_TTL = 0
        _, rows, asked = run(*LISTS)
        self.assertEqual((len(rows), len(asked)), (7, 1), f"the changes only: {asked}")

    def test_at_the_hps_page_times_a_due_whole_read_moves_a_page_a_call(self):
        S.clock = t.time = Clock(step=15)                      # every request takes 15 s, as on the loaded HP
        run(*LISTS)                                            # the first: the whole read, 3 pages of 15 s
        t.WHOLE_TTL = 0
        _, rows, asked = run(*LISTS)
        # the changes 15 s; the first page of the whole read whenever the ceiling has room (120 − 15 ≥ 2.5 × 15);
        # a second only within WALK_SLICE of the read's start: 15 + 1.5 × 15 > 30, so not
        self.assertEqual((len(rows), len(asked)), (7, 2), f"the changes, and one page of the whole read: {asked}")
        _, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 2, asked)
        self.assertIn("cursor=3", asked[1], "the next call goes on from where the last stopped")
        _, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 2, f"the changes, and the last page: {asked}")
        self.assertIn("cursor=6", asked[1])
        self.assertEqual(len(rows), 7)

    def test_a_change_read_while_the_whole_read_goes_on_is_kept_when_it_ends(self):
        S.clock = t.time = Clock(step=15)
        run(*LISTS)
        t.WHOLE_TTL = 0
        run(*LISTS)                                            # the whole read's page 1: i7, i6, i5 as they are
        S.save("i7", name="item 7 renamed")
        _, rows, _ = run(*LISTS)                               # the change, and page 2
        _, rows, asked = run(*LISTS)                           # page 3: the whole read ends
        self.assertEqual(len(asked), 2, asked)
        self.assertIn("item 7 renamed", [r["name"] for r in rows], "the newer copy of i7 is kept, not the read's")
        _, rows, _ = run(*LISTS)
        self.assertIn("item 7 renamed", [r["name"] for r in rows])

    def test_a_caller_in_a_hurry_reads_only_what_changed(self):
        S.clock = t.time = Clock(step=15)
        run(*LISTS)
        t.WHOLE_TTL = 0
        t.READ_DEADLINE = 20                                   # what the Stop hook gives (PLANE_READ_DEADLINE)
        try:
            _, rows, asked = run(*LISTS)
        finally:
            t.READ_DEADLINE = 120
        self.assertEqual((len(rows), len(asked)), (7, 1), f"its whole read waits for a caller with time: {asked}")

    def test_one_walker_at_a_time(self):
        run(*LISTS)
        t.WHOLE_TTL = 0
        lease = os.path.join(ITEMS_DIR, "p1.lease")

        def another_list_walks():
            with open(lease, "w") as f:
                json.dump({"by": "another process", "until": time.time() + 100}, f)
        S.on_changes = [another_list_walks]
        _, rows, asked = run(*LISTS)
        self.assertEqual((len(rows), len(asked)), (7, 1), f"its walk is not read twice: {asked}")
        with open(lease, "w") as f:
            json.dump({"by": "another process", "until": time.time() - 1}, f)   # it died: the lease lapses
        _, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 4, f"the changes, and the whole read: {asked}")
        with open(lease) as f:
            self.assertEqual(json.load(f)["until"], 0, "given back when the call ends")

    def test_an_item_a_whole_read_did_not_see_is_asked_by_itself(self):
        run(*LISTS)
        S.hidden = {"i4"}                                      # a page skipped it: it is still there
        del S.items["i5"]                                      # it is gone
        t.WHOLE_TTL = 0
        _, rows, asked = run(*LISTS)
        refs = [r["ref"] for r in rows]
        self.assertIn("DGO-4", refs, "an item a page skipped is kept")
        self.assertNotIn("DGO-5", refs, "an item Plane no longer has is gone")
        self.assertEqual(sorted(S.items_asked), ["i4", "i5"])

    def test_past_verify_max_the_rest_are_kept_for_the_next_whole_read(self):
        run(*LISTS)
        t.VERIFY_MAX = 1
        try:
            del S.items["i6"], S.items["i7"]                   # removed together, as an archive does
            t.WHOLE_TTL = 0
            _, rows, _ = run(*LISTS)
            self.assertEqual((len(rows), len(S.items_asked)), (6, 1), "one asked and gone; the other kept as it was")
            _, rows, _ = run(*LISTS)
            self.assertEqual((len(rows), len(S.items_asked)), (5, 2), "the next whole read asks the other")
        finally:
            t.VERIFY_MAX = 25

    def test_an_item_changed_since_the_whole_read_began_is_not_asked(self):
        run(*LISTS)
        S.hidden = {"i4"}
        S.items["i4"]["updated_at"] = iso(time.time())         # changed just now: Plane has it
        held = kept()
        held["items"]["i4"]["updated_at"] = S.items["i4"]["updated_at"]
        keep(held)
        t.WHOLE_TTL = 0
        _, rows, _ = run(*LISTS)
        self.assertIn("DGO-4", [r["ref"] for r in rows])
        self.assertEqual(S.items_asked, [], "nothing to ask")

    def test_the_mark_moves_to_the_newest_item_read(self):
        run(*LISTS)
        held = kept()
        held["mark"] -= 7200                                   # as after a whole read that began long ago
        keep(held)
        _, _, asked = run(*LISTS)
        self.assertEqual(len(asked), 2, asked)
        _, _, asked = run(*LISTS)
        self.assertEqual(len(asked), 1, f"the mark moved: not everything since then again: {asked}")

    def test_every_project_list_answers_when_a_due_whole_read_gives_up(self):
        run("list", "--json", "--no-modules")
        t.WHOLE_TTL = 0
        S.die_whole = True                                     # DGO's whole read runs into the ceiling …
        code, rows, asked = run("list", "--json", "--no-modules")
        self.assertEqual((code, len(rows)), (0, 7), "… and the other project is still asked (`DOWN` was its timeout)")

    def test_a_first_list_that_gives_up_goes_on_from_where_it_stopped(self):
        S.die_whole = True
        code, rows, asked = run(*LISTS)
        self.assertNotEqual(code, 0, "nothing kept: no answer without the whole read (as before)")
        self.assertEqual(len(asked), 2, asked)
        S.die_whole, t.DOWN = False, ""                        # the next call is a new process
        code, rows, asked = run(*LISTS)
        self.assertEqual((code, len(rows)), (0, 7))
        self.assertEqual(len(asked), 3, f"pages 2 and 3, then what changed since it began: {asked}")
        self.assertIn("cursor=3", asked[0], "page 1 is not read again")

    def test_two_lists_at_once_keep_the_newer_whole_read_and_every_change(self):
        run(*LISTS)
        S.save("i2", name="item 2 renamed")

        def another_list_ends_a_whole_read():                  # it saw i6 deleted; this call loaded i6 before that
            held = kept()
            held["whole_at"] += 10
            del held["items"]["i6"]
            keep(held)
            del S.items["i6"]
        S.on_changes = [another_list_ends_a_whole_read]
        run(*LISTS)
        _, rows, asked = run(*LISTS)
        self.assertEqual(len(asked), 1, f"no whole read for a write that crossed another: {asked}")
        self.assertNotIn("DGO-6", [r["ref"] for r in rows], "the newer whole read is kept")
        self.assertIn("item 2 renamed", [r["name"] for r in rows], "with the change this call read")

    def test_the_list_of_every_project_reads_the_same_way(self):
        code, first, asked = run("list", "--json", "--no-modules")
        self.assertEqual((code, len(first), len(asked)), (0, 7, 3), asked)
        code, again, asked = run("list", "--json", "--no-modules")
        self.assertEqual((len(again), len(asked)), (7, 1), asked)

    def test_kept_items_hold_only_what_list_reads(self):
        run(*LISTS)
        one = kept()["items"]["i3"]
        self.assertNotIn("description_html", one)
        self.assertEqual(one["updated_at"], iso(T0 + 3 * 3600))
        code, _, asked = run("list", "--project", "DGO")                   # the text list reads the same kept items
        self.assertEqual((code, len(asked)), (0, 1), asked)

    def test_writers_of_the_shared_cache_at_once_keep_every_key(self):
        def write(n):
            for i in range(25):
                t.cache_put(f"k{n}", {"i": i})
        ws = [threading.Thread(target=write, args=(n,)) for n in range(8)]
        for w in ws:
            w.start()
        for w in ws:
            w.join()
        with open(os.environ["TASKS_CACHE"]) as f:
            data = json.load(f)
        self.assertEqual(sorted(k for k in data if k.startswith("k")), [f"k{n}" for n in range(8)])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
