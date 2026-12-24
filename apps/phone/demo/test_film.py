"""The film's director and cutter, without a device: what they must never do, held by tests (DGO-3686).

    python3 -m unittest apps/phone/demo/test_film.py

A film shows a phone to people, and three things on that phone are not for showing: a one-time invite, a
password, and whatever a field holds. These tests are the cases a second reader found on paper — a secret typed
into a field that never took the cursor, a failed take laid under an earlier take's covers, a cover drawn
beside its field — each as the screen or the call that would have caused it.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cut   # noqa: E402
import film  # noqa: E402


class Clock:
    """The film's clock, moved only by its own waits: a test neither sleeps nor spins."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def node(words="", box=(0, 0, 10, 10), cls="android.widget.TextView", **more):
    attrs = {"text": words, "class": cls, "package": "il.co.digitaloffice.app", "clickable": "false",
             "focused": "false", "password": "false", **more}
    return ("<node " + " ".join(f'{k}="{v}"' for k, v in attrs.items())
            + f' bounds="[{box[0]},{box[1]}][{box[2]},{box[3]}]" />')


def page(*nodes):
    return "<hierarchy>" + "".join(nodes) + "</hierarchy>"


def written(work):
    with open(os.path.join(work, "film.json"), encoding="utf-8") as f:
        return json.load(f)


class Phone(film.Device):
    """A device made of the screens it will show, in order (the last one stays); what was sent to it is kept."""

    def __init__(self, screens, keyboard=True):
        self.said, self.sent, self.screens, self.keyboard = [], [], list(screens), keyboard
        super().__init__(None, say=self.said.append)

    def sh(self, line, timeout=60):
        self.sent.append(line)
        if "uiautomator dump" in line:
            return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]
        if "mInputShown" in line:
            return "mInputShown=true" if self.keyboard else "mInputShown=false"
        return ""

    def typed(self):
        return [line for line in self.sent if line.startswith("input text")]


class Timed(unittest.TestCase):
    def setUp(self):
        self.real, film.time = film.time, Clock()
        self.addCleanup(setattr, film, "time", self.real)


NAME, PASS = (40, 200, 680, 260), (40, 340, 680, 400)


def login(cursor):
    """The owner's form: a name field, the words «סיסמה», a password field — and which of the two has the cursor."""
    return page(node("שם משתמש", (40, 160, 680, 200)),
                node("owner", NAME, "android.widget.EditText", focused=str(cursor == "name").lower()),
                node("סיסמה", (40, 300, 680, 340)),
                node("", PASS, "android.widget.EditText", password="true", focused=str(cursor == "pass").lower()))


class Screen(Timed):
    def test_what_a_field_holds_is_never_among_the_words(self):
        dev = Phone([page(node("הקוד מהלשכה השנייה", (40, 100, 680, 140)),
                          node("DGOJOIN1:secret", (40, 150, 680, 400), "android.widget.EditText", focused="true"),
                          node("typed-ahead", (40, 420, 680, 470), "android.widget.AutoCompleteTextView"),
                          node("hunter2", (40, 500, 680, 560), "android.view.View", password="true"))])
        seen = dev.screen()
        self.assertEqual(["הקוד מהלשכה השנייה"], [s[0] for s in seen])
        self.assertEqual(3, len(dev.fields))
        self.assertEqual((40, 150, 680, 400), dev.cursor)

    def test_the_reading_is_removed_from_the_device_once_read(self):
        dev = Phone([page(node("x"))])
        dev.screen()
        self.assertRegex(dev.sent[-1], r"cat /sdcard/Download/w\.xml[^;]*; rm -f /sdcard/Download/w\.xml")

    def test_a_reading_the_door_refused_is_counted_not_taken_for_an_empty_screen(self):
        class Shut(Phone):
            def sh(self, line, timeout=60):
                raise film.Refused("refused")
        dev = Shut([page()])
        self.assertEqual([], dev.screen())
        self.assertEqual(1, dev.refused)
        with self.assertRaises(film.Stop) as stop:
            dev.wait("anything", 4)
        self.assertIn("the device's door refused", str(stop.exception))

    def test_a_line_the_door_refused_is_a_step_that_did_not_happen_and_its_sentence_is_not_repeated(self):
        class Machine:
            def sh(self, script, timeout=120):
                self.script = script
                return film.REFUSED + "\n"
        host = Machine()
        with self.assertRaises(film.Refused) as stop:
            film.Device(host).sh("input text DGOJOIN1:secret")
        self.assertNotIn("DGOJOIN1", str(stop.exception))
        self.assertIn('2>"$W/door.err"', host.script)       # the door's sentence goes to a file that is removed
        self.assertIn('rm -f "$W/door.err"', host.script)


