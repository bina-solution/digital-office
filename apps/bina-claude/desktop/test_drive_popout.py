#!/usr/bin/env python3
"""test_drive_popout — a session's own window (DGO-3303).

The app's «Open in» → «New window» gives a session a window of its own; the drive keeps it on record by session (its X
id) and sends into it strictly through the tree: that window activated, the composer focused and read by name in the
ACTIVE window (checked by the tree to be a pop-out titled as the session), the text pasted and read back, «Send»
pressed by name — never a click by measure onto a window that is not the main one. Checked with fake windows, a fake
tree and fake keys.
    python3 apps/bina-claude/desktop/test_drive_popout.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
os.environ.pop("DISPLAY", None)     # no app of the machine this runs on is looked at or pressed (find_page_stat, in_front)
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
NAMES = ("app_windows", "tree", "run", "press", "clip_get", "clip_set", "records", "transcript", "status", "size",
         "said", "not_idle", "delivered_link", "hand_free", "time", "APP_POPOUTS")
ORIGINAL = {k: getattr(drive, k) for k in NAMES}
SID, XID, TEXT = "local_s", "9001", "DGO-3303 — ענה רק: ok"
FP = "/org/a11y/atspi/accessible/8324"            # its frame's own path on the bus (as measured, 2026-12-15)
MAIN = {"path": "/org/a11y/atspi/accessible/1", "title": "Claude", "pop": False}
OTHER = {"path": "/org/a11y/atspi/accessible/172", "title": "Ready", "pop": True}   # another session's «Ready» window
OURS = {"path": FP, "title": "Ready", "pop": True}


def restore():
    for k, v in ORIGINAL.items():
        setattr(drive, k, v)
    drive._tree = False
    drive._win = drive._frame = drive._title = None
    drive.typed = drive.pressed = False
    drive._restore = None


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class Clock:
    def sleep(self, s):
        pass

    def monotonic(self):
        return 0.0

    def time(self):
        return 1.0


class FakeTree:
    """The tree of a pop-out: `why` refuses with that reason; `box` is the composer's text; a paste puts the clipboard in."""

    def __init__(self, box="", why=None, arrives=True, frames=((MAIN,),)):
        self.box, self.why, self.arrives, self.asked, self.pressed = box, why, arrives, [], []
        self.frames = [list(f) for f in frames]   # what `frames` reads, one list per question; the last one stays

    def ask(self, op, **kw):                      # behind the drive's own tree(), which adds the window's scope
        return self(op, **kw)

    def __call__(self, op, **kw):
        self.asked.append((op, kw.get("frame"), kw.get("title")))
        if op == "frames":                        # the app's windows by their own paths (only the main one, by default)
            got = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
            return {"ok": True, "frames": got}
        if self.why:
            return {"ok": False, "why": self.why}
        if op == "wait":
            return {"ok": drive.words(self.box) == drive.words(kw.get("text")), "text": self.box}
        if op == "press":
            if kw.get("text") is not None and drive.words(self.box) != drive.words(kw["text"]):
                return {"ok": False, "why": "text"}       # as the tree refuses a box that is not the message
            self.pressed.append(kw.get("name"))
            return {"ok": True, "pressed": kw.get("name")}
        if op == "open_window":
            return {"ok": True}
        if op == "close_window":
            return {"ok": True}
        return {"ok": True, "focused": True, "text": self.box, "page_ok": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.keys, self.runs, self.clip, self.hand = [], [], b"his", []
        drive.POPOUTS = os.path.join(tempfile.mkdtemp(), "popouts.json")
        drive.APP_POPOUTS = os.path.join(tempfile.mkdtemp(), "session-popouts.json")   # none: never the real one
        drive.LEFT = os.path.join(tempfile.mkdtemp(), "left")
        drive.time = Clock()
        drive.records = lambda: {SID: {"title": "Ready", "cliSessionId": "c"}}
        drive.app_windows = lambda: [("1", "Claude"), (XID, "Ready")]
        drive.run = lambda *a, **k: self.runs.append(a)
        drive.press = lambda *keys, settle=0.3: self.keys.append((drive._win, keys))
        drive.clip_get = lambda: self.clip
        drive.clip_set = lambda b: setattr(self, "clip", b)
        drive.transcript = lambda rec: None
        drive.size = lambda p: 0
        drive.status = lambda sid: ("idle", None)
        drive.said = lambda *a: True
        drive.not_idle = lambda *a, **k: None
        drive.hand_free = lambda: self.hand.append(True)
        drive._tree = True

    def tearDown(self):
        restore()

    def on_record(self, frame=FP, before=None):
        drive.popouts_keep({SID: {"xid": XID, "at": 1, **({"frame": frame} if frame else {}),
                                  **({"titled_before": before} if before is not None else {})}})


class Record(Base):
    def test_kept_while_its_window_is_on_the_display_titled_as_its_session(self):
        self.on_record()
        self.assertEqual(drive.popout_of(SID, {"title": "Ready"}), XID)

    def test_a_window_gone_is_forgotten(self):
        self.on_record()
        drive.app_windows = lambda: [("1", "Claude")]
        self.assertIsNone(drive.popout_of(SID, {"title": "Ready"}))
        self.assertEqual(drive.popouts(), {})

    def test_a_window_retitled_in_passing_is_not_used_but_kept_on_record(self):
        # still on the display: counted, and closed by unpop — the message goes the main window's way (the reader)
        self.on_record()
        drive.app_windows = lambda: [("1", "Claude"), (XID, "another title")]
        self.assertIsNone(drive.popout_of(SID, {"title": "Ready"}))
        self.assertEqual(drive.popouts()[SID]["xid"], XID)


class Send(Base):
    def test_a_message_goes_through_its_own_window_by_name_and_the_hand_is_let_go(self):
        self.on_record()
        t = FakeTree()
        drive._tree = t
        drive.clip_set = lambda b: (setattr(self, "clip", b), setattr(t, "box", b.decode()))
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual([j["ok"], j.get("window")], [True, XID])
        self.assertIn(("xdotool", "windowactivate", "--sync", XID), self.runs, "its window activated")
        self.assertTrue(all(w == XID for w, _k in self.keys), "every key to ITS window: " + repr(self.keys))
        self.assertEqual(t.pressed, ["Send"])
        # TEST CHANGED (the reader, round 3): every question in its window BY ITS FRAME'S OWN PATH, no longer «the active
        # one titled Ready» — which a stale read of another «Ready» window also was
        self.assertTrue(all(f == FP and ti == "Ready" for _op, f, ti in t.asked), "every question in its frame: %r" % t.asked)
        self.assertEqual(self.hand, [True])
        self.assertFalse(any(r[:1] == ("xdg-open",) for r in self.runs), "no link")

    def test_a_call_whose_tree_client_is_not_loaded_yet_still_uses_its_window(self):
        # main() sets `_tree = None` («ask»): the client loads at the first question — only False means no tree (the
        # reader: `not _tree` made the pop-out path dead in every real call)
        self.on_record()
        drive._tree = None
        called = []
        drive.send_popout = lambda *a: called.append(a[4]) or 0
        try:
            drive.send(SID, TEXT)
        finally:
            drive.send_popout = ORIGINAL_SEND_POPOUT
        self.assertEqual(called, [XID])

    def test_send_is_never_pressed_on_a_box_that_is_not_the_message(self):
        # two windows titled alike, the tree a moment behind the window manager: the box read is another's (the reader)
        self.on_record()
        t = FakeTree()
        drive._tree = t
        drive.clip_set = lambda b: (setattr(self, "clip", b), setattr(t, "box", b.decode()))
        keep_wait = t.__call__

        def tree_then_other(op, **kw):
            got = keep_wait(op, **kw)
            if op == "wait":
                t.box = "another session's draft"   # what the box holds when Send would be pressed
            return got
        t.__call__ = tree_then_other
        t.ask = lambda op, **kw: tree_then_other(op, **kw)
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertFalse(j["ok"])
        self.assertEqual(t.pressed, [], "Send not pressed")
        self.assertNotIn((XID, ("Return",)), self.keys, "nor Return")

    def test_a_message_with_files_keeps_the_main_windows_way(self):
        self.on_record()
        called = []
        drive.send_popout = lambda *a: called.append(a)
        drive.delivered_link = lambda url, want=None: False      # the main way: stopped right after its link
        try:
            j = answer(lambda: drive.send(SID, TEXT, {"files": ["x.pdf"]}))
        finally:
            drive.send_popout = ORIGINAL_SEND_POPOUT
        self.assertEqual(called, [])
        self.assertEqual(j["code"], "dropped")

    def test_its_window_not_confirmed_by_the_tree_goes_the_main_windows_way(self):
        """DGO-3347's rerun (23:03–23:43Z): the tree could not read an idle session's own window as its own («window»),
        and 44 sends were refused for 40 minutes. Nothing is typed into that window; it is marked unusable on its record
        (still counted, still closable); and the message goes the main window's way, by its link — never a session
        left unsendable (the conductor). TEST CHANGED: it said `not-sent` and stopped there."""
        self.on_record()
        drive._tree = FakeTree(why="window")
        links, scope = [], []
        # the main window's way, ended here — with the pop-out's scope already let go (the reader)
        drive.delivered_link = lambda url, want=None: links.append(url) or scope.append((drive._win, drive._frame)) or False
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(self.keys, [], "no key into the pop-out")
        self.assertEqual(links, ["claude://code/continue?session=" + SID], "on to the main window's way")
        self.assertEqual(scope, [(None, None)], "the main path asks the main window, not the pop-out")
        self.assertEqual(j["code"], "dropped", j)          # the fake link's own refusal: the main path ran
        self.assertIn("unusable", drive.popouts()[SID], "marked on its record, kept there")
        self.assertIsNone(drive.popout_of(SID, {"title": "Ready"}), "and not handed out again")
        links.clear()
        answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(links, ["claude://code/continue?session=" + SID], "the next send goes the main way at once")

    def test_any_refusal_before_the_paste_goes_the_main_way_too(self):
        """«not focused» before anything is pasted: the same storm the reader saw coming — the main window's way."""
        self.on_record()

        class NotFocused(FakeTree):
            def __call__(self, op, **kw):
                if op == "focus":
                    return {"ok": True, "focused": False}
                return super().__call__(op, **kw)
        drive._tree = NotFocused()
        links = []
        drive.delivered_link = lambda url, want=None: links.append(url) or False
        answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(self.keys, [])
        self.assertEqual(links, ["claude://code/continue?session=" + SID])
        self.assertEqual(drive.popouts()[SID]["unusable"]["why"], "not focused", "marked, with its reason")

    def test_a_window_on_record_without_its_frames_path_goes_the_main_way_unmarked(self):
        """Opened before round 3 recorded paths (the four live ones, 2026-12-15): nothing tells it from another «Ready»
        window at the same place — so nothing is typed there; kept on record, counted and closable, never marked."""
        self.on_record(frame=None)
        drive._tree = FakeTree()
        links = []
        drive.delivered_link = lambda url, want=None: links.append(url) or False
        answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(self.keys, [], "no key anywhere")
        self.assertNotIn(XID, [a[-1] for a in self.runs if a[:2] == ("xdotool", "windowactivate")], "its own never raised")
        self.assertEqual(links, ["claude://code/continue?session=" + SID], "the main window's way")
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1}, "kept as it was")

    # its record's `titled_before`: none of these is titled «Office check», so nothing is excluded by it here — the
    # exclusion itself is pinned by the stale-frame tests (the reader)
    BEFORE = [MAIN["path"], OTHER["path"]]

    def own_title(self, *more):
        """A session whose title is its own (not «Ready»): one X window and one pop-out frame so titled."""
        drive.records = lambda: {SID: {"title": "Office check", "cliSessionId": "c"}}
        drive.app_windows = lambda: [("1", "Claude"), (XID, "Office check")]
        return FakeTree(frames=((MAIN, OTHER, *more, {"path": FP, "title": "Office check", "pop": True}),))

    def test_a_pathless_window_whose_title_is_its_own_learns_its_path_and_takes_the_send(self):
        """Measured 2026-12-15 04:07Z: a pop-out got no path at its opening (its title bar late on the app's new
        screen); 5 s later its frame read «Office-folder check», the only one so titled — paired positively by it."""
        self.on_record(frame=None, before=self.BEFORE)
        t = self.own_title()
        drive._tree = t
        drive.clip_set = lambda b: (setattr(self, "clip", b), setattr(t, "box", b.decode()))
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual([j["ok"], j.get("window")], [True, XID], j)
        self.assertEqual(drive.popouts()[SID]["frame"], FP, "its path recorded")
        self.assertNotIn("titled_before", drive.popouts()[SID], "its `titled_before` not kept once the path is known")
        self.assertTrue(all(f == FP for op, f, _ti in t.asked if op != "frames"), "every question in its frame")

    def test_a_ready_window_with_another_ready_frame_learns_nothing(self):
        self.on_record(frame=None, before=[MAIN["path"]])          # neither was titled «Ready» at its opening
        t = FakeTree(frames=((MAIN, OTHER, OURS),))                 # two «Ready» pop-outs: no title of its own
        drive._tree = t
        links = []
        drive.delivered_link = lambda url, want=None: links.append(url) or False
        answer(lambda: drive.send(SID, TEXT))
        self.assertIn("frames", [a[0] for a in t.asked], "its frames were read — and two answered")
        self.assertNotIn("frame", drive.popouts()[SID])
        self.assertEqual(links, ["claude://code/continue?session=" + SID], "the main window's way")

    def test_a_record_kept_without_its_before_sends_the_main_way_reading_no_frames(self):
        """The reader, round 2: a record from before `before` costs what it did before adoption — no read of the frames."""
        self.on_record(frame=None)
        t = self.own_title()
        drive._tree = t
        drive.delivered_link = lambda url, want=None: False
        answer(lambda: drive.send(SID, TEXT))
        self.assertNotIn("frames", [a[0] for a in t.asked])
        self.assertNotIn("frame", drive.popouts()[SID])

    def test_a_window_retitled_so_while_the_frames_were_read_is_never_taken(self):
        """The reader, round 2: X is read again once a frame is found — X changes before the tree does."""
        self.on_record(frame=None, before=self.BEFORE)
        t = self.own_title()
        xs = [[("1", "Claude"), (XID, "Office check")], [("1", "Claude"), (XID, "Office check"), ("9002", "Office check")]]
        drive.app_windows = lambda: xs.pop(0) if len(xs) > 1 else xs[0]
        drive._tree = t
        self.assertIsNone(drive.adopt_frame(SID, "Office check", XID))
        self.assertIn("frames", [a[0] for a in t.asked])
        self.assertNotIn("frame", drive.popouts()[SID])

    def test_a_frame_there_before_its_window_opened_is_never_its_own(self):
        """The reader: a closed pop-out's frame still read under the same title, its own frame late — never adopted (it
        would be for good); once its own frame is read, that one is, the old one passed over."""
        stale = {"path": "/org/a11y/atspi/accessible/700", "title": "Office check", "pop": True}
        self.on_record(frame=None, before=self.BEFORE + [stale["path"]])
        drive.records = lambda: {SID: {"title": "Office check", "cliSessionId": "c"}}
        drive.app_windows = lambda: [("1", "Claude"), (XID, "Office check")]
        drive._tree = FakeTree(frames=((MAIN, OTHER, stale),))          # its own frame not read yet
        self.assertIsNone(drive.adopt_frame(SID, "Office check", XID))
        self.assertNotIn("frame", drive.popouts()[SID])
        drive._tree = self.own_title(stale)                              # now read, beside the old one
        self.assertEqual(drive.adopt_frame(SID, "Office check", XID), FP)
        self.assertEqual(drive.popouts()[SID]["frame"], FP)
        self.assertNotIn("titled_before", drive.popouts()[SID])

    def test_popout_whose_frame_was_not_read_in_its_look_pairs_it_by_its_own_title_at_once(self):
        """The reader, round 2: popout()'s own fallback — new_frame gave up (its 50 reads without it), one read more
        has it, titled as its session and the only one so."""
        drive.records = lambda: {SID: {"title": "Office check", "cliSessionId": "c"}}
        wins = [[("1", "Claude"), ("7", "Ready")], [("1", "Claude"), ("7", "Ready"), (XID, "Office check")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        ours = {"path": FP, "title": "Office check", "pop": True}
        drive._tree = FakeTree(frames=((MAIN, OTHER),) * 51 + ((MAIN, OTHER, ours),))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["window"], j["frame"]], [True, XID, FP], j)
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1000, "frame": FP})

    def test_a_record_kept_without_its_before_adopts_nothing(self):
        """Opened before `before` was kept (the live ones, 2026-12-15): nothing says which frames were there already."""
        self.on_record(frame=None)
        t = self.own_title()
        drive._tree = t
        self.assertIsNone(drive.adopt_frame(SID, "Office check", XID))
        self.assertEqual(t.asked, [], "the tree not even asked")

    def test_a_title_not_its_own_on_the_display_costs_no_read_of_the_frames(self):
        """The reader: the X windows first — two titled alike, nothing asked of the tree."""
        self.on_record(frame=None, before=self.BEFORE)
        t = self.own_title()
        drive.app_windows = lambda: [("1", "Claude"), (XID, "Office check"), ("9002", "Office check")]
        drive._tree = t
        self.assertIsNone(drive.adopt_frame(SID, "Office check", XID))
        self.assertEqual(t.asked, [])

    def test_popout_keeps_the_frames_titled_as_it_before_only_while_its_path_is_not_known(self):
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree(frames=((MAIN, OTHER), (MAIN, OTHER)))   # its own frame never read in the look
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["frame"]], [True, None])
        # TEST CHANGED (2026-12-15, the pre-made frame; renamed from «…keeps_the_frames_there_before…»): the record keeps
        # the frames already TITLED as the session at the opening (OTHER is «Ready», as this session is), no longer every
        # frame there
        self.assertEqual(drive.popouts()[SID]["titled_before"], [OTHER["path"]])
        drive.popouts_keep({})
        wins[:] = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive._tree = FakeTree(frames=((MAIN,), (MAIN, OURS)))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual(j["frame"], FP)
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1000, "frame": FP}, "found: its `titled_before` not kept")

    def test_popout_finds_the_frame_the_app_made_in_advance(self):
        """Measured 05:2xZ on the app's new screen: 9d0b8942's window opened at 05:28:06 with its frame …/6631 ALREADY
        listed before «New window» was pressed (untitled then), then titled as the session — «not there before» never
        found it. Its title alone on the display: found at the opening."""
        drive.records = lambda: {SID: {"title": "Office check", "cliSessionId": "c"}}
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Office check")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        pre = {"path": FP, "title": "", "pop": False}
        drive._tree = FakeTree(frames=((MAIN, OTHER, pre), (MAIN, OTHER, dict(pre, title="Office check", pop=True))))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["window"], j["frame"]], [True, XID, FP], j)
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1000, "frame": FP})

    def test_on_the_old_screen_a_frame_there_before_is_never_taken(self):
        """Every pop-out «Ready»: the session's title is not its window's alone — only a frame new since the opening
        counts, as before; one made in advance gives no path (the main window's way), never a guess."""
        wins = [[("1", "Claude"), ("7", "Ready")], [("1", "Claude"), ("7", "Ready"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        pre = {"path": FP, "title": "", "pop": False}
        drive._tree = FakeTree(frames=((MAIN, OTHER, pre), (MAIN, OTHER, dict(pre, title="Ready", pop=True))))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["frame"]], [True, None], j)

    def test_a_frame_titled_as_the_session_before_the_opening_is_never_taken(self):
        """A closed pop-out's frame still read under the session's title (the reader's case): excluded at the opening
        and by adoption, its title alone on the display or not."""
        drive.records = lambda: {SID: {"title": "Office check", "cliSessionId": "c"}}
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Office check")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        stale = {"path": "/org/a11y/atspi/accessible/700", "title": "Office check", "pop": True}
        drive._tree = FakeTree(frames=((MAIN, stale),))       # its own frame never read; only the stale one
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["frame"]], [True, None], j)
        self.assertEqual(drive.popouts()[SID]["titled_before"], [stale["path"]])

    def test_a_record_kept_with_the_old_before_adopts_nothing(self):
        """88bffc028 kept every frame there (`before`) for an hour: such a record says nothing of titles — adopts
        nothing, the tree not asked (as one with neither); gone with the window."""
        drive.popouts_keep({SID: {"xid": XID, "at": 1, "before": [MAIN["path"]]}})
        t = self.own_title()
        drive._tree = t
        self.assertIsNone(drive.adopt_frame(SID, "Office check", XID))
        self.assertEqual(t.asked, [])

    def test_unpop_of_a_pathless_window_with_a_title_of_its_own_closes_it_by_its_path(self):
        self.on_record(frame=None, before=self.BEFORE)
        t = self.own_title()
        drive._tree = t
        closed = []
        keep = t.ask
        t.ask = lambda op, **kw: (closed.append(op) if op == "close_window" else None) or keep(op, **kw)
        # its window is gone only once its «Close» was asked
        drive.app_windows = lambda: [("1", "Claude")] if closed else [("1", "Claude"), (XID, "Office check")]
        j = answer(lambda: drive.unpop(SID))
        self.assertEqual([j["ok"], j["closed"]], [True, True], j)
        self.assertEqual(t.asked[-1], ("close_window", FP, "Office check"))

    def test_an_unusable_mark_expires_and_a_gone_window_is_forgotten(self):
        old = 1000 - drive.UNUSABLE_MS - 1                # the test's clock says 1 s: a mark older than UNUSABLE_MS
        drive.popouts_keep({SID: {"xid": XID, "at": 1, "frame": FP, "unusable": {"at": old, "why": "window"}}})
        self.assertEqual(drive.popout_of(SID, {"title": "Ready"}), XID, "an old mark is tried again")
        self.assertNotIn("unusable", drive.popouts()[SID])
        drive.popouts_keep({SID: {"xid": XID, "at": 1, "unusable": {"at": 1 << 62, "why": "window"}}})
        drive.app_windows = lambda: [("1", "Claude")]
        self.assertIsNone(drive.popout_of(SID, {"title": "Ready"}))
        self.assertNotIn(SID, drive.popouts(), "gone from the display: forgotten, marked or not")

    def test_a_draft_in_its_box_is_never_touched(self):
        self.on_record()
        drive._tree = FakeTree(box="a draft of his")
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(j["code"], "not-sent")
        self.assertEqual(self.keys, [])

    def test_a_text_that_did_not_arrive_is_taken_back_and_said_not_sent(self):
        self.on_record()
        t = FakeTree()
        drive.clip_set = lambda b: (setattr(self, "clip", b), setattr(t, "box", "half of it"))
        state = []

        class Tree:
            def ask(self, op, **kw):
                if op == "state":                  # the take-back reads its own text, then the box empty
                    state.append(op)
                    return {"ok": True, "text": TEXT if len(state) == 1 else ""}
                if op == "wait":
                    return {"ok": False, "why": "not yet"}
                return t(op, **kw)
        drive._tree = Tree()
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(j["code"], "not-sent")
        self.assertIn("taken back", j["error"])
        self.assertIn((XID, ("ctrl+a",)), self.keys)
        self.assertIn((XID, ("BackSpace",)), self.keys)
        self.assertFalse(j.get("left"), "nothing rests in its box")


