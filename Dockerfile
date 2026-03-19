# ── Walmart-approved Python base image ────────────────────────────────────────
ARG buildTimeImageTag=3.11-debian
FROM docker.ci.artifacts.walmart.com/wce-docker/gbi-python/python:${buildTimeImageTag}-main AS build

# System deps
RUN apt-get update && apt-get install -y --no-install-recommends gcc && \n    rm -rf /var/lib/apt/lists/*

# Trust Walmart CA certs
COPY --from=docker.ci.artifacts.walmart.com/wce-docker/ca-roots:latest \n    /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt

# Use Walmart's internal PyPI mirror
RUN pip config set global.index-url \n    https://pypi.ci.artifacts.walmart.com/artifactory/api/pypi/external-pypi/simple && \n    pip config set global.trusted-host pypi.ci.artifacts.walmart.com

# Non-root user (required by Walmart security policy)
RUN mkdir -p /opt/app /opt/app/data && chown -R 10000:10001 /opt
WORKDIR /opt/app

# Install Python deps first (layer cache friendly)
COPY --chown=10000:10001 requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY --chown=10000:10001 . .

USER 10000

# data/ is the SQLite mount point — bind a PVC here in WCNP
VOLUME ["/opt/app/data"]

EXPOSE 8080

# Run with uvicorn (single worker for SQLite safety)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", \n     "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]