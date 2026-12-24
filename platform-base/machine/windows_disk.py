"""windows_disk.py — C: as Windows measures it, read into the machine service (DGO-4072, part of DGO-4063).

WHY. On WSL the office's disk is a file on C:, and so is its swap. What fills C: is visible only from Windows: the
guest read 16% used while C: was 91% full (msg 2308). A `du` across /mnt/c (the 9p bridge) took more than 15 minutes
for `Program Files` alone and timed out (DGO-4054). So Windows measures itself, and this is the ONE reader of what it
wrote (`data/power/`, the folder the host and this container both see):

- `host.json` — the health tick's facts, every five minutes (scripts/windows/platform-keepalive.ps1, its disk part
  scripts/windows/platform-disk-facts.ps1): C:'s free and total bytes, the distro's vhdx (its length, whether it is
  sparse, what it really holds on C:), WSL's swap.vhdx, the Recycle Bin, and the survey's state. `facts_of` reads
  and checks them (app.py's `_host_facts` is it); `c_drive` gets its answer.
- `disk-survey.json` — Windows' own walk of C: (the same ps1 with -Survey), once a night and on request: rows of
  `{path, bytes}` for every folder of C:\\, of the profile, of AppData and of the Desktop two levels down; the files
  at C:\\'s root; and (since DGO-4072) the vhdx and swap.vhdx as rows of their own with `file: true` and their `kind`.

WHAT IT ANSWERS. `c_drive(...)`: C:'s used bytes accounted for — in categories (DESIGN §3 of DGO-4063: Windows,
programs, personal files, the office's disk, other), each with the time it was measured, the rest named `unmeasured`
— and the vhdx's GAP: what was deleted inside the guest and never came back to C: (`vhdx_on_disk − guest_used −
fs_overhead`; 41.8 GB on the HP on 2026-12-23; at least that much, see `guest_disk`), so a screen can offer to compact
it in a night window (DGO-3876).

THE SURVEY'S ROWS NEST (C:\\Users holds AppData, which holds Packages, which holds the vhdx): adding them up counted
the HP's C: as 1.4 TB of a 511 GB drive. Each row's OWN bytes are its bytes less its nearest surveyed children's.
And robocopy counts a file at its LENGTH: the sparse vhdx is 269 GB long and holds 219.5 GB on C:. So a file row is
taken out of its folder and what it holds NOW is put in its place (the vhdx's on-disk bytes, the swap's and the
Recycle Bin's from the last tick). A survey from before its file rows (12-13) gets them made up from the tick's
facts, and the answer says it is approximate.

Standard library only: its tests (test_windows_disk.py) run anywhere, no image needed.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

#: a survey older than this is said to be stale: it runs every night, so a day and a half means one did not come
SURVEY_STALE_S = 36 * 3600
#: a survey still running after this long is said to be slow (the HP's took 24 to 58 minutes at idle priority)
SURVEY_SLOW_S = 3 * 3600

CATEGORIES: dict[str, dict[str, str]] = {
    "windows": {"he": "מערכת Windows", "en": "Windows system"},
    "programs": {"he": "תוכנות", "en": "Programs"},
    "personal": {"he": "קבצים אישיים", "en": "Personal files"},
    "office_disk": {"he": "הדיסק של הלשכה", "en": "The DGO's disk"},
    "other": {"he": "אחר", "en": "Other"},
}
#: at C:\'s root: what Windows itself keeps (lower case)
WINDOWS_ROOT = {"windows", "pagefile.sys", "hiberfil.sys", "swapfile.sys", "dumpstack.log.tmp", "dumpstack.log",
                "$winreagent", "recovery", "system volume information", "$windows.~bt", "$windows.~ws", "windows.old",
                "$sysreset", "boot", "bootmgr", "perflogs", "config.msi", "msocache", "$getcurrent", "esd"}
PROGRAMS_ROOT = {"program files", "program files (x86)", "programdata"}
#: a profile's own folders that hold the person's files (lower case); a dot-folder is a tool's (.gradle, .vscode)
PERSONAL_PROFILE = {"desktop", "documents", "pictures", "videos", "music", "downloads", "onedrive", "favorites",
                    "contacts", "saved games", "3d objects", "searches", "links"}
#: rows kept per category in the detailed answer
ITEMS_PER_CATEGORY = 25


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return n


def _norm(p: str) -> str:
    return str(p).replace("/", "\\").rstrip("\\").lower()


#: older than this, host.json is not a measurement any more (the tick writes it every five minutes)
HOST_FRESH_S = 900
#: what else C: holds, as the health tick measured it (platform-disk-facts.ps1, DGO-4072): the distro's vhdx — its
#: length, whether it is sparse, what it really holds on C: — WSL's swap file, the Recycle Bin, and the survey's state.
#: `on_disk_at` is when the vhdx's bytes on C: and the Recycle Bin were measured: once an hour, not every tick
_HOST_C_INTS = ("vhdx_size", "vhdx_on_disk", "on_disk_at", "swap_vhdx", "swap_vhdx_other", "recycle_bin",
                "recycle_bin_items", "survey_at", "survey_started_at")
_HOST_C_TEXTS = ("vhdx_path", "swap_vhdx_path", "survey_state", "survey_error")
#: the texts that name the person's Windows profile, or quote an error that may: the storage door's only, never in what
#: an overview carries to another DGO (the computers app pulls `vm_host`; `_host_facts` never had them)
PRIVATE_HOST_KEYS = ("vhdx_path", "swap_vhdx_path", "survey_error")
#: the survey's fields this reads: the document's, then each row's. THE CONTRACT with platform-disk-facts.ps1, held by
#: gate G146 (scripts/refactor/windows-disk-contract-lint.py): every one is written there, and no other code reads
#: disk-survey.json or the keys above
SURVEY_FIELDS = ("updated_at", "seconds", "items", "path", "bytes", "file", "kind")
#: the file rows the tick has a live figure for (a row's `kind`)
_FILE_KINDS = ("vhdx", "swap")


def facts_of(doc: dict[str, Any] | None, now: float) -> dict[str, Any] | None:
    """host.json's facts, checked — the ONE reader of that file (app.py `_host_facts` and the storage scanner, a
    process of its own, both ask here). None when it is not fresh (HOST_FRESH_S) or has no memory figures: nothing
    is shown rather than an old number. `short`: less than 1 GiB of the host's memory free, or less than 8%.
    C:'s free and total bytes only when the VM's disk is a file on C: (host.json measures C: only, so a .vhdx on
    another drive leaves them out — its letter read as lib.sh's wsl_volume reads it, C: when none); with them, what
    else C: holds, each checked for its type — and a swap file on another drive is not C:'s."""
    doc = doc if isinstance(doc, dict) else {}
    try:
        at = float(doc["updated_at"])
        age = int(now - at)
        total, free = int(doc["mem_total"]), int(doc["mem_free"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if age > HOST_FRESH_S or total <= 0:
        return None
    out: dict[str, Any] = {"os": str(doc.get("os") or ""), "mem_total": total, "mem_free": free, "age_s": max(0, age),
                           "at": int(at), "short": free < max(1 << 30, total * 0.08)}
    try:
        c_free, c_total = int(doc["c_free"]), int(doc["c_total"])
        if c_total > 0 and 0 <= c_free <= c_total and _on_c(doc.get("vhdx_path")):
            out.update(c_free=c_free, c_total=c_total)
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    if "c_total" not in out:
        return out
    for key in _HOST_C_INTS:
        v = doc.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            out[key] = v
    for key in _HOST_C_TEXTS:
        v = doc.get(key)
        if isinstance(v, str) and v:
            out[key] = v[:400]
    if isinstance(doc.get("vhdx_sparse"), bool):
        out["vhdx_sparse"] = doc["vhdx_sparse"]
    return _c_only(out)


def host_facts(power_dir: Path, now: float) -> dict[str, Any] | None:
    """`facts_of` the host.json in `power_dir`."""
    try:
        doc = json.loads((Path(power_dir) / "host.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = None
    return facts_of(doc, now)


def without_private(facts: dict[str, Any] | None) -> dict[str, Any] | None:
    """`facts_of`'s answer without PRIVATE_HOST_KEYS: what an overview may carry."""
    return None if facts is None else {k: v for k, v in facts.items() if k not in PRIVATE_HOST_KEYS}


def read_survey(power_dir: Path) -> dict[str, Any] | None:
    """disk-survey.json as written (PowerShell writes UTF-8 without a BOM; a BOM is accepted), or None."""
    try:
        doc = json.loads((Path(power_dir) / "disk-survey.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("items"), list) else None


#: the last survey read, kept while its file is the same (mtime, size): [key, doc]
_survey_last: list[Any] = [None, None]


def read_survey_cached(power_dir: Path) -> dict[str, Any] | None:
    """`read_survey`, parsed again only when the file changed — the overview asks every few seconds, Windows writes
    it once a night."""
    try:
        st = (Path(power_dir) / "disk-survey.json").stat()
        key: Any = (str(power_dir), st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key != _survey_last[0]:
        _survey_last[:] = [key, read_survey(power_dir) if key else None]
    return _survey_last[1]


def guest_disk(root: Path, sys_dir: Path = Path("/sys")) -> dict[str, int] | None:
    """The guest's own disk, the one the vhdx holds: its block device's size, what ext4 counts as its own, and what it
    uses. `overhead` is ext4's blocks outside its counted size (inode tables, journal, bitmaps): written into the
    vhdx, never "used". Measured on the HP 2026-12-23: /dev/sdc 1 TiB, f_blocks 1,081.1 GB → 18.4 GB. It is the most
    those blocks can hold on C: (inode tables never written are not in a sparse vhdx), so the gap below is at least
    what it says. None where the root is no block device (an overlay, a tmpfs) or /sys does not say its size."""
    try:
        st = os.statvfs(root)
        dev = os.stat(root).st_dev
        major, minor = os.major(dev), os.minor(dev)
        if major == 0:
            return None
        device = int((Path(sys_dir) / "dev" / "block" / f"{major}:{minor}" / "size").read_text().strip()) * 512
    except (OSError, ValueError):
        return None
    fs = st.f_frsize * st.f_blocks
    used = st.f_frsize * (st.f_blocks - st.f_bfree)
    if device <= 0 or fs <= 0:
        return None
    return {"device": device, "fs": fs, "used": used, "overhead": max(0, device - fs)}


def vhdx_gap(facts: dict[str, Any], guest: dict[str, int] | None) -> dict[str, Any] | None:
    """What the vhdx holds on C: that the guest no longer uses: deleted inside, never given back (no trim reached it,
    or the vhdx is not sparse). `gap` is never below 0: a negative difference is a measurement taken at two moments.
    A lower bound: `fs_overhead` is the most ext4's own blocks hold (guest_disk)."""
    on_disk = _int(facts.get("vhdx_on_disk"))
    if on_disk is None or not guest:
        return None
    raw = on_disk - guest["used"] - guest["overhead"]
    return {"on_disk": on_disk, "guest_used": guest["used"], "fs_overhead": guest["overhead"], "gap": max(0, raw)}


def _category(path: str) -> str:
    q = _norm(path)
    parts = q.split("\\")
    if len(parts) < 2:
        return "other"
    top = parts[1]
    if top in WINDOWS_ROOT:
        return "windows"
    if top in PROGRAMS_ROOT:
        return "programs"
    if top == "$recycle.bin":
        return "personal"
    if top == "users" and len(parts) >= 4:
        sub = parts[3]
        if sub == "appdata" or sub.startswith("."):
            return "programs"
        return "personal"
    return "other"


def _live_kind(row: dict[str, Any], facts: dict[str, Any]) -> str | None:
    """Which of the tick's live facts stands for this row: the vhdx, the swap, the Recycle Bin — or none. A file row
    says its own kind (the survey writes it); one from before that is known by its path."""
    if row["file"] and row.get("kind") in _FILE_KINDS:
        return row["kind"]
    q = row["key"]
    if not row["file"]:
        # a person's bin, whatever account (S-1-5-21-… local or domain, S-1-12-1-… Entra ID)
        return "recycle" if re.fullmatch(r"c:\\\$recycle\.bin\\s-1-[0-9-]+", q) else None
    if facts.get("vhdx_path") and q == _norm(facts["vhdx_path"]):
        return "vhdx"
    if q.endswith("\\swap.vhdx"):
        return "swap"
    return None


def _rows(survey: dict[str, Any], facts: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """The survey's rows, one per path (the first wins), with the file rows a survey lacks made up from the tick's
    facts — and the notes that say so."""
    notes: list[str] = []
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in survey.get("items") or []:
        if not isinstance(it, dict) or not isinstance(it.get("path"), str):
            continue
        b = _int(it.get("bytes"))
        key = _norm(it["path"])
        if b is None or not key.startswith("c:\\") or key in seen:
            continue                       # C:'s own only: a swapFile= on another drive does not fill C:
        seen.add(key)
        row = {"path": it["path"], "key": key, "bytes": b, "file": bool(it.get("file"))}
        if row["file"] and it.get("kind") in _FILE_KINDS:
            row["kind"] = it["kind"]
        rows.append(row)
    before_file_rows = not any(r["file"] for r in rows)
    has = {k: any(_live_kind(r, facts) == k for r in rows) for k in _FILE_KINDS}
    # The vhdx is inside its folder's bytes whenever the distro is (robocopy counts it at its length), so a survey
    # without its row — one from before DGO-4072, or one whose lookup of the distro failed — gets it made up from the
    # tick's length. The swap file is there only while the VM runs: made up only for a survey from before the file
    # rows (the HP's of 12-13 ran with the VM up); a later one without it was taken with the VM down.
    for kind, path, length in (("vhdx", facts.get("vhdx_path"), facts.get("vhdx_size")),
                               ("swap", facts.get("swap_vhdx_path"), facts.get("swap_vhdx"))):
        if has[kind] or (kind == "swap" and not before_file_rows):
            continue
        n = _int(length)
        if path and n is not None and _norm(path).startswith("c:\\") and _norm(path) not in seen:
            rows.append({"path": str(path), "key": _norm(path), "bytes": n, "file": True, "kind": kind,
                         "made_up": True})
            seen.add(_norm(path))
            notes.append(f"survey_without_{kind}_row")
    return rows, notes


def accounted_rows(facts: dict[str, Any], survey: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """The survey's rows, each with its OWN bytes — once, so their sum is what they account for on C: — and the notes
    that say what was made up. One per row: `path`, `bytes` (own), `total` (the row's bytes as surveyed, its surveyed
    children included; 0 when unreadable), `at` (when that figure was measured: the tick's for a live row, else the
    survey's), `category` (CATEGORIES), and `kind` — `vhdx`, `swap` or `recycle` where the tick's live figure stands
    for the row — and `unreadable` where robocopy could not read it. `facts` as `c_drive` takes them, with `at`.
    One swap row takes the tick's swap_vhdx: the one at its path, else the first (the VM started again since the
    survey: a new folder, the same file). Any other is an older VM start's file, at its surveyed bytes — a swap file
    is not sparse, so its length is what it holds. Only C:'s rows count. The notes: `survey_without_<kind>_row` (a row
    made up from the tick's facts) and `<kind>_from_survey` (the tick did not measure it, so its surveyed bytes stand
    in — for the vhdx its length, more than it holds)."""
    facts = _c_only(facts)
    rows, notes = _rows(survey, facts)
    by_key = {r["key"]: r for r in rows}
    children: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        parent = r["key"]
        while "\\" in parent:
            parent = parent.rsplit("\\", 1)[0]
            if parent in by_key:
                children.setdefault(parent, []).append(r)
                break
    at, s_at = _int(facts.get("at")), _int(survey.get("updated_at"))
    hourly = _int(facts.get("on_disk_at")) or at
    on_disk = _int(facts.get("vhdx_on_disk")) if _on_c(facts.get("vhdx_path")) else None
    live = {"vhdx": (on_disk, hourly), "swap": (_int(facts.get("swap_vhdx")), at),
            "recycle": (_int(facts.get("recycle_bin")), hourly)}
    swaps = [r for r in rows if _live_kind(r, facts) == "swap"]
    sp = _norm(facts.get("swap_vhdx_path") or "")
    the_swap = next((r for r in swaps if sp and r["key"] == sp), swaps[0] if swaps else None)
    out: list[dict[str, Any]] = []
    for r in rows:
        kind = _live_kind(r, facts)
        fig, when = live[kind] if kind else (None, None)
        stands = bool(kind) and (kind != "swap" or r is the_swap)
        if stands and fig is not None:
            own = fig                      # what it holds on C: now, as the tick measured it
        else:
            if stands and not r.get("made_up") and f"{kind}_from_survey" not in notes:
                # the tick did not measure it: the survey's bytes stand in — for the vhdx a length, not what it holds
                notes = [*notes, f"{kind}_from_survey"]
            kids = sum(max(0, c["bytes"]) for c in children.get(r["key"], []))
            own, when = (max(0, r["bytes"] - kids) if r["bytes"] >= 0 else 0), s_at
        row = {"path": r["path"], "bytes": own, "total": max(0, r["bytes"]), "at": when,
               "category": "office_disk" if kind == "vhdx" else ("windows" if kind == "swap" else _category(r["path"]))}
        if kind:
            row["kind"] = kind
        if r["bytes"] < 0:
            row["unreadable"] = True
        out.append(row)
    return out, notes


def _on_c(path: Any) -> bool:
    """A path the tick named is C:'s — or names no drive, or there is none (C: when none, lib.sh's rule)."""
    m = re.match(r"(?:\\\\\?\\)?([A-Za-z]):", str(path or ""))
    return (m.group(1).upper() if m else "C") == "C"


def _c_only(facts: dict[str, Any]) -> dict[str, Any]:
    """The swap file's figures stand for C: only when the file is on C: — facts_of's rule, and again for a caller
    that hands the facts in by itself (the vhdx's: see facts_of, c_drive and accounted_rows)."""
    if _on_c(facts.get("swap_vhdx_path")):
        return facts
    return {k: v for k, v in facts.items() if k not in ("swap_vhdx", "swap_vhdx_other", "swap_vhdx_path")}


def c_drive(facts: dict[str, Any] | None, survey: dict[str, Any] | None, guest: dict[str, int] | None,
            now: float, detail: bool = False) -> dict[str, Any] | None:
    """C: accounted for. `facts` is `facts_of()`'s (fresh, with c_free/c_total — None or without them: no
    answer; a vhdx on another drive: no answer, its drive's figures are not C:'s); `survey` is `read_survey()`'s;
    `guest` is `guest_disk()`'s. `detail` adds each category's largest rows (the storage door); the overview carries
    the totals only."""
    if not facts or _int(facts.get("c_total")) is None or _int(facts.get("c_free")) is None:
        return None
    if not _on_c(facts.get("vhdx_path")):
        return None
    facts = _c_only(facts)
    total, free = int(facts["c_total"]), int(facts["c_free"])
    used = total - free
    at = _int(facts.get("at"))
    if at is None and _int(facts.get("age_s")) is not None:
        at = int(now) - int(facts["age_s"])
    out: dict[str, Any] = {"drive": "C:", "at": at, "total": total, "free": free, "used": used}

    hourly = _int(facts.get("on_disk_at")) or at
    gap = vhdx_gap(facts, guest)
    # the paths (the person's profile) and an error's words only at the storage door (`detail`), never in an overview
    vhdx: dict[str, Any] = {k: facts[k] for k in ("vhdx_path", "vhdx_size", "vhdx_sparse")
                            if k in facts and (detail or k not in PRIVATE_HOST_KEYS)}
    if gap:
        vhdx.update(gap)
    elif _int(facts.get("vhdx_on_disk")) is not None:
        vhdx["on_disk"] = int(facts["vhdx_on_disk"])
    if "on_disk" in vhdx:
        vhdx["at"] = hourly
    out["vhdx"] = vhdx or None
    swap = _int(facts.get("swap_vhdx"))
    out["swap"] = ({"bytes": swap, "other": _int(facts.get("swap_vhdx_other")) or 0,
                    **({"path": facts.get("swap_vhdx_path")} if detail else {})}
                   if swap is not None else None)
    rb = _int(facts.get("recycle_bin"))
    out["recycle_bin"] = ({"bytes": rb, "items": _int(facts.get("recycle_bin_items")), "at": hourly}
                          if rb is not None else None)

    sv: dict[str, Any] = {"state": facts.get("survey_state"), "started_at": _int(facts.get("survey_started_at")),
                          "error": facts.get("survey_error") if detail else None}
    # running, and for longer than a survey takes: said, so a screen never waits on it as if it were coming
    sv["slow"] = bool(sv["state"] == "running" and sv["started_at"] and now - sv["started_at"] > SURVEY_SLOW_S)
    if survey:
        s_at = _int(survey.get("updated_at"))
        sv.update(at=s_at, seconds=_int(survey.get("seconds")), rows=len(survey.get("items") or []),
                  age_s=(max(0, int(now - s_at)) if s_at else None))
        sv["stale"] = sv["age_s"] is None or sv["age_s"] > SURVEY_STALE_S
    else:
        sv.update(at=_int(facts.get("survey_at")), rows=0, stale=True)
    out["survey"] = sv

    cats: dict[str, dict[str, Any]] = {c: {"id": c, "label": CATEGORIES[c], "bytes": 0, "at": None, "items": []}
                                       for c in CATEGORIES}
    notes: list[str] = []
    if survey:
        rows, notes = accounted_rows({**facts, "at": at}, survey)
        for r in rows:
            c = cats[r["category"]]
            c["bytes"] += r["bytes"]
            # a category is as old as its oldest part
            c["at"] = r["at"] if c["at"] is None else (c["at"] if r["at"] is None else min(c["at"], r["at"]))
            if detail and r["bytes"] > 0:
                c["items"].append({k: r[k] for k in ("path", "bytes", "total", "kind", "unreadable") if k in r})
    elif _int(facts.get("vhdx_on_disk")) is not None:
        # no survey: what the tick measured by itself — the DGO's disk, the swap and the Recycle Bin
        cats["office_disk"].update(bytes=int(facts["vhdx_on_disk"]), at=hourly)
        if swap is not None:
            cats["windows"].update(bytes=swap, at=at)
        if rb is not None:
            cats["personal"].update(bytes=rb, at=hourly)
        notes.append("no_survey")
    measured = sum(c["bytes"] for c in cats.values())
    for c in cats.values():
        if detail:
            c["items"] = sorted(c["items"], key=lambda i: -i["bytes"])[:ITEMS_PER_CATEGORY]
        else:
            c.pop("items")
    out["categories"] = list(cats.values())
    out["measured"] = measured
    # signed: below 0, C: shrank since the survey (or a folder grew past what it was): the screen says which
    out["unmeasured"] = used - measured
    out["approx"] = bool(notes) or bool(sv.get("stale"))
    out["notes"] = notes
    return out
