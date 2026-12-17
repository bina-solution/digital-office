# One Python base across every first-party service (see platform-base/machine/Dockerfile for why
# 3.12 and not a per-service tag) — the same pinned digest as meet-zoom, so a host that has one has the other's base.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# every module, not a list: a module that is not copied is a ModuleNotFoundError at its first use.
COPY *.py ./
COPY provider.json ./
COPY static/ ./static/

EXPOSE 8973
# --no-proxy-headers: the address a request comes FROM is the socket's, never an X-Forwarded-For a caller wrote.
# A recording's bytes go only to «פגישות» (app.py `_is_peer`); with proxy headers trusted, any caller could write
# itself that address.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8973", "--no-proxy-headers"]
