# Build stage - Rust
FROM rust:1.78-slim AS rust-builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config \
    libssl-dev \
    python3-dev \
    python3-pip \
    && rm -rf /var/lib/apt/lists/*

# Install maturin
RUN pip install --no-cache-dir --break-system-packages maturin

# Copy Rust source (root build context)
COPY services/derivative-pricer/Cargo.toml .
COPY services/derivative-pricer/src/ ./src/
COPY services/derivative-pricer/python/ ./python/
COPY services/derivative-pricer/pyproject.toml .

# Build Python wheel
RUN maturin build --release --out dist

# Runtime stage
FROM python:3.11-slim

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libssl3 \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy wheel from builder and generated proto package
COPY --from=rust-builder /app/dist/*.whl /tmp/
COPY gen/python/ /tmp/gen-python/

# Install the wheel and generated proto package
RUN pip install --no-cache-dir --break-system-packages /tmp/*.whl /tmp/gen-python/ && rm -rf /tmp/*.whl /tmp/gen-python/

# Create non-root user
RUN adduser --disabled-password --gecos "" --uid 1000 appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 50051 9090

CMD ["python", "-m", "derivative_pricer.server"]