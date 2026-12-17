#!/usr/bin/env bash
# desktop-app.sh — the desktop app on THIS computer, after `dgo run` (DGO-3546, the owner's msg 5267: «התקנה משורת
# פקודה … יתקין בצורה רשמית ויפתח חלון … ומשקף אם יש כבר גרסה מותקנת, ועדכונים»).
#
#     scripts/desktop-app.sh status    one line: what is installed, what is out for this DGO
#     scripts/desktop-app.sh ensure    what `dgo run` does: the line, then — a person at this terminal — install or
#                                      update through the system's own installer, and open the window
#     scripts/desktop-app.sh open      open the window
#
# macOS (the host's dgo, after the guest's run: the app lives on the Mac, not in its engine) and a Linux desktop (the
# end of `dgo run`); Windows is scripts/windows/desktop-app.ps1, from dgo.cmd. WHAT to install is decided once, for
# all three, by scripts/desktop_app.py; this file only reads what is installed, runs the installer and opens the
# window. Bash 3.2 (a Mac's own bash): on a Mac it runs on the host, as `dgo` does before it hands a verb across —
# lib.sh included (its UTF-8 io, npath, say; and DGO_IN_GUEST beside a former guest's BBOX_ name).
#
# WHO IS AT IT: a person at this terminal (stdin and stdout a terminal) gets the install and the window. A run nobody
# watches — an agent's, the follow timer's, the app's own «Start» (it reads the run's lines through a pipe) — gets the
# line alone: it never puts a window in front of someone, and never replaces the app that started it.
# DGO_DESKTOP_APP=0 (the environment, or .env — read by desktop_app.py) says nothing and does nothing.
# Never fails its caller: `dgo run` is done before this starts.
set -u
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
CLI="${DGO_CLI_NAME:-dgo}"
. "${REPO_ROOT}/scripts/lib.sh"
DECIDE="$(npath "${REPO_ROOT}/scripts")/desktop_app.py"

# Which installer this computer takes, by desktop_app.py's names; nothing where no installer is built for it.
asset() {
  case "$(uname -s)" in
    Darwin) case "$(uname -m)" in arm64) echo mac-arm64.dmg ;; x86_64) echo mac-x64.dmg ;; esac ;;
    Linux)
      [ "$(uname -m)" = x86_64 ] || return 0
      if command -v dpkg-query >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then echo linux-amd64.deb
      elif command -v rpm >/dev/null 2>&1 && { command -v dnf || command -v yum || command -v zypper; } >/dev/null 2>&1; then
        echo linux-x86_64.rpm
      fi ;;
  esac
}

MAC_APP="/Applications/Digital Office.app"
mac_app() { [ -d "${MAC_APP}" ] && echo "${MAC_APP}" || { [ -d "${HOME}/Applications/Digital Office.app" ] && echo "${HOME}/Applications/Digital Office.app"; }; }

installed() {
  case "$1" in
    mac-*) local app; app="$(mac_app)"; [ -n "${app}" ] \
             && /usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "${app}/Contents/Info.plist" 2>/dev/null ;;
    *.deb) dpkg-query -W -f='${Status} ${Version}\n' dgo-desktop 2>/dev/null | awk '$3 == "installed" {print $4}' ;;
    *.rpm) rpm -q --qf '%{VERSION}\n' dgo-desktop 2>/dev/null | grep -v 'not installed' ;;
  esac
}

# A desktop this run may act on: a Mac (the host itself), or Linux with a screen that is not WSL (Windows' side does
# it, dgo.cmd) and not a container (bina-ds, a cloud sandbox: no person's desktop).
a_desktop() {
  case "$(uname -s)" in
    Darwin) return 0 ;;                                            # the host: its engine's guest is Linux
    Linux)
      [ -z "${DGO_IN_GUEST:-}" ] || return 1                       # a Mac's engine: the Mac's own side does it
      [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || return 1
      grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null && return 1
      [ -f /.dockerenv ] && return 1
      command -v systemd-detect-virt >/dev/null 2>&1 && systemd-detect-virt -q -c && return 1
      return 0 ;;
    *) return 1 ;;
  esac
}

attended() { [ -t 0 ] && [ -t 1 ]; }

# root, or a sudo that asks nobody, or — a person at the terminal — the system's own password prompt
as_root() {
  if [ "$(id -u)" = 0 ]; then "$@"
  elif sudo -n true 2>/dev/null; then sudo "$@"
  else say "the installer needs this computer's administrator: sudo asks for your password"; sudo "$@"
  fi
}

