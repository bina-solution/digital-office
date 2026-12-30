#!/bin/bash

# ==============================================================================
#   Robust Deployment Tools Installation Script for Debian/Ubuntu
#
#   This script installs:
#   - Git (Version Control)
#   - Docker Engine & Docker Compose (Containerization)
#   - Google Gemini CLI (via Node.js/npm)
#
#   Features:
#   - Idempotent: Checks if software is already installed before trying to install.
#   - Robust: Exits immediately on error (`set -e`, `set -o pipefail`).
#   - User-Aware: Detects if running as root and uses `sudo` only if necessary
#     and available.
# ==============================================================================

# Exit immediately if a command exits with a non-zero status.
set -e
# Treat errors in a pipeline as a failure.
set -o pipefail

# --- Helper for logging ---
log() {
  echo "--- $1 ---"
}

# --- Step 0: Check for root privileges and set SUDO command ---
SUDO=''
if [ "$(id -u)" -ne 0 ]; then
  log "Script not run as root. Checking for sudo..."
  if ! command -v sudo &> /dev/null; then
    echo "Error: This script requires root privileges. Please run as root or ensure 'sudo' is installed." >&2
    exit 1
  fi
  SUDO='sudo'
  log "Sudo found. Proceeding with sudo for privileged commands."
else
  log "Script run as root. No sudo needed."
fi

# --- Step 1: System Update ---
update_system() {
  log "Updating package lists"
  $SUDO apt-get update
  echo "Package lists updated successfully."
}

# --- Step 1b: Swap (DGO-1991, DGO-1984 line 14) ---
# A fresh server comes with no swap: an 8 GB office then waits on memory (the bring-up's admission) or is killed by the
# kernel at its first peak. One swap file, half the memory up to 4 GB (DGO_SWAP_GB=N to choose, 0 for none), kept in
# fstab. Never under WSL (Windows gives its VM swap), in a container (its host decides), on ZFS (no swap files), where
# swap is already on, or into the disk's last 2 GB. And never a reason to stop: whatever fails is said, the file it
# made is taken back, and the install goes on (the second reader — a refused swapon used to end it before Docker).
ensure_swap() {
  local file="${DGO_SWAP_FILE:-/swapfile}" fstab="${DGO_SWAP_FSTAB:-/etc/fstab}" gb="${DGO_SWAP_GB:-}" mem_kb free_kb fs
  if grep -qi microsoft "${DGO_PROC_VERSION:-/proc/version}" 2>/dev/null; then
    echo "WSL: its swap is Windows' (.wslconfig) — none made here."; return 0
  fi
  if command -v systemd-detect-virt >/dev/null && systemd-detect-virt -cq; then
    echo "A container: its host decides swap — none made here."; return 0
  fi
  if [ -n "$(swapon --show --noheadings 2>/dev/null)" ]; then echo "Swap is already on."; return 0; fi
  if [ -n "$gb" ] && ! [[ "$gb" =~ ^[0-9]+$ ]]; then
    echo "Warning: DGO_SWAP_GB=$gb is not a whole number of GB — no swap made." >&2; return 0
  fi
  if [ -z "$gb" ]; then
    mem_kb=$(awk '/^MemTotal:/{print $2}' "${DGO_MEMINFO:-/proc/meminfo}" 2>/dev/null)
    [[ "$mem_kb" =~ ^[0-9]+$ ]] || { echo "Warning: the memory could not be read — no swap made." >&2; return 0; }
    gb=$(( (mem_kb + 1048575) / 1048576 / 2 )); [ "$gb" -ge 1 ] || gb=1; [ "$gb" -le 4 ] || gb=4
  fi
  [ "$gb" -gt 0 ] || { echo "DGO_SWAP_GB=0: no swap made."; return 0; }
  free_kb=$(df -Pk "$(dirname "$file")" 2>/dev/null | awk 'NR==2{print $4}')
  [[ "$free_kb" =~ ^[0-9]+$ ]] || { echo "Warning: the disk's free space could not be read — no swap made." >&2; return 0; }
  if [ $(( free_kb / 1048576 )) -lt $(( gb + 2 )) ]; then
    echo "Only $(( free_kb / 1048576 )) GB free: no ${gb} GB swap file made (it would take the disk's last 2 GB)."
    return 0
  fi
  fs=$(stat -f -c %T "$(dirname "$file")" 2>/dev/null || true)
  [ "$fs" != zfs ] || { echo "ZFS holds no swap file — none made here."; return 0; }
  [ ! -e "$file" ] || { echo "Warning: ${file} is already there, and not on — left as it is, no swap made." >&2; return 0; }
  log "Making ${gb} GB of swap at ${file}"
  if ! { $SUDO touch "$file" && { [ "$fs" != btrfs ] || $SUDO chattr +C "$file"; } \
         && { $SUDO fallocate -l "${gb}G" "$file" || $SUDO dd if=/dev/zero of="$file" bs=1M count=$(( gb * 1024 )) status=none; } \
         && $SUDO chmod 600 "$file" && $SUDO mkswap "$file" >/dev/null && $SUDO swapon "$file"; }; then
    $SUDO swapoff "$file" 2>/dev/null || true
    $SUDO rm -f "$file"
    echo "Warning: swap could not be turned on here — none made; the install goes on." >&2
    return 0
  fi
  grep -qsE "^[[:space:]]*${file}[[:space:]]" "$fstab" \
    || echo "${file} none swap sw 0 0" | $SUDO tee -a "$fstab" >/dev/null \
    || echo "Warning: ${fstab} could not be written — swap is on until the next boot." >&2
  echo "Swap on: ${gb} GB (${file}, kept in ${fstab})."
}

