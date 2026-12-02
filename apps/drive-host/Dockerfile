FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
# Pillow draws the thumbnails of pictures on the disk (never of a secret). Majors are bounded.
RUN pip install --no-cache-dir "flask>=3.1,<4" "gunicorn>=23,<24" "requests>=2.32,<3" "sentry-sdk>=2,<3" "Pillow>=11,<12"
COPY engine.py engine_rpc.py hostfs.py opsupport.py media.py status.py connections_client.py \
     gunicorn.conf.py provider.json ./
# app.json is the ONLY place the drives are declared (`engine.profiles`), and engine.py reads it at start
COPY app.json ./app.json
EXPOSE 8972
CMD ["gunicorn", "-c", "gunicorn.conf.py", "engine:app"]
