#!/usr/bin/env python3
"""test_drive_eyes — the driver finds its window and its words the way the owner sees them (DGO-2869, msg 3189).

What the owner's photo showed — a lane's brief resting unsent on the New page under «Use caution…» — had three roots,
each measured on the HP on 2026-12-04, and each held here against a fake display:
  - the window was looked up with `xdotool search`, which answered nothing for 0.3 s during every link's hand-off:
    it is now read from the window manager's own list, by class and role, never by a walk or a title;
  - the link fills the box but does not focus it, and Ctrl+A then copies the whole page: a click into the box
    precedes the second read, inside the same patience;
  - a refused start left its own text in the box: it is taken back when the box gives back exactly that text.
And the eyes themselves: the screen dump read in either depth, words gathered into the phrases the window shows, OCR
asked only for the parts that changed, icons known by shape, the window's parts found from its own lines, states told
apart from a transcript that quotes them, and the keys that cannot be taken back refused.

    python3 apps/bina-claude/desktop/test_drive_eyes.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)
drive.held_by_start, drive.note_sent, drive.unsent = lambda: None, lambda pos: None, lambda: None   # (the hold on a start sent: test_drive_sent)
ORIGINAL = {k: getattr(drive, k) for k in ("run", "time", "press", "clip_set", "clip_get", "click_composer", "look",
                                             "window", "ocr", "delivered_link", "records", "fill", "app_window",
                                             "shown_session", "frame")}
TEXT = "You are lane-2 of the group desk — «בינה» (DGO-2869)"


def restore():
    for k, v in ORIGINAL.items():
        setattr(drive, k, v)
    drive.typed = drive.pressed = False
    drive.started = 0.0
    drive._middle = None


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class Clock:
    def __init__(self):
        self.now = 0.0

    def ns(self):
        return types.SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleep, time=lambda: self.now,
                                     strftime=__import__("time").strftime, gmtime=__import__("time").gmtime)

    def sleep(self, s):
        self.now += s


class Proc:
    def __init__(self, out=b""):
        self.stdout, self.stderr, self.returncode = out, b"", 0


class AppWindow(unittest.TestCase):
    """The window from _NET_CLIENT_LIST: class com.anthropic.claude, role browser-window, viewable, the largest."""

    def setUp(self):
        self.clock = Clock()
        drive.time = self.clock.ns()
        self.lists = []

    def tearDown(self):
        restore()

    def fake(self, windows):
        def run(*args, **kw):
            if args[:2] == ("xprop", "-root"):
                ids = self.lists.pop(0) if self.lists else list(windows)
                return Proc(("_NET_CLIENT_LIST(WINDOW): window id # " + ", ".join(ids)).encode())
            if args[:2] == ("xprop", "-id"):
                cls, role, state, _ = windows[args[2]][:4]
                title = windows[args[2]][4] if len(windows[args[2]]) > 4 else "Claude"
                return Proc(('WM_CLASS(STRING) = "%s", "%s"\nWM_WINDOW_ROLE(STRING) = "%s"\nWM_STATE(WM_STATE):\n'
                             '\t\twindow state: %s\n_NET_WM_NAME(UTF8_STRING) = "%s"\n'
                             % (cls, cls, role, "Iconic" if state == "Iconic" else "Normal", title)).encode())
            if args[0] == "xwininfo":
                _, _, state, (w, h) = windows[args[2]][:4]
                return Proc(("  Absolute upper-left X:  0\n  Absolute upper-left Y:  0\n  Width: %d\n  Height: %d\n"
                             "  Map State: %s\n" % (w, h, "IsUnMapped" if state == "Iconic" else state)).encode())
            raise AssertionError(args)
        drive.run = run

    def test_the_claude_window_by_class_and_role_never_the_sign_in_browser_or_a_hidden_one(self):
        self.fake({"0x400001": ("chromium", "browser", "IsViewable", (900, 700)),
                   "0x1400003": ("com.anthropic.Claude", "browser-window", "IsUnMapped", (1500, 900)),
                   "0x1400010": ("com.anthropic.Claude", "browser-window", "IsViewable", (1216, 754))})
        self.assertEqual(drive.app_window(), (str(0x1400010), 0, 0, 1216, 754), "the id in decimal, as xdotool prints")

    def test_a_moment_with_no_window_is_waited_out_within_the_patience(self):
        self.fake({"0x1400010": ("com.anthropic.Claude", "browser-window", "IsViewable", (1216, 754))})
        self.lists = [[], []]                     # the hand-off's moment: the list read empty twice
        self.assertEqual(drive.app_window()[0], str(0x1400010))
        self.assertLess(self.clock.now, 3.0)

    def test_no_window_at_all_answers_none_after_the_patience(self):
        self.fake({})
        self.assertIsNone(drive.app_window(patience=1.0))
        self.assertGreaterEqual(self.clock.now, 1.0)

    def test_the_window_titled_claude_before_a_larger_one_of_the_app(self):
        self.fake({"0x1400010": ("com.anthropic.Claude", "browser-window", "IsViewable", (1216, 754)),
                   "0x1400090": ("com.anthropic.Claude", "browser-window", "IsViewable", (1400, 900), "Settings")})
        self.assertEqual(drive.app_window()[0], str(0x1400010))

    def test_a_minimized_window_is_found_for_keys_never_for_pixels(self):
        self.fake({"0x1400010": ("com.anthropic.Claude", "browser-window", "Iconic", (1216, 754))})
        self.assertEqual(drive.app_window(viewable=False)[0], str(0x1400010), "a key's windowactivate brings it back")
        self.assertIsNone(drive.app_window(patience=0.5), "a minimized window shows no pixels")


class Box:
    """A composer the link filled, and a page around it: Ctrl+A takes the page until a click puts the focus inside."""

    def __init__(self, composer, focused=False):
        self.composer, self.focused, self.clipboard, self.keys, self.selected = composer, focused, b"owner's", [], False
        self.clock = Clock()

    def press(self, *keys, settle=0.3):
        self.keys.extend(keys)
        for k in keys:
            if k == "ctrl+a":
                self.selected = True
            elif k == "End":
                self.selected = False
            elif k in ("BackSpace", "Delete") and self.selected and self.focused:
                self.composer, self.selected = "", False
            elif k == "ctrl+c" and self.selected:
                page = self.composer if self.focused else "New session\nSearch\nScheduled\n" + self.composer
                if page:
                    self.clipboard = page.encode()
        self.clock.now += settle

    def click(self):
        self.keys.append("click")
        self.focused = True

    def wire(self):
        drive.press = self.press
        drive.clip_set = lambda data: setattr(self, "clipboard", data)
        drive.clip_get = lambda: self.clipboard
        drive.click_composer = self.click
        drive.time = self.clock.ns()
        drive.started = 0.0


class LinkPath(unittest.TestCase):
    def tearDown(self):
        restore()

    def test_a_box_the_link_filled_without_focus_is_clicked_and_then_gives_the_text_back(self):
        box = Box(TEXT, focused=False)
        box.wire()
        self.assertIsNone(drive.fill(TEXT, True))
        self.assertIn("click", box.keys, "the focus was outside the box: one click inside it")
        self.assertNotIn("Return", box.keys)
        self.assertLessEqual(box.clock.now, drive.COPY_PATIENCE + 2, "both reads inside the one patience")
        self.assertEqual(box.clipboard, b"owner's", "the clipboard is put back")

    def test_a_focused_box_is_read_without_a_click(self):
        box = Box(TEXT, focused=True)
        box.wire()
        self.assertIsNone(drive.fill(TEXT, True))
        self.assertNotIn("click", box.keys)

    def test_the_refusal_says_the_copy_took_the_page_and_never_quotes_it(self):
        box = Box(TEXT, focused=False)
        box.wire()
        box.click = lambda: box.keys.append("click")   # a click that never lands in the box
        drive.click_composer = box.click
        why = drive.fill(TEXT, True)
        self.assertIn("the copy took the page around the box", why)
        self.assertNotIn("Scheduled", why, "what the copy gave is described, never quoted")


class TakeBack(unittest.TestCase):
    def setUp(self):
        drive.delivered_link = lambda url, want=None: True
        drive.records = lambda: {}

    def tearDown(self):
        restore()

    def start(self, box, why="the composer the link filled did not give the text back — …"):
        box.wire()
        drive.fill = lambda text, prefilled, sid=None: why
        return answer(lambda: drive.new(TEXT))

    def test_a_refused_start_takes_its_own_text_out_of_the_new_page(self):
        box = Box(TEXT, focused=True)
        j = self.start(box)
        self.assertEqual(box.composer, "", "nothing rests unsent on the owner's screen")
        self.assertEqual([j["ok"], j["code"], "left" in j], [False, "not-sent", False])
        self.assertIn("taken back", j["error"])
        self.assertNotIn("Return", box.keys)

    def test_a_box_holding_anything_else_is_left_as_it_is_and_said_left(self):
        box = Box("טיוטה של מישהו אחר", focused=True)
        j = self.start(box)
        self.assertEqual(box.composer, "טיוטה של מישהו אחר")
        self.assertEqual([j["code"], j.get("left")], ["not-sent", True])


class NoWait(unittest.TestCase):
    """The warm pool's priming (DGO-3349): `nowait` answers once Return is pressed — the door finds the session by its
    words — and never holds the hand the app's ~34 s while it starts the session."""

    def setUp(self):
        self.was = {k: getattr(drive, k) for k in ("ready_to_send", "enter")}
        self.reads = 0

        def records():
            self.reads += 1
            return {}
        drive.records = records
        drive.delivered_link = lambda url, want=None: True
        drive.fill = lambda text, prefilled, sid=None: None
        drive.ready_to_send = lambda text, meta, mode_set=False: None
        drive.enter = lambda sid=None: None

    def tearDown(self):
        for k, v in self.was.items():
            setattr(drive, k, v)
        restore()

    def test_it_answers_started_once_return_is_pressed(self):
        j = answer(lambda: drive.new(TEXT, {"nowait": True}))
        self.assertEqual([j["ok"], j.get("started"), "id" in j], [True, True, False])
        self.assertEqual(self.reads, 1, "the records read once, before the start — never polled for its session")

    def test_without_it_the_start_waits_for_its_session(self):
        drive.started = __import__("time").monotonic() - drive.DEADLINE + 1.5    # 1.5 s left: two looks, then «not-confirmed»
        j = answer(lambda: drive.new(TEXT))
        self.assertEqual([j["ok"], j["code"]], [False, "not-confirmed"])
        self.assertGreater(self.reads, 1)


