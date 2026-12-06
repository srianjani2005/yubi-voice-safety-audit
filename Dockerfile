# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    HOST=0.0.0.0 \
    DATABASE_URL=sqlite:///./storage/voice_audit.db \
    MODEL_BACKEND=hybrid_local

WORKDIR /app

# Install system build dependencies cleanly
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY frontend/ ./frontend/
COPY data/ ./data/
COPY tests/ ./tests/

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/storage /app/logs \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD sh -c "curl -f http://127.0.0.1:${PORT:-8000}/api/v1/health || exit 1"

# One-command container startup: seeds sample workload and binds to dynamic cloud $PORT
CMD ["python", "-m", "src.main", "--seed", "--host", "0.0.0.0"]
