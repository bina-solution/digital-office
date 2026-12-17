FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py links.py gunicorn.conf.py modules.yaml ./
COPY static/ ./static/
# each asset the pages name carries its content's version (?v=), kept a year by the browser (DGO-3095 cell 5.8)
COPY stamp_assets.py ./
RUN python3 stamp_assets.py static
EXPOSE 8000
CMD ["gunicorn", "--config", "gunicorn.conf.py", "app:app"]
