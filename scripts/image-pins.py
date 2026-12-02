#!/usr/bin/env python3
"""image-pins — the digest pins of every third-party image: list them, ask the registries about them, and name
exactly what to change when a pin is moved on purpose.

    python3 scripts/image-pins.py                        # every pin, offline: reference, where, and what has no digest
    python3 scripts/image-pins.py --check                # ask each registry what each pin's TAG names today
    python3 scripts/image-pins.py --check --only postgres  # …only the references whose name holds «postgres»
    python3 scripts/image-pins.py --resolve postgres:17  # the index digest one tag names today

A pin is `name:tag@sha256:<index digest>` (gate G15, scripts/refactor/image-pin-lint.py, reads the same files: every
`image:` of apps/*/docker-compose*.yml and platform-base/*/docker-compose*.yml, every FROM of every Dockerfile). The tag
says which line the pin follows; the digest is what runs. Moving a pin is a decision, so this tool only TELLS: for a
tag that names another digest now it prints the new reference and every `path:line` that carries the old one, and
the change is made in the files with an editor (the owner's standing rule: files are edited with the file tools,
never patched by a script), then proven like any change — a take recreates each service whose line changed, and a
moved base rebuilds every image built FROM it.

It never pulls. A digest is read with a HEAD on the registry's manifest, with the OCI index and Docker manifest-list
types first in Accept, so it is the multi-arch INDEX's digest — the one `docker pull name:tag` records — and no layer
moves. (A HEAD is not counted against Docker Hub's pull limit; a GET is, and is used only when a registry answers a
HEAD with no Docker-Content-Digest.) An anonymous token is fetched where the registry asks for one (Docker Hub, GHCR,
quay.io, codeberg.org, lscr.io all do) — no credential is read or sent.

Exit: 0 every pin is what its tag names today (or, without --check, every third-party reference has a digest);
1 something to look at — a moved tag, a reference with no digest, or a registry that would not answer.
"""
import argparse
import hashlib
import importlib.util
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parents[1]

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])
INDEX_TYPES = ("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json")
AGENT = "image-pins/1"
TIMEOUT = 30


