# Build stage
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy source code
COPY src/ ./src/
COPY pyproject.toml ./

# Install Python dependencies
RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    pip install --no-cache-dir -e ".[notebook]"

# Production stage
FROM python:3.11-slim AS production

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN addgroup --gid 1001 appgroup && \
    adduser --uid 1001 --gid 1001 --disabled-password --gecos "" appuser

# Copy Python packages from builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application code
COPY src/ ./src/
COPY src/research_api/notebooks/ /home/jovyan/notebooks/

# Set ownership
RUN chown -R appuser:appgroup /app /home/jovyan

USER appuser

# Environment variables
ENV PYTHONPATH=/app/src \
    JUPYTER_RUNTIME_DIR=/tmp/jupyter \
    MPLBACKEND=Agg

# Expose ports
EXPOSE 8888 8889

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD /bin/sh -c 'curl -sf -H "Authorization: token ${KERNEL_GATEWAY_TOKEN:-}" http://localhost:8888/api/kernelspecs >/dev/null' || exit 1

# Default command - run kernel gateway
CMD ["python", "-m", "research_api.kernel_gateway", "--KernelGatewayApp.ip=0.0.0.0", "--KernelGatewayApp.port=8888"]