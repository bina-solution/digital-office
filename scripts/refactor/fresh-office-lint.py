#!/usr/bin/env python3
"""fresh-office-lint — gate G123: an office runs on no secret of the template and opens no door it did not declare (v040-123).

    python3 scripts/refactor/fresh-office-lint.py                 # this checkout: its .env, its compiled routing
    python3 scripts/refactor/fresh-office-lint.py --env FILE      # another .env against this template (a proof install)
    python3 scripts/refactor/fresh-office-lint.py --root DIR      # another checkout (its .env, .env.ex, .generated/ …)
    python3 scripts/refactor/fresh-office-lint.py --warn          # name what it finds and exit 0 (the live lane)
    python3 scripts/refactor/fresh-office-lint.py --self-test

WHY (v040-123, «שער «לשכה טרייה»», C37's «closed» row). The release gate (scripts/release/pre_tag.py) had a row no
command could read: in the clean install of the release line, no value of the office's .env equals a value of
.env.ex, and no router that answers without a sign-in sits outside the office's declared `public:`. G93 holds the
template's half (it carries no secret, and scripts/env-secrets.py makes every one); G116 asks each office to say
which routes it means open. This is the office's half of both, asked of what the office has: its .env and what its
compiler rendered.

  (a) THE TEMPLATE'S VALUES. Every value of the office's .env that equals a value of .env.ex (under the same key or
      another) and is a secret: either key is secret-named (G93's SECRET_NAME or env-secrets.py's SECRETISH) or one of
      env-secrets.py's TABLE, APP_MADE, EXTERNAL — and not its NOT_SECRETS — or the value carries a connection
      string's own password (env-secrets.py's DSN_PW), is shaped like a generated secret (G93 (b)) or holds an address
      on the internet (G93 (e) — the databases' allow-list of our own addresses, DBS_ALLOWED_IPS). Both files are read
      as G93 reads the template (KEY=VALUE, an inline ` #` comment and the quotes off). An empty value holds nothing,
      and so does one with a `${…}` in it unless a connection string in it carries a literal password. Other equal
      values — a time zone, a port, a default the office keeps — are configuration: counted, not named. Printed: the
      office's KEY, and the template's key when it is another. NEVER a value.
  (b) THE OPEN DOORS. Every router of the office's COMPILED routing — the compose set traefik is given (G21's
      compiled_files(): `.generated/compose.yml`'s include list and the overlays that carry labels, routing.override.yml
      among them; each service's labels merged in that order, as compose merges them, the office's .env interpolated
      into them as compose does — `${V:-d}` nested inside out, a variable .env does not set read as unset; the shell
      compose would run in is not read) and traefik's file provider (platform-base/traefik/config) — judged by G116's
      live rules (public_route_live.judge, its docstring): signed, serving nothing, fenced, one of the platform's own
      doors, or declared in platform.state.yaml `public:` (a host it provably names, or `router:<name>`). Every other
      router is OPEN and named; a router naming a docker middleware no compiled service defines is DROPPED (traefik
      drops it whole) and named too — G116 --live --strict fails on both, and so does this. The edge's SSO is what
      the compiled traefik service is given (`BBOX_SSO`, interpolated; a bare `- BBOX_SSO` is the office's own; a YAML
      false — PyYAML's reading of `off` — counts off; nothing else of its environment is read); OFF or unknown,
      authentik@file is no sign-in. It is G116 --live --strict read from what the office COMPILED rather than from what
      docker runs, so no engine is asked and a release proof can ask it on any office.

NOT READ (say it rather than pass over it): a router of a container the compiled set does not hold — apps/sites starts
its sites' containers at run time, and only G116 --live sees those; a templated file of traefik's file provider (its
`{{ … }}` is traefik's to render: counted and named on every run, as G116 --live counts it); the compose overlays G21
does not list (they carry no traefik label today); a value an EARLIER template published (`env-secrets.py --check`
asks that, by hash, over the template's history).

READING NOTHING IS NO ANSWER: no .env («the office's half cannot be read») or one with no key, no .env.ex or one with
no key, no compiled set, an include it names that is not there, a compiled file that is not YAML, no traefik service
among the compiled ones, no router, no traefik config directory, a `public:` that is not a list of names — each
FAILS, saying which, at every stage. Nothing is written. It prints key names, router names and the hosts the routers
name — never a value of .env as a value.

STAGES (AGENTS.md rule 8). Run by its number (`run-gates.py G123`, pre_tag.py --gates), it fails on what it finds: a
release is not cut with an office's secret from the template or an undeclared open door. In run-gates.py's live lane
(`dgo baseline` P3) it is given --warn, as G116's live lane warns: it names every finding and exits 0, so an office
that has not yet written its `public:` (the HP has none, 2026-11-28) is shown it and not stopped by it.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import pathlib
import re
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]

try:
    import yaml
except ImportError:
    print("G123 FAIL — pyyaml is required to read the compiled routing")
    raise SystemExit(1)

sys.path.insert(0, str(HERE))
import public_route_live as live_edge  # noqa: E402  (G116's live rules)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


G93 = _load("g123_env_template", HERE / "env-template-secret-lint.py")
G21 = _load("g123_route_claim", HERE / "route-claim-lint.py")
G116 = _load("g123_public_route", HERE / "public-route-lint.py")
GEN = G93.generator()          # scripts/env-secrets.py: TABLE, APP_MADE, EXTERNAL, SECRETISH, NOT_SECRETS, DSN_PW


# ── (a) the template's values ───────────────────────────────────────────────────────────────────────────────────
def env_values(text):
    """{KEY: value} of an env file, read as G93 reads the template; the last line of a key wins."""
    out = {}
    for line in text.split("\n"):
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line.rstrip("\r"))
        if m:
            out[m.group(1)] = m.group(2).split(" #")[0].strip().strip("'\"")
    return out


def secret_named(key):
    if GEN.NOT_SECRETS.search(key):
        return False
    return bool(G93.SECRET_NAME.search(key) or GEN.SECRETISH.search(key)) or key in GEN.TABLE \
        or key in GEN.APP_MADE or key in GEN.EXTERNAL


def dsn_password(value):
    """True when a connection string in the value carries its password as a literal (`scheme://user:pw@`)."""
    return any("$" not in pw for pw in GEN.DSN_PW.findall(value))


def holds_nothing(value):
    return not value or ("${" in value and not dsn_password(value))


def why_secret(template_key, office_key, value):
    """Why an equal value is a secret, or '' when it is configuration."""
    if "${" in value:                            # a reference holds nothing; only a literal password beside one does
        return "a connection string's own password" if dsn_password(value) else ""
    if secret_named(template_key) or secret_named(office_key):
        return "secret-named"
    if dsn_password(value):
        return "a connection string's own password"
    shape = G93.secret_shaped(value)
    if shape:
        return f"shaped like a generated secret ({shape})"
    if G93.internet_address(value):
        return "an address on the internet"
    return ""


def template_secrets(office, template):
    """([(office key, template key, why)], equal values that are configuration): no value is returned."""
    by_value = {}
    for k, v in template.items():
        if not holds_nothing(v):
            by_value.setdefault(v, []).append(k)
    found, config = [], 0
    for k, v in sorted(office.items()):
        if holds_nothing(v) or v not in by_value:
            continue
        hits = [(t, why_secret(t, k, v)) for t in sorted(by_value[v], key=lambda t: (t != k, t))]
        hits = [(t, w) for t, w in hits if w]
        if hits:
            found.append((k, hits[0][0], hits[0][1]))
        else:
            config += 1
    return found, config


# ── (b) the compiled routing ────────────────────────────────────────────────────────────────────────────────────
VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?+])([^${}]*))?\}")


def interpolate(text, env):
    """`text` as compose interpolates it from `env`: ${V}, ${V:-d}/${V-d}, ${V:+w}/${V+w}, ${V:?e}/${V?e} and $V,
    nested ones inside out; `$$` is a `$`. A variable `env` does not hold is unset."""
    text = str(text).replace("$$", "\0")
    text = re.sub(r"\$([A-Za-z_][A-Za-z0-9_]*)", lambda m: env.get(m.group(1), ""), text)

    def one(m):
        val, op, word = env.get(m.group(1)), m.group(2) or "", m.group(3) or ""
        if op == ":-":
            return val if val else word
        if op == "-":
            return word if val is None else val
        if op == ":+":
            return word if val else ""
        if op == "+":
            return "" if val is None else word
        return val or ""
    for _ in range(16):                          # inside out; a value that names itself cannot loop
        new = VAR.sub(one, text)
        if new == text:
            break
        text = new
    return text.replace("\0", "$")


def as_mapping(items, raw=False):
    """A compose list (`k=v`) or mapping as a dict. raw: the values as YAML gave them, and None for `- K` (compose
    passes the variable of that name) — an environment; otherwise every value a string — labels."""
    if isinstance(items, dict):
        return {str(k): v if raw else ("" if v is None else str(v)) for k, v in items.items()}
    out = {}
    for x in items or []:
        k, eq, v = str(x).partition("=")
        out[k] = v if (eq or not raw) else None
    return out


def compiled_services(files, env):
    """({service: {"container", "labels", "environment"}} over the compiled set merged in its order, [unreadable])."""
    services, unreadable = {}, []
    for f in files:
        try:
            doc = yaml.safe_load(pathlib.Path(f).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as e:
            unreadable.append(f"{pathlib.Path(f).name} cannot be read as YAML ({e.__class__.__name__}): its routers "
                              f"would be read as none")
            continue
        for svc, spec in ((doc.get("services") or {}) if isinstance(doc, dict) else {}).items():
            spec = spec if isinstance(spec, dict) else {}
            s = services.setdefault(str(svc), {"container": str(svc), "labels": {}, "environment": {}})
            if spec.get("container_name"):
                s["container"] = interpolate(spec["container_name"], env)
            s["labels"].update({interpolate(k, env): interpolate(v, env) for k, v in as_mapping(spec.get("labels")).items()})
            s["environment"].update(as_mapping(spec.get("environment"), raw=True))
    return services, unreadable


def label_lines(services):
    """The services as `docker inspect` gives a container's labels to G116's reader (`/<name> {json}`)."""
    return [f"/{s['container']} " + json.dumps({**s["labels"], "com.docker.compose.service": svc})
            for svc, s in sorted(services.items())]


def edge_sso(services, env):
    """True / False from BBOX_SSO as the compiled traefik service is given it; None when it is not given at all."""
    for s in services.values():
        if s["container"].startswith("traefik-") and "BBOX_SSO" in s["environment"]:
            raw = s["environment"]["BBOX_SSO"]
            if isinstance(raw, bool):            # PyYAML reads `off` (and `no`, `false`) as False: lean to OFF
                return raw
            val = env.get("BBOX_SSO") if raw is None else interpolate(raw, env)
            return None if val is None else val.strip() != "off"
    return None


def compiled_set(root):
    """(files, broken): G21's own compiled_files() — the set traefik is given — over the checkout at `root`, and each
    include of .generated/compose.yml that G21 drops because it is not there (its routers would vanish unsaid)."""
    root = pathlib.Path(root)
    G21.REPO, G21.GEN = root, root / ".generated"
    files, broken = G21.compiled_files(), []
    top = root / ".generated" / "compose.yml"
    if top.is_file():
        try:
            doc = yaml.safe_load(top.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            doc = {}                             # named by compiled_services, which reads it too
        for inc in (doc.get("include") or []) if isinstance(doc, dict) else []:
            rel = inc if isinstance(inc, str) else (inc or {}).get("path") if isinstance(inc, dict) else None
            if not isinstance(rel, str) or not (root / rel).is_file():
                broken.append(f"the compiled set includes {rel!r}, which is not a file here: its routers would be read "
                              f"as none")
    return files, broken


def office_state(root):
    """platform.state.yaml as G116's this_office() reads it (the default state when there is none)."""
    for name in ("platform.state.yaml", "platform.state.default.yaml"):
        p = pathlib.Path(root) / name
        if p.is_file():
            got = yaml.safe_load(p.read_text(encoding="utf-8"))
            if isinstance(got, dict):
                return got
    return {}


