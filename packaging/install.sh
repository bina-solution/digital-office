#!/usr/bin/env bash
# install.sh — הלשכה הדיגיטלית DGO in one command, for a person or an agent (DGO-1802, 2026-11-10).
# Served at https://digital-office.co.il/install.sh (a copy of this file). It is the git path, for today: once
# signed releases exist, `packaging/installer` (dgo-install, which verifies a signed manifest) is the download,
# and this script hands over to it.
#
#   curl -fsSL https://digital-office.co.il/install.sh | bash                                   # a local office
#   curl -fsSL https://digital-office.co.il/install.sh | DGO_BUSINESS_NAME=MyOffice bash      # Linux, with a domain
#   … | DGO_OWNER_EMAIL=owner@example.com DGO_MANAGER_EMAIL=pm@example.com bash   # the first-admin link goes to them
#
# An office installed FOR someone names its owner (rep-hp-261130-133005, msg 2564), and the project's manager who
# installs it: DGO_OWNER_EMAIL, DGO_MANAGER_EMAIL (a comma-separated list) and/or DGO_OWNER_TELEGRAM go into .env, the
# first-run link is sent to them by the office itself once it is up (platform-base/forward-auth/hooks/owner-link), and
# this terminal hears only «sent to o...@example.com».
#   What was asked for the office is kept with it (DGO-3804): DGO_SETUP_APPS="mail,drive" — app ids, or a business
# template's id — and the setup wizard its link opens has them ticked already; whoever opens it can change each one.
#
# It runs exactly the public README's steps and nothing else:
#   git clone → (Linux) ./debian-install.sh → (Linux, named) BUSINESS_NAME in .env → ./dgo run.
# With no name it is a LOCAL office (c0d5a2f33): `DGO_LOCAL=1 ./debian-install.sh` copies no .env, and `./dgo run`
# makes one — every app at <name>.localhost, the console at http://console.localhost (:8080 on a Mac) — and refuses,
# with the reason, where this checkout's office already has containers or volumes.
# Windows has no bash: it prints the guide's commands for CMD/PowerShell instead.
# Everything is inside main(), called on the last line, so a download cut short runs nothing.
#
# Decided with the release line (2026-11-10): BUSINESS_NAME is written into .env only from DGO_BUSINESS_NAME (a
# server with a domain); the folder is ~/digital-office (DGO_DIR); DGO_REF defaults to the public main until release
# tags exist; serving it from digital-office.co.il is the site lane's.
set -euo pipefail

REPO="https://github.com/bina-solution/digital-office"

say()  { printf '\033[1m[dgo]\033[0m %s\n' "$*"; }
stop() { printf '\033[1m[dgo]\033[0m %s\n' "$*" >&2; exit 1; }

# remember_owner — the owner named at install and what was asked, kept in .env for every run after this one (a no-op before .env exists:
# the run that makes it has them from this environment)
remember_owner() {
  local k v rc
  [ -f .env ] || return 0
  for k in DGO_OWNER_EMAIL DGO_MANAGER_EMAIL DGO_OWNER_TELEGRAM DGO_SETUP_APPS; do
    v="${!k:-}"
    [ -n "$v" ] || continue
    # a copy with .env's own mode, then one rename: a reader never sees a half-written .env
    cp -p .env .env.owner
    rc=0; grep -v "^$k=" .env > .env.owner || rc=$?
    [ "$rc" -le 1 ] || stop ".env could not be read to add $k"
    printf '%s=%s\n' "$k" "$v" >> .env.owner
    mv .env.owner .env
  done
}

