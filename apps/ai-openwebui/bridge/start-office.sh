#!/usr/bin/env bash
# start-office.sh — Open WebUI's own start.sh with ONE word changed: uvicorn serves the office's bridge
# (office_bridge.py), which wraps the engine's app. Everything else upstream's script does — the session key, its
# checks, its flags — runs as upstream wrote it, in this image's version of it.
# If upstream ever renames what it serves, this refuses to start and says so: never the engine without the office's
# sign-in in front of it.
set -euo pipefail
cd /app/backend
if ! grep -q -- '-m uvicorn open_webui\.main:app' start.sh; then
  echo "ai-openwebui: this image's start.sh no longer serves open_webui.main:app — office_bridge.py cannot stand in front of it; refusing to start" >&2
  exit 78
fi
sed 's/-m uvicorn open_webui\.main:app/-m uvicorn office_bridge:app/' start.sh > start.office.sh
exec bash start.office.sh "$@"
