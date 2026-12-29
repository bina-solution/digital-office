#!/usr/bin/env bash
# test_accounts_hook.sh — `dgo forward-auth accounts` never prints a hash or an address, whatever the file looks like
# (DGO-4554), with a stand-in docker.      bash platform-base/forward-auth/test_accounts_hook.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; bad=0
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT; mkdir -p "${T}/bin" "${T}/s/etc"
cat > "${T}/bin/docker" <<X
#!/usr/bin/env bash
case "\$1" in cp) [ -f "${T}/s/users" ] || { echo "Error response from daemon: Could not find the file /etc/forward-auth/users" >&2; exit 1; }; tar -C "${T}/s" -cf - users ;;
  inspect) echo true ;; ps) echo "\${FAKE_C}" ;; esac
X
chmod +x "${T}/bin/docker"
sed 's|^\. .*lib\.sh"$|cn() { echo c; }; running() { return 0; }|' "${here}/hooks/accounts" > "${T}/accounts"
run() { PATH="${T}/bin:${PATH}" bash "${T}/accounts" > "${T}/out" 2> "${T}/err"; rc=$?; }
ok() { if eval "$2"; then echo "ok   $1"; else bad=1; echo "FAIL $1 (rc ${rc})"; fi; }
H='pbkdf2_sha256$720000$SALTSECRET$HASHSECRET'
printf '%s\n' '# made by setup' '' "dana dana@x.test Dana u-1 admins,people ${H}" "azaria a@x.test A u-2 - !none" > "${T}/s/users"; run
ok "names, groups and the kind of sign-in" '[ "${rc}" = 0 ] && [ "$(cat "${T}/out")" = "$(printf "dana\tadmins,people\tpassword\nazaria\t-\tno-password")" ]'
printf '%s\n' "dana dana@x.test Dana Cohen u-1 admins ${H}" "roni:${H}" "ben b@x.test ${H} u-3 people" "tal t@x.test Tal u-4 people ${H}" > "${T}/s/users"; run
ok "a line of another shape is counted, never shown" '[ "$(cut -f1 "${T}/out")" = tal ] && grep -q "3 line(s)" "${T}/err"'
ok "no hash and no address, on either stream" '! grep -qE "SECRET|pbkdf2|@" "${T}/out" "${T}/err"'
rm "${T}/s/users"; run
ok "an office nobody opened yet says so" '[ "${rc}" = 0 ] && [ ! -s "${T}/out" ] && grep -q "nobody yet" "${T}/err"'
exit "${bad}"
