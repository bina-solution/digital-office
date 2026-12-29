#!/usr/bin/env python3
"""ComfyUI's recipes, with no ComfyUI: the graphs are whole, the options are known ones, and a stand-in engine takes a
picture through the app's own doors.  python3 apps/comfyui/tests/test_app.py   (aiohttp and Pillow for the second half)"""
import asyncio
import io
import json
import pathlib
import sys
import tempfile
import unittest

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
sys.dont_write_bytecode = True
import recipes  # noqa: E402

try:
    import aiohttp  # noqa: F401
    import PIL  # noqa: F401
    import yarl
    HERE = True
except ImportError:
    HERE = False


class Graphs(unittest.TestCase):
    def every(self):
        for r in recipes.RECIPES:
            sets = [{}]
            for o in r["options"]:
                sets = [dict(s, **{o["id"]: c[0]}) for s in sets for c in o["choices"]]
            for s in sets:
                yield r, s, recipes.graph(r["id"], "in.png", 640, 480, s, "job")

    def test_every_link_names_a_node_and_one_node_saves(self):
        seen = 0
        for r, s, g in self.every():
            with self.subTest(recipe=r["id"], options=s):
                for n in g.values():
                    for v in n["inputs"].values():
                        if isinstance(v, list):
                            self.assertIn(v[0], g)
                self.assertEqual([n["class_type"] for n in g.values()].count("SaveImage"), 1)
                self.assertEqual(g["1"]["inputs"]["image"], "in.png")
            seen += 1
        self.assertEqual(seen, 7)

    def test_the_models_named_are_the_models_in_the_image(self):
        have = {line.split()[1].split("/")[-1] for line in (APP / "models.txt").read_text().splitlines()
                if line and not line.startswith("#")}
        used = {v for _, _, g in self.every() for n in g.values() for v in n["inputs"].values()
                if isinstance(v, str) and v.endswith((".pth", ".safetensors"))}
        self.assertEqual(used, have)

    def test_options(self):
        up = recipes.BY_ID["up"]
        self.assertEqual(recipes.choices(up, {}), {"scale": "4", "model": "fast"})
        with self.assertRaises(ValueError):
            recipes.choices(up, {"scale": "9"})

    def test_what_waits_has_no_way_to_run(self):
        self.assertTrue(all("id" not in w for w in recipes.WAITING))


