#!/usr/bin/env python3
"""image-pin-lint — gate G15: every third-party image is pinned to an immutable reference.

    python3 scripts/refactor/image-pin-lint.py              # the gate (a missing digest is WARNED about)
    python3 scripts/refactor/image-pin-lint.py --digests    # a missing digest fails too
    python3 scripts/refactor/image-pin-lint.py --self-test  # the rule, on documents written here
    python3 scripts/refactor/image-pin-lint.py --list       # every reference read: where, reference, kind

WHAT IT READS

Every `image:` of every `apps/*/docker-compose*.yml` and `platform-base/*/docker-compose*.yml`, and
every `FROM` of every Dockerfile the tree tracks (`git ls-files`; legacy/, ci-artifacts/,
context/private/research/, context/private/obsidian/ and `*.template` are not built, so not read). It fails when it read no
compose file, no Dockerfile or no third-party reference at all: a gate that read nothing is not green.

WHY THIS GATE EXISTS

The offline bundle (see packaging/README.md) is built by resolving every image the compiled
stack references and writing its layers into one archive. That artifact is then signed and shipped
to a customer who has NO registry access. Two properties have to hold, and neither is free:

  1. The bundle must be REPRODUCIBLE. `glitchtip/glitchtip` with no tag means "whatever :latest
     resolved to on the machine that happened to build the bundle". Two builds a week apart
     produce different artifacts from identical source, and the signature attests to nothing you
     can name.

  2. The bundle must be COMPLETE. Anything not pinned at build time is something the customer's
     machine would have to fetch at run time — which is exactly the external dependency the whole
     single-file design exists to remove.

And every office that is not airgapped pulls its third-party images from a public registry the
first time it needs them. A TAG is the publisher's to move: Docker Hub re-pushed `postgres:17` on
2026-11-24, and on 2026-11-25 the MacBook and vps1 each ran a different build of `postgres:17`,
neither of them the one the tag named that day (DGO-2540, measured). Only a digest names content.

This gate does NOT apply to first-party images. Those are built from this repo by `dgo run`, so
their content is pinned by the commit, not by a tag. First-party is what SOME service builds: a
sidecar that runs its app's image names that image and carries no `build:` of its own (compose
stamps the building service's name on an image, so two services building one Dockerfile are two
image ids under one tag) — the name is still this repo's output, whichever service is asked. A
reference whose name is a variable (`n8nio/runners:${N8N_VERSION:?…}`, `FROM n8nio/n8n:${N8N_VERSION}`)
is a human's choice in `.env`, listed by --list as `dynamic` and not judged here.

THE LEVELS

Tag (always refused): no tag at all, or a floating tag (`:latest`, `:stable`, `:main`…) with no
digest beside it.

Digest: a third-party reference carries the digest of its multi-arch INDEX with the tag beside it,
`postgres:17@sha256:…` — the tag says which line the pin follows, the digest is what runs, and
`scripts/image-pins.py` re-resolves them on purpose (it reads, it never pulls). A malformed digest
is refused, and so is one tag pinned to two digests anywhere in the tree (a bundle saves a pinned image
by its tag, so it would keep one of the two). A missing digest — or a digest with no tag beside it — is WARNED about by default (each
one named, and annotated in a GitHub Actions log) and refused with `--digests`: AGENTS.md rule 8,
warn first, then refuse. DIGESTS_REFUSED below is the switch, moved when no office's branch still
carries an unpinned reference.

THE OFFLINE BUNDLE, AND WHY A DIGEST NO LONGER BREAKS IT

`docker save`/`load` carries RepoTags, not RepoDigests (moby#43570). Saved by a digest reference, an
image is written with NO name at all; and an engine filled by `docker load` cannot find
`postgres:17@sha256:…`, because a load never records a digest. So the split is: pin digests in the
compose files (what a registry-pulling office runs and what every build pulls); SAVE by the tag
(packaging/build-bundle.sh and packaging/android/engine/guest-box.sh tag each pinned image with its
tag first); run tags on an engine a load filled (packaging/make-runtime-compose.py drops the digest
from the customer's compose) — or give that engine the digest references the box pulled
(packaging/android/engine/guest.sh, the phone's guest, whose office runs this repo's own compose);
and attest the digest in the bundle's manifest (`images.txt` records the pinned reference).
"""
import argparse
import os
import pathlib
import re
import subprocess
import sys

try:
    import yaml
