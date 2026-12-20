FROM rust:1.99-bookworm AS builder

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    cmake \
    pkg-config \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

COPY proto ./proto
COPY services/ingestion-service ./services/ingestion-service

RUN cargo build --release --manifest-path services/ingestion-service/Cargo.toml

FROM debian:bookworm-slim AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /app/services/ingestion-service/target/release/ingestion-service /usr/local/bin/ingestion-service
COPY services/ingestion-service/config ./config

USER 65532:65532
EXPOSE 9090

ENTRYPOINT ["/usr/local/bin/ingestion-service"]
