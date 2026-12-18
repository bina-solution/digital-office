#!/usr/bin/env python3
"""desktop_app — the desktop app beside THIS DGO: which version is installed, which one is out for it, and what
`dgo run` does about it (DGO-3546, the owner's msg 5267: «התקנה משורת פקודה … יתקין בצורה רשמית ויפתח חלון … ומשקף
אם יש כבר גרסה מותקנת, ועדכונים»).

    scripts/desktop_app.py plan  --asset <name> [--installed V] [--repo DIR]
    scripts/desktop_app.py fetch --asset <name> [--installed V] [--repo DIR] --to FILE

<name> is the installer's name without `dgo-desktop-` (packaging/desktop/electron-builder.yml artifactName):
win-x64.exe, mac-arm64.dmg, mac-x64.dmg, linux-amd64.deb, linux-x86_64.rpm.

ONE decision for every system. Windows (dgo.cmd → scripts/windows/desktop-app.ps1), macOS (the host's dgo, after the
guest's run) and a Linux desktop (the end of `dgo run`, scripts/desktop-app.sh) each only read what is installed, run
the system's own installer and open the window; what to install, and the line that says it, are decided here.

The version offered is the newest public release that is not older than this DGO: the public «latest» when it is at
least the DGO's own tag and holds this system's installer, else the release of that tag itself when it is published. Never an older one — 0.3.12's app
is the white window (DGO-3532), and a DGO on 0.4.0 is never handed it. Both are asked as GitHub's redirects (no
account, no API quota), like the app's own update check (packaging/desktop/src/local.js LATEST_URL); a draft release
answers 404, so only what a person can download is offered.

`plan` prints one JSON object: {action: install|update|current|none, installed, office, offered, url, line}. It never
fails its caller over the network: a GitHub that does not answer is said in `line`, with action "none". DGO_DESKTOP_APP=0
(the environment, or the DGO's .env — read here for every system) is {action: "off"}: nothing is said or done.
`fetch` downloads the offered installer and checks it against the release's digest — the file beside it
(`<installer>.sha256`, .github/workflows/desktop-app.yml), else GitHub's own record of the asset; a file whose digest
does not match, or has none, is removed and refused (exit 1). Stdlib only.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import version_fact  # noqa: E402  (beside this file, in every DGO)

PUBLIC_REPO = "bina-solution/digital-office"     # the same as packaging/desktop/src/local.js PUBLIC_REPO
GITHUB = "https://github.com/" + PUBLIC_REPO
API = "https://api.github.com/repos/" + PUBLIC_REPO
ASSETS = ("win-x64.exe", "mac-arm64.dmg", "mac-x64.dmg", "linux-amd64.deb", "linux-x86_64.rpm")
DOWNLOAD_PAGE = "https://www.digital-office.co.il/download.html"
SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def parse(v):
    """A version in semver's shape (v0.4.0, 0.3.8-hp.9; a deb's 0.4.0~rc.1 is read as 0.4.0-rc.1), or None."""
    m = SEMVER.match(str(v or "").strip().replace("~", "-"))
    if not m:
        return None
    pre = tuple(int(p) if p.isdigit() else p for p in m.group(4).split(".")) if m.group(4) else ()
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))), pre


def newer(a, b):
    """Whether version a comes after version b in semver's order: a release after the pre-releases of its own number,
    pre-release identifiers compared one by one (numbers as numbers, before words). Unreadable → False."""
    x, y = parse(a), parse(b)
    if not x or not y:
        return False
    if x[0] != y[0]:
        return x[0] > y[0]
    if not x[1] or not y[1]:
        return not x[1] and bool(y[1])
    for p, q in zip(x[1], y[1]):
        if p == q:
            continue
        if isinstance(p, int) != isinstance(q, int):
            return isinstance(q, int)                  # a word comes after a number
        return p > q
    return len(x[1]) > len(y[1])


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):      # the redirect IS the answer: never followed
        return None


def where(url, timeout=15):
    """(status, Location) of a HEAD of url, redirects not followed; (0, why) when GitHub did not answer."""
    opener = urllib.request.build_opener(_Stay)
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "dgo-desktop-app"})
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.headers.get("Location", "")
    except urllib.error.HTTPError as e:
        # the status and the redirect's Location are the whole answer of a HEAD: a 3xx comes here because it is not
        # followed, a 404 is «not published»; a HEAD has no body to read
        status, location = e.code, e.headers.get("Location", "") if e.headers else ""
        e.close()
        return status, location
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 0, str(getattr(e, "reason", e))[:160]


def latest(timeout=15):
    """The version the public «latest» names (…/releases/tag/v0.3.12 → '0.3.12'), '' when none; or raises with why."""
    status, loc = where(GITHUB + "/releases/latest", timeout)
    if status == 0:
        raise OSError("GitHub did not answer: %s" % loc)
    m = re.search(r"/releases/tag/v(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$", loc or "")
    return m.group(1) if (status in (301, 302, 303, 307, 308) and m) else ""


def asset_url(version, asset):
    return "%s/releases/download/v%s/dgo-desktop-%s" % (GITHUB, version, asset)


def published(version, asset, timeout=15):
    """Whether that version's release has the installer for download (a redirect to the file; a draft is 404)."""
    status, _ = where(asset_url(version, asset), timeout)
    return status in (301, 302, 303, 307, 308)


def office_version(repo):
    """This DGO's own version: the nearest v* tag (0.4.0-rc.1), and how many commits came after it."""
    f = version_fact.fact(repo)
    return f["version"], f["ahead"]


