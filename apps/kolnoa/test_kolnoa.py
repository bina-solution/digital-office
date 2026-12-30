"""«קולנוע» without a browser — the project layout, the CLI's JSON and exit codes, the timeline, the brand tokens, the
storyboard page and the animatic pipeline with the heavy steps faked.

    python3 apps/kolnoa/test_kolnoa.py        (standard library only; runs on the host)

The real renders are proven by the app itself (`./dgo kolnoa storyboard <slug>`, `animatic <slug>`); here
tools.python_in_render / ffmpeg are replaced by stand-ins that write the files the real steps write.
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cli  # noqa: E402
from kolnoa import hear, layout, midi, paper, sound, studio, timeline, tools, voice  # noqa: E402

BOARD = '''
from kolnoa import paper as P
def board():
    return {"title": "בדיקה", "panels": [{"name": "א", "tc": "0:00–0:05", "svg": P.frame(P.sky("night")), "action": "לילה"}]}
'''
ANIM = '''
from kolnoa import paper as P
from kolnoa.timeline import Timeline
def animatic():
    tl = Timeline()
    body = f'<svg viewBox="0 0 1920 1080">{P.defs()}<g style="{tl.A(tl.window(0, 5))}">{P.sky("dawn")}</g></svg>'
    return {"name": "animatic-T", "dur": 6, "body": body, "css": tl.css(), "score": {"bpm": 100, "sections": []},
            "sheet": [(0.5, "a"), (1.5, "b"), (2.5, "c"), (3.5, "d"), (4.5, "e"), (5.5, "f")]}
'''


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["KOLNOA_HOME"] = self.tmp.name
        os.environ["KOLNOA_MAX_LOAD"] = "1000"
        os.environ["KOLNOA_MAX_DISK"] = "100"

    def tearDown(self):
        self.tmp.cleanup()


class LayoutTest(Base):
    def test_new_makes_every_folder_and_stub(self):
        d = layout.new("film-a", "סרט", "A")
        p = Path(d["path"])
        for sub in layout.DIRS:
            self.assertTrue((p / sub).is_dir(), sub)
        for f in ("project.json", "brief.md", "bible/bible.md", "script/script.md", "voice/cast.yaml"):
            self.assertTrue((p / f).exists(), f)
        self.assertEqual(d["missing_dirs"], [])
        self.assertEqual(json.loads((p / "project.json").read_text())["title"], "סרט")

    def test_new_refuses_a_second_time_and_bad_names(self):
        layout.new("film-a")
        with self.assertRaises(FileExistsError):
            layout.new("film-a")
        for bad in ("", "A", "../x", "-x", "x" * 60, "שם"):
            with self.assertRaises(ValueError):
                layout.check_slug(bad)

    def test_projects_lists_only_projects(self):
        layout.new("b-film")
        layout.new("a-film")
        (Path(self.tmp.name) / "not-a-project").mkdir()
        self.assertEqual([p["slug"] for p in layout.projects()], ["a-film", "b-film"])


class CliTest(Base):
    def test_json_answers(self):
        code, out, _ = run_cli("project", "new", "lishka", "--title", "הלשכה", "--json")
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertEqual((doc["ok"], doc["op"], doc["data"]["slug"]), (True, "project.new", "lishka"))
        code, out, _ = run_cli("projects", "--json")
        self.assertEqual(json.loads(out)["data"][0]["title"], "הלשכה")
        code, out, _ = run_cli("status", "--json")
        self.assertEqual(code, 0)
        self.assertIn("capacity", json.loads(out)["data"])

    def test_refusals_and_usage(self):
        code, out, _ = run_cli("project", "show", "nothing-here", "--json")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        self.assertEqual(run_cli("project", "new", "Bad Name")[0], 1)
        self.assertEqual(run_cli("fly")[0], 2)
        self.assertEqual(run_cli("storyboard")[0], 2)
        self.assertEqual(run_cli("project", "new", "x1", "--title")[0], 2)
        self.assertEqual(run_cli()[0], 2)

    def test_storyboard_without_board_code_is_refused(self):
        run_cli("project", "new", "empty")
        code, out, _ = run_cli("storyboard", "empty", "--json")
        self.assertEqual(code, 1)
        self.assertIn("boards/board.py", json.loads(out)["error"])


class TimelineTest(unittest.TestCase):
    def test_keyframes_are_absolute(self):
        tl = timeline.Timeline()
        a = tl.K([(2.0, "opacity:0"), (4.0, "opacity:1")])
        self.assertEqual(a, "k1 2.000s linear 2.000s both")
        self.assertIn("0.000%{opacity:0", tl.css())
        self.assertIn("100.000%{opacity:1", tl.css())

    def test_window_hides_outside_and_may_start_before_zero(self):
        tl = timeline.Timeline()
        a = tl.window(0, 5, .3)
        self.assertTrue(re.match(r"k1 [\d.]+s linear -0\.320s both", a), a)
        self.assertIn("visibility:hidden", tl.css())

    def test_easing_goes_with_the_segment(self):
        tl = timeline.Timeline()
        tl.K([(0, "opacity:0|step-end"), (1, "opacity:1")])
        self.assertIn("animation-timing-function:step-end", tl.css())


class PaperTest(unittest.TestCase):
    def test_tokens_come_from_the_brand_file(self):
        t = paper.tokens()
        for k in ("x-navy", "x-teal", "x-amber", "x-logo"):
            self.assertRegex(t[k], r"^#[0-9a-fA-F]{6}$")
        self.assertIn("--x-teal:", paper.root_css())

    def test_drawings_name_roles_not_colours(self):
        src = (HERE / "kolnoa/paper.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{6}\b", src), [], "a hex colour in paper.py: use a token")

    def test_frame_is_one_svg_with_hebrew_rtl_text(self):
        svg = paper.frame(paper.text(960, 540, "שלום"))
        self.assertTrue(svg.startswith("<svg") and svg.endswith("</svg>"))
        self.assertIn('direction="rtl"', svg)


class PipelineTest(Base):
    def setUp(self):
        super().setUp()
        layout.new("t-film")
        self.p = Path(self.tmp.name) / "t-film"
        (self.p / "boards/board.py").write_text(BOARD, encoding="utf-8")
        (self.p / "shots/animatic.py").write_text(ANIM, encoding="utf-8")
        self.calls = []
        self._saved = (tools.python_in_render, tools.ffmpeg, tools.ffmpeg_stderr)

        def fake_py(script, args, work, step, needs=("playwright",)):
            self.calls.append((Path(script).name, [str(a) for a in args][:1]))
            a = [str(x) for x in args]
            if Path(script).name == "record.py":
                if a[0] == "still":
                    Path(a[2]).write_bytes(b"\xff\xd8 fake jpg")
                elif a[0] == "frames":
                    Path(a[2]).mkdir(parents=True, exist_ok=True)
                    (Path(a[2]) / "f00000.jpg").write_bytes(b"x")
                elif a[0] == "shots":
                    Path(a[2]).mkdir(parents=True, exist_ok=True)
                    for t in a[5].split(","):
                        (Path(a[2]) / f"s{int(round(float(t) * 1000)):06d}.jpg").write_bytes(b"x")
                return json.dumps({"ok": True, "frames": 150, "errors": []})
            (self.p / "music/stems").mkdir(parents=True, exist_ok=True)
            name = json.loads(Path(a[0]).read_text(encoding="utf-8"))["name"]
            (self.p / "music/stems" / f"{name}-premaster.wav").write_bytes(b"RIFF")
            return ""

        def fake_ff(args, work, step="encode"):
            Path(str(args[-1])).write_bytes(b"out")
            self.calls.append(("ffmpeg", [str(args[-1])]))
            return ""

        def fake_measure(args, work, step="measure"):
            self.calls.append(("measure", [str(args[1])]))
            return ('  Duration: 00:00:10.27, start: 0.000000, bitrate: 1151 kb/s\n'
                    '{\n"input_i" : "-16.02",\n"input_tp" : "-1.6",\n"input_lra" : "5",\n"input_thresh" : "-26",\n"target_offset" : "0.0"\n}')

        tools.python_in_render, tools.ffmpeg, tools.ffmpeg_stderr = fake_py, fake_ff, fake_measure
        self._mem = (tools.mem_available_mb, tools.MEMORY)
        tools.mem_available_mb = lambda: 64000          # the host's free memory is not what these tests measure

    def tearDown(self):
        tools.python_in_render, tools.ffmpeg, tools.ffmpeg_stderr = self._saved
        tools.mem_available_mb, tools.MEMORY = self._mem
        super().tearDown()

    def test_storyboard_writes_the_page_and_the_jpg(self):
        d = studio.storyboard("t-film")
        self.assertEqual(d["panels"], 1)
        html = (self.p / "boards/storyboard.html").read_text(encoding="utf-8")
        self.assertIn('dir="rtl"', html)
        self.assertIn("Heebo", html)
        self.assertTrue((self.p / "boards/storyboard.jpg").exists())

    def test_animatic_runs_every_step_and_cleans_its_frames(self):
        d = studio.animatic("t-film")
        steps = [c[0] for c in self.calls]
        self.assertEqual(steps[:2], ["record.py", "score.py"])
        self.assertIn("ffmpeg", steps)
        self.assertTrue(d["mp4"].endswith("master/animatic-T.mp4"))
        self.assertTrue(d["sheet"].endswith("master/animatic-T-sheet.jpg"))
        self.assertAlmostEqual(d["loudness_lufs"], -16.02)
        self.assertFalse((self.p / "edit/frames-animatic-T").exists())
        spec = json.loads((self.p / "music/animatic-T.json").read_text(encoding="utf-8"))
        self.assertEqual((spec["name"], spec["dur"]), ("animatic-T", 6.0))

    def test_master_lays_the_film_s_own_score_under_a_picture(self):
        work = Path(self.tmp.name) / "studio-work"
        (work / "renders").mkdir(parents=True)
        pic = work / "renders" / "clip-a.mp4"
        pic.write_bytes(b"picture")
        (self.p / "music/clip-a-master.json").write_text(json.dumps({"bpm": 96, "sections": [], "dur": 1}),
                                                         encoding="utf-8")
        os.environ["KOLNOA_WORK_DIR"] = str(work)
        try:
            code, out, _ = run_cli("master", "t-film", "/work/renders/clip-a.mp4", "--json")
        finally:
            del os.environ["KOLNOA_WORK_DIR"]
        d = json.loads(out)["data"]
        self.assertEqual(code, 0)
        self.assertEqual((d["name"], d["seconds_long"], d["loudness_lufs"]), ("clip-a-master", 10.27, -16.02))
        self.assertEqual((self.p / "shots/clip-a-master-picture.mp4").read_bytes(), b"picture")   # the containers see it
        spec = json.loads((self.p / "music/clip-a-master.json").read_text(encoding="utf-8"))
        self.assertEqual((spec["name"], spec["dur"], spec["bpm"]), ("clip-a-master", 10.27, 96))   # the picture's length
        self.assertIn(("ffmpeg", [str(self.p / "master/clip-a-master.mp4")]), self.calls)
        self.assertEqual((work / "renders/clip-a.mp4").read_bytes(), b"picture")        # the studio's render untouched
        self.assertEqual((work / "renders/clip-a-master.mp4").read_bytes(), b"out")     # the «קולנוע» screen plays it
        rec = json.loads((work / "renders/clip-a-master.json").read_text(encoding="utf-8"))
        self.assertEqual((rec["kind"], rec["ref"], rec["paid_calls"]), ("master", "t-film", 0))

    def test_a_master_never_replaces_the_studio_s_own_render(self):
        work = Path(self.tmp.name) / "studio-work"
        (work / "renders").mkdir(parents=True)
        (work / "renders/clip-c.mp4").write_bytes(b"picture")
        (work / "renders/clip-c.json").write_text(json.dumps({"render_s": 22.9}), encoding="utf-8")
        (self.p / "music/clip-c.json").write_text(json.dumps({"bpm": 96, "sections": []}), encoding="utf-8")
        os.environ["KOLNOA_WORK_DIR"] = str(work)
        try:
            d = studio.master("t-film", str(work / "renders/clip-c.mp4"), name="clip-c")
        finally:
            del os.environ["KOLNOA_WORK_DIR"]
        self.assertIn("the studio's own render", d["studio_error"])
        self.assertEqual((work / "renders/clip-c.mp4").read_bytes(), b"picture")
        self.assertEqual(json.loads((work / "renders/clip-c.json").read_text(encoding="utf-8")), {"render_s": 22.9})

    def test_a_store_that_cannot_take_the_master_is_said_not_fatal(self):
        work = Path(self.tmp.name) / "ro-work"
        (work / "renders").mkdir(parents=True)
        pic = Path(self.tmp.name) / "clip-b.mp4"
        pic.write_bytes(b"picture")
        (self.p / "music/clip-b-master.json").write_text(json.dumps({"bpm": 96, "sections": []}), encoding="utf-8")
        os.environ["KOLNOA_WORK_DIR"] = str(work)
        saved = studio.shutil.copyfile

        def read_only(a, b):
            if str(b).startswith(str(work)):
                raise OSError(30, "Read-only file system")
            return saved(a, b)
        studio.shutil.copyfile = read_only
        try:
            d = studio.master("t-film", str(pic))
        finally:
            studio.shutil.copyfile = saved
            del os.environ["KOLNOA_WORK_DIR"]
        self.assertTrue(d["mp4"].endswith("master/clip-b-master.mp4"))
        self.assertIn("Read-only file system", d["studio_error"])
        self.assertNotIn("studio", d)

    def test_master_needs_the_film_s_score_and_a_latin_name(self):
        pic = Path(self.tmp.name) / "x.mp4"
        pic.write_bytes(b"picture")
        with self.assertRaises(FileNotFoundError):
            studio.master("t-film", str(pic))
        with self.assertRaises(ValueError):
            studio.master("t-film", str(pic), name="סרט")
        with self.assertRaises(FileNotFoundError):
            studio.master("t-film", str(Path(self.tmp.name) / "none.mp4"))

    def test_the_longest_master_is_what_its_container_holds(self):
        pic = Path(self.tmp.name) / "long.mp4"
        pic.write_bytes(b"picture")
        (self.p / "music/long-master.json").write_text(json.dumps({"bpm": 96, "sections": []}), encoding="utf-8")
        saved = studio.picture_seconds
        studio.picture_seconds = lambda path, work: 300.0
        try:
            tools.MEMORY = "2g"                        # 160 s
            with self.assertRaisesRegex(ValueError, r"3–160 s .* KOLNOA_MEMORY=4g"):
                studio.master("t-film", str(pic))
            tools.MEMORY = "4g"                        # 320 s: the film is made
            self.assertEqual(studio.master("t-film", str(pic))["seconds_long"], 300.0)
            if not tools.have_module("numpy", "scipy"):   # in a container: the machine must have it free
                tools.mem_available_mb = lambda: 3000
                with self.assertRaisesRegex(tools.Refused, "4g container"):
                    studio.master("t-film", str(pic))
        finally:
            studio.picture_seconds = saved
        self.assertEqual((studio.memory_mb("2g"), studio.memory_mb("2048m"), studio.memory_mb("6")), (2048, 2048, 6144))

    def test_busy_machine_is_refused(self):
        os.environ["KOLNOA_MAX_LOAD"] = "0"
        with self.assertRaises(tools.Refused):
            studio.storyboard("t-film")


class ToolsTest(unittest.TestCase):
    def test_the_watchdog_kills_a_container_when_memory_runs_short(self):
        saved = tools.mem_available_mb
        tools.mem_available_mb = lambda: 100
        try:
            with self.assertRaises(tools.Refused) as e:
                tools.watched(["sleep", "2"], "voice", "kolnoa-test-none")
            self.assertIn("fell to 100 MB", str(e.exception))
        finally:
            tools.mem_available_mb = saved

    def test_a_missing_image_is_refused_not_pulled(self):
        saved = tools.have_image
        tools.have_image = lambda img: False
        try:
            with self.assertRaises(tools.Refused) as e:
                tools._docker("no-such-image:1", "true", [], [], "x")
            self.assertIn("nothing is pulled", str(e.exception))
        finally:
            tools.have_image = saved

    def test_containers_are_capped(self):
        saved = tools.have_image
        tools.have_image = lambda img: True
        try:
            cmd = tools._docker("img", "python3", ["a.py"], [("/tmp", "ro")], "step")
        finally:
            tools.have_image = saved
        self.assertEqual(cmd[cmd.index("--cpus") + 1], "2")
        self.assertEqual(cmd[cmd.index("--memory") + 1], "2g")
        self.assertNotIn("pull", cmd)


SCRIPT = """# בדיקה — תסריט