except ImportError:
    print("image-pin-lint: pyyaml required", file=sys.stderr)
    raise SystemExit(2)

REPO = pathlib.Path(__file__).resolve().parents[2]

# AGENTS.md rule 8, the stage this gate is in: False warns about a third-party reference with no
# digest, True refuses it (what `--digests` does today). Moved in a commit of its own once every
# office's branch is clean — the warnings name each reference that would fail.
DIGESTS_REFUSED = False

# Tags that are, by construction, a moving target.
FLOATING = {"latest", "stable", "main", "master", "edge", "dev", "nightly", "release"}

# Images built by THIS repo and referenced by a local tag rather than a build: context.
# They are the commit's output, so a tag is the right reference — there is no upstream to drift.
FIRST_PARTY_PREFIXES = ("digital-office-",)
FIRST_PARTY_SUFFIXES = ("-local:latest",)

DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")

# Not built from this tree's head: archives, scratch output, notes. `*.template` is a file an app
# copies from, with placeholders where the image goes.
SKIP_DIRS = ("legacy/", "ci-artifacts/", "context/private/research/", "context/private/obsidian/")
# …and, where there is no git to ask, the directories an office fills that nothing tracks.
UNTRACKED_DIRS = {".git", "node_modules", "data", ".generated", "__pycache__", ".venv", "ci-artifacts"}


def is_first_party(image: str) -> bool:
    return image.startswith(FIRST_PARTY_PREFIXES) or image.endswith(FIRST_PARTY_SUFFIXES)


def split_ref(image: str):
    """-> (name, tag or None, digest or None). Handles a registry host with a port."""
    digest = None
    if "@" in image:
        image, digest = image.split("@", 1)
    # a colon is only a tag separator if it is after the last slash (else it is a host:port)
    tag = None
    last_slash = image.rfind("/")
    colon = image.rfind(":")
    if colon > last_slash:
        image, tag = image[:colon], image[colon + 1:]
    return image, tag, digest


def static_ref(image: str) -> str:
    """The reference as compose ships it: `${VAR:-default}` read as its default."""
    return re.sub(r"\$\{[^}:]+:-([^}]*)\}", r"\1", image)


def third_party(docs):
    """`{image: [where…]}` for every image that NO service builds, from `{where: compose document}`.

    A service that BUILDS its image from this repo is first-party by definition: the name beside
    `build:` is where the result is stored (a local tag, or the GHCR name CI pushes the same build
    to — `ghcr.io/…/<app>:${IMAGE_TAG:-latest}` since images are built in CI), not an upstream
    that can drift. The name lists below were the whole rule, and they predate that naming: 18
    first-party images were reported as "floating", which kept this gate red for a reason it says
    it does not have. And the name stays first-party for a service that only NAMES it.
    """
    seen, built = [], built_images(docs)
    for where, doc in docs.items():
        for svc in ((doc or {}).get("services") or {}).values():
            img = (svc or {}).get("image")
            if not img:
                continue
            img = static_ref(str(img))
            if not svc.get("build") and "${" not in img:   # fully dynamic — a human chose this
                seen.append((img, where))
    found = {}
    for img, where in seen:
        if img not in built:
            found.setdefault(img, []).append(where)
    return found


def built_images(docs):
    """Every image name a service builds (the name beside `build:`), from `{where: compose document}`."""
    built = set()
    for doc in docs.values():
        for svc in ((doc or {}).get("services") or {}).values():
            if (svc or {}).get("image") and svc.get("build"):
                built.add(static_ref(str(svc["image"])))
    return built


def compose_paths():
    return sorted(REPO.glob("apps/*/docker-compose*.yml")) + sorted(REPO.glob("platform-base/*/docker-compose*.yml"))


