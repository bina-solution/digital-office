FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py broker.py identity.py totp.py english.py said.py cli.py ui.html pickup.html protocols.yaml ./
COPY providers/ ./providers/
COPY manifests/ ./manifests/
EXPOSE 8990
CMD ["python", "app.py"]