def xwd(width, height, pixels, bpp=32, order=0):
    """An xwd dump of `pixels` (rows of (r, g, b)) — header, an empty colormap, ZPixmap data."""
    line = width * bpp // 8
    head = [100, 7, 2, 24, width, height, 0, order, 32, 0, 32, bpp, line, 4, 0xFF0000, 0xFF00, 0xFF, 8, 256, 0,
            width, height, 0, 0, 0]
    body = bytearray()
    for row in pixels:
        for r, g, b in row:
            if bpp == 32:
                body += bytes((b, g, r, 0)) if order == 0 else bytes((0, r, g, b))
            else:
                body += bytes((b, g, r)) if order == 0 else bytes((r, g, b))
    return struct.pack(">25I", *head) + body


class Dump(unittest.TestCase):
    def test_both_depths_and_both_orders_give_the_same_rgb(self):
        px = [[(10, 20, 30), (200, 100, 50)], [(0, 0, 0), (255, 255, 255)]]
        want = [bytes((10, 20, 30, 200, 100, 50)), bytes((0, 0, 0, 255, 255, 255))]
        for bpp in (32, 24):
            for order in (0, 1):
                self.assertEqual(drive.xwd_rows(xwd(2, 2, px, bpp, order)), (2, 2, want), (bpp, order))

    def test_a_short_dump_is_blind_never_garbage(self):
        with self.assertRaises(drive.Blind):
            drive.xwd_rows(xwd(2, 2, [[(1, 1, 1)] * 2] * 2)[:-3])