def compose_docs():
    """`{path: document}` for every compose file this gate reads, or None when one does not parse."""
    paths = compose_paths()
    if not paths:
        raise SystemExit("image-pin-lint: FAIL — no compose file under apps/*/ or platform-base/*/, so nothing was checked")
    docs = {}
    for compose in paths:
        try:
            docs[compose.relative_to(REPO).as_posix()] = yaml.safe_load(compose.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            print(f"image-pin-lint: {compose.relative_to(REPO)}: unparseable: {exc}", file=sys.stderr)
            return None
    return docs


def image_lines(text):
    """`{reference: [line numbers]}` of the `image:` lines of a compose file's text."""
    out = {}
    for n, line in enumerate(text.splitlines(), 1):
        m = re.match(r"""^\s*image:\s*["']?([^"'\s#]+)""", line)
        if m:
            out.setdefault(static_ref(m.group(1)), []).append(n)
    return out


def dockerfile_paths():
    """Every Dockerfile the tree tracks. Outside a git checkout, every file named like one."""
    try:
        listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True).stdout
        names = [p for p in listed.decode("utf-8", "replace").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        # no git here (a tarball, a container that distrusts the checkout's owner): walk the tree, but not what no
        # build reads — an office's data/, the compile in .generated/, node_modules, git's own store
        names = []
        for top, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in UNTRACKED_DIRS]
            names += [pathlib.Path(top, f).relative_to(REPO).as_posix() for f in files]
    if not names:
        raise SystemExit("image-pin-lint: FAIL — the tree lists no file at all (git ls-files), so no Dockerfile was read")
    out = []
    for rel in names:
        base = rel.rsplit("/", 1)[-1]
        if rel.startswith(SKIP_DIRS) or base.endswith(".template"):
            continue
        if base.startswith(("Dockerfile", "Containerfile")) or base.endswith((".Dockerfile", ".dockerfile")):
            if (REPO / rel).is_file():
                out.append(rel)
    return sorted(out)


def from_refs(text):
    """`[(line, reference)]` of a Dockerfile: each FROM's image, with stages, `scratch` and ARGs read as such.

    `FROM [--platform=…] <image> [AS <stage>]`, continuation lines joined; a later `FROM <stage>`
    names a stage, not an image, and is left out, as is `scratch`. An image with a `$` in it comes
    from an ARG and is returned as it is — the caller reads it as dynamic.
    """
    out, stages = [], {"scratch"}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        start, line = i + 1, lines[i]
        while line.rstrip().endswith("\\") and i + 1 < len(lines):
            i += 1
            line = line.rstrip()[:-1] + " " + lines[i]
        i += 1
        words = line.split("#", 1)[0].split() if not line.lstrip().startswith("#") else []
        if not words or words[0].upper() != "FROM":
            continue
        words = words[1:]
        while words and words[0].startswith("--"):
            words = words[1:]
        if not words:
            continue
        image = words[0]
        if len(words) >= 3 and words[1].upper() == "AS":
            stages.add(words[2].lower())
        if image.lower() in stages:
            continue
        out.append((start, image))
    return out


def references(docs=None):
    """Every image reference the gate reads, as dicts: where (path:line), ref, kind, verdict input.

    kind: `compose` or `from`; `party`: `first` (some service builds it, or this repo names it so),
    `dynamic` (its name is a variable) or `third`.
    """
    docs = compose_docs() if docs is None else docs
    if docs is None:
        return None
    built = built_images(docs)
    third = third_party(docs)
    refs = []
    for rel in sorted(docs):
        lines_of = image_lines((REPO / rel).read_text(encoding="utf-8"))
        for ref, lines in sorted(lines_of.items()):
            party = "third" if rel in third.get(ref, []) and not is_first_party(ref) else (
                "dynamic" if "${" in ref else "first")
            for n in lines:
                refs.append({"where": f"{rel}:{n}", "ref": ref, "kind": "compose", "party": party})
        # a third-party image the YAML names on no line of its own (a folded scalar, an anchor): judged all the same
        for ref, wheres in sorted(third.items()):
            if rel in wheres and ref not in lines_of:
                refs.append({"where": f"{rel}:0", "ref": ref, "kind": "compose", "party": "third"})
    dockerfiles = dockerfile_paths()
    if not dockerfiles:
        raise SystemExit("image-pin-lint: FAIL — read no Dockerfile at all (git ls-files), so no FROM was checked")
    for rel in dockerfiles:
        for n, ref in from_refs((REPO / rel).read_text(encoding="utf-8", errors="replace")):
            if "$" in ref:
                party = "dynamic"
            elif ref in built or is_first_party(ref):
                party = "first"
            else:
                party = "third"
            refs.append({"where": f"{rel}:{n}", "ref": ref, "kind": "from", "party": party})
    return refs


