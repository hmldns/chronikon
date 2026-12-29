# Backend container: FastAPI + Mongo/SQLite served by uvicorn.
FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Install deps first (cached layer): copy project metadata.
COPY pyproject.toml README.md LICENSE /app/
RUN uv sync --no-dev --extra all --no-install-project

# Copy source.
COPY src /app/src
COPY deploy /app/deploy

# Install the project itself.
RUN uv sync --no-dev --extra all

EXPOSE 8765

CMD ["chronikon-backend"]
