"""Sign in with GitHub — GitHub's own device flow, through GitHub's own CLI (`gh auth login --web`).

The owner, 2026-11-27 (DGO-2623): «צריך פשוט יישום כמו גיטהאב דסקטופ … אני נכנס פעם אחת מתחבר ואז יש לך שליטה מלאה על
חשבון הגיטהאב שלי … תדאג שאני יוכל לחבר את שתי החשבונות». He signs in on github.com itself — github.com/login/device and
the one-time code this screen shows — and approves there. The token goes from GitHub to this app's server and from there
into the vault through the very path a pasted token takes (POST /api/accounts: verified against GitHub, then stored).
Nobody types it, nobody sees it, and nothing stays behind: the CLI's config lives in a temporary folder that is removed
once the account is stored. One sign-in is one account; a second GitHub login is a second sign-in.
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

import httpx

# what «full control» of the account needs: code and Actions, organisations, hooks, keys, deletion, packages (GHCR)
SCOPES = os.environ.get("GIT_GH_SCOPES") or ("repo,workflow,admin:org,admin:repo_hook,admin:public_key,delete_repo,"
                                             "read:user,user:email,write:packages,read:packages,gist")
SELF = os.environ.get("GIT_SELF_URL") or "http://127.0.0.1:8978"
WAIT_S = 900                                   # a device code lives 15 minutes on GitHub's side
CODE = re.compile(r"one-time code:\s*([A-Z0-9]{4}-[A-Z0-9]{4})")
URL = re.compile(r"https://github\.com/login/device\S*")
_jobs: dict = {}
_lock = threading.Lock()


def _public(j: dict) -> dict:
    return {k: j.get(k) for k in ("state", "code", "url", "login", "id", "error")}


def start() -> dict:
    if not shutil.which("gh"):
        return {"state": "failed", "error": "GitHub's CLI (gh) is not in this image"}
    job = uuid.uuid4().hex[:12]
    cfg = tempfile.mkdtemp(prefix="gh-login-")
    env = {**os.environ, "GH_CONFIG_DIR": cfg, "BROWSER": "true", "NO_COLOR": "1", "GH_NO_UPDATE_NOTIFIER": "1",
           "GH_PROMPT_DISABLED": "1"}
    p = subprocess.Popen(["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web",
                          "--skip-ssh-key", "--insecure-storage", "--scopes", SCOPES],
                         env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    j = {"state": "starting", "code": None, "url": "https://github.com/login/device", "out": [], "proc": p,
         "cfg": cfg, "env": env, "at": time.time()}
    with _lock:
        _jobs[job] = j
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    end = time.time() + 25
    while time.time() < end and not j["code"] and j["state"] == "starting":
        time.sleep(0.2)
    if not j["code"]:
        j["error"] = j.get("error") or ("GitHub gave no code: " + " ".join(j["out"])[-300:])
        return {"job": job, **_public(j), "state": "failed"}
    return {"job": job, **_public(j)}


def state(job: str) -> dict:
    j = _jobs.get(job)
    return _public(j) if j else {"state": "unknown", "error": "no such sign-in"}


def _run(job: str) -> None:
    j = _jobs[job]
    p = j["proc"]
    try:
        for line in p.stdout:
            line = line.strip()
            if line:
                j["out"].append(line[:200])
            m = CODE.search(line)
            if m and not j["code"]:
                j["code"], j["state"] = m.group(1), "waiting"
                try:                                       # «Press Enter to open github.com in your browser…»
                    p.stdin.write("\n")
                    p.stdin.flush()
                except OSError:
                    pass
            u = URL.search(line)
            if u:
                j["url"] = u.group(0)
            if time.time() - j["at"] > WAIT_S:
                p.kill()
                break
        rc = p.wait(timeout=30)
        if rc != 0:
            j["state"], j["error"] = "failed", "the sign-in ended without an account: " + " ".join(j["out"][-3:])
            return
        tok = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"], env=j["env"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        if not tok:
            j["state"], j["error"] = "failed", "GitHub signed in but gave no token"
            return
        r = httpx.post(f"{SELF}/api/accounts", json={"provider": "github", "method": "pat", "token": tok}, timeout=60)
        tok = None
        body = r.json() if r.content else {}
        if r.status_code == 200 and body.get("stored"):
            j["state"], j["id"], j["login"] = "done", body.get("id"), body.get("login")
        else:
            j["state"], j["error"] = "failed", str(body.get("error") or body)[:300]
    except Exception as e:                                 # noqa: BLE001 — the screen is told, never a traceback
        j["state"], j["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    finally:
        shutil.rmtree(j["cfg"], ignore_errors=True)
        j["proc"] = None
