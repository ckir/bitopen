# Build stage (expects repository root as build context)
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ && rm -rf /var/lib/apt/lists/*

# Copy dependency files and source code before installing
COPY services/backtest-engine/pyproject.toml ./
COPY services/backtest-engine/src/ ./src/
COPY gen/python/src/ ./gen/python/src/

# Install dependencies and package
RUN pip install --no-cache-dir --break-system-packages .

# Runtime stage
FROM python:3.11-slim

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy source code and generated protobufs
COPY services/backtest-engine/src/ ./src/
COPY gen/python/src/ ./gen/python/src/

ENV PYTHONPATH="/app/src:/app/gen/python/src"

# Create non-root user
RUN adduser --disabled-password --gecos "" --uid 1000 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 50051 9090

CMD ["python", "-m", "backtest_engine.main"]