# need_git — a fresh Debian or Ubuntu has no git (DGO-1984 line 10, DGO-1987): the installer installs it — as root, or
# through sudo — instead of stopping a stranger at the first line. macOS, or Linux with neither root nor sudo, is told
# the one command, as before
need_git() {
  local as=""
  command -v git >/dev/null && return 0
  if [ "$1" = Linux ] && command -v apt-get >/dev/null; then
    [ "$(id -u)" = 0 ] || as="sudo"
    if [ -z "$as" ] || command -v sudo >/dev/null; then
      say "installing git (apt-get${as:+, through sudo — sudo may ask for your password})"
      # a fresh Ubuntu's unattended-upgrades often holds apt's lock at first boot: wait for it, not fail on it
      $as apt-get -o DPkg::Lock::Timeout=120 update -qq \
        && $as env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 install -y -qq git >/dev/null \
        || stop "git could not be installed (sudo apt-get install -y git, then run this again)"
    fi
  fi
  command -v git >/dev/null || stop "git is needed first (Debian/Ubuntu: sudo apt-get install -y git; macOS: xcode-select --install)"
}

main() {
  local dir="${DGO_DIR:-$HOME/digital-office}" ref="${DGO_REF:-}" os
  os="$(uname -s)"
  case "$os" in
    Linux)  [ -r /etc/debian_version ] || stop "Linux here means Debian or Ubuntu (the guide's only Linux). See $REPO" ;;
    Darwin) ;;
    MINGW*|MSYS*|CYGWIN*)
      say "On Windows the office runs inside WSL. In CMD or PowerShell, in a folder on C:, run:"
      printf '  git clone %s digital-office\n  cd digital-office\n  dgo.cmd install windows\n  dgo.cmd run\n  dgo.cmd home move\n' "$REPO"
      say "Before that, once per machine (as administrator): wsl --install -d Ubuntu, then restart."
      say "The last command moves the office once onto WSL's own disk: on C: it is slower and its reads fail under load."
      exit 0 ;;
    *) stop "unsupported system: $os (Linux, macOS or Windows). See $REPO" ;;
  esac
  need_git "$os"
  local mail='[A-Za-z0-9._%+][A-Za-z0-9._%+-]*@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}'
  [ -z "${DGO_OWNER_EMAIL:-}" ] || [[ "$DGO_OWNER_EMAIL" =~ ^${mail}$ ]] || stop "DGO_OWNER_EMAIL: an email address"
  [ -z "${DGO_MANAGER_EMAIL:-}" ] || [[ "$DGO_MANAGER_EMAIL" =~ ^${mail}(,${mail})*$ ]] \
    || stop "DGO_MANAGER_EMAIL: an email address, or several joined by commas"
  [ -z "${DGO_OWNER_TELEGRAM:-}" ] || [[ "$DGO_OWNER_TELEGRAM" =~ ^-?[0-9]{3,20}$ ]] \
    || stop "DGO_OWNER_TELEGRAM: a Telegram chat id (a number)"
  [ -z "${DGO_SETUP_APPS:-}" ] || [[ "$DGO_SETUP_APPS" =~ ^[a-z0-9][a-z0-9-]*(,[a-z0-9][a-z0-9-]*)*$ ]] \
    || stop "DGO_SETUP_APPS: app ids or template ids joined by commas (mail,drive)"
  # …and the same names on a command this script tells a person to run later, where no .env holds them yet
  local owner_env="${DGO_OWNER_EMAIL:+DGO_OWNER_EMAIL=$DGO_OWNER_EMAIL }${DGO_MANAGER_EMAIL:+DGO_MANAGER_EMAIL=$DGO_MANAGER_EMAIL }${DGO_OWNER_TELEGRAM:+DGO_OWNER_TELEGRAM=$DGO_OWNER_TELEGRAM }"
  local name run_as=()
  local asked_env="${DGO_SETUP_APPS:+DGO_SETUP_APPS=$DGO_SETUP_APPS }"

  if [ -d "$dir/.git" ]; then
    say "using the checkout already in $dir"
  elif [ -e "$dir" ]; then
    stop "$dir exists and is not a DGO checkout — set DGO_DIR to another folder"
  else
    say "cloning $REPO into $dir"
    git clone ${ref:+--branch "$ref"} "$REPO" "$dir"
  fi
  cd "$dir"
  # the office's command: ./dgo since 0.4; a DGO_REF or a checkout from before it has only the alias (until cli-108)
  local cli=./dgo
  [ -f ./dgo ] || cli=./bbox

  if [ "$os" = Linux ]; then
    say "installing what the office needs (Docker 28, pinned) — sudo may ask for your password"
    if [ -n "${DGO_BUSINESS_NAME:-}" ]; then
      case "$DGO_BUSINESS_NAME" in *[!A-Za-z0-9-]*|'') stop "DGO_BUSINESS_NAME: letters, digits and '-' only" ;; esac
      ./debian-install.sh
      grep -q '^BUSINESS_NAME=' .env || stop ".env has no BUSINESS_NAME line — edit it by hand (guide, step 3)"
      sed -i "s/^BUSINESS_NAME=.*/BUSINESS_NAME=${DGO_BUSINESS_NAME}/" .env
      say "BUSINESS_NAME=${DGO_BUSINESS_NAME} written to .env"
      remember_owner
    else
      DGO_LOCAL=1 ./debian-install.sh      # no domain: no .env is copied, and ./dgo run makes a local office
      # A checkout older than the local office (c0d5a2f33) ignores DGO_LOCAL and copies the template, whose name
      # was a real office's: never bring an office up on the template's own name — say what to do instead.
      if [ -f .env ] && grep -q '^BUSINESS_NAME=..*' .env \
         && [ "$(grep -m1 '^BUSINESS_NAME=' .env)" = "$(grep -m1 '^BUSINESS_NAME=' .env.ex)" ]; then
        say "this version of DGO has no local office yet, and .env holds the template's own name."
        say "write your business's name on the BUSINESS_NAME line of $dir/.env, then run:  cd $dir && ${owner_env}${asked_env}${cli} run"
        exit 0
      fi
    fi
    if ! id -nG | grep -qw docker && getent group docker | grep -qw "$(id -un)"; then
      remember_owner
      # this shell is from before the docker group, and a new login is a second visit to the server: root's runuser reads
      # the same person's groups anew, so one command ends with the setup link (DGO-3804). Only the names this script
      # documents go along: sudo writes its command line to the system's log
      if sudo runuser -u "$(id -un)" -- id -nG 2>/dev/null | grep -qw docker; then
        run_as=(sudo runuser -u "$(id -un)" -- env "HOME=$HOME" "PATH=$PATH")
        for name in DGO_OWNER_EMAIL DGO_MANAGER_EMAIL DGO_OWNER_TELEGRAM DGO_SETUP_APPS DGO_FULL; do
          [ -z "${!name:-}" ] || run_as+=("$name=${!name}")
        done
      else
        say "you were added to the 'docker' group: log out and back in, then run:  cd $dir && ${owner_env}${asked_env}${cli} run"
        exit 0
      fi
    fi
  fi

  say "bringing the office up (the core first; the setup link offers the rest)"
  remember_owner
  local rc=0
  # (an empty array under `set -u` stops bash 4.3 and macOS's 3.2: spelled so)
  ${run_as[@]+"${run_as[@]}"} "${cli}" run || rc=$?
  remember_owner                  # kept for the next run whether or not this one finished
  [ "$rc" = 0 ] || exit "$rc"
  if [ -n "${owner_env}" ]; then
    say "done. Where the first-admin link went is in the output above: «sent to …», or the link itself where it could not be sent."
  else
    say "done. The first-admin link is in the output above (a line with /setup?code=): whoever opens it becomes this DGO's owner and finishes the setup, so open it yourself or send it only to the person it is for."
  fi
  # The console's address is the office's own, as its .env declares it after the first run — never written here
  # (G95: a link a person is given is not built by hand; a stranger's office has no hub to build one on).
  local console
  console="$(grep -m1 '^CONSOLE_BASE_URL=' .env 2>/dev/null | cut -d= -f2- | tr -d "\"'")" || true
  [ -n "$console" ] && say "the console, as this office declares it (CONSOLE_BASE_URL in $dir/.env): $console"
  say "the guide: https://digital-office.co.il/docs"
}

main "$@"
