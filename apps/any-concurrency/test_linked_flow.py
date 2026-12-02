#!/usr/bin/env python3
"""test_linked_flow — a linked office's event stream is a lane of its own in «כל מקביל» (DGO-1885).

The owner, msg 946: «תדאג שיראו שם את כל האפלקציות כולל אתרים, פגישות, משימות». Sites, meetings and mail run on vps1,
so the office he opens never held them. What is asked:
  · every `remote.<office>.any-concurrency.json` in the registry is one lane `flow.<office>`, read through its door
    as `/api/spans?sources=flow`; a file that is not one, does not parse or names no door/office is skipped;
  · the seed asks the window; a delta asks a short window (`hours`), never `since`, which that door does not know;
  · its ids are prefixed with the lane, so an app on both offices cannot overwrite the other's row;
  · a door that refuses this office (401) is said in the lane's health and asked again only after
    LINKED_REFUSED_RETRY_S, not every 15 s;
  · /api/spans answers the lane from the ring, never through the link;
  · /api/names names the lane by the office's label and its apps by their own names, this office's first.
Run: python3 apps/any-concurrency/test_linked_flow.py   (in the app's image: it imports app.py, aiodocker, FastAPI)
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path

from aiohttp import web

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("any_concurrency_app", HERE / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
import app_names as an  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def remote(office: str, app_id: str, base: str, name: str, label: str) -> dict:
    return {"id": f"{app_id}.{office}", "app": app_id, "alias": app_id, "name": name,
            "door": {"base": base, "host": f"{app_id}.localhost"},
            "remote": {"office": office, "label": {"he": label, "en": label}}}


def registry(folder: Path, base: str) -> None:
    (folder / "office.apps.json").write_text(json.dumps({"apps": [
        {"app": "computers", "alias": "computers", "name": "מחשבים", "service": "computers"}]}), encoding="utf-8")
    for doc in (remote("vps1", "any-concurrency", base, "כל מקביל", "שרת פיתוח בינה סלושנס"),
                remote("dell", "any-concurrency", "http://any-concurrency.dell:9004", "כל מקביל", "Dell"),
                remote("vps1", "sites", "http://sites.vps1:9003", "אתרים", "שרת פיתוח בינה סלושנס"),
                remote("vps1", "computers", "http://computers.vps1:9003", "מחשבים של vps1", "שרת פיתוח בינה סלושנס")):
        (folder / f"remote.{doc['remote']['office']}.{doc['app']}.json").write_text(json.dumps(doc), encoding="utf-8")
    (folder / "remote.broken.any-concurrency.json").write_text("{", encoding="utf-8")
    (folder / "remote.oddtypes.any-concurrency.json").write_text(json.dumps(
        {"door": "http://x:1", "remote": "oddtypes"}), encoding="utf-8")   # read at import: must not raise
    (folder / "remote.nodoor.any-concurrency.json").write_text(json.dumps({"remote": {"office": "nodoor"}}),
                                                               encoding="utf-8")


async def main() -> None:
    asked: list[dict] = []
    refuse = {"on": False}
    still_open: list[dict] = []                     # bars the other office still reports running

    async def spans(request: web.Request) -> web.Response:
        asked.append(dict(request.query))
        if refuse["on"]:
            return web.Response(status=401)
        now = int(time.time() * 1000)
        return web.json_response([
            {"id": "flow:sites:1-0", "src": "flow", "svc": "sites", "label": "אתר עודכן", "status": "success",
             "s": now - 1000, "e": now - 1000},
            {"id": "flow:computers:2-0", "src": "flow", "svc": "computers", "label": "פקודה", "status": "success",
             "s": now - 500, "e": now - 400}] + still_open)

    web_app = web.Application()
    web_app.router.add_get("/api/spans", spans)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        registry(folder, base)

        # the lanes come from the registry: one per linked «כל מקביל», nothing else
        got = app._linked_flow_sources(tmp)
        check([s.src for s in got] == ["flow.dell", "flow.vps1"], f"one lane per linked office ({[s.src for s in got]})")
        vps1 = next(s for s in got if s.office == "vps1")
        check(vps1.url == f"{base}/api/spans?sources=flow", f"read through its door ({vps1.url})")

        # the seed asks the window, a delta a short window, never `since`
        rows = await app._fetch_span_source(vps1, hours=24)
        check(asked[-1].get("hours") == "24" and asked[-1].get("sources") == "flow" and "since" not in asked[-1],
              f"seed: the 24 h window of its flow ({asked[-1]})")
        await app._fetch_span_source(vps1, since_ms=int(time.time() * 1000) - 120_000)
        h = float(asked[-1].get("hours", "0"))
        check("since" not in asked[-1] and 0.03 <= h <= 0.04 and asked[-1].get("sources") == "flow",
              f"delta: the last ~2 minutes as a window, no `since` ({asked[-1]})")
        await app._fetch_span_source(vps1, since_ms=int(time.time() * 1000) - 20 * 86_400_000)
        check(asked[-1].get("hours") == f"{app.LINKED_SEED_H:g}",
              f"after a 20-day outage the window is a seed again, never past the door's limit ({asked[-1]})")
        check([r["id"] for r in rows] == ["flow.vps1:flow:sites:1-0", "flow.vps1:flow:computers:2-0"]  # once
              and {r["src"] for r in rows} == {"flow.vps1"} and rows[0]["svc"] == "sites",
              f"ids prefixed with the lane, src forced, the app kept as the row ({[r['id'] for r in rows]})")

        # a door that refuses this office: said once, asked again after LINKED_REFUSED_RETRY_S, not 15 s
        refuse["on"] = True
        slept: list[float] = []
        real_sleep = asyncio.sleep

        async def fake_sleep(s, *a, **k):
            if s < 1:                               # aiohttp's own yields pass through; the loop's waits stop it
                return await real_sleep(s, *a, **k)
            slept.append(s)
            raise asyncio.CancelledError

        health = app._source_health(True)
        store = app.RingStore(100)
        app.asyncio.sleep = fake_sleep
        try:
            await app.span_pull_loop(store, lambda m: real_sleep(0), health, vps1)
        except asyncio.CancelledError:
            pass
        finally:
            app.asyncio.sleep = real_sleep
        check(slept == [app.LINKED_REFUSED_RETRY_S] and "refuses this office (401)" in str(health.get("last_error")),
              f"a refusing door: health says so, next ask in {slept} s ({health.get('last_error')})")
        refuse["on"] = False

        # a linked lane is seeded over the screen's longest window («7 ימים»): it is answered from the ring
        check(app._seed_hours(vps1) == 168 and app._seed_hours(app.SpanSource("http://x/s", "x", "x", 100)) == app.SPAN_SOURCE_SEED_H,
              f"a linked lane's seed is 7 days, an app's lane keeps SPAN_SOURCE_SEED_H ({app._seed_hours(vps1)})")

        # a bar the other office opened and never closed in any later window is closed as `unknown`
        stale_store = app.RingStore(100)
        old = int(time.time() * 1000) - int(app.FLOW_OPEN_TTL_S * 1000) - 60_000
        await stale_store.upsert_many([{"id": "flow.vps1:flow:drive:9-0", "src": "flow.vps1", "svc": "drive",
                                        "svcid": "upload", "label": "העלאה", "status": "running",
                                        "s": old, "e": None, "d": None, "meta": {}}])
        still_open.append({"id": "flow:drive:8-0", "src": "flow", "svc": "drive", "label": "העלאה ארוכה",
                           "status": "running", "s": old, "e": None})
        app._saw_viewer()                           # watched: the poller's pause is a plain sleep, stopped here
        app.asyncio.sleep = fake_sleep
        slept.clear()
        try:
            await app.span_pull_loop(stale_store, lambda m: real_sleep(0), app._source_health(True), vps1)
        except asyncio.CancelledError:
            pass
        finally:
            app.asyncio.sleep = real_sleep
        bar = stale_store.by_id.get("flow.vps1:flow:drive:9-0") or {}
        check(bar.get("e") is not None and bar.get("status") == "unknown",
              f"a linked office's bar left open past FLOW_OPEN_TTL_S is closed as unknown ({bar.get('status')}, e={bar.get('e')})")
        kept = stale_store.by_id.get("flow.vps1:flow:drive:8-0") or {}
        check(kept and kept.get("e") is None and kept.get("status") == "running",
              f"…but not one that office still reports open, which would flip back next poll ({kept.get('status')})")
        still_open.clear()

        # /api/spans answers the lane from the ring, never through the link
        ring = app.RingStore(100)
        await ring.upsert_many(rows)
        app.app.state.span_stores = {vps1.src: ring}
        before = len(asked)
        saved = app.SPAN_SOURCE_LIST
        app.SPAN_SOURCE_LIST = [vps1]
        try:
            out = await app._spans_now(1, {vps1.src})
        finally:
            app.SPAN_SOURCE_LIST = saved
        check(len(out) == 2 and len(asked) == before, f"/api/spans: {len(out)} rows from the ring, {len(asked) - before} door call(s)")

        # names: the lane by the office's label, its apps by their own names, this office's first
        names = an.app_names(str(folder / "office.apps.json"))
        check(names.get("flow.vps1") == "שרת פיתוח בינה סלושנס" and names.get("flow.dell") == "Dell",
              f"the lane is the office's label ({names.get('flow.vps1')}, {names.get('flow.dell')})")
        check(names.get("sites") == "אתרים", f"a linked office's app by its own name ({names.get('sites')})")
        check(names.get("computers") == "מחשבים", f"this office's own name comes first ({names.get('computers')})")

    await runner.cleanup()


asyncio.run(main())
print(f"{'OK' if not FAIL else 'FAILED'}: {len(FAIL)} failure(s)")
sys.exit(1 if FAIL else 0)
