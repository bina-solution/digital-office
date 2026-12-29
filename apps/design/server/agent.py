"""agent — Azaria's door (agent.v1), for the two things a person asks of him here: change this design, and build it.

The token is the vault's, by declaration (`token_readers` of apps/azaria/app.json), five minutes in memory; the call is
the one «יומן» makes (apps/calendar/wake.py). What he is sent names the design and the CLI he changes it with: the page
itself stays here, and he reads the part he needs.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

AGENT = os.environ.get("DESIGN_AGENT_URL", "http://azaria:3081").rstrip("/")
AGENT_ID = os.environ.get("DESIGN_AGENT_SERVICE", "azaria")
VAULT = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")

ASK = """{words}

---
זאת בקשה מתוך יישום «עיצוב» של הלשכה, על המסך «{screen}» ({key}) בפרויקט «{project}» ({pid}).{part}
משנים את העיצוב בלבד, לא את הקוד של המוצר ולא שום קובץ אחר. כל שינוי נעשה בפקודה, והאדם רואה אותו על המסך תוך שניות:
- `./dgo design find {pid} {key} "<מילים, .מחלקה או #מזהה>"` — החלקים במסך, והנתיב (sel) של כל אחד
- `./dgo design set {pid} {key} "<sel>" <מאפיין CSS> "<ערך>" --note "<מה זה, בעברית>"` — שינוי חלק אחד
- `./dgo design text {pid} {key} "<sel>" "<הטקסט החדש>"` · `./dgo design hide {pid} {key} "<sel>"` · `./dgo design html {pid} {key} "<sel>" after|before|in|replace "<HTML>"`
- `./dgo design css {pid} {key} "<כללי CSS>"` — כמה חלקים בבת אחת; במקום {key} אפשר `'*'`, על כל המסכים בפרויקט
- `./dgo design changes {pid} {key}` · `./dgo design undo {pid} <id>` · `./dgo design page {pid} {key}` (הדף כולו)
צבעים נכתבים כמשתנים של הלשכה (var(--accent), var(--sky-d)…) ולא כמספרים. לא פותחים דפדפן ולא מצלמים: המסך פתוח עכשיו מול האדם, והוא רואה כל שינוי.
בסוף עונים במשפט אחד או שניים, בעברית: מה השתנה.
"""

SHIP = """לממש במוצר עיצוב שאושר ביישום «עיצוב»: {n} שינויים בפרויקט «{project}» ({pid}).{words}

השינויים, כל אחד עם החלק שהוא נגע בו:
{rows}

---
איך עובדים:
1. פותחים פריט ב־DGO (`./dgo project-pln tasks new DGO "…"`) עם הקישור לעיצוב: {link}
2. קוראים את השינויים המלאים: `./dgo design changes {pid} --state sent --json`. לכל אחד: המסך (key), הנתיב (sel), מה היה ומה צריך להיות. המסך שלפני השינוי: `./dgo design page {pid} <key>`.
3. מממשים בקוד של היישום עצמו, לפי הכללים של הלשכה (AGENTS.md): צבעים דרך המשתנים, בשתי השפות, על הבהיר ועל הכהה, ורק מה שהעיצוב אומר.
4. אחרי שזה חי: `./dgo design done {pid} <id>…` לכל שינוי שמומש, ו־`./dgo design capture {pid}` כדי שהעיצוב יראה שוב את המוצר.
שינוי שאי אפשר לממש נשאר פתוח, ונאמר למה, בפריט.
"""


class NotSent(Exception):
    """Nothing went in: it may be asked again."""


def own_id() -> str:
    try:
        got = re.search(r"/containers/([0-9a-f]{64})/", Path("/proc/self/mountinfo").read_text(encoding="utf-8"))
        return got.group(1) if got else socket.gethostname()
    except OSError:
        return socket.gethostname()


class Door:
    def __init__(self):
        self.token, self.at = "", 0.0

    def _token(self) -> str:
        if self.token and time.time() - self.at < 300:
            return self.token
        req = urllib.request.Request(f"{VAULT}/api/agent-token/{AGENT_ID}", headers={"X-Conn-Container": own_id()})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                self.token = str((json.loads(r.read().decode("utf-8")) or {}).get("token") or "")
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise NotSent(f"the vault did not give the door's token ({str(e)[:120]})") from e
        if not self.token:
            raise NotSent("the vault holds no token for the door")
        self.at = time.time()
        return self.token

    def __call__(self, method: str, path: str, body=None, timeout: float = 120):
        req = urllib.request.Request(AGENT + path, method=method, data=None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"content-type": "application/json", "authorization": "Bearer " + self._token()})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                self.token = ""
            raise NotSent(f"HTTP {e.code} {e.read()[:300].decode('utf-8', 'replace')}") from e
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise NotSent(str(getattr(e, "reason", e))[:200]) from e


class Azaria:
    def __init__(self, door=None):
        self.door = door or Door()

    def open(self, title: str, text: str) -> str:
        """A conversation on the model the person chose for his conversations (the door's /v1/faces, DGO-4344)."""
        face, title = (self.door("GET", "/v1/faces", None, 20) or {}).get("chat") or {}, title[:120]
        said = {k: face[k] for k in ("engine", "app", "model", "effort") if face.get(k)}
        if face.get("engine") == "claude":
            sid = str((self.door("POST", "/v1/sessions", {**said, "title": title, "text": text}) or {}).get("id") or "")
        else:                                    # his own engine takes another model only before the first message
            sid = str((self.door("POST", "/v1/sessions", {"engine": AGENT_ID, "title": title}) or {}).get("id") or "")
            if sid and face.get("provider") and face.get("model"):
                self.door("POST", f"/v1/sessions/{sid}/model", {"provider": face["provider"], **{k: v for k, v in said.items() if k in ("model", "effort")}})
            if sid:
                self.door("POST", f"/v1/sessions/{sid}/messages", {"text": text})
        if not sid:
            raise NotSent("Azaria's door opened no conversation")
        return sid

    def said(self, sid: str) -> dict:
        """Does he still work, his last words, and — when the turn broke — that it did."""
        if not re.fullmatch(r"[\w:.-]{4,120}", sid):
            raise NotSent("no such conversation")
        row = self.door("GET", f"/v1/sessions/{sid}", None, 20) or {}
        got = self.door("GET", f"/v1/sessions/{sid}/messages?limit=80", None, 30) or {}
        evs = [e for e in got.get("events") or [] if isinstance(e, dict)]
        mine = [str(e["text"]).strip() for e in evs if e.get("type") == "assistant" and str(e.get("text") or "").strip()]
        ends = [i for i, e in enumerate(evs) if e.get("type") == "turn.end"]
        over = bool(ends) and not any(e.get("type") == "turn.start" for e in evs[ends[-1] + 1:])
        why = evs[ends[-1]].get("reason") if over else None
        broke = isinstance(why, dict) and why.get("kind") == "error"
        return {"id": sid, "running": not over and row.get("running") is not False, "failed": broke, "words": (mine[-1] if mine else "")[:1200]}
