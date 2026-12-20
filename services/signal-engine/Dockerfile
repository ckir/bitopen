# Build stage (expects repository root as build context)
FROM python:3.12-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency files and source
COPY services/signal-engine/pyproject.toml ./
COPY services/signal-engine/src/ ./src/
COPY gen/python ./gen/python

# Install dependencies and generated proto bindings
RUN pip install --no-cache-dir --prefix=/install . ./gen/python

# Runtime stage
FROM python:3.12-slim

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application code
COPY services/signal-engine/src/signal_engine ./signal_engine

# Create non-root user
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

EXPOSE 9090

CMD ["python", "-m", "signal_engine.main"]