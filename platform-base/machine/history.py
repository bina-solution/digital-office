"""history.py — the machine's record of a month: one line a minute, so a week can be read after it (DGO-2227).

Measured 2026-11-24/25: no office kept CPU or load longer than 30 minutes in memory (this app's HISTORY_POINTS), so
«who used the CPU this week» could only be estimated from each container's CPU since its start. Here, every minute:
the host's load, CPU %, memory, swap and disk, and the CPU each running container used in that minute (its cgroup's
usage_usec delta, read from the host's /sys — no docker call), the eight largest named. One file a day under
<dir>/history/, KEEP_DAYS kept. A day is ~1,440 lines of ~400 bytes.

Pure stdlib: written by app.py's collector, read by GET /api/history/week and `dgo machine week`.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

KEEP_DAYS = int(os.environ.get("MACHINE_HISTORY_DAYS", "30"))
TOP = 8


def cgroup_usage_usec(host_root: Path, cid: str) -> int | None:
    """A container's CPU time since its cgroup was made, in µs (cgroup v2, systemd or cgroupfs driver; v1)."""
    for rel in (f"sys/fs/cgroup/system.slice/docker-{cid}.scope/cpu.stat", f"sys/fs/cgroup/docker/{cid}/cpu.stat"):
        try:
            with open(host_root / rel, encoding="ascii") as f:
                for line in f:
                    if line.startswith("usage_usec "):
                        return int(line.split()[1])
        except (OSError, ValueError):
            continue
    for rel in (f"sys/fs/cgroup/cpu,cpuacct/docker/{cid}/cpuacct.usage", f"sys/fs/cgroup/cpuacct/docker/{cid}/cpuacct.usage"):
        try:
            with open(host_root / rel, encoding="ascii") as f:
                return int(f.read().strip()) // 1000
        except (OSError, ValueError):
            continue
    return None


class Recorder:
    """Keeps the last usage of each container, and writes one line a minute."""

    def __init__(self, out_dir: Path, host_root: Path):
        self.dir = Path(out_dir) / "history"
        self.host_root = Path(host_root)
        self.last: dict[str, tuple[float, int]] = {}      # cid → (when, usage_usec)
        self.pruned_day = ""

    def containers_cpu(self, names: dict[str, str], now: float) -> list[list]:
        """[[name, cores used in the last interval], …] of the TOP largest; the first call of each sets its base."""
        out = []
        seen = set()
        for cid, name in names.items():
            use = cgroup_usage_usec(self.host_root, cid)
            if use is None:
                continue
            seen.add(cid)
            prev = self.last.get(cid)
            self.last[cid] = (now, use)
            if prev and now > prev[0] and use >= prev[1]:
                out.append([name, round((use - prev[1]) / 1e6 / (now - prev[0]), 3)])
        for gone in [c for c in self.last if c not in seen]:
            self.last.pop(gone, None)
        out.sort(key=lambda r: -r[1])
        return out[:TOP]

    def write(self, sample: dict[str, Any], now: float | None = None) -> Path:
        now = now or time.time()
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{day}.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(now), **sample}, ensure_ascii=False, separators=(",", ":")) + "\n")
        if day != self.pruned_day:
            self.pruned_day = day
            prune(self.dir, now)
        return path


def prune(hdir: Path, now: float, keep_days: int = KEEP_DAYS) -> list[str]:
    """Day files older than keep_days are removed (by their name's date); the names removed."""
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(now - keep_days * 86400))
    gone = []
    for p in sorted(Path(hdir).glob("*.jsonl")):
        if p.stem < cutoff:
            try:
                p.unlink()
                gone.append(p.name)
            except OSError:
                pass
    return gone


def read(hdir: Path, since: float) -> list[dict[str, Any]]:
    """Every line written since `since`, oldest first; a broken line is skipped."""
    first = time.strftime("%Y-%m-%d", time.gmtime(since))
    rows = []
    for p in sorted(Path(hdir).glob("*.jsonl")):
        if p.stem < first:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("t", 0) >= since:
                        rows.append(r)
        except OSError:
            continue
    return rows


def week(hdir: Path, days: float = 7, now: float | None = None) -> dict[str, Any]:
    """The record's summary: the minutes it holds, the load and CPU per hour, the top consumers by CPU-hours (the
    eight a minute names, summed), and the hours the 15-minute load stood over 2× the cores; the hour's hottest minute
    of the CPU package (`pkg_c_max`) where the machine has that sensor; and where the office runs in a VM, the hour's
    lowest free memory of the host around it (`host_free_min_mb`, from the minute's `host_free_mb`; DGO-3095: the HP
    froze twice with Windows under 800 MB free while the VM's own memory read fine)."""
    now = now or time.time()
    rows = read(Path(hdir) / "history" if Path(hdir).name != "history" else Path(hdir), now - days * 86400)
    hours: dict[int, dict[str, Any]] = {}
    peak: dict[int, int] = {}
    low: dict[int, int] = {}
    by_name: dict[str, float] = {}
    hot = 0
    for r in rows:
        h = int(r["t"] // 3600 * 3600)
        b = hours.setdefault(h, {"n": 0, "load15": 0.0, "cpu": 0.0, "mem": 0.0, "swap_gb": 0.0})
        b["n"] += 1
        for k in ("load15", "cpu", "mem", "swap_gb"):
            b[k] += float(r.get(k) or 0)
        if isinstance(r.get("pkg_c"), int):
            peak[h] = max(peak.get(h, r["pkg_c"]), r["pkg_c"])
        if isinstance(r.get("host_free_mb"), int):
            low[h] = min(low.get(h, r["host_free_mb"]), r["host_free_mb"])
        for name, cores in r.get("top") or []:
            by_name[name] = by_name.get(name, 0.0) + float(cores) / 60.0      # a minute's cores → core-hours
        if r.get("cores") and float(r.get("load15") or 0) >= 2 * float(r["cores"]):
            hot += 1
    per_hour = [{"hour": h, **{k: round(v / b["n"], 2) for k, v in b.items() if k != "n"}, "minutes": b["n"],
                 **({"pkg_c_max": peak[h]} if h in peak else {}),
                 **({"host_free_min_mb": low[h]} if h in low else {})}
                for h, b in sorted(hours.items())]
    top = sorted(by_name.items(), key=lambda kv: -kv[1])[:10]
    return {"days": days, "minutes": len(rows), "first": rows[0]["t"] if rows else None,
            "hot_minutes": hot, "top": [{"name": n, "core_hours": round(v, 2)} for n, v in top],
            "per_hour": per_hour}
