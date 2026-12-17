# ONE Python base across every first-party service (see platform-base/machine/Dockerfile for why
# 3.12 and not a per-service tag). The attendance app is stdlib only: no pip, no dependencies.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

WORKDIR /app
COPY server.py ./
COPY static/ ./static/

EXPOSE 9020
CMD ["python3", "-u", "server.py"]
