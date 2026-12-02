"""meet-zoom — Zoom's documented API for ONE account, through a Server-to-Server OAuth app (the official-api rung).

What it reads: the cloud recordings of the meetings a user of the account HOSTED. A meeting the other side hosted is
not here at all — Zoom keeps its recording in the host's account (provider.json says so, and what covers those).

Nothing in this file knows the office: no vault, no disk layout, no «פגישות». It takes the three values of the S2S
app as arguments, holds them as attributes of one object and never prints, returns or raises them. `http` is the one
function that touches the network; the tests replace it with a stand-in.

Sources (read 2026-11-24, DGO-2364): developers.zoom.us/docs/internal-apps/s2s-oauth (token: POST zoom.us/oauth/token,
grant `account_credentials`, one hour, no refresh token) · /docs/api/meetings (GET /users/{userId}/recordings, at most
a month per call, `next_page_token`; each file has `download_url`, read with `Authorization: Bearer`).
"""
import base64
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

TOKEN_URL = "https://zoom.us/oauth/token"
API = "https://api.zoom.us/v2"
# which picture of the meeting is «the video», best first (Zoom writes several views of one meeting)
VIDEO_ORDER = ("shared_screen_with_speaker_view", "shared_screen_with_gallery_view", "speaker_view", "gallery_view",
               "shared_screen", "active_speaker")
WINDOW_DAYS = 30                                   # GET …/recordings refuses a longer range


class ZoomError(Exception):
    """A named state the screen and the CLI can say: key-missing, key-refused, scope-missing, rate-limited,
    not-found, unreachable, bad-answer. `detail` is Zoom's own sentence, never a credential."""

    def __init__(self, state: str, detail: str = "", retry_after: int = 0):
        super().__init__("%s: %s" % (state, detail))
        self.state, self.detail, self.retry_after = state, detail, retry_after


def http(method: str, url: str, headers: dict, data: bytes | None = None, dest: str | None = None, timeout: int = 60):
    """One request. Returns (status, headers, body) — or, with `dest`, streams the body to that path and returns
    (status, headers, {"bytes", "sha256"}). An HTTP refusal is returned, not raised; no answer at all raises."""
    # The key never follows a redirect: a file's address answers 302 to Zoom's CDN, and urllib copies a request's
    # headers to the next one — so Authorization is an UNREDIRECTED header (the second reader).
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={k: v for k, v in headers.items() if k.lower() != "authorization"})
    for k, v in headers.items():
        if k.lower() == "authorization":
            req.add_unredirected_header(k, v)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ZoomError("unreachable", str(getattr(e, "reason", e))[:160])
    with resp:
        if dest is None:
            return resp.status, dict(resp.headers), resp.read()
        h, n = hashlib.sha256(), 0
        with open(dest, "wb") as f:
            for block in iter(lambda: resp.read(1 << 20), b""):
                f.write(block)
                h.update(block)
                n += len(block)
        return resp.status, dict(resp.headers), {"bytes": n, "sha256": h.hexdigest()}


def _said(body) -> str:
    """Zoom's own words out of an error body ({"code", "message"} or {"reason", "error"}), cut short."""
    try:
        j = json.loads(body if isinstance(body, (bytes, str)) else b"{}")
        return str(j.get("message") or j.get("reason") or j.get("error_description") or j.get("error") or "")[:200]
    except (ValueError, AttributeError):
        return ""