# --- Step 2: Install Git ---
install_git() {
  log "Checking for Git"
  if command -v git &> /dev/null; then
    echo "Git is already installed."
    return
  fi

  log "Installing Git"
  $SUDO apt-get install -y git
  echo "Git installed successfully."
}

# --- Step 2b: Python and its YAML reader ---
# `dgo run` compiles the office on this machine with python3 and PyYAML. A cloud image and GitHub's runners have both, a
# plain Debian or Ubuntu does not: there the first run stopped at «PyYAML required», after Docker and before any link
# (DGO-3804, a bare Ubuntu 24.04 on the Dell, 2026-12-29).
install_python() {
  log "Checking for Python and PyYAML"
  if python3 -c 'import yaml' &> /dev/null; then
    echo "Python and PyYAML are already installed."
    return
  fi
  log "Installing Python and PyYAML"
  $SUDO apt-get install -y python3 python3-yaml
  # a python3 of someone's own, before the system's on the PATH, does not see the package: said now, not at the first run
  python3 -c 'import yaml' &> /dev/null \
    || echo "Warning: $(command -v python3) does not read YAML; the DGO needs it: $(command -v python3) -m pip install pyyaml" >&2
}

# --- Step 3: Install Docker and Docker Compose ---
# Docker CE 28.5.2 + compose 2.40.3, PINNED and held — the same engine as packaging/macos/engine.yaml,
# the Windows distro and the production VPS. Docker 29 raised the daemon's hard API floor to 1.40,
# and traefik v3.3's docker client speaks 1.24: on 29 traefik starts, reports healthy, discovers
# zero routers and every host 404s (CLAUDE.md, "Docker 29 does not work, and fails silently").
# An unpinned `apt-get install docker-ce` installs 29 today, so a fresh machine provisioned by this
# script used to be broken on arrival — the remote-dgo-extend app provisions every new office here.
DOCKER_MAJOR=28
DOCKER_VER=5:28.5.2
COMPOSE_VER=2.40.3
# The two packages docker-ce pulls in, pinned and held beside it (DGO-2540): unpinned, a fresh machine took
# whatever containerd and buildx the repository carried that day. These are what the MacBook's engine runs
# (2026-11-25), published for Debian bookworm/trixie and Ubuntu jammy/noble, amd64 and arm64 alike.
CONTAINERD_VER=2.3.5
BUILDX_VER=0.37.1
# Docker's apt signing key — the fingerprint docs.docker.com publishes. The key file is refused unless it holds
# that one primary key and no other, so the repository it signs for cannot be signed by anyone else's key.
DOCKER_KEY_FPR=9DC858229FC7DD38854AE2D88D81803C0EBFCD88

