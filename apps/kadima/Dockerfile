# kadima — «קדימה»: the office's forward progress, one stdlib server, one page.
FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89

WORKDIR /app

COPY server.py engine.py ./
COPY static/ ./static/

EXPOSE 9001
CMD ["python3", "-u", "server.py"]
