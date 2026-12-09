# Build context: repository root (see docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv

WORKDIR /srv/backend

# Dependencies first (cached layer).
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ ./
COPY frontend/ /srv/frontend/

RUN useradd --system --uid 10001 app \
    && mkdir -p /data/media \
    && chown -R app /data/media
USER app

ENV APP_ENV=production \
    FRONTEND_DIR=/srv/frontend \
    MEDIA_DIR=/data/media

EXPOSE 8000

# Apply migrations, then serve. Run a single worker: the WebSocket hub and the
# rate limiter are in-process (see docs/ARCHITECTURE.md, "Scaling").
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
