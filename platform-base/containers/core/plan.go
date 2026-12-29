package engine

import (
	"fmt"
	"io"
	"path"
	"strings"
)

// writePlan prints — never runs — what `dgo run` does to provision the engine on this system, in
// its order: the hand-off into the engine host (dgo.cmd → WSL, engine.sh → Lima), need_docker
// there, then the adaptations dgo makes to that host before the stack itself comes up. Where the
// look could tell whether a branch applies, the step says so ("here: …"); where it could not, every
// branch is printed with its condition. TestPlanQuotesDgo holds each command to the bash it copies.
func writePlan(w io.Writer, m *machine) {
	fmt.Fprintf(w, "dgo engine plan · %s · how `dgo run` provisions %s — printed, never run\n", m.goos, m.kind)
	p := &planner{w: w}
	switch m.goos {
	case "windows":
		m.planWindows(p)
	case "darwin":
		m.planMac(p)
	case "linux":
		m.planInside(p, m.root)
	case "android":
		fmt.Fprintln(w, OnAndroid)
	}
}

// planner numbers the steps: why each runs, then its exact commands.
type planner struct {
	w io.Writer
	n int
}

func (p *planner) step(why string, cmds ...string) {
	p.n++
	fmt.Fprintf(p.w, "%2d. %s\n", p.n, why)
	p.cmds(cmds...)
}

func (p *planner) sub(why string, cmds ...string) {
	fmt.Fprintf(p.w, "    %s\n", why)
	p.cmds(cmds...)
}

func (p *planner) cmds(cmds ...string) {
	for _, c := range cmds {
		fmt.Fprintf(p.w, "      %s\n", c)
	}
}

// here is what the look found about a branch; nothing when the engine host could not be asked.
func (m *machine) here(yes bool, ifYes, ifNo string) string {
	switch {
	case !m.asked:
		return ""
	case yes:
		return " — here: " + ifYes
	}
	return " — here: " + ifNo
}

// planWindows is dgo.cmd: the checkout found in the distro, the two Windows objects the distro
// cannot reach (the keepalive task, the firewall), and the hand-off.
func (m *machine) planWindows(p *planner) {
	ps := func(script string, args ...string) string {
		return strings.TrimSpace(`powershell -NoProfile -ExecutionPolicy Bypass -File "` +
			join("windows", m.root, "scripts", "windows", script) + `" ` + strings.Join(args, " "))
	}
	in := or(m.inHost, "<this checkout, as wslpath -a gives it>")
	p.step("dgo.cmd finds this checkout inside the distro — no distro, no run: \"could not resolve this directory inside the WSL distro '"+distro+"'\"",
		`wsl.exe -d `+distro+` -e wslpath -a "`+m.root+`"`)
	p.step("reboot survival: a Task Scheduler task starts the distro at boot (WSL is on-demand); it never fails the run",
		ps("platform-keepalive.ps1", "-Install"))
	p.step("the Windows firewall, converged onto the tunnel's UDP port .env declares (it asks consent once, only when a rule must change)",
		ps("firewall-converge.ps1"))
	p.step("the hand-off: everything below runs inside the distro, as root, on this same checkout",
		`wsl.exe -d `+distro+` -u root -- bash -lc "cd '`+in+`' && ./dgo run"`)
	m.planInside(p, in)
	p.step("after the run, the firewall again: a fresh office declares its tunnel port during its first run",
		ps("firewall-converge.ps1"))
}