class Typing(Timed):
    def test_the_field_under_the_words_takes_the_cursor_and_its_box_now_is_the_answer(self):
        dev = Phone([login("name"), login("pass")])
        self.assertEqual(PASS, dev.focus("סיסמה"))
        dev.type("Dg0123456789ab9")
        self.assertEqual(1, len(dev.typed()))

    def test_a_tap_that_did_not_land_types_nothing(self):
        dev = Phone([login("name"), login("name")])       # the cursor stayed in the name: a password in clear
        with self.assertRaises(film.Stop) as stop:
            dev.fill("סיסמה", "Dg0123456789ab9")
        self.assertIn("another field", str(stop.exception))
        self.assertEqual([], dev.typed())

    def test_no_cursor_anywhere_types_nothing(self):
        dev = Phone([login("name"), login("none")])
        with self.assertRaises(film.Stop):
            dev.fill("סיסמה", "Dg0123456789ab9")
        self.assertEqual([], dev.typed())

    def test_a_long_text_goes_in_pieces_and_each_is_counted_in_its_field(self):
        # an invite is 475 letters and the device's door ends a command after 60 s: 109 arrived, and the page called
        # them «not a code» (2026-12-23)
        text, held = "DGOJOIN1:" + "x" * 466, []

        class Slow(Phone):
            lose = 0

            def sh(self, line, timeout=60):
                if line.startswith("input text "):
                    held.append(line[len("input text "):])
                if "uiautomator dump" in line:
                    got = "".join(held)
                    return page(node(got[:len(got) - self.lose], (40, 450, 680, 600), "android.widget.EditText", focused="true"))
                return super().sh(line, timeout)
        dev = Slow([page()])
        dev.type(text)
        self.assertEqual(text, "".join(held))
        self.assertTrue(all(len(p) <= film.PIECE for p in held))
        held.clear()
        dev.lose = 3
        with self.assertRaises(film.Stop) as stop:
            dev.type(text)
        self.assertEqual("37 letters stand in the field where 40 were typed, of 475", str(stop.exception))
        self.assertEqual(1, len(held), "nothing more is typed after a piece that did not arrive")

    def test_a_keyboard_that_never_came_types_nothing(self):
        dev = Phone([login("name"), login("pass")], keyboard=False)
        with self.assertRaises(film.Stop) as stop:
            dev.fill("סיסמה", "Dg0123456789ab9")
        self.assertIn("keyboard never came", str(stop.exception))
        self.assertEqual([], dev.typed())


class Reel:
    """The device as a shot sees it: a recorder that rolls a take and puts it away."""
    stalls = 0

    def __init__(self, busy=False, wrap_fails=False):
        self.calls, self.said, self.busy, self.wrap_fails = [], [], busy, wrap_fails

    def room(self):
        return {"memory_pressure": 1.0, "load": 0.4}

    def say(self, text):
        self.said.append(text)

    def roll(self, take):
        self.calls.append(("roll", take))
        if self.busy:
            raise film.Busy("somebody else's recorder")

    def wrap(self, take, keep=""):
        self.calls.append(("wrap", take, keep))
        if self.wrap_fails:
            raise film.Stop("the take's own trouble")
        return 12.5 if keep else 0.0


EARLIER = {"n": 2, "id": "join", "title": "t", "clip": "shot-02.mp4", "clip_s": 30.0, "speed": 4, "dur": 31.0,
           "events": [{"t": 1.0, "kind": "say", "text": "the earlier take"}],
           "masks": [{"from": 9.0, "box": [0, 0, 720, 1600]}]}