class OpenAndClose(Base):
    def test_popout_keeps_the_window_that_appears(self):
        wins = [[("1", "Claude")], [("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree()
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["window"]], [True, XID])
        self.assertEqual(drive.popouts()[SID]["xid"], XID)

    def test_a_window_retitled_meanwhile_is_never_taken_for_the_new_one(self):
        # compared by X id only, and only one titled as the session is ITS window (the reader)
        wins = [[("1", "Claude"), ("5", "an old title")], [("1", "Claude"), ("5", "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree()
        j = answer(lambda: drive.popout(SID))
        self.assertEqual(j["code"], "not-opened")
        self.assertEqual(drive.popouts(), {})

    def test_popout_with_no_window_appearing_is_said_not_opened(self):
        drive.app_windows = lambda: [("1", "Claude")]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree()
        j = answer(lambda: drive.popout(SID))
        self.assertEqual(j["code"], "not-opened")
        self.assertEqual(drive.popouts(), {})

    def test_unpop_closes_it_by_its_own_close_and_forgets_it(self):
        self.on_record()
        t = FakeTree()
        drive._tree = t
        gone =[[("1", "Claude"), (XID, "Ready")], [("1", "Claude")]]
        drive.app_windows = lambda: gone.pop(0) if len(gone) > 1 else gone[0]
        j = answer(lambda: drive.unpop(SID))
        self.assertEqual([j["ok"], j["closed"]], [True, True])
        # TEST CHANGED (round 3): closed in its frame by its own path, never «the active one titled Ready»
        self.assertEqual(t.asked[-1], ("close_window", FP, "Ready"))
        self.assertEqual(drive.popouts(), {})

    def test_unpop_of_one_recorded_without_a_path_presses_nothing(self):
        """The reader, round 3: «the active window titled Ready» may be a stale read of ANOTHER session's — its «Close»
        would be pressed. A window recorded without its path is said not closed, kept, and gone at the app's restart."""
        self.on_record(frame=None)
        t = FakeTree()
        drive._tree = t
        drive.app_windows = lambda: [("1", "Claude"), (XID, "Ready")]
        j = answer(lambda: drive.unpop(SID))
        self.assertEqual(j["code"], "not-closed")
        self.assertEqual(t.asked, [], "no question, no press")
        self.assertEqual(self.runs, [], "nothing raised")
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1000},
                         "kept on record, its `at` renewed: the door's round asks again in 15 min, not every 30 s")

    def test_new_frame_never_looks_past_its_end(self):
        """The reader, round 4: the path is looked for within popout's own time — past it, nothing asked, None."""
        t = FakeTree(frames=((MAIN, OURS),))
        drive._tree = t
        self.assertIsNone(drive.new_frame({MAIN["path"]}, "Ready", end=-1.0))
        self.assertEqual(t.asked, [], "not one question past its end")
        self.assertEqual(drive.new_frame({MAIN["path"]}, "Ready", end=1.0), FP, "within it: found")

    def test_new_frame_asks_nothing_with_under_30_s_left_in_the_call(self):
        t = FakeTree(frames=((MAIN, OURS),))
        drive._tree = t
        keep = drive.started
        drive.started = -(drive.DEADLINE - 10)            # the test's clock reads 0: 10 s left in this call
        try:
            self.assertIsNone(drive.new_frame({MAIN["path"]}, "Ready", end=1.0))
        finally:
            drive.started = keep
        self.assertEqual(t.asked, [])

    def test_popout_gives_the_path_its_look_and_5_s_more(self):
        """The reader, round 4: a window X shows late in the look still gets the tree's ~2 s to read its frame."""
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree()
        ends = []
        keep = drive.new_frame
        drive.new_frame = lambda before, title, end, tries=50: ends.append(end)
        try:
            answer(lambda: drive.popout(SID))
        finally:
            drive.new_frame = keep
        self.assertEqual(ends, [20.0 + 5.0], "the test's clock reads 0: a 20 s look, and 5 s more")

    def test_unpop_waits_for_the_tree_to_read_its_frame_active(self):
        """The reader, round 3: asked once right after X raised it, the tree still on another window answers «window»
        and the window lingered — asked again while it says «window», as a send is."""
        self.on_record()

        class Late(FakeTree):
            n = 0

            def __call__(self, op, **kw):
                if op == "close_window" and Late.n < 2:
                    Late.n += 1
                    self.asked.append((op, kw.get("frame"), kw.get("title")))
                    return {"ok": False, "why": "window"}
                return super().__call__(op, **kw)
        t = Late()
        drive._tree = t
        gone = [[("1", "Claude"), (XID, "Ready")], [("1", "Claude")]]
        drive.app_windows = lambda: gone.pop(0) if len(gone) > 1 else gone[0]
        j = answer(lambda: drive.unpop(SID))
        self.assertEqual([j["ok"], j["closed"]], [True, True])
        self.assertEqual([a for a in t.asked if a[0] == "close_window"], [("close_window", FP, "Ready")] * 3)

    def test_popout_reads_again_a_frame_whose_title_bar_has_not_loaded(self):
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        bare = dict(OURS, pop=False)                       # its «Move to main window» not there yet
        drive._tree = FakeTree(frames=((MAIN,), (MAIN, bare), (MAIN, OURS)))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual(j["frame"], FP)

    def test_popout_with_two_new_x_windows_records_no_path(self):
        """The reader, round 3: two windows titled alike at once — one's X id could be paired with the other's frame."""
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready"), ("9002", "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree(frames=((MAIN,), (MAIN, OURS)))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["frame"]], [True, None])
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1000}, "the X id on record, no path")

    def test_popout_records_the_one_new_frames_own_path(self):
        """Round 3: the path of THE one pop-out frame that came with the window — read before «New window» and after;
        the tree reading it a moment after X (one read without it first)."""
        wins = [[("1", "Claude"), ("7", "Ready")], [("1", "Claude"), ("7", "Ready"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree(frames=((MAIN, OTHER), (MAIN, OTHER), (MAIN, OTHER, OURS)))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["window"], j["frame"]], [True, XID, FP])
        self.assertEqual(drive.popouts()[SID]["frame"], FP)
        self.assertEqual(drive.popout_of(SID, {"title": "Ready"}), XID, "and handed out for sends")

    def test_popout_with_two_new_frames_records_no_path(self):
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree(frames=((MAIN,), (MAIN, OTHER, OURS)))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["frame"]], [True, None])
        self.assertNotIn("frame", drive.popouts()[SID], "never a guess: recorded, its messages the main way")
        self.assertIsNone(drive.popout_of(SID, {"title": "Ready"}))

    def test_popout_when_the_tree_could_not_list_its_frames_before_records_no_path(self):
        wins = [[("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True

        class NoFrames(FakeTree):
            def __call__(self, op, **kw):
                return {"ok": False, "why": "busy"} if op == "frames" else super().__call__(op, **kw)
        drive._tree = NoFrames()
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["frame"]], [True, None])

    def test_a_window_still_shown_after_its_close_is_kept_and_said_not_closed(self):
        self.on_record()
        drive._tree = FakeTree()
        drive.app_windows = lambda: [("1", "Claude"), (XID, "Ready")]   # never goes
        j = answer(lambda: drive.unpop(SID))
        self.assertEqual(j["code"], "not-closed")
        self.assertEqual(drive.popouts()[SID]["xid"], XID, "kept: counted, closed later")

    def test_the_tree_client_asks_in_the_pop_out_while_one_is_used(self):
        asked = []

        class T:
            def ask(self, op, **kw):
                asked.append(kw)
                return {"ok": True}
        drive._tree = T()
        drive._frame, drive._title = "active", "Ready"
        drive.tree("state", page=SID)
        drive._frame = drive._title = None
        drive.tree("state", page=SID)
        self.assertEqual(asked, [{"page": SID, "frame": "active", "title": "Ready"}, {"page": SID}])


ORIGINAL_SEND_POPOUT = drive.send_popout

class LateWindow(Base):
    """Measured 2026-12-15 06:35Z under load: «New window» pressed, the window titled as the session came after
    popout's 20 s look — answered «not-opened», recorded nowhere; a later «New window» only focuses it (DGO-3303)."""
    TITLE = "Screen check after app update"

    def world(self, xs, frames):
        drive.records = lambda: {SID: {"title": self.TITLE, "cliSessionId": "c"}}
        drive.app_windows = lambda: xs
        self.links = []
        drive.delivered_link = lambda url, want=None: self.links.append(url) or True
        t = FakeTree(frames=(frames,))
        drive._tree = t
        return t

    def test_a_window_up_on_no_record_is_recorded_and_its_frame_paired_never_new_window_again(self):
        ours = {"path": FP, "title": self.TITLE, "pop": True}
        t = self.world([("1", "Claude"), (XID, self.TITLE)], (MAIN, OTHER, ours))
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["window"], j.get("frame"), j.get("adopted")], [True, XID, FP, True], j)
        self.assertEqual(drive.popouts()[SID], {"xid": XID, "at": 1000, "frame": FP})
        self.assertNotIn("open_window", [a[0] for a in t.asked], "never «New window»: it would only focus it")
        self.assertEqual(self.links, [], "no link either: nothing on the main window moved")
        self.assertIn(("state", FP, self.TITLE), t.asked, "read ACTIVE in that very frame (the reader)")
        self.assertIsNone(drive._frame, "no scope left behind")

    def falls_through(self, t):
        self.assertIn("open_window", [a[0] for a in t.asked], "popout goes on as before")
        self.assertNotIn(SID, drive.popouts(), "no record left behind (the reader)")
        self.assertIsNone(drive._frame, "no scope left behind")

    def test_two_windows_so_titled_are_never_guessed(self):
        ours = {"path": FP, "title": self.TITLE, "pop": True}
        t = self.world([("1", "Claude"), (XID, self.TITLE), ("9002", self.TITLE)], (MAIN, ours))
        answer(lambda: drive.popout(SID))
        self.falls_through(t)

    def test_two_windows_so_titled_are_refused_at_the_look_itself(self):
        """The reader, round 3: pinned at adopt_window's own count, not only by adopt_frame's later X check."""
        self.world([("1", "Claude"), (XID, self.TITLE), ("9002", self.TITLE)], (MAIN,))
        xs = drive.app_windows()
        self.assertIsNone(drive.adopt_window(SID, {"title": self.TITLE}, xs))
        self.assertNotIn(SID, drive.popouts())

    def test_after_a_look_that_went_further_the_windows_before_the_press_are_read_again(self):
        """The reader, round 3: adopt_window looked for seconds; a window titled so that came meanwhile is no new
        window of this press — never recorded as one."""
        bare = {"path": FP, "title": self.TITLE, "pop": False}       # no pairing: recorded, then taken back (False)
        n = [0]

        def xs():
            n[0] += 1
            return [("1", "Claude"), (XID, self.TITLE)] + ([("9003", self.TITLE)] if n[0] > 2 else [])
        t = self.world([], (MAIN, bare))
        drive.app_windows = xs
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked])
        self.assertNotIn(SID, drive.popouts(), "9003 came during the look: never taken for this press's window")

    def test_a_ready_title_is_never_its_own(self):
        self.TITLE = "Ready"
        t = self.world([("1", "Claude"), (XID, "Ready")], (MAIN, OURS))
        answer(lambda: drive.popout(SID))
        self.falls_through(t)

    def test_no_frame_paired_leaves_no_record_behind(self):
        bare = {"path": FP, "title": self.TITLE, "pop": False}       # not read as a pop-out: no pairing
        t = self.world([("1", "Claude"), (XID, self.TITLE)], (MAIN, bare))
        answer(lambda: drive.popout(SID))
        self.falls_through(t)
        self.assertNotEqual((drive.popouts().get(SID) or {}).get("frame"), FP)

    def test_never_when_another_session_has_the_same_title(self):
        """The reader: renewed lanes share their brief's title — another session's window would get this one's
        messages. Only a title no other session has."""
        ours = {"path": FP, "title": self.TITLE, "pop": True}
        t = self.world([("1", "Claude"), (XID, self.TITLE)], (MAIN, ours))
        drive.records = lambda: {SID: {"title": self.TITLE, "cliSessionId": "c"},
                                 "local_twin": {"title": self.TITLE, "cliSessionId": "d"}}
        answer(lambda: drive.popout(SID))
        self.falls_through(t)

    def test_a_frame_the_tree_does_not_read_active_once_raised_is_no_pairing(self):
        """The reader: a stale frame of the same title listed alone is paired by title only — the window raised, its
        frame must read ACTIVE (as a send asks it); else the record is taken back."""
        ours = {"path": FP, "title": self.TITLE, "pop": True}
        t = self.world([("1", "Claude"), (XID, self.TITLE)], (MAIN, ours))
        keep = t.__call__

        class NotActive(FakeTree):                           # that frame never read active; the main window as ever
            def __call__(self, op, **kw):
                if kw.get("frame") == FP and op != "frames":
                    self.asked.append((op, kw.get("frame"), kw.get("title")))
                    return {"ok": False, "why": "window"}
                return keep(op, **kw)
        t.__class__ = NotActive
        answer(lambda: drive.popout(SID))
        self.falls_through(t)
        self.assertIn(("xdotool", "windowactivate", "--sync", XID), self.runs, "raised to be read")
        self.assertIn(("state", FP, self.TITLE), t.asked, "asked in that very frame")

    def test_an_exception_on_the_way_leaves_no_record(self):
        """The reader: xdotool or xprop past its 20 s raises — the record taken back all the same."""
        import subprocess
        ours = {"path": FP, "title": self.TITLE, "pop": True}
        self.world([("1", "Claude"), (XID, self.TITLE)], (MAIN, ours))

        def run(*a, **k):
            if a[:2] == ("xdotool", "windowactivate"):
                raise subprocess.TimeoutExpired(a, 20)
            self.runs.append(a)
        drive.run = run
        with self.assertRaises(subprocess.TimeoutExpired):
            drive.popout(SID)
        self.assertNotIn(SID, drive.popouts())
        self.assertIsNone(drive._frame)

    def test_a_window_on_another_sessions_record_is_never_taken(self):
        ours = {"path": FP, "title": self.TITLE, "pop": True}
        t = self.world([("1", "Claude"), (XID, self.TITLE)], (MAIN, ours))
        drive.popouts_keep({"local_other": {"xid": XID, "at": 1, "frame": FP}})
        answer(lambda: drive.popout(SID))
        self.falls_through(t)
        self.assertEqual(drive.popouts()["local_other"]["xid"], XID)


