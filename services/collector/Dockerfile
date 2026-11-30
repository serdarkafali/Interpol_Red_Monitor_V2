# syntax=docker/dockerfile:1
# Build from the repository root: docker compose builds it with context "." (see
# docker-compose.yml), because the collector needs the shared libs next to it.

# --- build stage: install the collector and its libs into a virtual environment ------
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY libs ./libs
COPY services ./services
# --frozen: install exactly what uv.lock says; --no-editable: copy the workspace
# packages into the environment, so the runtime image does not need /src.
RUN uv sync --frozen --no-dev --no-editable --package interpol-collector

# --- runtime stage: only the environment, run as an unprivileged user -----------------
FROM python:3.12-slim
# Install the Debian security fixes published since the base image was built (ADR 0018:
# the image scan found libzstd1 CVE-2026-124851, already fixed in Debian, not yet in
# the python image). Rebuilding the image picks up new fixes.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --no-create-home collector \
    && mkdir -p /var/lib/collector \
    && chown collector /var/lib/collector
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    COLLECTOR_STATE_DIR=/var/lib/collector
USER collector
CMD ["interpol-collector"]