def verdict(image, digests=False):
    """-> (level, why): level `fail`, `warn` or None, for a third-party reference."""
    if is_first_party(image):
        return None, ""
    _name, tag, digest = split_ref(image)
    if digest is not None and not DIGEST.match(digest):
        return "fail", f"'{digest}' is not a digest (sha256: and 64 hex digits)"
    if tag is None and digest is None:
        return "fail", "no tag at all — resolves to :latest at build time"
    if tag in FLOATING and digest is None:
        return "fail", f"floating tag ':{tag}'"
    level = "fail" if (digests or DIGESTS_REFUSED) else "warn"
    if digest is None:
        return level, "no @sha256: digest — the tag is the publisher's to move (scripts/image-pins.py --resolve)"
    if tag is None:
        return level, "a digest with no tag beside it — keep the tag: it is the line scripts/image-pins.py follows"
    return None, ""


def split_pins(refs):
    """`{name:tag: {digest: [where…]}}` for every tag pinned to MORE than one digest across the tree.

    A bundle saves a pinned image under its tag (build-bundle.sh, guest-box.sh: a saved digest reference has no
    name), so one tag carrying two digests would leave one of the two images out of the bundle, silently.
    """
    seen = {}
    for r in refs:
        name, tag, digest = split_ref(r["ref"])
        if digest and tag:
            seen.setdefault(f"{name}:{tag}", {}).setdefault(digest, []).append(r["where"])
    return {tagref: by for tagref, by in seen.items() if len(by) > 1}


def problems_of(images, digests=False):
    """`[(image, where, why)]` — the references that FAIL (compatibility: the tag level, and --digests)."""
    out = []
    for image, where in sorted(images.items()):
        level, why = verdict(image, digests)
        if level == "fail":
            out.append((image, where, why))
    return out


