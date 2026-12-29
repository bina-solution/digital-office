# «מורנינג» — standard library only: no pip install, nothing to pin, nothing to go stale.
# One Python base across every first-party service (see platform-base/machine/Dockerfile for why 3.12).
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

# every module, not a list: a module that is not copied is a ModuleNotFoundError at its first use.
COPY *.py ./
COPY provider.json ./
COPY static/ ./static/

EXPOSE 8965
CMD ["python", "app.py"]
