#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

TARGET="${1:-all}"

verify_python() {
    echo "==> Verifying Python services..."
    PYTHONPATH=services/signal-engine/src pytest services/signal-engine/tests tests/signal
    PYTHONPATH=services/portfolio-optimizer/src pytest services/portfolio-optimizer/tests tests/portfolio
    PYTHONPATH=services/backtest-engine/src pytest services/backtest-engine/tests tests/backtest
    PYTHONPATH=services/research-api/src pytest services/research-api/tests tests/research
    PYTHONPATH=services/derivative-pricer/python pytest services/derivative-pricer/python/tests
    pytest tests/infra tests/ingestion
}

verify_rust() {
    echo "==> Verifying Rust services..."
    cargo test --manifest-path services/ingestion-service/Cargo.toml --target-dir "$REPO_ROOT/.cache/cargo"
    cargo test --manifest-path services/derivative-pricer/Cargo.toml --target-dir "$REPO_ROOT/.cache/cargo"
}

verify_go() {
    echo "==> Verifying Go services..."
    (cd services/alerting-service && go test -race ./... && go vet ./...)
    (cd services/market-data-service && go test -race ./... && go vet ./...)
}

verify_ts() {
    echo "==> Verifying TypeScript services..."
    (cd services/api-gateway && npm test && npm run build)
}

case "$TARGET" in
    python)
        verify_python
        ;;
    rust)
        verify_rust
        ;;
    go)
        verify_go
        ;;
    ts)
        verify_ts
        ;;
    all)
        verify_python
        verify_rust
        verify_go
        verify_ts
        ;;
    *)
        echo "Usage: $0 [python|rust|go|ts|all]" >&2
        exit 1
        ;;
esac
