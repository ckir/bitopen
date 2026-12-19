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

# Copy Rust source
COPY Cargo.toml .
COPY src/ ./src/
COPY python/ ./python/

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

# Copy wheel from builder
COPY --from=rust-builder /app/dist/*.whl /tmp/

# Install the wheel
RUN pip install --no-cache-dir --break-system-packages /tmp/*.whl && rm -f /tmp/*.whl

# Create non-root user
RUN adduser --disabled-password --gecos "" --uid 1000 appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080 9090

CMD ["python", "-c", "from derivative_pricer import price_digital_break_option; print('Derivative pricer ready')"]