# /etc/docker/daemon.json — the engine settings this platform needs on EVERY host, written once,
# only when absent (an operator's own daemon.json is never overwritten).
#   live-restore: containers keep running across a dockerd restart/upgrade. Measured 2026-09-29 on a
#     customer laptop (WSL2): without it one `systemctl restart docker` = ~6 min of the whole office
#     down (stop timed out after 3m22s, start took 2m41s) and one container never came back.
#     `dgo` itself restarts the daemon when it provisions the project socket, so this is the one
#     setting that turns that into a non-event.
#   log-opts: a bounded json-file log per container, so a chatty service cannot fill the disk.
configure_docker_daemon() {
  local f=/etc/docker/daemon.json
  if [ -s "$f" ]; then
    grep -q '"live-restore"' "$f" || echo "Note: $f exists without live-restore — add \"live-restore\": true to it (see debian-install.sh)."
    return 0
  fi
  log "Writing $f (live-restore, bounded logs)"
  $SUDO install -m 0755 -d /etc/docker
  printf '%s\n' '{' '  "live-restore": true,' '  "log-driver": "json-file",' '  "log-opts": { "max-size": "20m", "max-file": "3" }' '}' | $SUDO tee "$f" >/dev/null
}
install_docker() {
  log "Checking for Docker"
  if command -v docker &> /dev/null; then
    local have
    # The server's version when a daemon answers, else the client's. Not one `a || b` substitution: with
    # no daemon (no systemd), `docker version --format` prints an EMPTY LINE and fails, the fallback's
    # output landed after it, and "\n28.5.2" was refused as not 28.x (the 0.2.0 drill, DGO-1040).
    have="$($SUDO docker version --format '{{.Server.Version}}' 2>/dev/null)" || have=""
    have="${have//[$'\n\r ']/}"
    [ -n "${have}" ] || have="$(docker --version | sed -E 's/[^0-9]*([0-9.]+).*/\1/')"
    if [ "${have%%.*}" != "${DOCKER_MAJOR}" ]; then
      echo "Error: Docker ${have} is installed; this platform needs Docker ${DOCKER_MAJOR}.x." >&2
      echo "       Re-run with DGO_REPLACE_DOCKER=1 to replace it (containers stop; volumes are kept)." >&2
      [ "${DGO_REPLACE_DOCKER:-${BBOX_REPLACE_DOCKER:-0}}" = 1 ] || exit 3   # no lib.sh here: a former name, until cli-108
    elif docker compose version &> /dev/null; then
      echo "Docker ${have} and the Compose plugin are installed."
      return
    fi
  fi

  log "Installing Docker ${DOCKER_VER#5:} and Docker Compose ${COMPOSE_VER} (pinned)"

  # Install prerequisites (gnupg reads the signing key's fingerprint before apt is told to trust it)
  $SUDO apt-get install -y ca-certificates curl gnupg

  # The distro decides the repository path AND the package suffix (debian vs ubuntu).
  local distro codename
  distro="$(. /etc/os-release && echo "$ID")"
  # this file does not source lib.sh: a person's former name is read here too (cli-105d)
  codename="${DGO_DOCKER_CODENAME:-${BBOX_DOCKER_CODENAME:-$(. /etc/os-release && echo "$VERSION_CODENAME")}}"   # until cli-108
  case "$distro" in debian|ubuntu) ;; *) echo "Error: unsupported distro '$distro' (debian or ubuntu)" >&2; exit 1 ;; esac

  # The key apt will trust for this repository, read before it is trusted: exactly one primary key, Docker's
  # (DOCKER_KEY_FPR). `signed-by` trusts every key in the file, so a second key in it would sign for Docker too.
  local key fprs
  key="$(mktemp)"
  curl -fsSL "https://download.docker.com/linux/${distro}/gpg" -o "${key}"
  fprs="$(gpg --show-keys --with-colons "${key}" 2>/dev/null \
            | awk -F: '$1 == "pub" { p = 1; next } p && $1 == "fpr" { print $10; p = 0 }' || true)"
  if [ "${fprs}" != "${DOCKER_KEY_FPR}" ]; then
    rm -f "${key}"
    echo "Error: the key at download.docker.com/linux/${distro}/gpg is not Docker's published signing key" >&2
    echo "       (its primary key(s): ${fprs:-none read}; expected ${DOCKER_KEY_FPR}) — refusing to trust it." >&2
    exit 1
  fi
  $SUDO install -m 0755 -d /etc/apt/keyrings
  $SUDO install -m 0644 "${key}" /etc/apt/keyrings/docker.asc
  rm -f "${key}"

  # Docker only starts publishing to a new Ubuntu/Debian release from whatever version is current at
  # that time. Ubuntu 26.04 (resolute) therefore carries 29.x ONLY — and 29 is exactly the engine
  # this platform cannot run on (see CLAUDE.md, "Docker 29 does not work, and fails silently").
  # A fresh WSL install today gives you 26.04. So when the pinned version is missing for this
  # codename, fall back to the previous LTS channel, whose packages install and run unchanged
  # (same arch, same libc family). DGO_DOCKER_CODENAME overrides the choice outright.
  local fallback=""
  case "$distro" in ubuntu) fallback=noble ;; debian) fallback=bookworm ;; esac
  local v c d x try
  for try in "${codename}" "${fallback}"; do
    [ -n "${try}" ] || continue
    echo \
      "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${distro} \
      ${try} stable" | \
      $SUDO tee /etc/apt/sources.list.d/docker.list > /dev/null
    # A codename Docker has not published at ALL has no Release file: `apt-get update` exits 100,
    # and under `set -e` that killed the script before the fallback channel was ever tried.
    if ! $SUDO apt-get update; then
      v=; c=; d=; x=
      [ "${try}" = "${fallback}" ] && break
      echo "the docker ${try} channel is unavailable — trying the ${fallback} channel"
      continue
    fi

    # Resolve the exact package versions for THIS distro/codename from the repo itself, rather than
    # hand-writing a suffix per release ("5:28.5.2-1~debian.12~bookworm", "…~ubuntu.24.04~noble").
    # `|| true`: under `set -e -o pipefail` a grep with no match fails the substitution, and the
    # assignment inherits that status — the script died here silently, before the Error line below
    # could ever print (observed on Ubuntu 26.04, where the pin is genuinely absent).
    v="$(apt-cache madison docker-ce | awk '{print $3}' | grep -F "${DOCKER_VER}-" | head -1 || true)"
    c="$(apt-cache madison docker-compose-plugin | awk '{print $3}' | grep -F "${COMPOSE_VER}-" | head -1 || true)"
    d="$(apt-cache madison containerd.io | awk '{print $3}' | grep -F "${CONTAINERD_VER}-" | head -1 || true)"
    x="$(apt-cache madison docker-buildx-plugin | awk '{print $3}' | grep -F "${BUILDX_VER}-" | head -1 || true)"
    if [ -n "$v" ] && [ -n "$c" ] && [ -n "$d" ] && [ -n "$x" ]; then
      [ "${try}" = "${codename}" ] || echo "Note: the pinned Docker packages are not all published for ${distro} ${codename}; using the ${try} channel instead."
      break
    fi
    [ "${try}" = "${fallback}" ] && break
    echo "the pinned Docker packages are not all published for ${distro} ${codename} — trying the ${fallback} channel"
  done
  [ -n "$v" ] || { echo "Error: docker-ce ${DOCKER_VER} is not published for ${distro} ${codename} (nor ${fallback})" >&2; exit 1; }
  [ -n "$c" ] || { echo "Error: docker-compose-plugin ${COMPOSE_VER} is not published for ${distro} ${codename} (nor ${fallback})" >&2; exit 1; }
  [ -n "$d" ] || { echo "Error: containerd.io ${CONTAINERD_VER} is not published for ${distro} ${codename} (nor ${fallback})" >&2; exit 1; }
  [ -n "$x" ] || { echo "Error: docker-buildx-plugin ${BUILDX_VER} is not published for ${distro} ${codename} (nor ${fallback})" >&2; exit 1; }

  # Before the install, not after: docker-ce's postinst STARTS dockerd, `enable --now` does not restart
  # it, and log-opts are not reloadable — written afterwards, neither setting would apply until the
  # next daemon restart. The package ships no daemon.json, so there is nothing to overwrite.
  configure_docker_daemon
  $SUDO apt-mark unhold docker-ce docker-ce-cli docker-compose-plugin containerd.io docker-buildx-plugin >/dev/null 2>&1 || true
  $SUDO apt-get install -y --allow-downgrades "docker-ce=${v}" "docker-ce-cli=${v}" "containerd.io=${d}" \
    "docker-buildx-plugin=${x}" "docker-compose-plugin=${c}"
  # containerd.io too: an `apt upgrade` that moves it restarts every container the engine runs (on the HP, 2026-11-27,
  # 2.2.6 → 2.4.2 was one command away while the office readied a night of unattended work, DGO-2623)
  $SUDO apt-mark hold docker-ce docker-ce-cli docker-compose-plugin containerd.io docker-buildx-plugin
  $SUDO systemctl enable --now docker >/dev/null 2>&1 || true
  echo "Docker ${v}, containerd ${d}, buildx ${x} and Compose ${c} installed and held."
}