def doors(root, env, state):
    """(buckets, facts, broken, edge) of the compiled routing: G116's live judge over the compiled labels and files."""
    root = pathlib.Path(root)
    files, broken = compiled_set(root)
    services, unreadable = compiled_services(files, env) if files else ({}, [])
    broken += unreadable
    edge = live_edge.from_labels(label_lines(services))
    labelled = len(edge.routers)
    config = root / "platform-base" / "traefik" / "config"
    if config.is_dir():
        live_edge.from_files(config, yaml.safe_load, edge)
    declared = G116.declared_public(state)
    sso = edge_sso(services, env)
    if not files:
        broken.append("no compiled routing: .generated/compose.yml is not there (reconcile.py render makes it)")
    elif not any(s["container"].startswith("traefik-") for s in services.values()):
        broken.append("no traefik service among the compiled ones: this is not the set an edge is given")
    elif not labelled:
        broken.append("no router came from the compiled labels")
    if not config.is_dir():
        broken.append("traefik's file-provider directory (platform-base/traefik/config) is not there")
    if declared is None:
        broken.append("platform.state.yaml `public:` is not a list of route names: it cannot be read")
    buckets = live_edge.judge(edge, declared or [], sso_on=sso is True)
    facts = {"files": len(files), "routers": sum(len(v) for v in buckets.values()), "sso": sso,
             "skipped": edge.skipped}
    return buckets, facts, broken, edge


