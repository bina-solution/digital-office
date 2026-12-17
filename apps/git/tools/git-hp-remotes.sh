#!/usr/bin/env bash
# git-hp-remotes.sh — this checkout's two GitHub remotes through THIS office's own git app: the private repository and
# the public one, each through the connected account with the most rights on it (asked of GitHub, not assumed), the
# credential injected by the app from this office's vault (never in .git/config). DGO-2623.
#
# The owner, 2026-11-27: «אני רק רוצה שיהיה לך את האפשרות פשוט לעלות לרפו הפרטי שלנו ולעלות לרפו הציבורי … שה-HP יוכל
# להיות המרכז העבודה» — not through the MacBook's door, not through vps1. The git app answers on `git:8978` inside the
# office's network; its smart-HTTP proxy is /git/gh/<account>/<owner>/<repo>.git. Measured 2026-11-27 14:5x:
# bina-solution — admin on the private repo, push on the public one; bina-solution — admin on the public one, no access
# to the private one. So `github` goes through the first and `public` through the second.
#
#   apps/git/tools/git-hp-remotes.sh            remotes `github` (private) and `public`, each through its best account
#   apps/git/tools/git-hp-remotes.sh --check    only says whether a GitHub account is connected here (exit 1 when none)
set -euo pipefail
cd "$(dirname "$0")/../../.."   # apps/git/tools/ → the checkout
export PYTHONIOENCODING=utf-8   # the python3 readers below, beside the Hebrew this script prints (G10)
GIT_APP="${GIT_APP_URL:-http://git:8978}"
PRIVATE="${DGO_PRIVATE_REPO:-bina-solution/digital-office}"
PUBLIC="${DGO_PUBLIC_REPO:-bina-solution/digital-office}"
accounts="$(curl -s -m 20 "${GIT_APP}/connections?probe=0" | python3 -c '
import json, sys
d = json.load(sys.stdin)
print(" ".join(c["id"] for c in d.get("connections") or [] if str(c.get("id", "")).startswith("git_github")))')"
if [ -z "${accounts}" ]; then
  echo "no GitHub account is connected in this office's git app yet — «גרסאות» → «התחברות עם GitHub»"
  exit 1
fi
[ "${1:-}" = --check ] && { echo "GitHub accounts here: ${accounts}"; exit 0; }
best() {  # best <owner/repo> — the account with admin there, else push; nothing when none may write
  local repo="$1" acc rank top="" topr=0
  for acc in ${accounts}; do
    rank="$(curl -s -m 30 -X POST "${GIT_APP}/getRepo" -H 'content-type: application/json' \
            -d "{\"account\":\"${acc}\",\"repo\":\"${repo}\"}" | python3 -c '
import json, sys
p = ((json.load(sys.stdin).get("data") or {}).get("permissions") or {})
print(2 if p.get("admin") else 1 if p.get("push") else 0)' 2>/dev/null || echo 0)"
    if [ "${rank}" -gt "${topr}" ]; then top="${acc}"; topr="${rank}"; fi
  done
  printf '%s %s' "${top}" "${topr}"
}
for pair in "github ${PRIVATE}" "public ${PUBLIC}"; do
  set -- ${pair}
  read -r acc rank <<<"$(best "$2")"
  if [ -z "${acc}" ]; then echo "$1: no connected account may write to $2"; continue; fi
  url="${GIT_APP}/git/gh/${acc}/$2.git"
  if git remote get-url "$1" >/dev/null 2>&1; then git remote set-url "$1" "${url}"; else git remote add "$1" "${url}"; fi
  printf '%-7s → %-34s through %-24s (%s)  ' "$1" "$2" "${acc}" "$([ "${rank}" = 2 ] && echo admin || echo push)"
  GIT_TERMINAL_PROMPT=0 timeout 60 git ls-remote "$1" HEAD >/dev/null 2>&1 && echo "answers" || echo "DOES NOT ANSWER"
done
