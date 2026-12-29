# «עיצוב» (DGO-4451): the alpine «מוצרים» runs — standard library only — and the platform's door. The runner beside it is
# this same image: it starts the DGO's browser through the engine's CLI, so the CLI is in it.
# The code is mounted (docker-compose.yml), so a change to it is a restart, never a build.
FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89

RUN apk add --no-cache docker-cli

# the office's one door for a Python app, from the platform (compose: build.additional_contexts `dgo`)
COPY --from=dgo signin.py /opt/dgo/signin.py
# …and the platform's one verifier of the link door's signature (compose: build.additional_contexts `dgolink`)
COPY --from=dgolink link_identity.py /opt/dgo/link_identity.py

WORKDIR /app
EXPOSE 8080
CMD ["python", "-u", "server.py"]