# ── the verdict ─────────────────────────────────────────────────────────────────────────────────────────────────
def read_env(path, what):
    """({KEY: value} or None, broken): a file that is not there, or that holds no key, is read as nothing."""
    if not path.is_file():
        return None, [f"no {what} at {path}"]
    got = env_values(path.read_text(encoding="utf-8", errors="replace"))
    return (got, []) if got else (None, [f"{what} at {path} holds no KEY=VALUE line: nothing was read"])


def check(root, env_file=None, template_file=None, warn=False, out=print):
    root = pathlib.Path(root)
    office, broken = read_env(pathlib.Path(env_file) if env_file else root / ".env", ".env")
    if office is None:
        broken[-1] += (" — the office's half cannot be read: this checkout is no office (a proof install names one "
                       "with --env)")
    template, b2 = read_env(pathlib.Path(template_file) if template_file else root / ".env.ex", "template")
    broken += b2
    found, config = template_secrets(office, template) if office is not None and template is not None else ([], 0)
    buckets, facts, broken_b, edge = doors(root, office or {}, office_state(root))
    broken += broken_b
    n_env = "no .env" if office is None else f"{len(office)} key(s) of .env"
    out(f"G123 — {n_env} against {0 if template is None else len(template)} of .env.ex: {len(found)} hold a secret of "
        f"the template, {config} equal value(s) are configuration; {facts['files']} compiled file(s), "
        f"{facts['routers']} router(s) — {len(buckets['signed'])} signed, {len(buckets['nothing'])} serving nothing, "
        f"{len(buckets['fenced'])} fenced, {len(buckets['doors'])} the platform's doors, {len(buckets['declared'])} "
        f"declared public, {len(buckets['open'])} open, {len(buckets['dropped'])} dropped"
        + ("" if facts["sso"] else " (SSO off or not given: authentik@file is no sign-in)")
        + (f"; templated, not read: {', '.join(facts['skipped'])}" if facts["skipped"] else "")
        + "; keys, routers and hosts only, never a value")
    for k, t, why in found:
        out(f"  FAIL  .env {k} — holds the template's {'own value' if t == k else 'value of ' + t} ({why})")
    for r in buckets["open"]:
        hosts = ",".join(live_edge.provable_hosts(r["rule"]) or []) or "(no host it provably names)"
        out(f"  FAIL  open, undeclared  {r['kind']} {r['name']}  {hosts}  ({r['where']}) — `router:{r['name']}` or "
            f"its host in platform.state.yaml `public:` if this office means it open, else the sign-in")
    for r in buckets["dropped"]:
        missing = sorted(m for m in (live_edge.resolved(x, r["provider"]) for x in r["mids"])
                         if m.endswith("@docker") and m not in edge.definers)
        out(f"  FAIL  dropped  {r['kind']} {r['name']}  ({r['where']}) — names {', '.join(missing)}, which no compiled "
            f"service defines: traefik drops it")
    for b in broken:
        out(f"  BROKEN  {b}")
    tally = (f"{len(found)} secret(s) of the template in the office's .env, {len(buckets['open'])} open router(s) "
             f"undeclared, {len(buckets['dropped'])} dropped")
    if broken:
        out(f"G123 FAIL — {tally}; {len(broken)} thing(s) cannot be read.")
        return 1
    if (found or buckets["open"] or buckets["dropped"]) and warn:
        out(f"G123 WARN — {tally} (the live lane names them; run by its number, the gate fails on them).")
        return 0
    if found or buckets["open"] or buckets["dropped"]:
        out(f"G123 FAIL — {tally}.")
        return 1
    out(f"G123 PASS — {tally}.")
    return 0


