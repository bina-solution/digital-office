# ci — the engine and the screen of «CI/CD»: the standard library, git (the trees of the runs' commits) and PyYAML (the
# workflows). The code is not copied in: docker-compose.yml mounts this directory, so a change of it needs no build.
# ONE Python base across every first-party service (platform-base/machine/Dockerfile says why 3.12).
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir PyYAML==6.0.2 && mkdir /work
WORKDIR /app
EXPOSE 8969
CMD ["python3", "/app/server.py"]
