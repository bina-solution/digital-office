FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
RUN pip install --no-cache-dir flask==3.0.* requests==2.31.* gunicorn==23.0.* "sentry-sdk>=2,<3"
COPY app.py fill_bff.py errors_he.py ./
COPY static ./static
EXPOSE 8000
# thin BFF: ONE worker + threads. A single process is required so the in-memory idempotency
# cache + per-key locks that make document creation exactly-once are authoritative (2 processes
# wouldn't share them); threads keep it concurrent for I/O-bound proxying.
CMD ["gunicorn", "-b", "0.0.0.0:8000", "-w", "1", "-k", "gthread", "--threads", "8", "--timeout", "150", "app:app"]