// planMac is engine.sh exec: the pinned runtime, the guest created or started, the power agent, and
// the hand-off.
func (m *machine) planMac(p *planner) {
	lima := "LIMA_HOME=" + m.limaHome + " " + m.limactl
	rosetta, handoff := "", ""
	if m.rosetta {
		rosetta = " '--set=.vmOpts.vz.rosetta.enabled=true | .vmOpts.vz.rosetta.binfmt=true'"
	}
	if m.handoff != "" {
		handoff = m.handoff + " "
	}
	create := lima + " start --name=" + m.inst + " --tty=false --cpus=" + m.cpus + " --memory=" + m.mem + " --disk=" + m.disk +
		" --mount=" + m.home + ":w" + rosetta + " " + m.root + "/packaging/macos/engine.yaml"
	// engine.sh since 3aa885ee7 (DGO-1964): a start waits 4 minutes, not limactl's 10, for a «running» that a
	// stopped guest's frozen probe may never send
	start := lima + " start --tty=false --timeout=4m " + m.inst
	landed := ""
	if m.limaOK {
		landed = " — here: it has landed"
	}
	p.step("dgo hands every verb but `engine` to the guest: one checkout, one engine, never Docker Desktop",
		"bash packaging/macos/engine.sh exec -- ./dgo run")
	p.step("the runtime: Lima, pinned and sha256-verified, under ~/.bbox/macos — downloaded only when it is missing"+landed,
		"bash packaging/macos/fetch-runtime.sh")
	switch {
	case !m.limaOK:
		p.step("the guest "+m.inst+": created when it does not exist (Ubuntu 24.04 + Docker CE 28.5.2 pinned by engine.yaml; the checkout must be under $HOME), started when it is stopped", create, start)
	case m.state == "":
		p.step("create the guest "+m.inst+" — here: it does not exist (Ubuntu 24.04 + Docker CE 28.5.2 pinned by engine.yaml; the checkout must be under $HOME)", create)
	case m.state != "Running":
		p.step("start the guest "+m.inst+" — here: "+m.state, start)
	default:
		p.step("the guest " + m.inst + " — here: Running, nothing to start")
	}
	if m.state != "Running" {
		p.step("prove dockerd answers inside it, else: engine is up but dockerd does not answer inside it",
			lima+" shell --workdir / "+m.inst+" sudo docker version --format '{{.Server.Version}}'")
	}
	p.step("the power agent keeps the Mac awake by the console's policy, tied to the guest's host agent (none with BBOX_POWER_AGENT=0)",
		"nohup /usr/bin/python3 "+m.root+"/packaging/macos/power-agent.py --repo "+m.root+" --watch-pid <the guest's ha.pid> &")
	p.step("the hand-off: everything below runs inside the guest, as root, at the same path (the Mac's LAN address and UDP port go along only when this engine forwards one, DGO_GIT_OVERRIDE and the owner's DGO_OWNER_EMAIL, DGO_MANAGER_EMAIL, DGO_OWNER_TELEGRAM only when set)",
		lima+" shell --workdir "+m.root+" "+m.inst+" -- sudo --preserve-env=OVERLAYS,DGO_DOCKER_HOST,BBOX_WITH_BROWSER42,FORCE,PERFORMANCE_PROFILE env DGO_IN_GUEST=1 "+handoff+"./dgo run")
	m.planInside(p, m.root)
	p.step("after the run, one look at the pair tunnel's UDP forward (post_run_udp_note) — said only when .env publishes a port the Mac holds no socket for")
}

