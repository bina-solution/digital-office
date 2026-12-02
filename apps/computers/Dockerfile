# ONE Python base across every first-party service (see platform-base/machine/Dockerfile for why
# 3.12 and not a per-service tag).
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

WORKDIR /app

# ssh + ssh-keygen, and NOTHING else. This app opens machines over SSH with the real OpenSSH client,
# so it needs the real OpenSSH client: the key it mints is a plain OpenSSH key the owner pastes into
# an authorized_keys file, ssh's exit code is the remote command's exit code (/exec returns it
# verbatim), and the failure wording on stderr is the wording the owner will also see on the machine.
# A Python SSH library would give us none of those three and would add a dependency to keep patched.
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-client \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Every module of the app, not a list of names: a list silently drops the next module someone
# adds (transfer.py was written 2026-09-30 and the image answered `No module named 'transfer'`
# to the op that declares it — the same way dgo-extend crashed on `import peers` a day earlier).
COPY *.py ./
COPY static/ ./static/

EXPOSE 8977
# --no-access-log: the share door's token is a PATH SEGMENT (`/share/<token>`), and uvicorn's access
# log prints the raw path — so the log of this container carried a bearer token to the host's sshd,
# which breaks the one promise the door makes ("shown once"). The app logs what it needs itself
# (`share <id>: open/closed`), by id and never by token.
# --no-proxy-headers: WHO is asking is decided by the address the request came from (caller.py, DGO-1304) —
# the door's, traefik's, the console's, loopback. With `--proxy-headers --forwarded-allow-ips=*` (as it was)
# that address was `X-Forwarded-For`, i.e. whatever any container typed: `X-Forwarded-For: 127.0.0.1` was
# loopback. Nothing here reads the forwarded scheme or host; the share door's address is COMPUTERS_PUBLIC_HOST.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8977", "--no-proxy-headers", "--no-access-log"]
