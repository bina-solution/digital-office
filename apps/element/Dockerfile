# element — the adapter: the Matrix client-server API behind chat.v1 (adapter/server.py says what it does).
# One Python base across every first-party service (see platform-base/machine/Dockerfile for why 3.12).
# Standard library only: no requirements to install.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

WORKDIR /app
COPY adapter/server.py /app/server.py
RUN useradd --uid 1000 --create-home element
USER 1000
EXPOSE 3093
CMD ["python", "-u", "/app/server.py"]
