FROM debian:bookworm-slim

RUN apt-get update && apt-get install -y \
    ca-certificates \
    libssl3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY target/release/ingestion-service /usr/local/bin/ingestion-service

ENV RUST_LOG=info
ENV CONFIG_PATH=/app/config

EXPOSE 9090

CMD ["ingestion-service"]