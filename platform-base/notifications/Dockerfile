FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py push.py flow.py gunicorn.conf.py ./
COPY static ./static
# /data holds the SQLite db (mount a volume in compose so it persists).
RUN mkdir -p /data
EXPOSE 8977
CMD ["gunicorn", "-c", "gunicorn.conf.py", "app:app"]