install_file() {   # $1 asset, $2 the downloaded installer
  case "$1" in
    mac-*)
      # where the app already is — a second copy beside it would be read as the installed one forever — else
      # /Applications, else the person's own Applications
      local mnt dest have_at i
      have_at="$(mac_app)"
      if [ -n "${have_at}" ]; then dest="$(dirname "${have_at}")"
        [ -w "${dest}" ] || { say "  ${dest} is not writable by $(id -un): the app there is updated by its owner"; return 1; }
      else dest="/Applications"; [ -w "${dest}" ] || { dest="${HOME}/Applications"; mkdir -p "${dest}"; }
      fi
      mnt="$(hdiutil attach -nobrowse -noautoopen "$2" | awk -F'\t' '/\/Volumes\// {print $NF; exit}')"
      [ -n "${mnt}" ] && [ -d "${mnt}/Digital Office.app" ] || { [ -n "${mnt}" ] && hdiutil detach "${mnt}" -quiet; return 1; }
      # the running app is ended first, as its own installer does on Windows: a bundle replaced under it breaks it.
      # A signal, not AppleScript: «quit app» asks the person to let Terminal control the app, and holds the run there
      if pkill -x "Digital Office" 2>/dev/null; then
        i=0; while pgrep -x "Digital Office" >/dev/null 2>&1 && [ "${i}" -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
      fi
      rm -rf "${dest}/Digital Office.app.new"
      ditto "${mnt}/Digital Office.app" "${dest}/Digital Office.app.new" \
        && rm -rf "${dest}/Digital Office.app" && mv "${dest}/Digital Office.app.new" "${dest}/Digital Office.app"
      local rc=$?
      hdiutil detach "${mnt}" -quiet || true
      return "${rc}" ;;
    *.deb) as_root apt-get install -y -qq "$2" ;;
    *.rpm)
      if command -v dnf >/dev/null 2>&1; then as_root dnf install -y -q "$2"
      elif command -v zypper >/dev/null 2>&1; then as_root zypper --non-interactive install --allow-unsigned-rpm "$2"
      else as_root yum install -y -q "$2"; fi ;;
  esac
}

open_app() {
  case "$(uname -s)" in
    Darwin) local app; app="$(mac_app)"; [ -n "${app}" ] && open -a "${app}" ;;
    Linux)
      # never as root: Chromium refuses to start so without --no-sandbox, and the window is the person's
      [ "$(id -u)" != 0 ] || { say "the desktop app: open it from the launcher (הלשכה הדיגיטלית) — this run is root's"; return 0; }
      command -v dgo-desktop >/dev/null 2>&1 && { setsid dgo-desktop </dev/null >/dev/null 2>&1 & } ;;
  esac
}

field() { python3 -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1"; }

main() {
  local verb="${1:-status}" a have plan action line offered tmp
  [ "${DGO_DESKTOP_APP:-}" != 0 ] || return 0      # the .env's DGO_DESKTOP_APP=0 is desktop_app.py's «off»
  a="$(asset)"
  if [ -z "${a}" ]; then
    [ "${verb}" = status ] && say "the desktop app: no installer is built for $(uname -s) $(uname -m)"
    return 0
  fi
  if [ "${verb}" = open ]; then open_app; return 0; fi
  [ "${verb}" = status ] || a_desktop || return 0
  have="$(installed "${a}")"
  plan="$(python3 "${DECIDE}" plan --asset="${a}" --installed="${have}" --repo="$(npath "${REPO_ROOT}")")" \
    || { say "the desktop app: its plan could not be made (scripts/desktop_app.py)"; return 0; }
  action="$(printf '%s' "${plan}" | field action)"; line="$(printf '%s' "${plan}" | field line)"
  offered="$(printf '%s' "${plan}" | field offered)"
  [ "${action}" != off ] || return 0
  say "${line}"
  [ "${verb}" = ensure ] || return 0
  if ! attended; then
    case "${action}" in install|update) say "  nobody is at this terminal: the next dgo run from one installs it" ;; esac
    return 0
  fi
  case "${action}" in
    install|update)
      tmp="$(mktemp -d "${TMPDIR:-/tmp}/dgo-desktop.XXXXXX")" || return 0
      say "  downloading ${offered} and checking its digest…"
      if python3 "${DECIDE}" fetch --asset="${a}" --installed="${have}" --repo="$(npath "${REPO_ROOT}")" \
           --to="$(npath "${tmp}")/dgo-desktop-${a}" >/dev/null \
         && install_file "${a}" "${tmp}/dgo-desktop-${a}"; then
        have="$(installed "${a}")"
        if [ "${have}" = "${offered}" ] || [ "${have}" = "$(printf '%s' "${offered}" | tr - '~')" ]; then
          say "  the desktop app ${have}: installed — in the list of apps as «הלשכה הדיגיטלית»; opening its window"
          open_app
        else
          say "  the installer ran, but ${offered} is not what the system lists (it says: ${have:-nothing})"
        fi
      else
        say "  the desktop app was not installed (said above); the download page: https://www.digital-office.co.il/download.html"
      fi
      rm -rf "${tmp}" ;;
    current) open_app ;;
    # none: what is installed is not the version for this DGO (0.3.12's is the white window) — not opened
  esac
  return 0
}

main "$@"
exit 0