// planInside is `dgo run` inside the engine host, in dgo's order: lib.sh's pick when dgo loads,
// need_docker, then what dgo adapts on that host — the .env a sandbox or the macOS guest generates,
// the profile, the ccr_* steps — with the stack's own steps named where they fall between them.
func (m *machine) planInside(p *planner, root string) {
	sock := or(m.sock, formerSock) // lib.sh's default where nothing could be asked: the former path, this release
	at := or(m.sockAt, sock)
	var probes []string
	for _, ep := range []string{"unix://" + sock, `"$DOCKER_HOST"`, "unix:///var/run/docker.sock", "unix:///run/docker.sock"} {
		probes = append(probes, "docker -H "+ep+" info --format '{{.OperatingSystem}}'")
	}
	probes[1] += "   (only when DOCKER_HOST is set)"
	p.step("dgo loads scripts/lib.sh, and lib.sh picks the engine right there (dgo_select_engine): DGO_DOCKER_HOST as given, else the first of these "+
		"that answers and is not Docker Desktop — exported as DOCKER_HOST, and a unix one as BBOX_DOCKER_SOCK too"+
		m.here(m.dockerHost != "", m.dockerHost, "none answers yet"), probes...)
	p.step("need_docker: the docker CLI on PATH, else: docker not found — run: dgo install <debian|windows>"+
		m.here(m.have["docker"] != "", m.have["docker"], "missing — dgo run stops here"), "command -v docker")
	moved := ""
	switch {
	case !m.asked:
	case m.migrates:
		moved = " — here: it runs, and docker.service keeps running on " + formerSock + " until its next start"
	default:
		moved = " — here: nothing to do"
	}
	if !m.asked || m.systemd { // a drop-in is systemd's: without it there is nothing to move
		p.step("the socket's new name (migrate_engine_name, cli-105), only with systemd when the drop-in is the one dgo wrote "+
			"before — "+formerSock+" alone — and that is a socket (an edited one is left as it is); as root, or `sudo -n` — "+
			"else it waits for a run that has them: \""+migrateSaid+"\" — no restart"+moved,
			"tee "+dropInConf+".new (the drop-in below) && mv "+dropInConf+".new "+dropInConf+"   (a failed write leaves the old one)",
			"systemctl daemon-reload",
			"ln -s "+formerSock+" "+projectSock+"   (only when "+projectSock+" is not there yet: the new name answers at once)")
	}
	var here string
	switch {
	case !m.asked:
	case m.have["docker"] == "":
		here = " — here: not reached, dgo run stops at the docker CLI"
	case m.sockAtKind == "socket" && m.sockAt != m.sock:
		here = " — here: nothing to do — lib.sh picked " + m.dockerHost + " when dgo loaded, so BBOX_DOCKER_SOCK is " + m.sockAt + ", a socket"
	case m.sockAtKind == "socket":
		here = " — here: nothing to do, " + at + " is a socket"
	case m.have["dockerd"] == "":
		here = " — here: nothing to do, no dockerd on PATH"
	case !m.systemd:
		here = " — here: it runs, and dgo starts dockerd itself"
	case m.dropInSame:
		here = " — here: it runs, and the drop-in on disk is already this one: nothing is rewritten, docker.service is not restarted"
	default:
		here = " — here: it runs: the drop-in is written and docker.service restarted — every container restarts with it"
	}
	p.step("the project socket " + at + " (ensure_project_engine), only when BBOX_DOCKER_SOCK — as lib.sh left it — is not a socket and dockerd is on PATH; " +
		"as root, or `sudo -n` before each command — else: cannot provision " + at + " (needs root or passwordless sudo) — using whichever daemon answers" + here)
	if !m.asked || m.systemd {
		cmd := "printf '%s\\n'"
		for _, l := range strings.Split(dropIn(at), "\n") {
			cmd += " '" + l + "'"
		}
		p.sub("with systemd (`systemctl cat docker.service` answers) the drop-in is written only when it differs — \"teaching docker.service to listen on "+at+"…\":",
			"mkdir -p "+path.Dir(dropInConf), cmd+" | tee "+dropInConf, "systemctl daemon-reload", "systemctl restart docker.service")
	}
	if !m.asked || !m.systemd {
		said, flags := "", ""
		if m.mirror != "" { // the sandbox's pull-through mirror (dgo's need_docker, d5d803b6)
			said, flags = ", mirror "+m.mirror, " --registry-mirror "+m.mirror
		}
		p.sub("without systemd (the cloud sandbox) dgo owns the daemon, detached from the calling session — \"no docker daemon — starting dockerd on "+at+" (DOCKER_MIN_API_VERSION=1.24"+said+")…\":",
			"setsid env DOCKER_MIN_API_VERSION=1.24 dockerd "+listen(at)+" -H unix:///var/run/docker.sock"+flags+" >\"$DGO_TMP/dockerd.log\" 2>&1 </dev/null &")
	}
	p.sub("then up to 30 s for " + at + " to appear")
	if !m.asked || !m.systemd { // only the dockerd dgo starts: systemd's restart returns once it is ready
		p.sub("then, a dockerd dgo started that made its socket, up to 60 s for the daemon to answer on it")
	}
	p.step("only when lib.sh picked nothing: the selection again after the socket step; still nothing: the socket step and the selection once more, then the refusal: " +
		notReachable(sock) + m.here(m.dockerHost == "", "nothing answers now, so dgo run takes this way", "skipped, lib.sh picked "+m.dockerHost))
	p.sub("then heavy_admit \"dgo run\": one heavy job at a time on this engine, admitted when memory allows (dgo's, not the engine's)")
	gen := "CI_DEPLOYMENT_NAME=local bash scripts/ci-env.sh"
	switch {
	case m.goos == "darwin" || m.inGuest:
		gen = "CI_DEPLOYMENT_NAME=local CI_EDGE_PORT=8080 bash scripts/ci-env.sh"
	case m.sandbox:
		gen = "bash scripts/ci-env.sh"
	}
	pn := m.project
	if pn == "" {
		pn = "<the checkout's compose project>"
	}
	label := "label=com.docker.compose.project=" + pn
	skip := ".env exists"
	runs := "it runs (" + m.generated() + ")"
	if m.holds == holdsUnasked && !m.envFile {
		runs = "dgo run asks once its engine answers — none: it runs (" + m.generated() + "); some: refused"
	}
	switch {
	case m.envFile:
	case m.holds == holdsUnreached:
		skip = "not reached: dgo run stops at need_docker first"
	case m.holds == holdsData:
		skip = "refused: this checkout's office (" + pn + ") already has containers, volumes or stores in data/ — its .env is missing, not new"
	case m.holds == holdsUnsaid:
		skip = "refused: the engine did not say whether this checkout's office (" + pn + ") " + unsaidTail
	}
	p.step("no .env, on ANY machine (DGO-1782): first, does this checkout's office already hold containers, volumes or stores "+
		"in data/ (lib.sh office_holds_data; a store that moved to data/ by its manifest's data.moved_from, DGO-2019) — some: refused, «its .env is missing, not new. "+heldFix+"»; the engine silent: refused («… "+
		unsaidTail+"»); none: one is generated — in the macOS guest a local one on :8080, on a cloud sandbox (a MITM "+
		"proxy CA) a secretless one, anywhere else a LOCAL office (DEPLOYMENT_NAME=local, every app at <name>.localhost) — and "+
		"dgo run starts over"+m.here(m.generatesEnv(), runs, skip),
		"docker ps -aq --filter "+label, "docker volume ls -q --filter "+label, "python3 "+root+"/scripts/env-secrets.py --moved-data",
		"cd "+root+" && "+gen, "exec ./dgo run")
	p.step("with a .env that names no office — BUSINESS_NAME empty and DEPLOYMENT_DOMAIN beginning with «.» (lib.sh office_unnamed): " +
		"refused, «" + unnamedSaid + "»" + m.here(m.envFile && m.unnamed, "refused", "it names one, or there is none yet"))
	p.sub("then ensure_secrets (DGO-1220): the office's own secrets, filled only while this machine holds none of the office's data volumes; with data nothing is written, and the keys still empty or still a value the template published are named",
		"cd "+root+" && python3 scripts/env-secrets.py --env .env --if-fresh")
	p.sub("then the stack's own first steps: ensure_rendered (the compiler renders .generated/), ensure_network")
	m.planProfile(p)
	p.sub("then the stack's again: foreign_containers (a name this stack needs, held by another compose project, stops the run), run_app_hooks prepare")
	p.step("the hard nofile limit (ulimit -Hn) below PG_NOFILE_HARD (262144): PG_NOFILE_HARD and PG_NOFILE_SOFT are capped to it for this run, else n8n-postgres does not start (ccr_clamp_nofile)")
	p.step("no proxy CA, and the default bridge cannot resolve names: first-party images are built one at a time over the host network (ccr_build_serial); "+
		"dgo run probes it itself, with containers — no probe with DGO_ASSUME_DNS_OK set"+m.here(!m.sandbox, "probed by dgo run", "the proxy step below applies instead"),
		"timeout 60 docker run --rm busybox:latest nslookup deb.debian.org", "timeout 30 docker run --rm busybox:latest true")
	p.step("a MITM proxy CA (PROXY_CA, else " + sandboxCA + ") and CCR_BASES_READY not 1: every base image re-tagged with it (ccr_shadow_bases) — one that cannot be pulled stops the run, said by docker's own words (ccr_pull_base): " +
		"on a full disk base images unavailable — the disk is full (see above): free space, then re-run 'dgo run'; on a network or registry error " +
		"base images unavailable — fix the environment's network policy (see hint above), then re-run 'dgo run' — then the first-party images built one at a time over the host network (ccr_build_serial)" +
		m.here(m.sandbox, "it runs", "no proxy CA, nothing to do"))
	p.sub("then the stack itself, which is not the engine's: docker compose up -d --build --wait, the remaining hooks, convergence")
}

