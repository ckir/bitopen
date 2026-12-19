# ADR-001: Polyglot Microservices Architecture

## Status
Accepted

## Context
The Cryptographic Risk Platform requires multiple specialized services with different performance, safety, and ecosystem requirements:

- **Ingestion Service**: High-throughput, low-latency event processing from multiple sources (arXiv, ePrint, NIST, GitHub, Twitter/X). Needs memory safety and concurrency without GC pauses.
- **Signal Engine**: Numerical computing, Bayesian inference, statistical modeling. Benefits from Python's scientific ecosystem (NumPy, SciPy, pandas).
- **Alerting Service**: Rule evaluation engine with CEL expressions, multiple notification channels. Needs fast startup, low memory, good concurrency.
- **Market Data Service**: WebSocket connections to multiple exchanges, high-frequency data processing. Needs efficient I/O multiplexing.
- **Backtest Engine**: Distributed computing, walk-forward optimization, Ray integration. Python ecosystem for ML/quant libraries.
- **Portfolio Optimizer**: Convex optimization (CVaR), numerical linear algebra. Python with CVXPY/SciPy.
- **Derivative Pricer**: Monte Carlo simulation, analytical pricing, high-performance numerical kernels. Rust for speed, Python bindings for integration.
- **API Gateway**: GraphQL/REST/WebSocket, JWT auth, rate limiting. TypeScript/Node.js ecosystem for GraphQL tooling.
- **Research API**: Jupyter kernel gateway, factor libraries, MLflow integration. Python data science stack.

## Decision
We adopt a **polyglot microservices architecture** where each service is implemented in the language best suited for its domain:

| Service | Language | Rationale |
|---------|----------|-----------|
| Ingestion | Rust | Memory safety, zero-cost abstractions, async/await, no GC pauses, Kafka transactional producer |
| Signal Engine | Python | NumPy/SciPy/pandas for numerical computing, Bayesian libraries, rapid prototyping |
| Alerting | Go | Fast startup, low memory, excellent concurrency, CEL library, multiple notification SDKs |
| Market Data | Go | Efficient WebSocket handling, goroutines for concurrent connections, exchange SDKs |
| Backtest Engine | Python + Ray | Distributed computing, walk-forward, quant libraries (zipline, backtrader compatible) |
| Portfolio Optimizer | Python | CVXPY for convex optimization, SciPy for linear algebra, pandas for data handling |
| Derivative Pricer | Rust + Python | Rust for Monte Carlo kernels (10-100x speedup), pyo3/maturin for Python bindings |
| API Gateway | TypeScript/Node | Apollo Server 4, GraphQL tooling, JWT, Redis rate limiting, graphql-ws |
| Research API | Python | Jupyter ecosystem, MLflow, factor libraries, kernel gateway |

## Communication
All services communicate via **Apache Kafka** (event streaming) and **gRPC** (synchronous RPC):
- Kafka topics: `cryptanalytic.events.v1`, `signals.v1`, `alerts.v1`, `market.ticks.v1`, `portfolio.orders.v1`
- gRPC on `:50051` for: market data queries, derivative pricing, portfolio optimization
- HTTP on `:9090` for: `/health`, `/ready`, and `/metrics` (Prometheus)
- Protocol Buffers (`proto/`) as the single source of truth for schema evolution

## Data Storage
- **TimescaleDB**: Time-series data (signals, market ticks, backtest results, portfolio weights)
- **MinIO/S3**: Model artifacts, datasets, backtest outputs (Parquet/CSV/JSON)
- **Redis**: Rate limiting, caching, session state
- **MLflow**: Model registry, experiment tracking

## Infrastructure
- **Kubernetes**: Orchestration with Helm charts
- **Istio**: Service mesh for mTLS, traffic management, observability
- **Prometheus/Grafana**: Metrics and dashboards
- **Tempo/Loki**: Distributed tracing and logs

## Consequences

### Positive
- Each service uses optimal language for its domain
- Teams can work independently with language-appropriate tooling
- Performance-critical paths (ingestion, pricing) get native speed
- Data science services leverage Python ecosystem
- Clear service boundaries enforce loose coupling

### Negative
- Increased operational complexity (multiple runtimes, build systems)
- Need polyglot expertise or cross-training
- Debugging distributed traces across languages
- Consistent observability requires standardization (OpenTelemetry)
- Version management for shared protobuf schemas

## Mitigation
- Standardized Docker multi-stage builds with root build contexts for all services (allowing access to `proto/` and `db/migrations/`)
- Shared `proto/` definitions with buf for schema management
- OpenTelemetry instrumentation in all services
- Common base images and security scanning
- Centralized logging (Loki) and tracing (Tempo)
- GitHub Actions CI/CD with language-specific workflows

## Alternatives Considered
1. **All Python**: Simpler ops but ingestion/pricing would be 10-100x slower, GC pauses problematic for low-latency
2. **All Go**: Good for services but poor numerical computing ecosystem, no Jupyter/MLflow integration
3. **All Rust**: Maximum performance but slow development for data science, no GraphQL/Apollo equivalent maturity

## References
- [Microservices Patterns](https://microservices.io/patterns/)
- [Polyglot Persistence](https://martinfowler.com/bliki/PolyglotPersistence.html)
- [ADR-002: Event Sourcing and CQRS](./ADR-002-event-sourcing.md)
- [ADR-003: Contracts, Proto, and Migrations](./ADR-003-contracts-proto-and-migrations.md)