class Restored(Base):
    """Measured 2026-12-15: the app restores its pop-outs at launch (session-popouts.json, «[popout-restore]»); three
    «Ready» windows were up on no record. «New window» for such a session only focuses its window: 20 s of the hand for
    «not-opened». The app's own list names it — said at once, nothing pressed."""

    def setup(self, listed, xs):
        if listed is not None:
            with open(drive.APP_POPOUTS, "w", encoding="utf-8") as f:
                f.write(listed if isinstance(listed, str) else json.dumps(
                    {"version": 1, "popouts": [{"sessionId": s, "windowId": "win_x", "title": "Ready"} for s in listed]}))
        drive.app_windows = lambda: xs
        self.links = []
        drive.delivered_link = lambda url, want=None: self.links.append(url) or True
        t = FakeTree()
        drive._tree = t
        return t

    def test_a_session_the_app_keeps_in_a_restored_window_is_said_so_and_nothing_pressed(self):
        t = self.setup([SID], [("1", "Claude"), ("9005", "Ready")])
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j["code"]], [False, "restored"], j)
        self.assertNotIn("open_window", [a[0] for a in t.asked], "never «New window»: it would only focus it")
        self.assertEqual(self.links, [], "nothing on the main window moved")
        self.assertNotIn(SID, drive.popouts())

    def test_a_stale_list_with_no_unknown_window_up_goes_on(self):
        t = self.setup([SID], [("1", "Claude")])
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked], "popout goes on as before")

    def test_a_list_not_read_goes_on(self):
        for listed in (None, "{not json"):
            t = self.setup(listed, [("1", "Claude"), ("9005", "Ready")])
            answer(lambda: drive.popout(SID))
            self.assertIn("open_window", [a[0] for a in t.asked], repr(listed))

    def test_the_measured_case_three_restored_beside_four_recorded_is_refused(self):
        """2026-12-15 07:2xZ: the app's list named 7 — the drive's 4 (their windows up) and 3 more, whose «Ready»
        windows were up on no record. SID one of the 3: refused, nothing pressed."""
        mine = {f"local_d{k}": {"xid": str(9100 + k), "at": 1} for k in range(4)}
        t = self.setup([SID, "local_r1", "local_r2", *mine],
                       [("1", "Claude"), *[(p["xid"], "Ready") for p in mine.values()],
                        ("9005", "Ready"), ("9006", "Ready"), ("9007", "Ready")])
        drive.popouts_keep(mine)
        j = answer(lambda: drive.popout(SID))
        self.assertEqual(j.get("code"), "restored", j)
        self.assertNotIn("open_window", [a[0] for a in t.asked])

    def test_after_a_relaunch_stale_records_count_as_unknown_sessions_not_known_windows(self):
        """The reader, round 2: the drive's records point at X ids gone with the old launch; their sessions' windows
        came back under new ids — counted on both sides, a stale SID entry with no window of its own is never refused."""
        mine = {f"local_d{k}": {"xid": str(9100 + k), "at": 1} for k in range(4)}           # all dead X ids
        t = self.setup([SID, *mine], [("1", "Claude"), *[(str(9200 + k), "Ready") for k in range(4)]])
        drive.popouts_keep(mine)
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked], "4 unknown windows, 5 unknown sessions: goes on")

    def test_its_stale_entry_beside_the_other_restored_windows_never_refuses_it(self):
        """The reader: the list names SID and two others; only the two others' windows are up (SID's own is gone) —
        fewer unknown windows than unknown sessions: popout goes on."""
        t = self.setup([SID, "local_r1", "local_r2"], [("1", "Claude"), ("9005", "Ready"), ("9006", "Ready")])
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked])

    def test_a_window_on_another_sessions_record_is_no_unknown_one(self):
        t = self.setup([SID], [("1", "Claude"), ("9007", "Ready")])
        drive.popouts_keep({"local_other": {"xid": "9007", "at": 1, "frame": FP}})
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked])

    def test_an_untitled_window_is_no_unknown_one(self):
        t = self.setup([SID], [("1", "Claude"), ("9008", "")])
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked])

    def test_a_list_not_naming_it_goes_on(self):
        t = self.setup(["local_someone_else"], [("1", "Claude"), ("9005", "Ready")])
        answer(lambda: drive.popout(SID))
        self.assertIn("open_window", [a[0] for a in t.asked])


