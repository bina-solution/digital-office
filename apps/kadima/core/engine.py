"""kadima — the office's progress engine (DGO-3024, msg 3498).

Three questions the owner asked for, answered from measurements and never from a guess:

1. WHAT IS THERE. The machine's own numbers (cpu, memory, disk, load) and the fleet's, the desk's
   open work, and the pace the line actually keeps (commits, spacing between them).
2. WHAT MAY RUN. Per-app resource ceilings, and the day's budget per service — a limit that is
   checked before the work starts, so turning something on has a known price.
3. WHERE IT IS GOING. A verdict for the coming periods, and the one figure that matters:
   how many machines, at the pace measured, finish the open work in a given number of hours.

Everything here is a pure function of its inputs, so it is tested without a container.
"""
from __future__ import annotations

import math

# The cycle is not free and not compressible below its floor: one item is commit -> tests -> gates
# -> a second reader -> deployed. Measured on this office (msg 3467): the gate set alone is minutes
# on six cores, the second reader waits for the same model account, and every app build contends for
# the same Docker daemon. So a machine that finishes an item in anything under this floor is not
# measuring — it is skipping.
CYCLE_FLOOR_MIN = 15.0
# What one lane costs while it holds an item. Measured, not chosen: the office landed 8 commits in
# 110 minutes on this machine at 74% cpu and ~3 GB free (msg 3467), which is ~0.35 core and ~0.6 GB
# per lane on average — a lane waits on the model most of its cycle and bursts at test time.
LANE_CORES = 0.35
LANE_MEM_GB = 0.6
# N machines that share one daemon, one model account and one desk do not get N times the rate.
CONTENTION_EXPONENT = 0.82


def _num(v, default=0.0):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def machine_capacity(cpu_cores, mem_free_gb, load_avg, cycle_min=CYCLE_FLOOR_MIN, cpu_percent=None):
    """What one machine can carry: items per hour, and which resource binds first.

    The binding resource is the answer to «what would I have to add»: a box with 32 cores and no free
    memory schedules no better than a small one, because the item still has to fit somewhere.

    `cpu_percent` (0–100) is preferred when the machine app reports it: load average counts the
    office's own builds as «busy», and those builds ARE the progress — subtracting them twice is how
    a forecast ends up claiming the office cannot work while it is working.
    """
    cores = max(_num(cpu_cores, 1.0), 1.0)
    load = max(_num(load_avg, 0.0), 0.0)
    free_mem = max(_num(mem_free_gb, 0.0), 0.0)
    cycle = max(_num(cycle_min, CYCLE_FLOOR_MIN), CYCLE_FLOOR_MIN)

    pct = _num(cpu_percent, -1.0)
    if pct >= 0:
        free_cores = cores * max(0.0, 1.0 - min(pct, 100.0) / 100.0)
        basis = "cpu_percent"
    else:
        free_cores = max(cores - load, 0.0)
        basis = "load" if load_avg is not None else "unread"   # all its cores, and said to be a guess

    core_slots = free_cores / LANE_CORES
    mem_slots = free_mem / LANE_MEM_GB
    parallel = min(core_slots, mem_slots)
    # A machine that is momentarily full still finishes what is in its hands; it just cannot start
    # another item in the same second. A floor of one lane-quarter keeps the forecast sane instead
    # of printing an infinity the moment load spikes.
    parallel = max(parallel, 0.25)

    items_per_hour = parallel * (60.0 / cycle)
    if mem_slots <= core_slots:
        binding = "memory"
    elif free_cores <= 0.5:
        binding = "load"
    else:
        binding = "cores"
    return {
        "parallel_items": round(parallel, 2),
        "items_per_hour": round(items_per_hour, 2),
        "binding": binding,
        "cores": cores,
        "load": None if load_avg is None else load,
        "cpu_percent": None if pct < 0 else round(pct, 1),
        "free_cores": None if basis == "unread" else round(free_cores, 2),
        "free_mem_gb": round(free_mem, 1),
        "basis": basis,
    }