| # | זמן | שוט | מה רואים | קול / טקסט על המסך |
|---|---|---|---|---|
| 1 | 0:00–0:12 | לילה | העיר ישנה | מספר: «אחת עשרה וארבעים בלילה. כל העיר ישנה — חוץ מחלון אחד.» |
| 2 | 0:12–0:22 | טלפון | משה ליד השולחן | משה (ממלמל): «כן, מכולת הגפן? רגע — יש לי עוד קו.» |
| 3 | 0:22–0:30 | שקט | בוקר | (ציפורים בלבד) |
| 4 | 0:30–0:40 | משלוח | ארגזים | נועה: «שלושים קוטג׳?!» · מספר: «וככה, כל שבוע מחדש.» |
"""


class SoundTest(Base):
    """the sound room with its containers faked: lines from the script, the jobs it hands the audio image, the mixes"""
    def setUp(self):
        super().setUp()
        layout.new("t-film")
        self.p = (Path(self.tmp.name) / "t-film").resolve()
        (self.p / "script/script.md").write_text(SCRIPT, encoding="utf-8")
        self.calls = []
        self._saved = (tools.python_in_audio, tools.ffmpeg, tools.ffmpeg_stderr)

        def fake_audio(script, args, work, step, extra_ro=(), rw_models=False):
            a = [str(x) for x in args]
            self.calls.append((Path(script).name, step, a))
            if Path(script).name == "voice.py" and a[0] == "convert":
                return json.dumps({"ok": True, "file": "x"}), {}
            if Path(script).name == "voice.py":
                ln = json.loads(Path(a[1]).read_text(encoding="utf-8"))["line"]
                f = Path(a[2]) / f"line-{ln['id']}.wav"
                f.write_bytes(b"RIFF")
                return json.dumps({"ok": True, "id": ln["id"], "speaker": ln["speaker"], "text": ln["text"], "wav": str(f),
                                   "seconds": 3.0, "cgroup_peak_mb": 1500}, ensure_ascii=False), {"need_mb": 1, "available_mb": 2}
            raw = Path(a[1]) / f"{a[3]}-raw.wav"
            raw.write_bytes(b"RIFF")
            return json.dumps({"ok": True, "mid": str(Path(a[1]) / f"{a[3]}.mid"), "raw": str(raw), "bpm": 84}), {}

        def fake_ff(args, work, step="encode"):
            Path(str(args[-1])).write_bytes(b"out")
            self.calls.append(("ffmpeg", step, [str(x) for x in args]))
            return ""

        def fake_measure(args, work, step="measure"):
            return '{\n"input_i" : "-16.0",\n"input_tp" : "-1.6",\n"input_lra" : "5",\n"input_thresh" : "-26",\n"target_offset" : "0.0"\n}'

        tools.python_in_audio, tools.ffmpeg, tools.ffmpeg_stderr = fake_audio, fake_ff, fake_measure

    def tearDown(self):
        tools.python_in_audio, tools.ffmpeg, tools.ffmpeg_stderr = self._saved
        super().tearDown()

    def test_script_lines_are_read_from_the_shot_table(self):
        lines = sound.script_lines("t-film")
        self.assertEqual([x["id"] for x in lines], ["1", "2", "4", "4b"])
        self.assertEqual(lines[1]["speaker"], "משה")           # «(ממלמל)» is direction, not a name
        self.assertTrue(lines[0]["narrator"])
        self.assertEqual(lines[0]["text"], "אחת עשרה וארבעים בלילה. כל העיר ישנה — חוץ מחלון אחד.")
        with self.assertRaises(ValueError):
            sound.pick("t-film", ["3"])                         # a row with no spoken line

    def test_voice_runs_one_container_per_line_and_joins_them(self):
        saved = tools.MODELS
        tools.MODELS = Path(self.tmp.name) / "models"
        try:
            d = sound.voice("t-film", ["1", "2"], join="sample")
        finally:
            tools.MODELS = saved
        runs = [c for c in self.calls if c[0] == "voice.py"]
        self.assertEqual([c[2][0] for c in runs], ["convert", "line", "line"])      # prepared once, then one run per line
        jobs = [json.loads(Path(c[2][1]).read_text(encoding="utf-8"))["line"] for c in runs[1:]]
        self.assertEqual([x["speaker"] for x in jobs], ["מספר", "מספר"])            # the narrator reads both
        self.assertTrue(all("audio_prompt" not in x for x in jobs))                  # never a cloned voice
        self.assertTrue(d["joined_mp3"].endswith("voice/sample.mp3"))
        self.assertEqual([x["source_speaker"] for x in d["lines"]], ["מספר", "משה"])
        self.assertEqual(d["peak_mb"], 1500)

    def test_hear_needs_the_voiced_file_first(self):
        with self.assertRaises(FileNotFoundError):
            sound.hear("t-film", ["1"])
        (self.p / "voice/line-1.wav").write_bytes(b"RIFF")
        said = "אחת עשרה וארבעים בלילה. כל העיר ישנה חוץ מחלון אחת."      # one word of ten is not the script's
        with mock.patch.object(hear.subprocess, "run", return_value=mock.Mock(
                returncode=0, stdout=json.dumps({"text": said, "model": {"name": "ivrit", "revision": "r"}}), stderr="")) as asked:
            d = sound.hear("t-film", ["1"])
        cmd = asked.call_args[0][0]
        self.assertEqual(cmd[2:5], ["hear", "transcribe", str(self.p / "voice/line-1.wav")])     # the DGO's own ears
        self.assertEqual((d["wer_pct"], d["model"], d["items"][0]["diff"]), (10.0, "ivrit", ["אחד→אחת"]))
        self.assertEqual(json.loads((self.p / "voice/hear.json").read_text(encoding="utf-8"))["wer_pct"], 10.0)

    def test_hear_says_why_when_it_was_not_heard(self):
        (self.p / "voice/line-1.wav").write_bytes(b"RIFF")
        with mock.patch.object(hear.subprocess, "run", return_value=mock.Mock(
                returncode=3, stdout="", stderr="hear: «שמע» does not run on this office")):
            with self.assertRaisesRegex(tools.Refused, "does not run on this office"):
                sound.hear("t-film", ["1"])
        self.assertFalse((self.p / "voice/hear.json").exists())

    def test_music_is_a_cue_at_minus_16(self):
        (self.p / "music/animatic-T.json").write_text(json.dumps({"bpm": 84, "sections": [{"bar": 0, "chords": ["Bm"]}]}),
                                                     encoding="utf-8")
        d = sound.music("t-film", 20)
        self.assertTrue(d["wav"].endswith("music/cue-20s.wav") and d["mp3"].endswith("music/cue-20s.mp3"))
        self.assertAlmostEqual(d["loudness_lufs"], -16.0)
        enc = [c for c in self.calls if c[0] == "ffmpeg" and c[2][-1].endswith("cue-20s.wav")][0][2]
        self.assertIn("I=-16", enc[enc.index("-af") + 1])
        with self.assertRaises(ValueError):
            sound.music("t-film", 2)

    def test_voiceover_copies_the_video_and_never_overlaps_lines(self):
        for i in ("1", "2"):
            (self.p / f"voice/line-{i}.wav").write_bytes(b"RIFF")
        (self.p / "voice/voice.json").write_text(json.dumps({"lines": [{"id": "1", "seconds": 3.0}, {"id": "2", "seconds": 3.0}]}),
                                                 encoding="utf-8")
        (self.p / "master/animatic-T.mp4").write_bytes(b"mp4")
        (self.p / "voice/timing.json").write_text(json.dumps(
            {"animatic": "animatic-T", "dur": 10, "lines": [{"id": "1", "t": 0.5}, {"id": "2", "t": 1.0}]}), encoding="utf-8")
        d = sound.voiceover("t-film")
        self.assertEqual([x["t"] for x in d["lines"]], [0.5, 3.75])          # 0.5 + 3.0 s + 0.25 s
        last = [c for c in self.calls if c[0] == "ffmpeg"][-1][2]
        self.assertEqual(last[last.index("-c:v") + 1], "copy")
        self.assertTrue(d["mp4"].endswith("master/animatic-T-voice.mp4"))

    def test_voiceover_with_a_cue_the_effects_an_out_name_and_subtitles(self):
        for i in ("1", "4b"):
            (self.p / f"voice/line-{i}.wav").write_bytes(b"RIFF")
            (self.p / f"voice/line-{i}.json").write_text(json.dumps({"seconds": 2.0}), encoding="utf-8")
        (self.p / "master/film-T-picture.mp4").write_bytes(b"mp4")
        (self.p / "music/cue-10s.wav").write_bytes(b"RIFF")
        (self.p / "music/stems").mkdir(parents=True, exist_ok=True)
        (self.p / "music/stems/film-T-picture-sfx.wav").write_bytes(b"RIFF")
        (self.p / "voice/timing.json").write_text(json.dumps(
            {"animatic": "film-T-picture", "out": "film-T", "dur": 10, "music": "cue-10s", "sfx": True,
             "lines": [{"id": "1", "t": 0.5}, {"id": "4b", "t": 6.0}]}), encoding="utf-8")
        d = sound.voiceover("t-film")
        self.assertTrue(d["mp4"].endswith("master/film-T.mp4") and d["srt"].endswith("master/film-T.srt"))
        mix = [c for c in self.calls if c[0] == "ffmpeg" and c[2][-1].endswith("film-T-premaster.wav")][0][2]
        self.assertIn(str(self.p / "music/cue-10s.wav"), mix)                      # the cue is the bed …
        self.assertIn(str(self.p / "music/stems/film-T-picture-sfx.wav"), mix)    # … with the effects under it
        self.assertNotIn("[0:a]", mix[mix.index("-filter_complex") + 1])          # the animatic's own sound is not used
        srt = Path(d["srt"]).read_text(encoding="utf-8")
        self.assertIn("00:00:00,500 --> 00:00:02,900", srt)                       # 0.5 + 2.0 s + 0.4 s
        self.assertIn("וככה, כל שבוע מחדש.", srt)

    def test_say_json_reaches_the_job_and_a_change_re_voices_only_its_lines(self):
        saved = tools.MODELS
        tools.MODELS = Path(self.tmp.name) / "models"
        try:
            (self.p / "voice/say.json").write_text(json.dumps(
                {"lexicon": {"מכולת": "מַכּוֹלֶת"}, "lines": {"1": {"seed": 3}}}, ensure_ascii=False), encoding="utf-8")
            sound.voice("t-film", ["1", "2"])
            jobs = {c[2][1].split("job-")[1]: json.loads(Path(c[2][1]).read_text(encoding="utf-8"))["line"]
                    for c in self.calls if c[0] == "voice.py" and c[2][0] == "line"}
            self.assertEqual(jobs["1.json"].get("seed"), 3)
            self.assertNotIn("lexicon", jobs["1.json"])                           # line 1 has no such word
            self.assertEqual(jobs["2.json"]["lexicon"], {"מכולת": "מַכּוֹלֶת"})
            self.calls.clear()
            sound.voice("t-film", ["1", "2"])                                      # nothing changed: both kept
            self.assertFalse([c for c in self.calls if c[0] == "voice.py" and c[2][0] == "line"])
            (self.p / "voice/say.json").write_text(json.dumps(
                {"lexicon": {"מכולת": "מְכֹלֶת"}, "lines": {"1": {"seed": 3}}}, ensure_ascii=False), encoding="utf-8")
            sound.voice("t-film", ["1", "2"])                                      # only line 2 has the changed word
            self.assertEqual([c[2][1].split("job-")[1] for c in self.calls if c[0] == "voice.py" and c[2][0] == "line"], ["2.json"])
        finally:
            tools.MODELS = saved

    def test_all_names_every_spoken_line(self):
        self.assertEqual([x["id"] for x in sound.pick("t-film", ["all"])], ["1", "2", "4", "4b"])


class AudioPartsTest(unittest.TestCase):
    """the pure parts of the in-image scripts (no torch, no whisper): text for the voice, the word error, the MIDI"""
    def test_lexicon_replaces_whole_words_and_keeps_punctuation(self):
        out, used = voice.apply_lexicon("כֵּן, מְכֹּולֶת הַגֶּפֶן? עֵר.", {"מכולת": "מַכּוֹלֶת", "ער": "עֶר", "גפן": "x"})
        self.assertEqual(out, "כֵּן, מַכּוֹלֶת הַגֶּפֶן? עֶר.")                # «הגפן» is not «גפן»
        self.assertEqual(used, ["מכולת", "ער"])

    def test_speakable_and_plain_niqqud(self):
        self.assertEqual(voice.speakable("«שלושים קוטג׳?!» — כן…"), "שלושים קוטג'?!, כן.")
        pointed = "בַּ|לַּ֫יְלָה וְֽ|אַרְבָּעִים כׇּל"
        self.assertEqual(voice.plain_niqqud(pointed), "בַּלַּיְלָה וְאַרְבָּעִים כׇּל")

    def test_word_error(self):
        e, n, ops = hear.wer("דני, בעל מאפייה קטנה, נרדם על החשבוניות. שוב.", "דני בעל מאפיה קטנה נרדם על החשבוניות שוב")
        self.assertEqual((e, n), (1, 8))
        self.assertEqual(ops, ["מאפייה→מאפיה"])
        self.assertEqual(hear.wer("אַחַת עֶשְׂרֵה", "אחת עשרה")[0], 0)     # niqqud never counts

    def test_midi_file_is_well_formed(self):
        spec = {"bpm": 84, "sections": [{"bar": 0, "chords": ["Bm", "G", "Em7", "Asus"], "arp": "ep", "kit": ["hat", "kick"]},
                                        {"bar": 4, "chords": ["D", "A"], "arp": "marimba"}]}
        s, beats = midi.cue(spec, 20)
        b = s.bytes()
        self.assertEqual(b[:4], b"MThd")
        self.assertEqual(b[14:18], b"MTrk")
        self.assertEqual(int.from_bytes(b[18:22], "big"), len(b) - 22)
        self.assertTrue(b.endswith(b"\xff\x2f\x00"))
        self.assertAlmostEqual(beats, 28.0)
        ons = [e for e in s.ev if e[2][0] & 0xF0 == 0x90]
        offs = [e for e in s.ev if e[2][0] & 0xF0 == 0x80]
        self.assertEqual(len(ons), len(offs))
        self.assertLessEqual(max(e[0] for e in s.ev), int(beats * midi.PPQ))   # nothing rings past the cue

    def test_midi_harmony_is_the_synthesizer_s(self):
        src = (HERE / "kolnoa/synth.py").read_text(encoding="utf-8")
        for name, (pv, root, tones) in midi.CH.items():
            self.assertIn(f'"{name}": ({pv}, {root}, {tones})', src)


class FloorTest(unittest.TestCase):
    """its floor in Sky City (montage/floor.py) and the frames of its films, ffmpeg faked"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        sys.path.insert(0, str(HERE / "montage"))
        self.addCleanup(sys.path.remove, str(HERE / "montage"))
        import floor
        import om
        self.floor, self.om = floor, om
        for mod, k, v in ((om, "RENDERS", Path(self.tmp.name)), (floor, "POSTERS", Path(self.tmp.name, "posters")), (floor, "BARE", {}), (om, "MEASURED", {})):
            p = mock.patch.object(mod, k, v)
            p.start()
            self.addCleanup(p.stop)

    def film(self, name, at, **record):
        f = self.om.RENDERS / f"{name}.mp4"
        f.write_bytes(b"film")
        if record:
            f.with_suffix(".json").write_text(json.dumps(record), encoding="utf-8")
        os.utime(f, (at, at))

    def test_the_finished_films_stand_on_it_the_newest_on_the_screen(self):
        self.film("a", 100, kind="master", ref="r1", title="הראשון")
        self.film("b-1", 200, kind="master", ref="r2", title="השני")
        self.film("b-2", 300, kind="master", ref="r2", title="השני")
        self.film("part", 400, title="חלק")                # not finished, and one with no record: neither is a film
        self.film("loose", 500)
        d = self.floor.world()
        by = {r["i"]: r for r in d["floor"]}
        self.assertEqual((by["screen"]["path"], by["screen"]["name"], by["screen"]["pics"]), ("/film/b-2", "השני", ["/posters/b-2.webp", "/posters/b-1.webp"]))
        self.assertEqual([r["path"] for i, r in by.items() if i.startswith("film-")], ["/film/a"])
        self.assertEqual(len(by), len(d["floor"]), "two things of one name")
        own = {s["id"] for s in d["shapes"]}
        self.assertTrue(all(i.startswith("kolnoa-") for i in own))
        self.assertLessEqual({r["p"] for r in d["floor"] if r["p"].startswith("kolnoa-")} | {p["on"] for p in d["pieces"] if p["on"].startswith("kolnoa-")}, own)
        for r in d["floor"]:
            self.assertTrue(abs(r["x"]) <= 17 and abs(r["z"]) <= 11.6, r)

    def test_a_studio_with_no_film_yet_has_its_sets(self):
        by = {r["i"]: r for r in self.floor.world()["floor"]}
        self.assertIn("text", by["screen"])
        self.assertIn("green", by)

    def test_a_frame_is_taken_once_and_only_of_a_film(self):
        self.film("a", 100, kind="master", ref="r1", title="הראשון")
        ran = []

        def ffmpeg(cmd, **_):
            ran.append(cmd[cmd.index("-ss") + 1])
            if ran[-1] != "12":                            # this film is shorter than that: nothing is written
                Path(cmd[-1]).write_bytes(b"RIFF")
            return mock.Mock(returncode=0)
        with mock.patch.object(self.floor.subprocess, "run", ffmpeg):
            self.assertEqual(self.floor.poster("a"), self.floor.POSTERS / "a.webp")
            self.floor.poster("a")
            self.assertEqual(ran, ["12", "4"])
            for bad in ("nobody", "../a", "/etc/passwd", ""):
                self.assertIsNone(self.floor.poster(bad))
            with self.floor.ONE:                           # another film's frame is being taken: what is there comes at once
                self.assertEqual(self.floor.poster("a"), self.floor.POSTERS / "a.webp")

    def test_half_a_frame_is_never_a_frame_and_a_film_without_one_is_tried_once(self):
        self.film("a", 100, kind="master", title="הראשון")
        self.floor.POSTERS.mkdir()
        (self.floor.POSTERS / ".a.part.webp").write_bytes(b"cut off")
        with mock.patch.object(self.floor.subprocess, "run", return_value=mock.Mock(returncode=0)) as ran:
            self.assertEqual([self.floor.poster("a"), self.floor.poster("a")], [None, None])
            self.assertEqual(ran.call_count, 3)
            os.utime(self.om.RENDERS / "a.mp4", (200, 200))      # it was rendered again
            self.floor.poster("a")
            self.assertEqual(ran.call_count, 6)
        self.assertEqual(list(self.floor.POSTERS.iterdir()), [])

    def test_a_film_is_measured_once(self):
        self.film("a", 100, kind="master", title="הראשון")
        with mock.patch.object(self.om, "probe", side_effect=[{"error": "busy"}, {"seconds": 3}]) as probe:
            self.assertEqual([self.om.renders()[0]["measures"] for _ in range(3)], [{"error": "busy"}, {"seconds": 3}, {"seconds": 3}])
            self.assertEqual(probe.call_count, 2)

    def test_the_container_has_every_file_the_server_reads(self):
        compose = (HERE / "docker-compose.yml").read_text(encoding="utf-8")
        for name in ("server.py", "om.py", "floor.py"):
            self.assertIn(f"./montage/{name}:/opt/dgo/{name}:ro", compose)


if __name__ == "__main__":
    unittest.main(verbosity=1)