class Takes(Timed):
    def film(self, reel):
        work = tempfile.mkdtemp()
        doc = {"shots": [{"n": 1, "id": "install", "events": [{}]}, json.loads(json.dumps(EARLIER))]}
        return film.Film(work, None, reel, doc), work

    def test_a_shot_that_happened_becomes_the_clip_and_its_lines_together(self):
        reel = Reel()
        f, work = self.film(reel)
        with f.shot("join", "t") as shot:
            shot.say("the new take")
            shot.cover((0, 0, 720, 1600))
        self.assertEqual([("roll", "take-02"), ("wrap", "take-02", "shot-02")], reel.calls)
        saved = written(work)["shots"][1]
        self.assertEqual(12.5, saved["clip_s"])
        self.assertEqual("the new take", saved["events"][0]["text"])
        self.assertNotIn("to", saved["masks"][0])           # a cover holds to the end of its shot's clip

    def test_a_shot_shot_again_that_failed_keeps_the_earlier_take_whole_and_copies_no_clip(self):
        reel = Reel()
        f, work = self.film(reel)
        with self.assertRaises(film.Stop) as stop:
            with f.shot("join", "t") as shot:
                shot.say("typed the invite")
                raise film.Stop("the join never completed")
        self.assertEqual("the join never completed", str(stop.exception))
        self.assertEqual([("roll", "take-02"), ("wrap", "take-02", "")], reel.calls)   # removed, kept nowhere
        self.assertEqual(EARLIER, f.doc["shots"][1])
        self.assertFalse(os.path.exists(os.path.join(work, "film.json")))

    def test_the_step_that_failed_is_what_is_read_when_its_take_fails_too(self):
        reel = Reel(wrap_fails=True)
        f, _ = self.film(reel)
        with self.assertRaises(film.Stop) as stop:
            with f.shot("join", "t") as shot:
                shot.say("x")
                raise film.Stop("the join never completed")
        self.assertEqual("the join never completed", str(stop.exception))
        self.assertIn("the take's own trouble", " ".join(reel.said))

    def test_somebody_elses_recorder_is_not_this_shots_to_end(self):
        reel = Reel(busy=True)
        f, _ = self.film(reel)
        with self.assertRaises(film.Busy):
            with f.shot("join", "t"):
                self.fail("a shot began over somebody else's recording")
        self.assertEqual([("roll", "take-02")], reel.calls)

    def test_a_shot_that_wrote_nothing_down_is_not_kept(self):
        reel = Reel()
        f, _ = self.film(reel)
        with self.assertRaises(film.Stop):
            with f.shot("join", "t"):
                pass
        self.assertEqual(("wrap", "take-02", ""), reel.calls[-1])
        self.assertEqual(EARLIER, f.doc["shots"][1])


INVITE = "DGOJOIN1:abcDEF123+/=_.-xyz"


def pairing(done=True):
    """The phone's own screen of the join (dgo-extend's connect page, phoneMode, DGO-3799) with everything the shot
    looks for on it — and the invite's field, which the page never empties."""
    rows = [node("הרחבת הלשכה", (40, 240, 680, 280)), node("פתח", (500, 290, 680, 330), clickable="true"),
            node("חיבור הטלפון לעדר", (40, 340, 680, 380)),
            node("יש לי קוד להדבקה", (40, 390, 680, 430), clickable="true"),
            node(INVITE, (40, 450, 680, 600), "android.widget.EditText", focused="true"),
            node("חיבור", (40, 620, 680, 680), clickable="true"), node("להתחבר אל vps1?", (40, 700, 680, 740))]
    return page(*rows, *([node("הטלפון מחובר לעדר", (40, 840, 680, 880)),
                          node("ליישומים", (40, 900, 680, 940), clickable="true"),
                          node("ניהול הלשכה", (40, 960, 680, 1000), clickable="true")] if done else []))


class Stage(Phone):
    """A phone that also records: its recorder rolls, its takes are put away, and BACK leaves the pairing page."""

    def __init__(self, screens):
        super().__init__(screens)
        self.calls, self.film, self.covered_when_typed = [], None, None

    def room(self, limit=40.0, wait=900):
        return {"memory_pressure": 1.0, "load": 0.4}

    def wrap(self, take, keep=""):
        self.calls.append(("wrap", take, keep))
        return 9.0 if keep else 0.0

    def sh(self, line, timeout=60):
        if "screenrecord --time-limit" in line:
            return "rolling"
        if line.startswith("input text"):
            self.covered_when_typed = [m["box"] for m in self.film.cur.get("masks", [])]
        if "KEYCODE_BACK" in line:                 # it closes the keyboard first, and leaves the page only after
            if self.keyboard:
                self.keyboard = False
            else:
                self.screens = [page(node("ניהול יישומים", (40, 300, 680, 340)))]
        return super().sh(line, timeout)