class LostAnswer(Base):
    """Measured 17:4xZ: open_window asked with the 4 s default answered «busy» while its server went on opening the
    window — open, unrecorded, and every later «New window» for that session only focused it (DGO-3303)."""

    def test_open_window_is_asked_with_a_wait_past_its_own(self):
        seen = []

        class T(FakeTree):
            def __call__(self, op, **kw):
                if op == "open_window":
                    seen.append(kw.get("timeout"))
                return super().__call__(op, **kw)
        wins = [[("1", "Claude")], [("1", "Claude")], [("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = T()
        answer(lambda: drive.popout(SID))
        self.assertEqual(seen, [drive.OPEN_WINDOW_S])

    def test_an_answer_lost_on_the_way_still_records_the_window_that_appears(self):
        class T(FakeTree):
            def __call__(self, op, **kw):
                return {"ok": False, "why": "unknown"} if op == "open_window" else super().__call__(op, **kw)
        wins = [[("1", "Claude")]] * 3 + [[("1", "Claude"), (XID, "Ready")]]
        drive.app_windows = lambda: wins.pop(0) if len(wins) > 1 else wins[0]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = T()
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j.get("window")], [True, XID])
        self.assertEqual(drive.popouts()[SID]["xid"], XID, "never a window open that no record knows")

    def test_a_refusal_of_the_tree_opens_nothing(self):
        drive.app_windows = lambda: [("1", "Claude")]
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree(why="no «More options for Ready»")
        j = answer(lambda: drive.popout(SID))
        self.assertEqual(j["code"], "not-opened")

    def test_a_window_that_comes_after_8_s_but_within_the_look_is_recorded(self):
        # measured 18:0xZ under load: a window came after the old 8 s look (on no record, later presses only focused
        # it) — the look after a press is 20 s. (Adopting a late window in a later call was weighed and refused while
        # every session was titled «Ready»: «the one new window» was no proof of whose it is — the reader. Since the
        # app's new screen titles a window as its session, adopt_window does it — only for a title no other session has,
        # its frame read active once raised: LateWindow below.)
        calls = []

        def wins():
            calls.append(1)
            return [("1", "Claude")] + ([(XID, "Ready")] if len(calls) > 120 else [])   # ~12 s of looks in
        drive.app_windows = wins
        drive.delivered_link = lambda url, want=None: True
        drive._tree = FakeTree()
        j = answer(lambda: drive.popout(SID))
        self.assertEqual([j["ok"], j.get("window")], [True, XID])

    def test_the_tree_client_asks_open_and_close_once_like_a_press(self):
        _tl = importlib.machinery.SourceFileLoader("tree_c", str(Path(__file__).with_name("tree")))
        tm = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree_c", _tl))
        _tl.exec_module(tm)
        asked, starts = [], []

        def lost(req, timeout):
            asked.append(timeout)
            raise TimeoutError("timed out")
        tm._once, tm.start = lost, (lambda: starts.append(1) or True)
        for op in ("open_window", "close_window"):
            asked.clear()
            self.assertEqual(tm.ask(op, page=SID, timeout=20), {"ok": False, "why": "unknown"})
            self.assertEqual([len(asked), starts], [1, []], op)


if __name__ == "__main__":
    unittest.main()
