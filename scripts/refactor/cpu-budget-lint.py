#!/usr/bin/env python3
"""cpu-budget-lint — gate G65: declared CPU caps must fit the machine they run on.

    python3 scripts/refactor/cpu-budget-lint.py [--profile ci-small] [--verbose] [--render OUT]
    <id service lines> | python3 scripts/refactor/cpu-budget-lint.py --apply PLAN   (lib.sh, after `up`)
    python3 scripts/refactor/cpu-budget-lint.py --follow PLAN PROJECT   (lib.sh, beside `up`: what starts, as it starts)
    python3 scripts/refactor/cpu-budget-lint.py --self-test    (the render's native and emulated branches)

The CPU twin of G30. G30 exists because memory caps are decoration on one Docker host (the OOM
killer fires first). CPU caps are the opposite: the kernel enforces every `deploy.resources.limits.cpus`
as a CFS quota, so a declared sum far above the host is not a capacity plan that never bites — it
is a promise the scheduler tries to keep for every container at once.

Measured 2026-09-30 on the 4-vCPU macOS engine: 57 capped services declared 47.4 vCPU (11.9x).
Every container contended at once — CPU pressure 95%, load 145 on 4 cores, health probes overrunning
their timeouts, 12 containers flapping "unhealthy", containerd event delivery timing out — while every
agent was idle. Nothing was runaway; the caps simply let 47 vCPU of demand queue on 4.

Three things, one owner:
  * the CHECK: sum of caps over the ENABLED apps <= host_cpus x cpu_overcommit, both declared beside
    host_mem / mem_overcommit in platform/profiles/perf-profiles.yml. Overcommit is legitimate
    (services are not all hot at once); the ratio is a number someone chose.
  * the PLAN (`--render`): every enabled service's cap scaled by budget/declared_sum, and none under the
    budget's even share between 0.1 and 0.25 of a core (floor_for: so no service is starved — a cap declared
    under that is planned AT it) — scripts/perf-profile-apply writes it to
    .generated/cpu-budget.yml. No compose file is edited by hand. On an emulated CPU no service is
    capped at all instead (render_overlay says why).
  * the APPLY (`--apply`): the plan told to the KERNEL — `docker update --cpus` on every running
    container whose quota is not the plan's. lib.sh runs it after every `up`.

WHY THE SCALE IS NOT IN THE COMPOSE CONFIGURATION ANY MORE. It was: the plan was a compose overlay,
merged last. But the scale is budget/sum-over-EVERY-enabled-app, a cap is part of a container's
config hash, and so the scale was part of every container's identity: switching one app on moved
the cap of 24 of 26 capped services, and the next bring-up re-created them — the edge, two
databases, the sign-in — for an app that had nothing to do with them (measured on hp-laptop
2026-10-06, issues/a-containers-configuration-depends-on-who-asks-and-on-who-else-runs.yaml). A cap
is enforced by the kernel and must follow the running set; that makes it runtime state OF THE SET.
What stays in the overlay's `services:` is the one thing creation itself needs: a cap this machine
cannot give at all (more cores than it has — docker refuses to create such a container) is lowered
to the machine's cores. That is a function of the service and the machine, never of its neighbours — so it is said
for every app of the checkout, the switched-off ones too (the compile drops what it does not hold): an app switched on
after this was rendered is created as well (project-pln on a one-core server: «range of CPUs is from 0.01 to 1.00»,
DGO-4102).
On an emulated CPU it holds every capped service instead, uncapped (`cpus: '0'`): a function of the
machine alone, and not of how many cores it boots with.

The sum is computed from the app compose files, not from `dc config`, for the same reason G30 does:
the gate must run on a checkout with no engine. A floor (`reservations.cpus`, or `x-cpu-floor`, which no
container's configuration carries: floor_of) is not a cap: it is not summed, and the plan holds it.
An office whose profile was chosen for another claim says its own cores with PERF_HOST_CPUS (envelope).
Exit 0 = within budget. Exit 1 = over budget, or the profile has no CPU envelope.
"""
import os
import pathlib
import re
import select
import signal
import subprocess
import sys

try:
    import yaml
except ImportError:
    sys.exit("PyYAML required")

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "refactor"))
sys.path.insert(0, str(REPO / "platform" / "manager"))
import reconcile  # noqa: E402 — the one reader of the state file
from importlib import import_module  # noqa: E402

_g30 = import_module("memory-budget-lint")  # read_env, enabled_apps: one reading of "enabled"
ROOTS = ("apps", "platform-base")
FLOOR = 0.1                      # below this a service cannot even answer its health probe
FLOOR_MAX = 0.25                 # what every capped service runs at where the machine affords it (floor_for)
FLOOR_CORES = 3.0                # the floors of all capped services together: at most this many times the real cores
PLAN = "x-cpu-budget"            # the plan's key in the rendered file: an extension field, so compose reads past it
ENVREF = re.compile(r"^\$\{(\w+)(?::?-(.*?))?\}$")


def to_cpus(v, env):
    """A compose `cpus` value as a float, resolving ${VAR:-default} against .env then the default."""
    if v is None:
        return None
    s = str(v).strip().strip("'\"")
    m = ENVREF.match(s)
    if m:
        s = env.get(m.group(1)) or (m.group(2) or "")
    try:
        return float(s)
    except ValueError:
        return None


FLOOR_X = "x-cpu-floor"          # a service's floor for THIS budget alone: never part of its container (floor_of)