# --- Post-installation step for Docker: the person who ran this may use it without sudo ---
# Its own step, after install_docker, not the tail of its install path: a machine that already had Docker 28 returned
# before it, so that person was never put in the group, install.sh's stop for a new login (it reads /etc/group) never
# fired, and the first run said the engine was not reachable — fresh-install red on every 0.4 tag (DGO-3764).
add_user_to_docker_group() {
  [ -n "$SUDO" ] || return 0
  # Whoever runs this, by id and not by a variable. Only a run without root comes here, so SUDO_USER is never its own: in
  # a shell opened by `sudo -iu office` it names who opened it (root, the CI's runner), and that one was added (v0.4.5).
  ORIGINAL_USER="$(id -un)"
  # The group named exactly docker: `grep -w` takes «docker-users» for it.
  if id -nG "$ORIGINAL_USER" 2>/dev/null | tr ' ' '\n' | grep -qx docker; then
    log "User $ORIGINAL_USER is already in the docker group."
    return 0
  fi
  log "Adding current user to the docker group..."
  # docker-ce's package makes the group; a Docker installed some other way may not have.
  getent group docker >/dev/null || $SUDO groupadd docker
  # Said, not fatal: a user /etc/passwd does not hold (LDAP, SSSD) cannot be added here, and the install goes on.
  if ! $SUDO usermod -aG docker "$ORIGINAL_USER"; then
    echo "Warning: could not add ${ORIGINAL_USER} to the docker group; run '$SUDO usermod -aG docker ${ORIGINAL_USER}' and log in again." >&2
    return 0
  fi
  log "User $ORIGINAL_USER added to the docker group."
  log "You will need to log out and log back in for this to take effect."
  # The 'newgrp' command is tricky to use in scripts as it replaces the shell process.
  # We will not run it here, and the user should log out and back in.
}

