#!/usr/bin/env python3
"""What the office browser says to a person is in the office's language (DGO-3868).

    python3 apps/browser42/test_pick.py
"""
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
HEBREW = re.compile("[א-ת]")


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tmp = Path(tempfile.mkdtemp())
os.environ["OFFICE_LOCALE_FILE"] = str(tmp / "locale.json")
os.environ["BROWSER42_DATA_DIR"] = str(tmp)
handoff, reaper, logins = load("handoff"), load("reaper"), load("logins")
fails = []
for lang in (None, "he", "en"):
    if lang:
        (tmp / "locale.json").write_text(json.dumps({"active": lang}), encoding="utf-8")
    said = {"waking": handoff.waking_page("bank")}
    handoff.write_record("bank", "needed", app="mail", sentence="x", data=tmp)
    said["ended"] = handoff.write_record("bank", "failed", data=tmp)["sentence"]
    for marker in (None, *reaper.AWAKE_WHY, "other"):
        with mock.patch.object(reaper, "newest_marker", lambda: (marker, 95.0)):
            said[f"awake:{marker}"] = reaper.awake_reason(5, 100, False, now=100.0)
    said["task"], said["off"] = reaper.awake_reason(5, 100, True), reaper.awake_reason(5, 0, False)
    calls = []
    with mock.patch.object(logins, "_call", lambda path, body=None, *a, **k: calls.append(body)), \
            mock.patch.object(logins, "plane_exists", lambda cid: False), mock.patch.object(logins, "plane_write", lambda *a, **k: None):
        for source in ("chrome", "plane"):
            logins.plane_keep_aside("https://site.example", "u", "p", source=source)
    said["kept"] = " ".join(str(c.get(k)) for c in calls if c for k in ("title", "wizard", "now"))
    for where, text in said.items():
        if not text or bool(HEBREW.search(text)) != (lang != "en"):
            fails.append(f"{where} in {lang}: {text[:160]}")
    if f'<html lang="{lang or "he"}"' not in said["waking"]:
        fails.append(f"the waking page names another language in {lang}")
print("\n".join(["pick: FAILED"] + fails) if fails else "pick: ok — the waking page, an ended hand-off, why it is awake and a kept password, in both languages")
sys.exit(bool(fails))
