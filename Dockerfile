FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
RUN uv run --no-project playwright install --with-deps chromium

COPY src/ ./src/
COPY compiler/ ./compiler/
COPY sandbox/ ./sandbox/
COPY studio/ ./studio/
COPY specs/ ./specs/
COPY captures/ ./captures/
RUN uv sync --frozen --no-dev && mkdir -p generated

EXPOSE 8080

CMD ["sh", "-c", "uv run uvicorn studio.server:app --host 0.0.0.0 --port ${PORT:-8080}"]
