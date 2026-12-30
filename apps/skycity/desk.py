"""desk.py — what lies before whoever works (DGO-4662): the talk as it goes by, the steps he took, a sheet for each task he is
at, and a cube for each picture, film and recording he handles. All of it is read off the conversation itself.

A TASK IS HIS when he speaks of it again and again, and more so when he moves it (`tasks start|comment|done …`): one mention is a
mention. Which letters begin a task's key nobody writes here: a project is known once somebody used one of its keys with the task
tool, or `UTF-8` would be a task. Its name is what that tool printed beside the key, to anybody.
A COMMAND IS NEVER TOLD, as everywhere in this world: a step is his own words for it, and of a path only a picture's own name.
A page is told what changed since it last asked (`told`): these are the long words, and most desks stand still most of the time.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter, deque

VERBS = r"(show|start|done|take|comment|attach|edit|label|unlabel|link|module|park|rm)"
USED = re.compile(r"\btasks (?:item )?" + VERBS + r" ([A-Z][A-Z0-9]{1,9})-(\d{1,6})\b")
KEY = re.compile(r"(?<![\w/-])([A-Z][A-Z0-9]{1,9})-(\d{1,6})(?![\w-])")
NAMED = re.compile(r"^ {0,4}([A-Z][A-Z0-9]{1,9}-\d{1,6}) {2}(\S.{2,300})\n +state: ", re.M)      # `tasks show`, the one form that says a name and not a state
MEDIA = re.compile(r"(?<![\w.-])([\w.-]{0,120}\w)\.(jpe?g|png|webp|gif|heic|mp4|webm|mov|mkv|mp3|ogg|opus|wav|m4a)\b", re.I)
BEGINS = re.compile(r"<<-?\s*['\"]?(\w+)")
KINDS = {**dict.fromkeys(("jpg", "jpeg", "png", "webp", "gif", "heic"), "picture"), **dict.fromkeys(("mp4", "webm", "mov", "mkv"), "film")}
SHEETS, CUBES, LINES, STEPS, LOOKED = 4, 5, 4, 7, 300      # …and how many of his last mentions say what he is at


def outside(command: str) -> str:
    """The command without the files it writes (`<<'E' … E`): their words are the file's, not his."""
    out, end = [], ""
    for row in command.split("\n"):
        if end:
            end = "" if row.strip() == end else end
            continue
        out.append(row)
        end = (BEGINS.findall(row[:2000]) or [""])[-1]
    return "\n".join(out)


