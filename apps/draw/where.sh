# shellcheck shell=bash
# where.sh — WHERE «ציור» is asked, for its hooks: sourced after scripts/lib.sh, it sets DRAW_AT (the office
# scripts/remote.py is given) and DRAW_ALIAS. Here («.») when this office runs draw; else the office the herd runs it on
# (apps/computers/herd.yaml `apps: draw: dell`), through the link, so Azaria on the HP draws on the Dell's GPU (msg 7434:
# «הממשק של זה מהישום ציור וגם מתוך עזריה»). The herd's word, never a guess: scripts/herd_home.py, as meet's hooks/new
# finds its home. On 2026-12-23 every hook asked «.», and the HP answered «draw does not run here» (DGO-3811).
DRAW_AT=. DRAW_ALIAS=draw
if ! running "draw-${DN}"; then
  # its stderr is the reason when there is no answer (the home's link is down, it does not publish draw now): said, so
  # the «does not run here» that follows is never the whole story
  _draw_w="$(python3 "$(npath "${REPO_ROOT}/scripts/herd_home.py")" draw "$(read_env_value DGO_OFFICE_ID)")"
  _draw_u="${_draw_w#* }"
  if [ -n "${_draw_u}" ] && [ "${_draw_u}" != "${_draw_w}" ]; then
    _draw_h="${_draw_u#*://}"; _draw_h="${_draw_h%%/*}"; _draw_h="${_draw_h%%:*}"
    DRAW_ALIAS="${_draw_h%%.*}"; DRAW_AT="${_draw_h#*.}"
  fi
fi