# --- Step 4: Install Gemini CLI (opt-in: DGO_WITH_GEMINI=1) ---
# Nothing here runs a script fetched at install time, and every file it fetches is checked (DGO-2540). Node.js is
# the official release tarball of one pinned version, checked against the SHA-256 the Node.js release team signs
# (v22.23.5's SHASUMS256.txt, its signature verified 2026-11-25) and unpacked into /usr/local as the official
# node image does — no longer deb.nodesource.com's setup script piped into a root shell, which also added an apt
# source of its own. A distro's own nodejs is too old for the CLI (18 on Ubuntu 24.04 and Debian 12; it needs 20).
# The Gemini CLI is one pinned version: its registry tarball, checked against the SHA-512 the registry publishes
# for it, installed from that file. 0.71.1 declares no dependency of its own (it ships bundled) — held below: a
# version that declares one is refused, since npm would fetch it unpinned — only optional native extras (node-pty,
# keytar) whose versions nothing pins: --omit=optional leaves them out, so npm downloads no code beyond this file
# (it still reads their registry entries), and --ignore-scripts runs no lifecycle script at all.
NODE_VER=22.23.5
NODE_SHA256_X64=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8
NODE_SHA256_ARM64=2babb9eb5264860d540849f4b064a6fbdebcdc323657d9d382ce23d313fd5e09
GEMINI_CLI_VER=0.71.1
GEMINI_CLI_SHA512=1580d38d4fbd0453d82817054b7bc28c9a25f2917257488756281436bdb066a938bd834581a706079b9bcabc921463398d6c422bed4415d7032621108cda266b

