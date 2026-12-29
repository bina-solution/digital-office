"""kadima — «קדימה»: the office's forward progress, its resources and its limits, in one place.

One stdlib server, one page, one state file in its own volume. The door the rest of the office uses
is `/api/state` (read) and `/api/ingest` (a work unit, as it happens); the owner's door is the page.

Why a file and not a database: this app's whole job is to answer before the work starts, so it must
be the cheapest thing in the office to run — no connection to wait for, no schema to migrate.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import engine

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
PORT = int(os.environ.get("KADIMA_PORT", "9001"))
DATA_DIR = os.environ.get("KADIMA_DATA_DIR", "/data")
STATE_PATH = os.path.join(DATA_DIR, "state.json")
MACHINE_URL = os.environ.get("KADIMA_MACHINE_URL", "http://machine:8080")
INGEST_TOKEN = os.environ.get("KADIMA_INGEST_TOKEN", "")
FACTS_TTL = 10.0

# The presets are the intensities the owner asked to manage: what «כבוי» and «מקסימום» MEAN,
# in the same numbers the engine reasons with, so a preset is not a label.
PRESETS = {
    "off": {"he": "כבוי", "lanes": 0.0, "cpu_share": 0.0, "note": "העבודה לא מתקדמת; רק מדידה."},
    "low": {"he": "חסכוני", "lanes": 0.35, "cpu_share": 0.3, "note": "רבע מהמקביליות — עבודה אחת בכל רגע."},
    "normal": {"he": "רגיל", "lanes": 1.0, "cpu_share": 0.7, "note": "הקצב שנמדד ביום רגיל."},
    "full": {"he": "מלא", "lanes": 1.6, "cpu_share": 0.9, "note": "כל מה שהמכונה נותנת בלי להיחנק."},
    "max": {"he": "מקסימום", "lanes": 2.4, "cpu_share": 1.0, "note": "עד התקרה — קצב גבוה, מרווח קטן."},
}

# What the office starts from: the fastest intensity the machine gives, never a middle setting.
# The owner asked for the maximum twice (msg 3467 «מה קצב ההתקדמות שלך», msg 3570 «חייב לקבוע את זה
# למקסימום») and a default of «רגיל» is how the ceiling kept falling back on its own after a restart.
DEFAULT_STATE = {
    "preset": "max",
    "plan": {"open_items": 0, "hours_allowed": 36.0, "cycle_min": 16.0},   # an office's own work is what it writes here
    "limits": {
        "items_per_hour": 18.75,
        "cpu_share": 0.9,
        "mem_gb": 3.0,
        "daily": [],
    },
    "units": [],
    "history": [],
}

SEEDED = {("deepseek-flash", 120, 0), ("docker-build", 40, 0)}

_lock = threading.Lock()
_facts_cache = {"at": 0.0, "data": None}


def _read_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = json.loads(json.dumps(DEFAULT_STATE))
    for k, v in DEFAULT_STATE.items():
        st.setdefault(k, json.loads(json.dumps(v)))
    # Until 2026-12-24 a new office was given another's open work and quotas. Where nothing was ever counted they
    # are still that, and nobody's own.
    if not st["units"] and st["plan"].get("open_items") == 2958:
        st["plan"]["open_items"] = 0
        st["limits"]["daily"] = [d for d in st["limits"].get("daily") or []
                                 if (d.get("service"), d.get("limit"), d.get("used")) not in SEEDED]
    return st


def _write_state(st):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_PATH)


def _get_json(url, timeout=4.0):
    req = urllib.request.Request(url, headers={"accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _facts():
    """The machine's own numbers, cached briefly: this page is opened in bursts, and hammering the
    machine app for a figure that changes every ten seconds is a cost with no reader."""
    now = time.time()
    if _facts_cache["data"] and now - _facts_cache["at"] < FACTS_TTL:
        return _facts_cache["data"]
    data = {"reachable": False, "asked": bool(MACHINE_URL), "cpu_cores": os.cpu_count() or 1, "load_avg": None, "cpu_percent": None,
            "mem_total_gb": 0.0, "mem_used_gb": 0.0, "mem_free_gb": 0.0, "disk": None,
            "containers": None, "error": None}
    try:
        if not MACHINE_URL:
            raise OSError("no machine app here")
        ov = _get_json(MACHINE_URL + "/api/overview")
        # machine's own shape: {"cpu":{"cores","load1",...},"memory":{"total","available"},"storage":...}
        # in BYTES. Reading it as a flat host dict once produced a confident "0 GB free" — a figure
        # that is wrong is worse than one that is missing, so the shape is named here, not guessed.
        cpu = ov.get("cpu") or {}
        mem = ov.get("memory") or {}
        data["reachable"] = True
        data["cpu_cores"] = int(cpu.get("cores") or data["cpu_cores"])
        data["load_avg"] = float(cpu.get("load1") or 0.0)
        data["cpu_percent"] = float(cpu.get("percent")) if cpu.get("percent") is not None else None
        total_b = float(mem.get("total") or 0.0)
        avail_b = float(mem.get("available") or 0.0)
        used_b = float(mem.get("used") or max(total_b - avail_b, 0.0))
        gib = 1024.0 ** 3
        data["mem_total_gb"] = round(total_b / gib, 1)
        data["mem_used_gb"] = round(used_b / gib, 1)
        data["mem_free_gb"] = round(avail_b / gib, 1)
        st = (ov.get("storage") or {}).get("root") or {}
        if st:
            data["disk"] = {"total_gb": round(float(st.get("total") or 0) / gib, 1),
                            "free_gb": round(float(st.get("free") or 0) / gib, 1),
                            "percent": st.get("percent")}
        data["containers"] = len(ov.get("containers") or []) or None
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        data["error"] = f"{type(exc).__name__}: {exc}"
        # The office still needs to answer when the machine app is down: /proc is the same truth. Each file on its own:
        # Android refuses an app the load and gives it the memory. A load not read stays None, never an idle machine.
        try:
            with open("/proc/loadavg", "r", encoding="utf-8") as f:
                data["load_avg"] = float(f.read().split()[0])
        except (OSError, ValueError):
            pass
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                info = {}
                for line in f:
                    k, _, v = line.partition(":")
                    info[k.strip()] = int(v.split()[0]) / 1048576.0
            data["mem_total_gb"] = round(info.get("MemTotal", 0.0), 1)
            data["mem_used_gb"] = round(info.get("MemTotal", 0.0) - info.get("MemAvailable", 0.0), 1)
            data["mem_free_gb"] = round(info.get("MemAvailable", 0.0), 1)
        except (OSError, ValueError):
            pass
    _facts_cache.update({"at": now, "data": data})
    return data


def _pace(st):
    """The pace the office actually keeps, from the units it reported — never a wish."""
    units = st.get("units") or []
    now = time.time()
    day_ago = now - 86400.0
    recent = [u for u in units if float(u.get("ts") or 0) >= day_ago]
    items_24h = sum(int(u.get("items") or 1) for u in recent)
    last_hour = [u for u in units if float(u.get("ts") or 0) >= now - 3600.0]
    items_1h = sum(int(u.get("items") or 1) for u in last_hour)
    return {
        "items_24h": items_24h,
        "items_1h": items_1h,
        "rate_24h": round(items_24h / 24.0, 2),
        "rate_1h": round(float(items_1h), 2),
        "units": len(units),
    }


def _compose(st):
    facts = _facts()
    preset = PRESETS.get(st.get("preset") or DEFAULT_STATE["preset"],
                         PRESETS[DEFAULT_STATE["preset"]])
    cycle = st["plan"].get("cycle_min") or engine.CYCLE_FLOOR_MIN
    # The fleet today is the machine this office runs on; the list is the shape a second machine
    # takes when the owner adds one, so the page never has to be rewritten to count it.
    fleet = engine.fleet_capacity([{
        "name": "המכונה של הלשכה הזו",
        "cpu_cores": facts["cpu_cores"],
        "mem_free_gb": facts["mem_free_gb"],
        "load_avg": facts["load_avg"],
        "cpu_percent": facts.get("cpu_percent"),
        "online": True,
    }], cycle)
    cap = fleet["machines"][0]
    pace = _pace(st)
    # What the preset alone would give: the same machine, the intensity the owner chose.
    allowed_rate = round(fleet["rate_per_hour"] * float(preset["lanes"]), 2)
    p = engine.plan(st["plan"].get("open_items"), st["plan"].get("hours_allowed"),
                    allowed_rate, st["plan"].get("cycle_min") or engine.CYCLE_FLOOR_MIN)
    best = round(fleet["rate_per_hour"] * PRESETS["max"]["lanes"], 2)
    v = engine.verdict(p, allowed_rate, best, float(st["plan"].get("hours_allowed") or 36.0))
    # THE LIMITS THAT ARE MACHINE FACTS ARE READ, NOT STORED (DGO-2857, his msg 3130: «לחץ על משאבים מרגיש שזה נהיה
    # פיצ'ר שהוא לא דינמי בכלל … יש להם 32 גב זיכרון וזה בכל זאת שולח לי התראות על שאני עובר את ה-6gb … הכל חייב
    # להיות דינמי ברמת המוצר ולא מה שקבוע»). `limits.mem_gb` was a number in the state file — 3.0 from the default,
    # 6.0 in this office — and a machine with more memory (or a container capped lower) kept the same figure. Now the
    # ceiling IS what this machine has (the memory the office's VM is allowed), scaled by the preset's cpu_share, so
    # nothing on the page is a constant that disagrees with the machine it describes.
    limits = dict(st.get("limits") or {})
    total_gb = float(facts.get("mem_total_gb") or 0.0)
    if total_gb > 0:
        limits["mem_gb"] = round(total_gb * float(preset.get("cpu_share") or 1.0), 1)
        limits["mem_source"] = "measured: this machine's memory × the preset's share"
    used_dim = []
    for d in limits.get("daily") or []:
        limit = float(d.get("limit") or 0)
        used = float(d.get("used") or 0)
        used_dim.append({**d, "left": max(limit - used, 0.0),
                         "share": round(used / limit, 3) if limit else None})
    return {
        "facts": facts,
        "presets": [{"id": k, **v} for k, v in PRESETS.items()],
        "preset": st.get("preset"),
        "capacity": cap,
        "fleet": fleet,
        "pace": pace,
        "allowed_rate_per_hour": allowed_rate,
        "best_rate_per_hour": best,
        "plan": p,
        "verdict": v,
        "limits": {**limits, "daily": used_dim},
        "units": (st.get("units") or [])[-40:],
        "server_time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }



def _apply_preset(name: str) -> list:
    """The preset's cpu_share, applied to the declared containers — one action at a time, each reversible by the
    `before_cpus` the machine answers with. A machine that is not reachable is said, never silently skipped: the
    page must not claim an intensity the office did not get."""
    import json as _json
    import urllib.request as _rq
    out = []
    containers = [c.strip() for c in (os.getenv("KADIMA_LIMIT_CONTAINERS") or "").split(",") if c.strip()]
    if not containers:
        return [{"note": "KADIMA_LIMIT_CONTAINERS is empty: the preset plans, it does not cap"}]
    share = float(PRESETS.get(name, {}).get("cpu_share") or 0)
    cores = int(((_facts_cache.get("data") or {}).get("cpu_cores")) or os.cpu_count() or 2)
    for c in containers:
        cpus = round(max(0.1, cores * share), 2)
        body = _json.dumps({"container": c, "cpus": cpus}).encode()
        req = _rq.Request(MACHINE_URL.rstrip("/") + "/api/limit", data=body, method="POST",
                          headers={"content-type": "application/json"})
        try:
            with _rq.urlopen(req, timeout=15) as r:
                got = _json.loads(r.read().decode())
            # A PRESET TIGHTENS, IT NEVER RAISES: the office's own cpu budget (`.generated/cpu-budget.yml`) already caps
            # every container, and applying 6 cores × share to a container the budget put at 0.64 would hand out more
            # than the office allowed itself (measured 2026-12-07: «normal» raised bina-ds from 0.64 to 4.2). So a
            # target above what the container already has puts it back at its own number.
            before = got.get("before_cpus")
            if before and float(cpus) > float(before):
                back = _json.dumps({"container": c, "cpus": float(before)}).encode()
                _rq.urlopen(_rq.Request(MACHINE_URL.rstrip("/") + "/api/limit", data=back, method="POST",
                                        headers={"content-type": "application/json"}), timeout=15).read()
                got = {**got, "cpus": float(before), "raised_to_its_own_cap": True}
            out.append(got)
        except urllib.error.HTTPError as e:
            # the machine's refusal is its body ({"error": …}); «HTTP Error 400: Bad Request» alone says nothing (G66)
            try:
                said = e.read(400).decode("utf-8", "replace").strip()
            except Exception:  # noqa: BLE001 — a body that stalls or breaks off: the status line is still said
                said = ""
            out.append({"container": c, "cpus": cpus, "ok": False, "why": (said or str(e))[:160]})
        except Exception as e:  # noqa: BLE001 — a limit not applied is said with the machine's own words
            out.append({"container": c, "cpus": cpus, "ok": False, "why": str(e)[:160]})
    return out

class H(BaseHTTPRequestHandler):
    server_version = "kadima/0.1"

    def log_message(self, *a):
        pass

    # ── plumbing ────────────────────────────────────────────────────────────────────────────────
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _page(self):
        """The page with its mount said in it: /a/kadima/ where the edge took that off the address (the console, on a
        computer), / on the app's own host and where the console writes its own over it."""
        prefix = self.headers.get("X-Forwarded-Prefix") or ""
        prefix = prefix if re.fullmatch(r"/a/[\w.-]{1,80}", prefix) else ""
        with open(os.path.join(ROOT, "index.html"), "rb") as f:
            body = f.read().replace(b"<head>", f'<head><base href="{prefix}/">'.encode(), 1)
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self._json({"error": "not found", "path": os.path.basename(path)}, 404)
            return
        self.send_response(200)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except ValueError:
            return {}

    def _authorised(self):
        if not INGEST_TOKEN:
            return True
        return (self.headers.get("x-kadima-token") or "") == INGEST_TOKEN

    # ── doors ───────────────────────────────────────────────────────────────────────────────────
    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/healthz":
            return self._json({"ok": True})
        if p == "/manifest":
            return self._json({
                "id": "kadima", "version": "0.1.0",
                "ops": [
                    {"name": "state", "method": "GET", "path": "/api/state",
                     "summary": "every figure the page shows: facts, capacity, pace, plan, verdict, limits"},
                    {"name": "preset", "method": "POST", "path": "/api/preset",
                     "body": {"preset": "off|low|normal|full|max"}},
                    {"name": "plan", "method": "POST", "path": "/api/plan",
                     "body": {"open_items": 100, "hours_allowed": 36, "cycle_min": 16}},
                    {"name": "limits", "method": "POST", "path": "/api/limits",
                     "body": {"items_per_hour": 6, "cpu_share": 0.9, "mem_gb": 3,
                              "daily": [{"service": "deepseek-flash", "limit": 120, "used": 0}]}},
                    {"name": "ingest", "method": "POST", "path": "/api/ingest",
                     "body": {"items": 1, "ref": "DGO-3024", "minutes": 16},
                     "summary": "a work unit as it lands — this is what makes the pace real"},
                    {"name": "reset", "method": "POST", "path": "/api/reset",
                     "body": {"ledger": True}},
                ],
            })
        if p == "/api/state":
            with _lock:
                st = _read_state()
            return self._json(_compose(st))
        if p in ("", "/"):
            p = "/index.html"
        elif re.match(r"^/preset/[a-z0-9][a-z0-9_-]*/?$", p):
            # a screen is a place (gate G83): `/preset/<id>` is this app's own address for an intensity, so a link
            # opens the page on it. The page reads it back out of the path; the server hands it the page, never a 404.
            p = "/index.html"
        if p == "/index.html":
            return self._page()
        if p.startswith("/") and ".." not in p:
            path = os.path.join(ROOT, p.lstrip("/"))
            ext = os.path.splitext(path)[1].lower()
            ctype = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                     ".js": "application/javascript; charset=utf-8",
                     ".svg": "image/svg+xml", ".json": "application/json; charset=utf-8"
                     }.get(ext, "application/octet-stream")
            return self._file(path, ctype)
        return self._json({"error": "not found"}, 404)



    def do_POST(self):
        p = urlparse(self.path).path
        body = self._body()
        if p == "/api/preset":
            name = str(body.get("preset") or "").strip()
            if name not in PRESETS:
                return self._json({"error": "unknown preset", "allowed": list(PRESETS)}, 400)
            with _lock:
                st = _read_state()
                st["preset"] = name
                _write_state(st)
            # …AND WHAT THE PRESET ACTUALLY DOES (DGO-3024, his msg 3498: «אפשרות לנהל אם זה מופעל או לא ובאיזו עצימות,
            # וגם הגבלת משאבים מכל סוג»). Until now a preset moved the plan and the page, and touched nothing: this
            # applies its cpu_share to the containers the office DECLARED (KADIMA_LIMIT_CONTAINERS), through the
            # machine app's own door (`/api/limit`), which refuses any name not in ITS list. Every answer says what
            # it was before, so «max» puts back exactly what «low» took.
            applied = _apply_preset(name)
            return self._json({"ok": True, "preset": name, "applied": applied})
        if p == "/api/plan":
            with _lock:
                st = _read_state()
                pl = st["plan"]
                for k in ("open_items", "hours_allowed", "cycle_min"):
                    if k in body:
                        try:
                            pl[k] = float(body[k])
                        except (TypeError, ValueError):
                            return self._json({"error": f"{k} must be a number"}, 400)
                pl["cycle_min"] = max(float(pl.get("cycle_min") or engine.CYCLE_FLOOR_MIN),
                                      engine.CYCLE_FLOOR_MIN)
                _write_state(st)
            return self._json({"ok": True, "plan": pl})
        if p == "/api/limits":
            with _lock:
                st = _read_state()
                lim = st.setdefault("limits", {})
                for k in ("items_per_hour", "cpu_share", "mem_gb"):
                    if k in body:
                        try:
                            lim[k] = float(body[k])
                        except (TypeError, ValueError):
                            return self._json({"error": f"{k} must be a number"}, 400)
                if "daily" in body and isinstance(body["daily"], list):
                    clean = []
                    for d in body["daily"]:
                        try:
                            clean.append({"service": str(d.get("service") or "")[:64],
                                          "limit": float(d.get("limit") or 0),
                                          "unit": str(d.get("unit") or "")[:24],
                                          "used": float(d.get("used") or 0)})
                        except (TypeError, ValueError):
                            continue
                    lim["daily"] = clean
                _write_state(st)
            return self._json({"ok": True, "limits": lim})
        if p == "/api/ingest":
            if not self._authorised():
                return self._json({"error": "bad token"}, 401)
            with _lock:
                st = _read_state()
                unit = {
                    "ts": float(body.get("ts") or time.time()),
                    "items": int(body.get("items") or 1),
                    "ref": str(body.get("ref") or "")[:40],
                    "minutes": float(body.get("minutes") or 0),
                }
                st.setdefault("units", []).append(unit)
                st["units"] = st["units"][-2000:]
                _write_state(st)
            return self._json({"ok": True, "unit": unit, "pace": _pace(st)})
        if p == "/api/reset":
            if not self._authorised():
                return self._json({"error": "bad token"}, 401)
            with _lock:
                st = _read_state()
                if body.get("ledger", True):
                    st["units"] = []
                _write_state(st)
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(STATE_PATH):
        _write_state(json.loads(json.dumps(DEFAULT_STATE)))
    print(f"kadima on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