def w(t, x, y, width, h=12, c=95):
    return {"t": t, "x": x, "y": y, "w": width, "h": h, "c": c}


class Phrases(unittest.TestCase):
    def test_the_composer_footer_reads_as_its_two_controls(self):
        # the HP's footer, measured: the account stands 4 px higher than «Opus 5.5 Extra» beside it
        words = [w("person13@example.com", 45, 726, 111), w("Opus", 586, 730, 31), w("5.5", 622, 730, 16, 9),
                 w("Extra", 648, 730, 28, 9), w("Bypass", 699, 730, 41), w("permissions", 745, 729, 72, 13)]
        names = sorted(p["name"] for p in drive.phrases(words))
        self.assertEqual(names, ["Bypass permissions", "Opus 5.5 Extra", "person13@example.com"])

    def test_hebrew_reads_right_to_left_and_an_icons_guess_is_not_the_labels(self):
        words = [w("סלושנס", 10, 10, 50), w("בינה", 66, 10, 30), w("Context", 300, 10, 50), w(">", 356, 11, 4, 7, 40)]
        names = sorted(p["name"] for p in drive.phrases(words))
        self.assertEqual(names, ["Context", "בינה סלושנס"])


class Reading(unittest.TestCase):
    def setUp(self):
        drive.EYES = tempfile.mkdtemp()
        drive.OCR_CACHE = os.path.join(drive.EYES, "words.json")
        self.calls = []

        def ocr(width, height, rows):
            self.calls.append(rows)
            return [w("word%d" % i, x0 + 2, y0 + 2, 20) for i, (x0, y0) in enumerate(((0, 0), (50, 0), (0, 50)))
                    if rows[y0 + 2][3 * (x0 + 2)] != 255]
        drive.ocr = ocr

    def tearDown(self):
        restore()

    def frame(self, shade):
        return [bytes((shade if x < 50 and y < 50 else 40) for x in range(100) for _ in range(3)) for y in range(100)]

    def test_only_the_parts_that_changed_are_read_and_in_one_read(self):
        parts = {"sidebar": [0, 0, 50, 50], "header": [50, 0, 100, 50], "main": [0, 50, 100, 100]}
        first = drive.read_parts(100, 100, self.frame(10), parts)
        self.assertEqual(len(self.calls), 1)
        again = drive.read_parts(100, 100, self.frame(10), parts)
        self.assertEqual(len(self.calls), 1, "nothing changed: no OCR at all")
        self.assertEqual(sorted(x["t"] for x in again), sorted(x["t"] for x in first))
        drive.read_parts(100, 100, self.frame(20), parts)
        self.assertEqual(len(self.calls), 2, "the sidebar changed: one read")
        canvas = self.calls[-1]
        self.assertEqual(canvas[60][3 * 60], 255, "the parts that did not change are blank in that read")
        self.assertEqual(canvas[10][3 * 10], 20)