@unittest.skipUnless(HERE, "no aiohttp or Pillow here: run it in the app's image")
class Doors(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import server
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        self.server, self.dir = server, tempfile.TemporaryDirectory()
        root = pathlib.Path(self.dir.name)
        server.DATA, server.IMAGES, server.INPUT, server.THUMBS = root, root / "output", root / "input", root / "thumbs"
        server.free_mb, server.IDLE_S = (lambda: 1 << 20), 4       # 4: the watch looks every second
        self.asked, self.fail, self.queue = [], False, []

        async def prompt(req):
            from PIL import Image
            g = (await req.json())["prompt"]
            self.asked.append(g)
            Image.open(server.INPUT / g["1"]["inputs"]["image"]).save(server.IMAGES / "made_00001_.png")
            return web.json_response({"prompt_id": "p"})

        async def history(_):
            status = {"status_str": "error", "messages": [["execution_error", {"exception_message": "no"}]]} if self.fail \
                else {"status_str": "success", "completed": True}
            return web.json_response({"p": {"status": status, "outputs": {"9": {"images": [{"filename": "made_00001_.png"}]}}}})

        async def echo(req):
            return web.Response(text=req.raw_path)

        async def queue(_):
            return web.json_response({"queue_running": self.queue, "queue_pending": []})

        far = web.Application()
        far.add_routes([web.post("/api/prompt", prompt), web.get("/api/history/p", history),
                        web.get("/api/userdata/{f}", echo), web.get("/api/queue", queue),
                        web.get("/api/system_stats", lambda _: web.json_response({}))])
        self.far = TestServer(far)
        await self.far.start_server()
        server.ENGINE = str(self.far.make_url("")).rstrip("/")
        server.DRIVE = "http://127.0.0.1:9"
        app = server.make()

        async def up(_):
            app["engine"].proc = type("P", (), {"returncode": None, "terminate": lambda s: setattr(s, "returncode", 0),
                                                "wait": lambda s: asyncio.sleep(0)})()
        app["engine"].up = up
        self.app, self.c = app, TestClient(TestServer(app))
        await self.c.start_server()

    async def asyncTearDown(self):
        await self.c.close()
        await self.far.close()
        self.dir.cleanup()

    def form(self, size=(64, 48), **words):
        from aiohttp import FormData
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", size, "red").save(b, "PNG")
        f = FormData()
        for k, v in words.items():
            f.add_field(k, v)
        f.add_field("image", b.getvalue(), filename="א.png")
        return f

    async def end(self, r):
        job = await r.json()
        for _ in range(100):
            job = await (await self.c.get("/api/jobs/" + job["id"])).json()
            if job["state"] in ("done", "failed"):
                return job
            await asyncio.sleep(0.05)
        self.fail("no end")

    async def test_a_picture_goes_in_and_a_result_comes_out(self):
        r = await self.c.post("/api/run", data=self.form(recipe="clean", ground="none"))
        self.assertEqual(r.status, 202)
        job = await self.end(r)
        self.assertEqual((job["state"], job["size"]), ("done", [64, 48]))
        self.assertFalse(job["drive"]["ok"], "a drive that is off is said, and the result is here")
        self.assertEqual((await self.c.get("/" + job["url"] + "?w=320")).status, 200)
        self.assertEqual(list(self.server.INPUT.glob("in-*")), [], "the picture sent in is not kept")
        self.assertIn("JoinImageWithAlpha", [n["class_type"] for n in self.asked[0].values()])

    async def test_a_big_photo_is_made_smaller_for_one_and_refused_by_the_other(self):
        job = await self.end(await self.c.post("/api/run", data=self.form((3000, 1500), recipe="clean")))
        self.assertEqual(job["from"], [1600, 800])
        r = await self.c.post("/api/run", data=self.form((3000, 1500), recipe="up"))
        self.assertEqual(r.status, 400)
        self.assertIn("3000×1500", (await r.json())["error"])

    async def test_a_graph_that_fails_is_a_job_that_failed(self):
        self.fail = True
        job = await self.end(await self.c.post("/api/run", data=self.form(recipe="up")))
        self.assertEqual(job["state"], "failed")
        self.assertIn("no", job["error"])

    async def test_refusals(self):
        self.assertEqual((await self.c.post("/api/run", data=self.form(recipe="film"))).status, 404)
        self.assertEqual((await self.c.post("/api/run", data=self.form(recipe="up", scale="9"))).status, 400)
        self.assertEqual((await self.c.get("/images/..%2Finput%2Fx.png")).status, 404)
        self.server.free_mb = lambda: 100
        self.assertEqual((await self.c.post("/api/run", data=self.form(recipe="up"))).status, 429)
        r = await self.c.post("/api/run", data=self.form(recipe="up"), headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status, 403, "another site's page pressed the button")

    async def test_the_editor_is_not_reached_while_the_engine_rests(self):
        self.assertEqual((await self.c.get("/graph/")).status, 503)
        self.assertEqual((await self.c.get("/healthz")).status, 200)

    async def test_an_editors_address_reaches_the_engine_as_it_was_written(self):
        await self.app["engine"].up(None)
        r = await self.c.get(yarl.URL("/graph/api/userdata/workflows%2Fa%26b.json?x=1%262", encoded=True))
        self.assertEqual(await r.text(), "/api/userdata/workflows%2Fa%26b.json?x=1%262")

    async def test_the_engine_rests_only_when_nothing_runs_in_it(self):
        e, self.server.IDLE_S = self.app["engine"], 0
        await e.up(None)
        self.queue = [1]
        self.assertTrue(e.idle() and await e.works(self.app["http"]))
        self.queue = []
        self.assertFalse(await e.works(self.app["http"]))
        await asyncio.sleep(1.4)
        self.assertFalse(e.alive(), "an idle engine stayed up")

    async def test_the_graph_for_the_editor(self):
        g = await (await self.c.get("/api/recipes/clean/graph?image=a.png&width=30&height=20")).json()
        self.assertEqual((g["1"]["inputs"]["image"], g["4"]["inputs"]["width"]), ("a.png", 30))


if __name__ == "__main__":
    unittest.main(verbosity=2)