class Zoom:
    def __init__(self, account_id: str, client_id: str, client_secret: str, http=http, clock=time.time):
        if not (account_id and client_id and client_secret):
            raise ZoomError("key-missing", "the Server-to-Server app's three values are not all there")
        self._account, self._id, self._secret = account_id, client_id, client_secret
        self._http, self._clock = http, clock
        self._token, self._until = "", 0.0

    def __repr__(self):                               # an object that is printed by accident says nothing
        return "<Zoom account>"

    # ── the token ───────────────────────────────────────────────────────────────────────────────────────────
    def token(self, fresh: bool = False) -> str:
        if self._token and not fresh and self._clock() < self._until - 60:
            return self._token
        basic = base64.b64encode(("%s:%s" % (self._id, self._secret)).encode()).decode()
        url = TOKEN_URL + "?" + urllib.parse.urlencode({"grant_type": "account_credentials", "account_id": self._account})
        status, _, body = self._http("POST", url, {"Authorization": "Basic " + basic, "Accept": "application/json"}, b"")
        if status in (400, 401):
            raise ZoomError("key-refused", _said(body) or "Zoom refused the app's values (deactivated, or typed wrong)")
        if status != 200:
            raise ZoomError("bad-answer", "the token door answered %s" % status)
        try:
            j = json.loads(body)
            self._token, self._until = str(j["access_token"]), self._clock() + float(j.get("expires_in") or 3600)
        except (ValueError, KeyError, TypeError):
            raise ZoomError("bad-answer", "the token door answered something that is not a token")
        return self._token

    # ── a read ──────────────────────────────────────────────────────────────────────────────────────────────
    def get(self, path: str, params: dict | None = None) -> dict:
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        for attempt in (1, 2):
            status, headers, body = self._http("GET", url, {"Authorization": "Bearer " + self.token(fresh=attempt == 2),
                                                            "Accept": "application/json"})
            if status == 401 and attempt == 1:
                continue                             # a token that ended a minute early: once, with a new one
            break
        if status == 200:
            try:
                return json.loads(body)
            except ValueError:
                raise ZoomError("bad-answer", "Zoom answered something that is not JSON")
        said = _said(body)
        if status == 429:
            try:
                wait = int(float({k.lower(): v for k, v in headers.items()}.get("retry-after") or 0))
            except ValueError:
                wait = 0
            raise ZoomError("rate-limited", said, retry_after=wait)
        if status in (400, 401, 403) and "scope" in said.lower():
            raise ZoomError("scope-missing", said)
        if status == 401:
            raise ZoomError("key-refused", said)
        if status == 404:
            raise ZoomError("not-found", said)
        raise ZoomError("bad-answer", "%s %s" % (status, said))

    def recordings(self, user: str, since: date, until: date) -> list[dict]:
        """Every meeting of `user` (an e-mail or a user id; never «me» with an S2S app) that has a cloud recording
        and began between the two days, oldest first. Asked a month at a time, page by page."""
        if not user:
            raise ZoomError("key-missing", "which Zoom user's recordings to read was not said")
        found, seen, start = [], set(), since
        while start <= until:
            end = min(start + timedelta(days=WINDOW_DAYS - 1), until)
            page = ""
            while True:
                params = {"from": start.isoformat(), "to": end.isoformat(), "page_size": 300}
                if page:
                    params["next_page_token"] = page
                j = self.get("/users/%s/recordings" % urllib.parse.quote(user, safe="@."), params)
                for m in j.get("meetings") or []:
                    if isinstance(m, dict) and m.get("uuid") and m["uuid"] not in seen:
                        seen.add(m["uuid"])
                        found.append(m)
                page = str(j.get("next_page_token") or "")
                if not page:
                    break
            start = end + timedelta(days=1)
        found.sort(key=lambda m: str(m.get("start_time") or ""))
        return found

    def download(self, url: str, dest: str) -> dict:
        """One recording file to `dest`: {"bytes", "sha256"}. The token goes in the header, never in the address."""
        for attempt in (1, 2):
            status, _, got = self._http("GET", url, {"Authorization": "Bearer " + self.token(fresh=attempt == 2)}, None, dest)
            if status == 401 and attempt == 1:
                continue
            break
        if status != 200 or not isinstance(got, dict):
            raise ZoomError("not-found" if status == 404 else "bad-answer", "the file's door answered %s" % status)
        return got


def _size(f: dict) -> int:
    try:
        return int(f.get("file_size") or 0)
    except (TypeError, ValueError):
        return 0


def pick_files(meeting: dict) -> dict:
    """Of a meeting's recording files, the one «פגישות» takes: the best video, else the sound alone — of the files Zoom
    has finished («completed»). `pieces`: how many separate pieces Zoom keeps of that same kind of file (a host who
    stopped and started the cloud recording leaves one per stretch, each with its own `recording_start`)."""
    done = [f for f in meeting.get("recording_files") or []
            if isinstance(f, dict) and f.get("status") == "completed" and f.get("download_url")]
    videos = [f for f in done if str(f.get("file_type")).upper() == "MP4"]
    videos.sort(key=lambda f: (VIDEO_ORDER.index(f.get("recording_type")) if f.get("recording_type") in VIDEO_ORDER
                               else len(VIDEO_ORDER), -_size(f)))
    sounds = [f for f in done if str(f.get("file_type")).upper() == "M4A"]
    chosen = videos[0] if videos else (sounds[0] if sounds else None)
    same = [f for f in done if chosen and f.get("file_type") == chosen.get("file_type")
            and f.get("recording_type") == chosen.get("recording_type")]
    pieces = len({str(f.get("recording_start") or f.get("id") or i) for i, f in enumerate(same)}) if chosen else 0
    return {"video": videos[0] if videos else None, "audio": sounds[0] if sounds else None, "pieces": pieces}


def ready(meeting: dict) -> bool:
    """Zoom has finished every video and sound file of the recording (its transcript, its chat or a file of another
    kind still being made does not hold the meeting back), and there is one to take."""
    files = [f for f in meeting.get("recording_files") or [] if isinstance(f, dict)]
    media = [f for f in files if str(f.get("file_type")).upper() in ("MP4", "M4A")]
    if not media or any(f.get("status") != "completed" for f in media):
        return False
    got = pick_files(meeting)
    return bool(got["video"] or got["audio"])
