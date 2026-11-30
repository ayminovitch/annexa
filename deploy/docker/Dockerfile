FROM python:3.13-slim-trixie AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_EDITABLE=1

WORKDIR /app

COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY packages/annexa-scanner/pyproject.toml packages/annexa-scanner/README.md packages/annexa-scanner/LICENSE packages/annexa-scanner/NOTICE ./packages/annexa-scanner/
COPY packages/annexa-sdk/pyproject.toml packages/annexa-sdk/README.md packages/annexa-sdk/LICENSE packages/annexa-sdk/NOTICE ./packages/annexa-sdk/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --all-packages --extra observability --no-install-workspace

COPY src ./src
COPY packages ./packages

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --all-packages --extra observability


FROM python:3.13-slim-trixie AS runtime

LABEL org.opencontainers.image.title="Annexa" \
      org.opencontainers.image.description="EU AI Act compliance as code" \
      org.opencontainers.image.authors="Aymen Hammami <hello@aymen-hammami.com>" \
      org.opencontainers.image.vendor="Aymen Hammami" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.url="https://github.com/ayminovitch/annexa" \
      org.opencontainers.image.source="https://github.com/ayminovitch/annexa" \
      org.opencontainers.image.documentation="https://ayminovitch.github.io/annexa/"

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ENVIRONMENT=production \
    WEB_CONCURRENCY=2 \
    FORWARDED_ALLOW_IPS=127.0.0.1 \
    RULEPACK_PATH=/app/rulepacks/ai_act_2026.yaml \
    CATALOG_PATH=/app/catalog/ai_tools.yaml \
    FRAMEWORKS_PATH=/app/catalog/frameworks.yaml \
    REGULATION_SOURCES_PATH=/app/catalog/regulation_sources.yaml \
    ANNEXA_EVALS_DIR=/app/evals

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && groupadd --gid 10001 annexa \
    && useradd --uid 10001 --gid annexa --no-create-home --shell /usr/sbin/nologin annexa

WORKDIR /app

COPY --from=builder --chown=annexa:annexa /app/.venv /app/.venv
COPY --chown=annexa:annexa LICENSE NOTICE alembic.ini ./
COPY --chown=annexa:annexa migrations ./migrations
COPY --chown=annexa:annexa rulepacks ./rulepacks
COPY --chown=annexa:annexa catalog ./catalog
COPY --chown=annexa:annexa evals ./evals

USER annexa

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3).status == 200 else 1)"]

CMD ["sh", "-c", "export PROMETHEUS_MULTIPROC_DIR=/tmp/annexa-metrics && rm -rf \"$PROMETHEUS_MULTIPROC_DIR\" && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && exec uvicorn annexa.entrypoints.api:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips ${FORWARDED_ALLOW_IPS} --no-server-header"]
