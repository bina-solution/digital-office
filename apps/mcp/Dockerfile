# ONE Python base across every first-party service (see platform-base/machine/Dockerfile for why
# 3.12 and not a per-service tag).
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Every module of the app, not a list of names: a list silently drops the next module someone adds.
COPY *.py ./
COPY static/ ./static/

EXPOSE 8080
# The RAW peer is the truth (DGO-3062, the second reader): server.py believes the sign-in header only from the edge's
# ADDRESS (from_edge, DGO-1304) and mints only on loopback (_loopback), and reads X-Forwarded-Host/Proto itself, only
# from the edge (base_of). `--proxy-headers --forwarded-allow-ips=*` let ANY caller on the office network set the peer
# with an X-Forwarded-For of its choosing — 127.0.0.1 opened the mint door, the edge's address the sign-in header.
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers"]