def _gate():
    """G15's own reader, so the two never disagree about which references are third-party."""
    path = REPO / "scripts" / "refactor" / "image-pin-lint.py"
    spec = importlib.util.spec_from_file_location("image_pin_lint", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse(ref):
    """`name:tag[@digest]` -> (registry host, repository, tag). Docker Hub's short names expand to library/*."""
    ref = ref.split("@", 1)[0]
    name, tag = ref, "latest"
    if ":" in ref.rsplit("/", 1)[-1]:
        name, tag = ref.rsplit(":", 1)
    first = name.split("/", 1)[0]
    if "/" in name and ("." in first or ":" in first or first == "localhost"):
        return first, name.split("/", 1)[1], tag
    if first == "docker.io" and "/" in name:
        name = name.split("/", 1)[1]
    return "registry-1.docker.io", (name if "/" in name else "library/" + name), tag


def _open(method, url, headers):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": AGENT, **headers})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def _token(challenge, repo):
    """An anonymous bearer token from the realm a registry's 401 names, for pulling `repo`."""
    fields = dict(re.findall(r'(\w+)="([^"]*)"', challenge or ""))
    if "realm" not in fields:
        return None
    query = {"scope": fields.get("scope") or f"repository:{repo}:pull"}
    if fields.get("service"):
        query["service"] = fields["service"]
    with _open("GET", fields["realm"] + "?" + urllib.parse.urlencode(query), {}) as r:
        doc = json.load(r)
    return doc.get("token") or doc.get("access_token")


def resolve(ref):
    """-> {digest, type} for what `name:tag` names today, or {error}. A HEAD; a GET only if the HEAD carried no digest."""
    host, repo, tag = parse(ref)
    url = f"https://{host}/v2/{repo}/manifests/{urllib.parse.quote(tag, safe='')}"
    headers = {"Accept": ACCEPT}
    for method in ("HEAD", "GET"):
        for attempt in (1, 2):
            try:
                with _open(method, url, headers) as r:
                    digest = r.headers.get("Docker-Content-Digest")
                    kind = (r.headers.get("Content-Type") or "").split(";")[0].strip()
                    if method == "GET":
                        digest = "sha256:" + hashlib.sha256(r.read()).hexdigest()
                    if digest:
                        return {"digest": digest, "type": kind}
                    break                                   # a HEAD with no digest: read the manifest itself
            except urllib.error.HTTPError as e:
                body = e.read()[:300].decode("utf-8", "replace")
                if e.code == 401 and attempt == 1 and "Authorization" not in headers:
                    try:
                        tok = _token(e.headers.get("WWW-Authenticate"), repo)
                    except (urllib.error.URLError, ValueError, TimeoutError) as te:
                        return {"error": f"no token: {te}"}
                    if tok:
                        headers["Authorization"] = f"Bearer {tok}"
                        continue
                hint = " — the registry gives no anonymous pull of it" if e.code in (401, 403) else ""
                return {"error": f"HTTP {e.code}{hint}" + (f": {body.strip()[:160]}" if body.strip() else "")}
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                return {"error": f"unreachable: {e}"}
    return {"error": "the registry named no digest"}


def pins(only=None):
    """{reference as written: [where…]} for every third-party reference G15 reads."""
    refs = _gate().references()
    if refs is None:
        raise SystemExit("image-pins: a compose file did not parse (image-pin-lint says which)")
    out = {}
    for r in refs:
        if r["party"] != "third" or (only and only not in r["ref"]):
            continue
        out.setdefault(r["ref"], []).append(r["where"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="ask each registry what each pin's tag names today")
    ap.add_argument("--only", help="only the references whose name holds this text")
    ap.add_argument("--resolve", metavar="NAME:TAG", help="print the index digest one tag names today, and stop")
    args = ap.parse_args()

    if args.resolve:
        got = resolve(args.resolve)
        if "error" in got:
            print(f"image-pins: {args.resolve}: {got['error']}", file=sys.stderr)
            return 1
        single = "" if got["type"] in INDEX_TYPES else f"   (a single-platform manifest: {got['type']})"
        print(f"{args.resolve.split('@', 1)[0]}@{got['digest']}{single}")
        return 0

    found = pins(args.only)
    if not found:
        print("image-pins: no third-party reference" + (f" holds «{args.only}»" if args.only else " at all"))
        return 1
    attention = 0
    by_tag = {}
    for ref, wheres in found.items():
        by_tag.setdefault(ref.split("@", 1)[0], []).append((ref, wheres))
    for tagref in sorted(by_tag):
        for ref, wheres in sorted(by_tag[tagref]):
            pinned = ref.split("@", 1)[1] if "@" in ref else None
            if not args.check:
                state = "pinned" if pinned else "NO DIGEST"
                attention += 0 if pinned else 1
                print(f"{state:9}  {ref}  ({len(wheres)})")
                if not pinned:
                    for w in wheres:
                        print(f"           {w}")
                continue
            got = resolve(tagref)
            if "error" in got:
                attention += 1
                print(f"UNRESOLVED {ref}\n           {got['error']}")
                for w in wheres:
                    print(f"           {w}")
                continue
            single = "" if got["type"] in INDEX_TYPES else f"  (single-platform: {got['type']})"
            if pinned == got["digest"]:
                print(f"same       {ref}  ({len(wheres)}){single}")
                continue
            attention += 1
            print(f"{'MOVED' if pinned else 'NO DIGEST':10} {ref}{single}")
            print(f"           today: {tagref}@{got['digest']}")
            for w in wheres:
                print(f"           edit   {w}")
    if args.check:
        print(f"\n{len(found)} reference(s) asked; {attention} to look at" + ("" if attention else " — every pin is what its tag names today"))
    else:
        print(f"\n{len(found)} third-party reference(s); {attention} with no digest. `--check` asks the registries.")
    return 1 if attention else 0


if __name__ == "__main__":
    raise SystemExit(main())
