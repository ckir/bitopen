# Cryptographic Risk Platform

> **Monitors ECDLP cryptanalytic progress, quantifies break risk for secp256k1/P-256, and provides institutional-grade trading signals, hedging tools, derivative pricing, and research workspace.**

## Quick Links

- [Technical Documentation](TECHNICAL_DOCUMENTATION.md)
- [Getting Started Guide](docs/user-guide/getting-started.md)
- [Signal Interpretation](docs/user-guide/signal-interpretation.md)
- [Backtest Methodology](docs/user-guide/backtest-methodology.md)
- [API Reference](docs/api/openapi.yaml)
- [Architecture Decisions](docs/architecture/)
- [Production Checklist](docs/deployment/production-checklist.md)

## Architecture Overview

```
┌─────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Sources    │────▶│  Ingestion Svc   │────▶│  Kafka          │
│ (arXiv,     │     │  (Rust)          │     │  cryptanalytic  │
│  ePrint,    │     │                  │     │  .events.v1     │
│  NIST,      │     │ - Dedup          │     │                 │
│  GitHub,    │     │ - Normalize      │     └────────┬────────┘
│  Twitter)   │     │ - Kafka txn      │              │
└─────────────┘     └──────────────────┘              ▼
                                              ┌──────────────────┐
                                              │  Signal Engine   │
                                              │  (Python)        │
                                              │                  │
                                              │ - Heuristic      │
                                              │ - Bayesian       │
                                              │ - Kafka txn      │
                                              └────────┬────────┘
                                                       │
                                                       ▼
                                              ┌──────────────────┐
                                              │  Kafka           │
                                              │  signals.v1      │
                                              │  (compacted)     │
                                              └────────┬────────┘
                                                       │
                                ┌──────────────────────┼──────────────────────┐
                                ▼                      ▼                      ▼
                       ┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
                       │  API Gateway    │     │  TimescaleDB    │     │  Alerting Svc   │
                       │  (TypeScript)   │     │  (Historical)   │     │  (Go)           │
                       └────────┬────────┘     └─────────────────┘     └─────────────────┘
                                │
                 ┌──────────────┼──────────────┐
                 ▼              ▼              ▼
          ┌────────────┐ ┌────────────┐ ┌────────────┐
          │ Portfolio  │ │ Derivative │ │ Research   │
          │ Optimizer  │ │ Pricer     │ │ API        │
          │ (Python)   │ │ (Rust+Py)  │ │ (Jupyter)  │
          └────────────┘ └────────────┘ └────────────┘
```

## Services

| Service | Language | Description |
|---------|----------|-------------|
| **Ingestion** | Rust | Multi-source event ingestion with SimHash dedup |
| **Signal Engine** | Python | Heuristic + Bayesian break probability signals |
| **Alerting** | Go | CEL rule engine, 5 notification channels |
| **Market Data** | Go | Exchange WebSocket feeds → Kafka + TimescaleDB |
| **Backtest Engine** | Python + Ray | Point-in-time walk-forward backtesting |
| **Portfolio Optimizer** | Python | CVaR with cryptographic beta constraints |
| **Derivative Pricer** | Rust + Python | Monte Carlo & analytical pricing |
| **API Gateway** | TypeScript | GraphQL/REST/WebSocket, JWT, rate limiting |
| **Research API** | Python | Jupyter kernel gateway, factor libraries, MLflow |

## Quick Start

```bash
# 1. Start infrastructure
docker-compose -f docker-compose.yml up -d

# 2. Deploy services
kubectl apply -f services/*/k8s/

# 3. Verify
curl http://localhost:8080/health
curl -X POST http://localhost:8080/graphql \
  -H "Content-Type: application/json" \
  -d '{"query": "{ latestSignal(curve: \"secp256k1\") { breakProb1y confidence } }"}'
```

## Key Features

### Signal Generation
- **Source-weighted scoring**: IACR/ePrint (0.9), arXiv (0.8), NIST (0.95), GitHub (0.6), Twitter (0.3)
- **Claim-type weighting**: Practical attacks (2.0×), Bound improvements (1.0×), NIST milestones
- **Bayesian updating**: Beta(1, 99) prior → posterior per curve
- **Output**: 1Y/5Y break probabilities, expected L[1/2,c] constant, confidence score

### Portfolio Optimization
- **CVaR minimization** (Rockafellar-Uryasev formulation)
- **Cryptographic beta constraint**: Portfolio β_crypto ≤ threshold
- **Hedge selection**: Put spreads, variance swaps, digital options
- **Risk model**: Factor covariance with crypto break probability factor

### Derivative Pricing
- **Digital Break Options**: Monte Carlo (Poisson break process)
- **Catastrophe Bonds**: Analytical (continuous survival probability)
- **Variance Swaps**: CIR/OU/GBM break probability processes
- **Greeks**: Finite-difference (MC) or analytical (cat bonds)

### Backtesting
- **Strict point-in-time enforcement**: Strategy sees only data ≤ signal timestamp
- **Walk-forward**: Ray-distributed sharded execution
- **Lookahead bias detection**: Automated validation with `LookaheadBiasError`
- **Strategies**: EventDrivenMomentum, MigrationArbitrage, TailHedging

### Research Workspace
- **Factor library**: 15+ cryptanalytic, 10+ market, 8+ risk factors
- **Unified API**: `lib.get_factor(name, curve/symbol, start, end)`
- **MLflow integration**: Model registry, experiment tracking
- **Jupyter kernels**: Remote execution via kernel gateway

## Configuration

All services configured via environment variables. Key examples:

```bash
# Signal Engine
KAFKA_BOOTSTRAP_SERVERS=kafka:9092
DATABASE_URL=postgresql://user:pass@timescaledb:5432/cryptorisk
BASE_PRIOR_ALPHA=1.0
BASE_PRIOR_BETA=99.0

# Portfolio Optimizer
DEFAULT_MAX_CRYPTO_BETA=0.3
DEFAULT_MAX_WEIGHT=0.5
DEFAULT_MAX_HEDGE_COST_BPS=200

# Backtest Engine
TIMESCALEDB_URL=postgresql://...
RAY_ADDRESS=ray://ray-head:10001
MINIO_ENDPOINT=minio:9000
```

## Testing

```bash
# Python unit tests
pytest services/signal-engine/python/tests/
pytest services/portfolio-optimizer/tests/
pytest services/backtest-engine/tests/
pytest services/research-api/tests/

# Rust tests
cargo test --manifest-path services/derivative-pricer/Cargo.toml
cargo test --manifest-path services/ingestion-service/Cargo.toml

# Go tests
go test ./services/alerting-service/...
go test ./services/market-data-service/...

# E2E tests (requires infrastructure)
pytest tests/e2e/test_full_pipeline.py
pytest tests/e2e/test_signal_to_alert.py
```

## Documentation Structure

```
docs/
├── architecture/
│   ├── ADR-001-polyglot-microservices.md
│   └── ADR-002-event-sourcing.md
├── api/
│   └── openapi.yaml
├── deployment/
│   └── production-checklist.md
├── user-guide/
│   ├── getting-started.md
│   ├── signal-interpretation.md
│   └── backtest-methodology.md
└── superpowers/
    ├── specs/
    └── plans/
```

## Infrastructure Requirements

- Kubernetes 1.28+
- Apache Kafka (Strimzi operator)
- TimescaleDB 2.12+
- MinIO (S3-compatible)
- Redis 7+
- Ray cluster (for backtesting)
- Istio service mesh (recommended)
- Prometheus/Grafana/Tempo/Loki

## License

Proprietary - Crypto Risk Platform Team