class Desks:
    """`line`, `asked`, `doing`: app.py's own reading of an event, so a desk says it in the same words as the card does."""

    def __init__(self, line, asked, doing):
        self.line, self.asked, self.doing, self.lock = line, asked, doing, threading.Lock()
        self.of, self.names, self.projects, self.rev = {}, {}, set(), int(time.time())      # a server that starts again is ahead of whoever asks

    def keep(self, ids) -> None:
        with self.lock:
            self.of = {k: v for k, v in self.of.items() if k in ids}

    def missed(self, sid: str, got) -> bool:
        """Whether something happened between what this desk knows and the oldest that came."""
        came = [e["seq"] for e in (got.get("events") if isinstance(got, dict) else None) or [] if isinstance(e, dict) and isinstance(e.get("seq"), int)]
        with self.lock:
            d = self.of.get(sid)
            return bool(came) and (d is None or min(came) > d["seq"] + 1)

    def read(self, sid: str, events: list) -> None:
        with self.lock:
            d = self.of.get(sid) or self.of.setdefault(sid, {"seq": -1, "log": deque(maxlen=LINES), "steps": deque(maxlen=STEPS), "refs": deque(maxlen=LOOKED), "first": {}, "media": [], "rev": 0, "last": None})
            for e in sorted((e for e in events if isinstance(e.get("seq"), int)), key=lambda e: e["seq"]):
                if e["seq"] > d["seq"]:
                    self._event(d, e)
                    d["seq"] = e["seq"]
                elif d["log"] and d["log"][-1][2] == e["seq"]:      # the same words, longer now: he is still saying them
                    self._said(d, e)
            seen = self._seen(d)
            if seen != d["last"]:
                self.rev = max(self.rev + 1, int(time.time()))
                d["last"], d["rev"] = seen, self.rev

    def _event(self, d: dict, e: dict) -> None:
        kind, args = str(e.get("type") or ""), e.get("args") if isinstance(e.get("args"), dict) else {}
        text = e.get("text") if isinstance(e.get("text"), str) else ""
        if kind in ("assistant", "text", "user"):
            self._said(d, e)
        if kind == "tool.result":
            for key, name in NAMED.findall(text[:20000]):
                if len(self.names) < 5000 or key in self.names:
                    self.names[key] = self.line(name, 90)
            return
        if kind == "tool.call":
            said = self.doing([e])["now"]
            if said and (not d["steps"] or d["steps"][-1] != said):
                d["steps"].append(self.line(said, 70))
            text = json.dumps(args, ensure_ascii=False)[:20000].replace("\\n", "\n")
            opened = str(args.get("file_path") or args.get("path") or "")      # one he looked at himself: the door hands that one over, by the step's id (DGO-4639)
            seen = opened.rsplit("/", 1)[-1] if opened.startswith("/") else ""
            seen = seen if MEDIA.fullmatch("x." + seen.rpartition(".")[2]) else ""
            names = [f"{name}.{ext}" for name, ext in MEDIA.findall(text.replace(opened, "") if seen else text)] + ([seen] if seen else [])
            for name in names:
                one = [KINDS.get(name.rpartition(".")[2].lower(), "sound"), self.line(name, 40)]
                key = str(e.get("id") or "") if name == seen else next((m[2] for m in d["media"] if m[:2] == one and len(m) > 2), "")
                d["media"] = [*(m for m in d["media"] if m[:2] != one), [*one, key] if key else one][-CUBES:]
        elif kind not in ("assistant", "text"):
            return                                         # what was said to him names many tasks; what he says and does names his
        text = outside(text[:20000])
        moved = {f"{p}-{n}": verb for verb, p, n in USED.findall(text)}
        self.projects.update(k.split("-")[0] for k in moved)
        for key in {f"{p}-{n}" for p, n in KEY.findall(text) if p in self.projects}:
            d["refs"].append((key, 1 if moved.get(key, "show") == "show" else 4))
            d["first"].setdefault(key, e["seq"])

    def _said(self, d: dict, e: dict) -> None:
        if str(e.get("type")) == "user":
            who, what = self.asked([e])
            row = ["you", (who + ": " if who else "") + what, e["seq"]] if what else None
        else:
            what = self.line(e.get("text") if isinstance(e.get("text"), str) else "", 170)
            row = ["him", what, e["seq"]] if what else None
        if not row:
            return
        last = d["log"][-1] if d["log"] else None
        if last and last[0] == row[0] and (last[2] == row[2] or row[1].startswith(last[1].rstrip("…")[:60])):
            d["log"].pop()
        d["log"].append(row)

    def _seen(self, d: dict) -> dict:
        score = Counter()
        for key, n in d["refs"]:
            score[key] += n
        his = sorted((k for k, n in score.most_common(SHEETS) if n > 1), key=lambda k: d["first"][k])
        return {"log": [r[:2] for r in d["log"]], "steps": list(d["steps"]), "tasks": [[k, self.names.get(k, "")] for k in his], "media": d["media"]}

    def holds(self, sid: str, key: str) -> str:
        """picture, film or sound: what of his lies on his desk by this step's id; "" when nothing does."""
        with self.lock:
            return next((m[0] for m in (self.of.get(sid) or {}).get("media", []) if m[2:] == [key]), "")

    def told(self, known: str = "") -> dict:
        """The desks that changed since `known`, the number the page was told last."""
        since = int(known) if re.fullmatch(r"\d{1,12}", known or "") else 0
        with self.lock:
            if since > self.rev:
                since = 0
            return {"desks": {k: v["last"] for k, v in self.of.items() if v["last"] and v["rev"] > since}, "desk_rev": self.rev}
