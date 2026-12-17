#!/bin/sh
# apps/community — writes this office's server into Element's config and the signed-in home page before nginx
# starts. The image's own 18-load-element-modules.sh has already copied /app/config.json (ours, read-only) to
# /tmp/element-web-config; the home page is written beside it (nginx serves it as /office/home.html).
set -e
DIR=/tmp/element-web-config
: "${COMMUNITY_SERVER_NAME:?COMMUNITY_SERVER_NAME is empty}"
: "${COMMUNITY_PUBLIC_URL:?COMMUNITY_PUBLIC_URL is empty}"
jq --arg sn "$COMMUNITY_SERVER_NAME" --arg url "$COMMUNITY_PUBLIC_URL" '
  .default_server_config = {"m.homeserver": {"base_url": $url, "server_name": $sn}}
  | .room_directory = {"servers": [$sn]}
' "$DIR/config.json" | sponge "$DIR/config.json"
sed "s/__SERVER_NAME__/$COMMUNITY_SERVER_NAME/g" /app/office/home.html > "$DIR/home.html"
echo "[community] Element points at $COMMUNITY_PUBLIC_URL ($COMMUNITY_SERVER_NAME)"