def floor_of(svc, env):
    """A service's own floor: `deploy.resources.reservations.cpus`, or its `x-cpu-floor`, whichever says more.

    Two spellings of one claim, "below this it cannot do its job", read by this budget alone (docker does
    not enforce a CPU reservation outside swarm). They differ in what they cost to SAY. A container's
    identity is a hash of its service's configuration as compose serialises it, and a `reservations`
    block is in it — a block that holds `cpus: 0` changes it too — so declaring or moving one re-creates
    the container at its office's next converge. An `x-` field is not: compose-go's ServiceConfig keeps
    extensions out of its JSON (`json:"-"`), and that JSON is what docker/compose's ServiceHash hashes
    (measured in their source, 2026-11-10). For a service whose re-creation costs work in flight — bina-ds,
    where every agent lane of an office lives — the floor is an `x-cpu-floor`, set per office from .env,
    and reaches the kernel through `apply` (`docker update`) with nothing re-created (DGO-1730)."""
    res = (svc.get("deploy") or {}).get("resources") or {}
    return max(to_cpus((res.get("reservations") or {}).get("cpus"), env) or 0.0,
               to_cpus(svc.get(FLOOR_X), env) or 0.0)


def declared(env, enabled, skip=frozenset()):
    """[(cpus, service, app, raw, floor)] for every capped service of every enabled app (`enabled` None: of every app).

    `floor` is the service's OWN declared floor (`floor_of`: its `deploy.resources.reservations.cpus`,
    compose's word for "at least this much", or its `x-cpu-floor`) — the one number in this file a
    service gets to say about itself. It is never above the service's own cap: a floor larger than the
    limit is the limit. See `scale_for` for why a floor matters (DGO-523).

    `skip`: {(app, service)} of the parts this office does not run (G30's off_part_services, DGO-2542) — counted,
    a cap no container holds would scale every running one down."""
    rows = []
    for root in ROOTS:
        for app_dir in sorted((REPO / root).iterdir()):
            cf = app_dir / "docker-compose.yml"
            if not cf.exists() or (enabled is not None and app_dir.name not in enabled):
                continue
            try:
                cfg = yaml.safe_load(cf.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                if enabled is not None:
                    raise
                print(f"      {app_dir.name}: its docker-compose.yml does not parse — left out of the overlay")
                continue                          # an app that may be off is no reason to leave the others uncapped
            for sname, svc in (cfg.get("services") or {}).items():
                if not isinstance(svc, dict) or (app_dir.name, sname) in skip:
                    continue
                res = (svc.get("deploy") or {}).get("resources") or {}
                raw = (res.get("limits") or {}).get("cpus")
                c = to_cpus(raw, env)
                if c:
                    rows.append((c, sname, app_dir.name, str(raw), min(floor_of(svc, env), c)))
    return rows


def envelope(p, env, machine=None):
    """(host_cpus, cpu_overcommit, who said the cores): a profile's CPU envelope, its cores said per office.

    A profile bundles three claims about a machine: its memory, its cores, and the knobs sized for both (`env:`).
    An office picks the profile whose claim BINDS it. The HP runs `ci-small` for its 9.7 GiB WSL VM; `wsl-10g`'s
    memory budget is smaller, and switching changes HEALTHCHECK_INTERVAL and with it nearly every container's
    configuration. But ci-small says 4 cores on a 6-core VM, so the HP's CPU budget was 16 where the machine gives
    24. Every cap was scaled by 0.564, the agents' container to 1.13 of a core (DGO-1730).

    `PERF_HOST_CPUS` in .env is the cores this office's CPU budget is for, and nothing else: the rest of the
    profile stands, and the plan reaches the containers by `docker update`, so nothing is re-created.

    It is a count of THIS machine's cores, so it is held to one. It must be a plain number (`6`, `5.5`, not `inf`,
    `1e9` or `6_0`, which float() reads as 60), and no more than the machine has: a budget sized for cores that
    are not there scales nothing down. That was the 2026-09-30 condition, 47 vCPU of caps contending on 4 cores.
    A refused value is said, and the profile's cores stand."""
    said = str(env.get("PERF_HOST_CPUS") or "").strip()
    profile = (p.get("host_cpus"), p.get("cpu_overcommit"))
    if not said:
        return (*profile, "the profile")
    if not re.fullmatch(r"\d+(\.\d+)?", said) or float(said) <= 0:
        return (*profile, f"the profile; PERF_HOST_CPUS={said!r} is no count of cores, ignored")
    machine = os.cpu_count() if machine is None else machine
    if machine and float(said) > machine:
        return (*profile, f"the profile; PERF_HOST_CPUS={said} is more than this machine's {machine} cores, ignored")
    return float(said), p.get("cpu_overcommit"), "PERF_HOST_CPUS in .env"


def scale_for(rows, budget):
    """The largest scale in [0,1] whose PLAN fits `budget` while every declared floor holds.

    Caps-only scaling used to be `budget / sum(caps)`, applied to every service alike — which is what
    starved the one process every request passes through: the console declares 0.5 for itself
    (its own compose limit), the profile's 0.612 handed it 0.31, and the kernel held it back in more
    than a third of the periods while it answered pages (DGO-523, measured 2026-10-10). A service
    that declares a floor is a service whose author said "below this it cannot do its job", so the
    floor is spent FIRST and the rest of the budget is scaled across what remains. The result still
    fits: the plan's sum is what the budget is for.

    Monotone in `scale`, so a bisection answers it exactly enough for two decimals of CPU."""
    def plan_total(s):
        return sum(max(row[4], row[0] * s) for row in rows)
    if plan_total(1.0) <= budget:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if plan_total(mid) <= budget:
            lo = mid
        else:
            hi = mid
    return lo


def floor_for(budget, n, cores=None):
    """The least any capped service is planned at: an even share, between FLOOR and FLOOR_MAX.

    FLOOR alone (0.1 of a core) is enough to answer a health probe and not enough to do it on time: an interpreter
    start is about a third of a core-second, three seconds of wall time at 0.1. Measured on the HP, 2026-12-03
    (DGO-2818), the kernel's own counters over 200 s, 72 running services, the same office under four plans one after
    the other: at this file's 0.1, 13 services were throttled in more than half their periods, 42 in more than a
    tenth, 1,163 s held back in all; with nothing planned under 0.25, 5 / 37 / 686 s — at a higher load. The small
    ones are what every request passes through (the link, the redirect, the vault's proxy, the watchdogs), and a
    quarter of a core each is no load: it is a ceiling for their bursts.

    Not a flat 0.25: on a small machine the floors of fifty services would BE the 2026-09-30 condition this gate
    exists against (47 vCPU of quota on 4 cores). So the floor is an even share — of the budget, and of FLOOR_CORES
    times the machine's REAL cores when that is less (a profile's budget follows the cores it claims: `ci-small`
    says 16 on a box that may have one) — and never more than FLOOR_MAX. Six real cores over 66 services: 0.25.
    Four over 57: 0.21. Two over 40: 0.15. One: 0.1.

    WHAT IT COSTS, said plainly: the plan's sum may pass the budget — by n x the floor at most, where it could pass
    it by n x 0.1 before — because `scale_for` divides the budget by the declared caps and floors and does not know
    this one. On the HP: budget 24, plan 30.3 (5.1x its cores against the chosen 4.0). The floors themselves stay
    under FLOOR_CORES x the real cores, and the plan's head says its own sum."""
    if not n:
        return FLOOR
    room = budget if not cores else min(budget, FLOOR_CORES * float(cores))
    share = int(room / n * 100) / 100            # rounded DOWN to a hundredth: n shares never pass the room
    return max(FLOOR, min(FLOOR_MAX, share))


def emulated():
    """True on a machine whose CPU is emulated: QEMU without KVM (TCG), the way the Android app's
    engine runs the office on a phone (DGO-1084). `systemd-detect-virt --vm` names it `qemu`; a KVM
    guest is `kvm`, the Mac's engine (vz) `apple`, WSL2 and GitHub's runners `microsoft`, bare metal
    `none`. QEMU under Apple's HVF (Lima's `vmType: qemu`, UTM) says `qemu` too — no office runs one."""
    try:
        r = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() == "qemu"


def render_overlay(rows, budget, path, cores=None, slow=None, every=None):
    """Write the plan. Scale = min(1, budget/sum): a cap is scaled DOWN, and never planned under floor_for().

    Two parts, read by two readers (see the module docstring for why they are apart):
      `services:`  what a container is CREATED with when its own cap is more than this machine has
                   cores — of `every` app's services, on or off; merged by compose
                   (reconcile.compose_files, which drops a service it does not hold), and usually empty;
      PLAN         what every enabled cap is at this scale — applied to the running set (`apply`).

    On an emulated CPU (`slow`, default `emulated()`) no service is capped: every capped one is created
    with `cpus: '0'` (compose's no limit, as apitools' default) and none is in the plan. A cap is a
    share of a NATIVE core, and an emulated one does about a twentieth of its work: docker-socket-proxy's
    0.10 and authentik-postgres's 0.5 starved the phone's first start (authentik 50 minutes, then the
    proxy's probe failed; android-guest run 41249591722). The machine is the office's alone, so the
    scheduler's fair share is what is left to divide it. Not the machine's cores: the phone boots its
    machine with as many as it spares that day, and a container created above them would not start.
    """
    if emulated() if slow is None else slow:
        return _render_uncapped(rows, budget, path, every)
    cores = float(cores if cores is not None else os.cpu_count() or 0)
    total = sum(c for c, *_ in rows)
    # `fits` FIRST: a cap this machine cannot create at all is lowered before the budget is divided
    # (docker refuses to create a container capped above the host's cores: the overlay's `services:`).
    capped = []
    for c, sname, app, raw, floor in rows:
        fits = min(c, cores) if cores else c
        capped.append((fits, sname, app, raw, min(floor, fits)))
    scale = scale_for(capped, budget)
    created = {s: {"deploy": {"resources": {"limits": {"cpus": f"{cores:g}"}}}}
               for c, s, *_ in [*(every or ()), *rows] if cores and c > cores}
    least = floor_for(budget, len(capped), cores)
    plan = {s: max(least, round(c * scale, 2), round(floor, 2)) for c, s, _, _, floor in capped}
    # (a declared floor under `least` is not what holds its service: the least is — the head does not name it)
    held = [(s, floor) for c, s, _, _, floor in capped if floor and c * scale < floor and floor >= least]
    head = ("# GENERATED by scripts/perf-profile-apply — do not edit. Gate G65 (cpu-budget-lint.py).\n"
            f"# Enabled services declare {total:.2f} vCPU of caps; the profile's budget is {budget:.2f}\n"
            f"# (host_cpus x cpu_overcommit), so the caps are scaled by {scale:.3f} (floor {least:g}).\n"
            + (f"# {len(held)} service(s) declare a floor of their own (reservations.cpus or x-cpu-floor), held AT\n"
               f"# it, the budget taken out of the rest first: "
               + ", ".join(f"{s} {f:g}" for s, f in sorted(held)) + ".\n" if held else "")
            + f"# The plan's own sum is {sum(plan.values()):.2f} vCPU"
            + (f" — above the budget: no service is planned under {least:g} of a core (floor_for).\n"
               if sum(plan.values()) > budget else ".\n")
            + f"# `{PLAN}` is that scale per service, told to the kernel after every `up` (docker update) —\n"
            "# never part of a container's configuration. `services:` is merged LAST by\n"
            "# reconcile.compose_files() and holds only a cap this machine has too few cores to create.\n")
    body = yaml.safe_dump({"services": created, PLAN: plan}, sort_keys=True, allow_unicode=True)
    # The writer makes its own directory, and only now: the state has been read (`main`), so a first
    # run has its platform.state.yaml before `.generated/` exists — which `reconcile.ensure_state`
    # reads as "this checkout has compiled before" (DGO-1023).
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(head + body, encoding="utf-8", newline="\n")
    return scale, sum(1 for c, s, *_ in capped if plan[s] < c)


EMULATED = "this machine's CPU is emulated"   # the uncapped plan's header says it; G65 reads it


def _render_uncapped(rows, budget, path, every=None):
    """render_overlay on an emulated CPU: every capped service created uncapped, and no plan."""
    total = sum(c for c, *_ in rows)
    # one dict each: a shared one would be written as YAML anchors and aliases
    created = {s: {"deploy": {"resources": {"limits": {"cpus": "0"}}}} for _c, s, *_ in [*(every or ()), *rows]}
    # the first two lines as render_overlay writes them: G65 reads them to tell a current plan
    head = ("# GENERATED by scripts/perf-profile-apply — do not edit. Gate G65 (cpu-budget-lint.py).\n"
            f"# Enabled services declare {total:.2f} vCPU of caps; the profile's budget is {budget:.2f}\n"
            f"# — and {EMULATED} (systemd-detect-virt: qemu), so none is capped: a cap\n"
            "# is a share of a native core, and an emulated one does about a twentieth of its work\n"
            "# (render_overlay). `services:` creates every capped service with cpus '0' (no limit); the\n"
            "# plan tells the kernel nothing.\n")
    body = yaml.safe_dump({"services": created, PLAN: {}}, sort_keys=True, allow_unicode=True)
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(head + body, encoding="utf-8", newline="\n")
    print(f"      emulated CPU: {len(created)} cap(s) lifted")
    return 1.0, 0


def apply(path, running, docker=("docker",), dry=False):
    """Tell the kernel the plan: `running` is the `<container id> <service>` lines of this office's
    containers; each whose quota is not its service's planned one gets it. Returns what was changed
    — or, with `dry`, what would be (scripts/config-by-caller.sh asks exactly that).

    A container compose has just created holds its DECLARED cap until this runs — seconds at a
    higher cap (or a lower one, where the plan's floor is above it), on the way to the right one. A restart
    keeps what was set; only a re-creation loses
    it, and a re-creation is an `up`, which is followed by this.
    """
    plan = (yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8")) or {}).get(PLAN) or {}
    want = {cid: float(plan[svc]) for cid, svc in (ln.split()[:2] for ln in running if len(ln.split()) >= 2)
            if svc in plan}
    if not want:
        return []
    shown = subprocess.run([*docker, "inspect", "--format", "{{.Id}} {{.HostConfig.NanoCpus}} {{.Name}}", *want],
                           capture_output=True, text=True).stdout
    changed = []
    for full, nano, name in (ln.split() for ln in shown.splitlines() if len(ln.split()) == 3):
        cpus = next(v for cid, v in want.items() if full.startswith(cid))
        if int(nano) != round(cpus * 1e9):
            ok = dry or subprocess.run([*docker, "update", "--cpus", f"{cpus:g}", full],
                                       capture_output=True, text=True).returncode == 0
            changed.append((name.lstrip("/"), int(nano) / 1e9, cpus, ok))
    return changed


PRIORITY = REPO / "platform" / "profiles" / "priority.yml"


def weights_for(services, pr):
    """{service: CPU weight} for the services that run together here. The tier is the declared one, or the default;
    a service that `yields_to` another goes to `background` while that other one runs on the same machine."""
    weights, here = pr.get("weights") or {}, set(services)
    tier_of = {svc: t for t, names in (pr.get("tiers") or {}).items() for svc in (names or [])}
    for svc, firsts in (pr.get("yields_to") or {}).items():
        if here & set(firsts or []):
            tier_of[svc] = "background"
    found = {svc: weights.get(tier_of.get(svc, pr.get("default") or "user")) for svc in here}
    return {svc: int(w) for svc, w in found.items() if w}


def apply_weights(running, docker=("docker",), dry=False):
    """The office's priority (platform/profiles/priority.yml) told to the kernel as each running container's CPU
    weight (`docker update --cpu-shares`): a recording, the core, then the person, then the lanes, then what is
    scheduled. A weight limits nothing on an idle machine; it orders who waits on a busy one. Returns what was
    changed."""
    if not PRIORITY.exists():
        return []
    pr = yaml.safe_load(PRIORITY.read_text(encoding="utf-8")) or {}
    rows = [parts for parts in (ln.split() for ln in running) if len(parts) >= 2]
    weight = weights_for([parts[1] for parts in rows], pr)
    want = {parts[0]: weight[parts[1]] for parts in rows if parts[1] in weight}
    if not want:
        return []
    shown = subprocess.run([*docker, "inspect", "--format", "{{.Id}} {{.HostConfig.CpuShares}} {{.Name}}", *want],
                           capture_output=True, text=True).stdout
    changed = []
    for full, shares, name in (ln.split() for ln in shown.splitlines() if len(ln.split()) == 3):
        w = next(v for cid, v in want.items() if full.startswith(cid))
        if int(shares) != w:
            ok = dry or subprocess.run([*docker, "update", "--cpu-shares", str(w), full],
                                       capture_output=True, text=True).returncode == 0
            changed.append((name.lstrip("/"), int(shares), w, ok))
    return changed


def builder_weight(pr):
    """The CPU weight priority.yml gives the engine's image builder (a tier's name), or None."""
    return (pr.get("weights") or {}).get(pr.get("builder"))


#: both kernels' names for the weight: `cpu.shares` (cgroup v1), `cpu.weight` (v2: 2..262144 told as 1..10000)
BUILDER_SH = ('n=0; for d in $(find /cg -maxdepth 4 -type d -path "*docker*" -name buildkit); do '
              'if [ -f $d/cpu.shares ]; then echo $1 >$d/cpu.shares && n=1; '
              'elif [ -f $d/cpu.weight ]; then echo $((1 + ($1 - 2) * 9999 / 262142)) >$d/cpu.weight && n=1; fi; done; '
              '[ $n = 1 ]')


def apply_builder(docker=("docker",), dry=False, stamp=None, boot=None):
    """The builder's weight told to the kernel. `docker update` knows containers only, and a build runs in a cgroup of
    the engine's own, so it is written there by a small container, from an image that already runs here. The cgroup
    lives until the machine restarts: once a boot is enough. True when it was told now, False when refused, None when
    there was nothing to do (told already, none declared, or no build ran yet)."""
    pr = yaml.safe_load(PRIORITY.read_text(encoding="utf-8")) or {} if PRIORITY.exists() else {}
    w = builder_weight(pr)
    stamp = stamp or REPO / "data" / ".locks" / "builder-weight"
    try:
        boot = boot or pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if not w or (stamp.exists() and stamp.read_text().strip() == f"{boot} {w}"):
            return None
    except OSError:
        return None                                      # not a Linux host of its own: the weights stay the engine's
    if dry:
        return True
    try:
        images = subprocess.run([*docker, "ps", "--format", "{{.Image}}"], capture_output=True, text=True,
                                timeout=60).stdout.split()
        r = None
        for image in dict.fromkeys(i for i in images if "alpine" in i):
            r = subprocess.run([*docker, "run", "--rm", "--pull", "never", "--network", "none", "--user", "0:0",
                                "--cgroupns", "host", "-v", "/sys/fs/cgroup:/cg", "--entrypoint", "sh", image,
                                "-c", BUILDER_SH, "sh", str(w)], capture_output=True, text=True, timeout=120)
            if "No such image" not in r.stderr:          # a container outlives the name of its image
                break
        if r is None:
            return None
        if r.returncode:
            return False if r.stderr.strip() else None   # silent: no build has run since the machine started
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(f"{boot} {w}\n")
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def self_test():
    """--self-test: the render's two branches, on rows made up here. The gates run where
    systemd-detect-virt is absent or names no emulator, so CI never takes the emulated branch itself."""
    import tempfile
    rows = [(0.10, "proxy", "traefik", "0.10", 0.01), (0.5, "pg", "authentik", "0.5", 0.25), (8.0, "big", "x", "8", 0.0)]
    total = sum(c for c, *_ in rows)
    checks = []
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "plan.yml"
        render_overlay(rows, 2.0, p, cores=4, slow=False)
        y = yaml.safe_load(p.read_text(encoding="utf-8"))
        checks.append(("native: only a cap above the cores is created at the cores",
                       y["services"] == {"big": {"deploy": {"resources": {"limits": {"cpus": "4"}}}}}))
        checks.append(("native: over budget, the plan scales the caps down", y[PLAN]["big"] < 4))
        render_overlay(rows, 2.0, pathlib.Path(d) / "off.yml", cores=1, slow=False,
                       every=[*rows, (2.0, "plane", "project-pln", "2", 0.0), (0.5, "small", "z", "0.5", 0.0)])
        yo = yaml.safe_load((pathlib.Path(d) / "off.yml").read_text(encoding="utf-8"))
        checks.append(("native: an app that is off is created at the cores too, the day it is switched on",
                       yo["services"]["plane"]["deploy"]["resources"]["limits"]["cpus"] == "1"
                       and set(yo["services"]) == {"big", "plane"}))
        checks.append(("native: …and takes nothing of the budget while it is off", set(yo[PLAN]) == {"proxy", "pg", "big"}))
        checks.append(("native: a declared floor holds", y[PLAN]["pg"] >= 0.25))
        # the least any service is planned at (floor_for, DGO-2818): the budget's even share, FLOOR..FLOOR_MAX
        checks.append(("native: no service is planned under what the budget affords each (2.0 over 3: a quarter)",
                       y[PLAN]["proxy"] == 0.25 and min(y[PLAN].values()) == 0.25))
        checks.append(("floor: a 6-core office (24 over 66 services) plans nothing under a quarter of a core",
                       floor_for(24.0, 66, 6) == 0.25))
        checks.append(("floor: a small budget shares what it has (8 over 40 → 0.2), and never under FLOOR (2 over 40)",
                       floor_for(8.0, 40) == 0.2 and floor_for(2.0, 40) == FLOOR and floor_for(1.0, 0) == FLOOR))
        checks.append(("floor: the machine's REAL cores bound it, whatever the profile's budget claims "
                       "(16 over 57 on 4 cores → 0.21; over 40 on 2 → 0.15; on 1 → FLOOR)",
                       floor_for(16.0, 57, 4) == 0.21 and floor_for(16.0, 40, 2) == 0.15
                       and floor_for(16.0, 40, 1) == FLOOR))
        checks.append(("floor: a share is rounded DOWN (4 over 27 → 0.14, 8 over 45 → 0.17: up, either passes its room)",
                       floor_for(4.0, 27) == 0.14 and floor_for(8.0, 45) == 0.17))
        checks.append(("floor: the shares alone never pass their room",
                       all(floor_for(b, n) * n <= b + 1e-9 or floor_for(b, n) == FLOOR
                           for b in (2.0, 4.0, 8.0, 16.0, 24.0, 32.0) for n in (3, 20, 27, 40, 45, 57, 66, 120))))
        small = [(0.2, "s%d" % i, "x", "0.2", 0.0) for i in range(40)] + [(8.0, "big", "x", "8", 0.0)]
        render_overlay(small, 4.0, pathlib.Path(d) / "small.yml", cores=4, slow=False)
        ys = yaml.safe_load((pathlib.Path(d) / "small.yml").read_text(encoding="utf-8"))
        checks.append(("floor: on a small machine (4 over 41 services) the least stays FLOOR",
                       min(ys[PLAN].values()) == FLOOR))
        render_overlay(rows, 2.0, p, cores=4, slow=True)
        txt = p.read_text(encoding="utf-8")
        y = yaml.safe_load(txt)
        checks.append(("emulated: every capped service is created uncapped (cpus '0')",
                       {s: v["deploy"]["resources"]["limits"]["cpus"] for s, v in y["services"].items()}
                       == {"proxy": "0", "pg": "0", "big": "0"}))
        checks.append(("emulated: the plan tells the kernel nothing", y[PLAN] == {}))
        render_overlay(rows, 2.0, pathlib.Path(d) / "two.yml", cores=2, slow=True)
        checks.append(("emulated: the render does not depend on the machine's cores",
                       (pathlib.Path(d) / "two.yml").read_text(encoding="utf-8") == txt))
        checks.append(("emulated: no YAML anchors or aliases", "&id" not in txt and "*id" not in txt))
        checks.append(("emulated: G65 still reads the plan as current, and as the emulated one",
                       f"declare {total:.2f} vCPU" in txt[:400] and "budget is 2.00" in txt[:400] and EMULATED in txt[:400]))
    # the floor's two spellings (floor_of): the larger wins, an .env value reaches it, an unset one is no floor
    env = {"AGENT_FLOOR": "1.5"}
    for svc, want, what in (
            ({"deploy": {"resources": {"reservations": {"cpus": "0.25"}}}}, 0.25, "a reservation is a floor"),
            ({"x-cpu-floor": "0.75"}, 0.75, "an x-cpu-floor is a floor"),
            ({"x-cpu-floor": "0.1", "deploy": {"resources": {"reservations": {"cpus": "0.3"}}}}, 0.3,
             "both said: the larger holds"),
            ({"x-cpu-floor": "${AGENT_FLOOR:-0}"}, 1.5, "an x-cpu-floor from .env holds"),
            ({"x-cpu-floor": "${UNSET_FLOOR:-0}"}, 0.0, "an x-cpu-floor whose variable is unset is no floor"),
            ({}, 0.0, "no floor said, none taken")):
        checks.append((f"floor_of: {what}", floor_of(svc, env) == want))
    # the envelope's cores: the profile's, unless this office's .env says its own — a count of THIS machine's
    prof = {"host_cpus": 4, "cpu_overcommit": 4.0}
    for said, want, what in ((None, 4, "no PERF_HOST_CPUS: the profile's cores"),
                             ("6", 6.0, "PERF_HOST_CPUS=6 on a 6-core machine: six, the ratio the profile's"),
                             ("5.5", 5.5, "a fraction of the machine is a claim"),
                             ("0", 4, "0 is no claim"),
                             ("six", 4, "a word is refused"),
                             ("inf", 4, "inf is refused"),
                             ("1e9", 4, "1e9 is refused"),
                             ("6_0", 4, "6_0 (float() reads 60) is refused"),
                             ("60", 4, "more cores than the machine has is refused")):
        got = envelope(prof, {"PERF_HOST_CPUS": said} if said else {}, machine=6)
        checks.append((f"envelope: {what}", got[0] == want and got[1] == 4.0
                       and (said in (None, "6", "5.5") or "ignored" in got[2] or said == "0")))
    with tempfile.TemporaryDirectory() as d:
        # the wiring: declared() reads a service's x-cpu-floor, its value from .env, on a checkout made here
        global REPO
        saved, REPO = REPO, pathlib.Path(d)
        try:
            (REPO / "platform-base").mkdir()
            (REPO / "apps" / "agents").mkdir(parents=True)
            (REPO / "apps" / "agents" / "docker-compose.yml").write_text(
                "services:\n  agents:\n    deploy: {resources: {limits: {cpus: '${AGENTS_CPUS:-2}'}}}\n"
                "    x-cpu-floor: ${AGENTS_FLOOR:-0}\n", encoding="utf-8")
            got = declared({"AGENTS_FLOOR": "2"}, {"agents"})
            unset = declared({}, {"agents"})
            (REPO / "apps" / "torn").mkdir()
            (REPO / "apps" / "torn" / "docker-compose.yml").write_text("services: {a: [\n", encoding="utf-8")
            every = declared({"AGENTS_FLOOR": "2"}, None)
        finally:
            REPO = saved
        checks.append(("declared: a service's x-cpu-floor from .env is its floor",
                       got == [(2.0, "agents", "agents", "${AGENTS_CPUS:-2}", 2.0)] and unset[0][4] == 0.0))
        checks.append(("declared: every app's caps, and a file that does not parse leaves only itself out", every == got))
        # the HP's case: the agents' container declares 2, the rest is far over a budget of 4 — its floor holds it
        p = pathlib.Path(d) / "agents.yml"
        render_overlay(got + [(6.0, "rest", "x", "6", 0.0)], 4.0, p, cores=6, slow=False)
        y = yaml.safe_load(p.read_text(encoding="utf-8"))
        checks.append(("native: a floor equal to its cap keeps the whole cap; the rest shares what is left",
                       y[PLAN]["agents"] == 2.0 and y[PLAN]["rest"] <= 2.0 and sum(y[PLAN].values()) <= 4.0))
    real = subprocess.run
    for said, want in (("qemu\n", True), ("kvm\n", False), ("none\n", False), (None, False)):
        def fake(*a, said=said, **k):
            if said is None:
                raise FileNotFoundError("systemd-detect-virt")
            return subprocess.CompletedProcess(a, 0, stdout=said, stderr="")
        subprocess.run = fake
        try:
            got = emulated()
        finally:
            subprocess.run = real
        checks.append((f"emulated() is {want} when systemd-detect-virt says {said.strip() if said else 'nothing (absent)'}",
                       got is want))
    # the office's own priority.yml, as apply_weights reads it (DGO-3975)
    pr = yaml.safe_load(PRIORITY.read_text(encoding="utf-8")) or {}
    alone = weights_for(["hear", "ci-runner-agent", "newsflow", "console"], pr)
    checks.append(("priority: a person's voice note never weighs less than the build runner beside it",
                   alone["hear"] >= alone["ci-runner-agent"] > alone["newsflow"] and alone["console"] > alone["hear"]))
    meets = weights_for(["hear", "meet-jibri", "meet-jvb", "console"], pr)
    checks.append(("priority: where meetings are recorded, the recorder is first and the transcriber last",
                   min(meets["meet-jibri"], meets["meet-jvb"]) > meets["console"] > meets["hear"]
                   and meets["hear"] == alone["newsflow"]))
    unknown = sorted({t for t in (pr.get("tiers") or {}) if t not in (pr.get("weights") or {})})
    checks.append((f"priority: every tier has a weight{': not ' + ', '.join(unknown) if unknown else ''}", not unknown))
    # the image builder's own weight (DGO-4772)
    checks.append(("priority: the image builder is before an unnamed service, behind the answer a person waits for",
                   pr["weights"]["user"] < (builder_weight(pr) or 0) < pr["weights"]["answer"]))
    with tempfile.TemporaryDirectory() as d:
        ran, code, err, shown = [], 0, "", "x/y:1\ngone:1-alpine\nredis:7-alpine\n"

        def engine(cmd, **k):
            ran.append(cmd)
            if "gone:1-alpine" in cmd:
                return subprocess.CompletedProcess(cmd, 125, stdout="", stderr="No such image: gone:1-alpine")
            return subprocess.CompletedProcess(cmd, 0 if cmd[1] == "ps" else code, stdout=shown, stderr=err)
        subprocess.run, stamp = engine, pathlib.Path(d) / "s"
        try:
            code = 1
            none_yet = apply_builder(stamp=stamp, boot="b1")
            err = "denied"
            refused = apply_builder(stamp=stamp, boot="b1")
            code, err = 0, ""
            first = apply_builder(stamp=stamp, boot="b1")
            told, again = len(ran), apply_builder(stamp=stamp, boot="b1")
            asked, restarted = len(ran) - told, apply_builder(stamp=stamp, boot="b2")
        finally:
            subprocess.run = real
        checks.append(("builder: told from an image that runs here, with its weight",
                       first is True and "redis:7-alpine" in ran[-1] and ran[-1][-1] == str(builder_weight(pr))))
        checks.append(("builder: once a boot, and again after a restart", again is None and not asked and restarted is True))
        checks.append(("builder: no build yet is no failure, a refusal is one, and neither is remembered as told",
                       none_yet is None and refused is False))
    for name, ok in checks:
        print(("  ok    " if ok else "  FAIL  ") + name)
    good = sum(1 for _, ok in checks if ok)
    print(f"cpu-budget-lint self-test: {good}/{len(checks)} passed")
    return 0 if good == len(checks) else 1


def tell(path, running, dry=False):
    """The caps and the weights of these containers, each change said; False when the engine refused one."""
    changed = apply(path, running, dry=dry)
    for name, was, now, ok in changed:
        print(f"cpu: {name} {was:g} -> {now:g}" + ("" if ok else " — REFUSED by the engine"), flush=True)
    weighed = apply_weights(running, dry=dry)
    for name, was, now, ok in weighed:
        print(f"cpu weight: {name} {was} -> {now}" + ("" if ok else " — REFUSED by the engine"), flush=True)
    return all(ok for *_, ok in changed + weighed)


def follow(path, project, docker=("docker",)):
    """--follow PLAN PROJECT, beside an `up` until it is ended (lib.sh cpu_caps_follow): each container of the project
    is told its cap and its weight the moment it starts, not after the `up`. On 2026-12-29 at a load of 100 a recreated
    bina-claude started on the engine's default weight, 1024 beside the others' 16384, got a tenth of a core and never
    turned healthy — and `up --wait` waited for its health before the weights were told (DGO-3360)."""
    parent = os.getppid()
    events = subprocess.Popen([*docker, "events", "--filter", "type=container", "--filter", "event=start", "--filter",
                               f"label=com.docker.compose.project={project}", "--format",
                               '{{.Actor.ID}} {{index .Actor.Attributes "com.docker.compose.service"}}'],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        rest = b""
        while os.getppid() == parent:             # an `up` that was killed leaves no follower behind
            if not select.select([events.stdout], [], [], 5)[0]:
                continue
            got = os.read(events.stdout.fileno(), 65536)
            if not got:
                return 0                          # the engine ended the stream: the pass after the `up` tells the rest
            *lines, rest = (rest + got).split(b"\n")
            tell(path, [ln.decode("utf-8", "replace") for ln in lines])
    finally:
        events.kill()
        events.wait()
    return 0


def main():
    if "--self-test" in sys.argv:
        return self_test()
    if "--follow" in sys.argv:
        at = sys.argv.index("--follow")
        return follow(sys.argv[at + 1], sys.argv[at + 2])
    if "--apply" in sys.argv:
        dry = "--dry-run" in sys.argv
        ok = tell(sys.argv[sys.argv.index("--apply") + 1], sys.stdin.read().splitlines(), dry=dry)
        built = apply_builder(dry=dry)
        if built is not None:
            print("cpu weight: the image builder" + ("" if built else " — REFUSED by the engine"), flush=True)
        return 0 if ok and built is not False else 1
    verbose = "--verbose" in sys.argv
    env = _g30.read_env()
    state = reconcile.load_state()
    enabled = _g30.enabled_apps(state)
    profiles = yaml.safe_load((REPO / "platform/profiles/perf-profiles.yml").read_text(encoding="utf-8")) or {}
    prof = (sys.argv[sys.argv.index("--profile") + 1] if "--profile" in sys.argv
            else env.get("PERFORMANCE_PROFILE") or state.get("performance_profile") or "prod")
    if prof not in profiles:
        print(f"G65 FAIL — unknown performance profile {prof!r} (known: {', '.join(sorted(profiles))})")
        return 1
    p = profiles[prof] or {}
    host_cpus, ratio, said = envelope(p, env)
    if not host_cpus or not ratio:
        print(f"G65 FAIL — profile {prof!r} declares no CPU envelope (host_cpus + cpu_overcommit).")
        print("  Add both beside host_mem / mem_overcommit in platform/profiles/perf-profiles.yml.")
        return 1
    budget = float(host_cpus) * float(ratio)
    rows = declared(env, enabled, _g30.off_part_services(state))
    total = sum(c for c, *_ in rows)
    print(f"G65 — profile {prof!r}: host_cpus {float(host_cpus):g} ({said}) x{float(ratio):g} = {budget:g} vCPU budget")
    # The envelope is a claim about THIS machine. A profile whose host_cpus is more than the box has
    # renders a plan sized for a machine that is not there: examplef (2 vCPU) ran `ci-small`
    # (host_cpus 4, budget 16) for weeks, and the recorder's cap came out at 0.48 of a core
    # (issues/examplef-perf-profile-declares-four-cores-on-a-two-core-box.yaml, 2026-10-26). Said,
    # not failed: CI renders on runners of every size, and the selector is where the choice is made.
    machine = os.cpu_count() or 0
    if machine and float(host_cpus) > machine:
        print(f"G65 WARNING — profile {prof!r} declares host_cpus {float(host_cpus):g} ({said}), this machine has {machine}: "
              f"the budget is {budget / machine:.1f}x the box. `python3 platform/manager/select-profile.py "
              f"--explain` names the profile whose envelope fits; PERFORMANCE_PROFILE in .env adopts it.")
    print(f"      {len(enabled)} enabled app(s), {len(rows)} capped service(s), declared sum {total:.2f} vCPU")
    if verbose:
        for c, sname, app, raw, _floor in sorted(rows, reverse=True)[:15]:
            print(f"        {c:5.2f}  {app}/{sname:30} {raw}")
    if "--render" in sys.argv:
        out = sys.argv[sys.argv.index("--render") + 1]
        scale, n = render_overlay(rows, budget, out, every=declared(env, None))
        print(f"      rendered {out}: {n} cap(s) scaled by {scale:.3f}")
        return 0        # the render IS the remedy: the caps scaled to the budget, none under floor_for()
    # The rendered plan IS the remedy: when .generated/cpu-budget.yml exists and was rendered for
    # this profile against this declared sum, every `up` is followed by its application to the
    # running containers, and the check passes on it. A stale plan (different sum) does not count.
    ov = REPO / ".generated" / "cpu-budget.yml"
    if total > budget and ov.exists():
        head = ov.read_text(encoding="utf-8")[:400]
        if f"declare {total:.2f} vCPU" in head and f"budget is {budget:.2f}" in head and EMULATED in head:
            print(f"G65 PASS — over budget on paper ({total:.2f} > {budget:g}), and {EMULATED}: the "
                  "rendered plan .generated/cpu-budget.yml caps no service.")
            return 0
        if f"declare {total:.2f} vCPU" in head and f"budget is {budget:.2f}" in head:
            print(f"G65 PASS — over budget on paper ({total:.2f} > {budget:g}), but the rendered plan "
                  f".generated/cpu-budget.yml scales the enabled caps to it (its head says the plan's own sum; "
                  "applied after every `up`).")
            return 0
        print("      (.generated/cpu-budget.yml is STALE — rendered for another sum/profile; re-run perf-profile-apply)")
    if total > budget:
        print(f"G65 FAIL — declared caps exceed the budget by {total - budget:.2f} vCPU "
              f"({total / budget:.1f}x). Run `python3 scripts/perf-profile-apply` to render the")
        print("  scaling plan, or raise `cpu_overcommit` for this profile and say why.")
        return 1
    print("G65 PASS — declared CPU caps fit the profile's machine.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
