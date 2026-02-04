# Multi-stage build for drive-agent
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

WORKDIR /app

# Copy dependency files
COPY pyproject.toml ./
COPY uv.lock ./

# Install dependencies using uv
# --frozen: install from lock file
# --no-dev: exclude dev dependencies
RUN uv sync --no-dev --no-install-project || uv sync --no-dev --no-install-project

# Copy application code
COPY app ./app
COPY auth.py ./

# Copy shared module (Redis config, exceptions, etc.)
# Note: deploy.sh copies ../shared to ./shared before building
COPY shared ./shared

# Final stage
FROM python:3.12-slim-bookworm

WORKDIR /app

# Copy virtual environment from builder
COPY --from=builder /app/.venv /app/.venv

# Copy application code
COPY --from=builder /app /app

# Set environment variables
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH="/app"
ENV PYTHONUNBUFFERED=1

# Expose port (Cloud Run will set PORT env var to 8080)
EXPOSE 8080

# Run the application - use shell form to expand $PORT
CMD uvicorn app.server:app --host 0.0.0.0 --port ${PORT:-8080}