// planProfile is ensure_perf_profile's step, with the profile the look found.
func (m *machine) planProfile(p *planner) {
	pr := m.prof
	written, write := pr.name+" is appended to .env", "printf '\\nPERFORMANCE_PROFILE=%s\\n' "+or(pr.name, "<select-profile.py's answer>")+" >> .env"
	if pr.fill {
		written, write = pr.name+" fills .env's empty PERFORMANCE_PROFILE= line", "sed -i 's/^PERFORMANCE_PROFILE=$/PERFORMANCE_PROFILE="+or(pr.name, "<select-profile.py's answer>")+"/' .env"
	}
	here := m.here(pr.set, "PERFORMANCE_PROFILE="+pr.name+" is in .env", written)
	switch {
	case !m.asked:
	case pr.generated:
		here = " — here: PERFORMANCE_PROFILE=" + pr.name + " comes with the .env scripts/ci-env.sh writes, so it is kept"
	}
	var cmds []string
	if !pr.set {
		cmds = append(cmds, write)
	}
	p.step("size the stack to the engine host (ensure_perf_profile): the PERFORMANCE_PROFILE .env names, else the richest profile of platform/profiles/perf-profiles.yml whose envelope fits (select-profile.py)"+here,
		append(cmds, "python3 scripts/perf-profile-apply --env-only")...)
	p.sub("then every *CPUS= value in .env above the engine host's cores is lowered to its core count (dgo_clamp_cpus_to_host)")
}
