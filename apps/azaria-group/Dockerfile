# «עזריה בקבוצה» (DGO-2504): the stock Python image and nothing else — the standard library serves the API and the
# screen, and speaks redis's protocol itself. The code is mounted from the checkout (server/, static/), so a change to
# it is a restart, never a rebuild.
FROM python:3.12-alpine
WORKDIR /app/server
CMD ["python", "-u", "server.py"]
