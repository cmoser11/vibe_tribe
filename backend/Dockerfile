# Vibe Tribe API. Build from backend/:  docker build -t vibe-tribe-api .
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

RUN useradd --create-home --uid 10001 vibe
USER vibe
ENV PATH="/app/.venv/bin:$PATH" VT_ENV=prod
EXPOSE 8000
# Migrations run as a release step (see fly.toml.example), not on every boot.
# One worker: rate limits, realtime lobbies and the retention sweeper live in process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
