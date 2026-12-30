#!/usr/bin/env python3
"""platform manager — the reconciler/compiler behind `dgo reconcile`.

    apps/*/app.json  +  platform.state.yaml   ->   .generated/   ->   docker compose

Pure function of (catalog, state). Produces the compose include chain today; the
authentik blueprint, console modules and connections consumers are added as apps migrate.

The LEGACY LANE is what makes an incremental refactor safe: services not yet migrated are
still included from production/compose.yml, so the rendered system stays byte-identical
(gate G1) at every step. When apps/ owns everything, the legacy include disappears.

Verbs:
    plan           resolve + print the dependency graph and what would change (no writes)
    render         write .generated/ only
    up             render, then docker compose up -d --remove-orphans
    validate       structural-validate every manifest against platform/schema/app.schema.json
    compose-files  print the canonical -f list (the one answer to "which files are the stack?")
    services       print the compose SERVICE names a lane must start, DERIVED from the graph
"""
import argparse, hashlib, shutil, json, pathlib, re, sys, subprocess, types
import contextlib, functools, os, stat, tempfile, threading

try:
    import yaml
except ImportError:
    sys.exit("PyYAML required: pip install pyyaml")



def read_yaml(text):
    """`yaml.safe_load`, by the C reader where PyYAML has one: the same reading, about eight times sooner (DGO-3360)."""
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


REPO = pathlib.Path(__file__).resolve().parents[2]
# The reverse plane (apps of ANOTHER office, shown here) lives in its own module beside this one:
# its rules are pure functions of a declaration, and keeping them out of this file is what lets the
# phase-3 gate exercise them without the compiler, the catalogue or a machine.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import serve  # noqa: E402  (must come after REPO/sys.path, and it imports nothing from here)

# Where a manifest lives is not cosmetic — it IS its layer, and the loader enforces it.
#   platform/       layer 1 mechanism: the schema + this compiler. No app manifests.
#   platform-base/  layers 1-2: the base every deployment needs (edge, identity, state,
#                   automation, the shell). Not things a user chooses to install.
#   apps/           layer 3 ONLY: the installable surface — what a user adds or removes.
# Splitting the tree this way means "what can I uninstall?" is answered by `ls apps/`
# rather than by reading 25 manifests.
BASE = REPO / "platform-base"
APPS = REPO / "apps"
# instances/ holds an app's further copies (DGO-1920): each folder GENERATED from platform.state.yaml
# `app_instances:` and its template app by platform/manager/instances.py, never edited, never committed.
# An instance has its template's layer, so this root takes every layer.
INSTANCES = REPO / "instances"
CATALOG_ROOTS = {BASE: (1, 2), APPS: (3,), INSTANCES: (1, 2, 3)}
STATE = REPO / "platform.state.yaml"
# What a fresh install starts from. The office's own file is written at runtime and belongs to the
# deployment (like `.env` beside `.env.ex`); this one is tracked and never written by anything but a
# person. ensure_state() below is the one place the two meet, and it only ever CREATES the office's
# file — it never replaces one. See platform.state.default.yaml's header for the whole argument.
DEFAULT_STATE = REPO / "platform.state.default.yaml"
# The reason a person gives for rendering an office that lost most of its apps on purpose (DGO-3095):
# `render --allow-shrink "<why>"`, or the same sentence in the environment for a caller that has no
# argv of its own. See refuse_shrink().
SHRINK_ENV = "DGO_ALLOW_SHRINK"
SCHEMA = REPO / "platform/schema/app.schema.json"
GEN = REPO / ".generated"

STRENGTHS = {"requires", "wants", "requisite", "binds_to", "conflicts"}
#: App ids the id pattern allows that YAML 1.1 (PyYAML, and the native reader after it) does not read as TEXT: in
#: platform.state.yaml `on: { state: enabled }` is the key True and `null:` the key None, so the state can never
#: name such an app, and `plan` sorted True (or None) among the ids and died on it (DGO-612). validate() refuses
#: them by name.
YAML_NON_TEXT_IDS = ("yes", "no", "on", "off", "true", "false", "null")
HARD = {"requires", "requisite", "binds_to"}

# The engine is a platform capability (packaging/native-plan.md D2; the owner, DGO-1723: «one app that
# runs containers, and every app that needs one uses it as a dependency»). An app that runs in containers
# — it declares `compose` — requires the office's container runtime, and its one provider («מכולות»,
# platform-base/containers) is pulled in as any provider is. Implied here, where the resolver reads use[],
# so no manifest repeats it; an app that provides the runtime, or declares its own use of it, is read as
# written. The Go twin's usesOf says the same.
CONTAINER_RUNTIME = "container-runtime"


def uses_of(a):
    """An app's use[] as the resolver reads it: as declared, and the container runtime its compose implies."""
    use = a.get("use", [])
    if not a.get("compose") or any(c.get("name") == CONTAINER_RUNTIME for c in a.get("capabilities", [])):
        return use
    if any(isinstance(u, dict) and u.get("capability") == CONTAINER_RUNTIME for u in use):
        return use
    return list(use) + [{"capability": CONTAINER_RUNTIME, "strength": "requires"}]

# A brief is injected into every agent session, so its size is taken from every other app's brief.
# This is a REFUSAL, not a warning: an unenforced budget is discovered as "the agent got dumber",
# which names no file and no author.
MAX_BRIEF_BYTES = 6000


# ── company identity: BUSINESS_NAME -> COMPANY_SLUG -> every host and the mail address ─────────
# A deployment has exactly ONE company identity, and the operator states it once, as a human name:
#
#   BUSINESS_NAME=Example
#     -> COMPANY_SLUG          example
#        -> DEPLOYMENT_NAME    example                        -> n8n-example, mailserver-example, …
#        -> DEPLOYMENT_DOMAIN  example.digital-office.co.il   -> console.example…, n8n.example…, …
#        -> MAIL_DOMAIN        = DEPLOYMENT_DOMAIN            -> person157@example.com
#        -> MAIL_DKIM_SELECTOR example
#        -> GLITCHTIP_ORG_SLUG example
#
# Everything after the slug is ordinary `${VAR}` interpolation, which compose already does inside
# .env. The slug itself is the one step compose CANNOT do: there is no lowercase and no substitution
# in its interpolation grammar. So it is computed here, at render time, and written back into .env
# as a literal — which is also what makes it readable by the shell/python helpers that parse .env
# line-by-line (scripts/lib.sh `read_env` builds every `<svc>-<DEPLOYMENT_NAME>` container name).
#
# Render time is the right moment because it is the ONLY moment guaranteed to precede every use:
# `dgo run` calls ensure_rendered() before compose, and compose_files() renders a missing
# .generated/. A fresh clone thus needs no manual step and no bootstrap script.
#
# Scope is deliberately narrow: it rewrites ONLY an assignment sitting directly under a
# `#@derived slug` marker line. Anything else in .env — secrets, operator overrides, CI's own
# DEPLOYMENT_NAME — is out of reach by construction.
DERIVED_MARKER = "#@derived slug"
_HOME = pathlib.Path(__file__).resolve().parents[2]     # the repo this file lives in
_SELF = sys.modules.get(__name__)                       # …and the module object itself
_ENVFILE = None                     # None = "the repo's own .env"; a tmp path once a test says so
# The HONEST name, bound here as a real global. guard_envfile() below sets it again (through the
# guarded class, so a test may redirect it), but a name this module READS must also be a name it
# BINDS: for a while it existed only as an attribute created by `_SELF.ENVFILE = …`, so the reader
# in `_envfile_value` referenced a global that no line of this file defines — G80's NameError.
ENVFILE = _HOME / ".env"

# The repo's own `.env` is NOT writable through this module, and not redirectable off it either.
# Measured 2026-10-14 17:01: this repo's test module was loaded by a hand-written runner (there is no
# pytest in the office container), so its autouse `_hermetic` fixture never fired and one
# `rc.ENVFILE.write_text("CONSOLE_BASE_URL=…")` — written for a tmp_path — landed on the LIVE `.env`:
# 50,193 bytes -> 43, one line, and the whole perf-profile section went with it. The guard therefore
# sits at the WRITE and at the ASSIGNMENT, not at the runner: a test may only name a temp `.env`, and
# until it does, the repo's own file is refused by name.
#
# It is installed on the module object (`__getattr__`/`__setattr__`), not as a property: a module
# attribute is not a descriptor, so a property would silently never see the assignment.


def envfile_write(text, *, encoding="utf-8", newline=None):
    """Write `text` to `.env` — refusing, by name, the repo's own file until a test redirected it."""
    if _ENVFILE is None:
        raise RuntimeError(
            f"refusing to write the repo's own {REPO / '.env'} from a test/loader path — point REPO "
            f"and ENVFILE at a temp dir first (test_resolve.py's `_hermetic` fixture does exactly "
            f"that), or run the module under pytest"
        )
    if newline is None:
        _ENVFILE.write_text(text, encoding=encoding)
    else:
        with _ENVFILE.open("w", encoding=encoding, newline=newline) as fh:
            fh.write(text)


class _GuardedEnvModule(types.ModuleType):
    """This module's own class, with `.env` access guarded.

    A module-level `__setattr__` is never consulted — attribute writes go through `type(module)`, so
    the guard has to BE the type. `REPO = tmp_path` (what test_resolve.py's `_hermetic` fixture does
    first) drags ENVFILE with it, and while REPO is still this repo, ENVFILE may only be *named* as
    the file it already is — a redirection needs the temp repo first.
    """

    def __setattr__(self, name, value):
        if name == "REPO":
            super().__setattr__("REPO", value)
            if value != _HOME:                     # a temp repo: ENVFILE follows it here and now
                super().__setattr__("ENVFILE", pathlib.Path(value) / ".env")
                super().__setattr__("_ENVFILE", pathlib.Path(value) / ".env")
            return
        if name == "ENVFILE":
            path = pathlib.Path(value)
            if REPO == _HOME:                      # still the office's own repo
                if path != REPO / ".env":
                    raise ValueError(
                        f"ENVFILE may only be redirected to a temp .env — name a temp REPO first "
                        f"(refusing {path}; the office's file is {REPO / '.env'})"
                    )
                super().__setattr__("ENVFILE", path)      # the honest name, not a redirection
                super().__setattr__("_ENVFILE", None)     # …and still not writable
                return
            super().__setattr__("ENVFILE", path)
            super().__setattr__("_ENVFILE", path)
            return
        super().__setattr__(name, value)


def guard_envfile():
    """Make `.env` access honest. Called at import (and by the tests' fixture); idempotent."""
    global _SELF
    _SELF = sys.modules.get(__name__)
    if _SELF is None or isinstance(_SELF, _GuardedEnvModule):
        return
    _SELF.__class__ = _GuardedEnvModule
    _SELF.ENVFILE = REPO / ".env"          # the honest name; `_ENVFILE` stays None = not writable


guard_envfile()


def slugify(name):
    """"Example" -> "example"; "Bina Solutions Ltd." -> "bina-solutions-ltd"."""
    return re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")


def _env_assign(line):
    """('KEY', 'value') for an assignment line, else None. Comments/blanks/`export` are not ours."""
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
    return (m.group(1), m.group(2)) if m else None


_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _envfile_assignments():
    """Every assignment of this machine's .env AS WRITTEN: the last one of a key wins, quotes and CR
    stripped, its `${…}` references NOT resolved. {} where there is no file."""
    raw = {}
    if not ENVFILE.is_file():
        return raw
    for ln in ENVFILE.read_text(encoding="utf-8", errors="replace").split("\n"):
        kv = _env_assign(ln[:-1] if ln.endswith("\r") else ln)
        if kv:
            raw[kv[0]] = kv[1].strip().strip('"').strip("'")
    return raw


def _envfile_value(var):
    """This machine's .env value of `var` (last assignment wins, quotes and CR stripped), else None.

    WITH ITS `${NAME}` / `${NAME:-default}` REFERENCES RESOLVED, from the same file — the way compose
    reads it, and `scripts/lib.sh read_env`, and the archiver's reader. This one returned the raw
    text, so on an office whose .env says `CONSOLE_BASE_URL=console.${DEPLOYMENT_DOMAIN}` (the
    template's own spelling) every host DERIVED from it carried the reference along. Measured
    2026-10-05 on hp-laptop, the first time a framed app was switched on there: the sign-in blueprint
    got `external_host: http://plane.console.${DEPLOYMENT_DOMAIN}`, authentik refused it ("Enter a
    valid URL"), the sentinel that applies blueprints exited and was restarted for ever, and no host
    declared after that moment was ever served. Every caller here wants the VALUE on this machine.
    """
    if not ENVFILE.is_file():
        return None
    raw = _envfile_assignments()
    val = raw.get(var)
    for _ in range(20):                                  # bounded: a reference to itself ends here
        m = _ENV_REF.search(val or "")
        if not m:
            break
        val = val[:m.start()] + (raw.get(m.group(1)) or m.group(2) or "") + val[m.end():]
    # ...and what is still a reference after that (a line that names itself) is nothing: a caller
    # builds a host or a port from this, and must never be handed the text of a reference.
    return _ENV_REF.sub(lambda m: m.group(2) or "", val) if val else val


def traefik_host(var, fallback):
    """The value inside Host(`…`): `${var:-fallback}` — unless THIS machine's .env gives `var` a
    value with a port, in which case the host part is rendered as a literal.

    traefik v3 matches Host() against the request host WITHOUT its port, so a rule that contains a
    port never matches anything — measured 2026-09-30 with Host headers against the running edge
    (issue traefik-v3-ignores-the-request-port…). On the Mac, scripts/ci-env.sh writes
    `<host>.localhost:8080` into every <APP>_BASE_URL, so every -http/-https router rendered from it
    was dead code and every app lived on its -local twin — until the first nested host
    (plane.console.localhost, framed inside the console for same-site cookies) had no twin and 404'd.
    Compose interpolation cannot split a string, so the split happens here, and only when there is
    something to split: a port-less value, or no .env, keeps the interpolation and renders
    byte-identically to before. The port is not lost — it lives in the app's own URLs, never in a
    traefik rule.
    """
    val = _envfile_value(var)
    if val and re.fullmatch(r"[A-Za-z0-9.-]+:\d+", val):
        return val.rsplit(":", 1)[0]
    return "${" + var + ":-" + fallback + "}"


def sync_identity():
    """Keep every `#@derived slug` line in .env equal to slugify(BUSINESS_NAME). Returns the slug.

    No-ops (silently, returning None) when there is no .env yet, no BUSINESS_NAME in it, or the
    name slugifies to nothing — a render must stay usable while the deployment is half-configured.
    Writes only when a value actually changes, so it does not churn .env's mtime on every render.
    """
    if not ENVFILE.is_file():
        return None
    # Keep the file's own line endings, line by line: .env is edited on Windows and on the VPS, and
    # rewriting LF as CRLF puts a trailing \r INSIDE every value docker then reads. newline="" reads the
    # endings as they are — read_text's universal newlines had already made every \r\n a \n, so a CRLF
    # .env was written back as LF (DGO-631). Lines are split where universal newlines split them (\r\n,
    # \r, \n); each keeps its own ending, and a line added takes the ending of the line it follows.
    with ENVFILE.open(encoding="utf-8", errors="replace", newline="") as f:
        raw = f.read()
    nl = "\r\n" if "\r\n" in raw else "\n"     # for a line added under a last line that had none
    parts = re.split(r"(\r\n|\r|\n)", raw)
    lines, ends = parts[0::2], parts[1::2] + [""]

    business = None
    for ln in lines:
        kv = _env_assign(ln)
        if kv and kv[0] == "BUSINESS_NAME":
            business = kv[1].strip().strip('"').strip("'")
    slug = slugify(business)
    if not slug:
        return None

    changed, have_slug_var = [], False
    for i, ln in enumerate(lines):
        if ln.strip() != DERIVED_MARKER or i + 1 >= len(lines):
            continue
        kv = _env_assign(lines[i + 1])
        if not kv:                      # dangling marker (CI strips the line under it) — leave it
            continue
        key, val = kv
        if key == "COMPANY_SLUG":
            have_slug_var = True
        if val != slug:
            lines[i + 1] = f"{key}={slug}"
            changed.append(f"{key}: {val or '(empty)'} -> {slug}")

    # An .env written before this existed has no marker at all. Plant the one variable everything
    # else interpolates from, right under BUSINESS_NAME — compose's .env interpolation is
    # ORDER-SENSITIVE, so it must precede DEPLOYMENT_DOMAIN and the MAIL_* lines that reference it.
    if not have_slug_var:
        for i, ln in enumerate(lines):
            kv = _env_assign(ln)
            if kv and kv[0] == "BUSINESS_NAME":
                end = ends[i]
                if not end:                                 # the last line, with no ending: it gets one now
                    ends[i], end = nl, ""
                lines[i + 1:i + 1] = [DERIVED_MARKER, f"COMPANY_SLUG={slug}"]
                ends[i + 1:i + 1] = [ends[i], end]
                changed.append(f"COMPANY_SLUG: (absent) -> {slug}   [inserted under BUSINESS_NAME]")
                break

    if changed:
        # newline="" so each line's OWN ending is what lands on disk, not python's translation.
        # Path.write_text() only grew a newline= kwarg in 3.10; open() has had it forever.
        envfile_write("".join(ln + end for ln, end in zip(lines, ends)), newline="")
        print(f"  identity  BUSINESS_NAME={business!r} -> slug {slug!r}", file=sys.stderr)
        for c in changed:
            print(f"  identity  .env {c}", file=sys.stderr)
    return slug


# ── disposition: what the operator wants an app to BE ──────────────────────────
# `enabled: bool` could not express the states a real app engine needs. Android carries eight;
# the three that earn their keep here are:
#   enabled   — running
#   disabled  — switched off, containers kept (stopped), data kept
#   archived  — images and containers removed to reclaim disk, DATA AND THE TILE KEPT.
#               Android 15 added exactly this because "uninstall to free space" loses the data
#               people actually care about. Unarchive = re-pull + up.
# Provenance travels with it: `by: user` must never be silently undone by the system.
# The legacy `{enabled: true|false}` form still parses, so no state file has to be rewritten.
DISPOSITIONS = ("enabled", "disabled", "archived")

# ── language (the office's ONE language variable, DGO-971) ────────────────────────────────────────
# The office is bilingual by construction — every `title`/`summary` in every app.json is `{he, en}` —
# but nothing said WHICH of the two to show, so every screen hardcoded Hebrew. This is that variable:
# declared once, as `language:` at the top of platform.state.yaml, and compiled once into
# `.generated/registry/locale.json`, the file the console and every app's page read
# (context/dgo/platform-language.md). packaging/dgo's compiler is held to this by its parity tests.
#
# A REGISTRY and not two booleans: `dir` is what the browser needs, `label` is what a language menu
# shows, and a third language is one entry, not a scatter of `if lang == "he"` branches.
LANGUAGES = {
    "he": {"label": "עברית", "label_en": "Hebrew", "dir": "rtl"},
    "en": {"label": "English", "label_en": "English", "dir": "ltr"},
}
DEFAULT_LANGUAGE = "he"


def machine_language() -> str:
    """The machine's own language, when it names one this platform has (DGO-3007, bs115 8:33: «ברירת מחדל לפי
    המכונה»): the locale's language part, asked as POSIX asks it — LC_ALL, then LC_MESSAGES, then LANG, the first
    that is set. `en_US.UTF-8` is en, `he_IL.UTF-8` is he; C, POSIX and a language with no dictionary say nothing ("")."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        raw = os.environ.get(var, "")
        if raw:
            code = raw.split(".")[0].split("@")[0].split("_")[0].strip().lower()
            return code if code in LANGUAGES else ""
    return ""


def state_language(state) -> str:
    """The office's declared language, or DEFAULT_LANGUAGE when it declares none.

    An unknown code is NOT accepted in silence: a typo (`language: eng`) would render a shell with no
    dictionary, which looks like a broken build rather than a bad value. validate() reports it, and
    this returns the default, so a caller is never handed a code no dictionary has."""
    code = str((state or {}).get("language") or "").strip().lower()
    return code if code in LANGUAGES else DEFAULT_LANGUAGE


def language_errors(state) -> list:
    """validate()'s check of the state's `language:` — the one top-level value it reads."""
    raw = str(((state or {}).get("language") or "")).strip().lower()
    if raw and raw not in LANGUAGES:
        return [f"platform.state.yaml: language '{raw}' is not a language this platform has a dictionary "
                f"for (expected one of {', '.join(sorted(LANGUAGES))})"]
    return []


def locale_doc(state) -> dict:
    """The compiled language artifact: what every UI reads instead of guessing.

    `active` is the office's language. `default` is the same value today; it exists so a client that
    keeps a person's own choice can tell «the office changed» from «this is still the seed»."""
    code = state_language(state)
    return {
        "active": code,
        "default": code,
        "dir": LANGUAGES[code]["dir"],
        "available": [{"code": c, "label": v["label"], "label_en": v["label_en"], "dir": v["dir"]}
                      for c, v in LANGUAGES.items()],
    }


def disposition(entry):
    """The declared disposition of one platform.state.yaml app entry."""
    if not entry:
        return "disabled"
    st = (entry.get("state") or "").strip().lower() if isinstance(entry, dict) else ""
    if st in DISPOSITIONS:
        return st
    if isinstance(entry, dict) and "enabled" in entry:
        return "enabled" if entry.get("enabled") else "disabled"
    return "disabled"


def current_disposition(aid):
    """The disposition WRITTEN in platform.state.yaml for one app, or None when it has no entry.

    set_disposition() answers "did the file change?", which is False BOTH when the app is absent and
    when it is already in the requested state — and the caller reported that single False as "not
    found in platform.state.yaml". So the second `dgo apps enable <app>` of any app exited 1 with
    advice ("use --create to add it") that was already satisfied, and the idempotent case looked
    exactly like a typo. Asking the reader instead of inferring from a no-op separates them.
    """
    try:
        txt = STATE.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(rf"^\s+{re.escape(aid)}:\s*\{{([^}}]*)\}}", txt, flags=re.M)
    if not m:
        return None
    body = m.group(1)
    st = re.search(r"state:\s*([A-Za-z_]+)", body)
    if st and st.group(1).lower() in DISPOSITIONS:
        return st.group(1).lower()
    en = re.search(r"enabled:\s*(true|false)", body)
    if en:
        return "enabled" if en.group(1) == "true" else "disabled"
    return "disabled"


#: Apps an office runs unless its state says otherwise. «מכולות» (DGO-1723) is the engine every container app
#: runs on, and every office's own containers run on it already, so an office whose state does not name it
#: has it ON; an office that names it (off, or archived) is read as written. «עדכונים» (DGO-3844) is how every
#: office updates — the one door to its facts and its one choice — so no office's state has to learn its name
#: first. Said here once — the Go twin's OnUnlessSaid and app-management (both twins) read this rule, never a
#: copy of it.
ON_UNLESS_SAID = ("containers", "updates")


def enabled_ids(state, cat):
    """Apps the platform should actually RUN. Archived is deliberately not running."""
    apps = state.get("apps") or {}
    return ({aid for aid, e in apps.items() if aid in cat and disposition(e) == "enabled"}
            | {aid for aid in ON_UNLESS_SAID if aid in cat and aid not in apps})


def workflows_here(entry, runs=None) -> bool:
    """Does THIS office's n8n run this app's workflows? (`apps.<id>.workflows`, DGO-945.)

    Absent: where the app runs — an app that runs here has its workflows imported here, one that does
    not has not (the refusal that stopped sixty-nine INDOX workflows being created on an office that
    runs no INDOX). `runs` is the caller's answer to "does it run here for its workflows": enabled, or
    the workflow engine pulled in by the plan (DGO-1001 — n8n, pulled in by bina-ds and off in the state,
    never got its own workflows on a fresh install). Without it, enabled is the answer.
    `here`: this office runs them although the app runs in a linked office — the HP's n8n runs
    Meet's while Meet runs on vps1, and its workflows reach Meet through the link
    (`link_endpoints`). Another office's name: that office runs them, so this one does not, although
    the app runs here (vps1, once Meet's workflow moved to the HP). Each office states its own half.
    """
    w = str(entry.get("workflows") or "").strip().lower() if isinstance(entry, dict) else ""
    if not w:
        return disposition(entry) == "enabled" if runs is None else bool(runs)
    return w == "here"


def linked_from(entry) -> str:
    """The linked office whose doors this app's LINK capabilities are used from although the app runs
    here (`apps.<id>.linked`, DGO-945) — "" when none is named.

    The owner's rule is that transcription runs on the Dell, always: an HP that runs apitools for its
    OCR keeps the transcriber's container too (idle, ~60 MB), and without this its workflows would
    transcribe on the HP. `apitools: { state: enabled, linked: dell }` points this office's calls to
    the app's `link: true` capabilities (`speech`) at dell's door, and leaves the rest of the app —
    its OCR, its tile — here. Stated by the office that CALLS, never by the one that serves: a linked
    office cannot take over the address of an app this office runs."""
    v = str(entry.get("linked") or "").strip().lower() if isinstance(entry, dict) else ""
    return v if re.fullmatch(r"[a-z][a-z0-9-]{1,30}", v) else ""


# ── how platform.state.yaml is written (DGO-616) ──────────────────────────────────────────────
# The office's writers of this file are this compiler and its native twin
# (platform/golib/compiler/writers.go). The twin always held the advisory lock data/.locks/platform.state from
# its read to its replace and REPLACED the file (written beside it, renamed over it); this side wrote in
# place with no lock, so a reader could catch the file truncated — `render` then sees no apps and plans
# an office with nothing in it — and a writer killed half way left it empty. Both now write one way.
_STATE_LOCK_HELD = threading.local()   # the re-entrancy count, per THREAD: another thread must wait for the flock


@contextlib.contextmanager
def _state_lock():
    """data/.locks/platform.state beside the state file, held exclusively (flock, the call the twin's
    lockState makes) from a writer's read to its replace. Re-entrant inside one thread; another thread of the
    same process opens its own descriptor and waits on the flock like another process (the second reader: a
    process-wide count let a second thread write without the lock). A lock that cannot be had — no fcntl
    (Windows), a `data/.locks` that is not a directory, a mount it may not create in — stops nothing and SAYS
    nothing: the writer's answer stays exactly what it was, which the twin's oracle tests compare byte for byte
    (the twin, which can say it, warns)."""
    depth = getattr(_STATE_LOCK_HELD, "depth", 0)
    if depth:
        _STATE_LOCK_HELD.depth = depth + 1
        try:
            yield
        finally:
            _STATE_LOCK_HELD.depth -= 1
        return
    fd = None
    try:
        import fcntl
        locks = STATE.parent / "data" / ".locks"
        locks.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(locks / "platform.state", os.O_CREAT | os.O_RDWR, 0o666)
        except PermissionError:   # a lock file this user may not write is locked through a read handle
            fd = os.open(locks / "platform.state", os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
    except (ImportError, OSError):
        if fd is not None:
            os.close(fd)
        fd = None
    _STATE_LOCK_HELD.depth = 1
    try:
        yield
    finally:
        _STATE_LOCK_HELD.depth = 0
        if fd is not None:
            os.close(fd)   # closing the descriptor releases the flock


def _under_state_lock(fn):
    @functools.wraps(fn)
    def locked(*a, **kw):
        with _state_lock():
            return fn(*a, **kw)
    return locked


def _write_state(text):
    """platform.state.yaml := text, REPLACED: written to a `.platform.state.yaml.*` copy beside it (git
    ignores that name), flushed, given the old file's mode and owner, and renamed over it — a reader sees
    the old file or the new one, never a half, and a failed write leaves the old one. The twin's
    writeState, the same rules:
      * a state file this user may not write (a freeze: chmod 444) is refused with the PermissionError
        the in-place write raised — a rename would ask only the directory;
      * where only the replace is refused (a directory this user may not write in; on Windows a file
        another process holds open without sharing its deletion) the file is written in place, as before.
    A missing file (ensure_state's first run) is created the same way, with the mode a plain create gets."""
    path = pathlib.Path(os.path.realpath(STATE))
    try:
        old = path.stat()
    except FileNotFoundError:
        old = None
    if old is not None:
        open(STATE, "r+b").close()   # the freeze answers as it always did: PermissionError, file untouched
        mode = stat.S_IMODE(old.st_mode)
    else:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    def in_place():
        with open(path, "w", encoding="utf-8", newline="\n") as f:   # open(): write_text's newline= is 3.10+
            f.write(text)

    try:
        fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    except PermissionError:
        in_place()
        return
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        if old is not None and hasattr(os, "chown"):
            try:
                os.chown(tmp, old.st_uid, old.st_gid)   # root in a container must not leave the office a file it cannot edit
            except OSError:
                pass
        try:
            os.replace(tmp, path)
        except PermissionError:
            in_place()
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


#: an app id as the manifests name their folders — what missing_host_devices() looks up, and nothing else
APP_DIR_ID = re.compile(r"[a-z0-9][a-z0-9-]*")


def missing_host_devices(aid):
    """The devices app `aid` says it needs on THIS machine (app.json `requires_host.devices`) that are not here.

    An app that drives the host's hardware — the Android emulator needs /dev/kvm (DGO-1797, package 11) — is not
    enabled where that hardware is missing: set_disposition() refuses, with the reason, before the state file is
    touched, so every surface that enables an app (set-state, app-management, the installer) hears the same
    refusal. A manifest that cannot be read declares nothing here; validate() says why elsewhere."""
    if not isinstance(aid, str) or not APP_DIR_ID.fullmatch(aid):
        return []
    for root in ("platform-base", "apps", "instances"):
        path = REPO / root / aid / "app.json"
        if not path.is_file():
            continue
        try:
            man = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return []
        need = man.get("requires_host") if isinstance(man, dict) else None
        devices = need.get("devices") if isinstance(need, dict) else None
        if not isinstance(devices, list):
            return []
        # on the host its own /dev is the truth; inside a container (app-management's set-state) it is not, so a
        # device the container cannot see is missing only when the host's last render recorded it absent
        facts, inside = host_device_facts(), in_container()
        return [d for d in devices if isinstance(d, str) and d and not os.path.exists(d)
                and not (inside and facts.get(d) is not False)]
    return []


#: the host's devices as the compiler saw them on the HOST (render_host_devices): set-state run inside a container
#: — app-management's toggle shells it there — cannot see the host's /dev, so it reads this
HOST_DEVICES = "host-devices.json"


def in_container():
    """True inside a container (Docker's /.dockerenv, Podman's /run/.containerenv): its /dev is not the host's."""
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


def host_device_facts():
    """{device: present} as the last render on the host recorded it; {} when there is none or it is not that."""
    try:
        doc = json.loads((GEN / HOST_DEVICES).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return {k: v for k, v in doc.items() if isinstance(k, str) and isinstance(v, bool)} if isinstance(doc, dict) else {}


def render_host_devices(cat):
    """Record, on the HOST only, whether each device an app declares (requires_host.devices) is here — for a
    set-state that runs where it cannot see (in_container). Inside a container nothing is written: its /dev would
    say «missing» for the host's /dev/kvm and overrule the host's own word."""
    if in_container():
        return
    devices = set()
    for a in cat.values():
        need = a.get("requires_host") if isinstance(a, dict) else None
        listed = need.get("devices") if isinstance(need, dict) else None
        devices.update(d for d in (listed if isinstance(listed, list) else ()) if isinstance(d, str) and d)
    write(GEN / HOST_DEVICES, json.dumps({d: os.path.exists(d) for d in sorted(devices)}, indent=2) + "\n")


@_under_state_lock
def set_disposition(aid, dispo, by="user", create=False, target_has=()):
    """THE writer for apps.<id> in platform.state.yaml. One implementation, beside the reader.

    Until this existed the desired-state file had FOUR independent regex writers — dgo's inline
    python, app-management's _set_disposition, appinstall's state_upsert and packaging/qa-fix-loop.sh
    — each doing its own text surgery on the same brace block, in TWO incompatible shapes, with no
    schema and no validation anywhere. `disposition()` above is why that never exploded: one shared
    READER parses both shapes. The write side had no such mercy, and whichever surface acted last
    silently rewrote the form the other had written.

    Text surgery, not a YAML round-trip: the file is ~80% comments explaining the model and a
    round-trip deletes every one of them. That constraint is real and is why this is regex — but it
    belongs in ONE function, not four.

    Writes the explicit `{ state: <dispo>, by: <who> }` form. The legacy `{ enabled: bool }` form
    still parses (see disposition()), so nothing has to be rewritten to adopt this. Replaces the
    WHOLE brace block, so it transitions out of `archived` correctly — the bug that made
    `dgo apps enable <archived-app>` report success and change nothing.

    Returns True if the file changed. `create=True` appends a new entry (install path) instead of
    failing when the app has no entry yet.

    `target_has` (`--target-has`) names devices of the machine this state is written FOR, when that is not the
    machine writing it: a phone's office root is built on a workstation (packaging/android/native/office-root.sh,
    DGO-3686), whose /dev says nothing about the phone's. Named on the command, one call at a time — never read
    from the environment or a file, so no office's own enable can inherit it.
    """
    if dispo not in DISPOSITIONS:
        raise ValueError(f"unknown disposition {dispo!r}; expected one of {DISPOSITIONS}")
    if dispo == "enabled":
        missing = [d for d in missing_host_devices(aid) if d not in target_has]
        if missing:
            raise ValueError(f"{aid} needs {', '.join(missing)} (app.json requires_host.devices), which this "
                             f"machine does not have — not enabled, nothing written")
    txt = STATE.read_text(encoding="utf-8")
    repl = f"{{ state: {dispo}, by: {by} }}"

    def keep(m):
        # The entry's OTHER keys are not this writer's (`workflows:`, DGO-945): kept as written, after
        # the two it owns, so `dgo apps enable meet` does not silently move Meet's workflows back.
        others = [kv.strip() for kv in m.group(2).split(",")
                  if kv.strip() and kv.split(":", 1)[0].strip() not in ("state", "by", "enabled")]
        return m.group(1) + (f"{{ state: {dispo}, by: {by}, {', '.join(others)} }}" if others else repl)

    new, n = re.subn(rf"^(\s+{re.escape(aid)}:\s*)\{{([^}}]*)\}}", keep, txt, count=1, flags=re.M)
    if n:
        if new != txt:
            _write_state(new)
            return True
        return False
    # The state may name this app by the id it HAD (LEGACY_APP_IDS): load_state reads that line as this app, so a
    # switch that appended a second line left both named, and both on (DGO-4070). One write: the app under its own id,
    # the entry's other keys with it, and the old id off.
    for old in (o for o, now in LEGACY_APP_IDS.items() if now == aid):
        m = re.search(rf"^(\s+){re.escape(old)}:\s*\{{([^}}]*)\}}", txt, flags=re.M)
        if not m and re.search(rf"^[ \t]+{re.escape(old)}:", txt, flags=re.M) and not re.search(rf"^[ \t]+{re.escape(aid)}:", txt, flags=re.M):
            raise ValueError(f"platform.state.yaml names {aid} by its old id {old}, not as `{old}: {{ … }}` — nothing written")
        if m:
            at, end = m.start() + len(m.group(1)), (txt.find("\n", m.end()) + 1 or len(txt) + 1) - 1
            entry = re.sub(r"^(\s*)\{([^}]*)\}", keep, "{" + m.group(2) + "}")
            _write_state(txt[:at] + f"{aid}: ".ljust(18) + entry + txt[m.end():end] + "\n"
                         + txt[txt.rfind("\n", 0, at) + 1:at] + f"{old}: ".ljust(18) + f"{{ state: disabled, by: {by} }}   # {aid} now" + txt[end:])
            return True
    if not create:
        return False
    # Append inside the apps: block, after the last app entry.
    lines = txt.splitlines()
    in_apps, last = False, None
    for i, ln in enumerate(lines):
        if ln.startswith("apps:"):
            in_apps = True
            continue
        if in_apps:
            if ln.strip() and not ln.startswith((" ", "\t", "#")):
                break
            if re.match(r"^  [a-z][\w-]*:", ln):
                last = i
    if last is None:
        raise ValueError("platform.state.yaml has no apps: block to extend")
    # the space after the colon is part of the key, not of the padding: an id of 17 characters or more filled the
    # column and was written `bina-claude-third:{ …`, which no YAML reader parses (the Dell, 2026-12-05, DGO-2868)
    lines.insert(last + 1, f"  {aid}: ".ljust(20) + repl + f"   # added by {by}")
    _write_state("\n".join(lines) + "\n")
    return True


# ── the office's own record — `office:` ─────────────────────────────────────────────────────────
#: The facts the install wizard writes about THIS office, and nothing else: what it is called, the
#: animal and hue that mark its apps wherever a linked office shows them (the owner's fleet,
#: 2026-10-09: hp = elephant/grey, macbook = deer/yellow, vps = eagle/sky), the terms it accepted and
#: when its wizard finished. `installed_at` is what the console reads as "this office has been set
#: up": an office without it is served the wizard instead of the shell.
OFFICE_FIELDS = ("name", "animal", "hue", "terms_version", "terms_accepted_at", "installed_at")
#: A COLOUR is never written here. A hue is one of the palette's families, by NAME — the file that
#: owns colour (platform-base/bina-ui/theme-tokens.css) must still declare `--<hue>:`, and a screen
#: resolves `var(--<hue>)`. `muted` is the palette's grey (the elephant's); the rest are the hues a
#: fill may take. The set is the palette's vocabulary, not a design decision made here.
OFFICE_HUES = ("olive", "lime", "sky", "plum", "violet", "muted",
               "teal", "sea", "forest", "sage", "sand", "honey",
               "terracotta", "clay", "coral", "rose", "lavender", "slate")
OFFICE_NAME_MAX = 60
_OFFICE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_OFFICE_WORD = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
_OFFICE_HEADER = ("# ── this office's own record: written by the install wizard through the control plane's "
                  "/api/office; read by the console, the link's catalog and `dgo link identity` ──\n")


def office_block():
    """The `office:` block as the FILE has it — this office's own record. {} before the wizard ran."""
    try:
        doc = read_yaml(STATE.read_text(encoding="utf-8")) or {}
    except OSError:
        return {}
    block = doc.get("office")
    if not isinstance(block, dict):
        return {}
    return {k: str(v) for k, v in block.items() if k in OFFICE_FIELDS and v is not None}


def write_office_mark(reg=None):
    """`.generated/registry/office.mark.json`: the animal and hue of `office:`, and nothing else of it — what the
    link's catalog tells the linked offices (apps/dgo-extend/identity.py `published_mark`, DGO-3956). Until it was
    written, a colour chosen in Settings stayed in this office, and every linked one drew the colour it was minted
    with. Written by the render, and by set_office at once: a new colour waits for no render."""
    rec = office_block()
    reg = reg or REPO / ".generated" / "registry"
    reg.mkdir(parents=True, exist_ok=True)          # set_office may come before the first render
    write(reg / "office.mark.json",
          json.dumps({k: rec[k] for k in ("animal", "hue") if rec.get(k)}) + "\n")


def _glyph_names():
    """Every glyph the ONE icon set draws. An office's animal must be one of them, or it is a box on
    every screen that names the office — the set is read, not remembered, so a glyph added there is
    an animal here the same day."""
    try:
        js = (REPO / "platform-base/bina-ui/bina-icons.js").read_text(encoding="utf-8")
    except OSError:
        return set()
    return set(re.findall(r"^\s+'?([a-z][a-z0-9-]*)'?:\s*'<", js, flags=re.M))


@_under_state_lock
def set_language(code, by="user"):
    """THE writer of the top-level `language:` in platform.state.yaml (DGO-971; gate G33: this file is the
    state's one writer). Returns True when the file changed.

    Text surgery, for the reason set_disposition() is: the file is mostly comments that explain the model,
    and a YAML round trip deletes every one. The line is replaced where it is; a file with no declaration
    gets one right under `schema_version:`, the line that must stay first. Written through _write_state(),
    under the state's lock, like every writer here. The provenance rides as a comment, so readers that
    parse the value see only the code."""
    code = str(code or "").strip().lower()
    if code not in LANGUAGES:
        raise ValueError(f"unknown language {code!r}; expected one of {', '.join(sorted(LANGUAGES))}")
    by = re.sub(r"[^\w.@-]", "_", str(by or "user"))[:40] or "user"     # a comment: one line, no '#' games
    txt = STATE.read_text(encoding="utf-8")
    line = f"language: {code}   # by {by}"
    new, n = re.subn(r"^language:[^\n]*$", lambda _m: line, txt, count=1, flags=re.M)
    if not n:
        new, n = re.subn(r"^(schema_version:[^\n]*\n)", lambda m: m.group(1) + "\n" + line + "\n", txt,
                         count=1, flags=re.M)
        if not n:
            raise ValueError("platform.state.yaml has no schema_version: line to put the language under")
    # The new text must READ as the code it was asked for (the second reader of slice 4) — checked before «no
    # change» too: a file whose first `language:` already says the code while a second one further down says
    # another would answer «already en» and go on reading «he» (the third reader). A top-level
    # `language:` whose value sits on the next indented line is valid YAML, and the line surgery above turned it
    # into a file PyYAML no longer parses — every later verb then died in load_state(). `language : he`,
    # `"language": he` or a second top-level `language:` further down were written and changed nothing. So the
    # result is parsed first, and anything but this code read back writes nothing and says what to fix.
    try:
        doc = read_yaml(new)
    except yaml.YAMLError:          # no class name: dgo's reader cannot know which one PyYAML raises (DGO-1238)
        raise ValueError("platform.state.yaml would not parse with this change: nothing written — its "
                         "`language:` is in a shape this writer does not replace; fix it by hand")
    if not isinstance(doc, dict) or str(doc.get("language") or "").strip().lower() != code:
        raise ValueError(f"platform.state.yaml would not read back as language {code!r}: nothing written — it "
                         f"declares `language:` in a shape this writer does not replace; fix it by hand")
    if new == txt:
        return False
    _write_state(new)
    return True


@_under_state_lock
def set_office(fields, by="wizard"):
    """THE writer for `office:` in platform.state.yaml. Returns (changed, errors).

    Beside set_disposition and set_remote for their reason — the compiler owns this file's format —
    and shaped like set_remote: VALIDATED before anything is written, then text surgery that cuts the
    old block out whole and re-appends the new one, every other byte (the comments that explain the
    model) kept. A field not given keeps its value: the wizard writes the record once, and a later
    screen may change the animal without knowing when the terms were accepted. `by` is recorded in
    the block's header for the same reason set_disposition records it.
    """
    if not isinstance(fields, dict):
        return False, ["office: a JSON object of fields"]
    cur = office_block()
    new, errs = dict(cur), []
    for k, v in fields.items():
        if k not in OFFICE_FIELDS:
            errs.append(f"office: unknown field {k!r} (the fields are {', '.join(OFFICE_FIELDS)})")
            continue
        if v is None or not str(v).strip():
            continue
        new[k] = " ".join(str(v).split())
    if len(new.get("name", "")) > OFFICE_NAME_MAX:
        errs.append(f"office: name is one line of at most {OFFICE_NAME_MAX} characters")
    animal = new.get("animal")
    if animal and (not _OFFICE_WORD.match(animal) or animal not in _glyph_names()):
        errs.append(f"office: animal {animal!r} is not a glyph of platform-base/bina-ui/bina-icons.js")
    hue = new.get("hue")
    if hue:
        try:
            css = (REPO / "platform-base/bina-ui/theme-tokens.css").read_text(encoding="utf-8")
        except OSError:
            css = ""
        if hue not in OFFICE_HUES or f"--{hue}:" not in css:
            errs.append(f"office: hue {hue!r} is not one of the palette's families "
                        f"({', '.join(OFFICE_HUES)}) declared in theme-tokens.css")
    for k in ("terms_accepted_at", "installed_at"):
        if new.get(k) and not _OFFICE_TIME.match(new[k]):
            errs.append(f"office: {k} is a UTC time written YYYY-MM-DDTHH:MM:SSZ")
    # `installed_at` stands on its own: an office installed before the wizard existed (every office
    # of 2026-10-09) has no terms record, and writing one it never clicked would be a lie. The wizard
    # itself always writes both.
    if new.get("terms_accepted_at") and not new.get("terms_version"):
        errs.append("office: terms_accepted_at names no terms_version — which terms were accepted?")
    if errs:
        return False, errs
    if new == cur:
        return False, []
    out, skipping = [], False
    for ln in STATE.read_text(encoding="utf-8").splitlines(keepends=True):
        if re.match(r"^office:\s*$", ln) or ln.startswith(_OFFICE_HEADER.rstrip("\n")):
            skipping = True
            continue
        if skipping:
            if ln.strip() and not ln[0].isspace():
                skipping = False
            else:
                continue
        out.append(ln)
    text = ("".join(out).rstrip("\n") + "\n\n" + _OFFICE_HEADER.rstrip("\n") + f"  (by {by})\n"
            + yaml.safe_dump({"office": new}, allow_unicode=True, sort_keys=False,
                             default_flow_style=False, width=1000))
    _write_state(text)
    try:
        write_office_mark()
    except OSError as e:            # the record stands; the next render writes the mark
        print(f"  WARN the office's mark was not written to the registry: {e}", file=sys.stderr)
    return True, []


def remote_block():
    """The `remote:` block as the FILE has it — what linked offices give this one, declared."""
    block = (read_yaml(STATE.read_text(encoding="utf-8")) or {}).get("remote")
    return block if isinstance(block, list) else []


def _kept_language(have, block):
    """The per-office declarations that survive a re-project of the `remote:` block — carried by office id.

    THE BLOCK IS REBUILT FROM A LINKED OFFICE'S CATALOG, and a catalog says nothing about the two or three
    things declared HERE about that office. The language it reads (DGO-3003) is one of them: a projection
    pass that ran while EXF's `language: en` stood rewrote the whole block without it, and the office that
    reads English went back to Hebrew with nothing saying so. So the writer that owns this block carries it
    over — by office id, from the block the file has now — and an incoming entry that brings its own word
    keeps its own.
    """
    kept = {}
    for e in have or []:
        if isinstance(e, dict) and str(e.get("office") or "").strip() and e.get("language"):
            kept[str(e["office"]).strip().lower()] = e["language"]
    out = []
    for e in block or []:
        if isinstance(e, dict) and not e.get("language"):
            was = kept.get(str(e.get("office") or "").strip().lower())
            if was:
                e = dict(e, language=was)
        out.append(e)
    return out


@_under_state_lock
def set_remote(block):
    """THE writer for `remote:` in platform.state.yaml. Returns (changed, errors).

    The block is what a LINKED OFFICE's catalog becomes here (dgo-extend's projection builds it), and
    it used to be written by a script that app carried and ran on "the machine that runs this
    office" over SSH — a second writer of this file, outside the compiler, and no writer at all on
    an office with no such door (measured 2026-10-05: hp-laptop has no sshd by its owner's decision,
    so every new app of a linked office waited for somebody to run `dgo link project` by hand).

    Beside `set_disposition` for the reason that one gives — the compiler owns this file's format —
    and one more: THE BLOCK IS VALIDATED BEFORE IT IS WRITTEN. `render` refuses the whole office on
    a remote block it cannot plan ("SERVE PLAN REFUSED"), and this block arrives from another
    office: unvalidated, one bad catalog over there is every lifecycle change over here failing to
    compile until somebody edits the file. A refused block changes nothing and says why.

    Text surgery, like the rest of this file's writers: the block is cut out and re-appended, and
    every other byte — the comments that explain the model — is left alone. A legacy top-level
    `serve:` block is removed with it, as the writer this replaces did.
    """
    if not isinstance(block, list):
        return False, ["remote must be a list of offices"]
    # …and what was declared here about an office survives the re-project (`_kept_language`), so that a
    # catalog pass never silently turns an office back to this office's language.
    block = _kept_language(remote_block(), block)
    _entries, errs = serve.plan({"remote": block}, load_catalog())
    if errs:
        return False, list(errs)
    # `fetched` is the moment a catalog was read — new on every pass, and a READING, not a
    # declaration. Comparing it made every pass "a change" and rewrote the file once a minute.
    def declared(b):
        return json.dumps([{k: v for k, v in e.items() if k != "fetched"} for e in b],
                          sort_keys=True, ensure_ascii=False)

    if declared(remote_block()) == declared(block):
        return False, []
    out, skipping = [], False
    for ln in STATE.read_text(encoding="utf-8").splitlines(keepends=True):
        if re.match(r"^(remote|serve):\s*$", ln):
            skipping = True
            continue
        if skipping:
            # The entries sit at column 0 (`remote:\n- office: …`), so a list item does NOT end the
            # block — otherwise every rewrite would leave the old list behind, keyless.
            if ln.strip() and not ln[0].isspace() and not ln.startswith("-"):
                skipping = False
            else:
                continue
        out.append(ln)
    text = "".join(out).rstrip("\n") + "\n"
    if block:
        text += "\n" + yaml.safe_dump({"remote": block}, allow_unicode=True, sort_keys=False,
                                      default_flow_style=False, width=1000)
    _write_state(text)
    return True, []


# ── load ──────────────────────────────────────────────────────────────────────
def sync_instances():
    """instances/ := platform.state.yaml `app_instances:` — an app's further copies (DGO-1920), each folder
    generated from its row and its template app by instances.py. Run by `render` before it reads the catalog,
    so a compile always reads the instances the state declares (a template's rename of a service reaches
    them). Says nothing unless an instance is refused, which leaves that one out and the office compiling.
    An office with neither the block nor the folder never imports it."""
    try:
        declared = re.search(r"(?m)^app_instances:", STATE.read_text(encoding="utf-8"))
    except OSError:
        declared = None
    if not declared and not INSTANCES.is_dir():
        return
    sys.modules.setdefault("reconcile", sys.modules[__name__])   # one module, one state lock, as __main__ too
    try:
        import instances
        _, errs = instances.sync(quiet=True)
    except Exception as e:                      # noqa: BLE001 — never the reason an office does not compile
        errs = [f"(all): instances/ was not synced ({type(e).__name__}: {e}) — the render reads it as it is"]
    for e in errs:
        print(f"  REFUSED  instance {e}", file=sys.stderr)


def load_catalog():
    cat = {}
    for root, layers in CATALOG_ROOTS.items():
        if not root.exists():
            continue
        for m in sorted(root.glob("*/app.json")):
            try:
                a = json.loads(m.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                sys.exit(f"FATAL {m.relative_to(REPO)}: invalid JSON: {e}")
            a["_dir"] = m.parent
            if a.get("id") != m.parent.name:
                sys.exit(f"FATAL {m.relative_to(REPO)}: id '{a.get('id')}' != directory '{m.parent.name}'")
            if a.get("layer") not in layers:
                want = "apps/" if a.get("layer") == 3 else "platform-base/"
                sys.exit(f"FATAL {m.relative_to(REPO)}: layer {a.get('layer')} manifest is in "
                         f"{root.name}/, which holds layer(s) {', '.join(map(str, layers))} — move it to {want}")
            if a["id"] in cat:
                sys.exit(f"FATAL duplicate app id '{a['id']}' in both platform-base/ and apps/")
            cat[a["id"]] = a
    return cat


#: App ids that were RENAMED. `offices` → `dgo-extend` (2026-09-30) is a live migration rather than
#: history: an office that already ran the old name has `offices: {state: enabled}` written in its
#: state file, and without this it would come up with an app that no longer exists and none of its own
#: — and because `run_app_hooks` only visits ENABLED apps, the rename's own migration hook could
#: never run to fix it. The read is normalized here; the new app's hooks/migrate (its prepare runs it) rewrites
#: the file. `openmontage` → `kolnoa` (2026-12-05, DGO-2629): the video studio folded into «קולנוע»; the public
#: 0.3.x shipped `openmontage`, so an office may have it enabled. `bina-ds` → `azaria` (2026-12-23, DGO-4070): the
#: agent's names moved to its clone on 12-21 and v0.4.5 carried that to offices whose state says `bina-ds: enabled`, so
#: both came up on one host port and the one every address led to was the one that did not. bina-ds left the tree on
#: 12-23 (DGO-4081).
LEGACY_APP_IDS = {"offices": "dgo-extend", "openmontage": "kolnoa", "bina-ds": "azaria"}

def renamed_app_ids():
    """The renames that hold in THIS checkout: [(old id, new id)]. One whose new app is not here while the old one is
    waits: a take of chosen apps lands the core first and each app after it, and in between the office runs the old."""
    here = lambda aid: any((root / aid / "app.json").exists() for root in CATALOG_ROOTS)   # noqa: E731
    return [(old, now) for old, now in LEGACY_APP_IDS.items() if here(now) or not here(old)]


#: PARTS that became APPS of their own: {old part id: (the app it was a part of, the app it is now)}. `apitools-asr`
#: → `hear` (2026-12-20, DGO-3808, the owner's msg 6179): the transcriber that ran as apitools' part is «שמע». A part
#: an office never named RAN with its app («on when the state does not name it», running_parts), so an office whose
#: apitools is enabled and whose state names neither the part nor hear ran the transcriber — it is read as running
#: hear (`by: migration`), with apitools' `linked:` carried, since that line pointed the transcriber's calls at the
#: office that hears (linked_from). A state that named the part keeps its own word, under the new id. Read here, so
#: no office comes up without the transcriber its workflows call; apps/hear/hooks/migrate writes it into the file.
PARTS_BECAME_APPS = {"apitools-asr": ("apitools", "hear")}

#: App ids that were RETIRED: the app left the product and no app took its id. authentik went on 2026-12-13
#: (DGO-3309, the owner: «כבר עברנו לauth משלנו»); forward-auth had been every office's identity since its
#: window (r030-004/006). A state may still name one. Switched off, it is a line to tidy (an info). Switched
#: on, or bound to a capability, it is an office that still RUNS it, and compiling that state would move it
#: silently onto whatever provides the capability now — forward-auth is then the ONE identity provider, so
#: rule 1 below never even reads the binding — and its people would arrive without their accounts. That
#: state is refused, naming the way out.
RETIRED_APP_IDS = {"authentik": "retired (DGO-3309): forward-auth is the office's identity. An office that "
                                "still runs authentik moves its people on the version it runs now "
                                "(scripts/identity-swap), then takes this one"}


def ensure_state():
    """The office has a platform.state.yaml, or it gets one. Never replaces an existing file.

    THREE ANSWERS, IN THIS ORDER, and the order is the point:

      1. the file is there — nothing happens. This is every ordinary run.
      2. it is missing and this checkout was ON a commit a moment ago (`ORIG_HEAD`, which a pull
         leaves behind): put back the copy THAT commit carried. This is the office whose file was
         tracked until the pull that untracked it — its own app set comes back, not the product's.
      3. it is missing and there is nothing to put back: a real first run → the tracked default.

    3 IS REFUSED ON A CHECKOUT THAT HAS COMPILED BEFORE (it has .generated/, or its own flag). "The
    desired state disappeared and we started the office from the product default" is a silent reset
    of somebody's deployment — the failure this whole split exists to make impossible — so it stops
    with what to do about it instead of doing something plausible.
    """
    if STATE.exists():
        return
    restored = None
    try:
        ref = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "ORIG_HEAD"],
                             cwd=REPO, capture_output=True, text=True, timeout=10)
        if ref.returncode == 0 and ref.stdout.strip():
            show = subprocess.run(["git", "show", f"{ref.stdout.strip()}:{STATE.name}"],
                                  cwd=REPO, capture_output=True, text=True, timeout=10)
            if show.returncode == 0 and show.stdout.strip():
                restored = show.stdout
    except (OSError, subprocess.SubprocessError):
        restored = None
    if restored is None:
        if GEN.exists():
            sys.exit(f"FATAL {STATE.name} is missing on a checkout that has compiled before "
                     f"({GEN.name}/ is here) — refusing to start it from {DEFAULT_STATE.name}. "
                     f"Restore this office's own {STATE.name}, or remove {GEN.name}/ to install the "
                     f"product default on purpose.")
        if not DEFAULT_STATE.exists():
            sys.exit(f"FATAL {STATE.name} is missing and there is no {DEFAULT_STATE.name} to create "
                     f"it from")
        restored = DEFAULT_STATE.read_text(encoding="utf-8")
        said = f"  info  {STATE.name}: created from {DEFAULT_STATE.name} (this checkout's first run)"
        # DGO-3007 (bs115 8:33, «ברירת מחדל לפי המכונה»): a NEW office takes its machine's language, written into
        # its own state here, once. It is never read again on a later render: an office that exists keeps its
        # language whatever the shell that compiles it says (a Claude session's LANG is en_US, the HP's office Hebrew).
        machine = machine_language()
        if machine and not re.search(r"(?m)^language[ \t]*:", restored):
            if restored and not restored.endswith("\n"):   # read_text() has made every line end a \n already
                restored += "\n"
            restored += f"language: {machine}\n"
            said += f", in the machine's language: {machine}"
    else:
        said = f"  info  {STATE.name}: restored from the commit this checkout was on (ORIG_HEAD)"
    with _state_lock():
        if STATE.exists():   # another first run created it while this one looked: never replace it, nor say so
            return
        print(said)          # before the write, as the twin says it (state.go): the same stdout if the write fails
        _write_state(restored)


def _default_apps():
    """The apps block of the product default, in the one form a comparison can trust, or None.

    Compared as bytes over the PARSED block (sorted keys, JSON): the question is whether this office's app
    set IS the product's, not whether two people wrapped it in the same comments. None — missing,
    unreadable, or no apps — never matches anything."""
    try:
        doc = read_yaml(DEFAULT_STATE.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    apps = doc.get("apps") if isinstance(doc, dict) else None
    if not isinstance(apps, dict) or not apps:
        return None
    return _canonical_apps(apps)


def _canonical_apps(apps):
    """An apps block as _default_apps() compares it (sorted keys, JSON), or None when it has none: a key YAML did
    not type as text (`on:` is True) cannot be sorted beside the others, and json.dumps raised TypeError there, out
    of load_state() and through every verb (DGO-2511: validate answered a traceback where it named the bad id).
    No product default has such a key, so None is the honest answer: it matches nothing."""
    try:
        return json.dumps(apps, sort_keys=True, ensure_ascii=False)
    except TypeError:
        return None


def load_state():
    ensure_state()
    st = read_yaml(STATE.read_text(encoding="utf-8")) or {}
    if st.get("schema_version") != 1:
        sys.exit(f"FATAL platform.state.yaml schema_version {st.get('schema_version')} unsupported (expected 1)")
    apps = st.get("apps") or {}
    # The one state that is never an office's own (DGO-3095): 2026-12-07 05:20Z, platform.state.yaml held
    # platform.state.default.yaml's apps block — 16 apps on, no azaria-group — and read as a state the
    # compiler had merely refreshed. Naming the default file on every read is what makes that shape say
    # what it is, before anyone acts on it.
    if apps and _canonical_apps(apps) is not None and _default_apps() == _canonical_apps(apps):
        print(f"  info  {STATE.name}: its apps block is byte-identical to {DEFAULT_STATE.name}'s — this is "
              f"the PRODUCT's app set, not this office's own", file=sys.stderr)
    for old_id, new_id in renamed_app_ids():
        if old_id in apps and new_id not in apps:
            apps[new_id] = apps.pop(old_id)
            print(f"  info  platform.state.yaml: legacy app id '{old_id}' is '{new_id}' now — "
                  f"run apps/{new_id}/hooks/migrate to rewrite the file", file=sys.stderr)
    for part, (parent, new_id) in PARTS_BECAME_APPS.items():
        if not isinstance(apps, dict) or new_id in apps:
            continue
        if part in apps:
            entry = apps.pop(part)
            # the part's calls went where its app's did: apitools' `linked:` is the new app's, unless its own says
            office = linked_from(apps.get(parent))
            if office and isinstance(entry, dict) and not linked_from(entry):
                entry = {**entry, "linked": office}
            apps[new_id] = entry
            print(f"  info  platform.state.yaml: '{part}' was a part of {parent} and is the app '{new_id}' now — "
                  f"run apps/{new_id}/hooks/migrate to rewrite the file", file=sys.stderr)
            continue
        try:
            ran = disposition(apps.get(parent)) == "enabled"
        except AttributeError:      # a `state:` that is not text: enabled_ids() names it, as it always did
            ran = False
        if ran:
            entry = {"state": "enabled", "by": "migration"}
            office = linked_from(apps.get(parent))
            if office:
                entry["linked"] = office
            apps[new_id] = entry
            print(f"  info  platform.state.yaml: {parent} ran its part '{part}', which is the app '{new_id}' now — "
                  f"read as enabled; run apps/{new_id}/hooks/migrate to write it", file=sys.stderr)
    return st


def default_bindings():
    """The PRODUCT's capability → provider choices: `product_bindings:` in platform.state.default.yaml.

    resolve() pulls in the provider they name for a capability that two apps provide when the office
    runs neither and has not switched the product's choice off — a state that names only the apps
    that use it, as every state could while one app provided it (forward-auth beside authentik,
    2026-10-22) — and names it between two the office runs. An office running one provider keeps it
    (rule 3), so a change here moves no office that runs authentik: the forward-auth window is each
    office's own state change (core-006). Read from the default file every time, under a key a fresh
    install's copy does not make its own binding. A default file that is missing, unreadable or binds
    nothing answers {}, and an ambiguity is refused as before."""
    try:
        doc = read_yaml(DEFAULT_STATE.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    raw = doc.get("product_bindings") if isinstance(doc, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {k: (v.get("provider") if isinstance(v, dict) else v) for k, v in raw.items()}


# ── validate ──────────────────────────────────────────────────────────────────
def runtime_errors(aid, a):
    """What the schema cannot say of a `runtime` (app.json: how the app starts where nothing runs containers,
    DGO-4049): its entry is in the app's own folder, and an engine that runs a program is told the port that
    program listens on. A wrong type or an engine nobody has is the type check's to say."""
    rt = a.get("runtime")
    if not isinstance(rt, dict) or rt.get("engine") == "go":
        return []
    errs, entry = [], rt.get("entry")
    if not isinstance(entry, str) or not entry or entry.startswith("/") or ".." in entry.split("/"):
        errs.append(f"{aid}: runtime.entry must be a path INSIDE the app's folder, got {entry!r}")
    elif not (a["_dir"] / entry).exists():
        errs.append(f"{aid}: runtime.entry '{entry}' not found")
    if rt.get("engine") != "static" and not rt.get("port"):
        errs.append(f"{aid}: runtime.port must say which port the entry listens on")
    env = rt.get("env")
    for k, v in (env.items() if isinstance(env, dict) else ()):
        if not isinstance(v, str):
            errs.append(f"{aid}: runtime.env.{k} must be text, got {v!r}")
    return errs


def _check_enums(aid, val, spec, path, errs):
    """Recursively enforce every `enum` the schema declares — including inside array items.

    validate() used to hardcode two enum checks (`kind`, `use[].strength`) and no others, so every
    enum nested under an array or a sub-object was decorative. `routing[].auth` is the one that
    matters: the schema says sso|none|basic, and the label emitter attaches the authentik
    forwardAuth middleware only on an exact `auth == "sso"`. So `auth: "SSO"`, `auth: "ssoo"`, or a
    stray trailing space passed validation, compiled cleanly, and published the app with **no
    authentication at all** — no error, no warning, and a healthy-looking stack.

    Checking enums generically rather than adding a third hardcoded case is the point: `module.group`
    had exactly the same hole, and so will the next enum somebody adds.
    """
    if spec.get("enum") is not None:
        # An explicit null is NOT a free pass. `auth: null` makes `r.get("auth", "sso")` return
        # None — the default never applies, because the key is present — so it failed the
        # `== "sso"` test and published an open route, exactly like a typo. Only accept None when
        # the schema actually declares null as a type.
        types = spec.get("type")
        types = [types] if isinstance(types, str) else list(types or [])
        if val is None and "null" in types:
            return
        if val not in spec["enum"]:
            errs.append(f"{aid}: {path} must be one of "
                        f"{'|'.join(map(str, spec['enum']))}, got {val!r}")
        return
    props = spec.get("properties")
    if props and isinstance(val, dict):
        for k, sub in props.items():
            if k in val:
                _check_enums(aid, val[k], sub, f"{path}.{k}", errs)
    items = spec.get("items")
    if items and isinstance(val, list):
        for i, el in enumerate(val):
            _check_enums(aid, el, items, f"{path}[{i}]", errs)


JS = {"object": dict, "array": list, "string": str, "boolean": bool,
      "integer": int, "number": (int, float)}


def _check_types(aid, val, spec, path, errs):
    """Declared types at EVERY depth, mirroring _check_enums directly above.

    2026-08-24: the type check ran isinstance() against each TOP-LEVEL key and stopped, so a nested
    value of the wrong type was never examined. Enums recursed; types did not, and nothing said why.

    That shipped a visible bug. platform-os-net/apps/network/app.json declares
    routing[0].module.name and .desc as {en,he} OBJECTS, while the schema declares both
    type=string. Nothing rejected it, the console sidebar stringified the object, and the entry
    rendered as "[object Object]share-2" with the icon id appended. The same file's TOP-LEVEL
    title/summary are objects and are correct - the schema declares those as objects - which is
    exactly why the mistake is easy to make and worth catching mechanically rather than in review.

    A value of the wrong type is NOT descended into: reporting "field 'x' must be string" and then
    a cascade of complaints about the keys inside it buries the one line that matters.
    """
    types = spec.get("type")
    if types:
        types = [types] if isinstance(types, str) else list(types)
        if not (val is None and "null" in types):
            want = tuple(t for t in (JS.get(x) for x in types) if t)
            if want and not isinstance(val, want):
                errs.append(f"{aid}: {path} must be {'|'.join(types)}, got {type(val).__name__}")
                return
    props = spec.get("properties")
    if props and isinstance(val, dict):
        for k, sub in props.items():
            if k in val:
                _check_types(aid, val[k], sub, f"{path}.{k}", errs)
    items = spec.get("items")
    if items and isinstance(val, list):
        for i, el in enumerate(val):
            _check_types(aid, el, items, f"{path}[{i}]", errs)


VERB_NAME = re.compile(r"[a-z][a-z0-9-]{0,40}")


def _check_ops(aid, a, spec, errs):
    """An app's `ops` (DGO-1244), what the structural walk cannot say: each op's required keys and no key the
    schema does not name, an id given once, the endpoint that serves it found, and a `verb` that is a verb's name.
    A value of the wrong type the type walk has said; an op that is not an object is skipped here.

    It reads the manifest only. Whether hooks/<verb> exists is DGO-1246's gate, on a whole checkout: the trees
    validate also runs on (the store's index, the twins' test trees) hold an app's manifest without its hooks, and a
    validate that looked for them refused all of those (measured on vps1, 2026-11-11: five Go suites)."""
    ops = a.get("ops")
    if not isinstance(ops, list):
        return
    served = [c["name"] for c in (a.get("capabilities") or [])
              if isinstance(c, dict) and isinstance(c.get("name"), str) and c.get("endpoint")]
    seen = set()
    for i, op in enumerate(ops):
        if not isinstance(op, dict):
            continue
        for miss in spec["required"]:
            if miss not in op:
                errs.append(f"{aid}: ops[{i}] has no '{miss}'")
        for extra in sorted(set(op) - set(spec["properties"])):
            errs.append(f"{aid}: ops[{i}] has the key '{extra}', which an op does not have")
        oid = op.get("id")
        if isinstance(oid, str):
            if not VERB_NAME.fullmatch(oid):      # the op's name in every answer: the schema's pattern, held here
                errs.append(f"{aid}: ops[{i}] id {oid!r} is not an op's name (a-z, 0-9, -)")
            if oid in seen:
                errs.append(f"{aid}: ops[{i}] '{oid}' is declared twice — an op's id is its name in the answer")
            seen.add(oid)
        path = op.get("path")
        if isinstance(path, str) and not path.startswith("/"):
            errs.append(f"{aid}: ops[{i}] path {path!r} does not start at the endpoint's root (/)")
        cap = op.get("capability")
        if cap is None and len(served) != 1:
            errs.append(f"{aid}: ops[{i}] names no capability, and the app has {len(served)} with an endpoint — "
                        f"name the one that serves it")
        elif isinstance(cap, str) and cap not in served:
            errs.append(f"{aid}: ops[{i}] capability '{cap}' is not one of this app's capabilities with an endpoint")
        verb = op.get("verb")
        if isinstance(verb, str) and not VERB_NAME.fullmatch(verb):   # a name, never `../x` (a `_x` file is a helper)
            errs.append(f"{aid}: ops[{i}] verb {verb!r} is not a verb's name (a-z, 0-9, -)")


PART_ID = re.compile(r"[a-z][a-z0-9-]{1,30}")


def _check_parts(aid, a, spec, errs):
    """An app's `parts` (DGO-2542), what the structural walk cannot say: each part's required keys and no key the
    schema does not name, an id the state can name, services the app's own compose declares — each in one part
    only — a capability it `serves` that the app provides, and a name it leaves `when_off` to a capability the app
    requires. A value of the wrong type the type walk has said; a part that is not an object is skipped here."""
    parts = a.get("parts")
    if not isinstance(parts, list):
        return
    if parts and not a.get("compose"):
        errs.append(f"{aid}: parts are services of the app's own compose file, and {aid} declares none")
        return
    declared = set(compose_services(a)) if isinstance(a.get("compose"), str) \
        and (a["_dir"] / a["compose"]).is_file() else set()
    provides = {c["name"] for c in (a.get("capabilities") or []) if isinstance(c, dict) and isinstance(c.get("name"), str)}
    requires = {u["capability"] for u in (a.get("use") or []) if isinstance(u, dict)
                and isinstance(u.get("capability"), str) and u.get("strength", "requires") in HARD}
    paths = a["data"].get("paths") if isinstance(a.get("data"), dict) else None
    kept = {x for x in paths if isinstance(x, str)} if isinstance(paths, list) else set()
    owner = {}
    for i, p in enumerate(parts):
        if not isinstance(p, dict):
            continue
        for miss in spec["required"]:
            if miss not in p:
                errs.append(f"{aid}: parts[{i}] has no '{miss}'")
        for extra in sorted(set(p) - set(spec["properties"])):
            errs.append(f"{aid}: parts[{i}] has the key '{extra}', which a part does not have")
        pid = p.get("id")
        if isinstance(pid, str):
            if not PART_ID.fullmatch(pid):
                errs.append(f"{aid}: parts[{i}] id {pid!r} is not an id the state can name (a-z, 0-9, -)")
            elif pid in YAML_NON_TEXT_IDS:
                errs.append(f"{aid}: parts[{i}] id '{pid}' is a word YAML does not read as text — the state could never name it")
        svcs = p.get("services")
        if isinstance(svcs, list) and not svcs:
            errs.append(f"{aid}: parts[{i}] names no service — a part is the services it leaves out")
        for s in (svcs if isinstance(svcs, list) else []):
            if not isinstance(s, str):
                continue
            if s not in declared:
                errs.append(f"{aid}: parts[{i}] names the service '{s}', which {aid}'s compose does not declare")
            elif s in owner:
                errs.append(f"{aid}: the service '{s}' is in two parts (parts[{owner[s]}] and parts[{i}])")
            else:
                owner[s] = i
        for c in (p.get("serves") if isinstance(p.get("serves"), list) else []):
            if isinstance(c, str) and c not in provides:
                errs.append(f"{aid}: parts[{i}] serves '{c}', which {aid} does not provide")
        for s in (p.get("stores") if isinstance(p.get("stores"), list) else []):
            if isinstance(s, str) and s not in kept:
                errs.append(f"{aid}: parts[{i}] stores '{s}', which {aid}'s data.paths does not list — a part's store "
                            f"is one of its app's own")
        off = p.get("when_off")
        alias = off.get("alias") if isinstance(off, dict) else None
        if isinstance(alias, dict):
            if not isinstance(alias.get("host"), str) or not alias.get("host"):
                errs.append(f"{aid}: parts[{i}] when_off.alias has no host — the name another app answers")
            cap = alias.get("capability")
            if not (isinstance(cap, str) and cap in requires):
                errs.append(f"{aid}: parts[{i}] when_off.alias leaves its name to {cap!r}, which {aid} does not require")
    for i, p in enumerate(parts):                       # after every part has said its services: `owner` is whole
        off = p.get("when_off") if isinstance(p, dict) else None
        ans = off.get("answers") if isinstance(off, dict) else None
        if not isinstance(ans, dict):
            continue
        svcs = p.get("services") if isinstance(p.get("services"), list) else []
        keeps, gone = ans.get("service"), ans.get("for")
        if not (isinstance(keeps, str) and keeps in declared and keeps not in owner):
            errs.append(f"{aid}: parts[{i}] when_off.answers names {keeps!r} — not a service {aid} runs whatever its parts are")
        if not (isinstance(gone, str) and gone in svcs):
            errs.append(f"{aid}: parts[{i}] when_off.answers is for {gone!r}, which is not a service of the part")
        env = ans.get("env")
        for k in sorted(env) if isinstance(env, dict) else []:
            if not isinstance(env[k], str):
                errs.append(f"{aid}: parts[{i}] when_off.answers env {k} is not text")


def validate(cat):
    """Structural validation without a jsonschema dependency (it isn't installed here)."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    allowed, required = set(schema["properties"]), set(schema["required"])
    errs = []
    provided = {}
    claimed_hosts, claimed_modules = {}, {}
    part_owners = {}                    # part id → the apps declaring it (DGO-2542): the state names a part as it names an app
    for aid, a in cat.items():
        keys = {k for k in a if not k.startswith("_")}
        for miss in required - keys:
            errs.append(f"{aid}: missing required field '{miss}'")
        for extra in keys - allowed:
            errs.append(f"{aid}: unknown field '{extra}'")
        # TYPE checking, not just presence. `title` and `summary` are {he,en} objects; writing
        # them as plain strings passed this validator (the key was present) and then blew up in
        # the console at runtime with "'str' object has no attribute 'get'" — the apps screen
        # showed an error instead of the catalog. Validate what the schema actually declares.
        for k, v in ((k, a[k]) for k in keys & allowed):
            spec = schema["properties"][k]
            types = spec.get("type")
            if not types:
                continue
            types = [types] if isinstance(types, str) else list(types)
            if "null" in types and v is None:
                continue
            want = tuple(t for t in (JS.get(x) for x in types) if t)
            if want and not isinstance(v, want):
                errs.append(f"{aid}: field '{k}' must be {'|'.join(types)}, got "
                            f"{type(v).__name__}")
                continue
            if isinstance(v, dict):
                for sub in spec.get("required", []):
                    if sub not in v:
                        errs.append(f"{aid}: field '{k}' is missing required key '{sub}'")
            _check_enums(aid, v, spec, f"field '{k}'", errs)
            _check_types(aid, v, spec, f"field '{k}'", errs)
        if aid in YAML_NON_TEXT_IDS:
            errs.append(f"{aid}: id '{aid}' is a word YAML does not read as text (yes/no/on/off/true/false/null) — "
                        f"platform.state.yaml could never name the app; choose another id")
        if a.get("layer") not in (1, 2, 3):
            errs.append(f"{aid}: layer must be 1|2|3")
        if a.get("kind") not in set(schema["properties"]["kind"]["enum"]):
            errs.append(f"{aid}: invalid kind '{a.get('kind')}'")
        for i, c in enumerate(a.get("capabilities", [])):
            # A capability with no name, or a name that is not text, was a KeyError or a TypeError here — a
            # traceback for a manifest mistake (DGO-612). No name is said here; a name of the wrong type the
            # type check above has said. Neither is registered: nothing could `use` it.
            if isinstance(c, dict) and "name" not in c:
                errs.append(f"{aid}: capabilities[{i}] has no name — nothing can `use` it")
                continue
            if isinstance(c, dict) and not isinstance(c["name"], str):
                continue
            provided.setdefault(c["name"], []).append(aid)
        for u in a.get("use", []):
            s = u.get("strength", "requires")
            if s not in STRENGTHS:
                errs.append(f"{aid}: use[{u.get('capability')}] bad strength '{s}'")
        _check_ops(aid, a, schema["properties"]["ops"]["items"], errs)
        _check_parts(aid, a, schema["properties"]["parts"]["items"], errs)
        for p in app_parts(a):
            part_owners.setdefault(p["id"], []).append(aid)
        # CONFLICTS. The loader already rejects a duplicate app id (and id != dirname), but two
        # DIFFERENT apps could still claim the same edge route or the same console tile. Whichever
        # compiled last would silently win: one app becomes unreachable, or its tile opens the
        # other. Debian calls this Conflicts/Replaces and refuses to co-install; Android enforces a
        # unique package name. Same idea — detect it at compile time, not in production.
        for r in (a.get("routing") or []):
            if r.get("host"):
                claimed_hosts.setdefault(r["host"], []).append(aid)
            mid = (r.get("module") or {}).get("id")
            if mid:
                claimed_modules.setdefault(mid, []).append(aid)
            # An app that runs only while it is used needs the routers the COMPILER writes: autoheal reads the
            # idle label it adds, and the waker copies its routers to answer while the app sleeps. A route that
            # carries its own labels (`emit_labels: false`) is skipped by the compiler whole, so its `on_demand`
            # was ignored without a word — and had it been honoured, the sleeping app would answer a bare 404
            # (supabase-studio, measured 2026-11-28, DGO-2623). Refused, so it is said where it is written.
            if r.get("on_demand") and not r.get("emit_labels", True):
                errs.append(f"{aid}: routing '{r.get('host') or r.get('service') or '?'}' declares on_demand with "
                            "emit_labels: false — the compiler writes no routers for it, so nothing would stop it "
                            "and nothing could wake it; let the compiler write its labels (emit_labels: true)")

        # ── the app's brief for the office agent ────────────────────────────────
        # A pointer to a file that is not there is the worst kind of manifest error: the app installs,
        # the platform is green, and the agent simply never learns how to operate it — a silence with
        # no owner. So the compiler refuses it here, at the same place compose paths are checked.
        ag = a.get("agent")
        if ag is not None:
            rel = (ag.get("context") or "").strip()
            if not rel:
                errs.append(f"{aid}: agent.context must name the brief file (convention: AGENT.md)")
            elif rel.startswith("/") or ".." in pathlib.PurePosixPath(rel).parts:
                errs.append(f"{aid}: agent.context must be a path INSIDE apps/{aid}/, got {rel!r}")
            elif not (a["_dir"] / rel).is_file():
                errs.append(f"{aid}: agent.context '{rel}' does not exist — the agent would never "
                            f"learn how to operate this app")
            else:
                size = (a["_dir"] / rel).stat().st_size
                if size > MAX_BRIEF_BYTES:
                    # a WARNING, never an error: one brief's length froze every render of Examplex and of vps1
                    # (2026-12-11, DGO-3265). The render injects it cut at the budget (render_agent_context);
                    # G114 still fails a gate run on it, so the size is held where it is written.
                    print(f"WARN {aid}: agent.context '{rel}' is {size} bytes, over the {MAX_BRIEF_BYTES} "
                          f"budget — injected cut at {MAX_BRIEF_BYTES}. It is injected into EVERY agent "
                          f"session, so it buys its size from every other app's brief. Cut it to what a "
                          f"caller cannot read off the manifest (what the app is FOR, its vocabulary, its "
                          f"traps).", file=sys.stderr)

        comp = a.get("compose")
        # a compose that is not text (`"compose": 5`) is the type check's to say; joining it to the path was a
        # TypeError and a traceback (DGO-612)
        if comp and isinstance(comp, str) and not (a["_dir"] / comp).exists():
            errs.append(f"{aid}: compose '{comp}' not found")
        if a.get("kind") in ("blueprint", "library") and comp:
            errs.append(f"{aid}: kind={a['kind']} must not declare compose")
        errs += runtime_errors(aid, a)
    for host, owners in sorted(claimed_hosts.items()):
        if len(owners) > 1:
            errs.append(f"route conflict: host '{host}' claimed by {', '.join(sorted(owners))} "
                        f"— only one app can own an edge route")
    for mid, owners in sorted(claimed_modules.items()):
        if len(owners) > 1:
            errs.append(f"tile conflict: console module '{mid}' claimed by {', '.join(sorted(owners))} "
                        f"— the shell would route one app's tile to the other")
    for pid, owners in sorted(part_owners.items()):
        if pid in cat:
            errs.append(f"part conflict: '{pid}' is a part of {', '.join(sorted(owners))} and an app's id "
                        f"— platform.state.yaml names both the same way")
        elif len(owners) > 1:
            errs.append(f"part conflict: '{pid}' is a part of {', '.join(sorted(owners))} "
                        f"— platform.state.yaml could not tell them apart")
    return errs, provided


# ── resolve ───────────────────────────────────────────────────────────────────
def resolve(cat, state, roots=None):
    """Return (ordered_enabled_ids, diagnostics). Enforces strength, ordering, cycles.

    roots: start the closure at these app ids instead of "every enabled app in the state".
    A lane (a CI job, a partial bring-up) wants "indox and whatever indox needs", which is a
    question about the GRAPH, not about the persisted disposition — so it must not be answered
    by editing platform.state.yaml. Everything downstream (strength, ops negotiation, ordering,
    cycles) is identical; only the seed set differs.
    """
    diags = []
    if roots:
        unknown = [r for r in roots if r not in cat]
        if unknown:
            sys.exit("FATAL unknown app id(s): " + ", ".join(sorted(unknown))
                     + " — not a manifest in platform-base/ or apps/")
        enabled = set(roots)
    else:
        enabled = enabled_ids(state, cat)
        parts = {p["id"] for a in cat.values() for p in app_parts(a)}   # named in the state as an app is (DGO-2542)
        for aid in (state.get("apps") or {}):
            if aid in RETIRED_APP_IDS and aid not in cat:
                if disposition(state["apps"][aid]) == "enabled":
                    diags.append(("error", f"{aid}: platform.state.yaml enables it — {RETIRED_APP_IDS[aid]}"))
                else:
                    diags.append(("info", f"{aid}: {RETIRED_APP_IDS[aid]} — switched off here, its line can go"))
            elif aid not in cat and aid not in parts:
                diags.append(("info", f"{aid}: in state but not yet migrated to apps/ (legacy lane)"))

    provider = {}
    for aid, a in cat.items():
        for c in a.get("capabilities", []):
            provider.setdefault(c["name"], []).append(aid)

    # Bridge: capabilities still served by un-migrated services. Satisfies `use` without adding a
    # node to the graph (the legacy lane already starts them). Shrinks to empty as apps migrate.
    legacy_caps = {}
    lc = REPO / "platform/legacy-capabilities.yaml"
    if lc.exists():
        legacy_caps = read_yaml(lc.read_text(encoding="utf-8")) or {}

    # transitively pull in providers of hard-used capabilities (ref-counted implicitly)
    # Admin-chosen capability -> provider bindings (the durable half of the decision).
    bindings = {k: v.get("provider") if isinstance(v, dict) else v
                for k, v in (state.get("bindings") or {}).items()}
    for cap in sorted(bindings, key=str):
        if isinstance(bindings[cap], str) and bindings[cap] in RETIRED_APP_IDS and bindings[cap] not in cat:
            diags.append(("error", f"{cap}: platform.state.yaml binds '{bindings[cap]}' — "
                                   f"{RETIRED_APP_IDS[bindings[cap]]}"))
    # ...and the product's, for a capability the office's state binds nothing for (default_bindings).
    product = default_bindings()
    # The walk starts from the SORTED seed, as the Go twin's does: `enabled` is a set, and a list made
    # of it follows the process's string hashing, so the `info` lines came in another order from one
    # process to the next and the twins' read verbs disagreed on the HP's state (DGO-1000).
    want, frontier = set(enabled), sorted(enabled)
    while frontier:
        aid = frontier.pop()
        for u in uses_of(cat[aid]):
            if u.get("strength", "requires") not in HARD:
                continue
            cap = u["capability"]
            provs = provider.get(cap, [])
            if not provs:
                if cap in legacy_caps:
                    diags.append(("info", f"{aid}: '{cap}' served by legacy '{legacy_caps[cap]}' (not yet migrated)"))
                else:
                    diags.append(("error", f"{aid}: requires capability '{cap}' — no provider in catalog "
                                           f"and not declared in platform/legacy-capabilities.yaml"))
                continue
            # ops negotiation: refuse a provider missing a required op
            need = set(u.get("ops") or [])
            ok = []
            for p in provs:
                # NB: do not rebind `cap` here — it holds the capability NAME and is used below for
                # binding lookup and diagnostics. This loop needs the provider's capability DICT.
                pcap = next(c for c in cat[p]["capabilities"] if c["name"] == cap)
                have = set(pcap.get("required_ops", [])) | set(pcap.get("optional_ops", []))
                if need and not need <= have:
                    diags.append(("error", f"{aid}: provider '{p}' lacks ops {sorted(need - have)} for '{cap}'"))
                else:
                    ok.append(p)
            # PROVIDER SELECTION. `ok[:1]` picked whichever provider the catalog dict happened to
            # yield first — silent, non-deterministic, and unauditable the moment two apps provide
            # the same capability. Selection is now an explicit, reviewable decision, in the order
            # every mature package manager uses:
            #   1. a binding recorded in platform.state.yaml   (the admin's choice — Android's
            #      remembered "preferred activity" / Debian's update-alternatives manual mode)
            #   2. the consumer's declared `default_provider`  (Snap's default-provider)
            #   3. the ONE eligible provider this office runs (its own state enables it) — its
            #      choice, made by enabling it: authentik in every office this product starts, and
            #      forward-auth in a pre-release office that runs it alone
            #   4. the product's binding, `product_bindings:` in platform.state.default.yaml — which
            #      provider to pull in for an office that runs neither (a state that names only the
            #      apps that use it), and which of two it runs — never one this office switched off
            #   5. the only candidate
            # Rules 3 and 4 decide only what was refused before them, so an office that planned
            # keeps its provider. Ambiguity with no rule is NOT resolved by guessing: it fails the
            # plan and names every candidate, so the operator picks instead of finding out in production.
            chosen = None
            if len(ok) == 1:
                chosen = ok[0]
            elif len(ok) > 1:
                bound = bindings.get(cap)
                pref = u.get("default_provider")
                if bound and bound in ok:
                    chosen = bound
                    diags.append(("info", f"{cap}: bound to '{chosen}' by platform.state.yaml"))
                elif bound:
                    diags.append(("error", f"{cap}: platform.state.yaml binds '{bound}', which is not "
                                           f"an eligible provider ({', '.join(sorted(ok))})"))
                elif pref and pref in ok:
                    chosen = pref
                    diags.append(("info", f"{cap}: '{chosen}' selected via {aid}'s default_provider"))
                else:
                    # what THIS office's state runs, and what it lists but switched off — the state's,
                    # never a lane's roots; a provider that names the capability twice is one provider
                    running = sorted({p for p in ok if p in enabled_ids(state, cat)})
                    listed = state.get("apps") or {}
                    prod = product.get(cap)
                    if len(running) == 1:
                        chosen = running[0]
                        diags.append(("info", f"{cap}: '{chosen}' is the one eligible provider this office runs"))
                    elif prod and prod in ok and (prod in running if running else prod not in listed):
                        chosen = prod
                        diags.append(("info", f"{cap}: bound to '{chosen}' by {DEFAULT_STATE.name} "
                                              f"(this office's {STATE.name} binds none)"))
                    else:
                        diags.append(("error",
                            f"{aid}: capability '{cap}' has {len(ok)} eligible providers "
                            f"({', '.join(sorted(ok))}) and no rule to choose — set "
                            f"`bindings.{cap}` in platform.state.yaml or `default_provider` on the use[] entry"))
            # …unless this office says the provider is used from a LINKED office and does not run here
            # (`apps.<provider>: { state: disabled, linked: <office> }`, DGO-4754): an app that moved to another computer
            # keeps the engine that stayed behind (the Dell's NewsFlow reads through the HP's browser). The office stated
            # it; nothing is guessed from what the link happens to publish. The Go twin is resolve.go, in the same words.
            listed = state.get("apps")                  # an `apps:` that is no mapping names no app, as the Go twin reads it
            entry = listed.get(chosen) if chosen and isinstance(listed, dict) else None
            if chosen and chosen not in want and linked_from(entry) and disposition(entry) != "enabled":
                diags.append(("info", f"{chosen}: '{cap}' for {aid} is used from the linked office "
                                      f"'{linked_from(entry)}'"))
                continue
            if chosen and chosen not in want:
                want.add(chosen); frontier.append(chosen)
                diags.append(("info", f"{chosen}: pulled in as provider of '{cap}' for {aid}"))

    # A SERVER OFFICE'S PORT-80 ANSWER IS NOT AN OPTION (DGO-1595). platform-base/https-redirect's own
    # brief says it IS the answer on port 80 of a public office, and that is a property of the EDGE,
    # not a choice an office has to remember to declare: measured 2026-11-09, after the app shipped and
    # nothing enabled it, vps1 (a server office, DEPLOYMENT_DOMAIN with a dot and no resolver override)
    # still served its apps in cleartext — `http://meet.staging…/` answered 200 — and its zz-https.yaml
    # carried only the hsts middleware. So the compiler pulls it in for a server office, exactly the
    # way it pulls a capability's provider in, and `HTTPS_REDIRECT=off` in `.env` stays the owner's
    # deliberate closing (an office whose ACME cannot issue, or a name in front of something else).
    # NOT for a `roots` lane: `--for indox` is a question about the graph, and a lane brings up what
    # the graph says, not the edge's own answer. The Go twin is platform/golib/compiler/resolve.go, in the same
    # words. This block was lost once, in a take of 2026-11-11 (cb33a827e), and Examplex's and Exampleu's
    # offices, installed by `dgo run`, answered port 80 with no redirect; test_resolve.py now holds
    # it (DGO-1984).
    if not roots and server_office() and "https-redirect" in cat and "https-redirect" not in want \
            and (_envfile_value("HTTPS_REDIRECT") or "").strip().lower() != "off":
        want.add("https-redirect")
        diags.append(("info", "https-redirect: pulled in as the port-80 answer of a server office"))

    # A PART THAT BECAME AN APP RUNS WHERE THE PART RAN (DGO-3808), by running_parts' own two rules: a part ran
    # wherever its app ran unless the office named it, and a part the office named off still ran while an app of the
    # plan used what it serves (Meet's speech). load_state renames a part's line, and reads the app enabled where
    # the parent's own line is; this is the rest — a parent the plan pulls in (INDOX pulls apitools, whose line may
    # say nothing) and the use of what it serves. So an office that ran the transcriber runs hear, and one that never
    # ran apitools does not start one. An app listed there has no hard use of its own (test_resolve holds it), so
    # nothing it needs is left unwalked. The Go twin is resolve.go, in the same words.
    listed = state.get("apps") or {}
    for part, (parent, new) in PARTS_BECAME_APPS.items():
        if new in want or new not in cat or parent not in want:
            continue
        if new not in listed:
            why = f"its part '{part}' ran wherever {parent} runs, and this office names no '{new}'"
        else:
            serves = {c["name"] for c in cat[new].get("capabilities") or [] if isinstance(c, dict)}
            users = sorted(a for a in want for u in uses_of(cat[a])
                           if u.get("strength", "requires") != "conflicts" and u.get("capability") in serves)
            if disposition(listed[new]) == "archived" or not users:
                continue
            why = f"{users[0]} uses what it serves, as it did as {parent}'s part '{part}'"
        want.add(new)
        diags.append(("info", f"{new}: pulled in — {why}"))

    # CONFLICTS. `conflicts` was in STRENGTHS but nothing ever read it, so declaring one did
    # nothing. Debian splits this in two and the distinction is the useful part:
    #   Breaks    -> the other must be DECONFIGURED (here: disabled; data kept)
    #   Conflicts -> the other must be REMOVED      (here: uninstalled)
    # Policy's own guidance is to prefer the softer form, so `conflicts` means "these two cannot
    # both be enabled" and is reported as a plan failure naming BOTH apps — never resolved by
    # silently dropping one, which is the failure mode Gateway API explicitly forbids.
    for aid in sorted(want):
        for u in uses_of(cat[aid]):
            if u.get("strength") != "conflicts":
                continue
            target = u.get("capability")
            # a conflict may name a capability (every provider of it) or a specific app id
            hits = [p for p in provider.get(target, []) if p in want] if target in provider else []
            if target in want:
                hits.append(target)
            for other in sorted(set(hits)):
                if other == aid:
                    continue
                diags.append(("error",
                    f"conflict: '{aid}' and '{other}' cannot both be enabled "
                    f"({aid} declares conflicts with '{target}') — disable one in "
                    f"platform.state.yaml"))

    # ordering graph: only `after` edges, and never through weak links (Fuchsia)
    edges = {aid: set() for aid in want}
    for aid in want:
        for u in uses_of(cat[aid]):
            if not u.get("after", True) or u.get("dependency", "strong") == "weak":
                continue
            for p in provider.get(u["capability"], []):
                if p in want and p != aid:
                    edges[aid].add(p)

    order, seen, stack = [], {}, []

    def visit(n):
        st = seen.get(n)
        if st == 2:
            return
        if st == 1:
            cyc = " -> ".join(stack[stack.index(n):] + [n])
            diags.append(("error", f"dependency CYCLE: {cyc} (break it with dependency:'weak')"))
            return
        seen[n] = 1; stack.append(n)
        for d in sorted(edges.get(n, ())):
            visit(d)
        stack.pop(); seen[n] = 2; order.append(n)

    for n in sorted(want):
        visit(n)
    return order, diags


def write(path, text):
    r"""Write one generated file with LF endings, on every platform.

    `write_text(..., encoding="utf-8")` uses the PLATFORM newline. So running `dgo reconcile` on
    Windows — which CLAUDE.md lists as one of the three supported environments — emitted CRLF into
    every file under .generated/. Those files are staged into the shipped artifact by
    packaging/stage-control.py, so a Windows-built artifact and a Linux-built one differ
    byte-for-byte from identical source, and the manifest hash the release signs depends on who
    built it. (This was one of the reasons the old G1 "rendering is byte-identical" gate was DELETED
    on 2026-07-30 rather than re-goldened — it could not hold across platforms, and nothing asserts
    byte-equivalence of the render today. See scripts/refactor/GATES.md, "Why G1 was deleted".
    Emitting LF everywhere still matters: the shipped ARTIFACT must be reproducible.)

    Found by rendering twice on the same commit and diffing: all 26 lines "changed" and every
    include was identical.

    appinstall.py and signing.py already pass newline="\n" for exactly this reason. This is the same
    fix for the writers in this file, in one place so the next one cannot forget it.

    A FILE THAT ALREADY SAYS THIS IS LEFT ALONE. Everything written here is watched by something —
    the sign-in worker watches its blueprints, the edge its dynamic config, the console its tiles —
    and a watcher cannot tell a rewrite from a change. Every render runs on every `dgo` verb and
    every control-plane job, and each one made the sign-in worker re-apply its whole generated
    blueprint (forty providers, twice: a truncate and a write are two events), with nothing in it
    different. Measured on hp-laptop, 2026-10-05: eight renders in an hour, sixteen full applies.
    """
    path, data = pathlib.Path(path), text.encode("utf-8")
    try:
        if path.read_bytes() == data:
            return
    except OSError:
        pass                            # not there yet (or unreadable): writing it is the answer
    # A compiled file ANOTHER user wrote, in a directory this one owns, is replaced rather than refused. The
    # control plane compiles inside its container as root (app-management, for a linked office's apps).
    # Measured 2026-11-01 on the Dell (DGO-1080): the MacBook's apps arrived as root-owned
    # `remote.macbook.*.json`, and the owner's next `dgo run` refused to start on «Permission denied».
    # Only on that failure: a rename on every write would leave a single-file mount on the old inode.
    # The Go twin's `write` does the same. (Every writer goes through here — the edge's three files
    # wrote past it, every render, until DGO-628.)
    try:
        path.write_bytes(data)
    except PermissionError:
        path.unlink()
        path.write_bytes(data)


#: what the compiler writes OUTSIDE .generated/, into a committed directory: the edge's files (render_https_redirect,
#: render_serve, the public routes). The Go twin's handBackFiles is the same list.
HAND_BACK_FILES = ("platform-base/traefik/config/zz-https.yaml",
                   "platform-base/traefik/config/zz-serve.yaml",
                   "platform-base/traefik/config/zz-public.yaml")


def hand_back(repo=None, euid=None):
    """What a compile run AS ROOT left root-owned in a checkout someone else owns goes back to that owner
    (DGO-121, the owner ×7: «.generated/ should not be touched at all»): every entry under `.generated/`, and the
    compiled files in committed directories (HAND_BACK_FILES), whose owner is root gets the checkout's uid:gid.

    The control plane compiles as root on the office's checkout mounted read-write — app-management's container, the
    office agent's (bina-ds runs as root with the checkout and the engine's socket), a converge that logs in as root: measured 2026-11-10 on the Dell, 843 of 1,077 entries of .generated/ were root's (the registry's
    remote.*.json from such a render). Every writer here — the overlays `dc` rewrites, a mkdir, a copytree — is one
    more way in, so it is answered once, after the command, not at each of them; `write` only stopped the owner's next
    write from failing on them. A no-op unless this process is root and the checkout is not root's (an office
    installed under /opt as root keeps root's files). The last part of a path is never followed (lchown), os.walk
    does not descend into a linked directory, and a .generated/ that is a link is not walked. It prints nothing
    (callers read this program's stdout and its first stderr line) and never raises: it runs in a `finally` that
    must not replace main()'s answer. The Go twin: compiler.HandBack. Returns how many entries it handed back."""
    try:
        return _hand_back(repo, euid)
    except Exception:                    # noqa: BLE001 — never the reason a good compile reports a failure
        return 0


def _hand_back(repo, euid):
    euid = (os.geteuid() if hasattr(os, "geteuid") else -1) if euid is None else euid
    if euid != 0 or not hasattr(os, "lchown"):
        return 0
    repo = pathlib.Path(repo) if repo is not None else REPO
    try:
        owner = os.stat(repo)
    except OSError:
        return 0
    if owner.st_uid == 0:
        return 0
    paths = []
    gen = repo / ".generated"
    try:
        walk = stat.S_ISDIR(os.lstat(gen).st_mode)          # a link is not a directory to lstat
    except OSError:
        walk = False
    if walk:
        paths.append(str(gen))
        for top, dirs, files in os.walk(gen, onerror=lambda _e: None):
            paths += [os.path.join(top, n) for n in dirs + files]
    paths += [str(repo / f) for f in HAND_BACK_FILES]
    n = 0
    for p in paths:
        try:
            if os.lstat(p).st_uid == 0:
                os.lchown(p, owner.st_uid, owner.st_gid)
                n += 1
        except OSError:
            continue
    return n


#: The shared network every service joins. `traefik-network` is its KEY in every compose file and, unless
#: this office's .env says otherwise, its docker NAME as well.
SHARED_NETWORK = "traefik-network"
#: What docker accepts as a network's name…
_NETWORK_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
#: …but for the three it keeps for itself.
_NETWORK_RESERVED = ("bridge", "host", "none")
_SHARED_OVERLAY = "shared-network.override.yml"
#: A .env line that means to assign BBOX_SHARED_NETWORK, however it is spelled: after a byte-order mark,
#: after spaces, after `export`, with spaces before the `=`.
_SHARED_NAME_MEANT = re.compile("^" + chr(0xFEFF) + "?[ \t]*(?:export[ \t]+)?BBOX_SHARED_NETWORK[ \t]*=")


def shared_network_name():
    """The docker NAME this office's .env gives its shared network (`BBOX_SHARED_NETWORK`) — "" when it
    gives none, or the default written out.

    An office installed BESIDE another stack on the same engine must not join that stack's network:
    both answer to the same short aliases (redis, n8n, portainer…) and would cross-wire by DNS with no
    error anywhere. Measured on a client's server, 2026-10-05: a `traefik-network` holding 18 containers
    of an older stack was already there. So such an office keeps the KEY `traefik-network` in every file
    and gives the network another NAME.

    THE NAME ITSELF, OR NOTHING. The value is taken as written and refused — the render stops — unless it
    is a name docker takes: no reference (`${…}`: compose reads .env in its own order and would resolve one
    differently from this reader, and a name two readers disagree on puts half the office on each
    network), no comment after it, no space inside quotes, none of docker's own three. A refusal and not
    a fallback: falling back means joining the very network the office was told to avoid.
    """
    # A line that MEANS to name it and is not one this reader takes: `export KEY=…`, a space before the
    # key or around the `=`, a byte-order mark before the first line. Compose's own reader takes some of
    # those, so every other key of such a file works — and this one would read as "no name" and bring
    # the office up on `traefik-network`. Said, not skipped.
    lines = ENVFILE.read_text(encoding="utf-8", errors="replace").split("\n") if ENVFILE.is_file() else []
    for ln in lines:
        ln = ln[:-1] if ln.endswith("\r") else ln
        if "BBOX_SHARED_NETWORK" in ln:
            if _SHARED_NAME_MEANT.match(ln) and (_env_assign(ln) or ("",))[0] != "BBOX_SHARED_NETWORK":
                sys.exit(f"FATAL .env: the line {ln!r} is not read as an assignment — write "
                         f"`BBOX_SHARED_NETWORK=<name>` from the first column, with no `export` and no "
                         f"space around the `=`")
    raw = _envfile_assignments().get("BBOX_SHARED_NETWORK") or ""
    if not raw or raw == SHARED_NETWORK:
        return ""
    if not _NETWORK_NAME.match(raw) or raw in _NETWORK_RESERVED:
        sys.exit(f"FATAL .env: BBOX_SHARED_NETWORK={raw!r} is not a docker network name written on its own "
                 f"(letters, digits, `_`, `.`, `-`, a letter or a digit first; no reference, no comment "
                 f"after it, and not bridge, host or none)")
    return raw


def shared_network_overlay(name, services) -> str:
    """`.generated/shared-network.override.yml` for an office whose shared network is called `name`:
    the network's NAME, and for every compiled service the label that tells the edge which of the
    container's addresses to dial — "" for no name (no file, and a -f list byte-identical to before).

    Pure: a name and service names in, YAML text out.

    ONE top-level overlay, and no line in any app's file. Compose refuses an INCLUDED network whose
    definition differs from another included file's («networks.traefik-network conflicts with imported
    resource», measured on Compose 2.38.2, 2026-11-24), so a `name:` written into the app files must be
    in every one of them — and one file without it, a client's own app among them, would then stop `dc`
    on every office. A top-level file merged over uniform includes is accepted by that Compose and by
    5.3.1 alike.

    THE LABEL, FOR EVERY SERVICE. Eighteen services say `traefik.docker.network=traefik-network` in
    their own files, and a client's app may; on this office that names a network the container is not
    on, and the edge then takes whichever address it meets first (the 504s of DGO-1592). The overlay is
    merged after the apps' files, so its label wins for every service, whatever the file says. The edge's
    own default stays `traefik-network`: nothing of this office consults it any more, and a container of
    the OTHER stack — which this office's edge may be serving — is dialed on the network it really is on.

    AND THE NAME, IN EVERY CONTAINER. Code inside a container that starts one of its own (a backup's
    helper, the follow runner, a site) or reads the engine (the computers door) must use the same name.
    Each service is handed `BBOX_SHARED_NETWORK` here, so no app's compose file gains a line — an office
    that names nothing gets no such variable, and no container of it changes.

    The name is written here, not a `${…}` for compose to resolve: this file is the one place the
    office's network is named, and what was validated is what runs.
    """
    if not name:
        return ""
    out = ["# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.",
           "# This office's .env names its shared network (BBOX_SHARED_NETWORK): it lives beside another",
           "# stack on this engine, whose own `traefik-network` it must not join.",
           "networks:",
           f"  {SHARED_NETWORK}:",
           "    external: true",
           f'    name: "{name}"']
    if services:
        out.append("services:")
        for svc in sorted(services):
            out.append(f"  {svc}:")
            out.append("    labels:")
            out.append(f'      traefik.docker.network: "{name}"')
            out.append("    environment:")
            out.append(f'      BBOX_SHARED_NETWORK: "{name}"')
    return "\n".join(out) + "\n"


def render_shared_network():
    """Write the shared network's overlay for an office that names one; remove it when it names none.
    The render's own call: what it cannot read stops the render, as render_logging's does."""
    name = shared_network_name()
    # the compiled set is read only where there is a name to give it: every other office renders as before
    text = shared_network_overlay(name, _compiled_services() if name else ())
    if text:
        write(GEN / _SHARED_OVERLAY, text)
        return True
    (GEN / _SHARED_OVERLAY).unlink(missing_ok=True)
    return False


def _shared_network_listed():
    """What compose is handed for the shared network, decided NOW: None for an office that names none,
    else the overlay's path — WRITTEN HERE, from .env's name and the services compiled at this moment.

    Written at every call, like the CPU plan's effective file, because compose reads .env and the apps'
    files live while an overlay written only at render is a photograph: a .env edited with no render
    after it, a `dgo rollback` to a generation from before the name, an app whose service was removed
    by a pull (the overlay would name a service that is not there, and compose then refuses the WHOLE
    project) or added (no label: the edge takes whichever of its addresses it meets first). Unchanged
    bytes are not rewritten.

    IT FAILS CLOSED. Where the name cannot be given — the value is no name, or the compiled set cannot
    be read — the answer is a path that does not exist, named for the reason, and compose stops on it.
    Never an exit and never "no overlay": scripts/lib.sh compose_args reads this verb's stdout alone, so
    an exit here is a compose with no -f at all (zero services, exit 0), and no overlay is the office
    brought up on `traefik-network`, the other stack's, with every container healthy and nothing said.
    The reason is also said on stderr, for whoever runs the verb by hand."""
    try:
        name = shared_network_name()
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return GEN / "REFUSED-BBOX_SHARED_NETWORK-in-env-is-no-docker-network-name.yml"
    out = GEN / _SHARED_OVERLAY
    if not name:
        # an overlay an earlier name left is not this office's any more: scripts/lib.sh reads the name from
        # it. One that cannot be removed is left (it is not listed, so compose does not read it).
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    try:
        services = _compiled_services()
    except Exception:                              # whatever it is: without the set there is no overlay to hand
        print(f"FATAL .env names the shared network {name!r} (BBOX_SHARED_NETWORK) but the compiled services "
              f"cannot be read — run: python3 platform/manager/reconcile.py render", file=sys.stderr)
        return GEN / "REFUSED-shared-network-services-cannot-be-read-run-reconcile-render.yml"
    try:
        write(out, shared_network_overlay(name, services))   # unchanged bytes: only read, never written
    except OSError:
        # .generated/ belongs to another user (a render as root, this verb as the office's user) and the
        # overlay on disk says something else: what it says is not what this office is told now
        print(f"FATAL .env names the shared network {name!r} (BBOX_SHARED_NETWORK) but .generated/{_SHARED_OVERLAY} "
              f"cannot be written — render again as the user that owns .generated/", file=sys.stderr)
        return GEN / "REFUSED-shared-network-overlay-cannot-be-written-render-again.yml"
    return out


def compose_files():
    """Canonical -f order for every consumer (dgo, G1 gate, CI). Overlays come last."""
    files = [(GEN / "compose.yml").relative_to(REPO).as_posix()]
    # The shared network's name, for an office that is told one (_shared_network_listed). Right after the
    # compiled file: it is merged over every app's own file, and no generated overlay sets what it sets.
    # Present only on such an office: every other keeps a byte-identical -f list.
    shared = _shared_network_listed()
    if shared is not None:
        files.append(shared.relative_to(REPO).as_posix())
    if (GEN / "routing.override.yml").exists():
        files.append((GEN / "routing.override.yml").relative_to(REPO).as_posix())
    # The reverse plane's network aliases: one `<alias>.<office>` per remote app on the link proxy's
    # namespace. Present only when some office is shown here, so an office with no linked peer keeps
    # a byte-identical -f list.
    if (GEN / "remote.override.yml").exists():
        files.append(_aliases_with_a_host(GEN / "remote.override.yml").relative_to(REPO).as_posix())
    # The names a part this office does not run leaves to another app (parts_overlay, DGO-2542): network
    # aliases only, like the reverse plane's above. Present only where such a part is off.
    if (GEN / PARTS_OVERLAY_NAME).exists():
        files.append((GEN / PARTS_OVERLAY_NAME).relative_to(REPO).as_posix())
    # Credential-broker cutovers LAST: this overlay blanks env vars the app's own compose sets, and
    # compose merges later files over earlier ones, so its position is load-bearing rather than
    # cosmetic. Emitted only when some app declares `broker` — an estate with none renders no file
    # and the -f list is byte-identical to before.
    if (GEN / "connections.override.yml").exists():
        files.append((GEN / "connections.override.yml").relative_to(REPO).as_posix())
    # The bounded log of every container (`logging.override.yml`, below). It carries ONLY `logging:`
    # for names that already exist, so its position is not load-bearing; it sits before the CPU plan
    # so the two never disagree about what "last" means.
    if (GEN / "logging.override.yml").exists():
        files.append((GEN / "logging.override.yml").relative_to(REPO).as_posix())
    # The CPU plan (gate G65), rendered by scripts/perf-profile-apply. What compose is given of it
    # is only its `services:` — a cap this machine has too few cores to create, lowered to the
    # machine's (on an emulated CPU, every cap lifted: cpu-budget-lint.py) — LAST, because a later
    # file wins. The budget's SCALE is not here: it moves with
    # every app switched on or off, so it is told to the running containers (`docker update`,
    # lib.sh cpu_caps_apply) and is no container's identity.
    if (GEN / "cpu-budget.yml").exists():
        files.append(_effective_cpu_budget().relative_to(REPO).as_posix())
    return files


def _compiled_services():
    """Every service name the compiled set declares: the `include:` list of .generated/compose.yml
    plus the routing/connections overlays. Raises on an unreadable file — callers decide what a
    missing answer means for them: compose_files()' overlays fail open (no overlay rather than a broken
    project); render_logging() lets it stop the render."""
    compiled = read_yaml((GEN / "compose.yml").read_text(encoding="utf-8")) or {}
    have = set((compiled.get("services") or {}).keys())
    # The compiled file is an `include:` list; the services live in the included files.
    for inc in compiled.get("include") or []:
        p = REPO / (inc if isinstance(inc, str) else inc.get("path", ""))
        if p.is_file():
            have |= set(((read_yaml(p.read_text(encoding="utf-8")) or {}).get("services") or {}).keys())
    for extra in ("routing.override.yml", "connections.override.yml"):
        p = GEN / extra
        if p.exists():
            have |= set(((read_yaml(p.read_text(encoding="utf-8")) or {}).get("services") or {}).keys())
    return have


#: A container's log is bounded BY DECLARATION, not by luck. Docker's `json-file` driver has no size
#: limit unless one is given, and an office's disk then fills one container at a time: measured on the
#: HP 2026-11-09 (DGO-1393), `plane-db` wrote 1.2 MB a minute — 815 MB of one log — because
#: `log_min_duration_statement=150ms` on a machine whose load makes ordinary queries slow. The office
#: cannot legislate what each app's own service logs; it CAN legislate how much of it the disk keeps.
#: 10 MB × 3 files = 30 MB per container at worst, which is a rounding error against a 476 GB drive.
LOG_DRIVER = "json-file"
LOG_MAX_SIZE = "10m"
LOG_MAX_FILES = "3"


def logging_overlay(services) -> str:
    """The `logging:` of the containers that have none, as ONE overlay — the office's default.

    Pure: names in, YAML text out, so a gate can prove the property without rendering (G100).
    A service that is not named here is not bounded, which is why the gate compares this against
    every service the composes declare rather than against a sample."""
    if not services:
        return ""
    out = ["# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.",
           "# A bounded log for every container (DGO-1393): max-size x max-file per service.",
           "services:"]
    for name in sorted(services):
        out.append(f"  {name}:")
        out.append("    logging:")
        out.append(f"      driver: {LOG_DRIVER}")
        out.append("      options:")
        out.append(f'        max-size: "{LOG_MAX_SIZE}"')
        out.append(f'        max-file: "{LOG_MAX_FILES}"')
    return "\n".join(out) + "\n"


def _services_without_logging():
    """Every compiled service whose OWN compose gives it no `logging:` block.

    The platform's convention already bounds most services (95 of 114 today, 1m-10m x 1-3 files), and
    an app that chose its own bound keeps it: this overlay fills the GAP, it never overrules a
    declaration. What it must not do is leave one unbounded — `plane-db`, `project-pln`, the platform
    postgres and the whole supabase gateway were among the 19 that had nothing (DGO-1393)."""
    missing = set()
    try:
        compiled = read_yaml((GEN / "compose.yml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return missing                       # no compile yet, or a compile being rewritten
    for inc in compiled.get("include") or []:
        path = REPO / (inc if isinstance(inc, str) else inc.get("path", ""))
        if not path.is_file():
            continue
        try:
            doc = read_yaml(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            # A compose another session is writing right now: leave it out rather than abort the
            # render of the whole office.
            continue
        for name, body in (doc.get("services") or {}).items():
            if not isinstance(body, dict) or not body.get("logging"):
                missing.add(name)
    # NOT the overlays: routing/remote re-declare a service with labels alone, so asking THEM whether
    # a service declares `logging:` answers "no" for every service the compiler routes — which would
    # have had this function "fill" 33 services here instead of the 19 that really declare nothing,
    # overriding bounds an app had chosen (measured 2026-11-09, before the review).
    return missing


def render_logging():
    """Write `.generated/logging.override.yml` for the services that have none; remove it when empty.

    CONSEQUENCE, for whoever brings an office up next: a service that gains a `logging:` block is a
    service whose config changed, so compose RECREATES it on the next `up` — once, on the first
    bring-up after this lands (14 containers on the HP on 2026-11-09). That is the cost of bounding a
    log that had no ceiling, and it is paid in one restart rather than in a full disk later."""
    text = logging_overlay(_services_without_logging() & _compiled_services())
    if text:
        write(GEN / "logging.override.yml", text)
        return True
    if (GEN / "logging.override.yml").exists():
        (GEN / "logging.override.yml").unlink()
    return False


# ── a memory limit this machine cannot give, said at render (DGO-1797, package 7) ─────────────────────────────
# The Dell's .env gave Ollama 9G of its 15.4 GB (OLLAMA_MEMORY) while the app declares 6g, and nothing said a word:
# the compiler only showed `resources`, G30 counts the declared figure, and compose took the .env's. Said here, as
# a warning and nothing more — a machine may mean it — for every app alike: no app is named in this code.
#: docker's own reading of a size (compose-go's RAMInBytes): a number, a unit, binary multiples. ASCII digits and
#: fullmatch, so the Go twin's RE2 reads exactly the same (Python's \d takes «٦», its $ a trailing newline)
MEM_SIZE = re.compile(r"([0-9]+(?:\.[0-9]+)?) ?([kKmMgGtTpP])?[iI]?[bB]?")
#: a compose value that is ONE reference to .env — `${NAME}`, `${NAME:-default}` or `${NAME-default}`
ENV_ONLY = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?-)([^}]*))?\}")
#: one service may take this share of the machine's memory before render says so
HOST_SHARE_PCT = 50
MEMINFO = pathlib.Path("/proc/meminfo")


def _mem_bytes(v):
    """A memory size as docker reads it, in bytes (exact: integer arithmetic), or None for what is not one."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if 0 <= v < 2 ** 62 else None
    m = MEM_SIZE.fullmatch(v) if isinstance(v, str) else None
    if not m:
        return None
    whole, _, frac = m.group(1).partition(".")
    mult = 1024 ** "_kmgtp".index((m.group(2) or "_").lower())
    n = int(whole) * mult + (int(frac) * mult // 10 ** len(frac) if frac else 0)
    return n if n < 2 ** 62 else None


def _host_mem_bytes():
    """The machine's memory (MemTotal) — on Linux, the machine the containers share; None where there is none."""
    try:
        text = MEMINFO.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r"^MemTotal:[ \t]+([0-9]+) kB$", text, re.M)
    n = int(m.group(1)) * 1024 if m else 0
    return n if 0 < n < 2 ** 62 else None


def ceiling_warnings(cat, order):
    """The warnings of a memory limit an .env sets too high, for every enabled app's own compose, in order:

    * an .env value (`${NAME:-default}` in the compose) that raises a service's limit above the memory the APP
      declares (app.json resources.memory) — the budget gates count the declared figure, compose takes the .env's;
    * an .env value that gives one service more than HOST_SHARE_PCT % of this machine's memory.

    Only what an .env sets: a figure written in the compose is the app's own, and G30 holds it to the machine's
    profile. A compose that cannot be read here is left to the stages that read it to say so, and a service
    named by anything but a string (which compose refuses) is not read."""
    total = _host_mem_bytes()
    out = []
    for aid in order:
        a = cat[aid]
        if not a.get("compose"):
            continue
        try:
            doc = read_yaml((a["_dir"] / a["compose"]).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        services = doc.get("services") if isinstance(doc, dict) else None
        if not isinstance(services, dict):
            continue
        declared = (a.get("resources") or {}).get("memory")
        cap = _mem_bytes(declared)
        for svc, body in services.items():
            if not isinstance(svc, str):
                continue
            lim = body
            for key in ("deploy", "resources", "limits", "memory"):
                lim = lim.get(key) if isinstance(lim, dict) else None
            ref = ENV_ONLY.fullmatch(lim) if isinstance(lim, str) else None
            setby, effective = None, lim
            if ref:
                val = _envfile_value(ref.group(1))
                if val is not None and (val != "" or ref.group(2) == "-"):
                    setby, effective = ref.group(1), val
                else:
                    effective = ref.group(3) or ""
            size = _mem_bytes(effective)
            if size is None or setby is None:
                continue
            if cap is not None and size > cap:
                out.append(f"warning: {aid}/{svc}: .env sets {setby}={effective}, above the {declared} the app "
                           f"declares (app.json resources.memory) — the budget gates count {declared}")
            if total and size * 100 > total * HOST_SHARE_PCT:
                tenths = total * 10 // 2 ** 30
                out.append(f"warning: {aid}/{svc}: a memory limit of {effective} ({setby} in .env) is "
                           f"{size * 100 // total}% of this machine's {tenths // 10}.{tenths % 10} GiB — more "
                           f"than {HOST_SHARE_PCT}% for one service")
    return out


def forever_warnings(cat, order):
    """The warnings of an .env value that an app DECLARES holds its resources for ever (app.json resources.forever,
    DGO-1848), every enabled app in order: `{"env": NAME, "starts_with": text, "why": words, "unless": NAME}` — said
    when this machine's .env sets NAME to a value that starts with that text, unless the .env sets `unless` to 1 (a
    machine that is there for that app). The Dell's .env kept a model loaded for ever and froze the machine for two
    hours; the app's own README advised it. Declared by the app, so no app is named here. A literal prefix, not a
    pattern: the Go twin reads it exactly alike. A declaration of another shape says nothing (validate refuses it)."""
    out = []
    for aid in order:
        for f in (cat[aid].get("resources") or {}).get("forever") or []:
            if not isinstance(f, dict) or not isinstance(f.get("env"), str) or not isinstance(f.get("starts_with"), str):
                continue
            val = _envfile_value(f["env"])
            if not val or not f["starts_with"] or not val.startswith(f["starts_with"]):
                continue
            unless = f.get("unless") if isinstance(f.get("unless"), str) else ""
            if unless and (_envfile_value(unless) or "").strip() == "1":
                continue
            why = f.get("why") if isinstance(f.get("why"), str) and f.get("why") else "it is held for ever"
            out.append(f"warning: {aid}: .env sets {f['env']}={val} — {why}"
                       + (f" (a machine that is there for it says so: {unless}=1)" if unless else ""))
    return out


def _service_names_by_text() -> set:
    """The service names the compiled set defines, read from the included files as TEXT (`^  name:` under
    `services:`), which is what compose itself keys on — fast enough for the `dc` path. The same files
    `_compiled_services()` reads: the includes AND the routing/connections overlays, which define services of
    their own (a9b42eda7 left the overlays out, and a service only they define was dropped — DGO-636's `2`).
    A name is text: callers ask it with `str(key)`, as a key PyYAML typed as a number is the same service."""
    import re as _re
    names, pat = set(), _re.compile(r"^  ([A-Za-z0-9][A-Za-z0-9._-]*):")
    compiled = GEN / "compose.yml"
    files = []
    try:
        doc = read_yaml(compiled.read_text(encoding="utf-8")) or {}
        for inc in doc.get("include") or []:
            files.append(REPO / (inc if isinstance(inc, str) else inc.get("path", "")))
    except Exception:
        return names
    files += [GEN / "routing.override.yml", GEN / "connections.override.yml"]
    for p in files:
        try:
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                m = pat.match(line)
                if m:
                    names.add(m.group(1))
        except OSError:
            continue
    return names


def _aliases_with_a_host(src):
    """The reverse plane's alias overlay, WITHOUT any service the compiled set does not define.

    The overlay puts a `<alias>.<office>` on the container that owns the tunnel (`dgo-net`, in
    dgo-extend's compose). When that app is switched OFF — measured 2026-12-06 on the HP,
    `dgo-extend: { enabled: false }` — nothing defines `dgo-net` and the overlay still names it, so
    compose refuses the WHOLE project: «service "dgo-net" has neither an image nor a build context»,
    and every `dc`/`dgo run`/`dgo update` in the office fails with it, whatever it was asked to do.
    The aliases are meaningless without their host anyway: they are dropped together, and the file
    written here is the one compose is given (the rendered overlay stays as serve.py wrote it)."""
    out = GEN / "remote.override.with-host.yml"
    try:
        doc = read_yaml(src.read_text(encoding="utf-8")) or {}
        # A service name is asked of the INCLUDED FILES AS TEXT — `^  <name>:` — not of a full YAML parse of every one
        # of them: `_compiled_services()` costs 4.2 s here and this runs on every `dc` call, which turned `./dgo status`
        # (six `dc` calls) into 4 m 29 s (measured 2026-12-07). A text scan of the same files is ~40 ms.
        have = _service_names_by_text()
        services = doc.get("services") or {}
        kept = {k: v for k, v in services.items() if str(k) in have}
        if len(kept) == len(services):
            return src
    except Exception:
        return src
    body = ("# GENERATED by reconcile.compose_files() from remote.override.yml — do not edit.\n"
            "# Dropped — the app that carries the tunnel is off, so these have no host: "
            + ", ".join(sorted(set(services) - set(kept))) + "\n"
            + yaml.safe_dump({"services": kept}, sort_keys=True, allow_unicode=True))
    try:
        write(out, body)
    except OSError:
        return src
    return out


def overlay_for_compiled(src):
    """An OVERLAYS file (scripts/lib.sh compose_args) WITHOUT any service the compiled set does not define → the path
    compose is given, relative to the checkout.

    Compose does not only merge an override: a service it names that no other file defines becomes a service of its
    own. platform/profiles/ci-images.yml names the image of EVERY app (images.yml fails when it does not), so an office
    running a few of them got a bare container with no env, volume or network for each other app — measured on the HP
    2026-12-18: `dc config --services` 83 without the overlay, 97 with it (android-emulator, meet-zoom, slack-desktop…;
    DGO-3520). The same join as _aliases_with_a_host: the dropped blocks are named in the copy's header, the file
    itself stays as written, and anything this cannot read hands compose the file unchanged.

    Only an overlay that SAYS so (`x-dgo-only-compiled: true`): another overlay exists to ADD services — the kolnoa
    build overlay's kolnoa-render and kolnoa-audio are defined nowhere else (the second reader). The copy is a PyYAML
    round trip (YAML 1.1: `no` becomes false), harmless for ci-images.yml's image strings."""
    p = pathlib.Path(src)
    p = p if p.is_absolute() else REPO / p
    try:
        doc = read_yaml(p.read_text(encoding="utf-8")) or {}
        if doc.get("x-dgo-only-compiled") is not True:
            return src
        services = doc.get("services") or {}
        have = _service_names_by_text()
        if not have:
            return src
        kept = {k: v for k, v in services.items() if str(k) in have}
        if len(kept) == len(services):
            return src
        # named by its whole path, so two overlays of one name never write one copy
        try:
            name = p.resolve().relative_to(REPO.resolve()).as_posix()
        except ValueError:
            name = p.resolve().as_posix().lstrip("/")
        out = GEN / "overlays" / name.replace("/", "__")
        body = ("# GENERATED by reconcile.py overlay from %s — do not edit.\n# Dropped — no compiled service: %s\n"
                % (src, ", ".join(sorted(str(k) for k in set(services) - set(kept))))
                + yaml.safe_dump(dict(doc, services=kept), sort_keys=False, allow_unicode=True))
        out.parent.mkdir(parents=True, exist_ok=True)
        write(out, body)
        return out.relative_to(REPO).as_posix()
    except Exception:
        return src


def _effective_cpu_budget():
    """The CPU overlay restricted to services the compiled set still declares.

    The overlay is rendered at bring-up (scripts/perf-profile-apply) from the apps' compose files,
    and an app's compose can change afterwards. 2026-09-30 16:33: the Plane session removed its
    `plane-mq` service; the overlay still carried `plane-mq: {deploy: …}`, and because compose
    merges this file LAST, a service with a `deploy` and no image made the WHOLE project invalid
    ("service plane-mq has neither an image nor a build context") — every dc command, for every
    session, until somebody re-rendered. The join between "what the profile budgeted" and "what
    exists now" belongs here, where the -f list is assembled: drop the blocks that name no service
    and hand compose the result, written beside the overlay. The rendered overlay itself stays as
    perf-profile-apply wrote it, so gate G65's header check keeps reading the real thing.
    """
    src = GEN / "cpu-budget.yml"
    out = GEN / "cpu-budget.effective.yml"
    try:
        overlay = read_yaml(src.read_text(encoding="utf-8")) or {}
        # …by the same cheap text scan the alias overlay uses: `_compiled_services()` (a full YAML parse of every
        # included file, 4.2 s) ran on EVERY `dc` call, and `./dgo status` makes six of them — 4 m 29 s, measured
        # 2026-12-07. The names compose keys on are the same either way.
        have = _service_names_by_text()
        services = overlay.get("services") or {}
        kept = {k: v for k, v in services.items() if str(k) in have}
        dropped = sorted(set(services) - set(kept))
    except Exception:
        return src                                  # unreadable: the overlay as rendered, as before
    if not dropped:
        return src
    body = ("# GENERATED by reconcile.compose_files() from cpu-budget.yml — do not edit.\n"
            "# Dropped — no such service in the compiled set any more: " + ", ".join(dropped) + "\n"
            + yaml.safe_dump({"services": kept}, sort_keys=True, allow_unicode=True))
    # write(): only on change — this runs on every dc call, and a rewrite each time would churn mtimes —
    # bytes against bytes, so a half-written file or one in another encoding is simply different, and is
    # written again as a missing one is. read_text raised UnicodeDecodeError there, past the OSError it
    # caught, and every dc call failed (DGO-629).
    try:
        write(out, body)
    except OSError:
        return src                                  # cannot write .generated: the overlay as rendered
    return out


def required_by(app_id, cat, state):
    """The ENABLED apps that cannot run without `app_id` — directly, or through a provider of theirs.

    Asked of the resolver itself: `resolve(roots=[one app])` is "that app and whatever it needs",
    so "required" here is exactly the rule that keeps an app's services compiled while its own line
    says disabled. A second reading of `use:` written for this question would be a second rule.
    """
    out = []
    for aid in sorted(enabled_ids(state, cat)):
        if aid == app_id or aid not in cat:
            continue
        order, _diags = resolve(cat, state, roots=[aid])
        if app_id in order:
            out.append(aid)
    return out


def compose_services(app, mounting=None):
    """The compose SERVICE names an app's own compose file declares (services: keys only) — all of
    them, or with `mounting` only the ones that mount something at that path in the container.

    Volumes and networks are top-level siblings of `services:` in the same file, so this parses
    the YAML rather than grepping — a grep for '^  name:' also returns `traefik-network` and
    `n8n_storage`, which are not startable services.
    """
    comp = app.get("compose")
    if not comp:
        return []                      # kind: blueprint/library — declares no containers
    p = app["_dir"] / comp
    try:
        doc = read_yaml(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        sys.exit(f"FATAL {p.relative_to(REPO)}: {e}")
    services = doc.get("services") or {}
    if mounting is None:
        return list(services.keys())
    return [name for name, svc in services.items()
            if any(mounting in str(v) for v in ((svc or {}).get("volumes") or []))]


def lane_services(cat, order, exclude=(), off=()):
    """Compose services for a resolved closure, in dependency order, minus an explicit trim.

    This exists so a CI lane stops hand-maintaining `SERVICES:`. A hand-written list is a SECOND
    source of truth for "what does this lane need", and it drifts the moment an app gains a
    service: indox has required the `drive` capability all along, but the workflow's hand-written
    list never gained `drive`, so the lane started without it and every suite died on the first
    drive call. Deriving inverts the failure mode — you can still trim deliberately (--exclude,
    which is reviewable in the diff), but you can no longer FORGET to add.

    An exclude naming a service that does not exist is reported on stderr rather than ignored.
    The whole point of --exclude is that a trim stays VISIBLE, and a silently-dropped entry is
    the opposite: a typo, or a service that has since been renamed or removed, leaves the lane
    quietly running something the author believed it had excluded. This is not fatal — a stale
    entry is harmless in itself, and failing the build over one would make removing a service a
    two-repo dance — but it must not be silent.

    `off`: the services of the parts this office does not run (parts_off_services, DGO-2542) — left out
    without a word, since the office's own state said so; they are still services that exist.
    """
    drop, out = set(exclude), []
    known = set()
    for aid in order:
        for s in compose_services(cat[aid]):
            known.add(s)
            if s not in drop and s not in off and s not in out:
                out.append(s)
    stale = sorted(drop - known)
    if stale:
        print(f"warning: --exclude names {len(stale)} service(s) that do not exist: "
              f"{', '.join(stale)}", file=sys.stderr)
    return out


# ── an app's PARTS (DGO-2542): what a new office does not run, and a running office keeps ─────────────────
# The owner's decision C (DGO-2520, context/private/notes/dgo-2520-decisions.md): a NEW office runs one n8n worker,
# not two; n8n on the platform's sql, not on a Postgres of its own; supabase without its Studio; no speech
# engine until Meet is on. An office that runs them keeps them. The platform's unit of «runs or not» is the
# app, and the state is the one thing that decides (G22), so each is a PART of its app: a named set of the
# app's OWN compose services, written in the state the way an app is (`n8n-worker-2: { enabled: false }`)
# and decided in this order:
#   1. on, when an app the plan runs uses a capability the part `serves` (Meet's speech brings apitools-asr);
#   2. on, when a store of the part holds data: its folder has an entry, or cannot be listed (a database's
#      folder is its server's own), or the app's data-move wait file names a service of the part (the store
#      still runs from its old volume) — n8n's own Postgres runs while data/n8n/db holds n8n's database,
#      whatever the state says, so no line and no `dgo apps disable` points n8n at an empty one;
#   3. off, when the office chose it off — a line with `state:` or `by:`, what `dgo apps disable` writes;
#   4. on, when the office's previous compile ran it by its own line: the app compiled there (resolved.json's
#      `migrated`), the part neither in parts.off nor in parts.served. A running office keeps what it runs
#      against the product default's `{ enabled: false }`, which reaches it when its state is made again from
#      that file (dgo-extend's converge does so on every run of an office whose state git does not track);
#   5. else as the state names it;
#   6. as the product default names it, when the state does not and the previous compile did not run it: an app added
#      to an office, or back after it was switched off as a whole, starts at its smallest, as on a new office (n8n:
#      one process, DGO-4038; its push hands over what the queue left); and on, when there is no previous compile to
#      ask — an office from before the part keeps what it ran.
# The product's state files name every part off, so a new office starts without them. A part is not an app: no
# folder, no manifest, no data and no hooks of its own. Its services stay in the app's compose file, where every
# gate keeps judging them; an app with a part off is compiled from a COPY of that file without the part's
# services (cut_services, written under .generated/parts/), and an app with every part on is included as it
# always was — so a running office's compiled files stay byte-identical. `dgo apps enable <part>` takes one
# back. The Go twin (platform/golib/compiler/parts.go) says all of this in the same words.
#: under GEN, named here and joined at each use (GEN is a test's to move): the copies of the apps compiled without a
#: part, the names an off part leaves to another app, the parts this office does not run, one id a line — what a
#: shell asks (scripts/lib.sh and scripts/n8n_db.py: where n8n's database is) — and the parts it runs only because
#: an app it runs uses what they serve (rule 1), which its next compile does not keep by rule 4
PARTS_DIR_NAME, PARTS_OVERLAY_NAME, PARTS_OFF_NAME = "parts", "parts.override.yml", "parts.off"
PARTS_SERVED_NAME = "parts.served"
_SERVICE_HEAD = re.compile(r"^  ([A-Za-z0-9._-]+):[ \t]*(#.*)?$")
_SERVICES_KEY = re.compile(r"^services:[ \t]*(#.*)?$")
_TOP_KEY = re.compile(r"^[^ \t#]")


def app_parts(a):
    """The parts an app declares, each a dict with a text `id` — anything else in the list is validate()'s to say."""
    parts = a.get("parts")
    return [p for p in parts if isinstance(p, dict) and isinstance(p.get("id"), str)] \
        if isinstance(parts, list) else []


def part_services(p):
    """The compose services a part names (its text entries)."""
    svcs = p.get("services")
    return [s for s in svcs if isinstance(s, str)] if isinstance(svcs, list) else []


def part_stores(p):
    """The stores a part names (its text entries): folders under the checkout, `data/<app>/<store>`."""
    stores = p.get("stores")
    return [s for s in stores if isinstance(s, str)] if isinstance(stores, list) else []


def previous_compile():
    """(apps, off, served): what the office's previous compile left in GEN, read before this one writes there — the
    apps it compiled with a compose file (resolved.json's `migrated`; None when there is no previous compile, or it
    cannot be read), the parts it did not run (parts.off) and those it ran only for what they serve (parts.served)."""
    try:
        doc = json.loads((GEN / "resolved.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = None
    mig = doc.get("migrated") if isinstance(doc, dict) else None
    apps = {a for a in mig if isinstance(a, str)} if isinstance(mig, list) else None

    def ids(name):
        try:
            return set((GEN / name).read_text(encoding="utf-8").split())
        except (OSError, ValueError):
            return set()
    return apps, ids(PARTS_OFF_NAME), ids(PARTS_SERVED_NAME)


def shrink_reason(raw):
    """The reason a person gave for a smaller office — `--allow-shrink "<why>"`, else DGO_ALLOW_SHRINK.

    Either one is enough, and a blank flag never masks a real reason in the environment: the caller that
    passes `--allow-shrink ""` said nothing, not "no shrink". None means nobody said it."""
    said = (raw or "").strip() or (os.environ.get(SHRINK_ENV) or "").strip()
    return said or None


def _previous_order():
    """The app order the previous generation compiled (resolved.json's `order`), or None.

    None is "no previous generation" — a first render — and it is never a reason to refuse anything."""
    try:
        doc = json.loads((GEN / "resolved.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    order = doc.get("order") if isinstance(doc, dict) else None
    if not isinstance(order, list):
        return None
    return [a for a in order if isinstance(a, str)]


def refuse_shrink(order, allow=None):
    """Stop a render that drops MORE THAN A THIRD of the previous generation's apps (DGO-3095).

    MEASURED, hp 2026-12-07 05:20Z: platform.state.yaml carried the product default's apps block while the
    checkout's git still held the office's own, and `render` compiled `23 app(s)` where the office runs 50 —
    without a word. The registry of agent-token readers compiled to `{}` from that set, the vault refused the
    group's relay its token, and the office lost a night. Nothing in that chain looked like a mistake: the
    state file kept its `remote:` block, so it read as one the compiler had merely refreshed.

    A render whose set collapses against the last one is never something a person meant. A deliberate trim is
    a person's decision and can be SAID (`--allow-shrink "<reason>"`, printed once, here); a silent one is
    that incident. The rule is the same one ensure_state() already holds for a missing state (never start an
    office that has compiled before from the product default) — widened to a state that exists and has lost
    most of its apps.

    More than a third, so 16 of 50 may leave and 17 may not. A first render (no resolved.json) is never
    refused, and neither is a generation that ordered nothing."""
    prev = _previous_order()
    if not prev:
        return
    have = set(order)
    dropped = [a for a in prev if a not in have]
    if len(dropped) * 3 <= len(prev):
        return
    if allow:
        print(f"  info  shrink allowed: {len(dropped)} of the {len(prev)} app(s) the last generation "
              f"compiled leave the set — {allow}")
        return
    sys.exit(
        f"SHRINK REFUSED — this render would drop {len(dropped)} of the {len(prev)} app(s) the last "
        f"generation compiled (more than a third):\n"
        + "\n".join(f"  - {a}" for a in dropped)
        + f"\nA render that loses most of the office's apps is never something a person meant — it is how "
          f"{STATE.name} was replaced by {DEFAULT_STATE.name}'s app set on 2026-12-07, and the office "
          f"compiled 23 apps where it runs 50.\n"
          f"If this office really is smaller, say so on purpose, with the reason:\n"
          f"  python3 platform/manager/reconcile.py render --allow-shrink \"<why>\"\n"
          f"  (or {SHRINK_ENV}=\"<why>\" for a caller with no argv of its own)\n"
          f"Nothing was written.")


def store_holds_data(rel):
    """Whether a store — a folder under the checkout — holds data: it has an entry, or it is there and cannot be listed.
    A database's folder is its server's own (mode 700, owned by the container's user), which a new, empty one is not;
    a folder that cannot be read for any other reason (an I/O error) is counted as holding data too: the part it
    keeps on is the safe side."""
    try:
        with os.scandir(REPO / rel) as entries:
            return next(entries, None) is not None
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True


def waits_on_volume(aid, services):
    """Whether the app's data-move wait file (platform/manager/datahome.py: data/.moves/wait/<app>.yml, a compose
    overlay) names one of these services — a store of theirs still runs from its old volume, not from its folder. A
    file that is there and cannot be read counts as naming them."""
    try:
        text = (REPO / "data" / ".moves" / "wait" / f"{aid}.yml").read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    names, in_services = set(), False
    for line in text.split("\n"):
        bare = line[:-1] if line.endswith("\r") else line
        if _TOP_KEY.match(bare):
            in_services = bool(_SERVICES_KEY.match(bare))
        elif in_services:
            m = _SERVICE_HEAD.match(bare)
            if m:
                names.add(m.group(1))
    return bool(names & set(services))


def _default_off():
    """The ids the product default switches off (platform.state.default.yaml), or none when it cannot be read."""
    try:
        doc = read_yaml(DEFAULT_STATE.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return set()
    apps = doc.get("apps") if isinstance(doc, dict) else None
    return {k for k, v in apps.items() if disposition(v) != "enabled"} if isinstance(apps, dict) else set()


def running_parts(cat, state, order):
    """(running, off, served): the parts of the apps in `order` that this office runs, those it does not, and those of
    the running ones it runs only because an app the plan runs uses what they serve — in the order of `order` and of
    each app's `parts`, by the rules in the block above."""
    named = state.get("apps") or {}
    used = {u.get("capability") for aid in order for u in uses_of(cat[aid])
            if u.get("strength", "requires") != "conflicts" and isinstance(u.get("capability"), str)}
    ran_apps, ran_off, ran_served = previous_compile()
    fresh_off = _default_off() if ran_apps is not None else set()
    running, off, served = [], [], []
    for aid in order:
        for p in app_parts(cat[aid]):
            pid = p["id"]
            serves = {s for s in (p.get("serves") or []) if isinstance(s, str)}
            stores = part_stores(p)
            holds = bool(stores) and (any(store_holds_data(s) for s in stores)
                                      or waits_on_volume(aid, part_services(p)))
            entry = named.get(pid) if pid in named else None
            chosen = pid in named and isinstance(entry, dict) and ("state" in entry or "by" in entry)
            said = disposition(entry) == "enabled" if pid in named else pid not in fresh_off
            ran = (ran_apps is not None and aid in ran_apps and pid not in ran_off and pid not in ran_served)
            own = said if (chosen or not ran) else True
            if own or holds:
                running.append(pid)
            elif serves & used:
                running.append(pid)
                served.append(pid)
            else:
                off.append(pid)
    return running, off, served


def parts_off_services(cat, order, off):
    """{app id: [service, …]}: of each app in `order`, the services of its parts that are off."""
    off = set(off)
    out = {}
    for aid in order:
        drop = [s for p in app_parts(cat[aid]) if p["id"] in off for s in part_services(p)]
        if drop:
            out[aid] = drop
    return out


def cut_services(text, drop):
    """(text, cut): a compose file's TEXT without the blocks of the services named in `drop`, and the names it cut.

    A cut, not a YAML round trip: what is kept keeps every byte, comments too, and the Go twin cuts the same
    bytes. A service's block is its header — two spaces, the name, a colon, and nothing after it but a comment —
    and every line after it up to the next such header or the next top-level key; a comment or a blank line
    belongs to the block it stands in. A service written any other way is not cut, and the caller refuses."""
    ends = text.endswith("\n")
    lines = text.split("\n")
    if ends:
        lines = lines[:-1]
    kept, cut, in_services, skipping = [], [], False, False
    for line in lines:
        bare = line[:-1] if line.endswith("\r") else line
        if _TOP_KEY.match(bare):
            in_services, skipping = bool(_SERVICES_KEY.match(bare)), False
        elif in_services:
            m = _SERVICE_HEAD.match(bare)
            if m:
                skipping = m.group(1) in drop
                if skipping:
                    cut.append(m.group(1))
        if not skipping:
            kept.append(line)
    return "\n".join(kept) + ("\n" if ends and kept else ""), cut


def _service_refs(svc):
    """The services one compose service needs to exist: its depends_on, and `network_mode: service:<x>`."""
    if not isinstance(svc, dict):
        return []
    deps = svc.get("depends_on") or []
    names = [d for d in deps if isinstance(d, str)] if isinstance(deps, (list, dict)) else []
    mode = svc.get("network_mode")
    if isinstance(mode, str) and mode.startswith("service:"):
        names.append(mode[len("service:"):])
    return names


def parts_compose(app, drop):
    """(text, errors): an app's compose file without the services in `drop` — checked: every one of them cut,
    and nothing kept that needs one of them."""
    aid, rel = app["id"], (app["_dir"] / app["compose"]).relative_to(REPO).as_posix()
    text, cut = cut_services((app["_dir"] / app["compose"]).read_text(encoding="utf-8"), set(drop))
    errs = []
    missed = [s for s in drop if s not in cut]
    if missed:
        errs.append(f"{aid}: a part's service is not a block of its own in {rel} (`  <name>:` on a line of its "
                    f"own under services:) — cannot leave out: {', '.join(missed)}")
    try:
        doc = read_yaml(text) or {}
    except yaml.YAMLError as e:
        return text, errs + [f"{aid}: {rel} without {', '.join(drop)} is not YAML: {e}"]
    svcs = doc.get("services") if isinstance(doc, dict) else None
    # every service not named is still there: a block written another way after a cut one went with it
    lost = [s for s in compose_services(app) if s not in drop and not (isinstance(svcs, dict) and s in svcs)]
    if lost:
        errs.append(f"{aid}: leaving out {', '.join(drop)} would take {', '.join(lost)} with it — write each service "
                    f"of {rel} as a block of its own (`  <name>:` on a line of its own)")
    for name, svc in (svcs.items() if isinstance(svcs, dict) else []):
        for need in _service_refs(svc):
            if need in drop:
                errs.append(f"{aid}: {name} needs {need}, which a part this office does not run — "
                            f"switch the part on, or let {name} do without it")
    return text, errs


def without_off_parts(cat, offmap):
    """The catalog a render reads: an app with a part off loses the routes of that part's services, so no
    router, tile or sign-in names a container this office does not run (supabase's Studio), and carries the
    services it does not run as `_parts_off`, so no overlay gives one of them a volume or a variable (INDOX's
    demo documents are mounted into `n8n:n8n-worker-2`): a service an overlay names and no compose file
    defines stops the whole project ("has neither an image nor a build context")."""
    if not offmap:
        return cat
    view = dict(cat)
    for aid, drop in offmap.items():
        routes = cat[aid].get("routing")
        view[aid] = {**cat[aid], "_parts_off": list(drop)}
        if isinstance(routes, list):
            view[aid]["routing"] = [r for r in routes if not (isinstance(r, dict) and r.get("service") in drop)]
    return view


def _endpoint_host(endpoint):
    """`postgres://supabase-db:5432` → `supabase-db` (any scheme); "" when it names no host."""
    m = re.match(r"^[a-z][a-z0-9+.-]*://([a-z0-9][a-z0-9.-]*)", str(endpoint or "").strip().lower())
    return m.group(1) if m else ""


def _edge_labels(svc):
    """{label: value} of a compose service's own traefik routes (`traefik.http.*`), written as a list or a map."""
    labels = svc.get("labels") if isinstance(svc, dict) else None
    pairs = [x.partition("=")[::2] for x in labels if isinstance(x, str)] if isinstance(labels, list) \
        else [(k, v) for k, v in labels.items() if isinstance(k, str) and isinstance(v, str)] if isinstance(labels, dict) else []
    return {k: v for k, v in pairs if k.startswith("traefik.http.")}


def parts_overlay(cat, order, off):
    """(text, errors): the names an off part leaves to another service — its `when_off.alias` (another app's) and its
    `when_off.answers` (the app's own).

    n8n's own Postgres is a part; where it is off, n8n's database is on the office's sql provider, and the name
    `n8n-postgres` is answered there: n8n itself, its workflows' Postgres credentials, INDOX's pipeline and
    apitools all reach n8n's database by that name, and keep reaching it. One overlay, written only when such a
    part is off, so every other office keeps a byte-identical -f list.

    `answers` (DGO-4038): n8n's queue — its webhook receiver, its worker and the worker's runner — is a part. Where it
    is off, n8n itself does their work: the kept service takes the env that says so (EXECUTIONS_MODE=regular), the
    receiver's name, which INDOX, Meet and mail call, and the receiver's own routes, so a webhook from outside is
    answered at the same address."""
    off = set(off)
    svcs, own, errs = {}, {}, []
    for aid in order:
        for p in app_parts(cat[aid]):
            when = p.get("when_off") if isinstance(p.get("when_off"), dict) else {}
            alias, ans = when.get("alias"), when.get("answers")
            if p["id"] in off and isinstance(ans, dict):
                doc = read_yaml((cat[aid]["_dir"] / cat[aid]["compose"]).read_text(encoding="utf-8")) or {}
                gone = (doc.get("services") or {}).get(ans["for"])
                add = own.setdefault(ans["service"], {"environment": {}, "labels": {}})
                add["environment"].update(ans.get("env") or {})
                add["labels"].update(_edge_labels(gone))
                svcs.setdefault(ans["service"], set()).add(ans["for"])
            if p["id"] not in off or not isinstance(alias, dict):
                continue
            host, cap = alias.get("host"), alias.get("capability")
            provs = [x for x in order for c in (cat[x].get("capabilities") or [])
                     if isinstance(c, dict) and c.get("name") == cap]
            if len(provs) != 1:
                errs.append(f"{aid}: part {p['id']} is off and its name {host!r} goes to the provider of "
                            f"'{cap}' — this office runs {len(provs)} ({', '.join(provs) or 'none'})")
                continue
            prov = cat[provs[0]]
            endpoint = next((c.get("endpoint") for c in prov.get("capabilities") or []
                             if isinstance(c, dict) and c.get("name") == cap), "")
            want = _endpoint_host(endpoint)
            doc = {}
            if prov.get("compose"):
                doc = read_yaml((prov["_dir"] / prov["compose"]).read_text(encoding="utf-8")) or {}
            found = None
            for name, svc in sorted(((doc.get("services") or {}) if isinstance(doc, dict) else {}).items()):
                svc = svc if isinstance(svc, dict) else {}
                net = (svc.get("networks") or {}) if isinstance(svc.get("networks"), dict) else {}
                shared = net.get("traefik-network") if isinstance(net.get("traefik-network"), dict) else {}
                aliases = shared.get("aliases")
                have = [x for x in aliases if isinstance(x, str)] if isinstance(aliases, list) else []
                if want and (name == want or svc.get("hostname") == want or want in have):
                    found = (name, have)
                    break
            if found is None:
                errs.append(f"{aid}: part {p['id']} is off and its name {host!r} goes to {provs[0]}, whose "
                            f"compose has no service answering '{want or endpoint}' on traefik-network")
                continue
            name, have = found
            names = svcs.setdefault(name, set(have))
            names.add(host)
    if errs or not svcs:
        return "", errs
    body = yaml.safe_dump({"services": {n: {"networks": {"traefik-network": {"aliases": sorted(a)}},
                                            **{k: v for k, v in own.get(n, {}).items() if v}}
                                        for n, a in svcs.items()}},
                          sort_keys=True, allow_unicode=True, default_flow_style=False)
    return ("# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.\n"
            "# What a part this office does not run leaves to another service (app.json parts[].when_off): `alias`, the name\n"
            "# another app's provider answers (DGO-2542); `answers`, the work the app's own service does instead (DGO-4038).\n"
            + body), []


# ── routing -> traefik/homepage labels ────────────────────────────────────────
def base_url_env(app_id):
    """machine -> MACHINE_BASE_URL ; any-concurrency -> ANY_CONCURRENCY_BASE_URL."""
    return app_id.upper().replace("-", "_") + "_BASE_URL"


def en_name(v, fallback):
    """A manifest's `title` is `{he, en}`; a layer-3 `sso.display_name` is one string. One name out."""
    if isinstance(v, dict):
        return v.get("en") or v.get("he") or fallback
    return v or fallback


def console_framed_host(cat, host):
    """`<host>.<console host>` — the address the shell DERIVES for an app it frames on its own host.

    The console's `externalUrl()` builds `<host>.<location.hostname>`, and that nesting is a
    `.localhost` rule: on an unregistered TLD the site is the LAST TWO LABELS, so `plane.localhost`
    is a different site from `console.localhost` and only `plane.console.localhost` is same-site with
    the console's session cookie. The console's own host is read from its manifest and the domain
    from this machine's `CONSOLE_BASE_URL` — the same value the console's own routers are rendered
    from, so the frame and the console stand or fall together.
    """
    routes = (cat.get("console") or {}).get("routing") or []
    console_host = (routes[0].get("host") if routes else "") or "console"
    origin = (_envfile_value("CONSOLE_BASE_URL") or "").split("//", 1)[-1].split("/", 1)[0]
    if not origin:
        origin = f"{console_host}.{_envfile_value('DEPLOYMENT_DOMAIN') or 'localhost'}"
    return f"{host}.{origin.split(':', 1)[0]}"


def _console_port() -> str:
    """The port a browser on the HOST reaches this office's edge on, or "" when it is the scheme's own.

    Read from `CONSOLE_BASE_URL`, and asked in one place because two renders must agree on it: the
    host a remote app's provider is registered under (`serve.sso_hosts`) and the `Origin` its router
    recognises as that app's own page (`serve.render`).
    """
    tail = (_envfile_value("CONSOLE_BASE_URL") or "").split("//")[-1]
    return tail.rsplit(":", 1)[1] if ":" in tail else ""


def _own_route_hosts(app_id, r):
    """The hosts one routing entry's own routers already match on THIS machine.

    traefik strips the request's port before comparing, so `<APP>_BASE_URL=plane.localhost:8080`
    matches `Host(plane.localhost)`; the `-local` twin always matches `<host>.localhost`.
    """
    val = (_envfile_value(r.get("url_env") or base_url_env(app_id)) or "").strip()
    hosts = {f"{r.get('host') or app_id}.localhost"}
    if val:
        hosts.add(val.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0])
    return hosts


def external_modules(cat, order):
    """[(app_id, routing entry, module)] for every app the shell FRAMES on its own host."""
    out = []
    for aid in order:
        for r in (cat[aid].get("routing") or []):
            m = r.get("module") or {}
            if m.get("external") and r.get("host"):
                out.append((aid, r, m))
    return out


def framed_sso_entries(cat, order):
    """Identity records for the host the shell frames an `external` app on — `(aid, sso block, host)`.

    A framed app has exactly ONE address, the one `externalUrl()` derives, and a host the outpost was
    never registered with answers 404 while the router looks healthy — measured 2026-09-30, the frame
    came up empty and nothing in the access log said why.

    Only the `.localhost` engine needs this. On a real domain every app already sits BESIDE the
    console (`plane.<domain>` / `console.<domain>`) — that IS one site — so the app's own `<BASE_URL>`
    is the framed address verbatim, and the provider emitted for its declared host already covers it.

    Two forms on `.localhost`, because the browser's own origin decides which one it derives:
      * `<host>.<console host>`          — a browser that reaches this edge PORT-LESS, which is the
        office browser: browser42's `localhost-forward.py` serves loopback :80 and nothing else;
      * the same host WITH the console's port — a browser on the host, where the edge is on :8080.
    The ported form is emitted only when the app's own `<BASE_URL>` does not already resolve to that
    host, because one host with two proxy providers leaves the outpost unable to pick between them.
    """
    if (_envfile_value("DEPLOYMENT_DOMAIN") or "localhost") != "localhost":
        return []
    console_origin = (_envfile_value("CONSOLE_BASE_URL") or "")
    port = console_origin.split("//")[-1].rsplit(":", 1)[1] if ":" in console_origin.split("//")[-1] else ""
    out = []
    for aid, r, m in external_modules(cat, order):
        if r.get("auth", "sso") != "sso":
            continue
        s = dict(r.get("sso") or {})
        slug = s.get("slug") or aid
        name = s.get("display_name") or en_name(cat[aid].get("title"), aid)
        framed = console_framed_host(cat, r["host"])
        # THE NAME IS THE PROVIDER'S IDENTITY, so a framed host needs a name of its own. The renderer
        # writes `<display_name> Provider` into `identifiers.name`, and authentik resolves an entry by
        # that name: two entries sharing it collapse into ONE provider row, and the second application
        # is then refused ("Application with this provider already exists") because a proxy provider
        # belongs to exactly one application. `ak apply_blueprint` fails, and bootstrap.sh treats that
        # as fatal (`|| exit 1`) — so the sentinel container crash-looped (measured 2026-10-05 on the
        # MacBook office: 262 restarts), never minted the probe token /tmp/outpost-token, and every
        # `dgo run` then read "the host list cannot be determined" as "the outpost is stale",
        # restarted authentik-server, waited four minutes and printed "EVERY gated surface is down"
        # over a working SSO. The local twin is disambiguated the same way, at the point it is
        # rendered (`display_name + " Local"`); this is that rule for the frame.
        if port:
            own = external_origin(aid, r, m) or ""
            if own.split("//", 1)[-1].split(":", 1)[0] != framed:
                out.append((aid, {"slug": f"{slug}-frame-port", "display_name": f"{name} Frame Port",
                                  "host_expr": frame_host_expr(f"{framed}:{port}")}, framed))
        out.append((aid, {"slug": f"{slug}-frame", "display_name": f"{name} Frame",
                          "host_expr": frame_host_expr(framed)}, framed))
    return out


def framed_hosts(cat, order):
    """{app id: the host the shell frames it on} — framed_sso_entries(), asked per app."""
    return {aid: host for aid, _sso, host in framed_sso_entries(cat, order)}


def frame_host_expr(host):
    """The `external_host` a framed host's provider carries — a literal, not an `!Env` lookup.

    No variable in this office's `.env` carries the framed host on a machine that does not already
    name it, and inventing one would put the host in two places. The scheme still follows
    AUTH_PROTOCOL, so the same blueprint is right on an http laptop and on an https office.
    """
    return f'!Format ["%s://%s", !Env [AUTH_PROTOCOL, http], "{host}"]'


def server_office():
    """Is this a SERVER office — a public name AND a certificate to answer it with? (DGO-1595)

    The redirect that takes port 80 out of service and the HSTS that pins https are for an office a
    person reaches by name from the internet. A laptop office is `DEPLOYMENT_DOMAIN=localhost`: no
    certificate can be issued for `<app>.localhost`, `scripts/lib.sh export_cert_resolver` empties the
    resolver there on purpose, and port 80 IS the office — redirecting it would take the whole office
    down. So the test is the domain, and then the resolver if this machine states one: `.env` naming
    `TRAEFIK_CERTRESOLVER=` (present and empty) is the deliberate "no ACME here", while an ABSENT line
    leaves compose's own `myresolver` default in force (`_envfile_value` tells those two apart).

    Read once per process: every caller asks the same two keys of the same file.
    """
    global _SERVER_OFFICE
    if _SERVER_OFFICE is None:
        domain = (_envfile_value("DEPLOYMENT_DOMAIN") or "localhost").strip()
        resolver = _envfile_value("TRAEFIK_CERTRESOLVER")
        _SERVER_OFFICE = ("." in domain) and resolver != ""
    return _SERVER_OFFICE


_SERVER_OFFICE = None

_DOMAIN_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def former_domains(say=True):
    """The names this office HAD (`DGO_FORMER_DOMAINS`, comma-separated) — what zz-https.yaml sends on (DGO-2013).

    Only real domain names, never `localhost`, never the office's CURRENT name and never a name the current one
    sits under: the routers match every host under a former name, so `example.com` as the former name of
    `bina.example.com` would catch the office's own hosts too, and a host of the current name is redirected to
    itself — a loop (the second reader's probe: `drive.bina.example.com` → `https://drive.bina.example.com/`).
    A value that is not a name is said and left out, so one typo never takes the others with it — said once per
    render: a second reader of the list (own_name_hosts) passes `say=False`."""
    current = (_envfile_value("DEPLOYMENT_DOMAIN") or "").strip().lower().strip(".")
    out = []
    for part in (_envfile_value("DGO_FORMER_DOMAINS") or "").split(","):
        d = part.strip().lower().strip(".")
        if not d or d in out:
            continue
        if d == current or current.endswith("." + d) or not _DOMAIN_NAME.match(d) or d.endswith(".localhost"):
            if say:
                print(f"  [https] DGO_FORMER_DOMAINS: '{d}' is not a former name of this office — left out",
                      file=sys.stderr)    # the Go twin prints the same bytes (TestRenderMatchesPython reads stderr)
            continue
        out.append(d)
    return out


_HOST_KEY = re.compile(r"^[A-Z0-9_]+_BASE_URL$")


def former_kept_hosts(former):
    """The hosts this office still DECLARES under a former name (DGO-2013): each `*_BASE_URL` key — the name an app's
    router is rendered from (base_url_env) — whose value is a host there. That router still serves it at the old
    name, because the new name's certificate could not be issued yet (Let's Encrypt's 50 a week per registered
    domain, spent on vps1 on 2026-11-21) or on purpose, so the https fallback must leave it alone: an app's router
    may sit at priority 1, below the fallback's 2, and on vps1 drive's UI did — its old host was sent on to a name
    with no certificate. Only `*_BASE_URL`: a `*_URL` or `*_HOST` naming an old host routes nothing by itself, and
    keeping it out of the fallback would turn that host's 308 into a 404 (the second reader). Sorted, lower case,
    each once."""
    if not former or not ENVFILE.is_file():
        return []
    out = set()
    for ln in ENVFILE.read_text(encoding="utf-8", errors="replace").split("\n"):
        kv = _env_assign(ln[:-1] if ln.endswith("\r") else ln)
        if not kv or not _HOST_KEY.match(kv[0]):
            continue
        host = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", (_envfile_value(kv[0]) or "").strip())
        host = host.split("/", 1)[0].split(":", 1)[0].strip().lower().rstrip(".")
        if _DOMAIN_NAME.match(host) and any(host == d or host.endswith("." + d) for d in former):
            out.add(host)
    return sorted(out)


def port80_redirect(order):
    """Does this office answer port 80 with the 308 (DGO-1595)? A server office, the answering app in the compiled
    set, and the owner has not closed it (`HTTPS_REDIRECT=off`)."""
    return server_office() and "https-redirect" in order \
        and (_envfile_value("HTTPS_REDIRECT") or "").strip().lower() != "off"


# Names under these are nobody's on the internet (RFC 6761, RFC 8375, ICANN's `.internal`): no certificate is
# issued for one, so a 308 there would send the caller to an https nobody can answer.
_PRIVATE_SUFFIXES = ("localhost", "local", "internal", "invalid", "test", "example", "home.arpa")


def own_name_hosts(cat, order):
    """The hosts an enabled app publishes on a name of ITS OWN — outside the office's DEPLOYMENT_DOMAIN and its
    former names — which port 80 sends to https like the office's own (DGO-3211).

    WHAT WAS WRONG. `dgo-port80` names the office's domain, so an app published on a domain of its own kept the
    plain-http router every app gets, and nothing redirected it: measured 2026-12-10 on vps1, `http://knesset.cloud/`
    and `http://www.knesset.cloud/` answered 200 with the whole site in cleartext while `http://console.<domain>/`
    answered 308 (and the examplex office's `http://app.examplex.co.il/` 200 too). The owner's phone showed «Connection is
    not secure».

    Read from the routing entries the compiler writes routers for (not `emit_labels: false`), with the value each
    one's `Host()` is rendered from on this machine (`url_env`, else `<APP>_BASE_URL`), as routing_labels() reads
    it. An entry with no value routes `<host>.<domain>`, and a `publish: domain` entry is published only under the
    office's name: `dgo-port80` covers both. Only real names: never an address, never one under a private suffix.
    Exact hosts, sorted, each once: zz-https.yaml names them in a rule, and https-redirect's belt answers them."""
    office = (_envfile_value("DEPLOYMENT_DOMAIN") or "").strip().lower().strip(".")
    covered = ([office] if office else []) + former_domains(say=False) + list(_PRIVATE_SUFFIXES)
    out = set()
    for aid in order:
        for r in ((cat.get(aid) or {}).get("routing") or []):
            if not r.get("emit_labels", True) or r.get("publish") == "domain":
                continue
            host = (_envfile_value(r.get("url_env") or base_url_env(aid)) or "").strip().lower()
            host = host.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
            if not _DOMAIN_NAME.match(host) or host.rsplit(".", 1)[-1].isdigit():
                continue                    # not a name, or an address
            if any(host == d or host.endswith("." + d) for d in covered):
                continue
            out.add(host)
    return sorted(out)


def sso_middleware(admins=False):
    """The office's sign-in in front of a signed-in route: `authentik@file`, or — for an app whose app.json says
    `people: admins` — `authentik-admins@file`, which also refuses a signed-in person who is not an admin
    (forward-auth's /auth/traefik/admins, DGO-1755). Both live in traefik's FILE provider
    (platform-base/traefik/config/authentik-forwardauth.yaml), so a router never names one that does not exist."""
    return "authentik-admins@file" if admins else "authentik@file"


def app_admins(manifest):
    """Is the app one the office's admins alone open (`people: admins`, DGO-1755)?"""
    return (manifest or {}).get("people") == "admins"


def module_url(aid, r, module):
    """Where the console's door reaches an embedded app: what its tile declares, or the service and the port of the
    same route. A tile was written without either and its door was not, so the app stood on the desk and answered
    `unknown_app` (DGO-4480: «מוצרים», «חיפוש»); 75 of the 78 that declare one declare exactly this."""
    if module.get("url"):
        return module["url"]
    return f"http://{r.get('service') or aid}:{r['port']}" if r.get("port") else None


def app_base(module, manifest):
    """One entry of console.app_bases.json: where the console's door at /a/<alias>/ sends a request, and — for an
    admins' app — `people: admins`, which the door refuses to a signed-in person who is not an admin (DGO-1755)."""
    out = {"env": module.get("url_env"), "default": module["url"]}
    if app_admins(manifest):
        out["people"] = "admins"
    return out


def routing_labels(app_id, r, framed="", admins=False):
    """Emit the exact label set the platform's edge convention requires.

    Three routers per host (Runtipi's 'declare intent, platform emits labels'):
      <name>-local  : Host(<host>.localhost) on :web        — the dev/local entrypoint
      <name>-http   : Host(${<APP>_BASE_URL}) on :web
      <name>-https  : same host on :websecure + TLS via myresolver
    auth:sso attaches the authentik forwardAuth middleware to the browser-facing routers
    (local + http + https), matching the established convention.

    …and an entry may carry chain members of its own, because a sign-in on the front door is not
    always the whole chain:

      `middlewares`   names of middlewares the APP defines on its own service's labels — so they are
                      `<name>@docker` to one of these routers, and a router that dropped them drops
                      the app's own edge behaviour: n8n's `n8n-embed` drops `X-Frame-Options` and
                      sets `frame-ancestors` so the console may frame the editor. Attached AFTER
                      the platform's sign-in: the sign-in is the gate, an app's header rewriting is
                      not.
      `sub_routes`    a PATH on this host, or on the host the shell frames this app at, that needs a
                      chain of its own — `{"name": "push", "path": "/rest/push", "priority": 200,
                      "on": "host"|"framed", "middlewares": […]}`. n8n refuses an EventSource whose
                      Origin is not the host it was forwarded for, so /rest/push carries a
                      middleware that rewrites Origin and X-Forwarded-Host — and that middleware
                      must NOT apply to every request of the app. That is why this is a path-scoped
                      router and not a second entry on the same host.

    …and two fields about PUBLICATION, for a host that carries an API rather than a screen (DGO-1557):

      `https_only: true`   no `-http` router at all. A browser gets the URL the app hands it
                           (`STORAGE_PUBLIC_URL`), and on a server office the edge's own port-80
                           answer is a 308 (DGO-1595) — so a plain-http twin is one more way in that
                           nobody needs. The `-local` twin stays: it is the machine's own name.
      `publish: "domain"`  the public routers exist only where THIS office has a public name. The
                           host variable decides (`url_env`, else `<APP>_BASE_URL`): the value must be
                           UNDER the office's own `DEPLOYMENT_DOMAIN` — `supabase.<domain>` is
                           published, and `supabase.localhost` (what an office that publishes nothing
                           declares, as Exampleu does), `supabase.internal`, a bare address or a name
                           with a trailing dot is not. A dotted name that belongs to nobody is not a
                           public name, and a certresolver on one is an ACME loop (DGO-901) — the
                           identity of the office is the only honest test of "may be published".
    """
    svc = r.get("service") or app_id
    name = r.get("name") or app_id            # traefik router/service base name
    # The traefik SERVICE this entry's routers go to: its own name when the entry declares one, so one
    # container may publish two ports (bina-ds: the harness on 3080, עזריה's screen on 3081 — EXU-64).
    # An entry with no name, or whose name is its compose service (git's forge, meet-start), renders
    # exactly as before.
    lb = r.get("name") or svc
    host, port = r["host"], r["port"]
    # Fall back to <host>.<DEPLOYMENT_DOMAIN> when <APP>_BASE_URL is unset, so a NEW app routes
    # without also needing a matching line in .env.ex. An explicit var still wins, so every app
    # that already has one renders byte-identically. Without the fallback an unset var rendered
    # Host() empty, which traefik treats as malformed and drops the WHOLE container's routers —
    # the app 404s even though its -local rule is correct.
    # `url_env` is per-ROUTING-ENTRY, because one app may publish more than one host (git publishes
    # its own panel AND the local forge's UI). Falling back to the app-level <APP>_BASE_URL keeps
    # every single-host app byte-identical: this is an addition to the convention, not a change of it.
    env = traefik_host(r.get("url_env") or base_url_env(app_id), host + ".${DEPLOYMENT_DOMAIN:-localhost}")
    auth = r.get("auth", "sso")
    # `basic` is in the schema's enum but no basic-auth middleware exists anywhere in this platform,
    # so it fell through the `auth == "sso"` test below and published an app with NO authentication.
    # A gap between what the schema permits and what the emitter implements must fail loudly here,
    # not resolve to "open" — that is the same failure mode as an unvalidated typo, just spelled
    # legally. Implement the middleware or drop it from the enum; do not let it compile.
    if auth not in ("sso", "none"):
        raise SystemExit(
            f"{app_id}: routing auth '{auth}' is declared in the schema but not implemented by the "
            f"label emitter — it would publish an UNAUTHENTICATED route. Use 'sso' or 'none'.")
    https_only = bool(r.get("https_only"))
    publish = r.get("publish") or "always"
    if publish not in ("always", "domain"):
        raise SystemExit(f"{app_id}: routing publish '{publish}' is not one of 'always' | 'domain'.")
    published = True
    if publish == "domain":
        hostval = (_envfile_value(r.get("url_env") or base_url_env(app_id)) or "").strip()
        hostval = hostval.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
        office = (_envfile_value("DEPLOYMENT_DOMAIN") or "localhost").strip().lower()
        # UNDER THE OFFICE'S OWN NAME, and only that: a dotted name that is not this office's
        # (`supabase.internal`, a staging name, a bare address) is not a public name, and a
        # certresolver on it is an ACME order no authority can issue (DGO-901).
        published = (hostval == office or hostval.endswith("." + office)) \
            and office not in ("", "localhost") and not hostval.endswith(".")
        if published:
            try:
                import ipaddress
                ipaddress.ip_address(hostval.split(":")[0])
                published = False           # an address is never a name to publish
            except ValueError:
                pass
    L = ["traefik.enable=true"]

    def chain(extra):
        """The middleware chain one of this entry's routers carries: the office's sign-in first,
        then the app's own — `<name>@docker`, because those middlewares are defined on this app's
        own service labels, and a bare name on a docker-provider router would resolve to the FILE
        provider's and not exist. The provider is appended here and NOWHERE declared, so a name in
        a manifest is always a middleware the app itself must define — which is what gate G21
        checks, and why a name carrying its own provider is not accepted."""
        out = [sso_middleware(admins)] if auth == "sso" else []
        for m in extra:
            if "@" in m:
                raise SystemExit(
                    f"{app_id}: routing middleware '{m}' carries its own provider; a declared "
                    f"middleware is one YOUR compose defines on your own service's labels "
                    f"(emitted `<name>@docker`). Name it without the provider.")
            out.append(m + "@docker")
        return out

    own_mw = list(r.get("middlewares") or [])

    def router(suffix, rule, entry, tls=False, mw=True, extra=None):
        p = f"traefik.http.routers.{name}-{suffix}"
        L.append(f"{p}.rule={rule}")
        L.append(f"{p}.entrypoints={entry}")
        if tls:
            L.append(f"{p}.tls=true")
            # the resolver is the OFFICE's: Let's Encrypt where the domain is public, none on a
            # `.localhost` office (scripts/lib.sh derives TRAEFIK_CERTRESOLVER="" there — no authority
            # issues for `<app>.localhost`, and the edge asked again on every reload: DGO-901)
            L.append(f"{p}.tls.certresolver=${{TRAEFIK_CERTRESOLVER-myresolver}}")
        L.append(f"{p}.service={lb}")
        mids = chain(own_mw if extra is None else extra) if mw else []
        if tls and server_office():
            # Every certificate served by this edge also PINS https for its host (DGO-1595), declared
            # once per router here rather than in a static-entrypoint list: an entrypoint middleware
            # is static config, and a static file that only repeats one entrypoint field was measured
            # to fight the flags instead of merging with them (traefik v3.3: a partial entrypoint in
            # `--configFile` plus `--entrypoints.websecure.address` in the command started the edge
            # with a random listener port). `hsts` is defined in the generated file, so the name always
            # resolves — a router whose middleware does not exist is dropped whole.
            # FIRST in the chain: a middleware that answers by itself (the sign-in's 302, a redirect)
            # ends the chain there, so an hsts after it never ran and a signed-out visitor was never
            # pinned (measured on vps1 2026-11-17: console and n8n 302 without the header).
            mids = ["hsts@file"] + mids
        if mids:
            # authentik@file, NOT a bare `authentik`. The middleware is defined in traefik's FILE
            # provider (platform-base/traefik/config/authentik-forwardauth.yaml), and a bare name on
            # a docker-provider router resolves to `authentik@docker` — which is exactly the bug:
            # label-defined middlewares only exist while authentik-server is in traefik's snapshot,
            # and traefik DISCARDS any router whose middleware it cannot resolve. Every SSO-gated
            # host then serves a bare 404 while the stack reports healthy.
            L.append(f"{p}.middlewares={','.join(mids)}")

    # A `.localhost` twin is the LAPTOP's door (that is the only door there). On a server office an
    # https_only host does not keep one: it is plain HTTP on port 80, no middleware, and a spoofed
    # `Host:` header reaches it from the internet (measured by the second reader, 2026-11-09 — the
    # same posture the old hand-written `supabase-local` router had). An API whose callers are the
    # office network and browsers-with-a-public-name needs neither.
    if not (https_only and server_office()):
        router("local", f"Host(`{host}.localhost`)", "web")
    if published and not https_only:
        # SECURITY: the -http router historically carried no auth middleware, on the assumption that
        # ${APP}_BASE_URL is a public domain distinct from <host>.localhost. On a *.localhost
        # deployment (DEPLOYMENT_DOMAIN=localhost) it resolves to the SAME host as -local, and traefik
        # may serve the UNPROTECTED one — silently bypassing SSO. Auth must never depend on which of
        # two identical rules traefik happens to pick, so the plain-http router is gated too.
        router("http", f"Host(`{env}`)", "web")
    if published:
        router("https", f"Host(`{env}`)", "websecure", tls=True)
    # The host the shell FRAMES this app at (`module.external`) is a host of its own — the nested one
    # on a `.localhost` edge — and a framed host that no router matches is a 404 nobody can explain.
    # Emitted only when this app's own host variable does not already route it (a laptop `.env` that
    # names the nested host itself), so one host never gets two identical rules.
    framed_routed = bool(framed) and framed not in _own_route_hosts(app_id, r)
    if framed_routed:
        router("frame", f"Host(`{framed}`)", "web")

    # Path-scoped sub-routers (see the docstring): a longer rule already outranks the plain one in
    # traefik, and `priority` says it out loud so a new twin cannot quietly change the answer.
    for sub in (r.get("sub_routes") or []):
        for field in ("name", "path"):
            if not sub.get(field):
                # A KeyError here would be a traceback with no sentence in it; a manifest is read by
                # whoever wrote it, and the field they forgot is the whole message (G73 asks the same
                # of every required key).
                raise SystemExit(f"{app_id}: routing sub_route without '{field}' — every sub_route "
                                 f"needs a 'name' (its router suffix) and a 'path' (its PathPrefix).")
        sname, path = sub["name"], sub["path"]
        on = sub.get("on", "host")
        if on not in ("host", "framed"):
            raise SystemExit(
                f"{app_id}: routing sub_route '{sname}' declares on='{on}'; only 'host' (this "
                f"entry's own host) or 'framed' (the host the shell frames it at) are emitted.")
        if on == "framed" and not framed_routed:
            continue            # only an office that frames the app at a nested host has that host

        def sub_router(suffix, rule, entry, tls=False):
            p = f"traefik.http.routers.{name}-{sname}{'-' + suffix if suffix else ''}"
            L.append(f"{p}.rule={rule} && PathPrefix(`{path}`)")
            L.append(f"{p}.entrypoints={entry}")
            if tls:
                L.append(f"{p}.tls=true")
                L.append(f"{p}.tls.certresolver=${{TRAEFIK_CERTRESOLVER-myresolver}}")
            if sub.get("priority") is not None:
                L.append(f"{p}.priority={sub['priority']}")
            L.append(f"{p}.service={lb}")              # the entry's own service: its port (EXU-64)
            mids = chain(list(sub.get("middlewares") or []))
            if tls and server_office():
                mids = ["hsts@file"] + mids             # first, as in router() above
            if mids:
                L.append(f"{p}.middlewares={','.join(mids)}")

        if on == "host":
            sub_router("local", f"Host(`{host}.localhost`)", "web")
            sub_router("http", f"Host(`{env}`)", "web")
            sub_router("https", f"Host(`{env}`)", "websecure", tls=True)
        else:
            # The framed host answers on `web` alone (the frame router above is web-only, and on an
            # office whose edge is https the shell frames the app at its own host instead). A
            # `-https` twin here would be a router no request can ever reach — the "router nobody can
            # explain" shape this file exists to prevent.
            sub_router("", f"Host(`{framed}`)", "web")
    L.append(f"traefik.http.services.{lb}.loadbalancer.server.port={port}")

    return L


def console_passthrough_labels(app_id, r, console_r, console_app=None, first=0, admins=False):
    """Compile direct edge routes for embedded transports the console's WSGI proxy cannot carry.

    The app declares only its relative endpoint. The platform owns the console hosts, Authentik
    boundary, mount prefix and Traefik mechanics, so adding another websocket app never requires
    app-specific code in the console or handwritten edge labels in the app's compose file.

    `first` is the number of this app's passthroughs already compiled from its earlier routes. The
    routers are numbered across ALL of the app's routes, so two tiles of one app never share a name:
    traefik drops a router that two containers define differently, and bina-claude's desktop and
    terminal both had `bina-claude-console-websocket-0`, so neither socket reached its app (DGO-1626).
    """
    module = r.get("module") or {}
    passthroughs = module.get("passthrough") or []
    if not passthroughs:
        return []
    if not module.get("embed", True):
        raise SystemExit(f"{app_id}: module.passthrough requires module.embed=true")
    if r.get("auth", "sso") != "sso":
        raise SystemExit(f"{app_id}: console passthrough must inherit auth:sso")

    alias = module.get("alias")
    if not alias:
        raise SystemExit(f"{app_id}: module.passthrough requires module.alias")
    svc = r.get("service") or app_id
    lb = r.get("name") or svc       # the traefik service, as routing_labels names it (EXU-64)
    port = r["port"]
    console_host = console_r["host"]
    console_env = traefik_host(base_url_env("console"), console_host + ".${DEPLOYMENT_DOMAIN:-localhost}")
    labels = ["traefik.enable=true"]

    # A ROOT mount (module.passthrough[].mount = root, owner-approved 2026-09-17 for bina-ds) claims
    # part of the console's own URL space: a third-party client that addresses /api and /plugins at
    # the origin root cannot live behind the /a/<alias> rewriting proxy. The shell's own routes are
    # carved out mechanically from the console's declared `reserved_paths`, so an app taking over
    # /api/<x> can never shadow /api/modules — and never has to know the shell's route table.
    reserved = [rp for rp in ((console_app or {}).get("reserved_paths") or []) if rp != "/a"]
    reserved_rule = ""
    if reserved:
        alternatives = "|".join(re.escape(rp.lstrip("/")) for rp in reserved)
        reserved_rule = f" && !PathRegexp(`^/({alternatives})(/|$)`)"

    for index, spec in enumerate(passthroughs, start=first):
        route_name = f"{app_id}-console-{spec['transport']}-{index}"
        root_mount = spec.get("mount", "alias") == "root"
        mount = spec["path"] if root_mount else f"/a/{alias}{spec['path']}"
        matcher = "PathPrefix" if spec.get("match", "exact") == "prefix" else "Path"
        rule_path = f"{matcher}(`{mount}`)" + (reserved_rule if root_mount else "")
        middlewares = []
        if not root_mount and spec.get("strip_mount_prefix", True):
            strip_name = f"{route_name}-strip"
            labels.append(f"traefik.http.middlewares.{strip_name}.stripprefix.prefixes=/a/{alias}")
            middlewares.append(strip_name)
        middlewares.append(sso_middleware(admins))         # an admins' app is theirs on the console's host too

        def router(suffix, host, entrypoint, tls=False):
            key = f"traefik.http.routers.{route_name}-{suffix}"
            labels.append(f"{key}.rule=Host(`{host}`) && {rule_path}")
            labels.append(f"{key}.entrypoints={entrypoint}")
            labels.append(f"{key}.priority=100")
            if tls:
                labels.append(f"{key}.tls=true")
                labels.append(f"{key}.tls.certresolver=${{TRAEFIK_CERTRESOLVER-myresolver}}")
            labels.append(f"{key}.service={lb}")
            labels.append(f"{key}.middlewares={','.join(middlewares)}")

        router("local", f"{console_host}.localhost", "web")
        router("http", console_env, "web")
        router("https", console_env, "websecure", tls=True)

    labels.append(f"traefik.http.services.{lb}.loadbalancer.server.port={port}")
    return labels


def render_broker(cat, order):
    """Compile every app's `broker` block into ONE overlay that cuts those apps over to the
    credential broker.

    What the overlay does per app, and why each line is there:

      entrypoint  wrap the app's command in platform-base/connections/inject.sh, which proves the
                  container's identity to the broker, receives ONLY the connections this app's
                  `connections[]` declares, exports them and execs the original command.
      environment blank the named secrets. This is the entire point: after this render the value is
                  absent from `docker inspect`, absent from the container's environ, and cannot be
                  read by anything that gets a shell in the container after boot. Before it, one
                  `docker exec` yielded every credential the app held, permanently and silently.
      depends_on  connections must be HEALTHY first. Fail-closed is correct here — a consumer that
                  boots without its secrets fails later, somewhere else, with a worse error.
      volumes     the injector itself, read-only.

    Written as an overlay rather than into each app's compose because the declaration belongs to the
    app (app.json) while the mechanism belongs to the platform: an app author says "these two env
    vars are secrets and here is my command", and never has to know the injector's path, the broker's
    URL or the identity header."""
    svcs = {}
    for aid in order:
        b = cat[aid].get("broker")
        if not b:
            continue
        svc = b.get("service") or (cat[aid].get("routing") or [{}])[0].get("service") or aid
        env = [f"{b.get('url_env', 'CONN_URL')}=http://connections:8990",
               f"CONN_SERVICE={svc}"]
        # `KEY=` (empty) beats `KEY` (inherit): an entry without `=` re-imports the value from the
        # host environment, which would silently undo the whole cutover on a machine whose shell
        # happens to export it.
        env += [f"{k}=" for k in sorted(b.get("blank_env") or [])]
        svcs[svc] = {
            "depends_on": {"connections": {"condition": "service_healthy"}},
            "volumes": ["./platform-base/connections/inject.sh:/inject.sh:ro"],
            "environment": env,
            "entrypoint": list(b["entrypoint"]),
        }
    if not svcs:
        return None
    body = yaml.safe_dump({"services": svcs}, sort_keys=True, allow_unicode=True,
                          default_flow_style=False)
    return ("# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.\n"
            "# Credential-broker cutovers, compiled from each app.json's `broker` block. Each app\n"
            "# below runs with its secrets BLANK in the environment; they are leased at boot from\n"
            "# connections, which identifies the container over the docker socket and grants only\n"
            "# what that app's own connections[] declares. Every grant is logged\n"
            "# (GET /api/broker/audit). Apps without a `broker` block are untouched.\n"
            "#\n"
            "# Host paths are repo-root-relative: every consumer invokes compose with\n"
            "# --project-directory <repo> (scripts/dc / dcx), so relative binds resolve there.\n"
            + body)


# ── on demand (DGO-1270): a heavy app runs only while someone uses it ─────────────────────────────
# A route that declares `on_demand: {idle: 2h}` carries ON_DEMAND_LABEL (the window, in seconds) and
# ON_DEMAND_APP_LABEL (the app) on its service, which is what autoheal reads to stop it once its network
# has been quiet that long — and only while a running container carries the app's wake route, since the
# waker is recreated by a render + up, not when the app is switched on from the screen. No waker in the
# compiled set: no label either, so the app is never stopped.
# And EVERY route (DGO-3573; on-demand ones only before) has its routers again on the WAKER
# (app-management, which already starts apps and runs on every office) under `<name>-wake-<suffix>`, at
# priority 1, behind the same sign-in and then a header naming the app: a stopped container takes its own
# routers with it, and without these its address would answer a bare 404 and nothing could start it —
# whoever stopped it. While the app runs, its own routers win (traefik's default priority is the rule's
# length); while it is stopped, the waker answers, starts it (unless it is switched off, or stopped by hand
# for a while) and shows a page that reloads until it is up.
ON_DEMAND_LABEL = "binaos.on-demand.idle"
ON_DEMAND_APP_LABEL = "binaos.on-demand.app"
WAKE_SERVICE = "dgo-wake"
WAKE_HEADER = "X-Dgo-Wake"
_IDLE = re.compile(r"([1-9][0-9]*)([smh])")
_PRIORITY = re.compile(r"-?[0-9]{1,9}")


def on_demand_waker(cat, order):
    """(service, port) of the route that wakes on-demand apps, or None when app-management is not run."""
    if "app-management" not in order or "app-management" not in cat:
        return None
    routes = cat["app-management"].get("routing") or []
    if not routes:
        return None
    return routes[0].get("service") or "app-management", routes[0]["port"]


def on_demand_idle(app_id, r):
    """The route's idle window in seconds, from `on_demand.idle` ("90m", "2h"): 5 minutes to 30 days."""
    raw = str((r.get("on_demand") or {}).get("idle") or "")
    m = _IDLE.fullmatch(raw) if len(raw) <= 10 else None
    secs = int(m.group(1)) * {"s": 1, "m": 60, "h": 3600}[m.group(2)] if m else 0
    if not 300 <= secs <= 30 * 86400:
        raise SystemExit(f"{app_id}: routing.on_demand.idle must be a duration from 5 minutes to 30 days "
                         f"(\"30m\", \"2h\"), got {raw!r}")
    return secs


def on_demand_labels(app_id, r, labels):
    """The waker's copy of every router `labels` declares for this route: same rule, entrypoints and TLS,
    priority 1, the waker's service, and the route's middlewares followed by the one that names the app.
    A router that sets its own priority at 1 or below (0 is traefik's «the rule's length») gets no copy — the
    copy would tie with it or win, and could answer while the app runs (drive's UI router sits at 1) — and a
    copy never carries the original's priority beside its own. Of the route's middlewares a copy keeps only
    a provider's (`@file`, `@internal`): one the app's own container declares (`x@docker`, or a bare name)
    leaves with it, and traefik drops a router that names a middleware it cannot find — the copy with it,
    just when it is needed (n8n's `n8n-embed@docker`, DGO-3573's second reader). Nothing at all when no
    router is copied."""
    name = r.get("name") or app_id
    pre = f"traefik.http.routers.{name}-"
    routers = {}
    for label in labels:
        key, _, value = label.partition("=")
        if key.startswith(pre):
            suffix, _, field = key[len(pre):].partition(".")
            routers.setdefault(suffix, []).append((field, value))
    out = []
    for suffix, fields in routers.items():
        if any(field == "priority" and _PRIORITY.fullmatch(value.strip()) and int(value) <= 1 and int(value) != 0
               for field, value in fields):
            continue
        p = f"traefik.http.routers.{name}-wake-{suffix}"
        chain = []
        for field, value in fields:
            if field == "middlewares":
                chain += [m for m in value.split(",") if "@" in m and not m.strip().endswith("@docker")]
                continue
            if field != "priority":
                out.append(f"{p}.{field}={WAKE_SERVICE if field == 'service' else value}")
        out.append(f"{p}.priority=1")
        out.append(f"{p}.middlewares={','.join(chain + [name + '-wake'])}")
    if not out:
        return []
    out.append(f"traefik.http.middlewares.{name}-wake.headers.customrequestheaders.{WAKE_HEADER}={app_id}")
    return out


def render_routing(cat, order):
    """Generated compose override: routing labels, plus env each app contributes to a base app.

    The `contributes.env` half exists because of the layering rule. `any-concurrency` needs
    APITOOLS_CONTAINER to tail apitools' logs, and `console` needs APITOOLS_URL to proxy it — but
    a layer-2 base app may not name a layer-3 app, so those lines cannot live in the base app's
    compose. The consuming app declares them instead and they are merged onto the base service
    here. The RENDERED config is identical either way; only the source of the declaration moves,
    which is why this costs nothing at G1."""
    svcs = {}
    console_routes = (cat.get("console") or {}).get("routing") or []
    console_r = console_routes[0] if console_routes else None
    waker, woken = on_demand_waker(cat, order), False
    for aid in order:
        a = cat[aid]
        compiled = 0  # this app's passthroughs so far: their routers are numbered across its routes
        for r in a.get("routing", []):
            passthroughs = (r.get("module") or {}).get("passthrough") or []
            if passthroughs:
                if not console_r:
                    raise SystemExit(f"{aid}: module.passthrough requires the console app")
                svc = r.get("service") or aid
                svcs.setdefault(svc, {}).setdefault("labels", []).extend(
                    console_passthrough_labels(aid, r, console_r, cat.get("console"), compiled,
                                               admins=app_admins(a)))
                compiled += len(passthroughs)
            if not r.get("emit_labels", True):
                continue  # app carries its own labels in its own compose — nothing to emit
            svc = r.get("service") or aid
            framed = (console_framed_host(cat, r["host"])
                      if (r.get("module") or {}).get("external") and r.get("host")
                      and (_envfile_value("DEPLOYMENT_DOMAIN") or "localhost") == "localhost"
                      and r.get("auth", "sso") == "sso" else "")
            labels = routing_labels(aid, r, framed, admins=app_admins(a))
            svcs.setdefault(svc, {}).setdefault("labels", []).extend(labels)
            # An app that runs only while it is used (DGO-1270): autoheal stops it after its idle
            # window. And EVERY app's routes have their copies on the waker (DGO-3573): a stopped
            # container takes its routers with it, so its address answered a bare 404 and opening it
            # started nothing — Examplex's «קלוד דסקטופ», stopped by hand, for two days (msg 5440). The
            # waker's own routes have none: when it is down, so are its copies.
            idle = on_demand_idle(aid, r) if r.get("on_demand") else 0
            if idle and waker:
                svcs[svc]["labels"] += [f"{ON_DEMAND_LABEL}={idle}", f"{ON_DEMAND_APP_LABEL}={aid}"]
            twins = on_demand_labels(aid, r, labels) if waker and svc != waker[0] else []
            if twins:
                svcs.setdefault(waker[0], {}).setdefault("labels", []).extend(twins)
                woken = True
    if woken:
        svcs[waker[0]]["labels"].append(f"traefik.http.services.{WAKE_SERVICE}.loadbalancer.server.port={waker[1]}")

    # A contribution lands only on an app that is IN the compiled set. Installed-but-disabled is not
    # enough: the overlay would declare a service no compose file defines ("has neither an image nor
    # a build context"), and the WHOLE project stops parsing — measured 2026-10-02 on the MacBook,
    # where disabling any-concurrency (bina-ds contributes SPAN_* env to it) broke every `dc` call.
    enabled = set(order)
    for aid in order:
        contrib = cat[aid].get("contributes") or {}
        for base, env in (contrib.get("env") or {}).items():
            if base not in cat or base not in enabled:
                continue                       # not installed, or installed and switched off
            tgt = (cat[base].get("routing") or [{}])[0].get("service") or base
            bucket = svcs.setdefault(tgt, {}).setdefault("environment", [])
            for k, v in sorted(env.items()):
                bucket.append(f"{k}={v}")
        for base, vols in (contrib.get("volumes") or {}).items():
            # "<app>" targets that app's routing service; "<app>:<service>" targets one named
            # service of it. The second form exists because a base app can be several containers
            # that all need the same mount: n8n runs the scheduler AND two workers, and a workflow
            # can execute on any of them, so a corpus mounted only on the routing service is
            # present or absent depending on which worker picked the job. The app id stays in the
            # key so an uninstalled or misspelled target is still skipped rather than silently
            # creating a service.
            base_id, _, svc_name = base.partition(":")
            if base_id not in cat or base_id not in enabled:
                continue                       # not installed, or installed and switched off
            if svc_name and svc_name in (cat[base_id].get("_parts_off") or ()):
                continue                       # a service of a part this office does not run (DGO-2542)
            tgt = svc_name or (cat[base_id].get("routing") or [{}])[0].get("service") or base_id
            svcs.setdefault(tgt, {}).setdefault("volumes", []).extend(vols)

    # ── the CATALOGUE plane: declared engine profiles ─────────────────────────────────────────────
    # `engine.profiles` in app.json is where an identity on a private engine is DECLARED (see
    # context/dgo/app-engine-pattern.md §5). The app's own bootstrap reconciler is what creates the
    # profile and its vault instance, so all the compiler has to do is hand the app the declaration —
    # as JSON on an env var named after the app.
    #
    # Rendered here rather than written into each app's compose because it is DERIVED: a hand-written
    # `MAIL_ENGINE_PROFILES={"...json..."}` next to the `engine` block would be the same fact twice,
    # and the copy that drifts is the one nobody reads. The app's own routing service is the target
    # (mail -> mailapi), because the engine reconciler runs inside the service that owns the engine.
    for aid in order:
        eng = cat[aid].get("engine") or {}
        profs = eng.get("profiles")
        if not profs:
            continue
        tgt = (cat[aid].get("routing") or [{}])[0].get("service") or aid
        var = re.sub(r"[^A-Z0-9]", "_", aid.upper()) + "_ENGINE_PROFILES"
        svcs.setdefault(tgt, {}).setdefault("environment", []).append(
            var + "=" + json.dumps(profs, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=False))

    # The connection (account) plane. The console proxies /connections|/manifest|/readyz for every
    # app that DECLARES it implements platform-service.v1 — the console used to carry the map itself
    # (SVC_BASES = {"drive": "http://drive:8975", "mail": ...}), which is a layer-2 file naming
    # layer-3 apps AND a file you had to edit to add a fourth service. The capability already
    # carried the name and the endpoint; only the contract marker was missing, so nothing here is
    # new information — it just stops being duplicated into the base app.
    plat = {c["name"]: c["endpoint"]
            for aid in order for c in (cat[aid].get("capabilities") or [])
            if c.get("contract") == "platform-service.v1" and c.get("endpoint")}
    if plat and "console" in cat:
        tgt = (cat["console"].get("routing") or [{}])[0].get("service") or "console"
        svcs.setdefault(tgt, {}).setdefault("environment", []).append(
            "PLATFORM_SERVICES=" + json.dumps(plat, sort_keys=True, separators=(",", ":")))

    # The business's names for the console's home line (DGO-3330, msg 4689: a company's DGO is named by its business as
    # «זהות» defines it). The app that serves brand.v1 already declares the interface and its endpoint; the console is
    # told where that is, never which app it is (G9) — as PLATFORM_SERVICES above. The first one installed here.
    brand = next((c["endpoint"] for aid in order for c in (cat[aid].get("capabilities") or [])
                  if c.get("interface") == "brand.v1" and isinstance(c.get("endpoint"), str) and c["endpoint"]), "")
    if brand and "console" in cat:
        tgt = (cat["console"].get("routing") or [{}])[0].get("service") or "console"
        svcs.setdefault(tgt, {}).setdefault("environment", []).append("BRAND_URL=" + brand)

    # The hosts an app publishes on a domain of its own (DGO-3211): zz-https.yaml's `dgo-port80-own` sends them to
    # https-redirect, whose belt answers only the office's own names — so it is told these, from the same list.
    own = own_name_hosts(cat, order) if port80_redirect(order) else []
    if own:
        svcs.setdefault("https-redirect", {}).setdefault("environment", []).append(
            "HTTPS_REDIRECT_HOSTS=" + ",".join(own))

    if not svcs:
        return None
    body = yaml.safe_dump({"services": svcs}, sort_keys=True, allow_unicode=True,
                          default_flow_style=False)
    return ("# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.\n"
            "# Traefik + homepage labels from each app.json `routing`, plus the env each app\n"
            "# declares in `contributes.env` for a base app (the layering rule forbids the base\n"
            "# app from naming its layer-3 consumers).\n" + body)


# ── render ────────────────────────────────────────────────────────────────────
# ── the plan as an approvable artifact ────────────────────────────────────────
# `plan` printed a line and exited. There was nothing between "decide" and "apply" that a human
# could read, keep, or approve — so every apply was a fresh decision taken at apply time, and a
# review could only ever be of the code that would decide, never of the decision itself.
#
# OLM calls this an InstallPlan and gates it behind `installPlanApproval: Manual`; apt prints the
# partitioned plan and waits. Both exist because on a system where a bad apply costs real money,
# "what exactly is about to happen" must be inspectable BEFORE it happens.
#
# The input hash is the load-bearing part: applying a stale plan is worse than having no plan,
# because it looks deliberate. If the catalog or the desired state moved underneath, `apply` refuses.
PLANS = GEN / "plans"


def inputs_digest(cat, state):
    """A stable fingerprint of everything the resolution depends on."""
    h = hashlib.sha256()
    for aid in sorted(cat):
        a = cat[aid]
        h.update(aid.encode())
        h.update(json.dumps({k: v for k, v in sorted(a.items()) if not k.startswith("_")},
                            sort_keys=True, ensure_ascii=False, default=str).encode())
    h.update(json.dumps(state, sort_keys=True, ensure_ascii=False, default=str).encode())
    return h.hexdigest()[:16]


def write_plan(cat, state, order, diags):
    PLANS.mkdir(parents=True, exist_ok=True)
    digest = inputs_digest(cat, state)
    existing = [int(p) for p in _plan_ids()]
    pid = f"{(existing[-1] + 1) if existing else 1:04d}"
    bindings = {k: (v.get("provider") if isinstance(v, dict) else v)
                for k, v in (state.get("bindings") or {}).items()}
    doc = {
        "plan": pid,
        "inputs_digest": digest,
        "apps": len(order),
        "start_order": list(order),
        "bindings": bindings,
        "services": lane_services(cat, order, off=[s for d in parts_off_services(
            cat, order, running_parts(cat, state, order)[1]).values() for s in d]),   # the compile just written: rule 4 reads it
        "pulled_in": [m.split(":")[0] for lvl, m in diags
                      if lvl == "info" and "pulled in as provider" in m],
        "notes": [m for lvl, m in diags if lvl == "info"],
    }
    write(PLANS / f"{pid}.yaml", 
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    for old in existing[:-19]:
        (PLANS / f"{old:04d}.yaml").unlink(missing_ok=True)
    return pid, digest


# ── generations: every render is archived so a bad apply can be undone ──────────
# Nix's insight is that the rendered configuration is a pure function of (catalog, state), so
# keeping the previous outputs costs almost nothing and buys real rollback. We copy rather than
# symlink-swap: symlinks are unreliable on Windows, and copying keeps `.generated/` itself the live
# path so every existing consumer (scripts/dc, the gates, CI) is untouched.
#
# Honest boundary, stated the way Nix states it: the rendered CONFIGURATION rolls back atomically.
# Docker volumes do not. Rolling back the compose files does not un-migrate a database.
GENS = GEN / "generations"
KEEP_GENERATIONS = 20
_GEN_SKIP = {"generations"}
PARTIAL_STALE_S = 3600     # a staging copy this old is a killed render's (archive_generation, DGO-2617)
GEN_NUMBER_TRIES = 8       # numbers tried when renders beside this one took the next ones


def _numbered(name: str) -> bool:
    """A generation's or a plan's name: ASCII digits only. str.isdigit() also takes «²» and the digits of other
    scripts, which int() then refuses — one such folder failed every render (DGO-632). The Go twin's
    generationDirs reads ASCII digits too."""
    return name.isascii() and name.isdigit()


def _plan_ids():
    """The plans under .generated/plans, by number — what write_plan numbers after and what apply takes the last
    of. A lexical sort of every stem put «².yaml» last, and apply without --for took it (DGO-632)."""
    return sorted((f.stem for f in PLANS.glob("*.yaml") if _numbered(f.stem)), key=int) if PLANS.is_dir() else []


def _gen_dirs():
    if not GENS.is_dir():
        return []
    return sorted((d for d in GENS.iterdir() if d.is_dir() and _numbered(d.name)),
                  key=lambda d: int(d.name))


def archive_generation():
    """Snapshot the CURRENT .generated/ before it is overwritten. Returns the new id, or None.

    The copy is made under `.NNNN.<pid>.partial`, a name no reader counts (every one keeps ASCII digits only: _gen_dirs,
    app-update.sh, app-management, the Go twin), and renamed onto NNNN only once it is whole. A copy that dies part
    way left a numbered folder with part of .generated/ in it, and `generations`, `rollback` and app-update.sh's undo
    hint all took it as a whole generation — a rollback to it deletes the rest of .generated/ in place, under the
    running containers' mounts (DGO-2617: the HP, 2026-11-26, C: returned EIO under memory pressure; 0413 and 0414
    held 14 entries of 0412's 89). A copy that fails is removed and the error ends the render, as before.

    Renders take no lock, so one may run beside another: a staging copy is swept only when it is an hour old (a killed
    render's), and a number another render took meanwhile makes this one take the next free number — where the old
    code let both copy into the same folder."""
    import time
    live = [c for c in GEN.iterdir() if c.name not in _GEN_SKIP] if GEN.is_dir() else []
    if not live:
        return None
    nxt = (int(_gen_dirs()[-1].name) + 1) if _gen_dirs() else 1
    GENS.mkdir(parents=True, exist_ok=True)
    for left in GENS.glob(".*.partial"):      # a killed render's; one that cannot go stays, unread
        try:
            if os.stat(left).st_mtime < time.time() - PARTIAL_STALE_S:
                shutil.rmtree(left, ignore_errors=True)
        except OSError:
            pass
    part = GENS / f".{nxt:04d}.{os.getpid()}.partial"
    shutil.rmtree(part, ignore_errors=True)   # this name is a dead render's: a container restarts on the same pid
    part.mkdir()
    try:
        for c in live:
            (shutil.copytree if c.is_dir() else shutil.copy2)(c, part / c.name)
        for _ in range(GEN_NUMBER_TRIES):
            dst = GENS / f"{nxt:04d}"
            if not os.path.lexists(dst):
                try:
                    part.rename(dst)
                    break
                except OSError:
                    if not os.path.lexists(dst):
                        raise
            nxt += 1
        else:
            raise FileExistsError(f"{GENS}: no free generation number after {GEN_NUMBER_TRIES} tries")
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    for old in _gen_dirs()[:-KEEP_GENERATIONS]:
        shutil.rmtree(old, ignore_errors=True)
    return dst.name


def _sync_tree(src, dst, skip=()):
    """Make the folder `dst` hold exactly what `src` holds WITHOUT replacing `dst`, or any folder below it that
    exists on both sides: files are written over in place, what `src` lacks is removed, and a file that already
    says the same is left alone (write()'s rule — every file here is watched). Names in `skip` (the generations
    archive itself) are neither removed nor copied.

    Running containers bind-mount folders of .generated/ — connections, the console, security, dgo-extend and
    computers all mount .generated/registry — and a bind mount follows the folder it was given, not its path. A
    folder deleted and made again under a running container leaves the container on the deleted one: empty, while
    it reports healthy. That is EXF-497 (2026-10-29): .generated/ was deleted and re-extracted at 08:45:54Z, the
    credential broker kept reading the deleted registry, and every app that started after it was refused its
    connections until connections was restarted by hand."""
    dst.mkdir(parents=True, exist_ok=True)
    keep = {c.name for c in src.iterdir()} | set(skip)
    for c in list(dst.iterdir()):
        if c.name not in keep:
            shutil.rmtree(c, ignore_errors=True) if c.is_dir() and not c.is_symlink() else c.unlink()
    for c in src.iterdir():
        if c.name in skip:
            continue
        d = dst / c.name
        if c.is_dir() and not c.is_symlink():
            if d.is_symlink() or (d.exists() and not d.is_dir()):
                d.unlink()
            _sync_tree(c, d)
            continue
        if d.is_dir() and not d.is_symlink():
            shutil.rmtree(d, ignore_errors=True)
        elif d.is_file() and not d.is_symlink() and d.read_bytes() == c.read_bytes():
            continue
        shutil.copy2(c, d)


def restore_generation(gid):
    src = GENS / gid
    if not src.is_dir():
        sys.exit(f"FATAL no generation '{gid}' (see `reconcile.py generations`)")
    archive_generation()          # the state we are leaving is itself worth keeping
    _sync_tree(src, GEN, skip=_GEN_SKIP)   # IN PLACE: never under a running container's mount (EXF-497)
    return gid



def render(cat, order, state, allow_shrink=None):
    # FIRST, before anything at all is written (not even .env, and while the previous generation's
    # resolved.json is still in GEN): a set that lost more than a third of the apps the last generation
    # compiled stops the render, unless a person said so on purpose (DGO-3095). This is the guard against
    # "the office's state was replaced by the product default and the compiler compiled 23 apps over 50
    # without a word" — the night the vault refused the group's relay.
    refuse_shrink(order, allow_shrink)
    GEN.mkdir(exist_ok=True)
    # FIRST, before a single compose file is written: reconcile .env's derived identity with
    # BUSINESS_NAME. Everything rendered below emits `${DEPLOYMENT_DOMAIN:-localhost}`-shaped
    # expressions that compose resolves against .env, so the slug has to be correct in .env by
    # the time compose reads it — and this is the last code that runs before that.
    sync_identity()
    # A shared network's name that is no name stops the render HERE, before a generation is spent on it
    # and before half the office's files are rewritten around the one that cannot be (DGO-2368).
    shared_network_name()
    # The parts this office does not run (DGO-2542), planned before anything is written — the previous compile it
    # reads (rule 4) is still in GEN — and a part that cannot be left out stops the render here, as a refused
    # serve plan does.
    _, off, served = running_parts(cat, state, order)
    offmap = parts_off_services(cat, order, off)
    cuts, perrs = {}, []
    for aid, drop in offmap.items():
        if cat[aid].get("compose"):
            cuts[aid], errs = parts_compose(cat[aid], drop)
            perrs += errs
    overlay, oerrs = parts_overlay(cat, order, off)
    if perrs or oerrs:
        sys.exit("PARTS REFUSED:\n" + "\n".join(f"  - {e}" for e in perrs + oerrs))
    cat = without_off_parts(cat, offmap)
    archive_generation()
    parts_dir, parts_overlay_file, parts_off_file = GEN / PARTS_DIR_NAME, GEN / PARTS_OVERLAY_NAME, GEN / PARTS_OFF_NAME
    parts_served_file = GEN / PARTS_SERVED_NAME
    includes, migrated = [], []
    for aid in order:
        a = cat[aid]
        if a.get("compose"):
            rel = (a["_dir"] / a["compose"]).relative_to(REPO).as_posix()
            if aid in cuts:
                # the app without its off parts: a copy whose relative paths resolve from the app's own folder
                rel = (f"path: {(parts_dir / (aid + '.yml')).relative_to(REPO).as_posix()}\n"
                       f"  project_directory: {a['_dir'].relative_to(REPO).as_posix()}")
            includes.append(rel); migrated.append(aid)
    for aid, text in cuts.items():
        parts_dir.mkdir(exist_ok=True)
        src = (cat[aid]["_dir"] / cat[aid]["compose"]).relative_to(REPO).as_posix()
        mine = [p["id"] for p in app_parts(cat[aid]) if p["id"] in off]
        write(parts_dir / f"{aid}.yml", f"# GENERATED by platform/manager/reconcile.py — DO NOT EDIT: {src} "
                                        f"without the parts this office does not run ({', '.join(mine)}).\n" + text)
    if parts_dir.is_dir():
        for stale in sorted(parts_dir.glob("*.yml")):
            if stale.stem not in cuts:
                stale.unlink()
    if overlay:
        write(parts_overlay_file, overlay)
    elif parts_overlay_file.exists():
        parts_overlay_file.unlink()
    if off:
        write(parts_off_file, "".join(f"{p}\n" for p in off))
    elif parts_off_file.exists():
        parts_off_file.unlink()
    if served:
        write(parts_served_file, "".join(f"{p}\n" for p in served))
    elif parts_served_file.exists():
        parts_served_file.unlink()

    # include paths resolve against the PROJECT DIRECTORY (always the repo root: reconcile
    # invokes compose with --project-directory <repo>), so they stay repo-root-relative.
    lines = [
        "# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.",
        "# Source of truth: apps/*/app.json + platform.state.yaml",
        f"# migrated apps ({len(migrated)}): {', '.join(migrated) or '(none yet)'}",
        "",
        "include:",
        # The root compose.yml is the shared `traefik-network` declaration that EVERY service
        # attaches to — it is not the legacy lane, and it is unconditionally required.
        #
        # It used to be emitted only `if (REPO/"production/compose.yml").exists()`, a leftover of
        # the strangler migration. That coupled a REQUIRED include to the existence of a file that
        # is now an empty `include:` — so deleting that vestigial file (the obvious cleanup, and
        # what "the legacy lane is done" invites) would have silently dropped the shared network
        # from every render. The legacy lane is over (platform/legacy-capabilities.yaml is empty,
        # production/compose.yml includes nothing), so the gate is gone and this include stands on
        # its own meaning.
        "# shared external network (root compose.yml) — required by every service",
        "- compose.yml",
    ]
    for inc in includes:
        lines.append(f"- {inc}")

    write(GEN / "compose.yml", "\n".join(lines) + "\n")

    # Routing labels are an OVERLAY, not an include: `include` requires disjoint service sets
    # ("services.X conflicts with imported resource"), whereas -f layering merges. So the
    # canonical invocation is compose_files() below — always use it, never a bare -f compose.yml.
    routing = render_routing(cat, order)
    if routing:
        write(GEN / "routing.override.yml", routing)
    elif (GEN / "routing.override.yml").exists():
        (GEN / "routing.override.yml").unlink()

    # Removing an app's `broker` block (or the app) must REMOVE the cutover, not leave a stale
    # overlay wrapping a command that no longer exists — same unlink-on-empty rule as routing.
    brk = render_broker(cat, order)
    if brk:
        write(GEN / "connections.override.yml", brk)
    elif (GEN / "connections.override.yml").exists():
        (GEN / "connections.override.yml").unlink()

    # Every container's log is bounded here, once, for every app and every office (DGO-1393). It
    # reads the INCLUDED app composes (never the overlays: they re-declare a service with labels
    # alone, which would read as "declares no logging" for every routed service) and filters its
    # answer by the compiled service set, so the file it writes names only what compose will accept.
    render_logging()
    # The shared network's own name, for an office beside another stack (DGO-2368). After the overlays
    # above are written: like the log's overlay it names every compiled service, and may name only those.
    render_shared_network()
    render_glitchtip(cat, order)
    served, serrs = serve.plan(state, cat)
    if serrs:
        sys.exit("SERVE PLAN REFUSED:\n" + "\n".join(f"  - {e}" for e in serrs))
    # A linked office's door opened to the internet on THIS office's edge (DGO-2050), planned BEFORE anything is
    # written. Only this office's own malformed `publish:` stops the render. A door the serving office no longer
    # gives, narrows or opens to the internet is only LEFT OUT, with a line, because a change on the other office
    # must never stop every render here (it closes the door: fail closed).
    published, perrs, pdropped = serve.publish_plan(
        state, served, _envfile_value("DEPLOYMENT_DOMAIN") or "localhost", cat,
        serve.publish_domains(_envfile_value(serve.PUBLISH_DOMAINS_ENV)))
    if perrs:
        sys.exit("PUBLISH PLAN REFUSED:\n" + "\n".join(f"  - {e}" for e in perrs))
    for line in pdropped:
        print(f"  PUBLISH  {line}", file=sys.stderr)
    render_serve(cat, served, framed_hosts(cat, order), lan=lan_name(order))
    render_published(published)        # its own file, so the remote routes above keep their bytes
    render_https_redirect(cat, order)
    render_wildcard_cert()
    render_registries(cat, order, served, state)
    # who may read an agent's action token from the vault (DGO-1152): connections mounts registry/ read-only
    write(GEN / "registry" / "agent-token-readers.json",
          json.dumps(agent_token_readers(cat, order), indent=2, ensure_ascii=False) + "\n")
    # which linked offices are the owner's own herd (DGO-1800): computers mounts registry/ read-only
    write(GEN / "registry" / "herd.offices.json", json.dumps(herd_offices(), indent=2, ensure_ascii=False) + "\n")
    # every enabled app's operations, declared once (DGO-1244): dgo's help, and later the generic caller and its gate
    write(GEN / "registry" / "ops.json", json.dumps(ops_registry(cat, order), indent=2, ensure_ascii=False) + "\n")
    render_agent_context(cat, order, served, state.get("apps") or {})
    render_vault(cat, order)
    render_host_devices(cat)
    for line in ceiling_warnings(cat, order) + forever_warnings(cat, order):
        print(line, file=sys.stderr)

    write(GEN / "resolved.json", json.dumps({
        "order": order, "migrated": migrated,
        "instances": state.get("instances", {}),
    }, indent=2, ensure_ascii=False))
    return migrated


def lan_name(order) -> tuple[str, str]:
    """The NAME and port this office's console has on its local network, or ("", "") (DGO-1126).

    Only while apps/lan-console is enabled. `LAN_DOMAIN` when .env states one; otherwise the address
    itself as a name, `192-168-16-100.sslip.io`, which public DNS answers with that same private
    address, so the office's own Wi-Fi reaches it with nothing set up (measured 2026-11-02 through the
    home router's resolver). A name, because a host can be nested under it and not under an address:
    that is what lets a shared app of its own host open in the console there (serve.render).
    """
    if "lan-console" not in order:
        return "", ""
    addr = (_envfile_value("LAN_ADDRESS") or "").strip()
    name = (_envfile_value("LAN_DOMAIN") or "").strip() or (f"{addr.replace('.', '-')}.sslip.io" if addr else "")
    return (name, (_envfile_value("LAN_PORT") or "8080").strip()) if name else ("", "")


def render_https_redirect(cat, order):
    """Write the edge's port-80 answer and the HSTS every certificate carries (DGO-1595).

    WHAT WAS WRONG. Every app publishes a `-http` router on traefik's `web`, so a server office
    served its applications in cleartext: measured 2026-11-09 from outside, `http://n8n.exampleu…/`
    answered 200 with the editor, `/rest/settings` 200 to anyone, `http://meet.exampleu…/` 200 (Jitsi),
    and no HSTS anywhere. The console and the sign-in did redirect, by their own labels — the edge
    had no answer of its own.

    WHY THIS SHAPE.
      * traefik v3 cannot answer 308. Its `redirectScheme`, `redirectRegex` and entrypoint redirection
        all produce 301 or 302 — measured on this engine 2026-11-09 (`permanent: true` → 301,
        `false` → 302) and the v3.5 reference has no status field at all. A 301 turns a POST into a
        GET at the client, so a webhook configured with `http://` would arrive as nothing.
      * So port 80 asks a service that answers 308 (platform-base/https-redirect) through the one
        mechanism that returns another server's answer verbatim: `forwardAuth`. Measured on this
        engine: a 308 from the auth server reaches the client as 308, for GET and for POST, with its
        `Location` intact.
      * The router carries priority 1000000 so it outranks every app's `-http` router, and its rule
        EXCLUDES `/.well-known/acme-challenge/` — HTTP-01 renewals are answered by traefik on that
        entrypoint, and redirecting them would fail every renewal on the office (measured: the
        challenge path is not redirected, the rest is).
      * It is written only when the ANSWERING APP is enabled (`https-redirect` in the compiled set)
        and the owner has not closed it (`HTTPS_REDIRECT=off` in `.env`). A router that forwardAuths
        to a container the office does not run answers 500 on every port-80 request — a worse
        failure than the cleartext it replaces — and an office whose name has a dot but whose ACME
        cannot issue (an internal `.local`, a staging name) would 308 into a certificate nobody has.
      * Its rule names THIS OFFICE (`HostRegexp` over its domain), not `PathPrefix` alone: a bare
        catch-all also swallowed `<app>.localhost`, which a server office still uses locally, and it
        let a stranger's Host header choose the Location.
      * The `hsts` middleware is written on EVERY office (so a router that references it is never
        dropped whole — traefik discards a router whose middleware it cannot resolve) and is
        REFERENCED only on a server office, where a certificate exists. `includeSubDomains` is on:
        every app of the office is a subdomain of one name.
      * An app published on a domain of its own (`knesset.cloud`, DGO-3211) is outside that regex, so
        `dgo-port80-own` names its hosts exactly (own_name_hosts), with the same answer, priority and
        challenge exclusion — and the same hosts reach https-redirect (`HTTPS_REDIRECT_HOSTS`, from
        render_routing), whose belt refuses any host it was not told is the office's.

    The office's FORMER names (DGO-2013) go through the same service. An office that moved to another domain
    declares the names it had (`DGO_FORMER_DOMAINS`), and every host under one is sent, 308, to the same host
    under DEPLOYMENT_DOMAIN — so the links already out (work items, group lines, bookmarks, invites, OAuth
    callbacks) keep opening. Two routers carry it, on the former names only:
      * on `web`, priority 1000001: to https on the SAME name (https-redirect's server.py, `X-Forwarded-Proto:
        http`), never cleartext; the ACME challenge is excluded there too. The move happens on `websecure`. Moving
        on port 80 sent hosts an app still serves at the old name (vps1's n8n, meet, auth: the second reader
        of 0d64d3b23, measured 2026-11-20) to a name nothing serves.
      * on `websecure`, priority 2, and never on a host the office still declares at its old name
        (former_kept_hosts: a `*_BASE_URL` key naming it) — that host is its app's router's,
        whatever its priority: drive's UI router sits at 1, below this one, and on vps1 (2026-11-21) its old
        host was sent on to a name whose certificate Let's Encrypt had not issued. Priority 2 still puts the
        fallback below every router an app writes for a host by default (traefik's default is the rule's
        length), so a machine door served at its old name (the link door — a 308 on a websocket is a dropped
        link) wins over the redirect. A host under a former name that no certificate was ever ordered for gets traefik's
        default certificate on https, and so does its port-80 upgrade (links out name hosts that were served, so
        theirs are stored). `tls: {}` and no
        resolver: a HostRegexp names no domain to order, and the old names' certificates are the ones already
        in acme.json, which traefik renews — every stored certificate near expiry, routed or not (v3.3,
        provider.go renewCertificates) — for as long as their DNS points at this office.
    It needs the answering app in the compiled set and a server office, as the port-80 router does. A server
    office pulls the app in unless `HTTPS_REDIRECT=off`; an office that closed port 80 AND moved enables
    https-redirect itself, and then only its former names are sent on.

    The file is generated into traefik's own config directory, like zz-serve.yaml, because the file
    provider is the one place a static upstream and a routing decision that is not an app's can live.
    """
    dest = REPO / "platform-base/traefik/config/zz-https.yaml"
    answering = server_office() and "https-redirect" in order
    redirect = port80_redirect(order)
    former = former_domains() if answering else []
    own = own_name_hosts(cat, order) if redirect else []
    head = [
        "# GENERATED by platform/manager/reconcile.py — DO NOT EDIT. Gitignored; see gate G9.",
        "#",
        "# The edge's answer on port 80 (a server office: 308 to https, never cleartext) and the HSTS",
        "# every certificate pins (DGO-1595). The `hsts` middleware is defined on every office so no",
        "# router can reference a middleware that does not exist; the router below exists only where a",
        "# certificate does. Measured, do not 'simplify': traefik v3 has no 308, so the redirect is a",
        "# forwardAuth to platform-base/https-redirect, whose answer traefik copies verbatim.",
        "http:",
        "  middlewares:",
        "    hsts:",
        "      headers:",
        "        stsSeconds: 31536000",
        "        stsIncludeSubdomains: true",
    ]
    if redirect or former:
        head += [
            "    port80-https:",
            "      forwardAuth:",
            "        address: http://https-redirect:8079",
            "        trustForwardHeader: false   # traefik REBUILDS X-Forwarded-*, so the Location is the",
            "                                    # host it actually received, never one a client wrote",
            "  routers:",
        ]
    if redirect:
        domain = re.escape((_envfile_value("DEPLOYMENT_DOMAIN") or "").strip())
        # Name-scoped, not a bare catch-all: `^(?:.+\\.)?<domain>$` is this office's own names — the
        # apex and every `<app>.<domain>` — and it leaves `Host(<app>.localhost)` alone, which a
        # server office still uses for its OWN scripts and for apps/office-routes' probe of the
        # machine's address (that probe reads the answer's host to say "this is our edge"). The one
        # thing a catch-all bought was redirecting a stranger's Host header, which is not wanted.
        head += [
            "    dgo-port80:",
            f"      rule: HostRegexp(`^(?:.+\\.)?{domain}$`) && PathPrefix(`/`) && !PathPrefix(`/.well-known/acme-challenge/`)",
            "      entryPoints:",
            "      - web",
            "      priority: 1000000",
            "      middlewares:",
            "      - port80-https",
            "      service: dgo-port80",
        ]
    if own:
        # an app's own domain (DGO-3211): the same answer, on the exact hosts the office routes there
        hosts = " || ".join(f"Host(`{h}`)" for h in own)
        head += [
            "    dgo-port80-own:",
            f"      rule: ({hosts}) && PathPrefix(`/`) && !PathPrefix(`/.well-known/acme-challenge/`)",
            "      entryPoints:",
            "      - web",
            "      priority: 1000000",
            "      middlewares:",
            "      - port80-https",
            "      service: dgo-port80",
        ]
    if former:
        names = "|".join(re.escape(d) for d in former)
        # a host still declared at its old name is its own router's, whatever that router's priority
        kept = former_kept_hosts(former)
        keep = (" && !(" + " || ".join(f"Host(`{h}`)" for h in kept) + ")") if kept else ""
        head += [
            "    dgo-former-http:",
            f"      rule: HostRegexp(`^(?:.+\\.)?(?:{names})$`) && PathPrefix(`/`) && !PathPrefix(`/.well-known/acme-challenge/`)",
            "      entryPoints:",
            "      - web",
            "      priority: 1000001",
            "      middlewares:",
            "      - port80-https",
            "      service: dgo-port80",
            "    dgo-former:",
            f"      rule: HostRegexp(`^(?:.+\\.)?(?:{names})$`){keep}",
            "      entryPoints:",
            "      - websecure",
            "      priority: 2",
            "      middlewares:",
            "      - hsts",
            "      - port80-https",
            "      service: dgo-port80",
            "      tls: {}",
        ]
    if redirect or former:
        head += [
            "  services:",
            "    dgo-port80:",
            "      loadBalancer:",
            "        servers:",
            "        - url: http://https-redirect:8079",
        ]
    write(dest, "\n".join(head) + "\n")        # left alone when it says the same: traefik watches it (DGO-628)
    return 1 if redirect else 0


WILDCARD_ENV = "TRAEFIK_WILDCARD_ENDPOINT"


def render_wildcard_cert():
    """Write, or remove, the ONE router that orders this office's wildcard certificate (DGO-2614).

    WHAT WAS WRONG. Every app router names `myresolver`, which orders a certificate for THAT app's address over
    HTTP-01: Let's Encrypt has to reach port 80 from abroad, and each order draws on the 50-a-week bucket that every
    office under digital-office.co.il shares (DGO-2013). On Exampleu, closed to abroad by the security app's posture
    (EXU-51), no order could pass: every app added after 11-23 (azaria-group, meet-zoom, apitools, data-management)
    served traefik's self-signed default (measured 2026-11-26: «Timeout during connect (likely firewall problem)»),
    and the 33 stored certificates would fail the same way at their renewal.

    WHAT THIS DOES. Where the office declares the DNS-01 endpoint (`TRAEFIK_WILDCARD_ENDPOINT`, lego's httpreq), a
    router on the edge's `wild` resolver orders `<domain>` + `*.<domain>` once. DNS-01 needs nothing to reach the
    office. Once that certificate is stored, `myresolver` orders nothing for a name it covers: traefik checks the
    store, wildcards included, before an order («No ACME certificate generation required», measured on traefik:v3.3,
    2026-11-26), and SNI serves the wildcard. So a new app's address is served the moment it appears, with no order.
    A name two levels down (`n8n.console.<domain>`) is not covered and keeps its own HTTP-01 order, as before.

    THE OTHER NAMES the edge answers get one certificate each: `TRAEFIK_WILDCARD_NAMES`, comma-separated. A linked
    office's tiles are three levels down (`<app>.<office>.console.<domain>`) and a former name has its own hosts, so
    neither is under `*.<domain>`: on 2026-12-27 vps1 held 55 certificates for the first kind and 82 for the second, and
    the 50 a week had run out on 12-25. Each is DECLARED, once `_acme-challenge.<name>` answers from the zone: ordered
    before that, it fails again on every change of the edge's configuration.

    The rule names a host under `.invalid`, which no request carries: the router exists for its `tls.domains`,
    which traefik orders instead of the rule's hosts, and must never answer traffic. Only a server office gets it:
    a `.localhost` office has no public name to certify. Written or removed on every render, so un-declaring the
    endpoint leaves `myresolver` alone in charge again.
    """
    dest = REPO / "platform-base/traefik/config/zz-wildcard.yaml"
    domain = (_envfile_value("DEPLOYMENT_DOMAIN") or "").strip().lower().rstrip(".")
    if not (server_office() and (_envfile_value(WILDCARD_ENV) or "").strip() and domain):
        dest.unlink(missing_ok=True)
        return 0
    write(dest, "\n".join([
        "# GENERATED by platform/manager/reconcile.py — DO NOT EDIT. Gitignored; see gate G9.",
        "#",
        f"# ONE certificate for {domain} and every app under it, by DNS-01 (DGO-2614): nothing has to reach this",
        "# office for it to be issued or renewed. The rule never matches a request; the router exists for tls.domains.",
        "http:",
        "  routers:",
        "    dgo-wildcard-cert:",
        "      rule: Host(`dgo-wildcard-cert.invalid`)",
        "      entryPoints: [websecure]",
        "      priority: 1",
        "      service: noop@internal",
        "      tls:",
        "        certResolver: wild",
        "        domains:",
        f"          - main: \"{domain}\"",
        f"            sans: [\"*.{domain}\"]",
        *(line for name in _wildcard_names(domain)
          for line in (f"          - main: \"{name}\"", f"            sans: [\"*.{name}\"]")),
    ]) + "\n")
    return 1


def _wildcard_names(domain):
    """`TRAEFIK_WILDCARD_NAMES` as it is ordered: real names, each once, never the office's own (render_wildcard_cert)."""
    out = []
    for part in (_envfile_value("TRAEFIK_WILDCARD_NAMES") or "").split(","):
        name = part.strip().lower().strip(".")
        if name in ("", domain, *out):
            continue
        if _DOMAIN_NAME.match(name) and not name.endswith(".localhost"):
            out.append(name)
        else:
            print(f"  [wildcard] TRAEFIK_WILDCARD_NAMES: '{name}' is not a name to certify — left out", file=sys.stderr)
    return out


def render_published(published):
    """Write, or remove, the routes of the doors this office opens to the internet (`publish:`, DGO-2050).

    `platform-base/traefik/config/zz-public.yaml`, beside zz-serve.yaml and for the same reason: the file
    provider is the only place traefik accepts a server outside the engine. Its own file, so the remote
    routes keep their bytes; written or removed on EVERY render, so un-declaring a door closes it in the
    same breath."""
    dest = REPO / "platform-base/traefik/config/zz-public.yaml"
    doc = serve.render_published(published)
    if not doc:
        dest.unlink(missing_ok=True)
        return 0
    write(dest, doc)          # left alone when it says the same: the file provider reloads on any write
    return len(published)


def render_serve(cat, served, framed=(), lan=("", "")):
    """Write the reverse plane: the apps of OTHER offices, routed on this office's own edge.

    The module `serve` owns the decisions (what a `serve:` block means, what is refused, what a tile
    and a router look like); this function owns the ONE thing that is not a decision — where the
    compiled file goes. It goes into traefik's own bind-mounted config directory, exactly like the
    generated authentik blueprint goes into authentik's, because the file provider is the only place
    traefik accepts a service whose server is an address outside the engine: a docker LABEL carrying
    `loadbalancer.server.url` is rejected by traefik v3.3 with "port is missing" and takes the whole
    router down with it (measured on this deployment 2026-09-30 — see platform/manager/serve.py).

    Written into the repo, so it is gitignored compiled output like every other generated artifact —
    and it is written (or removed) on EVERY render, so un-declaring a `serve:` entry removes the
    route in the same breath as the tile.

    `framed` (framed_hosts) rides along for one router: the shell asks an app of THIS office that
    it frames on a host of its own the question it asks a remote one, and the answer is built once."""
    dest = REPO / "platform-base/traefik/config/zz-serve.yaml"
    aliases = GEN / "remote.override.yml"
    doc = serve.render(served, cat, domain=_envfile_value("DEPLOYMENT_DOMAIN") or "localhost",
                       console_port=_console_port(),
                       framed={f"{aid}-frame": host for aid, host in dict(framed).items()},
                       lan_domain=lan[0], lan_port=lan[1])
    if not doc:
        dest.unlink(missing_ok=True)
        aliases.unlink(missing_ok=True)
        return 0
    write(dest, doc)          # left alone when it says the same: traefik's file provider reloads on any write (DGO-628)
    # Every router above points at `http://<alias>.<office>:<port>` — a NETWORK ALIAS on the link
    # proxy, not the peer's tunnel address (which exists only inside the tunnel container's
    # namespace and is not routable from the edge's network). An alias can only be set when the
    # container is created, so it is a compose overlay; written and removed with the routes, in the
    # same breath, because a router to a name nobody resolves is a 502 with a healthy-looking stack.
    overlay = serve.render_aliases(served)
    if overlay:
        write(aliases, overlay)
    else:
        aliases.unlink(missing_ok=True)
    return len(served)


def _office_apps(cat, order) -> dict:
    """The compiled registry row per enabled app — THE CATALOG SOURCE (`apps/dgo-extend/catalog.py`).

    Rendered here and not in the app for the reason every registry is: the app must not author the
    list of the office's own apps, or `office.apps.json` and `console.modules.yaml` become two lists
    of one fact that drift. A linked office's catalog is a projection of THIS file, so an app that is
    disabled here disappears from the peer's console in the same render that removes it from ours.

    What a row carries is only what a peer needs to reach and show the app:
      · `alias`/`name`/`name_en`/`icon`/`group`/`desc`/`order` — the tile;
      · `port` — the port the LINK must reach the app on (its routing port, i.e. the one that serves
        the UI a person opens);
      · `agent_api_port` — the SECOND door of an agent app, read from its own `capabilities[]`
        endpoint (DGO-32): a UI and an adapter, and a link that opens one and not the other leaves a
        CLI accepted by the firewall and answered by nobody;
      · `agent_api_service` — the service that answers that door, when the app states it is not the UI's
        (`agent_api_service` in its manifest, DGO-1018: browser42's task runner);
      · `host` — the authority the app expects to be reached under (its `sso.default_host`), because
        every harness here refuses an authority it was never told about (measured, DGO-32);
      · `module`/`health` — how the peer frames it and what it can probe.
    """
    rows, doors = [], []
    for aid in order:
        man = cat[aid]
        for r in (man.get("routing") or []):
            m = r.get("module") or {}
            alias = str(m.get("alias") or "").strip().lower()
            if not alias:
                continue            # a routing entry with no tile (apitools' labels) is not an app
            try:
                port = int(r.get("port"))
            except (TypeError, ValueError):
                continue
            row = {
                "app": aid, "alias": alias,
                "name": str(m.get("name") or (man.get("title") or {}).get("he") or aid),
                "name_en": str(m.get("name_en") or (man.get("title") or {}).get("en") or aid),
                "icon": str(m.get("icon") or "external"),
                "group": str(m.get("group") or "מרוחק"),
                "desc": str(m.get("desc") or ""),
                # …and the same row's ENGLISH description (DGO-3003), so a peer whose office reads
                # English draws this app without falling back to Hebrew: `summary.en`, the same source
                # the local tile's `desc_en` comes from (tile_en, below).
                "desc_en": str(m.get("desc_en") or (man.get("summary") or {}).get("en") or ""),
                "order": m.get("order", 999),
                "port": port,
                # HOW A PEER MAY FRAME IT: under a path of its own console (`embedded`), or only on
                # a host of its own (`external`) — the app's own declarations decide (`_own_host_only`).
                # The MODULE ID travels with it because a link does: the office's task tool hands the
                # owner `#/m/<module id>/<inner route>`, and a peer that only knew the alias could not
                # resolve it (`#/m/project-pln/…` vs its own tile `plane.hp-laptop`), fell through to
                # the FIRST tile and opened the agent instead of the work item (the owner, 2026-10-09).
                "module": {"kind": "external" if _own_host_only(m) else "embedded",
                           "id": str(m.get("id") or aid),
                           "alias": alias,
                           "path": f"/a/{alias}/"},
                "health": "/healthz",
                # The compose service that ANSWERS on that port. It is not decoration and it is not
                # always the app's id: `indox` is served by `incoming-documents` and `mail` by
                # `mailview`, and a peer that connected to the app's id got `502` with an empty body
                # for exactly those two (measured 2026-10-02, the first full pass over a linked
                # office's apps: 13 of 15 answered, the two whose service differs from their id did
                # not). The link's door resolves a NAME, so the name has to cross the link.
                "service": str(r.get("service") or aid),
            }
            if m.get("tile") is False:
                row["tile"] = False     # its screen lives in another app (machine's in computers, DGO-890): a door, never a tile
            agent_port = _agent_door(man, port)
            if agent_port:
                row["agent_api_port"] = agent_port
                # …and WHO answers it, when the app states that it is not the UI's service (DGO-1018):
                # browser42's agent API is its task runner. A link that delivered the agent port to the
                # UI's service reached nothing, so a far `dgo b42 task` answered 502 out of the box.
                # Absent, the UI's service answers both (bina-ds), as every row said before.
                agent_service = _agent_service(man)
                if agent_service and agent_service != row["service"]:
                    row["agent_api_service"] = agent_service
            authority = str((r.get("sso") or {}).get("default_host") or "").strip().lower()
            if authority:
                row["host"] = authority
            elif r.get("host"):
                row["host"] = f"{r['host']}.localhost"
            rows.append(row)
        doors.extend(_link_rows(aid, man))
    rows.sort(key=lambda x: (x.get("order", 999), x["alias"]))
    out = {"generated_by": "platform/manager/reconcile.py",
           "source": "apps/*/app.json + platform-base/*/app.json (enabled only)", "apps": rows}
    # The doors with no tile (DGO-945) are a list of their own, never rows of `apps`: everything that
    # draws a tile, an edge route, a sign-in entry or an app list reads `apps`, and an office still on
    # code from before this list ignores a key it does not know instead of drawing a door as a screen.
    if doors:
        out["services"] = sorted(doors, key=lambda x: x["alias"])
    return out


def _own_host_only(module: dict) -> bool:
    """Can a peer frame this app ONLY on a host of its own, never under a path of its console?

    FOUR declarations say so, and each is the app's own:
      · `external` — at home the shell already frames it on its own host;
      · `embed: false` — at home it is not framed at all (the console itself, n8n…);
      · a `passthrough` — it is embedded at home only because THIS edge also answers paths of the
        console's own origin on its behalf (bina-ds: `/api`, `/plugins`, `/assets` and a websocket;
        browser42: the websocket at `/websockify`).
    What they share: the app's browser code addresses the console's ORIGIN rather than a path under
    it — its page and assets from the root, or an absolute passthrough path — and a console has ONE
    origin, which belongs to that office's own apps. Published as embedded, two tiles of the MacBook
    on hp-laptop's console showed hp-laptop (measured 2026-10-05): בינה loaded its page from the Mac
    and listed hp-laptop's two conversations, not the Mac's 151 — what was typed there would have run
    on the wrong machine — and המרכז drew a console inside the console that listed hp-laptop's apps.
    And hp-laptop's דפדפן showed noVNC's static error screen on the MacBook, every asset under
    `/a/browser42.hp-laptop/app/…` empty and `/websockify` unrouted (measured 2026-10-09).
    """
    if (module.get("path_mount") and not module.get("external")
            and not module.get("passthrough")):
        # …unless the app SAYS it can be mounted under a path (`path_mount`, DGO-553). The console
        # itself is the case this exists for: `embed: false` because one office has one console and
        # it IS the one you are looking at — yet that whole shell is exactly what a linked office's
        # «המרכז» tile is for. A DECLARATION, not an exception in this function, and it overrides
        # only the `embed: false` half: an app that owns an origin (`external`) or answers the
        # console's own paths (`passthrough`) cannot be mounted by asking nicely, because both were
        # measured failing (2026-10-05, 2026-10-09) and neither is a matter of configuration.
        # (c20aa9f4 wrote it on hp-dgo; d81bf0a7's merge dropped it while the console kept declaring
        # it and the Go twin kept honouring it — put back by the release, 2026-11-10.)
        return False
    return (bool(module.get("external")) or module.get("embed", True) is False
            or bool(module.get("passthrough")))


def _agent_door(man: dict, ui_port: int) -> int:
    """The app's agent API port, or 0 — what the manifest says, else its first non-UI capability.

    Read from the manifest rather than declared a second time: an app whose adapter listens on 3081
    publishes that in the capability a caller is supposed to use, and asking the manifest is what
    keeps one number in one place. A capability on the SAME port as the UI is the same door (many
    apps are), and publishing it as an agent API would render a duplicate rule for one listener.

    That derivation answers only while the adapter IS one of the capabilities. browser42's is not:
    its one capability is the MCP on 8931, and the door a CLI speaks to is its task runner on 8766
    (`/v1/task`), so the derivation published a door nothing answers on and a linked office's
    `b42 task` was refused with `no_agent_door` (lnk-037/DGO-570). An app that knows its own door
    therefore states it (`agent_api_port`), and the statement wins; where it is absent the
    derivation below is untouched, which is every other app.
    """
    declared = man.get("agent_api_port")
    if declared is not None:
        if not isinstance(declared, int) or isinstance(declared, bool):
            return 0
        return declared if 1 <= declared <= 65535 else 0
    for cap in (man.get("capabilities") or []):
        if cap.get("link"):
            continue            # a door of its own (`_link_rows`), never the app's agent API as well
        endpoint = str(cap.get("endpoint") or "")
        m = re.search(r":(\d{2,5})(?:/|$)", endpoint)
        if not m:
            continue
        port = int(m.group(1))
        if port != ui_port and 1 <= port <= 65535:
            return port
    return 0


#: A service name a link may deliver to (`agent_api_service`, as the app states it) — the link's own
#: rule (`apps/dgo-extend/linkproxy.SERVICE_RE`). The door refuses more (the link app's own names,
#: `catalog.agent_service_ok`); for those it delivers to the UI's service and the catalog leaves them out.
SERVICE_NAME = re.compile(r"[a-z][a-z0-9-]{1,62}")


def _agent_service(man: dict) -> str:
    """The compose service that ANSWERS the app's agent door (`_agent_door`), or "" — the UI's own then.

    The agent port alone was never enough: the link delivers it to a SERVICE, and it used the one
    that serves the UI. That is right when one container answers both (bina-ds: 3080 and 3081), and
    wrong when the API is a container of its own — browser42's task runner — where the door reached
    nothing and a shared app's CLI answered 502 out of the box (DGO-1018, the owner: "whenever I'm
    sharing an app … I'm sharing also the console, also the API and also the CLI").

    So the app STATES it (`agent_api_service`), beside its port or beside a derived one — and it is
    never inferred. An endpoint's host would name mail's mailapi, an API with no authentication of
    its own (send, search, delete mailboxes), and delivering there would hand every office given mail
    the whole of it through a door that proves nothing about the caller (the second reader of
    DGO-1018). An app's API is shared by its own word, the day its door can be trusted with it.
    `localhost` is never a delivery target: the link shares one network namespace with dgo-net.
    """
    stated = str(man.get("agent_api_service") or "").strip().lower()
    return stated if SERVICE_NAME.fullmatch(stated) and stated != "localhost" else ""


def handoffs_address(aid: str, man: dict, route: dict) -> str:
    """Where THIS office's console asks the app which people it is waiting for (DGO-1336), or "".

    `handoffs: <path>` in the manifest (serve.handoffs_path), answered on the app's agent door — the
    service that answers it (`_agent_service`, else the route's own) on its port (`_agent_door`). The
    console reads the address off the tile and never names the app (G9); `/api/modules` strips it."""
    path = serve.handoffs_path({aid: man}, aid)
    if not path:
        return ""
    ui = route.get("port")
    port = _agent_door(man, ui if isinstance(ui, int) and not isinstance(ui, bool) else 0)
    return f"http://{_agent_service(man) or route.get('service') or aid}:{port}{path}" if port else ""


def _endpoint_parts(endpoint) -> tuple[str, int]:
    """`http://apitools-asr:8987` → ("apitools-asr", 8987); ("", 0) for anything else."""
    m = re.fullmatch(r"https?://([a-z0-9][a-z0-9-]*)(?::(\d{1,5}))?/?", str(endpoint or "").strip().lower())
    if not m:
        return "", 0
    port = int(m.group(2) or 80)
    return (m.group(1), port) if 1 <= port <= 65535 else ("", 0)


def link_endpoints(cat, enabled, served, entries=None, notes=None) -> dict:
    """{in-network address of an app that does NOT run here: the linked office's door to it}.

    A workflow names what it calls by the address its app declares — `http://apitools-asr:8987`, a
    capability's endpoint; `http://project-pln:80`, a tile's backend. In the office that runs that
    app the name resolves. In an office that does not, the app may run in a linked office that
    publishes it, and then the same call goes to `http://<alias>.<office>:<door>` (DGO-945: the
    Meet workflow in the HP's n8n reaches the Dell's transcriber and vps1's recordings). `dgo n8n
    push` rewrites the compiled workflows with this map, so a blueprint names an app once and the
    office that imports it says where it is. An app that runs here is never in the map — its own name
    wins — unless its entry names the office its link capabilities are used from (`linked_from`):
    then those, and only those, go to that office's door.
    """
    # A CAPABILITY's door is also found by its alias alone (cap_doors, cap_door_of): a capability's name is one in the
    # product, whichever app gives it, so the window when two offices disagree on that app is no outage — `speech`
    # was apitools' and is hear's (DGO-3808), and an office on the new line still reaches a linked office's
    # transcriber before that office takes the line. A tile's address is matched by its app, as before.
    doors, door_of, offers, cap_doors, cap_door_of = {}, {}, {}, {}, {}
    for e in served or []:
        for app in list(e["apps"]) + list(e.get("services") or []):
            url = f"http://{app['alias']}.{e['office']}:{e.get('link_port') or app['port']}"
            doors.setdefault((app["app"], app["alias"]), url)
            door_of[(e["office"], app["app"], app["alias"])] = url
            offers.setdefault((app["app"], app["alias"]), []).append(e["office"])
        for app in e.get("services") or []:     # the capability doors (serve.py: «doors with no tile»), never a tile
            url = f"http://{app['alias']}.{e['office']}:{e.get('link_port') or app['port']}"
            cap_doors.setdefault(app["alias"], url)
            cap_door_of.setdefault((e["office"], app["alias"]), url)
    out = {}
    for aid in sorted(cat):
        man = cat[aid]
        caps = [(_endpoint_parts(c.get("endpoint")), str(c.get("name") or "").lower())
                for c in (man.get("capabilities") or []) if c.get("link")]
        office = linked_from((entries or {}).get(aid))
        bases = [(parts, alias, True) for parts, alias in caps]
        if aid not in enabled:
            bases += [(_endpoint_parts((r.get("module") or {}).get("url")),
                       str((r.get("module") or {}).get("alias") or "").lower(), False)
                      for r in (man.get("routing") or [])]
        for (host, port), alias, is_cap in bases:
            if not (host and alias):
                continue
            if office and (is_cap or aid not in enabled):
                # An office the entry NAMES is the only one used for its link capabilities, the app
                # here or not: the owner's "on the Dell, always" never moves to whichever office comes
                # first when the Dell stops giving it — the call keeps the app's own address, and says so.
                # So too for an app that does not run here: its addresses go to the named office alone
                # (DGO-2111 — never to a client's office because it sorts first). No office used `linked:`
                # on 2026-11-20 (the Mac, the line, the HP, vps1), so this changed no running workflow.
                url = door_of.get((office, aid, alias)) or (cap_door_of.get((office, alias)) if is_cap else None)
                if not url and notes is not None:
                    notes.append(f"{aid}: `linked: {office}`, but {office} gives no `{alias}` door to this "
                                 f"office — http://{host}:{port} is left as it is")
            elif aid in enabled:
                continue
            else:
                url = doors.get((aid, alias)) or (cap_doors.get(alias) if is_cap else None)
                many = offers.get((aid, alias)) or []
                if url and len(many) > 1 and notes is not None:
                    # WARN, the first stage of a contract tightened (non-negotiable 8): the office was picked by
                    # the order of `remote:`, and on the MacBook that put the board, Plane and «קבצים» on a
                    # client's office (issues/a-disabled-apps-calls-go-to-whichever-linked-office-comes-first-…)
                    notes.append(f"{aid}: {len(many)} linked offices give `{alias}` ({', '.join(many)}); "
                                 f"{url} was taken because it comes first. Name one with `linked:` on {aid}")
            if url:
                out.setdefault(f"http://{host}:{port}", url)
    return out


def link_endpoint_map(cat, state, notes=None) -> tuple[dict, list[str]]:
    """(link_endpoints for this office, errors). "Runs here" is the RESOLVED set: a provider another
    app pulls in runs although its own line says disabled (n8n under INDOX), and its address must
    never be pointed at a linked office's. A remote plan or a resolution that is refused is an error,
    not an empty map: importing the local names where they do not resolve is a workflow that fails."""
    served, serrs = serve.plan(state, cat)
    order, diags = resolve(cat, state)
    errs = list(serrs) + [m for lvl, m in diags if lvl == "error"]
    return ({} if errs else link_endpoints(cat, set(order), served, state.get("apps") or {}, notes)), errs


def _link_rows(aid: str, man: dict) -> list[dict]:
    """The `services` rows of the app's capabilities offered to LINKED offices (`link: true`, DGO-945).

    A door with NO TILE: a transcriber, a machines' door, a webhook receiver is not a screen anyone
    opens, but another office's workflow has to reach it. Named by the capability, so a linked office
    reaches it at `http://<name>.<office>:<door>`; the serving office's link door routes it by that
    name (apps/dgo-extend/link-proxy.py `_table`). Only the doors the serving office NAMES in its
    `serve:` are published, never under `*` (apps/dgo-extend/catalog.py `publishable_services`).
    """
    rows = []
    for cap in (man.get("capabilities") or []):
        if not cap.get("link"):
            continue
        host, port = _endpoint_parts(cap.get("endpoint"))
        alias = str(cap.get("name") or "").strip().lower()
        if not host or not alias:
            continue
        rows.append({"app": aid, "alias": alias, "port": port, "service": host, "health": "/healthz"})
    return rows


#: The office column's value for a row that belongs to THIS office. `dgo-extend` gives this office
#: the id `local` until the owner names it (`converge.home_office`), and the column exists to say
#: WHICH office a row comes from — so a local row is `local`, never a blank that reads as unknown.
LOCAL_OFFICE = "local"


def remote_records(served) -> dict:
    """`{"remote.<office>.<alias>.json": record}` — the ONE per-app record of a remote app.

    Built from the validated `serve.plan` entries, and read by two consumers that must not drift: the
    registry writer below, and the app list the CLI and the app manager print (`app_rows`). A second
    builder would be a second answer to "which apps of another office does this office show".
    """
    current = {}
    for entry in (served or []):
        for app in entry["apps"]:
            tile = f"{app['alias']}.{entry['office']}"
            current[f"remote.{entry['office']}.{app['alias']}.json"] = {
                "id": tile,
                "app": app["app"],
                "alias": app["alias"],
                "name": app["name"],
                "name_en": app.get("name_en") or app["name"],
                "icon": app["icon"],
                "group": app["group"],
                "desc": app["desc"],
                "desc_en": app.get("desc_en") or app["desc"],
                "order": app["order"],
                "module": {"kind": "external", "host": tile, "path": app.get("module_path") or "/"},
                "health": app.get("health") or "/healthz",
                "port": app["port"],
                # The DOOR the UI is reached through (DGO-32), when the serving office published
                # one: `<alias>.<office>` resolves to the link proxy, and the door's port is where
                # the Host header picks this very app. Zero = a peer from before the door, and then
                # the app's own port is the door.
                "link_port": int(entry.get("link_port") or 0),
                "agent_api_port": app.get("agent_api_port"),
                # HOW TO REACH IT (DGO-553): the door's base and the authority that office's app answers under,
                # as the console's tile carries them. The computers app merging a linked office's machines reads
                # them HERE (apps/computers/remote.py) and skips a record without them, so on every office this
                # compiler rendered the shared fleet was empty. The Go twin has written it since batch 33; its
                # render oracle found the two apart on mac-dgo's head (e67a5ec38).
                "door": {"base": f"http://{tile}:{int(entry.get('link_port') or 0) or app['port']}",
                         "host": app.get("host") or "",
                         "user": (entry.get("identity") or {}).get("to") or ""},
                "remote": {"office": entry["office"], "label": entry["label"],
                           "link": entry["link"], "address": entry["address"],
                           "commit": entry["commit"],
                           # The office's own language, when its declaration publishes one (DGO-3003):
                           # the console frames this app in THAT language. "" = this office's own.
                           "language": entry.get("language") or ""},
            }
    return current


def app_rows(cat, order, served=None) -> list[dict]:
    """ONE list of the apps this office SHOWS: its own enabled apps AND the apps of linked offices.

    The owner's model is "apps just run where they run ... an app installed in both offices appears
    twice, once with the remote mark", so the list a person or an agent reads is one list with an
    office per row — not a local list plus a separate screen for everybody else's. Both columns are
    the compiler's own output: local rows from `_office_apps` (the compiled registry row) and remote
    rows from `remote_records` (what the routes and the tiles are rendered from too).

    TWO ROWS FOR ONE ALIAS IS THEREFORE THE CORRECT ANSWER, not a duplicate: `bina` here and
    `bina.macbook` there are different apps on different machines. `id` is what tells them apart —
    `<alias>` locally, `<alias>.<office>` remotely — and it is the same id the console's shell
    addresses a tile by, which is why a remote row may never be printed under the bare alias.

    Sorted by (order, alias, office) so the two rows of one alias land next to each other, and the
    console's own ordering survives.
    """
    rows = []
    for r in _office_apps(cat, order)["apps"]:
        rows.append({
            "id": r["alias"], "app": r["app"], "alias": r["alias"], "office": LOCAL_OFFICE,
            "name": r["name"], "name_en": r["name_en"], "icon": r["icon"], "group": r["group"],
            "desc": r["desc"], "order": r["order"], "port": r["port"],
            "api_port": r.get("agent_api_port") or None,
            "module": r["module"], "health": r["health"], "host": r.get("host") or "",
            # WHAT THIS ROW COSTS THE MACHINE (DGO-108): the app's own declared ceiling, the same
            # number G30 sums. It is what a person needs in front of them when deciding whether to
            # switch another app on — "4g here, 6g there" is the whole question, and until this
            # column the answer lived three files away in the manifest. Absent for an app that
            # never declared one: an empty cell, never a made-up zero.
            "mem": ((cat.get(r["app"]) or {}).get("resources") or {}).get("memory") or "",
            "remote": None,
        })
    for rec in remote_records(served).values():
        r = rec["remote"]
        rows.append({
            "id": rec["id"], "app": rec["app"], "alias": rec["alias"], "office": r["office"],
            "name": rec["name"], "name_en": rec["name_en"], "icon": rec["icon"],
            "group": rec["group"], "desc": rec["desc"], "order": rec["order"], "port": rec["port"],
            "api_port": rec.get("agent_api_port") or None,
            "module": rec["module"], "health": rec["health"],
            "host": rec["module"].get("host") or "", "remote": r,
        })
    rows.sort(key=lambda x: (x["order"], x["alias"], x["office"]))
    return rows


def print_app_rows(rows) -> None:
    """The list as a human reads it: alias, app, OFFICE, the two doors, and the name.

    `office` is the column the whole feature exists for — a person scanning this has to be able to
    tell "that one runs here" from "that one runs on the other machine" without opening anything.
    """
    head = ("alias", "app", "office", "ui", "api", "mem", "name")
    body = [[r["id"], r["app"], r["office"], str(r["port"]),
             str(r["api_port"] or "—"), r.get("mem") or "—", r["name"]] for r in rows]
    widths = [max(len(str(head[i])), *(len(b[i]) for b in body)) if body else len(head[i])
              for i in range(len(head))]
    print("  ".join(str(head[i]).ljust(widths[i]) for i in range(len(head))))
    print("  ".join("-" * widths[i] for i in range(len(head))))
    for b in body:
        print("  ".join(b[i].ljust(widths[i]) for i in range(len(head))))


def render_remote_entries(reg, served) -> int:
    """One `remote.<office>.<alias>.json` per remote app, and NO stale file left behind.

    This is the registry half of the reverse plane: the console's tile list is compiled
    (`console.modules.yaml`), and these files are the per-app record other surfaces read — the app
    manager's office column, the CLI, and an agent asking "what is `bina.macbook`". Written from the
    SAME validated entries as the routes, so a tile and its record cannot disagree.

    Stale files are removed by name, not by directory sweep: the directory is shared with the other
    registries, and a render that deletes a file it does not own is how one app's artifact disappears
    because another app's list got shorter.
    """
    current = remote_records(served)
    for name in current:
        write(reg / name, json.dumps(current[name], ensure_ascii=False, indent=2) + "\n")
    kept = 0
    for path in reg.glob("remote.*.json"):
        if path.name not in current:
            path.unlink()
        else:
            kept += 1
    return kept


def render_glitchtip(cat, order):
    """Emit the GlitchTip project list from the catalog.

    glitchtip is a LAYER-2 base app: it must not know its consumers by name. Its blueprint used
    to hardcode `my-docs`, `drive`, `mailview`, `apitools`… so uninstalling any of them left
    glitchtip provisioning an error project for a service that no longer existed — and it still
    listed `librechat` and `feature-validation`, both long since parked in attic/.

    Now each app declares `observability.sentry_platform` in its OWN manifest and this derives
    the list, so the set of projects is exactly the set of enabled apps that asked for one."""
    projects = []
    for aid in order:
        o = (cat.get(aid) or {}).get("observability")
        if not o:
            continue
        projects.append({"name": o.get("sentry_project", aid), "platform": o["sentry_platform"]})
    projects.sort(key=lambda p: p["name"])
    write(GEN / "glitchtip.projects.yml", 
        "# GENERATED by platform/manager/reconcile.py from each app's observability{} — DO NOT EDIT.\n"
        "# Source of truth: apps/*/app.json + platform-base/*/app.json\n"
        "projects:\n" + "".join(
            "  - { name: %-20s platform: %s }\n" % (p["name"] + ",", p["platform"]) for p in projects))
    return projects


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("verb", choices=["plan", "render", "up", "validate", "compose-files", "services",
                                     "required-by",
                                     "compose-services", "blueprints", "generations", "rollback",
                                     "apply", "enabled-apps", "set-state", "capability-provider",
                                     "serve-plan", "remote-get", "remote-set", "office-get", "office-set",
                                     "link-endpoints", "lang"])
    ap.add_argument("--capability", metavar="NAME",
                    help="capability-provider: the capability name to resolve")
    ap.add_argument("--app", metavar="ID", help="set-state: the app id to write")
    ap.add_argument("--state", metavar="DISPO", choices=list(DISPOSITIONS),
                    help="set-state: enabled | disabled | archived")
    ap.add_argument("--by", default="user", metavar="WHO",
                    help="set-state: provenance recorded with the entry (default: user)")
    ap.add_argument("--create", action="store_true",
                    help="set-state: append the entry if the app has none yet (install path)")
    ap.add_argument("--target-has", action="append", default=[], metavar="DEVICE",
                    help="set-state: a device of the machine this state is written FOR, when that is not this "
                         "one: a phone's office root built on a workstation (repeatable)")
    ap.add_argument("--json", action="store_true",
                    help="plan: print one JSON document (apps, remote, plan) instead of the table. "
                         "Diagnostics move to stderr, so stdout is the document and nothing else.")
    ap.add_argument("--for", dest="roots", action="append", metavar="APP",
                    help="services: root the closure at these app id(s) (repeatable or comma-separated). "
                         "Default: every enabled app in platform.state.yaml.")
    ap.add_argument("--exclude", action="append", metavar="SVC",
                    help="services: drop these compose services from the output (repeatable or "
                         "comma-separated). Trimming a lane stays possible, but stays VISIBLE.")
    ap.add_argument("--allow-shrink", metavar="REASON", default=None,
                    help="render/up/apply: this office really is smaller than its last generation — say why. "
                         "Without it a render that drops more than a third of those apps is REFUSED (DGO-3095). "
                         f"The environment variable {SHRINK_ENV} says the same thing.")
    ap.add_argument("--lang", metavar="CODE",
                    help="lang: the language to write into platform.state.yaml (he|en). Omit to print the "
                         "current one.")
    a = ap.parse_args()

    # compose-files: the ONE place that answers "which -f files are the stack?". Shell consumers
    # (dgo's dc(), scripts/lib.sh dcx()) read it, so a bare `docker compose` at the repo root —
    # which now sees only the shared-network declaration and zero services — never happens again.
    # Deliberately does not validate or resolve: it must stay usable while a manifest is broken.
    # set-state: THE write path for desired state, for shell callers. Python callers import
    # set_disposition() directly. Exists so dgo and packaging scripts stop carrying their own
    # regex copies of it — see the note on set_disposition().
    if a.verb == "set-state":
        if not a.app or not a.state:
            print("set-state needs --app <id> --state <enabled|disabled|archived>", file=sys.stderr)
            return 2
        try:
            changed = set_disposition(a.app, a.state, by=a.by, create=a.create, target_has=a.target_has)
        except ValueError as e:
            print(f"  ERROR {e}", file=sys.stderr)
            return 1
        if not changed:
            # A no-op is not a failure. Distinguish "no entry" (create it) from "already there":
            # an idempotent enable used to exit 1 with a message that read like a typo.
            have = current_disposition(a.app)
            if have is None:
                print(f"'{a.app}' not found in platform.state.yaml (use --create to add it)",
                      file=sys.stderr)
                return 1
            print(f"{a.app} is already {have} — nothing to change")
            return 0
        print(f"{a.app} -> {a.state} (by {a.by})")
        return 0

    # lang (DGO-971): THE write path for the office's language — `dgo lang` and the control plane's
    # /api/language. Before validation, like set-state: switching a language must not be blocked by an
    # unrelated manifest error, and it touches no app entry. With no --lang it says what the office is in.
    # Answered by this file alone; packaging/dgo hands the verb here (args.go).
    if a.verb == "lang":
        if a.lang is None:              # OMITTED says the language; an EMPTY code is a code, and is refused below
            st = load_state()
            code = state_language(st)
            declared = str((st or {}).get("language") or "").strip()
            print(f"language: {code}" + ("" if declared else "  (not declared: the default)"))
            for c, v in LANGUAGES.items():
                print(f"  {c}  {v['label_en']} / {v['label']}  {v['dir']}" + ("   <- active" if c == code else ""))
            return 0
        try:
            changed = set_language(a.lang, by=a.by)
        except (ValueError, OSError) as e:
            print(f"  ERROR {e}", file=sys.stderr)
            return 1
        print(f"language -> {a.lang.strip().lower()} (by {a.by})" if changed
              else f"language is already {a.lang.strip().lower()} — nothing to change")
        return 0

    # remote-get / remote-set: the `remote:` block for callers outside this process — the control
    # plane (which is how dgo-extend's projection reaches the file) and `dgo link project`. The block
    # is JSON on stdout / stdin; a refused block exits 1 with one sentence per reason on stderr.
    # office-get / office-set: the `office:` block for callers outside this process — the control
    # plane's /api/office, which the install wizard writes through. JSON out / JSON in, like the
    # remote pair, and for the same reason (a Hebrew name survives any stdout as \u escapes).
    if a.verb == "office-get":
        print(json.dumps(office_block()))
        return 0
    if a.verb == "office-set":
        raw = sys.stdin.read()
        if not raw.strip():
            print("  ERROR office-set reads the record as JSON on stdin and got nothing — nothing written",
                  file=sys.stderr)
            return 2
        try:
            fields = json.loads(raw)
        except ValueError as e:
            print(f"  ERROR the record is not JSON: {e}", file=sys.stderr)
            return 2
        changed, errs = set_office(fields, by=a.by)
        for e in errs:
            print("  -", e, file=sys.stderr)
        if errs:
            return 1
        print(json.dumps({"written": changed, "office": office_block()}))
        return 0

    if a.verb == "remote-get":
        # ASCII on purpose: this is read by a program, through whatever stdout the caller has. A
        # label with an emoji in it raised UnicodeEncodeError on a cp1255 console and printed nothing.
        print(json.dumps(remote_block()))
        return 0
    if a.verb == "remote-set":
        raw = sys.stdin.read()
        # NOTHING ON STDIN IS NOT AN EMPTY BLOCK. `[]` is how a caller says "no office gives this one
        # anything" and it takes the declaration away; an empty stdin is a caller whose upstream
        # failed. Reading the second as the first erased this office's whole remote block on
        # 2026-10-05 — `remote-get | remote-set`, with the reader dead on the encoding error above.
        if not raw.strip():
            print("  ERROR remote-set reads the block as JSON on stdin and got nothing — "
                  "nothing written (an empty block is the JSON `[]`)", file=sys.stderr)
            return 2
        try:
            block = json.loads(raw)
        except ValueError as e:
            print(f"  ERROR the block is not JSON: {e}", file=sys.stderr)
            return 2
        changed, errs = set_remote(block)
        for e in errs:
            print("  -", e, file=sys.stderr)
        if errs:
            return 1
        apps = sum(len(e.get("apps") or []) for e in block)
        if a.json:
            print(json.dumps({"written": changed, "apps": apps, "offices": len(block)}))
        else:
            print(f"remote: {apps} app(s) of {len(block)} office(s)" + ("" if changed else " — nothing to change"))
        return 0

    if a.verb == "required-by":
        # The enabled apps that cannot run without --app, as one JSON list (empty = nobody).
        known = load_catalog()
        if not a.app or a.app not in known:
            print("required-by needs --app <id> of an app that has a manifest", file=sys.stderr)
            return 2
        print(json.dumps(required_by(a.app, known, load_state())))
        return 0
    if a.verb == "compose-services":
        # The compose services ONE app declares — not `services`' resolved closure. The difference is
        # the point: stopping an app's closure stops the database it depends on. Used by apps/offices
        # when a declaration switches an app off and its containers must actually stop.
        if not a.app:
            print("compose-services needs --app <id>", file=sys.stderr)
            return 2
        cat = load_catalog()
        if a.app not in cat:
            print(f"unknown app '{a.app}'", file=sys.stderr)
            return 1
        for name in compose_services(cat[a.app]):
            print(name)
        return 0

    if a.verb == "compose-files":
        if not (GEN / "compose.yml").exists():
            print("not rendered — run: python3 platform/manager/reconcile.py render", file=sys.stderr)
            return 1
        for p in compose_files():
            print(p)
        return 0

    if a.verb == "render":
        sync_instances()                          # instances/ before the catalog that reads it (DGO-1920)
    cat, state = load_catalog(), load_state()
    errs, provided = validate(cat)
    errs = language_errors(state) + errs          # the state's one value validate() does not read
    if errs:
        print("MANIFEST VALIDATION FAILED:")
        for e in errs:
            print("  -", e)
        return 1
    if a.verb == "validate":
        print(f"OK — {len(cat)} manifest(s) valid; capabilities: {', '.join(sorted(provided)) or '(none)'}")
        return 0

    # serve-plan: what the `serve:` block in platform.state.yaml actually routes. The render is a
    # traefik file, so "what will the edge do" has to be answerable without reading traefik's YAML —
    # by a human, and by the phase-3 gate. Refusals go to stderr and the exit code says so, exactly
    # like `validate`: a plan that cannot be rendered is not a plan.
    if a.verb == "serve-plan":
        entries, serrs = serve.plan(state, cat)
        for e in serrs:
            print("  -", e, file=sys.stderr)
        if serrs:
            return 1
        print(json.dumps({"remote": serve.describe(entries, cat),
                          "tiles": serve.module_entries(entries, cat),
                          "aliases": sorted({f"{x['alias']}.{e['office']}"
                                             for e in entries for x in e["apps"]}),
                          "traefik": "platform-base/traefik/config/zz-serve.yaml",
                          "aliases_file": ".generated/remote.override.yml"},
                         ensure_ascii=False, indent=2))
        return 0

    # services: the DERIVED answer to "what must this lane start?". Diagnostics go to stderr so
    # stdout stays a clean word list, usable directly as
    #     SERVICES=$(python3 platform/manager/reconcile.py services --for indox)
    if a.verb == "generations":
        gens = _gen_dirs()
        if not gens:
            print("no generations yet — the first `render` archives the current .generated/")
            return 0
        for d in gens:
            n = len(list(d.rglob("*")))
            print(f"  {d.name}  {n:>4} file(s)")
        print(f"rollback with: reconcile.py rollback --for {gens[-1].name}")
        return 0

    if a.verb == "rollback":
        def csv(vals):
            return [x for v in (vals or []) for x in re.split(r"[,\s]+", v) if x]
        want = csv(a.roots)
        gens = _gen_dirs()
        if not gens:
            sys.exit("FATAL nothing to roll back to")
        gid = want[0] if want else gens[-1].name
        restore_generation(gid)
        print(f"rolled back .generated/ to generation {gid}")
        print("  compose files: " + " ".join(f"-f {p}" for p in compose_files()))
        print("  NOTE: this restores the rendered CONFIGURATION. Docker volumes are not "
              "rolled back — a schema migration stays migrated.")
        return 0

    if a.verb == "blueprints":
        # "which app owns which n8n workflow dir" — read from each manifest's `blueprints.n8n`,
        # NOT from a glob. The glob in the push hook could not tell an app's workflows from a
        # stray directory, could not respect platform.state.yaml enablement, and made the layer-2
        # n8n hook enumerate layer-3 app paths by hand. One TAB-separated `app_id<TAB>dir` per line
        # (stdout stays parseable; diagnostics go to stderr).
        def csv(vals):
            return [x for v in (vals or []) for x in re.split(r"[,\s]+", v) if x]
        want = set(csv(a.roots))
        # Enablement is the install state. A DISABLED app's automations must not be pushed (the one
        # exception, the engine's own, is below) — that is the whole "imported on enable, removed on
        # disable" contract, and a gallery app
        # that ships disabled would otherwise have its workflows imported by any full push.
        # An explicit --for still resolves (so `unpush --app X` can clean up after disabling X).
        # …and WHERE an app's workflows run is the app entry's `workflows` (workflows_here, DGO-945):
        # an app of a linked office whose workflows run here is pushed, an app of this office whose
        # workflows run in another office is not. Enablement is still asked first, even with --for:
        # a state it cannot read is refused here as it always was.
        # …and the workflow ENGINE's own automations (n8n's error handler, its process lock …) are part of
        # the engine: they follow it wherever it runs, pulled in as much as enabled (DGO-1001 — n8n, pulled
        # in by bina-ds and off in the state, never got its own on a fresh install). Any OTHER app the plan
        # only pulls in runs as a provider, and its automations stay off unless its own entry switches them
        # on (enabled, or `workflows: here`): chat pulling INDOX in for its API must not activate INDOX's
        # sixty-nine workflows (the second reader of DGO-1001; the HP's incident of 2026-10-11). A refused
        # plan pulls nothing in: its closure can name a provider only the refused plan pulls in.
        enabled = enabled_ids(state, cat)
        # `--for` names its apps and never asks who runs: it does not depend on the plan resolving either
        # (present, unpush, push-app and pull-app call it — the second reader of DGO-998)
        running, diags = resolve(cat, state) if not want else ([], [])
        engines = set() if any(lvl == "error" for lvl, _ in diags) else {
            aid for aid in running if any(c["name"] == "workflow" for c in cat[aid].get("capabilities", []))}
        runs = enabled | engines
        entries = state.get("apps") or {}
        rows = []
        for aid, app in sorted(cat.items()):
            bp = ((app.get("blueprints") or {}).get("n8n") or "").strip()
            if not bp:
                continue
            if want:
                if aid not in want:
                    continue
            elif not workflows_here(entries.get(aid), aid in runs):
                continue
            d = (app["_dir"] / bp).resolve()
            if not d.is_dir():
                print(f"  ERROR {aid}: blueprints.n8n -> {bp} is not a directory", file=sys.stderr)
                return 1
            # REPO-RELATIVE, always. An absolute Windows path ("C:/Users/...") does not glob in the
            # MSYS/Git-Bash shell the hooks run under, so the consumer prefixes ${REPO_ROOT} itself
            # and the same output works on Linux, WSL and Windows (gate G10).
            rows.append((aid, d.relative_to(REPO).as_posix()))
        if want:
            missing = want - {aid for aid, _ in rows}
            if missing:
                print("  ERROR no blueprints.n8n declared for: " + ", ".join(sorted(missing)),
                      file=sys.stderr)
                return 1
        for aid, rel in rows:
            print(f"{aid}\t{rel}")
        return 0

    # link-endpoints: {address an app declares: the linked office's door to it}, for the apps that do
    # not run here (link_endpoints). `dgo n8n push` rewrites the compiled workflows with it. "Runs
    # here" is the RESOLVED set — a provider another app pulls in runs although its own line says
    # disabled, and INDOX's calls to that office's n8n must stay in it. A remote plan that is refused
    # refuses this too: a push with the local names would import addresses that do not resolve.
    if a.verb == "link-endpoints":
        notes = []
        emap, errs = link_endpoint_map(cat, state, notes)
        for e in errs:
            print("  ERROR " + e, file=sys.stderr)
        for n in notes:
            print("  NOTE " + n, file=sys.stderr)
        if errs:
            return 1
        print(json.dumps(emap, indent=2, sort_keys=True))
        return 0

    # capability-provider: "which RUNNING app, if any, declares this capability?" — one app id on
    # stdout, or nothing (exit 1) if no running app provides it. RUNNING is the resolved closure: the
    # enabled apps AND the providers they pull in (DGO-993). The clean install of the public copy
    # (2026-10-22) ran n8n only because bina-ds pulls it in, so the enabled set had no `workflow`
    # provider: app-management skipped the agent's blueprints as "presence undeterminable" and the
    # agent came up with none of its workflows. Exists so layer 0 (dgo) can reach a
    # singleton service like the app-management control plane by the ROLE it plays (a capability
    # name — see platform-base/app-management/app.json's "control-plane" capability) instead of
    # hardcoding that app's id, which is exactly the app-specific knowledge G31 (layer0-lint) exists
    # to keep out of the CLI. Two running providers of the same capability is not resolved here by
    # guessing — ambiguity is reported and the caller gets nothing, same philosophy as plan()'s
    # provider selection above, just without the full binding/default_provider machinery this
    # narrow, read-only lookup does not need. It does not read `bindings:` either: a capability with
    # two running providers (`identity`, with authentik and forward-auth both running) is ambiguous
    # here even when the state binds one; no caller asks for such a capability today.
    if a.verb == "capability-provider":
        if not a.capability:
            print("capability-provider needs --capability <name>", file=sys.stderr)
            return 2
        # A refused plan answers nothing, as enabled-apps and services refuse it: the closure of a plan
        # with errors can name a provider that only the refused plan pulls in (the second reader, DGO-993).
        running, diags = resolve(cat, state)
        for lvl, m in diags:
            if lvl == "error":
                print("  ERROR " + m, file=sys.stderr)
        if any(lvl == "error" for lvl, _ in diags):
            return 1
        provs = sorted(aid for aid in running
                       if any(c["name"] == a.capability for c in cat[aid].get("capabilities", [])))
        if not provs:
            return 1
        if len(provs) > 1:
            print(f"  ERROR capability '{a.capability}' has {len(provs)} running providers "
                  f"({', '.join(provs)}) — ambiguous", file=sys.stderr)
            return 1
        print(provs[0])
        return 0

    # enabled-apps: "<root> <id>" per app the platform should be running, in resolve() order.
    # The compiler already answers this for its own rendering; exposing it lets dgo run each app's
    # own bring-up hook WITHOUT dgo knowing a single app id. That is what removed the
    # app-specific bootstrap functions (portainer's password file, traefik's acme.json, browser42's
    # digest warning) from the CLI: an app's tooling belongs in the app's folder, and the CLI's job
    # is to invoke it generically.
    if a.verb == "enabled-apps":
        order, diags = resolve(cat, state)
        for lvl, m in diags:
            if lvl == "error":
                print("  ERROR " + m, file=sys.stderr)
        if any(lvl == "error" for lvl, _ in diags):
            return 1
        for aid in order:
            app = cat.get(aid) or {}
            d = app.get("_dir")
            if not d:
                continue
            print(f"{pathlib.Path(d).parent.name} {aid}")
        return 0

    if a.verb == "services":
        def csv(vals):
            return [x for v in (vals or []) for x in re.split(r"[,\s]+", v) if x]
        order, diags = resolve(cat, state, roots=csv(a.roots) or None)
        for lvl, m in diags:
            print(("  ERROR " if lvl == "error" else "  info  ") + m, file=sys.stderr)
        if any(lvl == "error" for lvl, _ in diags):
            print("RESOLVE FAILED", file=sys.stderr)
            return 1
        # the parts the office does not run are no lane's (DGO-2542): a lane brings up what the office compiles — so a
        # part that comes on for what it serves is judged by the office's whole plan, where the app that uses it may be
        # outside these roots. Asked only where a part of the closure serves anything; a whole plan that cannot be had
        # leaves the closure's own.
        whole = order
        if csv(a.roots) and any(p.get("serves") for aid in order for p in app_parts(cat[aid])):
            try:
                whole = resolve(cat, state)[0]
            except Exception:
                whole = order
        off = [s for d in parts_off_services(cat, order, running_parts(cat, state, whole)[1]).values() for s in d]
        print(" ".join(lane_services(cat, order, csv(a.exclude), off)))
        return 0

    order, diags = resolve(cat, state)
    hard = [m for lvl, m in diags if lvl == "error"]
    # `--json` makes stdout a DOCUMENT, so everything that is a human note moves to stderr. A caller
    # that pipes this into `jq` must never have to strip a diagnostics line first.
    diag_out = sys.stderr if a.json else sys.stdout
    for lvl, m in diags:
        print(("  ERROR " if lvl == "error" else "  info  ") + m, file=diag_out)
    if hard:
        print(f"RESOLVE FAILED — {len(hard)} error(s)", file=diag_out)
        return 1

    if a.verb == "plan":
        # The apps THIS office shows — its own and its linked offices' — are the first thing the
        # command answers, because that is the question it is asked (`dgo apps list`). The plan
        # (start order + the file `apply` consumes) is still written and still printed below.
        served, serrs = serve.plan(state, cat)
        rows = app_rows(cat, order, served)
        remote = [{"office": e["office"], "label": e["label"], "link": e["link"],
                   "address": e["address"], "commit": e["commit"],
                   "apps": [x["alias"] for x in e["apps"]]} for e in served]
        for e in serrs:
            print("  ERROR " + e, file=sys.stderr)
        if serrs:
            print(f"REMOTE PLAN REFUSED — {len(serrs)} error(s); `render` would refuse too", file=sys.stderr)
            if a.json:
                print(json.dumps({"error": "remote plan refused", "errors": serrs,
                                  "apps": rows, "remote": remote}, ensure_ascii=False, indent=2))
            return 1
        pid, digest = write_plan(cat, state, order, diags)
        # WHAT NOBODY SWITCHED ON AND IS RUNNING ANYWAY (DGO-108). An enabled app may REQUIRE a
        # capability an optional app provides, and the compiler keeps that provider's containers in
        # the office whatever its own line says (drive requires supabase's object store: measured,
        # and the reason that preference is a live one). So the cost of a decision is not the app
        # that was switched on — it is that app PLUS the ones it drags in, and this is the one place
        # a person sees them together. `pulled` is the compiler's own diagnostic, never inferred.
        pulled = []
        for lvl, m in diags:
            if lvl != "info" or "pulled in as provider" not in m:
                continue
            provider, _, rest = m.partition(": pulled in as provider of ")
            cap, _, consumer = rest.partition(" for ")
            pulled.append((provider.strip(), cap.strip().strip("'"), consumer.strip()))
        pulled.sort()
        # Printed for a human, so it is repo-relative when it can be — and a caller that pointed
        # PLANS somewhere else (a test with a temporary state) gets the path it actually wrote.
        try:
            plan_file = (PLANS / (pid + ".yaml")).relative_to(REPO).as_posix()
        except ValueError:
            plan_file = str(PLANS / (pid + ".yaml"))
        if a.json:
            print(json.dumps({"apps": rows, "remote": remote,
                              "offices": [r["office"] for r in remote],
                              "enabled": order,
                              # Machine-readable beside the human section: who is running because
                              # another app needs them, and what each one declares it costs.
                              "pulled_in": [{"app": p, "capability": c, "for": f,
                                             "mem": ((cat.get(p) or {}).get("resources") or {}).get("memory") or ""}
                                            for p, c, f in pulled],
                              "local_apps": sum(1 for r in rows if r["office"] == LOCAL_OFFICE),
                              "remote_apps": sum(1 for r in rows if r["office"] != LOCAL_OFFICE),
                              "plan": {"id": pid, "file": plan_file, "inputs_digest": digest}},
                             ensure_ascii=False, indent=2))
            return 0
        print(f"apps — {len(rows)} row(s): {len(order)} of this office"
              + (f", and {len(remote)} linked office(s): "
                 + ", ".join(f"{e['office']} ({len(e['apps'])})" for e in remote) if remote else ""))
        print_app_rows(rows)
        if pulled:
            print("\n  pulled in by another app — their own line does not switch them on:")
            for provider, cap, consumer in pulled:
                mem = ((cat.get(provider) or {}).get("resources") or {}).get("memory") or "—"
                print(f"    {provider:18s} {mem:>7s}   ← provides {cap} for {consumer}")
        print(f"\nplan {pid} written -> {plan_file}")
        print(f"  inputs digest : {digest}")
        print(f"  apps          : {len(order)}")
        print(f"  start order   : {' -> '.join(order) or '(none)'}")
        print(f"apply it with: reconcile.py apply --for {pid}")
        return 0

    if a.verb == "apply":
        def csv(vals):
            return [x for v in (vals or []) for x in re.split(r"[,\s]+", v) if x]
        want = csv(a.roots)
        have = _plan_ids()
        if not have:
            sys.exit("FATAL no plan to apply — run `reconcile.py plan` first")
        pid = want[0] if want else have[-1]
        f = PLANS / f"{pid}.yaml"
        if not f.is_file():
            sys.exit(f"FATAL no plan '{pid}' (have: {', '.join(have)})")
        doc = read_yaml(f.read_text(encoding="utf-8")) or {}
        now = inputs_digest(cat, state)
        if doc.get("inputs_digest") != now:
            sys.exit(f"FATAL plan {pid} is STALE — it was made against inputs {doc.get('inputs_digest')} "
                     f"but the catalog/state is now {now}. Applying it would do something other than "
                     f"what it says. Re-run `reconcile.py plan`.")
        if list(doc.get("start_order") or []) != list(order):
            sys.exit(f"FATAL plan {pid} resolves differently now — refusing to apply.")
        migrated = render(cat, order, state, allow_shrink=shrink_reason(a.allow_shrink))
        print(f"applied plan {pid} — rendered {len(migrated)} app(s)")
        print("  compose files: " + " ".join(f"-f {p}" for p in compose_files()))
        return 0

    migrated = render(cat, order, state, allow_shrink=shrink_reason(a.allow_shrink))
    print(f"rendered .generated/compose.yml — {len(migrated)} app(s) from apps/ + platform-base/")
    print("  compose files: " + " ".join(f"-f {p}" for p in compose_files()))
    if a.verb == "up":
        argv = ["docker", "compose"]
        for p in compose_files():
            argv += ["-f", p]
        argv += ["--project-directory", str(REPO), "up", "-d", "--remove-orphans"]
        return subprocess.call(argv, cwd=REPO)
    return 0


def render_agent_context(cat, order, served=None, entries=None):
    """Compile the ENABLED apps' briefs into the one file the office agent reads every session.

    The problem this solves: the agent's prompt used to name apps by hand — one paragraph about
    `computers` inside the persona, and nothing about the next app at all. That is a list living in
    the wrong owner's file, so it can only ever be as current as the last person who remembered to
    edit it. Same disease as console's hand-written tiles and connections' hand-written secret
    manifest, and the same cure: the app DECLARES (`agent.context` → a Markdown file it owns) and
    the compiler renders it. Install an app and its brief appears on the agent's next turn; disable
    it and the brief leaves with it; there is no second list to keep in step.

    The rendered file is NOT a substitute for the app's own documentation — it is the minimum the
    agent needs to know the app EXISTS, what it is for, and which door to knock on. Everything the
    manifest already states mechanically (capability name, interface, endpoint, ops, the tile, the
    secrets it needs) is printed from the manifest, so a brief that repeats it is spending prompt
    budget on a copy. What only the brief can say: what the app is FOR, its vocabulary, its traps.

    Reads (never writes) the app's own file, so the app remains the author. A brief that vanished
    between validate and render renders as a loud placeholder rather than silently dropping the app.

    An app this office uses THROUGH a linked office is listed too (DGO-2822): its entry names the
    office (`linked:`, linked_from) and that office publishes it in the served plan. Its title says
    that office and its endpoint is the link door, `http://<alias>.<office>:<link_port>` as
    link_endpoints builds it. Without it the HP's index had no mail (mail runs on vps1), and Azaria
    searched the checkout before he sent one: 37.7 s and 9 commands, measured 2026-12-03.
    """
    reg = GEN / "registry"
    reg.mkdir(parents=True, exist_ok=True)

    # {(office, app): that office's first door to it}, in the plan's order: its tiles, then its link doors
    doors = {}
    for e in served or []:
        for app in list(e["apps"]) + list(e.get("services") or []):
            doors.setdefault((e["office"], app["app"]),
                             f"http://{app['alias']}.{e['office']}:{e.get('link_port') or app['port']}")
    picks = [(aid, None) for aid in order]
    for aid in sorted(cat):
        office = linked_from((entries or {}).get(aid))
        if aid not in order and (office, aid) in doors:
            picks.append((aid, (office, doors[(office, aid)])))

    rows = []
    for aid, far in picks:
        a = cat[aid]
        rel = ((a.get("agent") or {}).get("context") or "").strip()
        if not rel:
            continue
        p = a["_dir"] / rel
        try:
            text = p.read_text(encoding="utf-8").strip()
            if len(text.encode("utf-8")) > MAX_BRIEF_BYTES:   # validate() warned; the prompt pays the budget only
                text = (text.encode("utf-8")[:MAX_BRIEF_BYTES].decode("utf-8", "ignore").rstrip()
                        + f"\n\n[… cut at the {MAX_BRIEF_BYTES}-byte budget — the rest is in apps/{aid}/{rel}]")
        except OSError:
            text = (f"!!! This app declares agent.context '{rel}' but the file is unreadable. "
                    f"Run `python3 platform/manager/reconcile.py validate` before trusting anything "
                    f"here — the app is installed and the agent has NOT been told how to operate it.")
        rows.append(((a.get("agent") or {}).get("order", 100), aid, a, rel, text, far))
    rows.sort(key=lambda r: (r[0], r[1]))

    head = [
        "# יישומי הלשכה — מה מותקן ואיך מתפעלים כל אחד",
        "",
        "<!-- GENERATED by platform/manager/reconcile.py from every ENABLED app's `agent` block.",
        "     DO NOT EDIT — edit the app's own brief (apps/<id>/AGENT.md, named in its app.json).",
        "     Regenerate with: python3 platform/manager/reconcile.py render -->",
        "",
        "This is the deployment's own answer to \"what is installed, and how do I drive it\": one",
        "section per ENABLED app, written by the app itself. It is compiled from app.json +",
        "platform.state.yaml, so an app that is not listed here is NOT installed — do not invent it,",
        "and do not carry instructions for one from an earlier session.",
        *([
            "An app titled «(דרך <office>)» does NOT run here: it runs in that linked office of the company",
            "(`linked:` in platform.state.yaml), and this office uses it through the door its section names.",
        ] if any(r[5] for r in rows) else []),
        "",
        "How to use an app (the pattern every app follows):",
        "- Its capability is declared in app.json: name, interface (e.g. `drive.v1`), its in-network",
        "  endpoint on `traefik-network` (e.g. `http://drive:8975`) and the ops it must serve. Call the",
        "  ops over HTTP at that endpoint — never reach into another app's volume, database or files.",
        "- `GET <endpoint>/manifest` is the LIVE contract of a service app: protocols it can connect,",
        "  its ops, its capabilities and its current state. When this file and `/manifest` disagree,",
        "  `/manifest` is right.",
        "- `GET <endpoint>/connections` lists the ACCOUNTS (instances) it holds, and",
        "  `POST <endpoint>/connections/select` chooses the active one. Accounts themselves live in the",
        "  credential plane (`connections`, `http://connections:8990`), never in the app's own config.",
        "- The owner-facing UI is at `/a/<alias>/` on the console host; its connect wizard is built",
        "  from `GET <endpoint>/providers`.",
        "- Anything that needs a machine OUTSIDE the platform (the host, a remote server) goes through",
        "  the `computers` app; anything needing a SECRET goes through the account the app already",
        "  holds — never ask the owner to paste a key into a command line.",
        "",
        f"{len(rows)} app(s) with a brief: "
        + (", ".join(f"`{r[1]}`" for r in rows) if rows else "(none)"),
        "",
    ]

    def titled(a, aid, far):
        """The app's Hebrew title; one used through a linked office says that office."""
        he = (a.get("title") or {}).get("he")
        return f"{he or aid} (דרך {far[0]})" if far else he

    body = []
    for _, aid, a, rel, text, far in rows:
        title = titled(a, aid, far) or aid
        lines = ["", f"## {title} — `{aid}` (layer {a.get('layer')})"]
        if far:
            # its own addresses, UI and secrets are the serving office's: only its door is this office's
            lines.append(f"- runs in the linked office `{far[0]}`, not here: its door from this office → `{far[1]}`")
        caps = a.get("capabilities") or []
        for c in caps:
            bits = [f"capability `{c.get('name')}`"]
            if c.get("type"):
                bits.append(f"({c['type']}" + (f", {c['interface']}" if c.get("interface") else "") + ")")
            if c.get("endpoint") and not far:
                bits.append(f"→ `{c['endpoint']}`")
            ops = list(c.get("required_ops") or []) + [f"{o}?" for o in (c.get("optional_ops") or [])]
            if ops:
                bits.append("ops: " + ", ".join(f"`{o}`" for o in ops))
            lines.append("- " + " · ".join(bits))
        for r in ([] if far else (a.get("routing") or [])):
            m = r.get("module") or {}
            if m.get("alias") and m.get("embed", True) is not False:
                lines.append(f"- UI: `/a/{m['alias']}/` on the console host")
        reqs = [] if far else [c["id"] for c in (a.get("connections") or []) if c.get("id")]
        if reqs:
            lines.append("- secrets/connections it requires: " + ", ".join(f"`{c}`" for c in reqs))
        lines.append("")
        lines.append(text)
        body += lines

    # which office and machine the agent runs on (DGO-3636), before the apps: the index said what is installed, never where
    where = where_you_run()
    md = "\n".join(head + where["text"].split("\n") + body) + "\n"
    write(reg / "agent-context.md", md)

    # The same content, structured, for a consumer that wants the pieces rather than the prose
    # (bina-ds renders its index from this, `where.text` as it is; the console can show which apps briefed the
    # agent). One compiler pass, two spellings of one fact.
    write(reg / "agent-context.json", json.dumps({
        "generated_by": "platform/manager/reconcile.py",
        "where": where,
        "apps": [{"id": aid, "title": titled(a, aid, far),
                  "layer": a.get("layer"), "file": rel,
                  "capabilities": a.get("capabilities") or [],
                  "endpoint": far[1] if far else next((c.get("endpoint") for c in (a.get("capabilities") or [])
                                                       if c.get("endpoint")), None),
                  "brief": text, **({"linked": far[0]} if far else {})} for _, aid, a, rel, text, far in rows],
    }, indent=2, ensure_ascii=False) + "\n")
    return len(rows)


# ── the office's vault (DGO-1642) ───────────────────────────────────────────────────────────────
#
# Obsidian is the app the owner calls «האפליקציה ברירת מחדל לקונטקסט»: the thing a session reads
# first. So a vault that is right on day one and stale on day thirty is worse than an empty one,
# because an agent believes it. The cure is the one this compiler already proved for the agent's
# briefs (render_agent_context above): the app DECLARES what a vault holds, and the compiler renders
# it — never a hand-maintained copy, never a "starter folder" somebody remembers to update.
#
# Three properties are the whole design, and the tests in platform/manager/test_vault.py are exactly
# these three:
#
#   1. DERIVED AND DETERMINISTIC. Same declarations in, byte-identical notes out — no clock, no
#      ordering by dict iteration. A diff under .generated/vault/ is therefore always a real change.
#      The vault's AGE is kept on the vault side (by the sync), where a fact about a copy belongs.
#   2. SCOPED, FAILING CLOSED. `scope: herd` notes (the business's own offices: their machines,
#      addresses and every security finding) render only where DGO_OFFICE_ID is one of
#      apps/computers/herd.yaml's `offices:`. An absent id, an unmatched id, or an unreadable herd
#      file each mean "office only" — a client office must never hold another office's posture.
#   3. NO SECRET. Only the deployment's PUBLIC identity is read from .env (its name and its office
#      id). Nothing here opens a vault, a database or another app's volume.
#
# The compiler writes into .generated/vault/; carrying it into the vault *folder* is the app's own
# hook (apps/obsidian/hooks/prepare → vault-sync.sh), which is also why nothing here knows what a
# docker volume is.
VAULT_MANIFEST = "apps/obsidian/vault.yaml"


def _vault_manifest():
    """The declaration, or None — and None is a readable state, not a crash: an office without the
    app gets no vault render, and `validate` is what tells a person the file is broken."""
    p = REPO / VAULT_MANIFEST
    if not p.is_file():
        return None
    try:
        man = read_yaml(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return None
    return man if isinstance(man, dict) else None


def _herd_office_ids():
    """The ids under `offices:` in apps/computers/herd.yaml, or an empty set.

    Read as text with a narrow reader rather than by loading the file: the only question here is
    "is this machine one of the business's own", and a herd file that does not parse must answer NO
    (a client office rendered from a broken file is the failure this function exists to prevent).
    """
    p = REPO / "apps" / "computers" / "herd.yaml"
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return set()
    ids, inside = set(), False
    for line in lines:
        if re.match(r"^offices:\s*$", line):
            inside = True
            continue
        if inside:
            if re.match(r"^\S", line) and not line.startswith("#"):
                break                                   # a new top-level key ends the block
            m = re.match(r"^  ([a-z0-9][a-z0-9._-]*):\s*$", line)
            if m:
                ids.add(m.group(1))
    return ids


# an office's id or alias, and its WireGuard public key (32 bytes, base64: what every pairing shows; never a secret)
HERD_NAME = re.compile(r"[a-z0-9][a-z0-9._-]*")
# A–Z to a–z and nothing else: where_you_run() folds the case of an office's id and herd name with it, as the Go twin
# can fold exactly (str.lower() makes a final Σ ς, which Go's ToLower never does)
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
WG_PUBLIC_KEY = re.compile(r"[A-Za-z0-9+/]{43}=")
#: how critical an office of the herd is (herd.yaml `tier`, DGO-4045): what its silence means to who reads it
HERD_TIERS = ("base", "extra", "other")


#: a client's link door as herd.yaml writes it: an office's doors are labels on its one address (link., console.)
CLIENT_DOOR = re.compile(r"https://link\.([a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+)/?")
#: an office of the herd's own console on the internet, as its `offices:` line writes it (`console:`): a bare host
CONSOLE_HOST = re.compile(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+")


def herd_offices():
    """computers' registry of the herd (DGO-1800): {"offices": {id: {"wg_public_key", "aliases", "tier"}}, "keys":
    every office's key, sorted, "consoles": {an office's id or alias: its own console's host}} — the last from
    an `offices:` line's `console` (DGO-4754) and each `clients:` line's `door`, for the console's `/go/<app>.<office>`
    of an office whose screen is not here (DGO-4559); the public copy ships no `clients:`, so a client's own office compiles none. `tier` is one of HERD_TIERS, `other` where the file says none or something else.
    A door read from an office whose pair key is in `keys` is the owner's own and keeps the whole view; any other
    linked office is narrowed to what this office gives it (computers' half).

    By the KEY, never by a name: herd.yaml says an office is the herd's «only when its own key is the one written
    here, never by its name alone (a client's machine may be called `portable`)» — as dgo-extend's give.py
    matches. Ids and aliases are carried for the reader, not as identity. herd.yaml is read as YAML (as safe_load
    reads it — a duplicate key is its last), and fails closed: a file that cannot be read gives no office, and an
    office without a well-formed key is none of the herd's — so every linked office is narrowed.
    """
    try:
        doc = read_yaml((REPO / "apps" / "computers" / "herd.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        doc = None
    offices = doc.get("offices") if isinstance(doc, dict) else None
    out, consoles = {}, {}
    for oid, o in (offices.items() if isinstance(offices, dict) else ()):
        key = o.get("wg_public_key") if isinstance(o, dict) else None
        if not (isinstance(oid, str) and HERD_NAME.fullmatch(oid) and isinstance(key, str)
                and WG_PUBLIC_KEY.fullmatch(key)):
            continue
        aliases = o.get("aliases") if isinstance(o.get("aliases"), list) else []
        named = []
        for a in aliases:
            if isinstance(a, str) and HERD_NAME.fullmatch(a) and a not in named:
                named.append(a)
        tier = o.get("tier")
        out[oid] = {"wg_public_key": key, "aliases": named,
                    "tier": tier if isinstance(tier, str) and tier in HERD_TIERS else "other"}
        host = o.get("console")
        if isinstance(host, str) and CONSOLE_HOST.fullmatch(host):
            for name in [oid, *named]:
                consoles.setdefault(name, host)
    clients = doc.get("clients") if isinstance(doc, dict) else None
    for cid, c in (clients.items() if isinstance(clients, dict) else ()):
        door = c.get("door") if isinstance(c, dict) else None
        m = CLIENT_DOOR.fullmatch(door) if isinstance(door, str) else None
        if not (m and isinstance(cid, str)):
            continue
        for name in [cid, *(c["aliases"] if isinstance(c.get("aliases"), list) else [])]:
            if isinstance(name, str) and HERD_NAME.fullmatch(name) and name not in out:
                consoles.setdefault(name, "console." + m.group(1))
    return {"offices": out, "keys": sorted({o["wg_public_key"] for o in out.values()}), "consoles": consoles}


def where_you_run():
    """Which office and machine this is, for the agent that runs on it (DGO-3636, the owner's msg 5735: «המחשב הלבן זה
    המחשב שאתה רץ עליו»). Asked about «המחשב הלבן», Azaria did not know it is the machine it runs on: its index said
    what is installed and never where. {"office", "herd_office", "names", "text"}: this office's own id
    (`DGO_OFFICE_ID`), the herd's office it is in apps/computers/herd.yaml, every name people call that machine (its
    label in both languages, its id, its aliases), and the index's section that says so.

    By the rule .env.ex declares for these two keys and scripts/herd_enable_guard.py applies (the WireGuard key that
    makes an office the herd's lives in dgo-extend's volume, never read here): `DGO_OFFICE_ID` says which row of the
    herd is this machine — an id under the file's `offices:` or one of its aliases (HERD_NAME), ASCII letters in any case —
    and an office whose `DGO_HERD` names a herd other than the file's own `herd:` is none of these, whatever it is
    called (the public release ships this file); an empty `DGO_HERD` is counted in. Case is folded for ASCII letters
    alone, so the Go twin folds alike. Only the deployment's PUBLIC identity is read from .env; a herd file that cannot
    be read names no office, and an office with no id is told so rather than given a guess."""
    me = (_envfile_value("DGO_OFFICE_ID") or "").strip()
    try:
        doc = read_yaml((REPO / "apps" / "computers" / "herd.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        doc = None
    doc = doc if isinstance(doc, dict) else {}
    herd = doc["herd"].strip() if isinstance(doc.get("herd"), str) else ""
    declared = (_envfile_value("DGO_HERD") or "").strip()
    other = bool(me and declared and herd and declared.translate(ASCII_LOWER) != herd.translate(ASCII_LOWER))
    offices = doc.get("offices") if isinstance(doc.get("offices"), dict) else {}
    found, labels, names = None, [], []
    if me and not other:
        for oid, o in offices.items():
            if not (isinstance(oid, str) and HERD_NAME.fullmatch(oid) and isinstance(o, dict)):
                continue
            aliases = o.get("aliases") if isinstance(o.get("aliases"), list) else []
            ids = [oid] + [a for a in aliases if isinstance(a, str) and HERD_NAME.fullmatch(a)]
            if me.translate(ASCII_LOWER) not in ids:
                continue
            label = o.get("label")
            for s in ([label.get("he"), label.get("en")] if isinstance(label, dict) else [label]):
                if isinstance(s, str) and s.strip() and s.strip() not in labels:
                    labels.append(s.strip())
            for n in labels + ids:
                if n not in names:
                    names.append(n)
            found = oid
            break
    lines = ["## איפה אתה רץ — where you run", ""]
    if not me:
        lines.append("- This office declares no herd id (`DGO_OFFICE_ID` in .env is empty), so which machine you run on"
                     " is not known here — do not guess it.")
    elif other:
        lines.append(f"- This office's herd id is `{me}` (`DGO_OFFICE_ID` in .env), and it declares the herd «{declared}»"
                     f" (`DGO_HERD`), not apps/computers/herd.yaml's «{herd}»: it is none of that file's offices, so no"
                     " other name for this machine is known here.")
    elif found is None:
        lines.append(f"- This office's herd id is `{me}` (`DGO_OFFICE_ID` in .env). It is not one of the herd's offices"
                     " in apps/computers/herd.yaml, so no other name for this machine is known here.")
    else:
        named = (f", named «{labels[0]}»" + (f" ({labels[1]})" if len(labels) > 1 else "")) if labels else ""
        lines += [f"- This office's herd id is `{me}` (`DGO_OFFICE_ID` in .env): the herd's office `{found}` in"
                  f" apps/computers/herd.yaml{named}.",
                  f"- The names people call this machine: {' · '.join(names)} — whoever says one of them means the"
                  " machine you run on."]
    return {"office": me, "herd_office": found, "names": names, "text": "\n".join(lines)}


def _this_office_is_in_the_herd():
    office_id = (_envfile_value("DGO_OFFICE_ID") or "").strip()
    return bool(office_id) and office_id in _herd_office_ids()


def _vault_front_matter(source, sha16, body=None):
    """The marker that makes a note the compiler's: a sync may rewrite it, a person may not lose it
    unknowingly. `source_sha` is the SOURCE's — so a reader can tell which revision of a doc this is,
    and it does not change when the note is merely re-rendered."""
    lines = ["---", "generated: true", f"source: {source}", f"source_sha: {sha16}"]
    if body is not None:
        lines.append(f"lines: {body}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def _vault_note_from_file(repo, rel):
    """(text, source_rel, sha256) for a declared source, or a LOUD placeholder when it is missing.

    A vanished source is not a gap to skip quietly: the note stays, says what is missing and how to
    fix it, and the reason is on the page the reader was about to trust. `render_agent_context`
    makes the same call for a missing brief, for the same reason.
    """
    p = repo / rel
    try:
        raw = p.read_bytes()
    except OSError:
        text = (f"# ⚠ המקור של הפתק הזה חסר\n\n"
                f"הכספת מצהירה על `{rel}` (apps/obsidian/vault.yaml), והקובץ הזה אינו בריפו.\n\n"
                f"אל תסתמך על הפתק הזה: הוא לא מעודכן. תקן את `{VAULT_MANIFEST}` או את הקובץ, "
                f"והרץ `./dgo obsidian sync`.\n")
        return (_vault_front_matter(rel, "missing") + text, rel, "missing")
    body = raw.decode("utf-8", errors="replace")
    sha = hashlib.sha256(raw).hexdigest()
    nlines = body.count("\n") + (0 if body.endswith("\n") else 1)
    return (_vault_front_matter(rel, sha[:16], nlines) + body, rel, sha)


def _vault_office_identity():
    """The deployment's PUBLIC identity — the two env facts a person may read in a note.

    Deliberately a two-key allowlist, not "whatever .env says": the vault is copied, shown and read by
    agents, so the compiler names exactly what it is allowed to learn from that file. A test plants a
    secret in a temporary .env and asserts it reaches nothing (test_vault.py).
    """
    return {
        "name": (_envfile_value("DEPLOYMENT_NAME") or "").strip() or "office",
        "office_id": (_envfile_value("DGO_OFFICE_ID") or "").strip(),
        "domain": (_envfile_value("DEPLOYMENT_DOMAIN") or "").strip() or "localhost",
    }


def _vault_apps_index(cat, order):
    """[(aid, title, brief_text)] for the ENABLED apps, in the compiler's own order."""
    rows = []
    for aid in order:
        a = cat.get(aid) or {}
        rel = ((a.get("agent") or {}).get("context") or "").strip()
        if not rel:
            continue
        try:
            text = (a["_dir"] / rel).read_text(encoding="utf-8").strip()
            sha = hashlib.sha256((a["_dir"] / rel).read_bytes()).hexdigest()
        except OSError:
            text = (f"!!! `{aid}` declares agent.context '{rel}' but the file is unreadable — the app "
                    f"is installed and this note cannot tell you how to operate it.")
            sha = "missing"
        rows.append((aid, (a.get("title") or {}).get("he") or aid, text, rel, sha, a))
    return rows


def _vault_diagrams(repo):
    """One note per archify source: the title it declares, its type, and the office's own tile."""
    out = []
    d = repo / "apps" / "archify" / "diagrams"
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            src = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        meta = src.get("meta") or {}
        title = (meta.get("title") or p.stem).strip()
        kind = (src.get("diagram_type") or "").strip()
        out.append((p.name, title, kind, p.relative_to(repo).as_posix()))
    return out


def _vault_start_note(identity, herd, declared, app_rows, diagram_rows):
    """«00 - START HERE» — the one note that is always the compiler's, and the map of the rest."""
    name = identity["name"]
    lines = [
        "# 00 — מתחילים כאן",
        "",
        f"זו הכספת של לשכה דיגיטלית **{name}**"
        + (f" (מזהה העדרי: `{identity['office_id']}`)" if identity["office_id"] else "")
        + ".",
        "",
        "היא **נבנית מהריפו בכל `dgo run`** ואינה נכתבת ביד: כל פתק שכתוב בו `generated: true`"
        " בהתחלה מגיע מהמקור שכתוב בו, ומתעדכן מעצמו. אל תערוך פתקים כאלה — ערוך את המקור.",
        "",
        "## לאן כותבים אדם וסוכן",
        "",
        "| תיקייה | של מי | מה קורה לה בסינכרון |",
        "|---|---|---|",
        "| `Office/`, `Architecture/`, `Apps/`, `Herd/`, `00 - START HERE.md` | המקמפל | נכתב מחדש מהמקור |",
        "| `Notes/`, `Projects/`, `Sessions/`, `Memory/`, `_Hooks/`, `Operatives/` | שלך | לא נוגעים בה לעולם |",
        "",
        "הפתקים שמקורם נעלם אינם נמחקים: הם נשארים ומסומנים ברשימה ב-`.office/stale.txt`.",
        "",
        "## סדר הקריאה",
        "",
    ]
    for i, (to, title) in enumerate(declared, 1):
        lines.append(f"{i}. [[{to}]] — {title}")
    if herd:
        lines += ["", "### העדר (המשרדים של העסק עצמו)", ""]
        for to, title in herd:
            lines.append(f"- [[{to}]] — {title}")
    lines += ["", "## היישומים שמותקנים בלשכה הזו", ""]
    for aid, title, *_ in app_rows:
        lines.append(f"- [[Apps/{aid}.md]] — {title}")
    if not app_rows:
        lines.append("- (אין יישום עם בריף בלשכה הזו)")
    if diagram_rows:
        lines += ["", "## הארכיטקטורה, כציור", "",
                  "הציורים החיים נפתחים בלשכה עצמה ב-`/a/archify/`; הפתקים כאן מפנים אליהם.", ""]
        for fname, title, kind, rel in diagram_rows:
            lines.append(f"- [[Architecture/ציור — {fname.removesuffix('.json')}.md]] — {title} ({kind})")
    lines += [
        "",
        "## מה שהכספת הזו אינה מכילה",
        "",
        "הרשימה המלאה היא `excluded:` ב-`apps/obsidian/vault.yaml`, ו-`./dgo obsidian sync` מדפיס"
        " אותה. העיקרון: זהו תיעוד-הכוונה של הלשכה, לא ארכיון שלה — מסמכי מחקר, דוחות תאריך,"
        "תוכניות ופתקי עבודה נשארים בריפו.",
        "",
    ]
    return "\n".join(lines)


def render_vault(cat, order):
    """Compile the office's vault (`.generated/vault/`) from declarations. Returns a small report.

    Called from render() after the agent context, for the same reason: both are "what the agent reads
    first", and both are derived from what the office actually has installed.
    """
    out = GEN / "vault"
    man = _vault_manifest()
    if man is None:
        # No declaration, no vault. An office without apps/obsidian/vault.yaml gets NOTHING rather than
        # a guess — and the gate (scripts/refactor/vault-sources-lint.py) is what says so out loud.
        if out.exists():
            for p in sorted(out.rglob("*"), reverse=True):
                p.unlink() if p.is_file() else p.rmdir()
            out.rmdir()
        return {"notes": 0, "apps": 0, "herd": False, "declared": 0}

    in_herd = _this_office_is_in_the_herd()
    identity = _vault_office_identity()
    app_rows = _vault_apps_index(cat, order)
    diagram_rows = _vault_diagrams(REPO)
    want = {}                                  # rel path -> note text

    # 1. the declared documents, verbatim, with the source's own fingerprint in the front-matter
    declared = []
    for row in (man.get("notes") or []):
        to, frm = (row or {}).get("to"), (row or {}).get("from")
        if not to or not frm:
            continue
        text, rel, _ = _vault_note_from_file(REPO, str(frm))
        want[to] = text
        declared.append((to, (row.get("title") or frm).strip()))

    herd = []
    if in_herd:
        for row in (man.get("herd_docs") or []):
            to, frm = (row or {}).get("to"), (row or {}).get("from")
            if not to or not frm:
                continue
            text, rel, _ = _vault_note_from_file(REPO, str(frm))
            want[to] = text
            herd.append((to, (row.get("title") or frm).strip()))

    # 2. one note per ENABLED app — the contract the app already writes for itself
    if "apps" in (man.get("generated") or []):
        for aid, title, text, rel, sha, a in app_rows:
            head = [f"# {title} — `{aid}`", ""]
            caps = a.get("capabilities") or []
            for c in caps:
                bits = [f"capability `{c.get('name')}`"]
                if c.get("endpoint"):
                    bits.append(f"→ `{c['endpoint']}`")
                head.append("- " + " · ".join(bits))
            for r in (a.get("routing") or []):
                m = r.get("module") or {}
                if m.get("alias") and m.get("embed", True) is not False:
                    head.append(f"- UI: `/a/{m['alias']}/` על מארח הקונסול")
            want[f"Apps/{aid}.md"] = (_vault_front_matter(f"apps/{aid}/{rel}", sha[:16])
                                      + "\n".join(head) + "\n\n" + text + "\n")

    # 3. the inventory: what is installed, at a glance
    if "inventory" in (man.get("generated") or []):
        lines = ["# מה מותקן בלשכה הזו", "",
                 f"נכון להרצת הקומפילציה האחרונה: **{len(app_rows)}** יישומים עם בריף.", "",
                 "| יישום | שם | שכבה | הכי גבוה | דלת |", "|---|---|---|---|---|"]
        for aid, title, _text, _rel, _sha, a in app_rows:
            ep = next((c.get("endpoint") for c in (a.get("capabilities") or []) if c.get("endpoint")), "")
            alias = next((r["module"]["alias"] for r in (a.get("routing") or [])
                          if (r.get("module") or {}).get("alias")
                          and (r.get("module") or {}).get("embed", True) is not False), "")
            lines.append(f"| `{aid}` | {title} | {a.get('layer')} | {ep or '—'} | "
                         f"{('/a/' + alias + '/') if alias else '—'} |")
        want["Office/מה מותקן.md"] = (_vault_front_matter("platform.state.yaml", "state") +
                                      "\n".join(lines) + "\n")

    # 4. the architecture as the office draws it
    if "diagrams" in (man.get("generated") or []):
        for fname, title, kind, rel in diagram_rows:
            want[f"Architecture/ציור — {fname.removesuffix('.json')}.md"] = (
                _vault_front_matter(rel, "diagram")
                + f"# {title}\n\n"
                + (f"סוג: `{kind}`\n\n" if kind else "")
                + f"הציור החי: `/a/archify/` בלשכה הזו. המקור (וממה הוא נבנה) בריפו: `{rel}`.\n")

    # 5. the index — always the compiler's
    if "index" in (man.get("generated") or []):
        want["00 - START HERE.md"] = (
            _vault_front_matter(VAULT_MANIFEST, "index")
            + _vault_start_note(identity, herd, declared, app_rows, diagram_rows))

    # Write it: every note, then the manifest the sync reads. Files that are no longer wanted are
    # REMOVED FROM .generated ONLY — the vault keeps them (the sync reports them stale); deleting a
    # person's vault note is not something a compiler may do.
    out.mkdir(parents=True, exist_ok=True)
    notes_json = {}
    for rel in sorted(want):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        write(p, want[rel])
        notes_json[rel] = {
            "source": next((ln.split(": ", 1)[1] for ln in want[rel].split("\n")[1:6]
                            if ln.startswith("source: ")), ""),
            "rendered_sha256": hashlib.sha256(want[rel].encode("utf-8")).hexdigest(),
        }
    for p in sorted(out.rglob("*"), reverse=True):
        rel = p.relative_to(out).as_posix()
        if p.is_file() and rel not in want and rel != ".vault-manifest.json":
            p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    write(out / ".vault-manifest.json",
          json.dumps({"version": 1, "notes": notes_json}, indent=1, sort_keys=True,
                     ensure_ascii=False) + "\n")
    return {"notes": len(notes_json), "apps": len(app_rows), "herd": in_herd,
            "declared": len(declared)}


def external_origin(app_id, r, m, default_host=""):
    """The BROWSER origin of an app the shell frames on its OWN host (`module.external`), or None.

    The shell can derive this itself — `externalUrl()` in the console builds
    `<host>.<location.hostname>` — and it still does, as the fallback. But that derivation is only
    true where the host label NESTS: on an unregistered TLD the site is the last two labels, so
    `plane.console.localhost` is same-site with the console's session cookie while `plane.localhost`
    is not. On a real domain the apps already sit BESIDE the console (`plane.<domain>` /
    `console.<domain>`) and nesting would name a host nothing routes.

    So the origin is read from the ONE value that already decides it everywhere else: the host
    variable the app declares (`routing[].sso.base_url_env`, else `module.url_env`). That value is
    what `routing_labels()` renders into `Host()` and what the authentik provider takes as its
    `external_host` — so the address the shell frames is, by construction, a host the edge routes
    AND the identity layer knows. `module.url` is deliberately not the source: for an embedded app
    it is the console PROXY's internal base (`http://project-pln:80`), and a compose service name
    means nothing in a browser.

    `default_host` is the host the app's routers fall back to when that variable is unset —
    `routing_labels()` renders `Host(${<VAR>:-<host>.${DEPLOYMENT_DOMAIN}})` — so an office that never
    set the variable frames the host its edge actually serves (staging's Meet tile, DGO-1274: no
    MEET_START_BASE_URL, so the shell nested `meet-start.console.<domain>`, a host nothing routes).
    """
    var = (r.get("sso") or {}).get("base_url_env") or m.get("url_env") or base_url_env(app_id)
    val = (_envfile_value(var) or "").strip() or default_host
    host = val.split("//", 1)[-1].split("/", 1)[0]
    if not host or "." not in host.split(":")[0]:
        return None                      # unset, or a compose service name — not a browser address
    proto = _envfile_value(app_id.upper().replace("-", "_") + "_PROTOCOL")
    if proto not in ("http", "https"):
        proto = "http" if host.split(":")[0].endswith("localhost") else "https"
    return f"{proto}://{host}"


OP_KEYS = ("id", "method", "path", "endpoint", "access", "verb", "ui", "summary")


def ops_registry(cat, order):
    """{app: [op…]} of every enabled app that declares `ops` (DGO-1244), in app-id order. dgo's help reads it,
    and so will DGO-1245's generic caller and DGO-1246's gate. Each op is as declared, in OP_KEYS order. Its
    `capability` is replaced by `endpoint`: the URL of the capability that serves it, or of the app's one capability
    with an endpoint. validate() has refused an op it could not place, so every op here has an endpoint."""
    out = {}
    for aid in sorted(order):
        ops = cat[aid].get("ops")
        if not isinstance(ops, list) or not ops:
            continue
        ends = {c["name"]: c["endpoint"] for c in (cat[aid].get("capabilities") or [])
                if isinstance(c, dict) and isinstance(c.get("name"), str) and c.get("endpoint")}
        rows = []
        for op in ops:
            cap = op.get("capability") or (next(iter(ends)) if len(ends) == 1 else None)
            full = {**op, "endpoint": ends.get(cap)}
            rows.append({k: full[k] for k in OP_KEYS if full.get(k) is not None})
        out[aid] = rows
    return out


def agent_token_readers(cat, order):
    """{agent service: [the compose services that may read its action token]} — compiled for the vault (DGO-1152).

    An agent's action token drives what the agent drives — browser42's task runner drives the Chromium the owner
    is signed into — so the vault (connections, /api/agent-token/<service>) hands it to dgo-extend alone, and to
    nothing undeclared. This is the declaration, derived and never authored: an AGENT SERVICE is a service of an
    enabled app whose environment names AGENT_TOKEN_FILE (where the agent keeps its token); its READERS are the
    services of an enabled app that the PROVIDER names for one of its capabilities (`token_readers`), that `use`s
    that capability, and only when the provider is that capability's ONE provider here — the rule
    `capability-provider` answers by (an ambiguous capability hands its token to no one). The provider is the
    authority: a consumer's `use` never grants itself. browser42 names newsflow for `browser`, newsflow `use`s it:
    newsflow's service reads browser42-task-runner's token, and may then call the runner with it."""
    holders = {}
    for aid in order:
        a = cat[aid]
        if not a.get("compose"):
            continue
        try:
            doc = read_yaml((a["_dir"] / a["compose"]).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        services = doc.get("services") if isinstance(doc, dict) else None
        for svc, body in (services.items() if isinstance(services, dict) else ()):
            env = body.get("environment") if isinstance(body, dict) else None
            names = (list(env) if isinstance(env, dict) else
                     [x.split("=", 1)[0] for x in env if isinstance(x, str)] if isinstance(env, list) else [])
            if isinstance(svc, str) and "AGENT_TOKEN_FILE" in names:
                holders.setdefault(aid, []).append(svc)
    readers = {}
    for aid in order:
        for use in (cat[aid].get("use") or []):
            cap = use.get("capability") if isinstance(use, dict) else use
            provs = [p for p in order
                     if any(isinstance(c, dict) and c.get("name") == cap for c in (cat[p].get("capabilities") or []))]
            # copies of ONE app (`app_instances:`, each manifest says `instance_of`) are not an ambiguity here: the
            # reader asks the vault for one NAMED service's token, and the template app is the one authority naming
            # its readers. Measured on the HP 2026-11-25 (DGO-2504): bina-claude-2 made `claude-agent` «ambiguous»
            # and azaria-group's relay got no token for the office's Claude, which the template names it for.
            bases = {cat[p].get("instance_of") or p for p in provs}
            if len(bases) == 1 and len(provs) > 1:
                provs = sorted(provs, key=lambda p: (bool(cat[p].get("instance_of")), p))
            elif len(provs) != 1:
                continue
            if aid in provs:
                continue
            for prov in provs:
                if prov not in holders:
                    continue
                # …and only where the PROVIDER names this app for this capability (`token_readers`): a consumer's
                # `use` never grants itself the token (the second reader of the first draft)
                named = [c.get("token_readers") for c in (cat[prov].get("capabilities") or [])
                         if isinstance(c, dict) and c.get("name") == cap]
                if not any(isinstance(n, list) and aid in n for n in named):
                    continue
                for agent in holders[prov]:
                    readers.setdefault(agent, set()).update(s for s in compose_services(cat[aid]) if isinstance(s, str))
    return {agent: sorted(rs) for agent, rs in sorted(readers.items()) if rs}


def tile_en(cat, aid, m) -> dict:
    """A tile's ENGLISH pair — `name_en` and `desc_en` — derived from the app's OWN manifest.

    `context/dgo/platform-language.md` says a tile carries four strings and that none is declared
    twice: `name` is the authored Hebrew of `routing[].module.name`, `name_en` is `title.en`,
    `desc` is `module.desc`, `desc_en` is `summary.en`. The first pair was compiled and the English
    one was not, so an office that declared `language: en` had nothing to show on any tile and fell
    back to Hebrew — the whole shell stayed Hebrew while the language document said English.

    An app that declares no English (`title.en`/`summary.en` absent) keeps its Hebrew: a tile with a
    name is better than a blank row, and the fallback is the manifest's own word rather than a
    translation table here. A second tile of an app says its own (`module.name_en`/`desc_en`): «הקלטות» of the
    Files app read «Files» beside «Files» (DGO-3313). `name` is ALWAYS present on the tile, so the fallback needs no lookup.
    """
    man = (cat or {}).get(aid) or {}
    title = man.get("title") if isinstance(man.get("title"), dict) else {}
    summary = man.get("summary") if isinstance(man.get("summary"), dict) else {}
    return {"name_en": str(m.get("name_en") or title.get("en") or m["name"]).strip(),
            "desc_en": str(m.get("desc_en") or summary.get("en") or "").strip()}


def render_registries(cat, order, served=None, state=None):
    """Compile the registries a BASE app reads but must not author (and the office's language, from
    `state`).

    console's module tiles and /a/<alias>/ proxy table, and connections' per-service secret
    manifest, were all hand-written lists of layer-3 apps living inside a layer-2 app. Each app
    now declares its own entry (routing[].module{} and connections[]) and the list is derived
    here, into .generated/registry/ which those two apps mount read-only.

    Consequence worth stating: uninstall an app and its tile, its proxy route and its secret
    requirements all disappear on the next render. Nothing has to be remembered and edited in a
    second place, which is exactly the drift that left a `feature-validation` tile 502-ing long
    after the service was parked in attic/."""
    reg = GEN / "registry"
    reg.mkdir(parents=True, exist_ok=True)

    modules, bases, framed = [], {}, framed_hosts(cat, order)
    domain = _envfile_value("DEPLOYMENT_DOMAIN") or "localhost"
    for aid in order:
        for r in (cat[aid].get("routing") or []):
            m = r.get("module") or {}
            # `embed: false` means the app's UI is on its own host and the shell cannot frame it —
            # n8n, GlitchTip, Authentik. It gets no /a/<alias>/ entry, but its name, icon and
            # description still belong in the manifest: app-management reads the same block for its
            # card. They used to be hardcoded inside console instead, which put five apps' display
            # text in a codebase owning none of them.
            alias = m.get("alias")
            embedded = bool(alias) and m.get("embed", True) is not False
            # `tile: false` (DGO-890) = a DOOR WITHOUT A TILE: the /a/<alias>/ route stays (machine's
            # power API is what the console's power card calls), the launcher shows nothing — the
            # app's screen lives in another app (machine's resource view is computers' now).
            if m.get("tile") is False:
                if embedded and module_url(aid, r, m):
                    bases[alias] = app_base({**m, "url": module_url(aid, r, m)}, cat[aid])
                continue
            # `external` = the shell FRAMES this app on its own host instead of proxying it under
            # `/a/<alias>/`. It is declared by an app that is EMBEDDED as well as by one that is not,
            # and it has to win in both cases: the proxy is a rewriter, so an app whose bundle
            # hardcodes root-absolute URLs (Plane's `import "/assets/manifest-*.js"`) renders an
            # empty frame through it, and no attribute rewrite can fix a module specifier inside a
            # script. The `/a/<alias>/` route stays as the card the shell falls back to.
            if m.get("external") and r.get("host"):
                ext = {"id": m.get("id", aid), "name": m["name"], "icon": m["icon"],
                       "group": m["group"], "desc": m.get("desc", ""),
                       "order": m.get("order", 999), "external": True, "host": r["host"],
                       # …and the app's own ALIAS, which is the name a link may legitimately use:
                       # `/a/<alias>/` here, `<alias>.<office>` on a linked office. A link written
                       # with either name has to land on the same screen (app.js, module-ref.js).
                       "alias": alias}
                ext.update(tile_en(cat, aid, m))   # …and its English pair, from its own manifest (DGO-3003)
                # NO `url` is rendered, and that is deliberate. The address of a framed app is a
                # function of the BROWSER: the office browser reaches this edge on loopback :80
                # (browser42's localhost-forward.py, which serves port-less and nothing else) while
                # a browser on the host reaches it on :8080. One file cannot carry both, and a
                # literal baked for one is a dead link for the other. So the address stays DERIVED,
                # in the shell, from its own `location` — and the compiler's half of the contract is
                # to make the host it derives exist: `framed_sso_entries()` registers it with the
                # identity layer and `routing_labels()` routes it where this app's own host
                # variable does not already. `module.url` is deliberately not used either: for an
                # embedded app it is the console PROXY's internal base (`http://project-pln:80`),
                # and a compose service name means nothing in a browser.
                # ON A REAL DOMAIN the address is the same for every browser (https, no port), and it
                # is NOT the nested one the shell derives: the app sits BESIDE the console
                # (`meet-start.<domain>`), which is the host its routers serve and its provider knows,
                # while `meet-start.console.<domain>` is routed by nothing — staging's Meet tile showed
                # a broken frame (DGO-1274). So there, and only there, the app's own origin is rendered.
                if domain != "localhost":
                    own = external_origin(aid, r, m, default_host=f"{r['host']}.{domain}")
                    if own:
                        ext["url"] = own
                if embedded:
                    ext["embed"] = f"/a/{alias}/"
                if aid in framed:
                    # …and where that host is a nested one, the edge says whether the browser is
                    # signed in on it and signs it in (render_serve): the shell asks before framing
                    # a host that cannot show its own sign-in, exactly as for a linked office's app.
                    ext.update(serve.OWN_HOST)
                if m.get("tab") is True or m.get("tab") == "center":
                    ext["tab"] = m["tab"]
                if m.get("clipboard") == "read":    # its frame may read the clipboard (DGO-3149, the schema says why)
                    ext["clipboard"] = "read"
                if m.get("folder"):                 # the phone home's folder it stands in (DGO-4636, the schema says how)
                    ext["folder"] = str(m["folder"])
                if m.get("home") is True:           # the business's own app: on the phone's home itself (the schema says how)
                    ext["home"] = True
                if isinstance(m.get("frame"), dict):   # it draws its own window bar (DGO-3149, the schema says how)
                    ext["frame"] = m["frame"]
                handoffs = handoffs_address(aid, cat[aid], r)
                if handoffs:
                    ext["handoffs"] = handoffs
                modules.append((m.get("order", 999), ext))
                if embedded and module_url(aid, r, m):
                    bases[alias] = app_base({**m, "url": module_url(aid, r, m)}, cat[aid])
                continue
            if not embedded:
                # A module with no alias to embed and nothing external to point at is NOT a tile —
                # whoever added `external` support dropped this `continue`, and the first machine to
                # render with it died on `m["name"]` (KeyError) inside `dgo run`, because apitools
                # declares a routing entry for its LABELS and no module block at all. The failure
                # surfaced as "reconcile render failed" with a traceback nobody reads as "a tile is
                # missing a name".
                continue
            e = {"id": m.get("id", aid), "name": m["name"], "icon": m["icon"],
                 "group": m["group"], "embed": f"/a/{m['alias']}/", "desc": m.get("desc", ""),
                 "order": m.get("order", 999), "alias": m["alias"]}
            if m.get("service"):
                e["service"] = m["service"]
            e.update(tile_en(cat, aid, m))   # …and its English pair, from its own manifest (DGO-3003)
            # `tab: true` = the app asks for a place in the console's bar on a phone. The app declares it,
            # as it declares its name and icon: the console's layer-2 code naming four layer-3 apps
            # (app.js buildBottomNav) was a base app reaching above itself (DGO-1800, reading 02). `tab: "center"` is
            # the bar's raised middle button, the office's main action (DGO-1892) — carried as written, like `true`.
            if m.get("tab") is True or m.get("tab") == "center":
                e["tab"] = m["tab"]
            # a desktop app the office streams reads the person's paste through its frame (DGO-3149): only an app that
            # declares it may ask (app.js frameAllow)
            if m.get("clipboard") == "read":
                e["clipboard"] = "read"
            if m.get("folder"):                     # the phone home's folder it stands in (DGO-4636)
                e["folder"] = str(m["folder"])
            if m.get("home") is True:               # the business's own app: on the phone's home itself
                e["home"] = True
            # …and an app that draws its own window bar says where its caption and its –▢✕ are: its desk window draws
            # none of its own (static/own-frame.js)
            if isinstance(m.get("frame"), dict):
                e["frame"] = m["frame"]
            handoffs = handoffs_address(aid, cat[aid], r)
            if handoffs:
                e["handoffs"] = handoffs
            modules.append((m.get("order", 999), e))
            if module_url(aid, r, m):
                bases[m["alias"]] = app_base({**m, "url": module_url(aid, r, m)}, cat[aid])
    # The reverse plane's tiles (DGO-30). They are compiled HERE and not merged at runtime like the
    # peer registry is, because a `serve:` entry is a fact of THIS office's desired state: it is
    # rendered from platform.state.yaml, it disappears when the entry does, and the shell must be
    # able to show it before any remote process has ever run. An app that IS installed locally wins
    # its own tile — `module_entries` is given the ids already claimed.
    if served:
        # A remote tile is NAMESPACED BY ITS OFFICE (`bina.macbook`) and is never suppressed by a
        # local app that happens to share the alias: the owner's own rule is "an app installed in
        # both offices appears twice, once with the remote mark" (context/private/docs/dgo-remote-apps.md).
        modules += [(m.get("order", 900), m) for m in serve.module_entries(served, cat)]

    modules = [e for _, e in sorted(modules, key=lambda t: t[0])]

    write(reg / "console.modules.yaml", 
        "# GENERATED by platform/manager/reconcile.py from each app's routing[].module — DO NOT EDIT.\n"
        + yaml.safe_dump(modules, sort_keys=False, allow_unicode=True, default_flow_style=False))
    write(reg / "console.app_bases.json",
        json.dumps(bases, indent=2, ensure_ascii=False) + "\n")

    # ── the language artifact (DGO-971) ───────────────────────────────────────────────────────────
    # `locale.json` is the ONE file every UI reads its language from (context/dgo/platform-language.md).
    # Compiled here, beside the tiles, because a language is the same kind of fact as a tile: a property
    # of the office, not of the app that happens to be rendering it.
    write(reg / "locale.json", json.dumps(locale_doc(state), ensure_ascii=False, indent=2) + "\n")
    write_office_mark(reg)

    # ── the remote-office plane (DGO-30/DGO-37) ───────────────────────────────────────────────────
    # TWO artifacts, and the split is the whole design: `office.apps.json` is what THIS office knows
    # about its OWN apps (the source a linked office pulls as its catalog — apps/dgo-extend/catalog.py
    # is its only reader), and one `remote.<office>.<alias>.json` per remote app is what a peer's
    # catalog became here. Neither is a second list: the first is a projection of the manifests above,
    # the second of the `remote:` block in platform.state.yaml.
    write(reg / "office.apps.json",
        json.dumps(_office_apps(cat, order), ensure_ascii=False, indent=2) + "\n")
    remote_entries = render_remote_entries(reg, served)

    # A connection is granted to the SERVICE that reads it, because that is what the broker can
    # identify: `identity.identify` names a caller by its compose service, and `service_requires` is
    # the whole authorization input. The default stays what every app had before `connections[].service`
    # existed — the app's FIRST routing service — so this is a widening, not a break: an app whose
    # secret is read by a non-routed service (browser42's task runner, which does the CDP typing)
    # names that service on the connection itself. `service` may also be a LIST, for the case where
    # two services legitimately read the same secret — the browser that holds the profile and the
    # runner that types into it — because declaring the connection twice is two rows that can drift.
    #
    # Merged by service: the manifest is keyed by service name and `service_requires` returns the
    # FIRST match, so two rows for one service would silently hide the second.
    by_service: dict = {}
    for aid in order:
        reqs = cat[aid].get("connections") or []
        if not reqs:
            continue
        default_svc = (cat[aid].get("routing") or [{}])[0].get("service") or aid
        for c in reqs:
            declared = c.get("service") or default_svc
            services = declared if isinstance(declared, list) else [declared]
            for svc in services:
                by_service.setdefault(svc, []).append(
                    {"id": c["id"], "required": bool(c.get("required"))})
    consumers = [{"service": svc, "requires": reqs} for svc, reqs in by_service.items()]
    probes = {}
    for aid in order:
        probes.update(((cat[aid].get("contributes") or {}).get("connection_probes") or {}))

    # Whole catalog entries an app owns. providers/*.yaml is layer-1 config, so portainer's admin
    # password — a secret that exists only because a layer-3 app does — had to be authored there.
    # Declared by the app and compiled here, it appears in the catalog only while the app is
    # installed, which is the behaviour the operator already expects from routes and tiles.
    owned = []
    for aid in order:
        for p in ((cat[aid].get("contributes") or {}).get("connection_providers") or []):
            owned.append({**p, "_app": aid})
    write(reg / "connections.providers.yaml", 
        "# GENERATED by platform/manager/reconcile.py from each app's\n"
        "# contributes.connection_providers — DO NOT EDIT.\n"
        + yaml.safe_dump(owned, sort_keys=False, allow_unicode=True, default_flow_style=False))
    write(reg / "connections.probes.json", 
        json.dumps(probes, indent=2, ensure_ascii=False) + "\n")

    write(reg / "connections.consumers.yaml", 
        "# GENERATED by platform/manager/reconcile.py from each app's connections[] — DO NOT EDIT.\n"
        + yaml.safe_dump(consumers, sort_keys=False, allow_unicode=True, default_flow_style=False))
    return len(modules), len(consumers)


if __name__ == "__main__":
    # Run as the compiler itself (`dgo run`, `reconcile.py render`), this IS the office's own writer of
    # the derived slug (sync_identity). The guard above refuses the repo's `.env` to an IMPORT — a test,
    # a loader — and was never meant to refuse the program: since 2026-10-15 every render whose `.env`
    # held a stale slug raised RuntimeError here, while the Go twin wrote the slug and went on
    # (TestRenderMatchesPython, red since; found by DGO-1040). A module-level assignment writes the
    # module's own namespace, so the guarded class is not asked.
    _ENVFILE = ENVFILE
    try:
        _rc = main()
    finally:
        hand_back()                      # root compiling the office's checkout leaves it the owner's (DGO-121)
    sys.exit(_rc)
