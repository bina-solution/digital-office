# vision — «ראייה», the DGO's eyes (DGO-3810). The standard library alone: the document engine runs in `apitools`, and
# this is its one door.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080
WORKDIR /app
COPY vision ./vision
COPY static ./static
USER 65534:65534
EXPOSE 8080
CMD ["python", "-m", "vision.app"]
