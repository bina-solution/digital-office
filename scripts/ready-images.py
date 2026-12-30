#!/usr/bin/env python3
"""ready-images.py — which of this office's own images can be fetched ready-made instead of built (DGO-3804).

A new machine built every image of the office: most of the ~15 minutes of a first `dgo run`. .github/workflows/images.yml
publishes one image per app directory, tagged with the commit it was built from, so a service whose build here is that
same build is answered with the image's name. stdin: the compiled compose config as JSON. stdout:
    PULL <published image:commit> <the tag the service runs> <service…>
    BUILD <every other service that builds here>
A service qualifies only when its image is not on this machine yet (named in $HAVE_NOT, one per line), it builds an app's
own directory (or one of BELOW) with its own Dockerfile, its build args are the Dockerfile's defaults, and that directory is the commit's.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.realpath(os.environ["ROOT"])
APP_DIR = re.compile(r"^(?:apps|platform-base)/([a-z0-9][a-z0-9-]*)$")
#: published too, though built below their app's root (images.yml): with them the whole core is fetched, nothing built
BELOW = {"apps/dgo-extend/carrier": "dgo-carry", "platform-base/traefik/socket-proxy": "socket-proxy"}
PUBLISHED = re.compile(r"^(ghcr\.io/[^/]+/digital-office)/[^/:]+")


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True)


def app_of(build) -> str | None:
    """The app whose published image this build is, or None."""
    build = {"context": build} if isinstance(build, str) else build
    if not isinstance(build, dict) or set(build) - {"context", "dockerfile", "args"}:
        return None
    if str(build.get("dockerfile") or "Dockerfile") not in ("Dockerfile", "./Dockerfile"):
        return None
    d = os.path.relpath(os.path.realpath(os.path.join(ROOT, str(build.get("context") or "."))), ROOT)
    m = APP_DIR.match(d)
    name = m.group(1) if m else BELOW.get(d)
    if not name:
        return None
    args = build.get("args") or {}
    if args:
        try:
            with open(os.path.join(ROOT, d, "Dockerfile"), encoding="utf-8") as f:
                defaults = dict(re.findall(r"^ARG +([A-Za-z0-9_]+)=(\S*)", f.read(), re.M))
        except OSError:
            return None
        if not isinstance(args, dict) or any(defaults.get(k, "").strip("\"'") != str(v) for k, v in args.items()):
            return None
    if git("diff", "--quiet", "HEAD", "--", d).returncode or git("ls-files", "-o", "--exclude-standard", "--", d).stdout.strip():
        return None
    return name


def main() -> int:
    services = json.load(sys.stdin).get("services") or {}
    builds = {s: v for s, v in sorted(services.items()) if isinstance(v, dict) and v.get("build")}
    absent = set(os.environ.get("HAVE_NOT", "").split())
    head = git("rev-parse", "HEAD").stdout.strip()
    base = next((m.group(1) for m in (PUBLISHED.match(str(v.get("image") or "")) for v in builds.values()) if m), "")
    pulls: dict = {}
    for s, v in builds.items():
        image = str(v.get("image") or "")
        app = app_of(v["build"]) if base and head and image in absent else None
        if app:
            pulls.setdefault((f"{base}/{app}:{head}", image), []).append(s)
    for (source, image), users in pulls.items():
        print("PULL", source, image, *users)
    pulled = {s for users in pulls.values() for s in users}
    print("BUILD", *(s for s in builds if s not in pulled))
    return 0


if __name__ == "__main__":
    sys.exit(main())