# ── self-test ───────────────────────────────────────────────────────────────────────────────────────────────────
TRAEFIK = {"container_name": "traefik-${DEPLOYMENT_NAME:-o}", "environment": ["BBOX_SSO=${BBOX_SSO:-on}"],
           "labels": ["traefik.enable=false"]}


def fixture(d, env, template, routing, state=None, config=True, env_name=".env", traefik=None, includes=(),
            raw_override=None):
    """A checkout in `d`: its .env (or a file of another name), its template, a compiled set of one included compose
    (traefik, or `traefik` in its place) and a routing override (`routing`: {service: [label, …]}; `raw_override`: the
    file's text as given), traefik's config directory, its state."""
    d = pathlib.Path(d)
    if env is not None:
        (d / env_name).write_text(env, encoding="utf-8")
    if template is not None:
        (d / ".env.ex").write_text(template, encoding="utf-8")
    (d / ".generated").mkdir()
    (d / "edge").mkdir()
    (d / "edge" / "docker-compose.yml").write_text(
        yaml.safe_dump({"services": traefik if traefik is not None else {"traefik-deployment": TRAEFIK}}),
        encoding="utf-8")
    (d / ".generated" / "compose.yml").write_text(
        yaml.safe_dump({"include": ["edge/docker-compose.yml", *includes]}), encoding="utf-8")
    (d / ".generated" / "routing.override.yml").write_text(
        raw_override if raw_override is not None else
        yaml.safe_dump({"services": {s: {"labels": l} for s, l in routing.items()}}), encoding="utf-8")
    if config:
        (d / "platform-base" / "traefik" / "config").mkdir(parents=True)
    (d / "platform.state.yaml").write_text(yaml.safe_dump({"schema_version": 1, **(state or {})}), encoding="utf-8")
    return d


