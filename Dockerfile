# OpenJEV decision service — product image.
#
# Default build is CPU-only and ships the dependency-free stub backend, which is enough to run
# the full service, gateway, SDK and evaluation. To bake in the in-process Kev model, build with
#   --build-arg EXTRAS=model
# on a machine that can install torch (the offline A100 image does this against a local wheelhouse).

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OPENJEV_BACKEND=stub \
    OPENJEV_AUDIT_PATH=/var/lib/openjev/audit.jsonl

ARG EXTRAS=""

WORKDIR /app

# Install dependencies first (layer caching), then the package itself.
COPY pyproject.toml README.md ./
COPY openjev ./openjev
RUN pip install .${EXTRAS:+[$EXTRAS]}

# Run as an unprivileged user; give it a writable audit directory.
RUN useradd --create-home --uid 10001 openjev \
    && mkdir -p /var/lib/openjev \
    && chown -R openjev:openjev /var/lib/openjev
USER openjev

EXPOSE 8008

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8008/healthz').status==200 else 1)"

ENTRYPOINT ["openjev"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8008"]
