"""techglob — the office's Hebrew technology news site: its desk, twice a day, and its door (DGO-2820).

  GET  /healthz            alive
  GET  /api/status         articles, today's count, the last runs, the next run
  POST /api/run            {"want": 6, "deliver": true, "dry": false, "wait": false} — one run of the desk now
  POST /api/publish        render the stored articles and deliver them, writing nothing new
  GET  /preview/<path>     the rendered site as it was last written here (the office's own copy)

The desk runs at TECHGLOB_RUN_TIMES (Israel's clock): TECHGLOB_PER_RUN articles in each run but the last, and the
last writes what is missing to TECHGLOB_DAILY_MIN (06:30 × 6, 15:30 × 6, 20:30 up to 10, by default).
A run that was missed while the container was down runs when it comes back, the same day.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import deliver
import pipeline
import render

PORT = int(os.environ.get("TECHGLOB_PORT", "8973"))
#: «6:30» and «06:30» are the same time: compared as text, the first never fired (the second reader)
RUN_TIMES = ["%02d:%02d" % tuple(int(x) for x in t.strip().split(":"))
             for t in os.environ.get("TECHGLOB_RUN_TIMES", "06:30,15:30,20:30").split(",") if t.strip()]
PER_RUN = int(os.environ.get("TECHGLOB_PER_RUN", "6"))
DAILY_MIN = int(os.environ.get("TECHGLOB_DAILY_MIN", "10"))     # the owner's floor (msg 3035): the last run tops up to it
AUTO = os.environ.get("TECHGLOB_AUTO", "1") == "1"
DELIVER = os.environ.get("TECHGLOB_DELIVER", "1") == "1"
VERIFY = os.environ.get("TECHGLOB_GOOGLE_SITE_VERIFICATION", "")
SCHEDULE = os.path.join(pipeline.DATA, "schedule.json")
OG = os.path.join(pipeline.DATA, "og.png")

LOCK = threading.Lock()
STATE: dict = {"running": None, "last": None, "error": None}


def _og() -> bytes:
    try:
        with open(OG, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        data = render.og_png()
        with open(OG, "wb") as fh:
            fh.write(data)
        return data


def publish(rid: int | None = None, deliver_it: bool = True, force: bool = False) -> dict:
    """Render and deliver. `force`: every file again (vps1's folder was restored or wiped), not only what changed."""
    files = render.site(pipeline.articles(), pipeline.BASE, VERIFY, og=_og())
    out: dict = {"files": len(files), "written_here": deliver.write_local(files)}
    if deliver_it and DELIVER:                        # TECHGLOB_DELIVER=0 (the undo) wins over any request
        out["push"] = deliver.push(files, force=force)
        out["sync"] = deliver.sync() if out["push"].get("changed") else {"ok": True, "skipped": "nothing changed"}
        pipeline.mark_delivered(rid, json.dumps({"changed": out["push"].get("changed"),
                                                 "synced": out["sync"].get("ok")}))
    return out


def cycle(want: int, trigger: str, deliver_it: bool = True, dry: bool = False) -> dict:
    if not LOCK.acquire(blocking=False):
        return {"ok": False, "error": "a run is already going", "running": STATE["running"]}
    STATE["running"] = {"trigger": trigger, "since": pipeline.now_iso(), "want": want}
    try:
        res = pipeline.run(want, trigger, dry=dry)
        if not dry and (res["written"] or trigger != "schedule"):
            res["publish"] = publish(res["run"], deliver_it)
        STATE.update(last=res, error=res.get("aborted"))
        return {"ok": not res.get("aborted"), **res}
    except Exception as e:  # noqa: BLE001 — said in status and the log, and the next run tries again
        STATE["error"] = f"{type(e).__name__}: {e}"
        pipeline.log("run failed: " + traceback.format_exc()[-1500:])
        return {"ok": False, "error": STATE["error"]}
    finally:
        STATE["running"] = None
        LOCK.release()


def _done() -> set[str]:
    try:
        with open(SCHEDULE, encoding="utf-8") as fh:
            return set(json.load(fh))
    except (FileNotFoundError, ValueError):
        return set()


def _mark(key: str) -> None:
    keep = sorted(_done() | {key})[-60:]
    with open(SCHEDULE + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(keep, fh)
    os.replace(SCHEDULE + ".tmp", SCHEDULE)


def next_runs(now: dt.datetime | None = None) -> list[str]:
    il = render.israel(now or dt.datetime.now(dt.timezone.utc))
    done = _done()
    return [f"{il:%Y-%m-%d} {t}" for t in RUN_TIMES if f"{il:%Y-%m-%d} {t}" not in done]


def today_count() -> int:
    today = render.israel(dt.datetime.now(dt.timezone.utc)).date()
    return sum(1 for a in pipeline.articles() if render.israel(render.parse(a["published_at"])).date() == today)


def wanted(slot: int) -> int:
    """PER_RUN for every run but the last; the last writes only what is missing to DAILY_MIN (a run writes fewer than
    it is asked when a story fails a check or its sources do not read — measured 3 of 5 on 2026-12-03)."""
    missing = DAILY_MIN - today_count()
    if slot < len(RUN_TIMES) - 1:
        return max(PER_RUN, missing - PER_RUN * (len(RUN_TIMES) - 2 - slot))
    return max(0, missing)


def scheduler() -> None:
    while True:
        try:
            il = render.israel(dt.datetime.now(dt.timezone.utc))
            for slot, t in enumerate(RUN_TIMES):
                key = f"{il:%Y-%m-%d} {t}"
                if LOCK.locked():                      # a manual run is going: this slot waits for it, not skipped
                    break
                if f"{il:%H:%M}" >= t and key not in _done():
                    _mark(key)                          # first: a run that fails is not retried in a loop
                    want = min(20, wanted(slot))
                    pipeline.log(f"scheduled run {key}: {want} wanted ({today_count()} today, floor {DAILY_MIN})")
                    if want:
                        cycle(want, "schedule", DELIVER)
        except Exception:  # noqa: BLE001
            pipeline.log("scheduler: " + traceback.format_exc()[-800:])
        time.sleep(30)


def status() -> dict:
    return {"ok": True, "base": pipeline.BASE, "articles": len(pipeline.articles()), "today": today_count(),
            "daily_min": DAILY_MIN, "per_run": PER_RUN, "run_times": RUN_TIMES, "auto": AUTO, "deliver": DELIVER,
            "next": next_runs(),
            "running": STATE["running"], "error": STATE["error"], "model": pipeline.MODEL,
            "runs": pipeline.last_runs(6)}


TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".xml": "application/xml; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # the access log is noise here; runs say what they did
        pass

    def _send(self, code: int, payload, ctype: str = "application/json; charset=utf-8") -> None:
        body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/healthz":
            return self._send(200, {"ok": True})
        if u.path == "/api/status":
            return self._send(200, status())
        if u.path == "/" or u.path.startswith("/preview"):
            rel = urllib.parse.unquote(u.path[len("/preview"):] if u.path.startswith("/preview") else "/").lstrip("/")
            rel = rel or "index.html"
            p = os.path.realpath(os.path.join(deliver.SITE_DIR, rel))
            if not p.startswith(os.path.realpath(deliver.SITE_DIR) + os.sep) or not os.path.isfile(p):
                return self._send(404, {"error": "no such file", "path": rel})
            with open(p, "rb") as fh:
                return self._send(200, fh.read(), TYPES.get(os.path.splitext(p)[1], "application/octet-stream"))
        return self._send(404, {"error": "no such path"})

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        n = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return self._send(400, {"error": "the body is not JSON"})
        if u.path == "/api/run":
            want = max(1, min(20, int(body.get("want") or PER_RUN)))
            args = (want, "manual", bool(body.get("deliver", DELIVER)), bool(body.get("dry")))
            if body.get("wait"):
                return self._send(200, cycle(*args))
            if LOCK.locked():
                return self._send(409, {"ok": False, "error": "a run is already going", "running": STATE["running"]})
            threading.Thread(target=cycle, args=args, daemon=True).start()
            return self._send(202, {"ok": True, "started": True, "want": want})
        if u.path == "/api/publish":
            if not LOCK.acquire(blocking=False):
                return self._send(409, {"ok": False, "error": "a run is going"})
            try:
                return self._send(200, {"ok": True, **publish(None, bool(body.get("deliver", True)),
                                                               bool(body.get("force")))})
            except Exception as e:  # noqa: BLE001
                return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
            finally:
                LOCK.release()
        return self._send(404, {"error": "no such path"})


def main() -> None:
    pipeline.db().close()
    if not os.path.exists(SCHEDULE):                    # a new desk starts at its next run, not with today's past ones
        il = render.israel(dt.datetime.now(dt.timezone.utc))
        for t in RUN_TIMES:
            if f"{il:%H:%M}" >= t:
                _mark(f"{il:%Y-%m-%d} {t}")
    if AUTO:
        threading.Thread(target=scheduler, daemon=True).start()
    pipeline.log(f"techglob on :{PORT} · base {pipeline.BASE} · runs {RUN_TIMES} × {PER_RUN} · auto={AUTO} "
                 f"deliver={DELIVER}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