install_gemini_cli() {
  log "Checking for Gemini CLI"
  if command -v gemini &> /dev/null; then
    echo "Gemini CLI is already installed."
    return
  fi

  log "Installing Gemini CLI ${GEMINI_CLI_VER}"
  local tmp; tmp="$(mktemp -d)"

  # Node.js first, when this machine has none
  if ! command -v node &> /dev/null || ! command -v npm &> /dev/null; then
    local arch sum
    case "$(dpkg --print-architecture)" in
      amd64) arch=x64;   sum="${NODE_SHA256_X64}" ;;
      arm64) arch=arm64; sum="${NODE_SHA256_ARM64}" ;;
      *) rm -rf "${tmp}"; echo "Error: no pinned Node.js ${NODE_VER} for $(dpkg --print-architecture)" >&2; exit 1 ;;
    esac
    log "Node.js/npm not found. Installing Node.js ${NODE_VER} from its release tarball (checked)..."
    $SUDO apt-get install -y xz-utils
    curl -fsSL "https://nodejs.org/dist/v${NODE_VER}/node-v${NODE_VER}-linux-${arch}.tar.xz" -o "${tmp}/node.tar.xz"
    echo "${sum}  ${tmp}/node.tar.xz" | sha256sum -c - >/dev/null \
      || { rm -rf "${tmp}"; echo "Error: node-v${NODE_VER}-linux-${arch}.tar.xz is not the release's (SHA-256 mismatch) — refusing it" >&2; exit 1; }
    $SUDO tar -xJf "${tmp}/node.tar.xz" -C /usr/local --strip-components=1 --no-same-owner
    echo "Node.js $(node --version) and npm $(npm --version) installed in /usr/local."
  else
    echo "Node.js and npm are already installed."
  fi

  log "Installing @google/gemini-cli ${GEMINI_CLI_VER} via npm (its tarball checked, no install scripts)..."
  local tgz="${tmp}/gemini-cli-${GEMINI_CLI_VER}.tgz"
  curl -fsSL "https://registry.npmjs.org/@google/gemini-cli/-/gemini-cli-${GEMINI_CLI_VER}.tgz" -o "${tgz}"
  echo "${GEMINI_CLI_SHA512}  ${tgz}" | sha512sum -c - >/dev/null \
    || { rm -rf "${tmp}"; echo "Error: gemini-cli-${GEMINI_CLI_VER}.tgz is not the registry's (SHA-512 mismatch) — refusing it" >&2; exit 1; }
  if ! tar -xzOf "${tgz}" package/package.json \
      | node -e 'const p = JSON.parse(require("fs").readFileSync(0, "utf8")); process.exit(Object.keys(p.dependencies || {}).length ? 1 : 0)'; then
    rm -rf "${tmp}"
    echo "Error: gemini-cli-${GEMINI_CLI_VER} declares dependencies of its own, which npm would fetch unpinned — refusing it" >&2
    exit 1
  fi
  $SUDO npm install -g --ignore-scripts --omit=optional "${tgz}"
  rm -rf "${tmp}"
  echo "Gemini CLI installed successfully."
}

# --- Step 5: Setup Docker Network ---
setup_docker_network() {
  log "Setting up Docker network"
  # A machine with no systemd (a container, a cloud sandbox, WSL without systemd) has no daemon yet:
  # `systemctl enable --now docker` above fails quietly there, on purpose, and `dgo run` is what starts
  # the engine (need_docker) and creates this network (ensure_network). Measured 2026-10-30 (DGO-1040,
  # a fresh Ubuntu 24.04 without systemd): this step was the one that failed the whole install, rc=1.
  # $SUDO as the other docker calls: a non-root run is not in the docker group until its next login.
  #
  # And `dgo run` is ALSO what makes the office's network where the daemon does answer (DGO-2368): an office installed
  # beside another stack on the same engine names its own network (.env BBOX_SHARED_NETWORK), and an installer that ran
  # before the office was configured cannot know that name — making the default one here would make the very network
  # such an office must not join. So this step only says where the network comes from.
  if ! $SUDO docker info >/dev/null 2>&1; then
    log "No Docker daemon answers yet — 'dgo run' starts it where systemd does not, and creates the office's network."
    return 0
  fi
  log "The office's shared network is made by 'dgo run' (scripts/lib.sh ensure_network), under the office's own name."
}