class Join(Timed):
    class Args:
        setup_speed, hub, name = 4, "vps1", "phone-emu"

    def stage(self, screen):
        dev = Stage([screen])
        dev.size = (720, 1600)
        f = film.Film(tempfile.mkdtemp(), None, dev, {"shots": []})
        f.office = lambda argv, **how: (f"invite for phone-emu: {INVITE}", 1.0)
        dev.film = f
        return f, dev

    def test_the_whole_screen_is_covered_before_a_letter_of_the_invite_is_typed(self):
        f, dev = self.stage(pairing())
        film.join(f, self.Args)
        self.assertEqual([[0, 0, 720, 1600]], dev.covered_when_typed)
        self.assertEqual([f"input text {INVITE}"], dev.typed())
        self.assertNotIn("DGOJOIN1", json.dumps(written(f.work), ensure_ascii=False))
        self.assertEqual([("wrap", "take-01", "shot-01")], dev.calls)

    def test_the_shot_ends_only_once_no_field_is_left_on_the_screen(self):
        f, dev = self.stage(pairing())
        film.join(f, self.Args)
        self.assertEqual(2, len([line for line in dev.sent if "KEYCODE_BACK" in line]), "the keyboard, then the page")
        self.assertEqual([], dev.fields)
        self.assertNotIn("to", written(f.work)["shots"][0]["masks"][0])

    def test_a_join_that_stops_drops_its_take_and_names_how_the_invite_is_ended(self):
        f, dev = self.stage(pairing(done=False))
        with self.assertRaises(film.Stop) as stop:
            film.join(f, self.Args)
        self.assertIn("dgo via vps1 link join revoke", str(stop.exception))
        self.assertNotIn("DGOJOIN1", str(stop.exception))
        self.assertEqual([("wrap", "take-01", "")], dev.calls)
        self.assertEqual([], f.doc["shots"])


class Questions(Timed):
    def test_a_question_still_closing_is_neither_pressed_nor_counted_twice(self):
        def ask(words):
            return page(node(words, (40, 600, 680, 700)), node("Allow", (40, 900, 680, 980), clickable="true"))
        calls, log = ask("Allow the app to make and manage phone calls?"), ask("Allow it to access your call logs?")
        dev = Phone([calls, calls, log, page(node("שיחות", (40, 300, 680, 340)))])
        self.assertEqual(2, film.allowed(dev))
        self.assertEqual(2, len([line for line in dev.sent if line.startswith("input tap")]))

    def test_a_button_that_begins_above_its_rows_title_is_that_rows(self):
        # the boxes the device gave (2026-12-23): the button of «שיחות» begins 5 points above its title
        dev = Phone([page(node("הודעות SMS", (226, 516, 660, 552)), node("מאושר", (60, 529, 202, 609), clickable="true"),
                          node("שיחות", (214, 680, 660, 712)), node("לאשר", (60, 675, 190, 755), clickable="true"),
                          node("שליטה בטלפון", (214, 808, 660, 842)), node("לאשר", (60, 820, 190, 900), clickable="true"))])
        self.assertEqual((60, 675, 190, 755), dev.under("שיחות", "לאשר", 4, before=("שליטה בטלפון",))[2])
        self.assertEqual((60, 820, 190, 900), dev.under("שליטה בטלפון", "לאשר", 4)[2])
        with self.assertRaises(film.Stop):              # the first row's is given already: not the second row's
            dev.under("הודעות SMS", "לאשר", 4, before=("שיחות", "שליטה בטלפון"))

    def test_a_row_without_the_words_is_not_answered_with_the_next_rows(self):
        rows = page(node("הודעות SMS", (40, 300, 680, 340)), node("מאושר", (500, 300, 680, 340)),
                    node("שיחות", (40, 400, 680, 440)), node("לאשר", (500, 400, 680, 440), clickable="true"))
        dev = Phone([rows])
        with self.assertRaises(film.Stop):
            dev.under("הודעות SMS", "לאשר", 4, before=("שיחות", "שליטה בטלפון"))
        self.assertEqual((500, 400, 680, 440), dev.under("שיחות", "לאשר", 4, before=("שליטה בטלפון",))[2])


class Words(unittest.TestCase):
    def test_the_sessions_last_words_are_its_newest_answer_not_a_tools(self):
        events = [{"type": "assistant", "text": "אשלח את ההודעה."}, {"type": "tool.result", "text": "נשלח אל 5554"},
                  {"type": "assistant", "text": "נשלח, והצילום כאן."}, {"type": "turn.end"}]
        self.assertEqual("נשלח, והצילום כאן.", film.last_words(json.dumps({"id": "s", "events": events})))
        self.assertEqual("כן", film.last_words(json.dumps({"turns": [{"role": "assistant", "text": "כן"}]})))
        self.assertEqual("", film.last_words(json.dumps({"id": "s", "events": events[1:2]})))


