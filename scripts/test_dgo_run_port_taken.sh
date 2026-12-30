#!/usr/bin/env bash
# test_dgo_run_port_taken.sh — a host port somebody else holds (DGO-4831): `dgo run` reads it off the containers that did
# not start, says who holds it, and tries again before it gives up. The functions are read out of scripts/lib.sh itself;
# docker, ss, sudo and sleep are stand-ins on PATH, so no engine and no real port is touched.
#     bash scripts/test_dgo_run_port_taken.sh     (scripts/test_dgo_run_contract.py runs it)
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
names="ports_taken port_holder ports_taken_lines up_past_taken_ports"
fns=""
for f in ${names}; do
  one="$(awk -v f="${f}" 'index($0, f "() {") == 1 {on = 1} on {print} on && /^}/ {exit}' "${HERE}/scripts/lib.sh")"
  [ -n "${one}" ] || { echo "FAIL  scripts/lib.sh no longer defines ${f}"; exit 1; }
  fns="${fns}${one}"$'\n'
done
mkdir "${T}/bin"
# docker ps -aq → the ids while T/errors has lines; docker inspect → its lines; docker ps --filter publish=… → T/publisher
cat > "${T}/bin/docker" <<'EOF'
#!/usr/bin/env bash
echo "docker $*" >> "${T}/calls"
case "$*" in
  "ps -aq "*) [ ! -s "${T}/errors" ] || echo id1 ;;
  "inspect "*) cat "${T}/errors" ;;
  "ps --filter publish="*) cat "${T}/publisher" 2>/dev/null ;;
