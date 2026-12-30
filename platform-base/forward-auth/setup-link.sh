# setup-link.sh — the first-run link, built once for both who print it and who send it (hooks/prepare, hooks/owner-link).
# Sourced after scripts/lib.sh (read_env_value). The link opens /setup (make the owner), and its return address is the
# console, whose install wizard goes on from there: the same screens on every machine (DGO-3804).
setup_link() {   # <code>
  local proto signin console domain
  proto="$(read_env_value AUTH_PROTOCOL)"
  signin="$(read_env_value FORWARD_AUTH_BASE_URL)"
  console="$(read_env_value CONSOLE_BASE_URL)"
  # DEPLOYMENT_DOMAIN is itself ${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN} in .env.ex: resolved down the whole chain, as
  # compose does — a raw read printed a link no browser could open (DGO-1970)
  domain="$(read_env_value DEPLOYMENT_DOMAIN)"
  signin="${signin//\$\{DEPLOYMENT_DOMAIN\}/${domain:-localhost}}"
  console="${console//\$\{DEPLOYMENT_DOMAIN\}/${domain:-localhost}}"
  printf '%s\n' "${proto:-http}://${signin:-signin.localhost}/setup?code=$1&rd=${proto:-http}://${console:-console.localhost}/"
}
