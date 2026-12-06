FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src:/app

COPY pyproject.toml README.md SUBMISSION.md ./
COPY src/ ./src/
COPY web/ ./web/
COPY tests/ ./tests/

RUN pip install --no-cache-dir \
    fastapi==0.115.6 \
    uvicorn==0.34.0 \
    python-multipart==0.0.20 \
    httpx==0.28.1 \
    pytest==8.3.4

EXPOSE 8000

# Default command runs full invariant verification + benchmark; override with uvicorn for Web UI
CMD ["sh", "-c", "python -m pytest -v && python -m bond_engine.cli"]
