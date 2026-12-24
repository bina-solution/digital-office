#!/bin/sh
# draw — fetch the weights once, then serve. A fetch that fails does not kill the screen: the app
# answers, says which file is missing in /api/status, and the next start tries again.
set -u
python3 /app/fetch_models.py || echo "draw: the weights are not all here — /api/status says which" >&2
exec uvicorn server:app --host 0.0.0.0 --port 8080 --no-proxy-headers