def app_labels(name, rule, mids=""):
    out = ["traefik.enable=true", f"traefik.http.routers.{name}.rule={rule}", f"traefik.http.routers.{name}.service={name}"]
    return out + ([f"traefik.http.routers.{name}.middlewares={mids}"] if mids else [])


def self_test():
    ok, cases = True, 0
    secret = "9f" * 24
    clean_env = f"DEPLOYMENT_DOMAIN=o.test\nPOSTGRES_PASSWORD={'ab' * 24}\nTZ=Asia/Jerusalem\nDBS_ALLOWED_IPS=127.0.0.1/32\n"
    clean_tpl = "DEPLOYMENT_DOMAIN=\nPOSTGRES_PASSWORD=\nTZ=Asia/Jerusalem\nDBS_ALLOWED_IPS=127.0.0.1/32\nX_URL=${DEPLOYMENT_DOMAIN}\n"
    signed = {"console": app_labels("console-https", "Host(`${CONSOLE_BASE_URL:-console.${DEPLOYMENT_DOMAIN:-localhost}}`)",
                                    "authentik@file")}

    def run(name, want_rc, must=(), must_not=(), **kw):
        nonlocal ok, cases
        cases += 1
        warn = kw.pop("warn", False)
        env_file = kw.pop("env_file", None)
        extra = kw.pop("extra", None)
        with tempfile.TemporaryDirectory() as d:
            root = fixture(d, **kw)
            if extra:
                extra(root)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = check(root, env_file=env_file and root / env_file, warn=warn)
            text = buf.getvalue()
        good = rc == want_rc and all(m in text for m in must) and not any(m in text for m in must_not)
        ok = ok and good
        print(("  [ok ] " if good else "  [FAIL] ") + name + ("" if good else f" — rc {rc}, said:\n{text}"))

    # (a) the template's values
    run("clean: minted secrets, configuration equal to the template, every router signed — PASS", 0,
        must=("G123 PASS", "0 hold a secret", "2 equal value(s) are configuration"),
        env=clean_env, template=clean_tpl, routing=signed)
    run("the office kept the template's secret: FAIL, its KEY named and never its value", 1,
        must=("FAIL  .env POSTGRES_PASSWORD — holds the template's own value (secret-named)",), must_not=(secret,),
        env=f"POSTGRES_PASSWORD={secret}\n", template=f"POSTGRES_PASSWORD={secret}\n", routing=signed)
    run("a placeholder word of a secret key, kept: FAIL (a public word is a public secret)", 1,
        must=(".env N8N_OWNER_PASSWORD",), must_not=("CHANGE_ME",),
        env="N8N_OWNER_PASSWORD=CHANGE_ME\n", template="N8N_OWNER_PASSWORD=CHANGE_ME\n", routing=signed)
    run("a generated-looking template value under another key: FAIL, both keys named", 1,
        must=(".env MY_SETTING — holds the template's value of SOME_SETTING (shaped like a generated secret",),
        must_not=("Zq8vT3xL0pW9mN2cR7yB4kH6jD1fG5sA",),
        env="MY_SETTING=Zq8vT3xL0pW9mN2cR7yB4kH6jD1fG5sA\n", template="SOME_SETTING=Zq8vT3xL0pW9mN2cR7yB4kH6jD1fG5sA\n",
        routing=signed)
    run("the template's allow-list of our own addresses, kept: FAIL (DBS_ALLOWED_IPS, v040-123's measure)", 1,
        must=(".env DBS_ALLOWED_IPS", "an address on the internet"), must_not=("93.184.216.34",),
        env="DBS_ALLOWED_IPS=93.184.216.34,93.184.216.26\n", template="DBS_ALLOWED_IPS=93.184.216.34,93.184.216.26\n",
        routing=signed)
    dsn = "postgres://app:CHANGE_ME@${DB_HOST}/app"
    run("a connection string's literal password beside a ${…}, kept: FAIL; one whose password is a ${…} is spared", 1,
        must=(".env APP_DB_URL", "a connection string's own password"), must_not=("s3cr3t-word", ".env N8N_DB_DSN"),
        env=f"APP_DB_URL={dsn}\nN8N_DB_DSN=postgres://n8n:${{POSTGRES_PASSWORD}}@db/n8n\n",
        template=f"APP_DB_URL={dsn}\nN8N_DB_DSN=postgres://n8n:${{POSTGRES_PASSWORD}}@db/n8n\n", routing=signed)
    run("no .env: the office's half cannot be read — FAIL, even with --warn", 1,
        must=("BROKEN  no .env", "the office's half cannot be read", "G123 FAIL"), env=None, template=clean_tpl,
        routing=signed, warn=True)
    run("a .env with no KEY=VALUE line is read as nothing — FAIL", 1, must=("BROKEN  .env at", "holds no KEY=VALUE"),
        env="# truncated\n", template=f"POSTGRES_PASSWORD={secret}\n", routing=signed)
    run("no template, or one with no key: FAIL", 1, must=("BROKEN  no template",),
        env=clean_env, template=None, routing=signed)
    run("…a template of comments alone is no template", 1, must=("BROKEN  template at", "holds no KEY=VALUE"),
        env=f"POSTGRES_PASSWORD={secret}\n", template="# POSTGRES_PASSWORD=\n", routing=signed)
    run("--env is read instead of the checkout's own .env, which holds the template's secret here", 0,
        must=("G123 PASS",), must_not=(".env POSTGRES_PASSWORD", secret),
        env=f"POSTGRES_PASSWORD={secret}\n", template=f"POSTGRES_PASSWORD={secret}\n", routing=signed,
        extra=lambda root: (root / "install.env").write_text(clean_env, encoding="utf-8"), env_file="install.env")
    # (b) the compiled routing
    open_app = {**signed, "app": app_labels("app-local", "Host(`app.localhost`)")}
    run("a router with no sign-in that public: does not name: FAIL, named with its host", 1,
        must=("FAIL  open, undeclared  http app-local  app.localhost  (app)",),
        env=clean_env, template=clean_tpl, routing=open_app)
    run("…and with --warn it is named and the gate exits 0 (the live lane)", 0,
        must=("open, undeclared  http app-local", "G123 WARN"), env=clean_env, template=clean_tpl, routing=open_app,
        warn=True)
    run("…declared by its host in public: it passes", 0, must=("1 declared public", "G123 PASS"),
        env=clean_env, template=clean_tpl, routing=open_app, state={"public": ["app"]})
    run("…declared as router:<name> it passes", 0, must=("G123 PASS",),
        env=clean_env, template=clean_tpl, routing=open_app, state={"public": ["router:app-local"]})
    nested = {**signed, "app": app_labels("app-https", "Host(`${APP_BASE_URL:-app.${DEPLOYMENT_DOMAIN:-localhost}}`)")}
    run("a host is read through the office's .env, nested defaults inside out: app.o.test, declared by that name", 0,
        must=("G123 PASS",), env=clean_env, template=clean_tpl, routing=nested, state={"public": ["app.o.test"]})
    run("…and the default it would read without the .env is not that name", 1, must=("app-https  app.o.test",),
        env=clean_env, template=clean_tpl, routing=nested, state={"public": ["app.localhost"]})
    run("with BBOX_SSO=off, authentik@file is no sign-in: the console is open", 1,
        must=("open, undeclared  http console-https", "SSO off"), env=clean_env + "BBOX_SSO=off\n",
        template=clean_tpl, routing=signed)
    as_map = {"traefik-deployment": {**TRAEFIK, "environment": {"BBOX_SSO": False}}}
    run("…written `BBOX_SSO: off` (PyYAML: False), it counts off", 1, must=("open, undeclared  http console-https",),
        env=clean_env, template=clean_tpl, routing=signed, traefik=as_map)
    bare = {"traefik-deployment": {**TRAEFIK, "environment": ["BBOX_SSO"]}}
    run("…a bare `- BBOX_SSO` is the office's own: off in .env, off at the edge", 1,
        must=("open, undeclared  http console-https",), env=clean_env + "BBOX_SSO=off\n", template=clean_tpl,
        routing=signed, traefik=bare)
    dropped = {**signed, "app": app_labels("app-x", "Host(`x.o.test`)", "authentik@file,ghost")}
    run("a router naming a docker middleware no compiled service defines is dropped: FAIL", 1,
        must=("FAIL  dropped  http app-x", "ghost@docker"), env=clean_env, template=clean_tpl, routing=dropped)
    run("an include of the compiled set that is not there: FAIL (its routers would vanish)", 1,
        must=("BROKEN  the compiled set includes 'apps/gone/docker-compose.yml'",), env=clean_env, template=clean_tpl,
        routing=signed, includes=("apps/gone/docker-compose.yml",))
    run("a compiled file that is not YAML to this reader (compose's !reset): FAIL", 1,
        must=("BROKEN  routing.override.yml cannot be read as YAML",), env=clean_env, template=clean_tpl, routing={},
        raw_override="services:\n  app:\n    labels: !reset []\n")
    run("no traefik service among the compiled ones: FAIL", 1, must=("BROKEN  no traefik service",),
        env=clean_env, template=clean_tpl, routing=open_app, traefik={"other": {"image": "x"}})
    run("a `public:` that is not a list of names cannot be read: FAIL", 1, must=("BROKEN  platform.state.yaml",),
        env=clean_env, template=clean_tpl, routing=signed, state={"public": "app"})
    run("no traefik config directory: FAIL", 1, must=("BROKEN  traefik's file-provider",),
        env=clean_env, template=clean_tpl, routing=signed, config=False)
    run("no router at all: FAIL", 1, must=("BROKEN  no router",), env=clean_env, template=clean_tpl, routing={})
    with tempfile.TemporaryDirectory() as d:
        cases += 1
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(d)
        said = buf.getvalue()
        good = rc == 1 and all(m in said for m in ("no compiled routing", "BROKEN  no .env", "BROKEN  no template"))
        ok = ok and good
        print(("  [ok ] " if good else "  [FAIL] ") + "an empty directory: no .env, no template, nothing compiled — FAIL")
    checks = [
        (interpolate("${A:-x.${B:-y}}", {"B": "b"}), "x.b"), (interpolate("${A-d}", {"A": ""}), ""),
        (interpolate("${A:-d}", {"A": ""}), "d"), (interpolate("$${A}", {"A": "z"}), "${A}"),
        (interpolate("${A:+w}", {"A": "1"}), "w"), (interpolate("${A:?set it}", {"A": "v"}), "v"),
        (interpolate("$A.$B", {"A": "a"}), "a."),
    ]
    for got, want in checks:
        cases += 1
        if got != want:
            ok = False
            print(f"  [FAIL] interpolate gave {got!r}, expected {want!r}")
    print(f"G123 self-test: {cases} case(s), {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(REPO), help="the checkout to read (default: this one)")
    ap.add_argument("--env", help="the office's .env (default: <root>/.env)")
    ap.add_argument("--template", help="the template (default: <root>/.env.ex)")
    ap.add_argument("--warn", action="store_true", help="name the findings and exit 0 (run-gates.py's live lane)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    return check(a.root, a.env, a.template, a.warn)


if __name__ == "__main__":
    sys.exit(main())
