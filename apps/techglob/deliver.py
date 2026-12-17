"""deliver — techglob's files to the public door: vps1's folder of the site, then the sites app's sync (DGO-2820).

The public sites of the office are rows of vps1's `sites` app that it serves from `/opt/bina-sites/<id>/site`
(apps/sites/AGENT.md, «mode: office»), so this is the same road: the files that changed since the last push go
over the `computers` door (the office's one way to run a command on a machine — never SSH of our own) as one
gzip'd tar in base64 slices, the folder is backed up before it is touched (the newest KEEP copies are kept), the tar
is unpacked, and vps1's sites app is asked to sync — the moment the world sees it.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import tarfile
import time
import urllib.request
import uuid

DATA = os.environ.get("TECHGLOB_DATA", "/data")
SITE_DIR = os.path.join(DATA, "site")
PUSHED = os.path.join(DATA, "pushed.json")
COMPUTERS = os.environ.get("COMPUTERS_URL", "http://computers:8977").rstrip("/")
MACHINE = os.environ.get("TECHGLOB_MACHINE", "computer_ssh-00000005")         # vps1, as the HP's computers names it
SITE_ID = os.environ.get("TECHGLOB_SITE_ID", "techglob")
ROOT = os.environ.get("TECHGLOB_SITE_ROOT", "/opt/bina-sites/techglob")
CHECKOUT = os.environ.get("TECHGLOB_PUBLIC_CHECKOUT", "/root/digital-office")  # vps1's checkout (./scripts/dc)
SLICE = 600_000            # base64 characters per call: computers takes at most 1 MB of stdin
KEEP = 14                  # backups of the served folder kept on vps1


def write_local(files: dict[str, bytes]) -> int:
    """The rendered site into data/techglob/site (the office's own copy, and the preview). Answers files changed."""
    n = 0
    for rel, data in files.items():
        p = os.path.join(SITE_DIR, rel)
        try:
            with open(p, "rb") as fh:
                if fh.read() == data:
                    continue
        except FileNotFoundError:
            pass
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, p)
        n += 1
    return n


def exec_on(command: str, stdin: str | None = None, timeout: int = 120) -> dict:
    token = os.environ.get("COMPUTERS_EXEC_TOKEN") or ""
    if not token:
        raise RuntimeError("no COMPUTERS_EXEC_TOKEN (the vault's computers-exec-token is not granted to techglob)")
    body: dict = {"command": command, "timeout": timeout}
    if stdin is not None:
        body["stdin"] = stdin
    req = urllib.request.Request(f"{COMPUTERS}/api/computers/{MACHINE}/exec", data=json.dumps(body).encode(),
                                 method="POST", headers={"content-type": "application/json",
                                                         "authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout + 30) as r:
        return json.loads(r.read().decode("utf-8"))


def _ok(res: dict, what: str) -> dict:
    if res.get("code") != 0:
        raise RuntimeError(f"{what}: exit {res.get('code')}: {(res.get('stderr') or res.get('stdout') or '')[-300:]}")
    return res


def push(files: dict[str, bytes], force: bool = False) -> dict:
    """The files whose bytes differ from the last push (all of them with `force`) to ROOT/site on vps1."""
    manifest = {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}
    try:
        with open(PUSHED, encoding="utf-8") as fh:
            old = json.load(fh)
    except (FileNotFoundError, ValueError):
        old = {}
    changed = sorted(p for p in files if force or old.get(p) != manifest[p])
    if not changed:
        return {"ok": True, "changed": 0}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in changed:
            info = tarfile.TarInfo(p)
            info.size, info.mtime, info.mode = len(files[p]), int(time.time()), 0o644
            tf.addfile(info, io.BytesIO(files[p]))
    b64 = base64.b64encode(buf.getvalue()).decode()
    token = uuid.uuid4().hex[:12]
    inc = f"{ROOT}/incoming/{token}.b64"
    _ok(exec_on(f"mkdir -p {ROOT}/site {ROOT}/incoming {ROOT}/backups && find {ROOT}/incoming -name '*.b64' "
                f"-mmin +120 -delete"), "prepare")
    for i in range(0, len(b64), SLICE):
        _ok(exec_on(f"cat >> {inc}", stdin=b64[i:i + SLICE], timeout=120), f"slice {i // SLICE + 1}")
    res = _ok(exec_on(
        f"set -e; cd {ROOT}; "
        f"if [ -n \"$(ls -A site)\" ]; then tar -czf backups/site-$(date -u +%Y%m%dT%H%M%SZ).tgz site; fi; "
        f"base64 -d {inc} | tar -xz --no-same-owner -C site; rm -f {inc}; "
        # pruned only after the unpack worked: pushes that fail mid-way never push the last good copy out
        f"ls -1t backups/site-*.tgz 2>/dev/null | tail -n +{KEEP + 1} | xargs -r rm -f; "
        f"echo files=$(find site -type f | wc -l)", timeout=300), "unpack")
    with open(PUSHED + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({**old, **manifest}, fh)
    os.replace(PUSHED + ".tmp", PUSHED)
    return {"ok": True, "changed": len(changed), "bytes": len(b64), "vps1": (res.get("stdout") or "").strip()[-200:]}


def sync() -> dict:
    """vps1's sites app takes the folder into what it serves (its «sync»), through vps1's own ./scripts/dc."""
    # the app answers with the whole site's view (tens of KB): it is read there, and only what is needed comes back
    py = ("import json,urllib.request as u;r=u.urlopen(u.Request(\"http://127.0.0.1:8979/api/sites/" + SITE_ID +
          "/sync\",data=b\"{}\",method=\"POST\",headers={\"content-type\":\"application/json\"}),timeout=580);"
          "d=json.loads(r.read());x=d.get(\"result\") or {};"
          "print(json.dumps({\"ok\":d.get(\"ok\"),\"error\":d.get(\"error\"),\"result\":{k:x.get(k) for k in "
          "(\"ok\",\"files\",\"bytes\",\"warning\",\"reason\")}}))")
    res = _ok(exec_on(f"cd {CHECKOUT} && ./scripts/dc exec -T sites python3 -c '{py}'", timeout=600), "sync")
    out = (res.get("stdout") or "").strip()
    try:
        got = json.loads(out[out.index("{"):])
    except ValueError:
        return {"ok": False, "answer": out[-300:]}
    r = got.get("result") or {}
    return {"ok": bool(got.get("ok")) and r.get("ok") is not False, "files": r.get("files"),
            "answer": {k: v for k, v in r.items() if v is not None} or got.get("error")}