def fleet_capacity(machines, cycle_min=CYCLE_FLOOR_MIN):
    """The whole herd's rate, with contention between machines that share a daemon and an account."""
    per = []
    for m in machines:
        c = machine_capacity(m.get("cpu_cores"), m.get("mem_free_gb"), m.get("load_avg"), cycle_min,
                             cpu_percent=m.get("cpu_percent"))
        c["name"] = m.get("name") or "?"
        c["online"] = bool(m.get("online", True))
        per.append(c)
    live = [c for c in per if c["online"]]
    lone = sum(c["items_per_hour"] for c in live)
    scale = (len(live) ** CONTENTION_EXPONENT) if live else 0.0
    # With one machine the exponent must not shrink its own rate.
    rate = lone if len(live) <= 1 else sum(c["items_per_hour"] for c in live) * (scale / len(live))
    return {"machines": per, "rate_per_hour": round(rate, 2), "online": len(live), "total": len(machines)}


def plan(open_items, hours, rate_per_hour, cycle_min=CYCLE_FLOOR_MIN):
    """Where the open work lands: how long it takes, and how many machines the target would need."""
    items = max(int(_num(open_items)), 0)
    h = max(_num(hours), 0.1)
    rate = max(_num(rate_per_hour, 0.0), 0.0)

    if rate > 0:
        eta_hours = items / rate
    else:
        eta_hours = float("inf")

    target_rate = items / h
    # One machine's rate is `rate`; n machines give rate*n^(CONTENTION_EXPONENT). Invert that.
    if rate > 0:
        machines_for_target = math.ceil((target_rate / rate) ** (1.0 / CONTENTION_EXPONENT))
    else:
        machines_for_target = 0

    return {
        "open_items": items,
        "hours_allowed": round(h, 1),
        "cycle_min": max(_num(cycle_min), CYCLE_FLOOR_MIN),
        "eta_hours": round(eta_hours, 1) if math.isfinite(eta_hours) else None,
        "eta_days": round(eta_hours / 24.0, 1) if math.isfinite(eta_hours) else None,
        "target_rate_per_hour": round(target_rate, 2),
        "machines_for_target": machines_for_target,
    }


def verdict(plan_v, pace_now, pace_best, hours=36.0):
    """One sentence the owner can act on, and the figure behind it."""
    if not plan_v["open_items"]:
        return {"level": "unknown", "he": "עוד לא נכתב כמה עבודה פתוחה. כותבים את המספר ב«תכנון התקדמות מרבית», והתחזית מופיעה כאן."}
    if plan_v["eta_hours"] is None or pace_now <= 0:
        return {"level": "unknown", "he": "אין קצב מדיד — אין על מה לחזות."}
    ratio = pace_best / pace_now if pace_now > 0 else 0.0
    if plan_v["eta_hours"] <= hours:
        level, he = "ahead", "בקצב הזה העבודה הפתוחה נגמרת לפני היעד."
    elif ratio >= 1.8:
        level, he = "reachable", "הקצב הנוכחי לא מספיק, אבל יש מרווח למשוך אותו."
    elif ratio >= 1.25:
        level, he = "tight", "קרוב לתקרה — צריך עוד מכונה כדי לעמוד ביעד."
    else:
        level, he = "behind", "בקצב הזה היעד לא יושג — צריך עוד מכונות או פחות פריטים פתוחים."
    return {
        "level": level,
        "he": he,
        "eta_hours": plan_v["eta_hours"],
        "ratio_to_best": round(ratio, 2),
    }


def item_estimate(item, default_min=45.0):
    """An item's own price: its priority and whether a second reader is owed, in minutes."""
    prio = (item.get("priority") or "").lower()
    base = {"urgent": 35.0, "high": 40.0, "medium": default_min, "low": 60.0}.get(prio, default_min)
    if not item.get("assignee"):
        base += 20.0  # nobody owns it, so the first step of it is finding out who should
    return round(base, 1)


def day_budget(items, hours, allowed=None):
    """What fits in a day at the measured rate, and which items are the ones that fit."""
    fits = int(max(hours, 0) * max(_num(allowed, 0.0), 0.0))
    ranked = sorted(items, key=lambda i: (item_estimate(i), i.get("ref") or ""))
    return {"fits": fits, "would_start": [i.get("ref") for i in ranked[:fits]]}
