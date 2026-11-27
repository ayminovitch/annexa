# syntax=docker/dockerfile:1

FROM python:3.13-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# 1. Cache external dependencies across the workspace
COPY pyproject.toml uv.lock README.md ./
COPY packages/annexa-scanner/pyproject.toml packages/annexa-scanner/README.md ./packages/annexa-scanner/
COPY packages/annexa-sdk/pyproject.toml packages/annexa-sdk/README.md ./packages/annexa-sdk/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --all-packages --no-install-workspace

# 2. Install workspace source packages without dev tooling
COPY src ./src
COPY packages ./packages

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --all-packages


FROM python:3.13-slim-bookworm AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN groupadd --gid 10001 annexa \
    && useradd --uid 10001 --gid annexa --create-home --shell /usr/sbin/nologin annexa

WORKDIR /app

COPY --from=builder --chown=annexa:annexa /app/.venv /app/.venv
COPY --from=builder --chown=annexa:annexa /app/src /app/src
COPY --from=builder --chown=annexa:annexa /app/packages /app/packages
COPY --chown=annexa:annexa alembic.ini ./
COPY --chown=annexa:annexa migrations ./migrations
COPY --chown=annexa:annexa rulepacks ./rulepacks
COPY --chown=annexa:annexa evals ./evals

USER annexa

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]

CMD ["uvicorn", "annexa.entrypoints.api:app", "--host", "0.0.0.0", "--port", "8000"]