class Shoot(Timed):
    class Machine:
        def __init__(self, sha):
            self.sha = sha

        def sh(self, script, timeout=120):
            return f"1048576\n{self.sha}\nPhysical size: 720x1600\nOverride size: 1080x1920\n"

    def run_shoot(self, work, sha, *more):
        dev = Phone([page(node("x"))])
        real = film.begin
        film.begin = lambda a: (self.Machine(sha), dev)
        self.addCleanup(setattr, film, "begin", real)
        return film.main(["shoot", "--host", "x", "--apk", "/there/app.apk", "--work", work, *more])

    def test_shots_are_not_added_to_the_film_of_another_apk(self):
        work = tempfile.mkdtemp()
        with open(os.path.join(work, "film.json"), "w", encoding="utf-8") as f:
            json.dump({"shots": [], "numbers": {}, "screen": [720, 1600],
                       "apk": {"name": "old.apk", "sha256": "a" * 64}}, f)
        ran, real = [], film.SHOTS
        film.SHOTS = [("first", lambda f, a: ran.append("first"))]
        self.addCleanup(setattr, film, "SHOTS", real)
        self.assertEqual(1, self.run_shoot(work, "b" * 64, "--only", "first"))
        self.assertEqual([], ran)

    def test_a_whole_shoot_starts_its_own_film_json_in_the_size_the_boxes_are_measured_in(self):
        work = tempfile.mkdtemp()
        with open(os.path.join(work, "film.json"), "w", encoding="utf-8") as f:
            json.dump({"shots": [{"id": "install"}], "apk": {"name": "old.apk", "sha256": "a" * 64}}, f)

        def stops(f, a):
            raise film.Stop("the first shot stopped")
        real = film.SHOTS
        film.SHOTS = [("install", stops)]
        self.addCleanup(setattr, film, "SHOTS", real)
        self.assertEqual(1, self.run_shoot(work, "b" * 64))
        doc = written(work)
        self.assertEqual(("b" * 64, [], [1080, 1920]), (doc["apk"]["sha256"], doc["shots"], doc["screen"]))


class Covers(unittest.TestCase):
    def test_a_cover_of_the_whole_screen_is_the_whole_band_and_holds_to_the_end(self):
        drawn = cut.covers({"masks": [{"from": 10.0, "box": [0, 0, 720, 1600]}]}, [720, 1600], 4)
        self.assertEqual("drawbox=x=0:y=500:w=1080:h=1780:color=black:t=fill:enable='gte(t,1.75)',", drawn)

    def test_a_box_is_scaled_and_moved_as_the_clip_is(self):
        # 1080×1920 in the 1080×1756 band is scaled by its height (0.915) and stands 46 px in: a box placed by its
        # width alone landed beside its field; a wide screen is scaled by its width, and stands down in the band
        shot = {"masks": [{"from": 10.0, "box": [100, 200, 500, 400]}]}
        self.assertEqual("drawbox=x=136:y=681:w=370:h=187:color=black:t=fill:enable='gte(t,7.00)',",
                         cut.covers(shot, [1080, 1920], 1))
        self.assertEqual("drawbox=x=66:y=1106:w=274:h=139:color=black:t=fill:enable='gte(t,7.00)',",
                         cut.covers(shot, [1600, 1200], 1))

    def test_a_shot_that_skips_its_beginning_moves_its_moments_and_its_covers_with_it(self):
        shot = {"id": "s", "dur": 30.0, "skip": 12.0, "speed": 2, "events": [{"t": 1.0}, {"t": 20.0}],
                "masks": [{"from": 25.0, "box": [0, 0, 10, 10]}, {"from": 5.0, "box": [0, 0, 10, 10]}]}
        got = cut.led(shot)
        self.assertEqual((18.0, [0.0, 8.0], [13.0, 0.0]),
                         (got["dur"], [e["t"] for e in got["events"]], [m["from"] for m in got["masks"]]))
        self.assertEqual([(0, 4.0), (1, 5.0)], cut.moments(got))
        plain = dict(shot, skip=0)
        self.assertIs(plain, cut.led(plain))
        with self.assertRaises(SystemExit):
            cut.led(dict(shot, skip=30.0))

    def test_no_cover_ends_inside_a_shot(self):
        drawn = cut.covers({"masks": [{"from": 2.0, "to": 5.0, "box": [0, 0, 10, 10]}]}, [720, 1600], 1)
        self.assertNotIn("between", drawn)


if __name__ == "__main__":
    unittest.main()