def self_test() -> int:
    """The rule on documents written here: what it must catch, and what it must leave alone."""
    app = "ghcr.io/acme/office/app:${IMAGE_TAG:-latest}"
    pinned = "postgres:17@sha256:" + "a" * 64
    svc = lambda image, build=False: {"image": image, **({"build": {"context": "."}} if build else {})}  # noqa: E731
    doc = lambda **services: {"services": services}                                                      # noqa: E731
    why = lambda docs, digests=False: [w for _i, _where, w in problems_of(third_party(docs), digests)]   # noqa: E731
    lvl = lambda image, digests=False: verdict(image, digests)[0]                                         # noqa: E731
    df = ("# syntax=docker/dockerfile:1\nARG N8N_VERSION\nFROM --platform=$BUILDPLATFORM golang:1.27@sha256:" + "b" * 64
          + " AS build\nRUN go build\nFROM python:3.12-slim \\\n  AS app\nfrom build as again\nFROM app\nFROM scratch\n"
          + "FROM n8nio/n8n:${N8N_VERSION}\n# FROM commented:1\n")
    cases = [
        ("an upstream image on a floating tag is caught",
         why({"a.yml": doc(db=svc("postgres:latest"))}) == ["floating tag ':latest'"]),
        ("an upstream image with no tag is caught",
         why({"a.yml": doc(db=svc("postgres"))}) == ["no tag at all — resolves to :latest at build time"]),
        ("a tag-pinned upstream image is warned about, not failed, while digests are warned",
         why({"a.yml": doc(db=svc("postgres:17.2"))}) == [] and lvl("postgres:17.2") == ("fail" if DIGESTS_REFUSED else "warn")),
        ("…and fails with --digests",
         why({"a.yml": doc(db=svc("postgres:17.2"))}, digests=True) != []),
        ("a digest with its tag beside it passes at every level",
         lvl(pinned) is None and lvl(pinned, digests=True) is None and why({"a.yml": doc(db=svc(pinned))}, digests=True) == []),
        ("a floating tag WITH a digest is pinned (the digest is what runs)",
         lvl("redis:latest@sha256:" + "c" * 64, digests=True) is None),
        ("a malformed digest is refused at every level",
         lvl("postgres:17@sha256:abc") == "fail" and lvl("postgres:17@md5:" + "a" * 32) == "fail"),
        ("a digest with no tag beside it is warned about (refused with --digests)",
         lvl("postgres@sha256:" + "a" * 64) == ("fail" if DIGESTS_REFUSED else "warn")
         and lvl("postgres@sha256:" + "a" * 64, digests=True) == "fail"),
        ("a service that builds its image is first-party, whatever the tag",
         why({"a.yml": doc(app=svc(app, build=True))}) == []),
        ("a sidecar that NAMES an image its app builds is first-party too",
         why({"a.yml": doc(app=svc(app, build=True), net=svc(app), door=svc(app))}) == []),
        ("…also when the builder is declared in another compose file",
         why({"a.yml": doc(app=svc(app, build=True)), "b.yml": doc(side=svc(app))}) == []),
        ("the same name with NO service building it is an upstream on a floating tag",
         why({"a.yml": doc(net=svc(app), door=svc(app))}) == ["floating tag ':latest'"]),
        ("a registry host with a port is not read as a tag",
         why({"a.yml": doc(x=svc("registry.local:5000/tool"))}) == ["no tag at all — resolves to :latest at build time"]),
        ("a variable image name is a human's choice, not judged",
         third_party({"a.yml": doc(r=svc("n8nio/runners:${N8N_VERSION:?set it}"))}) == {}),
        ("FROM: flags skipped, stages and scratch left out, ARG kept as written, continuations joined",
         from_refs(df) == [(3, "golang:1.27@sha256:" + "b" * 64), (5, "python:3.12-slim"),
                           (10, "n8nio/n8n:${N8N_VERSION}")]),
        ("compose image lines are found with their line numbers, quotes and comments off",
         image_lines("services:\n  a:\n    image: 'x:1'  # c\n  b:\n    image: ${I:-y:2}\n") == {"x:1": [3], "y:2": [5]}),
        ("one tag pinned to two digests is found; one digest in two places is not",
         list(split_pins([{"ref": pinned, "where": "a:1"}, {"ref": pinned, "where": "b:2"},
                          {"ref": "postgres:17@sha256:" + "d" * 64, "where": "c:3"}])) == ["postgres:17"]
         and split_pins([{"ref": pinned, "where": "a:1"}, {"ref": pinned, "where": "b:2"}]) == {}),
    ]
    bad = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print(("  ok    " if ok else "  FAIL  ") + name)
    print(f"image-pin-lint self-test: {len(cases) - len(bad)}/{len(cases)}")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--digests", action="store_true",
                    help="a third-party reference with no @sha256: digest fails (the next stage)")
    ap.add_argument("--self-test", action="store_true", help="prove the rule on documents written here")
    ap.add_argument("--list", action="store_true", help="print every reference read: where, reference, kind, party")
    args = ap.parse_args()
    if args.self_test:
        return self_test()

    refs = references()
    if refs is None:
        return 2
    if args.list:
        for r in refs:
            print(f"{r['where']}\t{r['ref']}\t{r['kind']}\t{r['party']}")
        return 0
    third = [r for r in refs if r["party"] == "third"]
    if not third:
        print("image-pin-lint: FAIL — read ZERO third-party image references, so nothing was checked")
        return 1

    fails, warns = [], []
    for r in third:
        level, why = verdict(r["ref"], args.digests)
        if level:
            (fails if level == "fail" else warns).append((r, why))
    for tagref, by in sorted(split_pins(third).items()):
        for digest, wheres in sorted(by.items()):
            for where in wheres:
                fails.append(({"ref": f"{tagref}@{digest}", "kind": "pin", "where": where},
                              f"{tagref} is pinned to {len(by)} digests in the tree — one tag, one digest, or a "
                              f"bundle saved by the tag keeps only one of them"))
    gha = os.environ.get("GITHUB_ACTIONS") == "true"
    files = len({r["where"].rsplit(":", 1)[0] for r in refs})
    for title, rows in (("FAIL — an image not pinned, or one tag pinned two ways", fails),
                        ("WARNING — not pinned by digest yet", warns)):
        if not rows:
            continue
        print(f"image-pin-lint: {title} ({len(rows)})\n")
        for r, why in rows:
            print(f"  {r['ref']}\n      {why}\n      {r['kind']} at {r['where']}")
            if gha:
                path, line = r["where"].rsplit(":", 1)
                print(f"::{'error' if rows is fails else 'warning'} file={path},line={max(int(line), 1)}::G15 {r['ref']}: {why}")
        print()
    pinned = sum(1 for r in third if split_ref(r["ref"])[2])
    print(f"read {files} file(s): {len(refs)} reference(s), {len(third)} third-party, {pinned} of them pinned by digest"
          f" ({len(warns)} warned, {len(fails)} failed)")
    if fails:
        print("\nPin each to a digest with its tag beside it (scripts/image-pins.py --resolve <name:tag>).")
        print("See packaging/README.md for why the bundle cannot tolerate a moving tag.")
        return 1
    level = "tag+digest" if (args.digests or DIGESTS_REFUSED) else "tag (digests warned)"
    print(f"OK — every third-party reference pinned at the {level} level")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