esac
EOF
printf '#!/usr/bin/env bash\necho "ss $*" >> "${T}/calls"\ncat "${T}/ss" 2>/dev/null\n' > "${T}/bin/ss"
printf '#!/usr/bin/env bash\n[ "$1" = -n ] || exit 1; shift; exec "$@"\n' > "${T}/bin/sudo"
printf '#!/usr/bin/env bash\necho "sleep $*" >> "${T}/calls"\n' > "${T}/bin/sleep"
chmod +x "${T}"/bin/*
export T
bad=0
# run_ <bash…> — the text run with the real functions and the stand-ins; prints what it says, then «rc=N»
run_() {
  : > "${T}/calls"
  PATH="${T}/bin:${PATH}" DGO_IN_CONTAINER_MARK="${MARK:-${T}/no-such-mark}" bash -c '
    set -euo pipefail; cy=""; c0=""; say() { printf "[dgo] %s\n" "$*"; }; office_project() { printf office; }
    eval "$1"; rc=0; eval "$2" || rc=$?; echo "rc=${rc}"' _ "${fns}" "$1" 2>&1
}
is() {   # <name> <want, whole> <got>
  if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1"; printf 'want:\n%s\ngot:\n%s\n' "$2" "$3" | sed 's/^/        /'; bad=1; fi
}
has() {  # <name> <want, a part> <got>
  if grep -qF -- "$2" <<<"$3"; then echo "PASS  $1"; else echo "FAIL  $1 — «$2» is not in:"; sed 's/^/        /' <<<"$3"; bad=1; fi
}
reset() { rm -f "${T}/errors" "${T}/publisher" "${T}/ss"; }

# 1. the port out of the engine's sentence, in each wording it has had
E="driver failed programming external connectivity on endpoint traefik-local (0fa89044bb1b):"
word() { reset; printf '%s\n' "$2" > "${T}/errors"; is "$1" "$3"$'\nrc=0' "$(run_ ports_taken)"; }
word "engine 28: the host's port, not the container's" \
  "/traefik-local failed to set up container networking: ${E} failed to bind host port for 0.0.0.0:443:172.18.0.26:8443/tcp: address already in use" "traefik-local 443 tcp"
word "engine 29" "/traefik-local ${E} failed to bind host port 0.0.0.0:443/tcp: address already in use" "traefik-local 443 tcp"
word "another container's port" "/kong ${E} Bind for 127.0.0.1:8000 failed: port is already allocated" "kong 8000 tcp"
word "an older engine, IPv6" "/web ${E} listen tcp6 [::]:80: bind: address already in use" "web 80 tcp"
word "a UDP port" "/meet ${E} failed to bind host port for 0.0.0.0:3478:172.18.0.9:3478/udp: address already in use" "meet 3478 udp"
reset; printf '/init \n/db no such file or directory: 10.0.0.1:5432\n' > "${T}/errors"
is "a container that failed for another reason is not one" "rc=0" "$(run_ ports_taken)"
reset; is "…and none at all" "rc=0" "$(run_ ports_taken)"

# 2. who holds it
reset; echo nginx-proxy > "${T}/publisher"
is "a container, by its name" $'is held by the container nginx-proxy\nrc=0' "$(run_ 'port_holder 443 tcp')"
reset; echo 'LISTEN 0 511 0.0.0.0:443 0.0.0.0:* users:(("apache2",pid=812,fd=6),("apache2",pid=811,fd=6))' > "${T}/ss"
is "a program, by its name and pid" $'is held by apache2 (pid 812)\nrc=0' "$(run_ 'port_holder 443 tcp')"
has "…asked of the TCP listeners on that port alone" "ss -H -ltnp sport = :443" "$(cat "${T}/calls")"
run_ 'port_holder 3478 udp' >/dev/null
has "…and of the UDP ones for a UDP port" "ss -H -lunp sport = :3478" "$(cat "${T}/calls")"
reset; is "a port that came free, or whose holder is not seen from here: no name is made up" \
  $'was taken, and nothing seen from here listens on it now\nrc=0' "$(run_ 'port_holder 443 tcp')"
reset; echo 'LISTEN 0 511 0.0.0.0:443 0.0.0.0:*' > "${T}/ss"
has "no name to be read: how to ask, not a guess" "a program outside this DGO (sudo ss -ltnp 'sport = :443' names it)" "$(run_ 'port_holder 443 tcp')"
reset; echo 'LISTEN 0 1 0.0.0.0:443 0.0.0.0:* users:(("mine",pid=1,fd=3))' > "${T}/ss"
has "inside a container its own listeners are never named" "a program outside this DGO" "$(MARK="${T}/bin" run_ 'port_holder 443 tcp')"

# 3. the bring-up: tried again while a port is why, and only then
taken() { reset; echo "/traefik-local ${E} failed to bind host port for 0.0.0.0:443:172.18.0.26:443/tcp: address already in use" > "${T}/errors"
          echo 'LISTEN 0 511 0.0.0.0:443 0.0.0.0:* users:(("apache2",pid=812,fd=6))' > "${T}/ss"; }
tries() { grep -c '^up' "${T}/calls"; }
UP='dc() { echo "up $*" >> "${T}/calls"; '
taken; out="$(run_ "${UP}"'rm -f "${T}/errors"; }; up_past_taken_ports 1 --wait')"
has "the holder is said" "traefik-local did not start: port 443/tcp on this machine is held by apache2 (pid 812)" "${out}"
has "a port that comes free: the office is up, and the run's code says so" "rc=0" "${out}"
is "…after one more bring-up" 1 "$(tries)"
has "…with the arguments it was given" "up up -d --wait" "$(cat "${T}/calls")"
taken; out="$(run_ "${UP}"'return 1; }; up_past_taken_ports 1 --wait')"
has "a port that stays held: the run fails" "rc=1" "${out}"
is "…after three" 3 "$(tries)"
is "…ten seconds apart" 3 "$(grep -c '^sleep 10$' "${T}/calls")"
reset; out="$(run_ "${UP}"'return 1; }; up_past_taken_ports 1 --wait')"
is "a failure that is not a port's is not tried again" "rc=1" "${out}"
is "…not once" 0 "$(tries)"
taken; is "a bring-up that worked is left alone" "rc=0" "$(run_ "${UP}"'return 1; }; up_past_taken_ports 0 --wait')"
taken; is "…and so is one held for an app at work" "rc=75" "$(run_ "${UP}"'return 1; }; up_past_taken_ports 75 --wait')"
taken; has "a retry that is held ends as held" "rc=75" "$(run_ "${UP}"'return 75; }; up_past_taken_ports 1 --wait')"
is "…at the first" 1 "$(tries)"
# a build that fails beside a port: asked again WITH --build, or the image of before would come up and the run say «up»
taken; out="$(run_ "${UP}"'case " $* " in *" --build "*) return 1 ;; esac; }; up_past_taken_ports 1 --build --wait')"
has "a failed build beside a taken port still fails" "rc=1" "${out}"

# 4. `dgo run` calls them: the retry right after the bring-up, and the holder in the run's last lines
pin() { if grep -qF -- "$2" "${HERE}/dgo"; then echo "PASS  $1"; else echo "FAIL  $1 — no line in dgo has: $2"; bad=1; fi; }
pin "dgo run tries again, building as the first time did" 'up_past_taken_ports "${_urc}" ${_bf} --wait --wait-timeout "${_wt}" "$@"'
pin "dgo run's end names the holder" 'run_problem fatal "${_pt} — free that port, then: dgo run"'
exit ${bad}
