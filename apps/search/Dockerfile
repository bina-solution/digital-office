# «חיפוש» (DGO-4127): the alpine «מסמכים» runs — its SQLite has FTS5 (3.53, measured) — and the platform's door.
# The code is mounted (docker-compose.yml), so a change to it is a restart, never a build.
FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89

# the office's one door for a Python app, from the platform (compose: build.additional_contexts `dgo`)
COPY --from=dgo signin.py /opt/dgo/signin.py
# …and the platform's one verifier of the link door's signature, which the door asks for a linked office's person
# (DGO-2135; compose: build.additional_contexts `dgolink`)
COPY --from=dgolink link_identity.py /opt/dgo/link_identity.py

WORKDIR /app
EXPOSE 8080
CMD ["python", "-u", "server.py"]
