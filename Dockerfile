# syntax=docker/dockerfile:1

# Stage 1: Build the studio SPA and standalone web player
FROM node:24-slim AS frontend-builder
WORKDIR /build/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


# Stage 2: Python runtime with WeasyPrint, Pillow, fonts, and the built frontend
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    GAMEBOOK_DATA_DIR=/app/data \
    GAMEBOOK_FRONTEND_DIST=/app/frontend/dist \
    GAMEBOOK_PLAYER_DIST=/app/frontend/dist-player \
    GAMEBOOK_LOG_LEVEL=WARNING

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        fontconfig \
        fonts-dejavu-core \
        fonts-ebgaramond \
        fonts-liberation2 \
        libcairo2 \
        libffi8 \
        libgdk-pixbuf-2.0-0 \
        libharfbuzz0b \
        libpango-1.0-0 \
        libpangocairo-1.0-0 \
        libpangoft2-1.0-0 \
        shared-mime-info \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ARG UID=1000
ARG GID=1000
RUN groupadd --gid "${GID}" gamebook \
    && useradd --uid "${UID}" --gid "${GID}" --create-home --shell /bin/bash gamebook

WORKDIR /app/backend

COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/src ./src
RUN uv sync --frozen --no-dev

COPY --from=frontend-builder /build/frontend/dist /app/frontend/dist
COPY --from=frontend-builder /build/frontend/dist-player /app/frontend/dist-player

RUN mkdir -p /app/data && chown -R gamebook:gamebook /app

USER gamebook

EXPOSE 8788

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -sf http://127.0.0.1:8788/api/health || exit 1

CMD ["/app/backend/.venv/bin/gamebook", "serve", "--host", "0.0.0.0", "--port", "8788"]