# --- Step 6: Setup Portainer Password ---
setup_portainer_password() {
  log "Setting up Portainer password file"
  PASSWORD_FILE="apps/portainer/portainer_password.txt"
  if [ ! -f "$PASSWORD_FILE" ]; then
    log "Creating $PASSWORD_FILE with a random password..."
    if command -v openssl &> /dev/null; then
        openssl rand -base64 24 > "$PASSWORD_FILE"
    else
        head /dev/urandom | tr -dc A-Za-z0-9 | head -c 32 > "$PASSWORD_FILE"
    fi
    log "$PASSWORD_FILE created successfully."
  else
    log "$PASSWORD_FILE already exists. Skipping creation."
  fi
}


# --- Step 7: setup default env variables --- 
setup_env_variables() {
  log "Setting up default environment variables"

  ENV_FILE=".env"
  ENV_EX_FILE=".env.ex"
  # DGO_LOCAL=1: an office with no domain (a laptop, a try-out). No .env is copied, and `./dgo run` then makes a
  # local one by itself — every app at <name>.localhost (dgo, `run`, DGO-1782)
  if [ -n "${DGO_LOCAL:-}" ] && [ ! -f "$ENV_FILE" ]; then
    log "DGO_LOCAL: no .env copied — ./dgo run makes a local office (http://console.localhost)"
    return 0
  fi
  if [ ! -f "$ENV_FILE" ] && [ -f "$ENV_EX_FILE" ]; then
    log "Copying default environment variables from $ENV_EX_FILE to $ENV_FILE"
    cp "$ENV_EX_FILE" "$ENV_FILE"
    echo "Default environment variables set up successfully."
  else
    if [ -f "$ENV_FILE" ]; then
      log "$ENV_FILE already exists. Skipping setup."
    else
      log "No default environment file found. Skipping setup."
    fi
  fi
}

# --- Step 8: Verification ---
verify_installations() {
  echo
  echo "===================================================================="
  log "Verifying Installations"
  echo "===================================================================="
  
  # Use command -v to be sure, then get version
  command -v git &> /dev/null && git --version || echo "Git: Not Found"
  command -v docker &> /dev/null && docker --version || echo "Docker: Not Found"
  command -v docker &> /dev/null && docker compose version || echo "Docker Compose: Not Found"
  command -v gemini &> /dev/null && gemini --version || echo "Gemini CLI: Not Found"
  echo
}

# --- Main Execution Logic ---
main() {
  echo "===================================================================="
  echo " Starting Deployment Tools Installation Script for Debian/Ubuntu"
  echo "===================================================================="
  
  update_system
  ensure_swap
  install_git
  install_python
  install_docker
  add_user_to_docker_group
  # The Gemini CLI is a personal operator tool, not part of the platform — opt in. A remote office
  # provisioned by apps/dgo-extend does not want Node.js + a global npm package on its machine.
  [ "${DGO_WITH_GEMINI:-${BBOX_WITH_GEMINI:-0}}" = 1 ] && install_gemini_cli   # the former name too, until cli-108
  setup_docker_network
  setup_portainer_password
  setup_env_variables
  verify_installations
  
  
  echo "===================================================================="
  echo " Installation Complete!"
  echo "===================================================================="
  echo
  echo "Next Steps:"
  echo "1. Git: Configure your user with 'git config --global user.name \"Your Name\"' and 'git config --global user.email \"you@example.com\"'."
  echo "2. Docker: To run Docker commands without 'sudo', add your user to the 'docker' group with '$SUDO usermod -aG docker \$USER'. You will need to log out and log back in for this to take effect."
  echo "3. Gemini CLI: Run 'gemini' to start the tool. It may prompt you to log in with your Google account."
  if [ -n "${DGO_LOCAL:-}" ] && [ ! -f "$ENV_FILE" ]; then
    echo "4. The office itself: './dgo run' — with no .env it makes a LOCAL office (every app at <name>.localhost;"
    echo "   the console: http://console.localhost). An office with a domain brings its own .env first."
  else
    echo "4. The office itself: write your business's name in .env (BUSINESS_NAME=\"…\"), then './dgo onboarding'."
    echo "   On a machine with a PUBLIC address it also declares the security app and applies"
    echo "   scripts/ops/host-baseline.sh (DGO-1556); a laptop or a VM with only private addresses keeps the light"
    echo "   core and skips both, by itself."
  fi
  echo
}

# --- Run the main function ---
main

