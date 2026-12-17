FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
WORKDIR /app
COPY server/ ./server/
COPY content/ ./content/
COPY static/ ./static/
ENV ACCOUNTING_PORT=8982 \
    ACCOUNTING_DATA=/data \
    PYTHONUNBUFFERED=1
EXPOSE 8982
CMD ["python3", "-u", "server/app.py"]