def paint(width, height, marks):
    """A light frame with dark pixels at `marks` (x, y)."""
    rows = [bytearray(b"\xf8" * (3 * width)) for _ in range(height)]
    for x, y in marks:
        rows[y][3 * x:3 * x + 3] = b"\x30\x30\x30"
    return [bytes(r) for r in rows]


class Glyphs(unittest.TestCase):
    def menu(self, x0, y0):                       # the app's menu icon as measured: 14×1, 14×2 and 7×1, 5 px apart
        return [(x, y) for y in (y0, y0 + 5, y0 + 6, y0 + 11) for x in range(x0, x0 + (14 if y < y0 + 11 else 7))]

    def test_a_shape_of_parts_is_one_glyph_and_the_same_wherever_it_stands(self):
        rows = paint(200, 60, self.menu(10, 10) + self.menu(120, 30))
        ink = drive.inked(rows, 200)
        found = drive.glyphs(drive.components(ink, 200, 60), [])
        self.assertEqual(len(found), 2, "the three bars are one glyph, twice")
        cells = {drive.signature(ink, rows, g)[0] for g in found}
        self.assertEqual(len(cells), 1, "the same cells at both places")

    def test_a_shape_is_named_from_the_library_and_a_word_is_not_a_glyph(self):
        rows = paint(200, 60, self.menu(10, 10) + [(x, y) for x in range(60, 90) for y in (20, 25)])
        ink = drive.inked(rows, 200)
        found = drive.glyphs(drive.components(ink, 200, 60), [w("Search", 58, 15, 34, 14)])
        self.assertEqual([(g["x"], g["y"]) for g in found], [(10, 10)], "the ink under a word OCR read is the word's")
        found[0]["cells"] = drive.signature(ink, rows, found[0])[0]
        self.assertEqual(drive.glyph_name(found[0]), "menu", "the HP's own menu icon, from the library")

    def test_a_coloured_badge_at_an_icons_corner_is_not_part_of_its_shape(self):
        rows = paint(60, 40, self.menu(10, 10))
        rows = [bytearray(r) for r in rows]
        for y in range(5, 11):                    # an orange badge touching the icon's top-right corner, as Chat's «code»
            for x in range(24, 30):
                rows[y][3 * x:3 * x + 3] = b"\xf0\x80\x20"
        rows = [bytes(r) for r in rows]
        ink = drive.inked(rows, 60)
        comps = drive.components(ink, 60, 40)
        self.assertEqual(len(drive.glyphs(comps, [], rows)), 2, "the icon and its badge, apart")
        self.assertEqual(len(drive.glyphs(comps, [])), 1, "without the pixels the colours are unknown: one shape")

    def test_a_dash_in_the_transcript_is_not_the_windows_minimize(self):
        rows = paint(60, 20, [(x, y) for x in range(10, 18) for y in (8, 9)])   # an 8×2 bar: «—», or minimize
        ink = drive.inked(rows, 60)
        g = drive.glyphs(drive.components(ink, 60, 20), [])[0]
        g["cells"] = drive.signature(ink, rows, g)[0]
        self.assertEqual(drive.glyph_name(g, "header"), "minimize")
        self.assertIsNone(drive.glyph_name(g, "main"), "a solid shape is named only in the part it lives in")