def plan(asset, installed, repo, *, ask_latest=latest, ask_published=published):
    installed = (installed or "").strip()
    out = {"action": "none", "installed": installed, "office": "", "offered": "", "url": "", "line": ""}
    try:
        office, ahead = office_version(repo)
    except Exception as e:                            # no git here, or no commit: say it, decide nothing
        out["line"] = "the desktop app: this DGO's version could not be read (%s)" % str(e)[:160]
        return out
    out["office"] = office + ("+%d" % ahead if ahead else "")
    has = "%s installed" % installed if installed else "not installed"
    if not parse(office):
        out["line"] = "the desktop app: %s; this DGO has no version tag, so no app version is matched to it" % has
        return out
    try:
        pub = ask_latest()
    except OSError as e:
        out["line"] = "the desktop app: %s; %s — asked again at the next dgo run" % (has, e)
        return out
    # «latest» only with this system's installer in it: a release whose build for one system failed is published
    # without that file (fail-fast is off), and the DGO's own tag is asked instead
    if pub and not newer(office, pub) and ask_published(pub, asset):
        offered = pub
    elif ask_published(office, asset):
        offered = office
    else:
        # a public «latest» that is not older but has no file for this system is said as that: v0.4.0 went public with
        # no installer at all (DGO-3605), and the line called it «older» than this DGO's 0.4.0-rc.1
        why = ("the public one, %s, has no installer for this system" % pub if pub and not newer(office, pub)
               else "the public one is %s, older" % pub if pub else "the public one is not out")
        out["line"] = ("the desktop app: %s; none is published for this DGO's version %s yet (%s) — the next dgo run "
                       "installs it once it is out" % (has, out["office"], why))
        return out
    out.update(offered=offered, url=asset_url(offered, asset))
    if not installed or not parse(installed):
        out["action"] = "install"
        out["line"] = "the desktop app: %s — %s is out for this DGO (%s)" % (has, offered, out["office"])
    elif newer(offered, installed):
        out["action"] = "update"
        out["line"] = "the desktop app: %s — %s is out, an update" % (has, offered)
    else:
        out["action"] = "current"
        out["line"] = "the desktop app: %s, the newest for this DGO (%s)" % (has, out["office"])
    return out


def _get(url, timeout):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "dgo-desktop-app"}),
                                  timeout=timeout)


def digest_of(url, timeout=60):
    """The sha256 the release gives for its installer: the file beside it (`<installer>.sha256`), else GitHub's own
    record of the asset — a release made before the files were attached has only that (v0.3.12, measured 2026-12-17)."""
    try:
        with _get(url + ".sha256", timeout) as r:
            return (r.read(4096).decode("ascii", "replace").split() or [""])[0].lower()
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        e.close()
    m = re.search(r"/releases/download/(v[^/]+)/([^/]+)$", url)
    if not m:
        return ""
    with _get("%s/releases/tags/%s" % (API, m.group(1)), timeout) as r:
        release = json.load(r)
    asset = next((a for a in release.get("assets", []) if a.get("name") == m.group(2)), {})
    return str(asset.get("digest") or "").replace("sha256:", "").lower()


def fetch(url, to, timeout=60):
    """Download url to `to` and check it against the release's digest; the file is kept only when they match."""
    def get(u):
        return _get(u, timeout)
    want = digest_of(url, timeout)
    if not re.fullmatch(r"[0-9a-f]{64}", want):
        raise ValueError("the digest beside %s is not a sha256: %r" % (url, want[:80]))
    folder = os.path.dirname(os.path.abspath(to))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".dgo-desktop.", dir=folder)
    h = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as f, get(url) as r:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != want:
            raise ValueError("%s does not match its digest (%s, the release says %s)" % (url, h.hexdigest(), want))
        os.replace(tmp, to)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return want


def declared_off(repo):
    """DGO_DESKTOP_APP=0 — in the environment or the DGO's .env — asks for nothing at all (a server with a screen).
    Read here for every system: Windows' side never sees the distro's environment, so its .env is read for it."""
    if os.environ.get("DGO_DESKTOP_APP") == "0":
        return True
    try:
        with open(os.path.join(repo, ".env"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return False
    return re.search(r"""(?m)^DGO_DESKTOP_APP=["']?0["']?[ \t]*\r?$""", text) is not None


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):           # its lines carry «—»: UTF-8 whoever started it (G10)
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="desktop_app.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("verb", choices=("plan", "fetch"))
    ap.add_argument("--asset", required=True, choices=ASSETS)
    ap.add_argument("--installed", default="", help="the version installed on this computer, '' for none")
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--to", help="fetch: where the installer goes")
    a = ap.parse_args(argv)
    if declared_off(a.repo):
        print(json.dumps({"action": "off", "line": ""}))
        return 0 if a.verb == "plan" else 2
    p = plan(a.asset, a.installed, a.repo)
    if a.verb == "plan":
        print(json.dumps(p))                          # ASCII: read by PowerShell from wsl.exe as well
        return 0
    if not a.to:
        ap.error("fetch needs --to")
    if p["action"] not in ("install", "update"):
        print(p["line"], file=sys.stderr)
        return 2
    try:
        digest = fetch(p["url"], a.to)
    except (OSError, ValueError) as e:
        print("the desktop app %s could not be downloaded: %s (the download page: %s)"
              % (p["offered"], str(e)[:200], DOWNLOAD_PAGE), file=sys.stderr)
        return 1
    print(json.dumps(dict(p, file=a.to, sha256=digest)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