class Parts(unittest.TestCase):
    def test_the_parts_come_from_the_windows_own_lines(self):
        width, height = 640, 300
        marks = [(150, y) for y in range(height)]                         # the sidebar's line
        marks += [(480, y) for y in range(44, height)]                    # the panel's line
        marks += [(x, 44) for x in range(150, width)]                     # under the header
        marks += [(x, y) for x in range(160, 470) for y in (240, 285)]    # the composer's box
        rows = [bytearray(b"\xff" * (3 * width)) for _ in range(height)]
        for x, y in marks:
            rows[y][3 * x:3 * x + 3] = b"\xe5\xe5\xe5"
        parts = drive.areas(width, height, [bytes(r) for r in rows], [])
        self.assertEqual(parts["sidebar"], [0, 0, 150, 300])
        self.assertEqual(parts["header"], [150, 0, 640, 44])
        self.assertEqual(parts["panel"], [480, 44, 640, 300])
        self.assertEqual(parts["composer"], [150, 240, 480, 300])
        self.assertEqual(parts["main"], [150, 44, 480, 240])


class ComposerClick(unittest.TestCase):
    """The composer is clicked in the middle of the MAIN column, not the window's: on the HP's 920×816 window with the
    sidebar open the window's middle is the composer's «+», and every send to the group's session was refused «the
    composer is not empty» (2026-12-09, DGO-3119)."""

    def setUp(self):
        drive.time = Clock().ns()
        drive.window = lambda: "42"
        self.clicks, self.frames, self.order, self.size = [], 0, [], (920, 816)

        def run(*args, **kw):
            if "getwindowgeometry" in args:
                return Proc(("WINDOW=42\nX=0\nY=0\nWIDTH=%d\nHEIGHT=%d\nSCREEN=0\n" % self.size).encode())
            if "click" in args:
                i = args.index("--window")
                self.clicks.append((int(args[i + 2]), int(args[i + 3])))
            elif "windowactivate" in args:
                self.order.append("raised")
            return Proc()
        drive.run = run

    def tearDown(self):
        restore()

    def window_with(self, *lines, width=920, height=816):
        def frame():
            self.frames += 1
            self.order.append("measured")
            rows = [bytearray(b"\xff" * (3 * width)) for _ in range(height)]
            for x in lines:                       # a full-height line, the shade the app draws its own in
                for y in range(height):
                    rows[y][3 * x:3 * x + 3] = b"\xe5\xe5\xe5"
            return width, height, [bytes(r) for r in rows]
        drive.frame = frame

    def test_with_the_sidebar_open_the_click_is_the_columns_middle_not_the_plus(self):
        self.window_with(419)
        drive.click_composer()
        self.assertEqual(self.clicks, [(669, 754)], "the HP's window of 16:46Z: the old click (460) was the «+»")

    def test_the_panel_narrows_the_column_and_with_neither_the_middle_is_the_windows(self):
        self.window_with(600)
        drive.click_composer()
        drive._middle = None
        self.window_with()
        drive.click_composer()
        self.assertEqual(self.clicks, [(300, 754), (460, 754)])

    def test_the_column_is_measured_once_a_call(self):
        self.window_with(419)
        for _ in range(3):
            drive.click_composer()
        self.assertEqual(self.frames, 1)
        self.assertEqual(self.clicks, [(669, 754)] * 3)

    def test_a_window_it_cannot_read_is_clicked_in_its_middle_and_measured_again_next_time(self):
        def blind():
            raise drive.Blind("the Claude window is not on the display")
        drive.frame = blind
        drive.click_composer()
        self.window_with(419)
        drive.click_composer()
        self.assertEqual(self.clicks, [(460, 754), (669, 754)], "a miss is never kept (the second reader)")

    def test_the_window_is_raised_before_it_is_measured(self):
        self.window_with(419)
        drive.click_composer()
        self.assertEqual(self.order[:2], ["raised", "measured"], "a window over it would be measured instead")

    def test_a_window_of_another_size_is_measured_anew(self):
        self.window_with(419)
        drive.click_composer()
        self.size = (1504, 936)
        self.window_with(419, width=1504, height=936)
        drive.click_composer()
        self.assertEqual(self.frames, 2)
        self.assertEqual(self.clicks, [(669, 754), ((419 + 1504) // 2, 874)])


def el(name, area, kind="text"):
    return {"kind": kind, "name": name, "area": area, "box": [0, 0, 10, 10]}


class States(unittest.TestCase):
    def test_the_caution_banner_is_the_new_pages_and_a_transcript_quoting_it_is_not(self):
        banner = [el("Use caution before running this prompt. Malicious content could trick Claude", "main")]
        self.assertIn("caution", drive.state_of(banner, "new"))
        self.assertNotIn("caution", drive.state_of(banner, "session"))

    def test_a_running_turn_is_the_composers_stop_icon_or_its_hint(self):
        self.assertEqual(drive.state_of([el("stop", "composer", "icon")], "session"), ["turn-running"])
        self.assertEqual(drive.state_of([el("to queue", "composer")], "session"), ["turn-running"])
        self.assertEqual(drive.state_of([el("stop", "panel", "icon"), el("Ctrl+Enter to queue", "main")], "session"), [],
                         "a background task's stop and a quoted hint are not the composer's")

    def test_the_usage_banner_is_read_just_above_the_composer_never_from_the_transcript(self):
        parts = {"composer": [419, 669, 896, 754]}
        banner = dict(el("Approaching 5-hour limit Resets at 7:10 PM", "main"), box=[478, 630, 300, 15])
        quoted = dict(el("Approaching 5-hour limit", "main"), box=[478, 300, 200, 15])
        self.assertEqual(drive.state_of([banner], "session", parts), ["usage-limit"])
        self.assertEqual(drive.state_of([quoted], "session", parts), [])

    def test_a_waiting_sessions_card_is_the_new_pages_alone(self):
        card = [el("Waiting Exampleu work harvest into hp-dgo", "main")]
        self.assertEqual(drive.state_of(card, "new"), ["session-waiting"])
        self.assertEqual(drive.state_of(card, "session"), [])

    def test_ocr_one_letter_off_still_matches(self):
        self.assertTrue(drive.holds(el("Pescribe a task or ask a question", "composer"), "Describe a task"))
        self.assertFalse(drive.holds(el("Search", "sidebar"), "Scheduled"))


class Guards(unittest.TestCase):
    def setUp(self):
        self.pressed, self.clicks = [], []
        self.seen = {"page": {"kind": "session", "title": "x"}, "states": [], "shot": "/s.png",
                     "elements": [el("close", "header", "icon"), el("Search", "sidebar")]}
        self.seen["elements"][1]["box"] = [40, 90, 42, 11]
        drive.look = lambda keep=None, unknown=False: self.seen
        drive.press = lambda *k, **_: self.pressed.extend(k)
        drive.window = lambda: "7"
        drive.run = lambda *a, **kw: self.clicks.append(a) or Proc()
        drive.time = Clock().ns()

    def tearDown(self):
        restore()

    def test_esc_into_a_running_turn_and_return_are_refused_and_nothing_is_pressed(self):
        self.seen["states"] = ["turn-running"]
        self.assertEqual(answer(lambda: drive.keys(["Escape"]))["code"], "danger")
        self.assertEqual(answer(lambda: drive.keys(["Return"]))["code"], "danger")
        self.assertEqual(self.pressed, [])
        self.assertTrue(answer(lambda: drive.keys(["ctrl+shift+m"]))["ok"])
        self.assertEqual(self.pressed, ["ctrl+shift+m"])

    def test_an_icon_that_cannot_be_taken_back_needs_force_and_a_word_is_clicked_at_its_middle(self):
        self.assertEqual(answer(lambda: drive.act("click", "close"))["code"], "danger")
        self.assertEqual(self.clicks, [])
        j = answer(lambda: drive.act("click", "search", area="sidebar"))
        self.assertEqual([j["ok"], j["at"]], [True, [61, 95]])
        self.assertEqual(self.clicks[0][-2:], ("click", "1"))

    def test_what_is_not_on_the_window_says_what_is(self):
        j = answer(lambda: drive.act("click", "Scheduled"))
        self.assertEqual(j["code"], "not-found")
        self.assertIn("Search", j["seen"])

    def test_esc_with_a_modifier_and_the_keys_that_quit_are_guarded_too(self):
        self.seen["states"] = ["turn-running"]
        for k in ("shift+Escape", "ctrl+Escape", "ctrl+q", "alt+F4", "ctrl+w"):
            self.assertEqual(answer(lambda: drive.keys([k]))["code"], "danger", k)
        self.assertEqual(self.pressed, [])

    def test_an_act_whose_window_cannot_be_read_again_is_still_answered_done(self):
        looks = iter([self.seen])

        def look(keep=None, unknown=False):
            nxt = next(looks, None)
            if nxt is None:
                raise drive.Blind("the Claude window is not on the display")
            return nxt
        drive.look = look
        j = answer(lambda: drive.act("click", "search", area="sidebar"))
        self.assertEqual([j["ok"], j["did"]], [True, "click"])
        self.assertIn("could not be read again", j["note"])

    def test_text_written_on_a_sessions_page_is_noted_as_the_drivers_own(self):
        drive.shown_session = lambda: "local_abc"
        drive.clip_get, drive.clip_set = (lambda: b"owner's"), (lambda data: None)
        self.assertTrue(answer(lambda: drive.write("שלום"))["ok"])
        self.assertEqual(drive.left_text("local_abc"), "שלום", "the next send's paste replaces it, never refuses it")
        drive.forget_left()


class Toasts(unittest.TestCase):
    # the HP 2026-12-14 (DGO-3344): four «Scheduled task “…” was missed today at … · View ×» toasts stood over the
    # composer, the click landed on them, and every send to the group's session was refused as an owner's draft
    COMPOSER = [419, 749, 920, 862]

    def setUp(self):
        self.clicks = []
        drive.window = lambda: "7"
        drive.run = lambda *a, **kw: self.clicks.append(a) or Proc()
        drive.time = Clock().ns()

    def tearDown(self):
        restore()

    def seen(self, *lines):
        els = []
        for name in lines:
            e = el(name, "composer")
            e["box"] = [592, 777, 200, 13]
            els.append(e)
        return {"areas": {"composer": self.COMPOSER}, "elements": els + [el("add", "composer", "icon")]}

    def test_each_toast_is_closed_by_its_x_until_none_is_left(self):
        looks = iter([self.seen("Scheduled task “Shabbat protocol 2”", "was missed today at 9:45 PM"),
                      self.seen("Scheduled task “Shabbat protocol 2”", "was missed today at 8:45 PM"),
                      self.seen("Type / for commands")])
        drive.look = lambda keep=None, unknown=False: next(looks)
        self.assertEqual(drive.toasts_closed(), 2)
        self.assertEqual([c[-4:] for c in self.clicks], [("880", "783", "click", "1")] * 2)

    def test_a_toast_the_click_did_not_close_ends_it_after_one_click(self):
        # the second reader: a «×» not where the click fell would cost all eight looks of the driver's deadline
        drive.look = lambda keep=None, unknown=False: self.seen("Scheduled task “x”", "was missed today at 9:45 PM")
        self.assertEqual(drive.toasts_closed(), 1)
        self.assertEqual(len(self.clicks), 1)

    def test_a_draft_of_the_owners_is_never_clicked(self):
        drive.look = lambda keep=None, unknown=False: self.seen("my own draft, half written")
        self.assertEqual(drive.toasts_closed(), 0)
        self.assertEqual(self.clicks, [])

    def test_a_window_that_cannot_be_read_closes_none(self):
        def blind(keep=None, unknown=False):
            raise drive.Blind("the Claude window is not on the display")
        drive.look = blind
        self.assertEqual(drive.toasts_closed(), 0)
        self.assertEqual(self.clicks, [])


class Size(unittest.TestCase):
    def test_the_driver_fits_in_its_arguments(self):
        # the adapter hands the driver's SOURCE to `python3 -c` in parts cut at line ends (server.mjs driverArgs,
        # DGO-3344): Linux caps ONE argument at 128 KiB (MAX_ARG_STRLEN; past it every `new` and `send` fails before it
        # starts, DGO-2869) and the whole command line at ~2 MB. So no line may reach a part's 100 KiB, and the driver
        # stays well inside the line's room.
        data = Path(__file__).with_name("drive").read_bytes()
        self.assertLess(max(len(ln) for ln in data.splitlines(True)), 100 * 1024, "one line longer than a part")
        self.assertLess(len(data), 1024 * 1024, "%d bytes: the command line holds ~2 MB in all" % len(data))


if __name__ == "__main__":
    unittest.main(verbosity=2)
